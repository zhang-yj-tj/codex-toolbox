from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import ctypes
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/windows-cowork'
sys.path.insert(0, str(PLUGIN))
from cowork.engine import Engine
from cowork.state import State
from cowork.backend import BackendError


def session(engine):
    ticket = engine.prepare_session()['session_ticket']
    result = engine.new_session(ticket, 'create')
    return result['session_id'], result['session_key']


class WindowTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.backend = Mock()
        self.engine = Engine(self.root, backend=self.backend,
                             state=State(self.root, codec=lambda data, decrypt=False: data))
        self.a, self.b = session(self.engine), session(self.engine)

    def ref(self, cap, identity='one'):
        return self.engine.state.discover(*cap, [{'identity': identity, 'group_identity': 'group'}])[0]['window_ref']

    def test_wait_for_group_and_resume_on_release(self):
        first = self.engine.claim_window(*self.a, self.ref(self.a))['window_lease']
        reference = self.ref(self.b, 'dialog')
        waiting = self.engine.claim_window(*self.b, reference, wait_ms=30)
        self.assertEqual(waiting['state'], 'waiting')
        self.assertEqual(waiting['reason'], 'WINDOW_BUSY')
        self.assertNotIn('window_lease', waiting)
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(self.engine.claim_window, *self.b, reference, wait_ms=2500)
            time.sleep(.12)
            self.assertFalse(pending.done())
            self.engine.release_window(*self.a, first)
            held = pending.result(timeout=3)
        self.assertEqual(held['window']['identity'], 'dialog')
        with self.assertRaisesRegex(ValueError, 'WINDOW_BUSY'):
            self.engine.claim_window(*self.a, self.ref(self.a))

    def test_wait_bounds_and_auth_errors(self):
        reference = self.ref(self.a)
        for invalid in (True, -1, 15001):
            with self.assertRaisesRegex(ValueError, 'WAIT_MS'):
                self.engine.claim_window(*self.a, reference, wait_ms=invalid)
        with self.assertRaisesRegex(ValueError, 'STALE_WINDOW_LIST'):
            self.engine.claim_window(*self.b, reference, wait_ms=1000)

    def test_lease_receipts_and_ambiguous_outcome(self):
        lease = self.engine.claim_window(*self.a, self.ref(self.a))['window_lease']
        with self.assertRaisesRegex(ValueError, 'WINDOW_LEASE'):
            self.engine.window_state(*self.b, lease, 'wrong', 'minimize')
        with self.assertRaisesRegex(ValueError, 'INVALID_WINDOW_STATE'):
            self.engine.window_state(*self.a, lease, 'focus', 'activate')
        self.backend.call.side_effect = BackendError('BACKGROUND_PROVIDER_TIMEOUT', True)
        receipt = self.engine.window_state(*self.a, lease, 'one', 'minimize')
        self.assertEqual(receipt['state'], 'unknown')
        self.assertEqual(receipt, self.engine.window_state(*self.a, lease, 'one', 'minimize'))
        with self.assertRaisesRegex(ValueError, 'UNKNOWN_OPERATION'):
            self.engine.window_state(*self.a, lease, 'two', 'minimize')
        self.backend.call.assert_called_once()

    def test_app_lookup_requires_exact_unique_local_registration(self):
        one, two = self.root / 'App.exe', self.root / 'App2.exe'
        one.touch()
        two.touch()
        rows = [('App.exe', str(one)), ('APP.exe', str(one)), ('App.exe', str(two)),
                ('Unsafe.exe', str(two) + ' --arg'), ('Cloud.exe', r'\\server\test.exe')]
        with patch('cowork.apps.registrations', return_value=rows):
            self.assertEqual(len(self.engine.find_apps('app')['apps']), 2)
            self.assertEqual(self.engine.find_apps('Unsafe')['apps'], [])
            self.assertEqual(self.engine.find_apps('Cloud')['apps'], [])
            with self.assertRaisesRegex(ValueError, 'AMBIGUOUS'):
                self.engine.launch_app(*self.a, 'app', app_name='APP')
            with self.assertRaisesRegex(ValueError, 'NOT_REGISTERED'):
                self.engine.launch_app(*self.a, 'app', app_name='ap')
            with self.assertRaisesRegex(ValueError, 'EXACTLY_ONE'):
                self.engine.launch_app(*self.a, 'app', app_name='App', executable=str(one))
            self.backend.call.assert_not_called()
        with patch('cowork.apps.registrations', return_value=rows[:2]):
            self.backend.call.side_effect = [{'running_count': 0}, {'started': True}]
            receipt = self.engine.launch_app(*self.a, 'app', app_name='APP')
            self.assertEqual(receipt['state'], 'completed')
            self.assertEqual(self.backend.call.call_args.kwargs['executable'], str(one))


