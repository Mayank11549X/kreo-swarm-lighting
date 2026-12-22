"""A live, lit rendering of the Swarm. The knob is the brightness dial."""

from __future__ import annotations

import math
from typing import Sequence

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QConicalGradient, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from ..core.color import RGB
from ..core.layout import BOARD_HEIGHT, BOARD_WIDTH, KEYS, KNOB_CENTER, KNOB_DIAMETER, Key
from . import theme

MARGIN = 0.42       # bezel around the keys, in key units
GAP = 0.055         # half the gap between neighbouring caps
GLOW_RES = 4        # low-resolution light map, pixels per key unit
TOTAL_W = BOARD_WIDTH + MARGIN * 2
TOTAL_H = BOARD_HEIGHT + MARGIN * 2

UNLIT = (0.29, 0.31, 0.35)
LIFT = 0.62  # LEDs read brighter than the same values on a screen; lift the preview to match


def lit_colors(colors: Sequence[RGB], level: float) -> list[RGB]:
    """Light as the eye sees it on the keys: brightness applied, then lifted."""
    out = []
    for r, g, b in colors:
        r *= level
        g *= level
        b *= level
        out.append((r ** LIFT if r > 0 else 0.0, g ** LIFT if g > 0 else 0.0, b ** LIFT if b > 0 else 0.0))
    return out


