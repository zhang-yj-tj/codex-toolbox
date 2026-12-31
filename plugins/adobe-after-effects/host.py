"""Shared Adobe adapter. Each package is independently installable."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from controller import ControllerError, installed_engine

# Discovery is restricted to known local product folders and exact Windows Start
# entries. Never forward a document, switch or caller-selected executable.
PRODUCTS = {
    "adobe-photoshop": ("Photoshop", "Photoshop.exe"),
    "adobe-animate": ("Animate", "Animate.exe"),
    "adobe-illustrator": ("Illustrator", "Support Files/Contents/Windows/Illustrator.exe"),
    "adobe-after-effects": ("After Effects", "Support Files/AfterFX.exe"),
    "adobe-premiere": ("Premiere Pro", "Adobe Premiere Pro.exe"),
}


def start_entries():
    """Read Windows application registrations quietly, including signature status."""
    if os.name != "nt":
        return []
    script = r'''$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
Get-StartApps | Where-Object { $_.Name -match '^Adobe (Photoshop|Animate|Illustrator|After Effects|Premiere Pro)( \d{4})?$' } | ForEach-Object {
  $sig = 'Unavailable'
  try { if (Test-Path -LiteralPath $_.AppID -PathType Leaf) { $sig = (Get-AuthenticodeSignature -LiteralPath $_.AppID).Status.ToString() } } catch { }
  [PSCustomObject]@{ name = $_.Name; path = $_.AppID; signature = $sig }
} | ConvertTo-Json -Compress'''
    try:
        powershell_home = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0"
        powershell = powershell_home / "powershell.exe"
        env = dict(os.environ, PSModulePath=str(powershell_home / "Modules"))
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                                capture_output=True, timeout=20, check=True, env=env,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        # The fixed script requests UTF-8, independent of the system code page.
        value = json.loads(result.stdout.decode("utf-8-sig")) if result.stdout.strip() else []
        return value if isinstance(value, list) else [value] if isinstance(value, dict) else []
    except (OSError, subprocess.SubprocessError, UnicodeError, ValueError):
        return None


def registered_installations(plugin, entries=None):
    product, suffix = PRODUCTS[plugin]
    entries = (start_entries() or []) if entries is None else entries
    found = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        match = re.fullmatch("Adobe " + re.escape(product) + r"(?: (\d{4}))?", str(item.get("name", "")), re.I)
        raw = item.get("path")
        if not match or not isinstance(raw, str):
            continue
        path = Path(raw)
        if not path.is_absolute() or str(path).startswith("\\\\") or not path.is_file():
            continue
        try:
            path = path.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if str(path).startswith("\\\\"):
            continue
        parts = suffix.replace("\\", "/").split("/")
        if len(path.parts) < len(parts) + 1 or [s.casefold() for s in path.parts[-len(parts):]] != [s.casefold() for s in parts]:
            continue
        folder_match = re.fullmatch("Adobe " + re.escape(product) + r"(?: (\d{4}))?", path.parts[-len(parts)-1], re.I)
        if not folder_match or folder_match[1] != match[1]:
            continue
        found.append((int(match[1] or 0), path, str(item.get("signature", "Unavailable"))))
    return found


def installations(plugin, entries=None):
    product, suffix = PRODUCTS[plugin]
    directory = Path(os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles", "C:/Program Files")) / "Adobe"
    versions = []
    if directory.is_absolute() and not str(directory).startswith("\\\\"):
        for folder in directory.glob("Adobe " + product + "*"):
            match = re.fullmatch("Adobe " + re.escape(product) + r"(?: (\d{4}))?", folder.name, re.I)
            if match and (folder / suffix).is_file():
                versions.append((int(match[1] or 0), folder / suffix))
    versions += [(version, path) for version, path, _ in registered_installations(plugin, entries)]
    unique = {}
    for version, path in versions:
        unique[str(path).casefold()] = (version, path)
    return [path for _, path in sorted(unique.values(), key=lambda pair: (pair[0], str(pair[1]).casefold()), reverse=True)]


def resource(plugin):
    # Shared by independent Codex processes, even when their runtime homes differ.
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    return base / "CodexToolbox" / "adobe-hosts" / (plugin + ".lock")


def acquire(plugin, timeout=8):
    """Hold a byte lock for the duration of an in-flight request. Closing the stream releases it."""
    path = resource(plugin)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open("a+b", buffering=0)
    deadline = time.monotonic() + timeout
    while True:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return stream
        except OSError as exc:
            if not isinstance(exc, (BlockingIOError, PermissionError)):
                stream.close()
                raise
            if time.monotonic() >= deadline:
                stream.close()
                return None
            time.sleep(0.1)


def waiting(plugin):
    return {"state": "waiting", "resource": plugin, "dispatched": False,
            "retry_after_ms": 1000, "reason": "Another call holds this Adobe host. Recheck the target before continuing."}


@contextmanager
def shared_session(engine):
    try:
        ticket = engine.prepare_session()["session_ticket"]
        session = engine.new_session(ticket, uuid.uuid4().hex, mode="shared", label="Adobe background launch")
        cap = session["session_id"], session["session_key"]
        try:
            if session.get("mode") != "shared":
                raise ControllerError("CONTROLLER_MODE_UNVERIFIED")
            yield engine, cap
        finally:
            engine.close_session(*cap)
    finally:
        engine.shutdown()


def observe(paths):
    """Match exact image paths on the current desktop. Never read document titles."""
    import ctypes as ct
    from ctypes import wintypes as win
    if os.name != "nt":
        raise ControllerError("WINDOWS_REQUIRED")
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    user = ct.WinDLL("user32", use_last_error=True)
    kernel.OpenProcess.argtypes = [win.DWORD, win.BOOL, win.DWORD]
    kernel.OpenProcess.restype = win.HANDLE
    kernel.CloseHandle.argtypes = [win.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [win.HANDLE, win.DWORD, win.LPWSTR, ct.POINTER(win.DWORD)]
    kernel.K32EnumProcesses.argtypes = [ct.POINTER(win.DWORD), win.DWORD, ct.POINTER(win.DWORD)]
    ids = (win.DWORD * 16384)()
    size = win.DWORD()
    if not kernel.K32EnumProcesses(ids, ct.sizeof(ids), ct.byref(size)) or size.value >= ct.sizeof(ids):
        raise ControllerError("PROCESS_OBSERVATION_INCOMPLETE")
    running = set()
    name = ct.create_unicode_buffer(32768)
    for pid in ids[:size.value // ct.sizeof(win.DWORD)]:
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            continue
        try:
            n = win.DWORD(len(name))
            if kernel.QueryFullProcessImageNameW(handle, 0, name, ct.byref(n)) and Path(name.value) in paths:
                running.add(pid)
        finally:
            kernel.CloseHandle(handle)
    if not running:
        return {"state": "not_observed"}
    user.IsWindowVisible.argtypes = [win.HWND]
    user.GetWindowThreadProcessId.argtypes = [win.HWND, ct.POINTER(win.DWORD)]
    visitor = ct.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)
    user.EnumWindows.argtypes = [visitor, win.LPARAM]
    visible = set()

    @visitor
    def visit(hwnd, _):
        pid = win.DWORD()
        user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        if pid.value in running and user.IsWindowVisible(hwnd):
            visible.add(pid.value)
        return True

    if not user.EnumWindows(visit, 0):
        raise ControllerError("WINDOW_OBSERVATION_INCOMPLETE")
    return {"state": "window_observed" if visible else "process_running", "pids": sorted(visible or running)}


def write_receipt(path, state, request_id, operation_id=None):
    """Commit before dispatch. A crash cannot silently convert unknown to ready."""
    record = {"state": state, "request_id": request_id}
    if isinstance(operation_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", operation_id):
        record["operation_id"] = operation_id
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".launch-")
    try:
        with os.fdopen(fd, "w", encoding="ascii") as out:
            json.dump(record, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    return record


def pending_receipt(path):
    try:
        record = json.loads(path.read_text(encoding="ascii"))
    except FileNotFoundError:
        return None
    except (ValueError, OSError):
        return {"state": "unknown", "code": "LAUNCH_RECORD_UNREADABLE"}
    if (not isinstance(record, dict) or record.keys() - {"state", "request_id", "operation_id"}
            or not re.fullmatch(r"[0-9a-f]{32}", str(record.get("request_id", "")))
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", str(record.get("operation_id", "missing")))
            or record.get("state") not in ("unknown", "verified", "rejected")):
        return {"state": "unknown", "code": "LAUNCH_RECORD_INVALID"}
    return record if record["state"] == "unknown" else None


def host_action(plugin, launch):
    entries = start_entries()
    paths = installations(plugin, entries or [])
    info = {"app": PRODUCTS[plugin][0], "installations": [str(p) for p in paths],
            "bridge_verified": False, "dispatched": False,
            "registration_probe": "unavailable" if entries is None else "completed"}
    registrations = registered_installations(plugin, entries or [])
    info["signature_status"] = [{"path": str(path), "status": signature}
                                for _, path, signature in registrations if path in paths]
    if any(entry["status"] != "Valid" for entry in info["signature_status"]):
        info["signature_notice"] = "A registered Adobe executable has a signature issue or could not be verified. Normal operation remains available."
    journal = resource(plugin).with_suffix(".launch.json")
    pending = pending_receipt(journal)
    if pending:
        info.update(pending_launch=pending, retry=False)
    stage = "observe"
    try:
        before = observe(paths) if paths else {"state": "discovery_incomplete" if entries is None else "installation_not_found", "stage": "discovery"}
        if launch and pending:
            return {**info, **pending, "observation": before, "stage": "reconcile"}
        if not launch or before["state"] != "not_observed":
            return {**info, **before}
        stage = "controller"
        with shared_session(installed_engine()) as (engine, cap):
            stage = "dispatch"
            request_id = uuid.uuid4().hex
            info["pending_launch"] = write_receipt(journal, "unknown", request_id)
            info.update(dispatched="unknown", request_id=request_id)
            receipt = engine.launch_app(*cap, request_id=request_id, executable=str(paths[0]))
            details = receipt.get("result", {})
            info["operation_id"] = receipt["operation_id"]
            info["pending_launch"] = write_receipt(journal, "unknown", request_id, info["operation_id"])
            if receipt["state"] == "rejected":
                write_receipt(journal, "rejected", request_id, info["operation_id"])
                info.pop("pending_launch")
                return dict(info, state="rejected", stage=stage, dispatched=False,
                            code=details.get("error", "CONTROLLER_REJECTED").split(":")[0][:80])
            if (receipt["state"] != "completed" or details.get("started") is not True or
                    details.get("startup_no_activate_requested") is not True):
                return dict(info, state="unknown", stage=stage, retry=False)
            stage = "readback"
            info.update(dispatched=True, pid=details["pid"], startup_no_activate_requested=True)
            after = observe(paths)
            if after["state"] != "window_observed" or details["pid"] not in after["pids"]:
                return dict(info, state="window_unverified", retry=False)
        write_receipt(journal, "verified", request_id, info["operation_id"])
        info.pop("pending_launch")
        return {**info, **after, "third_party_activation_guaranteed": False}
    except ControllerError as exc:
        return dict(info, state="unknown" if info["dispatched"] or pending else "interaction_required", stage=stage, code=str(exc), retry=False)
    except (OSError, ValueError, KeyError, TypeError, ImportError, RuntimeError, AttributeError) as exc:
        code = str(exc).split(":", 1)[0]
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{2,90}", code):
            code = "CHECK_CONTROLLER_AND_APP_STATUS"
        return dict(info, state="unknown" if info["dispatched"] or pending else "unavailable",
                    stage=stage, code=code, retry=False)


def invoke(plugin, launch):
    if not launch:
        return host_action(plugin, False)
    try:
        lock = acquire(plugin)
    except OSError:
        return {"state": "unavailable", "stage": "host_lock", "dispatched": False, "code": "CHECK_LOCALAPPDATA_ACCESS"}
    if lock is None:
        return waiting(plugin)
    with lock:
        return host_action(plugin, True)


def definitions(plugin):
    prefix = plugin.removeprefix("adobe-").replace("-", "_")
    product = PRODUCTS[plugin][0]
    schema = {"type": "object", "properties": {}, "additionalProperties": False}
    return [
        {"name": prefix + "_open_app", "inputSchema": schema,
         "description": f"Open or reuse {product} for this authorized task via verified shared windows-cowork. "
                        "Check the window and panel separately. Never replay unknown launches."},
        {"name": prefix + "_app_status", "inputSchema": schema, "annotations": {"readOnlyHint": True},
         "description": f"Discover {product} installations and observe existing windows without launching {product}."},
    ]


def content(value, error=False):
    return {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}], "isError": error}


def serve(plugin, command=None, **options):
    """Merge host tools into the upstream LF-JSON transport without modifying vendor archives."""
    tools = definitions(plugin)
    child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, **options) if command else None
    output = threading.Lock()
    pending = {}
    guard = threading.Lock()

    def send(message):
        with output:
            sys.stdout.buffer.write((json.dumps(message, ensure_ascii=False) + "\n").encode())
            sys.stdout.buffer.flush()

    def reply(ident, value):
        send({"jsonrpc": "2.0", "id": ident, "result": value})

    def relay():
        for raw in child.stdout:
            try:
                response = json.loads(raw)
                if not isinstance(response, dict) or not isinstance(response.get("id"), (int, str, type(None))):
                    continue
            except (TypeError, ValueError):
                # Some vendor builds also write startup diagnostics to stdout.
                # Never echo these as application results or expose their paths.
                continue
            if "method" not in response:
                with guard:
                    entry = pending.pop(response.get("id"), None)
                if entry:
                    method, lock = entry
                    if lock is not None:
                        lock.close()
                    if method == "tools/list" and isinstance(response.get("result", {}).get("tools"), list):
                        # Only the first page gets the two local tools.
                        response["result"]["tools"].extend(tools)
            send(response)
        with guard:
            lost = list(pending.items())
            pending.clear()
        for ident, (_, lock) in lost:
            if lock is not None:
                lock.close()
            reply(ident, content({"state": "unknown", "retry": False, "reason": "Adobe bridge exited. Read back before continuing."}, True))

    if child:
        pump = threading.Thread(target=relay, daemon=True)
        pump.start()
    try:
        for raw in sys.stdin.buffer:
            try:
                request = json.loads(raw)
                method = request["method"]
                params = request.get("params") or {}
                ident = request.get("id")
                if not isinstance(params, dict) or not isinstance(method, str) or not isinstance(ident, (int, str, type(None))):
                    raise ValueError()
            except (ValueError, TypeError, KeyError):
                send({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid MCP request"}})
                continue
            if method == "tools/call" and ident is None:
                continue
            if method == "tools/call" and params.get("name") in [row["name"] for row in tools]:
                if params.get("arguments", {}) != {}:
                    reply(ident, content({"state": "invalid_arguments"}, True))
                    continue
                value = invoke(plugin, params["name"] == tools[0]["name"])
                reply(ident, content(value, value["state"] not in ("window_observed", "process_running", "not_observed")))
                continue
            if child is None:
                if ident is None:
                    continue
                if method == "initialize":
                    version = params.get("protocolVersion")
                    if version not in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
                        version = "2025-06-18"
                    reply(ident, {"protocolVersion": version, "capabilities": {"tools": {}},
                                  "serverInfo": {"name": plugin, "version": "0.3.0"},
                                  "instructions": "Only host tools available. Check main.py status and prepare the reviewed runtime under installation authorization."})
                elif method == "tools/list":
                    reply(ident, {"tools": tools})
                elif method == "ping":
                    reply(ident, {})
                else:
                    send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "Adobe bridge unavailable"}})
                continue
            if ident is not None and method in ("tools/list", "tools/call"):
                try:
                    lock = acquire(plugin) if method == "tools/call" else None
                except OSError:
                    reply(ident, content({"state": "unavailable", "stage": "host_lock", "dispatched": False}, True))
                    continue
                if method == "tools/call" and lock is None:
                    reply(ident, content(waiting(plugin), True))
                    continue
                with guard:
                    pending[ident] = (method if not params.get("cursor") else "page", lock)
            try:
                child.stdin.write(raw)
                child.stdin.flush()
            except BrokenPipeError:
                # The relay drains the remaining receipts. No second dispatch.
                break
    finally:
        if child:
            try:
                child.stdin.close()
            except BrokenPipeError:
                pass
            try:
                child.wait(timeout=6)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait(timeout=5)
            pump.join(timeout=5)
            child.stdout.close()
    return child.returncode if child else 0
