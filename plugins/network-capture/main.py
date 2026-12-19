"""Local network capture UI and the read-only MCP metadata interface."""

import argparse
import json
from pathlib import Path
import os
import sqlite3
import sys

from capture import VERSION
from capture.components import component_status, last_interfaces
from capture.store import ACTIVE, MAX_LIMIT, Store, default_home
from capture.windows import open_ui, ui_process_present, ui_visible


def tools():
    text = {"type": "string", "maxLength": 36}
    cursor = {"type": "integer", "minimum": 0, "maximum": 2**63-1}
    positive = {**cursor, "minimum": 1}
    limit = {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT}

    def tool(name, description, properties=None, required=None, read=True):
        return {
            "name": name,
            "description": description,
            "inputSchema": {
                "type": "object", "properties": properties or {},
                "required": required or [], "additionalProperties": False,
            },
            "annotations": {
                "readOnlyHint": read, "destructiveHint": False,
                "idempotentHint": True, "openWorldHint": False,
            },
        }

    session = {"session_id": text}
    return [
        tool("health", "Inspect Windows, dependency versions, installer status, driver service state and interface readiness without starting a capture, loading a driver or installing software."),
        tool("open_ui", "Open the local operator's network capture window without activating it. The user operates all capture controls. Opening the window does not start capture.", read=False),
        tool("status", "Read current/latest shared capture and independent parser state. Does not start or stop anything."),
        tool("interfaces", "Read the latest interface detection snapshot saved by the UI. It is not a live driver query."),
        tool("list_sessions", "List persisted local capture sessions, newest first.", {"limit": limit, "before": positive}),
        tool("read_packets", "Read committed metadata in a session while capture is running. Pass next_cursor to independently continue reading. No raw payload, HTTP path, query, cookies or authorization values.",
             {**session, "cursor": cursor, "limit": limit}, ["session_id"]),
        tool("packet_detail", "Read typed metadata for one previously returned packet cursor.",
             {**session, "cursor": positive}, ["session_id", "cursor"]),
        tool("summary", "Read live aggregate protocol counts and independent capture/parser counters. Null means unreported.",
             session, ["session_id"]),
        tool("export_manifest", "Read the local PCAPNG file location, size and status. The raw file stays on this computer.",
             session, ["session_id"]),
    ]


def validate(name, arguments):
    definitions = {tool["name"]: tool["inputSchema"] for tool in tools()}
    if name not in definitions or not isinstance(arguments, dict):
        raise ValueError("UNKNOWN_TOOL_OR_ARGUMENTS")
    spec = definitions[name]
    if set(arguments) - set(spec["properties"]) or set(spec["required"]) - set(arguments):
        raise ValueError("MISSING_OR_UNEXPECTED_ARGUMENTS")
    for key, value in arguments.items():
        rules = spec["properties"][key]
        if rules["type"] == "string":
            if not isinstance(value, str) or not value or len(value) > rules["maxLength"]:
                raise ValueError("INVALID_ARGUMENT")
        elif type(value) is not int or not rules["minimum"] <= value <= rules["maximum"]:
            raise ValueError("INVALID_ARGUMENT")


class Api:
    def __init__(self, home):
        self.store = Store(home)

    def health(self):
        return {
            "version": VERSION,
            "windows_supported": os.name == "nt",
            "runtime_path": str(self.store.home),
            "components": component_status(self.store.home),
            "ui_process_present": ui_process_present(self.store.home),
            "window_present": ui_visible(self.store.home),
            "capture_control": "local_user_gui",
            "driver_live_check_performed": os.name == "nt",
        }

    def open_ui(self):
        return open_ui(self.store.home)

    def status(self):
        session = self.store.latest()
        present = ui_process_present(self.store.home)
        state = session["state"] if session else "idle"
        if state in ACTIVE and not present:
            state = "interrupted"
        return {
            "state": state,
            "ui_process_present": present,
            "window_present": ui_visible(self.store.home),
            "session": session,
        }

    def interfaces(self):
        return last_interfaces(self.store.home)

    def dispatch(self, name, arguments):
        validate(name, arguments)
        own_methods = {"health", "open_ui", "status", "interfaces"}
        if name in own_methods:
            return getattr(self, name)(**arguments)
        return getattr(self.store, name)(**arguments)


def _handle(api, request):
    method = request["method"]
    parameters = request.get("params", {})
    if method == "initialize":
        version = parameters.get("protocolVersion", "2025-11-25")
        if version not in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
            version = "2025-11-25"
        return {"result": {
            "protocolVersion": version, "capabilities": {"tools": {}},
            "serverInfo": {"name": "network-capture", "version": VERSION},
        }}
    if method == "ping":
        return {"result": {}}
    if method == "tools/list":
        return {"result": {"tools": tools()}}
    if method == "tools/call":
        try:
            value = api.dispatch(parameters.get("name"), parameters.get("arguments", {}))
            result = {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}]}
        except (ValueError, OSError) as exc:
            result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
        except sqlite3.Error:
            result = {"isError": True, "content": [{"type": "text", "text": "METADATA_READ_FAILED"}]}
        return {"result": result}
    return {"error": {"code": -32601, "message": "Unknown method"}}


def serve(api):
    for line in sys.stdin.buffer:
        ident = None
        try:
            if len(line) > 1000000:
                raise ValueError
            request = json.loads(line)
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
                raise ValueError
            if "id" not in request:
                continue
            ident = request["id"]
            response = _handle(api, request)
        except (ValueError, TypeError, AttributeError):
            response = {"error": {"code": -32600, "message": "Invalid request"}}
        print(json.dumps({"jsonrpc": "2.0", "id": ident, **response}, ensure_ascii=True), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stdio", action="store_true")
    mode.add_argument("--gui", action="store_true")
    mode.add_argument("--request-stdin", action="store_true")
    mode.add_argument("--dependency-status", action="store_true", help="Read local dependency and interface readiness")
    mode.add_argument("--prepare-dependencies", action="store_true", help="Explicitly prepare missing official dependencies")
    parser.add_argument("--wait-for-ui-lock", action="store_true")
    parser.add_argument("--home", type=Path, default=default_home())
    parser.add_argument("--installer-cache", type=Path, help="Optional directory of pinned official installers, used only by --prepare-dependencies")
    args = parser.parse_args()
    home = args.home.resolve()
    if args.stdio:
        serve(Api(home))
    elif args.dependency_status:
        print(json.dumps(component_status(home), ensure_ascii=True))
    elif args.prepare_dependencies:
        from capture.dependencies import prepare
        if ui_process_present(home):
            result = {"code": "USE_LOCAL_PREPARATION_BUTTON", **component_status(home)}
        else:
            result = prepare(home, lambda message: print(message, file=sys.stderr, flush=True), args.installer_cache)
        print(json.dumps(result, ensure_ascii=True))
    elif args.request_stdin:
        raw = sys.stdin.buffer.read(1000001)
        if len(raw) > 1000000:
            raise ValueError("REQUEST_TOO_LARGE")
        request = json.loads(raw)
        data = Api(home).dispatch(request["name"], request.get("arguments", {}))
        print(json.dumps(data, ensure_ascii=True))
    else:
        from capture.gui import run_gui
        run_gui(home, args.wait_for_ui_lock)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, sqlite3.Error) as exc:
        if sys.stderr is not None:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)
