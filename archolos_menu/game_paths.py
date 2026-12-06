"""Поиск установленной игры: по запущенному процессу или через Steam."""

import re
import winreg
from pathlib import Path

from .game_window import find_game_window, game_exe_path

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
    """Папка игры или None, если Steam-версию не нашли."""
    root = _steam_root()
    if root is None:
        return None
    for lib in _steam_libraries(root):
        candidate = lib / "steamapps" / "common" / GAME_DIR_NAME
        if (candidate / "System" / "Gothic2.exe").exists():
            return candidate
    return None


def find_running_game_dir() -> Path | None:
    """Папка запущенной игры: подходит для любой установки, не только из Steam."""
    hwnd = find_game_window()
    exe = game_exe_path(hwnd) if hwnd else None
    if exe is None:
        return None
    # Gothic2.exe лежит в System, папка игры уровнем выше
    candidate = exe.parent.parent
    return candidate if is_game_dir(candidate) else None


def is_game_dir(path: Path) -> bool:
    return (path / "System" / "Gothic2.exe").exists() and (path / "Data").is_dir()
