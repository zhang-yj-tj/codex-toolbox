"""Exercise remote approvals with synthetic activity records and clocks only."""

import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/lhomedesk-debug"))
from remotedebug.activity import ActivityError, ActivityReader
from remotedebug.approval import ApprovalError, ApprovalManager, IDLE_SECONDS, thread_id_from_metadata


class Clock:
    def __init__(self):
        self.mono = 10.0
        self.wall = 1_800_000_000.0

    def advance(self, seconds):
        self.mono += seconds
        self.wall += seconds


class Rollout:
    def __init__(self, home, thread_id, clock, *, modern=True, register=True):
        self.home, self.thread_id, self.clock = home, thread_id, clock
        folder = home / "sessions" / "2026" / "12" / "14"
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / (thread_id + ".jsonl")
        header = {"id": thread_id}
        if modern:
            header.update(session_id="synthetic-session", creator_user_id="synthetic-user")
        self.append("session_meta", header)
        if register:
            with closing(sqlite3.connect(home / "state_5.sqlite")) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS threads (id TEXT PRIMARY KEY, rollout_path TEXT NOT NULL)")
                db.execute("INSERT INTO threads VALUES (?, ?)", (thread_id, str(self.path)))

    def record(self, kind, payload):
        return {
            "timestamp": datetime.fromtimestamp(self.clock.wall, timezone.utc).isoformat(),
            "type": kind,
            "payload": payload,
        }

    def append(self, kind, payload):
        with self.path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(self.record(kind, payload)) + "\n")

    def item(self, kind, *, thread_id=None, stamp=None, **fields):
        self.append("event_msg", {
            "type": "item_completed",
            "thread_id": self.thread_id if thread_id is None else thread_id,
            "completed_at_ms": int((self.clock.wall if stamp is None else stamp) * 1000),
            "item": {"type": kind, **fields},
        })

    def user(self, **fields):
        self.item("UserMessage", client_id="human-message", content="synthetic private text", **fields)


class RemoteDebugApprovalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.clock = Clock()
        self.rollout = Rollout(self.home, "chat-a", self.clock)
        self.rollout.user()
        self.manager = self.new_manager()
        self.prompts = []

    def new_manager(self):
        return ApprovalManager(self.home, monotonic=lambda: self.clock.mono, wall=lambda: self.clock.wall)

    def approve(self, prompt):
        self.prompts.append(prompt)
        return True

    def ensure(self, *, thread_id="chat-a", local="local-user", target="123456789",
               activation="signal-url-hash", caps=("ssh", "watch"), approve=None, manager=None):
        return (manager or self.manager).ensure(
            thread_id, local, target, activation, caps, self.approve if approve is None else approve
        )

    def test_host_thread_id_only(self):
        self.assertEqual(thread_id_from_metadata({"_meta": {"threadId": "chat-a"}, "arguments": {"threadId": "chat-b"}}), "chat-a")
        for params in ({"arguments": {"threadId": "chat-a"}}, {"_meta": {"sessionId": "chat-a"}}, None):
            with self.assertRaisesRegex(ApprovalError, "trusted chat identity"):
                thread_id_from_metadata(params)

    def test_reconnect_one_second_before_expiry_never_buys_three_more_hours(self):
        from io import BytesIO
        from remotedebug.approval import ChatLease
        original = self.clock.wall
        self.clock.advance(IDLE_SECONDS - 1)
        handle = BytesIO()
        key = self.ensure(approve=lambda _: ChatLease(handle, original))
        self.assertTrue(self.manager.valid(key))
        self.clock.advance(1)
        self.assertEqual(self.manager.sweep(), {key})
        self.assertTrue(handle.closed)

    def test_direct_revocation_closes_live_connections_only_in_own_chat(self):
        key = self.ensure()
        self.rollout.item("AgentMessage", phase="commentary", content=[dict(type="text", text="撤销远控授权")])
        self.assertTrue(self.manager.valid(key))
        self.rollout.item("UserMessage", client_id="client", content=[dict(type="text", text="撤销远控授权")])
        self.assertEqual(self.manager.sweep(), {key})
        self.assertFalse(self.manager.valid(key))

    def test_requires_boolean_acceptance_and_new_approval_kept_in_memory(self):
        for outcome in (False, {"approved": True}, 1):
            with self.assertRaises(ApprovalError) as caught:
                self.ensure(approve=lambda prompt, outcome=outcome: outcome)
            self.assertEqual(caught.exception.code, "APPROVAL_DENIED")
        key = self.ensure()
        self.assertTrue(self.manager.valid(key))
        replacement = self.new_manager()
        self.assertFalse(replacement.valid(key))
        self.assertNotEqual(self.ensure(manager=replacement), key)
        self.assertEqual(len(self.prompts), 2)

    def test_reuse_and_tool_activity_never_extend_three_hour_window(self):
        key = self.ensure()
        self.clock.advance(IDLE_SECONDS - 1)
        self.rollout.append("event_msg", {"type": "heartbeat"})
        self.rollout.append("token_usage_record", {"synthetic": True})
        self.rollout.append("inter_agent_communication_metadata", {"synthetic": True})
        self.rollout.append("world_state", {"synthetic": True})
        self.rollout.item("McpToolCall", result="synthetic text")
        self.rollout.item("UserMessage", content="injected text")
        self.rollout.item("AgentMessage", phase="analysis")
        self.rollout.append("response_item", {"type": "message", "role": "user", "content": "injected text"})
        self.assertIs(self.ensure(), key)
        self.assertTrue(self.manager.valid(key))
        self.assertEqual(self.manager.sweep(), set())
        self.clock.advance(1)
        self.assertEqual(self.manager.sweep(), {key})
        self.assertFalse(self.manager.valid(key))
        self.assertEqual(len(self.prompts), 1)

    def test_user_and_normal_assistant_messages_renew(self):
        key = self.ensure()
        for actor in ("user", "commentary", "final_answer"):
            self.clock.advance(IDLE_SECONDS - 1)
            if actor == "user":
                self.rollout.user()
            else:
                self.rollout.item("AgentMessage", phase=actor, content="synthetic assistant text")
            self.assertEqual(self.manager.sweep(), set())
        self.clock.advance(IDLE_SECONDS - 1)
        self.assertTrue(self.manager.valid(key))
        self.clock.advance(1)
        self.assertEqual(self.manager.sweep(), {key})
        self.assertEqual(len(self.prompts), 1)

    def test_late_activity_cannot_restore_expired_grant(self):
        key = self.ensure()
        self.clock.advance(IDLE_SECONDS)
        self.rollout.user()
        self.clock.advance(1)
        self.rollout.item("AgentMessage", phase="final_answer")
        self.assertEqual(self.manager.sweep(), {key})
        self.assertFalse(self.manager.valid(key))
        replacement = self.ensure()
        self.assertNotEqual(replacement, key)
        self.assertEqual(len(self.prompts), 2)

    def test_queued_expiry_never_identifies_a_reapproved_connection(self):
        previous = self.ensure()
        self.clock.advance(IDLE_SECONDS)
        self.rollout.user()
        replacement = self.ensure()
        self.assertNotEqual(previous, replacement)
        self.assertEqual(self.manager.sweep(), {previous})
        self.assertTrue(self.manager.valid(replacement))

    def test_late_poll_honors_messages_completed_before_expiry(self):
        key = self.ensure()
        self.clock.advance(IDLE_SECONDS - 1)
        self.rollout.user()
        self.clock.advance(2)
        self.assertEqual(self.manager.sweep(), set())
        self.assertTrue(self.manager.valid(key))

    def test_other_chat_activity_cannot_renew(self):
        other_rollout = Rollout(self.home, "chat-b", self.clock)
        other_rollout.user()
        key_a = self.ensure()
        key_b = self.ensure(thread_id="chat-b")
        self.clock.advance(IDLE_SECONDS - 1)
        other_rollout.user()
        self.rollout.user(thread_id="chat-b")
        self.clock.advance(1)
        self.assertEqual(self.manager.sweep(), {key_a})
        self.assertTrue(self.manager.valid(key_b))

    def test_binding_changes_require_new_approval(self):
        keys = [self.ensure()]
        keys.append(self.ensure(target="987654321"))
        keys.append(self.ensure(target="987654321", local="other-user"))
        keys.append(self.ensure(target="987654321", local="other-user", activation="new-signal-hash"))
        keys.append(self.ensure(target="987654321", local="other-user", activation="new-signal-hash", caps=("watch",)))
        self.assertEqual(len(self.prompts), len(keys))
        self.assertEqual(self.manager.sweep(), set(keys[:-1]))
        self.assertTrue(self.manager.valid(keys[-1]))
        self.manager.revoke_all()
        self.assertEqual(self.manager.sweep(), {keys[-1]})
        self.assertFalse(self.manager.valid(keys[-1]))

    def test_different_devices_keep_independent_approvals_within_chat(self):
        first = self.ensure()
        second = self.ensure(target="987654321")
        self.assertIs(self.ensure(), first)
        self.assertIs(self.ensure(target="987654321"), second)
        self.assertEqual(len(self.prompts), 2)
        self.clock.advance(IDLE_SECONDS)
        self.assertEqual(self.manager.sweep(), {first, second})

    def test_fresh_acceptance_may_authorize_a_chat_after_inactivity(self):
        self.clock.advance(IDLE_SECONDS + 1)
        key = self.ensure()
        self.clock.advance(1)
        self.rollout.user()
        self.assertTrue(self.manager.valid(key))

    def test_wall_clock_rollback_cannot_extend_grant(self):
        key = self.ensure()
        self.clock.mono += IDLE_SECONDS
        self.clock.wall -= 15000
        self.assertEqual(self.manager.sweep(), {key})

    def test_brief_registry_contention_rechecks_activity_and_revocation(self):
        key = self.ensure()
        for revoke in (False, True):
            with self.subTest(revoke=revoke), closing(sqlite3.connect(
                    self.home / "state_5.sqlite", check_same_thread=False)) as writer:
                writer.execute("BEGIN EXCLUSIVE")
                if revoke:
                    self.rollout.item("UserMessage", client_id="client",
                                      content=[dict(type="text", text="撤销远控授权")])
                release = threading.Timer(0.75, writer.rollback)
                release.start()
                try:
                    self.assertEqual(self.manager.valid(key), not revoke)
                    self.assertFalse(writer.in_transaction)
                finally:
                    release.join()
        self.assertEqual(self.manager.revoked_reason(key), "APPROVAL_ENDED")

    def test_persistent_registry_contention_revokes_grant(self):
        key = self.ensure()
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as writer:
            writer.execute("BEGIN EXCLUSIVE")
            self.assertFalse(self.manager.valid(key))
        self.assertEqual(self.manager.revoked_reason(key), "ACTIVITY_DB_BUSY" if hasattr(sqlite3, "SQLITE_BUSY") else "ACTIVITY_DB_ERROR")
        self.assertFalse(self.manager.valid(key))

    def test_live_diagnostics_distinguish_file_changes_without_exposing_data(self):
        key = self.ensure()
        metadata = self.rollout.path.stat()
        os.utime(self.rollout.path, ns=(metadata.st_atime_ns, metadata.st_mtime_ns + 2_000_000_000))
        self.assertEqual(self.manager.sweep_reasons(), {key: "ACTIVITY_MTIME_CHANGED"})
        key = self.ensure()
        with self.rollout.path.open("rb+") as stream:
            stream.truncate(metadata.st_size - 1)
        self.assertFalse(self.manager.valid(key))
        self.assertEqual(self.manager.revoked_reason(key), "ACTIVITY_FILE_SHRANK")

    def test_large_incremental_tool_records_still_process_trailing_revocation(self):
        key = self.ensure()
        # Multiple batches, escaped text, multibyte input and a revocation phrase inside a tool payload.
        block = "abc\n測試" * 280_000 + "撤销远控授权"
        for _ in range(2):
            self.rollout.append("response_item", {"type": "function_call_output", "output": block})
        self.assertTrue(self.manager.valid(key))
        self.rollout.append("response_item", {"type": "function_call_output", "output": block})
        self.rollout.item("UserMessage", client_id="client", content=[dict(type="text", text="撤销远控授权")])
        self.assertEqual(self.manager.sweep_reasons(), {key: "APPROVAL_ENDED"})

    def test_budget_failure_identifies_verification_stage_without_extending_it(self):
        for times, expected in [([0, 5], "ACTIVITY_LOOKUP_TIMEOUT"),
                                ([0, 0, 5], "ACTIVITY_HEADER_TIMEOUT"),
                                ([0, 0, 0, 5], "ACTIVITY_SCAN_TIMEOUT"),
                                ([0, 0, 0, 0, 5], "ACTIVITY_RECHECK_TIMEOUT")]:
            key = self.ensure()
            with self.subTest(expected=expected), patch("remotedebug.activity.monotonic", side_effect=times):
                self.assertEqual(self.manager.sweep_reasons(), {key: expected})
            self.assertFalse(self.manager.valid(key))

    def test_live_scan_diagnostics_and_limits(self):
        key = self.ensure()
        with patch("remotedebug.activity.monotonic", side_effect=[0, 0, 0, 8]):
            self.assertEqual(self.manager.sweep_reasons(), {key: "ACTIVITY_SCAN_TIMEOUT"})
        key = self.ensure()
        self.rollout.append("response_item", {"fake": "x" * 4096})
        with patch("remotedebug.activity.MAX_LINE_BYTES", 1024):
            self.assertEqual(self.manager.sweep_reasons(), {key: "ACTIVITY_LINE_TOO_LARGE"})
        key = self.ensure()
        self.rollout.user()
        with patch("remotedebug.activity.MAX_EVENTS_PER_POLL", 0):
            self.assertEqual(self.manager.sweep_reasons(), {key: "ACTIVITY_EVENT_LIMIT"})

    def test_activity_errors_never_copy_external_text_to_diagnostics(self):
        for error, expected in [(sqlite3.OperationalError("private fixture path"), "ACTIVITY_DB_ERROR"),
                                (PermissionError("private fixture path"), "ACTIVITY_ACCESS_DENIED"),
                                (OSError("private fixture path"), "ACTIVITY_IO_ERROR")]:
            key = self.ensure()
            with patch.object(ActivityReader, "_lookup_path", side_effect=error):
                self.assertEqual(self.manager.sweep_reasons(), {key: expected})

    def test_unknown_and_unavailable_source_fail_closed(self):
        key = self.ensure()
        self.rollout.append("unrecognized_record_schema", {"content": "private body"})
        self.assertEqual(self.manager.sweep(), {key})
        with self.assertRaises(ApprovalError) as caught:
            self.ensure()
        self.assertEqual(caught.exception.code, "NO_ACTIVITY_SOURCE")
        self.assertNotIn("private body", str(caught.exception))
        self.assertEqual(len(self.prompts), 1)
        with self.assertRaises(ApprovalError) as missing:
            self.ensure(thread_id="unregistered-chat")
        self.assertEqual(missing.exception.code, "NO_ACTIVITY_SOURCE")

    def test_path_and_header_binding_and_rollout_rotation(self):
        key = self.ensure()
        moved = self.rollout.path.with_name("moved.jsonl")
        self.rollout.path.rename(moved)
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            db.execute("UPDATE threads SET rollout_path=? WHERE id=?", (str(moved), "chat-a"))
        self.assertEqual(self.manager.sweep(), {key})
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            db.execute("INSERT INTO threads VALUES (?, ?)", ("wrong-id", str(moved)))
            db.execute("INSERT INTO threads VALUES (?, ?)", ("outside", str(self.home / "outside.jsonl")))
        (self.home / "outside.jsonl").write_text(moved.read_text(encoding="utf-8"), encoding="utf-8")
        for thread in ("wrong-id", "outside"):
            with self.assertRaises(ActivityError):
                ActivityReader(self.home, thread).poll()

    @unittest.skipUnless(os.name == "nt", "Win32 extended path format")
    def test_windows_extended_local_path_and_unc_rejection(self):
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            db.execute("UPDATE threads SET rollout_path=? WHERE id=?", ("\\\\?\\" + str(self.rollout.path), "chat-a"))
        self.assertEqual(len(ActivityReader(self.home, "chat-a").poll()), 1)
        for unsafe in ("\\\\?\\UNC\\server\\share\\rollout.jsonl", "\\\\.\\C:\\rollout.jsonl"):
            with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
                db.execute("UPDATE threads SET rollout_path=? WHERE id=?", (unsafe, "chat-a"))
            with self.assertRaises(ActivityError):
                ActivityReader(self.home, "chat-a").poll()

    def test_partial_line_is_read_only_after_completion_and_body_not_retained(self):
        reader = ActivityReader(self.home, "chat-a")
        events = reader.poll()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].timestamp, self.clock.wall)
        self.assertNotIn("synthetic private text", repr(events) + repr(reader.__dict__))
        record = self.rollout.record("event_msg", {
            "type": "item_completed", "thread_id": "chat-a", "completed_at_ms": int(self.clock.wall * 1000),
            "item": {"type": "AgentMessage", "phase": "commentary", "content": "private partial body"},
        })
        encoded = json.dumps(record).encode("utf-8")
        with self.rollout.path.open("ab") as stream:
            stream.write(encoded[:100])
        self.assertEqual(reader.poll(), [])
        with self.rollout.path.open("ab") as stream:
            stream.write(encoded[100:] + b"\n")
        events = reader.poll()
        self.assertEqual(len(events), 1)
        self.assertNotIn("private partial body", repr(events) + repr(reader.__dict__))
        self.assertEqual(reader.poll(), [])

    def test_scan_timeout_does_not_return_partial_activity_or_resume_after_it(self):
        reader = ActivityReader(self.home, "chat-a")
        self.rollout.user()
        with patch("remotedebug.activity.SCAN_BATCH_BYTES", 1), patch(
            "remotedebug.activity.monotonic", side_effect=[0, 0, 0, 21]
        ), self.assertRaisesRegex(ActivityError, "scan budget"):
            reader.poll()
        with self.assertRaisesRegex(ActivityError, "can no longer verify"):
            reader.poll()
        self.assertEqual(len(ActivityReader(self.home, "chat-a").poll()), 2)

    def test_cold_scan_has_more_time_without_extending_the_live_poll_budget(self):
        reader = ActivityReader(self.home, "chat-a")
        with patch("remotedebug.activity.monotonic", side_effect=[0, 0, 0, 0, 0, 8]):
            self.assertEqual(len(reader.poll()), 1)
        self.rollout.user()
        with patch("remotedebug.activity.monotonic", side_effect=[0, 0, 0, 0, 0, 8]):
            with self.assertRaisesRegex(ActivityError, "scan budget"):
                reader.poll()

    def test_cold_scan_does_not_block_expiry_or_duplicate_an_approval(self):
        active = self.ensure()
        self.clock.advance(IDLE_SECONDS)
        pending = Rollout(self.home, "pending", self.clock)
        pending.user()
        scanned, resume = threading.Event(), threading.Event()
        original = ActivityReader.poll
        result = {}

        def poll(reader):
            events = original(reader)
            if reader.thread_id == "pending" and not scanned.is_set():
                scanned.set()
                if not resume.wait(5):
                    raise ActivityError("Fixture timed out.")
            return events

        def attempt():
            try:
                result["grant"] = self.ensure(thread_id="pending")
            except ApprovalError as error:
                result["error"] = error.code

        worker = threading.Thread(target=attempt)
        with patch.object(ActivityReader, "poll", poll):
            worker.start()
            try:
                self.assertTrue(scanned.wait(2))
                with self.assertRaises(ApprovalError) as pending_check:
                    self.ensure(thread_id="pending")
                self.assertEqual(pending_check.exception.code, "APPROVAL_PENDING")
                self.assertEqual(self.manager.sweep_reasons(), {active: "APPROVAL_ENDED"})
                self.manager.revoke_all()
            finally:
                resume.set()
                worker.join(6)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result, {"error": "APPROVAL_STALE"})
        self.assertEqual(len(self.prompts), 1)

    def test_cold_scan_rechecks_the_rollout_before_requesting_approval(self):
        original = ActivityReader.poll
        scanned = False

        def poll(reader):
            nonlocal scanned
            events = original(reader)
            if not scanned:
                scanned = True
                self.rollout.append("unknown", {"content": "invalid fixture record"})
            return events

        with patch.object(ActivityReader, "poll", poll), self.assertRaises(ApprovalError) as failure:
            self.ensure()
        self.assertEqual(failure.exception.code, "NO_ACTIVITY_SOURCE")
        self.assertEqual(self.prompts, [])

    def test_scan_excludes_concurrent_append_until_next_snapshot(self):
        reader = ActivityReader(self.home, "chat-a")
        original = reader._message

        def append_during_read(record):
            self.rollout.user()
            return original(record)

        with patch.object(reader, "_message", side_effect=append_during_read):
            self.assertEqual(len(reader.poll()), 1)
        self.assertEqual(len(reader.poll()), 1)
        self.assertEqual(reader.poll(), [])

    def test_truncation_during_scan_denies_activity(self):
        reader = ActivityReader(self.home, "chat-a")
        original = reader._message

        def truncate_during_read(record):
            with self.rollout.path.open("r+b") as stream:
                stream.truncate(0)
            return original(record)

        with patch.object(reader, "_message", side_effect=truncate_during_read):
            with self.assertRaisesRegex(ActivityError, "truncated"):
                reader.poll()

    def test_oversized_and_malformed_tool_records_fail_closed(self):
        for mode in ("oversized", "malformed"):
            with self.subTest(mode=mode):
                rollout = Rollout(self.home, mode, self.clock)
                rollout.user()
                if mode == "oversized":
                    rollout.append("response_item", {"type": "function_call_output", "output": "x" * 1024})
                    reason = "record exceeds"
                else:
                    with rollout.path.open("ab") as stream:
                        stream.write(b'{"type":"response_item",invalid}\n')
                    reason = "unreadable record"
                rollout.user()
                with patch("remotedebug.activity.MAX_LINE_BYTES", 1024):
                    with self.assertRaisesRegex(ActivityError, reason):
                        ActivityReader(self.home, mode).poll()

    def test_legacy_messages_only_in_exact_rollout(self):
        legacy = Rollout(self.home, "legacy-chat", self.clock, modern=False)
        legacy.append("event_msg", {"type": "user_message", "message": "synthetic"})
        key = self.ensure(thread_id="legacy-chat")
        self.clock.advance(IDLE_SECONDS - 1)
        legacy.append("event_msg", {"type": "agent_message", "message": "synthetic"})
        self.clock.advance(1)
        self.assertTrue(self.manager.valid(key))

    def test_watchdog_expires_other_chat_while_approval_callback_waits(self):
        key = self.ensure()
        other_rollout = Rollout(self.home, "pending-chat", self.clock)
        other_rollout.user()
        started, release = threading.Event(), threading.Event()
        result = []

        def wait_approval(_prompt):
            started.set()
            return release.wait(5)

        def work():
            try:
                result.append(self.ensure(thread_id="pending-chat", approve=wait_approval))
            except Exception as error:
                result.append(error)

        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        try:
            self.assertTrue(started.wait(3))
            self.clock.advance(IDLE_SECONDS)
            self.assertEqual(self.manager.sweep(), {key})
        finally:
            release.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(result), 1)
        self.assertTrue(self.manager.valid(result[0]))


if __name__ == "__main__":
    unittest.main()
