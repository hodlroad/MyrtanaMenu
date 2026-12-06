"""Разбор предметов из скриптов игры (GOTHIC.DAT) в список для меню.

Скрипты лежат в Data/KM_Scripts<язык>.mod. Каждый предмет там описан
как instance класса C_ITEM. Мы выполняем эти описания через ZenKit,
как это делает сама игра, и забираем название, категорию и характеристики.
"""

import json
import time
from pathlib import Path

from .zk_compat import zenkit
from zenkit import DaedalusDataType, DaedalusInstanceType, DaedalusVm, Vfs
from zenkit.daedalus.item import ItemInstanceConditionSlot, ItemInstanceTextSlot
from zenkit.daedalus.npc import DamageType

# Версия формата кэша: поменяй, если меняется состав полей
CACHE_VERSION = 5

# Основные категории предмета (main_flag), как в скриптах Готики 2
KAT_NONE = 1
KAT_MELEE = 2
KAT_RANGED = 4
KAT_AMMO = 8
KAT_ARMOR = 16
KAT_FOOD = 32
KAT_DOCS = 64
KAT_POTION = 128
KAT_LIGHT = 256
KAT_RUNE = 512
KAT_MAGIC = 1 << 31

# Дополнительные флаги (flags)
FLAG_DAGGER = 1 << 13
FLAG_SWORD = 1 << 14
FLAG_AXE = 1 << 15
FLAG_2H_SWORD = 1 << 16
FLAG_2H_AXE = 1 << 17
FLAG_BOW = 1 << 19
FLAG_CROSSBOW = 1 << 20
FLAG_RING = 1 << 11
FLAG_AMULET = 1 << 22
FLAG_BELT = 1 << 24
FLAG_MISSION = 1 << 12

ATTRIBUTE_NAMES = {
    0: "Здоровье",
    1: "Макс. здоровье",
    2: "Мана",
    3: "Макс. мана",
    4: "Сила",
    5: "Ловкость",
}

PROTECTION_TYPES = {
    "edge": DamageType.EDGE,
    "blunt": DamageType.BLUNT,
    "point": DamageType.POINT,
    "fire": DamageType.FIRE,
    "magic": DamageType.MAGIC,
}

DAMAGE_TYPE_NAMES = [
    (DamageType.EDGE, "режущий"),
    (DamageType.BLUNT, "дробящий"),
    (DamageType.POINT, "колющий"),
    (DamageType.FIRE, "огонь"),
    (DamageType.MAGIC, "магия"),
]

def _has_cyrillic(text: str) -> bool:
    return any("а" <= ch.lower() <= "я" or ch in "ёЁ" for ch in text)


