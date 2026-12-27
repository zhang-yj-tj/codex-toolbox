"""Exercise the batch against real local Git, without a production CLI or network."""
import json
import os
from pathlib import Path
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
from toolbox.manager import Manager, MARKET, LEGACY_MARKET
from toolbox.catalog import Catalog
from toolbox.storage import atomic_json, tree_digest
from toolbox.update_all import UpdateAll


@unittest.skipUnless(shutil.which("git"), "Git required")
class RealGitUpdateAllTests(unittest.TestCase):
    def test_actual_git_snapshot_transfer_and_batch_skip(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source, native, home, profile = [base / n for n in ("source", "native", "home", "profile")]
            profile.mkdir()
            origin = "https://example.invalid/owned-market.git"
            def git(root, *args):
                result = subprocess.run([shutil.which("git"), "-c", "safe.directory=" + root.as_posix(), "-c", "core.fsmonitor=false",
                                         "-c", "core.autocrlf=false", "-C", str(root), *args],
                                        capture_output=True, timeout=20,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf8", errors="replace"))
                return result.stdout.decode("utf8").strip()
            def release(version):
                atomic_json(source / "plugins/example/plugin.json", {"name": "example", "version": version})
                atomic_json(source / "catalog/catalog.json", {"schema_version": 1, "marketplace": MARKET,
                    "marketplace_source": origin, "plugins": [{"id": "example", "version": version,
                    "title": "示例", "description": "合成测试", "path": "plugins/example",
                    "sha256": tree_digest(source / "plugins/example"), "services": [],
                    "platforms": ["windows", "linux", "darwin"]}], "services": []})
                atomic_json(source / ".agents/plugins/marketplace.json", {"name": MARKET, "plugins": [
                    {"name": "example", "source": {"source": "local", "path": "plugins/example"}}]})
                template = source / "docs/templates/AGENTS.md"
                template.parent.mkdir(parents=True, exist_ok=True)
                template.write_bytes(("通用模板 " + version + "\n").encode("utf8"))
                git(source, "add", ".")
                git(source, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "commit", "-m", version)
                self.assertEqual(json.loads(git(source, "show", "HEAD:plugins/example/plugin.json"))["version"], version)
            source.mkdir()
            (source / ".gitattributes").write_bytes(b"* text eol=lf\n")
            git(source, "init", "-b", "main")
            release("1.0.0")
            native.mkdir()
            git(native, "init", "-b", "main")
            git(native, "fetch", str(source), "main")
            git(native, "checkout", "-B", "main", "FETCH_HEAD")
            git(native, "remote", "add", "origin", origin)
            git(source, "remote", "add", "origin", origin)
            git(source, "config", "url." + source.as_posix() + ".insteadOf", origin)
            old = profile / "plugins/cache" / MARKET / "example/1.0.0"
            shutil.copytree(source / "plugins/example", old)
            (profile / "AGENTS.md").write_bytes(b"old local rules\n")
            release("1.1.0")
            self.assertTrue(Catalog(source).verify()["valid"])
            latest = git(source, "rev-parse", "HEAD")
            rows = [{"name": "example", "version": "1.0.0", "installed": True, "enabled": True,
                     "pluginId": "example@" + MARKET, "marketplaceName": MARKET,
                     "marketplaceSource": {"sourceType": "git", "source": origin}}]
            calls = []
            def codex(manager, args):
                calls.append(args)
                if args[:2] == ["plugin", "list"]:
                    self.assertEqual(args[2], "--marketplace")
                    return {"installed": rows if args[3] == MARKET else []}
                if args[:3] == ["plugin", "marketplace", "list"]:
                    return {"marketplaces": [{"name": MARKET, "root": str(native),
                        "marketplaceSource": {"sourceType": "git", "source": origin}}]}
                if args[:2] == ["plugin", "add"]:
                    destination = profile / "plugins/cache" / MARKET / "example/1.1.0"
                    shutil.copytree(native / "plugins/example", destination)
                    rows[0]["version"] = "1.1.0"
                    return {**rows[0], "installedPath": str(destination)}
                raise AssertionError(args)
            with fixture_env({"CODEX_HOME": str(profile)}), \
                    patch.object(Manager, "_codex", autospec=True, side_effect=codex), \
                    patch("toolbox.update_all.installed_bridge", return_value=None):
                batch = UpdateAll(source, home)
                result = batch.run("real-git-first")
                self.assertEqual(result["state"], "completed", json.dumps(result))
                self.assertEqual(result["codex"]["commit"], latest)
                self.assertEqual(result["codex"]["items"][0]["state"], "updated")
                self.assertEqual(git(native, "rev-parse", "HEAD"), latest)
                self.assertEqual((profile / "AGENTS.md").read_bytes(), (source / "docs/templates/AGENTS.md").read_bytes())
                self.assertEqual(Path(result["agents"]["items"][0]["backup"]).read_bytes(), b"old local rules\n")
                before = len(calls)
                again = batch.run("real-git-second")
                self.assertEqual(again["state"], "completed")
                self.assertEqual(again["codex"]["items"][0]["state"], "already_current")
                self.assertEqual(calls[before:], [["plugin", "list", "--marketplace", MARKET, "--json"]])
                self.assertEqual(sum(args[:2] == ["plugin", "add"] for args in calls), 1)


if __name__ == "__main__":
    unittest.main()
