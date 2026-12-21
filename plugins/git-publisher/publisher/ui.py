"""Native multi-account login. User credentials stay in the local process."""
from pathlib import Path
import importlib.util
import os
import queue
import shutil
import subprocess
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
        self.lock = threading.Lock()
        self.phase = 'idle'

    def begin(self, operation):
        with self.lock:
            if self.phase != 'idle':
                return False
            self.phase = 'verifying'
        threading.Thread(target=self._run, args=(operation,), daemon=True).start()
        return True

    def cancel(self):
        with self.lock:
            if self.phase in ('committing', 'saved'):
                return False
            self.phase = 'cancelled'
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
            elif code in ('AUTH_FAILED', 'CREDENTIAL_SAVE_FAILED', 'COMMIT_OUTCOME_UNKNOWN'):
                pass
            elif code in ('DPAPI_UNAVAILABLE', 'BUSY'):
                code = 'CREDENTIAL_SAVE_FAILED'
            else:
                code = 'COMMIT_OUTCOME_UNKNOWN' if self.phase == 'committing' else 'AUTHENTICATION_CHECK_UNAVAILABLE'
            with self.lock:
                if self.phase != 'cancelled':
                    self.phase = 'idle'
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
        status = tk.StringVar(root, value='个人访问令牌仅在本机验证并加密保存。')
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
            gh_button.configure(state='normal' if not busy and not legacy and provider.get() == 'github' and server.get().rstrip('/') == 'https://github.com' else 'disabled')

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
                status.set('个人访问令牌仅在本机验证并加密保存。')
            update_controls()

        def choose_provider(event=None):
            if busy:
                return
            token.set('')
            server.set('https://github.com' if provider.get() == 'github' else '')
            update_controls()

        def start(official=False):
            nonlocal busy
            if busy:
                return
            account = profiles.get(selection.get())
            if account and account.get('credential_source') == 'plugin-importer-gogs':
                return
            expected = account['login'] if account else None
            if official:
                if provider.get() != 'github' or server.get().rstrip('/') != 'https://github.com':
                    return
                operation = lambda commit: reuse_github_cli_login(home, expected, select=False, commit=commit)
            else:
                p, s, t = provider.get(), server.get(), token.get()
                if not s or not t:
                    status.set('请填写 HTTPS 地址及个人访问令牌。')
                    return
                operation = lambda commit: save_login(home, p, s, t, expected, select=False, commit=commit)
            if attempt.begin(operation):
                busy = True
                status.set('正在验证账号，请稍候…')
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
                'AUTHENTICATION_REJECTED': '令牌或账号身份验证失败，请检查账号后重试。',
                'AUTHENTICATION_CHECK_UNAVAILABLE': '暂时无法验证，请检查网络、权限或本机 GitHub CLI，再重试。',
                'CREDENTIAL_SAVE_FAILED': '加密保存失败，原有账号已保留，请重试。',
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
        gh_button = ttk.Button(buttons, text='复用 GitHub CLI 登录', command=lambda: start(True))
        close_button = ttk.Button(buttons, text='取消', command=close)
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
