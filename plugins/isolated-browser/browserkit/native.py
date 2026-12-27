"""Current-user native messaging onboarding for explicitly selected browsers."""
from pathlib import Path, PureWindowsPath
import base64
import ctypes
import hashlib
import json
import ntpath
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid

from .auth import Sources, SYNC_TIMEOUT, ensure
from .chrome_load import MISSING, inspect_chrome_registration, inspect_chromium_registration, local_state, local_windows_path
from .desktop_registry import desktop_registration, package_home
from .state import atomic, lease, plain, read

ROOT = Path(__file__).resolve().parents[1]
HOST_NAMESPACE = 'com.codextoolbox.isolated_browser'
PROTOCOL = 1
MAX_REQUEST = 16 * 1024
FIREFOX_ID = 'isolated-browser-login@zhang-yj.local'
EXTENSION_FILES = ('manifest.json', 'background.js', 'options.html', 'options.js')
CHROME_HOST_ROOT = r'Software\Google\Chrome\NativeMessagingHosts'
CHROMIUM_HOST_ROOTS = (r'Software\Chromium\NativeMessagingHosts', CHROME_HOST_ROOT)
EXPERIMENTAL_BROWSERS = frozenset({'360se', '360chromex'})
UNCONFIRMED_CORE_BROWSERS = frozenset({'360chrome'})
BROWSERS = {
    'chrome': ('Google Chrome', ('Google/Chrome/Application/chrome.exe',), (CHROME_HOST_ROOT,), 'chrome://extensions'),
    'edge': ('Microsoft Edge', ('Microsoft/Edge/Application/msedge.exe',), (r'Software\Microsoft\Edge\NativeMessagingHosts',), 'edge://extensions'),
    'firefox': ('Mozilla Firefox', ('Mozilla Firefox/firefox.exe',), (r'Software\Mozilla\NativeMessagingHosts',), 'about:debugging#/runtime/this-firefox'),
    '360se': ('360安全浏览器', ('360se6/Application/360se.exe', '360/360se6/Application/360se.exe'), CHROMIUM_HOST_ROOTS, 'chrome://extensions'),
    '360chrome': ('360极速浏览器', ('360Chrome/Chrome/Application/360chrome.exe', '360/360Chrome/Chrome/Application/360chrome.exe'), (), None),
    '360chromex': ('360极速浏览器X', ('360ChromeX/Chrome/Application/360ChromeX.exe', '360/360ChromeX/Chrome/Application/360ChromeX.exe'), CHROMIUM_HOST_ROOTS, 'chrome://extensions'),
    'brave': ('Brave', ('BraveSoftware/Brave-Browser/Application/brave.exe',), (), None),
}


def extension_id():
    key = read(ROOT / 'extension/manifest.json')['key']
    digest = hashlib.sha256(base64.b64decode(key, validate=True)).hexdigest()[:32]
    return ''.join(chr(97 + int(c, 16)) for c in digest)


def selectable_browsers():
    return [browser for browser, (_, _, roots, _) in BROWSERS.items() if roots]


def app_paths(executable):
    """Discover custom installations using Windows' documented read-only App Paths."""
    if os.name != 'nt':
        return []
    import winreg
    key = r'Software\Microsoft\Windows\CurrentVersion\App Paths' + '\\' + executable
    candidates = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as handle:
                    value, kind = winreg.QueryValueEx(handle, None)
                if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) and isinstance(value, str):
                    path = Path(os.path.expandvars(value.strip('"')))
                    if re.fullmatch(r'[A-Za-z]:', path.drive) and path.is_absolute() and path.name.lower() == executable.lower():
                        candidates.append(path)
            except OSError:
                continue
    return candidates


