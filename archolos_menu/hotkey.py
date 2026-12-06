"""Глобальная горячая клавиша (работает, даже когда активна игра).

Готика захватывает клавиатуру через DirectInput, и обычный RegisterHotKey
до нас может не доходить. Поэтому слушаем низкоуровневый хук клавиатуры
(WH_KEYBOARD_LL): он видит нажатия раньше игры.
"""

import ctypes
import logging
import threading
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

log = logging.getLogger(__name__)

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
LLKHF_INJECTED = 0x10

# Виртуальные коды клавиш, которые можно указать в настройках
VK_CODES = {f"F{i}": 0x6F + i for i in range(1, 13)}
VK_CODES.update({"INSERT": 0x2D, "HOME": 0x24, "PAUSE": 0x13, "SCROLLLOCK": 0x91})


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.CallNextHookEx.restype = LRESULT
kernel32.GetModuleHandleW.restype = wintypes.HMODULE


def start_hotkey_thread(key_name: str, on_press) -> bool:
    """Слушает клавишу в отдельном потоке. on_press вызывается из этого потока."""
    vk = VK_CODES.get(key_name.upper())
    if vk is None:
        log.error("Неизвестная горячая клавиша %s", key_name)
        return False
    started = threading.Event()
    ok = [False]

    def loop():
        hook_ref = [None]

        @HOOKPROC
        def proc(n_code, w_param, l_param):
            if n_code == 0:
                info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                # Свои же нажатия (которые меню шлёт в игру) не трогаем
                if info.vkCode == vk and not info.flags & LLKHF_INJECTED:
                    if w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        log.info("Нажата горячая клавиша %s", key_name)
                        try:
                            on_press()
                        except Exception:
                            log.exception("Ошибка обработчика горячей клавиши")
                    # Клавишу забираем себе: игра её не увидит (в Marvin на F6 висит свободная камера)
                    return 1
            return user32.CallNextHookEx(hook_ref[0], n_code, w_param, l_param)

        hook_ref[0] = user32.SetWindowsHookExW(WH_KEYBOARD_LL, proc, kernel32.GetModuleHandleW(None), 0)
        ok[0] = bool(hook_ref[0])
        if not ok[0]:
            log.error("Не удалось поставить хук клавиатуры, код %s", ctypes.get_last_error())
        started.set()
        if not ok[0]:
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    threading.Thread(target=loop, daemon=True, name="hotkey").start()
    started.wait(2)
    return ok[0]
