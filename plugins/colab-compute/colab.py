"""Authenticated remote MCP transport and conservative runtime cleanup journal."""
import http.client
import json
import os
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib import error, parse, request

import auth
import transfer

ENDPOINT = 'https://colaboratory.googleapis.com/mcp'
OPERATIONS = 'https://colaboratory.googleapis.com/v1beta/operations'
CREATE_METADATA = 'type.googleapis.com/google.colab.v1beta.CreateRuntimeMetadata'
REJECTION_CODES = {9: 'FAILED_PRECONDITION', 8: 'RESOURCE_EXHAUSTED'}
RUNTIME = re.compile(r'runtimes/codex-[a-f0-9]{32}\Z')


class RemoteError(RuntimeError):
    pass


CREATE_REJECTIONS = ('FAILED_PRECONDITION', 'RESOURCE_EXHAUSTED')
EXECUTE_CONTINUATIONS = ('DEADLINE_EXCEEDED', 'UNAVAILABLE')
TOOL_STATUSES = (*CREATE_REJECTIONS, *EXECUTE_CONTINUATIONS, 'NOT_FOUND')


class CreateError(RemoteError):
    """Only expose recognized service statuses, never the raw tool message."""


class ExecutionError(RemoteError):
    """A recognized execute_code tool error, distinct from a kernel exception."""


def error_category(exc):
    if isinstance(exc, (ExecutionError, CreateError)) and str(exc) in TOOL_STATUSES:
        return str(exc)
    if isinstance(exc, RemoteError) and re.fullmatch(r'HTTP_[1-5][0-9]{2}|REMOTE_RPC_ERROR|REMOTE_TOOL_ERROR|RESPONSE_TOO_LARGE|UNRECOGNIZED_RESPONSE', str(exc)):
        return str(exc)
    if isinstance(exc, TimeoutError):
        return 'CLIENT_TIMEOUT'
    if isinstance(exc, OSError):
        return 'TRANSPORT_ERROR'
    return 'UNKNOWN_RESPONSE'


