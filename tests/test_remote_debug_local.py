"""Offline tests for the operator-confirmed local entry."""
import io
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

PLUGIN = Path(__file__).resolve().parents[1] / 'plugins/lhomedesk-debug'
sys.path.insert(0, str(PLUGIN))
from remotedebug import local_session as local


class LocalSessionTests(unittest.TestCase):
    def test_host_query_denied_and_untrusted_parents_fail_before_activity_or_dispatch(self):
        thread = '12345678-1234-1234-1234-123456789000'
        env = {'CODEX_THREAD_ID': thread, 'CODEX_SESSION_ID': thread,
               'CODEX_TOOL_CALL_ID': 'fixture', 'SystemRoot': 'C:/Windows'}
        with patch.dict(os.environ, env), patch.object(sys, 'platform', 'win32'), \
                patch.object(local.subprocess, 'CREATE_NO_WINDOW', 0, create=True), \
                patch.object(local.subprocess, 'run') as run, patch.object(local, 'ActivityReader') as reader:
            engine = Mock()
            for status in (1, 2, 3, 4, 5):
                run.return_value = SimpleNamespace(returncode=status, stdout=b'123')
                code = 'LOCAL_HOST_QUERY_DENIED' if status == 5 else 'LOCAL_HOST_UNVERIFIED'
                with self.subTest(status=status), self.assertRaisesRegex(RuntimeError, '^' + code + '$'):
                    local.run_local(engine, None, 'fixture', 'one', str)
            reader.assert_not_called()
            engine.assert_not_called()

    def test_no_thread_override_or_approval_action(self):
        for payload in [{'name': 'connect'}, {'name': 'approve'}, {'name': 'read_ssh', 'session': 'other'},
                        {'name': 'disconnect', 'approved': True}, {'name': 'connection_status', '_meta': {}},
                        {'name': 'send_ssh', 'threadId': 'other'}, [], None]:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                local.parse_action(json.dumps(payload), 'own')

    def test_session_bound_in_memory(self):
        row = local.parse_action('{"name":"read_ssh","offset":42}', 'own')
        self.assertEqual(row, {'name': 'read_ssh', 'arguments': {'offset': 42, 'session': 'own'}})
        screenshot=local.parse_action('{"name":"capture_ssh_screen"}', 'own')
        self.assertEqual(screenshot, {'name':'capture_ssh_screen','arguments':{'session':'own'}})
        click=local.parse_action('{"name":"click_ssh_screen","frame_id":"abc","x":1,"y":2,"request_id":"one"}', 'own')
        self.assertEqual(click['arguments']['session'],'own')
        with self.assertRaises(ValueError):
            local.parse_action('{"name":"click_ssh_screen","session":"other"}', 'own')

    def test_ambiguous_device_fails_closed(self):
        device = {'name': '示例', 'target': '123456789'}
        self.assertIs(local.choose_device([device], '示例'), device)
        for rows in [[], [device, dict(device, target='987654321')], [dict(device, target='abc')]]:
            with self.assertRaisesRegex(RuntimeError, 'TARGET_NOT_UNIQUE'):
                local.choose_device(rows, '示例')

    def test_local_stdio_accepts_long_escaped_input_and_distinguishes_invalid_json(self):
        calls = []

        def dispatch(params, approval, local_thread):
            calls.append(params)
            if params['name'] == 'list_devices':
                return {'devices': [{'name': 'fixture', 'target': '123456789'}]}
            if params['name'] == 'connect':
                return {'state': 'connected', 'session': 'own'}
            if params['name'] == 'send_ssh':
                return {'state': 'acknowledged'}
            if params['name'] == 'disconnect':
                return {'state': 'closed'}
            return {}

        def send(text, key):
            return (json.dumps({'name': 'send_ssh', 'text': text, 'request_id': key}) + '\n').encode('utf-8')

        short = ('测试🙂"\\' * 36) + '\r'
        escaped = '\0' * local.SSH_INPUT_LIMIT
        raw = (b'{"name":"send_ssh","text":"\xff","request_id":"invalid"}\n'
               + send(short, 'quoted') + send(escaped, 'escaped') + b'{"name":"disconnect"}\n')
        stopped = threading.Event()
        engine = SimpleNamespace(dispatch=dispatch, stopped=stopped, close=stopped.set)
        with patch.object(local, 'verify_host', return_value=('fixture-chat', 123)), \
                patch.object(local, 'process_alive', return_value=True), patch.object(local, 'emit') as emit, \
                patch.object(local.sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(raw))):
            local.run_local(lambda home: engine, None, 'fixture', 'stable-request', str)
        self.assertEqual([call['arguments']['text'] for call in calls if call['name'] == 'send_ssh'],
                         [short, escaped])
        self.assertEqual([row.args[0] for row in emit.call_args_list], [
            {'event': 'connection', 'state': 'connected'},
            {'error': 'INVALID_REQUEST_JSON', 'dispatched': False},
            {'state': 'acknowledged'},
            {'state': 'acknowledged'},
            {'state': 'closed'},
        ])

    def test_upload_stops_when_ssh_authorization_is_denied(self):
        engine = Mock(stopped=threading.Event())
        engine.close.side_effect = engine.stopped.set
        engine.dispatch.side_effect = [{}, {'devices': [{'name': 'fixture', 'target': '123456789'}]},
                                       RuntimeError('CONNECTION_APPROVAL_REQUIRED')]
        with patch.object(local, 'verify_host', return_value=('fixture-chat', 123)), \
                patch.object(local, 'process_alive', return_value=True), \
                patch('remotedebug.upload.source', return_value=('fixture.zip', b'fixture')), \
                patch('remotedebug.upload.transfer') as transfer:
            with self.assertRaisesRegex(RuntimeError, '^CONNECTION_APPROVAL_REQUIRED$'):
                local.run_local(lambda _: engine, None, 'fixture', 'upload', str, Path('fixture.zip'))
        transfer.assert_not_called()
        self.assertTrue(engine.stopped.is_set())

    def test_upload_waits_before_dispatch_and_disconnects_after_unknown_ack(self):
        class FixtureEngine:
            def __init__(self):
                self.stopped = threading.Event()
                self.requests = []

            def dispatch(self, params, approval, local_thread):
                self.requests.append((params, local_thread))
                if params['name'] == 'list_devices':
                    return {'devices': [{'name': 'fixture', 'target': '123456789'}]}
                if params['name'] == 'connect':
                    if len(self.requests) == 3:
                        return {'state': 'waiting', 'retry_after_ms': 0, 'dispatched': False}
                    return {'state': 'connected', 'session': 'owned'}
                if params['name'] == 'disconnect':
                    return {'state': 'closed'}
                return {}

            def close(self):
                self.stopped.set()

        engine = FixtureEngine()
        artifact = ('synthetic.zip', b'fixture')
        with patch.object(local, 'verify_host', return_value=('fixture-chat', 123)), \
                patch.object(local, 'process_alive', return_value=True), patch.object(local, 'emit') as emit, \
                patch('remotedebug.upload.source', return_value=artifact) as source, \
                patch('remotedebug.upload.transfer', side_effect=RuntimeError('UPLOAD_INPUT_UNKNOWN')) as transfer:
            with self.assertRaisesRegex(RuntimeError, '^UPLOAD_INPUT_UNKNOWN$'):
                local.run_local(lambda home: engine, None, 'fixture', 'stable-request', str, Path(artifact[0]))
        source.assert_called_once_with(Path(artifact[0]))
        transfer.assert_called_once_with(unittest.mock.ANY, 'owned', artifact, emit)
        self.assertEqual([row['name'] for row, thread in engine.requests],
                         ['health', 'list_devices', 'connect', 'connect', 'disconnect'])
        self.assertEqual(engine.requests[2], engine.requests[3])
        self.assertEqual(engine.requests[2][0]['arguments'],
                         {'target': '123456789', 'mode': 'ssh', 'request_id': 'stable-request'})
        self.assertTrue(all(thread == 'fixture-chat' for row, thread in engine.requests))
        self.assertEqual(engine.requests[-1][0]['arguments'], {'session': 'owned'})
        self.assertEqual([row.args[0]['state'] for row in emit.call_args_list], ['waiting', 'connected', 'closed'])
        self.assertTrue(engine.stopped.is_set())

    def test_upload_reports_only_safe_close_reason_and_preserves_transfer_error(self):
        for error_reason, disconnect_reason, expected in [
                (None, 'ACTIVITY_CHECK_FAILED', 'ACTIVITY_CHECK_FAILED'),
                ('BINDING_CHECK_FAILED', 'APPROVAL_ENDED', 'BINDING_CHECK_FAILED'),
                ('private text', 'PEER_DISCONNECTED', 'PEER_DISCONNECTED'),
                (['untrusted'], 'private text', None),
                ('WORKER_FAILED', RuntimeError('private text'), 'WORKER_FAILED')]:
            with self.subTest(expected=expected):
                engine = Mock()
                engine.stopped = threading.Event()
                engine.close.side_effect = engine.stopped.set
                engine.dispatch.side_effect = [
                    {}, {'devices': [{'name': 'fixture', 'target': '123456789'}]},
                    {'state': 'connected', 'session': 'owned'},
                    disconnect_reason if isinstance(disconnect_reason, Exception) else
                    {'state': 'closed', 'close_reason': disconnect_reason, 'text': 'private text'}]
                failure = RuntimeError('CONNECTION_APPROVAL_REQUIRED')
                failure.close_reason = error_reason
                with patch.object(local, 'verify_host', return_value=('fixture-chat', 123)), \
                        patch.object(local, 'process_alive', return_value=True), patch.object(local, 'emit') as emit, \
                        patch('remotedebug.upload.source', return_value=('fixture.zip', b'fixture')), \
                        patch('remotedebug.upload.transfer', side_effect=failure), \
                        self.assertRaises(RuntimeError) as caught:
                    local.run_local(lambda _: engine, None, 'fixture', 'upload', str, Path('fixture.zip'))
                self.assertIs(caught.exception, failure)
                state = 'unknown' if isinstance(disconnect_reason, Exception) else 'closed'
                receipt = {'event': 'disconnect', 'state': state}
                if expected:
                    receipt['close_reason'] = expected
                self.assertEqual(emit.call_args.args[0], receipt)
                self.assertTrue(engine.stopped.is_set())

    def test_missing_or_mismatched_session_never_opens_window(self):
        with patch.dict(os.environ, {'CODEX_THREAD_ID': '12345678-1234-1234-1234-123456789000',
                                     'CODEX_SESSION_ID': 'other'}), self.assertRaisesRegex(RuntimeError, 'NO_THREAD_ID'):
            local.verify_host()
