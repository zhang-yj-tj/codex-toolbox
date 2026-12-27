import csv
import io
import json
import os
from pathlib import Path
import queue
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capture import backend


DEVICE = r"\Device\NPF_{01234567-89ab-cdef-0123-456789abcdef}"
LOOPBACK = r"\Device\NPF_Loopback"


def pcapng_block(kind, body):
    padding = b"\0" * ((-len(body)) % 4)
    length = 12 + len(body) + len(padding)
    return struct.pack("<II", kind, length) + body + padding + struct.pack("<I", length)


def pcapng_header():
    shb = pcapng_block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
    idb = pcapng_block(1, struct.pack("<HHI", 101, 0, 262144))
    return shb + idb


def pcapng_packet(index):
    dns = struct.pack("!HHHHHH", 123, 0x0100, 1, 0, 0, 0)
    dns += b"\x07example\x07invalid\0" + struct.pack("!HH", 1, 1)
    udp = struct.pack("!HHHH", 53535, 53, len(dns) + 8, 0) + dns
    packet = struct.pack("!BBHHHBBH4s4s", 0x45, 0, len(udp) + 20, 1, 0, 64, 17, 0,
                         bytes([192, 0, 2, 10]), bytes([198, 51, 100, 53])) + udp
    stamp = 1700000000000000 + index * 1000000
    return pcapng_block(6, struct.pack("<IIIII", 0, stamp >> 32, stamp & 0xffffffff,
                                        len(packet), len(packet)) + packet)


def packet_line(**fields):
    stream = io.StringIO()
    values = {"frame.number": "1", "frame.time_epoch": "1700000000.123456789",
              "frame.interface_id": "0", "frame.len": "60", "ip.src": "192.0.2.1",
              "ip.dst": "198.51.100.1", "tcp.srcport": "54210", "tcp.dstport": "80"}
    values.update(fields)
    csv.writer(stream, delimiter="\t", quoting=csv.QUOTE_ALL).writerow(
        [values.get(field, "") for field in backend.FIELDS])
    return stream.getvalue().encode("utf-8")


class RecordingWriter:
    def __init__(self):
        self.events = []
        self.packets = queue.Queue()
        self.failed = threading.Event()
        self.closed = threading.Event()

    def control(self, event):
        self.events.append(event)

    def packet(self, event, cancelled):
        self.packets.put(event)
        return True

    def close(self, *events):
        self.events.extend(events)
        self.closed.set()


class NullJob:
    def assign(self, child):
        pass

    def close(self):
        pass


class AliveParent:
    def __init__(self, pid):
        pass

    def alive(self):
        return True

    def close(self):
        pass


