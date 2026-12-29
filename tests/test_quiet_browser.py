"""Exercise quiet process startup and authentication stops using synthetic state only."""
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugins/isolated-browser'))
sys.path.insert(0, str(ROOT / 'plugins/robot-messages'))
from browserkit import runtime
from messages import auth, http, state
from messages.engine import Engine

spec = importlib.util.spec_from_file_location('quiet_cx_browser', ROOT / 'services/chaoxing-browser/browser.py')
chaoxing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chaoxing)
client_spec = importlib.util.spec_from_file_location('quiet_cx_client', ROOT / 'plugins/chaoxing-toolbox/main.py')
client = importlib.util.module_from_spec(client_spec)
client_spec.loader.exec_module(client)

CREATE_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0


class QuietBrowserTests(unittest.TestCase):
    def test_robot_api_authentication_never_starts_window_and_keeps_send_plan(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(state, 'protect', side_effect=lambda data, decrypt=False: data[::-1]):
            wire = Mock()
            wire.probe.side_effect = http.LoginRequired('LOGIN_REQUIRED')
            authentication = Mock()
            engine = Engine(directory, wire, authentication)
            values = [engine.status('mail', 'public'), engine.list_sms(mode='public'), engine.list_emails(mode='public')]
            plan = engine.prepare('mail', 'quiet-fixture', ['a@example.test'], 'fixture', mode='public')
            result = engine.send(plan['operation_id'], plan['plan_hash'])
            for value in values + [result]:
                self.assertEqual(value['state'], 'login_required')
                self.assertTrue(value['interaction_required'])
                self.assertFalse(value['opened'])
                self.assertEqual(value['login_tool'], 'login')
                self.assertEqual(value['login_arguments'], {'channel': value['channel']})
            self.assertTrue(result['not_sent'])
            self.assertEqual(result['operation_id'], plan['operation_id'])
            self.assertEqual(result['plan_hash'], plan['plan_hash'])
            self.assertEqual(engine.operation_status(plan['operation_id'])['state'], 'prepared')
            authentication.open.assert_not_called()
            wire.request.assert_not_called()
            wire.probe.side_effect = None
            wire.probe.return_value = {'status': 'ok', 'accounts': 1}
            wire.request.return_value = (200, {'success': True})
            self.assertEqual(engine.send(plan['operation_id'], plan['plan_hash'])['state'], 'sent')
            self.assertEqual(engine.send(plan['operation_id'], plan['plan_hash'])['state'], 'sent')
            wire.request.assert_called_once()

    def test_robot_email_list_authentication_after_probe_is_reported_silently(self):
        with tempfile.TemporaryDirectory() as directory:
            wire = Mock()
            wire.probe.return_value = {'status': 'ok', 'accounts': 1}
            wire.request.side_effect = http.LoginRequired('LOGIN_REQUIRED')
            authentication = Mock()
            result = Engine(directory, wire, authentication).list_emails(mode='public')
            self.assertTrue(result['interaction_required'])
            self.assertFalse(result['opened'])
            authentication.open.assert_not_called()

    def test_robot_explicit_login_starts_hidden_worker_without_sending(self):
        with tempfile.TemporaryDirectory() as directory:
            wire = Mock()
            wire.probe.side_effect = http.LoginRequired('LOGIN_REQUIRED')
            with patch.object(auth, 'node', return_value='node'), patch.object(auth, 'executable', return_value='chrome'), \
                    patch.object(auth.subprocess, 'Popen') as launch:
                launch.return_value.pid = 12345
                result = auth.Auth(directory, wire).open('mail')
            self.assertTrue(result['interaction_required'])
            self.assertTrue(result['window_starting'])
            self.assertIn('auth-worker', launch.call_args.args[0])
            self.assertEqual(launch.call_args.kwargs['creationflags'], CREATE_FLAGS)
            wire.request.assert_not_called()

    def test_new_chaoxing_client_rejects_old_unverified_browser_service(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            runtime = home / 'run/chaoxing-browser/runtime.json'
            runtime.parent.mkdir(parents=True)
            runtime.write_text(json.dumps({'service': 'chaoxing-browser', 'port': 1234, 'instance': 'fixture', 'token': 'synthetic'}))
            health = {'service': 'chaoxing-browser', 'instance': 'fixture', 'account_scope': 'shared', 'background_browser': True,
                      'automatic_background': True, 'page_resources': True, 'source_images': True, 'native_teacher_review': True}
            with patch.object(client.urllib.request, 'build_opener') as build:
                build.return_value.open.return_value = io.BytesIO(json.dumps(health).encode())
                with self.assertRaisesRegex(ValueError, 'quiet browser'):
                    client.dispatch(home, 'student', 'list_pages', {})
                build.return_value.open.assert_called_once()
                self.assertEqual(build.return_value.open.call_args.args[0].get_method(), 'GET')

    def test_node_probes_and_isolated_worker_keep_stdio_and_hide_console(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            executable = path / 'node-fixture.exe'
            executable.touch()
            with fixture_env({'ROBOT_MESSAGES_NODE': str(executable), 'CHAOXING_NODE': str(executable), 'ISOLATED_BROWSER_NODE': str(executable)}), \
                    patch.object(subprocess, 'check_output', return_value='22\n') as probe, \
                    patch.object(runtime, 'browser_path', return_value='owned-browser.exe'), \
                    patch.object(runtime, 'package', return_value=path / 'dependency.js'), \
                    patch.object(runtime, 'ProcessJob'), patch.object(runtime, 'ffmpeg_path', return_value=None), \
                    patch.object(runtime.threading, 'Thread'), patch.object(subprocess, 'Popen') as launch:
                self.assertEqual(auth.node(), str(executable))
                self.assertEqual(chaoxing.Browser(path).node(), str(executable))
                runtime.Driver(path).start()
                self.assertEqual(probe.call_count, 3)
                for call in probe.call_args_list:
                    self.assertEqual(call.kwargs['creationflags'], CREATE_FLAGS)
                    self.assertTrue(call.kwargs['text'])
                launch.assert_called_once()
                self.assertEqual(launch.call_args.kwargs['creationflags'], CREATE_FLAGS)
                self.assertEqual(launch.call_args.kwargs['stdin'], subprocess.PIPE)
                self.assertEqual(launch.call_args.kwargs['stdout'], subprocess.PIPE)

    def test_chaoxing_ordinary_calls_do_not_launch_visible_browser(self):
        with tempfile.TemporaryDirectory() as directory:
            browser = chaoxing.Browser(directory)
            generation = browser.account_generation()
            with patch.object(browser, '_endpoint', side_effect=ValueError('closed')), patch.object(browser, '_open') as launch:
                with self.assertRaisesRegex(ValueError, 'LOGIN_REQUIRED.*interaction_required.*login'):
                    browser.endpoint('student')
                self.assertTrue(browser.account_status()['interaction_required'])
                launch.assert_not_called()
            browser.accounts.profile().mkdir(parents=True)
            modes = browser._mode_state()
            modes['generations'][generation] = {'mode': 'visible', 'ready': False, 'pending': None}
            browser._save_modes(modes)
            with patch.object(browser, '_endpoint', return_value='http://127.0.0.1:1'), patch.object(browser, '_open') as launch:
                with self.assertRaisesRegex(ValueError, 'LOGIN_REQUIRED.*interaction_required'):
                    browser.endpoint('teacher')
                launch.assert_not_called()
            with patch.object(browser, '_endpoint', side_effect=[ValueError('closed'), 'http://127.0.0.1:1']), patch.object(browser, '_open') as launch:
                browser.endpoint('teacher')
                launch.assert_called_once_with(generation, 'background')

    def test_chaoxing_background_launch_and_bridge_hide_console(self):
        with tempfile.TemporaryDirectory() as directory:
            browser = chaoxing.Browser(directory)
            result = Mock(returncode=0, stdout=json.dumps({'ok': True, 'result': {'sample': True}}))
            with patch.object(browser, 'node', return_value='node'), patch.object(browser, 'package', return_value='fixture.js'), \
                    patch.object(browser, 'browser_path', return_value='owned-browser.exe'), \
                    patch.object(browser, '_endpoint', side_effect=[ValueError('closed'), chaoxing.BrowserEndpoint('http://127.0.0.1:1', 'background')]), \
                    patch.object(browser, '_restore'), patch.object(subprocess, 'Popen') as launch, \
                    patch.object(subprocess, 'run', return_value=result) as bridge:
                browser._open(browser.account_generation())
                self.assertIn('--headless=new', launch.call_args.args[0])
                self.assertEqual(launch.call_args.kwargs['creationflags'], CREATE_FLAGS)
                self.assertEqual(launch.call_args.kwargs['stdin'], subprocess.DEVNULL)
                self.assertEqual(browser._bridge({'operation': 'account_status'}), {'sample': True})
                self.assertEqual(bridge.call_args.kwargs['creationflags'], CREATE_FLAGS)
                self.assertTrue(bridge.call_args.kwargs['capture_output'])
                self.assertEqual(json.loads(bridge.call_args.kwargs['input']), {'operation': 'account_status', 'slow_read': False})

    def test_chaoxing_restore_does_not_request_window_focus(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node required for the no-browser bridge fixture')
        # The fake page has no bringToFront capability. Any explicit focus call fails the bridge.
        fixture = """
const page = {goto: async (url) => {
  if (url !== 'https://i.chaoxing.com/base?t=course') throw Error('Unexpected navigation');
}};
const context = {pages: () => [], cookies: async () => [], addInitScript: async () => {}, newPage: async () => page};
module.exports = {chromium: {connectOverCDP: async () => ({contexts: () => [context]})}};
"""
        with tempfile.TemporaryDirectory() as directory:
            module = Path(directory) / 'playwright-fixture.cjs'
            module.write_text(fixture, encoding='utf-8')
            payload = {'role': 'student', 'endpoint': 'http://127.0.0.1:1', 'operation': 'restore_session', 'args': {'session': {}}}
            response = subprocess.run([node, str(ROOT / 'services/chaoxing-browser/bridge.cjs'), str(module)],
                                      input=json.dumps(payload), capture_output=True, text=True, timeout=10, creationflags=CREATE_FLAGS)
            self.assertEqual(response.returncode, 0, response.stderr)
            self.assertEqual(json.loads(response.stdout), {'ok': True, 'result': {'restored': True}})


if __name__ == '__main__':
    unittest.main()
