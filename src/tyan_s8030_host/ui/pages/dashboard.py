"""页面 0: 总览仪表盘与实时功耗/温度折线图."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING

from tyan_s8030_host.core.i18n import tr, tr_pair
from tyan_s8030_host.core.ipmi import CHANNELS, QuickTelemetry
from tyan_s8030_host.ui.kit import (
    ACCENT_AMBER,
    ACCENT_BLUE,
    ACCENT_CYAN,
    ACCENT_GREEN,
    ACCENT_RED,
    BG_CARD,
    BG_INPUT,
    BG_PAGE,
    BORDER_CLR,
    FG_MAIN,
    FG_MUTED,
    FG_SUB,
    LiveChart,
    ScrollablePage,
    make_card,
)

if TYPE_CHECKING:
    from tyan_s8030_host.app import S8030IpmiHostApp


class DashboardPage(ScrollablePage):
    """页面 0: 总览仪表盘 + 实时功耗/温度折线图 + 快捷操作."""

    def __init__(self, parent: tk.Widget, app: S8030IpmiHostApp) -> None:
        super().__init__(parent)
        self.app = app
        b = self.body

        # 顶部 4 张大指标卡片 (均分 4 列，避免窄屏裁剪)
        hero = tk.Frame(b, bg=BG_PAGE)
        hero.pack(fill="x", padx=12, pady=(12, 8))
        for col_i in range(4):
            hero.columnconfigure(col_i, weight=1, uniform="kpi")
        self.v_pwr = tk.StringVar(value="--")
        self.v_pwr_sub = tk.StringVar(value=tr("功耗: -- W"))
        self.v_temp = tk.StringVar(value="-- °C")
        self.v_temp_sub = tk.StringVar(value=tr("内存最高 --°C | MOSFET --°C | 进风 --°C"))
        self.v_fan = tk.StringVar(value="--")
        self.v_fan_sub = tk.StringVar(value=tr("PSU0 -- | PSU1 -- RPM"))
        self.v_hw = tk.StringVar(value="TYAN S8030")
        self.v_hw_sub = tk.StringVar(value=tr("等待读取 BMC 固件与 FRU..."))

        def metric(col_idx: int, title: str, big: tk.StringVar, sub: tk.StringVar, accent: str) -> tk.Label:
            c = tk.Frame(hero, bg=BG_CARD, highlightbackground=BORDER_CLR, highlightthickness=1, padx=11, pady=10)
            c.grid(row=0, column=col_idx, sticky="nsew", padx=(0, 8 if col_idx < 3 else 0))
            tk.Label(c, text=tr(title), fg=FG_MUTED, bg=BG_CARD, font=("Microsoft YaHei UI", 8), anchor="w").pack(fill="x")
            lbl = tk.Label(c, textvariable=big, fg=accent, bg=BG_CARD, font=("Consolas", 14, "bold"), anchor="w")
            lbl.pack(fill="x", pady=(2, 2))
            tk.Label(c, textvariable=sub, fg=FG_SUB, bg=BG_CARD, font=("Microsoft YaHei UI", 8),
                     anchor="w", justify="left", wraplength=208).pack(fill="x")
            return lbl

        self.lbl_pwr = metric(0, "主机状态 / 整机功耗", self.v_pwr, self.v_pwr_sub, ACCENT_GREEN)
        self.lbl_temp = metric(1, "CPU Tctl 实时温度", self.v_temp, self.v_temp_sub, ACCENT_CYAN)
        self.lbl_fan = metric(2, "风扇与告警状态", self.v_fan, self.v_fan_sub, ACCENT_AMBER)
        metric(3, "主板与固件版本", self.v_hw, self.v_hw_sub, FG_MAIN)

        # 中部 2 张实时趋势折线图
        charts = tk.Frame(b, bg=BG_PAGE)
        charts.pack(fill="x", padx=12, pady=(0, 8))
        self.chart_pwr = LiveChart(charts, "整机实时功耗趋势 (DCMI)", "W", ACCENT_BLUE, "功耗", height=175)
        self.chart_pwr.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self.chart_temp = LiveChart(charts, "核心温度趋势", "°C", ACCENT_RED, "CPU",
                                    color2=ACCENT_AMBER, label2="MOSFET", height=175)
        self.chart_temp.pack(side="left", fill="both", expand=True)

        # 风扇实时快照条 + 快捷控制台入口
        q_outer, q_body = make_card(b, "快捷操作与实时风扇概览", ACCENT_BLUE)
        q_outer.pack(fill="x", padx=12, pady=(0, 12))
        self.v_fan_strip = tk.StringVar(value=tr("等待风扇遥测..."))
        tk.Label(q_body, textvariable=self.v_fan_strip, fg=FG_SUB, bg=BG_INPUT,
                 font=("Consolas", 9), anchor="w", padx=10, pady=7).pack(fill="x", pady=(0, 8))

        btns = tk.Frame(q_body, bg=BG_CARD)
        btns.pack(fill="x")
        ttk.Button(btns, text=tr("打开 HTML5 KVM 远程桌面"), style="Accent.TButton",
                   command=lambda: app.open_remote_window("kvm")).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text=tr("切换蜂鸣器静音/开启"), style="Ghost.TButton",
                   command=app.toggle_beeper).pack(side="left", padx=4)
        ttk.Button(btns, text=tr("UID 定位灯闪 15s"), style="Ghost.TButton",
                   command=lambda: app.do_uid(15, False)).pack(side="left", padx=4)
        ttk.Button(btns, text=tr("同步本机时间到 BMC"), style="Ghost.TButton",
                   command=app.sync_sel_time).pack(side="left", padx=4)
        ttk.Button(btns, text=tr("跳转风扇调速"), style="Ghost.TButton",
                   command=lambda: app.select_page("fans")).pack(side="right")

    def update_quick(self, qt: QuickTelemetry) -> None:
        if qt.chassis_on is not None:
            self.v_pwr.set(tr("运行中 (ON)") if qt.chassis_on else tr("已关机 (OFF)"))
            self.lbl_pwr.configure(fg=ACCENT_GREEN if qt.chassis_on else ACCENT_RED)
        pw = qt.power_watts if qt.power_watts is not None else "--"
        self.v_pwr_sub.set(tr_pair(f"DCMI 整机功耗: {pw} W", f"DCMI System Power: {pw} W"))
        if qt.cpu_temp is not None:
            self.v_temp.set(f"{qt.cpu_temp} °C")
            clr = ACCENT_RED if qt.cpu_temp >= 85 else (ACCENT_AMBER if qt.cpu_temp >= 72 else ACCENT_GREEN)
            self.lbl_temp.configure(fg=clr)
        dm = f"{qt.max_dimm_temp}°C" if qt.max_dimm_temp is not None else "--"
        ms = f"{qt.max_mosfet_temp}°C" if qt.max_mosfet_temp is not None else "--"
        inl = f"{qt.inlet_temp}°C" if qt.inlet_temp is not None else "--"
        self.v_temp_sub.set(tr_pair(
            f"内存最高 {dm} | MOSFET {ms} | 进风 {inl}",
            f"DIMM Max {dm} | MOSFET {ms} | Inlet {inl}",
        ))

        alerts = [c for c in qt.channels if c.alert]
        self.v_fan.set(tr_pair(f"{len(alerts)} 路告警", f"{len(alerts)} Alert(s)") if alerts else tr("全部正常"))
        self.lbl_fan.configure(fg=ACCENT_RED if alerts else ACCENT_GREEN)
        p0 = qt.psu0_fan if qt.psu0_fan is not None else "--"
        p1 = qt.psu1_fan if qt.psu1_fan is not None else "--"
        bp = tr("开") if qt.beeper_enabled else tr("静音")
        self.v_fan_sub.set(tr_pair(
            f"PSU0: {p0} RPM | PSU1: {p1} RPM | 蜂鸣器: {bp}",
            f"PSU0: {p0} RPM | PSU1: {p1} RPM | Beeper: {bp}",
        ))

        parts = []
        for ch, s in zip(CHANNELS, qt.channels):
            if ch.sensor_num is None:
                continue
            r = tr_pair("无", "N/A") if s.rpm is None else f"{s.rpm}"
            m = tr_pair("手", "M") if s.mode == 1 else tr_pair("自", "A")
            parts.append(f"{ch.short_name}:{r}({m}{s.duty}%)")
        self.v_fan_strip.set("   ".join(parts))

        self.chart_pwr.push(qt.power_watts)
        self.chart_temp.push(qt.cpu_temp, qt.max_mosfet_temp)
