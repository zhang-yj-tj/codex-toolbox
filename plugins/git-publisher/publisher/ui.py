"""Native multi-account login. User credentials stay in the local process."""
from pathlib import Path
import importlib.util
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid

from .state import Store, digest, lock
from .remote import Client, origin


class LoginError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class LoginCancelled(LoginError):
    def __init__(self):
        super().__init__('CANCELLED')


GITHUB_ORIGIN = 'https://github.com'
GCM_ERROR = 'GITHUB_BROWSER_AUTH_FAILED'


def _github_login_name(value):
    return re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}', value) is not None


def _find_credential_manager(directory, env):
    if os.name != 'nt':
        raise LoginError('GITHUB_BROWSER_UNAVAILABLE')
    executable = shutil.which('git-credential-manager')
    if executable:
        return executable
    # Git for Windows may ship GCM beside git.exe's internal binaries, outside PATH.
    git = shutil.which('git')
    if git:
        try:
            result = subprocess.run([git, '--exec-path'], cwd=directory, env=env,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=5,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), check=True)
            git_core = Path(result.stdout.decode('utf-8').strip())
            if git_core.is_absolute() and len(git_core.parents) >= 2:
                for folder in (git_core, git_core.parents[1] / 'bin'):
                    candidate = folder / 'git-credential-manager.exe'
                    if candidate.is_file():
                        return str(candidate)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    raise LoginError('GITHUB_BROWSER_UNAVAILABLE')


def _run_credential_manager(executable, arguments, directory, env, cancelled, *,
                            timeout=15, request=None, read_output=False):
    if cancelled.is_set():
        raise LoginCancelled()
    deadline = time.monotonic() + timeout
    try:
        with subprocess.Popen(
            [executable, *arguments, '--no-ui'], cwd=directory, env=env,
            stdin=subprocess.PIPE if request is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE if read_output else subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        ) as child:
            try:
                while not cancelled.is_set():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise LoginError('GITHUB_BROWSER_TIMEOUT')
                    try:
                        output, _ = child.communicate(input=request, timeout=min(remaining, .2))
                    except subprocess.TimeoutExpired:
                        request = None  # communicate() has already started writing this input.
                        continue
                    if child.returncode:
                        raise LoginError(GCM_ERROR)
                    return output.decode('utf-8') if read_output else None
                raise LoginCancelled()
            finally:
                if child.poll() is None:
                    child.kill()
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise LoginError(GCM_ERROR) from None


def github_browser_login(home, cancelled, expected_login=None, *, commit=None):
    """Authorize in the official browser flow, then import from an isolated DPAPI store."""
    if expected_login is not None and not _github_login_name(expected_login):
        raise LoginError('AUTH_FAILED')
    with tempfile.TemporaryDirectory(prefix='git-publisher-github-') as directory:
        # Suppress inherited tracing and helper/site overrides. GCM keeps its
        # one-time handoff in a new, Windows-user-encrypted directory.
        env = {key: value for key, value in os.environ.items()
               if not key.upper().startswith(('GCM_', 'GIT_', 'GH_', 'GITHUB_'))}
        env.update(GCM_CREDENTIAL_STORE='dpapi',
                   GCM_DPAPI_STORE_PATH=str(Path(directory) / 'credentials'),
                   GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='1')
        executable = _find_credential_manager(directory, env)
        arguments = ['github', 'login', '--url', GITHUB_ORIGIN, '--browser']
        if expected_login:
            arguments.extend(['--username', expected_login])
        _run_credential_manager(executable, arguments, directory, env, cancelled, timeout=300)
        env['GCM_INTERACTIVE'] = '0'
        output = _run_credential_manager(
            executable, ['github', 'list', '--url', GITHUB_ORIGIN], directory, env, cancelled,
            read_output=True)
        accounts = output.splitlines()
        if len(accounts) != 1 or not _github_login_name(accounts[0]):
            raise LoginError(GCM_ERROR)
        login = accounts[0]
        if expected_login is not None and login != expected_login:
            raise LoginError('ACCOUNT_IDENTITY_MISMATCH')
        output = _run_credential_manager(
            executable, ['get'], directory, env, cancelled,
            request=f'protocol=https\nhost=github.com\nusername={login}\n\n'.encode('ascii'),
            read_output=True)
        tokens = []
        for line in output.splitlines():
            field, separator, value = line.partition('=')
            if separator and field == 'password':
                tokens.append(value)
        if len(tokens) != 1 or not tokens[0]:
            raise LoginError(GCM_ERROR)
        token = tokens[0]
    if cancelled.is_set():
        raise LoginCancelled()
    return save_login(home, 'github', GITHUB_ORIGIN, token, expected_login or login,
                      select=False, commit=commit)