class KeyboardView(QWidget):
    keyClicked = Signal(str)
    keyHovered = Signal(str)
    brightnessChanged = Signal(float)
    knobClicked = Signal()

    def __init__(self, parent: QWidget | None = None, spill: bool = True) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(560, 230)
        self.spill = spill
        self.colors: Sequence[RGB] = [(0.0, 0.0, 0.0)] * len(KEYS)
        self.level = 0.0
        self.brightness = 0.8
        self.lights_on = True
        self.labels: dict[str, str] = {}
        self.pressed: set[str] = set()
        self.tested: set[str] = set()
        self.marked: dict[str, QColor] = {}
        self.mode = "normal"  # normal | paint | tester | identify
        self.brush: QColor | None = None
        self.hover_id = ""
        self._hover_knob = False
        self._drag: tuple[float, float] | None = None
        self._dragged = False
        self._unit = 0.0
        self._origin = QPointF()
        self._key_rects: list[QRectF] = []
        self._knob = QRectF()
        self._chassis = QRectF()
        self._plate: QPixmap | None = None
        self._caps: QPixmap | None = None
        self._mask: QImage | None = None
        self._legend_layer: QImage | None = None
        self._glow = QImage(math.ceil(TOTAL_W * GLOW_RES), math.ceil(TOTAL_H * GLOW_RES), QImage.Format_ARGB32_Premultiplied)
        self._built_for: tuple[int, int, float] | None = None

    # --- data in ------------------------------------------------------------
    def set_frame(self, colors: Sequence[RGB], level: float) -> None:
        self.colors = colors
        self.level = level
        self.update()

    def set_labels(self, labels: dict[str, str]) -> None:
        self.labels = dict(labels)
        self._built_for = None
        self.update()

    def set_brightness(self, value: float, lights_on: bool) -> None:
        self.brightness = value
        self.lights_on = lights_on
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(1040, 430)

    # --- geometry -------------------------------------------------------------
    def _layout(self) -> None:
        ratio = self.devicePixelRatioF()
        key = (self.width(), self.height(), ratio)
        if self._built_for == key:
            return
        pad_x = 14.0
        pad_y = 10.0
        unit = min((self.width() - pad_x * 2) / TOTAL_W, (self.height() - pad_y * 2) / TOTAL_H)
        unit = max(unit, 8.0)
        self._unit = unit
        width = TOTAL_W * unit
        height = TOTAL_H * unit
        self._origin = QPointF((self.width() - width) / 2, (self.height() - height) / 2)
        self._chassis = QRectF(self._origin.x(), self._origin.y(), width, height)
        self._key_rects = [self._rect_for(k) for k in KEYS]
        cx, cy = KNOB_CENTER
        r = KNOB_DIAMETER / 2
        self._knob = QRectF(self._to_px(cx - r, cy - r), self._to_px(cx + r, cy + r))
        self._build_static(ratio)
        self._built_for = key

    def _to_px(self, x: float, y: float) -> QPointF:
        return QPointF(self._origin.x() + (x + MARGIN) * self._unit, self._origin.y() + (y + MARGIN) * self._unit)

    def _rect_for(self, key: Key) -> QRectF:
        top_left = self._to_px(key.x + GAP, key.y + GAP)
        bottom_right = self._to_px(key.x + key.w - GAP, key.y + key.h - GAP)
        return QRectF(top_left, bottom_right)

    def _new_pixmap(self, ratio: float) -> QPixmap:
        pixmap = QPixmap(max(1, round(self.width() * ratio)), max(1, round(self.height() * ratio)))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.transparent)
        return pixmap

    def _build_static(self, ratio: float) -> None:
        u = self._unit
        # Chassis and the plate the caps sit on.
        plate = self._new_pixmap(ratio)
        p = QPainter(plate)
        p.setRenderHint(QPainter.Antialiasing)
        chassis = self._chassis
        radius = 0.34 * u
        shadow = QRadialGradient(chassis.center() + QPointF(0, 0.5 * u), chassis.width() * 0.55)
        p.setPen(Qt.NoPen)
        body = QLinearGradient(chassis.topLeft(), chassis.bottomLeft())
        body.setColorAt(0.0, QColor("#30353f"))
        body.setColorAt(0.06, QColor("#262a32"))
        body.setColorAt(1.0, QColor("#1b1e24"))
        p.setBrush(body)
        p.drawRoundedRect(chassis, radius, radius)
        p.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(chassis.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        inset = QRectF(self._to_px(-0.1, -0.1), self._to_px(BOARD_WIDTH + 0.1, BOARD_HEIGHT + 0.1))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#121418"))
        p.drawRoundedRect(inset, 0.14 * u, 0.14 * u)
        del shadow
        p.end()
        self._plate = plate

        # Keycaps: a darker skirt and a lighter, smaller top face.
        caps = self._new_pixmap(ratio)
        p = QPainter(caps)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        for rect in self._key_rects:
            r = 0.11 * u
            # The skirt is slightly translucent, so light from under the cap
            # shows around its edges the way it does on the real keyboard.
            skirt = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            skirt.setColorAt(0.0, QColor(44, 48, 56, 215))
            skirt.setColorAt(1.0, QColor(29, 32, 38, 200))
            p.setBrush(skirt)
            p.drawRoundedRect(rect, r, r)
            top = rect.adjusted(0.085 * u, 0.05 * u, -0.085 * u, -0.15 * u)
            face = QLinearGradient(top.topLeft(), top.bottomLeft())
            face.setColorAt(0.0, QColor("#353a44"))
            face.setColorAt(1.0, QColor("#2a2e36"))
            p.setBrush(face)
            p.drawRoundedRect(top, 0.08 * u, 0.08 * u)
        p.end()
        self._caps = caps

        # Legends as an alpha mask, tinted every frame by each key's light.
        size = caps.size()
        mask = QImage(size, QImage.Format_ARGB32_Premultiplied)
        mask.setDevicePixelRatio(ratio)
        mask.fill(Qt.transparent)
        p = QPainter(mask)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setPen(QColor(255, 255, 255))
        for key, rect in zip(KEYS, self._key_rects):
            text = self.labels.get(key.id, key.label)
            if not text:
                continue
            face = rect.adjusted(0.085 * u, 0.05 * u, -0.085 * u, -0.15 * u)
            symbol = len(text) == 1 and not text.isalnum()
            if symbol:
                size_px = 0.30 * u
            elif len(text) <= 2:
                size_px = 0.25 * u
            elif len(text) <= 4:
                size_px = 0.205 * u
            else:
                size_px = 0.185 * u
            p.setFont(theme.font(size_px, theme.DISPLAY if symbol else theme.DISPLAY_BOLD))
            p.drawText(face, Qt.AlignCenter, text)
        p.end()
        self._mask = mask
        self._legend_layer = QImage(size, QImage.Format_ARGB32_Premultiplied)
        self._legend_layer.setDevicePixelRatio(ratio)

    # --- painting ------------------------------------------------------------------
    def paintEvent(self, _event) -> None:  # noqa: N802
        self._layout()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        level = self.level
        u = self._unit
        lit = lit_colors(self.colors, level) if level > 0.003 else None

        if self.spill and lit is not None:
            self._paint_spill(painter, lit)
        painter.drawPixmap(0, 0, self._plate)

        # Light map: one block per key, smoothly scaled up into a bloom
        # that shows between the caps.
        if lit is not None:
            glow = self._glow
            glow.fill(Qt.transparent)
            gp = QPainter(glow)
            for key, (r, g, b) in zip(KEYS, lit):
                gp.fillRect(QRectF((key.x + MARGIN + 0.05) * GLOW_RES, (key.y + MARGIN + 0.05) * GLOW_RES,
                                   (key.w - 0.1) * GLOW_RES, (key.h - 0.1) * GLOW_RES),
                            QColor(int(r * 255), int(g * 255), int(b * 255)))
            gp.end()
            painter.save()
            painter.setCompositionMode(QPainter.CompositionMode_Plus)
            painter.drawImage(self._chassis, glow, QRectF(0, 0, TOTAL_W * GLOW_RES, TOTAL_H * GLOW_RES))
            painter.restore()

        painter.drawPixmap(0, 0, self._caps)

        if lit is not None:
            # Light leaking through the edges of the caps.
            painter.save()
            painter.setCompositionMode(QPainter.CompositionMode_Plus)
            k = 255.0 * 0.075
            for rect, (r, g, b) in zip(self._key_rects, lit):
                if r + g + b < 0.03:
                    continue
                painter.fillRect(rect.adjusted(0.06 * u, 0.04 * u, -0.06 * u, -0.12 * u),
                                 QColor(int(r * k), int(g * k), int(b * k)))
            painter.restore()

        self._paint_legends(painter, lit)
        self._paint_knob(painter)
        self._paint_overlays(painter)

    def _paint_spill(self, painter: QPainter, lit: Sequence[RGB]) -> None:
        chassis = self._chassis
        thirds = [[0.0, 0.0, 0.0, 0] for _ in range(3)]
        for key, (r, g, b) in zip(KEYS, lit):
            zone = min(2, int(key.cx / BOARD_WIDTH * 3))
            t = thirds[zone]
            t[0] += r
            t[1] += g
            t[2] += b
            t[3] += 1
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setCompositionMode(QPainter.CompositionMode_Plus)
        for zone, (r, g, b, count) in enumerate(thirds):
            if not count:
                continue
            r, g, b = r / count, g / count, b / count
            center = QPointF(chassis.left() + chassis.width() * (zone * 2 + 1) / 6, chassis.center().y() + chassis.height() * 0.08)
            radius = chassis.width() * 0.42
            # A circle squashed by the painter, so the light fades to nothing
            # right at the edge of the ellipse instead of being cut off, and
            # never reaches past the widget (which would leave a hard line).
            squash = min(0.62, center.y() / radius, (self.height() - center.y()) / radius)
            gradient = QRadialGradient(QPointF(0, 0), radius)
            k = 255 * 0.28
            gradient.setColorAt(0.0, QColor(int(r * k), int(g * k), int(b * k)))
            gradient.setColorAt(0.55, QColor(int(r * k * 0.35), int(g * k * 0.35), int(b * k * 0.35)))
            gradient.setColorAt(1.0, QColor(0, 0, 0))
            painter.save()
            painter.translate(center)
            painter.scale(1.0, max(0.05, squash))
            painter.setBrush(gradient)
            painter.drawEllipse(QPointF(0, 0), radius, radius)
            painter.restore()
        painter.restore()

    def _paint_legends(self, painter: QPainter, lit: Sequence[RGB] | None) -> None:
        layer = self._legend_layer
        if layer is None or self._mask is None:
            return
        layer.fill(Qt.transparent)
        lp = QPainter(layer)
        ur, ug, ub = UNLIT
        for index, rect in enumerate(self._key_rects):
            if lit is None:
                lp.fillRect(rect, QColor.fromRgbF(ur, ug, ub))
                continue
            r, g, b = lit[index]
            peak = max(r, g, b)
            m = min(1.0, peak * 1.45)
            if peak > 0.0:
                # Full-strength hue, whitened a little: legends are where the
                # light is most concentrated.
                hr, hg, hb = r / peak, g / peak, b / peak
                hr, hg, hb = hr + (1 - hr) * 0.3, hg + (1 - hg) * 0.3, hb + (1 - hb) * 0.3
            else:
                hr = hg = hb = 1.0
            lp.fillRect(rect, QColor.fromRgbF(ur + (hr - ur) * m, ug + (hg - ug) * m, ub + (hb - ub) * m))
        lp.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        lp.drawImage(0, 0, self._mask)
        lp.end()
        painter.drawImage(0, 0, layer)

    def _paint_knob(self, painter: QPainter) -> None:
        rect = self._knob
        if rect.isEmpty():
            return
        u = self._unit
        center = rect.center()
        radius = rect.width() / 2
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 120))
        painter.drawEllipse(center + QPointF(0, 0.04 * u), radius * 1.02, radius * 1.02)
        knurl = QConicalGradient(center, 0)
        for i in range(25):
            knurl.setColorAt(i / 24, QColor("#4b525d") if i % 2 else QColor("#2b3038"))
        painter.setBrush(knurl)
        painter.drawEllipse(center, radius, radius)
        face = QRadialGradient(center - QPointF(0.12 * u, 0.14 * u), radius * 1.1)
        face.setColorAt(0.0, QColor("#4a505b"))
        face.setColorAt(1.0, QColor("#262a31"))
        painter.setBrush(face)
        painter.drawEllipse(center, radius * 0.8, radius * 0.8)
        on = self.lights_on
        accent = theme.accent().color if on else QColor(theme.FAINT)
        ring = radius * 0.62
        start = 225.0
        span = -270.0 * (self.brightness if on else 0.0)
        pen = QPen(QColor(255, 255, 255, 28), max(1.5, 0.05 * u), Qt.SolidLine, Qt.RoundCap)
        painter.setPen(pen)
        arc_rect = QRectF(center.x() - ring, center.y() - ring, ring * 2, ring * 2)
        painter.drawArc(arc_rect, int(start * 16), int(-270 * 16))
        if on and self.brightness > 0:
            pen.setColor(accent)
            painter.setPen(pen)
            painter.drawArc(arc_rect, int(start * 16), int(span * 16))
        angle = math.radians(start + span)
        tip = center + QPointF(math.cos(angle) * ring * 0.62, -math.sin(angle) * ring * 0.62)
        painter.setPen(QPen(QColor(theme.LEGEND) if on else QColor(theme.ETCHED), max(1.5, 0.045 * u), Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(center, tip)
        if self._hover_knob or self._drag is not None:
            painter.setPen(QPen(theme.accent().soft(0.6), 1.2))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(center, radius + 2.5, radius + 2.5)
        painter.restore()

    def _paint_overlays(self, painter: QPainter) -> None:
        u = self._unit
        painter.save()
        painter.setBrush(Qt.NoBrush)
        for key, rect in zip(KEYS, self._key_rects):
            if key.id in self.marked:
                painter.setPen(QPen(self.marked[key.id], max(1.5, 0.04 * u)))
                painter.drawRoundedRect(rect.adjusted(-1, -1, 1, 1), 0.12 * u, 0.12 * u)
            if key.id in self.pressed:
                painter.setPen(QPen(QColor(theme.LEGEND), max(2.0, 0.05 * u)))
                painter.drawRoundedRect(rect.adjusted(-1.5, -1.5, 1.5, 1.5), 0.13 * u, 0.13 * u)
            elif key.id in self.tested:
                painter.setPen(Qt.NoPen)
                painter.setBrush(theme.accent().soft(0.95))
                painter.drawRoundedRect(QRectF(rect.center().x() - 0.12 * u, rect.bottom() - 0.11 * u, 0.24 * u, 0.04 * u), 1, 1)
                painter.setBrush(Qt.NoBrush)
        if self.hover_id and self.mode in ("paint", "identify", "tester"):
            index = next((i for i, k in enumerate(KEYS) if k.id == self.hover_id), -1)
            if index >= 0:
                rect = self._key_rects[index]
                color = self.brush if (self.mode == "paint" and self.brush is not None) else theme.accent().color
                painter.setPen(QPen(color, max(1.5, 0.045 * u), Qt.DashLine if self.mode == "identify" else Qt.SolidLine))
                painter.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), 0.14 * u, 0.14 * u)
        painter.restore()

    # --- interaction -------------------------------------------------------------
    def key_at(self, point: QPointF) -> str:
        for key, rect in zip(KEYS, self._key_rects):
            if rect.contains(point):
                return key.id
        return ""

    def _on_knob(self, point: QPointF) -> bool:
        if self._knob.isEmpty():
            return False
        c = self._knob.center()
        return math.hypot(point.x() - c.x(), point.y() - c.y()) <= self._knob.width() / 2 + 3

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        point = event.position()
        if self._drag is not None:
            start_y, start_value = self._drag
            dy = start_y - point.y()
            if abs(dy) > 2:
                self._dragged = True
            value = min(1.0, max(0.0, start_value + dy / 160.0))
            self.brightnessChanged.emit(round(value, 3))
            return
        on_knob = self._on_knob(point)
        if on_knob != self._hover_knob:
            self._hover_knob = on_knob
            self.update()
        hovered = "" if on_knob else self.key_at(point)
        if hovered != self.hover_id:
            self.hover_id = hovered
            self.keyHovered.emit(hovered)
            self.update()
        if on_knob:
            self.setCursor(Qt.SizeVerCursor)
        elif hovered and self.mode in ("paint", "identify", "normal"):
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.unsetCursor()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover_knob = False
        if self.hover_id:
            self.hover_id = ""
            self.keyHovered.emit("")
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton:
            return
        point = event.position()
        if self._on_knob(point):
            self._drag = (point.y(), self.brightness if self.lights_on else 0.0)
            self._dragged = False
            self.update()
            return
        key_id = self.key_at(point)
        if key_id:
            self.keyClicked.emit(key_id)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag is not None:
            self._drag = None
            if not self._dragged:
                self.knobClicked.emit()
            self.update()

    def wheelEvent(self, event) -> None:  # noqa: N802
        if not self._on_knob(event.position()):
            event.ignore()
            return
        steps = event.angleDelta().y() / 120.0
        base = self.brightness if self.lights_on else 0.0
        self.brightnessChanged.emit(round(min(1.0, max(0.0, base + steps * 0.05)), 3))
        event.accept()

    def event(self, event) -> bool:
        if event.type() == event.Type.ToolTip:
            point = QPointF(event.pos())
            if self._on_knob(point):
                state = f"{round(self.brightness * 100)}%" if self.lights_on else "off"
                QToolTip.showText(event.globalPos(), f"Brightness {state}. Drag up or down, or scroll, to change it. "
                                  "Click to turn the lights on or off.", self)
                return True
            QToolTip.hideText()
            event.ignore()
            return True
        return super().event(event)


