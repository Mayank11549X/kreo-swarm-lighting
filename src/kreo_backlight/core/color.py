"""Colour helpers: conversions, perceptual gradients and preset palettes.

Colours are tuples of floats in 0..1 in sRGB space (what the screen shows).
Conversion to LED drive values (gamma, white balance) happens in the engine.
"""

from __future__ import annotations

import colorsys
import math
from typing import Iterable, Sequence

RGB = tuple[float, float, float]

BLACK: RGB = (0.0, 0.0, 0.0)
WHITE: RGB = (1.0, 1.0, 1.0)


def clamp01(x: float) -> float:
    return 0.0 if x < 0.0 else 1.0 if x > 1.0 else x


def smoothstep(edge0: float, edge1: float, x: float) -> float:
    if edge0 == edge1:
        return 0.0 if x < edge0 else 1.0
    t = clamp01((x - edge0) / (edge1 - edge0))
    return t * t * (3.0 - 2.0 * t)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def mix(a: RGB, b: RGB, t: float) -> RGB:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def scale(c: RGB, k: float) -> RGB:
    return (c[0] * k, c[1] * k, c[2] * k)


def hsv(h: float, s: float = 1.0, v: float = 1.0) -> RGB:
    return colorsys.hsv_to_rgb(h % 1.0, clamp01(s), clamp01(v))


def hex_to_rgb(value: str) -> RGB:
    text = value.strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        raise ValueError(f"Not a colour: {value!r}")
    number = int(text, 16)
    return ((number >> 16 & 255) / 255.0, (number >> 8 & 255) / 255.0, (number & 255) / 255.0)


def rgb_to_hex(c: RGB) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(round(clamp01(x) * 255) for x in c))


def safe_hex(value: object, fallback: str) -> RGB:
    try:
        return hex_to_rgb(str(value))
    except (ValueError, TypeError):
        return hex_to_rgb(fallback)


# --- perceptual (OKLab) interpolation ------------------------------------

def _to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _to_srgb(c: float) -> float:
    c = max(0.0, c)
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def rgb_to_oklab(c: RGB) -> tuple[float, float, float]:
    r, g, b = (_to_linear(x) for x in c)
    l_ = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m_ = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s_ = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = (math.copysign(abs(v) ** (1 / 3), v) for v in (l_, m_, s_))
    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    )


def oklab_to_rgb(lab: tuple[float, float, float]) -> RGB:
    L, a, b = lab
    l_ = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    r = 4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_
    g = -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_
    bl = -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_
    return (clamp01(_to_srgb(r)), clamp01(_to_srgb(g)), clamp01(_to_srgb(bl)))


def mix_oklab(a: RGB, b: RGB, t: float) -> RGB:
    la, lb = rgb_to_oklab(a), rgb_to_oklab(b)
    return oklab_to_rgb(tuple(x + (y - x) * t for x, y in zip(la, lb)))  # type: ignore[arg-type]


class Gradient:
    """A colour ramp through several stops, sampled from a lookup table.

    Interpolation happens in OKLab so blends between distant hues stay vivid
    instead of turning muddy grey in the middle.
    """

    __slots__ = ("cyclic", "size", "_lut")

    def __init__(self, colors: Sequence[RGB], cyclic: bool = False, size: int = 256) -> None:
        stops = list(colors) or [WHITE]
        if len(stops) == 1:
            stops = stops * 2
        self.cyclic = cyclic
        self.size = size
        segments = len(stops) if cyclic else len(stops) - 1
        lut: list[RGB] = []
        for i in range(size):
            pos = i / size if cyclic else i / (size - 1)
            x = pos * segments
            index = min(int(x), segments - 1)
            frac = x - index
            a = stops[index % len(stops)]
            b = stops[(index + 1) % len(stops)]
            lut.append(mix_oklab(a, b, frac))
        self._lut = lut

    def at(self, t: float) -> RGB:
        if self.cyclic:
            return self._lut[int((t % 1.0) * self.size) % self.size]
        if t <= 0.0:
            return self._lut[0]
        if t >= 1.0:
            return self._lut[-1]
        return self._lut[int(t * (self.size - 1))]


def rainbow_gradient(saturation: float = 1.0) -> Gradient:
    hues = [hsv(i / 12, saturation, 1.0) for i in range(12)]
    return Gradient(hues, cyclic=True, size=360)


def luminance(c: RGB) -> float:
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def average(colors: Iterable[RGB]) -> RGB:
    total_r = total_g = total_b = 0.0
    count = 0
    for r, g, b in colors:
        total_r += r
        total_g += g
        total_b += b
        count += 1
    if not count:
        return BLACK
    return (total_r / count, total_g / count, total_b / count)


# Preset palettes offered in the colour editor. Names describe the look.
PALETTES: dict[str, list[str]] = {
    "Rainbow": ["#ff0040", "#ff8a00", "#ffe600", "#30ff50", "#00e5ff", "#2f5bff", "#b026ff"],
    "Aurora": ["#00ffa3", "#00c2ff", "#5a3dff", "#d43dff"],
    "Sunset": ["#ff2e63", "#ff7a1a", "#ffc94d", "#8a3dff"],
    "Ocean": ["#00134d", "#0047ff", "#00c8ff", "#9bfff0"],
    "Forest": ["#0b6e2b", "#36c24a", "#b8ff3c", "#0e4d3a"],
    "Fire": ["#160000", "#a80000", "#ff3c00", "#ff9a00", "#fff0b0"],
    "Ice": ["#e6fcff", "#7ad8ff", "#0a74ff", "#3a1aff"],
    "Neon": ["#ff00d4", "#00f0ff", "#7cff00", "#ffe100"],
    "Synthwave": ["#ff0099", "#9d00ff", "#00e0ff", "#ff7b00"],
    "Candy": ["#ff6fb5", "#ffc6ff", "#9bf6ff", "#caffbf", "#fdffb6"],
    "Royal": ["#a855f7", "#5b21b6", "#ec4899"],
    "Embers": ["#ff2a00", "#ff8a00", "#4d0000"],
    "Mint": ["#d7fff1", "#2bffb5", "#00a3a3"],
    "Moonlight": ["#ffffff", "#8fa8ff", "#33307a"],
    "Heat": ["#1030ff", "#00d0ff", "#20ff60", "#ffe000", "#ff2000"],
}


def palette_colors(values: Sequence[str], fallback: str = "Rainbow") -> list[RGB]:
    colors: list[RGB] = []
    for value in values or ():
        try:
            colors.append(hex_to_rgb(value))
        except (ValueError, TypeError):
            continue
    if not colors:
        colors = [hex_to_rgb(v) for v in PALETTES[fallback]]
    return colors
