"""TYAN S8030GM2NE (BMC v6.02) Redfish & Legacy REST 统一管理客户端.

覆盖所有基于 HTTPS (443) 的进阶管理能力:
- 远程 BIOS 属性读写 (Redfish /Systems/Self/Bios + /Bios/SD + BiosAttributeRegistry)
- 完整硬件资产清单 (CPU / 8通道内存 / NVMe & SATA 存储 / PCIe 在位设备)
- 前面板物理按键锁 (/api/sys-settings/fp-lock)
- 在线会话查看与踢出 (/api/settings/service-sessions) + 服务端口列表 (/api/settings/services)
- 崩溃前自动录屏开关与录像下载 (/api/settings/video/pre-event, /api/logs/video*)
- 远程虚拟介质配置与启停 (NFS / CIFS / HTTP, /api/settings/media/*)
- 审计日志与 BMC 系统日志 (/api/logs/audit, /api/logs/system)
- 网络 / NTP 时钟 / SSL 证书 / 用户与改密 / IP 防火墙
- 配置备份还原与带外固件升级状态机 (/api/maintenance/*)
"""

from __future__ import annotations

import datetime
import gzip
import json
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


@dataclass
class BiosAttrItem:
    name: str
    display_name: str
    help_text: str
    attr_type: str       # Enumeration / Integer / Boolean / String
    current: Any
    pending: Any
    read_only: bool
    allowed_values: list[str]
    lower_bound: int | None = None
    upper_bound: int | None = None

    @property
    def category(self) -> str:
        n = self.name.upper()
        if n.startswith(("PCIE", "PCIS", "OPROM")):
            return "PCIe与拆分"
        if n.startswith(("HWHLT", "IPMI", "REDF")):
            return "硬件监控与BMC"
        if "MEM" in n or "DRAM" in n or "DFCMN" in n:
            return "内存与NUMA"
        if n.startswith(("CPU", "CBS", "ACPI")):
            return "CPU与功耗"
        if n.startswith(("CSM", "SETUP", "USB", "NWSK")):
            return "启动与外设"
        return "其它"


