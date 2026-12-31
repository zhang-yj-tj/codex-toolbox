"""LHomeDesk remote debugging. UTF-8 stdio only; no automatic windows."""
from contextlib import ExitStack
from pathlib import Path
import argparse
import hashlib
import errno
import json
import os
import queue
import re
import sys
import threading
import uuid

from remotedebug import CLOSE_REASONS, SSH_CLOSE_REASONS, SSH_INPUT_LIMIT, VERSION
from remotedebug.activation import ActivationManager, Bridge, activation_settings
from remotedebug.approval import ApprovalError, ApprovalManager, thread_id_from_metadata
from remotedebug.chat_approval import verify_instruction
from remotedebug.runtime import BrowserWorker, locate_browser
from remotedebug.login import AuthenticatedFetcher, public_login_url, run_login
from remotedebug.state import PrivateConfig, default_home, plain_path


class DebugError(RuntimeError):
    def __init__(self, code, *, close_reason=None):
        super().__init__(code)
        self.close_reason = close_reason if isinstance(close_reason, str) and close_reason in CLOSE_REASONS else None


def error_code(error):
    value = getattr(error, 'code', str(error))
    return value if isinstance(value, str) and re.fullmatch(r'[A-Z][A-Z0-9_]{1,79}', value) else 'REMOTE_DEBUG_FAILED'


def _lock_device_byte(stream, *, shared=False):
    if os.name != 'nt':
        import fcntl
        mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
        fcntl.flock(stream, mode | fcntl.LOCK_NB)
        return

    import msvcrt
    if not shared:
        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        return

    # The CRT read-lock variants are exclusive too. Use Windows shared byte locking
    # on the exact byte used by older versions of the plugin.
    import ctypes
    from ctypes import wintypes

    class Overlapped(ctypes.Structure):
        _fields_ = [('Internal', ctypes.c_size_t), ('InternalHigh', ctypes.c_size_t),
                    ('Offset', wintypes.DWORD), ('OffsetHigh', wintypes.DWORD),
                    ('hEvent', wintypes.HANDLE)]

    lock_file = ctypes.WinDLL('kernel32', use_last_error=True).LockFileEx
    lock_file.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                          wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(Overlapped))
    lock_file.restype = wintypes.BOOL
    fail_immediately = 0x00000001
    if not lock_file(msvcrt.get_osfhandle(stream.fileno()), fail_immediately,
                     0, 1, 0, ctypes.byref(Overlapped())):
        raise ctypes.WinError(ctypes.get_last_error())


