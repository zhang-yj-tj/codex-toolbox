"""Durable, bounded CLI tasks with an explicit shared-file handoff."""
from pathlib import Path
import copy
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import threading
import uuid

from .state import Store, atomic, default_shared, digest, file_digest, lock, plain_path
from .cli import Runner, clean, session_args
from .process_job import process_alive

TERMINAL = {'completed', 'failed', 'stopped_no_progress', 'stopped_quota', 'cancelled', 'timed_out', 'session_disabled', 'stopped_budget'}
ACTIVE = {'queued', 'running'}
BRIDGE_ROOT = Path(__file__).resolve().parents[1]
WORKER_FILES = ('main.py', 'bridge/__init__.py', 'bridge/engine.py', 'bridge/state.py',
                'bridge/cli.py', 'bridge/login.py', 'bridge/process_job.py')
WORKER_QUEUE_SECONDS = 60
WORKER_TOTAL_SECONDS = 680
ROUND_PATHS = {'response_path': 'response.txt', 'artifacts_path': 'artifacts.json', 'capability_requests_path': 'capability-requests.json'}
ROUND_FIELDS = (*ROUND_PATHS, 'error', 'response', 'response_transport_truncated', 'artifacts', 'artifacts_unverified',
                'events', 'stderr_notice', 'failed_command_requests', 'capability_requests', 'capability_status',
                'available_tools', 'usage', 'worker_pid', 'worker_progress', 'started_at', 'heartbeat', 'finished_at', 'cli_progress', 'transport_diagnostics')

TRANSPORT_DIAGNOSTICS = {
    'stdout_bytes', 'stderr_bytes', 'stdout_lines', 'stderr_lines', 'init_events', 'step_update_events',
    'user_input_done_events', 'result_events', 'error_message_done_events', 'agent_response_error_events',
    'other_events', 'elapsed_seconds', 'first_stdout_seconds', 'first_stderr_seconds', 'last_byte_seconds',
    'first_event_seconds', 'accepted_seconds', 'result_seconds', 'exit_code',
}


def transport_diagnostics(value):
    if not isinstance(value, dict):
        return {}
    return {key: number for key, number in value.items()
            if key in TRANSPORT_DIAGNOSTICS and type(number) in (int, float) and -2147483648 <= number <= 2147483648}

MCP_HEADLESS_ERROR = ('MCP_HEADLESS_AUTHORIZATION_UNAVAILABLE: AGY headless mode cannot prompt for MCP permission. '
                      'No exact MCP authorization request is available in this receipt. Inspect existing artifacts; '
                      'do not infer a grant from a tool event name or replay the denied call.')


def mcp_headless_status(stderr, events):
    if not re.search(r'''["']mcp["']\s+permission\s+that\s+headless mode cannot prompt for\b[^\r\n]{0,160}\b(?:auto|soft)[- ]denied\b''', stderr, re.I):
        return None
    observed_tools, failed_tools = {}, {}
    for event in events:
        index, tool = event.get('step_index'), event.get('tool')
        if type(index) is not int:
            continue
        if isinstance(tool, str) and re.fullmatch(r'mcp_[A-Za-z0-9_.-]{1,240}', tool):
            observed_tools[index] = tool
        if event.get('state') == 'ERROR' and index in observed_tools:
            failed_tools[index] = {'step_index': index, 'tool': observed_tools[index]}
    return {'kind': 'mcp', 'headless_prompt_supported': False, 'target_details': 'unavailable_in_receipt',
            'can_grant_exactly': False, 'model_turn_completed': False,
            'observed_failed_tools': list(failed_tools.values())[-16:],
            'next_action': 'inspect_existing_artifacts_no_replay'}


def worker_runtime():
    missing = [name for name in WORKER_FILES if not (BRIDGE_ROOT / name).is_file()]
    return {'available': not missing, 'missing': missing, 'reload_required': bool(missing)}


