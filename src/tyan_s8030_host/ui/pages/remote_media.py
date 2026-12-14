"""页面 2: HTML5 KVM / SOL / Web、本地 ISO 虚拟光驱、NAS 远程介质、会话踢出与崩溃录屏."""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import TYPE_CHECKING

from tyan_s8030_host.core.i18n import tr, tr_pair
from tyan_s8030_host.remote.vmedia import VMediaStatus, validate_iso_file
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
    FG_MUTED,
    ScrollablePage,
    dark_check,
    dark_entry,
    dark_spin,
    make_card,
)

if TYPE_CHECKING:
    from tyan_s8030_host.app import S8030IpmiHostApp


class RemoteMediaPage(ScrollablePage):
    """页面 2: HTML5 KVM / SOL / Web + 在线会话踢出 + 本地 ISO 虚拟光驱 + NAS 远程挂载 + 崩溃录屏."""

    def __init__(self, parent: tk.Widget, app: S8030IpmiHostApp) -> None:
        super().__init__(parent)
        self.app = app
        b = self.body

        # 卡片 1: 远程控制台
        c1, b1 = make_card(b, "远程桌面 / SOL 串口 / 快捷引导", ACCENT_BLUE,
                           "本地 127.0.0.1 回环代理免登录、无自签证书告警")
        c1.pack(fill="x", padx=12, pady=(12, 8))
        r1 = tk.Frame(b1, bg=BG_CARD)
        r1.pack(fill="x", pady=(0, 4))
        ttk.Button(r1, text=tr("HTML5 KVM 远程桌面"), style="Accent.TButton",
                   command=lambda: app.open_remote_window("kvm")).pack(side="left", padx=(0, 6))
        ttk.Button(r1, text=tr("SOL 串口终端 (Web)"), style="Ghost.TButton",
                   command=lambda: app.open_remote_window("sol")).pack(side="left", padx=4)
        ttk.Button(r1, text=tr("完整 BMC Web 后台"), style="Ghost.TButton",
                   command=lambda: app.open_remote_window("web")).pack(side="left", padx=4)
        ttk.Button(r1, text=tr("下次从虚拟光驱启动 (UEFI)"), style="Ghost.TButton",
                   command=lambda: app.quick_boot_override(0x05, tr_pair("虚拟光驱", "Virtual CD"))).pack(side="left", padx=4)
        ttk.Button(r1, text=tr("下次进 BIOS Setup"), style="Ghost.TButton",
                   command=lambda: app.quick_boot_override(0x06, "BIOS Setup")).pack(side="left", padx=4)

        # 卡片 2: 本地 ISO 流式虚拟光驱
        c2, b2 = make_card(b, "本地 ISO 虚拟光驱直挂 (wss://BMC/cd-server)", ACCENT_AMBER,
                           "不限大小、零上传等待，关闭 KVM 窗口不断盘")
        c2.pack(fill="x", padx=12, pady=(0, 8))
        self.v_iso_path = tk.StringVar(value="")
        self.v_iso_info = tk.StringVar(value=tr("未选择镜像 (支持 Windows / Linux / PVE / PE 任意 .iso)"))
        self.v_iso_state = tk.StringVar(value=tr("未挂载"))
        self.v_iso_stats = tk.StringVar(value=tr("读取次数: 0  |  已传输: 0.00 MB"))

        p_row = tk.Frame(b2, bg=BG_CARD)
        p_row.pack(fill="x", pady=(0, 4))
        dark_entry(p_row, self.v_iso_path, 68).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Button(p_row, text=tr("浏览 .iso"), style="Ghost.TButton", command=self._browse_iso).pack(side="right")
        tk.Label(b2, textvariable=self.v_iso_info, fg=FG_MUTED, bg=BG_CARD, font=("Consolas", 8)).pack(anchor="w", pady=(0, 6))

        a_row = tk.Frame(b2, bg=BG_CARD)
        a_row.pack(fill="x", pady=(0, 6))
        ttk.Button(a_row, text=tr("挂载本地 ISO 到光驱"), style="Accent.TButton", command=self._mount_iso).pack(side="left", padx=(0, 6))
        ttk.Button(a_row, text=tr("卸载虚拟光驱"), style="Danger.TButton", command=app.unmount_iso).pack(side="left", padx=4)
        ttk.Button(a_row, text=tr("硬复位开始装机 (Reset)"), style="Danger.TButton",
                   command=lambda: app.do_power_confirm(3, tr_pair("硬复位 Reset (从虚拟光驱启动)", "Hard Reset (Boot from Virtual CD)"))).pack(side="right")

        sb = tk.Frame(b2, bg=BG_INPUT, highlightbackground=BORDER_CLR, highlightthickness=1, padx=8, pady=6)
        sb.pack(fill="x")
        self.lbl_iso_state = tk.Label(sb, textvariable=self.v_iso_state, fg=FG_MUTED, bg=BG_INPUT,
                                      font=("Microsoft YaHei UI", 9, "bold"), anchor="w")
        self.lbl_iso_state.pack(fill="x")
        tk.Label(sb, textvariable=self.v_iso_stats, fg=FG_MUTED, bg=BG_INPUT, font=("Consolas", 8), anchor="w").pack(fill="x")

        # 卡片 3: NAS 远程共享挂载 (NFS/CIFS/HTTP)
        c3, b3 = make_card(b, "远程共享介质 (NFS / CIFS / HTTP，关电脑也不掉盘)", ACCENT_CYAN)
        c3.pack(fill="x", padx=12, pady=(0, 8))
        self.v_rm_type = tk.StringVar(value="nfs")
        self.v_rm_srv = tk.StringVar(value="")
        self.v_rm_path = tk.StringVar(value="/iso")
        self.v_rm_img = tk.StringVar(value="")
        self.v_rm_user = tk.StringVar(value="")
        self.v_rm_pw = tk.StringVar(value="")

        g3 = tk.Frame(b3, bg=BG_CARD)
        g3.pack(fill="x", pady=(0, 6))
        tk.Label(g3, text=tr("协议:"), fg=FG_MUTED, bg=BG_CARD).grid(row=0, column=0, padx=(0, 4))
        ttk.Combobox(g3, textvariable=self.v_rm_type, state="readonly", style="Dark.TCombobox",
                     values=("nfs", "cifs", "https", "http"), width=7).grid(row=0, column=1, padx=(0, 8))
        tk.Label(g3, text=tr("服务器:"), fg=FG_MUTED, bg=BG_CARD).grid(row=0, column=2, padx=(0, 4))
        dark_entry(g3, self.v_rm_srv, 14).grid(row=0, column=3, padx=(0, 8))
        tk.Label(g3, text=tr("共享路径:"), fg=FG_MUTED, bg=BG_CARD).grid(row=0, column=4, padx=(0, 4))
        dark_entry(g3, self.v_rm_path, 16).grid(row=0, column=5, padx=(0, 8))
        tk.Label(g3, text=tr("镜像文件名:"), fg=FG_MUTED, bg=BG_CARD).grid(row=0, column=6, padx=(0, 4))
        dark_entry(g3, self.v_rm_img, 18).grid(row=0, column=7)

        g3b = tk.Frame(b3, bg=BG_CARD)
        g3b.pack(fill="x")
        tk.Label(g3b, text=tr("CIFS用户(可选):"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_entry(g3b, self.v_rm_user, 12).pack(side="left", padx=(4, 10))
        tk.Label(g3b, text=tr("密码:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        dark_entry(g3b, self.v_rm_pw, 12, show="*").pack(side="left", padx=(4, 12))
        ttk.Button(g3b, text=tr("保存并挂载远程镜像"), style="Accent.TButton", command=self._start_remote_cd).pack(side="left", padx=4)
        ttk.Button(g3b, text=tr("停止远程挂载"), style="Ghost.TButton", command=self._stop_remote_cd).pack(side="left", padx=4)

        # 下排左右双卡: 在线会话踢出 + 崩溃前自动录屏
        bot = tk.Frame(b, bg=BG_PAGE)
        bot.pack(fill="x", padx=12, pady=(0, 12))

        c4, b4 = make_card(bot, "在线 KVM / Web 会话 (防满员锁死)", ACCENT_BLUE)
        c4.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self.sess_tree = ttk.Treeview(b4, columns=("id", "type", "user", "ip"), show="headings", height=5, style="Dark.Treeview")
        for cid, txt, w in (("id", "ID", 44), ("type", "类型", 72), ("user", "用户", 72), ("ip", "客户端 IP", 120)):
            self.sess_tree.heading(cid, text=tr(txt))
            self.sess_tree.column(cid, width=w, anchor="center")
        self.sess_tree.pack(fill="both", expand=True, pady=(0, 6))
        s4 = tk.Frame(b4, bg=BG_CARD)
        s4.pack(fill="x")
        ttk.Button(s4, text=tr("刷新会话"), style="Ghost.TButton", command=self.load_sessions_and_video).pack(side="left")
        ttk.Button(s4, text=tr("强制踢出选中会话"), style="Danger.TButton", command=self._kick_session).pack(side="right")

        c5, b5 = make_card(bot, "崩溃前自动录屏 (Pre-Event Video)", ACCENT_RED)
        c5.pack(side="left", fill="both", expand=True)
        self.v_pre_en = tk.BooleanVar(value=False)
        self.v_pre_dur = tk.IntVar(value=10)
        self.v_pre_fps = tk.IntVar(value=1)
        p5 = tk.Frame(b5, bg=BG_CARD)
        p5.pack(fill="x", pady=(0, 6))
        dark_check(p5, "开启崩溃前录屏", self.v_pre_en).pack(side="left")
        tk.Label(p5, text=tr("时长(s):"), fg=FG_MUTED, bg=BG_CARD).pack(side="left", padx=(8, 2))
        dark_spin(p5, self.v_pre_dur, 1, 60, 4).pack(side="left")
        tk.Label(p5, text=tr("FPS:"), fg=FG_MUTED, bg=BG_CARD).pack(side="left", padx=(6, 2))
        dark_spin(p5, self.v_pre_fps, 1, 4, 3).pack(side="left")
        ttk.Button(p5, text=tr("保存"), style="Accent.TButton", command=self._save_preevent).pack(side="right")

        self.vid_tree = ttk.Treeview(b5, columns=("name", "time"), show="headings", height=3, style="Dark.Treeview")
        self.vid_tree.heading("name", text=tr("崩溃录像文件"))
        self.vid_tree.heading("time", text=tr("时间/详情"))
        self.vid_tree.column("name", width=180, anchor="w")
        self.vid_tree.column("time", width=120, anchor="center")
        self.vid_tree.pack(fill="both", expand=True, pady=(0, 6))
        ttk.Button(b5, text=tr("下载选中录像到本地"), style="Ghost.TButton", command=self._download_video).pack(anchor="e")

    def _browse_iso(self) -> None:
        path = filedialog.askopenfilename(title="选择本地 ISO 镜像",
                                          filetypes=[("ISO / NRG", "*.iso *.ISO *.nrg"), ("All", "*.*")])
        if not path:
            return
        self.v_iso_path.set(path)
        ok, desc = validate_iso_file(path)
        mb = os.path.getsize(path) / (1024 * 1024) if os.path.isfile(path) else 0.0
        self.v_iso_info.set(f"{desc} | 大小: {mb:.2f} MB ({os.path.getsize(path) // 2048} 扇区)")
        if not ok:
            self.app.set_status(f"镜像校验失败: {desc}")

    def _mount_iso(self) -> None:
        p = self.v_iso_path.get().strip()
        if not p:
            self._browse_iso()
            p = self.v_iso_path.get().strip()
        if p:
            self.app.mount_iso(p)

    def render_vmedia_status(self, st: VMediaStatus) -> None:
        self.v_iso_state.set(tr(st.state_text))
        if st.mounted:
            self.lbl_iso_state.configure(fg=ACCENT_GREEN)
        elif any(w in st.state_text for w in ("异常", "失败", "占用")):
            self.lbl_iso_state.configure(fg=ACCENT_RED)
        else:
            self.lbl_iso_state.configure(fg=FG_MUTED)
        self.v_iso_stats.set(tr_pair(
            f"镜像: {st.iso_name or '-'} ({st.iso_size_mb:.2f} MB) | 读取次数: {st.read_ops} | 已传输: {st.bytes_read / (1024 * 1024):.2f} MB",
            f"Image: {st.iso_name or '-'} ({st.iso_size_mb:.2f} MB) | Reads: {st.read_ops} | Sent: {st.bytes_read / (1024 * 1024):.2f} MB",
        ))

    def load_sessions_and_video(self) -> None:
        rest = self.app.get_rest()

        def task():
            return rest.get_active_sessions(), rest.get_preevent_cfg(), rest.list_crash_videos(), rest.get_media_general()

        def done(res) -> None:
            sessions, pre, vids, mg = res
            self.sess_tree.delete(*self.sess_tree.get_children())
            for it in sessions:
                sid = it.get("session_id") or it.get("id", "")
                self.sess_tree.insert("", "end", iid=str(sid), values=(
                    sid, it.get("session_type", "-"), it.get("user_name", "-"), it.get("client_ip", "-"),
                ))
            self.v_pre_en.set(bool(pre.get("enable", 0)))
            self.v_pre_dur.set(int(pre.get("video_duration", 10)))
            self.v_pre_fps.set(int(pre.get("fps", 1)))
            self.vid_tree.delete(*self.vid_tree.get_children())
            for v in vids:
                fn = v.get("file") or v.get("name") or str(v)
                self.vid_tree.insert("", "end", values=(fn, v.get("timestamp", "-")))
            if mg.get("cd_remote_server_address"):
                self.v_rm_srv.set(mg.get("cd_remote_server_address", ""))
                self.v_rm_path.set(mg.get("cd_remote_source_path", ""))
                self.v_rm_img.set(mg.get("cd_image_name", ""))
                if mg.get("cd_remote_share_type"):
                    self.v_rm_type.set(mg["cd_remote_share_type"])
            self.app.set_status(f"已刷新在线会话 ({len(sessions)}) 与崩溃录像 ({len(vids)})")

        self.app.run_bg(task, done)

    def _kick_session(self) -> None:
        sel = self.sess_tree.selection()
        if not sel:
            self.app.set_status("请先在列表中选中一个在线会话")
            return
        sid = int(sel[0])
        if not messagebox.askyesno("确认踢出会话", f"确定强制断开会话 ID={sid}？"):
            return
        rest = self.app.get_rest()
        self.app.run_bg(lambda: rest.kill_session(sid),
                        lambda _r: (self.app.set_status(f"已断开会话 #{sid}"), self.load_sessions_and_video()))

    def _save_preevent(self) -> None:
        rest = self.app.get_rest()
        en, dur, fps = bool(self.v_pre_en.get()), int(self.v_pre_dur.get()), int(self.v_pre_fps.get())
        self.app.run_bg(lambda: rest.set_preevent_cfg(en, dur, fps),
                        lambda _r: self.app.set_status(f"崩溃前录屏已{'开启' if en else '关闭'} ({dur}s / {fps}fps)"))

    def _download_video(self) -> None:
        sel = self.vid_tree.selection()
        if not sel:
            self.app.set_status("没有选中的崩溃录像")
            return
        fn = self.vid_tree.item(sel[0], "values")[0]
        save = filedialog.asksaveasfilename(title="保存崩溃录像", initialfile=fn)
        if not save:
            return
        rest = self.app.get_rest()
        self.app.run_bg(lambda: rest.download_crash_video(fn, save),
                        lambda n: self.app.set_status(f"已下载录像 {fn} ({n} 字节)"))

    def _start_remote_cd(self) -> None:
        img = self.v_rm_img.get().strip()
        if not img:
            self.app.set_status("请填写远程镜像文件名 (如 ubuntu.iso)")
            return
        rest = self.app.get_rest()
        args = (True, self.v_rm_type.get(), self.v_rm_srv.get(), self.v_rm_path.get(), img,
                self.v_rm_user.get(), self.v_rm_pw.get())

        def task():
            rest.set_remote_media_cd(*args)
            rest.start_remote_cd(img)

        self.app.run_bg(task, lambda _r: self.app.set_status(f"已下发远程介质挂载: {img}"))

    def _stop_remote_cd(self) -> None:
        img = self.v_rm_img.get().strip()
        rest = self.app.get_rest()
        self.app.run_bg(lambda: rest.stop_remote_cd(img), lambda _r: self.app.set_status("已停止远程介质挂载"))
