"""Cooperative single-root GUI. Launch only through verified windows-cowork."""
from pathlib import Path
import argparse
import ctypes
from ctypes import wintypes
import json
import os
import sys
import threading
import time


class _FlashInfo(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.UINT), ('hwnd', wintypes.HWND), ('dwFlags', wintypes.DWORD),
                ('uCount', wintypes.UINT), ('dwTimeout', wintypes.DWORD)]


def _present_for_user(root):
    """Request normal activation of this process's own visible Tk frame once."""
    user32 = ctypes.WinDLL('user32')
    for name, restype, argtypes in (
        ('GetAncestor', wintypes.HWND, [wintypes.HWND, wintypes.UINT]),
        ('GetWindowThreadProcessId', wintypes.DWORD, [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]),
        ('IsWindowVisible', wintypes.BOOL, [wintypes.HWND]),
        ('GetForegroundWindow', wintypes.HWND, []),
        ('SetForegroundWindow', wintypes.BOOL, [wintypes.HWND]),
        ('SetWindowTextW', wintypes.BOOL, [wintypes.HWND, wintypes.LPCWSTR]),
        ('FlashWindowEx', wintypes.BOOL, [ctypes.POINTER(_FlashInfo)]),
    ):
        fn = getattr(user32, name)
        fn.argtypes, fn.restype = argtypes, restype
    widget = root.winfo_id()
    frame = user32.GetAncestor(widget, 2)  # GA_ROOT
    if not frame or frame == widget or not user32.IsWindowVisible(frame):
        return False
    owner = wintypes.DWORD()
    if (user32.GetWindowThreadProcessId(frame, ctypes.byref(owner)) != threading.get_native_id()
            or owner.value != os.getpid()):
        return False
    # The taskbar belongs to the native host frame, not the embedded Tk child.
    user32.SetWindowTextW(frame, 'Git 发布器 · 账号登录')
    if user32.GetForegroundWindow() != frame:
        # Windows may decline this request. Keep the ordinary taskbar window.
        user32.SetForegroundWindow(frame)
    verified = user32.GetForegroundWindow() == frame
    if not verified:
        # FLASHW_TRAY only. Do not force focus or set a topmost window.
        info = _FlashInfo(ctypes.sizeof(_FlashInfo), frame, 2, 3, 0)
        user32.FlashWindowEx(ctypes.byref(info))
    return verified


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cowork-root', required=True, type=Path)
    parser.add_argument('--home', type=Path)
    parser.add_argument('--interaction-result', type=Path)
    parser.add_argument('--interaction-id')
    parser.add_argument('--user-foreground', action='store_true')
    args = parser.parse_args(argv)
    if bool(args.interaction_result) != bool(args.interaction_id):
        parser.error('--interaction-result and --interaction-id must be supplied together')
    if args.user_foreground and not args.interaction_result:
        parser.error('--user-foreground requires a reserved login interaction')
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from publisher.state import default_home
    from publisher.ui import LoginError, gui, load_launcher
    if args.interaction_result:
        try:
            launcher = load_launcher()
            launcher.validate_ui_result(args.interaction_result, args.interaction_id)
        except Exception:
            return 1
    terminal = None
    root = None
    shown = None
    foreground_verified = None
    presentation_deadline = time.monotonic() + 35

    def present():
        nonlocal foreground_verified
        if terminal is not None:
            return
        try:
            if time.monotonic() >= presentation_deadline:
                foreground_verified = False
            elif launcher.user_foreground_ready(args.interaction_result, args.interaction_id):
                foreground_verified = _present_for_user(root)
            else:
                root.after(150, present)
                return
        except (OSError, ValueError, AttributeError):
            foreground_verified = False
        report(shown)

    def report(value):
        nonlocal shown, terminal
        if value['state'] == 'shown' and args.user_foreground and foreground_verified is None:
            if shown is None:
                root.after(0, present)
            shown = value
            return
        if args.interaction_result:
            launcher.write_ui_result(args.interaction_result, args.interaction_id, value['state'],
                                     error_code=value.get('error_code'), configured=value['configured'],
                                     foreground_verified=foreground_verified)
        elif value['state'] != 'shown':
            print(json.dumps(value, ensure_ascii=True))
        if value['state'] != 'shown':
            terminal = value

    try:
        cowork = args.cowork_root.resolve(strict=True)
        manifest = json.loads((cowork / 'plugin.json').read_text(encoding='utf-8'))
        if manifest.get('name') != 'windows-cowork' or not (cowork / 'cowork/tk_host.py').is_file():
            raise ValueError('Use the independently verified installed windows-cowork package root')
        # The caller must verify the actual enabled installation and digest.
        sys.path.insert(0, str(cowork))
        from cowork.tk_host import BackgroundTk

        def make_root():
            nonlocal root
            root = BackgroundTk()
            return root

        result = gui(args.home or default_home(), root_factory=make_root, on_state=report)
    except LoginError as exc:
        result = {'state': 'failed', 'configured': False, 'error_code': exc.code}
    except Exception:
        result = {'state': 'failed', 'configured': False, 'error_code': 'WINDOW_UNAVAILABLE'}
    if terminal is None:
        try:
            report(result)
        except Exception:
            return 1
    else:
        result = terminal
    return 0 if result['state'] == 'completed' else 1

if __name__ == '__main__':
    raise SystemExit(main())
