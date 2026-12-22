"""Ambient lighting effects, rendered in software from real key positions.

Each effect fills ``out[i] = [r, g, b]`` (0..1, screen colours) for every
key in ``KEYS`` order. Time is accumulated per effect, so changing a speed
slider never makes the animation jump.
"""

from __future__ import annotations

import math
import random
from typing import Any, ClassVar, Mapping, Sequence

from ..core.color import (
    RGB, Gradient, clamp01, hex_to_rgb, hsv, mix, palette_colors, rainbow_gradient, smoothstep,
)
from ..core.layout import BOARD_HEIGHT as H
from ..core.layout import BOARD_WIDTH as W
from ..core.layout import EDGE_RING, KEYS, Key
from ..core.noise import fbm3, noise3
from .params import Param, color, direction, palette, resolve, speed

TAU = math.tau
CX = W / 2
CY = H / 2
_MAX_RADIUS = math.hypot(CX, CY)


def coordinate(key: Key, how: str) -> float:
    """Where a key sits along a direction, from 0 to 1."""
    if how == "right":
        return key.cx / W
    if how == "left":
        return 1.0 - key.cx / W
    if how == "down":
        return key.cy / H
    if how == "up":
        return 1.0 - key.cy / H
    if how == "diagonal":
        return (key.cx + key.cy * 1.6) / (W + H * 1.6)
    distance = math.hypot(key.cx - CX, (key.cy - CY) * 1.15) / _MAX_RADIUS
    if how == "out":
        return distance
    if how == "in":
        return 1.0 - distance
    if how == "spin":
        return (math.atan2(key.cy - CY, (key.cx - CX) * 0.6) / TAU) % 1.0
    return key.cx / W


class Effect:
    id: ClassVar[str] = ""
    name: ClassVar[str] = ""
    description: ClassVar[str] = ""
    params: ClassVar[tuple[Param, ...]] = ()

    def __init__(self, values: Mapping[str, Any] | None = None, keys: Sequence[Key] = KEYS) -> None:
        self.keys = tuple(keys)
        self.n = len(self.keys)
        self.clock = 0.0
        self.values = resolve(self.params, values)
        self.configure()

    def update(self, values: Mapping[str, Any]) -> None:
        self.values = resolve(self.params, {**self.values, **values})
        self.configure()

    def configure(self) -> None:
        pass

    def render(self, t: float, dt: float, out: list[list[float]]) -> None:
        raise NotImplementedError

    def press(self, index: int, t: float) -> None:
        pass

    def release(self, index: int, t: float) -> None:
        pass

    @staticmethod
    def fill(out: list[list[float]], c: RGB) -> None:
        r, g, b = c
        for o in out:
            o[0] = r
            o[1] = g
            o[2] = b


class Dark(Effect):
    id = "dark"
    name = "Dark"
    description = "Keys stay off. Pair it with a typing reaction."

    def render(self, t, dt, out):
        self.fill(out, (0.0, 0.0, 0.0))


class Solid(Effect):
    id = "solid"
    name = "Solid"
    description = "One steady colour on every key."
    params = (
        color(default="#2bd9ff"),
        Param("shimmer", "Shimmer", "slider", 0.0, help="Adds a faint, slow flicker."),
    )

    def configure(self):
        self.rgb = hex_to_rgb(self.values["color"])
        self.shimmer = self.values["shimmer"]

    def render(self, t, dt, out):
        r, g, b = self.rgb
        s = self.shimmer
        if s < 0.01:
            self.fill(out, self.rgb)
            return
        self.clock += dt
        z = self.clock * 0.7
        for o, k in zip(out, self.keys):
            v = 1.0 - s * 0.7 * noise3(k.cx * 0.45, k.cy * 0.45, z)
            o[0] = r * v
            o[1] = g * v
            o[2] = b * v


