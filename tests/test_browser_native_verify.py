"""Sequential first-use verification, with dedicated owned drivers and count-only receipts."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugins/isolated-browser'))
from browserkit import native_verify as verify
from browserkit import native
from browserkit.chrome_load import MISSING_HINT
from browserkit.state import atomic, lease


def source(ident, *, count=1, enabled=True, synced=True, browser='chrome', revision=1):
    return {'id': ident * 32, 'label': 'Fixture ' + ident, 'browser': browser, 'enabled': enabled,
            'synced_at': 123 if synced else None, 'cookie_count': count, 'revision': revision}


def complete(revision=3):
    return {'state': 'complete', 'snapshot_revision': revision, 'received_count': 1, 'snapshot_valid_count': 1,
            'snapshot_skipped_counts': {}, 'imported_count': 1, 'expired_count': 0, 'duplicate_count': 0,
            'browser_rejected_count': 0, 'browser_adjusted_count': 0}


class FixtureDriver:
    def __init__(self, test):
        self.test = test
        self.created = None
        self.closed = False
        self.test.drivers.append(self)

    def call(self, method, params, timeout=10):
        self.test.assertGreater(timeout, 0)
        if method == 'prepare_session':
            return {'session_ticket': 'private-fixture-ticket'}
        self.test.assertEqual(params, {'session_id': self.created['session_id'], 'session_key': self.created['session_key']})
        if method == 'session_status':
            return self.created.copy() | {'cookie_import': self.test.readback_override.get(self.created['source_id'], self.created['cookie_import'])}
        if method == 'close_session':
            self.test.session_closes.append(self.created['source_id'])
            return {'closed': True}
        raise AssertionError('Unexpected method: ' + method)

    def new(self, **params):
        self.test.assertTrue(params['headless'])
        self.test.assertFalse(params['enable_extensions'])
        self.test.assertIn('_deadline', params)
        ident = params['source_id']
        self.test.attempts.append(ident)
        failure = self.test.failures.get(ident)
        if failure:
            raise ValueError(failure)
        self.created = {'session_id': 'private-session-' + ident, 'session_key': 'private-session-key',
                        'source_id': ident, 'closed': False, 'cookie_snapshot_time': 456,
                        'cookie_import': self.test.diagnostics.get(ident, complete())}
        return self.created.copy()

    def close(self):
        self.closed = True


class NativeVerificationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='browser-verify-')
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / 'new-home'
        self.rows = []
        self.drivers, self.attempts, self.session_closes = [], [], []
        self.failures, self.diagnostics, self.readback_override = {}, {}, {}
        source_mock = patch.object(verify, 'Sources')
        self.sources = source_mock.start()
        self.addCleanup(source_mock.stop)
        self.sources.return_value.list.side_effect = lambda: [row.copy() for row in self.rows]

    def go(self, ids=None, **options):
        return verify.verify_sources(self.home, ids, driver_factory=lambda _: FixtureDriver(self), **options)

    def test_no_sources_or_unconnected_or_empty_are_pending_without_opening_browser(self):
        self.assertEqual(self.go()['state'], 'pending')
        self.assertFalse(self.home.exists())
        self.rows = [source('a', synced=False), source('b', count=0), source('c', enabled=False)]
        status = verify.verification_status(self.home)
        self.assertFalse(self.home.exists())
        self.assertEqual(status['counts'], {'awaiting_extension': 1, 'empty': 1, 'disabled': 1})
        self.assertFalse(self.go()['verification_ready'])
        self.assertFalse(self.drivers)
        self.assertFalse(verify.receipts_path(self.home).exists())
        # A first non-empty snapshot can be verified without an explicit recheck.
        self.rows[1]['cookie_count'] = 1
        self.rows[1]['revision'] = 2
        self.assertEqual(self.go()['counts']['verified'], 1)
        self.assertEqual(self.attempts, ['b' * 32])

    def test_independent_sequential_success_failure_and_partial_with_safe_receipts(self):
        self.rows = [source('a'), source('b', browser='edge'), source('c', browser='edge'), source('d', enabled=False)]
        self.failures['b' * 32] = 'LOGIN_SOURCE_REFRESH_TIMEOUT: synthetic-cookie-secret'
        self.diagnostics['c' * 32] = complete() | {'state': 'partial', 'received_count': 3, 'snapshot_valid_count': 2,
            'snapshot_skipped_counts': {'invalid_flags': 1}, 'browser_rejected_count': 1}
        first = self.go(['f' * 32, 'a' * 32, 'b' * 32, 'c' * 32, 'd' * 32])
        self.assertEqual(first['state'], 'partial')
        self.assertEqual(first['counts'], {'failed': 2, 'verified': 1, 'partial': 1, 'disabled': 1})
        self.assertEqual(self.attempts, ['a' * 32, 'b' * 32, 'c' * 32])
        self.assertEqual(self.session_closes, ['a' * 32, 'c' * 32])
        self.assertTrue(all(driver.closed for driver in self.drivers))
        text = verify.receipts_path(self.home).read_text(encoding='utf-8')
        self.assertNotIn('synthetic-cookie-secret', text)
        self.assertNotIn('private-session-key', text)
        self.assertEqual(json.loads(text)['sources']['c' * 32]['counts']['browser_rejected_count'], 1)
        self.rows[0]['revision'] += 1
        self.go()
        self.assertEqual(len(self.drivers), 3)
        self.go(['a' * 32], recheck=True)
        self.assertEqual(len(self.drivers), 4)

    def test_refresh_timeout_receipt_preserves_only_the_safe_chrome_hint(self):
        self.rows = [source('a')]
        self.failures['a' * 32] = 'LOGIN_SOURCE_REFRESH_TIMEOUT: ' + MISSING_HINT + ': private fixture path'
        result = self.go()['sources'][0]
        self.assertEqual(result['error'], 'LOGIN_SOURCE_REFRESH_TIMEOUT')
        self.assertEqual(result['diagnostic'], MISSING_HINT)
        self.assertEqual(verify.verification_status(self.home)['sources'][0]['diagnostic'], MISSING_HINT)
        self.assertNotIn('private fixture path', verify.receipts_path(self.home).read_text(encoding='utf-8'))

    def test_old_unpaired_legacy_placeholder_does_not_block_verified_new_install(self):
        self.rows = [source('a', browser=None, synced=False, count=0), source('b', browser='chrome')]
        result = self.go()
        self.assertEqual(result['counts'], {'awaiting_extension': 1, 'verified': 1})
        self.assertTrue(result['verification_ready'])
        self.assertTrue(verify.verification_status(self.home)['verification_ready'])
        self.rows.append(source('c', browser='edge', synced=False, count=0))
        self.assertFalse(verify.verification_status(self.home)['verification_ready'])

    def test_batch_deadline_is_not_a_completed_attempt_and_later_call_can_try_it(self):
        self.rows = [source('a')]
        result = self.go(timeout=1)
        self.assertEqual(result['sources'][0]['state'], 'not_tested')
        self.assertFalse(self.drivers)
        self.assertEqual(verify.verification_status(self.home)['sources'][0]['state'], 'not_tested')
        self.assertTrue(self.go()['verification_ready'])
        self.assertEqual(self.attempts, ['a' * 32])

    def test_readback_mismatch_and_countless_receipt_cannot_report_verified(self):
        self.rows = [source('a')]
        self.readback_override['a' * 32] = complete(revision=4)
        row = self.go()['sources'][0]
        self.assertEqual(row['error'], 'VERIFICATION_READBACK_MISMATCH')
        receipt = verify.receipt_store(self.home)
        receipt['sources']['a' * 32].update(state='verified', error=None)
        self.assertNotIn('counts', receipt['sources']['a' * 32])
        atomic(verify.receipts_path(self.home), receipt)
        self.assertEqual(verify.verification_status(self.home)['state'], 'pending')
        self.assertFalse(verify.verification_status(self.home)['verification_ready'])

    def test_concurrent_verification_receives_busy_without_starting_driver(self):
        self.rows = [source('a')]
        with lease(self.home, 'source-verification'):
            result = self.go()
        self.assertEqual(result['state'], 'busy')
        self.assertFalse(self.drivers)


if __name__ == '__main__':
    unittest.main()
