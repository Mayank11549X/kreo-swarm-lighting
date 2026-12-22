"""Wired (USB) connection: live LED frames plus two read-only queries.

Nothing here writes the keyboard's settings or flash. Live frames are not
stored by the keyboard, and it returns to its own effect about two seconds
after the last frame.

Measured on a Kreo Swarm: one frame takes ~12 ms to send. 10-40 frames a
second are stable. Sending frames back to back (~80 a second) made the
firmware reset itself, so a minimum gap is enforced here, whatever the
caller asks for.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from .hidcaps import read_caps

log = logging.getLogger(__name__)

VENDOR_ID = 0x258A
PRODUCT_ID = 0x010C
VENDOR_USAGE_PAGE = 0xFF00
REPORT_ID = 0x06
REPORT_SIZE = 520
HEADER_SIZE = 8
LED_COUNT = 126
FRAME_BYTES = LED_COUNT * 3

CMD_LIVE = 0x08
CMD_READ_KEYMAP = 0x83
CMD_READ_CONFIG = 0x84
KEYMAP_LENGTH = 0x200
CONFIG_LENGTH = 0x80
MARKER = b"\x5a\xa5"

# Exactly the header the firmware expects for a live frame. Command 0x08
# with other header values writes keyboard memory, so never vary it.
LIVE_HEADER = bytes((REPORT_ID, CMD_LIVE, 0x00, 0x00, 0x01, 0x00, FRAME_BYTES & 0xFF, FRAME_BYTES >> 8))

MIN_FRAME_GAP = 1.0 / 45  # hard floor between frames
DEFAULT_FPS = 30
MAX_FPS = 40


class TransportError(RuntimeError):
    """The keyboard stopped accepting data (unplugged, asleep, reset...)."""


def request_packet(command: int, length: int) -> bytes:
    report = bytearray(REPORT_SIZE)
    report[:HEADER_SIZE] = bytes((REPORT_ID, command, 0x00, 0x00, 0x01, 0x00, length & 0xFF, length >> 8))
    return bytes(report)


def live_report(frame: bytes | bytearray) -> bytes:
    if len(frame) != FRAME_BYTES:
        raise ValueError(f"A live frame holds {FRAME_BYTES} bytes, got {len(frame)}")
    return LIVE_HEADER + bytes(frame) + bytes(REPORT_SIZE - HEADER_SIZE - FRAME_BYTES)


def lighting_collections(hid_module: Any) -> list[dict[str, Any]]:
    """The keyboard's lighting collection(s), found without any USB traffic."""
    found = []
    for item in hid_module.enumerate(VENDOR_ID, PRODUCT_ID):
        if item.get("usage_page") != VENDOR_USAGE_PAGE:
            continue
        caps = read_caps(item["path"])
        if caps is not None:
            if caps.feature_length == REPORT_SIZE:
                found.append(item)
        elif b"Col06" in item["path"]:  # caps unavailable: fall back to the known path
            found.append(item)
    return found


def keyboard_present(hid_module: Any) -> bool:
    return bool(hid_module.enumerate(VENDOR_ID, PRODUCT_ID))


class UsbTransport:
    kind = "usb"
    label = "USB cable"
    default_fps = DEFAULT_FPS
    max_fps = MAX_FPS
    keepalive = 0.25

    def __init__(self, device: Any, info: dict[str, Any]) -> None:
        self._device = device
        self.info = info
        self.path = info.get("path", b"")
        self.product = info.get("product_string") or "Kreo Swarm"
        self._last_send = 0.0
        self.frames_sent = 0

    @classmethod
    def open(cls, hid_module: Any, info: dict[str, Any]) -> "UsbTransport":
        device = hid_module.device()
        try:
            device.open_path(info["path"])
        except OSError as exc:
            raise TransportError(
                "Windows would not open the keyboard's lighting channel. Close other "
                "lighting apps (Kreo's software, OpenRGB, SignalRGB) and try again."
            ) from exc
        return cls(device, info)

    def send_frame(self, frame: bytes | bytearray) -> None:
        report = live_report(frame)
        # The floor is measured from the start of one frame to the start of the
        # next, so it caps the rate (45 a second) without slowing normal rates.
        wait = self._last_send + MIN_FRAME_GAP - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        self._last_send = time.perf_counter()
        result = self._device.send_feature_report(report)
        if result != REPORT_SIZE:
            raise TransportError(self._error("The keyboard stopped accepting lighting frames"))
        self.frames_sent += 1

    def read_block(self, command: int, length: int, attempts: int = 3) -> bytes | None:
        """Ask for a read-only block (keymap or settings) and validate it."""
        last = "no reply"
        for attempt in range(attempts):
            wait = self._last_send + MIN_FRAME_GAP - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            self._last_send = time.perf_counter()
            if self._device.send_feature_report(request_packet(command, length)) != REPORT_SIZE:
                raise TransportError(self._error("The keyboard did not accept a request"))
            time.sleep(0.05 if attempt == 0 else 0.08)
            try:
                response = bytes(self._device.get_feature_report(REPORT_ID, REPORT_SIZE))
            except OSError as exc:
                raise TransportError(self._error("The keyboard did not answer")) from exc
            finally:
                # A read is a second transfer: keep the next frame a full gap away.
                self._last_send = time.perf_counter()
            block = response[HEADER_SIZE : HEADER_SIZE + length]
            if len(response) < HEADER_SIZE + length or response[0] != REPORT_ID or response[1] != command:
                last = "unexpected reply"
                continue
            if block[-2:] != MARKER:
                last = "busy (no data marker)"
                continue
            return block
        log.info("Read 0x%02X gave no valid block: %s", command, last)
        return None

    def read_keymap(self) -> bytes | None:
        return self.read_block(CMD_READ_KEYMAP, KEYMAP_LENGTH)

    def read_config(self) -> bytes | None:
        return self.read_block(CMD_READ_CONFIG, CONFIG_LENGTH)

    def _error(self, message: str) -> str:
        detail = ""
        try:
            detail = self._device.error() or ""
        except Exception:  # pragma: no cover - depends on hidapi build
            pass
        return f"{message} ({detail})" if detail and detail != "Success" else message

    def close(self) -> None:
        try:
            self._device.close()
        except Exception:  # pragma: no cover
            pass
