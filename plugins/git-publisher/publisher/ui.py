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
LOCAL_CHECK_ERRORS = {
    'GH_NOT_AVAILABLE': '未检测到 GitHub CLI。请使用浏览器授权或个人访问令牌。',
    'GH_LOGIN_UNAVAILABLE': '无法复用 GitHub CLI 登录。请确认 CLI 已登录，或改用浏览器授权。',
    'PERMISSION_DENIED': '平台拒绝访问，请检查账号权限或服务器策略。已保存的账号不受影响。',
    'API_UNAVAILABLE': '暂时无法验证，请检查网络和 HTTPS 地址后重试。',
    'API_INVALID_RESPONSE': '服务器未返回有效的账号信息，请检查平台和 HTTPS 地址。',
    'ACCOUNT_IDENTITY_MISMATCH': '登录身份与所选账号不符。请使用该账号登录，或选择“添加账号”。',
}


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


def open_login(home, request_id=None, *, add_account=False, require_input=False, recover_interaction_id=None):
    if recover_interaction_id is not None:
        from .login_recovery import independent_login
        if add_account or require_input:
            raise LoginError('INVALID_LOGIN_ARGUMENTS')
        return independent_login(load_launcher(), home, request_id, recover_interaction_id)
    if request_id and not require_input:
        from .login_recovery import bound_login
        receipt = bound_login(load_launcher(), home, request_id)
        if receipt:
            return receipt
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
    launcher = load_launcher()
    recovered = None
    if add_account is True:
        from .login_recovery import reconcile_closed_login
        recovered = reconcile_closed_login(launcher, home, request_id)
    result = launcher.launch(purpose='login', home=home, request_id=request_id)
    if recovered:
        result.update(previous_interaction_id=recovered, previous_window_closed=True,
                      previous_provider_outcome='unknown', automatic_retry=False)
    return result


