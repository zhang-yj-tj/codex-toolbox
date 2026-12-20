"""Offline pinned browser dependency and one owned, multiplexed Node process."""
from pathlib import Path
import hashlib
import json
import os
import queue
import shutil
import subprocess
import tarfile
import threading
import uuid
from contextlib import contextmanager
import time

from .owned import ProcessJob

ROOT = Path(__file__).resolve().parents[1]


class RuntimeErrorCode(RuntimeError):
    pass


def locate_browser(config):
    candidates = [config.get('browser_path')]
    for name in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA'):
        base = os.environ.get(name)
        if base:
            candidates += [str(Path(base) / suffix) for suffix in (
                'Microsoft/Edge/Application/msedge.exe', 'Google/Chrome/Application/chrome.exe')]
    return next((str(Path(p).resolve()) for p in candidates if p and Path(p).is_file()), None)


@contextmanager
def runtime_lease(home):
    from .state import plain
    root = plain(Path(home))
    root.mkdir(parents=True, exist_ok=True)
    with plain(root / 'runtime.lock').open('a+b', buffering=0) as stream:
        if stream.seek(0, 2) == 0:
            stream.write(b'0')
        deadline = time.monotonic() + 20
        while True:
            try:
                stream.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeErrorCode('DEPENDENCY_BUSY') from None
                time.sleep(.05)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def prepare_playwright(home):
    with runtime_lease(home):
        return _prepare_playwright(home)


def _prepare_playwright(home):
    from .state import plain
    archive = ROOT / 'vendor/playwright-core.tgz'
    manifest = json.loads((ROOT / 'vendor/playwright.json').read_text(encoding='utf-8'))
    if hashlib.sha256(archive.read_bytes()).hexdigest() != manifest['sha256']:
        raise RuntimeErrorCode('DEPENDENCY_DIGEST_MISMATCH')
    destination = plain(Path(home) / 'runtime' / manifest['sha256'])
    # A complete fresh extraction avoids trusting a writable ready marker.
    if destination.exists():
        expected = {}
        with tarfile.open(archive, 'r:gz') as source:
            for entry in source:
                if entry.isfile():
                    stream = source.extractfile(entry)
                    expected[entry.name] = hashlib.sha256(stream.read()).hexdigest()
        actual = {p.relative_to(destination).as_posix(): hashlib.sha256(plain(p).read_bytes()).hexdigest()
                  for p in destination.rglob('*') if p.is_file()}
        if actual != expected:
            raise RuntimeErrorCode('DEPENDENCY_RUNTIME_CHANGED')
        return destination / 'package'
    temporary = plain(destination.parent / ('prepare-' + uuid.uuid4().hex))
    temporary.mkdir(parents=True)
    try:
        total = 0
        with tarfile.open(archive, 'r:gz') as source:
            members = source.getmembers()
            if len(members) > 10000:
                raise RuntimeErrorCode('DEPENDENCY_ARCHIVE_INVALID')
            for entry in members:
                relative = Path(entry.name)
                total += entry.size
                if (not relative.parts or relative.parts[0] != 'package' or relative.is_absolute() or
                        '..' in relative.parts or '\\' in entry.name or ':' in entry.name or
                        not (entry.isfile() or entry.isdir()) or total > 64 * 1024 * 1024):
                    raise RuntimeErrorCode('DEPENDENCY_ARCHIVE_INVALID')
                target = plain(temporary / relative)
                if entry.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with source.extractfile(entry) as stream:
                        target.write_bytes(stream.read())
        temporary.replace(destination)
    finally:
        if temporary.exists():
            # Only this uniquely named task-created extraction directory.
            shutil.rmtree(temporary)
    return destination / 'package'


