"""Store only user-selected configuration under current-user Windows DPAPI."""

import ctypes
import json
import os
import stat
import tempfile
from pathlib import Path


MAX_CONFIG_BYTES = 16384
ENTROPY = b'codex-lhomedesk-debug-config-v1'


class StateError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def private_home():
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local')
    return plain_path(os.environ.get('LHOMEDESK_DEBUG_HOME') or base / 'CodexToolbox/lhomedesk-debug')


def plain_path(value):
    """Reject linked files, junctions, UNC paths and special filesystem objects."""
    path = Path(value)
    if not path.is_absolute() or '..' in path.parts or str(path).startswith(('\\\\', '//')):
        raise StateError('INVALID_PRIVATE_PATH')
    if os.name == 'nt' and any(any(char in part for char in '<>:"|?*') or part.endswith((' ', '.'))
                               or Path(part).is_reserved() for part in path.parts[1:]):
        raise StateError('INVALID_PRIVATE_PATH')
    try:
        for item in (path, *path.parents):
            try:
                info = item.lstat()
            except FileNotFoundError:
                continue
            is_regular = stat.S_ISREG(info.st_mode)
            is_directory = stat.S_ISDIR(info.st_mode)
            if (not (is_regular or is_directory) or
                    getattr(info, 'st_file_attributes', 0) & 0x400 or
                    (is_regular and info.st_nlink != 1)):
                raise StateError('INVALID_PRIVATE_PATH')
        return path.resolve()
    except (OSError, ValueError):
        raise StateError('INVALID_PRIVATE_PATH') from None


def dpapi(raw, decrypt=False, entropy_label=ENTROPY):
    # DPAPI Blob/LocalFree handling follows the toolbox isolated-browser state
    # implementation, with an independent entropy label and no plaintext fallback.
    if os.name != 'nt':
        raise StateError('DPAPI_UNAVAILABLE')
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]

    def blob(value):
        buffer = ctypes.create_string_buffer(value)
        return buffer, Blob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))

    raw_buffer, source = blob(raw)
    entropy_buffer, entropy = blob(entropy_label)
    output = Blob()
    try:
        crypt = ctypes.WinDLL('crypt32', use_last_error=True)
        function = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
        function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob),
                             ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        function.restype = wintypes.BOOL
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree.restype = ctypes.c_void_p
        if not function(ctypes.byref(source), None, ctypes.byref(entropy), None, None,
                        1, ctypes.byref(output)):
            raise StateError('DPAPI_UNAVAILABLE')
        try:
            return ctypes.string_at(output.data, output.size)
        finally:
            kernel.LocalFree(output.data)
    except OSError:
        raise StateError('DPAPI_UNAVAILABLE') from None
    finally:
        ctypes.memset(raw_buffer, 0, len(raw_buffer))


def _atomic_write(path, data):
    path = plain_path(path)
    name = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path = plain_path(path)
        fd, name = tempfile.mkstemp(prefix='.config-', dir=path.parent)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        plain_path(path)
        os.replace(name, path)
    except OSError:
        raise StateError('CONFIG_WRITE_FAILED') from None
    finally:
        if name is not None:
            try:
                Path(name).unlink(missing_ok=True)
            except OSError:
                raise StateError('CONFIG_WRITE_FAILED') from None


def default_home():
    return private_home()


def plain(path):
    return plain_path(path)


def atomic(path, data):
    if not isinstance(data, bytes):
        data = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    _atomic_write(path, data)


def seal(raw, label, decrypt=False):
    if not isinstance(raw, bytes) or not isinstance(label, str) or not label or len(label) > 128:
        raise StateError('INVALID_PRIVATE_DATA')
    return dpapi(raw, decrypt=decrypt, entropy_label=b'codex-lhomedesk-debug-v1|' + label.encode('utf-8'))


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise StateError('INVALID_PRIVATE_CONFIG')
        value[key] = item
    return value


def _validate_config(config):
    from .activation import ActivationError, activation_settings

    address_keys = {'activation_url', 'lan_activation_url', 'public_activation_url'}
    if not isinstance(config, dict) or not set(config).issubset(address_keys | {'browser_path', 'node_path'}):
        raise StateError('INVALID_PRIVATE_CONFIG')
    result = {}
    for key, value in config.items():
        if not isinstance(value, str) or not value or len(value) > 4096:
            raise StateError('INVALID_PRIVATE_CONFIG')
        if key not in address_keys:
            path = plain_path(value)
            if path.exists() and not path.is_file():
                raise StateError('INVALID_PRIVATE_CONFIG')
            result[key] = str(path)
    if address_keys.intersection(config):
        try:
            result.update(activation_settings(config))
        except ActivationError:
            raise StateError('INVALID_PRIVATE_CONFIG') from None
    return result


class PrivateConfig:
    def __init__(self, store_path=None):
        self.path = plain_path(store_path or private_home() / 'private-config.dpapi')

    def load(self):
        path = plain_path(self.path)
        if not path.exists():
            return {}
        try:
            with path.open('rb') as stream:
                protected = stream.read(MAX_CONFIG_BYTES + 1)
            if len(protected) > MAX_CONFIG_BYTES:
                raise StateError('INVALID_PRIVATE_CONFIG')
            plaintext = dpapi(protected, decrypt=True)
            if len(plaintext) > MAX_CONFIG_BYTES:
                raise StateError('INVALID_PRIVATE_CONFIG')
            value = json.loads(plaintext.decode('utf-8'), object_pairs_hook=_unique_object)
        except (OSError, UnicodeError, json.JSONDecodeError):
            raise StateError('CONFIG_READ_FAILED') from None
        return _validate_config(value)

    def save(self, config):
        value = _validate_config(config)
        raw = json.dumps(value, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
        if len(raw) > MAX_CONFIG_BYTES:
            raise StateError('INVALID_PRIVATE_CONFIG')
        protected = dpapi(raw)
        if not protected or len(protected) > MAX_CONFIG_BYTES:
            raise StateError('INVALID_PRIVATE_CONFIG')
        _atomic_write(self.path, protected)
