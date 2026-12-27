from pathlib import Path
from unittest.mock import patch
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "plugins/toolbox-manager"
sys.path.insert(0, str(PACKAGE))
from toolbox.agents import AgentsManager, read_merged_file, sha256
from toolbox.cli import dispatch, parser
from toolbox.storage import ToolboxError


class AgentsManagerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        self.dev = self.repo / "AGENTS.md"
        self.dev.write_bytes(b"Repository development rules\n")
        self.template = self.repo / "docs/templates/AGENTS.md"
        self.template.parent.mkdir(parents=True)
        self.template.write_bytes("# Shared template\n通用规则\n".encode("utf-8"))
        self.codex = self.base / "codex-home"
        self.local = self.codex / "AGENTS.md"
        self.manager_home = self.base / "toolbox-home"
        self.enterContext(fixture_env({"CODEX_HOME": str(self.codex), "TOOLBOX_HOME": str(self.manager_home)}))
        self.manager = AgentsManager(self.repo)

    def set_local(self, content):
        self.local.parent.mkdir(parents=True, exist_ok=True)
        self.local.write_bytes(content)

    def backup_paths(self):
        return list((self.codex / ".toolbox-agents/backups").glob("*.md"))

    def test_missing_local_status_and_preview_are_read_only_and_apply_creates(self):
        state = self.manager.status()
        self.assertEqual(state["state"], "local_missing")
        self.assertEqual(state["template"]["sha256"], sha256(self.template.read_bytes()))
        self.assertEqual(state["local"]["path"], str(self.local))
        self.assertEqual(state["development_rules_path"], str(self.dev))
        preview = self.manager.preview()
        self.assertIn("+通用规则", preview["diff"])
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.manager_home.exists())
        result = self.manager.apply(preview["preview_id"])
        self.assertTrue(result["changed"])
        self.assertIsNone(result["backup"])
        self.assertEqual(self.local.read_bytes(), self.template.read_bytes())
        self.assertEqual(self.dev.read_bytes(), b"Repository development rules\n")
        self.assertFalse(self.manager_home.exists())

    def test_merge_preserves_raw_old_bytes_and_distinguishes_template(self):
        old = b"\xef\xbb\xbf# Private rule\r\n"
        self.set_local(old)
        proposed = old + self.template.read_bytes()
        preview = self.manager.preview(proposed)
        self.assertEqual(preview["mode"], "merge")
        self.assertIn("merged/AGENTS.md", preview["diff"])
        result = self.manager.apply(preview["preview_id"], proposed)
        self.assertEqual(self.local.read_bytes(), proposed)
        self.assertEqual(Path(result["backup"]).read_bytes(), old)
        self.assertEqual(self.backup_paths(), [Path(result["backup"])])
        self.assertEqual(result["state"], "different")
        self.assertEqual(self.template.read_bytes(), "# Shared template\n通用规则\n".encode("utf-8"))

    def test_noop_creates_no_manager_state_or_backup(self):
        self.set_local(self.template.read_bytes())
        preview = self.manager.preview()
        self.assertEqual(preview["diff"], "")
        result = self.manager.apply(preview["preview_id"])
        self.assertFalse(result["changed"])
        self.assertIsNone(result["backup"])
        self.assertFalse((self.codex / ".toolbox-agents").exists())
        self.assertFalse(self.manager_home.exists())

    def test_stale_token_retry_is_nonmutating_fresh_preview_is_noop(self):
        self.set_local(b"# Old\n")
        preview = self.manager.preview()
        self.manager.apply(preview["preview_id"])
        with self.assertRaisesRegex(ToolboxError, "preview no longer matches"):
            self.manager.apply(preview["preview_id"])
        self.assertEqual(len(self.backup_paths()), 1)
        current = self.manager.preview()
        self.assertFalse(self.manager.apply(current["preview_id"])["changed"])
        self.assertEqual(len(self.backup_paths()), 1)

    def test_pre_apply_detects_manual_edit_to_local(self):
        self.set_local(b"# Before\n")
        preview = self.manager.preview()
        self.local.write_bytes(b"# Manual edit\n")
        with self.assertRaisesRegex(ToolboxError, "preview no longer matches"):
            self.manager.apply(preview["preview_id"])
        self.assertEqual(self.local.read_bytes(), b"# Manual edit\n")
        self.assertFalse((self.codex / ".toolbox-agents").exists())

    def test_pre_apply_detects_template_and_merge_changes_and_mode_mismatch(self):
        self.set_local(b"# Local\n")
        merged = self.base / "merged.md"
        merged.write_bytes(b"# Reviewed merge\n")
        preview = self.manager.preview(read_merged_file(merged))
        merged.write_bytes(b"# Changed since preview\n")
        for candidate in (None, read_merged_file(merged)):
            with self.assertRaisesRegex(ToolboxError, "preview no longer matches"):
                self.manager.apply(preview["preview_id"], candidate)
        template_preview = self.manager.preview()
        self.template.write_bytes(b"# Different template\n")
        with self.assertRaisesRegex(ToolboxError, "preview no longer matches"):
            self.manager.apply(template_preview["preview_id"])
        self.assertEqual(self.local.read_bytes(), b"# Local\n")
        self.assertFalse((self.codex / ".toolbox-agents").exists())

    def test_readback_and_backup_on_atomic_replace_failure(self):
        self.set_local(b"# Private\r\n")
        preview = self.manager.preview()
        with patch("toolbox.agents.os.replace", side_effect=PermissionError("fixture failure")):
            with self.assertRaisesRegex(ToolboxError, "write failed"):
                self.manager.apply(preview["preview_id"])
        self.assertEqual(self.local.read_bytes(), b"# Private\r\n")
        self.assertEqual([path.read_bytes() for path in self.backup_paths()], [b"# Private\r\n"])
        self.assertEqual(list(self.codex.glob(".agents-writing-*")), [])

    def test_recheck_detects_manual_edit_during_staging(self):
        self.set_local(b"# Original\n")
        preview = self.manager.preview()
        original_review = self.manager._reviewed
        checks = 0

        def reviewed(token, merged):
            nonlocal checks
            checks += 1
            if checks == 3:
                self.local.write_bytes(b"# External edit during staging\n")
            return original_review(token, merged)

        with patch.object(self.manager, "_reviewed", side_effect=reviewed):
            with self.assertRaisesRegex(ToolboxError, "preview no longer matches"):
                self.manager.apply(preview["preview_id"])
        self.assertEqual(self.local.read_bytes(), b"# External edit during staging\n")
        self.assertEqual([path.read_bytes() for path in self.backup_paths()], [b"# Original\n"])
        self.assertEqual(list(self.codex.glob(".agents-writing-*")), [])

    def test_missing_target_concurrent_creation_is_never_replaced(self):
        preview = self.manager.preview()
        operation = "rename" if os.name == "nt" else "link"
        original = getattr(os, operation)

        def create_race(stage, target):
            target.write_bytes(b"# Concurrent creation\n")
            return original(stage, target)

        with patch("toolbox.agents.os." + operation, side_effect=create_race):
            with self.assertRaisesRegex(ToolboxError, "write failed"):
                self.manager.apply(preview["preview_id"])
        self.assertEqual(self.local.read_bytes(), b"# Concurrent creation\n")
        self.assertEqual(self.backup_paths(), [])

    def test_unavailable_source_and_invalid_utf8_or_directory_are_reported(self):
        self.assertEqual(AgentsManager(None).status()["template"]["state"], "unavailable")
        self.assertIsNone(AgentsManager(None).preview()["preview_id"])
        self.set_local(b"\xff")
        self.assertEqual(self.manager.status()["local"]["state"], "invalid")
        self.assertIsNone(self.manager.preview()["preview_id"])
        self.local.unlink()
        self.local.mkdir()
        self.assertEqual(self.manager.status()["local"]["state"], "invalid")
        self.template.unlink()
        self.assertEqual(self.manager.status()["template"]["state"], "missing")
        with self.assertRaises(ToolboxError):
            self.manager.apply("arbitrary")
        self.assertFalse((self.codex / ".toolbox-agents").exists())

    def test_invalid_merge_and_source_bytes_cannot_be_written(self):
        self.set_local(b"# Valid local")
        merged = self.base / "invalid.md"
        merged.write_bytes(b"\xff")
        with self.assertRaisesRegex(ToolboxError, "valid UTF-8"):
            read_merged_file(merged)
        self.template.write_bytes(b"\xff")
        self.assertEqual(self.manager.status()["template"]["state"], "invalid")
        self.assertIsNone(self.manager.preview()["preview_id"])
        self.assertEqual(self.local.read_bytes(), b"# Valid local")

    def _directory_link(self, path, destination):
        try:
            path.symlink_to(destination, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                self.skipTest("Directory links not available")
            result = subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", str(path), str(destination)],
                capture_output=True,
            )
            if result.returncode:
                self.skipTest("Directory symlink or junction creation not available")

    def test_reparsepoint_in_source_ancestor_is_rejected(self):
        real = self.base / "actual-template-directory"
        self.template.parent.rename(real)
        self._directory_link(self.template.parent, real)
        self.assertEqual(self.manager.status()["template"]["state"], "invalid")
        self.assertIsNone(self.manager.preview()["preview_id"])
        self.assertFalse(self.codex.exists())

    def test_reparsepoint_in_global_directory_is_rejected(self):
        real = self.base / "actual-home"
        real.mkdir()
        (real / "AGENTS.md").write_bytes(b"# Real file\n")
        self._directory_link(self.codex, real)
        self.assertEqual(self.manager.status()["local"]["state"], "invalid")
        with self.assertRaises(ToolboxError):
            self.manager.apply("arbitrary")
        self.assertEqual((real / "AGENTS.md").read_bytes(), b"# Real file\n")
        self.assertFalse((real / ".toolbox-agents").exists())

    def test_backup_directory_reparsepoint_is_rejected(self):
        self.set_local(b"# Local\n")
        backup = self.codex / ".toolbox-agents/backups"
        backup.parent.mkdir()
        outside = self.base / "outside"
        outside.mkdir()
        self._directory_link(backup, outside)
        preview = self.manager.preview()
        with self.assertRaisesRegex(ToolboxError, "Linked paths"):
            self.manager.apply(preview["preview_id"])
        self.assertEqual(self.local.read_bytes(), b"# Local\n")
        self.assertEqual(list(outside.iterdir()), [])

    def test_global_path_inside_repo_is_never_modified(self):
        with fixture_env({"CODEX_HOME": str(self.repo)}):
            manager = AgentsManager(self.repo)
            self.assertEqual(manager.status()["local"]["state"], "invalid")
            with self.assertRaises(ToolboxError):
                manager.apply("arbitrary")
        self.assertEqual(self.dev.read_bytes(), b"Repository development rules\n")

    def test_cli_platform_selection_is_independent_and_home_is_not_codex_home(self):
        args = parser(True).parse_args(["--platform", "antigravity", "--repo", str(self.repo), "--home", str(self.manager_home), "agents", "status"])
        with patch("toolbox.antigravity.AntigravityManager", side_effect=AssertionError("must not initialize AGY")):
            result = dispatch(args)
        self.assertEqual(result["local"]["path"], str(self.local))
        self.assertFalse(self.manager_home.exists())
        self.assertFalse(self.codex.exists())

    def test_package_standalone_cli_json_preview_and_explicit_apply(self):
        copied = self.base / "standalone-manager"
        shutil.copytree(PACKAGE, copied, ignore=shutil.ignore_patterns("__pycache__"))

        def command(*args, expected=0):
            completed = subprocess.run([sys.executable, "-B", str(copied / "main.py"), *args],
                                       capture_output=True, encoding="utf-8", check=False)
            self.assertEqual(completed.returncode, expected, completed.stderr + completed.stdout)
            return json.loads(completed.stdout)

        status = command("agents", "status")["result"]
        self.assertEqual(status["template"]["state"], "unavailable")
        self.assertIsNone(command("agents", "diff", expected=3)["result"]["preview_id"])
        args = ("--repo", str(self.repo), "--home", str(self.manager_home), "--json", "agents")
        preview = command(*args, "diff")["result"]
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.manager_home.exists())
        command(*args, "apply", "--preview-id", preview["preview_id"], expected=1)
        self.assertFalse(self.codex.exists())
        success = command(*args, "apply", "--replace", "--preview-id", preview["preview_id"])
        self.assertTrue(success["ok"])
        self.assertTrue(success["result"]["changed"])
        self.assertEqual(self.local.read_bytes(), self.template.read_bytes())
        self.assertFalse(self.manager_home.exists())


if __name__ == "__main__":
    unittest.main()
