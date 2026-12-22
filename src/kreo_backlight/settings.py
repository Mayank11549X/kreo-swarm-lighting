"""App settings, saved as JSON in %APPDATA%\\Kreo Swarm Lighting."""

from __future__ import annotations

import copy
import json
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

SCHEMA = 2


_DATA_DIR: Path | None = None


def _writable(folder: Path) -> bool:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def data_dir() -> Path:
    """Where settings and logs live.

    The packaged app is portable: it keeps everything in a "data" folder next
    to the exe, so the whole folder can live on a USB stick or be deleted
    cleanly. If that folder can't be written (say, under Program Files), or
    when running from source, it uses %APPDATA%\\Kreo Swarm Lighting.
    KREO_LIGHTING_DATA overrides both.
    """
    global _DATA_DIR
    if _DATA_DIR is not None:
        return _DATA_DIR
    override = os.environ.get("KREO_LIGHTING_DATA")
    candidates: list[Path] = []
    if override:
        candidates.append(Path(override))
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "data")
    candidates.append(Path(os.environ.get("APPDATA") or Path.home()) / "Kreo Swarm Lighting")
    for folder in candidates:
        if _writable(folder):
            _DATA_DIR = folder
            return folder
    _DATA_DIR = candidates[-1]
    return _DATA_DIR


def is_portable() -> bool:
    return getattr(sys, "frozen", False) and data_dir() == Path(sys.executable).resolve().parent / "data"


def default_profile() -> dict[str, Any]:
    return {
        "effect": "aurora",
        "reaction": "ripples",
        "brightness": 0.8,
        "effect_params": {},
        "reaction_params": {},
    }


DEFAULTS: dict[str, Any] = {
    "schema": SCHEMA,
    "active_profile": "Default",
    "profiles": {"Default": default_profile()},
    "lights_on": True,
    "app": {
        "start_minimized": True,
        "close_to_tray": True,
        "tray_hint_shown": False,
    },
    "power": {
        "idle_minutes": 10,
        "off_when_locked": True,
        "off_when_display_off": True,
        "idle_action": "dark",  # "dark" = keep keys off, "release" = let the keyboard use its own effect
    },
    "device": {
        "connection": "auto",  # auto | usb | wireless
        "usb_fps": 30,
        "keys_from": "kreo",  # kreo = only this keyboard's presses, all = any keyboard
    },
    "color": {
        "gamma": 2.0,
        "gain": [1.0, 1.0, 1.0],
    },
    "keymap": {
        "table": "",
        "read_at": "",
    },
}


def _merge(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in incoming.items():
        if key in out and isinstance(out[key], dict) and isinstance(value, dict) and key != "profiles":
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


class Settings:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_dir() / "settings.json"
        self._lock = threading.RLock()
        self.data: dict[str, Any] = copy.deepcopy(DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("settings file is not an object")
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            log.warning("Settings unreadable (%s); starting from defaults", exc)
            try:
                self.path.replace(self.path.with_suffix(".broken.json"))
            except OSError:
                pass
            return
        with self._lock:
            self.data = _merge(DEFAULTS, raw)
            self._repair()

    def _repair(self) -> None:
        profiles = self.data.get("profiles")
        if not isinstance(profiles, dict) or not profiles:
            profiles = {"Default": default_profile()}
        for name, profile in list(profiles.items()):
            if not isinstance(profile, dict):
                profiles[name] = default_profile()
            else:
                profiles[name] = _merge(default_profile(), profile)
        self.data["profiles"] = profiles
        if self.data.get("active_profile") not in profiles:
            self.data["active_profile"] = next(iter(profiles))
        self.data["schema"] = SCHEMA

    def save(self) -> None:
        with self._lock:
            text = json.dumps(self.data, indent=2, sort_keys=True)
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            log.exception("Could not save settings")

    # --- convenience ---------------------------------------------------
    def get(self, section: str, key: str | None = None, default: Any = None) -> Any:
        with self._lock:
            value = self.data.get(section, default)
            if key is None:
                return copy.deepcopy(value)
            if isinstance(value, dict):
                return copy.deepcopy(value.get(key, default))
            return default

    def set(self, section: str, key: str, value: Any) -> None:
        with self._lock:
            self.data.setdefault(section, {})[key] = value

    @property
    def profile_name(self) -> str:
        return self.data["active_profile"]

    def profile(self, name: str | None = None) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self.data["profiles"][name or self.profile_name])

    def update_profile(self, changes: dict[str, Any], name: str | None = None) -> None:
        with self._lock:
            profile = self.data["profiles"][name or self.profile_name]
            for key, value in changes.items():
                profile[key] = copy.deepcopy(value)

    def set_effect_params(self, effect_id: str, values: dict[str, Any]) -> None:
        with self._lock:
            profile = self.data["profiles"][self.profile_name]
            profile.setdefault("effect_params", {})[effect_id] = copy.deepcopy(values)

    def set_reaction_params(self, reaction_id: str, values: dict[str, Any]) -> None:
        with self._lock:
            profile = self.data["profiles"][self.profile_name]
            profile.setdefault("reaction_params", {})[reaction_id] = copy.deepcopy(values)

    def profile_names(self) -> list[str]:
        with self._lock:
            return list(self.data["profiles"])

    def add_profile(self, name: str, source: str | None = None) -> None:
        with self._lock:
            self.data["profiles"][name] = copy.deepcopy(self.data["profiles"][source or self.profile_name])
            self.data["active_profile"] = name

    def rename_profile(self, old: str, new: str) -> None:
        with self._lock:
            profiles = self.data["profiles"]
            renamed = {(new if key == old else key): value for key, value in profiles.items()}
            self.data["profiles"] = renamed
            if self.data["active_profile"] == old:
                self.data["active_profile"] = new

    def delete_profile(self, name: str) -> None:
        with self._lock:
            profiles = self.data["profiles"]
            if len(profiles) <= 1:
                return
            profiles.pop(name, None)
            if self.data["active_profile"] not in profiles:
                self.data["active_profile"] = next(iter(profiles))

    def select_profile(self, name: str) -> None:
        with self._lock:
            if name in self.data["profiles"]:
                self.data["active_profile"] = name
