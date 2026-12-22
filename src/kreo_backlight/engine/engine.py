"""The frame loop: render the effect and reaction, then stream to the keyboard."""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from typing import Any, Callable, Mapping, Sequence

from ..core.color import RGB, smoothstep
from ..core.layout import KEYS, LED_COUNT, Key
from .effects import Effect, make_effect
from .reactions import Reaction, make_reaction

log = logging.getLogger(__name__)

KEY_INDEX: dict[str, int] = {key.id: i for i, key in enumerate(KEYS)}
LUT_SIZE = 1024


def build_lut(gamma: float, gain: float) -> list[int]:
    gamma = min(3.0, max(0.8, gamma))
    gain = min(1.0, max(0.0, gain))
    return [min(255, round(255.0 * gain * (i / (LUT_SIZE - 1)) ** gamma)) for i in range(LUT_SIZE)]


def encode_frame(frame: Sequence[Sequence[float]], level: float, luts: Sequence[Sequence[int]],
                 keys: Sequence[Key] = KEYS, out: bytearray | None = None) -> bytearray:
    """Scale by brightness, correct for the LEDs, and lay out by LED index."""
    out = out if out is not None else bytearray(LED_COUNT * 3)
    lut_r, lut_g, lut_b = luts
    top = LUT_SIZE - 1
    for (r, g, b), key in zip(frame, keys):
        r *= level
        g *= level
        b *= level
        base = key.led * 3
        out[base] = lut_r[0 if r <= 0.0 else top if r >= 1.0 else int(r * top + 0.5)]
        out[base + 1] = lut_g[0 if g <= 0.0 else top if g >= 1.0 else int(g * top + 0.5)]
        out[base + 2] = lut_b[0 if b <= 0.0 else top if b >= 1.0 else int(b * top + 0.5)]
    return out


