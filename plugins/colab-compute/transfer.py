"""Limited file transfers for an owned Colab runtime; never expose its token."""
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import tempfile
import time
from urllib import error, parse, request

MAX_UPLOAD = 32 * 1024 * 1024
MAX_DOWNLOAD = 256 * 1024 * 1024


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def remote_name(value):
    if not isinstance(value, str) or not value.startswith('/content/') or '\\' in value:
        raise ValueError('REMOTE_PATH_MUST_BE_IN_CONTENT')
    path = PurePosixPath(value)
    if any(part in ('.', '..') for part in value.split('/')) or not path.name:
        raise ValueError('INVALID_REMOTE_PATH')
    return parse.quote(str(path).lstrip('/'), safe='/')


def connection(client, runtime):
    info = client.call('get_runtime', {'name': runtime})['connectionInfo']
    url, token = info['url'], info['token']
    parts = parse.urlsplit(url)
    if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError('INVALID_RUNTIME_URL')
    return url.rstrip('/'), token


def upload(client, runtime, source, target):
    path = Path(source)
    if not path.is_file() or path.stat().st_size > MAX_UPLOAD:
        raise ValueError('INPUT_UNAVAILABLE_OR_TOO_LARGE')
    name = remote_name(target)
    url, token = connection(client, runtime)
    raw = path.read_bytes()
    if len(raw) > MAX_UPLOAD:
        raise ValueError('INPUT_TOO_LARGE')
    payload = json.dumps({'type': 'file', 'format': 'base64', 'content': base64.b64encode(raw).decode('ascii')}).encode()
    req = request.Request(url + '/api/contents/' + name, payload,
                          {'Content-Type': 'application/json', 'X-Colab-Runtime-Proxy-Token': token}, method='PUT')
    with request.build_opener(NoRedirect).open(req, timeout=90) as response:
        if response.status not in (200, 201):
            raise ValueError('UPLOAD_FAILED')


def marker_path(nonce):
    return '/content/codex-done-' + nonce + '.json'


# Runs at the end of the same Python cell, in a separate namespace. Never
# submit a second execution after a lost response or include local paths.
_PUBLISH_OUTPUTS = """
import hashlib, json, os, tempfile
from pathlib import Path

files = []
for remote in paths:
    path = Path(remote)
    if not path.is_file() or path.stat().st_size > limit:
        break
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
        files.append(dict(remote=remote, bytes=stream.tell(), sha256=digest.hexdigest()))
else:
    with tempfile.NamedTemporaryFile(dir='/content', delete=False) as temp:
        temp.write(json.dumps(dict(id=nonce, files=files)).encode('utf-8'))
    os.replace(temp.name, marker)
"""


def append_completion(code, nonce, outputs):
    if not isinstance(code, str) or not code:
        raise ValueError('INVALID_CODE')
    params = {'nonce': nonce, 'paths': [item['remote'] for item in outputs],
              'marker': marker_path(nonce), 'limit': MAX_DOWNLOAD}
    return code + f'\n\nexec({_PUBLISH_OUTPUTS!r}, {params!r})\n'


def validate_completion(nonce, inputs, outputs):
    if not isinstance(nonce, str) or len(nonce) != 32 or any(c not in '0123456789abcdef' for c in nonce):
        raise ValueError('INVALID_COMPLETION_ID')
    if not 1 <= len(outputs) <= 16:
        raise ValueError('COMPLETION_REQUIRES_OUTPUTS')
    names = [remote_name(item['remote']) for item in outputs]
    if len(set(names)) != len(names) or any(remote_name(item['remote']) == remote_name(marker_path(nonce))
                                           for item in [*inputs, *outputs]):
        raise ValueError('COMPLETION_PATH_CONFLICT')


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('DUPLICATE_MARKER_KEY')
    return obj