def _find_scripts_mod(game_dir: Path) -> Path:
    """Архив со скриптами. Если языков несколько, берём самый свежий."""
    candidates = sorted(
        (game_dir / "Data").glob("KM_Scripts*.mod"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for mod in candidates:
        vfs = Vfs()
        vfs.mount_disk(str(mod))
        if vfs.find("GOTHIC.DAT") is not None:
            return mod
    raise FileNotFoundError("В папке игры не нашёлся архив со скриптами (GOTHIC.DAT)")


def source_signature(game_dir: Path) -> dict:
    """Отпечаток файлов игры: по нему понимаем, что игра обновилась."""
    mod = _find_scripts_mod(game_dir)
    st = mod.stat()
    return {"file": mod.name, "size": st.st_size, "mtime": int(st.st_mtime)}


def _category(main_flag: int, flags: int, symbol: str) -> tuple[str, str]:
    """Вкладка меню и подтип предмета."""
    if flags & FLAG_MISSION:
        return "quest", ""
    if main_flag == KAT_MELEE:
        if flags & (FLAG_2H_SWORD | FLAG_2H_AXE):
            return "melee2h", "топор" if flags & FLAG_2H_AXE else "меч"
        if flags & FLAG_DAGGER:
            return "melee1h", "кинжал"
        return "melee1h", "топор/дубина" if flags & FLAG_AXE else "меч"
    if main_flag == KAT_RANGED:
        return "ranged", "арбалет" if flags & FLAG_CROSSBOW else "лук"
    if main_flag == KAT_AMMO:
        return "ranged", "боеприпасы"
    if main_flag == KAT_ARMOR:
        return "armor", ""
    if main_flag == KAT_FOOD:
        return "food", "растение" if symbol.startswith("ITPL_") else "еда"
    if main_flag == KAT_POTION:
        return "potions", ""
    if main_flag == KAT_RUNE:
        return "magic", "свиток" if symbol.startswith("ITSC_") else "руна"
    if main_flag == KAT_MAGIC:
        if flags & FLAG_RING:
            return "jewelry", "кольцо"
        if flags & FLAG_AMULET:
            return "jewelry", "амулет"
        if flags & FLAG_BELT:
            return "jewelry", "пояс"
        return "jewelry", ""
    if main_flag == KAT_DOCS:
        return "docs", "рецепт/чертёж" if symbol.startswith("ITRE_") else ""
    return "misc", ""


def _weapon_subtype_by_id(symbol: str, fallback: str) -> str:
    """Флаги не отличают копьё от меча, а ID отличает."""
    for marker, name in (("SPEAR", "копьё"), ("HAMMER", "молот"), ("STAFF", "посох"), ("AXE", "топор")):
        if marker in symbol:
            return name
    return fallback


def _text(value) -> str:
    """ZenKit местами отдаёт строку не как str, а как свою обёртку."""
    return value if isinstance(value, str) else value.value


def _item_record(symbol: str, index: int, it) -> dict:
    main_flag = it.main_flag & 0xFFFFFFFF
    flags = it.flags & 0xFFFFFFFF
    tab, subtype = _category(main_flag, flags, symbol)
    if tab in ("melee1h", "melee2h"):
        subtype = _weapon_subtype_by_id(symbol, subtype)

    requirements = []
    for slot in ItemInstanceConditionSlot:
        atr = it.get_cond_atr(slot)
        val = it.get_cond_value(slot)
        if val:
            requirements.append([ATTRIBUTE_NAMES.get(atr, f"атрибут {atr}"), val])

    protection = {key: it.get_protection(dt) for key, dt in PROTECTION_TYPES.items()}

    damage_types = [name for dt, name in DAMAGE_TYPE_NAMES if it.damage_type & (1 << int(dt))]

    # Строки, которые игра показывает в описании предмета в инвентаре
    texts = []
    for slot in ItemInstanceTextSlot:
        text = _text(it.get_text(slot)).strip()
        if text:
            count = it.get_count(slot)
            texts.append([text, count])

    name = it.name.strip() or it.description.strip()
    hidden_reason = ""
    if not name:
        hidden_reason = "без названия"
    elif symbol.startswith("ITFS_"):
        # Реквизит для анимаций и сценок: бочки, бумаги и т.п. с уроном 9999999
        hidden_reason = "служебный"
    elif not _has_cyrillic(name):
        # В русской версии всё нужное переведено, латиница = вырезанный или тестовый контент
        hidden_reason = "не переведён"

    # У части предметов цена есть только в строке описания «Цена:»
    value = it.value
    for text, count in texts:
        if text.startswith("Цена") and count:
            value = max(value, count)

    return {
        "id": symbol,
        # Номер instance в GOTHIC.DAT: по нему движок создаёт предмет
        "index": index,
        "name": name,
        "tab": tab,
        "subtype": subtype,
        "quest": bool(flags & FLAG_MISSION),
        "damage": it.damage_total,
        "damage_types": damage_types,
        "protection": protection,
        "requirements": requirements,
        "value": value,
        "range": it.range,
        "texts": texts,
        "hidden": hidden_reason,
    }


def extract_items(game_dir: Path) -> list[dict]:
    mod = _find_scripts_mod(game_dir)
    vfs = Vfs()
    vfs.mount_disk(str(mod))
    vm = DaedalusVm.load(vfs.find("GOTHIC.DAT"))
    # Внешние функции движка нам не нужны: просто пропускаем их вызовы
    vm.register_external_default(lambda _sym: None)

    by_index = {s.index: s for s in vm.symbols}

    def root_class(sym) -> str | None:
        for _ in range(10):
            if sym is None:
                return None
            if sym.type == DaedalusDataType.CLASS:
                return sym.name
            sym = by_index.get(sym.parent)
        return None

    items = []
    for sym in vm.symbols:
        if (
            sym.type != DaedalusDataType.INSTANCE
            or sym.is_member
            or not sym.is_const
            or sym.address <= 0
            or "." in sym.name  # локальные переменные функций
        ):
            continue
        if root_class(sym) != "C_ITEM":
            continue
        try:
            it = vm.init_instance(sym, DaedalusInstanceType.ITEM)
        except Exception:
            # Служебные «группы» предметов движок не создаёт как обычные вещи
            continue
        items.append(_item_record(sym.name, sym.index, it))
    return items


def load_or_build(game_dir: Path, cache_file: Path, log=print) -> list[dict]:
    """Готовый список из кэша или новый разбор, если игра обновилась."""
    signature = source_signature(game_dir)
    if cache_file.exists():
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            if data.get("version") == CACHE_VERSION and data.get("source") == signature:
                return data["items"]
        except (OSError, ValueError, KeyError):
            log("Кэш предметов повреждён, собираю заново")

    log("Разбираю предметы из файлов игры...")
    started = time.time()
    items = extract_items(game_dir)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(
        json.dumps({"version": CACHE_VERSION, "source": signature, "items": items}, ensure_ascii=False),
        encoding="utf-8",
    )
    log(f"Готово: {len(items)} предметов за {time.time() - started:.1f} с")
    return items
