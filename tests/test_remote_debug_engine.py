"""Host approval, Engine connection ownership, and UTF-8 worker/stdio contracts."""

import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env

PLUGIN = Path(__file__).resolve().parents[1] / 'plugins/lhomedesk-debug'
sys.path.insert(0, str(PLUGIN))
spec = importlib.util.spec_from_file_location('lhomedesk_debug_test_entry', PLUGIN / 'main.py')
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)
from remotedebug.activation import (ActivationError, ActivationManager, DEFAULT_LAN_ACTIVATION_URL,
                                    DEFAULT_PUBLIC_ACTIVATION_URL)
from remotedebug.approval import ApprovalError, ApprovalManager, IDLE_SECONDS
from remotedebug.activity import ActivityEvent, ActivityError
from remotedebug.state import StateError
from remotedebug import activity, runtime
from test_remote_debug_activation import encoded, fixture as activation_fixture, URL as ACTIVATION_URL

SIGNAL = 'wss://debug.example.test/signal'
TARGET = '123456789'
THREAD = 'fixture-chat-1'
OTHER = 'fixture-chat-2'


class FakeActivation:
    def __init__(self):
        self.signal = SIGNAL
        self.error = None

    def get(self):
        if self.error:
            raise ActivationError(self.error)
        return {'signal_url': self.signal, 'passwordless_remote_control': True}

    def status(self):
        return {'activated': self.error is None, 'configured': True}


class FakeBridge:
    def __init__(self):
        self.identity = 'fixture-controller'
        self.error = None
        self.calls = []

    def validate(self, signal_url, passwordless=None):
        self.calls.append((signal_url, passwordless))
        if self.error:
            raise ActivationError(self.error)
        return {'ready': True, 'controller_identity': self.identity}


class FakeWorker:
    def __init__(self):
        self.calls = []
        self.connect_hook = None
        self.write_error = None
        self.close_error = None
        self.watch_leave = None
        self.on_failure = None
        self.closed = False

    def call(self, operation, args=None, timeout=None):
        self.calls.append((operation, dict(args or {})))
        if operation == 'connect' and self.connect_hook:
            self.connect_hook(args['session'])
        if operation == 'write' and self.write_error:
            raise runtime.RuntimeErrorCode(self.write_error)
        if operation == 'devices':
            return {'devices': [{'target': TARGET, 'name': '测试设备'}]}
        if operation == 'close':
            if self.close_error:
                raise runtime.RuntimeErrorCode(self.close_error)
            if self.watch_leave:
                return {'session': args['session'], 'state': 'closed', 'watch_leave': self.watch_leave}
        return {'session': args['session'], 'state': 'closed' if operation == 'close' else 'connected'}

    def close(self):
        self.closed = True

    def operations(self, operation):
        return [args for op, args in self.calls if op == operation]


