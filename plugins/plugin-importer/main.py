"""Windows onboarding and fixed-destination Gogs publishing; Python stdlib only."""
from pathlib import Path
import argparse
import base64
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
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

    def save(self,password):
        data = b"CTB1" + protect(json.dumps({"source":SOURCE,"username":USERNAME,"password":password}).encode())
        self.path.parent.mkdir(parents=True,exist_ok=True)
        fd,temporary = tempfile.mkstemp(prefix=".gogs-",dir=self.path.parent)
        try:
            with os.fdopen(fd,"wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary,self.path)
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


def prompt_password():
    try:
        import tkinter as tk
        from tkinter import simpledialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost",True)
        try:
            password = simpledialog.askstring("Gogs 首次凭据设置",
                f"市场：{SOURCE}\n用户名：{USERNAME}\n请输入密码（加密保存在本机，后续自动复用）：",show="*",parent=root)
        finally:
            root.destroy()
    except Exception:
        raise ValueError("Password window unavailable; run main.py setup interactively in Windows. Do not send passwords in chat or command arguments") from None
    if not password:
        raise ValueError("Credential setup cancelled; nothing was saved")
    return password


def setup(store,prompt=prompt_password,verify=check_password):
    previous = store.load()
    if previous:
        try:
            verify(previous)
            return {"configured":True,"reused":True,"username":USERNAME,"source":SOURCE}
        except AuthenticationFailed:
            pass  # User asked for setup; an invalid password is a request for missing authentication input.
    password = prompt()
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
            env=safe_environment(password),capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=timeout)
    if result.returncode:
        # Never replay Git stderr, which may include transport headers/configuration.
        raise ValueError("Git operation failed; inspect source/repository/network without printing credentials")
    return result.stdout.strip()


def publish(repo,store):
    repo = Path(repo).resolve()
    top = Path(git(repo,"rev-parse","--show-toplevel")).resolve()
    if top != repo:
        raise ValueError("Pass the actual marketplace repository root")
    catalog = json.loads((repo / "catalog/catalog.json").read_text(encoding="utf-8"))
    if catalog.get("marketplace_source") != SOURCE or catalog.get("marketplace") != "codex-toolbox":
        raise ValueError("Catalog must point to the fixed self-hosted Gogs marketplace")
    for args in [("remote","get-url","origin"),("remote","get-url","--push","origin")]:
        if git(repo,*args) != SOURCE:
            raise ValueError("Origin fetch/push must match the fixed Gogs URL; do not publish to GitHub")
    if git(repo,"status","--porcelain"):
        raise ValueError("Commit reviewed changes before publishing")
    branch = git(repo,"branch","--show-current")
    if branch != BRANCH:
        raise ValueError("Publish the reviewed main branch only")
    head = git(repo,"rev-parse","HEAD")
    def remote_head():
        lines = git(repo,"ls-remote",SOURCE,"refs/heads/main").split()
        if len(lines) != 2:
            raise ValueError("Expected existing Gogs main branch")
        return lines[0]
    if remote_head() == head:
        return {"published":True,"changed":False,"commit":head,"source":SOURCE}
    password = store.load()
    if not password:
        raise ValueError("Run setup first; it asks for the password once and saves it encrypted")
    check_password(password)
    # No force and no push --all/tags. A non-fast-forward is refused by Gogs.
    failed = False
    try:
        git(repo,"push",SOURCE,"HEAD:refs/heads/main",password=password,timeout=120)
    except (ValueError,subprocess.TimeoutExpired):
        failed = True
    try:
        verified = remote_head() == head
    except (ValueError,subprocess.TimeoutExpired):
        verified = False
    if not verified:
        raise ValueError("Publication not verified. Re-read Gogs main before retrying; do not assume a timeout means failure")
    return {"published":True,"changed":True,"commit":head,"source":SOURCE,"reconciled_after_transport_error":failed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["setup","status","publish","feedback"],nargs="?",default="setup")
    parser.add_argument("feedback_action",nargs="?",choices=["draft","preview","list","check","submit","sync","update","prepare-close","close"])
    parser.add_argument("--repo",type=Path)
    parser.add_argument("--credential-file",type=Path,help="Isolated credential file for testing; never use a repository path for real credentials")
    parser.add_argument("--feedback-home",type=Path,help="Explicit isolated feedback data directory")
    parser.add_argument("--input",type=Path,help="Report or fix-evidence JSON; no passwords")
    parser.add_argument("--id",dest="report_id")
    parser.add_argument("--confirm",help="Optional legacy integrity digest; Issue submission/verified closure no longer needs human approval")
    args = parser.parse_args()
    if args.action == "feedback":
        return feedback_command(args)
    if args.feedback_action:
        raise ValueError("A feedback subcommand must follow feedback")
    store = credential_store(args)
    if args.action == "setup":
        import publisher_bridge
        dependency=publisher_bridge.bootstrap(args.repo) if not args.credential_file else {'isolated_setup':True,'installation_not_requested':True}
        result = setup(store)
        if not args.credential_file:
            result['git_publisher']=dependency;result['shared_login']=publisher_bridge.invoke('reuse_importer_login',{},repo=args.repo)
    elif args.action == "status":
        result = {"configured":store.load() is not None,"username":USERNAME,"source":SOURCE}
    else:
        if not args.repo:
            raise ValueError("publish requires --repo with the reviewed marketplace checkout")
        import publisher_bridge
        result = publisher_bridge.invoke('publish_marketplace',{'repository_root':str(args.repo.resolve())},repo=args.repo)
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
        print(json.dumps({"ok":False,"error":message}))
        pause_for_desktop()
        raise SystemExit(1)
    else:
        pause_for_desktop()
