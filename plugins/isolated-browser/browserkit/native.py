"""Current-user native messaging onboarding for explicitly selected browsers."""
from pathlib import Path
import base64
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import uuid

from .auth import Sources, ensure
from .state import atomic, lease, plain, read

ROOT = Path(__file__).resolve().parents[1]
HOST_NAMESPACE = 'com.codextoolbox.isolated_browser'
PROTOCOL = 1
MAX_REQUEST = 16 * 1024
FIREFOX_ID = 'isolated-browser-login@zhang-yj.local'
EXTENSION_FILES = ('manifest.json', 'background.js', 'options.html', 'options.js')
BROWSERS = {
    'chrome': ('Google Chrome', 'Google/Chrome/Application/chrome.exe', r'Software\Google\Chrome\NativeMessagingHosts', 'chrome://extensions'),
    'edge': ('Microsoft Edge', 'Microsoft/Edge/Application/msedge.exe', r'Software\Microsoft\Edge\NativeMessagingHosts', 'edge://extensions'),
    'firefox': ('Mozilla Firefox', 'Mozilla Firefox/firefox.exe', r'Software\Mozilla\NativeMessagingHosts', 'about:debugging#/runtime/this-firefox'),
    'brave': ('Brave', 'BraveSoftware/Brave-Browser/Application/brave.exe', None, None),
}


def extension_id():
    key = read(ROOT / 'extension/manifest.json')['key']
    digest = hashlib.sha256(base64.b64decode(key, validate=True)).hexdigest()[:32]
    return ''.join(chr(97 + int(c, 16)) for c in digest)


def extension_dir(browser):
    return ROOT / ('extension-firefox' if browser == 'firefox' else 'extension')


def detected_browsers():
    rows = []
    for ident, (name, suffix, registry, url) in BROWSERS.items():
        candidates = []
        explicit = os.environ.get('ISOLATED_BROWSER_EXECUTABLE')
        if explicit and Path(explicit).name.lower() == Path(suffix).name:
            candidates.append(Path(explicit))
        for base in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA'):
            if os.environ.get(base):
                candidates.append(Path(os.environ[base]) / suffix)
        path = next((str(plain(path)) for path in candidates if path.is_file()), None)
        supported = bool(registry and os.name == 'nt')
        instructions = ('打开 ' + url + '，启用开发者模式并加载已解压扩展。' if supported and ident != 'firefox' else
                        '在 about:debugging 临时加载 manifest.json（重启需重新加载）；长期安装需要浏览器签名。' if supported else
                        '此浏览器的自动接入尚未验证。')
        rows.append({'id': ident, 'display_name': name, 'installed': path is not None,
                     'supported': supported, 'executable': path, 'extension_path': None,
                     'install_instructions': instructions})
    return rows


def compiler_path():
    windows = Path(os.environ.get('WINDIR', r'C:\Windows'))
    return next((p for p in (windows / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe',
                             windows / 'Microsoft.NET/Framework/v4.0.30319/csc.exe') if p.is_file()), None)


def extension_payload(folder):
    files = {name: plain(folder / name).read_bytes() for name in EXTENSION_FILES}
    manifest = json.loads(files['manifest.json'])
    version = manifest['version']
    if not isinstance(version, str) or not re.fullmatch(r'\d+(?:\.\d+){1,3}', version):
        raise ValueError('NATIVE_EXTENSION_VERSION_INVALID')
    digest = hashlib.sha256()
    for name, data in files.items():
        digest.update(name.encode('ascii') + b'\x00' + hashlib.sha256(data).digest())
    return version, digest.hexdigest(), files


def extension_destination(home, browser, version, digest):
    family = 'firefox' if browser == 'firefox' else 'chromium'
    if not isinstance(version, str) or not re.fullmatch(r'\d+(?:\.\d+){1,3}', version) or not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
        raise ValueError('NATIVE_EXTENSION_VERSION_INVALID')
    return plain(plain(home) / 'native-messaging' / 'extensions' / (version + '-' + digest) / family)


