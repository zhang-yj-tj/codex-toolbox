"""GUI-owned passive Npcap capture. No packet injection, routing, or decryption."""

import argparse
import csv
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import ipaddress
import json
import os
from pathlib import Path
import queue
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid


CAPTURE_LIMIT = 512 * 1024 * 1024
SIZE_RESERVE = 1024 * 1024
MAX_INTERFACES = 16
MAX_LINE = 32768
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NPCAP_ID = re.compile(
    r"\\Device\\NPF_(?:\{[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\}|Loopback)\Z",
    re.IGNORECASE,
)
INTERFACE_LINE = re.compile(r"^\d+\.\s+(\S+)(?:\s+\((.*)\))?\s*$")
NAME = re.compile(r"[A-Za-z0-9_.:\-\[\]]{1,253}\Z")
MAC = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\Z", re.IGNORECASE)
METHODS = {"GET", "HEAD", "POST", "PUT", "DELETE", "CONNECT", "OPTIONS", "TRACE", "PATCH"}
FIELDS = (
    "frame.number", "frame.time_epoch", "frame.interface_id", "frame.len",
    "ip.src", "ip.dst", "ipv6.src", "ipv6.dst", "eth.src", "eth.dst",
    "ip.proto", "ipv6.nxt", "tcp.srcport", "tcp.dstport", "udp.srcport",
    "udp.dstport", "icmp.type", "icmpv6.type", "arp.opcode",
    "dns.qry.name", "dns.qry.type", "dns.flags.rcode",
    "http.request.method", "http.host", "http.response.code",
    "tls.record.content_type", "tls.record.version",
)


class BackendError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _absolute_directory(value):
    if not isinstance(value, str) or not value or len(value) > 1024:
        raise BackendError("INVALID_DIRECTORY")
    path = Path(value)
    if not path.is_absolute():
        raise BackendError("INVALID_DIRECTORY")
    try:
        path = path.resolve(strict=True)
    except OSError:
        raise BackendError("DIRECTORY_MISSING") from None
    if not path.is_dir():
        raise BackendError("DIRECTORY_MISSING")
    return path


def resolve_tools(directory):
    directory = _absolute_directory(directory)
    tools = [directory / name for name in ("dumpcap.exe", "tshark.exe")]
    for tool in tools:
        try:
            if not tool.is_file() or tool.resolve(strict=True).parent != directory:
                raise BackendError("WIRESHARK_TOOLS_MISSING")
        except OSError:
            raise BackendError("WIRESHARK_TOOLS_MISSING") from None
    return tuple(tools)


@dataclass(frozen=True)
class Config:
    session_id: str
    capture_dir: Path
    max_capture_bytes: int
    parent_pid: int
    interfaces: tuple
    dumpcap: Path
    tshark: Path

    @property
    def capture_path(self):
        return self.capture_dir / "capture.pcapng"


def load_config(config_path):
    try:
        path = Path(config_path)
        if not path.is_absolute() or path.name != "config.json":
            raise BackendError("INVALID_CONFIG_PATH")
        path = path.resolve(strict=True)
        with path.open("rb") as stream:
            raw = stream.read(16385)
        if len(raw) > 16384:
            raise BackendError("INVALID_CONFIG")
        data = json.loads(raw)
        expected = {"session_id", "capture_dir", "max_capture_bytes", "parent_pid",
                    "interfaces", "wireshark_dir"}
        if not isinstance(data, dict) or set(data) != expected:
            raise BackendError("INVALID_CONFIG")
        if str(uuid.UUID(data["session_id"])) != data["session_id"]:
            raise BackendError("INVALID_SESSION_ID")
        capture_dir = _absolute_directory(data["capture_dir"])
        if capture_dir != path.parent or capture_dir.name != data["session_id"]:
            raise BackendError("INVALID_CAPTURE_DIRECTORY")
        limit = data["max_capture_bytes"]
        if type(limit) is not int or not 2 * SIZE_RESERVE <= limit <= CAPTURE_LIMIT:
            raise BackendError("INVALID_SIZE_LIMIT")
        parent_pid = data["parent_pid"]
        if type(parent_pid) is not int or parent_pid <= 0 or parent_pid != os.getppid():
            raise BackendError("INVALID_PARENT")
        interfaces = data["interfaces"]
        if (not isinstance(interfaces, list) or not 1 <= len(interfaces) <= MAX_INTERFACES
                or any(not isinstance(value, str) or not NPCAP_ID.fullmatch(value) for value in interfaces)
                or len({value.casefold() for value in interfaces}) != len(interfaces)):
            raise BackendError("INVALID_INTERFACES")
        dumpcap, tshark = resolve_tools(data["wireshark_dir"])
        config = Config(data["session_id"], capture_dir, limit, parent_pid, tuple(interfaces), dumpcap, tshark)
        if config.capture_path.exists() or config.capture_path.is_symlink():
            raise BackendError("CAPTURE_FILE_EXISTS")
        return config
    except BackendError:
        raise
    except (OSError, UnicodeError, TypeError, AttributeError, ValueError):
        raise BackendError("INVALID_CONFIG") from None