class MiniKeyboard:
    """Flat, legend-free keyboard for effect thumbnails."""

    @staticmethod
    def paint(painter: QPainter, rect: QRectF, colors: Sequence[RGB], level: float = 1.0) -> None:
        unit = min(rect.width() / (BOARD_WIDTH + 0.5), rect.height() / (BOARD_HEIGHT + 0.5))
        ox = rect.left() + (rect.width() - BOARD_WIDTH * unit) / 2
        oy = rect.top() + (rect.height() - BOARD_HEIGHT * unit) / 2
        painter.setPen(Qt.NoPen)
        radius = max(1.0, unit * 0.16)
        base = QColor("#272b33")
        for key, (r, g, b) in zip(KEYS, lit_colors(colors, level)):
            key_rect = QRectF(ox + (key.x + 0.06) * unit, oy + (key.y + 0.06) * unit,
                              (key.w - 0.12) * unit, (key.h - 0.12) * unit)
            if r + g + b > 0.03:
                painter.setBrush(QColor.fromRgbF(min(1.0, 0.12 + r * 0.9), min(1.0, 0.13 + g * 0.9), min(1.0, 0.15 + b * 0.9)))
            else:
                painter.setBrush(base)
            painter.drawRoundedRect(key_rect, radius, radius)


def path_for_rounded(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path
