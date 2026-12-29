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


def fingerprint(spec, items):
    if not isinstance(items, list) or not 1 <= len(items) <= 128:
        raise ValueError('BATCH_SIZE_INVALID')
    raw = json.dumps({'spec': spec, 'items': items}, sort_keys=True, ensure_ascii=False,
                     separators=(',', ':')).encode('utf-8')
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError('BATCH_PAYLOAD_TOO_LARGE')
    return hashlib.sha256(raw).hexdigest().encode('ascii')


def validate(items):
    """Reject the whole plan before allocation, including cross-step output conflicts."""
    destinations, produced, uploaded = set(), set(), set()
    for step in items:
        if not isinstance(step, dict) or set(step) - {'code', 'inputs', 'outputs'}:
            raise ValueError('INVALID_BATCH_ITEM')
        inputs, outputs = step.get('inputs', []), step['outputs']
        if not isinstance(inputs, list) or not isinstance(outputs, list):
            raise ValueError('INVALID_BATCH_FILES')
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


def run(client, journal, payload, result, save):
    spec, items = payload['spec'], payload['items']
    validate(items)
    colab.check_spec(client, spec)
    record = journal.create()
    result.update(id=record['id'], state='running', phase='creating', cleanup='creation_unresolved')
    save()
    if not colab.provision(client, journal, record, spec, result):
        return
    runtime = record['runtime']
    session = runtime + '/sessions/codex-' + record['id']
    result['cleanup'] = 'owned'
    for index, step in enumerate(items):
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
    result['state'] = 'completed'


def worker(home, request_id, lock, *, reconcile=False):
    """An OS lease belongs only to this request; it is released on process exit."""
    folder = home / 'batches' / request_id
    receipt = folder / 'progress.dpapi'
    if reconcile and not receipt.is_file():
        raise ValueError('BATCH_RECEIPT_MISSING')
    with lock(folder=folder):
        journal = colab.Journal(folder)
        data = home / 'requests' / (request_id + '.payload')
        payload = auth.load(data)
        if fingerprint(payload['spec'], payload['items']) != data.with_suffix('.claim').read_bytes():
            raise ValueError('BATCH_REQUEST_MISMATCH')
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
                if result['state'] == 'running':
                    result['state'] = 'completed' if result['completed'] == result['total'] else 'interrupted'
                if result.get('marker'):
                    record = journal.get(result['id'])
                    result['state'] = 'outcome_unknown'
                    if record['state'] == 'running' and checkpoint(
                            client, record['runtime'], payload['items'][result['current']], result, save):
                        result['state'] = 'completed' if result['completed'] == result['total'] else 'interrupted'
            else:
                run(client, journal, payload, result, save)
        except Exception as exc:
            result['state'] = 'outcome_unknown' if result.get('marker') else 'batch_failed'
            result['error'] = colab.error_category(exc)
            if isinstance(exc, auth.AuthenticationRequired):
                result['authentication_required'] = True
        finally:
            if 'id' in result:
                colab.apply_cleanup(result, colab.close_owned(client, journal, result['id']))
            save()
        return {'request_id': request_id, **result}
