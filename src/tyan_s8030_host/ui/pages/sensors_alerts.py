"""页面 3: 全机动态 SDR 传感器、LCR/UCR 阈值修改与桌面/Webhook 告警通知."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING

from tyan_s8030_host.core.automation import save_config
from tyan_s8030_host.core.i18n import tr, tr_pair
from tyan_s8030_host.core.ipmi import SensorReading
from tyan_s8030_host.ui.kit import (
    ACCENT_BLUE,
    ACCENT_CYAN,
    ACCENT_GREEN,
    ACCENT_RED,
    BG_CARD,
    BG_CARD2,
    BG_INPUT,
    FG_MAIN,
    FG_MUTED,
    ScrollablePage,
    dark_check,
    dark_entry,
    dark_spin,
    make_card,
)

if TYPE_CHECKING:
    from tyan_s8030_host.app import S8030IpmiHostApp


class SensorsAlertsPage(ScrollablePage):
    """页面 3: 53 路动态 SDR 传感器 + LCR/UCR 阈值修改 + 桌面气泡 & Webhook 告警."""

    def __init__(self, parent: tk.Widget, app: S8030IpmiHostApp) -> None:
        super().__init__(parent)
        self.app = app
        self.sensors_cache: list[SensorReading] = []
        self.selected: SensorReading | None = None
        b = self.body

        # 卡片 1: 传感器列表 & 阈值修改
        c1, b1 = make_card(b, "全机传感器监控与阈值调节 (动态 SDR)", ACCENT_BLUE)
        c1.pack(fill="x", padx=12, pady=(12, 8))

        flt_row = tk.Frame(b1, bg=BG_CARD)
        flt_row.pack(fill="x", pady=(0, 6))
        self.v_filter = tk.StringVar(value="全部")
        for cat in ("全部", "温度", "风扇", "电压", "功耗/电源", "仅告警"):
            tk.Radiobutton(
                flt_row, text=tr(cat), value=cat, variable=self.v_filter, command=self.render_tree,
                indicatoron=False, bg=BG_CARD2, fg=FG_MAIN, selectcolor=ACCENT_BLUE,
                activebackground="#2E3548", activeforeground="#FFFFFF", relief="flat",
                padx=10, pady=3, font=("Microsoft YaHei UI", 9),
            ).pack(side="left", padx=(0, 4))
        ttk.Button(flt_row, text=tr("刷新全量传感器"), style="Accent.TButton",
                   command=lambda: self.load_sensors(refresh_thresh=True)).pack(side="right")

        tw = tk.Frame(b1, bg=BG_INPUT)
        tw.pack(fill="x", pady=(0, 8))
        cols = ("num", "name", "cat", "val", "lcr", "ucr", "status")
        self.tree = ttk.Treeview(tw, columns=cols, show="headings", height=12, style="Dark.Treeview")
        for cid, txt, w, anc in (
            ("num", "#ID", 52, "center"), ("name", "传感器名称", 190, "w"), ("cat", "类别", 66, "center"),
            ("val", "实时读数", 110, "e"), ("lcr", "下限 (LCR)", 110, "e"),
            ("ucr", "上限 (UCR)", 110, "e"), ("status", "状态", 105, "center"),
        ):
            self.tree.heading(cid, text=tr(txt))
            self.tree.column(cid, width=w, anchor=anc)
        self.tree.tag_configure("ok", foreground=ACCENT_GREEN)
        self.tree.tag_configure("alert", foreground=ACCENT_RED)
        self.tree.tag_configure("absent", foreground=FG_MUTED)
        sb = ttk.Scrollbar(tw, orient="vertical", command=self.tree.yview, style="Dark.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        ed = tk.Frame(b1, bg=BG_CARD)
        ed.pack(fill="x")
        self.v_target = tk.StringVar(value=tr("点击上方传感器行以修改告警阈值"))
        self.v_lcr = tk.StringVar(value="")
        self.v_ucr = tk.StringVar(value="")
        tk.Label(ed, textvariable=self.v_target, fg=ACCENT_CYAN, bg=BG_CARD,
                 font=("Consolas", 9, "bold"), width=34, anchor="w").pack(side="left")
        tk.Label(ed, text=tr("LCR下限:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left", padx=(6, 3))
        dark_entry(ed, self.v_lcr, 8).pack(side="left")
        tk.Label(ed, text=tr("UCR上限:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left", padx=(10, 3))
        dark_entry(ed, self.v_ucr, 8).pack(side="left")
        ttk.Button(ed, text=tr("写入阈值 (0x04 0x26)"), style="Accent.TButton",
                   command=self._apply_thresh).pack(side="right")

        # 卡片 2: 桌面气泡 & Webhook 推送
        c2, b2 = make_card(b, "异常告警推送 (Windows 桌面通知 + 飞书/钉钉/企微/Discord Webhook)", ACCENT_RED)
        c2.pack(fill="x", padx=12, pady=(0, 12))
        self.v_notify = tk.BooleanVar(value=app.cfg.desktop_notify)
        self.v_cpu_warn = tk.IntVar(value=app.cfg.cpu_warn_c)
        self.v_webhook = tk.StringVar(value=app.cfg.webhook_url)

        r_a = tk.Frame(b2, bg=BG_CARD)
        r_a.pack(fill="x", pady=(0, 6))
        dark_check(r_a, "开启 Windows 托盘气泡告警", self.v_notify).pack(side="left", padx=(0, 16))
        tk.Label(r_a, text=tr("CPU 高温预警阈值:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_spin(r_a, self.v_cpu_warn, 50, 100, 4).pack(side="left", padx=4)
        tk.Label(r_a, text="°C", fg=FG_MUTED, bg=BG_CARD).pack(side="left")

        r_b = tk.Frame(b2, bg=BG_CARD)
        r_b.pack(fill="x")
        tk.Label(r_b, text=tr("Webhook URL:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left", padx=(0, 6))
        dark_entry(r_b, self.v_webhook, 52).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Button(r_b, text=tr("保存设置"), style="Accent.TButton", command=self._save_alerts).pack(side="left", padx=3)
        ttk.Button(r_b, text=tr("测试推送"), style="Ghost.TButton", command=self._test_alert).pack(side="left", padx=3)

    def load_sensors(self, refresh_thresh: bool = False) -> None:
        cli = self.app.get_ipmi()
        self.app.set_status("正在读取全量 SDR 传感器...")

        def done(items: list[SensorReading]) -> None:
            self.sensors_cache = items
            self.render_tree()
            self.app.set_status(f"已刷新 {len(items)} 路传感器")

        self.app.run_bg(lambda: cli.read_all_sensors(refresh_thresholds=refresh_thresh), done)

    def render_tree(self) -> None:
        flt = self.v_filter.get()
        sel_num = self.selected.sdr.number if self.selected else None
        self.tree.delete(*self.tree.get_children())
        for sr in self.sensors_cache:
            if flt == "温度" and sr.sdr.sensor_type != 0x01: continue
            if flt == "风扇" and sr.sdr.sensor_type != 0x04: continue
            if flt == "电压" and sr.sdr.sensor_type != 0x02: continue
            if flt == "功耗/电源" and sr.sdr.sensor_type not in (0x08, 0x09, 0x0B): continue
            if flt == "仅告警" and not sr.is_alert: continue
            lcr_s = sr.sdr.format_value(sr.lcr_raw) if sr.lcr_raw is not None else "-"
            ucr_s = sr.sdr.format_value(sr.ucr_raw) if sr.ucr_raw is not None else "-"
            tag = "absent" if not sr.available else ("alert" if sr.is_alert else "ok")
            iid = str(sr.sdr.number)
            self.tree.insert("", "end", iid=iid, tags=(tag,), values=(
                f"#{sr.sdr.number}", sr.sdr.name, tr(sr.sdr.category), sr.value_text, lcr_s, ucr_s, tr(sr.status_text),
            ))
            if sel_num == sr.sdr.number:
                self.tree.selection_set(iid)

    def _on_select(self, _e=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        sr = next((x for x in self.sensors_cache if x.sdr.number == int(sel[0])), None)
        if not sr:
            return
        self.selected = sr
        if not sr.sdr.is_full:
            self.v_target.set(f"#{sr.sdr.number} {sr.sdr.name} (离散传感器)")
            self.v_lcr.set(""); self.v_ucr.set("")
            return
        self.v_target.set(f"#{sr.sdr.number} {sr.sdr.name} ({sr.sdr.unit or 'raw'})")
        self.v_lcr.set(f"{sr.sdr.raw_to_value(sr.lcr_raw):g}" if sr.lcr_raw is not None else "")
        self.v_ucr.set(f"{sr.sdr.raw_to_value(sr.ucr_raw):g}" if sr.ucr_raw is not None else "")

    def _apply_thresh(self) -> None:
        sr = self.selected
        if not sr or not sr.sdr.is_full:
            self.app.set_status("请先选择一个可改阈值的模拟传感器")
            return
        try:
            lcr = sr.sdr.value_to_raw(float(self.v_lcr.get().strip())) if self.v_lcr.get().strip() else None
            ucr = sr.sdr.value_to_raw(float(self.v_ucr.get().strip())) if self.v_ucr.get().strip() else None
        except ValueError:
            self.app.set_status("阈值必须为数字")
            return
        cli = self.app.get_ipmi()

        def task():
            cli.set_sensor_thresholds(sr.sdr.number, lcr, ucr)
            return cli.read_all_sensors(refresh_thresholds=True)

        self.app.run_bg(task, lambda items: (setattr(self, "sensors_cache", items), self.render_tree(),
                                             self.app.set_status(f"已更新 #{sr.sdr.number} {sr.sdr.name} 告警阈值")))

    def _save_alerts(self) -> None:
        self.app.cfg.desktop_notify = bool(self.v_notify.get())
        self.app.cfg.cpu_warn_c = int(self.v_cpu_warn.get())
        self.app.cfg.webhook_url = self.v_webhook.get().strip()
        save_config(self.app.cfg)
        self.app.set_status(tr("告警通知配置已保存"))

    def _test_alert(self) -> None:
        self._save_alerts()
        if self.app.cfg.desktop_notify:
            self.app.tray.show_balloon(
                tr_pair("Tyan S8030 IPMI Host 测试告警", "Tyan S8030 IPMI Host Test Alert"),
                tr_pair("桌面气泡通知工作正常", "Windows tray balloon notification is working"),
            )
        url = self.app.cfg.webhook_url
        if url:
            self.app.notifier.send_webhook_async(
                url,
                tr_pair("Tyan S8030 IPMI Host 测试通知", "Tyan S8030 IPMI Host Test"),
                tr_pair("来自上位机控制台的测试消息", "Test notification from Tyan S8030 IPMI Host"),
                on_done=lambda msg: self.app.after(0, lambda m=msg: self.app.set_status(m)),
            )
        else:
            self.app.set_status(tr("已触发桌面测试通知 (未填写 Webhook URL)"))