class Engine:
    def __init__(self, home=None, runner=None):
        self.store = Store(home)
        self.home = self.store.home
        config = self.store.read('config', {})
        self.shared = plain_path(config.get('shared_dir') or default_shared())
        self.runner = runner or Runner(config.get('command'))

    def setup(self, shared_dir=None):
        shared = plain_path(shared_dir or self.shared)
        if shared == Path(shared.anchor) or shared.is_relative_to(self.home) or self.home.is_relative_to(shared):
            raise ValueError('Choose a shared folder separate from private bridge state and filesystem root')
        with lock(self.home):
            config = self.store.read('config', {})
            if config.get('shared_dir') and plain_path(config['shared_dir']) != shared and list((self.home / 'tasks').glob('*.json')):
                raise ValueError('Existing tasks retain their shared folder; finish them before selecting another root')
            shared.mkdir(parents=True, exist_ok=True)
            if not (shared / '.gitignore').exists():
                atomic(shared / '.gitignore', b'*\n')
            config['shared_dir'] = str(shared)
            self.store.save('config', config)
            self.shared = shared
        return {'configured': True, 'shared_dir': str(shared), 'credentials': 'Official agy login; never copied into shared storage'}

    def task(self, task_id):
        return self.store.task(task_id)

    @staticmethod
    def current_round(value):
        return next((row for row in reversed(value['rounds']) if row['turn'] == value['turn']), None)

    @staticmethod
    def active_turn(value, turn):
        return value['turn'] == turn and value['state'] in ACTIVE and Engine.current_round(value) is None

    @staticmethod
    def worker_expired(value):
        if value['state'] not in ACTIVE:
            return False
        age = time.time() - value.get('queued_at', value['created_at'])
        dead = value.get('worker_pid') and process_alive(value['worker_pid']) is False
        return bool(dead or age > (WORKER_QUEUE_SECONDS if value['state'] == 'queued' else WORKER_TOTAL_SECONDS))

    @staticmethod
    def worker_receipt_name(task_id, turn, pid, kind):
        return f'workers/{task_id}-{turn}-{pid}-{kind}'

    def worker_progress(self, value):
        progress = dict(value.get('worker_progress') or {})
        pid = value.get('worker_pid')
        if type(pid) is not int or pid <= 0:
            return progress
        progress.setdefault('phase', 'claimed' if value.get('started_at') else 'spawned')
        receipt = self.worker_receipt_name(value['task_id'], value['turn'], pid, 'startup')
        exit_receipt = self.worker_receipt_name(value['task_id'], value['turn'], pid, 'exit')
        try:
            startup = self.store.read(receipt, {})
            exit_record = self.store.read(exit_receipt, {})
        except (ValueError, OSError):
            return progress
        startup = startup if isinstance(startup, dict) else {}
        exit_record = exit_record if isinstance(exit_record, dict) else {}
        if startup.get('phase') in {'entered', 'waiting_task_lock', 'waiting_state_lock', 'claiming', 'claimed', 'queue_deadline', 'failed'}:
            progress['phase'] = startup['phase']
        if startup.get('failure_stage') in {'entered', 'waiting_task_lock', 'waiting_state_lock', 'claiming', 'claimed'}:
            progress['failure_stage'] = startup['failure_stage']
        if startup.get('failure_code') in {'QUEUE_DEADLINE', 'LOCK_BUSY', 'RECEIPT_IO_ERROR', 'WORKER_ERROR'}:
            progress['failure_code'] = startup['failure_code']
        for key in ('entered_at', 'phase_at', 'os_error'):
            if type(startup.get(key)) in (int, float):
                progress[key] = startup[key]
        if type(exit_record.get('exit_code')) is int:
            progress['exit_code'] = exit_record['exit_code']
        # A successful state claim is stronger evidence than a lagging diagnostic.
        if value.get('started_at') and progress['phase'] not in {'claimed', 'failed'}:
            progress['phase'] = 'claimed'
        return progress

    def restore_round_paths(self, value):
        """Associate only names belonging to this task and their actual turn."""
        folder = Path(value['shared_dir'])
        for field, suffix in ROUND_PATHS.items():
            path = value.get(field)
            if not path:
                continue
            for row in value['rounds']:
                if Path(path) == folder / f"turn-{row['turn']}-{suffix}":
                    row.setdefault(field, path)
                    break
            if Path(path) != folder / f"turn-{value['turn']}-{suffix}":
                value.pop(field)

    def round_record(self, value, automatic=False):
        response = value.get('response', '')
        artifacts = [{'relative': row['relative'], 'sha256': row['sha256']} for row in value.get('artifacts', [])]
        signature = re.sub(r'\s+', ' ', response).strip()
        previous = value['rounds'][-1] if value['rounds'] else None
        same = bool(automatic and previous and previous.get('artifacts') == artifacts and
                    difflib.SequenceMatcher(None, previous.get('normalized_response', ''), signature).ratio() >= .97)
        row = {'turn': value['turn'], 'state': value['state'], 'response': response, 'artifacts': artifacts,
               'automatic_no_progress': same, 'normalized_response': signature,
               'signature': digest({'response': signature, 'artifacts': artifacts})}
        for field in (*ROUND_PATHS, 'error', 'response_transport_truncated', 'artifacts_unverified', 'usage', 'finished_at', 'worker_progress', 'cli_progress', 'transport_diagnostics'):
            if field in value:
                row[field] = value[field]
        return row

    def finalize_locked(self, value, state, *, automatic=False):
        """Called with the task's state lock and the latest active turn."""
        if self.current_round(value) is not None:
            return
        self.restore_round_paths(value)
        value.update(state=state, finished_at=time.time())
        progress = self.worker_progress(value)
        if progress:
            value['worker_progress'] = progress
        if value['turn'] > 0:
            row = self.round_record(value, automatic)
            value['rounds'].append(row)
            if row['automatic_no_progress']:
                value['no_progress'] += 1
            if value['no_progress'] >= 2:
                value['state'] = 'stopped_no_progress'
        self.store.save_task(value)

    def legacy_round(self, value):
        """Project an older terminal receipt with a missing current round."""
        if value['turn'] <= 0 or value['state'] not in TERMINAL | {'needs_capability'} or self.current_round(value) is not None:
            return
        old_response_path = value.get('response_path')
        self.restore_round_paths(value)
        if old_response_path and not value.get('response_path'):
            value.pop('response', None)
        # Old launches cleared artifacts but could leave the prior inventory
        # path and usage behind. Retain only known current-turn artifact entries.
        value.pop('usage', None)
        if value.get('started_at', 0) < value.get('queued_at', 0):
            for field in ('worker_pid', 'started_at', 'heartbeat'):
                value.pop(field, None)
        output = Path(value['shared_dir']) / 'output' / f"turn-{value['turn']}"
        if 'artifacts' in value:
            artifacts = [row for row in value['artifacts'] if row.get('path') and Path(row['path']).is_relative_to(output)]
            if artifacts:
                value['artifacts'] = artifacts
            elif not value.get('artifacts_path'):
                value.pop('artifacts')
        if not value.get('artifacts_path'):
            value['artifacts_unverified'] = True
        value['rounds'].append(self.round_record(value))

    def status(self, task_id):
        value = self.task(task_id)
        if self.worker_expired(value):
            turn = value['turn']
            with lock(self.home, 'state-' + task_id, timeout=2):
                value = self.task(task_id)
                if self.active_turn(value, turn) and self.worker_expired(value):
                    cancelled = value.get('cancel_requested', False)
                    started = value['state'] == 'running'
                    self.restore_round_paths(value)
                    for field in ('usage', 'response', 'artifacts'):
                        value.pop(field, None)
                    progress = self.worker_progress(value)
                    startup_failed = not started and (
                        (progress.get('phase') == 'failed' and progress.get('failure_code') != 'QUEUE_DEADLINE') or
                        (progress.get('phase') == 'spawned' and progress.get('exit_code') == 2))
                    value.update(cancel_requested=True, artifacts_unverified=started,
                                 error='CANCELLED: stopped this bridge task' if cancelled else
                                 'WORKER_START_FAILED: worker could not claim the queued turn' if startup_failed else
                                 'WORKER_DEADLINE: no indefinite pending task')
                    self.finalize_locked(value, 'cancelled' if cancelled else 'failed' if startup_failed else 'timed_out')
        return self.view(value)

    def view(self, value):
        value = copy.deepcopy(value)
        self.legacy_round(value)
        self.restore_round_paths(value)
        result = {k: v for k, v in value.items() if k not in {'request_digest', 'assessment_digest', 'original_request', 'routing', 'launch_receipts', 'last_launch_digest', 'quota', 'pending_launch_digest'}}
        result['text_only'] = value.get('text_only', False)
        result['user_request_path'] = str(Path(value['shared_dir']) / 'user-request.txt')
        result['rounds'] = [{k: v for k, v in row.items() if k not in {'response', 'normalized_response', 'artifacts', 'assessment_digest', 'quota'}} for row in value['rounds']]
        progress = self.worker_progress(value)
        if progress:
            result['worker_progress'] = progress
        for key in ['inputs', 'artifacts']:
            if len(result.get(key, [])) > 50:
                result[key + '_count'] = len(result[key])
                result[key] = result[key][:50]
                result[key + '_truncated'] = True
        if len(result.get('response', '')) > 4000:
            result['response'] = result['response'][:4000]
            result['response_truncated'] = True
        row = self.current_round(value) if value['state'] not in ACTIVE and value['turn'] > 0 else None
        pending=bool(row and not row.get('assessment_digest'))
        halted=value['state'].startswith('stopped_') or value['state'] in {'cancelled','timed_out','failed'}
        result['continuation']={'assessment_required':pending,'assessment_turn':row['turn'] if row else None,
                                'next_action':'task_status' if value['state'] in ACTIVE else ('assess_task' if pending else 'none') if halted else 'assess_task OR start_task/continue_task with inline assessment' if pending else 'start_task/continue_task WITHOUT assessment or observation',
                                'already_assessed':bool(row and not pending)}
        if value.get('launch_preflight') and not halted and value['state'] not in ACTIVE:
            check = ('Reload the verified bridge entry and check health' if value['launch_preflight']['phase'] == 'worker_runtime'
                     else 'Check account_status')
            result['continuation']['next_action'] = check + ', then retry the same request_id and arguments. No new turn was queued.'
        elif halted and result.get('launch_preflight'):
            result['launch_preflight']['retry_same_request'] = False
        if value['state'] == 'needs_capability':
            # Older task receipts contain only the stderr notice and public tool events.
            # Project the diagnosis without changing the receipt or losing its assessment.
            capability = value.get('capability_status') or mcp_headless_status(value.get('stderr_notice', ''), value.get('events', []))
            if capability:
                result['capability_status'] = capability
                result['error'] = MCP_HEADLESS_ERROR
                result['continuation']['next_action'] = capability['next_action']
        result['artifacts_available']=bool(value.get('artifacts'))
        result['verification_incomplete']=bool(value.get('artifacts_unverified') or (value.get('artifacts') and value['state']!='completed'))
        return result

    def create(self, original_request, objective, request_id, session_id, files=None, plugins=None, text_only=False):
        if not original_request.strip() or len(original_request) > 128000 or not objective.strip() or len(objective) > 12000:
            raise ValueError('Supply the user verbatim request and a concise collaboration objective')
        if not request_id or not session_id or len(request_id) > 200 or len(session_id) > 200:
            raise ValueError('Supply stable request_id and current Codex session_id')
        if type(text_only) is not bool:
            raise ValueError('text_only must be a boolean')
        if text_only and files:
            raise ValueError('TEXT_ONLY_CONFLICT: text-only tasks cannot stage input files')
        selection = plugins or []
        if any(not isinstance(p, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+', p) for p in selection):
            raise ValueError('Use installed skill/command names for explicit plugin invocation')
        intent = {'original_request': original_request, 'objective': objective, 'files': files or [], 'session_id': session_id, 'plugins': selection}
        # An omitted or false mode must still match receipts created by older bridges.
        if text_only:
            intent['text_only'] = True
        ident = digest({'session': session_id, 'request': request_id})[:32]
        workflow_key = digest({'session': session_id, 'original_request': original_request})
        with lock(self.home):
            previous = self.store.read('tasks/' + ident)
            if previous:
                if previous['request_digest'] != digest(intent):
                    raise ValueError('REQUEST_CONFLICT: reuse the same logical request with identical content')
                return self.view(previous)
            workflows = self.store.read('workflows', {})
            if workflow_key in workflows:
                previous = self.task(workflows[workflow_key])
                if previous.get('text_only', False) != text_only:
                    raise ValueError('REQUEST_CONFLICT: this workflow already has a different text_only mode; inspect the original task')
                return {**self.view(previous), 'duplicate_workflow': True,
                        'notice': 'Reuse/inspect the original task; changing request_id/objective/context never resets its stop guard'}
            folder = self.shared / ident
            if folder.exists():
                raise ValueError('Shared handoff exists without a receipt; preserve it and inspect, do not overwrite')
            (folder / 'input').mkdir(parents=True)
            (folder / 'output').mkdir()
            count, total, staged = 0, 0, []
            try:
                for source_number, source in enumerate(files or []):
                    source = plain_path(source)
                    if not source.exists() or source.is_relative_to(self.home) or source.is_relative_to(self.shared):
                        raise ValueError('Supply existing user-authorized inputs outside bridge private/shared state')
                    if source == Path(source.anchor) or source == Path.home():
                        raise ValueError('Select specific project/media inputs, not a volume or home directory')
                    def walk():
                        if source.is_file():
                            yield source
                            return
                        for current, dirs, names in os.walk(source, followlinks=False):
                            dirs[:] = [d for d in dirs if d not in {'.git', '.ssh', 'credentials', 'node_modules', '__pycache__'}]
                            for d in dirs:
                                plain_path(Path(current) / d)
                            for name in sorted(names):
                                if name == '.env' or name.startswith('.env.') or Path(name).suffix.lower() in {'.dpapi', '.key', '.pem'}:
                                    continue
                                yield Path(current) / name
                    candidates = walk()
                    for item in candidates:
                        item = plain_path(item)
                        if item.is_dir():
                            continue
                        relative = Path(source.name) if source.is_file() else Path(source.name) / item.relative_to(source)
                        if any(p in {'.git', '.ssh', 'credentials', 'node_modules', '__pycache__'} for p in relative.parts) or item.suffix.lower() in {'.dpapi', '.key', '.pem'} or item.name == '.env' or item.name.startswith('.env.'):
                            raise ValueError('Credential/runtime trees cannot be put in a shared handoff; select the needed source files')
                        count += 1
                        total += item.stat().st_size
                        if count > 10000 or total > 2 * 1024 ** 3 or item.stat().st_size > 1024 ** 3:
                            raise ValueError('Shared input limit: 10,000 files, 1 GiB per file, 2 GiB total')
                        target = folder / 'input' / str(source_number) / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        before = file_digest(item)
                        shutil.copyfile(item, target)
                        if file_digest(target) != before or file_digest(item) != before:
                            raise ValueError('Input changed while staging; no task was sent')
                        staged.append({'path': str(target), 'sha256': before, 'size': target.stat().st_size})
                atomic(folder / 'user-request.txt', original_request.encode())
                handoff = {'original_request': original_request, 'objective': objective, 'inputs': staged, 'requested_skills': selection}
                if text_only:
                    handoff['text_only'] = True
                atomic(folder / 'handoff.json', handoff)
            except Exception:
                # Preserve staged inputs for inspection; do not create an executable task.
                atomic(folder / 'staging-error.json', {'state': 'staging_failed', 'sent': False})
                raise
            value = {'task_id': ident, 'session_id': session_id, 'original_request': original_request, 'objective': objective,
                     'request_digest': digest(intent), 'shared_dir': str(folder), 'inputs': staged, 'plugins': selection, 'text_only': text_only,
                     'state': 'prepared', 'turn': 0,
                     'no_progress': 0, 'rounds': [], 'created_at': time.time(), 'cancel_requested': False}
            self.store.save_task(value)
            workflows[workflow_key] = ident
            self.store.save('workflows', workflows)
            return self.view(value)

    def set_session_enabled(self, session_id, enabled, user_instruction):
        if type(enabled) is not bool or not user_instruction.strip() or not session_id.strip() or len(session_id) > 200:
            raise ValueError('An explicit verbatim user instruction is required to pause/resume this CLI session')
        with lock(self.home):
            modes = self.store.read('sessions', {})
            modes[session_id] = {'enabled': enabled, 'user_instruction': user_instruction, 'updated_at': time.time()}
            self.store.save('sessions', modes)
        return {'session_id': session_id, 'session_enabled': enabled, 'scope': 'This session only; enabled permits calls but never initiates one'}

    def launch(self, task_id, request_id, model=None, context='auto', feedback='', assessment=None, observation='', commands=None, mcp_tools=None, spawn=True):
        if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 200:
            raise ValueError('Use a stable bounded request_id')
        if model and (len(model) > 160 or any(c in model for c in '\r\n\x00')):
            raise ValueError('Use a bounded CLI model name')
        if context not in {'auto', 'reuse', 'new'}:
            raise ValueError('Use context=auto/reuse/new; never resume an unrelated most-recent conversation')
        if len(feedback) > 24000 or any(not isinstance(c, str) or len(c) > 16384 or any(x in c for x in ['\n', '\r', '\x00', '*']) for c in commands or []):
            raise ValueError('Use bounded exact task command grants, never global wildcard rules')
        if any(not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', name) for name in mcp_tools or []):
            raise ValueError('Grant exact MCP server/tool names only')
        with lock(self.home, 'state-' + task_id, timeout=2):
            value = self.task(task_id)
            if value.get('text_only', False) and (commands or mcp_tools):
                raise ValueError('TEXT_ONLY_CONFLICT: text-only tasks cannot grant commands or MCP tools')
            intent = digest({'request_id': request_id, 'model': model, 'context': context, 'feedback': feedback, 'assessment': assessment,
                             'observation': observation, 'commands': commands or [], 'mcp_tools': mcp_tools or []})
            request_key = digest(request_id)
            historical = value.get('launch_receipts', {}).get(request_key)
            if historical is not None or value.get('last_launch_request') == request_id:
                previous_intent = historical['intent'] if historical is not None else value.get('last_launch_digest')
                if previous_intent != intent:
                    raise ValueError('REQUEST_CONFLICT')
                return self.view(value)
            if value['state'] in ACTIVE:
                raise ValueError('TASK_IN_PROGRESS: inspect the existing turn; do not start another')
            if value['state'].startswith('stopped_') or value['state'] in {'cancelled', 'timed_out', 'failed'}:
                raise ValueError('TASK_HALTED: preserve this result; do not reset it through a new conversation')
            if value.get('pending_launch_digest') and value['pending_launch_digest'] != intent:
                raise ValueError('REQUEST_CONFLICT: retry the pending preflight with its original request_id and arguments')
            if assessment:
                self.assess_locked(value, assessment, observation)
            elif value['turn'] > 0:
                row = self.current_round(value)
                if not row or not row.get('assessment_digest'):
                    raise ValueError('ASSESS_RESULT_REQUIRED: inspect output, then EITHER include assessment+observation in start_task/continue_task OR call assess_task first and omit those fields on the next launch')
            if value['no_progress'] >= 2:
                value['state'] = 'stopped_no_progress'
                self.store.save_task(value)
                return self.view(value)
            mode = self.store.read('sessions', {}).get(value['session_id'], {})
            if mode.get('enabled') is False:
                value['state'] = 'session_disabled'
                self.store.save_task(value)
                return self.view(value)
            if value['turn'] >= 8 or time.time() - value['created_at'] > 7200:
                value['state'] = 'stopped_budget'
                self.store.save_task(value)
                return self.view(value)
            if spawn and not worker_runtime()['available']:
                value['pending_launch_digest'] = intent
                value['launch_preflight'] = {'phase': 'worker_runtime', 'error_code': 'BRIDGE_RELOAD_REQUIRED',
                                             'task_started': False, 'queued': False, 'retry_same_request': True,
                                             'checked_at': time.time()}
                self.store.save_task(value)
                return self.view(value)
            authentication = self.runner.auth()
            if authentication.get('signed_in') is None or authentication.get('state_known', True) is False:
                code = 'AUTH_STATUS_TIMEOUT' if authentication.get('error_code') == 'AUTH_STATUS_TIMEOUT' else 'AUTH_STATUS_UNAVAILABLE'
                value['pending_launch_digest'] = intent
                value['launch_preflight'] = {'phase': 'account_status', 'error_code': code, 'task_started': False,
                                             'queued': False, 'retry_same_request': True, 'checked_at': time.time()}
                self.store.save_task(value)
                return self.view(value)
            if not authentication['signed_in']:
                raise ValueError('LOGIN_REQUIRED: open the visual setup window; do not ask for a password in chat')
            value.pop('pending_launch_digest', None)
            value.pop('launch_preflight', None)
            self.restore_round_paths(value)
            for field in ROUND_FIELDS:
                value.pop(field, None)
            # Only remember requests that actually reached the durable queue.
            # Older receipts can establish the latest launch but cannot prove
            # request IDs that were never saved by their bridge version.
            receipts = value.setdefault('launch_receipts', {})
            if value.get('last_launch_request') and value.get('last_launch_digest'):
                receipts.setdefault(digest(value['last_launch_request']),
                                    {'intent': value['last_launch_digest'], 'turn': value['turn']})
            receipts[request_key] = {'intent': intent, 'turn': value['turn'] + 1}
            value.update(turn=value['turn'] + 1, state='queued', feedback=feedback, model=model, context=context,
                         commands=commands or [], mcp_tools=mcp_tools or [], last_launch_request=request_id,
                         last_launch_digest=intent, cancel_requested=False, queued_at=time.time())
            if context == 'new':
                value.pop('conversation_id', None)
            elif context == 'auto' and value.get('conversation_id') and (value['no_progress'] > 0 or value['turn'] > 4):
                value.pop('conversation_id', None)
            self.store.save_task(value)
            turn = value['turn']
        if not spawn:
            return self.view(value)
        entry = BRIDGE_ROOT / 'main.py'
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
        try:
            process = subprocess.Popen([sys.executable, '-B', str(entry), '--home', str(self.home), '--worker', task_id, '--worker-turn', str(turn)],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=flags, start_new_session=os.name != 'nt')
        except (OSError, subprocess.SubprocessError):
            with lock(self.home, 'state-' + task_id, timeout=2):
                value = self.task(task_id)
                if self.active_turn(value, turn):
                    value['error'] = 'WORKER_START_FAILED: worker launch did not complete; no automatic retry'
                    value['worker_progress'] = {'phase': 'spawn_failed'}
                    self.finalize_locked(value, 'failed')
                return self.view(value)

        def reap_worker():
            exit_code = process.wait()
            if type(exit_code) is int:
                try:
                    self.store.save(self.worker_receipt_name(task_id, turn, process.pid, 'exit'), {'exit_code': exit_code})
                except OSError:
                    pass

        threading.Thread(target=reap_worker, daemon=True).start()
        with lock(self.home, 'state-' + task_id, timeout=2):
            value = self.task(task_id)
            if self.active_turn(value, turn) and value.get('worker_pid') is None:
                value['worker_pid'] = process.pid
                self.store.save_task(value)
            return self.view(value)

    def assess_locked(self, value, assessment, observation):
        if assessment not in {'improved', 'unchanged', 'regressed', 'blocked', 'satisfied'} or not observation.strip() or value['state'] in ACTIVE:
            raise ValueError('Assess an actual completed turn with concrete visual/output evidence')
        self.legacy_round(value)
        row = self.current_round(value)
        if row is None or value['turn'] <= 0:
            raise ValueError('Assess an actual completed turn with concrete visual/output evidence')
        signature = digest({'assessment': assessment, 'observation': observation})
        if row.get('assessment_digest'):
            if row['assessment_digest'] == signature:
                return
            if value['state'].startswith('stopped_') or value['state'] in {'cancelled', 'timed_out', 'failed'}:
                raise ValueError('ASSESSMENT_ALREADY_RECORDED: inspect task_status; do not replay or start another turn')
            raise ValueError('ASSESSMENT_ALREADY_RECORDED: call start_task/continue_task WITHOUT assessment or observation; keep the recorded evidence and stop counter')
        row.update(assessment=assessment, observation=observation, assessment_digest=signature)
        if not row.get('automatic_no_progress'):
            value['no_progress'] = value['no_progress'] + 1 if assessment in {'unchanged', 'regressed', 'blocked'} else 0
        if value['no_progress'] >= 2:
            value['state'] = 'stopped_no_progress'

    def assess(self, task_id, assessment, observation):
        with lock(self.home, 'state-' + task_id, timeout=2):
            value = self.task(task_id)
            if value['state'] in ACTIVE:
                raise ValueError('Wait for the real result before assessing it')
            self.assess_locked(value, assessment, observation)
            self.store.save_task(value)
            return self.view(value)

    def cancel(self, task_id):
        with lock(self.home, 'state-' + task_id, timeout=2):
            value = self.task(task_id)
            if value['state'] in {'prepared', 'queued'} or (value['state'] == 'session_disabled' and not value['turn']):
                value.update(cancel_requested=True, error='CANCELLED: stopped this bridge task')
                self.finalize_locked(value, 'cancelled')
            elif value['state'] == 'session_disabled':
                value.update(cancel_requested=True, state='cancelled', error='CANCELLED: stopped this bridge task')
                self.store.save_task(value)
            elif value['state'] == 'running':
                value['cancel_requested'] = True
                self.store.save_task(value)
            return self.view(value)

    def artifacts(self, folder):
        folder = plain_path(folder)
        if not folder.is_dir():
            raise ValueError('Output directory is unavailable')
        rows, total = [], 0
        def scan_error(error):
            raise error
        for directory, dirs, names in os.walk(folder, followlinks=False, onerror=scan_error):
            for name in dirs:
                plain_path(Path(directory) / name)
            for name in sorted(names):
                path = plain_path(Path(directory) / name)
                if not path.is_relative_to(folder):
                    raise ValueError('Output escaped its shared handoff')
                total += path.stat().st_size
                if len(rows) >= 3000 or total > 2 * 1024 ** 3:
                    raise ValueError('Output limit exceeded; inspect shared files, do not recursively ingest more')
                rows.append({'path': str(path), 'relative': path.relative_to(folder).as_posix(), 'size': path.stat().st_size, 'sha256': file_digest(path)})
        return rows

    def run_worker(self, task_id, turn):
        value = self.task(task_id)
        if not self.active_turn(value, turn) or value['state'] != 'queued':
            return self.view(value)
        deadline = value['queued_at'] + WORKER_QUEUE_SECONDS
        receipt = self.worker_receipt_name(task_id, turn, os.getpid(), 'startup')
        progress = {'entered_at': time.time()}

        def checkpoint(phase, error=None):
            if error is not None:
                progress['failure_stage'] = progress['phase']
                busy = isinstance(error, ValueError) and str(error).startswith('BUSY:')
                progress['failure_code'] = ('QUEUE_DEADLINE' if busy and time.time() >= deadline and progress['phase'] != 'claimed' else
                                            'LOCK_BUSY' if busy else 'RECEIPT_IO_ERROR' if isinstance(error, OSError) else 'WORKER_ERROR')
                if type(getattr(error, 'winerror', None)) is int:
                    progress['os_error'] = error.winerror
            progress.update(phase=phase, phase_at=time.time())
            try:
                self.store.save(receipt, progress)
            except OSError:
                # A diagnostic write must not start a duplicate model turn or
                # prevent an otherwise valid claim of the existing queue.
                pass

        checkpoint('entered')
        try:
            return self.run(task_id, turn, worker_deadline=deadline, checkpoint=checkpoint)
        except Exception as error:
            checkpoint('failed', error)
            raise

    def run(self, task_id, expected_turn=None, *, worker_deadline=None, checkpoint=None):
        def lock_timeout():
            return 2 if worker_deadline is None else max(0, worker_deadline - time.time())

        if checkpoint:
            checkpoint('waiting_task_lock')
        with lock(self.home, 'task-' + task_id, timeout=lock_timeout()):
            if checkpoint:
                checkpoint('waiting_state_lock')
            with lock(self.home, 'state-' + task_id, timeout=lock_timeout()):
                value = self.task(task_id)
                turn = value['turn'] if expected_turn is None else expected_turn
                if value['state'] != 'queued' or value['cancel_requested'] or not self.active_turn(value, turn):
                    return self.view(value)
                if checkpoint:
                    if value.get('worker_pid') not in (None, os.getpid()):
                        return self.view(value)
                    value['worker_pid'] = os.getpid()
                    if time.time() >= worker_deadline:
                        checkpoint('queue_deadline')
                        value.update(cancel_requested=True, error='WORKER_DEADLINE: no indefinite pending task')
                        self.finalize_locked(value, 'timed_out')
                        return self.view(value)
                    checkpoint('claiming')
                value.update(state='running', started_at=time.time(), heartbeat=time.time())
                self.store.save_task(value)
                if checkpoint:
                    checkpoint('claimed')
            text_only = value.get('text_only', False)
            folder = output = None
            runner_returned = False
            public_events, result, requested_commands = [], {}, {}
            value['cli_progress'] = {'phase': 'initializing', 'events_received': 0,
                                     'input_accepted': False, 'result_received': False}

            def cancelled():
                latest = self.task(task_id)
                return latest.get('cancel_requested', False) or not self.active_turn(latest, turn)

            def emit(event):
                nonlocal result
                # Metadata only: tools[] intentionally excludes non-tool events.
                # Do not persist streamed text, reasoning or arbitrary names.
                progress = value['cli_progress']
                previous_phase = progress['phase']
                progress['events_received'] += 1
                kind = event.get('event')
                if kind == 'init':
                    progress['phase'] = 'initialized'
                elif kind == 'step_update':
                    step = event.get('step_update', {})
                    if step.get('step_type') == 'user_input' and step.get('state') == 'DONE':
                        progress.update(phase='awaiting_result', input_accepted=True)
                elif kind == 'result':
                    progress.update(phase='result_received', result_received=True)
                if event.get('event') == 'init':
                    value['conversation_id'] = event.get('conversation_id')
                    value['available_tools'] = [name for name in event.get('init', {}).get('tools', []) if isinstance(name, str)][:250]
                elif event.get('event') == 'result':
                    result = event.get('result', {})
                elif event.get('event') == 'step_update':
                    step = event.get('step_update', {})
                    if step.get('step_type') == 'tool':
                        public_events.append({'tool': step.get('tool_name'), 'state': step.get('state'), 'step_index': step.get('step_index')})
                        if step.get('tool_name') == 'run_command':
                            parameters = step.get('tool_info', {}).get('parameters', {})
                            command = parameters.get('CommandLine') or parameters.get('command')
                            if isinstance(command, str) and len(command) <= 16384:
                                safe=clean(command)
                                requested_commands[step.get('step_index')] = {'command':safe,'can_grant_exactly':not text_only and safe==command and not any(x in command for x in ('\n','\r','\x00','*'))}
                            if step.get('state') == 'ERROR' and step.get('step_index') in requested_commands:
                                request=requested_commands[step['step_index']]
                                if request not in value.setdefault('capability_requests',[]) and len(value['capability_requests'])<16:
                                    value['capability_requests'].append(request)
                                    value.setdefault('failed_command_requests', []).append(request['command'])
                if progress['phase'] != previous_phase or time.time() - value['heartbeat'] > 1:
                    value['heartbeat'] = time.time()
                    with lock(self.home, 'state-' + task_id, timeout=2):
                        latest = self.task(task_id)
                        if not self.active_turn(latest, turn):
                            raise ValueError('CANCELLED: turn no longer active')
                        value['cancel_requested'] = latest.get('cancel_requested', False)
                        if latest.get('worker_pid') is not None:
                            value['worker_pid'] = latest['worker_pid']
                        value['events'] = public_events[-200:]
                        self.store.save_task(value)
            try:
                folder = plain_path(value['shared_dir'])
                output = plain_path(folder / 'output' / f'turn-{turn}')
                output.mkdir(parents=True, exist_ok=True)
                settings = folder / f'session-settings-{turn}.json'
                skill_commands = ['/' + name for name in value['plugins']]
                sections = [
                    '用户原文（完整保留）：\n' + value['original_request'],
                    '协作目标：\n' + value['objective'],
                    '本轮反馈：\n' + value.get('feedback', ''),
                    '显式调用的Skill：' + ' '.join(skill_commands)]
                if text_only:
                    # The official session permissions deny execution; they do not hide tools.
                    allow = []
                    deny = ['mcp(*)', 'command(*)', 'read_file(*)', 'write_file(*)', 'read_url(*)', 'execute_url(*)']
                    sections.append('本任务只需要基于消息及已选文字指导完成正文。请直接在最终回应中返回完整文本，不进行文件读写、搜索、命令或外部MCP调用。')
                else:
                    allow = ['read_file(' + folder.as_posix() + ')', 'write_file(' + output.as_posix() + ')']
                    allow += ['command(regex:^' + re.escape(c) + '$)' for c in value['commands']]
                    allow += ['mcp(' + c + ')' for c in value['mcp_tools']]
                    deny = ['write_file(' + (folder / 'input').as_posix() + ')']
                    deny += ['write_file(' + p.as_posix() + ')' for p in (folder / 'output').iterdir() if p != output]
                    sections[2:2] = [
                        '共享输入文件（完整清单见 ' + str(folder / 'handoff.json') + '）：\n' + '\n'.join('@' + row['path'] for row in value['inputs'][:200]),
                        '本轮输出目录：' + str(output)]
                    sections += [
                        '本次已配置的精确命令能力：\n' + '\n'.join(value['commands']),
                        '文件从共享输入读取，交付文件写入本轮输出目录。'
                        '请在最终答复简述结果文件路径、实际检查和仍有的问题。任务要求读取媒体时，请真实读取原文件，不能仅凭文件名推测。']
                atomic(settings, {'permissions': {'allow': allow, 'deny': deny}})
                prompt = ('\n'.join(skill_commands) + '\n\n' if skill_commands else '') + '\n\n'.join(sections)
                atomic(folder / f'turn-{turn}-request.txt', prompt.encode())
                if any(file_digest(row['path']) != row['sha256'] for row in value['inputs']):
                    raise ValueError('SHARED_INPUT_CHANGED: original inputs must be staged as a new human task')
                if cancelled():
                    raise ValueError('CANCELLED: stopped this bridge task')
                wire = self.runner.run(session_args(folder, settings, value.get('model'), value.get('conversation_id')),
                                       cwd=folder, input_text=json.dumps({'event': 'user', 'message': {'content': prompt}}, ensure_ascii=False) + '\n',
                                       timeout=620, idle=120, event=emit, cancelled=cancelled, await_result=True)
                runner_returned = True
                value['transport_diagnostics'] = transport_diagnostics(wire.get('transport_diagnostics'))
                if any(file_digest(row['path']) != row['sha256'] for row in value['inputs']):
                    raise ValueError('SHARED_INPUT_CHANGED: original host files remain untouched; inspect this handoff')
                value['stderr_notice'] = re.sub(r'Alternatively,[^\n]*dangerously[^\n]*', '', wire['stderr'])[:4000]
                status = result.get('status', '')
                error = clean(result.get('error', ''))
                if status != 'SUCCESS' and re.search(r'quota|resource.?exhaust|额度|rate.?limit', status + ' ' + error + ' ' + wire['stderr'], re.I):
                    value.update(state='stopped_quota', error=error)
                elif re.search(r'auto[- ]denied|soft[- ]denied|permission denied|requires approval|headless mode cannot prompt|not allowed', wire['stderr'], re.I) or (
                        text_only and status != 'SUCCESS' and re.search(r'permission denied|not allowed|denied by (?:the )?(?:permission|policy)', error, re.I)):
                    capability = mcp_headless_status(wire['stderr'], public_events)
                    if capability:
                        value.update(state='needs_capability', error=MCP_HEADLESS_ERROR, capability_status=capability)
                    elif text_only:
                        value.update(state='needs_capability', error='TEXT_ONLY_CAPABILITY_DENIED: inspect the recorded turn; grants and blind repeats are unavailable in text-only mode')
                    else:
                        value.update(state='needs_capability', error='TASK_CAPABILITY_DENIED: inspect recorded requests; grant only an exact authorized action if available; no blind repeat')
                elif not result or wire['exit_code'] or status != 'SUCCESS':
                    value.update(state='failed', error=error or 'CLI_TRANSPORT_OR_TASK_FAILED: no valid successful result')
                elif text_only and (not isinstance(result.get('response'), str) or not clean(result['response']).strip()):
                    value.update(state='failed', error='TEXT_RESPONSE_EMPTY: no complete text was returned')
                else:
                    value['state'] = 'completed'
            except Exception as error:
                diagnostics = transport_diagnostics(getattr(error, 'transport_diagnostics', None))
                if diagnostics:
                    value['transport_diagnostics'] = diagnostics
                if isinstance(error, subprocess.TimeoutExpired):
                    message = 'TURN_TIMEOUT: worker response deadline exceeded'
                elif isinstance(error, OSError):
                    message = 'TURN_IO_ERROR: unable to prepare or verify this turn'
                elif isinstance(error, ValueError):
                    message = clean(str(error))
                else:
                    message = 'TURN_INTERNAL_ERROR: failed to complete this turn'
                value.update(state='cancelled' if message.startswith('CANCELLED') else 'timed_out' if 'TIMEOUT' in message else 'failed', error=message[:2000])
                if message.startswith(('CLI_LINE_TOO_LARGE', 'CLI_OUTPUT_LIMIT')):
                    value['response_transport_truncated'] = True
            # Only inspect this turn's actual output. A missing/unsafe directory or
            # an unreadable file cannot establish a complete empty inventory.
            try:
                if output is None:
                    raise ValueError('Output directory is unavailable')
                value['artifacts'] = self.artifacts(output)
            except Exception:
                value['artifacts_unverified'] = True
                if value['state'] not in {'failed', 'timed_out', 'cancelled'}:
                    value.update(state='failed', error='ARTIFACT_INVENTORY_UNAVAILABLE: could not verify this turn output')
            value['events'] = public_events[-200:]
            if isinstance(result, dict):
                value['conversation_id'] = result.get('conversation_id') or value.get('conversation_id')
                if isinstance(result.get('usage'), dict):
                    value['usage'] = {k: v for k, v in result['usage'].items() if type(v) in (int, float)}
                if not value.get('response_transport_truncated') and isinstance(result.get('response'), str):
                    value['response'] = clean(result['response'])
            if runner_returned and 'response' not in value:
                value['response'] = ''

            with lock(self.home, 'state-' + task_id, timeout=2):
                latest = self.task(task_id)
                if not self.active_turn(latest, turn):
                    return self.view(latest)
                if latest.get('worker_pid') is not None:
                    value['worker_pid'] = latest['worker_pid']
                if latest.get('cancel_requested'):
                    value.update(cancel_requested=True, state='cancelled', error='CANCELLED: stopped this bridge task')
                try:
                    if folder is not None:
                        if isinstance(result, dict) and isinstance(result.get('response'), str) and 'response' in value:
                            response_file = plain_path(folder / f'turn-{turn}-response.txt')
                            atomic(response_file, value['response'].encode())
                            value['response_path'] = str(response_file)
                        if 'artifacts' in value:
                            inventory_file = plain_path(folder / f'turn-{turn}-artifacts.json')
                            atomic(inventory_file, value['artifacts'])
                            value['artifacts_path'] = str(inventory_file)
                        if value.get('capability_requests'):
                            request_file = plain_path(folder / f'turn-{turn}-capability-requests.json')
                            atomic(request_file, value['capability_requests'])
                            value['capability_requests_path'] = str(request_file)
                except Exception:
                    if 'artifacts_path' not in value:
                        value['artifacts_unverified'] = True
                    if value['state'] not in {'timed_out', 'cancelled', 'failed'}:
                        value.update(state='failed', error='TURN_RECEIPT_WRITE_FAILED: this turn could not be fully recorded')
                self.finalize_locked(value, value['state'], automatic=runner_returned and value['state'] in {'completed', 'needs_capability'})
                return self.view(value)

    def plugin_operation(self, action, target=None, request_id=None):
        if action == 'list':
            return self.runner.data(['plugin', 'list', '--json'])
        if action not in {'install', 'uninstall', 'enable', 'disable'} or not target or target.startswith('-') or any(c in target for c in '\x00\r\n'):
            raise ValueError('Supply an explicit native plugin action and target')
        if not request_id:
            raise ValueError('Use a stable request_id for plugin changes')
        name = 'plugin-actions/' + digest(request_id)
        intent = digest({'action': action, 'target': target})
        with lock(self.home, 'plugins'):
            previous = self.store.read(name)
            if previous:
                if previous['intent'] != intent:
                    raise ValueError('REQUEST_CONFLICT')
                previous['current_plugins'] = self.runner.data(['plugin', 'list', '--json'])
                self.plugin_readback(previous)
                self.store.save(name, previous)
                return previous
            before = self.runner.data(['plugin', 'list', '--json'])
            receipt = {'intent': intent, 'state': 'executing', 'action': action, 'target': target, 'before': before}
            local_manifest = Path(target) / 'plugin.json'
            if action == 'install' and local_manifest.is_file():
                manifest = json.loads(local_manifest.read_text(encoding='utf-8'))
                receipt['expected_name'] = manifest.get('name')
                receipt['expected_version'] = manifest.get('version')
            elif re.fullmatch('[A-Za-z0-9_.-]+(?:@[A-Za-z0-9_.-]+)?', target):
                receipt['expected_name'] = target.split('@')[0]
            self.store.save(name, receipt)
            try:
                result = self.runner.run(['plugin', action, target], timeout=120, idle=90)
                receipt['exit_code'] = result['exit_code']
                receipt['notice'] = clean(result['stdout'] + result['stderr'])[:3000]
                receipt['state'] = 'command_succeeded_readback_required' if result['exit_code'] == 0 else 'failed'
            except ValueError as error:
                receipt.update(state='unknown', error=clean(str(error)))
            receipt['current_plugins'] = self.runner.data(['plugin', 'list', '--json'])
            self.plugin_readback(receipt)
            self.store.save(name, receipt)
            return receipt

    @staticmethod
    def plugin_readback(receipt):
        def records(value):
            rows = value if isinstance(value, list) else value.get('plugins', []) if isinstance(value, dict) else []
            return {r.get('name', r.get('id')): r for r in rows if isinstance(r, dict)}
        after = records(receipt.get('current_plugins', []))
        name = receipt.get('expected_name')
        if not name:
            added = set(after) - set(records(receipt.get('before', [])))
            if len(added) == 1:
                name = next(iter(added))
                receipt['expected_name'] = name
        if not name:
            return
        action = receipt['action']
        item = after.get(name)
        verified = action == 'uninstall' and item is None
        if action == 'install':
            verified = item is not None and (not receipt.get('expected_version') or item.get('version') == receipt['expected_version'])
        if action in {'enable', 'disable'}:
            verified = item is not None and item.get('enabled') is (action == 'enable')
        if verified:
            receipt['state'] = 'completed'
            receipt['verified_by'] = 'official plugin list --json readback'
