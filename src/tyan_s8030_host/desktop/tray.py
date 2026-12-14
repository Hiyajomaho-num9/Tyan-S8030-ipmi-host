"""Windows 系统托盘图标、动态多级右键菜单与开机自启动注册表管理."""

from __future__ import annotations

import math
import os
import sys
import threading
import winreg
from typing import TYPE_CHECKING

import win32api
import win32con
import win32gui
from PIL import Image, ImageDraw

from tyan_s8030_host.core.i18n import tr, tr_pair
from tyan_s8030_host.core.ipmi import CHANNELS, ChannelSnapshot, QuickTelemetry

if TYPE_CHECKING:
    from tyan_s8030_host.app import S8030IpmiHostApp

TRAY_PRESETS = (15, 20, 25, 30, 35, 40, 50, 60, 80, 100)
RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_REG_NAME = "TyanS8030IpmiHost"
_LEGACY_REG_NAMES = ("TyanS8030FanControl",)

WM_TRAY_EVENT = win32con.WM_USER + 20
WM_TRAY_UPDATE = win32con.WM_USER + 21
WM_TRAY_BALLOON = win32con.WM_USER + 22

CMD_TOGGLE = 100
CMD_REFRESH = 101
CMD_ALL_AUTO = 102
CMD_EXIT = 103
CMD_AUTOSTART = 104
CMD_BEEP_TOGGLE = 105
CMD_UID_BLINK = 106
CMD_UID_OFF = 107
CMD_PWR_ON = 108
CMD_PWR_SOFT = 109
CMD_PWR_RESET = 110
CMD_OPEN_KVM = 111
CMD_OPEN_WEB = 112

CMD_CH_BASE = 1000
CMD_CH_STRIDE = 128
CMD_CH_AUTO_OFF = 120


def autostart_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{os.path.abspath(sys.executable)}" --minimized'
    py_dir = os.path.dirname(os.path.abspath(sys.executable))
    pyw = os.path.join(py_dir, "pythonw.exe")
    exe = pyw if os.path.exists(pyw) else os.path.abspath(sys.executable)
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
    entry = os.path.join(repo_root, "main.py")
    return f'"{exe}" "{entry}" --minimized'


def is_autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, APP_REG_NAME)
            return bool(str(val).strip())
    except OSError:
        return False


def set_autostart(enabled: bool) -> None:
    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE
    ) as key:
        for legacy in _LEGACY_REG_NAMES:
            try:
                winreg.DeleteValue(key, legacy)
            except FileNotFoundError:
                pass
        if enabled:
            winreg.SetValueEx(key, APP_REG_NAME, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(key, APP_REG_NAME)
            except FileNotFoundError:
                pass


def generate_fan_icon(path: str, ring_color: tuple[int, int, int, int],
                      blade_color: tuple[int, int, int, int]) -> str:
    """绘制清晰的风扇矢量位图并导出为多尺寸 Windows .ico."""
    size = 128
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    cx = cy = size // 2
    draw.ellipse((6, 6, size - 6, size - 6), fill=(24, 27, 36, 255), outline=ring_color, width=10)

    for k in range(4):
        ang = math.radians(k * 90 + 18)
        ang2 = ang + math.radians(52)
        p0 = (cx, cy)
        p1 = (cx + int(44 * math.cos(ang)), cy + int(44 * math.sin(ang)))
        p2 = (cx + int(44 * math.cos(ang2)), cy + int(44 * math.sin(ang2)))
        draw.polygon([p0, p1, p2], fill=blade_color)

    draw.ellipse((cx - 14, cy - 14, cx + 14, cy + 14), fill=(24, 27, 36, 255), outline=ring_color, width=5)
    img.save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48)])
    return path


