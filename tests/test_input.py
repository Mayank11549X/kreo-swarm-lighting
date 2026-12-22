import unittest
from pathlib import Path

from tests import SRC  # noqa: F401

from kreo_backlight.core.keymap import KeyLookup, parse_table
from kreo_backlight.engine.input import KeyRouter, is_kreo_device

FIXTURE = Path(__file__).parent / "fixtures" / "swarm_keymap.hex"
LCTRL, LWIN, L, LEFT, A = 0xE0, 0xE3, 0x0F, 0x50, 0x04


class RouterTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.down = set()
        self.router = KeyRouter(lambda kind, key: self.events.append((kind, key.id)), lambda vk: vk in self.down)
        self.router.set_lookup(KeyLookup.build(parse_table(bytes.fromhex(FIXTURE.read_text().strip()))))

    def test_plain_key(self):
        self.router.key_event(A, True, 0.0)
        self.router.key_event(A, False, 0.1)
        self.assertEqual(self.events, [("press", "a"), ("release", "a")])

    def test_auto_repeat_is_ignored(self):
        for t in (0.0, 0.5, 0.53, 0.56):
            self.router.key_event(A, True, t)
        self.assertEqual(self.events, [("press", "a")])

    def test_shortcut_key_lights_itself(self):
        # F5 sends Win+L in one report: light F5, not Win and L.
        self.router.key_event(LWIN, True, 0.000)
        self.router.key_event(L, True, 0.001)
        self.router.poll(0.1)
        self.router.key_event(L, False, 0.2)
        self.router.key_event(LWIN, False, 0.2)
        self.assertEqual(self.events, [("press", "f5"), ("release", "f5")])

    def test_shortcut_with_two_modifiers(self):
        # F3 sends Ctrl+Win+Left.
        for code in (LCTRL, LWIN, LEFT):
            self.router.key_event(code, True, 0.0)
        self.assertEqual(self.events, [("press", "f3")])

    def test_modifier_typed_alone_still_lights(self):
        self.router.key_event(LWIN, True, 0.0)
        self.router.poll(0.01)
        self.assertEqual(self.events, [])  # waiting to see if a shortcut follows
        self.router.poll(0.05)
        self.assertEqual(self.events, [("press", "lwin")])

    def test_slow_human_combo_is_not_a_shortcut(self):
        self.router.key_event(LWIN, True, 0.0)
        self.router.poll(0.2)
        self.router.key_event(L, True, 0.25)
        self.router.poll(0.4)
        self.assertEqual(self.events, [("press", "lwin"), ("press", "l")])

    def test_quick_tap_of_waiting_key(self):
        self.router.key_event(L, True, 0.0)
        self.router.key_event(L, False, 0.01)
        self.assertEqual(self.events, [("press", "l"), ("release", "l")])

    def test_lost_release_is_recovered(self):
        self.router.key_event(A, True, 0.0, vkey=0x41)
        self.down.add(0x41)
        self.router.poll(3.0)
        self.assertEqual(self.events, [("press", "a")])  # still really held
        self.down.clear()
        self.router.poll(3.6)
        self.assertEqual(self.events[-1], ("release", "a"))

    def test_release_all(self):
        self.router.key_event(A, True, 0.0)
        self.router.release_all()
        self.assertEqual(self.events[-1], ("release", "a"))
        self.assertEqual(self.router.held, {})

    def test_device_names(self):
        self.assertTrue(is_kreo_device(r"\\?\HID#VID_258A&PID_010C&MI_00#7&abc&0&0000#{884b96c3}"))
        self.assertTrue(is_kreo_device(r"\\?\HID#VID_3554&PID_FA09&MI_01&Col04#8&123#{884b96c3}"))
        self.assertFalse(is_kreo_device(r"\\?\HID#VID_06CB&PID_CFE4&Col01#5&1#{884b96c3}"))


if __name__ == "__main__":
    unittest.main()
