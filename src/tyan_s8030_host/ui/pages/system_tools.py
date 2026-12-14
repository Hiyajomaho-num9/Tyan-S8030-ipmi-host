"""页面 7: 网络/NTP/SSL、用户/服务/防火墙、固件升级与配置备份、IPMI Raw 调试终端."""

from __future__ import annotations

import datetime
import os
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import TYPE_CHECKING, Any

from tyan_s8030_host.core.i18n import tr, tr_pair
from tyan_s8030_host.ui.kit import (
    ACCENT_AMBER,
    ACCENT_BLUE,
    ACCENT_CYAN,
    ACCENT_RED,
    BG_CARD,
    BG_INPUT,
    BG_PAGE,
    BORDER_CLR,
    FG_MAIN,
    FG_MUTED,
    FG_SUB,
    ScrollablePage,
    dark_check,
    dark_entry,
    make_card,
)

if TYPE_CHECKING:
    from tyan_s8030_host.app import S8030IpmiHostApp


RAW_PRESETS: tuple[tuple[str, str, str, str], ...] = (
    ("读取 BMC 设备与固件版本 (Get Device ID)", "06", "01", ""),
    ("读取 DCMI 整机实时功耗 (W)", "2c", "02", "dc 01 00 00"),
    ("读取机箱电源与前面板状态", "00", "01", ""),
    ("读取 PWM0 (CPU_FAN) 状态", "2e", "45", "fd 19 00 00"),
    ("读取 PWM2 (SYS_FAN_1) 状态", "2e", "45", "fd 19 00 02"),
    ("读取蜂鸣器 EEPROM 开关", "2e", "61", "fd 19 00 10"),
    ("读取 CPU TDP 功耗墙", "2e", "34", "fd 19 00"),
    ("读取 LED 状态 (ID=1)", "2e", "06", "fd 19 00 01"),
    ("读取 GPIO 状态模板 (pin=0x00)", "2e", "04", "fd 19 00 00"),
    ("读取 AST2500 SCU ID (0x1e6e207c)", "2e", "02", "fd 19 00 7c 20 6e 1e"),
    ("I2C 总线主控读取模板 (bus=1 addr=0xa0 len=4)", "2e", "09", "fd 19 00 01 a0 04 00"),
)


