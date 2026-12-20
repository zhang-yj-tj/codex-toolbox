"""Tests with synthetic cookies and a mocked isolated SSO helper; no live login."""

import base64
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugins/lhomedesk-debug'))
from remotedebug import activation, login, state
from test_remote_debug_activation import URL, encoded, fixture


HOST = 'activation.example.test'
OTHER = 'https://other.example.test/api/activation'
ORIGIN = 'https://' + HOST
SYNTHETIC_SECRET = 'synthetic_cookie__test_only'


def cookie(name='session', value=SYNTHETIC_SECRET, **fields):
    return dict(name=name, value=value, domain=HOST, path='/', expires=-1,
                secure=True, httpOnly=True, sameSite='Lax') | fields


def fake_seal(raw, label, decrypt=False):
    if label != login.AUTH_LABEL:
        raise AssertionError('Unexpected private storage namespace')
    if decrypt:
        if not raw.startswith(b'FAKE-DPAPI:'):
            raise state.StateError('DPAPI_UNAVAILABLE')
        return base64.b64decode(raw.removeprefix(b'FAKE-DPAPI:'))
    return b'FAKE-DPAPI:' + base64.b64encode(raw)


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.path = self.home / login.AUTH_FILE

    def save(self, rows, origin=ORIGIN):
        login._save_auth(self.path, origin, login._cookies(rows, origin + activation.ACTIVATION_PATH))

    def test_filters_first_party_scope_and_invalid_cookie_fields(self):
        rows = [
            cookie('host'), cookie('domain', domain='.' + HOST, path='/api'),
            cookie('provider', domain='sso.example.test'), cookie('parent', domain='.example.test'),
            cookie('wrong-host-only', domain='example.test'), cookie('sibling-domain', domain='.other.example.test'),
            cookie('false-prefix', domain='.evil-example.test'), cookie('false-suffix', domain='.example.test.evil'),
            cookie('double-dot', domain='..example.test'), cookie('tld', domain='.test'),
            cookie('control-domain', domain='.example.test\n'), cookie('non-dns-domain', domain='._example.test'),
            cookie('expired', expires=time.time() - 1), cookie('wrong-path', path='/apis'),
            cookie('partitioned', partitionKey='https://example.test'), cookie('invalid', value='bad\r\nHeader:'),
            cookie('__Host-bad', path='/api'), cookie('__Secure-bad', secure=False),
        ]
        selected = login._cookies(rows, URL)
        self.assertEqual({row['name'] for row in selected}, {'host', 'domain', 'parent'})
        self.assertTrue(next(row for row in selected if row['name'] == 'host')['hostOnly'])
        self.assertFalse(next(row for row in selected if row['name'] == 'domain')['hostOnly'])
        parent = next(row for row in selected if row['name'] == 'parent')
        self.assertEqual(parent['domain'], '.example.test')
        self.assertFalse(parent['hostOnly'])
        self.assertEqual(login._cookies([cookie('parent', domain='.example.test')], 'https://notexample.test/api/activation'), [])

    def test_standard_cookiejar_honors_path_secure_and_host_only(self):
        jar = login._jar([cookie('session'), cookie('path', path='/api')], URL)
        request = urllib.request.Request(URL)
        jar.add_cookie_header(request)
        self.assertEqual(request.get_header('Cookie'), f'path={SYNTHETIC_SECRET}; session={SYNTHETIC_SECRET}')
        for url in (OTHER, 'http://' + HOST + '/api/activation', 'https://sub.' + HOST + '/api/activation'):
            request = urllib.request.Request(url)
            jar.add_cookie_header(request)
            self.assertIsNone(request.get_header('Cookie'))
        request = urllib.request.Request(ORIGIN + '/other')
        jar.add_cookie_header(request)
        self.assertEqual(request.get_header('Cookie'), f'session={SYNTHETIC_SECRET}')
        parent_jar = login._jar([cookie('parent', domain='.example.test')], URL)
        request = urllib.request.Request(URL)
        parent_jar.add_cookie_header(request)
        self.assertEqual(request.get_header('Cookie'), f'parent={SYNTHETIC_SECRET}')

    def test_fetcher_without_state_uses_existing_activation_fetcher(self):
        with patch.object(activation, '_fetch', return_value=(303, '', b'')) as plain_fetch, \
                patch.object(login, '_fetch_with_cookies') as cookie_fetch:
            self.assertEqual(login.AuthenticatedFetcher(self.home)(URL, 4096, role='public'), (303, '', b''))
        plain_fetch.assert_called_once_with(URL, 4096)
        cookie_fetch.assert_not_called()

    def test_exact_https_origin_including_port_and_new_login_state(self):
        response = (200, 'application/json', b'synthetic')
        with patch.object(state, 'seal', side_effect=fake_seal), \
                patch.object(activation, '_fetch', return_value=(303, '', b'')) as plain_fetch, \
                patch.object(login, '_fetch_with_cookies', return_value=(response, [])) as cookie_fetch:
            self.save([cookie(), cookie('parent', domain='.example.test')])
            fetcher = login.AuthenticatedFetcher(self.home)
            self.assertEqual(fetcher(URL, 4096, role='public'), response)
            self.assertEqual({row['domain'] for row in cookie_fetch.call_args.args[2]}, {HOST, '.example.test'})
            self.assertTrue(all(row['value'] == SYNTHETIC_SECRET for row in cookie_fetch.call_args.args[2]))
            for url in (OTHER, 'https://' + HOST + ':444/api/activation'):
                self.assertEqual(fetcher(url, 4096, role='public'), (303, '', b''))
            self.assertEqual(cookie_fetch.call_count, 1)
            self.assertEqual(plain_fetch.call_count, 2)
            with self.assertRaises(activation.ActivationError):
                fetcher('http://' + HOST + '/api/activation', 4096, role='public')
            self.save([cookie(value='second_synthetic_cookie')])
            fetcher(URL, 4096, role='public')
            self.assertEqual(cookie_fetch.call_args.args[2][0]['value'], 'second_synthetic_cookie')

    def test_same_origin_cookie_rotation_preserved_in_running_fetcher(self):
        response = (200, 'application/json', b'synthetic')
        with patch.object(state, 'seal', side_effect=fake_seal):
            self.save([cookie()])
            rotated = login._cookies([cookie(value='rotated_synthetic')], URL)
            fetcher = login.AuthenticatedFetcher(self.home)
            with patch.object(login, '_fetch_with_cookies', return_value=(response, rotated)) as fetch:
                fetcher(URL, 4096, role='public')
                fetcher(URL, 4096, role='public')
                self.assertEqual(fetch.call_args.args[2], rotated)

    def test_corrupt_private_state_does_not_send_or_expose_cookie(self):
        self.path.write_bytes(b'corrupt synthetic private data')
        with patch.object(state, 'seal', side_effect=fake_seal), \
                patch.object(activation, '_fetch') as plain_fetch, patch.object(login, '_fetch_with_cookies') as cookie_fetch:
            with self.assertRaises(activation.ActivationError) as caught:
                login.AuthenticatedFetcher(self.home)(URL, 4096, role='public')
            self.assertEqual(caught.exception.code, 'SSO_LOGIN_REQUIRED')
            plain_fetch.assert_not_called()
            cookie_fetch.assert_not_called()

    def test_https_fetch_uses_cookieprocessor_and_blocks_redirect(self):
        received = []

        def fake_opener(*handlers):
            processor = next(handler for handler in handlers if isinstance(handler, urllib.request.HTTPCookieProcessor))
            redirect = next(handler for handler in handlers if isinstance(handler, activation._NoRedirect))
            self.assertIsNone(redirect.redirect_request(None, None, 303, '', {}, OTHER))

            class Opener:
                def open(_, request, timeout):
                    processor.https_request(request)
                    received.append((request.full_url, request.get_header('Cookie')))
                    raise urllib.error.HTTPError(request.full_url, 303, 'redirect', {'Location': OTHER}, None)

            return Opener()

        with patch.object(urllib.request, 'build_opener', side_effect=fake_opener):
            result, _ = login._fetch_with_cookies(URL, 4096, [cookie()])
        self.assertEqual(result, (303, '', b''))
        self.assertEqual(received, [(URL, 'session=' + SYNTHETIC_SECRET)])

    def test_lan_never_reads_or_uses_auth_state_and_keeps_public_rotation(self):
        response = (200, 'application/json', b'synthetic')
        with patch.object(state, 'seal', side_effect=fake_seal):
            self.save([cookie(), cookie('parent', domain='.example.test')])
            rotated = login._cookies([cookie(value='rotated_synthetic')], URL)
            fetcher = login.AuthenticatedFetcher(self.home)
            with patch.object(login, '_fetch_with_cookies', return_value=(response, rotated)) as authenticated, \
                    patch.object(activation, '_fetch', return_value=response) as plain:
                fetcher(URL, 4096, role='public')
                with patch.object(login, '_read_auth', side_effect=AssertionError('LAN must not open auth state')) as read:
                    for lan_url in ('https://lan.example.test/api/activation', URL,
                                    'https://ACTIVATION.EXAMPLE.TEST:443/api/activation'):
                        self.assertEqual(fetcher(lan_url, 4096, role='lan'), response)
                    read.assert_not_called()
                self.assertEqual(plain.call_count, 3)
                self.assertEqual(authenticated.call_count, 1)
                fetcher(URL, 4096, role='public')
                self.assertEqual(authenticated.call_args.args[2], rotated)

    def test_public_expired_state_requires_manual_login_and_does_not_use_lan_cookie(self):
        with patch.object(state, 'seal', side_effect=fake_seal):
            expired = login._cookies([cookie()], URL)
            expired[0]['expires'] = int(time.time()) - 60
            login._save_auth(self.path, ORIGIN, expired)
            fetcher = login.AuthenticatedFetcher(self.home)
            with patch.object(activation, '_fetch', side_effect=activation.ActivationError('ACTIVATION_UNREACHABLE')) as plain, \
                    patch.object(login, '_fetch_with_cookies', return_value=((303, '', b''), [])) as public, \
                    patch.object(login, '_run_helper') as helper:
                manager = activation.ActivationManager(fetcher=fetcher, config={
                    'lan_activation_url': OTHER, 'public_activation_url': URL})
                with self.assertRaisesRegex(activation.ActivationError, '^SSO_LOGIN_REQUIRED$') as caught:
                    manager.get()
                self.assertEqual(caught.exception.route, 'public')
                plain.assert_called_once_with(OTHER, 4096)
                public.assert_called_once_with(URL, 4096, [])
                helper.assert_not_called()

    def test_public_origin_login_selection_rejects_ipv6_aliases_and_known_lan(self):
        config = {'lan_activation_url': 'https://[0:0:0:0:0:0:0:1]/api/activation', 'public_activation_url': URL}
        self.assertEqual(login.public_login_url(config), URL)
        for endpoint in ('https://[::1]:443/api/activation', activation.DEFAULT_LAN_ACTIVATION_URL):
            with self.assertRaisesRegex(activation.ActivationError, '^INVALID_PUBLIC_ACTIVATION_URL$'):
                login.public_login_url(config, endpoint)

    def test_cookie_fetch_preserves_tcp_reachability_and_tls_errors(self):
        fixtures = ((urllib.error.URLError(socket.gaierror('synthetic DNS')), 'ACTIVATION_UNREACHABLE'),
                    (activation.ActivationError('ACTIVATION_UNREACHABLE'), 'ACTIVATION_UNREACHABLE'),
                    (urllib.error.URLError(ssl.SSLCertVerificationError('synthetic cert')), 'TLS_VERIFY_FAILED'),
                    (TimeoutError('synthetic post-connect timeout'), 'ACTIVATION_UNAVAILABLE'))
        for failure, code in fixtures:
            class Opener:
                def open(self, request, timeout):
                    raise failure

            with patch.object(urllib.request, 'build_opener', return_value=Opener()):
                with self.assertRaisesRegex(activation.ActivationError, '^' + code + '$'):
                    login._fetch_with_cookies(URL, 4096, [cookie()])

    @unittest.skipUnless(os.name == 'nt', 'Explicit login is Windows DPAPI-backed')
    def test_cli_validates_both_activation_responses_before_private_save(self):
        body = encoded(fixture(int(time.time())))
        envelope = json.dumps({'ok': True, 'activation': base64.b64encode(body).decode('ascii'),
                               'cookies': [cookie(), cookie('provider', domain='sso.example.test')]}).encode()
        selected = login._cookies([cookie()], URL)
        with patch.object(state, 'seal', side_effect=fake_seal), \
                patch.object(login, '_run_helper', return_value=envelope) as helper, \
                patch.object(login, '_fetch_with_cookies', return_value=((200, 'application/json', body), selected)) as fetch:
            result = login.run_login(self.home, URL, {})
            _, saved = login._read_auth(self.path)
        helper.assert_called_once_with(self.home, URL, {})
        fetch.assert_called_once_with(URL, activation.MAX_RESPONSE, selected)
        self.assertEqual(result, {'authenticated': True, 'origin': ORIGIN})
        self.assertEqual(saved['cookies'], selected)
        self.assertNotIn(SYNTHETIC_SECRET.encode(), self.path.read_bytes())
        self.assertNotIn(SYNTHETIC_SECRET, repr(result))

    @unittest.skipUnless(os.name == 'nt', 'Explicit login is Windows DPAPI-backed')
    def test_unsuccessful_or_invalid_helper_never_saves_private_state(self):
        body = encoded(fixture(int(time.time())))
        accepted = json.dumps({'ok': True, 'activation': base64.b64encode(body).decode('ascii'), 'cookies': [cookie()]}).encode()
        invalid = json.dumps({'ok': True, 'activation': 'not-valid-base64', 'cookies': [cookie()]}).encode()
        declined = json.dumps({'ok': False, 'error': 'SSO_LOGIN_CANCELLED'}).encode()
        for envelope, code in ((accepted, 'SSO_LOGIN_REQUIRED'), (invalid, 'INVALID_ACTIVATION'), (declined, 'SSO_LOGIN_CANCELLED')):
            with patch.object(login, '_run_helper', return_value=envelope), \
                    patch.object(login, '_fetch_with_cookies', return_value=((303, '', b''), [])), \
                    patch.object(state, 'seal') as seal:
                with self.assertRaises(activation.ActivationError) as caught:
                    login.run_login(self.home, URL, {})
                self.assertEqual(caught.exception.code, code)
                self.assertNotIn(SYNTHETIC_SECRET, str(caught.exception))
                seal.assert_not_called()
                self.assertFalse(self.path.exists())

    @unittest.skipUnless(shutil.which('node'), 'Node is needed to check the isolated helper stream functions')
    def test_node_cookie_domain_and_bounded_stream_without_browser(self):
        helper_path = Path(login.runtime.ROOT) / 'login.cjs'
        script = r"""
const assert = require('node:assert/strict');
const { eligibleCookies, readActivation } = require(process.argv[1]);
const host = 'activation.example.test';
const origin = 'https://' + host;
const url = origin + '/api/activation';
const rows = ['activation.example.test', '.activation.example.test', '.example.test',
  'example.test', '.other.example.test', '.example.test.evil', '.evil-example.test', '..example.test', '.test',
  '.example.test\n', 'sso.example.test'].map(domain => ({ domain }));
assert.deepEqual(eligibleCookies(rows, host).map(row => row.domain), rows.slice(0, 3).map(row => row.domain));
assert.equal(eligibleCookies([{ domain: '.example.test' }], 'notexample.test').length, 0);
globalThis.location = { origin };
let calls = 0;
async function run() {
  const options = { url, origin, maximum: 4096, timeout: 1000 };
  globalThis.fetch = async (target, request) => {
    calls++;
    assert.equal(target, url);
    assert.equal(request.credentials, 'same-origin');
    assert.equal(request.redirect, 'manual');
    const body = new ReadableStream({ start(stream) {
      stream.enqueue(new Uint8Array(2048));
      stream.enqueue(new Uint8Array(2048));
      stream.close();
    } });
    return { status: 200, headers: new Headers({ 'Content-Type': 'application/json' }), body };
  };
  const result = await readActivation(options);
  assert.equal(result.bytes.length, 4096);
  globalThis.location = { origin: 'https://sso.example.test' };
  assert.equal(await readActivation(options), null);
  assert.equal(calls, 1);
  globalThis.location = { origin };
  let cancelled = false;
  globalThis.fetch = async () => ({ status: 200, headers: new Headers({ 'Content-Type': 'application/json' }),
    body: new ReadableStream({ pull(stream) { stream.enqueue(new Uint8Array(4096)); },
      cancel() { cancelled = true; } }) });
  assert.deepEqual(await readActivation(options), { error: 'INVALID_ACTIVATION' });
  assert.equal(cancelled, true);
  globalThis.fetch = async () => ({ status: 0, headers: new Headers(), body: null });
  assert.equal(await readActivation(options), null);
}
run().catch(error => { console.error(error); process.exitCode = 1; });
"""
        result = subprocess.run([shutil.which('node'), '-e', script, str(helper_path)], capture_output=True,
                                timeout=10, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', errors='replace'))

    @unittest.skipUnless(os.name == 'nt' and os.environ.get('LHOME_DEBUG_REAL_DPAPI_TEST') == '1',
                         'Run explicitly using current-user Windows DPAPI')
    def test_real_dpapi_roundtrip_of_synthetic_cookie(self):
        rows = [cookie(), cookie('parent', domain='.example.test')]
        self.save(rows)
        self.assertNotIn(SYNTHETIC_SECRET.encode(), self.path.read_bytes())
        self.assertEqual(login._read_auth(self.path)[1]['cookies'], login._cookies(rows, URL))


if __name__ == '__main__':
    unittest.main()
