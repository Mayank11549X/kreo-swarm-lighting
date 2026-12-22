"""Design tokens. The chrome stays neutral gunmetal; the keyboard's own light
is the only colour, and controls borrow their accent from it."""

from __future__ import annotations

import math

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase

from ..core.color import RGB, oklab_to_rgb, rgb_to_oklab

GUNMETAL = "#1a1d23"   # window
ANODIZED = "#22262e"   # panels
MILLED = "#2b303a"     # raised controls
SEAM = "#363c47"       # borders, tracks
LEGEND = "#e6e8ec"     # primary text
ETCHED = "#8e95a3"     # secondary text
FAINT = "#5d6470"      # disabled text, unlit legends
STEEL = "#9aa4b8"      # accent when the lights are off or colourless
AMBER = "#e8a33d"      # warnings
FAULT = "#e5534b"      # errors

DISPLAY = "Bahnschrift"
DISPLAY_BOLD = "Bahnschrift SemiBold"
DISPLAY_CONDENSED = "Bahnschrift SemiCondensed"
TEXT = "Segoe UI"

RADIUS_CONTROL = 4
RADIUS_PANEL = 8


def qcolor(value: str, alpha: float = 1.0) -> QColor:
    color = QColor(value)
    color.setAlphaF(alpha)
    return color


def font(size: float, family: str = DISPLAY, weight: QFont.Weight | None = None) -> QFont:
    f = QFont(family)
    f.setPixelSize(max(1, round(size)))
    if weight is not None:
        f.setWeight(weight)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


def available(family: str) -> bool:
    return family in QFontDatabase.families()


class Accent(QObject):
    """The accent colour, eased toward the dominant colour of the lights."""

    changed = Signal(QColor)

    def __init__(self) -> None:
        super().__init__()
        self.color = QColor(STEEL)
        self._target = QColor(STEEL)

    def follow(self, colors: list[RGB] | tuple[RGB, ...], level: float) -> None:
        target = derive_accent(colors, level)
        self._target = target
        current = self.color
        mixed = QColor.fromRgbF(
            current.redF() + (target.redF() - current.redF()) * 0.35,
            current.greenF() + (target.greenF() - current.greenF()) * 0.35,
            current.blueF() + (target.blueF() - current.blueF()) * 0.35,
        )
        if _distance(mixed, current) > 0.004:
            self.color = mixed
            self.changed.emit(mixed)

    def soft(self, alpha: float) -> QColor:
        c = QColor(self.color)
        c.setAlphaF(alpha)
        return c


def _distance(a: QColor, b: QColor) -> float:
    return abs(a.redF() - b.redF()) + abs(a.greenF() - b.greenF()) + abs(a.blueF() - b.blueF())


def derive_accent(colors, level: float) -> QColor:
    """A readable UI accent from the lit colours: same hue, fixed lightness."""
    if not colors or level < 0.05:
        return QColor(STEEL)
    total_w = 0.0
    a_sum = b_sum = 0.0
    for r, g, b in colors:
        lab = rgb_to_oklab((r, g, b))
        w = lab[0] ** 2
        a_sum += lab[1] * w
        b_sum += lab[2] * w
        total_w += w
    if total_w <= 1e-6:
        return QColor(STEEL)
    a = a_sum / total_w
    b = b_sum / total_w
    chroma = math.hypot(a, b)
    if chroma < 0.025:
        return QColor(STEEL)
    k = min(0.13, max(0.07, chroma)) / chroma
    r, g, bl = oklab_to_rgb((0.80, a * k, b * k))
    return QColor.fromRgbF(r, g, bl)


ACCENT: Accent | None = None


def accent() -> Accent:
    global ACCENT
    if ACCENT is None:
        ACCENT = Accent()
    return ACCENT


