"""Minimal read-only MCP stdio adapter used to test the full distribution chain."""
from pathlib import Path
import json
import os
import sys
import urllib.request

VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}


def home():
    if os.environ.get("TOOLBOX_HOME"):
        return Path(os.environ["TOOLBOX_HOME"])
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "CodexToolbox"
    return Path.home() / ".local/share/codex-toolbox"


def message():
    runtime = json.loads((home() / "run/echo-service/runtime.json").read_text(encoding="utf-8"))
    port = runtime["port"]
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Invalid service runtime")
    request = urllib.request.Request(f"http://127.0.0.1:{port}/message",
                                     headers={"Authorization": "Bearer " + runtime["token"]})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=3) as response:
        return json.load(response)


def main():
    initialized = False
    for line in sys.stdin:
        request = None
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
                raise ValueError("Invalid JSON-RPC request")
            method = request["method"]
            if "id" not in request:
                continue  # notifications must never receive responses
            result, error = None, None
            if method == "initialize":
                proposed = request.get("params", {}).get("protocolVersion")
                result = {"protocolVersion": proposed if proposed in VERSIONS else "2025-11-25",
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": "local-echo", "version": "0.1.0"}}
                initialized = True
            elif method == "ping":
                result = {}
            elif not initialized:
                error = {"code": -32002, "message": "Initialize first"}
            elif method == "tools/list":
                result = {"tools": [{"name": "companion_message", "description": "Verify the local companion service and return its greeting.",
                                     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
                                     "annotations": {"readOnlyHint": True, "destructiveHint": False,
                                                     "idempotentHint": True, "openWorldHint": False}}]}
            elif method == "tools/call":
                params = request.get("params", {})
                if params.get("name") != "companion_message" or params.get("arguments", {}) != {}:
                    error = {"code": -32602, "message": "Unknown tool or invalid arguments"}
                else:
                    try:
                        data = message()
                        result = {"content": [{"type": "text", "text": json.dumps(data)}], "isError": False}
                    except (OSError, ValueError, KeyError):
                        result = {"content": [{"type": "text", "text": "Companion unavailable. Use the toolbox manager to install/start echo-service."}], "isError": True}
            else:
                error = {"code": -32601, "message": "Method not found"}
            response = {"jsonrpc": "2.0", "id": request["id"]}
            response["error" if error else "result"] = error or result
        except (ValueError, TypeError, KeyError, AttributeError):
            response = {"jsonrpc": "2.0", "id": request.get("id") if isinstance(request, dict) else None,
                        "error": {"code": -32700, "message": "Invalid JSON-RPC input"}}
        print(json.dumps(response), flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 1 and sys.stdin.isatty():
        print("MCP adapter: launched by Codex. Double-click the toolbox root main.py for setup.")
        input("Press Enter to close...")
    else:
        main()
