"""Окно игры: поиск Gothic2.exe и переключение фокуса между игрой и меню."""

import ctypes
import os
from ctypes import wintypes
from pathlib import Path

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

GAME_EXE = "gothic2.exe"

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SW_RESTORE = 9

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class GameNotFound(Exception):
    pass


def _process_path(pid: int) -> str:
    """Полный путь к exe процесса или пустая строка, если узнать не вышло."""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _process_name(pid: int) -> str:
    return os.path.basename(_process_path(pid)).lower()


def game_exe_path(hwnd: int) -> Path | None:
    """Путь к Gothic2.exe, которому принадлежит окно игры."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    path = _process_path(pid.value)
    return Path(path) if path else None


def find_game_window() -> int | None:
    """Главное окно Gothic2.exe или None, если игра не запущена."""
    found = []

    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if _process_name(pid.value) == GAME_EXE and user32.GetWindowTextLengthW(hwnd) > 0:
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return found[0] if found else None


GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_POPUP = 0x80000000
user32.GetWindowLongW.restype = ctypes.c_long


GA_ROOT = 2
user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetAncestor.restype = wintypes.HWND
user32.GetForegroundWindow.restype = wintypes.HWND


def root_window(hwnd: int) -> int:
    """Окно верхнего уровня, которому принадлежит hwnd."""
    return user32.GetAncestor(hwnd, GA_ROOT) or hwnd


def describe_window(hwnd: int) -> str:
    """Короткое описание окна для лога: размер и есть ли рамка."""
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    style = user32.GetWindowLongW(hwnd, GWL_STYLE) & 0xFFFFFFFF
    screen_w, screen_h = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    kind = "с рамкой" if style & WS_CAPTION == WS_CAPTION else "без рамки"
    if style & WS_POPUP:
        kind += ", popup"
    full = rect.right - rect.left >= screen_w and rect.bottom - rect.top >= screen_h
    return (f"{rect.right - rect.left}x{rect.bottom - rect.top} {kind}"
            f"{', на весь экран' if full else ''}, свёрнуто={bool(user32.IsIconic(hwnd))}")


def focus_window(hwnd: int) -> bool:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    if user32.SetForegroundWindow(hwnd):
        return True
    # Windows не всегда даёт отдать фокус: подцепляемся к потоку активного окна
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    our_thread = kernel32.GetCurrentThreadId()
    user32.AttachThreadInput(our_thread, fg_thread, True)
    try:
        return bool(user32.SetForegroundWindow(hwnd))
    finally:
        user32.AttachThreadInput(our_thread, fg_thread, False)
