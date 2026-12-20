"""Regression coverage for authenticated refresh and cookie import diagnostics."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

PLUGIN = Path(__file__).resolve().parents[1] / 'plugins/isolated-browser'
sys.path.insert(0, str(PLUGIN))
from browserkit.auth import Sources, accept_snapshot, ensure, validate_cookies
from browserkit.runtime import Driver
from browserkit.state import lease


def row(**changes):
    return {'name': 'fixture', 'value': 'synthetic-cookie', 'domain': 'example.test',
            'path': '/private/account', 'hostOnly': True, 'httpOnly': True,
            'secure': True, 'session': True, 'sameSite': 'unspecified', **changes}


def payload(timestamp, nonce='1' * 32, **changes):
    return {'issued_at': timestamp, 'request_nonce': nonce, 'cookies': [row()],
            'store_id': 'chosen-store', **changes}


class CookieSnapshotTests(unittest.TestCase):
    def test_preserves_ipv6_session_and_partition_ancestor_flags(self):
        valid = [row(domain='[::1]'),
                 row(session=False, expirationDate=0),
                 row(partitionKey={'topLevelSite': 'https://example.test',
                                   'hasCrossSiteAncestor': False}),
                 row(partitionKey={'topLevelSite': 'https://example.test',
                                   'hasCrossSiteAncestor': True})]
        invalid = [row(domain='../bad'), row(session=False),
                   row(partitionKey={'topLevelSite': 'file:///tmp'}),
                   row(partitionKey={'topLevelSite': 'https://example.test',
                                     'hasCrossSiteAncestor': 'false'}),
                   row(firstPartyDomain='different.test')]
        result, skipped = validate_cookies(valid + invalid, skip_invalid=True)
        self.assertEqual(result, valid)
        self.assertEqual(skipped, {'invalid_attributes': 1, 'invalid_expiry': 1,
                                   'unsupported_partition_key': 2, 'unsupported_first_party_domain': 1})

    def test_nonce_replay_old_sampling_and_invalid_snapshot_keep_state(self):
        value = {'pending_since': 200, 'cookies': [], 'origin': None, 'pending': True}
        origin = 'chrome-extension://' + 'a' * 32
        self.assertTrue(accept_snapshot(value, payload(100), origin))
        self.assertTrue(value['pending'])
        self.assertEqual(value['revision'], 1)
        self.assertFalse(accept_snapshot(value, payload(200), origin))
        self.assertEqual(value['revision'], 1)
        self.assertTrue(accept_snapshot(value, payload(250, nonce='2' * 32,
                         cookies=[row(storeId='chosen-store'), {}]), origin))
        self.assertFalse(value['pending'])
        self.assertEqual(value['received_cookie_count'], 2)
        self.assertEqual(value['skipped_cookie_counts'], {'invalid_record': 1})
        old = json.loads(json.dumps(value))
        with self.assertRaisesRegex(ValueError, 'SNAPSHOT_ALL_COOKIES_REJECTED'):
            accept_snapshot(value, payload(300, nonce='3' * 32, cookies=[{}]), origin)
        with self.assertRaisesRegex(ValueError, 'COOKIE_STORE_CHANGED'):
            accept_snapshot(value, payload(310, nonce='3' * 32, store_id='other'), origin)
        with self.assertRaisesRegex(ValueError, 'COOKIE_STORE_CHANGED'):
            accept_snapshot(value, payload(320, nonce='3' * 32, cookies=[
                row(storeId='chosen-store'), row(storeId='other')]), origin)
        self.assertEqual(value, old)

    def test_old_daemon_is_reported_and_compatible_protocol_is_reused(self):
        class Response:
            def __init__(self, data):
                self.data = data
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return False
            def read(self):
                return json.dumps(self.data)
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            (home / 'auth-runtime.json').write_text('{"port":12345,"pid":1234}', encoding='utf-8')
            with patch('browserkit.auth.urllib.request.build_opener') as opener, patch('browserkit.auth.subprocess.Popen') as start:
                response = {'service': 'isolated-browser-auth', 'version': '0.1.4'}
                opener.return_value.open.return_value = Response(response)
                with self.assertRaisesRegex(ValueError, 'AUTH_SERVICE_UPGRADE_REQUIRED'):
                    ensure(home)
                start.assert_not_called()
                response.update(version='0.1.6', snapshot_protocol=2)
                opener.return_value.open.return_value = Response(response)
                self.assertEqual(ensure(home)['version'], '0.1.6')
                start.assert_not_called()

    def test_retry_resumes_original_creation_without_reopening_source(self):
        with tempfile.TemporaryDirectory() as td:
            driver = Driver(td)
            params = {'source_id': 'a' * 32, 'session_ticket': 'ticket', 'request_id': 'same'}
            result = {'session_id': 'original', 'cookie_import': {'imported_count': 1}}
            with patch.object(driver, 'call', return_value={'found': True, 'session': result}) as call, patch('browserkit.runtime.Sources') as sources:
                self.assertEqual(driver.new(**params), result)
                call.assert_called_once_with('resume_creation', params)
                sources.assert_not_called()


@unittest.skipUnless(os.name == 'nt', 'Current-user Windows DPAPI fixture')
class CookieRefreshTests(unittest.TestCase):
    def test_first_pairing_and_old_snapshot_require_a_new_revision(self):
        with tempfile.TemporaryDirectory() as td, patch('browserkit.auth.ensure'):
            sources = Sources(td)
            initial = sources.create('Synthetic selected profile')
            ident = initial['id']
            origin = 'chrome-extension://' + 'a' * 32
            def wait_for_request(last=0):
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    value = sources.load(ident)
                    if value.get('pending_since', 0) > last:
                        return value['pending_since']
                    time.sleep(.02)
                self.fail('Refresh request did not reach source state')
            def put(sample):
                with lease(td, 'sources'):
                    value = sources.load(ident)
                    accept_snapshot(value, sample, origin)
                    sources.save(value)
            with self.assertRaisesRegex(ValueError, 'LOGIN_SOURCE_PAIRING_INCOMPLETE'):
                sources.refresh(ident, timeout=.05)
            previous = sources.load(ident)['pending_since']
            with ThreadPoolExecutor(1) as pool:
                pending = pool.submit(sources.refresh, ident, 3)
                requested = wait_for_request(previous)
                put(payload(requested - 1))
                self.assertFalse(pending.done())
                put(payload(requested + 1, nonce='2' * 32))
                self.assertEqual(pending.result(3)['revision'], 2)
            with self.assertRaisesRegex(ValueError, 'LOGIN_SOURCE_REFRESH_TIMEOUT'):
                sources.refresh(ident, timeout=.05)
            self.assertEqual(sources.snapshot(ident)['revision'], 2)
            sources.enable(ident, False)
            with self.assertRaisesRegex(ValueError, 'LOGIN_SOURCE_DISABLED'):
                sources.refresh(ident, timeout=.05)
            self.assertEqual(sources.metadata(sources.load(ident))['state'], 'disabled')


if __name__ == '__main__':
    unittest.main()