class Breathing(Effect):
    id = "breathing"
    name = "Breathing"
    description = "The board fades in and out, one colour per breath."
    params = (
        palette(preset="Royal"),
        Param("rate", "Breaths per minute", "slider", 14, 4, 40, 1, display="number"),
        Param("floor", "Dimmest point", "slider", 0.0, 0.0, 0.6, help="How bright the keys stay between breaths."),
    )

    def configure(self):
        self.colors = palette_colors(self.values["palette"])
        self.rate = self.values["rate"] / 60.0
        self.floor = self.values["floor"]

    def render(self, t, dt, out):
        self.clock += dt * self.rate
        count = len(self.colors)
        index = int(self.clock) % count
        phase = self.clock % 1.0
        level = ((1.0 - math.cos(TAU * phase)) * 0.5) ** 1.8
        level = self.floor + (1.0 - self.floor) * level
        c = self.colors[index]
        if phase > 0.85:
            c = mix(c, self.colors[(index + 1) % count], smoothstep(0.85, 1.0, phase))
        self.fill(out, (c[0] * level, c[1] * level, c[2] * level))


class Spectrum(Effect):
    id = "spectrum"
    name = "Spectrum"
    description = "The whole board drifts through every hue together."
    params = (speed(), Param("saturation", "Saturation", "slider", 1.0, 0.2, 1.0))

    def render(self, t, dt, out):
        self.clock += dt * self.values["speed"] * 0.05
        self.fill(out, hsv(self.clock, self.values["saturation"], 1.0))


class _Flow(Effect):
    """A colour ramp travelling along a direction."""

    cyclic = True

    def configure(self):
        self.coords = [coordinate(k, self.values["direction"]) for k in self.keys]
        self.gradient = self.make_gradient()

    def make_gradient(self) -> Gradient:
        raise NotImplementedError

    def render(self, t, dt, out):
        self.clock += dt * self.values["speed"] * 0.22
        width = self.values["size"]
        shift = self.clock
        at = self.gradient.at
        for o, x in zip(out, self.coords):
            c = at(x / width - shift)
            o[0] = c[0]
            o[1] = c[1]
            o[2] = c[2]


class Rainbow(_Flow):
    id = "rainbow"
    name = "Rainbow"
    description = "A rainbow rolls across the keys."
    params = (
        direction("right"),
        speed(),
        Param("size", "Width", "slider", 1.0, 0.25, 4.0, 0.05, display="multiplier", help="How much of the board one rainbow covers."),
        Param("saturation", "Saturation", "slider", 1.0, 0.2, 1.0),
    )

    def make_gradient(self):
        return rainbow_gradient(self.values["saturation"])


class ColorWave(_Flow):
    id = "wave"
    name = "Colour wave"
    description = "Your colours flow across the board."
    params = (
        palette(preset="Synthwave"),
        direction("right"),
        speed(),
        Param("size", "Width", "slider", 1.0, 0.25, 4.0, 0.05, display="multiplier"),
    )

    def make_gradient(self):
        return Gradient(palette_colors(self.values["palette"]), cyclic=True)


class GradientEffect(Effect):
    id = "gradient"
    name = "Gradient"
    description = "Your colours spread across the board, still or slowly drifting."
    params = (
        palette(preset="Sunset"),
        direction("right", allowed=("right", "left", "down", "up", "diagonal", "out", "in")),
        Param("drift", "Drift", "slider", 0.0, 0.0, 2.0, 0.05, display="multiplier", help="0 keeps the gradient still."),
    )

    def configure(self):
        self.coords = [coordinate(k, self.values["direction"]) for k in self.keys]
        self.gradient = Gradient(palette_colors(self.values["palette"]), cyclic=False)

    def render(self, t, dt, out):
        self.clock += dt * self.values["drift"] * 0.12
        at = self.gradient.at
        for o, x in zip(out, self.coords):
            p = (x + self.clock) % 2.0
            if p > 1.0:
                p = 2.0 - p
            c = at(p)
            o[0] = c[0]
            o[1] = c[1]
            o[2] = c[2]


