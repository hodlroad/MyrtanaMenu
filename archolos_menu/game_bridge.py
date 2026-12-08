"""Связь с игрой через нашу DLL (native/archolos_hook.dll).

DLL подгружаем в запущенный Gothic2.exe. Дальше общаемся с ней
сообщениями окна игры: игра обрабатывает их в своём главном потоке,
и DLL оттуда вызывает функции движка. Клавиатура не участвует.

Игра 32-битная, а Python 64-битный, поэтому адрес LoadLibraryW
считаем сами по 32-битному kernel32 игры.
"""

import ctypes
import hashlib
import logging
import struct
from ctypes import wintypes
from pathlib import Path

from .game_mods import PROFILE_ARCHOLOS, PROFILE_GOTHIC2
from .game_window import GameNotFound, find_game_window, game_exe_path

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)

DLL_PATH = Path(__file__).resolve().parent.parent / "native" / "archolos_hook.dll"

# SHA-256 файлов Gothic2.exe, на которых проверены адреса движка в DLL.
# В другом exe адреса могут отличаться, и игра вылетит, поэтому DLL туда не грузим.
# Этот же exe стоит у Архолоса из Steam и в сборках Готики 2 с Union.
KNOWN_GAME_EXE = {
    "0655b4811e008a353ce372fde463ef00b6101f3e89be850e2f14980140447c7f": "Gothic II 2.6 (fix)",
}
UNSUPPORTED_GAME_TEXT = (
    "Эта версия игры не проверена. Меню проверено на Gothic II 2.6 fix (Архолос из Steam и Готика 2). "
    "Чтобы игра не вылетела, кнопки, которые меняют игру, отключены. Список предметов работает."
)

# Совпадает с native/archolos_hook.c
BRIDGE_VERSION = 7
PING_BASE = 0x4D454E00  # «MEN» + версия в младшем байте (у первой DLL там «U»)

CMD_HERO_IN_WORLD = 1
CMD_GIVE_ITEM = 2
CMD_GET_ATTRIBUTE = 3
CMD_SET_ATTRIBUTE = 4
CMD_GET_HITCHANCE = 5
CMD_SET_HITCHANCE = 6
CMD_GET_TALENT_SKILL = 7
CMD_SET_TALENT_SKILL = 8
CMD_GET_LEARN_POINTS = 9
CMD_SET_LEARN_POINTS = 10
CMD_GET_LEVEL = 11
CMD_GET_GODMODE = 12
CMD_SET_GODMODE = 13
CMD_HEAL = 14
CMD_GET_CRAFT_LEARNED = 15
CMD_LEARN_CRAFT = 16
CMD_ADD_XP = 17
CMD_GET_TIME = 18
CMD_SET_TIME = 19
CMD_GET_SPEED = 20
CMD_SET_SPEED = 21
CMD_GET_ITEM_COUNT = 22
CMD_REMOVE_ITEM = 23
CMD_GET_EXTRACTION = 24
CMD_SET_EXTRACTION = 25
CMD_GET_MARVIN = 26
CMD_SET_MARVIN = 27

# Профили игр: номер уходит в DLL вместе с номером ремесла.
# Номера ремёсел соответствуют таблицам archolos_crafts и gothic2_crafts в DLL.
PROFILE_IDS = {PROFILE_ARCHOLOS: 0, PROFILE_GOTHIC2: 1}
CRAFTS = {
    PROFILE_ARCHOLOS: (
        (0, "Алхимия"),
        (1, "Кузнечное дело"),
        (2, "Трофеи"),
        (3, "Магия рун"),
        (4, "Свитки"),
        (5, "Готовка"),
        (6, "Поиск огоньком"),
        (7, "Лучное дело"),
    ),
    PROFILE_GOTHIC2: (
        (0, "Алхимия"),
        (1, "Кузнечное дело"),
        (2, "Трофеи"),
        (3, "Руны"),
        (4, "Поиск огоньком"),
        (5, "Язык зодчих"),
    ),
}
# В Архолосе руны не создаются: ремесло «Магия рун» — это IV круг магии
MAGIC_CIRCLE_CRAFT = {PROFILE_ARCHOLOS: 3}
MAX_AMOUNT = 100_000
MIN_SPEED = 50
MAX_SPEED = 300

RESULT_OK = 1
RESULT_ERRORS = {
    0x80000001: "Герой ещё не в мире: загрузите сохранение",
    0x80000002: "Игра отклонила значение (вне допустимых пределов)",
    0x80000003: "DLL не знает эту команду",
    0x80000004: "Не удалось проверить навык или рецепты в этой версии игры",
    0x80000005: "Не удалось прочитать или изменить данные скриптов игры",
    0x80000006: "Игровой мир ещё не готов",
    0x80000007: "Игра не подтвердила удаление предмета",
}

