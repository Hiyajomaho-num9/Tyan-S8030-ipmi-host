"""Tyan S8030 IPMI Host — 主窗口与侧边栏模块化调度器."""

from __future__ import annotations

import datetime
import os
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable

from tyan_s8030_host.core.automation import AlertNotifier, AppConfig, FanCurveEngine, load_config, save_config
from tyan_s8030_host.core.i18n import get_lang, set_lang, tr, tr_pair
from tyan_s8030_host.core.ipmi import (
    CHANNELS,
    IPMIClient,
    OEMConfigSnapshot,
    QuickTelemetry,
)
from tyan_s8030_host.core.rest import BMCRestClient
from tyan_s8030_host.desktop.tray import WindowsTray, generate_fan_icon, is_autostart_enabled, set_autostart
from tyan_s8030_host.remote.kvm_proxy import LocalKVMProxy
from tyan_s8030_host.remote.vmedia import VMediaStatus, VirtualCDROMMounter
from tyan_s8030_host.ui.kit import (
    ACCENT_AMBER,
    ACCENT_BLUE,
    ACCENT_CYAN,
    ACCENT_GREEN,
    ACCENT_RED,
    BG_APP,
    BG_CARD2,
    BG_INPUT,
    BG_PAGE,
    BG_SIDEBAR,
    BG_TOPBAR,
    BORDER_CLR,
    FG_MAIN,
    FG_MUTED,
    FG_SUB,
    NAV_ACTIVE_BG,
    NAV_HOVER_BG,
    apply_studio_theme,
    dark_check,
    dark_entry,
)
from tyan_s8030_host.ui.pages.bios import BiosPage
from tyan_s8030_host.ui.pages.dashboard import DashboardPage
from tyan_s8030_host.ui.pages.fans import FansPage
from tyan_s8030_host.ui.pages.logs_inventory import LogsInventoryPage
from tyan_s8030_host.ui.pages.power_oem import PowerOemPage
from tyan_s8030_host.ui.pages.remote_media import RemoteMediaPage
from tyan_s8030_host.ui.pages.sensors_alerts import SensorsAlertsPage
from tyan_s8030_host.ui.pages.system_tools import SystemToolsPage

NAV_GROUPS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("监控与控制", (
        ("dashboard", "总览与趋势曲线"),
        ("fans", "风扇与静音曲线"),
        ("remote", "远程 KVM 与介质"),
        ("sensors", "传感器与告警"),
    )),
    ("平台与系统", (
        ("power", "电源与硬件开关"),
        ("bios", "远程 BIOS 设置"),
        ("logs", "日志与硬件资产"),
        ("system", "系统与进阶工具"),
    )),
)


