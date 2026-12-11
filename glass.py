# -*- coding: utf-8 -*-
"""
Стеклянные эффекты Windows для окна приложения.

Три системных вызова через ctypes (никаких дополнительных библиотек):

  * enable_acrylic()      — делает окно «жидким стеклом»: то, что находится
                             ЗА окном, видно сквозь него (лёгкое размытие
                             и почти прозрачная тонировка).
  * set_rounded_corners() — скруглённые углы окна в стиле Windows 11.
  * set_dark_titlebar()   — тёмный заголовок окна.

Все функции безопасны: если система не поддерживает эффект, они просто
вернут False, а приложение продолжит работать с обычным фоном.

На macOS этот модуль ничего не делает: там нет DWM, и акриловые эффекты
не нужны — своё «стекло» приложение рисует само. Модуль импортируется на
всех платформах, поэтому проверка платформы внутри обязательна.
"""

import sys

IS_WINDOWS = sys.platform.startswith("win")

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes
else:
    ctypes = None
    wintypes = None

# --- константы Win32 / DWM -------------------------------------------------
WCA_ACCENT_POLICY = 19
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4
ACCENT_ENABLE_GRADIENT = 2
ACCENT_ENABLE_BLURBEHIND = 3

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_SYSTEMBACKDROP_TYPE = 38

CORNER_PREFERENCE_ROUND = 2
BACKDROP_TRANSIENT = 3  # «акрил» в терминах Windows 11


if IS_WINDOWS:
    class _AccentPolicy(ctypes.Structure):
        _fields_ = [
            ("AccentState", wintypes.DWORD),
            ("AccentFlags", wintypes.DWORD),
            ("GradientColor", wintypes.DWORD),
            ("AnimationId", wintypes.DWORD),
        ]

    class _CompositionData(ctypes.Structure):
        _fields_ = [
            ("Attribute", wintypes.DWORD),
            ("Data", ctypes.POINTER(_AccentPolicy)),
            ("SizeOfData", ctypes.c_size_t),
        ]


def _hwnd(widget):
    """Нативный дескриптор окна (Qt создаёт его при вызове winId())."""
    return ctypes.c_void_p(int(widget.winId()))


def _classic_acrylic(widget, tint, alpha):
    """Классический акрил: SetWindowCompositionAttribute + ACCENT_POLICY."""
    try:
        h = tint.lstrip("#")
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        # COLORREF: 0xAABBGGRR
        color = (int(alpha * 255) << 24) | (b << 16) | (g << 8) | r

        accent = _AccentPolicy()
        accent.AccentState = ACCENT_ENABLE_ACRYLICBLURBEHIND
        accent.AccentFlags = ACCENT_ENABLE_GRADIENT
        accent.GradientColor = color
        accent.AnimationId = 0

        data = _CompositionData()
        data.Attribute = WCA_ACCENT_POLICY
        data.Data = ctypes.pointer(accent)
        data.SizeOfData = ctypes.sizeof(accent)

        func = ctypes.windll.user32.SetWindowCompositionAttribute
        func.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CompositionData)]
        func.restype = wintypes.BOOL
        return bool(func(_hwnd(widget), ctypes.byref(data)))
    except Exception:
        return False


def _blur_behind(widget, tint, blur):
    """
    Лёгкое размытие того, что за окном (blur-behind).

    У этого режима сила размытия задаётся прозрачностью градиента:
    0 — стекло без размытия, 255 — максимум. Тот же акрил из Windows 10/11
    размывает слишком сильно, поэтому для «жидкого стекла» он не годится.
    """
    try:
        h = tint.lstrip("#")
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        color = (int(max(0.0, min(1.0, blur)) * 255) << 24) | (b << 16) | (g << 8) | r

        accent = _AccentPolicy()
        accent.AccentState = ACCENT_ENABLE_BLURBEHIND
        accent.AccentFlags = 0
        accent.GradientColor = color
        accent.AnimationId = 0

        data = _CompositionData()
        data.Attribute = WCA_ACCENT_POLICY
        data.Data = ctypes.pointer(accent)
        data.SizeOfData = ctypes.sizeof(accent)

        func = ctypes.windll.user32.SetWindowCompositionAttribute
        func.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CompositionData)]
        func.restype = wintypes.BOOL
        return bool(func(_hwnd(widget), ctypes.byref(data)))
    except Exception:
        return False


def _win11_acrylic(widget):
    """Акрил средствами DWM (Windows 11 22H2+): DWMWA_SYSTEMBACKDROP_TYPE."""
    try:
        value = ctypes.c_int(BACKDROP_TRANSIENT)
        return bool(ctypes.windll.dwmapi.DwmSetWindowAttribute(
            _hwnd(widget), DWMWA_SYSTEMBACKDROP_TYPE,
            ctypes.byref(value), ctypes.sizeof(value)))
    except Exception:
        return False


def enable_acrylic(widget, tint="#0a0a12", alpha=0.42, blur=0.22):
    """
    Включить стекло: то, что за окном, видно сквозь него.

    По умолчанию — лёгкое размытие (blur) с почти прозрачной тонировкой.
    Если система его не поддерживает, пробуем системный акрил Windows 11.

    True — эффект включился, False — система не поддержала (рисуем свой фон).
    """
    if not IS_WINDOWS:
        return False        # на macOS стекло рисует сам Backdrop
    if _blur_behind(widget, tint, blur):
        return True
    if _classic_acrylic(widget, tint, alpha):
        return True
    return _win11_acrylic(widget)


def set_rounded_corners(widget, preference=CORNER_PREFERENCE_ROUND):
    """Скруглить углы окна (Windows 11)."""
    if not IS_WINDOWS:
        return False
    try:
        value = ctypes.c_int(preference)
        return bool(ctypes.windll.dwmapi.DwmSetWindowAttribute(
            _hwnd(widget), DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(value), ctypes.sizeof(value)))
    except Exception:
        return False


def set_dark_titlebar(widget):
    """Тёмный заголовок окна, чтобы не было белой полосы. Windows 10 1809+."""
    if not IS_WINDOWS:
        return False
    try:
        value = ctypes.c_int(1)
        return bool(ctypes.windll.dwmapi.DwmSetWindowAttribute(
            _hwnd(widget), DWMWA_USE_IMMERSIVE_DARK_MODE,
            ctypes.byref(value), ctypes.sizeof(value)))
    except Exception:
        return False
