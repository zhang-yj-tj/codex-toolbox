"""Validate activation and local bridge binding without making any requests."""

import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

PLUGIN = Path(__file__).resolve().parents[1] / 'plugins/lhomedesk-debug'
sys.path.insert(0, str(PLUGIN))
from remotedebug.activation import (ActivationError, ActivationManager, Bridge, RELEASE_PUBLIC_KEY,
                                    MAX_RESPONSE, parse_activation, validate_activation_url)
from remotedebug.state import PrivateConfig, StateError, dpapi, plain


NOW = 2_000_000_000
SITE = 'https://activation.example.test/'
SIGNAL = 'wss://activation.example.test/signal'
URL = SITE + 'api/activation'


def fixture(now=NOW):
    expires = now + 3600
    identity = '00' * 16
    return {
        'version': 1, 'activated': True, 'issued_at': now, 'expires_at': expires,
        'refresh_after_seconds': 1800, 'website_url': SITE, 'signal_url': SIGNAL,
        'passwordless_remote_control': True,
        'updates': {'full_url': SITE + 'update/full', 'lite_url': SITE + 'update/lite',
                    'release_signing': {'algorithm': 'Ed25519', 'public_key_hex': RELEASE_PUBLIC_KEY,
                                        'trust': 'client_pinned_key_required'}},
        'ice': {'version': 1, 'id': identity, 'expires_at': expires, 'servers': [
            {'urls': ['stun:relay.example.test:3478']},
            {'urls': ['turn:relay.example.test:3478?transport=udp',
                      'turn:relay.example.test:3478?transport=tcp'],
             'username': f'{expires}:{identity}', 'credential': base64.b64encode(b'x' * 20).decode('ascii'),
             'expires_at': expires}]}}


def encoded(value):
    return json.dumps(value, separators=(',', ':')).encode('utf-8')


