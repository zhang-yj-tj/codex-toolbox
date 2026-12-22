"""Pinned offline Playwright and a bounded, multiplexed owned Node worker."""
from pathlib import Path
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import uuid

from .state import atomic, fingerprint, lease, plain, redact, seal
from .auth import Sources
from .owned import ProcessJob

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_ASSETS = ('main.py', 'worker.cjs', 'addons.cjs', 'media.cjs', 'auth-crypto.cjs',
                  'browserkit/mpd.py', 'vendor/playwright.json', 'vendor/playwright-core.tgz',
                  'vendor/public-suffix-list.txt', 'vendor/public-suffix.json', 'vendor/public-suffix-LICENSE.txt')
RELOAD_NOTICE = ('Loaded package runtime files are unavailable. Load the current verified installed plugin in a new Codex session, '
                 'or use its declared python -B main.py --stdio entry in a separate task-owned MCP process. '
                 'Close any existing owned sessions through their original MCP while it is still running.')


def runtime_assets_status():
    unavailable = []
    for relative in RUNTIME_ASSETS:
        try:
            with plain(ROOT / relative).open('rb') as stream:
                if not stream.read(1):
                    unavailable.append(relative)
        except (OSError, ValueError):
            unavailable.append(relative)
    return {'available': not unavailable, 'unavailable': unavailable}


def require_runtime_assets():
    if not runtime_assets_status()['available']:
        raise ValueError('BROWSER_RUNTIME_RELOAD_REQUIRED: ' + RELOAD_NOTICE)


def browser_path():
    paths = [os.environ.get('ISOLATED_BROWSER_EXECUTABLE')]
    for base in ['PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA']:
        if os.environ.get(base):
            paths += [str(Path(os.environ[base]) / p) for p in ['Google/Chrome/Application/chrome.exe', 'Microsoft/Edge/Application/msedge.exe', 'BraveSoftware/Brave-Browser/Application/brave.exe']]
    return next((str(plain(p)) for p in paths if p and Path(p).is_file()), None)


def ffmpeg_path():
    configured=os.environ.get('ISOLATED_BROWSER_FFMPEG')
    candidates=[configured] if configured else [shutil.which('ffmpeg')]
    if not configured:
        candidates += [str(p) for p in (Path(sys.prefix)/'Lib/site-packages/imageio_ffmpeg/binaries').glob('ffmpeg*.exe')]
    return next((str(plain(p)) for p in candidates if p and Path(p).is_file() and re.fullmatch(r'ffmpeg[^/\\]*\.(?:exe|bin)',Path(p).name,re.I)),None) or (shutil.which('ffmpeg') if not configured else None)


def package(home):
    metadata = json.loads((ROOT / 'vendor/playwright.json').read_text())
    archive = ROOT / 'vendor/playwright-core.tgz'
    if hashlib.sha256(archive.read_bytes()).hexdigest() != metadata['sha256']:
        raise ValueError('Bundled Playwright digest mismatch')
    dest = plain(home) / 'dependencies' / metadata['sha256']
    with lease(home, 'dependencies'):
        with tarfile.open(archive, 'r:gz') as tar:
            members = tar.getmembers()
            if len(members) > 1000 or sum(m.size for m in members) > 64 * 1024 * 1024:
                raise ValueError('Dependency size exceeds the package contract')
            for m in members:
                parts = Path(m.name).parts
                target = plain(dest / m.name)
                if not parts or parts[0] != 'package' or not target.is_relative_to(dest) or not (m.isfile() or m.isdir()):
                    raise ValueError('Unsafe dependency archive')
                if m.isfile():
                    expected = tar.extractfile(m).read()
                    if target.exists() and target.read_bytes() != expected:
                        raise ValueError('Cached dependency changed; preserve it and inspect before use')
                    if not target.exists():
                        atomic(target, expected)
    return dest / 'package/index.js'


