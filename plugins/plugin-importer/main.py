"""Windows onboarding and configured marketplace publication; Python stdlib only."""
from pathlib import Path
import argparse
import base64
import ctypes
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request

SOURCE = "https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox.git"
# Historical DPAPI entropy/receipt identity only; never a request destination.
LEGACY_CREDENTIAL_SOURCE = "https://git.home.zhangyjfile.top:8088/toolbox/codex-toolbox.git"
USERNAME = "zhang-yj"
API = "https://git.home.zhangyjfile.top:8088/api/v1/users/" + USERNAME + "/tokens"
BRANCH = "main"


class AuthenticationFailed(ValueError):
    pass


class CredentialSetupError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class InteractionRequired(CredentialSetupError):
    def __init__(self):
        super().__init__('INTERACTION_REQUIRED', 'INTERACTION_REQUIRED: use the supported background login window, or run setup --interactive manually. No window was opened.')


class CredentialSetupCancelled(CredentialSetupError):
    def __init__(self):
        super().__init__('CANCELLED', 'Credential setup cancelled; nothing was saved')


def protect(data, decrypt=False, source=SOURCE):
    if os.name != "nt":
        raise ValueError("Encrypted credential setup requires Windows; use the existing OS keychain on other platforms, never plaintext files")
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [("size",wintypes.DWORD),("data",ctypes.POINTER(ctypes.c_ubyte))]
    def blob(value):
        buffer = ctypes.create_string_buffer(value)
        return buffer,Blob(len(value),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)))
    buffer,input_blob = blob(data)
    entropy_buffer,entropy = blob((source + "|" + USERNAME).encode())
    output = Blob()
    crypt = ctypes.WinDLL("crypt32",use_last_error=True)
    function = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    function.argtypes = [ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    function.restype = wintypes.BOOL
    kernel = ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    # Current-user DPAPI, not machine-wide. No DPAPI UI or deprecated prompt structure.
    if not function(ctypes.byref(input_blob),None,ctypes.byref(entropy),None,None,1,ctypes.byref(output)):
        raise ValueError(f"Windows could not unlock/protect this user's Gogs credential (DPAPI error {ctypes.get_last_error()})")
    try:
        return ctypes.string_at(output.data,output.size)
    finally:
        kernel.LocalFree(output.data)


def default_store():
    if os.name != "nt":
        raise ValueError("This credential helper currently supports Windows only")
    return Path(os.environ.get("LOCALAPPDATA",str(Path.home() / "AppData/Local"))) / "CodexToolbox/credentials/plugin-importer-gogs.dpapi"


class Store:
    def __init__(self,path):
        self.path = Path(path)

    def load(self):
        if not self.path.exists():
            return None
        data = self.path.read_bytes()
        if not data.startswith(b"CTB1"):
            raise ValueError("Invalid credential receipt; preserve it and run setup with a new credential path")
        for source in (SOURCE, LEGACY_CREDENTIAL_SOURCE):
            try:
                body = json.loads(protect(data[4:],decrypt=True,source=source))
            except (ValueError, UnicodeDecodeError):
                continue
            if body.get("source") != source or body.get("username") != USERNAME or not body.get("password"):
                raise ValueError("Credential belongs to another destination/account")
            return body["password"]
        raise ValueError("Could not unlock this account's Gogs credential; the existing file was preserved")

    def save(self,password, *, commit=None):
        data = b"CTB1" + protect(json.dumps({"source":SOURCE,"username":USERNAME,"password":password}).encode())
        self.path.parent.mkdir(parents=True,exist_ok=True)
        fd,temporary = tempfile.mkstemp(prefix=".gogs-",dir=self.path.parent)
        try:
            with os.fdopen(fd,"wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if commit is None:
                os.replace(temporary,self.path)
            else:
                # A cancellable GUI may withdraw permission until the atomic
                # replacement starts. The encrypted temporary file is then removed.
                commit(temporary,self.path)
        finally:
            if Path(temporary).exists():
                Path(temporary).unlink()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*unused):
        raise ValueError("Gogs credential redirects are refused")


def credential_store(args):
    """One DPAPI store for setup, publishing and every remote feedback action."""
    return Store(args.credential_file or default_store())


def check_password(password):
    basic = base64.b64encode((USERNAME + ":" + password).encode()).decode()
    request = urllib.request.Request(API,headers={"Authorization":"Basic " + basic})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(request,timeout=20) as response:
            # Gogs 0.14.4 /user is token-only. This GET is protected by
            # reqBasicAuth; do not read its token-list body or create a token.
            if response.status != 200:
                raise ValueError("Gogs Basic authentication probe returned an unsupported status")
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise AuthenticationFailed("Gogs rejected the credential; run setup to enter the current password") from None
        if exc.code in {404,405}:
            raise ValueError("Gogs Basic authentication probe is unsupported; saved credential was not changed") from None
        if exc.code == 403:
            raise ValueError("Gogs denied the Basic authentication probe; check server permissions, not a new password") from None
        raise ValueError("Gogs authentication check unavailable") from None
    except (OSError,ValueError):
        raise ValueError("Gogs authentication check unavailable; saved credential was not changed") from None


class PasswordAttempt:
    """Worker owns secret verification and storage. Only the main thread owns Tk."""

    def __init__(self, store, verify):
        self.store = store
        self.verify = verify
        self.events = queue.SimpleQueue()
        self.lock = threading.Lock()
        self.phase = 'idle'

    def begin(self, password):
        with self.lock:
            if self.phase != 'idle' or not password:
                return False
            self.phase = 'verifying'
        threading.Thread(target=self._run, args=(password,), daemon=True).start()
        return True

    def cancel(self):
        with self.lock:
            if self.phase in ('committing', 'completed'):
                return False
            self.phase = 'cancelled'
            return True

    def _commit(self, temporary, destination):
        with self.lock:
            if self.phase == 'cancelled':
                return
            self.phase = 'committing'
        os.replace(temporary, destination)

    def _run(self, password):
        try:
            self.verify(password)
        except AuthenticationFailed:
            self._error('AUTHENTICATION_REJECTED')
            return
        except Exception:
            self._error('AUTHENTICATION_CHECK_UNAVAILABLE')
            return
        try:
            with self.lock:
                if self.phase == 'cancelled':
                    return
                self.phase = 'saving'
                self.events.put(('saving', None))
            self.store.save(password, commit=self._commit)
        except Exception:
            self._error('CREDENTIAL_SAVE_FAILED')
            return
        with self.lock:
            if self.phase != 'cancelled':
                self.phase = 'completed'
                self.events.put(('completed', None))

    def _error(self, code):
        with self.lock:
            if self.phase != 'cancelled':
                self.phase = 'idle'
                self.events.put(('error', code))


def prompt_password(store=None, *, verify=check_password, root_factory=None, on_state=None):
    if root_factory is None:
        raise InteractionRequired()
    if store is None:
        raise ValueError('Credential storage must be selected before opening the password window')
    attempt = PasswordAttempt(store, verify)
    root = None
    result = None
    poll_id = None
    close_timeout = None
    busy = False
    try:
        import tkinter as tk
        from tkinter import ttk
        root = root_factory()
        root.title('Gogs 账号验证')
        frame = ttk.Frame(root, padding=18)
        frame.pack(fill='both', expand=True)
        frame.columnconfigure(0, weight=1)
        ttk.Label(frame, text='服务器：git.home.zhangyjfile.top:8088').grid(row=0, column=0, columnspan=2, sticky='w')
        ttk.Label(frame, text=f'账号：{USERNAME}').grid(row=1, column=0, columnspan=2, sticky='w', pady=(5, 12))
        ttk.Label(frame, text='Gogs 密码').grid(row=2, column=0, columnspan=2, sticky='w')
        secret = tk.StringVar(master=root)
        entry = ttk.Entry(frame, textvariable=secret, show='*', width=42)
        entry.grid(row=3, column=0, columnspan=2, sticky='ew', pady=(4, 9))
        status = tk.StringVar(master=root, value='密码仅在本机加密保存。')
        ttk.Label(frame, textvariable=status, wraplength=420).grid(row=4, column=0, columnspan=2, sticky='w', pady=(0, 12))
        buttons = ttk.Frame(frame)
        buttons.grid(row=5, column=0, columnspan=2, sticky='e')

        def finish(value):
            nonlocal result
            result = value
            secret.set('')
            if poll_id is not None:
                root.after_cancel(poll_id)
            if close_timeout is not None:
                root.after_cancel(close_timeout)
            if on_state:
                if isinstance(value, CredentialSetupCancelled):
                    terminal = {'state': 'cancelled', 'configured': False}
                elif isinstance(value, CredentialSetupError):
                    terminal = {'state': 'failed', 'configured': False, 'error_code': value.code}
                else:
                    terminal = {'state': 'completed', 'configured': True}
                try:
                    # Publish while the verified window still exists, so its
                    # disappearance cannot race ahead of the final receipt.
                    on_state(terminal)
                except Exception:
                    # The adapter will try the same final receipt after return.
                    pass
            root.destroy()

        def accept(event=None):
            nonlocal busy
            if busy:
                return
            password = secret.get()
            if not password:
                return
            if attempt.begin(password):
                busy = True
                entry.state(['disabled'])
                confirm.state(['disabled'])
                status.set('正在验证账号，请稍候…')

        def close_unknown():
            finish(CredentialSetupError('COMMIT_OUTCOME_UNKNOWN', 'Credential write outcome is unknown; check the existing encrypted credential before retrying'))

        def cancel(event=None):
            nonlocal close_timeout
            if attempt.cancel():
                finish(CredentialSetupCancelled())
            elif close_timeout is None:
                status.set('正在完成加密写入，请稍候…')
                cancel_button.state(['disabled'])
                # The atomic file replacement has already begun. Do not claim
                # cancellation, and do not trap the user in a stalled window.
                close_timeout = root.after(5000, close_unknown)

        def drain():
            nonlocal poll_id, close_timeout, busy
            poll_id = None
            messages = {
                'AUTHENTICATION_REJECTED': '密码验证失败，请重新输入。',
                'AUTHENTICATION_CHECK_UNAVAILABLE': '无法验证账号，请检查网络或服务器权限，再重试。已有凭据已保留。',
                'CREDENTIAL_SAVE_FAILED': '加密保存失败，请检查本机权限，再重试。已有凭据已保留。',
            }
            while True:
                try:
                    event, code = attempt.events.get_nowait()
                except queue.Empty:
                    break
                if event == 'completed':
                    finish({'configured': True, 'reused': False, 'username': USERNAME, 'source': SOURCE})
                    return
                if event == 'saving':
                    status.set('账号验证成功，正在加密保存…')
                if event == 'error':
                    if close_timeout is not None:
                        root.after_cancel(close_timeout)
                        close_timeout = None
                        finish(CredentialSetupCancelled())
                        return
                    status.set(messages[code])
                    if code == 'AUTHENTICATION_REJECTED':
                        secret.set('')
                    # A network/storage problem does not imply a wrong password.
                    busy = False
                    entry.state(['!disabled'])
                    confirm.state(['!disabled'])
                    if on_state:
                        on_state({'state': 'shown', 'configured': False, 'error_code': code})
            poll_id = root.after(50, drain)

        def ready():
            if on_state:
                on_state({'state': 'shown', 'configured': False})

        def callback_error(*unused):
            attempt.cancel()
            finish(CredentialSetupError('WINDOW_UNAVAILABLE', 'Password window unavailable; no credential is printed'))

        confirm = ttk.Button(buttons, text='确认', command=accept)
        confirm.pack(side='left', padx=(0, 8))
        cancel_button = ttk.Button(buttons, text='取消', command=cancel)
        cancel_button.pack(side='left')
        root.geometry('480x280')
        root.minsize(440, 255)
        root.protocol('WM_DELETE_WINDOW', cancel)
        root.bind('<Return>', accept)
        root.bind('<Escape>', cancel)
        root.report_callback_exception = callback_error
        # Timers are dispatched in the mainloop, after BackgroundTk has
        # successfully shown its verified native host; update_idletasks does
        # not run this first-show callback.
        root.after(0, ready)
        poll_id = root.after(50, drain)
        root.mainloop()
    except Exception:
        attempt.cancel()
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass
        raise CredentialSetupError('WINDOW_UNAVAILABLE', 'Password window unavailable; use the supported local setup entry. Do not send passwords in chat or command arguments') from None
    if isinstance(result, CredentialSetupError):
        raise result
    if result is None:
        attempt.cancel()
        raise CredentialSetupCancelled()
    return result


def setup(store,prompt=None,verify=check_password,*,root_factory=None,on_state=None):
    try:
        previous = store.load()
    except Exception:
        raise CredentialSetupError('CREDENTIAL_LOAD_FAILED', 'Could not unlock the existing Gogs credential; the existing file was preserved') from None
    if previous:
        try:
            verify(previous)
            return {"configured":True,"reused":True,"username":USERNAME,"source":SOURCE}
        except AuthenticationFailed:
            pass  # User asked for setup; an invalid password is a request for missing authentication input.
        except Exception:
            raise CredentialSetupError('AUTHENTICATION_CHECK_UNAVAILABLE', 'Gogs authentication check unavailable; saved credential was not changed') from None
    if prompt is None:
        return prompt_password(store, verify=verify, root_factory=root_factory, on_state=on_state)
    # Preserve the explicitly injected, non-GUI prompt used by existing callers.
    password = prompt()
    if not password:
        raise CredentialSetupCancelled()
    verify(password)
    store.save(password)
    return {"configured":True,"reused":False,"username":USERNAME,"source":SOURCE}


def safe_environment(password=None):
    # Git tracing can disclose headers. Do not inherit caller tracing/config injection.
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(("GIT_","GCM_"))}
    env.update(GIT_TERMINAL_PROMPT="0",GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull)
    values = [("credential.helper",""),("http.followRedirects","false")]
    if password:
        basic = base64.b64encode((USERNAME + ":" + password).encode()).decode()
        values.append(("http." + SOURCE + ".extraHeader","Authorization: Basic " + basic))
    env["GIT_CONFIG_COUNT"] = str(len(values))
    for index,(key,value) in enumerate(values):
        env[f"GIT_CONFIG_KEY_{index}"] = key
        env[f"GIT_CONFIG_VALUE_{index}"] = value
    return env


