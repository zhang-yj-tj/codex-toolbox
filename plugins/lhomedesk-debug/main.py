"""LHomeDesk remote debugging. UTF-8 stdio only; no automatic windows."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import queue
import re
import sys
import threading
import time
import uuid

from remotedebug import VERSION
from remotedebug.activation import ActivationManager, Bridge
from remotedebug.approval import ApprovalManager, thread_id_from_metadata
from remotedebug.runtime import BrowserWorker, locate_browser
from remotedebug.login import AuthenticatedFetcher, run_login
from remotedebug.state import PrivateConfig, default_home


class DebugError(RuntimeError):
    pass


def error_code(error):
    value = getattr(error, 'code', str(error))
    return value if isinstance(value, str) and re.fullmatch(r'[A-Z][A-Z0-9_]{1,79}', value) else 'REMOTE_DEBUG_FAILED'


def tools():
    text = {'type': 'string'}
    def item(name, description, properties=None, required=None, read=False):
        return {'name': name, 'description': description, 'inputSchema': {'type': 'object',
            'properties': properties or {}, 'required': required or [], 'additionalProperties': False},
            'annotations': {'readOnlyHint': read, 'destructiveHint': name in ('activate', 'send_ssh'),
                            'idempotentHint': name == 'disconnect'}}
    return [
        item('health', 'Read static prerequisites and safe activation state. Does not activate, launch a browser or connect.', read=True),
        item('activate', 'Activate with the user-chosen HTTPS /api/activation. No credential arguments. Preserve valid configuration on failure.', {'url': text}, ['url']),
        item('list_devices', 'List devices through the verified local full client after activation. Listing is not approval to connect.', read=True),
        item('connect', 'Obtain actual host-user approval for this conversation and target, then connect SSH (default) or read-only watch. Same active binding reuses approval; three hours without real conversation messages revokes it.',
             {'target': {'type': 'string', 'pattern': '^[0-9]{9}$'}, 'mode': {'type': 'string', 'enum': ['ssh', 'watch']}, 'request_id': text}, ['target', 'request_id']),
        item('send_ssh', 'Send task-authorized interactive terminal input once. ACK is input receipt, not command completion. Never replay unknown writes.', {'session': text, 'text': text, 'request_id': text}, ['session', 'text', 'request_id']),
        item('read_ssh', 'Read bounded terminal output from this conversation connection; does not renew approval. Output may contain private remote data; do not expose credentials or publish it.', {'session': text, 'offset': {'type': 'integer', 'minimum': 0}, 'limit': {'type': 'integer', 'minimum': 4, 'maximum': 65536}}, ['session'], True),
        item('capture_screen', 'Capture an actual live frame from an approved read-only watch connection. No keyboard, mouse, clipboard or transfer.', {'session': text}, ['session'], True),
        item('connection_status', 'Read this conversation connection state and enforce inactivity expiration.', {'session': text}, ['session'], True),
        item('disconnect', 'Close only the specified connection owned by this conversation. Repeated close is safe; no new approval.', {'session': text}, ['session'])]


class Engine:
    def __init__(self, home, *, worker=None, activation=None, bridge=None, approvals=None):
        self.home = Path(home)
        self.config_store = PrivateConfig(self.home / 'private-config.dpapi')
        self.config = self.config_store.load()
        self.activation = activation or ActivationManager(fetcher=AuthenticatedFetcher(self.home), config=self.config)
        self.bridge = bridge or Bridge()
        self.approvals = approvals or ApprovalManager()
        self.worker = worker or BrowserWorker(self.home, self.config)
        self.connections, self.requests = {}, {}
        self.lock = threading.RLock()
        self.worker.on_failure = self._worker_failed
        self.stopped = threading.Event()
        self.monitor = threading.Thread(target=self._monitor, daemon=True)
        self.monitor.start()
        self.binding_monitor = threading.Thread(target=self._binding_monitor, daemon=True)
        self.binding_monitor.start()

    def _worker_failed(self):
        self.approvals.revoke_all()
        with self.lock:
            for row in self.connections.values():
                row['closed'] = True

    def _close(self, ident):
        with self.lock:
            row = self.connections.get(ident)
            if row is None or row['closed']:
                return {'session': ident, 'state': 'closed'}
            row['closed'] = True
        try:
            return self.worker.call('close', {'session': ident}, timeout=5)
        except Exception:
            # A failed close must not leave other leases able to keep this worker alive.
            self.worker.close()
            self.approvals.revoke_all()
            with self.lock:
                for current in self.connections.values():
                    current['closed'] = True
            return {'session': ident, 'state': 'closed', 'worker_stopped': True}

    def sweep(self):
        revoked = self.approvals.sweep()
        with self.lock:
            targets = [ident for ident, row in self.connections.items() if row['grant'] in revoked and not row['closed']]
        for ident in targets:
            self._close(ident)

    def _monitor(self):
        while not self.stopped.wait(1):
            try:
                self.sweep()
            except Exception:
                self.approvals.revoke_all()
                with self.lock:
                    targets = list(self.connections)
                for ident in targets:
                    self._close(ident)

    def _binding_monitor(self):
        # Slow network refresh must never hold up the inactivity watchdog.
        while not self.stopped.wait(5):
            try:
                with self.lock:
                    active = any(not row['closed'] for row in self.connections.values())
                if active:
                    self._prepared()
            except Exception:
                self.approvals.revoke_all()
                with self.lock:
                    targets = list(self.connections)
                for ident in targets:
                    self._close(ident)

    def _prepared(self):
        try:
            config = self.activation.get()
        except Exception as error:
            if error_code(error) not in ('ACTIVATION_REQUIRED', 'ACTIVATION_NOT_CONFIGURED') or not self.config.get('activation_url'):
                raise
            self.activation.activate(self.config['activation_url'])
            config = self.activation.get()
        bridge = self.bridge.validate(config['signal_url'], passwordless=config['passwordless_remote_control'])
        service = hashlib.sha256(config['signal_url'].encode()).hexdigest()
        identity = bridge['controller_identity']
        with self.lock:
            obsolete = [ident for ident, row in self.connections.items() if not row['closed'] and
                        (row['grant'].activation_identity != service or row['grant'].local_identity != identity)]
        for ident in obsolete:
            with self.lock:
                self.approvals.revoke(self.connections[ident]['grant'])
            self._close(ident)
        return service, identity

    def _owned(self, params, ident, *, check=True):
        thread = thread_id_from_metadata(params)
        with self.lock:
            row = self.connections.get(ident)
            if row is None or row['thread'] != thread:
                raise DebugError('CONNECTION_NOT_OWNED')
        if check:
            if row['closed'] or not self.approvals.valid(row['grant']):
                self._close(ident)
                raise DebugError('CONNECTION_APPROVAL_REQUIRED')
            self._prepared()
            if row['closed'] or not self.approvals.valid(row['grant']):
                raise DebugError('CONNECTION_APPROVAL_REQUIRED')
        return row

    def dispatch(self, params, approve, cancelled=None):
        cancelled = cancelled or threading.Event()
        name, args = params.get('name'), params.get('arguments') or {}
        expected = next((row['inputSchema'] for row in tools() if row['name'] == name), None)
        if expected is None or not isinstance(args, dict) or set(args) - set(expected['properties']) or any(k not in args for k in expected['required']):
            raise DebugError('INVALID_ARGUMENTS')
        self.sweep()
        if name == 'health':
            return {'plugin': 'lhomedesk-debug', 'version': VERSION, 'activation': self.activation.status(),
                'activation_configured': bool(self.config.get('activation_url')),
                'browser_available': bool(locate_browser(self.config)), 'idle_seconds': 10800,
                'modes': ['ssh', 'watch'], 'connection_approval': 'host_user_elicitation',
                'activity_source': 'verified_exact_codex_thread_events', 'window_opened': False}
        if name == 'activate':
            candidate = self.activation.stage(args['url'])
            saved = self.config | {'activation_url': args['url']}
            self.config_store.save(saved)
            value = self.activation.adopt(candidate)
            self.config.update(saved)
            self.approvals.revoke_all()
            with self.lock:
                previous = list(self.connections)
            for ident in previous:
                self._close(ident)
            return value
        if name == 'list_devices':
            service, identity = self._prepared()
            config = self.activation.get()
            return self.worker.call('devices', {'expected_signal': config['signal_url'],
                'expected_controller': identity, 'expected_passwordless': config['passwordless_remote_control']}, timeout=40)
        if name == 'connect':
            thread = thread_id_from_metadata(params)
            target, mode, request = args['target'], args.get('mode', 'ssh'), args['request_id']
            if not isinstance(target, str) or not re.fullmatch(r'[0-9]{9}', target) or mode not in ('ssh', 'watch') or not isinstance(request, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', request):
                raise DebugError('INVALID_ARGUMENTS')
            service, identity = self._prepared()
            grant = self.approvals.ensure(thread, identity, target, service, {'ssh', 'watch'}, approve)
            self.sweep()
            if cancelled.is_set():
                self.approvals.revoke(grant)
                self.sweep()
                raise DebugError('REQUEST_CANCELLED')
            if self._prepared() != (service, identity) or not self.approvals.valid(grant):
                raise DebugError('CONNECTION_APPROVAL_REQUIRED')
            key = (thread, request)
            with self.lock:
                existing = self.requests.get(key)
                if existing:
                    row = self.connections[existing]
                    if row['target'] != target or row['mode'] != mode:
                        raise DebugError('REQUEST_CONFLICT')
                    if row['closed'] or row['grant'] != grant:
                        raise DebugError('CONNECTION_CLOSED_USE_NEW_REQUEST')
                else:
                    ident = uuid.uuid4().hex
                    self.connections[ident] = {'thread': thread, 'target': target, 'mode': mode, 'grant': grant, 'closed': False}
                    self.requests[key] = ident
            if existing:
                return self.worker.call('status', {'session': existing}, timeout=5)
            try:
                config = self.activation.get()
                value = self.worker.call('connect', {'session': ident, 'target': target, 'mode': mode,
                    'expected_signal': config['signal_url'], 'expected_controller': identity,
                    'expected_passwordless': config['passwordless_remote_control']}, timeout=40)
                if cancelled.is_set() or self.connections[ident]['closed'] or not self.approvals.valid(grant) or self._prepared() != (service, identity):
                    self.approvals.revoke(grant)
                    # A close-before-connect races with browser startup; close is
                    # repeated intentionally and the worker retires this token.
                    self.worker.call('close', {'session': ident}, timeout=5)
                    raise DebugError('CONNECTION_APPROVAL_REQUIRED')
                return value
            except Exception:
                self._close(ident)
                raise
        ident = args.get('session')
        row = self._owned(params, ident, check=name != 'disconnect')
        if name == 'disconnect':
            return self._close(ident)
        if cancelled.is_set():
            raise DebugError('REQUEST_CANCELLED')
        if name == 'send_ssh':
            if row['mode'] != 'ssh':
                raise DebugError('SSH_CONNECTION_REQUIRED')
            text, request = args['text'], args['request_id']
            if not isinstance(text, str) or not 0 < len(text.encode('utf-8')) <= 32768 or not isinstance(request, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', request):
                raise DebugError('INVALID_ARGUMENTS')
            return self.worker.call('write', {'session': ident, 'text': text, 'request_id': request}, timeout=12)
        if name == 'read_ssh':
            if row['mode'] != 'ssh':
                raise DebugError('SSH_CONNECTION_REQUIRED')
            return self.worker.call('read', {'session': ident, 'offset': args.get('offset', 0), 'limit': args.get('limit', 16384)}, timeout=5)
        if name == 'capture_screen':
            if row['mode'] != 'watch':
                raise DebugError('WATCH_CONNECTION_REQUIRED')
            return self.worker.call('screenshot', {'session': ident}, timeout=15)
        if name == 'connection_status':
            return self.worker.call('status', {'session': ident}, timeout=5)
        raise DebugError('UNKNOWN_TOOL')

    def close(self):
        self.stopped.set()
        self.approvals.revoke_all()
        self.worker.close()


class Stdio:
    def __init__(self, engine):
        self.engine, self.client = engine, {}
        self.write_lock, self.pending_lock = threading.Lock(), threading.Lock()
        self.pending, self.cancelled = {}, {}
        self.calls = queue.Queue()
        self.closed = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def send(self, value):
        raw = (json.dumps(value, ensure_ascii=False) + '\n').encode('utf-8')
        with self.write_lock:
            sys.stdout.buffer.write(raw)
            sys.stdout.buffer.flush()

    def approve(self, prompt, cancelled):
        capabilities = self.client.get('capabilities', {}).get('elicitation')
        if not isinstance(capabilities, dict) or (capabilities and 'form' not in capabilities):
            raise DebugError('HOST_ELICITATION_REQUIRED')
        ident, result = 'approval-' + uuid.uuid4().hex, queue.Queue()
        with self.pending_lock:
            self.pending[ident] = result
        try:
            self.send({'jsonrpc': '2.0', 'id': ident, 'method': 'elicitation/create', 'params': {
                'mode': 'form', 'message': '允许本聊天连接设备 ' + prompt['target_id'] +
                    ' 进行 SSH 调试及只读画面查看吗？连续三小时没有用户消息或正常助手回复后自动断开。',
                'requestedSchema': {'type': 'object', 'properties': {'allow_connection': {
                    'type': 'boolean', 'title': '允许此聊天连接指定设备', 'default': False}}, 'required': ['allow_connection']}}})
            deadline = time.monotonic() + 120
            while not self.closed.is_set() and not cancelled.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                try:
                    response = result.get(timeout=min(.1, remaining))
                    break
                except queue.Empty:
                    continue
            else:
                return False
            return (not self.closed.is_set() and not cancelled.is_set() and response.get('action') == 'accept' and
                    isinstance(response.get('content'), dict) and response['content'].get('allow_connection') is True)
        finally:
            with self.pending_lock:
                self.pending.pop(ident, None)

    def _run(self):
        while not self.closed.is_set():
            try:
                request = self.calls.get(timeout=.2)
            except queue.Empty:
                continue
            ident = request['id']
            try:
                cancellation = self.cancelled[ident]
                value = self.engine.dispatch(request.get('params', {}), lambda prompt: self.approve(prompt, cancellation), cancellation)
                if request.get('params', {}).get('name') == 'capture_screen':
                    content = [{'type': 'image', 'data': value['data'], 'mimeType': value['mime_type']}]
                else:
                    content = [{'type': 'text', 'text': json.dumps(value, ensure_ascii=False)}]
                result = {'content': content}
            except Exception as error:
                result = {'isError': True, 'content': [{'type': 'text', 'text': error_code(error)}]}
            self.send({'jsonrpc': '2.0', 'id': ident, 'result': result})
            self.cancelled.pop(ident, None)

    def run(self):
        try:
            while True:
                raw = sys.stdin.buffer.readline(1024 * 1024 + 1)
                if not raw:
                    break
                if len(raw) > 1024 * 1024:
                    raise DebugError('REQUEST_TOO_LARGE')
                ident = None
                try:
                    request = json.loads(raw.decode('utf-8'))
                    ident, method = request.get('id'), request.get('method')
                    if method is None:
                        with self.pending_lock:
                            target = self.pending.get(ident)
                        if target:
                            target.put(request.get('result', {}))
                        continue
                    if method == 'notifications/cancelled':
                        target = self.cancelled.get(request.get('params', {}).get('requestId'))
                        if target:
                            target.set()
                        continue
                    if ident is None:
                        continue
                    if method == 'initialize':
                        self.client = request.get('params', {})
                        value = {'protocolVersion': '2025-11-25', 'capabilities': {'tools': {}},
                                 'serverInfo': {'name': 'lhomedesk-debug', 'version': VERSION}}
                    elif method == 'tools/list':
                        value = {'tools': tools()}
                    elif method == 'ping':
                        value = {}
                    elif method == 'tools/call':
                        if ident in self.cancelled or self.calls.qsize() >= 32:
                            raise DebugError('REQUEST_BUSY')
                        self.cancelled[ident] = threading.Event()
                        self.calls.put(request)
                        continue
                    else:
                        self.send({'jsonrpc': '2.0', 'id': ident, 'error': {'code': -32601, 'message': 'Unknown method'}})
                        continue
                    self.send({'jsonrpc': '2.0', 'id': ident, 'result': value})
                except Exception as error:
                    self.send({'jsonrpc': '2.0', 'id': ident if isinstance(ident, (str, int)) else None,
                               'error': {'code': -32600, 'message': error_code(error)}})
        finally:
            self.closed.set()
            with self.pending_lock:
                for target in self.pending.values():
                    target.put({'action': 'cancel'})
            self.engine.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, default=default_home())
    parser.add_argument('--stdio', action='store_true')
    parser.add_argument('--health', action='store_true')
    parser.add_argument('--login', action='store_true', help='User-initiated visible SSO login; never invoked by MCP')
    parser.add_argument('--activation-url', help='Trusted HTTPS activation address for manual login')
    args = parser.parse_args()
    if args.login:
        if args.stdio or not args.activation_url:
            raise DebugError('INVALID_ARGUMENTS')
        store = PrivateConfig(args.home / 'private-config.dpapi')
        config = store.load()
        value = run_login(args.home, args.activation_url, config)
        config['activation_url'] = args.activation_url
        store.save(config)
        sys.stdout.buffer.write((json.dumps({'authenticated': value['authenticated']}) + '\n').encode('utf-8'))
        return
    engine = Engine(args.home)
    if args.stdio:
        return Stdio(engine).run()
    try:
        result = engine.dispatch({'name': 'health'}, lambda _: False)
        sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + '\n').encode('utf-8'))
    finally:
        engine.close()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        sys.stderr.write(error_code(error) + '\n')
        raise SystemExit(1)
