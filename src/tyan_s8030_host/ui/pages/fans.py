"""页面 1: 独立 PWM 通道调速、启动记忆、分通道静音温控曲线与 TYAN FSC/Floor Duty."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING

from tyan_s8030_host.core.automation import CurveRule, save_config
from tyan_s8030_host.core.i18n import tr, tr_pair
from tyan_s8030_host.core.ipmi import CHANNELS, ChannelSnapshot, FanChannel, QuickTelemetry
from tyan_s8030_host.ui.kit import (
    ACCENT_AMBER,
    ACCENT_BLUE,
    ACCENT_CYAN,
    ACCENT_GREEN,
    ACCENT_RED,
    BG_CARD,
    BG_INPUT,
    FG_MAIN,
    FG_MUTED,
    ScrollablePage,
    dark_check,
    dark_spin,
    make_card,
)

if TYPE_CHECKING:
    from tyan_s8030_host.app import S8030IpmiHostApp


class ChannelRow:
    """风扇控制页的单行 PWM 通道控件 (拖动不自动下发，防止误触暴力扇)."""

    def __init__(self, parent: tk.Frame, row_idx: int, ch: FanChannel,
                 on_apply, on_auto) -> None:
        self.ch = ch
        self._initialized = False
        self.last_mode = 0
        self.target_var = tk.IntVar(value=20)
        self.rpm_var = tk.StringVar(value="--")
        self.state_var = tk.StringVar(value="--")
        self.curve_badge_var = tk.StringVar(value="")

        tk.Label(parent, text=f"0x{ch.pwm_id:02X}", font=("Consolas", 10, "bold"),
                 fg=ACCENT_BLUE, bg=BG_CARD, width=5, anchor="w").grid(row=row_idx, column=0, padx=(4, 4), pady=6, sticky="w")
        tk.Label(parent, text=tr(ch.label), font=("Microsoft YaHei UI", 9),
                 fg=FG_MAIN, bg=BG_CARD, width=22, anchor="w").grid(row=row_idx, column=1, padx=4, pady=6, sticky="w")

        self.rpm_lbl = tk.Label(parent, textvariable=self.rpm_var, font=("Consolas", 10, "bold"),
                                fg=FG_MUTED, bg=BG_INPUT, width=10, anchor="e", padx=6, pady=2)
        self.rpm_lbl.grid(row=row_idx, column=2, padx=5, pady=6)

        self.state_lbl = tk.Label(parent, textvariable=self.state_var, font=("Consolas", 9, "bold"),
                                  fg=FG_MAIN, bg=BG_INPUT, width=10, anchor="center", padx=5, pady=2)
        self.state_lbl.grid(row=row_idx, column=3, padx=5, pady=6)

        self.scale = ttk.Scale(parent, from_=0, to=100, orient="horizontal", length=185,
                               command=self._on_scale, style="Dark.Horizontal.TScale")
        self.scale.set(20)
        self.scale.grid(row=row_idx, column=4, padx=6, pady=6, sticky="ew")

        self.spin = dark_spin(parent, self.target_var, 0, 100, width=4, cmd=self.sync_slider)
        self.spin.grid(row=row_idx, column=5, padx=(2, 0), pady=6)
        self.spin.bind("<Return>", lambda _e: on_apply(ch.pwm_id, self.sync_slider()))
        self.spin.bind("<FocusOut>", lambda _e: self.sync_slider())
        tk.Label(parent, text="%", fg=FG_MUTED, bg=BG_CARD, font=("Consolas", 9)).grid(row=row_idx, column=6, padx=(1, 6), pady=6)

        ttk.Button(parent, text=tr("应用"), width=6, style="Accent.TButton",
                   command=lambda: on_apply(ch.pwm_id, self.sync_slider())).grid(row=row_idx, column=7, padx=3, pady=6)
        ttk.Button(parent, text=tr("自动"), width=6, style="Ghost.TButton",
                   command=lambda: on_auto(ch.pwm_id)).grid(row=row_idx, column=8, padx=3, pady=6)

        tk.Label(parent, textvariable=self.curve_badge_var, fg=ACCENT_CYAN, bg=BG_CARD,
                 font=("Microsoft YaHei UI", 8), width=8, anchor="w").grid(row=row_idx, column=9, padx=(4, 2), pady=6)

    def _on_scale(self, val: str) -> None:
        iv = int(round(float(val)))
        if self.target_var.get() != iv:
            self.target_var.set(iv)

    def sync_slider(self) -> int:
        v = self.get_target()
        self.target_var.set(v)
        self.scale.set(v)
        return v

    def get_target(self) -> int:
        try:
            return max(0, min(100, int(self.target_var.get())))
        except (ValueError, tk.TclError):
            return 20

    def set_slider_value(self, duty: int) -> None:
        c = max(0, min(100, int(duty)))
        self.target_var.set(c)
        self.scale.set(c)

    def update_snapshot(self, snap: ChannelSnapshot, curve_on: bool = False) -> None:
        self.last_mode = snap.mode
        if self.ch.sensor_num is None:
            self.rpm_var.set("-")
            self.rpm_lbl.configure(fg=FG_MUTED)
        elif snap.rpm is None:
            self.rpm_var.set(tr("无风扇"))
            self.rpm_lbl.configure(fg=FG_MUTED)
        else:
            self.rpm_var.set(f"{snap.rpm} RPM")
            self.rpm_lbl.configure(fg=ACCENT_RED if snap.alert else ACCENT_GREEN)

        mode_txt = tr_pair("手动", "Man") if snap.mode == 1 else tr_pair("自动", "Auto")
        self.state_var.set(f"{mode_txt} {snap.duty:3d}%")
        self.state_lbl.configure(fg=ACCENT_AMBER if snap.mode == 1 else FG_MAIN)
        self.curve_badge_var.set(tr("曲线托管") if curve_on else "")
        if not self._initialized:
            self._initialized = True
            self.set_slider_value(snap.duty)


class FansPage(ScrollablePage):
    """页面 1: 独立 PWM 调速 + 开机自动恢复记忆 + 分通道软件静音曲线 + TYAN FSC/Floor."""

    def __init__(self, parent: tk.Widget, app: S8030IpmiHostApp) -> None:
        super().__init__(parent)
        self.app = app
        self.rows: dict[int, ChannelRow] = {}
        self._floor_init = False
        b = self.body

        # 卡片 1: 0x00~0x05 独立手动/自动 PWM
        c1, b1 = make_card(b, "独立 PWM 通道控制 (0x00 ~ 0x05)", ACCENT_BLUE,
                           "拖动滑块不立即下发，点击「应用」仅改动单路")
        c1.pack(fill="x", padx=12, pady=(12, 8))
        b1.columnconfigure(4, weight=1)
        headers = ("ID", "风扇通道", "当前转速", "BMC 状态", "目标占空比", "值", "", "", "", "托管")
        for i, h in enumerate(headers):
            tk.Label(b1, text=tr(h), fg=FG_MUTED, bg=BG_CARD,
                     font=("Microsoft YaHei UI", 8, "bold")).grid(row=0, column=i, padx=4, pady=(0, 4))
        for idx, ch in enumerate(CHANNELS, start=1):
            self.rows[ch.pwm_id] = ChannelRow(b1, idx, ch, app.apply_channel, app.auto_channel)

        foot1 = tk.Frame(b1, bg=BG_CARD)
        foot1.grid(row=len(CHANNELS) + 1, column=0, columnspan=10, sticky="ew", pady=(8, 0))
        self.v_psu_fan = tk.StringVar(value="PSU0_Fan: -- RPM  |  PSU1_Fan: -- RPM")
        tk.Label(foot1, textvariable=self.v_psu_fan, fg=FG_MUTED, bg=BG_CARD, font=("Consolas", 9)).pack(side="left")

        self.v_restore_start = tk.BooleanVar(value=app.cfg.restore_pwm_on_start)
        dark_check(foot1, "软件启动自动恢复已保存手动 PWM", self.v_restore_start,
                   self._on_restore_toggle).pack(side="right", padx=(8, 0))
        ttk.Button(foot1, text=tr("保存当前手动 PWM"), style="Accent.TButton",
                   command=self._save_current_pwm).pack(side="right", padx=4)
        ttk.Button(foot1, text=tr("全部恢复自动"), style="Ghost.TButton",
                   command=app.all_auto_confirm).pack(side="right", padx=4)

        # 卡片 2: 分通道自定义软件静音曲线
        c2, b2 = make_card(b, "分通道自定义软件静音温控曲线 (上位机运行期间生效)", ACCENT_CYAN,
                           "可仅托管静音扇，暴力扇不勾选则完全不动")
        c2.pack(fill="x", padx=12, pady=(0, 8))
        r1 = tk.Frame(b2, bg=BG_CARD)
        r1.pack(fill="x", pady=(0, 6))
        tk.Label(r1, text=tr("选择通道:"), fg=FG_MUTED, bg=BG_CARD, font=("Microsoft YaHei UI", 9)).pack(side="left")
        self.v_curve_ch = tk.StringVar(value=f"0x02 {tr(CHANNELS[2].label)}")
        cb_ch = ttk.Combobox(r1, textvariable=self.v_curve_ch, state="readonly", style="Dark.TCombobox",
                             values=[f"0x{c.pwm_id:02X} {tr(c.label)}" for c in CHANNELS], width=25)
        cb_ch.pack(side="left", padx=(6, 12))
        cb_ch.bind("<<ComboboxSelected>>", lambda _e: self._load_curve_ui())

        self.v_curve_en = tk.BooleanVar(value=False)
        dark_check(r1, "启用该通道软件温控曲线", self.v_curve_en).pack(side="left", padx=(0, 12))
        tk.Label(r1, text=tr("温度源:"), fg=FG_MUTED, bg=BG_CARD, font=("Microsoft YaHei UI", 9)).pack(side="left")
        self.v_curve_src = tk.StringVar(value="cpu")
        ttk.Combobox(r1, textvariable=self.v_curve_src, state="readonly", style="Dark.TCombobox",
                     values=("cpu", "dimm", "mosfet"), width=8).pack(side="left", padx=6)

        r2 = tk.Frame(b2, bg=BG_CARD)
        r2.pack(fill="x", pady=(0, 6))
        self.v_t1, self.v_d1 = tk.IntVar(value=45), tk.IntVar(value=40)
        self.v_t2, self.v_d2 = tk.IntVar(value=70), tk.IntVar(value=60)
        self.v_t3, self.v_d3 = tk.IntVar(value=85), tk.IntVar(value=90)
        self.v_hyst = tk.IntVar(value=2)
        for lbl, tv, dv in (("低温点", self.v_t1, self.v_d1), ("中温点", self.v_t2, self.v_d2), ("高温点", self.v_t3, self.v_d3)):
            tk.Label(r2, text=f"{tr(lbl)}:", fg=FG_MUTED, bg=BG_CARD, font=("Microsoft YaHei UI", 9)).pack(side="left", padx=(0, 3))
            dark_spin(r2, tv, 20, 105, 4).pack(side="left")
            tk.Label(r2, text="°C→", fg=FG_MUTED, bg=BG_CARD).pack(side="left")
            dark_spin(r2, dv, 0, 100, 4).pack(side="left")
            tk.Label(r2, text="%   ", fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        tk.Label(r2, text=tr("迟滞±:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_spin(r2, self.v_hyst, 1, 10, 3).pack(side="left")
        tk.Label(r2, text="°C", fg=FG_MUTED, bg=BG_CARD).pack(side="left", padx=(1, 8))
        ttk.Button(r2, text=tr("保存该通道曲线"), style="Accent.TButton", command=self._save_curve_ui).pack(side="right")

        self._load_curve_ui()

        # 卡片 3: TYAN 底层 FSC & Floor Duty
        c3, b3 = make_card(b, "TYAN BMC 底层温控参数 (写入 EEPROM)", ACCENT_AMBER,
                           "Floor Duty 同时影响 0x00~0x07 全部通道")
        c3.pack(fill="x", padx=12, pady=(0, 12))
        self.v_fsc = tk.StringVar(value=tr("FSC: --"))
        self.v_floor_en = tk.BooleanVar(value=True)
        self.v_floor_duty = tk.IntVar(value=20)
        tk.Label(b3, textvariable=self.v_fsc, fg=FG_MAIN, bg=BG_CARD, font=("Consolas", 9, "bold"), width=18, anchor="w").pack(side="left")
        ttk.Button(b3, text=tr("开启 FSC"), style="Ghost.TButton", command=lambda: app.set_fsc(True)).pack(side="left", padx=3)
        ttk.Button(b3, text=tr("关闭 FSC"), style="Danger.TButton", command=lambda: app.set_fsc(False)).pack(side="left", padx=(3, 18))
        dark_check(b3, "全局 Floor Duty 下限", self.v_floor_en).pack(side="left")
        dark_spin(b3, self.v_floor_duty, 0, 100, 4).pack(side="left", padx=4)
        tk.Label(b3, text="%", fg=FG_MUTED, bg=BG_CARD).pack(side="left", padx=(0, 8))
        ttk.Button(b3, text=tr("应用 Floor Duty"), style="Accent.TButton",
                   command=lambda: app.apply_floor_duty(self.v_floor_en.get(), self.v_floor_duty.get())).pack(side="left")

    def _selected_curve_pwm_id(self) -> int:
        return int(self.v_curve_ch.get().split()[0], 16)

    def _load_curve_ui(self) -> None:
        r = self.app.cfg.get_curve(self._selected_curve_pwm_id())
        self.v_curve_en.set(r.enabled)
        self.v_curve_src.set(r.source)
        self.v_t1.set(r.t1); self.v_d1.set(r.d1)
        self.v_t2.set(r.t2); self.v_d2.set(r.d2)
        self.v_t3.set(r.t3); self.v_d3.set(r.d3)
        self.v_hyst.set(r.hysteresis)

    def _save_curve_ui(self) -> None:
        pid = self._selected_curve_pwm_id()
        rule = CurveRule(
            enabled=bool(self.v_curve_en.get()), source=self.v_curve_src.get(),
            t1=int(self.v_t1.get()), d1=int(self.v_d1.get()),
            t2=int(self.v_t2.get()), d2=int(self.v_d2.get()),
            t3=int(self.v_t3.get()), d3=int(self.v_d3.get()),
            hysteresis=int(self.v_hyst.get()),
        )
        self.app.cfg.set_curve(pid, rule)
        save_config(self.app.cfg)
        self.app.curve_engine.reset(pid)
        self.app.set_status(tr_pair(
            f"已保存 0x{pid:02X} 静音曲线 ({'启用' if rule.enabled else '停用'})",
            f"Saved quiet curve for 0x{pid:02X} ({'Enabled' if rule.enabled else 'Disabled'})",
        ))

    def _on_restore_toggle(self) -> None:
        self.app.cfg.restore_pwm_on_start = bool(self.v_restore_start.get())
        save_config(self.app.cfg)
        self.app.set_status(tr("已更新启动自动恢复手动 PWM 设置"))

    def _save_current_pwm(self) -> None:
        saved: dict[str, int] = {}
        for pid, row in self.rows.items():
            if row.last_mode == 1:
                saved[str(pid)] = row.get_target()
        self.app.cfg.saved_pwm = saved
        save_config(self.app.cfg)
        self.app.set_status(tr_pair(
            f"已保存 {len(saved)} 路手动 PWM 记忆: {saved or '无手动通道'}",
            f"Saved {len(saved)} manual PWM channel(s): {saved or 'None'}",
        ))

    def reset_init(self) -> None:
        self._floor_init = False
        for r in self.rows.values():
            r._initialized = False

    def update_quick(self, qt: QuickTelemetry) -> None:
        for s in qt.channels:
            curve_on = self.app.cfg.get_curve(s.pwm_id).enabled
            self.rows[s.pwm_id].update_snapshot(s, curve_on=curve_on)
        p0 = "--" if qt.psu0_fan is None else str(qt.psu0_fan)
        p1 = "--" if qt.psu1_fan is None else str(qt.psu1_fan)
        self.v_psu_fan.set(f"PSU0_Fan: {p0} RPM  |  PSU1_Fan: {p1} RPM")
        if qt.fsc_enabled is not None:
            self.v_fsc.set(tr("FSC: 开启 (自动)") if qt.fsc_enabled else tr("FSC: 已关闭"))
        if not self._floor_init and qt.floor_enabled is not None and qt.floor_duty is not None:
            self._floor_init = True
            self.v_floor_en.set(qt.floor_enabled)
            self.v_floor_duty.set(qt.floor_duty)
