"""Validate LHomeDesk activation and match the installed controller's signal binding."""

import base64
import binascii
import copy
import errno
import hashlib
import http.client
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit


ACTIVATION_PATH = '/api/activation'
DEFAULT_LAN_ACTIVATION_URL = 'https://desk.lhome.zhangyjfile.top' + ACTIVATION_PATH
DEFAULT_PUBLIC_ACTIVATION_URL = 'https://desk.home.zhangyjfile.top:8088' + ACTIVATION_PATH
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
    def host(url):
        try:
            return ipaddress.ip_address(url.hostname)
        except ValueError:
            return url.hostname

    return (host(left), left.port or 443) == (host(right), right.port or 443)


def _default_settings():
    return {'lan_activation_url': DEFAULT_LAN_ACTIVATION_URL,
            'public_activation_url': DEFAULT_PUBLIC_ACTIVATION_URL}


def _known_default(url):
    origin = urlsplit(validate_activation_url(url))
    return any(_same_origin(origin, urlsplit(default)) for default in _default_settings().values())


def _checked_pair(lan_url, public_url):
    lan = urlsplit(validate_activation_url(lan_url))
    public = urlsplit(validate_activation_url(public_url))
    if (_same_origin(lan, public) or _same_origin(lan, urlsplit(DEFAULT_PUBLIC_ACTIVATION_URL)) or
            _same_origin(public, urlsplit(DEFAULT_LAN_ACTIVATION_URL))):
        raise ActivationError('INVALID_ACTIVATION_PAIR')
    return {'lan_activation_url': lan_url, 'public_activation_url': public_url}


def activation_settings(config=None, *, lan_url=None, public_url=None, url=None):
    """Resolve defaults, an explicit pair, or a legacy configuration needing a pair."""
    if url is not None:
        if lan_url is not None or public_url is not None:
            raise ActivationError('INVALID_ACTIVATION_PAIR')
        if not _known_default(url):
            raise ActivationError('ACTIVATION_PAIR_REQUIRED')
        return _default_settings()
    if lan_url is not None and public_url is not None:
        return _checked_pair(lan_url, public_url)
    if lan_url is not None or public_url is not None:
        single_url = lan_url if lan_url is not None else public_url
        validate_activation_url(single_url)
        raise ActivationError('ACTIVATION_PAIR_REQUIRED')

    config = {} if config is None else config
    if not isinstance(config, dict):
        raise ActivationError('INVALID_ACTIVATION_PAIR')
    paired = {'lan_activation_url', 'public_activation_url'}.intersection(config)
    if paired:
        if 'activation_url' in config or len(paired) != 2:
            raise ActivationError('ACTIVATION_PAIR_REQUIRED')
        return _checked_pair(config['lan_activation_url'], config['public_activation_url'])
    if 'activation_url' in config:
        legacy = validate_activation_url(config['activation_url'])
        if _known_default(legacy):
            return _default_settings()
        return {'activation_url': legacy}
    return _default_settings()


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


def network_activation_error(error, *, connecting=False):
    """Sanitize transport errors, allowing failover only for reachability failures."""
    if isinstance(error, ActivationError):
        return error
    if isinstance(error, urllib.error.URLError) and isinstance(error.reason, BaseException):
        error = error.reason
    if isinstance(error, (ssl.SSLCertVerificationError, ssl.CertificateError)):
        return ActivationError('TLS_VERIFY_FAILED')
    if isinstance(error, ssl.SSLError):
        return ActivationError('ACTIVATION_TLS_FAILED')
    unreachable_errno = {errno.ECONNREFUSED, errno.ENETUNREACH, errno.EHOSTUNREACH,
                         10061, 10051, 10065}
    if isinstance(error, (socket.gaierror, ConnectionRefusedError)):
        return ActivationError('ACTIVATION_UNREACHABLE')
    if isinstance(error, OSError):
        codes = {error.errno, getattr(error, 'winerror', None)}
        if codes.intersection(unreachable_errno):
            return ActivationError('ACTIVATION_UNREACHABLE')
        if connecting and (isinstance(error, TimeoutError) or codes.intersection({errno.ETIMEDOUT, 10060})):
            return ActivationError('ACTIVATION_UNREACHABLE')
    return ActivationError('ACTIVATION_UNAVAILABLE')


class _ActivationHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = self._connect_tcp

    @staticmethod
    def _connect_tcp(*args, **kwargs):
        # socket.create_connection covers DNS and TCP establishment only.
        # A timeout during TLS, request transmission or body reads is different.
        try:
            return socket.create_connection(*args, **kwargs)
        except OSError as error:
            raise network_activation_error(error, connecting=True) from None


class _ActivationHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_ActivationHTTPSConnection, req, context=self._context)


def _fetch(url, maximum, *, role=None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect(),
                                         _ActivationHTTPSHandler(context=ssl.create_default_context()))
    request = urllib.request.Request(url, method='GET', headers={'Accept': '*/*', 'Cache-Control': 'no-store'})
    try:
        response = opener.open(request, timeout=10)
    except urllib.error.HTTPError as response:
        try:
            return response.code, '', b''
        finally:
            response.close()
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise network_activation_error(error) from None
    try:
        with response:
            return response.status, response.headers.get('Content-Type', ''), response.read(maximum + 1)
    except (OSError, ValueError, http.client.HTTPException):
        raise ActivationError('ACTIVATION_UNAVAILABLE') from None


