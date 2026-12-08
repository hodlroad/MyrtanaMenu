"""Поиск установленной игры: по запущенному процессу или Архолоса через Steam."""

import re
import winreg
from dataclasses import dataclass
from pathlib import Path

from .game_mods import mod_from_command_line
from .game_window import find_game_window, game_exe_path, process_command_line, window_pid

STEAM_APP_ID = "1467450"
GAME_DIR_NAME = "TheChroniclesOfMyrtana"


def _steam_root() -> Path | None:
    for hive, key in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam"),
    ):
        try:
            with winreg.OpenKey(hive, key) as k:
                for name in ("SteamPath", "InstallPath"):
                    try:
                        value, _ = winreg.QueryValueEx(k, name)
                        return Path(value)
                    except OSError:
                        continue
        except OSError:
            continue
    return None


def _steam_libraries(steam_root: Path) -> list[Path]:
    libs = [steam_root]
    vdf = steam_root / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        text = vdf.read_text(encoding="utf-8", errors="replace")
        for raw in re.findall(r'"path"\s+"([^"]+)"', text):
            libs.append(Path(raw.replace("\\\\", "\\")))
    return libs


def find_game_dir() -> Path | None:
    """Папка Архолоса из Steam или None, если не нашли."""
    root = _steam_root()
    if root is None:
        return None
    for lib in _steam_libraries(root):
        candidate = lib / "steamapps" / "common" / GAME_DIR_NAME
        if (candidate / "System" / "Gothic2.exe").exists():
            return candidate
    return None


@dataclass(frozen=True)
class RunningGame:
    pid: int
    game_dir: Path
    command_line: str
    mod_ini: str | None   # мод из стартера (-game:имя.ini), None — без мода


def find_running_game() -> RunningGame | None:
    """Запущенная игра: папка и мод. Подходит для любой установки, не только из Steam.

    None — игра не запущена или про неё ничего не узнать (например, запущена от администратора).
    """
    hwnd = find_game_window()
    if hwnd is None:
        return None
    pid = window_pid(hwnd)
    exe = game_exe_path(hwnd)
    command_line = process_command_line(pid)
    if exe is None or command_line is None:
        return None
    # Gothic2.exe лежит в System, папка игры уровнем выше
    game_dir = exe.parent.parent
    if not is_game_dir(game_dir):
        return None
    return RunningGame(pid, game_dir, command_line, mod_from_command_line(command_line))


def is_game_dir(path: Path) -> bool:
    return (path / "System" / "Gothic2.exe").exists() and (path / "Data").is_dir()