class Aurora(Effect):
    id = "aurora"
    name = "Aurora"
    description = "Slow curtains of light drift over a night sky."
    params = (
        palette(preset="Aurora"),
        speed(),
        Param("intensity", "Brightness of the lights", "slider", 0.9, 0.2, 1.0),
        Param("sky", "Sky glow", "slider", 0.12, 0.0, 0.4),
    )

    def configure(self):
        colors = palette_colors(self.values["palette"])
        self.gradient = Gradient(colors, cyclic=False)
        deep = colors[-1]
        k = self.values["sky"]
        self.sky = (deep[0] * 0.25 * k + 0.01 * k, deep[1] * 0.25 * k + 0.02 * k, deep[2] * 0.25 * k + 0.06 * k)

    def render(self, t, dt, out):
        self.clock += dt * self.values["speed"] * 0.25
        z = self.clock
        sky_r, sky_g, sky_b = self.sky
        strength = self.values["intensity"]
        at = self.gradient.at
        for o, k in zip(out, self.keys):
            x = k.cx
            y = k.cy
            curtain = fbm3(x * 0.13 + z * 0.9, 3.7, z * 0.5, 2)
            band = smoothstep(0.30, 0.62, curtain)
            ray = noise3(x * 0.8 + 11.0, y * 0.22 - z * 2.2, z * 0.7)
            hang = 0.6 + 0.4 * (1.0 - y / H)
            v = band * (0.55 + 0.45 * ray) * hang * strength
            c = at(clamp01(fbm3(x * 0.06 - z * 0.3 + 4.0, y * 0.12, z * 0.25, 2) * 1.8 - 0.6))
            o[0] = sky_r + c[0] * v
            o[1] = sky_g + c[1] * v
            o[2] = sky_b + c[2] * v


class Plasma(Effect):
    id = "plasma"
    name = "Plasma"
    description = "Liquid colour swirls over the keys."
    params = (
        palette(preset="Neon"),
        speed(),
        Param("size", "Size", "slider", 1.0, 0.4, 2.5, 0.05, display="multiplier"),
    )

    def configure(self):
        self.gradient = Gradient(palette_colors(self.values["palette"]), cyclic=True)

    def render(self, t, dt, out):
        self.clock += dt * self.values["speed"] * 0.8
        z = self.clock
        f = 1.0 / self.values["size"]
        at = self.gradient.at
        cx = CX * f
        cy = CY * f
        for o, k in zip(out, self.keys):
            x = k.cx * f
            y = k.cy * f
            v = (
                math.sin(x * 0.6 + z * 1.1)
                + math.sin(y * 0.9 - z * 0.8)
                + math.sin(x * 0.4 + y * 0.6 + z * 0.6)
                + math.sin(math.hypot(x - cx, y - cy) * 0.75 - z * 1.3)
            )
            c = at(v * 0.125 + 0.5 + z * 0.02)
            o[0] = c[0]
            o[1] = c[1]
            o[2] = c[2]


class Fire(Effect):
    id = "fire"
    name = "Fire"
    description = "Flames climb from the bottom row."
    params = (
        palette(preset="Fire"),
        speed(),
        Param("height", "Flame height", "slider", 1.0, 0.4, 1.6, 0.05, display="multiplier"),
    )

    def configure(self):
        self.gradient = Gradient(palette_colors(self.values["palette"]), cyclic=False)

    def render(self, t, dt, out):
        self.clock += dt * self.values["speed"]
        z = self.clock
        rise = z * 1.5
        gain = 0.55 + 0.6 * self.values["height"]
        at = self.gradient.at
        for o, k in zip(out, self.keys):
            h = k.cy / H
            n = fbm3(k.cx * 0.45, k.cy * 0.6 + rise, z * 0.4, 2)
            heat = (h ** 1.35) * gain + (n - 0.5) * 1.05 - 0.05
            c = at(clamp01(heat))
            o[0] = c[0]
            o[1] = c[1]
            o[2] = c[2]


