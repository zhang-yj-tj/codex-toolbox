"""Private inventory and local SSH login interaction using synthetic data."""
from contextlib import contextmanager
from pathlib import Path
import copy
import importlib.util
import io
import json
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

PLUGIN = Path(__file__).resolve().parents[1] / 'plugins/owner-ops'
sys.path.insert(0, str(PLUGIN))
from ownerops import setup_ui
from ownerops.operations import Ops
from ownerops.state import atomic, digest, DPAPIUnavailable, Store

spec = importlib.util.spec_from_file_location('owner_login_entry', PLUGIN / 'main.py')
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)


class MemoryStore:
    def __init__(self, values=None):
        self.values = copy.deepcopy(values or {})
        self.loads = []
        self.saves = []

    def load(self, ref):
        self.loads.append(ref)
        return copy.deepcopy(self.values.get(ref))

    def save(self, ref, value):
        self.saves.append(ref)
        self.values[ref] = copy.deepcopy(value)


class OwnerLoginTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.inventory = {'schema_version': 1, 'devices': {
            'first': {'host': '192.0.2.1', 'credential_ref': 'first-ssh', 'username': 'fixture'},
            'second': {'host': '192.0.2.2', 'credential_ref': 'second-ssh', 'username': 'fixture'}},
            'gateway': {'device': 'first'}, 'policy': {}}
        atomic(self.home / 'inventory.json', self.inventory)
        self.old = {'username': 'test-original', 'password': 'synthetic-original'}
        self.new = {'username': 'fixture', 'password': 'synthetic-new'}
        self.store = MemoryStore({'first-ssh': self.old})

    def test_initial_status_reuses_saved_target_and_selects_only_one_missing(self):
        with patch.object(setup_ui.runtime, 'status', return_value={'prepared': True}), patch.object(setup_ui, 'Store', return_value=self.store):
            specific = setup_ui.login_status(self.home, 'first')
            self.assertEqual(specific['state'], 'ready')
            self.assertFalse(specific['window_requested'])
            self.assertEqual(self.store.loads, ['first-ssh'])
            self.assertNotIn('synthetic-original', str(specific))
            self.store.loads.clear()
            first_install = setup_ui.login_status(self.home)
            self.assertEqual(first_install['suggested_device'], 'second')
            self.assertTrue(first_install['window_requested'])
            self.assertEqual(self.store.loads, ['first-ssh', 'second-ssh'])

    def test_missing_inventory_or_runtime_never_opens_window_or_creates_credentials(self):
        with patch.object(setup_ui.runtime, 'status', return_value={'prepared': False}), patch.object(setup_ui, 'Store', return_value=self.store):
            result = setup_ui.login_status(self.home, 'second')
            self.assertEqual(result['state'], 'runtime_required')
            self.assertFalse(result['window_requested'])
        missing = self.home / 'absent'
        result = setup_ui.login_status(missing)
        self.assertEqual(result['state'], 'private_inventory_required')
        self.assertFalse(missing.exists())
        self.assertEqual(self.store.saves, [])

    @contextmanager
    def valid_ssh(self, inventory, store, device):
        self.assertEqual(device, 'first')
        self.assertEqual(inventory['devices'][device]['host'], '192.0.2.1')
        self.assertEqual(store.load('first-ssh'), self.new)
        yield object()

    def test_verified_account_only_saves_selected_credential_and_reads_back(self):
        with patch.object(setup_ui.transport, 'ssh', self.valid_ssh):
            result = setup_ui.CredentialAttempt().run(self.home, self.inventory, self.store, 'first', self.new, self.old)
        self.assertEqual(result, 'completed')
        self.assertEqual(self.store.saves, ['first-ssh'])
        self.assertEqual(self.store.values['first-ssh'], self.new)
        self.assertNotIn('second-ssh', self.store.values)
        self.assertGreaterEqual(self.store.loads.count('first-ssh'), 2)

    def test_failed_or_untrusted_authentication_retains_existing_credentials(self):
        for diagnostic, code in [('AUTHENTICATION_FAILED: saved credential retained', 'AUTHENTICATION_REJECTED'),
                                 ('HOST_IDENTITY_CHANGED: untrusted', 'AUTHENTICATION_CHECK_UNAVAILABLE'),
                                 ('SSH_UNAVAILABLE_OR_UNTRUSTED: network', 'AUTHENTICATION_CHECK_UNAVAILABLE')]:
            with self.subTest(diagnostic=diagnostic), patch.object(setup_ui.transport, 'ssh', side_effect=ValueError(diagnostic)):
                result = setup_ui.CredentialAttempt().run(self.home, self.inventory, self.store, 'first', self.new, self.old)
                self.assertEqual(result, code)
                self.assertEqual(self.store.values['first-ssh'], self.old)
        self.assertEqual(self.store.saves, [])

    def test_cancel_while_verifying_retains_previous_credential(self):
        attempt = setup_ui.CredentialAttempt()
        started = threading.Event()
        release = threading.Event()

        @contextmanager
        def slow_ssh(*_):
            started.set()
            release.wait(3)
            yield object()

        results = []
        with patch.object(setup_ui.transport, 'ssh', slow_ssh):
            worker = threading.Thread(target=lambda: results.append(attempt.run(self.home, self.inventory, self.store, 'first', self.new, self.old)))
            worker.start()
            try:
                self.assertTrue(started.wait(2))
                self.assertTrue(attempt.cancel())
            finally:
                release.set()
                worker.join(3)
        self.assertEqual(results, ['CANCELLED'])
        self.assertEqual(self.store.values['first-ssh'], self.old)
        self.assertEqual(self.store.saves, [])

    def test_cancel_after_commit_began_reports_actual_verified_save(self):
        attempt = setup_ui.CredentialAttempt()
        started = threading.Event()
        release = threading.Event()
        original_save = self.store.save

        def slow_save(ref, value):
            started.set()
            release.wait(3)
            original_save(ref, value)

        results = []
        with patch.object(setup_ui.transport, 'ssh', self.valid_ssh), patch.object(self.store, 'save', side_effect=slow_save):
            worker = threading.Thread(target=lambda: results.append(attempt.run(self.home, self.inventory, self.store, 'first', self.new, self.old)))
            worker.start()
            try:
                self.assertTrue(started.wait(2))
                self.assertFalse(attempt.cancel())
            finally:
                release.set()
                worker.join(3)
        self.assertEqual(results, ['completed'])
        self.assertEqual(self.store.values['first-ssh'], self.new)

    def test_failed_dpapi_and_concurrent_change_do_not_overwrite(self):
        with patch.object(setup_ui.transport, 'ssh', self.valid_ssh), patch.object(self.store, 'save', side_effect=DPAPIUnavailable('protect', 13)):
            self.assertEqual(setup_ui.CredentialAttempt().run(self.home, self.inventory, self.store, 'first', self.new, self.old), 'DPAPI_UNAVAILABLE')
        self.assertEqual(self.store.values['first-ssh'], self.old)
        self.store.values['first-ssh'] = {'username': 'test-different', 'password': 'synthetic-different'}
        with patch.object(setup_ui.transport, 'ssh', self.valid_ssh):
            self.assertEqual(setup_ui.CredentialAttempt().run(self.home, self.inventory, self.store, 'first', self.new, self.old), 'CREDENTIAL_LOAD_FAILED')
        self.assertEqual(self.store.saves, [])
        self.assertEqual(self.store.values['first-ssh']['username'], 'test-different')

    def test_dpapi_unavailable_is_not_a_login_prompt(self):
        with patch.object(setup_ui.runtime, 'status', return_value={'prepared': True}), patch.object(setup_ui, 'Store', return_value=self.store), \
                patch.object(self.store, 'load', side_effect=DPAPIUnavailable('unprotect', 13)):
            with self.assertRaises(DPAPIUnavailable):
                setup_ui.login_status(self.home, 'first')

    def test_prepared_missing_credential_requests_login_without_claiming_or_replaying(self):
        engine = Ops(self.home)
        plan = engine.journal.prepare({'kind': 'command', 'device': 'second', 'profile_hash': digest(self.inventory)})
        args = {key: plan[key] for key in ('operation_id', 'plan_hash')}
        with patch.object(Store, 'load', return_value=None), patch.object(entry, 'login_request', return_value={'state': 'window_opened', 'window_opened': True}) as launch, \
                patch.object(setup_ui.transport, 'ssh', side_effect=AssertionError('No mutation or connection')):
            result = entry.dispatch(self.home, 'apply_plan', args)
            launch.assert_called_once_with(self.home, 'second')
            self.assertFalse(result['operation_performed'])
            self.assertEqual(engine.journal.get(plan['operation_id'])['state'], 'prepared')
            engine.journal.claim(plan['operation_id'], plan['plan_hash'])
            engine.journal.finish(plan['operation_id'], 'unknown', {'diagnostic': 'fixture'})
            result = entry.dispatch(self.home, 'apply_plan', args)
            self.assertEqual(result['state'], 'unknown')
            engine.journal.finish(plan['operation_id'], 'completed', {'verified': True})
            result = entry.dispatch(self.home, 'apply_plan', args)
            self.assertEqual(result['state'], 'completed')
            launch.assert_called_once()

    def test_fallback_only_targets_the_real_missing_ssh_device(self):
        with patch.object(setup_ui.transport, 'ssh', side_effect=ValueError('CREDENTIAL_REQUIRED: use masked setup for second')), \
                patch.object(entry, 'login_request', return_value={'state': 'window_opened'}) as launch:
            self.assertEqual(entry.dispatch(self.home, 'inspect_device', {'device': 'second'})['state'], 'window_opened')
            launch.assert_called_once_with(self.home, 'second')

        with patch.object(setup_ui.transport, 'Router', side_effect=ValueError('Router login payload missing; use masked setup/import from the existing deployed account')), \
                patch.object(entry, 'login_request') as launch:
            with self.assertRaisesRegex(ValueError, 'Router login payload missing'):
                entry.dispatch(self.home, 'router_read', {'family': 'dnat'})
            launch.assert_not_called()

    def test_explicit_reauthentication_does_not_remove_existing_credentials(self):
        launch = Mock(return_value={'state': 'window_opened', 'window_opened': True})
        launcher = SimpleNamespace(launch=launch)
        spec = SimpleNamespace(loader=Mock())
        with patch.object(setup_ui.runtime, 'status', return_value={'prepared': True}), patch.object(setup_ui, 'Store', return_value=self.store), \
                patch.object(importlib.util, 'spec_from_file_location', return_value=spec), patch.object(importlib.util, 'module_from_spec', return_value=launcher):
            ordinary = entry.login_request(self.home, 'first')
            self.assertEqual(ordinary['state'], 'ready')
            self.assertFalse(ordinary['live_authenticated'])
            launch.assert_not_called()
            result = entry.login_request(self.home, 'first', 'stable-request', reauthenticate=True)
            self.assertEqual(result['state'], 'window_opened')
            self.assertTrue(result['existing_credential_retained'])
            self.assertTrue(result['reauthentication_requested'])
            launch.assert_called_once_with(purpose='login', home=self.home, device='first', request_id='stable-request')
            with self.assertRaisesRegex(ValueError, 'selected private SSH device'):
                entry.login_request(self.home, reauthenticate=True)
            with self.assertRaisesRegex(ValueError, 'configured SSH device ID'):
                entry.login_request(self.home, 'unlisted', reauthenticate=True)
            launch.assert_called_once()
        self.assertEqual(self.store.values['first-ssh'], self.old)
        self.assertEqual(self.store.saves, [])

    def test_busy_login_receipt_does_not_recommend_manual_retry(self):
        observed = {'state': 'unknown', 'error_code': 'COMMIT_OUTCOME_UNKNOWN', 'window_opened': True, 'updated': 123.5}
        launch = Mock(return_value={'state': 'unknown', 'error_code': 'INTERACTION_STATE_BUSY',
                                    'window_opened': False, 'window_requested': True,
                                    'automatic_retry': False, 'last_observed': observed})
        launcher = SimpleNamespace(launch=launch)
        spec = SimpleNamespace(loader=Mock())
        with patch.object(setup_ui.runtime, 'status', return_value={'prepared': True}), patch.object(setup_ui, 'Store', return_value=self.store), \
                patch.object(importlib.util, 'spec_from_file_location', return_value=spec), patch.object(importlib.util, 'module_from_spec', return_value=launcher):
            result = entry.login_request(self.home, 'first', 'stable-request', reauthenticate=True)
        self.assertEqual(result['state'], 'unknown')
        self.assertEqual(result['last_observed'], observed)
        self.assertFalse(result['window_opened'])
        self.assertFalse(result['automatic_retry'])
        self.assertNotIn('manual_entry', result)
        self.assertNotIn('manual_args', result)
        self.assertEqual(self.store.values['first-ssh'], self.old)
        self.assertEqual(self.store.saves, [])

    def test_known_auth_rejection_opens_exact_device_window_but_network_and_host_failures_do_not(self):
        error = ValueError('AUTHENTICATION_FAILED: saved credential retained; explicitly reauthenticate first')
        with patch.object(setup_ui.transport, 'ssh', side_effect=error), \
                patch.object(entry, 'login_request', return_value={'state': 'window_opened'}) as launch:
            result = entry.dispatch(self.home, 'inspect_device', {'device': 'first'})
            launch.assert_called_once_with(self.home, 'first', reauthenticate=True)
            self.assertFalse(result['operation_performed'])
        for error in (ValueError('SSH_UNAVAILABLE_OR_UNTRUSTED: inspect network'),
                      ValueError('HOST_IDENTITY_CHANGED: no trust record or credential was modified'),
                      DPAPIUnavailable('unprotect', 13)):
            with self.subTest(error=type(error)), patch.object(setup_ui.transport, 'ssh', side_effect=error), patch.object(entry, 'login_request') as launch:
                with self.assertRaises(ValueError):
                    entry.dispatch(self.home, 'inspect_device', {'device': 'first'})
                launch.assert_not_called()

    def test_known_auth_rejection_after_write_claim_leaves_unknown_without_opening_again(self):
        engine = Ops(self.home)
        plan = engine.journal.prepare({'kind': 'command', 'device': 'first', 'profile_hash': digest(self.inventory)})
        args = {key: plan[key] for key in ('operation_id', 'plan_hash')}
        error = ValueError('AUTHENTICATION_FAILED: saved credential retained; explicitly reauthenticate first')
        with patch.object(Store, 'load', return_value=self.old), patch.object(setup_ui.transport, 'ssh', side_effect=error) as ssh, \
                patch.object(entry, 'login_request') as launch:
            with self.assertRaisesRegex(ValueError, 'AUTHENTICATION_FAILED'):
                entry.dispatch(self.home, 'apply_plan', args)
            self.assertEqual(engine.journal.get(plan['operation_id'])['state'], 'unknown')
            result = entry.dispatch(self.home, 'apply_plan', args)
            self.assertEqual(result['state'], 'unknown')
            ssh.assert_called_once()
            launch.assert_not_called()

    def test_cli_and_mcp_schema_expose_explicit_reauthentication(self):
        args = ['main.py', '--home', str(self.home), 'login', '--device', 'first', '--request-id', 'stable', '--reauthenticate']
        with patch.object(sys, 'argv', args), patch.object(sys, 'stdout', io.StringIO()) as output, \
                patch.object(entry, 'login_request', return_value={'state': 'window_opened'}) as request:
            self.assertEqual(entry.main(), 0)
            request.assert_called_once_with(self.home, 'first', 'stable', reauthenticate=True)
            self.assertEqual(json.loads(output.getvalue())['result']['state'], 'window_opened')
        schema = next(tool['inputSchema'] for tool in entry.tools() if tool['name'] == 'login')
        self.assertEqual(schema['properties']['reauthenticate'], {'type': 'boolean'})

    def test_receipt_is_bound_to_reserved_home_and_device_and_uses_fixed_fields(self):
        spec = importlib.util.spec_from_file_location('owner_login_receipt_test', PLUGIN / 'interaction_launcher.py')
        launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launcher)
        private = self.home / 'owner-ops' / 'interactions'
        private.mkdir(parents=True)
        ident = 'b' * 32
        now = time.time()
        row = {'target': str(self.home), 'device': 'first', 'scope': launcher._scope(self.home, 'first'),
               'created': now, 'updated': now, 'state': 'starting', 'phase': 'launching', 'window_opened': False,
               'worker_pid': 0, 'worker_start': 0, 'error_code': '', 'ticket_outcome': 'created', 'check_state_access': False}
        atomic(private / 'state.json', {'records': {ident: row}, 'requests': {}})
        path = private / (ident + '.json')
        with self.assertRaises(ValueError):
            setup_ui.InteractionResult(path, ident, self.home, 'second')
        result = setup_ui.InteractionResult(path, ident, self.home, 'first')
        result.write('shown')
        result.write('shown', 'DPAPI_UNAVAILABLE')
        self.assertEqual(json.loads(path.read_text()), {'interaction_id': ident, 'state': 'shown',
                         'configured': False, 'error_code': 'DPAPI_UNAVAILABLE'})
        result.write('completed')
        result.write('cancelled')
        self.assertEqual(json.loads(path.read_text()), {'interaction_id': ident, 'state': 'completed', 'configured': True})


