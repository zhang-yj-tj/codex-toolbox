"""Regression coverage for authenticated refresh and cookie import diagnostics."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

PLUGIN = Path(__file__).resolve().parents[1] / 'plugins/isolated-browser'
sys.path.insert(0, str(PLUGIN))
from browserkit.auth import Sources, accept_snapshot, ensure, validate_cookies
from browserkit.runtime import Driver
from browserkit.state import atomic, lease, read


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

    def test_preserves_canonical_chrome_partition_keys_in_full_snapshot(self):
        ordinary = [row(name='ordinary-' + str(index)) for index in range(573)]
        partitioned = [row(value='synthetic-' + host + '-' + str(ancestor),
                           partitionKey={'topLevelSite': 'chrome://' + host, 'hasCrossSiteAncestor': ancestor})
                       for host in ('synthetic-host', 'fixture2') for ancestor in (False, True)]
        fixture = ordinary + partitioned
        value = {'pending_since': 0, 'cookies': [], 'origin': None, 'pending': True}
        self.assertTrue(accept_snapshot(value, payload(100, cookies=fixture), 'chrome-extension://' + 'a' * 32))
        self.assertEqual(value['received_cookie_count'], 577)
        self.assertEqual(value['cookies'], fixture)
        self.assertEqual(value['skipped_cookie_counts'], {})
        self.assertEqual(validate_cookies([row(partitionKey={'topLevelSite': 'chrome://a'})]),
                         [row(partitionKey={'topLevelSite': 'chrome://a'})])
        long_host = 'a' + 'x' * 61 + '9'
        self.assertEqual(len(validate_cookies([row(partitionKey={'topLevelSite': 'chrome://' + long_host})])), 1)

    def test_chrome_partition_keys_reject_noncanonical_sites_and_extra_attributes(self):
        sites = ('null', 'opaque', '', 'chrome://', 'chrome:///synthetic-host', 'chrome://synthetic-host/',
                 'chrome://synthetic-host/path', 'chrome://synthetic-host:80', 'chrome://synthetic-host:',
                 'chrome://@synthetic-host', 'chrome://synthetic-host?',
                 'chrome://synthetic-host?query', 'chrome://synthetic-host#', 'chrome://synthetic-host#fragment',
                 ' chrome://synthetic-host', 'chrome://synthetic-host ', 'chrome://synthetic\thost',
                 'chrome://synthetic\rhost', 'chrome://synthetic\nhost', 'chrome://synthetic\x00host',
                 'CHROME://synthetic-host', 'chrome://Synthetic-host', 'chrome://synthetic%2dhost',
                 'chrome://synthetic\\host', 'chrome://中文', 'chrome://-synthetic', 'chrome://synthetic-',
                 'chrome://synthetic_host', 'chrome://synthetic.host', 'chrome://synthetic.',
                 'chrome://127', 'chrome://0x7f', 'chrome://' + 'a' * 64,
                 'chrome-extension://' + 'q' * 32, 'file://', 'file:///tmp')
        for site in sites:
            with self.subTest(site=site):
                with self.assertRaisesRegex(ValueError, 'unsupported_partition_key'):
                    validate_cookies([row(partitionKey={'topLevelSite': site, 'hasCrossSiteAncestor': False})])
        good = {'topLevelSite': 'chrome://synthetic-host', 'hasCrossSiteAncestor': True}
        for key in ({}, [], {'hasCrossSiteAncestor': False}, good | {'topLevelSite': None},
                    good | {'hasCrossSiteAncestor': 0}, good | {'hasCrossSiteAncestor': 'false'},
                    good | {'opaque': True}, good | {'partitionKeyOpaque': True}, good | {'nonce': 'synthetic'}):
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError, 'unsupported_partition_key'):
                    validate_cookies([row(partitionKey=key)])

    def test_preserves_chrome_extension_partition_keys_in_full_snapshot(self):
        ordinary = [row(name='ordinary-' + str(index)) for index in range(577)]
        webui = [row(value='webui-' + host + '-' + str(ancestor),
                     partitionKey={'topLevelSite': 'chrome://' + host, 'hasCrossSiteAncestor': ancestor})
                 for host in ('synthetic-host', 'fixture2') for ancestor in (False, True)]
        site = 'chrome-extension://' + 'abcdefghijklmnop' * 2
        extension = [row(value='extension-' + str(ancestor),
                         partitionKey={'topLevelSite': site, 'hasCrossSiteAncestor': ancestor})
                     for ancestor in (False, True)]
        fixture = ordinary + webui + [extension[1]]
        value = {'pending_since': 0, 'cookies': [], 'origin': None, 'pending': True}
        self.assertTrue(accept_snapshot(value, payload(100, cookies=fixture), 'chrome-extension://' + 'a' * 32))
        self.assertEqual(value['received_cookie_count'], 582)
        self.assertEqual(value['cookies'], fixture)
        self.assertEqual(value['skipped_cookie_counts'], {})
        self.assertEqual(validate_cookies(extension), extension)

    def test_chrome_extension_partition_keys_reject_noncanonical_sites_and_attributes(self):
        prefix = 'chrome-extension://'
        ident = 'a' * 32
        good = {'topLevelSite': prefix + ident, 'hasCrossSiteAncestor': False}
        sites = (prefix, prefix + 'a' * 31, prefix + 'a' * 33, prefix + 'q' * 32,
                 prefix + 'A' * 32, prefix + '1' * 32, prefix + ident + '.',
                 prefix + ident + '/', prefix + ident + '/path', prefix + ident + ':443',
                 prefix + ident + ':', prefix + '@' + ident, prefix + ident + '?',
                 prefix + ident + '?x', prefix + ident + '#', prefix + ident + '#x',
                 ' ' + prefix + ident, prefix + ident + ' ', prefix + '\t' + ident,
                 prefix + ident + '\n', prefix + ident + '\r', prefix + ident + '\x00',
                 prefix + 'a' * 31 + '-', prefix + 'a' * 31 + '%61', prefix + '/' + ident,
                 prefix + '\\' + ident, 'CHROME-EXTENSION://' + ident)
        for site in sites:
            with self.subTest(site=site):
                with self.assertRaisesRegex(ValueError, 'unsupported_partition_key'):
                    validate_cookies([row(partitionKey={'topLevelSite': site, 'hasCrossSiteAncestor': False})])
        for key in (good | {'hasCrossSiteAncestor': 0}, good | {'hasCrossSiteAncestor': 'true'},
                    good | {'opaque': True}, good | {'partitionKeyOpaque': True}, good | {'nonce': 'synthetic'},
                    good | {'unexpected': True}):
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError, 'unsupported_partition_key'):
                    validate_cookies([row(partitionKey=key)])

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
                compatible = ensure(home)
                self.assertEqual(compatible['version'], '0.1.6')
                self.assertFalse(compatible['identity_verified'])
                start.assert_not_called()

    def test_ensure_rechecks_metadata_replaced_during_health(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            path = home / 'auth-runtime.json'
            old = {'service': 'isolated-browser-auth', 'version': '0.1.6', 'snapshot_protocol': 2,
                   'port': 15432, 'pid': 1001}
            new = old | {'pid': 1002}
            health = {key: old[key] for key in ('service', 'version', 'snapshot_protocol')}
            atomic(path, old)
            def replaced_during_probe(*_, **__):
                atomic(path, new)
                return io.StringIO(json.dumps(health))
            with patch('browserkit.auth.urllib.request.build_opener') as opener, patch('browserkit.auth.subprocess.Popen') as start:
                opener.return_value.open.side_effect = replaced_during_probe
                result = ensure(home)
                self.assertEqual(result['pid'], read(path)['pid'])
                self.assertEqual(result['pid'], 1002)
                self.assertEqual(opener.return_value.open.call_count, 2)
                self.assertFalse(result['identity_verified'])
                start.assert_not_called()

    def test_ensure_rejects_unstable_receiver_and_reused_pid_with_another_instance(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            path = home / 'auth-runtime.json'
            old = {'service': 'isolated-browser-auth', 'version': '0.1.7', 'snapshot_protocol': 2,
                   'port': 15432, 'pid': 1001, 'instance': 'a' * 32}
            new = old | {'instance': 'b' * 32}
            atomic(path, old)
            with patch('browserkit.auth.urllib.request.build_opener') as opener, patch('browserkit.auth.subprocess.Popen') as start:
                opener.return_value.open.side_effect = lambda *_, **__: io.StringIO(json.dumps(new))
                with self.assertRaisesRegex(ValueError, 'AUTH_RUNTIME_CHANGED'):
                    ensure(home)
                self.assertEqual(opener.return_value.open.call_count, 3)
                self.assertEqual(read(path), old)
                def replace(*_, **__):
                    atomic(path, new)
                    return io.StringIO(json.dumps(new))
                opener.return_value.open.side_effect = replace
                result = ensure(home)
                self.assertEqual(result['instance'], new['instance'])
                self.assertTrue(result['identity_verified'])
                start.assert_not_called()

    def test_real_receiver_identity_matches_health_after_same_port_restart(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            def launch(port):
                process = subprocess.Popen([sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(home),
                                            '--auth-daemon', '--port', str(port)], stdin=subprocess.DEVNULL,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
                try:
                    for _ in range(100):
                        self.assertIsNone(process.poll(), 'owned receiver exited before ready')
                        metadata = read(home / 'auth-runtime.json', {})
                        if metadata.get('pid') == process.pid:
                            break
                        time.sleep(.05)
                    else:
                        self.fail('owned receiver did not publish its runtime metadata')
                    result = ensure(home)
                    self.assertTrue(result['identity_verified'])
                    self.assertEqual(result['instance'], metadata['instance'])
                    self.assertEqual(result['pid'], process.pid)
                    self.assertEqual(result['port'], metadata['port'])
                    return result
                finally:
                    if process.poll() is None:
                        process.terminate()  # exact Popen handle created above
                    process.wait(timeout=10)
            first = launch(0)
            restarted = launch(first['port'])
            self.assertEqual(restarted['port'], first['port'])
            self.assertNotEqual(restarted['instance'], first['instance'])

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
