from contextlib import contextmanager
from pathlib import Path
import hashlib
import json
import os
import re
import tempfile
import time


def default_home():
    return Path(os.environ.get('AGY_BRIDGE_HOME') or Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local')) / 'CodexToolbox/antigravity-bridge').resolve()


def default_shared():
    return Path('D:/Codex/Shared/Antigravity') if os.name == 'nt' and Path('D:/').is_dir() else Path.home() / 'Documents/CodexAntigravityShared'


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def file_digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = value if isinstance(value, bytes) else (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()
    fd, temporary = tempfile.mkstemp(prefix='.bridge-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        deadline = time.monotonic() + .8
        while True:
            try:
                os.replace(temporary, path)
                break
            except OSError as error:
                # Windows readers can briefly deny replacement of an open file.
                # Retry only that OS failure using the same already-fsynced data.
                if os.name != 'nt' or getattr(error, 'winerror', None) not in {5, 32, 33}:
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not Path(temporary).is_file():
                    raise
                time.sleep(min(.025, remaining))
                if time.monotonic() >= deadline:
                    raise
    finally:
        Path(temporary).unlink(missing_ok=True)


def plain_path(path):
    path = Path(path).absolute()
    for item in (path, *path.parents):
        reparse = item.exists() and bool(getattr(item.lstat(), 'st_file_attributes', 0) & 0x400)
        if item.is_symlink() or reparse or getattr(item, 'is_junction', lambda: False)():
            raise ValueError('Linked/junction paths cannot enter shared file handoffs')
    return path.resolve()


@contextmanager
def lock(home, name='operation', timeout=0):
    if not re.fullmatch('[A-Za-z0-9_-]{1,100}', name):
        raise ValueError('Invalid operation lock name')
    Path(home).mkdir(parents=True, exist_ok=True)
    with (Path(home) / (name + '.lock')).open('a+b', buffering=0) as stream:
        if stream.seek(0, 2) == 0:
            stream.write(b'0')
        stream.seek(0)
        deadline = time.monotonic() + timeout
        while True:
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise ValueError('BUSY: operation in progress; inspect existing state') from None
                time.sleep(.05)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def wait_available(home,task_id=None,wait_ms=1000):
    """Probe state serialization only; this does not mean a model turn ended."""
    if type(wait_ms) is not int or not 1<=wait_ms<=15000:
        raise ValueError('wait_ms must be an integer from 1 to 15000')
    if task_id is not None and (not isinstance(task_id,str) or not re.fullmatch('[a-f0-9]{32}',task_id)):
        raise ValueError('Use the original task identifier')
    name='state-'+task_id if task_id else 'operation'
    scope='task_state_lock' if task_id else 'bridge_state_lock'
    try:
        with lock(home,name,timeout=wait_ms/1000):
            return {'state':'available','available':True,'scope':scope,'task_started':False,
                    'turn_completion_verified':False,'next_action':'read_original_task_status_before_resuming'}
    except ValueError as error:
        if not str(error).startswith('BUSY:'):raise
        return {'state':'waiting','available':False,'scope':scope,'retry_after_ms':500,
                'task_started':False,'turn_completion_verified':False,'next_action':'wait_again_then_read_original_task_status'}


class Store:
    def __init__(self, home=None):
        self.home = plain_path(home or default_home())

    def read(self, name, default=None):
        path = self.home / (name + '.json')
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default

    def save(self, name, value):
        atomic(self.home / (name + '.json'), value)

    def task(self, task_id):
        if not isinstance(task_id, str) or not re.fullmatch('[a-f0-9]{32}', task_id):
            raise ValueError('Use a task_id returned by create_task')
        value = self.read('tasks/' + task_id)
        if not value:
            raise ValueError('TASK_NOT_FOUND')
        return value

    def save_task(self, value):
        self.save('tasks/' + value['task_id'], value)
