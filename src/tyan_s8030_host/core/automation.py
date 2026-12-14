"""本地配置持久化、分通道自定义静音温控曲线引擎与桌面/Webhook 告警通知."""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Callable

import requests

from tyan_s8030_host.core.ipmi import DEFAULT_HOST, DEFAULT_PASS, DEFAULT_USER, QuickTelemetry

_APPDATA_ROOT = os.environ.get("APPDATA") or os.path.expanduser("~")
CONFIG_DIR = os.path.join(_APPDATA_ROOT, "TyanS8030IpmiHost")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
_LEGACY_CONFIG_FILE = os.path.join(_APPDATA_ROOT, "TyanS8030BMC", "config.json")


@dataclass
class CurveRule:
    enabled: bool = False
    source: str = "cpu"  # "cpu" | "dimm" | "mosfet"
    t1: int = 45
    d1: int = 30
    t2: int = 68
    d2: int = 50
    t3: int = 82
    d3: int = 85
    hysteresis: int = 2

    def compute_duty(self, temp_c: int) -> int:
        if temp_c <= self.t1:
            return max(0, min(100, self.d1))
        if temp_c >= self.t3:
            return max(0, min(100, self.d3))
        if temp_c <= self.t2:
            span = max(1, self.t2 - self.t1)
            ratio = (temp_c - self.t1) / span
            return max(0, min(100, int(round(self.d1 + (self.d2 - self.d1) * ratio))))
        span = max(1, self.t3 - self.t2)
        ratio = (temp_c - self.t2) / span
        return max(0, min(100, int(round(self.d2 + (self.d3 - self.d2) * ratio))))


@dataclass
class AppConfig:
    bmc_host: str = DEFAULT_HOST
    bmc_user: str = DEFAULT_USER
    bmc_pass: str = DEFAULT_PASS
    language: str = "zh"
    restore_pwm_on_start: bool = False
    saved_pwm: dict[str, int] = field(default_factory=dict)  # str(pwm_id) -> duty
    curves: dict[str, dict] = field(default_factory=dict)    # str(pwm_id) -> CurveRule dict
    desktop_notify: bool = True
    webhook_url: str = ""
    cpu_warn_c: int = 85

    def get_curve(self, pwm_id: int) -> CurveRule:
        raw = self.curves.get(str(pwm_id))
        if isinstance(raw, dict):
            try:
                return CurveRule(**{k: raw[k] for k in CurveRule.__dataclass_fields__ if k in raw})
            except Exception:
                pass
        if pwm_id == 0x02:
            return CurveRule(enabled=False, source="cpu", t1=45, d1=40, t2=70, d2=60, t3=85, d3=90)
        if pwm_id in (0x03, 0x04):
            return CurveRule(enabled=False, source="cpu", t1=55, d1=20, t2=78, d2=35, t3=88, d3=70)
        return CurveRule()

    def set_curve(self, pwm_id: int, rule: CurveRule) -> None:
        self.curves[str(pwm_id)] = asdict(rule)


