"""Update-all integration tests with private repository, cache, bridge and profile."""
from pathlib import Path
import shutil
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
from toolbox.agents import AgentsManager
from toolbox.antigravity import Bridge, NATIVE_SCHEMA
from toolbox.catalog import Catalog
from toolbox.manager import Manager, MARKET, LEGACY_MARKET
from toolbox.storage import ToolboxError, atomic_json, mutation_lock, read_json, tree_digest
from toolbox.update_all import UpdateAll


class UpdateAllTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.base = Path(temp)
        self.repo = self.base / "checkout"
        self.home = self.base / "toolbox"
        self.profile = self.base / "codex"
        self.profile.mkdir()
        self.enterContext(fixture_env({"CODEX_HOME": str(self.profile)}))
        self.template = self.repo / "docs/templates/AGENTS.md"
        self.template.parent.mkdir(parents=True)
        self.template.write_bytes("完整模板\n".encode())
        self.local = self.profile / "AGENTS.md"
        self.local.write_bytes(self.template.read_bytes())
        self.rows = []
        self.packages = []
        self.origin = "https://example.invalid/test.git"
        for key in ("first", "second", "toolbox-manager", "never-installed"):
            path = self.repo / "plugins" / key
            atomic_json(path / "plugin.json", {"name": key, "version": "1.0.0"})
            self.packages.append({"id": key, "version": "1.0.0", "title": key, "description": key,
                                  "services": [], "platforms": ["windows", "linux", "darwin"],
                                  "path": "plugins/" + key, "sha256": tree_digest(path)})
            if key != "never-installed":
                shutil.copytree(path, self.cache(key))
                self.rows.append({"name": key, "marketplaceName": MARKET, "installed": True, "enabled": True,
                                  "version": "1.0.0", "pluginId": key + "@" + MARKET,
                                  "marketplaceSource": {"sourceType": "git", "source": self.origin}})
        atomic_json(self.repo / "catalog/catalog.json", {"schema_version": 1, "marketplace": MARKET,
                    "marketplace_source": self.origin, "plugins": self.packages, "services": []})
        atomic_json(self.repo / ".agents/plugins/marketplace.json", {"name": MARKET, "plugins": [
            {"name": p["id"], "source": {"source": "local", "path": p["path"]}} for p in self.packages]})
        self.resources = self.base / "resources"
        self.batch = UpdateAll(self.repo, self.home, self.resources, self.base / "bridge-home")
        self.bridge = self.enterContext(patch("toolbox.update_all.installed_bridge", return_value=None))
        self.call = self.enterContext(patch.object(Manager, "_codex", side_effect=self.native))
        self.market = self.enterContext(patch.object(Manager, "_refresh_market_source", return_value="a" * 40))
        self.commands = []
        self.added = []
        self.lose = False

    def cache(self, key):
        return self.profile / "plugins/cache" / MARKET / key / "1.0.0"

    def native(self, args):
        self.commands.append(args)
        if args[:2] == ["plugin", "list"]:
            self.assertEqual(args[2], "--marketplace")
            self.assertIn(args[3], (MARKET, LEGACY_MARKET))
            return {"installed": list(self.rows) if args[3] == MARKET else []}
        if args[:3] == ["plugin", "marketplace", "list"]:
            return {"marketplaces": [{"name": MARKET, "root": str(self.repo),
                                       "marketplaceSource": {"sourceType": "git", "source": self.origin}}]}
        if args[:2] == ["plugin", "add"]:
            key = args[2].split("@")[0]
            self.added.append(key)
            if self.lose:
                raise ToolboxError("Lost response")
            shutil.copy2(self.repo / "plugins" / key / "plugin.json", self.cache(key) / "plugin.json")
            return {**next(r for r in self.rows if r["name"] == key), "installedPath": str(self.cache(key))}
        raise AssertionError(args)

    def states(self, result, section="codex"):
        return {item["id"]: item["state"] for item in result[section]["items"]}

    def test_current_skips_all_writes_and_expensive_repetitions(self):
        self.rows[1]["enabled"] = False
        self.rows.append({"name": "external", "marketplaceName": MARKET})
        events = []
        with patch.object(Catalog, "verify", autospec=True, side_effect=Catalog.verify) as check, \
                patch.object(Manager, "install", side_effect=AssertionError), patch.object(AgentsManager, "apply") as apply:
            result = self.batch.run("one", events.append)
        self.assertEqual(check.call_count, 1)
        self.assertEqual(self.commands, [["plugin", "list", "--marketplace", MARKET, "--json"]])
        self.market.assert_not_called()
        apply.assert_not_called()
        self.assertEqual(self.states(result), {"first": "already_current", "second": "skipped_disabled",
                                               "external": "skipped_unmanaged", "toolbox-manager": "already_current"})
        self.assertEqual(result["antigravity"]["state"], "skipped")
        self.assertFalse(result["codex"]["latest_checked"])
        self.assertEqual(result["state"], "partial")
        self.assertTrue(events)
        self.assertNotIn("完整模板", str(result))

    def test_changed_digests_only_manager_last_shared_market_and_backup(self):
        self.local.write_bytes(b"my rules")
        self.rows.reverse()
        for key in ("first", "toolbox-manager"):
            (self.cache(key) / "plugin.json").write_bytes(b"{}")
        with patch.object(Catalog, "verify", autospec=True, side_effect=Catalog.verify) as check:
            result = self.batch.run("changed")
        self.assertEqual(self.states(result), {"first": "updated", "second": "already_current", "toolbox-manager": "updated"})
        self.assertEqual(self.added, ["first", "toolbox-manager"])
        self.assertEqual(check.call_count, 1)
        self.assertEqual(self.market.call_count, 1)
        self.assertEqual(sum(LEGACY_MARKET in args for args in self.commands), 1)
        self.assertEqual(sum("marketplace" in args for args in self.commands), 1)
        self.assertEqual(self.local.read_bytes(), self.template.read_bytes())
        self.assertEqual(Path(result["agents"]["items"][0]["backup"]).read_bytes(), b"my rules")
        again = self.batch.run("changed")
        self.assertEqual(self.states(again)["first"], "already_current")
        self.assertEqual(len(self.added), 2)

    def test_failed_inventory_is_unknown_and_template_still_runs(self):
        self.call.side_effect = ToolboxError("unavailable")
        self.local.write_bytes(b"old")
        result = self.batch.run()
        self.assertEqual(self.states(result)["inventory"], "unknown")
        self.assertEqual(self.local.read_bytes(), self.template.read_bytes())
        self.assertEqual(result["state"], "partial")

    def test_conflicting_preview_preserves_user_edit_across_retries(self):
        self.local.write_bytes(b"old")
        original = AgentsManager.apply
        def edit(manager, token):
            self.local.write_bytes(b"concurrent edit")
            return original(manager, token)
        with patch.object(AgentsManager, "apply", edit):
            result = self.batch.run("rules")
        self.assertEqual(result["agents"]["state"], "partial")
        self.assertEqual(self.states(self.batch.run("rules"), "agents")["AGENTS.md"], "pending")
        self.assertEqual(self.local.read_bytes(), b"concurrent edit")

    def test_lost_native_response_is_never_replayed(self):
        (self.cache("first") / "plugin.json").write_bytes(b"{}")
        self.lose = True
        for request in ("lost", "lost", "another"):
            result = self.batch.run(request)
            self.assertEqual(self.states(result)["first"], "unknown")
            self.assertEqual(self.states(result)["second"], "already_current")
        self.assertEqual(self.added, ["first"])

    def test_waiting_takes_no_native_action(self):
        with mutation_lock(self.home / "update-all"):
            self.assertEqual(self.batch.run("busy")["state"], "waiting")
        self.call.assert_not_called()

    def test_git_unavailable_does_not_use_stale_template(self):
        (self.repo / ".git").mkdir()
        self.local.write_bytes(b"private")
        with patch.object(Manager, "refresh", side_effect=ToolboxError("offline")):
            result = self.batch.run()
        self.assertEqual(self.local.read_bytes(), b"private")
        self.assertEqual(result["agents"]["state"], "partial")
        self.call.assert_not_called()

    def test_healthy_git_once_and_completed_receipt(self):
        (self.repo / ".git").mkdir()
        def fetch(manager):
            manager.catalog().verify()
            return {"snapshot_repo": str(self.repo), "commit": "a" * 40}
        with patch.object(Manager, "refresh", autospec=True, side_effect=fetch) as refresh, \
                patch.object(Manager, "_git", return_value="b" * 40):
            first = self.batch.run("complete")
            self.assertEqual(first["state"], "completed")
            self.assertEqual(first, self.batch.run("complete"))
            refresh.assert_called_once()
            other = UpdateAll(self.repo, self.home, self.resources, self.base / "other-bridge")
            with self.assertRaisesRegex(ToolboxError, "REQUEST_CONFLICT"):
                other.run("complete")

    def test_agy_unavailable_not_empty(self):
        self.bridge.return_value = {"root": self.base / "fake"}
        with patch.object(Bridge, "call", side_effect=ToolboxError("offline")):
            result = self.batch.run()
        self.assertEqual(self.states(result, "antigravity")["inventory"], "unknown")

    def test_enabled_unverified_or_unreadable_bridge_is_unknown_not_skipped(self):
        config = self.profile / "config.toml"
        for number, content in enumerate([
                '[plugins."antigravity-bridge@codex-toolbox"]\nenabled = true\n',
                'invalid = [',
        ]):
            config.write_text(content, encoding="utf8")
            with patch.object(Bridge, "call", side_effect=AssertionError("Unverified code must not run")):
                result = self.batch.run("invalid-bridge-" + str(number))
            self.assertEqual(self.states(result, "antigravity")["antigravity-bridge"], "unknown")
            self.assertEqual(result["antigravity"]["state"], "partial")
        config.write_text('[plugins."antigravity-bridge@codex-toolbox"]\nenabled = false\n', encoding="utf8")
        self.assertEqual(self.batch.run("disabled-bridge")["antigravity"]["state"], "skipped")

    def test_agy_same_version_drift_readback_and_stable_request(self):
        self.bridge.return_value = {"root": self.base / "fake"}
        plugin = self.resources / "plugins/alpha"
        atomic_json(plugin / "plugin.json", {"$schema": NATIVE_SCHEMA, "name": "alpha", "version": "1.0.0"})
        installed = self.base / "native/alpha"
        shutil.copytree(plugin, installed)
        (installed / "changed.txt").write_text("local", encoding="utf8")
        entry = {"id": "alpha", "kind": "native-plugin", "version": "1.0.0", "path": "plugins/alpha",
                 "platforms": ["windows", "linux", "darwin"], "sha256": tree_digest(plugin)}
        atomic_json(self.resources / "catalog/catalog.json", {"schema_version": 1, "target": "antigravity",
                    "format": "repository-resource-index", "packages": [entry]})
        rows = [{"name": "alpha", "enabled": True, "version": "1.0.0", "path": str(installed)}]
        actions = []
        def bridge(action, target=None, request_id=None):
            actions.append(action)
            if action == "list":
                return rows
            if action == "validate":
                return {"valid": True}
            if action == "install":
                raise ToolboxError("lost")
            raise AssertionError(action)
        with patch.object(Bridge, "call", side_effect=bridge):
            for _ in range(2):
                result = self.batch.run("agy")
                self.assertEqual(self.states(result, "antigravity")["alpha"], "unknown")
            (installed / "changed.txt").unlink()
            before_current = len(actions)
            result = self.batch.run("agy")
            self.assertEqual(self.states(result, "antigravity")["alpha"], "already_current")
            self.assertEqual(actions[before_current:], ["list"])
            (plugin / "next.txt").write_bytes(b"next release")
            entry["sha256"] = tree_digest(plugin)
            catalog_path = self.resources / "catalog/catalog.json"
            catalog = read_json(catalog_path)
            catalog["packages"] = [entry]
            atomic_json(catalog_path, catalog)
            result = self.batch.run("agy")
            self.assertEqual(self.states(result, "antigravity")["alpha"], "pending")
        self.assertEqual(actions.count("install"), 1)
        self.assertEqual(actions.count("validate"), 1)

    def test_concurrently_disabled_after_inventory_does_not_add(self):
        (self.cache("first") / "plugin.json").write_bytes(b"{}")
        original = self.native
        def disable(args):
            if args[:3] == ["plugin", "marketplace", "list"]:
                self.rows[0] = {**self.rows[0], "enabled": False}
            return original(args)
        self.call.side_effect = disable
        result = self.batch.run("disable")
        self.assertEqual(self.states(result)["first"], "pending")
        self.assertEqual(self.added, [])
        self.assertFalse(self.rows[0]["enabled"])

    def test_unverified_after_success_is_uncertain_and_new_request_cannot_replay(self):
        (self.cache("first") / "plugin.json").write_bytes(b"{}")
        def mismatch(args):
            receipt = self.native(args)
            if args[:2] == ["plugin", "add"]:
                (self.cache("first") / "plugin.json").write_bytes(b"drift")
            return receipt
        self.call.side_effect = mismatch
        for request in ("drift", "retry-drift"):
            result = self.batch.run(request)
            self.assertEqual(self.states(result)["first"], "unknown")
            self.assertEqual(self.states(result)["second"], "already_current")
        self.assertEqual(self.added, ["first"])

    def test_ambiguous_market_and_uninstalled_not_upgraded(self):
        self.rows.append(dict(self.rows[0]))
        self.rows[1]["installed"] = False
        self.rows[2]["marketplaceSource"] = {"sourceType": "git", "source": "https://example.invalid/unrelated"}
        result = self.batch.run()
        self.assertEqual(self.states(result), {"first": "pending", "toolbox-manager": "skipped_unmanaged"})
        self.assertEqual(self.added, [])

    def test_edited_template_in_cached_git_snapshot_is_preserved_for_review(self):
        (self.repo / ".git").mkdir()
        self.local.write_bytes(b"old")
        with patch.object(Manager, "refresh", return_value={"snapshot_repo": str(self.repo), "commit": "a" * 40}), \
                patch.object(Manager, "_git", side_effect=["expected", "different"]):
            result = self.batch.run("cache")
        self.assertEqual(result["agents"]["state"], "partial")
        self.assertEqual(self.local.read_bytes(), b"old")
