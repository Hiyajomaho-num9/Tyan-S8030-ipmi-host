"""页面 4: 电源控制、前面板按键锁、来电/引导策略、TYAN OEM EEPROM 开关与 Clear CMOS."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import TYPE_CHECKING

from tyan_s8030_host.core.i18n import tr, tr_pair
from tyan_s8030_host.core.ipmi import (
    BOOT_DEVICE_LABELS,
    OEMConfigSnapshot,
    PSU_CR_LABELS,
    RESTORE_POLICY_LABELS,
)
from tyan_s8030_host.ui.kit import (
    ACCENT_AMBER,
    ACCENT_BLUE,
    ACCENT_CYAN,
    ACCENT_GREEN,
    ACCENT_RED,
    BG_CARD,
    BG_INPUT,
    BG_PAGE,
    FG_MUTED,
    FG_SUB,
    ScrollablePage,
    dark_check,
    dark_spin,
    make_card,
)

if TYPE_CHECKING:
    from tyan_s8030_host.app import S8030IpmiHostApp


class PowerOemPage(ScrollablePage):
    """页面 4: 电源控制 / 前面板按键锁 / 引导覆盖 / TYAN OEM EEPROM 开关 / Clear CMOS."""

    def __init__(self, parent: tk.Widget, app: S8030IpmiHostApp) -> None:
        super().__init__(parent)
        self.app = app
        self._last_oem: OEMConfigSnapshot | None = None
        b = self.body

        cols = tk.Frame(b, bg=BG_PAGE)
        cols.pack(fill="both", expand=True, padx=12, pady=12)
        left = tk.Frame(cols, bg=BG_PAGE)
        right = tk.Frame(cols, bg=BG_PAGE)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))
        right.pack(side="left", fill="both", expand=True)

        # --- 左列卡片 1: 主机电源控制 ---
        c_pwr, b_pwr = make_card(left, "主机电源控制 (操作前均二次确认)", ACCENT_RED)
        c_pwr.pack(fill="x", pady=(0, 8))
        self.v_pwr_state = tk.StringVar(value=tr("当前电源状态: --"))
        self.lbl_pwr_state = tk.Label(b_pwr, textvariable=self.v_pwr_state, fg=FG_SUB, bg=BG_INPUT,
                                      font=("Consolas", 9, "bold"), anchor="w", padx=8, pady=5)
        self.lbl_pwr_state.pack(fill="x", pady=(0, 8))

        p_row1 = tk.Frame(b_pwr, bg=BG_CARD)
        p_row1.pack(fill="x", pady=(0, 5))
        ttk.Button(p_row1, text=tr("开机 (Power On)"), style="Accent.TButton",
                   command=lambda: app.do_power_confirm(1, tr("主机开机 (Power On)"))).pack(side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(p_row1, text=tr("ACPI 软关机"), style="Ghost.TButton",
                   command=lambda: app.do_power_confirm(5, tr("ACPI 软关机"))).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(p_row1, text=tr("硬断电 (Off)"), style="Danger.TButton",
                   command=lambda: app.do_power_confirm(0, tr("硬断电 (Off)"))).pack(side="left", fill="x", expand=True, padx=(4, 0))

        p_row2 = tk.Frame(b_pwr, bg=BG_CARD)
        p_row2.pack(fill="x")
        ttk.Button(p_row2, text=tr("硬复位 (Reset)"), style="Danger.TButton",
                   command=lambda: app.do_power_confirm(3, tr("硬复位 (Reset)"))).pack(side="left", fill="x", expand=True, padx=(0, 4))
        ttk.Button(p_row2, text=tr("断电冷重启 (Power Cycle)"), style="Danger.TButton",
                   command=lambda: app.do_power_confirm(2, tr("断电冷重启 (Power Cycle)"))).pack(side="left", fill="x", expand=True, padx=(4, 0))

        # --- 左列卡片 2: 前面板按键锁 ---
        c_fp, b_fp = make_card(left, "前面板物理按键锁 (防误触关机/重启)", ACCENT_AMBER)
        c_fp.pack(fill="x", pady=(0, 8))
        self.v_fp_pwr = tk.BooleanVar(value=False)
        self.v_fp_rst = tk.BooleanVar(value=False)
        self.v_fp_rest = tk.BooleanVar(value=False)

        fp1 = tk.Frame(b_fp, bg=BG_CARD)
        fp1.pack(fill="x", pady=(0, 4))
        dark_check(fp1, "禁用机箱物理电源键 (IPMI)", self.v_fp_pwr).pack(side="left", padx=(0, 8))
        dark_check(fp1, "禁用物理重启键 (IPMI)", self.v_fp_rst).pack(side="left")
        ttk.Button(fp1, text=tr("应用 IPMI 锁"), style="Accent.TButton", command=self._apply_fp_ipmi).pack(side="right")

        fp2 = tk.Frame(b_fp, bg=BG_CARD)
        fp2.pack(fill="x", pady=(4, 0))
        dark_check(fp2, "启用 BMC Web 全局前面板锁 (/api/sys-settings/fp-lock)", self.v_fp_rest).pack(side="left")
        ttk.Button(fp2, text=tr("应用 REST 锁"), style="Ghost.TButton", command=self._apply_fp_rest).pack(side="right")

        # --- 左列卡片 3: 来电策略 / 引导覆盖 / UID ---
        c_boot, b_boot = make_card(left, "来电策略 / 下次引导设备 / UID 定位灯", ACCENT_BLUE)
        c_boot.pack(fill="x")

        ac_row = tk.Frame(b_boot, bg=BG_CARD)
        ac_row.pack(fill="x", pady=(0, 6))
        tk.Label(ac_row, text=tr("来电策略:"), fg=FG_MUTED, bg=BG_CARD, width=9, anchor="w").pack(side="left")
        self.v_restore = tk.StringVar(value=tr(RESTORE_POLICY_LABELS[0][1]))
        ttk.Combobox(ac_row, textvariable=self.v_restore, state="readonly", style="Dark.TCombobox",
                     values=[tr(lbl) for _, lbl in RESTORE_POLICY_LABELS], width=28).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(ac_row, text=tr("保存"), style="Accent.TButton", command=self._apply_restore_policy).pack(side="right")

        bt_row = tk.Frame(b_boot, bg=BG_CARD)
        bt_row.pack(fill="x", pady=(0, 4))
        tk.Label(bt_row, text=tr("引导覆盖:"), fg=FG_MUTED, bg=BG_CARD, width=9, anchor="w").pack(side="left")
        self.v_boot_dev = tk.StringVar(value=tr(BOOT_DEVICE_LABELS[0][1]))
        ttk.Combobox(bt_row, textvariable=self.v_boot_dev, state="readonly", style="Dark.TCombobox",
                     values=[tr(lbl) for _, lbl in BOOT_DEVICE_LABELS], width=28).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(bt_row, text=tr("应用"), style="Accent.TButton", command=self._apply_boot).pack(side="right")

        bt_opt = tk.Frame(b_boot, bg=BG_CARD)
        bt_opt.pack(fill="x", pady=(0, 8))
        self.v_boot_uefi = tk.BooleanVar(value=True)
        self.v_boot_persist = tk.BooleanVar(value=False)
        self.v_boot_cur = tk.StringVar(value=tr("当前引导覆盖: --"))
        dark_check(bt_opt, "UEFI 模式", self.v_boot_uefi).pack(side="left", padx=(68, 8))
        dark_check(bt_opt, "永久生效 (否则仅下次有效)", self.v_boot_persist).pack(side="left")
        tk.Label(b_boot, textvariable=self.v_boot_cur, fg=FG_MUTED, bg=BG_CARD, font=("Consolas", 8)).pack(anchor="w", pady=(0, 6))

        uid_row = tk.Frame(b_boot, bg=BG_CARD)
        uid_row.pack(fill="x")
        tk.Label(uid_row, text=tr("UID 定位灯:"), fg=FG_MUTED, bg=BG_CARD, width=9, anchor="w").pack(side="left")
        ttk.Button(uid_row, text=tr("闪烁 15 秒"), style="Ghost.TButton",
                   command=lambda: app.do_uid(15, False)).pack(side="left", padx=(4, 4))
        ttk.Button(uid_row, text=tr("常亮"), style="Ghost.TButton",
                   command=lambda: app.do_uid(0, True)).pack(side="left", padx=4)
        ttk.Button(uid_row, text=tr("熄灭"), style="Ghost.TButton",
                   command=lambda: app.do_uid(0, False)).pack(side="left", padx=4)

        # --- 右列卡片 1: TYAN OEM 硬件开关 ---
        c_oem, b_oem = make_card(right, "TYAN S8030 OEM 硬件开关 (写入 EEPROM)", ACCENT_CYAN)
        c_oem.pack(fill="x", pady=(0, 8))

        self.v_beep = tk.BooleanVar(value=False)
        self.v_intru = tk.BooleanVar(value=False)
        self.v_vga = tk.BooleanVar(value=True)
        self.v_logo = tk.BooleanVar(value=True)
        self.v_upnp = tk.BooleanVar(value=True)

        sw_grid = tk.Frame(b_oem, bg=BG_CARD)
        sw_grid.pack(fill="x", pady=(0, 6))
        dark_check(sw_grid, "BMC 报警蜂鸣器 (0x2E 0x60)", self.v_beep).grid(row=0, column=0, sticky="w", pady=2)
        dark_check(sw_grid, "机箱入侵检测 (0x2E 0x62)", self.v_intru).grid(row=0, column=1, sticky="w", padx=(12, 0), pady=2)
        dark_check(sw_grid, "板载 ASPEED VGA 输出 (0x2E 0x92)", self.v_vga).grid(row=1, column=0, sticky="w", pady=2)
        dark_check(sw_grid, "开机 TYAN Logo (0x2E 0x90)", self.v_logo).grid(row=1, column=1, sticky="w", padx=(12, 0), pady=2)
        dark_check(sw_grid, "UPnP 网络发现 (0x2E 0xA2)", self.v_upnp).grid(row=2, column=0, sticky="w", pady=2)

        sw_act = tk.Frame(b_oem, bg=BG_CARD)
        sw_act.pack(fill="x", pady=(2, 8))
        ttk.Button(sw_act, text=tr("读取全部 OEM 状态"), style="Ghost.TButton", command=self.load_oem).pack(side="left")
        ttk.Button(sw_act, text=tr("仅保存已改动开关到 EEPROM"), style="Accent.TButton",
                   command=self._save_oem_switches).pack(side="right")

        # PSU 数量 / 冷冗余 / CPU TDP
        psu_r = tk.Frame(b_oem, bg=BG_CARD)
        psu_r.pack(fill="x", pady=(0, 6))
        tk.Label(psu_r, text=tr("PSU 数量:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        self.v_psu_num = tk.IntVar(value=2)
        dark_spin(psu_r, self.v_psu_num, 1, 2, 3).pack(side="left", padx=(4, 10))
        tk.Label(psu_r, text=tr("冷冗余:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        self.v_psu_cr = tk.StringVar(value=tr(PSU_CR_LABELS[0][1]))
        ttk.Combobox(psu_r, textvariable=self.v_psu_cr, state="readonly", style="Dark.TCombobox",
                     values=[tr(lbl) for _, lbl in PSU_CR_LABELS], width=24).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(psu_r, text=tr("应用"), style="Accent.TButton", command=self._apply_psu_cfg).pack(side="right")

        tdp_r = tk.Frame(b_oem, bg=BG_CARD)
        tdp_r.pack(fill="x")
        tk.Label(tdp_r, text=tr("CPU TDP 功耗墙 (0x2E 0x34/35):"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        self.v_tdp = tk.IntVar(value=0)
        dark_spin(tdp_r, self.v_tdp, 0, 400, 5).pack(side="left", padx=(6, 2))
        tk.Label(tdp_r, text=tr("W (0=默认)"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        ttk.Button(tdp_r, text=tr("写入 TDP"), style="Accent.TButton", command=self._apply_tdp).pack(side="right")

        # --- 右列卡片 2: FRU 信息 / Clear CMOS / BMC 重启 ---
        c_mnt, b_mnt = make_card(right, "板载资产 (FRU) 与高危维护操作", ACCENT_RED)
        c_mnt.pack(fill="x")
        self.v_fru_info = tk.StringVar(value=tr("点击「读取全部 OEM 状态」获取主板 FRU 与自检结果"))
        tk.Label(b_mnt, textvariable=self.v_fru_info, fg=FG_SUB, bg=BG_INPUT,
                 font=("Consolas", 9), justify="left", anchor="w", padx=8, pady=7).pack(fill="x", pady=(0, 8))

        m_btns = tk.Frame(b_mnt, bg=BG_CARD)
        m_btns.pack(fill="x")
        ttk.Button(m_btns, text=tr("远程 Clear CMOS (0x2E 0x65)"), style="Danger.TButton",
                   command=self._do_clear_cmos).pack(side="left", padx=(0, 6))
        ttk.Button(m_btns, text=tr("BMC 冷重启 (Cold Reset)"), style="Danger.TButton",
                   command=self._do_bmc_reset).pack(side="right")

    def load_oem(self) -> None:
        cli = self.app.get_ipmi()
        rest = self.app.get_rest()
        self.app.set_status("正在读取电源策略、前面板锁与 OEM 开关...")

        def task():
            oem = cli.read_oem_and_system()
            fp_rest: bool | None = None
            try:
                fp_rest = rest.get_fp_lock()
            except Exception:
                pass
            return oem, fp_rest

        def done(res) -> None:
            oem, fp_rest = res
            self._last_oem = oem
            self.v_pwr_state.set(tr_pair(
                f"当前电源状态: {'运行中 (Power ON)' if oem.chassis_on else '已关机 (Power OFF)'}",
                f"Power State: {'Running (Power ON)' if oem.chassis_on else 'Powered Off (Power OFF)'}",
            ))
            self.lbl_pwr_state.configure(fg=ACCENT_GREEN if oem.chassis_on else ACCENT_RED)
            self.v_fp_pwr.set(oem.fp_power_disabled)
            self.v_fp_rst.set(oem.fp_reset_disabled)
            if fp_rest is not None:
                self.v_fp_rest.set(fp_rest)

            for code, lbl in RESTORE_POLICY_LABELS:
                if code == oem.restore_policy:
                    self.v_restore.set(tr(lbl))
                    break
            dev_lbl = next((tr(l) for c, l in BOOT_DEVICE_LABELS if c == oem.boot_dev), f"0x{oem.boot_dev:02X}")
            self.v_boot_dev.set(dev_lbl if oem.boot_valid else tr(BOOT_DEVICE_LABELS[0][1]))
            self.v_boot_uefi.set(oem.boot_uefi)
            self.v_boot_cur.set(tr_pair(
                f"当前引导覆盖: {'生效 -> ' + dev_lbl + (' (UEFI)' if oem.boot_uefi else ' (Legacy)') if oem.boot_valid else '无覆盖 (按 BIOS 默认)'}",
                f"Boot Override: {'Active -> ' + dev_lbl + (' (UEFI)' if oem.boot_uefi else ' (Legacy)') if oem.boot_valid else 'None (Default BIOS Order)'}",
            ))

            self.v_beep.set(oem.beeper_enabled)
            self.v_intru.set(oem.chassis_intrusion)
            self.v_vga.set(oem.vga_enabled)
            self.v_logo.set(oem.boot_logo)
            self.v_upnp.set(oem.upnp_enabled)
            self.v_psu_num.set(oem.psu_num)
            for code, lbl in PSU_CR_LABELS:
                if code == oem.psu_cr_mode:
                    self.v_psu_cr.set(tr(lbl))
                    break
            self.v_tdp.set(oem.cpu_tdp_watts)
            self.v_fru_info.set(tr_pair(
                f"厂商/型号: {oem.board_mfg} {oem.board_model}   SN: {oem.board_serial}\n"
                f"BMC 固件: {oem.fw_version}   自检: {'通过 (0x55)' if oem.self_test_ok else '异常'}   CPU TDP: {oem.cpu_tdp_watts} W",
                f"Board: {oem.board_mfg} {oem.board_model}   SN: {oem.board_serial}\n"
                f"BMC FW: {oem.fw_version}   Self-Test: {'PASS (0x55)' if oem.self_test_ok else 'FAIL'}   CPU TDP: {oem.cpu_tdp_watts} W",
            ))
            self.app.on_oem_loaded(oem)
            self.app.set_status(tr("已刷新电源策略、前面板锁与 OEM 开关"))

        self.app.run_bg(task, done)

    def _apply_fp_ipmi(self) -> None:
        cli = self.app.get_ipmi()
        p, r = bool(self.v_fp_pwr.get()), bool(self.v_fp_rst.get())
        self.app.run_bg(lambda: cli.set_front_panel_enables(p, r),
                        lambda _x: self.app.set_status(f"IPMI 前面板锁已更新: 电源键={'禁用' if p else '允许'}, 重启键={'禁用' if r else '允许'}"))

    def _apply_fp_rest(self) -> None:
        rest = self.app.get_rest()
        lk = bool(self.v_fp_rest.get())
        self.app.run_bg(lambda: rest.set_fp_lock(lk),
                        lambda _x: self.app.set_status(f"BMC 全局前面板锁已{'开启' if lk else '解除'}"))

    def _apply_restore_policy(self) -> None:
        sel = self.v_restore.get()
        code = next((c for c, l in RESTORE_POLICY_LABELS if tr(l) == sel or l == sel), 0)
        cli = self.app.get_ipmi()
        self.app.run_bg(lambda: cli.set_power_restore_policy(code),
                        lambda _x: self.app.set_status(tr_pair(f"来电策略已设为: {sel}", f"AC policy set to: {sel}")))

    def _apply_boot(self) -> None:
        sel = self.v_boot_dev.get()
        code = next((c for c, l in BOOT_DEVICE_LABELS if tr(l) == sel or l == sel), 0)
        uefi, persist = bool(self.v_boot_uefi.get()), bool(self.v_boot_persist.get())
        cli = self.app.get_ipmi()
        self.app.run_bg(lambda: cli.set_boot_device(code, uefi=uefi, persistent=persist),
                        lambda _x: (self.app.set_status(tr_pair(f"引导覆盖已设置: {sel}", f"Boot override set: {sel}")), self.load_oem()))

    def _save_oem_switches(self) -> None:
        prev = self._last_oem
        cli = self.app.get_ipmi()
        want = {
            "beeper": bool(self.v_beep.get()),
            "intru": bool(self.v_intru.get()),
            "vga": bool(self.v_vga.get()),
            "logo": bool(self.v_logo.get()),
            "upnp": bool(self.v_upnp.get()),
        }
        changed: list[str] = []
        if prev is None or want["beeper"] != prev.beeper_enabled:
            changed.append("蜂鸣器")
        if prev is None or want["intru"] != prev.chassis_intrusion:
            changed.append("机箱入侵")
        if prev is None or want["vga"] != prev.vga_enabled:
            changed.append("板载VGA")
        if prev is None or want["logo"] != prev.boot_logo:
            changed.append("开机Logo")
        if prev is None or want["upnp"] != prev.upnp_enabled:
            changed.append("UPnP")
        if not changed:
            self.app.set_status("OEM 开关没有改动")
            return
        if "板载VGA" in changed and not want["vga"]:
            if not messagebox.askyesno("高危提示", "关闭板载 ASPEED VGA 会导致远程 KVM 黑屏！确定继续？"):
                return

        def task():
            if "蜂鸣器" in changed: cli.set_beeper(want["beeper"])
            if "机箱入侵" in changed: cli.set_chassis_intrusion(want["intru"])
            if "板载VGA" in changed: cli.set_vga_enable(want["vga"])
            if "开机Logo" in changed: cli.set_boot_logo(want["logo"])
            if "UPnP" in changed: cli.set_upnp(want["upnp"])

        self.app.run_bg(task, lambda _x: (self.app.set_status(f"已写入 OEM 开关: {', '.join(changed)}"), self.load_oem()))

    def _apply_psu_cfg(self) -> None:
        num = int(self.v_psu_num.get())
        cr_lbl = self.v_psu_cr.get()
        cr_code = next((c for c, l in PSU_CR_LABELS if tr(l) == cr_lbl or l == cr_lbl), 0)
        cli = self.app.get_ipmi()

        def task():
            cli.set_psu_num(num)
            cli.set_psu_cr(cr_code)

        self.app.run_bg(task, lambda _x: (self.app.set_status(f"已更新 PSU={num}, 冷冗余={cr_lbl}"), self.load_oem()))

    def _apply_tdp(self) -> None:
        w = int(self.v_tdp.get())
        if not messagebox.askyesno("确认修改 CPU TDP", f"确定向 BMC 写入 CPU TDP 功耗墙 = {w} W？"):
            return
        cli = self.app.get_ipmi()
        self.app.run_bg(lambda: cli.set_cpu_tdp(w),
                        lambda _x: (self.app.set_status(f"CPU TDP 已设为 {w} W"), self.load_oem()))

    def _do_clear_cmos(self) -> None:
        ans = simpledialog.askstring(
            "高危确认: 远程 Clear CMOS",
            "该操作会立即清除主板 BIOS CMOS 设置（恢复出厂默认值）。\n请输入 CMOS 确认执行：",
            parent=self.winfo_toplevel(),
        )
        if (ans or "").strip().upper() != "CMOS":
            self.app.set_status("已取消 Clear CMOS")
            return
        cli = self.app.get_ipmi()
        self.app.run_bg(cli.clear_cmos, lambda _x: self.app.set_status("已发送远程 Clear CMOS (0x2E 0x65)"))

    def _do_bmc_reset(self) -> None:
        if not messagebox.askyesno("确认 BMC 冷重启", "BMC 将在约 60 秒内断开连接并重启（不影响主机操作系统运行）。确定继续？"):
            return
        cli = self.app.get_ipmi()
        self.app.run_bg(lambda: cli.bmc_reset(cold=True),
                        lambda _x: self.app.set_status("已发送 BMC 冷重启命令，请等待约 60 秒后重连"))