def read_manifest(client, runtime, nonce, outputs, deadline):
    """Read one small, final marker. Only declared output names can ever be requested."""
    url, token = connection(client, runtime)
    req = request.Request(url + '/files/' + remote_name(marker_path(nonce)),
                          headers={'X-Colab-Runtime-Proxy-Token': token})
    try:
        with request.build_opener(NoRedirect).open(req, timeout=10) as response:
            if response.status != 200:
                return None
            raw = response.read(16385)
    except error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    if len(raw) > 16384 or time.monotonic() >= deadline:
        raise ValueError('INVALID_COMPLETION_MARKER')
    data = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object)
    if not isinstance(data, dict) or set(data) != {'id', 'files'} or data['id'] != nonce:
        raise ValueError('INVALID_COMPLETION_MARKER')
    items = data['files']
    if not isinstance(items, list) or len(items) != len(outputs):
        raise ValueError('INVALID_COMPLETION_COUNT')
    for item, target in zip(items, outputs):
        if not isinstance(item, dict) or set(item) != {'remote', 'bytes', 'sha256'} or item['remote'] != target['remote']:
            raise ValueError('UNEXPECTED_COMPLETION_PATH')
        if type(item['bytes']) is not int or not 0 <= item['bytes'] <= MAX_DOWNLOAD:
            raise ValueError('INVALID_COMPLETION_SIZE')
        digest = item['sha256']
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
            raise ValueError('INVALID_COMPLETION_HASH')
    return items


def download(client, runtime, source, destination, *, expected=None, deadline=None):
    name = remote_name(source)
    target = Path(destination).absolute()
    if target.exists() or not target.parent.is_dir():
        raise ValueError('OUTPUT_EXISTS_OR_PARENT_MISSING')
    url, token = connection(client, runtime)
    req = request.Request(url + '/files/' + name, headers={'X-Colab-Runtime-Proxy-Token': token})
    fd, temp = tempfile.mkstemp(prefix='.colab-download-', dir=target.parent)
    try:
        size = 0
        digest = hashlib.sha256() if expected is not None else None
        with os.fdopen(fd, 'wb') as out, request.build_opener(NoRedirect).open(req, timeout=15 if deadline is not None else 90) as response:
            if expected is not None and response.status != 200:
                raise ValueError('INCOMPLETE_RESPONSE')
            while True:
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError('OUTPUT_RECOVERY_EXPIRED')
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_DOWNLOAD:
                    raise ValueError('OUTPUT_TOO_LARGE')
                if digest is not None:
                    if size > expected['bytes']:
                        raise ValueError('OUTPUT_SIZE_MISMATCH')
                    digest.update(chunk)
                out.write(chunk)
            if digest is not None and (size != expected['bytes'] or digest.hexdigest() != expected['sha256']):
                raise ValueError('OUTPUT_INTEGRITY_MISMATCH')
            out.flush()
            os.fsync(out.fileno())
        # On Windows rename fails if the destination appeared concurrently.
        if os.name != 'nt':
            raise ValueError('WINDOWS_REQUIRED_FOR_EXCLUSIVE_RENAME')
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError('OUTPUT_RECOVERY_EXPIRED')
        os.rename(temp, target)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return {'path': str(target), 'bytes': size}


def matches_existing(client, runtime, source, destination):
    target = Path(destination).absolute()
    if target.is_symlink() or not target.is_file():
        return False
    before = target.stat()
    if before.st_size > MAX_DOWNLOAD:
        return False
    local = hashlib.sha256()
    with target.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            local.update(chunk)
    url, token = connection(client, runtime)
    req = request.Request(url + '/files/' + remote_name(source), headers={'X-Colab-Runtime-Proxy-Token': token})
    remote = hashlib.sha256()
    size = 0
    with request.build_opener(NoRedirect).open(req, timeout=90) as response:
        for chunk in iter(lambda: response.read(1024 * 1024), b''):
            size += len(chunk)
            if size > MAX_DOWNLOAD:
                return False
            remote.update(chunk)
    after = target.stat()
    unchanged = (before.st_size, before.st_mtime_ns, before.st_ino) == (after.st_size, after.st_mtime_ns, after.st_ino)
    return unchanged and size == before.st_size and local.digest() == remote.digest()