class ActivitySource:
    """Feed controlled wall times into the actual approval implementation."""
    def __init__(self):
        self.wall = 2_000_000_000.0
        self.mono = 100.0
        self.invalid = set()
        self.queues = {}

    def reader(self, home, thread):
        pending = self.queues.setdefault(thread, [])
        pending.append(ActivityEvent(self.wall, 1))

        def poll():
            if thread in self.invalid:
                raise ActivityError('fixture source unavailable')
            events = pending.copy()
            pending.clear()
            return events

        return SimpleNamespace(poll=poll)

    def advance(self, seconds):
        self.wall += seconds
        self.mono += seconds

    def message(self, thread):
        self.queues.setdefault(thread, []).append(ActivityEvent(self.wall, 2))


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='debug-engine-')
        self.addCleanup(self.tmp.cleanup)
        self.source = ActivitySource()
        self.worker, self.activation, self.bridge = FakeWorker(), FakeActivation(), FakeBridge()
        self.approvals = ApprovalManager(Path(self.tmp.name), reader_factory=self.source.reader,
                                         monotonic=lambda: self.source.mono, wall=lambda: self.source.wall)
        self.engine = entry.Engine(Path(self.tmp.name), worker=self.worker, activation=self.activation,
                                   bridge=self.bridge, approvals=self.approvals)
        self.addCleanup(self.engine.close)
        # Drive timing explicitly rather than racing the background watchdog.
        self.engine.stopped.set()
        self.engine.monitor.join(1)
        self.engine.binding_monitor.join(1)
        self.prompts = []

    def approve(self, prompt):
        self.prompts.append(prompt)
        self.assertEqual(self.worker.operations('connect'), self.connects_before_approval)
        return True

    def call(self, name, args=None, thread=THREAD, approval=None, cancelled=None):
        self.connects_before_approval = self.worker.operations('connect')
        return self.engine.dispatch({'name': name, 'arguments': args or {}, '_meta': {'threadId': thread}},
                                    approval or self.approve, cancelled)

    def connect(self, request='request1', mode='ssh', thread=THREAD, target=TARGET, approval=None, cancelled=None):
        return self.call('connect', {'target': target, 'mode': mode, 'request_id': request}, thread,
                         approval, cancelled)['session']

    def test_both_production_entries_reconnect_until_chat_expiry(self):
        from test_remote_debug_approval import Clock, Rollout
        home = Path(self.tmp.name)
        clock = Clock()
        clock.wall = time.time() - 1
        self.source.wall = clock.wall
        rollout = Rollout(home, THREAD, clock)
        rollout.append('event_msg', dict(type='item_completed', thread_id=THREAD, turn_id='turn',
            completed_at_ms=int(clock.wall*1000), item=dict(type='UserMessage', id='item', client_id='client',
            content=[dict(type='text', text='授权连接测试设备\n', text_elements=[])])))
        args = {'target': TARGET, 'request_id': 'remote'}
        params = {'name': 'connect', 'arguments': args, '_meta': {'threadId': THREAD}}
        self.engine.stopped.clear()
        with patch('remotedebug.activity._host_home', return_value=home), \
                patch('remotedebug.chat_approval.seal', side_effect=lambda b, label, decrypt=False: b[::-1]):
            session = self.engine.dispatch(params, None)['session']
            self.assertEqual(self.engine.dispatch(params, None)['session'], session)
            self.call('disconnect', {'session': session})
            # The original instruction grants SSH without naming a file. The
            # single-file CLI must reconnect through that same verified grant.
            from remotedebug import local_session
            artifact = home / 'fixture.zip'
            artifact.write_bytes(b'fixture')
            with patch.object(local_session, 'verify_host', return_value=(THREAD, 123)), \
                    patch.object(local_session, 'process_alive', return_value=True), \
                    patch.object(local_session, 'emit') as emit, patch('remotedebug.upload.transfer') as transfer, \
                    patch.object(self.engine, 'close'):
                local_session.run_local(lambda _: self.engine, home, TARGET, 'upload', str, artifact)
            transfer.assert_called_once_with(unittest.mock.ANY, self.worker.operations('connect')[-1]['session'],
                                             (artifact.name, b'fixture'), emit)
            self.assertEqual(emit.call_args.args[0], {'event': 'disconnect', 'state': 'closed'})
            again = self.engine.dispatch({'name': 'connect', 'arguments': dict(args, request_id='retry')},
                                         None, local_thread=THREAD)
            self.assertNotEqual(again['session'], session)
            self.assertEqual(len(self.worker.operations('connect')), 3)
            self.source.advance(IDLE_SECONDS)
            self.engine.sweep()
            self.assertTrue(self.engine.connections[again['session']]['closed'])

    def test_local_approval_keeps_the_existing_grant_and_ownership_checks(self):
        params = {'name': 'connect', 'arguments': {'target': TARGET, 'mode': 'ssh', 'request_id': 'local'}}
        with self.assertRaises(ApprovalError):
            self.engine.dispatch(params, lambda _: False, local_thread=THREAD)
        self.assertEqual(self.worker.operations('connect'), [])
        self.connects_before_approval = []
        session = self.engine.dispatch(params, self.approve, local_thread=THREAD)['session']
        self.assertEqual(self.prompts[0]['thread_id'], THREAD)
        status = {'name': 'connection_status', 'arguments': {'session': session}}
        with self.assertRaisesRegex(entry.DebugError, 'CONNECTION_NOT_OWNED'):
            self.engine.dispatch(status, None, local_thread=OTHER)
        self.source.advance(IDLE_SECONDS)
        with self.assertRaisesRegex(entry.DebugError, 'CONNECTION_APPROVAL_REQUIRED'):
            self.engine.dispatch(status, None, local_thread=THREAD)
        self.assertEqual(len(self.worker.operations('close')), 1)

    def test_diagnostic_checks_metadata_without_activating_or_disclosing_identity(self):
        check = {'check_connection_context': True}
        self.assertNotIn('connection_context', self.call('health'))
        self.assertFalse(self.source.queues)
        self.assertEqual(self.call('health', check, thread=None)['connection_context']['activity'], 'NO_THREAD_ID')
        response = self.call('health', check)
        self.assertEqual(response['connection_context'],
                         {'host_thread': True, 'form_elicitation': False, 'activity': 'verified'})
        self.assertNotIn(THREAD, repr(response))
        self.assertFalse(self.approvals._threads)
        self.source.invalid.add(THREAD)
        self.assertEqual(self.call('health', check)['connection_context']['activity'], 'NO_ACTIVITY_SOURCE')
        for invalid in ({'check_connection_context': 1}, {'threadId': THREAD}, {'form_elicitation': True}):
            with self.assertRaisesRegex(entry.DebugError, 'INVALID_ARGUMENTS'):
                self.call('health', invalid)
        self.assertFalse(self.bridge.calls or self.worker.calls or self.prompts or self.approvals._grants)

    def test_diagnostic_does_not_renew_a_grant_or_trigger_another_prompt(self):
        ident = self.connect()
        grant = self.engine.connections[ident]['grant']
        self.source.advance(IDLE_SECONDS - 1)
        independent = SimpleNamespace(poll=lambda: [ActivityEvent(self.source.wall, 2)])
        with patch.object(self.approvals, '_reader_factory', return_value=independent):
            self.call('health', {'check_connection_context': True})
        self.source.advance(2)
        self.assertFalse(self.approvals.valid(grant))
        self.assertEqual(len(self.prompts), 1)

    def test_native_package_uses_own_home_when_filtered_and_rejects_conflicts(self):
        home = Path(self.tmp.name).resolve() / 'fixture'
        root = home / 'plugins/cache/codex-toolbox/lhomedesk-debug' / entry.VERSION
        (root / 'remotedebug').mkdir(parents=True)
        manifest = root / 'plugin.json'
        manifest.write_text(json.dumps({'name': 'lhomedesk-debug', 'version': entry.VERSION}), encoding='utf-8')
        with patch.object(activity, '__file__', str(root / 'remotedebug/activity.py')):
            with fixture_env({'CODEX_HOME': ''}):
                self.assertEqual(activity.ActivityReader(None, THREAD).home, home)
            with fixture_env({'CODEX_HOME': str(home.parent)}):
                with self.assertRaises(ActivityError):
                    activity.ActivityReader(None, THREAD)
            manifest.write_text('{}', encoding='utf-8')
            with fixture_env({'CODEX_HOME': str(home)}):
                with self.assertRaises(ActivityError):
                    activity.ActivityReader(None, THREAD)

    def test_explicit_approval_required_prior_to_first_connection(self):
        with self.assertRaises(ApprovalError) as denied:
            self.connect(approval=lambda _: False)
        self.assertEqual(denied.exception.code, 'APPROVAL_DENIED')
        self.assertFalse(self.worker.operations('connect'))
        session = self.connect()
        self.assertEqual(len(self.prompts), 1)
        self.assertEqual(self.prompts[0]['capabilities'], ['ssh'])
        self.assertEqual(self.worker.operations('connect')[0], {
            'session': session, 'target': TARGET, 'mode': 'ssh',
            'expected_signal': SIGNAL, 'expected_controller': self.bridge.identity, 'expected_passwordless': True})

    def test_same_chat_reuses_grant_but_other_chat_cannot_access_connection(self):
        ssh = self.connect()
        watch = self.connect('request2', 'watch')
        self.assertEqual(len(self.prompts), 2)
        with self.assertRaisesRegex(entry.DebugError, '^CONNECTION_NOT_OWNED$'):
            self.call('disconnect', {'session': ssh}, OTHER)
        with self.assertRaisesRegex(entry.DebugError, '^CONNECTION_NOT_OWNED$'):
            self.call('connection_status', {'session': watch}, OTHER)
        self.assertFalse(self.worker.operations('close'))
        args = {'target': TARGET, 'mode': 'ssh', 'request_id': 'request1'}
        waiting = self.call('connect', args, OTHER)
        self.assertEqual(waiting['state'], 'waiting')
        self.assertFalse(waiting['dispatched'])
        self.assertEqual(len(self.prompts), 2)
        self.call('disconnect', {'session': ssh})
        other_ssh = self.call('connect', args, OTHER)
        self.assertEqual(other_ssh['state'], 'connected')
        self.assertEqual(len(self.prompts), 3)
        watch_args = {'target': TARGET, 'mode': 'watch', 'request_id': 'other-watch'}
        self.assertEqual(self.call('connect', watch_args, OTHER)['state'], 'waiting')
        self.call('disconnect', {'session': watch})
        self.assertEqual(self.call('connection_status', {'session': other_ssh['session']}, OTHER)['state'], 'connected')
        self.assertEqual(self.call('connect', watch_args, OTHER)['state'], 'connected')
        self.assertEqual(self.worker.operations('close'), [{'session': ssh}, {'session': watch}])

    def test_reject_mismatched_activation_bridge_and_injected_scope(self):
        self.activation.error = 'ACTIVATION_REQUIRED'
        with self.assertRaisesRegex(ActivationError, '^ACTIVATION_REQUIRED$'):
            self.connect()
        self.assertFalse(self.bridge.calls)
        self.activation.error = None
        self.bridge.error = 'BRIDGE_SIGNAL_MISMATCH'
        with self.assertRaisesRegex(ActivationError, '^BRIDGE_SIGNAL_MISMATCH$'):
            self.connect()
        self.assertFalse(self.worker.calls)
        self.assertFalse(self.prompts)
        self.bridge.error = None
        with self.assertRaisesRegex(entry.DebugError, '^INVALID_ARGUMENTS$'):
            self.connect(mode='control')
        with self.assertRaisesRegex(entry.DebugError, '^INVALID_ARGUMENTS$'):
            self.call('connect', {'target': TARGET, 'request_id': 'x', 'threadId': THREAD})
        with self.assertRaises(ApprovalError) as missing:
            self.engine.dispatch({'name': 'connect', 'arguments': {'target': TARGET, 'request_id': 'x'}}, self.approve)
        self.assertEqual(missing.exception.code, 'NO_THREAD_ID')
        self.assertFalse(self.worker.operations('connect'))

    def test_directory_read_does_not_approve_a_different_target(self):
        self.assertEqual(self.call('list_devices')['devices'][0]['name'], '测试设备')
        self.assertFalse(self.prompts)
        self.assertFalse(self.worker.operations('connect'))
        self.connect()
        self.assertEqual(len(self.prompts), 1)
        with self.assertRaises(ApprovalError) as denied:
            self.connect('other', target='987654321', approval=lambda _prompt: False)
        self.assertEqual(denied.exception.code, 'APPROVAL_DENIED')
        self.assertEqual(len(self.worker.operations('connect')), 1)

    def test_worker_setup_reuses_verified_activation_without_an_extra_refresh(self):
        with patch.object(self.activation, 'get', wraps=self.activation.get) as fetch:
            self.call('list_devices')
            self.assertEqual(fetch.call_count, 1)
            fetch.reset_mock()
            self.connect()
            self.assertEqual(fetch.call_count, 3)
        self.assertEqual(self.worker.operations('devices')[0]['expected_signal'], SIGNAL)
        self.assertEqual(self.worker.operations('connect')[0]['expected_signal'], SIGNAL)

    def test_failed_private_activation_save_preserves_cache_config_and_existing_grant(self):
        next_site = 'https://second.example.test/'
        next_url = next_site + 'api/activation'
        original_public = 'https://public.example.test/api/activation'
        next_public = 'https://public.second.example.test/api/activation'
        original_value = activation_fixture()
        now = original_value['issued_at'] + 1
        next_value = activation_fixture(now)
        next_value['website_url'] = next_site
        next_value['signal_url'] = 'wss://second.example.test/signal'
        next_value['updates']['full_url'] = next_site + 'update/full'
        next_value['updates']['lite_url'] = next_site + 'update/lite'

        def fetch(url, maximum, *, role):
            self.assertEqual(role, 'lan')
            values = {ACTIVATION_URL: original_value, next_url: next_value}
            return 200, 'application/json', encoded(values[url])

        # DPAPI is unavailable in the restricted test host. Only its boundary
        # is substituted here; PrivateConfig's real atomic save remains in use.
        def fixture_protection(data, decrypt=False):
            return data[8:][::-1] if decrypt else b'fixture:' + data[::-1]

        manager = ActivationManager(fetcher=fetch, clock=lambda: now)
        manager.activate(ACTIVATION_URL, original_public)
        self.engine.activation = manager
        original_config = {'lan_activation_url': ACTIVATION_URL, 'public_activation_url': original_public,
                           'node_path': str(self.engine.home / 'node.exe')}
        next_config = original_config | {'lan_activation_url': next_url, 'public_activation_url': next_public}
        next_args = {'lan_url': next_url, 'public_url': next_public}
        self.engine.config.update(original_config)
        with patch('remotedebug.state.dpapi', side_effect=fixture_protection):
            self.engine.config_store.save(original_config)
        session = self.connect()
        grant = self.engine.connections[session]['grant']
        self.bridge.error = 'BRIDGE_SIGNAL_MISMATCH'
        with patch('remotedebug.state.dpapi', side_effect=fixture_protection):
            with self.assertRaisesRegex(ActivationError, '^BRIDGE_SIGNAL_MISMATCH$'):
                self.call('activate', next_args)
            self.assertEqual(self.engine.config_store.load(), original_config)
        self.bridge.error = None
        self.assertEqual(manager.get(), original_value)
        self.assertEqual(self.engine.config, original_config)
        self.assertTrue(self.approvals.valid(grant))
        with patch('remotedebug.state.dpapi', side_effect=StateError('DPAPI_UNAVAILABLE')):
            with self.assertRaisesRegex(StateError, '^DPAPI_UNAVAILABLE$'):
                self.call('activate', next_args)
        self.assertEqual(manager.get(), original_value)
        self.assertEqual(self.engine.config, original_config)
        self.assertFalse(self.worker.operations('close'))
        self.assertTrue(self.approvals.valid(grant))
        self.assertEqual(self.call('connection_status', {'session': session})['state'], 'connected')
        with patch('remotedebug.state.dpapi', side_effect=fixture_protection):
            self.assertEqual(self.engine.config_store.load(), original_config)
            with patch.object(manager, 'adopt', side_effect=ActivationError('INVALID_ACTIVATION')):
                with self.assertRaisesRegex(ActivationError, '^INVALID_ACTIVATION$'):
                    self.call('activate', next_args)
                self.assertEqual(self.engine.config_store.load(), original_config)
                self.assertEqual(self.engine.config, original_config)
                self.assertTrue(self.approvals.valid(grant))
            result = self.call('activate', next_args)
            self.assertEqual(self.engine.config_store.load(), next_config)
        self.assertTrue(result['activated'])
        self.assertEqual(manager.get(), next_value)
        self.assertEqual(self.engine.config, next_config)
        self.assertFalse(self.approvals.valid(grant))
        self.assertEqual(self.worker.operations('close'), [{'session': session}])

    def test_activate_defaults_and_known_legacy_save_pair_without_network_from_health(self):
        value = activation_fixture()
        pair = {'lan_activation_url': DEFAULT_LAN_ACTIVATION_URL, 'public_activation_url': DEFAULT_PUBLIC_ACTIVATION_URL}
        for previous in ({}, {'activation_url': DEFAULT_PUBLIC_ACTIVATION_URL}):
            self.engine.config.clear()
            self.engine.config.update(previous)
            with patch('remotedebug.activation._fetch', return_value=(200, 'application/json', encoded(value))) as fetch, \
                    patch.object(self.engine.config_store, 'save') as save, patch.object(entry, 'run_login') as login:
                self.engine.activation = ActivationManager(fetcher=entry.AuthenticatedFetcher(self.engine.home),
                                                           config=previous, clock=lambda: value['issued_at'])
                health = self.call('health')
                self.assertFalse(health['activation']['activated'])
                self.assertFalse(health['window_opened'])
                fetch.assert_not_called()
                save.assert_not_called()
                self.assertTrue(self.call('activate')['activated'])
                fetch.assert_called_once_with(DEFAULT_LAN_ACTIVATION_URL, 4096)
                save.assert_called_once_with(pair)
                self.assertEqual(self.engine.config, pair)
                login.assert_not_called()

    def test_unresolved_custom_legacy_never_falls_back_to_single_url_or_owner_defaults(self):
        legacy = {'activation_url': ACTIVATION_URL}
        self.engine.config.update(legacy)
        with patch.object(entry, 'run_login') as login, \
                patch.object(self.engine.config_store, 'save') as save, \
                patch('remotedebug.activation._fetch') as fetch:
            self.engine.activation = ActivationManager(config=legacy)
            for name, args in (('connect', {'target': TARGET, 'request_id': 'x'}), ('activate', {}),
                               ('activate', {'url': ACTIVATION_URL})):
                with self.assertRaisesRegex(ActivationError, '^ACTIVATION_PAIR_REQUIRED$'):
                    self.call(name, args)
            self.assertTrue(self.engine.config == legacy)
            fetch.assert_not_called()
            save.assert_not_called()
            login.assert_not_called()
            self.assertFalse(self.worker.calls)

    def test_public_sso_required_does_not_launch_window_or_save_config(self):
        def fetch(url, maximum, *, role):
            if role == 'lan':
                raise ActivationError('ACTIVATION_UNREACHABLE')
            return 303, '', b''

        self.engine.activation = ActivationManager(fetcher=fetch)
        with patch.object(entry, 'run_login') as login, patch.object(self.engine.config_store, 'save') as save:
            with self.assertRaisesRegex(ActivationError, '^SSO_LOGIN_REQUIRED$') as result:
                self.call('activate')
            self.assertEqual(result.exception.route, 'public')
            self.assertEqual(result.exception.public_url, DEFAULT_PUBLIC_ACTIVATION_URL)
            login.assert_not_called()
            save.assert_not_called()
            self.assertEqual(self.engine.config, {})
            self.assertFalse(self.bridge.calls)
            self.assertFalse(self.worker.calls)

    def test_reactivation_route_change_preserves_same_binding_grants_and_idle_deadline(self):
        data = activation_fixture()
        lan_available = True

        def fetch(url, maximum, *, role):
            if role == 'lan' and not lan_available:
                raise ActivationError('ACTIVATION_UNREACHABLE')
            return 200, 'application/json', encoded(data)

        manager = ActivationManager(fetcher=fetch, clock=lambda: data['issued_at'])
        manager.activate()
        self.engine.activation = manager
        first, second = self.connect(), self.connect(thread=OTHER, target='987654321')
        first_grant = self.engine.connections[first]['grant']
        other_grant = self.engine.connections[second]['grant']
        self.source.advance(IDLE_SECONDS - 10)
        lan_available = False
        with patch.object(self.engine.config_store, 'save'):
            self.assertEqual(self.call('activate')['active_endpoint'], 'public')
        health = self.call('health')
        self.assertEqual(health['activation']['active_endpoint'], 'public')
        self.assertNotIn(DEFAULT_PUBLIC_ACTIVATION_URL, repr(health))
        self.assertNotIn('ice', health['activation'])
        self.assertTrue(self.approvals.valid(first_grant))
        self.assertTrue(self.approvals.valid(other_grant))
        self.assertEqual(self.connect(), first)
        self.assertEqual(len(self.prompts), 2)
        self.assertFalse(self.worker.operations('close'))
        self.source.advance(10)
        self.engine.sweep()
        self.assertFalse(self.approvals.valid(first_grant))
        self.assertFalse(self.approvals.valid(other_grant))
        self.assertEqual({row['session'] for row in self.worker.operations('close')}, {first, second})

    def test_two_engines_wait_for_the_same_device_and_mode_before_grant(self):
        first = self.connect()
        other = entry.Engine(Path(self.tmp.name), worker=FakeWorker(), activation=self.activation,
                             bridge=self.bridge, approvals=self.approvals)
        self.addCleanup(other.close)
        args = {'target': TARGET, 'request_id': 'wait'}
        request = {'name': 'connect', 'arguments': args, '_meta': {'threadId': OTHER}}
        self.assertEqual(other.dispatch(request, None)['state'], 'waiting')
        self.assertFalse(other.worker.operations('connect'))
        watch = self.connect('parallel-watch', mode='watch', thread=OTHER)
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaisesRegex(entry.DebugError, '^REQUEST_CANCELLED$'):
            other.dispatch(request, None, cancelled)
        self.call('disconnect', {'session': first})
        def expired(prompt):
            raise entry.ApprovalError('CHAT_APPROVAL_EXPIRED', 'expired while waiting')
        with self.assertRaises(entry.ApprovalError) as error:
            other.dispatch(request, expired)
        self.assertEqual(error.exception.code, 'CHAT_APPROVAL_EXPIRED')
        self.assertFalse(other.worker.operations('connect'))
        self.assertFalse(other.devices)
        self.assertEqual(other.dispatch(request, lambda prompt: True)['state'], 'connected')
        self.assertEqual(self.call('connection_status', {'session': watch}, OTHER)['state'], 'connected')

    def test_modes_share_a_compatibility_lock_with_the_legacy_device_lock(self):
        home = Path(self.tmp.name)
        directory = home / 'devices'
        directory.mkdir()
        path = directory / (hashlib.sha256(TARGET.encode()).hexdigest() + '.lock')
        with path.open('a+b', buffering=0) as legacy:
            # The old release takes this exact exclusive lock before dispatch.
            entry._lock_device_byte(legacy)
            for mode in ('ssh', 'watch'):
                args = {'target': TARGET, 'mode': mode, 'request_id': mode}
                self.assertEqual(self.call('connect', args)['state'], 'waiting')
            self.assertFalse(self.prompts)
            self.assertFalse(self.worker.operations('connect'))
        ssh = self.connect('ssh')
        watch = self.connect('watch', mode='watch', thread=OTHER)
        with path.open('a+b', buffering=0) as legacy:
            with self.assertRaises(OSError):
                entry._lock_device_byte(legacy)
            self.call('disconnect', {'session': ssh})
            with self.assertRaises(OSError):
                entry._lock_device_byte(legacy)
            self.call('disconnect', {'session': watch}, thread=OTHER)
            entry._lock_device_byte(legacy)

    def test_connect_idempotence_and_request_conflict(self):
        original = self.connect()
        self.assertEqual(self.connect(), original)
        self.assertEqual(len(self.worker.operations('connect')), 1)
        self.assertEqual(self.worker.operations('status'), [{'session': original}])
        with self.assertRaisesRegex(entry.DebugError, '^REQUEST_CONFLICT$'):
            self.connect(mode='watch')
        self.call('disconnect', {'session': original})
        with self.assertRaisesRegex(entry.DebugError, '^CONNECTION_CLOSED_USE_NEW_REQUEST$'):
            self.connect()
        self.assertEqual(len(self.worker.operations('connect')), 1)

    def test_scope_specific_operations_and_unknown_input_not_replayed(self):
        ssh = self.connect()
        watch = self.connect('view', 'watch')
        with self.assertRaisesRegex(entry.DebugError, '^SSH_CONNECTION_REQUIRED$'):
            self.call('send_ssh', {'session': watch, 'text': 'fixture', 'request_id': 'x'})
        with self.assertRaisesRegex(entry.DebugError, '^WATCH_CONNECTION_REQUIRED$'):
            self.call('capture_screen', {'session': ssh})
        with self.assertRaisesRegex(entry.DebugError, '^INVALID_ARGUMENTS$'):
            self.call('mouse_click', {'session': watch})
        self.worker.write_error = 'BROWSER_OPERATION_UNKNOWN'
        with self.assertRaisesRegex(runtime.RuntimeErrorCode, '^BROWSER_OPERATION_UNKNOWN$'):
            self.call('send_ssh', {'session': ssh, 'text': '命令\r', 'request_id': 'once'})
        self.assertEqual(self.worker.operations('write'), [{'session': ssh, 'text': '命令\r', 'request_id': 'once'}])

    def test_ssh_input_validates_actual_utf8_size_before_dispatch(self):
        session = self.connect()
        text = ('测试🙂"\\' * 36) + '\r'
        args = {'session': session, 'text': text, 'request_id': 'quoted'}
        self.call('send_ssh', args)
        for invalid, code in (('测' * 11000, 'INPUT_TOO_LARGE'), ('\ud800', 'INVALID_INPUT_UTF8')):
            with self.assertRaisesRegex(entry.DebugError, code):
                self.call('send_ssh', {**args, 'text': invalid})
        self.assertEqual(self.worker.operations('write'), [args])

    def test_inactivity_closes_only_expired_owned_connections(self):
        first = self.connect(mode='watch')
        alive = self.connect(thread=OTHER, target='987654321')
        self.source.advance(IDLE_SECONDS - 1)
        self.source.message(OTHER)
        self.engine.sweep()
        self.source.advance(1)
        self.engine.sweep()
        self.assertEqual(self.worker.operations('close'), [{'session': first}])
        self.assertEqual(self.call('disconnect', {'session': first})['watch_leave'], 'unverified')
        with self.assertRaisesRegex(entry.DebugError, '^CONNECTION_APPROVAL_REQUIRED$'):
            self.call('connection_status', {'session': first})
        self.assertEqual(self.call('connection_status', {'session': alive}, OTHER)['state'], 'connected')
        self.source.invalid.add(OTHER)
        self.engine.sweep()
        self.assertEqual(self.worker.operations('close'), [{'session': first}, {'session': alive}])
        self.assertFalse(self.worker.closed)

    def test_ssh_desktop_respects_mode_owner_and_arguments(self):
        session=self.connect()
        self.call('capture_ssh_screen',{'session':session})
        point={'session':session,'frame_id':'a'*32,'x':3,'y':1,'request_id':'click-1'}
        self.call('click_ssh_screen',point)
        self.assertEqual(len(self.worker.operations('ssh_screenshot')),1)
        self.assertEqual(len(self.worker.operations('ssh_click')),1)
        with self.assertRaises(Exception): self.call('click_ssh_screen',point,thread=OTHER)
        with self.assertRaisesRegex(entry.DebugError,'INVALID_ARGUMENTS'): self.call('click_ssh_screen',{**point,'x':True})
        self.call('disconnect',{'session':session})
        watch=self.connect(request='watch-2',mode='watch')
        with self.assertRaisesRegex(entry.DebugError,'SSH_CONNECTION_REQUIRED'): self.call('capture_ssh_screen',{'session':watch})
        with self.assertRaisesRegex(entry.DebugError,'SSH_CONNECTION_REQUIRED'): self.call('click_ssh_screen',{**point,'session':watch})

    def test_watch_close_receipt_does_not_claim_remote_restore_or_allow_other_policy(self):
        session = self.connect(mode='watch')
        with self.assertRaisesRegex(entry.DebugError, '^INVALID_ARGUMENTS$'):
            self.call('disconnect', {'session': session, 'after_session':'lock'})
        self.assertFalse(self.worker.operations('close'))
        self.worker.watch_leave = 'sent_unconfirmed'
        result = self.call('disconnect', {'session': session})
        self.assertEqual(result, {'session':session,'state':'closed','watch_leave':'sent_unconfirmed'})
        self.assertEqual(self.call('disconnect', {'session': session}), result)
        self.assertEqual(self.worker.operations('close'), [{'session':session}])
        second = self.connect('second', mode='watch')
        self.worker.close_error = 'BROWSER_OPERATION_UNKNOWN'
        result = self.call('disconnect', {'session': second})
        self.assertEqual(result, {'session':second,'state':'closed','watch_leave':'unverified','worker_stopped':True})
        self.assertEqual(self.call('disconnect', {'session': second}), result)
        self.assertTrue(self.worker.closed)

    def test_binding_watchdog_stops_dispatch_and_preserves_first_reason(self):
        session = self.connect()
        self.bridge.error = 'BRIDGE_UNAVAILABLE'
        with patch.object(self.engine.stopped, 'wait', side_effect=[False, True]):
            self.engine._binding_monitor()
        self.bridge.error = None
        with self.assertRaisesRegex(entry.DebugError, '^CONNECTION_APPROVAL_REQUIRED$') as caught:
            self.call('read_ssh', {'session': session})
        self.assertEqual(caught.exception.close_reason, 'BINDING_CHECK_UNAVAILABLE')
        self.assertEqual(self.worker.operations('read'), [])
        self.assertEqual(self.worker.operations('close'), [{'session': session}])
        self.worker.on_failure()
        for _ in range(2):
            result = self.call('disconnect', {'session': session})
            self.assertEqual(result['close_reason'], 'BINDING_CHECK_UNAVAILABLE')
            self.assertEqual(result['state'], 'closed')

    def test_activity_loss_is_distinct_from_normal_revocation(self):
        for index, sweep in enumerate((True, False)):
            session = self.connect('source-' + str(index))
            self.source.invalid.add(THREAD)
            if sweep:
                self.engine.sweep()
            with self.assertRaisesRegex(entry.DebugError, '^CONNECTION_APPROVAL_REQUIRED$') as caught:
                self.call('connection_status', {'session': session})
            self.assertEqual(caught.exception.close_reason, 'ACTIVITY_CHECK_FAILED')
            self.source.invalid.clear()
            with self.assertRaisesRegex(entry.DebugError, '^CONNECTION_NOT_OWNED$'):
                self.call('disconnect', {'session': session}, thread=OTHER)
            self.assertEqual(self.call('disconnect', {'session': session})['close_reason'], 'ACTIVITY_CHECK_FAILED')
        self.assertEqual(self.worker.operations('status'), [])

    def test_activity_close_reason_accepts_only_fixed_categories(self):
        for index, reason in enumerate((activity.ActivityFailure.SCAN_TIMEOUT, 'PRIVATE_TEXT', ['ACTIVITY_DB_BUSY'])):
            session = self.connect('diagnostic-' + str(index))
            failure = ActivityError('private fixture path', reason=reason)
            with patch.object(self.approvals._threads[THREAD].reader, 'poll', side_effect=failure):
                with self.assertRaises(entry.DebugError) as caught:
                    self.call('connection_status', {'session': session})
            expected = 'ACTIVITY_SCAN_TIMEOUT' if index == 0 else 'ACTIVITY_CHECK_FAILED'
            self.assertEqual(caught.exception.close_reason, expected)
            self.assertEqual(str(caught.exception), 'CONNECTION_APPROVAL_REQUIRED')
            self.assertEqual(self.call('disconnect', {'session': session})['close_reason'], expected)

    def test_observed_ssh_failure_survives_later_shutdown_and_untrusted_receipts(self):
        session = self.connect()
        with patch.object(self.worker, 'call', return_value={'state': 'failed', 'error': 'QUEUE_FULL'}):
            self.call('read_ssh', {'session': session})
        self.bridge.error = 'BRIDGE_UNAVAILABLE'
        with patch.object(self.engine.stopped, 'wait', side_effect=[False, True]):
            self.engine._binding_monitor()
        self.bridge.error = None
        self.assertEqual(self.call('disconnect', {'session': session})['close_reason'], 'QUEUE_FULL')
        for reason in ('PEER_DISCONNECTED', 'SENSITIVE_RAW_DATA', ['QUEUE_FULL']):
            session = self.connect('receipt-' + str(len(self.prompts)))
            with patch.object(self.worker, 'call', return_value={'state': 'closed', 'close_reason': reason}):
                receipt = self.call('disconnect', {'session': session})
            self.assertEqual(receipt.get('close_reason'), 'PEER_DISCONNECTED' if reason == 'PEER_DISCONNECTED' else None)

    def test_identity_change_and_worker_failure_revoke_live_grants(self):
        session = self.connect()
        self.bridge.identity = 'fixture-other-controller'
        with self.assertRaisesRegex(entry.DebugError, '^CONNECTION_APPROVAL_REQUIRED$'):
            self.call('connection_status', {'session': session})
        self.assertEqual(self.worker.operations('close'), [{'session': session}])
        fresh = self.connect('fresh')
        self.worker.on_failure()
        with self.assertRaisesRegex(entry.DebugError, '^CONNECTION_APPROVAL_REQUIRED$'):
            self.call('connection_status', {'session': fresh})
        self.connect('fresh2')
        self.assertEqual(len(self.prompts), 3)

    def test_cancelled_after_approval_and_late_worker_result(self):
        cancelled = threading.Event()

        def approve_then_cancel(prompt):
            cancelled.set()
            return True

        with self.assertRaisesRegex(entry.DebugError, '^REQUEST_CANCELLED$'):
            self.connect(cancelled=cancelled, approval=approve_then_cancel)
        self.assertFalse(self.worker.operations('connect'))
        cancelled.clear()

        def late_connect(session):
            grant = self.engine.connections[session]['grant']
            self.approvals.revoke(grant)
            self.engine.sweep()  # Close queued while connect hasn't returned yet.
            cancelled.set()

        self.worker.connect_hook = late_connect
        with self.assertRaisesRegex(entry.DebugError, '^CONNECTION_APPROVAL_REQUIRED$'):
            self.connect(cancelled=cancelled)
        session = self.worker.operations('connect')[0]['session']
        self.assertEqual(self.worker.operations('close'), [{'session': session}, {'session': session}])
        self.assertEqual(len(self.prompts), 1)


