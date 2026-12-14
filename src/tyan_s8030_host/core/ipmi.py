"""TYAN S8030GM2NE (BMC v4.11 ~ v6.02) 纯 Python IPMI v2.0 (RMCP+ UDP 623) 协议引擎.

涵盖已实机验证的标准 IPMI 2.0 命令与 TYAN NetFn 0x2E OEM 命令:
- 风扇/温控: 0x2e 0x44/0x45 (单路PWM), 0x2e 0x40/0x41 (FSC全局开关), 0x2e 0x48/0x49 (Floor Duty)
- 硬件开关:  0x2e 0x60/0x61 (蜂鸣器写EEPROM), 0x2e 0x30/0x31 (PSU数), 0x2e 0x32/0x33 (PSU冷冗余),
            0x2e 0x62/0x63 (机箱入侵), 0x2e 0x90/0x91 (开机Logo), 0x2e 0x92/0x93 (板载VGA)
- 传感器:    0x0a 0x23 (动态SDR解析), 0x04 0x2d (实时读数), 0x04 0x27/0x26 (阈值读写)
- 机箱/电源: 0x00 0x01/0x02/0x04/0x06/0x08/0x09 (电源/来电策略/UID灯/下次引导), 0x2c 0x02 (DCMI功耗)
- 日志/资产: 0x0a 0x40/0x42/0x43/0x49 (SEL读取/清空), 0x0a 0x10/0x11 (FRU), 0x06 0x01/0x02/0x03/0x04
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import math
import os
import socket
import struct
import threading
from dataclasses import dataclass

TYAN_IANA = bytes((0xFD, 0x19, 0x00))
FAN_RPM_STEP = 138
DEFAULT_HOST = "192.168.1.100"
DEFAULT_USER = "root"
DEFAULT_PASS = ""

SENSOR_TYPE_NAMES: dict[int, str] = {
    0x01: "温度",
    0x02: "电压",
    0x03: "电流",
    0x04: "风扇",
    0x05: "物理安全",
    0x07: "处理器",
    0x08: "电源",
    0x09: "电源单元",
    0x0B: "功耗",
    0x0C: "内存",
    0x0F: "固件进度",
    0x10: "事件日志",
    0x12: "系统事件",
    0x22: "ACPI状态",
    0x2C: "FRU状态",
}

UNIT_NAMES: dict[int, str] = {
    0: "",
    1: "°C",
    4: "V",
    5: "A",
    6: "W",
    18: "RPM",
}

THRESH_EVENT_OFFSETS: dict[int, str] = {
    0: "低于下限(LNC)",
    1: "低于下限(LNC高)",
    2: "低于严重下限(LCR)",
    3: "低于严重下限(LCR高)",
    4: "低于不可恢复下限(LNR)",
    5: "低于不可恢复下限(LNR高)",
    6: "超过上限(UNC低)",
    7: "超过上限(UNC)",
    8: "超过严重上限(UCR低)",
    9: "超过严重上限(UCR)",
    10: "超过不可恢复上限(UNR低)",
    11: "超过不可恢复上限(UNR)",
}

BOOT_DEVICE_LABELS: tuple[tuple[int, str], ...] = (
    (0x00, "无覆盖 (按 BIOS 默认顺序)"),
    (0x01, "PXE 网络启动"),
    (0x02, "本地硬盘 (HDD)"),
    (0x05, "光驱 / 虚拟 CD-DVD"),
    (0x06, "进入 BIOS Setup"),
)

RESTORE_POLICY_LABELS: tuple[tuple[int, str], ...] = (
    (0x00, "保持关机 (Always Off)"),
    (0x01, "恢复断电前状态 (Restore Previous)"),
    (0x02, "来电自动开机 (Always On)"),
)

PSU_CR_LABELS: tuple[tuple[int, str], ...] = (
    (0x00, "关闭 (双电源负载均衡)"),
    (0x01, "开启冷冗余 (PSU0 主 / PSU1 备)"),
    (0x02, "开启冷冗余 (PSU1 主 / PSU0 备)"),
)


@dataclass(frozen=True)
class FanChannel:
    pwm_id: int
    short_name: str
    label: str
    sensor_num: int | None


CHANNELS: tuple[FanChannel, ...] = (
    FanChannel(0x00, "CPU", "CPU_FAN (PWM0)", 96),
    FanChannel(0x01, "RSV", "保留 / CPU1_FAN (PWM1)", None),
    FanChannel(0x02, "F1", "SYS_FAN_1 (PWM2)", 97),
    FanChannel(0x03, "F2", "SYS_FAN_2 (PWM3)", 98),
    FanChannel(0x04, "F3", "SYS_FAN_3 (PWM4)", 99),
    FanChannel(0x05, "F4", "SYS_FAN_4 (PWM5)", 100),
)


@dataclass(frozen=True)
class SDRSensor:
    number: int
    name: str
    sensor_type: int
    unit_code: int
    is_full: bool
    m: int = 1
    b: int = 0
    rexp: int = 0
    bexp: int = 0
    linear_type: int = 0

    @property
    def category(self) -> str:
        return SENSOR_TYPE_NAMES.get(self.sensor_type, f"0x{self.sensor_type:02X}")

    @property
    def unit(self) -> str:
        return UNIT_NAMES.get(self.unit_code, "")

    def raw_to_value(self, raw: int) -> float:
        val = (self.m * raw + self.b * (10 ** self.bexp)) * (10 ** self.rexp)
        return val

    def value_to_raw(self, value: float) -> int:
        if self.m == 0:
            return 0
        scaled = value / (10 ** self.rexp) - self.b * (10 ** self.bexp)
        return max(0, min(255, int(round(scaled / self.m))))

    def format_value(self, raw: int) -> str:
        val = self.raw_to_value(raw)
        if self.unit_code == 4:
            return f"{val:.3f} V"
        if abs(val - round(val)) < 1e-6:
            return f"{int(round(val))} {self.unit}".strip()
        return f"{val:.2f} {self.unit}".strip()


@dataclass
class SensorReading:
    sdr: SDRSensor
    available: bool
    raw: int
    value_text: str
    alert_mask: int
    lcr_raw: int | None = None
    ucr_raw: int | None = None
    discrete_bits: int = 0

    @property
    def is_alert(self) -> bool:
        return self.available and self.sdr.is_full and bool(self.alert_mask & 0x3F)

    @property
    def status_text(self) -> str:
        if not self.available:
            return "无设备"
        if not self.sdr.is_full:
            if self.sdr.sensor_type == 0x08:
                if self.discrete_bits & 0x0A:
                    return "断电/故障"
                if self.discrete_bits & 0x01:
                    return "正常在位"
            return f"0x{self.discrete_bits:04X}"
        if self.alert_mask & 0x24:
            return "不可恢复(NR)"
        if self.alert_mask & 0x12:
            return "严重告警(CR)"
        if self.alert_mask & 0x09:
            return "预警(NC)"
        return "正常"


@dataclass
class ChannelSnapshot:
    pwm_id: int
    mode: int          # 0=自动, 1=手动
    duty: int          # 0..100 (%)
    rpm: int | None
    alert: bool


@dataclass
class QuickTelemetry:
    channels: list[ChannelSnapshot]
    psu0_fan: int | None
    psu1_fan: int | None
    cpu_temp: int | None
    max_dimm_temp: int | None
    max_mosfet_temp: int | None
    inlet_temp: int | None
    power_watts: int | None
    chassis_on: bool | None
    fsc_enabled: bool | None
    floor_enabled: bool | None
    floor_duty: int | None
    beeper_enabled: bool | None
    fp_power_disabled: bool | None = None
    fp_reset_disabled: bool | None = None


@dataclass
class OEMConfigSnapshot:
    beeper_enabled: bool
    psu_num: int
    psu_cr_mode: int
    chassis_intrusion: bool
    vga_enabled: bool
    boot_logo: bool
    upnp_enabled: bool
    cpu_tdp_watts: int
    fsc_enabled: bool
    floor_enabled: bool
    floor_duty: int
    restore_policy: int
    chassis_on: bool
    fp_power_disabled: bool
    fp_reset_disabled: bool
    boot_dev: int
    boot_uefi: bool
    boot_valid: bool
    fw_version: str
    board_model: str
    board_mfg: str
    board_serial: str
    self_test_ok: bool


@dataclass
class SELEntry:
    record_id: int
    timestamp_str: str
    sensor_name: str
    sensor_num: int
    event_desc: str
    direction: str
    detail_hex: str
    is_critical: bool


def _ipmi_checksum(data: bytes) -> int:
    return (-sum(data)) & 0xFF


def _build_ipmb(netfn: int, cmd: int, data: bytes, seq: int) -> bytes:
    hdr = bytes((0x20, (netfn & 0x3F) << 2))
    hdr += bytes((_ipmi_checksum(hdr),))
    body = bytes((0x81, (seq & 0x3F) << 2, cmd)) + data
    body += bytes((_ipmi_checksum(body),))
    return hdr + body


def _parse_fru_board_area(raw: bytes) -> tuple[str, str, str]:
    """解析 IPMI FRU Common Header -> Board Info Area (厂商 / 型号 / 序列号)."""
    if len(raw) < 16 or raw[0] != 0x01:
        return ("", "", "")
    board_off = raw[3] * 8
    if board_off == 0 or board_off + 8 >= len(raw):
        return ("", "", "")
    pos = board_off + 6  # skip version(1), len(1), lang(1), mfg_date(3)
    fields: list[str] = []
    for _ in range(5):
        if pos >= len(raw):
            break
        tl = raw[pos]
        pos += 1
        if tl == 0xC1:
            break
        flen = tl & 0x3F
        chunk = raw[pos:pos + flen]
        pos += flen
        fields.append(chunk.decode("ascii", errors="ignore").strip())
    mfg = fields[0] if len(fields) > 0 else ""
    prod = fields[1] if len(fields) > 1 else ""
    serial = fields[2] if len(fields) > 2 else ""
    return (mfg, prod, serial)


class IPMIClient:
    """线程安全的 RMCP+ (Cipher Suite 1) IPMI 客户端."""

    def __init__(self, host: str, user: str, password: str, timeout: float = 3.0) -> None:
        self.host = host.strip()
        self.user = user.encode("utf-8")
        self.password = password.encode("utf-8")
        self.timeout = timeout
        self._lock = threading.Lock()
        self._sock: socket.socket | None = None
        self._m_sid = 0
        self._c_sid = 0
        self._seq = 1
        self._k1 = b""
        self._sdr_cache: list[SDRSensor] = []
        self._sdr_by_num: dict[int, SDRSensor] = {}
        self._thresh_cache: dict[int, tuple[int | None, int | None]] = {}

    def _ensure_socket(self) -> socket.socket:
        if self._sock is None:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._sock.settimeout(self.timeout)
        return self._sock

    def _send_rmcp(self, payload_type: int, payload: bytes, sid: int = 0,
                   seq: int = 0, auth: bool = False) -> bytes:
        sock = self._ensure_socket()
        pt = payload_type | (0x40 if auth else 0x00)
        hdr = struct.pack("<BBIIH", 0x06, pt, sid, seq, len(payload))
        rmcp = b"\x06\x00\xff\x07"
        if auth:
            base = hdr + payload
            pad = (4 - ((len(base) + 2) % 4)) % 4
            trailer = (b"\xff" * pad) + bytes((pad, 0x07))
            mac = hmac.new(self._k1, base + trailer, hashlib.sha1).digest()[:12]
            pkt = rmcp + base + trailer + mac
        else:
            pkt = rmcp + hdr + payload
        sock.sendto(pkt, (self.host, 623))
        resp, _ = sock.recvfrom(4096)
        if len(resp) < 16 or resp[4] != 0x06:
            raise RuntimeError("无效的 RMCP+ 响应报文")
        rlen = struct.unpack("<H", resp[14:16])[0]
        return resp[16:16 + rlen]

    def _open_locked(self) -> None:
        self._close_locked()
        self._c_sid = struct.unpack("<I", os.urandom(4))[0] or 0x10203040
        self._seq = 1

        open_req = (
            struct.pack("<BBHI", 0x01, 0x04, 0x0000, self._c_sid)
            + struct.pack("<BBBBI", 0x00, 0x00, 0x00, 0x08, 0x01)
            + struct.pack("<BBBBI", 0x01, 0x00, 0x00, 0x08, 0x01)
            + struct.pack("<BBBBI", 0x02, 0x00, 0x00, 0x08, 0x00)
        )
        r1 = self._send_rmcp(0x10, open_req)
        if len(r1) < 12 or r1[1] != 0x00:
            raise RuntimeError(f"OpenSession 失败 (code=0x{r1[1]:02x})")
        self._m_sid = struct.unpack("<I", r1[8:12])[0]

        rc = os.urandom(16)
        role = 0x14
        rakp1 = (
            struct.pack("<B3xI", 0x02, self._m_sid)
            + rc
            + struct.pack("<B2xB", role, len(self.user))
            + self.user
        )
        r2 = self._send_rmcp(0x12, rakp1)
        if len(r2) < 40 or r2[1] != 0x00:
            raise RuntimeError(f"RAKP2 鉴权失败 (code=0x{r2[1]:02x})，请检查账号密码")
        rm = r2[8:24]

        kg = self.password.ljust(20, b"\x00")[:20]
        sik_in = rc + rm + bytes((role, len(self.user))) + self.user
        sik = hmac.new(kg, sik_in, hashlib.sha1).digest()
        self._k1 = hmac.new(sik, b"\x01" * 20, hashlib.sha1).digest()

        r3_in = rm + struct.pack("<I", self._c_sid) + bytes((role, len(self.user))) + self.user
        r3_auth = hmac.new(kg, r3_in, hashlib.sha1).digest()
        r4 = self._send_rmcp(0x14, struct.pack("<BB2xI", 0x03, 0x00, self._m_sid) + r3_auth)
        if len(r4) < 8 or r4[1] != 0x00:
            raise RuntimeError(f"RAKP4 确认失败 (code=0x{r4[1]:02x})，请检查密码")

    def _raw_locked(self, netfn: int, cmd: int, data: bytes = b"") -> tuple[int, bytes]:
        if self._m_sid == 0:
            self._open_locked()
        for attempt in range(2):
            try:
                msg = _build_ipmb(netfn, cmd, data, self._seq & 0x3F)
                resp = self._send_rmcp(0x00, msg, sid=self._m_sid, seq=self._seq, auth=True)
                self._seq += 1
                if len(resp) < 8:
                    raise RuntimeError("IPMI 响应长度不足")
                return resp[6], resp[7:-1]
            except (socket.timeout, OSError, RuntimeError):
                if attempt == 0:
                    self._open_locked()
                else:
                    raise
        raise RuntimeError("IPMI 请求失败")

    def _close_locked(self) -> None:
        if self._sock is not None:
            if self._m_sid != 0:
                try:
                    msg = _build_ipmb(0x06, 0x3C, struct.pack("<I", self._m_sid), self._seq & 0x3F)
                    self._send_rmcp(0x00, msg, sid=self._m_sid, seq=self._seq, auth=True)
                except Exception:
                    pass
            try:
                self._sock.close()
            except Exception:
                pass
        self._sock = None
        self._m_sid = 0
        self._k1 = b""

    def close(self) -> None:
        with self._lock:
            self._close_locked()

    def raw(self, netfn: int, cmd: int, data: bytes = b"") -> tuple[int, bytes]:
        with self._lock:
            return self._raw_locked(netfn, cmd, data)

    def _read_sensor_raw_locked(self, sensor_num: int) -> tuple[bool, int, int, int]:
        cc, d = self._raw_locked(0x04, 0x2D, bytes((sensor_num,)))
        if cc != 0x00 or len(d) < 2:
            return (False, 0, 0, 0)
        raw_val, flags = d[0], d[1]
        if flags & 0x20:
            return (False, 0, 0, 0)
        b2 = d[2] if len(d) >= 3 else 0
        b3 = d[3] if len(d) >= 4 else 0
        return (True, raw_val, b2, b2 | (b3 << 8))

    # --- 1. 快速轮询 (风扇 + 功耗 + 温度 + 电源 + 蜂鸣器) ---

    def read_quick(self) -> QuickTelemetry:
        with self._lock:
            snaps: list[ChannelSnapshot] = []
            for ch in CHANNELS:
                cc, d = self._raw_locked(0x2E, 0x45, TYAN_IANA + bytes((ch.pwm_id,)))
                if cc != 0x00 or len(d) < 5:
                    raise RuntimeError(f"读取 PWM 0x{ch.pwm_id:02x} 失败 (cc=0x{cc:02x})")
                mode, duty = d[3], d[4]
                rpm: int | None = None
                alert = False
                if ch.sensor_num is not None:
                    avail, raw_v, thresh, _ = self._read_sensor_raw_locked(ch.sensor_num)
                    if avail:
                        rpm = raw_v * FAN_RPM_STEP
                        alert = bool(thresh & 0x3F)
                snaps.append(ChannelSnapshot(ch.pwm_id, mode, duty, rpm, alert))

            ok_p0, raw_p0, _, _ = self._read_sensor_raw_locked(113)
            ok_p1, raw_p1, _, _ = self._read_sensor_raw_locked(121)
            ok_cpu, raw_cpu, _, _ = self._read_sensor_raw_locked(1)
            ok_in, raw_in, _, _ = self._read_sensor_raw_locked(50)

            dimm_vals: list[int] = []
            for snum in range(16, 24):
                ok_d, raw_d, _, _ = self._read_sensor_raw_locked(snum)
                if ok_d:
                    dimm_vals.append(raw_d)
            mos_vals: list[int] = []
            for snum in (32, 33, 34, 35):
                ok_m, raw_m, _, _ = self._read_sensor_raw_locked(snum)
                if ok_m:
                    mos_vals.append(raw_m)

            watts: int | None = None
            cc, dp = self._raw_locked(0x2C, 0x02, b"\xDC\x01\x00\x00")
            if cc == 0x00 and len(dp) >= 3:
                watts = dp[1] | (dp[2] << 8)

            chassis_on: bool | None = None
            fp_pwr_dis: bool | None = None
            fp_rst_dis: bool | None = None
            cc, cs = self._raw_locked(0x00, 0x01)
            if cc == 0x00 and len(cs) >= 1:
                chassis_on = bool(cs[0] & 0x01)
                if len(cs) >= 4:
                    fp_pwr_dis = bool(cs[3] & 0x01)
                    fp_rst_dis = bool(cs[3] & 0x02)

            fsc_en: bool | None = None
            cc, df = self._raw_locked(0x2E, 0x41, TYAN_IANA)
            if cc == 0x00 and len(df) >= 4:
                fsc_en = bool(df[3])

            fl_en: bool | None = None
            fl_duty: int | None = None
            cc, dfl = self._raw_locked(0x2E, 0x49, TYAN_IANA)
            if cc == 0x00 and len(dfl) >= 5:
                fl_en = bool(dfl[3])
                fl_duty = dfl[4]

            beep_en: bool | None = None
            cc, db = self._raw_locked(0x2E, 0x61, TYAN_IANA + b"\x10")
            if cc == 0x00 and len(db) >= 4:
                beep_en = bool(db[3])

            return QuickTelemetry(
                channels=snaps,
                psu0_fan=(raw_p0 * 100) if ok_p0 else None,
                psu1_fan=(raw_p1 * 100) if ok_p1 else None,
                cpu_temp=raw_cpu if ok_cpu else None,
                max_dimm_temp=max(dimm_vals) if dimm_vals else None,
                max_mosfet_temp=max(mos_vals) if mos_vals else None,
                inlet_temp=raw_in if ok_in else None,
                power_watts=watts,
                chassis_on=chassis_on,
                fsc_enabled=fsc_en,
                floor_enabled=fl_en,
                floor_duty=fl_duty,
                beeper_enabled=beep_en,
                fp_power_disabled=fp_pwr_dis,
                fp_reset_disabled=fp_rst_dis,
            )

    # --- 2. PWM / FSC / Floor Duty 控制 ---

    def set_pwm_manual(self, pwm_id: int, duty: int) -> None:
        clamped = max(0, min(100, int(duty)))
        with self._lock:
            cc, _ = self._raw_locked(0x2E, 0x44, TYAN_IANA + bytes((pwm_id, 0x01, clamped)))
            if cc != 0x00:
                raise RuntimeError(f"设置 PWM 0x{pwm_id:02x} 手动 {clamped}% 失败 (cc=0x{cc:02x})")

    def set_pwm_auto(self, pwm_id: int) -> None:
        with self._lock:
            cc, _ = self._raw_locked(0x2E, 0x44, TYAN_IANA + bytes((pwm_id, 0x00, 0x00)))
            if cc != 0x00:
                raise RuntimeError(f"恢复 PWM 0x{pwm_id:02x} 自动失败 (cc=0x{cc:02x})")

    def set_fsc_enable(self, enabled: bool) -> None:
        with self._lock:
            cc, _ = self._raw_locked(0x2E, 0x40, TYAN_IANA + bytes((1 if enabled else 0,)))
            if cc != 0x00:
                raise RuntimeError(f"设置全局 FSC 失败 (cc=0x{cc:02x})")

    def set_floor_duty(self, enabled: bool, duty: int) -> None:
        clamped = max(0, min(100, int(duty)))
        with self._lock:
            cc, _ = self._raw_locked(0x2E, 0x48, TYAN_IANA + bytes((1 if enabled else 0, clamped)))
            if cc != 0x00:
                raise RuntimeError(f"设置全局 Floor Duty 失败 (cc=0x{cc:02x})")

    # --- 3. 动态全量 SDR 传感器 & 阈值读写 ---

    def _ensure_sdr_locked(self, force: bool = False) -> list[SDRSensor]:
        if self._sdr_cache and not force:
            return self._sdr_cache
        records: list[SDRSensor] = []
        rec_id = 0x0000
        seen: set[int] = set()
        while rec_id != 0xFFFF and rec_id not in seen and len(seen) < 200:
            seen.add(rec_id)
            cc, d = self._raw_locked(0x0A, 0x23, bytes((0, 0, rec_id & 0xFF, rec_id >> 8, 0, 0xFF)))
            if cc != 0x00 or len(d) < 7:
                break
            next_id = d[0] | (d[1] << 8)
            rec = d[2:]
            rtype = rec[3]
            if rtype == 0x01 and len(rec) >= 48:
                m_raw = rec[24] | ((rec[25] & 0xC0) << 2)
                m_val = m_raw - 1024 if (m_raw & 0x200) else m_raw
                b_raw = rec[26] | ((rec[27] & 0xC0) << 2)
                b_val = b_raw - 1024 if (b_raw & 0x200) else b_raw
                rexp = (rec[29] >> 4) & 0x0F
                rexp = rexp - 16 if (rexp & 0x08) else rexp
                bexp = rec[29] & 0x0F
                bexp = bexp - 16 if (bexp & 0x08) else bexp
                nlen = rec[47] & 0x1F
                name = rec[48:48 + nlen].decode("ascii", errors="replace").strip()
                records.append(SDRSensor(rec[7], name, rec[12], rec[21], True, m_val, b_val, rexp, bexp, rec[23]))
            elif rtype == 0x02 and len(rec) >= 32:
                nlen = rec[31] & 0x1F
                name = rec[32:32 + nlen].decode("ascii", errors="replace").strip()
                records.append(SDRSensor(rec[7], name, rec[12], 0, False))
            rec_id = next_id
        self._sdr_cache = records
        self._sdr_by_num = {s.number: s for s in records}
        return records

    def read_all_sensors(self, refresh_thresholds: bool = False) -> list[SensorReading]:
        with self._lock:
            sdrs = self._ensure_sdr_locked()
            if refresh_thresholds:
                self._thresh_cache.clear()
            results: list[SensorReading] = []
            for sdr in sdrs:
                avail, raw_v, thresh_b, disc = self._read_sensor_raw_locked(sdr.number)
                lcr_raw: int | None = None
                ucr_raw: int | None = None
                if sdr.is_full:
                    cached = self._thresh_cache.get(sdr.number)
                    if cached is None:
                        tcc, td = self._raw_locked(0x04, 0x27, bytes((sdr.number,)))
                        if tcc == 0x00 and len(td) >= 7:
                            mask = td[0]
                            lcr_raw = td[2] if (mask & 0x02) else None
                            ucr_raw = td[5] if (mask & 0x10) else None
                        self._thresh_cache[sdr.number] = (lcr_raw, ucr_raw)
                    else:
                        lcr_raw, ucr_raw = cached
                if not avail:
                    vtext = "-"
                elif sdr.is_full:
                    vtext = sdr.format_value(raw_v)
                else:
                    vtext = f"0x{disc:04X}"
                results.append(SensorReading(sdr, avail, raw_v, vtext, thresh_b, lcr_raw, ucr_raw, disc))
            return results

    def set_sensor_thresholds(self, sensor_num: int, lcr_raw: int | None, ucr_raw: int | None) -> None:
        mask = 0
        vals = [0, 0, 0, 0, 0, 0]  # lnc, lcr, lnr, unc, ucr, unr
        if lcr_raw is not None:
            mask |= 0x02
            vals[1] = max(0, min(255, int(lcr_raw)))
        if ucr_raw is not None:
            mask |= 0x10
            vals[4] = max(0, min(255, int(ucr_raw)))
        if mask == 0:
            raise ValueError("至少需要指定一个有效阈值")
        payload = bytes((sensor_num, mask, *vals))
        with self._lock:
            cc, _ = self._raw_locked(0x04, 0x26, payload)
            if cc != 0x00:
                raise RuntimeError(f"写入传感器 #{sensor_num} 阈值失败 (cc=0x{cc:02x})")
            self._thresh_cache.pop(sensor_num, None)

    # --- 4. 电源 / UID / 引导覆盖 / TYAN OEM 硬件开关 ---

    def read_oem_and_system(self) -> OEMConfigSnapshot:
        with self._lock:
            beep = False
            cc, d = self._raw_locked(0x2E, 0x61, TYAN_IANA + b"\x10")
            if cc == 0 and len(d) >= 4:
                beep = bool(d[3])

            psu_num = 2
            cc, d = self._raw_locked(0x2E, 0x31, TYAN_IANA)
            if cc == 0 and len(d) >= 4:
                psu_num = d[3]

            psu_cr = 0
            cc, d = self._raw_locked(0x2E, 0x33, TYAN_IANA)
            if cc == 0 and len(d) >= 4:
                psu_cr = d[3]

            intru = False
            cc, d = self._raw_locked(0x2E, 0x63, TYAN_IANA)
            if cc == 0 and len(d) >= 4:
                intru = bool(d[3])

            vga = True
            cc, d = self._raw_locked(0x2E, 0x93, TYAN_IANA)
            if cc == 0 and len(d) >= 4:
                vga = bool(d[3])

            logo = True
            cc, d = self._raw_locked(0x2E, 0x91, TYAN_IANA)
            if cc == 0 and len(d) >= 4:
                logo = bool(d[3])

            upnp = True
            cc, d = self._raw_locked(0x2E, 0xA3, TYAN_IANA)
            if cc == 0 and len(d) >= 4:
                upnp = bool(d[3])

            cpu_tdp = 0
            cc, d = self._raw_locked(0x2E, 0x34, TYAN_IANA)
            if cc == 0 and len(d) >= 5:
                cpu_tdp = d[3] | (d[4] << 8)

            fsc_en = True
            cc, d = self._raw_locked(0x2E, 0x41, TYAN_IANA)
            if cc == 0 and len(d) >= 4:
                fsc_en = bool(d[3])

            fl_en, fl_duty = False, 20
            cc, d = self._raw_locked(0x2E, 0x49, TYAN_IANA)
            if cc == 0 and len(d) >= 5:
                fl_en, fl_duty = bool(d[3]), d[4]

            chassis_on, restore_pol = False, 0
            fp_pwr_dis, fp_rst_dis = False, False
            cc, d = self._raw_locked(0x00, 0x01)
            if cc == 0 and len(d) >= 1:
                chassis_on = bool(d[0] & 0x01)
                restore_pol = (d[0] >> 5) & 0x03
                if len(d) >= 4:
                    fp_pwr_dis = bool(d[3] & 0x01)
                    fp_rst_dis = bool(d[3] & 0x02)

            boot_valid, boot_uefi, boot_dev = False, True, 0
            cc, d = self._raw_locked(0x00, 0x09, b"\x05\x00\x00")
            if cc == 0 and len(d) >= 7:
                boot_valid = bool(d[2] & 0x80)
                boot_uefi = bool(d[2] & 0x20)
                boot_dev = (d[3] >> 2) & 0x0F

            fw_ver = "未知"
            cc, d = self._raw_locked(0x06, 0x01)
            if cc == 0 and len(d) >= 4:
                maj = d[2] & 0x7F
                min_bcd = f"{(d[3] >> 4) & 0xF}{d[3] & 0xF}"
                fw_ver = f"v{maj}.{min_bcd}"

            st_ok = True
            cc, d = self._raw_locked(0x06, 0x04)
            if cc == 0 and len(d) >= 1:
                st_ok = (d[0] == 0x55)

            fbuf = bytearray()
            for off in range(0, 128, 16):
                cc, d = self._raw_locked(0x0A, 0x11, bytes((0, off & 0xFF, off >> 8, 16)))
                if cc != 0 or len(d) < 2:
                    break
                fbuf.extend(d[1:1 + d[0]])
            mfg, model, serial = _parse_fru_board_area(bytes(fbuf))

            return OEMConfigSnapshot(
                beeper_enabled=beep, psu_num=psu_num, psu_cr_mode=psu_cr,
                chassis_intrusion=intru, vga_enabled=vga, boot_logo=logo,
                upnp_enabled=upnp, cpu_tdp_watts=cpu_tdp,
                fsc_enabled=fsc_en, floor_enabled=fl_en, floor_duty=fl_duty,
                restore_policy=restore_pol, chassis_on=chassis_on,
                fp_power_disabled=fp_pwr_dis, fp_reset_disabled=fp_rst_dis,
                boot_dev=boot_dev, boot_uefi=boot_uefi, boot_valid=boot_valid,
                fw_version=fw_ver, board_model=model or "S8030",
                board_mfg=mfg or "TYAN", board_serial=serial or "-",
                self_test_ok=st_ok,
            )

    def chassis_power(self, action_code: int) -> None:
        """0=硬断电, 1=开机, 2=断电重启, 3=硬复位, 5=ACPI软关机."""
        with self._lock:
            cc, _ = self._raw_locked(0x00, 0x02, bytes((action_code,)))
            if cc != 0x00:
                raise RuntimeError(f"电源控制命令失败 (action={action_code}, cc=0x{cc:02x})")

    def set_power_restore_policy(self, policy: int) -> None:
        with self._lock:
            cc, _ = self._raw_locked(0x00, 0x06, bytes((policy & 0x03,)))
            if cc != 0x00:
                raise RuntimeError(f"设置来电策略失败 (cc=0x{cc:02x})")

    def chassis_identify(self, seconds: int = 15, force_on: bool = False) -> None:
        payload = bytes((max(0, min(255, seconds)), 1 if force_on else 0))
        with self._lock:
            cc, _ = self._raw_locked(0x00, 0x04, payload)
            if cc != 0x00:
                raise RuntimeError(f"控制 UID 定位灯失败 (cc=0x{cc:02x})")

    def set_boot_device(self, dev_code: int, uefi: bool = True, persistent: bool = False) -> None:
        b1 = 0x80 | (0x40 if persistent else 0x00) | (0x20 if uefi else 0x00)
        if dev_code == 0x00:
            b1 = 0x00
        b2 = (dev_code & 0x0F) << 2
        with self._lock:
            cc, _ = self._raw_locked(0x00, 0x08, bytes((0x05, b1, b2, 0x00, 0x00, 0x00)))
            if cc != 0x00:
                raise RuntimeError(f"设置引导设备覆盖失败 (cc=0x{cc:02x})")

    def set_beeper(self, enabled: bool) -> None:
        with self._lock:
            cc, _ = self._raw_locked(0x2E, 0x60, TYAN_IANA + bytes((0x10, 1 if enabled else 0)))
            if cc != 0x00:
                raise RuntimeError(f"设置蜂鸣器失败 (cc=0x{cc:02x})")

    def set_psu_num(self, num: int) -> None:
        with self._lock:
            cc, _ = self._raw_locked(0x2E, 0x30, TYAN_IANA + bytes((max(1, min(2, int(num))),)))
            if cc != 0x00:
                raise RuntimeError(f"设置 PSU 数量失败 (cc=0x{cc:02x})")

    def set_psu_cr(self, mode: int) -> None:
        with self._lock:
            cc, _ = self._raw_locked(0x2E, 0x32, TYAN_IANA + bytes((max(0, min(2, int(mode))),)))
            if cc != 0x00:
                raise RuntimeError(f"设置 PSU 冷冗余失败 (cc=0x{cc:02x}，需先配置为 2 颗电源)")

    def set_chassis_intrusion(self, enabled: bool) -> None:
        with self._lock:
            cc, _ = self._raw_locked(0x2E, 0x62, TYAN_IANA + bytes((1 if enabled else 0,)))
            if cc != 0x00:
                raise RuntimeError(f"设置机箱入侵检测失败 (cc=0x{cc:02x})")

    def set_vga_enable(self, enabled: bool) -> None:
        with self._lock:
            cc, _ = self._raw_locked(0x2E, 0x92, TYAN_IANA + bytes((1 if enabled else 0,)))
            if cc != 0x00:
                raise RuntimeError(f"设置板载 VGA 失败 (cc=0x{cc:02x})")

    def set_boot_logo(self, enabled: bool) -> None:
        with self._lock:
            cc, _ = self._raw_locked(0x2E, 0x90, TYAN_IANA + bytes((1 if enabled else 0,)))
            if cc != 0x00:
                raise RuntimeError(f"设置开机 Logo 失败 (cc=0x{cc:02x})")

    def set_upnp(self, enabled: bool) -> None:
        with self._lock:
            cc, _ = self._raw_locked(0x2E, 0xA2, TYAN_IANA + bytes((1 if enabled else 0,)))
            if cc != 0x00:
                raise RuntimeError(f"设置 UPnP 失败 (cc=0x{cc:02x})")

    def set_cpu_tdp(self, watts: int) -> None:
        w = max(0, min(400, int(watts)))
        with self._lock:
            cc, _ = self._raw_locked(0x2E, 0x35, TYAN_IANA + struct.pack("<H", w))
            if cc != 0x00:
                raise RuntimeError(f"设置 CPU TDP 失败 (cc=0x{cc:02x})")

    def clear_cmos(self) -> None:
        with self._lock:
            cc, _ = self._raw_locked(0x2E, 0x65, TYAN_IANA)
            if cc != 0x00:
                raise RuntimeError(f"远程 Clear CMOS 失败 (cc=0x{cc:02x})")

    def set_front_panel_enables(self, disable_power: bool, disable_reset: bool) -> None:
        mask = (0x01 if disable_power else 0) | (0x02 if disable_reset else 0)
        with self._lock:
            cc, _ = self._raw_locked(0x00, 0x05, bytes((mask,)))
            if cc != 0x00:
                raise RuntimeError(f"设置前面板按键锁失败 (cc=0x{cc:02x})")

    def bmc_reset(self, cold: bool = True) -> None:
        with self._lock:
            cc, _ = self._raw_locked(0x06, 0x02 if cold else 0x03)
            if cc != 0x00:
                raise RuntimeError(f"BMC 重启命令失败 (cc=0x{cc:02x})")

    # --- 5. SEL 日志读取与清空 ---

    def read_sel_entries(self, max_records: int = 200) -> list[SELEntry]:
        tz8 = datetime.timezone(datetime.timedelta(hours=8))
        with self._lock:
            self._ensure_sdr_locked()
            entries: list[SELEntry] = []
            rec_id = 0x0000
            seen: set[int] = set()
            while rec_id != 0xFFFF and rec_id not in seen and len(entries) < max_records:
                seen.add(rec_id)
                cc, d = self._raw_locked(0x0A, 0x43, bytes((0, 0, rec_id & 0xFF, rec_id >> 8, 0, 0xFF)))
                if cc != 0x00 or len(d) < 18:
                    break
                next_id = d[0] | (d[1] << 8)
                e = d[2:18]
                rid = e[0] | (e[1] << 8)
                ts = struct.unpack_from("<I", e, 3)[0]
                dt_s = datetime.datetime.fromtimestamp(ts, tz=tz8).strftime("%Y-%m-%d %H:%M:%S")
                stype, snum, ev_dir, ed1, ed2, ed3 = e[10], e[11], e[12], e[13], e[14], e[15]
                sdr = self._sdr_by_num.get(snum)
                sname = sdr.name if sdr else f"{SENSOR_TYPE_NAMES.get(stype, f'Type 0x{stype:02X}')} #{snum}"
                is_deassert = bool(ev_dir & 0x80)
                ev_type = ev_dir & 0x7F
                offset = ed1 & 0x0F
                is_crit = False
                if ev_type == 0x01:
                    desc = THRESH_EVENT_OFFSETS.get(offset, f"阈值事件 #{offset}")
                    if sdr and sdr.is_full and (ed1 & 0xC0) == 0x40:
                        desc += f" (读数 {sdr.format_value(ed2)})"
                    is_crit = (offset in (2, 3, 4, 5, 8, 9, 10, 11)) and not is_deassert
                elif stype == 0x08:
                    psu_map = {0: "电源在位", 1: "电源故障", 2: "预警故障", 3: "交流输入丢失(AC Lost)"}
                    desc = psu_map.get(offset, f"电源事件 #{offset}")
                    is_crit = (offset in (1, 3)) and not is_deassert
                elif stype == 0x22:
                    acpi_map = {0: "S0/G0 开机运行", 5: "S5/G2 软关机", 7: "机械关机"}
                    desc = acpi_map.get(offset, f"ACPI 电源状态 #{offset}")
                elif stype == 0x10 and offset == 2:
                    desc = "SEL 日志区已重置/清空"
                else:
                    desc = f"{SENSOR_TYPE_NAMES.get(stype, f'0x{stype:02X}')} offset={offset}"
                entries.append(SELEntry(
                    record_id=rid,
                    timestamp_str=dt_s,
                    sensor_name=sname,
                    sensor_num=snum,
                    event_desc=desc,
                    direction="恢复" if is_deassert else "触发",
                    detail_hex=f"{ed1:02X} {ed2:02X} {ed3:02X}",
                    is_critical=is_crit,
                ))
                rec_id = next_id
            entries.reverse()  # 最新在前
            return entries

    def clear_sel(self) -> None:
        with self._lock:
            cc, r = self._raw_locked(0x0A, 0x42)
            if cc != 0x00 or len(r) < 2:
                raise RuntimeError(f"Reserve SEL 失败 (cc=0x{cc:02x})")
            payload = bytes((r[0], r[1], ord("C"), ord("L"), ord("R"), 0xAA))
            cc, _ = self._raw_locked(0x0A, 0x47, payload)
            if cc != 0x00:
                raise RuntimeError(f"清空 SEL 失败 (cc=0x{cc:02x})")

    def get_sel_time(self) -> int:
        with self._lock:
            cc, d = self._raw_locked(0x0A, 0x48)
            if cc != 0x00 or len(d) < 4:
                raise RuntimeError(f"读取 SEL 时间失败 (cc=0x{cc:02x})")
            return struct.unpack("<I", d[:4])[0]

    def sync_sel_time(self) -> int:
        now_ts = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
        with self._lock:
            cc, _ = self._raw_locked(0x0A, 0x49, struct.pack("<I", now_ts))
            if cc != 0x00:
                raise RuntimeError(f"同步 SEL 时间失败 (cc=0x{cc:02x})")
        return now_ts
