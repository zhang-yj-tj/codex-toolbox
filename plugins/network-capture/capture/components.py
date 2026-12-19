"""Read-only discovery and explicitly requested local component checks."""

import json
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
from .windows import PLUGIN_ROOT, console_python
from . import dependencies

HELPER = PLUGIN_ROOT / "capture" / "backend.py"
MAX_INTERFACES = 16
WIRESHARK_URL = dependencies.WIRESHARK_URL
NPCAP_URL = dependencies.NPCAP_URL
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
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        output.write(json.dumps(value, ensure_ascii=False).encode("utf-8"))
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def valid_directory(directory):
    return (
        directory is not None and directory.is_absolute() and
        (directory / "dumpcap.exe").is_file() and (directory / "tshark.exe").is_file()
    )


def find_wireshark(home):
    candidates = []
    value = _read(home / "gui-settings.json").get("wireshark_dir")
    if isinstance(value, str):
        selected = Path(value)
        if selected.is_absolute() and selected.is_dir():
            candidates.append((selected, "user_selected"))
    registered = dependencies.registry_values(dependencies.UNINSTALL + r"\Wireshark", ("InstallLocation",))
    if registered and isinstance(registered.get("InstallLocation"), str):
        directory = Path(registered["InstallLocation"])
        if directory.is_absolute():
            candidates.append((directory, "windows_registry"))
    app = dependencies.registry_values(r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\Wireshark.exe", ("",))
    if app and isinstance(app.get(""), str):
        executable = Path(app[""].strip('"'))
        if executable.is_absolute():
            candidates.append((executable.parent, "windows_registry"))
    for name in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        root = os.environ.get(name)
        if root:
            candidate = Path(root) / "Wireshark"
            if candidate.is_dir():
                candidates.append((candidate, "program_files"))
    for directory, origin in candidates:
        if valid_directory(directory):
            return directory, origin
    return candidates[0] if candidates else (None, "not_found")


def wireshark_dir(home):
    return find_wireshark(home)[0]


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
        "fingerprint": snapshot.get("fingerprint") if isinstance(snapshot.get("fingerprint"), str) else None,
        "boot": snapshot.get("boot") if isinstance(snapshot.get("boot"), str) else None,
    }


def component_status(home):
    directory, origin = find_wireshark(home)
    report = dependencies.inspect(home, directory, origin)
    wireshark = report["dependencies"]["wireshark"]
    npc = report["dependencies"]["npcap"]
    snapshot = last_interfaces(home)
    fingerprint = _fingerprint(directory, report)
    ready = bool(HELPER.is_file() and report["dependencies_ready"] and snapshot["ok"] and snapshot["interfaces"]
                 and fingerprint and snapshot["fingerprint"] == fingerprint and dependencies.same_boot(snapshot["boot"], report.get("boot")))
    if ready:
        report["next_action"] = "READY"
    if not HELPER.is_file():
        report["next_action"] = "BACKEND_MISSING"
        report["dependencies_ready"] = False
    return {
        "backend_present": HELPER.is_file(),
        "wireshark_dir": str(directory) if directory else None,
        "dumpcap_present": wireshark["dumpcap_present"], "tshark_present": wireshark["tshark_present"],
        "driver_running": npc["driver_running"], "ready": ready,
        "last_detection": snapshot, "fingerprint": fingerprint, **report,
    }


def _fingerprint(directory, report):
    if not report["dependencies_ready"] or not directory:
        return None
    try:
        files = [(name, (directory / name).stat().st_size, (directory / name).stat().st_mtime_ns)
                 for name in ("dumpcap.exe", "tshark.exe")]
    except OSError:
        return None
    fields = [str(directory), files, report["dependencies"]["npcap"]["version"],
              report["dependencies"]["npcap"]["admin_only"], report["dependencies"]["vc_runtime"]["version"]]
    return hashlib.sha256(json.dumps(fields, ensure_ascii=True).encode()).hexdigest()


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
    status = component_status(home)
    directory = Path(status["wireshark_dir"]) if status["wireshark_dir"] else None
    if not status["dependencies_ready"]:
        snapshot = {"ok": False, "code": status["next_action"], "interfaces": []}
    else:
        probe = _query(directory, "--probe")
        snapshot = _query(directory, "--interfaces") if probe.get("ok") else probe
        # Component changes during detection invalidate the result.
        if component_status(home)["fingerprint"] != status["fingerprint"]:
            snapshot = {"ok": False, "code": "DETECTION_REQUIRED", "interfaces": []}
    snapshot["snapshot_ns"] = time.time_ns()
    # Persist only the known response keys, excluding installer output/stderr.
    safe = {
        "ok": snapshot.get("ok") is True,
        "code": str(snapshot.get("code", "COMPONENT_QUERY_FAILED"))[:64],
        "interfaces": snapshot.get("interfaces", []) if isinstance(snapshot.get("interfaces"), list) else [],
        "snapshot_ns": snapshot["snapshot_ns"], "fingerprint": status["fingerprint"], "boot": status.get("boot"),
    }
    _write(home / "interfaces.json", safe)
    return last_interfaces(home)
