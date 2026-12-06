"""Тёмная тема меню в духе Готики: все цвета и шрифты в одном месте."""

import ctypes
import tkinter as tk
from tkinter import font as tkfont, ttk

COLORS = {
    "bg": "#1c1510",            # основной фон, тёмное дерево
    "panel": "#16110c",         # левая колонка и нижняя панель
    "field": "#120e0a",         # поля ввода, список предметов, шапка
    "line": "#4a3a26",          # разделители
    "frame": "#6b5333",         # рамки кнопок и полей
    "text": "#e4d5b2",          # пергамент
    "muted": "#a8977a",         # подписи
    "dim": "#8f7d5f",           # счётчики
    "gold": "#c9a24a",          # заголовки и акценты
    "gold_text": "#f0d48a",     # выделенный текст
    "select": "#4a3520",        # выделенная строка
    "hover": "#2e2318",         # строка под мышью
    "button": "#33271b",
    "button_hover": "#45341f",
    "accent": "#6b4a1f",        # главная кнопка «Выдать»
    "accent_hover": "#80592a",
    "quest": "#e08a6a",         # квестовые предметы
}

# Шрифт с засечками, как в книгах игры. Берём первый, что есть в системе
FONT_FAMILIES = ("Palatino Linotype", "Book Antiqua", "Georgia")
FONT_SIZE = 11

C = COLORS
_named_fonts: list[tkfont.Font] = []


def _pick_family(root: tk.Misc) -> str:
    available = set(tkfont.families(root))
    return next((f for f in FONT_FAMILIES if f in available), "TkDefaultFont")


def style_text(widget: tk.Text) -> None:
    """Обычный tk.Text не берёт цвета из ttk: красим вручную."""
    widget.configure(
        background=C["panel"], foreground=C["text"], insertbackground=C["text"],
        selectbackground=C["select"], selectforeground=C["gold_text"],
        relief="flat", borderwidth=0, highlightthickness=1,
        highlightbackground=C["line"], highlightcolor=C["frame"], font="TkTextFont",
        padx=8, pady=6,
    )


def dark_title_bar(window: tk.Misc) -> None:
    """Тёмная рамка окна Windows (заголовок). На старых Windows просто ничего не меняется."""
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetAncestor(window.winfo_id(), 2)  # GA_ROOT
        dwm = ctypes.windll.dwmapi

        def set_attr(attr: int, value: int) -> None:
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))

        def colorref(hex_color: str) -> int:
            r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
            return r | (g << 8) | (b << 16)

        set_attr(20, 1)                         # DWMWA_USE_IMMERSIVE_DARK_MODE
        set_attr(35, colorref(C["field"]))      # DWMWA_CAPTION_COLOR (Windows 11)
        set_attr(36, colorref(C["gold"]))       # DWMWA_TEXT_COLOR
        set_attr(34, colorref(C["frame"]))      # DWMWA_BORDER_COLOR
    except (AttributeError, OSError):
        pass


