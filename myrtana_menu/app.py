"""Окно чит-меню для «Хроник Миртаны: Архолос» и Готики 2 с модами."""

import ctypes
import json
import logging
import os
import queue
import sys
import tempfile
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import REPO_URL, __version__, game_bridge, game_window, theme
from .game_mods import ScriptsSource, find_scripts
from .game_paths import find_game_dir, find_running_game, is_game_dir
from .hotkey import start_hotkey_thread
from .theme import COLORS as C

# В собранном EXE это папка с файлами программы (_internal): только для чтения
PROJECT_DIR = Path(__file__).resolve().parent.parent
# Настройки, кэш и журнал: у EXE в профиле пользователя, ведь папка программы
# может лежать там, куда писать нельзя (например, Program Files)
if getattr(sys, "frozen", False):
    DATA_DIR = Path(os.environ["LOCALAPPDATA"]) / "MyrtanaMenu"
else:
    DATA_DIR = PROJECT_DIR / "data"
# Папка данных версии 1.x, когда меню называлось ArcholosMenu
OLD_DATA_DIR = Path(os.environ["LOCALAPPDATA"]) / "ArcholosMenu"
SETTINGS_FILE = DATA_DIR / "settings.json"
# Свой кэш предметов на каждую игру и мод
ITEMS_CACHE_DIR = DATA_DIR / "items"
# Кэш версии 1.0.0, когда игра была одна. Его заменил ITEMS_CACHE_DIR
OLD_ITEMS_CACHE = DATA_DIR / "items.json"
LOG_FILE = DATA_DIR / "menu.log"
ICON_FILE = PROJECT_DIR / "assets" / "icon.ico"
# Свой идентификатор, чтобы панель задач не группировала меню с другими окнами Python
APP_USER_MODEL_ID = "MyrtanaMenu"

log = logging.getLogger("myrtana_menu")

DEFAULT_SETTINGS = {
    "game_dir": "",
    # ini мода из стартера, с которым игра запускалась в прошлый раз
    "game_mod": "",
    "hotkey": "F6",
}
MENU_TITLE = "чит-меню"
# Класс главного окна tkinter: по нему и заголовку находим уже открытое меню
TK_WINDOW_CLASS = "TkTopLevel"
MB_ICONINFORMATION = 0x40
# Настройки набора с клавиатуры: он заменён на DLL, ключи убираем из старых settings.json
OBSOLETE_SETTINGS = ("key_hold", "settle_delay", "status_key")

# Предметы выдаёт сам движок одним вызовом, поэтому количество может быть большим
MAX_QUANTITY = game_bridge.MAX_AMOUNT
RECENT_LIMIT = 25

TABS = [
    ("melee1h", "Одноручное"),
    ("melee2h", "Двуручное"),
    ("ranged", "Луки и арбалеты"),
    ("armor", "Броня"),
    ("potions", "Зелья"),
    ("food", "Еда и растения"),
    ("magic", "Руны и свитки"),
    ("jewelry", "Украшения"),
    ("docs", "Книги и рецепты"),
    ("misc", "Прочее"),
    ("quest", "Квестовые"),
]
HERO_PAGE = "hero"
WORLD_PAGE = "world"
FAVORITES_PAGE = "favorites"
RECENT_PAGE = "recent"
ITEM_COLLECTIONS = ((FAVORITES_PAGE, "Избранное"), (RECENT_PAGE, "Последние"))

# Колонки: (ключ, заголовок, ширина, числовая ли)
WEAPON_COLUMNS = [
    ("name", "Название", 230, False),
    ("subtype", "Тип", 90, False),
    ("damage", "Урон", 55, True),
    ("dmg_types", "Вид урона", 100, False),
    ("req", "Требования", 120, True),
    ("value", "Цена", 60, True),
    ("id", "ID", 200, False),
]
ARMOR_COLUMNS = [
    ("name", "Название", 250, False),
    ("edge", "Оружие", 65, True),
    ("blunt", "Дробящее", 70, True),
    ("point", "Стрелы", 60, True),
    ("fire", "Огонь", 55, True),
    ("magic_prot", "Магия", 55, True),
    ("value", "Цена", 60, True),
    ("id", "ID", 200, False),
]
OTHER_COLUMNS = [
    ("name", "Название", 250, False),
    ("subtype", "Тип", 90, False),
    ("effect", "Эффект", 300, False),
    ("value", "Цена", 60, True),
    ("id", "ID", 200, False),
]

GOLD_ID = "ITMI_GOLD"
GOLD_AMOUNT = 1000

def load_settings() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    if SETTINGS_FILE.exists():
        try:
            stored = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                settings.update(stored)
        except ValueError:
            pass
    for key in OBSOLETE_SETTINGS:
        settings.pop(key, None)
    return settings


def save_settings(settings: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(settings, ensure_ascii=False, indent=2)
    pending = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=DATA_DIR, prefix="settings-", suffix=".tmp", mode="w", encoding="utf-8", delete=False,
        ) as temp:
            pending = Path(temp.name)
            temp.write(payload)
        pending.replace(SETTINGS_FILE)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def _effect_text(item: dict) -> str:
    parts = [f"{t} {c}" for t, c in item["texts"] if c and not t.startswith("Цена")]
    if parts:
        return "; ".join(parts)
    # Нет чисел: показываем первую строку описания
    return item["texts"][0][0] if item["texts"] else ""


def _row_values(item: dict) -> dict:
    req = ", ".join(f"{name} {val}" for name, val in item["requirements"])
    prot = item["protection"]
    return {
        "id": item["id"],
        "name": item["name"],
        "subtype": item["subtype"],
        "damage": item["damage"],
        "dmg_types": ", ".join(item["damage_types"]),
        "req": req,
        "_req_sort": max((v for _, v in item["requirements"]), default=0),
        "value": item["value"],
        "edge": prot["edge"],
        "blunt": prot["blunt"],
        "point": prot["point"],
        "fire": prot["fire"],
        "magic_prot": prot["magic"],
        "effect": _effect_text(item),
    }


def _columns_for(tab: str):
    if tab in ("melee1h", "melee2h", "ranged"):
        return WEAPON_COLUMNS
    if tab == "armor":
        return ARMOR_COLUMNS
    return OTHER_COLUMNS


