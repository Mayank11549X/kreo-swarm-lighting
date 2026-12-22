"""Key presses and system events from Windows, without a keyboard hook.

The old version installed a low-level keyboard hook written in Python, which
puts every key press on the PC behind the Python interpreter (adding lag
when the app is busy, and Windows silently removes slow hooks). Raw Input
is read-only and asynchronous: Windows posts a copy of each key event to
a hidden window and never waits for us.

Raw Input also says which device sent each key, so reactions can follow only
the Swarm and ignore other keyboards and software-injected keys.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from ctypes import wintypes
from typing import Callable

from ..core import keycodes
from ..core.keymap import KeyLookup
from ..core.layout import Key

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"

KREO_DEVICE_TAGS = ("vid_258a&pid_010c", "vid_3554&pid_fa0", "vid&023554_pid&fa0", "vid&013554_pid&fa0")


def is_kreo_device(name: str) -> bool:
    lowered = name.lower()
    return any(tag in lowered for tag in KREO_DEVICE_TAGS)


# --- turning raw codes into lit keys ----------------------------------------

class KeyRouter:
    """Turn key codes into presses of physical keys.

    Keys the firmware maps to shortcuts (for example F5 sending Win+L) arrive
    as several codes at once. Codes that could belong to such a shortcut wait
    a few milliseconds; if the whole shortcut arrives together, the key that
    sends it lights instead of each modifier.
    """

    WINDOW = 0.03
    HOLD_CHECK = 2.0
    MEDIA_HOLD = 1.5

    def __init__(self, emit: Callable[[str, Key], None], key_is_down: Callable[[int], bool] | None = None) -> None:
        self.emit = emit
        self.key_is_down = key_is_down
        self.lookup = KeyLookup.build(None)
        self.held: dict[int, list[float]] = {}  # code -> [pressed at, vkey]
        self.pending: list[tuple[int, float]] = []
        self.claimed: dict[int, Key] = {}
        self.lit: dict[int, Key] = {}
        self._involved: set[int] = set()
        self._lock = threading.RLock()

    def set_lookup(self, lookup: KeyLookup) -> None:
        with self._lock:
            self.release_all()
            self.lookup = lookup
            involved: set[int] = set()
            for need, code, _ in lookup.shortcuts:
                involved.add(code)
                for usage, bit in keycodes.MODIFIER_BITS.items():
                    if need & bit:
                        involved.add(usage)
            self._involved = involved

    def key_event(self, code: int, down: bool, now: float, vkey: int = 0) -> None:
        with self._lock:
            if down:
                if code in self.held:
                    self.held[code][0] = now if code & keycodes.CONSUMER else self.held[code][0]
                    return  # auto-repeat
                self.held[code] = [now, vkey]
                if code in self._involved:
                    self.pending.append((code, now))
                    self._match()
                else:
                    self._press(code)
                return
            self.held.pop(code, None)
            if any(c == code for c, _ in self.pending):
                self._flush(now, only=code)
            shortcut = self.claimed.pop(code, None)
            if shortcut is not None:
                for other in [c for c, k in self.claimed.items() if k is shortcut]:
                    del self.claimed[other]
                self.emit("release", shortcut)
                return
            key = self.lit.pop(code, None)
            if key is not None and key not in self.lit.values():
                self.emit("release", key)

    def poll(self, now: float) -> None:
        """Call regularly: flushes waiting codes and drops lost key releases."""
        with self._lock:
            if self.pending:
                self._flush(now)
            for code, (since, vkey) in list(self.held.items()):
                age = now - since
                if code & keycodes.CONSUMER:
                    if age > self.MEDIA_HOLD:
                        self.key_event(code, False, now)
                elif age > self.HOLD_CHECK:
                    if self.key_is_down is not None and vkey and self.key_is_down(int(vkey)):
                        self.held[code][0] = now - self.HOLD_CHECK + 0.5  # check again in 0.5 s
                    else:
                        self.key_event(code, False, now)

    def release_all(self) -> None:
        with self._lock:
            self.pending.clear()
            self.held.clear()
            released = set()
            for key in list(self.claimed.values()) + list(self.lit.values()):
                if key.id not in released:
                    released.add(key.id)
                    self.emit("release", key)
            self.claimed.clear()
            self.lit.clear()

    # internals ------------------------------------------------------------
    def _press(self, code: int) -> None:
        key = self.lookup.key_for(code)
        if key is None:
            return
        already = key in self.lit.values() or key in self.claimed.values()
        self.lit[code] = key
        if not already:
            self.emit("press", key)

    def _match(self) -> None:
        codes = {code for code, _ in self.pending}
        mods = 0
        for code in codes:
            mods |= keycodes.MODIFIER_BITS.get(code, 0)
        for need, code, key in self.lookup.shortcuts:
            if code in codes and mods & need == need:
                used = {code} | {u for u, bit in keycodes.MODIFIER_BITS.items() if need & bit and u in codes}
                self.pending = [(c, t) for c, t in self.pending if c not in used]
                for c in used:
                    self.claimed[c] = key
                self.emit("press", key)
                return

    def _flush(self, now: float, only: int | None = None) -> None:
        keep = []
        for code, since in self.pending:
            if code == only or now - since >= self.WINDOW:
                self._press(code)
            else:
                keep.append((code, since))
        self.pending = keep


# --- Windows plumbing --------------------------------------------------------

if IS_WINDOWS:
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON),
        ]

    class RAWINPUTDEVICE(ctypes.Structure):
        _fields_ = [("usUsagePage", wintypes.USHORT), ("usUsage", wintypes.USHORT),
                    ("dwFlags", wintypes.DWORD), ("hwndTarget", wintypes.HWND)]

    class RAWINPUTHEADER(ctypes.Structure):
        _fields_ = [("dwType", wintypes.DWORD), ("dwSize", wintypes.DWORD),
                    ("hDevice", wintypes.HANDLE), ("wParam", wintypes.WPARAM)]

    class RAWKEYBOARD(ctypes.Structure):
        _fields_ = [("MakeCode", wintypes.USHORT), ("Flags", wintypes.USHORT), ("Reserved", wintypes.USHORT),
                    ("VKey", wintypes.USHORT), ("Message", wintypes.UINT), ("ExtraInformation", wintypes.ULONG)]

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8)]

    class POWERBROADCAST_SETTING(ctypes.Structure):
        _fields_ = [("PowerSetting", GUID), ("DataLength", wintypes.DWORD), ("Data", wintypes.DWORD)]

    class MSG(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT), ("wParam", wintypes.WPARAM),
                    ("lParam", wintypes.LPARAM), ("time", wintypes.DWORD), ("pt", wintypes.POINT),
                    ("lPrivate", wintypes.DWORD)]

    GUID_CONSOLE_DISPLAY_STATE = GUID(0x6FE69556, 0x704A, 0x47A0, (ctypes.c_ubyte * 8)(0x8F, 0x24, 0xC2, 0x8D, 0x93, 0x6F, 0xDA, 0x47))

WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_INPUT = 0x00FF
WM_INPUT_DEVICE_CHANGE = 0x00FE
WM_DEVICECHANGE = 0x0219
WM_POWERBROADCAST = 0x0218
WM_WTSSESSION_CHANGE = 0x02B1
RIM_TYPEKEYBOARD = 1
RIM_TYPEHID = 2
RID_INPUT = 0x10000003
RIDI_DEVICENAME = 0x20000007
RIDI_PREPARSEDDATA = 0x20000005
RIDEV_INPUTSINK = 0x00000100
RIDEV_DEVNOTIFY = 0x00002000
RI_KEY_BREAK = 1
RI_KEY_E0 = 2
RI_KEY_E1 = 4
PBT_APMSUSPEND = 0x4
PBT_APMRESUMESUSPEND = 0x7
PBT_APMRESUMEAUTOMATIC = 0x12
PBT_POWERSETTINGCHANGE = 0x8013
WTS_SESSION_LOCK = 0x7
WTS_SESSION_UNLOCK = 0x8
HIDP_STATUS_SUCCESS = 0x00110000


class SystemListener:
    """Runs a hidden window that receives key input and system notifications.

    Callbacks run on the listener's own thread:
      on_key(code, down, vkey, from_kreo)
      on_system(event)  # "lock", "unlock", "display_off", "display_on", "display_dim",
                        # "suspend", "resume", "devices"
    """

    def __init__(self, on_key: Callable[[int, bool, int, bool], None], on_system: Callable[[str], None]) -> None:
        self.on_key = on_key
        self.on_system = on_system
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._hwnd = None
        self._thread_id = 0
        self._names: dict[int, str] = {}
        self._preparsed: dict[int, ctypes.Array | None] = {}
        self._media_down: dict[int, set[int]] = {}
        self.error: str | None = None

    def start(self) -> bool:
        if not IS_WINDOWS:
            self.error = "Key reactions need Windows"
            return False
        self._thread = threading.Thread(target=self._run, name="system-input", daemon=True)
        self._thread.start()
        self._ready.wait(5)
        return self.error is None

    def stop(self) -> None:
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT
        if self._thread is not None:
            self._thread.join(2)

    # the window thread -------------------------------------------------------
    def _run(self) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._user32 = user32
        self._hid = ctypes.WinDLL("hid")
        self._thread_id = kernel32.GetCurrentThreadId()
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.GetRawInputData.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPVOID,
                                           ctypes.POINTER(wintypes.UINT), wintypes.UINT]
        user32.GetRawInputData.restype = wintypes.UINT
        user32.GetRawInputDeviceInfoW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPVOID,
                                                  ctypes.POINTER(wintypes.UINT)]
        user32.GetRawInputDeviceInfoW.restype = wintypes.UINT
        user32.RegisterRawInputDevices.argtypes = [ctypes.POINTER(RAWINPUTDEVICE), wintypes.UINT, wintypes.UINT]
        user32.RegisterRawInputDevices.restype = wintypes.BOOL
        user32.RegisterPowerSettingNotification.argtypes = [wintypes.HANDLE, ctypes.POINTER(GUID), wintypes.DWORD]
        user32.RegisterPowerSettingNotification.restype = wintypes.HANDLE
        user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
        user32.DispatchMessageW.restype = LRESULT
        self._hid.HidP_GetUsages.argtypes = [
            ctypes.c_int, wintypes.USHORT, wintypes.USHORT, ctypes.POINTER(wintypes.USHORT),
            ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p, ctypes.c_void_p, wintypes.ULONG,
        ]
        self._hid.HidP_GetUsages.restype = ctypes.c_long

        self._proc = WNDPROC(self._wndproc)  # keep a reference: the window calls into it
        instance = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._proc
        wc.hInstance = instance
        wc.lpszClassName = "KreoSwarmLightingEvents"
        user32.RegisterClassExW(ctypes.byref(wc))
        # A real (hidden) top-level window: broadcasts such as device and power
        # changes do not reach message-only windows.
        hwnd = user32.CreateWindowExW(0x00000080, wc.lpszClassName, "Kreo Swarm Lighting events", 0,
                                      0, 0, 0, 0, None, None, instance, None)
        if not hwnd:
            self.error = f"Could not create the input window ({ctypes.get_last_error()})"
            self._ready.set()
            return
        self._hwnd = hwnd
        devices = (RAWINPUTDEVICE * 2)(
            RAWINPUTDEVICE(0x01, 0x06, RIDEV_INPUTSINK | RIDEV_DEVNOTIFY, hwnd),
            RAWINPUTDEVICE(0x0C, 0x01, RIDEV_INPUTSINK | RIDEV_DEVNOTIFY, hwnd),
        )
        if not user32.RegisterRawInputDevices(devices, 2, ctypes.sizeof(RAWINPUTDEVICE)):
            self.error = f"Windows refused key input ({ctypes.get_last_error()})"
        try:
            ctypes.WinDLL("wtsapi32").WTSRegisterSessionNotification(hwnd, 0)
        except OSError:
            log.warning("Lock notifications unavailable")
        self._power = user32.RegisterPowerSettingNotification(hwnd, ctypes.byref(GUID_CONSOLE_DISPLAY_STATE), 0)
        self._ready.set()

        msg = MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(msg))
        try:
            ctypes.WinDLL("wtsapi32").WTSUnRegisterSessionNotification(hwnd)
        except OSError:
            pass
        user32.DestroyWindow(hwnd)

    def _wndproc(self, hwnd, message, wparam, lparam):
        try:
            if message == WM_INPUT:
                self._on_input(lparam)
                # Let Windows clean up the input buffer.
                return self._user32.DefWindowProcW(hwnd, message, wparam, lparam)
            if message == WM_INPUT_DEVICE_CHANGE:
                self._names.pop(int(lparam or 0), None)
                self._preparsed.pop(int(lparam or 0), None)
                self.on_system("devices")
                return 0
            if message == WM_DEVICECHANGE:
                if wparam in (0x0007, 0x8000, 0x8004):  # nodes changed, arrival, removal
                    self.on_system("devices")
                return 1
            if message == WM_WTSSESSION_CHANGE:
                if wparam == WTS_SESSION_LOCK:
                    self.on_system("lock")
                elif wparam == WTS_SESSION_UNLOCK:
                    self.on_system("unlock")
                return 0
            if message == WM_POWERBROADCAST:
                if wparam == PBT_APMSUSPEND:
                    self.on_system("suspend")
                elif wparam in (PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC):
                    self.on_system("resume")
                elif wparam == PBT_POWERSETTINGCHANGE and lparam:
                    setting = POWERBROADCAST_SETTING.from_address(lparam)
                    state = setting.Data & 0xFF
                    self.on_system({0: "display_off", 1: "display_on", 2: "display_dim"}.get(state, "display_on"))
                return 1
        except Exception:  # never let an exception escape into Windows
            log.exception("Input window message %#x failed", message)
        return self._user32.DefWindowProcW(hwnd, message, wparam, lparam)

    def _device_name(self, handle: int) -> str:
        name = self._names.get(handle)
        if name is None:
            size = wintypes.UINT(0)
            self._user32.GetRawInputDeviceInfoW(handle, RIDI_DEVICENAME, None, ctypes.byref(size))
            buffer = ctypes.create_unicode_buffer(size.value + 1)
            if self._user32.GetRawInputDeviceInfoW(handle, RIDI_DEVICENAME, buffer, ctypes.byref(size)) > 0:
                name = buffer.value
            else:
                name = ""
            self._names[handle] = name
        return name

    def _on_input(self, lparam) -> None:
        size = wintypes.UINT(0)
        header_size = ctypes.sizeof(RAWINPUTHEADER)
        self._user32.GetRawInputData(lparam, RID_INPUT, None, ctypes.byref(size), header_size)
        if not size.value:
            return
        buffer = ctypes.create_string_buffer(size.value)
        if self._user32.GetRawInputData(lparam, RID_INPUT, buffer, ctypes.byref(size), header_size) == 0xFFFFFFFF:
            return
        header = RAWINPUTHEADER.from_buffer(buffer)
        handle = int(header.hDevice or 0)
        if not handle:
            return  # injected by software (SendInput), not typed
        from_kreo = is_kreo_device(self._device_name(handle))
        if header.dwType == RIM_TYPEKEYBOARD:
            kb = RAWKEYBOARD.from_buffer(buffer, header_size)
            if kb.VKey == 0xFF:  # second half of Pause, or a filler event
                return
            code = keycodes.usage_from_scancode(kb.MakeCode, bool(kb.Flags & RI_KEY_E0), bool(kb.Flags & RI_KEY_E1), kb.VKey)
            if code is not None:
                self.on_key(code, not kb.Flags & RI_KEY_BREAK, int(kb.VKey), from_kreo)
        elif header.dwType == RIM_TYPEHID:
            report_size = int.from_bytes(buffer.raw[header_size : header_size + 4], "little")
            count = int.from_bytes(buffer.raw[header_size + 4 : header_size + 8], "little")
            data = buffer.raw[header_size + 8 : header_size + 8 + report_size * count]
            for n in range(count):
                self._on_media_report(handle, data[n * report_size : (n + 1) * report_size], from_kreo)

    def _on_media_report(self, handle: int, report: bytes, from_kreo: bool) -> None:
        usages = self._media_usages(handle, report)
        if usages is None:
            return
        before = self._media_down.get(handle, set())
        for usage in usages - before:
            self.on_key(keycodes.consumer(usage), True, 0, from_kreo)
        for usage in before - usages:
            self.on_key(keycodes.consumer(usage), False, 0, from_kreo)
        self._media_down[handle] = usages

    def _media_usages(self, handle: int, report: bytes) -> set[int] | None:
        if handle not in self._preparsed:
            size = wintypes.UINT(0)
            self._user32.GetRawInputDeviceInfoW(handle, RIDI_PREPARSEDDATA, None, ctypes.byref(size))
            data = ctypes.create_string_buffer(size.value) if size.value else None
            if data is not None and self._user32.GetRawInputDeviceInfoW(handle, RIDI_PREPARSEDDATA, data, ctypes.byref(size)) <= 0:
                data = None
            self._preparsed[handle] = data
        preparsed = self._preparsed[handle]
        if preparsed is not None:
            usages = (wintypes.USHORT * 16)()
            length = wintypes.ULONG(16)
            report_buffer = ctypes.create_string_buffer(report, len(report))
            status = self._hid.HidP_GetUsages(0, 0x0C, 0, usages, ctypes.byref(length), preparsed,
                                              report_buffer, len(report)) & 0xFFFFFFFF
            if status == HIDP_STATUS_SUCCESS:
                return {usages[i] for i in range(length.value) if usages[i]}
            if status == 0xC0110005:  # HIDP_STATUS_INCOMPATIBLE_REPORT_ID: another report on this device
                return None
        if len(report) < 3:
            return None
        found = set()
        for i in range(1, len(report) - 1, 2):  # fall back: 16-bit usages after the report ID
            value = report[i] | report[i + 1] << 8
            if value:
                found.add(value)
        return found


def key_is_down(vkey: int) -> bool:
    if not IS_WINDOWS:
        return False
    return bool(ctypes.windll.user32.GetAsyncKeyState(vkey) & 0x8000)


def now() -> float:
    return time.perf_counter()