def npcap_status():
    """Check the installed driver's state without loading Packet.dll or starting a service."""
    if os.name != "nt":
        return "WINDOWS_REQUIRED"
    import winreg
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi.OpenSCManagerW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD)
    advapi.OpenSCManagerW.restype = wintypes.HANDLE
    advapi.OpenServiceW.argtypes = (wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD)
    advapi.OpenServiceW.restype = wintypes.HANDLE
    advapi.QueryServiceStatus.argtypes = (wintypes.HANDLE, ctypes.c_void_p)
    advapi.QueryServiceStatus.restype = wintypes.BOOL
    advapi.CloseServiceHandle.argtypes = (wintypes.HANDLE,)
    manager = advapi.OpenSCManagerW(None, None, 1)  # SC_MANAGER_CONNECT
    if not manager:
        return "NPCAP_STATUS_UNKNOWN"
    try:
        service = advapi.OpenServiceW(manager, "npcap", 4)  # SERVICE_QUERY_STATUS
        if not service:
            return "NPCAP_NOT_INSTALLED" if ctypes.get_last_error() == 1060 else "NPCAP_STATUS_UNKNOWN"
        try:
            status = (wintypes.DWORD * 7)()  # SERVICE_STATUS
            if not advapi.QueryServiceStatus(service, ctypes.byref(status)):
                return "NPCAP_STATUS_UNKNOWN"
            if status[1] != 4:  # SERVICE_RUNNING
                return "NPCAP_NOT_RUNNING"
        finally:
            advapi.CloseServiceHandle(service)
    finally:
        advapi.CloseServiceHandle(manager)
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Services\npcap\Parameters") as key:
            try:
                admin_only = winreg.QueryValueEx(key, "AdminOnly")[0]
            except FileNotFoundError:
                admin_only = 0
    except FileNotFoundError:
        admin_only = 0
    except OSError:
        return "NPCAP_STATUS_UNKNOWN"
    if admin_only and not ctypes.windll.shell32.IsUserAnAdmin():
        return "NPCAP_ADMIN_REQUIRED"
    return None


def require_npcap():
    failure = npcap_status()
    if failure:
        raise BackendError(failure)


def isolated_env(config_dir):
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith("WIRESHARK_")
           and key.upper() not in {"SSLKEYLOGFILE", "TLSKEYLOGFILE"}}
    for key, name in (("WIRESHARK_CONFIG_DIR", "config"), ("WIRESHARK_PLUGIN_DIR", "plugins"),
                      ("WIRESHARK_EXTCAP_DIR", "extcap")):
        path = config_dir / name
        path.mkdir(exist_ok=True)
        env[key] = str(path)
    return env


def run_readonly(tool, option, env):
    try:
        completed = subprocess.run([str(tool), option], cwd=tool.parent, env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   creationflags=CREATE_NO_WINDOW, timeout=15, check=False)
    except (subprocess.TimeoutExpired, OSError):
        raise BackendError("WIRESHARK_CHECK_FAILED") from None
    if completed.returncode != 0 or len(completed.stdout) > 1024 * 1024:
        raise BackendError("WIRESHARK_CHECK_FAILED")
    return completed.stdout.decode("utf-8", errors="replace")


def parse_interfaces(output):
    interfaces = []
    seen = set()
    for line in output.splitlines():
        match = INTERFACE_LINE.fullmatch(line.strip())
        if not match or not NPCAP_ID.fullmatch(match[1]):
            continue
        identifier = match[1]
        if identifier.casefold() in seen:
            continue
        seen.add(identifier.casefold())
        name = "".join(ch for ch in (match[2] or identifier) if ch.isprintable())[:240]
        interfaces.append({"id": identifier, "name": name})
    return interfaces


