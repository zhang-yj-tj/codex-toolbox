"""Password window regression tests without real credentials or a desktop launch."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import hashlib
import io
import os
import sys
import tempfile
import threading
import time
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / 'plugins/plugin-importer'
spec = spec_from_file_location('importer_login_ui_test', PACKAGE / 'main.py')
importer = module_from_spec(spec)
spec.loader.exec_module(importer)
SECRET = 'synthetic-password-for-login-window-test'


class FakeRoot:
    def __init__(self, scenario):
        self.scenario = scenario
        self.variables = []
        self.buttons = {}
        self.callbacks = {}
        self.bindings = {}
        self.destroyed = False
        self.mapped = False
        self.counter = 0

    def title(self, value):
        self.caption = value

    def geometry(self, value):
        pass

    def minsize(self, *args):
        pass

    def protocol(self, name, callback):
        self.bindings[name] = callback

    def bind(self, name, callback):
        self.bindings[name] = callback

    def after(self, delay, callback):
        self.counter += 1
        self.callbacks[self.counter] = (time.monotonic() + delay / 1000, callback)
        return self.counter

    def after_cancel(self, identifier):
        self.callbacks.pop(identifier, None)

    def destroy(self):
        self.destroyed = True
        self.callbacks.clear()

    @property
    def secret(self):
        return self.variables[0]

    @property
    def status(self):
        return self.variables[1].get()

    def mainloop(self):
        self.mapped = True
        self.scenario(self)

    def pump_until(self, condition):
        deadline = time.monotonic() + 3
        while not condition():
            if time.monotonic() >= deadline:
                raise AssertionError('Fake mainloop did not reach the expected status')
            for key, (due, callback) in list(self.callbacks.items()):
                if due <= time.monotonic() and key in self.callbacks:
                    del self.callbacks[key]
                    callback()
            time.sleep(.002)


class FakeStringVar:
    def __init__(self, master, value=''):
        self.root = master
        self.value = value
        master.variables.append(self)

    def get(self):
        self.assert_main_thread()
        return self.value

    def set(self, value):
        self.assert_main_thread()
        self.value = value

    @staticmethod
    def assert_main_thread():
        if threading.current_thread() is not threading.main_thread():
            raise AssertionError('Worker accessed the Tk password field')


class FakeWidget:
    def __init__(self, parent, **kwargs):
        self.root = parent if isinstance(parent, FakeRoot) else parent.root
        self.disabled = False
        self.command = kwargs.get('command')
        self.kwargs = kwargs
        if self.command:
            self.root.buttons[kwargs['text']] = self
        if kwargs.get('show'):
            self.root.entry = self

    def pack(self, **kwargs):
        pass

    def grid(self, **kwargs):
        pass

    def columnconfigure(self, *args, **kwargs):
        pass

    def state(self, flags):
        FakeStringVar.assert_main_thread()
        self.disabled = flags == ['disabled']


FAKE_TK = SimpleNamespace(StringVar=FakeStringVar, ttk=SimpleNamespace(
    Frame=FakeWidget, Entry=FakeWidget, Label=FakeWidget, Button=FakeWidget))


class SyntheticStore:
    def __init__(self, directory, previous=None):
        self.path = Path(directory) / 'credential.dpapi'
        self.previous = previous
        self.saved = []

    def load(self):
        return self.previous

    def save(self, value, *, commit):
        if threading.current_thread() is threading.main_thread():
            raise AssertionError('UI thread blocked on credential save')
        temporary = self.path.with_suffix('.tmp')
        temporary.write_bytes(hashlib.sha256(value.encode()).digest())
        try:
            commit(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)
        self.saved.append(value)


class ImporterLoginUITests(unittest.TestCase):
    def run_window(self, store, verify, scenario, on_state=None):
        root = FakeRoot(scenario)
        with patch.dict(sys.modules, {'tkinter': FAKE_TK}):
            result = importer.setup(store, verify=verify, root_factory=lambda: root, on_state=on_state)
        self.assertTrue(root.destroyed)
        self.assertEqual(root.secret.get(), '')
        return result

    def test_wrong_password_keeps_masked_window_open_then_correct_password_saves_once(self):
        entered = threading.Event()
        release = threading.Event()
        calls = []
        states = []

        def verify(value):
            self.assertIsNot(threading.current_thread(), threading.main_thread())
            calls.append(value)
            if value == SECRET + '-bad':
                entered.set()
                self.assertTrue(release.wait(2))
                raise importer.AuthenticationFailed(value)

        def scenario(root):
            root.pump_until(lambda: bool(states))
            self.assertTrue(root.mapped)
            self.assertEqual(root.entry.kwargs['show'], '*')
            root.secret.set(SECRET + '-bad')
            root.buttons['确认'].command()
            self.assertTrue(entered.wait(2))
            self.assertTrue(root.buttons['确认'].disabled)
            self.assertTrue(root.entry.disabled)
            self.assertIn('正在验证', root.status)
            self.assertFalse(root.destroyed)
            root.bindings['<Return>']()  # Second confirmation while verification is running.
            release.set()
            root.pump_until(lambda: '密码验证失败' in root.status)
            self.assertFalse(root.destroyed)
            self.assertEqual(root.secret.get(), '')
            self.assertFalse(root.entry.disabled)
            root.secret.set(SECRET)
            root.buttons['确认'].command()
            root.pump_until(lambda: root.destroyed)

        with tempfile.TemporaryDirectory() as directory:
            store = SyntheticStore(directory)
            result = self.run_window(store, verify, scenario, states.append)
            self.assertEqual(calls, [SECRET + '-bad', SECRET])
            self.assertEqual(store.saved, [SECRET])
            self.assertTrue(result['configured'])
            self.assertFalse(result['reused'])
            self.assertEqual(states[-2]['error_code'], 'AUTHENTICATION_REJECTED')
            self.assertEqual(states[-1], {'state': 'completed', 'configured': True})
            self.assertNotIn(SECRET, repr(result) + repr(states))

    def test_network_and_save_failure_leave_entered_value_for_retry_without_exposing_errors(self):
        states = []
        calls = []

        def verify(value):
            calls.append(value)
            if len(calls) == 1:
                raise ValueError('raw synthetic network error ' + value)

        with tempfile.TemporaryDirectory() as directory:
            store = SyntheticStore(directory)
            original_save = store.save
            save_calls = []

            def save(value, *, commit):
                save_calls.append(value)
                if len(save_calls) == 1:
                    raise OSError('raw synthetic DPAPI error ' + value)
                original_save(value, commit=commit)

            def scenario(root):
                root.secret.set(SECRET)
                root.buttons['确认'].command()
                root.pump_until(lambda: '无法验证账号' in root.status)
                self.assertEqual(root.secret.get(), SECRET)
                self.assertFalse(root.entry.disabled)
                root.buttons['确认'].command()
                root.pump_until(lambda: '加密保存失败' in root.status)
                self.assertEqual(root.secret.get(), SECRET)
                self.assertFalse(root.buttons['确认'].disabled)
                root.buttons['确认'].command()
                root.pump_until(lambda: root.destroyed)

            with patch.object(store, 'save', side_effect=save):
                result = self.run_window(store, verify, scenario, states.append)
            self.assertTrue(result['configured'])
            self.assertEqual(store.saved, [SECRET])
            self.assertEqual(calls, [SECRET] * 3)
            self.assertEqual([state.get('error_code') for state in states[1:-1]], [
                'AUTHENTICATION_CHECK_UNAVAILABLE', 'CREDENTIAL_SAVE_FAILED'])
            self.assertNotIn(SECRET, repr(states) + repr(result))

    def test_closing_while_verifying_returns_immediately_and_prevents_late_save(self):
        entered = threading.Event()
        release = threading.Event()
        done = threading.Event()

        class TrackedAttempt(importer.PasswordAttempt):
            def _run(self, password):
                try:
                    super()._run(password)
                finally:
                    done.set()

        def verify(value):
            if value == 'previous-synthetic':
                raise importer.AuthenticationFailed('old password')
            entered.set()
            release.wait(3)

        def scenario(root):
            root.secret.set(SECRET)
            root.buttons['确认'].command()
            self.assertTrue(entered.wait(2))
            root.bindings['WM_DELETE_WINDOW']()
            self.assertTrue(root.destroyed)
            self.assertFalse(done.is_set())
            self.assertEqual(root.secret.get(), '')

        with tempfile.TemporaryDirectory() as directory:
            store = SyntheticStore(directory, previous='previous-synthetic')
            old_data = b'synthetic-old-encrypted-data'
            store.path.write_bytes(old_data)
            try:
                with patch.object(importer, 'PasswordAttempt', TrackedAttempt), self.assertRaises(importer.CredentialSetupCancelled):
                    self.run_window(store, verify, scenario)
            finally:
                release.set()
            self.assertTrue(done.wait(2))
            self.assertEqual(store.saved, [])
            self.assertEqual(store.path.read_bytes(), old_data)

    def test_cancel_during_encryption_before_atomic_commit_preserves_previous_file(self):
        entered = threading.Event()
        release = threading.Event()
        done = threading.Event()

        class TrackedAttempt(importer.PasswordAttempt):
            def _run(self, password):
                try:
                    super()._run(password)
                finally:
                    done.set()

        def protect(value):
            entered.set()
            release.wait(3)
            return b'synthetic-encrypted-payload'

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'credential.dpapi'
            path.write_bytes(b'CTB1synthetic-old-data')
            attempt = TrackedAttempt(importer.Store(path), lambda password: None)
            with patch.object(importer, 'protect', side_effect=protect):
                try:
                    self.assertTrue(attempt.begin(SECRET))
                    self.assertTrue(entered.wait(2))
                    self.assertTrue(attempt.cancel())
                finally:
                    release.set()
                self.assertTrue(done.wait(2))
            self.assertEqual(path.read_bytes(), b'CTB1synthetic-old-data')
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_close_during_already_started_atomic_commit_waits_for_actual_result(self):
        entered = threading.Event()
        release = threading.Event()
        original_replace = os.replace

        def replace(source, destination):
            entered.set()
            release.wait(3)
            original_replace(source, destination)

        def scenario(root):
            root.secret.set(SECRET)
            root.buttons['确认'].command()
            self.assertTrue(entered.wait(2))
            root.buttons['取消'].command()
            self.assertFalse(root.destroyed)
            self.assertIn('完成加密写入', root.status)
            release.set()
            root.pump_until(lambda: root.destroyed)

        with tempfile.TemporaryDirectory() as directory:
            store = SyntheticStore(directory)
            try:
                with patch.object(importer.os, 'replace', side_effect=replace):
                    result = self.run_window(store, lambda password: None, scenario)
            finally:
                release.set()
            self.assertTrue(result['configured'])
            self.assertEqual(store.saved, [SECRET])

    def test_reused_or_network_unavailable_never_constructs_window(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SyntheticStore(directory, previous=SECRET)

            def unexpected_window():
                self.fail('A saved credential must be verified before asking for input')

            self.assertTrue(importer.setup(store, verify=lambda value: None, root_factory=unexpected_window)['reused'])
            with self.assertRaises(importer.CredentialSetupError) as caught:
                importer.setup(store, verify=lambda value: (_ for _ in ()).throw(ValueError(value)), root_factory=unexpected_window)
            self.assertEqual(caught.exception.code, 'AUTHENTICATION_CHECK_UNAVAILABLE')
            self.assertNotIn(SECRET, str(caught.exception))
            self.assertFalse(store.saved)

    def test_noninteractive_missing_credential_never_uses_raw_tk_even_with_terminal(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(importer.sys, 'stdin', io.StringIO()) as stdin:
            with patch.object(stdin, 'isatty', return_value=True), self.assertRaises(importer.InteractionRequired):
                importer.setup(SyntheticStore(directory))

    def test_background_adapter_reports_only_validated_interaction_and_fixed_result_fields(self):
        spec = spec_from_file_location('importer_background_ui_test', PACKAGE / 'background_ui.py')
        background = module_from_spec(spec)
        spec.loader.exec_module(background)
        interaction = 'a' * 32
        records = []
        root_factory = object()

        def validate(path, identity):
            self.assertEqual(path.name, interaction + '.json')
            self.assertEqual(identity, interaction)
            return path

        def write(path, identity, state, error_code=None, configured=False):
            records.append(dict(interaction_id=identity, state=state, error_code=error_code, configured=configured))

        def simulate_setup(store, *, root_factory, on_state):
            self.assertIs(root_factory, fake_host.BackgroundTk)
            on_state({'state': 'shown', 'configured': False})
            on_state({'state': 'shown', 'configured': False, 'error_code': 'AUTHENTICATION_REJECTED'})
            on_state({'state': 'cancelled', 'configured': False})
            raise importer.CredentialSetupCancelled()

        fake_host = SimpleNamespace(BackgroundTk=root_factory)
        fake_launcher = SimpleNamespace(validate_ui_result=validate, write_ui_result=write)
        with tempfile.TemporaryDirectory() as directory:
            cowork = Path(directory) / 'cowork-package'
            (cowork / 'cowork').mkdir(parents=True)
            (cowork / 'plugin.json').write_text('{"name":"windows-cowork"}', encoding='utf-8')
            (cowork / 'cowork/tk_host.py').touch()
            receipt = Path(directory) / (interaction + '.json')
            argv = ['--cowork-root', str(cowork), '--credential-file', str(Path(directory) / 'isolated.dpapi'),
                    '--interaction-result', str(receipt), '--interaction-id', interaction]
            with patch.dict(sys.modules, {'main': importer, 'interaction_launcher': fake_launcher,
                                          'cowork': SimpleNamespace(), 'cowork.tk_host': fake_host}), \
                    patch.object(importer, 'setup', side_effect=simulate_setup), patch.object(sys, 'path', sys.path.copy()):
                self.assertEqual(background.main(argv), 1)
        self.assertEqual([value['state'] for value in records], ['shown', 'shown', 'cancelled'])
        self.assertEqual(records[1]['error_code'], 'AUTHENTICATION_REJECTED')
        self.assertFalse(records[-1]['configured'])
        self.assertNotIn(SECRET, repr(records))


if __name__ == '__main__':
    unittest.main()