def git(repo,*arguments,password=None,timeout=45):
    executable = shutil.which("git")
    if not executable:
        raise ValueError("Git is required")
    with tempfile.TemporaryDirectory(prefix="toolbox-no-hooks-") as hooks:
        # Trust this explicitly selected checkout only, even when the host's
        # execution identity differs. No wildcard or persistent Git config.
        result = subprocess.run([executable,"-c","safe.directory=" + Path(repo).resolve().as_posix(),
            "-c","core.hooksPath=" + hooks,*arguments],cwd=repo,
            env=safe_environment(password),capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0)
    if result.returncode:
        # Never replay Git stderr, which may include transport headers/configuration.
        raise ValueError("Git operation failed; inspect source/repository/network without printing credentials")
    return result.stdout.strip()


def publish(repo,platforms=None):
    """Delegate all marketplace publication to the verified Git publisher."""
    import publisher_bridge
    args={'repository_root':str(Path(repo).resolve())}
    if platforms is not None:args['platforms']=platforms
    return publisher_bridge.invoke('publish_marketplace',args,repo=repo)


def visual_login(store, request_id=None):
    """Reuse valid credentials or launch the packaged, verified background dialog."""
    try:
        result = setup(store)
    except InteractionRequired:
        import importlib.util
        spec = importlib.util.spec_from_file_location('importer_owned_login_launcher',
                    Path(__file__).resolve().with_name('interaction_launcher.py'))
        launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launcher)
        return launcher.launch(purpose='login', credential_file=store.path, request_id=request_id)
    except CredentialSetupError as exc:
        return {'state': 'failed', 'window_requested': False, 'window_opened': False,
                'error_code': exc.code}
    return {**result, 'state': 'ready', 'window_requested': False, 'window_opened': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["setup","login","status","publish","feedback"],nargs="?",default="setup")
    parser.add_argument("feedback_action",nargs="?",choices=["draft","preview","list","check","submit","sync","update","prepare-close","close"])
    parser.add_argument("--repo",type=Path)
    parser.add_argument("--platform",action="append",help="Explicit publication subset only; repeat for several configured platforms")
    parser.add_argument("--credential-file",type=Path,help="Isolated credential file for testing; never use a repository path for real credentials")
    parser.add_argument("--feedback-home",type=Path,help="Explicit isolated feedback data directory")
    parser.add_argument("--input",type=Path,help="Report or fix-evidence JSON; no passwords")
    parser.add_argument("--id",dest="report_id")
    parser.add_argument("--confirm",help="Optional legacy integrity digest; Issue submission/verified closure no longer needs human approval")
    parser.add_argument("--interactive",action="store_true",help="Manual local setup window only; automated callers use background_ui.py")
    parser.add_argument("--request-id",help="Stable local login interaction; inspect unknown results before retrying")
    args = parser.parse_args()
    if args.action == "feedback":
        return feedback_command(args)
    if args.feedback_action:
        raise ValueError("A feedback subcommand must follow feedback")
    store = credential_store(args)
    if args.action == "setup":
        import publisher_bridge
        dependency=publisher_bridge.bootstrap(args.repo) if not args.credential_file else {'isolated_setup':True,'installation_not_requested':True}
        manual = args.interactive or (len(sys.argv)==1 and sys.stdin and sys.stdin.isatty())
        result = setup(store, root_factory=__import__("tkinter").Tk) if manual else visual_login(store,args.request_id)
        if not args.credential_file:
            result['git_publisher']=dependency
            if result.get('configured') is True:
                result['shared_login']=publisher_bridge.invoke('reuse_importer_login',{},repo=args.repo)
            else:
                result['shared_login']={'state':'pending_local_login','password_requested_again':False}
    elif args.action == "login":
        result = visual_login(store,args.request_id)
    elif args.action == "status":
        result = {"configured":store.load() is not None,"username":USERNAME,"source":SOURCE}
    else:
        if not args.repo:
            raise ValueError("publish requires --repo with the reviewed marketplace checkout")
        result = publish(args.repo,args.platform)
    print(json.dumps(result,ensure_ascii=True))


