"""Bounded, verified native login onboarding; never an alternate installer."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

from .catalog import validate_market_source
from .storage import ToolboxError, tree_digest

SUPPORTED = {"antigravity-bridge", "plugin-importer", "git-publisher", "owner-ops", "colab-compute"}


def native_root(manager, plugin_id):
    if plugin_id not in SUPPORTED:
        raise ToolboxError("This plugin has no supported native login interaction")
    prepared = manager.state()["plugins"].get(plugin_id)
    if not prepared or not prepared.get("native_registered"):
        raise ToolboxError("Complete verified native registration before opening login")
    source = validate_market_source(prepared.get("marketplace_source"))
    value = manager._verified_native_install(plugin_id, prepared, source)
    if not value:
        raise ToolboxError("The installed login package identity could not be verified")
    root = Path(value).absolute()
    for path in (root, *root.parents):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ToolboxError("Linked login package paths are not supported")
    if tree_digest(root) != prepared["source_sha256"]:
        raise ToolboxError("The installed login package changed")
    return root, prepared


def onboarding(manager, plugin_id, request_id=None, device=None):
    """A requested login can open a safe window; a prepared source cannot."""
    root, prepared = native_root(manager, plugin_id)
    if not (root / "interaction_launcher.py").is_file():
        return {"state": "interaction_unsupported", "window_opened": False,
                "plugin": plugin_id, "error_code": "LOGIN_ENTRY_UNAVAILABLE",
                "notice": "This installed version has no verified one-click login entry; no window was opened."}
    environment = dict(os.environ, TOOLBOX_HOME=str(manager.home))
    if device is not None and plugin_id != "owner-ops":
        raise ToolboxError("A device target is only supported by the operations login")
    if plugin_id in {"antigravity-bridge", "git-publisher"}:
        command = [sys.executable, "-X", "utf8", "-B", str(root / "main.py"), "--request-stdin"]
        name = "setup" if plugin_id == "antigravity-bridge" else "login"
        payload = json.dumps({"name": name, "arguments": {"request_id": request_id} if request_id else {}}).encode("utf-8")
    else:
        command = [sys.executable, "-X", "utf8", "-B", str(root / "main.py"), "login"]
        if request_id:
            command += ["--request-id", request_id]
        payload = None
        if device is not None:
            import re
            if not isinstance(device, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,63}',device):
                raise ToolboxError("Use the actual inventory device ID")
            command += ["--device",device]
    try:
        result = subprocess.run(command, input=payload, cwd=root, env=environment,
                                capture_output=True, timeout=45,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return {"state": "unknown", "window_opened": False, "plugin": plugin_id,
                "request_id": request_id, "error_code": "LOGIN_RESPONSE_TIMEOUT",
                "notice": "The login request was not repeated; inspect its existing interaction status."}
    except OSError:
        return {"state": "failed", "window_opened": False, "plugin": plugin_id,
                "error_code": "LOGIN_PROCESS_UNAVAILABLE"}
    try:
        value = json.loads(result.stdout)
        if isinstance(value, dict) and isinstance(value.get("result"), dict):
            value = value["result"]
        if not isinstance(value, dict):
            raise ValueError("Invalid result")
    except (ValueError, UnicodeError):
        return {"state": "unknown", "window_opened": False, "plugin": plugin_id,
                "request_id": request_id, "error_code": "LOGIN_RESPONSE_INVALID"}
    # Deliberately do not replay stderr, provider exceptions, tokens or raw auth.
    allowed = {"state", "window_opened", "window_requested", "interaction_id", "error_code",
               "signed_in", "configured", "reused", "cli_available", "device"}
    response = {key: value[key] for key in allowed if key in value}
    response.update(plugin=plugin_id, request_id=request_id)
    if result.returncode:
        response.update(state="failed", window_opened=False, error_code="LOGIN_REQUEST_FAILED")
    elif not isinstance(response.get("window_opened"), bool) or not isinstance(response.get("state"), str):
        response.update(state="unknown", window_opened=False, error_code="LOGIN_RESPONSE_INCOMPLETE")
    return response