def enumerate_interfaces(dumpcap, env):
    require_npcap()
    interfaces = parse_interfaces(run_readonly(dumpcap, "-D", env))
    if not interfaces:
        raise BackendError("NPCAP_INTERFACES_UNAVAILABLE")
    return interfaces


def probe(directory, list_interfaces=False):
    try:
        dumpcap, tshark = resolve_tools(directory)
        require_npcap()
        with tempfile.TemporaryDirectory(prefix="codex-capture-check-") as temp:
            env = isolated_env(Path(temp))
            if list_interfaces:
                return {"ok": True, "code": "READY", "interfaces": enumerate_interfaces(dumpcap, env)}
            versions = {}
            for tool, label in ((dumpcap, "dumpcap"), (tshark, "tshark")):
                output = run_readonly(tool, "--version", env)
                first = output.splitlines()[0] if output.splitlines() else ""
                match = re.search(r"\b(\d+\.\d+\.\d+)\b", first)
                if label not in first.lower() or "wireshark" not in first.lower() or not match:
                    raise BackendError("WIRESHARK_VERSION_UNRECOGNIZED")
                versions[label] = match[1]
            return {"ok": True, "code": "READY", "versions": versions}
    except BackendError as failure:
        return {"ok": False, "code": failure.code}
    except OSError:
        return {"ok": False, "code": "WIRESHARK_CHECK_FAILED"}


def dumpcap_command(config):
    # dumpcap checks size in decimal kB after writing a complete packet. Leave
    # space for a full snapshot plus final pcapng interface statistics blocks.
    threshold_kb = (config.max_capture_bytes - SIZE_RESERVE) // 1000
    command = [str(config.dumpcap), "-n", "-p", "-B", "8", "-s", "0", "-C", "33554432",
               "-N", "32768", "-a", f"filesize:{threshold_kb}", "-w", str(config.capture_path)]
    for interface in config.interfaces:
        command.extend(("-i", interface))
    return command


def tshark_command(tool):
    command = [str(tool), "-n", "-l", "-r", "-", "-o", "tls.keylog_file:",
               "-T", "fields", "-E", "separator=/t", "-E", "quote=d",
               "-E", "occurrence=f", "-E", "escape=y"]
    for field in FIELDS:
        command.extend(("-e", field))
    return command


def integer(value, high, low=0):
    if not re.fullmatch(r"(?:[0-9]{1,20}|0x[0-9a-fA-F]{1,16})", value):
        return None
    result = int(value, 16 if value.startswith("0x") else 10)
    return result if low <= result <= high else None


def timestamp(value):
    match = re.fullmatch(r"([0-9]{1,10})(?:\.([0-9]{1,9}))?", value)
    if not match:
        return None
    stamp = int(match[1]) * 1_000_000_000 + int((match[2] or "").ljust(9, "0"))
    return stamp if stamp <= 2**63 - 1 else None


def safe_address(value):
    if MAC.fullmatch(value):
        return value.lower()
    try:
        return str(ipaddress.ip_address(value.split("%", 1)[0]))
    except ValueError:
        return ""


