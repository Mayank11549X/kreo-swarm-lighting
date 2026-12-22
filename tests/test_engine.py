import json
import math
import tempfile
import unittest
from pathlib import Path

from tests import SRC  # noqa: F401

from kreo_backlight.core.layout import KEY_BY_ID, KEYS
from kreo_backlight.engine.effects import AMBIENT
from kreo_backlight.engine.engine import build_lut, encode_frame
from kreo_backlight.engine.params import Param, resolve
from kreo_backlight.engine.reactions import REACTIONS, RIPPLE_STYLES, Ripples
from kreo_backlight.settings import Settings


class EffectTests(unittest.TestCase):
    def test_every_effect_renders_sane_values(self):
        for cls in AMBIENT:
            with self.subTest(effect=cls.id):
                effect = cls()
                frame = [[0.0, 0.0, 0.0] for _ in KEYS]
                for i in range(90):
                    effect.render((i + 1) / 30, 1 / 30, frame)
                for r, g, b in frame:
                    for v in (r, g, b):
                        self.assertTrue(math.isfinite(v))
                        self.assertGreaterEqual(v, -1e-6)
                        self.assertLessEqual(v, 1.2)

    def test_changing_settings_keeps_running(self):
        for cls in AMBIENT:
            effect = cls()
            frame = [[0.0, 0.0, 0.0] for _ in KEYS]
            effect.render(0.1, 0.1, frame)
            effect.update({p.key: p.default for p in cls.params})
            effect.render(0.2, 0.1, frame)

    def test_every_reaction_draws_and_fades(self):
        for cls in REACTIONS:
            with self.subTest(reaction=cls.id):
                reaction = cls()
                frame = [[0.1, 0.1, 0.1] for _ in KEYS]
                reaction.press(10, 0.0)
                reaction.apply(0.05, 0.05, frame)
                reaction.release(10, 0.1)
                for i in range(300):
                    reaction.apply(0.1 + i / 30, 1 / 30, frame)
                if cls.id not in ("none", "heatmap"):
                    self.assertFalse(reaction.active, "should fade out completely")

    def test_every_ripple_style(self):
        for style in RIPPLE_STYLES:
            with self.subTest(style=style.id):
                reaction = Ripples({"style": style.id, "rate": 2.5, "reach": 18})
                frame = [[0.2, 0.2, 0.2] for _ in KEYS]
                peak = 0.0
                for i in range(8):  # a burst of typing
                    reaction.press(i * 9 % len(KEYS), i * 0.05)
                for i in range(240):
                    reaction.apply(i / 30, 1 / 30, frame)
                    if i == 6:
                        peak = max(max(f) for f in frame)
                    for f in frame:
                        for v in f:
                            self.assertTrue(math.isfinite(v) and -1e-6 <= v <= 1.2)
                    for i_key in range(len(KEYS)):
                        reaction.release(i_key, i / 30)
                self.assertGreater(peak, 0.5, "ripples should be clearly visible")
                self.assertFalse(reaction.active, "should fade out completely")

    def test_reaction_brightness(self):
        frame_full = [[0.0, 0.0, 0.0] for _ in KEYS]
        frame_dim = [[0.0, 0.0, 0.0] for _ in KEYS]
        for frame, strength in ((frame_full, 1.0), (frame_dim, 0.3)):
            reaction = Ripples({"style": "fire", "strength": strength})
            reaction.rng.seed(1)
            reaction.press(30, 0.0)
            reaction.apply(0.03, 0.03, frame)
        self.assertAlmostEqual(max(map(max, frame_dim)), max(map(max, frame_full)) * 0.3, places=2)

    def test_param_coercion(self):
        slider = Param("speed", "Speed", "slider", 1.0, 0.1, 3.0)
        self.assertEqual(slider.coerce(9), 3.0)
        self.assertEqual(slider.coerce("x"), 1.0)
        color = Param("c", "C", "color", "#ffffff")
        self.assertEqual(color.coerce("#ABCDEF"), "#abcdef")
        self.assertEqual(color.coerce("nope"), "#ffffff")
        self.assertEqual(resolve((slider,), {}), {"speed": 1.0})


class EncodingTests(unittest.TestCase):
    def test_leds_land_at_their_index(self):
        frame = [[0.0, 0.0, 0.0] for _ in KEYS]
        up = KEYS.index(KEY_BY_ID["up"])
        frame[up] = [1.0, 0.5, 0.0]
        luts = [build_lut(1.0, 1.0)] * 3
        out = encode_frame(frame, 1.0, luts)
        self.assertEqual(len(out), 378)
        self.assertEqual(tuple(out[88 * 3: 88 * 3 + 3]), (255, 128, 0))
        self.assertEqual(sum(out) - sum(out[88 * 3: 88 * 3 + 3]), 0)

    def test_brightness_and_gamma(self):
        frame = [[1.0, 1.0, 1.0] for _ in KEYS]
        self.assertEqual(max(encode_frame(frame, 0.0, [build_lut(2.0, 1.0)] * 3)), 0)
        half = encode_frame(frame, 0.5, [build_lut(2.0, 1.0)] * 3)
        self.assertEqual(half[0], round(255 * 0.25))
        dim_red = encode_frame(frame, 1.0, [build_lut(1.0, 0.5), build_lut(1.0, 1.0), build_lut(1.0, 1.0)])
        self.assertEqual(tuple(dim_red[:3]), (128, 255, 255))


class SettingsTests(unittest.TestCase):
    def test_roundtrip_and_profiles(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            settings = Settings(path)
            settings.update_profile({"effect": "fire", "brightness": 0.5})
            settings.add_profile("Night")
            settings.update_profile({"effect": "starlight"})
            settings.save()
            again = Settings(path)
            self.assertEqual(again.profile_name, "Night")
            self.assertEqual(again.profile("Default")["effect"], "fire")
            self.assertEqual(again.profile()["effect"], "starlight")
            again.rename_profile("Night", "Late")
            self.assertEqual(again.profile_name, "Late")
            again.delete_profile("Late")
            self.assertEqual(again.profile_names(), ["Default"])
            again.delete_profile("Default")  # the last profile can't be deleted
            self.assertEqual(again.profile_names(), ["Default"])

    def test_broken_file_falls_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_text("{not json", encoding="utf-8")
            settings = Settings(path)
            self.assertEqual(settings.profile()["effect"], "aurora")
            self.assertTrue((Path(folder) / "settings.broken.json").exists())

    def test_partial_file_is_completed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_text(json.dumps({"profiles": {"Mine": {"effect": "rain"}}, "power": {"idle_minutes": 5}}))
            settings = Settings(path)
            self.assertEqual(settings.profile_name, "Mine")
            self.assertEqual(settings.profile()["reaction"], "ripples")
            self.assertEqual(settings.get("power", "idle_minutes"), 5)
            self.assertTrue(settings.get("power", "off_when_locked"))


if __name__ == "__main__":
    unittest.main()