def stylesheet() -> str:
    return f"""
* {{
    outline: none;
}}
QWidget {{
    background: transparent;
    color: {LEGEND};
    font-family: "{DISPLAY}";
    font-size: 13px;
}}
QMainWindow, QWidget#Root {{
    background: {GUNMETAL};
}}
QWidget#Panel {{
    background: {ANODIZED};
    border-radius: {RADIUS_PANEL}px;
}}
QLabel[role="title"] {{
    font-family: "{DISPLAY_BOLD}";
    font-size: 22px;
}}
QLabel[role="section"] {{
    font-family: "{DISPLAY_BOLD}";
    font-size: 15px;
}}
QLabel[role="panel-title"] {{
    font-family: "{DISPLAY_BOLD}";
    font-size: 17px;
}}
QLabel[role="label"] {{
    font-size: 13px;
}}
QLabel[role="value"] {{
    font-family: "{DISPLAY_CONDENSED}";
    font-size: 13px;
    color: {ETCHED};
}}
QLabel[role="help"] {{
    font-family: "{TEXT}";
    font-size: 12px;
    color: {ETCHED};
}}
QLabel[role="faint"] {{
    font-family: "{TEXT}";
    font-size: 12px;
    color: {FAINT};
}}
QLabel[role="warning"] {{
    font-family: "{TEXT}";
    font-size: 12px;
    color: {AMBER};
}}
QLabel a {{
    color: {LEGEND};
}}
QToolTip {{
    background: {MILLED};
    color: {LEGEND};
    border: 1px solid {SEAM};
    border-radius: {RADIUS_CONTROL}px;
    padding: 5px 7px;
    font-family: "{TEXT}";
    font-size: 12px;
}}
QScrollArea, QScrollArea > QWidget > QWidget {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {SEAM};
    border-radius: 3px;
    min-height: 32px;
}}
QScrollBar::handle:vertical:hover {{
    background: #4a5260;
}}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    background: none;
    height: 0;
    width: 0;
}}
QScrollBar:horizontal {{
    height: 0;
}}
QPushButton {{
    background: {MILLED};
    border: 1px solid {SEAM};
    border-radius: {RADIUS_CONTROL}px;
    padding: 6px 14px;
    color: {LEGEND};
}}
QPushButton:hover {{
    background: #333944;
    border-color: #48505d;
}}
QPushButton:pressed {{
    background: #262b33;
}}
QPushButton:disabled {{
    color: {FAINT};
    border-color: #2f343d;
}}
QPushButton:focus {{
    border-color: {ETCHED};
}}
QPushButton[flat="true"] {{
    background: transparent;
    border-color: transparent;
    color: {ETCHED};
    padding: 4px 8px;
}}
QPushButton[flat="true"]:hover {{
    color: {LEGEND};
    background: {MILLED};
}}
QLineEdit {{
    background: {GUNMETAL};
    border: 1px solid {SEAM};
    border-radius: {RADIUS_CONTROL}px;
    padding: 5px 8px;
    selection-background-color: #4a5260;
    font-family: "{DISPLAY_CONDENSED}";
}}
QLineEdit:focus {{
    border-color: {ETCHED};
}}
QComboBox {{
    background: {MILLED};
    border: 1px solid {SEAM};
    border-radius: {RADIUS_CONTROL}px;
    padding: 5px 30px 5px 10px;
    min-height: 20px;
}}
QComboBox:hover {{
    border-color: #48505d;
}}
QComboBox:focus {{
    border-color: {ETCHED};
}}
QComboBox::drop-down {{
    border: none;
    width: 26px;
}}
QComboBox QAbstractItemView {{
    background: {MILLED};
    border: 1px solid {SEAM};
    border-radius: {RADIUS_CONTROL}px;
    padding: 4px;
    selection-background-color: #3a414d;
    outline: none;
}}
QMenu {{
    background: {MILLED};
    border: 1px solid {SEAM};
    border-radius: {RADIUS_PANEL}px;
    padding: 5px;
}}
QMenu::item {{
    padding: 6px 26px 6px 12px;
    border-radius: {RADIUS_CONTROL}px;
    color: {LEGEND};
}}
QMenu::item:selected {{
    background: #3a414d;
}}
QMenu::item:disabled {{
    color: {FAINT};
}}
QMenu::separator {{
    height: 1px;
    background: {SEAM};
    margin: 5px 8px;
}}
QMenu::indicator {{
    width: 14px;
    height: 14px;
    left: 6px;
}}
QDialog {{
    background: {ANODIZED};
}}
"""
