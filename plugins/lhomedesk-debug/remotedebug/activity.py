"""Read message timing metadata from one Codex thread's local rollout."""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import stat
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import monotonic

from . import VERSION


MAX_LINE_BYTES = 16 * 1024 * 1024
MAX_EVENTS_PER_POLL = 100_000
SCAN_BATCH_BYTES = 4 * 1024 * 1024
INITIAL_SCAN_SECONDS = 20
MAX_SCAN_SECONDS = 5


class ActivityError(RuntimeError):
    """The thread's activity source cannot be trusted at this time."""


class ActivityScanTimeout(ActivityError):
    """The opening snapshot could not be fully verified within its budget."""


@dataclass(frozen=True)
class ActivityEvent:
    timestamp: float
    event_id: int
    revoke: bool = False


def message_forms(text):
    """Keep literal names in play when interpreting optional emphasis and punctuation."""
    text = text.strip()
    forms = {text, text.rstrip('。！!').rstrip(' \t')}
    for value in tuple(forms):
        if len(value) > 4 and value.startswith('**') and value.endswith('**'):
            body = value[2:-2].strip(' \t')
            forms.update((body, body.rstrip('。！!').rstrip(' \t')))
    return forms


def revoked(record):
    item = record['payload'].get('item')
    if not isinstance(item, dict) or item.get('type') != 'UserMessage' or not item.get('client_id'):
        return False
    parts = item.get('content')
    if not isinstance(parts, list) or len(parts) != 1 or not isinstance(parts[0], dict):
        return False
    text = parts[0].get('text')
    return (isinstance(text, str) and parts[0].get('type') == 'text'
            and not message_forms(text).isdisjoint(
                ('撤销远控授权', '撤销远程授权', '取消远控授权', '停止远控', '不要再连接', '先不要连接')))


def _local_path(value: str | Path) -> Path:
    raw = os.fspath(value)
    if os.name == "nt":
        # Codex's SQLite records can store the canonical Win32 extended form.
        # Accept drive paths only and apply the same containment checks below.
        if raw.startswith("\\\\?\\"):
            raw = raw[4:]
            if not re.match(r"^[A-Za-z]:\\", raw):
                raise ActivityError("Activity storage is not a local drive path.")
        if raw.startswith(("\\\\", "//")):
            raise ActivityError("Activity storage is not a local drive path.")
    return Path(raw)


def _ordinary_path(path: Path, *, directory: bool = False) -> os.stat_result:
    info = path.lstat()
    # Windows junctions and other reparse points also redirect pathname access.
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ActivityError("Activity storage contains a redirected path.")
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode):
        raise ActivityError("Activity storage has an invalid file type.")
    return info


def _host_home() -> Path:
    """Native stdio can filter CODEX_HOME. Bind to the running package, never search homes."""
    configured = os.environ.get("CODEX_HOME")
    package = _local_path(__file__).absolute().parents[1]
    suffix = ("plugins", "cache", "codex-toolbox", "lhomedesk-debug")
    if package.parts[-5:-1] != suffix:
        return _local_path(configured).expanduser() if configured else Path.home() / ".codex"
    try:
        home = package.parents[4]
        if package.name != VERSION:
            raise ActivityError("Native plugin version does not match its directory.")
        current = home
        for part in (*suffix, VERSION, "remotedebug"):
            current /= part
            _ordinary_path(current, directory=True)
        _ordinary_path(home, directory=True)
        _ordinary_path(package / "plugin.json")
        manifest = json.loads((package / "plugin.json").read_bytes())
        if not isinstance(manifest, dict) or manifest.get("name") != suffix[-1] or manifest.get("version") != VERSION:
            raise ActivityError("Native plugin identity is unavailable.")
        if configured and not home.samefile(_local_path(configured).expanduser()):
            raise ActivityError("Native plugin and host storage disagree.")
        return home
    except (OSError, ValueError, IndexError, RecursionError):
        raise ActivityError("Native host storage could not be verified.") from None


def _record(line: bytes) -> dict:
    try:
        obj = json.loads(line)
    except (ValueError, UnicodeError, RecursionError):
        raise ActivityError("Activity storage has an unreadable record.") from None
    if not isinstance(obj, dict) or not isinstance(obj.get("payload"), dict):
        raise ActivityError("Activity storage has an unknown record format.")
    return obj


