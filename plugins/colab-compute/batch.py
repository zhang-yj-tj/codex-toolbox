"""One claimed batch, one exclusive runtime, one independently verified checkpoint per cell."""
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid

import auth
import colab
import transfer
from session_end import end_session, thread_folder


def fingerprint(spec, items):
    if not isinstance(items, list) or not 1 <= len(items) <= 128:
        raise ValueError('BATCH_SIZE_INVALID')
    raw = json.dumps({'spec': spec, 'items': items}, sort_keys=True, ensure_ascii=False,
                     separators=(',', ':')).encode('utf-8')
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError('BATCH_PAYLOAD_TOO_LARGE')
    return hashlib.sha256(raw).hexdigest().encode('ascii')


def task_digest(digest, idle, thread_hash):
    return hashlib.sha256(f'task:{idle}:{thread_hash}:'.encode('ascii') + digest).hexdigest().encode('ascii')


def validate(items, *, saved=0):
    """Reject the whole plan before allocation, including cross-step output conflicts."""
    destinations, produced, uploaded = set(), set(), set()
    for index, step in enumerate(items):
        if not isinstance(step, dict) or set(step) - {'code', 'inputs', 'outputs'}:
            raise ValueError('INVALID_BATCH_ITEM')
        inputs, outputs = step.get('inputs', []), step['outputs']
        if not isinstance(inputs, list) or not isinstance(outputs, list):
            raise ValueError('INVALID_BATCH_FILES')
        if index >= saved:
            colab.validate_step(step['code'], inputs, outputs, '0' * 32)
        for group in (inputs, outputs):
            for item in group:
                if not Path(item['local']).is_absolute():
                    raise ValueError('BATCH_ABSOLUTE_PATH_REQUIRED')
                if transfer.remote_name(item['remote']).startswith('content/codex-done-'):
                    raise ValueError('RESERVED_COMPLETION_PATH')
        uploaded.update(transfer.remote_name(item['remote']) for item in inputs)
        for item in outputs:
            target = os.path.normcase(str(Path(item['local']).resolve()))
            source = transfer.remote_name(item['remote'])
            if target in destinations or source in produced or source in uploaded:
                raise ValueError('BATCH_OUTPUT_CONFLICT')
            destinations.add(target)
            produced.add(source)
        if produced & uploaded:
            raise ValueError('BATCH_OUTPUT_CONFLICT')
        if len(transfer.append_completion(step['code'], '0' * 32, outputs).encode('utf-8')) > 1024 * 1024:
            raise ValueError('CODE_WITH_COMPLETION_TOO_LARGE')


def status(home, request_id):
    folder = home / 'batches' / request_id
    return {'request_id': request_id, **auth.load(folder / 'progress.dpapi')}


def pending(home):
    rows = []
    for receipt in (home / 'batches').glob('*/progress.dpapi'):
        if not re.fullmatch('[a-f0-9]{32}', receipt.parent.name):
            continue
        try:
            info = auth.load(receipt)
            if info.get('cleanup') not in ('closed', 'not_created'):
                rows.append({'request_id': receipt.parent.name, 'state': info['state'],
                             'cleanup': info['cleanup'], 'kind': 'batch'})
        except (OSError, ValueError, RuntimeError):
            rows.append({'request_id': receipt.parent.name, 'state': 'receipt_unavailable', 'kind': 'batch'})
    return rows


def local_matches(path, expected):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != expected['bytes']:
        return False
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() == expected['sha256']


def checkpoint(client, runtime, step, progress, save, *, timeout=300):
    """Read-only remote recovery. A lost result never authorizes a new execution."""
    deadline = time.monotonic() + timeout
    outputs = step['outputs']
    while time.monotonic() < deadline:
        try:
            manifest = transfer.read_manifest(client, runtime, progress['marker'], outputs, deadline)
            if manifest is not None:
                for item, expected in zip(outputs, manifest, strict=True):
                    target = Path(item['local'])
                    if target.exists():
                        if not local_matches(target, expected):
                            raise ValueError('BATCH_OUTPUT_CONFLICT')
                    else:
                        transfer.download(client, runtime, item['remote'], item['local'],
                                          expected=expected, deadline=deadline)
                progress['completed'] += 1
                progress.pop('marker')
                progress['phase'] = 'saved'
                save()
                return True
        except colab.RemoteError as exc:
            if not re.fullmatch(r'HTTP_(?:408|429|5[0-9]{2})', str(exc)):
                raise
        except OSError:
            pass
        time.sleep(max(0, min(5, deadline - time.monotonic())))
    return False