class BrowserWorker:
    def __init__(self, home, config):
        self.home, self.config = Path(home), config
        self.process = None
        self.pending = {}
        self.lock = threading.RLock()
        self.write_lock = threading.Lock()
        self.job = None
        self.generation = 0
        self.on_failure = None

    def start(self):
        with self.lock:
            if self.process is not None:
                if self.process.poll() is not None:
                    self._retire(self.process)
                else:
                    return
            node = self.config.get('node_path') or shutil.which('node')
            browser = locate_browser(self.config)
            if not node or not browser:
                raise RuntimeErrorCode('NODE_OR_BROWSER_REQUIRED')
            module = prepare_playwright(self.home)
            env = {k: v for k, v in os.environ.items() if k.upper() not in (
                'NODE_OPTIONS', 'NODE_PATH', 'NODE_TLS_REJECT_UNAUTHORIZED', 'NODE_EXTRA_CA_CERTS',
                'DEBUG', 'PWDEBUG', 'LHOME_DEBUG_TEST_ORIGIN')}
            env.update(LHOME_DEBUG_PLAYWRIGHT=str(module), LHOME_DEBUG_BROWSER=browser, PWDEBUG='0')
            self.process = subprocess.Popen([node, str(ROOT / 'worker.cjs')], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            self.job = ProcessJob(self.process)
            if os.name == 'nt' and not self.job.handle:
                self.process.terminate()
                self.process.wait(timeout=5)
                self.process = None
                raise RuntimeErrorCode('OWNED_PROCESS_JOB_REQUIRED')
            self.generation += 1
            threading.Thread(target=self._read, args=(self.process, self.generation), daemon=True).start()

    def _read(self, process, generation):
        try:
            while True:
                line = process.stdout.readline(16 * 1024 * 1024 + 1)
                if not line or len(line) > 16 * 1024 * 1024:
                    break
                value = json.loads(line.decode('utf-8'))
                with self.lock:
                    target = self.pending.get(value.get('id')) if self.process is process and self.generation == generation else None
                if target:
                    target.put(value)
        except (OSError, ValueError):
            pass
        finally:
            self._retire(process)

    def _retire(self, process):
        callback = None
        with self.lock:
            if self.process is not process:
                return
            self.process = None
            if self.job:
                self.job.close()
                self.job = None
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            for target in self.pending.values():
                target.put({'ok': False, 'error': 'BROWSER_WORKER_EXITED'})
            callback = self.on_failure
        if callback:
            callback()

    def call(self, op, args=None, timeout=40):
        self.start()
        ident, result = uuid.uuid4().hex, queue.Queue()
        with self.lock:
            process = self.process
            if process is None:
                raise RuntimeErrorCode('BROWSER_WORKER_EXITED')
            self.pending[ident] = result
        try:
            raw = (json.dumps({'id': ident, 'op': op, 'args': args or {}}, ensure_ascii=False) + '\n').encode('utf-8')
            with self.write_lock:
                process.stdin.write(raw)
                process.stdin.flush()
            try:
                value = result.get(timeout=timeout)
            except queue.Empty:
                self._retire(process)
                raise RuntimeErrorCode('BROWSER_OPERATION_UNKNOWN') from None
            if not value.get('ok'):
                code = value.get('error')
                if op == 'write' and code == 'BROWSER_WORKER_EXITED':
                    code = 'BROWSER_OPERATION_UNKNOWN'
                raise RuntimeErrorCode(code if isinstance(code, str) and
                    code.replace('_', '').isalnum() and len(code) < 80 else 'BROWSER_OPERATION_FAILED')
            return value.get('result')
        except (OSError, ValueError):
            self._retire(process)
            raise RuntimeErrorCode('BROWSER_OPERATION_UNKNOWN' if op == 'write' else 'BROWSER_WORKER_EXITED') from None
        finally:
            with self.lock:
                self.pending.pop(ident, None)

    def close(self):
        process = self.process
        if process is not None and process.poll() is None:
            try:
                self.call('shutdown', timeout=8)
                process.wait(timeout=8)
            except Exception:
                pass
            finally:
                self._retire(process)
