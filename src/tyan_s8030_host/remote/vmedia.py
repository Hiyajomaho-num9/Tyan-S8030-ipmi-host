"""TYAN S8030 (AMI MegaRAC) 原生本地 ISO 虚拟光驱挂载引擎 (iUSB over wss://BMC/cd-server).

无需上传到 BMC 闪存、无需搭建 Samba/NFS，直接通过 WebSocket 将本机任意大小 .iso 文件
以标准 USB Virtual CD-ROM 形式流式挂载给服务器（支持 UEFI/BIOS 引导装系统）。
"""

from __future__ import annotations

import asyncio
import os
import ssl
import struct
import threading
import time
from dataclasses import dataclass
from typing import Callable

import requests
import urllib3
import websockets

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

CD_BLOCK_SIZE = 2048
IUSB_HEADER_LEN = 32
IUSB_SCSI_HDR_LEN = 61
IUSB_SCSI_PKT_SIZE = 62
H5VIEWER_CLIENT = 3

# iUSB 控制操作码
OP_REDIR_ACK = 0xF1
OP_AUTH_CMD = 0xF2
OP_KEEP_ALIVE = 0xF3
OP_KILL_REDIR = 0xF6
OP_DISCONNECT = 0xF7
OP_DEVICE_INFO = 0xF8

# SCSI CD-ROM 命令操作码
SCSI_TEST_UNIT_READY = 0x00
SCSI_START_STOP_UNIT = 0x1B
SCSI_MEDIUM_REMOVAL = 0x1E
SCSI_READ_CAPACITY = 0x25
SCSI_READ_10 = 0x28
SCSI_READ_TOC = 0x43
SCSI_READ_12 = 0xA8

LBA_EJECTED = 0x00020000

ACK_MESSAGES: dict[int, str] = {
    1: "挂载成功 (标准模式)",
    3: "鉴权失败 (Token 无效)",
    4: "虚拟光驱已被其他会话占用",
    5: "当前账号无虚拟介质权限",
    8: "虚拟光驱连接数已达上限",
    9: "BMC cd-server 端口未就绪",
    27: "挂载成功 (高速 Boost 模式)",
    28: "挂载成功 (普通模式)",
}


@dataclass
class VMediaStatus:
    mounted: bool
    state_text: str
    iso_name: str = ""
    iso_size_mb: float = 0.0
    total_sectors: int = 0
    bytes_read: int = 0
    read_ops: int = 0
    started_at: float = 0.0


def validate_iso_file(path: str) -> tuple[bool, str]:
    """快速检查本地文件是否为有效 ISO9660 / UDF 镜像."""
    if not os.path.isfile(path):
        return (False, "文件不存在")
    size = os.path.getsize(path)
    if size < CD_BLOCK_SIZE * 17:
        return (False, f"文件过小 ({size} 字节)，不是有效光盘镜像")
    try:
        with open(path, "rb") as fh:
            fh.seek(16 * CD_BLOCK_SIZE + 1)
            if fh.read(5) == b"CD001":
                return (True, "ISO9660 标准镜像")
            if size >= 36 * CD_BLOCK_SIZE:
                fh.seek(35 * CD_BLOCK_SIZE + 217)
                if fh.read(19) == b"*OSTA UDF Compliant":
                    return (True, "UDF 光盘镜像")
    except OSError as exc:
        return (False, f"无法读取文件: {exc}")
    return (True, "未检测到标准 CD001/UDF 标志 (仍尝试按原始扇区挂载)")


def _pack_iusb(buf: bytearray, instance: int = 0) -> bytes:
    data_len = len(buf) - IUSB_HEADER_LEN
    buf[0:8] = b"IUSB    "
    buf[8] = 1        # major
    buf[9] = 0        # minor
    buf[10] = 32      # headerLength
    buf[11] = 0       # headerCheckSum placeholder
    struct.pack_into("<I", buf, 12, data_len)
    buf[16] = 0       # serverCaps
    buf[17] = 5       # deviceType = CDROM
    buf[18] = 1       # protocol = SCSI
    buf[19] = 0x80    # direction = FROM_CLIENT
    buf[23] = instance
    buf[11] = (-sum(buf[:32])) & 0xFF
    return bytes(buf)


