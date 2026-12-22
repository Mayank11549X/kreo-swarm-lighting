"""The Lighting, Keyboard and Settings pages."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from .. import __version__, winutil
from ..core import keycodes
from ..core.layout import KEYS
from ..device.connector import Status
from ..engine.effects import AMBIENT_BY_ID
from ..engine.reactions import REACTIONS_BY_ID
from ..settings import data_dir, is_portable
from . import icons, theme
from .gallery import EffectGallery, ReactionPicker
from .keyboard_view import KeyboardView
from .params_panel import ParamsForm
from .widgets import Choices, Divider, PillButton, Slider, SliderRow, Toggle, label

POSITION_NAMES = {"prtsc": "Key right of F12", "delete": "Key above Page Up"}


def scroll(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QScrollArea.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setWidget(widget)
    return area


def panel() -> QWidget:
    widget = QWidget()
    widget.setObjectName("Panel")
    widget.setAttribute(Qt.WA_StyledBackground, True)
    return widget


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def state_line(controller) -> str:
    engine = controller.engine
    if not controller.lights_on:
        return "Lights are off"
    if "locked" in engine.blockers:
        return "Off while the PC is locked"
    if "display" in engine.blockers:
        return "Off while the screen is off"
    if "idle" in engine.blockers:
        return "Off until you use the PC again"
    reaction = REACTIONS_BY_ID.get(controller.reaction_id)
    if reaction is None or reaction.id == "none":
        return "Typing doesn't change the lights"
    return f"{reaction.name} when you type"


# --- Lighting ----------------------------------------------------------------------

class LightingPage(QWidget):
    """Effect rail on the left, the lit keyboard in the middle, tuning on the right."""

    def __init__(self, controller) -> None:
        super().__init__()
        self.c = controller
        root = QHBoxLayout(self)
        root.setContentsMargins(24, 8, 24, 20)
        root.setSpacing(20)

        # The effect library.
        rail = QWidget()
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(0, 0, 6, 0)
        rail_layout.setSpacing(10)
        rail_layout.addWidget(label("Effects", "section"))
        self.gallery = EffectGallery(controller.effect_values)
        self.gallery.selected.connect(self._pick_effect)
        rail_layout.addWidget(self.gallery)
        rail_layout.addStretch(1)
        rail_scroll = scroll(rail)
        rail_scroll.setFixedWidth(214)
        root.addWidget(rail_scroll)

        # The keyboard, its name and power, and what typing does.
        hero = QVBoxLayout()
        hero.setSpacing(10)
        self.view = KeyboardView()
        self.view.setMinimumHeight(220)
        self.view.set_labels(controller.lookup.labels)
        hero.addWidget(self.view, 1)

        caption = QHBoxLayout()
        caption.setSpacing(12)
        names = QVBoxLayout()
        names.setSpacing(2)
        self.title = label("", "title")
        self.subtitle = label("", "help")
        names.addWidget(self.title)
        names.addWidget(self.subtitle)
        caption.addLayout(names, 1)
        self.power = PillButton("", icons.POWER)
        self.power.setFixedSize(38, 34)
        self.power.setToolTip("Turn the lights on or off")
        self.power.setAccessibleName("Lights on")
        self.power.clicked.connect(lambda: controller.set_lights(self.power.isChecked()))
        self.slider = Slider()
        self.slider.setRange(1, 100)  # off is the power button's job
        self.slider.setMinimumWidth(120)
        self.slider.setMaximumWidth(200)
        self.slider.setAccessibleName("Brightness")
        self.slider.setToolTip("Brightness. The knob on the keyboard picture works too.")
        self.slider.valueChanged.connect(lambda v: controller.set_brightness(v / 100))
        self.readout = QLabel("")
        self.readout.setFont(theme.font(22, theme.DISPLAY_CONDENSED))
        self.readout.setMinimumWidth(58)
        self.readout.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        caption.addWidget(self.power, 0, Qt.AlignVCenter)
        caption.addSpacing(4)
        caption.addWidget(self.slider, 1, Qt.AlignVCenter)
        caption.addWidget(self.readout, 0, Qt.AlignVCenter)
        hero.addLayout(caption)
        hero.addSpacing(10)
        hero.addWidget(label("When you type", "section"))
        hero.addWidget(label("Light drawn over the effect each time you press a key.", "help"))
        self.reactions = ReactionPicker(controller.reaction_id)
        self.reactions.selected.connect(self._pick_reaction)
        hero.addWidget(self.reactions)
        root.addLayout(hero, 1)

        # Settings for the effect and the reaction.
        self.tuning_panel = panel()
        self.tuning_panel.setFixedWidth(340)
        panel_layout = QVBoxLayout(self.tuning_panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        self.tuning = QWidget()
        self.tuning_layout = QVBoxLayout(self.tuning)
        self.tuning_layout.setContentsMargins(20, 18, 20, 20)
        self.tuning_layout.setSpacing(14)
        self.tuning_scroll = scroll(self.tuning)
        panel_layout.addWidget(self.tuning_scroll)
        root.addWidget(self.tuning_panel)

        self.view.brightnessChanged.connect(controller.set_brightness)
        self.view.knobClicked.connect(controller.toggle_lights)
        self.view.keyClicked.connect(self._key_clicked)
        controller.stateChanged.connect(self.sync)
        controller.keymapChanged.connect(lambda: self.view.set_labels(controller.lookup.labels))
        controller.idleChanged.connect(lambda _idle: self.sync_caption())
        controller.profilesChanged.connect(self.rebuild)
        self.effect_form: ParamsForm | None = None
        self._tuning_for: tuple[str, str] | None = None
        self.rebuild()

    # state -> widgets
    def rebuild(self) -> None:
        self._tuning_for = None  # a profile switch can change every value
        self.sync()

    def sync(self) -> None:
        # The effect can also change from the tray menu or a profile switch.
        if self._tuning_for != (self.c.effect_id, self.c.reaction_id):
            self._build_tuning()
        self.gallery.set_current(self.c.effect_id)
        self.reactions.set_current(self.c.reaction_id)
        on = self.c.lights_on
        self.power.setChecked(on)
        self.slider.blockSignals(True)
        self.slider.setValue(round(self.c.brightness * 100))
        self.slider.blockSignals(False)
        self.readout.setText(f"{round(self.c.brightness * 100)}%" if on else "Off")
        self.view.set_brightness(self.c.brightness, on)
        effect = AMBIENT_BY_ID[self.c.effect_id]
        self.title.setText(effect.name)
        self.sync_caption()
        paint = self.c.effect_id == "paint"
        self.view.mode = "paint" if paint else "normal"
        self.view.brush = QColor(self.c.effect_values("paint").get("brush", "#a855f7")) if paint else None

    def sync_caption(self) -> None:
        text = state_line(self.c)
        if not self.c.status.connected:
            text += ". Preview only until the keyboard is connected"
        self.subtitle.setText(text)

    def _build_tuning(self) -> None:
        self._tuning_for = (self.c.effect_id, self.c.reaction_id)
        clear_layout(self.tuning_layout)
        effect = AMBIENT_BY_ID[self.c.effect_id]
        self.tuning_layout.addWidget(label(effect.name, "panel-title"))
        self.tuning_layout.addWidget(label(effect.description, "help", wrap=True))
        if effect.params:
            form = ParamsForm(effect.params, self.c.effect_values())
            form.changed.connect(self._effect_changed)
            form.clearRequested.connect(self._clear_paint)
            self.effect_form = form
            self.tuning_layout.addSpacing(4)
            self.tuning_layout.addWidget(form)
        else:
            self.effect_form = None
        self.tuning_layout.addSpacing(8)
        self.tuning_layout.addWidget(Divider())
        self.tuning_layout.addSpacing(4)
        reaction = REACTIONS_BY_ID[self.c.reaction_id]
        if reaction.id == "none":
            self.tuning_layout.addWidget(label("When you type", "section"))
            self.tuning_layout.addWidget(label("Pick a reaction under the keyboard to light keys up as you type.", "help", wrap=True))
        else:
            self.tuning_layout.addWidget(label(f"When you type: {reaction.name}", "section"))
            self.tuning_layout.addWidget(label(reaction.description, "help", wrap=True))
            form = ParamsForm(reaction.all_params(), self.c.reaction_values())
            form.changed.connect(self._reaction_changed)
            self.tuning_layout.addSpacing(4)
            self.tuning_layout.addWidget(form)
        self.tuning_layout.addStretch(1)
        self.tuning_scroll.verticalScrollBar().setValue(0)

    # events
    def _pick_effect(self, effect_id: str) -> None:
        self.c.select_effect(effect_id)  # stateChanged rebuilds the panel

    def _pick_reaction(self, reaction_id: str) -> None:
        self.c.select_reaction(reaction_id)
        self._demo_soon()

    def _reaction_changed(self, key: str, value) -> None:
        self.c.set_reaction_value(key, value)
        if key == "style":
            self._demo_soon()

    def _demo_soon(self) -> None:
        # Let the new reaction reach the frame loop, then show it off.
        QTimer.singleShot(60, lambda: self.c.demo_key("h"))

    def _effect_changed(self, key: str, value) -> None:
        self.c.set_effect_value(key, value)
        if key == "brush":
            self.view.brush = QColor(value)
        self._refresh_thumb_later()

    def _refresh_thumb_later(self) -> None:
        if not hasattr(self, "_thumb_timer"):
            self._thumb_timer = QTimer(self)
            self._thumb_timer.setSingleShot(True)
            self._thumb_timer.setInterval(400)
            self._thumb_timer.timeout.connect(lambda: self.gallery.refresh(self.c.effect_id))
        self._thumb_timer.start()

    def _key_clicked(self, key_id: str) -> None:
        if self.c.effect_id == "paint":
            self.c.paint_key(key_id)
            if self.effect_form is not None:
                self.effect_form.set_painted_count(len(self.c.effect_values("paint").get("keys", {})))
        else:
            self.c.demo_key(key_id)  # try the typing reaction from that key

    def _clear_paint(self) -> None:
        self.c.clear_paint()
        if self.effect_form is not None:
            self.effect_form.set_painted_count(0)

    def push_frame(self, colors, level) -> None:
        self.view.set_frame(colors, level)
        self.gallery.set_live(colors, level)


# --- Keyboard ---------------------------------------------------------------------

class KeyboardPage(QWidget):
    def __init__(self, controller) -> None:
        super().__init__()
        self.c = controller
        root = QHBoxLayout(self)
        root.setContentsMargins(24, 8, 24, 20)
        root.setSpacing(20)

        hero = QVBoxLayout()
        hero.setSpacing(10)
        self.view = KeyboardView()
        self.view.mode = "tester"
        self.view.setMinimumHeight(220)
        self.view.set_labels(controller.lookup.labels)
        self.view.keyClicked.connect(self._identify)
        hero.addWidget(self.view, 1)
        caption = QHBoxLayout()
        names = QVBoxLayout()
        names.setSpacing(2)
        names.addWidget(label("Key tester", "title"))
        names.addWidget(label("Press keys to check them. Click a key in the picture to flash its light on the keyboard.",
                              "help", wrap=True))
        caption.addLayout(names, 1)
        reset = QPushButton("Reset tester")
        reset.clicked.connect(self._reset)
        caption.addWidget(reset, 0, Qt.AlignBottom)
        hero.addLayout(caption)
        root.addLayout(hero, 1)

        side = panel()
        side.setFixedWidth(340)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(8)
        layout.addWidget(label("Last key", "section"))
        self.last_key = QLabel("Press any key")
        self.last_key.setFont(theme.font(26, theme.DISPLAY_BOLD))
        self.last_key.setStyleSheet(f"color: {theme.ETCHED};")
        layout.addWidget(self.last_key)
        self.last_detail = label("", "help", wrap=True)
        layout.addWidget(self.last_detail)
        self.count = label("", "value")
        layout.addWidget(self.count)
        layout.addSpacing(8)
        layout.addWidget(Divider())
        layout.addSpacing(4)
        layout.addWidget(label("Light up keys pressed on"))
        source = Choices((("kreo", "This keyboard"), ("all", "Any keyboard")),
                         controller.settings.get("device", "keys_from", "kreo"), wrap=False)
        source.changed.connect(lambda v: controller.set_setting("device", "keys_from", v))
        layout.addWidget(source)
        layout.addWidget(label("Any keyboard includes a laptop's built-in keys. Keys typed by "
                               "software are always ignored.", "help", wrap=True))
        layout.addSpacing(8)
        layout.addWidget(Divider())
        layout.addSpacing(4)
        layout.addWidget(label("What your keys send", "section"))
        self.keymap_status = label("", "help", wrap=True)
        layout.addWidget(self.keymap_status)
        self.remaps = QGridLayout()
        self.remaps.setHorizontalSpacing(14)
        self.remaps.setVerticalSpacing(6)
        layout.addLayout(self.remaps)
        line = QHBoxLayout()
        self.read_button = QPushButton("Read from keyboard")
        self.read_button.setToolTip("Reads the key assignments stored in the keyboard. Needs the USB cable.")
        self.read_button.clicked.connect(controller.read_keymap)
        line.addWidget(self.read_button)
        line.addStretch(1)
        layout.addSpacing(4)
        layout.addLayout(line)
        layout.addStretch(1)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.addWidget(scroll(content))
        root.addWidget(side)

        controller.keyEvent.connect(self._key_event)
        controller.keySent.connect(self._key_sent)
        controller.keymapChanged.connect(self.sync_keymap)
        controller.statusChanged.connect(lambda _s: self.sync_keymap())
        self.sync_keymap()
        self._update_count()

    def sync_keymap(self) -> None:
        c = self.c
        self.view.set_labels(c.lookup.labels)
        clear_layout(self.remaps)
        changed = c.lookup.remapped_keys()
        if c.keymap_source == "standard":
            text = "Using the standard layout. Connect the USB cable to read your own key assignments."
        else:
            when = c.keymap_read_at
            try:
                when = datetime.fromisoformat(when).strftime("%d %b, %H:%M")
            except ValueError:
                pass
            text = f"Read from your keyboard ({when})." if when else "Read from your keyboard."
            if changed:
                text += " Lighting follows these, so a key lights where it really is."
        if c.keymap_note:
            text += " " + c.keymap_note
        self.keymap_status.setText(text)
        if not changed:
            self.remaps.addWidget(label("Every key sends what its legend says.", "help"), 0, 0)
        for row, (key, action) in enumerate(changed):
            name = POSITION_NAMES.get(key.id, key.label or key.id.title())
            left = label(name)
            right = label(action.describe(), "value")
            right.setStyleSheet(f"color: {theme.LEGEND};")
            self.remaps.addWidget(left, row, 0)
            self.remaps.addWidget(right, row, 1)
        self.remaps.setColumnStretch(1, 1)
        self.read_button.setEnabled(c.status.connected and c.status.kind == "usb")

    def _identify(self, key_id: str) -> None:
        self.c.identify_key(key_id)
        key = self.c.key(key_id)
        if key is not None:
            self.last_detail.setText(f"Flashing {self.c.lookup.labels.get(key.id, key.label) or 'Space'} on the keyboard.")

    def _key_event(self, kind: str, key_id: str) -> None:
        if kind == "press":
            self.view.pressed.add(key_id)
            self.view.tested.add(key_id)
            self._update_count()
        else:
            self.view.pressed.discard(key_id)
        self.view.update()

    def _key_sent(self, code: int, down: bool, from_kreo: bool) -> None:
        if not down:
            return
        self.last_key.setText(keycodes.name(code))
        self.last_key.setStyleSheet(f"color: {theme.LEGEND};")
        key = self.c.lookup.key_for(code)
        where = "this keyboard" if from_kreo else "another keyboard"
        if key is None:
            self.last_detail.setText(f"From {where}. It has no light of its own.")
        else:
            legend = self.c.lookup.labels.get(key.id, key.label) or "Space"
            self.last_detail.setText(f"From {where}, the {legend} key.")

    def _reset(self) -> None:
        self.view.tested.clear()
        self.view.pressed.clear()
        self.view.update()
        self._update_count()
        self.last_key.setText("Press any key")
        self.last_key.setStyleSheet(f"color: {theme.ETCHED};")
        self.last_detail.setText("")

    def _update_count(self) -> None:
        self.count.setText(f"{len(self.view.tested)} of {len(KEYS)} keys tested")

    def push_frame(self, colors, level) -> None:
        self.view.set_frame(colors, level)


# --- Settings ----------------------------------------------------------------------

class SettingRow(QWidget):
    def __init__(self, title: str, help_text: str, control: QWidget | None, stacked: bool = False) -> None:
        super().__init__()
        layout = QHBoxLayout(self) if not stacked else QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 6)
        layout.setSpacing(16 if not stacked else 8)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(label(title))
        if help_text:
            text.addWidget(label(help_text, "help", wrap=True))
        layout.addLayout(text, 1)
        if control is not None:
            if stacked:
                layout.addWidget(control)
            else:
                layout.addWidget(control, 0, Qt.AlignRight | Qt.AlignVCenter)


class SettingsPage(QWidget):
    IDLE_CHOICES = (("0", "Never"), ("5", "5 min"), ("10", "10 min"), ("15", "15 min"), ("30", "30 min"), ("60", "1 hour"))
    TEST_COLORS = (("off", "Off"), ("#ffffff", "White"), ("#ff0000", "Red"), ("#00ff00", "Green"),
                   ("#0000ff", "Blue"), ("#808080", "Grey"))

    def __init__(self, controller) -> None:
        super().__init__()
        self.c = controller
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(24, 10, 24, 28)
        column.setSpacing(18)
        holder = QHBoxLayout()
        holder.setContentsMargins(0, 0, 0, 0)
        inner = QWidget()
        inner.setMaximumWidth(780)
        inner.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.column = QVBoxLayout(inner)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(18)
        holder.addWidget(inner, 1)
        holder.addStretch(0)
        column.addLayout(holder)
        column.addStretch(1)
        outer.addWidget(scroll(content))
        s = controller.settings

        # Startup
        autostart = Toggle(winutil.autostart_enabled())
        autostart.toggled.connect(self._autostart)
        tray = Toggle(bool(s.get("app", "close_to_tray", True)))
        tray.toggled.connect(lambda v: controller.set_setting("app", "close_to_tray", bool(v)))
        shortcut = QPushButton("Add to Start menu")
        shortcut.clicked.connect(self._shortcut)
        self._section("Startup", [
            SettingRow("Start with Windows", "Runs in the tray, so the lights are ready when you sign in.", autostart),
            SettingRow("Keep running when the window is closed",
                       "The lights only animate while the app runs. Quit from the tray icon.", tray),
            SettingRow("Start menu shortcut", "Find the app by searching for Swarm.", shortcut),
        ])

        # Power
        power = s.get("power")
        idle = Choices(self.IDLE_CHOICES, str(int(power.get("idle_minutes", 10))), wrap=True, compact=True)
        idle.changed.connect(lambda v: controller.set_setting("power", "idle_minutes", int(v)))
        locked = Toggle(bool(power.get("off_when_locked", True)))
        locked.toggled.connect(lambda v: controller.set_setting("power", "off_when_locked", bool(v)))
        display = Toggle(bool(power.get("off_when_display_off", True)))
        display.toggled.connect(lambda v: controller.set_setting("power", "off_when_display_off", bool(v)))
        action = Choices((("dark", "Keep keys dark"), ("release", "Use the keyboard's own lighting")),
                         power.get("idle_action", "dark"), wrap=True)
        action.changed.connect(lambda v: controller.set_setting("power", "idle_action", v))
        self._section("Power", [
            SettingRow("Turn the lights off when the PC is idle for", "Any key or mouse movement turns them back on.", idle, stacked=True),
            SettingRow("Turn off when the PC is locked", "", locked),
            SettingRow("Turn off when the screen turns off", "", display),
            SettingRow("While the lights are off",
                       "Keeping keys dark sends the keyboard a few blank frames a second.", action, stacked=True),
        ])

        # Connection
        device = s.get("device")
        connection = Choices((("auto", "Automatic"), ("usb", "USB cable only"), ("wireless", "2.4 GHz receiver only")),
                             device.get("connection", "auto"), wrap=True)
        connection.changed.connect(lambda v: controller.set_setting("device", "connection", v))
        fps = Choices((("20", "20"), ("30", "30"), ("40", "40")), str(int(device.get("usb_fps", 30))), wrap=False, compact=True)
        fps.changed.connect(lambda v: controller.set_setting("device", "usb_fps", int(v)))
        self.connection_state = label("", "help", wrap=True)
        reconnect = QPushButton("Reconnect")
        reconnect.clicked.connect(controller.reconnect)
        state_row = QHBoxLayout()
        state_row.addWidget(self.connection_state, 1)
        state_row.addWidget(reconnect, 0, Qt.AlignVCenter)
        state_widget = QWidget()
        state_widget.setLayout(state_row)
        self._section("Connection", [
            state_widget,
            SettingRow("Connect using", "Automatic prefers the USB cable and falls back to the 2.4 GHz receiver.",
                       connection, stacked=True),
            SettingRow("Frames per second over USB",
                       "30 is smooth and safe. Over 2.4 GHz the receiver manages about 14.", fps),
        ])

        # Colour accuracy
        color = s.get("color")
        gamma = SliderRow("LED gamma", 1.0, 2.8, 0.05, float(color.get("gamma", 2.0)), "number",
                          "Higher values make dim colours darker, closer to how a screen shows them.", default=2.0)
        gamma.changed.connect(lambda v: controller.set_setting("color", "gamma", round(v, 2)))
        gains = color.get("gain", [1.0, 1.0, 1.0])
        self.gain_rows = []
        for index, name in enumerate(("Red", "Green", "Blue")):
            row = SliderRow(f"{name} strength", 0.4, 1.0, 0.01, float(gains[index]), "percent", default=1.0)
            row.changed.connect(lambda _v, i=index: self._gain_changed())
            self.gain_rows.append(row)
        test = Choices(self.TEST_COLORS, "off", wrap=True, compact=True)
        test.changed.connect(lambda v: controller.set_test_color(None if v == "off" else v))
        self.test_choices = test
        self._section("Colour accuracy", [
            label("If white looks blue or pink on the keys, lower that colour's strength until it looks neutral.",
                  "help", wrap=True),
            SettingRow("Show a test colour on the keyboard", "", test, stacked=True),
            gamma, *self.gain_rows,
        ])

        # About
        about = QVBoxLayout()
        about.setSpacing(6)
        about.addWidget(label(f"Kreo Swarm Lighting {__version__}", "label"))
        about.addWidget(label(
            "Every effect is drawn by this app and streamed to the keyboard live. Nothing is written to "
            "the keyboard's memory, so when the app isn't running the keyboard shows its own lighting.",
            "help", wrap=True))
        where = ("Portable: settings are kept in the data folder next to the app."
                 if is_portable() else f"Settings are kept in {data_dir()}.")
        about.addWidget(label(where, "help", wrap=True))
        buttons = QHBoxLayout()
        folder = QPushButton("Open settings folder")
        folder.clicked.connect(lambda: winutil.open_folder(data_dir()))
        buttons.addWidget(folder)
        buttons.addStretch(1)
        about.addLayout(buttons)
        about_widget = QWidget()
        about_widget.setLayout(about)
        self._section("About", [about_widget])
        self.column.addStretch(1)

        controller.statusChanged.connect(self._status)
        self._status(controller.status)

    def _section(self, title: str, rows: list[QWidget]) -> None:
        box = panel()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(6)
        layout.addWidget(label(title, "section"))
        for index, row in enumerate(rows):
            if index and isinstance(row, SettingRow):
                layout.addWidget(Divider())
            layout.addWidget(row)
        self.column.addWidget(box)

    def _status(self, status: Status) -> None:
        parts = [status.title.rstrip(".")]
        if status.detail:
            parts.append(status.detail.rstrip("."))
        if status.conflicts:
            parts.append(f"Also running: {', '.join(status.conflicts)}")
        self.connection_state.setText(". ".join(parts) + ".")

    def _gain_changed(self) -> None:
        values = [round(row.value(), 2) for row in self.gain_rows]
        self.c.set_setting("color", "gain", values)

    def _autostart(self, enabled: bool) -> None:
        try:
            winutil.set_autostart(enabled)
        except OSError as exc:
            QMessageBox.warning(self, "Start with Windows", f"Windows didn't allow the change: {exc}")

    def _shortcut(self) -> None:
        try:
            link = winutil.create_start_menu_shortcut()
        except Exception as exc:  # PowerShell missing or blocked
            QMessageBox.warning(self, "Start menu shortcut", f"The shortcut couldn't be created: {exc}")
            return
        QMessageBox.information(self, "Start menu shortcut", f"Added {link.stem} to the Start menu.")

    def hideEvent(self, event) -> None:  # noqa: N802
        # Never leave a test colour on the keyboard after leaving the page.
        if self.test_choices.value() != "off":
            self.test_choices.set_value("off")
            self.c.set_test_color(None)
        super().hideEvent(event)
