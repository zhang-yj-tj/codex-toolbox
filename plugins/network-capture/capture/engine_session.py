"""GUI-owned helper lifecycle and bounded real-time metadata ingestion."""

import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time

from .store import ACTIVE, CAPTURE_LIMIT, Store, code
from .windows import console_python

MAX_EVENT_BYTES = 65536
BATCH_SIZE = 256
COMMIT_INTERVAL = 0.20
_EOF = object()


class CaptureController:
    """Only the UI calls start and stop; the MCP server never constructs this."""

    def __init__(self, store: Store):
        self.store = store
        self.session_id = None
        self.process = None
        self.worker = None
        self.start_monotonic = None
        self.stop_monotonic = None
        self.notice = ""

    @property
    def active(self):
        return self.worker is not None and self.worker.is_alive()

    def start(self, interface_label, config_options, executable: Path):
        if self.active:
            return self.session_id
        if not executable.is_file():
            raise ValueError("ENGINE_MISSING")
        self.session_id = self.store.new_session(interface_label)
        capture_dir = self.store.capture_dir(self.session_id)
        config = {
            **config_options,
            "session_id": self.session_id,
            "capture_dir": str(capture_dir),
            "max_capture_bytes": CAPTURE_LIMIT,
            "parent_pid": os.getpid(),
        }
        config_path = capture_dir / "config.json"
        self.notice = ""
        self.start_monotonic = time.monotonic()
        self.stop_monotonic = None
        try:
            config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            # A fixed executable, a fixed command contract, no shell or extra user arguments.
            startup = None
            if os.name == "nt":
                startup = subprocess.STARTUPINFO()
                startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                startup.wShowWindow = subprocess.SW_HIDE
            self.process = subprocess.Popen(
                [console_python(), "-B", str(executable), "--config", str(config_path)],
                cwd=str(executable.parent),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                startupinfo=startup,
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )
        except (OSError, ValueError):
            self.store.transition(self.session_id, "failed", cleanup_ok=True, error_code="ENGINE_START_FAILED")
            raise ValueError("ENGINE_START_FAILED") from None
        events = queue.Queue(maxsize=4096)
        reader = threading.Thread(
            target=self._read_events, args=(self.process, events), daemon=True, name="capture-stdout"
        )
        self.worker = threading.Thread(
            target=self._ingest, args=(self.session_id, self.process, events),
            daemon=False, name="capture-ingest",
        )
        reader.start()
        self.worker.start()
        return self.session_id

    def stop(self):
        if not self.active or self.stop_monotonic is not None:
            return
        self.stop_monotonic = time.monotonic()
        self._request_stop(self.process)
        try:
            self.store.transition(self.session_id, "stopping")
        except Exception:
            self.notice = "METADATA_WRITE_FAILED"

    def retry_parser(self):
        if not self.active or self.stop_monotonic is not None:
            return
        try:
            self.process.stdin.write(b'{"command":"retry_parser"}\n')
            self.process.stdin.flush()
            self.store.parser_state(self.session_id, "starting")
        except (BrokenPipeError, OSError, ValueError):
            self.notice = "PARSER_RETRY_FAILED"

    @staticmethod
    def _request_stop(process):
        try:
            if process.stdin is not None:
                process.stdin.write(b'{"command":"stop"}\n')
                process.stdin.flush()
                process.stdin.close()
        except (BrokenPipeError, OSError, ValueError):
            # A vanished pipe is resolved by the exit/cleanup event readback.
            pass

    @staticmethod
    def _read_events(process, events):
        try:
            while raw := process.stdout.readline(MAX_EVENT_BYTES + 1):
                if len(raw) > MAX_EVENT_BYTES:
                    while raw and not raw.endswith(b"\n"):
                        raw = process.stdout.readline(MAX_EVENT_BYTES + 1)
                    events.put(None)
                    continue
                try:
                    value = json.loads(raw)
                    if not isinstance(value, dict):
                        value = None
                except (ValueError, UnicodeError):
                    value = None
                events.put(value)
        finally:
            if process.stdout is not None:
                process.stdout.close()
            events.put(_EOF)

    def _ingest(self, session_id, process, events):
        batch = []
        rejected = 0
        failed = False
        saw_stopped = False
        cleanup_ok = None
        last_error = None
        stream_ended = False
        deadline = time.monotonic() + COMMIT_INTERVAL

        def commit():
            nonlocal rejected, deadline
            if batch or rejected:
                self.store.ingest(session_id, batch, rejected)
                batch.clear()
                rejected = 0
            deadline = time.monotonic() + COMMIT_INTERVAL

        try:
            while True:
                try:
                    event = events.get(timeout=max(0.0, deadline - time.monotonic()))
                except queue.Empty:
                    commit()
                    continue
                if event is _EOF:
                    stream_ended = True
                    commit()
                    break
                if event is None:
                    rejected += 1
                elif event.get("type") in ("packet", "stats"):
                    batch.append(event)
                elif event.get("type") == "ready":
                    commit()
                    if event.get("session_id") == session_id:
                        self.store.coverage(session_id, event)
                        self.store.transition(session_id, "capturing")
                    else:
                        failed = True
                        last_error = "ENGINE_SESSION_MISMATCH"
                        self.store.note_error(session_id, last_error)
                        self._request_stop(process)
                elif event.get("type") == "error":
                    commit()
                    failed = failed or event.get("fatal", True) is True
                    # Messages are deliberately not copied into MCP-visible storage.
                    last_error = code(event.get("code"))
                    self.store.note_error(session_id, last_error)
                elif event.get("type") == "parser_error":
                    commit()
                    self.store.note_error(session_id, event.get("code"), parser=True)
                elif event.get("type") == "stopped":
                    commit()
                    saw_stopped = True
                    value = event.get("cleanup_ok")
                    cleanup_ok = value if type(value) is bool else None
                    self.store.stopped_result(session_id, event)
                else:
                    rejected += 1
                if len(batch) + rejected >= BATCH_SIZE or time.monotonic() >= deadline:
                    commit()
        except Exception:
            failed = True
            last_error = "METADATA_INGEST_FAILED"
            self.notice = last_error
            self._request_stop(process)
            # Drain the reader so the helper has a chance to finish its own cleanup.
            while not stream_ended:
                event = events.get()
                if event is _EOF:
                    break
                if isinstance(event, dict) and event.get("type") == "stopped":
                    saw_stopped = True
                    value = event.get("cleanup_ok")
                    cleanup_ok = value if type(value) is bool else None
        finally:
            exit_code = process.wait()
            if process.stdin is not None and not process.stdin.closed:
                process.stdin.close()
            if not saw_stopped or cleanup_ok is not True:
                failed = True
                if last_error is None:
                    last_error = "CLEANUP_UNCONFIRMED" if cleanup_ok is None else "CLEANUP_FAILED"
            elif exit_code != 0:
                failed = True
                if last_error is None:
                    last_error = "ENGINE_EXIT_FAILED"
            try:
                self.store.transition(
                    session_id, "failed" if failed else "stopped",
                    cleanup_ok=cleanup_ok, error_code=last_error,
                )
            except Exception:
                self.notice = "METADATA_WRITE_FAILED"

    def timed_notice(self):
        if self.notice:
            return self.notice
        if self.active and self.stop_monotonic is not None:
            if time.monotonic() - self.stop_monotonic > 20:
                return "STOP_PENDING"
        if self.active and self.stop_monotonic is None:
            latest = self.store.latest()
            if latest and latest["state"] == "starting" and time.monotonic() - self.start_monotonic > 20:
                return "START_PENDING"
        return ""
