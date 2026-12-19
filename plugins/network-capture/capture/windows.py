"""Small Win32 helpers; capture itself only starts through a local window action."""

import ctypes
from ctypes import wintypes
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
WINDOW_CLASS_PREFIX = "CodexNetworkCaptureWindow-"
SW_SHOWNOACTIVATE = 4

if os.name == "nt":
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.OpenMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    shell32.IsUserAnAdmin.argtypes = []
    shell32.IsUserAnAdmin.restype = wintypes.BOOL
    shell32.ShellExecuteW.argtypes = [
        wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int,
    ]
    shell32.ShellExecuteW.restype = wintypes.HINSTANCE


def _key(home):
    normalized = os.path.normcase(str(Path(home).resolve()))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]


def window_class(home):
    return WINDOW_CLASS_PREFIX + _key(home)


def _mutex_name(home):
    return "Global\\CodexToolboxNetworkCapture-" + _key(home)


def is_admin():
    return os.name == "nt" and bool(shell32.IsUserAnAdmin())

def console_python():
    interpreter = Path(sys.executable).resolve()
    if os.name == "nt" and interpreter.name.lower() == "pythonw.exe":
        interpreter = interpreter.with_name("python.exe")
    if not interpreter.is_file():
        raise ValueError("PYTHON_CONSOLE_MISSING")
    return str(interpreter)


class UiLock:
    """Existence of a named kernel object. The last handle closes on process exit."""

    def __init__(self, home):
        self.name = _mutex_name(home)
        self.handle = None

    def acquire(self, wait=False):
        if os.name != "nt":
            return False
        deadline = time.monotonic() + (15 if wait else 0)
        while True:
            ctypes.set_last_error(0)
            handle = kernel32.CreateMutexW(None, False, self.name)
            err = ctypes.get_last_error()
            if handle and err != 183:  # ERROR_ALREADY_EXISTS
                self.handle = handle
                return True
            if handle:
                kernel32.CloseHandle(handle)
            elif err != 5:  # Existing elevated process may deny full access.
                raise OSError(err, "UI_LOCK_FAILED")
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)

    def release(self):
        if self.handle:
            kernel32.CloseHandle(self.handle)
            self.handle = None


def ui_process_present(home):
    if os.name != "nt":
        return False
    ctypes.set_last_error(0)
    handle = kernel32.OpenMutexW(0x00100000, False, _mutex_name(home))  # SYNCHRONIZE
    if handle:
        kernel32.CloseHandle(handle)
        return True
    return ctypes.get_last_error() == 5


def ui_visible(home):
    if os.name != "nt":
        return False
    handle = user32.FindWindowW(window_class(home), None)
    return bool(handle and user32.IsWindowVisible(handle))


def open_ui(home):
    if os.name != "nt":
        raise ValueError("WINDOWS_REQUIRED")
    if ui_process_present(home):
        return {"state": "already_running", "window_present": ui_visible(home)}
    interpreter = Path(sys.executable).resolve()
    start = subprocess.STARTUPINFO()
    start.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    start.wShowWindow = SW_SHOWNOACTIVATE
    try:
        subprocess.Popen(
            [str(interpreter), "-B", str(PLUGIN_ROOT / "main.py"), "--gui", "--home", str(Path(home).resolve())],
            cwd=str(PLUGIN_ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            startupinfo=start, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except OSError:
        raise ValueError("UI_LAUNCH_FAILED") from None
    # UI initialization runs independently. Never activate the old or new window.
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if ui_visible(home):
            return {"state": "opened", "window_present": True}
        time.sleep(0.05)
    return {"state": "launch_requested", "window_present": False}


def reopen_admin(hwnd, home):
    """The user's native window button is the only caller; no capture starts here."""
    if os.name != "nt":
        raise ValueError("WINDOWS_REQUIRED")
    arguments = subprocess.list2cmdline([
        "-B", str(PLUGIN_ROOT / "main.py"), "--gui", "--wait-for-ui-lock", "--home", str(Path(home).resolve())
    ])
    result = shell32.ShellExecuteW(
        hwnd, "runas", str(Path(sys.executable).resolve()), arguments,
        str(PLUGIN_ROOT), SW_SHOWNOACTIVATE,
    )
    return int(result or 0) > 32