def detected_browsers():
    rows = []
    for ident, (name, suffixes, registry, url) in BROWSERS.items():
        candidates = []
        executable = Path(suffixes[0]).name
        explicit = os.environ.get('ISOLATED_BROWSER_EXECUTABLE')
        if explicit and Path(explicit).name.lower() == executable.lower():
            candidates.append(Path(explicit))
        for base in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA', 'APPDATA'):
            if os.environ.get(base):
                candidates.extend(Path(os.environ[base]) / suffix for suffix in suffixes)
        candidates.extend(app_paths(executable))
        path = None
        for candidate in candidates:
            # Registry/environment discovery must not probe network shares or
            # let an unrelated linked or inaccessible candidate break setup.
            if os.name == 'nt' and not re.fullmatch(r'[A-Za-z]:', candidate.drive):
                continue
            try:
                candidate = plain(candidate)
                if candidate.is_file():
                    path = str(candidate)
                    break
            except (OSError, ValueError):
                continue
        supported = bool(registry and os.name == 'nt')
        if ident in UNCONFIRMED_CORE_BROWSERS:
            compatibility = 'requires_modern_core'
            instructions = '传统360极速浏览器13使用 Chromium 86；此扩展需要 Chromium 120 或更新内核和 Manifest V3。当前无法确认此产品路径的内核兼容性，暂不提供自动接入。'
        elif supported and ident in EXPERIMENTAL_BROWSERS:
            compatibility = 'experimental'
            instructions = ('需要支持 Manifest V3 的 Chromium 120 或更新内核。打开扩展管理页（可尝试 ' + url +
                            '），启用开发者模式并加载已解压扩展。原生消息适配尚未实机验证，请以实际同步结果为准。')
        elif supported and ident == 'firefox':
            compatibility = 'experimental'
            instructions = '在 about:debugging 临时加载 manifest.json（重启需重新加载）；长期安装需要浏览器签名。'
        elif supported:
            compatibility = 'supported'
            instructions = '打开 ' + url + '，启用开发者模式并加载已解压扩展。'
        else:
            compatibility = 'unsupported'
            instructions = '此浏览器的自动接入尚未验证。'
        rows.append({'id': ident, 'display_name': name, 'installed': path is not None,
                     'supported': supported, 'compatibility': compatibility, 'executable': path, 'extension_path': None,
                     'install_instructions': instructions})
    return rows


def compiler_path():
    windows = Path(os.environ.get('WINDIR', r'C:\Windows'))
    return next((p for p in (windows / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe',
                             windows / 'Microsoft.NET/Framework/v4.0.30319/csc.exe') if p.is_file()), None)


def extension_payload(folder, *, browser=None):
    files = {name: plain(folder / name).read_bytes() for name in EXTENSION_FILES}
    manifest = json.loads(files['manifest.json'])
    if browser == 'firefox':
        # Gecko uses a background script and its own signing ID; all runtime assets stay shared.
        manifest['background'] = {'scripts': [manifest['background']['service_worker']]}
        manifest.pop('key')
        manifest.pop('minimum_chrome_version')
        manifest['browser_specific_settings'] = {'gecko': {'id': FIREFOX_ID, 'strict_min_version': '140.0',
            'data_collection_permissions': {'required': ['authenticationInfo', 'browsingActivity']}}}
        files['manifest.json'] = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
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
    version, digest, files = extension_payload(ROOT / 'extension', browser=browser)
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

    def desktop(self, key, manifest, *, prepare=False):
        if not package_home(manifest):
            return 'local'
        return desktop_registration(key, manifest, prepare=prepare)


def registry_keys(browser, namespace=HOST_NAMESPACE):
    return tuple(root + '\\' + namespace + '.' + browser for root in BROWSERS[browser][2])


def registry_key(browser, namespace=HOST_NAMESPACE):
    return registry_keys(browser, namespace)[0]


def registration_matches(registry, browser, namespace, manifest):
    return registry_diagnostic(registry, browser, namespace, manifest) == 'registered'


def desktop_diagnostic(registry, browser, namespace, manifest, *, prepare=False):
    # Explicit test namespaces use only their private registrations. Read
    # every candidate before modifying any one of them.
    if namespace != HOST_NAMESPACE or not hasattr(registry, 'desktop'):
        return 'local'
    checks = [registry.desktop(key, manifest, prepare=prepare) for key in registry_keys(browser, namespace)]
    for status in ('conflict', 'unreadable', 'missing'):
        if status in checks:
            return status
    if all(status == 'local' for status in checks):
        return 'local'
    return 'registered' if all(status == 'registered' for status in checks) else 'unreadable'


def registry_diagnostic(registry, browser, namespace, manifest):
    try:
        values = [registry.get(key) for key in registry_keys(browser, namespace)]
    except OSError:
        return 'registration_unreadable'
    if any(not same_path(entry, str(manifest)) for entries in values for entry in entries):
        return 'registration_conflict'
    if not values or any(not entries for entries in values):
        return 'registration_missing'
    desktop = desktop_diagnostic(registry, browser, namespace, manifest)
    if desktop not in ('registered', 'local'):
        return 'desktop_registration_' + desktop
    return 'registered'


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