def tool_status(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            # Accept a canonical status prefix, never a mention in free text.
            value = value.partition(':')[0].strip()
    if isinstance(value, dict):
        detail = value.get('error', value)
        if isinstance(detail, dict):
            value = detail.get('status') or detail.get('code')
    return value if value in TOOL_STATUSES else None


class Client:
    def archive_close(self, runtime, *, verify_only):
        """Use Google's runtime REST API within the host's short SessionEnd window."""
        if not RUNTIME.fullmatch(runtime):
            raise ValueError('INVALID_RUNTIME_NAME')
        host = 'colaboratory.googleapis.com'
        path = '/v1beta/' + runtime
        token = auth.access_token(self.account_file)
        # Keep the configured proxy route. On direct connections reuse TLS for GET.
        proxy = request.getproxies().get('https')
        connection = None
        if proxy and not request.proxy_bypass(host):
            opener = request.build_opener(transfer.NoRedirect)
        else:
            connection = http.client.HTTPSConnection(host, timeout=2)

        def query(method, suffix=''):
            req = request.Request('https://' + host + path + suffix, method=method,
                                  headers={'x-goog-user-project': self.project, 'Accept': 'application/json'})
            req.add_unredirected_header('Authorization', 'Bearer ' + token)
            if connection is not None:
                connection.request(method, req.selector, headers=dict(req.header_items()))
                reply = connection.getresponse()
            else:
                try:
                    reply = opener.open(req, timeout=2)
                except error.HTTPError as exc:
                    reply = exc
            with reply:
                data = reply.read(65537)
                if len(data) > 65536:
                    raise RemoteError('RESPONSE_TOO_LARGE')
                return reply.status, json.loads(data, object_pairs_hook=transfer.unique_object)

        try:
            if not verify_only:
                status, body = query('DELETE', '?allowMissing=true')
                if status != 200 or body != {}:
                    return False
            status, body = query('GET')
            details = body.get('error') if isinstance(body, dict) else None
            return (status == 404 and isinstance(details, dict) and details.get('code') == 404
                    and details.get('status') == 'NOT_FOUND' and 'name' not in body)
        finally:
            if connection is not None:
                connection.close()

    def __init__(self, account_file):
        self.account_file = Path(account_file)
        self.project = auth.load(self.account_file)['project']
        self.session = None
        self.counter = 0

    def creation_rejection(self, runtime):
        """Read all pages before trusting a single exact CreateRuntime rejection."""
        params = {'pageSize': 100}
        seen = set()
        match = None
        opener = request.build_opener(transfer.NoRedirect)
        for _ in range(10):
            req = request.Request(OPERATIONS + '?' + parse.urlencode(params),
                                  headers={'x-goog-user-project': self.project, 'Accept': 'application/json'})
            req.add_header('Authorization', 'Bearer ' + auth.access_token(self.account_file))
            try:
                with opener.open(req, timeout=10) as response:
                    if response.status != 200:
                        return None
                    data = response.read(4 * 1024 * 1024 + 1)
            except error.HTTPError as exc:
                raise RemoteError('HTTP_' + str(exc.code)) from None
            if len(data) > 4 * 1024 * 1024:
                return None
            page = json.loads(data, object_pairs_hook=transfer.unique_object)
            if not isinstance(page, dict) or 'error' in page or not isinstance(page.get('operations', []), list):
                return None
            for item in page.get('operations', []):
                if not isinstance(item, dict) or not isinstance(item.get('metadata'), dict):
                    return None
                meta = item['metadata']
                if meta.get('@type') != CREATE_METADATA or meta.get('runtime') != runtime:
                    continue
                failure = item.get('error')
                if (match or not re.fullmatch(r'operations/[A-Za-z0-9_-]+', item.get('name', ''))
                        or item.get('done') is not True or 'response' in item
                        or not isinstance(failure, dict) or type(failure.get('code')) is not int
                        or failure['code'] not in REJECTION_CODES):
                    return None
                match = {'operation': item['name'], 'creation_error': REJECTION_CODES[failure['code']]}
                # Never propagate arbitrary service text, domains or metadata.
                details = failure.get('details')
                if isinstance(details, list) and any(
                        isinstance(detail, dict) and detail.get('@type') == 'type.googleapis.com/google.rpc.ErrorInfo'
                        and detail.get('reason') == 'NO_RUNTIMES' for detail in details):
                    match['creation_reason'] = 'NO_RUNTIMES'
            token = page.get('nextPageToken', '')
            if token == '':
                return match
            if not isinstance(token, str) or token in seen:
                return None
            seen.add(token)
            params['pageToken'] = token
        return None

    def rpc(self, method, params, timeout=30):
        self.counter += 1
        body = json.dumps({'jsonrpc': '2.0', 'id': self.counter, 'method': method, 'params': params}).encode()
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
                   'x-goog-user-project': self.project}
        if self.session:
            headers['Mcp-Session-Id'] = self.session
        req = request.Request(ENDPOINT, body, headers, method='POST')
        req.add_header('Authorization', 'Bearer ' + auth.access_token(self.account_file))
        try:
            with request.urlopen(req, timeout=timeout) as response:
                self.session = response.headers.get('Mcp-Session-Id') or self.session
                data = response.read(4 * 1024 * 1024 + 1)
                media = response.headers.get('Content-Type', '')
        except error.HTTPError as exc:
            raise RemoteError('HTTP_' + str(exc.code)) from None
        if len(data) > 4 * 1024 * 1024:
            raise RemoteError('RESPONSE_TOO_LARGE')
        if 'text/event-stream' in media:
            candidates = [line[5:].strip() for line in data.decode('utf-8').splitlines() if line.startswith('data:')]
            messages = [json.loads(item) for item in candidates if item]
            result = next((item for item in reversed(messages) if item.get('id') == self.counter), None)
        else:
            result = json.loads(data)
        if not result or 'error' in result:
            raise RemoteError('REMOTE_RPC_ERROR')
        return result.get('result', {})

    def open(self):
        self.rpc('initialize', {'protocolVersion': '2025-03-26', 'capabilities': {},
                                'clientInfo': {'name': 'codex-colab-compute', 'version': '0.1.6'}})
        body = json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}).encode()
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
                   'x-goog-user-project': self.project}
        if self.session:
            headers['Mcp-Session-Id'] = self.session
        req = request.Request(ENDPOINT, body, headers, method='POST')
        req.add_header('Authorization', 'Bearer ' + auth.access_token(self.account_file))
        try:
            with request.urlopen(req, timeout=30) as response:
                response.read(4096)
        except error.HTTPError as exc:
            raise RemoteError('HTTP_' + str(exc.code)) from None

    def call(self, name, arguments, timeout=30):
        if not self.counter:
            self.open()
        value = self.rpc('tools/call', {'name': name, 'arguments': arguments}, timeout)
        if value.get('isError'):
            if name in ('create_runtime', 'execute_code', 'get_runtime') and value['isError'] is True:
                parts = [item.get('text') for item in value.get('content', []) if item.get('type') == 'text']
                statuses = {tool_status(part) for part in [value.get('structuredContent'), *parts]}
                statuses.discard(None)
                if len(statuses) == 1:
                    status = statuses.pop()
                    if name == 'execute_code':
                        raise ExecutionError(status)
                    if name == 'get_runtime' and status == 'NOT_FOUND':
                        raise RemoteError('NOT_FOUND')
                    if name == 'create_runtime' and (status in CREATE_REJECTIONS or status == 'DEADLINE_EXCEEDED'):
                        raise CreateError(status)
            raise RemoteError('REMOTE_TOOL_ERROR')
        if 'structuredContent' in value:
            return value['structuredContent']
        for item in value.get('content', []):
            if item.get('type') == 'text':
                try:
                    return json.loads(item['text'])
                except (ValueError, KeyError):
                    pass
        raise RemoteError('UNRECOGNIZED_RESPONSE')