class Ocean(Effect):
    id = "ocean"
    name = "Ocean"
    description = "Rolling waves with bright crests."
    params = (
        palette(preset="Ocean"),
        speed(),
        Param("waves", "Wave size", "slider", 1.0, 0.5, 2.0, 0.05, display="multiplier"),
    )

    def configure(self):
        self.gradient = Gradient(palette_colors(self.values["palette"]), cyclic=False)

    def render(self, t, dt, out):
        self.clock += dt * self.values["speed"]
        z = self.clock
        f = 1.0 / self.values["waves"]
        at = self.gradient.at
        for o, k in zip(out, self.keys):
            x = k.cx * f
            y = k.cy * f
            w1 = math.sin(x * 0.65 - z * 1.2 + 1.2 * math.sin(y * 0.55 + z * 0.4))
            w2 = math.sin(x * 0.23 + y * 0.47 - z * 0.75)
            n = noise3(x * 0.4, y * 0.5, z * 0.35)
            v = clamp01(0.5 + 0.27 * w1 + 0.16 * w2 + (n - 0.5) * 0.35)
            c = at(v * 0.9)
            foam = smoothstep(0.84, 0.98, v) * 0.7
            o[0] = c[0] + (0.95 - c[0]) * foam
            o[1] = c[1] + (0.97 - c[1]) * foam
            o[2] = c[2] + (1.0 - c[2]) * foam


class Starlight(Effect):
    id = "starlight"
    name = "Starlight"
    description = "Keys twinkle on and off at random."
    params = (
        palette(preset="Moonlight"),
        Param("density", "Stars per second", "slider", 10, 1, 40, 1, display="number"),
        Param("twinkle", "Twinkle length", "slider", 1.4, 0.3, 4.0, 0.05, display="seconds"),
        color("background", "Background", "#120a2a"),
        Param("glow", "Background brightness", "slider", 0.25, 0.0, 1.0),
    )

    def configure(self):
        self.colors = palette_colors(self.values["palette"])
        bg = hex_to_rgb(self.values["background"])
        g = self.values["glow"]
        self.bg = (bg[0] * g, bg[1] * g, bg[2] * g)
        if not hasattr(self, "stars"):
            self.stars: dict[int, tuple[float, float, RGB]] = {}
            self.spawn = 0.0
            self.rng = random.Random()

    def render(self, t, dt, out):
        self.clock += dt
        now = self.clock
        self.spawn += dt * self.values["density"]
        while self.spawn >= 1.0:
            self.spawn -= 1.0
            index = self.rng.randrange(self.n)
            if index not in self.stars:
                life = self.values["twinkle"] * self.rng.uniform(0.7, 1.3)
                self.stars[index] = (now, life, self.rng.choice(self.colors))
        self.fill(out, self.bg)
        br, bg_, bb = self.bg
        for index, (start, life, c) in list(self.stars.items()):
            age = now - start
            if age >= life:
                del self.stars[index]
                continue
            e = math.sin(math.pi * age / life) ** 1.6
            o = out[index]
            o[0] = br + (c[0] - br) * e
            o[1] = bg_ + (c[1] - bg_) * e
            o[2] = bb + (c[2] - bb) * e


class Rain(Effect):
    id = "rain"
    name = "Rain"
    description = "Drops of light fall down the columns."
    params = (
        palette(preset="Mint"),
        Param("density", "Drops per second", "slider", 12, 2, 40, 1, display="number"),
        speed(),
        Param("trail", "Trail length", "slider", 2.2, 0.6, 6.0, 0.1, display="units"),
        color("background", "Background", "#03140f"),
    )

    LANE_REACH = 0.62

    def configure(self):
        self.colors = palette_colors(self.values["palette"])
        self.bg = hex_to_rgb(self.values["background"])
        lanes = []
        x = 0.5
        while x < W:
            members = []
            for i, k in enumerate(self.keys):
                offset = abs(k.cx - x)
                if offset < self.LANE_REACH:
                    members.append((i, k.cy, 1.0 - (offset / self.LANE_REACH) ** 2))
            if members:
                lanes.append((x, members))
            x += 1.0
        self.lanes = lanes
        if not hasattr(self, "drops"):
            self.drops: list[list[Any]] = []
            self.spawn = 0.0
            self.rng = random.Random()
        self.alpha = [0.0] * self.n

    def render(self, t, dt, out):
        rng = self.rng
        trail = self.values["trail"]
        self.spawn += dt * self.values["density"]
        while self.spawn >= 1.0:
            self.spawn -= 1.0
            lane = rng.randrange(len(self.lanes))
            fall = 10.0 * self.values["speed"] * rng.uniform(0.8, 1.25)
            self.drops.append([lane, -0.6, fall, rng.choice(self.colors)])
        self.fill(out, self.bg)
        alpha = self.alpha
        for i in range(self.n):
            alpha[i] = 0.0
        keep = []
        for drop in self.drops:
            drop[1] += drop[2] * dt
            if drop[1] - trail > H + 0.5:
                continue
            keep.append(drop)
            _, members = self.lanes[drop[0]]
            head_y = drop[1]
            c = drop[3]
            for i, cy, weight in members:
                d = head_y - cy
                if d < -0.6 or d > trail:
                    continue
                a = (1.0 - d / trail) ** 1.7 if d >= 0 else 1.0 + d / 0.6
                a *= weight
                if a <= alpha[i]:
                    continue
                alpha[i] = a
                head = max(0.0, 1.0 - abs(d) / 0.6) * 0.55
                cr = c[0] + (1.0 - c[0]) * head
                cg = c[1] + (1.0 - c[1]) * head
                cb = c[2] + (1.0 - c[2]) * head
                o = out[i]
                bgc = self.bg
                o[0] = bgc[0] + (cr - bgc[0]) * a
                o[1] = bgc[1] + (cg - bgc[1]) * a
                o[2] = bgc[2] + (cb - bgc[2]) * a
        self.drops = keep[-160:]