def extend(folder, lock, items, offset, finish):
    """Append only to an idle worker. The offset makes a lost reply safe to query."""
    if type(offset) is not int or offset < 0 or type(finish) is not bool:
        raise ValueError('INVALID_EXTENSION')
    path = folder / 'plan.dpapi'
    with lock(folder=folder / 'control'):
        plan = auth.load(path)
        if items and ended(folder, plan):
            raise ValueError('SESSION_ALREADY_ENDED')
        steps = plan['items']
        if items and offset < len(steps) and steps[offset:offset + len(items)] == items:
            return {'accepted': True, 'total': len(steps), 'closing': plan['finish']}
        if not items and finish and plan['finish']:
            return {'accepted': True, 'total': len(steps), 'closing': True}
        if plan['finish'] or (items and offset != len(steps)) or not (items or finish):
            raise ValueError('TASK_CLOSED_OR_OFFSET_CONFLICT')
        if items:
            progress = auth.load(folder / 'progress.dpapi')
            if progress['state'] != 'waiting' or progress['completed'] != offset:
                raise ValueError('TASK_NOT_READY')
            steps.extend(items)
            fingerprint(plan['spec'], steps)
            validate(steps, saved=offset)
        plan['finish'] = finish
        auth.save(path, plan)
        return {'accepted': True, 'total': len(steps), 'closing': finish}


def ended(folder, plan):
    tag = plan.get('thread_hash')
    return bool(tag and (folder.parents[1] / 'leases' / tag / (folder.name + '.ended')).exists())


def wait_next(folder, lock, disconnected, result, save, *, idle=900):
    deadline = time.monotonic() + idle
    result.update(state='waiting', phase='waiting', idle_seconds=idle)
    save()
    while True:
        with lock(wait=True, folder=folder / 'control'):
            path = folder / 'plan.dpapi'
            plan = auth.load(path)
            if len(plan['items']) > result['completed']:
                result.update(state='running', total=len(plan['items']))
                return plan['items']
            ending = ended(folder, plan)
            if plan['finish'] or ending or disconnected.is_set() or time.monotonic() >= deadline:
                result['end_reason'] = ('session_end' if ending else 'explicit' if plan['finish'] else
                                        'transport_closed' if disconnected.is_set() else 'idle_timeout')
                plan['finish'] = True
                auth.save(path, plan)
                return None
        disconnected.wait(1)


def run(client, journal, payload, result, save, next_items=None):
    spec, items = payload['spec'], payload['items']
    validate(items)
    colab.check_spec(client, spec)
    result.update(state='running', phase='allocating', cleanup='creation_unresolved')
    save()
    record = journal.create()
    result.update(id=record['id'], state='running', phase='creating', cleanup='creation_unresolved')
    save()
    if not colab.provision(client, journal, record, spec, result):
        return
    runtime = record['runtime']
    session = runtime + '/sessions/codex-' + record['id']
    result['cleanup'] = 'owned'
    while True:
        index = result['completed']
        if index == len(items):
            if next_items is None:
                break
            items = next_items()
            if items is None:
                break
        step = items[index]
        result.update(current=index, phase='uploading')
        save()
        for item in step.get('inputs', []):
            transfer.upload(client, runtime, item['local'], item['remote'])
        nonce = uuid.uuid4().hex
        code = transfer.append_completion(step['code'], nonce, step['outputs'])
        # This write precedes the only execution. Recovery may inspect the marker,
        # but absence of a marker can never justify dispatching the code again.
        result.update(phase='executing', marker=nonce)
        save()
        try:
            execution = colab.run_cell(client, session, code, result)
            if 'executionError' in execution:
                result.update(state='execution_failed', phase='failed')
                result.pop('marker')
                return
        except (OSError, colab.RemoteError) as exc:
            result['execution_error'] = colab.error_category(exc)
        if not checkpoint(client, runtime, step, result, save):
            result['state'] = 'outcome_unknown'
            return
        if result.pop('execution_error', None):
            result.setdefault('recovered_items', []).append(index)
    result.update(state='completed', phase='saved')


