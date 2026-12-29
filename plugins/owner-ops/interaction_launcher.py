"""Launch this package's single-root login UI through installed Windows CoWork.

The detached worker owns the controller capability until its own window closes.
Only sanitized interaction receipts cross the launcher/worker/UI boundaries.
These receipts are trusted local UI reports, not authentication against another
process of the same Windows user. Always read back the business login status
before performing work that requires valid credentials or an authenticated user.
"""

import argparse
from contextlib import contextmanager, nullcontext
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from urllib.parse import urlsplit
import uuid


ROOT = Path(__file__).absolute().parent
MARKET = "codex-toolbox"
CONTROLLER = "windows-cowork"
ID = re.compile(r"[a-f0-9]{32}\Z")
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
MAX_JSON = 1024 * 1024
MAX_RECORDS = 256
MAX_REQUESTS = 512
START_TIMEOUT = 120
UI_TIMEOUT = 45
UI_STATES = {"shown", "completed", "cancelled", "failed"}
UI_ERRORS = {
    "AGY_NOT_FOUND", "AUTH_STATUS_UNAVAILABLE", "LOGIN_CANCELLED", "LOGIN_TIMEOUT",
    "LOGIN_FAILED", "LOGIN_NOT_CONFIRMED", "UI_FAILED", "AUTHENTICATION_REJECTED",
    "AUTHENTICATION_CHECK_UNAVAILABLE", "CREDENTIAL_SAVE_FAILED", "CREDENTIAL_LOAD_FAILED",
    "WINDOW_UNAVAILABLE", "COMMIT_OUTCOME_UNKNOWN", "CANCELLED", "AUTH_FAILED",
    "VERIFY_FAILED", "SAVE_FAILED", "GUI_FAILED", "SETUP_FAILED", "USER_CANCELLED",
    "DPAPI_UNAVAILABLE", "PRIVATE_INVENTORY_REQUIRED", "RUNTIME_REQUIRED", "HOST_IDENTITY_CHANGED",
    "SSH_UNAVAILABLE_OR_UNTRUSTED",
}
GIT_UI_ERRORS = {"GITHUB_BROWSER_UNAVAILABLE", "GITHUB_BROWSER_AUTH_FAILED", "GITHUB_BROWSER_TIMEOUT", "GOGS_TOKEN_OUTCOME_UNKNOWN"}
ERROR_CODES = UI_ERRORS | {
    "WORKER_OUTCOME_UNKNOWN", "WORKER_START_FAILED", "WORKER_START_TIMEOUT",
    "CONTROLLER_STARTUP_FAILED", "CONTROLLER_HEALTH_UNAVAILABLE", "CONTROLLER_NOT_INSTALLED",
    "CONTROLLER_RECEIPT_INVALID", "CONTROLLER_DISABLED", "CONTROLLER_CACHE_NOT_VERIFIED",
    "CONTROLLER_CONTENT_CHANGED", "CONTROLLER_ENTRY_UNSUPPORTED", "CONTROLLER_RECEIPT_UNAVAILABLE",
    "EMPTY_CONTROLLER_PACKAGE", "LINKED_CONTROLLER_PACKAGE", "CONTROLLER_MODULE_ALREADY_LOADED",
    "CONTROLLER_MODE_UNVERIFIED", "CONTROLLER_OUTCOME_UNKNOWN", "CONTROLLER_SESSION_CLEANUP_FAILED",
    "SESSION_TICKET_NOT_CREATED", "SESSION_TICKET_OUTCOME_UNKNOWN", "SESSION_TICKET_CREATED_WITHOUT_RECEIPT",
    "SESSION_CREATION_OUTCOME_UNKNOWN", "WINDOW_NOT_VERIFIED", "WINDOW_LAUNCH_REJECTED",
    "WINDOW_LAUNCH_OUTCOME_UNKNOWN", "WINDOW_OBSERVATION_UNKNOWN", "WINDOW_OR_RECEIPT_UNVERIFIED",
    "WINDOW_CLOSED_WITHOUT_RECEIPT", "UI_EXIT_OUTCOME_UNKNOWN", "INTERACTION_ID_COLLISION",
    "LINKED_INTERACTION_PATH", "INVALID_INTERACTION_PATH", "UNVERIFIED_INTERACTION_FILE",
}
STATES = {"starting", "window_opened", "completed", "cancelled", "failed", "unknown"}
PHASES = {"pending", "preparing", "launching", "monitoring", "finished"}


class InteractionError(ValueError):
    """A fixed safe diagnostic code; underlying exception details stay local."""


def _path(value):
    if not isinstance(value, (str, Path)) or not str(value) or len(str(value)) > 8192 or "\0" in str(value):
        raise InteractionError("INVALID_INTERACTION_PATH")
    source = Path(value).expanduser()
    if ".." in source.parts or str(source).startswith("\\\\"):
        raise InteractionError("INVALID_INTERACTION_PATH")
    path = Path(os.path.abspath(source))
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise InteractionError("LINKED_INTERACTION_PATH")
    return path


def _file(path):
    path = _path(path)
    if not path.is_file() or path.stat().st_nlink != 1:
        raise InteractionError("UNVERIFIED_INTERACTION_FILE")
    return path


def _read(path, missing=None):
    path = _path(path)
    if not path.exists() and missing is not None:
        return missing
    with _file(path).open("rb") as stream:
        raw = stream.read(MAX_JSON + 1)
    if len(raw) > MAX_JSON:
        raise InteractionError("INTERACTION_RECORD_TOO_LARGE")
    return json.loads(raw.decode("utf-8-sig"))