class WindowsTray:
    """原生 Windows 系统托盘图标与动态右键多级菜单 (独立 Win32 消息循环线程)."""

    def __init__(self, app: S8030IpmiHostApp, ok_ico: str, alert_ico: str) -> None:
        self._app = app
        self._ok_ico = ok_ico
        self._alert_ico = alert_ico
        self._state_lock = threading.Lock()
        self._snaps: dict[int, ChannelSnapshot] = {}
        self._beeper: bool | None = None
        self._iso_mounted = False
        self._balloon: tuple[str, str] = ("", "")
        self._tooltip = "Tyan S8030 IPMI Host"
        self._alert = False
        self._hwnd = 0
        self._hicon_ok = 0
        self._hicon_alert = 0
        self._icon_added = False
        self._wm_taskbar = win32gui.RegisterWindowMessage("TaskbarCreated")
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def is_active(self) -> bool:
        return self._icon_added and self._thread.is_alive()

    def set_iso_mounted(self, mounted: bool) -> None:
        with self._state_lock:
            self._iso_mounted = mounted

    def show_balloon(self, title: str, msg: str) -> None:
        with self._state_lock:
            self._balloon = (title[:63], msg[:255])
        if self._hwnd and self._icon_added:
            try:
                win32gui.PostMessage(self._hwnd, WM_TRAY_BALLOON, 0, 0)
            except Exception:
                pass

    def update_state(self, qt: QuickTelemetry) -> None:
        snap_map = {s.pwm_id: s for s in qt.channels}
        has_alert = any(s.alert for s in qt.channels)
        head: list[str] = ["S8030"]
        if qt.power_watts is not None:
            head.append(f"{qt.power_watts}W")
        if qt.cpu_temp is not None:
            head.append(f"{qt.cpu_temp}C")
        fans: list[str] = []
        for ch in CHANNELS:
            s = snap_map.get(ch.pwm_id)
            if s and ch.sensor_num is not None and s.rpm is not None:
                fans.append(f"{ch.short_name}:{s.rpm}")
        tip = " ".join(head) + (" | " + " ".join(fans) if fans else "")
        with self._state_lock:
            iso_tag = "[ISO] " if self._iso_mounted else ""
            tip = (tr_pair("[告警] ", "[ALERT] ") if has_alert else "") + iso_tag + tip
            self._snaps = snap_map
            self._beeper = qt.beeper_enabled
            self._tooltip = tip[:127]
            self._alert = has_alert
        if self._hwnd:
            try:
                win32gui.PostMessage(self._hwnd, WM_TRAY_UPDATE, 0, 0)
            except Exception:
                pass

    def stop(self) -> None:
        if self._hwnd:
            try:
                win32gui.PostMessage(self._hwnd, win32con.WM_CLOSE, 0, 0)
            except Exception:
                pass
        self._thread.join(timeout=2.0)

    def _run(self) -> None:
        cls_name = f"TyanS8030HostTray_{os.getpid()}_{id(self)}"
        wc = win32gui.WNDCLASS()
        wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpszClassName = cls_name
        wc.lpfnWndProc = self._wnd_proc
        atom = win32gui.RegisterClass(wc)

        self._hwnd = win32gui.CreateWindow(
            atom, cls_name, win32con.WS_OVERLAPPED, 0, 0, 0, 0, 0, 0, wc.hInstance, None
        )
        win32gui.UpdateWindow(self._hwnd)
        flags = win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE
        self._hicon_ok = win32gui.LoadImage(0, self._ok_ico, win32con.IMAGE_ICON, 0, 0, flags)
        self._hicon_alert = win32gui.LoadImage(0, self._alert_ico, win32con.IMAGE_ICON, 0, 0, flags)
        if not self._hicon_ok:
            self._hicon_ok = win32gui.LoadIcon(0, win32con.IDI_APPLICATION)
        if not self._hicon_alert:
            self._hicon_alert = self._hicon_ok
        self._add_icon()
        self._ready.set()
        win32gui.PumpMessages()

    def _add_icon(self) -> bool:
        with self._state_lock:
            tip, hicon = self._tooltip, (self._hicon_alert if self._alert else self._hicon_ok)
        nid = (self._hwnd, 1, win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP,
               WM_TRAY_EVENT, hicon, tip)
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, nid)
            self._icon_added = True
            return True
        except Exception:
            try:
                win32gui.Shell_NotifyIcon(win32gui.NIM_MODIFY, nid)
                self._icon_added = True
                return True
            except Exception:
                self._icon_added = False
                return False

    def _modify_icon(self) -> None:
        if not self._icon_added:
            self._add_icon()
            return
        with self._state_lock:
            tip, hicon = self._tooltip, (self._hicon_alert if self._alert else self._hicon_ok)
        nid = (self._hwnd, 1, win32gui.NIF_ICON | win32gui.NIF_TIP, WM_TRAY_EVENT, hicon, tip)
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_MODIFY, nid)
        except Exception:
            self._icon_added = False
            self._add_icon()

    def _build_and_show_menu(self) -> None:
        with self._state_lock:
            snaps = dict(self._snaps)
            beeper = self._beeper

        menu = win32gui.CreatePopupMenu()
        submenus: list[int] = []
        vis_text = tr("隐藏主界面") if self._app.is_visible() else tr("显示主界面")
        win32gui.AppendMenu(menu, win32con.MF_STRING, CMD_TOGGLE, vis_text)
        win32gui.AppendMenu(menu, win32con.MF_STRING, CMD_OPEN_KVM, tr("打开远程桌面 (HTML5 KVM)"))
        win32gui.AppendMenu(menu, win32con.MF_STRING, CMD_OPEN_WEB, tr("完整 BMC Web 后台"))
        win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")

        for ch in CHANNELS:
            s = snaps.get(ch.pwm_id)
            lbl = tr(ch.label)
            if s is None:
                desc = f"0x{ch.pwm_id:02X} {lbl}  [{tr_pair('未读', 'N/A')}]"
            else:
                rpm_s = "-" if ch.sensor_num is None else (tr("无风扇") if s.rpm is None else f"{s.rpm} RPM")
                mode_s = tr_pair(f"手动 {s.duty}%", f"Man {s.duty}%") if s.mode == 1 else tr_pair(f"自动 {s.duty}%", f"Auto {s.duty}%")
                tag = tr_pair(" [告警]", " [ALERT]") if s.alert else ""
                desc = f"0x{ch.pwm_id:02X} {lbl}  [{rpm_s} | {mode_s}]{tag}"

            sub = win32gui.CreatePopupMenu()
            submenus.append(sub)
            base = CMD_CH_BASE + ch.pwm_id * CMD_CH_STRIDE
            auto_flag = win32con.MF_STRING | (win32con.MF_CHECKED if (s and s.mode == 0) else 0)
            win32gui.AppendMenu(sub, auto_flag, base + CMD_CH_AUTO_OFF, tr("恢复 BMC 自动温控"))
            win32gui.AppendMenu(sub, win32con.MF_SEPARATOR, 0, "")
            for pct in TRAY_PRESETS:
                chk = win32con.MF_CHECKED if (s and s.mode == 1 and s.duty == pct) else 0
                win32gui.AppendMenu(sub, win32con.MF_STRING | chk, base + pct, tr_pair(f"手动 {pct}%", f"Manual {pct}%"))
            win32gui.AppendMenu(menu, win32con.MF_POPUP, sub, desc)

        win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
        qsub = win32gui.CreatePopupMenu()
        submenus.append(qsub)
        beep_chk = win32con.MF_CHECKED if beeper else 0
        win32gui.AppendMenu(qsub, win32con.MF_STRING | beep_chk, CMD_BEEP_TOGGLE, tr("BMC 报警蜂鸣器 (写EEPROM)"))
        win32gui.AppendMenu(qsub, win32con.MF_SEPARATOR, 0, "")
        win32gui.AppendMenu(qsub, win32con.MF_STRING, CMD_UID_BLINK, tr("UID 定位灯闪烁 15 秒"))
        win32gui.AppendMenu(qsub, win32con.MF_STRING, CMD_UID_OFF, tr("UID 定位灯关闭"))
        win32gui.AppendMenu(qsub, win32con.MF_SEPARATOR, 0, "")
        win32gui.AppendMenu(qsub, win32con.MF_STRING, CMD_PWR_ON, tr("主机开机 (Power On)"))
        win32gui.AppendMenu(qsub, win32con.MF_STRING, CMD_PWR_SOFT, tr("ACPI 软关机 (确认)"))
        win32gui.AppendMenu(qsub, win32con.MF_STRING, CMD_PWR_RESET, tr("硬复位 Reset (确认)"))
        win32gui.AppendMenu(menu, win32con.MF_POPUP, qsub, tr("快捷控制 (蜂鸣器 / UID / 电源)"))

        win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
        win32gui.AppendMenu(menu, win32con.MF_STRING, CMD_REFRESH, tr("立即刷新"))
        win32gui.AppendMenu(menu, win32con.MF_STRING, CMD_ALL_AUTO, tr("全部风扇恢复自动 (0x00~0x05)"))
        as_flag = win32con.MF_STRING | (win32con.MF_CHECKED if is_autostart_enabled() else 0)
        win32gui.AppendMenu(menu, as_flag, CMD_AUTOSTART, tr("开机自启动"))
        win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
        win32gui.AppendMenu(menu, win32con.MF_STRING, CMD_EXIT, tr("退出程序"))

        pos = win32gui.GetCursorPos()
        try:
            win32gui.SetForegroundWindow(self._hwnd)
        except Exception:
            pass
        flags = win32con.TPM_LEFTALIGN | win32con.TPM_RIGHTBUTTON | win32con.TPM_RETURNCMD
        cmd = win32gui.TrackPopupMenu(menu, flags, pos[0], pos[1], 0, self._hwnd, None)
        win32gui.PostMessage(self._hwnd, win32con.WM_NULL, 0, 0)
        for sub in submenus:
            win32gui.DestroyMenu(sub)
        win32gui.DestroyMenu(menu)
        if cmd:
            self._dispatch_cmd(cmd)

    def _dispatch_cmd(self, cmd: int) -> None:
        dispatch = {
            CMD_TOGGLE: self._app.toggle_visibility,
            CMD_OPEN_KVM: lambda: self._app.open_remote_window("kvm"),
            CMD_OPEN_WEB: lambda: self._app.open_remote_window("web"),
            CMD_REFRESH: lambda: self._app.refresh_async(is_poll=False),
            CMD_ALL_AUTO: self._app.all_auto_confirm,
            CMD_AUTOSTART: self._app.toggle_autostart,
            CMD_BEEP_TOGGLE: self._app.toggle_beeper,
            CMD_UID_BLINK: lambda: self._app.do_uid(15, False),
            CMD_UID_OFF: lambda: self._app.do_uid(0, False),
            CMD_PWR_ON: lambda: self._app.do_power_confirm(1, "主机开机 (Power On)"),
            CMD_PWR_SOFT: lambda: self._app.do_power_confirm(5, "ACPI 软关机"),
            CMD_PWR_RESET: lambda: self._app.do_power_confirm(3, "硬复位 Reset"),
            CMD_EXIT: self._app.quit_app,
        }
        if cmd in dispatch:
            self._app.after(0, dispatch[cmd])
        elif cmd >= CMD_CH_BASE:
            offset = cmd - CMD_CH_BASE
            pwm_id = offset // CMD_CH_STRIDE
            sub_val = offset % CMD_CH_STRIDE
            if sub_val == CMD_CH_AUTO_OFF:
                self._app.after(0, lambda p=pwm_id: self._app.auto_channel(p))
            elif 0 <= sub_val <= 100:
                self._app.after(0, lambda p=pwm_id, d=sub_val: self._app.apply_channel(p, d))

    def _wnd_proc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == self._wm_taskbar:
            self._add_icon()
            return 0
        if msg == WM_TRAY_UPDATE:
            self._modify_icon()
            return 0
        if msg == WM_TRAY_BALLOON:
            if self._icon_added:
                with self._state_lock:
                    title, text = self._balloon
                    tip = self._tooltip
                    hicon = self._hicon_alert if self._alert else self._hicon_ok
                try:
                    nid = (hwnd, 1, win32gui.NIF_INFO, WM_TRAY_EVENT, hicon, tip, text, 5000, title, win32gui.NIIF_WARNING)
                    win32gui.Shell_NotifyIcon(win32gui.NIM_MODIFY, nid)
                except Exception:
                    pass
            return 0
        if msg == WM_TRAY_EVENT:
            if lparam in (win32con.WM_LBUTTONUP, win32con.WM_LBUTTONDBLCLK):
                self._app.after(0, self._app.toggle_visibility)
            elif lparam == win32con.WM_RBUTTONUP:
                self._build_and_show_menu()
            return 0
        if msg == win32con.WM_CLOSE:
            if self._icon_added:
                try:
                    win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (hwnd, 1))
                except Exception:
                    pass
                self._icon_added = False
            if self._hicon_ok:
                win32gui.DestroyIcon(self._hicon_ok)
            if self._hicon_alert and self._hicon_alert != self._hicon_ok:
                win32gui.DestroyIcon(self._hicon_alert)
            win32gui.DestroyWindow(hwnd)
            return 0
        if msg == win32con.WM_DESTROY:
            win32gui.PostQuitMessage(0)
            return 0
        return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)
