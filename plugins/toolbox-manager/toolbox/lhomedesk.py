"""Recover a missing LHomeDesk binding through the client that owns the chat.

The client supplies its authenticated, bounded request(method, params) and current
thread ID. No new app-server, endpoint discovery, thread impersonation or device call.
"""
import json
from pathlib import Path
import re

from .catalog import validate_market_source
from .manager import MARKET, MARKET_REF
from .storage import ToolboxError, inside, mutation_lock, read_json


SERVER = "lhomedesk-debug"
PLUGIN = f"{SERVER}@{MARKET}"
INIT_CLOSED = "MCP startup failed: handshaking with MCP server failed: connection closed: initialize response"
REPAIRABLE = {"missing", "initialization_closed"}


class LHomeDeskChat:
    """Keep one instance per repair in the owning client, including after timeouts."""

    def __init__(self, manager, request, thread_id):
        if not callable(request) or not isinstance(thread_id, str) or not thread_id.strip() or thread_id != thread_id.strip():
            raise ToolboxError("A current chat and its owning client are required")
        self.manager, self.request, self.thread = manager, request, thread_id
        self.attempted = False

    def _inventory(self, *, current):
        params = {"detail": "full", "serverName": SERVER}
        if current:
            params["threadId"] = self.thread
        result = self.request("mcpServerStatus/list", params)
        rows = result["data"]
        if not isinstance(rows, list) or result.get("nextCursor") is not None or len(rows) > 1:
            raise ToolboxError("Ambiguous server status")
        if not rows:
            return None
        row = rows[0]
        if row.get("name") != SERVER or row.get("pluginId") != PLUGIN:
            raise ToolboxError("Unexpected server identity")
        # A retired entrypoint can close stdio before initialize returns any identity.
        # Only the owning thread may report this failure. Global discovery must be live.
        if (current and row.get("runtimeStatus") == "failed" and row.get("environmentId") == "local"
                and row.get("authStatus") == "unsupported" and row.get("httpOrigin") is None
                and row.get("serverInfo") is None and row.get("tools") == {}
                and row.get("toolsError") in (INIT_CLOSED, INIT_CLOSED + ": connection closed: initialize response")):
            return row
        if (row.get("toolsError")
                or current and row.get("runtimeStatus") != "connected"
                or not current and row.get("runtimeStatus") not in (None, "connected")
                or row.get("authStatus") == "notLoggedIn"
                or row["serverInfo"]["name"] != SERVER or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", row["serverInfo"]["version"])
                or not isinstance(row["tools"], dict) or not {"connect", "list_devices", "health"} <= row["tools"].keys()
                or row["tools"]["health"]["annotations"].get("readOnlyHint") is not True):
            raise ToolboxError("Server identity, connection or tools are incomplete")
        return row

    def _probe(self):
        row = self._inventory(current=True)
        if row is None:
            return {"state": "missing"}
        if row.get("runtimeStatus") == "failed":
            return {"state": "initialization_closed"}
        properties = row["tools"]["health"]["inputSchema"]["properties"]
        context = "check_connection_context" in properties
        result = self.request("mcpServer/tool/call", {
            "threadId": self.thread, "server": SERVER, "tool": "health",
            "arguments": {"check_connection_context": True} if context else {}})
        health = json.loads(result["content"][0]["text"])
        if (result.get("isError") or health.get("plugin") != SERVER
                or health.get("version") != row["serverInfo"]["version"] or health.get("window_opened") is not False):
            raise ToolboxError("Unverified health response")
        report = {"state": "tools_ready", "tools": len(row["tools"]), "version": health["version"]}
        if context:
            value = health["connection_context"]
            report["connection_context"] = {
                "host_thread": value.get("host_thread") is True,
                "form_elicitation": value.get("form_elicitation") is True,
                "activity_verified": value.get("activity") == "verified"}
        return report

    def _verified_source(self):
        """Require both native inventories, the prepared receipt, Git source and actual cache."""
        mgr = self.manager
        if (mgr.home / "transaction.json").exists():
            raise ToolboxError("Pending transaction")
        item = mgr.state()["plugins"][SERVER]
        if item.get("native_registered") is not True or item.get("native_marketplace") != MARKET:
            raise ToolboxError("Native registration not confirmed")
        mgr._verify_installed(item)
        source = validate_market_source(item["marketplace_source"])
        inventory = mgr._codex(["plugin", "marketplace", "list", "--json"])
        market, = [m for m in inventory["marketplaces"] if m["name"] == MARKET]
        origin = market["marketplaceSource"]
        if origin.get("sourceType") != "git" or origin.get("source") != source:
            raise ToolboxError("Marketplace origin changed")
        root = Path(market["root"])
        if (not root.is_absolute() or mgr._git(root, ["config", "--get", "remote.origin.url"]) != source
                or mgr._git(root, ["symbolic-ref", "--short", "HEAD"]) != MARKET_REF):
            raise ToolboxError("Unexpected Git checkout")
        mgr._check_market_package(root, SERVER, item)
        manifest = inside(root, ".agents/plugins/marketplace.json")
        entry, = [p for p in read_json(manifest)["plugins"] if p["name"] == SERVER]
        package = inside(root, entry["source"]["path"])
        cache = mgr._verified_native_install(SERVER, item, source)
        if not cache or Path(cache) != Path(item["native_installed_path"]).resolve(strict=True):
            raise ToolboxError("Native cache changed")
        installed = self.request("plugin/installed", {})
        if installed.get("marketplaceLoadErrors"):
            raise ToolboxError("Incomplete native inventory")
        (market, plugin), = [(m, p) for m in installed["marketplaces"] for p in m["plugins"]
                              if p["name"] == SERVER or p["id"] == PLUGIN]
        if (market["name"] != MARKET or not Path(market["path"]).is_absolute()
                or Path(market["path"]).resolve(strict=True) != manifest
                or plugin["name"] != SERVER or plugin["id"] != PLUGIN or plugin["localVersion"] != item["version"]
                or plugin["installed"] is not True or plugin["enabled"] is not True
                or plugin.get("availability") != "AVAILABLE" or plugin.get("disabledReason") is not None
                or plugin.get("installPolicy") != "AVAILABLE" or plugin.get("authPolicy") != "ON_USE"
                or plugin.get("mustShowInstallationInterstitial") or plugin["source"]["type"] != "local"
                or not Path(plugin["source"]["path"]).is_absolute()
                or Path(plugin["source"]["path"]).resolve(strict=True) != package):
            raise ToolboxError("Host and verified installation disagree")
        return manifest, item["version"], item["source_sha256"]

    def check(self, *, repair=False):
        """Refresh an absent binding or a verified closed initialization once, on request."""
        phase = "thread_inventory"
        try:
            status = self._probe()
            if status["state"] not in REPAIRABLE or repair is not True:
                return status
            with mutation_lock(self.manager.home):
                if self.attempted:
                    return {"state": "unconfirmed", "retry": False}
                phase = "installation"
                pinned = self._verified_source()
                global_row = self._inventory(current=False)
                if not global_row or global_row["serverInfo"]["version"] != pinned[1]:
                    return {"state": "installation_unverified"}
                phase = "thread_inventory"
                loaded = self.request("thread/loaded/list", {})["data"]
                if not isinstance(loaded, list) or loaded.count(self.thread) != 1:
                    return {"state": "thread_not_loaded"}
                status = self._probe()
                if status["state"] not in REPAIRABLE:
                    return status
                self.attempted = True
                try:
                    self.request("plugin/install", {"pluginName": SERVER, "marketplacePath": str(pinned[0])})
                except Exception:
                    # A lost response is not an excuse to replay installation.
                    pass
                if self._verified_source() == pinned:
                    status = self._probe()
                    if status.get("version") == pinned[1]:
                        return {**status, "recovered": True}
        except Exception:
            # Do not expose host responses, chat identifiers, local paths or transport exceptions.
            if not self.attempted:
                return {"state": "unverified", "phase": phase}
        return {"state": "unconfirmed", "retry": False}
