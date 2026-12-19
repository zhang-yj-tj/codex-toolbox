"""Opt-in Windows frame for a new single-root Tk 8.6 application.

No hooks, foreground calls, desktop changes or external window handles.
The native frame starts hidden. Tk's wrapper is a *child* of that frame.
"""
import ctypes as c
from ctypes import wintypes as w
import re
import sys
import threading
import tkinter as tk

if sys.platform != "win32":
    raise ImportError("BackgroundTk requires Windows")

_PROC = c.WINFUNCTYPE(c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class _Class(c.Structure):
    _fields_ = [
        ("style", w.UINT), ("proc", _PROC), ("clsExtra", c.c_int),
        ("wndExtra", c.c_int), ("instance", w.HINSTANCE), ("icon", w.HANDLE),
        ("cursor", w.HANDLE), ("brush", w.HANDLE), ("menu", w.LPCWSTR),
        ("name", w.LPCWSTR),
    ]


def _api():
    user = c.WinDLL("user32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.GetModuleHandleW.argtypes, kernel.GetModuleHandleW.restype = [w.LPCWSTR], w.HINSTANCE
    kernel.GetCurrentThreadId.argtypes, kernel.GetCurrentThreadId.restype = [], w.DWORD
    for name, result, args in (
        ("RegisterClassW", w.ATOM, [c.POINTER(_Class)]),
        ("UnregisterClassW", w.BOOL, [w.LPCWSTR, w.HINSTANCE]),
        ("CreateWindowExW", w.HWND, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
            c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p]),
        ("DefWindowProcW", c.c_ssize_t, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]),
        ("LoadCursorW", w.HANDLE, [w.HINSTANCE, c.c_void_p]),
        ("DestroyWindow", w.BOOL, [w.HWND]),
        ("IsWindow", w.BOOL, [w.HWND]),
        ("GetActiveWindow", w.HWND, []),
        ("IsWindowVisible", w.BOOL, [w.HWND]),
        ("GetParent", w.HWND, [w.HWND]),
        ("GetWindowThreadProcessId", w.DWORD, [w.HWND, c.POINTER(w.DWORD)]),
        ("GetWindowLongW", w.LONG, [w.HWND, c.c_int]),
        ("SetWindowLongW", w.LONG, [w.HWND, c.c_int, w.LONG]),
        ("SetWindowPos", w.BOOL, [w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT]),
        ("GetClientRect", w.BOOL, [w.HWND, c.POINTER(w.RECT)]),
        ("GetWindowRect", w.BOOL, [w.HWND, c.POINTER(w.RECT)]),
        ("AdjustWindowRectEx", w.BOOL, [c.POINTER(w.RECT), w.DWORD, w.BOOL, w.DWORD]),
        ("SendMessageW", c.c_ssize_t, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]),
        ("SetTimer", c.c_size_t, [w.HWND, c.c_size_t, w.UINT, c.c_void_p]),
        ("KillTimer", w.BOOL, [w.HWND, c.c_size_t]),
    ):
        fn = getattr(user, name)
        fn.argtypes, fn.restype = args, result
    return user, kernel.GetModuleHandleW(None), kernel.GetCurrentThreadId()


WS_EX_APPWINDOW, WS_EX_NOACTIVATE = 0x40000, 0x8000000
WS_CHILD, WS_CLIPCHILDREN, WS_OVERLAPPEDWINDOW = 0x40000000, 0x2000000, 0xCF0000
SWP_NOACTIVATE, SWP_NOZORDER, SWP_SHOWWINDOW = 0x10, 4, 0x40
SWP_NOSIZE, SWP_NOMOVE, SWP_NOOWNERZORDER = 1, 2, 0x200
GWL_EXSTYLE, GWL_STYLE, HWND_BOTTOM = -20, -16, 1
WM_SIZE, WM_CLOSE, WM_ACTIVATE, WM_ACTIVATEAPP, WM_SETFOCUS = 5, 16, 6, 28, 7
WM_TIMER = 0x0113
WAKE_TIMER_ID, WAKE_INTERVAL_MS = 1, 100
# Tk 8.6 win/tkWin.h and win/tkWinEmbed.c. Do not pass an unverified
# container to Tk. Legacy containers may cause a blocking warning dialog.
TK_GEOMETRYREQ, TK_ATTACHWINDOW, TK_DETACHWINDOW, TK_MOVEWINDOW = 0x401, 0x402, 0x403, 0x404
TK_GETFRAMEWID, TK_STATE, TK_INFO = 0x409, 0x40C, 0x40D
TK_CONTAINER_VERIFY, TK_CONTAINER_ISAVAILABLE = 1, 2