class Fetcher:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def __call__(self, url, maximum):
        self.calls.append((url, maximum))
        return self.response


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.payload = fixture()
        self.fetcher = Fetcher((200, 'application/json; charset=utf-8', encoded(self.payload)))
        self.now = NOW
        self.manager = ActivationManager(self.fetcher, lambda: self.now)

    def test_valid_payload_and_private_status(self):
        result = self.manager.activate(URL)
        self.assertEqual(self.fetcher.calls, [(URL, MAX_RESPONSE)])
        self.assertEqual(result, self.manager.status())
        self.assertTrue(result['activated'])
        self.assertNotIn(SITE, json.dumps(result))
        self.assertNotIn(self.payload['ice']['servers'][1]['credential'], json.dumps(result))
        internal = self.manager.get()
        self.assertEqual(internal, self.payload)
        internal['ice'].clear()
        self.assertEqual(self.manager.get(), self.payload)
        self.assertEqual(len(self.fetcher.calls), 1)

    def test_invalid_url_is_rejected_before_request(self):
        for url in ('http://activation.example.test/api/activation', URL + '?private=value',
                    URL + '#x', 'https://@activation.example.test/api/activation',
                    SITE, URL.replace('/api/', '/%61pi/'), URL.replace('/', '\\', 1)):
            with self.subTest(url=url), self.assertRaisesRegex(ActivationError, 'INVALID_ACTIVATION_URL'):
                validate_activation_url(url)
        self.assertEqual(self.fetcher.calls, [])

    def test_payload_constraints(self):
        cases = []
        for key, value in [('version', True), ('activated', 1), ('issued_at', NOW + 600),
                           ('expires_at', NOW + 3601), ('refresh_after_seconds', 3600),
                           ('passwordless_remote_control', 1), ('signal_url', 'wss://other.example.test/signal'),
                           ('website_url', SITE + '?sensitive=x')]:
            payload = fixture()
            payload[key] = value
            cases.append(encoded(payload))
        payload = fixture()
        payload['ice']['servers'][1]['credential'] = 'bad'
        cases.append(encoded(payload))
        payload = fixture()
        payload['ice']['servers'][1]['urls'] += ['turn:relay.example.test:3478?transport=udp&other=1']
        cases.append(encoded(payload))
        payload = fixture()
        payload['ice']['servers'][1]['username'] = 'unbound:username'
        cases.append(encoded(payload))
        cases += [encoded(fixture()) + b' ' * MAX_RESPONSE,
                  encoded(fixture()).replace(b'"version":1', b'"version":1,"version":1', 1),
                  encoded(fixture()).replace(b'"version":1', b'"version":NaN', 1)]
        for raw in cases:
            with self.subTest(size=len(raw)), self.assertRaisesRegex(ActivationError, '^INVALID_ACTIVATION$'):
                parse_activation(raw, NOW)
        self.assertRaises(ActivationError, parse_activation, encoded(fixture()), NOW + 3600)

    def test_changed_release_root_rejected(self):
        self.payload['updates']['release_signing']['public_key_hex'] = 'ab' * 32
        with self.assertRaisesRegex(ActivationError, '^RELEASE_TRUST_MISMATCH$'):
            parse_activation(encoded(self.payload), NOW)

    def test_sso_and_wrong_content_keep_existing_cache(self):
        self.manager.activate(URL)
        self.fetcher.response = (303, 'text/html', b'example-private-location')
        with self.assertRaisesRegex(ActivationError, '^SSO_LOGIN_REQUIRED$'):
            self.manager.activate('https://other.example.test/api/activation')
        self.fetcher.response = (200, 'text/html', b'example-private-login-page')
        with self.assertRaisesRegex(ActivationError, '^INVALID_ACTIVATION_CONTENT_TYPE$'):
            self.manager.activate(URL)
        self.assertEqual(self.manager.get(), self.payload)
        self.assertTrue(self.manager.status()['activated'])

    def test_staged_candidate_does_not_change_live_activation_until_adopted(self):
        self.manager.activate(URL)
        other_site = 'https://other.example.test/'
        other_url = other_site + 'api/activation'
        fresh = fixture(self.now + 1)
        fresh['website_url'] = other_site
        fresh['signal_url'] = 'wss://other.example.test/signal'
        fresh['updates']['full_url'] = other_site + 'update/full'
        fresh['updates']['lite_url'] = other_site + 'update/lite'
        self.fetcher.response = (200, 'application/json', b'invalid')
        with self.assertRaisesRegex(ActivationError, '^INVALID_ACTIVATION$'):
            self.manager.stage(other_url)
        self.assertEqual(self.manager.get(), self.payload)
        self.fetcher.response = (200, 'application/json', encoded(fresh))
        candidate = self.manager.stage(other_url)
        self.assertEqual(candidate.get(), fresh)
        self.assertEqual(self.manager.get(), self.payload)
        self.assertEqual(self.manager.status()['expires_at'], self.payload['expires_at'])
        self.assertTrue(self.manager.adopt(candidate)['activated'])
        self.assertEqual(self.manager.get(), fresh)
        self.assertEqual(self.manager.status()['expires_at'], fresh['expires_at'])
        self.assertEqual([url for url, _ in self.fetcher.calls], [URL, other_url, other_url])

    def test_refresh_retains_old_until_expiry_then_fails_closed(self):
        self.manager.activate(URL)
        self.now += 1800
        self.fetcher.response = (200, 'application/json', b'not-json')
        self.assertEqual(self.manager.get(), self.payload)
        self.now += 1800
        with self.assertRaisesRegex(ActivationError, '^INVALID_ACTIVATION$'):
            self.manager.get()
        self.assertEqual(self.manager.status(), {'activated': False})
        fresh = fixture(self.now)
        self.fetcher.response = (200, 'application/json', encoded(fresh))
        self.assertEqual(self.manager.get(), fresh)


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.config = {'signalingUrl': SIGNAL, 'localDeviceId': '123456789',
                       'localDeviceName': 'fixture-device-name', 'passwordless': True}
        self.marker = b'LHomeDesk local client v2\n'
        self.calls = []
        self.raw_config = None

    def fetch(self, url, maximum):
        self.calls.append((url, maximum))
        if url.endswith('/identity'):
            return 200, 'text/plain', self.marker
        return 200, 'text/javascript', (self.raw_config if self.raw_config is not None else
                                        b'window.CROSSDESK_CONFIG=' + encoded(self.config) + b';')

    def test_validated_exact_target_and_no_local_details(self):
        result = Bridge(self.fetch).validate(SIGNAL, True)
        self.assertEqual(result, {'ready': True, 'controller_identity': hashlib.sha256(b'123456789').hexdigest()})
        self.assertEqual([url for url, _ in self.calls], ['http://127.0.0.1:19192/identity',
                                                        'http://127.0.0.1:19192/web/lhome-config.js'])
        self.assertNotIn(self.config['localDeviceName'], str(result))
        self.assertNotIn(SIGNAL, str(result))

    def test_identity_signal_policy_and_script_rejection(self):
        bridge = Bridge(self.fetch)
        self.config['signalingUrl'] = 'wss://somewhere.example.test/signal'
        with self.assertRaisesRegex(ActivationError, '^BRIDGE_SIGNAL_MISMATCH$'):
            bridge.validate(SIGNAL, True)
        self.config['signalingUrl'] = SIGNAL
        self.config['passwordless'] = False
        with self.assertRaisesRegex(ActivationError, '^BRIDGE_POLICY_MISMATCH$'):
            bridge.validate(SIGNAL, True)
        with self.assertRaisesRegex(ActivationError, '^PASSWORDLESS_REQUIRED$'):
            bridge.validate(SIGNAL, False)
        self.raw_config = b'window.CROSSDESK_CONFIG={};alert(1);'
        with self.assertRaisesRegex(ActivationError, '^BRIDGE_INVALID_CONFIG$'):
            bridge.validate(SIGNAL, True)
        self.marker = b'LHomeDesk local client lite\n'
        with self.assertRaisesRegex(ActivationError, '^BRIDGE_IDENTITY_MISMATCH$'):
            bridge.validate(SIGNAL, True)


class PrivateConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='lhomedesk-test-')
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'private-config.dpapi'

    def test_config_payload_allowlist(self):
        private = PrivateConfig(self.path)
        self.assertEqual(private.load(), {})
        with self.assertRaisesRegex(StateError, '^INVALID_PRIVATE_CONFIG$'):
            private.save({'activation_url': URL, 'ice': fixture()['ice']})
        self.assertFalse(self.path.exists())
        with self.assertRaises(StateError):
            private.save({'browser_path': '../relative.exe'})

    def test_current_user_dpapi_and_first_write(self):
        if os.name != 'nt':
            self.skipTest('Current-user DPAPI is available only on Windows')
        try:
            dpapi(b'test')
        except StateError:
            self.skipTest('Current-user DPAPI unavailable in this test host')
        private = PrivateConfig(self.path)
        private.save({'activation_url': URL})
        self.assertNotIn(URL.encode(), self.path.read_bytes())
        self.assertEqual(private.load(), {'activation_url': URL})
        private.save({'activation_url': 'https://other.example.test/api/activation'})
        self.assertEqual(private.load(), {'activation_url': 'https://other.example.test/api/activation'})

    def test_no_plaintext_fallback(self):
        private = PrivateConfig(self.path)
        with patch('remotedebug.state.dpapi', side_effect=StateError('DPAPI_UNAVAILABLE')):
            with self.assertRaisesRegex(StateError, '^DPAPI_UNAVAILABLE$'):
                private.save({'activation_url': URL})
        self.assertFalse(self.path.exists())

    def test_atomic_write_preserves_previous_config_on_replacement_failure(self):
        # Mock the unavailable platform facility for the filesystem-only test.
        def fixture_protection(data, decrypt=False):
            return data[8:][::-1] if decrypt else b'fixture:' + data[::-1]

        private = PrivateConfig(self.path)
        with patch('remotedebug.state.dpapi', side_effect=fixture_protection):
            private.save({'activation_url': URL})
            first = self.path.read_bytes()
            self.assertEqual(private.load(), {'activation_url': URL})
            with patch('remotedebug.state.os.replace', side_effect=OSError('fixture')):
                with self.assertRaisesRegex(StateError, '^CONFIG_WRITE_FAILED$'):
                    private.save({'activation_url': 'https://other.example.test/api/activation'})
            self.assertEqual(self.path.read_bytes(), first)
            self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_hard_links_rejected(self):
        src = Path(self.tmp.name) / 'source'
        src.write_bytes(b'test')
        try:
            os.link(src, self.path)
        except OSError:
            self.skipTest('Hard links unavailable on this filesystem')
        with self.assertRaisesRegex(StateError, '^INVALID_PRIVATE_PATH$'):
            plain(self.path)


if __name__ == '__main__':
    unittest.main()
