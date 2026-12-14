"""页面 6: SEL 硬件事件日志、BMC 审计/系统日志与完整 Redfish 硬件资产清单."""

from __future__ import annotations

import datetime
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import TYPE_CHECKING

from tyan_s8030_host.core.i18n import tr, tr_pair
from tyan_s8030_host.core.ipmi import SELEntry
from tyan_s8030_host.ui.kit import (
    ACCENT_BLUE,
    ACCENT_GREEN,
    ACCENT_RED,
    BG_CARD,
    BG_CARD2,
    BG_INPUT,
    BG_PAGE,
    FG_MAIN,
    FG_MUTED,
    FG_SUB,
    dark_entry,
)

if TYPE_CHECKING:
    from tyan_s8030_host.app import S8030IpmiHostApp


class LogsInventoryPage(tk.Frame):
    """页面 6: SEL 硬件事件日志 / BMC 审计与系统日志 / 完整 Redfish 硬件资产清单."""

    def __init__(self, parent: tk.Widget, app: S8030IpmiHostApp) -> None:
        super().__init__(parent, bg=BG_PAGE)
        self.app = app
        self.sel_cache: list[SELEntry] = []
        self.audit_cache: list[tuple[str, str, str]] = []
        self.inv_cache: dict[str, list[dict[str, str]]] = {}

        self.nb = ttk.Notebook(self, style="Sub.TNotebook")
        self.nb.pack(fill="both", expand=True, padx=12, pady=12)

        self._build_sel_tab()
        self._build_audit_tab()
        self._build_inv_tab()

    def _build_sel_tab(self) -> None:
        tab = tk.Frame(self.nb, bg=BG_CARD)
        self.nb.add(tab, text=tr("  SEL 硬件事件日志  "))

        bar = tk.Frame(tab, bg=BG_CARD)
        bar.pack(fill="x", padx=10, pady=(10, 6))
        self.v_sel_info = tk.StringVar(value=tr("SEL 条数: -- | BMC 时钟: --"))
        tk.Label(bar, textvariable=self.v_sel_info, fg=FG_SUB, bg=BG_CARD, font=("Consolas", 9)).pack(side="left")
        ttk.Button(bar, text=tr("清空 SEL"), style="Danger.TButton", command=self._clear_sel).pack(side="right", padx=(4, 0))
        ttk.Button(bar, text=tr("导出 TXT"), style="Ghost.TButton", command=self._export_sel).pack(side="right", padx=4)
        ttk.Button(bar, text=tr("同步本机时间"), style="Ghost.TButton", command=self.app.sync_sel_time).pack(side="right", padx=4)
        ttk.Button(bar, text=tr("刷新 SEL"), style="Accent.TButton", command=self.load_sel).pack(side="right", padx=4)

        tw = tk.Frame(tab, bg=BG_INPUT)
        tw.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        cols = ("id", "time", "sensor", "dir", "desc", "hex")
        self.sel_tree = ttk.Treeview(tw, columns=cols, show="headings", style="Dark.Treeview")
        for cid, txt, w, anc in (
            ("id", "#ID", 54, "center"), ("time", "时间 (UTC+8)", 148, "center"),
            ("sensor", "传感器", 145, "w"), ("dir", "方向", 56, "center"),
            ("desc", "事件详情", 290, "w"), ("hex", "原始字节", 86, "center"),
        ):
            self.sel_tree.heading(cid, text=tr(txt))
            self.sel_tree.column(cid, width=w, anchor=anc)
        self.sel_tree.tag_configure("crit", foreground=ACCENT_RED)
        self.sel_tree.tag_configure("ok", foreground=ACCENT_GREEN)
        self.sel_tree.tag_configure("norm", foreground=FG_MAIN)
        sb = ttk.Scrollbar(tw, orient="vertical", command=self.sel_tree.yview, style="Dark.Vertical.TScrollbar")
        self.sel_tree.configure(yscrollcommand=sb.set)
        self.sel_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def _build_audit_tab(self) -> None:
        tab = tk.Frame(self.nb, bg=BG_CARD)
        self.nb.add(tab, text=tr("  BMC 审计与系统日志  "))

        bar = tk.Frame(tab, bg=BG_CARD)
        bar.pack(fill="x", padx=10, pady=(10, 6))
        self.v_log_kind = tk.StringVar(value="audit")
        for val, lbl in (("audit", "安全审计日志"), ("system", "BMC 系统日志")):
            tk.Radiobutton(
                bar, text=tr(lbl), value=val, variable=self.v_log_kind, command=self.load_bmc_logs,
                indicatoron=False, bg=BG_CARD2, fg=FG_MAIN, selectcolor=ACCENT_BLUE,
                activebackground="#2E3548", activeforeground="#FFFFFF", relief="flat",
                padx=10, pady=3, font=("Microsoft YaHei UI", 9),
            ).pack(side="left", padx=(0, 6))
        tk.Label(bar, text=tr("过滤:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left", padx=(8, 4))
        self.v_log_kw = tk.StringVar(value="")
        dark_entry(bar, self.v_log_kw, 24).pack(side="left")
        self.v_log_kw.trace_add("write", lambda *_: self._render_audit())
        ttk.Button(bar, text=tr("刷新日志"), style="Accent.TButton", command=self.load_bmc_logs).pack(side="right")

        tw = tk.Frame(tab, bg=BG_INPUT)
        tw.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.audit_tree = ttk.Treeview(tw, columns=("id", "time", "msg"), show="headings", style="Dark.Treeview")
        for cid, txt, w, anc in (("id", "#ID", 64, "center"), ("time", "时间 (UTC+8)", 152, "center"), ("msg", "日志内容", 580, "w")):
            self.audit_tree.heading(cid, text=tr(txt))
            self.audit_tree.column(cid, width=w, anchor=anc)
        sb = ttk.Scrollbar(tw, orient="vertical", command=self.audit_tree.yview, style="Dark.Vertical.TScrollbar")
        self.audit_tree.configure(yscrollcommand=sb.set)
        self.audit_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def _build_inv_tab(self) -> None:
        tab = tk.Frame(self.nb, bg=BG_CARD)
        self.nb.add(tab, text=tr("  完整硬件资产 (CPU/内存/硬盘/PCIe)  "))

        bar = tk.Frame(tab, bg=BG_CARD)
        bar.pack(fill="x", padx=10, pady=(10, 6))
        self.v_inv_sum = tk.StringVar(value=tr("点击「刷新全机资产」通过 Redfish 读取 CPU / 8通道内存 / 存储 / PCIe 清单"))
        tk.Label(bar, textvariable=self.v_inv_sum, fg=FG_SUB, bg=BG_CARD, font=("Microsoft YaHei UI", 9)).pack(side="left")
        ttk.Button(bar, text=tr("导出资产清单"), style="Ghost.TButton", command=self._export_inv).pack(side="right", padx=(4, 0))
        ttk.Button(bar, text=tr("刷新全机资产"), style="Accent.TButton", command=self.load_inventory).pack(side="right")

        tw = tk.Frame(tab, bg=BG_INPUT)
        tw.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.inv_tree = ttk.Treeview(tw, columns=("cat", "slot", "model", "detail"), show="headings", style="Dark.Treeview")
        for cid, txt, w, anc in (
            ("cat", "类别", 96, "center"), ("slot", "槽位 / ID", 130, "w"),
            ("model", "型号 / 规格", 240, "w"), ("detail", "详细参数 / SN", 340, "w"),
        ):
            self.inv_tree.heading(cid, text=tr(txt))
            self.inv_tree.column(cid, width=w, anchor=anc)
        sb = ttk.Scrollbar(tw, orient="vertical", command=self.inv_tree.yview, style="Dark.Vertical.TScrollbar")
        self.inv_tree.configure(yscrollcommand=sb.set)
        self.inv_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def load_sel(self) -> None:
        cli = self.app.get_ipmi()
        self.app.set_status("正在读取 SEL 硬件事件日志...")

        def task():
            entries = cli.read_sel_entries(max_records=250)
            ts = cli.get_sel_time()
            return entries, ts

        def done(res) -> None:
            entries, ts = res
            self.sel_cache = entries
            self.sel_tree.delete(*self.sel_tree.get_children())
            for e in entries:
                tag = "crit" if e.is_critical else ("ok" if e.direction == "恢复" else "norm")
                self.sel_tree.insert("", "end", tags=(tag,), values=(
                    f"#{e.record_id}", e.timestamp_str, f"{e.sensor_name} (#{e.sensor_num})",
                    tr(e.direction), e.event_desc, e.detail_hex,
                ))
            tz8 = datetime.timezone(datetime.timedelta(hours=8))
            dt_s = datetime.datetime.fromtimestamp(ts, tz=tz8).strftime("%Y-%m-%d %H:%M:%S")
            self.v_sel_info.set(tr_pair(
                f"共 {len(entries)} 条 SEL 记录  |  BMC 时钟: {dt_s}",
                f"{len(entries)} SEL Entries  |  BMC Clock: {dt_s}",
            ))
            self.app.set_status(f"已刷新 {len(entries)} 条 SEL 硬件日志")

        self.app.run_bg(task, done)

    def _clear_sel(self) -> None:
        if not messagebox.askyesno("确认清空 SEL", "确定清空 BMC 中保存的全部硬件事件日志？"):
            return
        cli = self.app.get_ipmi()
        self.app.run_bg(cli.clear_sel, lambda _x: (self.app.set_status("已清空 SEL 日志"), self.load_sel()))

    def _export_sel(self) -> None:
        if not self.sel_cache:
            self.app.set_status("当前没有可导出的 SEL 记录")
            return
        path = filedialog.asksaveasfilename(title="导出 SEL 日志", defaultextension=".txt",
                                            initialfile="s8030_sel.txt", filetypes=[("Text", "*.txt")])
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            for e in self.sel_cache:
                fh.write(f"#{e.record_id}\t{e.timestamp_str}\t{e.sensor_name}\t{e.direction}\t{e.event_desc}\t[{e.detail_hex}]\n")
        self.app.set_status(f"已导出 {len(self.sel_cache)} 条 SEL 到 {os.path.basename(path)}")

    def load_bmc_logs(self) -> None:
        rest = self.app.get_rest()
        kind = self.v_log_kind.get()
        fn = rest.get_audit_logs if kind == "audit" else rest.get_system_logs

        def done(rows) -> None:
            self.audit_cache = rows
            self._render_audit()
            self.app.set_status(f"已刷新 {len(rows)} 条 BMC {'审计' if kind == 'audit' else '系统'}日志")

        self.app.run_bg(fn, done)

    def _render_audit(self) -> None:
        kw = self.v_log_kw.get().strip().lower()
        self.audit_tree.delete(*self.audit_tree.get_children())
        for rid, dt, msg in self.audit_cache:
            if kw and kw not in msg.lower() and kw not in dt.lower():
                continue
            self.audit_tree.insert("", "end", values=(rid, dt, msg))

    def load_inventory(self) -> None:
        rest = self.app.get_rest()
        self.app.set_status("正在通过 Redfish 扫描 CPU / 内存 / 存储 / PCIe 资产...")

        def done(inv: dict[str, list[dict[str, str]]]) -> None:
            self.inv_cache = inv
            self.inv_tree.delete(*self.inv_tree.get_children())
            cat_map = (("cpu", "处理器"), ("memory", "内存条"), ("storage", "存储设备"), ("pcie", "PCIe 设备"))
            for key, label in cat_map:
                for row in inv.get(key, []):
                    self.inv_tree.insert("", "end", values=(tr(label), row["slot"], row["model"], row["detail"]))
            self.v_inv_sum.set(tr_pair(
                f"CPU: {len(inv['cpu'])} 颗  |  内存: {len(inv['memory'])} 条  |  "
                f"存储: {len(inv['storage'])} 项  |  在位 PCIe: {len(inv['pcie'])} 个",
                f"CPU: {len(inv['cpu'])}  |  DIMMs: {len(inv['memory'])}  |  "
                f"Storage: {len(inv['storage'])}  |  Present PCIe: {len(inv['pcie'])}",
            ))
            self.app.set_status("全机硬件资产清单刷新完成")

        self.app.run_bg(rest.get_inventory, done)

    def _export_inv(self) -> None:
        if not self.inv_cache:
            self.app.set_status("请先点击刷新全机资产")
            return
        path = filedialog.asksaveasfilename(title="导出硬件资产清单", defaultextension=".txt",
                                            initialfile="s8030_inventory.txt", filetypes=[("Text", "*.txt")])
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            for k, rows in self.inv_cache.items():
                fh.write(f"=== {k.upper()} ({len(rows)}) ===\n")
                for r in rows:
                    fh.write(f"  {r['slot']:<18} | {r['model']:<32} | {r['detail']}\n")
        self.app.set_status(f"硬件资产清单已保存到 {os.path.basename(path)}")
