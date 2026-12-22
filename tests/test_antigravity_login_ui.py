"""First-login interaction using an isolated fake CLI and main-thread widgets."""
from pathlib import Path
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

PLUGIN = Path(__file__).resolve().parents[1] / 'plugins/antigravity-bridge'
sys.path.insert(0, str(PLUGIN))
from bridge.cli import Runner
from bridge.engine import Engine
from bridge.login import InteractionResult, attempt_login, probe_account
import interaction_launcher

spec = importlib.util.spec_from_file_location('agy_login_entry', PLUGIN / 'main.py')
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)


def reserve_result(root, ident):
    result_root = root / 'antigravity-bridge' / 'interactions'
    result_root.mkdir(parents=True, exist_ok=True)
    target = root / 'state'
    now = time.time()
    row = {'target': str(target), 'scope': interaction_launcher._scope(target), 'created': now, 'updated': now,
           'state': 'starting', 'phase': 'launching', 'window_opened': False, 'worker_pid': 0,
           'worker_start': 0, 'error_code': '', 'ticket_outcome': 'created', 'check_state_access': False, 'device': None}
    (result_root / 'state.json').write_text(json.dumps({'records': {ident: row}, 'requests': {}}), encoding='utf-8')
    return result_root / (ident + '.json')


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.status = self.root / 'signed-in'
        self.calls = self.root / 'calls'
        self.mode = self.root / 'mode'
        script = self.root / 'fake-cli.py'
        script.write_text('''from pathlib import Path
import os, sys, time, subprocess
root = Path(sys.argv[1]); args = sys.argv[2:]
with (root/'calls').open('a') as stream:
    stream.write(' '.join(args) + '\\n')
if args == ['login', '--status']:
    if (root/'mode').exists() and (root/'mode').read_text() == 'unknown':
        print('Unavailable'); raise SystemExit(4)
    if (root/'signed-in').exists():
        print('Signed in example@example.invalid'); raise SystemExit(0)
    print('Not signed in'); raise SystemExit(1)
if args != ['login']:
    raise SystemExit(99)
mode = (root/'mode').read_text()
if mode == 'success':
    (root/'signed-in').touch()
    raise SystemExit(0)
if mode == 'no-readback':
    raise SystemExit(0)
if mode == 'lost-result':
    (root/'signed-in').touch()
    raise SystemExit(3)
if mode == 'hang':
    child = "from pathlib import Path; import time; time.sleep(.7); Path(%r).touch()" % str(root/'child-survived')
    subprocess.Popen([sys.executable, '-c', child], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    (root/'login-started').touch()
    time.sleep(30)
''', encoding='utf-8')
        self.runner = Runner([sys.executable, str(script), str(self.root)])

    def calls_so_far(self):
        return self.calls.read_text().splitlines() if self.calls.is_file() else []

    def test_existing_official_account_uses_only_status_read(self):
        self.status.touch()
        account = attempt_login(self.runner, lambda: False)
        self.assertTrue(account['signed_in'])
        self.assertTrue(account['reused'])
        self.assertEqual(self.calls_so_far(), ['login --status'])
        self.assertNotIn('example', str(account))

    def test_missing_and_unknown_do_not_report_signed_out_or_success(self):
        self.mode.write_text('unknown')
        self.assertEqual(probe_account(self.runner)['state'], 'unknown')
        self.runner.command = []
        self.assertEqual(probe_account(self.runner)['state'], 'cli_unavailable')
        self.assertIsNone(probe_account(self.runner)['signed_in'])

    def test_setup_waits_for_known_status_but_explicit_login_can_show_status(self):
        self.mode.write_text('unknown')
        engine = Engine(self.root / 'state', runner=self.runner)
        launcher = SimpleNamespace(launch=Mock(return_value={'state': 'window_opened', 'window_opened': True}))
        fake_spec = SimpleNamespace(loader=SimpleNamespace(exec_module=lambda module: None))
        args = {'request_id': 'setup-status', 'shared_dir': str(self.root / 'shared')}
        with patch.object(entry, 'Engine', return_value=engine), \
                patch.object(importlib.util, 'spec_from_file_location', return_value=fake_spec), \
                patch.object(importlib.util, 'module_from_spec', return_value=launcher):
            result = entry.dispatch(engine.home, 'setup', args)
            self.assertTrue(result['configured'])
            self.assertTrue((self.root / 'shared').is_dir())
            self.assertEqual(result['state'], 'authentication_unknown')
            self.assertEqual(result['error_code'], 'AUTH_STATUS_UNAVAILABLE')
            self.assertEqual(result['request_id'], args['request_id'])
            self.assertIsNone(result['signed_in'])
            self.assertFalse(result['window_requested'])
            self.assertFalse(result['window_opened'])
            self.assertNotIn('manual_entry', result)
            launcher.launch.assert_not_called()

            result = entry.dispatch(engine.home, 'login', {'request_id': 'explicit-login'})
            self.assertEqual(result['account_state'], 'unknown')
            launcher.launch.assert_called_once_with(purpose='login', home=engine.home, request_id='explicit-login')
            launcher.launch.reset_mock()
            self.mode.write_text('success')
            entry.dispatch(engine.home, 'setup', args)
            launcher.launch.assert_called_once_with(purpose='login', home=engine.home, request_id=args['request_id'])
        self.assertEqual(self.calls_so_far(), ['login --status'] * 3)

    def test_login_click_waits_for_confirmed_sign_out(self):
        self.mode.write_text('unknown')
        result = attempt_login(self.runner, lambda: False)
        self.assertIsNone(result['signed_in'])
        self.assertEqual(result['error_code'], 'AUTH_STATUS_UNAVAILABLE')
        self.assertEqual(self.calls_so_far(), ['login --status'])
        self.mode.write_text('success')
        self.assertTrue(attempt_login(self.runner, lambda: False)['signed_in'])
        self.assertEqual(self.calls_so_far(), ['login --status', 'login --status', 'login', 'login --status'])

    def test_auth_readback_is_required_and_retry_can_succeed(self):
        self.mode.write_text('no-readback')
        result = attempt_login(self.runner, lambda: False)
        self.assertFalse(result['signed_in'])
        self.assertEqual(result['error_code'], 'LOGIN_NOT_CONFIRMED')
        self.mode.write_text('success')
        result = attempt_login(self.runner, lambda: False)
        self.assertTrue(result['signed_in'])
        self.assertEqual(self.calls_so_far(), ['login --status', 'login', 'login --status'] * 2)

    def test_lost_login_response_reconciles_with_official_state(self):
        self.mode.write_text('lost-result')
        self.assertTrue(attempt_login(self.runner, lambda: False)['signed_in'])
        self.assertEqual(self.calls_so_far().count('login'), 1)

    def test_login_timeout_stops_only_cli_and_never_claims_success(self):
        self.mode.write_text('hang')
        result = attempt_login(self.runner, lambda: False, timeout=.35)
        self.assertEqual(result['error_code'], 'LOGIN_TIMEOUT')
        self.assertFalse(result['signed_in'])
        child = self.root / 'child-survived'
        deadline = time.monotonic() + 4
        while not child.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertTrue(child.exists(), 'External browser surrogate must survive cancellation of its CLI parent')

    def test_cancel_before_oauth_and_cancel_during_owned_attempt(self):
        self.mode.write_text('hang')
        result = attempt_login(self.runner, lambda: True)
        self.assertEqual(result['error_code'], 'LOGIN_CANCELLED')
        self.assertEqual(self.calls_so_far(), ['login --status'])
        result = attempt_login(self.runner, lambda: (self.root / 'login-started').exists(), timeout=4)
        self.assertEqual(result['error_code'], 'LOGIN_CANCELLED')
        self.assertFalse(result['signed_in'])
        child = self.root / 'child-survived'
        deadline = time.monotonic() + 4
        while not child.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertTrue(child.exists())

    def test_interaction_result_excludes_auth_text_and_protects_existing_files(self):
        ident = 'f' * 32
        path = reserve_result(self.root, ident)
        result = InteractionResult(path, ident)
        result.write('shown')
        result.write('shown', signed_in=False, error_code='LOGIN_TIMEOUT')
        self.assertEqual(json.loads(path.read_text()), {'interaction_id': ident, 'state': 'shown', 'signed_in': False,
                                                       'error_code': 'LOGIN_TIMEOUT'})
        with self.assertRaises(ValueError):
            result.write('completed', signed_in=False)
        with self.assertRaises(ValueError):
            result.write('shown', error_code='Bearer secret')
        result.write('completed', signed_in=True)
        result.write('cancelled')
        self.assertEqual(json.loads(path.read_text()), {'interaction_id': ident, 'state': 'completed', 'signed_in': True})
        with self.assertRaises(ValueError):
            InteractionResult(path, ident)

    def test_first_receipt_never_replaces_an_existing_racing_file(self):
        ident = 'e' * 32
        path = reserve_result(self.root, ident)
        result = InteractionResult(path, ident)
        path.write_text('other data')
        with self.assertRaises(ValueError):
            result.write('shown')
        self.assertEqual(path.read_text(), 'other data')


