"""2.4 GHz receiver (and experimental Bluetooth) live lighting.

The receiver takes 20-byte output reports (report 0x13). A live frame lists
colour groups ``[R, G, B, count, led...]``; LEDs that are not listed go
dark. A frame is split over several packets with a short gap between them,
because packets sent closer together get dropped. Frames longer than nine
packets (126 bytes) are lost more often, so busy frames are reduced to a few
shared colours first. About 14 frames a second get through.

This follows the format tested on the same receiver (3554:FA09) by the
open-source Lumen75 project.
"""

from __future__ import annotations

import logging
import math
import time
from typing import Any, Iterable, Sequence

log = logging.getLogger(__name__)

VENDOR_ID = 0x3554
RECEIVER_PID = 0xFA09
BLUETOOTH_PIDS = (0xFA07, 0xFA08)
USAGE_PAGE = 0xFF02
USAGE = 0x02

REPORT_ID = 0x13
PACKET_LEN = 20
CHUNK = 14

CMD_READ = 0x44
SUB_CONFIRM = 0x01
SUB_CONFIG = 0x0A
CONFIG_FRAGMENTS = 10

CMD_LIVE = 0x88
LIVE_KEYS = 1
LIVE_BUDGET = 126
LIVE_GAP = 0.005
LIVE_GAP_BLUETOOTH = 0.010
DARK = 3  # channel values at or below this are sent as "off"


class TransportError(RuntimeError):
    pass


def checksum(packet: bytes | bytearray) -> int:
    return sum(packet[:19]) & 0xFF


def build_packet(command: int, total: int, index: int, sub: int, chunk: bytes | bytearray) -> bytes:
    if len(chunk) > CHUNK:
        raise ValueError("A packet carries at most 14 payload bytes")
    packet = bytearray(PACKET_LEN)
    packet[0] = REPORT_ID
    packet[1] = command
    packet[2] = total
    packet[3] = index
    packet[4] = (sub << 4) | len(chunk)
    packet[5 : 5 + len(chunk)] = chunk
    packet[19] = checksum(packet)
    return bytes(packet)


def split_packets(command: int, sub: int, data: bytes | bytearray) -> list[bytes]:
    if not data:
        return [build_packet(command, 1, 0, sub, b"")]
    total = math.ceil(len(data) / CHUNK)
    return [build_packet(command, total, i, sub, data[i * CHUNK : (i + 1) * CHUNK]) for i in range(total)]


def is_valid_packet(packet: bytes | bytearray) -> bool:
    return len(packet) >= PACKET_LEN and packet[0] == REPORT_ID and packet[19] == checksum(packet)


# --- fitting a frame into the budget -------------------------------------

_WEIGHTS = (1.0, 1.25, 0.8)  # the eye separates greens best and blues least


def _median_cut(items: list[tuple[int, tuple[int, int, int]]], boxes_wanted: int) -> list[list[tuple[int, tuple[int, int, int]]]]:
    boxes = [items]
    while len(boxes) < boxes_wanted:
        best_index = -1
        best_channel = 0
        best_score = 0.0
        for index, box in enumerate(boxes):
            if len(box) < 2:
                continue
            for channel in range(3):
                values = [color[channel] for _, color in box]
                spread = (max(values) - min(values)) * _WEIGHTS[channel]
                score = spread * math.sqrt(len(box))
                if score > best_score:
                    best_score, best_index, best_channel = score, index, channel
        if best_index < 0 or best_score < 6:
            break
        box = sorted(boxes.pop(best_index), key=lambda item: item[1][best_channel])
        middle = len(box) // 2
        boxes.extend((box[:middle], box[middle:]))
    return boxes