def _legacy_timestamp(record: dict) -> float:
    value = record.get("timestamp")
    if not isinstance(value, str):
        raise ActivityError("Activity message has no valid completion time.")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo is None:
            raise ValueError
        timestamp = result.timestamp()
    except (ValueError, OverflowError, OSError):
        raise ActivityError("Activity message has no valid completion time.") from None
    if not math.isfinite(timestamp) or timestamp <= 0:
        raise ActivityError("Activity message has no valid completion time.")
    return timestamp


class ActivityReader:
    """Tail an exact thread rollout, retaining only offsets and timing metadata.

    The state database is a read-only lookup. The rollout must be a normal
    file under a Codex session directory and identify the requested thread in
    its own header. Replacing, moving or truncating it invalidates the reader.
    """

    def __init__(self, codex_home: str | Path | None, thread_id: str):
        configured = codex_home or _host_home()
        self.home = Path(os.path.abspath(_local_path(configured).expanduser()))
        self.thread_id = thread_id
        self._path: Path | None = None
        self._file_identity: tuple[int, int] | None = None
        self._header_identity: tuple | None = None
        self._modern = False
        self._offset = 0
        self._previous_size = 0
        self._previous_mtime = 0
        self._failed = False

    def _lookup_path(self) -> Path:
        _ordinary_path(self.home, directory=True)
        db_path = self.home / "state_5.sqlite"
        _ordinary_path(db_path)
        # Give a short registry write time to finish inside the live scan budget.
        # Every poll still requires a fresh mapping before reading any activity.
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=1.25)) as db:
            db.execute("PRAGMA query_only = ON")
            cursor = db.execute("SELECT rollout_path FROM threads WHERE id = ? LIMIT 2", (self.thread_id,))
            rows = cursor.fetchall()
        if len(rows) != 1 or not isinstance(rows[0][0], str) or not rows[0][0]:
            raise ActivityError("No rollout is registered for this chat.")
        candidate = _local_path(rows[0][0])
        if not candidate.is_absolute():
            candidate = self.home / candidate
        candidate = Path(os.path.abspath(candidate))
        for directory in (self.home / "sessions", self.home / "archived_sessions"):
            try:
                relative = candidate.relative_to(directory)
            except ValueError:
                continue
            if not relative.parts:
                break
            _ordinary_path(directory, directory=True)
            parent = directory
            for part in relative.parts[:-1]:
                parent = parent / part
                _ordinary_path(parent, directory=True)
            _ordinary_path(candidate)
            if not candidate.resolve(strict=True).is_relative_to(directory.resolve(strict=True)):
                break
            return candidate
        raise ActivityError("The registered rollout is outside Codex session storage.")

    def _header(self, stream, opening_size) -> tuple[tuple, int, bool]:
        line = stream.readline(min(MAX_LINE_BYTES + 1, opening_size))
        if not line.endswith(b"\n") or len(line) > MAX_LINE_BYTES:
            raise ActivityError("Activity storage has an incomplete header.")
        record = _record(line)
        payload = record["payload"]
        if record.get("type") != "session_meta" or payload.get("id") != self.thread_id:
            raise ActivityError("Activity storage belongs to a different chat.")
        # These header fields distinguish the modern item_completed format from
        # older rollouts which reported genuine messages directly as event_msg.
        session = payload.get("session_id")
        modern = isinstance(session, str) and bool(session)
        identity = (self.thread_id, session, payload.get("creator_user_id"), payload.get("creator_account_id"))
        if any(value is not None and not isinstance(value, str) for value in identity):
            raise ActivityError("Activity storage has an unknown session header.")
        return identity, stream.tell(), modern

    def _message(self, record: dict) -> float | None:
        kind = record.get("type")
        payload = record["payload"]
        if kind in (
            "response_item", "turn_context", "compacted", "token_usage_record", "inter_agent_communication_metadata",
            "world_state",
        ):
            return None
        if kind != "event_msg":
            raise ActivityError("Activity storage has an unknown record type.")
        event_type = payload.get("type")
        if not isinstance(event_type, str) or not event_type:
            raise ActivityError("Activity storage has an unknown event format.")
        if event_type == "item_completed":
            item = payload.get("item")
            if not isinstance(item, dict) or not isinstance(item.get("type"), str):
                raise ActivityError("Activity storage has an unknown completed item format.")
            thread_id = payload.get("thread_id")
            if not isinstance(thread_id, str) or not thread_id:
                raise ActivityError("Activity storage has an unbound completed item.")
            if thread_id != self.thread_id:
                return None
            self._modern = True
            if item["type"] == "UserMessage":
                if not isinstance(item.get("client_id"), str) or not item["client_id"].strip():
                    return None
            elif item["type"] == "AgentMessage":
                if item.get("phase") not in ("commentary", "final_answer"):
                    return None
            else:
                return None
            milliseconds = payload.get("completed_at_ms")
            if type(milliseconds) is not int or milliseconds <= 0 or milliseconds > 253402300799999:
                raise ActivityError("Activity message has no valid completion time.")
            return milliseconds / 1000
        if self._modern or event_type not in ("user_message", "agent_message"):
            return None
        explicit_thread = payload.get("thread_id")
        if explicit_thread is not None and explicit_thread != self.thread_id:
            return None
        if event_type == "agent_message" and payload.get("phase") not in (None, "commentary", "final_answer"):
            return None
        return _legacy_timestamp(record)

    def poll(self) -> list[ActivityEvent]:
        """Return newly appended, qualifying message timestamps in file order."""
        if self._failed:
            raise ActivityError("The activity reader can no longer verify this chat.")
        try:
            return self._poll()
        except ActivityError:
            self._failed = True
            raise
        except (OSError, ValueError, TypeError, sqlite3.Error):
            self._failed = True
            raise ActivityError("The local activity source is unavailable.") from None

    def _poll(self) -> list[ActivityEvent]:
        deadline = monotonic() + (INITIAL_SCAN_SECONDS if self._path is None else MAX_SCAN_SECONDS)
        path = self._lookup_path()
        if self._path is not None and path != self._path:
            raise ActivityError("The activity rollout moved.")
        before = _ordinary_path(path)
        with path.open("rb") as stream:
            info = os.fstat(stream.fileno())
            identity = (info.st_dev, info.st_ino)
            if identity != (before.st_dev, before.st_ino):
                raise ActivityError("The activity rollout changed while opening.")
            if self._file_identity is not None and self._file_identity != identity:
                raise ActivityError("The activity rollout was replaced.")
            if info.st_size < self._previous_size or (
                self._previous_size == info.st_size and self._previous_mtime != info.st_mtime_ns
            ):
                raise ActivityError("The activity rollout was modified outside its append stream.")
            header, header_end, modern = self._header(stream, info.st_size)
            if self._header_identity is not None and (header != self._header_identity or header_end > self._offset):
                raise ActivityError("The activity rollout header changed.")
            if self._path is None:
                self._path = path
                self._file_identity = identity
                self._header_identity = header
                self._modern = modern
                self._offset = header_end

            stream.seek(self._offset)
            events = []
            # Budget the scan rather than the file's lifetime size. Keep reading
            # from the verified offset and deliver events only after a complete
            # scan of the complete records in the opening snapshot.
            batch_end = self._offset
            while self._offset < info.st_size:
                start = self._offset
                if start >= batch_end:
                    self._check_deadline(deadline)
                    batch_end = start + SCAN_BATCH_BYTES
                # Limit reads to the opening size so concurrent appends cannot
                # turn a polling operation into an unbounded scan.
                line = stream.readline(min(MAX_LINE_BYTES + 1, info.st_size - start))
                if len(line) > MAX_LINE_BYTES:
                    raise ActivityError("An activity record exceeds the supported size.")
                if not line.endswith(b"\n"):
                    if len(line) >= MAX_LINE_BYTES:
                        raise ActivityError("An activity record exceeds the supported size.")
                    # A writer may have appended only part of a record. Retry
                    # from this offset on the next poll without using the data.
                    break
                record = _record(line)
                timestamp = self._message(record)
                if timestamp is not None:
                    if len(events) >= MAX_EVENTS_PER_POLL:
                        raise ActivityError("The activity rollout has too many unread message events.")
                    events.append(ActivityEvent(timestamp, start, revoked(record)))
                self._offset = stream.tell()
            after = os.fstat(stream.fileno())
            if after.st_size < info.st_size:
                raise ActivityError("The activity rollout was truncated while being read.")
            if after.st_size == info.st_size and after.st_mtime_ns != info.st_mtime_ns:
                raise ActivityError("The activity rollout was modified while being read.")
            self._check_deadline(deadline)
            self._previous_size = info.st_size
            self._previous_mtime = info.st_mtime_ns
            return events

    @staticmethod
    def _check_deadline(deadline):
        if monotonic() >= deadline:
            raise ActivityScanTimeout("The activity rollout could not be verified within the scan budget.")