class LocalCheckTests(unittest.TestCase):
    def test_activity_budget_error_reports_only_a_fixed_reason(self):
        with patch('remotedebug.local_session.verify_host',
                   side_effect=activity.ActivityScanTimeout('private path')):
            result = entry.local_check()
        self.assertEqual(result['local_session_check'], 'NO_ACTIVITY_SOURCE')
        self.assertEqual(result['activity_check'], 'scan_budget_exceeded')
        self.assertNotIn('private path', str(result))

    def test_local_check_never_opens_engine_or_claims_chat_tools(self):
        for problem, expected in [(None, 'verified'), (RuntimeError('NO_THREAD_ID'), 'NO_THREAD_ID'),
                                  (ActivityError('private path'), 'NO_ACTIVITY_SOURCE')]:
            with self.subTest(expected=expected), patch.object(sys, 'argv', ['main.py', '--local-check']), \
                    patch('remotedebug.local_session.verify_host', return_value=(THREAD, 123), side_effect=problem), \
                    patch('remotedebug.local_session.emit') as emit, patch.object(entry, 'Engine') as engine:
                entry.main()
                engine.assert_not_called()
                emit.assert_called_once_with({'plugin': 'lhomedesk-debug', 'version': entry.VERSION,
                                              'local_connect_declared': True, 'chat_mcp_visibility': 'unverified',
                                              'local_session_check': expected})

    def test_local_devices_verifies_host_and_only_lists_identifiers(self):
        with patch.object(sys, 'argv', ['main.py', '--local-devices']), \
                patch('remotedebug.local_session.verify_host') as verify, \
                patch('remotedebug.local_session.process_alive', return_value=True), \
                patch('remotedebug.local_session.emit') as emit, patch.object(entry, 'Engine') as factory:
            verify.side_effect = RuntimeError('LOCAL_HOST_UNVERIFIED')
            with self.assertRaisesRegex(RuntimeError, 'LOCAL_HOST_UNVERIFIED'):
                entry.main()
            factory.assert_not_called()
            verify.side_effect = None
            verify.return_value = (THREAD, 123)
            engine = factory.return_value
            engine.stopped = threading.Event()
            engine.close.side_effect = engine.stopped.set
            engine.dispatch.side_effect = [{}, {'devices': [
                {'target': TARGET, 'name': '测试机', 'private': 'omit', 'active': True}]}]
            entry.main()
            self.assertEqual([c.args[0] for c in engine.dispatch.call_args_list],
                             [{'name': 'health'}, {'name': 'list_devices'}])
            self.assertTrue(all(c.kwargs == {'local_thread': THREAD} for c in engine.dispatch.call_args_list))
            emit.assert_called_once_with({'devices': [{'target': TARGET, 'name': '测试机', 'active': True}]})
            engine.close.assert_called_once_with()

    def test_local_devices_rejects_session_and_override_flags(self):
        for args in (['--local-session', TARGET, '--request-id', 'one'], ['--local-check'], ['--login'],
                     ['--stdio'], ['--health'], ['--home', 'elsewhere'], ['--upload-file', 'a']):
            with patch.object(sys, 'argv', ['main.py', '--local-devices', *args]), \
                    self.assertRaisesRegex(entry.DebugError, 'INVALID_ARGUMENTS'):
                entry.main()

    def test_local_check_rejects_device_and_login_flags(self):
        for args in (['--local-session', TARGET, '--request-id', 'one'], ['--login'], ['--stdio']):
            with patch.object(sys, 'argv', ['main.py', '--local-check', *args]), \
                    self.assertRaisesRegex(entry.DebugError, 'INVALID_ARGUMENTS'):
                entry.main()


class LoginCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='debug-login-cli-')
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.saves = []

    def invoke(self, config, flags, *, login_error=None):
        argv = [str(PLUGIN / 'main.py'), '--home', str(self.home), '--login', *flags]
        store = SimpleNamespace(load=lambda: config.copy(), save=self.saves.append)
        self.output = io.BytesIO()
        with patch.object(entry.sys, 'argv', argv), patch.object(entry.sys, 'stdout', SimpleNamespace(buffer=self.output)), \
                patch.object(entry, 'PrivateConfig', return_value=store), \
                patch.object(entry, 'run_login', return_value={'authenticated': True}, side_effect=login_error) as run:
            self.run = run
            entry.main()

    def test_login_selects_only_public_endpoint_and_preserves_pair_or_legacy_config(self):
        custom = {'lan_activation_url': ACTIVATION_URL, 'public_activation_url': 'https://custom.example.test/api/activation'}
        for config, flags, expected in (({}, [], DEFAULT_PUBLIC_ACTIVATION_URL),
                (custom, [], custom['public_activation_url']),
                ({'activation_url': DEFAULT_LAN_ACTIVATION_URL}, [], DEFAULT_PUBLIC_ACTIVATION_URL),
                (custom, ['--activation-url', DEFAULT_PUBLIC_ACTIVATION_URL], DEFAULT_PUBLIC_ACTIVATION_URL),
                ({'activation_url': ACTIVATION_URL}, ['--public-url', custom['public_activation_url']], custom['public_activation_url'])):
            self.invoke(config, flags)
            self.run.assert_called_once_with(self.home, expected, config)
            self.assertEqual(json.loads(self.output.getvalue()), {'authenticated': True})
        self.assertEqual(self.saves, [])

    def test_explicit_pair_login_persists_pair_only_after_success(self):
        config = {'activation_url': ACTIVATION_URL, 'node_path': str(self.home / 'node.exe')}
        lan, public = 'https://lan.example.test/api/activation', 'https://public.example.test/api/activation'
        flags = ['--lan-url', lan, '--public-url', public]
        expected = {'lan_activation_url': lan, 'public_activation_url': public, 'node_path': config['node_path']}
        with self.assertRaisesRegex(ActivationError, '^SSO_LOGIN_CANCELLED$'):
            self.invoke(config, flags, login_error=ActivationError('SSO_LOGIN_CANCELLED'))
        self.assertEqual(self.saves, [])
        self.invoke(config, flags)
        self.run.assert_called_once_with(self.home, public, expected)
        self.assertEqual(self.saves, [expected])

    def test_login_rejects_lan_origin_or_unresolved_pair_without_opening_helper(self):
        custom = {'lan_activation_url': ACTIVATION_URL, 'public_activation_url': 'https://custom.example.test/api/activation'}
        for config, flags, code in (({'activation_url': ACTIVATION_URL}, [], 'ACTIVATION_PAIR_REQUIRED'),
                ({}, ['--lan-url', DEFAULT_LAN_ACTIVATION_URL], 'ACTIVATION_PAIR_REQUIRED'),
                (custom, ['--activation-url', 'https://ACTIVATION.EXAMPLE.TEST:443/api/activation'], 'INVALID_PUBLIC_ACTIVATION_URL')):
            with self.assertRaisesRegex((ActivationError, entry.DebugError), '^' + code + '$'):
                self.invoke(config, flags)
            self.run.assert_not_called()
        self.assertEqual(self.saves, [])


