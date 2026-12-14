"""TYAN S8030 BMC Studio 深色主题体系、滚动页面容器、卡片与实时折线图组件."""

from __future__ import annotations

import tkinter as tk
from collections import deque
from tkinter import ttk

from tyan_s8030_host.core.i18n import tr

BG_APP = "#11141C"
BG_SIDEBAR = "#151924"
BG_TOPBAR = "#171C28"
BG_PAGE = "#131722"
BG_CARD = "#1C2230"
BG_CARD2 = "#191E2B"
BG_INPUT = "#0F121A"
BORDER_CLR = "#2B3347"
FG_MAIN = "#E8ECF5"
FG_SUB = "#B6C0D4"
FG_MUTED = "#7F8BA3"
ACCENT_BLUE = "#4C8DFF"
ACCENT_CYAN = "#38BDF8"
ACCENT_GREEN = "#39C97E"
ACCENT_AMBER = "#F2B84B"
ACCENT_RED = "#F25F5C"
NAV_ACTIVE_BG = "#232D42"
NAV_HOVER_BG = "#1D2434"


def apply_studio_theme(root: tk.Tk) -> None:
    s = ttk.Style(root)
    s.theme_use("clam")

    s.configure("Accent.TButton", background=ACCENT_BLUE, foreground="#FFFFFF",
                borderwidth=0, focusthickness=0, padding=(10, 5),
                font=("Microsoft YaHei UI", 9, "bold"))
    s.map("Accent.TButton", background=[("active", "#6AA2FF"), ("pressed", "#3472DB")])

    s.configure("Ghost.TButton", background="#273044", foreground=FG_MAIN,
                borderwidth=0, focusthickness=0, padding=(10, 5),
                font=("Microsoft YaHei UI", 9))
    s.map("Ghost.TButton", background=[("active", "#333F59"), ("pressed", "#1F2636")])

    s.configure("Danger.TButton", background="#592530", foreground="#FFD8DC",
                borderwidth=0, focusthickness=0, padding=(10, 5),
                font=("Microsoft YaHei UI", 9))
    s.map("Danger.TButton", background=[("active", "#7A303F"), ("pressed", "#471C25")])

    s.configure("Dark.Horizontal.TScale", background=BG_CARD, troughcolor=BG_INPUT,
                bordercolor=BORDER_CLR, sliderthickness=14)

    s.configure("Sub.TNotebook", background=BG_PAGE, borderwidth=0)
    s.configure("Sub.TNotebook.Tab", background=BG_CARD2, foreground=FG_MUTED,
                padding=(14, 6), font=("Microsoft YaHei UI", 9, "bold"), borderwidth=0)
    s.map("Sub.TNotebook.Tab",
          background=[("selected", BG_CARD), ("active", "#232B3E")],
          foreground=[("selected", "#FFFFFF"), ("active", FG_MAIN)])

    s.configure("Dark.Treeview", background=BG_INPUT, foreground=FG_MAIN,
                fieldbackground=BG_INPUT, borderwidth=0, rowheight=25,
                font=("Consolas", 9))
    s.configure("Dark.Treeview.Heading", background="#242C3D", foreground=FG_MAIN,
                relief="flat", font=("Microsoft YaHei UI", 9, "bold"))
    s.map("Dark.Treeview", background=[("selected", "#2C4B82")], foreground=[("selected", "#FFFFFF")])

    s.configure("Dark.TCombobox", fieldbackground=BG_INPUT, background="#273044",
                foreground=FG_MAIN, arrowcolor=FG_MAIN, bordercolor=BORDER_CLR)
    s.map("Dark.TCombobox", fieldbackground=[("readonly", BG_INPUT)],
          foreground=[("readonly", FG_MAIN)], selectbackground=[("readonly", BG_INPUT)],
          selectforeground=[("readonly", FG_MAIN)])

    s.configure("Dark.Vertical.TScrollbar", background="#273044", troughcolor=BG_INPUT,
                bordercolor=BG_INPUT, arrowcolor=FG_MUTED)


