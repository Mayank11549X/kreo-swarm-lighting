"""The main window: header, pages, and the timer that feeds the previews."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton, QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMenu, QMessageBox, QPushButton,
    QStackedWidget, QVBoxLayout, QWidget,
)

from .. import winutil
from ..device.connector import Status
from . import icons, theme
from .pages import KeyboardPage, LightingPage, SettingsPage
from .widgets import StatusDot, focus_visible, label

FRAME_MS = 33


class TabButton(QAbstractButton):
    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover)
        theme.accent().changed.connect(self.update)

    def sizeHint(self) -> QSize:  # noqa: N802
        width = self.fontMetrics().horizontalAdvance(self.text())
        return QSize(width + 28, 52)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        checked = self.isChecked()
        hover = self.underMouse()
        painter.setFont(theme.font(14, theme.DISPLAY_BOLD if checked else theme.DISPLAY))
        painter.setPen(QColor(theme.LEGEND if (checked or hover) else theme.ETCHED))
        painter.drawText(self.rect(), Qt.AlignCenter, self.text())
        if checked:
            width = self.fontMetrics().horizontalAdvance(self.text()) + 4
            bar = QRectF((self.width() - width) / 2, self.height() - 3, width, 3)
            painter.setPen(Qt.NoPen)
            painter.setBrush(theme.accent().color)
            painter.drawRoundedRect(bar, 1.5, 1.5)
        if focus_visible(self):
            painter.setPen(QPen(theme.accent().soft(0.9), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(3, 10, -3, -10), 4, 4)


class Banner(QWidget):
    """A one-line warning under the header."""

    def __init__(self) -> None:
        super().__init__()
        self.setAttribute(Qt.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 8, 10, 8)
        self.text = label("", "help", wrap=True)
        self.text.setStyleSheet(f"color: {theme.LEGEND};")
        dismiss = QPushButton("Dismiss")
        dismiss.setProperty("flat", True)
        dismiss.clicked.connect(self._dismiss)
        layout.addWidget(self.text, 1)
        layout.addWidget(dismiss)
        self.dismissed: set[str] = set()
        self.current = ""
        self.hide()

    def show_message(self, key: str, text: str) -> None:
        if not text or key in self.dismissed:
            self.current = ""
            self.hide()
            return
        self.current = key
        self.text.setText(text)
        self.show()

    def _dismiss(self) -> None:
        if self.current:
            self.dismissed.add(self.current)
        self.hide()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(24, 0, -24, 0)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(232, 163, 61, 28))
        painter.drawRoundedRect(rect, 6, 6)
        painter.setBrush(QColor(theme.AMBER))
        painter.drawRoundedRect(QRectF(rect.left(), rect.top(), 3, rect.height()), 1.5, 1.5)

    def resizeEvent(self, event) -> None:  # noqa: N802
        self.layout().setContentsMargins(40, 8, 34, 8)
        super().resizeEvent(event)


class MainWindow(QMainWindow):
    quitRequested = Signal()

    def __init__(self, controller) -> None:
        super().__init__()
        self.c = controller
        self.setWindowTitle("Kreo Swarm Lighting")
        self.setWindowIcon(icons.app_icon())
        self.setMinimumSize(1080, 700)
        self.resize(1280, 860)
        self.tray_available = False
        self._hint_shown = bool(controller.settings.get("app", "tray_hint_shown", False))
        self._dark_bar = False

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        column = QVBoxLayout(root)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)

        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(24, 0, 20, 0)
        header_layout.setSpacing(6)
        name = QLabel("Swarm Lighting")
        name.setFont(theme.font(17, theme.DISPLAY_BOLD))
        header_layout.addWidget(name)
        header_layout.addSpacing(26)
        self.tabs: list[TabButton] = []
        for index, text in enumerate(("Lighting", "Keyboard", "Settings")):
            tab = TabButton(text)
            tab.clicked.connect(lambda _=False, i=index: self.show_page(i))
            header_layout.addWidget(tab)
            self.tabs.append(tab)
        header_layout.addStretch(1)
        self.profile_button = QPushButton()
        self.profile_button.setProperty("flat", True)
        self.profile_button.setToolTip("Profiles keep a whole lighting setup: effect, reaction and brightness")
        self.profile_button.clicked.connect(self._profile_menu)
        header_layout.addWidget(self.profile_button)
        header_layout.addSpacing(14)
        self.status_dot = StatusDot()
        self.status_text = label("", "value")
        header_layout.addWidget(self.status_dot)
        header_layout.addWidget(self.status_text)
        header.setFixedHeight(56)
        column.addWidget(header)

        self.banner = Banner()
        column.addWidget(self.banner)

        self.stack = QStackedWidget()
        self.lighting = LightingPage(controller)
        self.keyboard = KeyboardPage(controller)
        self.settings_page = SettingsPage(controller)
        for page in (self.lighting, self.keyboard, self.settings_page):
            self.stack.addWidget(page)
        column.addWidget(self.stack, 1)

        for index in range(3):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index + 1}"), self)
            shortcut.activated.connect(lambda i=index: self.show_page(i))

        controller.statusChanged.connect(self._status)
        controller.profilesChanged.connect(self._sync_profile)
        controller.stateChanged.connect(self._sync_profile)
        self._status(controller.status)
        self._sync_profile()
        self.show_page(0)

        self._frames = 0
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)

    # --- pages --------------------------------------------------------------------
    def show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, tab in enumerate(self.tabs):
            tab.setChecked(i == index)

    def _tick(self) -> None:
        engine = self.c.engine
        colors = engine.preview
        level = engine.preview_level
        page = self.stack.currentWidget()
        if hasattr(page, "push_frame"):
            page.push_frame(colors, level)
        self._frames += 1
        if self._frames % 12 == 0:
            theme.accent().follow(colors, level)

    # --- header -------------------------------------------------------------------
    def _status(self, status: Status) -> None:
        colors = {
            "connected": theme.accent().color,
            "asleep": QColor(theme.AMBER),
            "blocked": QColor(theme.AMBER),
            "bluetooth": QColor(theme.AMBER),
            "error": QColor(theme.FAULT),
        }
        self.status_dot.set_color(colors.get(status.state, QColor(theme.FAINT)))
        short = {
            "usb": "USB cable", "wireless": "2.4 GHz", "bluetooth": "Bluetooth",
        }.get(status.kind, "") if status.connected else {
            "asleep": "Keyboard asleep", "blocked": "Keyboard busy", "paused": "Paused",
            "bluetooth": "Bluetooth: no lighting",
            "error": "Connection problem",
        }.get(status.state, "Not connected")
        self.status_text.setText(short)
        tip = status.title + (f"\n{status.detail}" if status.detail else "")
        self.status_text.setToolTip(tip)
        self.status_dot.setToolTip(tip)
        if status.conflicts:
            names = " and ".join(status.conflicts)
            self.banner.show_message(
                "conflict:" + names,
                f"{names} is running. If it also controls this keyboard's lighting, the two apps will "
                "fight over the keys and they'll flicker. Close it, or turn off its control of the Kreo Swarm.",
            )
        elif status.state in ("blocked", "bluetooth"):
            self.banner.show_message(status.state, status.detail)
        elif status.connected and status.kind == "wireless":
            self.banner.show_message("wireless", status.detail)
        else:
            self.banner.show_message("", "")
        self.lighting.sync_caption()

    def _sync_profile(self) -> None:
        name = self.c.settings.profile_name
        self.profile_button.setText(f"{name}  \u25be")
        self.profile_button.setAccessibleName(f"Profile: {name}")

    def _profile_menu(self) -> None:
        menu = QMenu(self)
        group = QActionGroup(menu)
        group.setExclusive(True)
        current = self.c.settings.profile_name
        for name in self.c.settings.profile_names():
            action = QAction(name, menu, checkable=True, checked=(name == current))
            action.triggered.connect(lambda _=False, n=name: self.c.select_profile(n))
            group.addAction(action)
            menu.addAction(action)
        menu.addSeparator()
        menu.addAction("New profile...", self._new_profile)
        menu.addAction("Rename profile...", self._rename_profile)
        delete = menu.addAction("Delete profile", self._delete_profile)
        delete.setEnabled(len(self.c.settings.profile_names()) > 1)
        menu.exec(self.profile_button.mapToGlobal(QPoint(0, self.profile_button.height() + 4)))

    def _ask_name(self, title: str, text: str, value: str = "") -> str:
        name, ok = QInputDialog.getText(self, title, text, text=value)
        name = name.strip()
        if not ok or not name:
            return ""
        if name in self.c.settings.profile_names() and name != value:
            QMessageBox.information(self, title, f"There's already a profile called {name}.")
            return ""
        return name

    def _new_profile(self) -> None:
        name = self._ask_name("New profile", "Name the profile. It starts as a copy of the current one.")
        if name:
            self.c.new_profile(name)

    def _rename_profile(self) -> None:
        old = self.c.settings.profile_name
        name = self._ask_name("Rename profile", "New name:", old)
        if name and name != old:
            self.c.rename_profile(old, name)

    def _delete_profile(self) -> None:
        name = self.c.settings.profile_name
        answer = QMessageBox.question(self, "Delete profile", f"Delete the profile {name}?")
        if answer == QMessageBox.Yes:
            self.c.delete_profile(name)

    # --- window events -------------------------------------------------------------
    def bring_to_front(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def showEvent(self, event) -> None:  # noqa: N802
        if not self._dark_bar:
            winutil.use_dark_title_bar(int(self.winId()))
            self._dark_bar = True
        self.c.engine.preview_wanted = True
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self.c.engine.preview_wanted = False
        self._timer.stop()
        super().hideEvent(event)

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == event.Type.WindowStateChange:
            minimized = self.isMinimized()
            self.c.engine.preview_wanted = not minimized
            if minimized:
                self._timer.stop()
            elif self.isVisible():
                self._timer.start()
        super().changeEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.tray_available and self.c.settings.get("app", "close_to_tray", True):
            event.ignore()
            self.hide()
            if not self._hint_shown:
                self._hint_shown = True
                self.c.settings.set("app", "tray_hint_shown", True)
                self.c.save_soon()
                self.tray_hint()
            return
        event.accept()
        self.quitRequested.emit()

    def tray_hint(self) -> None:
        """Replaced by the tray, which shows a notification."""
