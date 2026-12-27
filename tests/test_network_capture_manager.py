"""The manager's fixed capture-readiness adapter uses verified native cache only."""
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
from toolbox.manager import Manager, MARKET, LEGACY_MARKET
from toolbox.storage import atomic_json, mutation_lock, tree_digest


class NetworkCaptureManagerTests(unittest.TestCase):
    def setUp(self):
        # Cache the real host platform before mocking subprocess.run; on
        # Windows Python may itself use a subprocess to read the OS version.
        platform.system()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.repo, self.home, self.codex_home = root / "repo", root / "manager", root / "codex"
        self.source = "https://market.example.invalid/toolbox.git"
        self.version = "0.2.0"
        self.plugin = self.repo / "plugins/network-capture"
        self.cache = self.codex_home / "plugins/cache" / MARKET / "network-capture" / self.version
        self.plugin.mkdir(parents=True)
        self.details = {"ready": False, "dependencies_ready": False, "next_action": "INSTALL_NPCAP",
                        "dependencies": {"npcap": {"state": "missing", "source": "synthetic"}}}
        atomic_json(self.plugin / "plugin.json", {"name": "network-capture", "version": self.version})
        # Runs as an actual isolated subprocess. It refuses any mutating CLI
        # argument and does not need external drivers or network access.
        (self.plugin / "main.py").write_text(
            "import json, pathlib, sys\n"
            "assert sys.argv[1:] == ['--dependency-status']\n"
            "assert pathlib.Path.cwd() == pathlib.Path(__file__).resolve().parent\n"
            f"print(json.dumps({self.details!r}))\n", encoding="utf-8")
        atomic_json(self.repo / "catalog/catalog.json", {
            "schema_version": 1, "marketplace": MARKET, "marketplace_source": self.source, "services": [],
            "plugins": [{"id": "network-capture", "version": self.version, "title": "Fixture",
                         "description": "Synthetic capture", "path": "plugins/network-capture",
                         "sha256": tree_digest(self.plugin), "services": [], "platforms": ["windows", "linux", "darwin"]}]})
        atomic_json(self.repo / ".agents/plugins/marketplace.json", {
            "name": MARKET, "plugins": [{"name": "network-capture",
                                          "source": {"source": "local", "path": "plugins/network-capture"}}]})
        self.manager = Manager(self.repo, self.home)
        self.enabled = True
        self.installed = False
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
        metadata = {"marketplaceSource": {"sourceType": "git", "source": self.source}}
        plugin = {"name": "network-capture", "marketplaceName": MARKET, "pluginId": f"network-capture@{MARKET}",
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

    def test_install_checks_verified_cache_after_releasing_the_mutation_lock(self):
        run = subprocess.run
        def probe(args, **kwargs):
            # Acquiring the same OS lock must succeed because the manager has
            # finished the native registration mutation before probing.
            with mutation_lock(self.home, timeout=0):
                return run(args, **kwargs)
        with patch("toolbox.manager.subprocess.run", side_effect=probe) as process:
            result = self.manager.install("network-capture")
        self.assertEqual(result["registration"]["status"], "registered")
        readiness = result["registration"]["capture_readiness"]
        self.assertFalse(readiness["ready"])
        self.assertTrue(readiness["native_install_verified"])
        self.assertEqual(readiness["details"], self.details)
        self.assertEqual(readiness["component_next_action"], "INSTALL_NPCAP")
        expected = [sys.executable, "-B", str(self.cache / "main.py"), "--dependency-status"]
        self.assertEqual(process.call_args.args[0], expected)
        self.assertEqual(readiness["preparation_ui_argv"], [*expected[:-1], "--gui"])
        self.assertTrue(self.manager.state()["plugins"]["network-capture"]["native_registered"])

    def test_read_only_discovery_and_prepare_only_never_execute_component(self):
        with patch("toolbox.manager.subprocess.run") as process:
            self.manager.list();self.manager.doctor();self.manager.plan("network-capture")
            result = self.manager.install("network-capture", register=False)
            self.assertEqual(result["registration"], {"status": "not_requested"})
            self.assertEqual(self.calls, [])
            self.assertEqual(self.manager.verify("network-capture")["capture_readiness"]["status"], "native_unverified")
            process.assert_not_called()

    def test_fresh_install_cannot_probe_marketplace_source_as_native_cache(self):
        self.source_receipt = True
        with patch("toolbox.manager.subprocess.run") as process:
            result = self.manager.install("network-capture")
            self.assertEqual(result["registration"]["status"], "pending")
            self.assertIsNone(result["registration"]["capture_readiness"]["ready"])
            process.assert_not_called()

    def test_verify_and_register_recheck_enabled_cache_and_digest(self):
        self.manager.install("network-capture")
        self.enabled = False
        with patch("toolbox.manager.subprocess.run") as process:
            self.assertEqual(self.manager.verify("network-capture")["capture_readiness"]["status"], "native_unverified")
            process.assert_not_called()
        self.enabled = True
        with patch("toolbox.manager.subprocess.run", return_value=subprocess.CompletedProcess([], 0,
                    json.dumps({"ready": True, "dependencies_ready": True, "next_action": "READY"}), "")) as process:
            registered = self.manager.register("network-capture")
            verified = self.manager.verify("network-capture")
            self.assertEqual(registered["native_action"], "reused_verified_installation")
            self.assertTrue(registered["capture_readiness"]["ready"])
            self.assertTrue(verified["capture_readiness"]["ready"])
            self.assertNotIn("preparation_ui_argv", verified["capture_readiness"])
            self.assertEqual(process.call_count, 2)
        (self.cache / "main.py").write_text("raise AssertionError('tampered')", encoding="utf-8")
        with patch("toolbox.manager.subprocess.run") as process:
            self.assertEqual(self.manager.verify("network-capture")["capture_readiness"]["status"], "native_unverified")
            process.assert_not_called()

    def test_probe_failure_and_detection_pending_are_distinct_from_registration(self):
        self.manager.install("network-capture")
        for response in (subprocess.TimeoutExpired("dependency-status", 60), subprocess.CompletedProcess([], 1, "", "fixture"),
                         subprocess.CompletedProcess([], 0, "invalid JSON", "")):
            with self.subTest(response=type(response).__name__), patch("toolbox.manager.subprocess.run", side_effect=[response]):
                verified = self.manager.verify("network-capture")
                self.assertTrue(verified["native_registered"])
                self.assertEqual(verified["capture_readiness"]["status"], "probe_failed")
                self.assertIsNone(verified["capture_readiness"]["ready"])
        details = {"ready": False, "dependencies_ready": True, "next_action": "DETECT_INTERFACES"}
        with patch("toolbox.manager.subprocess.run", return_value=subprocess.CompletedProcess([], 0, json.dumps(details), "")):
            result = self.manager.verify("network-capture")
        self.assertEqual(result["capture_readiness"]["status"], "detection_pending")
        self.assertTrue(result["capture_readiness"]["dependencies_ready"])
        self.assertEqual(result["capture_readiness"]["component_next_action"], "DETECT_INTERFACES")
        with patch("toolbox.cli.dispatch", return_value=result), patch("sys.stdout", io.StringIO()):
            self.assertEqual(main(["--repo", str(self.repo), "--home", str(self.home), "verify", "network-capture"]), 3)

    def test_redirected_native_cache_is_not_executed(self):
        self.manager.install("network-capture")
        redirected = self.codex_home / "redirected"
        self.cache.rename(redirected)
        try:
            self.cache.symlink_to(redirected, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"Directory links are unavailable: {error}")
        with patch("toolbox.manager.subprocess.run") as process:
            self.assertEqual(self.manager.verify("network-capture")["capture_readiness"]["status"], "native_unverified")
            process.assert_not_called()


if __name__ == "__main__":
    unittest.main()