class S8030IpmiHostApp(tk.Tk):
    """Tyan S8030 IPMI Host 主窗口."""

    def __init__(self, start_minimized: bool = False) -> None:
        super().__init__()
        self.title("Tyan S8030 IPMI Host")
        self.configure(bg=BG_APP)
        self.geometry("1180x760")
        self.minsize(1020, 680)
        apply_studio_theme(self)

        self._closing = False
        self._poll_busy = False
        self._startup_applied = False
        self._curve_busy = False
        self._loaded_pages: set[str] = set()
        self._loaded_subtabs: set[str] = set()
        self._current_page = ""
        self._last_qt: QuickTelemetry | None = None
        self._last_oem: OEMConfigSnapshot | None = None
        self._shell_frames: list[tk.Widget] = []

        self._ipmi_lock = threading.Lock()
        self._ipmi: IPMIClient | None = None
        self._ipmi_creds: tuple[str, str, str] | None = None
        self._rest_lock = threading.Lock()
        self._rest: BMCRestClient | None = None
        self._rest_creds: tuple[str, str, str] | None = None

        self.cfg: AppConfig = load_config()
        set_lang(self.cfg.language)
        self.curve_engine = FanCurveEngine()

        self.v_host = tk.StringVar(value=self.cfg.bmc_host)
        self.v_user = tk.StringVar(value=self.cfg.bmc_user)
        self.v_pass = tk.StringVar(value=self.cfg.bmc_pass)
        self.v_auto_poll = tk.BooleanVar(value=bool(self.cfg.bmc_host and self.cfg.bmc_pass))
        self.v_autostart = tk.BooleanVar(value=is_autostart_enabled())
        self.v_status = tk.StringVar(
            value=tr("就绪，正在连接 BMC...") if (self.cfg.bmc_host and self.cfg.bmc_pass)
            else tr("请输入 BMC IP、账号和密码后点击「连接」")
        )

        self.v_pill_pwr = tk.StringVar(value="PWR: --")
        self.v_pill_watt = tk.StringVar(value="-- W")
        self.v_pill_temp = tk.StringVar(value="CPU --°C")
        self.v_pill_beep = tk.StringVar(value=tr("蜂鸣器: --"))
        self.v_side_iso = tk.StringVar(value=tr("虚拟光驱: 未挂载"))
        self.v_side_fw = tk.StringVar(value=tr("BMC: 未连接"))

        ico_dir = os.path.join(tempfile.gettempdir(), "tyan_s8030_ipmi_host_icons")
        os.makedirs(ico_dir, exist_ok=True)
        self._ico_ok = generate_fan_icon(
            os.path.join(ico_dir, "ok.ico"), (57, 201, 126, 255), (76, 141, 255, 255),
        )
        self._ico_alert = generate_fan_icon(
            os.path.join(ico_dir, "alert.ico"), (242, 95, 92, 255), (242, 184, 75, 255),
        )
        try:
            self.iconbitmap(self._ico_ok)
        except Exception:
            pass

        self.tray = WindowsTray(self, self._ico_ok, self._ico_alert)
        self.tray.start()
        self.notifier = AlertNotifier(self.tray.show_balloon)
        self.kvm_proxy = LocalKVMProxy(self._get_creds)
        self.vmedia = VirtualCDROMMounter(on_status=self._on_vmedia_status)

        self._nav_items: dict[str, tuple[tk.Frame, tk.Frame, tk.Label]] = {}
        self.pages: dict[str, tk.Widget] = {}
        self._build_topbar()
        self._build_workspace()
        self._build_footer()
        self._center_window()

        self.protocol("WM_DELETE_WINDOW", self._on_close_btn)
        self.select_page("dashboard")

        if start_minimized and self.tray.is_active():
            self.withdraw()

        self.after(150, self._startup_connect)

    # --- UI 搭建 ---

    def _build_topbar(self) -> None:
        bar = tk.Frame(self, bg=BG_TOPBAR, height=50)
        bar.pack(fill="x", side="top")
        div = tk.Frame(self, bg=BORDER_CLR, height=1)
        div.pack(fill="x", side="top")
        self._shell_frames.extend((bar, div))

        brand = tk.Frame(bar, bg=BG_TOPBAR)
        brand.pack(side="left", padx=(14, 10), pady=8)
        tk.Frame(brand, bg=ACCENT_BLUE, width=4, height=22).pack(side="left", padx=(0, 8))
        tk.Label(brand, text="S8030", fg="#FFFFFF", bg=BG_TOPBAR,
                 font=("Segoe UI", 11, "bold")).pack(side="left")
        tk.Label(brand, text=" IPMI HOST", fg=ACCENT_CYAN, bg=BG_TOPBAR,
                 font=("Segoe UI", 9, "bold")).pack(side="left", pady=(2, 0))

        conn = tk.Frame(bar, bg=BG_TOPBAR)
        conn.pack(side="left", padx=4, pady=8)
        tk.Label(conn, text=tr("IP:"), fg=FG_MUTED, bg=BG_TOPBAR, font=("Microsoft YaHei UI", 8)).pack(side="left")
        e_h = dark_entry(conn, self.v_host, 13)
        e_h.pack(side="left", padx=(3, 6))
        tk.Label(conn, text=tr("用户:"), fg=FG_MUTED, bg=BG_TOPBAR, font=("Microsoft YaHei UI", 8)).pack(side="left")
        e_u = dark_entry(conn, self.v_user, 7)
        e_u.pack(side="left", padx=(3, 6))
        tk.Label(conn, text=tr("密码:"), fg=FG_MUTED, bg=BG_TOPBAR, font=("Microsoft YaHei UI", 8)).pack(side="left")
        e_p = dark_entry(conn, self.v_pass, 10, show="*")
        e_p.pack(side="left", padx=(3, 8))
        for ent in (e_h, e_u, e_p):
            ent.bind("<Return>", lambda _e: self.reconnect_and_refresh())
        ttk.Button(conn, text=tr("连接"), style="Accent.TButton", command=self.reconnect_and_refresh).pack(side="left")

        right = tk.Frame(bar, bg=BG_TOPBAR)
        right.pack(side="right", padx=(6, 12), pady=8)
        lang_btn_txt = "中文" if get_lang() == "en" else "EN"
        ttk.Button(right, text=lang_btn_txt, width=5, style="Ghost.TButton",
                   command=self.toggle_language).pack(side="right", padx=(6, 0))
        dark_check(right, "自启", self.v_autostart, self._on_autostart_cb, bg=BG_TOPBAR).pack(side="right", padx=(4, 0))
        dark_check(right, "2s轮询", self.v_auto_poll, None, bg=BG_TOPBAR).pack(side="right", padx=(6, 2))

        def pill(var: tk.StringVar, fg: str) -> tk.Label:
            lbl = tk.Label(right, textvariable=var, fg=fg, bg=BG_INPUT,
                           highlightbackground=BORDER_CLR, highlightthickness=1,
                           font=("Consolas", 8, "bold"), padx=7, pady=3)
            lbl.pack(side="right", padx=3)
            return lbl

        self.lbl_pill_beep = pill(self.v_pill_beep, FG_SUB)
        self.lbl_pill_temp = pill(self.v_pill_temp, ACCENT_CYAN)
        self.lbl_pill_watt = pill(self.v_pill_watt, ACCENT_BLUE)
        self.lbl_pill_pwr = pill(self.v_pill_pwr, ACCENT_GREEN)

    def _build_workspace(self) -> None:
        ws = tk.Frame(self, bg=BG_APP)
        ws.pack(fill="both", expand=True)
        self._shell_frames.append(ws)

        side = tk.Frame(ws, bg=BG_SIDEBAR, width=188)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Frame(ws, bg=BORDER_CLR, width=1).pack(side="left", fill="y")

        nav_wrap = tk.Frame(side, bg=BG_SIDEBAR)
        nav_wrap.pack(fill="both", expand=True, pady=(10, 6))

        for g_idx, (group_title, items) in enumerate(NAV_GROUPS):
            tk.Label(
                nav_wrap, text=tr(group_title), fg=FG_MUTED, bg=BG_SIDEBAR,
                font=("Microsoft YaHei UI", 8, "bold"), anchor="w", padx=16,
            ).pack(fill="x", pady=(10 if g_idx > 0 else 2, 4))

            for key, label in items:
                row = tk.Frame(nav_wrap, bg=BG_SIDEBAR, cursor="hand2")
                row.pack(fill="x", padx=6, pady=1)
                ind = tk.Frame(row, bg=BG_SIDEBAR, width=3)
                ind.pack(side="left", fill="y")
                lbl = tk.Label(
                    row, text=tr(label), fg=FG_SUB, bg=BG_SIDEBAR,
                    font=("Microsoft YaHei UI", 9), anchor="w", padx=12, pady=8,
                )
                lbl.pack(side="left", fill="both", expand=True)
                self._nav_items[key] = (row, ind, lbl)

                def bind_nav(k: str, r: tk.Frame, i: tk.Frame, l: tk.Label) -> None:
                    for w in (r, i, l):
                        w.bind("<Button-1>", lambda _e, target=k: self.select_page(target))
                        w.bind("<Enter>", lambda _e, target=k: self._on_nav_hover(target, True))
                        w.bind("<Leave>", lambda _e, target=k: self._on_nav_hover(target, False))

                bind_nav(key, row, ind, lbl)

        side_foot = tk.Frame(side, bg=BG_CARD2, highlightbackground=BORDER_CLR, highlightthickness=1)
        side_foot.pack(side="bottom", fill="x", padx=10, pady=10)
        ttk.Button(
            side_foot, text=tr("一键打开 HTML5 KVM"), style="Accent.TButton",
            command=lambda: self.open_remote_window("kvm"),
        ).pack(fill="x", padx=8, pady=(8, 6))
        self.lbl_side_iso = tk.Label(
            side_foot, textvariable=self.v_side_iso, fg=FG_MUTED, bg=BG_CARD2,
            font=("Microsoft YaHei UI", 8), anchor="w",
        )
        self.lbl_side_iso.pack(fill="x", padx=8, pady=(0, 2))
        tk.Label(
            side_foot, textvariable=self.v_side_fw, fg=FG_MUTED, bg=BG_CARD2,
            font=("Consolas", 8), anchor="w",
        ).pack(fill="x", padx=8, pady=(0, 7))

        self.content = tk.Frame(ws, bg=BG_PAGE)
        self.content.pack(side="left", fill="both", expand=True)

        self.page_dashboard = DashboardPage(self.content, self)
        self.page_fans = FansPage(self.content, self)
        self.page_remote = RemoteMediaPage(self.content, self)
        self.page_sensors = SensorsAlertsPage(self.content, self)
        self.page_power = PowerOemPage(self.content, self)
        self.page_bios = BiosPage(self.content, self)
        self.page_logs = LogsInventoryPage(self.content, self)
        self.page_system = SystemToolsPage(self.content, self)

        self.pages = {
            "dashboard": self.page_dashboard,
            "fans": self.page_fans,
            "remote": self.page_remote,
            "sensors": self.page_sensors,
            "power": self.page_power,
            "bios": self.page_bios,
            "logs": self.page_logs,
            "system": self.page_system,
        }

        self.page_logs.nb.bind("<<NotebookTabChanged>>", self._on_logs_subtab)
        self.page_system.nb.bind("<<NotebookTabChanged>>", self._on_sys_subtab)

    def _build_footer(self) -> None:
        div = tk.Frame(self, bg=BORDER_CLR, height=1)
        div.pack(fill="x", side="bottom")
        foot = tk.Frame(self, bg=BG_TOPBAR, height=34)
        foot.pack(fill="x", side="bottom")
        self._shell_frames.extend((div, foot))
        tk.Label(foot, textvariable=self.v_status, fg=FG_SUB, bg=BG_TOPBAR,
                 font=("Microsoft YaHei UI", 8), anchor="w").pack(side="left", padx=12, pady=5)
        ttk.Button(foot, text=tr("退出"), style="Danger.TButton", command=self.quit_app).pack(side="right", padx=(4, 10), pady=4)
        ttk.Button(foot, text=tr("缩到托盘"), style="Ghost.TButton", command=self.hide_to_tray).pack(side="right", padx=4, pady=4)
        ttk.Button(foot, text=tr("立即刷新"), style="Ghost.TButton",
                   command=lambda: self.refresh_async(is_poll=False)).pack(side="right", padx=4, pady=4)

    def toggle_language(self, target_lang: str | None = None) -> None:
        """热切换界面语言 (ZH <-> EN)，保留所有活跃连接、曲线历史与虚拟光驱挂载."""
        new_lang = set_lang(target_lang if target_lang else ("en" if get_lang() == "zh" else "zh"))
        self.cfg.language = new_lang
        try:
            save_config(self.cfg)
        except Exception:
            pass

        cur_page = self._current_page or "dashboard"
        pwr_hist = list(self.page_dashboard.chart_pwr._s1)
        cpu_hist = list(self.page_dashboard.chart_temp._s1)
        mos_hist = list(self.page_dashboard.chart_temp._s2)

        for frame in self._shell_frames:
            try:
                frame.destroy()
            except Exception:
                pass
        self._shell_frames.clear()
        self._nav_items.clear()
        self.pages.clear()
        self._loaded_pages.clear()
        self._loaded_subtabs.clear()
        self._current_page = ""

        self._build_topbar()
        self._build_workspace()
        self._build_footer()

        # 恢复趋势曲线历史与最新遥测
        self.page_dashboard.chart_pwr._s1.extend(pwr_hist)
        self.page_dashboard.chart_temp._s1.extend(cpu_hist)
        self.page_dashboard.chart_temp._s2.extend(mos_hist)
        self.page_dashboard.chart_pwr.redraw()
        self.page_dashboard.chart_temp.redraw()

        if self._last_oem is not None:
            self.on_oem_loaded(self._last_oem)
        if self._last_qt is not None:
            self._render_quick(self._last_qt)
        self._on_vmedia_status(self.vmedia.get_status())
        self.select_page(cur_page)
        self.set_status("Switched interface language to English" if new_lang == "en" else "界面语言已切换为简体中文")

    def _center_window(self) -> None:
        self.update_idletasks()
        w, h = 1180, 760
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x = max(20, (sw - w) // 2)
        y = max(20, (sh - h) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")

    # --- 导航切换与懒加载 ---

    def _on_nav_hover(self, key: str, enter: bool) -> None:
        if key == self._current_page:
            return
        row, ind, lbl = self._nav_items[key]
        bg = NAV_HOVER_BG if enter else BG_SIDEBAR
        row.configure(bg=bg)
        ind.configure(bg=bg)
        lbl.configure(bg=bg, fg=FG_MAIN if enter else FG_SUB)

    def select_page(self, key: str) -> None:
        if key not in self.pages:
            return
        if self._current_page and self._current_page in self.pages:
            self.pages[self._current_page].pack_forget()
            r0, i0, l0 = self._nav_items[self._current_page]
            r0.configure(bg=BG_SIDEBAR)
            i0.configure(bg=BG_SIDEBAR)
            l0.configure(bg=BG_SIDEBAR, fg=FG_SUB, font=("Microsoft YaHei UI", 9))

        self._current_page = key
        self.pages[key].pack(fill="both", expand=True)
        r1, i1, l1 = self._nav_items[key]
        r1.configure(bg=NAV_ACTIVE_BG)
        i1.configure(bg=ACCENT_BLUE)
        l1.configure(bg=NAV_ACTIVE_BG, fg="#FFFFFF", font=("Microsoft YaHei UI", 9, "bold"))

        if key not in self._loaded_pages and self._has_creds():
            self._loaded_pages.add(key)
            if key == "remote":
                self.page_remote.load_sessions_and_video()
            elif key == "sensors":
                self.page_sensors.load_sensors(refresh_thresh=True)
            elif key == "power":
                self.page_power.load_oem()
            elif key == "bios":
                self.page_bios.load_bios()
            elif key == "logs":
                self.page_logs.load_sel()
            elif key == "system":
                self.page_system.load_net_ntp_ssl()

    def _on_logs_subtab(self, _e=None) -> None:
        if self._current_page != "logs" or not self._has_creds():
            return
        idx = self.page_logs.nb.index("current")
        tag = f"logs_{idx}"
        if tag in self._loaded_subtabs:
            return
        self._loaded_subtabs.add(tag)
        if idx == 1:
            self.page_logs.load_bmc_logs()
        elif idx == 2:
            self.page_logs.load_inventory()

    def _on_sys_subtab(self, _e=None) -> None:
        if self._current_page != "system" or not self._has_creds():
            return
        idx = self.page_system.nb.index("current")
        tag = f"sys_{idx}"
        if tag in self._loaded_subtabs:
            return
        self._loaded_subtabs.add(tag)
        if idx == 1:
            self.page_system.load_users_services_fw()
        elif idx == 2:
            self.page_system.load_fw_versions()

    # --- 客户端连接与线程调度 ---

    def _get_creds(self) -> tuple[str, str, str]:
        return (self.v_host.get().strip(), self.v_user.get().strip(), self.v_pass.get())

    def _has_creds(self) -> bool:
        h, u, p = self._get_creds()
        return bool(h and u and p)

    def _persist_creds(self) -> None:
        h, u, p = self._get_creds()
        if h and u:
            self.cfg.bmc_host = h
            self.cfg.bmc_user = u
            self.cfg.bmc_pass = p
            try:
                save_config(self.cfg)
            except Exception:
                pass

    def get_ipmi(self) -> IPMIClient:
        creds = self._get_creds()
        with self._ipmi_lock:
            if self._ipmi is None or self._ipmi_creds != creds:
                if self._ipmi is not None:
                    try:
                        self._ipmi.close()
                    except Exception:
                        pass
                self._ipmi = IPMIClient(*creds)
                self._ipmi_creds = creds
            return self._ipmi

    def get_rest(self) -> BMCRestClient:
        creds = self._get_creds()
        with self._rest_lock:
            if self._rest is None or self._rest_creds != creds:
                if self._rest is not None:
                    try:
                        self._rest.close()
                    except Exception:
                        pass
                self._rest = BMCRestClient(*creds)
                self._rest_creds = creds
            return self._rest

    def reconnect_and_refresh(self) -> None:
        if not self._has_creds():
            self.set_status("请填写完整的 BMC IP、用户名与密码")
            return
        self._persist_creds()
        with self._ipmi_lock:
            if self._ipmi is not None:
                try:
                    self._ipmi.close()
                except Exception:
                    pass
                self._ipmi = None
        with self._rest_lock:
            if self._rest is not None:
                try:
                    self._rest.close()
                except Exception:
                    pass
                self._rest = None
        self._loaded_pages.clear()
        self._loaded_subtabs.clear()
        self.page_fans.reset_init()
        self.v_auto_poll.set(True)
        self.set_status(f"正在重新连接到 {self.v_host.get().strip()}...")
        self.refresh_async(is_poll=False)
        self._fetch_hw_summary_bg()

    def set_status(self, text: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.v_status.set(f"[{ts}] {text}")

    def run_bg(self, fn: Callable[[], Any], on_ok: Callable[[Any], None],
               on_err: Callable[[Exception], None] | None = None, is_poll: bool = False) -> None:
        if is_poll:
            if self._poll_busy or self._closing:
                return
            self._poll_busy = True

        def worker() -> None:
            try:
                res = fn()
            except Exception as exc:
                if not self._closing:
                    def handle_err(e: Exception = exc) -> None:
                        if is_poll:
                            self._poll_busy = False
                        if on_err:
                            on_err(e)
                        else:
                            self.set_status(f"错误: {e}")
                    self.after(0, handle_err)
                return
            if not self._closing:
                def handle_ok(r: Any = res) -> None:
                    if is_poll:
                        self._poll_busy = False
                    on_ok(r)
                self.after(0, handle_ok)

        threading.Thread(target=worker, daemon=True).start()

    # --- 启动轮询与自动化引擎 ---

    def _startup_connect(self) -> None:
        if self._has_creds():
            self.refresh_async(is_poll=False)
            self._fetch_hw_summary_bg()
        self._schedule_poll()

    def _schedule_poll(self) -> None:
        if self._closing:
            return
        self.after(2000, self._poll_tick)

    def _poll_tick(self) -> None:
        if self._closing:
            return
        if self.v_auto_poll.get() and self._has_creds():
            self.refresh_async(is_poll=True)
        self._schedule_poll()

    def _fetch_hw_summary_bg(self) -> None:
        cli = self.get_ipmi()
        self.run_bg(cli.read_oem_and_system, self.on_oem_loaded, on_err=lambda _e: None)

    def on_oem_loaded(self, oem: OEMConfigSnapshot) -> None:
        self._last_oem = oem
        self.page_dashboard.v_hw.set(f"{oem.board_mfg} {oem.board_model}")
        self.page_dashboard.v_hw_sub.set(
            f"BMC {oem.fw_version} | TDP {oem.cpu_tdp_watts}W | {oem.board_serial}"
        )
        self.v_side_fw.set(f"BMC {oem.fw_version} · {oem.board_model}")

    def refresh_async(self, is_poll: bool = False) -> None:
        if not self._has_creds():
            if not is_poll:
                self.set_status("请先输入 BMC IP、用户名与密码")
            return
        cli = self.get_ipmi()

        def on_ok(qt: QuickTelemetry) -> None:
            self._last_qt = qt
            self._render_quick(qt)
            if not self._startup_applied:
                self._startup_applied = True
                if self.cfg.restore_pwm_on_start and self.cfg.saved_pwm:
                    self._restore_saved_pwm_bg()
            if not is_poll:
                self.set_status("实时遥测刷新成功")
            self._run_automation(qt)

        def on_err(exc: Exception) -> None:
            self.set_status(f"BMC 通信失败: {exc}")

        self.run_bg(cli.read_quick, on_ok, on_err=on_err, is_poll=is_poll)

    def _render_quick(self, qt: QuickTelemetry) -> None:
        if qt.chassis_on is not None:
            self.v_pill_pwr.set("PWR: ON" if qt.chassis_on else "PWR: OFF")
            self.lbl_pill_pwr.configure(fg=ACCENT_GREEN if qt.chassis_on else ACCENT_RED)
        self.v_pill_watt.set(f"{qt.power_watts} W" if qt.power_watts is not None else "-- W")
        if qt.cpu_temp is not None:
            self.v_pill_temp.set(f"CPU {qt.cpu_temp}°C")
            clr = ACCENT_RED if qt.cpu_temp >= 85 else (ACCENT_AMBER if qt.cpu_temp >= 72 else ACCENT_CYAN)
            self.lbl_pill_temp.configure(fg=clr)
        if qt.beeper_enabled is not None:
            self.v_pill_beep.set(tr("蜂鸣: 开") if qt.beeper_enabled else tr("蜂鸣: 静音"))
            self.lbl_pill_beep.configure(fg=ACCENT_AMBER if qt.beeper_enabled else FG_MUTED)

        self.page_dashboard.update_quick(qt)
        self.page_fans.update_quick(qt)
        self.tray.update_state(qt)

    def _restore_saved_pwm_bg(self) -> None:
        saved = dict(self.cfg.saved_pwm)
        if not saved:
            return
        cli = self.get_ipmi()

        def task() -> int:
            cnt = 0
            for k, duty in saved.items():
                pid = int(k)
                if 0 <= pid <= 5:
                    cli.set_pwm_manual(pid, int(duty))
                    cnt += 1
            return cnt

        self.run_bg(task, lambda n: (self.set_status(f"启动已自动恢复 {n} 路已保存手动 PWM"),
                                     self.refresh_async(is_poll=False)))

    def _run_automation(self, qt: QuickTelemetry) -> None:
        self.notifier.check(self.cfg, qt)
        if self._curve_busy:
            return
        updates = self.curve_engine.evaluate(self.cfg, qt)
        if not updates:
            return
        self._curve_busy = True
        cli = self.get_ipmi()

        def task() -> list[str]:
            msgs: list[str] = []
            for pid, duty, reason in updates:
                cli.set_pwm_manual(pid, duty)
                msgs.append(f"0x{pid:02X}→{duty}%({reason})")
            return msgs

        def done(msgs: list[str]) -> None:
            self._curve_busy = False
            self.set_status("静音曲线自动调速: " + ", ".join(msgs))

        def err(exc: Exception) -> None:
            self._curve_busy = False
            self.set_status(f"静音曲线调速失败: {exc}")

        self.run_bg(task, done, on_err=err)

    # --- 风扇 / FSC / Floor Duty 控制 ---

    def apply_channel(self, pwm_id: int, duty: int) -> None:
        cli = self.get_ipmi()
        self.set_status(f"正在下发 PWM 0x{pwm_id:02X} = 手动 {duty}%...")

        def task() -> QuickTelemetry:
            cli.set_pwm_manual(pwm_id, duty)
            return cli.read_quick()

        def done(qt: QuickTelemetry) -> None:
            self._render_quick(qt)
            self.page_fans.rows[pwm_id].set_slider_value(duty)
            self.set_status(f"通道 0x{pwm_id:02X} 已设为手动 {duty}%")

        self.run_bg(task, done)

    def auto_channel(self, pwm_id: int) -> None:
        cli = self.get_ipmi()
        rule = self.cfg.get_curve(pwm_id)
        if rule.enabled:
            rule.enabled = False
            self.cfg.set_curve(pwm_id, rule)
            save_config(self.cfg)
            self.curve_engine.reset(pwm_id)
        self.set_status(f"正在恢复 PWM 0x{pwm_id:02X} 为 BMC 自动温控...")

        def task() -> QuickTelemetry:
            cli.set_pwm_auto(pwm_id)
            return cli.read_quick()

        self.run_bg(task, lambda qt: (self._render_quick(qt),
                                      self.set_status(f"通道 0x{pwm_id:02X} 已恢复 BMC 自动温控")))

    def all_auto_confirm(self) -> None:
        if not messagebox.askyesno(
            "确认全部恢复自动",
            "将把 0x00~0x05 全部恢复为 BMC 自动温控并停用软件曲线。\n注意：如果某路接有高速暴力风扇，恢复自动后可能短暂提速。确定继续？",
        ):
            return
        for ch in CHANNELS:
            r = self.cfg.get_curve(ch.pwm_id)
            if r.enabled:
                r.enabled = False
                self.cfg.set_curve(ch.pwm_id, r)
        save_config(self.cfg)
        self.curve_engine.reset()
        cli = self.get_ipmi()

        def task() -> QuickTelemetry:
            for ch in CHANNELS:
                cli.set_pwm_auto(ch.pwm_id)
            return cli.read_quick()

        self.run_bg(task, lambda qt: (self._render_quick(qt), self.set_status("0x00~0x05 已全部恢复自动温控")))

    def set_fsc(self, enabled: bool) -> None:
        if not enabled:
            if not messagebox.askyesno("确认关闭全局 FSC", "关闭 FSC 会停用 BMC 自动温控表并写入 EEPROM，确定关闭？"):
                return
        cli = self.get_ipmi()

        def task() -> QuickTelemetry:
            cli.set_fsc_enable(enabled)
            return cli.read_quick()

        self.run_bg(task, lambda qt: (self._render_quick(qt),
                                      self.set_status(f"全局 FSC 已{'开启' if enabled else '关闭'}")))

    def apply_floor_duty(self, enabled: bool, duty: int) -> None:
        duty = max(0, min(100, int(duty)))
        if enabled and duty > 35:
            if not messagebox.askyesno(
                "高转速提醒",
                f"全局 Floor Duty 会同时作用于 0x00~0x07 全部通道（含暴力风扇）！\n确定设为 {duty}%？",
            ):
                return
        cli = self.get_ipmi()

        def task() -> QuickTelemetry:
            cli.set_floor_duty(enabled, duty)
            return cli.read_quick()

        self.run_bg(task, lambda qt: (self._render_quick(qt),
                                      self.set_status(f"全局 Floor Duty 已设: {'启用' if enabled else '关闭'} {duty}%")))

    # --- 远程 KVM / 虚拟光驱 / 快捷操作 ---

    def open_remote_window(self, target: str = "kvm") -> None:
        if not self._has_creds():
            self.set_status("请先填写 BMC IP、账号和密码")
            return
        self.set_status(f"正在通过本地代理自动登录并打开 {target.upper()} 窗口...")
        self.run_bg(lambda: self.kvm_proxy.launch_window(target), self.set_status)

    def mount_iso(self, path: str) -> None:
        if not self._has_creds():
            self.set_status("请先填写 BMC IP、账号和密码")
            return
        host, user, pw = self._get_creds()
        try:
            self.vmedia.mount(host, user, pw, path)
            self.set_status(f"正在挂载虚拟光驱: {os.path.basename(path)}...")
        except Exception as exc:
            self.set_status(f"挂载 ISO 失败: {exc}")

    def unmount_iso(self) -> None:
        self.set_status("正在卸载本地 ISO 虚拟光驱...")
        self.run_bg(self.vmedia.unmount, lambda _r: self.set_status("虚拟光驱已卸载"))

    def _on_vmedia_status(self, st: VMediaStatus) -> None:
        if self._closing:
            return
        self.tray.set_iso_mounted(st.mounted)

        def apply_ui() -> None:
            self.page_remote.render_vmedia_status(st)
            if st.mounted:
                self.v_side_iso.set(f"ISO: {st.iso_name[:16]}")
                self.lbl_side_iso.configure(fg=ACCENT_GREEN)
            else:
                self.v_side_iso.set(tr("虚拟光驱: 未挂载"))
                self.lbl_side_iso.configure(fg=FG_MUTED)

        self.after(0, apply_ui)

    def toggle_beeper(self) -> None:
        cur = self._last_qt.beeper_enabled if self._last_qt else None
        target = not bool(cur) if cur is not None else False
        cli = self.get_ipmi()

        def task() -> QuickTelemetry:
            cli.set_beeper(target)
            return cli.read_quick()

        self.run_bg(task, lambda qt: (self._render_quick(qt),
                                      self.set_status(f"BMC 报警蜂鸣器已{'开启' if target else '静音'} (已写 EEPROM)")))

    def do_uid(self, seconds: int = 15, force_on: bool = False) -> None:
        cli = self.get_ipmi()
        desc = "常亮" if force_on else (f"闪烁 {seconds} 秒" if seconds > 0 else "关闭")
        self.run_bg(lambda: cli.chassis_identify(seconds, force_on),
                    lambda _r: self.set_status(f"UID 定位灯已设为: {desc}"))

    def quick_boot_override(self, dev_code: int, name: str) -> None:
        cli = self.get_ipmi()
        self.run_bg(lambda: cli.set_boot_device(dev_code, uefi=True, persistent=False),
                    lambda _r: self.set_status(f"已设置下次开机一次性引导: {name} (UEFI)"))

    def do_power_confirm(self, action_code: int, title: str) -> None:
        if not messagebox.askyesno("高危电源确认", f"确定向服务器发送 IPMI 电源命令：\n\n  {title}\n\n请确认主机业务可中断！"):
            return
        cli = self.get_ipmi()
        self.run_bg(lambda: cli.chassis_power(action_code),
                    lambda _r: (self.set_status(f"已发送电源命令: {title}"),
                                self.after(1500, lambda: self.refresh_async(is_poll=False))))

    def sync_sel_time(self) -> None:
        cli = self.get_ipmi()
        self.run_bg(cli.sync_sel_time, lambda _ts: self.set_status("已将本机当前 UTC 时间同步到 BMC SEL 时钟"))

    # --- 托盘与窗口生命周期 ---

    def _on_autostart_cb(self) -> None:
        want = bool(self.v_autostart.get())
        try:
            set_autostart(want)
            self.set_status(f"已{'开启' if want else '关闭'} Windows 开机自启动")
        except Exception as exc:
            self.v_autostart.set(is_autostart_enabled())
            self.set_status(f"修改开机自启动失败: {exc}")

    def toggle_autostart(self) -> None:
        self.v_autostart.set(not is_autostart_enabled())
        self._on_autostart_cb()

    def is_visible(self) -> bool:
        return self.state() != "withdrawn"

    def hide_to_tray(self) -> None:
        if self.tray.is_active():
            self.withdraw()
        else:
            self.iconify()

    def show_window(self) -> None:
        self.deiconify()
        self.state("normal")
        self.lift()
        self.focus_force()

    def toggle_visibility(self) -> None:
        if self.is_visible():
            self.hide_to_tray()
        else:
            self.show_window()

    def _on_close_btn(self) -> None:
        if self.tray.is_active():
            self.hide_to_tray()
        else:
            self.quit_app()

    def quit_app(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            self.vmedia.unmount()
        except Exception:
            pass
        try:
            self.kvm_proxy.stop()
        except Exception:
            pass
        try:
            self.tray.stop()
        except Exception:
            pass
        with self._ipmi_lock:
            if self._ipmi is not None:
                try:
                    self._ipmi.close()
                except Exception:
                    pass
                self._ipmi = None
        with self._rest_lock:
            if self._rest is not None:
                try:
                    self._rest.close()
                except Exception:
                    pass
                self._rest = None
        try:
            self.destroy()
        except Exception:
            pass


def run() -> None:
    minimized = "--minimized" in sys.argv
    app = S8030IpmiHostApp(start_minimized=minimized)
    app.mainloop()