class OwnerWidgetTests(unittest.TestCase):
    def test_single_root_masked_input_and_main_thread_queue(self):
        self.exercise_login_window(commit_unknown=False)

    def test_first_install_unknown_commit_cannot_switch_device_or_retry(self):
        self.exercise_login_window(commit_unknown=True)

    def exercise_login_window(self, commit_unknown):
        import tkinter as tk
        from tkinter import ttk
        main_thread = threading.get_ident()
        widgets = {}
        fields = []
        combos = []
        variables = []
        fixture = self

        def gui_thread():
            self.assertEqual(threading.get_ident(), main_thread)

        class Variable:
            def __init__(self, value=None):
                gui_thread()
                self.value = value or ''
                variables.append(self)

            def get(self):
                gui_thread()
                return self.value

            def set(self, value):
                gui_thread()
                self.value = value

        class Widget:
            def __init__(self, *_, **options):
                gui_thread()
                self.options = options
                if 'command' in options:
                    widgets[options['text']] = self
                if 'show' in options:
                    fields.append(self)
                if 'values' in options:
                    combos.append(self)

            def pack(self, **_):
                gui_thread()

            def grid(self, **_):
                gui_thread()

            def bind(self, event, callback):
                gui_thread()
                self.bound = callback

            def configure(self, **options):
                gui_thread()
                self.options.update(options)

        class Receipt:
            def __init__(self):
                self.history = []

            def write(self, state, code=None):
                gui_thread()
                if self.history and self.history[-1][0] == 'completed':
                    return
                self.history.append((state, code))

        receipt = Receipt()
        calls = []

        @contextmanager
        def ssh(inventory, store, device):
            calls.append(device)
            fixture.assertEqual(store.load('target-ssh'), {'username': 'fixture', 'password': 'synthetic-input'})
            yield object()

        class Root:
            def __init__(self):
                self.callbacks = []
                self.closed = False
                self._host = SimpleNamespace(shown=False)

            def title(self, *_):
                gui_thread()

            def geometry(self, *_):
                gui_thread()

            def protocol(self, *_):
                gui_thread()

            def after(self, _, fn):
                gui_thread()
                self.callbacks.append(fn)
                return fn

            def after_cancel(self, fn):
                gui_thread()
                if fn in self.callbacks:
                    self.callbacks.remove(fn)

            def destroy(self):
                gui_thread()
                self.closed = True

            def mainloop(self):
                self._host.shown = True
                submit = widgets['验证并保存']
                close = widgets['关闭']
                clicked = False
                deadline = time.monotonic() + 5
                while not self.closed and time.monotonic() < deadline:
                    fn = self.callbacks.pop(0)
                    fn()
                    if not clicked and submit.options['state'] == 'normal':
                        fixture.assertEqual(calls, [], 'Opening UI must not authenticate automatically')
                        fixture.assertEqual(fields[2].options['show'], '●')
                        fields[0].options['textvariable'].set('fixture')
                        fields[2].options['textvariable'].set('synthetic-input')
                        submit.options['command']()
                        submit.options['command']()
                        clicked = True
                    elif clicked and close.options['text'] == '完成':
                        close.options['command']()
                    elif clicked and commit_unknown and ('shown', 'COMMIT_OUTCOME_UNKNOWN') in receipt.history:
                        fixture.assertEqual(submit.options['state'], 'disabled')
                        fixture.assertEqual(combos[0].options['state'], 'disabled')
                        # Even a stale selection event must not reset an
                        # unknown commit or re-enable credential submission.
                        combos[0].options['textvariable'].set('other')
                        combos[0].bound()
                        fixture.assertEqual(submit.options['state'], 'disabled')
                        fixture.assertEqual(combos[0].options['state'], 'disabled')
                        submit.options['command']()
                        close.options['command']()
                    time.sleep(.02)
                fixture.assertTrue(self.closed)

        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            atomic(home / 'inventory.json', {'schema_version': 1, 'devices': {
                'target': {'host': '192.0.2.3', 'credential_ref': 'target-ssh'},
                'other': {'host': '192.0.2.4', 'credential_ref': 'other-ssh'}}})

            class FixtureStore(MemoryStore):
                def load(self, ref):
                    if commit_unknown and self.saves and ref == 'target-ssh':
                        raise OSError('Synthetic post-save readback failure')
                    return super().load(ref)

            store = FixtureStore()
            with patch.object(setup_ui, 'Store', return_value=store), patch.object(setup_ui, 'load_verified_runtime'), \
                    patch.object(setup_ui.transport, 'ssh', ssh), patch.object(tk, 'StringVar', Variable), \
                    patch.object(tk, 'Tk', side_effect=AssertionError('No raw Tk')), patch.object(tk, 'Toplevel', side_effect=AssertionError('No second window')), \
                    patch.multiple(ttk, Frame=Widget, Label=Widget, Combobox=Widget, Entry=Widget, Button=Widget):
                setup_ui.credential_window(None, home, root_factory=Root, device=None if commit_unknown else 'target', interaction_result=receipt)
        self.assertEqual(calls, ['target'])
        self.assertEqual(store.saves, ['target-ssh'])
        if commit_unknown:
            self.assertEqual(receipt.history, [('shown', None), ('shown', 'COMMIT_OUTCOME_UNKNOWN'), ('failed', 'COMMIT_OUTCOME_UNKNOWN')])
        else:
            self.assertEqual(receipt.history, [('shown', None), ('completed', None)])
        self.assertNotIn('synthetic-input', str(receipt.history))


if __name__ == '__main__':
    unittest.main()
