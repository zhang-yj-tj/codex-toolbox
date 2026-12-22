"""Busy shared login state must not suggest a duplicate manual window."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import importlib.util
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'plugins/antigravity-bridge'
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location('agy_busy_login_entry', ROOT / 'main.py')
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)


class BusyLoginTests(unittest.TestCase):
    def test_unknown_busy_has_no_manual_replay_entry(self):
        safe = {'state': 'unknown', 'error_code': 'INTERACTION_STATE_BUSY',
                'window_requested': False, 'window_opened': False, 'automatic_retry': False,
                'last_observed': {'state': 'unknown', 'window_opened': True, 'updated': 1}}
        module = SimpleNamespace(launch=lambda **kw: safe)
        fake_spec = SimpleNamespace(loader=SimpleNamespace(exec_module=lambda value: None))
        with patch('importlib.util.spec_from_file_location', return_value=fake_spec), patch('importlib.util.module_from_spec', return_value=module):
            result = entry.open_window(ROOT, account={'state': 'signed_out', 'signed_in': False, 'cli_available': True}, request_id='busy-fixture')
        self.assertEqual(result['state'], 'unknown')
        self.assertFalse(result['window_opened'])
        self.assertFalse(result['automatic_retry'])
        self.assertNotIn('manual_entry', result)
        self.assertNotIn('manual_args', result)
        self.assertIn('check the existing interaction', result['notice'])

    def test_valid_account_still_reuses_login(self):
        with patch('importlib.util.spec_from_file_location', side_effect=AssertionError('no interaction needed')):
            result = entry.open_window(ROOT, account={'state': 'ready', 'signed_in': True, 'cli_available': True})
        self.assertEqual(result['state'], 'ready')
        self.assertFalse(result['window_requested'])
