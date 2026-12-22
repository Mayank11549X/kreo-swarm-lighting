"""Physical layout of the Kreo Swarm: 82 keys, a volume knob, 126 LED slots.

Every LED index below was checked on a real Swarm (Dec 2026) with live test
patterns and against the keyboard's own keymap table, which uses the same
index for each key. The left and centre of the board follow the
``column * 6 + row`` matrix shared with the AULA F75, but the right-hand side
does not: for example Up is 88 and Right is 95 here, where the F75 uses 82
and 89. LEDs 70, 71, 77, 85-87 and 90 do not exist on the Swarm.

Positions are in key units (1u = one standard keycap), measured from the
top-left corner. The function row sits a quarter unit above the rest.
"""

from __future__ import annotations

from dataclasses import dataclass

LED_COUNT = 126

BOARD_WIDTH = 16.25
BOARD_HEIGHT = 6.25

# The knob sits above the right-hand column, right of the key after F12.
KNOB_CENTER = (15.75, 0.5)
KNOB_DIAMETER = 0.92


@dataclass(frozen=True)
class Key:
    id: str
    label: str
    x: float
    y: float
    w: float
    led: int
    usage: int  # HID keyboard usage the stock firmware sends (0 = none, e.g. Fn)
    row: int
    h: float = 1.0

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


def _row_y(row: int) -> float:
    return 0.0 if row == 0 else 0.25 + row


def _build() -> tuple[Key, ...]:
    keys: list[Key] = []

    def add(key_id: str, label: str, x: float, row: int, led: int, usage: int, w: float = 1.0) -> None:
        keys.append(Key(key_id, label, x, _row_y(row), w, led, usage, row))

    # Row 0: Esc, F1-F12 in three groups, the key right of F12 (stock: PrtSc).
    add("esc", "Esc", 0.0, 0, 0, 0x29)
    f_x = (1.25, 2.25, 3.25, 4.25, 5.5, 6.5, 7.5, 8.5, 9.75, 10.75, 11.75, 12.75)
    for n, x in enumerate(f_x):
        add(f"f{n + 1}", f"F{n + 1}", x, 0, 12 + n * 6, 0x3A + n)
    add("prtsc", "PrtSc", 14.0, 0, 84, 0x46)

    # Row 1: number row and the key above PgUp (stock: Delete).
    add("grave", "`", 0.0, 1, 1, 0x35)
    for n in range(10):
        label = str((n + 1) % 10)
        usage = 0x27 if label == "0" else 0x1E + n
        add(f"d{label}", label, 1.0 + n, 1, 7 + n * 6, usage)
    add("minus", "-", 11.0, 1, 67, 0x2D)
    add("equal", "=", 12.0, 1, 73, 0x2E)
    add("backspace", "Backspace", 13.0, 1, 79, 0x2A, w=2.0)
    add("delete", "Del", 15.25, 1, 91, 0x4C)

    # Row 2
    add("tab", "Tab", 0.0, 2, 2, 0x2B, w=1.5)
    for n, (char, usage) in enumerate(zip("QWERTYUIOP", (0x14, 0x1A, 0x08, 0x15, 0x17, 0x1C, 0x18, 0x0C, 0x12, 0x13))):
        add(char.lower(), char, 1.5 + n, 2, 8 + n * 6, usage)
    add("lbracket", "[", 11.5, 2, 68, 0x2F)
    add("rbracket", "]", 12.5, 2, 74, 0x30)
    add("backslash", "\\", 13.5, 2, 80, 0x31, w=1.5)
    add("pgup", "PgUp", 15.25, 2, 92, 0x4B)

    # Row 3
    add("caps", "Caps", 0.0, 3, 3, 0x39, w=1.75)
    for n, (char, usage) in enumerate(zip("ASDFGHJKL", (0x04, 0x16, 0x07, 0x09, 0x0A, 0x0B, 0x0D, 0x0E, 0x0F))):
        add(char.lower(), char, 1.75 + n, 3, 9 + n * 6, usage)
    add("semicolon", ";", 10.75, 3, 63, 0x33)
    add("quote", "'", 11.75, 3, 69, 0x34)
    add("enter", "Enter", 12.75, 3, 81, 0x28, w=2.25)
    add("pgdn", "PgDn", 15.25, 3, 93, 0x4E)

    # Row 4
    add("lshift", "Shift", 0.0, 4, 4, 0xE1, w=2.25)
    for n, (char, usage) in enumerate(zip("ZXCVBNM", (0x1D, 0x1B, 0x06, 0x19, 0x05, 0x11, 0x10))):
        add(char.lower(), char, 2.25 + n, 4, 10 + n * 6, usage)
    add("comma", ",", 9.25, 4, 52, 0x36)
    add("period", ".", 10.25, 4, 58, 0x37)
    add("slash", "/", 11.25, 4, 64, 0x38)
    add("rshift", "Shift", 12.25, 4, 82, 0xE5, w=1.75)
    add("up", "\u2191", 14.25, 4, 88, 0x52)
    add("end", "End", 15.25, 4, 94, 0x4D)

    # Row 5
    add("lctrl", "Ctrl", 0.0, 5, 5, 0xE0, w=1.25)
    add("lwin", "Win", 1.25, 5, 11, 0xE3, w=1.25)
    add("lalt", "Alt", 2.5, 5, 17, 0xE2, w=1.25)
    add("space", "", 3.75, 5, 35, 0x2C, w=6.25)
    add("ralt", "Alt", 10.0, 5, 53, 0xE6)
    add("fn", "Fn", 11.0, 5, 59, 0)
    add("rctrl", "Ctrl", 12.0, 5, 65, 0xE4)
    add("left", "\u2190", 13.25, 5, 83, 0x50)
    add("down", "\u2193", 14.25, 5, 89, 0x51)
    add("right", "\u2192", 15.25, 5, 95, 0x4F)
    return tuple(keys)


KEYS: tuple[Key, ...] = _build()
KEY_BY_ID: dict[str, Key] = {key.id: key for key in KEYS}
KEY_BY_LED: dict[int, Key] = {key.led: key for key in KEYS}
KNOB_LED = 90  # the knob has a matrix slot (its press sends Mute) but no LED


def _edge_ring() -> tuple[int, ...]:
    """Indices into KEYS around the outside of the board, clockwise from Esc."""
    top = [i for i, k in enumerate(KEYS) if k.row == 0]
    right = [KEYS.index(KEY_BY_ID[k]) for k in ("delete", "pgup", "pgdn", "end")]
    bottom = [i for i, k in enumerate(KEYS) if k.row == 5]
    left = [KEYS.index(KEY_BY_ID[k]) for k in ("lshift", "caps", "tab", "grave")]
    top.sort(key=lambda i: KEYS[i].cx)
    bottom.sort(key=lambda i: -KEYS[i].cx)
    return tuple(top + right + bottom + left)


EDGE_RING: tuple[int, ...] = _edge_ring()


def validate() -> None:
    """Fail fast if the table above is edited into an inconsistent state."""
    leds = [k.led for k in KEYS]
    if len(set(leds)) != len(leds):
        raise AssertionError("Two keys share an LED")
    if any(not 0 <= led < LED_COUNT for led in leds):
        raise AssertionError("LED index out of range")
    ids = [k.id for k in KEYS]
    if len(set(ids)) != len(ids):
        raise AssertionError("Duplicate key id")


validate()