class Journal:
    def __init__(self, home):
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.path = self.home / 'jobs.sqlite3'
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, runtime TEXT UNIQUE, request_id TEXT, state TEXT, updated REAL, outputs TEXT NOT NULL)')

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def create(self, outputs=None):
        job = uuid.uuid4().hex
        runtime = 'runtimes/codex-' + job
        request_id = str(uuid.uuid4())
        with self.db() as db:
            db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?)', (job, runtime, request_id, 'creating', time.time(), json.dumps(outputs or [], ensure_ascii=False)))
        return {'id': job, 'runtime': runtime, 'request_id': request_id, 'state': 'creating'}

    def update(self, job, state):
        with self.db() as db:
            db.execute('UPDATE jobs SET state=?,updated=? WHERE id=?', (state, time.time(), job))

    def output_saved(self, job, item):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT outputs FROM jobs WHERE id=?', (job,)).fetchone()
            if not row:
                raise ValueError('UNKNOWN_JOB')
            outputs = json.loads(row[0])
            outputs.remove(item)
            db.execute('UPDATE jobs SET outputs=?,updated=? WHERE id=?', (json.dumps(outputs, ensure_ascii=False), time.time(), job))

    def creation_rejected(self, job, evidence=None):
        with self.db() as db:
            changed = db.execute("UPDATE jobs SET state='not_created',outputs='[]',updated=? WHERE id=? AND state='creating'", (time.time(), job))
            if changed.rowcount != 1:
                raise ValueError('CREATE_STATE_CHANGED')
            if evidence:
                db.execute('CREATE TABLE IF NOT EXISTS creation_evidence (id TEXT PRIMARY KEY, operation TEXT, status TEXT)')
                db.execute('INSERT INTO creation_evidence VALUES(?,?,?)', (job, evidence['operation'], evidence['creation_error']))

    def rejection_evidence(self, job):
        with self.db() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='creation_evidence'").fetchone():
                return None
            row = db.execute("SELECT operation,status FROM creation_evidence JOIN jobs USING(id) WHERE id=? AND state='not_created'", (job,)).fetchone()
        return {'operation': row[0], 'creation_error': row[1]} if row else None

    def clear_outputs_before_execution(self, job):
        with self.db() as db:
            db.execute("UPDATE jobs SET outputs='[]',updated=? WHERE id=?", (time.time(), job))

    def get(self, job):
        with self.db() as db:
            row = db.execute('SELECT id,runtime,request_id,state,outputs FROM jobs WHERE id=?', (job,)).fetchone()
        if not row:
            raise ValueError('UNKNOWN_JOB')
        record = dict(zip(('id', 'runtime', 'request_id', 'state', 'outputs'), row))
        record['outputs'] = json.loads(record['outputs'])
        return record

    def pending(self):
        with self.db() as db:
            rows = db.execute("SELECT id,runtime,request_id,state FROM jobs WHERE state NOT IN ('closed', 'not_created')").fetchall()
        return [dict(zip(('id', 'runtime', 'request_id', 'state'), row)) for row in rows]


def listed_runtimes(client):
    response = client.call('list_runtimes', {})
    if not isinstance(response, dict) or ('runtimes' not in response and response):
        raise RemoteError('UNRECOGNIZED_RESPONSE')
    items = response.get('runtimes', [])
    if not isinstance(items, list) or any(not isinstance(x, dict) or not x.get('name') for x in items):
        raise RemoteError('UNRECOGNIZED_RESPONSE')
    return [x['name'] for x in items]


