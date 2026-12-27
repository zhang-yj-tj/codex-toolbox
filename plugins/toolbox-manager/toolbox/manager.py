"""Receipted installation and version switching; no arbitrary recipe shell commands."""
from copy import deepcopy
from pathlib import Path
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid

from .catalog import Catalog, DEFAULT_MARKET_SOURCE, validate_market_source
from . import services
from .storage import (ToolboxError, atomic_json, copy_tree, default_home, download,
                      identifier, inside, mutation_lock, read_json, safe_unzip, tree_digest)

MARKET = "codex-toolbox"
MARKET_SOURCE = DEFAULT_MARKET_SOURCE  # Compatibility fallback for older catalogs/receipts.
MARKET_REF = "main"
LEGACY_MARKET = "codex-toolbox-managed"


class Manager:
    def __init__(self, repo=None, home=None):
        self.repo = Path(repo).expanduser().resolve() if repo else None
        self.home = Path(home).expanduser().resolve() if home else default_home().resolve()

    def catalog(self):
        if not self.repo:
            raise ToolboxError("Select a toolbox checkout with --repo PATH (see README bootstrap)")
        return Catalog(self.repo)

    def state(self):
        state = read_json(self.home / "state.json", {"schema_version": 1, "plugins": {}, "services": {}})
        if state.get("schema_version") != 1:
            raise ToolboxError("Unsupported installation state schema")
        return state

    def _recover(self):
        path = self.home / "transaction.json"
        if path.exists():
            journal = read_json(path)
            atomic_json(self.home / "state.json", journal["before"])
            path.unlink()

    def _commit(self, before, after):
        journal = self.home / "transaction.json"
        atomic_json(journal, {"before": before})
        try:
            atomic_json(self.home / "state.json", after)
        except Exception:
            # Retain the journal if restoration itself fails (e.g. disk full).
            atomic_json(self.home / "state.json", before)
            journal.unlink()
            raise
        else:
            journal.unlink()

    def list(self, query=""):
        catalog = self.catalog()
        entries = [catalog.listing(plugin_id) for plugin_id in catalog.plugins]
        if query:
            entries = [x for x in entries if query.casefold() in json.dumps(x, ensure_ascii=False).casefold()]
        return {"plugins": entries, "source": str(catalog.root)}

    def doctor(self):
        return {"python": sys.version.split()[0], "python_executable": sys.executable,
                "codex_cli": shutil.which("codex"), "git": shutil.which("git"),
                "repo": str(self.repo) if self.repo else None, "home": str(self.home),
                "native_codex_tested": False}

    def plan(self, plugin_id):
        return self.catalog().plan(identifier(plugin_id), self.state())

    def _stage(self, item, kind):
        staging = self.home / "staging"
        staging.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=staging) as temporary:
            temp = Path(temporary)
            directory = temp / "payload"
            if kind == "plugins":
                copy_tree(inside(self.repo, item["path"]), directory)
            elif item["source"]["type"] == "bundled":
                copy_tree(inside(self.repo, item["source"]["path"]), directory)
            else:
                archive = temp / "artifact.zip"
                source = item["source"]
                download(source["url"], archive, source["archive_sha256"])
                directory.mkdir()
                safe_unzip(archive, directory)
            if tree_digest(directory) != item["sha256"]:
                raise ToolboxError(f"Content verification failed for {item['id']}")
            # Retained artifacts are backups, never a Codex marketplace or edited install source.
            relative = ("packages/plugins" if kind == "plugins" else "packages/services")
            relative += f"/{item['id']}/{item['version']}-{item['sha256'][:12]}"
            destination = inside(self.home, relative)
            installed_digest = tree_digest(directory)
            if destination.exists():
                if tree_digest(destination) != installed_digest:
                    raise ToolboxError(f"Installed artifact was modified: {destination}. Preserve it for inspection before repair.")
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                os.replace(directory, destination)
            result = {"version": item["version"], "source_sha256": item["sha256"],
                      "installed_sha256": installed_digest, "artifact": relative}
            if kind == "services":
                if not inside(destination, item["entrypoint"]).is_file():
                    raise ToolboxError("Service package is missing its entrypoint")
                result["entrypoint"] = item["entrypoint"]
            return result

    def _verify_installed(self, item):
        if tree_digest(inside(self.home, item["artifact"])) != item["installed_sha256"]:
            raise ToolboxError("Installed files changed; refusing to run or roll back to unverified code")

    def _conflicts(self, state, plugin_id, wanted):
        for other_id, other in state["plugins"].items():
            if other_id == plugin_id:
                continue
            for service_id, digest in wanted.items():
                expected = other.get("requires", {}).get(service_id)
                if expected and expected != digest:
                    raise ToolboxError(f"Shared service conflict: {service_id} is pinned by {other_id}. Coordinated upgrades are not supported in v1.")

    def install(self, plugin_id, register=True, *, interactive_onboarding=True, _batch=None):
        plugin_id = identifier(plugin_id)
        # Hashing every package is read-only and can be slow on Windows disks.
        # Keep it outside the mutation queue; _stage rechecks every selected
        # payload against this reviewed catalog before changing any pointers.
        if _batch is None:
            catalog = self.catalog()
            catalog.verify()
        else:
            catalog = _batch.catalog
        with mutation_lock(self.home, timeout=120):
            self._recover()
            before = self.state()
            catalog.plan(plugin_id, before)
            dependencies = catalog.dependencies(plugin_id)
            wanted = {s["id"]: s["sha256"] for s in dependencies}
            self._conflicts(before, plugin_id, wanted)
            after = deepcopy(before)
            for service in dependencies:
                after["services"][service["id"]] = self._stage(service, "services")
            candidate = self._stage(catalog.plugins[plugin_id], "plugins")
            candidate["marketplace_source"] = catalog.marketplace_source
            old = before["plugins"].get(plugin_id)
            unchanged = bool(old and old["installed_sha256"] == candidate["installed_sha256"]
                             and old.get("requires", {}) == wanted
                             and old.get("marketplace_source", MARKET_SOURCE) == catalog.marketplace_source)
            candidate.update({"requires": wanted, "native_registered": False})
            if unchanged:
                candidate = old
            else:
                receipt_id = uuid.uuid4().hex
                candidate["previous_receipt"] = receipt_id
                atomic_json(self.home / "history" / plugin_id / f"{receipt_id}.json", {
                    "plugin": old, "services": {key: before["services"].get(key) for key in wanted}})
            after["plugins"][plugin_id] = candidate
            running = [s["id"] for s in dependencies if services.probe(self.home, s["id"])["running"]
                       and before["services"].get(s["id"]) != after["services"].get(s["id"])]
            try:
                for service_id in running:
                    services.stop(self.home, service_id)
                self._commit(before, after)
                for service_id in running:
                    services.start(self.home, service_id, after["services"][service_id])
            except Exception as exc:
                # Revert pointers and restart previous user-level processes; user data stays untouched.
                for service_id in running:
                    try:
                        services.stop(self.home, service_id)
                    except Exception:
                        pass
                self._commit(before, before)
                failures = []
                for service_id in running:
                    try:
                        services.start(self.home, service_id, before["services"][service_id])
                    except Exception:
                        failures.append(service_id)
                raise ToolboxError(f"Version switch failed; previous pointers restored. Restart failures: {failures}") from exc
            registration = self._register(plugin_id, _batch) if register else {"status": "not_requested"}
            result = {"plugin": plugin_id, "version": candidate["version"], "changed": not unchanged,
                    "prepared": True, "registration": registration,
                    "services": [s["id"] for s in dependencies],
                    "next": "Check registration, start required services, verify, and open a new Codex session"}
        if _batch is not None:
            return result
        if plugin_id == "network-capture" and register:
            self._add_capture_registration_readiness(registration)
        elif plugin_id == "isolated-browser" and register:
            self._add_browser_registration_onboarding(registration)
        elif plugin_id in {"antigravity-bridge", "plugin-importer", "git-publisher", "owner-ops", "colab-compute"} and register and interactive_onboarding:
            self._add_login_registration_onboarding(registration, plugin_id)
        return result

    def login(self, plugin_id, request_id=None, device=None):
        from .login import onboarding
        return onboarding(self, identifier(plugin_id), request_id, device)

    def _add_login_registration_onboarding(self, registration, plugin_id="antigravity-bridge"):
        if registration.get("status") != "registered":
            registration["login_onboarding"] = {"state": "native_unverified", "window_opened": False}
            return
        try:
            registration["login_onboarding"] = self.login(plugin_id)
        except (ToolboxError, OSError, ValueError):
            # Successful installation remains successful when onboarding needs attention.
            registration["login_onboarding"] = {"state": "interaction_required", "window_opened": False,
                                                  "error_code": "LOGIN_READINESS_UNAVAILABLE"}

    def _codex(self, arguments):
        executable = shutil.which("codex")
        if not executable:
            raise ToolboxError("Codex CLI not found. Use the official CLI, or install from the Git codex-toolbox marketplace in the desktop UI. No local marketplace is generated.")
        prefix = [executable]
        # Invoke the official npm entry with Node, never interpolate a .cmd command line.
        if os.name == "nt" and Path(executable).suffix.lower() in {".cmd", ".bat"}:
            package = Path(executable).parent / "node_modules/@openai/codex"
            script = package / "bin/codex.js"
            node = shutil.which("node")
            if not node or not script.is_file() or read_json(package / "package.json").get("name") != "@openai/codex":
                raise ToolboxError("Unrecognized Codex shell shim. Use the official npm installation with Node on PATH, a native codex.exe, or the desktop UI.")
            prefix = [node, str(script)]
        try:
            result = subprocess.run([*prefix, *arguments], text=True, encoding="utf-8", errors="replace",
                                    capture_output=True, timeout=120,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except subprocess.TimeoutExpired as exc:
            raise ToolboxError("Codex command timed out; no mutation was repeated. Inspect the selected marketplace and installation state.") from exc
        if result.returncode:
            raise ToolboxError("Codex command failed. Local packages remain prepared; inspect Codex CLI directly and retry registration.")
        try:
            return json.loads(result.stdout)
        except ValueError as exc:
            raise ToolboxError("Codex did not return JSON; update the CLI and retry") from exc

    def _git(self, root, arguments):
        git = shutil.which("git")
        if not git:
            raise ToolboxError("Git is required to refresh the selected marketplace source")
        root = Path(root).resolve()
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="0")
        try:
            result = subprocess.run([git, "-c", f"safe.directory={root.as_posix()}",
                                     "-c", "core.fsmonitor=false", "-c", "credential.interactive=false", "-C", str(root), *arguments],
                                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                                    timeout=60, env=env,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except subprocess.TimeoutExpired as exc:
            raise ToolboxError("Selected marketplace Git request timed out; no plugin install was repeated") from exc
        if result.returncode:
            raise ToolboxError("Selected marketplace Git operation failed (" + arguments[0] +
                               "); preserve its checkout and inspect access, source and branch state")
        return result.stdout.strip()

    def _refresh_market_source(self, root, source, *, fetched=None):
        """Fast-forward only the CLI-confirmed Git source, never installed caches."""
        root = Path(root).resolve()
        if Path(self._git(root, ["rev-parse", "--show-toplevel"])).resolve() != root:
            raise ToolboxError("Marketplace root is not its own Git checkout")
        if self._git(root, ["config", "--get", "remote.origin.url"]) != source:
            raise ToolboxError("Marketplace Git origin differs from its configured source")
        if self._git(root, ["symbolic-ref", "--short", "HEAD"]) != MARKET_REF:
            raise ToolboxError("Marketplace is not on the configured main branch; no branch was changed")
        metadata = root / ".codex-marketplace-install.json"
        before = metadata.read_bytes() if metadata.exists() else None
        details = json.loads(before) if before else None
        if details and (details.get("source_type") != "git" or details.get("source") != source
                        or details.get("ref_name") not in (None, MARKET_REF)):
            raise ToolboxError("Native marketplace source metadata differs from the requested source/ref")
        def clean():
            status = self._git(root, ["status", "--porcelain=v1", "-z", "--untracked-files=all"])
            if any(row and row != "?? .codex-marketplace-install.json" for row in status.split("\0")):
                raise ToolboxError("Marketplace checkout contains local changes; nothing was overwritten")
        clean()
        # A batch can transfer the exact already-fetched commit from its checkout.
        origin, ref = fetched or (source, "refs/heads/" + MARKET_REF)
        self._git(root, ["fetch", "--no-tags", "--", origin, ref])
        revision = self._git(root, ["rev-parse", "FETCH_HEAD^{commit}"])
        self._git(root, ["merge-base", "--is-ancestor", "HEAD", revision])
        clean()
        self._git(root, ["-c", "core.hooksPath=" + os.devnull, "merge", "--ff-only", "--no-edit", revision])
        if self._git(root, ["rev-parse", "HEAD"]) != revision:
            raise ToolboxError("Marketplace source changed concurrently; no plugin was installed")
        clean()
        if details is not None:
            if metadata.read_bytes() != before:
                raise ToolboxError("Native marketplace metadata changed concurrently; no plugin was installed")
            if details.get("revision") != revision:
                details["revision"] = revision
                atomic_json(metadata, details)
        return revision

    def _check_market_package(self, root, plugin_id, prepared, *, reviewed=None):
        """Never install different code/dependencies than the reviewed preparation."""
        root = Path(root)
        native = read_json(root / ".agents/plugins/marketplace.json")
        remote = Catalog(root)
        if reviewed is None:
            remote.verify()
        elif remote.raw != reviewed.raw:
            raise ToolboxError("Native Git catalog differs from the verified update snapshot")
        else:
            # The batch verified the snapshot once. Recheck the live target
            # and bundled dependencies immediately before each registration.
            entries = [remote.plugins[plugin_id], *remote.dependencies(plugin_id)]
            for item in entries:
                location = item if "path" in item else item["source"]
                if "path" in location and tree_digest(inside(root, location["path"])) != item["sha256"]:
                    raise ToolboxError("Native Git package changed: " + item["id"])
        if native.get("name") != MARKET or remote.raw["marketplace"] != MARKET:
            raise ToolboxError("Unexpected Git marketplace identity")
        package = remote.plugins.get(plugin_id)
        entry = next((x for x in native.get("plugins", []) if x.get("name") == plugin_id), None)
        if not package or not entry:
            raise ToolboxError("Plugin is not published in the Git marketplace")
        source = entry.get("source", {})
        if (source.get("source") != "local"
                or inside(root, source.get("path", "")) != inside(root, package["path"])):
            raise ToolboxError("Git marketplace plugin path does not match its catalog")
        dependencies = {s["id"]: s["sha256"] for s in remote.dependencies(plugin_id)}
        if (package["version"] != prepared["version"]
                or package["sha256"] != prepared["source_sha256"]
                or dependencies != prepared.get("requires", {})):
            raise ToolboxError("Git release differs from the prepared version. Refresh, review and update this plugin before retrying; historical native rollback is not supported.")

    def _verified_native_install(self, plugin_id, prepared, source, installed=None):
        """Read the enabled native identity AND its actual cache, never source.path.

        Codex list reports the active installed version but source.path is the
        marketplace source. The official PluginStore locates its cache under
        CODEX_HOME/plugins/cache/MARKET/NAME/VERSION (default ~/.codex).
        Missing/unknown metadata or unreadable content cannot authorize reuse.
        """
        if installed is None:
            installed = self._codex(["plugin", "list", "--marketplace", MARKET, "--json"])
        if not isinstance(installed, dict) or not isinstance(installed.get("installed"), list):
            return None
        matches = [x for x in installed.get("installed", [])
                   if isinstance(x, dict) and x.get("name") == plugin_id and x.get("marketplaceName") == MARKET
                   and x.get("pluginId") == f"{plugin_id}@{MARKET}"
                   and x.get("installed") is True and x.get("enabled") is True
                   and x.get("version") == prepared["version"]
                   and isinstance(x.get("marketplaceSource"), dict)
                   and x.get("marketplaceSource", {}).get("sourceType") == "git"
                   and x.get("marketplaceSource", {}).get("source") == source]
        if len(matches) != 1:
            return None
        try:
            codex_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().resolve()
            relative = f"plugins/cache/{MARKET}/{plugin_id}/{prepared['version']}"
            cache = inside(codex_home, relative)
            if plugin_id in {"network-capture", "isolated-browser", "antigravity-bridge", "plugin-importer", "git-publisher", "owner-ops", "lhomedesk-debug", "colab-compute"}:
                # This cache will be used to execute a component-specific
                # command. Refuse redirected cache directories even when
                # their destination remains inside CODEX_HOME.
                component = codex_home
                for part in relative.split("/"):
                    component = component / part
                    metadata = component.lstat()
                    if stat.S_ISLNK(metadata.st_mode) or getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        return None
            if cache.is_dir() and tree_digest(cache) == prepared["source_sha256"]:
                return str(cache)
        except (ToolboxError, OSError):
            pass
        return None

    def _capture_readiness(self, prepared):
        """Only the verified native network-capture has this fixed read-only adapter."""
        source = prepared.get("marketplace_source", MARKET_SOURCE)
        unverified = {"ready": None, "status": "native_unverified", "native_install_verified": False,
                      "next_action": "Register or repair the enabled native network-capture installation, then verify again."}
        try:
            cache = self._verified_native_install("network-capture", prepared, validate_market_source(source))
        except (ToolboxError, OSError, ValueError, subprocess.TimeoutExpired):
            return {**unverified, "status": "native_check_failed",
                    "next_action": "Check the native Codex installation and retry verify; capture readiness is unknown."}
        if not cache:
            return unverified
        failure = {"ready": None, "status": "probe_failed", "native_install_verified": True,
                   "next_action": "Check the verified native network-capture version and retry dependency verification."}
        if tuple(map(int, prepared["version"].split("."))) < (0, 2, 0):
            return {**failure, "status": "probe_unsupported",
                    "next_action": "Update network-capture to a release with dependency status support, then verify again."}
        try:
            entry = inside(cache, "main.py")
            process = subprocess.run([sys.executable, "-B", str(entry), "--dependency-status"], cwd=cache,
                                     capture_output=True, text=True, encoding="utf-8", timeout=60,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if process.returncode:
                return failure
            details = json.loads(process.stdout)
            if (not isinstance(details, dict) or type(details.get("ready")) is not bool
                    or type(details.get("dependencies_ready")) is not bool
                    or not isinstance(details.get("next_action"), str)
                    or (details["ready"] and not details["dependencies_ready"])):
                return failure
        except (ToolboxError, subprocess.TimeoutExpired, OSError, ValueError):
            return failure
        status = "ready" if details["ready"] else ("detection_pending" if details["dependencies_ready"] else "dependencies_pending")
        result = {"ready": details["ready"], "dependencies_ready": details["dependencies_ready"],
                  "status": status, "native_install_verified": True, "details": details,
                  "component_next_action": details["next_action"]}
        if result["ready"]:
            result["next_action"] = "Capture dependencies are ready; start capture only in the plugin's own window."
        else:
            result["next_action"] = "Open the verified plugin preparation window and resolve the reported dependencies; then verify again."
            result["preparation_ui_argv"] = [sys.executable, "-B", str(entry), "--gui"]
        return result

    def _add_capture_registration_readiness(self, registration):
        if registration.get("status") != "registered":
            registration["capture_readiness"] = {"ready": None, "status": "native_unverified", "native_install_verified": False,
                                                 "next_action": "Complete native registration and retry verification."}
            return
        prepared = self.state()["plugins"].get("network-capture")
        if (not prepared or prepared.get("version") != registration.get("version") or not prepared.get("native_registered")
                or prepared.get("marketplace_source", MARKET_SOURCE) != registration.get("source")):
            registration["capture_readiness"] = {"ready": None, "status": "registration_changed", "native_install_verified": False,
                                                 "next_action": "The registration changed; run verify on the current installed version."}
            return
        registration["capture_readiness"] = self._capture_readiness(prepared)

    @staticmethod
    def _browser_onboarding_pending(state, next_action, native_verified=False):
        return {"state": state, "ready": None, "connection_ready": None, "verification_ready": None,
                "native_install_verified": native_verified,
                "detected_browsers": None, "selected_browsers": None, "extension_version": None,
                "connected_sources_count": None, "manual_install_required": None,
                "verification": None,
                "next_action": next_action}

    def _browser_onboarding(self, prepared):
        """Read the first-install status from the exact native browser cache."""
        pending = self._browser_onboarding_pending
        source = prepared.get("marketplace_source", MARKET_SOURCE)
        try:
            cache = self._verified_native_install("isolated-browser", prepared, validate_market_source(source))
        except (ToolboxError, OSError, ValueError, subprocess.TimeoutExpired):
            return pending("native_check_failed", "Check native Codex registration and run verify again.")
        if not cache:
            return pending("native_unverified", "Complete native isolated-browser registration and run verify again.")
        if tuple(map(int, prepared["version"].split("."))) < (0, 1, 6):
            return pending("probe_unsupported", "Update isolated-browser to a release supporting extension onboarding.", True)
        failure = pending("probe_failed", "Read isolated-browser onboarding status again; extension readiness is unknown.", True)
        try:
            entry = inside(cache, "main.py")
            if not entry.is_file():
                return failure
            process = subprocess.run([sys.executable, "-B", str(entry), "--json", "onboarding-status"],
                                     cwd=cache, capture_output=True, text=True, encoding="utf-8", timeout=60,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if process.returncode:
                return failure
            details = json.loads(process.stdout)
            if not isinstance(details, dict):
                return failure
            detected = details.get("detected_browsers")
            selected = details.get("selected_browsers")
            count = details.get("connected_sources_count")
            version = details.get("extension_version")
            verification = details.get("verification")
            if (details.get("state") not in {"ready", "selection_required", "awaiting_extension", "browser_unavailable"}
                    or not isinstance(detected, list)
                    or not all(isinstance(row, dict) and isinstance(row.get("id"), str)
                               and isinstance(row.get("display_name"), str)
                               and type(row.get("installed")) is bool and type(row.get("supported")) is bool
                               for row in detected)
                    or not isinstance(selected, list) or not all(isinstance(value, str) for value in selected)
                    or not isinstance(version, str) or not version
                    or type(count) is not int or count < 0 or type(details.get("manual_install_required")) is not bool
                    or not isinstance(verification, dict)
                    or verification.get("state") not in {"pending", "ready", "partial", "failed", "empty"}
                    or type(details.get("verification_ready")) is not bool
                    or verification.get("verification_ready") is not details["verification_ready"]
                    or details["verification_ready"] is not (verification["state"] == "ready")
                    or not isinstance(verification.get("sources"), list)
                    or not all(isinstance(row, dict) and row.get("state") in
                               {"pending", "awaiting_extension", "empty", "verified", "partial", "failed", "not_tested", "disabled"}
                               for row in verification["sources"])
                    or not isinstance(verification.get("counts"), dict)
                    or not all(type(value) is int and value >= 0 for value in verification["counts"].values())
                    or (verification["state"] == "ready" and not any(row["state"] == "verified" for row in verification["sources"]))
                    or (details["state"] == "ready" and (count == 0 or details["manual_install_required"]))):
                return failure
        except (ToolboxError, subprocess.TimeoutExpired, OSError, ValueError, TypeError):
            return failure

        state = details["state"]
        connection_ready = state == "ready"
        verification_ready = details["verification_ready"]
        actions = {
            "ready": "The extension has synced. Confirm the individual sources' cookie import verification.",
            "selection_required": "Ask the user to select one or more detected supported browsers in the conversation, or reuse the saved selection for an update.",
            "awaiting_extension": "Give the user each selected browser's persistent extension path and browser-specific installation steps.",
            "browser_unavailable": "Install a supported browser or retry browser detection.",
        }
        verify_actions = {
            "pending": "Run the installed component's per-source import verification after extension connection.",
            "ready": "The eligible sources passed individual cookie import readback. Actual website login still depends on the site.",
            "partial": "Review the per-source import verification results and recheck the unresolved sources as needed.",
            "failed": "Review the failed per-source import verification before retrying.",
            "empty": "The connected source has no cookies to import yet. Recheck after there is a login source to test.",
        }
        result = {"state": state, "ready": connection_ready and verification_ready,
                  "connection_ready": connection_ready, "verification_ready": verification_ready,
                  "native_install_verified": True,
                  "detected_browsers": detected, "selected_browsers": selected, "extension_version": version,
                  "connected_sources_count": count, "manual_install_required": details["manual_install_required"],
                  "verification": verification,
                  "next_action": verify_actions[verification["state"]] if connection_ready else actions[state]}
        if isinstance(details.get("next_action"), str):
            result["component_next_action"] = details["next_action"]
        if isinstance(details.get("ready_browsers"), list) and all(isinstance(value, str) for value in details["ready_browsers"]):
            result["ready_browsers"] = details["ready_browsers"]
        if type(details.get("compiler_available")) is bool:
            result["compiler_available"] = details["compiler_available"]
        if type(details.get("legacy_sources_count")) is int:
            result["legacy_sources_count"] = details["legacy_sources_count"]
        # The agent appends explicitly selected browser IDs to the preparation
        # prefix. A standalone manager operation never opens a browser or
        # executes either handoff command.
        result["prepare_argv"] = [sys.executable, "-B", str(entry), "--json", "prepare-native"]
        result["verify_sources_argv"] = [sys.executable, "-B", str(entry), "--json", "verify-sources"]
        return result

    def _add_browser_registration_onboarding(self, registration):
        pending = self._browser_onboarding_pending
        if registration.get("status") != "registered":
            registration["browser_onboarding"] = pending(
                "native_unverified", "Complete native registration and run verify again.")
            return
        prepared = self.state()["plugins"].get("isolated-browser")
        if (not prepared or prepared.get("version") != registration.get("version") or not prepared.get("native_registered")
                or prepared.get("marketplace_source", MARKET_SOURCE) != registration.get("source")):
            registration["browser_onboarding"] = pending(
                "registration_changed", "The registration changed; run verify for the current installed version.")
            return
        registration["browser_onboarding"] = self._browser_onboarding(prepared)

    def _registration_root(self, plugin_id, source):
        current = self._codex(["plugin", "list", "--marketplace", LEGACY_MARKET, "--json"])
        if any(x.get("name") == plugin_id and x.get("marketplaceName") == LEGACY_MARKET
               for x in current.get("installed", [])):
            raise ToolboxError("Legacy installation detected in codex-toolbox-managed. Explicitly migrate that plugin before installing from Git; no plugin or marketplace was removed.")
        configured = self._codex(["plugin", "marketplace", "list", "--json"])
        existing = next((m for m in configured.get("marketplaces", []) if m.get("name") == MARKET), None)
        if existing:
            origin = existing.get("marketplaceSource", {})
            if origin.get("sourceType") != "git" or origin.get("source") != source:
                raise ToolboxError("codex-toolbox is configured with a different source; explicitly migrate the client before retrying")
        else:
            market = self._codex(["plugin", "marketplace", "add", source, "--ref", MARKET_REF, "--json"])
            if market.get("marketplaceName") != MARKET or not market.get("installedRoot"):
                raise ToolboxError("Codex did not confirm the Git marketplace root")
        configured = self._codex(["plugin", "marketplace", "list", "--json"])
        configured = next((m for m in configured.get("marketplaces", []) if m.get("name") == MARKET), {})
        origin = configured.get("marketplaceSource", {})
        if origin.get("sourceType") != "git" or origin.get("source") != source:
            raise ToolboxError("codex-toolbox is configured with a different source; inspect it before retrying")
        if not configured.get("root"):
            raise ToolboxError("Codex did not confirm the Git marketplace root")
        self._refresh_market_source(configured["root"], source)
        return configured["root"]

    def _register(self, plugin_id, batch=None):
        state = self.state()
        if plugin_id not in state["plugins"]:
            raise ToolboxError("Prepare the plugin with install first")
        self._verify_installed(state["plugins"][plugin_id])
        source = validate_market_source(state["plugins"][plugin_id].get("marketplace_source", MARKET_SOURCE))
        for service_id, digest in state["plugins"][plugin_id].get("requires", {}).items():
            service = state["services"][service_id]
            if service["source_sha256"] != digest:
                raise ToolboxError("Prepared service no longer matches the plugin's pinned dependency")
            self._verify_installed(service)
        try:
            if batch is None:
                root = self._registration_root(plugin_id, source)
            else:
                root = batch.registration_root(source, plugin_id)
            prepared = state["plugins"][plugin_id]
            if batch is None:
                self._check_market_package(root, plugin_id, prepared)
                path = self._verified_native_install(plugin_id, prepared, source)
            else:
                self._check_market_package(root, plugin_id, prepared, reviewed=batch.catalog)
                path = self._verified_native_install(plugin_id, prepared, source, batch.inventory)
            native_action = "reused_verified_installation" if path else "installed"
            receipt = None
            installed = None
            if not path:
                if batch is not None:
                    batch.before_add(plugin_id)
                try:
                    receipt = self._codex(["plugin", "add", f"{plugin_id}@{MARKET}", "--json"])
                except (ToolboxError, subprocess.TimeoutExpired, OSError):
                    # A lost response does not mean installation failed. Reconcile
                    # once; do not repeat the mutation or force-remove the cache.
                    installed = self._codex(["plugin", "list", "--marketplace", MARKET, "--json"])
                    path = self._verified_native_install(plugin_id, prepared, source, installed)
                    if not path:
                        raise
                    native_action = "reconciled_verified_installation"
            if path:
                receipt = {"name": plugin_id, "marketplaceName": MARKET,
                           "pluginId": f"{plugin_id}@{MARKET}", "version": prepared["version"],
                           "installedPath": path}
            if (not isinstance(receipt, dict) or receipt.get("name") != plugin_id or receipt.get("marketplaceName") != MARKET
                    or receipt.get("pluginId") != f"{plugin_id}@{MARKET}"
                    or receipt.get("version") != state["plugins"][plugin_id]["version"]
                    or not receipt.get("installedPath")):
                raise ToolboxError("Codex returned an unexpected plugin install receipt")
            if plugin_id not in {"network-capture", "isolated-browser"} and tree_digest(Path(receipt["installedPath"])) != state["plugins"][plugin_id]["source_sha256"]:
                raise ToolboxError("Codex's installed plugin differs from the verified Git package")
            if installed is None:
                installed = self._codex(["plugin", "list", "--marketplace", MARKET, "--json"])
            if batch is not None or plugin_id in {"network-capture", "isolated-browser"}:
                verified_cache = self._verified_native_install(plugin_id, prepared, source, installed)
                if not verified_cache or not Path(receipt["installedPath"]).samefile(verified_cache):
                    raise ToolboxError(f"{plugin_id.capitalize()} native cache identity, source, enabled state or digest could not be verified")
                receipt["installedPath"] = verified_cache
            else:
                matches = [x for x in installed.get("installed", []) if x.get("name") == plugin_id
                           and x.get("marketplaceName") == MARKET and x.get("enabled") is True
                           and x.get("version") == state["plugins"][plugin_id]["version"]]
                if not matches:
                    raise ToolboxError("Codex did not confirm the plugin is installed and enabled")
            state["plugins"][plugin_id]["native_registered"] = True
            state["plugins"][plugin_id]["native_marketplace"] = MARKET
            state["plugins"][plugin_id]["native_installed_path"] = receipt["installedPath"]
            atomic_json(self.home / "state.json", state)
            return {"status": "registered", "new_session_required": True, "native_action": native_action,
                    "plugin_id": receipt.get("pluginId"), "marketplace": MARKET,
                    "source": source, "version": receipt["version"]}
        except (ToolboxError, subprocess.TimeoutExpired, OSError) as exc:
            state["plugins"][plugin_id]["native_registered"] = False
            atomic_json(self.home / "state.json", state)
            return {"status": "pending", "reason": str(exc), "new_session_required": True}

    def register(self, plugin_id):
        plugin_id = identifier(plugin_id)
        with mutation_lock(self.home):
            self._recover()
            result = self._register(plugin_id)
        if plugin_id == "network-capture":
            self._add_capture_registration_readiness(result)
        elif plugin_id == "isolated-browser":
            self._add_browser_registration_onboarding(result)
        elif plugin_id in {"antigravity-bridge", "plugin-importer", "git-publisher", "owner-ops", "colab-compute"}:
            self._add_login_registration_onboarding(result, plugin_id)
        return result

    def service(self, action, service_id):
        service_id = identifier(service_id)
        with mutation_lock(self.home):
            self._recover()
            state = self.state()
            if service_id not in state["services"]:
                raise ToolboxError("Install a plugin that requires this service first")
            if action == "start":
                self._verify_installed(state["services"][service_id])
                return services.start(self.home, service_id, state["services"][service_id])
            if action == "stop":
                return services.stop(self.home, service_id)
            raise ToolboxError("Unknown service action")

    def status(self):
        state = self.state()
        return {"plugins": state["plugins"], "services": {
            key: {"installed_version": value["version"], **services.probe(self.home, key)}
            for key, value in state["services"].items()},
            "recovery_pending": (self.home / "transaction.json").exists()}

    def lhomedesk_chat(self, request, thread_id):
        """For the host client already serving the chat, never an MCP or CLI argument."""
        from .lhomedesk import LHomeDeskChat
        return LHomeDeskChat(self, request, thread_id)

    def verify(self, plugin_id):
        state = self.state()
        if plugin_id not in state["plugins"]:
            raise ToolboxError("Plugin is not prepared")
        item = state["plugins"][plugin_id]
        self._verify_installed(item)
        checks = {}
        for key, digest in item["requires"].items():
            service = state["services"][key]
            self._verify_installed(service)
            status = services.probe(self.home, key)
            checks[key] = {**status, "healthy": status["running"] and status.get("version") == service["version"]
                           and service["source_sha256"] == digest}
        result = {"plugin": plugin_id, "files_valid": True, "services": checks,
                "services_healthy": all(x["healthy"] for x in checks.values()),
                "native_registered": item["native_registered"],
                "native_marketplace": item.get("native_marketplace", "unknown (older receipt)"),
                "codex_session_loaded": "unknown; verify the actual tool in a new Codex session"}
        if plugin_id == "network-capture":
            result["capture_readiness"] = self._capture_readiness(item)
        elif plugin_id == "isolated-browser":
            result["browser_onboarding"] = self._browser_onboarding(item)
        elif plugin_id == "lhomedesk-debug":
            result["chat_binding"] = {
                "state": "unverified_outside_host",
                "next_check": "Check health(check_connection_context=true) in the affected chat. "
                              "The owning client can use Manager.lhomedesk_chat(request, current_thread_id).check().",
                "if_missing": "Use the owning client's same-version repair, or save work and fully restart "
                              "the client before resuming that chat. Do not replay an unknown install."}
        return result

    def rollback(self, plugin_id, register=False):
        plugin_id = identifier(plugin_id)
        if register:
            raise ToolboxError("Native historical rollback is not supported by this Git-main installer. No state changed. Use rollback without --register-codex only to restore local artifacts/services; it does not roll back the Codex plugin.")
        with mutation_lock(self.home):
            self._recover()
            before = self.state()
            current = before["plugins"].get(plugin_id)
            if not current or not current.get("previous_receipt"):
                raise ToolboxError("No previous version receipt")
            receipt = read_json(inside(self.home, f"history/{plugin_id}/{current['previous_receipt']}.json"))
            previous = receipt["plugin"]
            if previous is None:
                raise ToolboxError("This was the first installation; no previous version to restore")
            self._verify_installed(previous)
            self._conflicts(before, plugin_id, previous.get("requires", {}))
            after = deepcopy(before)
            restored = deepcopy(previous)
            restored["native_registered"] = False
            after["plugins"][plugin_id] = restored
            for key, value in receipt["services"].items():
                if value is not None:
                    self._verify_installed(value)
                    after["services"][key] = value
            running = [key for key in receipt["services"] if services.probe(self.home, key)["running"]]
            for key in running:
                services.stop(self.home, key)
            self._commit(before, after)
            errors = []
            for key in running:
                try:
                    services.start(self.home, key, after["services"][key])
                except Exception:
                    errors.append(key)
            return {"plugin": plugin_id, "version": previous["version"], "rolled_back": True,
                    "native_plugin_rolled_back": False,
                    "registration": {"status": "not_requested"}, "restart_failures": errors, "data_preserved": True}

    def refresh(self, ref="main"):
        """Fetch a new immutable source snapshot without changing the user's checkout."""
        import re
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", ref) or ".." in ref:
            raise ToolboxError("Invalid Git ref")
        if not self.repo or not (self.repo / ".git").exists():
            raise ToolboxError("Refresh requires a Git checkout; ZIP users should download the next release")
        git = shutil.which("git")
        if not git:
            raise ToolboxError("Git is required to refresh")
        def run(args):
            return self._git(self.repo, args)
        with mutation_lock(self.home):
            run(["fetch", self.catalog().marketplace_source, ref])
            commit = run(["rev-parse", "FETCH_HEAD^{commit}"])
            if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
                raise ToolboxError("Unexpected Git commit ID")
            destination = self.home / "sources" / commit
            if not destination.exists():
                destination.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
                    archive = Path(temp) / "source.zip"
                    run(["archive", "--format=zip", "--output", str(archive), commit])
                    payload = Path(temp) / "payload"
                    payload.mkdir()
                    safe_unzip(archive, payload)
                    Catalog(payload).verify()
                    os.replace(payload, destination)
            else:
                Catalog(destination).verify()
            return {"commit": commit, "snapshot_repo": str(destination), "installed_changed": False,
                    "next": "Use --repo snapshot_repo to plan and update selected plugins; review code before executing it"}
