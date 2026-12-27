"""Exercise isolated-browser onboarding through verified installed cache only."""
from pathlib import Path
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/toolbox-manager"))
from toolbox.cli import main
from toolbox.gui import browser_onboarding_text
from toolbox.manager import Manager, MARKET, LEGACY_MARKET
from toolbox.storage import atomic_json, mutation_lock, tree_digest


class BrowserOnboardingManagerTests(unittest.TestCase):
    def setUp(self):
        platform.system()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.repo, self.home, self.codex_home = root / "repo", root / "manager", root / "codex"
        self.source = "https://market.example.invalid/toolbox.git"
        self.version = "0.1.6"
        self.plugin = self.repo / "plugins/isolated-browser"
        self.cache = self.codex_home / "plugins/cache" / MARKET / "isolated-browser" / self.version
        self.plugin.mkdir(parents=True)
        self.details = {"state": "selection_required",
                        "detected_browsers": [{"id": "chrome", "display_name": "Google Chrome", "installed": True, "supported": True},
                                              {"id": "edge", "display_name": "Microsoft Edge", "installed": True, "supported": True},
                                              {"id": "brave", "display_name": "Brave", "installed": False, "supported": False}],
                        "selected_browsers": [], "extension_version": "1.2.0", "connected_sources_count": 0,
                        "verification_ready": False,
                        "verification": {"state": "pending", "verification_ready": False, "sources": [], "counts": {}},
                        "manual_install_required": True, "next_action": "SELECT_BROWSERS"}
        atomic_json(self.plugin / "plugin.json", {"name": "isolated-browser", "version": self.version})
        # Only the fixed status argument works. No setup window, registry or
        # browser profile is touched by this actual fixture subprocess.
        (self.plugin / "main.py").write_text(
            "import json, pathlib, sys\n"
            "assert sys.argv[1:] == ['--json', 'onboarding-status']\n"
            "assert pathlib.Path.cwd() == pathlib.Path(__file__).resolve().parent\n"
            f"print(json.dumps({self.details!r}))\n", encoding="utf-8")
        atomic_json(self.repo / "catalog/catalog.json", {
            "schema_version": 1, "marketplace": MARKET, "marketplace_source": self.source, "services": [],
            "plugins": [{"id": "isolated-browser", "version": self.version, "title": "Fixture",
                         "description": "Synthetic browser", "path": "plugins/isolated-browser",
                         "sha256": tree_digest(self.plugin), "services": [], "platforms": ["windows", "linux", "darwin"]}]})
        atomic_json(self.repo / ".agents/plugins/marketplace.json", {
            "name": MARKET, "plugins": [{"name": "isolated-browser",
                                          "source": {"source": "local", "path": "plugins/isolated-browser"}}]})
        self.manager = Manager(self.repo, self.home)
        self.enabled = True
        self.installed = False
        self.reported_source = self.source
        self.source_receipt = False
        self.calls = []
        self.enterContext(fixture_env({"CODEX_HOME": str(self.codex_home)}))
        refresh = patch.object(self.manager, "_refresh_market_source", return_value="a" * 40)
        refresh.start()
        self.addCleanup(refresh.stop)
        native = patch.object(self.manager, "_codex", side_effect=self.native)
        native.start()
        self.addCleanup(native.stop)

    def native(self, args):
        self.calls.append(args)
        metadata = {"marketplaceSource": {"sourceType": "git", "source": self.reported_source}}
        plugin = {"name": "isolated-browser", "marketplaceName": MARKET, "pluginId": f"isolated-browser@{MARKET}",
                  "version": self.version, "installed": self.installed, "enabled": self.enabled, **metadata}
        if args[:2] == ["plugin", "list"] and LEGACY_MARKET in args:
            return {"installed": []}
        if args[:2] == ["plugin", "list"]:
            return {"installed": [plugin] if self.installed else []}
        if args[:3] == ["plugin", "marketplace", "list"]:
            return {"marketplaces": [{"name": MARKET, "root": str(self.repo), **metadata}]}
        if args[:2] == ["plugin", "add"]:
            shutil.copytree(self.plugin, self.cache)
            self.installed = True
            return {**plugin, "installedPath": str(self.plugin if self.source_receipt else self.cache)}
        self.fail(f"Unexpected Codex operation: {args}")

    def test_first_install_returns_conversation_handoff_outside_lock(self):
        run = subprocess.run
        def probe(args, **kwargs):
            with mutation_lock(self.home, timeout=0):
                return run(args, **kwargs)
        with patch("toolbox.manager.subprocess.run", side_effect=probe) as process:
            result = self.manager.install("isolated-browser")
        self.assertEqual(result["registration"]["status"], "registered")
        onboarding = result["registration"]["browser_onboarding"]
        self.assertFalse(onboarding["ready"])
        self.assertTrue(onboarding["native_install_verified"])
        self.assertEqual(onboarding["detected_browsers"], self.details["detected_browsers"])
        self.assertEqual(onboarding["state"], "selection_required")
        self.assertEqual(onboarding["component_next_action"], "SELECT_BROWSERS")
        expected = [sys.executable, "-B", str(self.cache / "main.py"), "--json", "onboarding-status"]
        self.assertEqual(process.call_args.args[0], expected)
        self.assertEqual(process.call_args.kwargs["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(onboarding["prepare_argv"], [*expected[:-1], "prepare-native"])
        self.assertEqual(onboarding["verify_sources_argv"], [*expected[:-1], "verify-sources"])
        self.assertFalse(onboarding["connection_ready"])
        self.assertFalse(onboarding["verification_ready"])
        self.assertNotIn("setup_entry", onboarding)
        self.assertNotIn("manual_setup_argv", onboarding)
        self.assertTrue(self.manager.state()["plugins"]["isolated-browser"]["native_registered"])
        with patch("toolbox.cli.dispatch", return_value=result), patch("sys.stdout", io.StringIO()):
            self.assertEqual(main(["--repo", str(self.repo), "--home", str(self.home), "install", "isolated-browser"]), 3)

    def test_manager_does_not_probe_on_discovery_or_prepare_only(self):
        with patch("toolbox.manager.subprocess.run") as process:
            self.manager.list()
            self.manager.doctor()
            self.manager.plan("isolated-browser")
            result = self.manager.install("isolated-browser", register=False)
            self.assertEqual(result["registration"], {"status": "not_requested"})
            self.assertEqual(self.calls, [])
            self.assertEqual(self.manager.verify("isolated-browser")["browser_onboarding"]["state"], "native_unverified")
            process.assert_not_called()

    def test_source_receipt_cannot_execute_marketplace_copy(self):
        self.source_receipt = True
        with patch("toolbox.manager.subprocess.run") as process:
            result = self.manager.install("isolated-browser")
            self.assertEqual(result["registration"]["status"], "pending")
            self.assertIsNone(result["registration"]["browser_onboarding"]["ready"])
            process.assert_not_called()

    def test_reused_native_install_rechecks_extension_without_reinstall(self):
        self.manager.install("isolated-browser")
        ready = {**self.details, "state": "ready", "selected_browsers": ["chrome", "edge"],
                 "connected_sources_count": 2, "manual_install_required": False, "next_action": "READY",
                 "verification_ready": True,
                 "verification": {"state": "ready", "verification_ready": True, "counts": {"verified": 2},
                                  "sources": [{"state": "verified", "source_id": "1", "label": "Chrome", "browser": "chrome"},
                                              {"state": "verified", "source_id": "2", "label": "Edge", "browser": "edge"}]}}
        with patch("toolbox.manager.subprocess.run", return_value=subprocess.CompletedProcess([], 0, json.dumps(ready), "")) as process:
            registered = self.manager.register("isolated-browser")
            verified = self.manager.verify("isolated-browser")
            self.assertEqual(registered["native_action"], "reused_verified_installation")
            self.assertTrue(registered["browser_onboarding"]["ready"])
            self.assertTrue(registered["browser_onboarding"]["connection_ready"])
            self.assertTrue(registered["browser_onboarding"]["verification_ready"])
            self.assertTrue(verified["browser_onboarding"]["ready"])
            self.assertEqual(process.call_count, 2)
        self.assertEqual(sum(args[:2] == ["plugin", "add"] for args in self.calls), 1)
        with patch("toolbox.cli.dispatch", return_value=verified), patch("sys.stdout", io.StringIO()):
            self.assertEqual(main(["--repo", str(self.repo), "--home", str(self.home), "verify", "isolated-browser"]), 0)

    def test_verification_rejects_disabled_wrong_source_and_modified_cache(self):
        self.manager.install("isolated-browser")
        self.enabled = False
        with patch("toolbox.manager.subprocess.run") as process:
            self.assertEqual(self.manager.verify("isolated-browser")["browser_onboarding"]["state"], "native_unverified")
            process.assert_not_called()
        self.enabled = True
        self.reported_source = "https://wrong.invalid/toolbox.git"
        with patch("toolbox.manager.subprocess.run") as process:
            self.assertEqual(self.manager.verify("isolated-browser")["browser_onboarding"]["state"], "native_unverified")
            process.assert_not_called()
        self.reported_source = self.source
        (self.cache / "main.py").write_text("raise AssertionError('tampered')", encoding="utf-8")
        with patch("toolbox.manager.subprocess.run") as process:
            self.assertEqual(self.manager.verify("isolated-browser")["browser_onboarding"]["state"], "native_unverified")
            process.assert_not_called()

    def test_probe_failure_and_waiting_extension_are_reported_separately(self):
        self.manager.install("isolated-browser")
        responses = (subprocess.TimeoutExpired("onboarding-status", 60),
                     subprocess.CompletedProcess([], 1, "", "fixture"),
                     subprocess.CompletedProcess([], 0, "invalid JSON", ""),
                     subprocess.CompletedProcess([], 0, json.dumps({"state": "ready"}), ""),
                     subprocess.CompletedProcess([], 0, json.dumps({**self.details, "state": []}), ""),
                     subprocess.CompletedProcess([], 0, json.dumps({**self.details, "state": "ready"}), ""))
        for response in responses:
            with self.subTest(response=response), patch("toolbox.manager.subprocess.run", side_effect=[response]):
                verified = self.manager.verify("isolated-browser")
                self.assertTrue(verified["native_registered"])
                self.assertIsNone(verified["browser_onboarding"]["ready"])
                self.assertEqual(verified["browser_onboarding"]["state"], "probe_failed")
                self.assertNotIn("setup_argv", verified["browser_onboarding"])
        waiting = {**self.details, "state": "awaiting_extension", "selected_browsers": ["chrome", "edge"]}
        with patch("toolbox.manager.subprocess.run", return_value=subprocess.CompletedProcess([], 0, json.dumps(waiting), "")):
            verified = self.manager.verify("isolated-browser")
        self.assertTrue(verified["native_registered"])
        self.assertEqual(verified["browser_onboarding"]["state"], "awaiting_extension")
        self.assertEqual(verified["browser_onboarding"]["selected_browsers"], ["chrome", "edge"])
        with patch("toolbox.cli.dispatch", return_value=verified), patch("sys.stdout", io.StringIO()):
            self.assertEqual(main(["--repo", str(self.repo), "--home", str(self.home), "verify", "isolated-browser"]), 3)

    def test_connected_sources_pending_empty_and_failed_verification_are_partial(self):
        self.manager.install("isolated-browser")
        for verifier_state, source_state in (("pending", "pending"), ("empty", "empty"),
                                             ("partial", "partial"), ("failed", "failed")):
            with self.subTest(state=verifier_state):
                connected = {**self.details, "state": "ready", "selected_browsers": ["chrome"],
                             "connected_sources_count": 1, "manual_install_required": False,
                             "verification": {"state": verifier_state, "verification_ready": False, "counts": {source_state: 1},
                                              "sources": [{"source_id": "1", "label": "Chrome profile", "state": source_state}]}}
                with patch("toolbox.manager.subprocess.run", return_value=subprocess.CompletedProcess([], 0, json.dumps(connected), "")) as process:
                    result = self.manager.verify("isolated-browser")
                    self.assertEqual(process.call_count, 1)
                    self.assertEqual(process.call_args.args[0][-1], "onboarding-status")
                onboarding = result["browser_onboarding"]
                self.assertTrue(onboarding["connection_ready"])
                self.assertFalse(onboarding["verification_ready"])
                self.assertFalse(onboarding["ready"])
                self.assertEqual(onboarding["verification"]["state"], verifier_state)
                self.assertIn("Chrome profile", browser_onboarding_text(onboarding))
                with patch("toolbox.cli.dispatch", return_value=result), patch("sys.stdout", io.StringIO()):
                    self.assertEqual(main(["--repo", str(self.repo), "--home", str(self.home), "verify", "isolated-browser"]), 3)

    def test_unavailable_browser_and_older_probe_are_distinct(self):
        self.manager.install("isolated-browser")
        missing = {**self.details, "state": "browser_unavailable", "detected_browsers": [],
                   "manual_install_required": False}
        with patch("toolbox.manager.subprocess.run", return_value=subprocess.CompletedProcess([], 0, json.dumps(missing), "")):
            onboarding = self.manager.verify("isolated-browser")["browser_onboarding"]
            self.assertEqual(onboarding["state"], "browser_unavailable")
            self.assertFalse(onboarding["ready"])
            self.assertIn("未发现支持", browser_onboarding_text(onboarding))
        prepared = {**self.manager.state()["plugins"]["isolated-browser"], "version": "0.1.5"}
        with (patch.object(self.manager, "_verified_native_install", return_value=str(self.cache)),
              patch("toolbox.manager.subprocess.run") as process):
            self.assertEqual(self.manager._browser_onboarding(prepared)["state"], "probe_unsupported")
            process.assert_not_called()

    def test_redirected_cache_cannot_execute_component(self):
        self.manager.install("isolated-browser")
        redirected = self.codex_home / "redirected"
        self.cache.rename(redirected)
        try:
            self.cache.symlink_to(redirected, target_is_directory=True)
        except OSError as error:
            if os.name != "nt":
                self.skipTest(f"Directory links are unavailable: {error}")
            # Test the equivalent Windows junction without admin symlink
            # privileges. Both targets are within this temporary fixture.
            result = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(self.cache), str(redirected)],
                                    capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                self.skipTest("Directory symlink and junction creation are unavailable")
        with patch("toolbox.manager.subprocess.run") as process:
            self.assertEqual(self.manager.verify("isolated-browser")["browser_onboarding"]["state"], "native_unverified")
            process.assert_not_called()

    def test_gui_handoff_shows_multiple_choices_extension_paths_and_no_setup_window(self):
        result = self.manager.install("isolated-browser")
        guide = browser_onboarding_text(result["registration"]["browser_onboarding"])
        self.assertIn("在对话中选择", guide)
        self.assertIn("可多选", guide)
        self.assertIn("Google Chrome · 未选择", guide)
        self.assertIn("Microsoft Edge · 未选择", guide)
        self.assertIn("Brave · 未检测到", guide)
        self.assertIn("无需复制手动配对资料", guide)
        self.assertNotIn("设置窗口", guide)
        extension = str(self.home / "persistent-extension")
        waiting = {**self.details, "state": "awaiting_extension", "selected_browsers": ["chrome", "edge"],
                   "detected_browsers": [{**row, "native_ready": True, "extension_path": extension,
                                          "install_instructions": "扩展管理页加载目录"}
                                         for row in self.details["detected_browsers"]]}
        with patch("toolbox.manager.subprocess.run", return_value=subprocess.CompletedProcess([], 0, json.dumps(waiting), "")):
            guide = browser_onboarding_text(self.manager.verify("isolated-browser")["browser_onboarding"])
        self.assertIn("扩展安装目录 " + extension, guide)
        self.assertIn("逐来源验证 Cookie 导入", guide)


if __name__ == "__main__":
    unittest.main()