# Номера из скриптов игры (ATR_*, NPC_TALENT_*)
ATR_HITPOINTS = 0
ATR_HITPOINTS_MAX = 1
ATR_MANA = 2
ATR_MANA_MAX = 3
ATR_STRENGTH = 4
ATR_DEXTERITY = 5
TALENT_1H = 1
TALENT_2H = 2
TALENT_BOW = 3
TALENT_CROSSBOW = 4
TALENT_PICKLOCK = 5
TALENT_MAGE = 7
TALENT_SNEAK = 8
TALENT_ACROBAT = 11
TALENT_PICKPOCKET = 12

PROCESS_ACCESS = 0x0002 | 0x0008 | 0x0010 | 0x0020 | 0x0400  # create thread, vm op/read/write, query info
MEM_COMMIT_RESERVE = 0x1000 | 0x2000
MEM_RELEASE = 0x8000
PAGE_READWRITE = 0x04
LIST_MODULES_32BIT = 0x01
SMTO_ABORTIFHUNG = 0x0002
WAIT_TIMEOUT_MS = 5000

kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.VirtualAllocEx.argtypes = (wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD)
kernel32.VirtualAllocEx.restype = ctypes.c_void_p
kernel32.VirtualFreeEx.argtypes = (wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD)
kernel32.WriteProcessMemory.argtypes = (wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                        ctypes.POINTER(ctypes.c_size_t))
kernel32.CreateRemoteThread.argtypes = (wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
                                        ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p)
kernel32.CreateRemoteThread.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
psapi.EnumProcessModulesEx.argtypes = (wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p), wintypes.DWORD,
                                       ctypes.POINTER(wintypes.DWORD), wintypes.DWORD)
psapi.GetModuleFileNameExW.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.LPWSTR, wintypes.DWORD)
user32.SendMessageTimeoutW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                       wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t))
user32.SendMessageTimeoutW.restype = ctypes.c_size_t
user32.RegisterWindowMessageW.restype = wintypes.UINT


class BridgeError(Exception):
    pass


class UnsupportedGame(BridgeError):
    """Gothic2.exe не из списка проверенных: DLL в такую игру не грузим."""


# Результат проверки exe: (путь, размер, время изменения) -> подходит ли
_exe_checked: dict[tuple, bool] = {}


def _check_game_exe(hwnd: int) -> None:
    exe = game_exe_path(hwnd)
    if exe is None:
        raise BridgeError("Не удалось узнать, где лежит запущенная игра")
    st = exe.stat()
    key = (str(exe), st.st_size, st.st_mtime_ns)
    if key not in _exe_checked:
        digest = hashlib.sha256(exe.read_bytes()).hexdigest()
        _exe_checked[key] = digest in KNOWN_GAME_EXE
        log.info("Gothic2.exe %s: %s", digest, KNOWN_GAME_EXE.get(digest, "не проверенная версия"))
    if not _exe_checked[key]:
        raise UnsupportedGame(UNSUPPORTED_GAME_TEXT)


MSG_PING = user32.RegisterWindowMessageW("ArcholosMenu.Ping")
MSG_COMMAND = user32.RegisterWindowMessageW("ArcholosMenu.Command")


def _send(hwnd: int, msg: int, wparam: int = 0, lparam: int = 0, timeout_ms: int = 3000) -> int | None:
    """Сообщение окну игры. None — игра не ответила (зависла или занята)."""
    result = ctypes.c_size_t()
    if not user32.SendMessageTimeoutW(hwnd, msg, wparam, lparam, SMTO_ABORTIFHUNG, timeout_ms, ctypes.byref(result)):
        return None
    return result.value