class ConfigurationTests(unittest.TestCase):
    def test_device_enumeration_excludes_remote_extcap_and_arbitrary_args(self):
        output = (
            f"1. {DEVICE} (Ethernet)\n2. {LOOPBACK} (Loopback)\n"
            "3. rpcap://example.invalid/dev (remote)\n4. sshdump (SSH)\n"
            f"5. {DEVICE.lower()} (duplicate)\n"
        )
        self.assertEqual(backend.parse_interfaces(output),
                         [{"id": DEVICE, "name": "Ethernet"}, {"id": LOOPBACK, "name": "Loopback"}])

    def test_config_requires_exact_session_path_and_local_devices(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            session = str(uuid.uuid4())
            capture_dir = root / session
            capture_dir.mkdir()
            for name in ("dumpcap.exe", "tshark.exe"):
                (root / name).touch()
            path = capture_dir / "config.json"
            valid = {"session_id": session, "capture_dir": str(capture_dir),
                     "max_capture_bytes": backend.CAPTURE_LIMIT, "parent_pid": os.getppid(),
                     "interfaces": [DEVICE, LOOPBACK], "wireshark_dir": str(root)}
            path.write_text(json.dumps(valid))
            config = backend.load_config(path)
            command = backend.dumpcap_command(config)
            self.assertIn("-p", command)
            self.assertIn("-s", command)
            self.assertEqual(command.count("-i"), 2)
            self.assertNotIn("-b", command)
            for bad in ({"interfaces": ["rpcap://example.invalid/dev"]},
                        {"interfaces": [DEVICE, DEVICE.lower()]}, {"arguments": ["-f", "tcp"]},
                        {"capture_dir": str(root)}, {"parent_pid": 1}):
                path.write_text(json.dumps({**valid, **bad}))
                with self.assertRaises(backend.BackendError):
                    backend.load_config(path)
            path.write_text(json.dumps(valid))
            config.capture_path.touch()
            with self.assertRaisesRegex(backend.BackendError, "CAPTURE_FILE_EXISTS"):
                backend.load_config(path)

    def test_no_user_wireshark_config_or_tls_keylog_environment(self):
        # Never clear the host process environment on cleanup. In particular,
        # inherited empty Git config values must survive in Windows children.
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(os, "environ", {**os.environ,
            "SSLKEYLOGFILE": "not-a-real-keylog", "WIRESHARK_CONFIG_DIR": "user-config",
            "WIRESHARK_DATA_DIR": "user-data",
        }):
            env = backend.isolated_env(Path(temp))
            self.assertNotIn("SSLKEYLOGFILE", env)
            self.assertNotIn("WIRESHARK_DATA_DIR", env)
            self.assertTrue(Path(env["WIRESHARK_CONFIG_DIR"]).is_dir())
            self.assertIn("tls.keylog_file:", backend.tshark_command(Path("tshark.exe")))
            self.assertFalse({"http.request.uri", "http.cookie", "http.authorization", "data.data"}
                             & set(backend.FIELDS))


class ParsingTests(unittest.TestCase):
    def test_precision_and_protocol_fields(self):
        line = packet_line(**{"dns.qry.name": "example.invalid", "dns.qry.type": "1",
                              "dns.flags.rcode": "0", "udp.srcport": "50000", "udp.dstport": "53",
                              "tcp.srcport": "", "tcp.dstport": "", "frame.interface_id": "1"})
        packet = backend.parse_packet(line)
        self.assertEqual(packet["time_ns"], 1700000000123456789)
        self.assertEqual(packet["interface_id"], 1)
        self.assertEqual(packet["protocol"], "DNS")
        self.assertEqual(packet["fields"], {"dns_name": "example.invalid", "dns_type": 1, "dns_rcode": 0})

    def test_untrusted_host_or_uri_not_emitted_and_tls_headers_allowed(self):
        line = packet_line(**{"http.host": "example.invalid/?token=SECRET", "http.request.method": "GET"})
        event = backend.parse_packet(line)
        self.assertEqual(event["fields"], {"http_method": "GET"})
        self.assertNotIn("SECRET", json.dumps(event))
        tls = backend.parse_packet(packet_line(**{"tls.record.content_type": "23", "tls.record.version": "0x0303"}))
        self.assertEqual(tls["protocol"], "TLS")
        self.assertEqual(tls["fields"], {"tls_content_type": 23, "tls_record_version": 771})
        self.assertIsNone(backend.parse_packet(b"incomplete\n"))
        self.assertIsNone(backend.parse_packet(packet_line(**{"frame.number": "-1"})))

    def test_drop_counters_are_unknown_until_every_interface_reports(self):
        report = backend.DumpcapReport(io.BytesIO(
            b"\rPackets: 8\rPackets captured: 9\n"
            b"Packets received/dropped on interface 'Ethernet': 10/1 (pcap:1/dumpcap:0/flushed:0/ps_ifdrop:0) (90.0%)\n"))
        report.thread.join(timeout=2)
        self.assertEqual(report.captured_packets, 9)
        self.assertIsNone(report.dropped(2))
        self.assertEqual(report.dropped(1), 1)


class ParserTests(unittest.TestCase):
    def config(self, root):
        return backend.Config(str(uuid.uuid4()), root, backend.CAPTURE_LIMIT, os.getpid(),
                              (DEVICE,), root / "dumpcap.exe", root / "tshark.exe")

    def test_parser_failure_leaves_raw_capture_file_available_for_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = self.config(root)
            config.capture_path.write_bytes(pcapng_header())
            writer = RecordingWriter()
            finished = threading.Event()
            with mock.patch.object(backend, "tshark_command",
                                   return_value=[sys.executable, "-c", "raise SystemExit(7)"]):
                parser = backend.Parser(config, os.environ.copy(), NullJob(), writer, finished)
                self.assertEqual(parser.child.wait(timeout=5), 7)
                self.assertTrue(parser.stop())
            self.assertFalse(finished.is_set())
            with config.capture_path.open("ab") as stream:
                stream.write(pcapng_packet(1))
            self.assertEqual(config.capture_path.read_bytes(), pcapng_header() + pcapng_packet(1))

    def test_session_keeps_writing_after_parser_failure_retries_and_stops(self):
        # The dumpcap fixture writes only synthetic pcapng blocks to a
        # temporary file. No device enumeration or real capture is performed.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = self.config(root)
            stop_file = root / "fixture-stop"
            capture_fixture = """
import sys,time
from pathlib import Path
path,stop=map(Path,sys.argv[1:3])
header,packet=map(bytes.fromhex,sys.argv[3:5])
with path.open('wb',buffering=0) as out:
    out.write(header)
    count=0
    while not stop.exists():
        count+=1
        out.write(packet)
        sys.stderr.write(f'\\rPackets: {count} ')
        sys.stderr.flush()
        time.sleep(.04)
    sys.stderr.write(f'\\rPackets captured: {count}\\n')
    sys.stderr.write("Packets received/dropped on interface 'fixture': 1/0 (pcap:0/dumpcap:0/flushed:0/ps_ifdrop:0) (100.0%)\\n")
    sys.stderr.flush()
"""
            parser_fixture = """
import sys
line=bytes.fromhex(sys.argv[1])
header_size,packet_size=map(int,sys.argv[2:4])
sys.stdin.buffer.read(header_size)
number=0
while chunk:=sys.stdin.buffer.read(packet_size):
    if len(chunk)!=packet_size:
        raise SystemExit(2)
    number+=1
    sys.stdout.buffer.write(line.replace(b'FRAME_NUMBER',str(number).encode()))
    sys.stdout.buffer.flush()
"""
            capture_cmd = [sys.executable, "-c", capture_fixture, str(config.capture_path), str(stop_file),
                           pcapng_header().hex(), pcapng_packet(1).hex()]
            parser_cmd = [sys.executable, "-c", parser_fixture,
                          packet_line(**{"frame.number": "FRAME_NUMBER"}).hex(),
                          str(len(pcapng_header())), str(len(pcapng_packet(1)))]
            fail_cmd = [sys.executable, "-c", "raise SystemExit(7)"]
            commands = queue.Queue()
            results = queue.Queue()
            writer = RecordingWriter()

            def receive_commands(retry, stopping):
                commands.put((retry, stopping))

            def stop_capture(child):
                stop_file.touch()
                return child.wait(timeout=3) == 0

            with (mock.patch.object(backend, "ParentWatch", AliveParent),
                  mock.patch.object(backend, "ChildJob", NullJob),
                  mock.patch.object(backend, "require_npcap"),
                  mock.patch.object(backend, "has_console", return_value=True),
                  mock.patch.object(backend, "enumerate_interfaces", return_value=[{"id": DEVICE, "name": "Fixture"}]),
                  mock.patch.object(backend, "commands_from_stdin", side_effect=receive_commands),
                  mock.patch.object(backend, "dumpcap_command", return_value=capture_cmd),
                  mock.patch.object(backend, "tshark_command", side_effect=[fail_cmd, parser_cmd]),
                  mock.patch.object(backend, "graceful_stop", side_effect=stop_capture)):
                thread = threading.Thread(target=lambda: results.put(backend.capture(config, writer)), daemon=True)
                thread.start()
                retry, stopping = commands.get(timeout=5)
                try:
                    deadline = time.monotonic() + 5
                    while not any(event["type"] == "parser_error" for event in writer.events):
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.02)
                    previous = config.capture_path.stat().st_size
                    time.sleep(0.15)
                    self.assertGreater(config.capture_path.stat().st_size, previous)
                    self.assertFalse(writer.closed.is_set())
                    retry.set()
                    self.assertEqual(writer.packets.get(timeout=5)["sequence"], 1)
                finally:
                    stopping.set()
                    thread.join(timeout=15)
                self.assertFalse(thread.is_alive())
                self.assertEqual(results.get(timeout=1), 0)
            self.assertTrue(any(event["type"] == "ready" for event in writer.events))
            self.assertEqual(writer.events[-1]["type"], "stopped")
            self.assertTrue(writer.events[-1]["cleanup_ok"])
            self.assertEqual(writer.events[-1]["parser_status"], "complete")
            self.assertEqual(writer.events[-2]["capture_dropped"], 0)
            self.assertEqual(writer.events[-2]["parser_backlog_bytes"], 0)

    def test_idle_capture_ready_and_stops_without_any_packets(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = self.config(root)
            marker = root / "fixture-stop"
            fixture = (
                "import pathlib,sys,time\n"
                "path,marker=map(pathlib.Path,sys.argv[1:3])\n"
                "path.write_bytes(bytes.fromhex(sys.argv[3]))\n"
                "while not marker.exists(): time.sleep(.02)\n"
                "print('Packets captured: 0',file=sys.stderr,flush=True)\n"
            )
            capture_cmd = [sys.executable, "-c", fixture, str(config.capture_path), str(marker), pcapng_header().hex()]
            parser_cmd = [sys.executable, "-c", "import sys; sys.stdin.buffer.read()"]
            commands = queue.Queue()
            results = queue.Queue()
            writer = RecordingWriter()

            def stop_fixture(child):
                marker.touch()
                return child.wait(timeout=3) == 0

            with (mock.patch.object(backend, "ParentWatch", AliveParent),
                  mock.patch.object(backend, "ChildJob", NullJob),
                  mock.patch.object(backend, "require_npcap"),
                  mock.patch.object(backend, "has_console", return_value=True),
                  mock.patch.object(backend, "enumerate_interfaces", return_value=[{"id": DEVICE, "name": "Fixture"}]),
                  mock.patch.object(backend, "commands_from_stdin", side_effect=lambda r, s: commands.put(s)),
                  mock.patch.object(backend, "dumpcap_command", return_value=capture_cmd),
                  mock.patch.object(backend, "tshark_command", return_value=parser_cmd),
                  mock.patch.object(backend, "graceful_stop", side_effect=stop_fixture)):
                thread = threading.Thread(target=lambda: results.put(backend.capture(config, writer)), daemon=True)
                thread.start()
                stopping = commands.get(timeout=5)
                try:
                    deadline = time.monotonic() + 5
                    while not any(event["type"] == "ready" for event in writer.events):
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.02)
                    self.assertEqual(config.capture_path.stat().st_size, len(pcapng_header()))
                    self.assertTrue(writer.packets.empty())
                finally:
                    stopping.set()
                    thread.join(timeout=15)
                self.assertFalse(thread.is_alive())
                self.assertEqual(results.get(timeout=1), 0)
            self.assertEqual(writer.events[-2]["captured_packets"], 0)
            self.assertIsNone(writer.events[-2]["capture_dropped"])
            self.assertTrue(writer.events[-1]["cleanup_ok"])

    @unittest.skipUnless(os.environ.get("NETWORK_CAPTURE_TEST_TSHARK"), "optional offline TShark verification")
    def test_growing_file_real_tshark_emits_each_packet_before_stop_and_retries(self):
        exe = Path(os.environ["NETWORK_CAPTURE_TEST_TSHARK"]).resolve(strict=True)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = backend.Config(str(uuid.uuid4()), root, backend.CAPTURE_LIMIT, os.getpid(),
                                    (DEVICE,), root / "dumpcap.exe", exe)
            config.capture_path.write_bytes(pcapng_header())
            writer = RecordingWriter()
            finished = threading.Event()
            env = backend.isolated_env(root)
            parser = backend.Parser(config, env, NullJob(), writer, finished)
            try:
                for number in (1, 2):
                    with config.capture_path.open("ab") as stream:
                        stream.write(pcapng_packet(number))
                    event = writer.packets.get(timeout=8)
                    self.assertEqual(event["sequence"], number)
                    self.assertEqual(event["protocol"], "DNS")
                    self.assertEqual(event["fields"]["dns_name"], "example.invalid")
                    self.assertIsNone(parser.child.poll())
                    self.assertFalse(finished.is_set())
                # Retry must replay existing frame numbers reliably. The
                # session's store deduplicates them on its unique key.
                self.assertTrue(parser.stop())
                parser = backend.Parser(config, env, NullJob(), writer, finished)
                self.assertEqual(writer.packets.get(timeout=8)["sequence"], 1)
                self.assertEqual(writer.packets.get(timeout=8)["sequence"], 2)
                finished.set()
                self.assertEqual(parser.child.wait(timeout=8), 0)
                self.assertTrue(parser.reader_finished.wait(timeout=2))
                self.assertEqual(parser.stream_bytes, config.capture_path.stat().st_size)
            finally:
                parser.stop()


class GracefulStopTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows console event semantics")
    def test_ctrl_break_only_targets_owned_fixture_group(self):
        # A dedicated hidden console, a synthetic child and a nonzero group
        # ID exercise exactly the stop API used by dumpcap. No network tools.
        helper = """
import os,pathlib,signal,subprocess,sys,time
sys.path.insert(0,sys.argv[1])
from capture.backend import graceful_stop,has_console
assert has_console()
root=pathlib.Path(sys.argv[2])
child_script='''import pathlib,signal,sys,time
root=pathlib.Path(sys.argv[1])
def stopped(signum,frame):
    (root/'break-received').touch()
    raise SystemExit(0)
signal.signal(signal.SIGBREAK,stopped)
(root/'ready').touch()
while True:
    time.sleep(.05)
'''
child=subprocess.Popen([sys.executable,'-c',child_script,str(root)],creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
try:
    deadline=time.monotonic()+5
    while not (root/'ready').exists():
        assert time.monotonic()<deadline
        time.sleep(.02)
    assert graceful_stop(child)
    assert (root/'break-received').exists()
finally:
    if child.poll() is None:
        child.kill()
        child.wait(timeout=2)
"""
        with tempfile.TemporaryDirectory() as temp:
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = subprocess.SW_HIDE
            result = subprocess.run([sys.executable, "-B", "-c", helper,
                                     str(Path(__file__).resolve().parents[1]), temp],
                                    creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=startup,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))

    @unittest.skipUnless(os.name == "nt", "Windows job object")
    def test_owned_job_closes_a_synthetic_child(self):
        job = backend.ChildJob()
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            job.assign(child)
            self.assertIsNone(child.poll())
            job.close()
            child.wait(timeout=5)
            self.assertIsNotNone(child.poll())
        finally:
            job.close()
            if child.poll() is None:
                child.kill()
                child.wait(timeout=2)


if __name__ == "__main__":
    unittest.main()
