"""Custom controls, painted to match the keyboard and to follow its light."""

from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import (
    QEasingCurve, QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QVariantAnimation, Signal,
)
from PySide6.QtGui import (
    QBrush, QColor, QConicalGradient, QFontMetricsF, QIcon, QLinearGradient, QMouseEvent, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QHBoxLayout, QLabel, QLayout, QLineEdit, QMenu, QSizePolicy,
    QSlider, QStyle, QStyleOptionSlider, QVBoxLayout, QWidget, QWidgetItem,
)

from ..core.color import PALETTES
from . import icons, theme


def label(text: str, role: str = "label", wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    widget.setProperty("role", role)
    widget.setWordWrap(wrap)
    if wrap:
        widget.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
    return widget


def _accent() -> QColor:
    return theme.accent().color


class FocusTracker(QObject):
    """Show focus rings only after keyboard navigation, like :focus-visible."""

    keyboard = False

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        kind = event.type()
        if kind == QEvent.KeyPress and event.key() in (Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_Left, Qt.Key_Right,
                                                        Qt.Key_Up, Qt.Key_Down, Qt.Key_Space):
            FocusTracker.keyboard = True
        elif kind in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            FocusTracker.keyboard = False
        return False


def focus_visible(widget: QWidget) -> bool:
    return widget.hasFocus() and FocusTracker.keyboard


def _focus_ring(painter: QPainter, rect: QRectF, radius: float) -> None:
    pen = QPen(theme.accent().soft(0.9), 1.5)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    painter.drawRoundedRect(rect.adjusted(-2.5, -2.5, 2.5, 2.5), radius + 2, radius + 2)


class _AccentAware:
    def _follow_accent(self) -> None:
        theme.accent().changed.connect(self._accent_changed)

    def _accent_changed(self, *_):
        self.update()


# --- flow layout ------------------------------------------------------------------

class FlowLayout(QLayout):
    """Lays widgets out left to right, wrapping onto new lines."""

    def __init__(self, parent: QWidget | None = None, spacing: int = 8) -> None:
        super().__init__(parent)
        self._items: list = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802 (Qt API)
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientations()

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _arrange(self, rect: QRect, apply: bool) -> int:
        x, y = rect.x(), rect.y()
        line = 0
        for item in self._items:
            hint = item.sizeHint()
            if x + hint.width() > rect.right() + 1 and line > 0:
                x = rect.x()
                y += line + self._spacing
                line = 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._spacing
            line = max(line, hint.height())
        return y + line - rect.y()


# --- toggle -------------------------------------------------------------------------

class Toggle(QAbstractButton, _AccentAware):
    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self._offset = 1.0 if checked else 0.0
        self._animation = QVariantAnimation(self, duration=140, easingCurve=QEasingCurve.OutCubic)
        self._animation.valueChanged.connect(self._set_offset)
        self.toggled.connect(self._animate)
        self._follow_accent()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(40, 22)

    def _set_offset(self, value) -> None:
        self._offset = float(value)
        self.update()

    def _animate(self, checked: bool) -> None:
        self._animation.stop()
        self._animation.setStartValue(self._offset)
        self._animation.setEndValue(1.0 if checked else 0.0)
        self._animation.start()

    def setChecked(self, checked: bool) -> None:  # noqa: N802
        super().setChecked(checked)
        if not self.isVisible():
            self._offset = 1.0 if checked else 0.0

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(1, 1, 38, 20)
        on = QColor(_accent())
        off = QColor(theme.SEAM)
        t = self._offset
        track = QColor.fromRgbF(
            off.redF() + (on.redF() - off.redF()) * t,
            off.greenF() + (on.greenF() - off.greenF()) * t,
            off.blueF() + (on.blueF() - off.blueF()) * t,
        )
        if not self.isEnabled():
            track.setAlphaF(0.4)
        painter.setPen(Qt.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(rect, 10, 10)
        knob_x = rect.left() + 3 + t * 18
        painter.setBrush(QColor(theme.GUNMETAL) if t > 0.5 else QColor(theme.ETCHED))
        painter.drawEllipse(QRectF(knob_x, rect.top() + 3, 14, 14))
        if focus_visible(self):
            _focus_ring(painter, rect, 10)


# --- slider -----------------------------------------------------------------------------

class Slider(QSlider, _AccentAware):
    """A slim slider whose filled part takes the accent colour."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Horizontal, parent)
        self.setMinimumHeight(22)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self._hover = False
        self._follow_accent()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def _value_at(self, x: float) -> int:
        span = max(1.0, self.width() - 16.0)
        fraction = min(1.0, max(0.0, (x - 8.0) / span))
        return round(self.minimum() + fraction * (self.maximum() - self.minimum()))

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.setSliderDown(True)
            self.setValue(self._value_at(event.position().x()))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self.isSliderDown():
            self.setValue(self._value_at(event.position().x()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self.isSliderDown():
            self.setSliderDown(False)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        span = self.maximum() - self.minimum()
        fraction = (self.value() - self.minimum()) / span if span else 0.0
        mid = self.height() / 2
        track = QRectF(8, mid - 2, self.width() - 16, 4)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.SEAM))
        painter.drawRoundedRect(track, 2, 2)
        filled = QRectF(track.left(), track.top(), track.width() * fraction, track.height())
        color = QColor(_accent()) if self.isEnabled() else QColor(theme.FAINT)
        painter.setBrush(color)
        painter.drawRoundedRect(filled, 2, 2)
        x = track.left() + track.width() * fraction
        radius = 8.0 if (self._hover or self.isSliderDown()) else 7.0
        painter.setBrush(QColor(theme.LEGEND) if self.isEnabled() else QColor(theme.ETCHED))
        painter.drawEllipse(QPointF(x, mid), radius, radius)
        if focus_visible(self):
            painter.setPen(QPen(theme.accent().soft(0.9), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QPointF(x, mid), radius + 3, radius + 3)


def format_value(value: float, display: str) -> str:
    if display == "percent":
        return f"{round(value * 100)}%"
    if display == "seconds":
        return f"{value:.0f} s" if value >= 10 else f"{value:.1f} s"
    if display == "units":
        return f"{value:.1f} keys"
    if display == "multiplier":
        return f"{value:.2f}\u00d7"
    if display == "per_second":
        return f"{value:.0f} keys/s"
    if display == "per_minute":
        return f"{value:.0f}/min"
    if abs(value - round(value)) < 1e-6:
        return f"{value:.0f}"
    return f"{value:.2f}"


class SliderRow(QWidget):
    """Label and readout above a slider, for float values."""

    changed = Signal(float)

    def __init__(self, text: str, minimum: float, maximum: float, step: float, value: float,
                 display: str = "percent", help_text: str = "", default: float | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.minimum = minimum
        self.step = step if step > 0 else 0.01
        self.display = display
        self.default = value if default is None else default
        steps = max(1, round((maximum - minimum) / self.step))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title = label(text)
        self.readout = label("", "value")
        self.readout.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        top.addWidget(self.title, 1)
        top.addWidget(self.readout)
        layout.addLayout(top)
        self.slider = Slider()
        self.slider.setRange(0, steps)
        self.slider.setPageStep(max(1, steps // 10))
        self.slider.setAccessibleName(text)
        layout.addWidget(self.slider)
        if help_text:
            self.title.setToolTip(help_text)
            self.slider.setToolTip(help_text)
        self.set_value(value)
        self.slider.valueChanged.connect(self._moved)

    def value(self) -> float:
        return self.minimum + self.slider.value() * self.step

    def set_value(self, value: float) -> None:
        position = round((value - self.minimum) / self.step)
        self.slider.blockSignals(True)
        self.slider.setValue(position)
        self.slider.blockSignals(False)
        self.readout.setText(format_value(self.value(), self.display))

    def _moved(self, _position: int) -> None:
        value = self.value()
        self.readout.setText(format_value(value, self.display))
        self.changed.emit(value)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self.set_value(self.default)
        self.changed.emit(self.value())
        super().mouseDoubleClickEvent(event)


# --- pill buttons and segmented choices -------------------------------------------------

class PillButton(QAbstractButton, _AccentAware):
    """A small keycap-like button; checkable for chips and segments."""

    def __init__(self, text: str = "", glyph: str = "", checkable: bool = True, compact: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText(text)
        self.glyph = glyph
        self.compact = compact
        self.swatch: list[QColor] = []  # a small ripple-like dot in these colours
        self.setCheckable(checkable)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover)
        self._follow_accent()

    def sizeHint(self) -> QSize:  # noqa: N802
        metrics = QFontMetricsF(theme.font(13))
        width = metrics.horizontalAdvance(self.text()) if self.text() else 0
        if self.glyph:
            width += 16 + (6 if self.text() else 0)
        if self.swatch:
            width += 20
        pad = 10 if self.compact else 14
        return QSize(round(width + pad * 2), 30 if not self.compact else 28)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -1.5)
        hover = self.underMouse() and self.isEnabled()
        checked = self.isChecked()
        accent = _accent()
        base = QColor("#323843" if hover and not checked else theme.MILLED)
        # A darker lip under the cap, like a keycap's side wall.
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#1c1f25"))
        painter.drawRoundedRect(rect.translated(0, 1.5), theme.RADIUS_CONTROL, theme.RADIUS_CONTROL)
        painter.setBrush(base)
        if checked:
            tint = QColor(accent)
            tint.setAlphaF(0.18)
            painter.drawRoundedRect(rect, theme.RADIUS_CONTROL, theme.RADIUS_CONTROL)
            painter.setBrush(tint)
        painter.setPen(QPen(accent if checked else QColor(theme.SEAM if not hover else "#48505d"), 1.0))
        painter.drawRoundedRect(rect, theme.RADIUS_CONTROL, theme.RADIUS_CONTROL)
        color = QColor(theme.LEGEND if (checked or hover) else theme.ETCHED)
        if not self.isEnabled():
            color = QColor(theme.FAINT)
        painter.setPen(color)
        content = rect.adjusted(8, 0, -8, 0)
        if self.swatch:
            size = 14.0
            dot = QRectF(content.left() + 2, rect.center().y() - size / 2, size, size)
            gradient = QConicalGradient(dot.center(), 90)
            stops = self.swatch + [self.swatch[0]]
            for i, c in enumerate(stops):
                gradient.setColorAt(i / (len(stops) - 1), c)
            painter.save()
            # A ring in the style's colours, like a ripple seen from above.
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QBrush(gradient), 3.2))
            painter.drawEllipse(dot.adjusted(1.6, 1.6, -1.6, -1.6))
            painter.restore()
            content = content.adjusted(20, 0, 0, 0)
        if self.glyph and self.text():
            painter.setFont(icons.glyph_font(13))
            glyph_rect = QRectF(content.left() + 2, content.top(), 16, content.height())
            painter.drawText(glyph_rect, Qt.AlignCenter, self.glyph)
            painter.setFont(theme.font(13))
            painter.drawText(content.adjusted(24, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        elif self.glyph:
            painter.setFont(icons.glyph_font(13) if self.glyph >= "\ue000" else theme.font(15))
            painter.drawText(content, Qt.AlignCenter, self.glyph)
        else:
            painter.setFont(theme.font(13))
            painter.drawText(content, Qt.AlignCenter, self.text())
        if focus_visible(self):
            _focus_ring(painter, rect, theme.RADIUS_CONTROL)


class Choices(QWidget):
    """Mutually exclusive pill buttons (segments or chips)."""

    changed = Signal(str)

    def __init__(self, options: Sequence[tuple[str, str]], value: str, glyphs: Sequence[str] = (),
                 wrap: bool = True, compact: bool = False, swatches: Sequence[Sequence[str]] = (),
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, PillButton] = {}
        layout: QLayout = FlowLayout(self, spacing=6) if wrap else QHBoxLayout(self)
        if not wrap:
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(6)
        for index, (key, text) in enumerate(options):
            glyph = glyphs[index] if index < len(glyphs) else ""
            button = PillButton("" if glyph else text, glyph, compact=compact)
            if index < len(swatches):
                button.swatch = [QColor(c) for c in swatches[index]]
            if glyph:
                button.setToolTip(text)
                button.setAccessibleName(text)
            self.group.addButton(button)
            self.buttons[key] = button
            layout.addWidget(button)
            button.clicked.connect(lambda _=False, k=key: self.changed.emit(k))
        if not wrap:
            layout.addStretch(1)
        self.set_value(value)

    def set_value(self, value: str) -> None:
        button = self.buttons.get(value)
        if button is not None:
            button.setChecked(True)

    def value(self) -> str:
        for key, button in self.buttons.items():
            if button.isChecked():
                return key
        return ""


# --- colours ----------------------------------------------------------------------------

BASIC_COLORS = (
    "#ffffff", "#ff2a2a", "#ff7a00", "#ffd000", "#7dff1a", "#00ff8c",
    "#00e5ff", "#1f6bff", "#6a3dff", "#b026ff", "#ff2bd6", "#ff4f8b",
)


class _SatValArea(QWidget):
    changed = Signal()

    def __init__(self, popup: "ColorPopup") -> None:
        super().__init__(popup)
        self.popup = popup
        self.setFixedSize(220, 150)
        self.setCursor(Qt.CrossCursor)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(rect, theme.RADIUS_CONTROL, theme.RADIUS_CONTROL)
        painter.setClipPath(path)
        painter.fillRect(rect, QColor.fromHsvF(self.popup.h, 1.0, 1.0))
        white = QLinearGradient(rect.topLeft(), rect.topRight())
        white.setColorAt(0, QColor(255, 255, 255, 255))
        white.setColorAt(1, QColor(255, 255, 255, 0))
        painter.fillRect(rect, white)
        black = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        black.setColorAt(0, QColor(0, 0, 0, 0))
        black.setColorAt(1, QColor(0, 0, 0, 255))
        painter.fillRect(rect, black)
        painter.setClipping(False)
        x = rect.left() + self.popup.s * rect.width()
        y = rect.top() + (1.0 - self.popup.v) * rect.height()
        painter.setPen(QPen(QColor(0, 0, 0, 160), 3))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(QPointF(x, y), 6, 6)
        painter.setPen(QPen(QColor(255, 255, 255), 1.5))
        painter.drawEllipse(QPointF(x, y), 6, 6)

    def _pick(self, pos: QPointF) -> None:
        self.popup.s = min(1.0, max(0.0, pos.x() / self.width()))
        self.popup.v = min(1.0, max(0.0, 1.0 - pos.y() / self.height()))
        self.update()
        self.changed.emit()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._pick(event.position())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if event.buttons() & Qt.LeftButton:
            self._pick(event.position())


class _HueBar(QWidget):
    changed = Signal()

    def __init__(self, popup: "ColorPopup") -> None:
        super().__init__(popup)
        self.popup = popup
        self.setFixedSize(220, 16)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0, 2, 0, -2)
        gradient = QLinearGradient(rect.topLeft(), rect.topRight())
        for i in range(13):
            gradient.setColorAt(i / 12, QColor.fromHsvF((i / 12) % 1.0, 1.0, 1.0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(rect, 6, 6)
        x = rect.left() + self.popup.h * rect.width()
        painter.setPen(QPen(QColor(0, 0, 0, 160), 3))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(x - 3, 0.5, 6, self.height() - 1), 3, 3)
        painter.setPen(QPen(QColor(255, 255, 255), 1.5))
        painter.drawRoundedRect(QRectF(x - 3, 0.5, 6, self.height() - 1), 3, 3)

    def _pick(self, pos: QPointF) -> None:
        self.popup.h = min(0.9999, max(0.0, pos.x() / self.width()))
        self.update()
        self.changed.emit()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._pick(event.position())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if event.buttons() & Qt.LeftButton:
            self._pick(event.position())


class _Swatch(QAbstractButton):
    def __init__(self, color: str, size: int = 18, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.color = color
        self._size = size
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(color)
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor(theme.LEGEND) if self.underMouse() else QColor(0, 0, 0, 90), 1))
        painter.setBrush(QColor(self.color))
        painter.drawRoundedRect(rect, 3, 3)


class ColorPopup(QWidget):
    """A compact HSV colour picker that updates the lights while you drag."""

    changed = Signal(str)
    closed = Signal()

    def __init__(self, color: str, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        qc = QColor(color)
        h, s, v, _ = qc.getHsvF()
        self.h = max(0.0, h) if h >= 0 else 0.0
        self.s = s
        self.v = v
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        self.area = _SatValArea(self)
        self.hue = _HueBar(self)
        layout.addWidget(self.area)
        layout.addWidget(self.hue)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.preview = QLabel()
        self.preview.setFixedSize(30, 30)
        self.hex = QLineEdit()
        self.hex.setMaxLength(7)
        self.hex.setAccessibleName("Colour code")
        row.addWidget(self.preview)
        row.addWidget(self.hex, 1)
        layout.addLayout(row)
        swatches = QHBoxLayout()
        swatches.setSpacing(0)
        for value in BASIC_COLORS:
            swatch = _Swatch(value, 18)
            swatch.clicked.connect(lambda _=False, c=value: self.set_color(c, emit=True))
            swatches.addWidget(swatch)
        layout.addLayout(swatches)
        self.area.changed.connect(self._emit)
        self.hue.changed.connect(self._hue_moved)
        self.hex.textEdited.connect(self._typed)
        self._sync(emit=False)

    def current(self) -> str:
        return QColor.fromHsvF(self.h, self.s, self.v).name()

    def set_color(self, value: str, emit: bool = False) -> None:
        qc = QColor(value)
        if not qc.isValid():
            return
        h, s, v, _ = qc.getHsvF()
        if h >= 0:
            self.h = h
        self.s, self.v = s, v
        self.area.update()
        self.hue.update()
        self._sync(emit)

    def _hue_moved(self) -> None:
        self.area.update()
        self._emit()

    def _emit(self) -> None:
        self._sync(emit=True)

    def _typed(self, text: str) -> None:
        value = text.strip()
        if not value.startswith("#"):
            value = "#" + value
        if len(value) == 7 and QColor(value).isValid():
            qc = QColor(value)
            h, s, v, _ = qc.getHsvF()
            if h >= 0:
                self.h = h
            self.s, self.v = s, v
            self.area.update()
            self.hue.update()
            self._sync(emit=True, keep_text=True)

    def _sync(self, emit: bool, keep_text: bool = False) -> None:
        value = self.current()
        self.preview.setStyleSheet(f"background: {value}; border-radius: 4px; border: 1px solid {theme.SEAM};")
        if not keep_text:
            self.hex.setText(value.upper())
        if emit:
            self.changed.emit(value)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(theme.SEAM), 1))
        painter.setBrush(QColor(theme.MILLED))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), theme.RADIUS_PANEL, theme.RADIUS_PANEL)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.closed.emit()
        super().closeEvent(event)

    def show_below(self, anchor: QWidget) -> None:
        self.adjustSize()
        point = anchor.mapToGlobal(QPoint(0, anchor.height() + 6))
        screen = anchor.screen().availableGeometry()
        x = min(max(screen.left(), point.x()), screen.right() - self.width())
        y = point.y() if point.y() + self.height() < screen.bottom() else anchor.mapToGlobal(QPoint(0, 0)).y() - self.height() - 6
        self.move(x, y)
        self.show()
        self.hex.setFocus()


class ColorButton(QAbstractButton):
    """A colour swatch with its code; opens the picker."""

    changed = Signal(str)

    def __init__(self, color: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.color = color
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover)
        self.clicked.connect(self._open)
        self._popup: ColorPopup | None = None

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(118, 32)

    def set_color(self, color: str) -> None:
        self.color = color
        self.update()

    def _open(self) -> None:
        popup = ColorPopup(self.color, self)
        popup.changed.connect(self._picked)
        popup.show_below(self)
        self._popup = popup

    def _picked(self, value: str) -> None:
        self.color = value
        self.update()
        self.changed.emit(value)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        hover = self.underMouse()
        painter.setPen(QPen(QColor("#48505d" if hover else theme.SEAM), 1))
        painter.setBrush(QColor(theme.MILLED))
        painter.drawRoundedRect(rect, theme.RADIUS_CONTROL, theme.RADIUS_CONTROL)
        swatch = QRectF(rect.left() + 4, rect.top() + 4, rect.height() - 8, rect.height() - 8)
        painter.setPen(QPen(QColor(0, 0, 0, 90), 1))
        painter.setBrush(QColor(self.color))
        painter.drawRoundedRect(swatch, 3, 3)
        painter.setPen(QColor(theme.LEGEND))
        painter.setFont(theme.font(13, theme.DISPLAY_CONDENSED))
        painter.drawText(rect.adjusted(swatch.width() + 12, 0, -6, 0), Qt.AlignVCenter | Qt.AlignLeft, self.color.upper())
        if focus_visible(self):
            _focus_ring(painter, rect, theme.RADIUS_CONTROL)


def palette_pixmap(colors: Sequence[str], width: int = 64, height: int = 14) -> QPixmap:
    ratio = 2.0
    pixmap = QPixmap(round(width * ratio), round(height * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    gradient = QLinearGradient(0, 0, width, 0)
    for i, value in enumerate(colors):
        gradient.setColorAt(i / max(1, len(colors) - 1), QColor(value))
    painter.setPen(Qt.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(QRectF(0, 0, width, height), 3, 3)
    painter.end()
    return pixmap


class PaletteEditor(QWidget):
    """A row of colours to edit, add to or remove, plus preset palettes."""

    changed = Signal(list)
    MAX_COLORS = 8

    def __init__(self, colors: Sequence[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.colors = list(colors)
        self._layout = FlowLayout(self, spacing=6)
        self._rebuild()

    def set_colors(self, colors: Sequence[str]) -> None:
        self.colors = list(colors)
        self._rebuild()

    def _rebuild(self) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for index, value in enumerate(self.colors):
            swatch = _Swatch(value, 30)
            swatch.setToolTip(f"{value.upper()}. Click to change, right-click to remove.")
            swatch.setAccessibleName(f"Colour {index + 1}")
            swatch.setContextMenuPolicy(Qt.CustomContextMenu)
            swatch.clicked.connect(lambda _=False, i=index, w=swatch: self._edit(i, w))
            swatch.customContextMenuRequested.connect(lambda _pos, i=index, w=swatch: self._menu(i, w))
            self._layout.addWidget(swatch)
        if len(self.colors) < self.MAX_COLORS:
            add = PillButton("", icons.ADD, checkable=False, compact=True)
            add.setFixedSize(30, 30)
            add.setToolTip("Add a colour")
            add.setAccessibleName("Add a colour")
            add.clicked.connect(self._add)
            self._layout.addWidget(add)
        presets = PillButton("Presets", checkable=False, compact=True)
        presets.setFixedHeight(30)
        presets.clicked.connect(lambda: self._presets(presets))
        self._layout.addWidget(presets)
        self.updateGeometry()

    def _edit(self, index: int, anchor: QWidget) -> None:
        popup = ColorPopup(self.colors[index], self)

        def picked(value: str, i: int = index) -> None:
            if i < len(self.colors):
                self.colors[i] = value
                if isinstance(anchor, _Swatch):
                    anchor.color = value
                    anchor.update()
                self.changed.emit(list(self.colors))

        popup.changed.connect(picked)
        popup.closed.connect(self._rebuild)
        popup.show_below(anchor)

    def _menu(self, index: int, anchor: QWidget) -> None:
        menu = QMenu(self)
        remove = menu.addAction("Remove colour")
        remove.setEnabled(len(self.colors) > 1)
        if index > 0:
            left = menu.addAction("Move left")
        else:
            left = None
        chosen = menu.exec(anchor.mapToGlobal(QPoint(0, anchor.height())))
        if chosen is remove and len(self.colors) > 1:
            del self.colors[index]
        elif left is not None and chosen is left:
            self.colors[index - 1], self.colors[index] = self.colors[index], self.colors[index - 1]
        else:
            return
        self._rebuild()
        self.changed.emit(list(self.colors))

    def _add(self) -> None:
        last = self.colors[-1] if self.colors else "#ffffff"
        qc = QColor(last)
        h, s, v, _ = qc.getHsvF()
        self.colors.append(QColor.fromHsvF(((h if h >= 0 else 0) + 0.12) % 1.0, max(s, 0.6), max(v, 0.8)).name())
        self._rebuild()
        self.changed.emit(list(self.colors))

    def _presets(self, anchor: QWidget) -> None:
        menu = QMenu(self)
        for name, colors in PALETTES.items():
            action = menu.addAction(QIcon(palette_pixmap(colors)), name)
            action.setData(name)
        menu.setStyleSheet("QMenu::icon { padding-left: 6px; } QMenu { icon-size: 64px; }")
        chosen = menu.exec(anchor.mapToGlobal(QPoint(0, anchor.height())))
        if chosen is not None and chosen.data() in PALETTES:
            self.colors = list(PALETTES[chosen.data()])
            self._rebuild()
            self.changed.emit(list(self.colors))


# --- status ---------------------------------------------------------------------------

class StatusDot(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(10, 10)
        self.color = QColor(theme.FAINT)

    def set_color(self, color: QColor) -> None:
        self.color = QColor(color)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        glow = QColor(self.color)
        glow.setAlphaF(0.25)
        painter.setBrush(glow)
        painter.drawEllipse(QRectF(0, 0, 10, 10))
        painter.setBrush(self.color)
        painter.drawEllipse(QRectF(2, 2, 6, 6))


class Divider(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(1)

    def paintEvent(self, _event) -> None:  # noqa: N802
        QPainter(self).fillRect(self.rect(), QColor(theme.SEAM))


def hbox(*widgets, spacing: int = 8, stretch_last: bool = False) -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    for widget in widgets:
        if widget is None:
            layout.addStretch(1)
        elif isinstance(widget, QLayout):
            layout.addLayout(widget)
        else:
            layout.addWidget(widget)
    if stretch_last:
        layout.addStretch(1)
    return layout


def connect_later(signal, slot: Callable) -> None:
    signal.connect(slot, Qt.QueuedConnection)