def prepare_extension(home, browser):
    version, digest, files = extension_payload(extension_dir(browser))
    dest = extension_destination(home, browser, version, digest)
    for name, content in files.items():
        target = plain(dest / name)
        if target.exists() and target.read_bytes() != content:
            raise ValueError('NATIVE_EXTENSION_CHANGED: inspect the persistent extension copy')
        if not target.exists():
            atomic(target, content)
    return {'extension_path': str(dest), 'extension_version': version, 'extension_sha256': digest}


def ready_extension(home, browser, record):
    try:
        destination = extension_destination(home, browser, record['extension_version'], record['extension_sha256'])
        if not same_path(record['extension_path'], str(destination)):
            return None
        version, digest, _ = extension_payload(destination)
        return str(destination) if version == record['extension_version'] and digest == record['extension_sha256'] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


class Registry:
    """Only current-user native host keys, never browser profiles or policies."""
    def __init__(self):
        if os.name != 'nt':
            raise ValueError('NATIVE_WINDOWS_REQUIRED')
        import winreg
        self.reg = winreg

    def get(self, key):
        result = []
        for view in (self.reg.KEY_WOW64_32KEY, self.reg.KEY_WOW64_64KEY):
            try:
                with self.reg.OpenKey(self.reg.HKEY_CURRENT_USER, key, 0, self.reg.KEY_READ | view) as handle:
                    value, kind = self.reg.QueryValueEx(handle, None)
                    result.append(value if kind == self.reg.REG_SZ and isinstance(value, str) else '')
            except FileNotFoundError:
                continue
        return result

    def set(self, key, value):
        for view in (self.reg.KEY_WOW64_32KEY, self.reg.KEY_WOW64_64KEY):
            with self.reg.CreateKeyEx(self.reg.HKEY_CURRENT_USER, key, 0, self.reg.KEY_WRITE | view) as handle:
                self.reg.SetValueEx(handle, None, 0, self.reg.REG_SZ, value)


def registry_key(browser, namespace=HOST_NAMESPACE):
    return BROWSERS[browser][2] + '\\' + namespace + '.' + browser


def config_path(home):
    return plain(home) / 'native-messaging.json'


def config(home):
    value = read(config_path(home), {'browsers': {}})
    if (not isinstance(value, dict) or not isinstance(value.get('browsers'), dict) or
            any(not isinstance(record, dict) for record in value['browsers'].values())):
        raise ValueError('NATIVE_CONFIGURATION_INVALID')
    return value


def same_path(left, right):
    return isinstance(left, str) and bool(left) and os.path.normcase(os.path.abspath(left)) == os.path.normcase(os.path.abspath(right))


def manifest_path(home, browser, namespace):
    return plain(home) / 'native-messaging' / namespace / browser / 'host-manifest.json'


def host_manifest(browser, namespace, launcher):
    value = {'name': namespace + '.' + browser, 'description': 'Local isolated-browser login onboarding',
             'path': str(launcher), 'type': 'stdio'}
    if browser == 'firefox':
        value['allowed_extensions'] = [FIREFOX_ID]
    else:
        value['allowed_origins'] = ['chrome-extension://' + extension_id() + '/']
    return value


def owned_manifest(path, browser, namespace):
    previous = read(path, None)
    if not isinstance(previous, dict) or not isinstance(previous.get('path'), str):
        return False
    old_launcher = plain(previous['path'])
    return (old_launcher.parent == path.parent and bool(re.fullmatch(r'host-[0-9a-f]{64}\.exe', old_launcher.name)) and
            previous == host_manifest(browser, namespace, old_launcher))


def launcher_stamp(home, browser, namespace, executable):
    inputs = [str(plain(home)), browser, namespace, str(ROOT), str(Path(sys.executable).resolve()), executable,
              hashlib.sha256((ROOT / 'native-launcher.cs').read_bytes()).hexdigest()]
    return hashlib.sha256(json.dumps(inputs, ensure_ascii=False).encode()).hexdigest()


