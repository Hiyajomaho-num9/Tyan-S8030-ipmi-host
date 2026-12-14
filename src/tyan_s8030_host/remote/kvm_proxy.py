"""TYAN S8030 本地回环免登录 + 免证书告警 HTML5 KVM / Web / SOL 反向代理与独立窗口启动器.

工作原理:
1. 仅监听 127.0.0.1 随机端口，不对外网暴露。
2. 收到 /_launch?target=kvm|web|sol 时，自动用当前上位机配置的 BMC 账号密码登录
   https://<BMC>/api/session，写 Cookie (QSESSIONID + garc) 与 sessionStorage 并跳转。
3. 代理 /viewer.html 时自动注入 window.opener 兼容对象 (CONSTANTS / kvm_access / vmedia_access /
   privilege_id / $)，使 HTML5 KVM 脱离主后台独立全功能运行。
4. 遇到 WebSocket Upgrade (/kvm, /cd-server, /sol) 时，剥离 lighttpd 不兼容的
   Sec-WebSocket-Extensions 头并透明桥接到 wss://<BMC>:443。
5. 优先拉起 Edge / Chrome 的 --app= 无地址栏独立桌面窗口。
"""

from __future__ import annotations

import asyncio
import json
import os
import ssl
import subprocess
import tempfile
import threading
import urllib.parse
import webbrowser
from typing import Callable

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

OPENER_SHIM = """<script>
(function(){
  if (!window.opener) {
    var noopQ = function() {
      return { removeAttr: function(){ return this; }, attr: function(){ return this; },
               addClass: function(){ return this; }, removeClass: function(){ return this; } };
    };
    window.opener = {
      $: noopQ,
      kvm_access: 1,
      vmedia_access: 1,
      privilege_id: 4,
      CONSTANTS: {
        CD_SERVER_APP_FLAG: 1,
        KVM_SESS_RECON_FLG: 1,
        VMEDIA_MAX_COUNT_FLAG: 1,
        HOST_CURSOR_ENABLED_FLAG: 1
      }
    };
  }
})();
</script>
"""

BROWSER_CANDIDATES: tuple[str, ...] = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)


def find_app_browser() -> str | None:
    for p in BROWSER_CANDIDATES:
        if os.path.isfile(p):
            return p
    return None