def apply_theme(root: tk.Tk) -> None:
    family = _pick_family(root)
    for name in ("TkDefaultFont", "TkTextFont", "TkHeadingFont", "TkMenuFont"):
        tkfont.nametofont(name).configure(family=family, size=FONT_SIZE)
    # Ссылки храним: когда Python удаляет объект Font, Tk удаляет и шрифт с этим именем
    _named_fonts[:] = [
        tkfont.Font(root, name="MenuTitle", family=family, size=FONT_SIZE + 3),
        tkfont.Font(root, name="MenuSmall", family=family, size=FONT_SIZE - 1),
    ]
    root.configure(background=C["bg"])

    style = ttk.Style(root)
    # clam разрешает менять цвета почти всех частей виджетов, в отличие от vista
    style.theme_use("clam")
    style.configure(
        ".", background=C["bg"], foreground=C["text"], fieldbackground=C["field"],
        bordercolor=C["line"], lightcolor=C["bg"], darkcolor=C["bg"], troughcolor=C["panel"],
        selectbackground=C["select"], selectforeground=C["gold_text"], insertcolor=C["text"],
        arrowcolor=C["gold"], focuscolor=C["gold"],
    )
    style.map(".", background=[("disabled", C["bg"])], foreground=[("disabled", C["dim"])])
    style.configure("Muted.TLabel", foreground=C["muted"])

    style.configure("TNotebook", background=C["bg"], bordercolor=C["frame"],
                    lightcolor=C["bg"], darkcolor=C["bg"])
    style.configure("TNotebook.Tab", background=C["panel"], foreground=C["text"],
                    bordercolor=C["frame"], lightcolor=C["panel"], darkcolor=C["panel"], padding=(10, 5))
    style.map(
        "TNotebook.Tab",
        background=[("selected", C["select"]), ("active", C["hover"])],
        foreground=[("selected", C["gold_text"]), ("active", C["gold_text"])],
        lightcolor=[("selected", C["select"]), ("active", C["hover"])],
        darkcolor=[("selected", C["select"]), ("active", C["hover"])],
    )

    style.configure(
        "TButton", background=C["button"], foreground=C["text"], bordercolor=C["frame"],
        lightcolor=C["button"], darkcolor=C["button"], padding=(10, 4),
    )
    style.map(
        "TButton",
        background=[("pressed", C["select"]), ("active", C["button_hover"])],
        lightcolor=[("pressed", C["select"]), ("active", C["button_hover"])],
        darkcolor=[("pressed", C["select"]), ("active", C["button_hover"])],
        foreground=[("active", C["gold_text"])],
    )
    style.configure(
        "Accent.TButton", background=C["accent"], foreground=C["gold_text"], bordercolor=C["gold"],
        lightcolor=C["accent"], darkcolor=C["accent"],
    )
    style.map(
        "Accent.TButton",
        background=[("pressed", C["select"]), ("active", C["accent_hover"])],
        lightcolor=[("pressed", C["select"]), ("active", C["accent_hover"])],
        darkcolor=[("pressed", C["select"]), ("active", C["accent_hover"])],
    )

    for widget in ("TEntry", "TSpinbox"):
        style.configure(
            widget, fieldbackground=C["field"], foreground=C["text"], bordercolor=C["frame"],
            lightcolor=C["field"], darkcolor=C["field"], insertcolor=C["text"], padding=4,
            background=C["button"],
        )
        style.map(
            widget,
            fieldbackground=[("readonly", C["panel"])], foreground=[("readonly", C["muted"])],
            bordercolor=[("focus", C["gold"])], lightcolor=[("focus", C["field"])],
        )

    style.configure("TCheckbutton", indicatorbackground=C["field"], indicatorforeground=C["gold"])
    style.map(
        "TCheckbutton",
        background=[("active", C["bg"])], foreground=[("active", C["gold_text"])],
        indicatorbackground=[("pressed", C["select"]), ("selected", C["field"])],
    )

    row_height = tkfont.nametofont("TkDefaultFont").metrics("linespace") + 8
    style.configure(
        "Treeview", background=C["field"], fieldbackground=C["field"], foreground=C["text"],
        bordercolor=C["line"], lightcolor=C["field"], darkcolor=C["field"], rowheight=row_height,
    )
    style.map("Treeview", background=[("selected", C["select"])], foreground=[("selected", C["gold_text"])])
    style.configure(
        "Treeview.Heading", background=C["panel"], foreground=C["gold"], bordercolor=C["line"],
        lightcolor=C["panel"], darkcolor=C["panel"], relief="flat", padding=(6, 4),
    )
    style.map("Treeview.Heading", background=[("active", C["hover"])])

    style.configure(
        "Vertical.TScrollbar", background=C["button"], troughcolor=C["panel"], bordercolor=C["line"],
        lightcolor=C["button"], darkcolor=C["button"], arrowcolor=C["gold"],
    )
    style.map("Vertical.TScrollbar", background=[("active", C["button_hover"])])

    dark_title_bar(root)


class CategoryList:
    """Разделы слева столбиком вместо вкладок: название и счётчик предметов."""

    def __init__(self, parent: tk.Misc, on_select):
        self.on_select = on_select
        self.current: str | None = None
        self.rows: dict[str, tuple[tk.Frame, tk.Frame, tk.Label, tk.Label, str]] = {}
        self.frame = tk.Frame(parent, background=C["panel"], width=200)
        self.frame.pack_propagate(False)
        tk.Frame(self.frame, height=8, background=C["panel"]).pack(fill="x")

    def add(self, key: str, title: str, color: str | None = None) -> None:
        color = color or C["text"]
        row = tk.Frame(self.frame, background=C["panel"], cursor="hand2")
        marker = tk.Frame(row, width=3, background=C["panel"])
        marker.pack(side="left", fill="y")
        count = tk.Label(row, text="", anchor="e", background=C["panel"], foreground=C["dim"],
                         font="MenuSmall", padx=10)
        count.pack(side="right")
        name = tk.Label(row, text=title, anchor="w", background=C["panel"], foreground=color,
                        padx=9, pady=3)
        name.pack(side="left", fill="x", expand=True)
        row.pack(fill="x")
        for widget in (row, marker, name, count):
            widget.bind("<Button-1>", lambda _e, k=key: self.on_select(k))
            widget.bind("<Enter>", lambda _e, k=key: self._paint(k, hover=True))
            widget.bind("<Leave>", lambda _e, k=key: self._paint(k))
        self.rows[key] = (row, marker, name, count, color)

    def add_separator(self) -> None:
        tk.Frame(self.frame, height=1, background=C["line"]).pack(fill="x", padx=12, pady=6)

    def set_count(self, key: str, count: int) -> None:
        self.rows[key][3].configure(text=str(count))

    def select(self, key: str) -> None:
        previous, self.current = self.current, key
        if previous in self.rows:
            self._paint(previous)
        self._paint(key)

    def _paint(self, key: str, hover: bool = False) -> None:
        row, marker, name, count, color = self.rows[key]
        selected = key == self.current
        bg = C["select"] if selected else C["hover"] if hover else C["panel"]
        for widget in (row, name, count):
            widget.configure(background=bg)
        marker.configure(background=C["gold"] if selected else bg)
        name.configure(foreground=C["gold_text"] if selected else color)