def worker(home, request_id, lock, *, reconcile=False, disconnected=None, watch=None, closing_thread=None):
    """An OS lease belongs only to this request; it is released on process exit."""
    folder = home / 'batches' / request_id
    receipt = folder / 'progress.dpapi'
    if reconcile and not receipt.is_file():
        raise ValueError('BATCH_RECEIPT_MISSING')
    with lock(folder=folder):
        journal = colab.Journal(folder)
        data = home / 'requests' / (request_id + '.payload')
        payload = auth.load(data)
        digest = fingerprint(payload['spec'], payload['items'])
        if 'idle_seconds' in payload:
            digest = task_digest(digest, payload['idle_seconds'], payload['thread_hash'])
        if digest != data.with_suffix('.claim').read_bytes():
            raise ValueError('BATCH_REQUEST_MISMATCH')
        if closing_thread is not None and (not reconcile or payload.get('thread_hash') != closing_thread):
            raise ValueError('WRONG_SESSION_OWNER')
        task = 'idle_seconds' in payload
        plan_path = folder / 'plan.dpapi'
        if task and reconcile and plan_path.exists():
            payload = auth.load(plan_path)
            if closing_thread is not None and payload.get('thread_hash') != closing_thread:
                raise ValueError('WRONG_SESSION_OWNER')
        if receipt.exists():
            if not reconcile:
                return status(home, request_id)
            result = auth.load(receipt)
            if result['cleanup'] in ('closed', 'not_created'):
                return status(home, request_id)
        elif reconcile or journal.pending():
            raise ValueError('BATCH_REQUEST_UNKNOWN')
        else:
            result = {'state': 'preparing', 'completed': 0, 'total': len(payload['items']), 'cleanup': 'not_created'}
        def save():
            auth.save(receipt, result)
        client = colab.Client(home / 'account.dpapi')
        try:
            if reconcile:
                # No worker owns the lease. Do not submit any code on restart.
                result['total'] = len(payload['items'])
                if result['state'] in ('waiting', 'running', 'preparing'):
                    result['end_reason'] = 'session_end' if task and ended(folder, payload) else 'worker_interrupted'
                    result['state'] = 'completed' if result['completed'] == result['total'] else 'interrupted'
                if result.get('marker'):
                    record = journal.get(result['id'])
                    result['state'] = 'outcome_unknown'
                    if record['state'] == 'running' and checkpoint(
                            client, record['runtime'], payload['items'][result['current']], result, save):
                        result['state'] = 'completed' if result['completed'] == result['total'] else 'interrupted'
            else:
                next_items = None
                if task:
                    if disconnected is None:
                        raise ValueError('TASK_OWNER_REQUIRED')
                    auth.save(plan_path, dict(payload, finish=False))
                    if watch:
                        watch()
                    def next_items():
                        return wait_next(folder, lock, disconnected, result, save, idle=payload['idle_seconds'])
                run(client, journal, payload, result, save, next_items)
        except Exception as exc:
            result['state'] = 'outcome_unknown' if result.get('marker') else 'batch_failed'
            result['error'] = colab.error_category(exc)
            if isinstance(exc, auth.AuthenticationRequired):
                result['authentication_required'] = True
        finally:
            if 'id' not in result and reconcile:
                # A crash can occur between the journal insert and the receipt rename.
                owned = journal.pending()
                if len(owned) == 1:
                    result['id'] = owned[0]['id']
                elif not owned:
                    result['cleanup'] = 'not_created'
            if 'id' in result:
                archive = (task and ended(folder, payload) and not result.get('marker')
                           and result['completed'] == result['total'] and result['state'] == 'completed')
                if archive:
                    result.update(cleanup='closing', end_reason='session_end')
                    save()
                colab.apply_cleanup(result, colab.close_owned(client, journal, result['id'], archive=archive))
            save()
            if task:
                lease = home / 'leases' / payload['thread_hash'] / (request_id + '.active')
                lease.unlink(missing_ok=True)
                lease.with_suffix('.ended').unlink(missing_ok=True)
        return {'request_id': request_id, **result}


def monitor(home, request_id, lock):
    # Wait for this worker's OS lease, including abrupt exit. Never run user code.
    folder = home / 'batches' / request_id
    with lock(wait=True, folder=folder):
        pass
    for attempt in range(7):
        try:
            report = worker(home, request_id, lock, reconcile=True)
            if report['cleanup'] in ('closed', 'not_created') or report.get('authentication_required'):
                return
        except Exception:
            pass
        if attempt < 6:
            time.sleep(10 * (attempt + 1))
