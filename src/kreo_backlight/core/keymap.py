"""Decode the keyboard's own keymap and map key events back to LEDs.

The Swarm stores what each matrix position sends in a 512-byte table
(128 records x 4 bytes) whose index is also the LED index. Reading it lets
lighting follow remaps made in Kreo's software. For example the key right of
F12 can be set to send Delete, so a Delete press must light that key.

Record layout ``[type, modifiers, key_a, key_b]``:

* type 0, modifiers only: a modifier key (bit 0x01 Left Ctrl ... 0x80 Right Win)
* type 0, one key usage:  a normal key
* type 0, both:           a shortcut, e.g. Ctrl+Win+Left
* type 2:                 a media key (consumer usage in the last two bytes)
* type 13:                the Fn key (sends nothing to the computer)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping

from . import keycodes
from .keycodes import BIT_TO_MODIFIER, consumer
from .layout import KEYS, Key

TABLE_LENGTH = 512
RECORD_COUNT = 128
TABLE_MARKER = b"\x5a\xa5"

TYPE_KEY = 0x00
TYPE_CONSUMER = 0x02
TYPE_FN = 0x0D


@dataclass(frozen=True)
class KeyAction:
    kind: str  # "none", "key", "modifier", "shortcut", "media", "fn", "other"
    mods: int = 0
    codes: tuple[int, ...] = ()

    def describe(self) -> str:
        if self.kind == "key":
            return keycodes.name(self.codes[0])
        if self.kind == "modifier":
            return " + ".join(keycodes.modifier_names(self.mods))
        if self.kind == "shortcut":
            parts = keycodes.modifier_names(self.mods) + [keycodes.name(c) for c in self.codes]
            return " + ".join(parts)
        if self.kind == "media":
            return keycodes.name(self.codes[0])
        if self.kind == "fn":
            return "Fn"
        if self.kind == "other":
            return "Special function"
        return "Nothing"


def parse_record(record: bytes) -> KeyAction:
    kind, mods, key_a, key_b = record[0], record[1], record[2], record[3]
    if kind == TYPE_FN:
        return KeyAction("fn")
    if kind == TYPE_CONSUMER:
        usage = (key_a << 8) | key_b
        return KeyAction("media", codes=(consumer(usage),)) if usage else KeyAction("none")
    if kind != TYPE_KEY:
        return KeyAction("other")
    codes = tuple(code for code in (key_a, key_b) if code)
    if mods and codes:
        return KeyAction("shortcut", mods, codes)
    if mods:
        return KeyAction("modifier", mods)
    if codes:
        return KeyAction("key", 0, codes[:1])
    return KeyAction("none")


def is_valid_table(table: bytes) -> bool:
    return len(table) == TABLE_LENGTH and table[-2:] == TABLE_MARKER


def parse_table(table: bytes) -> dict[int, KeyAction]:
    """Return {matrix/LED index: action} for every assigned record."""
    if not is_valid_table(table):
        raise ValueError("The keymap table is incomplete or unmarked")
    actions: dict[int, KeyAction] = {}
    for index in range(RECORD_COUNT - 1):  # the last record carries the marker
        action = parse_record(table[index * 4 : index * 4 + 4])
        if action.kind != "none":
            actions[index] = action
    return actions


@dataclass
class KeyLookup:
    """Resolve key codes from Windows to physical keys on the board."""

    by_code: dict[int, Key] = field(default_factory=dict)
    shortcuts: list[tuple[int, int, Key]] = field(default_factory=list)  # (mods, code, key)
    actions: dict[str, KeyAction] = field(default_factory=dict)  # key id -> what it sends
    labels: dict[str, str] = field(default_factory=dict)  # key id -> remapped legend
    from_keyboard: bool = False

    @classmethod
    def build(cls, actions: Mapping[int, KeyAction] | None, keys: Iterable[Key] = KEYS) -> "KeyLookup":
        lookup = cls(from_keyboard=actions is not None)
        keys = tuple(keys)
        actions = actions or {}
        for key in keys:
            action = actions.get(key.led)
            if action is None:
                if key.usage:
                    lookup.by_code.setdefault(key.usage, key)
                continue
            lookup.actions[key.id] = action
            if action.kind in ("key", "media"):
                lookup.by_code[action.codes[0]] = key
                if action.kind == "key" and action.codes[0] != key.usage:
                    legend = keycodes.legend(action.codes[0])
                    if legend or action.codes[0] == 0x2C:
                        lookup.labels[key.id] = legend
            elif action.kind == "modifier":
                for bit, usage in BIT_TO_MODIFIER.items():
                    if action.mods & bit:
                        lookup.by_code[usage] = key
            elif action.kind == "shortcut":
                for code in action.codes:
                    lookup.shortcuts.append((action.mods, code, key))
        # Keys whose position now does something else still produce their stock
        # code through the Fn layer (for example Fn+F10 sends F10), so keep the
        # stock code wherever no other key claimed it.
        for key in keys:
            if key.usage and key.usage not in lookup.by_code:
                lookup.by_code[key.usage] = key
        return lookup

    def key_for(self, code: int) -> Key | None:
        return self.by_code.get(code)

    def shortcut_for(self, code: int, mods: int) -> Key | None:
        for need, shortcut_code, key in self.shortcuts:
            if shortcut_code == code and need == mods:
                return key
        return None

    def shortcut_uses_modifier(self, code: int) -> bool:
        bit = keycodes.MODIFIER_BITS.get(code, 0)
        return any(need & bit for need, _, _ in self.shortcuts)

    def remapped_keys(self) -> list[tuple[Key, KeyAction]]:
        """Keys whose action differs from the stock layout, for display."""
        changed = []
        for key in KEYS:
            action = self.actions.get(key.id)
            if action is None:
                continue
            stock = key.usage
            if action.kind == "key" and action.codes[0] == stock:
                continue
            if action.kind == "modifier" and keycodes.MODIFIER_BITS.get(stock) == action.mods:
                continue
            if action.kind == "fn" and key.id == "fn":
                continue
            changed.append((key, action))
        return changed
