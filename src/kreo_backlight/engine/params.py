"""Declarative effect settings; the UI builds its controls from these."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from ..core.color import PALETTES, hex_to_rgb


@dataclass(frozen=True)
class Param:
    key: str
    label: str
    kind: str  # "color" | "palette" | "slider" | "choice" | "toggle" | "keycolors"
    default: Any
    minimum: float = 0.0
    maximum: float = 1.0
    step: float = 0.01
    choices: tuple[tuple[str, str], ...] = ()
    display: str = "percent"  # slider value display: percent | number | seconds | units | multiplier | per_second | per_minute
    help: str = ""
    show_if: tuple[str, tuple[str, ...]] | None = None
    icons: tuple[str, ...] = field(default=())
    swatches: tuple[tuple[str, ...], ...] = field(default=())  # colours shown on each choice

    def coerce(self, value: Any) -> Any:
        try:
            if self.kind == "color":
                hex_to_rgb(str(value))
                return str(value).lower()
            if self.kind == "palette":
                colors = [str(v).lower() for v in value if _is_hex(v)]
                return colors if colors else list(self.default)
            if self.kind == "slider":
                number = float(value)
                number = min(self.maximum, max(self.minimum, number))
                if self.step >= 1:
                    number = round(number)
                return number
            if self.kind == "choice":
                return value if value in {c for c, _ in self.choices} else self.default
            if self.kind == "toggle":
                return bool(value)
            if self.kind == "keycolors":
                return {str(k): str(v).lower() for k, v in dict(value).items() if _is_hex(v)}
        except (TypeError, ValueError):
            pass
        return self.default

    def is_visible(self, values: Mapping[str, Any]) -> bool:
        if self.show_if is None:
            return True
        key, allowed = self.show_if
        return values.get(key) in allowed


def _is_hex(value: Any) -> bool:
    try:
        hex_to_rgb(str(value))
        return True
    except (TypeError, ValueError):
        return False


def resolve(params: Sequence[Param], values: Mapping[str, Any] | None) -> dict[str, Any]:
    values = values or {}
    out: dict[str, Any] = {}
    for param in params:
        raw = values.get(param.key, param.default)
        out[param.key] = param.coerce(raw)
    return out


# --- shared building blocks ----------------------------------------------

DIRECTIONS = (
    ("right", "Left to right"),
    ("left", "Right to left"),
    ("down", "Top to bottom"),
    ("up", "Bottom to top"),
    ("diagonal", "Diagonal"),
    ("out", "From the centre"),
    ("in", "Towards the centre"),
    ("spin", "Around the centre"),
)
DIRECTION_ICONS = ("\u2192", "\u2190", "\u2193", "\u2191", "\u2198", "\u25ce", "\u25c9", "\u21bb")


def palette(key: str = "palette", label: str = "Colours", preset: str = "Rainbow", **extra: Any) -> Param:
    return Param(key, label, "palette", list(PALETTES[preset]), **extra)


def color(key: str = "color", label: str = "Colour", default: str = "#a855f7", **extra: Any) -> Param:
    return Param(key, label, "color", default, **extra)


def speed(default: float = 1.0, label: str = "Speed", **extra: Any) -> Param:
    return Param("speed", label, "slider", default, 0.1, 3.0, 0.05, display="multiplier", **extra)


def direction(default: str = "right", allowed: Sequence[str] | None = None) -> Param:
    choices = tuple(c for c in DIRECTIONS if allowed is None or c[0] in allowed)
    icons = tuple(DIRECTION_ICONS[[d for d, _ in DIRECTIONS].index(c[0])] for c in choices)
    return Param("direction", "Direction", "choice", default, choices=choices, icons=icons)


REACTION_COLOR_MODES = (
    ("single", "One colour"),
    ("rainbow", "Rainbow by key"),
    ("cycle", "New colour each press"),
    ("palette", "From colours"),
)


def reaction_color_params(default_mode: str = "cycle", default_color: str = "#ffffff", preset: str = "Neon") -> tuple[Param, ...]:
    return (
        Param("mode", "Colour", "choice", default_mode, choices=REACTION_COLOR_MODES),
        color("color", "Key colour", default_color, show_if=("mode", ("single",))),
        palette("palette", "Colours", preset, show_if=("mode", ("palette",))),
    )
