"""Read-only discovery and explicitly requested local component checks."""

import json
import os
from pathlib import Path
import re
import subprocess
from .windows import PLUGIN_ROOT, console_python

HELPER = PLUGIN_ROOT / "capture" / "backend.py"
MAX_INTERFACES = 16
WIRESHARK_URL = "https://www.wireshark.org/download.html"
NPCAP_URL = "https://npcap.com/#download"
_INTERFACE = re.compile(
    r"\\Device\\NPF_(?:\{[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\}|Loopback)\Z",
    re.IGNORECASE,
)


def _read(path):
    try:
        raw = path.read_bytes()
        if len(raw) <= 100000:
            value = json.loads(raw)
            if isinstance(value, dict):
                return value
    except (OSError, ValueError, UnicodeError):
        pass
    return {}


def _write(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def valid_directory(directory):
    return (
        directory is not None and directory.is_absolute() and
        (directory / "dumpcap.exe").is_file() and (directory / "tshark.exe").is_file()
    )


def wireshark_dir(home):
    value = _read(home / "gui-settings.json").get("wireshark_dir")
    if isinstance(value, str):
        selected = Path(value)
        if selected.is_absolute():
            return selected
    for name in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        root = os.environ.get(name)
        if root:
            candidate = Path(root) / "Wireshark"
            if valid_directory(candidate):
                return candidate
    return None


def save_directory(home, directory):
    if not valid_directory(directory):
        raise ValueError("WIRESHARK_TOOLS_MISSING")
    _write(home / "gui-settings.json", {"wireshark_dir": str(directory.resolve())})
    _write(home / "interfaces.json", {"ok": False, "code": "DETECTION_REQUIRED", "interfaces": []})


def last_interfaces(home):
    snapshot = _read(home / "interfaces.json")
    interfaces = []
    candidates = snapshot.get("interfaces", [])
    for item in candidates if isinstance(candidates, list) else []:
        if not isinstance(item, dict):
            continue
        key = item.get("id")
        name = item.get("name")
        if isinstance(key, str) and _INTERFACE.fullmatch(key):
            name = name if isinstance(name, str) and len(name) <= 256 and name.isprintable() else key
            interfaces.append({"id": key, "name": name})
    result = snapshot.get("code")
    snapshot_ns = snapshot.get("snapshot_ns")
    return {
        "ok": snapshot.get("ok") is True, "code": result if isinstance(result, str) else "DETECTION_REQUIRED",
        "interfaces": interfaces, "snapshot_ns": snapshot_ns if type(snapshot_ns) is int and snapshot_ns > 0 else None,
    }


def component_status(home):
    directory = wireshark_dir(home)
    files_present = valid_directory(directory)
    return {
        "backend_present": HELPER.is_file(),
        "wireshark_dir": str(directory) if directory else None,
        "dumpcap_present": directory is not None and (directory / "dumpcap.exe").is_file(),
        "tshark_present": directory is not None and (directory / "tshark.exe").is_file(),
        "driver_running": None,
        "ready": bool(files_present and HELPER.is_file()),
        "last_detection": last_interfaces(home),
    }


def _query(directory, command):
    try:
        result = subprocess.run(
            [console_python(), "-B", str(HELPER), command, str(directory)],
            cwd=str(HELPER.parent), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=25,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if len(result.stdout) > 100000:
            raise ValueError
        reply = json.loads(result.stdout)
        if isinstance(reply, dict):
            return reply
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return {"ok": False, "code": "COMPONENT_QUERY_FAILED"}


def detect(home):
    import time
    directory = wireshark_dir(home)
    if not valid_directory(directory):
        snapshot = {"ok": False, "code": "WIRESHARK_TOOLS_MISSING", "interfaces": []}
    else:
        probe = _query(directory, "--probe")
        snapshot = _query(directory, "--interfaces") if probe.get("ok") else probe
    snapshot["snapshot_ns"] = time.time_ns()
    # Persist only the known response keys, excluding installer output/stderr.
    safe = {
        "ok": snapshot.get("ok") is True,
        "code": str(snapshot.get("code", "COMPONENT_QUERY_FAILED"))[:64],
        "interfaces": snapshot.get("interfaces", []) if isinstance(snapshot.get("interfaces"), list) else [],
        "snapshot_ns": snapshot["snapshot_ns"],
    }
    _write(home / "interfaces.json", safe)
    return last_interfaces(home)
