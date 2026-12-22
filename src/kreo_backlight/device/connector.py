"""Finds the keyboard, keeps it connected, and switches links as needed.

Runs on its own thread so the window never waits for USB. Preference in
"auto" mode: the USB cable first, then the 2.4 GHz receiver. Unplugging,
sleep and resume, and the keyboard resetting itself are all recovered from
automatically.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Any, Callable

from ..core.layout import KEYS
from . import usb, wireless

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Status:
    state: str = "starting"  # starting | searching | connected | asleep | blocked | paused | error
    title: str = "Looking for your keyboard"
    detail: str = ""
    kind: str = ""  # usb | wireless | bluetooth
    conflicts: tuple[str, ...] = field(default=())

    @property
    def connected(self) -> bool:
        return self.state == "connected"


class Connector:
    SEARCH_INTERVAL = 2.0
    ASLEEP_INTERVAL = 8.0
    CONNECTED_INTERVAL = 5.0
    CONFLICT_INTERVAL = 30.0

    def __init__(
        self,
        engine: Any,
        on_status: Callable[[Status], None],
        on_keymap: Callable[[bytes | None, str], None],
        preference: Callable[[], str] = lambda: "auto",
        usb_fps: Callable[[], float] = lambda: usb.DEFAULT_FPS,
        key_guard: Callable[[], bool] = lambda: True,
        find_conflicts: Callable[[], list[str]] = lambda: [],
        hid_module: Any = None,
    ) -> None:
        self.engine = engine
        self.on_status = on_status
        self.on_keymap = on_keymap
        self.preference = preference
        self.usb_fps = usb_fps
        self.key_guard = key_guard
        self.find_conflicts = find_conflicts
        self.hid = hid_module
        self.status = Status()
        self.transport: Any = None
        self._lost: list[tuple[Any, Exception]] = []
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._paused = False
        self._want_keymap = False
        self._want_reconnect = False
        self._conflicts: tuple[str, ...] = ()
        self._conflicts_checked = 0.0
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="connector", daemon=True)

    # --- control -------------------------------------------------------------
    def start(self) -> None:
        if self.hid is None:
            try:
                import hid  # hidapi

                self.hid = hid
            except ImportError:
                self._set(Status("error", "A required part is missing",
                                 "The hidapi package isn't installed. Run the installer again."))
                return
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread.is_alive():
            self._thread.join(3)
        self._drop()

    def wake(self) -> None:
        self._wake.set()

    def reconnect(self) -> None:
        self._want_reconnect = True
        self._wake.set()

    def pause(self) -> None:
        """Computer going to sleep: let go of the keyboard."""
        self._paused = True
        self._wake.set()

    def resume(self) -> None:
        self._paused = False
        self._wake.set()

    def request_keymap(self) -> None:
        self._want_keymap = True
        self._wake.set()

    def transport_lost(self, transport: Any, error: Exception) -> None:
        """Called by the engine when a frame could not be sent."""
        with self._lock:
            self._lost.append((transport, error))
        self._wake.set()

    # --- the thread ---------------------------------------------------------
    def _run(self) -> None:
        self._set(Status("searching", "Looking for your keyboard"))
        timeout = 0.0
        while not self._stop.is_set():
            self._wake.wait(timeout)
            self._wake.clear()
            if self._stop.is_set():
                break
            try:
                timeout = self._step()
            except Exception:
                log.exception("Connection check failed")
                self._drop()
                self._set(Status("error", "Lost the keyboard", "Trying again in a few seconds."))
                timeout = 3.0

    def _step(self) -> float:
        now = time.monotonic()
        if now - self._conflicts_checked > self.CONFLICT_INTERVAL:
            self._conflicts_checked = now
            conflicts = tuple(self.find_conflicts())
            if conflicts != self._conflicts:
                self._conflicts = conflicts
                self._set(replace(self.status, conflicts=conflicts))

        with self._lock:
            lost, self._lost = self._lost, []
        for transport, error in lost:
            if transport is self.transport:
                log.info("Keyboard connection lost: %s", error)
                self._drop()
                self._set(Status("searching", "Lost the keyboard", "Reconnecting...", conflicts=self._conflicts))
                return 1.0  # give Windows a moment to finish re-detecting it

        if self._paused:
            self._drop()
            self._set(Status("paused", "Paused while the computer sleeps", conflicts=self._conflicts))
            return 3600.0

        if self._want_reconnect:
            self._want_reconnect = False
            self._drop()

        if self.transport is not None:
            if self._want_keymap and self.transport.kind == "usb":
                self._want_keymap = False
                self._read_keymap()
            if self._better_link_available():
                log.info("Switching to the USB cable")
                self._drop()
            else:
                return self.CONNECTED_INTERVAL
        return self._connect()

    def _better_link_available(self) -> bool:
        if self.transport is None or self.transport.kind == "usb":
            return False
        if self.preference() not in ("auto", "usb"):
            return False
        return bool(usb.lighting_collections(self.hid))

    def _connect(self) -> float:
        preference = self.preference()
        problems: list[str] = []
        if preference in ("auto", "usb"):
            result = self._connect_usb(problems)
            if result:
                return self.CONNECTED_INTERVAL
        if preference in ("auto", "wireless"):
            result = self._connect_wireless(problems)
            if result == "connected":
                return self.CONNECTED_INTERVAL
            if result == "asleep":
                return self.ASLEEP_INTERVAL
        if problems:
            self._set(Status("blocked", "The keyboard is busy", problems[0], conflicts=self._conflicts))
            return self.SEARCH_INTERVAL * 2
        if self._bluetooth_only():
            self._set(Status(
                "bluetooth", "Connected by Bluetooth, which can't control the lights",
                "The keyboard's firmware has no lighting channel over Bluetooth. Typing works as normal. "
                "For custom lighting, use the USB cable or the 2.4 GHz receiver.",
                "bluetooth", self._conflicts,
            ))
            return self.SEARCH_INTERVAL
        if preference == "usb":
            detail = "Plug the keyboard in with its USB cable and set its switch to wired mode."
        elif preference == "wireless":
            detail = "Plug in the 2.4 GHz receiver and switch the keyboard to 2.4 GHz mode."
        else:
            detail = "Plug in the USB cable or the 2.4 GHz receiver."
        self._set(Status("searching", "Looking for your keyboard", detail, conflicts=self._conflicts))
        return self.SEARCH_INTERVAL

    def _bluetooth_only(self) -> bool:
        try:
            return wireless.bluetooth_present(self.hid)
        except Exception:  # enumeration hiccups must never stop the search
            return False

    def _connect_usb(self, problems: list[str]) -> bool:
        for info in usb.lighting_collections(self.hid):
            try:
                transport = usb.UsbTransport.open(self.hid, info)
            except usb.TransportError as exc:
                problems.append(str(exc))
                continue
            self.transport = transport
            self._read_keymap(before_streaming=True)
            if self.transport is None:
                continue
            self.engine.attach(transport, self.usb_fps())
            self._set(Status("connected", "Connected by USB cable", "", "usb", self._conflicts))
            return True
        return False

    def _connect_wireless(self, problems: list[str]) -> str:
        found = wireless.lighting_collections(self.hid)
        if not found:
            return ""
        result = ""
        for info, kind in found:
            try:
                transport = wireless.WirelessTransport.open(self.hid, info, kind)
            except wireless.TransportError as exc:
                problems.append(str(exc))
                continue
            transport.leds = tuple(key.led for key in KEYS)
            if not self.key_guard():
                transport.close()
                result = result or "asleep"
                continue
            if transport.probe():
                self.transport = transport
                self.engine.attach(transport, transport.default_fps)
                title = "Connected by 2.4 GHz receiver" if kind == "wireless" else "Connected by Bluetooth"
                detail = ("Wireless loses too much lighting data, so animations look choppy. "
                          "Connect the USB-C cable for smooth lighting.")
                self._set(Status("connected", title, detail, kind, self._conflicts))
                return "connected"
            transport.close()
            result = "asleep"
        if result == "asleep":
            self._set(Status(
                "asleep", "The receiver is plugged in, but the keyboard isn't answering",
                "Turn the keyboard on and switch it to 2.4 GHz mode, or press a key to wake it.",
                conflicts=self._conflicts,
            ))
        return result

    def _read_keymap(self, before_streaming: bool = False) -> None:
        transport = self.transport
        if transport is None or transport.kind != "usb":
            return
        if not self.key_guard():
            log.info("Keys held; keymap read skipped for now")
            self.on_keymap(None, "busy")
            return
        try:
            if before_streaming:
                table = transport.read_keymap()
            else:
                table = self.engine.run_exclusive(lambda t: t.read_keymap())
        except usb.TransportError as exc:
            log.warning("Keymap read failed: %s", exc)
            if before_streaming:
                self._drop()
            self.on_keymap(None, "error")
            return
        self.on_keymap(table, "usb" if table else "error")

    def _drop(self) -> None:
        transport = self.engine.detach() if self.engine is not None else None
        for item in {id(t): t for t in (transport, self.transport) if t is not None}.values():
            try:
                item.close()
            except Exception:  # pragma: no cover
                pass
        self.transport = None

    def _set(self, status: Status) -> None:
        if status == self.status:
            return
        self.status = status
        try:
            self.on_status(status)
        except Exception:  # pragma: no cover
            log.exception("Status listener failed")