def parse_packet(line):
    """Decode only allowlisted fields from one bounded TShark CSV record."""
    try:
        values = next(csv.reader([line.decode("utf-8", "replace").rstrip("\r\n")],
                                 delimiter="\t", quotechar='"', strict=True))
    except (csv.Error, StopIteration):
        return None
    if len(values) != len(FIELDS):
        return None
    v = dict(zip(FIELDS, values))
    sequence = integer(v["frame.number"], 2**63 - 1, low=1)
    stamp = timestamp(v["frame.time_epoch"])
    length = integer(v["frame.len"], 2**32 - 1, low=1)
    interface_id = integer(v["frame.interface_id"], MAX_INTERFACES - 1)
    if None in (sequence, stamp, length, interface_id):
        return None
    src = safe_address(v["ip.src"] or v["ipv6.src"] or v["eth.src"])
    dst = safe_address(v["ip.dst"] or v["ipv6.dst"] or v["eth.dst"])
    sport = integer(v["tcp.srcport"] or v["udp.srcport"], 65535)
    dport = integer(v["tcp.dstport"] or v["udp.dstport"], 65535)
    ip_proto = v["ip.proto"] or v["ipv6.nxt"]
    if v["tcp.srcport"] or ip_proto == "6":
        protocol = "TCP"
    elif v["udp.srcport"] or ip_proto == "17":
        protocol = "UDP"
    elif v["icmp.type"] or ip_proto == "1":
        protocol = "ICMP"
    elif v["icmpv6.type"] or ip_proto == "58":
        protocol = "ICMPV6"
    elif v["arp.opcode"]:
        protocol = "ARP"
    elif v["ip.src"]:
        protocol = "IPV4"
    elif v["ipv6.src"]:
        protocol = "IPV6"
    else:
        protocol = "ETHERNET"
    fields = {}
    for source, target in (("dns.qry.name", "dns_name"), ("http.host", "http_host")):
        if NAME.fullmatch(v[source]):
            fields[target] = v[source]
    if v["http.request.method"] in METHODS:
        fields["http_method"] = v["http.request.method"]
    for source, target, low, high in (
        ("dns.qry.type", "dns_type", 0, 65535),
        ("dns.flags.rcode", "dns_rcode", 0, 15),
        ("http.response.code", "http_status", 100, 599),
        ("tls.record.content_type", "tls_content_type", 0, 255),
        ("tls.record.version", "tls_record_version", 0, 65535),
    ):
        value = integer(v[source], high, low)
        if value is not None:
            fields[target] = value
    if any(v[key] for key in ("dns.qry.name", "dns.qry.type", "dns.flags.rcode")):
        protocol = "DNS"
    elif any(v[key] for key in ("http.request.method", "http.host", "http.response.code")):
        protocol = "HTTP"
    elif v["tls.record.content_type"] or v["tls.record.version"]:
        protocol = "TLS"
    return {"type": "packet", "sequence": sequence, "time_ns": stamp, "interface_id": interface_id,
            "src": src, "dst": dst, "sport": sport, "dport": dport,
            "protocol": protocol, "length": length, "direction": "unknown", "fields": fields}


class EventWriter:
    """Bounded packet queue; back-pressure pauses parsing while dumpcap writes independently."""
    def __init__(self):
        self.packets = queue.Queue(4096)
        self.controls = queue.Queue(64)
        self.finished = threading.Event()
        self.failed = threading.Event()
        self.final = []
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def control(self, event):
        try:
            self.controls.put_nowait(event)
        except queue.Full:
            # Periodic stats can be superseded by the next update. Preserve the
            # most recent control message even if the UI stops reading.
            try:
                self.controls.get_nowait()
                self.controls.put_nowait(event)
            except (queue.Empty, queue.Full):
                pass

    def packet(self, event, cancelled):
        while not cancelled.is_set() and not self.failed.is_set():
            try:
                self.packets.put(event, timeout=0.1)
                return True
            except queue.Full:
                continue
        return False

    @staticmethod
    def _write(event):
        data = json.dumps(event, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n"
        fd = sys.stdout.fileno()
        while data:
            n = os.write(fd, data)
            if not n:
                raise BrokenPipeError
            data = data[n:]

    def _run(self):
        try:
            while True:
                try:
                    event = self.controls.get_nowait()
                except queue.Empty:
                    try:
                        event = self.packets.get(timeout=0.05)
                    except queue.Empty:
                        if not self.finished.is_set():
                            continue
                        for final in self.final:
                            self._write(final)
                        break
                self._write(event)
        except (OSError, ValueError):
            self.failed.set()

    def close(self, *final_events):
        self.final = final_events
        self.finished.set()
        self.thread.join(timeout=4)


class ParentWatch:
    """Track the actual GUI process handle across PID reuse."""
    def __init__(self, pid):
        if os.name != "nt":
            raise BackendError("WINDOWS_REQUIRED")
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        self.kernel = kernel
        self.handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not self.handle:
            raise BackendError("PARENT_UNAVAILABLE")

    def alive(self):
        return self.kernel.WaitForSingleObject(self.handle, 0) == 258  # WAIT_TIMEOUT

    def close(self):
        self.kernel.CloseHandle(self.handle)


class ChildJob:
    """Kill only processes owned by this helper if it dies unexpectedly."""
    class _Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD), ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class _IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    def __init__(self):
        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", ChildJob._Basic), ("IoInfo", ChildJob._IoCounters),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        kernel.SetInformationJobObject.restype = wintypes.BOOL
        kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        kernel.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        self.kernel = kernel
        self.handle = kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise BackendError("CHILD_JOB_UNAVAILABLE")
        limits = Extended()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            self.close()
            raise BackendError("CHILD_JOB_UNAVAILABLE")

    def assign(self, child):
        if not self.kernel.AssignProcessToJobObject(self.handle, int(child._handle)):
            raise BackendError("CHILD_JOB_ASSIGN_FAILED")

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


