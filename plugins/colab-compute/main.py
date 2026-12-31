"""Colab compute MCP server and isolated background workers."""
import json
import hashlib
import errno
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid
import threading
import time
from contextlib import contextmanager

import auth
import colab
import batch

ROOT = Path(__file__).resolve().parent
HOME = Path(os.environ.get('COLAB_COMPUTE_HOME') or Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'CodexToolbox' / 'colab-compute')
ID = re.compile(r'[a-f0-9]{32}\Z')
_AUTO = object()
# Only a worker launched by this server and bound to the host thread can be extended.
# A public status receipt is never a lease.
TASKS = {}


@contextmanager
def operation_lock(wait=False, *, folder=None):
    folder = folder or HOME
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / 'operations.lock').open('a+b', buffering=0) as stream:
        while True:
            stream.seek(0)
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                    raise
                if not wait:
                    raise ValueError('BUSY') from None
                time.sleep(1)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def spawn(arguments, *, channel=subprocess.DEVNULL):
    return subprocess.Popen([sys.executable, '-X', 'utf8', '-B', str(ROOT / 'main.py'), *arguments],
                            cwd=str(ROOT), stdin=channel, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def setup(request_id=None, reconnect=False):
    if (HOME / 'account.dpapi').is_file() and not reconnect:
        try:
            colab.Client(HOME / 'account.dpapi').call('list_runtime_specs', {}, timeout=20)
            return {'state': 'ready', 'window_opened': False, 'configured': True}
        except auth.AuthenticationRequired:
            reconnect = True
        except colab.RemoteError as exc:
            if str(exc) == 'HTTP_401':
                reconnect = True
            else:
                return {'state': 'saved_unverified', 'window_opened': False, 'configured': True,
                        'notice': '本机凭据保留；Google 连接暂未验证。'}
        except Exception:
            return {'state': 'saved_unverified', 'window_opened': False, 'configured': True,
                    'notice': '本机凭据保留；Google 连接暂未验证。'}
    import interaction_launcher
    return interaction_launcher.launch(home=HOME, request_id=request_id)


def start_job(request_id, spec, code, inputs=None, outputs=None, recover_on_disconnect=_AUTO):
    if not ID.fullmatch(request_id):
        raise ValueError('request_id must be 32 lowercase hexadecimal characters')
    if not (HOME / 'account.dpapi').is_file():
        return {'state': 'login_required', 'request_id': request_id}
    payload = {'spec': spec, 'code': code, 'inputs': inputs or [], 'outputs': outputs or []}
    if recover_on_disconnect is not _AUTO and not isinstance(recover_on_disconnect, bool):
        raise ValueError('INVALID_RECOVERY_OPTION')
    if recover_on_disconnect is True:
        colab.transfer.validate_completion(request_id, payload['inputs'], payload['outputs'])
        payload['completion_id'] = request_id
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest().encode('ascii')
    # Preserve 0.1.4 claims: never launch an old request with new code.
    if payload['outputs'] and recover_on_disconnect is _AUTO:
        colab.transfer.validate_completion(request_id, payload['inputs'], payload['outputs'])
        payload['completion_id'] = request_id
        payload['code'] = colab.transfer.append_completion(code, request_id, payload['outputs'])
        if len(payload['code'].encode('utf-8')) > 1024 * 1024:
            raise ValueError('CODE_WITH_COMPLETION_TOO_LARGE')
    return claim_job(request_id, payload, fingerprint, 'job-worker')


def claim_job(request_id, payload, fingerprint, worker):
    jobs = HOME / 'requests'
    jobs.mkdir(parents=True, exist_ok=True)
    marker = jobs / (request_id + '.claim')
    try:
        with marker.open('xb') as f:
            f.write(fingerprint)
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError:
        if marker.read_bytes() != fingerprint:
            raise ValueError('REQUEST_ID_CONFLICT')
        return job_status(request_id)
    try:
        auth.save(jobs / (request_id + '.payload'), payload)
        if worker == 'task-worker':
            folder = HOME / 'leases' / payload['thread_hash']
            folder.mkdir(parents=True, exist_ok=True)
            (folder / (request_id + '.active')).touch(exist_ok=False)
            TASKS[request_id] = (payload['thread_hash'], spawn([worker, request_id], channel=subprocess.PIPE))
        else:
            spawn([worker, request_id])
    except Exception:
        return {'state': 'startup_unknown', 'request_id': request_id}
    return {'state': 'started_unverified', 'request_id': request_id}


def job_status(request_id, diagnose_creation=False):
    if not ID.fullmatch(request_id):
        raise ValueError('INVALID_REQUEST_ID')
    jobs = HOME / 'requests'
    result = jobs / (request_id + '.result')
    folder = HOME / 'batches' / request_id
    if (folder / 'progress.dpapi').is_file():
        receipt = batch.status(HOME, request_id)
    elif result.exists():
        folder = HOME
        receipt = {'request_id': request_id, **auth.load(result)}
        if receipt.get('cleanup') == 'creation_unresolved' and ID.fullmatch(receipt.get('id') or ''):
            evidence = colab.Journal(HOME).rejection_evidence(receipt['id'])
            if evidence:
                # Overlay later, verified evidence. Preserve the original encrypted receipt.
                receipt.update(state='creation_failed', cleanup='not_created', **evidence)
    elif (jobs / (request_id + '.claim')).exists():
        return {'state': 'running_or_unknown', 'request_id': request_id}
    else:
        return {'state': 'unknown_request', 'request_id': request_id}
    if (diagnose_creation is True and receipt.get('state') == 'creation_failed'
            and receipt.get('cleanup') == 'not_created' and not receipt.get('creation_reason')
            and ID.fullmatch(receipt.get('id') or '')):
        # Historical receipts are immutable. Overlay only unique evidence for this owned runtime.
        try:
            record = colab.Journal(folder).get(receipt['id'])
            if record['state'] == 'not_created' and record['runtime'] == 'runtimes/codex-' + receipt['id']:
                proof = colab.Client(HOME / 'account.dpapi').creation_rejection(record['runtime'])
                if (proof and proof.get('creation_error') == receipt.get('creation_error')
                        and proof.get('operation') == receipt.get('operation', proof.get('operation'))
                        and proof.get('creation_reason') == 'NO_RUNTIMES'):
                    receipt['creation_reason'] = 'NO_RUNTIMES'
        except Exception as exc:
            receipt['diagnostic_error'] = colab.error_category(exc)
    return receipt


def job_worker(request_id):
    jobs = HOME / 'requests'
    try:
        payload = auth.load(jobs / (request_id + '.payload'))
        with operation_lock(wait=True):
            result = colab.execute_once(colab.Client(HOME / 'account.dpapi'), colab.Journal(HOME), **payload)
    except auth.AuthenticationRequired:
        result = {'state': 'authentication_required_before_start', 'notice': '授权失效，本次任务尚未创建运行时。'}
        try:
            before = hashlib.sha256((HOME / 'account.dpapi').read_bytes()).digest()
            result['login'] = setup(reconnect=True)
            auth.save(jobs / (request_id + '.result'), result)
            deadline = time.monotonic() + 600
            while time.monotonic() < deadline:
                time.sleep(5)
                if hashlib.sha256((HOME / 'account.dpapi').read_bytes()).digest() != before:
                    with operation_lock(wait=True):
                        result = colab.execute_once(colab.Client(HOME / 'account.dpapi'), colab.Journal(HOME), **payload)
                    break
        except Exception:
            result['login'] = {'state': 'interaction_unknown'}
    except Exception:
        result = {'state': 'worker_failed', 'notice': '检查待处理任务；未知操作未重放。'}
    if result.get('authentication_required'):
        try:
            result['login'] = setup(reconnect=True)
        except Exception:
            result['login'] = {'state': 'interaction_unknown'}
    auth.save(jobs / (request_id + '.result'), result)
    # Retry only reconciliation, never the user's code or runtime creation.
    deadline = time.monotonic() + 600
    while result.get('cleanup') in ('cleanup_pending', 'creation_unresolved') and time.monotonic() < deadline:
        time.sleep(10)
        try:
            with operation_lock():
                client, journal = colab.Client(HOME / 'account.dpapi'), colab.Journal(HOME)
                colab.apply_cleanup(result, colab.close_owned(client, journal, result['id']))
                auth.save(jobs / (request_id + '.result'), result)
        except Exception:
            continue


def recover_worker():
    """Reconcile owned leftovers after a prior process or session ended."""
    if not (HOME / 'jobs.sqlite3').exists() or not (HOME / 'account.dpapi').exists():
        return
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        try:
            with operation_lock(wait=True):
                journal = colab.Journal(HOME)
                items = journal.pending()
                if not items:
                    return
                client = colab.Client(HOME / 'account.dpapi')
                retryable = False
                for item in items:
                    try:
                        result = colab.close_owned(client, journal, item['id'])
                        state = result['state']
                        if result.get('authentication_required'):
                            return
                        retryable |= state in ('creation_unresolved', 'cleanup_pending')
                    except auth.AuthenticationRequired:
                        return
                    except Exception:
                        retryable = True
                if not retryable:
                    return
        except Exception:
            return
        time.sleep(10)


def schemas():
    string = {'type': 'string'}
    file_pair = {'type': 'object', 'properties': {'local': string, 'remote': string}, 'required': ['local', 'remote'], 'additionalProperties': False}
    def tool(name, desc, props, required=()):
        return {'name': name, 'description': desc, 'inputSchema': {'type': 'object', 'properties': props, 'required': list(required), 'additionalProperties': False}}
    step = {'type': 'object', 'properties': {'code': string, 'inputs': {'type': 'array', 'items': file_pair},
                                              'outputs': {'type': 'array', 'minItems': 1, 'items': file_pair}},
            'required': ['code', 'outputs'], 'additionalProperties': False}
    return [tool('login', '打开首次配置窗口，用户点击按钮后以默认浏览器进行 Google 官方授权。', {'request_id': string}),
            tool('account_settings', '打开本机账号窗口，由用户选择是否重新授权；不会自动切换 Google 账号。', {'request_id': string}),
            tool('status', '读取本地凭据存在状态及当前插件创建的待处理运行时。', {}),
            tool('runtime_specs', '查询资格并按预计峰值显存、主机内存筛出够用的 CPU 或 GPU 规格。gpu_gib 含安全余量，0 表示 CPU。',
                 {'gpu_gib': {'type': 'number', 'minimum': 0}, 'high_memory': {'type': 'boolean'}}),
            tool('run', '按稳定 request_id 启动独占运行时任务；下载结果后关闭。超时或结果未知不得换 ID 重发。', {'request_id': string, 'spec': {'type': 'object'}, 'code': string, 'inputs': {'type': 'array', 'items': file_pair}, 'outputs': {'type': 'array', 'items': file_pair}, 'recover_on_disconnect': {
                'type': 'boolean', 'description': '有 outputs 时默认在 Python 末尾自动写校验清单。true 使用代码自写清单，false 原样执行并关闭断线回收。'}}, ['request_id', 'spec', 'code']),
            tool('run_batch', '一次申请独占实例，同一会话按序逐项上传、执行并核验本地结果，结束或异常时关闭。未知任务只查原 ID。',
                 {'request_id': string, 'spec': {'type': 'object'}, 'items': {'type': 'array', 'minItems': 1, 'maxItems': 128, 'items': step}},
                 ['request_id', 'spec', 'items']),
            tool('task_start', '同一任务后续还需计算时启动独占会话。指定满足整项需求的规格，空闲默认 900 秒回收，由原生宿主绑定当前对话。每项须有文件输出。',
                 {'request_id': string, 'spec': {'type': 'object'}, 'idle_seconds': {'type': 'integer', 'minimum': 60, 'maximum': 1800},
                  'items': {'type': 'array', 'minItems': 1, 'maxItems': 128, 'items': step}},
                 ['request_id', 'spec', 'items']),
            tool('task_append', '仅本连接在 waiting 时追加，offset 为已完成项数。最后一组用 finish=true，避免继续占用。',
                 {'request_id': string, 'offset': {'type': 'integer', 'minimum': 1}, 'items': {'type': 'array', 'minItems': 1, 'maxItems': 128, 'items': step}, 'finish': {'type': 'boolean'}},
                 ['request_id', 'offset', 'items']),
            tool('task_finish', '本连接停止追加，已接收的步骤核验下载后关闭。用 job_status 确认 cleanup。',
                 {'request_id': string}, ['request_id']),
            tool('batch_reconcile', '仅核对已中断批次的文件与关闭状态；活跃批次拒绝，绝不重新运行代码。', {'request_id': string}, ['request_id']),
            tool('job_status', '查询原任务或批次的进度。diagnose_creation 可只读核对原任务的创建拒绝原因。', {'request_id': string, 'diagnose_creation': {'type': 'boolean'}}, ['request_id']),
            tool('cleanup', '仅核对和关闭本插件拥有的指定实例；未保存结果可能丢失。', {'job': string}, ['job']),
            tool('recover_outputs', '仅在旧任务仍存在且有待保存结果时尝试恢复文件并关闭。', {'job': string}, ['job'])]


def dispatch(name, args, *, host_thread=None):
    if name == 'login': return setup(**args)
    if name == 'account_settings': return setup(reconnect=True, **args)
    if name == 'status': return {'app_configured': (HOME / 'app.dpapi').exists(), 'credentials_saved': (HOME / 'account.dpapi').exists(), 'pending': colab.Journal(HOME).pending() + batch.pending(HOME)}
    if name in ('task_start', 'task_append', 'task_finish'):
        # Native Codex puts the host thread in tools/call params._meta, outside
        # model-controlled arguments. A process environment may be stale or absent.
        if not isinstance(host_thread, str) or not host_thread or 'thread_id' in args:
            return {'state': 'thread_unavailable_or_mismatch', 'accepted': False}
    if name in ('task_append', 'task_finish'):
        ident = args['request_id']
        if not ID.fullmatch(ident) or ident not in TASKS:
            raise ValueError('TASK_NOT_OWNED')
        owner_hash, process = TASKS[ident]
        if owner_hash != batch.thread_folder(HOME, host_thread).name:
            raise ValueError('TASK_NOT_OWNED')
        if process.poll() is not None or process.stdin.closed is True:
            return {'accepted': False, **job_status(ident)}
        folder = HOME / 'batches' / ident
        if name == 'task_finish':
            if not (folder / 'plan.dpapi').exists():
                # No plan yet. Dropping our writer prevents an idle lease after startup.
                process.stdin.close()
                return {'accepted': True, 'closing': True}
            return batch.extend(folder, operation_lock, [], 0, True)
        if not isinstance(args['items'], list) or not args['items']:
            raise ValueError('EMPTY_TASK_EXTENSION')
        return batch.extend(folder, operation_lock, args['items'], args['offset'], args.get('finish', False))
    if name in ('run_batch', 'task_start'):
        ident = args['request_id']
        if not ID.fullmatch(ident):
            raise ValueError('INVALID_REQUEST_ID')
        if not (HOME / 'account.dpapi').is_file():
            return {'state': 'login_required', 'request_id': ident}
        fingerprint = batch.fingerprint(args['spec'], args['items'])
        payload = {'spec': args['spec'], 'items': args['items']}
        if name == 'task_start':
            idle = args.get('idle_seconds', 900)
            if type(idle) is not int or not 60 <= idle <= 1800:
                raise ValueError('INVALID_TASK_IDLE_LIMIT')
            payload['idle_seconds'] = idle
            payload['thread_hash'] = batch.thread_folder(HOME, host_thread).name
            return claim_job(ident, payload, batch.task_digest(fingerprint, idle, payload['thread_hash']), 'task-worker')
        return claim_job(ident, payload, fingerprint, 'batch-worker')
    if name == 'batch_reconcile':
        if not ID.fullmatch(args['request_id']):
            raise ValueError('INVALID_REQUEST_ID')
        return batch.worker(HOME, args['request_id'], operation_lock, reconcile=True)
    if name == 'run': return start_job(**args)
    if name == 'job_status': return job_status(**args)
    client, journal = colab.Client(HOME / 'account.dpapi'), colab.Journal(HOME)
    if name == 'runtime_specs':
        specs = client.call('list_runtime_specs', {})
        return {**specs, 'suitable_specs': colab.suitable_specs(specs, **args)}
    if name in ('cleanup', 'recover_outputs'):
        try:
            with operation_lock():
                result = colab.close_owned(client, journal, **args) if name == 'cleanup' else colab.recover_outputs(client, journal, **args)
        except auth.AuthenticationRequired:
            result = {'id': args.get('job'), 'state': 'outputs_pending', 'authentication_required': True}
        if result.get('authentication_required'):
            result['login'] = setup(reconnect=True)
        return result
    raise ValueError('UNKNOWN_TOOL')


def serve():
    if (HOME / 'jobs.sqlite3').exists() and (HOME / 'account.dpapi').exists():
        try:
            spawn(['recover-worker'])
        except OSError:
            pass
    if (HOME / 'batches').is_dir() and (HOME / 'account.dpapi').is_file():
        try:
            spawn(['batch-recover'])
        except OSError:
            pass
    for line in sys.stdin.buffer:
        ident = None
        try:
            value = json.loads(line.decode('utf-8')); ident = value.get('id'); method = value.get('method')
            if ident is None: continue
            if method == 'initialize': result = {'protocolVersion': '2025-03-26', 'capabilities': {'tools': {}}, 'serverInfo': {'name': 'colab-compute', 'version': '0.1.12'}}
            elif method == 'ping': result = {}
            elif method == 'tools/list': result = {'tools': schemas()}
            elif method == 'tools/call':
                try:
                    params = value.get('params', {})
                    meta = params.get('_meta') or {}
                    result_data = dispatch(params['name'], params.get('arguments', {}), host_thread=meta.get('threadId'))
                    result = {'content': [{'type': 'text', 'text': json.dumps(result_data, ensure_ascii=False)}]}
                except Exception:
                    result = {'isError': True, 'content': [{'type': 'text', 'text': '操作失败。请检查本地状态；不要重放未知操作。'}]}
            else: raise ValueError('UNKNOWN_METHOD')
            response = {'jsonrpc': '2.0', 'id': ident, 'result': result}
        except Exception:
            response = {'jsonrpc': '2.0', 'id': ident, 'error': {'code': -32600, 'message': 'Invalid request'}}
        sys.stdout.buffer.write((json.dumps(response, ensure_ascii=False) + '\n').encode('utf-8')); sys.stdout.buffer.flush()


def session_end(event=None):
    if event is None:
        event = json.loads(sys.stdin.buffer.read(1024 * 1024).decode('utf-8'))
    pending = batch.end_session(HOME, event)
    if not pending:
        return
    owner = batch.thread_folder(HOME, event['session_id']).name
    # The host can terminate the complete MCP job, including its monitor.
    # Keep recovery inside the reviewed hook. Never launch another execution.
    deadline = time.monotonic() + 2.5
    failed = False
    while pending and time.monotonic() < deadline:
        retry = []
        for request_id in pending:
            try:
                result = batch.worker(HOME, request_id, operation_lock,
                                      reconcile=True, closing_thread=owner)
                if result['cleanup'] not in ('closed', 'not_created'):
                    retry.append(request_id)
            except ValueError as exc:
                if str(exc) in ('BUSY', 'BATCH_RECEIPT_MISSING'):
                    retry.append(request_id)
                else:
                    failed = True
            except (OSError, RuntimeError):
                # Durable receipts remain available for startup reconciliation.
                failed = True
        pending = retry
        if pending:
            time.sleep(0.1)
    if pending or failed:
        raise RuntimeError('SESSION_CLEANUP_PENDING')


def mcp():
    try:
        serve()
    finally:
        for _, process in TASKS.values():
            process.stdin.close()


def task_worker(request_id):
    disconnected = threading.Event()
    def listen():
        try:
            os.read(0, 1)
        finally:
            disconnected.set()
    threading.Thread(target=listen, daemon=True).start()
    batch.worker(HOME, request_id, operation_lock, disconnected=disconnected,
                 watch=lambda: spawn(['task-monitor', request_id]))


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == 'job-worker' and ID.fullmatch(sys.argv[2]):
        job_worker(sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] == 'task-worker' and ID.fullmatch(sys.argv[2]):
        task_worker(sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] == 'task-monitor' and ID.fullmatch(sys.argv[2]):
        batch.monitor(HOME, sys.argv[2], operation_lock)
    elif len(sys.argv) == 3 and sys.argv[1] == 'batch-worker' and ID.fullmatch(sys.argv[2]):
        batch.worker(HOME, sys.argv[2], operation_lock)
    elif len(sys.argv) == 2 and sys.argv[1] == 'batch-recover':
        for row in batch.pending(HOME):
            try:
                batch.worker(HOME, row['request_id'], operation_lock, reconcile=True)
            except Exception:
                continue
    elif len(sys.argv) == 2 and sys.argv[1] == 'recover-worker':
        recover_worker()
    elif len(sys.argv) == 3 and sys.argv[1] == 'session-hook':
        import hook_admin
        print(json.dumps(hook_admin.manage(sys.argv[2], HOME, Path.home() / '.codex')))
    elif len(sys.argv) > 1 and sys.argv[1] in ('login', 'setup', 'settings'):
        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument('command')
        parser.add_argument('--request-id')
        parser.add_argument('--home', type=Path)
        parsed = parser.parse_args()
        if parsed.home:
            HOME = parsed.home.absolute()
        reply = setup(parsed.request_id, reconnect=parsed.command == 'settings')
        if parsed.command == 'login' and not parsed.home and not os.environ.get('COLAB_COMPUTE_HOME'):
            # Manager registration may repair a missing copy only after explicit opt-in.
            import hook_admin
            try:
                reply['session_hook'] = hook_admin.manage('sync', HOME, Path.home() / '.codex')
            except (OSError, ValueError, TypeError, AttributeError):
                reply['session_hook'] = {'state': 'check_required'}
        print(json.dumps(reply, ensure_ascii=False))
    else:
        mcp()
