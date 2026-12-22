"""Small Windows integrations: autostart, idle time, title bar, processes."""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"
APP_NAME = "Kreo Swarm Lighting"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "KreoSwarmLighting"

# Other programs that drive this keyboard's lighting and would fight with us.
CONFLICTING_APPS = {
    "openrgb.exe": "OpenRGB",
    "signalrgb.exe": "SignalRGB",
    "oemdrv.exe": "the keyboard maker's lighting software",
}


def _user32():
    return ctypes.WinDLL("user32", use_last_error=True)


# --- launching ------------------------------------------------------------

def launch_command(minimized: bool = True) -> str:
    """The command line that starts this app, for autostart and shortcuts."""
    args = " --minimized" if minimized else ""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"{args}'
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    runner = pythonw if pythonw.exists() else exe
    return f'"{runner}" -m kreo_backlight{args}'


def autostart_enabled() -> bool:
    if not IS_WINDOWS:
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, RUN_VALUE)
            return bool(value)
    except OSError:
        return False


def set_autostart(enabled: bool) -> None:
    if not IS_WINDOWS:
        return
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, launch_command(minimized=True))
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass


def refresh_autostart_command() -> None:
    """Keep the autostart entry pointing at this copy of the app."""
    if autostart_enabled():
        try:
            set_autostart(True)
        except OSError:
            log.warning("Could not refresh the autostart entry", exc_info=True)


def create_start_menu_shortcut() -> Path:
    """Add a Start menu shortcut (Windows Script Host does the .lnk work)."""
    programs = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    link = programs / f"{APP_NAME}.lnk"
    command = launch_command(minimized=False)
    if command.startswith('"'):
        target, _, arguments = command[1:].partition('" ')
        target = target.rstrip('"')
    else:
        target, _, arguments = command.partition(" ")
    workdir = str(Path(target).parent)
    script = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:KSL_LINK);"
        "$s.TargetPath=$env:KSL_TARGET;$s.Arguments=$env:KSL_ARGS;"
        "$s.WorkingDirectory=$env:KSL_DIR;$s.Description='Lighting for the Kreo Swarm keyboard';$s.Save()"
    )
    env = dict(os.environ, KSL_LINK=str(link), KSL_TARGET=target, KSL_ARGS=arguments, KSL_DIR=workdir)
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        check=True, env=env, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=30,
    )
    return link


def open_folder(path: Path) -> None:
    if IS_WINDOWS:
        os.startfile(str(path))  # noqa: S606 - opening a local folder in Explorer


# --- input state ----------------------------------------------------------

class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds() -> float:
    """Seconds since the last keyboard or mouse input anywhere on the PC."""
    if not IS_WINDOWS:
        return 0.0
    info = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
    if not _user32().GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
    return ((now - info.dwTime) & 0xFFFFFFFF) / 1000.0


_SKIP_VK = {0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0xE5, 0xE7}


def any_key_held() -> bool:
    """True while any keyboard key is down (mouse buttons are ignored)."""
    if not IS_WINDOWS:
        return False
    get = _user32().GetAsyncKeyState
    return any(get(vk) & 0x8000 for vk in range(0x08, 0xFF) if vk not in _SKIP_VK)


def wait_for_keys_released(quiet: float = 0.35, limit: float = 3.0) -> bool:
    """Wait until no key has been held for `quiet` seconds (False on timeout).

    While the keyboard answers a settings request it can miss the release of
    a key pressed at that moment, and Windows then repeats that key. Asking
    only while nothing is held avoids it.
    """
    import time

    start = time.monotonic()
    last_down = start - quiet
    while True:
        now = time.monotonic()
        if any_key_held():
            last_down = now
        elif now - last_down >= quiet:
            return True
        if now - start > limit:
            return False
        time.sleep(0.02)


# --- processes ------------------------------------------------------------

class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def running_process_names() -> set[str]:
    if not IS_WINDOWS:
        return set()
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        return set()
    names: set[str] = set()
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        own = os.getpid()
        while ok:
            if entry.th32ProcessID != own:
                names.add(entry.szExeFile.lower())
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return names


def conflicting_apps() -> list[str]:
    names = running_process_names()
    found = [label for exe, label in CONFLICTING_APPS.items() if exe in names]
    if any("kreo" in name and "lighting" not in name for name in names):
        found.append("Kreo's own software")
    return found


# --- window chrome ---------------------------------------------------------

def use_dark_title_bar(hwnd: int) -> None:
    if not IS_WINDOWS:
        return
    try:
        value = ctypes.c_int(1)
        dwm = ctypes.WinDLL("dwmapi")
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, then pre-20H1)
            if dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attribute, ctypes.byref(value), 4) == 0:
                break
        caption = ctypes.c_int(0x00231D1A)  # DWMWA_CAPTION_COLOR, COLORREF 0x00BBGGRR = #1A1D23
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 35, ctypes.byref(caption), 4)
    except OSError:
        pass


def set_app_user_model_id(app_id: str = "Kreo.SwarmLighting") -> None:
    if IS_WINDOWS:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        except (AttributeError, OSError):
            pass