class DumpcapReport:
    """Consume diagnostics without forwarding potentially sensitive exception or device text."""
    def __init__(self, pipe):
        self.captured_packets = None
        self.drop_counts = []
        self.drop_stats_failed = False
        self.thread = threading.Thread(target=self._read, args=(pipe,), daemon=True)
        self.thread.start()

    def _count(self, line):
        match = re.fullmatch(rb"\s*Packets(?: captured)?:\s*(\d+)\s*", line)
        if match:
            self.captured_packets = int(match[1])

    def _line(self, line):
        self._count(line)
        if b"Can't get packet-drop statistics:" in line:
            self.drop_stats_failed = True
        match = re.fullmatch(rb"Packets received/dropped on interface .*?:\s*\d+/(\d+)\s*\(.*\)\s*", line)
        if match:
            if len(self.drop_counts) < MAX_INTERFACES:
                self.drop_counts.append(int(match[1]))
            else:
                self.drop_stats_failed = True

    def _read(self, pipe):
        partial = b""
        try:
            while chunk := pipe.read(4096):
                pieces = re.split(rb"[\r\n]", partial + chunk)
                partial = pieces.pop()[-8192:]
                for line in pieces:
                    self._line(line)
                # The live progress message ends with a space, then sits on
                # the same console line until the next progress update.
                if partial.endswith(b" "):
                    self._count(partial)
            self._line(partial)
        except (OSError, ValueError):
            pass
        finally:
            pipe.close()

    def dropped(self, interface_count):
        if self.drop_stats_failed or len(self.drop_counts) != interface_count:
            return None
        return sum(self.drop_counts)


class Parser:
    """One TShark process reading a growing file on stdin, without controlling capture."""
    def __init__(self, config, environment, job, writer, capture_finished):
        self.config = config
        self.writer = writer
        self.capture_finished = capture_finished
        self.cancelled = threading.Event()
        self.reader_finished = threading.Event()
        self.tail_finished = threading.Event()
        self.stream_bytes = 0
        self.highest_frame = 0
        self.rejected = 0
        self.last_progress = time.monotonic()
        self.error = None
        self.child = subprocess.Popen(
            tshark_command(config.tshark), cwd=config.tshark.parent, env=environment,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            bufsize=0, creationflags=CREATE_NO_WINDOW)
        try:
            job.assign(self.child)
        except BackendError:
            self.child.kill()
            self.child.wait(timeout=3)
            self.child.stdin.close()
            self.child.stdout.close()
            raise
        self.tail_thread = threading.Thread(target=self._tail, daemon=True)
        self.reader_thread = threading.Thread(target=self._read, daemon=True)
        self.tail_thread.start()
        self.reader_thread.start()

    def _tail(self):
        try:
            with self.config.capture_path.open("rb", buffering=0) as source:
                while not self.cancelled.is_set():
                    chunk = source.read(65536)
                    if chunk:
                        pending = memoryview(chunk)
                        while pending and not self.cancelled.is_set():
                            count = self.child.stdin.write(pending)
                            if not count:
                                raise BrokenPipeError
                            pending = pending[count:]
                            self.stream_bytes += count
                    elif self.capture_finished.wait(0.05):
                        # Capture has closed the file. Read once more in case the
                        # last block was appended between read() and the signal.
                        chunk = source.read(65536)
                        if not chunk:
                            break
                        source.seek(-len(chunk), os.SEEK_CUR)
        except (OSError, ValueError):
            if not self.cancelled.is_set():
                self.error = "PARSER_INPUT_FAILED"
        finally:
            try:
                self.child.stdin.close()
            except OSError:
                pass
            self.tail_finished.set()

    def _read(self):
        # readline on BufferedReader is important: an unbuffered pipe's readline
        # would perform a separate system call for each byte.
        import io
        stream = io.BufferedReader(self.child.stdout, buffer_size=65536)
        try:
            while raw := stream.readline(MAX_LINE + 1):
                if len(raw) > MAX_LINE:
                    while raw and not raw.endswith(b"\n"):
                        raw = stream.readline(MAX_LINE + 1)
                    self.rejected += 1
                    continue
                packet = parse_packet(raw)
                if packet is None or packet["interface_id"] >= len(self.config.interfaces):
                    self.rejected += 1
                    continue
                if not self.writer.packet(packet, self.cancelled):
                    self.rejected += 1
                    break
                self.highest_frame = max(self.highest_frame, packet["sequence"])
                self.last_progress = time.monotonic()
        except (OSError, ValueError):
            if not self.cancelled.is_set():
                self.error = "PARSER_OUTPUT_FAILED"
        finally:
            stream.close()
            self.reader_finished.set()

    def stop(self):
        self.cancelled.set()
        try:
            if self.child.poll() is None:
                self.child.kill()
        except OSError:
            return False
        try:
            self.child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            return False
        self.tail_thread.join(timeout=0.5)
        self.reader_thread.join(timeout=0.5)
        return True


