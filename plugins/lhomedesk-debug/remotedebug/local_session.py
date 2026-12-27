"""One user-confirmed local SSH channel. No listener, approval file, or reusable ticket."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import tomllib

from .activity import ActivityReader
from .owned import process_alive
from .state import plain_path

TK_SHA256 = '583088d897d7e8b606ce0026de583dfdec52cf195f01c0b348468145989b397e'
HOST_CHECK = r"""
$ErrorActionPreference='Stop'
$shell=Get-CimInstance Win32_Process -Filter ('ProcessId='+$env:LHD_CALLER)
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
    if proc.returncode or not proc.stdout.strip().isdigit():
        raise RuntimeError('LOCAL_HOST_UNVERIFIED')
    pid = int(proc.stdout)
    if not ActivityReader(None, thread).poll():
        raise RuntimeError('NO_ACTIVITY_SOURCE')
    return thread, pid


def window_factory():
    # Load exactly the reviewed Tk host bytes, with no package import side effects.
    toolbox = Path(os.environ.get('TOOLBOX_HOME') or Path(os.environ['LOCALAPPDATA']) / 'CodexToolbox')
    codex = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    receipt = json.loads(plain_path(toolbox / 'state.json').read_bytes())['plugins']['windows-cowork']
    config = tomllib.loads(plain_path(codex / 'config.toml').read_text(encoding='utf-8-sig'))
    version = receipt['version']
    if (not re.fullmatch(r'\d+\.\d+\.\d+', version) or receipt.get('native_registered') is not True
            or receipt.get('native_marketplace') != 'codex-toolbox'
            or config.get('plugins', {}).get('windows-cowork@codex-toolbox', {}).get('enabled') is not True):
        raise RuntimeError('CONTROLLER_NOT_ENABLED')
    root = plain_path(codex / 'plugins/cache/codex-toolbox/windows-cowork' / version)
    if plain_path(receipt['native_installed_path']) != root:
        raise RuntimeError('CONTROLLER_PATH_MISMATCH')
    path = plain_path(root / 'cowork/tk_host.py')
    code = path.read_bytes()
    if hashlib.sha256(code).hexdigest() != TK_SHA256:
        raise RuntimeError('CONTROLLER_NOT_VERIFIED')
    scope = {'__name__': 'lhomedesk_verified_tk_host', '__file__': str(path)}
    exec(compile(code, str(path), 'exec'), scope)
    return scope['BackgroundTk']


def emit(value):
    sys.stdout.buffer.write(json.dumps(value, ensure_ascii=True, separators=(',', ':')).encode() + b'\n')
    sys.stdout.buffer.flush()


def choose_device(devices, selection):
    matches = [d for d in devices if selection in (d.get('name'), d.get('target'))]
    if len(matches) != 1 or not re.fullmatch('[0-9]{9}', matches[0].get('target', '')):
        raise RuntimeError('TARGET_NOT_UNIQUE')
    return matches[0]


def confirm(prompt, device, host_pid, factory):
    import tkinter as tk
    from tkinter import ttk
    if (prompt['target_id'] != device['target'] or process_alive(host_pid) is not True
            or prompt['thread_id'] != os.environ.get('CODEX_THREAD_ID')):
        return False
    root = factory()
    decision = False
    deadline = time.monotonic() + 120
    try:
        root.title('LHomeDesk · 远程连接确认')
        frame = ttk.Frame(root, padding=20)
        frame.grid()
        name = re.sub(r'[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]', '', device['name'])[:45]
        ttk.Label(frame, text='允许当前 Codex 聊天连接这台设备？', font=('Microsoft YaHei UI', 13, 'bold')).grid(sticky='w')
        info = ('设备  ' + name + '\n编号  ' + device['target'] + '\n聊天  ' + prompt['thread_id']
                + '\n主控  ' + prompt['local_identity'][:12] + '     服务  ' + prompt['activation_identity'][:12])
        ttk.Label(frame, text=info, justify='left').grid(sticky='w', pady=12)
        ttk.Label(frame, text='允许 SSH 执行命令及只读画面查看。本次只打开 SSH。\n连续 3 小时无本聊天消息或正常回复后断开。').grid(sticky='w')
        selected = tk.BooleanVar(root, value=False)
        actions = ttk.Frame(frame)
        def finish(allow=False):
            nonlocal decision
            decision = (allow is True and selected.get() and time.monotonic() < deadline
                        and process_alive(host_pid) is True)
            root.destroy()
        def tick():
            left = int(deadline - time.monotonic())
            if left < 0 or process_alive(host_pid) is not True:
                finish()
                return
            timer.configure(text=f'{left} 秒后自动拒绝')
            root.after(500, tick)
        check = ttk.Checkbutton(frame, text='我已核对设备和聊天，允许本次连接', variable=selected,
                                command=lambda: accept.configure(state='normal' if selected.get() else 'disabled'))
        check.grid(sticky='w', pady=14)
        actions.grid(sticky='ew')
        timer = ttk.Label(actions)
        timer.pack(side='left')
        accept = ttk.Button(actions, text='允许连接', state='disabled', command=lambda: finish(True))
        accept.pack(side='right')
        ttk.Button(actions, text='拒绝', command=finish).pack(side='right', padx=8)
        root.protocol('WM_DELETE_WINDOW', finish)
        root.bind('<Escape>', lambda _: finish())
        def shown():
            tick()
            if root.winfo_exists() and root.winfo_ismapped():
                emit({'event': 'approval_window_shown', 'timeout': 120})
        root.after(150, shown)
        root.mainloop()
        return decision
    finally:
        root.destroy()


def parse_action(raw, session):
    obj = json.loads(raw)
    if not isinstance(obj, dict) or not isinstance(obj.get('name'), str):
        raise ValueError('INVALID_ARGUMENTS')
    name = obj.pop('name')
    allowed = {'read_ssh': {'offset', 'limit'}, 'send_ssh': {'text', 'request_id'},
               'connection_status': set(), 'disconnect': set()}
    if name not in allowed or set(obj) - allowed[name]:
        raise ValueError('INVALID_ARGUMENTS')
    return {'name': name, 'arguments': dict(obj, session=session)}


def run_local(engine_type, home, selection, request_id, error_code):
    thread, host_pid = verify_host()
    factory = window_factory()
    engine = engine_type(home)
    def watch_parent():
        while not engine.stopped.wait(1):
            if process_alive(host_pid) is not True:
                engine.close()
                return
    threading.Thread(target=watch_parent, daemon=True).start()
    def call(params, approve=None):
        if engine.stopped.is_set() or process_alive(host_pid) is not True:
            raise RuntimeError('LOCAL_HOST_GONE')
        return engine.dispatch(params, approve, local_thread=thread)
    try:
        call({'name': 'health'})
        device = choose_device(call({'name': 'list_devices'})['devices'], selection)
        def ask(prompt):
            return confirm(prompt, device, host_pid, factory)
        connected = call({'name': 'connect', 'arguments': {'target': device['target'], 'mode': 'ssh',
                          'request_id': request_id}}, ask)
        session = connected['session']
        emit({'event': 'connection', 'state': connected['state']})
        while True:
            raw = sys.stdin.buffer.readline(131073)
            if not raw or len(raw) > 131072 or not raw.endswith(b'\n'):
                break
            try:
                params = parse_action(raw, session)
                result = call(params)
                emit({k: v for k, v in result.items() if k not in ('target', 'session')})
                if params['name'] == 'disconnect' or result.get('state') in ('closed', 'failed'):
                    break
            except Exception as exc:
                emit({'error': error_code(exc)})
    finally:
        if not engine.stopped.is_set():
            engine.close()