class LightingEngine:
    CROSSFADE = 0.6

    def __init__(self) -> None:
        self.n = len(KEYS)
        self._lock = threading.RLock()
        self._io_lock = threading.Lock()
        self._events: deque[tuple[str, int]] = deque(maxlen=512)
        self.effect: Effect = make_effect("aurora")
        self.reaction: Reaction = make_reaction("none")
        self._previous: Effect | None = None
        self._switched_at = 0.0
        self.brightness = 0.8
        self.level = 0.0
        self.lights_on = True
        self.blockers: set[str] = set()
        self.release_when_off = False
        self.idle_limit = 0.0
        self.transport: Any = None
        self.fps = 30.0
        self.keepalive = 0.25
        self.preview: tuple[RGB, ...] = ((0.0, 0.0, 0.0),) * self.n
        self.preview_level = 0.0
        self.preview_wanted = True
        self.identify: tuple[int, float] | None = None
        self.test_color: RGB | None = None
        self.on_transport_lost: Callable[[Any, Exception], None] | None = None
        self.idle_check: Callable[[], float] | None = None
        self.on_idle_change: Callable[[bool], None] | None = None
        self.poll_input: Callable[[float], None] | None = None
        self.luts = [build_lut(2.0, 1.0)] * 3
        self.stats = {"fps": 0.0, "send_ms": 0.0, "render_ms": 0.0}
        self._t0 = time.perf_counter()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._run, name="lighting", daemon=True)

    # --- control (any thread) ---------------------------------------------
    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread.is_alive():
            self._thread.join(2)

    @property
    def now(self) -> float:
        return time.perf_counter() - self._t0

    def set_effect(self, effect_id: str, values: Mapping[str, Any] | None = None, fade: bool = True) -> None:
        effect = make_effect(effect_id, values)
        with self._lock:
            if fade and self.level > 0.02:
                self._previous = self.effect
                self._switched_at = self.now
            self.effect = effect

    def update_effect(self, values: Mapping[str, Any]) -> None:
        with self._lock:
            self.effect.update(values)

    def set_reaction(self, reaction_id: str, values: Mapping[str, Any] | None = None) -> None:
        reaction = make_reaction(reaction_id, values)
        with self._lock:
            self.reaction = reaction

    def update_reaction(self, values: Mapping[str, Any]) -> None:
        with self._lock:
            self.reaction.update(values)

    def set_brightness(self, value: float) -> None:
        self.brightness = min(1.0, max(0.0, float(value)))

    def set_lights(self, on: bool) -> None:
        self.lights_on = bool(on)

    def set_blocker(self, name: str, active: bool) -> None:
        with self._lock:
            if active:
                self.blockers.add(name)
            else:
                self.blockers.discard(name)

    def set_color_correction(self, gamma: float, gain: Sequence[float]) -> None:
        self.luts = [build_lut(gamma, g) for g in gain]

    def identify_key(self, index: int, seconds: float = 2.5) -> None:
        self.identify = (index, self.now + seconds)

    def set_test_color(self, color: RGB | None) -> None:
        self.test_color = color

    def handle_key(self, kind: str, key: Key) -> None:
        index = KEY_INDEX.get(key.id)
        if index is not None:
            self._events.append((kind, index))

    def demo_key(self, index: int) -> None:
        """A press and release as if typed, to try the reaction."""
        self._events.append(("press", index))
        self._events.append(("release", index))

    def clear_reaction(self) -> None:
        with self._lock:
            self.reaction.clear()

    # --- transport ----------------------------------------------------------
    def attach(self, transport: Any, fps: float) -> None:
        with self._io_lock:
            self.transport = transport
            self.fps = max(5.0, min(float(fps), float(getattr(transport, "max_fps", fps))))
            self.keepalive = float(getattr(transport, "keepalive", 0.25))
            self._last_sent: bytes | None = None
        self._wake.set()

    def detach(self) -> Any:
        """Stop streaming; returns the transport, which is then safe to close."""
        with self._io_lock:
            transport, self.transport = self.transport, None
        return transport

    def run_exclusive(self, action: Callable[[Any], Any]) -> Any:
        """Run action(transport) between frames (for reads on the same handle)."""
        with self._io_lock:
            if self.transport is None:
                return None
            return action(self.transport)

    # --- the loop -----------------------------------------------------------
    def _run(self) -> None:
        frame = [[0.0, 0.0, 0.0] for _ in range(self.n)]
        old = [[0.0, 0.0, 0.0] for _ in range(self.n)]
        buffer = bytearray(LED_COUNT * 3)
        last = time.perf_counter()
        next_frame = last
        last_send = 0.0
        self._last_sent = None
        idle_checked = 0.0
        idle = False
        sent = 0
        sent_window = last
        while not self._stop.is_set():
            now = time.perf_counter()
            dt = min(max(now - last, 0.0), 0.1)
            last = now
            t = now - self._t0
            transport = self.transport

            if transport is None and not self.preview_wanted:
                self._events.clear()
                self.level = 0.0
                self._wake.wait(0.25)
                self._wake.clear()
                last = time.perf_counter()
                next_frame = last
                continue

            # Check often while idle, so the lights return as soon as you do.
            if self.idle_check is not None and self.idle_limit > 0 and now - idle_checked > (0.2 if idle else 1.0):
                idle_checked = now
                is_idle = self.idle_check() >= self.idle_limit
                if is_idle != idle:
                    idle = is_idle
                    self.set_blocker("idle", idle)
                    if self.on_idle_change is not None:
                        self.on_idle_change(idle)
            elif self.idle_limit <= 0 and idle:
                idle = False
                self.set_blocker("idle", False)
                if self.on_idle_change is not None:
                    self.on_idle_change(False)

            started = time.perf_counter()
            if self.poll_input is not None:
                self.poll_input(now)
            with self._lock:
                effect = self.effect
                reaction = self.reaction
                previous = self._previous
                while self._events:
                    kind, index = self._events.popleft()
                    if kind == "press":
                        reaction.press(index, t)
                        effect.press(index, t)
                    else:
                        reaction.release(index, t)
                        effect.release(index, t)
                blocked = bool(self.blockers)
            try:
                effect.render(t, dt, frame)
                if previous is not None:
                    progress = (t - self._switched_at) / self.CROSSFADE
                    if progress >= 1.0:
                        with self._lock:
                            if self._previous is previous:
                                self._previous = None
                    else:
                        previous.render(t, dt, old)
                        s = smoothstep(0.0, 1.0, progress)
                        for f, o in zip(frame, old):
                            f[0] = o[0] + (f[0] - o[0]) * s
                            f[1] = o[1] + (f[1] - o[1]) * s
                            f[2] = o[2] + (f[2] - o[2]) * s
                reaction.apply(t, dt, frame)
            except Exception:
                log.exception("Effect %s failed; showing it as dark", effect.id)
                for f in frame:
                    f[0] = f[1] = f[2] = 0.0

            target = self.brightness if self.lights_on and not blocked else 0.0
            override_level = None
            if self.identify is not None:
                index, until = self.identify
                if t >= until:
                    self.identify = None
                else:
                    on = (until - t) % 0.4 > 0.15
                    for i, f in enumerate(frame):
                        v = 1.0 if (i == index and on) else 0.0
                        f[0] = f[1] = f[2] = v
                    override_level = 1.0
            elif self.test_color is not None:
                r, g, b = self.test_color
                for f in frame:
                    f[0], f[1], f[2] = r, g, b
                override_level = 1.0

            tau = 0.12 if target > self.level else (0.5 if "idle" in self.blockers else 0.22)
            self.level += (target - self.level) * (1.0 - math.exp(-dt / tau))
            if abs(target - self.level) < 0.002:
                self.level = target
            level = self.level if override_level is None else override_level

            self.preview = tuple(
                (
                    0.0 if f[0] < 0.0 else 1.0 if f[0] > 1.0 else f[0],
                    0.0 if f[1] < 0.0 else 1.0 if f[1] > 1.0 else f[1],
                    0.0 if f[2] < 0.0 else 1.0 if f[2] > 1.0 else f[2],
                )
                for f in frame
            )
            self.preview_level = level
            encode_frame(frame, level, self.luts, out=buffer)
            render_ms = (time.perf_counter() - started) * 1000.0
            self.stats["render_ms"] = self.stats["render_ms"] * 0.9 + render_ms * 0.1

            if transport is not None:
                payload = bytes(buffer)
                dark_release = self.release_when_off and level == 0.0 and target == 0.0 and override_level is None
                due = payload != self._last_sent or now - last_send >= self.keepalive
                if due and not dark_release:
                    send_started = time.perf_counter()
                    error = None
                    with self._io_lock:
                        if self.transport is transport:
                            try:
                                transport.send_frame(payload)
                                self._last_sent = payload
                            except Exception as exc:  # TransportError or an unexpected hidapi failure
                                error = exc
                                self.transport = None
                    if error is not None:
                        log.warning("Lighting stream stopped: %s", error)
                        if self.on_transport_lost is not None:
                            self.on_transport_lost(transport, error)
                    else:
                        last_send = time.perf_counter()
                        sent += 1
                        ms = (last_send - send_started) * 1000.0
                        self.stats["send_ms"] = self.stats["send_ms"] * 0.9 + ms * 0.1
            if now - sent_window >= 1.0:
                self.stats["fps"] = sent / (now - sent_window)
                sent = 0
                sent_window = now

            fps = self.fps if transport is not None else 30.0
            next_frame += 1.0 / fps
            delay = next_frame - time.perf_counter()
            if delay < -0.1:
                next_frame = time.perf_counter()
            elif delay > 0:
                self._wake.wait(delay)
                self._wake.clear()
