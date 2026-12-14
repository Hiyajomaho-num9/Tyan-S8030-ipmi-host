"""页面 5: 远程 BIOS 设置 (Redfish /Systems/Self/Bios + /Bios/SD + Registry)."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING, Any

from tyan_s8030_host.core.i18n import tr, tr_bios_pending, tr_pair
from tyan_s8030_host.core.rest import BiosAttrItem
from tyan_s8030_host.ui.kit import (
    ACCENT_AMBER,
    ACCENT_BLUE,
    ACCENT_CYAN,
    BG_CARD,
    BG_INPUT,
    BG_PAGE,
    BORDER_CLR,
    FG_MAIN,
    FG_MUTED,
    dark_check,
    dark_entry,
    make_card,
)

if TYPE_CHECKING:
    from tyan_s8030_host.app import S8030IpmiHostApp


class BiosPage(tk.Frame):
    """页面 5: 远程 BIOS 设置 (Redfish /Systems/Self/Bios + /Bios/SD + Registry)."""

    def __init__(self, parent: tk.Widget, app: S8030IpmiHostApp) -> None:
        super().__init__(parent, bg=BG_PAGE)
        self.app = app
        self.items: list[BiosAttrItem] = []
        self.by_name: dict[str, BiosAttrItem] = {}
        self.queue: dict[str, Any] = {}
        self.selected: BiosAttrItem | None = None

        # 顶部筛选条
        top_c, top_b = make_card(self, "远程 BIOS 设置 (Redfish Bios/SD，修改将于下次重启生效)", ACCENT_BLUE)
        top_c.pack(fill="x", padx=12, pady=(12, 8))

        r1 = tk.Frame(top_b, bg=BG_CARD)
        r1.pack(fill="x")
        tk.Label(r1, text=tr("搜索:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left", padx=(0, 4))
        self.v_search = tk.StringVar(value="")
        ent = dark_entry(r1, self.v_search, 24)
        ent.pack(side="left", padx=(0, 10))
        self.v_search.trace_add("write", lambda *_: self.render_tree())

        tk.Label(r1, text=tr("分类:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left", padx=(0, 4))
        self._cats = ("全部", "CPU与功耗", "内存与NUMA", "PCIe与拆分", "启动与外设", "硬件监控与BMC", "其它")
        self.v_cat = tk.StringVar(value=tr("全部"))
        cb = ttk.Combobox(r1, textvariable=self.v_cat, state="readonly", style="Dark.TCombobox",
                          values=[tr(c) for c in self._cats],
                          width=16)
        cb.pack(side="left", padx=(0, 10))
        cb.bind("<<ComboboxSelected>>", lambda _e: self.render_tree())

        self.v_only_diff = tk.BooleanVar(value=False)
        dark_check(r1, "仅看已改/待生效", self.v_only_diff, self.render_tree).pack(side="left")

        self.v_count = tk.StringVar(value=tr("未加载"))
        tk.Label(r1, textvariable=self.v_count, fg=FG_MUTED, bg=BG_CARD, font=("Consolas", 8)).pack(side="right", padx=(8, 0))
        ttk.Button(r1, text=tr("刷新 BIOS 属性"), style="Accent.TButton", command=self.load_bios).pack(side="right")

        # 中部列表
        mid = tk.Frame(self, bg=BG_INPUT, highlightbackground=BORDER_CLR, highlightthickness=1)
        mid.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        cols = ("name", "display", "cur", "pend", "type")
        self.tree = ttk.Treeview(mid, columns=cols, show="headings", style="Dark.Treeview")
        for cid, txt, w, anc in (
            ("name", "属性代码", 150, "w"),
            ("display", "BIOS 选项说明", 260, "w"),
            ("cur", "当前值", 140, "w"),
            ("pend", "待生效 / 队列值", 150, "w"),
            ("type", "类型", 88, "center"),
        ):
            self.tree.heading(cid, text=tr(txt))
            self.tree.column(cid, width=w, anchor=anc)
        self.tree.tag_configure("normal", foreground=FG_MAIN)
        self.tree.tag_configure("changed", foreground=ACCENT_AMBER)
        self.tree.tag_configure("ro", foreground=FG_MUTED)
        sb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview, style="Dark.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        # 底部编辑器
        ed_c, ed_b = make_card(self, "修改选中项并批量提交", ACCENT_AMBER)
        ed_c.pack(fill="x", padx=12, pady=(0, 12))
        self.v_sel_title = tk.StringVar(value=tr("请在上方列表中点击一个 BIOS 选项"))
        self.v_sel_help = tk.StringVar(value="")
        tk.Label(ed_b, textvariable=self.v_sel_title, fg=ACCENT_CYAN, bg=BG_CARD,
                 font=("Consolas", 9, "bold"), anchor="w").pack(fill="x")
        tk.Label(ed_b, textvariable=self.v_sel_help, fg=FG_MUTED, bg=BG_CARD,
                 font=("Microsoft YaHei UI", 8), anchor="w", wraplength=880, justify="left").pack(fill="x", pady=(2, 6))

        ctl = tk.Frame(ed_b, bg=BG_CARD)
        ctl.pack(fill="x")
        tk.Label(ctl, text=tr("新值:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left", padx=(0, 6))
        self.v_edit_val = tk.StringVar(value="")
        self.cb_val = ttk.Combobox(ctl, textvariable=self.v_edit_val, style="Dark.TCombobox", width=30)
        self.cb_val.pack(side="left", padx=(0, 8))
        ttk.Button(ctl, text=tr("加入提交队列"), style="Ghost.TButton", command=self._stage_edit).pack(side="left", padx=3)
        ttk.Button(ctl, text=tr("移出队列"), style="Ghost.TButton", command=self._unstage_selected).pack(side="left", padx=3)
        ttk.Button(ctl, text=tr("清空队列"), style="Ghost.TButton", command=self._clear_queue).pack(side="left", padx=3)

        self.btn_commit = ttk.Button(ctl, text=tr_pair("提交到 BMC (0 项)", "Commit to BMC (0)"), style="Accent.TButton", command=self._commit_queue)
        self.btn_commit.pack(side="right")

    def load_bios(self) -> None:
        rest = self.app.get_rest()
        self.app.set_status("正在读取 Redfish BIOS 属性与词典...")

        def done(items: list[BiosAttrItem]) -> None:
            self.items = items
            self.by_name = {i.name: i for i in items}
            self.render_tree()
            self.app.set_status(f"已加载 {len(items)} 项远程 BIOS 属性")

        self.app.run_bg(rest.get_bios_attributes, done)

    def render_tree(self) -> None:
        kw = self.v_search.get().strip().lower()
        cat_disp = self.v_cat.get()
        cat = next((c for c in self._cats if tr(c) == cat_disp or c == cat_disp), "全部")
        only_diff = bool(self.v_only_diff.get())
        self.tree.delete(*self.tree.get_children())
        shown = 0
        for it in self.items:
            if cat != "全部" and it.category != cat:
                continue
            if kw and kw not in it.name.lower() and kw not in it.display_name.lower() and kw not in it.help_text.lower():
                continue
            has_q = it.name in self.queue
            eff_pend = self.queue[it.name] if has_q else it.pending
            is_diff = has_q or (it.pending != it.current)
            if only_diff and not is_diff:
                continue
            pend_txt = tr_bios_pending(f"[队列] {eff_pend}") if has_q else (f"* {it.pending}" if it.pending != it.current else str(it.pending))
            tag = "changed" if is_diff else ("ro" if it.read_only else "normal")
            ro_txt = tr_pair(f"{it.attr_type} (只读)", f"{it.attr_type} (RO)") if it.read_only else it.attr_type
            self.tree.insert("", "end", iid=it.name, tags=(tag,), values=(
                it.name, it.display_name, str(it.current), pend_txt, ro_txt,
            ))
            shown += 1
        self.v_count.set(tr_pair(f"显示 {shown} / 共 {len(self.items)} 项", f"Showing {shown} / {len(self.items)}"))
        self.btn_commit.configure(text=tr_pair(f"提交到 BMC ({len(self.queue)} 项)", f"Commit to BMC ({len(self.queue)})"))

    def _on_select(self, _e=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        it = self.by_name.get(sel[0])
        if not it:
            return
        self.selected = it
        b_hint = ""
        if it.lower_bound is not None or it.upper_bound is not None:
            b_hint = f"  [范围: {it.lower_bound} ~ {it.upper_bound}]"
        self.v_sel_title.set(f"{it.name} — {it.display_name} ({it.attr_type}{' · 只读' if it.read_only else ''}){b_hint}")
        self.v_sel_help.set(it.help_text or "无额外说明")
        cur_val = self.queue.get(it.name, it.pending)
        if it.allowed_values:
            self.cb_val.configure(values=it.allowed_values, state="readonly")
        elif it.attr_type == "Boolean":
            self.cb_val.configure(values=("True", "False"), state="readonly")
        else:
            self.cb_val.configure(values=(), state="normal")
        self.v_edit_val.set(str(cur_val))

    def _stage_edit(self) -> None:
        it = self.selected
        if not it:
            return
        if it.read_only:
            self.app.set_status(f"{it.name} 为只读属性，无法修改")
            return
        raw = self.v_edit_val.get().strip()
        try:
            if it.attr_type == "Integer":
                val: Any = int(raw)
                if it.lower_bound is not None and val < it.lower_bound:
                    raise ValueError(f"不能小于 {it.lower_bound}")
                if it.upper_bound is not None and val > it.upper_bound:
                    raise ValueError(f"不能大于 {it.upper_bound}")
            elif it.attr_type == "Boolean":
                val = raw.lower() in ("true", "1", "yes", "enabled")
            else:
                val = raw
        except ValueError as exc:
            self.app.set_status(f"值格式无效: {exc}")
            return
        self.queue[it.name] = val
        self.render_tree()
        self.app.set_status(f"已加入待提交队列: {it.name} = {val}")

    def _unstage_selected(self) -> None:
        if self.selected and self.selected.name in self.queue:
            self.queue.pop(self.selected.name, None)
            self.render_tree()

    def _clear_queue(self) -> None:
        self.queue.clear()
        self.render_tree()
        self.app.set_status("已清空本地 BIOS 待提交队列")

    def _commit_queue(self) -> None:
        if not self.queue:
            self.app.set_status("待提交队列为空")
            return
        preview = "\n".join(f"• {k}: {self.by_name[k].current} -> {v}" for k, v in list(self.queue.items())[:15])
        if len(self.queue) > 15:
            preview += f"\n... 共 {len(self.queue)} 项"
        if not messagebox.askyesno("确认提交远程 BIOS 修改",
                                   f"以下修改将通过 Redfish 写入 /Bios/SD，在下次主机重启后生效：\n\n{preview}\n\n确定提交？"):
            return
        payload = dict(self.queue)
        rest = self.app.get_rest()

        def done(_r) -> None:
            self.queue.clear()
            self.app.set_status(f"已提交 {len(payload)} 项 BIOS 设置到 BMC（下次重启生效）")
            self.load_bios()

        self.app.run_bg(lambda: rest.patch_bios_attributes(payload), done)