def dark_entry(parent: tk.Widget, var: tk.Variable, width: int = 16, show: str = "") -> tk.Entry:
    return tk.Entry(
        parent, textvariable=var, width=width, show=show,
        bg=BG_INPUT, fg=FG_MAIN, insertbackground=FG_MAIN, relief="flat",
        highlightthickness=1, highlightbackground=BORDER_CLR, highlightcolor=ACCENT_BLUE,
        font=("Consolas", 9),
    )


def dark_spin(parent: tk.Widget, var: tk.Variable, lo: int, hi: int, width: int = 5, cmd=None) -> tk.Spinbox:
    return tk.Spinbox(
        parent, from_=lo, to=hi, width=width, textvariable=var, justify="right",
        command=cmd, bg=BG_INPUT, fg=FG_MAIN, insertbackground=FG_MAIN,
        buttonbackground=BORDER_CLR, relief="flat", highlightthickness=1,
        highlightbackground=BORDER_CLR, highlightcolor=ACCENT_BLUE,
        font=("Consolas", 9),
    )


def dark_check(parent: tk.Widget, text: str, var: tk.BooleanVar, cmd=None, bg: str = BG_CARD) -> tk.Checkbutton:
    return tk.Checkbutton(
        parent, text=tr(text), variable=var, command=cmd,
        bg=bg, fg=FG_MAIN, selectcolor=BG_INPUT,
        activebackground=bg, activeforeground=FG_MAIN,
        font=("Microsoft YaHei UI", 9),
    )


def make_card(parent: tk.Widget, title: str, accent: str = ACCENT_BLUE,
              subtitle: str = "") -> tuple[tk.Frame, tk.Frame]:
    """创建带标题条和清晰留白的深色卡片，返回 (outer_frame, body_frame)."""
    outer = tk.Frame(parent, bg=BG_CARD, highlightbackground=BORDER_CLR, highlightthickness=1)
    head = tk.Frame(outer, bg=BG_CARD)
    head.pack(fill="x", padx=12, pady=(10, 4))
    tk.Frame(head, bg=accent, width=3, height=14).pack(side="left", padx=(0, 7))
    tk.Label(head, text=tr(title), fg=FG_MAIN, bg=BG_CARD,
             font=("Microsoft YaHei UI", 9, "bold")).pack(side="left")
    if subtitle:
        tk.Label(head, text=tr(subtitle), fg=FG_MUTED, bg=BG_CARD,
                 font=("Microsoft YaHei UI", 8)).pack(side="right")
    body = tk.Frame(outer, bg=BG_CARD)
    body.pack(fill="both", expand=True, padx=12, pady=(2, 10))
    return outer, body


class ScrollablePage(tk.Frame):
    """支持鼠标滚轮平滑滚动的自适应内容页容器."""

    def __init__(self, parent: tk.Widget) -> None:
        super().__init__(parent, bg=BG_PAGE)
        self._canvas = tk.Canvas(self, bg=BG_PAGE, highlightthickness=0, borderwidth=0)
        self._sb = ttk.Scrollbar(self, orient="vertical", command=self._canvas.yview,
                                 style="Dark.Vertical.TScrollbar")
        self.body = tk.Frame(self._canvas, bg=BG_PAGE)
        self._win_id = self._canvas.create_window((0, 0), window=self.body, anchor="nw")
        self._canvas.configure(yscrollcommand=self._sb.set)

        self._canvas.pack(side="left", fill="both", expand=True)
        self._sb.pack(side="right", fill="y")

        self.body.bind("<Configure>", self._on_body_cfg)
        self._canvas.bind("<Configure>", self._on_canvas_cfg)
        self._canvas.bind("<Enter>", self._bind_wheel)
        self._canvas.bind("<Leave>", self._unbind_wheel)

    def _on_body_cfg(self, _e=None) -> None:
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))

    def _on_canvas_cfg(self, event) -> None:
        self._canvas.itemconfigure(self._win_id, width=event.width)

    def _bind_wheel(self, _e=None) -> None:
        self._canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _unbind_wheel(self, _e=None) -> None:
        self._canvas.unbind_all("<MouseWheel>")

    def _on_wheel(self, event) -> None:
        w = event.widget
        if isinstance(w, (ttk.Treeview, tk.Text, tk.Listbox)):
            return
        if self.body.winfo_reqheight() > self._canvas.winfo_height():
            self._canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")