class Driver:
    def __init__(self, home):
        self.home = plain(home)
        self.process = None
        self.pending = {}
        self.lock = threading.RLock()
        self.write_lock = threading.Lock()
        self.known_secrets = set()
        self.job = None
        self.transport_ended = False

    def start(self):
        with self.lock:
            if self.process:
                if self.transport_ended:
                    raise ValueError('BROWSER_TRANSPORT_ENDED: sessions unavailable; no automatic action replay')
                if self.process.poll() is not None:
                    raise ValueError('BROWSER_WORKER_EXITED: old sessions expired; no automatic action replay')
                return
            require_runtime_assets()
            executable = browser_path()
            node = os.environ.get('ISOLATED_BROWSER_NODE') or shutil.which('node')
            if not node or not executable:
                raise ValueError('Node.js >=20 and Chrome/Edge required; open setup for paths')
            major = int(subprocess.check_output([node, '-p', 'process.versions.node.split(".")[0]'], timeout=5, text=True, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0).strip())
            if major < 20:
                raise ValueError('Node.js >=20 required')
            try:
                dependency = package(self.home)
            except OSError:
                require_runtime_assets()
                raise
            require_runtime_assets()
            namespace = self.home / 'sessions' / uuid.uuid4().hex
            namespace.mkdir(parents=True)
            atomic(namespace / '.gitignore', b'*\n')
            allowed = {'PATH', 'PATHEXT', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'USERPROFILE', 'HOMEDRIVE', 'HOMEPATH', 'HOME', 'APPDATA', 'LOCALAPPDATA', 'TEMP', 'TMP', 'LANG', 'LC_ALL', 'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'SSL_CERT_FILE'}
            self.process = subprocess.Popen([node, str(ROOT / 'worker.cjs'), str(dependency), str(namespace), executable,sys.executable,ffmpeg_path() or ''], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={k: v for k, v in os.environ.items() if k.upper() in allowed}, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0, start_new_session=os.name != 'nt')
            self.job = ProcessJob(self.process)
            threading.Thread(target=self.reader, daemon=True).start()

    def reader(self):
        try:
            while True:
                line = self.process.stdout.readline(32 * 1024 * 1024 + 1)
                if not line:
                    break
                if len(line) > 32 * 1024 * 1024:
                    raise ValueError('BROWSER_RESPONSE_LIMIT: request a smaller/chunked result')
                response = json.loads(line)
                with self.lock:
                    waiter = self.pending.get(response.get('id'))
                if waiter:
                    waiter.put(response)
        except (ValueError, OSError):
            pass
        finally:
            with self.lock:
                self.transport_ended = True
                for waiter in self.pending.values():
                    waiter.put({'error': 'BROWSER_TRANSPORT_ENDED: inspect artifacts; no automatic replay'})

    def call(self, method, params, timeout=60):
        if method in {'prepare_session', 'new_session'}:
            require_runtime_assets()
        self.start()
        if method=='action' and params.get('action')=='fill' and re.search(r'pass|secret|token|otp|auth',params.get('selector',''),re.I) and len(params.get('value',''))>=4:
            with self.lock:
                self.known_secrets.add(params['value'])
        ident = uuid.uuid4().hex
        wait = queue.Queue()
        with self.lock:
            self.pending[ident] = wait
        try:
            data = (json.dumps({'id': ident, 'method': method, 'params': params}, ensure_ascii=False) + '\n').encode()
            if len(data) > 12 * 1024 * 1024:
                raise ValueError('Request too large')
            with self.write_lock:
                self.process.stdin.write(data)
                self.process.stdin.flush()
            response = wait.get(timeout=timeout)
            if response.get('error'):
                raise ValueError(str(self.public(response['error']))[:1500])
            result = response['result']
            if 'private_capture' in result:
                # Full auth-bearing data is never returned to chat or saved as a plaintext log.
                label = 'capture-' + uuid.uuid4().hex
                target = self.home / 'captures' / (label + '.dpapi')
                atomic(target, seal(json.dumps(result['private_capture'], ensure_ascii=False).encode(), label))
                return {'encrypted_capture_path': str(target), 'encryption_label': label, 'format': 'current-user Windows DPAPI JSON', 'notice': 'Local programs may decrypt using browserkit.state.seal(..., label, True); do not paste credentials into chat'}
            return self.public(result)
        except queue.Empty:
            raise ValueError('BROWSER_CALL_TIMEOUT: inspect the same session/request; an operation may have completed, never retry with a new ID') from None
        except (BrokenPipeError, OSError):
            raise ValueError('BROWSER_PIPE_FAILED: inspect artifacts; no automatic replay') from None
        finally:
            with self.lock:
                self.pending.pop(ident, None)

    def public(self, value):
        with self.lock:
            secrets = sorted(self.known_secrets, key=len, reverse=True)
        def clean(item, content=False):
            if isinstance(item,dict):
                identifiers={'session_id','session_key','session_ticket','page_id','frame_id','network_id','download_id','stream_id','source_id','id'}
                return {k:v if not content and k in identifiers else clean(v,content or k in {'value','headers','response_headers','post_data','body_preview'}) for k,v in item.items()}
            if isinstance(item,list):return [clean(v,content) for v in item]
            if isinstance(item,str):
                for secret in secrets:item=item.replace(secret,'[REDACTED]')
            return item
        return clean(redact(value))

    def new(self, *, _deadline=None, **params):
        if not runtime_assets_status()['available']:
            # A still-running worker may already have created this session.
            # Preserve recovery of that receipt without allowing a fresh creation.
            if self.process:
                original = self.call('resume_creation', params, timeout=10)
                if original.get('found'):
                    return original['session']
            require_runtime_assets()
        source_id = params.get('source_id')
        if source_id:
            deadline = time.monotonic() + 58
            if _deadline is None:
                original = self.call('resume_creation', params)
            else:
                deadline = min(deadline, _deadline)
                original = self.call('resume_creation', params, timeout=min(10, max(.1, deadline - time.monotonic())))
            if original.get('found'):
                return original['session']
            sources = Sources(self.home)
            if _deadline is None:
                source = sources.refresh(source_id, pairing_timeout=5)
            else:
                wait = min(40, deadline - time.monotonic() - 10)
                if wait <= 0:
                    raise ValueError('SESSION_CREATE_DEADLINE')
                source = sources.refresh(source_id, timeout=wait, pairing_timeout=5)
            params['cookies'] = source['cookies']
            params['cookie_revision'] = source['synced_at']
            params['cookie_snapshot'] = {
                'revision': source['revision'], 'received_cookie_count': source['received_cookie_count'],
                'skipped_cookie_counts': source['skipped_cookie_counts']}
            with self.lock:
                self.known_secrets.update(c['value'] for c in source['cookies'] if len(c['value']) >= 6)
            remaining = deadline - time.monotonic()
            if remaining < 5:
                raise ValueError('SESSION_CREATE_DEADLINE: refresh completed but insufficient time to start a session; retry the same ticket and request')
            return self.call('new_session', params, timeout=remaining)
        return self.call('new_session', params)

    def close(self):
        if not self.process:
            return
        try:
            self.process.stdin.close()
            self.process.wait(timeout=8)
        except (OSError, subprocess.TimeoutExpired):
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(self.process.pid), '/T', '/F'], capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                import signal
                os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait(timeout=5)
        finally:
            if self.job:
                self.job.close()
            for stream in (self.process.stdin, self.process.stdout):
                try:
                    stream.close()
                except OSError:
                    pass