class QueueInput:
    def __init__(self):
        self.lines = queue.Queue()

    def readline(self, limit):
        return self.lines.get(timeout=5)


class QueueOutput:
    def __init__(self):
        self.lines = queue.Queue()

    def write(self, raw):
        self.lines.put(raw)

    def flush(self):
        pass


class ChatEngine:
    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.approvals = []

    def dispatch(self, params, approve, cancelled):
        if params.get('name') == 'connect':
            self.entered.set()
            self.release.wait(4)
            granted = approve is not None
            if cancelled.is_set():
                return {'cancelled': True}
            self.approvals.append(granted)
            return {'granted': granted}
        return {'alive': True}

    def close(self):
        pass


class StdioTests(unittest.TestCase):
    def setUp(self):
        self.engine = ChatEngine()
        self.input, self.output = QueueInput(), QueueOutput()
        self.stdin = patch.object(entry.sys, 'stdin', SimpleNamespace(buffer=self.input))
        self.stdout = patch.object(entry.sys, 'stdout', SimpleNamespace(buffer=self.output))
        self.stdin.start()
        self.stdout.start()
        self.stdio = entry.Stdio(self.engine)
        self.thread = threading.Thread(target=self.stdio.run, daemon=True)
        self.thread.start()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        try:
            self.input.lines.put(b'')
            self.thread.join(5)
        finally:
            self.stdout.stop()
            self.stdin.stop()
        self.assertFalse(self.thread.is_alive())

    def send(self, payload):
        self.input.lines.put((json.dumps(payload, ensure_ascii=False) + '\n').encode('utf-8'))

    def recv(self):
        return json.loads(self.output.lines.get(timeout=5))

    def req(self, ident, method, params=None):
        self.send({'jsonrpc': '2.0', 'id': ident, 'method': method, 'params': params or {}})

    def initialize(self, capabilities=None):
        if capabilities is None:
            capabilities = {'elicitation': {'form': {}}}
        self.req(1, 'initialize', {'capabilities': capabilities})
        self.assertEqual(self.recv()['id'], 1)

    def start_check(self, ident):
        self.req(ident, 'tools/call', {'name': 'connect'})
        self.assertTrue(self.engine.entered.wait(3))

    def result(self, expected_id):
        response = self.recv()
        self.assertEqual(response['id'], expected_id)
        return json.loads(response['result']['content'][0]['text'])

    def test_no_elicitation_or_client_approval_on_either_protocol(self):
        for i, protocol in enumerate(('2025-06-18', '2025-11-25')):
            self.req(1, 'initialize', {'protocolVersion': protocol, 'capabilities': {'elicitation': {}}})
            self.assertEqual(self.recv()['result']['protocolVersion'], protocol)
            self.engine.release.set()
            self.send({'id': 'old', 'result': {'action': 'accept', 'content': {'allow_connection': True}}})
            self.req(2+i, 'tools/call', {'name': 'connect'})
            self.assertFalse(self.result(2+i)['granted'])

    def test_cancel_while_checking_chat(self):
        self.initialize()
        self.start_check(2)
        self.send({'jsonrpc': '2.0', 'method': 'notifications/cancelled', 'params': {'requestId': 2}})
        self.req(3, 'ping')
        self.assertEqual(self.recv()['id'], 3)
        self.engine.release.set()
        self.assertTrue(self.result(2)['cancelled'])

    def test_health_reports_negotiated_form_capability_without_requesting_approval(self):
        for methods, supported in (({}, True), ({'form': {}}, True), ({'url': {}}, False), ({'form': None}, False)):
            self.initialize({'elicitation': methods})
            with patch.object(self.engine, 'dispatch', return_value={'connection_context': {}}):
                self.req(2, 'tools/call', {'name': 'health', 'arguments': {'check_connection_context': True}})
                self.assertIs(self.result(2)['connection_context']['form_elicitation'], supported)
        self.assertFalse(self.engine.approvals)

    def test_no_form_capability_still_requires_verified_chat(self):
        self.initialize({})
        self.engine.release.set()
        self.req(2, 'tools/call', {'name': 'connect'})
        self.assertFalse(self.result(2)['granted'])

    def test_sso_required_returns_route_and_manual_entry_without_automatic_login(self):
        self.initialize()
        error = ActivationError('SSO_LOGIN_REQUIRED')
        error.route = 'public'
        error.public_url = 'https://custom.example.test/api/activation'
        self.engine.home = Path('D:/fixture-home')
        with patch.object(self.engine, 'dispatch', side_effect=error), patch.object(entry, 'run_login') as login:
            self.req(2, 'tools/call', {'name': 'activate'})
            response = self.recv()['result']
            login.assert_not_called()
        self.assertTrue(response['isError'])
        self.assertEqual(response['content'][0]['text'], 'SSO_LOGIN_REQUIRED')
        details = json.loads(response['content'][1]['text'])
        self.assertEqual(details['activation_route'], 'public')
        self.assertFalse(details['window_opened'])
        self.assertEqual(details['manual_login'], [sys.executable, '-B', str(PLUGIN / 'main.py'), '--home',
                                                  str(self.engine.home), '--login', '--activation-url', error.public_url])

    def test_busy_queue_returns_error_without_killing_stdio(self):
        self.initialize()
        self.start_check(2)
        for ident in range(10, 42):
            self.req(ident, 'tools/call', {'name': 'health'})
        self.req(42, 'tools/call', {'name': 'health'})
        busy = self.recv()
        self.assertEqual(busy['id'], 42)
        self.assertEqual(busy['error']['message'], 'REQUEST_BUSY')
        self.req(43, 'ping')
        self.assertEqual(self.recv()['id'], 43)
        self.engine.release.set()
        self.assertFalse(self.result(2)['granted'])
        for ident in range(10, 42):
            self.assertTrue(self.result(ident)['alive'])


