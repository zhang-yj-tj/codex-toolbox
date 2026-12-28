"""Exercise the owning-client adapter with an isolated catalog and simulated transport."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/toolbox-manager"))
from toolbox.manager import Manager, MARKET
from toolbox.storage import ToolboxError, atomic_json, copy_tree, tree_digest


NAME = "lhomedesk-debug"
ID = f"{NAME}@{MARKET}"
VERSION = "1.2.3"
SOURCE = "https://example.invalid/fixture.git"
THREAD = "current-fixture"
HANDSHAKE = "MCP startup failed: handshaking with MCP server failed: connection closed: initialize response"


class ChatBindingTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        codex, root = base / "codex", base / "source"
        self.enterContext(fixture_env({"CODEX_HOME": str(codex)}))
        self.manager = Manager(root, base / "receipts")
        self.manifest = root / ".agents/plugins/marketplace.json"
        self.package = root / "plugins" / NAME
        self.cache = codex / "plugins/cache" / MARKET / NAME / VERSION
        atomic_json(self.package / "plugin.json", {"name": NAME, "version": VERSION})
        copy_tree(self.package, self.cache)
        atomic_json(self.manifest, {"name": MARKET, "plugins": [
            {"name": NAME, "source": {"source": "local", "path": "./plugins/" + NAME}}]})
        atomic_json(root / "catalog/catalog.json", {
            "schema_version": 1, "marketplace": MARKET, "marketplace_source": SOURCE, "services": [],
            "plugins": [{"id": NAME, "version": VERSION, "path": "plugins/" + NAME, "title": NAME,
                         "description": "fixture", "services": [], "platforms": ["windows", "linux", "darwin"],
                         "sha256": tree_digest(self.package)}]})
        self.manager.install(NAME, register=False)
        state = self.manager.state()
        state["plugins"][NAME].update(native_registered=True, native_marketplace=MARKET,
                                      native_installed_path=str(self.cache))
        atomic_json(self.manager.home / "state.json", state)
        self.source = {"sourceType": "git", "source": SOURCE}
        self.native = {"pluginId": ID, "name": NAME, "marketplaceName": MARKET, "version": VERSION,
                       "marketplaceSource": self.source, "enabled": True, "installed": True}
        self.market = {"name": MARKET, "marketplaceSource": self.source, "root": str(root)}
        self.enterContext(patch.object(self.manager, "_codex", side_effect=lambda args:
            {"marketplaces": [self.market]} if "marketplace" in args else {"installed": [self.native]}))
        self.enterContext(patch.object(self.manager, "_git", side_effect=lambda path, args:
            "main" if args[0] == "symbolic-ref" else SOURCE))
        self.plugin = {"id": ID, "name": NAME, "enabled": True, "installed": True, "localVersion": VERSION,
                       "authPolicy": "ON_USE", "availability": "AVAILABLE", "installPolicy": "AVAILABLE",
                       "source": {"type": "local", "path": str(self.package)}}
        self.inventory = {"marketplaces": [{"name": MARKET, "path": str(self.manifest), "plugins": [self.plugin]}]}
        self.tools = {t: {} for t in ("activate", "list_devices", "connect", "disconnect", "connection_status",
                                      "read_ssh", "send_ssh", "capture_screen")}
        self.tools["health"] = {"inputSchema": {"properties": {"check_connection_context": {}}},
                                "annotations": {"readOnlyHint": True}}
        self.row = {"name": NAME, "pluginId": ID, "serverInfo": {"name": NAME, "version": VERSION},
                    "runtimeStatus": "connected", "tools": self.tools}
        self.health = {"plugin": NAME, "version": VERSION, "window_opened": False, "private": "omit-me",
                       "connection_context": {"host_thread": True, "form_elicitation": True, "activity": "verified"}}
        self.loaded = [THREAD]
        self.failed = {"name": NAME, "pluginId": ID, "environmentId": "local", "runtimeStatus": "failed",
                       "authStatus": "unsupported", "httpOrigin": None, "serverInfo": None, "tools": {},
                       "toolsError": HANDSHAKE + ": connection closed: initialize response"}
        self.failed_binding = False
        self.visible = False
        self.behavior = "ok"
        self.calls = []
        self.chat = self.manager.lhomedesk_chat(self.request, THREAD)

    def request(self, method, params):
        self.calls.append((method, params))
        if method == "mcpServerStatus/list":
            if self.behavior == "unavailable":
                return {"rpc_error": -32603}
            if self.behavior == "partial":
                return {"data": [], "nextCursor": "more"}
            if self.failed_binding and params.get("threadId"):
                return {"data": [self.failed]}
            return {"data": [self.row] if self.visible or not params.get("threadId") else []}
        if method == "plugin/installed":
            return self.inventory
        if method == "thread/loaded/list":
            return {"data": self.loaded}
        if method == "plugin/install":
            if self.behavior != "lost_before":
                self.visible = True
                self.failed_binding = False
            if self.behavior == "changed_after":
                self.plugin["enabled"] = False
            if self.behavior.startswith("lost_"):
                raise TimeoutError("omit-me")
            return {"authPolicy": "ON_USE"}
        if method == "mcpServer/tool/call":
            return {"content": [{"type": "text", "text": json.dumps(self.health)}]}
        raise AssertionError("Unexpected request")

    def installs(self):
        return [args for method, args in self.calls if method == "plugin/install"]

    def test_diagnosis_requires_current_chat_and_never_installs(self):
        with self.assertRaises(ToolboxError):
            self.manager.lhomedesk_chat(self.request, "")
        self.assertEqual(self.manager.verify(NAME)["chat_binding"]["state"], "unverified_outside_host")
        self.assertEqual(self.chat.check(), {"state": "missing"})
        self.assertEqual(self.calls, [("mcpServerStatus/list",
                                      {"threadId": THREAD, "serverName": NAME, "detail": "full"})])
        self.chat.check(repair="yes")
        self.assertFalse(self.installs())

    def test_same_verified_plugin_once_and_health_only(self):
        for behavior in ("ok", "lost_after"):
            with self.subTest(behavior=behavior):
                self.behavior, self.visible, self.calls = behavior, False, []
                chat = self.manager.lhomedesk_chat(self.request, THREAD)
                result = chat.check(repair=True)
                self.assertEqual(result["tools"], 9)
                self.assertTrue(result["recovered"])
                self.assertTrue(all(result["connection_context"].values()))
                self.assertNotIn("omit-me", repr(result))
                self.assertNotIn(THREAD, repr(result))
                self.assertEqual(chat.check(repair=True)["state"], "tools_ready")
                self.assertEqual(self.installs(), [{"pluginName": NAME, "marketplacePath": str(self.manifest)}])
                health = [args for method, args in self.calls if method == "mcpServer/tool/call"]
                self.assertEqual(health, [{"threadId": THREAD, "server": NAME, "tool": "health",
                                           "arguments": {"check_connection_context": True}}] * 2)

    def test_closed_initialization_recovers_once_after_verified_readback(self):
        self.failed_binding = True
        self.assertEqual(self.chat.check(), {"state": "initialization_closed"})
        self.assertFalse(self.installs())
        self.behavior = "lost_after"
        self.assertTrue(self.chat.check(repair=True)["recovered"])
        self.assertEqual(self.chat.check(repair=True)["state"], "tools_ready")
        self.assertEqual(self.installs(), [{"pluginName": NAME, "marketplacePath": str(self.manifest)}])

    def test_only_exact_local_initialize_closure_is_repairable(self):
        self.failed_binding = True
        for key, value in (("name", "other"), ("pluginId", NAME + "@other"), ("environmentId", "remote"),
                           ("httpOrigin", "https://example.invalid"), ("authStatus", "notLoggedIn"),
                           ("authStatus", "unknown"), ("runtimeStatus", "starting"), ("serverInfo", self.row["serverInfo"]),
                           ("tools", self.tools), ("tools", None), ("toolsError", "authentication required"),
                           ("toolsError", HANDSHAKE + ": unexpected"), ("toolsError", None)):
            with self.subTest(key=key), patch.dict(self.failed, {key: value}):
                self.assertEqual(self.chat.check(repair=True)["state"], "unverified")
        self.assertFalse(self.installs())

    def test_closed_initialization_still_requires_verified_global_identity_and_thread(self):
        self.failed_binding = True
        with patch.dict(self.row, self.failed, clear=True):
            self.assertEqual(self.chat.check(repair=True)["state"], "unverified")
        for changed in ({"authStatus": "notLoggedIn"}, {"runtimeStatus": "failed"}):
            with patch.dict(self.row, changed):
                self.assertEqual(self.chat.check(repair=True)["state"], "unverified")
        with patch.dict(self.row["serverInfo"], {"version": "0.0.1"}):
            self.assertEqual(self.chat.check(repair=True)["state"], "installation_unverified")
        self.loaded = ["other"]
        self.assertEqual(self.chat.check(repair=True)["state"], "thread_not_loaded")
        self.assertFalse(self.installs())
        self.loaded = [THREAD]
        self.behavior = "lost_before"
        with patch.dict(self.failed, {"toolsError": HANDSHAKE}):
            for _ in range(2):
                self.assertEqual(self.chat.check(repair=True), {"state": "unconfirmed", "retry": False})
        self.assertEqual(len(self.installs()), 1)

    def test_loss_before_dispatch_and_installation_drift_do_not_replay(self):
        for behavior in ("lost_before", "changed_after"):
            with self.subTest(behavior=behavior):
                self.behavior, self.visible, self.calls = behavior, False, []
                chat = self.manager.lhomedesk_chat(self.request, THREAD)
                self.assertEqual(chat.check(repair=True), {"state": "unconfirmed", "retry": False})
                self.visible = False
                self.assertFalse(chat.check(repair=True)["retry"])
                self.assertEqual(len(self.installs()), 1)

    def test_disabled_ambiguous_or_changed_installation_never_mutates(self):
        for key, value in (("enabled", False), ("installed", False), ("localVersion", None),
                           ("authPolicy", "ON_INSTALL"), ("availability", "DISABLED_BY_ADMIN"),
                           ("mustShowInstallationInterstitial", True), ("id", NAME + "@other"),
                           ("source", {"type": "local", "path": str(self.cache)})):
            with self.subTest(key=key), patch.dict(self.plugin, {key: value}):
                self.assertEqual(self.chat.check(repair=True)["state"], "unverified")
        with patch.dict(self.native, {"version": "0.0.1"}):
            self.assertEqual(self.chat.check(repair=True)["state"], "unverified")
        with patch.dict(self.source, {"sourceType": "local"}):
            self.assertEqual(self.chat.check(repair=True)["state"], "unverified")
        self.inventory["marketplaces"][0]["plugins"].append(self.plugin)
        self.assertEqual(self.chat.check(repair=True)["state"], "unverified")
        self.assertFalse(self.installs())

    def test_modified_cache_and_pending_transaction_fail_closed(self):
        with (self.manager.home / "transaction.json").open("w", encoding="utf-8") as out:
            out.write("{}")
        self.assertEqual(self.chat.check(repair=True)["state"], "unverified")
        (self.manager.home / "transaction.json").unlink()
        (self.cache / "extra.txt").write_text("changed", encoding="utf-8")
        self.assertEqual(self.chat.check(repair=True)["state"], "unverified")
        self.assertFalse(self.installs())

    def test_only_proven_missing_binding_can_be_repaired(self):
        self.loaded = ["other"]
        self.assertEqual(self.chat.check(repair=True)["state"], "thread_not_loaded")
        self.loaded = [THREAD]
        for self.behavior in ("partial", "unavailable"):
            self.assertEqual(self.chat.check(repair=True)["state"], "unverified")
        self.behavior, self.visible = "ok", True
        with patch.dict(self.row, {"runtimeStatus": "starting"}):
            self.assertEqual(self.chat.check(repair=True)["state"], "unverified")
        self.health["plugin"] = "other"
        self.assertEqual(self.chat.check(repair=True)["state"], "unverified")
        self.assertFalse(self.installs())

    def test_older_health_supported_without_inventing_form_or_activity_verification(self):
        self.visible = True
        self.tools["health"]["inputSchema"]["properties"].clear()
        result = self.chat.check(repair=True)
        self.assertEqual(result, {"state": "tools_ready", "tools": 9, "version": VERSION})
        self.assertEqual(self.calls[-1][1]["arguments"], {})
        self.assertFalse(self.installs())