def _atomic(path, value, *, exclusive=False):
    path = _path(path)
    if path.exists():
        _file(path)
    data = (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    if len(data) > MAX_JSON:
        raise InteractionError("INTERACTION_RECORD_TOO_LARGE")
    fd, name = tempfile.mkstemp(prefix=".interaction-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if exclusive:
            if os.name == "nt":
                os.rename(name, path)  # On Windows rename refuses an existing destination.
            else:
                os.link(name, path)  # Atomic first receipt on platforms with overwrite-on-rename.
        else:
            os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _plugin():
    manifest = _read(ROOT / "plugin.json")
    name = manifest.get("name")
    if name not in {"antigravity-bridge", "plugin-importer", "git-publisher", "owner-ops"}:
        raise InteractionError("UNKNOWN_LOGIN_PACKAGE")
    return name


def _local_home():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "CodexToolbox"


def _toolbox_home(value=None):
    return _path(value or os.environ.get("TOOLBOX_HOME") or _local_home())


def _codex_home():
    return _path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def _tree_digest(root):
    digest = hashlib.sha256()
    count = 0
    for item in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        relative = item.relative_to(root)
        info = item.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise InteractionError("LINKED_CONTROLLER_PACKAGE")
        if any(part in {"__pycache__", ".git", ".pytest_cache"} for part in relative.parts):
            continue
        if item.is_file():
            if info.st_nlink != 1:
                raise InteractionError("LINKED_CONTROLLER_PACKAGE")
            count += 1
            digest.update(relative.as_posix().encode("utf-8") + b"\0")
            digest.update(hashlib.sha256(item.read_bytes()).digest())
    if not count:
        raise InteractionError("EMPTY_CONTROLLER_PACKAGE")
    return digest.hexdigest()


def verify_controller(toolbox_home=None):
    """Require the manager's native receipt, enabled config and precise cache bytes."""
    try:
        saved = _read(_toolbox_home(toolbox_home) / "state.json", {}).get("plugins", {}).get(CONTROLLER)
        if not isinstance(saved, dict) or saved.get("native_registered") is not True:
            raise InteractionError("CONTROLLER_NOT_INSTALLED")
        version, expected = saved.get("version"), saved.get("source_sha256")
        if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise InteractionError("CONTROLLER_RECEIPT_INVALID")
        if not isinstance(expected, str) or not DIGEST.fullmatch(expected):
            raise InteractionError("CONTROLLER_RECEIPT_INVALID")
        source = saved.get("marketplace_source")
        if not isinstance(source, str) or any(c.isspace() for c in source):
            raise InteractionError("CONTROLLER_RECEIPT_INVALID")
        parsed = urlsplit(source)
        _ = parsed.port
        if (parsed.scheme not in {"http", "https", "ssh"} or not parsed.hostname
                or not parsed.path.strip("/") or parsed.password is not None or parsed.query or parsed.fragment
                or (parsed.username and parsed.scheme != "ssh") or saved.get("native_marketplace", MARKET) != MARKET):
            raise InteractionError("CONTROLLER_RECEIPT_INVALID")

        codex = _codex_home()
        config = tomllib.loads(_file(codex / "config.toml").read_text(encoding="utf-8-sig"))
        if config.get("plugins", {}).get(CONTROLLER + "@" + MARKET, {}).get("enabled") is not True:
            raise InteractionError("CONTROLLER_DISABLED")
        cache = _path(codex / "plugins/cache" / MARKET / CONTROLLER / version)
        installed = saved.get("native_installed_path")
        if not isinstance(installed, str) or not Path(installed).is_absolute() or _path(installed) != cache or not cache.is_dir():
            raise InteractionError("CONTROLLER_CACHE_NOT_VERIFIED")
        if _tree_digest(cache) != expected:
            raise InteractionError("CONTROLLER_CONTENT_CHANGED")
        manifest = _read(cache / "plugin.json")
        registration = _read(cache / "mcp.json").get("mcpServers", {}).get(CONTROLLER, {})
        if (manifest.get("name") != CONTROLLER or manifest.get("version") != version
                or registration.get("type") != "stdio" or registration.get("command") != "python"
                or registration.get("args") != ["-B", "${PLUGIN_ROOT}/main.py", "--stdio"]
                or registration.get("cwd") != "${PLUGIN_ROOT}"):
            raise InteractionError("CONTROLLER_ENTRY_UNSUPPORTED")
        for entry in ("main.py", "cowork/engine.py", "cowork/tk_host.py"):
            _file(cache / entry)
        return cache
    except InteractionError:
        raise
    except (OSError, ValueError, TypeError, AttributeError):
        raise InteractionError("CONTROLLER_RECEIPT_UNAVAILABLE") from None


def _target(home=None, credential_file=None, device=None):
    plugin = _plugin()
    if device is not None and (plugin != "owner-ops" or not isinstance(device, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", device)):
        raise InteractionError("INVALID_LOGIN_ARGUMENTS")
    if plugin in {"antigravity-bridge", "git-publisher", "owner-ops"}:
        if credential_file is not None:
            raise InteractionError("INVALID_LOGIN_ARGUMENTS")
        variable = {"antigravity-bridge": "AGY_BRIDGE_HOME", "git-publisher": "GIT_PUBLISHER_HOME", "owner-ops": "OWNER_OPS_HOME"}[plugin]
        target = _path(home or os.environ.get(variable) or _local_home() / plugin)
        purpose = ["--purpose", "login"] if plugin in {"antigravity-bridge", "owner-ops"} else []
        return target, [*purpose, "--home", str(target), *(["--device", device] if device else [])]
    if home is not None:
        raise InteractionError("INVALID_LOGIN_ARGUMENTS")
    target = _path(credential_file or _local_home() / "credentials/plugin-importer-gogs.dpapi")
    return target, ["--credential-file", str(target)]


def _scope(target, device=None):
    return hashlib.sha256((os.path.normcase(str(target)) + "\0" + (device or "")).encode("utf-8")).hexdigest()


def _root(toolbox_home=None):
    return _path(_toolbox_home(toolbox_home) / _plugin() / "interactions")


def _manual(target, device=None):
    if _plugin() == "antigravity-bridge":
        args = ["--home", str(target), "--purpose", "login"]
    elif _plugin() in {"git-publisher", "owner-ops"}:
        args = ["--home", str(target), "setup"]
    else:
        args = ["setup", "--interactive", "--credential-file", str(target)]
    if device:
        args.extend(["--device", device])
    return {"manual_entry": str(ROOT / "main.py"), "manual_args": args}


@contextmanager
def _locked(root):
    root = _path(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = _path(root / "operation.lock")
    if lock.exists():
        _file(lock)
    with lock.open("a+b", buffering=0) as stream:
        deadline = time.monotonic() + 8
        while True:
            try:
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise InteractionError("INTERACTION_STATE_BUSY") from None
                time.sleep(.05)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


RECORD_KEYS = {"target", "scope", "created", "updated", "state", "phase", "window_opened",
               "worker_pid", "worker_start", "error_code", "ticket_outcome", "check_state_access", "device"}


def _registry(root):
    value = _read(root / "state.json", {"records": {}, "requests": {}})
    if not isinstance(value, dict) or set(value) != {"records", "requests"}:
        raise InteractionError("INTERACTION_STATE_INVALID")
    records, requests = value["records"], value["requests"]
    if not isinstance(records, dict) or not isinstance(requests, dict) or len(records) > MAX_RECORDS or len(requests) > MAX_REQUESTS:
        raise InteractionError("INTERACTION_STATE_INVALID")
    is_git_publisher = _plugin() == "git-publisher"
    optional = {"foreground_verified"} if is_git_publisher else set()
    errors = (ERROR_CODES | GIT_UI_ERRORS if is_git_publisher else ERROR_CODES) | {""}
    for ident, row in records.items():
        if (not ID.fullmatch(ident) or not isinstance(row, dict) or set(row) - optional != RECORD_KEYS
                or type(row.get("foreground_verified", False)) is not bool
                or not isinstance(row["target"], str) or not Path(row["target"]).is_absolute()
                or len(row["target"]) > 8192 or not isinstance(row["scope"], str) or not DIGEST.fullmatch(row["scope"])
                or (row["device"] is not None and (_plugin() != "owner-ops" or not isinstance(row["device"], str)
                    or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", row["device"])))
                or row["scope"] != _scope(row["target"], row["device"]) or row["state"] not in STATES or row["phase"] not in PHASES
                or type(row["window_opened"]) is not bool
                or any(type(row[k]) not in (int, float) or not 0 < row[k] < 10**12 for k in ("created", "updated"))
                or any(type(row[k]) is not int or not 0 <= row[k] < 2**64 for k in ("worker_pid", "worker_start"))
                or row["error_code"] not in errors
                or row["ticket_outcome"] not in {"", "not_created", "unknown", "created"}
                or type(row["check_state_access"]) is not bool):
            raise InteractionError("INTERACTION_STATE_INVALID")
    if any(not DIGEST.fullmatch(key) or not isinstance(ident, str) or ident not in records for key, ident in requests.items()):
        raise InteractionError("INTERACTION_STATE_INVALID")
    return value


def _independent_logins(root, value):
    # Old workers require the exact original registry schema. A side receipt
    # has no effect until BOTH the successor and its request binding are durable.
    if _plugin() != "git-publisher":
        return {}
    records, requests = value["records"], value["requests"]
    result = {}
    for ident, row in records.items():
        if row["state"] != "unknown" or row["error_code"] not in {"WORKER_OUTCOME_UNKNOWN", "WINDOW_OBSERVATION_UNKNOWN"}:
            continue
        path = root / (ident + ".independent.json")
        if not path.exists():
            continue
        audit = _read(path)
        if (not isinstance(audit, dict) or not isinstance(audit.get("successor"), str)
                or not ID.fullmatch(audit["successor"]) or not isinstance(audit.get("request_hash"), str)
                or not DIGEST.fullmatch(audit["request_hash"])):
            raise InteractionError("INTERACTION_STATE_INVALID")
        successor = records.get(audit["successor"])
        if successor is None and audit["request_hash"] not in requests:
            continue  # Crash before registry save. The old guard stays in force.
        receipt = _ui_result(root, ident)
        terminal = row["error_code"] == "WINDOW_OBSERVATION_UNKNOWN"
        if (not receipt or receipt["state"] != ("completed" if terminal else "shown")
                or receipt.get("configured") is not terminal or "error_code" in receipt
                or not successor or successor is row or successor["scope"] != row["scope"]
                or successor["created"] <= row["updated"] or row["phase"] != "finished" or row["window_opened"]
                or set(audit) != {"successor", "request_hash", "window_exited", "provider_outcome",
                                  "store_observation", "interaction_id", "record_digest", "receipt_digest"}
                or requests.get(audit["request_hash"]) != audit["successor"]
                or audit["interaction_id"] != ident or audit["record_digest"] != _receipt_digest(row)
                or audit["receipt_digest"] != _receipt_digest(receipt)
                or audit["window_exited"] is not True or audit["provider_outcome"] != "unknown"
                or audit["store_observation"] not in {"mtime_before_start", "mtime_since_start"}):
            raise InteractionError("INTERACTION_STATE_INVALID")
        result[ident] = audit
    return result


def _receipt_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _save(root, value):
    _atomic(root / "state.json", value)


def _result_path(root, ident):
    if not isinstance(ident, str) or not ID.fullmatch(ident):
        raise InteractionError("INVALID_INTERACTION_ID")
    return _path(root / (ident + ".json"))


def _ui_path(path, interaction_id):
    if not isinstance(path, (str, Path)) or not Path(path).is_absolute():
        raise InteractionError("INVALID_UI_RECEIPT_PATH")
    path = _path(path)
    root = path.parent
    if (root.name != "interactions" or root.parent.name != _plugin()
            or path != _result_path(root, interaction_id) or not root.is_dir()):
        raise InteractionError("INVALID_UI_RECEIPT_PATH")
    return path


def _reserved_ui_result(root, interaction_id):
    """Read a reserved result while the caller holds the registry lock."""
    row = _registry(root)["records"].get(interaction_id)
    if not row or row["phase"] not in {"launching", "monitoring"}:
        raise InteractionError("UI_RECEIPT_NOT_RESERVED")
    return _ui_result(root, interaction_id)


def validate_ui_result(path, interaction_id):
    """Check the UI's exact reserved result path before reading or writing it."""
    path = _ui_path(path, interaction_id)
    with _locked(path.parent):
        _reserved_ui_result(path.parent, interaction_id)
    return path


def user_foreground_ready(path, interaction_id):
    """Permit this UI to present itself after the worker has claimed its window."""
    if _plugin() != "git-publisher":
        raise InteractionError("WINDOW_UNAVAILABLE")
    path = _ui_path(path, interaction_id)
    with _locked(path.parent):
        row = _registry(path.parent)["records"].get(interaction_id)
        if not row or row["state"] != "starting" or row["phase"] not in {"launching", "monitoring"}:
            raise InteractionError("WINDOW_UNAVAILABLE")
        phase, worker_pid, worker_start = row["phase"], row["worker_pid"], row["worker_start"]
    if _process(worker_pid, worker_start)[0] != "alive":
        raise InteractionError("WINDOW_UNAVAILABLE")
    return phase == "monitoring"


def _ui_result(root, ident):
    path = _result_path(root, ident)
    # The AGY writer publishes its first receipt using a short-lived hard link.
    # Do not read linked files; allow its temporary name to be unlinked first.
    try:
        if path.stat().st_nlink != 1:
            return None
    except FileNotFoundError:
        return None
    value = _read(path, {})
    if value == {}:
        return None
    flag = "signed_in" if _plugin() == "antigravity-bridge" else "configured"
    allowed = {"interaction_id", "state", "error_code", flag}
    errors = UI_ERRORS
    if _plugin() == "git-publisher":
        allowed.add("foreground_verified")
        errors = UI_ERRORS | GIT_UI_ERRORS
    if (not isinstance(value, dict) or set(value) - allowed
            or value.get("interaction_id") != ident or value.get("state") not in UI_STATES
            or ("error_code" in value and value["error_code"] not in errors)
            or type(value.get("foreground_verified", False)) is not bool
            or (flag in value and type(value[flag]) is not bool)
            or (value["state"] == "completed") != (value.get(flag) is True)):
        raise InteractionError("UI_RECEIPT_INVALID")
    return value


def _commit_outcome_unknown(root, ident):
    # A terminal UI receipt is durable independently of the worker registry.
    try:
        result = _ui_result(root, ident)
        return bool(result and result.get("error_code") == "COMMIT_OUTCOME_UNKNOWN")
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def write_ui_result(path, interaction_id, state, error_code=None, *, configured=False, signed_in=False,
                    foreground_verified=None):
    path = _ui_path(path, interaction_id)
    plugin = _plugin()
    flag = "signed_in" if plugin == "antigravity-bridge" else "configured"
    errors = UI_ERRORS | GIT_UI_ERRORS if plugin == "git-publisher" else UI_ERRORS
    confirmed = signed_in if flag == "signed_in" else configured
    if (state not in UI_STATES or type(confirmed) is not bool or (state == "completed") != confirmed
            or (error_code is not None and error_code not in errors)):
        raise InteractionError("UI_RECEIPT_INVALID")
    value = {"interaction_id": interaction_id, "state": state, flag: confirmed}
    if error_code is not None:
        value["error_code"] = error_code
    if foreground_verified is not None:
        if plugin != "git-publisher" or type(foreground_verified) is not bool:
            raise InteractionError("UI_RECEIPT_INVALID")
        value["foreground_verified"] = foreground_verified
    with _locked(path.parent):
        old = _reserved_ui_result(path.parent, interaction_id)
        if old and old["state"] in {"completed", "cancelled", "failed"}:
            if value != old:
                raise InteractionError("UI_RECEIPT_ALREADY_FINISHED")
            return
        _atomic(path, value, exclusive=old is None)


def _process(pid, expected=0):
    """Return the PID's creation identity plus liveness, without modifying it."""
    if type(pid) is not int or pid <= 0:
        return "gone", 0
    if os.name != "nt":
        try:
            start = int((Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[19])
        except FileNotFoundError:
            return "gone", 0
        except (OSError, ValueError, IndexError):
            return "unknown", 0
        return ("alive" if not expected or start == expected else "gone"), start
    import ctypes as c
    from ctypes import wintypes as w
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    kernel.GetProcessTimes.argtypes = [w.HANDLE, *([c.POINTER(w.FILETIME)] * 4)]
    kernel.GetProcessTimes.restype = w.BOOL
    kernel.WaitForSingleObject.argtypes, kernel.WaitForSingleObject.restype = [w.HANDLE, w.DWORD], w.DWORD
    kernel.CloseHandle.argtypes = [w.HANDLE]
    handle = kernel.OpenProcess(0x101000, False, pid)
    if not handle:
        return ("gone" if c.get_last_error() == 87 else "unknown"), 0
    try:
        created, exited, cpu, user = (w.FILETIME() for _ in range(4))
        if not kernel.GetProcessTimes(handle, c.byref(created), c.byref(exited), c.byref(cpu), c.byref(user)):
            return "unknown", 0
        start = (created.dwHighDateTime << 32) | created.dwLowDateTime
        wait = kernel.WaitForSingleObject(handle, 0)
        status = "alive" if wait == 258 else "gone" if wait == 0 else "unknown"
        return ("gone" if expected and start != expected else status), start
    finally:
        kernel.CloseHandle(handle)


def _request_hash(scope, request_id):
    if request_id is None:
        return None
    if not isinstance(request_id, str) or not request_id or len(request_id) > 160 or "\0" in request_id:
        raise InteractionError("INVALID_REQUEST_ID")
    return hashlib.sha256((scope + "\0" + request_id).encode("utf-8")).hexdigest()


def _active(row):
    return row["phase"] != "finished" or row["state"] == "unknown"


def _refresh(root, ident, row):
    if row["phase"] == "finished":
        return False
    pid, start = row["worker_pid"], row["worker_start"]
    if row["state"] == "starting" and time.time() - row["created"] > START_TIMEOUT:
        phase = "finished" if row["phase"] in {"pending", "preparing"} else row["phase"]
        row.update(state="unknown", phase=phase, window_opened=False, error_code="WORKER_START_TIMEOUT", updated=time.time())
        return True
    if not pid or not start:
        if time.time() - row["created"] <= START_TIMEOUT:
            return False
    elif _process(pid, start)[0] == "alive":
        return False
    code = "WORKER_OUTCOME_UNKNOWN"
    if row["error_code"] == "COMMIT_OUTCOME_UNKNOWN" or (
            row["phase"] in {"launching", "monitoring"} and _commit_outcome_unknown(root, ident)):
        code = "COMMIT_OUTCOME_UNKNOWN"
    row.update(state="unknown", phase="finished", window_opened=False, error_code=code, updated=time.time())
    return True


def _public(ident, row, *, reused=False):
    result = {"state": row["state"], "interaction_id": ident, "window_requested": True,
              "window_opened": row["window_opened"], "reused": reused}
    if row["error_code"]:
        result["error_code"] = row["error_code"]
    if row["ticket_outcome"]:
        result.update(ticket_outcome=row["ticket_outcome"], check_state_access=row["check_state_access"], automatic_retry=False)
    if row["device"]:
        result["device"] = row["device"]
    if row["window_opened"] and "foreground_verified" in row:
        result["foreground_verified"] = row["foreground_verified"]
    if row["state"] in {"failed", "unknown", "cancelled"}:
        result.update(_manual(row["target"], row["device"]))
    return result


def _required(code, target=None, device=None):
    result = {"state": "interaction_required", "error_code": code, "window_requested": False, "window_opened": False}
    if target is not None:
        result.update(_manual(target, device))
    return result


def _lookup(registry, scope, request_hash, *, exited=()):
    if request_hash in registry["requests"]:
        ident = registry["requests"][request_hash]
        return ident, registry["records"][ident]
    candidates = [(ident, row) for ident, row in registry["records"].items() if row["scope"] == scope and ident not in exited and _active(row)]
    return max(candidates, key=lambda item: item[1]["created"]) if candidates else (None, None)


def _busy(root, scope, request_hash, interaction_id=None):
    # The lock owner may change the registry immediately. An atomic snapshot
    # can identify the existing request, but never proves a window is open now.
    result = {"state": "unknown", "error_code": "INTERACTION_STATE_BUSY",
              "window_requested": False, "window_opened": False, "automatic_retry": False}
    try:
        value = _registry(root)
        if interaction_id is not None:
            ident, row = interaction_id, value["records"].get(interaction_id)
        else:
            ident, row = _lookup(value, scope, request_hash)
            if not row and request_hash is None:
                candidates = [(i, r) for i, r in value["records"].items() if r["scope"] == scope]
                if candidates:
                    ident, row = max(candidates, key=lambda item: item[1]["created"])
        if row and row["scope"] == scope:
            observed = {"state": row["state"], "window_opened": row["window_opened"], "updated": row["updated"]}
            if row["error_code"]:
                observed["error_code"] = row["error_code"]
            result.update(interaction_id=ident, window_requested=True, reused=True, last_observed=observed)
    except (OSError, ValueError, TypeError, AttributeError):
        pass  # The registry may have changed during this read; no new launch.
    return result


def _worker_args(root, ident):
    return [sys.executable, "-B", "-E", "-I", "-S", "-X", "pycache_prefix=" + str(root / (".bytecode-" + ident)),
            str(_file(ROOT / "interaction_launcher.py")), "--worker", "--interaction-id", ident,
            "--toolbox-home", str(root.parent.parent)]


def launch(purpose="login", *, home=None, credential_file=None, device=None, request_id=None, toolbox_home=None, wait_seconds=12, recovery=None):
    """Request at most one login window per target; never replay unknown actions."""
    target = None
    requested_id = None
    try:
        if purpose != "login" or type(wait_seconds) not in (int, float) or not 0 <= wait_seconds <= 30:
            raise InteractionError("INVALID_LOGIN_ARGUMENTS")
        target, _ = _target(home, credential_file, device)
        scope = _scope(target, device)
        request_hash = _request_hash(scope, request_id)
        if recovery is not None and (_plugin() != "git-publisher" or not request_hash):
            raise InteractionError("INVALID_LOGIN_ARGUMENTS")
        root = _root(toolbox_home)
        verified = False
        controller = None
        while True:
            with (recovery.guard(target) if recovery is not None else nullcontext()), _locked(root):
                value = _registry(root)
                exited = _independent_logins(root, value)
                ident, row = _lookup(value, scope, request_hash, exited=exited)
                if recovery is not None:
                    original = value["records"].get(recovery.ident)
                    if not original or original["scope"] != scope:
                        raise InteractionError("LOGIN_RECOVERY_UNVERIFIED")
                    audit = exited.get(recovery.ident)
                    if audit:
                        if request_hash != audit["request_hash"] or ident != audit["successor"]:
                            raise InteractionError("LOGIN_RECOVERY_ALREADY_BOUND")
                        return _public(ident, row, reused=True)
                    if (request_hash in value["requests"] or ident != recovery.ident
                            or any(k != ident and k not in exited and r["scope"] == scope and _active(r)
                                   for k, r in value["records"].items())):
                        raise InteractionError("LOGIN_RECOVERY_CONFLICT")
                    # Explicit recovery is a new blank form. Only proof of a
                    # dead local form can authorize a reservation, never age alone.
                    observation = recovery.observe(root, target, row, controller)
                elif row:
                    requested_id = ident
                    changed = _refresh(root, ident, row)
                    if request_hash and request_hash not in value["requests"]:
                        if len(value["requests"]) >= MAX_REQUESTS:
                            raise InteractionError("INTERACTION_HISTORY_LIMIT")
                        value["requests"][request_hash] = ident
                        changed = True
                    if changed:
                        _save(root, value)
                    result = _public(ident, row, reused=True)
                    break
                if _plugin() == "owner-ops" and any(_active(item) and _scope(item["target"]) == _scope(target)
                        and item["device"] != device for item in value["records"].values()):
                    raise InteractionError("OTHER_DEVICE_INTERACTION_ACTIVE")
                if verified:
                    if len(value["records"]) >= MAX_RECORDS or len(value["requests"]) >= MAX_REQUESTS:
                        raise InteractionError("INTERACTION_HISTORY_LIMIT")
                    ident = uuid.uuid4().hex
                    if ident in value["records"] or _result_path(root, ident).exists() or (root / (".bytecode-" + ident)).exists():
                        raise InteractionError("INTERACTION_ID_COLLISION")
                    row = {"target": str(target), "scope": scope, "created": time.time(), "updated": time.time(),
                           "state": "starting", "phase": "pending", "window_opened": False,
                           "worker_pid": 0, "worker_start": 0, "error_code": "", "ticket_outcome": "", "check_state_access": False,
                           "device": device}
                    if recovery is not None:
                        # Persist audit first. The binding takes effect only at
                        # the atomic registry save, always before spawning.
                        path = root / (recovery.ident + ".independent.json")
                        audit = {"interaction_id": recovery.ident, "record_digest": _receipt_digest(original),
                                 "receipt_digest": _receipt_digest(recovery.snapshot[1]),
                                 "successor": ident, "request_hash": request_hash, "window_exited": True,
                                 "provider_outcome": "unknown", "store_observation": observation}
                        if path.exists():
                            prior = _read(path)
                            if prior != {**audit, "successor": prior["successor"]}:
                                raise InteractionError("LOGIN_RECOVERY_CONFLICT")
                            ident = prior["successor"]
                            if ident in value["records"] or _result_path(root, ident).exists() or (root / (".bytecode-" + ident)).exists():
                                raise InteractionError("LOGIN_RECOVERY_CONFLICT")
                        else:
                            _atomic(path, audit, exclusive=True)
                    value["records"][ident] = row
                    if request_hash:
                        value["requests"][request_hash] = ident
                    _save(root, value)
                    requested_id = ident
                    try:
                        process = subprocess.Popen(_worker_args(root, ident), stdin=subprocess.DEVNULL,
                                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=False,
                                                   cwd=str(ROOT), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    except OSError:
                        row.update(state="failed", phase="finished", error_code="WORKER_START_FAILED")
                    else:
                        _, start = _process(process.pid)
                        row.update(worker_pid=process.pid, worker_start=start)
                        # Reap only our hidden worker. A CLI caller can exit while
                        # it continues owning the controller session and GUI.
                        threading.Thread(target=process.wait, daemon=True).start()
                    _save(root, value)
                    result = _public(ident, row)
                    break
            # Controller validation hashes the entire package. Keep it outside
            # the registry lock, then recheck the request before reserving.
            controller = verify_controller(root.parent.parent)
            if recovery is not None:
                recovery.verify(root, controller)
            verified = True
        deadline = time.monotonic() + wait_seconds
        while result["state"] == "starting" and time.monotonic() < deadline:
            time.sleep(.15)
            with _locked(root):
                value = _registry(root)
                row = value["records"][ident]
                if _refresh(root, ident, row):
                    _save(root, value)
                result = _public(ident, row, reused=result["reused"])
        return result
    except InteractionError as error:
        code = str(error)
    except (OSError, ValueError, TypeError, AttributeError):
        code = "INTERACTION_STATE_UNAVAILABLE"
    if code == "INTERACTION_STATE_BUSY":
        return _busy(root, scope, request_hash, requested_id)
    if requested_id is not None:
        return {**_required(code, target, device), "state": "unknown", "interaction_id": requested_id, "window_requested": True}
    return _required(code, target, device)


def status(request_id=None, *, interaction_id=None, home=None, credential_file=None, device=None, toolbox_home=None):
    target = None
    try:
        target, _ = _target(home, credential_file, device)
        scope = _scope(target, device)
        request_hash = _request_hash(scope, request_id)
        root = _root(toolbox_home)
        if not root.is_dir():
            return _required("NO_INTERACTION", target, device)
        with _locked(root):
            value = _registry(root)
            if interaction_id is not None:
                if request_id is not None or not isinstance(interaction_id, str) or not ID.fullmatch(interaction_id):
                    raise InteractionError("INVALID_INTERACTION_ID")
                ident, row = interaction_id, value["records"].get(interaction_id)
                if row and row["scope"] != scope:
                    row = None
            else:
                ident, row = _lookup(value, scope, request_hash)
            if not row and request_id is None and interaction_id is None:
                candidates = [(i, r) for i, r in value["records"].items() if r["scope"] == scope]
                if candidates:
                    ident, row = max(candidates, key=lambda item: item[1]["created"])
            if not row:
                return _required("NO_INTERACTION", target, device)
            if _refresh(root, ident, row):
                _save(root, value)
            return _public(ident, row, reused=True)
    except InteractionError as error:
        if str(error) == "INTERACTION_STATE_BUSY":
            return _busy(root, scope, request_hash, interaction_id)
        return _required(str(error), target, device)
    except (OSError, ValueError, TypeError, AttributeError):
        return _required("INTERACTION_STATE_UNAVAILABLE", target, device)


def _replace_row(root, ident, **changes):
    with _locked(root):
        value = _registry(root)
        row = value["records"][ident]
        if row["phase"] == "finished":
            raise InteractionError("INTERACTION_ALREADY_FINISHED")
        row.update(**changes, updated=time.time())
        _save(root, value)


def _engine(cache):
    if any(name == "cowork" or name.startswith("cowork.") for name in sys.modules):
        raise InteractionError("CONTROLLER_MODULE_ALREADY_LOADED")
    sys.path.insert(0, str(cache))
    spec = importlib.util.spec_from_file_location("_verified_cowork_entry", cache / "main.py")
    if spec is None or spec.loader is None:
        raise InteractionError("CONTROLLER_ENTRY_UNSUPPORTED")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Engine()


def _interference(result):
    observation = result.get("interaction", {})
    return observation.get("possible_interference") is not False or observation.get("desktop_changed") is not False


def _window(engine, cap, pid, started):
    if _process(pid, started)[0] != "alive":
        return None
    observed = engine.list_windows(**cap)
    if observed.get("mode") != "shared" or _interference(observed):
        raise InteractionError("WINDOW_OBSERVATION_UNKNOWN")
    matches = [item for item in observed.get("windows", []) if item.get("pid") == pid
               and isinstance(item.get("class"), str) and re.fullmatch(r"CoWorkTkHost_\d+", item["class"])]
    if _process(pid, started)[0] != "alive":
        return None
    if len(matches) > 1:
        raise InteractionError("WINDOW_IDENTITY_AMBIGUOUS")
    if matches and (matches[0].get("taskbar_eligible") is not True or matches[0].get("topmost") is not False
                    or not isinstance(matches[0].get("identity"), str) or not matches[0]["identity"]):
        raise InteractionError("WINDOW_PRESENTATION_UNVERIFIED")
    return matches[0] if matches else None


def _gui_args(root, ident, cache, target, device=None):
    if _plugin() in {"antigravity-bridge", "git-publisher", "owner-ops"}:
        _, options = _target(home=target, device=device)
    else:
        _, options = _target(credential_file=target)
    presentation = ["--user-foreground"] if _plugin() == "git-publisher" else []
    return ["-B", "-E", "-I", "-S", "-X", "pycache_prefix=" + str(root / (".bytecode-" + ident)),
            str(_file(ROOT / "background_ui.py")), "--cowork-root", str(cache), *options,
            "--interaction-result", str(_result_path(root, ident)), "--interaction-id", ident, *presentation]


def _receipt_state(result):
    state = "window_opened" if result["state"] == "shown" else result["state"]
    code = result.get("error_code", "")
    # A credential-store commit may have run even though the UI returned a
    # failure. Preserve the original receipt and prohibit automatic replay.
    return ("unknown" if code == "COMMIT_OUTCOME_UNKNOWN" else state), code


def _wait_for_exit(root, ident, pid, started, *, verified, code):
    """Hold the original lease until exit. Never infer an account from the UI."""
    while True:
        status = _process(pid, started)[0]
        if status != "alive":
            break
        time.sleep(2)
    if status == "gone" and verified and code != "COMMIT_OUTCOME_UNKNOWN":
        try:
            # Re-read only the durable, validated receipt for this exact
            # interaction. A previously shown form or a cached result is insufficient.
            result = _ui_result(root, ident)
            if result and result["state"] in {"completed", "cancelled", "failed"}:
                return _receipt_state(result)
        except (OSError, ValueError, TypeError, AttributeError):
            pass  # Unreadable or invalid terminal evidence remains unknown.
    return "unknown", code


def _monitor(root, ident, engine, cap, pid, started):
    """Read the native window and UI receipt. Never control or close the GUI."""
    lease = None
    identity = None
    checked = renewed = 0.0
    mapped = False
    claiming = False
    user_foreground = _plugin() == "git-publisher"
    deadline = time.monotonic() + UI_TIMEOUT
    previous = None
    try:
        while True:
            result = _ui_result(root, ident)
            if _process(pid, started)[0] == "gone":
                result = _ui_result(root, ident) or result
                if result and result["state"] in {"completed", "cancelled", "failed"} and mapped:
                    return _receipt_state(result)
                if result and result["state"] in {"cancelled", "failed"}:
                    return _receipt_state(result)
                return "unknown", "UI_EXIT_OUTCOME_UNKNOWN"
            now = time.monotonic()
            foreground = result.get("foreground_verified") if result else None
            presenting = user_foreground and mapped and foreground is None and (not result or result["state"] == "shown")
            if not mapped or (not presenting and now - checked >= (5 if result and result["state"] != "shown" else 15)):
                window = _window(engine, cap, pid, started)
                checked = now
                if window:
                    if identity and window["identity"] != identity:
                        raise InteractionError("WINDOW_IDENTITY_CHANGED")
                    if not lease or now - renewed > 300:
                        claiming = True
                        claimed = engine.claim_window(**cap, window_ref=window["window_ref"])
                        candidate = claimed.get("window_lease")
                        if isinstance(candidate, str) and candidate:
                            lease = candidate  # Release even if the next check fails.
                        if claimed.get("window", {}).get("identity") != window["identity"] or not isinstance(candidate, str) or not candidate:
                            raise InteractionError("WINDOW_LEASE_UNVERIFIED")
                        renewed = now
                        claiming = False
                    if user_foreground and not mapped:
                        # launch_app has finished lowering this window and the
                        # controller has verified and leased the exact identity.
                        _replace_row(root, ident, phase="monitoring")
                    identity, mapped = window["identity"], True
                elif mapped:
                    result = _ui_result(root, ident) or result
                    if result and result["state"] in {"completed", "cancelled", "failed"}:
                        return _receipt_state(result)
                    return "unknown", "WINDOW_CLOSED_WITHOUT_RECEIPT"
            if mapped and result and (not user_foreground or result["state"] != "shown" or foreground is not None):
                state, code = _receipt_state(result)
                observation = state, code, foreground
                if previous != observation:
                    presentation = {} if foreground is None else {"foreground_verified": foreground}
                    _replace_row(root, ident, phase="monitoring", state=state, window_opened=True, error_code=code,
                                 **presentation)
                    previous = observation
            elif now >= deadline:
                _replace_row(root, ident, phase="monitoring", state="unknown", window_opened=mapped, error_code="WINDOW_OR_RECEIPT_UNVERIFIED")
                return _wait_for_exit(root, ident, pid, started, verified=mapped,
                                      code="WINDOW_OR_RECEIPT_UNVERIFIED")
            time.sleep(.4 if not mapped else 2)
    except Exception as error:
        code = "COMMIT_OUTCOME_UNKNOWN" if _commit_outcome_unknown(root, ident) else "WINDOW_OBSERVATION_UNKNOWN"
        # Never promote rejected identity, interference, desktop, lease, or
        # receipt evidence. A transient read failure can be reconciled only
        # for a previously verified and leased native window after UI exit.
        verified = bool(mapped and identity and lease and not claiming and
                        (isinstance(error, OSError) or
                         (isinstance(error, InteractionError) and str(error) == "INTERACTION_STATE_BUSY")))
        try:
            _replace_row(root, ident, phase="monitoring", state="unknown", window_opened=False, error_code=code)
        except (OSError, InteractionError):
            # A busy status writer must not strand a still-running form by
            # releasing the lease early. Finalization rechecks the original row.
            pass
        return _wait_for_exit(root, ident, pid, started, verified=verified, code=code)
    finally:
        if lease:
            try:
                engine.release_window(**cap, window_lease=lease)
            except Exception:
                pass  # close_session reports a surviving lease without killing the UI.


def _hold_unknown(root, ident, detail):
    """An ambiguous receipt is never replayed; preserve the session if PID is known."""
    pid, started = detail.get("pid"), detail.get("process_start")
    _replace_row(root, ident, phase="monitoring", state="unknown", window_opened=False,
                 error_code="WINDOW_LAUNCH_OUTCOME_UNKNOWN")
    if type(pid) is int and pid > 0 and type(started) is int and started > 0:
        while _process(pid, started)[0] == "alive":
            time.sleep(2)


def _run_worker(toolbox_home, ident):
    root = _root(toolbox_home)
    path = _result_path(root, ident)
    with _locked(root):
        value = _registry(root)
        row = value["records"].get(ident)
        if not row or row["phase"] != "pending" or path.exists():
            return
        if row["worker_pid"] not in (0, os.getpid()):
            return
        _, started = _process(os.getpid())
        if not started:
            return
        target = _path(row["target"])
        device = row["device"]
        if _scope(target, device) != row["scope"]:
            return
        row.update(phase="preparing", worker_pid=os.getpid(), worker_start=started, updated=time.time())
        _save(root, value)
    engine = None
    cap = None
    state, code = "failed", "CONTROLLER_STARTUP_FAILED"
    ticket_outcome, check_state_access = "", False
    phase = "verification"
    try:
        cache = verify_controller(toolbox_home)
        engine = _engine(cache)
        health = engine.health()
        if (health.get("plugin") != CONTROLLER or health.get("version") != cache.name
                or health.get("windows") is not True or health.get("powershell_available") is not True):
            raise InteractionError("CONTROLLER_HEALTH_UNAVAILABLE")
        phase = "ticket"
        ticket = engine.prepare_session()
        if not isinstance(ticket.get("session_ticket"), str) or not ticket["session_ticket"]:
            state, code = "unknown", "SESSION_TICKET_OUTCOME_UNKNOWN"
            ticket_outcome = "unknown"
            return
        phase = "session"
        session = engine.new_session(session_ticket=ticket["session_ticket"], request_id=ident + "-session",
                                     mode="shared", label=_plugin() + " login")
        if not all(isinstance(session.get(k), str) and session[k] for k in ("session_id", "session_key")):
            state, code = "unknown", "SESSION_CREATION_OUTCOME_UNKNOWN"
            return
        cap = {key: session[key] for key in ("session_id", "session_key")}
        if session.get("mode") != "shared":
            state, code = "failed", "CONTROLLER_MODE_UNVERIFIED"
            return
        phase = "verification"
        # Recheck the cache before it is also imported by the cooperative UI.
        if verify_controller(toolbox_home) != cache or path.exists() or _path(root / (".bytecode-" + ident)).exists():
            raise InteractionError("CONTROLLER_CONTENT_CHANGED")
        args = _gui_args(root, ident, cache, target, device)
        _replace_row(root, ident, phase="launching")
        phase = "launch"
        receipt = engine.launch_app(**cap, request_id=ident + "-launch", executable=str(_path(sys.executable)),
                                    arguments=args, working_directory=str(ROOT), independent_instance=True)
        if receipt.get("state") == "rejected":
            state, code = "failed", "WINDOW_LAUNCH_REJECTED"
            return
        detail = receipt.get("result", {})
        if receipt.get("state") != "completed":
            state, code = "unknown", "WINDOW_LAUNCH_OUTCOME_UNKNOWN"
            _hold_unknown(root, ident, detail)
            return
        pid, started = detail.get("pid"), detail.get("process_start")
        if (_interference(detail) or detail.get("started") is not True or type(pid) is not int or pid <= 0
                or type(started) is not int or not started):
            state, code = "unknown", "WINDOW_LAUNCH_OUTCOME_UNKNOWN"
            _hold_unknown(root, ident, detail)
            return
        phase = "monitor"
        state, code = _monitor(root, ident, engine, cap, pid, started)
    except Exception as error:
        if phase == "ticket":
            diagnostic = getattr(error, "diagnostic", None)
            outcome = diagnostic.get("ticket_outcome") if isinstance(diagnostic, dict) else None
            ticket_outcome = outcome if outcome in {"not_created", "created"} else "unknown"
            check_state_access = isinstance(diagnostic, dict) and diagnostic.get("check_state_access") is True
            state = "failed" if outcome == "not_created" else "unknown"
            code = {"not_created": "SESSION_TICKET_NOT_CREATED", "created": "SESSION_TICKET_CREATED_WITHOUT_RECEIPT"}.get(outcome, "SESSION_TICKET_OUTCOME_UNKNOWN")
        elif phase in {"session", "launch", "monitor"}:
            state, code = "unknown", "CONTROLLER_OUTCOME_UNKNOWN"
        else:
            state = "failed"
            code = str(error) if isinstance(error, InteractionError) and str(error) in ERROR_CODES else "CONTROLLER_STARTUP_FAILED"
    finally:
        if cap and engine:
            try:
                engine.close_session(**cap)
            except Exception:
                if not code:
                    code = "CONTROLLER_SESSION_CLEANUP_FAILED"
        if engine:
            try:
                engine.shutdown()
            except Exception:
                if not code:
                    code = "CONTROLLER_SESSION_CLEANUP_FAILED"
        if phase in {"launch", "monitor"} and _commit_outcome_unknown(root, ident):
            state, code = "unknown", "COMMIT_OUTCOME_UNKNOWN"
        try:
            _replace_row(root, ident, phase="finished", state=state, window_opened=False, error_code=code,
                         ticket_outcome=ticket_outcome, check_state_access=check_state_access)
        except InteractionError:
            pass  # A stale/aborted worker must not resurrect its finished record.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--open", action="store_true")
    mode.add_argument("--status", action="store_true")
    mode.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--request-stdin", action="store_true")
    source.add_argument("--request", type=Path)
    parser.add_argument("--toolbox-home", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--interaction-id", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        if args.request_stdin or args.request or not args.toolbox_home or not args.interaction_id:
            parser.error("Invalid worker arguments")
        _run_worker(args.toolbox_home, args.interaction_id)
        return
    try:
        if args.toolbox_home or args.interaction_id or not (args.request_stdin or args.request):
            raise InteractionError("INVALID_LOGIN_ARGUMENTS")
        if args.request_stdin:
            raw = sys.stdin.buffer.read(32769)
        else:
            with _file(args.request).open("rb") as stream:
                raw = stream.read(32769)
        if len(raw) > 32768:
            raise InteractionError("INTERACTION_REQUEST_TOO_LARGE")
        request = json.loads(raw.decode("utf-8"))
        accepted = {"request_id", "home", "credential_file", "toolbox_home", "device"}
        if args.open:
            accepted.update({"purpose", "wait_seconds"})
        else:
            accepted.add("interaction_id")
        if not isinstance(request, dict) or set(request) - accepted:
            raise InteractionError("INVALID_LOGIN_ARGUMENTS")
        result = (launch if args.open else status)(**request)
    except InteractionError as error:
        result = _required(str(error))
    except (OSError, ValueError, TypeError):
        result = _required("INVALID_LOGIN_ARGUMENTS")
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