class ItemTab:
    """Одна вкладка со списком предметов."""

    def __init__(self, parent, app, tab_key: str, items: list[dict]):
        self.app = app
        self.tab_key = tab_key
        self.items = items
        self.columns = _columns_for(tab_key)
        self.sort_key = None
        self.sort_desc = True

        self.frame = ttk.Frame(parent)
        keys = [c[0] for c in self.columns]
        self.tree = ttk.Treeview(self.frame, columns=keys, show="headings", selectmode="browse")
        for key, title, width, numeric in self.columns:
            self.tree.heading(key, text=title, command=lambda k=key: self.sort_by(k))
            self.tree.column(key, width=width, anchor="e" if numeric else "w", stretch=key in ("name", "effect"))
        scroll = ttk.Scrollbar(self.frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.tree.tag_configure("quest", foreground=C["quest"])

        self.tree.bind("<<TreeviewSelect>>", lambda _e: app.item_selection_changed(self))
        self.tree.bind("<Double-1>", lambda e: app.give_selected())
        self.tree.bind("<Return>", lambda e: app.give_selected())

        # По умолчанию сильнейшее сверху
        default_sort = {"armor": "edge", "melee1h": "damage", "melee2h": "damage", "ranged": "damage"}
        self.sort_key = None if tab_key == RECENT_PAGE else default_sort.get(tab_key, "name")
        self.sort_desc = self.sort_key not in (None, "name")
        self.by_id = {i["id"]: i for i in items}

    def sort_by(self, key: str) -> None:
        if self.sort_key == key:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_key = key
            numeric = next(c[3] for c in self.columns if c[0] == key)
            self.sort_desc = numeric
        self.refresh()

    def set_items(self, items: list[dict]) -> None:
        self.items = items
        self.by_id = {item["id"]: item for item in items}

    def refresh(self) -> int:
        query = self.app.search_var.get().strip().lower()
        show_hidden = self.app.show_hidden_var.get()
        rows = []
        for item in self.items:
            if item["hidden"] and not show_hidden:
                continue
            if query and query not in item["name"].lower() and query not in item["id"].lower():
                continue
            rows.append(_row_values(item))

        key = "_req_sort" if self.sort_key == "req" else self.sort_key
        if key is not None:
            rows.sort(key=lambda r: (r[key] if not isinstance(r[key], str) else r[key].lower()), reverse=self.sort_desc)

        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        keys = [c[0] for c in self.columns]
        for r in rows:
            tags = ("quest",) if self.by_id[r["id"]]["quest"] else ()
            self.tree.insert("", "end", iid=r["id"], values=[r[k] for k in keys], tags=tags)
        if selected and self.tree.exists(selected[0]):
            self.tree.selection_set(selected[0])
        return len(rows)

    def selected(self) -> dict | None:
        sel = self.tree.selection()
        return self.by_id.get(sel[0]) if sel else None


# Поля вкладки «Герой»: (ключ, подпись, вид, чтение, запись).
# Вид: "number" — число, "flag" — выучен/нет, "readonly" — только показать.
gb = game_bridge
HERO_FIELDS = [
    ("level", "Уровень", "readonly", gb.get_level, None),
    ("lp", "Очки обучения (LP)", "number", gb.get_learn_points, gb.set_learn_points),
    ("str", "Сила", "number", lambda: gb.get_attribute(gb.ATR_STRENGTH),
     lambda v: gb.set_attribute(gb.ATR_STRENGTH, v)),
    ("dex", "Ловкость", "number", lambda: gb.get_attribute(gb.ATR_DEXTERITY),
     lambda v: gb.set_attribute(gb.ATR_DEXTERITY, v)),
    ("hp_max", "Макс. здоровье", "number", lambda: gb.get_attribute(gb.ATR_HITPOINTS_MAX),
     lambda v: gb.set_max_attribute(gb.ATR_HITPOINTS_MAX, v)),
    ("mana_max", "Макс. мана", "number", lambda: gb.get_attribute(gb.ATR_MANA_MAX),
     lambda v: gb.set_max_attribute(gb.ATR_MANA_MAX, v)),
    ("1h", "Одноручное, %", "number", lambda: gb.get_hitchance(gb.TALENT_1H),
     lambda v: gb.set_fight_talent(gb.TALENT_1H, v)),
    ("2h", "Двуручное, %", "number", lambda: gb.get_hitchance(gb.TALENT_2H),
     lambda v: gb.set_fight_talent(gb.TALENT_2H, v)),
    ("bow", "Лук, %", "number", lambda: gb.get_hitchance(gb.TALENT_BOW),
     lambda v: gb.set_fight_talent(gb.TALENT_BOW, v)),
    ("crossbow", "Арбалет, %", "number", lambda: gb.get_hitchance(gb.TALENT_CROSSBOW),
     lambda v: gb.set_fight_talent(gb.TALENT_CROSSBOW, v)),
    ("mage", "Круг магии (0–4)", "number", lambda: gb.get_talent_skill(gb.TALENT_MAGE),
     lambda v: gb.set_talent_skill(gb.TALENT_MAGE, v)),
    ("picklock", "Взлом замков (0–3)", "number", lambda: gb.get_talent_skill(gb.TALENT_PICKLOCK),
     lambda v: gb.set_talent_skill(gb.TALENT_PICKLOCK, v)),
    ("pickpocket", "Карманная кража (0–3)", "number", lambda: gb.get_talent_skill(gb.TALENT_PICKPOCKET),
     lambda v: gb.set_talent_skill(gb.TALENT_PICKPOCKET, v)),
    ("extraction", "Добыча ресурсов, %", "number", gb.get_extraction, gb.set_extraction),
    ("sneak", "Скрытность", "flag", lambda: gb.get_talent_skill(gb.TALENT_SNEAK),
     lambda v: gb.set_talent_skill(gb.TALENT_SNEAK, v)),
    ("acrobat", "Акробатика", "flag", lambda: gb.get_talent_skill(gb.TALENT_ACROBAT),
     lambda v: gb.set_talent_skill(gb.TALENT_ACROBAT, v)),
]

HERO_SKILL_LIMITS = {"mage": 4, "picklock": 3, "pickpocket": 3, "extraction": 100}
# Поля, которых может не быть в скриптах: добыча есть в Архолосе и «Ночи Ворона», но не в классике
OPTIONAL_HERO_FIELDS = {"extraction"}


class HeroTab:
    """Вкладка с характеристиками и навыками героя (через DLL)."""

    def __init__(self, parent, app, profile: str):
        self.app = app
        self.profile = profile
        self.crafts = gb.CRAFTS[profile]
        self.circle_craft = gb.MAGIC_CIRCLE_CRAFT.get(profile)
        # None — поле недоступно в этой игре
        self.loaded: dict[str, int | None] = {}
        self.vars: dict[str, tk.Variable] = {}
        self.fields: dict[str, ttk.Widget] = {}
        self.craft_status = {craft: tk.StringVar(value="—") for craft, _ in self.crafts}
        self.xp_var = tk.StringVar(value="100")
        self.frame = ttk.Frame(parent, padding=(4, 0))

        ttk.Label(self.frame, text="Герой", font="MenuTitle", foreground=C["gold"]).pack(anchor="nw", pady=(0, 10))
        self.notebook = ttk.Notebook(self.frame)
        self.notebook.pack(fill="both", expand=True)
        self.attributes_frame = ttk.Frame(self.notebook, padding=(6, 8))
        self.crafts_frame = ttk.Frame(self.notebook, padding=(6, 8))
        self.notebook.add(self.attributes_frame, text="Характеристики")
        self.notebook.add(self.crafts_frame, text="Ремёсла и опыт")

        grid = ttk.Frame(self.attributes_frame)
        grid.pack(anchor="nw")
        rows_per_column = (len(HERO_FIELDS) + 1) // 2
        for row, (key, title, kind, _get, _set) in enumerate(HERO_FIELDS):
            column = (row // rows_per_column) * 2
            r = row % rows_per_column
            ttk.Label(grid, text=title).grid(
                row=r, column=column, sticky="w", padx=(0 if column == 0 else 12, 6), pady=2,
            )
            if kind == "flag":
                var = tk.BooleanVar(value=False)
                field = ttk.Checkbutton(grid, variable=var, text="выучено")
            else:
                var = tk.StringVar(value="—")
                if key in HERO_SKILL_LIMITS:
                    field = ttk.Spinbox(grid, from_=0, to=HERO_SKILL_LIMITS[key], textvariable=var, width=7)
                else:
                    state = "readonly" if kind == "readonly" else "normal"
                    field = ttk.Entry(grid, textvariable=var, width=7, state=state)
            field.grid(row=r, column=column + 1, sticky="w")
            self.vars[key] = var
            self.fields[key] = field

        buttons = ttk.Frame(self.attributes_frame)
        buttons.pack(anchor="nw", pady=(8, 4))
        ttk.Button(buttons, text="Обновить из игры", command=self.load).pack(side="left", padx=(0, 6))
        ttk.Button(buttons, text="Применить", command=self.apply, style="Accent.TButton").pack(side="left")

        crafts = ttk.Frame(self.crafts_frame)
        crafts.pack(anchor="nw", pady=(0, 4))
        ttk.Label(crafts, text="Ремёсла", foreground=C["gold"]).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 4),
        )
        for i, (craft, title) in enumerate(self.crafts):
            row, column = i % 4 + 1, (i // 4) * 3
            ttk.Label(crafts, text=title).grid(row=row, column=column, sticky="w",
                                             padx=(6 if column else 0, 4))
            button_title = "IV круг" if craft == self.circle_craft else "Выучить всё"
            ttk.Button(crafts, text=button_title, command=lambda craft=craft, title=title: self.learn_craft(craft, title)
                       ).grid(row=row, column=column + 1, sticky="w")
            ttk.Label(crafts, textvariable=self.craft_status[craft], style="Muted.TLabel").grid(
                row=row, column=column + 2, sticky="w", padx=(3, 0),
            )

        experience = ttk.Frame(self.crafts_frame)
        experience.pack(anchor="nw", pady=(9, 0))
        ttk.Label(experience, text="Опыт").pack(side="left", padx=(0, 8))
        ttk.Entry(experience, textvariable=self.xp_var, width=10).pack(side="left", padx=(0, 6))
        ttk.Button(experience, text="Добавить", command=self.add_experience).pack(side="left")

        ttk.Button(self.crafts_frame, text="Обновить из игры", command=self.load).pack(anchor="nw", pady=(10, 0))

    def refresh_on_show(self) -> None:
        for key, _title, kind, _get, _set in HERO_FIELDS:
            if self.loaded.get(key) is None or kind == "readonly":
                continue
            saved = bool(self.loaded[key]) if kind == "flag" else str(self.loaded[key])
            if self.vars[key].get() != saved:
                return
        self.load()

    @staticmethod
    def _read_values() -> dict[str, int | None]:
        values = {}
        for key, _title, _kind, get, _set in HERO_FIELDS:
            try:
                values[key] = get()
            except gb.BridgeError:
                if key not in OPTIONAL_HERO_FIELDS:
                    raise
                values[key] = None
        return values

    def load(self) -> None:
        def action():
            self.app.check_scripts()
            values = self._read_values()
            statuses = {}
            for craft, _ in self.crafts:
                try:
                    statuses[craft] = "Выучено" if gb.craft_learned(self.profile, craft) else "Не всё"
                except gb.BridgeError:
                    statuses[craft] = "Недоступно"

            def show():
                self._show(values)
                for craft, status in statuses.items():
                    self.craft_status[craft].set(status)

            self.app.ui_queue.put(show)
            return "Данные героя прочитаны из игры"

        self.app._run_in_background(action, "")

    def learn_craft(self, craft: int, title: str) -> None:
        def action():
            self.app.check_scripts()
            gb.learn_craft(self.profile, craft)
            if craft == self.circle_craft:
                circle = gb.get_talent_skill(gb.TALENT_MAGE)
                self.app.ui_queue.put(lambda: self._show_magic_circle(circle))
            self.app.ui_queue.put(lambda: self.craft_status[craft].set("Выучено"))

        self.app._run_in_background(action, f"Выучено: {title}")

    def _show_magic_circle(self, circle: int) -> None:
        if self.loaded:
            self.loaded["mage"] = circle
        self.vars["mage"].set(str(circle))

    def add_experience(self) -> None:
        value = self.xp_var.get().strip()
        if not value.isdecimal() or len(value) > 6 or not 1 <= int(value) <= gb.MAX_AMOUNT:
            self.app.status_var.set(f"Введите целое число от 1 до {gb.MAX_AMOUNT}")
            return

        amount = int(value)

        def action():
            gb.add_experience(amount)
            try:
                level, lp = gb.get_level(), gb.get_learn_points()
            except (gb.BridgeError, game_window.GameNotFound):
                return f"Добавлено опыта: {amount}. Обновите данные героя."
            self.app.ui_queue.put(lambda: self._show_experience_result(level, lp))
            return f"Добавлено опыта: {amount}"

        self.app._run_in_background(action, "")

    def _show_experience_result(self, level: int, lp: int) -> None:
        if not self.loaded:
            return
        if self.vars["lp"].get() == str(self.loaded["lp"]):
            self.vars["lp"].set(str(lp))
        self.vars["level"].set(str(level))
        self.loaded.update(level=level, lp=lp)

    def _show(self, values: dict[str, int | None]) -> None:
        self.loaded = values
        if self.circle_craft is not None:
            self.craft_status[self.circle_craft].set(
                "Выучено" if values["mage"] >= HERO_SKILL_LIMITS["mage"] else "Не всё",
            )
        for key, _t, kind, _g, _s in HERO_FIELDS:
            value = values[key]
            if value is None:
                self.vars[key].set(False if kind == "flag" else "нет")
                self.fields[key].state(["disabled"])
                continue
            if kind != "readonly":
                self.fields[key].state(["!disabled"])
            self.vars[key].set(bool(value) if kind == "flag" else str(value))

    def apply(self) -> None:
        if not self.loaded:
            self.app.status_var.set("Сначала нажмите «Обновить из игры»")
            return
        changes = []
        for key, title, kind, _get, set_value in HERO_FIELDS:
            if kind == "readonly" or self.loaded[key] is None:
                continue
            if kind == "flag":
                value = int(bool(self.vars[key].get()))
            else:
                try:
                    value = int(str(self.vars[key].get()).strip())
                except ValueError:
                    self.app.status_var.set(f"«{title}»: нужно целое число")
                    return
                if value < 0:
                    self.app.status_var.set(f"«{title}»: значение не может быть меньше нуля")
                    return
            if value != self.loaded[key]:
                maximum = HERO_SKILL_LIMITS.get(key)
                if maximum is not None and value > maximum:
                    self.app.status_var.set(f"«{title}» — введите число от 0 до {maximum}")
                    return
                changes.append((title, set_value, value))
        if not changes:
            self.app.status_var.set("Нечего применять: значения не менялись")
            return

        def action():
            for _title, set_value, value in changes:
                set_value(value)
            values = self._read_values()
            self.app.ui_queue.put(lambda: self._show(values))
            return "Применено: " + ", ".join(f"{t} {v}" for t, _s, v in changes)

        self.app._run_in_background(action, "")


class WorldTab:
    def __init__(self, parent, app):
        self.app = app
        self.frame = ttk.Frame(parent, padding=(4, 0))
        self.time = tk.StringVar()
        self.speed = tk.StringVar()
        ttk.Label(self.frame, text="Мир", font="MenuTitle", foreground=C["gold"]).pack(anchor="nw", pady=(0, 10))

        time_row = ttk.Frame(self.frame)
        time_row.pack(anchor="w", pady=(0, 8))
        ttk.Label(time_row, text="Время суток (ЧЧ:ММ)").pack(side="left", padx=(0, 8))
        ttk.Entry(time_row, textvariable=self.time, width=7).pack(side="left", padx=(0, 6))
        ttk.Button(time_row, text="Установить", command=self.apply_time).pack(side="left")

        presets = ttk.Frame(self.frame)
        presets.pack(anchor="w", pady=(0, 16))
        for title, hour in (("Утро", 6), ("Полдень", 12), ("Вечер", 18), ("Ночь", 0)):
            ttk.Button(presets, text=title, command=lambda hour=hour: self.set_time(hour, 0)).pack(
                side="left", padx=(0, 6),
            )

        speed_row = ttk.Frame(self.frame)
        speed_row.pack(anchor="w", pady=(0, 10))
        ttk.Label(speed_row, text="Скорость игры, %").pack(side="left", padx=(0, 8))
        ttk.Spinbox(speed_row, from_=gb.MIN_SPEED, to=gb.MAX_SPEED, increment=10, textvariable=self.speed,
                    width=6).pack(side="left", padx=(0, 6))
        ttk.Button(speed_row, text="Установить", command=self.apply_speed).pack(side="left", padx=(0, 6))
        ttk.Button(speed_row, text="Обычная", command=lambda: self.set_speed(100)).pack(side="left")
        ttk.Button(self.frame, text="Обновить из игры", command=self.load).pack(anchor="w")

    def load(self) -> None:
        def action():
            hour, minute = gb.get_time()
            percent = gb.get_speed()

            def show():
                self.time.set(f"{hour:02d}:{minute:02d}")
                self.speed.set(str(percent))

            self.app.ui_queue.put(show)

        self.app._run_in_background(action, "Время и скорость прочитаны из игры")

    def apply_time(self) -> None:
        parts = self.time.get().strip().split(":")
        if len(parts) != 2 or any(not part.isdecimal() or len(part) > 2 for part in parts):
            self.app.status_var.set("Введите время в формате ЧЧ:ММ")
            return
        hour, minute = map(int, parts)
        if hour > 23 or minute > 59:
            self.app.status_var.set("Введите время от 00:00 до 23:59")
            return
        self.set_time(hour, minute)

    def set_time(self, hour: int, minute: int) -> None:
        def action():
            gb.set_time(hour, minute)
            actual_hour, actual_minute = gb.get_time()
            display = f"{actual_hour:02d}:{actual_minute:02d}"
            self.app.ui_queue.put(lambda: self.time.set(display))
            return f"Время в игре: {display}"

        self.app._run_in_background(action, "")

    def apply_speed(self) -> None:
        value = self.speed.get().strip()
        if not value.isdecimal() or len(value) > 3 or not gb.MIN_SPEED <= int(value) <= gb.MAX_SPEED:
            self.app.status_var.set(f"Введите скорость от {gb.MIN_SPEED} до {gb.MAX_SPEED}%")
            return
        self.set_speed(int(value))

    def set_speed(self, percent: int) -> None:
        def action():
            gb.set_speed(percent)
            actual = gb.get_speed()
            self.app.ui_queue.put(lambda: self.speed.set(str(actual)))
            return f"Скорость игры: {actual}%"

        self.app._run_in_background(action, "")


class CheatMenuApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings = load_settings()
        self.ui_queue: queue.Queue = queue.Queue()
        self.busy = False
        self.quest_warning_shown = False
        self.items_by_id: dict[str, dict] = {}
        self.collections: dict[str, ItemTab] = {}
        self.count_after: str | None = None
        # Скрипты, из которых собран список предметов
        self.source: ScriptsSource | None = None
        # Скрипты запущенной игры по (pid, командная строка): искать их каждый раз долго
        self._running_sources: dict[tuple[int, str], ScriptsSource] = {}

        root.title(MENU_TITLE.capitalize())
        root.geometry("1060x700")
        root.minsize(860, 560)
        root.attributes("-topmost", True)

        self.search_var = tk.StringVar()
        self.show_hidden_var = tk.BooleanVar(value=False)
        self.qty_var = tk.IntVar(value=1)
        self.count_var = tk.StringVar(value="У героя: —")
        self.star_var = tk.StringVar(value="☆ В избранное")
        self.status_var = tk.StringVar(value="Загрузка...")

        hotkey = self.settings["hotkey"]
        if start_hotkey_thread(hotkey, lambda: self.ui_queue.put(self.toggle_visible)):
            self.hotkey_note = f"{hotkey} — показать/спрятать меню"
        else:
            self.hotkey_note = f"горячая клавиша {hotkey} занята другой программой"

        # Порядок важен: шапка сверху, статус и кнопки снизу, середина забирает остальное
        self._build_header()
        self._build_status()
        self._build_actions()
        self._build_main()

        self.tabs: list[ItemTab] = []
        self.pages: dict[str, ttk.Frame] = {}
        self.current_page: str | None = None
        root.after(50, self._load_items)
        root.after(100, self._drain_queue)

    # ---------- интерфейс ----------

    def _build_header(self) -> None:
        header = tk.Frame(self.root, background=C["field"])
        header.pack(fill="x", side="top")
        self.title_label = tk.Label(header, text=MENU_TITLE.capitalize(), font="MenuTitle",
                                    background=C["field"], foreground=C["gold"], padx=14, pady=8)
        self.title_label.pack(side="left")
        tk.Label(header, text=f"v{__version__}", font="MenuSmall", background=C["field"],
                 foreground=C["dim"]).pack(side="left")
        # Ссылка на страницу проекта: там новые версии и инструкция
        link = tk.Label(header, text="GitHub", font="MenuSmall", background=C["field"],
                        foreground=C["gold"], cursor="hand2", padx=14)
        link.pack(side="right")
        link.bind("<Button-1>", lambda _: webbrowser.open(REPO_URL))
        link.bind("<Enter>", lambda _: link.configure(foreground=C["gold_text"]))
        link.bind("<Leave>", lambda _: link.configure(foreground=C["gold"]))
        tk.Label(header, text=self.hotkey_note, font="MenuSmall", background=C["field"],
                 foreground=C["dim"], padx=14).pack(side="right")
        tk.Frame(self.root, height=1, background=C["frame"]).pack(fill="x", side="top")

    def _build_status(self) -> None:
        tk.Label(self.root, textvariable=self.status_var, anchor="w", font="MenuSmall",
                 background=C["field"], foreground=C["muted"], padx=14, pady=4).pack(fill="x", side="bottom")

    def _build_actions(self) -> None:
        """Общие кнопки внизу окна: работают с любой открытой страницей."""
        bar = tk.Frame(self.root, background=C["panel"], padx=10, pady=8)
        bar.pack(fill="x", side="bottom")
        tk.Frame(self.root, height=1, background=C["line"]).pack(fill="x", side="bottom")
        buttons = [
            ("Бессмертие вкл/выкл", self.toggle_godmode),
            ("Вылечить", self.heal),
            ("Marvin вкл/выкл", self.toggle_marvin),
        ]
        for text, cmd in buttons:
            ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=(0, 6))

    def _build_main(self) -> None:
        main = tk.Frame(self.root, background=C["bg"])
        main.pack(fill="both", expand=True)
        self.sidebar = theme.CategoryList(main, self.show_page)
        self.sidebar.frame.pack(side="left", fill="y")
        tk.Frame(main, width=1, background=C["line"]).pack(side="left", fill="y")

        right = ttk.Frame(main, padding=12)
        right.pack(side="left", fill="both", expand=True)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)

        # Поиск и панель действий показываем только в списках предметов.
        self.search_bar = ttk.Frame(right)
        self.search_bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(self.search_bar, text="Поиск").pack(side="left")
        ttk.Entry(self.search_bar, textvariable=self.search_var, width=32).pack(side="left", padx=8)
        self.search_var.trace_add("write", lambda *_: self.refresh_tabs())
        ttk.Checkbutton(
            self.search_bar, text="показывать скрытые (служебные и без перевода)",
            variable=self.show_hidden_var, command=self.refresh_tabs,
        ).pack(side="left", padx=10)

        self.page_holder = ttk.Frame(right)
        self.page_holder.grid(row=1, column=0, sticky="nsew")

        self.give_panel = ttk.Frame(right)
        self.give_panel.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        self.details = tk.Text(self.give_panel, height=5, wrap="word", state="disabled")
        theme.style_text(self.details)
        self.details.tag_configure("quest", foreground=C["quest"])

        give = ttk.Frame(self.give_panel)
        give.pack(side="right", padx=(12, 0), anchor="n")
        ttk.Label(give, text="Количество", style="Muted.TLabel").pack(anchor="w")
        ttk.Spinbox(give, from_=1, to=MAX_QUANTITY, textvariable=self.qty_var,
                    width=8).pack(fill="x", pady=(2, 6))
        actions = ttk.Frame(give)
        actions.pack(fill="x")
        ttk.Button(actions, text="Выдать", command=self.give_selected, style="Accent.TButton").pack(side="left")
        ttk.Button(actions, text="Убрать", command=self.remove_selected).pack(side="left", padx=(6, 0))
        ttk.Label(give, textvariable=self.count_var, style="Muted.TLabel").pack(anchor="w", pady=(5, 0))
        ttk.Button(give, textvariable=self.star_var, command=self.toggle_favorite).pack(fill="x", pady=(4, 0))
        ttk.Button(give, text=f"+{GOLD_AMOUNT} золота", command=self.give_gold).pack(fill="x", pady=(4, 0))
        # Описание пакуем после кнопок: при нехватке места сжимается оно, а не кнопки
        self.details.pack(side="left", fill="both", expand=True)

    def show_page(self, key: str) -> None:
        """Открыть страницу из левого списка: героя или раздел предметов."""
        if key not in self.pages or key == self.current_page:
            return
        if self.current_page:
            self.pages[self.current_page].pack_forget()
        self.current_page = key
        self.pages[key].pack(fill="both", expand=True)
        self.sidebar.select(key)
        if key in (HERO_PAGE, WORLD_PAGE):
            self.search_bar.grid_remove()
            self.give_panel.grid_remove()
            (self.hero_tab if key == HERO_PAGE else self.world_tab).load()
        else:
            self.search_bar.grid()
            self.give_panel.grid()
            self.show_details(self.selected_item())

    def _load_items(self) -> None:
        OLD_ITEMS_CACHE.unlink(missing_ok=True)
        try:
            source = self._resolve_source()
        except (OSError, ValueError, gb.BridgeError) as exc:
            log.exception("Не удалось найти скрипты игры")
            messagebox.showerror("Ошибка", f"Не удалось найти скрипты игры:\n{exc}")
            self.status_var.set("Ошибка: не найдены скрипты игры")
            return
        if source is None:
            self.status_var.set("Папка игры не выбрана")
            return
        self.load_source(source)

    def load_source(self, source: ScriptsSource) -> None:
        """Список предметов из скриптов source. Вызывается и при смене мода в запущенной игре."""
        from .items_extract import load_or_build

        def progress(message: str) -> None:
            self.status_var.set(message)
            self.root.update_idletasks()

        try:
            items = load_or_build(source, ITEMS_CACHE_DIR, log=progress)
        except Exception as exc:  # показываем человеку, а не падаем молча
            log.exception("Не удалось разобрать предметы: %s", source.file)
            messagebox.showerror("Ошибка", f"Не удалось прочитать предметы из игры:\n{exc}")
            self.status_var.set("Ошибка разбора предметов")
            return

        previous = self.source
        self.source = source
        log.info("Скрипты: %s (%s, мод %s)", source.file, source.profile, source.mod_ini or "нет")
        self.settings.update(game_dir=str(source.game_dir), game_mod=source.mod_ini or "")
        try:
            save_settings(self.settings)
        except OSError:
            log.exception("Не удалось сохранить настройки")
        title = f"{source.title} — {MENU_TITLE}"
        self.root.title(title)
        self.title_label.configure(text=title)

        self.items_by_id = {i["id"]: i for i in items}
        if previous is None:
            self._build_pages(items)
        else:
            for tab in self.tabs:
                tab.set_items([i for i in items if i["tab"] == tab.tab_key])
            for key, tab in self.collections.items():
                tab.set_items([self.items_by_id[item] for item in self.collection_ids(key)])
            if previous.profile != source.profile:
                self._rebuild_hero_tab()
        self.refresh_tabs()
        if previous is not None and self.current_tab() is not None:
            self.show_details(self.selected_item())
        visible = sum(1 for i in items if not i["hidden"])
        self.status_var.set(f"{source.title}: предметов {visible}. {self.hotkey_note}")

    def _build_pages(self, items: list[dict]) -> None:
        self.hero_tab = HeroTab(self.page_holder, self, self.source.profile)
        self.pages[HERO_PAGE] = self.hero_tab.frame
        self.sidebar.add(HERO_PAGE, "Герой")
        self.world_tab = WorldTab(self.page_holder, self)
        self.pages[WORLD_PAGE] = self.world_tab.frame
        self.sidebar.add(WORLD_PAGE, "Мир")
        for key, title in ITEM_COLLECTIONS:
            ids = self.collection_ids(key)
            tab = ItemTab(self.page_holder, self, key, [self.items_by_id[item] for item in ids])
            self.pages[key] = tab.frame
            self.collections[key] = tab
            self.sidebar.add(key, title)
        self.sidebar.add_separator()
        for key, title in TABS:
            tab_items = [i for i in items if i["tab"] == key]
            tab = ItemTab(self.page_holder, self, key, tab_items)
            self.pages[key] = tab.frame
            self.sidebar.add(key, title, color=C["quest"] if key == "quest" else None)
            self.tabs.append(tab)
        # Герой стоит первым, но открываем список предметов
        self.show_page(self.tabs[0].tab_key)

    def _rebuild_hero_tab(self) -> None:
        """У другой игры другие ремёсла: вкладку «Герой» собираем заново."""
        old = self.hero_tab
        self.hero_tab = HeroTab(self.page_holder, self, self.source.profile)
        self.pages[HERO_PAGE] = self.hero_tab.frame
        if self.current_page == HERO_PAGE:
            old.frame.pack_forget()
            self.hero_tab.frame.pack(fill="both", expand=True)
            self.hero_tab.load()
        old.frame.destroy()

    def _resolve_source(self) -> ScriptsSource | None:
        """Скрипты для списка предметов: запущенной игры, прошлого запуска или найденного Архолоса."""
        running = self.running_source()
        if running is not None:
            return running
        saved = Path(self.settings.get("game_dir") or ".")
        if self.settings.get("game_dir") and is_game_dir(saved):
            mod = self.settings.get("game_mod") or None
            if mod and not (saved / "System" / mod).is_file():
                mod = None
            return find_scripts(saved, mod)
        found = find_game_dir()
        if found is None:
            messagebox.showinfo(
                "Папка игры",
                "Не удалось найти игру. Укажите папку, в которую установлен Архолос или Готика 2: "
                "в ней лежат папки System и Data.\n\n"
                "Если играете в мод через стартер, лучше сначала запустить игру: меню само узнает, какой мод выбран.",
            )
            chosen = filedialog.askdirectory(title="Папка игры")
            if not chosen or not is_game_dir(Path(chosen)):
                return None
            found = Path(chosen)
        return find_scripts(found, None)

    def running_source(self) -> ScriptsSource | None:
        """Скрипты запущенной игры. None — игра не запущена. Можно звать из любого потока."""
        running = find_running_game()
        if running is None:
            if game_window.find_game_window() is not None:
                raise gb.BridgeError("Не удалось узнать, какую игру или мод загрузила игра")
            return None
        key = (running.pid, running.command_line)
        if key not in self._running_sources:
            log.info("Запущенная игра: %s, командная строка: %s", running.game_dir, running.command_line)
            self._running_sources[key] = find_scripts(running.game_dir, running.mod_ini)
        return self._running_sources[key]

    def _follow_running_game(self) -> None:
        """Меню открыли поверх игры: если в ней другой мод, сразу перестраиваем список предметов."""
        try:
            current = self.running_source()
        except (gb.BridgeError, OSError) as exc:
            log.warning("Не удалось узнать скрипты запущенной игры: %s", exc)
            return
        if current is not None and (self.source is None or current.file != self.source.file):
            self.load_source(current)

    def check_scripts(self) -> None:
        """Перед командами с номерами предметов и ремёслами: список собран из тех же скриптов, что у игры.

        Иначе номер предмета из одного мода выдаст в другом совсем не тот предмет.
        """
        current = self.running_source()
        if current is None or self.source is None or current.file == self.source.file:
            return
        self.ui_queue.put(lambda: self.load_source(current))
        raise gb.BridgeError(f"запущена другая игра или мод ({current.title}). "
                             "Обновляю список предметов, повторите действие")

    def refresh_tabs(self) -> None:
        for tab in (*self.tabs, *self.collections.values()):
            self.sidebar.set_count(tab.tab_key, tab.refresh())

    def current_tab(self) -> ItemTab | None:
        """Список предметов на открытой странице."""
        return self.collections.get(self.current_page) or next(
            (tab for tab in self.tabs if tab.tab_key == self.current_page), None,
        )

    def selected_item(self) -> dict | None:
        tab = self.current_tab()
        return tab.selected() if tab else None

    def item_selection_changed(self, tab: ItemTab) -> None:
        if tab.tab_key == self.current_page:
            self.show_details(tab.selected())

    def collection_ids(self, key: str) -> list[str]:
        ids = self.settings.get(key, [])
        if not isinstance(ids, list):
            return []
        return list(dict.fromkeys(item for item in ids if isinstance(item, str) and item in self.items_by_id))

    def save_collection(self, key: str, ids: list[str]) -> bool:
        settings = {**self.settings, key: ids}
        try:
            save_settings(settings)
        except OSError:
            log.exception("Не удалось сохранить раздел: %s", key)
            return False
        self.settings = settings
        tab = self.collections[key]
        tab.set_items([self.items_by_id[item] for item in ids])
        self.sidebar.set_count(key, tab.refresh())
        return True

    def toggle_favorite(self) -> None:
        item = self.selected_item()
        if item is None:
            self.status_var.set("Сначала выберите предмет в списке")
            return
        ids = self.collection_ids(FAVORITES_PAGE)
        added = item["id"] not in ids
        if added:
            ids.append(item["id"])
        else:
            ids.remove(item["id"])
        if not self.save_collection(FAVORITES_PAGE, ids):
            self.status_var.set("Не удалось сохранить избранное")
            return
        self.show_details(self.selected_item())
        self.status_var.set("Добавлено в избранное" if added else "Убрано из избранного")

    def remember_item(self, item_id: str) -> None:
        ids = [item_id, *(key for key in self.collection_ids(RECENT_PAGE) if key != item_id)]
        if not self.save_collection(RECENT_PAGE, ids[:RECENT_LIMIT]):
            self.root.after_idle(
                lambda: self.status_var.set("Действие выполнено. Не удалось сохранить последние предметы."),
            )

    def show_details(self, item: dict | None) -> None:
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        if item:
            self.details.insert("end", f"{item['name']}   [{item['id']}]\n")
            if item["quest"]:
                self.details.insert("end", "Квестовый предмет: выдача может сломать сюжет.\n", "quest")
            lines = [f"{text} {count}" if count else text for text, count in item["texts"]]
            self.details.insert("end", "\n".join(lines))
        self.details.configure(state="disabled")
        self.star_var.set("★ Убрать из избранного" if item and item["id"] in self.collection_ids(FAVORITES_PAGE)
                          else "☆ В избранное")
        self.schedule_item_count(item)

    def schedule_item_count(self, item: dict | None) -> None:
        if self.count_after is not None:
            self.root.after_cancel(self.count_after)
            self.count_after = None
        self.count_var.set("У героя: —")
        if item is not None:
            self.count_after = self.root.after(150, self.read_item_count, item)

    def read_item_count(self, item: dict) -> None:
        self.count_after = None
        if self.selected_item() != item:
            return
        if self.busy:
            self.count_after = self.root.after(150, self.read_item_count, item)
            return

        def action():
            try:
                self.check_scripts()
                count = gb.count_item(item["index"])
            except (gb.BridgeError, game_window.GameNotFound):
                return
            self.ui_queue.put(lambda: self.show_item_count(item, count))

        self._run_in_background(action, None)

    def show_item_count(self, item: dict, count: int) -> None:
        if self.selected_item() == item:
            self.count_var.set(f"У героя: {count}")

    def _menu_hwnd(self) -> int:
        return game_window.root_window(self.root.winfo_id())

    def toggle_visible(self) -> None:
        """Горячая клавиша: меню не в фокусе — показать поверх игры, в фокусе — спрятать."""
        game_hwnd = game_window.find_game_window()
        foreground = game_window.user32.GetForegroundWindow()
        menu_active = (
            self.root.state() != "withdrawn"
            and foreground
            and game_window.root_window(foreground) == self._menu_hwnd()
        )
        log.info("F6: меню %s, окно игры %s", "активно" if menu_active else "неактивно",
                 game_window.describe_window(game_hwnd) if game_hwnd else "не найдено")
        if menu_active:
            self.root.withdraw()
            if game_hwnd:
                game_window.focus_window(game_hwnd)
            return
        self.root.deiconify()
        self.root.attributes("-topmost", True)
        self.root.lift()
        if not game_window.focus_window(self._menu_hwnd()):
            log.warning("Windows не дал перевести фокус на меню")
        self.root.focus_force()
        if game_hwnd:
            self._follow_running_game()
        if game_hwnd and not self.busy and self.current_page == HERO_PAGE:
            self.hero_tab.refresh_on_show()
        elif game_hwnd and self.current_tab() is not None:
            self.schedule_item_count(self.selected_item())

    # ---------- действия ----------

    def _drain_queue(self) -> None:
        while True:
            try:
                fn = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            fn()
        self.root.after(100, self._drain_queue)

    def _run_in_background(self, action, done_message: str | None) -> None:
        """Команда игре через DLL в отдельном потоке. Если action вернёт строку, она заменит done_message."""
        if self.busy:
            self.status_var.set("Подождите, предыдущая команда ещё выполняется")
            return
        self.busy = True
        if done_message is not None:
            self.status_var.set("Передаю в игру...")

        def worker():
            try:
                result = action()
                msg = result if isinstance(result, str) else done_message
            except game_window.GameNotFound as exc:
                msg = str(exc)
            except game_bridge.UnsupportedGame as exc:
                msg = str(exc)
            except game_bridge.BridgeError as exc:
                log.warning("Игра не выполнила команду: %s", exc)
                msg = f"Не получилось: {exc}"
            except Exception as exc:
                log.exception("Ошибка при отправке команды")
                msg = f"Ошибка: {exc}"
            if msg is not None:
                log.info("Действие: %s", msg)

            def finish():
                self.busy = False
                if msg is not None:
                    self.status_var.set(msg)
            self.ui_queue.put(finish)

        threading.Thread(target=worker, daemon=True).start()

    def toggle_marvin(self) -> None:
        def action():
            enabled = not game_bridge.get_marvin()
            game_bridge.set_marvin(enabled)
            return "Marvin включён" if enabled else "Marvin выключен"

        self._run_in_background(action, "")

    def toggle_godmode(self) -> None:
        def action():
            enabled = not game_bridge.get_godmode()
            game_bridge.set_godmode(enabled)
            return "Бессмертие включено" if enabled else "Бессмертие выключено"

        self._run_in_background(action, "")

    def heal(self) -> None:
        self._run_in_background(game_bridge.heal, "Герой вылечен: здоровье и мана полные")

    def give_item(self, item: dict, qty: int) -> None:
        """Предмет сразу в инвентарь героя, через DLL в игре."""
        def action():
            self.check_scripts()
            gb.give_item(item["index"], qty)
            self.ui_queue.put(lambda: self.item_changed(item))

        self._run_in_background(action, f"Выдано: {item['name']} × {qty}")

    def item_changed(self, item: dict) -> None:
        self.remember_item(item["id"])
        if self.selected_item() == item:
            self.schedule_item_count(item)

    def remove_selected(self) -> None:
        item = self.selected_item()
        if item is None:
            self.status_var.set("Сначала выберите предмет в списке")
            return
        quantity = self.item_quantity()

        def action():
            self.check_scripts()
            removed = gb.remove_item(item["index"], quantity)
            if not removed:
                return f"У героя нет предмета «{item['name']}»"
            self.ui_queue.put(lambda: self.item_changed(item))
            return f"Убрано: {item['name']} × {removed}"

        self._run_in_background(action, "")

    def give_gold(self) -> None:
        gold = self.items_by_id.get(GOLD_ID)
        if gold is None:
            self.status_var.set("Золото не найдено в списке предметов")
            return
        self.give_item(gold, GOLD_AMOUNT)

    def give_selected(self) -> None:
        item = self.selected_item()
        if item is None:
            self.status_var.set("Сначала выберите предмет в списке")
            return
        if item["quest"] and not self.quest_warning_shown:
            if not messagebox.askyesno(
                "Квестовый предмет",
                "Это квестовый предмет. Если взять его раньше времени, квест может сломаться.\n\nВыдать всё равно?",
            ):
                return
            self.quest_warning_shown = True
        self.give_item(item, self.item_quantity())

    def item_quantity(self) -> int:
        try:
            return max(1, min(int(self.qty_var.get()), MAX_QUANTITY))
        except (tk.TclError, ValueError):
            return 1