class Comet(Effect):
    id = "comet"
    name = "Comet"
    description = "Light races around the edge of the board."
    params = (
        palette(preset="Neon"),
        Param("count", "Comets", "slider", 2, 1, 4, 1, display="number"),
        speed(),
        Param("tail", "Tail length", "slider", 0.22, 0.05, 0.5),
        Param("glow", "Centre glow", "slider", 0.08, 0.0, 0.5),
    )

    def configure(self):
        self.colors = palette_colors(self.values["palette"])
        ring = list(EDGE_RING)
        points = [(self.keys[i].cx, self.keys[i].cy) for i in ring]
        lengths = [math.dist(points[j], points[(j + 1) % len(points)]) for j in range(len(points))]
        total = sum(lengths)
        position = 0.0
        self.ring = []
        for i, length in zip(ring, lengths):
            self.ring.append((i, position / total))
            position += length
        ring_set = set(ring)
        self.inner = [i for i in range(self.n) if i not in ring_set]
        self.inner_gradient = Gradient(self.colors, cyclic=False)

    def render(self, t, dt, out):
        self.clock += dt * self.values["speed"] * 0.16
        glow = self.values["glow"]
        at = self.inner_gradient.at
        for i in range(self.n):
            c = at(self.keys[i].cx / W)
            o = out[i]
            o[0] = c[0] * glow
            o[1] = c[1] * glow
            o[2] = c[2] * glow
        count = int(self.values["count"])
        tail = self.values["tail"]
        for i, u in self.ring:
            best = 0.0
            best_color: RGB = (0.0, 0.0, 0.0)
            for c_index in range(count):
                head = (self.clock + c_index / count) % 1.0
                d = (head - u) % 1.0
                if d < tail:
                    a = (1.0 - d / tail) ** 2.2
                    whiten = max(0.0, 1.0 - d / 0.025) * 0.5
                elif d > 0.975:
                    a = (d - 0.975) / 0.025 * 0.7
                    whiten = 0.3
                else:
                    continue
                if a > best:
                    best = a
                    base = self.colors[c_index % len(self.colors)]
                    best_color = mix(base, (1.0, 1.0, 1.0), whiten)
            if best > 0.0:
                o = out[i]
                o[0] = o[0] + (best_color[0] - o[0]) * best
                o[1] = o[1] + (best_color[1] - o[1]) * best
                o[2] = o[2] + (best_color[2] - o[2]) * best


