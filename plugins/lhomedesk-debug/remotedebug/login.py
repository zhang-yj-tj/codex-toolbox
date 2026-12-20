"""An explicit interactive SSO login and an origin-bound activation fetcher."""

from __future__ import annotations

import base64
import binascii
import http.client
import http.cookiejar
import ipaddress
import json
import os
import queue
import re
import shutil
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from . import activation, runtime, state
from .owned import ProcessJob


AUTH_LABEL = 'activation-auth-state-v1'
AUTH_FILE = 'auth-state.dpapi'
MAX_HELPER_BYTES = 1024 * 1024
MAX_PROTECTED_BYTES = MAX_HELPER_BYTES + 16384
HELPER_TIMEOUT = 650
COOKIE_NAME = re.compile(r"[!#$%&'*+\-.^_`|~0-9a-zA-Z]+")
COOKIE_VALUE = re.compile(r'(?:[\x21\x23-\x2b\x2d-\x3a\x3c-\x5b\x5d-\x7e]*|"[\x21\x23-\x2b\x2d-\x3a\x3c-\x5b\x5d-\x7e]*")')
LOGIN_ERRORS = {'SSO_LOGIN_CANCELLED', 'SSO_LOGIN_FAILED', 'SSO_LOGIN_TIMEOUT', 'INVALID_ACTIVATION'}


def _origin(url):
    parsed = urlsplit(activation.validate_activation_url(url))
    host = parsed.hostname
    if _is_ip(host):
        host = str(ipaddress.ip_address(host))
    authority = '[' + host + ']' if ':' in host else host
    if parsed.port not in (None, 443):
        authority += ':' + str(parsed.port)
    return 'https://' + authority


def public_login_url(config, override=None):
    settings = activation.activation_settings(config)
    url = override if override is not None else settings.get('public_activation_url')
    if url is None:
        raise activation.ActivationError('ACTIVATION_PAIR_REQUIRED')
    url = activation.validate_activation_url(url)
    lan_url = settings.get('lan_activation_url', activation.DEFAULT_LAN_ACTIVATION_URL)
    if _origin(url) in {_origin(lan_url), _origin(activation.DEFAULT_LAN_ACTIVATION_URL)}:
        raise activation.ActivationError('INVALID_PUBLIC_ACTIVATION_URL')
    return url


def _path_matches(cookie_path, request_path):
    return request_path == cookie_path or (
        request_path.startswith(cookie_path)
        and (cookie_path.endswith('/') or request_path[len(cookie_path)] == '/')
    )


def _is_ip(host):
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _cookie_domain(domain, host):
    if not isinstance(domain, str) or not domain.isascii():
        return None
    domain = domain.lower()
    if not domain.startswith('.'):
        return host if domain == host else None
    name = domain[1:]
    if ('.' not in name or not activation.DNS_HOST.fullmatch(name) or _is_ip(host) or _is_ip(name)
            or not (host == name or host.endswith('.' + name))):
        return None
    return '.' + name


