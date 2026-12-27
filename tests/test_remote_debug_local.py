"""Offline tests for the operator-confirmed local entry."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

PLUGIN = Path(__file__).resolve().parents[1] / 'plugins/lhomedesk-debug'
sys.path.insert(0, str(PLUGIN))
from remotedebug import local_session as local


class LocalSessionTests(unittest.TestCase):
    def test_no_thread_override_or_approval_action(self):
        for payload in [{'name': 'connect'}, {'name': 'approve'}, {'name': 'read_ssh', 'session': 'other'},
                        {'name': 'disconnect', 'approved': True}, {'name': 'connection_status', '_meta': {}},
                        {'name': 'send_ssh', 'threadId': 'other'}, [], None]:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                local.parse_action(json.dumps(payload), 'own')

    def test_session_bound_in_memory(self):
        row = local.parse_action('{"name":"read_ssh","offset":42}', 'own')
        self.assertEqual(row, {'name': 'read_ssh', 'arguments': {'offset': 42, 'session': 'own'}})

    def test_ambiguous_device_fails_closed(self):
        device = {'name': '示例', 'target': '123456789'}
        self.assertIs(local.choose_device([device], '示例'), device)
        for rows in [[], [device, dict(device, target='987654321')], [dict(device, target='abc')]]:
            with self.assertRaisesRegex(RuntimeError, 'TARGET_NOT_UNIQUE'):
                local.choose_device(rows, '示例')

    def test_missing_or_mismatched_session_never_opens_window(self):
        with patch.dict(os.environ, {'CODEX_THREAD_ID': '12345678-1234-1234-1234-123456789000',
                                     'CODEX_SESSION_ID': 'other'}), self.assertRaisesRegex(RuntimeError, 'NO_THREAD_ID'):
            local.verify_host()

    def test_changed_target_rejects_before_display(self):
        self.assertFalse(local.confirm({'target_id':'123456789'}, {'target':'987654321'}, 1,
                                       lambda: self.fail('opened a window for the wrong target')))