class Spiral(Effect):
    id = "spiral"
    name = "Spiral"
    description = "A pinwheel of colour turns around the centre."
    params = (
        palette(preset="Rainbow"),
        speed(),
        Param("arms", "Arms", "slider", 2, 1, 4, 1, display="number"),
        Param("twist", "Twist", "slider", 0.8, -2.0, 2.0, 0.05, display="number"),
        Param("reverse", "Turn the other way", "toggle", False),
    )

    def configure(self):
        self.gradient = Gradient(palette_colors(self.values["palette"]), cyclic=True)
        self.polar = [(coordinate(k, "spin"), coordinate(k, "out")) for k in self.keys]

    def render(self, t, dt, out):
        sign = -1.0 if self.values["reverse"] else 1.0
        self.clock += dt * self.values["speed"] * 0.2 * sign
        arms = int(self.values["arms"])
        twist = self.values["twist"]
        at = self.gradient.at
        for o, (angle, radius) in zip(out, self.polar):
            c = at(angle * arms + radius * twist - self.clock)
            o[0] = c[0]
            o[1] = c[1]
            o[2] = c[2]


class Lava(Effect):
    id = "lava"
    name = "Lava lamp"
    description = "Soft blobs of colour drift and merge."
    params = (
        palette(preset="Sunset"),
        Param("blobs", "Blobs", "slider", 4, 2, 7, 1, display="number"),
        speed(),
        Param("size", "Blob size", "slider", 1.0, 0.6, 1.6, 0.05, display="multiplier"),
        color("background", "Background", "#14001f"),
    )

    def configure(self):
        colors = palette_colors(self.values["palette"])
        rng = random.Random(11)
        self.blobs = []
        for b in range(int(self.values["blobs"])):
            self.blobs.append((
                rng.uniform(0.6, 1.3), rng.uniform(0.7, 1.4), rng.uniform(0, TAU), rng.uniform(0, TAU),
                rng.uniform(1.7, 2.6) * self.values["size"], colors[b % len(colors)],
            ))
        self.bg = hex_to_rgb(self.values["background"])

    def render(self, t, dt, out):
        self.clock += dt * self.values["speed"] * 0.25
        z = self.clock
        placed = [
            (CX + (CX - 1.2) * math.sin(z * fx + px), CY + (CY - 0.5) * math.sin(z * fy + py), r * r, c)
            for fx, fy, px, py, r, c in self.blobs
        ]
        br, bg, bb = self.bg
        for o, k in zip(out, self.keys):
            field = 0.0
            ar = ag = ab = 0.0
            for bx, by, r2, c in placed:
                dx = k.cx - bx
                dy = (k.cy - by) * 1.3
                w = r2 / (dx * dx + dy * dy + 0.35)
                field += w
                ar += c[0] * w
                ag += c[1] * w
                ab += c[2] * w
            v = smoothstep(0.55, 1.5, field)
            inv = 1.0 / field if field > 0 else 0.0
            o[0] = br + (ar * inv - br) * v
            o[1] = bg + (ag * inv - bg) * v
            o[2] = bb + (ab * inv - bb) * v


class Paint(Effect):
    id = "paint"
    name = "Paint"
    description = "Pick a colour, then click keys on the keyboard above to paint them."
    params = (
        color("brush", "Brush", "#a855f7"),
        color("fill", "Unpainted keys", "#101018"),
        Param("keys", "Painted keys", "keycolors", {}),
    )

    def configure(self):
        fill = hex_to_rgb(self.values["fill"])
        painted = self.values["keys"]
        self.colors = []
        for k in self.keys:
            value = painted.get(k.id)
            self.colors.append(hex_to_rgb(value) if value else fill)

    def render(self, t, dt, out):
        for o, c in zip(out, self.colors):
            o[0] = c[0]
            o[1] = c[1]
            o[2] = c[2]


AMBIENT: tuple[type[Effect], ...] = (
    Solid, Breathing, Spectrum, Rainbow, ColorWave, GradientEffect, Aurora, Fire, Ocean,
    Rain, Starlight, Comet, Spiral, Plasma, Lava, Paint, Dark,
)
AMBIENT_BY_ID: dict[str, type[Effect]] = {cls.id: cls for cls in AMBIENT}


def make_effect(effect_id: str, values: Mapping[str, Any] | None = None) -> Effect:
    cls = AMBIENT_BY_ID.get(effect_id, Aurora)
    return cls(values)