class LocalKVMProxy:
    """本机回环 HTTP + WebSocket TLS 反向代理，供独立 HTML5 KVM / Web 控制台使用."""

    def __init__(self, get_creds: Callable[[], tuple[str, str, str]]) -> None:
        self._get_creds = get_creds
        self._port = 0
        self._ready = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: asyncio.AbstractServer | None = None
        self._thread: threading.Thread | None = None
        self._pool = urllib3.PoolManager(num_pools=8, maxsize=16, cert_reqs="CERT_NONE")

    def ensure_started(self) -> int:
        if self._port and self._thread and self._thread.is_alive():
            return self._port
        self._ready.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=5.0) or not self._port:
            raise RuntimeError("本地 KVM 代理启动超时")
        return self._port

    def stop(self) -> None:
        loop = self._loop
        if loop and loop.is_running():
            def _shutdown() -> None:
                if self._server:
                    self._server.close()
                loop.stop()
            loop.call_soon_threadsafe(_shutdown)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._pool.clear()
        self._port = 0

    def launch_window(self, target: str = "kvm") -> str:
        port = self.ensure_started()
        url = f"http://127.0.0.1:{port}/_launch?target={urllib.parse.quote(target)}"
        browser = find_app_browser()
        if browser:
            prof = os.path.join(tempfile.gettempdir(), "tyan_s8030_kvm_app_profile")
            os.makedirs(prof, exist_ok=True)
            win_sz = "1280,860" if target == "kvm" else "1320,860"
            subprocess.Popen(
                [browser, f"--app={url}", f"--window-size={win_sz}",
                 f"--user-data-dir={prof}", "--no-first-run", "--no-default-browser-check"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            return f"已用独立 App 窗口打开 ({os.path.basename(browser)})"
        webbrowser.open(url)
        return "已在默认浏览器中打开"

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)

        async def start_srv() -> None:
            self._server = await asyncio.start_server(self._handle_conn, "127.0.0.1", 0)
            sock = self._server.sockets[0]
            self._port = sock.getsockname()[1]
            self._ready.set()

        self._loop.run_until_complete(start_srv())
        try:
            self._loop.run_forever()
        finally:
            if self._server:
                self._server.close()
            self._loop.close()

    async def _handle_conn(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=15)
        except Exception:
            writer.close()
            return

        head_text = raw_head[:-4].decode("iso-8859-1", errors="replace")
        lines = head_text.split("\r\n")
        if not lines or len(lines[0].split(" ")) < 3:
            writer.close()
            return
        method, path, _version = lines[0].split(" ", 2)
        headers: dict[str, str] = {}
        raw_hdr_pairs: list[tuple[str, str]] = []
        for ln in lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                headers[k.strip().lower()] = v.strip()
                raw_hdr_pairs.append((k.strip(), v.strip()))

        if headers.get("upgrade", "").lower() == "websocket":
            await self._tunnel_websocket(method, path, raw_hdr_pairs, reader, writer)
            return

        content_len = int(headers.get("content-length", "0") or "0")
        body = b""
        if content_len > 0:
            body = await asyncio.wait_for(reader.readexactly(content_len), timeout=30)

        try:
            if path.startswith("/_launch"):
                resp_bytes = await asyncio.to_thread(self._handle_launch, path)
            else:
                resp_bytes = await asyncio.to_thread(self._proxy_http, method, path, headers, body)
            writer.write(resp_bytes)
            await writer.drain()
        except Exception as exc:
            err_body = f"<h3>BMC 代理请求失败</h3><pre>{exc}</pre>".encode("utf-8")
            hdr = (
                "HTTP/1.1 502 Bad Gateway\r\n"
                "Content-Type: text/html; charset=utf-8\r\n"
                f"Content-Length: {len(err_body)}\r\n"
                "Connection: close\r\n\r\n"
            ).encode("ascii")
            writer.write(hdr + err_body)
            await writer.drain()
        finally:
            try:
                writer.close()
            except Exception:
                pass

    def _handle_launch(self, path: str) -> bytes:
        host, user, password = self._get_creds()
        parsed = urllib.parse.urlparse(path)
        qs = urllib.parse.parse_qs(parsed.query)
        target = (qs.get("target") or ["kvm"])[0]

        s = requests.Session()
        s.verify = False
        r = s.post(f"https://{host}/api/session",
                   data={"username": user, "password": password}, timeout=10)
        r.raise_for_status()
        js = r.json()
        qsid = s.cookies.get("QSESSIONID", "")
        csrf = js.get("CSRFToken", "")
        if not qsid:
            raise RuntimeError(f"登录 BMC ({host}) 失败: 未返回 QSESSIONID")

        # 查用户权限信息用于填充 sessionStorage
        priv_id = str(js.get("privilege", 4))
        store_kv = {
            "username": user,
            "garc": csrf,
            "id": str(js.get("user_id", 2)),
            "session_id": str(js.get("racsession_id", 1)),
            "privilege_id": priv_id,
            "privilege": "Administrator" if priv_id == "4" else "Operator",
            "kvm_access": "1",
            "vmedia_access": "1",
            "extended_privilege": str(js.get("extendedpriv", 259)),
            "since": str(js.get("since", "")),
        }
        dest = "/viewer.html" if target == "kvm" else ("/#remote_control" if target == "sol" else "/")
        kv_json = json.dumps(store_kv, ensure_ascii=False)
        html = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'><title>连接 BMC 中...</title></head>"
            "<body style='background:#181B24;color:#E6EAF2;font-family:sans-serif;padding:32px'>"
            "<h3>正在自动登录 TYAN S8030 BMC...</h3>"
            f"<script>var kv={kv_json};"
            "for(var k in kv){sessionStorage.setItem(k,kv[k]);}"
            f"location.replace({json.dumps(dest)});</script>"
            "</body></html>"
        ).encode("utf-8")
        head = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: text/html; charset=utf-8\r\n"
            f"Set-Cookie: QSESSIONID={qsid}; Path=/\r\n"
            f"Set-Cookie: garc={csrf}; Path=/\r\n"
            "Cache-Control: no-store\r\n"
            f"Content-Length: {len(html)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        return head + html

    def _proxy_http(self, method: str, path: str, req_headers: dict[str, str], body: bytes) -> bytes:
        host, _u, _p = self._get_creds()
        url = f"https://{host}{path}"
        fwd_headers: dict[str, str] = {"Accept-Encoding": "gzip, deflate"}
        for k in ("cookie", "x-csrftoken", "content-type", "accept", "x-requested-with"):
            if k in req_headers:
                fwd_headers[k] = req_headers[k]

        r = self._pool.request(
            method, url, headers=fwd_headers, body=body if body else None,
            redirect=False, timeout=20.0, decode_content=True,
        )
        content = r.data
        ctype = r.headers.get("Content-Type", "application/octet-stream")
        clean_path = path.split("?", 1)[0]
        if clean_path == "/viewer.html" and r.status == 200:
            txt = content.decode("utf-8", errors="replace")
            if "</head>" in txt:
                txt = txt.replace("</head>", OPENER_SHIM + "</head>", 1)
            else:
                txt = OPENER_SHIM + txt
            content = txt.encode("utf-8")
            ctype = "text/html; charset=utf-8"

        resp_lines = [f"HTTP/1.1 {r.status} {r.reason or 'OK'}"]
        resp_lines.append(f"Content-Type: {ctype}")
        resp_lines.append(f"Content-Length: {len(content)}")
        if "Location" in r.headers:
            loc = r.headers["Location"].replace(f"https://{host}", f"http://127.0.0.1:{self._port}")
            resp_lines.append(f"Location: {loc}")
        for sc in r.headers.getlist("Set-Cookie"):
            sc_clean = sc.replace("; Secure", "").replace("; secure", "").replace(";Secure", "")
            resp_lines.append(f"Set-Cookie: {sc_clean}")
        resp_lines.append("Connection: close")
        head = ("\r\n".join(resp_lines) + "\r\n\r\n").encode("iso-8859-1", errors="replace")
        return head + content

    async def _tunnel_websocket(self, method: str, path: str, hdr_pairs: list[tuple[str, str]],
                                c_reader: asyncio.StreamReader, c_writer: asyncio.StreamWriter) -> None:
        host, _u, _p = self._get_creds()
        ctx = ssl._create_unverified_context()
        u_writer: asyncio.StreamWriter | None = None
        try:
            u_reader, u_writer = await asyncio.wait_for(
                asyncio.open_connection(host, 443, ssl=ctx), timeout=10
            )
            out_lines = [f"{method} {path} HTTP/1.1"]
            seen_origin = False
            for k, v in hdr_pairs:
                kl = k.lower()
                if kl == "host":
                    out_lines.append(f"Host: {host}")
                elif kl == "origin":
                    out_lines.append(f"Origin: https://{host}")
                    seen_origin = True
                elif kl == "sec-websocket-extensions":
                    continue  # lighttpd mod_websocket 遇 permessage-deflate 会返 400
                else:
                    out_lines.append(f"{k}: {v}")
            if not seen_origin:
                out_lines.append(f"Origin: https://{host}")
            u_writer.write(("\r\n".join(out_lines) + "\r\n\r\n").encode("iso-8859-1"))
            await u_writer.drain()

            async def pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
                try:
                    while True:
                        chunk = await src.read(65536)
                        if not chunk:
                            break
                        dst.write(chunk)
                        await dst.drain()
                except Exception:
                    pass
                finally:
                    try:
                        dst.close()
                    except Exception:
                        pass

            await asyncio.gather(pipe(c_reader, u_writer), pipe(u_reader, c_writer))
        except Exception:
            try:
                c_writer.close()
            except Exception:
                pass
            if u_writer:
                try:
                    u_writer.close()
                except Exception:
                    pass