class ActivationManager:
    def __init__(self, fetcher=None, clock=None, config=None):
        self._fetcher = fetcher or _fetch
        self._clock = clock or time.time
        self._cache = None
        self._active_endpoint = None
        self._refresh_error = None
        self._refresh_error_endpoint = None
        self._retry_after = 0
        self._lock = threading.RLock()
        stored = config.load() if hasattr(config, 'load') else config
        self._settings = activation_settings(stored)

    def _request(self, url, role):
        try:
            status, content_type, body = self._fetcher(url, MAX_RESPONSE, role=role)
        except ActivationError:
            raise
        except urllib.error.HTTPError as response:
            try:
                status, content_type, body = response.code, '', b''
            finally:
                response.close()
        except Exception as error:
            raise network_activation_error(error) from None
        if role == 'public' and status in (301, 302, 303, 307, 308, 401, 403):
            raise ActivationError('SSO_LOGIN_REQUIRED')
        if status != 200:
            raise ActivationError('ACTIVATION_UNAVAILABLE')
        if not isinstance(content_type, str) or content_type.split(';', 1)[0].strip().lower() != 'application/json':
            raise ActivationError('INVALID_ACTIVATION_CONTENT_TYPE')
        return parse_activation(body, self._clock())

    def _request_pair(self, settings):
        if 'activation_url' in settings:
            raise ActivationError('ACTIVATION_PAIR_REQUIRED')
        try:
            return self._request(settings['lan_activation_url'], 'lan'), 'lan'
        except ActivationError as error:
            error.route = 'lan'
            if error.code != 'ACTIVATION_UNREACHABLE':
                raise
        try:
            return self._request(settings['public_activation_url'], 'public'), 'public'
        except ActivationError as error:
            error.route = 'public'
            if error.code == 'SSO_LOGIN_REQUIRED':
                error.public_url = settings['public_activation_url']
            raise

    def _set_cache(self, value, endpoint):
        self._cache = value
        self._active_endpoint = endpoint
        self._refresh_error = self._refresh_error_endpoint = None
        self._retry_after = 0

    def _discard_expired(self):
        if self._cache is not None and self._clock() >= self._cache['expires_at']:
            self._cache = self._active_endpoint = None

    def settings(self):
        """Return URL configuration for internal persistence or the explicit login flow."""
        with self._lock:
            return dict(self._settings)

    def activate(self, lan_url=None, public_url=None, *, url=None):
        with self._lock:
            settings = activation_settings(self._settings, lan_url=lan_url, public_url=public_url, url=url)
            value, endpoint = self._request_pair(settings)
            self._settings = settings
            self._set_cache(value, endpoint)
            return self.status()

    def stage(self, lan_url=None, public_url=None, *, url=None):
        """Validate a new choice without replacing this instance's valid state."""
        candidate = ActivationManager(fetcher=self._fetcher, clock=self._clock, config=self.settings())
        candidate.activate(lan_url, public_url, url=url)
        return candidate

    def snapshot(self):
        """Read the current validated response without triggering a refresh."""
        with self._lock:
            self._discard_expired()
            if self._cache is None:
                raise ActivationError('INVALID_ACTIVATION')
            return copy.deepcopy(self._cache)

    def adopt(self, candidate):
        """Commit a staged choice after the private configuration was saved."""
        with candidate._lock:
            value = copy.deepcopy(candidate._cache)
            settings, endpoint = dict(candidate._settings), candidate._active_endpoint
        with self._lock:
            if value is None or self._clock() >= value['expires_at']:
                raise ActivationError('INVALID_ACTIVATION')
            self._settings = settings
            self._set_cache(value, endpoint)
            return self.status()

    def get(self):
        """Get the current response for internal transport setup, never tool results."""
        with self._lock:
            now = self._clock()
            self._discard_expired()
            if (self._cache is None or
                    now >= max(self._retry_after, self._cache['issued_at'] + self._cache['refresh_after_seconds'])):
                try:
                    self._set_cache(*self._request_pair(self._settings))
                except ActivationError as error:
                    self._refresh_error = error.code
                    self._refresh_error_endpoint = getattr(error, 'route', None)
                    self._discard_expired()
                    if self._cache is None:
                        raise
                    self._retry_after = self._clock() + 30
            return copy.deepcopy(self._cache)

    def status(self):
        with self._lock:
            self._discard_expired()
            summary = {'activated': self._cache is not None,
                       'configured': 'activation_url' not in self._settings,
                       'active_endpoint': self._active_endpoint,
                       'refresh_error': self._refresh_error,
                       'refresh_error_endpoint': self._refresh_error_endpoint}
            if self._cache is not None:
                summary.update({key: self._cache[key] for key in ('issued_at', 'expires_at',
                                                                'refresh_after_seconds',
                                                                'passwordless_remote_control')})
            return summary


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