def local_windows_drive(anchor):
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
    kernel.GetDriveTypeW.restype = ctypes.c_uint
    return kernel.GetDriveTypeW(anchor) in (2, 3, 5, 6)  # local removable, fixed, optical or RAM drive


def reserved_windows_component(part):
    # pathlib's Windows is_reserved method was superseded by ntpath.isreserved.
    # Look up the old method only on Python versions without the newer API.
    isreserved = getattr(ntpath, 'isreserved', None)
    return isreserved(part) if isreserved is not None else PureWindowsPath(part).is_reserved()


def python_binding(value):
    """Validate the interpreter locally before inspecting any part of its path."""
    if not isinstance(value, str) or not value:
        raise ValueError('NATIVE_PYTHON_BINDING_INVALID')
    if os.name == 'nt':
        try:
            windows = local_windows_path(value)
            if any(reserved_windows_component(part) for part in windows.parts[1:]) or not local_windows_drive(windows.anchor):
                raise ValueError('Invalid local Windows path')
            # Inspect root to leaf so an existing junction or symlink cannot
            # redirect an earlier exists/stat call to another volume or share.
            path = Path(str(windows))
            present = local_state(path)
        except (ValueError, OSError):
            raise ValueError('NATIVE_PYTHON_BINDING_INVALID') from None
    else:
        path = Path(value)
        if not path.is_absolute() or value.startswith('//') or '..' in path.parts:
            raise ValueError('NATIVE_PYTHON_BINDING_INVALID')
        path = path.resolve()
        present = path.is_file()
    if not present:
        raise FileNotFoundError('NATIVE_PYTHON_MISSING')
    return str(path)


