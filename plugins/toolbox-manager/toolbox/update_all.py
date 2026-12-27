"""One bounded update of installed plugins and the distributable global rules."""
import hashlib
import os
from pathlib import Path
import re
import tomllib
import uuid

from .agents import AgentsManager, codex_home
from .antigravity import AntigravityManager, installed_bridge, native_rows
from .catalog import Catalog
from .manager import Manager, MARKET, MARKET_SOURCE, LEGACY_MARKET
from .storage import (MutationBusy, ToolboxError, atomic_json, mutation_lock, read_json,
                      tree_digest)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def versions(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d+\.\d+\.\d+", value):
        raise ToolboxError("Cannot compare the installed version")
    return tuple(map(int, value.split(".")))


def failure(exc):
    if isinstance(exc, MutationBusy):
        return {"state": "waiting", "retry_after_ms": 1000}
    # Native commands can contain account details. Keep unexpected diagnostics private.
    return {"state": "failed", "reason": str(exc) if isinstance(exc, ToolboxError) else type(exc).__name__}


def refresh(manager):
    if not manager.repo:
        raise ToolboxError("Select the update repository first")
    if (manager.repo / ".git").exists():
        fetched = manager.refresh()
        return Path(fetched["snapshot_repo"]), {"source": "git", "commit": fetched["commit"], "latest_checked": True}
    manager.catalog().verify()
    return manager.repo, {"source": "selected_snapshot", "latest_checked": False}


class CodexBatch:
    """Facts shared only within one verified source and one native inventory."""
    def __init__(self, manager, catalog, inventory, checkout, commit, mark):
        self.manager = manager
        self.catalog = catalog
        self.inventory = inventory
        self.fetched = (str(checkout), commit) if commit else None
        self.mark = mark
        self.root = None
        self.error = None
        self.legacy = None

    def before_add(self, key):
        # Recheck only mutations. The initial inventory may predate a long
        # download or another client's disable/uninstall.
        now = self.manager._codex(["plugin", "list", "--marketplace", MARKET, "--json"])
        def matching(snapshot):
            return [r for r in snapshot["installed"] if r["name"] == key and r["marketplaceName"] == MARKET]
        active = matching(now)
        if len(active) != 1 or active != matching(self.inventory):
            raise ToolboxError("Native installation changed before add; inspect the current inventory")
        self.mark(key)

    def registration_root(self, source, plugin_id):
        if self.error:
            raise ToolboxError(self.error)
        if self.legacy is None:
            listing = self.manager._codex(["plugin", "list", "--marketplace", LEGACY_MARKET, "--json"])
            if not isinstance(listing.get("installed"), list):
                raise ToolboxError("Invalid legacy marketplace inventory")
            self.legacy = {r["name"] for r in listing["installed"] if r.get("marketplaceName") == LEGACY_MARKET}
        if plugin_id in self.legacy:
            raise ToolboxError("Legacy installation must be explicitly migrated")
        if not self.root:
            try:
                config = self.manager._codex(["plugin", "marketplace", "list", "--json"])
                matches = [m for m in config["marketplaces"] if m.get("name") == MARKET]
                if len(matches) != 1 or not matches[0].get("root"):
                    raise ToolboxError("Cannot confirm an existing native marketplace")
                origin = matches[0]["marketplaceSource"]
                if origin.get("sourceType") != "git" or origin.get("source") != source:
                    raise ToolboxError("Native marketplace source mismatch")
                root = matches[0]["root"]
                revision = self.manager._refresh_market_source(root, source, fetched=self.fetched)
                if self.fetched and revision != self.fetched[1]:
                    raise ToolboxError("Native marketplace revision differs from the update snapshot")
                self.root = root
            except Exception as exc:
                self.error = "Native marketplace refresh unavailable: " + failure(exc).get("reason", "busy")
                raise ToolboxError(self.error) from exc
        return self.root


class UpdateAll:
    def __init__(self, repo, home, resource_repo=None, bridge_home=None):
        self.manager = Manager(repo, home)
        self.resource_repo = resource_repo
        self.bridge_home = bridge_home
        self.private = self.manager.home / "update-all"

    def run(self, request_id=None, progress=None):
        if request_id is None:
            request_id = uuid.uuid4().hex
        if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", request_id):
            raise ToolboxError("Invalid update-all request ID")
        try:
            with mutation_lock(self.private, timeout=0):
                return self._run(request_id, progress)
        except MutationBusy:
            return {"state": "waiting", "request_id": request_id, "retry_after_ms": 1000}

    def _run(self, request_id, progress):
        self.progress = progress
        self.path = self.private / "requests" / (digest(request_id) + ".json")
        selected = self.resource_repo or os.environ.get("ANTIGRAVITY_TOOLBOX_REPO")
        if not selected:
            config = read_json(self.manager.home / "antigravity/config.json", {})
            selected = config.get("repository")
        targets = [self.manager.repo, codex_home(), selected, self.bridge_home]
        intent = digest("\0".join(str(Path(path).expanduser().resolve()) if path else "" for path in targets))
        self.result = read_json(self.path, {"request_id": request_id, "intent": intent})
        if self.result.get("intent") != intent:
            raise ToolboxError("UPDATE_ALL_REQUEST_CONFLICT: different repository or profile")
        if self.result.get("state") == "completed":
            return self.result
        self.result["state"] = "running"
        atomic_json(self.path, self.result)
        self.repo = None
        self._section("codex", self._codex)
        self._section("antigravity", self._antigravity)
        self._section("agents", self._agents)
        sections = [self.result[key] for key in ("codex", "antigravity", "agents")]
        self.result["state"] = "completed"
        if any(s["state"] == "partial" or s.get("latest_checked") is False for s in sections):
            self.result["state"] = "partial"
        self.result.pop("retry_after_ms", None)
        if any(s["state"] == "waiting" for s in sections):
            self.result.update(state="waiting", retry_after_ms=1000)
        atomic_json(self.path, self.result)
        return self.result

    def _notify(self, state, key=None):
        if self.progress:
            self.progress({"section": self.section, "state": state, "id": key})

    def _section(self, section, action):
        self.section = section
        self.current = {"items": []}
        self._notify("checking")
        try:
            action()
        except Exception as exc:
            self._item(section, **failure(exc))
        states = {item["state"] for item in self.current["items"]}
        state = "completed"
        if "waiting" in states:
            state = "waiting"
        elif states & {"unknown", "failed", "pending"}:
            state = "partial"
        elif states == {"skipped_bridge_unavailable"}:
            state = "skipped"
        self.current["state"] = state
        self.result[section] = self.current
        atomic_json(self.path, self.result)
        self._notify(state)

    def _item(self, key, state, **details):
        self.current["items"].append({"id": key, "state": state, **details})
        self._notify(state, key)

    def _codex(self):
        repo, info = refresh(self.manager)
        catalog = Catalog(repo)
        if catalog.marketplace_source != self.manager.catalog().marketplace_source:
            raise ToolboxError("Snapshot changed the selected marketplace source")
        self.repo = repo
        self.current.update(info)
        manager = Manager(repo, self.manager.home)
        try:
            inventory = manager._codex(["plugin", "list", "--marketplace", MARKET, "--json"])
            rows = inventory.get("installed")
            if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get("name"), str)
                                                 for row in rows):
                raise ToolboxError("Invalid native Codex inventory")
        except Exception as exc:
            self._item("inventory", "unknown", reason=failure(exc).get("reason"))
            return
        batch = CodexBatch(manager, catalog, inventory, self.manager.repo, info.get("commit"), self._mark_add)
        managed = [row for row in rows if row.get("marketplaceName") == MARKET and row.get("installed") is not False]
        for row in rows:
            if row.get("marketplaceName") != MARKET and row.get("installed") is not False:
                self._item(row["name"], "skipped_unmanaged", marketplace=row.get("marketplaceName"))
        state = manager.state()
        for row in sorted(managed, key=lambda r: r["name"] == "toolbox-manager"):
            key = row["name"]
            try:
                if key not in catalog.plugins:
                    self._item(key, "skipped_unmanaged")
                elif sum(r["name"] == key for r in managed) != 1:
                    self._item(key, "pending", reason="Legacy or ambiguous installation")
                elif row.get("enabled") is False:
                    self._item(key, "skipped_disabled")
                elif (row.get("installed") is not True or row.get("enabled") is not True
                      or row.get("pluginId") != f"{key}@{MARKET}"):
                    self._item(key, "unknown", reason="Native installation identity or enabled state unavailable")
                elif (
                        not isinstance(row.get("marketplaceSource"), dict)
                        or row["marketplaceSource"].get("sourceType") != "git"
                        or row["marketplaceSource"].get("source") != catalog.marketplace_source):
                    self._item(key, "skipped_unmanaged", reason="Different marketplace source")
                else:
                    if self._codex_item(batch, state, row):
                        state = manager.state()
            except Exception as exc:
                self._item(key, **failure(exc))

    def _pending_path(self, key):
        return self.private / "unconfirmed" / (key + ".json")

    def _mark_add(self, key):
        atomic_json(self._pending_path(key), {"request_id": self.result["request_id"], **self.target})

    def _codex_item(self, batch, state, row):
        key = row["name"]
        package = batch.catalog.plugins[key]
        manager = batch.manager
        source = batch.catalog.marketplace_source
        expected = {"source_sha256": package["sha256"], "version": package["version"]}
        pending = self._pending_path(key)
        previous = read_json(pending, {})
        current = manager._verified_native_install(key, expected, source, batch.inventory)
        if previous:
            if not current and not manager._verified_native_install(key, previous, source, batch.inventory):
                self._item(key, "unknown", reason="Unconfirmed native add; no replay", request_id=previous["request_id"])
                return
            pending.unlink()
        if versions(row.get("version")) > versions(package["version"]):
            self._item(key, "skipped_newer", version=row["version"])
            return
        requires = {entry["id"]: entry["sha256"] for entry in batch.catalog.dependencies(key)}
        local = state["plugins"].get(key)
        if current and not local and not requires:
            self._item(key, "already_current", version=package["version"])
            return
        if (current and local and local.get("native_registered") and local.get("requires", {}) == requires
                and local.get("source_sha256") == package["sha256"] and local.get("installed_sha256") == package["sha256"]
                and local.get("marketplace_source", MARKET_SOURCE) == source):
            manager._verify_installed(local)
            if all(state["services"].get(k, {}).get("source_sha256") == v for k, v in requires.items()):
                for service in requires:
                    manager._verify_installed(state["services"][service])
                self._item(key, "already_current", version=package["version"])
                return
        self._notify("updating", key)
        self.target = expected
        result = manager.install(key, interactive_onboarding=False, _batch=batch)
        registration = result["registration"]
        if registration["status"] == "registered":
            pending.unlink(missing_ok=True)
            self._item(key, "updated", version=result["version"], native_action=registration["native_action"],
                       new_session_required=True)
        else:
            self._item(key, "unknown" if pending.exists() else "pending", reason=registration.get("reason"))
        return True

    def _antigravity(self):
        if not installed_bridge(self.repo or self.manager.repo, self.manager.home):
            # Discovery's compatibility API returns None for both absent and
            # unreadable/invalid installations. An explicitly enabled bridge
            # that cannot be verified must not make this batch look complete.
            try:
                config = tomllib.loads((codex_home() / "config.toml").read_text(encoding="utf-8-sig"))
                enabled = config.get("plugins", {}).get("antigravity-bridge@codex-toolbox", {}).get("enabled")
            except FileNotFoundError:
                enabled = False
            except (OSError, ValueError, TypeError, AttributeError):
                self._item("antigravity-bridge", "unknown", reason="Bridge configuration could not be verified")
                return
            if enabled is True:
                self._item("antigravity-bridge", "unknown", reason="Enabled bridge installation could not be verified")
                return
            self._item("antigravity-bridge", "skipped_bridge_unavailable")
            return
        manager = AntigravityManager(self.manager.repo, self.manager.home, self.resource_repo, self.bridge_home)
        manager.codex_repo = self.repo or self.manager.repo
        try:
            rows = native_rows(manager.bridge.call("list"))
        except Exception as exc:
            self._item("inventory", "unknown", reason=failure(exc).get("reason"))
            return
        if not rows:
            return
        repo, info = refresh(manager)
        self.current.update(info)
        manager.repo = repo
        catalog = manager.catalog()
        for row in rows:
            key = row["id"]
            try:
                if key not in catalog.packages:
                    self._item(key, "skipped_unmanaged")
                elif row["enabled"] is False:
                    self._item(key, "skipped_disabled")
                elif row["enabled"] is not True:
                    self._item(key, "unknown", reason="Native enabled state unavailable")
                else:
                    self._agy_item(manager, row, catalog.packages[key])
            except Exception as exc:
                self._item(key, **failure(exc))

    def _agy_item(self, manager, row, package):
        key = row["id"]
        installed = row["installed_path"]
        if not isinstance(installed, str) or not Path(installed).is_absolute():
            self._item(key, "unknown", reason="Native installation path unavailable")
            return
        manifest = read_json(Path(installed) / "plugin.json")
        if manifest.get("name") != key or manifest.get("version") != row["version"]:
            self._item(key, "unknown", reason="Native AGY path and identity disagree")
            return
        if versions(row["version"]) > versions(package["version"]):
            self._item(key, "skipped_newer", version=row["version"])
            return
        if row["version"] == package["version"] and tree_digest(Path(installed)) == package["sha256"]:
            self._item(key, "already_current", version=row["version"])
            return
        self._notify("updating", key)
        request = "update-all:" + digest(self.result["request_id"] + ":" + key)
        record = manager.change("update", key, request, expected_sha256=package["sha256"], observed=row)
        item_state = record["state"]
        if record.get("expected_sha256") != package["sha256"] or record.get("version") != package["version"]:
            self._item(key, "pending", request_id=request, reason="Original request targets a different release")
            return
        if item_state == "completed" and record.get("current_matches") is True:
            item_state = "updated"
        elif item_state in {"completed", "executing", "unknown"}:
            item_state = "unknown"
        else:
            item_state = "failed"
        self._item(key, item_state, request_id=request, version=record["version"])

    def _agents(self):
        if not self.repo:
            self._item("AGENTS.md", "unknown", reason="Verified Codex update source unavailable")
            return
        manager = AgentsManager(self.repo)
        preview = manager.preview()
        if not preview["preview_id"]:
            raise ToolboxError("Cannot read the template or global AGENTS.md")
        if self.result["codex"].get("commit"):
            commit = self.result["codex"]["commit"]
            expected = self.manager._git(self.manager.repo, ["rev-parse", commit + ":docs/templates/AGENTS.md"])
            actual = self.manager._git(self.manager.repo, ["hash-object", "--no-filters", str(manager.template_path)])
            if actual != expected:
                raise ToolboxError("The cached AGENTS.md template differs from the selected Git revision")
        original = self.result.setdefault("agents_preview_id", preview["preview_id"])
        if preview["state"] == "matches_template":
            self._item("AGENTS.md", "already_current", sha256=preview["proposed_sha256"])
            return
        # Persist only the content binding. A retry must not replace a later
        # user edit or a different template under an interrupted request.
        if original != preview["preview_id"]:
            self._item("AGENTS.md", "pending", reason="AGENTS.md changed since the original preview")
            return
        atomic_json(self.path, self.result)
        applied = manager.apply(preview["preview_id"])
        self._item("AGENTS.md", "updated" if applied["changed"] else "already_current",
                   backup=applied["backup"], sha256=applied["local"]["sha256"])
