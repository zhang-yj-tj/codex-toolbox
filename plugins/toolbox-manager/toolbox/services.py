"""User-level companion processes. Never kill a PID from a stale receipt."""
from pathlib import Path
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

from .storage import ToolboxError, identifier, inside, read_json

_children = {}


def wait_for_exit(home, service_id, runtime):
    child = _children.get((str(home), service_id))
    if child is not None:
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired as exc:
            raise ToolboxError("Service closed its port but did not exit") from exc
        return
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x00100000, False, int(runtime["pid"]))
        if handle:
            try:
                if kernel.WaitForSingleObject(handle, 5000) == 258:
                    raise ToolboxError("Service closed its port but did not exit")
            finally:
                kernel.CloseHandle(handle)


def runtime_path(home, service_id):
    return Path(home) / "run" / identifier(service_id) / "runtime.json"


def request(runtime, path, shutdown=False):
    port = runtime.get("port")
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ToolboxError("Invalid service port")
    headers = {"Authorization": "Bearer " + runtime["token"]}
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers,
                                 method="POST" if shutdown else "GET")
    # Do not send localhost credentials through a system proxy.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=2) as response:
        return json.load(response)


def probe(home, service_id):
    path = runtime_path(home, service_id)
    if not path.exists():
        return {"running": False, "reason": "not_started"}
    try:
        runtime = read_json(path)
        health = request(runtime, "/health")
        if health.get("instance") != runtime.get("instance") or health.get("service") != service_id:
            return {"running": False, "reason": "identity_mismatch"}
        return {"running": True, "version": health.get("version"), "port": runtime["port"],
                "instance": health["instance"]}
    except (ToolboxError, OSError, ValueError, KeyError):
        return {"running": False, "reason": "unreachable_or_invalid_receipt"}


def stop(home, service_id):
    status = probe(home, service_id)
    if not status["running"]:
        return {"service": service_id, "changed": False, **status}
    runtime = read_json(runtime_path(home, service_id))
    request(runtime, "/shutdown", shutdown=True)
    for _ in range(60):
        if not probe(home, service_id)["running"]:
            wait_for_exit(home, service_id, runtime)
            return {"service": service_id, "changed": True, "running": False}
        time.sleep(0.05)
    raise ToolboxError("Service did not stop; refusing to kill an unverified process")


def start(home, service_id, installed):
    status = probe(home, service_id)
    if status["running"]:
        if status["version"] != installed["version"]:
            raise ToolboxError("A different service version is running; stop it before switching")
        return {"service": service_id, "changed": False, **status}
    directory = inside(home, installed["artifact"])
    entry = inside(directory, installed["entrypoint"])
    runtime = runtime_path(home, service_id)
    runtime.parent.mkdir(parents=True, exist_ok=True)
    data = Path(home) / "data" / service_id
    data.mkdir(parents=True, exist_ok=True)
    log = Path(home) / "logs" / f"{service_id}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    instance = uuid.uuid4().hex
    command = [sys.executable, "-B", str(entry), "--runtime-file", str(runtime),
               "--data-dir", str(data), "--instance", instance, "--port", "0"]
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    with log.open("ab") as output:
        process = subprocess.Popen(command, cwd=directory, stdin=subprocess.DEVNULL,
                                   stdout=output, stderr=output, **options)
    _children[(str(home), service_id)] = process
    threading.Thread(target=process.wait, daemon=True).start()
    for _ in range(100):
        status = probe(home, service_id)
        if status["running"] and status["instance"] == instance:
            return {"service": service_id, "changed": True, **status}
        if process.poll() is not None:
            break
        time.sleep(0.05)
    if process.poll() is None:
        process.terminate()  # only the child process created in this call
        process.wait(timeout=5)
    raise ToolboxError(f"Service startup failed. Inspect {log}")
