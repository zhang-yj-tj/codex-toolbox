"""Synthetic metadata/lifecycle tests. No driver, capture, UI or installer launched."""

import io
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import unittest
from unittest.mock import patch, PropertyMock, Mock
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capture.engine_session import CaptureController, _EOF
from capture import components, dependencies, windows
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
        self.assertEqual(health["driver_live_check_performed"], os.name == "nt")
        self.assertIn("vc_runtime", health["components"]["dependencies"])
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


class DependencyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "runtime"

    def test_official_installers_pin_versions_and_preserve_winpcap(self):
        for arch in ("x64", "arm64"):
            for name in ("vc_runtime", "wireshark", "npcap"):
                item = dependencies.installer_for(name, arch)
                self.assertTrue(dependencies._official_url(item.url))
                self.assertEqual(len(item.sha256), 64)
                self.assertTrue(dependencies.version_tuple(item.version))
        npcap = dependencies.installer_for("npcap", "x64")
        self.assertEqual(npcap.arguments, ("/winpcap_mode=disabled", "/no_kill=yes"))
        self.assertNotIn("/S", npcap.arguments)
        self.assertEqual(dependencies.installer_for("wireshark", "x64").arguments, ("/S",))
        self.assertIsNone(dependencies.installer_for("wireshark", "x86"))
        self.assertFalse(dependencies._official_url("https://npcap.com.evil.invalid/npcap-1.90.exe"))
        self.assertFalse(dependencies._official_url("http://npcap.com/dist/npcap-1.90.exe"))

    def test_older_vc_runtime_detected_without_installing(self):
        for installed, version, state in ((0, "v14.52.37025.00", "missing"),
                                         (1, "v14.51.36247.00", "outdated"),
                                         (1, "v14.52.37025.00", "available"),
                                         (1, "v14.52.37029.00", "available")):
            with patch.object(dependencies, "registry_values", return_value={"Installed": installed, "Version": version}):
                report = dependencies.installed_runtime("x64", True)
                self.assertEqual(report["state"], state)
        with patch.object(dependencies, "registry_values", return_value=None):
            self.assertEqual(dependencies.installed_runtime("x64", True)["state"], "unknown")
        self.assertFalse(self.home.exists())

    def test_missing_npcap_with_existing_legacy_pcap(self):
        def registration(key, names):
            if key.endswith("WinPcapInst"):
                return {"DisplayName": "WinPcap 4.1.3", "DisplayVersion": "4.1.0.2980"}
            if key.endswith(r"\npf"):
                return {"ImagePath": "fixture"}
            return {}
        with patch.object(dependencies, "registry_values", side_effect=registration), patch.object(
                dependencies, "npcap_status", return_value="NPCAP_NOT_INSTALLED"):
            npc, legacy = dependencies.installed_pcap()
        self.assertEqual(npc["state"], "missing")
        self.assertEqual(legacy["state"], "present")
        self.assertTrue(legacy["npf_service_present"])

    def test_admin_only_or_stopped_driver_is_not_missing(self):
        for code, state in (("NPCAP_ADMIN_REQUIRED", "admin_required"), ("NPCAP_NOT_RUNNING", "driver_stopped"),
                            ("NPCAP_STATUS_UNKNOWN", "unknown")):
            with patch.object(dependencies, "registry_values", return_value={"DisplayVersion": "1.90"}), patch.object(
                    dependencies, "npcap_status", return_value=code):
                self.assertEqual(dependencies.installed_pcap()[0]["state"], state)

    @unittest.skipUnless(os.name == "nt", "Windows dependency planning")
    def test_inventory_plans_missing_partial_and_existing_installations(self):
        ws = {"state": "missing", "version": None, "architecture": None, "source": "not_found",
              "dumpcap_version": None, "tshark_version": None}
        npc = {"state": "missing", "version": None, "driver_code": "NPCAP_NOT_INSTALLED"}
        legacy = {"state": "present"}
        runtime = {"state": "outdated"}
        with ExitStack() as stack:
            stack.enter_context(patch.object(dependencies, "native_architecture", return_value="x64"))
            stack.enter_context(patch.object(dependencies, "installed_wireshark", return_value=ws))
            stack.enter_context(patch.object(dependencies, "installed_pcap", return_value=(npc, legacy)))
            stack.enter_context(patch.object(dependencies, "installed_runtime", return_value=runtime))
            processes = stack.enter_context(patch.object(dependencies, "installer_processes", return_value=[]))
            def action():
                return dependencies.inspect(self.home, None, "not_found")["next_action"]
            self.assertEqual(action(), "INSTALL_VC_RUNTIME")
            runtime["state"] = "available"
            self.assertEqual(action(), "INSTALL_WIRESHARK")
            ws.update(state="incomplete", source="program_files", dumpcap_version="5.0.1")
            self.assertEqual(action(), "INSTALL_WIRESHARK")
            ws["dumpcap_version"] = "5.0.2"
            self.assertEqual(action(), "WIRESHARK_INCOMPLETE")
            ws.update(state="available", version="5.0.2", architecture="x64", tshark_version="5.0.2")
            self.assertEqual(action(), "INSTALL_NPCAP")
            processes.return_value = ["npcap-1.90.exe"]
            self.assertEqual(action(), "INSTALLER_ALREADY_RUNNING")
            processes.return_value = []
            npc.update(state="admin_required", version="1.90", driver_code="NPCAP_ADMIN_REQUIRED")
            self.assertEqual(action(), "NPCAP_ADMIN_REQUIRED")
            npc.update(state="available", driver_code=None)
            report = dependencies.inspect(self.home, None, "not_found")
            self.assertTrue(report["dependencies_ready"])
            self.assertEqual(report["next_action"], "DETECT_INTERFACES")
            self.assertFalse(self.home.exists())

    def test_hash_and_publisher_fail_closed(self):
        sample = self.home.parent / "installer.exe"
        sample.write_bytes(b"synthetic")
        pinned = dependencies.Installer("installer.exe", "1.0", "https://npcap.com/installer.exe", "0" * 64, "Vendor", ())
        with patch.object(dependencies, "_powershell") as checker:
            with self.assertRaisesRegex(dependencies.PreparationError, "INSTALLER_HASH_MISMATCH"):
                dependencies.verify_installer(sample, pinned)
            checker.assert_not_called()
        pinned = dependencies.Installer(pinned.filename, pinned.version, pinned.url,
                                          hashlib.sha256(sample.read_bytes()).hexdigest(), pinned.publisher, ())
        for signature in ({"status": "Valid", "subject": "CN=Other Vendor"},
                          {"status": "NotTrusted", "subject": "CN=Vendor"}):
            with patch.object(dependencies, "_powershell", return_value=Mock(returncode=0, stdout=json.dumps(signature).encode())):
                with self.assertRaisesRegex(dependencies.PreparationError, "INSTALLER_SIGNATURE_INVALID"):
                    dependencies.verify_installer(sample, pinned)

    def test_detection_snapshot_requires_same_local_dependencies(self):
        self.home.mkdir()
        directory = self.home / "tools"
        directory.mkdir()
        for name in ("dumpcap.exe", "tshark.exe"):
            (directory / name).write_bytes(b"fixture")
        report = {"dependencies_ready": True, "next_action": "DETECT_INTERFACES", "boot": "boot-id:1", "dependencies": {
            "vc_runtime": {"version": "fixture"}, "npcap": {"version": "1.90", "admin_only": False, "driver_running": True},
            "wireshark": {"dumpcap_present": True, "tshark_present": True}}}
        interface = {"id": r"\Device\NPF_Loopback", "name": "Fixture"}
        with patch.object(components, "find_wireshark", return_value=(directory, "user_selected")), patch.object(
                dependencies, "inspect", side_effect=lambda *_: {**report}), patch.object(
                components, "_query", return_value={"ok": True, "code": "READY", "interfaces": [interface]}):
            self.assertFalse(components.component_status(self.home)["ready"])
            components.detect(self.home)
            self.assertTrue(components.component_status(self.home)["ready"])
            report["boot"] = "boot-id:2"
            self.assertFalse(components.component_status(self.home)["ready"])
            report["boot"] = "boot-id:1"
            (directory / "dumpcap.exe").write_bytes(b"replacement")
            self.assertFalse(components.component_status(self.home)["ready"])

    @unittest.skipUnless(os.name == "nt", "Windows installation orchestration")
    def test_explicit_preparation_serializes_and_reuses_existing_dependencies(self):
        states = {"vc_runtime": "outdated", "wireshark": "missing", "npcap": "missing"}
        calls = []
        detected = False
        legacy = {"state": "present", "version": "4.1.3"}

        def status(_home):
            for name, action in (("vc_runtime", "INSTALL_VC_RUNTIME"), ("wireshark", "INSTALL_WIRESHARK"), ("npcap", "INSTALL_NPCAP")):
                if states[name] != "available":
                    break
            else:
                action = "READY" if detected else "DETECT_INTERFACES"
            ready = detected
            return {"ready": ready, "dependencies_ready": action in ("DETECT_INTERFACES", "READY"), "next_action": action,
                    "architecture": "x64", "dependencies": {**{name: {"state": value} for name, value in states.items()},
                                                                 "winpcap": legacy}, "last_install": dependencies._read_receipt(self.home)}

        def launch(_path, installer):
            component = {"VC_redist.x64.exe": "vc_runtime", "Wireshark-5.0.1-x64.exe": "wireshark", "npcap-1.90.exe": "npcap"}[installer.filename]
            calls.append(component)
            states[component] = "available"
            return 0

        def detect(_home):
            nonlocal detected
            detected = True
            return {"code": "READY"}

        with ExitStack() as stack:
            for obj, name, value in ((components, "component_status", status), (components, "detect", detect),
                                     (dependencies, "_installation_lock", lambda: 1), (windows.kernel32, "CloseHandle", lambda _: True),
                                     (dependencies, "installer_processes", lambda: []), (dependencies, "launch_installer", launch),
                                     (dependencies, "download_installer", lambda installer, directory: directory / installer.filename)):
                stack.enter_context(patch.object(obj, name, side_effect=value))
            self.assertTrue(dependencies.prepare(self.home)["ready"])
            self.assertEqual(calls, ["vc_runtime", "wireshark", "npcap"])
            self.assertTrue(dependencies.prepare(self.home)["ready"])
            self.assertEqual(len(calls), 3)
            self.assertEqual(dependencies._read_receipt(self.home)["state"], "verified")

    @unittest.skipUnless(os.name == "nt", "Windows installation orchestration")
    def test_install_failure_uac_busy_and_reboot_preserve_readback(self):
        ready = False
        legacy = {"state": "present"}

        def status(_home):
            receipt = dependencies._read_receipt(self.home)
            reboot = dependencies._reboot_pending(receipt)
            return {"ready": ready, "dependencies_ready": ready,
                    "next_action": "REBOOT_REQUIRED" if reboot else "READY" if ready else "INSTALL_NPCAP",
                    "architecture": "x64", "dependencies": {"npcap": {"state": "available" if ready else "missing"},
                                                                 "winpcap": legacy}, "last_install": receipt}

        with ExitStack() as stack:
            for obj, name, value in ((components, "component_status", status), (dependencies, "_installation_lock", lambda: 1),
                                     (windows.kernel32, "CloseHandle", lambda _: True),
                                     (dependencies, "download_installer", lambda installer, directory: directory / installer.filename)):
                stack.enter_context(patch.object(obj, name, side_effect=value))
            busy = stack.enter_context(patch.object(dependencies, "installer_processes", return_value=["vc_redist.x64.exe"]))
            launch = stack.enter_context(patch.object(dependencies, "launch_installer", side_effect=[1223, 1603, 3010]))
            self.assertEqual(dependencies.prepare(self.home)["code"], "INSTALLER_ALREADY_RUNNING")
            launch.assert_not_called()
            busy.return_value = []
            for code in ("UAC_CANCELLED", "INSTALLER_FAILED", "REBOOT_REQUIRED"):
                self.assertEqual(dependencies.prepare(self.home)["code"], code)
                self.assertEqual(dependencies._read_receipt(self.home)["code"], code)
            self.assertEqual(dependencies.prepare(self.home)["code"], "REBOOT_REQUIRED")
            self.assertEqual(launch.call_count, 3)


if __name__ == "__main__":
    unittest.main()