@unittest.skipUnless(os.name == 'nt' and os.environ.get('COWORK_NATIVE_STATE_TEST') == '1',
                     'opt-in owned Windows taskbar fixture')
class NativeWindowTests(unittest.TestCase):
    def test_minimized_control_and_background_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            exe = folder / ('NativeTaskbarFixture_' + folder.name + '.exe')
            compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
            subprocess.run([str(compiler), '/nologo', '/target:winexe', '/out:' + str(exe),
                            str(ROOT / 'tests/fixtures/windows-NativeTaskbarFixture.cs')],
                           check=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
            engine = Engine(folder / 'runtime', state=State(folder / 'runtime', codec=lambda data, decrypt=False: data))
            cap = session(engine)
            foreground = ctypes.windll.user32.GetForegroundWindow
            foreground.restype = ctypes.c_void_p
            start = foreground()
            fixture = folder / 'fixture-ready.txt'
            closing = False
            try:
                receipt = engine.launch_app(*cap, 'open', str(exe), arguments=[str(folder)])
                self.assertEqual(receipt['state'], 'completed', receipt)
                pid = receipt['result']['pid']
                row, = [w for w in engine.list_windows(*cap)['windows'] if w['pid'] == pid and w['class'] == 'CodexNativeBackgroundFixture']
                self.assertTrue(row['taskbar_eligible'])
                lease = engine.claim_window(*cap, row['window_ref'])['window_lease']
                window = (*cap, lease)

                def change(action, minimized):
                    receipt = engine.window_state(*window, action, action)
                    self.assertEqual(receipt['state'], 'completed', receipt)
                    self.assertEqual(receipt['result']['minimized'], minimized)
                    if not minimized:
                        self.assertTrue(receipt['result']['behind_applications'])
                    self.assertFalse(receipt['result']['interaction']['foreground_changed'])
                    self.assertEqual(foreground(), start)

                change('minimize', True)
                self.assertFalse(engine.window_state(*window, 'already-minimized', 'minimize')['result']['dispatched'])
                snapshot = engine.inspect_window(*window, backend='native')
                self.assertTrue(snapshot['window']['minimized'])
                edit, = [node for node in snapshot['elements'] if node['class'] == 'Edit']
                edit_result = engine.control(*window, snapshot['snapshot_id'], edit['element_id'],
                                             'edit', 'set_value', text='后台写入')
                self.assertEqual(edit_result['state'], 'completed', edit_result)
                observed = engine.inspect_window(*window, backend='native')
                self.assertTrue(observed['window']['minimized'])
                self.assertIn('后台写入', [node.get('value') for node in observed['elements']])
                change('restore_background', False)
                change('send_to_back', False)
                self.assertFalse(engine.inspect_window(*window, backend='native')['window']['minimized'])
                closing = True
                self.assertEqual(engine.close_window(*window, 'finish')['state'], 'completed')
                engine.release_window(*window)
                engine.close_session(*cap)
            finally:
                engine.shutdown()
                if fixture.exists():
                    hwnd = ctypes.c_void_p(int(fixture.read_text()))
                    user = ctypes.windll.user32
                    if not closing and user.IsWindow(hwnd) and foreground() != hwnd.value:
                        pid_check = ctypes.c_ulong()
                        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_check))
                        if pid_check.value == receipt['result']['pid']:
                            user.PostMessageW(hwnd, 0x10, 0, 0)
                    for _ in range(50):
                        if (folder / 'fixture-closed.txt').exists():
                            break
                        time.sleep(.1)
                    time.sleep(.35)
                    self.assertTrue((folder / 'fixture-closed.txt').exists())
