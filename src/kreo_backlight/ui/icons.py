"""Icons: Windows' own Segoe Fluent glyphs, plus the drawn app icon."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QConicalGradient, QFont, QFontDatabase, QIcon, QLinearGradient, QPainter, QPainterPath,
    QPixmap, QRadialGradient,
)

from . import theme

POWER = "\ue7e8"
SETTINGS = "\ue713"
KEYBOARD = "\ue765"
ADD = "\ue710"
DELETE = "\ue74d"
RENAME = "\ue8ac"
MORE = "\ue712"
CHEVRON_DOWN = "\ue70d"
REFRESH = "\ue72c"
INFO = "\ue946"
WARNING = "\ue7ba"
CHECK = "\ue73e"
CLOSE = "\ue711"
FOLDER = "\ue8b7"
USB = "\ue88e"
WIRELESS = "\ue701"
BLUETOOTH = "\ue702"
BRUSH = "\ue771"
PALETTE = "\ue790"
LOCK = "\ue72e"
MOON = "\ue708"
SEARCH = "\ue721"
COPY = "\ue8c8"
BRIGHTNESS = "\ue706"

_family: str | None = None


def glyph_family() -> str:
    global _family
    if _family is None:
        families = set(QFontDatabase.families())
        _family = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in families), "Segoe UI Symbol")
    return _family


def glyph_font(size: float) -> QFont:
    f = QFont(glyph_family())
    f.setPixelSize(max(1, round(size)))
    return f


def glyph_pixmap(glyph: str, size: int = 16, color: str | QColor = theme.LEGEND, ratio: float = 2.0) -> QPixmap:
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.TextAntialiasing)
    painter.setPen(QColor(color))
    painter.setFont(glyph_font(size * 0.9))
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, glyph)
    painter.end()
    return pixmap


def glyph_icon(glyph: str, size: int = 16, color: str | QColor = theme.LEGEND, disabled: str = theme.FAINT) -> QIcon:
    icon = QIcon()
    for ratio in (1.0, 1.5, 2.0):
        icon.addPixmap(glyph_pixmap(glyph, size, color, ratio), QIcon.Normal)
        icon.addPixmap(glyph_pixmap(glyph, size, disabled, ratio), QIcon.Disabled)
    return icon


# --- the app icon --------------------------------------------------------------

def paint_app_icon(painter: QPainter, rect: QRectF, lit: bool = True) -> None:
    """A single keycap glowing from underneath, on a gunmetal tile."""
    s = rect.width()
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.translate(rect.topLeft())
    tile = QRectF(s * 0.04, s * 0.04, s * 0.92, s * 0.92)
    radius = s * 0.2
    base = QLinearGradient(0, tile.top(), 0, tile.bottom())
    base.setColorAt(0, QColor("#2c313b"))
    base.setColorAt(1, QColor("#16191e"))
    painter.setPen(Qt.NoPen)
    painter.setBrush(base)
    painter.drawRoundedRect(tile, radius, radius)

    if lit:
        glow = QConicalGradient(QPointF(s / 2, s / 2), 90)
        for stop, color in ((0.0, "#ff2bd6"), (0.33, "#7a5cff"), (0.66, "#00e0ff"), (1.0, "#ff2bd6")):
            glow.setColorAt(stop, QColor(color))
        ring = QPainterPath()
        ring.addRoundedRect(QRectF(s * 0.17, s * 0.17, s * 0.66, s * 0.66), s * 0.12, s * 0.12)
        painter.setBrush(glow)
        painter.drawPath(ring)
        bloom = QRadialGradient(QPointF(s / 2, s / 2), s * 0.46)
        bloom.setColorAt(0.55, QColor(255, 255, 255, 0))
        bloom.setColorAt(0.75, QColor(160, 120, 255, 70))
        bloom.setColorAt(1.0, QColor(160, 120, 255, 0))
        painter.setBrush(bloom)
        painter.drawRoundedRect(tile, radius, radius)
    else:
        painter.setBrush(QColor("#3a404b"))
        painter.drawRoundedRect(QRectF(s * 0.17, s * 0.17, s * 0.66, s * 0.66), s * 0.12, s * 0.12)

    cap = QRectF(s * 0.23, s * 0.21, s * 0.54, s * 0.54)
    face = QLinearGradient(0, cap.top(), 0, cap.bottom())
    face.setColorAt(0, QColor("#3b414c"))
    face.setColorAt(1, QColor("#262a31"))
    painter.setBrush(face)
    painter.drawRoundedRect(cap, s * 0.09, s * 0.09)
    top = QRectF(s * 0.29, s * 0.25, s * 0.42, s * 0.40)
    face2 = QLinearGradient(0, top.top(), 0, top.bottom())
    face2.setColorAt(0, QColor("#454c58"))
    face2.setColorAt(1, QColor("#323842"))
    painter.setBrush(face2)
    painter.drawRoundedRect(top, s * 0.06, s * 0.06)
    painter.restore()


def app_pixmap(size: int, lit: bool = True) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    paint_app_icon(painter, QRectF(0, 0, size, size), lit)
    painter.end()
    return pixmap


def app_icon(lit: bool = True) -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(app_pixmap(size, lit))
    return icon
