"""Regression coverage for safe Chrome registration diagnosis and fresh-source behavior."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugins/isolated-browser'))
from browserkit import auth, chrome_load, native
from browserkit.state import lease


@unittest.skipUnless(os.name == 'nt', 'current-user Chrome registration is Windows-only')
class ChromeRegistrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='chrome-registration-')
        self.addCleanup(temporary.cleanup)
        self.local = Path(temporary.name)
        self.package = self.local / 'codex/plugins/cache/codex-toolbox/isolated-browser/0.1.9'
        self.package.mkdir(parents=True)
        self.old = self.package.parent / '0.1.7/extension'
        self.prepared = self.local / 'private/native-messaging/extensions/persistent/chromium'
        self.prepared.mkdir(parents=True)
        self.manifest(self.prepared)
        self.data = self.local / 'Google/Chrome/User Data'
        self.profile = self.data / 'Default'
        self.profile.mkdir(parents=True)
        self.extension_id = 'a' * 32
        self.enterContext(fixture_env({'LOCALAPPDATA': str(self.local)}))
        self.write_state({'Default': {}}, ['Default'])
        self.write_entry(self.old)

    def manifest(self, directory):
        (directory / 'manifest.json').write_text('{}', encoding='utf-8')

    def write_json(self, path, value):
        path.write_text(json.dumps(value), encoding='utf-8')

    def write_state(self, profiles, active=None):
        state = {'info_cache': profiles}
        if active is not None:
            state['last_active_profiles'] = active
        self.write_json(self.data / 'Local State', {'profile': state})

    def write_entry(self, path, *, location=4, filename='Secure Preferences'):
        self.write_json(self.profile / filename, {'extensions': {'settings': {
            self.extension_id: {'location': location, 'path': str(path)}}}})

    def inspect(self):
        return chrome_load.inspect_chrome_registration(self.package, self.prepared, self.extension_id)

    def test_distinguishes_prepared_directory_from_missing_registration(self):
        observed = self.inspect()
        self.assertEqual(observed, {'state': chrome_load.MISSING, 'profile_count': 1, 'evidence': 'chrome_preferences',
                                    'source_binding_verified': False, 'path_kind': 'versioned_plugin_cache',
                                    'cache_version': '0.1.7', 'directory_exists': False, 'manifest_exists': False})
        self.assertTrue((self.prepared / 'manifest.json').is_file())
        self.old.mkdir(parents=True)
        self.assertTrue(self.inspect()['directory_exists'])
        self.assertEqual(self.inspect()['state'], chrome_load.MISSING)
        self.manifest(self.old)
        self.assertEqual(self.inspect()['state'], 'cached_path_present')
        self.write_entry(self.prepared)
        self.assertEqual(self.inspect()['state'], 'persistent_path_present')
        self.assertNotIn(str(self.local), json.dumps(self.inspect(), ensure_ascii=False))

    def test_only_merges_direct_matching_metadata_from_both_files(self):
        self.write_json(self.profile / 'Secure Preferences', {'extensions': {'settings': {
            self.extension_id: {'location': 4}}}})
        self.write_json(self.profile / 'Preferences', {'extensions': {'settings': {
            self.extension_id: {'path': str(self.old)}}}})
        self.assertEqual(self.inspect()['state'], chrome_load.MISSING)
        self.write_entry(self.prepared, filename='Preferences')
        self.write_entry(self.old)
        self.assertEqual(self.inspect()['state'], 'unknown')
        (self.profile / 'Preferences').unlink()
        self.write_json(self.profile / 'Secure Preferences', {'nested': {
            self.extension_id: {'location': 4, 'path': str(self.old)}}})
        self.assertEqual(self.inspect()['state'], 'unknown')
        (self.profile / 'Secure Preferences').write_text('{"extensions":{},"extensions":{}}', encoding='utf-8')
        self.assertEqual(self.inspect()['state'], 'unknown')

    def test_non_unpackable_or_unreviewed_paths_are_never_probed(self):
        self.write_entry(self.old, location=1)
        self.assertEqual(self.inspect()['state'], 'unknown')
        values = ('relative/extension', r'\\server\share\extension', r'\\?\C:\invalid\extension',
                  str(self.old) + ':stream', str(self.old.parent / '..' / '0.1.7/extension'),
                  str(self.local / 'other/codex-toolbox/isolated-browser/0.1.7/extension'),
                  str(self.old).replace('0.1.7', '0.1.7x'), str(self.old).replace('extension', 'other'))
        for value in values:
            with self.subTest(value=value):
                self.write_entry(value)
                with patch.object(chrome_load, 'local_state', wraps=chrome_load.local_state) as inspected:
                    result = self.inspect()
                self.assertEqual(result['state'], 'unknown')
                self.assertTrue(all(self.data in call.args[0].parents for call in inspected.call_args_list))

    def test_ambiguous_profiles_invalid_preferences_and_size_limit_stay_unknown(self):
        for profiles, active in (({'Default': {}, 'Profile 1': {}}, ['Default']),
                                 ({'../../foreign': {}}, None), ({'Default': {}}, ['Profile 1']),
                                 ({'Default': None}, ['Default']),
                                 ({f'Profile {i}': {} for i in range(20)}, None)):
            with self.subTest(profiles=len(profiles)):
                self.write_state(profiles, active)
                self.assertEqual(self.inspect()['state'], 'unknown')
        self.write_state({'Default': {}}, ['Default'])
        (self.profile / 'Preferences').write_text('not a JSON file', encoding='utf-8')
        self.assertEqual(self.inspect()['state'], 'unknown')
        (self.profile / 'Preferences').unlink()
        with patch.object(chrome_load, 'MAX_PREFERENCE_BYTES', 10):
            self.assertEqual(self.inspect()['state'], 'unknown')
        (self.profile / 'Secure Preferences').unlink()
        self.assertEqual(self.inspect()['state'], 'unknown')

    def test_link_and_access_failures_cannot_be_called_missing(self):
        self.old.mkdir(parents=True)
        original = Path.lstat
        for target in (self.profile, self.old.parent, self.old):
            def linked(path, *args, **kwargs):
                if path == target:
                    return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
                return original(path, *args, **kwargs)
            with patch.object(Path, 'lstat', linked):
                self.assertEqual(self.inspect()['state'], 'unknown')
        def denied(path, *args, **kwargs):
            if path == self.old:
                raise PermissionError('fixture')
            return original(path, *args, **kwargs)
        with patch.object(Path, 'lstat', denied):
            self.assertEqual(self.inspect()['state'], 'unknown')

    def test_no_personal_preferences_from_source_checkout_or_unselected_browser(self):
        with patch.object(chrome_load, 'preferences', side_effect=AssertionError('must not inspect')):
            self.assertEqual(chrome_load.inspect_chrome_registration(ROOT, self.prepared, self.extension_id)['state'], 'unknown')
            self.assertIsNone(native.chrome_extension_load(self.local / 'not-selected'))

    def test_edge_standard_profile_and_retained_chromium_copy_are_only_static_observations(self):
        edge_data = self.local / 'Microsoft/Edge/User Data'
        edge_data.parent.mkdir(parents=True)
        self.data.rename(edge_data)
        self.data = edge_data
        self.profile = edge_data / 'Default'
        self.prepared = self.prepared.parent.parent / ('0.1.4-' + 'a' * 64) / 'chromium'
        self.prepared.mkdir(parents=True)
        self.manifest(self.prepared)
        retained = self.prepared.parent.parent / ('0.1.3-' + 'b' * 64) / 'chromium'
        retained.mkdir(parents=True)
        self.write_json(retained / 'manifest.json', {'version': '0.1.3'})
        self.write_entry(retained)
        result = chrome_load.inspect_chromium_registration(self.package, self.prepared, self.extension_id, browser='edge')
        self.assertEqual(result['state'], 'persistent_path_present')
        self.assertEqual(result['path_kind'], 'retained_persistent')
        self.assertEqual(result['registered_extension_version'], '0.1.3')
        self.assertNotIn(str(self.local), json.dumps(result))
        self.assertEqual(result['evidence'], 'edge_preferences')
        self.assertFalse(result['source_binding_verified'])
        self.write_json(retained / 'manifest.json', {'version': '0.1.5'})
        mismatch = chrome_load.inspect_chromium_registration(self.package, self.prepared, self.extension_id, browser='edge')
        self.assertNotIn('registered_extension_version', mismatch)
        self.write_entry(self.prepared)
        self.write_json(self.prepared / 'manifest.json', {'version': '0.1.4'})
        matching = chrome_load.inspect_chromium_registration(self.package, self.prepared, self.extension_id, browser='edge')
        self.assertEqual(matching['registered_extension_version'], '0.1.4')
        self.assertEqual(matching['path_kind'], 'prepared_persistent')
        self.assertEqual(self.inspect()['state'], 'unknown')
        self.write_entry(self.old)
        result = chrome_load.inspect_chromium_registration(self.package, self.prepared, self.extension_id, browser='edge')
        self.assertEqual(result['state'], chrome_load.MISSING)
        self.assertEqual(result['evidence'], 'edge_preferences')
        self.write_entry(retained)
        (retained / 'manifest.json').unlink()
        result = chrome_load.inspect_chromium_registration(self.package, self.prepared, self.extension_id, browser='edge')
        self.assertEqual(result['state'], 'unknown')
        self.assertFalse(result['manifest_exists'])


class ChromeRefreshHintTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='chrome-refresh-hint-')
        self.addCleanup(temporary.cleanup)
        # This logic fixture contains no credentials and leaves the production
        # DPAPI implementation and separate authenticated tests untouched.
        seal = patch.object(auth, 'seal', side_effect=lambda raw, label, decrypt=False: raw)
        seal.start()
        self.addCleanup(seal.stop)
        self.sources = auth.Sources(temporary.name)
        self.origin = 'chrome-extension://' + 'a' * 32
        self.entry = self.sources.create('Fixture', native={'browser': 'chrome', 'origin': self.origin})
        self.entry.update(synced_at=time.time() - 900, pending_since=int((time.time() - 100) * 1000),
                          last_issued_at=int((time.time() - 900) * 1000), revision=7, pending=True)
        self.sources.save(self.entry)
        ensure = patch.object(auth, 'ensure', return_value={})
        ensure.start()
        self.addCleanup(ensure.stop)

    def test_real_timeout_has_safe_hint_and_preserves_snapshot(self):
        with patch.object(native, 'chrome_extension_load', return_value={'state': chrome_load.MISSING}) as diagnostic:
            with self.assertRaisesRegex(ValueError, 'LOGIN_SOURCE_REFRESH_TIMEOUT:.*' + chrome_load.MISSING_HINT):
                self.sources.refresh(self.entry['id'], timeout=.04)
        diagnostic.assert_called_once_with(self.sources.home)
        actual = self.sources.snapshot(self.entry['id'])
        self.assertEqual(actual['revision'], 7)
        self.assertEqual(actual['last_issued_at'], self.entry['last_issued_at'])
        self.assertEqual(actual['cookies'], self.entry['cookies'])
        self.assertGreater(actual['pending_since'], self.entry['pending_since'])

    def test_old_timeout_and_missing_default_profile_cannot_block_fresh_custom_source(self):
        ident = self.entry['id']
        with patch.object(native, 'chrome_extension_load', return_value={'state': chrome_load.MISSING}) as diagnostic:
            with ThreadPoolExecutor(1) as pool:
                pending = pool.submit(self.sources.refresh, ident, 2)
                deadline = time.monotonic() + 1
                while self.sources.load(ident)['pending_since'] <= self.entry['pending_since']:
                    if time.monotonic() >= deadline:
                        self.fail('Refresh did not request a new snapshot')
                    time.sleep(.01)
                with lease(self.sources.home, 'sources'):
                    value = self.sources.load(ident)
                    auth.accept_snapshot(value, {'request_nonce': '1' * 32, 'issued_at': value['pending_since'] + 1,
                                                'cookies': []}, self.origin)
                    self.sources.save(value)
                self.assertEqual(pending.result(3)['revision'], 8)
            diagnostic.assert_not_called()
        self.assertFalse(self.sources.metadata(self.sources.load(ident))['pending'])

    def test_unknown_diagnostic_keeps_normal_timeout(self):
        with patch.object(native, 'chrome_extension_load', return_value={'state': 'unknown'}):
            with self.assertRaisesRegex(ValueError, '^LOGIN_SOURCE_REFRESH_TIMEOUT:') as error:
                self.sources.refresh(self.entry['id'], timeout=.04)
        self.assertNotIn(chrome_load.MISSING_HINT, str(error.exception))

    def test_new_revision_during_diagnosis_is_accepted(self):
        ident = self.entry['id']
        def during_read(_home):
            with lease(self.sources.home, 'sources'):
                value = self.sources.load(ident)
                auth.accept_snapshot(value, {'request_nonce': '1' * 32, 'issued_at': value['pending_since'] + 1,
                                            'cookies': []}, self.origin)
                self.sources.save(value)
            return {'state': 'unknown'}
        with patch.object(native, 'chrome_extension_load', side_effect=during_read):
            self.assertEqual(self.sources.refresh(ident, timeout=.04)['revision'], 8)


class ChromeOnboardingDiagnosticsTests(unittest.TestCase):
    def test_existing_state_values_distinguish_stale_pending_and_recent_success(self):
        with tempfile.TemporaryDirectory(prefix='chrome-onboarding-') as home:
            row = {'id': 'a' * 32, 'label': 'fixture', 'browser': 'chrome', 'enabled': True,
                   'synced_at': 123, 'cookie_count': 1, 'revision': 1,
                   'last_success_age_seconds': 900, 'pending_age_seconds': 100}
            browsers = [{'id': 'chrome', 'installed': True, 'supported': True}]
            record = {'namespace': native.HOST_NAMESPACE}
            observation = {'state': chrome_load.MISSING, 'source_binding_verified': False}
            with (patch.object(native, 'detected_browsers', return_value=browsers),
                  patch.object(native, 'config', return_value={'browsers': {'chrome': record}}),
                  patch.object(native, 'registration_diagnostic', return_value='ready'),
                  patch.object(native, 'ready_extension', return_value='synthetic-persistent-path'),
                  patch.object(native.Sources, 'list', return_value=[row]),
                  patch.object(native, 'chrome_extension_load', return_value=observation)):
                stale = native.onboarding_status(home, registry=object())
                self.assertEqual(stale['state'], 'awaiting_extension')
                self.assertTrue(stale['manual_install_required'])
                self.assertEqual(stale['connected_sources_count'], 1)
                self.assertFalse(stale['verification_ready'])
                self.assertEqual(stale['detected_browsers'][0]['extension_load'], observation)
                self.assertEqual(stale['detected_browsers'][0]['extension_path'], 'synthetic-persistent-path')
                row.update(last_success_age_seconds=0, pending_age_seconds=None)
                recent = native.onboarding_status(home, registry=object())
                self.assertEqual(recent['state'], 'ready')
                self.assertFalse(recent['manual_install_required'])
                self.assertEqual(recent['detected_browsers'][0]['extension_load'], observation)


if __name__ == '__main__':
    unittest.main()
