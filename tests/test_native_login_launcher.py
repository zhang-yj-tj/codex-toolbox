"""Disposable native registration + in-process controller protocol fixtures.

The fake controller creates a hidden, non-GUI Python child and reports synthetic
windows. Production Windows CoWork state and real credentials are never used.
"""
import importlib.util
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env


REPO = Path(__file__).resolve().parents[1]
PLUGINS = REPO / "plugins"
NAMES = ("antigravity-bridge", "plugin-importer", "git-publisher", "owner-ops")
VERSION = "0.2.3"
FAKE = '''
import ctypes as c
from ctypes import wintypes as w
import json, os, subprocess, sys
from pathlib import Path

base = Path(os.environ["NATIVE_LOGIN_TEST_CONTROL"])
safe = {"possible_interference": False, "desktop_changed": False}
def mode(): return (base / "mode").read_text().strip()
def log(name, **data):
    with (base / "events.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"method": name, **data}, ensure_ascii=False) + "\\n")

def creation(pid):
    if os.name != "nt":
        return int((Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[19])
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    kernel.GetProcessTimes.argtypes = [w.HANDLE, *([c.POINTER(w.FILETIME)] * 4)]
    kernel.GetProcessTimes.restype = w.BOOL
    kernel.CloseHandle.argtypes = [w.HANDLE]
    p = kernel.OpenProcess(0x1000, False, pid)
    a, b, d, e = (w.FILETIME() for _ in range(4))
    try:
        if not kernel.GetProcessTimes(p, c.byref(a), c.byref(b), c.byref(d), c.byref(e)):
            raise RuntimeError("creation time unavailable")
        return (a.dwHighDateTime << 32) | a.dwLowDateTime
    finally: kernel.CloseHandle(p)

class TicketFailure(Exception):
    def __init__(self, outcome):
        self.diagnostic = {"ticket_outcome": outcome, "check_state_access": True,
                           "raw_secret": "DO_NOT_RETURN_RAW_EXCEPTION"}
        super().__init__("DO_NOT_RETURN_RAW_EXCEPTION")

class Engine:
    def health(self):
        log("health")
        return {"plugin": "windows-cowork", "version": "0.2.3", "windows": True, "powershell_available": True}
    def prepare_session(self):
        log("prepare_session")
        if mode().startswith("ticket_"): raise TicketFailure(mode()[7:])
        return {"session_ticket": "test-private-ticket"}
    def new_session(self, **kwargs):
        assert kwargs.pop("session_ticket") == "test-private-ticket"
        log("new_session", **kwargs)
        return {"mode": "shared", "session_id": "test-private-session-id", "session_key": "test-private-session-key"}
    def launch_app(self, **kwargs):
        assert kwargs.pop("session_id") == "test-private-session-id"
        assert kwargs.pop("session_key") == "test-private-session-key"
        log("launch_app", **kwargs)
        if mode() == "unknown": return {"state": "unknown", "result": {}}
        if mode() == "rejected": return {"state": "rejected", "result": {}}
        cmd = "import sys,time;from pathlib import Path;p=Path(sys.argv[1]);deadline=time.monotonic()+45\\nwhile not p.exists() and time.monotonic()<deadline: time.sleep(.08)"
        self.child = subprocess.Popen([sys.executable, "-B", "-I", "-S", "-c", cmd, str(base / "close")],
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), shell=False)
        self.pid = self.child.pid
        args = kwargs["arguments"]
        result = Path(args[args.index("--interaction-result") + 1])
        ident = args[args.index("--interaction-id") + 1]
        receipt = {"interaction_id": ident, "state": "shown"}
        result.write_text(json.dumps(receipt), encoding="utf-8")
        if "--user-foreground" in args:
            self.foreground_receipt = result, receipt
        return {"state": "completed", "result": {"pid": self.pid, "process_start": creation(self.pid),
                 "started": True, "interaction": safe, "window_not_yet_verified": True}}
    def list_windows(self, **cap):
        log("list_windows")
        if mode() == "delay" and not (base / "map").exists():
            return {"mode": "shared", "interaction": safe, "windows": []}
        if mode() == "hidden":
            return {"mode": "shared", "interaction": safe, "windows": []}
        unrelated = {"pid": self.pid + 1, "class": "Other", "title": "DO_NOT_RETURN_WINDOW_TITLE"}
        window = {"pid": self.pid, "class": "CoWorkTkHost_123", "taskbar_eligible": True,
                  "topmost": False, "identity": "our-window", "window_ref": "test-private-ref"}
        if mode() == "topmost": window["topmost"] = True
        windows = [unrelated, window] if self.child.poll() is None else [unrelated]
        return {"mode": "shared", "interaction": safe, "windows": windows}
    def claim_window(self, **cap):
        log("claim_window")
        if hasattr(self, "foreground_receipt") and mode() != "foreground_denied":
            result, receipt = self.foreground_receipt
            receipt.update(foreground_verified=True)
            result.write_text(json.dumps(receipt), encoding="utf-8")
            del self.foreground_receipt
        return {"window_lease": "test-private-lease", "window": {"identity": "our-window"}}
    def release_window(self, **cap): log("release_window")
    def close_session(self, **cap): log("close_session")
    def shutdown(self): log("shutdown")
'''


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LAUNCHERS = {name: load("test_login_" + name.replace("-", "_"), PLUGINS / name / "interaction_launcher.py") for name in NAMES}
STORAGE = load("test_login_storage", PLUGINS / "toolbox-manager/toolbox/storage.py")


class NativeLoginLauncherTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="login-fixture-")
        self.addCleanup(self.temp.cleanup)
        folder = Path(self.temp.name)
        self.toolbox = folder / "测试工具库"
        self.toolbox.mkdir()
        self.codex = folder / "codex"
        self.cache = self.codex / "plugins/cache/codex-toolbox/windows-cowork" / VERSION
        (self.cache / "cowork").mkdir(parents=True)
        self.control = folder / "controller-test"
        self.control.mkdir()
        (self.control / "mode").write_text("ready", encoding="utf-8")
        self.enterContext(fixture_env({"CODEX_HOME": str(self.codex), "TOOLBOX_HOME": str(self.toolbox),
                                               "NATIVE_LOGIN_TEST_CONTROL": str(self.control), "LOCALAPPDATA": str(folder / "local"),
                                               "AGY_BRIDGE_HOME": str(folder / "反重力"), "GIT_PUBLISHER_HOME": str(folder / "发布器"),
                                               "OWNER_OPS_HOME": str(folder / "维护工具")}))
        self.addCleanup(self.cleanup_worker)
        (self.cache / "main.py").write_text(FAKE, encoding="utf-8")
        (self.cache / "cowork/engine.py").write_text("# synthetic\n", encoding="utf-8")
        (self.cache / "cowork/tk_host.py").write_text("# synthetic\n", encoding="utf-8")
        self.write_json(self.cache / "plugin.json", {"name": "windows-cowork", "version": VERSION})
        self.write_json(self.cache / "mcp.json", {"mcpServers": {"windows-cowork": {
            "type": "stdio", "command": "python", "args": ["-B", "${PLUGIN_ROOT}/main.py", "--stdio"], "cwd": "${PLUGIN_ROOT}"}}})
        self.enabled(True)
        self.receipt = {"native_registered": True, "version": VERSION, "source_sha256": STORAGE.tree_digest(self.cache),
                        "native_installed_path": str(self.cache), "native_marketplace": "codex-toolbox",
                        "marketplace_source": "https://example.invalid/toolbox.git"}
        self.register()
        self.launcher = LAUNCHERS[NAMES[0]]

    @staticmethod
    def write_json(path, value):
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def enabled(self, value):
        (self.codex / "config.toml").write_text('[plugins."windows-cowork@codex-toolbox"]\nenabled = '
                                               + str(value).lower() + '\n', encoding="utf-8")

    def register(self):
        self.write_json(self.toolbox / "state.json", {"plugins": {"windows-cowork": self.receipt}})

    def mode(self, value):
        (self.control / "mode").write_text(value, encoding="utf-8")

    def events(self):
        path = self.control / "events.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def methods(self):
        return [event["method"] for event in self.events()]

    def cleanup_worker(self):
        (self.control / "close").touch()
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            any_running = False
            for name in NAMES:
                path = self.toolbox / name / "interactions/state.json"
                if path.exists():
                    try:
                        rows = json.loads(path.read_text(encoding="utf-8"))["records"]
                        any_running |= any(row["phase"] != "finished" for row in rows.values())
                    except (OSError, ValueError):
                        any_running = True
            if not any_running:
                return
            time.sleep(.1)

    def wait_state(self, request, state, *, window=None, launcher=None, **kwargs):
        launcher = launcher or self.launcher
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            result = launcher.status(request, **kwargs)
            if result["state"] == state and (window is None or result["window_opened"] is window):
                return result
            time.sleep(.1)
        self.fail(f"Expected {state}, received {result}")

    def result_file(self, result, plugin=NAMES[0]):
        return self.toolbox / plugin / "interactions" / (result["interaction_id"] + ".json")

    def test_all_four_copies_and_manager_digest(self):
        files = [(PLUGINS / name / "interaction_launcher.py").read_bytes() for name in NAMES]
        self.assertEqual(files[0], files[1])
        self.assertEqual(files[0], files[2])
        self.assertEqual(files[0], files[3])
        self.assertEqual(self.launcher._tree_digest(self.cache), STORAGE.tree_digest(self.cache))
        self.assertEqual(self.launcher.verify_controller(), self.cache)

    def test_prepared_only_and_disabled_never_start_worker(self):
        self.receipt["native_registered"] = False
        self.register()
        result = self.launcher.launch(wait_seconds=0)
        self.assertEqual(result["error_code"], "CONTROLLER_NOT_INSTALLED")
        self.assertFalse(result["window_requested"])
        self.assertFalse(result["window_opened"])
        self.receipt["native_registered"] = True
        self.register()
        self.enabled(False)
        self.assertEqual(self.launcher.launch(wait_seconds=0)["error_code"], "CONTROLLER_DISABLED")
        self.assertEqual(self.methods(), [])

    def test_tamper_and_escape_refused_even_with_cache_candidate(self):
        source = self.cache.parent.parent.parent.parent / "outside"
        shutil.copytree(self.cache, source)
        self.receipt["native_installed_path"] = str(source)
        self.register()
        self.assertEqual(self.launcher.launch(wait_seconds=0)["error_code"], "CONTROLLER_CACHE_NOT_VERIFIED")
        self.receipt["native_installed_path"] = str(self.cache)
        self.register()
        (self.cache / "main.py").write_text("# modified", encoding="utf-8")
        self.assertEqual(self.launcher.launch(wait_seconds=0)["error_code"], "CONTROLLER_CONTENT_CHANGED")
        self.assertEqual(self.methods(), [])

    def test_receipt_and_mcp_identity_must_match(self):
        # Build the deliberately rejected synthetic URL from explicit URI parts.
        from urllib.parse import urlunsplit
        self.receipt["marketplace_source"] = urlunsplit(("https", "test-user:test-invalid@example.invalid", "/toolbox.git", "", ""))
        self.register()
        self.assertEqual(self.launcher.launch(wait_seconds=0)["error_code"], "CONTROLLER_RECEIPT_INVALID")
        self.receipt["marketplace_source"] = "https://example.invalid/toolbox.git"
        self.write_json(self.cache / "mcp.json", {"mcpServers": {"windows-cowork": {"command": "evil"}}})
        self.receipt["source_sha256"] = STORAGE.tree_digest(self.cache)
        self.register()
        self.assertEqual(self.launcher.launch(wait_seconds=0)["error_code"], "CONTROLLER_ENTRY_UNSUPPORTED")

    def test_mapped_only_after_readback_and_reuse_after_success_until_close(self):
        self.mode("delay")
        pending = self.launcher.launch(request_id="中文请求", wait_seconds=.25)
        self.assertEqual(pending["state"], "starting")
        self.assertTrue(pending["window_requested"])
        self.assertFalse(pending["window_opened"])
        (self.control / "map").touch()
        first = self.wait_state("中文请求", "window_opened", window=True)
        same = self.launcher.launch(request_id="另一个请求", wait_seconds=0)
        self.assertTrue(same["reused"])
        self.assertEqual(same["interaction_id"], first["interaction_id"])
        self.launcher.write_ui_result(self.result_file(first), first["interaction_id"], "completed", signed_in=True)
        complete = self.wait_state("中文请求", "completed", window=True)
        replay = self.launcher.launch(request_id="另一个请求", wait_seconds=0)
        self.assertEqual(replay["interaction_id"], complete["interaction_id"])
        self.assertTrue(replay["window_opened"])
        (self.control / "close").touch()
        final = self.wait_state("中文请求", "completed", window=False)
        self.assertEqual(self.launcher.status(interaction_id=first["interaction_id"])["interaction_id"], first["interaction_id"])
        self.assertEqual(final["interaction_id"], complete["interaction_id"])
        methods = self.methods()
        self.assertEqual(methods.count("prepare_session"), 1)
        self.assertEqual(methods.count("launch_app"), 1)
        self.assertEqual(methods.count("release_window"), 1)
        self.assertEqual(methods.count("close_session"), 1)
        event = next(e for e in self.events() if e["method"] == "launch_app")
        self.assertTrue(event["independent_instance"])
        self.assertEqual(event["arguments"][event["arguments"].index("--cowork-root") + 1], str(self.cache))
        self.assertIn(str(PLUGINS / NAMES[0] / "background_ui.py"), event["arguments"])
        self.assertEqual(next(e for e in self.events() if e["method"] == "new_session")["mode"], "shared")
        persisted = (self.toolbox / NAMES[0] / "interactions/state.json").read_text(encoding="utf-8")
        self.assertNotIn("中文请求", persisted)
        self.assertNotIn("test-private-", persisted + json.dumps(complete))
        self.assertNotIn("DO_NOT_RETURN_WINDOW_TITLE", persisted + json.dumps(complete))

    def test_unknown_receipt_blocks_new_request_and_ticket_failure_is_sanitized(self):
        self.mode("ticket_created")
        result = self.launcher.launch(request_id="first", wait_seconds=8)
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["ticket_outcome"], "created")
        self.assertTrue(result["check_state_access"])
        self.assertFalse(result["automatic_retry"])
        again = self.launcher.launch(request_id="second", wait_seconds=0)
        self.assertTrue(again["reused"])
        self.assertEqual(again["interaction_id"], result["interaction_id"])
        self.assertEqual(self.methods().count("prepare_session"), 1)
        self.assertNotIn("launch_app", self.methods())
        self.assertNotIn("DO_NOT_RETURN_RAW_EXCEPTION", json.dumps(result))

    def test_rejected_launch_has_no_window_and_unknown_launch_is_not_replayed(self):
        self.mode("rejected")
        result = self.launcher.launch(request_id="rejected", wait_seconds=8)
        self.assertEqual(result["state"], "failed")
        self.assertFalse(result["window_opened"])
        self.mode("unknown")
        again = self.launcher.launch(request_id="new", wait_seconds=8)
        self.assertEqual(again["state"], "unknown")
        final = self.launcher.launch(request_id="third", wait_seconds=0)
        self.assertEqual(final["interaction_id"], again["interaction_id"])
        self.assertEqual(self.methods().count("launch_app"), 2)

    def test_ambiguous_credential_commit_survives_ui_exit_and_blocks_replay(self):
        launcher = LAUNCHERS["plugin-importer"]
        for closure in ("process", "window"):
            with self.subTest(closure=closure):
                self.mode("ready")
                (self.control / "close").unlink(missing_ok=True)
                target = self.toolbox / (closure + ".dpapi")
                first = launcher.launch(credential_file=target, request_id="first", wait_seconds=8)
                self.assertEqual(first["state"], "window_opened")
                path = self.result_file(first, "plugin-importer")
                launcher.write_ui_result(path, first["interaction_id"], "failed", error_code="COMMIT_OUTCOME_UNKNOWN")
                pending = self.wait_state("first", "unknown", window=True, launcher=launcher, credential_file=target)
                self.assertEqual(pending["error_code"], "COMMIT_OUTCOME_UNKNOWN")
                if closure == "process":
                    (self.control / "close").touch()
                else:
                    self.mode("hidden")
                final = self.wait_state("first", "unknown", window=False, launcher=launcher, credential_file=target)
                self.assertEqual(final["error_code"], "COMMIT_OUTCOME_UNKNOWN")
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["state"], "failed")
                count = self.methods().count("launch_app")
                repeat = launcher.launch(credential_file=target, request_id="new", wait_seconds=0)
                self.assertEqual(repeat["interaction_id"], first["interaction_id"])
                self.assertEqual(repeat["state"], "unknown")
                self.assertEqual(self.methods().count("launch_app"), count)
                (self.control / "close").touch()

    def test_slow_validation_in_another_launcher_does_not_block_active_receipt(self):
        launcher = LAUNCHERS["plugin-importer"]
        target = self.toolbox / "first.dpapi"
        first = launcher.launch(credential_file=target, request_id="first", wait_seconds=8)
        self.assertEqual(first["state"], "window_opened")
        launcher.write_ui_result(self.result_file(first, "plugin-importer"), first["interaction_id"],
                                 "failed", error_code="COMMIT_OUTCOME_UNKNOWN")
        self.wait_state("first", "unknown", window=True, launcher=launcher, credential_file=target)
        entered = self.control / "validation-started"
        release = self.control / "validation-release"
        # Simulate a slow package hash in another real, hidden launcher process.
        # No new window is opened by that process; it exits with a fixed error.
        script = '''import importlib.util, json, sys, time
from pathlib import Path
spec = importlib.util.spec_from_file_location("fixture_launcher", sys.argv[1])
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)
entered, release, target = map(Path, sys.argv[2:5])
def blocked_validation(*args):
    entered.touch()
    deadline = time.monotonic() + 30
    while not release.exists() and time.monotonic() < deadline:
        time.sleep(.05)
    raise launcher.InteractionError("CONTROLLER_DISABLED")
launcher.verify_controller = blocked_validation
value = launcher.launch(credential_file=target, request_id="other", wait_seconds=0)
print(json.dumps(value))
'''
        child = subprocess.Popen([sys.executable, "-B", "-c", script,
                                  str(PLUGINS / "plugin-importer/interaction_launcher.py"),
                                  str(entered), str(release), str(self.toolbox / "other.dpapi")],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            deadline = time.monotonic() + 5
            while not entered.exists() and time.monotonic() < deadline:
                time.sleep(.05)
            self.assertTrue(entered.exists())
            (self.control / "close").touch()
            final = self.wait_state("first", "unknown", window=False, launcher=launcher, credential_file=target)
            self.assertEqual(final["error_code"], "COMMIT_OUTCOME_UNKNOWN")
            self.assertIsNone(child.poll())
            repeat = launcher.launch(credential_file=target, request_id="repeat", wait_seconds=0)
            self.assertEqual(repeat["interaction_id"], first["interaction_id"])
            self.assertEqual(self.methods().count("launch_app"), 1)
        finally:
            release.touch()
            stdout, stderr = child.communicate(timeout=10)
        self.assertEqual(child.returncode, 0, stderr)
        self.assertEqual(json.loads(stdout)["error_code"], "CONTROLLER_DISABLED")

    def test_parallel_validation_rechecks_registry_before_launching(self):
        launcher = LAUNCHERS["plugin-importer"]
        verify = launcher.verify_controller
        barrier = threading.Barrier(2, timeout=5)

        def concurrent_validation(*args):
            barrier.wait()
            return verify(*args)

        def launch(request):
            return launcher.launch(request_id=request, wait_seconds=8)

        with patch.object(launcher, "verify_controller", side_effect=concurrent_validation), ThreadPoolExecutor(max_workers=2) as pool:
            left, right = list(pool.map(launch, ("one", "two")))
        self.assertEqual(left["state"], "window_opened")
        self.assertEqual(right["state"], "window_opened")
        self.assertEqual(left["interaction_id"], right["interaction_id"])
        self.assertEqual(sum(value["reused"] for value in (left, right)), 1)
        self.assertEqual(self.methods().count("launch_app"), 1)
        launcher.write_ui_result(self.result_file(left, "plugin-importer"), left["interaction_id"], "cancelled")
        (self.control / "close").touch()
        self.wait_state("one", "cancelled", window=False, launcher=launcher)

    def test_busy_snapshot_never_claims_current_window_or_recommends_retry(self):
        launcher = LAUNCHERS["plugin-importer"]
        result = launcher.launch(request_id="original", wait_seconds=8)
        ident = result["interaction_id"]
        launcher.write_ui_result(self.result_file(result, "plugin-importer"), ident, "failed",
                                 error_code="COMMIT_OUTCOME_UNKNOWN")
        self.wait_state("original", "unknown", window=True, launcher=launcher)
        with patch.object(launcher, "_locked", side_effect=launcher.InteractionError("INTERACTION_STATE_BUSY")):
            for reply in (launcher.status("original"), launcher.launch(request_id="new", wait_seconds=0)):
                self.assertEqual(reply["state"], "unknown")
                self.assertEqual(reply["error_code"], "INTERACTION_STATE_BUSY")
                self.assertEqual(reply["interaction_id"], ident)
                self.assertFalse(reply["window_opened"])
                self.assertFalse(reply["automatic_retry"])
                self.assertNotIn("manual_entry", reply)
                self.assertTrue(reply["last_observed"]["window_opened"])
                self.assertEqual(reply["last_observed"]["error_code"], "COMMIT_OUTCOME_UNKNOWN")
                self.assertGreater(reply["last_observed"]["updated"], 0)
        (self.control / "close").touch()
        self.wait_state("original", "unknown", window=False, launcher=launcher)

    def test_worker_loss_before_registry_update_preserves_durable_commit_receipt(self):
        launcher = LAUNCHERS["plugin-importer"]
        ident = "a" * 32
        root = launcher._root()
        root.mkdir(parents=True)
        target = self.toolbox / "credential.dpapi"
        scope = launcher._scope(target)
        row = {"target": str(target), "scope": scope, "created": time.time(), "updated": time.time(),
               "state": "window_opened", "phase": "monitoring", "window_opened": True,
               "worker_pid": 1, "worker_start": 1, "error_code": "", "ticket_outcome": "",
               "check_state_access": False, "device": None}
        launcher._save(root, {"records": {ident: row}, "requests": {}})
        launcher.write_ui_result(root / (ident + ".json"), ident, "failed", error_code="COMMIT_OUTCOME_UNKNOWN")
        with patch.object(launcher, "_process", return_value=("gone", 0)):
            status = launcher.status(interaction_id=ident, credential_file=target)
        self.assertEqual(status["state"], "unknown")
        self.assertEqual(status["error_code"], "COMMIT_OUTCOME_UNKNOWN")
        self.assertFalse(status["window_opened"])
        repeated = launcher.launch(credential_file=target, request_id="retry", wait_seconds=0)
        self.assertEqual(repeated["interaction_id"], ident)
        self.assertEqual(repeated["error_code"], "COMMIT_OUTCOME_UNKNOWN")
        self.assertEqual(self.methods(), [])

    def test_concurrent_receipt_write_never_overwrites_terminal_state(self):
        launcher = LAUNCHERS["plugin-importer"]
        result = launcher.launch(request_id="receipt-concurrency", wait_seconds=8)
        self.assertEqual(result["state"], "window_opened")
        ident = result["interaction_id"]
        path = self.result_file(result, "plugin-importer")
        entered = threading.Event()
        release = threading.Event()
        complete_attempt = threading.Event()
        atomic = launcher._atomic

        def delayed_atomic(target, value, **kwargs):
            if target == path and value.get("state") == "shown":
                entered.set()
                if not release.wait(6):
                    raise RuntimeError("test wait exceeded")
            return atomic(target, value, **kwargs)

        def complete():
            complete_attempt.set()
            launcher.write_ui_result(path, ident, "completed", configured=True)

        with patch.object(launcher, "_atomic", side_effect=delayed_atomic), ThreadPoolExecutor(max_workers=2) as pool:
            delayed = pool.submit(launcher.write_ui_result, path, ident, "shown", "AUTHENTICATION_REJECTED")
            try:
                self.assertTrue(entered.wait(3))
                terminal = pool.submit(complete)
                self.assertTrue(complete_attempt.wait(3))
                # A stale shown writer must finish its locked write before the
                # completion writer can read the previous receipt and replace it.
                time.sleep(.2)
                self.assertFalse(terminal.done())
            finally:
                release.set()
            delayed.result(timeout=5)
            terminal.result(timeout=5)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["state"], "completed")
        with self.assertRaises(launcher.InteractionError):
            launcher.write_ui_result(path, ident, "cancelled")
        (self.control / "close").touch()
        self.wait_state("receipt-concurrency", "completed", window=False, launcher=launcher)

    def observed_exit(self, *, final, fault=None, status="gone", initial=False):
        """The fake host loses observation before the UI writes its final receipt."""
        launcher = LAUNCHERS["git-publisher"]
        root = self.toolbox / "monitor"
        root.mkdir(exist_ok=True)
        ident = "b" * 32
        path = root / (ident + ".json")
        self.write_json(path, {"interaction_id": ident, "state": "shown", "configured": False,
                               "foreground_verified": True})
        engine = Mock()
        cap = {"session_id": "fixture", "session_key": "synthetic"}
        window = {"identity": "verified", "window_ref": "local"}
        engine.claim_window.return_value = {"window_lease": "own", "window": window}
        receipt = {"interaction_id": ident, "state": "completed", "configured": True}
        receipt.update(final)
        def wait(_):
            # Publish only after unknown has been observed, while the claimant
            # is still responsible for its own window. Nothing may relaunch it.
            engine.release_window.assert_not_called()
            if update.call_args.kwargs.get("state") == "unknown":
                self.write_json(path, receipt)
        error = fault or PermissionError("temporary observation read failure")
        states = [("alive", 20)] * (2 if initial else 3) + [(status, 0)]
        with patch.object(launcher, "_window", side_effect=[error] if initial else [window, error]), \
                patch.object(launcher, "_replace_row") as update, \
                patch.object(launcher, "_process", side_effect=states) as check, \
                patch.object(launcher.time, "monotonic", side_effect=[0, 1, 18]), \
                patch.object(launcher.time, "sleep", side_effect=wait):
            answer = launcher._monitor(root, ident, engine, cap, 10, 20)
            self.assertTrue(all(call.args == (10, 20) for call in check.call_args_list))
            self.assertEqual(update.call_args.kwargs["state"], "unknown")
            self.assertFalse(update.call_args.kwargs["window_opened"])
            if initial:
                engine.release_window.assert_not_called()
            else:
                engine.release_window.assert_called_once_with(**cap, window_lease="own")
            engine.launch_app.assert_not_called()
            return answer

    def test_observation_error_reconciles_only_durable_terminal_receipt_after_verified_exit(self):
        self.assertEqual(self.observed_exit(final={}), ("completed", ""))
        for state in ("failed", "cancelled"):
            self.assertEqual(self.observed_exit(final={"state":state,"configured":False}), (state, ""))
        unknown = self.observed_exit(final={"state":"failed","configured":False,"error_code":"COMMIT_OUTCOME_UNKNOWN"})
        self.assertEqual(unknown, ("unknown","COMMIT_OUTCOME_UNKNOWN"))

    def test_monitor_exit_keeps_ambiguous_identity_lease_and_receipt_unknown(self):
        launcher = LAUNCHERS["git-publisher"]
        for reason in ("WINDOW_OBSERVATION_UNKNOWN", "WINDOW_IDENTITY_CHANGED", "WINDOW_IDENTITY_AMBIGUOUS",
                       "WINDOW_PRESENTATION_UNVERIFIED", "WINDOW_LEASE_UNVERIFIED", "UI_RECEIPT_INVALID"):
            with self.subTest(reason=reason):
                self.assertEqual(self.observed_exit(final={},fault=launcher.InteractionError(reason))[0],"unknown")
        for bad in ({"interaction_id":"c"*32},{"configured":False},{"state":"shown","configured":False},
                    {"untrusted":"extra"}):
            with self.subTest(receipt=bad):
                self.assertEqual(self.observed_exit(final=bad)[0],"unknown")
        self.assertEqual(self.observed_exit(final={},status="unknown")[0],"unknown")
        self.assertEqual(self.observed_exit(final={},initial=True)[0],"unknown")

    def test_invalid_topmost_observation_does_not_report_success(self):
        self.mode("topmost")
        result = self.launcher.launch(request_id="topmost", wait_seconds=8)
        self.assertEqual(result["state"], "unknown")
        self.assertFalse(result["window_opened"])
        self.assertNotIn("claim_window", self.methods())

    def test_importer_publisher_and_owner_exact_target_args_and_verified_completion(self):
        for plugin in NAMES[1:]:
            with self.subTest(plugin=plugin):
                launcher = LAUNCHERS[plugin]
                (self.control / "close").unlink(missing_ok=True)
                target = self.toolbox / ("密码凭据.dpapi" if plugin == "plugin-importer" else "发布目录")
                arg = {"credential_file": target} if plugin == "plugin-importer" else {"home": target}
                if plugin == "owner-ops":
                    arg["device"] = "test-router"
                result = launcher.launch(request_id=plugin, wait_seconds=8, **arg)
                self.assertEqual(result["state"], "window_opened")
                if plugin == "owner-ops":
                    conflict = launcher.launch(home=target, device="test-server", wait_seconds=0)
                    self.assertEqual(conflict["error_code"], "OTHER_DEVICE_INTERACTION_ACTIVE")
                    self.assertFalse(conflict["window_requested"])
                path = self.result_file(result, plugin)
                with self.assertRaises(launcher.InteractionError):
                    launcher.write_ui_result(path, result["interaction_id"], "completed", configured=False)
                launcher.write_ui_result(path, result["interaction_id"], "completed", configured=True)
                self.wait_state(plugin, "completed", window=True, launcher=launcher, **arg)
                (self.control / "close").touch()
                self.wait_state(plugin, "completed", window=False, launcher=launcher, **arg)
                launch_event = [e for e in self.events() if e["method"] == "launch_app"][-1]
                args = launch_event["arguments"]
                key = "--credential-file" if plugin == "plugin-importer" else "--home"
                self.assertEqual(args[args.index(key) + 1], str(target))
                self.assertIn(str(PLUGINS / plugin / "background_ui.py"), args)
                self.assertEqual("--user-foreground" in args, plugin == "git-publisher")
                if plugin == "git-publisher":
                    self.assertIs(result["foreground_verified"], True)
                if plugin == "owner-ops":
                    self.assertEqual(args[args.index("--device") + 1], "test-router")
                    self.assertEqual(args[args.index("--purpose") + 1], "login")

    def test_foreground_denied_keeps_verified_window_and_same_request(self):
        launcher = LAUNCHERS["git-publisher"]
        self.mode("foreground_denied")
        request = launcher.launch(request_id="present", wait_seconds=0)
        self.assertEqual(request["state"], "starting")
        ident = request["interaction_id"]
        path = self.result_file(request, "git-publisher")
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            try:
                if launcher.user_foreground_ready(path, ident):
                    break
            except launcher.InteractionError:
                pass
            time.sleep(.1)
        else:
            self.fail("Controller did not claim the login window")
        self.assertEqual(launcher.status("present")["state"], "starting")
        launcher.write_ui_result(path, ident, "shown", error_code="GITHUB_BROWSER_TIMEOUT", foreground_verified=False)
        result = self.wait_state("present", "window_opened", launcher=launcher)
        self.assertEqual(result["state"], "window_opened")
        self.assertTrue(result["window_opened"])
        self.assertIs(result["foreground_verified"], False)
        self.assertEqual(result["error_code"], "GITHUB_BROWSER_TIMEOUT")
        reused = launcher.launch(request_id="present", wait_seconds=0)
        self.assertEqual(reused["interaction_id"], result["interaction_id"])
        self.assertIs(reused["foreground_verified"], False)
        self.assertEqual(self.methods().count("launch_app"), 1)

    def test_foreground_requires_live_worker_to_finish_window_claim(self):
        launcher = LAUNCHERS["git-publisher"]
        ident = "b" * 32
        root = launcher._root()
        root.mkdir(parents=True)
        target, _ = launcher._target()
        row = {"target": str(target), "scope": launcher._scope(target), "created": time.time(),
               "updated": time.time(), "state": "starting", "phase": "launching", "window_opened": False,
               "worker_pid": 1, "worker_start": 1, "error_code": "", "ticket_outcome": "",
               "check_state_access": False, "device": None}
        registry = {"records": {ident: row}, "requests": {}}
        launcher._save(root, registry)
        path = root / (ident + ".json")
        with patch.object(launcher, "_process", return_value=("alive", 1)):
            self.assertFalse(launcher.user_foreground_ready(path, ident))

        lock = launcher._locked
        read = launcher._registry
        waiting = threading.Event()
        reading = threading.Event()

        @contextmanager
        def observed_lock(directory):
            waiting.set()
            with lock(directory):
                yield

        def observed_read(directory):
            reading.set()
            return read(directory)

        def check_worker(pid, started):
            self.assertEqual((pid, started), (1, 1))
            # A second acquisition by this thread succeeds only after the
            # foreground reader releases its registry lock.
            with lock(root):
                return "alive", started

        with (patch.object(launcher, "_locked", observed_lock),
              patch.object(launcher, "_registry", side_effect=observed_read),
              patch.object(launcher, "_process", side_effect=check_worker),
              ThreadPoolExecutor(max_workers=1) as pool):
            with lock(root):
                pending = pool.submit(launcher.user_foreground_ready, path, ident)
                self.assertTrue(waiting.wait(3))
                self.assertFalse(reading.is_set())
                row["phase"] = "monitoring"
                launcher._save(root, registry)
            self.assertTrue(pending.result(timeout=5))
        with patch.object(launcher, "_process", return_value=("gone", 0)):
            with self.assertRaisesRegex(launcher.InteractionError, "WINDOW_UNAVAILABLE"):
                launcher.user_foreground_ready(path, ident)
            self.assertEqual(launcher.status(interaction_id=ident)["state"], "unknown")

    def test_native_foreground_only_uses_owned_visible_window_and_reads_it_back(self):
        ui = load("test_git_user_foreground", PLUGINS / "git-publisher/background_ui.py")
        for pid, foreground, expected_request, verified in (
            (os.getpid(), (30, 20), True, True),
            (os.getpid(), (30, 30), True, False),
            (os.getpid(), (20, 20), False, True),
            (os.getpid() + 1, (), False, False),
        ):
            with self.subTest(pid=pid, foreground=foreground):
                api = Mock()
                api.GetAncestor.return_value = 20
                api.IsWindowVisible.return_value = True
                api.GetForegroundWindow.side_effect = foreground

                def window_owner(hwnd, owner):
                    self.assertEqual(hwnd, 20)
                    owner._obj.value = pid
                    return threading.get_native_id()

                api.GetWindowThreadProcessId.side_effect = window_owner
                with patch.object(ui.ctypes, "WinDLL", return_value=api, create=True):
                    self.assertIs(ui._present_for_user(SimpleNamespace(winfo_id=lambda: 10)), verified)
                if expected_request:
                    api.SetForegroundWindow.assert_called_once_with(20)
                else:
                    api.SetForegroundWindow.assert_not_called()
                if pid == os.getpid():
                    api.SetWindowTextW.assert_called_once_with(20, 'Git 发布器 · 账号登录')
                else:
                    api.SetWindowTextW.assert_not_called()
                if expected_request and not verified:
                    api.FlashWindowEx.assert_called_once()
                    info = api.FlashWindowEx.call_args.args[0]._obj
                    self.assertEqual((info.hwnd, info.dwFlags, info.uCount), (20, 2, 3))
                else:
                    api.FlashWindowEx.assert_not_called()

    def test_receipt_path_and_schema_reject_unreserved_files(self):
        ident = "a" * 32
        root = self.toolbox / NAMES[0] / "interactions"
        root.mkdir(parents=True)
        with self.assertRaises(self.launcher.InteractionError):
            self.launcher.validate_ui_result(root / (ident + ".json"), ident)
        self.assertFalse((root / (ident + ".json")).exists())
        with self.assertRaises(self.launcher.InteractionError):
            self.launcher.validate_ui_result(self.toolbox / "state.json", ident)
        result = self.launcher.launch(request_id="schema", wait_seconds=8)
        receipt = self.result_file(result)
        with self.assertRaises(self.launcher.InteractionError):
            self.launcher.write_ui_result(receipt, result["interaction_id"], "shown", "A_SECRET_TOKEN")
        self.launcher.write_ui_result(receipt, result["interaction_id"], "cancelled")
        (self.control / "close").touch()
        self.wait_state("schema", "cancelled", window=False)

    def test_binary_utf8_cli_and_reject_arbitrary_execution(self):
        self.enabled(False)
        script = PLUGINS / NAMES[0] / "interaction_launcher.py"
        args = [sys.executable, "-B", str(script), "--open", "--request-stdin"]
        def call(value):
            completed = subprocess.run(args, input=json.dumps(value, ensure_ascii=False).encode("utf-8"),
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertEqual(completed.returncode, 0, completed.stderr)
            return json.loads(completed.stdout.decode("utf-8"))
        result = call({"request_id": "中文", "home": str(self.toolbox / "中文路径")})
        self.assertIn("中文路径", result["manual_args"][1])
        self.assertEqual(call({"executable": "other.exe"})["error_code"], "INVALID_LOGIN_ARGUMENTS")


if __name__ == "__main__":
    unittest.main()