def node_binding(value=None):
    # A browser-started native host does not inherit the Codex runtime PATH.
    # Save a local, absolute executable during preparation. Never execute a
    # saved path during a status check.
    discover = value is None
    if discover:
        value = shutil.which(os.environ.get('ISOLATED_BROWSER_NODE') or 'node')
    if not value:
        raise ValueError('NATIVE_NODE_MISSING')
    try:
        node = python_binding(value)
    except FileNotFoundError:
        raise ValueError('NATIVE_NODE_MISSING') from None
    except (ValueError, OSError):
        raise ValueError('NATIVE_NODE_BINDING_INVALID') from None
    if os.name == 'nt' and Path(node).name.lower() != 'node.exe':
        raise ValueError('NATIVE_NODE_BINDING_INVALID')
    if discover:
        result = subprocess.run([node, '--version'], capture_output=True, timeout=5,
                                env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','TEMP','TMP'}},
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        version = re.fullmatch(rb'v([0-9]+)\.[0-9]+\.[0-9]+', result.stdout.strip())
        if result.returncode or not version or int(version[1]) < 20:
            raise ValueError('NATIVE_NODE_VERSION_UNSUPPORTED')
    return node


def launcher_stamp(home, browser, namespace, executable, *, python=None, node=None):
    interpreter = python if python is not None else python_binding(sys.executable)
    inputs = [str(plain(home)), browser, namespace, str(ROOT), interpreter, executable, node,
              hashlib.sha256((ROOT / 'native-launcher.cs').read_bytes()).hexdigest()]
    return hashlib.sha256(json.dumps(inputs, ensure_ascii=False).encode()).hexdigest()


def compile_launcher(path, *, home, browser, namespace, executable, stamp, python, node=None):
    compiler = compiler_path()
    if not compiler:
        raise ValueError('NATIVE_COMPILER_UNAVAILABLE: Windows .NET Framework csc.exe is missing')
    path.parent.mkdir(parents=True, exist_ok=True)
    values = {'Python': python, 'Node': node or node_binding(), 'Entry': str(ROOT / 'main.py'), 'Home': str(plain(home)),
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
    if not browsers or any(browser not in selectable_browsers() or browser not in choices or not choices[browser]['supported'] or not choices[browser]['installed'] for browser in browsers):
        raise ValueError('NATIVE_BROWSER_SELECTION_REQUIRED: select an installed, supported browser')
    registry = registry or Registry()
    results = []
    with lease(home, 'native-install', timeout=15):
        state = config(home)
        for browser in dict.fromkeys(browsers):
            try:
                executable = choices[browser]['executable']
                manifest = manifest_path(home, browser, host_namespace)
                keys = registry_keys(browser, host_namespace)
                existing = [item for key in keys for item in registry.get(key)]
                desktop = desktop_diagnostic(registry, browser, host_namespace, manifest)
                if desktop == 'unreadable':
                    raise ValueError('NATIVE_DESKTOP_REGISTRATION_UNREADABLE')
                if (desktop == 'conflict' or any(not same_path(item, str(manifest)) for item in existing) or
                        ((existing or desktop == 'registered' or manifest.exists()) and not owned_manifest(manifest, browser, host_namespace))):
                    raise ValueError('NATIVE_REGISTRATION_CONFLICT: existing native host must be inspected')
                python = python_binding(sys.executable)
                node = node_binding()
                stamp = launcher_stamp(home, browser, host_namespace, executable, python=python, node=node)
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
                    compile_launcher(launcher, home=home, browser=browser, namespace=host_namespace, executable=executable, stamp=stamp, python=python, node=node)
                extension = prepare_extension(home, browser)
                record = {'stamp': stamp, 'namespace': host_namespace, 'manifest': str(manifest),
                          'launcher': str(launcher), 'launcher_sha256': hashlib.sha256(launcher.read_bytes()).hexdigest(),
                          'executable': executable, 'python': python, 'node': node, 'entry': str(ROOT / 'main.py'), **extension}
                new_state = state | {'browsers': state['browsers'] | {browser: record}}
                previous_manifest = manifest.read_bytes() if manifest.is_file() else None
                new_manifest = host_manifest(browser, host_namespace, launcher)
                try:
                    atomic(manifest, new_manifest)
                    for key in keys:
                        current = registry.get(key)
                        if any(not same_path(item, str(manifest)) for item in current):
                            raise ValueError('NATIVE_REGISTRATION_CONFLICT')
                        if not current:
                            registry.set(key, str(manifest))
                    if desktop == 'missing':
                        status = desktop_diagnostic(registry, browser, host_namespace, manifest, prepare=True)
                        if status != 'registered':
                            raise ValueError('NATIVE_DESKTOP_REGISTRATION_' + status.upper())
                    if not registration_matches(registry, browser, host_namespace, manifest):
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


def registration_diagnostic(home, browser, record, registry, namespace):
    """Static, current-user readback. Never run the host or disclose its private paths."""
    if registry is None:
        return 'registration_unavailable'
    try:
        manifest = manifest_path(home, browser, namespace)
        registration = registry_diagnostic(registry, browser, namespace, manifest)
        if registration != 'registered':
            return registration
        if record['namespace'] != namespace or not same_path(record['manifest'], str(manifest)):
            return 'manifest_binding_mismatch'
        launcher = plain(record['launcher'])
        if launcher.parent != manifest.parent or not re.fullmatch(r'host-[0-9a-f]{64}\.exe', launcher.name):
            return 'launcher_binding_mismatch'
        if not manifest.is_file():
            return 'manifest_missing'
        if read(manifest) != host_manifest(browser, namespace, launcher):
            return 'manifest_invalid'
        if not launcher.is_file():
            return 'launcher_missing'
        if record['launcher_sha256'] != hashlib.sha256(launcher.read_bytes()).hexdigest():
            return 'launcher_changed'
        if not Path(record['executable']).is_file():
            return 'browser_executable_missing'
        # Records made before 0.1.10 did not record which interpreter was
        # compiled into the host. Preserve them and request re-preparation if
        # their original binding cannot be validated by this entry.
        if 'python' in record or 'entry' in record:
            if not same_path(record['entry'], str(ROOT / 'main.py')):
                return 'launcher_entry_changed'
            if not (ROOT / 'main.py').is_file():
                return 'launcher_entry_missing'
            try:
                python = python_binding(record['python'])
            except FileNotFoundError:
                return 'launcher_python_missing'
            except ValueError:
                return 'launcher_python_binding_invalid'
            if not same_path(record['python'], python):
                return 'launcher_python_binding_mismatch'
            if not record.get('node'):
                return 'launcher_binding_changed'
            try:
                node = node_binding(record['node'])
            except ValueError as error:
                return 'launcher_node_missing' if str(error) == 'NATIVE_NODE_MISSING' else 'launcher_node_binding_invalid'
            stamp = launcher_stamp(home, browser, namespace, record['executable'], python=python, node=node)
        else:
            stamp = launcher_stamp(home, browser, namespace, record['executable'])
        if record['stamp'] != stamp:
            return 'launcher_binding_changed'
        if not ready_extension(home, browser, record):
            return 'extension_copy_invalid'
        return 'ready'
    except OSError:
        return 'registration_unreadable'
    except (KeyError, TypeError, ValueError):
        return 'registration_invalid'


def ready_registration(home, browser, record, registry, namespace):
    return registration_diagnostic(home, browser, record, registry, namespace) == 'ready'


def onboarding_context(home):
    """Opaque comparison hints for distinct processes, homes and HKCU contexts."""
    def digest(value):
        return hashlib.sha256(value).hexdigest()[:16]

    result = {'home_fingerprint': digest(os.path.normcase(str(plain(home))).encode('utf-8')),
              'registry_account_fingerprint': None}
    if os.name != 'nt':
        return result
    from ctypes import wintypes
    try:
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        security = ctypes.WinDLL('advapi32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        security.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        security.GetTokenInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        security.GetLengthSid.argtypes = [ctypes.c_void_p]
        security.GetLengthSid.restype = wintypes.DWORD
        token = wintypes.HANDLE()
        if not security.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            return result
        try:
            size = wintypes.DWORD()
            security.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
            if not 0 < size.value <= 4096:
                return result
            storage = ctypes.create_string_buffer(size.value)
            if security.GetTokenInformation(token, 1, storage, size, ctypes.byref(size)):
                sid = ctypes.cast(storage, ctypes.POINTER(ctypes.c_void_p)).contents.value
                length = security.GetLengthSid(sid) if sid else 0
                if 0 < length <= 68 and ctypes.addressof(storage) <= sid <= ctypes.addressof(storage) + size.value - length:
                    result['registry_account_fingerprint'] = digest(ctypes.string_at(sid, length))
        finally:
            kernel.CloseHandle(token)
    except (OSError, ValueError):
        pass
    return result


def chrome_extension_load(home, *, record=None, prepared_path=None):
    """Only report Chrome registration metadata for an explicitly selected browser."""
    return chromium_extension_load(home, 'chrome', record=record, prepared_path=prepared_path)


def chromium_extension_load(home, browser, *, record=None, prepared_path=None):
    """Only report a selected Chrome/Edge browser's standard current-user configuration."""
    if browser not in {'chrome', 'edge'}:
        raise ValueError('Unsupported Chromium registration diagnostic')
    try:
        if record is None:
            record = config(home)['browsers'].get(browser, {})
        if record.get('namespace') != HOST_NAMESPACE:
            return None
        prepared = prepared_path or ready_extension(home, browser, record)
        if prepared:
            return (inspect_chrome_registration(ROOT, prepared, extension_id()) if browser == 'chrome'
                    else inspect_chromium_registration(ROOT, prepared, extension_id(), browser=browser))
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return {'state': 'unknown', 'profile_count': None, 'evidence': browser + '_preferences',
            'source_binding_verified': False}


def onboarding_status(home, *, registry=None, host_namespace=HOST_NAMESPACE):
    rows = detected_browsers()
    state = config(home)
    if registry is None and os.name == 'nt':
        registry = Registry()
    records = state['browsers']
    selected = [browser for browser in BROWSERS if browser in records and records[browser].get('namespace') == host_namespace]
    diagnoses = {browser: registration_diagnostic(home, browser, records[browser], registry, host_namespace) for browser in selected}
    ready = [browser for browser in selected if diagnoses[browser] == 'ready']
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
    chrome_load = None
    registration_hints = []
    for row in rows:
        row['selected'] = row['id'] in selected
        row['native_ready'] = row['id'] in ready
        row['native_diagnostic'] = diagnoses.get(row['id'], 'not_selected')
        if row['id'] in selected:
            row['extension_path'] = ready_extension(home, row['id'], records[row['id']])
            if row['extension_path'] and records[row['id']].get('extension_version'):
                row['prepared_extension_version'] = records[row['id']]['extension_version']
            if row['id'] == 'chrome' and host_namespace == HOST_NAMESPACE:
                chrome_load = chrome_extension_load(home, record=records['chrome'], prepared_path=row['extension_path'])
                row['extension_load'] = chrome_load
            elif row['id'] == 'edge' and host_namespace == HOST_NAMESPACE:
                row['extension_load'] = chromium_extension_load(home, 'edge', record=records['edge'], prepared_path=row['extension_path'])
        row['connected_sources_count'] = sum(1 for source in connected if source['browser'] == row['id'])
        row['registered_sources_count'] = sum(1 for source in sources if source['browser'] == row['id'])
        if row['native_ready'] and not row['registered_sources_count'] and row.get('extension_load'):
            registered = row['extension_load'].get('registered_extension_version')
            prepared = row.get('prepared_extension_version')
            if registered and prepared and tuple(map(int, registered.split('.'))) < tuple(map(int, prepared.split('.'))):
                name, _, _, page = BROWSERS[row['id']]
                registration_hints.append(
                    f'{name} 登记的扩展目录为 {registered}，已准备 {prepared}。'
                    f'重新加载仍会使用原目录。请在 {page} 通过“加载解压缩的扩展”选择已准备的目录，'
                    '保留原扩展和数据，再查看同步状态。')
    actions = {'browser_unavailable': '安装或检查支持的浏览器。', 'selection_required': '在对话中选择并准备常用浏览器。',
               'awaiting_extension': '在选定浏览器的目标配置安装/启用扩展，等待自动连接。', 'ready': '已有来源完成首次认证同步。新会话仍需实时刷新。'}
    advice = None
    if chrome_load and chrome_load['state'] == MISSING:
        chrome_sources = [source for source in connected if source['browser'] == 'chrome']
        if (status == 'ready' and len(chrome_sources) == 1 and
                (chrome_sources[0].get('pending_age_seconds') or 0) >= SYNC_TIMEOUT and
                (chrome_sources[0].get('last_success_age_seconds') or 0) >= SYNC_TIMEOUT):
            status = 'awaiting_extension'
        advice = ('Chrome 标准配置登记了已缺失的旧插件缓存扩展目录；该配置与登录来源的对应关系尚未验证。'
                  '如正在使用该配置，请通过扩展管理页加载提供的持久扩展目录，保留原扩展 ID 和存储，再验证新同步。')
    from .native_verify import verification_status
    verification = verification_status(home, source_rows=sources)
    preparation_required = bool(selected and set(ready) != set(selected))
    action = ('沿用已选浏览器，核对每项本机登记诊断并重新准备未就绪的连接端。'
              if status == 'selection_required' and preparation_required else actions[status])
    return {'state': status, 'detected_browsers': rows, 'selected_browsers': selected, 'ready_browsers': ready,
            'selection_required': status == 'selection_required' and not selected,
            'preparation_required': preparation_required, 'context': onboarding_context(home),
            'extension_version': read(ROOT / 'extension/manifest.json')['version'], 'connected_sources_count': len(connected),
            'legacy_sources_count': sum(source['browser'] is None for source in connected),
            'manual_install_required': status == 'awaiting_extension', 'compiler_available': bool(compiler_path()),
            'verification_ready': verification['verification_ready'], 'verification': verification,
            'next_action': ' '.join(filter(None, [action, advice, *registration_hints]))}


def connection(home, browser, namespace, stamp, caller, request):
    if browser not in selectable_browsers():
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
    try:
        value = Sources(home).create(BROWSERS[browser][0] + ' · ' + instance[:8],
                                     'native-v1|' + browser + '|' + instance,
                                     native={'browser': browser, 'instance': instance, 'origin': origin})
    except (ValueError, OSError) as error:
        code = str(error).split(':', 1)[0]
        raise ValueError({'DPAPI_UNAVAILABLE': 'NATIVE_DPAPI_UNAVAILABLE',
                          'PAIRING_REQUEST_CONFLICT': 'NATIVE_PAIRING_CONFLICT',
                          'BUSY': 'NATIVE_SOURCE_BUSY'}.get(code, 'NATIVE_SOURCE_STATE_FAILED')) from None
    if not value['enabled']:
        raise ValueError('NATIVE_SOURCE_DISABLED')
    try:
        runtime = ensure(home)
    except (ValueError, OSError) as error:
        code = str(error).split(':', 1)[0]
        raise ValueError({'AUTH_SERVICE_UPGRADE_REQUIRED': 'NATIVE_RECEIVER_UPGRADE_REQUIRED',
                          'AUTH_PORT_IN_USE': 'NATIVE_RECEIVER_PORT_IN_USE',
                          'AUTH_RUNTIME_CHANGED': 'NATIVE_RECEIVER_RUNTIME_CHANGED',
                          'BUSY': 'NATIVE_RECEIVER_BUSY'}.get(code, 'NATIVE_RECEIVER_START_FAILED')) from None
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
