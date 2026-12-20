"""Native onboarding uses temporary homes and an in-memory current-user registry."""
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/isolated-browser'
sys.path.insert(0, str(PLUGIN))
from browserkit import native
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
    return [{'id': browser, 'display_name': name, 'installed': True, 'supported': bool(key),
             'executable': str(Path(sys.executable).resolve()), 'extension_path': None, 'install_instructions': ''}
            for browser, (name, _, key, _) in native.BROWSERS.items()]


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
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / 'private'
        self.registry = MemoryRegistry()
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

    def test_external_registration_is_not_replaced(self):
        key = native.registry_key('edge')
        self.registry.values[key] = [r'C:\other\native-host.json']
        result = self.prepare('edge')
        self.assertEqual(result['results'][0]['error'], 'NATIVE_REGISTRATION_CONFLICT')
        self.assertEqual(self.registry.values[key], [r'C:\other\native-host.json'])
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
            self.prepare('chrome', 'edge', 'firefox')
            request = self.request()
            first = self.connect('chrome', request)['pairing']
            self.assertEqual(self.connect('chrome', request)['pairing'], first)
            self.assertNotEqual(self.connect('edge', request)['pairing']['source_id'], first['source_id'])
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


if __name__ == '__main__':
    unittest.main()
