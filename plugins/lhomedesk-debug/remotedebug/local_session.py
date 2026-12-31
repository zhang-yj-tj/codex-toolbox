"""One user-confirmed local SSH channel. No listener, approval file, or reusable ticket."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading

from . import CLOSE_REASONS, SSH_INPUT_LIMIT
from .activity import ActivityReader
from .owned import process_alive

# Allow the same worst-case JSON escaping as the native SSH controller.
LOCAL_LINE_LIMIT = 6 * SSH_INPUT_LIMIT + 1024

HOST_CHECK = r"""
$ErrorActionPreference='Stop'
try {
    $shell=Get-CimInstance Win32_Process -Filter ('ProcessId='+$env:LHD_CALLER)
} catch {
    # CIM access may be restricted by the host. Never infer a parent from an environment variable.
    if ($_.CategoryInfo.Category -eq [System.Management.Automation.ErrorCategory]::PermissionDenied) {exit 5}
    exit 1
}
if ($shell.Name -notin @('pwsh.exe','powershell.exe')) {exit 2}
$hostProc=Get-Process -Id $shell.ParentProcessId
if ($hostProc.Name -ne 'codex' -or $hostProc.Path -ne $env:CODEX_APP_RUNTIME_CLI_PATH -or
    $hostProc.SessionId -ne (Get-Process -Id $PID).SessionId -or $hostProc.StartTime -gt $shell.CreationDate) {exit 3}
$sig=Get-AuthenticodeSignature -LiteralPath $hostProc.Path
if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.GetNameInfo('SimpleName',$false) -ne 'OpenAI OpCo, LLC') {exit 4}
$hostProc.Id
"""


def verify_host():
    # Only the live Codex shell path is supported. Never accept an identity in input.
    thread = os.environ.get('CODEX_THREAD_ID', '')
    if (sys.platform != 'win32' or not re.fullmatch('[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', thread)
            or os.environ.get('CODEX_SESSION_ID') != thread or not os.environ.get('CODEX_TOOL_CALL_ID')):
        raise RuntimeError('NO_THREAD_ID')
    ps = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    env = dict(os.environ, LHD_CALLER=str(os.getppid()), PSModulePath=str(ps.parent / 'Modules'))
    proc = subprocess.run([str(ps), '-NoProfile', '-NonInteractive', '-Command', HOST_CHECK],
                          capture_output=True, timeout=25, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
    if proc.returncode == 5:
        raise RuntimeError('LOCAL_HOST_QUERY_DENIED')
    if proc.returncode or not proc.stdout.strip().isdigit():
        raise RuntimeError('LOCAL_HOST_UNVERIFIED')
    pid = int(proc.stdout)
    if not ActivityReader(None, thread).poll():
        raise RuntimeError('NO_ACTIVITY_SOURCE')
    return thread, pid


def emit(value):
    sys.stdout.buffer.write(json.dumps(value, ensure_ascii=True, separators=(',', ':')).encode() + b'\n')
    sys.stdout.buffer.flush()


def choose_device(devices, selection):
    matches = [d for d in devices if selection in (d.get('name'), d.get('target'))]
    if len(matches) != 1 or not re.fullmatch('[0-9]{9}', matches[0].get('target', '')):
        raise RuntimeError('TARGET_NOT_UNIQUE')
    return matches[0]


def parse_action(raw, session):
    try:
        obj = json.loads(raw.decode('utf-8') if isinstance(raw, bytes) else raw)
    except (ValueError, RecursionError):
        raise ValueError('INVALID_REQUEST_JSON') from None
    if not isinstance(obj, dict) or not isinstance(obj.get('name'), str):
        raise ValueError('INVALID_ARGUMENTS')
    name = obj.pop('name')
    allowed = {'read_ssh': {'offset', 'limit'}, 'send_ssh': {'text', 'request_id'},
               'capture_ssh_screen': set(), 'click_ssh_screen': {'frame_id', 'x', 'y', 'request_id'},
               'connection_status': set(), 'disconnect': set()}
    if name not in allowed or set(obj) - allowed[name]:
        raise ValueError('INVALID_ARGUMENTS')
    return {'name': name, 'arguments': dict(obj, session=session)}


def run_local(engine_type, home, selection, request_id, error_code, upload_file=None):
    thread, host_pid = verify_host()
    if upload_file is not None:
        from .upload import source, transfer
        artifact = source(upload_file)
    engine = engine_type(home)
    def watch_parent():
        while not engine.stopped.wait(1):
            if process_alive(host_pid) is not True:
                engine.close()
                return
    threading.Thread(target=watch_parent, daemon=True).start()
    def call(params):
        if engine.stopped.is_set() or process_alive(host_pid) is not True:
            raise RuntimeError('LOCAL_HOST_GONE')
        return engine.dispatch(params, None, local_thread=thread)
    try:
        call({'name': 'health'})
        devices = call({'name': 'list_devices'})['devices']
        if selection is None:
            fields = ('name', 'target', 'active')
            emit({'devices': [{key: row[key] for key in fields if key in row} for row in devices]})
            return
        device = choose_device(devices, selection)
        while True:
            connected = call({'name': 'connect', 'arguments': {'target': device['target'], 'mode': 'ssh',
                              'request_id': request_id}})
            if connected.get('state') != 'waiting':
                break
            emit({'event': 'connection', **connected})
            engine.stopped.wait(connected['retry_after_ms'] / 1000)
        session = connected['session']
        emit({'event': 'connection', 'state': connected['state']})
        if upload_file is not None:
            transfer_error = None
            try:
                transfer(call, session, artifact, emit)
            except Exception as exc:
                transfer_error = exc
                raise
            finally:
                try:
                    result = call({'name': 'disconnect', 'arguments': {'session': session}})
                except Exception:
                    if transfer_error is None:
                        raise
                    # Cleanup must not mask the initial failure or claim a confirmed close.
                    result = {'state': 'unknown'}
                receipt = {'event': 'disconnect', 'state': result['state']}
                for reason in (getattr(transfer_error, 'close_reason', None), result.get('close_reason')):
                    if isinstance(reason, str) and reason in CLOSE_REASONS:
                        receipt['close_reason'] = reason
                        break
                emit(receipt)
            return
        while True:
            raw = sys.stdin.buffer.readline(LOCAL_LINE_LIMIT + 1)
            if not raw:
                break
            if len(raw) > LOCAL_LINE_LIMIT or not raw.endswith(b'\n'):
                emit({'error': 'REQUEST_TOO_LARGE' if len(raw) > LOCAL_LINE_LIMIT else 'INCOMPLETE_REQUEST',
                      'dispatched': False})
                break
            try:
                params = parse_action(raw, session)
            except ValueError as exc:
                emit({'error': error_code(exc), 'dispatched': False})
                continue
            try:
                result = call(params)
                emit({k: v for k, v in result.items() if k not in ('target', 'session')})
                if params['name'] == 'disconnect' or result.get('state') in ('closed', 'failed'):
                    break
            except Exception as exc:
                failure = {'error': error_code(exc)}
                reason = getattr(exc, 'close_reason', None)
                if isinstance(reason, str) and reason in CLOSE_REASONS:
                    failure['close_reason'] = reason
                emit(failure)
    finally:
        if not engine.stopped.is_set():
            engine.close()