def _cookies(rows, url, now=None):
    """Select only unpartitioned cookies whose RFC domain/path matches this API."""
    if not isinstance(rows, list) or len(rows) > 4096:
        raise activation.ActivationError('INVALID_AUTH_STATE')
    parsed = urlsplit(activation.validate_activation_url(url))
    host = parsed.hostname
    now = time.time() if now is None else now
    selected = {}
    for row in rows:
        if not isinstance(row, dict) or row.get('partitionKey') is not None:
            continue
        domain = _cookie_domain(row.get('domain'), host)
        if domain is None:
            continue
        name, value, path = (row.get(key) for key in ('name', 'value', 'path'))
        secure, http_only = row.get('secure'), row.get('httpOnly')
        expiry = row.get('expires')
        same_site = row.get('sameSite')
        host_only = not domain.startswith('.')
        if (not isinstance(name, str) or len(name) > 1024 or not COOKIE_NAME.fullmatch(name)
                or not isinstance(value, str) or len(value) > 16384 or not COOKIE_VALUE.fullmatch(value)
                or not isinstance(path, str) or len(path) > 2048 or not path.startswith('/')
                or not path.isascii() or any(ord(char) < 32 or ord(char) == 127 or char == ';' for char in path)
                or not _path_matches(path, parsed.path) or type(secure) is not bool or type(http_only) is not bool
                or type(expiry) not in (int, float) or not (expiry == -1 or now < expiry <= 253402300799)
                or same_site not in (None, 'Strict', 'Lax', 'None')
                or ('hostOnly' in row and row['hostOnly'] is not host_only)
                or (name.startswith('__Secure-') and not secure)
                or (name.startswith('__Host-') and not (secure and host_only and path == '/'))):
            continue
        key = (domain, path, name)
        if key in selected:
            raise activation.ActivationError('INVALID_AUTH_STATE')
        selected[key] = {
            'name': name, 'value': value, 'domain': domain, 'path': path,
            'hostOnly': host_only, 'secure': secure, 'httpOnly': http_only,
            'expires': -1 if expiry == -1 else int(expiry), 'sameSite': same_site,
        }
    return [selected[key] for key in sorted(selected)]


def _jar(rows, url):
    policy = http.cookiejar.DefaultCookiePolicy(
        strict_ns_domain=http.cookiejar.DefaultCookiePolicy.DomainStrictNonDomain,
        secure_protocols=('https',),
    )
    jar = http.cookiejar.CookieJar(policy)
    for row in _cookies(rows, url):
        expiry = None if row['expires'] == -1 else row['expires']
        rest = {}
        if row['httpOnly']:
            rest['HttpOnly'] = None
        if row['sameSite']:
            rest['SameSite'] = row['sameSite']
        jar.set_cookie(http.cookiejar.Cookie(
            version=0, name=row['name'], value=row['value'], port=None, port_specified=False,
            domain=row['domain'], domain_specified=not row['hostOnly'], domain_initial_dot=not row['hostOnly'],
            path=row['path'], path_specified=True, secure=row['secure'], expires=expiry,
            discard=expiry is None, comment=None, comment_url=None, rest=rest, rfc2109=False,
        ))
    return jar


def _jar_cookies(jar, url):
    rows = []
    for cookie in jar:
        same_site = next((value for key, value in cookie._rest.items() if key.lower() == 'samesite'), None)
        if isinstance(same_site, str):
            same_site = same_site.capitalize()
        http_only = any(key.lower() == 'httponly' for key in cookie._rest)
        # CookieJar can accept Set-Cookie from the response too. Do not promote
        # a partitioned cookie or one outside the API's valid domain scope.
        partitioned = any(key.lower() == 'partitioned' for key in cookie._rest)
        if partitioned or cookie.version != 0 or cookie.port_specified:
            continue
        rows.append({
            'name': cookie.name, 'value': cookie.value, 'domain': cookie.domain,
            'path': cookie.path, 'hostOnly': not cookie.domain_specified,
            'secure': cookie.secure, 'httpOnly': http_only,
            'expires': -1 if cookie.expires is None else cookie.expires, 'sameSite': same_site,
        })
    return _cookies(rows, url)


def _fetch_with_cookies(url, maximum, rows):
    url = activation.validate_activation_url(url)
    jar = _jar(rows, url)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), activation._NoRedirect(),
        activation._ActivationHTTPSHandler(context=ssl.create_default_context()),
        urllib.request.HTTPCookieProcessor(jar),
    )
    request = urllib.request.Request(url, method='GET', headers={'Accept': '*/*', 'Cache-Control': 'no-store'})
    try:
        response = opener.open(request, timeout=10)
    except urllib.error.HTTPError as response:
        try:
            result = response.code, '', b''
        finally:
            response.close()
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise activation.network_activation_error(error) from None
    else:
        try:
            with response:
                result = response.status, response.headers.get('Content-Type', ''), response.read(maximum + 1)
        except (OSError, ValueError, http.client.HTTPException):
            raise activation.ActivationError('ACTIVATION_UNAVAILABLE') from None
    return result, _jar_cookies(jar, url)


