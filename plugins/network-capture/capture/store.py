"""Read-only MCP queries and the GUI-owned metadata database."""

from collections import Counter
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid

ACTIVE = ("starting", "capturing", "stopping")
STATES = (*ACTIVE, "stopped", "failed")
MAX_LIMIT = 500
CAPTURE_LIMIT = 536870912
PROTOCOLS = {"TCP", "UDP", "DNS", "HTTP", "HTTPS", "TLS", "QUIC", "ICMP", "ICMPV6", "IP", "IPV4", "IPV6", "ARP", "ETHERNET"}
METHODS = {"GET", "HEAD", "POST", "PUT", "DELETE", "CONNECT", "OPTIONS", "TRACE", "PATCH"}
COUNTERS = (
    "captured_packets", "captured_bytes", "telemetry_dropped", "capture_dropped",
    "parser_backlog_bytes", "parsed_packets", "parser_stream_bytes", "parser_backlog_packets",
)
_CODE = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
_HOST = re.compile(r"[A-Za-z0-9_.:\-\[\]]{1,253}\Z")
_MAC = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\Z")


def default_home():
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / "CodexToolbox" / "network-capture"
    return Path.home() / "AppData" / "Local" / "CodexToolbox" / "network-capture"


def session_key(value):
    try:
        canonical = str(uuid.UUID(value))
    except (TypeError, ValueError, AttributeError):
        raise ValueError("INVALID_SESSION_ID") from None
    if value != canonical:
        raise ValueError("INVALID_SESSION_ID")
    return canonical


def bounded_int(value, low=0, high=(2**63 - 1)):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("INVALID_INTEGER")
    return value


def code(value, fallback="ENGINE_ERROR"):
    return value if isinstance(value, str) and _CODE.fullmatch(value) else fallback


def host(value):
    return value if isinstance(value, str) and _HOST.fullmatch(value) else None


def address(value):
    if not isinstance(value, str):
        raise ValueError
    if value == "" or _MAC.fullmatch(value):
        return value.lower()
    # A scoped IPv6 address may include an arbitrary textual zone; retain the IP.
    return str(ipaddress.ip_address(value.split("%", 1)[0]))


def safe_fields(value):
    """Retain a small, typed protocol metadata allowlist; never store raw summaries."""
    if not isinstance(value, dict):
        return {}
    fields = {}
    for name in ("http_host", "dns_name"):
        if cleaned := host(value.get(name)):
            fields[name] = cleaned
    method = value.get("http_method")
    if isinstance(method, str) and method.upper() in METHODS:
        fields["http_method"] = method.upper()
    status = value.get("http_status")
    if type(status) is int and 100 <= status <= 599:
        fields["http_status"] = status
    query_type = value.get("dns_type")
    if type(query_type) is int and 0 <= query_type <= 65535:
        fields["dns_type"] = query_type
    elif isinstance(query_type, str) and query_type in ("A", "AAAA", "CNAME", "PTR", "MX", "TXT", "NS", "SOA", "SRV", "HTTPS", "SVCB"):
        fields["dns_type"] = query_type
    dns_rcode = value.get("dns_rcode")
    if type(dns_rcode) is int and 0 <= dns_rcode <= 15:
        fields["dns_rcode"] = dns_rcode
    for name, maximum in (("tls_content_type", 255), ("tls_record_version", 65535)):
        content = value.get(name)
        if type(content) is int and 0 <= content <= maximum:
            fields[name] = content
    return fields