def save_login(home, provider, server, token, expected_login=None, select=True, *, commit=None):
    if provider not in ('github', 'gogs', 'gitea') or not token or any(c.isspace() for c in token):
        raise LoginError('AUTH_FAILED')
    try:
        account = {'provider': provider, 'origin': origin(server), 'token': token}
    except ValueError:
        raise LoginError('AUTH_FAILED') from None
    account['login'] = Client(account).identity()
    if expected_login and account['login'] != expected_login:
        raise ValueError('ACCOUNT_IDENTITY_MISMATCH: the supplied credential belongs to a different account')
    account['id'] = digest({'origin': account['origin'], 'provider': provider, 'login': account['login']})[:24]
    with lock(home):
        store = Store(home)
        value = store.accounts()
        value['accounts'][account['id']] = account
        if select or account['origin'] not in value['active']:
            value['active'][account['origin']] = account['id']
        value['epoch'] = uuid.uuid4().hex
        try:
            if commit is None:
                store.save_accounts(value)
            elif not store.save_accounts(value, commit=commit):
                raise LoginCancelled()
        except LoginCancelled:
            raise
        except Exception:
            raise LoginError('CREDENTIAL_SAVE_FAILED') from None
        try:
            saved = store.accounts()
            if saved != value:
                raise LoginError('COMMIT_OUTCOME_UNKNOWN')
        except Exception:
            raise LoginError('COMMIT_OUTCOME_UNKNOWN') from None
    return {k: v for k, v in account.items() if k != 'token'}