def _parse_private(raw):
    try:
        return activation._strict_json(raw)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise activation.ActivationError('INVALID_AUTH_STATE') from None


def _read_auth(path):
    try:
        checked = state.plain(path)
        if not checked.exists():
            return None, None
        with checked.open('rb') as stream:
            protected = stream.read(MAX_PROTECTED_BYTES + 1)
        if not 0 < len(protected) <= MAX_PROTECTED_BYTES:
            raise activation.ActivationError('INVALID_AUTH_STATE')
        raw = state.seal(protected, AUTH_LABEL, decrypt=True)
        if len(raw) > MAX_HELPER_BYTES:
            raise activation.ActivationError('INVALID_AUTH_STATE')
        value = _parse_private(raw)
        if (not isinstance(value, dict) or set(value) != {'version', 'origin', 'cookies'}
                or type(value['version']) is not int or value['version'] != 1
                or not isinstance(value['origin'], str)
                or _origin(value['origin'] + activation.ACTIVATION_PATH) != value['origin']):
            raise activation.ActivationError('INVALID_AUTH_STATE')
        return protected, value
    except (OSError, state.StateError, activation.ActivationError):
        raise activation.ActivationError('SSO_LOGIN_REQUIRED') from None


def _save_auth(path, origin, rows):
    raw = json.dumps({'version': 1, 'origin': origin, 'cookies': rows},
                     ensure_ascii=True, separators=(',', ':')).encode('utf-8')
    if len(raw) > MAX_HELPER_BYTES:
        raise activation.ActivationError('INVALID_AUTH_STATE')
    try:
        protected = state.seal(raw, AUTH_LABEL)
        if not 0 < len(protected) <= MAX_PROTECTED_BYTES:
            raise activation.ActivationError('INVALID_AUTH_STATE')
        state.atomic(path, protected)
    except state.StateError:
        raise activation.ActivationError('AUTH_STATE_WRITE_FAILED') from None


class AuthenticatedFetcher:
    """Use SSO only on the public route and for its exact HTTPS origin."""

    def __init__(self, home):
        self.path = Path(home) / AUTH_FILE
        self._lock = threading.RLock()
        self._protected = None
        self._rows = None

    def __call__(self, url, maximum, *, role):
        url = activation.validate_activation_url(url)
        if role == 'lan':
            return activation._fetch(url, maximum)
        if role != 'public':
            raise activation.ActivationError('INVALID_ACTIVATION_ROUTE')
        origin = _origin(url)
        with self._lock:
            protected, saved = _read_auth(self.path)
            if saved is None or saved['origin'] != origin:
                self._protected = self._rows = None
                return activation._fetch(url, maximum)
            if protected != self._protected:
                self._rows = _cookies(saved['cookies'], url)
                self._protected = protected
            result, current = _fetch_with_cookies(url, maximum, self._rows)
            # Carry same-origin session rotation within this process. A fresh
            # explicit login on disk supersedes this state on the next request.
            if result[0] == 200:
                self._rows = current
            return result


