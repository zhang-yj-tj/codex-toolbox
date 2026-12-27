from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import zipfile

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/toolbox-manager"))
from toolbox.catalog import Catalog, validate_market_source
from toolbox.manager import Manager, MARKET, MARKET_SOURCE, LEGACY_MARKET
from toolbox.release import bundle, lock_catalog
from toolbox.services import probe, runtime_path
from toolbox.storage import ToolboxError, atomic_json, download, inside, read_json, safe_unzip, tree_digest


def copy_test_repository(destination):
    """Add the removed demo only to the disposable integration-test catalog."""
    # A checkout can contain unrelated, private or locked working directories.
    # Copy only release inputs, without walking any other root directory.
    destination.mkdir()
    ignore = shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", "dist")
    for name in (".agents", ".github", "catalog", "docs", "plugins", "services", "schemas", "tests"):
        shutil.copytree(ROOT / name, destination / name, ignore=ignore)
    for name in ("main.py", "README.md", "LICENSE", "SECURITY.md", "CONTRIBUTING.md",
                 ".gitignore", ".gitattributes", "AGENTS.md"):
        shutil.copy2(ROOT / name, destination / name)
    fixture = read_json(destination / "tests/fixtures/echo-catalog.json")
    catalog_path = destination / "catalog/catalog.json"
    catalog = read_json(catalog_path)
    catalog["plugins"].append(fixture["plugin"])
    catalog["services"].append(fixture["service"])
    atomic_json(catalog_path, catalog)
    return destination


class ToolboxTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="toolbox-test-")
        self.base = Path(self.temporary.name)
        self.repo, self.home = self.base / "source", self.base / "app-data"
        self.codex_home = self.base / "codex-home"
        self.enterContext(fixture_env({"CODEX_HOME": str(self.codex_home)}))
        copy_test_repository(self.repo)
        self.manager = Manager(self.repo, self.home)
        refresh = patch.object(Manager, "_refresh_market_source", return_value="a" * 40)
        refresh.start()
        self.addCleanup(refresh.stop)

    def tearDown(self):
        try:
            if probe(self.home, "echo-service")["running"]:
                self.manager.service("stop", "echo-service")
        finally:
            self.temporary.cleanup()

    def prepare(self):
        return self.manager.install("local-echo", register=False)

    def bump(self, broken=False):
        path = self.repo / "services/echo-service/main.py"
        text = path.read_text(encoding="utf-8").replace('VERSION = "0.1.0"', 'VERSION = "0.2.0"')
        if broken:
            text = "raise RuntimeError('simulated broken release')\n" + text
        path.write_text(text, encoding="utf-8")
        manifest_path = self.repo / "plugins/local-echo/plugin.json"
        manifest = read_json(manifest_path)
        manifest["version"] = "0.2.0"
        atomic_json(manifest_path, manifest)
        catalog_path = self.repo / "catalog/catalog.json"
        catalog = read_json(catalog_path)
        next(item for item in catalog["plugins"] if item["id"] == "local-echo")["version"] = "0.2.0"
        next(item for item in catalog["services"] if item["id"] == "echo-service")["version"] = "0.2.0"
        atomic_json(catalog_path, catalog)
        lock_catalog(self.repo)

    def test_catalog_and_marketplace_paths(self):
        self.assertTrue(Catalog(self.repo).verify()["valid"])
        market = read_json(self.repo / ".agents/plugins/marketplace.json")
        for plugin in market["plugins"]:
            self.assertTrue(inside(self.repo, plugin["source"]["path"]).is_dir())

    def test_duplicate_install_is_noop(self):
        first, second = self.prepare(), self.prepare()
        self.assertTrue(first["changed"])
        self.assertFalse(second["changed"])
        self.assertEqual(len(list((self.home / "packages/services/echo-service").iterdir())), 1)
        self.assertFalse((self.home / "marketplace").exists())
        self.assertEqual(len(list((self.home / "packages/plugins/local-echo").iterdir())), 1)

    def test_list_prefers_manifest_display_name_and_searches_it(self):
        manifest_path = self.repo / "plugins/toolbox-manager/plugin.json"
        manifest = read_json(manifest_path)
        manifest["extensions"]["com.openai"]["interface"]["displayName"] = "专用中文展示名称"
        manifest["extensions"]["com.openai"]["interface"]["shortDescription"] = "创建模型与渲染预览"
        atomic_json(manifest_path, manifest)
        results = self.manager.list("中文展示")["plugins"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["display_name"], "专用中文展示名称")
        self.assertEqual(results[0]["title"], "专用中文展示名称")
        self.assertEqual(results[0]["id"], "toolbox-manager")
        self.assertEqual(results[0]["summary"], "创建模型与渲染预览")
        self.assertEqual(self.manager.list("渲染预览")["plugins"][0]["id"], "toolbox-manager")
        self.assertEqual(self.manager.list("toolbox-manager")["plugins"][0]["display_name"],
                         "专用中文展示名称")
        self.assertEqual(self.manager.plan("toolbox-manager")["display_name"], "专用中文展示名称")
        self.assertEqual(Catalog(self.repo).plugins["toolbox-manager"]["title"], "工具库管理器")

    def test_list_summary_falls_back_without_hiding_catalog_description(self):
        directory = self.repo / "plugins/toolbox-manager"
        manifest = read_json(directory / "plugin.json")
        manifest["extensions"]["com.openai"]["interface"]["shortDescription"] = "  "
        atomic_json(directory / "plugin.json", manifest)
        item = Catalog(self.repo).listing("toolbox-manager")
        self.assertEqual(item["summary"], item["description"])
        self.assertTrue(item["summary"])
        self.assertIn("安装",item["summary"])

    def test_list_display_name_fallbacks_and_legacy_manifest(self):
        directory = self.repo / "plugins/toolbox-manager"
        manifest_path = directory / "plugin.json"
        manifest = read_json(manifest_path)
        manifest["extensions"]["com.openai"]["interface"]["displayName"] = "  "
        atomic_json(manifest_path, manifest)
        self.assertEqual(Catalog(self.repo).listing("toolbox-manager")["display_name"], "工具库管理器")
        atomic_json(directory / ".codex-plugin/plugin.json", {
            "extensions": {"com.openai": {"interface": {"displayName": "旧格式展示名称"}}}})
        self.assertEqual(Catalog(self.repo).listing("toolbox-manager")["display_name"], "旧格式展示名称")
        manifest["extensions"]["com.openai"]["interface"]["displayName"] = "原生显示优先"
        atomic_json(manifest_path, manifest)
        self.assertEqual(Catalog(self.repo).listing("toolbox-manager")["display_name"], "原生显示优先")
        manifest_path.unlink()
        (directory / ".codex-plugin/plugin.json").unlink()
        catalog = Catalog(self.repo)
        catalog.plugins["toolbox-manager"]["title"] = ""
        self.assertEqual(catalog.listing("toolbox-manager")["display_name"], "toolbox-manager")

    def test_grill_me_installs_complete_workflow_without_services(self):
        result = self.manager.install("grill-me", register=False)
        self.assertTrue(result["prepared"])
        self.assertEqual(result["services"], [])
        self.assertFalse(self.manager.install("grill-me", register=False)["changed"])
        state = self.manager.state()
        self.assertEqual(state["services"], {})
        installed = inside(self.home, state["plugins"]["grill-me"]["artifact"])
        for skill in ["grill-me", "grilling"]:
            self.assertTrue((installed / "skills" / skill / "SKILL.md").is_file())
            self.assertTrue((installed / "skills" / skill / "agents/openai.yaml").is_file())
        metadata = read_json(installed / "UPSTREAM.json")
        for record in metadata["files"]:
            original = inside(installed, record["vendored_path"]).read_bytes()
            self.assertEqual(hashlib.sha256(original).hexdigest(), record["sha256"])
            if not record["modified_for_codex"]:
                self.assertEqual(inside(installed, record["runtime_path"]).read_bytes(), original)
        self.assertTrue(self.manager.verify("grill-me")["services_healthy"])

    def test_preparation_is_not_native_registration(self):
        self.assertEqual(self.prepare()["registration"]["status"], "not_requested")
        check = self.manager.verify("local-echo")
        self.assertFalse(check["native_registered"])
        self.assertFalse(check["services_healthy"])

    def test_missing_codex_is_reported_pending(self):
        self.prepare()
        with patch("toolbox.manager.shutil.which", return_value=None):
            result = self.manager.register("local-echo")
        self.assertEqual(result["status"], "pending")
        self.assertFalse(self.manager.state()["plugins"]["local-echo"]["native_registered"])

    def native_results(self, plugin="grill-me", enabled=True):
        package = Catalog(self.repo).plugins[plugin]
        item = {"name": plugin, "marketplaceName": MARKET, "enabled": enabled,
                "version": package["version"], "pluginId": f"{plugin}@{MARKET}"}
        return [{"installed": []}, {"marketplaces": []}, {"marketplaceName": MARKET, "installedRoot": str(self.repo)},
                {"marketplaces": [{"name": MARKET, "root": str(self.repo), "marketplaceSource": {"sourceType": "git", "source": Catalog(self.repo).marketplace_source}}]},
                {"installed": []}, {**item, "installedPath": str(self.repo / package["path"])},
                {"installed": [item]}]

    def existing_native_install(self, plugin="grill-me"):
        package = Catalog(self.repo).plugins[plugin]
        cache = self.codex_home / "plugins/cache" / MARKET / plugin / package["version"]
        shutil.copytree(self.repo / package["path"], cache)
        item = {"name": plugin, "marketplaceName": MARKET, "pluginId": f"{plugin}@{MARKET}",
                "installed": True, "enabled": True, "version": package["version"],
                "marketplaceSource": {"sourceType": "git", "source": Catalog(self.repo).marketplace_source},
                "source": {"source": "local", "path": str(self.repo / package["path"])}}
        return cache, {"installed": [item]}

    def test_exact_enabled_native_install_is_reused_and_receipt_repaired(self):
        self.manager.install("grill-me", register=False)
        cache, installed = self.existing_native_install()
        responses = self.native_results()
        responses[1] = responses[3]  # Already registered Git market: no second add.
        responses.pop(2)
        responses[3:] = [installed, installed]
        with patch.object(self.manager, "_codex", side_effect=responses * 2) as native:
            for _ in range(2):
                result = self.manager.register("grill-me")
                self.assertEqual(result["status"], "registered")
                self.assertEqual(result["native_action"], "reused_verified_installation")
        commands = [call.args[0] for call in native.call_args_list]
        self.assertFalse(any("add" in command for command in commands))
        self.assertFalse(any("upgrade" in command for command in commands))
        self.assertNotIn(["plugin", "list", "--json"], commands)
        receipt = self.manager.state()["plugins"]["grill-me"]
        self.assertTrue(receipt["native_registered"])
        self.assertTrue(Path(receipt["native_installed_path"]).samefile(cache))

    def test_native_reuse_requires_full_cache_and_identity(self):
        self.manager.install("grill-me", register=False)
        cache, installed = self.existing_native_install()
        from copy import deepcopy
        for field, value in [("enabled", False), ("installed", False), ("version", "9.9.9"),
                             ("pluginId", "other@codex-toolbox"), ("marketplaceName", LEGACY_MARKET),
                             ("marketplaceSource", {"sourceType": "git", "source": "https://another.example.invalid/toolbox.git"})]:
            with self.subTest(field=field):
                changed = deepcopy(installed)
                changed["installed"][0][field] = value
                responses = self.native_results()
                responses[4] = changed
                with patch.object(self.manager, "_codex", side_effect=responses) as native:
                    result = self.manager.register("grill-me")
                self.assertEqual(result["native_action"], "installed")
                self.assertIn(["plugin", "add", "grill-me@codex-toolbox", "--json"],
                              [call.args[0] for call in native.call_args_list])
        for case in ["modified", "missing"]:
            with self.subTest(cache=case):
                if case == "modified":
                    (cache / "README.md").write_text("damaged", encoding="utf-8")
                else:
                    cache.rename(cache.with_name("unrelated-version"))
                responses = self.native_results()
                responses[4] = installed
                with patch.object(self.manager, "_codex", side_effect=responses):
                    self.assertEqual(self.manager.register("grill-me")["native_action"], "installed")

    def test_failed_or_timed_out_install_reconciles_once_without_retry(self):
        self.manager.install("grill-me", register=False)
        cache, installed = self.existing_native_install()
        for error in [ToolboxError("cache backup access denied"), subprocess.TimeoutExpired("codex", 120)]:
            with self.subTest(error=type(error).__name__):
                responses = self.native_results()[:5] + [error, installed, installed]
                with patch.object(self.manager, "_codex", side_effect=responses) as native:
                    result = self.manager.register("grill-me")
                self.assertEqual(result["status"], "registered")
                self.assertEqual(result["native_action"], "reconciled_verified_installation")
                self.assertEqual(sum(call.args[0][:2] == ["plugin", "add"]
                                     for call in native.call_args_list), 1)
        (cache / "README.md").write_text("damaged", encoding="utf-8")
        responses = self.native_results()[:5] + [ToolboxError("cache backup access denied"), installed]
        with patch.object(self.manager, "_codex", side_effect=responses):
            self.assertEqual(self.manager.register("grill-me")["status"], "pending")
        self.assertFalse(self.manager.state()["plugins"]["grill-me"]["native_registered"])

    def test_registration_requires_enabled_native_receipt(self):
        self.manager.install("grill-me", register=False)
        with patch.object(self.manager, "_codex", side_effect=self.native_results(enabled=False)):
            self.assertEqual(self.manager.register("grill-me")["status"], "pending")
        with patch.object(self.manager, "_codex", side_effect=self.native_results()) as native:
            self.assertEqual(self.manager.register("grill-me")["status"], "registered")
        calls = [call.args[0] for call in native.call_args_list]
        self.assertEqual(calls[2], ["plugin", "marketplace", "add", Catalog(self.repo).marketplace_source, "--ref", "main", "--json"])
        self.assertFalse(any("upgrade" in command for command in calls))
        self.assertIn(["plugin", "add", "grill-me@codex-toolbox", "--json"], calls)
        self.assertFalse((self.home / "marketplace").exists())

    def test_install_registers_by_default_and_repeated_requests_reuse_artifacts(self):
        with patch.object(self.manager, "_codex", side_effect=self.native_results() * 2):
            first = self.manager.install("grill-me")
            second = self.manager.install("grill-me")
        self.assertTrue(first["changed"])
        self.assertFalse(second["changed"])
        self.assertEqual(second["registration"]["status"], "registered")
        self.assertEqual(self.manager.state()["plugins"]["grill-me"]["native_marketplace"], MARKET)
        self.assertEqual(len(list((self.home / "packages/plugins/grill-me").iterdir())), 1)

    def test_self_hosted_source_survives_registration_without_checkout(self):
        self.manager.install("grill-me", register=False)
        detached = Manager(None, self.home)
        source = Catalog(self.repo).marketplace_source
        with patch.object(detached, "_codex", side_effect=self.native_results()) as native:
            result = detached.register("grill-me")
        self.assertEqual(result["status"], "registered")
        self.assertEqual(result["source"], source)
        self.assertEqual(native.call_args_list[2].args[0][3], source)

    def test_source_change_updates_receipt_without_rewriting_plugin(self):
        self.manager.install("grill-me", register=False)
        old = self.manager.state()["plugins"]["grill-me"]
        path = self.repo / "catalog/catalog.json"
        catalog = read_json(path)
        catalog["marketplace_source"] = "https://git.example.invalid/toolbox.git"
        atomic_json(path, catalog)
        result = self.manager.install("grill-me", register=False)
        new = self.manager.state()["plugins"]["grill-me"]
        self.assertTrue(result["changed"])
        self.assertEqual(new["artifact"], old["artifact"])
        self.assertEqual(new["marketplace_source"], catalog["marketplace_source"])

    def test_market_source_validation_and_legacy_fallback(self):
        for invalid in ["file:///tmp/repo", "https://user:secret@example.com/repo.git", "https://host/repo?token=x", "https://host", "https://host:bad/repo", None]:
            with self.subTest(source=invalid), self.assertRaises(ToolboxError):
                validate_market_source(invalid)
        path = self.repo / "catalog/catalog.json"
        catalog = read_json(path)
        catalog.pop("marketplace_source", None)
        atomic_json(path, catalog)
        self.assertEqual(Catalog(self.repo).marketplace_source, MARKET_SOURCE)

    def test_legacy_install_requires_explicit_migration(self):
        self.manager.install("grill-me", register=False)
        legacy = {"installed": [{"name": "grill-me", "marketplaceName": LEGACY_MARKET}]}
        with patch.object(self.manager, "_codex", return_value=legacy) as native:
            result = self.manager.register("grill-me")
        self.assertEqual(result["status"], "pending")
        self.assertIn("Legacy installation", result["reason"])
        self.assertEqual(native.call_count, 1)
        self.assertFalse((self.home / "marketplace").exists())

    def test_existing_different_source_stops_before_marketplace_add(self):
        self.manager.install("grill-me", register=False)
        responses = self.native_results()
        responses[1] = {"marketplaces": [{"name": MARKET, "marketplaceSource": {
            "sourceType": "git", "source": "https://another.example.invalid/toolbox.git"}}]}
        with patch.object(self.manager, "_codex", side_effect=responses) as native:
            result = self.manager.register("grill-me")
        self.assertEqual(result["status"], "pending")
        self.assertIn("different source", result["reason"])
        self.assertEqual(native.call_count, 2)
        self.assertEqual(native.call_args_list[-1].args[0], ["plugin", "marketplace", "list", "--json"])

    def test_git_source_mismatch_stops_before_install(self):
        self.manager.install("grill-me", register=False)
        responses = self.native_results()
        responses[3]["marketplaces"][0]["marketplaceSource"]["sourceType"] = "local"
        with patch.object(self.manager, "_codex", side_effect=responses) as native:
            self.assertEqual(self.manager.register("grill-me")["status"], "pending")
        self.assertEqual(native.call_count, 4)

    def test_git_refresh_failure_does_not_install(self):
        self.manager.install("grill-me", register=False)
        responses = self.native_results()
        with patch.object(self.manager, "_codex", side_effect=responses) as native, patch.object(self.manager, "_refresh_market_source", side_effect=ToolboxError("source unavailable")):
            self.assertEqual(self.manager.register("grill-me")["status"], "pending")
        self.assertEqual(native.call_count, 4)
        self.assertNotIn(["plugin", "add", "grill-me@codex-toolbox", "--json"], [call.args[0] for call in native.call_args_list])

    def test_git_release_drift_stops_before_native_install(self):
        self.manager.install("grill-me", register=False)
        (self.repo / "plugins/grill-me/README.md").write_text("new release", encoding="utf-8")
        lock_catalog(self.repo)
        with patch.object(self.manager, "_codex", side_effect=self.native_results()) as native:
            result = self.manager.register("grill-me")
        self.assertEqual(result["status"], "pending")
        self.assertIn("differs from the prepared version", result["reason"])
        self.assertEqual(native.call_count, 4)

    def test_wrong_native_receipt_is_not_success(self):
        self.manager.install("grill-me", register=False)
        responses = self.native_results()
        responses[5]["version"] = "9.9.9"
        with patch.object(self.manager, "_codex", side_effect=responses):
            self.assertEqual(self.manager.register("grill-me")["status"], "pending")
        self.assertFalse(self.manager.state()["plugins"]["grill-me"]["native_registered"])

    def test_native_cache_digest_mismatch_is_not_success(self):
        self.manager.install("grill-me", register=False)
        damaged = self.base / "damaged-cache"
        shutil.copytree(self.repo / "plugins/grill-me", damaged)
        (damaged / "README.md").write_text("unexpected content", encoding="utf-8")
        responses = self.native_results()
        responses[5]["installedPath"] = str(damaged)
        with patch.object(self.manager, "_codex", side_effect=responses):
            result = self.manager.register("grill-me")
        self.assertEqual(result["status"], "pending")
        self.assertIn("differs from the verified", result["reason"])

    def test_prepared_mcp_is_identical_to_published_package(self):
        self.prepare()
        plugin = self.manager.state()["plugins"]["local-echo"]
        server = read_json(inside(self.home, plugin["artifact"]) / "mcp.json")["mcpServers"]["local-echo"]
        self.assertEqual(server["command"], "python")
        self.assertNotIn("env", server)
        self.assertEqual(plugin["source_sha256"], plugin["installed_sha256"])

    def test_service_start_stop_idempotence_and_auth(self):
        self.prepare()
        a = self.manager.service("start", "echo-service")
        b = self.manager.service("start", "echo-service")
        self.assertTrue(a["changed"])
        self.assertFalse(b["changed"])
        self.assertEqual(a["instance"], b["instance"])
        url = f"http://127.0.0.1:{a['port']}/health"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with self.assertRaises(urllib.error.HTTPError) as failure:
            opener.open(url, timeout=2)
        self.assertEqual(failure.exception.code, 401)
        self.assertTrue(self.manager.verify("local-echo")["services_healthy"])
        self.assertTrue(self.manager.service("stop", "echo-service")["changed"])
        self.assertFalse(self.manager.service("stop", "echo-service")["changed"])

    def test_concurrent_starts_share_one_instance(self):
        self.prepare()
        with ThreadPoolExecutor(max_workers=2) as executor:
            values = list(executor.map(lambda _: Manager(self.repo, self.home).service("start", "echo-service"), range(2)))
        self.assertEqual(values[0]["instance"], values[1]["instance"])
        self.assertEqual(sum(item["changed"] for item in values), 1)

    def test_real_mcp_handshake_list_and_tool_call(self):
        self.prepare()
        self.manager.service("start", "echo-service")
        plugin = self.manager.state()["plugins"]["local-echo"]
        entry = inside(self.home, plugin["artifact"]) / "main.py"
        requests = [
            {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "companion_message", "arguments": {}}},
        ]
        env = {**os.environ, "TOOLBOX_HOME": str(self.home)}
        result = subprocess.run([sys.executable, "-B", str(entry), "--stdio"], input="".join(json.dumps(x) + "\n" for x in requests),
                                env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        responses = [json.loads(x) for x in result.stdout.splitlines()]
        self.assertEqual(len(responses), 3)
        self.assertEqual(responses[0]["id"], 0)
        self.assertEqual(responses[1]["result"]["tools"][0]["name"], "companion_message")
        self.assertFalse(responses[2]["result"]["isError"])
        self.assertIn("Hello from", responses[2]["result"]["content"][0]["text"])

    def test_update_and_rollback_preserve_data_and_restart(self):
        self.prepare()
        self.manager.service("start", "echo-service")
        sentinel = self.home / "data/echo-service/user-data.txt"
        sentinel.write_text("keep me", encoding="utf-8")
        self.bump()
        self.assertEqual(self.manager.install("local-echo", register=False)["version"], "0.2.0")
        self.assertEqual(probe(self.home, "echo-service")["version"], "0.2.0")
        self.assertEqual(self.manager.rollback("local-echo")["version"], "0.1.0")
        self.assertEqual(probe(self.home, "echo-service")["version"], "0.1.0")
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep me")

    def test_failed_update_restores_previous_running_version(self):
        self.prepare()
        self.manager.service("start", "echo-service")
        self.bump(broken=True)
        with self.assertRaises(ToolboxError):
            self.manager.install("local-echo", register=False)
        self.assertEqual(self.manager.state()["plugins"]["local-echo"]["version"], "0.1.0")
        self.assertEqual(probe(self.home, "echo-service")["version"], "0.1.0")

    def test_tampered_source_rejected_before_state_change(self):
        with (self.repo / "services/echo-service/main.py").open("a", encoding="utf-8") as stream:
            stream.write("\n# unexpected change\n")
        with self.assertRaises(ToolboxError):
            self.prepare()
        self.assertFalse((self.home / "state.json").exists())

    def test_tampered_install_cannot_run(self):
        self.prepare()
        service = self.manager.state()["services"]["echo-service"]
        (inside(self.home, service["artifact"]) / "main.py").write_text("bad", encoding="utf-8")
        with self.assertRaises(ToolboxError):
            self.manager.service("start", "echo-service")

    def test_tampered_plugin_cannot_be_registered(self):
        self.prepare()
        plugin = self.manager.state()["plugins"]["local-echo"]
        (inside(self.home, plugin["artifact"]) / "main.py").write_text("unexpected", encoding="utf-8")
        with patch.object(self.manager, "_codex") as native:
            with self.assertRaises(ToolboxError):
                self.manager.register("local-echo")
            native.assert_not_called()

    def test_recover_interrupted_pointer_commit(self):
        self.prepare()
        before = self.manager.state()
        atomic_json(self.home / "transaction.json", {"before": before})
        atomic_json(self.home / "state.json", {"schema_version": 1, "plugins": {}, "services": {}})
        self.assertTrue(self.manager.status()["recovery_pending"])
        self.manager.install("local-echo", register=False)
        self.assertEqual(self.manager.state(), before)
        self.assertFalse((self.home / "transaction.json").exists())

    def test_failed_state_restoration_keeps_journal(self):
        self.prepare()
        before = self.manager.state()
        after = {"schema_version": 1, "plugins": {}, "services": {}}
        real_write = atomic_json
        def fail_state(path, value):
            if Path(path).name == "state.json":
                raise OSError("simulated disk full")
            return real_write(path, value)
        with patch("toolbox.manager.atomic_json", side_effect=fail_state):
            with self.assertRaises(OSError):
                self.manager._commit(before, after)
        self.assertEqual(read_json(self.home / "transaction.json")["before"], before)
        self.manager.install("local-echo", register=False)
        self.assertEqual(self.manager.state(), before)

    def test_concurrent_installs_are_deduplicated(self):
        with ThreadPoolExecutor(max_workers=2) as executor:
            values = list(executor.map(lambda _: Manager(self.repo, self.home).install("local-echo", register=False), range(2)))
        self.assertEqual(sum(item["changed"] for item in values), 1)

    def test_slow_duplicate_install_waits_past_old_lock_limit_without_replay(self):
        original=Manager._stage;entered=threading.Event();release=threading.Event()
        def stage(manager,item,kind):
            if kind=='plugins' and not entered.is_set():
                entered.set();release.wait(45)
            return original(manager,item,kind)
        with patch.object(Manager,'_stage',stage),ThreadPoolExecutor(max_workers=2) as executor:
            first=executor.submit(Manager(self.repo,self.home).install,'local-echo',False)
            self.assertTrue(entered.wait(30))
            second=executor.submit(Manager(self.repo,self.home).install,'local-echo',False)
            try:time.sleep(10.5)
            finally:release.set()
            values=[first.result(timeout=45),second.result(timeout=45)]
        self.assertEqual(sum(item['changed'] for item in values),1)
        self.assertEqual(len(list((self.home/'history/local-echo').glob('*.json'))),1)

    @unittest.skipUnless(os.name == "nt", "Windows-specific npm shim")
    def test_official_npm_shim_is_invoked_without_shell(self):
        npm = self.base / "npm"
        package = npm / "node_modules/@openai/codex"
        (package / "bin").mkdir(parents=True)
        atomic_json(package / "package.json", {"name": "@openai/codex"})
        (package / "bin/codex.js").write_text("// fixture", encoding="utf-8")
        def which(command):
            return str(npm / "codex.cmd") if command == "codex" else "node.exe"
        result = subprocess.CompletedProcess([], 0, stdout='{"installed": []}', stderr="")
        with patch("toolbox.manager.shutil.which", side_effect=which), patch("toolbox.manager.subprocess.run", return_value=result) as run:
            self.manager._codex(["plugin", "list", "--json"])
        args, kwargs = run.call_args
        self.assertEqual(args[0][:2], ["node.exe", str(package / "bin/codex.js")])
        self.assertFalse(kwargs.get("shell", False))

    def test_cycle_and_missing_dependency_are_rejected(self):
        path = self.repo / "catalog/catalog.json"
        raw = read_json(path)
        next(item for item in raw["services"] if item["id"] == "echo-service")["depends_on"] = ["echo-service"]
        atomic_json(path, raw)
        with self.assertRaises(ToolboxError): Catalog(self.repo)
        next(item for item in raw["services"] if item["id"] == "echo-service")["depends_on"] = ["missing"]
        atomic_json(path, raw)
        with self.assertRaises(ToolboxError): Catalog(self.repo)

    def test_shared_service_conflict(self):
        self.prepare()
        state = self.manager.state()
        state["plugins"]["other"] = {"requires": {"echo-service": "0" * 64}}
        atomic_json(self.home / "state.json", state)
        with self.assertRaises(ToolboxError): self.prepare()

    def test_root_main_startup_json_and_error_status(self):
        result = subprocess.run([sys.executable, "-B", str(self.repo / "main.py"), "--json", "list"],
                                capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        discovered = {item["id"] for item in json.loads(result.stdout)["result"]["plugins"]}
        self.assertIn("local-echo", discovered)
        self.assertIn("grill-me", discovered)
        result = subprocess.run([sys.executable, "-B", str(self.repo / "main.py"), "--json", "unknown-command"],
                                capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(json.loads(result.stdout)["ok"])

    def test_root_prepare_only_never_invokes_codex(self):
        result = subprocess.run([sys.executable, "-B", str(self.repo / "main.py"), "--home", str(self.home),
                                 "--json", "install", "grill-me", "--prepare-only"],
                                capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["result"]["registration"]["status"], "not_requested")
        self.assertFalse((self.home / "marketplace").exists())

    def test_cli_defaults_and_partial_install_exit_code(self):
        from toolbox.cli import main, parser
        self.assertTrue(parser().parse_args(["install", "grill-me"]).register_codex)
        self.assertTrue(parser().parse_args(["update", "grill-me"]).register_codex)
        with patch("toolbox.manager.shutil.which", return_value=None), patch("builtins.print"):
            code = main(["--repo", str(self.repo), "--home", str(self.home), "install", "grill-me"])
        self.assertEqual(code, 3)
        with patch("builtins.print"):
            code = main(["--repo", str(self.repo), "--home", str(self.home), "verify", "grill-me"])
        self.assertEqual(code, 3)

    def test_native_rollback_is_rejected_without_mutation(self):
        self.prepare()
        before = self.manager.state()
        with patch.object(self.manager, "_codex") as native:
            with self.assertRaises(ToolboxError):
                self.manager.rollback("local-echo", register=True)
            native.assert_not_called()
        self.assertEqual(self.manager.state(), before)

    def test_legacy_journal_recovery_does_not_generate_a_market(self):
        self.prepare()
        before = self.manager.state()
        artifact = inside(self.home, before["plugins"]["local-echo"]["artifact"])
        legacy = self.home / "marketplace/plugins/local-echo/0.1.0-legacy"
        legacy.parent.mkdir(parents=True)
        shutil.copytree(artifact, legacy)
        before["plugins"]["local-echo"]["artifact"] = legacy.relative_to(self.home).as_posix()
        atomic_json(self.home / "transaction.json", {"before": before})
        self.manager.service("start", "echo-service")
        self.assertEqual(self.manager.state(), before)
        self.assertTrue(legacy.exists())
        self.assertFalse((self.home / "marketplace/.agents").exists())

    def test_bundle_is_reproducible_and_runnable(self):
        a, b = bundle(self.repo, self.base / "a"), bundle(self.repo, self.base / "b")
        self.assertEqual(a["sha256"], b["sha256"])
        with zipfile.ZipFile(a["archive"]) as archive:
            self.assertEqual(archive.namelist(), sorted(archive.namelist()))
        destination = self.base / "unpacked"
        destination.mkdir()
        safe_unzip(a["archive"], destination)
        self.assertTrue(Catalog(destination / "codex-toolbox").verify()["valid"])

    @unittest.skipUnless(shutil.which("git"), "Git unavailable")
    def test_refresh_creates_immutable_snapshot_without_changing_install(self):
        def git(*args):
            return subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, check=True).stdout.strip()
        git("init", "-b", "main")
        git("add", ".")
        git("-c", "user.name=Toolbox Test", "-c", "user.email=test@example.invalid", "commit", "-m", "fixture")
        git("remote", "add", "origin", "https://wrong-origin.example.invalid/repository.git")
        git("config", "url." + self.repo.as_posix() + ".insteadOf", Catalog(self.repo).marketplace_source)
        result = self.manager.refresh()
        self.assertEqual(result["commit"], git("rev-parse", "HEAD"))
        self.assertTrue(Catalog(result["snapshot_repo"]).verify()["valid"])
        self.assertFalse((self.home / "state.json").exists())


class ArtifactTests(unittest.TestCase):
    def test_public_catalog_excludes_local_echo(self):
        catalog = Catalog(ROOT)
        self.assertIn("toolbox-manager", catalog.plugins)
        self.assertIn("grill-me", catalog.plugins)
        self.assertNotIn("local-echo", catalog.plugins)
        self.assertNotIn("echo-service", catalog.services)
        native = read_json(ROOT / ".agents/plugins/marketplace.json")
        self.assertNotIn("local-echo", {item["name"] for item in native["plugins"]})
        with tempfile.TemporaryDirectory() as root:
            home = Path(root) / "unused-home"
            manager = Manager(ROOT, home)
            self.assertNotIn("local-echo", {item["id"] for item in manager.list()["plugins"]})
            with self.assertRaises(ToolboxError):
                manager.plan("local-echo")
            self.assertFalse(home.exists())


    def test_content_digest_uses_platform_independent_order(self):
        with tempfile.TemporaryDirectory() as root:
            values = {"Z.txt": b"first", "a.txt": b"second"}
            expected = hashlib.sha256()
            for name in sorted(values):
                (Path(root) / name).write_bytes(values[name])
                expected.update(name.encode() + b"\0")
                expected.update(hashlib.sha256(values[name]).digest())
            self.assertEqual(tree_digest(root), expected.hexdigest())

    def test_path_escape_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ["../outside", "/outside", "C:/outside", "a\\b"]:
                with self.subTest(name=name), self.assertRaises(ToolboxError): inside(root, name)

    def test_managed_root_alias_uses_directory_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "redirected-root"
            root.mkdir()
            child = root / "packages" / "item"
            child.parent.mkdir()
            child.write_text("fixture", encoding="utf-8")
            outside = base / "outside"
            outside.mkdir()
            fake_alias = base / "alias-root"
            original_resolve = Path.resolve
            original_samefile = os.path.samefile

            def simulated_resolve(path, *args, **kwargs):
                if path == fake_alias / "untrusted":
                    return outside
                if path.is_relative_to(fake_alias):
                    return original_resolve(root / path.relative_to(fake_alias), *args, **kwargs)
                result = original_resolve(path, *args, **kwargs)
                if result == root:
                    return fake_alias
                return result

            def simulated_samefile(left, right):
                if Path(left) == fake_alias:
                    return original_samefile(root, right)
                return original_samefile(left, right)

            with patch.object(Path, "resolve", simulated_resolve), patch(
                "toolbox.storage.os.path.samefile", side_effect=simulated_samefile
            ):
                self.assertEqual(inside(root, "packages/item"), child)
                self.assertEqual(inside(root, "packages/new"), child.parent / "new")
                with self.assertRaises(ToolboxError):
                    inside(root, "untrusted")

    def test_zip_traversal_link_reserved_name_and_duplicates(self):
        for names in [["../outside"], ["CON.txt"], ["name", "NAME"], ["a/file", "a/./file"], ["trailing. "], ["link"]]:
            with self.subTest(names=names), tempfile.TemporaryDirectory() as root:
                data = BytesIO()
                with zipfile.ZipFile(data, "w") as bundle:
                    for name in names:
                        entry = zipfile.ZipInfo(name)
                        if name == "link": entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                        bundle.writestr(entry, "payload")
                data.seek(0)
                with self.assertRaises(ToolboxError): safe_unzip(data, Path(root))

    def test_download_checksum_and_https_requirement(self):
        class Response(BytesIO):
            url = "https://example.invalid/artifact.zip"
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "file"
            payload = b"test artifact"
            with patch("toolbox.storage.urllib.request.urlopen", return_value=Response(payload)):
                download(Response.url, target, hashlib.sha256(payload).hexdigest())
            self.assertEqual(target.read_bytes(), payload)
            with patch("toolbox.storage.urllib.request.urlopen", return_value=Response(payload)):
                with self.assertRaises(ToolboxError): download(Response.url, target, "0" * 64)
            with self.assertRaises(ToolboxError): download("http://example.invalid/file", target, "0" * 64)


@unittest.skipUnless(os.environ.get("TOOLBOX_CODEX_EXE"), "Set TOOLBOX_CODEX_EXE for isolated native Codex integration")
class NativeCodexTests(unittest.TestCase):
    def test_native_registration_and_real_service(self):
        executable = str(Path(os.environ["TOOLBOX_CODEX_EXE"]).resolve())
        self.assertTrue(Path(executable).is_file())
        with tempfile.TemporaryDirectory(prefix="toolbox-native-") as root:
            base = Path(root)
            (base / "codex-config").mkdir()
            source = copy_test_repository(base / "source")
            manager = Manager(source, base / "toolbox-data")
            real_which = shutil.which
            def which(command):
                return executable if command == "codex" else real_which(command)
            with fixture_env({"CODEX_HOME": str(base / "codex-config")}), patch("toolbox.manager.shutil.which", side_effect=which):
                grill = manager.install("grill-me", register=True)
                self.assertEqual(grill["registration"]["status"], "registered", grill)
                cached = manager._codex(["plugin", "add", f"grill-me@{MARKET}", "--json"])
                for skill in ["grill-me", "grilling"]:
                    self.assertTrue((Path(cached["installedPath"]) / "skills" / skill / "SKILL.md").is_file())
                self.assertFalse((manager.home / "marketplace").exists())
                config = (base / "codex-config/config.toml").read_text(encoding="utf-8")
                self.assertIn(Catalog(source).marketplace_source, config)
                self.assertNotIn(LEGACY_MARKET, config)
                manager.install("local-echo", register=False)
                try:
                    manager.service("start", "echo-service")
                    self.assertTrue(manager.verify("local-echo")["services_healthy"])
                finally:
                    manager.service("stop", "echo-service")


if __name__ == "__main__":
    unittest.main()
