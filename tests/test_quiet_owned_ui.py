"""Automatic setup must not create a native window before choosing a safe entry."""
from pathlib import Path
import importlib.util
import io
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

def entry(name):
    root = ROOT / 'plugins' / name
    sys.path.insert(0, str(root))
    spec = importlib.util.spec_from_file_location('quiet_' + name.replace('-', '_'), root / 'main.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class QuietOwnedUITests(unittest.TestCase):
    def test_antigravity_setup_without_cli_does_not_launch_a_raw_window(self):
        module = entry('antigravity-bridge')
        with tempfile.TemporaryDirectory() as tmp, patch('subprocess.Popen', side_effect=AssertionError('No raw GUI/CLI launch')), \
                patch.object(module, 'probe_account', return_value={'state':'cli_unavailable','signed_in':None,'cli_available':False}):
            home, shared = Path(tmp) / 'private', Path(tmp) / 'shared'
            result = module.dispatch(home, 'setup', {'shared_dir': str(shared)})
            self.assertTrue(result['configured'])
            self.assertTrue(shared.is_dir())
            self.assertFalse(result['window_opened'])
            self.assertEqual(result['state'], 'cli_unavailable')
            self.assertTrue(Path(result['entry']).is_file())

    def test_isolated_setup_returns_conversation_instructions_without_process(self):
        module = entry('isolated-browser')
        with tempfile.TemporaryDirectory() as tmp, patch('subprocess.Popen', side_effect=AssertionError('No raw Tk launch')):
            result = module.dispatch(Path(tmp), None, 'setup', {})
            self.assertFalse(result['window_opened'])
            self.assertEqual(result['launch_mode'], 'conversation')
            self.assertIn('detected_browsers', result)
            self.assertIn('verification', result)
            self.assertNotIn('entry', result)

    def test_git_login_does_not_record_an_unopened_window_as_open(self):
        entry('git-publisher')
        from publisher.ui import open_login
        from publisher.state import Store
        from types import SimpleNamespace
        from unittest.mock import Mock
        launch = Mock(return_value={'state':'interaction_required','window_opened':False,'error_code':'CONTROLLER_NOT_INSTALLED'})
        with tempfile.TemporaryDirectory() as tmp, patch('subprocess.Popen', side_effect=AssertionError('No raw Tk launch')), \
                patch('publisher.ui.load_launcher', return_value=SimpleNamespace(launch=launch)):
            result = open_login(Path(tmp))
            self.assertEqual(result['state'], 'interaction_required')
            self.assertFalse(result['window_opened'])
            self.assertNotEqual(Store(tmp).load('login', {}).get('state'), 'open')
        launch.assert_called_once()

    def test_importer_missing_password_in_automation_never_creates_a_tk_root(self):
        module = entry('plugin-importer')
        import tkinter
        with patch.object(module.sys, 'stdin', io.StringIO()), patch.object(tkinter, 'Tk', side_effect=AssertionError('No raw Tk creation')):
            with self.assertRaisesRegex(ValueError, 'INTERACTION_REQUIRED'):
                module.prompt_password()

    def test_importer_saved_password_is_reused_without_prompt_in_automation(self):
        module = entry('plugin-importer')
        class Saved:
            def load(self): return 'synthetic-private-fixture'
            def save(self, value): raise AssertionError('Must not replace saved credentials')
        with patch.object(module.sys, 'stdin', io.StringIO()):
            result = module.setup(Saved(), prompt=lambda: self.fail('No repeated prompt'), verify=lambda value: None)
        self.assertTrue(result['reused'])

if __name__ == '__main__':
    unittest.main()