def compile_launcher(path, *, home, browser, namespace, executable, stamp):
    compiler = compiler_path()
    if not compiler:
        raise ValueError('NATIVE_COMPILER_UNAVAILABLE: Windows .NET Framework csc.exe is missing')
    path.parent.mkdir(parents=True, exist_ok=True)
    values = {'Python': str(Path(sys.executable).resolve()), 'Entry': str(ROOT / 'main.py'), 'Home': str(plain(home)),
              'Browser': browser, 'Namespace': namespace, 'BrowserExecutable': executable, 'Stamp': stamp}
    constants = 'static class LocalConfig {\n' + ''.join('    internal const string ' + name + ' = ' + json.dumps(value) + ';\n' for name, value in values.items()) + '}\n'
    # Legacy Framework csc uses MAX_PATH-limited compiler scratch files. Compile in a short
    # temporary directory, then atomically move the completed bytes to the private host directory.
    with tempfile.TemporaryDirectory(prefix='ib-nm-') as temporary:
        build = Path(temporary)
        source, output = build / 'LocalConfig.cs', build / 'host.exe'
        source.write_text(constants, encoding='utf-8')
        result = subprocess.run([str(compiler), '/nologo', '/target:winexe', '/optimize+', '/out:' + str(output),
                                 str(ROOT / 'native-launcher.cs'), str(source)], capture_output=True,
                                timeout=35, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode or not output.is_file():
            raise ValueError('NATIVE_COMPILATION_FAILED: .NET Framework could not compile the local launcher')
        atomic(path, output.read_bytes())


def prepare_native(home, browsers, *, registry=None, host_namespace=HOST_NAMESPACE):
    home = plain(home)
    if not re.fullmatch(r'[a-z0-9_]+(?:\.[a-z0-9_]+)+', host_namespace):
        raise ValueError('NATIVE_HOST_NAME_INVALID')
    choices = {row['id']: row for row in detected_browsers()}
    if not browsers or any(browser not in choices or not choices[browser]['supported'] or not choices[browser]['installed'] for browser in browsers):
        raise ValueError('NATIVE_BROWSER_SELECTION_REQUIRED: select an installed, supported browser')
    registry = registry or Registry()
    results = []
    with lease(home, 'native-install', timeout=15):
        state = config(home)
        for browser in dict.fromkeys(browsers):
            try:
                executable = choices[browser]['executable']
                manifest = manifest_path(home, browser, host_namespace)
                key = registry_key(browser, host_namespace)
                existing = registry.get(key)
                if (existing and (any(not same_path(item, str(manifest)) for item in existing) or not owned_manifest(manifest, browser, host_namespace))) or (manifest.exists() and not owned_manifest(manifest, browser, host_namespace)):
                    raise ValueError('NATIVE_REGISTRATION_CONFLICT: existing native host must be inspected')
                stamp = launcher_stamp(home, browser, host_namespace, executable)
                launcher = manifest.parent / ('host-' + stamp + '.exe')
                previous = state['browsers'].get(browser, {})
                old_launcher = plain(previous['launcher']) if previous.get('launcher') else launcher
                known = (previous.get('stamp') == stamp and old_launcher.parent == manifest.parent and old_launcher.is_file() and
                         previous.get('launcher_sha256') == hashlib.sha256(old_launcher.read_bytes()).hexdigest())
                if known:
                    launcher = old_launcher
                if launcher.exists() and not known:
                    # An interrupted compile may leave a complete executable. Build from the reviewed source again;
                    # never trust an unrecorded executable by its filename alone.
                    alternate = launcher.with_name('host-' + hashlib.sha256((stamp + uuid.uuid4().hex).encode()).hexdigest() + '.exe')
                    launcher = alternate
                if not known:
                    compile_launcher(launcher, home=home, browser=browser, namespace=host_namespace, executable=executable, stamp=stamp)
                extension = prepare_extension(home, browser)
                record = {'stamp': stamp, 'namespace': host_namespace, 'manifest': str(manifest),
                          'launcher': str(launcher), 'launcher_sha256': hashlib.sha256(launcher.read_bytes()).hexdigest(),
                          'executable': executable, **extension}
                new_state = state | {'browsers': state['browsers'] | {browser: record}}
                previous_manifest = manifest.read_bytes() if manifest.is_file() else None
                new_manifest = host_manifest(browser, host_namespace, launcher)
                try:
                    atomic(manifest, new_manifest)
                    if not existing:
                        registry.set(key, str(manifest))
                    verified = registry.get(key)
                    if not verified or any(not same_path(item, str(manifest)) for item in verified):
                        raise ValueError('NATIVE_REGISTRATION_READBACK_FAILED')
                    atomic(config_path(home), new_state)
                except (ValueError, OSError):
                    # An old registration already pointed here. Restore its manifest if this
                    # attempt still owns the replacement; never overwrite a concurrent change.
                    if previous_manifest is not None and read(manifest, None) == new_manifest:
                        try:
                            atomic(manifest, previous_manifest)
                        except OSError:
                            raise ValueError('NATIVE_RECOVERY_REQUIRED') from None
                    raise
                state = new_state
                results.append({'browser': browser, 'registered': True})
            except (ValueError, OSError, subprocess.SubprocessError) as error:
                code = str(error).split(':', 1)[0]
                results.append({'browser': browser, 'registered': False, 'error': code if code.startswith('NATIVE_') else 'NATIVE_PREPARATION_FAILED'})
    return onboarding_status(home, registry=registry, host_namespace=host_namespace) | {'results': results}


def ready_registration(home, browser, record, registry, namespace):
    try:
        manifest = manifest_path(home, browser, namespace)
        launcher = plain(record['launcher'])
        expected = host_manifest(browser, namespace, launcher)
        return (record['namespace'] == namespace and record['stamp'] == launcher_stamp(home, browser, namespace, record['executable']) and
                same_path(record['manifest'], str(manifest)) and launcher.parent == manifest.parent and launcher.is_file() and
                Path(record['executable']).is_file() and read(manifest, None) == expected and
                record['launcher_sha256'] == hashlib.sha256(launcher.read_bytes()).hexdigest() and
                bool(ready_extension(home, browser, record)) and
                bool(registry.get(registry_key(browser, namespace))) and
                all(same_path(item, str(manifest)) for item in registry.get(registry_key(browser, namespace))))
    except (KeyError, OSError, TypeError, ValueError):
        return False


def onboarding_status(home, *, registry=None, host_namespace=HOST_NAMESPACE):
    rows = detected_browsers()
    state = config(home)
    if registry is None and os.name == 'nt':
        registry = Registry()
    records = state['browsers']
    selected = [browser for browser in BROWSERS if browser in records and records[browser].get('namespace') == host_namespace]
    ready = [browser for browser in selected if registry and ready_registration(home, browser, records[browser], registry, host_namespace)]
    sources = Sources(home).list()
    connected = [source for source in sources if source['enabled'] and source['synced_at'] is not None]
    ready_sources = [source for source in connected if source['browser'] in ready]
    all_connected = bool(ready) and set(ready) == {source['browser'] for source in ready_sources}
    if not any(row['installed'] and row['supported'] for row in rows):
        status = 'browser_unavailable'
    elif not selected and connected and any(source['browser'] is None for source in connected):
        status = 'ready'
    elif not selected or set(ready) != set(selected):
        status = 'selection_required'
    elif not all_connected:
        status = 'awaiting_extension'
    else:
        status = 'ready'
    for row in rows:
        row['selected'] = row['id'] in selected
        row['native_ready'] = row['id'] in ready
        if row['id'] in selected:
            row['extension_path'] = ready_extension(home, row['id'], records[row['id']])
        row['connected_sources_count'] = sum(1 for source in connected if source['browser'] == row['id'])
    actions = {'browser_unavailable': '安装或检查支持的浏览器。', 'selection_required': '在对话中选择并准备常用浏览器。',
               'awaiting_extension': '在选定浏览器的目标配置安装/启用扩展，等待自动连接。', 'ready': '已有来源完成首次认证同步。新会话仍需实时刷新。'}
    from .native_verify import verification_status
    verification = verification_status(home, source_rows=sources)
    return {'state': status, 'detected_browsers': rows, 'selected_browsers': selected, 'ready_browsers': ready,
            'extension_version': read(ROOT / 'extension/manifest.json')['version'], 'connected_sources_count': len(connected),
            'legacy_sources_count': sum(source['browser'] is None for source in connected),
            'manual_install_required': status == 'awaiting_extension', 'compiler_available': bool(compiler_path()),
            'verification_ready': verification['verification_ready'], 'verification': verification,
            'next_action': actions[status]}


def connection(home, browser, namespace, stamp, caller, request):
    if browser not in BROWSERS or not BROWSERS[browser][2]:
        raise ValueError('NATIVE_BROWSER_UNVERIFIED')
    record = config(home)['browsers'].get(browser, {})
    if (not record or not isinstance(stamp, str) or not re.fullmatch(r'[0-9a-f]{64}', stamp) or
            not isinstance(namespace, str) or record.get('stamp') != stamp or record.get('namespace') != namespace):
        raise ValueError('NATIVE_NOT_PREPARED')
    if not isinstance(request, dict) or set(request) != {'type', 'protocol', 'instance_id', 'origin', 'issued_at'} or request['type'] != 'connect' or type(request['protocol']) is not int or request['protocol'] != PROTOCOL:
        raise ValueError('NATIVE_PROTOCOL_INVALID')
    origin = request['origin']
    if browser == 'firefox':
        allowed = (len(caller) == 2 and same_path(caller[0], record['manifest']) and caller[1] == FIREFOX_ID and
                   isinstance(origin, str) and bool(re.fullmatch(r'moz-extension://[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', origin)))
    else:
        expected = 'chrome-extension://' + extension_id()
        allowed = (len(caller) in (1, 2) and caller[0] in {expected, expected + '/'} and
                   (len(caller) == 1 or bool(re.fullmatch(r'--parent-window=\d+', caller[1]))) and origin == expected)
    if not allowed:
        raise ValueError('NATIVE_EXTENSION_UNAUTHORIZED')
    instance = request['instance_id']
    if not isinstance(instance, str) or not re.fullmatch(r'[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}', instance):
        raise ValueError('NATIVE_INSTANCE_INVALID')
    issued = request['issued_at']
    if type(issued) is not int or abs(int(time.time() * 1000) - issued) > 120000:
        raise ValueError('NATIVE_REQUEST_EXPIRED')
    value = Sources(home).create(BROWSERS[browser][0] + ' · ' + instance[:8],
                                 'native-v1|' + browser + '|' + instance,
                                 native={'browser': browser, 'instance': instance, 'origin': origin})
    if not value['enabled']:
        raise ValueError('NATIVE_SOURCE_DISABLED')
    runtime = ensure(home)
    return {'ok': True, 'protocol': PROTOCOL, 'pairing': {'endpoint': 'http://127.0.0.1:' + str(runtime['port']),
            'source_id': value['id'], 'secret': value['secret'], 'store_id': value.get('store_id', 'firefox-default' if browser == 'firefox' else '')}}


def native_host(home, browser, namespace, stamp, caller, inp=None, out=None):
    """A single framed JSON request and response, never stdout diagnostic text."""
    inp = inp if inp is not None else sys.stdin.buffer
    out = out if out is not None else sys.stdout.buffer
    try:
        header = inp.read(4)
        if len(header) != 4:
            raise ValueError('NATIVE_FRAME_INVALID')
        size, = struct.unpack('<I', header)
        if not 0 < size <= MAX_REQUEST:
            raise ValueError('NATIVE_FRAME_INVALID')
        body = inp.read(size)
        if len(body) != size:
            raise ValueError('NATIVE_FRAME_INVALID')
        result = connection(home, browser, namespace, stamp, caller, json.loads(body))
    except Exception as error:
        code = str(error).split(':', 1)[0] if isinstance(error, ValueError) else ''
        result = {'ok': False, 'error': code if re.fullmatch(r'NATIVE_[A-Z_]+', code) else 'NATIVE_CONNECTION_FAILED'}
    data = json.dumps(result, separators=(',', ':')).encode('utf-8')
    out.write(struct.pack('<I', len(data)) + data)
    out.flush()