def _set_scsi_status(buf: bytearray, overall: int, sk: int, asc: int, ascq: int) -> None:
    buf[53] = overall
    buf[54] = sk
    buf[55] = asc
    buf[56] = ascq


def _build_toc(total_sectors: int, start_track: int, msf: bool, alloc_len: int) -> bytes:
    toc = bytearray()
    toc.extend((0, 0, 1, 1))  # length placeholder, first_track=1, last_track=1
    if start_track <= 1:
        toc.extend((0, 0x14, 1, 0))
        toc.extend((0, 0, 2, 0) if msf else (0, 0, 0, 0))
    # Lead-out track (0xAA)
    toc.extend((0, 0x16, 0xAA, 0))
    if msf:
        frames = total_sectors + 150
        mins = (frames // 75 // 60) & 0xFF
        secs = ((frames // 75) % 60) & 0xFF
        frm = (frames % 75) & 0xFF
        toc.extend((0, mins, secs, frm))
    else:
        toc.extend(struct.pack(">I", total_sectors))
    used = min(len(toc), max(4, alloc_len))
    toc[0] = ((used - 2) >> 8) & 0xFF
    toc[1] = (used - 2) & 0xFF
    return bytes(toc[:used])


class VirtualCDROMMounter:
    """后台线程维护一条 wss://BMC/cd-server 会话，实时响应服务器 SCSI 读盘请求."""

    def __init__(self, on_status: Callable[[VMediaStatus], None] | None = None) -> None:
        self._on_status = on_status
        self._lock = threading.Lock()
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._status = VMediaStatus(False, "未挂载")

    def get_status(self) -> VMediaStatus:
        with self._lock:
            return VMediaStatus(**self._status.__dict__)

    def _emit(self, status: VMediaStatus) -> None:
        with self._lock:
            self._status = status
        if self._on_status:
            try:
                self._on_status(status)
            except Exception:
                pass

    def is_mounted(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def mount(self, host: str, user: str, password: str, iso_path: str) -> None:
        self.unmount()
        if not os.path.isfile(iso_path):
            raise FileNotFoundError(f"找不到 ISO 文件: {iso_path}")
        self._stop_evt.clear()
        self._thread = threading.Thread(
            target=self._worker_main,
            args=(host.strip(), user.strip(), password, iso_path),
            daemon=True,
        )
        self._thread.start()

    def unmount(self) -> None:
        self._stop_evt.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.5)
        self._thread = None

    def _worker_main(self, host: str, user: str, password: str, iso_path: str) -> None:
        iso_name = os.path.basename(iso_path)
        size = os.path.getsize(iso_path)
        total_sectors = size // CD_BLOCK_SIZE
        size_mb = size / (1024 * 1024)
        self._emit(VMediaStatus(False, f"正在连接 BMC 并认证 ({iso_name})...", iso_name, size_mb, total_sectors))

        sess = requests.Session()
        sess.verify = False
        csrf = ""
        try:
            r = sess.post(f"https://{host}/api/session",
                          data={"username": user, "password": password}, timeout=10)
            r.raise_for_status()
            js = r.json()
            csrf = js.get("CSRFToken", "")
            qsid = sess.cookies.get("QSESSIONID", "")
            if not qsid:
                raise RuntimeError("登录 BMC 未返回 QSESSIONID")

            tok_r = sess.get(f"https://{host}/api/kvm/token",
                             headers={"X-CSRFTOKEN": csrf}, timeout=10)
            tok_r.raise_for_status()
            token = tok_r.json().get("token", "")
            if not token:
                raise RuntimeError("获取 /api/kvm/token 失败")

            asyncio.run(self._serve_cdrom(host, qsid, token, iso_path, iso_name, size_mb, total_sectors))
        except Exception as exc:
            self._emit(VMediaStatus(False, f"挂载异常: {exc}", iso_name, size_mb, total_sectors))
        finally:
            if csrf:
                try:
                    sess.delete(f"https://{host}/api/session", headers={"X-CSRFTOKEN": csrf}, timeout=4)
                except Exception:
                    pass
            sess.close()

    async def _serve_cdrom(self, host: str, qsid: str, token: str,
                           iso_path: str, iso_name: str, size_mb: float, total_sectors: int) -> None:
        ctx = ssl._create_unverified_context()
        instance = 0
        bytes_read = 0
        read_ops = 0
        first_tur = True
        started_at = time.time()
        last_ui_push = 0.0
        rx_buf = bytearray()

        with open(iso_path, "rb") as fh:
            async with websockets.connect(
                f"wss://{host}/cd-server",
                ssl=ctx,
                subprotocols=["binary"],
                extra_headers={"Cookie": f"QSESSIONID={qsid}"},
                origin=f"https://{host}",
                compression=None,
                max_size=4 * 1024 * 1024,
                open_timeout=10,
                ping_interval=None,
            ) as ws:
                # 1. AUTH_CMD (0xF2)
                auth_buf = bytearray(IUSB_SCSI_PKT_SIZE + IUSB_HEADER_LEN + 98 + 1)
                auth_buf[41] = OP_AUTH_CMD
                auth_buf[62] = 0
                tb = token.encode("ascii", errors="ignore")
                auth_buf[63:63 + len(tb)] = tb
                await ws.send(_pack_iusb(auth_buf, 0))

                # 2. DEVICE_INFO (0xF8)
                info_buf = bytearray(IUSB_SCSI_PKT_SIZE - IUSB_HEADER_LEN + 260 + 1)
                info_buf[41] = OP_DEVICE_INFO
                struct.pack_into("<I", info_buf, 62, H5VIEWER_CLIENT)
                fn_b = (iso_name[:250] + "\x00").encode("utf-8", errors="ignore")
                info_buf[66:66 + len(fn_b)] = fn_b
                await ws.send(_pack_iusb(info_buf, 0))

                async def next_iusb_pkt(wait_sec: float = 0.4) -> bytes | None:
                    while True:
                        if len(rx_buf) >= IUSB_HEADER_LEN:
                            if rx_buf[:8] != b"IUSB    ":
                                idx = rx_buf.find(b"IUSB    ", 1)
                                if idx < 0:
                                    rx_buf.clear()
                                    continue
                                del rx_buf[:idx]
                            dlen = struct.unpack_from("<I", rx_buf, 12)[0]
                            need = IUSB_HEADER_LEN + dlen
                            if len(rx_buf) >= need:
                                pkt = bytes(rx_buf[:need])
                                del rx_buf[:need]
                                return pkt
                        try:
                            chunk = await asyncio.wait_for(ws.recv(), timeout=wait_sec)
                        except asyncio.TimeoutError:
                            return None
                        if isinstance(chunk, str):
                            chunk = chunk.encode("latin-1", errors="ignore")
                        rx_buf.extend(chunk)

                # 等待认证 ACK
                ack = await next_iusb_pkt(wait_sec=6.0)
                if ack is None or len(ack) < 63 or ack[41] != OP_REDIR_ACK:
                    raise RuntimeError("未收到 BMC cd-server 握手确认")
                instance = ack[23]
                conn_status = ack[62]
                msg = ACK_MESSAGES.get(conn_status, f"连接状态码 {conn_status}")
                if conn_status not in (1, 27, 28):
                    other_ip = ack[63:108].split(b"\x00")[0].decode("ascii", errors="ignore").strip()
                    if other_ip:
                        msg += f" (占用端: {other_ip})"
                    raise RuntimeError(msg)

                self._emit(VMediaStatus(True, f"{msg} - 等待主机读取", iso_name, size_mb, total_sectors, 0, 0, started_at))

                # SCSI 请求处理循环
                while not self._stop_evt.is_set():
                    pkt = await next_iusb_pkt(wait_sec=0.35)
                    if pkt is None:
                        continue
                    if len(pkt) < 52:
                        continue

                    op = pkt[41]
                    if op == OP_KILL_REDIR:
                        self._emit(VMediaStatus(False, "BMC 终止了虚拟光驱会话", iso_name, size_mb, total_sectors, bytes_read, read_ops))
                        return
                    if op == OP_DISCONNECT:
                        self._emit(VMediaStatus(False, "BMC 媒体服务已断开/重启", iso_name, size_mb, total_sectors, bytes_read, read_ops))
                        return
                    if op == OP_KEEP_ALIVE:
                        ka = bytearray(IUSB_SCSI_PKT_SIZE)
                        ka[41] = OP_KEEP_ALIVE
                        await ws.send(_pack_iusb(ka, instance))
                        continue

                    out = bytearray(IUSB_SCSI_HDR_LEN)
                    copy_len = min(len(pkt), IUSB_SCSI_HDR_LEN)
                    out[:copy_len] = pkt[:copy_len]
                    payload = b""

                    if op == SCSI_TEST_UNIT_READY:
                        if first_tur:
                            first_tur = False
                            _set_scsi_status(out, 1, 6, 40, 0)  # MEDIUM_CHANGE
                        else:
                            _set_scsi_status(out, 0, 0, 0, 0)
                    elif op == SCSI_READ_CAPACITY:
                        payload = struct.pack(">II", max(0, total_sectors - 1), CD_BLOCK_SIZE)
                        _set_scsi_status(out, 0, 0, 0, 0)
                    elif op in (SCSI_READ_10, SCSI_READ_12):
                        lba = struct.unpack_from(">I", pkt, 43)[0]
                        n_sec = struct.unpack_from(">H", pkt, 48)[0] if op == SCSI_READ_10 else struct.unpack_from(">I", pkt, 47)[0]
                        if lba >= total_sectors or n_sec == 0:
                            _set_scsi_status(out, 1, 5, 33, 0)  # SECTOR_RANGE_ERROR
                        else:
                            want = n_sec * CD_BLOCK_SIZE
                            fh.seek(lba * CD_BLOCK_SIZE)
                            chunk = fh.read(want)
                            if len(chunk) < want:
                                chunk += b"\x00" * (want - len(chunk))
                            payload = chunk
                            bytes_read += len(chunk)
                            read_ops += 1
                            _set_scsi_status(out, 0, 0, 0, 0)
                    elif op == SCSI_READ_TOC:
                        start_trk = pkt[47]
                        alloc_len = struct.unpack_from(">H", pkt, 48)[0]
                        msf = bool(pkt[42] & 0x02)
                        payload = _build_toc(total_sectors, start_trk, msf, alloc_len)
                        _set_scsi_status(out, 0, 0, 0, 0)
                    elif op == SCSI_START_STOP_UNIT:
                        _set_scsi_status(out, 0, 0, 0, 0)
                        struct.pack_into("<I", out, 57, 0)
                        await ws.send(_pack_iusb(out, instance))
                        lba_val = struct.unpack_from("<I", pkt, 43)[0]
                        if lba_val == LBA_EJECTED:
                            self._emit(VMediaStatus(False, "宿主机已弹出虚拟光盘", iso_name, size_mb, total_sectors, bytes_read, read_ops))
                            return
                        continue
                    elif op == SCSI_MEDIUM_REMOVAL:
                        _set_scsi_status(out, 1, 5, 32, 0)  # UNSUPPORTED_COMMAND
                    else:
                        _set_scsi_status(out, 1, 5, 32, 0)

                    struct.pack_into("<I", out, 57, len(payload))
                    if payload:
                        out.extend(payload)
                    await ws.send(_pack_iusb(out, instance))

                    now = time.time()
                    if now - last_ui_push >= 0.5:
                        last_ui_push = now
                        self._emit(VMediaStatus(
                            True, f"已挂载 (运行中) | 已传输 {bytes_read / (1024 * 1024):.2f} MB",
                            iso_name, size_mb, total_sectors, bytes_read, read_ops, started_at,
                        ))

                # 主动卸载 -> 发 MEDIA_SESSION_DISCONNECT (0xF7)
                disc = bytearray(IUSB_SCSI_PKT_SIZE)
                disc[41] = OP_DISCONNECT
                try:
                    await ws.send(_pack_iusb(disc, instance))
                except Exception:
                    pass
                self._emit(VMediaStatus(False, "已卸载虚拟光驱", iso_name, size_mb, total_sectors, bytes_read, read_ops))