def file_size(path):
    try:
        return path.stat().st_size
    except OSError:
        return 0


def commands_from_stdin(commands, stopping):
    partial = b""
    too_long = False
    try:
        # Use raw pipe reads so an idle daemon cannot hold the buffered stdin
        # lock during interpreter shutdown (e.g. dumpcap reaches its own limit).
        while chunk := os.read(sys.stdin.fileno(), 4096):
            segments = chunk.split(b"\n")
            for index, segment in enumerate(segments):
                if not too_long:
                    partial += segment
                    too_long = len(partial) > 4096
                if index == len(segments) - 1:
                    break
                if not too_long:
                    try:
                        message = json.loads(partial)
                    except (ValueError, UnicodeError):
                        message = None
                    if message == {"command": "stop"}:
                        stopping.set()
                        return
                    if message == {"command": "retry_parser"}:
                        commands.set()
                partial = b""
                too_long = False
    except (OSError, ValueError):
        pass
    finally:
        stopping.set()


def graceful_stop(child):
    """Target only the dumpcap process group in the helper's console."""
    if child.poll() is not None:
        return child.returncode == 0
    try:
        child.send_signal(signal.CTRL_BREAK_EVENT)
        return child.wait(timeout=5) == 0
    except (OSError, subprocess.TimeoutExpired):
        try:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            pass
        return False


def error_event(code, parser=False):
    return {"type": "parser_error" if parser else "error", "code": code,
            "message": code, "fatal": not parser}


def has_console():
    return os.name == "nt" and bool(ctypes.windll.kernel32.GetConsoleCP())