def _check(value):
    if not value:
        raise c.WinError(c.get_last_error())
    return value


class _Host:
    # Keep the Win32 callback alive for the whole lifetime of its class,
    # including a failed cleanup. Release only after successful unregister.
    _registered_hosts = set()

    def __init__(self):
        self.u, self.instance, self.tid = _api()
        if self.u.GetActiveWindow():
            raise RuntimeError("TK_REQUIRES_FRESH_GUI_THREAD")
        self.frame = self.container = self.child = None
        self.registered = self.close_requested = self.shown = False
        self.wake_timer_active = False
        self.activated = False
        self.error = None
        self.name = "CoWorkTkHost_" + str(self.tid)
        self.proc = _PROC(self._proc)
        cls = _Class(0, self.proc, 0, 0, self.instance, None,
                     self.u.LoadCursorW(None, 32512), 6, None, self.name)
        _check(self.u.RegisterClassW(c.byref(cls)))
        self.registered = True
        self._registered_hosts.add(self)
        try:
            self.frame = _check(self.u.CreateWindowExW(
                WS_EX_NOACTIVATE | WS_EX_APPWINDOW, self.name, "Tk",
                WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN,
                36, 36, 320, 220, None, None, self.instance, None))
            self.container = _check(self.u.CreateWindowExW(
                0, self.name, "", WS_CHILD | WS_CLIPCHILDREN,
                0, 0, 300, 180, self.frame, None, self.instance, None))
            box = self.container
            if (self.u.GetParent(box) != self.frame or not self.u.GetWindowLongW(box, GWL_STYLE) & WS_CHILD
                    or self.u.SendMessageW(box, TK_INFO, TK_CONTAINER_VERIFY, 0) != box
                    or self.u.SendMessageW(box, TK_INFO, TK_CONTAINER_ISAVAILABLE, 0) != 1):
                raise RuntimeError("TK_CONTAINER_NOT_VERIFIED")
            # Tcl 8.6's Windows notifier can wait in GetMessage after a
            # message observed by PeekMessage is no longer pending. Keep a
            # low-priority native message available on our own frame.
            if not self.u.SetTimer(self.frame, WAKE_TIMER_ID, WAKE_INTERVAL_MS, None):
                raise RuntimeError("TK_WAKE_TIMER_UNAVAILABLE") from c.WinError(c.get_last_error())
            self.wake_timer_active = True
        except BaseException as exc:
            try:
                self.destroy()
            except Exception as cleanup:
                exc.add_note(f"Native Tk host cleanup failed: {cleanup}")
            raise

    def _proc(self, hwnd, msg, wp, lp):
        try:
            if ((msg == WM_ACTIVATE and wp & 0xffff) or (msg == WM_ACTIVATEAPP and wp)
                    or msg == WM_SETFOCUS):
                self.activated = True
            if hwnd == self.frame:
                if msg == WM_TIMER and wp == WAKE_TIMER_ID:
                    return 0
                if msg == WM_CLOSE:
                    self.close_requested = True
                    return 0
                if msg == WM_SIZE and self.container and wp != 1:
                    self._fit()
            elif hwnd == self.container:
                if msg == TK_INFO:
                    return hwnd if wp == TK_CONTAINER_VERIFY else int(
                        wp == TK_CONTAINER_ISAVAILABLE and not self.child)
                if msg == TK_ATTACHWINDOW:
                    if self.child:
                        return 0
                    if wp:
                        if (self.u.GetWindowThreadProcessId(wp, None) != self.tid
                                or self.u.GetParent(wp) != hwnd):
                            return 0
                        self.child = wp
                    return hwnd
                if msg == TK_DETACHWINDOW:
                    self.child = None
                    return 1
                if msg == TK_GETFRAMEWID:
                    return self.frame
                if msg == TK_STATE:
                    return 2  # 1 + NormalState
                if msg == TK_GEOMETRYREQ:
                    # The application requests its initial size before the
                    # frame is shown. Afterwards the frame owns the layout.
                    return int(0 < wp <= 16384 and 0 < lp <= 16384)
                if msg == TK_MOVEWINDOW:
                    rect = w.RECT()
                    _check(self.u.GetWindowRect(self.frame, c.byref(rect)))
                    return ((rect.left & 0xffff) << 16) | (rect.top & 0xffff)
                if 0x400 <= msg <= TK_INFO:
                    return 0  # no raise, focus, menu, or window-state changes
            return self.u.DefWindowProcW(hwnd, msg, wp, lp)
        except BaseException as exc:
            self.error = exc
            return 0

    def _fit(self):
        rect = w.RECT()
        _check(self.u.GetClientRect(self.frame, c.byref(rect)))
        if not rect.right or not rect.bottom:
            return
        for child in (self.container, self.child):
            if child:
                _check(self.u.SetWindowPos(child, None, 0, 0, rect.right, rect.bottom,
                                           SWP_NOZORDER | SWP_NOACTIVATE))

    def prepare(self, root):
        root.update_idletasks()
        if self.error:
            raise self.error
        if (self.child != root.winfo_id() or self.u.GetParent(self.child) != self.container
                or self.u.GetParent(self.container) != self.frame
                or self.u.IsWindowVisible(self.frame) or self.u.GetActiveWindow() or self.activated):
            raise RuntimeError("TK_EMBEDDING_UNVERIFIED")
        size = root._explicit_size or (root.winfo_reqwidth(), root.winfo_reqheight())
        minimum = root.minsize()
        width, height = (max(a, b) for a, b in zip(size, minimum))
        if not (1 <= width <= 16384 and 1 <= height <= 16384):
            raise ValueError("TK_HOST_SIZE_OUT_OF_RANGE")
        rect = w.RECT(0, 0, width, height)
        _check(self.u.AdjustWindowRectEx(c.byref(rect), WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN,
                                          False, WS_EX_APPWINDOW | WS_EX_NOACTIVATE))
        _check(self.u.SetWindowPos(self.frame, HWND_BOTTOM, 0, 0, rect.right - rect.left,
                                   rect.bottom - rect.top, SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOOWNERZORDER))
        self._fit()
        root.update_idletasks()
        if self.error:
            raise self.error
        if self.u.GetActiveWindow() or self.activated or self.u.IsWindowVisible(self.frame):
            raise RuntimeError("TK_HIDDEN_FRAME_UNVERIFIED")

    def show(self):
        ex = self.u.GetWindowLongW(self.frame, GWL_EXSTYLE)
        if not (ex & WS_EX_NOACTIVATE and ex & WS_EX_APPWINDOW) or ex & (0x80 | 8):
            raise RuntimeError("TK_UNEXPECTED_HOST_STYLE")
        _check(self.u.SetWindowPos(self.frame, HWND_BOTTOM, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_SHOWWINDOW))
        if self.error:
            raise self.error
        self.u.SetWindowLongW(self.frame, GWL_EXSTYLE, ex & ~WS_EX_NOACTIVATE)
        if (self.u.GetWindowLongW(self.frame, GWL_EXSTYLE) != ex & ~WS_EX_NOACTIVATE
                or not self.u.IsWindowVisible(self.child) or self.u.GetActiveWindow() or self.activated):
            raise RuntimeError("TK_BACKGROUND_MAP_UNVERIFIED")
        self.shown = True

    def destroy(self):
        timer_error = None
        if self.wake_timer_active and self.frame and self.u.IsWindow(self.frame):
            try:
                _check(self.u.KillTimer(self.frame, WAKE_TIMER_ID))
                self.wake_timer_active = False
            except Exception as exc:
                timer_error = exc
        try:
            # DestroyWindow also removes timers associated with the frame.
            # Still dispose of the native frame if KillTimer failed.
            if self.frame and self.u.IsWindow(self.frame):
                _check(self.u.DestroyWindow(self.frame))
            self.frame = self.container = self.child = None
            self.wake_timer_active = False
            if self.registered:
                _check(self.u.UnregisterClassW(self.name, self.instance))
                self.registered = False
                self._registered_hosts.remove(self)
        except Exception as exc:
            if timer_error is not None:
                exc.add_note(f"Native Tk wake timer cleanup failed: {timer_error}")
            raise
        if timer_error is not None:
            raise timer_error


