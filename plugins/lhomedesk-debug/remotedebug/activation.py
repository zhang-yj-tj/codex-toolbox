"""Validate LHomeDesk activation and match the installed controller's signal binding."""

import base64
import binascii
import copy
import hashlib
import ipaddress
import json
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit


ACTIVATION_PATH = '/api/activation'
MAX_RESPONSE = 4096
# Public, pinned Ed25519 release verification key from LHomeDesk activation v1.
RELEASE_PUBLIC_KEY = '9826dce746be0ff4ec452f138f705107145b0de4a8775a19f4b96af7a2b3ad73'
BRIDGE_ORIGIN = 'http://127.0.0.1:19192'
HEX16 = re.compile(r'[0-9a-f]{32}')
DNS_HOST = re.compile(r'(?=.{1,253}$)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)*[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?')


class ActivationError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _invalid():
    raise ActivationError('INVALID_ACTIVATION')


def _strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _invalid()
        result[key] = value
    return result


def _strict_json(raw):
    return json.loads(raw.decode('utf-8'), object_pairs_hook=_strict_object,
                      parse_constant=lambda _: _invalid())


def _fields(value, names):
    if not isinstance(value, dict) or set(value) != set(names):
        _invalid()


def _hostname(value):
    if not value:
        return False
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return bool(DNS_HOST.fullmatch(value))


def _checked_url(value, scheme, path=None):
    if (not isinstance(value, str) or not value or len(value) > 2048 or
            not value.isascii() or any(ord(char) <= 32 or ord(char) == 127 for char in value) or
            any(char in value for char in '\\?#%')):
        _invalid()
    try:
        url = urlsplit(value)
        authority = re.fullmatch(r'(?:[a-zA-Z0-9.-]+|\[[0-9a-fA-F:]+\])(?::[0-9]{1,5})?', url.netloc)
        if (url.scheme != scheme or not value.startswith(scheme + '://') or
                not authority or url.username is not None or url.password is not None or not _hostname(url.hostname) or
                (url.port is not None and not 1 <= url.port <= 65535) or
                (path is not None and url.path != path) or
                not url.path.startswith('/') or any(part in ('.', '..') for part in url.path.split('/'))):
            _invalid()
        return url
    except ValueError:
        _invalid()


def validate_activation_url(url):
    try:
        _checked_url(url, 'https', ACTIVATION_PATH)
    except ActivationError:
        raise ActivationError('INVALID_ACTIVATION_URL') from None
    return url


def _same_origin(left, right):
    return (left.hostname, left.port or 443) == (right.hostname, right.port or 443)


def _ice_url(value):
    if not isinstance(value, str) or len(value) > 512 or not value.isascii():
        _invalid()
    match = re.fullmatch(r'(stun|turn):([a-zA-Z0-9.-]+|\[[0-9a-fA-F:]+\]):([0-9]{1,5})(?:\?transport=(udp|tcp))?', value)
    if not match:
        _invalid()
    scheme, host, port, transport = match.groups()
    if not _hostname(host.strip('[]')) or not 1 <= int(port) <= 65535 or bool(transport) != (scheme == 'turn'):
        _invalid()
    return scheme


def _parse_ice(ice, expires):
    _fields(ice, ('version', 'id', 'expires_at', 'servers'))
    if (type(ice['version']) is not int or ice['version'] != 1 or
            not isinstance(ice['id'], str) or not HEX16.fullmatch(ice['id']) or
            type(ice['expires_at']) is not int or ice['expires_at'] != expires or
            not isinstance(ice['servers'], list) or not 2 <= len(ice['servers']) <= 8):
        _invalid()
    schemes = set()
    seen_urls = set()
    for server in ice['servers']:
        if not isinstance(server, dict) or not isinstance(server.get('urls'), list) or not 1 <= len(server['urls']) <= 8:
            _invalid()
        server_schemes = {_ice_url(url) for url in server['urls']}
        if len(server_schemes) != 1 or len(set(server['urls'])) != len(server['urls']) or seen_urls.intersection(server['urls']):
            _invalid()
        seen_urls.update(server['urls'])
        schemes.update(server_schemes)
        if server_schemes == {'stun'}:
            _fields(server, ('urls',))
            continue
        _fields(server, ('urls', 'username', 'credential', 'expires_at'))
        if (server['username'] != f"{expires}:{ice['id']}" or type(server['expires_at']) is not int or
                server['expires_at'] != expires or not isinstance(server['credential'], str) or len(server['credential']) != 28):
            _invalid()
        try:
            credential = base64.b64decode(server['credential'], validate=True)
        except (ValueError, binascii.Error):
            _invalid()
        if len(credential) != 20 or base64.b64encode(credential).decode('ascii') != server['credential']:
            _invalid()
    if schemes != {'stun', 'turn'}:
        _invalid()


