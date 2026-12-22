"""The notification-area icon and its menu."""

from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..engine.effects import AMBIENT, AMBIENT_BY_ID
from . import icons


class Tray(QObject):
    def __init__(self, controller, window, quit_app) -> None:
        super().__init__()
        self.c = controller
        self.window = window
        self.quit_app = quit_app
        self.available = QSystemTrayIcon.isSystemTrayAvailable()
        self.icon = QSystemTrayIcon(icons.app_icon(lit=True))
        self.menu = QMenu()
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activated)
        self.menu.aboutToShow.connect(self._build)
        controller.stateChanged.connect(self._sync)
        controller.statusChanged.connect(lambda _s: self._sync())
        self._lit = True
        self._build()
        self._sync()
        if self.available:
            self.icon.show()
        window.tray_available = self.available
        window.tray_hint = self.hint

    def _activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.window.bring_to_front()

    def _build(self) -> None:
        menu = self.menu
        menu.clear()
        menu.addAction("Open Swarm Lighting", self.window.bring_to_front)
        menu.addSeparator()
        lights = QAction("Lights on", menu, checkable=True, checked=self.c.lights_on)
        lights.triggered.connect(self.c.set_lights)
        menu.addAction(lights)

        brightness = menu.addMenu("Brightness")
        group = QActionGroup(brightness)
        current = round(self.c.brightness * 100)
        for value in (100, 75, 50, 25, 10):
            action = QAction(f"{value}%", brightness, checkable=True, checked=(abs(current - value) <= 2))
            action.triggered.connect(lambda _=False, v=value: self.c.set_brightness(v / 100))
            group.addAction(action)
            brightness.addAction(action)

        effects = menu.addMenu("Effect")
        group = QActionGroup(effects)
        for cls in AMBIENT:
            action = QAction(cls.name, effects, checkable=True, checked=(cls.id == self.c.effect_id))
            action.triggered.connect(lambda _=False, e=cls.id: self.c.select_effect(e))
            group.addAction(action)
            effects.addAction(action)

        names = self.c.settings.profile_names()
        if len(names) > 1:
            profiles = menu.addMenu("Profile")
            group = QActionGroup(profiles)
            for name in names:
                action = QAction(name, profiles, checkable=True, checked=(name == self.c.settings.profile_name))
                action.triggered.connect(lambda _=False, n=name: self.c.select_profile(n))
                group.addAction(action)
                profiles.addAction(action)
        menu.addSeparator()
        menu.addAction("Quit", self.quit_app)

    def _sync(self) -> None:
        effect = AMBIENT_BY_ID.get(self.c.effect_id)
        state = f"{round(self.c.brightness * 100)}%" if self.c.lights_on else "off"
        connection = "" if self.c.status.connected else "\nKeyboard not connected"
        self.icon.setToolTip(f"Swarm Lighting\n{effect.name if effect else ''}, {state}{connection}")
        lit = self.c.lights_on
        if lit != self._lit:
            self._lit = lit
            self.icon.setIcon(icons.app_icon(lit=lit))

    def hint(self) -> None:
        if self.available:
            self.icon.showMessage(
                "Swarm Lighting is still running",
                "The lights keep animating from the tray. Right-click the icon to quit.",
                icons.app_icon(),
                5000,
            )

    def hide(self) -> None:
        self.icon.hide()
