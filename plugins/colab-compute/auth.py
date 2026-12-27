"""Google desktop OAuth and Windows current-user credential storage."""
import base64
import ctypes
import hashlib
import json
import os
import re
import secrets
import tempfile
import time
from pathlib import Path
from urllib import error, parse, request

SCOPE = 'openid https://www.googleapis.com/auth/userinfo.email https://www.googleapis.com/auth/colaboratory'
AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN_URL = 'https://oauth2.googleapis.com/token'


class AuthenticationRequired(RuntimeError):
    pass


def prepare_app(client_file, home):
    """Import one Google desktop-client file into the current-user vault."""
    source = Path(client_file)
    if not source.is_file() or source.stat().st_size > 65536:
        raise ValueError('CLIENT_FILE_INVALID')
    client = json.loads(source.read_text(encoding='utf-8'))['installed']
    project = client.get('project_id')
    cid = client.get('client_id')
    secret = client.get('client_secret', '')
    if not isinstance(project, str) or not re.fullmatch(r'[a-z][a-z0-9-]{4,28}[a-z0-9]', project):
        raise ValueError('PROJECT_ID_INVALID')
    if not isinstance(cid, str) or not cid.endswith('.apps.googleusercontent.com') or len(cid) > 512:
        raise ValueError('CLIENT_ID_INVALID')
    if not isinstance(secret, str) or len(secret) > 1024:
        raise ValueError('CLIENT_SECRET_INVALID')
    target = Path(home) / 'app.dpapi'
    target.parent.mkdir(parents=True, exist_ok=True)
    claim = target.parent / 'app-configuration.claim'
    try:
        with claim.open('xb'):
            pass
    except FileExistsError:
        raise RuntimeError('APP_CONFIGURATION_BUSY_OR_UNKNOWN') from None
    try:
        if target.exists():
            raise ValueError('APP_CONFIGURATION_EXISTS')
        save(target, {'project_id': project, 'client_id': cid, 'client_secret': secret})
        check = load(target)
        if check.get('project_id') != project or check.get('client_id') != cid:
            raise RuntimeError('APP_CONFIGURATION_VERIFY_FAILED')
        return {'state': 'configured'}
    finally:
        claim.unlink(missing_ok=True)


def crypt(data, decrypt=False):
    if os.name != 'nt':
        raise RuntimeError('Windows DPAPI is required; plaintext storage is not supported')
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]
    def make(value):
        buffer = ctypes.create_string_buffer(value)
        return buffer, Blob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    keep, source = make(data)
    entropy_buffer, entropy = make(b'codex-toolbox-colab-compute-v1')
    result = Blob()
    library = ctypes.WinDLL('crypt32', use_last_error=True)
    fn = library.CryptUnprotectData if decrypt else library.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    free = ctypes.WinDLL('kernel32', use_last_error=True).LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    if not fn(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(result)):
        raise RuntimeError('DPAPI_UNAVAILABLE')
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        free(result.data)


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = crypt(json.dumps(value, ensure_ascii=False).encode('utf-8'))
    fd, temporary = tempfile.mkstemp(prefix='.colab-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def load(path):
    return json.loads(crypt(Path(path).read_bytes(), True))


def save_account(home, credentials):
    target = Path(home) / 'account.dpapi'
    if not credentials.get('subject'):
        raise RuntimeError('GOOGLE_IDENTITY_UNAVAILABLE')
    if target.exists():
        old = load(target)
        if not old.get('subject') or old['subject'] != credentials['subject']:
            raise RuntimeError('GOOGLE_ACCOUNT_MISMATCH')
    save(target, credentials)


def authorization(client_id, redirect_uri):
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    state = secrets.token_urlsafe(32)
    query = {'client_id': client_id, 'redirect_uri': redirect_uri, 'response_type': 'code',
             'scope': SCOPE, 'access_type': 'offline', 'prompt': 'consent', 'state': state,
             'code_challenge': challenge, 'code_challenge_method': 'S256'}
    return AUTH_URL + '?' + parse.urlencode(query), state, verifier


def token_request(fields):
    body = parse.urlencode(fields).encode('ascii')
    req = request.Request(TOKEN_URL, data=body, headers={'Content-Type': 'application/x-www-form-urlencoded'}, method='POST')
    try:
        with request.urlopen(req, timeout=25) as response:
            return json.load(response)
    except error.HTTPError as exc:
        try:
            value = json.loads(exc.read(16384))
        except (ValueError, OSError):
            value = {}
        if value.get('error') == 'invalid_grant':
            raise AuthenticationRequired('GOOGLE_AUTHENTICATION_REQUIRED') from None
        raise RuntimeError('GOOGLE_TOKEN_REQUEST_FAILED') from None


def subject(access_token):
    req = request.Request('https://openidconnect.googleapis.com/v1/userinfo')
    req.add_header('Authorization', 'Bearer ' + access_token)
    with request.urlopen(req, timeout=25) as response:
        profile = json.load(response)
    ident = profile.get('sub')
    if not isinstance(ident, str) or not ident or len(ident) > 255:
        raise RuntimeError('GOOGLE_IDENTITY_UNAVAILABLE')
    return ident


def exchange(client_id, client_secret, redirect_uri, code, verifier):
    fields = {'client_id': client_id, 'redirect_uri': redirect_uri, 'code': code,
              'code_verifier': verifier, 'grant_type': 'authorization_code'}
    if client_secret:
        fields['client_secret'] = client_secret
    result = token_request(fields)
    if not result.get('refresh_token'):
        raise RuntimeError('OFFLINE_ACCESS_NOT_GRANTED')
    return {'client_id': client_id, 'client_secret': client_secret, 'subject': subject(result['access_token']),
            'refresh_token': result['refresh_token'], 'access_token': result['access_token'],
            'expires_at': time.time() + int(result.get('expires_in', 0))}


def access_token(path):
    data = load(path)
    if data.get('expires_at', 0) <= time.time() + 120:
        fields = {'client_id': data['client_id'], 'refresh_token': data['refresh_token'], 'grant_type': 'refresh_token'}
        if data.get('client_secret'):
            fields['client_secret'] = data['client_secret']
        fresh = token_request(fields)
        data['access_token'] = fresh['access_token']
        data['expires_at'] = time.time() + int(fresh.get('expires_in', 0))
        save(path, data)
    return data['access_token']