def close_owned(client, journal, job, *, archive=False):
    record = journal.get(job)
    if not RUNTIME.fullmatch(record['runtime']) or record['runtime'] != 'runtimes/codex-' + job:
        raise ValueError('INVALID_OWNERSHIP_RECORD')
    if record['state'] == 'not_created':
        return {'id': job, 'state': 'not_created', **(journal.rejection_evidence(job) or {})}
    if record['state'] == 'closed':
        return {'id': job, 'state': record['state']}
    if archive and record['state'] in ('running', 'closing', 'cleanup_pending'):
        # A killed HTTP call may already have removed the instance. An existing
        # closing record permits only a read here, never a second deletion.
        verify_only = record['state'] != 'running'
        if not verify_only:
            journal.update(job, 'closing')
        try:
            if client.archive_close(record['runtime'], verify_only=verify_only):
                journal.update(job, 'closed')
                return {'id': job, 'state': 'closed'}
        except auth.AuthenticationRequired:
            return {'id': job, 'state': 'cleanup_pending', 'authentication_required': True}
        except Exception:
            pass
        return {'id': job, 'state': 'cleanup_pending'}
    if record['state'] in ('closing', 'cleanup_pending'):
        try:
            if record['runtime'] not in listed_runtimes(client):
                journal.update(job, 'closed')
                return {'id': job, 'state': 'closed'}
        except auth.AuthenticationRequired:
            return {'id': job, 'state': 'cleanup_pending', 'authentication_required': True}
        except Exception:
            return {'id': job, 'state': 'cleanup_pending'}
    # A timed-out create may still be pending. A missing runtime does not prove
    # creation has finished; retain the record for reconciliation.
    if record['state'] == 'creating':
        pending = {'id': job, 'state': 'creation_unresolved'}
        try:
            if record['runtime'] not in listed_runtimes(client):
                pending['runtime_observation'] = 'absent_from_list'
                runtime = client.call('get_runtime', {'name': record['runtime']})
                if not isinstance(runtime, dict) or runtime.get('name') != record['runtime']:
                    raise RemoteError('UNRECOGNIZED_RESPONSE')
        except auth.AuthenticationRequired:
            return {**pending, 'authentication_required': True}
        except Exception as exc:
            if isinstance(exc, RemoteError) and str(exc) == 'NOT_FOUND':
                pending['runtime_observation'] = 'not_found_now'
            else:
                pending['lookup_error'] = error_category(exc)
            if 'runtime_observation' in pending:
                try:
                    evidence = client.creation_rejection(record['runtime'])
                    if evidence:
                        journal.creation_rejected(job, evidence)
                        return {'id': job, 'state': 'not_created', **evidence}
                except auth.AuthenticationRequired:
                    pending['authentication_required'] = True
                except Exception as lookup:
                    pending['operation_lookup_error'] = error_category(lookup)
            return pending
    journal.update(job, 'closing')
    try:
        client.call('delete_runtime', {'name': record['runtime'], 'allowMissing': True}, timeout=60)
        if record['runtime'] in listed_runtimes(client):
            journal.update(job, 'cleanup_pending')
            return {'id': job, 'state': 'cleanup_pending'}
        journal.update(job, 'closed')
        return {'id': job, 'state': 'closed'}
    except auth.AuthenticationRequired:
        journal.update(job, 'cleanup_pending')
        return {'id': job, 'state': 'cleanup_pending', 'authentication_required': True}
    except Exception:
        journal.update(job, 'cleanup_pending')
        return {'id': job, 'state': 'cleanup_pending'}


def apply_cleanup(result, cleanup):
    result['cleanup'] = cleanup['state']
    if cleanup.get('operation'):
        result.update(state='creation_failed', creation_error=cleanup['creation_error'], operation=cleanup['operation'])
        if cleanup.get('creation_reason') == 'NO_RUNTIMES':
            result['creation_reason'] = 'NO_RUNTIMES'
    for key in ('runtime_observation', 'lookup_error', 'operation_lookup_error'):
        result.pop(key, None)
        if key in cleanup:
            result[key] = cleanup[key]
    if cleanup.get('authentication_required'):
        result['authentication_required'] = True