def reuse_github_cli_login(home, expected_login=None, select=False, *, commit=None):
    """Verify the official local CLI identity and reuse it without showing its token."""
    executable = shutil.which('gh')
    if not executable:
        raise ValueError('GH_NOT_AVAILABLE: GitHub CLI is optional; use an existing saved publisher account')
    env = {k: v for k, v in os.environ.items() if k.upper() not in
           ('GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN', 'GITHUB_ENTERPRISE_TOKEN')}
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    try:
        result = subprocess.run([executable, 'auth', 'token', '--hostname', 'github.com'], env=env,
                                capture_output=True, timeout=15, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError('GH_LOGIN_UNAVAILABLE: preserve saved accounts and inspect the local CLI') from None
    if result.returncode:
        raise ValueError('GH_LOGIN_UNAVAILABLE: no usable CLI credential was returned; existing accounts were preserved')
    try:
        token = result.stdout.decode().strip()
    except UnicodeError:
        raise ValueError('GH_LOGIN_UNAVAILABLE: no usable CLI credential was returned') from None
    return save_login(home, 'github', 'https://github.com', token, expected_login, select, commit=commit)


def load_launcher():
    # Other toolbox plugins carry the same-named standalone launcher. Load
    # this exact package path so the interaction scope cannot cross plugins.
    path = Path(__file__).resolve().parents[1] / 'interaction_launcher.py'
    spec = importlib.util.spec_from_file_location('_git_publisher_interaction_launcher', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def saved_login_state(home):
    """Reuse any actually verified saved identity; transient errors never request replacement."""
    store = Store(home)
    try:
        value = store.accounts()
        saved = value['accounts']
    except Exception:
        return 'unavailable', 'CREDENTIAL_LOAD_FAILED'
    if not saved:
        return 'missing', None
    pending = queue.Queue()
    results = queue.Queue()
    stopped = threading.Event()
    # Active identities are most likely to be relevant. Check at most four
    # in parallel and bound the wait even if a network call cannot return.
    for ident in dict.fromkeys([*value['active'].values(), *saved]):
        if ident in saved:
            pending.put(ident)

    def probe():
        while not stopped.is_set():
            try:
                ident = pending.get_nowait()
            except queue.Empty:
                return
            try:
                account = store.account(ident)
                actual = Client(account).identity()
                result = 'valid' if actual == saved[ident]['login'] else 'invalid'
            except ValueError as exc:
                code = str(exc).split(':', 1)[0]
                if code == 'LEGACY_LOGIN_MISSING' or (code == 'AUTH_EXPIRED' and saved[ident].get('credential_source') == 'plugin-importer-gogs'):
                    result = 'legacy'
                elif code == 'AUTH_EXPIRED':
                    result = 'invalid'
                else:
                    result = 'unavailable'
            except Exception:
                result = 'unavailable'
            results.put(result)
            if result == 'valid':
                stopped.set()

    for unused in range(min(4, len(saved))):
        threading.Thread(target=probe, daemon=True).start()
    deadline = time.monotonic() + 28
    outcomes = []
    for unused in saved:
        try:
            result = results.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            stopped.set()
            return 'unavailable', 'AUTHENTICATION_CHECK_UNAVAILABLE'
        if result == 'valid':
            return 'ready', None
        outcomes.append(result)
    if 'unavailable' in outcomes:
        return 'unavailable', 'AUTHENTICATION_CHECK_UNAVAILABLE'
    if 'legacy' in outcomes:
        return 'legacy', 'LEGACY_LOGIN_MISSING'
    return 'missing', None


def open_login(home, request_id=None, *, add_account=False, require_input=False):
    if not (add_account or require_input):
        state, code = saved_login_state(home)
        if state == 'ready':
            return {'state': 'ready', 'configured': True, 'reused': True,
                    'window_requested': False, 'window_opened': False}
        if state == 'legacy':
            from .importer_login import open_importer_login
            return open_importer_login(home,request_id=request_id)
        if state == 'unavailable':
            return {'state': 'failed', 'configured': False, 'reused': False,
                    'window_requested': False, 'window_opened': False, 'error_code': code}
    else:
        # A proven rejected credential or explicit account addition may open
        # the window, but a corrupt/locked store must still be preserved.
        try:
            Store(home).accounts()
        except Exception:
            return {'state': 'failed', 'configured': False, 'window_requested': False,
                    'window_opened': False, 'error_code': 'CREDENTIAL_LOAD_FAILED'}
    return load_launcher().launch(purpose='login', home=home, request_id=request_id)


class LoginAttempt:
    """A single cancellable verification/write worker with a secret-free queue."""

    def __init__(self):
        self.events = queue.SimpleQueue()
        self.cancelled = threading.Event()
        self.lock = threading.Lock()
        self.phase = 'idle'

    def begin(self, operation, *, wait_on_cancel=False):
        with self.lock:
            if self.phase != 'idle':
                return False
            self.phase = 'verifying'
        threading.Thread(target=self._run, args=(operation,), daemon=not wait_on_cancel).start()
        return True

    def cancel(self):
        with self.lock:
            if self.phase in ('committing', 'saved', 'commit_unknown'):
                return False
            self.phase = 'cancelled'
            self.cancelled.set()
            return True

    def ready_for_next(self):
        with self.lock:
            if self.phase == 'saved':
                self.phase = 'idle'

    def _commit(self, temporary, destination):
        with self.lock:
            if self.phase == 'cancelled':
                return False
            self.phase = 'committing'
            self.events.put(('saving', None))
        os.replace(temporary, destination)
        return True

    def _run(self, operation):
        try:
            result = operation(self._commit)
            account = {key: result[key] for key in ('id', 'provider', 'origin', 'login')}
        except LoginCancelled:
            return
        except Exception as exc:
            code = str(exc).split(':', 1)[0] if isinstance(exc, ValueError) else ''
            if code in ('AUTH_EXPIRED', 'ACCOUNT_IDENTITY_MISMATCH'):
                code = 'AUTHENTICATION_REJECTED'
            elif code in ('AUTH_FAILED', 'CREDENTIAL_SAVE_FAILED', 'COMMIT_OUTCOME_UNKNOWN',
                          'GITHUB_BROWSER_UNAVAILABLE', GCM_ERROR, 'GITHUB_BROWSER_TIMEOUT'):
                pass
            elif code in ('DPAPI_UNAVAILABLE', 'BUSY'):
                code = 'CREDENTIAL_SAVE_FAILED'
            else:
                code = 'COMMIT_OUTCOME_UNKNOWN' if self.phase == 'committing' else 'AUTHENTICATION_CHECK_UNAVAILABLE'
            with self.lock:
                if self.phase != 'cancelled':
                    # A close request may arrive before the window reads this event.
                    self.phase = 'commit_unknown' if code == 'COMMIT_OUTCOME_UNKNOWN' else 'idle'
                    self.events.put(('error', code))
            return
        with self.lock:
            if self.phase != 'cancelled':
                self.phase = 'saved'
                self.events.put(('saved', account))


def gui(home, *, root_factory=None, on_state=None):
    """Single-root form; explicit manual callers may pass Tk, automation passes BackgroundTk."""
    if root_factory is None:
        raise LoginError('WINDOW_UNAVAILABLE')
    try:
        accounts = Store(home).list_accounts()['accounts']
    except Exception:
        raise LoginError('CREDENTIAL_LOAD_FAILED') from None
    attempt = LoginAttempt()
    root = None
    result = None
    saved_any = False
    busy = False
    poll_id = None
    close_timeout = None
    try:
        import tkinter as tk
        from tkinter import ttk
        root = root_factory()
        root.title('Git 发布器 · 账号登录')
        root.geometry('505x335')
        frame = ttk.Frame(root, padding=16)
        frame.pack(fill='both', expand=True)
        frame.columnconfigure(1, weight=1)
        new_account = '添加账号'
        profiles = {f"{account['provider']} · {account['login']} · {account['origin']}": account
                    for account in accounts}
        selection = tk.StringVar(root, value=new_account)
        provider = tk.StringVar(root, value='github')
        server = tk.StringVar(root, value='https://github.com')
        token = tk.StringVar(root)
        github_hint = '可在默认浏览器中授权 GitHub，也可使用个人访问令牌。'
        token_hint = '个人访问令牌仅在本机验证并加密保存。'
        status = tk.StringVar(root, value=github_hint)
        profile = ttk.Combobox(frame, textvariable=selection, values=[new_account, *profiles], state='readonly')
        provider_box = ttk.Combobox(frame, textvariable=provider, values=['github', 'gogs', 'gitea'], state='readonly')
        server_box = ttk.Entry(frame, textvariable=server)
        token_box = ttk.Entry(frame, textvariable=token, show='*')
        for index, (label, widget) in enumerate((('账号', profile), ('平台', provider_box),
                                                ('HTTPS 地址', server_box), ('访问令牌', token_box))):
            ttk.Label(frame, text=label).grid(row=index, column=0, sticky='w', pady=5, padx=(0, 10))
            widget.grid(row=index, column=1, sticky='ew', pady=5)
        ttk.Label(frame, textvariable=status, wraplength=470).grid(row=4, column=0, columnspan=2, sticky='w', pady=(8, 12))
        buttons = ttk.Frame(frame)
        buttons.grid(row=5, column=0, columnspan=2, sticky='ew')

        def update_controls():
            account = profiles.get(selection.get())
            legacy = account and account.get('credential_source') == 'plugin-importer-gogs'
            profile.configure(state='disabled' if busy else 'readonly')
            provider_box.configure(state='disabled' if busy or account else 'readonly')
            server_box.configure(state='disabled' if busy or account else 'normal')
            token_box.configure(state='disabled' if busy or legacy else 'normal')
            save_button.configure(state='disabled' if busy or legacy else 'normal')
            github = provider.get() == 'github' and server.get().rstrip('/') == GITHUB_ORIGIN
            for button in (browser_button, gh_button):
                button.configure(state='normal' if not busy and github else 'disabled')

        def choose_profile(event=None):
            if busy:
                return
            account = profiles.get(selection.get())
            token.set('')
            if account:
                provider.set(account['provider'])
                server.set(account['origin'])
                if account.get('credential_source') == 'plugin-importer-gogs':
                    status.set('该共享 Gogs 密码由插件导入器登录窗管理。')
                else:
                    status.set('将验证并更新该账号的令牌。')
            else:
                status.set(github_hint if provider.get() == 'github' else token_hint)
            update_controls()

        def choose_provider(event=None):
            if busy:
                return
            token.set('')
            github = provider.get() == 'github'
            server.set(GITHUB_ORIGIN if github else '')
            status.set(github_hint if github else token_hint)
            update_controls()

        def start(method='token'):
            nonlocal busy
            if busy:
                return
            account = profiles.get(selection.get())
            if account and account.get('credential_source') == 'plugin-importer-gogs':
                return
            expected = account['login'] if account else None
            if method != 'token':
                if provider.get() != 'github' or server.get().rstrip('/') != GITHUB_ORIGIN:
                    return
                if method == 'browser':
                    operation = lambda commit: github_browser_login(home, attempt.cancelled, expected, commit=commit)
                else:
                    operation = lambda commit: reuse_github_cli_login(home, expected, select=False, commit=commit)
            else:
                p, s, t = provider.get(), server.get(), token.get()
                if not s or not t:
                    status.set('请填写 HTTPS 地址及个人访问令牌。')
                    return
                operation = lambda commit: save_login(home, p, s, t, expected, select=False, commit=commit)
            if attempt.begin(operation, wait_on_cancel=method == 'browser'):
                busy = True
                status.set('正在请求打开 GitHub 授权页面，请留意默认浏览器…'
                           if method == 'browser' else '正在验证账号，请稍候…')
                update_controls()

        def finish(state, code=None):
            nonlocal result
            result = {'state': state, 'configured': state == 'completed'}
            if code:
                result['error_code'] = code
            token.set('')
            if poll_id is not None:
                root.after_cancel(poll_id)
            if close_timeout is not None:
                root.after_cancel(close_timeout)
            if on_state:
                try:
                    on_state(result)
                except Exception:
                    pass  # Adapter retries the same receipt after return.
            root.destroy()

        def close(event=None):
            nonlocal close_timeout
            if attempt.cancel():
                finish('completed' if saved_any else 'cancelled')
            elif close_timeout is None:
                status.set('正在完成加密写入，请稍候…')
                close_button.configure(state='disabled')
                close_timeout = root.after(5000, lambda: finish('failed', 'COMMIT_OUTCOME_UNKNOWN'))

        def callback_error(*unused):
            if attempt.cancel():
                finish('failed', 'WINDOW_UNAVAILABLE')
            else:
                finish('failed', 'COMMIT_OUTCOME_UNKNOWN')

        def drain():
            nonlocal poll_id, close_timeout, busy, saved_any
            poll_id = None
            messages = {
                'AUTH_FAILED': '请检查 HTTPS 地址和令牌格式。',
                'AUTHENTICATION_REJECTED': '账号身份验证失败，请核对 GitHub 所选账号或访问令牌后重试。',
                'AUTHENTICATION_CHECK_UNAVAILABLE': '暂时无法验证，请检查网络、权限或本机 GitHub CLI，再重试。',
                'CREDENTIAL_SAVE_FAILED': '加密保存失败，原有账号已保留，请重试。',
                'GITHUB_BROWSER_UNAVAILABLE': '找不到 Git Credential Manager，可使用令牌或现有 GitHub CLI 登录。',
                GCM_ERROR: 'GitHub 浏览器授权或凭据交接失败，请检查浏览器中的授权结果后重试。',
                'GITHUB_BROWSER_TIMEOUT': '等待 GitHub 浏览器授权超时，原有账号已保留，可重新打开授权页面。',
            }
            while True:
                try:
                    event, value = attempt.events.get_nowait()
                except queue.Empty:
                    break
                if event == 'saving':
                    status.set('账号验证成功，正在加密写入…')
                elif event == 'saved':
                    saved_any = True
                    token.set('')
                    if close_timeout is not None:
                        finish('completed')
                        return
                    key = f"{value['provider']} · {value['login']} · {value['origin']}"
                    profiles[key] = value
                    profile.configure(values=[new_account, *profiles])
                    selection.set(new_account)
                    busy = False
                    attempt.ready_for_next()
                    status.set(f"账号 {value['login']} 已验证并保存，可继续添加或完成。")
                    close_button.configure(text='完成')
                    update_controls()
                elif event == 'error':
                    if value == 'COMMIT_OUTCOME_UNKNOWN':
                        finish('failed', value)
                        return
                    if close_timeout is not None:
                        root.after_cancel(close_timeout)
                        close_timeout = None
                        finish('completed' if saved_any else 'cancelled')
                        return
                    status.set(messages[value])
                    if value == 'AUTHENTICATION_REJECTED':
                        token.set('')
                    busy = False
                    update_controls()
                    if on_state:
                        on_state({'state': 'shown', 'configured': False, 'error_code': value})
            poll_id = root.after(50, drain)

        save_button = ttk.Button(buttons, text='验证并保存', command=start)
        browser_button = ttk.Button(buttons, text='在浏览器授权 GitHub', command=lambda: start('browser'))
        gh_button = ttk.Button(buttons, text='复用 GitHub CLI 登录', command=lambda: start('cli'))
        close_button = ttk.Button(buttons, text='取消', command=close)
        browser_button.pack(side='left', padx=(0, 8))
        save_button.pack(side='left', padx=(0, 8))
        gh_button.pack(side='left')
        close_button.pack(side='right')
        profile.bind('<<ComboboxSelected>>', choose_profile)
        provider_box.bind('<<ComboboxSelected>>', choose_provider)
        server_box.bind('<KeyRelease>', lambda event: update_controls())
        root.bind('<Return>', lambda event: start())
        root.bind('<Escape>', close)
        root.protocol('WM_DELETE_WINDOW', close)
        root.minsize(490, 320)
        root.report_callback_exception = callback_error
        update_controls()
        if on_state:
            root.after(0, lambda: on_state({'state': 'shown', 'configured': False}))
        poll_id = root.after(50, drain)
        root.mainloop()
    except Exception:
        attempt.cancel()
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass
        raise LoginError('WINDOW_UNAVAILABLE') from None
    if result is None:
        if attempt.cancel():
            return {'state': 'completed' if saved_any else 'cancelled', 'configured': saved_any}
        return {'state': 'failed', 'configured': False, 'error_code': 'COMMIT_OUTCOME_UNKNOWN'}
    return result