class ActualStdioTests(unittest.TestCase):
    def test_actual_entry_binary_stdout_under_non_utf8_codepage(self):
        with tempfile.TemporaryDirectory(prefix='debug-stdio-') as home:
            env = dict(os.environ, LHOMEDESK_DEBUG_HOME=home, PYTHONIOENCODING='cp1252', PYTHONDONTWRITEBYTECODE='1')
            process = subprocess.Popen([sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', home, '--stdio'],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            outputs = queue.Queue()

            def read():
                try:
                    for line in process.stdout:
                        outputs.put(line)
                finally:
                    outputs.put(None)

            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            try:
                requests = [
                    {'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'clientInfo': {'name': '中文客户端'}}},
                    {'id': 4, 'method': 'resources/list'},
                    {'id': 5, 'method': 'resources/templates/list'},
                    {'id': 2, 'method': 'tools/list'},
                    {'id': 3, 'method': 'tools/call', 'params': {'name': 'health'}},
                    {'id': '中文编号', 'method': 'ping'},
                ]
                for request in requests:
                    request['jsonrpc'] = '2.0'
                    process.stdin.write((json.dumps(request, ensure_ascii=False) + '\n').encode('utf-8'))
                    process.stdin.flush()
                    try:
                        raw = outputs.get(timeout=20)
                    except queue.Empty:
                        self.fail(f'Stdio response timed out for request {request["id"]}, child status {process.poll()}')
                    self.assertIsNotNone(raw, f'Stdio ended before request {request["id"]} received a reply')
                    reply = json.loads(raw)
                    self.assertEqual(reply['id'], request['id'])
                    if request['id'] == 1:
                        self.assertEqual(reply['result']['serverInfo']['name'], 'lhomedesk-debug')
                        self.assertEqual(reply['result']['protocolVersion'], '2025-06-18')
                    if request['id'] == 4:
                        self.assertEqual(reply['result'], {'resources': []})
                    if request['id'] == 5:
                        self.assertEqual(reply['result'], {'resourceTemplates': []})
                    if request['id'] == 2:
                        self.assertIn('connect', [item['name'] for item in reply['result']['tools']])
                    if request['id'] == 3:
                        health = json.loads(reply['result']['content'][0]['text'])
                        self.assertFalse(health['activation']['activated'])
                        self.assertFalse(health['window_opened'])
                process.stdin.close()
                self.assertEqual(process.wait(timeout=8), 0)
                self.assertEqual(process.stderr.read(), b'')
                self.assertEqual(list(Path(home).iterdir()), [])
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
                for stream in (process.stdin, process.stdout, process.stderr):
                    stream.close()


class FakeProcess:
    def __init__(self, respond=False, eof_on_terminate=True):
        self.stdout = QueueInput()
        self.stdin = SimpleNamespace(write=self.write, flush=lambda: None)
        self.messages = []
        self.respond = respond
        self.eof_on_terminate = eof_on_terminate
        self.code = None
        self.terminated = 0

    def write(self, raw):
        message = json.loads(raw)
        self.messages.append(message)
        if self.respond:
            self.stdout.lines.put((json.dumps({'id': message['id'], 'ok': True, 'result': {'echo': message['args']}},
                                              ensure_ascii=False) + '\n').encode('utf-8'))

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated += 1
        self.code = 1
        if self.eof_on_terminate:
            self.stdout.lines.put(b'')

    def kill(self):
        self.terminate()

    def wait(self, timeout):
        return self.code


class FakeJob:
    def __init__(self, process):
        self.process = process
        self.handle = 1
        self.closed = False

    def close(self):
        self.closed = True
        self.handle = None


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='debug-worker-')
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)

    def test_worker_environment_disables_inspector_and_tls_overrides_without_mutating_parent(self):
        injected = {
            'NODE_OPTIONS': '--trace-warnings', 'NODE_PATH': 'fixture-node-path',
            'NODE_TLS_REJECT_UNAUTHORIZED': '0', 'NODE_EXTRA_CA_CERTS': 'fixture-ca.pem',
            'DEBUG': 'pw:*', 'PWDEBUG': 'inspector', 'npm_config_pwdebug': '1',
            'LHOME_DEBUG_TEST_ORIGIN': 'https://fixture.example.test',
        }
        process = FakeProcess(respond=True)
        worker = runtime.BrowserWorker(self.home, {'node_path': 'fixture-node'})
        original_parent = dict(os.environ)
        with fixture_env(injected), \
                patch.object(runtime, 'prepare_playwright', return_value=self.home), \
                patch.object(runtime, 'locate_browser', return_value='fixture-browser'), \
                patch.object(runtime.subprocess, 'Popen', return_value=process) as spawn, \
                patch.object(runtime, 'ProcessJob', side_effect=FakeJob):
            parent = dict(os.environ)
            try:
                worker.start()
                env = {key.upper(): value for key, value in spawn.call_args.kwargs['env'].items()}
                self.assertEqual(env['PWDEBUG'], '0')
                self.assertEqual(env['NPM_CONFIG_PWDEBUG'], '1')
                for key in ('NODE_OPTIONS', 'NODE_PATH', 'NODE_TLS_REJECT_UNAUTHORIZED',
                            'NODE_EXTRA_CA_CERTS', 'DEBUG', 'LHOME_DEBUG_TEST_ORIGIN'):
                    self.assertNotIn(key, env)
                self.assertEqual(dict(os.environ), parent)
                if os.name == 'nt':
                    self.assertEqual(spawn.call_args.kwargs['creationflags'], subprocess.CREATE_NO_WINDOW)
            finally:
                worker._retire(process)
        self.assertEqual(dict(os.environ), original_parent)

    def test_timeout_retires_only_owned_process_and_old_eof_cannot_retire_restart(self):
        first, second = FakeProcess(eof_on_terminate=False), FakeProcess(respond=True)
        unrelated = FakeProcess()
        jobs = []

        def job(process):
            value = FakeJob(process)
            jobs.append(value)
            return value

        worker = runtime.BrowserWorker(self.home, {'node_path': 'fixture-node'})
        failed = []
        worker.on_failure = lambda: failed.append(True)
        retired = []
        late_eof = threading.Event()
        real_retire = worker._retire

        def monitor_retirement(process):
            real_retire(process)
            retired.append(process)
            if retired.count(first) == 2:
                late_eof.set()

        worker._retire = monitor_retirement
        with patch.object(runtime, 'prepare_playwright', return_value=self.home), \
                patch.object(runtime, 'locate_browser', return_value='fixture-browser'), \
                patch.object(runtime.subprocess, 'Popen', side_effect=[first, second]) as spawn, \
                patch.object(runtime, 'ProcessJob', side_effect=job):
            try:
                with self.assertRaisesRegex(runtime.RuntimeErrorCode, '^BROWSER_OPERATION_UNKNOWN$'):
                    worker.call('write', {'text': '未知结果'}, timeout=.03)
                self.assertEqual(first.terminated, 1)
                self.assertTrue(jobs[0].closed)
                self.assertEqual(failed, [True])
                self.assertEqual(len(first.messages), 1)
                self.assertEqual(worker.call('read', {'text': '中文'}, timeout=1), {'echo': {'text': '中文'}})
                self.assertEqual(worker.generation, 2)
                first.stdout.lines.put(b'')  # old reader EOF arrives after restart
                self.assertTrue(late_eof.wait(1))
                self.assertIs(worker.process, second)
                self.assertFalse(jobs[1].closed)
                self.assertEqual(second.terminated, 0)
                self.assertEqual(unrelated.terminated, 0)
                self.assertEqual(failed, [True])
                self.assertEqual(spawn.call_count, 2)
                if os.name == 'nt':
                    self.assertEqual(spawn.call_args.kwargs['creationflags'], subprocess.CREATE_NO_WINDOW)
            finally:
                worker._retire(second)

    def test_dependency_archive_digest_and_extracted_tree_tamper(self):
        package = self.home / 'dist'
        vendor = package / 'vendor'
        vendor.mkdir(parents=True)
        archive = vendor / 'playwright-core.tgz'
        body = b'fixture-package'
        with tarfile.open(archive, 'w:gz') as stream:
            member = tarfile.TarInfo('package/index.js')
            member.size = len(body)
            stream.addfile(member, io.BytesIO(body))
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        manifest = vendor / 'playwright.json'
        manifest.write_text(json.dumps({'sha256': digest}), encoding='utf-8')
        with patch.object(runtime, 'ROOT', package):
            sandbox_home = self.home / 'runtime'
            extracted = runtime.prepare_playwright(sandbox_home)
            self.assertEqual((extracted / 'index.js').read_bytes(), body)
            self.assertEqual(runtime.prepare_playwright(sandbox_home), extracted)
            (extracted / 'index.js').write_bytes(b'tampered')
            with self.assertRaisesRegex(runtime.RuntimeErrorCode, '^DEPENDENCY_RUNTIME_CHANGED$'):
                runtime.prepare_playwright(sandbox_home)
            archive.write_bytes(b'changed')
            with self.assertRaisesRegex(runtime.RuntimeErrorCode, '^DEPENDENCY_DIGEST_MISMATCH$'):
                runtime.prepare_playwright(sandbox_home)


if __name__ == '__main__':
    unittest.main()