def capture(config, writer):
    parent = None
    job = None
    decoder_temp = None
    child = None
    report = None
    parser = None
    parser_status = "starting"
    parser_error = None
    parser_highest = 0
    parser_rejected = 0
    parser_stream_bytes = 0
    parser_exit_unconfirmed = False
    cleanup_errors = []
    reason = "capture_error"
    failed = False
    stopping = threading.Event()
    retry_parser = threading.Event()
    capture_finished = threading.Event()

    def stats():
        size = file_size(config.capture_path)
        captured = report.captured_packets if report else None
        last_frame = max(parser_highest, parser.highest_frame if parser else 0)
        offset = parser.stream_bytes if parser else parser_stream_bytes
        return {"type": "stats", "captured_packets": captured, "captured_bytes": size,
                "telemetry_dropped": parser_rejected + (parser.rejected if parser else 0),
                "capture_dropped": report.dropped(len(config.interfaces)) if report else None,
                "parsed_packets": last_frame, "parser_stream_bytes": offset,
                "parser_backlog_bytes": max(0, size - offset),
                "parser_backlog_packets": max(0, captured - last_frame) if captured is not None else None,
                "parser_status": parser_status, "parser_error_code": parser_error}

    def retire_parser():
        nonlocal parser, parser_rejected, parser_highest, parser_stream_bytes, parser_exit_unconfirmed
        if parser is not None:
            if not parser.stop():
                cleanup_errors.append("PARSER_STOP_TIMEOUT")
                parser_exit_unconfirmed = True
            parser_highest = max(parser_highest, parser.highest_frame)
            parser_rejected += parser.rejected
            parser_stream_bytes = parser.stream_bytes
            parser = None

    try:
        parent = ParentWatch(config.parent_pid)
        job = ChildJob()
        if not parent.alive():
            raise BackendError("PARENT_UNAVAILABLE")
        require_npcap()
        # The UI launched this helper in a dedicated hidden console. A new
        # dumpcap process group can receive a targeted CTRL_BREAK, with no
        # signal directed at any other process group.
        if not has_console():
            raise BackendError("CAPTURE_CONSOLE_UNAVAILABLE")
        decoder_temp = tempfile.TemporaryDirectory(prefix="decoder-", dir=config.capture_dir)
        environment = isolated_env(Path(decoder_temp.name))
        available = {item["id"].casefold(): item for item in enumerate_interfaces(config.dumpcap, environment)}
        if any(value.casefold() not in available for value in config.interfaces):
            raise BackendError("NPCAP_INTERFACE_CHANGED")
        selected = [available[value.casefold()] for value in config.interfaces]
        if config.capture_path.exists() or config.capture_path.is_symlink():
            raise BackendError("CAPTURE_FILE_EXISTS")
        threading.Thread(target=commands_from_stdin, args=(retry_parser, stopping), daemon=True).start()
        if stopping.is_set() or not parent.alive():
            reason = "user_stop" if stopping.is_set() else "parent_exit"
        else:
            try:
                child = subprocess.Popen(
                    dumpcap_command(config), cwd=config.dumpcap.parent, env=environment,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                    creationflags=CREATE_NEW_PROCESS_GROUP, bufsize=0)
                job.assign(child)
            except OSError:
                raise BackendError("DUMPCAP_START_FAILED") from None
            report = DumpcapReport(child.stderr)
            # A valid pcapng section header identifies an opened file, even
            # when no network packets occur. Child exit is checked as well.
            start_deadline = time.monotonic() + 15
            while file_size(config.capture_path) < 28:
                if child.poll() is not None:
                    raise BackendError("DUMPCAP_START_FAILED")
                if stopping.is_set() or not parent.alive():
                    break
                if time.monotonic() >= start_deadline:
                    raise BackendError("DUMPCAP_START_TIMEOUT")
                time.sleep(0.05)
            if not stopping.is_set() and parent.alive():
                if child.poll() not in (None, 0):
                    raise BackendError("DUMPCAP_START_FAILED")
                writer.control({"type": "ready", "session_id": config.session_id,
                                "capture_path": str(config.capture_path), "pcap_path": str(config.capture_path),
                                "coverage": {"interfaces": selected, "mode": "passive",
                                             "promiscuous": False, "direction": "unknown"}})
                retry_parser.set()
            next_stats = time.monotonic()
            while True:
                if stopping.is_set() or writer.failed.is_set() or not parent.alive():
                    reason = "user_stop" if stopping.is_set() else "parent_exit"
                    break
                if retry_parser.is_set():
                    retry_parser.clear()
                    retire_parser()
                    parser_status = "starting"
                    parser_error = None
                    try:
                        if parser_exit_unconfirmed:
                            raise BackendError("PARSER_STOP_TIMEOUT")
                        parser = Parser(config, environment, job, writer, capture_finished)
                        parser_status = "running"
                    except (BackendError, OSError, subprocess.TimeoutExpired) as failure:
                        parser_status = "failed"
                        parser_error = failure.code if isinstance(failure, BackendError) else "PARSER_START_FAILED"
                        writer.control(error_event(parser_error, parser=True))
                if child.poll() is not None:
                    if child.returncode == 0:
                        threshold = (config.max_capture_bytes - SIZE_RESERVE) // 1000 * 1000
                        reason = "size_limit" if file_size(config.capture_path) >= threshold else "capture_ended"
                    else:
                        raise BackendError("DUMPCAP_EXIT_FAILED")
                    break
                if file_size(config.capture_path) >= config.max_capture_bytes:
                    reason = "size_limit"
                    break
                if parser is not None:
                    backlog = max(0, file_size(config.capture_path) - parser.stream_bytes)
                    count_backlog = max(0, report.captured_packets - parser.highest_frame
                                        ) if report.captured_packets is not None else 0
                    if parser.error or parser.child.poll() is not None:
                        parser_error = parser.error or "PARSER_EXITED"
                    elif ((backlog > 0 or count_backlog > 0)
                          and time.monotonic() - parser.last_progress > 30):
                        parser_error = "PARSER_STALLED"
                    elif parser.rejected >= 32 and parser.highest_frame == 0:
                        parser_error = "PARSER_INVALID_OUTPUT"
                    if parser_error:
                        parser_status = "failed"
                        writer.control(error_event(parser_error, parser=True))
                        retire_parser()
                    elif backlog > 1024 * 1024:
                        parser_status = "catching_up"
                    else:
                        parser_status = "running"
                if time.monotonic() >= next_stats:
                    writer.control(stats())
                    next_stats = time.monotonic() + 0.5
                time.sleep(0.05)

            if not graceful_stop(child):
                cleanup_errors.append("DUMPCAP_FORCED_STOP")
            capture_finished.set()
            if report:
                report.thread.join(timeout=2)
            # Permit a bounded flush of the remaining capture data and
            # decoder output before ending the session.
            if parser is not None:
                deadline = time.monotonic() + 5
                while (not parser.reader_finished.is_set() or not parser.tail_finished.is_set()
                       or parser.child.poll() is None) and time.monotonic() < deadline:
                    time.sleep(0.05)
                if (parser.child.poll() == 0 and parser.reader_finished.is_set()
                        and parser.tail_finished.is_set() and parser.error is None
                        and parser.rejected == 0 and parser.stream_bytes == file_size(config.capture_path)
                        and (report.captured_packets is None
                             or parser.highest_frame == report.captured_packets)):
                    parser_status = "complete"
                else:
                    parser_status = "incomplete"
                    parser_error = parser.error or "PARSER_DRAIN_INCOMPLETE"
                    writer.control(error_event(parser_error, parser=True))
                retire_parser()
            elif parser_status != "failed":
                parser_status = "incomplete"
    except Exception as failure:
        failed = True
        code = failure.code if isinstance(failure, BackendError) else "CAPTURE_INTERNAL_ERROR"
        writer.control(error_event(code))
    finally:
        if child is not None and child.poll() is None and not graceful_stop(child):
            cleanup_errors.append("DUMPCAP_FORCED_STOP")
        elif child is not None and child.poll() not in (None, 0) and "DUMPCAP_FORCED_STOP" not in cleanup_errors:
            cleanup_errors.append("DUMPCAP_EXIT_FAILED")
        capture_finished.set()
        if parser_status in ("starting", "running", "catching_up"):
            parser_status = "incomplete"
        retire_parser()
        if report is not None:
            report.thread.join(timeout=2)
        if job is not None:
            job.close()
        if parent is not None:
            parent.close()
        if decoder_temp is not None:
            try:
                decoder_temp.cleanup()
            except OSError:
                cleanup_errors.append("DECODER_PROFILE_CLEANUP_FAILED")
        if child is not None and child.poll() is None:
            cleanup_errors.append("CAPTURE_EXIT_UNCONFIRMED")
        if file_size(config.capture_path) > config.max_capture_bytes:
            writer.control(error_event("CAPTURE_LIMIT_EXCEEDED"))
            failed = True
        writer.close(stats(), {
            "type": "stopped", "reason": reason, "cleanup_ok": not cleanup_errors,
            "cleanup_errors": cleanup_errors, "parser_status": parser_status})
    return 1 if failed or cleanup_errors else 0


def main():
    parser = argparse.ArgumentParser(description="Passive Npcap capture backend")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--config")
    action.add_argument("--probe", metavar="WIRESHARK_DIR")
    action.add_argument("--interfaces", metavar="WIRESHARK_DIR")
    args = parser.parse_args()
    if args.probe or args.interfaces:
        result = probe(args.probe or args.interfaces, list_interfaces=args.interfaces is not None)
        print(json.dumps(result, ensure_ascii=True), flush=True)
        return 0 if result["ok"] else 1
    if os.name == "nt":
        import msvcrt
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    writer = EventWriter()
    try:
        config = load_config(args.config)
    except BackendError as failure:
        writer.close(error_event(failure.code), {"type": "stopped", "reason": "invalid_config",
                                                "cleanup_ok": True, "cleanup_errors": [],
                                                "parser_status": "incomplete"})
        return 1
    return capture(config, writer)


if __name__ == "__main__":
    raise SystemExit(main())
