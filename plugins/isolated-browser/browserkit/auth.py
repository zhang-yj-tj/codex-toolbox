"""User-paired browser extension snapshots, encrypted for the current user."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import hashlib
import hmac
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
import os

from .state import atomic, lease, plain, read, seal
from . import VERSION

ID = re.compile(r'^[a-f0-9]{32}$')
EXTENSION = re.compile(r'^(?:chrome-extension://[a-p]{32}|moz-extension://[a-fA-F0-9-]{36})$')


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
            raise ValueError('Unknown login source; select and pair it in the local setup window')
        return json.loads(seal(path.read_bytes(), ident, True))

    def save(self, value):
        atomic(self.path(value['id']), seal(json.dumps(value, ensure_ascii=False).encode(), value['id']))

    def create(self, label, request_id=None):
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
                return previous
            value = {'id': ident, 'label': label.strip(), 'secret': secrets.token_urlsafe(32), 'origin': None, 'cookies': [], 'synced_at': None, 'pending': True, 'enabled': True}
            self.save(value)
            return value

    def metadata(self, value):
        return {k: value[k] for k in ['id', 'label', 'origin', 'synced_at', 'pending', 'enabled']} | {'cookie_count': len(value['cookies'])}

    def list(self):
        return [self.metadata(self.load(p.stem)) for p in sorted((self.home / 'sources').glob('*.dpapi'))]

    def snapshot(self, ident):
        value = self.load(ident)
        if not value['enabled'] or value['synced_at'] is None:
            raise ValueError('LOGIN_SOURCE_NOT_READY: pair/enable the selected source in local setup')
        return value

    def request_sync(self, ident):
        with lease(self.home, 'sources'):
            value = self.load(ident)
            value['pending'] = True
            self.save(value)
        return self.metadata(value) | {'state': 'queued', 'notice': 'The paired extension syncs on cookie changes and its periodic alarm; no repeated approval. Offline sources retain their last snapshot.'}

    def enable(self, ident, enabled):
        with lease(self.home, 'sources'):
            value = self.load(ident)
            value['enabled'] = bool(enabled)
            self.save(value)


def validate_cookies(rows):
    if not isinstance(rows, list) or len(rows) > 30000:
        raise ValueError('Cookie snapshot exceeds 30,000 entries')
    result = []
    for row in rows:
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ['name', 'value', 'domain', 'path']):
            raise ValueError('Invalid browser cookie record')
        if len(row['name']) > 4096 or len(row['value']) > 65536 or not re.fullmatch(r'[A-Za-z0-9_.-]{1,253}', row['domain']) or not row['path'].startswith('/'):
            raise ValueError('Invalid browser cookie attributes')
        for key in ['secure', 'httpOnly', 'hostOnly']:
            if key in row and type(row[key]) is not bool:
                raise ValueError('Cookie flags must be booleans')
        if 'expirationDate' in row and (type(row['expirationDate']) not in (int, float) or not math.isfinite(row['expirationDate']) or row['expirationDate'] < 0):
            raise ValueError('Invalid cookie expiry')
        if 'sameSite' in row and row['sameSite'] not in {'unspecified', 'no_restriction', 'lax', 'strict'}:
            raise ValueError('Invalid cookie SameSite')
        keys = ['name', 'value', 'domain', 'path', 'expirationDate', 'secure', 'httpOnly', 'sameSite', 'hostOnly', 'partitionKey']
        result.append({k: row[k] for k in keys if k in row})
    return result


def serve(home, port=0):
    home = plain(home)
    sources = Sources(home)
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
                    return self.respond(200, {'service': 'isolated-browser-auth', 'version': VERSION})
                self.handle_source(False)

            def do_POST(self):
                self.handle_source(True)

            def handle_source(self, post):
                origin = None
                try:
                    with guard, lease(home, 'sources'):
                        value, origin, action = self.route()
                        if post and action == 'sync':
                            length = int(self.headers.get('Content-Length', '0'))
                            if length < 2 or length > 12 * 1024 * 1024 or self.headers.get('Transfer-Encoding'):
                                raise ValueError('Bounded JSON snapshot required')
                            data = decrypt_snapshot(value, origin, json.loads(self.rfile.read(length)))
                            if data['request_nonce'] not in value.get('recent_imports', []):
                                recent = (value.get('recent_imports', []) + [data['request_nonce']])[-128:]
                                value.update(cookies=validate_cookies(data['cookies']), origin=origin, synced_at=time.time(), pending=False, recent_imports=recent, last_issued_at=data['issued_at'])
                                sources.save(value)
                        else:
                            raise ValueError('Unsupported request')
                        proof = hmac.new(value['secret'].encode(), (data['request_nonce']+'|'+str(data['issued_at'])).encode(), hashlib.sha256).hexdigest()
                        self.respond(200, {'ok': True, 'proof': proof, **sources.metadata(value)}, origin)
                except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError):
                    self.respond(403, {'ok': False, 'error': 'Pairing, origin, snapshot or current-user encryption check failed'}, origin)

        server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        server.daemon_threads = True
        atomic(home / 'auth-runtime.json', {'service': 'isolated-browser-auth', 'version': VERSION, 'port': server.server_port, 'pid': os.getpid()})
        atomic(home / 'auth-config.json', {'port': server.server_port})
        server.serve_forever(poll_interval=.5)


def ensure(home):
    home = plain(home)
    def alive():
        runtime = read(home / 'auth-runtime.json', {})
        if not runtime.get('port'):
            return None
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open('http://127.0.0.1:' + str(runtime['port']) + '/health', timeout=1) as response:
                result = json.load(response)
                return runtime if result == {'service': 'isolated-browser-auth', 'version': VERSION} else None
        except (OSError, ValueError):
            return None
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
