"""Connects settings, the lighting engine, the keyboard connection and input."""

from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from . import winutil
from .core.color import hex_to_rgb
from .core.keymap import KeyLookup, is_valid_table, parse_table
from .core.layout import KEY_BY_ID, Key
from .device import usb
from .device.connector import Connector, Status
from .engine.effects import AMBIENT_BY_ID
from .engine.engine import KEY_INDEX, LightingEngine
from .engine.input import KeyRouter, SystemListener, key_is_down
from .engine.params import resolve
from .engine.reactions import REACTIONS_BY_ID
from .settings import Settings

log = logging.getLogger(__name__)


class Controller(QObject):
    statusChanged = Signal(object)          # Status
    keyEvent = Signal(str, str)             # "press"/"release", key id
    keySent = Signal(int, bool, bool)       # code, down, from the Swarm
    keymapChanged = Signal()
    stateChanged = Signal()                 # effect, reaction, brightness, lights or profile
    idleChanged = Signal(bool)
    profilesChanged = Signal()
    _saveRequested = Signal()

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings
        self.status = Status()
        self.keymap_source = "standard"   # standard | cached | keyboard
        self.keymap_note = ""
        self.keymap_read_at = ""
        self.engine = LightingEngine()
        self.router = KeyRouter(self._routed, key_is_down)
        self.lookup = KeyLookup.build(None)
        self._load_cached_keymap()
        self.listener = SystemListener(self._raw_key, self._system_event)
        self.connector = Connector(
            self.engine,
            on_status=self._on_status,
            on_keymap=self._on_keymap,
            preference=lambda: self.settings.get("device", "connection", "auto"),
            usb_fps=lambda: float(self.settings.get("device", "usb_fps", usb.DEFAULT_FPS)),
            key_guard=winutil.wait_for_keys_released,
            find_conflicts=winutil.conflicting_apps,
        )
        self.engine.on_transport_lost = self.connector.transport_lost
        self.engine.idle_check = winutil.idle_seconds
        self.engine.poll_input = self.router.poll
        self.engine.on_idle_change = self.idleChanged.emit
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(700)
        self._save_timer.timeout.connect(self.settings.save)
        self._saveRequested.connect(self.save_soon)  # queued when emitted from a worker thread
        self.apply_profile(fade=False)
        self.apply_settings()

    # --- lifecycle -------------------------------------------------------------
    def start(self) -> None:
        self.engine.start()
        if not self.listener.start():
            log.warning("Key input unavailable: %s", self.listener.error)
        self.connector.start()
        winutil.refresh_autostart_command()

    def shutdown(self) -> None:
        self.connector.stop()
        self.listener.stop()
        self.engine.stop()
        if self._save_timer.isActive():
            self._save_timer.stop()
        self.settings.save()

    def save_soon(self) -> None:
        self._save_timer.start()

    # --- state for the UI -----------------------------------------------------------
    @property
    def profile(self) -> dict[str, Any]:
        return self.settings.profile()

    @property
    def effect_id(self) -> str:
        effect = self.profile["effect"]
        return effect if effect in AMBIENT_BY_ID else "aurora"

    @property
    def reaction_id(self) -> str:
        reaction = self.profile["reaction"]
        return reaction if reaction in REACTIONS_BY_ID else "none"

    @property
    def brightness(self) -> float:
        return float(self.profile.get("brightness", 0.8))

    @property
    def lights_on(self) -> bool:
        return bool(self.settings.data.get("lights_on", True))

    def effect_values(self, effect_id: str | None = None) -> dict[str, Any]:
        effect_id = effect_id or self.effect_id
        cls = AMBIENT_BY_ID.get(effect_id)
        stored = self.profile.get("effect_params", {}).get(effect_id, {})
        return resolve(cls.params, stored) if cls else {}

    def reaction_values(self, reaction_id: str | None = None) -> dict[str, Any]:
        reaction_id = reaction_id or self.reaction_id
        cls = REACTIONS_BY_ID.get(reaction_id)
        stored = self.profile.get("reaction_params", {}).get(reaction_id, {})
        return resolve(cls.all_params(), stored) if cls else {}

    # --- lighting --------------------------------------------------------------------
    def apply_profile(self, fade: bool = True) -> None:
        self.engine.set_effect(self.effect_id, self.effect_values(), fade=fade)
        self.engine.set_reaction(self.reaction_id, self.reaction_values())
        self.engine.set_brightness(self.brightness)
        self.engine.set_lights(self.lights_on)

    def select_effect(self, effect_id: str) -> None:
        if effect_id not in AMBIENT_BY_ID:
            return
        self.settings.update_profile({"effect": effect_id})
        self.engine.set_effect(effect_id, self.effect_values(effect_id))
        if not self.lights_on:
            self.set_lights(True)
        self.stateChanged.emit()
        self.save_soon()

    def set_effect_value(self, key: str, value: Any) -> None:
        effect_id = self.effect_id
        values = dict(self.profile.get("effect_params", {}).get(effect_id, {}))
        values[key] = value
        self.settings.set_effect_params(effect_id, values)
        self.engine.update_effect({key: value})
        self.save_soon()

    def select_reaction(self, reaction_id: str) -> None:
        if reaction_id not in REACTIONS_BY_ID:
            return
        self.settings.update_profile({"reaction": reaction_id})
        self.engine.set_reaction(reaction_id, self.reaction_values(reaction_id))
        self.stateChanged.emit()
        self.save_soon()

    def set_reaction_value(self, key: str, value: Any) -> None:
        reaction_id = self.reaction_id
        values = dict(self.profile.get("reaction_params", {}).get(reaction_id, {}))
        values[key] = value
        self.settings.set_reaction_params(reaction_id, values)
        self.engine.update_reaction({key: value})
        self.save_soon()

    def set_brightness(self, value: float) -> None:
        value = min(1.0, max(0.0, float(value)))
        if value <= 0.0:
            self.set_lights(False)
            return
        self.settings.update_profile({"brightness": value})
        self.engine.set_brightness(value)
        if not self.lights_on:
            self.set_lights(True)
        self.stateChanged.emit()
        self.save_soon()

    def set_lights(self, on: bool) -> None:
        self.settings.data["lights_on"] = bool(on)
        self.engine.set_lights(on)
        self.stateChanged.emit()
        self.save_soon()

    def toggle_lights(self) -> None:
        self.set_lights(not self.lights_on)

    def paint_key(self, key_id: str) -> None:
        if self.effect_id != "paint":
            return
        values = self.effect_values("paint")
        keys = dict(values.get("keys", {}))
        brush = values.get("brush", "#a855f7")
        if keys.get(key_id) == brush:
            keys.pop(key_id)
        else:
            keys[key_id] = brush
        self.set_effect_value("keys", keys)

    def clear_paint(self) -> None:
        self.set_effect_value("keys", {})

    def demo_key(self, key_id: str = "h") -> None:
        index = KEY_INDEX.get(key_id)
        if index is not None:
            self.engine.demo_key(index)

    def identify_key(self, key_id: str) -> None:
        index = KEY_INDEX.get(key_id)
        if index is not None:
            self.engine.identify_key(index)

    def set_test_color(self, value: str | None) -> None:
        self.engine.set_test_color(hex_to_rgb(value) if value else None)

    # --- profiles ------------------------------------------------------------------
    def select_profile(self, name: str) -> None:
        self.settings.select_profile(name)
        self.apply_profile()
        self.stateChanged.emit()
        self.profilesChanged.emit()
        self.save_soon()

    def new_profile(self, name: str) -> None:
        self.settings.add_profile(name)
        self.apply_profile()
        self.profilesChanged.emit()
        self.stateChanged.emit()
        self.save_soon()

    def rename_profile(self, old: str, new: str) -> None:
        self.settings.rename_profile(old, new)
        self.profilesChanged.emit()
        self.save_soon()

    def delete_profile(self, name: str) -> None:
        self.settings.delete_profile(name)
        self.apply_profile()
        self.profilesChanged.emit()
        self.stateChanged.emit()
        self.save_soon()

    # --- settings with side effects ------------------------------------------------------
    def apply_settings(self) -> None:
        power = self.settings.get("power")
        minutes = float(power.get("idle_minutes", 10) or 0)
        self.engine.idle_limit = minutes * 60.0
        self.engine.release_when_off = power.get("idle_action") == "release"
        color = self.settings.get("color")
        gain = color.get("gain", [1.0, 1.0, 1.0])
        if not isinstance(gain, list) or len(gain) != 3:
            gain = [1.0, 1.0, 1.0]
        self.engine.set_color_correction(float(color.get("gamma", 2.0)), [float(g) for g in gain])
        if not power.get("off_when_locked", True):
            self.engine.set_blocker("locked", False)
        if not power.get("off_when_display_off", True):
            self.engine.set_blocker("display", False)

    def set_setting(self, section: str, key: str, value: Any) -> None:
        self.settings.set(section, key, value)
        if section in ("power", "color"):
            self.apply_settings()
        if section == "device" and key in ("connection", "usb_fps"):
            self.connector.reconnect()
        self.save_soon()

    def reconnect(self) -> None:
        self.connector.reconnect()

    def read_keymap(self) -> None:
        self.connector.request_keymap()

    # --- callbacks from worker threads ---------------------------------------------------
    def _on_status(self, status: Status) -> None:
        self.status = status
        self.statusChanged.emit(status)

    def _routed(self, kind: str, key: Key) -> None:
        self.engine.handle_key(kind, key)
        self.keyEvent.emit(kind, key.id)

    def _raw_key(self, code: int, down: bool, vkey: int, from_kreo: bool) -> None:
        self.keySent.emit(code, down, from_kreo)
        if not from_kreo and self.settings.get("device", "keys_from", "kreo") == "kreo":
            return
        self.router.key_event(code, down, time.perf_counter(), vkey)

    def _system_event(self, event: str) -> None:
        (log.debug if event == "devices" else log.info)("System event: %s", event)
        power = self.settings.get("power")
        if event == "lock":
            self.router.release_all()
            if power.get("off_when_locked", True):
                self.engine.set_blocker("locked", True)
        elif event == "unlock":
            self.router.release_all()
            self.engine.set_blocker("locked", False)
        elif event == "display_off":
            if power.get("off_when_display_off", True):
                self.engine.set_blocker("display", True)
        elif event in ("display_on", "display_dim"):
            self.engine.set_blocker("display", False)
        elif event == "suspend":
            self.router.release_all()
            self.engine.set_blocker("suspended", True)
            self.connector.pause()
        elif event == "resume":
            self.engine.set_blocker("suspended", False)
            self.connector.resume()
        elif event == "devices":
            self.connector.wake()
            return
        self.stateChanged.emit()

    def _on_keymap(self, table: bytes | None, source: str) -> None:
        if table and is_valid_table(table):
            try:
                lookup = KeyLookup.build(parse_table(table))
            except ValueError:
                log.warning("Keymap from the keyboard could not be decoded")
            else:
                self.lookup = lookup
                self.router.set_lookup(lookup)
                stamp = datetime.now().isoformat(timespec="minutes")
                self.settings.set("keymap", "table", table.hex())
                self.settings.set("keymap", "read_at", stamp)
                self.keymap_source = "keyboard"
                self.keymap_read_at = stamp
                self.keymap_note = ""
                self.save_soon_threadsafe()
                self.keymapChanged.emit()
                return
        self.keymap_note = {
            "busy": "Keys were held down, so the keymap wasn't read this time.",
            "error": "The keyboard didn't send its keymap.",
        }.get(source, "")
        self.keymapChanged.emit()

    def save_soon_threadsafe(self) -> None:
        self._saveRequested.emit()

    def _load_cached_keymap(self) -> None:
        stored = self.settings.get("keymap", "table", "")
        if not stored:
            return
        try:
            table = bytes.fromhex(stored)
            lookup = KeyLookup.build(parse_table(table))
        except ValueError:
            log.warning("Saved keymap was unreadable; using the standard layout")
            return
        self.lookup = lookup
        self.router.set_lookup(lookup)
        self.keymap_source = "cached"
        self.keymap_read_at = self.settings.get("keymap", "read_at", "")

    def key(self, key_id: str) -> Key | None:
        return KEY_BY_ID.get(key_id)
