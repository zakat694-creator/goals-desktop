# -*- coding: utf-8 -*-
"""
Интерфейс приложения «Цели и задачи».

Главный экран: боковая панель со статистикой и календарём, поиск и карточки
целей. У каждого дня свои задачи: выбираешь день в календаре (или стрелками
в шапке) — и в том же окне показываются задачи именно этого дня.

Слой интерфейса ничего не знает о том, где лежат данные: он только
просит store добавить / изменить / удалить и перерисовывает себя.
"""

import calendar
import hashlib
import html
import json
import math
import os
import random
import sys
import time
from datetime import date, datetime, timedelta

from PySide6.QtCore import (QEasingCurve, QFileSystemWatcher,
                            Property, QTimer, Qt, QDate, QEvent, QPointF, QRect,
                            QRectF, Signal)
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QFont, QFontDatabase,
                           QFontMetrics, QIcon, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient,
                           QRegion, QTransform)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
    QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QTextEdit,
    QVBoxLayout, QWidget,
)

from PySide6.QtNetwork import QLocalServer, QLocalSocket

import glass
import paths
import store

# --- шрифт интерфейса ----------------------------------------------------
# Qt не умеет перечислять запасные шрифты в QSS: берётся ровно первый
# указанный. Поэтому семейство выбираем сами:
#   * Windows — «Segoe UI» (он есть в системе всегда);
#   * macOS   — «Inter» из папки fonts/ рядом с программой (в системе его нет).
UI_FONT = "Inter" if paths.IS_MAC else "Segoe UI"

_FONT_FILES = [
    "Inter-Regular.ttf",
    "Inter-Bold.ttf",
    "Inter-SemiBold.ttf",
    "Inter-Medium.ttf",
    "Inter-Black.ttf",
]


def register_fonts():
    """
    Подключаем шрифты из папки fonts/ рядом с программой.

    На macOS своих шрифтов в системе нет, а без Inter приложение выглядит
    не так, как задумано. Inter распространяется свободно (SIL OFL), поэтому
    лежит рядом с программой и подключается оттуда.
    """
    folder = os.path.join(paths.resource_dir(), "fonts")
    if not os.path.isdir(folder):
        return UI_FONT
    for name in _FONT_FILES:
        path = os.path.join(folder, name)
        if not os.path.exists(path):
            continue
        QFontDatabase.addApplicationFont(path)
    return UI_FONT

# --- палитра -------------------------------------------------------------
# Ключевые цвета: чёрный (фон), красный (акцент), белый (текст).
BG = "#0a0a0c"
CARD = "#131316"
CARD2 = "#1c1c21"
TEXT = "#ffffff"
MUTED = "#a6a6ae"
ACCENT = "#ff3b30"       # красный: акцент, шкалы, кнопки
DONE = "#ffffff"         # выполнено — белым
RED = "#ff453a"
BORDER = "#2b2b33"
TRACK = "#24242a"        # кольцо фона у круговой шкалы — приглушённое
AMBER = "#ffd60a"        # средний месяц
GREEN = "#32d74b"        # хороший месяц
DARK_RED = "#8c1a14"     # тёмно-красный: начало шкалы прогресса
PINK = "#ff6bb5"        # розовый: середина шкалы прогресса

# Круг прогресса: за какой период и по какому плану считаем.
#   CIRCLE_PERIOD = "week"  — неделя выбранного дня, план 20 целей;
#   CIRCLE_PERIOD = "month" — месяц выбранного дня, план 90 целей (как было).
# Откат на месяц/90 — это вернуть "month" и CIRCLE_TARGET = 90.
CIRCLE_PERIOD = "week"
CIRCLE_TARGET = 20
# Дальше 100 % цвет плавно уходит в белый.
CIRCLE_WHITE_AT = 150

MONTH_NAMES = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль",
               "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]
MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
              "августа", "сентября", "октября", "ноября", "декабря"]


def plural_goals(count):
    """«1 цель», «2 цели», «5 целей» — правильная форма слова."""
    if count % 10 == 1 and count % 100 != 11:
        return "цель"
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return "цели"
    return "целей"


def plural_tasks(count):
    """«1 задача», «2 задачи», «5 задач»."""
    if count % 10 == 1 and count % 100 != 11:
        return "задача"
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return "задачи"
    return "задач"


def mix_colors(color_a, color_b, t):
    """Смешать два цвета: t = 0 — первый, t = 1 — второй."""
    t = max(0.0, min(1.0, t))
    a = color_a.lstrip("#")
    b = color_b.lstrip("#")
    r1, g1, b1 = int(a[0:2], 16), int(a[2:4], 16), int(a[4:6], 16)
    r2, g2, b2 = int(b[0:2], 16), int(b[2:4], 16), int(b[4:6], 16)
    return "#{:02x}{:02x}{:02x}".format(
        round(r1 + (r2 - r1) * t),
        round(g1 + (g2 - g1) * t),
        round(b1 + (b2 - b1) * t))


def progress_color(ratio):
    """
    Цвет круговой шкалы — плавно, со всеми оттенками.

    Ноль — тёмно-красный, половина плана — розовый, план (100 %) — белый.
    Дальше плана круг остаётся белым. Никаких резких переключений: цвет
    меняется непрерывно.
    """
    if ratio <= 0:
        return DARK_RED
    if ratio <= 0.5:
        return mix_colors(DARK_RED, PINK, ratio / 0.5)
    if ratio <= 1.0:
        return mix_colors(PINK, "#ffffff", (ratio - 0.5) / 0.5)
    return "#ffffff"


def clear_layout(layout):
    """Убрать все виджеты из layout."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()


def rgba(color, alpha):
    """'#131316' и 0.5 -> 'rgba(19, 19, 22, 0.5)'. Полупрозрачный цвет для стекла."""
    h = color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha})"


# Стеклянные поверхности: полупрозрачные, сквозь них видно размытый фон.
# Панели с текстом — заметно темнее фона, иначе надписи сливаются со свечением.
GLASS_CARD = rgba("#000000", 0.80)
GLASS_CARD2 = rgba("#ffffff", 0.05)
GLASS_BORDER = rgba("#ffffff", 0.26)
GLASS_HILIGHT = rgba("#ffffff", 0.13)
GLASS_SIDEBAR = rgba("#000000", 0.86)

GLOBAL_QSS = f"""
QWidget {{ font-family: "{UI_FONT}"; font-size: 10pt; color: {TEXT}; }}
QMainWindow, QWidget#root {{ background: transparent; }}
QPushButton {{
    background: {GLASS_CARD2}; border: 1px solid {GLASS_BORDER}; border-radius: 8px;
    padding: 5px 12px; color: {TEXT};
}}
QPushButton:hover {{ background: {GLASS_HILIGHT}; border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {rgba("#000000", 0.25)}; }}
QPushButton#primary {{ background: {rgba("#ffffff", 0.93)}; border: none; color: #0a0a0c;
    font-weight: 600; }}
QPushButton#primary:hover {{ background: #ffffff; }}
QPushButton#primary:pressed {{ background: {rgba("#ffffff", 0.78)}; }}
QPushButton#primary:disabled {{ background: {rgba("#ffffff", 0.22)}; color: {rgba("#0a0a0c", 0.45)}; }}
QPushButton#light {{ background: {rgba("#ffffff", 0.15)}; border: 1px solid {rgba("#ffffff", 0.40)};
    border-radius: 9px; color: #ffffff; font-weight: 600; }}
QPushButton#light:hover {{ background: {rgba("#ffffff", 0.28)}; border-color: {rgba("#ffffff", 0.70)}; }}
QPushButton#light:pressed {{ background: {rgba("#ffffff", 0.09)}; }}
QPushButton#accept {{ background: {rgba("#3fa9ff", 0.26)}; border: 1px solid {rgba("#8fd0ff", 0.55)};
    border-radius: 9px; color: #dff0ff; font-weight: 600; }}
QPushButton#accept:hover {{ background: {rgba("#3fa9ff", 0.40)}; border-color: {rgba("#bfe3ff", 0.80)}; }}
QPushButton#accept:pressed {{ background: {rgba("#3fa9ff", 0.18)}; }}
QPushButton#winbtn {{ background: transparent; border: none; border-radius: 7px;
    color: {MUTED}; font-size: 11pt; padding: 0; }}
QPushButton#winbtn:hover {{ background: {rgba("#ffffff", 0.14)}; color: {TEXT}; }}
QPushButton#close {{ background: transparent; border: none; border-radius: 7px;
    color: {MUTED}; font-size: 11pt; padding: 0; }}
QPushButton#close:hover {{ background: {ACCENT}; color: #ffffff; }}
QPushButton#ghost {{ background: transparent; border: none; color: {MUTED}; padding: 2px 6px; }}
QPushButton#ghost:hover {{ color: {TEXT}; }}
QPushButton#ghost:disabled {{ color: {rgba("#ffffff", 0.22)}; }}
QPushButton#danger:hover {{ color: {RED}; border-color: {RED}; }}
QPushButton#done:checked {{ background: {ACCENT}; border-color: {ACCENT}; color: #ffffff; font-weight: 600; }}
QPushButton#done:disabled {{ background: {rgba("#ffffff", 0.08)}; border-color: {rgba("#ffffff", 0.22)};
    color: {rgba("#ffffff", 0.40)}; }}