def recover_outputs(client, journal, job):
    record = journal.get(job)
    if record['state'] != 'outputs_pending':
        raise ValueError('NO_OUTPUTS_PENDING')
    saved = []
    for item in record['outputs']:
        if Path(item['local']).exists():
            if not transfer.matches_existing(client, record['runtime'], item['remote'], item['local']):
                raise ValueError('OUTPUT_CONFLICT')
            saved.append({'path': str(Path(item['local']).absolute()), 'already_present': True})
        else:
            saved.append(transfer.download(client, record['runtime'], item['remote'], item['local']))
        journal.output_saved(job, item)
    journal.update(job, 'running')
    result = close_owned(client, journal, job)
    return {'id': job, 'files': saved, 'cleanup': result['state']}


def recover_disconnected(client, journal, record, nonce, outputs, result):
    """Only read a per-request marker and declared outputs. Never call execute_code."""
    deadline = time.monotonic() + 300
    result['output_recovery'] = 'marker_timeout'
    while time.monotonic() < deadline:
        try:
            files = transfer.read_manifest(client, record['runtime'], nonce, outputs, deadline)
        except (ValueError, RecursionError):
            result['output_recovery'] = 'invalid_marker'
            return
        except RemoteError as exc:
            if not re.fullmatch(r'HTTP_(?:408|429|5[0-9]{2})', str(exc)):
                raise
            files = None
        except OSError:
            files = None
        if files is not None:
            result['files'] = []
            result['output_recovery'] = 'unverified'
            for item, expected in zip(outputs, files):
                if time.monotonic() >= deadline:
                    break
                try:
                    saved = transfer.download(client, record['runtime'], item['remote'], item['local'],
                                              expected=expected, deadline=deadline)
                except (OSError, ValueError, RemoteError):
                    # One bad file must not discard later valid outputs.
                    continue
                journal.output_saved(record['id'], item)
                result['files'].append(saved)
            if len(result['files']) == len(outputs):
                result['output_recovery'] = 'verified'
            return
        time.sleep(max(0, min(5, deadline - time.monotonic())))


def suitable_specs(available, gpu_gib=0, high_memory=False):
    # Conservative usable-memory estimates, not a promise of a particular allocation.
    if type(gpu_gib) not in (int, float) or not 0 <= gpu_gib < float('inf') or type(high_memory) is not bool:
        raise ValueError('INVALID_RESOURCE_REQUIREMENTS')
    capacity = {'T4': 14, 'L4': 21, 'G4': 22, 'A100': 38, 'H100': 75}
    variant = 'VARIANT_GPU' if gpu_gib else 'VARIANT_CPU'
    shape = 'SHAPE_HIGHMEM' if high_memory else 'SHAPE_STANDARD'
    choices = []
    for item in available.get('runtimeSpecs', []):
        spec = item.get('key', {})
        if item.get('eligible') is not True or spec.get('variant') != variant or spec.get('shape') != shape:
            continue
        if not gpu_gib or capacity.get(spec.get('accelerator'), 0) >= gpu_gib:
            choices.append(spec)
    return sorted(choices, key=lambda row: capacity.get(row.get('accelerator'), 0))


def check_spec(client, spec):
    available = client.call('list_runtime_specs', {})
    valid = any(item.get('eligible') is True and item.get('key') == spec
                for item in available.get('runtimeSpecs', []))
    if not valid:
        raise ValueError('RUNTIME_SPEC_NOT_ELIGIBLE')


def validate_step(code, inputs, outputs, completion_id):
    if not isinstance(code, str) or not code or len(code.encode('utf-8')) > 1024 * 1024:
        raise ValueError('INVALID_CODE')
    if len(inputs) > 16 or len(outputs) > 16:
        raise ValueError('TOO_MANY_FILES')
    for item in inputs:
        transfer.remote_name(item['remote'])
        path = Path(item['local'])
        if not path.is_file() or path.stat().st_size > transfer.MAX_UPLOAD:
            raise ValueError('INPUT_UNAVAILABLE_OR_TOO_LARGE')
    if completion_id is not None:
        transfer.validate_completion(completion_id, inputs, outputs)
    destinations = set()
    for item in outputs:
        transfer.remote_name(item['remote'])
        target = Path(item['local']).absolute()
        if target.exists() or not target.parent.is_dir():
            raise ValueError('OUTPUT_EXISTS_OR_PARENT_MISSING')
        key = os.path.normcase(str(target))
        if key in destinations:
            raise ValueError('DUPLICATE_OUTPUT_PATH')
        destinations.add(key)