def parse_activation(payload, now=None):
    """Return the validated v1 response for internal, in-memory use only."""
    now = int(time.time() if now is None else now)
    try:
        if not isinstance(payload, bytes) or not 1 <= len(payload) <= MAX_RESPONSE:
            _invalid()
        value = _strict_json(payload)
        _fields(value, ('version', 'activated', 'issued_at', 'expires_at', 'refresh_after_seconds',
                        'website_url', 'signal_url', 'passwordless_remote_control', 'updates', 'ice'))
        if type(value['version']) is not int or value['version'] != 1 or value['activated'] is not True:
            _invalid()
        issued, expires, refresh = (value[key] for key in ('issued_at', 'expires_at', 'refresh_after_seconds'))
        if (not all(type(stamp) is int for stamp in (issued, expires, refresh)) or
                not 0 < issued <= now + 30 or not now < expires or not 0 < expires - issued <= 3600 or
                not 0 < refresh < expires - issued or not isinstance(value['passwordless_remote_control'], bool)):
            _invalid()
        site = _checked_url(value['website_url'], 'https', '/')
        signal = _checked_url(value['signal_url'], 'wss', '/signal')
        if not _same_origin(site, signal):
            _invalid()
        updates = value['updates']
        _fields(updates, ('full_url', 'lite_url', 'release_signing'))
        if any(not _same_origin(site, _checked_url(updates[key], 'https')) for key in ('full_url', 'lite_url')):
            _invalid()
        signing = updates['release_signing']
        _fields(signing, ('algorithm', 'public_key_hex', 'trust'))
        if signing != {'algorithm': 'Ed25519', 'public_key_hex': RELEASE_PUBLIC_KEY,
                       'trust': 'client_pinned_key_required'}:
            raise ActivationError('RELEASE_TRUST_MISMATCH')
        _parse_ice(value['ice'], expires)
        return value
    except ActivationError:
        raise
    except (UnicodeError, ValueError, TypeError, OverflowError, RecursionError):
        raise ActivationError('INVALID_ACTIVATION') from None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fetch(url, maximum):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect(),
                                         urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    request = urllib.request.Request(url, method='GET', headers={'Accept': '*/*', 'Cache-Control': 'no-store'})
    try:
        with opener.open(request, timeout=10) as response:
            return response.status, response.headers.get('Content-Type', ''), response.read(maximum + 1)
    except urllib.error.HTTPError as response:
        try:
            return response.code, '', b''
        finally:
            response.close()
    except (OSError, ValueError):
        raise ActivationError('ACTIVATION_UNAVAILABLE') from None


