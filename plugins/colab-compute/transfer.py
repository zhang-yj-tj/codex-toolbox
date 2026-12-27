"""Limited file transfers for an owned Colab runtime; never expose its token."""
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import tempfile
from urllib import parse, request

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


def download(client, runtime, source, destination):
    name = remote_name(source)
    target = Path(destination).absolute()
    if target.exists() or not target.parent.is_dir():
        raise ValueError('OUTPUT_EXISTS_OR_PARENT_MISSING')
    url, token = connection(client, runtime)
    req = request.Request(url + '/files/' + name, headers={'X-Colab-Runtime-Proxy-Token': token})
    fd, temp = tempfile.mkstemp(prefix='.colab-download-', dir=target.parent)
    try:
        size = 0
        with os.fdopen(fd, 'wb') as out, request.build_opener(NoRedirect).open(req, timeout=90) as response:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_DOWNLOAD:
                    raise ValueError('OUTPUT_TOO_LARGE')
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        # On Windows rename fails if the destination appeared concurrently.
        if os.name != 'nt':
            raise ValueError('WINDOWS_REQUIRED_FOR_EXCLUSIVE_RENAME')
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