class LoginAttempt:
    """A single cancellable verification/write worker with a secret-free queue."""

    def __init__(self):
        self.events = queue.SimpleQueue()
        self.cancelled = threading.Event()
        self.lock = threading.Lock()
        self.phase = 'idle'

    def begin(self, operation, *, wait_on_cancel=False, irreversible=False):
        with self.lock:
            if self.phase != 'idle':
                return False
            self.phase = 'issuing' if irreversible else 'verifying'
        threading.Thread(target=self._run, args=(operation,), daemon=not wait_on_cancel).start()
        return True

    def cancel(self):
        with self.lock:
            if self.phase in ('issuing', 'committing', 'saved', 'commit_unknown'):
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
            if code == 'AUTH_EXPIRED':
                code = 'AUTHENTICATION_REJECTED'
            elif code in LOCAL_CHECK_ERRORS or code in ('AUTH_FAILED', 'CREDENTIAL_SAVE_FAILED', 'COMMIT_OUTCOME_UNKNOWN', 'GOGS_TOKEN_OUTCOME_UNKNOWN',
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
    confirmed = False
    busy = False
    poll_id = None
    close_timeout = None
    try:
        import tkinter as tk
        from tkinter import ttk
        root = root_factory()
        root.title('Git 发布器 · 账号登录')
        line_width = max(470, root.winfo_pixels('240p'))
        frame = ttk.Frame(root, padding=16)
        frame.pack(fill='both', expand=True)
        frame.columnconfigure(1, weight=1)
        new_account = '添加账号'
        platforms = {'github': 'GitHub', 'gogs': 'Gogs', 'gitea': 'Gitea'}

        def profile_name(account):
            return f"{platforms[account['provider']]} · {account['login']} · {account['origin']}"

        profiles = {profile_name(account): account for account in accounts}
        selection = tk.StringVar(root, value=new_account)
        provider = tk.StringVar(root, value=platforms['github'])
        server = tk.StringVar(root, value=GITHUB_ORIGIN)
        username = tk.StringVar(root)
        auth_mode = tk.StringVar(root, value='令牌')
        token = tk.StringVar(root)
        cli_available = bool(shutil.which('gh'))
        github_hint = '浏览器授权无需填写令牌。\n授权完成后会自动验证并保存。'
        token_hint = '请填写平台的 HTTPS 地址和个人访问令牌。'
        status = tk.StringVar(root, value=github_hint)
        profile = ttk.Combobox(frame, textvariable=selection, values=[new_account, *profiles], state='readonly')
        provider_box = ttk.Combobox(frame, textvariable=provider, values=list(platforms.values()), state='readonly')
        server_box = ttk.Entry(frame, textvariable=server)
        token_box = ttk.Entry(frame, textvariable=token, show='*')
        username_box = ttk.Entry(frame, textvariable=username)
        username_label = ttk.Label(frame, text='用户名')
        mode_box = ttk.Combobox(frame, textvariable=auth_mode, values=['密码', '令牌'], state='readonly')
        mode_label = ttk.Label(frame, text='登录方式')
        for index, (label, widget) in enumerate((('账号', profile), ('平台', provider_box),
                                                ('HTTPS 地址', server_box))):
            ttk.Label(frame, text=label).grid(row=index, column=0, sticky='w', pady=5, padx=(0, 20))
            widget.grid(row=index, column=1, sticky='ew', pady=5)
        saved_fields = [ttk.Label(frame, wraplength=int(line_width * .7), justify='left') for _ in range(3)]
        for index, widget in enumerate(saved_fields):
            widget.grid(row=index, column=1, sticky='w', pady=5)
        token_label = ttk.Label(frame, text='访问令牌')
        mode_label.grid(row=3, column=0, sticky='w', pady=5, padx=(0, 20))
        mode_box.grid(row=3, column=1, sticky='ew', pady=5)
        username_label.grid(row=4, column=0, sticky='w', pady=5, padx=(0, 20))
        username_box.grid(row=4, column=1, sticky='ew', pady=5)
        token_label.grid(row=5, column=0, sticky='w', pady=5, padx=(0, 20))
        token_box.grid(row=5, column=1, sticky='ew', pady=5)
        status_label = ttk.Label(frame, textvariable=status, wraplength=line_width, justify='left')
        status_label.grid(row=6, column=0, columnspan=2, sticky='w', pady=(8, 3))
        # Reserve both lines up front so retry clicks cannot land on another
        # action when the message changes between one and two lines.
        frame.rowconfigure(6, minsize=status_label.winfo_reqheight() + 11)
        guidance = ttk.Label(frame, wraplength=line_width, justify='left')
        guidance.grid(row=7, column=0, columnspan=2, sticky='w', pady=(0, 12))
        buttons = ttk.Frame(frame)
        buttons.grid(row=8, column=0, columnspan=2, sticky='ew')

        def message(value, color=''):
            status_label.configure(foreground=color)
            status.set(value)

        def error(value):
            message(value, '#a32222')

        def valid_address():
            try:
                return origin(server.get())
            except ValueError:
                return None

        def valid_token():
            value = token.get()
            password_mode = provider.get().lower() == 'gogs' and auth_mode.get() == '密码'
            return bool(value) and (not any(c in value for c in '\r\n') if password_mode else not any(c.isspace() for c in value))

        def update_controls(*unused):
            account = profiles.get(selection.get())
            legacy = account and account.get('credential_source') == 'plugin-importer-gogs'
            locked = busy or confirmed
            profile.configure(state='disabled' if locked else 'readonly')
            provider_box.configure(state='disabled' if busy or account else 'readonly')
            server_box.configure(state='disabled' if busy or account else 'normal')
            gogs = provider.get().lower() == 'gogs'
            password_mode = gogs and auth_mode.get() == '密码'
            legacy_block = legacy and not password_mode
            token_box.configure(state='disabled' if locked or legacy_block else 'normal',
                                show='' if password_mode else '*')
            mode_box.configure(state='disabled' if locked or legacy else 'readonly')
            username_box.configure(state='disabled' if locked or legacy else 'normal')
            for widget in (mode_label, mode_box):
                widget.grid() if gogs and not confirmed else widget.grid_remove()
            for widget in (username_label, username_box):
                widget.grid() if password_mode and not confirmed else widget.grid_remove()
            token_label.configure(text='密码' if password_mode else '访问令牌')
            address = valid_address()
            can_save = not locked and not legacy_block and address and valid_token() and (not password_mode or bool(username.get().strip()))
            save_button.configure(state='normal' if can_save else 'disabled')
            github = provider.get().lower() == 'github' and address == GITHUB_ORIGIN
            browser_button.configure(state='normal' if github and not locked else 'disabled',
                                     default='active' if github and not locked and not can_save else 'normal')
            gh_button.configure(state='normal' if github and cli_available and not locked else 'disabled')
            for button, show in ((browser_button, github), (gh_button, github and cli_available)):
                if show and not confirmed:
                    button.grid()
                else:
                    button.grid_remove()
            save_button.configure(default='active' if can_save else 'normal')
            close_button.configure(text='完成' if confirmed else '关闭' if saved_any else '取消',
                                   default='active' if confirmed else 'normal')
            if confirmed:
                hint = '凭据仅保存在本机，已加密。'
            elif busy:
                hint = '请等待本次操作完成，无需重复点击。'
            elif legacy_block:
                hint = '请在插件导入器中更新这个账号。'
            elif password_mode:
                hint = '输入用户名和密码。登录时会创建或恢复个人访问令牌并加密保存；令牌拥有账号的 API 权限。'
            elif token.get() and not valid_token():
                hint = '访问令牌不能含空格或换行，请修改后重试。'
            elif can_save:
                hint = '点击“验证并保存”或按回车键提交令牌。'
            elif github:
                hint = '也可填写访问令牌，再点击“验证并保存”。'
            else:
                hint = '地址和令牌填好后即可点击“验证并保存”。'
            guidance.configure(text=hint)

        def render_mode():
            editor = (profile, provider_box, server_box, token_label, token_box, save_button)
            receipt = (*saved_fields, add_button)
            for widget in (editor if confirmed else receipt):
                widget.grid_remove()
            for widget in (receipt if confirmed else editor):
                widget.grid()
            update_controls()

        def address_changed(*unused):
            if not busy and not confirmed and selection.get() not in profiles:
                # Never carry a typed credential to a newly edited destination.
                token.set('')
                address = valid_address()
                if address is None:
                    error('请填写有效的 HTTPS 地址，不含路径或账号信息。')
                else:
                    message(github_hint if provider.get().lower() == 'github' and address == GITHUB_ORIGIN else token_hint)
            update_controls()

        def add_another():
            nonlocal confirmed
            if busy or not confirmed:
                return
            confirmed = False
            selection.set(new_account)
            provider.set(platforms['github'])
            choose_provider()
            render_mode()

        def choose_profile(event=None):
            if busy or confirmed:
                return
            account = profiles.get(selection.get())
            token.set('')
            username.set(account['login'] if account and account['provider'] == 'gogs' else '')
            auth_mode.set('密码' if account and account['provider'] == 'gogs' else '令牌')
            if account:
                provider.set(platforms[account['provider']])
                server.set(account['origin'])
                if account.get('credential_source') == 'plugin-importer-gogs':
                    message('输入该账号密码，创建单独的加密 API 令牌；原共享登录保持不变。')
                else:
                    message('将验证并更新该账号的令牌。')
            else:
                choose_provider()
                return
            update_controls()

        def choose_provider(event=None):
            if busy or confirmed or selection.get() in profiles:
                return
            token.set('')
            github = provider.get().lower() == 'github'
            username.set('')
            auth_mode.set('密码' if provider.get().lower() == 'gogs' else '令牌')
            server.set(GITHUB_ORIGIN if github else '')
            message(github_hint if github else token_hint)
            update_controls()

        def start(method='token'):
            nonlocal busy
            if busy or confirmed:
                return
            account = profiles.get(selection.get())
            if account and account.get('credential_source') == 'plugin-importer-gogs' and not (provider.get().lower() == 'gogs' and auth_mode.get() == '密码'):
                return
            expected = account['login'] if account else None
            if method != 'token':
                if provider.get().lower() != 'github' or valid_address() != GITHUB_ORIGIN:
                    return
                if method == 'browser':
                    operation = lambda commit: github_browser_login(home, attempt.cancelled, expected, commit=commit)
                else:
                    if not cli_available:
                        error(LOCAL_CHECK_ERRORS['GH_NOT_AVAILABLE'])
                        return
                    operation = lambda commit: reuse_github_cli_login(home, expected, select=False, commit=commit)
            else:
                p, s, t = provider.get().lower(), server.get(), token.get()
                if not valid_address() or not valid_token():
                    error('请填写有效的 HTTPS 地址及登录凭据。')
                    return
                if p == 'gogs' and auth_mode.get() == '密码':
                    from .gogs_login import password_login
                    user = username.get().strip()
                    if not user or (expected and expected != user):
                        error('请填写与所选账号一致的 Gogs 用户名。')
                        return
                    operation = lambda commit: password_login(home, s, user, t, commit=commit)
                    method = 'gogs_password'
                else:
                    operation = lambda commit: save_login(home, p, s, t, expected, select=False, commit=commit)
            if attempt.begin(operation, wait_on_cancel=method in ('browser', 'gogs_password'), irreversible=method == 'gogs_password'):
                busy = True
                message('正在请求打开 GitHub 授权页面，请留意默认浏览器…'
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
                message('正在完成加密写入，请稍候…')
                close_button.configure(state='disabled')
                close_timeout = root.after(5000, lambda: finish('failed', 'COMMIT_OUTCOME_UNKNOWN'))

        def callback_error(*unused):
            if attempt.cancel():
                finish('failed', 'WINDOW_UNAVAILABLE')
            else:
                finish('failed', 'COMMIT_OUTCOME_UNKNOWN')

        def drain():
            nonlocal poll_id, close_timeout, busy, saved_any, confirmed
            poll_id = None
            messages = {
                'AUTH_FAILED': '请检查 HTTPS 地址和令牌格式。',
                'AUTHENTICATION_REJECTED': '平台未接受当前登录，请核对所选账号或访问令牌后重试。',
                'AUTHENTICATION_CHECK_UNAVAILABLE': '暂时无法验证账号，请稍后重试。已保存的账号不受影响。',
                'CREDENTIAL_SAVE_FAILED': '加密保存失败，原有账号已保留，请重试。',
                'GOGS_TOKEN_OUTCOME_UNKNOWN': '令牌创建结果未确认。请勿重复创建；重试会先核对原请求。',
                'GITHUB_BROWSER_UNAVAILABLE': '找不到 Git Credential Manager，请使用个人访问令牌。',
                GCM_ERROR: 'GitHub 浏览器授权或凭据交接失败，请检查浏览器中的授权结果后重试。',
                'GITHUB_BROWSER_TIMEOUT': '等待 GitHub 浏览器授权超时，原有账号已保留，可重新打开授权页面。',
                **LOCAL_CHECK_ERRORS,
            }
            while True:
                try:
                    event, value = attempt.events.get_nowait()
                except queue.Empty:
                    break
                if event == 'saving':
                    message('账号验证成功，正在加密写入…')
                elif event == 'saved':
                    saved_any = True
                    token.set('')
                    if close_timeout is not None:
                        finish('completed')
                        return
                    key = profile_name(value)
                    profiles[key] = value
                    profile.configure(values=[new_account, *profiles])
                    selection.set(key)
                    provider.set(platforms[value['provider']])
                    server.set(value['origin'])
                    platform = platforms[value['provider']]
                    for widget, text_value in zip(saved_fields, (value['login'], platform, value['origin'])):
                        widget.configure(text=text_value)
                    confirmed = True
                    busy = False
                    attempt.ready_for_next()
                    message(f"账号 {value['login']} 已验证并保存。", '#166534')
                    render_mode()
                    if on_state:
                        # Clear any previous failed attempt. Only closing the
                        # window may publish a terminal interaction receipt.
                        on_state({'state': 'shown', 'configured': False})
                elif event == 'error':
                    if value == 'COMMIT_OUTCOME_UNKNOWN':
                        finish('failed', value)
                        return
                    if close_timeout is not None:
                        root.after_cancel(close_timeout)
                        close_timeout = None
                        finish('completed' if saved_any else 'cancelled')
                        return
                    error(messages[value])
                    if value in ('AUTHENTICATION_REJECTED', 'ACCOUNT_IDENTITY_MISMATCH'):
                        token.set('')
                    busy = False
                    update_controls()
                    if on_state:
                        code = ('AUTHENTICATION_REJECTED' if value == 'ACCOUNT_IDENTITY_MISMATCH'
                                else 'AUTHENTICATION_CHECK_UNAVAILABLE' if value in LOCAL_CHECK_ERRORS else value)
                        on_state({'state': 'shown', 'configured': False, 'error_code': code})
            poll_id = root.after(50, drain)

        save_button = ttk.Button(buttons, text='验证并保存', command=start)
        browser_button = ttk.Button(buttons, text='在浏览器授权 GitHub', command=lambda: start('browser'))
        gh_button = ttk.Button(buttons, text='复用 GitHub CLI 登录', command=lambda: start('cli'))
        close_button = ttk.Button(buttons, text='取消', command=close)
        add_button = ttk.Button(buttons, text='继续添加账号', command=add_another)
        # Let Tk measure the actual font/DPI before the cooperative host shows
        # its frame. A fixed width used to clip the last actions at high DPI.
        buttons.columnconfigure(0, weight=1)
        buttons.columnconfigure(1, weight=1)
        browser_button.grid(row=0, column=0, columnspan=1 if cli_available else 2, sticky='ew',
                            padx=(0, 6 if cli_available else 0), pady=(0, 8))
        gh_button.grid(row=0, column=1, sticky='ew', padx=(6, 0), pady=(0, 8))
        save_button.grid(row=1, column=0, sticky='ew', padx=(0, 6))
        add_button.grid(row=1, column=0, sticky='ew', padx=(0, 6))
        close_button.grid(row=1, column=1, sticky='ew', padx=(6, 0))
        profile.bind('<<ComboboxSelected>>', choose_profile)
        provider_box.bind('<<ComboboxSelected>>', choose_provider)
        mode_box.bind('<<ComboboxSelected>>', lambda event: (token.set(''), update_controls()))
        server.trace_add('write', address_changed)
        username.trace_add('write', update_controls)
        token.trace_add('write', update_controls)
        token_box.bind('<Return>', lambda event: start() if valid_token() else None)
        root.bind('<Escape>', close)
        root.protocol('WM_DELETE_WINDOW', close)
        root.minsize(line_width + 40, 340)
        root.report_callback_exception = callback_error
        render_mode()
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
