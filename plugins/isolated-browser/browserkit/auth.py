"""User-paired browser extension snapshots, encrypted for the current user."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import hashlib
import hmac
import ipaddress
import json
import math
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from urllib.parse import urlsplit
import os

from .state import atomic, lease, plain, read, seal
from . import VERSION

ID = re.compile(r'^[a-f0-9]{32}$')
EXTENSION = re.compile(r'^(?:chrome-extension://[a-p]{32}|moz-extension://[a-fA-F0-9-]{36})$')
AUTH_PROTOCOL = 2
SYNC_TIMEOUT = 40


def age_seconds(stamp):
    if type(stamp) not in (int, float) or not math.isfinite(stamp) or stamp <= 0:
        return None
    age = time.time() - stamp
    return int(age) if age >= 0 else None


def decrypt_snapshot(value, origin, envelope):
    node = os.environ.get('ISOLATED_BROWSER_NODE') or shutil.which('node')
    if not node:
        raise ValueError('Node >=20 required for authenticated snapshot encryption')
    data = json.dumps({'mode': 'decrypt', 'secret': value['secret'], 'source_id': value['id'], 'origin': origin, 'envelope': envelope}).encode()
    allowed = {'PATH','PATHEXT','SYSTEMROOT','WINDIR','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA'}
    result = subprocess.run([node, str(Path(__file__).resolve().parents[1] / 'auth-crypto.cjs')], input=data, capture_output=True, timeout=8, env={k:v for k,v in os.environ.items() if k.upper() in allowed}, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    if result.returncode or len(result.stdout)>8*1024*1024:
        raise ValueError('Encrypted snapshot authentication failed')
    payload = json.loads(result.stdout)
    if not isinstance(payload,dict):
        raise ValueError('Object snapshot required')
    stamp, nonce = payload.get('issued_at'), payload.get('request_nonce')
    if type(stamp) not in (int,float) or not math.isfinite(stamp) or abs(time.time()*1000-stamp)>120000 or not isinstance(nonce,str) or not re.fullmatch(r'[a-f0-9]{32}',nonce):
        raise ValueError('Expired or malformed snapshot')
    if nonce not in value.get('recent_imports', []) and stamp < value.get('last_issued_at',0):
        raise ValueError('Old snapshot cannot roll back a newer login state')
    return payload


class Sources:
    def __init__(self, home):
        self.home = plain(home)

    def path(self, ident):
        if not isinstance(ident, str) or not ID.fullmatch(ident):
            raise ValueError('Invalid source id')
        return self.home / 'sources' / (ident + '.dpapi')

    def load(self, ident):
        path = self.path(ident)
        if not path.exists():
            raise ValueError('Unknown login source; use the conversation setup to connect the selected browser profile')
        return json.loads(seal(path.read_bytes(), ident, True))

    def save(self, value):
        atomic(self.path(value['id']), seal(json.dumps(value, ensure_ascii=False).encode(), value['id']))

    def create(self, label, request_id=None, *, native=None):
        if not isinstance(label, str) or not label.strip() or len(label) > 100:
            raise ValueError('Provide a browser/profile label without credentials')
        request_id = request_id or secrets.token_hex(32)
        if not isinstance(request_id, str) or not request_id or len(request_id) > 200:
            raise ValueError('Use a stable bounded pairing request id')
        ident = hashlib.sha256(request_id.encode()).hexdigest()[:32]
        with lease(self.home, 'sources'):
            if self.path(ident).exists():
                previous = self.load(ident)
                if previous['label'] != label.strip():
                    raise ValueError('PAIRING_REQUEST_CONFLICT: inspect the original source')
                if native and previous.get('native_binding') != native:
                    raise ValueError('PAIRING_REQUEST_CONFLICT: existing source has another binding')
                return previous
            value = {'id': ident, 'label': label.strip(), 'secret': secrets.token_urlsafe(32), 'origin': None, 'cookies': [], 'synced_at': None, 'pending': True, 'enabled': True}
            if native:
                value.update(native_binding=native, origin=native['origin'])
            self.save(value)
            return value

    def metadata(self, value):
        state = ('disabled' if not value['enabled'] else
                 'awaiting_pairing' if value['synced_at'] is None else
                 'awaiting_refresh' if value['pending'] else 'snapshot_available')
        pending_since = value.get('pending_since')
        return {k: value[k] for k in ['id', 'label', 'origin', 'synced_at', 'pending', 'enabled']} | {
            'state': state, 'cookie_count': len(value['cookies']),
            'received_cookie_count': value.get('received_cookie_count', len(value['cookies'])),
            'skipped_cookie_counts': value.get('skipped_cookie_counts', {}),
            'store_id': value.get('store_id'), 'revision': value.get('revision', 0),
            'browser': value.get('native_binding', {}).get('browser'),
            'last_success_age_seconds': age_seconds(value['synced_at']),
            'pending_age_seconds': (age_seconds(pending_since / 1000) if value['pending'] and
                                    type(pending_since) in (int, float) else None)}

    def list(self):
        return [self.metadata(self.load(p.stem)) for p in sorted((self.home / 'sources').glob('*.dpapi'))]

    def snapshot(self, ident):
        value = self.load(ident)
        if not value['enabled'] or value['synced_at'] is None:
            raise ValueError('LOGIN_SOURCE_NOT_READY: pair/enable the selected source in local setup')
        return value

    def refresh(self, ident, timeout=SYNC_TIMEOUT, *, pairing_timeout=None):
        value = self.load(ident)
        if not value['enabled']:
            raise ValueError('LOGIN_SOURCE_DISABLED: enable the selected source in local setup')
        ensure(self.home)
        with lease(self.home, 'sources'):
            value = self.load(ident)
            if not value['enabled']:
                raise ValueError('LOGIN_SOURCE_DISABLED: enable the selected source in local setup')
            revision = value.get('revision', 0)
            requested_at = int(time.time() * 1000)
            if pairing_timeout is not None and value['synced_at'] is None:
                timeout = min(timeout, pairing_timeout)
            value['pending'] = True
            value['pending_since'] = requested_at
            self.save(value)
        deadline = time.monotonic() + timeout
        while True:
            value = self.load(ident)
            if not value['enabled']:
                raise ValueError('LOGIN_SOURCE_DISABLED: enable the selected source in local setup')
            if value.get('revision', 0) > revision and value.get('last_issued_at', 0) >= requested_at:
                return value
            if time.monotonic() >= deadline:
                break
            time.sleep(min(.25, max(0, deadline - time.monotonic())))
        if value['synced_at'] is None:
            raise ValueError('LOGIN_SOURCE_PAIRING_INCOMPLETE: no authenticated snapshot received; install/enable the source extension in the selected browser profile and check extension status')
        message = ('LOGIN_SOURCE_REFRESH_TIMEOUT: no new authenticated snapshot received; check that the selected '
                   'browser/profile and its extension are running. The previous snapshot is retained.')
        if value.get('native_binding', {}).get('browser') == 'chrome':
            from .chrome_load import MISSING, MISSING_HINT
            from .native import chrome_extension_load
            diagnostic = chrome_extension_load(self.home)
            # The persisted standard-profile path cannot establish which
            # profile owns this source. Do not skip the actual refresh wait.
            current = self.load(ident)
            if not current['enabled']:
                raise ValueError('LOGIN_SOURCE_DISABLED: enable the selected source in local setup')
            if current.get('revision', 0) > revision and current.get('last_issued_at', 0) >= requested_at:
                return current
            if diagnostic and diagnostic['state'] == MISSING:
                message += (' ' + MISSING_HINT + ': the standard Chrome profile references a missing versioned '
                            'plugin-cache extension; its association with this login source is unverified. '
                            'If that is the selected profile, load the persistent extension directory without '
                            'uninstalling the existing extension, then retry.')
        raise ValueError(message)

    def request_sync(self, ident):
        return self.metadata(self.refresh(ident, pairing_timeout=5)) | {'state': 'refreshed'}

    def enable(self, ident, enabled):
        with lease(self.home, 'sources'):
            value = self.load(ident)
            value['enabled'] = bool(enabled)
            self.save(value)


def valid_domain(domain):
    if domain.startswith('[') and domain.endswith(']'):
        try:
            return ipaddress.ip_address(domain[1:-1]).version == 6 and '%' not in domain
        except ValueError:
            return False
    return len(domain) <= 253 and bool(re.fullmatch(r'\.?[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.?', domain))


def valid_partition_key(value):
    if not isinstance(value, dict) or not isinstance(value.get('topLevelSite'), str):
        return False
    if set(value) - {'topLevelSite', 'hasCrossSiteAncestor'}:
        return False
    if 'hasCrossSiteAncestor' in value and type(value['hasCrossSiteAncestor']) is not bool:
        return False
    top_level_site = value['topLevelSite']
    if top_level_site.startswith('chrome://'):
        # Chromium serializes WebUI schemeful sites as chrome://host. Check the
        # original single-label host before urlsplit can normalize whitespace.
        host = top_level_site[len('chrome://'):]
        return bool(re.fullmatch(r'[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?', host) and valid_domain(host))
    if top_level_site.startswith('chrome-extension://'):
        # Chromium extension IDs are exactly 32 lowercase letters in a-p.
        # Match the original schemeful-site serialization, without URL parsing
        # that could normalize otherwise invalid input.
        return bool(re.fullmatch(r'chrome-extension://[a-p]{32}', top_level_site))
    try:
        site = urlsplit(value['topLevelSite'])
        return (site.scheme in {'http', 'https'} and bool(site.hostname) and
                not site.username and not site.password and not site.query and
                not site.fragment and site.path in ('', '/') and valid_domain(
                    '[' + site.hostname + ']' if ':' in site.hostname else site.hostname) and
                len(value['topLevelSite']) <= 512)
    except ValueError:
        return False


def validate_cookie(row):
    if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ['name', 'value', 'domain', 'path']):
        raise ValueError('invalid_record')
    if len(row['name']) > 4096 or len(row['value']) > 65536 or not valid_domain(row['domain']) or not row['path'].startswith('/'):
        raise ValueError('invalid_attributes')
    for key in ['secure', 'httpOnly', 'hostOnly', 'session']:
        if key in row and type(row[key]) is not bool:
            raise ValueError('invalid_flags')
    if 'expirationDate' in row and (type(row['expirationDate']) not in (int, float) or not math.isfinite(row['expirationDate']) or row['expirationDate'] < 0):
        raise ValueError('invalid_expiry')
    if row.get('session') is False and 'expirationDate' not in row:
        raise ValueError('invalid_expiry')
    if 'sameSite' in row and row['sameSite'] not in ('unspecified', 'no_restriction', 'lax', 'strict'):
        raise ValueError('invalid_same_site')
    if row.get('firstPartyDomain'):
        raise ValueError('unsupported_first_party_domain')
    if row.get('partitionKey') is not None and not valid_partition_key(row['partitionKey']):
        raise ValueError('unsupported_partition_key')
    keys = ['name', 'value', 'domain', 'path', 'expirationDate', 'secure', 'httpOnly',
            'sameSite', 'hostOnly', 'session', 'partitionKey']
    return {k: row[k] for k in keys if k in row and row[k] is not None}


def validate_cookies(rows, *, skip_invalid=False):
    if not isinstance(rows, list) or len(rows) > 30000:
        raise ValueError('SNAPSHOT_COOKIE_LIST_INVALID')
    result, skipped = [], {}
    for row in rows:
        try:
            result.append(validate_cookie(row))
        except ValueError as error:
            if not skip_invalid:
                raise
            reason = str(error)
            skipped[reason] = skipped.get(reason, 0) + 1
    if skip_invalid:
        return result, skipped
    return result


def accept_snapshot(value, data, origin):
    if data['request_nonce'] in value.get('recent_imports', []):
        return False
    rows = data['cookies']
    cookies, skipped = validate_cookies(rows, skip_invalid=True)
    if rows and not cookies:
        raise ValueError('SNAPSHOT_ALL_COOKIES_REJECTED')
    store_id = data.get('store_id')
    if store_id is not None and (not isinstance(store_id, str) or len(store_id) > 128):
        raise ValueError('COOKIE_STORE_INVALID')
    if 'store_id' in value and value['store_id'] != store_id:
        raise ValueError('COOKIE_STORE_CHANGED')
    old_store_ids = {row.get('storeId') for row in rows if isinstance(row, dict) and isinstance(row.get('storeId'), str)}
    if len(old_store_ids) > 1 or (store_id and old_store_ids and old_store_ids != {store_id}):
        raise ValueError('COOKIE_STORE_CHANGED')
    if old_store_ids and value.get('observed_store_id') not in (None, next(iter(old_store_ids))):
        raise ValueError('COOKIE_STORE_CHANGED')
    recent = (value.get('recent_imports', []) + [data['request_nonce']])[-128:]
    value.update(cookies=cookies, origin=origin, synced_at=time.time(),
                 pending=data['issued_at'] < value.get('pending_since', 0), recent_imports=recent,
                 last_issued_at=data['issued_at'], revision=value.get('revision', 0) + 1,
                 received_cookie_count=len(rows), skipped_cookie_counts=skipped)
    if store_id is not None:
        value['store_id'] = store_id
    if old_store_ids:
        value['observed_store_id'] = next(iter(old_store_ids))
    return True


def serve(home, port=0):
    home = plain(home)
    sources = Sources(home)
    instance = secrets.token_hex(16)
    with lease(home, 'auth-daemon'):
        guard = threading.Lock()
        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup()
                self.connection.settimeout(12)

            def log_message(self, *_):
                pass

            def respond(self, code, value, origin=None):
                data = json.dumps(value, ensure_ascii=False).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Length', str(len(data)))
                if origin:
                    self.send_header('Access-Control-Allow-Origin', origin)
                    self.send_header('Vary', 'Origin')
                self.end_headers()
                self.wfile.write(data)

            def route(self):
                if self.headers.get('Host') != '127.0.0.1:' + str(self.server.server_port):
                    raise ValueError('Unexpected loopback host')
                parts = self.path.split('/')
                if len(parts) != 4 or parts[1] != 'source' or parts[3] != 'sync':
                    raise ValueError('Unknown endpoint')
                value = sources.load(parts[2])
                origin = self.headers.get('Origin') or self.headers.get('X-Extension-Origin', '')
                if not EXTENSION.fullmatch(origin) or value['origin'] not in (None, origin) or not value['enabled']:
                    raise ValueError('Unpaired or disabled browser extension')
                return value, origin, parts[3]

            def do_OPTIONS(self):
                try:
                    _, origin, _ = self.route()
                    self.send_response(204)
                    self.send_header('Access-Control-Allow-Origin', origin)
                    self.send_header('Access-Control-Allow-Methods', 'POST, OPTIONS')
                    self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-Extension-Origin')
                    self.send_header('Access-Control-Max-Age', '300')
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                except (ValueError, OSError):
                    self.respond(403, {'ok': False})

            def do_GET(self):
                if self.path == '/health' and self.headers.get('Host') == '127.0.0.1:' + str(self.server.server_port):
                    return self.respond(200, {'service': 'isolated-browser-auth', 'version': VERSION,
                                              'snapshot_protocol': AUTH_PROTOCOL, 'port': self.server.server_port,
                                              'pid': os.getpid(), 'instance': instance})
                self.handle_source(False)

            def do_POST(self):
                self.handle_source(True)

            def handle_source(self, post):
                origin = None
                authenticated = False
                try:
                    with guard, lease(home, 'sources'):
                        value, origin, action = self.route()
                        if post and action == 'sync':
                            length = int(self.headers.get('Content-Length', '0'))
                            if length < 2 or length > 12 * 1024 * 1024 or self.headers.get('Transfer-Encoding'):
                                raise ValueError('Bounded JSON snapshot required')
                            data = decrypt_snapshot(value, origin, json.loads(self.rfile.read(length)))
                            authenticated = True
                            if accept_snapshot(value, data, origin):
                                sources.save(value)
                        else:
                            raise ValueError('Unsupported request')
                        proof = hmac.new(value['secret'].encode(), (data['request_nonce']+'|'+str(data['issued_at'])).encode(), hashlib.sha256).hexdigest()
                        self.respond(200, {'ok': True, 'proof': proof, **sources.metadata(value)}, origin)
                except (ValueError, OSError, KeyError, TypeError, OverflowError, subprocess.SubprocessError) as error:
                    safe_codes = {'SNAPSHOT_COOKIE_LIST_INVALID', 'SNAPSHOT_ALL_COOKIES_REJECTED',
                                  'COOKIE_STORE_INVALID', 'COOKIE_STORE_CHANGED'}
                    code = str(error) if authenticated and str(error) in safe_codes else 'AUTH_OR_SNAPSHOT_FAILED'
                    self.respond(403, {'ok': False, 'error': code}, origin)

        server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        server.daemon_threads = True
        atomic(home / 'auth-runtime.json', {'service': 'isolated-browser-auth', 'version': VERSION,
               'snapshot_protocol': AUTH_PROTOCOL, 'port': server.server_port, 'pid': os.getpid(), 'instance': instance})
        atomic(home / 'auth-config.json', {'port': server.server_port})
        server.serve_forever(poll_interval=.5)


def ensure(home):
    home = plain(home)
    def alive():
        changed = False
        for attempt in range(3):
            if attempt:
                time.sleep(.05)
            runtime = read(home / 'auth-runtime.json', {})
            if not runtime.get('port'):
                if changed:
                    continue
                return None
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open('http://127.0.0.1:' + str(runtime['port']) + '/health', timeout=1) as response:
                    result = json.load(response)
                reachable = True
            except (OSError, ValueError):
                reachable = False
            current = read(home / 'auth-runtime.json', {})
            if runtime != current:
                changed = True
                continue
            if not reachable:
                if changed:
                    continue
                return None
            if not isinstance(result, dict) or result.get('service') != 'isolated-browser-auth':
                raise ValueError('AUTH_PORT_IN_USE: fixed pairing port belongs to an unexpected service; inspect local setup')
            if result.get('snapshot_protocol') != AUTH_PROTOCOL:
                raise ValueError('AUTH_SERVICE_UPGRADE_REQUIRED: an older or incompatible local receiver is running. Restart that receiver using the new plugin, preserving the existing pairing and port.')
            # Current receivers advertise their own metadata identity. Older
            # protocol-2 receivers remain usable with a stable readback, but
            # their PID is only a local metadata hint, not an HTTP identity.
            modern = 'instance' in runtime or 'instance' in result
            identity_matches = (not modern or
                isinstance(current.get('instance'), str) and bool(ID.fullmatch(current['instance'])) and
                all(current.get(key) == result.get(key) for key in ('service', 'version', 'snapshot_protocol', 'instance', 'pid', 'port')) and
                type(current.get('pid')) is int and current['pid'] > 0)
            if not identity_matches or (current.get('version') is not None and current['version'] != result.get('version')):
                changed = True
                continue
            return current | {'version': result.get('version'), 'snapshot_protocol': AUTH_PROTOCOL,
                              'identity_verified': modern}
        raise ValueError('AUTH_RUNTIME_CHANGED: receiver metadata changed or its identity did not match health; recheck before starting another receiver')
    current = alive()
    if current:
        return current
    with lease(home, 'auth-start', timeout=10):
        current = alive()
        if current:
            return current
        port = read(home / 'auth-config.json', {}).get('port', 0)
        process = subprocess.Popen([sys.executable, '-B', str(Path(__file__).resolve().parents[1] / 'main.py'), '--home', str(home), '--auth-daemon', '--port', str(port)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0, start_new_session=os.name != 'nt')
        threading.Thread(target=process.wait, daemon=True).start()
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if process.poll() is not None:
                break
            current = alive()
            if current:
                return current
            time.sleep(.1)
    raise ValueError('AUTH_SERVICE_START_FAILED: inspect local setup; do not replace saved pairing credentials')
