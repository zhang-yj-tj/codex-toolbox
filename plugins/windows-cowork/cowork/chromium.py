"""Page-level control only for fresh browser processes started by this MCP."""
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import queue
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
from urllib.parse import urlsplit

from .backend import BackendError, plain
from .uia_worker import observation

ROOT = Path(__file__).resolve().parent
# The optional dependency is the same offline archive as isolated-browser.
PLAYWRIGHT = '48c71e982a7bfa578df2dd534f26aab915d19e85ea7aa931ea550da25ef30890'


def browser_executable(path):
    image = PureWindowsPath(path)
    for key in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA'):
        base = PureWindowsPath(os.environ.get(key, ''))
        if base.is_absolute() and len(base.drive) == 2 and image in (
                base / 'Microsoft/Edge/Application/msedge.exe', base / 'Google/Chrome/Application/chrome.exe'):
            return True
    return False


def browser_target(target):
    return (target.get('class') == 'Chrome_WidgetWin_1' and target.get('enabled') and
            target.get('taskbar_eligible') and target.get('access', {}).get('status') == 'available'
            and browser_executable(target.get('executable') or ''))


def validate_launch(executable, url, mode, arguments, directory):
    if mode != 'shared' or not browser_executable(executable) or arguments or directory:
        raise ValueError('BROWSER_LAUNCH_OPTIONS_UNSUPPORTED')
    if not isinstance(url, str) or len(url) > 4096 or re.search(r'[\x00-\x20\\\x7f]', url):
        raise ValueError('BROWSER_HTTP_URL_REQUIRED')
    try:
        parts = urlsplit(url)
        if parts.scheme not in ('http','https') or not parts.hostname or parts.username is not None or parts.port == 0:
            raise ValueError
    except ValueError:
        raise ValueError('BROWSER_HTTP_URL_REQUIRED') from None


def node_runtime():
    configured = os.environ.get('ISOLATED_BROWSER_NODE')
    if configured and not PureWindowsPath(configured).is_absolute():
        raise BackendError('BROWSER_NODE_REQUIRED')
    node = configured or shutil.which('node.exe')
    if not node or len(PureWindowsPath(node).drive) != 2 or PureWindowsPath(node).name.lower() != 'node.exe':
        raise BackendError('BROWSER_NODE_REQUIRED')
    path = plain(node)
    if not path.is_file():
        raise BackendError('BROWSER_NODE_REQUIRED')
    try:
        result = subprocess.run([str(path), '--version'], capture_output=True, timeout=5,
                                env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','TEMP','TMP'}},
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.SubprocessError):
        raise BackendError('BROWSER_NODE_UNAVAILABLE') from None
    version = re.fullmatch(rb'v(\d+)\.\d+\.\d+', result.stdout.strip())
    if result.returncode or not version or int(version[1]) < 20:
        raise BackendError('BROWSER_NODE_VERSION_UNSUPPORTED')
    return path


def driver(directory):
    # Never import a neighbouring plugin as executable Python. Only use the
    # exact bundled Playwright build, after checking the archive bytes.
    package = ROOT.parent
    if package.name == 'windows-cowork':
        candidates = [package.parent / 'isolated-browser']
    else:
        sibling = package.parent.parent / 'isolated-browser'
        candidates = [p for p in sibling.iterdir() if re.fullmatch(r'\d+\.\d+\.\d+', p.name)] if sibling.is_dir() else []
    for folder in candidates:
        archive = plain(folder / 'vendor/playwright-core.tgz')
        if not archive.is_file() or archive.stat().st_size > 32 * 1024 * 1024:
            continue
        raw = archive.read_bytes()
        if hashlib.sha256(raw).hexdigest() != PLAYWRIGHT:
            continue
        with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as tar:
            for item in tar:
                path = PurePosixPath(item.name)
                if (not path.parts or path.parts[0] != 'package' or '..' in path.parts or
                        ':' in item.name or '\\' in item.name or not (item.isfile() or item.isdir())):
                    raise BackendError('BROWSER_DRIVER_ARCHIVE_INVALID')
                if item.isfile():
                    target = directory.joinpath(*path.parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open('xb') as file:
                        file.write(tar.extractfile(item).read())
        return directory / 'package/index.js'
    raise BackendError('BROWSER_DRIVER_UNAVAILABLE: matching installed isolated-browser required')


def interaction(before):
    after = observation()
    desktop = before['desktop'] != after['desktop']
    focus = before['foreground'] != after['foreground']
    moved = before['cursor'] != after['cursor']
    activity = before['input'] != after['input']
    return {'desktop_changed':desktop,'foreground_changed':focus,'cursor_changed':moved,
            'input_activity_observed':activity,'possible_interference':desktop or focus or (moved and not activity)}


class BrowserWindow:
    def __init__(self, executable):
        node = node_runtime()
        self.lock = threading.Lock()
        self.replies = queue.Queue()
        self.blocked = False
        self.writes_blocked = False
        self.identity = None
        self.tmp = tempfile.TemporaryDirectory(prefix='cw-browser-')
        try:
            entry = driver(Path(self.tmp.name))
            allow = {'PATH','PATHEXT','SYSTEMROOT','WINDIR','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA',
                     'PROGRAMFILES','PROGRAMFILES(X86)','PROGRAMDATA','HOMEDRIVE','HOMEPATH','COMSPEC'}
            self.process = subprocess.Popen(
                [str(node), str(ROOT / 'browser.cjs'), str(entry), str(executable)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env={k:v for k,v in os.environ.items() if k.upper() in allow}, creationflags=subprocess.CREATE_NO_WINDOW)
        except BaseException:
            self.tmp.cleanup()
            raise
        self.reader = threading.Thread(target=self.read,daemon=True)
        self.reader.start()

    def read(self):
        try:
            for line in self.process.stdout:
                self.replies.put(json.loads(line))
        except (OSError, ValueError):
            self.blocked = True
            self.disconnect()
        finally:
            self.replies.put(None)
            self.process.wait()
            self.process.stdout.close()
            self.tmp.cleanup()

    def request(self, op, **kwargs):
        write = op in ('launch','navigate','invoke','capture')
        if self.blocked or self.process.poll() is not None:
            raise BackendError('BROWSER_BRIDGE_UNAVAILABLE')
        if self.writes_blocked and op in ('invoke','navigate'):
            raise BackendError('BROWSER_RESULT_UNKNOWN')
        try:
            before = observation()
        except (ValueError, OSError):
            raise BackendError('INPUT_OBSERVATION_UNAVAILABLE') from None
        try:
            self.process.stdin.write((json.dumps({'op':op,**kwargs})+'\n').encode())
            self.process.stdin.flush()
            reply = self.replies.get(timeout={'launch':35,'navigate':22}.get(op,12))
            flags = interaction(before)
        except (queue.Empty, ValueError, OSError):
            self.blocked = True
            raise BackendError('BROWSER_REPLY_UNKNOWN',write) from None
        if (not isinstance(reply,dict) or reply.get('op') != op or
                ('error' not in reply and not isinstance(reply.get('result'), dict))):
            self.blocked = True
            raise BackendError('BROWSER_REPLY_UNKNOWN',write)
        uncertain = reply.get('uncertain',False)
        if flags['possible_interference']:
            self.blocked = True
        if uncertain:
            self.writes_blocked = True
        if 'error' in reply:
            raise BackendError(reply['error'],uncertain or (write and self.blocked),flags)
        return {**reply['result'],'interaction':flags}

    def disconnect(self):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        if threading.current_thread() is not self.reader:
            self.reader.join(timeout=5)