class WidgetTests(unittest.TestCase):
    def test_login_only_requires_explicit_click_and_retries_in_same_window(self):
        from bridge import ui
        main_thread = threading.get_ident()
        widgets = {}
        variables = []

        def gui_thread():
            self.assertEqual(threading.get_ident(), main_thread)

        class Variable:
            def __init__(self, value=None, **_):
                gui_thread()
                self.value = value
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

            def pack(self, **_):
                gui_thread()

            def configure(self, **options):
                gui_thread()
                self.options.update(options)

        class FixtureRunner:
            command = ['synthetic']

            def __init__(self):
                self.calls = 0
                self.signed_in = False

            def auth(self):
                return {'signed_in': self.signed_in}

            def login(self, cancelled, timeout):
                self.calls += 1
                if self.calls == 2:
                    while not cancelled():
                        time.sleep(.01)
                    raise ValueError('CANCELLED: fixture')
                if self.calls == 3:
                    self.signed_in = True
                return {'exit_code': 0}

        runner = FixtureRunner()

        class Root:
            def __init__(self):
                gui_thread()
                self.callbacks = []
                self.closed = False
                self._host = SimpleNamespace(shown=False)

            def title(self, *_):
                gui_thread()

            def geometry(self, *_):
                gui_thread()

            def protocol(self, *_):
                gui_thread()

            def after(self, _, function):
                gui_thread()
                self.callbacks.append(function)

            def destroy(self):
                gui_thread()
                self.closed = True

            def mainloop(self):
                self._host.shown = True
                login = widgets['登录反重力']
                cancel = widgets['取消登录']
                close = widgets['关闭']
                phase = 0
                deadline = time.monotonic() + 5
                while not self.closed and time.monotonic() < deadline:
                    callback = self.callbacks.pop(0)
                    callback()
                    if phase == 0 and login.options['state'] == 'normal':
                        case.assertEqual(runner.calls, 0, 'Opening login UI must not launch OAuth')
                        login.options['command']()
                        login.options['command']()
                        case.assertEqual(login.options['state'], 'disabled')
                        phase = 1
                    elif phase == 1 and login.options['state'] == 'normal':
                        case.assertEqual(runner.calls, 1, 'Repeated click must not create a second attempt')
                        case.assertTrue(any('尚未确认登录成功' in str(var.value) for var in variables))
                        login.options['command']()
                        phase = 2
                    elif phase == 2 and cancel.options['state'] == 'normal':
                        cancel.options['command']()
                        phase = 3
                    elif phase == 3 and login.options['state'] == 'normal':
                        case.assertTrue(any('登录已取消' in str(var.value) for var in variables))
                        login.options['command']()
                        phase = 4
                    elif phase == 4 and close.options['text'] == '完成':
                        case.assertTrue(any('已登录，可使用反重力' in str(var.value) for var in variables))
                        close.options['command']()
                    time.sleep(.02)
                case.assertTrue(self.closed)
                case.assertEqual(runner.calls, 3)

        case = self
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve()
            engine = Engine(base / 'state', runner)
            ident = 'c' * 32
            result = InteractionResult(reserve_result(base, ident), ident)
            with patch.object(ui, 'Engine', return_value=engine), patch.object(ui.tk, 'StringVar', Variable), \
                    patch.object(ui.tk, 'Tk', side_effect=AssertionError('No raw Tk')), \
                    patch.multiple(ui.ttk, Frame=Widget, Label=Widget, Button=Widget):
                ui.window(engine.home, base / 'shared', login_now=True, root_factory=Root, interaction_result=result)
            self.assertEqual(json.loads(result.path.read_text()), {'interaction_id': ident, 'state': 'completed', 'signed_in': True})


if __name__ == '__main__':
    unittest.main()
