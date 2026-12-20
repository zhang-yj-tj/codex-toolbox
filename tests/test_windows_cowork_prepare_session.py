from pathlib import Path
from contextlib import closing
import errno
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

PLUGIN = Path(__file__).resolve().parents[1] / 'plugins/windows-cowork'
sys.path.insert(0, str(PLUGIN))
from cowork.state import State, TicketPreparationError


class PrepareSessionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / 'state-fixture'
        self.path = self.home / 'broker.sqlite3'

    def initialize_schema(self):
        with State(self.home).db() as database:
            self.assertEqual(database.execute('SELECT COUNT(*) FROM tickets').fetchone()[0], 0)

    def ticket_count(self):
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as database:
            return database.execute('SELECT COUNT(*) FROM tickets').fetchone()[0]

    def read_only(self):
        self.path.chmod(stat.S_IREAD)
        self.addCleanup(self.path.chmod, stat.S_IREAD | stat.S_IWRITE)

    def call(self, cli=False):
        args = [sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(self.home)]
        params = {'name': 'prepare_session', 'arguments': {}}
        if cli:
            args.append('--request-stdin')
            payload = params
        else:
            args.append('--stdio')
            payload = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': params}
        process = subprocess.run(args, input=(json.dumps(payload) + '\n').encode('utf-8'),
                                 capture_output=True, timeout=20,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if cli:
            self.assertEqual(process.returncode, 1)
            self.assertEqual(process.stdout, b'')
            return json.loads(process.stderr)
        self.assertEqual(process.returncode, 0)
        self.assertEqual(process.stderr, b'')
        result = json.loads(process.stdout)['result']
        return result.get('isError', False), json.loads(result['content'][0]['text'])

    def assert_failure(self, diagnostic, error, stage, outcome='not_created', access=False):
        self.assertEqual(diagnostic['error'], 'WINDOWS_COWORK_BROKER_' + error)
        self.assertEqual(diagnostic['stage'], stage)
        self.assertEqual(diagnostic['ticket_outcome'], outcome)
        self.assertEqual(diagnostic['check_state_access'], access)
        self.assertIs(diagnostic['automatic_retry'], False)
        self.assertNotIn('session_ticket', diagnostic)
        self.assertNotIn(str(self.home), json.dumps(diagnostic))
        self.assertNotIn('private-fixture-marker', json.dumps(diagnostic))

    def test_success_writes_one_ticket_and_returns_it(self):
        is_error, data = self.call()
        self.assertFalse(is_error)
        self.assertEqual(data['expires_in'], 600)
        self.assertEqual(self.ticket_count(), 1)
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as database:
            row = database.execute('SELECT id, session FROM tickets').fetchone()
        self.assertTrue(row[0] == data['session_ticket'])
        self.assertIsNone(row[1])

    @unittest.skipUnless(os.name == 'nt', 'Windows read-only database attribute')
    def test_existing_read_only_database_reports_actual_failed_write(self):
        self.initialize_schema()
        self.read_only()
        is_error, data = self.call()
        self.assertTrue(is_error)
        self.assert_failure(data, 'READ_ONLY', 'ticket_write', access=True)
        self.assertEqual(data['sqlite_code'] & 255, sqlite3.SQLITE_READONLY)
        self.assertEqual(self.ticket_count(), 0)

    @unittest.skipUnless(os.name == 'nt', 'Windows read-only database attribute')
    def test_read_only_initialization_reports_schema_and_no_ticket(self):
        self.home.mkdir()
        with closing(sqlite3.connect(self.path)) as database:
            database.execute('CREATE TABLE unrelated_fixture (id INTEGER)')
        self.read_only()
        is_error, data = self.call()
        self.assertTrue(is_error)
        self.assert_failure(data, 'READ_ONLY', 'schema', access=True)
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as database:
            self.assertIsNone(database.execute("SELECT name FROM sqlite_master WHERE name='tickets'").fetchone())

    def test_real_write_lock_reports_lock_stage_and_creates_no_ticket(self):
        self.initialize_schema()
        # Hold a separate real writer transaction for the entire subprocess call.
        with closing(sqlite3.connect(self.path, isolation_level=None)) as database:
            database.execute('BEGIN IMMEDIATE')
            try:
                is_error, data = self.call()
                self.assertTrue(is_error)
                self.assert_failure(data, 'LOCKED', 'lock')
                self.assertEqual(data['sqlite_code'] & 255, sqlite3.SQLITE_BUSY)
                self.assertEqual(database.execute('SELECT COUNT(*) FROM tickets').fetchone()[0], 0)
            finally:
                database.rollback()
        self.assertEqual(self.ticket_count(), 0)

    def test_open_failure_and_cli_diagnostic_are_sanitized(self):
        self.path.mkdir(parents=True)
        is_error, data = self.call()
        self.assertTrue(is_error)
        self.assert_failure(data, 'OPEN_FAILED', 'open', access=True)
        # Independent CLI invocation against the same non-database fixture has no possible ticket write.
        self.assert_failure(self.call(cli=True), 'OPEN_FAILED', 'open', access=True)

    def test_invalid_database_fails_schema_without_returning_raw_file_content(self):
        self.home.mkdir()
        self.path.write_bytes(b'private-fixture-marker' * 32)
        is_error, data = self.call()
        self.assertTrue(is_error)
        self.assert_failure(data, 'INVALID_DATABASE', 'schema')

    def test_incompatible_ticket_table_fails_write_and_rolls_back(self):
        self.home.mkdir()
        with closing(sqlite3.connect(self.path)) as database:
            database.execute('CREATE TABLE tickets (private_fixture_marker INTEGER)')
        is_error, data = self.call()
        self.assertTrue(is_error)
        self.assert_failure(data, 'DATABASE_ERROR', 'ticket_write')
        self.assertEqual(self.ticket_count(), 0)

    def test_directory_permission_error_does_not_expose_paths_or_raw_message(self):
        denied = PermissionError(errno.EACCES, 'private-fixture-marker', str(self.home))
        with patch.object(Path, 'mkdir', side_effect=denied):
            with self.assertRaises(TicketPreparationError) as raised:
                State(self.home).ticket('test-owner')
        self.assert_failure(raised.exception.diagnostic, 'ACCESS_DENIED', 'state_directory', access=True)
        self.assertNotIn('private-fixture-marker', str(raised.exception))
        self.assertFalse(self.path.exists())

    def test_commit_failure_distinguishes_rollback_and_missing_acknowledgement(self):
        self.initialize_schema()
        for commit_first in (False, True):
            with self.subTest(commit_first=commit_first):
                # The real database receives the write; only its commit acknowledgement is interrupted.
                database = sqlite3.connect(self.path, isolation_level=None)
                attempts = []

                class CommitFailure:
                    def __getattr__(self, name):
                        return getattr(database, name)

                    def execute(self, statement, *args):
                        if statement.startswith('INSERT INTO tickets'):
                            attempts.append('write')
                        return database.execute(statement, *args)

                    def commit(self):
                        if commit_first:
                            database.commit()
                        raise sqlite3.OperationalError('private-fixture-marker')

                with patch('cowork.state.sqlite3.connect', return_value=CommitFailure()):
                    with self.assertRaises(TicketPreparationError) as raised:
                        State(self.home).ticket('test-owner')
                self.assert_failure(raised.exception.diagnostic, 'DATABASE_ERROR', 'commit',
                                    outcome='unknown' if commit_first else 'not_created')
                self.assertEqual(attempts, ['write'])
                self.assertEqual(self.ticket_count(), int(commit_first))

    def test_close_failure_after_successful_commit_preserves_created_outcome(self):
        self.initialize_schema()
        database = sqlite3.connect(self.path, isolation_level=None)

        class CloseFailure:
            def __getattr__(self, name):
                return getattr(database, name)

            def close(self):
                database.close()
                raise OSError(errno.EIO, 'private-fixture-marker')

        with patch('cowork.state.sqlite3.connect', return_value=CloseFailure()):
            with self.assertRaises(TicketPreparationError) as raised:
                State(self.home).ticket('test-owner')
        self.assert_failure(raised.exception.diagnostic, 'IO_ERROR', 'close', outcome='created', access=True)
        self.assertEqual(self.ticket_count(), 1)

    def test_failed_write_and_failed_rollback_report_unknown_without_repeating(self):
        self.initialize_schema()
        database = sqlite3.connect(self.path, isolation_level=None)
        attempts = []

        class RollbackFailure:
            def __getattr__(self, name):
                return getattr(database, name)

            def execute(self, statement, *args):
                result = database.execute(statement, *args)
                if statement.startswith('INSERT INTO tickets'):
                    attempts.append('write')
                    raise OSError(errno.EIO, 'private-fixture-marker')
                return result

            def rollback(self):
                attempts.append('rollback')
                raise sqlite3.OperationalError('private-fixture-marker')

        with patch('cowork.state.sqlite3.connect', return_value=RollbackFailure()):
            with self.assertRaises(TicketPreparationError) as raised:
                State(self.home).ticket('test-owner')
        self.assert_failure(raised.exception.diagnostic, 'IO_ERROR', 'ticket_write', outcome='unknown', access=True)
        self.assertEqual(attempts, ['write', 'rollback'])
        # In this injected case the actual connection close rolls back even though the explicit rollback failed.
        self.assertEqual(self.ticket_count(), 0)


if __name__ == '__main__':
    unittest.main()