def _run_helper(home, url, config):
    node = config.get('node_path') or shutil.which('node')
    browser = runtime.locate_browser(config)
    if not node or not browser:
        raise activation.ActivationError('NODE_OR_BROWSER_REQUIRED')
    try:
        module = runtime.prepare_playwright(home)
    except (OSError, ValueError, runtime.RuntimeErrorCode):
        raise activation.ActivationError('SSO_LOGIN_FAILED') from None
    excluded = {'NODE_OPTIONS', 'NODE_PATH', 'NODE_TLS_REJECT_UNAUTHORIZED', 'NODE_EXTRA_CA_CERTS', 'PWDEBUG', 'DEBUG'}
    env = {key: value for key, value in os.environ.items() if key.upper() not in excluded}
    env.update(LHOME_DEBUG_PLAYWRIGHT=str(module), LHOME_DEBUG_BROWSER=browser, LHOME_DEBUG_LOGIN_CHILD='1', PWDEBUG='0')
    command = [node, str(runtime.ROOT / 'login.cjs'), '--interactive-login']
    process = None
    job = None
    try:
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        job = ProcessJob(process)
        if os.name == 'nt' and not job.handle:
            raise activation.ActivationError('OWNED_PROCESS_JOB_REQUIRED')
        received = queue.Queue(maxsize=1)

        def receive():
            try:
                received.put(process.stdout.read(MAX_HELPER_BYTES + 1))
            except OSError:
                received.put(None)

        threading.Thread(target=receive, daemon=True).start()
        process.stdin.write(url.encode('ascii') + b'\n')
        process.stdin.close()
        try:
            raw = received.get(timeout=HELPER_TIMEOUT)
        except queue.Empty:
            raise activation.ActivationError('SSO_LOGIN_TIMEOUT') from None
        if not raw or len(raw) > MAX_HELPER_BYTES:
            raise activation.ActivationError('SSO_LOGIN_FAILED')
        if process.wait(timeout=10) != 0:
            raise activation.ActivationError('SSO_LOGIN_FAILED')
        return raw
    except subprocess.TimeoutExpired:
        raise activation.ActivationError('SSO_LOGIN_TIMEOUT') from None
    except OSError:
        raise activation.ActivationError('SSO_LOGIN_FAILED') from None
    finally:
        if job is not None:
            job.close()
        if process is not None:
            if process.poll() is None:
                try:
                    process.terminate()
                    process.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    try:
                        process.kill()
                        process.wait(timeout=5)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
            for stream in (process.stdin, process.stdout):
                if stream is not None:
                    stream.close()


def run_login(home, url, config):
    """Only the local CLI's explicitly requested --login path invokes this."""
    url = public_login_url(config, url)
    origin = _origin(url)
    if os.name != 'nt':
        raise activation.ActivationError('DPAPI_UNAVAILABLE')
    envelope = _parse_private(_run_helper(home, url, config))
    if isinstance(envelope, dict) and envelope.get('ok') is False:
        code = envelope.get('error')
        raise activation.ActivationError(code if isinstance(code, str) and code in LOGIN_ERRORS else 'SSO_LOGIN_FAILED')
    if not isinstance(envelope, dict) or set(envelope) != {'ok', 'activation', 'cookies'} or envelope['ok'] is not True:
        raise activation.ActivationError('SSO_LOGIN_FAILED')
    try:
        encoded = envelope['activation']
        if not isinstance(encoded, str) or len(encoded) > 4 * ((activation.MAX_RESPONSE + 2) // 3):
            raise ValueError
        body = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError, binascii.Error):
        raise activation.ActivationError('INVALID_ACTIVATION') from None
    activation.parse_activation(body)
    rows = _cookies(envelope['cookies'], url)
    # Verify the reduced first-party cookie jar independently before persisting
    # it. The full temporary browser context might have had other cookies.
    result, current = _fetch_with_cookies(url, activation.MAX_RESPONSE, rows)
    status, content_type, response = result
    if status in (301, 302, 303, 307, 308, 401, 403):
        raise activation.ActivationError('SSO_LOGIN_REQUIRED')
    if status != 200 or content_type.split(';', 1)[0].strip().lower() != 'application/json':
        raise activation.ActivationError('SSO_LOGIN_FAILED')
    activation.parse_activation(response)
    _save_auth(Path(home) / AUTH_FILE, origin, current)
    return {'authenticated': True, 'origin': origin}