class BackgroundTk(tk.Tk):
    """Create this application's only Tk root on its main thread.

    Build the initial widgets, set the title and optional WIDTHxHEIGHT, then
    call mainloop(). The application must own its code and cooperate with
    the host. Additional top-level windows, direct focus requests, runtime
    window-manager transitions and application profiles are outside this
    interface.
    """

    def __init__(self, *, className="Tk"):
        if (tk.TkVersion != 8.6 or threading.current_thread() is not threading.main_thread()
                or getattr(tk, "_default_root", None) is not None):
            raise RuntimeError("TK_REQUIRES_FRESH_86_MAIN_THREAD")
        self._explicit_size = None
        self._close_after = None
        self._tk_destroyed = False
        self.tk = None
        self._host = _Host()
        try:
            super().__init__(className=className, use=hex(self._host.container))
            self.update_idletasks()
            if self._host.child != self.winfo_id() or self._host.activated:
                raise RuntimeError("TK_EMBEDDING_UNVERIFIED")
        except BaseException as exc:
            self._cleanup_after_error(exc)
            raise

    def readprofile(self, baseName, className):
        """Skip ambient Tk profile scripts in the cooperative host."""

    def wm_geometry(self, newGeometry=None):
        if newGeometry is None:
            return super().wm_geometry()
        match = re.fullmatch(r"(\d{1,5})x(\d{1,5})", newGeometry)
        if not match or self._host.shown:
            raise ValueError("TK_HOST_REQUIRES_INITIAL_WIDTHxHEIGHT")
        size = tuple(map(int, match.groups()))
        if not all(1 <= n <= 16384 for n in size):
            raise ValueError("TK_HOST_SIZE_OUT_OF_RANGE")
        self._explicit_size = size
        return super().wm_geometry(newGeometry)

    geometry = wm_geometry

    def _close_poll(self):
        self._close_after = None
        if self._host.close_requested:
            self._host.close_requested = False
            command = self.protocol("WM_DELETE_WINDOW")
            if command:
                self.tk.call("after", "idle", command)
            else:
                self.destroy()
                return
        self._close_after = self.after(65, self._close_poll)

    def mainloop(self, n=0):
        if not self._host.shown:
            try:
                self._host.prepare(self)
                self._host.show()
                self._close_after = self.after(65, self._close_poll)
            except BaseException as exc:
                self._cleanup_after_error(exc)
                raise
        return super().mainloop(n)

    def _cleanup_after_error(self, error):
        try:
            self.destroy()
        except Exception as cleanup:
            error.add_note(f"Tk host cleanup failed: {cleanup}")

    def destroy(self):
        if threading.current_thread() is not threading.main_thread():
            raise RuntimeError("TK_REQUIRES_MAIN_THREAD")
        try:
            if not self._tk_destroyed and self.tk is not None:
                self._tk_destroyed = True
                if self._close_after is not None:
                    self.after_cancel(self._close_after)
                    self._close_after = None
                super().destroy()
        finally:
            # In case construction failed after Tk assigned its default root.
            if getattr(tk, "_default_root", None) is self:
                tk._default_root = None
            self._host.destroy()
