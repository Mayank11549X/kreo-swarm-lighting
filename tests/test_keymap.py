import unittest
from pathlib import Path

from tests import SRC  # noqa: F401  (puts src on the path)

from kreo_backlight.core import keycodes
from kreo_backlight.core.keymap import KeyLookup, is_valid_table, parse_record, parse_table
from kreo_backlight.core.layout import EDGE_RING, KEY_BY_ID, KEY_BY_LED, KEYS

FIXTURE = Path(__file__).parent / "fixtures" / "swarm_keymap.hex"


def table() -> bytes:
    return bytes.fromhex(FIXTURE.read_text().strip())


class LayoutTests(unittest.TestCase):
    def test_verified_leds(self):
        # Checked on a real Swarm with live test patterns.
        expected = {
            "esc": 0, "f12": 78, "prtsc": 84, "delete": 91, "pgup": 92, "pgdn": 93, "end": 94,
            "rshift": 82, "up": 88, "left": 83, "down": 89, "right": 95, "ralt": 53, "fn": 59, "rctrl": 65,
        }
        for key_id, led in expected.items():
            self.assertEqual(KEY_BY_ID[key_id].led, led, key_id)

    def test_missing_leds_are_unused(self):
        for led in (70, 71, 77, 85, 86, 87, 90):
            self.assertNotIn(led, KEY_BY_LED)

    def test_counts(self):
        self.assertEqual(len(KEYS), 82)
        self.assertEqual(len(set(EDGE_RING)), len(EDGE_RING))


class KeymapTests(unittest.TestCase):
    def test_fixture_is_valid(self):
        self.assertTrue(is_valid_table(table()))
        self.assertFalse(is_valid_table(table()[:-2] + b"\x00\x00"))
        with self.assertRaises(ValueError):
            parse_table(b"\x00" * 100)

    def test_records(self):
        self.assertEqual(parse_record(bytes((0, 0, 0, 0x04))).kind, "key")
        self.assertEqual(parse_record(bytes((0, 0x09, 0, 0x50))).kind, "shortcut")
        self.assertEqual(parse_record(bytes((0, 0x01, 0, 0))).kind, "modifier")
        self.assertEqual(parse_record(bytes((2, 0, 0, 0xCD))).codes, (keycodes.consumer(0xCD),))
        self.assertEqual(parse_record(bytes((0x0D, 0, 0, 0))).kind, "fn")
        self.assertEqual(parse_record(bytes(4)).kind, "none")

    def test_users_remaps(self):
        lookup = KeyLookup.build(parse_table(table()))
        remapped = {key.id: action.describe() for key, action in lookup.remapped_keys()}
        self.assertEqual(remapped["prtsc"], "Delete")
        self.assertEqual(remapped["delete"], "Print Screen")
        self.assertEqual(remapped["f3"], "Ctrl + Win + Left")
        self.assertEqual(remapped["f4"], "Ctrl + Win + Right")
        self.assertEqual(remapped["f5"], "Win + L")
        self.assertEqual(remapped["f11"], "Play/pause")
        self.assertEqual(lookup.labels, {"prtsc": "Del", "delete": "PrtSc"})

    def test_codes_find_the_physical_key(self):
        lookup = KeyLookup.build(parse_table(table()))
        self.assertEqual(lookup.key_for(0x4C).id, "prtsc")   # Delete comes from the key right of F12
        self.assertEqual(lookup.key_for(0x46).id, "delete")  # Print Screen from the key above Page Up
        self.assertEqual(lookup.key_for(keycodes.consumer(0xB5)).id, "f12")
        self.assertEqual(lookup.key_for(0x43).id, "f10")     # Fn+F10 still sends F10
        self.assertEqual(lookup.key_for(0x50).id, "left")
        self.assertIsNone(lookup.key_for(keycodes.consumer(0xE2)))  # the knob has no light

    def test_standard_layout_without_a_table(self):
        lookup = KeyLookup.build(None)
        self.assertFalse(lookup.from_keyboard)
        self.assertEqual(lookup.key_for(0x46).id, "prtsc")
        self.assertEqual(lookup.key_for(0x4C).id, "delete")
        self.assertEqual(lookup.shortcuts, [])


class ScancodeTests(unittest.TestCase):
    def test_extended_and_plain(self):
        self.assertEqual(keycodes.usage_from_scancode(0x1E, False), 0x04)  # A
        self.assertEqual(keycodes.usage_from_scancode(0x4B, True), 0x50)  # Left arrow
        self.assertEqual(keycodes.usage_from_scancode(0x4B, False), 0x5C)  # keypad 4, not Left
        self.assertEqual(keycodes.usage_from_scancode(0x1C, False), 0x28)  # Enter
        self.assertEqual(keycodes.usage_from_scancode(0x22, True), keycodes.consumer(0xCD))  # Play/pause
        self.assertEqual(keycodes.usage_from_scancode(0, False, vkey=0x2E), 0x4C)  # Delete, by virtual key

    def test_fake_shift_ignored(self):
        self.assertIsNone(keycodes.usage_from_scancode(0x2A, True))

    def test_pause(self):
        self.assertEqual(keycodes.usage_from_scancode(0x1D, False, e1=True), 0x48)


if __name__ == "__main__":
    unittest.main()
