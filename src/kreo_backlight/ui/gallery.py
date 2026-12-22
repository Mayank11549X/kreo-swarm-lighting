"""The effect library: each tile is a small Swarm playing its effect."""

from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QGridLayout, QSizePolicy, QVBoxLayout, QWidget

from ..core.color import RGB
from ..core.layout import KEYS
from ..engine.effects import AMBIENT, Effect
from ..engine.reactions import REACTIONS
from . import theme
from .keyboard_view import MiniKeyboard
from .widgets import Choices, focus_visible, label

THUMB_FPS = 20
TILE_MIN_WIDTH = 92
TILE_HEIGHT = 84
PLATE_HEIGHT = 50


def snapshot(effect_cls: type[Effect], values=None, seconds: float = 2.4) -> list[RGB]:
    effect = effect_cls(values)
    frame = [[0.0, 0.0, 0.0] for _ in KEYS]
    steps = 24
    for i in range(steps):
        effect.render((i + 1) * seconds / steps, seconds / steps, frame)
    return [(min(1.0, max(0.0, r)), min(1.0, max(0.0, g)), min(1.0, max(0.0, b))) for r, g, b in frame]


class EffectTile(QAbstractButton):
    def __init__(self, effect_cls: type[Effect], colors: Sequence[RGB] | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.effect_cls = effect_cls
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover)
        self.setAccessibleName(effect_cls.name)
        self.setToolTip(effect_cls.description)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(TILE_MIN_WIDTH)
        self.setFixedHeight(TILE_HEIGHT)
        self.colors: Sequence[RGB] = colors if colors is not None else snapshot(effect_cls)
        self.live: Sequence[RGB] | None = None
        self.live_level = 1.0
        self._player: Effect | None = None
        self._clock = 0.0
        theme.accent().changed.connect(self.update)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(TILE_MIN_WIDTH, TILE_HEIGHT)

    def refresh_snapshot(self, values) -> None:
        self.colors = snapshot(self.effect_cls, values)
        self._player = None
        self.update()

    def step(self, dt: float, values) -> None:
        """Animate while hovered (the selected tile mirrors the real lights)."""
        if self._player is None:
            self._player = self.effect_cls(values)
            self._clock = 0.0
            self._frame = [[0.0, 0.0, 0.0] for _ in KEYS]
            for i in range(12):  # warm up effects that build over time
                self._clock += 0.1
                self._player.render(self._clock, 0.1, self._frame)
        self._clock += dt
        self._player.render(self._clock, dt, self._frame)
        self.colors = [(min(1.0, max(0.0, r)), min(1.0, max(0.0, g)), min(1.0, max(0.0, b))) for r, g, b in self._frame]
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        hover = self.underMouse()
        selected = self.isChecked()
        accent = theme.accent().color
        painter.setPen(QPen(accent if selected else QColor("#434a56" if hover else theme.SEAM), 1.5 if selected else 1.0))
        painter.setBrush(QColor(theme.MILLED if (hover or selected) else theme.ANODIZED))
        painter.drawRoundedRect(rect, theme.RADIUS_PANEL, theme.RADIUS_PANEL)
        plate = QRectF(rect.left() + 6, rect.top() + 6, rect.width() - 12, PLATE_HEIGHT)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#121418"))
        painter.drawRoundedRect(plate, 5, 5)
        colors = self.live if (selected and self.live is not None) else self.colors
        level = self.live_level if (selected and self.live is not None) else 1.0
        MiniKeyboard.paint(painter, plate.adjusted(4, 4, -4, -4), colors, level)
        painter.setPen(QColor(theme.LEGEND if (selected or hover) else theme.ETCHED))
        painter.setFont(theme.font(12.5, theme.DISPLAY_BOLD if selected else theme.DISPLAY))
        painter.drawText(QRectF(rect.left() + 8, plate.bottom() + 2, rect.width() - 16, rect.bottom() - plate.bottom() - 3),
                         Qt.AlignLeft | Qt.AlignVCenter, self.effect_cls.name)
        if focus_visible(self):
            painter.setPen(QPen(theme.accent().soft(0.9), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(rect.adjusted(-0.5, -0.5, 0.5, 0.5), theme.RADIUS_PANEL + 1, theme.RADIUS_PANEL + 1)


class EffectGallery(QWidget):
    selected = Signal(str)

    def __init__(self, values_for, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.values_for = values_for  # effect id -> saved settings, for thumbnails
        self.tiles: dict[str, EffectTile] = {}
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(8)
        for cls in AMBIENT:
            tile = EffectTile(cls, snapshot(cls, values_for(cls.id)))
            self.tiles[cls.id] = tile
            self.group.addButton(tile)
            tile.clicked.connect(lambda _=False, effect_id=cls.id: self.selected.emit(effect_id))
        self._columns = 0
        self._relayout(2)
        self._timer = QTimer(self)
        self._timer.setInterval(1000 // THUMB_FPS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_current(self, effect_id: str) -> None:
        tile = self.tiles.get(effect_id)
        if tile is not None:
            tile.setChecked(True)

    def set_live(self, colors: Sequence[RGB], level: float) -> None:
        for tile in self.tiles.values():
            if tile.isChecked():
                tile.live = colors
                tile.live_level = max(level, 0.35)
                tile.update()
            elif tile.live is not None:
                tile.live = None

    def refresh(self, effect_id: str) -> None:
        tile = self.tiles.get(effect_id)
        if tile is not None:
            tile.refresh_snapshot(self.values_for(effect_id))

    def _tick(self) -> None:
        if not self.isVisible():
            return
        for effect_id, tile in self.tiles.items():
            if tile.underMouse() and not tile.isChecked():
                tile.step(1.0 / THUMB_FPS, self.values_for(effect_id))

    def resizeEvent(self, event) -> None:  # noqa: N802
        columns = max(1, min(6, (self.width() + 8) // (TILE_MIN_WIDTH + 8)))
        if columns != self._columns:
            self._relayout(columns)
        super().resizeEvent(event)

    def _relayout(self, columns: int) -> None:
        self._columns = columns
        for tile in self.tiles.values():
            self.grid.removeWidget(tile)
        for index, tile in enumerate(self.tiles.values()):
            self.grid.addWidget(tile, index // columns, index % columns)
        for column in range(6):
            self.grid.setColumnStretch(column, 1 if column < columns else 0)


class ReactionPicker(QWidget):
    selected = Signal(str)

    def __init__(self, current: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.choices = Choices([(cls.id, cls.name) for cls in REACTIONS], current)
        for cls in REACTIONS:
            self.choices.buttons[cls.id].setToolTip(cls.description)
        self.choices.changed.connect(self.selected.emit)
        layout.addWidget(self.choices)

    def set_current(self, reaction_id: str) -> None:
        self.choices.set_value(reaction_id)