class SystemToolsPage(tk.Frame):
    """页面 7: 网络/NTP/SSL + 用户/服务/防火墙 + 固件升级与配置备份 + IPMI Raw 底层调试终端."""

    def __init__(self, parent: tk.Widget, app: S8030IpmiHostApp) -> None:
        super().__init__(parent, bg=BG_PAGE)
        self.app = app
        self._net_list: list[dict[str, Any]] = []
        self._users_list: list[dict[str, Any]] = []

        self.nb = ttk.Notebook(self, style="Sub.TNotebook")
        self.nb.pack(fill="both", expand=True, padx=12, pady=12)

        self._build_net_ntp_ssl_tab()
        self._build_users_fw_tab()
        self._build_firmware_tab()
        self._build_raw_tab()

    # --- 子页 1: 网络 / NTP / SSL ---
    def _build_net_ntp_ssl_tab(self) -> None:
        page = ScrollablePage(self.nb)
        self.nb.add(page, text=tr("  网络 / NTP / SSL  "))
        b = page.body

        # 网络配置
        c1, b1 = make_card(b, "BMC 网络接口设置 (/api/settings/network)", ACCENT_BLUE)
        c1.pack(fill="x", padx=10, pady=(10, 8))
        self.v_iface = tk.StringVar(value="eth0")
        self.v_dhcp = tk.BooleanVar(value=False)
        self.v_ip = tk.StringVar(value="")
        self.v_mask = tk.StringVar(value="")
        self.v_gw = tk.StringVar(value="")
        self.v_mac = tk.StringVar(value="MAC: --")

        nr1 = tk.Frame(b1, bg=BG_CARD)
        nr1.pack(fill="x", pady=(0, 6))
        tk.Label(nr1, text=tr("网口:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        self.cb_iface = ttk.Combobox(nr1, textvariable=self.v_iface, state="readonly", style="Dark.TCombobox", width=12)
        self.cb_iface.pack(side="left", padx=(4, 12))
        self.cb_iface.bind("<<ComboboxSelected>>", lambda _e: self._fill_selected_net())
        dark_check(nr1, "启用 IPv4 DHCP", self.v_dhcp).pack(side="left", padx=(0, 12))
        tk.Label(nr1, textvariable=self.v_mac, fg=FG_MUTED, bg=BG_CARD, font=("Consolas", 9)).pack(side="left")
        ttk.Button(nr1, text=tr("读取网络/NTP/SSL"), style="Ghost.TButton", command=self.load_net_ntp_ssl).pack(side="right")

        nr2 = tk.Frame(b1, bg=BG_CARD)
        nr2.pack(fill="x")
        for lbl, var in (("IPv4 地址:", self.v_ip), ("子网掩码:", self.v_mask), ("默认网关:", self.v_gw)):
            tk.Label(nr2, text=tr(lbl), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
            dark_entry(nr2, var, 15).pack(side="left", padx=(4, 10))
        ttk.Button(nr2, text=tr("保存网络配置"), style="Accent.TButton", command=self._save_network).pack(side="right")

        # NTP 时钟
        c2, b2 = make_card(b, "NTP 时钟与时区 (/api/settings/date-time)", ACCENT_CYAN)
        c2.pack(fill="x", padx=10, pady=(0, 8))
        self.v_ntp1 = tk.StringVar(value="ntp.aliyun.com")
        self.v_ntp2 = tk.StringVar(value="pool.ntp.org")
        self.v_tz = tk.StringVar(value="Asia/Shanghai")
        self.v_ntp_auto = tk.BooleanVar(value=True)
        tr_row = tk.Frame(b2, bg=BG_CARD)
        tr_row.pack(fill="x")
        tk.Label(tr_row, text=tr("主 NTP:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_entry(tr_row, self.v_ntp1, 18).pack(side="left", padx=(4, 8))
        tk.Label(tr_row, text=tr("备 NTP:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_entry(tr_row, self.v_ntp2, 16).pack(side="left", padx=(4, 8))
        tk.Label(tr_row, text=tr("时区:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_entry(tr_row, self.v_tz, 14).pack(side="left", padx=(4, 8))
        dark_check(tr_row, "自动 NTP", self.v_ntp_auto).pack(side="left", padx=(0, 8))
        ttk.Button(tr_row, text=tr("保存 NTP"), style="Accent.TButton", command=self._save_ntp).pack(side="right")

        # SSL 证书
        c3, b3 = make_card(b, "HTTPS SSL 证书管理 (/api/settings/ssl)", ACCENT_AMBER)
        c3.pack(fill="x", padx=10, pady=(0, 10))
        self.v_ssl_info = tk.StringVar(value=tr("当前证书信息: --"))
        tk.Label(b3, textvariable=self.v_ssl_info, fg=FG_SUB, bg=BG_INPUT,
                 font=("Consolas", 8), anchor="w", padx=8, pady=5).pack(fill="x", pady=(0, 6))
        self.v_cert_path = tk.StringVar(value="")
        self.v_key_path = tk.StringVar(value="")
        sr = tk.Frame(b3, bg=BG_CARD)
        sr.pack(fill="x")
        tk.Label(sr, text=tr("证书(.pem/.crt):"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_entry(sr, self.v_cert_path, 22).pack(side="left", padx=4)
        ttk.Button(sr, text=tr("选证书"), style="Ghost.TButton", command=self._pick_cert).pack(side="left", padx=(0, 8))
        tk.Label(sr, text=tr("私钥(.key):"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_entry(sr, self.v_key_path, 22).pack(side="left", padx=4)
        ttk.Button(sr, text=tr("选私钥"), style="Ghost.TButton", command=self._pick_key).pack(side="left", padx=(0, 8))
        ttk.Button(sr, text=tr("上传 SSL 证书"), style="Accent.TButton", command=self._upload_ssl).pack(side="right")

    # --- 子页 2: 用户 / 服务 / 防火墙 ---
    def _build_users_fw_tab(self) -> None:
        page = ScrollablePage(self.nb)
        self.nb.add(page, text=tr("  用户 / 服务 / 防火墙  "))
        b = page.body

        # 用户管理
        c1, b1 = make_card(b, "BMC 账号与密码修改 (/api/settings/users)", ACCENT_BLUE)
        c1.pack(fill="x", padx=10, pady=(10, 8))
        self.u_tree = ttk.Treeview(b1, columns=("id", "name", "en", "priv"), show="headings", height=4, style="Dark.Treeview")
        for cid, txt, w in (("id", "UID", 52), ("name", "用户名", 160), ("en", "启用状态", 90), ("priv", "LAN 权限", 140)):
            self.u_tree.heading(cid, text=tr(txt))
            self.u_tree.column(cid, width=w, anchor="center")
        self.u_tree.pack(fill="x", pady=(0, 6))
        ur = tk.Frame(b1, bg=BG_CARD)
        ur.pack(fill="x")
        tk.Label(ur, text=tr("新密码:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        self.v_new_pw1 = tk.StringVar(value="")
        self.v_new_pw2 = tk.StringVar(value="")
        dark_entry(ur, self.v_new_pw1, 18, show="*").pack(side="left", padx=(4, 10))
        tk.Label(ur, text=tr("确认密码:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_entry(ur, self.v_new_pw2, 18, show="*").pack(side="left", padx=(4, 10))
        ttk.Button(ur, text=tr("修改选中用户密码"), style="Accent.TButton", command=self._change_pw).pack(side="left")
        ttk.Button(ur, text=tr("刷新用户 / 服务 / 防火墙"), style="Ghost.TButton", command=self.load_users_services_fw).pack(side="right")

        # 服务列表
        c2, b2 = make_card(b, "BMC 服务端口与超时配置 (/api/settings/services)", ACCENT_CYAN)
        c2.pack(fill="x", padx=10, pady=(0, 8))
        self.svc_tree = ttk.Treeview(b2, columns=("name", "state", "nsport", "sport", "to"), show="headings", height=5, style="Dark.Treeview")
        for cid, txt, w in (("name", "服务名", 140), ("state", "状态", 70), ("nsport", "明文端口", 90), ("sport", "加密端口", 90), ("to", "超时(s)", 90)):
            self.svc_tree.heading(cid, text=tr(txt))
            self.svc_tree.column(cid, width=w, anchor="center")
        self.svc_tree.pack(fill="x")

        # 防火墙
        c3, b3 = make_card(b, "IP 访问控制防火墙 (/api/settings/firewall)", ACCENT_RED)
        c3.pack(fill="x", padx=10, pady=(0, 10))
        self.fw_tree = ttk.Treeview(b3, columns=("id", "type", "rule", "range"), show="headings", height=4, style="Dark.Treeview")
        for cid, txt, w in (("id", "ID", 52), ("type", "类型", 80), ("rule", "策略", 80), ("range", "IP / 范围", 260)):
            self.fw_tree.heading(cid, text=tr(txt))
            self.fw_tree.column(cid, width=w, anchor="center")
        self.fw_tree.pack(fill="x", pady=(0, 6))
        fwr = tk.Frame(b3, bg=BG_CARD)
        fwr.pack(fill="x")
        self.v_fw_ip1 = tk.StringVar(value="")
        self.v_fw_ip2 = tk.StringVar(value="")
        self.v_fw_act = tk.StringVar(value="block")
        tk.Label(fwr, text=tr("起始 IP:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_entry(fwr, self.v_fw_ip1, 14).pack(side="left", padx=(4, 8))
        tk.Label(fwr, text=tr("结束 IP(可空):"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_entry(fwr, self.v_fw_ip2, 14).pack(side="left", padx=(4, 8))
        ttk.Combobox(fwr, textvariable=self.v_fw_act, state="readonly", style="Dark.TCombobox",
                     values=("block", "allow"), width=8).pack(side="left", padx=(0, 8))
        ttk.Button(fwr, text=tr("添加规则"), style="Accent.TButton", command=self._add_fw_rule).pack(side="left", padx=3)
        ttk.Button(fwr, text=tr("删除选中"), style="Danger.TButton", command=self._del_fw_rule).pack(side="right")

    # --- 子页 3: 固件升级与配置备份 ---
    def _build_firmware_tab(self) -> None:
        page = ScrollablePage(self.nb)
        self.nb.add(page, text=tr("  固件升级与配置备份  "))
        b = page.body

        c1, b1 = make_card(b, "当前固件版本与一键配置备份", ACCENT_BLUE)
        c1.pack(fill="x", padx=10, pady=(10, 8))
        self.v_fw_ver = tk.StringVar(value=tr("BMC 版本: --   |   BIOS 版本: --"))
        tk.Label(b1, textvariable=self.v_fw_ver, fg=FG_MAIN, bg=BG_INPUT,
                 font=("Consolas", 9, "bold"), anchor="w", padx=10, pady=7).pack(fill="x", pady=(0, 8))
        fr1 = tk.Frame(b1, bg=BG_CARD)
        fr1.pack(fill="x")
        ttk.Button(fr1, text=tr("读取 BMC / BIOS 版本"), style="Ghost.TButton", command=self.load_fw_versions).pack(side="left", padx=(0, 6))
        ttk.Button(fr1, text=tr("一键导出 BMC 配置备份 (.bin)"), style="Accent.TButton", command=self._backup_cfg).pack(side="left")

        c2, b2 = make_card(b, "带外 BMC 固件升级向导 (/api/maintenance/firmware/*)", ACCENT_RED,
                           "刷写期间严禁断电，仅接受 64 MiB / 32 MiB 官方 .ima 镜像")
        c2.pack(fill="x", padx=10, pady=(0, 10))
        self.v_ima_path = tk.StringVar(value="")
        self.v_preserve = tk.BooleanVar(value=True)
        ir = tk.Frame(b2, bg=BG_CARD)
        ir.pack(fill="x", pady=(0, 6))
        dark_entry(ir, self.v_ima_path, 58).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Button(ir, text=tr("选择 .ima 镜像"), style="Ghost.TButton", command=self._pick_ima).pack(side="right")

        ir2 = tk.Frame(b2, bg=BG_CARD)
        ir2.pack(fill="x", pady=(0, 6))
        dark_check(ir2, "刷写后保留现有网络/用户/KVM 配置 (preserve_config)", self.v_preserve).pack(side="left")
        ttk.Button(ir2, text=tr("开始刷写 BMC 固件"), style="Danger.TButton", command=self._flash_fw).pack(side="right")

        self.fw_log = tk.Text(b2, height=10, bg=BG_INPUT, fg=FG_SUB, relief="flat",
                              highlightthickness=1, highlightbackground=BORDER_CLR, font=("Consolas", 9))
        self.fw_log.pack(fill="both", expand=True)

    # --- 子页 4: Raw 终端 & 底层调试 ---
    def _build_raw_tab(self) -> None:
        tab = tk.Frame(self.nb, bg=BG_CARD)
        self.nb.add(tab, text=tr("  IPMI Raw 终端 & I2C/GPIO/AST  "))

        bar1 = tk.Frame(tab, bg=BG_CARD)
        bar1.pack(fill="x", padx=10, pady=(10, 6))
        tk.Label(bar1, text=tr("快捷命令模板:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left", padx=(0, 6))
        self.v_preset = tk.StringVar(value=tr(RAW_PRESETS[0][0]))
        cb = ttk.Combobox(bar1, textvariable=self.v_preset, state="readonly", style="Dark.TCombobox",
                          values=[tr(p[0]) for p in RAW_PRESETS], width=46)
        cb.pack(side="left", fill="x", expand=True, padx=(0, 8))
        cb.bind("<<ComboboxSelected>>", self._on_raw_preset)
        ttk.Button(bar1, text=tr("清空输出"), style="Ghost.TButton",
                   command=lambda: self.raw_out.delete("1.0", "end")).pack(side="right")

        bar2 = tk.Frame(tab, bg=BG_CARD)
        bar2.pack(fill="x", padx=10, pady=(0, 8))
        self.v_netfn = tk.StringVar(value="06")
        self.v_cmd = tk.StringVar(value="01")
        self.v_data = tk.StringVar(value="")
        tk.Label(bar2, text=tr("NetFn:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_entry(bar2, self.v_netfn, 5).pack(side="left", padx=(3, 8))
        tk.Label(bar2, text=tr("Cmd:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_entry(bar2, self.v_cmd, 5).pack(side="left", padx=(3, 8))
        tk.Label(bar2, text=tr("Data (Hex 空格分隔):"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        ed = dark_entry(bar2, self.v_data, 38)
        ed.pack(side="left", fill="x", expand=True, padx=(4, 8))
        ed.bind("<Return>", lambda _e: self._send_raw())
        ttk.Button(bar2, text=tr("发送 Raw 命令"), style="Accent.TButton", command=self._send_raw).pack(side="right")

        self.raw_out = tk.Text(tab, bg=BG_INPUT, fg=FG_MAIN, insertbackground=FG_MAIN, relief="flat",
                               highlightthickness=1, highlightbackground=BORDER_CLR, font=("Consolas", 9))
        self.raw_out.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.raw_out.insert("end", tr_pair(
            "# TYAN S8030 IPMI Raw 调试终端 (UDP 623 RMCP+)\n# 选择上方模板或输入 NetFn / Cmd / Data Hex 后点击发送。\n",
            "# TYAN S8030 IPMI Raw Console (UDP 623 RMCP+)\n# Select a preset above or enter NetFn / Cmd / Data Hex and click Send Raw.\n",
        ))

    # --- 系统工具操作实现 ---

    def load_net_ntp_ssl(self) -> None:
        rest = self.app.get_rest()
        self.app.set_status("正在读取 BMC 网络 / NTP / SSL 配置...")

        def task():
            return rest.get_network(), rest.get_datetime_ntp(), rest.get_ssl_info()

        def done(res) -> None:
            nets, dt, ssl_info = res
            self._net_list = nets
            names = [n.get("interface_name") or f"id{n.get('id', 1)}" for n in nets]
            self.cb_iface.configure(values=names)
            if names:
                self.v_iface.set(names[0])
                self._fill_selected_net()
            self.v_ntp1.set(dt.get("primary_ntp", ""))
            self.v_ntp2.set(dt.get("secondary_ntp", ""))
            self.v_tz.set(dt.get("timezone", "Asia/Shanghai"))
            self.v_ntp_auto.set(bool(dt.get("ntp_auto_date", 0)))
            issuer = ssl_info.get("common_name") or ssl_info.get("organization") or str(ssl_info)[:120]
            valid_to = ssl_info.get("valid_to") or ssl_info.get("to") or "-"
            self.v_ssl_info.set(f"当前 SSL 证书: CN/Org={issuer} | 有效期至: {valid_to}")
            self.app.set_status("已刷新网络 / NTP / SSL 信息")

        self.app.run_bg(task, done)

    def _fill_selected_net(self) -> None:
        name = self.v_iface.get()
        for n in self._net_list:
            if (n.get("interface_name") or f"id{n.get('id', 1)}") == name:
                self.v_dhcp.set(bool(n.get("ipv4_dhcp_enable", 0)))
                self.v_ip.set(n.get("ipv4_address", ""))
                self.v_mask.set(n.get("ipv4_subnet", ""))
                self.v_gw.set(n.get("ipv4_gateway", ""))
                self.v_mac.set(f"MAC: {n.get('mac_address', '-')}")
                break

    def _save_network(self) -> None:
        name = self.v_iface.get()
        target = next((dict(n) for n in self._net_list if (n.get("interface_name") or f"id{n.get('id', 1)}") == name), None)
        if not target:
            self.app.set_status("请先读取网络配置")
            return
        if not messagebox.askyesno("确认修改 BMC 网络", f"修改 {name} 网络参数可能导致当前连接短暂中断！确定保存？"):
            return
        target["ipv4_dhcp_enable"] = 1 if self.v_dhcp.get() else 0
        target["ipv4_address"] = self.v_ip.get().strip()
        target["ipv4_subnet"] = self.v_mask.get().strip()
        target["ipv4_gateway"] = self.v_gw.get().strip()
        rest = self.app.get_rest()
        self.app.run_bg(lambda: rest.update_network(target),
                        lambda _x: self.app.set_status(f"网络接口 {name} 已保存"))

    def _save_ntp(self) -> None:
        rest = self.app.get_rest()
        args = (self.v_ntp1.get(), self.v_ntp2.get(), bool(self.v_ntp_auto.get()), self.v_tz.get())
        self.app.run_bg(lambda: rest.update_datetime_ntp(*args),
                        lambda _x: self.app.set_status("NTP 时钟与时区配置已保存"))

    def _pick_cert(self) -> None:
        p = filedialog.askopenfilename(title="选择 SSL 证书文件", filetypes=[("PEM/CRT", "*.pem *.crt *.cer"), ("All", "*.*")])
        if p:
            self.v_cert_path.set(p)

    def _pick_key(self) -> None:
        p = filedialog.askopenfilename(title="选择 SSL 私钥文件", filetypes=[("KEY/PEM", "*.key *.pem"), ("All", "*.*")])
        if p:
            self.v_key_path.set(p)

    def _upload_ssl(self) -> None:
        cp, kp = self.v_cert_path.get().strip(), self.v_key_path.get().strip()
        if not os.path.isfile(cp) or not os.path.isfile(kp):
            self.app.set_status("请选择有效的证书文件和私钥文件")
            return
        if not messagebox.askyesno("确认替换 SSL 证书", "上传新证书后 BMC Web 服务会重启片刻，确定继续？"):
            return
        rest = self.app.get_rest()
        self.app.run_bg(lambda: rest.upload_ssl_cert(cp, kp),
                        lambda _x: self.app.set_status("SSL 证书上传成功，等待 Web 服务重载"))

    def load_users_services_fw(self) -> None:
        rest = self.app.get_rest()
        self.app.set_status("正在读取 BMC 用户、服务与防火墙规则...")

        def task():
            return rest.get_users(), rest.get_services(), rest.get_firewall_rules()

        def done(res) -> None:
            users, svcs, fws = res
            self._users_list = users
            self.u_tree.delete(*self.u_tree.get_children())
            for u in users:
                uid = u.get("id") or u.get("userid")
                self.u_tree.insert("", "end", iid=str(uid), values=(
                    uid, u.get("name", ""), tr("启用") if u.get("access", 0) else tr("禁用"), u.get("network_privilege", "-"),
                ))
            self.svc_tree.delete(*self.svc_tree.get_children())
            for s in svcs:
                self.svc_tree.insert("", "end", values=(
                    s.get("service_name", "-"), tr("运行") if s.get("state") else tr("停止"),
                    s.get("nonsecure_port", "-"), s.get("secure_port", "-"), s.get("time_out", "-"),
                ))
            self.fw_tree.delete(*self.fw_tree.get_children())
            for r in fws:
                rid = r.get("id", "")
                rng = f"{r.get('ip_start', '')} ~ {r.get('ip_end', '')}" if r.get("ip_start") else str(r.get("port_start", ""))
                self.fw_tree.insert("", "end", iid=str(rid), values=(rid, r.get("type", "-"), r.get("rule", "-"), rng))
            self.app.set_status(f"已刷新用户 ({len(users)}) / 服务 ({len(svcs)}) / 防火墙规则 ({len(fws)})")

        self.app.run_bg(task, done)

    def _change_pw(self) -> None:
        sel = self.u_tree.selection()
        if not sel:
            self.app.set_status("请先在用户列表中选中账号")
            return
        p1, p2 = self.v_new_pw1.get(), self.v_new_pw2.get()
        if not p1 or p1 != p2:
            self.app.set_status("两次输入的新密码不一致或为空")
            return
        uid = int(sel[0])
        uobj = next((u for u in self._users_list if int(u.get("id") or u.get("userid") or -1) == uid), None)
        if not uobj:
            return
        if not messagebox.askyesno("确认修改 BMC 密码", f"确定修改用户 {uobj.get('name')} 的密码？"):
            return
        rest = self.app.get_rest()
        self.app.run_bg(lambda: rest.change_user_password(uobj, p1),
                        lambda _x: (self.v_new_pw1.set(""), self.v_new_pw2.set(""),
                                    self.app.set_status(f"用户 {uobj.get('name')} 密码已修改")))

    def _add_fw_rule(self) -> None:
        ip1 = self.v_fw_ip1.get().strip()
        if not ip1:
            self.app.set_status("请填写起始 IP 地址")
            return
        ip2 = self.v_fw_ip2.get().strip() or ip1
        allow = self.v_fw_act.get() == "allow"
        rest = self.app.get_rest()
        self.app.run_bg(lambda: rest.add_firewall_ip_rule(ip1, ip2, allow=allow),
                        lambda _x: (self.app.set_status(f"已添加防火墙规则: {self.v_fw_act.get()} {ip1}~{ip2}"),
                                    self.load_users_services_fw()))

    def _del_fw_rule(self) -> None:
        sel = self.fw_tree.selection()
        if not sel:
            return
        rid = int(sel[0])
        rest = self.app.get_rest()
        self.app.run_bg(lambda: rest.delete_firewall_rule(rid),
                        lambda _x: (self.app.set_status(f"已删除防火墙规则 #{rid}"), self.load_users_services_fw()))

    def load_fw_versions(self) -> None:
        rest = self.app.get_rest()
        self.app.run_bg(rest.get_firmware_versions,
                        lambda r: (self.v_fw_ver.set(f"BMC 固件: {r[0]}   |   BIOS 版本: {r[1]}"),
                                   self.app.set_status("已刷新 BMC / BIOS 固件版本")))

    def _backup_cfg(self) -> None:
        path = filedialog.asksaveasfilename(title="保存 BMC 配置备份", defaultextension=".bin",
                                            initialfile="s8030_bmc_config_backup.bin")
        if not path:
            return
        rest = self.app.get_rest()
        self.app.run_bg(lambda: rest.download_config_backup(path),
                        lambda n: self.app.set_status(f"已导出 BMC 配置备份 ({n} 字节) -> {os.path.basename(path)}"))

    def _pick_ima(self) -> None:
        p = filedialog.askopenfilename(title="选择 S8030 BMC 固件镜像 (.ima)",
                                       filetypes=[("AMI Firmware", "*.ima *.IMA *.bin"), ("All", "*.*")])
        if p:
            self.v_ima_path.set(p)
            mb = os.path.getsize(p) / (1024 * 1024)
            self._append_fw_log(f"已选择镜像: {os.path.basename(p)} ({mb:.2f} MiB)")

    def _append_fw_log(self, msg: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.fw_log.insert("end", f"[{ts}] {msg}\n")
        self.fw_log.see("end")

    def _flash_fw(self) -> None:
        path = self.v_ima_path.get().strip()
        if not os.path.isfile(path):
            self.app.set_status("请先选择有效的 .ima 固件镜像")
            return
        ans = simpledialog.askstring(
            "极高危确认: 带外刷写 BMC 固件",
            f"即将刷写固件: {os.path.basename(path)}\n刷写期间绝对不能断电！\n请输入 S8030 确认开始：",
            parent=self.winfo_toplevel(),
        )
        if (ans or "").strip().upper() != "S8030":
            self.app.set_status("已取消 BMC 固件刷写")
            return
        rest = self.app.get_rest()
        pres = bool(self.v_preserve.get())
        self._append_fw_log("开始执行带外固件刷写流程...")

        def on_prog(line: str) -> None:
            self.app.after(0, lambda m=line: self._append_fw_log(m))

        self.app.run_bg(lambda: rest.flash_bmc_firmware(path, pres, on_prog),
                        lambda _x: (self._append_fw_log("刷写流程结束！请等待 BMC 重启完成后重连。"),
                                    self.app.set_status("BMC 固件刷写流程完成")))

    def _on_raw_preset(self, _e=None) -> None:
        title = self.v_preset.get()
        for t, nf, cm, da in RAW_PRESETS:
            if tr(t) == title or t == title:
                self.v_netfn.set(nf)
                self.v_cmd.set(cm)
                self.v_data.set(da)
                break

    def _send_raw(self) -> None:
        try:
            netfn = int(self.v_netfn.get().strip(), 16)
            cmd = int(self.v_cmd.get().strip(), 16)
            raw_tokens = self.v_data.get().replace(",", " ").split()
            data = bytes(int(tok, 16) for tok in raw_tokens)
        except ValueError as exc:
            self.app.set_status(f"Hex 参数格式错误: {exc}")
            return
        cli = self.app.get_ipmi()
        tx_str = f"NetFn=0x{netfn:02X} Cmd=0x{cmd:02X} Data=[{data.hex(' ')}]"

        def done(res) -> None:
            cc, payload = res
            ascii_txt = "".join(chr(x) if 32 <= x < 127 else "." for x in payload)
            ts = datetime.datetime.now().strftime("%H:%M:%S")
            self.raw_out.insert(
                "end",
                f"\n[{ts}] TX: {tx_str}\n"
                f"         RX: CC=0x{cc:02X} ({'OK' if cc == 0 else 'ERR'}) Len={len(payload)}  Hex=[{payload.hex(' ')}]\n"
                + (f"             ASCII: {ascii_txt}\n" if payload else ""),
            )
            self.raw_out.see("end")
            self.app.set_status(f"Raw 返回 CC=0x{cc:02X} ({len(payload)} 字节)")

        self.app.run_bg(lambda: cli.raw(netfn, cmd, data), done)
