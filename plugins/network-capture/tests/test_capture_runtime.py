"""Synthetic metadata/lifecycle tests. No driver, capture, UI or installer launched."""

import io
import json
from pathlib import Path
import queue
import sys
import tempfile
import unittest
from unittest.mock import patch, PropertyMock
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capture.engine_session import CaptureController, _EOF
from capture.store import Store
from main import Api, tools


def packet(sequence=1):
    return {
        "type": "packet", "sequence": sequence, "time_ns": 1700000000000000000,
        "interface_id": 0, "src": "192.0.2.12", "dst": "198.51.100.23",
        "sport": 32190, "dport": 80, "protocol": "HTTP", "length": 150,
        "direction": "unknown", "summary": "SECRET_RAW_SUMMARY",
        "fields": {
            "http_method": "GET", "http_host": "example.invalid",
            "http_path": "/SECRET_PATH?token=SECRET_QUERY",
            "Authorization": "synthetic-SECRET_AUTH", "Cookie": "synthetic-SECRET_COOKIE",
            "payload": "SECRET_PAYLOAD", "tls_content_type": 22,
            "tls_record_version": 771,
        },
    }


class FakeInput(io.BytesIO):
    def close(self):
        self.written = self.getvalue()
        super().close()


class FakeOutput:
    def __init__(self):
        self.queue = queue.Queue()

    def readline(self, _size):
        return self.queue.get(timeout=5)

    def close(self):
        pass


class FakeHelper:
    def __init__(self):
        self.stdin = FakeInput()
        self.stdout = FakeOutput()

    def emit(self, value):
        self.stdout.queue.put(json.dumps(value).encode("utf-8") + b"\n")

    def eof(self):
        self.stdout.queue.put(b"")

    def wait(self):
        return 0


class CaptureRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / "runtime"
        self.store = Store(self.home)

    def wait_until(self, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(0.025)
        self.fail("Timed out waiting for live commit")

    def test_health_does_not_create_runtime_and_mcp_has_no_capture_commands(self):
        api = Api(self.home)
        self.assertFalse(self.home.exists())
        health = api.dispatch("health", {})
        self.assertFalse(health["driver_live_check_performed"])
        self.assertFalse(self.home.exists())
        self.assertEqual(api.dispatch("status", {})["state"], "idle")
        self.assertEqual(api.dispatch("list_sessions", {})["sessions"], [])
        self.assertFalse(self.home.exists())
        names = {tool["name"] for tool in tools()}
        self.assertEqual(names, {"health", "open_ui", "status", "interfaces", "list_sessions",
                                 "read_packets", "packet_detail", "summary", "export_manifest"})
        for name in ("start", "stop", "retry_parser"):
            with self.assertRaises(ValueError):
                api.dispatch(name, {})

    def test_metadata_redaction_and_independent_readers(self):
        self.store.initialize()
        session_id = self.store.new_session("synthetic adapter")
        self.store.transition(session_id, "capturing")
        self.store.ingest(session_id, [packet(1)])
        a = Store(self.home).read_packets(session_id, cursor=0, limit=1)
        b = Store(self.home).read_packets(session_id, cursor=0, limit=1)
        self.assertEqual(a, b)
        self.assertEqual(a["state"], "capturing")
        self.assertEqual(a["packets"][0]["interface_id"], 0)
        self.assertNotIn("SECRET", json.dumps(a))
        self.assertNotIn("Authorization", a["packets"][0]["fields"])
        self.assertNotIn("Cookie", a["packets"][0]["fields"])
        self.assertEqual(a["packets"][0]["fields"]["http_method"], "GET")
        cursor = a["next_cursor"]
        self.store.ingest(session_id, [packet(1), packet(2)])
        after = self.store.read_packets(session_id, cursor=cursor)
        self.assertEqual([item["sequence"] for item in after["packets"]], [2])
        self.assertEqual(self.store.packet_detail(session_id, cursor)["sequence"], 1)
        stats = self.store.summary(session_id)
        self.assertEqual(stats["session"]["packet_count"], 2)
        self.assertEqual(stats["protocols"][0]["bytes"], 300)
        self.assertIsNone(stats["session"]["captured_packets"])
        self.assertIsNone(stats["session"]["capture_dropped"])

    def test_live_helper_stream_and_independent_parser_failure(self):
        self.store.initialize()
        dummy = Path(self.temp.name) / "fake.py"
        dummy.touch()
        controller = CaptureController(self.store)
        helper = FakeHelper()
        with patch("capture.engine_session.subprocess.Popen", return_value=helper) as popen:
            session_id = controller.start("synthetic", {"interfaces": ["synthetic"]}, dummy)
        self.assertIn("--config", popen.call_args.args[0])
        self.assertEqual(controller.start("synthetic", {}, dummy), session_id)
        helper.emit({"type": "ready", "session_id": session_id, "coverage": {
            "interfaces": [{"id": r"\Device\NPF_Loopback", "name": "Loopback"}]}})
        helper.emit(packet(1))
        self.wait_until(lambda: self.store.latest()["packet_count"] == 1)
        self.assertEqual(self.store.latest()["state"], "capturing")
        helper.emit({"type": "parser_error", "code": "PARSER_FAILED", "message": "SECRET"})
        self.wait_until(lambda: self.store.latest()["parser_status"] == "failed")
        self.assertEqual(self.store.latest()["state"], "capturing")
        controller.retry_parser()
        helper.emit({"type": "stats", "parser_status": "running", "parser_stream_bytes": 150,
                     "captured_bytes": 500, "capture_dropped": None})
        helper.emit(packet(2))
        self.wait_until(lambda: self.store.latest()["packet_count"] == 2)
        self.assertTrue(controller.active)
        self.assertIsNone(self.store.latest()["parser_error_code"])
        controller.stop()
        controller.stop()
        self.assertEqual(helper.stdin.written, b'{"command":"retry_parser"}\n{"command":"stop"}\n')
        helper.emit({"type": "stopped", "reason": "user_stop", "cleanup_ok": True, "cleanup_errors": [],
                     "parser_status": "complete"})
        helper.eof()
        controller.worker.join(5)
        self.assertFalse(controller.worker.is_alive())
        self.assertEqual(self.store.latest()["state"], "stopped")
        self.assertEqual(self.store.latest()["parser_status"], "complete")
        self.assertEqual(self.store.latest()["stop_reason"], "user_stop")
        self.assertTrue(self.store.latest()["cleanup_ok"])

    def test_stop_writes_even_if_metadata_transition_fails(self):
        self.store.initialize()
        helper = FakeHelper()
        controller = CaptureController(self.store)
        controller.process = helper
        controller.session_id = self.store.new_session("synthetic")
        with patch.object(CaptureController, "active", new_callable=PropertyMock, return_value=True):
            with patch.object(self.store, "transition", side_effect=RuntimeError("disk unavailable")):
                controller.stop()
        self.assertEqual(helper.stdin.written, b'{"command":"stop"}\n')

    def test_eof_ingest_failure_does_not_wait_for_second_eof(self):
        self.store.initialize()
        helper = FakeHelper()
        controller = CaptureController(self.store)
        session_id = self.store.new_session("synthetic")
        events = queue.Queue()
        events.put(packet())
        events.put(_EOF)
        import threading
        with patch.object(self.store, "ingest", side_effect=RuntimeError("disk unavailable")):
            worker = threading.Thread(target=controller._ingest, args=(session_id, helper, events), daemon=True)
            worker.start()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.store.latest()["state"], "failed")
        self.assertIsNone(self.store.latest()["cleanup_ok"])

    def test_terminal_and_stop_transitions_do_not_regress(self):
        self.store.initialize()
        session_id = self.store.new_session("synthetic")
        self.store.transition(session_id, "stopping")
        self.store.transition(session_id, "capturing")
        self.assertEqual(self.store.latest()["state"], "stopping")
        self.store.transition(session_id, "stopped", cleanup_ok=True)
        self.store.transition(session_id, "stopping")
        self.assertEqual(self.store.latest()["state"], "stopped")
        manifest = self.store.export_manifest(session_id)
        self.assertFalse(manifest["pcap_complete"])
        self.assertTrue(manifest["pcap_path"].endswith("capture.pcapng"))


if __name__ == "__main__":
    unittest.main()