def group_colors(led_colors: Iterable[tuple[int, tuple[int, int, int]]], budget: int = LIVE_BUDGET) -> list[tuple[tuple[int, int, int], list[int]]]:
    """Group LEDs by colour so the frame fits the budget, merging similar colours."""
    lit = [(led, color) for led, color in led_colors if max(color) > DARK]
    if not lit:
        return []
    exact: dict[tuple[int, int, int], list[int]] = {}
    for led, color in lit:
        exact.setdefault(color, []).append(led)
    max_groups = max(1, (budget - len(lit)) // 4)
    if len(exact) <= max_groups:
        return [(color, sorted(leds)) for color, leds in exact.items()]
    groups = []
    for box in _median_cut(lit, max_groups):
        count = len(box)
        color = tuple(round(sum(c[ch] for _, c in box) / count) for ch in range(3))
        groups.append((color, sorted(led for led, _ in box)))
    return groups  # type: ignore[return-value]


def live_payload(groups: Sequence[tuple[tuple[int, int, int], Sequence[int]]]) -> bytes:
    out = bytearray()
    for color, leds in groups:
        if not leds or max(color) <= DARK:
            continue
        out += bytes(color)
        out.append(len(leds))
        out += bytes(sorted(leds))
    if not out:
        return bytes((0, 0, 0, 1, 0))  # one dark key: everything off
    return bytes(out)


def frame_packets(frame: bytes | bytearray, leds: Iterable[int]) -> tuple[list[bytes], list[tuple[tuple[int, int, int], list[int]]]]:
    items = [(led, (frame[led * 3], frame[led * 3 + 1], frame[led * 3 + 2])) for led in leds]
    groups = group_colors(items)
    payload = live_payload(groups)
    if len(payload) > LIVE_BUDGET:  # cannot happen with <= 122 lit LEDs, but stay safe
        payload = payload[:LIVE_BUDGET]
    return split_packets(CMD_LIVE, LIVE_KEYS, payload), groups


# --- discovery and the transport -----------------------------------------

def lighting_collections(hid_module: Any) -> list[tuple[dict[str, Any], str]]:
    found = []
    for pid, kind in ((RECEIVER_PID, "wireless"), *((p, "bluetooth") for p in BLUETOOTH_PIDS)):
        for item in hid_module.enumerate(VENDOR_ID, pid):
            if item.get("usage_page") == USAGE_PAGE and item.get("usage") == USAGE:
                found.append((item, kind))
    return found


def bluetooth_present(hid_module: Any) -> bool:
    return any(hid_module.enumerate(VENDOR_ID, pid) for pid in BLUETOOTH_PIDS)


class WirelessTransport:
    default_fps = 14
    max_fps = 16

    def __init__(self, device: Any, info: dict[str, Any], kind: str) -> None:
        self._device = device
        self.info = info
        self.kind = kind
        self.path = info.get("path", b"")
        self.label = "2.4 GHz receiver" if kind == "wireless" else "Bluetooth (experimental)"
        self.product = "Kreo Swarm"
        self.gap = LIVE_GAP if kind == "wireless" else LIVE_GAP_BLUETOOTH
        self.keepalive = 0.6
        self.leds: tuple[int, ...] = ()
        self.frames_sent = 0
        self.last_groups: list[tuple[tuple[int, int, int], list[int]]] = []

    @classmethod
    def open(cls, hid_module: Any, info: dict[str, Any], kind: str) -> "WirelessTransport":
        device = hid_module.device()
        try:
            device.open_path(info["path"])
        except OSError as exc:
            raise TransportError("Windows would not open the 2.4 GHz receiver's lighting channel.") from exc
        return cls(device, info, kind)

    def send_frame(self, frame: bytes | bytearray) -> None:
        packets, groups = frame_packets(frame, self.leds or range(len(frame) // 3))
        for packet in packets:
            if self._device.write(packet) < 0:
                raise TransportError("The receiver stopped accepting lighting frames")
            time.sleep(self.gap)
        self._drain()
        self.last_groups = groups
        self.frames_sent += 1

    def _drain(self, limit: int = 12) -> None:
        for _ in range(limit):
            try:
                data = self._device.read(64, 2)
            except OSError as exc:
                raise TransportError("The receiver disconnected") from exc
            if not data:
                return

    def probe(self, timeout_ms: int = 300, attempts: int = 2) -> bool:
        """Read-only check that a keyboard answers through this link."""
        # "13 44 01 00": read the settings block, one request packet. The reply
        # comes back as ten packets "13 44 0A <index>" (byte 2 = packet count).
        request = build_packet(CMD_READ, SUB_CONFIRM, 0, 0, b"")
        for _ in range(attempts):
            seen: set[int] = set()
            if self._device.write(request) < 0:
                return False
            deadline = time.monotonic() + timeout_ms / 1000 * 2
            while time.monotonic() < deadline and len(seen) < CONFIG_FRAGMENTS:
                try:
                    data = bytes(self._device.read(64, timeout_ms))
                except OSError:
                    return False
                if not data:
                    break
                if is_valid_packet(data) and data[1] == CMD_READ and data[2] == SUB_CONFIG and data[3] < CONFIG_FRAGMENTS:
                    seen.add(data[3])
            if len(seen) == CONFIG_FRAGMENTS:
                time.sleep(0.3)  # the receiver ignores traffic sent straight after a reply
                self._drain()
                return True
            time.sleep(0.3)
        return False

    def close(self) -> None:
        try:
            self._device.close()
        except Exception:  # pragma: no cover
            pass