def tools():
    text = {'type': 'string'}
    def item(name, description, properties=None, required=None, read=False):
        return {'name': name, 'description': description, 'inputSchema': {'type': 'object',
            'properties': properties or {}, 'required': required or [], 'additionalProperties': False},
            'annotations': {'readOnlyHint': read, 'destructiveHint': name in ('activate', 'send_ssh', 'click_ssh_screen'),
                            'idempotentHint': name == 'disconnect'}}
    return [
        item('health', 'Read prerequisites and activation state. Optionally check this host thread, message activity source and approval form support. Does not activate, approve or connect.',
             {'check_connection_context': {'type': 'boolean', 'default': False}}, read=True),
        item('activate', 'Activate using the configured or default LAN/public HTTPS /api/activation pair. Try the LAN first and use public SSO if the LAN is unreachable. Supply both lan_url and public_url to change the pair. The legacy url is accepted only for the built-in addresses. Preserve valid configuration on failure.',
             {'lan_url': text, 'public_url': text, 'url': text}),
        item('list_devices', 'Read the live directory before requesting authorization. For inexact or ambiguous names, present matching names and IDs and ask which device first. A selection alone grants no access.', read=True),
        item('connect', 'Verify the latest direct user message in this chat. Accept 授权连接<device> for SSH or 授权只读查看<device> for watch, or a direct affirmative reply to a single explicit device and mode question in this chat. The same binding may reconnect after transport loss while chat activity is continuous; three hours without real conversation messages revokes it.',
             {'target': {'type': 'string', 'pattern': '^[0-9]{9}$'}, 'mode': {'type': 'string', 'enum': ['ssh', 'watch']}, 'request_id': text}, ['target', 'request_id']),
        item('send_ssh', 'Send task-authorized interactive terminal input once. ACK is input receipt, not command completion. Never replay unknown writes.', {'session': text, 'text': text, 'request_id': text}, ['session', 'text', 'request_id']),
        item('read_ssh', 'Read bounded terminal output from this conversation connection; does not renew approval. Output may contain private remote data; do not expose credentials or publish it.', {'session': text, 'offset': {'type': 'integer', 'minimum': 0}, 'limit': {'type': 'integer', 'minimum': 4, 'maximum': 65536}}, ['session'], True),
        item('capture_screen', 'Capture an actual live frame from an approved read-only watch connection. No keyboard, mouse, clipboard or transfer.', {'session': text}, ['session'], True),
        item('capture_ssh_screen', 'Capture the normal interactive desktop through this approved SSH connection. Returns a JPEG and frame ID; no watch permission is upgraded.', {'session': text}, ['session'], True),
        item('click_ssh_screen', 'Single left-click a pixel in the most recent SSH screenshot. Send once with a stable request ID; an unknown outcome must never be replayed.', {'session': text, 'frame_id': text, 'x': {'type':'integer','minimum':0}, 'y': {'type':'integer','minimum':0}, 'request_id': text}, ['session','frame_id','x','y','request_id']),
        item('connection_status', 'Read this conversation connection state and enforce inactivity expiration.', {'session': text}, ['session'], True),
        item('disconnect', 'Close only this conversation-owned connection. Default end policy: restore display, allow sleep, and do not lock; read-only watch sends a neutral leave for its own session without changing host display or power. watch_leave is sent_unconfirmed or unverified, never a remote state ACK. SSH closes only its terminal. Repeated close is safe; no new approval.', {'session': text}, ['session'])]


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
        self.devices = {}
        self.lock = threading.RLock()
        self.binding_lock = threading.RLock()
        self.worker.on_failure = self._worker_failed
        self.stopped = threading.Event()
        self.monitor = threading.Thread(target=self._monitor, daemon=True)
        self.monitor.start()
        self.binding_monitor = threading.Thread(target=self._binding_monitor, daemon=True)
        self.binding_monitor.start()

    def _reserve(self, target, mode, thread):
        # Keep both locks until this mode's last channel has closed.
        key = (target, mode)
        with self.lock:
            if key in self.devices:
                owner = self.devices[key]
                if owner['thread'] != thread:
                    return False
                owner['count'] += 1
                return True
            directory = plain_path(self.home / 'devices')
            directory.mkdir(exist_ok=True, parents=True)
            stem = hashlib.sha256(target.encode()).hexdigest()
            with ExitStack() as locks:
                legacy = locks.enter_context(plain_path(directory / (stem + '.lock')).open('a+b', buffering=0))
                channel = locks.enter_context(plain_path(directory / f'{stem}-{mode}.lock').open('a+b', buffering=0))
                try:
                    _lock_device_byte(legacy, shared=True)
                    _lock_device_byte(channel)
                except OSError as error:
                    if error.errno in (errno.EACCES, errno.EAGAIN):
                        return False
                    raise
                self.devices[key] = {'locks': locks.pop_all(), 'thread': thread, 'count': 1}
            return True

    def _release(self, target, mode):
        key = (target, mode)
        with self.lock:
            owner = self.devices.get(key)
            if owner:
                owner['count'] -= 1
                if not owner['count']:
                    self.devices.pop(key)['locks'].close()

    def _worker_failed(self):
        self.approvals.revoke_all()
        with self.lock:
            for row in self.connections.values():
                if not row['closed']:
                    row['closed'] = True
                    row.setdefault('close_reason', 'WORKER_FAILED')
                    self._release(row['target'], row['mode'])

    def _close(self, ident, reason=None):
        with self.lock:
            row = self.connections.get(ident)
            if row is None:
                return {'session': ident, 'state': 'closed'}
            if row['closed']:
                return row.get('close_result', self._closed_result(ident, row))
            row['closed'] = True
            if isinstance(reason, str) and reason in CLOSE_REASONS:
                row.setdefault('close_reason', reason)
            last = not any(not other['closed'] and other['grant'] == row['grant']
                           for other in self.connections.values())
        if last:
            self.approvals.revoke(row['grant'])
        try:
            result = self.worker.call('close', {'session': ident}, timeout=5)
            if row['mode'] == 'watch' and 'watch_leave' not in result:
                result['watch_leave'] = 'unverified'
        except Exception:
            # A failed close must not leave other leases able to keep this worker alive.
            self.worker.close()
            self._worker_failed()
            result = {**self._closed_result(ident, row), 'worker_stopped': True}
        with self.lock:
            transport = result.pop('close_reason', None)
            if isinstance(transport, str) and transport in SSH_CLOSE_REASONS:
                row.setdefault('close_reason', transport)
            if 'close_reason' in row:
                result['close_reason'] = row['close_reason']
            row['close_result'] = result
            self._release(row['target'], row['mode'])
        return result

    @staticmethod
    def _closed_result(ident, row):
        result = {'session': ident, 'state': 'closed'}
        if row['mode'] == 'watch':
            result['watch_leave'] = 'unverified'
        if 'close_reason' in row:
            result['close_reason'] = row['close_reason']
        return result

    def sweep(self):
        revoked = self.approvals.sweep_reasons()
        with self.lock:
            targets = [(ident, revoked[row['grant']]) for ident, row in self.connections.items()
                       if row['grant'] in revoked and not row['closed']]
        for ident, reason in targets:
            self._close(ident, reason)

    def _monitor(self):
        while not self.stopped.wait(1):
            try:
                self.sweep()
            except Exception:
                self.approvals.revoke_all()
                with self.lock:
                    targets = list(self.connections)
                for ident in targets:
                    self._close(ident, 'ACTIVITY_CHECK_FAILED')

    def _binding_monitor(self):
        # Slow network refresh must never hold up the inactivity watchdog.
        while not self.stopped.wait(5):
            try:
                with self.lock:
                    active = any(not row['closed'] for row in self.connections.values())
                if active:
                    self._prepared()
            except Exception as error:
                self.approvals.revoke_all()
                reason = ('BINDING_CHECK_UNAVAILABLE' if getattr(error, 'code', None) == 'BRIDGE_UNAVAILABLE'
                          else 'BINDING_CHECK_FAILED')
                with self.lock:
                    targets = list(self.connections)
                for ident in targets:
                    self._close(ident, reason)

    def _prepared(self):
        with self.binding_lock:
            config = self.activation.get()
            service, identity = self._validate_binding(config)
            self._retire_obsolete(service, identity)
            return service, identity, config

    def _validate_binding(self, config):
        bridge = self.bridge.validate(config['signal_url'], passwordless=config['passwordless_remote_control'])
        service = hashlib.sha256(config['signal_url'].encode()).hexdigest()
        return service, bridge['controller_identity']

    def _retire_obsolete(self, service, identity):
        with self.lock:
            obsolete = [(ident, row['grant']) for ident, row in self.connections.items() if
                        row['grant'].activation_identity != service or row['grant'].local_identity != identity]
        for ident, grant in obsolete:
            self.approvals.revoke(grant)
            self._close(ident, 'SERVICE_BINDING_CHANGED')

    def _session_result(self, row, result):
        reason = result.get('error')
        if result.get('state') == 'failed' and isinstance(reason, str) and reason in SSH_CLOSE_REASONS:
            with self.lock:
                row.setdefault('close_reason', reason)
        return result

    def _owned(self, params, ident, *, check=True, local_thread=None):
        thread = local_thread or thread_id_from_metadata(params)
        with self.lock:
            row = self.connections.get(ident)
            if row is None or row['thread'] != thread:
                raise DebugError('CONNECTION_NOT_OWNED')
        if check:
            if row['closed'] or not self.approvals.valid(row['grant']):
                self._close(ident, self.approvals.revoked_reason(row['grant']))
                raise DebugError('CONNECTION_APPROVAL_REQUIRED', close_reason=row.get('close_reason'))
            self._prepared()
            if row['closed'] or not self.approvals.valid(row['grant']):
                raise DebugError('CONNECTION_APPROVAL_REQUIRED', close_reason=row.get('close_reason'))
        return row

    def dispatch(self, params, approve, cancelled=None, *, local_thread=None):
        cancelled = cancelled or threading.Event()
        name, args = params.get('name'), params.get('arguments', {})
        if args is None:
            args = {}
        expected = next((row['inputSchema'] for row in tools() if row['name'] == name), None)
        if expected is None or not isinstance(args, dict) or set(args) - set(expected['properties']) or any(k not in args for k in expected['required']):
            raise DebugError('INVALID_ARGUMENTS')
        self.sweep()
        if name == 'health':
            check = args.get('check_connection_context', False)
            if type(check) is not bool:
                raise DebugError('INVALID_ARGUMENTS')
            status = self.activation.status()
            result = {'plugin': 'lhomedesk-debug', 'version': VERSION, 'activation': status,
                'activation_configured': status['configured'],
                'browser_available': bool(locate_browser(self.config)), 'idle_seconds': 10800,
                'modes': ['ssh', 'watch'], 'connection_approval': 'verified_chat_message',
                'activity_source': 'verified_exact_codex_thread_events', 'window_opened': False}
            if check:
                context = {'host_thread': False, 'form_elicitation': False}
                try:
                    thread = thread_id_from_metadata(params)
                    context['host_thread'] = True
                    self.approvals.check_activity(thread)
                    context['activity'] = 'verified'
                except ApprovalError as error:
                    context['activity'] = error.code
                result['connection_context'] = context
            return result
        if name == 'activate':
            if any(not isinstance(value, str) for value in args.values()):
                raise DebugError('INVALID_ARGUMENTS')
            candidate = self.activation.stage(**args)
            with self.binding_lock:
                service, identity = self._validate_binding(candidate.snapshot())
                saved = {key: value for key, value in self.config.items() if key != 'activation_url'}
                saved.update(candidate.settings())
                self.config_store.save(saved)
                try:
                    value = self.activation.adopt(candidate)
                except Exception:
                    # A short-lived response can expire during the private write.
                    # Keep the previous configuration if adoption cannot commit it.
                    self.config_store.save(self.config)
                    raise
                self.config.pop('activation_url', None)
                self.config.update(saved)
                self._retire_obsolete(service, identity)
            return value
        if name == 'list_devices':
            service, identity, config = self._prepared()
            return self.worker.call('devices', {'expected_signal': config['signal_url'],
                'expected_controller': identity, 'expected_passwordless': config['passwordless_remote_control']}, timeout=40)
        if name == 'connect':
            thread = local_thread or thread_id_from_metadata(params)
            target, mode, request = args['target'], args.get('mode', 'ssh'), args['request_id']
            if not isinstance(target, str) or not re.fullmatch(r'[0-9]{9}', target) or mode not in ('ssh', 'watch') or not isinstance(request, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', request):
                raise DebugError('INVALID_ARGUMENTS')
            if cancelled.is_set():
                raise DebugError('REQUEST_CANCELLED')
            if not self._reserve(target, mode, thread):
                return {'state': 'waiting', 'retry_after_ms': 1000, 'request_id': request,
                        'resource': 'device', 'dispatched': False}
            try:
                return self._connect(thread, target, mode, request, approve, cancelled)
            finally:
                self._release(target, mode)
        ident = args.get('session')
        row = self._owned(params, ident, check=name != 'disconnect', local_thread=local_thread)
        if name == 'disconnect':
            return self._close(ident)
        if cancelled.is_set():
            raise DebugError('REQUEST_CANCELLED')
        if name == 'send_ssh':
            if row['mode'] != 'ssh':
                raise DebugError('SSH_CONNECTION_REQUIRED')
            text, request = args['text'], args['request_id']
            if not isinstance(text, str) or not isinstance(request, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', request):
                raise DebugError('INVALID_ARGUMENTS')
            try:
                size = len(text.encode('utf-8'))
            except UnicodeEncodeError:
                raise DebugError('INVALID_INPUT_UTF8') from None
            if size > SSH_INPUT_LIMIT:
                raise DebugError('INPUT_TOO_LARGE')
            if not size:
                raise DebugError('INVALID_ARGUMENTS')
            return self.worker.call('write', {'session': ident, 'text': text, 'request_id': request}, timeout=12)
        if name == 'read_ssh':
            if row['mode'] != 'ssh':
                raise DebugError('SSH_CONNECTION_REQUIRED')
            result = self.worker.call('read', {'session': ident, 'offset': args.get('offset', 0),
                                               'limit': args.get('limit', 16384)}, timeout=5)
            return self._session_result(row, result)
        if name == 'capture_screen':
            if row['mode'] != 'watch':
                raise DebugError('WATCH_CONNECTION_REQUIRED')
            return self.worker.call('screenshot', {'session': ident}, timeout=15)
        if name == 'capture_ssh_screen':
            if row['mode'] != 'ssh':
                raise DebugError('SSH_CONNECTION_REQUIRED')
            return self.worker.call('ssh_screenshot', {'session': ident}, timeout=25)
        if name == 'click_ssh_screen':
            if row['mode'] != 'ssh':
                raise DebugError('SSH_CONNECTION_REQUIRED')
            frame, x, y, request = args.get('frame_id'), args.get('x'), args.get('y'), args.get('request_id')
            if not isinstance(frame, str) or not re.fullmatch(r'[a-f0-9]{32}', frame) or type(x) is not int or type(y) is not int or x < 0 or y < 0 or not isinstance(request, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', request):
                raise DebugError('INVALID_ARGUMENTS')
            return self.worker.call('ssh_click', {'session': ident, 'frame_id': frame, 'x': x, 'y': y, 'request_id': request}, timeout=25)
        if name == 'connection_status':
            return self._session_result(row, self.worker.call('status', {'session': ident}, timeout=5))
        raise DebugError('UNKNOWN_TOOL')

    def _connect(self, thread, target, mode, request, approve, cancelled):
        service, identity, _ = self._prepared()

        def check_chat(prompt):
            devices = self.dispatch({'name': 'list_devices'}, None)['devices']
            if cancelled.is_set() or self.stopped.is_set():
                raise ApprovalError('REQUEST_CANCELLED', 'Connection cancelled.')
            return verify_instruction(prompt, devices)

        grant = self.approvals.ensure(thread, identity, target, service, {mode},
                                      check_chat if approve is None else approve)
        self.sweep()
        if cancelled.is_set():
            self.approvals.revoke(grant)
            self.sweep()
            raise DebugError('REQUEST_CANCELLED')
        checked_service, checked_identity, config = self._prepared()
        if (checked_service, checked_identity) != (service, identity) or not self.approvals.valid(grant):
            self.approvals.revoke(grant)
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
                self.devices[target, mode]['count'] += 1
                self.connections[ident] = {'thread': thread, 'target': target, 'mode': mode, 'grant': grant, 'closed': False}
                self.requests[key] = ident
        if existing:
            return self._session_result(row, self.worker.call('status', {'session': existing}, timeout=5))
        try:
            value = self.worker.call('connect', {'session': ident, 'target': target, 'mode': mode,
                'expected_signal': config['signal_url'], 'expected_controller': identity,
                'expected_passwordless': config['passwordless_remote_control']}, timeout=40)
            if cancelled.is_set() or self.connections[ident]['closed'] or not self.approvals.valid(grant) or self._prepared()[:2] != (service, identity):
                self.approvals.revoke(grant)
                # A close-before-connect races with browser startup; close is
                # repeated intentionally and the worker retires this token.
                self.worker.call('close', {'session': ident}, timeout=5)
                raise DebugError('CONNECTION_APPROVAL_REQUIRED')
            return value
        except Exception:
            self._close(ident)
            raise

    def close(self):
        self.stopped.set()
        self.approvals.revoke_all()
        self.worker.close()
        self._worker_failed()


class Stdio:
    def __init__(self, engine):
        self.engine, self.client = engine, {}
        self.write_lock = threading.Lock()
        self.cancelled = {}
        self.calls = queue.Queue()
        self.closed = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def send(self, value):
        raw = (json.dumps(value, ensure_ascii=False) + '\n').encode('utf-8')
        with self.write_lock:
            sys.stdout.buffer.write(raw)
            sys.stdout.buffer.flush()

    def supports_form(self):
        capabilities = self.client.get('capabilities')
        methods = capabilities.get('elicitation') if isinstance(capabilities, dict) else None
        return isinstance(methods, dict) and (not methods or isinstance(methods.get('form'), dict))

    def _run(self):
        while not self.closed.is_set():
            try:
                request = self.calls.get(timeout=.2)
            except queue.Empty:
                continue
            ident = request['id']
            try:
                cancellation = self.cancelled[ident]
                value = self.engine.dispatch(request.get('params', {}), None, cancellation)
                if request.get('params', {}).get('name') == 'health' and 'connection_context' in value:
                    value['connection_context']['form_elicitation'] = self.supports_form()
                if request.get('params', {}).get('name') in ('capture_screen', 'capture_ssh_screen'):
                    content = [{'type': 'image', 'data': value['data'], 'mimeType': value['mime_type']}]
                    if request.get('params', {}).get('name') == 'capture_ssh_screen':
                        content.append({'type': 'text', 'text': json.dumps({k:v for k,v in value.items() if k not in ('data', 'mime_type')}, ensure_ascii=False)})
                else:
                    content = [{'type': 'text', 'text': json.dumps(value, ensure_ascii=False)}]
                result = {'content': content}
            except Exception as error:
                code = error_code(error)
                content = [{'type': 'text', 'text': code}]
                if isinstance(error, DebugError) and error.close_reason:
                    content.append({'type': 'text', 'text': json.dumps({'close_reason': error.close_reason})})
                public_url = getattr(error, 'public_url', None)
                if code == 'SSO_LOGIN_REQUIRED' and getattr(error, 'route', None) == 'public' and public_url:
                    # The attempted pair may not have been adopted yet. Give the
                    # user the exact failed public endpoint for manual login.
                    content.append({'type': 'text', 'text': json.dumps({
                        'activation_route': 'public', 'window_opened': False,
                        'manual_login': [sys.executable, '-B', str(Path(__file__).resolve()),
                                         '--home', str(self.engine.home), '--login', '--activation-url', public_url],
                    }, ensure_ascii=False)})
                result = {'isError': True, 'content': content}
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
                        continue  # No client reply can supply user consent.
                    if method == 'notifications/cancelled':
                        target = self.cancelled.get(request.get('params', {}).get('requestId'))
                        if target:
                            target.set()
                        continue
                    if ident is None:
                        continue
                    if method == 'initialize':
                        self.client = request.get('params', {})
                        requested = self.client.get('protocolVersion')
                        protocol = requested if requested in ('2025-06-18', '2025-11-25') else '2025-11-25'
                        value = {'protocolVersion': protocol, 'capabilities': {'tools': {}},
                                 'serverInfo': {'name': 'lhomedesk-debug', 'version': VERSION}}
                    elif method == 'tools/list':
                        value = {'tools': tools()}
                    elif method == 'resources/list':
                        value = {'resources': []}
                    elif method == 'resources/templates/list':
                        value = {'resourceTemplates': []}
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
            for pending in list(self.cancelled.values()):
                pending.set()
            self.engine.close()


def local_check():
    """Check the signed local fallback without opening a device or inferring MCP exposure."""
    from remotedebug.activity import ActivityError, ActivityScanTimeout
    from remotedebug.local_session import verify_host
    result = {'plugin': 'lhomedesk-debug', 'version': VERSION,
              'local_connect_declared': any(item['name'] == 'connect' for item in tools()),
              'chat_mcp_visibility': 'unverified'}
    try:
        verify_host()
    except ActivityScanTimeout:
        result['local_session_check'] = 'NO_ACTIVITY_SOURCE'
        result['activity_check'] = 'scan_budget_exceeded'
    except ActivityError:
        result['local_session_check'] = 'NO_ACTIVITY_SOURCE'
    except Exception as error:
        result['local_session_check'] = error_code(error)
    else:
        result['local_session_check'] = 'verified'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, default=default_home())
    parser.add_argument('--stdio', action='store_true')
    parser.add_argument('--health', action='store_true')
    parser.add_argument('--local-devices', action='store_true', help='List device names and IDs from the signed Codex shell')
    parser.add_argument('--local-check', action='store_true', help='Check only the signed Codex shell and chat activity source')
    parser.add_argument('--login', action='store_true', help='User-initiated visible SSO login; never invoked by MCP')
    parser.add_argument('--activation-url', help='Single-run public HTTPS activation address for manual login')
    parser.add_argument('--lan-url', help='LAN HTTPS activation address for manual login with an explicit pair')
    parser.add_argument('--public-url', help='Public HTTPS activation address for manual login')
    parser.add_argument('--local-session', metavar='DEVICE', help='Chat-authorized SSH for one signed Codex shell session')
    parser.add_argument('--request-id', help='Stable request identity for --local-session')
    parser.add_argument('--upload-file', type=Path, help='Transfer one selected file to the Windows SSH inbox')
    args = parser.parse_args()
    if args.local_check or args.local_devices:
        if ((args.local_check and args.local_devices) or args.stdio or args.health or args.login or args.home != default_home()
                or any(v is not None for v in (args.local_session, args.request_id, args.upload_file,
                                               args.activation_url, args.lan_url, args.public_url))):
            raise DebugError('INVALID_ARGUMENTS')
        from remotedebug.local_session import emit
        if args.local_devices:
            from remotedebug.local_session import run_local
            return run_local(Engine, args.home, None, None, error_code)
        emit(local_check())
        return
    if args.local_session is not None or args.request_id is not None or args.upload_file is not None:
        if (not args.local_session or not re.fullmatch('[A-Za-z0-9_-]{1,128}', args.request_id or '')
                or args.stdio or args.health or args.login or args.home != default_home()
                or any(v is not None for v in (args.activation_url, args.lan_url, args.public_url))):
            raise DebugError('INVALID_ARGUMENTS')
        from remotedebug.local_session import run_local
        return run_local(Engine, args.home, args.local_session, args.request_id, error_code, args.upload_file)
    if args.login:
        if args.stdio or (args.activation_url is not None and (args.lan_url is not None or args.public_url is not None)):
            raise DebugError('INVALID_ARGUMENTS')
        store = PrivateConfig(args.home / 'private-config.dpapi')
        config = store.load()
        if args.lan_url is not None:
            if args.public_url is None:
                raise DebugError('ACTIVATION_PAIR_REQUIRED')
            pair = activation_settings(config, lan_url=args.lan_url, public_url=args.public_url)
            config = {key: item for key, item in config.items() if key != 'activation_url'} | pair
            value = run_login(args.home, public_login_url(config), config)
            store.save(config)
        else:
            endpoint = args.public_url if args.public_url is not None else args.activation_url
            value = run_login(args.home, public_login_url(config, endpoint), config)
        sys.stdout.buffer.write((json.dumps({'authenticated': value['authenticated']}) + '\n').encode('utf-8'))
        return
    engine = Engine(args.home)
    if args.stdio:
        return Stdio(engine).run()
    try:
        result = engine.dispatch({'name': 'health'}, lambda _: False)
        result['chat_binding'] = 'unverified_outside_host'
        result['next_check'] = 'Use health(check_connection_context=true) in the affected chat. If tools are missing, check that thread and server together in the owning client.'
        sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + '\n').encode('utf-8'))
    finally:
        engine.close()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        sys.stderr.write(error_code(error) + '\n')
        raise SystemExit(1)