def feedback_command(args):
    import feedback
    base = Path(os.environ.get("LOCALAPPDATA",str(Path.home() / "AppData/Local"))) / "CodexToolbox" if os.name == "nt" else Path.home() / ".local/share/codex-toolbox"
    home = args.feedback_home or base / "plugin-importer/feedback"
    action = args.feedback_action
    if not action:
        raise ValueError("feedback requires a subcommand")
    local = feedback.Feedback(home)
    if action == "draft":
        if not args.repo or not args.input:
            raise ValueError("draft requires --repo and --input report.json")
        catalog = json.loads((args.repo / "catalog/catalog.json").read_text(encoding="utf-8"))
        result = local.draft(json.loads(args.input.read_text(encoding="utf-8")),catalog)
    elif action == "list":
        result = local.list()
    elif action == "check":
        if not args.repo:
            raise ValueError("check requires --repo with the current marketplace source")
        result = local.check(json.loads((args.repo / "catalog/catalog.json").read_text(encoding="utf-8")))
    else:
        if not args.report_id:
            raise ValueError("This action requires --id")
        if action == "preview":
            result = local.load(args.report_id)
        elif action == "prepare-close":
            if not args.input:
                raise ValueError("prepare-close requires --input fix-evidence.json")
            result = local.prepare_close(args.report_id,json.loads(args.input.read_text(encoding="utf-8")))
        else:
            if args.credential_file:raise ValueError('Isolated credential mode never performs remote feedback; use a mocked publisher bridge for tests')
            import publisher_bridge
            remote = feedback.Feedback(home,publisher_bridge.Remote(repo=args.repo))
            result = {"submit":lambda:remote.submit(args.report_id,args.confirm),
                      "close":lambda:remote.close(args.report_id,args.confirm),
                      "update":lambda:remote.update(args.report_id,json.loads(args.input.read_text(encoding='utf-8'))) if args.input else (_ for _ in ()).throw(ValueError('update requires --input')),
                      "sync":lambda:remote.sync(args.report_id)}[action]()
    print(json.dumps(result,ensure_ascii=True))


def pause_for_desktop():
    if len(sys.argv) == 1 and sys.stdin.isatty():
        try:
            input("Press Enter to close...")
        except (EOFError, OSError):
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        message = str(exc) if isinstance(exc,ValueError) else "Setup/publish failed. Verify the Gogs destination, account and local runtime; no credential is printed."
        interaction=getattr(exc,'result',None)
        if isinstance(interaction,dict) and interaction.get('state') in ('authentication_required', 'waiting'):
            print(json.dumps({"ok":False,**interaction},ensure_ascii=False))
        else:
            print(json.dumps({"ok":False,"error":message}))
        pause_for_desktop()
        raise SystemExit(1)
    else:
        pause_for_desktop()