def _export_rva(dll_file: str, name: bytes) -> int:
    """Смещение экспортируемой функции внутри DLL (разбор PE-файла)."""
    data = Path(dll_file).read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    num_sections = struct.unpack_from("<H", data, pe + 6)[0]
    opt_size = struct.unpack_from("<H", data, pe + 20)[0]
    opt = pe + 24
    export_rva, export_size = struct.unpack_from("<II", data, opt + 96)  # 32-битный PE: каталоги с 96
    sections = [struct.unpack_from("<IIII", data, opt + opt_size + 40 * i + 8) for i in range(num_sections)]

    def offset(rva: int) -> int:
        for vsize, va, raw_size, raw in sections:
            if va <= rva < va + max(vsize, raw_size):
                return rva - va + raw
        raise BridgeError(f"Адрес {rva:#x} вне секций {dll_file}")

    exp = offset(export_rva)
    count, funcs, names, ordinals = struct.unpack_from("<IIII", data, exp + 24)
    for i in range(count):
        name_off = offset(struct.unpack_from("<I", data, offset(names) + 4 * i)[0])
        if data[name_off:name_off + len(name) + 1] == name + b"\0":
            ordinal = struct.unpack_from("<H", data, offset(ordinals) + 2 * i)[0]
            rva = struct.unpack_from("<I", data, offset(funcs) + 4 * ordinal)[0]
            if export_rva <= rva < export_rva + export_size:
                raise BridgeError(f"{name.decode()} в {dll_file} перенаправлена в другую DLL")
            return rva
    raise BridgeError(f"В {dll_file} нет функции {name.decode()}")


