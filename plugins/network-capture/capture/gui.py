"""Win32 native, taskbar-visible controller for the local operator."""

import ctypes
from ctypes import wintypes
from datetime import datetime
import os
from pathlib import Path
import threading
import time

from .engine_session import CaptureController
from .store import Store
from .windows import UiLock, is_admin, reopen_admin, window_class

if os.name != "nt":
    raise OSError("WINDOWS_REQUIRED")

from . import components

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
comctl32 = ctypes.WinDLL("comctl32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)


class WNDCLASS(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HANDLE), ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class CommonControls(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("dwICC", wintypes.DWORD)]


class LVCOLUMN(ctypes.Structure):
    _fields_ = [
        ("mask", wintypes.UINT), ("fmt", ctypes.c_int), ("cx", ctypes.c_int),
        ("pszText", wintypes.LPWSTR), ("cchTextMax", ctypes.c_int), ("iSubItem", ctypes.c_int),
        ("iImage", ctypes.c_int), ("iOrder", ctypes.c_int), ("cxMin", ctypes.c_int),
        ("cxDefault", ctypes.c_int), ("cxIdeal", ctypes.c_int),
    ]


class LVITEM(ctypes.Structure):
    _fields_ = [
        ("mask", wintypes.UINT), ("iItem", ctypes.c_int), ("iSubItem", ctypes.c_int),
        ("state", wintypes.UINT), ("stateMask", wintypes.UINT), ("pszText", wintypes.LPWSTR),
        ("cchTextMax", ctypes.c_int), ("iImage", ctypes.c_int), ("lParam", LPARAM),
        ("iIndent", ctypes.c_int), ("iGroupId", ctypes.c_int), ("cColumns", wintypes.UINT),
        ("puColumns", ctypes.POINTER(wintypes.UINT)), ("piColFmt", ctypes.POINTER(ctypes.c_int)),
        ("iGroup", ctypes.c_int),
    ]


class MINMAXINFO(ctypes.Structure):
    _fields_ = [
        ("ptReserved", wintypes.POINT), ("ptMaxSize", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT), ("ptMinTrackSize", wintypes.POINT),
        ("ptMaxTrackSize", wintypes.POINT),
    ]

class BROWSEINFO(ctypes.Structure):
    _fields_ = [
        ("hwndOwner", wintypes.HWND), ("pidlRoot", ctypes.c_void_p),
        ("pszDisplayName", wintypes.LPWSTR), ("lpszTitle", wintypes.LPCWSTR),
        ("ulFlags", wintypes.UINT), ("lpfn", ctypes.c_void_p),
        ("lParam", LPARAM), ("iImage", ctypes.c_int),
    ]


def _bind(dll, name, result, arguments):
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = arguments
    return function


_create_window = _bind(user32, "CreateWindowExW", wintypes.HWND, [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
    wintypes.HINSTANCE, ctypes.c_void_p,
])
_register_class = _bind(user32, "RegisterClassW", wintypes.ATOM, [ctypes.POINTER(WNDCLASS)])
_defwindow = _bind(user32, "DefWindowProcW", LRESULT, [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM])
_send = _bind(user32, "SendMessageW", LRESULT, [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM])
_module = _bind(kernel32, "GetModuleHandleW", wintypes.HMODULE, [wintypes.LPCWSTR])
_stock = _bind(gdi32, "GetStockObject", wintypes.HANDLE, [ctypes.c_int])
_load_cursor = _bind(user32, "LoadCursorW", wintypes.HANDLE, [wintypes.HINSTANCE, ctypes.c_void_p])
_show = _bind(user32, "ShowWindow", wintypes.BOOL, [wintypes.HWND, ctypes.c_int])
_position = _bind(user32, "SetWindowPos", wintypes.BOOL, [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT,
])
_move = _bind(user32, "MoveWindow", wintypes.BOOL, [
    wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.BOOL,
])
_set_text = _bind(user32, "SetWindowTextW", wintypes.BOOL, [wintypes.HWND, wintypes.LPCWSTR])
_enable = _bind(user32, "EnableWindow", wintypes.BOOL, [wintypes.HWND, wintypes.BOOL])
_destroy = _bind(user32, "DestroyWindow", wintypes.BOOL, [wintypes.HWND])
_timer = _bind(user32, "SetTimer", WPARAM, [wintypes.HWND, WPARAM, wintypes.UINT, ctypes.c_void_p])
_kill_timer = _bind(user32, "KillTimer", wintypes.BOOL, [wintypes.HWND, WPARAM])
_get_rect = _bind(user32, "GetClientRect", wintypes.BOOL, [wintypes.HWND, ctypes.POINTER(wintypes.RECT)])
_get_message = _bind(user32, "GetMessageW", ctypes.c_int, [
    ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
])
_translate = _bind(user32, "TranslateMessage", wintypes.BOOL, [ctypes.POINTER(wintypes.MSG)])
_dispatch = _bind(user32, "DispatchMessageW", LRESULT, [ctypes.POINTER(wintypes.MSG)])
_post_quit = _bind(user32, "PostQuitMessage", None, [ctypes.c_int])
_redraw = _bind(user32, "InvalidateRect", wintypes.BOOL, [wintypes.HWND, ctypes.c_void_p, wintypes.BOOL])
_init_controls = _bind(comctl32, "InitCommonControlsEx", wintypes.BOOL, [ctypes.POINTER(CommonControls)])
_browse = _bind(shell32, "SHBrowseForFolderW", ctypes.c_void_p, [ctypes.POINTER(BROWSEINFO)])
_pidl_path = _bind(shell32, "SHGetPathFromIDListW", wintypes.BOOL, [ctypes.c_void_p, wintypes.LPWSTR])
_co_initialize = _bind(ole32, "CoInitializeEx", ctypes.c_long, [ctypes.c_void_p, wintypes.DWORD])
_co_uninitialize = _bind(ole32, "CoUninitialize", None, [])
_co_free = _bind(ole32, "CoTaskMemFree", None, [ctypes.c_void_p])

WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_TABSTOP = 0x00010000
WM_DESTROY = 0x0002
WM_SIZE = 0x0005
WM_CLOSE = 0x0010
WM_SETREDRAW = 0x000B
WM_SETFONT = 0x0030
WM_GETMINMAXINFO = 0x0024
WM_COMMAND = 0x0111
WM_TIMER = 0x0113
LB_ADDSTRING = 0x0180
LB_RESETCONTENT = 0x0184
LB_SETSEL = 0x0185
LB_GETSEL = 0x0187
LVM_FIRST = 0x1000
LVM_INSERTCOLUMNW = LVM_FIRST + 97
LVM_INSERTITEMW = LVM_FIRST + 77
LVM_SETITEMTEXTW = LVM_FIRST + 116
LVM_DELETEALLITEMS = LVM_FIRST + 9
LVM_DELETEITEM = LVM_FIRST + 8
LVM_ENSUREVISIBLE = LVM_FIRST + 19
LVM_SETEXTENDEDLISTVIEWSTYLE = LVM_FIRST + 54
LVM_GETTOPINDEX = LVM_FIRST + 39
LVM_GETCOUNTPERPAGE = LVM_FIRST + 40
ID_START = 101
ID_STOP = 102
ID_REFRESH = 103
ID_ADMIN = 105
ID_INTERFACE = 106
ID_RETRY = 107
ID_CHOOSE_DIR = 108
ID_WIRESHARK = 109
ID_NPCAP = 110
ID_PREPARE = 111
ROW_LIMIT = 500
STATE_LABELS = {
    "starting": "启动中", "capturing": "抓取中", "stopping": "停止中",
    "stopped": "已停止", "failed": "失败",
}
NOTICES = {
    "ENGINE_MISSING": "请先准备所需组件，再检测网卡。",
    "INSTALL_VC_RUNTIME": "需要安装或更新 Microsoft Visual C++ 运行库。点击“准备依赖”。",
    "INSTALL_WIRESHARK": "缺少 Wireshark（dumpcap、TShark）。点击“准备依赖”。",
    "INSTALL_NPCAP": "缺少 Npcap。点击“准备依赖”；安装器将保留现有 WinPcap 并显示官方许可。",
    "WIRESHARK_INCOMPLETE": "已发现 Wireshark 目录，但工具缺失或版本/架构不一致。请修复安装或重新选择目录。",
    "VC_RUNTIME_STATUS_UNKNOWN": "无法核实 Visual C++ 运行库。请检查 Windows 已安装应用及对应架构的版本。",
    "INSTALLER_ARCH_UNSUPPORTED": "此 Windows 架构没有适用的内置安装配方，请使用官方兼容版本。",
    "INSTALLATION_BUSY": "另一窗口正在准备依赖，请等待安装结束后重新检测。",
    "INSTALLER_ALREADY_RUNNING": "发现其他安装程序正在运行，请等待其结束后再次准备依赖。",
    "INSTALLER_PROCESS_UNKNOWN": "无法核实当前安装进程，请关闭其他安装程序并重试。",
    "INSTALLER_CANCELLED": "安装已取消，可以重新准备缺失的组件。",
    "UAC_CANCELLED": "Windows 管理员授权未完成，需要安装时可再次点击“准备依赖”。",
    "INSTALLER_DOWNLOAD_FAILED": "官方安装包下载失败，请检查网络后重试或从官网取得组件。",
    "INSTALLER_HASH_MISMATCH": "安装包 SHA-256 校验失败，未执行该文件。",
    "INSTALLER_SIGNATURE_INVALID": "安装包官方数字签名校验失败，未执行该文件。",
    "INSTALLER_VERSION_MISMATCH": "安装包版本校验失败，未执行该文件。",
    "REBOOT_REQUIRED": "安装程序要求重启 Windows。请保存工作、重启，然后重新检测网卡。",
    "INSTALL_RESULT_UNKNOWN": "安装结果待确认。请查看实际组件及安装程序状态，再重新准备缺失组件。",
    "INSTALL_READBACK_FAILED": "安装结束但未检测到可用组件，请检查安装器选项及回执后重试。",
    "INSTALLER_FAILED": "官方安装程序报告失败，请查看安装回执与退出码，修正原因后重试。",
    "WINPCAP_STATE_CHANGED": "检测到既有 WinPcap 状态发生变化，已停止依赖准备。请检查旧组件后再处理。",
    "DETECT_INTERFACES": "依赖可用，请检测网卡后开始抓包。",
    "READY": "抓包依赖和网卡检测已通过。",
    "WIRESHARK_TOOLS_MISSING": "未找到 dumpcap.exe 和 tshark.exe，请选择官方 Wireshark 安装目录。",
    "NPCAP_NOT_INSTALLED": "Npcap 未安装，请从官方网站下载安装。",
    "NPCAP_NOT_RUNNING": "Npcap 驱动未运行。请在 Windows 服务或官方 Wireshark 中启动驱动，然后重新检测。",
    "NPCAP_ADMIN_REQUIRED": "Npcap 仅管理员可用，请点击“管理员打开”。",
    "NPCAP_STATUS_UNKNOWN": "无法确认 Npcap 状态，请检查驱动。",
    "COMPONENT_QUERY_FAILED": "组件检测失败，请重新检测。",
    "DETECTION_REQUIRED": "请检测可用网卡，默认会选择全部检测到的网卡。",
    "ENGINE_START_FAILED": "无法启动本机采集组件。",
    "START_PENDING": "等待引擎启动回执。可以点击停止。",
    "STOP_PENDING": "仍在等待引擎停止和清理回执，请保留窗口。",
    "METADATA_INGEST_FAILED": "实时记录失败，已请求引擎停止。",
    "METADATA_WRITE_FAILED": "最终状态写入失败，请检查本地数据目录。",
    "PARSER_RETRY_FAILED": "未能发送解析重试指令，请查看抓包和解析状态。",
}


class CaptureWindow:
    def __init__(self, store, lock):
        self.store = store
        self.lock = lock
        self.controller = CaptureController(store)
        self.controls = {}
        self.options = []
        self.hwnd = None
        self.callback = WNDPROC(self._wndproc)
        self.instance = _module(None)
        self.rows = []
        self.display_session = None
        self.closing = False
        self.close_after_preparing = False
        self.preparing = None
        self.detection_result = None
        self.preparation_progress = ""
        self.preparation_lock = threading.Lock()
        self.status_notice = ""
        self.admin = is_admin()
        self.component_report = None
        self.component_checked_at = 0.0

    def _control(self, name, kind, label, style, control_id=0, ex_style=0):
        handle = _create_window(ex_style, kind, label, WS_CHILD | WS_VISIBLE | style, 0, 0, 10, 10,
                                self.hwnd, control_id or None, self.instance, None)
        if not handle:
            raise OSError("CONTROL_CREATION_FAILED")
        self.controls[name] = handle
        _send(handle, WM_SETFONT, _stock(17), 1)  # DEFAULT_GUI_FONT
        return handle

    def create(self):
        controls = CommonControls(ctypes.sizeof(CommonControls), 0x00000001)
        if not _init_controls(ctypes.byref(controls)):
            raise OSError("COMMON_CONTROLS_FAILED")
        cls = WNDCLASS(0, self.callback, 0, 0, self.instance, None,
                       _load_cursor(None, ctypes.c_void_p(32512)), 16, None, window_class(self.store.home))
        if not _register_class(ctypes.byref(cls)):
            raise OSError("WINDOW_CLASS_FAILED")
        self.hwnd = _create_window(
            0x00040000, window_class(self.store.home), "本机网络抓包（实验版）",
            0x00CF0000, -2147483648, -2147483648, 1180, 720,
            None, None, self.instance, None,
        )
        if not self.hwnd:
            raise OSError("WINDOW_CREATION_FAILED")
        self._control("directory", "STATIC", "Wireshark 目录", 0)
        self._control("choose", "BUTTON", "选择目录", WS_TABSTOP, ID_CHOOSE_DIR)
        self._control("refresh", "BUTTON", "检测网卡", WS_TABSTOP, ID_REFRESH)
        self._control("wireshark", "BUTTON", "Wireshark 官网", WS_TABSTOP, ID_WIRESHARK)
        self._control("npcap", "BUTTON", "Npcap 官网", WS_TABSTOP, ID_NPCAP)
        self._control("admin", "BUTTON", "管理员打开", WS_TABSTOP, ID_ADMIN)
        self._control("prepare", "BUTTON", "准备依赖", WS_TABSTOP, ID_PREPARE)
        self._control("dependency", "STATIC", "正在读取本地组件…", 0)
        self._control("scope", "STATIC", "选择抓包网卡（可多选）", 0)
        self._control("options", "LISTBOX", "", WS_TABSTOP | 0x0001 | 0x0008 | 0x0100 | 0x00200000,
                      ID_INTERFACE, 0x00000200)
        self._control("start", "BUTTON", "开始抓包", WS_TABSTOP, ID_START)
        self._control("stop", "BUTTON", "停止抓包", WS_TABSTOP, ID_STOP)
        self._control("retry", "BUTTON", "重试解析", WS_TABSTOP, ID_RETRY)
        self._control("status", "STATIC", "", 0)
        self._control("stats", "STATIC", "", 0)
        self._control("notice", "STATIC", "", 0)
        self._control("path", "STATIC", "", 0)
        table = self._control("table", "SysListView32", "", 0x0001 | 0x0008 | WS_TABSTOP, ex_style=0x00000200)
        _send(table, LVM_SETEXTENDEDLISTVIEWSTYLE, 0, 0x00000020 | 0x00010000)  # full row, double buffer
        for index, (label, width) in enumerate([
            ("时间", 135), ("协议", 80), ("接口", 50), ("源地址", 170), ("目标地址", 170), ("字节", 70), ("摘要", 520),
        ]):
            column = LVCOLUMN(mask=0x0007, cx=width, pszText=label, iSubItem=index)
            _send(table, LVM_INSERTCOLUMNW, index, ctypes.addressof(column))
        self.component_report = components.component_status(self.store.home)
        if self.component_report["ready"]:
            self._refresh_options(self.component_report["last_detection"])
        else:
            self._refresh_options({"ok": False, "code": self.component_report["next_action"], "interfaces": []})
        self._layout()
        self._tick()
        _timer(self.hwnd, 1, 400, None)
        # Native top-level window, ordinary taskbar entry; no forced activation.
        _show(self.hwnd, 4)
        _position(self.hwnd, 1, 0, 0, 0, 0, 0x0013)  # HWND_BOTTOM; NOMOVE|NOSIZE|NOACTIVATE

    def _layout(self):
        if not self.hwnd or "table" not in self.controls:
            return
        rect = wintypes.RECT()
        _get_rect(self.hwnd, ctypes.byref(rect))
        width, height = rect.right, rect.bottom
        margin = 14
        bounds = {
            "directory": (margin, 14, width - 28, 23),
            "choose": (margin, 40, 110, 28),
            "refresh": (132, 40, 110, 28),
            "wireshark": (250, 40, 120, 28),
            "npcap": (378, 40, 110, 28),
            "admin": (496, 40, 110, 28),
            "prepare": (614, 40, 110, 28),
            "dependency": (margin, 76, width - 28, 68),
            "scope": (margin, 148, width - 28, 22),
            "options": (margin, 172, width - 164, 100),
            "start": (width - 132, 172, 118, 28),
            "stop": (width - 132, 206, 118, 28),
            "retry": (width - 132, 240, 118, 28),
            "status": (margin, 282, width - 28, 23),
            "stats": (margin, 306, width - 28, 40),
            "notice": (margin, 350, width - 28, 40),
            "table": (margin, 392, width - 28, max(70, height - 443)),
            "path": (margin, max(220, height - 44), width - 28, 38),
        }
        for key, coordinates in bounds.items():
            _move(self.controls[key], *coordinates, True)

    def _refresh_options(self, snapshot):
        if self.controller.active:
            return
        listbox = self.controls["options"]
        selected = {item["id"] for index, item in enumerate(self.options) if _send(listbox, LB_GETSEL, index, 0) > 0}
        previous = {item["id"] for item in self.options}
        self.options = snapshot["interfaces"] if snapshot["ok"] else []
        _send(listbox, LB_RESETCONTENT, 0, 0)
        for index, item in enumerate(self.options):
            buffer = ctypes.create_unicode_buffer(f"{item['name']}   {item['id']}")
            _send(listbox, LB_ADDSTRING, 0, ctypes.addressof(buffer))
            _send(listbox, LB_SETSEL, int(item["id"] in selected or item["id"] not in previous), index)
        if not snapshot["ok"]:
            self.status_notice = NOTICES.get(snapshot["code"], snapshot["code"])
        else:
            self.status_notice = "仅覆盖所选网卡可见的流量；加密内容不会解密，多个网卡可能记录重复包。"

    def _choose_directory(self):
        if self.controller.active or self._is_preparing():
            return
        title = ctypes.create_unicode_buffer(260)
        info = BROWSEINFO(hwndOwner=self.hwnd, pszDisplayName=ctypes.cast(title, wintypes.LPWSTR),
                          lpszTitle="选择包含 dumpcap.exe 和 tshark.exe 的 Wireshark 安装目录", ulFlags=0x0041)
        pidl = _browse(ctypes.byref(info))
        if not pidl:
            return
        try:
            path = ctypes.create_unicode_buffer(260)
            if _pidl_path(pidl, path):
                try:
                    components.save_directory(self.store.home, Path(path.value))
                    self.options = []
                    self._refresh_options(components.last_interfaces(self.store.home))
                    self._prepare()
                except ValueError:
                    self.status_notice = NOTICES["WIRESHARK_TOOLS_MISSING"]
        finally:
            _co_free(pidl)

    def _start(self):
        if self.controller.active or self._is_preparing() or self.closing:
            return
        component = components.component_status(self.store.home)
        if not component["ready"]:
            self.status_notice = NOTICES["ENGINE_MISSING"]
            return
        selected = [item for index, item in enumerate(self.options)
                    if _send(self.controls["options"], LB_GETSEL, index, 0) > 0]
        if not selected:
            self.status_notice = "请先检测可用网卡并选择抓包范围。"
            return
        if len(selected) > components.MAX_INTERFACES:
            self.status_notice = f"检测到超过 {components.MAX_INTERFACES} 个已选网卡，请取消部分选择。"
            return
        label = ", ".join(item["name"] for item in selected)
        try:
            config = {"wireshark_dir": component["wireshark_dir"], "interfaces": [item["id"] for item in selected]}
            self.controller.start(label, config, components.HELPER)
            self.status_notice = ""
        except Exception:
            self.status_notice = NOTICES["ENGINE_START_FAILED"]

    def _is_preparing(self):
        return self.preparing is not None and self.preparing.is_alive()

    def _set_progress(self, message):
        with self.preparation_lock:
            self.preparation_progress = str(message)[:512]

    def _prepare(self, install=False):
        if self._is_preparing() or self.controller.active or self.closing:
            return
        self.status_notice = ""
        self._set_progress("正在检查并准备缺失的官方组件…" if install else "正在检查组件和可用网卡…")

        def work():
            try:
                if install:
                    from .dependencies import prepare
                    prepared = prepare(self.store.home, self._set_progress)
                    if prepared["ready"]:
                        result = prepared["last_detection"]
                    else:
                        result = {"ok": False, "code": prepared["code"], "interfaces": []}
                else:
                    result = components.detect(self.store.home)
                with self.preparation_lock:
                    self.detection_result = result
                self._set_progress("")
            except Exception as exc:
                self._set_progress(f"检测失败（{type(exc).__name__}）。请检查组件安装条件。")

        self.preparing = threading.Thread(target=work, daemon=False, name="capture-prepare")
        self.preparing.start()

    def _append_row(self, row, index):
        def endpoint(address, port):
            return f"{address}:{port}" if port is not None else address

        stamp = datetime.fromtimestamp(row["time_ns"] / 1e9).strftime("%H:%M:%S.%f")[:-3]
        values = [
            stamp, row["protocol"], str(row["interface_id"]) if row["interface_id"] is not None else "",
            endpoint(row["src"], row["sport"]),
            endpoint(row["dst"], row["dport"]), str(row["length"]), row["summary"],
        ]
        table = self.controls["table"]
        item = LVITEM(mask=1, iItem=index, pszText=values[0])
        _send(table, LVM_INSERTITEMW, 0, ctypes.addressof(item))
        for col, text in enumerate(values[1:], 1):
            item = LVITEM(iSubItem=col, pszText=text)
            _send(table, LVM_SETITEMTEXTW, index, ctypes.addressof(item))

    def _refresh_rows(self, session):
        current_session = session["session_id"] if session else None
        if self.display_session != current_session:
            _send(self.controls["table"], LVM_DELETEALLITEMS, 0, 0)
            self.rows = []
            self.display_session = current_session
        if current_session is None:
            return
        tail = self.store.latest_packets(current_session, ROW_LIMIT)
        keys = [row["cursor"] for row in tail]
        if keys == self.rows:
            return
        table = self.controls["table"]
        scroll = _send(table, LVM_GETTOPINDEX, 0, 0)
        page = _send(table, LVM_GETCOUNTPERPAGE, 0, 0)
        follow = not self.rows or scroll + page >= len(self.rows) - 1
        _send(table, WM_SETREDRAW, 0, 0)
        try:
            if self.rows and keys and keys[0] in self.rows:
                remove_count = self.rows.index(keys[0])
                remaining = self.rows[remove_count:]
                if keys[:len(remaining)] == remaining:
                    for _ in range(remove_count):
                        _send(table, LVM_DELETEITEM, 0, 0)
                    for index in range(len(remaining), len(tail)):
                        self._append_row(tail[index], index)
                else:
                    self._replace_rows(tail)
            else:
                self._replace_rows(tail)
            self.rows = keys
            if follow and keys:
                _send(table, LVM_ENSUREVISIBLE, len(keys) - 1, 0)
        finally:
            _send(table, WM_SETREDRAW, 1, 0)
            _redraw(table, None, True)

    def _replace_rows(self, rows):
        _send(self.controls["table"], LVM_DELETEALLITEMS, 0, 0)
        for index, row in enumerate(rows):
            self._append_row(row, index)

    def _tick(self):
        session = self.store.latest()
        active = self.controller.active
        preparing = self._is_preparing()
        with self.preparation_lock:
            detection = self.detection_result
            self.detection_result = None
            prepare_message = self.preparation_progress
        if detection is not None and not active:
            self._refresh_options(detection)
        if self.component_report is None or detection is not None or time.monotonic() - self.component_checked_at > 2:
            self.component_report = components.component_status(self.store.home)
            self.component_checked_at = time.monotonic()
        component = self.component_report
        state = session["state"] if session else ""
        status = STATE_LABELS.get(state, "未运行")
        cleanup = ""
        if session and state in ("stopped", "failed"):
            cleanup = {True: "已确认清理", False: "清理失败", None: "清理未确认"}[session["cleanup_ok"]]
        components_text = "抓包就绪" if component["ready"] else "依赖可用，待检测网卡" if component["dependencies_ready"] else "依赖未就绪"
        _set_text(self.controls["directory"], f"Wireshark 目录：{component['wireshark_dir'] or '未找到'}")
        deps = component["dependencies"]
        states = {"available": "可用", "missing": "未安装", "outdated": "版本旧", "incomplete": "不完整",
                  "unknown": "未知", "admin_required": "需要管理员", "driver_stopped": "驱动未运行",
                  "present": "已有", "absent": "未发现"}

        def description(item):
            return f"{item.get('version') or '版本未知'}（{states.get(item['state'], item['state'])}）"

        last = component.get("last_install")
        last_text = f"上次准备：{last['component']} {last['state']} {last.get('code', '')}（退出码 {last.get('exit_code')}）" if last else "尚无本插件安装回执"
        legacy_text = "，将保留旧驱动，Npcap 不启用 WinPcap 兼容模式" if deps["winpcap"]["state"] == "present" else ""
        ws = deps["wireshark"]
        runtime = deps["vc_runtime"]
        _set_text(self.controls["dependency"],
                  f"VC {runtime['architecture']} {description(runtime)}；dumpcap {ws['dumpcap_version'] or '缺失'} / TShark {ws['tshark_version'] or '缺失'}（{states.get(ws['state'], ws['state'])}）\n"
                  f"Npcap {description(deps['npcap'])}；WinPcap {description(deps['winpcap'])}{legacy_text}\n"
                  f"来源：Windows 注册表、驱动服务、实际工具文件；{last_text}")
        selected_count = sum(1 for index in range(len(self.options))
                             if _send(self.controls["options"], LB_GETSEL, index, 0) > 0)
        snapshot_ns = component["last_detection"]["snapshot_ns"]
        detected_at = datetime.fromtimestamp(snapshot_ns / 1e9).strftime("%m-%d %H:%M:%S") if snapshot_ns else "未检测"
        _set_text(self.controls["scope"],
                  f"抓包网卡：选中 {selected_count}/{len(self.options)}（最多 {components.MAX_INTERFACES} 个）  上次检测 {detected_at}")
        _set_text(self.controls["status"], f"{status}  |  {components_text}  |  {'管理员' if self.admin else '普通权限'}  {cleanup}   单次上限 512 MiB，列表最近 500 包")
        if session:
            def number(key):
                value = session[key]
                return f"{value:,}" if value is not None else "未知"
            _set_text(self.controls["stats"],
                      f"采集包 {number('captured_packets')}   字节 {number('captured_bytes')}   "
                      f"元数据 {number('packet_count')}   元数据丢失 {number('telemetry_dropped')}   "
                      f"采集丢包 {number('capture_dropped')}\n解析状态 {session['parser_status']}   "
                      f"解析积压 {number('parser_backlog_bytes')} 字节   解析错误 {session['parser_error_code'] or '无'}")
            _set_text(self.controls["path"], f"本地原始包：{self.store.capture_dir(session['session_id']) / 'capture.pcapng'}")
        else:
            _set_text(self.controls["stats"], "开始后实时显示已记录的网络包。")
            _set_text(self.controls["path"], f"本地数据：{self.store.home}")
        timer_notice = self.controller.timed_notice()
        error = session["error_code"] if session else None
        notice = (NOTICES.get(timer_notice, timer_notice) or (prepare_message if preparing else "") or self.status_notice
                  or (NOTICES.get(error, f"引擎状态：{error}") if error else "") or prepare_message
                  or NOTICES.get(component["next_action"], "")
                  or "只覆盖所选网卡可见的流量；多个网卡可能记录重复包，加密内容不解密。")
        if selected_count > components.MAX_INTERFACES:
            notice = f"选中网卡超过 {components.MAX_INTERFACES} 个，请取消部分选择后开始。"
        _set_text(self.controls["notice"], notice)
        idle = not active and not preparing and not self.closing
        _enable(self.controls["start"], idle and component["ready"]
                and 0 < selected_count <= components.MAX_INTERFACES)
        _enable(self.controls["stop"], active and self.controller.stop_monotonic is None)
        _enable(self.controls["retry"], active and self.controller.stop_monotonic is None
                and session is not None and session["parser_status"] in ("failed", "incomplete"))
        _enable(self.controls["options"], idle)
        _enable(self.controls["refresh"], idle)
        _enable(self.controls["choose"], idle)
        _enable(self.controls["prepare"], idle and not component["ready"]
                and not component["reboot_required"] and component["next_action"] not in (
                    "INSTALLER_ALREADY_RUNNING", "INSTALLER_PROCESS_UNKNOWN"))
        _enable(self.controls["admin"], idle and not self.admin)
        self._refresh_rows(session)
        if self.closing and not active and not preparing:
            if self.close_after_preparing or session is None or session["cleanup_ok"] is True:
                _destroy(self.hwnd)
            else:
                self.closing = False
                self.status_notice = "引擎已退出，但没有确认清理成功。请查看状态。"

    def _on_close(self):
        if self.controller.active:
            self.closing = True
            self.controller.stop()
        elif self._is_preparing():
            self.closing = True
            self.close_after_preparing = True
            self.status_notice = "正在完成组件准备，结束后关闭。"
        else:
            _destroy(self.hwnd)

    def _wndproc(self, hwnd, message, wparam, lparam):
        try:
            if message == WM_GETMINMAXINFO:
                info = ctypes.cast(lparam, ctypes.POINTER(MINMAXINFO)).contents
                info.ptMinTrackSize.x = 920
                info.ptMinTrackSize.y = 640
                return 0
            if message == WM_SIZE:
                self._layout()
                return 0
            if message == WM_COMMAND:
                code = (wparam >> 16) & 0xFFFF
                control_id = wparam & 0xFFFF
                if code == 0:
                    if control_id == ID_START:
                        self._start()
                    elif control_id == ID_STOP:
                        self.controller.stop()
                    elif control_id == ID_REFRESH:
                        self._prepare()
                    elif control_id == ID_PREPARE:
                        self._prepare(install=True)
                    elif control_id == ID_CHOOSE_DIR:
                        self._choose_directory()
                    elif control_id == ID_WIRESHARK:
                        os.startfile(components.WIRESHARK_URL)
                    elif control_id == ID_NPCAP:
                        os.startfile(components.NPCAP_URL)
                    elif control_id == ID_RETRY:
                        self.controller.retry_parser()
                    elif control_id == ID_ADMIN and not self.controller.active and not self._is_preparing():
                        if reopen_admin(self.hwnd, self.store.home):
                            _destroy(self.hwnd)
                        else:
                            self.status_notice = "管理员启动未完成，可以稍后重试。"
                return 0
            if message == WM_TIMER:
                self._tick()
                return 0
            if message == WM_CLOSE:
                self._on_close()
                return 0
            if message == WM_DESTROY:
                _kill_timer(hwnd, 1)
                _post_quit(0)
                return 0
        except Exception:
            self.status_notice = "界面操作失败，请查看状态后重试。"
            if self.controls.get("notice"):
                _set_text(self.controls["notice"], self.status_notice)
            return 0
        return _defwindow(hwnd, message, wparam, lparam)

    def run(self):
        result = _co_initialize(None, 2)  # COINIT_APARTMENTTHREADED
        try:
            self.create()
            message = wintypes.MSG()
            while True:
                received = _get_message(ctypes.byref(message), None, 0, 0)
                if received <= 0:
                    break
                _translate(ctypes.byref(message))
                _dispatch(ctypes.byref(message))
        finally:
            if result >= 0:
                _co_uninitialize()


def run_gui(home, wait_for_lock=False):
    lock = UiLock(home)
    if not lock.acquire(wait_for_lock):
        return
    try:
        store = Store(home)
        store.initialize()
        store.recover_stale()
        CaptureWindow(store, lock).run()
    finally:
        lock.release()