def load_config() -> AppConfig:
    src_file = CONFIG_FILE if os.path.isfile(CONFIG_FILE) else (
        _LEGACY_CONFIG_FILE if os.path.isfile(_LEGACY_CONFIG_FILE) else ""
    )
    if not src_file:
        return AppConfig()
    try:
        with open(src_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return AppConfig()
        return AppConfig(
            bmc_host=str(data.get("bmc_host") or DEFAULT_HOST),
            bmc_user=str(data.get("bmc_user") or DEFAULT_USER),
            bmc_pass=str(data.get("bmc_pass") or DEFAULT_PASS),
            language="en" if str(data.get("language") or "zh").lower().startswith("en") else "zh",
            restore_pwm_on_start=bool(data.get("restore_pwm_on_start", False)),
            saved_pwm={str(k): int(v) for k, v in (data.get("saved_pwm") or {}).items()},
            curves=dict(data.get("curves") or {}),
            desktop_notify=bool(data.get("desktop_notify", True)),
            webhook_url=str(data.get("webhook_url") or ""),
            cpu_warn_c=int(data.get("cpu_warn_c", 85)),
        )
    except Exception:
        return AppConfig()


def save_config(cfg: AppConfig) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as fh:
        json.dump(asdict(cfg), fh, ensure_ascii=False, indent=2)


class FanCurveEngine:
    """带迟滞防抖的分通道自定义温控曲线求值器."""

    def __init__(self) -> None:
        self._last_temp: dict[int, int] = {}
        self._last_duty: dict[int, int] = {}

    def reset(self, pwm_id: int | None = None) -> None:
        if pwm_id is None:
            self._last_temp.clear()
            self._last_duty.clear()
        else:
            self._last_temp.pop(pwm_id, None)
            self._last_duty.pop(pwm_id, None)

    def evaluate(self, cfg: AppConfig, qt: QuickTelemetry) -> list[tuple[int, int, str]]:
        """返回需要更新的 [(pwm_id, target_duty, reason), ...]."""
        src_map = {
            "cpu": qt.cpu_temp,
            "dimm": qt.max_dimm_temp,
            "mosfet": qt.max_mosfet_temp,
        }
        cur_map = {c.pwm_id: c for c in qt.channels}
        updates: list[tuple[int, int, str]] = []
        for pwm_id in range(6):
            rule = cfg.get_curve(pwm_id)
            if not rule.enabled:
                continue
            temp = src_map.get(rule.source)
            if temp is None:
                continue
            prev_t = self._last_temp.get(pwm_id)
            if prev_t is not None and abs(temp - prev_t) < max(1, rule.hysteresis):
                cur = cur_map.get(pwm_id)
                want_old = self._last_duty.get(pwm_id)
                if cur and want_old is not None and (cur.mode != 1 or abs(cur.duty - want_old) >= 3):
                    updates.append((pwm_id, want_old, f"{rule.source.upper()}={temp}°C 恢复曲线"))
                continue

            target = rule.compute_duty(temp)
            cur = cur_map.get(pwm_id)
            self._last_temp[pwm_id] = temp
            if cur and cur.mode == 1 and abs(cur.duty - target) < 2:
                self._last_duty[pwm_id] = cur.duty
                continue
            self._last_duty[pwm_id] = target
            updates.append((pwm_id, target, f"{rule.source.upper()}={temp}°C -> {target}%"))
        return updates


class AlertNotifier:
    """硬件告警去重与 Windows 托盘气泡 / Webhook 推送引擎."""

    def __init__(self, on_balloon: Callable[[str, str], None], cooldown_sec: float = 120.0) -> None:
        self._on_balloon = on_balloon
        self._cooldown = cooldown_sec
        self._last_sent: dict[str, float] = {}

    def check(self, cfg: AppConfig, qt: QuickTelemetry) -> list[str]:
        now = time.time()
        fired: list[str] = []

        for ch in qt.channels:
            if ch.alert:
                key = f"fan_{ch.pwm_id}"
                if now - self._last_sent.get(key, 0.0) >= self._cooldown:
                    self._last_sent[key] = now
                    fired.append(f"风扇通道 0x{ch.pwm_id:02X} 触发严重告警 (当前 {ch.rpm} RPM)")

        if qt.cpu_temp is not None and qt.cpu_temp >= cfg.cpu_warn_c:
            key = "cpu_temp"
            if now - self._last_sent.get(key, 0.0) >= self._cooldown:
                self._last_sent[key] = now
                fired.append(f"CPU 温度达到 {qt.cpu_temp}°C (告警阈值 {cfg.cpu_warn_c}°C)")

        if fired:
            summary = "；".join(fired)
            if cfg.desktop_notify:
                try:
                    self._on_balloon("Tyan S8030 IPMI Host 告警", summary)
                except Exception:
                    pass
            if cfg.webhook_url.strip():
                self.send_webhook_async(cfg.webhook_url.strip(), "Tyan S8030 IPMI Host 告警", summary)
        return fired

    def send_webhook_async(self, url: str, title: str, message: str,
                           on_done: Callable[[str], None] | None = None) -> None:
        def worker() -> None:
            try:
                text = f"[{title}] {message}"
                payload = {
                    "msg_type": "text",
                    "msgtype": "text",
                    "content": {"text": text},
                    "text": {"content": text},
                    "title": title,
                    "message": message,
                }
                r = requests.post(url, json=payload, timeout=8)
                res = f"Webhook 推送返回 HTTP {r.status_code}"
            except Exception as exc:
                res = f"Webhook 推送失败: {exc}"
            if on_done:
                on_done(res)

        threading.Thread(target=worker, daemon=True).start()
