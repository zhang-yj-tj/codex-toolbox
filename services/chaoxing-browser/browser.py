"""Launch only owned profiles; extract a pinned dependency without running installers."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.request
import re
import uuid

# Import by this file's directory also when loaded for isolated diagnostics.
import importlib.util
_spec = importlib.util.spec_from_file_location("chaoxing_accounts",Path(__file__).with_name("accounts.py"))
_accounts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_accounts)
_session_spec = importlib.util.spec_from_file_location("chaoxing_sessions",Path(__file__).with_name("session_store.py"))
_sessions = importlib.util.module_from_spec(_session_spec)
_session_spec.loader.exec_module(_sessions)

ROOT = Path(__file__).resolve().parent


class Browser:
    def __init__(self, data_dir):
        self.data = Path(data_dir)
        self.children = {}
        self.accounts = _accounts.Accounts(self.data)

    def account_generation(self):
        return self.accounts.generation()

    def node(self):
        node = os.environ.get("CHAOXING_NODE") or shutil.which("node")
        if not node or not Path(node).is_file():
            raise ValueError("Node.js >=20 required; set CHAOXING_NODE to its absolute executable path")
        major = int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"], timeout=10, text=True,
                                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0).strip())
        if major < 20:
            raise ValueError("Node.js >=20 required")
        return node

    def browser_path(self):
        configured = os.environ.get("CHAOXING_BROWSER")
        paths = [configured] if configured else []
        for base in [os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")]:
            if base:
                paths += [str(Path(base) / suffix) for suffix in ["Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"]]
        paths += [shutil.which(n) for n in ["google-chrome", "chromium", "chromium-browser", "microsoft-edge"]]
        if os.name != "nt":
            paths += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
        for path in paths:
            if path and Path(path).is_file():
                return str(Path(path).resolve())
        raise ValueError("Chrome or Edge required; set CHAOXING_BROWSER to its absolute executable path")

    def package(self):
        metadata = json.loads((ROOT / "vendor/playwright.json").read_text())
        archive = ROOT / "vendor/playwright-core.tgz"
        if hashlib.sha256(archive.read_bytes()).hexdigest() != metadata["sha256"]:
            raise ValueError("Bundled Playwright digest mismatch")
        dest = self.data / "dependencies" / metadata["sha256"]
        marker = dest / ".complete"
        if not marker.exists():
            dest.mkdir(parents=True, exist_ok=True)
            with tarfile.open(archive, "r:gz") as tar:
                members = tar.getmembers()
                if len(members) > 1000 or sum(m.size for m in members) > 64 * 1024 * 1024:
                    raise ValueError("Dependency archive exceeds limits")
                for member in members:
                    parts = Path(member.name).parts
                    if not parts or parts[0] != "package" or member.issym() or member.islnk() or not (member.isdir() or member.isfile()):
                        raise ValueError("Unsafe dependency entry")
                    target = (dest / member.name).resolve()
                    if not target.is_relative_to(dest.resolve()):
                        raise ValueError("Dependency path escape")
                    if member.isfile():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(tar.extractfile(member).read())
                marker.write_text(metadata["version"])
        return dest / "package/index.js"

    def endpoint(self, role):
        if role not in {"teacher","student"}:
            raise ValueError("Unknown role")
        generation = self.accounts.ready()
        mode = self._mode_state()["generations"].get(generation,{})
        if mode.get("pending"):
            raise ValueError("BROWSER_MODE_PENDING: retry the original set_browser_mode request_id")
        try:
            endpoint = self._endpoint(generation)
        except ValueError:
            if not self.accounts.profile(generation).exists():
                raise ValueError("LOGIN_REQUIRED: interaction_required=true; call login to open the shared authentication window when ready") from None
            self._open(generation,"background")
            return self._endpoint(generation)
        if mode.get("ready") is False:
            if mode.get("mode") == "visible":
                raise ValueError("LOGIN_REQUIRED: interaction_required=true; call login to resume the unfinished authentication window when ready")
            self._open(generation,"background")
            endpoint = self._endpoint(generation)
        return endpoint

    def _endpoint(self, generation):
        receipt = self.accounts.profile(generation) / "DevToolsActivePort"
        try:
            lines = receipt.read_text().splitlines()
            port = int(lines[0])
            if not 1 <= port <= 65535 or not lines[1].startswith("/devtools/browser/"):
                raise ValueError()
            url = f"http://127.0.0.1:{port}"
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url + "/json/version", timeout=2) as response:
                version = json.load(response)
            if version["webSocketDebuggerUrl"] != f"ws://127.0.0.1:{port}{lines[1]}":
                raise ValueError()
            return url
        except (OSError, ValueError, KeyError, IndexError):
            raise ValueError("Shared browser is not running; call login from either role") from None

    def login(self, role):
        if role not in {"teacher","student"}:
            raise ValueError("Unknown role")
        generation = self.accounts.ready()
        # Try current-session recovery without showing a window. A request to
        # ensure login is not a request to reopen an already authenticated UI.
        try:
            endpoint = self._endpoint(generation)
        except ValueError:
            endpoint = None
            if self.accounts.profile(generation).exists() and not self._mode_state()["generations"].get(generation,{}).get("pending"):
                self._open(generation,"background")
                endpoint = self._endpoint(generation)
        if endpoint:
            details = self._bridge({"role":role,"operation":"account_status","args":{},"endpoint":endpoint})
            if details.get("login_state") == "session_present" and not self._mode_state()["generations"].get(generation,{}).get("pending"):
                self.maintain_background()
                mode = self._mode_state()["generations"].get(generation,{})
                return {"opened":False,"account_scope":"shared","account_generation":generation,
                        "browser_mode":mode.get("mode","unknown"),"login_state":"session_present",
                        "message":"Existing shared login reused without opening an authentication window"}
        pending = self._mode_state()["generations"].get(generation,{}).get("pending")
        request_id = pending if pending and pending.startswith("login-") else "login-" + uuid.uuid4().hex
        result = self.set_browser_mode(role,"visible",request_id)
        return {**result,"login_state":"login_required","interaction_required":True,"login_tool":"login"}

    def _mode_state(self):
        path = self.data / "browser-modes.json"
        if not path.exists():
            return {"schema":1,"generations":{},"requests":{}}
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            if state["schema"] != 1 or not isinstance(state["generations"],dict) or not isinstance(state["requests"],dict):
                raise ValueError()
            return state
        except (OSError,ValueError,KeyError,TypeError):
            raise ValueError("Browser mode state is unreadable; preserve it instead of resetting the session") from None

    def _save_modes(self, state):
        fd, temporary = tempfile.mkstemp(prefix=".mode-",dir=self.data)
        try:
            with os.fdopen(fd,"w",encoding="utf-8") as stream:
                json.dump(state,stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary,self.data / "browser-modes.json")
        finally:
            if Path(temporary).exists():
                Path(temporary).unlink()

    def _checkpoint(self, generation, endpoint, page_id=None):
        session = self._bridge({"role":"student","operation":"capture_session","args":{"page_id":page_id} if page_id else {},"endpoint":endpoint})
        _sessions.SessionStore(self.data,generation).save(session)

    def _wait_closed(self, generation):
        for _ in range(80):
            try:
                self._endpoint(generation)
            except ValueError:
                child = self.children.get(generation)
                if child is not None:
                    try:
                        child.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        raise ValueError("BROWSER_MODE_PENDING: browser has not exited; retry the same request_id") from None
                return
            time.sleep(.1)
        raise ValueError("BROWSER_MODE_PENDING: browser has not closed; retry the same request_id")

    def maintain_background(self):
        """Called under the service lock; never interrupts an in-flight edit."""
        generation = self.accounts.ready()
        state = self._mode_state()
        current = state["generations"].get(generation,{})
        pending = current.get("pending")
        if pending:
            # Resume only OUR own durable transition. Do not take over a user's
            # pending manual-mode or account request.
            if pending.startswith("auto-background-"):
                return self.set_browser_mode("student","background",pending)
            return {"changed":False}
        if current.get("mode") != "visible" or current.get("purpose","authentication") == "manual":
            return {"changed":False}
        try:
            endpoint = self._endpoint(generation)
        except ValueError:
            return {"changed":False}
        details = self._bridge({"role":"student","operation":"account_status","args":{},"endpoint":endpoint})
        if details.get("login_state") != "session_present" or details.get("human_input_required"):
            return {"changed":False}
        return self.set_browser_mode("student","background","auto-background-" + uuid.uuid4().hex)

    def set_browser_mode(self, role, mode, request_id, purpose="authentication"):
        if role not in {"teacher","student"} or mode not in {"visible","background"}:
            raise ValueError("Choose visible or background browser mode")
        if not isinstance(request_id,str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}",request_id):
            raise ValueError("set_browser_mode requires a stable request_id of 8-128 letters, digits, underscore or hyphen")
        if purpose not in {"authentication","manual"}:
            raise ValueError("Visible mode purpose must be authentication or explicit manual interaction")
        generation = self.accounts.ready()
        state = self._mode_state()
        previous = state["requests"].get(request_id)
        if previous:
            if previous["generation"] != generation or previous["mode"] != mode or previous.get("purpose","authentication") != purpose:
                raise ValueError("Browser mode request belongs to another account session or mode")
            if previous["result"] is not None:
                return {**previous["result"],"replayed":True}
        current = state["generations"].setdefault(generation,{"mode":"unknown","pending":None})
        if current["pending"] not in {None,request_id}:
            raise ValueError("BROWSER_MODE_PENDING: retry the original set_browser_mode request_id")
        if mode == "background" and not self.accounts.profile(generation).exists():
            raise ValueError("LOGIN_REQUIRED: interaction_required=true; call login before switching to background")
        if mode == "visible" and purpose == "authentication" and not previous:
            try:
                active = self._endpoint(generation)
            except ValueError:
                active = None
            if active:
                details = self._bridge({"role":role,"operation":"account_status","args":{},"endpoint":active})
                if details.get("login_state") == "session_present" and not details.get("human_input_required"):
                    raise ValueError("AUTHENTICATION_NOT_REQUIRED: reuse the background session; visible manual interaction requires an explicit user request and purpose=manual")
        record = previous or {"generation":generation,"mode":mode,"purpose":purpose,"phase":"prepare","result":None}
        state["requests"][request_id] = record
        current["pending"] = request_id
        current["purpose"] = purpose if mode == "visible" else None
        self._save_modes(state)
        try:
            endpoint = self._endpoint(generation)
        except ValueError:
            endpoint = None
        if endpoint and record["phase"] == "prepare" and current["mode"] != mode:
            # Persist even session-only cookies BEFORE closing the same profile.
            self._checkpoint(generation,endpoint)
            record["phase"] = "closing"
            self._save_modes(state)
        if record["phase"] == "closing":
            if endpoint:
                self._bridge({"role":role,"operation":"suspend_shared_browser","args":{},"endpoint":endpoint})
            self._wait_closed(generation)
            record["phase"] = "opening"
            self._save_modes(state)
        opened = self._open(generation,mode)
        # _open updates the actual mode; reload instead of overwriting it.
        state = self._mode_state()
        state["generations"][generation]["pending"] = None
        result = {**opened,"browser_mode":mode,"request_id":request_id,"replayed":False}
        if mode == "visible":
            result["window_activation"] = "The system browser may activate on launch; no explicit focus request is made."
        state["requests"][request_id]["result"] = result
        self._save_modes(state)
        return result

    def _open(self, generation, mode="background"):
        # Validate the complete runtime before opening any window.
        self.node()
        self.package()
        try:
            endpoint = self._endpoint(generation)
        except ValueError:
            endpoint = None
        state = self._mode_state()
        current = state["generations"].setdefault(generation,{"mode":"unknown","pending":None})
        if endpoint:
            if current.get("ready") is False:
                self._restore(generation,endpoint)
            return {"opened":False,"account_scope":"shared","account_generation":generation,
                    "browser_mode":current["mode"],
                    "message":"Existing shared browser available to teacher and student tools"}
        profile = self.accounts.profile(generation).resolve()
        profile.mkdir(parents=True, exist_ok=True)
        recovery = _sessions.SessionStore(self.data,generation).load()
        current.update(mode=mode,ready=False,purpose=(current.get("purpose") or "authentication") if mode == "visible" else None)
        self._save_modes(state)  # Startup/restore can be resumed after service restart.
        child = self.children.get(generation)
        if child is None or child.poll() is not None:
            self.children[generation] = subprocess.Popen([self.browser_path(), "--remote-debugging-port=0",
                "--remote-debugging-address=127.0.0.1", "--user-data-dir=" + str(profile),
                "--no-first-run", "--no-default-browser-check", "--disable-session-crashed-bubble",
                *(["--headless=new","--window-size=1440,1000"] if mode == "background" else []),
                "about:blank"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        for _ in range(80):
            try:
                endpoint = self._endpoint(generation)
            except ValueError:
                time.sleep(.1)
                continue
            self._restore(generation,endpoint,recovery)
            return {"opened":True,"account_scope":"shared","account_generation":generation,
                    "browser_mode":mode,"message":"Shared account browser ready; complete authentication in visible mode when required"}
        raise ValueError("Isolated browser did not expose its loopback debugging endpoint")

    def _restore(self, generation, endpoint, recovery=None):
        recovery = recovery if recovery is not None else _sessions.SessionStore(self.data,generation).load()
        self._bridge({"role":"student","operation":"restore_session",
                      "args":{"session":recovery or {}},"endpoint":endpoint})
        state = self._mode_state()
        state["generations"][generation]["ready"] = True
        self._save_modes(state)

    def account_status(self):
        state = self.accounts.load()
        result = {"account_scope":"shared","account_generation":state["generation"],
                  "transition_pending":bool(state["pending"]),"browser_running":False,
                  "login_state":"browser_closed"}
        mode = self._mode_state()["generations"].get(state["generation"],{})
        result.update(browser_mode=mode.get("mode","unknown"),mode_transition_pending=bool(mode.get("pending")),
                      foreground_purpose=mode.get("purpose"),automatic_background=True,
                      pending_mode_request_id=mode.get("pending"),
                      pending_browser_mode=self._mode_state()["requests"].get(mode.get("pending"),{}).get("mode"),
                      can_resume_background=self.accounts.profile(state["generation"]).exists())
        if state["pending"]:
            return {**result,"pending_request_id":state["pending"]}
        try:
            endpoint = self._endpoint(state["generation"])
        except ValueError:
            if not result["can_resume_background"]:
                result.update(interaction_required=True,login_tool="login")
            return result
        details = self._bridge({"role":"student","operation":"account_status","args":{},"endpoint":endpoint})
        if details.get("login_state") == "login_required":
            result.update(interaction_required=True,login_tool="login")
        else:
            result["interaction_required"] = False
        if details.get("page_recovery_required"):
            # Do not replace the existing tab/storage checkpoint with an empty
            # tab list before the next explicit read recovers a page.
            result["session_checkpoint_saved"] = False
        elif details.get("login_state") == "session_present" and not mode.get("pending"):
            try:
                self._checkpoint(state["generation"],endpoint)
                result["session_checkpoint_saved"] = True
            except (OSError,ValueError):
                result["session_checkpoint_saved"] = False
        return {**result,**details,"browser_running":True}

    def account_action(self, role, action, request_id):
        if role not in {"teacher","student"}:
            raise ValueError("Unknown role")
        record = self.accounts.begin(action,request_id)
        if record["result"] is not None:
            return {**record["result"],"replayed":True}
        try:
            endpoint = self._endpoint(record["old_generation"])
        except ValueError:
            endpoint = None
        if endpoint:
            self._bridge({"role":role,"operation":"close_shared_browser","args":{},"endpoint":endpoint})
            for _ in range(40):
                try:
                    self._endpoint(record["old_generation"])
                except ValueError:
                    break
                time.sleep(.1)
            else:
                raise ValueError("ACCOUNT_CHANGE_PENDING: shared browser has not closed; retry the same request_id")
        result = {"account_scope":"shared","account_generation":record["generation"],
                  "request_id":request_id,"action":action,"replayed":False,
                  "login_state":"browser_closed","previous_session_disconnected":True}
        old_session = _sessions.SessionStore(self.data,record["old_generation"])
        if old_session.path.exists():
            old_session.save({"cookies":[],"tabs":[]})  # Keep the receipt, revoke its recovery payload.
        if action == "relogin":
            result.update(self._open(record["generation"],"visible"))
            result.update(login_state="login_required",interaction_required=True,login_tool="login",
                          window_activation="The system browser may activate on launch; no explicit focus request is made.")
        return self.accounts.finish(request_id,result)

    def call(self, role, operation, args):
        generation = self.accounts.ready()
        self.maintain_background()
        endpoint = self.endpoint(role)
        mode = self._mode_state()["generations"].get(generation,{})
        request = {"role":role,"operation":operation,"args":args,"endpoint":endpoint,"browser_mode":mode.get("mode")}
        result = self._bridge(request)
        if isinstance(result,dict):
            result["account_generation"] = generation
            if operation in {"inspect","browse","verify"}:
                try:
                    self._checkpoint(generation,request["endpoint"],result.get("page_id"))
                    result["session_checkpoint_saved"] = True
                except (OSError,ValueError):
                    result["session_checkpoint_saved"] = False
        return result

    def _bridge(self, request):
        try:
            process = subprocess.run([self.node(), str(ROOT / "bridge.cjs"), str(self.package())],
                input=json.dumps(request), capture_output=True, encoding="utf-8", timeout=80,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except subprocess.TimeoutExpired:
            raise ValueError("BROWSER_TIMEOUT: bridge timed out; inspect actual state before retrying, login expiry is not assumed") from None
        try:
            result = json.loads(process.stdout)
        except (ValueError, TypeError):
            raise ValueError("BRIDGE_PROTOCOL_ERROR: bridge returned no valid JSON; raw stderr was not exposed") from None
        if not isinstance(result, dict):
            raise ValueError("BRIDGE_PROTOCOL_ERROR: bridge returned an invalid response")
        if process.returncode or not result.get("ok"):
            messages = {
                "LOGIN_REQUIRED":"interaction_required=true; role browser requires authentication. Call login to open or resume its shared login window when ready",
                "PAGE_NOT_READY":"Frames are still navigating; retry the read after the page settles",
                "PAGE_TIMEOUT":"Page/navigation timed out; login expiry is not assumed",
                "PAGE_SELECTION_REQUIRED":"Multiple owned tabs are present; use list_pages then pass page_id",
                "PAGE_NOT_FOUND":"Selected page is no longer present; list owned pages again",
                "PAGE_REQUIRED":"No owned Chaoxing page; use list_courses or browse with a recognized URL in the background browser first",
                "PAGE_RECOVERY_FAILED":"The shared background browser could not create a read page; check account_status and list_pages",
                "BROWSER_CONNECTION_FAILED":"Could not connect to the owned browser; check account_status before retrying",
                "BROWSER_CONTEXT_UNAVAILABLE":"The owned browser has no accessible shared context; check account_status",
                "RENDER_TIMEOUT":"Selected page rendering timed out; fonts or renderer may be pending, login expiry is not assumed",
                "IMAGE_NOT_LOADED":"Observed image has not loaded; no image content was invented",
                "IMAGE_FORMAT_UNSUPPORTED":"Source bytes are not a supported image; no potentially occluded page crop was substituted",
                "RESOURCE_NOT_FOUND":"Resource is no longer on the selected page/account; inspect again",
                "RESOURCE_TOO_LARGE":"Observed resource exceeds the bounded read/capture limit",
                "RESOURCE_ORIGIN_UNSUPPORTED":"Resource origin is outside the inspected HTTPS provider scope",
                "RESOURCE_METADATA_INVALID":"Native attachment metadata did not match the observed object",
                "RESOURCE_HTTP_ERROR":"Observed resource could not be read; redirects, TLS, status or network require inspection",
                "RESOURCE_ENCODING_UNSUPPORTED":"Text resource is not UTF-8; no text encoding was guessed",
                "NAVIGATION_NOT_FOUND":"Native course navigation was not found; inspect the page or provide its read-page URL",
                "NAVIGATION_AMBIGUOUS":"Multiple native navigation targets match; inspect the page instead of guessing",
                "NAVIGATION_NOT_READY":"Requested list did not become readable; inspect the page, login expiry is not assumed",
                "NAVIGATION_FAILED":"Read-page navigation failed; inspect actual browser state, login expiry is not assumed",
                "NAVIGATION_HTTP_ERROR":"The provider rejected the requested read page; login expiry is not assumed",
                "NAVIGATION_TARGET_UNSUPPORTED":"Navigation left the supported Chaoxing HTTPS pages",
                "UNSUPPORTED_VIEW":"Unsupported view for this role",
                "UNSUPPORTED_URL":"Only recognized read-page HTTPS Chaoxing URLs are accepted",
                "UNSUPPORTED_PAGE":"Browser operation failed on the current page; inspect its template and role browser"
            }
            code = result.get("code") if result.get("code") in messages else "UNSUPPORTED_PAGE"
            raise ValueError(code + ": " + messages[code])
        return result["result"]