def normalize_packet(event):
    try:
        sequence = bounded_int(event["sequence"], low=0)
        stamp = bounded_int(event["time_ns"], low=0)
        src = address(event["src"])
        dst = address(event["dst"])
        sport = event.get("sport")
        dport = event.get("dport")
        sport = bounded_int(sport, high=65535) if sport is not None else None
        dport = bounded_int(dport, high=65535) if dport is not None else None
        length = bounded_int(event["length"], low=1, high=262144)
    except (TypeError, ValueError, KeyError):
        raise ValueError("INVALID_PACKET") from None
    protocol = str(event.get("protocol", "")).upper()
    if protocol not in PROTOCOLS:
        protocol = "IP"
    direction = event.get("direction")
    if direction not in ("inbound", "outbound", "unknown"):
        raise ValueError("INVALID_PACKET_DIRECTION")
    fields = safe_fields(event.get("fields"))
    summary = f"{protocol} {src}{':'+str(sport) if sport is not None else ''} → {dst}{':'+str(dport) if dport is not None else ''}"
    if "http_method" in fields:
        summary = " ".join(filter(None, [fields["http_method"], fields.get("http_host")]))
    elif "http_status" in fields:
        summary = f"HTTP {fields['http_status']}"
    elif "dns_name" in fields:
        summary = f"DNS {fields.get('dns_type', '')} {fields['dns_name']}".strip()
    interface_id = event.get("interface_id")
    if type(interface_id) is int:
        interface_id = bounded_int(interface_id, high=65535)
    else:
        interface_id = None
    return (sequence, stamp, src, dst, sport, dport, protocol, length, direction, summary,
            json.dumps(fields, ensure_ascii=False), interface_id)


