"""Private local state; no browser database decryption or cross-user keys."""
from contextlib import contextmanager
from pathlib import Path
import ctypes
import hashlib
import json
import os
import re
import tempfile
import time


def home_default():
    return Path(os.environ.get('ISOLATED_BROWSER_HOME') or Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local')) / 'CodexToolbox/isolated-browser').resolve()


def plain(path):
    path = Path(path).absolute()
    for p in (path, *path.parents):
        if p.is_symlink() or (p.exists() and getattr(p.lstat(), 'st_file_attributes', 0) & 0x400):
            raise ValueError('Linked or junction paths are not supported')
    return path.resolve()


def atomic(path, data):
    path = plain(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = data if isinstance(data, bytes) else (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode()
    fd, name = tempfile.mkstemp(prefix='.browser-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def read(path, default=None):
    path = plain(path)
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


@contextmanager
def lease(home, name, timeout=3):
    home = plain(home)
    home.mkdir(parents=True, exist_ok=True)
    with (home / (name + '.lock')).open('a+b', buffering=0) as f:
        if f.seek(0, 2) == 0:
            f.write(b'0')
        f.seek(0)
        deadline = time.monotonic() + timeout
        while True:
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise ValueError('BUSY: inspect the existing operation; do not start a duplicate') from None
                time.sleep(.02)
        try:
            yield
        finally:
            f.seek(0)
            if os.name == 'nt':
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)


def seal(raw, label, decrypt=False):
    if os.name != 'nt':
        raise ValueError('This release requires current-user Windows DPAPI for authentication templates')
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]
    def blob(value):
        buf = ctypes.create_string_buffer(value)
        return buf, Blob(len(value), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    buf, source = blob(raw)
    entropy_buf, entropy = blob(('codex-isolated-browser-v1|' + label).encode())
    output = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not fn(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(output)):
        raise ValueError('DPAPI_UNAVAILABLE: use the owning Windows account; no plaintext fallback')
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        kernel.LocalFree(output.data)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


_SENSITIVE_NAME = (
    r'(?:authorization|proxy-authorization|cookies?|set-cookie|password|secret|(?:x[-_])?api[-_]?key|'
    r'(?:[a-z0-9_-]+[-_]|jwt|auth|csrf|xsrf|access|refresh|id)?token)'
)
_SENSITIVE_FIELD = re.compile(_SENSITIVE_NAME, re.I)
_SENSITIVE_HEADER = re.compile(r'^[ \t]*' + _SENSITIVE_NAME + r'[ \t]*:[^\r\n]*', re.I | re.M)
_SENSITIVE_TEXT = re.compile(
    r'Bearer\s+\S+|(?:authorization|cookies?|password|secret|token|api[-_]?key|auth[-_]?key|signature|sig|key)=[^\s&]+', re.I
)


def redact(value):
    if isinstance(value, dict):
        name = value.get('name')
        sensitive_pair = isinstance(name, str) and _SENSITIVE_FIELD.fullmatch(name)
        return {k: '[REDACTED]' if _SENSITIVE_FIELD.fullmatch(k) or (sensitive_pair and k == 'value')
                else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        if value.lstrip().startswith(('{', '[')):
            try:
                return json.dumps(redact(json.loads(value)), ensure_ascii=False)
            except (ValueError, RecursionError):
                pass
        return _SENSITIVE_TEXT.sub('[REDACTED]', _SENSITIVE_HEADER.sub('[REDACTED HEADER]', value))
    return value