class ActivationManager:
    def __init__(self, fetcher=None, clock=None, config=None):
        self._fetcher = fetcher or _fetch
        self._clock = clock or time.time
        self._cache = None
        self._url = None
        self._retry_after = 0
        self._lock = threading.RLock()
        if config is not None:
            stored = config.load() if hasattr(config, 'load') else config
            if stored.get('activation_url'):
                self._url = validate_activation_url(stored['activation_url'])

    def _request(self, url):
        try:
            status, content_type, body = self._fetcher(url, MAX_RESPONSE)
        except ActivationError:
            raise
        except Exception:
            raise ActivationError('ACTIVATION_UNAVAILABLE') from None
        if status in (301, 302, 303, 307, 308, 401, 403):
            raise ActivationError('SSO_LOGIN_REQUIRED')
        if status != 200:
            raise ActivationError('ACTIVATION_UNAVAILABLE')
        if not isinstance(content_type, str) or content_type.split(';', 1)[0].strip().lower() != 'application/json':
            raise ActivationError('INVALID_ACTIVATION_CONTENT_TYPE')
        return parse_activation(body, self._clock())

    def activate(self, url):
        with self._lock:
            url = validate_activation_url(url)
            value = self._request(url)
            self._url, self._cache = url, value
            self._retry_after = 0
            return self.status()

    def stage(self, url):
        """Validate a new choice without replacing this instance's valid state."""
        candidate = ActivationManager(fetcher=self._fetcher, clock=self._clock)
        candidate.activate(url)
        return candidate

    def adopt(self, candidate):
        """Commit a staged choice after the private configuration was saved."""
        with candidate._lock:
            value, url = copy.deepcopy(candidate._cache), candidate._url
        with self._lock:
            self._cache, self._url, self._retry_after = value, url, 0
            return self.status()

    def get(self):
        """Get the current response for internal transport setup, never tool results."""
        with self._lock:
            now = self._clock()
            if self._cache is not None and now >= self._cache['expires_at']:
                self._cache = None
            if self._cache is None:
                if self._url is None:
                    raise ActivationError('ACTIVATION_REQUIRED')
                self._cache = self._request(self._url)
                self._retry_after = 0
            elif now >= max(self._retry_after, self._cache['issued_at'] + self._cache['refresh_after_seconds']):
                try:
                    self._cache = self._request(self._url)
                    self._retry_after = 0
                except ActivationError:
                    if self._clock() >= self._cache['expires_at']:
                        self._cache = None
                        raise
                    self._retry_after = self._clock() + 30
            return copy.deepcopy(self._cache)

    def status(self):
        with self._lock:
            if self._cache is not None and self._clock() >= self._cache['expires_at']:
                self._cache = None
            if self._cache is None:
                return {'activated': False}
            return {'activated': True, 'issued_at': self._cache['issued_at'],
                    'expires_at': self._cache['expires_at'],
                    'refresh_after_seconds': self._cache['refresh_after_seconds'],
                    'passwordless_remote_control': self._cache['passwordless_remote_control']}


class Bridge:
    def __init__(self, fetcher=None):
        self._fetcher = fetcher or _fetch

    def _get(self, path):
        try:
            status, _, body = self._fetcher(BRIDGE_ORIGIN + path, MAX_RESPONSE)
            if status != 200 or not isinstance(body, bytes) or not 1 <= len(body) <= MAX_RESPONSE:
                raise ActivationError('BRIDGE_UNAVAILABLE')
            return body
        except Exception:
            raise ActivationError('BRIDGE_UNAVAILABLE') from None

    def validate(self, signal_url, passwordless=None):
        _checked_url(signal_url, 'wss', '/signal')
        marker = self._get('/identity')
        # The installed full edition currently emits the protocol marker v2;
        # the Lite marker deliberately cannot authenticate a controller.
        if not re.fullmatch(rb'LHomeDesk local client v[0-9]+(?:\.[0-9]+){0,2}\s*', marker):
            raise ActivationError('BRIDGE_IDENTITY_MISMATCH')
        raw = self._get('/web/lhome-config.js').strip()
        prefix = b'window.CROSSDESK_CONFIG='
        if not raw.startswith(prefix) or not raw.endswith(b';'):
            raise ActivationError('BRIDGE_INVALID_CONFIG')
        try:
            config = _strict_json(raw[len(prefix):-1])
            if not isinstance(config, dict) or not isinstance(config.get('signalingUrl'), str):
                raise ValueError()
            local_id = config.get('localDeviceId')
            policy = config.get('passwordless')
            if not isinstance(local_id, str) or not re.fullmatch(r'[0-9]{9}', local_id) or not isinstance(policy, bool):
                raise ValueError()
        except (UnicodeError, ValueError, TypeError, RecursionError):
            raise ActivationError('BRIDGE_INVALID_CONFIG') from None
        if config['signalingUrl'] != signal_url:
            raise ActivationError('BRIDGE_SIGNAL_MISMATCH')
        if passwordless is not None and policy is not passwordless:
            raise ActivationError('BRIDGE_POLICY_MISMATCH')
        if not policy:
            raise ActivationError('PASSWORDLESS_REQUIRED')
        return {'ready': True, 'controller_identity': hashlib.sha256(local_id.encode('ascii')).hexdigest()}
