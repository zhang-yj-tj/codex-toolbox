"""Durable, bounded CLI tasks with an explicit shared-file handoff."""
from pathlib import Path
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
from .cli import Runner, clean, quota_policy, session_args
from .process_job import process_alive

TERMINAL = {'completed', 'failed', 'stopped_no_progress', 'stopped_quota', 'cancelled', 'timed_out', 'session_disabled', 'stopped_budget'}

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

    def status(self, task_id):
        value = self.task(task_id)
        age = time.time() - value.get('queued_at', value['created_at'])
        dead = value.get('worker_pid') and process_alive(value['worker_pid']) is False
        if value['state'] in {'queued', 'running'} and (dead or age > (60 if value['state'] == 'queued' else 680)):
            with lock(self.home, 'state-' + task_id, timeout=2):
                value = self.task(task_id)
                value.update(state='timed_out', cancel_requested=True, error='WORKER_DEADLINE: no indefinite pending task')
                self.store.save_task(value)
        return self.view(value)

    def view(self, value):
        result = {k: v for k, v in value.items() if k not in {'request_digest', 'assessment_digest', 'original_request', 'routing'}}
        result['text_only'] = value.get('text_only', False)
        result['user_request_path'] = str(Path(value['shared_dir']) / 'user-request.txt')
        result['rounds'] = [{k: v for k, v in row.items() if k not in {'response', 'normalized_response', 'artifacts', 'assessment_digest'}} for row in value['rounds']]
        for key in ['inputs', 'artifacts']:
            if len(result.get(key, [])) > 50:
                result[key + '_count'] = len(result[key])
                result[key] = result[key][:50]
                result[key + '_truncated'] = True
        if len(result.get('response', '')) > 4000:
            result['response'] = result['response'][:4000]
            result['response_truncated'] = True
        pending=bool(value['rounds'] and not value['rounds'][-1].get('assessment_digest'))
        halted=value['state'].startswith('stopped_') or value['state'] in {'cancelled','timed_out','failed'}
        result['continuation']={'assessment_required':pending,'next_action':'task_status' if value['state'] in {'queued','running'} else 'none' if halted else 'assess_task OR start_task/continue_task with inline assessment' if pending else 'start_task/continue_task WITHOUT assessment or observation',
                                'already_assessed':bool(value['rounds'] and not pending)}
        if value['state'] == 'needs_capability':
            # Older task receipts contain only the stderr notice and public tool events.
            # Project the diagnosis without changing the receipt or losing its assessment.
            capability = value.get('capability_status') or mcp_headless_status(value.get('stderr_notice', ''), value.get('events', []))
            if capability:
                result['capability_status'] = capability
                result['error'] = MCP_HEADLESS_ERROR
                result['continuation']['next_action'] = capability['next_action']
        result['artifacts_available']=bool(value.get('artifacts'))
        result['verification_incomplete']=bool(value.get('artifacts') and value['state']!='completed')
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
            if value.get('last_launch_request') == request_id:
                if value.get('last_launch_digest') != intent:
                    raise ValueError('REQUEST_CONFLICT')
                return self.view(value)
            if value['state'] in {'queued', 'running'}:
                raise ValueError('TASK_IN_PROGRESS: inspect the existing turn; do not start another')
            if value['state'].startswith('stopped_') or value['state'] in {'cancelled', 'timed_out', 'failed'}:
                raise ValueError('TASK_HALTED: preserve this result; do not reset it through a new conversation')
            if assessment:
                self.assess_locked(value, assessment, observation)
            elif value['rounds'] and not value['rounds'][-1].get('assessment_digest'):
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
            authentication = self.runner.auth()
            if authentication.get('signed_in') is None or authentication.get('state_known', True) is False:
                raise ValueError('AUTH_STATUS_UNAVAILABLE: preserve the current login; no task was started')
            if not authentication['signed_in']:
                raise ValueError('LOGIN_REQUIRED: open the visual setup window; do not ask for a password in chat')
            quota = quota_policy(self.runner.quota(), model)
            value['quota'] = quota
            if quota['exhausted']:
                value['state'] = 'stopped_quota'
                self.store.save_task(value)
                return self.view(value)
            value.update(turn=value['turn'] + 1, state='queued', feedback=feedback, model=model, context=context,
                         commands=commands or [], mcp_tools=mcp_tools or [], last_launch_request=request_id,
                         last_launch_digest=intent, cancel_requested=False, queued_at=time.time())
            for field in ['error', 'response', 'response_transport_truncated', 'artifacts', 'events', 'stderr_notice', 'failed_command_requests','capability_requests','capability_requests_path', 'capability_status']:
                value.pop(field, None)
            if context == 'new':
                value.pop('conversation_id', None)
            elif context == 'auto' and value.get('conversation_id') and (value['no_progress'] > 0 or value['turn'] > 4):
                value.pop('conversation_id', None)
            self.store.save_task(value)
            if spawn:
                entry = Path(__file__).resolve().parents[1] / 'main.py'
                flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
                process = subprocess.Popen([sys.executable, '-B', str(entry), '--home', str(self.home), '--worker', task_id],
                                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                           creationflags=flags, start_new_session=os.name != 'nt')
                threading.Thread(target=process.wait, daemon=True).start()
                value['worker_pid'] = process.pid
                self.store.save_task(value)
            return self.view(value)

    def assess_locked(self, value, assessment, observation):
        if assessment not in {'improved', 'unchanged', 'regressed', 'blocked', 'satisfied'} or not observation.strip() or not value['rounds']:
            raise ValueError('Assess an actual completed turn with concrete visual/output evidence')
        row = value['rounds'][-1]
        signature = digest({'assessment': assessment, 'observation': observation})
        if row.get('assessment_digest'):
            if row['assessment_digest'] == signature:
                return
            raise ValueError('ASSESSMENT_ALREADY_RECORDED: call start_task/continue_task WITHOUT assessment or observation; keep the recorded evidence and stop counter')
        row.update(assessment=assessment, observation=observation, assessment_digest=signature)
        if not row.get('automatic_no_progress'):
            value['no_progress'] = value['no_progress'] + 1 if assessment in {'unchanged', 'regressed', 'blocked'} else 0
        if value['no_progress'] >= 2:
            value['state'] = 'stopped_no_progress'

    def assess(self, task_id, assessment, observation):
        with lock(self.home, 'state-' + task_id, timeout=2):
            value = self.task(task_id)
            if value['state'] in {'running', 'queued'}:
                raise ValueError('Wait for the real result before assessing it')
            self.assess_locked(value, assessment, observation)
            self.store.save_task(value)
            return self.view(value)

    def cancel(self, task_id):
        with lock(self.home, 'state-' + task_id, timeout=2):
            value = self.task(task_id)
            value['cancel_requested'] = True
            if value['state'] != 'running':
                value['state'] = 'cancelled'
            self.store.save_task(value)
            return self.view(value)

    def artifacts(self, folder):
        folder = plain_path(folder)
        rows, total = [], 0
        for directory, dirs, names in os.walk(folder, followlinks=False):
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

    def run(self, task_id):
        with lock(self.home, 'task-' + task_id):
            with lock(self.home, 'state-' + task_id, timeout=2):
                value = self.task(task_id)
                if value['state'] != 'queued' or value['cancel_requested']:
                    return self.view(value)
                value.update(state='running', started_at=time.time(), heartbeat=time.time())
                self.store.save_task(value)
            folder = plain_path(value['shared_dir'])
            output = folder / 'output' / ('turn-' + str(value['turn']))
            output.mkdir(parents=True, exist_ok=True)
            settings = folder / ('session-settings-' + str(value['turn']) + '.json')
            text_only = value.get('text_only', False)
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
            atomic(folder / ('turn-' + str(value['turn']) + '-request.txt'), prompt.encode())
            public_events, result, requested_commands = [], {}, {}
            def emit(event):
                nonlocal result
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
                if time.time() - value['heartbeat'] > 1:
                    value['heartbeat'] = time.time()
                    # Preserve concurrent cancellation; never overwrite it with an older worker copy.
                    with lock(self.home, 'state-' + task_id, timeout=2):
                        value['cancel_requested'] = self.task(task_id).get('cancel_requested', False)
                        self.store.save_task(value)
            try:
                if any(file_digest(row['path']) != row['sha256'] for row in value['inputs']):
                    raise ValueError('SHARED_INPUT_CHANGED: original inputs must be staged as a new human task')
                wire = self.runner.run(session_args(folder, settings, value.get('model'), value.get('conversation_id')),
                                       cwd=folder, input_text=json.dumps({'event': 'user', 'message': {'content': prompt}}, ensure_ascii=False) + '\n',
                                       timeout=620, idle=120, event=emit,
                                       cancelled=lambda: self.task(task_id).get('cancel_requested', False))
                value['artifacts'] = self.artifacts(output)
                if any(file_digest(row['path']) != row['sha256'] for row in value['inputs']):
                    raise ValueError('SHARED_INPUT_CHANGED: original host files remain untouched; inspect this handoff')
                value['events'] = public_events[-200:]
                value['response'] = clean(result.get('response', ''))
                response_file = folder / ('turn-' + str(value['turn']) + '-response.txt')
                atomic(response_file, value['response'].encode())
                value['response_path'] = str(response_file)
                inventory_file = folder / ('turn-' + str(value['turn']) + '-artifacts.json')
                atomic(inventory_file, value['artifacts'])
                value['artifacts_path'] = str(inventory_file)
                if value.get('capability_requests'):
                    request_file=folder/('turn-'+str(value['turn'])+'-capability-requests.json')
                    atomic(request_file,value['capability_requests']);value['capability_requests_path']=str(request_file)
                value['conversation_id'] = result.get('conversation_id') or value.get('conversation_id')
                value['stderr_notice'] = re.sub(r'Alternatively,[^\n]*dangerously[^\n]*', '', wire['stderr'])[:4000]
                value['usage'] = {k: v for k, v in result.get('usage', {}).items() if type(v) in (int, float)}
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
                elif text_only and not value['response'].strip():
                    value.update(state='failed', error='TEXT_RESPONSE_EMPTY: no complete text was returned')
                else:
                    value['state'] = 'completed'
                current = {'turn': value['turn'], 'state': value['state'], 'response': value['response'],
                           'artifacts': [{'relative': p['relative'], 'sha256': p['sha256']} for p in value['artifacts']]}
                signature = re.sub(r'\s+', ' ', value['response']).strip()
                previous = value['rounds'][-1] if value['rounds'] else None
                same_text = bool(previous) and difflib.SequenceMatcher(None, previous.get('normalized_response', ''), signature).ratio() >= .97
                same_files = bool(previous) and previous.get('artifacts') == current['artifacts']
                current['automatic_no_progress'] = bool(previous and same_text and same_files)
                current['normalized_response'] = signature
                if current['automatic_no_progress']:
                    value['no_progress'] += 1
                current['signature'] = digest({'response': signature, 'artifacts': current['artifacts']})
                value['rounds'].append(current)
                if value['no_progress'] >= 2:
                    value['state'] = 'stopped_no_progress'
            except (ValueError, OSError, subprocess.TimeoutExpired) as error:
                message = clean(str(error))
                value.update(state='cancelled' if message.startswith('CANCELLED') else 'timed_out' if 'TIMEOUT' in message else 'failed', error=message[:2000])
                if message.startswith(('CLI_LINE_TOO_LARGE', 'CLI_OUTPUT_LIMIT')):
                    value['response_transport_truncated'] = True
                    # A transport cap means this turn has no verified response file.
                    value.pop('response_path', None)
                value['events'] = public_events[-200:]
                try:
                    value['artifacts'] = self.artifacts(output)
                except ValueError:
                    value['artifacts'] = []
            finally:
                with lock(self.home, 'state-' + task_id, timeout=2):
                    if self.task(task_id).get('cancel_requested'):
                        value.update(cancel_requested=True, state='cancelled')
                    value['finished_at'] = time.time()
                    self.store.save_task(value)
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