def provision(client, journal, record, spec, result):
    arguments = {'runtime': {'runtimeSpec': spec}, 'runtimeId': record['runtime'].split('/')[1],
                 'requestId': record['request_id']}
    try:
        client.call('create_runtime', arguments, timeout=610)
    except CreateError as exc:
        result['creation_error'] = str(exc)
        if str(exc) in CREATE_REJECTIONS:
            try:
                proof = client.creation_rejection(record['runtime'])
            except Exception:
                proof = None
            if proof and proof.get('creation_error') == str(exc):
                result.update(proof)
            else:
                proof = None
            journal.creation_rejected(record['id'], proof)
            result['state'] = 'creation_failed'
            return False
        if str(exc) != 'DEADLINE_EXCEEDED':
            raise
        # Colab documents one identical call as waiting on the same create.
        # A rejection of this continuation cannot rule out the first create.
        client.call('create_runtime', arguments, timeout=610)
        del result['creation_error']
    journal.update(record['id'], 'running')
    return True


def run_cell(client, session, code, result):
    arguments = {'code': code, 'session': session, 'executionId': str(uuid.uuid4())}
    # Only an explicit Colab continuation status permits reattachment.
    # After a successful response, even this same ID would run code again.
    for attempt in range(3):
        try:
            execution = client.call('execute_code', arguments, timeout=610)
            return execution
        except ExecutionError as exc:
            if str(exc) not in EXECUTE_CONTINUATIONS or attempt == 2:
                raise
            if str(exc) == 'UNAVAILABLE':
                time.sleep(2 ** attempt)
            result['execution_reattachments'] = attempt + 1


def execute_once(client, journal, spec, code, inputs=None, outputs=None, completion_id=None):
    """Execute one code block on an exclusively owned runtime, then close it.

    Attempt to download named files, then close even if execution or download fails.
    """
    check_spec(client, spec)
    inputs, outputs = inputs or [], outputs or []
    validate_step(code, inputs, outputs, completion_id)
    record = journal.create(outputs)
    result = {'id': record['id'], 'state': 'unknown', 'cleanup': 'creation_unresolved'}
    execution_started = False
    execution_finished = False
    try:
        if not provision(client, journal, record, spec, result):
            return result
        for item in inputs:
            transfer.upload(client, record['runtime'], item['local'], item['remote'])
        session = record['runtime'] + '/sessions/codex-' + record['id']
        execution_started = True
        execution = run_cell(client, session, code, result)
        execution_finished = True
        result['execution'] = {key: execution[key] for key in ('stdout', 'stderr', 'result', 'executionError', 'outputTruncated') if key in execution}
        result['state'] = 'completed' if 'executionError' not in execution else 'execution_failed'
        if outputs:
            journal.update(record['id'], 'outputs_pending')
            result['files'] = []
            for item in outputs:
                try:
                    result['files'].append(transfer.download(client, record['runtime'], item['remote'], item['local']))
                    journal.output_saved(record['id'], item)
                except Exception:
                    result['output_incomplete'] = True
            journal.update(record['id'], 'running')
    except Exception as exc:
        # Do not replay an unknown execution. The result may have been produced.
        result['state'] = 'outcome_unknown'
        if journal.get(record['id'])['state'] == 'creating':
            key = 'creation_wait_error' if 'creation_error' in result else 'creation_error'
            result[key] = error_category(exc)
        if execution_started and not execution_finished:
            result['execution_error'] = error_category(exc)
        if isinstance(exc, auth.AuthenticationRequired):
            result['authentication_required'] = True
        if journal.get(record['id'])['state'] == 'running' and outputs:
            if not execution_started:
                journal.clear_outputs_before_execution(record['id'])
            else:
                journal.update(record['id'], 'execution_unknown' if not execution_finished else 'outputs_pending')
                if completion_id and not execution_finished and not result.get('authentication_required'):
                    try:
                        recover_disconnected(client, journal, record, completion_id, outputs, result)
                    except auth.AuthenticationRequired:
                        result['authentication_required'] = True
                        result['output_recovery'] = 'unverified'
                    except Exception:
                        result['output_recovery'] = 'unverified'
    finally:
        remaining = journal.get(record['id'])['outputs']
        if remaining and execution_started:
            result['unsaved_outputs'] = remaining
            result['notice'] = '部分结果未保存；实例仍将按要求关闭，远端结果可能丢失。'
        apply_cleanup(result, close_owned(client, journal, record['id']))
    return result

