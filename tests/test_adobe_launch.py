"""Host discovery, installed-controller delegation, real pipes and cross-process exclusion."""
from contextlib import contextmanager
from pathlib import Path
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1] / "plugins"
PS = ROOT / "adobe-photoshop"
QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)
sys.path.insert(0, str(PS))
try:
    spec = importlib.util.spec_from_file_location("adobe_host_for_test", PS / "host.py")
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
finally:
    sys.path.pop(0)


class LaunchTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(temp)
        self.enterContext(patch.dict(os.environ, {"ProgramW6432": temp, "LOCALAPPDATA": temp}))
        self.enterContext(patch.object(host, "start_entries", return_value=[]))
        self.plugin = "adobe-photoshop"
        self.exe = self.path / "Adobe/Adobe Photoshop 2026/Photoshop.exe"
        self.exe.parent.mkdir(parents=True)
        self.exe.touch()

    def test_start_menu_discovery_checks_name_path_and_preserves_signature_notice(self):
        custom = self.path / "custom" / "Adobe Animate 2023" / "Animate.exe"
        custom.parent.mkdir(parents=True)
        custom.touch()
        entries = [
            {"name": "Adobe Animate 2023", "path": str(custom), "signature": "HashMismatch"},
            {"name": "Adobe Animate Helper 2023", "path": str(custom), "signature": "Valid"},
            {"name": "Adobe Animate 2023", "path": str(self.exe), "signature": "Valid"},
        ]
        self.assertEqual(host.registered_installations("adobe-animate", entries), [(2023, custom, "HashMismatch")])
        with patch.object(host, "start_entries", return_value=entries), patch.object(host, "observe", return_value={"state": "not_observed"}):
            self.assertEqual(host.installations("adobe-animate"), [custom])
            info = host.host_action("adobe-animate", False)
        self.assertEqual(info["signature_status"][0]["status"], "HashMismatch")
        self.assertIn("signature_notice", info)
        self.assertFalse(info["dispatched"])

    def test_failed_registration_probe_is_not_reported_as_absent(self):
        with patch.object(host, "start_entries", return_value=None):
            info = host.host_action("adobe-animate", False)
        self.assertEqual(info["state"], "discovery_incomplete")
        self.assertEqual(info["registration_probe"], "unavailable")

    def test_packages_and_tools_without_prepared_runtime(self):
        for plugin, (name, suffix) in host.PRODUCTS.items():
            with self.subTest(plugin=plugin):
                root = ROOT / plugin
                for source in ("main.py", "host.py", "controller.py"):
                    self.assertEqual((root/source).read_bytes(), (PS/source).read_bytes())
                app = self.path / "Adobe" / ("Adobe " + name + " 2026") / suffix
                app.parent.mkdir(parents=True, exist_ok=True)
                app.touch()
                self.assertEqual(host.installations(plugin), [app])
                cmd = [sys.executable, "-B", str(root/"main.py"), "--home", str(self.path), "mcp"]
                requests = [
                    {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                    {"method": "notifications/initialized"},
                    {"id": 2, "method": "tools/list"},
                    {"id": 3, "method": "tools/call", "params": {"name": host.definitions(plugin)[0]["name"],
                                                                  "arguments": {"executable": "other.exe"}}},
                    {"id": 4, "method": "tools/call", "params": {"name": host.definitions(plugin)[1]["name"]}},
                ]
                result = subprocess.run(cmd, input=b"".join(json.dumps(dict(row, jsonrpc="2.0")).encode()+b"\n" for row in requests),
                                        capture_output=True, creationflags=QUIET, timeout=20, check=True)
                init, tools, refused, observation = [json.loads(row)["result"] for row in result.stdout.splitlines()]
                self.assertEqual(init["protocolVersion"], "2025-03-26")
                self.assertEqual(tools["tools"], host.definitions(plugin))
                self.assertTrue(refused["isError"])
                self.assertFalse(json.loads(observation["content"][0]["text"])["dispatched"])

    def test_only_controller_shared_launch_and_exact_pid_window(self):
        for plugin in host.PRODUCTS:
            engine = Mock()
            engine.prepare_session.return_value = {"session_ticket": "ticket"}
            engine.new_session.return_value = {"session_id": "sid", "session_key": "secret", "mode": "shared"}
            engine.launch_app.return_value = {"operation_id": "op", "state": "completed",
                                               "result": {"started": True, "pid": 45, "startup_no_activate_requested": True}}
            for pid in (45, 46):
                with patch.object(host, "installations", return_value=[self.exe]), patch.object(
                    host, "installed_engine", return_value=engine
                ), patch.object(host, "observe", side_effect=[{"state": "not_observed"},
                                                              {"state": "window_observed", "pids": [pid]}]):
                    result = host.invoke(plugin, True)
                self.assertEqual(result["state"], "window_observed" if pid == 45 else "window_unverified")
                self.assertFalse(result["bridge_verified"])
                self.assertNotIn("secret", str(result))
                self.assertEqual(engine.launch_app.call_args.args, ("sid", "secret"))
                self.assertEqual(set(engine.launch_app.call_args.kwargs), {"request_id", "executable"})
                self.assertEqual(engine.launch_app.call_args.kwargs["executable"], str(self.exe))
                self.assertEqual(engine.new_session.call_args.kwargs["mode"], "shared")
                engine.close_session.assert_called_once_with("sid", "secret")
                engine.shutdown.assert_called_once()
                engine.reset_mock()

    def test_no_window_control_or_launch_for_existing_host(self):
        with patch.object(host, "installed_engine") as controller:
            for state in ("window_observed", "process_running"):
                with patch.object(host, "observe", return_value={"state": state}):
                    self.assertEqual(host.invoke(self.plugin, True)["state"], state)
            controller.assert_not_called()

    def test_refusal_and_unknown_are_final_without_fallback(self):
        engine = Mock()
        engine.new_session.return_value = {"session_id": "sid", "session_key": "key", "mode": "shared"}
        engine.prepare_session.return_value = {"session_ticket": "ticket"}
        with patch.object(host, "installed_engine", side_effect=host.ControllerError("CONTROLLER_DISABLED")), patch.object(
                host, "observe", return_value={"state": "not_observed"}):
            self.assertEqual(host.invoke(self.plugin, True)["code"], "CONTROLLER_DISABLED")

        for state in ("rejected", "unknown"):
            engine.launch_app.return_value = {"operation_id": "id", "state": state, "result": {}}
            with patch.object(host, "installed_engine", return_value=engine), patch.object(
                    host, "observe", return_value={"state": "not_observed"}):
                result = host.invoke(self.plugin, True)
            self.assertEqual(result["state"], state)
            engine.launch_app.assert_called_once()
            engine.reset_mock()
    def test_pending_unknown_blocks_another_process_and_status_is_read_only(self):
        runner = """
from pathlib import Path
from unittest.mock import Mock
import host, json, sys
engine = Mock()
engine.prepare_session.return_value = {"session_ticket": "ticket"}
engine.new_session.return_value = {"session_id":"sid", "session_key":"private-key", "mode":"shared"}
def dispatch(*args, **kwargs):
    with Path("dispatch-count.txt").open("a") as stream:
        stream.write("1")
    return {"state":"unknown","operation_id":"same-op","result":{"title":"private-doc"}}
engine.launch_app.side_effect = dispatch
host.installed_engine = lambda:engine
host.observe = lambda paths: {"state": "not_observed"}
print(json.dumps(host.invoke("adobe-photoshop", sys.argv[1]=="launch")))
"""
        def invoke(action):
            result = subprocess.run([sys.executable, "-B", "-c", runner, action], cwd=self.path,
                                    env={**os.environ, "PYTHONPATH": str(PS)}, creationflags=QUIET,
                                    capture_output=True, timeout=15, check=True)
            return json.loads(result.stdout)
        first = invoke("launch")
        marker = host.resource(self.plugin).with_suffix(".launch.json")
        saved = marker.read_bytes()
        self.assertEqual(set(json.loads(saved)), {"request_id", "operation_id", "state"})
        self.assertEqual(first["operation_id"], "same-op")
        for result in (invoke("status"), invoke("launch")):
            self.assertEqual(result["pending_launch"]["operation_id"], "same-op")
            self.assertEqual(result["pending_launch"]["request_id"], first["request_id"])
            self.assertFalse(result["dispatched"])
            self.assertFalse(result["retry"])
            self.assertEqual(marker.read_bytes(), saved)
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["observation"]["state"], "not_observed")
        self.assertEqual((self.path / "dispatch-count.txt").read_text(), "1")
        with patch.object(host, "observe", return_value={"state":"window_observed","pids":[4]}):
            self.assertEqual(host.invoke(self.plugin, True)["observation"]["state"], "window_observed")
            self.assertEqual(marker.read_bytes(), saved)

    def test_lost_receipt_and_corrupt_marker_both_fail_closed(self):
        engine = Mock()
        engine.new_session.return_value = {"session_id": "sid", "session_key": "key", "mode": "shared"}
        engine.prepare_session.return_value = {"session_ticket": "ticket"}
        engine.launch_app.side_effect = TimeoutError()
        with patch.object(host, "installed_engine", return_value=engine), patch.object(
                host, "observe", return_value={"state": "not_observed"}):
            first = host.invoke(self.plugin, True)
            self.assertEqual(first["state"], "unknown")
            self.assertEqual(host.invoke(self.plugin, True)["request_id"], first["request_id"])
            host.resource(self.plugin).with_suffix(".launch.json").write_bytes(b"{")
            self.assertEqual(host.invoke(self.plugin, True)["code"], "LAUNCH_RECORD_UNREADABLE")
            engine.launch_app.assert_called_once()

    def test_real_stdio_bridge_merge_utf8_and_actual_lock_contention(self):
        child = r'''
import sys,json,time
for line in sys.stdin.buffer:
    r = json.loads(line)
    if r["method"] == "tools/list":
        result = {"tools": [{"name": "原工具"}]}
    else:
        result = {"ok": True, "payload": r["params"]["arguments"]}
    print(json.dumps({"jsonrpc":"2.0","id":r["id"],"result":result}), flush=True)
'''
        runner = "import host,sys;sys.exit(host.serve('adobe-photoshop',[sys.executable,'-B','-c',sys.argv[1]],creationflags=host.subprocess.CREATE_NO_WINDOW if sys.platform=='win32' else 0))"
        with subprocess.Popen([sys.executable, "-B", "-c", runner, child], cwd=PS, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=QUIET) as server:
            def call(ident, method, **params):
                request = {"jsonrpc": "2.0", "method": method, "id": ident, "params": params}
                server.stdin.write((json.dumps(request, ensure_ascii=False)+"\n").encode())
                server.stdin.flush()
                return json.loads(server.stdout.readline())["result"]
            self.assertEqual([t["name"] for t in call(1, "tools/list")["tools"]],
                             ["原工具", "photoshop_open_app", "photoshop_app_status"])
            with host.acquire(self.plugin):
                with host.acquire("adobe-animate", timeout=0):
                    self.assertIsNone(host.acquire(self.plugin, timeout=0))
                conflict = call(2, "tools/call", name="write", arguments={"title": "测试"})
                self.assertFalse(json.loads(conflict["content"][0]["text"])["dispatched"])
            result = call(3, "tools/call", name="write", arguments={"title": "测试"})
            self.assertEqual(result["payload"]["title"], "测试")
            server.stdin.close()
            self.assertEqual(server.wait(timeout=10), 0, server.stderr.read())
