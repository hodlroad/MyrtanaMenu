"""Какие скрипты загружает игра: Архолос или Готика 2 с модом из стартера.

От скриптов зависят номера предметов для движка, поэтому список предметов
в меню должен быть собран из тех же скриптов, что загрузила запущенная игра.

Стартер модов (GothicStarter) запускает Gothic2.exe с ключом -game:имя.ini.
В ini мода, в разделе [FILES], строка VDF= перечисляет архивы мода.
Архив мода лежит в Data\\modvdf, архивы в самой Data игра подключает всегда.
Если файл есть в нескольких архивах, игра берёт его из самого нового.
Без архивов со скриптами остаётся обычный файл в _work.
"""

import re
from dataclasses import dataclass
from pathlib import Path

SCRIPTS_FILE = "GOTHIC.DAT"
LOOSE_SCRIPTS = Path("_work") / "Data" / "Scripts" / "_compiled" / SCRIPTS_FILE

PROFILE_ARCHOLOS = "archolos"
PROFILE_GOTHIC2 = "gothic2"

_GAME_KEY = re.compile(r'-game:"?([^"\s]+\.ini)', re.IGNORECASE)


@dataclass(frozen=True)
class ScriptsSource:
    game_dir: Path
    mod_ini: str | None   # ini мода из стартера, None — игра без ключа -game
    file: Path            # архив с GOTHIC.DAT или сам GOTHIC.DAT
    profile: str          # PROFILE_ARCHOLOS или PROFILE_GOTHIC2
    title: str            # название для шапки меню


def mod_from_command_line(command_line: str) -> str | None:
    match = _GAME_KEY.search(command_line)
    return Path(match.group(1)).name if match else None


def _decode_rtf_escapes(text: str) -> str:
    """Некоторые стартеры пишут русский текст в ini как \\'c3\\'ee (байты cp1251)."""
    return re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]).decode("cp1251"), text)


def read_mod_ini(game_dir: Path, mod_ini: str) -> dict[str, dict[str, str]]:
    """Разделы и ключи ini мода. Ключи в верхнем регистре, значения как есть."""
    path = game_dir / "System" / mod_ini
    sections: dict[str, dict[str, str]] = {}
    current: dict[str, str] = {}
    for line in path.read_bytes().decode("cp1251", errors="replace").splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1].upper(), {})
        elif "=" in line and not line.startswith(";"):
            key, value = line.split("=", 1)
            current[key.strip().upper()] = value.strip()
    return sections


def _mod_archives(game_dir: Path, mod_ini: str | None) -> list[Path]:
    archives = []
    if mod_ini and (game_dir / "System" / mod_ini).is_file():
        for name in read_mod_ini(game_dir, mod_ini).get("FILES", {}).get("VDF", "").split():
            for folder in (game_dir / "Data" / "modvdf", game_dir / "Data"):
                if (folder / name).is_file():
                    archives.append(folder / name)
                    break
    # Архивы в самой Data игра подключает всегда (так лежат скрипты Архолоса)
    archives.extend(p for p in (game_dir / "Data").glob("*.mod") if p.is_file())
    return archives


def _vfs():
    # ZenKit грузим, только когда он нужен: окно меню открывается быстрее
    from .zk_compat import zenkit
    return zenkit.Vfs()


def _has_scripts(archive: Path) -> bool:
    vfs = _vfs()
    vfs.mount_disk(str(archive))
    return vfs.find(SCRIPTS_FILE) is not None


def find_scripts(game_dir: Path, mod_ini: str | None) -> ScriptsSource:
    """Откуда игра берёт GOTHIC.DAT при запуске с этим модом."""
    archives = sorted(set(_mod_archives(game_dir, mod_ini)), key=lambda p: p.stat().st_mtime, reverse=True)
    file = next((archive for archive in archives if _has_scripts(archive)), None)
    if file is None and (game_dir / LOOSE_SCRIPTS).is_file():
        file = game_dir / LOOSE_SCRIPTS
    if file is None:
        raise FileNotFoundError("В папке игры не нашлись скрипты (GOTHIC.DAT)")

    if file.name.upper().startswith("KM_SCRIPTS"):
        return ScriptsSource(game_dir, mod_ini, file, PROFILE_ARCHOLOS, "Архолос")
    title = "Готика 2"
    if mod_ini and (game_dir / "System" / mod_ini).is_file():
        mod_title = _decode_rtf_escapes(read_mod_ini(game_dir, mod_ini).get("INFO", {}).get("TITLE", ""))
        title = mod_title or title
    return ScriptsSource(game_dir, mod_ini, file, PROFILE_GOTHIC2, title)


def open_scripts(source: ScriptsSource):
    """GOTHIC.DAT источника для DaedalusVm.load: (Vfs или None, файл).

    Vfs нужно держать, пока читаем файл из архива.
    """
    if source.file.suffix.upper() == ".DAT":
        return None, str(source.file)
    vfs = _vfs()
    vfs.mount_disk(str(source.file))
    return vfs, vfs.find(SCRIPTS_FILE)