class LiveChart(tk.Frame):
    """轻量级暗色 Canvas 实时趋势折线图 (支持双曲线)."""

    def __init__(self, parent: tk.Widget, title: str, unit: str,
                 color1: str, label1: str,
                 color2: str | None = None, label2: str = "",
                 max_points: int = 90, height: int = 165) -> None:
        super().__init__(parent, bg=BG_CARD, highlightbackground=BORDER_CLR, highlightthickness=1)
        self._unit = unit
        self._c1, self._l1 = color1, tr(label1)
        self._c2, self._l2 = color2, tr(label2)
        self._s1: deque[float] = deque(maxlen=max_points)
        self._s2: deque[float] = deque(maxlen=max_points)

        hdr = tk.Frame(self, bg=BG_CARD)
        hdr.pack(fill="x", padx=10, pady=(8, 2))
        tk.Label(hdr, text=tr(title), fg=FG_MAIN, bg=BG_CARD,
                 font=("Microsoft YaHei UI", 9, "bold")).pack(side="left")
        self._val_lbl = tk.Label(hdr, text="--", fg=color1, bg=BG_CARD, font=("Consolas", 9, "bold"))
        self._val_lbl.pack(side="right")

        self._cv = tk.Canvas(self, bg=BG_INPUT, height=height, highlightthickness=0)
        self._cv.pack(fill="both", expand=True, padx=10, pady=(2, 10))
        self._cv.bind("<Configure>", lambda _e: self.redraw())

    def push(self, v1: float | None, v2: float | None = None) -> None:
        if v1 is not None:
            self._s1.append(float(v1))
        if self._c2 and v2 is not None:
            self._s2.append(float(v2))
        parts: list[str] = []
        if self._s1:
            parts.append(f"{self._l1} {self._s1[-1]:g}{self._unit}")
        if self._c2 and self._s2:
            parts.append(f"{self._l2} {self._s2[-1]:g}{self._unit}")
        self._val_lbl.configure(text="  |  ".join(parts) or "--")
        self.redraw()

    def redraw(self) -> None:
        cv = self._cv
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        if w < 60 or h < 40:
            return
        pl, pr, pt, pb = 40, 12, 12, 16
        gw, gh = w - pl - pr, h - pt - pb

        vals = list(self._s1) + (list(self._s2) if self._c2 else [])
        if not vals:
            cv.create_text(w // 2, h // 2, text=tr("等待实时采样..."), fill=FG_MUTED, font=("Microsoft YaHei UI", 9))
            return

        lo = min(vals)
        hi = max(vals)
        span = max(10.0, hi - lo)
        y_min = max(0.0, lo - span * 0.15)
        y_max = hi + span * 0.15
        y_rng = max(1.0, y_max - y_min)

        for i in range(4):
            y = pt + gh * i / 3
            val = y_max - y_rng * i / 3
            cv.create_line(pl, y, w - pr, y, fill="#1E2536", dash=(2, 4))
            cv.create_text(pl - 5, y, text=f"{int(round(val))}", anchor="e", fill=FG_MUTED, font=("Consolas", 8))

        def draw_series(series: deque[float], color: str) -> None:
            n = len(series)
            if n < 2:
                if n == 1:
                    y = pt + gh * (1.0 - (series[0] - y_min) / y_rng)
                    cv.create_oval(pl + gw - 3, y - 3, pl + gw + 3, y + 3, fill=color, outline="")
                return
            pts: list[float] = []
            for idx, v in enumerate(series):
                x = pl + gw * idx / max(1, n - 1)
                y = pt + gh * (1.0 - (v - y_min) / y_rng)
                pts.extend((x, y))
            cv.create_line(*pts, fill=color, width=2, smooth=False)
            cv.create_oval(pts[-2] - 3, pts[-1] - 3, pts[-2] + 3, pts[-1] + 3, fill=color, outline="")

        if self._c2 and self._s2:
            draw_series(self._s2, self._c2)
        draw_series(self._s1, self._c1)