QPushButton#arrow {{ font-size: 14pt; padding: 2px 12px; }}
QLineEdit {{ background: {rgba("#000000", 0.14)}; border: 1px solid {GLASS_BORDER}; border-radius: 10px; padding: 4px 8px; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QTextEdit {{ background: {rgba("#000000", 0.14)}; border: 1px solid {GLASS_BORDER}; border-radius: 10px; padding: 6px; }}
QComboBox {{ background: {rgba("#000000", 0.14)}; border: 1px solid {GLASS_BORDER}; border-radius: 10px; padding: 4px 8px; }}
QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: #141418; border: 1px solid {GLASS_BORDER}; selection-background-color: {ACCENT}; }}
QDateEdit {{ background: {rgba("#000000", 0.14)}; border: 1px solid {GLASS_BORDER}; border-radius: 8px; padding: 2px 4px; }}
QDateEdit:focus {{ border-color: {ACCENT}; }}
QDialog {{ background: {BG}; }}
QCheckBox {{ spacing: 8px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: rgba(255, 255, 255, 0.18); border-radius: 5px; min-height: 40px; }}
QScrollBar::handle:vertical:hover {{ background: rgba(255, 255, 255, 0.30); }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
"""


# --- плавные переходы ------------------------------------------------------

ANIM_MS = 220        # появление/исчезновение панелей
ANIM_FAST = 150      # подсветка кнопок
NO_LIMIT = 100000    # «высота не ограничена» для maximumHeight

FRAME_MS = 11        # 90 кадров в секунду — общий такт окна и всех анимаций

# --- движок анимаций -----------------------------------------------------
#
# QPropertyAnimation у Qt крутит собственный таймер примерно на 60 Гц:
# анимация идёт вразнозброску с кадрами окна, шаги пропускаются, и на глаз
# движение выглядит рваным даже при 90 fps самой перерисовки.
# Свой движок крутит все анимации от того же такта, что и окно (11 мс),
# поэтому шаг анимации всегда попадает в кадр.

_EASE_INOUT_QUAD = QEasingCurve(QEasingCurve.InOutQuad)
_EASE_OUT_QUAD = QEasingCurve(QEasingCurve.OutQuad)
_EASE_IN_QUAD = QEasingCurve(QEasingCurve.InQuad)
_EASE_OUT_CUBIC = QEasingCurve(QEasingCurve.OutCubic)
_EASE_INOUT_CUBIC = QEasingCurve(QEasingCurve.InOutCubic)
_EASE_LINEAR = QEasingCurve(QEasingCurve.Linear)


class Tween:
    """Одна анимация: значение от start до end по кривой easing."""

    __slots__ = ("_apply", "_duration", "_easing", "_done", "_start", "_active")

    def __init__(self, apply, duration, easing, done=None):
        self._apply = apply
        self._duration = max(1.0, float(duration))
        self._easing = easing
        self._done = done
        self._start = 0.0
        self._active = False

    def start(self, now=None):
        self._start = time.monotonic() if now is None else now
        self._active = True
        return self

    def stop(self):
        self._active = False

    @property
    def active(self):
        return self._active

    def step(self, now):
        """Один шаг анимации. now — время в секундах."""
        if not self._active:
            return
        progress = (now - self._start) * 1000.0 / self._duration
        if progress > 1.0:
            progress = 1.0
        try:
            self._apply(self._easing.valueForProgress(progress))
            if progress >= 1.0:
                self._active = False
                if self._done is not None:
                    self._done()
        except RuntimeError:
            # Виджет успели удалить — анимацию больше вести не к чему.
            self._active = False


class TweenGroup:
    """Несколько анимаций, запущенных одновременно (высота + прозрачность)."""

    def __init__(self):
        self._tweens = []

    def add(self, tween):
        self._tweens.append(tween)
        return tween

    def stop(self):
        for tween in self._tweens:
            tween.stop()


class Tweener:
    """Все анимации приложения в одном списке. Такт задаёт окно."""

    _instance = None

    @classmethod
    def instance(cls):
        if cls._instance is None:
            cls._instance = Tweener()
        return cls._instance

    def __init__(self):
        self._tweens = []
        self._timer = None
        self._owned = False

    def add(self, tween):
        tween.start()
        self._tweens.append(tween)
        if not self._owned:
            self._ensure_timer()
        return tween

    def _ensure_timer(self):
        """Свой таймер — только если тактом ещё не занялось окно."""
        if self._timer is None:
            self._timer = QTimer()
            self._timer.setTimerType(Qt.PreciseTimer)
            self._timer.setInterval(FRAME_MS)
            self._timer.timeout.connect(self.tick)
        if not self._timer.isActive():
            self._timer.start()

    def claim_clock(self):
        """Окно ведёт анимации своим тактом — отдельный таймер не нужен."""
        self._owned = True
        if self._timer is not None:
            self._timer.stop()

    def tick(self, now=None):
        if now is None:
            now = time.monotonic()
        if not self._tweens:
            return
        alive = []
        for tween in self._tweens:
            tween.step(now)
            if tween.active:
                alive.append(tween)
        self._tweens = alive


def tween_value(setter, start, end, duration, easing, done=None):
    """Анимация одного числа: setter получает промежуточное значение."""
    span = float(end) - float(start)
    # Стартовое значение ставим сразу: иначе до первого шага видно
    # старое значение, и анимация начинается «с ходу».
    setter(start)

    def apply(progress):
        setter(start + span * progress)

    return Tweener.instance().add(Tween(apply, duration, easing, done))


def fade_effect(widget):
    """Эффект прозрачности виджета (создаётся один раз и переиспользуется)."""
    eff = widget.graphicsEffect()
    if isinstance(eff, QGraphicsOpacityEffect):
        return eff
    eff = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(eff)
    return eff


def drop_fade(widget, opacity=1.0):
    """
    Снять эффект прозрачности, когда он больше не нужен.

    Пока эффект висит на виджете, Qt рисует его через отдельный буфер — вместе
    со всеми вложенными виджетами. Виджеты с собственной отрисовкой внутри
    такого контейнера от этого ломаются: «QPainter::begin: A paint device can
    only be painted by one painter at a time». Поэтому, как только прозрачность
    снова 100 % (или виджет спрятан), эффект убираем — виджет рисуется обычным
    путём и заметно быстрее.
    """
    if opacity < 0.999:
        return
    try:
        widget.setGraphicsEffect(None)
    except RuntimeError:
        pass


def _cancel_anims(widget):
    """Остановить анимацию, которая уже идёт на этом виджете.

    Без этого «уход» и «приход» одного и того же блока идут наперегонки:
    заканчивается старая — и прячет только что показанный блок.
    """
    group = getattr(widget, "_tween_group", None)
    if group is not None:
        group.stop()
    height_tween = getattr(widget, "_height_tween", None)
    if height_tween is not None:
        height_tween.stop()
    try:
        widget._tween_group = None
        widget._height_tween = None
    except RuntimeError:
        pass


def keep_text_height(label):
    """
    Текст не должен исчезать, когда виджет меняет высоту.

    Без явного минимального размера вёрстка сжимает подпись до нуля: при
    схлопывании ряда заголовок то есть, то его нет — движение выглядит
    рваным. С минимальным размером текст остаётся целым, а ряд просто
    обрезается краем.
    """
    if label is None:
        return
    try:
        height = label.sizeHint().height()
        # Ограничение меняем, только когда оно другое: setMinimumHeight
        # пересчитывает вёрстку, а вызывается при каждом обновлении.
        if getattr(label, "_min_height", None) == height:
            return
        label._min_height = height
        label.setMinimumHeight(height)
    except RuntimeError:
        pass


def set_shown(widget, visible):
    """
    Показать или спрятать виджет — только если состояние меняется.

    setVisible на уже видимом виджете всё равно трогает вёрстку, а вызовы
    идут при каждом обновлении данных: лишние перерисовки рвали список.
    """
    if widget is None:
        return
    visible = bool(visible)
    if widget.isHidden() == visible:
        widget.setVisible(visible)


def animate_to_height(widget, duration=ANIM_MS, easing=_EASE_INOUT_QUAD,
                      done=None, start=None):
    """
    Плавно подогнать высоту виджета под его содержимое.

    Цель считается каждый кадр, а не один раз в начале. Содержимое меняется
    прямо во время анимации: строка «Не начатые цели» появляется, блок
    сворачивается, задача добавляется. Если цель посчитать заранее, блок
    доедет не до той высоты и в конце прыгнет на недостающие пиксели — это
    и видно как рваное движение.
    """
    if start is None:
        start = widget.height()

    def apply(progress):
        natural = widget.sizeHint().height()
        widget.setMaximumHeight(int(round(start + (natural - start) * progress)))

    apply(0.0)
    return Tweener.instance().add(Tween(apply, duration, easing, done))


def animate_in(widget, duration=ANIM_MS, parent=None):
    """Плавное появление: высота 0 → своя, прозрачность 0 → 1."""
    _cancel_anims(widget)
    widget.setVisible(True)
    widget.setMaximumHeight(0)
    eff = fade_effect(widget)
    eff.setOpacity(0.0)
    group = TweenGroup()
    group.add(animate_to_height(widget, duration, _EASE_INOUT_QUAD,
                                done=lambda: widget.setMaximumHeight(NO_LIMIT),
                                start=0))
    group.add(tween_value(lambda v: eff.setOpacity(v), 0.0, 1.0, duration, _EASE_OUT_QUAD,
                          done=lambda: drop_fade(widget, 1.0)))
    widget._tween_group = group
    return group


def animate_out(widget, duration=ANIM_MS, parent=None, done=None):
    """Плавное исчезновение: высота → 0, прозрачность → 0."""
    _cancel_anims(widget)
    eff = fade_effect(widget)
    start = widget.height()
    if start <= 0:
        start = max(1, widget.sizeHint().height())
    group = TweenGroup()
    group.add(tween_value(lambda v: eff.setOpacity(v), eff.opacity(), 0.0, duration, _EASE_IN_QUAD))

    def shrink(progress):
        widget.setMaximumHeight(int(round(start * (1.0 - progress))))

    shrink(0.0)

    def shrink_done():
        widget.setVisible(False)
        if done is not None:
            done()

    group.add(Tweener.instance().add(Tween(shrink, duration, _EASE_INOUT_QUAD, shrink_done)))
    widget._tween_group = group
    return group


def animate_collapse(widget, duration=ANIM_MS, parent=None):
    """Свернуть блок: высота и прозрачность плавно идут к нулю."""
    _cancel_anims(widget)
    eff = fade_effect(widget)
    start = widget.height() or widget.sizeHint().height()

    def shrink(progress):
        widget.setMaximumHeight(int(round(start * (1.0 - progress))))

    shrink(0.0)

    def shrink_done():
        widget.setVisible(False)
        widget.setMaximumHeight(NO_LIMIT)

    group = TweenGroup()
    group.add(tween_value(lambda v: eff.setOpacity(v), eff.opacity(), 0.0, duration, _EASE_IN_QUAD))
    group.add(Tweener.instance().add(Tween(shrink, duration, _EASE_INOUT_QUAD, shrink_done)))
    widget._tween_group = group
    return group


def animate_expand(widget, duration=ANIM_MS, parent=None):
    """Развернуть блок: высота и прозрачность плавно идут к полному размеру."""
    _cancel_anims(widget)
    eff = fade_effect(widget)
    widget.setVisible(True)
    group = TweenGroup()
    group.add(animate_to_height(widget, duration, _EASE_INOUT_QUAD,
                                done=lambda: widget.setMaximumHeight(NO_LIMIT)))
    group.add(tween_value(lambda v: eff.setOpacity(v), eff.opacity(), 1.0, duration, _EASE_OUT_QUAD,
                          done=lambda: drop_fade(widget, 1.0)))
    widget._tween_group = group
    return group


def animate_fade(widget, alpha, duration=ANIM_MS, parent=None, done=None):
    """Плавно изменить прозрачность виджета (место в вёрстке не меняется)."""
    _cancel_anims(widget)
    eff = fade_effect(widget)
    start = eff.opacity()

    def finish():
        if done is not None:
            done()
        # Вернулась полная непрозрачность — эффект больше не нужен: с ним Qt
        # рисует виджет через отдельный буфер, а это заметно дороже.
        if alpha >= 0.999:
            drop_fade(widget, 1.0)

    group = TweenGroup()
    group.add(tween_value(lambda v: eff.setOpacity(v), start, alpha, duration,
                          _EASE_INOUT_QUAD, done=finish))
    widget._tween_group = group
    return group


class SmoothButton(QPushButton):
    """
    Кнопка с мягкой подсветкой.

    Обычный QPushButton переключает наведение и нажатие мгновенно — это
    заметно «щёлкает». Здесь поверх кнопки рисуется мягкая подсветка,
    которая плавно проявляется и гаснет.
    """

    def _get_hover(self):
        return self._hover

    def _set_hover(self, value):
        self._hover = value
        self.update()

    def _get_press(self):
        return self._press

    def _set_press(self, value):
        self._press = value
        self.update()

    hover = Property(float, _get_hover, _set_hover)
    press = Property(float, _get_press, _set_press)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hover = 0.0
        self._press = 0.0
        self._anim_hover = None
        self._anim_press = None

    def _animate(self, name, target, duration):
        prev = getattr(self, "_anim_" + name)
        if prev is not None:
            prev.stop()
        setter = self._set_hover if name == "hover" else self._set_press
        tween = tween_value(setter, getattr(self, "_" + name), target, duration, _EASE_OUT_QUAD)
        setattr(self, "_anim_" + name, tween)

    # --- события мыши ---
    def enterEvent(self, event):
        super().enterEvent(event)
        self._animate("hover", 1.0, ANIM_FAST)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._animate("hover", 0.0, ANIM_FAST)

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        self._animate("press", 1.0, 90)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self._animate("press", 0.0, 150)

    def _radius(self):
        name = self.objectName()
        if name in ("winbtn", "close"):
            return 7
        if name in ("light", "accept"):
            return 9
        return 8

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._hover <= 0.01 and self._press <= 0.01:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(self.rect().adjusted(1, 1, -1, -1),
                            self._radius(), self._radius())
        if self._hover > 0.01:
            p.fillPath(path, QColor(255, 255, 255, int(16 * self._hover)))
            p.setPen(QPen(QColor(255, 255, 255, int(60 * self._hover)), 1))
            p.drawPath(path)
        if self._press > 0.01:
            p.fillPath(path, QColor(0, 0, 0, int(70 * self._press)))
        p.end()


class SmoothBar(QWidget):
    """
    Шкала прогресса цели: мягкие края, свечение и плавное заполнение.

    Обычный QProgressBar рисует заливку прямоугольником: углы получаются
    острыми и режут глаз, а сама полоса меняет длину рывком. Здесь всё
    рисуется вручную:

    * заливка — «пилюля» с ровно скруглёнными краями (радиус = половина
      толщины), поэтому торцы не «режут»;
    * вокруг заливки — мягкий ореол: несколько всё больших полупрозрачных
      пилюль со всё меньшей плотностью;
    * длина полосы едет плавно, по кривой, а не скачком.
    """

    TRACK_H = 6        # толщина самой полосы
    PAD = 6            # место сверху и снизу под свечение
    SIDE = 6           # место слева и справа, чтобы свечение не срезалось краем
    GLOW_LAYERS = 6    # сколько слоёв в мягком свечении (белая полоса)
    GLOW_PEAK = 85     # плотность самого ближнего слоя
    GLOW_LAYERS_TIGHT = 3   # слоёв в узком свечении (красная полоса)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ratio = 0.0
        self._accent = QColor(ACCENT)
        self._glassy = True
        self._anim = None
        self.setFixedHeight(self.TRACK_H + self.PAD * 2)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    # --- значение ---------------------------------------------------------

    def ratio(self):
        """Доля заполнения: 0.0 — пусто, 1.0 — полностью."""
        return self._ratio

    def set_ratio(self, ratio, animate=True, duration=450):
        """Поставить новую долю; по умолчанию полоса доезжает плавно."""
        ratio = max(0.0, min(1.0, float(ratio)))
        prev = self._anim
        if prev is not None:
            prev.stop()
            self._anim = None
        old = self._ratio
        if not animate or abs(old - ratio) < 0.0008:
            self._ratio = ratio
            self.update()
            return
        self._anim = tween_value(self._set_ratio, old, ratio, duration,
                                 _EASE_INOUT_CUBIC)

    def _set_ratio(self, value):
        self._ratio = max(0.0, min(1.0, float(value)))
        self.update()

    def set_accent(self, color, glassy=True):
        """
        Цвет заливки и вид полоски.

        glassy=True — стеклянная полоса с узким свечением по кромке (красная
        шкала выполненной цели). glassy=False — простая полоса с мягким
        широким свечением (белая шкала прогресса).
        """
        c = QColor(color)
        if c == self._accent and glassy == self._glassy:
            return
        self._accent = c
        self._glassy = bool(glassy)
        self.update()

    # --- отрисовка --------------------------------------------------------

    def _track_rect(self):
        return QRectF(self.SIDE, float(self.PAD),
                      max(1.0, self.width() - self.SIDE * 2), float(self.TRACK_H))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)

        track = self._track_rect()
        radius = self.TRACK_H / 2.0
        p.setBrush(QColor(255, 255, 255, 13))
        p.drawRoundedRect(track, radius, radius)

        ratio = self._ratio
        if ratio <= 0.002:
            p.end()
            return

        color = QColor(self._accent)
        # Свечение всегда того же цвета, что и заливка: белая полоса светится
        # белым, красная — красным.
        strength = 1.0

        width = track.width() * ratio
        fill = QRectF(track.left(), track.top(),
                      max(float(self.TRACK_H), width), float(self.TRACK_H))

        if self._glassy:
            # Красная полоса — стеклянная трубка: узкое свечение по кромке,
            # объёмный градиент и ровный отслеск сверху.
            layers = self.GLOW_LAYERS_TIGHT
            for i in range(layers, 0, -1):
                spread = float(i)
                halo = QRectF(fill.left() - spread * 0.5,
                              fill.top() - spread * 0.6,
                              fill.width() + spread, fill.height() + spread * 1.2)
                c = QColor(color)
                c.setAlpha(int(self.GLOW_PEAK * strength
                               * (layers + 1 - i) ** 2 / float(layers ** 2)))
                p.setBrush(c)
                p.drawRoundedRect(halo, halo.height() / 2.0, halo.height() / 2.0)

            # Заливка ровная: ни светлого верха, ни бликов — чистый цвет.
            p.setBrush(QBrush(color))
            p.drawRoundedRect(fill, radius, radius)
            p.end()
            return

        # Белая полоса — как раньше: мягкое широкое свечение и простой
        # градиент, без стеклянного отслеска.
        layers = self.GLOW_LAYERS
        for i in range(layers, 0, -1):
            spread = float(i)
            halo = QRectF(fill.left() - spread * 0.4, fill.top() - spread,
                          fill.width() + spread * 0.8, fill.height() + spread * 2)
            c = QColor(color)
            c.setAlpha(int(self.GLOW_PEAK * strength
                           * (layers + 1 - i) ** 2 / float(layers ** 2)))
            p.setBrush(c)
            p.drawRoundedRect(halo, halo.height() / 2.0, halo.height() / 2.0)

        top = QColor(color).lighter(112)
        bottom = QColor(color).darker(118)
        grad = QLinearGradient(fill.topLeft(), fill.bottomLeft())
        grad.setColorAt(0.0, top)
        grad.setColorAt(1.0, bottom)
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(fill, radius, radius)

        # Блик у края заливки: полоса выглядит живой, а не «нарисованной».
        head = QPointF(fill.right(), fill.center().y())
        halo_r = self.TRACK_H * 1.8
        head_color = QColor(color).lighter(145)
        head_color.setAlpha(int(90 * strength))
        glow = QRadialGradient(head, halo_r)
        glow.setColorAt(0.0, head_color)
        glow.setColorAt(1.0, QColor(head_color.red(), head_color.green(),
                                    head_color.blue(), 0))
        p.setBrush(QBrush(glow))
        p.drawEllipse(head, halo_r, halo_r)
        p.end()


# --- мелкие виджеты ------------------------------------------------------

class CircleProgress(QWidget):
    """
    Круговая шкала: сколько закрытых целей за период из плана.

    Период и план задаются в ui.py: CIRCLE_PERIOD ("week" — неделя/20 целей,
    "month" — месяц/90 целей) и CIRCLE_TARGET.

    Заполнение круга идёт до 100 % (это план закрытых целей), а дальше
    меняется только цвет: тёмно-красный плавно уходит в розовый и белый.
    Цвет никогда не переключается рывком — он перетекает из оттенка в оттенок.

    Сверх плана круг «ломается»: из его обода вырываются треугольные куски
    и улетают наружу по своему радиусу, а на их месте остаются настоящие
    дыры. Первый выстрел идёт веером из правой верхней части круга, дальше
    куски вылетают со всех сторон. Чем больше закрыто целей сверх плана,
    тем больше кусков вылетело и тем рванее выглядит сам круг.

    Красное мигание: когда круг пробивает план и когда из него вылетают
    куски, он вспыхивает красным — дуга, ореол и куски становятся красными
    и гаснут обратно в белый. Вспышка мигает ровно два раза. Никаких
    дополнительных красных кругов вокруг кольца — только сам круг.
    """

    RING = 130        # диаметр дуги
    BAND = 12         # толщина кольца
    BURST_COUNT = 10  # первый выстрел при пробитии 100 %
    PER_EXTRA = 4     # сколько кусков добавляется за каждую цель сверх плана
    SHARD_MAX = 90    # больше кусков не копим
    FLIGHT = 0.85     # длительность полёта, с
    FLASH_RED = 0.7   # длительность красной вспышки, с (два пульса)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(248, 248)
        self._value = 0.0      # прогресс: доля плана (может быть больше 1)
        self._target = 0.0
        self._caption = ""
        self._anim = None
        self._breaks = []      # вырванные куски: ang — угол, t0 — когда вылетел
        self._fired_once = False   # вспышка помех уже была за этот период
        self._glow = self._make_shard_glow()
        self._glow_red = self._make_shard_glow((255, 59, 48))
        self._fly_timer = QTimer(self)
        self._fly_timer.setTimerType(Qt.PreciseTimer)
        self._fly_timer.timeout.connect(self._on_fly)
        self._fly_timer.setInterval(11)
        # тряска круга при разлёте осколков
        self._shake_until = 0.0
        self._shake_power = 0.0
        self._shake_timer = QTimer(self)
        self._shake_timer.setTimerType(Qt.PreciseTimer)
        self._shake_timer.timeout.connect(self._on_shake)
        self._shake_timer.setInterval(11)
        # красная вспышка: при пробое плана и при разлёте кусков
        self._flash_until = 0.0
        self._flash_dur = self.FLASH_RED
        self._flash_power = 0.0
        self._flash_timer = QTimer(self)
        self._flash_timer.setTimerType(Qt.PreciseTimer)
        self._flash_timer.timeout.connect(self._on_flash)
        self._flash_timer.setInterval(11)

    def flash_red(self, duration=None):
        """Круг вспыхивает красным — при пробое 100 % и при тряске."""
        dur = self.FLASH_RED if duration is None else float(duration)
        self._flash_dur = dur
        self._flash_until = max(self._flash_until, time.monotonic() + dur)
        self._flash_power = 1.0
        if not self._flash_timer.isActive():
            self._flash_timer.start()

    def _on_flash(self):
        if time.monotonic() >= self._flash_until:
            self._flash_timer.stop()
            self._flash_power = 0.0
        self.update()

    def _flash_amount(self):
        """
        Насколько сейчас красная вспышка: 0 — нет, 1 — полный красный.

        Вспышка мигает ровно ДВА раза: сначала короткий яркий пульс, потом
        чуть позже второй, и гаснет.
        """
        if self._flash_power <= 0.01:
            return 0.0
        left = self._flash_until - time.monotonic()
        if left <= 0:
            return 0.0
        dur = max(0.01, self._flash_dur)
        u = 1.0 - left / dur        # 0 — начало вспышки, 1 — конец
        p1 = math.exp(-((u - 0.10) / 0.10) ** 2)
        p2 = 0.9 * math.exp(-((u - 0.50) / 0.13) ** 2)
        return min(1.0, self._flash_power * (p1 + p2))

    def shake(self, power=1.0):
        """Круг задрожал: короткое смещение влево-вправо."""
        self._shake_power = max(self._shake_power, power)
        self._shake_until = time.monotonic() + 0.55
        self._shake_timer.start()
        # тряска всегда с красной вспышкой
        self.flash_red()

    def _on_shake(self):
        if time.monotonic() >= self._shake_until:
            self._shake_timer.stop()
            self._shake_power = 0.0
        self.update()

    @staticmethod
    def _make_shard_glow(color=(255, 255, 255)):
        """Мягкий ореол под куском — такой же, как у осколков на фоне."""
        side = 64
        img = QImage(side, side, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        grad = QRadialGradient(QPointF(side / 2.0, side / 2.0), side / 2.0)
        r, g, b = color
        grad.setColorAt(0.0, QColor(r, g, b, 160))
        grad.setColorAt(0.32, QColor(r, g, b, 80))
        grad.setColorAt(0.66, QColor(r, g, b, 20))
        grad.setColorAt(1.0, QColor(r, g, b, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawEllipse(QPointF(side / 2.0, side / 2.0), side / 2.0, side / 2.0)
        p.end()
        return img

    def _get_value(self):
        return self._value

    def _set_value(self, value):
        self._value = max(0.0, value)
        self.update()

    # Property нужен, чтобы значение можно было плавно менять анимацией
    value = Property(float, _get_value, _set_value)

    def _get_burst(self):
        return self._burst_t

    def _set_burst(self, value):
        self._burst_t = float(value)
        self.update()

    # Сигнал: круг пробил план — можно включить вспышку помех.
    fired = Signal()

    def set_progress(self, ratio, caption=""):
        """
        Поставить новый прогресс: доля от плана (1.0 — это план целей).

        Дуга доедет плавно, а не скачком. Значение больше 1 — перевыполнение
        плана: круг уже полный, меняется только цвет. Пока план выполнен,
        осколков вокруг круга становится больше с каждой закрытой целью
        сверх плана.
        """
        self._caption = caption
        prev = self._target
        self._target = max(0.0, ratio)
        if self._target >= 1.0:
            # Помехи вспыхивают только в момент пробития плана, а не на
            # каждом шаге сверх него.
            if prev < 1.0 and not self._fired_once:
                self._fired_once = True
                self.fired.emit()
                # круг вспыхивает красным в момент пробития плана
                self.flash_red()
            self._sync_shards()
        elif prev >= 1.0:
            # Новый период — прошлые осколки убираем.
            self.clear_burst()
            self._fired_once = False
        prev_anim = getattr(self, "_anim", None)
        if prev_anim is not None:
            prev_anim.stop()
        self._anim = tween_value(self._set_value, self._value, max(0.0, ratio),
                                 500, _EASE_INOUT_CUBIC)

    def clear_burst(self):
        """Убрать осколки от прежнего периода."""
        self._breaks.clear()
        self._fired_once = False
        self.update()

    def _sync_shards(self):
        """
        Сколько кусков должно быть вырвано из круга.

        План выполнен — первый выстрел сразу (веером из правой верхней
        части), а за каждую цель сверх плана кусков становится на
        `PER_EXTRA` больше, и они вылетают со всех сторон.

        Куски отрываются не разом: каждый уходит со своей задержкой,
        поэтому дыры в ободе появляются по одной, а не все сразу.
        """
        excess = max(0, round((self._target - 1.0) * CIRCLE_TARGET))
        want = min(self.BURST_COUNT + excess * self.PER_EXTRA, self.SHARD_MAX)
        have = len(self._breaks)
        if want == have:
            return
        if want < have:
            # Целей стало меньше (сменился период) — лишние убираем.
            self._breaks = self._breaks[:want]
            self.update()
            return
        rnd = random.Random()
        now = time.monotonic()
        added = want - have
        for i in range(added):
            # вся первая серия — пробой начальной точки дуги,
            # дальше круг ломается в случайных местах
            punch = have + i < self.BURST_COUNT
            self._breaks.append(
                self._make_break(self._breaks, rnd, now, punch))
        self._fly_timer.start()
        # Круг дрожит, пока из него вылетают куски.
        self.shake(min(1.0, 0.5 + added * 0.12))

    def _make_break(self, breaks, rnd, now, punch):
        """
        Один вырванный кусок.

        Первая серия — пробой начальной точки дуги: куски вылетают
        оттуда веером по ходу движения дуги. Дальше круг ломается
        в случайных местах, и каждый кусок уходит по своему радиусу.
        """
        if punch:
            # Пробой начальной точки дуги (верх круга) — куски оттуда.
            origin = 90.0 + rnd.uniform(-22, 14)
            # Летят по ходу дуги — вправо, широким веером.
            direction = rnd.uniform(-64, 40)
            travel = rnd.uniform(24, 54)
            # лёгкий вынос наружу, чтобы кусок не лип к ободу
            lift = travel * 0.18
        else:
            # Остальной круг ломается в случайных местах.
            origin = rnd.uniform(0, 360)
            direction = origin + rnd.uniform(-14, 14)
            travel = rnd.uniform(12, 30)
            lift = 0.0
        size = rnd.uniform(11, 19)
        return {
            # где кусок оторвался от обода (там будет дыра)
            "origin": origin,
            # куда он полетит
            "dir": direction,
            # половина ширины дыры в радианах — по ней вырезается треугольник
            "hw": size * 0.38 / (self.RING / 2.0),
            # насколько глубоко скол врезается в обод (не всегда насквозь)
            "depth": rnd.uniform(0.45, 1.25),
            # скол не по центру, а с уходом в сторону — так меньше симметрии
            "skew": rnd.uniform(-0.9, 0.9),
            "t0": now,                          # когда вылетел
            "dur": self.FLIGHT * rnd.uniform(0.75, 1.25),
            "travel": travel,                 # на сколько улетел от круга
            "size": size,
            "rot": rnd.uniform(0, 360),
            "spin": rnd.uniform(-260, 260),   # крутится, пока летит
        }

    @staticmethod
    def _free_slot(breaks, rnd):
        """Найти на окружности самое пустое место под новый кусок."""
        if not breaks:
            return rnd.uniform(0, 360)
        taken = sorted(b["ang"] % 360.0 for b in breaks)
        best_gap = 0.0
        best_mid = rnd.uniform(0, 360)
        for i, a in enumerate(taken):
            b = taken[(i + 1) % len(taken)]
            gap = (b - a) % 360.0
            if gap <= 0:
                continue
            mid = (a + gap / 2.0) % 360.0
            if gap > best_gap:
                best_gap = gap
                best_mid = mid
        return best_mid + rnd.uniform(-6, 6)

    def _on_fly(self):
        """Пока куски в полёте — перерисовываем круг."""
        now = time.monotonic()
        flying = False
        for b in self._breaks:
            if now - b["t0"] < b["dur"]:
                flying = True
                break
        if not flying:
            self._fly_timer.stop()
        self.update()

    def _draw_breaks(self, p, cx, cy, flash=0.0):
        """Вырванные куски: вылетают и остаются на месте."""
        if not self._breaks:
            return
        now = time.monotonic()
        r0 = self.RING / 2.0 + self.BAND / 2.0
        glow = self._glow
        if flash > 0.01:
            glow = self._glow_red
        for b in self._breaks:
            elapsed = now - b["t0"]
            if elapsed < 0:
                continue               # ещё не вылетел
            t = min(1.0, elapsed / b["dur"])
            # резкий отрыв: сначала быстро, потом мягкая остановка
            ease = 1 - (1 - t) ** 5
            # кусок отрывается со своего места на ободе и летит по прямой
            o = math.radians(b["origin"])
            d = math.radians(b["dir"])
            lift = b.get("lift", 0.0)
            x = (cx + (r0 + lift * ease) * math.cos(o)
                 + b["travel"] * ease * math.cos(d))
            y = (cy - (r0 + lift * ease) * math.sin(o)
                 - b["travel"] * ease * math.sin(d))
            size = b["size"]
            rot = b["rot"] + b["spin"] * ease
            fade = min(1.0, elapsed / 0.30)   # мягкое проявление
            # свечение — мягкий ореол под куском
            g = size * 3.4
            p.setOpacity(0.55 * fade)
            p.drawImage(QRectF(x - g / 2.0, y - g / 2.0, g, g), glow)
            p.setOpacity(1.0)
            # сам кусок — треугольный обломок
            pts = [(-0.5, 0.45), (0.55, 0.2), (0.1, -0.6)]
            p.save()
            p.translate(x, y)
            p.rotate(rot)
            poly = QPolygonF([QPointF(px * size, py * size) for px, py in pts])
            if flash > 0.01:
                piece = QColor(255, 59, 48)
            else:
                piece = QColor(255, 255, 255)
            p.setBrush(QColor(piece.red(), piece.green(), piece.blue(), int(26 * fade)))
            p.setPen(QPen(QColor(piece.red(), piece.green(), piece.blue(),
                                  int(200 * fade)), 1.1))
            p.drawPolygon(poly)
            p.restore()

    def _ring_path(self, cx, cy, start_deg, span_deg):
        """
        Полоса кольца с настоящими дырами.

        Кольцо рисуется заливкой (а не обводкой), поэтому в нём можно
        вырезать дыры: место, откуда вырвался кусок. Дыра по форме —
        треугольник, такой же, как сам кусок.

        Сам круг остаётся ровным: искривлять его нельзя, ломается только
        обод — вырезанными сколами.
        """
        path = QPainterPath()
        r_out = self.RING / 2.0 + self.BAND / 2.0
        r_in = self.RING / 2.0 - self.BAND / 2.0
        steps = max(48, int(360 * span_deg / 360.0))

        # внешний контур — вперёд по часовой стрелке
        for i in range(steps + 1):
            deg = start_deg - span_deg * i / steps
            rad = math.radians(deg)
            x = cx + r_out * math.cos(rad)
            y = cy - r_out * math.sin(rad)
            if i == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        # внутренний контур — обратно, полоса получается замкнутой
        for i in range(steps, -1, -1):
            deg = start_deg - span_deg * i / steps
            rad = math.radians(deg)
            x = cx + r_in * math.cos(rad)
            y = cy - r_in * math.sin(rad)
            path.lineTo(x, y)
        path.closeSubpath()

        # дыры — треугольники, вырезанные из кольца
        for b in self._breaks:
            if self._has_left(b):
                self._cut_hole(path, cx, cy, b)
        # правило намотки «нечётно» — треугольники вырезают дыры
        path.setFillRule(Qt.OddEvenFill)
        return path

    def _has_left(self, b):
        """Кусок уже оторвался от круга — можно вырезать его место."""
        return time.monotonic() - b["t0"] >= 0

    def _cut_hole(self, path, cx, cy, b):
        """Вырезать из кольца треугольный скол на месте вырванного куска."""
        ang = math.radians(b["origin"])
        hw = b["hw"]
        skew = b.get("skew", 0.0)
        depth = b.get("depth", 1.0)
        half = self.BAND / 2.0
        r_mid = self.RING / 2.0
        # внешний край скола — на кромке обода, но не по центру
        r_out = r_mid + half
        r_in = r_mid + half - 2 * half * depth
        a1 = ang - hw * (1.0 + skew)
        a2 = ang + hw * (1.0 - skew)
        p1 = QPointF(cx + r_out * math.cos(a1), cy - r_out * math.sin(a1))
        p2 = QPointF(cx + r_out * math.cos(a2), cy - r_out * math.sin(a2))
        p3 = QPointF(cx + r_in * math.cos(ang), cy - r_in * math.sin(ang))
        path.moveTo(p1)
        path.lineTo(p2)
        path.lineTo(p3)
        path.closeSubpath()

    def _roughness(self):
        """Насколько обод рваный (растёт с превышением плана)."""
        excess = max(0.0, (self._value - 1.0) * CIRCLE_TARGET)
        return min(2.6, excess * 0.7)

    def _arc_brush(self, rect, fill, flash=0.0):
        """
        Кисть для дуги: один цвет с мягким переливом оттенков.

        Никакого резкого старта: дуга не «начинается» другим цветом, а
        чуть темнеет и светлеет по кругу. В месте соединения оттенок
        совпадает, поэтому стыка не видно.

        Во время красной вспышки цвет дуги уходит в красный.
        """
        base = progress_color(self._value)
        if flash > 0.01:
            base = mix_colors(base, ACCENT, min(1.0, flash))
        grad = QConicalGradient(rect.center(), 90)
        grad.setColorAt(0.0, QColor(mix_colors(base, "#000000", 0.14)))
        grad.setColorAt(0.5, QColor(mix_colors(base, "#ffffff", 0.14)))
        grad.setColorAt(1.0, QColor(mix_colors(base, "#000000", 0.14)))
        return QBrush(grad)

    def _shake_offset(self):
        """Смещение круга от тряски: чем ближе к концу, тем меньше."""
        if self._shake_power <= 0.01:
            return 0.0, 0.0
        left = max(0.0, self._shake_until - time.monotonic())
        power = self._shake_power * (left / 0.55) ** 2
        return random.uniform(-2.6, 2.6) * power, random.uniform(-1.8, 1.8) * power

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        shake_x, shake_y = self._shake_offset()
        p.translate(shake_x, shake_y)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        side = self.RING
        rect = QRectF(cx - side / 2.0, cy - side / 2.0, side, side)

        fill = min(self._value, 1.0)
        flash = self._flash_amount()

        if self._breaks:
            # Сверх плана в ободе настоящие дыры: там, откуда вырвались
            # куски. Рисуем полосу заливкой — обводкой дыр не сделать.
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(TRACK)))
            p.drawPath(self._ring_path(cx, cy, 90.0, 360.0))
            if fill > 0.001:
                brush = self._arc_brush(rect, fill, flash)
                p.setBrush(brush)
                p.drawPath(self._ring_path(cx, cy, 90.0, 360.0 * fill))
                if fill < 0.999:
                    # скруглённый конец дуги — как у обводки
                    end = math.radians(90.0 - 360.0 * fill)
                    r = self.RING / 2.0
                    p.setBrush(brush)
                    p.drawEllipse(QPointF(cx + r * math.cos(end),
                                          cy - r * math.sin(end)),
                                  self.BAND / 2.0, self.BAND / 2.0)
        else:
            pen = QPen(QColor(TRACK), 12)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            # В Qt углы drawArc задаются в 1/16 градуса — умножаем на 16.
            p.drawArc(rect, 0, 360 * 16)
            if fill > 0.001:
                # При нуле дугу не рисуем: иначе Qt ставит кружок от
                # скруглённой кромки пера даже при нулевой длине.
                pen = QPen(self._arc_brush(rect, fill, flash), 12)
                pen.setCapStyle(Qt.RoundCap)
                p.setPen(pen)
                p.drawArc(rect, 90 * 16, -360 * 16 * fill)

        self._draw_breaks(p, cx, cy, flash)

        font = QFont(UI_FONT, 20)
        font.setBold(True)
        p.setFont(font)
        if flash > 0.01:
            p.setPen(QColor(255, 59, 48))
        else:
            p.setPen(QColor(TEXT))
        p.drawText(QRectF(cx - 80, cy - 34, 160, 44), Qt.AlignCenter,
                   f"{round(self._value * 100)}%")

        font = QFont(UI_FONT, 9)
        p.setFont(font)
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(cx - 80, cy + 8, 160, 22), Qt.AlignCenter, self._caption)


class MonthGraph(QWidget):
    """
    Календарь месяца: недели идут по строкам, дни — по столбцам.
    Насыщенность ячейки — сколько закрыто в этот день (целей и задач): три
    и больше — красным, два — тусклее, одно — еле заметно. Клик по числу
    выбирает этот день: список задач в окне обновляется.
    """

    CELL = 18
    GAP = 3
    HEADER = 12

    dayClicked = Signal(int)   # номер дня в месяце

    def __init__(self, parent=None):
        super().__init__(parent)
        today = store.current_day()
        self.year = today.year
        self.month = today.month
        self.planned = {}
        self.closed = {}
        self.selected = today.day
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Нажми на число — покажутся задачи этого дня")
        self._apply_size()

    def mousePressEvent(self, event):
        """Клик по ячейке — выбрать этот день."""
        p = event.position()
        col = int(p.x() // (self.CELL + self.GAP))
        row = int((p.y() - self.HEADER) // (self.CELL + self.GAP))
        if p.y() < self.HEADER or row < 0 or not (0 <= col < 7):
            return
        first, days = calendar.monthrange(self.year, self.month)
        day = row * 7 + col - first + 1
        if 1 <= day <= days:
            self.dayClicked.emit(day)

    def _rows(self):
        """Сколько строк (недель) нужно этому месяцу."""
        first, days = calendar.monthrange(self.year, self.month)
        return (first + days + 6) // 7

    def _apply_size(self):
        self.setFixedSize(self.CELL * 7 + self.GAP * 6,
                          self.HEADER + self._rows() * (self.CELL + self.GAP))

    def set_month(self, year, month, planned, closed, selected=None):
        self.year = year
        self.month = month
        self.planned = planned
        self.closed = closed
        if selected is not None:
            self.selected = selected
        self._apply_size()
        self.update()

    def _cell_color(self, planned, closed):
        """Цвет ячейки: чем больше задач закрыто в этот день, тем ярче красный."""
        if closed >= 3:
            return QColor(255, 59, 48, 255)
        if closed == 2:
            return QColor(255, 59, 48, 165)
        if closed == 1:
            return QColor(255, 59, 48, 85)
        if planned:
            # Задачи запланированы, но ещё не выполнены — еле заметное пятно.
            return QColor(255, 59, 48, 40)
        return QColor(255, 255, 255, 14)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        first, days = calendar.monthrange(self.year, self.month)
        today = store.current_day()

        font = QFont(UI_FONT, 6)
        p.setFont(font)
        p.setPen(QColor(160, 160, 170, 170))
        for i, name in enumerate(["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]):
            rect = QRectF(i * (self.CELL + self.GAP), 0, self.CELL, self.HEADER - 2)
            p.drawText(rect, Qt.AlignCenter, name)

        for r in range(self._rows()):
            for c in range(7):
                day = r * 7 + c - first + 1
                if day < 1 or day > days:
                    continue
                rect = QRectF(c * (self.CELL + self.GAP),
                              self.HEADER + r * (self.CELL + self.GAP),
                              self.CELL, self.CELL)
                count = self.planned.get(day, 0)
                closed = self.closed.get(day, 0)
                is_today = (today.year, today.month, today.day) == (self.year, self.month, day)
                is_selected = day == self.selected

                p.setPen(Qt.NoPen)
                p.setBrush(self._cell_color(count, closed))
                p.drawRoundedRect(rect, 5, 5)

                if is_selected:
                    # выбранный день — белая рамка
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(255, 255, 255, 220), 1.4))
                    p.drawRoundedRect(rect, 5, 5)
                elif is_today:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(255, 59, 48, 230), 1.2))
                    p.drawRoundedRect(rect, 5, 5)

                p.setFont(font)
                if closed:
                    num_color = QColor(255, 255, 255, 245)
                elif count:
                    num_color = QColor(255, 255, 255, 170)
                else:
                    num_color = QColor(255, 255, 255, 65)
                if is_selected:
                    num_color = QColor(255, 255, 255, 245)
                p.setPen(num_color)
                p.drawText(rect, Qt.AlignCenter, str(day))


class TaskCheck(QWidget):
    """Чекбокс, нарисованный вручную: квадрат + галочка."""

    def __init__(self, text, checked=False, parent=None):
        super().__init__(parent)
        self._checked = checked
        self._hover = False
        self._text = text
        self._clickable = True
        self._pop = 1.0          # насколько «прорисована» галочка: 0..1
        self._anim = None
        self._font = QFont(UI_FONT, 9)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setFixedHeight(24)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        # Галочка рисуется каждый кадр (окно полупрозрачное), поэтому путь и
        # обрезанный текст считаем один раз, а не на каждой отрисовке.
        self._check_path = QPainterPath()
        self._check_path.moveTo(3.5, 8)
        self._check_path.lineTo(6.5, 11)
        self._check_path.lineTo(11.5, 4.5)
        self._check_length = self._check_path.length()
        self._elided = None
        self._elided_width = -1

    def _get_pop(self):
        return self._pop

    def _set_pop(self, value):
        self._pop = value
        self.update()

    # Property — чтобы галочка могла «прорисовываться» по анимации
    pop = Property(float, _get_pop, _set_pop)

    def is_checked(self):
        return self._checked

    def set_checked(self, value):
        self._checked = value
        self.update()

    def set_clickable(self, value):
        """В закрытой цели задачи не переключаются — их состояние не сбить."""
        self._clickable = value
        self.setCursor(Qt.PointingHandCursor if value else Qt.ArrowCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._clickable:
            self._checked = not self._checked
            self.update()
            self.toggled.emit(self._checked)
            self._animate_pop()

    def _animate_pop(self):
        """Галочка плавно прорисовывается, как будто её рисуют чернилами."""
        if not self._checked:
            self._pop = 1.0
            self.update()
            return
        if self._anim is not None:
            self._anim.stop()
        self._anim = tween_value(self._set_pop, 0.0, 1.0, 240, _EASE_OUT_CUBIC)

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    toggled = Signal(bool)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(0, (self.height() - 15) / 2, 15, 15)

        if self._checked:
            p.setBrush(QColor(DONE))
            p.setPen(QPen(QColor(DONE), 1.3))
        else:
            p.setBrush(QColor(255, 255, 255, 22))
            p.setPen(QPen(QColor(255, 255, 255, 110 if self._hover else 60), 1.3))
        p.drawRoundedRect(box, 4, 4)

        if self._checked:
            pen = QPen(QColor("#0a0a0c"), 1.8)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            if self._pop < 0.999:
                # Пока галочка прорисовывается — режем штрих пунктиром, а
                # смещением двигаем начало штриха. Когда прорисовка кончена,
                # пунктир не нужен: он заметно удорожает отрисовку.
                pen.setDashPattern([self._check_length, self._check_length])
                pen.setDashOffset(self._check_length * (1 - self._pop))
            p.setPen(pen)
            p.drawPath(self._check_path)

        p.setFont(self._font)
        p.setPen(QColor(TEXT))
        rect = QRectF(22, 0, max(0, self.width() - 22), self.height())
        p.drawText(rect, Qt.AlignVCenter | Qt.AlignLeft, self._elided_text(rect.width()))

    def _elided_text(self, width):
        """Обрезанный по ширине текст задачи — считаем только при изменении."""
        width = int(width)
        if self._elided is None or self._elided_width != width:
            self._elided = self.fontMetrics().elidedText(self._text, Qt.ElideRight, width)
            self._elided_width = width
        return self._elided


class IconButton(QWidget):
    """
    Лёгкая кнопка-иконка — крестик у задачи.

    Обычная кнопка Qt со стилями рисуется через QStyleSheetStyle: в списке
    задач их десятки, и каждая перерисовывается каждый кадр (окно
    полупрозрачное). Этот виджет рисует сам — два штриха и ничего больше.
    """

    clicked = Signal()

    def __init__(self, text="×", parent=None):
        super().__init__(parent)
        self._text = text
        self._hover = False
        self._press = False
        self.setFixedSize(22, 24)
        self.setCursor(Qt.PointingHandCursor)

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press = True
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._press:
            self._press = False
            self.update()
            self.clicked.emit()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self._press:
            color = QColor(RED)
        elif self._hover:
            color = QColor(TEXT)
        else:
            color = QColor(MUTED)
        pen = QPen(color, 1.4)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawText(self.rect(), Qt.AlignCenter, self._text)


class FoldLabel(QLabel):
    """Надпись, на которую можно нажать — чтобы свернуть или развернуть блок."""

    clicked = Signal()

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


# --- диалоги -------------------------------------------------------------

class GoalDialog(QDialog):
    """Создание и редактирование цели."""

    def __init__(self, goal=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Цель")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Например: выучить английский до уровня B2")
        layout.addWidget(self.title_edit)

        self.note_edit = QTextEdit()
        self.note_edit.setPlaceholderText("Зачем это нужно (необязательно)")
        self.note_edit.setFixedHeight(80)
        layout.addWidget(self.note_edit)

        row = QHBoxLayout()
        self.deadline_check = QCheckBox("Срок")
        self.date_edit = QDateEdit(QDate(store.current_day().year, store.current_day().month, store.current_day().day))
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        self.date_edit.setCalendarPopup(True)
        row.addWidget(self.deadline_check)
        row.addWidget(self.date_edit)
        row.addStretch(1)
        layout.addLayout(row)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Сохранить")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if goal:
            self.title_edit.setText(goal.get("title", ""))
            self.note_edit.setPlainText(goal.get("note", ""))
            deadline = goal.get("deadline")
            if deadline:
                self.deadline_check.setChecked(True)
                self.date_edit.setDate(QDate.fromString(deadline, "yyyy-MM-dd"))
        self.title_edit.setFocus()
        # Помехи и на диалогах — слой общий для всего приложения.
        self.glitch = attach_glitch(self)

    def values(self):
        title = self.title_edit.text().strip()
        note = self.note_edit.toPlainText().strip()
        deadline = (self.date_edit.date().toString("yyyy-MM-dd")
                    if self.deadline_check.isChecked() else None)
        return title, note, deadline


class TaskDialog(QDialog):
    """Добавление одной подзадачи."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Новая задача")
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Что нужно сделать?")
        self.edit.returnPressed.connect(self.accept)
        layout.addWidget(self.edit)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Добавить")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.edit.setFocus()
        # Помехи и на диалогах — слой общий для всего приложения.
        self.glitch = attach_glitch(self)

    def value(self):
        return self.edit.text().strip()


class NewGoalRow(QFrame):
    """
    Строка создания новой цели прямо в списке: поле ввода и кнопка
    «Сохранить» справа. Модального окна больше нет — ввод идёт на месте.
    """

    saveRequested = Signal(str)
    cancelled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        # Без своей красной рамки: красная обводка остаётся только у поля ввода
        # (при фокусе), иначе получается двойная обводка.
        self.setStyleSheet(
            f"#card {{ background: {GLASS_CARD}; border: 1px solid {GLASS_BORDER};"
            f" border-radius: 10px; }}")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 10, 4)
        row.setSpacing(6)

        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Название новой цели…")
        self.edit.setFixedHeight(26)
        self.edit.returnPressed.connect(self._submit)
        row.addWidget(self.edit, 1)

        self.save = SmoothButton("Сохранить")
        self.save.setObjectName("primary")
        self.save.setFixedHeight(26)
        self.save.clicked.connect(self._submit)
        row.addWidget(self.save)

        # Кнопка активна, только когда есть текст
        self.edit.textChanged.connect(lambda t: self.save.setEnabled(bool(t.strip())))
        self.save.setEnabled(False)

    def start_edit(self):
        self.edit.setFocus()

    def _submit(self):
        title = self.edit.text().strip()
        if title:
            self.saveRequested.emit(title)
        else:
            self.cancelled.emit()


# --- непринятая цель -------------------------------------------------------

class PendingGoalRow(QFrame):
    """
    Строка цели, которую ещё не приняли к выполнению.

    Пока цель не принята, она живёт отдельно от рабочего списка: название,
    кнопка «✓ Принять» и стрелка, которая раскрывает панель с задачами.
    """

    accepted = Signal(str)
    deleted = Signal(str)
    hidden = Signal(str)
    taskSubmitted = Signal(str, str, str)   # (id цели, текст, дата)

    def __init__(self, goal, day=None, parent=None):
        super().__init__(parent)
        self.goal = goal
        self.day = day
        self._expanded = False
        self.setObjectName("pending")
        # Строки непринятых целей — обычное тёмное стекло. Голубым в них
        # выделена только кнопка «Принять».
        self.setStyleSheet(
            f"QFrame#pending {{ background: {GLASS_CARD}; border: 1px solid {GLASS_BORDER};"
            f" border-radius: 10px; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 2, 4, 2)
        root.setSpacing(3)

        lay = QHBoxLayout()
        lay.setSpacing(6)

        self.title = QLabel(goal.get("title", ""))
        font = QFont(UI_FONT, 10)
        self.title.setFont(font)
        self.title.setStyleSheet(f"color: {TEXT};")
        self.title.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        keep_text_height(self.title)
        lay.addWidget(self.title, 1)

        self.count = QLabel()
        self.count.setStyleSheet(f"color: {MUTED}; font-size: 8pt;")
        keep_text_height(self.count)
        lay.addWidget(self.count)

        # стрелка раскрывает панель с задачами — стоит слева от «Принять»
        self.btn_toggle = SmoothButton("▾")
        self.btn_toggle.setObjectName("ghost")
        self.btn_toggle.setFixedWidth(24)
        self.btn_toggle.setFixedHeight(26)
        self.btn_toggle.setToolTip("Задачи цели")
        self.btn_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_toggle.clicked.connect(self.toggle_panel)
        lay.addWidget(self.btn_toggle)

        # У цели на паузе — синяя кнопка «Пауза» (нажатие возвращает цель в
        # работу), у обычной — белое стекло «✓ Принять».
        paused = bool(goal.get("paused_at"))
        btn_ok = SmoothButton("Пауза" if paused else "✓ Принять")
        btn_ok.setObjectName("accept" if paused else "light")
        btn_ok.setFixedHeight(26)
        btn_ok.setToolTip("Вернуть цель в работу" if paused
                          else "Принять цель к выполнению")
        btn_ok.setCursor(Qt.PointingHandCursor)
        btn_ok.clicked.connect(lambda: self.accepted.emit(self.goal["id"]))
        lay.addWidget(btn_ok)
        self.btn_ok = btn_ok

        btn_hide = SmoothButton("Скрыть")
        btn_hide.setObjectName("ghost")
        btn_hide.setFixedHeight(26)
        btn_hide.setToolTip("Скрыть цель: она уйдёт в блок «Скрытые цели»")
        btn_hide.setCursor(Qt.PointingHandCursor)
        btn_hide.clicked.connect(lambda: self.hidden.emit(self.goal["id"]))
        lay.addWidget(btn_hide)

        btn_del = SmoothButton("×")
        btn_del.setObjectName("ghost")
        btn_del.setFixedWidth(26)
        btn_del.setFixedHeight(26)
        btn_del.setToolTip("Удалить цель")
        btn_del.clicked.connect(lambda: self.deleted.emit(self.goal["id"]))
        lay.addWidget(btn_del)
        root.addLayout(lay)

        # --- панель задач (раскрывается стрелкой) ---
        self.panel = QWidget()
        panel_lay = QVBoxLayout(self.panel)
        panel_lay.setContentsMargins(22, 2, 0, 2)
        panel_lay.setSpacing(2)

        input_row = QHBoxLayout()
        input_row.setSpacing(4)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Что нужно сделать?")
        self.edit.setFixedHeight(26)
        self.edit.returnPressed.connect(self.submit_task)
        input_row.addWidget(self.edit, 1)

        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM")
        self.date_edit.setFixedWidth(62)
        self.date_edit.setFixedHeight(26)
        self.date_edit.setMinimumDate(QDate(2000, 1, 1))
        self.date_edit.setSpecialValueText("—")
        if day:
            d = store.parse_date(day)
            if d:
                self.date_edit.setDate(QDate(d.year, d.month, d.day))
        input_row.addWidget(self.date_edit)

        self.save = SmoothButton("Сохранить")
        self.save.setObjectName("light")
        self.save.setFixedHeight(26)
        self.save.setEnabled(False)
        self.save.clicked.connect(self.submit_task)
        input_row.addWidget(self.save)
        panel_lay.addLayout(input_row)

        self.tasks_box = QVBoxLayout()
        self.tasks_box.setSpacing(1)
        panel_lay.addLayout(self.tasks_box)
        root.addWidget(self.panel)
        self.panel.setVisible(False)

        self.edit.textChanged.connect(lambda t: self.save.setEnabled(bool(t.strip())))
        self.refresh_tasks()

    def refresh_tasks(self):
        """Список задач цели: обновляем на месте, без полной перерисовки."""
        tasks = self.goal.get("tasks") or []
        rows = getattr(self, "_task_labels", None)
        if rows is None:
            rows = {}
            self._task_labels = rows
        ids = [t.get("id") for t in tasks]

        # 1. ушедшие задачи растворяются
        for tid in list(rows.keys()):
            if tid in ids:
                continue
            label = rows.pop(tid)
            animate_out(label, parent=self,
                        done=lambda l=label: self._drop_task_label(l))

        # 2. новые появляются, прежние обновляются на месте
        for task in tasks:
            tid = task.get("id")
            day = store.parse_date(task.get("date"))
            text = f"• {task.get('title', '')}"
            if day:
                text += f"   {day.strftime('%d.%m')}"
            label = rows.get(tid)
            if label is None:
                label = QLabel(text)
                label.setStyleSheet(f"color: {MUTED}; font-size: 9pt;")
                rows[tid] = label
                self.tasks_box.addWidget(label)
                animate_in(label, parent=self)
            elif label.text() != text:
                label.setText(text)

        self.count.setText(f"{len(tasks)} " + plural_tasks(len(tasks)))
        set_shown(self.count, bool(tasks))
        keep_text_height(self.count)

    def _drop_task_label(self, label):
        """Убрать подпись задачи из вёрстки и удалить."""
        self.tasks_box.removeWidget(label)
        label.setParent(None)
        label.deleteLater()

    def refresh(self):
        """Обновить строку на месте: название, задачи и кнопка принятия."""
        self.title.setText(self.goal.get("title", ""))
        keep_text_height(self.title)
        self.refresh_tasks()
        paused = bool(self.goal.get("paused_at"))
        self.btn_ok.setText("Пауза" if paused else "✓ Принять")
        # Стиль кнопки меняем, только когда он реально другой: unpolish/polish
        # заставляют Qt перерисовать виджет, и на ровном месте кнопка «моргала».
        name = "accept" if paused else "light"
        if getattr(self, "_ok_name", None) != name:
            self._ok_name = name
            self.btn_ok.setObjectName(name)
            self.btn_ok.style().unpolish(self.btn_ok)
            self.btn_ok.style().polish(self.btn_ok)
        self.btn_ok.setToolTip("Вернуть цель в работу" if paused
                               else "Принять цель к выполнению")

    def toggle_panel(self):
        """Раскрыть или свернуть панель с задачами."""
        self._expanded = not self._expanded
        self.panel.setVisible(self._expanded)
        self.btn_toggle.setText("▴" if self._expanded else "▾")
        if self._expanded:
            self.edit.setFocus()

    def submit_task(self):
        """Добавить задачу к непринятой цели."""
        title = self.edit.text().strip()
        if not title:
            return
        value = self.date_edit.date()
        date_str = (None if value == self.date_edit.minimumDate()
                    else value.toString("yyyy-MM-dd"))
        self.taskSubmitted.emit(self.goal["id"], title, date_str)
        self.edit.clear()
        self.edit.setFocus()

    def paintEvent(self, event):
        super().paintEvent(event)
        # длинное название не ломает строку — обрезаем многоточием
        metrics = self.title.fontMetrics()
        width = max(10, self.title.width())
        text = metrics.elidedText(self.goal.get("title", ""), Qt.ElideRight, width)
        # Меняем текст, только если он действительно другой: setText внутри
        # paintEvent иначе вызывает перерисовку по кругу и строку «дёргает».
        if self.title.text() != text:
            self.title.setText(text)


class HiddenGoalRow(QFrame):
    """
    Строка скрытой цели: название, кнопка «Вернуть» и удаление.

    Скрытые цели лежат в отдельном блоке внизу окна: их не видно в списке
    дня, но вернуть их можно в любой момент.
    """

    restored = Signal(str)
    deleted = Signal(str)

    def __init__(self, goal, parent=None):
        super().__init__(parent)
        self.goal = goal
        self.setObjectName("pending")
        self.setStyleSheet(
            f"QFrame#pending {{ background: {GLASS_CARD}; border: 1px solid {GLASS_BORDER};"
            f" border-radius: 10px; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 2, 4, 2)
        root.setSpacing(0)

        lay = QHBoxLayout()
        lay.setSpacing(6)

        self.title = QLabel(goal.get("title", ""))
        font = QFont(UI_FONT, 10)
        self.title.setFont(font)
        self.title.setStyleSheet(f"color: {MUTED};")
        self.title.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        keep_text_height(self.title)
        lay.addWidget(self.title, 1)

        btn_back = SmoothButton("Вернуть")
        btn_back.setObjectName("light")
        btn_back.setFixedHeight(26)
        btn_back.setToolTip("Вернуть цель в список: её можно будет принять снова")
        btn_back.setCursor(Qt.PointingHandCursor)
        btn_back.clicked.connect(lambda: self.restored.emit(self.goal["id"]))
        lay.addWidget(btn_back)

        btn_del = SmoothButton("×")
        btn_del.setObjectName("ghost")
        btn_del.setFixedWidth(26)
        btn_del.setFixedHeight(26)
        btn_del.setToolTip("Удалить цель")
        btn_del.clicked.connect(lambda: self.deleted.emit(self.goal["id"]))
        lay.addWidget(btn_del)

        root.addLayout(lay)

    def refresh(self):
        """Обновить название скрытой цели на месте."""
        self.title.setText(self.goal.get("title", ""))
        keep_text_height(self.title)

    def paintEvent(self, event):
        super().paintEvent(event)
        metrics = self.title.fontMetrics()
        width = max(10, self.title.width())
        text = metrics.elidedText(self.goal.get("title", ""), Qt.ElideRight, width)
        if self.title.text() != text:
            self.title.setText(text)


# --- своя шапка окна и рамка ------------------------------------------------

FRAME_RADIUS = 22        # радиус скругления окна
SHOW_FRAME = True        # стеклянная кромка по краю окна (углы + прямые края)


class ResizeGrip(QWidget):
    """
    Прозрачная полоска у края окна: за неё окно растягивается мышью.

    У frameless-окна системных рамок нет, поэтому размер меняем сами:
    тянем за края и углы — как в обычном окне Windows.
    """

    def __init__(self, window, edges, parent=None):
        super().__init__(parent)
        self.win = window
        self.edges = edges
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._start_geo = None
        self._start_pos = None
        horizontal = (edges & (Qt.LeftEdge | Qt.RightEdge)) == (Qt.LeftEdge | Qt.RightEdge)
        vertical = (edges & (Qt.TopEdge | Qt.BottomEdge)) == (Qt.TopEdge | Qt.BottomEdge)
        if horizontal:
            self.setCursor(Qt.SizeHorCursor)
        elif vertical:
            self.setCursor(Qt.SizeVerCursor)
        elif edges in (Qt.TopEdge | Qt.LeftEdge, Qt.BottomEdge | Qt.RightEdge):
            self.setCursor(Qt.SizeFDiagCursor)
        else:
            self.setCursor(Qt.SizeBDiagCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._start_geo = QRect(self.win.geometry())
            self._start_pos = event.globalPosition().toPoint()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._start_geo is None:
            return
        delta = event.globalPosition().toPoint() - self._start_pos
        geo = QRect(self._start_geo)
        min_w = self.win.minimumWidth()
        min_h = self.win.minimumHeight()
        if self.edges & Qt.LeftEdge:
            geo.setLeft(min(geo.left() + delta.x(), geo.right() - min_w))
        if self.edges & Qt.RightEdge:
            geo.setRight(max(geo.right() + delta.x(), geo.left() + min_w))
        if self.edges & Qt.TopEdge:
            geo.setTop(min(geo.top() + delta.y(), geo.bottom() - min_h))
        if self.edges & Qt.BottomEdge:
            geo.setBottom(max(geo.bottom() + delta.y(), geo.top() + min_h))
        self.win.setGeometry(geo)
        event.accept()

    def mouseReleaseEvent(self, event):
        self._start_geo = None
        self._start_pos = None


class TitleBar(QWidget):
    """
    Шапка окна — своя, без системной.

    Окно frameless: заголовок, иконка и кнопки лежат внутри окна, поэтому
    шапку можно перетаскивать, а фон под ней остаётся стеклом.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(46)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._drag_offset = None
        # Шапка того же тёмного стекла, что и сайдбар: слева они сливаются в
        # одну цельную панель, и угол не выглядит склеенным из двух полос.
        # Верхние углы скруглены под стекло окна.
        self.setObjectName("titlebar")
        self.setStyleSheet(
            f"QWidget#titlebar {{ background: {GLASS_SIDEBAR};"
            f" border-top-left-radius: {FRAME_RADIUS}px;"
            f" border-top-right-radius: {FRAME_RADIUS}px; }}")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 8, 10, 4)
        lay.setSpacing(10)

        icon = QLabel()
        icon_path = paths.icon_file()
        pix = QPixmap(icon_path) if icon_path else QPixmap()
        if not pix.isNull():
            icon.setPixmap(pix.scaled(22, 22, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        lay.addWidget(icon)

        self.title = QLabel("Цели и задачи")
        font = QFont(UI_FONT, 10)
        font.setBold(True)
        self.title.setFont(font)
        self.title.setStyleSheet(f"color: {TEXT};")
        lay.addWidget(self.title)
        lay.addStretch(1)

        self.btn_min = SmoothButton("—")
        self.btn_max = SmoothButton("□")
        self.btn_close = SmoothButton("✕")
        for button in (self.btn_min, self.btn_max, self.btn_close):
            button.setObjectName("winbtn")
            button.setFixedSize(40, 30)
            button.setFocusPolicy(Qt.NoFocus)
            button.setCursor(Qt.PointingHandCursor)
            lay.addWidget(button)
        self.btn_close.setObjectName("close")

        self.btn_min.clicked.connect(lambda: self.window().showMinimized())
        self.btn_max.clicked.connect(lambda: self.window().toggle_maximized())
        self.btn_close.clicked.connect(lambda: self.window().close())

    # --- перетаскивание окна мышью ---
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            win = self.window()
            if getattr(win, "_maximized", False):
                return
            self._drag_offset = (event.globalPosition().toPoint()
                                 - win.frameGeometry().topLeft())

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None:
            self.window().move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None

    def mouseDoubleClickEvent(self, event):
        self.window().toggle_maximized()


class WindowFrame(QWidget):
    """
    Стеклянная кромка по всему краю окна.

    Мягкая тёмная полоса идёт по краю окна и так же по скруглённым углам —
    поэтому углы выглядят ровно так же, как прямые края, и не выглядят
    склеенными из отдельных полос. Плюс светлый блик у самого края.

    Кромка не меняется от кадра к кадру, поэтому рисуется один раз в картинку
    (при смене размера окна картинка переделывается) — иначе она съедала бы
    заметную часть времени при 90 кадрах в секунду.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._cache = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._cache = None          # размер изменился — кромку рисуем заново

    def _build_cache(self):
        """Кромка целиком в одну картинку: рисуется один раз, не каждый кадр."""
        w, h = max(1, self.width()), max(1, self.height())
        pm = QPixmap(w, h)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(Qt.NoBrush)

        # кромка: у самого края плотнее, внутрь плавно исчезает
        steps = 6
        for i in range(steps):
            t = i / float(steps - 1)
            inset = 1 + t * 9
            alpha = int(46 * ((1 - t) ** 1.6))
            if alpha <= 0:
                continue
            radius = max(1, FRAME_RADIUS - inset)
            p.setPen(QPen(QColor(0, 0, 0, alpha), 2))
            p.drawRoundedRect(self.rect().adjusted(inset, inset, -inset, -inset),
                              radius, radius)

        # светлый блик у самого края — стекло ловит свет
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1),
                          FRAME_RADIUS - 1, FRAME_RADIUS - 1)
        p.end()
        self._cache = pm

    def paintEvent(self, event):
        if self._cache is None or self._cache.size() != self.size():
            self._build_cache()
        p = QPainter(self)
        p.drawPixmap(0, 0, self._cache)
        p.end()


# --- карточка цели -------------------------------------------------------

class GoalCard(QFrame):
    """
    Одна цель: заголовок, шкала, список подзадач, кнопки.

    task_filter — функция (task) -> bool: какие задачи показывать.
    Если её нет, показываются все задачи цели.
    new_task_date — день, который подставляется в новую задачу.
    """

    taskToggled = Signal(str, str, bool)
    goalEdited = Signal(str)
    goalDeleted = Signal(str)
    taskAdded = Signal(str)
    goalFinished = Signal(str, bool)
    goalPaused = Signal(str)
    goalRejected = Signal(str)
    goalHidden = Signal(str)
    taskDeleted = Signal(str, str)
    taskSubmitted = Signal(str, str, str)   # (id цели, текст, дата)
    taskDateChanged = Signal(str, str, str)  # (id цели, id задачи, дата)

    def __init__(self, goal, task_filter=None, new_task_date=None, parent=None):
        super().__init__(parent)
        self.goal = goal
        self.task_filter = task_filter
        self.new_task_date = new_task_date
        self._filter_key = new_task_date      # день, который показывает карточка
        self._filter_goal_day = goal.get("date")
        self._task_rows = {}       # id задачи -> виджет её строки
        self.setObjectName("card")
        # Стеклянная карточка: полупрозрачная, сквозь неё видно размытый фон.
        # Верхняя граница светлее — это блик стекла.
        self.setStyleSheet(
            f"#card {{ background: {GLASS_CARD}; border: 1px solid {GLASS_BORDER};"
            f" border-top: 1px solid {rgba('#ffffff', 0.34)}; border-radius: 12px; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 7)
        root.setSpacing(5)

        # заголовок + кнопки
        head = QHBoxLayout()
        head.setSpacing(2)
        self.title = QLabel()
        self.title.setWordWrap(True)
        font = QFont(UI_FONT, 11)
        font.setBold(True)
        self.title.setFont(font)
        head.addWidget(self.title, 1)
        self.btn_edit = SmoothButton("Изменить")
        self.btn_edit.setObjectName("ghost")
        self.btn_edit.setFixedHeight(24)
        self.btn_hide = SmoothButton("Скрыть")
        self.btn_hide.setObjectName("ghost")
        self.btn_hide.setFixedHeight(24)
        self.btn_hide.setToolTip("Скрыть цель: она уйдёт в блок «Скрытые цели»")
        self.btn_del = SmoothButton("Удалить")
        self.btn_del.setObjectName("ghost danger")
        self.btn_del.setFixedHeight(24)
        head.addWidget(self.btn_edit)
        head.addWidget(self.btn_hide)
        head.addWidget(self.btn_del)
        root.addLayout(head)

        # заметка
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {MUTED}; font-size: 9pt;")
        root.addWidget(self.note)

        # срок
        self.meta = QLabel()
        self.meta.setStyleSheet(f"color: {MUTED}; font-size: 8pt;")
        root.addWidget(self.meta)

        # шкала
        bar_row = QHBoxLayout()
        bar_row.setSpacing(6)
        self.bar = SmoothBar()
        self.percent = QLabel()
        self.percent.setStyleSheet(f"color: {MUTED}; font-size: 8pt;")
        self.percent.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        # Ширину подписи фиксируем: иначе при смене текста («3 из 5 · 40 %»
        # → «цель выполнена») полоса меняет длину и её край дёргается.
        metrics = self.percent.fontMetrics()
        self.percent.setFixedWidth(
            max(metrics.horizontalAdvance("цель выполнена"),
                metrics.horizontalAdvance("00 из 00 · 100%")) + 4)
        bar_row.addWidget(self.bar, 1)
        bar_row.addWidget(self.percent)
        root.addLayout(bar_row)

        # задачи
        self.tasks_box = QVBoxLayout()
        self.tasks_box.setSpacing(1)
        root.addLayout(self.tasks_box)

        # --- отдельная строка ввода новой задачи ---------------------------
        # Живёт своей строкой и появляется только по запросу (кнопка
        # «+ Задача»). Раньше строка ввода была частью tasks_box, и при
        # пересборке списка (build_tasks) её удаляли вместе с полем — после
        # первой сохранённой задачи кнопка переставала работать.
        # Даты тут нет: день задачи берётся у цели, а поменять его можно
        # потом в самой строке задачи.
        self.task_input = QWidget()
        in_lay = QHBoxLayout(self.task_input)
        in_lay.setContentsMargins(0, 2, 0, 0)
        in_lay.setSpacing(4)

        self.task_edit = QLineEdit()
        self.task_edit.setPlaceholderText("Новая задача")
        self.task_edit.setFixedHeight(24)
        in_lay.addWidget(self.task_edit, 1)

        self.task_add = SmoothButton("+")
        self.task_add.setObjectName("primary")
        self.task_add.setFixedWidth(26)
        self.task_add.setFixedHeight(24)
        self.task_add.setToolTip("Добавить задачу")
        self.task_add.setEnabled(False)
        in_lay.addWidget(self.task_add)
        root.addWidget(self.task_input)
        self.task_input.setVisible(False)

        self.task_edit.textChanged.connect(self._on_task_text_changed)
        self.task_edit.returnPressed.connect(self.submit_task)
        self.task_add.clicked.connect(self.submit_task)
        self.task_edit.installEventFilter(self)

        # низ
        foot = QHBoxLayout()
        foot.setSpacing(4)
        self.btn_task = SmoothButton("+ Задача")
        self.btn_task.setObjectName("ghost")
        self.btn_task.setFixedHeight(24)
        self.btn_task.setToolTip("Добавить задачу к цели")
        self.btn_pause = SmoothButton("Пауза")
        self.btn_pause.setObjectName("ghost")
        self.btn_pause.setFixedHeight(24)
        self.btn_pause.setToolTip("Отложить цель: она вернётся в непринятые")
        self.btn_reject = SmoothButton("Отклонить")
        self.btn_reject.setObjectName("ghost")
        self.btn_reject.setFixedHeight(24)
        self.btn_reject.setToolTip("Отклонить цель: она вернётся в непринятые")
        self.btn_done = SmoothButton("✓ Цель выполнена")
        self.btn_done.setObjectName("done")
        self.btn_done.setCheckable(True)
        self.btn_done.setFixedHeight(24)
        foot.addWidget(self.btn_task)
        foot.addStretch(1)
        foot.addWidget(self.btn_reject)
        foot.addWidget(self.btn_pause)
        foot.addWidget(self.btn_done)
        root.addLayout(foot)

        self.btn_edit.clicked.connect(lambda: self.goalEdited.emit(self.goal["id"]))
        self.btn_hide.clicked.connect(lambda: self.goalHidden.emit(self.goal["id"]))
        self.btn_del.clicked.connect(lambda: self.goalDeleted.emit(self.goal["id"]))
        self.btn_task.clicked.connect(lambda: self.taskAdded.emit(self.goal["id"]))
        self.btn_pause.clicked.connect(lambda: self.goalPaused.emit(self.goal["id"]))
        self.btn_reject.clicked.connect(lambda: self.goalRejected.emit(self.goal["id"]))
        self.btn_done.toggled.connect(self._on_done_toggled)

        self.build_tasks()
        self.refresh()

    def set_filter(self, key, goal_day=None):
        """
        Перевести карточку на другой день.

        Карточка при смене дня не пересоздаётся: меняется только день,
        который она показывает. Так список не «прыгает», а мягко
        перетекает — задачи уходят и приходят анимацией.
        """
        self._filter_key = key
        self._filter_goal_day = goal_day
        self.new_task_date = key

    def visible_tasks(self):
        """Задачи цели, которые показываем (с учётом фильтра дня)."""
        tasks = self.goal.get("tasks") or []
        key = self._filter_key
        if key is not None:
            # Задача дня цели (без даты) показывается вместе с задачами дня.
            gday = self._filter_goal_day
            return [t for t in tasks
                    if t.get("date") == key
                    or (t.get("date") is None and gday == key)]
        if self.task_filter:
            return [t for t in tasks if self.task_filter(t)]
        return tasks

    def tasks_signature(self):
        """
        Отпечаток видимых задач.

        По нему видно, изменился ли СОСТАВ списка: если не изменился, строки
        не пересоздаём — иначе любое добавление задачи в одной цели
        перерисовывало бы задачи во всех карточках (это и было причиной лагов).

        Состояние «выполнено» сюда не входит: галочка обновляет себя сама и
        прорисовывается с анимацией — если бы строку пересоздавали, анимация
        бы пропадала.
        """
        return tuple((t.get("id"), t.get("date"))
                     for t in self.visible_tasks())

    def _on_done_toggled(self, checked):
        if not checked and self.goal.get("done"):
            # Снять отметку можно только в тот день, когда цель закрыли.
            closed_day = store.day_of_stamp(self.goal.get("done_at"))
            if closed_day != store.current_day():
                # Закрытие остаётся навсегда: галочку возвращаем на место и
                # молча игнорируем щелчок.
                self.btn_done.blockSignals(True)
                self.btn_done.setChecked(True)
                self.btn_done.blockSignals(False)
                return
        self.goalFinished.emit(self.goal["id"], checked)

    def _on_task_text_changed(self, text):
        """Кнопка «+» активна, только когда в поле есть текст."""
        self.task_add.setEnabled(bool(text.strip()))

    def eventFilter(self, obj, event):
        """Esc в строке ввода — закрыть её без сохранения."""
        if obj is self.task_edit and event.type() == QEvent.KeyPress \
                and event.key() == Qt.Key_Escape:
            self.close_task_editor()
            return True
        return super().eventFilter(obj, event)

    def open_task_editor(self):
        """Показать строку ввода новой задачи (она своя, список не трогаем)."""
        self.task_input.setVisible(True)
        self.task_edit.setFocus()
        self.task_edit.selectAll()

    def submit_task(self):
        """Добавить задачу из своей строки ввода."""
        title = self.task_edit.text().strip()
        if not title:
            return
        # День задачи — день цели. Поменять его можно потом в строке задачи.
        date_str = self.new_task_date or store.current_day().isoformat()
        self.taskSubmitted.emit(self.goal["id"], title, date_str)
        self.close_task_editor()

    def close_task_editor(self):
        """Убрать строку ввода, ничего не сохраняя."""
        self.task_edit.clear()
        self.task_input.setVisible(False)

    def _animate_bar(self, value):
        """Шкала доезжает до нового значения плавно, а не скачком."""
        # Плавность обеспечивает сама шкала: она едет по кривой и рисует
        # заливку с мягкими краями и ореолом, поэтому длина и свечение
        # меняются вместе, а не рывком.
        self.bar.set_ratio(max(0.0, min(1.0, value / 100.0)))

    def _make_task_row(self, task):
        """Собрать строку одной задачи: галочка, день и крестик."""
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        check = TaskCheck(task.get("title", ""), task.get("done", False))
        check.set_clickable(not self.goal.get("done"))
        check.toggled.connect(
            lambda checked, t=task: self.taskToggled.emit(self.goal["id"], t["id"], checked))
        lay.addWidget(check, 1)

        # день, на который запланирована задача
        date_edit = QDateEdit()
        date_edit.setCalendarPopup(True)
        date_edit.setDisplayFormat("dd.MM")
        date_edit.setFixedWidth(62)
        date_edit.setFixedHeight(24)
        date_edit.setMinimumDate(QDate(2000, 1, 1))
        date_edit.setSpecialValueText("—")
        planned = store.parse_date(task.get("date"))
        date_edit.setDate(QDate(planned.year, planned.month, planned.day) if planned
                         else QDate(2000, 1, 1))
        date_edit.dateChanged.connect(
            lambda _d, g=self.goal, t=task, de=date_edit: self._on_date_changed(g, t, de))
        lay.addWidget(date_edit)

        remove = IconButton("×")
        remove.setToolTip("Удалить задачу")
        remove.clicked.connect(
            lambda t=task: self.taskDeleted.emit(self.goal["id"], t["id"]))
        lay.addWidget(remove)

        # запоминаем детали строки: по ним обновляем день на ходу
        row._task_id = task.get("id")
        row._task_date = task.get("date")
        row._task_check = check
        row._task_date_edit = date_edit
        return row

    def build_tasks(self, force=False):
        """
        Пересоздать список задач цели.

        Если состав списка не изменился — ничего не трогаем: виджеты даты
        (QDateEdit) тяжёлые, и пересоздавать их ради пустоты нельзя.
        """
        sig = self.tasks_signature()
        if not force and sig == getattr(self, "_tasks_sig", None):
            return
        self._tasks_sig = sig
        clear_layout(self.tasks_box)
        self._task_rows = {}
        for task in self.visible_tasks():
            row = self._make_task_row(task)
            self._task_rows[task.get("id")] = row
            self.tasks_box.addWidget(row)

    def sync_tasks(self):
        """
        Обновить список задач по частям, с анимацией.

        Новая задача появляется (высота 0 → своя, прозрачность 0 → 1),
        удалённая исчезает (в обратную сторону). Остальные строки не трогаем:
        иначе при большом числе задач весь список пересоздавался бы, строки
        мигали, а список дёргался.
        """
        visible = self.visible_tasks()
        ids = [t.get("id") for t in visible]

        # 1. ушедшие задачи — плавно исчезают
        for tid, row in list(self._task_rows.items()):
            if tid in ids:
                continue
            self._task_rows.pop(tid, None)
            self._animate_row_out(row)

        # 2. новые задачи — плавно появляются
        for task in visible:
            tid = task.get("id")
            row = self._task_rows.get(tid)
            if row is None:
                row = self._make_task_row(task)
                self._task_rows[tid] = row
                self.tasks_box.addWidget(row)
                animate_in(row, parent=self)
            elif row._task_date != task.get("date"):
                # день задачи поменялся — обновляем дату на месте, строку не
                # пересоздаём, чтобы не прервать анимацию галочки
                row._task_date = task.get("date")
                planned = store.parse_date(task.get("date"))
                de = row._task_date_edit
                de.blockSignals(True)
                de.setDate(QDate(planned.year, planned.month, planned.day) if planned
                           else QDate(2000, 1, 1))
                de.blockSignals(False)

        self._tasks_sig = self.tasks_signature()

    def _animate_row_out(self, row):
        """Строка задачи исчезает: высота и прозрачность идут к нулю."""
        def drop():
            self.tasks_box.removeWidget(row)
            row.setParent(None)
            row.deleteLater()

        animate_out(row, parent=self, done=drop)

    def _on_date_changed(self, goal, task, date_edit):
        """Дата изменилась — сообщаем наружу (None — день не назначен)."""
        value = date_edit.date()
        if value == date_edit.minimumDate():
            date_str = None
        else:
            date_str = value.toString("yyyy-MM-dd")
        self.taskDateChanged.emit(goal["id"], task["id"], date_str or "")

    def refresh(self):
        """Обновить шкалу, подписи и кнопки, не пересоздавая карточку."""
        goal = self.goal
        tasks = self.visible_tasks()
        done = sum(1 for t in tasks if t.get("done"))
        total = len(tasks)
        done_goal = bool(goal.get("done"))
        # Закрытая цель всегда на 100% — даже если задач у неё не было вовсе.
        progress = 1.0 if done_goal else ((done / total) if total else 0.0)

        title = goal.get("title", "")
        self.title.setText(f"✓ {title}" if done_goal else title)
        # Стиль навешиваем только при смене — setStyleSheet дорогой, а он
        # пересчитывает всё оформление виджета.
        title_style = (f"color: {DONE if done_goal else TEXT};"
                       + ("text-decoration: line-through;" if done_goal else ""))
        if getattr(self, "_title_style", None) != title_style:
            self._title_style = title_style
            self.title.setStyleSheet(title_style)

        note = goal.get("note", "")
        self.note.setText(note)
        set_shown(self.note, bool(note))

        # Шкала по задачам — белая; красной становится только у выполненной цели.
        chunk = ACCENT if done_goal else TEXT
        # Красная полоса — стеклянная, с узким свечением по кромке; белая —
        # с прежним мягким широким свечением.
        self.bar.set_accent(chunk, glassy=done_goal)
        self._animate_bar(int(round(progress * 100)))
        if done_goal:
            # Закрытая цель всегда на 100%, даже если задач у неё не было.
            self.percent.setText("цель выполнена")
        elif total:
            self.percent.setText(f"{done} из {total} · {round(progress * 100)}%")
        elif goal.get("tasks"):
            self.percent.setText("на этот день задач нет")
        else:
            self.percent.setText("нет задач")

        self.meta.setText(self.deadline_text())
        # Подписи не должны исчезать, когда карточка схлопывается: вёрстка
        # сжала бы их до нуля, и движение выглядело бы рваным.
        for label in (self.title, self.note, self.meta, self.percent):
            keep_text_height(label)
        self.btn_done.blockSignals(True)
        self.btn_done.setChecked(done_goal)
        self.btn_done.blockSignals(False)
        self.btn_done.setText("✓ Выполнено" if done_goal else "✓ Цель выполнена")
        # У закрытой цели задачи больше не переключаются — галочки гасим на
        # месте, строки не пересоздаём (иначе пропала бы анимация).
        clickable = not done_goal
        for row in getattr(self, "_task_rows", {}).values():
            check = getattr(row, "_task_check", None)
            if check is not None:
                check.set_clickable(clickable)
        locked = store.goal_locked(self.goal)
        if done_goal:
            can_undo = not locked
            self.btn_done.setEnabled(can_undo)
            self.btn_done.setToolTip(
                "Цель закрыта сегодня — отметку ещё можно снять" if can_undo
                else "Цель закрыта — отметку «выполнено» снять нельзя")
        else:
            self.btn_done.setEnabled(True)
            self.btn_done.setToolTip("Отметить цель выполненной")
        # Закрытую в прошлом цель нельзя ни поставить на паузу, ни отклонить.
        self.btn_pause.setEnabled(not locked)
        self.btn_reject.setEnabled(not locked)
        self.btn_pause.setToolTip(
            "Закрытая цель недоступна" if locked
            else "Отложить цель: она вернётся в непринятые")
        self.btn_reject.setToolTip(
            "Закрытая цель недоступна" if locked
            else "Отклонить цель: она вернётся в непринятые")

    def deadline_text(self):
        deadline = self.goal.get("deadline")
        if not deadline:
            return ""
        target = store.parse_date(deadline)
        if target is None:
            return ""
        days = (target - store.current_day()).days
        if self.goal.get("done"):
            return f"срок: {target.strftime('%d.%m.%Y')}"
        if days < 0:
            return f"срок {target.strftime('%d.%m.%Y')} · просрочено на {abs(days)} дн."
        if days == 0:
            return f"срок {target.strftime('%d.%m.%Y')} · сегодня последний день"
        return f"срок {target.strftime('%d.%m.%Y')} · осталось {days} дн."


class Backdrop(QWidget):
    """
    Фон окна: тёмный градиент с мягкими световыми пятнами, которые медленно
    плывут. Если системный акрил включился, фон прозрачный — видно размытие
    того, что позади окна.

    Анимация идёт с общим тактом окна (90 кадров в секунду): чтобы это не
    съедало процессор, градиент и каждое пятно рисуются один раз в картинку,
    а в кадре остаётся только перенести готовые картинки.
    """

    FRAME_FAST = 11      # 90 кадров в секунду — монитор 240 Гц, фон должен плыть быстро
    FRAME_SAFE = 22      # если кадр не успевает — 45 кадров в секунду
    SPEED = 0.01         # градусов в миллисекунду (10 °/с — как было)
    BLOB_RATIO = 0.42    # радиус пятна от большей стороны окна

    def __init__(self, parent=None):
        super().__init__(parent)
        self.gradient_enabled = True
        self.base_alpha = 1.0      # 1 — непрозрачный фон, меньше — видно стекло
        self.tint_alpha = 0        # лёгкое затемнение поверх системного стекла
        self._phase = 0.0
        self._t0 = time.monotonic()
        self._base = None          # готовый градиент
        self._blob_pix = []        # готовые пятна
        # Такт фона задаёт окно (см. MainWindow._tick_layers): один таймер на
        # все слои — иначе каждый слой дёргает перерисовку отдельно, и
        # полупрозрачное окно composites трижды за кадр вместо одного раза.
        self._timer = None

    def start_clock(self):
        """Такт фона: отдельный таймер (используется, если окно не ведёт своё)."""
        if self._timer is not None:
            return
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._timer.start(self.FRAME_FAST)

    def _tick(self):
        if not self.gradient_enabled:
            return
        if self.base_alpha <= 0.01 and self.tint_alpha <= 0:
            # Фон полностью прозрачный: рисовать нечего, стекло делает система.
            return
        # Окно свёрнуто или пользователь работает в другой программе —
        # фон не анимируем: незачем жечь процессор и батарею.
        if not self.isVisible() or not self.window().isActiveWindow():
            return
        # фаза считается от времени, а не от числа кадров: скорость пятен
        # не зависит от частоты перерисовки
        elapsed = (time.monotonic() - self._t0) * 1000.0
        self._phase = (elapsed * self.SPEED) % 360.0
        self.update()

    def _build_assets(self):
        """Готовим картинки фона: градиент и три пятна (по одному разу)."""
        w, h = max(1, self.width()), max(1, self.height())
        a = max(0.0, min(1.0, self.base_alpha))

        self._base = QPixmap(w, h)
        p = QPainter(self._base)
        grad = QLinearGradient(0, 0, w, h)
        for pos, color in ((0.0, "#0a0a10"), (0.5, "#120b10"), (1.0, "#06060a")):
            c = QColor(color)
            c.setAlpha(int(255 * a))
            grad.setColorAt(pos, c)
        p.fillRect(self._base.rect(), grad)
        p.end()

        r = int(max(w, h) * self.BLOB_RATIO)
        r = max(8, r)
        # Без красного свечения: только очень слабые нейтральные блики.
        colors = (QColor(255, 255, 255, 9), QColor(190, 205, 255, 7),
                  QColor(255, 255, 255, 5))
        self._blob_pix = []
        for color in colors:
            pm = QPixmap(r * 2, r * 2)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            rg = QRadialGradient(r, r, r)
            rg.setColorAt(0.0, color)
            rg.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
            p.fillRect(pm.rect(), rg)
            p.end()
            self._blob_pix.append(pm)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._build_assets()

    def paintEvent(self, event):
        if not self.gradient_enabled:
            return
        w, h = max(1, self.width()), max(1, self.height())
        if self._base is None or self._base.size() != self.size():
            self._build_assets()

        t0 = time.perf_counter()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.base_alpha > 0.01:
            p.drawPixmap(0, 0, self._base)
        elif self.tint_alpha > 0:
            # Стекло рисуется скруглённым прямоугольником, а не маской окна:
            # маска у Windows 1-битная, и её ступеньки видно в углах. Здесь
            # края сглажены кистью, поэтому угол получается ровным.
            path = QPainterPath()
            path.addRoundedRect(self.rect(), FRAME_RADIUS, FRAME_RADIUS)
            p.fillPath(path, QColor(6, 6, 10, self.tint_alpha))

        # три мягких пятна, которые медленно плывут
        r = self._blob_pix[0].width() // 2
        phase = math.radians(self._phase)
        blobs = (
            (0.25 + 0.10 * math.sin(phase), 0.30, 0),
            (0.72 + 0.08 * math.cos(phase * 0.7), 0.62, 1),
            (0.50 + 0.10 * math.sin(phase * 1.3), 0.88, 2),
        )
        for fx, fy, index in blobs:
            p.drawPixmap(int(fx * w - r), int(fy * h - r), self._blob_pix[index])
        p.end()

        # если кадр не уложился в бюджет — не нагружаем процессор зря
        cost = (time.perf_counter() - t0) * 1000.0
        if self._timer is not None:
            interval = self.FRAME_SAFE if cost > 6.0 else self.FRAME_FAST
            if self._timer.interval() != interval:
                self._timer.setInterval(interval)


class ShardsLayer(QWidget):
    """
    Осколки на чёрном фоне: медленно плывущие белые и серые обломки.

    Движение намеренно вялое — несколько пикселей в секунду, — и слой
    обновляется вместе с окном, раз в 11 миллисекунд (90 кадров в секунду).
    Осколки рисуются готовыми полигонами: в кадре только сдвиг и поворот,
    никакой генерации.

    Слой не берёт мышь: клики проходят сквозь него к окну.
    """

    COLS = 9              # сетка раскладки: осколки заполняют всё окно, а не угол
    ROWS = 6
    PER_CELL = 2
    FRAME_MS = 11          # 90 кадров в секунду — осколки идут так же плавно, как фон
    SPEED_MIN = 4.0        # пикселей в секунду
    SPEED_MAX = 16.0
    TURN_MIN = 1.5         # градусов в секунду
    TURN_MAX = 5.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._shards = []
        self._built_size = (0, 0)
        self._last = time.monotonic()
        # Такт задаёт окно: один таймер на все слои (см. MainWindow._tick_layers).
        self._timer = None
        self._build()

    def _build(self):
        """Разложить осколки по сетке: форма, размер, цвет и скорость."""
        rnd = random.Random(20261206)
        self._shards = []
        w = max(1, self.width())
        h = max(1, self.height())
        self._built_size = (w, h)
        cell_w = w / float(self.COLS)
        cell_h = h / float(self.ROWS)
        for row in range(self.ROWS):
            for col in range(self.COLS):
                for _ in range(self.PER_CELL):
                    # форма: треугольник или неправильный четырёхугольник
                    if rnd.random() < 0.55:
                        points = [(0.0, 0.0), (rnd.uniform(0.5, 1.4), rnd.uniform(-0.4, 0.5)),
                                  (rnd.uniform(-0.7, 0.6), rnd.uniform(0.5, 1.3))]
                    else:
                        points = [(rnd.uniform(-0.8, 0.4), rnd.uniform(-0.6, 0.4)),
                                  (rnd.uniform(0.3, 1.3), rnd.uniform(-0.5, 0.5)),
                                  (rnd.uniform(0.2, 1.1), rnd.uniform(0.4, 1.2)),
                                  (rnd.uniform(-0.6, 0.3), rnd.uniform(0.3, 1.0))]
                    size = self._pick_size(rnd)
                    # цвет: тёмно-серые, серые и белые (светящиеся)
                    pick = rnd.random()
                    if pick < 0.22:
                        alpha = rnd.randint(70, 105)
                        glow_alpha = 70
                    elif pick < 0.62:
                        alpha = rnd.randint(140, 190)
                        glow_alpha = 130
                    else:
                        alpha = rnd.randint(245, 255)
                        glow_alpha = 205
                    # место внутри своей ячейки — так осколки ровно
                    # заполняют всё окно
                    x = (col + rnd.random()) * cell_w
                    y = (row + rnd.random()) * cell_h
                    # многоугольник в локальных координатах (пиксели)
                    poly = [(px * size, py * size) for px, py in points]
                    gx, gy = self._centroid(poly)
                    shard = {
                        "x": x,
                        "y": y,
                        "vx": rnd.uniform(self.SPEED_MIN, self.SPEED_MAX) * rnd.choice((-1, 1)),
                        "vy": rnd.uniform(self.SPEED_MIN, self.SPEED_MAX) * rnd.choice((-1, 1)),
                        "angle": rnd.uniform(0, 360),
                        "turn": rnd.uniform(self.TURN_MIN, self.TURN_MAX) * rnd.choice((-1, 1)),
                        "size": size,
                        "shape": points,
                        "poly": poly,
                        # центр масс осколка: ореол сидит ровно под ним
                        "gx": gx,
                        "gy": gy,
                        "color": QColor(255, 255, 255, alpha),
                    }
                    # Слои-фаски: объём. От большого основания к маленькому
                    # блику, со смещением в сторону света.
                    shard["layers"] = self._make_layers(shard, rnd, alpha)
                    # Полигоны слоёв считаем один раз: в кадре их не строим,
                    # а сразу рисуем готовые — на 90 кадрах в секунду это
                    # заметно экономит время.
                    shard["polys"] = {}
                    for scale, ox, oy, _color in shard["layers"]:
                        shard["polys"][(scale, ox, oy)] = QPolygonF([
                            QPointF(px * size * scale + ox, py * size * scale + oy)
                            for px, py in points])
                    # Размытый ореол — настоящее свечение: картинка рисуется
                    # один раз и потом просто переносится в кадр.
                    shard["glow"] = self._make_glow(shard, glow_alpha)
                    self._shards.append(shard)

    @staticmethod
    def _make_layers(shard, rnd, alpha):
        """Слои осколка: основание + одна фаска — так он выглядит объёмным.

        Больше двух слоёв не делаем: осколок и так рассыпается на детали
        и перестаёт читаться как кусок стекла.
        """
        size = shard["size"]
        # направление света: сверху-слева, у каждого осколка чуть своё
        ang = math.radians(rnd.uniform(200, 250))
        dx = math.cos(ang)
        dy = math.sin(ang)
        layers = [(1.0, 0.0, 0.0, QColor(255, 255, 255, alpha))]
        # фаска: чуть меньше и сдвинута к свету, светлее основания
        layers.append((0.72, dx * size * 0.18, dy * size * 0.18,
                       QColor(255, 255, 255, min(255, int(alpha * 1.3) + 30))))
        return layers

    @staticmethod
    def _pick_size(rnd):
        """Размер осколка: чтобы одни были заметно крупнее других."""
        if rnd.random() < 0.16:
            return rnd.uniform(9.5, 15.0)      # крупные обломки
        if rnd.random() < 0.3:
            return rnd.uniform(6.0, 9.5)       # средние
        return rnd.uniform(3.0, 6.0)           # мелкие

    @staticmethod
    def _centroid(points):
        """Центр масс многоугольника по площади — точка, под которой ореол."""
        n = len(points)
        area = 0.0
        cx = 0.0
        cy = 0.0
        for i in range(n):
            x0, y0 = points[i]
            x1, y1 = points[(i + 1) % n]
            cross = x0 * y1 - x1 * y0
            area += cross
            cx += (x0 + x1) * cross
            cy += (y0 + y1) * cross
        if abs(area) < 1e-9:
            return (sum(p[0] for p in points) / n, sum(p[1] for p in points) / n)
        area *= 0.5
        return (cx / (6 * area), cy / (6 * area))

    @staticmethod
    def _make_glow(shard, glow_alpha):
        """Мягкий ореол вокруг осколка — настоящее свечение.

        Ореол рисуется радиальным градиентом: он ровный и не превращается
        в серый квадрат, как было при размытии через уменьшение картинки.
        """
        size = shard["size"]
        side = max(18, int(size * 3.6))
        r = side / 2.0
        img = QImage(side, side, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        grad = QRadialGradient(QPointF(r, r), r)
        grad.setColorAt(0.0, QColor(255, 255, 255, min(255, glow_alpha)))
        grad.setColorAt(0.18, QColor(255, 255, 255, int(glow_alpha * 0.72)))
        grad.setColorAt(0.4, QColor(255, 255, 255, int(glow_alpha * 0.3)))
        grad.setColorAt(0.68, QColor(255, 255, 255, int(glow_alpha * 0.08)))
        grad.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawEllipse(QPointF(r, r), r, r)
        p.end()
        return img

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # при новом размере осколки разбрасываются заново
        self._build()

    def _tick(self):
        if not self.isVisible():
            return
        now = time.monotonic()
        dt = min(0.1, now - self._last)
        self._last = now
        if not self.window().isActiveWindow():
            return
        # размер изменился мимо resizeEvent — пересобираем раскладку
        if self._built_size != (self.width(), self.height()):
            self._build()
        w = self.width()
        h = self.height()
        for s in self._shards:
            s["x"] += s["vx"] * dt
            s["y"] += s["vy"] * dt
            s["angle"] += s["turn"] * dt
            if s["x"] < -30 or s["x"] > w + 30:
                s["vx"] = -s["vx"]
                s["x"] = max(-30, min(w + 30, s["x"]))
            if s["y"] < -30 or s["y"] > h + 30:
                s["vy"] = -s["vy"]
                s["y"] = max(-30, min(h + 30, s["y"]))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for s in self._shards:
            glow = s["glow"]
            side = glow.width()
            # Ореол круглый, поворачивать его незачем — считаем смещение
            # центра масс в повёрнутой системе сами и рисуем картинку без
            # transform (так кадр дешевле).
            a = math.radians(s["angle"])
            ca, sa = math.cos(a), math.sin(a)
            rx = s["gx"] * ca - s["gy"] * sa
            ry = s["gx"] * sa + s["gy"] * ca
            p.drawImage(QPointF(s["x"] + rx - side / 2.0,
                                s["y"] + ry - side / 2.0), glow)
            p.save()
            p.translate(s["x"], s["y"])
            p.rotate(s["angle"])
            # Слои: основание → фаска → блик. Вместе дают объём.
            for scale, ox, oy, color in s["layers"]:
                poly = s["polys"][(scale, ox, oy)]
                p.setBrush(color)
                p.setPen(Qt.NoPen)
                p.drawPolygon(poly)
            p.restore()
        p.end()


# --- заставка при запуске -------------------------------------------------

def _smoothstep(edge0, edge1, x):
    """Плавная доля от 0 до 1 между двумя точками (без резких скачков)."""
    if edge1 <= edge0:
        return 1.0 if x >= edge1 else 0.0
    t = (x - edge0) / (edge1 - edge0)
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


class IntroOverlay(QWidget):
    """
    Заставка при запуске: чёрный экран → надпись ZAKAT → приложение.

    Всё рисуется вручную одним слоем поверх окна: чёрный фон с альфой и
    картинка с надписью. Одна анимация (свойство `t` от 0 до 1) двигает
    фазы, поэтому картинка не дёргается и не рябит.
    """

    DURATION = 2800        # вся заставка, мс
    T_TEXT_IN = 0.13       # с этого момента надпись проявляется
    T_TEXT_FULL = 0.46     # надпись проявилась полностью
    T_FADE_OUT = 0.60      # с этого момента чёрный фон и надпись тухнут
    WORD = "ZAKAT"

    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._t = 0.0
        self._text_img = self._render_text()
        # Размытые копии той же надписи — мягкий ореол вокруг букв.
        self._glow_imgs = [self._blur(self._text_img, 7),
                           self._blur(self._text_img, 3)]
        self._anim = None

    # --- анимация ---
    def _get_t(self):
        return self._t

    def _set_t(self, value):
        self._t = float(value)
        self.update()

    t = Property(float, _get_t, _set_t)

    def start(self):
        """Запустить заставку (только один раз за запуск приложения)."""
        if self._anim is not None:
            return
        self.show()
        self.raise_()
        self._anim = tween_value(self._set_t, 0.0, 1.0, self.DURATION,
                                 _EASE_LINEAR, done=self._finish)

    def _finish(self):
        # Слой просто прячем: удалять нельзя — на него ссылается окно
        # (перерисовка при изменении размера).
        self.hide()
        self.finished.emit()

    @staticmethod
    def _blur(img, factor):
        """Размыть картинку: уменьшить и растянуть обратно (размер не меняется)."""
        w = max(1, img.width())
        h = max(1, img.height())
        small = img.scaled(max(1, w // factor), max(1, h // factor),
                           Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        return small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    # --- надпись ---
    _FONT_FILE = None

    @classmethod
    def _load_bold_family(cls):
        """Жирный шрифт для надписи: грузим файл напрямую — так он точно тот."""
        if cls._FONT_FILE:
            return cls._FONT_FILE
        # Inter уже подключён в register_fonts() — берём его, не грузим заново.
        if "Inter" in QFontDatabase.families():
            cls._FONT_FILE = "Inter"
            return cls._FONT_FILE
        candidates = [
            # Шрифт рядом с программой — работает на любой системе.
            os.path.join(paths.resource_dir(), "fonts", "Inter-Black.ttf"),
            r"C:\Windows\Fonts\Inter-Black.ttf",
            r"C:\Windows\Fonts\ArchivoNarrow-Bold.ttf",
            r"C:\Windows\Fonts\Anton-Regular.ttf",
            r"C:\Windows\Fonts\BarlowCondensed-Black.ttf",
        ]
        family = UI_FONT
        for path in candidates:
            if not os.path.exists(path):
                continue
            fid = QFontDatabase.addApplicationFont(path)
            if fid == -1:
                continue
            fams = QFontDatabase.applicationFontFamilies(fid)
            if fams:
                family = fams[0]
                break
        cls._FONT_FILE = family
        return family

    @classmethod
    def _render_text(cls):
        """Нарисовать надпись один раз в картинку (с разрядкой и мягким свечением)."""
        font = QFont(cls._load_bold_family())
        font.setPixelSize(124)
        font.setLetterSpacing(QFont.AbsoluteSpacing, -2)
        font.setCapitalization(QFont.AllUppercase)
        font.setWeight(QFont.Black)
        fm = QFontMetrics(font)
        text = cls.WORD
        widths = [fm.horizontalAdvance(ch) for ch in text]
        total = sum(widths)
        pad = 60
        # Premultiplied — иначе при затухании цвет букв «раздувается» и надпись
        # гаснет рывком вместо плавного растворения.
        img = QImage(total + pad * 2, fm.height() + pad * 2,
                     QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(font)
        p.setPen(QColor(255, 255, 255, 255))
        baseline = pad + fm.ascent()
        x = float(pad)
        for ch, w in zip(text, widths):
            p.drawText(int(x), int(baseline), ch)
            x += w
        p.end()
        return img

    # --- отрисовка ---
    def paintEvent(self, event):
        t = self._t
        # чёрный фон: держим непрозрачным, потом плавно таем
        fade = 1.0 - _smoothstep(self.T_FADE_OUT, 1.0, t)
        # надпись: проявляется, держится и тухнет вместе с чёрным фоном
        text_alpha = _smoothstep(self.T_TEXT_IN, self.T_TEXT_FULL, t) * fade

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if fade > 0.001:
            # Чёрный экран рисуем по форме окна (со скруглёнными углами),
            # иначе во время заставки видны прямые углы и режут глаз.
            path = QPainterPath()
            path.addRoundedRect(self.rect(), FRAME_RADIUS, FRAME_RADIUS)
            p.fillPath(path, QColor(0, 0, 0, int(255 * fade)))
        if text_alpha > 0.001:
            img = self._text_img
            w = img.width()
            h = img.height()
            x = (self.width() - w) / 2.0
            y = (self.height() - h) / 2.0
            # мягкий ореол: размытые копии той же надписи (размер тот же,
            # поэтому буквы не разъезжаются)
            for glow, k in zip(self._glow_imgs, (0.30, 0.18)):
                p.setOpacity(text_alpha * k)
                p.drawImage(QPointF(x, y), glow)
            p.setOpacity(text_alpha)
            p.drawImage(QPointF(x, y), img)
        p.end()


class GlitchOverlay(QWidget):
    """
    Слой помех поверх окна.

    Помехи есть **постоянно** — это не фон, а слой поверх содержимого.
    Чем больше закрыто целей сверх плана, тем сильнее шум и полосы:
    приложение будто ломается всё сильнее.

    Мышь сквозь слой проходит, работать он не мешает.
    """

    FPS = 90          # помехи идут в общий такт окна — 90 кадров в секунду
    TILE = 160          # размер плитки шума
    FLASH_MS = 320      # длительность вспышки при пробитии 100 %

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._level = 0.0          # 0..1 — насколько сильный шум
        self._tiles = self._make_tiles()
        self._tile_index = 0
        self._frame = 0
        self._show_bands = False
        self._offset = QPointF(0, 0)
        self._until = 0.0          # вспышка
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._timer.start(FRAME_MS)
        if parent is not None:
            # держим слой на весь размер окна и поверх содержимого
            parent.installEventFilter(self)

    @staticmethod
    def _make_tiles():
        """Несколько плиток шума — рисуются по очереди, поэтому не видно узора."""
        tiles = []
        for n in range(3):
            img = QImage(GlitchOverlay.TILE, GlitchOverlay.TILE,
                         QImage.Format_ARGB32_Premultiplied)
            img.fill(Qt.transparent)
            p = QPainter(img)
            p.setPen(Qt.NoPen)
            for _ in range(520):
                x = random.randrange(GlitchOverlay.TILE)
                y = random.randrange(GlitchOverlay.TILE)
                a = random.randint(6, 30)
                p.fillRect(x, y, 1, 1, QColor(255, 255, 255, a))
            # редкие более яркие точки — «сбой сигнала»
            for _ in range(22):
                x = random.randrange(GlitchOverlay.TILE)
                y = random.randrange(GlitchOverlay.TILE)
                p.fillRect(x, y, random.choice((2, 3)), 1,
                           QColor(255, 255, 255, random.randint(40, 110)))
            p.end()
            tiles.append(QPixmap.fromImage(img))
        return tiles

    def set_level(self, level):
        """
        Сила помех: 0 — нет вовсе, 1 — сильно.

        Уровень может быть и больше 1: приложение не сломано «до конца»,
        помехи продолжают нарастать с каждой закрытой целью сверх плана.
        """
        self._level = max(0.0, float(level))
        # Показывать и поднимать слой только при реальном изменении состояния:
        # повторный raise_ без нужды дёргает окно и заметно моргает.
        if self._level > 0.01:
            if not self.isVisible():
                self.show()
                self.raise_()
        elif time.monotonic() >= self._until:
            if self.isVisible():
                self.hide()
        self._sync_timer()
        self.update()

    def _sync_timer(self):
        """Кадры идут, только когда есть что показывать."""
        need = self._level > 0.01 or time.monotonic() < self._until
        if need and not self._timer.isActive():
            self._timer.start(FRAME_MS)
        elif not need and self._timer.isActive():
            self._timer.stop()

    def flash(self, duration=None):
        """Вспышка помех: несколько ярких полос, слегка сдвинутых."""
        ms = self.FLASH_MS if duration is None else duration
        self._until = time.monotonic() + ms / 1000.0
        self.show()
        self.raise_()
        self._sync_timer()
        self.update()

    def _tick(self):
        self._frame += 1
        # Шум ползёт не на каждом кадре: на 90 Гц картинка иначе мерцает.
        if self._frame % 2 == 0:
            self._offset = QPointF(random.uniform(0, self.TILE),
                                   random.uniform(0, self.TILE))
        if self._frame % 6 == 0:
            self._tile_index = (self._tile_index + 1) % len(self._tiles)
        # разрывы — не каждый кадр, иначе картинка дрожит
        self._show_bands = (self._frame % 20 == 0)
        self.update()
        if time.monotonic() >= self._until and self._level <= 0.01:
            self._timer.stop()

    def eventFilter(self, obj, event):
        """Слой всегда по размеру окна и поверх содержимого."""
        if obj is self.parent():
            if event.type() in (QEvent.Resize, QEvent.Show):
                self.setGeometry(obj.rect())
                self.raise_()
        return super().eventFilter(obj, event)

    @staticmethod
    def effect(level):
        """
        Сколько будет шума и полос при такой силе помех.

        Уровень 0..1 — база (первая превышенная цель), выше 1 — усиление.
        Зерно (шум) остаётся, а полосы сбоя — это и есть сам глитч:
        каждая полоса расщеплена на красный, зелёный и синий каналы.
        """
        base = min(1.0, max(0.0, level))
        extra = max(0.0, level - 1.0)
        # зерна много, разрывов мало: глитч — тихий, а шум — заметный
        opacity = 0.20 + 0.26 * base + 0.08 * min(extra, 1.5)
        bands = min(8, int(base * 3) + int(extra * 3))
        return opacity, bands

    def paintEvent(self, event):
        p = QPainter(self)
        width = max(1, self.width())
        height = max(1, self.height())
        level = self._level

        # постоянный шум — едва заметное зерно, его сила растёт от _level
        if level > 0.01:
            pix = self._tiles[self._tile_index]
            brush = QBrush(pix)
            tr = QTransform()
            tr.translate(self._offset.x(), self._offset.y())
            brush.setTransform(tr)
            opacity, bands = self.effect(level)
            p.setOpacity(opacity)
            p.fillRect(self.rect(), brush)
            p.setOpacity(1.0)

            # глитч — полосы сбоя, расщеплённые на каналы R/G/B:
            # светлая «полоса разрыва» и три цветные копии со смещением —
            # красный левее, зелёный на месте, синий правее.
            # появляются не каждый кадр — иначе картинка дрожит
            band_alpha = min(70, 24 + int(max(0.0, level - 1.0) * 8))
            for _ in range(bands if self._show_bands else 0):
                y = random.randint(0, max(1, height - 6))
                h = random.choice((1, 2, 2, 3, 4))
                bw = random.randint(90, max(180, width * 2 // 3))
                bx = random.randint(-80, max(1, width - bw // 2))
                alpha = random.randint(band_alpha - 10, band_alpha + 25)
                shift = random.randint(2, 10)
                # тело полосы
                p.fillRect(QRectF(bx, y, bw, h),
                           QColor(255, 255, 255, min(110, alpha // 2)))
                # каналы со смещением
                p.fillRect(QRectF(bx - shift, y, bw, h),
                           QColor(255, 0, 0, alpha))
                p.fillRect(QRectF(bx + shift, y, bw, h),
                           QColor(0, 0, 255, alpha))
                p.fillRect(QRectF(bx, y, bw, h),
                           QColor(0, 255, 0, alpha))

        # вспышка при пробитии 100 %
        left = self._until - time.monotonic()
        if left > 0:
            for _ in range(4):
                y = random.randint(0, height - 8)
                h = random.randint(2, 7)
                band = QRectF(random.randint(-30, 30), y, width, h)
                p.fillRect(band, QColor(255, 255, 255, random.randint(18, 34)))
            if left > self.FLASH_MS / 1000.0 - 0.06:
                p.fillRect(self.rect(), QColor(255, 255, 255, 7))
        p.end()


# Глитч на всех окнах сразу: уровень помех общий для приложения.
_GLITCH_LEVEL = 0.0
_GLITCH_OVERLAYS = []


def attach_glitch(window):
    """Повесить слой помех на окно: он лежит поверх содержимого, не фон."""
    overlay = GlitchOverlay(window)
    overlay.set_level(_GLITCH_LEVEL)
    overlay.setGeometry(window.rect())
    if _GLITCH_LEVEL > 0.01:
        overlay.show()
    overlay.raise_()
    _GLITCH_OVERLAYS.append(overlay)
    return overlay


def set_glitch_level(level):
    """Сила помех для всех окон сразу (может быть больше 1 — помехи растут)."""
    global _GLITCH_LEVEL
    _GLITCH_LEVEL = max(0.0, float(level))
    alive = []
    for ov in _GLITCH_OVERLAYS:
        try:
            ov.set_level(_GLITCH_LEVEL)
            if _GLITCH_LEVEL > 0.01:
                ov.show()
            alive.append(ov)
        except RuntimeError:
            pass          # окно уже закрыто
    _GLITCH_OVERLAYS[:] = alive


# --- главное окно --------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Цели и задачи")
        self.store = store.Store()
        self.selected_day = store.current_day()   # выбранный день — показываем его задачи
        self._maximized = False
        self._normal_geometry = None
        # Невыполненные задачи с прошлых дней сразу переезжают на сегодня.
        self._today = store.current_day()
        self.carried = self.store.carry_overdue(self._today)

        # Окно без системной рамки: своя шапка внутри окна, скругления и
        # чёрная рамка — свои. Стекло: окно должно быть полупрозрачным,
        # иначе размытия за ним не видно.
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        app_icon = paths.icon_file()
        if app_icon:
            self.setWindowIcon(QIcon(app_icon))

        root = Backdrop()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Осколки на чёрном фоне: отдельный слой под панелями окна.
        # GOALS_NO_SHARDS=1 — запустить без осколков (замер нагрузки).
        self.shards = None

        self.title_bar = TitleBar(self)
        outer.addWidget(self.title_bar)

        body = QWidget()
        body.setObjectName("root")
        self.body = body
        outer.addWidget(body, 1)
        layout = QHBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(self.build_sidebar())

        right = QWidget()
        right.setObjectName("root")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(20, 10, 20, 12)
        right_layout.setSpacing(10)

        # Шапка дня. Фиксированная высота: иначе при свёрнутых блоках
        # лишнее место разъезжается между виджетами и надписи уезжают вниз.
        self.day_header_host = QWidget()
        self.day_header_host.setObjectName("root")
        self.day_header_host.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.day_header_host.setLayout(self.build_day_header())
        right_layout.addWidget(self.day_header_host)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.cards_host = QWidget()
        self.cards_host.setObjectName("root")
        self.cards_box = QVBoxLayout(self.cards_host)
        self.cards_box.setContentsMargins(0, 0, 6, 0)
        self.cards_box.setSpacing(8)
        # Надпись «Целей на этот день нет.» живёт в вёрстке всегда и просто
        # появляется/исчезает, когда список пуст.
        self._empty_label = QLabel("Целей на этот день нет.")
        self._empty_label.setAlignment(Qt.AlignCenter)
        self._empty_label.setStyleSheet(f"color: {MUTED}; font-size: 11pt; padding: 30px;")
        self.cards_box.addWidget(self._empty_label)
        self._empty_shown = True
        self.cards_box.addStretch(1)

        # Блок непринятых целей: они висят отдельно, пока их не принять.
        # Блок не растягивается по высоте — он всегда по размеру содержимого,
        # иначе надписи разъезжаются, когда блоки свёрнуты.
        self.pending_host = QWidget()
        self.pending_host.setObjectName("root")
        self.pending_host.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.pending_box = QVBoxLayout(self.pending_host)
        self.pending_box.setContentsMargins(0, 0, 6, 0)
        self.pending_box.setSpacing(4)

        # Заголовок блока со стрелкой: весь блок можно свернуть.
        self._pending_folded = False
        header = QWidget()
        header.setObjectName("root")
        head = QHBoxLayout(header)
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(2)

        self.pending_arrow = SmoothButton("▾")
        self.pending_arrow.setObjectName("ghost")
        self.pending_arrow.setFixedWidth(18)
        self.pending_arrow.setFixedHeight(20)
        self.pending_arrow.setToolTip("Свернуть или развернуть список")
        self.pending_arrow.setCursor(Qt.PointingHandCursor)
        self.pending_arrow.clicked.connect(self.toggle_pending)
        head.addWidget(self.pending_arrow)

        self.pending_title = FoldLabel("Не начатые цели")
        self.pending_title.setStyleSheet(
            f"color: {MUTED}; font-size: 9pt; padding: 2px 2px 0 2px;")
        self.pending_title.setToolTip("Свернуть или развернуть список")
        self.pending_title.clicked.connect(self.toggle_pending)
        head.addWidget(self.pending_title)
        head.addStretch(1)
        self.pending_box.addWidget(header)

        # Строки непринятых целей лежат в отдельном контейнере — его можно
        # скрыть, свернув блок целиком.
        self.pending_rows_host = QWidget()
        self.pending_rows_host.setObjectName("root")
        self.pending_rows_box = QVBoxLayout(self.pending_rows_host)
        self.pending_rows_box.setContentsMargins(0, 0, 6, 0)
        self.pending_rows_box.setSpacing(4)
        self.pending_box.addWidget(self.pending_rows_host)

        self.scroll.setWidget(self.cards_host)
        right_layout.addWidget(self.pending_host)

        # Надпись над рабочим списком — как «Не начатые цели» над блоком выше.
        # Блок тоже сворачивается стрелкой.
        self._accepted_folded = False
        accepted_header = QWidget()
        accepted_header.setObjectName("root")
        self.accepted_header = accepted_header
        a_head = QHBoxLayout(accepted_header)
        a_head.setContentsMargins(0, 0, 0, 0)
        a_head.setSpacing(2)

        self.accepted_arrow = SmoothButton("▾")
        self.accepted_arrow.setObjectName("ghost")
        self.accepted_arrow.setFixedWidth(18)
        self.accepted_arrow.setFixedHeight(20)
        self.accepted_arrow.setToolTip("Свернуть или развернуть список")
        self.accepted_arrow.setCursor(Qt.PointingHandCursor)
        self.accepted_arrow.clicked.connect(self.toggle_accepted)
        a_head.addWidget(self.accepted_arrow)

        self.accepted_title = FoldLabel("Принятые цели")
        self.accepted_title.setStyleSheet(
            f"color: {MUTED}; font-size: 9pt; padding: 2px 2px 0 2px;")
        self.accepted_title.setToolTip("Свернуть или развернуть список")
        self.accepted_title.clicked.connect(self.toggle_accepted)
        a_head.addWidget(self.accepted_title)
        a_head.addStretch(1)
        right_layout.addWidget(accepted_header)
        right_layout.addWidget(self.scroll, 1)

        # Блок «Скрытые цели» — внизу окна, под рабочим списком. Он появляется,
        # только когда есть скрытые цели, и тоже сворачивается стрелкой.
        self._hidden_folded = False
        self.hidden_host = QWidget()
        self.hidden_host.setObjectName("root")
        self.hidden_host.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        hidden_box = QVBoxLayout(self.hidden_host)
        hidden_box.setContentsMargins(0, 0, 6, 0)
        hidden_box.setSpacing(4)

        hidden_header = QWidget()
        hidden_header.setObjectName("root")
        h_head = QHBoxLayout(hidden_header)
        h_head.setContentsMargins(0, 0, 0, 0)
        h_head.setSpacing(2)

        self.hidden_arrow = SmoothButton("▾")
        self.hidden_arrow.setObjectName("ghost")
        self.hidden_arrow.setFixedWidth(18)
        self.hidden_arrow.setFixedHeight(20)
        self.hidden_arrow.setToolTip("Свернуть или развернуть список")
        self.hidden_arrow.setCursor(Qt.PointingHandCursor)
        self.hidden_arrow.clicked.connect(self.toggle_hidden)
        h_head.addWidget(self.hidden_arrow)

        self.hidden_title = FoldLabel("Скрытые цели")
        self.hidden_title.setStyleSheet(
            f"color: {MUTED}; font-size: 9pt; padding: 2px 2px 0 2px;")
        self.hidden_title.setToolTip("Свернуть или развернуть список")
        self.hidden_title.clicked.connect(self.toggle_hidden)
        h_head.addWidget(self.hidden_title)
        h_head.addStretch(1)
        hidden_box.addWidget(hidden_header)

        self.hidden_rows_host = QWidget()
        self.hidden_rows_host.setObjectName("root")
        self.hidden_rows_box = QVBoxLayout(self.hidden_rows_host)
        self.hidden_rows_box.setContentsMargins(0, 0, 6, 0)
        self.hidden_rows_box.setSpacing(4)
        hidden_box.addWidget(self.hidden_rows_host)

        right_layout.addWidget(self.hidden_host)
        self.hidden_host.setVisible(False)

        layout.addWidget(right, 1)

        # Пробуем включить системное стекло: то, что за окном, видно сквозь
        # него. Размытие лёгкое, фон почти прозрачный — рабочий стол видно.
        # Если стекло не получилось — рисуем свой тёмный градиент.
        # Стекло: окно полупрозрачное и видно рабочий стол. Системного
        # размытия тут нет намеренно: Windows размывает одинаково сильно,
        # «жидкий стекло» получается мутным. Вместо него — лёгкий тёмный слой
        # и тёмные панели внутри окна.
        self.acrylic_ok = True
        root.gradient_enabled = True
        root.base_alpha = 0.0
        root.tint_alpha = 190        # фон почти чёрный — осколки на нём светятся
        root._build_assets()

        # Стеклянная кромка поверх окна: одинаковая и на прямых краях,
        # и на скруглённых углах.
        self.frame = None
        if SHOW_FRAME:
            self.frame = WindowFrame(self)
            self.frame.setGeometry(self.rect())
            self.frame.raise_()

        # За края и углы окно растягивается мышью: у frameless-окна системных
        # рамок захвата нет, поэтому размер меняем сами.
        self.grip_l = ResizeGrip(self, Qt.LeftEdge, self)
        self.grip_r = ResizeGrip(self, Qt.RightEdge, self)
        self.grip_t = ResizeGrip(self, Qt.TopEdge, self)
        self.grip_b = ResizeGrip(self, Qt.BottomEdge, self)
        self.grip_tl = ResizeGrip(self, Qt.TopEdge | Qt.LeftEdge, self)
        self.grip_tr = ResizeGrip(self, Qt.TopEdge | Qt.RightEdge, self)
        self.grip_bl = ResizeGrip(self, Qt.BottomEdge | Qt.LeftEdge, self)
        self.grip_br = ResizeGrip(self, Qt.BottomEdge | Qt.RightEdge, self)

        self._known_goals = set()
        self._new_goal_row = None
        self.render_cards()
        self.update_stats()
        self.update_day_header()

        # Осколки — слой под панелями, но над чёрным фоном: со свечением они
        # не пропадают и не мешают читать интерфейс.
        if not os.environ.get("GOALS_NO_SHARDS"):
            self.shards = ShardsLayer(body)
            self.shards.setGeometry(body.rect())
            self.shards.lower()

        # Заставка при запуске: чёрный экран → надпись ZAKAT → приложение.
        # Слой поверх всего окна, мышь сквозь него проходит.
        self.intro = IntroOverlay(self)
        self.intro.setGeometry(self.rect())
        self.intro.show()
        self.intro.raise_()

        # Помехи поверх всего окна. Это не фон, а слой поверх содержимого:
        # до превышения плана помех нет, дальше сила растёт.
        self.glitch = attach_glitch(self)

        # Окно открываем в прежнем размере — 1040×760, по центру экрана.
        self._fit_to_screen()
        self._layout_grips()

        # Смена суток, пока приложение открыто: просроченные задачи переезжают.
        self._day_timer = QTimer(self)
        self._day_timer.setInterval(60_000)
        self._day_timer.timeout.connect(self.check_day_change)
        self._day_timer.start()

        # Общий такт анимации: 90 кадров в секунду (монитор 240 Гц).
        # Один таймер на все слои — иначе каждый слой просит перерисовку сам
        # по себе, и полупрозрачное окно composites несколько раз за кадр.
        self._clock = QTimer(self)
        self._clock.setTimerType(Qt.PreciseTimer)
        self._clock.setInterval(FRAME_MS)
        self._clock.timeout.connect(self._tick_layers)
        self._clock.start()

        # Анимации крутит тот же такт: шаг анимации совпадает с кадром окна.
        Tweener.instance().claim_clock()

        # Если файл данных изменили на диске (правка руками, другой запуск) —
        # подхватываем её, а не затираем своим состоянием.
        self._watcher = QFileSystemWatcher([self.store.path])
        self._watcher.fileChanged.connect(self.on_data_changed)

    # --- общий такт анимации ---
    def _tick_layers(self):
        """
        Один кадр анимации: двигаем все слои разом.

        Так раньше было три независимых таймера — фон, осколки и круг. Каждый
        просил перерисовку сам по себе, поэтому окно пересобиралось несколько раз
        за кадр, а это на прозрачном окне стоит дороже всего остального.
        Теперь такт один, и частота кадров на экране равна ему — 90 в секунду.

        Здесь же идут анимации интерфейса: они живут в том же такте, поэтому
        каждый шаг анимации попадает в кадр окна.
        """
        Tweener.instance().tick()
        root = self.centralWidget()
        if isinstance(root, Backdrop):
            root._tick()
        if self.shards is not None:
            self.shards._tick()

    # --- окно: размер, разворот, рамка ---
    def _fit_to_screen(self):
        """Открываем окно в прежнем размере — 1040×760, по центру экрана."""
        self.setMinimumSize(900, 600)
        width, height = 1040, 760
        screen = QApplication.primaryScreen()
        if screen is None:
            self.resize(width, height)
            return
        area = screen.availableGeometry()
        if width > area.width() or height > area.height():
            self.resize(min(width, area.width()), min(height, area.height()))
            return
        x = area.x() + (area.width() - width) // 2
        y = area.y() + (area.height() - height) // 2
        self.setGeometry(x, y, width, height)

    def _layout_grips(self):
        """Расставляем полоски захвата по краям окна."""
        w, h = self.width(), self.height()
        edge, corner = 6, 16
        self.grip_l.setGeometry(0, corner, edge, max(1, h - 2 * corner))
        self.grip_r.setGeometry(w - edge, corner, edge, max(1, h - 2 * corner))
        self.grip_t.setGeometry(corner, 0, max(1, w - 2 * corner), edge)
        self.grip_b.setGeometry(corner, h - edge, max(1, w - 2 * corner), edge)
        self.grip_tl.setGeometry(0, 0, corner, corner)
        self.grip_tr.setGeometry(w - corner, 0, corner, corner)
        self.grip_bl.setGeometry(0, h - corner, corner, corner)
        self.grip_br.setGeometry(w - corner, h - corner, corner, corner)
        for grip in (self.grip_l, self.grip_r, self.grip_t, self.grip_b,
                     self.grip_tl, self.grip_tr, self.grip_bl, self.grip_br):
            grip.raise_()

    def toggle_maximized(self):
        """Развернуть на весь экран или вернуть обычный размер."""
        if self._maximized:
            if self._normal_geometry is not None:
                self.setGeometry(self._normal_geometry)
            self._maximized = False
        else:
            self._normal_geometry = self.geometry()
            screen = QApplication.primaryScreen()
            area = screen.availableGeometry() if screen else self.geometry()
            self.setGeometry(area)
            self._maximized = True
        self.title_bar.btn_max.setText("❐" if self._maximized else "□")

    def showEvent(self, event):
        super().showEvent(event)
        # после показа окна известен настоящий размер содержимого —
        # слой осколков растягиваем по нему
        shards = getattr(self, "shards", None)
        if shards is not None:
            shards.setGeometry(self.body.rect())
            shards.lower()
        # Заставка запуска: только один раз за запуск приложения.
        intro = getattr(self, "intro", None)
        if intro is not None and not getattr(self, "_intro_done", False):
            self._intro_done = True
            intro.setGeometry(self.rect())
            intro.raise_()
            intro.start()

    def on_circle_fired(self):
        """Круг пробил план: вспышка помех."""
        glitch = getattr(self, "glitch", None)
        if glitch is not None:
            glitch.setGeometry(self.rect())
            glitch.flash()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        frame = getattr(self, "frame", None)
        if frame is not None:
            frame.setGeometry(self.rect())
            frame.raise_()
        if hasattr(self, "grip_l"):
            self._layout_grips()
        shards = getattr(self, "shards", None)
        if shards is not None:
            shards.setGeometry(self.body.rect())
            shards.lower()
        # заставка всегда поверх всего окна
        intro = getattr(self, "intro", None)
        if intro is not None:
            intro.setGeometry(self.rect())
            intro.raise_()
        # глитч — над содержимым, но под заставкой
        glitch = getattr(self, "glitch", None)
        if glitch is not None:
            glitch.setGeometry(self.rect())
            glitch.raise_()
            if intro is not None:
                intro.raise_()

    # --- боковая панель ---
    def build_sidebar(self):
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(292)
        # Важно: селектор QWidget#sidebar, а не просто QWidget.
        # Иначе правило растекается на кнопки внутри и убивает их оформление.
        side.setStyleSheet(
            f"QWidget#sidebar {{ background: {GLASS_SIDEBAR};"
            f" border-right: 1px solid {GLASS_BORDER};"
            # правый верхний угол панели скруглён — без него тёмный блок
            # упирается в светлый фон-window резким углом
            f" border-top-right-radius: 18px; border-bottom-right-radius: 18px;"
            # нижний левый угол — под стекло окна, иначе панель выпирает
            # за скругление квадратом
            f" border-bottom-left-radius: {FRAME_RADIUS}px; }}")
        box = QVBoxLayout(side)
        box.setContentsMargins(20, 12, 20, 18)
        box.setSpacing(6)

        # Заголовок приложения теперь в шапке окна — здесь только подпись.
        subtitle = QLabel("Закрыто целей за неделю" if CIRCLE_PERIOD == "week"
                          else "Закрыто целей за месяц")
        subtitle.setObjectName("circle_subtitle")
        subtitle.setStyleSheet(f"color: {MUTED}; font-size: 9pt;")
        subtitle.setWordWrap(True)
        box.addWidget(subtitle)
        box.addSpacing(10)
        self.circle_subtitle = subtitle

        self.circle = CircleProgress()
        self.circle.fired.connect(self.on_circle_fired)
        box.addWidget(self.circle, 0, Qt.AlignHCenter)
        box.addSpacing(8)

        self.stat_goals = QLabel()
        self.stat_tasks = QLabel()
        for label in (self.stat_goals, self.stat_tasks):
            label.setStyleSheet(f"color: {MUTED};")
            box.addWidget(label)
        box.addSpacing(12)

        # --- панель месяца: календарь задач + прогресс месяца ---
        panel = QFrame()
        panel.setObjectName("card")
        panel.setStyleSheet(
            f"#card {{ background: {GLASS_CARD}; border: 1px solid {GLASS_BORDER};"
            f" border-top: 1px solid {rgba('#ffffff', 0.34)}; border-radius: 16px; }}")
        panel_box = QVBoxLayout(panel)
        panel_box.setContentsMargins(14, 12, 14, 12)
        panel_box.setSpacing(8)

        self.month_title = QLabel()
        font = QFont(UI_FONT, 10)
        font.setBold(True)
        self.month_title.setFont(font)
        panel_box.addWidget(self.month_title)

        # Календарь слева, справа от него — зелёный процент выполнения периода.
        cal_row = QHBoxLayout()
        cal_row.setSpacing(10)
        cal_row.setContentsMargins(0, 0, 0, 0)

        self.graph = MonthGraph()
        self.graph.dayClicked.connect(self.on_mini_day)
        cal_row.addWidget(self.graph, 0, Qt.AlignTop)

        pct_col = QVBoxLayout()
        pct_col.setSpacing(1)
        pct_col.setContentsMargins(0, 2, 0, 0)

        self.period_pct = QLabel("0%")
        pct_font = QFont(UI_FONT, 19)
        pct_font.setBold(True)
        self.period_pct.setFont(pct_font)
        self.period_pct.setStyleSheet(f"color: {GREEN};")
        self.period_pct.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        pct_col.addWidget(self.period_pct)

        cal_row.addLayout(pct_col, 1)
        panel_box.addLayout(cal_row)

        hint = QLabel("Кликни по числу — откроются задачи дня")
        hint.setStyleSheet(f"color: {MUTED}; font-size: 8pt;")
        panel_box.addWidget(hint)

        # Серия закрытий: сколько дней подряд шли закрытия.
        self.streak_info = QLabel()
        self.streak_info.setStyleSheet(f"color: {MUTED}; font-size: 9pt;")
        panel_box.addWidget(self.streak_info)

        box.addWidget(panel)
        box.addSpacing(14)

        self.btn_new = SmoothButton("+ Новая цель")
        self.btn_new.setObjectName("primary")
        self.btn_new.clicked.connect(self.new_goal)
        box.addWidget(self.btn_new)
        box.addStretch(1)

        if paths.IS_MAC:
            hint = QLabel("Данные хранятся в data.json в папке\n"
                          "Application Support в папке твоего пользователя.\n"
                          "Скопируй этот файл — и это твоя резервная копия.")
        else:
            hint = QLabel("Данные хранятся в data.json рядом с программой.\n"
                          "Скопируй этот файл — и это твоя резервная копия.")
        hint.setStyleSheet(f"color: {MUTED}; font-size: 8pt;")
        hint.setWordWrap(True)
        box.addWidget(hint)
        return side

    # --- шапка выбранного дня ---
    def build_day_header(self):
        row = QHBoxLayout()
        row.setSpacing(6)

        self.btn_prev_day = SmoothButton("‹")
        self.btn_prev_day.setObjectName("ghost arrow")
        self.btn_prev_day.setToolTip("Предыдущий день")
        self.btn_prev_day.clicked.connect(lambda: self.shift_day(-1))
        row.addWidget(self.btn_prev_day)

        self.day_title = QLabel()
        font = QFont(UI_FONT, 13)
        font.setBold(True)
        self.day_title.setFont(font)
        row.addWidget(self.day_title)

        self.btn_next_day = SmoothButton("›")
        self.btn_next_day.setObjectName("ghost arrow")
        self.btn_next_day.setToolTip("Следующий день")
        self.btn_next_day.clicked.connect(lambda: self.shift_day(1))
        row.addWidget(self.btn_next_day)

        self.btn_today = SmoothButton("Сегодня")
        self.btn_today.setObjectName("ghost")
        self.btn_today.clicked.connect(self.go_today)
        row.addWidget(self.btn_today)

        self.day_info = QLabel()
        self.day_info.setStyleSheet(f"color: {MUTED};")
        row.addWidget(self.day_info)
        row.addStretch(1)
        return row

    # --- данные ---
    def update_stats(self):
        goals = self.store.goals
        year, month = self.selected_day.year, self.selected_day.month

        # Статистика — по месяцу выбранного дня, а не по всем целям сразу.
        total_goals, done_goals, not_started = store.month_goals_stats(
            goals, year, month)
        self.stat_goals.setText(f"Целей: {total_goals} · выполнено {done_goals}"
                                 f" · не начато {not_started}")
        tasks_done, tasks_total = store.month_tasks_stats(goals, year, month)
        self.stat_tasks.setText(f"Задач: {tasks_done} из {tasks_total}")

        # Круг — план недели: сколько целей закрыто из 20 (или из 90 за месяц,
        # если CIRCLE_PERIOD = "month"). Дальше 100 % круг полный, а меняется
        # только цвет.
        if CIRCLE_PERIOD == "week":
            closed = store.week_closed_goals(goals, self.selected_day)
        else:
            closed = store.month_closed_goals(goals, year, month)
        self.circle.set_progress(closed / float(CIRCLE_TARGET),
                                 f"закрыто {closed} из {CIRCLE_TARGET}")

        # Процент выполнения периода — зелёным, справа от календаря.
        percent = int(round(closed / float(CIRCLE_TARGET) * 100))
        self.period_pct.setText(f"{percent}%")

        # Помехи на всех окнах: до превышения плана их нет вообще,
        # после 100 % они непрерывные и с каждой закрытой целью сверх
        # плана становятся только сильнее (уровень растёт без потолка).
        excess = max(0, closed - CIRCLE_TARGET)
        set_glitch_level(excess * 0.15 if excess else 0.0)

        self.update_month()

    def update_month(self):
        """Пересчитать календарь и прогресс месяца выбранного дня."""
        year, month = self.selected_day.year, self.selected_day.month

        planned = {}
        for goal in self.store.goals:
            for task in goal.get("tasks") or []:
                day = store.parse_date(task.get("date"))
                if not day or (day.year, day.month) != (year, month):
                    continue
                planned[day.day] = planned.get(day.day, 0) + 1

        # Сколько закрыто в каждый день месяца (цели + задачи): по этому числу
        # календарь красит ячейку (3 и больше — красным, 2 — тусклее).
        closed_days = store.month_closed_per_day(self.store.goals, year, month)

        self.graph.set_month(year, month, planned, closed_days, self.selected_day.day)
        self.month_title.setText(f"{MONTH_NAMES[month - 1]} {year}")

        # Серия закрытий: сколько дней подряд шли закрытия (цели или задачи).
        days = store.streak(self.store.goals)
        self.streak_info.setText(f"дней подряд: {days}")
        # Цвет меняем, только когда он реально другой: setStyleSheet
        # заставляет Qt перерисовать подпись целиком.
        streak_style = f"color: {GREEN if days else MUTED}; font-size: 9pt;"
        if getattr(self, "_streak_style", None) != streak_style:
            self._streak_style = streak_style
            self.streak_info.setStyleSheet(streak_style)
    def update_day_header(self):
        """Подписи в шапке дня."""
        day = self.selected_day
        self.day_title.setText(f"{day.day} {MONTHS_GEN[day.month - 1]} {day.year}")
        done, total = store.day_progress(self.store.goals, day)
        text = f"{total} задач · выполнено {done}"
        moved = store.carried_into(self.store.goals, day)
        if moved:
            text += f" · перенесено {moved}"
        self.day_info.setText(text)
        self.btn_today.setEnabled(day != store.current_day())

    def on_data_changed(self, path):
        """Файл данных изменили на диске — перечитываем и обновляем окно."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                disk = json.load(f)
        except (OSError, ValueError):
            disk = None
        if disk is not None and disk == self.store.data:
            # Это наша же запись: Qt снял путь из наблюдения — вернём его.
            if path not in self._watcher.files():
                self._watcher.addPath(path)
            return
        self.store.load()
        self.render_cards()
        self.update_stats()
        self.update_day_header()
        if path not in self._watcher.files():
            self._watcher.addPath(path)

    def check_day_change(self):
        """Наступило новое утро — просроченные задачи переезжают на новый день."""
        today = store.current_day()
        if today == self._today:
            return
        was_today = self.selected_day == self._today
        self._today = today
        self.carried += self.store.carry_overdue(today)
        if was_today:
            # Пользователь смотрел на «сегодня» — переходим на новый день.
            self.selected_day = today
        self.refresh_data()

    # --- переключение дня ---
    def select_day(self, day):
        """Выбрать день: список задач обновится в этом же окне."""
        old_week = store.week_range(self.selected_day)
        self.selected_day = day
        if store.week_range(day) != old_week:
            # Другая неделя — треугольники прежнего периода убираем.
            self.circle.clear_burst()
        self.update_day_header()
        self.update_month()
        self.render_cards()

    def shift_day(self, delta):
        self.select_day(self.selected_day + timedelta(days=delta))

    def go_today(self):
        self.select_day(store.current_day())

    def on_mini_day(self, day):
        """Клик по числу в маленьком календаре — выбрать этот день."""
        year, month = self.selected_day.year, self.selected_day.month
        self.select_day(date(year, month, day))

    def refresh_data(self):
        """Данные изменились — обновить всё, что показывает день."""
        self.render_cards()
        self.update_stats()
        self.update_day_header()

    def visible_goals(self):
        """
        Принятые цели для выбранного дня.

        * закрытая цель — только в тот день, когда её закрыли;
        * открытая цель с задачами на этот день — видна;
        * открытая цель вообще без задач (новая) — видна в свой день, иначе
          к ней нельзя было бы добавить первую задачу;
        * открытая цель, у которой задачи только в другие дни, — в этот день
          не показывается: она не «убегает» на чужой день;
        * задача без даты считается задачей дня цели;
        * непринятые цели сюда не попадают — они в отдельном блоке.
        """
        key = self.selected_day.isoformat()
        result = []
        for goal in self.store.goals:
            if store.goal_hidden(goal):
                continue
            if not store.goal_accepted(goal):
                continue
            if goal.get("done"):
                closed = store.goal_done_date(goal) or store.current_day()
                if closed.isoformat() == key:
                    result.append(goal)
                continue
            tasks = goal.get("tasks") or []
            if any(t.get("date") == key for t in tasks):
                result.append(goal)
                continue
            if goal.get("date") == key:
                # Свой день цели: пустая цель или цель с задачей без даты.
                if not tasks or any(t.get("date") is None for t in tasks):
                    result.append(goal)
        return result

    def pending_goals(self):
        """Цели, которые ещё не приняли к выполнению."""
        return [g for g in self.store.goals
                if not store.goal_accepted(g) and not store.goal_hidden(g)]

    def hidden_goals(self):
        """Скрытые цели: они лежат в отдельном блоке внизу окна."""
        return [g for g in self.store.goals if store.goal_hidden(g)]

    # --- плавная перерисовка списков ---------------------------------------

    def _make_card(self, goal, key):
        """Создать карточку цели и подключить её к окну."""
        card = GoalCard(goal, new_task_date=key)
        # День, который показывает карточка, задаётся отдельно: при смене
        # дня карточка не пересоздаётся, а просто переводится на другой
        # день — иначе список дёргался бы целиком.
        card.set_filter(key, goal.get("date"))
        card.taskToggled.connect(self.on_task_toggled)
        card.goalEdited.connect(self.edit_goal)
        card.goalDeleted.connect(self.delete_goal)
        card.taskAdded.connect(self.add_task)
        card.goalFinished.connect(self.on_goal_finished)
        card.taskDeleted.connect(self.on_task_deleted)
        card.taskSubmitted.connect(self.on_task_submitted)
        card.taskDateChanged.connect(self.on_task_date_changed)
        card.goalPaused.connect(self.on_goal_paused)
        card.goalRejected.connect(self.on_goal_rejected)
        card.goalHidden.connect(self.on_goal_hidden)
        return card

    def _drop_card(self, card):
        """Убрать карточку из вёрстки и удалить."""
        self.cards_box.removeWidget(card)
        card.setParent(None)
        card.deleteLater()

    def _card_id(self, widget):
        """id цели, которой принадлежит виджет (None — не карточка)."""
        for gid, card in getattr(self, "_cards", {}).items():
            if card is widget:
                return gid
        return None

    def _cards_end_index(self):
        """Куда вставлять карточку: перед растяжкой в конце списка."""
        return max(1, self.cards_box.count() - 1)

    def _reorder_cards(self, wanted):
        """Разложить карточки в нужном порядке (обычно он и не меняется)."""
        cards = getattr(self, "_cards", {})
        current = []
        for i in range(self.cards_box.count()):
            w = self.cards_box.itemAt(i).widget()
            if w is None or w is self._empty_label:
                continue
            gid = self._card_id(w)
            if gid is None:
                continue          # карточка уже уходит — её не трогаем
            current.append((gid, w))
        if [gid for gid, _ in current] == wanted:
            return
        for _, w in current:
            self.cards_box.removeWidget(w)
        for gid in wanted:
            card = cards.get(gid)
            if card is not None:
                self.cards_box.insertWidget(self._cards_end_index(), card)

    def _sync_empty_label(self, show):
        """Показать или убрать надпись «Целей на этот день нет.» — плавно."""
        if show == self._empty_shown:
            return
        self._empty_shown = show
        if show:
            animate_in(self._empty_label, parent=self)
        else:
            animate_out(self._empty_label, parent=self)

    def render_cards(self):
        """
        Перерисовать карточки целей.

        Карточки не пересоздаются каждый раз: новые плавно появляются,
        ушедшие растворяются, оставшиеся обновляются на месте. Поэтому
        список не «скачет», а мягко перетекает.
        """
        goals = self.visible_goals()
        key = self.selected_day.isoformat()

        cards = getattr(self, "_cards", None)
        if cards is None:
            cards = {}
            self._cards = cards
        if getattr(self, "_cards_day", None) != key:
            # Сменился день. Карточки не пересоздаём: те, что остаются,
            # просто переводятся на новый день (задачи уходят и приходят
            # анимацией), ушедшие — растворяются, новые — появляются.
            self._cards_day = key

        self.accepted_title.setText(
            "Принятые цели" if not goals else f"Принятые цели · {len(goals)}")
        keep_text_height(self.accepted_title)
        set_shown(self.accepted_header, bool(goals))

        wanted = [g["id"] for g in goals]

        # 1. Ушедшие цели растворяются — остальные плавно подтягиваются вверх.
        for gid in list(cards.keys()):
            if gid in wanted:
                continue
            card = cards.pop(gid)
            animate_out(card, parent=self, done=lambda c=card: self._drop_card(c))

        # 2. Новые появляются, оставшиеся обновляются на месте.
        for goal in goals:
            gid = goal["id"]
            card = cards.get(gid)
            if card is None:
                card = self._make_card(goal, key)
                cards[gid] = card
                self.cards_box.insertWidget(self._cards_end_index(), card)
                animate_in(card, parent=self)
            else:
                card.goal = goal
                card.set_filter(key, goal.get("date"))
                # Список задач обновляем по частям: строки не пересоздаются,
                # ушедшие растворяются, новые появляются. Полная перерисовка
                # здесь дёргала бы всю карточку.
                card.sync_tasks()
                card.refresh()

        self._reorder_cards(wanted)
        self._sync_empty_label(not goals)

        self.render_pending()
        self.render_hidden()

    def render_hidden(self):
        """Блок «Скрытые цели»: список скрытых целей и кнопка «Вернуть»."""
        goals = self.hidden_goals()
        rows = getattr(self, "_hidden_rows", None)
        if rows is None:
            rows = {}
            self._hidden_rows = rows
        wanted = [g["id"] for g in goals]

        for gid in list(rows.keys()):
            if gid in wanted:
                continue
            row = rows.pop(gid)
            animate_out(row, parent=self,
                        done=lambda r=row: self._drop_row(r, self.hidden_rows_box))

        for goal in goals:
            gid = goal["id"]
            row = rows.get(gid)
            if row is None:
                row = HiddenGoalRow(goal)
                row.restored.connect(self.on_goal_restored)
                row.deleted.connect(self.delete_goal)
                rows[gid] = row
                self.hidden_rows_box.addWidget(row)
                animate_in(row, parent=self)
            else:
                row.goal = goal
                row.refresh()

        count = len(goals)
        self.hidden_title.setText(
            "Скрытые цели" if not count else f"Скрытые цели · {count}")
        keep_text_height(self.hidden_title)
        if count and not getattr(self, "_hidden_shown", False):
            # Блок появился — и остаётся свёрнутым: раскрыть его можно
            # кликом по стрелке или по заголовку.
            self._hidden_folded = True
            self.hidden_rows_host.setVisible(False)
            self.hidden_arrow.setText("▸")
        self._hidden_shown = bool(count)
        was_shown = bool(getattr(self, "_hidden_block_shown", False))
        self._sync_hidden_block()
        if was_shown and count:
            # блок уже был на месте — изменилась только высота, её едем плавно
            self._animate_block_height(self.hidden_host)

    def _drop_row(self, row, layout):
        """Убрать строку из вёрстки и удалить."""
        layout.removeWidget(row)
        row.setParent(None)
        row.deleteLater()

    def render_pending(self):
        """Блок «Не начатые цели»: строки целей и строка ввода новой цели."""
        goals = self.pending_goals()
        rows = getattr(self, "_pending_rows", None)
        if rows is None:
            rows = {}
            self._pending_rows = rows
        wanted = [g["id"] for g in goals]

        # 1. Ушедшие строки растворяются.
        for gid in list(rows.keys()):
            if gid in wanted:
                continue
            row = rows.pop(gid)
            animate_out(row, parent=self,
                        done=lambda r=row: self._drop_row(r, self.pending_rows_box))

        # 2. Новые строки появляются, старые обновляются на месте.
        for goal in goals:
            gid = goal["id"]
            row = rows.get(gid)
            if row is None:
                row = PendingGoalRow(goal, day=self.selected_day.isoformat())
                row.accepted.connect(self.on_goal_accepted)
                row.deleted.connect(self.delete_goal)
                row.hidden.connect(self.on_goal_hidden)
                row.taskSubmitted.connect(self.on_pending_task_submitted)
                rows[gid] = row
                self.pending_rows_box.insertWidget(self._pending_insert_index(), row)
                animate_in(row, parent=self)
            else:
                row.goal = goal
                row.refresh()

        count = len(goals)
        self.pending_title.setText(
            "Не начатые цели" if not count else f"Не начатые цели · {count}")
        keep_text_height(self.pending_title)
        empty = not count and self._new_goal_row is None
        was_shown = bool(getattr(self, "_pending_shown", False))
        self._sync_pending_block(not empty)
        if was_shown and not empty:
            # блок уже был на месте — изменилась только высота, её едем плавно
            self._animate_block_height(self.pending_host)

    def _pending_insert_index(self):
        """Куда вставлять новую строку: перед строкой ввода новой цели."""
        if self._new_goal_row is not None:
            for i in range(self.pending_rows_box.count()):
                if self.pending_rows_box.itemAt(i).widget() is self._new_goal_row:
                    return i
        return self.pending_rows_box.count()

    def _sync_pending_block(self, show):
        """Показать или убрать весь блок «Не начатые цели» — плавно."""
        if show == getattr(self, "_pending_shown", None):
            return
        self._pending_shown = show
        if show:
            animate_in(self.pending_host, parent=self)
        else:
            animate_out(self.pending_host, parent=self)

    def _animate_block_height(self, host, duration=ANIM_MS):
        """
        Плавно подогнать высоту блока под содержимое.

        Когда внутрь блока добавляется строка, его высота меняется сразу —
        и всё, что ниже, прыгает на эту разницу. Здесь высота едет плавно.
        """
        current = host.height()
        natural = host.sizeHint().height()
        if abs(natural - current) < 2:
            return
        prev = getattr(host, "_height_tween", None)
        if prev is not None:
            prev.stop()
        tween = animate_to_height(host, duration, _EASE_INOUT_QUAD,
                                  done=lambda: host.setMaximumHeight(NO_LIMIT),
                                  start=current)
        host._height_tween = tween

    def _sync_hidden_block(self):
        """Показать или убрать блок «Скрытые цели» — плавно."""
        show = bool(self.hidden_goals())
        if show == getattr(self, "_hidden_block_shown", None):
            return
        self._hidden_block_shown = show
        if show:
            animate_in(self.hidden_host, parent=self)
        else:
            animate_out(self.hidden_host, parent=self)

    def toggle_pending(self):
        """Свернуть или развернуть блок «Не начатые цели»."""
        self._pending_folded = not self._pending_folded
        if self._pending_folded:
            animate_collapse(self.pending_rows_host, parent=self)
        else:
            animate_expand(self.pending_rows_host, parent=self)
        self.pending_arrow.setText("▸" if self._pending_folded else "▾")

    def unfold_pending(self):
        """Показать блок целиком — например, когда добавляют новую цель."""
        if not self._pending_folded:
            return
        self._pending_folded = False
        animate_expand(self.pending_rows_host, parent=self)
        self.pending_arrow.setText("▾")

    def toggle_accepted(self):
        """Свернуть или развернуть блок «Принятые цели»."""
        self._accepted_folded = not self._accepted_folded
        # Прячем сами карточки, а не область прокрутки: она держит место
        # в вёрстке, и надписи остаются закреплены наверху. Гаснем плавно.
        if self._accepted_folded:
            animate_fade(self.cards_host, 0.0, parent=self,
                         done=lambda: self.cards_host.setVisible(False))
        else:
            self.cards_host.setVisible(True)
            animate_fade(self.cards_host, 1.0, parent=self)
        self.accepted_arrow.setText("▸" if self._accepted_folded else "▾")

    def toggle_hidden(self):
        """Свернуть или развернуть блок «Скрытые цели»."""
        self._hidden_folded = not self._hidden_folded
        if self._hidden_folded:
            animate_collapse(self.hidden_rows_host, parent=self)
        else:
            animate_expand(self.hidden_rows_host, parent=self)
        self.hidden_arrow.setText("▸" if self._hidden_folded else "▾")

    def unfold_accepted(self):
        """Показать принятые цели — например, когда приняли новую цель."""
        if not self._accepted_folded:
            return
        self._accepted_folded = False
        self.cards_host.setVisible(True)
        animate_fade(self.cards_host, 1.0, parent=self)
        self.accepted_arrow.setText("▾")

    # --- действия ---
    def new_goal(self):
        """Новая цель: строка ввода в блоке «Не начатые цели»."""
        if self._new_goal_row is not None:
            self._new_goal_row.start_edit()   # строка уже открыта — вернём фокус
            return
        row = NewGoalRow()
        row.saveRequested.connect(self.create_goal)
        row.cancelled.connect(self.cancel_new_goal)
        self._new_goal_row = row
        self.unfold_pending()
        self.pending_rows_box.insertWidget(self._pending_insert_index(), row)
        self._sync_pending_block(True)
        animate_in(row, parent=self)
        row.start_edit()

    def create_goal(self, title):
        """Новая цель сохраняется непринятой: ждёт кнопки «Принять»."""
        self.store.add_goal(title, date_str=self.selected_day.isoformat())
        self.cancel_new_goal()
        self.render_cards()
        self.update_stats()

    def cancel_new_goal(self):
        """Убрать строку ввода новой цели, ничего не сохранив."""
        row = self._new_goal_row
        self._new_goal_row = None
        if row is not None:
            animate_out(row, parent=self,
                        done=lambda r=row: self._drop_row(r, self.pending_rows_box))

    def on_goal_accepted(self, goal_id):
        """Цель принята к выполнению — переезжает в рабочий список дня."""
        self.store.accept_goal(goal_id, self.selected_day.isoformat())
        self.unfold_accepted()
        self.refresh_data()

    def on_goal_paused(self, goal_id):
        """Пауза: цель остаётся на своём дне, но кнопка станет «Принять»."""
        self.store.pause_goal(goal_id)
        self.refresh_data()

    def on_goal_rejected(self, goal_id):
        """Отклонение: цель уходит обратно в непринятые."""
        self.store.reject_goal(goal_id)
        self.refresh_data()

    def on_goal_hidden(self, goal_id):
        """Цель скрыта: она уходит в блок «Скрытые цели» и исчезает из дня."""
        self.store.hide_goal(goal_id)
        self.refresh_data()

    def on_goal_restored(self, goal_id):
        """Цель возвращена из скрытых — она снова в списке непринятых."""
        self.store.unhide_goal(goal_id)
        self.unfold_pending()
        self.refresh_data()

    def on_pending_task_submitted(self, goal_id, title, date_str):
        """Задача добавлена к непринятой цели — обновляем её строку."""
        self.store.add_task(goal_id, title, date_str)
        for row in self.pending_host.findChildren(PendingGoalRow):
            if row.goal.get("id") == goal_id:
                row.refresh_tasks()
                break
        self.update_stats()

    def edit_goal(self, goal_id):
        goal = self.store.find_goal(goal_id)
        if not goal:
            return
        dialog = GoalDialog(goal, parent=self)
        if dialog.exec() == QDialog.Accepted:
            title, note, deadline = dialog.values()
            if title:
                self.store.update_goal(goal_id, title, note, deadline)
                self.render_cards()

    def delete_goal(self, goal_id):
        """Удалить цель вместе с задачами — без окна подтверждения."""
        goal = self.store.find_goal(goal_id)
        if not goal:
            return
        self.store.delete_goal(goal_id)
        self.render_cards()
        self.update_stats()

    def add_task(self, goal_id):
        """Открыть строку ввода задачи прямо в карточке — без модального окна."""
        for card in self.findChildren(GoalCard):
            if card.goal.get("id") == goal_id:
                card.open_task_editor()
                break

    def card_of(self, goal_id):
        """Карточка цели по её id (None — такой карточки нет)."""
        return getattr(self, "_cards", {}).get(goal_id)

    def on_task_submitted(self, goal_id, title, date_str):
        """
        Новая задача сохранена.

        Обновляем только карточку этой цели: полная перерисовка списка при
        добавлении одной задачи тормозила окно (пересоздавались задачи во
        всех карточках разом).
        """
        self.store.add_task(goal_id, title, date_str)
        card = self.card_of(goal_id)
        if card is not None:
            card.goal = self.store.find_goal(goal_id) or card.goal
            card.sync_tasks()
            card.refresh()
        else:
            self.render_cards()
        self.update_stats()
        self.update_day_header()

    def on_task_toggled(self, goal_id, task_id, checked):
        self.store.toggle_task(goal_id, task_id, checked)
        goal = self.store.find_goal(goal_id)
        if goal:
            for card in self.findChildren(GoalCard):
                if card.goal.get("id") == goal_id:
                    card.refresh()
                    break
        self.update_stats()
        self.update_day_header()

    def on_goal_finished(self, goal_id, checked):
        self.store.toggle_goal_done(goal_id, checked)
        goal = self.store.find_goal(goal_id)
        if goal:
            for card in self.findChildren(GoalCard):
                if card.goal.get("id") == goal_id:
                    card.sync_tasks()
                    card.refresh()
                    break
        self.update_stats()

    def on_task_deleted(self, goal_id, task_id):
        self.store.delete_task(goal_id, task_id)
        card = self.card_of(goal_id)
        if card is not None:
            card.goal = self.store.find_goal(goal_id) or card.goal
            card.sync_tasks()
            card.refresh()
        else:
            self.render_cards()
        self.update_stats()
        self.update_day_header()

    def on_task_date_changed(self, goal_id, task_id, date_str):
        """Задачу перенесли на другой день — список дня обновится."""
        self.store.set_task_date(goal_id, task_id, date_str or None)
        self.refresh_data()


APP_ID = "GoalsTasks_" + hashlib.md5(
    os.path.dirname(os.path.abspath(__file__)).encode("utf-8")).hexdigest()[:10]


def acquire_single_instance():
    """
    Не даём открыть вторую копию приложения: две копии держат файл данных
    в памяти и затирают правки друг друга. Если копия уже есть — поднимаем
    её окно и выходим.
    """
    probe = QLocalSocket()
    probe.connectToServer(APP_ID)
    if probe.waitForConnected(300):
        probe.write(b"show")
        probe.flush()
        probe.waitForBytesWritten(300)
        probe.disconnectFromServer()
        return None
    QLocalServer.removeServer(APP_ID)      # хвост от упавшей копии
    server = QLocalServer()
    if not server.listen(APP_ID):
        return server                      # не смогли занять — лучше запустить
    return server


def run():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    register_fonts()                      # Inter из fonts/ (на macOS он обязателен)
    app.setStyleSheet(GLOBAL_QSS)

    server = acquire_single_instance()
    if server is None:
        return                              # копия уже открыта — выходим

    window = MainWindow()

    if paths.IS_MAC:
        # На macOS у frameless-окна нет системного меню, поэтому Cmd+Q
        # не работает сам — добавляем ярлык вручную.
        from PySide6.QtGui import QKeySequence, QShortcut
        quit_shortcut = QShortcut(QKeySequence("Meta+Q"), window)
        quit_shortcut.activated.connect(app.quit)

    def on_connection():
        conn = server.nextPendingConnection()
        if conn is None:
            return
        conn.readyRead.connect(lambda: conn.readAll())
        conn.disconnected.connect(conn.deleteLater)
        window.showNormal()
        window.raise_()
        window.activateWindow()

    server.newConnection.connect(on_connection)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    run()
