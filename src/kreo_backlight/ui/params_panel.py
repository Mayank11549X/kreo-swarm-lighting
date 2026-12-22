"""Controls for an effect's or reaction's settings, built from its Param list."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from ..engine.params import Param
from .widgets import Choices, ColorButton, PaletteEditor, SliderRow, Toggle, label

SHORT_CHOICES = 3


class ParamsForm(QWidget):
    changed = Signal(str, object)  # key, value
    clearRequested = Signal()

    def __init__(self, params: Sequence[Param], values: Mapping[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.params = list(params)
        self.values = dict(values)
        self.rows: dict[str, QWidget] = {}
        self.editors: dict[str, QWidget] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        for param in self.params:
            row = self._build(param)
            self.rows[param.key] = row
            layout.addWidget(row)
        self._update_visibility()

    def _emit(self, key: str, value: Any) -> None:
        self.values[key] = value
        self.changed.emit(key, value)
        if any(p.show_if and p.show_if[0] == key for p in self.params):
            self._update_visibility()

    def _update_visibility(self) -> None:
        for param in self.params:
            self.rows[param.key].setVisible(param.is_visible(self.values))

    def _build(self, param: Param) -> QWidget:
        row = QWidget()
        value = self.values.get(param.key, param.default)
        if param.kind == "slider":
            layout = QVBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            editor = SliderRow(param.label, param.minimum, param.maximum, param.step, float(value),
                               param.display, param.help, default=float(param.default))
            editor.changed.connect(lambda v, k=param.key: self._emit(k, v))
            layout.addWidget(editor)
        elif param.kind == "color":
            layout = QVBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(4)
            line = QHBoxLayout()
            editor = ColorButton(str(value))
            editor.setAccessibleName(param.label)
            editor.changed.connect(lambda v, k=param.key: self._emit(k, v))
            line.addWidget(label(param.label), 1)
            line.addWidget(editor)
            layout.addLayout(line)
        elif param.kind == "palette":
            layout = QVBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(8)
            editor = PaletteEditor(list(value))
            editor.changed.connect(lambda v, k=param.key: self._emit(k, v))
            layout.addWidget(label(param.label))
            layout.addWidget(editor)
        elif param.kind == "choice":
            layout = QVBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(8)
            editor = Choices(param.choices, str(value), glyphs=param.icons, compact=bool(param.icons),
                             swatches=param.swatches)
            editor.changed.connect(lambda v, k=param.key: self._emit(k, v))
            layout.addWidget(label(param.label))
            layout.addWidget(editor)
        elif param.kind == "toggle":
            layout = QVBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(4)
            line = QHBoxLayout()
            editor = Toggle(bool(value))
            editor.setAccessibleName(param.label)
            editor.toggled.connect(lambda v, k=param.key: self._emit(k, bool(v)))
            line.addWidget(label(param.label, wrap=True), 1)
            line.addWidget(editor, 0, Qt.AlignRight | Qt.AlignVCenter)
            layout.addLayout(line)
        elif param.kind == "keycolors":
            layout = QVBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(8)
            layout.addWidget(label(
                "Click keys on the keyboard above to paint them with the brush colour. "
                "Click a painted key again with the same colour to clear it.", "help", wrap=True))
            count = len(dict(value))
            editor = QPushButton("Clear all painted keys")
            editor.setEnabled(count > 0)
            editor.clicked.connect(self.clearRequested.emit)
            line = QHBoxLayout()
            line.addWidget(editor)
            line.addStretch(1)
            layout.addLayout(line)
        else:
            editor = label(param.label)
            QVBoxLayout(row).addWidget(editor)
        if param.help and param.kind in ("color", "palette", "choice", "toggle"):
            layout.addWidget(label(param.help, "help", wrap=True))
        self.editors[param.key] = editor
        return row

    def set_painted_count(self, count: int) -> None:
        editor = self.editors.get("keys")
        if isinstance(editor, QPushButton):
            editor.setEnabled(count > 0)
