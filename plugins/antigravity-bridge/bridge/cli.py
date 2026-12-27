"""Bounded official CLI transport; captures public events and never reasoning."""
from pathlib import Path
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import threading
import time
from .process_job import ProcessJob


def clean(text):
    text = re.sub(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', '[ACCOUNT]', str(text))
    text = re.sub(r'(?i)(?:Bearer\s+\S+|(?:access_token|id_token|refresh_token|code|state)=[^\s&]+)', '[REDACTED]', text)
    text = re.sub(r'(?im)^.*(?:authorization|cookie|password|secret|refresh_token)\s*[:=].*$', '[REDACTED]', text)
    return text


def stop_process(process, own_tree=True):
    if process.poll() is None:
        if not own_tree:
            process.kill()
        elif os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True, timeout=10,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def cli_environment():
    return {key: value for key, value in os.environ.items() if key.upper() in {
        'PATH', 'PATHEXT', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'USERPROFILE', 'HOMEDRIVE', 'HOMEPATH',
        'HOME', 'APPDATA', 'LOCALAPPDATA', 'TEMP', 'TMP', 'LANG', 'LC_ALL', 'TERM', 'COLORTERM',
        'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'NODE_EXTRA_CA_CERTS'}}


class Runner:
    def __init__(self, command=None):
        self.command = command or ([shutil.which('agy')] if shutil.which('agy') else [])

    def run(self, args, cwd=None, input_text=None, timeout=30, idle=30, event=None, cancelled=None, own_tree=True,
            await_result=False):
        if not self.command:
            raise ValueError('AGY_NOT_FOUND: install the official Antigravity CLI, then reopen setup')

        def option_value(name):
            value = None
            for index, arg in enumerate(args):
                if arg == name:
                    value = args[index + 1] if index + 1 < len(args) else None
                elif arg.startswith(name + '='):
                    value = arg[len(name) + 1:]
            return value

        await_result = await_result and all(option_value(name) == 'stream-json' for name in ('--input-format', '--output-format'))
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
        process = subprocess.Popen([*self.command, *args], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, creationflags=flags, start_new_session=os.name != 'nt',
                                   env=cli_environment())
        job = ProcessJob(process) if own_tree else None
        messages = queue.Queue(maxsize=512)
        stopping = threading.Event()

        def publish(source, chunk):
            while not stopping.is_set():
                try:
                    messages.put((source, chunk), timeout=.2)
                    return True
                except queue.Full:
                    continue
            return False

        def read(stream, source):
            try:
                while not stopping.is_set():
                    chunk = stream.read1(16 * 1024)
                    if not chunk or not publish(source, chunk):
                        break
            finally:
                publish(source, None)
        readers = [threading.Thread(target=read, args=(stream, source), daemon=True)
                   for stream, source in [(process.stdout, 'out'), (process.stderr, 'err')]]
        for reader in readers:
            reader.start()
        def write_input():
            try:
                process.stdin.write((input_text or '').encode('utf-8'))
                process.stdin.close()
            except (BrokenPipeError, OSError):
                pass
            finally:
                try:
                    process.stdin.close()
                except (BrokenPipeError, OSError, ValueError):
                    pass
        writer = threading.Thread(target=write_input, daemon=True)
        writer.start()
        output, errors, finished, total = [], [], set(), 0
        buffers = {'out': bytearray(), 'err': bytearray()}
        remaining_stderr = 12000
        line_limit = 1024 * 1024
        awaiting_result = False
        diagnostics = dict.fromkeys(('stdout_bytes', 'stderr_bytes', 'stdout_lines', 'stderr_lines', 'init_events',
                                     'step_update_events', 'user_input_done_events', 'result_events',
                                     'error_message_done_events', 'agent_response_error_events', 'other_events'), 0)

        def record_event(row):
            nonlocal awaiting_result
            if not isinstance(row, dict) or not isinstance(row.get('event'), str):
                return
            diagnostics.setdefault('first_event_seconds', time.monotonic() - start)
            name = row['event']
            if name == 'init':
                diagnostics['init_events'] += 1
            elif name == 'step_update':
                diagnostics['step_update_events'] += 1
                step = row.get('step_update')
                if not isinstance(step, dict):
                    return
                kind = step.get('step_type')
                state = step.get('state') or step.get('status')
                if kind == 'user_input' and state == 'DONE':
                    diagnostics['user_input_done_events'] += 1
                    diagnostics.setdefault('accepted_seconds', time.monotonic() - start)
                    awaiting_result = await_result
                elif kind == 'agent_response' and state == 'ERROR':
                    diagnostics['agent_response_error_events'] += 1
                elif kind == 'error_message' and state == 'DONE':
                    diagnostics['error_message_done_events'] += 1
            elif name == 'result':
                diagnostics['result_events'] += 1
                diagnostics['result_seconds'] = time.monotonic() - start
                awaiting_result = False
            else:
                diagnostics['other_events'] += 1

        def receive_line(source, line):
            nonlocal remaining_stderr
            if len(line) > line_limit:
                raise ValueError('CLI_LINE_TOO_LARGE')
            text = line.decode('utf-8', errors='replace')
            if source == 'out':
                diagnostics['stdout_lines'] += 1
                output.append(text)
                if event or await_result:
                    try:
                        row = json.loads(text)
                        record_event(row)
                        if event:
                            event(row)
                    except json.JSONDecodeError:
                        pass
            else:
                diagnostics['stderr_lines'] += 1
                if remaining_stderr:
                    captured = text[:remaining_stderr]
                    errors.append(captured)
                    remaining_stderr -= len(captured)

        start = last = time.monotonic()
        try:
            while len(finished) != 2:
                if cancelled and cancelled():
                    raise ValueError('CANCELLED: stopped this bridge task')
                now = time.monotonic()
                if now - start > timeout:
                    raise ValueError('TURN_TIMEOUT: task stopped; inspect artifacts before any new task')
                # An accepted AGY turn has no guaranteed heartbeat. Let its
                # existing absolute deadline bound model work and CLI recovery.
                if not awaiting_result and now - last > idle:
                    raise ValueError('IDLE_TIMEOUT: no CLI progress; no automatic retry')
                try:
                    source, chunk = messages.get(timeout=.2)
                except queue.Empty:
                    continue
                buffer = buffers[source]
                if chunk is None:
                    if buffer:
                        receive_line(source, buffer)
                        buffer.clear()
                    finished.add(source)
                    continue
                # A pipe may deliver pieces of one NDJSON line or a diagnostic
                # without LF. Real bytes are progress, even before a full line.
                last = time.monotonic()
                stream = 'stdout' if source == 'out' else 'stderr'
                diagnostics.setdefault('first_' + stream + '_seconds', last - start)
                diagnostics['last_byte_seconds'] = last - start
                diagnostics[stream + '_bytes'] += len(chunk)
                total += len(chunk)
                if total > 8 * 1024 * 1024:
                    raise ValueError('CLI_OUTPUT_LIMIT: task stopped')
                buffer.extend(chunk)
                while (end := buffer.find(b'\n')) != -1:
                    receive_line(source, buffer[:end + 1])
                    del buffer[:end + 1]
                if len(buffer) > line_limit:
                    raise ValueError('CLI_LINE_TOO_LARGE')
            process.wait(timeout=5)
            return {'exit_code': process.returncode, 'stdout': ''.join(output), 'stderr': clean(''.join(errors)),
                    'transport_diagnostics': diagnostics}
        except Exception as error:
            error.transport_diagnostics = diagnostics
            raise
        finally:
            diagnostics['elapsed_seconds'] = time.monotonic() - start
            stopping.set()
            if job:
                job.close()
            stop_process(process, own_tree=own_tree)
            process.stdout.close()
            process.stderr.close()
            for reader in readers:
                reader.join(timeout=1)
            writer.join(timeout=1)
            if process.returncode is not None:
                diagnostics['exit_code'] = process.returncode

    def data(self, args, timeout=25):
        result = self.run(args, timeout=timeout, idle=timeout)
        if result['exit_code']:
            raise ValueError('CLI_COMMAND_FAILED: ' + clean(result['stderr'])[:700])
        try:
            return json.loads(result['stdout'])
        except ValueError:
            raise ValueError('CLI_JSON_UNAVAILABLE: empty/invalid output; no automatic repeat') from None

    def auth(self):
        try:
            result = self.run(['login', '--status'], timeout=15, idle=15)
        except (ValueError, subprocess.TimeoutExpired) as error:
            if isinstance(error, ValueError) and not str(error).startswith(('TURN_TIMEOUT:', 'IDLE_TIMEOUT:')):
                raise
            # This CLI invocation never carries a prompt or starts a model turn.
            return {'signed_in': None, 'state_known': False, 'exit_code': None,
                    'phase': 'account_status', 'error_code': 'AUTH_STATUS_TIMEOUT',
                    'status': 'Account check timed out. Keep the current login and check status again.'}
        status = clean(result['stdout'])[:300]
        signed_out = re.search(r'\b(?:not (?:signed|logged) in|(?:signed|logged) out|not authenticated|no (?:active )?(?:login|session|account))\b',
                               status + '\n' + result['stderr'], re.I)
        signed_in = result['exit_code'] == 0 and not signed_out
        return {'signed_in': signed_in, 'status': status,
                'state_known': bool(signed_in or signed_out), 'exit_code': result['exit_code']}

    def login(self, cancelled, timeout=240):
        """The official CLI opens its OAuth page; own only the CLI process.

        No pipes are inherited by browser descendants, no OAuth text or link
        is recorded, and cancelling never kills an existing browser/session.
        """
        if not self.command:
            raise ValueError('AGY_NOT_FOUND: install the official Antigravity CLI, then reopen setup')
        if cancelled():
            raise ValueError('CANCELLED: stopped this login attempt')
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
        process = subprocess.Popen([*self.command, 'login'], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=flags, start_new_session=os.name != 'nt', env=cli_environment())
        deadline = time.monotonic() + timeout
        try:
            while process.poll() is None:
                if cancelled():
                    raise ValueError('CANCELLED: stopped this login attempt')
                if time.monotonic() >= deadline:
                    raise ValueError('LOGIN_TIMEOUT: authentication was not completed in time')
                time.sleep(.1)
            return {'exit_code': process.returncode}
        finally:
            stop_process(process, own_tree=False)

    def quota(self):
        try:
            value = self.data(['usage', '--json'])
        except ValueError as error:
            return {'available': False, 'buckets': [], 'source': 'official agy usage --json', 'error': clean(str(error))[:700]}
        groups = value.get('command', {}).get('data', {}).get('groups', [])
        rows = []
        for group in groups:
            for bucket in group.get('buckets', []):
                fraction = bucket.get('remaining_fraction')
                if type(fraction) in (int, float) and 0 <= fraction <= 1:
                    rows.append({'group': group.get('name', ''), 'description': group.get('description', ''),
                                 'id': bucket.get('id', ''), 'remaining_percent': round(fraction * 100, 3),
                                 'reset_time': bucket.get('reset_time'), 'window': bucket.get('window')})
        return {'available': bool(rows), 'buckets': rows, 'source': 'official agy usage --json'}


def quota_policy(value, model=None):
    rows = value.get('buckets', [])
    selected = [r for r in rows if model and model.casefold() in (r['group'] + ' ' + r['description']).casefold()]
    if not selected and len({r['group'] for r in rows}) == 1:
        selected = rows
    applicable = selected or rows
    # An empty unrelated pool must not block a nonempty model pool.
    exhausted = bool(applicable) and (any(r['remaining_percent'] <= 0 for r in selected) if selected else all(r['remaining_percent'] <= 0 for r in applicable))
    low = bool(applicable) and min(r['remaining_percent'] for r in applicable) < 30
    return {**value, 'selected_model': model, 'group_match': bool(selected), 'exhausted': exhausted,
            'low_quota': low, 'notice': '', 'quota_unknown': not bool(rows)}


def session_args(folder, settings, model=None, conversation=None, timeout=600):
    args = ['--input-format', 'stream-json', '--output-format', 'stream-json', '--mode', 'accept-edits',
            '--settings', str(settings), '--print-timeout', str(timeout) + 's']
    if model:
        args += ['--model=' + model]
    if conversation:
        if not re.fullmatch('[A-Za-z0-9-]{16,100}', conversation):
            raise ValueError('Invalid bridge-owned conversation identifier')
        args += ['--conversation=' + conversation]
    return args