class Store:
    def __init__(self, home):
        self.home = Path(home).resolve()
        self.db = self.home / "metadata.sqlite3"

    def _writer(self):
        conn = sqlite3.connect(self.db, timeout=5)
        conn.execute("PRAGMA foreign_keys=ON")
        conn.row_factory = sqlite3.Row
        return conn

    def _reader(self):
        if not self.db.is_file():
            return None
        conn = sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True, timeout=2)
        conn.execute("PRAGMA query_only=ON")
        conn.row_factory = sqlite3.Row
        return conn

    def initialize(self):
        self.home.mkdir(parents=True, exist_ok=True)
        conn = self._writer()
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript("""
              CREATE TABLE IF NOT EXISTS sessions (
                session_index INTEGER PRIMARY KEY,
                session_id TEXT UNIQUE NOT NULL,
                created_ns INTEGER NOT NULL,
                updated_ns INTEGER NOT NULL,
                state TEXT NOT NULL,
                outgoing_interface TEXT NOT NULL,
                cleanup_ok INTEGER,
                error_code TEXT,
                error_count INTEGER NOT NULL DEFAULT 0,
                packet_count INTEGER NOT NULL DEFAULT 0,
                packet_bytes INTEGER NOT NULL DEFAULT 0,
                captured_packets INTEGER,
                captured_bytes INTEGER,
                telemetry_dropped INTEGER NOT NULL DEFAULT 0,
                capture_dropped INTEGER,
                rejected_events INTEGER NOT NULL DEFAULT 0,
                parser_status TEXT NOT NULL DEFAULT 'starting',
                parser_error_code TEXT,
                parser_backlog_bytes INTEGER,
                parsed_packets INTEGER,
                parser_stream_bytes INTEGER,
                parser_backlog_packets INTEGER,
                interfaces_json TEXT NOT NULL DEFAULT '[]',
                stop_reason TEXT,
                cleanup_errors_json TEXT NOT NULL DEFAULT '[]'
              );
              CREATE TABLE IF NOT EXISTS packets (
                cursor INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL REFERENCES sessions(session_id),
                sequence INTEGER NOT NULL,
                time_ns INTEGER NOT NULL,
                src TEXT NOT NULL,
                dst TEXT NOT NULL,
                sport INTEGER,
                dport INTEGER,
                protocol TEXT NOT NULL,
                length INTEGER NOT NULL,
                direction TEXT NOT NULL,
                summary TEXT NOT NULL,
                fields TEXT NOT NULL,
                interface_id INTEGER,
                UNIQUE(session_id, sequence)
              );
              CREATE INDEX IF NOT EXISTS packets_session_cursor ON packets(session_id,cursor);
              CREATE TABLE IF NOT EXISTS protocols (
                session_id TEXT NOT NULL REFERENCES sessions(session_id),
                protocol TEXT NOT NULL,
                packets INTEGER NOT NULL,
                bytes INTEGER NOT NULL,
                PRIMARY KEY(session_id,protocol)
              );
            """)
        finally:
            conn.close()

    def recover_stale(self):
        """Only called with the GUI process lock. An interrupted capture is uncertain."""
        conn = self._writer()
        try:
            with conn:
                conn.execute(
                    """UPDATE sessions SET state='failed', updated_ns=?,
                    error_code='UI_INTERRUPTED', cleanup_ok=NULL, parser_status='interrupted'
                    WHERE state IN ('starting','capturing','stopping')""",
                    (time.time_ns(),),
                )
        finally:
            conn.close()

    def capture_dir(self, session_id):
        return self.home / "sessions" / session_key(session_id)

    def new_session(self, outgoing_interface):
        session_id = str(uuid.uuid4())
        self.capture_dir(session_id).mkdir(parents=True, exist_ok=False)
        now = time.time_ns()
        conn = self._writer()
        try:
            with conn:
                conn.execute(
                    """INSERT INTO sessions(session_id, created_ns, updated_ns, state, outgoing_interface)
                    VALUES(?,?,?,'starting',?)""",
                    (session_id, now, now, outgoing_interface),
                )
        finally:
            conn.close()
        return session_id

    def transition(self, session_id, state, *, cleanup_ok=None, error_code=None):
        session_key(session_id)
        if state not in STATES:
            raise ValueError("INVALID_STATE")
        conn = self._writer()
        try:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                previous = conn.execute("SELECT state FROM sessions WHERE session_id=?", (session_id,)).fetchone()
                if previous is None:
                    raise ValueError("SESSION_NOT_FOUND")
                # Late ready notifications must never undo a user's stop request.
                if state == "capturing" and previous["state"] != "starting":
                    return
                if state == "stopping" and previous["state"] not in ("starting", "capturing"):
                    return
                conn.execute(
                    """UPDATE sessions SET state=?, updated_ns=?, cleanup_ok=?,
                    error_code=COALESCE(?, error_code) WHERE session_id=?""",
                    (state, time.time_ns(), cleanup_ok, error_code, session_id),
                )
        finally:
            conn.close()

    def note_error(self, session_id, error_code, parser=False):
        conn = self._writer()
        try:
            with conn:
                if parser:
                    conn.execute(
                        """UPDATE sessions SET parser_error_code=?,parser_status='failed',updated_ns=?
                        WHERE session_id=?""",
                        (code(error_code), time.time_ns(), session_id),
                    )
                else:
                    conn.execute(
                        """UPDATE sessions SET error_code=?,error_count=error_count+1,updated_ns=?
                        WHERE session_id=?""",
                        (code(error_code), time.time_ns(), session_id),
                    )
        finally:
            conn.close()

    def parser_state(self, session_id, parser_status):
        conn = self._writer()
        try:
            with conn:
                conn.execute("UPDATE sessions SET parser_status=? WHERE session_id=?",
                             (code(parser_status, "unknown"), session_id))
        finally:
            conn.close()

    def coverage(self, session_id, event):
        coverage = event.get("coverage")
        interfaces = coverage.get("interfaces", []) if isinstance(coverage, dict) else []
        safe = []
        if isinstance(interfaces, list):
            for interface in interfaces[:128]:
                if not isinstance(interface, dict):
                    continue
                key, name = interface.get("id"), interface.get("name")
                if isinstance(key, str) and re.fullmatch(r"[\w{}\\.-]{1,128}", key):
                    name = name if isinstance(name, str) and len(name) <= 256 and name.isprintable() else key
                    safe.append({"id": key, "name": name})
        conn = self._writer()
        try:
            with conn:
                conn.execute("UPDATE sessions SET interfaces_json=? WHERE session_id=?",
                             (json.dumps(safe, ensure_ascii=False), session_id))
        finally:
            conn.close()

    def stopped_result(self, session_id, event):
        values = event.get("cleanup_errors", [])
        errors = [code(value, "UNKNOWN_CLEANUP_ERROR") for value in values[:16]] if isinstance(values, list) else []
        reason = code(event.get("reason"), "unknown")
        conn = self._writer()
        try:
            with conn:
                conn.execute(
                    "UPDATE sessions SET stop_reason=?,cleanup_errors_json=?,parser_status=? WHERE session_id=?",
                    (reason, json.dumps(errors), code(event.get("parser_status"), "unknown"), session_id),
                )
        finally:
            conn.close()

    def ingest(self, session_id, events, rejected=0):
        """Commit a short batch so concurrent read-only clients see live updates."""
        packets = []
        stats = {}
        parser_status = None
        for event in events:
            if event.get("type") == "packet":
                try:
                    packets.append(normalize_packet(event))
                except ValueError:
                    rejected += 1
            elif event.get("type") == "stats":
                for name in COUNTERS:
                    value = event.get(name)
                    if type(value) is int and 0 <= value <= 2**63 - 1:
                        stats[name] = value
                if isinstance(event.get("parser_status"), str):
                    parser_status = code(event["parser_status"], "unknown")
        conn = self._writer()
        try:
            with conn:
                totals = Counter()
                size_by_protocol = Counter()
                for packet in packets:
                    inserted = conn.execute(
                        """INSERT OR IGNORE INTO packets(session_id,sequence,time_ns,src,dst,sport,dport,
                        protocol,length,direction,summary,fields,interface_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (session_id, *packet),
                    )
                    if inserted.rowcount:
                        protocol, length = packet[6:8]
                        totals[protocol] += 1
                        size_by_protocol[protocol] += length
                for protocol, count in totals.items():
                    conn.execute(
                        """INSERT INTO protocols(session_id,protocol,packets,bytes) VALUES(?,?,?,?)
                        ON CONFLICT(session_id,protocol) DO UPDATE SET
                        packets=packets+excluded.packets,bytes=bytes+excluded.bytes""",
                        (session_id, protocol, count, size_by_protocol[protocol]),
                    )
                conn.execute(
                    """UPDATE sessions SET packet_count=packet_count+?,packet_bytes=packet_bytes+?,
                    rejected_events=rejected_events+?,updated_ns=? WHERE session_id=?""",
                    (sum(totals.values()), sum(size_by_protocol.values()), rejected, time.time_ns(), session_id),
                )
                for name, value in stats.items():
                    # name comes from the fixed COUNTERS tuple above.
                    if name in ("parser_backlog_bytes", "parser_backlog_packets", "parser_stream_bytes"):
                        conn.execute(f"UPDATE sessions SET {name}=? WHERE session_id=?", (value, session_id))
                    else:
                        conn.execute(f"UPDATE sessions SET {name}=MAX(COALESCE({name},0),?) WHERE session_id=?", (value, session_id))
                if parser_status:
                    conn.execute("UPDATE sessions SET parser_status=? WHERE session_id=?", (parser_status, session_id))
                    if parser_status in ("running", "starting", "catching_up", "complete"):
                        conn.execute("UPDATE sessions SET parser_error_code=NULL WHERE session_id=?", (session_id,))
        finally:
            conn.close()

    @staticmethod
    def _session(row):
        if row is None:
            return None
        value = dict(row)
        value["cleanup_ok"] = None if value["cleanup_ok"] is None else bool(value["cleanup_ok"])
        value["interfaces"] = json.loads(value.pop("interfaces_json"))
        value["cleanup_errors"] = json.loads(value.pop("cleanup_errors_json"))
        return value

    def latest(self):
        conn = self._reader()
        if conn is None:
            return None
        try:
            return self._session(conn.execute("SELECT * FROM sessions ORDER BY session_index DESC LIMIT 1").fetchone())
        finally:
            conn.close()

    def list_sessions(self, limit=30, before=None):
        bounded_int(limit, 1, MAX_LIMIT)
        if before is not None:
            bounded_int(before, 1)
        conn = self._reader()
        if conn is None:
            return {"sessions": [], "next_before": None, "has_more": False}
        try:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE session_index<? ORDER BY session_index DESC LIMIT ?",
                (before if before is not None else 2**63-1, limit + 1),
            ).fetchall()
            sessions = [self._session(row) for row in rows[:limit]]
            return {
                "sessions": sessions,
                "has_more": len(rows) > limit,
                "next_before": sessions[-1]["session_index"] if sessions else None,
            }
        finally:
            conn.close()

    @staticmethod
    def _require_session(conn, session_id):
        row = conn.execute("SELECT * FROM sessions WHERE session_id=?", (session_key(session_id),)).fetchone()
        if row is None:
            raise ValueError("SESSION_NOT_FOUND")
        return row

    @staticmethod
    def _packet(row):
        result = dict(row)
        result["fields"] = json.loads(result["fields"])
        return result

    def read_packets(self, session_id, cursor=0, limit=100):
        session_key(session_id)
        bounded_int(cursor)
        bounded_int(limit, 1, MAX_LIMIT)
        conn = self._reader()
        if conn is None:
            raise ValueError("SESSION_NOT_FOUND")
        try:
            session = self._require_session(conn, session_id)
            rows = conn.execute(
                """SELECT * FROM packets WHERE session_id=? AND cursor>?
                ORDER BY cursor LIMIT ?""",
                (session_id, cursor, limit + 1),
            ).fetchall()
            packets = [self._packet(row) for row in rows[:limit]]
            return {
                "session_id": session_id,
                "state": session["state"],
                "packets": packets,
                "next_cursor": packets[-1]["cursor"] if packets else cursor,
                "has_more": len(rows) > limit,
            }
        finally:
            conn.close()

    def latest_packets(self, session_id, limit=500):
        """GUI-only bounded tail, avoiding a backlog of stale rows on fast links."""
        bounded_int(limit, 1, MAX_LIMIT)
        conn = self._reader()
        if conn is None:
            return []
        try:
            rows = conn.execute(
                """SELECT * FROM packets WHERE session_id=?
                ORDER BY cursor DESC LIMIT ?""", (session_key(session_id), limit),
            ).fetchall()
            return [self._packet(row) for row in reversed(rows)]
        finally:
            conn.close()

    def packet_detail(self, session_id, cursor):
        session_key(session_id)
        bounded_int(cursor, 1)
        conn = self._reader()
        if conn is None:
            raise ValueError("PACKET_NOT_FOUND")
        try:
            row = conn.execute(
                "SELECT * FROM packets WHERE session_id=? AND cursor=?", (session_id, cursor)
            ).fetchone()
            if row is None:
                raise ValueError("PACKET_NOT_FOUND")
            return self._packet(row)
        finally:
            conn.close()

    def summary(self, session_id):
        session_key(session_id)
        conn = self._reader()
        if conn is None:
            raise ValueError("SESSION_NOT_FOUND")
        try:
            conn.execute("BEGIN")
            session = self._session(self._require_session(conn, session_id))
            protocols = conn.execute(
                "SELECT protocol,packets,bytes FROM protocols WHERE session_id=? ORDER BY packets DESC,protocol",
                (session_id,),
            ).fetchall()
            return {"session": session, "protocols": [dict(row) for row in protocols]}
        finally:
            conn.close()

    def export_manifest(self, session_id):
        session = self.summary(session_id)["session"]
        path = self.capture_dir(session_id) / "capture.pcapng"
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            size = None
        return {
            "session_id": session_id,
            "state": session["state"],
            "cleanup_ok": session["cleanup_ok"],
            "pcap_path": str(path),
            "pcap_exists": size is not None,
            "pcap_bytes": size,
            "pcap_complete": size is not None and size > 0 and session["state"] == "stopped" and session["cleanup_ok"] is True,
            "raw_payload_returned": False,
        }
