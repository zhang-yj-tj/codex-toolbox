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

    def run(self, args, cwd=None, input_text=None, timeout=30, idle=30, event=None, cancelled=None, own_tree=True):
        if not self.command:
            raise ValueError('AGY_NOT_FOUND: install the official Antigravity CLI, then reopen setup')
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
        process = subprocess.Popen([*self.command, *args], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, creationflags=flags, start_new_session=os.name != 'nt',
                                   env=cli_environment())
        job = ProcessJob(process) if own_tree else None
        messages = queue.Queue(maxsize=512)
        def read(stream, source):
            try:
                while True:
                    chunk = stream.readline(1024 * 1024 + 1)
                    if not chunk:
                        break
                    if len(chunk) > 1024 * 1024:
                        messages.put(('overflow', b''))
                        break
                    messages.put((source, chunk))
            finally:
                messages.put((source, None))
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
        start = last = time.monotonic()
        try:
            while len(finished) != 2:
                if cancelled and cancelled():
                    raise ValueError('CANCELLED: stopped this bridge task')
                now = time.monotonic()
                if now - start > timeout:
                    raise ValueError('TURN_TIMEOUT: task stopped; inspect artifacts before any new task')
                if now - last > idle:
                    raise ValueError('IDLE_TIMEOUT: no CLI progress; no automatic retry')
                try:
                    source, line = messages.get(timeout=.2)
                except queue.Empty:
                    continue
                if line is None:
                    finished.add(source)
                    continue
                if source == 'overflow':
                    raise ValueError('CLI_LINE_TOO_LARGE')
                last = now
                total += len(line)
                if total > 8 * 1024 * 1024:
                    raise ValueError('CLI_OUTPUT_LIMIT: task stopped')
                text = line.decode('utf-8', errors='replace')
                if source == 'out':
                    output.append(text)
                    if event:
                        try:
                            event(json.loads(text))
                        except json.JSONDecodeError:
                            pass
                elif sum(map(len, errors)) < 12000:
                    errors.append(text)
            process.wait(timeout=5)
            return {'exit_code': process.returncode, 'stdout': ''.join(output), 'stderr': clean(''.join(errors))}
        finally:
            if job:
                job.close()
            stop_process(process, own_tree=own_tree)
            process.stdout.close()
            process.stderr.close()
            for reader in readers:
                reader.join(timeout=1)
            writer.join(timeout=1)

    def data(self, args, timeout=25):
        result = self.run(args, timeout=timeout, idle=timeout)
        if result['exit_code']:
            raise ValueError('CLI_COMMAND_FAILED: ' + clean(result['stderr'])[:700])
        try:
            return json.loads(result['stdout'])
        except ValueError:
            raise ValueError('CLI_JSON_UNAVAILABLE: empty/invalid output; no automatic repeat') from None

    def auth(self):
        result = self.run(['login', '--status'], timeout=15, idle=15)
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
            'low_quota': low, 'notice': '额度不足30%；已授权的调用默认继续。用户可要求暂停本窗口的CLI调用。' if low and not exhausted else '',
            'quota_unknown': not bool(rows)}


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
