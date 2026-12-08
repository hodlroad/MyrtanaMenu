"""Совместимость ZenKit с нашим окружением.

Импортировать этот модуль нужно ДО первого `import zenkit`.

1. ZenKit 1.3 берёт POINTER из _ctypes, а в Python 3.15 его там больше нет.
2. ZenKit читает строки скриптов как windows-1252, а русская версия игры
   хранит их в windows-1251. Без правки названия превращаются в кракозябры.
"""

import _ctypes
import ctypes

if not hasattr(_ctypes, "POINTER"):
    _ctypes.POINTER = ctypes.POINTER

import zenkit  # noqa: E402
from zenkit._native import ZkString  # noqa: E402

SCRIPT_ENCODING = "cp1251"


def _value_cp1251(self) -> str:
    raw = ctypes.c_char_p.value.__get__(self)
    if raw is None:
        raise ValueError("Не удалось прочитать строку из ZenKit")
    return raw.decode(SCRIPT_ENCODING, errors="replace")


ZkString.value = property(_value_cp1251)

__all__ = ["zenkit"]
