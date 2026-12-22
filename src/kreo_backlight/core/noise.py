"""Small, fast value noise for organic effects (aurora, fire, plasma)."""

from __future__ import annotations

import math
import random

_rng = random.Random(0x5A_A5)
_PERM = list(range(256))
_rng.shuffle(_PERM)
_PERM += _PERM
_VALUES = [_rng.random() for _ in range(256)]


def noise3(x: float, y: float, z: float) -> float:
    """Smooth 3-D value noise in 0..1."""
    xi = math.floor(x)
    yi = math.floor(y)
    zi = math.floor(z)
    xf = x - xi
    yf = y - yi
    zf = z - zi
    u = xf * xf * (3.0 - 2.0 * xf)
    v = yf * yf * (3.0 - 2.0 * yf)
    w = zf * zf * (3.0 - 2.0 * zf)
    p = _PERM
    vals = _VALUES
    X = xi & 255
    Y = yi & 255
    Z = zi & 255
    a = p[X] + Y
    aa = p[a] + Z
    ab = p[a + 1] + Z
    b = p[X + 1] + Y
    ba = p[b] + Z
    bb = p[b + 1] + Z
    c000 = vals[p[aa]]
    c001 = vals[p[aa + 1]]
    c010 = vals[p[ab]]
    c011 = vals[p[ab + 1]]
    c100 = vals[p[ba]]
    c101 = vals[p[ba + 1]]
    c110 = vals[p[bb]]
    c111 = vals[p[bb + 1]]
    x00 = c000 + (c100 - c000) * u
    x01 = c001 + (c101 - c001) * u
    x10 = c010 + (c110 - c010) * u
    x11 = c011 + (c111 - c011) * u
    y0 = x00 + (x10 - x00) * v
    y1 = x01 + (x11 - x01) * v
    return y0 + (y1 - y0) * w


def fbm3(x: float, y: float, z: float, octaves: int = 3) -> float:
    """Fractal (layered) noise in 0..1."""
    total = 0.0
    amplitude = 1.0
    norm = 0.0
    frequency = 1.0
    for _ in range(octaves):
        total += noise3(x * frequency, y * frequency, z * frequency) * amplitude
        norm += amplitude
        amplitude *= 0.5
        frequency *= 2.03
    return total / norm
