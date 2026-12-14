from pathlib import Path
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/mifblender"
spec = importlib.util.spec_from_file_location("mifblender_connector", PLUGIN / "main.py")
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)


class MifBlenderTests(unittest.TestCase):
    def test_generation_off_cannot_be_reenabled_by_inherited_environment(self):
        with patch.dict(os.environ, {"MIF_GENERATIVE": "on", "MIF_ALLOW_GENERATIVE": "1",
                                     "MIF_PREVIEW_BACKENDS": "web", "PYTHONPATH": "untrusted"}):
            env = entry.child_env()
        self.assertEqual(env["MIF_GENERATIVE"], "off")
        self.assertEqual(env["MIF_ALLOW_GENERATIVE"], "0")
        self.assertEqual(env["MIF_TOOL_PACKS"], "lean")
        self.assertEqual(env["MIF_PREVIEW_BACKENDS"], "")
        self.assertNotIn("PYTHONPATH", env)
        config = json.loads((PLUGIN / "mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(config["mcpServers"]["mifblender"]["env"]["MIF_GENERATIVE"], "off")

    def test_missing_runtime_does_not_download_or_modify_home(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "home"
            with patch.object(entry.subprocess, "call") as call, patch.object(entry.subprocess, "run") as run:
                with self.assertRaisesRegex(ValueError, "not prepared"):
                    entry.run_mcp(home)
            call.assert_not_called()
            run.assert_not_called()
            self.assertFalse(home.exists())

    def test_setup_is_scoped_to_selected_blender_and_never_client_configs(self):
        with tempfile.TemporaryDirectory() as directory:
            blender = Path(directory) / "a folder/blender.exe"
            blender.parent.mkdir()
            blender.touch()
            command = entry.setup_command(Path(directory) / "home", blender)
            self.assertIn("--no-clients", command)
            self.assertIn("--yes", command)
            self.assertEqual(command[command.index("--blender") + 1], str(blender.resolve()))
            self.assertNotIn("--clients", command)
            self.assertIn("--check", entry.setup_command(directory, blender, check=True))
            with patch.object(entry, "_prepare_runtime") as prepare:
                with self.assertRaises(ValueError):
                    entry.prepare(directory, Path(directory) / "missing.exe")
            prepare.assert_not_called()

    def test_hash_lock_matches_recorded_official_wheels_and_no_upstream_vendoring(self):
        metadata = json.loads((PLUGIN / "UPSTREAM.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["source_differences"], [])
        self.assertEqual(metadata["matched_source_files"], 297)
        rows = (PLUGIN / "requirements-win-py312.lock").read_text().splitlines()
        expected = {f"{r['name']}=={r['version']} --hash=sha256:{r['sha256']}" for r in metadata["wheel_records"]}
        self.assertEqual({r for r in rows if r and not r.startswith("#")}, expected)
        self.assertTrue(any(r.startswith("mifblender-mcp==1.5.5 ") for r in expected))
        self.assertFalse(list(PLUGIN.rglob("*.whl")))
        self.assertFalse((PLUGIN / "server.py").exists())
        self.assertIn("allow_implicit_invocation: true", (PLUGIN / "skills/control-blender/agents/openai.yaml").read_text(encoding="utf-8"))

    def test_prepared_runtime_is_reused_and_metadata_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(entry, "check_platform"), patch.object(entry, "status", return_value={"prepared": True}), \
                    patch.object(entry, "verify_runtime") as verify, patch.object(entry.venv, "EnvBuilder") as builder:
                result = entry.prepare_runtime(directory)
            self.assertFalse(result["changed"])
            verify.assert_called_once_with(directory)
            builder.assert_not_called()

    def test_failed_dependency_install_never_marks_runtime_ready(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(entry, "check_platform"), patch.object(entry.venv, "EnvBuilder"), \
                    patch.object(entry.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)) as run:
                with self.assertRaisesRegex(ValueError, "not marked ready"):
                    entry.prepare_runtime(directory)
            command = run.call_args.args[0]
            self.assertIn("--require-hashes", command)
            self.assertIn("--only-binary=:all:", command)
            self.assertIn("https://pypi.org/simple", command)
            self.assertFalse((entry.runtime(directory) / "ready.json").exists())

    def test_addon_failure_cannot_report_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            blender = Path(directory) / "blender.exe"
            blender.touch()
            with patch.object(entry, "_prepare_runtime", return_value={"changed": False}), \
                    patch.object(entry.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
                with self.assertRaisesRegex(ValueError, "add-on setup did not succeed"):
                    entry.prepare(directory, blender)

    def test_cli_plan_and_status_create_no_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "not-created"
            for action in ("plan", "status"):
                result = subprocess.run([sys.executable, "-B", str(PLUGIN / "main.py"), action, "--home", str(home)],
                                        capture_output=True, text=True, encoding="utf-8", timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["generative"], "off")
            self.assertFalse(home.exists())


if __name__ == "__main__":
    unittest.main()
