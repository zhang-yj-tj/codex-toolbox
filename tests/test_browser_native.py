"""Native onboarding uses temporary homes and an in-memory current-user registry."""
import io
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import uuid

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/isolated-browser'
sys.path.insert(0, str(PLUGIN))
from browserkit import desktop_registry, native, native_verify
from browserkit.auth import Sources


class MemoryRegistry:
    def __init__(self):
        self.values = {}
        self.writes = 0

    def get(self, key):
        return self.values.get(key, [])

    def set(self, key, value):
        self.values[key] = [value, value]
        self.writes += 1


def browser_fixture():
    return [{'id': browser, 'display_name': name, 'installed': True, 'supported': browser in native.selectable_browsers(),
             'executable': str(Path(sys.executable).resolve()), 'extension_path': None, 'install_instructions': ''}
            for browser, (name, _, _, _) in native.BROWSERS.items()]


def native_frame(value):
    data = json.dumps(value).encode('utf-8')
    return struct.pack('<I', len(data)) + data


def decode_frame(raw):
    size, = struct.unpack('<I', raw[:4])
    if size != len(raw) - 4:
        raise AssertionError('Unexpected native frame length')
    return json.loads(raw[4:])


class NativeOnboardingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='browser-native-')
        def cleanup():
            # An exited .NET image can remain briefly locked by Windows or a
            # scanner. Retry only this owned fixture; never ignore a failure.
            deadline = time.monotonic() + 3
            while True:
                try:
                    self.tmp.cleanup()
                    return
                except PermissionError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(.05)
        self.addCleanup(cleanup)
        self.home = Path(self.tmp.name) / 'private'
        self.registry = MemoryRegistry()
        self.detect_browsers = native.detected_browsers
        patcher = patch.object(native, 'detected_browsers', side_effect=browser_fixture)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.compile_count = 0

    def compile_fixture(self, path, **_):
        self.compile_count += 1
        native.atomic(path, ('synthetic launcher ' + str(self.compile_count)).encode())

    def prepare(self, *browsers):
        with patch.object(native, 'compile_launcher', side_effect=self.compile_fixture):
            return native.prepare_native(self.home, list(browsers), registry=self.registry)

    def request(self, *, origin=None, instance=None, stamp=None):
        return {'type': 'connect', 'protocol': 1, 'instance_id': instance or str(uuid.uuid4()),
                'origin': origin or 'chrome-extension://' + native.extension_id(),
                'issued_at': stamp if stamp is not None else int(time.time() * 1000)}

    def connect(self, browser, request, caller=None):
        record = native.config(self.home)['browsers'][browser]
        if caller is None:
            caller = [request['origin'] + '/', '--parent-window=0']
        return native.connection(self.home, browser, native.HOST_NAMESPACE, record['stamp'], caller, request)

    def test_selection_is_read_only_until_prepared_and_registration_is_idempotent(self):
        fresh = native.onboarding_status(self.home, registry=self.registry)
        self.assertEqual(fresh['state'], 'selection_required')
        self.assertFalse(self.home.exists())
        result = self.prepare('chrome')
        self.assertTrue(result['results'][0]['registered'])
        self.assertEqual(result['selected_browsers'], ['chrome'])
        self.assertEqual(result['state'], 'awaiting_extension')
        self.assertTrue(result['manual_install_required'])
        self.assertEqual(set(self.registry.values), {native.registry_key('chrome')})
        chrome = next(row for row in result['detected_browsers'] if row['id'] == 'chrome')
        target = Path(chrome['extension_path'])
        self.assertTrue(target.is_relative_to(self.home.resolve()))
        self.assertEqual((target / 'manifest.json').read_bytes(), (PLUGIN / 'extension/manifest.json').read_bytes())
        manifest = native.read(native.manifest_path(self.home, 'chrome', native.HOST_NAMESPACE))
        self.assertEqual(manifest['allowed_origins'], ['chrome-extension://' + native.extension_id() + '/'])
        self.assertEqual(self.prepare('chrome')['results'], [{'browser': 'chrome', 'registered': True}])
        self.assertEqual(self.compile_count, 1)
        self.assertEqual(self.registry.writes, 1)

    def test_first_connection_distinguishes_registered_and_prepared_extension_versions(self):
        prepared = self.prepare('edge')['extension_version']
        diagnostic = {'state': 'persistent_path_present', 'path_kind': 'retained_persistent',
                      'registered_extension_version': '0.1.4', 'source_binding_verified': False}
        with patch.object(native, 'chromium_extension_load', return_value=diagnostic):
            result = native.onboarding_status(self.home, registry=self.registry)
            edge = next(row for row in result['detected_browsers'] if row['id'] == 'edge')
            self.assertEqual(edge['prepared_extension_version'], prepared)
            self.assertEqual(result['state'], 'awaiting_extension')
            self.assertIn('edge://extensions', result['next_action'])
            self.assertIn('0.1.4', result['next_action'])
            self.assertIn(prepared, result['next_action'])
            self.assertNotIn(str(self.home), result['next_action'])
            existing = [{'browser': 'edge', 'enabled': True, 'synced_at': time.time()}]
            with patch.object(native.Sources, 'list', return_value=existing), \
                    patch.object(native_verify, 'verification_status', return_value={'verification_ready': False}):
                result = native.onboarding_status(self.home, registry=self.registry)
                self.assertEqual(result['state'], 'ready')
                self.assertNotIn('edge://extensions', result['next_action'])
            for version in (prepared, '1.0.0', None):
                diagnostic['registered_extension_version'] = version
                result = native.onboarding_status(self.home, registry=self.registry)
                self.assertNotIn('edge://extensions', result['next_action'])

    def test_external_registration_is_not_replaced(self):
        key = native.registry_key('edge')
        self.registry.values[key] = [r'C:\other\native-host.json']
        result = self.prepare('edge')
        self.assertEqual(result['results'][0]['error'], 'NATIVE_REGISTRATION_CONFLICT')
        self.assertEqual(self.registry.values[key], [r'C:\other\native-host.json'])
        self.assertEqual(self.registry.writes, 0)

    def test_packaged_registration_detects_desktop_gap_and_repairs_once(self):
        self.prepare('edge')
        key = native.registry_key('edge')
        state = {'value':'missing', 'writes':0}
        def desktop(item, manifest, *, prepare=False):
            self.assertEqual(item, key)
            if prepare:
                self.assertTrue(native.owned_manifest(manifest, 'edge', native.HOST_NAMESPACE))
                state.update(value='registered', writes=state['writes']+1)
            return state['value']
        self.registry.desktop = desktop
        status = native.onboarding_status(self.home, registry=self.registry)
        edge = next(row for row in status['detected_browsers'] if row['id']=='edge')
        self.assertEqual(edge['native_diagnostic'], 'desktop_registration_missing')
        self.assertFalse(edge['native_ready'])
        self.assertTrue(status['preparation_required'])
        self.assertEqual(state['writes'], 0)
        for _ in range(2):
            fixed = self.prepare('edge')
            self.assertEqual(fixed['ready_browsers'], ['edge'])
            self.assertEqual(fixed['results'], [{'browser':'edge', 'registered':True}])
        self.assertEqual(state['writes'], 1)
        self.assertEqual(self.registry.writes, 1)
        self.assertEqual(self.compile_count, 1)

    def test_desktop_conflict_failure_and_unknown_do_not_claim_ready(self):
        for status, code in [('conflict', 'NATIVE_REGISTRATION_CONFLICT'),
                             ('unreadable', 'NATIVE_DESKTOP_REGISTRATION_UNREADABLE'),
                             ('unexpected', 'NATIVE_DESKTOP_REGISTRATION_UNREADABLE')]:
            self.registry.desktop = lambda *_, **kw: status
            self.assertEqual(self.prepare('edge')['results'][0]['error'], code)
            self.assertEqual(self.registry.writes, 0)
            self.assertEqual(self.compile_count, 0)
        self.registry.desktop = lambda *_, prepare=False: 'unreadable' if prepare else 'missing'
        result = self.prepare('edge')
        self.assertFalse(result['results'][0]['registered'])
        self.assertFalse(result['ready_browsers'])
        self.assertFalse(native.config(self.home)['browsers'])

    def test_desktop_check_scopes_keys_and_never_interpolates_paths(self):
        from pathlib import PureWindowsPath
        local = PureWindowsPath('C:/fixture/profile/AppData/Local')
        home = local / 'Packages/Example_123/LocalCache/Local/测试&name'
        self.assertTrue(desktop_registry.package_home(home))
        self.assertFalse(desktop_registry.package_home(local / 'Example'))
        folder = home/'native-messaging'/native.HOST_NAMESPACE/'edge'
        manifest = folder/'host-manifest.json'
        key = native.registry_key('edge')
        with patch.object(desktop_registry, 'system_shell', return_value='powershell.exe'), \
                patch.object(subprocess, 'CREATE_NO_WINDOW', 0x08000000, create=True), \
                patch.object(subprocess, 'run') as run:
            for invalid in [key+'2', key.replace('Edge','Chrome'), r'Software\Other']:
                with self.assertRaisesRegex(ValueError, 'REGISTRATION_INVALID'):
                    desktop_registry.desktop_registration(invalid, manifest)
            with self.assertRaisesRegex(ValueError, 'REGISTRATION_INVALID'):
                desktop_registry.desktop_registration(key, folder/'other.json')
            with patch.object(native, 'owned_manifest', return_value=False), self.assertRaisesRegex(ValueError,'CONFLICT'):
                desktop_registry.desktop_registration(key, manifest, prepare=True)
            run.assert_not_called()
            run.return_value = SimpleNamespace(returncode=0, stdout=b'registered\r\n')
            self.assertEqual(desktop_registry.desktop_registration(key, manifest), 'registered')
            self.assertNotIn('测试&name', str(run.call_args.args))
            data = json.loads(run.call_args.kwargs['input'])
            self.assertEqual(data, {'key':key,'manifest':str(manifest),'prepare':False})
            self.assertEqual(run.call_args.kwargs['creationflags'], 0x08000000)
            run.side_effect = subprocess.TimeoutExpired('probe', 8)
            self.assertEqual(desktop_registry.desktop_registration(key, manifest), 'unreadable')
            self.assertEqual(run.call_count, 2)

    def test_node_binding_is_pinned_and_status_does_not_use_the_probe_path(self):
        self.prepare('edge')
        record = native.config(self.home)['browsers']['edge']
        self.assertTrue(Path(record['node']).is_absolute())
        with patch.object(native.shutil, 'which', side_effect=AssertionError('PATH should not be probed')), \
                patch.object(subprocess, 'run', side_effect=AssertionError('No execution during status')):
            self.assertEqual(native.registration_diagnostic(self.home, 'edge', record, self.registry, native.HOST_NAMESPACE), 'ready')
            missing = dict(record, node=str(self.home/'absent'/'node.exe'))
            self.assertEqual(native.registration_diagnostic(self.home, 'edge', missing, self.registry, native.HOST_NAMESPACE), 'launcher_node_missing')
            other = self.home/'node.exe'
            other.write_bytes(b'untrusted alternate binary')
            changed = dict(record, node=str(other))
            self.assertEqual(native.registration_diagnostic(self.home, 'edge', changed, self.registry, native.HOST_NAMESPACE), 'launcher_binding_changed')
        with patch.object(native.shutil,'which',return_value=None):
            self.assertEqual(self.prepare('edge')['results'][0]['error'], 'NATIVE_NODE_MISSING')
        self.assertEqual(record, native.config(self.home)['browsers']['edge'])
        self.assertEqual(self.registry.writes, 1)

    def test_selected_edge_registration_diagnosis_keeps_original_selection(self):
        prepared = self.prepare('edge')
        self.assertEqual(prepared['selected_browsers'], ['edge'])
        record = native.config(self.home)['browsers']['edge']
        key = native.registry_key('edge')
        self.registry.values.pop(key)
        missing = native.onboarding_status(self.home, registry=self.registry)
        row = next(row for row in missing['detected_browsers'] if row['id'] == 'edge')
        self.assertEqual(row['native_diagnostic'], 'registration_missing')
        self.assertFalse(row['native_ready'])
        self.assertTrue(row['selected'])
        self.assertFalse(missing['selection_required'])
        self.assertTrue(missing['preparation_required'])
        self.assertEqual(missing['selected_browsers'], ['edge'])
        self.assertEqual(row['registered_sources_count'], 0)
        self.assertEqual(missing['context'], prepared['context'])
        self.registry.values[key] = [record['manifest'], 'synthetic-unrelated-registration']
        self.assertEqual(native.registration_diagnostic(self.home, 'edge', record, self.registry, native.HOST_NAMESPACE), 'registration_conflict')
        self.assertEqual(self.prepare('edge')['results'][0]['error'], 'NATIVE_REGISTRATION_CONFLICT')
        with patch.object(self.registry, 'get', side_effect=PermissionError('private fixture path')):
            unreadable = native.onboarding_status(self.home, registry=self.registry)
        row = next(row for row in unreadable['detected_browsers'] if row['id'] == 'edge')
        self.assertEqual(row['native_diagnostic'], 'registration_unreadable')
        self.assertNotIn('private fixture path', json.dumps(unreadable))

    def test_prepared_launcher_readback_does_not_depend_on_probing_python(self):
        self.prepare('edge')
        record = native.config(self.home)['browsers']['edge']
        another_python = Path(self.tmp.name) / 'other-python.exe'
        another_python.touch()
        with patch.object(sys, 'executable', str(another_python)):
            status = native.onboarding_status(self.home, registry=self.registry)
        self.assertEqual(status['ready_browsers'], ['edge'])
        # A changed binding or launcher digest still cannot pass readback.
        changed = dict(record, python=str(another_python))
        self.assertEqual(native.registration_diagnostic(self.home, 'edge', changed, self.registry, native.HOST_NAMESPACE), 'launcher_binding_changed')
        changed = dict(record, python=str(another_python.with_name('absent.exe')))
        self.assertEqual(native.registration_diagnostic(self.home, 'edge', changed, self.registry, native.HOST_NAMESPACE), 'launcher_python_missing')
        changed = dict(record, entry=str(another_python))
        self.assertEqual(native.registration_diagnostic(self.home, 'edge', changed, self.registry, native.HOST_NAMESPACE), 'launcher_entry_changed')
        launcher = Path(record['launcher'])
        launcher.write_bytes(b'tampered synthetic launcher')
        self.assertEqual(native.registration_diagnostic(self.home, 'edge', record, self.registry, native.HOST_NAMESPACE), 'launcher_changed')

    @unittest.skipUnless(os.name == 'nt', 'Windows interpreter path shape and reparse boundary')
    def test_python_binding_rejects_unsafe_saved_paths_before_probing_them(self):
        self.prepare('edge')
        record = native.config(self.home)['browsers']['edge']
        unsafe = (r'\\network.invalid\share\python.exe', r'\\?\C:\normal\python.exe', r'\\.\C:\normal\python.exe',
                  r'C:relative\python.exe', r'\relative\python.exe', 'python.exe',
                  r'C:\normal\..\python.exe', r'C:\normal\python.exe:stream', r'C:\NUL\python.exe', r'C:\normal\CON.txt')
        for value in unsafe:
            with self.subTest(value=value), patch.object(native, 'local_windows_drive', side_effect=AssertionError('unsafe drive probe')), \
                    patch.object(native, 'local_state', side_effect=AssertionError('unsafe filesystem probe')):
                self.assertEqual(native.registration_diagnostic(self.home, 'edge', dict(record, python=value), self.registry,
                                                                native.HOST_NAMESPACE), 'launcher_python_binding_invalid')
                with self.assertRaisesRegex(ValueError, 'NATIVE_PYTHON_BINDING_INVALID'):
                    native.python_binding(value)
            with patch.object(sys, 'executable', value):
                self.assertEqual(self.prepare('edge')['results'][0]['error'], 'NATIVE_PYTHON_BINDING_INVALID')
        with patch.object(native, 'local_windows_drive', return_value=False), \
                patch.object(native, 'local_state', side_effect=AssertionError('mapped remote drive must not be probed')):
            self.assertEqual(native.registration_diagnostic(self.home, 'edge', dict(record, python=r'Z:\python.exe'), self.registry,
                                                            native.HOST_NAMESPACE), 'launcher_python_binding_invalid')

        private_python = Path(self.tmp.name) / 'normal directory with spaces' / 'python.exe'
        private_python.parent.mkdir()
        private_python.touch()
        self.assertEqual(native.python_binding(str(private_python)), str(private_python))
        original_lstat = Path.lstat
        reparse = Path(self.tmp.name) / 'redirected'
        child = reparse / 'python.exe'
        inspected = []

        def fixture(path, *args, **kwargs):
            inspected.append(path)
            if path == reparse:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
            self.assertNotEqual(path, child, 'Do not touch a descendant of a reparse point')
            return original_lstat(path, *args, **kwargs)

        with patch.object(Path, 'lstat', fixture):
            self.assertEqual(native.registration_diagnostic(self.home, 'edge', dict(record, python=str(child)), self.registry,
                                                            native.HOST_NAMESPACE), 'launcher_python_binding_invalid')
        self.assertIn(reparse, inspected)
        self.assertNotIn(child, inspected)

    def test_windows_reserved_path_check_prefers_new_stdlib_api_and_lazily_falls_back(self):
        with patch.object(native.ntpath, 'isreserved', return_value=True, create=True) as modern, \
                patch.object(native.PureWindowsPath, 'is_reserved', side_effect=AssertionError('old pathlib API removed'), create=True):
            self.assertTrue(native.reserved_windows_component('NUL'))
            modern.assert_called_once_with('NUL')
        with patch.object(native.ntpath, 'isreserved', None, create=True), \
                patch.object(native.PureWindowsPath, 'is_reserved', return_value=False, create=True) as legacy:
            self.assertFalse(native.reserved_windows_component('normal folder'))
            legacy.assert_called_once_with()

    def test_registration_context_is_read_only_and_distinguishes_home(self):
        alternate = self.home.with_name('alternate')
        first, second = native.onboarding_context(self.home), native.onboarding_context(alternate)
        self.assertNotEqual(first['home_fingerprint'], second['home_fingerprint'])
        self.assertEqual(first, native.onboarding_context(self.home))
        self.assertEqual(first['registry_account_fingerprint'], second['registry_account_fingerprint'])
        if os.name == 'nt':
            self.assertRegex(first['registry_account_fingerprint'], r'^[0-9a-f]{16}$')
        self.assertFalse(self.home.exists())
        self.assertFalse(alternate.exists())

    @unittest.skipUnless(os.name == 'nt', 'Current-user DPAPI')
    def test_native_connection_reports_source_and_receiver_stages_without_raw_errors(self):
        self.prepare('edge')
        request = self.request()
        record = native.config(self.home)['browsers']['edge']
        args = (self.home, 'edge', native.HOST_NAMESPACE, record['stamp'], [request['origin'] + '/'])
        fixtures = [(patch.object(native.Sources, 'create', side_effect=ValueError('DPAPI_UNAVAILABLE: synthetic-private-marker')), 'NATIVE_DPAPI_UNAVAILABLE'),
                    (patch.object(native, 'ensure', side_effect=ValueError('AUTH_PORT_IN_USE: synthetic-private-marker')), 'NATIVE_RECEIVER_PORT_IN_USE')]
        for failure, code in fixtures:
            out = io.BytesIO()
            with failure:
                native.native_host(*args, io.BytesIO(native_frame(request)), out)
            self.assertEqual(decode_frame(out.getvalue()), {'ok': False, 'error': code})
            self.assertNotIn(b'synthetic-private-marker', out.getvalue())
        row = next(row for row in native.onboarding_status(self.home, registry=self.registry)['detected_browsers'] if row['id'] == 'edge')
        self.assertEqual(row['registered_sources_count'], 1)
        self.assertEqual(row['connected_sources_count'], 0)

    def test_shared_extension_assets_and_family_specific_manifest(self):
        records = {browser: native.prepare_extension(self.home, browser) for browser in native.selectable_browsers()}
        chromium = records['chrome']
        for browser in ['edge', '360se', '360chromex']:
            self.assertEqual(records[browser], chromium)
        firefox = records['firefox']
        firefox_folder = Path(firefox['extension_path'])
        chromium_folder = Path(chromium['extension_path'])
        self.assertEqual(set(path.name for path in firefox_folder.iterdir()), set(native.EXTENSION_FILES))
        for name in native.EXTENSION_FILES[1:]:
            self.assertEqual((firefox_folder / name).read_bytes(), (chromium_folder / name).read_bytes())
        ff_manifest = native.read(firefox_folder / 'manifest.json')
        chrome_manifest = native.read(chromium_folder / 'manifest.json')
        self.assertEqual(chrome_manifest['background'], {'service_worker': 'background.js'})
        self.assertEqual(ff_manifest['background'], {'scripts': ['background.js']})
        self.assertNotIn('key', ff_manifest)
        self.assertNotIn('minimum_chrome_version', ff_manifest)
        self.assertEqual(ff_manifest['browser_specific_settings']['gecko']['id'], native.FIREFOX_ID)
        self.assertEqual(ff_manifest['version'], chrome_manifest['version'])
        self.assertEqual(ff_manifest['permissions'], chrome_manifest['permissions'])
        self.assertEqual(ff_manifest['host_permissions'], chrome_manifest['host_permissions'])
        self.assertNotEqual(chromium['extension_sha256'], firefox['extension_sha256'])
        self.assertEqual(native.ready_extension(self.home, 'firefox', firefox), str(firefox_folder))

    def test_previous_firefox_extension_snapshot_remains_readable(self):
        old_folder = Path(self.tmp.name) / 'old-firefox'
        old_folder.mkdir()
        _, _, files = native.extension_payload(PLUGIN / 'extension', browser='firefox')
        manifest = json.loads(files['manifest.json'])
        manifest['version'] = '0.1.2'
        files['manifest.json'] = json.dumps(manifest).encode('utf-8')
        files['background.js'] = b'// synthetic previous release background script'
        for name, content in files.items():
            (old_folder / name).write_bytes(content)
        version, digest, _ = native.extension_payload(old_folder)
        destination = native.extension_destination(self.home, 'firefox', version, digest)
        destination.parent.mkdir(parents=True)
        shutil.copytree(old_folder, destination)
        record = {'extension_path': str(destination), 'extension_version': version, 'extension_sha256': digest}
        self.assertEqual(native.ready_extension(self.home, 'firefox', record), str(destination))
        current = native.prepare_extension(self.home, 'firefox')
        self.assertNotEqual(current['extension_path'], str(destination))
        self.assertEqual(native.ready_extension(self.home, 'firefox', record), str(destination))

    def test_360_registration_checks_all_candidate_roots_and_preserves_other_browser_keys(self):
        keys = native.registry_keys('360se')
        chrome_key = native.registry_key('chrome')
        self.registry.values[chrome_key] = [r'C:\other\chrome-native-host.json']
        self.registry.values[keys[1]] = [r'C:\other\360-native-host.json']
        result = self.prepare('360se')
        self.assertEqual(result['results'][0]['error'], 'NATIVE_REGISTRATION_CONFLICT')
        self.assertNotIn(keys[0], self.registry.values)
        self.assertEqual(self.registry.writes, 0)
        del self.registry.values[keys[1]]
        result = self.prepare('360se')
        self.assertTrue(result['results'][0]['registered'])
        self.assertEqual(result['selected_browsers'], ['360se'])
        self.assertEqual(result['ready_browsers'], ['360se'])
        self.assertEqual(result['state'], 'awaiting_extension')
        self.assertEqual(set(self.registry.values), {chrome_key, *keys})
        self.assertEqual(self.registry.values[chrome_key], [r'C:\other\chrome-native-host.json'])
        self.assertEqual(self.registry.writes, len(keys))
        self.assertTrue(self.prepare('360se')['results'][0]['registered'])
        self.assertEqual(self.registry.writes, len(keys))
        self.assertEqual(self.compile_count, 1)

    def test_360_interrupted_registration_can_be_retried(self):
        first, second = native.registry_keys('360chromex')
        original = self.registry.set

        def fail_second(key, value):
            if key == second:
                raise OSError('synthetic registry failure')
            original(key, value)

        with patch.object(self.registry, 'set', side_effect=fail_second):
            failed = self.prepare('360chromex')
        self.assertFalse(failed['results'][0]['registered'])
        self.assertEqual(failed['selected_browsers'], [])
        self.assertIn(first, self.registry.values)
        self.assertNotIn(second, self.registry.values)
        self.assertTrue(self.prepare('360chromex')['results'][0]['registered'])
        self.assertEqual(native.onboarding_status(self.home, registry=self.registry)['ready_browsers'], ['360chromex'])

    @unittest.skipUnless(os.name == 'nt', 'Windows browser paths and selection')
    def test_360_detection_uses_product_executables_and_keeps_uncertain_core_unselectable(self):
        base = Path(self.tmp.name)
        paths = {'360se': base / 'Roaming/360se6/Application/360se.exe',
                 '360chrome': base / 'Local/360Chrome/Chrome/Application/360chrome.exe',
                 '360chromex': base / 'custom/360ChromeX.exe'}
        for target in paths.values():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch()
        with patch.object(native, 'detected_browsers', self.detect_browsers), fixture_env({
                'APPDATA': str(base / 'Roaming'), 'LOCALAPPDATA': str(base / 'Local'),
                'PROGRAMFILES': str(base), 'PROGRAMFILES(X86)': str(base), 'ISOLATED_BROWSER_EXECUTABLE': ''}), patch.object(
                native, 'app_paths', side_effect=lambda name: [paths['360chromex']] if name.lower() == '360chromex.exe' else []):
            rows = {row['id']: row for row in native.detected_browsers()}
            for browser, target in paths.items():
                self.assertTrue(rows[browser]['installed'])
                self.assertEqual(rows[browser]['executable'], str(target.resolve()))
            for browser in ['360se', '360chromex']:
                self.assertTrue(rows[browser]['supported'])
                self.assertEqual(rows[browser]['compatibility'], 'experimental')
            self.assertFalse(rows['360chrome']['supported'])
            self.assertEqual(rows['360chrome']['compatibility'], 'requires_modern_core')
            with self.assertRaisesRegex(ValueError, 'NATIVE_BROWSER_SELECTION_REQUIRED'):
                self.prepare('360chrome')
            self.assertEqual(self.registry.writes, 0)

    def test_failed_upgrade_restores_previous_manifest_and_record(self):
        self.assertTrue(self.prepare('chrome')['results'][0]['registered'])
        previous = native.config(self.home)
        manifest = Path(previous['browsers']['chrome']['manifest'])
        original = manifest.read_bytes()
        actual_atomic = native.atomic

        def fail_commit(path, value):
            if Path(path) == native.config_path(self.home):
                raise OSError('synthetic commit failure')
            return actual_atomic(path, value)

        with patch.object(native, 'launcher_stamp', return_value='a' * 64), patch.object(native, 'atomic', side_effect=fail_commit):
            result = self.prepare('chrome')
        self.assertFalse(result['results'][0]['registered'])
        self.assertEqual(manifest.read_bytes(), original)
        self.assertEqual(native.config(self.home), previous)
        self.assertEqual(native.onboarding_status(self.home, registry=self.registry)['ready_browsers'], ['chrome'])

    def test_extension_copy_survives_removal_of_source_package_directory(self):
        package = Path(self.tmp.name) / 'synthetic-package'
        folder = package / 'extension'
        folder.mkdir(parents=True)
        for name in native.EXTENSION_FILES:
            shutil.copyfile(PLUGIN / 'extension' / name, folder / name)
        with patch.object(native, 'ROOT', package):
            record = native.prepare_extension(self.home, 'chrome')
        for file in folder.iterdir():
            file.unlink()
        folder.rmdir()
        package.rmdir()
        path = native.ready_extension(self.home, 'chrome', record)
        self.assertIsNotNone(path)
        self.assertTrue((Path(path) / 'background.js').is_file())

    @unittest.skipUnless(os.name == 'nt', 'Current-user DPAPI')
    def test_binding_retries_profile_isolation_disabled_source_and_legacy(self):
        legacy = Sources(self.home).create('旧配置', 'synthetic-legacy')
        legacy['synced_at'] = time.time()
        Sources(self.home).save(legacy)
        self.assertEqual(native.onboarding_status(self.home, registry=self.registry)['state'], 'ready')
        with patch.object(native, 'ensure', return_value={'port': 12345}):
            self.prepare('chrome', 'edge', 'firefox', '360se', '360chromex')
            request = self.request()
            first = self.connect('chrome', request)['pairing']
            self.assertEqual(self.connect('chrome', request)['pairing'], first)
            self.assertNotEqual(self.connect('edge', request)['pairing']['source_id'], first['source_id'])
            self.assertNotEqual(self.connect('360se', request)['pairing']['source_id'], first['source_id'])
            self.assertNotEqual(self.connect('360chromex', request)['pairing']['source_id'], first['source_id'])
            extension = Path(native.config(self.home)['browsers']['360se']['extension_path'])
            for name in native.EXTENSION_FILES:
                self.assertNotIn(first['secret'].encode(), (extension / name).read_bytes())
            self.assertNotEqual(self.connect('chrome', self.request())['pairing']['source_id'], first['source_id'])
            self.assertEqual(Sources(self.home).load(first['source_id'])['origin'], request['origin'])
            self.assertEqual(Sources(self.home).load(legacy['id']), legacy)
            Sources(self.home).enable(first['source_id'], False)
            count = len(Sources(self.home).list())
            with self.assertRaisesRegex(ValueError, 'NATIVE_SOURCE_DISABLED'):
                self.connect('chrome', request)
            self.assertEqual(len(Sources(self.home).list()), count)
            with self.assertRaisesRegex(ValueError, 'NATIVE_EXTENSION_UNAUTHORIZED'):
                self.connect('chrome', request, ['chrome-extension://' + 'a' * 32 + '/'])
            with self.assertRaisesRegex(ValueError, 'NATIVE_EXTENSION_UNAUTHORIZED'):
                self.connect('360se', request, ['chrome-extension://' + 'a' * 32 + '/'])
            with self.assertRaisesRegex(ValueError, 'NATIVE_BROWSER_UNVERIFIED'):
                native.connection(self.home, 'unknown', native.HOST_NAMESPACE, 'a' * 64, [], request)
            with self.assertRaisesRegex(ValueError, 'NATIVE_REQUEST_EXPIRED'):
                self.connect('chrome', self.request(stamp=1))
            firefox = self.request(origin='moz-extension://' + str(uuid.uuid4()))
            record = native.config(self.home)['browsers']['firefox']
            self.assertEqual(self.connect('firefox', firefox, [record['manifest'], native.FIREFOX_ID])['pairing']['store_id'], 'firefox-default')
            with self.assertRaisesRegex(ValueError, 'NATIVE_EXTENSION_UNAUTHORIZED'):
                self.connect('firefox', firefox, [record['manifest'], 'wrong-id'])

    def test_frame_limits_and_unprepared_request_are_rejected_without_source(self):
        for body in [b'\x00', struct.pack('<I', native.MAX_REQUEST + 1), native_frame(self.request())]:
            out = io.BytesIO()
            native.native_host(self.home, 'chrome', None, None, [], io.BytesIO(body), out)
            self.assertFalse(decode_frame(out.getvalue())['ok'])
        self.assertFalse(self.home.exists())

    @unittest.skipUnless(os.name == 'nt' and native.compiler_path(), 'Windows .NET Framework csc')
    def test_real_winexe_uses_inherited_binary_native_message_pipes(self):
        # Only the temporary compiled launcher expects this Python test process as its browser parent.
        # Production prepare_native still uses the actual detected browser executable.
        result = native.prepare_native(self.home, ['chrome'], registry=self.registry)
        self.assertTrue(result['results'][0]['registered'])
        record = native.config(self.home)['browsers']['chrome']
        launcher = record['launcher']
        command = [launcher, 'chrome-extension://' + 'a' * 32 + '/', '--parent-window=0']
        denied = subprocess.run(command, input=native_frame(self.request()), capture_output=True, timeout=30,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(decode_frame(denied.stdout), {'ok': False, 'error': 'NATIVE_EXTENSION_UNAUTHORIZED'})
        self.assertEqual(denied.stderr, b'')

        daemon = subprocess.Popen([sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(self.home), '--auth-daemon'],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + 8
            while not (self.home / 'auth-runtime.json').exists() and time.monotonic() < deadline:
                time.sleep(.05)
            request = self.request()
            accepted = subprocess.run([launcher, request['origin'] + '/', '--parent-window=0'], input=native_frame(request),
                                      capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            response = decode_frame(accepted.stdout)
            self.assertTrue(response['ok'])
            self.assertEqual(accepted.stderr, b'')
            self.assertEqual(Sources(self.home).load(response['pairing']['source_id'])['origin'], request['origin'])
        finally:
            daemon.terminate()
            daemon.wait(timeout=8)

    @unittest.skipUnless(os.name == 'nt' and native.compiler_path(), 'Windows .NET Framework csc')
    def test_real_launcher_reports_missing_bound_python_and_entry_without_stderr(self):
        package = Path(self.tmp.name) / 'package'
        package.mkdir()
        shutil.copyfile(PLUGIN / 'native-launcher.cs', package / 'native-launcher.cs')
        python = str(Path(sys.executable).resolve())
        request = self.request()
        for interpreter, expected in [(str(package / 'absent.exe'), 'NATIVE_PYTHON_MISSING'), (python, 'NATIVE_ENTRY_MISSING')]:
            launcher = package / (expected + '.exe')
            with patch.object(native, 'ROOT', package):
                native.compile_launcher(launcher, home=self.home, browser='edge', namespace=native.HOST_NAMESPACE,
                                        executable=python, python=interpreter, stamp='a' * 64)
            result = subprocess.run([str(launcher), request['origin'] + '/', '--parent-window=0'],
                                    input=native_frame(request), capture_output=True, timeout=30,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(decode_frame(result.stdout), {'ok': False, 'error': expected})
            self.assertEqual(result.stderr, b'')

    @unittest.skipUnless(os.name == 'nt' and native.compiler_path(), 'Windows .NET Framework csc')
    def test_real_360_launcher_refuses_a_different_ancestor_even_with_valid_extension_id(self):
        browser_path = Path(self.tmp.name) / '360se.exe'
        browser_path.touch()
        rows = browser_fixture()
        next(row for row in rows if row['id'] == '360se')['executable'] = str(browser_path.resolve())
        with patch.object(native, 'detected_browsers', return_value=rows):
            result = native.prepare_native(self.home, ['360se'], registry=self.registry)
        self.assertTrue(result['results'][0]['registered'])
        record = native.config(self.home)['browsers']['360se']
        request = self.request()
        denied = subprocess.run([record['launcher'], request['origin'] + '/', '--parent-window=0'],
                                input=native_frame(request), capture_output=True, timeout=30,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(decode_frame(denied.stdout), {'ok': False, 'error': 'NATIVE_BROWSER_UNVERIFIED'})
        self.assertEqual(denied.stderr, b'')
        self.assertEqual(Sources(self.home).list(), [])

    def test_cli_status_is_utf8_and_does_not_create_home(self):
        result = subprocess.run([sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(self.home), '--json', 'onboarding-status'],
                                capture_output=True, timeout=10,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        self.assertEqual(result.returncode, 0)
        status = json.loads(result.stdout.decode('utf-8'))
        self.assertIn(status['state'], {'selection_required', 'browser_unavailable'})
        self.assertFalse(self.home.exists())

    def test_health_retains_clean_browser_availability_if_login_metadata_is_unreadable(self):
        config = native.config_path(self.home)
        original = b'{"browsers":"synthetic-private-state"}'
        native.atomic(config, original)
        result = subprocess.run([sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(self.home), 'health'],
                                capture_output=True, timeout=10,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        self.assertEqual(result.returncode, 0)
        status = json.loads(result.stdout.decode('utf-8'))
        self.assertIn('browser_available', status)
        self.assertEqual(status['onboarding'], {'state': 'status_unavailable', 'error': 'NATIVE_CONFIGURATION_INVALID'})
        self.assertNotIn(b'synthetic-private-state', result.stdout)
        self.assertEqual(config.read_bytes(), original)

    @unittest.skipUnless(shutil.which('node'), 'JavaScript API fixture')
    def test_extension_first_connection_is_single_and_pause_persists(self):
        script = r'''
const fs=require('fs'),vm=require('vm'),crypto=require('crypto');
const state={}, calls=[], instance='de5e1caa-1ae0-4b64-8464-ef664beb1234';
let message, reads=0;
const noEvent=()=>({addListener:()=>{}});
const api={storage:{local:{get:async keys=>Object.fromEntries((Array.isArray(keys)?keys:[keys]).map(key=>[key,state[key]])),
  set:async values=>Object.assign(state,values)}},cookies:{getAll:async()=>{reads++;return[]},onChanged:noEvent()},
  alarms:{onAlarm:noEvent(),get:async()=>null,create:()=>{}},action:{onClicked:noEvent()},runtime:{id:'extension-fixture',
  getURL:()=> 'chrome-extension://'+'a'.repeat(32)+'/', onStartup:noEvent(),onInstalled:noEvent(),
  onMessage:{addListener:f=>message=f},openOptionsPage:()=>{},sendNativeMessage:async(name,request)=>{
    calls.push({name,instance:request.instance_id});
    if(name.endsWith('.chrome'))return {ok:false,error:'NATIVE_BROWSER_UNVERIFIED'};
    return {ok:true,protocol:1,pairing:{endpoint:'http://127.0.0.1:12345',source_id:'a'.repeat(32),secret:'synthetic-pairing-value'.repeat(3),store_id:''}};
  }}};
const scope={chrome:api,URL,setTimeout,clearTimeout,AbortSignal,crypto:crypto.webcrypto,TextEncoder,btoa,
  navigator:{userAgent:'Chromium'},fetch:async()=>({ok:false,json:async()=>({error:'COOKIE_STORE_INVALID'})})};
scope.crypto.randomUUID=()=>instance;
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),scope);
const send=type=>new Promise(resolve=>message({type},{id:api.runtime.id},resolve));
(async()=>{
  await Promise.all([send('sync'),send('sync')]);
  if(calls.length!==2||calls.some(call=>call.instance!==instance)||reads!==1||!state.pairing.native)throw Error('duplicate or missing onboarding');
  await send('pause');
  await send('sync');
  if(calls.length!==2||reads!==1||!state.paused)throw Error('pause allowed automatic reconnect');
  await send('resume');
  if(calls.length!==4||reads!==2||state.paused||state.instanceId!==instance)throw Error('resume changed the original binding');
})();
'''
        result = subprocess.run(['node', '-e', script, str(PLUGIN / 'extension/background.js')], capture_output=True, timeout=10,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))

    @unittest.skipUnless(shutil.which('node'), 'JavaScript API fixture')
    def test_shared_background_uses_gecko_scheme_and_bounded_chromium_native_discovery(self):
        script = r'''
const fs=require('fs'),vm=require('vm'),crypto=require('crypto');
const source=fs.readFileSync(process.argv[1],'utf8');
async function run(firefox){
  const state={},calls=[],filters=[];
  const origin=firefox?'moz-extension://de5e1caa-1ae0-4b64-8464-ef664beb1234/':'chrome-extension://'+'a'.repeat(32)+'/';
  let message;
  const noEvent=()=>({addListener:()=>{}});
  const api={storage:{local:{get:async keys=>Object.fromEntries((Array.isArray(keys)?keys:[keys]).map(key=>[key,state[key]])),
    set:async values=>Object.assign(state,values)}},cookies:{getAllCookieStores:async()=>[{id:'firefox-default'}],
    getAll:async filter=>{filters.push(JSON.parse(JSON.stringify(filter)));return[]},onChanged:noEvent()},
    alarms:{onAlarm:noEvent(),get:async()=>null,create:()=>{}},action:{onClicked:noEvent()},runtime:{id:'extension-fixture',
    getURL:()=>origin,onStartup:noEvent(),onInstalled:noEvent(),onMessage:{addListener:f=>message=f},openOptionsPage:()=>{},
    sendNativeMessage:async(name,request)=>{
      const product=name.split('.').pop();calls.push(product);
      if(!firefox){
        if(product==='edge')throw Error('host not found');
        if(product!=='360chromex')return {ok:false,error:'NATIVE_BROWSER_UNVERIFIED'};
      }
      return {ok:true,protocol:1,pairing:{endpoint:'http://127.0.0.1:12345',source_id:'a'.repeat(32),
        secret:'synthetic-pairing-value'.repeat(3),store_id:firefox?'firefox-default':''}};
    }}};
  const otherApi={runtime:{getURL:()=>origin}};
  const scope={chrome:firefox?otherApi:api,browser:firefox?api:otherApi,URL,setTimeout,clearTimeout,
    AbortSignal,crypto:crypto.webcrypto,TextEncoder,btoa,navigator:{userAgent:'Chromium Edg/132'},
    fetch:async()=>({ok:false,json:async()=>({error:'COOKIE_STORE_INVALID'})})};
  vm.runInNewContext(source,scope);
  const result=await new Promise(resolve=>message({type:'sync'},{id:api.runtime.id},resolve));
  if(!state.pairing?.native||result.code!=='COOKIE_STORE_INVALID'||filters.length!==1)throw Error('incorrect shared API selection');
  if(firefox){
    if(calls.join(',')!=='firefox'||filters[0].storeId!=='firefox-default'||filters[0].firstPartyDomain!==null)
      throw Error('incorrect Gecko native host or cookie filters');
  }else{
    if(calls.join(',')!=='edge,chrome,360se,360chromex'||'firstPartyDomain' in filters[0])
      throw Error('incorrect Chromium native host or cookie filters');
  }
  if(JSON.stringify(filters[0].partitionKey)!=='{}')throw Error('partitioned-cookie filter missing');
}
(async()=>{await run(false);await run(true)})();
'''
        result = subprocess.run(['node', '-e', script, str(PLUGIN / 'extension/background.js')], capture_output=True, timeout=10,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))

    @unittest.skipUnless(shutil.which('node'), 'JavaScript API fixture')
    def test_popup_resume_double_click_and_lost_reply(self):
        extension = PLUGIN / 'extension'
        manifest = json.loads((extension / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['action']['default_popup'], manifest['options_ui']['page'])
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const nodes={status:{},sync:{},pause:{}},state={paused:true},messages=[];
let changed,deliver;
const chrome={runtime:{getURL:()=> 'chrome-extension://'+'a'.repeat(32)+'/',
  sendMessage:({type})=>{messages.push(type);return new Promise(resolve=>{deliver=resolve;});}},
  storage:{local:{get:async()=>({...state})},onChanged:{addListener:f=>changed=f}}};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),
  {chrome,document:{getElementById:id=>nodes[id]},setTimeout,clearTimeout});
(async()=>{
  await new Promise(setImmediate);
  assert.equal(nodes.sync.textContent,'恢复并同步');
  assert.equal(nodes.pause.disabled,true);
  const first=nodes.sync.onclick();
  nodes.sync.onclick();
  assert.deepEqual(messages,['resume']);
  assert.ok(nodes.sync.disabled && nodes.pause.disabled);
  state.paused=false;
  changed({},'local');
  deliver({synced:true,cookie_count:1,received_cookie_count:1});
  await first;
  assert.match(nodes.status.textContent,/保存 1 条/);
  assert.equal(nodes.sync.disabled,false);
  const next=nodes.sync.onclick();
  deliver(undefined);
  await next;
  assert.deepEqual(messages,['resume','sync']);
  assert.match(nodes.status.textContent,/没有收到/);
  assert.equal(nodes.sync.disabled,false);
  const retry=nodes.sync.onclick();
  state.lastError='连接未完成';state.lastErrorCode='NATIVE_HOST_NOT_FOUND';
  state.nativeAttempts=[{browser:'edge',code:'NATIVE_HOST_NOT_FOUND'},{browser:'edge',code:'private/path'}];
  deliver({synced:false,code:'NATIVE_HOST_NOT_FOUND'});
  await retry;
  assert.match(nodes.status.textContent,/edge · NATIVE_HOST_NOT_FOUND/);
  assert.doesNotMatch(nodes.status.textContent,/private/);
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
        result = subprocess.run(['node', '-e', script, str(extension / 'options.js')], capture_output=True, timeout=10,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))

    @unittest.skipUnless(shutil.which('node'), 'JavaScript API fixture')
    def test_edge_native_error_survives_fallback_and_extension_update_keeps_pause(self):
        script = r'''
const fs=require('fs'),vm=require('vm'),crypto=require('crypto');
const source=fs.readFileSync(process.argv[1],'utf8');
async function run(edgeError,expected,previousVersion){
  const state={},calls=[];
  let message,installed;
  const noEvent=()=>({addListener:()=>{}});
  const api={storage:{local:{get:async keys=>Object.fromEntries((Array.isArray(keys)?keys:[keys]).map(key=>[key,state[key]])),
    set:async values=>Object.assign(state,values)}},cookies:{getAll:async()=>[],onChanged:noEvent()},
    alarms:{onAlarm:noEvent(),get:async()=>null,create:()=>{}},action:{onClicked:noEvent()},runtime:{id:'extension-fixture',
    getURL:()=> 'chrome-extension://'+'a'.repeat(32)+'/',onStartup:noEvent(),onInstalled:{addListener:f=>installed=f},
    onMessage:{addListener:f=>message=f},openOptionsPage:()=>{},sendNativeMessage:async(name)=>{
      const product=name.split('.').pop();calls.push(product);
      if(product==='edge')throw Error(edgeError+' synthetic-private-marker');
      if(product==='chrome')return {ok:false,error:'NATIVE_BROWSER_UNVERIFIED'};
      throw Error('unrecognized browser error synthetic-private-marker');
    }}};
  const scope={chrome:api,URL,setTimeout,clearTimeout,AbortSignal,crypto:crypto.webcrypto,TextEncoder,btoa,navigator:{userAgent:'Chromium Edg/132'}};
  vm.runInNewContext(source,scope);
  if(previousVersion)installed({reason:'update',previousVersion});
  const result=await new Promise(resolve=>message({type:'sync'},{id:api.runtime.id},resolve));
  if(result.code!==expected||state.lastErrorCode!==expected||JSON.stringify(state).includes('synthetic-private-marker'))throw Error('invalid sanitized code or migration');
  if(previousVersion==='0.1.1'){
    if(!state.paused||calls.length)throw Error('legacy opt-out was lost');
  }else if(state.paused||calls.join(',')!=='edge,chrome,360se,360chromex'||state.nativeAttempts[0].code!==expected||state.nativeAttempts[1].code!=='NATIVE_BROWSER_UNVERIFIED'){
    throw Error('Edge failure was overwritten by a fallback or upgrade paused first use');
  }
}
(async()=>{
  await run('Specified native messaging host not found.','NATIVE_HOST_NOT_FOUND','0.1.3');
  await run('Specified native messaging host not found.','NATIVE_HOST_NOT_FOUND','0.1.4');
  await run('Specified native messaging host not found.','NATIVE_HOST_NOT_FOUND','0.1.5');
  await run('Access to the specified native messaging host is forbidden.','NATIVE_HOST_FORBIDDEN');
  await run('Failed to start native messaging host.','NATIVE_HOST_START_FAILED');
  await run('Native host has exited.','NATIVE_HOST_DISCONNECTED');
  await run('Error when communicating with the native messaging host.','NATIVE_HOST_COMMUNICATION_FAILED');
  await run('Specified native messaging host not found.','SYNC_PAUSED','0.1.1');
})();
'''
        result = subprocess.run(['node', '-e', script, str(PLUGIN / 'extension/background.js')], capture_output=True, timeout=10,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))


class DiscoveryAndProtocolBoundaryTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'Windows browser discovery boundary')
    def test_unrelated_invalid_candidate_does_not_probe_unc_or_block_valid_browser(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            good = root / 'custom/chrome.exe'
            good.parent.mkdir()
            good.touch()
            invalid = root / 'linked/chrome.exe'
            unc = Path(r'\\unreachable.invalid\share\chrome.exe')
            original_plain = native.plain
            def checked(path):
                self.assertNotEqual(path, unc, 'UNC path must be rejected before filesystem inspection')
                if path == invalid:
                    raise ValueError('Linked or junction paths are not supported')
                return original_plain(path)
            with fixture_env({key: str(root / 'absent') for key in
                    ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA', 'APPDATA')}
                    | {'ISOLATED_BROWSER_EXECUTABLE': ''}), patch.object(native, 'app_paths',
                    side_effect=lambda executable: [unc, invalid, good] if executable == 'chrome.exe' else []), \
                    patch.object(native, 'plain', side_effect=checked):
                rows = {row['id']: row for row in native.detected_browsers()}
            self.assertEqual(rows['chrome']['executable'], str(good.resolve()))
            self.assertFalse(rows['edge']['installed'])

    def test_stdio_utf8_lf_is_independent_of_pipe_encoding(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary) / 'uncreated'
            request = {'jsonrpc': '2.0', 'id': '浏览器初始化😀', 'method': 'initialize', 'params': {}}
            process = subprocess.run([sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(home), '--stdio'],
                input=(json.dumps(request, ensure_ascii=False) + '\n').encode('utf-8'),
                capture_output=True, timeout=15, env={**os.environ, 'PYTHONIOENCODING': 'gbk', 'PYTHONUTF8': '0'},
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual(process.stderr, b'')
            self.assertTrue(process.stdout.endswith(b'\n'))
            self.assertNotIn(b'\r\n', process.stdout)
            self.assertEqual(json.loads(process.stdout.decode('utf-8'))['id'], request['id'])
            self.assertFalse(home.exists())


if __name__ == '__main__':
    unittest.main()
