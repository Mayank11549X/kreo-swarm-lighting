"""Typing reactions: light drawn over the running effect when keys are pressed.

Distances use real key positions (in key widths), so ripples are round on
the staggered layout instead of stretched along the switch matrix.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any, ClassVar, Mapping, Sequence

from ..core.color import RGB, Gradient, hex_to_rgb, hsv, mix, palette_colors, rainbow_gradient, smoothstep
from ..core.noise import noise3
from ..core.layout import BOARD_WIDTH, KEYS, Key
from .params import Param, palette, reaction_color_params, resolve

GOLDEN = 0.6180339887


class Reaction:
    id: ClassVar[str] = ""
    name: ClassVar[str] = ""
    description: ClassVar[str] = ""
    params: ClassVar[tuple[Param, ...]] = ()
    colorful: ClassVar[bool] = True

    BLEND = Param(
        "blend", "Mix with the effect", "choice", "over",
        choices=(("over", "Cover it"), ("add", "Add light")),
        help="Cover replaces the effect's colour; add brightens it.",
    )

    STRENGTH = Param(
        "strength", "Brightness", "slider", 1.0, 0.1, 1.0, 0.05,
        help="How bright the reaction is compared with the effect underneath.",
    )

    def __init__(self, values: Mapping[str, Any] | None = None, keys: Sequence[Key] = KEYS) -> None:
        self.keys = tuple(keys)
        self.n = len(self.keys)
        self.values = resolve(self.all_params(), values)
        self.rng = random.Random()
        self.hue = self.rng.random()
        self.palette_index = 0
        self.over = [[0.0, 0.0, 0.0] for _ in range(self.n)]  # premultiplied colour
        self.alpha = [0.0] * self.n
        self.configure()

    @classmethod
    def all_params(cls) -> tuple[Param, ...]:
        return cls.params + ((cls.STRENGTH, cls.BLEND) if cls.params else ())

    def update(self, values: Mapping[str, Any]) -> None:
        self.values = resolve(self.all_params(), {**self.values, **values})
        self.configure()

    def configure(self) -> None:
        self.colors = palette_colors(self.values.get("palette") or [])
        try:
            self.single = hex_to_rgb(self.values.get("color", "#ffffff"))
        except ValueError:
            self.single = (1.0, 1.0, 1.0)

    def pick_color(self, key: Key) -> RGB:
        mode = self.values.get("mode", "single")
        if mode == "rainbow":
            return hsv(key.cx / BOARD_WIDTH * 0.85)
        if mode == "cycle":
            self.hue = (self.hue + GOLDEN) % 1.0
            return hsv(self.hue)
        if mode == "palette":
            self.palette_index += 1
            return self.colors[self.palette_index % len(self.colors)]
        return self.single

    @property
    def active(self) -> bool:
        return False

    def press(self, index: int, t: float) -> None:
        pass

    def release(self, index: int, t: float) -> None:
        pass

    def clear(self) -> None:
        pass

    def draw(self, t: float, dt: float) -> None:
        """Fill self.over (colour x alpha) and self.alpha for this frame."""

    def apply(self, t: float, dt: float, frame: list[list[float]]) -> None:
        if not self.active:
            return
        over = self.over
        alpha = self.alpha
        for i in range(self.n):
            alpha[i] = 0.0
            o = over[i]
            o[0] = o[1] = o[2] = 0.0
        self.draw(t, dt)
        add = self.values.get("blend") == "add"
        k_strength = float(self.values.get("strength", 1.0))
        for i in range(self.n):
            a = alpha[i]
            if a <= 0.002:
                continue
            if a > 1.0:
                a = 1.0
            o = over[i]
            if k_strength < 1.0:
                a *= k_strength
                o = (o[0] * k_strength, o[1] * k_strength, o[2] * k_strength)
            f = frame[i]
            if add:
                f[0] += o[0]
                f[1] += o[1]
                f[2] += o[2]
            else:
                k = 1.0 - a
                f[0] = f[0] * k + o[0]
                f[1] = f[1] * k + o[1]
                f[2] = f[2] * k + o[2]

    def _deposit(self, i: int, c: RGB, a: float) -> None:
        """Add light to key i, blending colours where several waves overlap."""
        if a <= 0.0:
            return
        old = self.alpha[i]
        total = old + a
        if total > 1.0:
            # Keep the strongest colour dominant when many waves stack up.
            scale = (1.0 - old) / a if old < 1.0 else 0.0
            a *= max(scale, 0.0)
            total = old + a
        o = self.over[i]
        o[0] += c[0] * a
        o[1] += c[1] * a
        o[2] += c[2] * a
        self.alpha[i] = total


def _distances(keys: Sequence[Key]) -> list[list[float]]:
    return [[math.hypot(a.cx - b.cx, (a.cy - b.cy) * 1.05) for b in keys] for a in keys]


class NoReaction(Reaction):
    id = "none"
    name = "None"
    description = "Typing doesn't change the lights."
    colorful = False


class Glow(Reaction):
    id = "glow"
    name = "Key glow"
    description = "The key you press lights up, then fades."
    params = (
        *reaction_color_params("single", "#ffffff"),
        Param("fade", "Fade time", "slider", 0.6, 0.1, 3.0, 0.05, display="seconds"),
        Param("hold", "Stay lit while held", "toggle", True),
    )

    def configure(self):
        super().configure()
        if not hasattr(self, "level"):
            self.level = [0.0] * self.n
            self.color_of: list[RGB] = [(1.0, 1.0, 1.0)] * self.n
            self.held: set[int] = set()

    @property
    def active(self):
        return bool(self.held) or any(v > 0.0 for v in self.level)

    def press(self, index, t):
        self.level[index] = 1.0
        self.color_of[index] = self.pick_color(self.keys[index])
        self.held.add(index)

    def release(self, index, t):
        self.held.discard(index)

    def clear(self):
        self.held.clear()
        self.level = [0.0] * self.n

    def draw(self, t, dt):
        decay = dt / self.values["fade"]
        hold = self.values["hold"]
        for i in range(self.n):
            v = self.level[i]
            if v <= 0.0:
                continue
            if not (hold and i in self.held):
                v -= decay
                self.level[i] = v = max(0.0, v)
            if v > 0.0:
                self._deposit(i, self.color_of[i], v * v * (3.0 - 2.0 * v))


class _Waves(Reaction):
    """Shared code for reactions that spread out from the pressed key."""

    LIMIT = 28

    def configure(self):
        super().configure()
        if not hasattr(self, "waves"):
            self.waves: list[list[Any]] = []  # [origin index, start time, colour]
            self.distance = _distances(self.keys)

    @property
    def active(self):
        return bool(self.waves)

    def press(self, index, t):
        self.waves.append([index, t, self.pick_color(self.keys[index])])
        if len(self.waves) > self.LIMIT:
            del self.waves[0]

    def clear(self):
        self.waves.clear()


@dataclass(frozen=True)
class RippleStyle:
    """A hand-tuned ripple look. Only speed, brightness and distance are user settings."""

    id: str
    name: str
    colors: tuple[str, ...]  # crest -> tail
    speed: float = 9.0  # key widths per second at 1x
    front: float = 0.5  # softness of the leading edge
    tail: float = 1.1  # length of the trailing glow
    impact: str = "#ffffff"  # flash on the pressed key
    echoes: int = 0  # extra rings following the first
    echo_gap: float = 0.16  # seconds between rings
    echo_fade: float = 0.5
    flicker: float = 0.0  # smooth flame-like flicker depth
    crackle: float = 0.0  # fast electric crackle depth
    shimmer: float = 0.0  # brightness drifting around the ring
    sparkle: float = 0.0  # glints left in the trail
    sparkle_color: str = "#ffffff"
    embers: float = 0.0  # glow left behind after the ring passes
    ember_time: float = 1.2
    ember_colors: tuple[str, ...] = ()
    trough: float = 0.0  # darkness behind the ring (pushes the effect away)
    hue: str = ""  # "angle": rainbow around the ring, "press": new hue each press, "pairs": cycle colour pairs
    pairs: tuple[tuple[str, str], ...] = ()


RIPPLE_STYLES: tuple[RippleStyle, ...] = (
    RippleStyle("water", "Water", ("#6af2ff", "#00b8ff", "#0058ff", "#2410b0"), speed=8.5, tail=1.1,
                impact="#e6fcff", echoes=2, echo_gap=0.2, echo_fade=0.5, shimmer=0.2),
    RippleStyle("fire", "Fire", ("#ffd040", "#ff8a00", "#ff3a00", "#b00000"), speed=7.0, front=0.6, tail=1.5,
                impact="#fff6d8", flicker=0.5, embers=0.75, ember_time=1.3,
                ember_colors=("#ffb000", "#ff4a00", "#b00000", "#3a0000")),
    RippleStyle("lava", "Lava", ("#ffd65c", "#ff6a00", "#d81c00", "#6a0800"), speed=4.0, front=0.8, tail=2.0,
                impact="#ffe08a", flicker=0.2, shimmer=0.55, embers=0.85, ember_time=2.6,
                ember_colors=("#ff8a00", "#e02a00", "#8a0a00", "#300000")),
    RippleStyle("frost", "Frost", ("#c8f6ff", "#5ad0ff", "#1f8cff", "#2a3cff"), speed=9.5, front=0.42, tail=1.0,
                impact="#ffffff", sparkle=0.6, embers=0.35, ember_time=1.6,
                ember_colors=("#a8ecff", "#3a8cff", "#1a2aa0")),
    RippleStyle("electric", "Electric", ("#b49cff", "#7a4cff", "#4a18ff", "#2a00c0"), speed=14.0, front=0.5,
                tail=1.0, impact="#ffffff", crackle=0.5, echoes=1, echo_gap=0.12, echo_fade=0.6),
    RippleStyle("neon", "Neon", ("#ff2bd6", "#b040ff", "#00e5ff", "#00e5ff"), speed=9.0, front=0.38, tail=1.6,
                impact="#ffb8f2", shimmer=0.12),
    RippleStyle("rainbow", "Rainbow", ("#ffffff",), speed=9.0, tail=1.2, impact="#ffffff", echoes=1,
                echo_gap=0.2, echo_fade=0.5, hue="angle"),
    RippleStyle("spectrum", "Spectrum", ("#ffffff",), speed=9.0, tail=1.2, impact="#ffffff", hue="press"),
    RippleStyle("aurora", "Aurora", ("#7dffc4", "#00e0a0", "#00a8ff", "#7a3dff", "#c83dff"), speed=6.0,
                front=0.8, tail=2.0, impact="#c8ffe8", shimmer=0.5),
    RippleStyle("sunset", "Sunset", ("#ffc040", "#ff7a2a", "#ff2d6e", "#9b2bff"), speed=8.0, tail=1.5,
                impact="#fff0c8", shimmer=0.3, echoes=1, echo_gap=0.22, echo_fade=0.4),
    RippleStyle("toxic", "Toxic", ("#c8ff3a", "#7dff00", "#2fd400", "#0a6a00"), speed=8.0, tail=1.2,
                impact="#f6ffc0", sparkle=0.45, sparkle_color="#e8ff60", embers=0.35, ember_time=1.2,
                ember_colors=("#7dff00", "#1fa000", "#063a00")),
    RippleStyle("galaxy", "Galaxy", ("#e07aff", "#b040ff", "#5a28ff", "#1a1490"), speed=7.0, tail=1.5,
                impact="#ffe6ff", sparkle=0.7, embers=0.3, ember_time=1.6,
                ember_colors=("#8a3dff", "#3a1aa0", "#120a50")),
    RippleStyle("shockwave", "Shockwave", ("#ffffff", "#d8f0ff", "#8ac4ff"), speed=15.0, front=0.55, tail=0.8,
                impact="#ffffff", trough=0.85),
    RippleStyle("sonar", "Sonar", ("#60ff90", "#20ff60", "#00a040"), speed=8.0, front=0.4, tail=0.8,
                impact="#d0ffe0", echoes=2, echo_gap=0.3, echo_fade=0.55, embers=0.3, ember_time=1.8,
                ember_colors=("#20ff60", "#007a2a", "#002a0e")),
    RippleStyle("candy", "Candy", ("#ff7ac0", "#c890ff"), speed=9.0, tail=1.3, impact="#ffe0f4", hue="pairs",
                pairs=(("#ff7ac0", "#a98bff"), ("#7af0ff", "#7a9cff"), ("#ffd08a", "#ff7aa8"),
                       ("#a8ff9a", "#3ad8c8"), ("#fff27a", "#ff9a6a"))),
    RippleStyle("custom", "Your colours", ("#ffffff",), speed=9.0, tail=1.3, impact="#ffffff"),
)
RIPPLE_STYLES_BY_ID = {style.id: style for style in RIPPLE_STYLES}


def _hash01(a: int, b: int) -> float:
    """Repeatable pseudo-random number in 0..1 for (a, b)."""
    h = (a * 374761393 + b * 668265263) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return (h ^ (h >> 16)) / 4294967295.0


def style_swatch(style: RippleStyle) -> tuple[str, ...]:
    if style.hue in ("angle", "press"):
        return ("#ff2a55", "#ffd000", "#30ff60", "#00d0ff", "#7a3dff")
    if style.hue == "pairs":
        return tuple(c for pair in style.pairs[:3] for c in pair)
    return style.colors


class Ripples(_Waves):
    id = "ripples"
    name = "Ripples"
    description = "Rings of light spread out from each key you press. Each style has its own colours and character."
    params = (
        Param("style", "Style", "choice", "fire", choices=tuple((s.id, s.name) for s in RIPPLE_STYLES),
              swatches=tuple(style_swatch(s) for s in RIPPLE_STYLES),
              help="Pick a style to see a ripple. Click any key in the picture to send another."),
        palette("palette", "Your colours", "Aurora", show_if=("style", ("custom",)),
                help="The first colour leads the ring; the rest trail behind it."),
        Param("rate", "Speed", "slider", 1.0, 0.4, 2.5, 0.05, display="multiplier"),
        Param("reach", "Distance", "slider", 10.0, 3.0, 18.0, 0.5, display="units",
              help="How far a ripple travels before it fades."),
    )
    LIMIT = 48

    def configure(self):
        super().configure()
        style = RIPPLE_STYLES_BY_ID.get(self.values.get("style"), RIPPLE_STYLES[0])
        self.style = style
        if style.id == "custom":
            stops = self.colors
        else:
            stops = [hex_to_rgb(c) for c in style.colors]
        self.ramp = Gradient(stops, size=128)
        self.impact = hex_to_rgb(style.impact) if style.id != "custom" else mix(stops[0], (1.0, 1.0, 1.0), 0.5)
        self.embers_ramp = Gradient([hex_to_rgb(c) for c in style.ember_colors] or stops, size=64)
        self.spark_color = hex_to_rgb(style.sparkle_color)
        self.pair_ramps = [Gradient([hex_to_rgb(a), hex_to_rgb(b)], size=64) for a, b in style.pairs]
        self.rainbow = rainbow_gradient(0.95)
        if not hasattr(self, "ember"):
            self.ember = [0.0] * self.n
            self.twinkles: dict[int, float] = {}
            self.held: set[int] = set()
            self.last_press = -10.0
            self.press_count = 0
            self.angle = [[math.atan2(b.cy - a.cy, b.cx - a.cx) / math.tau for b in self.keys] for a in self.keys]

    @property
    def active(self):
        return bool(self.waves) or bool(self.twinkles) or bool(self.held) or any(e > 0.0 for e in self.ember)

    def press(self, index, t):
        style = self.style
        # Built-in dynamics: a press after a pause makes a big, bright ripple;
        # fast typing makes smaller, softer ones so the board never washes out.
        gap = t - self.last_press
        self.last_press = t
        calm = smoothstep(0.04, 0.55, gap)
        strength = (0.5 + 0.5 * calm) * (0.9 + 0.1 * self.rng.random())
        reach = 0.6 + 0.4 * calm
        self.press_count += 1
        if style.hue == "press":
            self.hue = (self.hue + GOLDEN) % 1.0
            ramp = Gradient([hsv(self.hue), hsv(self.hue + 0.08), hsv(self.hue + 0.16, 1.0, 0.7)], size=64)
        elif style.hue == "pairs" and self.pair_ramps:
            ramp = self.pair_ramps[self.press_count % len(self.pair_ramps)]
        else:
            ramp = None
        seed = self.rng.random() * 50.0
        for k in range(style.echoes + 1):
            self.waves.append([index, t + k * style.echo_gap, strength * style.echo_fade ** k, reach, ramp, seed, k == 0])
        if len(self.waves) > self.LIMIT:
            del self.waves[: len(self.waves) - self.LIMIT]
        self.held.add(index)

    def release(self, index, t):
        self.held.discard(index)

    def clear(self):
        self.waves.clear()
        self.twinkles.clear()
        self.held.clear()
        self.ember = [0.0] * self.n

    def draw(self, t, dt):
        style = self.style
        speed = style.speed * self.values["rate"]
        reach_base = self.values["reach"]
        front = style.front
        tail = style.tail
        tail_end = tail * 2.4
        keys = self.keys
        n = self.n
        ember = self.ember
        trough = [0.0] * n if style.trough else None

        # Glints first, so they sit on top of everything.
        if self.twinkles:
            for i, start in list(self.twinkles.items()):
                x = (t - start) / 0.38
                if x >= 1.0:
                    del self.twinkles[i]
                    continue
                self._deposit(i, self.spark_color, math.sin(math.pi * x) ** 1.5)

        # The pressed key: a white-hot flash that settles into the ring colour.
        for wave in self.waves:
            origin, start, strength, _reach, ramp, _seed, main = wave
            age = t - start
            if main and 0.0 <= age < 0.45:
                crest = (ramp or self.ramp).at(0.0)
                c = mix(self.impact, crest, min(1.0, age / 0.16))
                self._deposit(origin, c, (1.0 - age / 0.45) ** 1.5 * min(1.0, strength + 0.2))

        frame_tick = int(t * 22.0)
        keep = []
        for wave in self.waves:
            origin, start, strength, reach_k, ramp, seed, main = wave
            age = t - start
            if age < 0.0:
                keep.append(wave)
                continue
            reach = reach_base * reach_k
            life = reach / speed
            if age > life + tail_end / speed:
                continue
            keep.append(wave)
            radius = age * speed
            # Full strength while the ring travels, then a smooth fade near the end,
            # losing a little energy as it spreads.
            energy = strength * (1.0 - smoothstep(0.45, 1.0, age / life)) / (1.0 + 0.035 * radius)
            if energy <= 0.01:
                continue
            at = (ramp or self.ramp).at
            row = self.distance[origin]
            angles = self.angle[origin]
            for i in range(n):
                d = row[i]
                x = d - radius
                if x > front * 2.2 or x < -tail_end:
                    continue
                if x >= 0.0:
                    level = math.exp(-(x / front) ** 2)
                    pos = 0.0
                else:
                    level = math.exp(-((-x / tail) ** 1.3))
                    pos = min(1.0, -x / tail_end * 1.15)
                if level < 0.02:
                    continue
                if style.hue == "angle":
                    h = angles[i] + t * 0.12 + seed
                    c = mix(self.rainbow.at(h), self.rainbow.at(h + 0.1), pos) if pos else self.rainbow.at(h)
                    c = (c[0] * (1 - 0.3 * pos), c[1] * (1 - 0.3 * pos), c[2] * (1 - 0.3 * pos))
                else:
                    c = at(pos)
                a = level * energy
                if style.shimmer:
                    ang = angles[i] * math.tau
                    a *= 1.0 - style.shimmer * noise3(math.cos(ang) * 1.6 + seed, math.sin(ang) * 1.6, t * 0.9)
                if style.flicker:
                    a *= 1.0 - style.flicker * noise3(keys[i].cx * 0.8, keys[i].cy * 0.8 + seed, t * 9.0)
                if style.crackle:
                    r = _hash01(i * 7 + int(seed * 100), frame_tick)
                    if r > 0.92:
                        c = mix(c, (1.0, 1.0, 1.0), 0.75)
                        a = min(1.0, a * 1.6)
                    else:
                        a *= 1.0 - style.crackle * r * r
                self._deposit(i, c, a)
                if style.embers and x < 0.0:
                    e = level * energy * style.embers
                    if e > ember[i]:
                        ember[i] = e
                if style.sparkle and x < -0.3 and i not in self.twinkles:
                    if self.rng.random() < dt * 3.5 * style.sparkle * level * energy:
                        self.twinkles[i] = t
                if trough is not None and x < -tail * 0.6:
                    depth = style.trough * energy * math.exp(-((-x - tail * 1.6) / 1.2) ** 2)
                    if depth > trough[i]:
                        trough[i] = depth
        self.waves = keep

        # Held keys keep a soft glow in the ring colour.
        if self.held:
            crest = self.ramp.at(0.15)
            for i in self.held:
                self._deposit(i, crest, 0.4)

        # Embers: what the ring leaves behind, cooling and flickering.
        if style.embers:
            decay = math.exp(-dt / (style.ember_time * 0.45))
            eat = self.embers_ramp.at
            for i in range(n):
                e = ember[i]
                if e <= 0.0:
                    continue
                e *= decay
                if e < 0.01:
                    e = 0.0
                ember[i] = e
                if e > 0.0:
                    wobble = 1.0 - 0.45 * noise3(keys[i].cx * 1.3, keys[i].cy * 1.3, t * 6.0)
                    self._deposit(i, eat(1.0 - min(1.0, e * 1.4)), e * wobble)

        # Shockwave: the dark band behind the ring pushes the effect away.
        if trough is not None:
            for i in range(n):
                if trough[i] > 0.01:
                    self._deposit(i, (0.0, 0.0, 0.0), trough[i])


class Splash(_Waves):
    id = "splash"
    name = "Splash"
    description = "A pool of colour bursts out from the key and fades."
    params = (
        *reaction_color_params("rainbow"),
        Param("size", "Size", "slider", 3.5, 1.0, 10.0, 0.25, display="units"),
        Param("fade", "Fade time", "slider", 0.9, 0.2, 3.0, 0.05, display="seconds"),
    )

    def draw(self, t, dt):
        size = self.values["size"]
        life = self.values["fade"]
        grow = min(0.25, life * 0.35)
        keep = []
        for wave in self.waves:
            origin, start, c = wave
            age = t - start
            if age >= life:
                continue
            keep.append(wave)
            radius = size * (1.0 - (1.0 - min(age / grow, 1.0)) ** 3)
            fade = (1.0 - age / life) ** 1.6
            row = self.distance[origin]
            edge = max(radius, 0.4)
            for i in range(self.n):
                d = row[i]
                if d > edge + 0.6:
                    continue
                body = 1.0 - d / (edge + 0.6)
                self._deposit(i, c, body * fade)
        self.waves = keep


class Sparks(Reaction):
    id = "sparks"
    name = "Sparks"
    description = "Nearby keys flicker like sparks flying off the key."
    params = (
        *reaction_color_params("palette", preset="Fire"),
        Param("count", "Sparks per press", "slider", 6, 2, 16, 1, display="number"),
        Param("spread", "Spread", "slider", 2.6, 1.0, 6.0, 0.1, display="units"),
    )

    def configure(self):
        super().configure()
        if not hasattr(self, "sparks"):
            self.sparks: list[tuple[int, float, float, RGB]] = []
            self.distance = _distances(self.keys)

    @property
    def active(self):
        return bool(self.sparks)

    def press(self, index, t):
        base = self.pick_color(self.keys[index])
        self.sparks.append((index, t, 0.28, base))
        spread = self.values["spread"]
        near = [i for i, d in enumerate(self.distance[index]) if 0.0 < d <= spread]
        rng = self.rng
        for _ in range(int(self.values["count"])):
            if not near:
                break
            target = rng.choice(near)
            delay = self.distance[index][target] / spread * 0.18 + rng.uniform(0.0, 0.08)
            c = base if self.values["mode"] != "palette" else rng.choice(self.colors)
            self.sparks.append((target, t + delay, rng.uniform(0.18, 0.42), c))
        if len(self.sparks) > 160:
            del self.sparks[: len(self.sparks) - 160]

    def clear(self):
        self.sparks.clear()

    def draw(self, t, dt):
        keep = []
        for spark in self.sparks:
            index, start, life, c = spark
            age = t - start
            if age >= life:
                continue
            keep.append(spark)
            if age < 0:
                continue
            x = age / life
            flicker = 0.75 + 0.25 * math.sin(age * 70.0 + index)
            self._deposit(index, c, (1.0 - x) ** 1.5 * flicker)
        self.sparks = keep


class Crosshair(_Waves):
    id = "crosshair"
    name = "Crosshair"
    description = "Beams shoot out along the key's row and column."
    params = (
        *reaction_color_params("single", "#00f0ff"),
        Param("speed", "Speed", "slider", 16.0, 4.0, 30.0, 0.5, display="per_second"),
        Param("tail", "Tail length", "slider", 2.5, 0.5, 6.0, 0.1, display="units"),
    )

    def configure(self):
        super().configure()
        self.lines = []
        for a in self.keys:
            row = []
            column = []
            for j, b in enumerate(self.keys):
                if abs(a.cy - b.cy) < 0.4:
                    row.append((j, abs(a.cx - b.cx)))
                elif abs(a.cx - b.cx) < 0.62:
                    column.append((j, abs(a.cy - b.cy)))
            self.lines.append(row + column)

    def draw(self, t, dt):
        speed = self.values["speed"]
        tail = self.values["tail"]
        life = (BOARD_WIDTH + tail) / speed
        keep = []
        for wave in self.waves:
            origin, start, c = wave
            age = t - start
            if age >= life:
                continue
            keep.append(wave)
            front = age * speed
            for j, d in self.lines[origin]:
                behind = front - d
                if behind < -0.5 or behind > tail:
                    continue
                a = 1.0 + behind / 0.5 if behind < 0 else (1.0 - behind / tail) ** 1.5
                self._deposit(j, c, a)
            if age < 0.3:
                self._deposit(origin, c, 1.0 - age / 0.3)
        self.waves = keep


class Heatmap(Reaction):
    id = "heatmap"
    name = "Heatmap"
    description = "Keys warm up the more you use them and cool down slowly."
    params = (
        palette("palette", "Heat colours", "Heat"),
        Param("cooling", "Cooling time", "slider", 20, 3, 120, 1, display="seconds"),
        Param("sensitivity", "Heat per press", "slider", 0.25, 0.05, 1.0),
        Param("cold", "Hide cold keys", "toggle", False, help="Cold keys show the effect underneath instead."),
    )

    def configure(self):
        self.gradient = Gradient(palette_colors(self.values["palette"]), cyclic=False)
        if not hasattr(self, "heat"):
            self.heat = [0.0] * self.n

    @property
    def active(self):
        return not self.values["cold"] or any(h > 0.0 for h in self.heat)

    def press(self, index, t):
        self.heat[index] = min(1.0, self.heat[index] + self.values["sensitivity"])

    def clear(self):
        self.heat = [0.0] * self.n

    def draw(self, t, dt):
        cool = dt / self.values["cooling"]
        hide_cold = self.values["cold"]
        at = self.gradient.at
        for i in range(self.n):
            h = self.heat[i]
            if h > 0.0:
                h = max(0.0, h - cool * (0.35 + h))
                self.heat[i] = h
            if hide_cold:
                if h > 0.0:
                    self._deposit(i, at(h), min(1.0, h * 4.0))
            else:
                self._deposit(i, at(h), 1.0)


REACTIONS: tuple[type[Reaction], ...] = (NoReaction, Glow, Ripples, Splash, Sparks, Crosshair, Heatmap)
REACTIONS_BY_ID: dict[str, type[Reaction]] = {cls.id: cls for cls in REACTIONS}


def make_reaction(reaction_id: str, values: Mapping[str, Any] | None = None) -> Reaction:
    return REACTIONS_BY_ID.get(reaction_id, NoReaction)(values)