def _remote_load_library_w(process) -> int:
    """Адрес LoadLibraryW в 32-битном kernel32 игры."""
    modules = (ctypes.c_void_p * 1024)()
    needed = wintypes.DWORD()
    if not psapi.EnumProcessModulesEx(process, modules, ctypes.sizeof(modules), ctypes.byref(needed),
                                      LIST_MODULES_32BIT):
        raise BridgeError(f"Не удалось получить список модулей игры, код {ctypes.get_last_error()}")
    buf = ctypes.create_unicode_buffer(1024)
    for base in modules[: needed.value // ctypes.sizeof(ctypes.c_void_p)]:
        psapi.GetModuleFileNameExW(process, base, buf, len(buf))
        if buf.value.lower().endswith("\\kernel32.dll"):
            # Windows пишет путь System32, но у 32-битной игры kernel32 из SysWOW64
            path = Path(buf.value)
            if path.parent.name.lower() == "system32":
                path = path.parent.parent / "SysWOW64" / path.name
            return base + _export_rva(str(path), b"LoadLibraryW")
    raise BridgeError("В игре не найден kernel32.dll")


def _inject(hwnd: int) -> None:
    if not DLL_PATH.exists():
        raise BridgeError(f"Не найден файл {DLL_PATH.name}. Распакуйте архив с меню заново, целиком")
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process = kernel32.OpenProcess(PROCESS_ACCESS, False, pid.value)
    if not process:
        log.warning("OpenProcess для игры не удался, код %s", ctypes.get_last_error())
        raise BridgeError("Нет доступа к игре. Если игра запущена от имени администратора, запустите меню так же")
    try:
        load_library = _remote_load_library_w(process)
        path = str(DLL_PATH).encode("utf-16-le") + b"\0\0"
        remote = kernel32.VirtualAllocEx(process, None, len(path), MEM_COMMIT_RESERVE, PAGE_READWRITE)
        if not remote:
            raise BridgeError(f"Не удалось выделить память в игре, код {ctypes.get_last_error()}")
        try:
            kernel32.WriteProcessMemory(process, remote, path, len(path), None)
            thread = kernel32.CreateRemoteThread(process, None, 0, load_library, remote, 0, None)
            if not thread:
                raise BridgeError(f"Не удалось запустить загрузку DLL, код {ctypes.get_last_error()}")
            kernel32.WaitForSingleObject(thread, WAIT_TIMEOUT_MS)
            module = wintypes.DWORD()
            kernel32.GetExitCodeThread(thread, ctypes.byref(module))
            kernel32.CloseHandle(thread)
            if not module.value:
                raise BridgeError("Игра не загрузила DLL меню. Возможно, её заблокировал антивирус")
        finally:
            kernel32.VirtualFreeEx(process, remote, 0, MEM_RELEASE)
    finally:
        kernel32.CloseHandle(process)
    log.info("DLL загружена в игру (pid %s)", pid.value)


def connect() -> int:
    """Окно игры с подключённой DLL. Подгружает DLL, если её там ещё нет."""
    hwnd = find_game_window()
    if hwnd is None:
        raise GameNotFound("Игра не запущена. Запустите игру и загрузите сохранение")
    if _dll_ready(hwnd):
        return hwnd
    _check_game_exe(hwnd)
    _inject(hwnd)
    # DLL подключается к окну в своём потоке: даём ей немного времени
    for _ in range(20):
        if _dll_ready(hwnd):
            return hwnd
        kernel32.Sleep(100)
    raise BridgeError("DLL загружена, но не отвечает")


def _dll_ready(hwnd: int) -> bool:
    """DLL нужной версии уже в игре. Старая версия — ошибка: заменить её можно только перезапуском игры."""
    reply = _send(hwnd, MSG_PING)
    if reply is None or reply & 0xFFFFFF00 != PING_BASE:
        return False
    if reply & 0xFF != BRIDGE_VERSION:
        raise BridgeError("В игре осталась старая версия DLL меню. Перезапустите игру")
    return True


def command(cmd: int, arg: int = 0, value: int = 0) -> int:
    """Выполнить команду DLL в игре и вернуть её ответ."""
    if not 0 <= arg < 1 << 24:
        raise BridgeError(f"Аргумент команды вне пределов: {arg}")
    result = _send(connect(), MSG_COMMAND, (cmd << 24) | arg, value)
    if result is None:
        raise BridgeError("Игра не ответила на команду")
    # Игра 32-битная: ответ значим только в младших 32 битах
    result &= 0xFFFFFFFF
    if result in RESULT_ERRORS:
        raise BridgeError(RESULT_ERRORS[result])
    return result - (1 << 32) if result & 0x80000000 else result


def hero_in_world() -> bool:
    """True, если загружено сохранение и герой есть в мире."""
    return command(CMD_HERO_IN_WORLD) == 1


def give_item(symbol_index: int, amount: int) -> None:
    """Положить предмет герою в инвентарь. symbol_index — номер instance в GOTHIC.DAT."""
    command(CMD_GIVE_ITEM, symbol_index, amount)


def heal() -> None:
    command(CMD_HEAL)


def _craft_arg(profile: str, craft: int) -> int:
    return PROFILE_IDS[profile] << 8 | craft


def craft_learned(profile: str, craft: int) -> bool:
    return command(CMD_GET_CRAFT_LEARNED, _craft_arg(profile, craft)) == 1


def learn_craft(profile: str, craft: int) -> None:
    command(CMD_LEARN_CRAFT, _craft_arg(profile, craft))


def add_experience(amount: int) -> None:
    command(CMD_ADD_XP, value=amount)


def get_time() -> tuple[int, int]:
    return divmod(command(CMD_GET_TIME), 60)


def set_time(hour: int, minute: int) -> None:
    if not 0 <= hour < 24 or not 0 <= minute < 60:
        raise BridgeError("Укажите время от 00:00 до 23:59")
    command(CMD_SET_TIME, hour * 60 + minute)


def get_speed() -> int:
    return command(CMD_GET_SPEED)


def set_speed(percent: int) -> None:
    command(CMD_SET_SPEED, percent)


def get_extraction() -> int:
    return command(CMD_GET_EXTRACTION)


def set_extraction(percent: int) -> None:
    command(CMD_SET_EXTRACTION, value=percent)


def count_item(symbol_index: int) -> int:
    return command(CMD_GET_ITEM_COUNT, symbol_index)


def remove_item(symbol_index: int, amount: int) -> int:
    return command(CMD_REMOVE_ITEM, symbol_index, amount)


def get_godmode() -> bool:
    return command(CMD_GET_GODMODE) == 1


def set_godmode(enabled: bool) -> None:
    command(CMD_SET_GODMODE, value=int(enabled))


def get_marvin() -> bool:
    return command(CMD_GET_MARVIN) == 1


def set_marvin(enabled: bool) -> None:
    command(CMD_SET_MARVIN, value=int(enabled))


def get_attribute(atr: int) -> int:
    return command(CMD_GET_ATTRIBUTE, atr)


def set_attribute(atr: int, value: int) -> None:
    command(CMD_SET_ATTRIBUTE, atr, value)


def set_max_attribute(atr_max: int, value: int) -> None:
    """Макс. здоровье или мана: заодно заполняем текущее до нового максимума."""
    set_attribute(atr_max, value)
    set_attribute(atr_max - 1, value)


def get_learn_points() -> int:
    return command(CMD_GET_LEARN_POINTS)


def set_learn_points(value: int) -> None:
    command(CMD_SET_LEARN_POINTS, value=value)


def get_level() -> int:
    return command(CMD_GET_LEVEL)


def get_hitchance(talent: int) -> int:
    return command(CMD_GET_HITCHANCE, talent)


def set_fight_talent(talent: int, percent: int) -> None:
    """Боевой навык в процентах. Ступень (новичок/боец/мастер) — как в скриптах игры: от 30% и от 60%."""
    command(CMD_SET_HITCHANCE, talent, percent)
    skill = 2 if percent >= 60 else 1 if percent >= 30 else 0
    command(CMD_SET_TALENT_SKILL, talent, skill)


def get_talent_skill(talent: int) -> int:
    return command(CMD_GET_TALENT_SKILL, talent)


def set_talent_skill(talent: int, value: int) -> None:
    command(CMD_SET_TALENT_SKILL, talent, value)