def migrate_old_data_dir() -> str | None:
    """Переносит данные версии 1.x из папки ArcholosMenu. Возвращает текст для журнала."""
    if not getattr(sys, "frozen", False) or DATA_DIR.exists() or not OLD_DATA_DIR.is_dir():
        return None
    try:
        OLD_DATA_DIR.rename(DATA_DIR)
    except OSError as error:
        return f"Не удалось перенести {OLD_DATA_DIR} в {DATA_DIR}: {error}"
    return f"Перенёс данные из {OLD_DATA_DIR} в {DATA_DIR}"


def main() -> None:
    migrated = migrate_old_data_dir()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=LOG_FILE, encoding="utf-8", level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if migrated:
        log.info(migrated)
    # Два меню сразу ловят F6 оба и дерутся за фокус. Заголовок ищем по окончанию:
    # так находится и меню версии 1.x, где тот же заголовок
    running = game_window.find_window_by_title(TK_WINDOW_CLASS, MENU_TITLE)
    if running is not None:
        log.info("Меню уже запущено, второе не открываю")
        if game_window.user32.IsWindowVisible(running):
            game_window.focus_window(running)
        else:
            # Спрятанное по F6 окно чужой процесс показать не может: tkinter об этом не узнает
            ctypes.windll.user32.MessageBoxW(
                None, "Меню уже запущено. Нажмите F6, чтобы показать его.", "Чит-меню", MB_ICONINFORMATION,
            )
        return
    log.info("Меню запущено")
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    root = tk.Tk()
    if ICON_FILE.exists():
        # default= ставит значок и всем дочерним окнам (диалоги, сообщения)
        root.iconbitmap(default=str(ICON_FILE))
    else:
        log.warning("Нет файла значка: %s", ICON_FILE)
    theme.apply_theme(root)
    CheatMenuApp(root)
    root.mainloop()