class BMCRestClient:
    """线程安全的 S8030 Redfish + Legacy REST 客户端."""

    def __init__(self, host: str, user: str, password: str, timeout: float = 15.0) -> None:
        self.host = host.strip()
        self.user = user.strip()
        self.password = password
        self.timeout = timeout
        self._lock = threading.Lock()
        self._rf = requests.Session()
        self._rf.verify = False
        self._rf.auth = (self.user, self.password)
        self._leg = requests.Session()
        self._leg.verify = False
        self._csrf = ""
        self._bios_reg_cache: dict[str, dict[str, Any]] | None = None

    def close(self) -> None:
        with self._lock:
            if self._csrf:
                try:
                    self._leg.delete(
                        f"https://{self.host}/api/session",
                        headers={"X-CSRFTOKEN": self._csrf}, timeout=4,
                    )
                except Exception:
                    pass
                self._csrf = ""
            self._leg.close()
            self._rf.close()

    def _rf_get(self, path: str) -> dict[str, Any]:
        r = self._rf.get(f"https://{self.host}{path}", timeout=self.timeout)
        if r.status_code == 404:
            raise FileNotFoundError(f"Redfish 资源不存在 (404): {path}")
        r.raise_for_status()
        raw = r.content
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        return json.loads(raw.decode("utf-8", errors="replace"))

    def _rf_patch(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        r = self._rf.patch(f"https://{self.host}{path}", json=payload, timeout=self.timeout)
        if r.status_code >= 400:
            raise RuntimeError(f"Redfish PATCH 失败 ({r.status_code}): {r.text[:240]}")
        return r.json() if r.content else {}

    def _ensure_legacy_locked(self) -> None:
        if self._csrf:
            return
        r = self._leg.post(
            f"https://{self.host}/api/session",
            data={"username": self.user, "password": self.password},
            timeout=self.timeout,
        )
        r.raise_for_status()
        js = r.json()
        self._csrf = js.get("CSRFToken", "")
        if not self._csrf:
            raise RuntimeError("Legacy REST 登录失败，未返回 CSRFToken")

    def _api(self, method: str, path: str, json_body: Any = None,
             files: Any = None, data: Any = None, stream: bool = False) -> requests.Response:
        with self._lock:
            for attempt in range(2):
                self._ensure_legacy_locked()
                r = self._leg.request(
                    method, f"https://{self.host}{path}",
                    headers={"X-CSRFTOKEN": self._csrf},
                    json=json_body, files=files, data=data,
                    timeout=60.0 if files else self.timeout,
                    stream=stream,
                )
                if r.status_code == 401 and attempt == 0:
                    self._csrf = ""
                    continue
                if r.status_code >= 400:
                    raise RuntimeError(f"API {method} {path} 失败 ({r.status_code}): {r.text[:240]}")
                return r
        raise RuntimeError(f"API {method} {path} 鉴权失败")

    # --- 1. 远程 BIOS 设置 ---

    def _load_bios_registry(self) -> dict[str, dict[str, Any]]:
        if self._bios_reg_cache is not None:
            return self._bios_reg_cache
        meta: dict[str, dict[str, Any]] = {}
        try:
            regs = self._rf_get("/redfish/v1/Registries")
            for m in regs.get("Members", []):
                oid = m.get("@odata.id", "")
                if "bios" in oid.lower():
                    rd = self._rf_get(oid)
                    for loc in rd.get("Location", []):
                        uri = loc.get("Uri")
                        if uri:
                            reg_json = self._rf_get(uri)
                            for a in reg_json.get("RegistryEntries", {}).get("Attributes", []):
                                an = a.get("AttributeName")
                                if an:
                                    meta[an] = a
                            break
        except Exception:
            pass
        self._bios_reg_cache = meta
        return meta

    def get_bios_attributes(self) -> list[BiosAttrItem]:
        try:
            cur_doc = self._rf_get("/redfish/v1/Systems/Self/Bios")
        except FileNotFoundError:
            raise RuntimeError("BIOS 数据未同步 (404)，请将主机冷启动完成一次 POST 后重试")
        cur_attrs = cur_doc.get("Attributes", {})
        pend_attrs: dict[str, Any] = {}
        try:
            sd_doc = self._rf_get("/redfish/v1/Systems/Self/Bios/SD")
            pend_attrs = sd_doc.get("Attributes", {})
        except Exception:
            pass
        reg = self._load_bios_registry()
        items: list[BiosAttrItem] = []
        for k in sorted(cur_attrs.keys()):
            if k == "MAPIDS":
                continue
            info = reg.get(k, {})
            allowed = [str(v.get("ValueName", "")) for v in info.get("Value", []) if isinstance(v, dict)]
            cur_v = cur_attrs.get(k)
            pend_v = pend_attrs.get(k, cur_v)
            atype = info.get("Type") or (
                "Boolean" if isinstance(cur_v, bool)
                else ("Integer" if isinstance(cur_v, int) else ("Enumeration" if allowed else "String"))
            )
            items.append(BiosAttrItem(
                name=k,
                display_name=info.get("DisplayName") or k,
                help_text=info.get("HelpText") or "",
                attr_type=atype,
                current=cur_v,
                pending=pend_v,
                read_only=bool(info.get("ReadOnly", False)),
                allowed_values=allowed,
                lower_bound=info.get("LowerBound"),
                upper_bound=info.get("UpperBound"),
            ))
        return items

    def patch_bios_attributes(self, changes: dict[str, Any]) -> None:
        if not changes:
            raise ValueError("没有待提交的 BIOS 修改项")
        self._rf_patch("/redfish/v1/Systems/Self/Bios/SD", {"Attributes": changes})

    # --- 2. 完整硬件资产清单 ---

    def get_inventory(self) -> dict[str, list[dict[str, str]]]:
        inv: dict[str, list[dict[str, str]]] = {"cpu": [], "memory": [], "storage": [], "pcie": []}
        try:
            procs = self._rf_get("/redfish/v1/Systems/Self/Processors")
            for m in procs.get("Members", []):
                p = self._rf_get(m["@odata.id"])
                pid = p.get("ProcessorId", {}) or {}
                model = (p.get("Model") or pid.get("EffectiveFamily") or p.get("Name") or "").strip()
                cores = p.get("TotalCores") or (p.get("Links", {}) or {}).get("ConnectedProcessors@odata.count", "-")
                inv["cpu"].append({
                    "slot": p.get("Id", "CPU0"),
                    "model": model,
                    "detail": f"{cores} 核 | Max {p.get('MaxSpeedMHz', '-')} MHz | {p.get('Manufacturer', '')}",
                })
        except Exception:
            pass

        try:
            mems = self._rf_get("/redfish/v1/Systems/Self/Memory")
            for m in mems.get("Members", []):
                d = self._rf_get(m["@odata.id"])
                cap_gib = round(int(d.get("CapacityMiB") or 0) / 1024, 1)
                spd = d.get("OperatingSpeedMhz") or (d.get("AllowedSpeedsMHz") or ["-"])[0]
                inv["memory"].append({
                    "slot": d.get("DeviceLocator") or d.get("Id", ""),
                    "model": f"{cap_gib:g} GiB {d.get('BaseModuleType', 'DIMM')} @ {spd} MHz",
                    "detail": f"{d.get('Manufacturer', '-')} | PN: {d.get('PartNumber', '-')} | SN: {d.get('SerialNumber', '-')}",
                })
        except Exception:
            pass

        try:
            st = self._rf_get("/redfish/v1/Systems/Self/Storage")
            for m in st.get("Members", []):
                unit = self._rf_get(m["@odata.id"])
                for ctrl in unit.get("StorageControllers", []):
                    mdl = str(ctrl.get("Model") or "").strip()
                    if mdl and mdl != "Not Available":
                        inv["storage"].append({
                            "slot": ctrl.get("Name", "Controller"),
                            "model": mdl,
                            "detail": f"FW: {ctrl.get('FirmwareVersion', '-')} | SN: {ctrl.get('SerialNumber', '-')} | {ctrl.get('SpeedGbps', '-')} Gbps",
                        })
                for drv in unit.get("Drives", []):
                    try:
                        dd = self._rf_get(drv["@odata.id"])
                        cap_gb = round(int(dd.get("CapacityBytes") or 0) / (1000 ** 3), 1)
                        inv["storage"].append({
                            "slot": dd.get("Id", "Drive"),
                            "model": str(dd.get("Model") or dd.get("Name") or "").strip(),
                            "detail": f"{cap_gb:g} GB | {dd.get('Protocol', '-')} | SN: {dd.get('SerialNumber', '-')}",
                        })
                    except Exception:
                        pass
        except Exception:
            pass

        try:
            sys_d = self._rf_get("/redfish/v1/Systems/Self")
            for ref in sys_d.get("PCIeDevices", [])[:30]:
                try:
                    pd = self._rf_get(ref["@odata.id"])
                    if (pd.get("Status") or {}).get("State") == "Absent":
                        continue
                    inv["pcie"].append({
                        "slot": pd.get("Id", ""),
                        "model": str(pd.get("Model") or pd.get("Name") or ""),
                        "detail": f"{pd.get('Manufacturer') or '-'} | {pd.get('DeviceType') or '-'}",
                    })
                except Exception:
                    pass
        except Exception:
            pass
        return inv

    # --- 3. 前面板锁 / 会话踢出 / 崩溃录屏 / 远程介质 ---

    def get_fp_lock(self) -> bool:
        return bool(self._api("GET", "/api/sys-settings/fp-lock").json().get("lock_state", 0))

    def set_fp_lock(self, locked: bool) -> None:
        self._api("PUT", "/api/sys-settings/fp-lock", json_body={"lock_state": 1 if locked else 0})

    def get_active_sessions(self) -> list[dict[str, Any]]:
        data = self._api("GET", "/api/settings/service-sessions").json()
        return data if isinstance(data, list) else []

    def kill_session(self, session_id: int) -> None:
        self._api("DELETE", f"/api/settings/service-sessions/{int(session_id)}")

    def get_services(self) -> list[dict[str, Any]]:
        data = self._api("GET", "/api/settings/services").json()
        return data if isinstance(data, list) else []

    def get_preevent_cfg(self) -> dict[str, Any]:
        return self._api("GET", "/api/settings/video/pre-event").json()

    def set_preevent_cfg(self, enable: bool, duration: int = 10, fps: int = 1, quality: int = 0) -> None:
        cur = self.get_preevent_cfg()
        cur.update({
            "enable": 1 if enable else 0,
            "video_duration": max(1, min(60, int(duration))),
            "fps": max(1, min(4, int(fps))),
            "video_quality": int(quality),
        })
        self._api("PUT", "/api/settings/video/pre-event", json_body=cur)

    def list_crash_videos(self) -> list[dict[str, Any]]:
        data = self._api("GET", "/api/logs/video").json()
        return data if isinstance(data, list) else []

    def download_crash_video(self, filename: str, save_path: str) -> int:
        r = self._api("GET", f"/video/{filename}", stream=True)
        total = 0
        with open(save_path, "wb") as fh:
            for chunk in r.iter_content(65536):
                if chunk:
                    fh.write(chunk)
                    total += len(chunk)
        return total

    def get_media_general(self) -> dict[str, Any]:
        return self._api("GET", "/api/settings/media/general").json()

    def set_remote_media_cd(self, enable: bool, share_type: str, server: str,
                            src_path: str, image_name: str, user: str = "", pw: str = "") -> None:
        cur = self.get_media_general()
        cur.update({
            "remote_media_support": 1 if enable else 0,
            "mount_cd": 1 if enable else 0,
            "cd_remote_share_type": share_type.lower(),
            "cd_remote_server_address": server.strip(),
            "cd_remote_source_path": src_path.strip(),
            "cd_image_name": image_name.strip(),
            "cd_remote_user_name": user.strip(),
            "cd_remote_password": pw,
        })
        self._api("PUT", "/api/settings/media/general", json_body=cur)

    def start_remote_cd(self, image_name: str) -> None:
        self._api("POST", "/api/settings/media/remote/start-media",
                  json_body={"image_name": image_name.strip(), "media_type": 1})

    def stop_remote_cd(self, image_name: str) -> None:
        self._api("POST", "/api/settings/media/remote/stop-media",
                  json_body={"image_name": image_name.strip(), "media_type": 1})

    # --- 4. 审计与系统日志 ---

    def _fmt_logs(self, rows: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
        tz8 = datetime.timezone(datetime.timedelta(hours=8))
        out: list[tuple[str, str, str]] = []
        for item in reversed(rows[-200:]):
            ts = int(item.get("timestamp") or 0)
            dt = datetime.datetime.fromtimestamp(ts, tz=tz8).strftime("%Y-%m-%d %H:%M:%S") if ts else "-"
            out.append((str(item.get("id", "")), dt, str(item.get("message", "")).strip()))
        return out

    def get_audit_logs(self) -> list[tuple[str, str, str]]:
        data = self._api("GET", "/api/logs/audit").json()
        return self._fmt_logs(data if isinstance(data, list) else [])

    def get_system_logs(self) -> list[tuple[str, str, str]]:
        data = self._api("GET", "/api/logs/system").json()
        return self._fmt_logs(data if isinstance(data, list) else [])

    # --- 5. 网络 / NTP / SSL / 用户 / 防火墙 ---

    def get_network(self) -> list[dict[str, Any]]:
        data = self._api("GET", "/api/settings/network").json()
        return data if isinstance(data, list) else []

    def update_network(self, iface_cfg: dict[str, Any]) -> None:
        iid = iface_cfg.get("id", 1)
        self._api("PUT", f"/api/settings/network/{iid}", json_body=iface_cfg)

    def get_datetime_ntp(self) -> dict[str, Any]:
        return self._api("GET", "/api/settings/date-time").json()

    def update_datetime_ntp(self, primary_ntp: str, secondary_ntp: str, auto_ntp: bool, tz: str) -> None:
        cur = self.get_datetime_ntp()
        cur.update({
            "primary_ntp": primary_ntp.strip(),
            "secondary_ntp": secondary_ntp.strip(),
            "ntp_auto_date": 1 if auto_ntp else 0,
            "timezone": tz.strip() or "Asia/Shanghai",
            "timestamp": int(time.time()),
        })
        self._api("PUT", "/api/settings/date-time", json_body=cur)

    def get_ssl_info(self) -> dict[str, Any]:
        return self._api("GET", "/api/settings/ssl/certificate-info").json()

    def upload_ssl_cert(self, cert_path: str, key_path: str) -> None:
        with open(cert_path, "rb") as fc, open(key_path, "rb") as fk:
            self._api("POST", "/api/settings/ssl/certificate",
                      files={"new_certificate": fc, "new_private_key": fk})

    def get_users(self) -> list[dict[str, Any]]:
        data = self._api("GET", "/api/settings/users").json()
        return data if isinstance(data, list) else []

    def change_user_password(self, user_obj: dict[str, Any], new_password: str) -> None:
        payload = dict(user_obj)
        payload["change_password"] = 1
        payload["password"] = new_password
        payload["confirm_password"] = new_password
        uid = payload.get("id") or payload.get("userid")
        self._api("PUT", f"/api/settings/users/{uid}", json_body=payload)

    def get_firewall_rules(self) -> list[dict[str, Any]]:
        data = self._api("GET", "/api/settings/firewall").json()
        return data if isinstance(data, list) else []

    def add_firewall_ip_rule(self, start_ip: str, end_ip: str, allow: bool = False) -> None:
        self._api("POST", "/api/settings/firewall", json_body={
            "type": "ip", "ip_version": 4, "rule": "allow" if allow else "block",
            "ip_start": start_ip.strip(), "ip_end": end_ip.strip() or start_ip.strip(),
            "timeout": 0,
        })

    def delete_firewall_rule(self, rule_id: int) -> None:
        self._api("DELETE", f"/api/settings/firewall/{int(rule_id)}")

    # --- 6. 固件版本 / 配置备份 / 带外升级 ---

    def get_firmware_versions(self) -> tuple[str, str]:
        bmc = self._api("GET", "/api/firmware-info").json()
        bios = self._api("GET", "/api/firmware-info-bios").json()
        bmc_str = f"v{bmc.get('fw_ver', '?')} (Product {bmc.get('prod_id', '?')})"
        bios_str = f"{str(bios.get('fw_ver', '?')).strip()} ({str(bios.get('fw_date', '')).strip()})"
        return (bmc_str, bios_str)

    def download_config_backup(self, save_path: str) -> int:
        self._api("PUT", "/api/maintenance/backup_config", json_body={
            "id": 1, "kvm": 1, "network": 1, "ipmi": 1, "ntp": 1, "authentication": 1, "syslog": 1,
        })
        r = self._api("GET", "/api/maintenance/backup_config", stream=True)
        raw = r.content
        with open(save_path, "wb") as fh:
            fh.write(raw)
        return len(raw)

    def flash_bmc_firmware(self, ima_path: str, preserve_config: bool,
                           on_progress: Callable[[str], None]) -> None:
        size = os.path.getsize(ima_path)
        if size not in (32 * 1024 * 1024, 64 * 1024 * 1024):
            raise ValueError(f"镜像大小异常 ({size / (1024 * 1024):.2f} MiB)，S8030 标准镜像应为 64 MiB (或老版 32 MiB)")
        on_progress("1/4 正在上传固件镜像到 BMC...")
        with open(ima_path, "rb") as fh:
            self._api("POST", "/api/maintenance/firmware/firmware", files={"fwimage": (os.path.basename(ima_path), fh)})
        on_progress("2/4 正在校验固件签名与分区...")
        ver = self._api("GET", "/api/maintenance/firmware/verification").json()
        on_progress(f"校验返回: {ver}，3/4 启动刷写...")
        self._api("PUT", "/api/maintenance/firmware/upgrade", json_body={
            "preserve_config": 1 if preserve_config else 0, "flash_status": 1,
        })
        for _ in range(180):
            time.sleep(2.0)
            try:
                pr = self._api("GET", "/api/maintenance/firmware/flash-progress").json()
                on_progress(f"4/4 刷写进度: {pr.get('action', '')} {pr.get('progress', '')} (state={pr.get('state', '')})")
                if str(pr.get("state", "")) in ("2", "completed", "done") or "100" in str(pr.get("progress", "")):
                    return
            except Exception:
                on_progress("BMC 正在重启生效中，请等待约 1~2 分钟后重新连接...")
                return
