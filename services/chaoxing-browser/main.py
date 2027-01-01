"""Authenticated, loopback-only Chaoxing role browser companion service."""
from pathlib import Path
import argparse
import hmac
import importlib.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import secrets
import tempfile
import threading

from browser import Browser, RosterPageRefusal, PLAYER_OPERATIONS, bridge_budget, player_arguments, _credentials
from core import Engine, VERSION
_stage_spec = importlib.util.spec_from_file_location("chaoxing_service_resource_stage", Path(__file__).with_name("resource_stage.py"))
_stage = importlib.util.module_from_spec(_stage_spec)
_stage_spec.loader.exec_module(_stage)
DOWNLOAD_LIMIT, download_arguments, download_status_arguments = _stage.DOWNLOAD_LIMIT, _stage.download_arguments, _stage.download_status_arguments

SERVICE = "chaoxing-browser"


def client_error(exc):
    # A roster shape is already reduced to a closed vocabulary and bounded
    # counters. Keep its complete tail (row identities remain unverified).
    if type(exc) is RosterPageRefusal:
        return exc.wire_message[:1024]
    return str(exc)[:500]


def background_tick(engine):
    if not engine.lock.acquire(blocking=False):
        return
    try:
        engine.browser.maintain_background()
    except (ValueError,OSError):
        # Durable mode state exposes a pending request for recovery. Do not
        # log cookies/URLs or reset the account when a background tick fails.
        pass
    finally:
        engine.lock.release()


def acquire_lease(data):
    stream = (data / ".service.lock").open("a+b")
    stream.seek(0,2)
    if stream.tell() == 0:
        stream.write(b"0")
        stream.flush()
    stream.seek(0)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(stream,fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        stream.close()
        raise ValueError("Another Chaoxing service owns this data directory") from None
    return stream


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-file", type=Path)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--instance")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args(argv)
    default = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "CodexToolbox" if os.name == "nt" else Path.home() / ".local/share/codex-toolbox"
    home = Path(os.environ.get("TOOLBOX_HOME", str(default)))
    data = args.data_dir or home / "data" / SERVICE
    runtime = args.runtime_file or home / "run" / SERVICE / "runtime.json"
    data.mkdir(parents=True, exist_ok=True)
    runtime.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        data.chmod(0o700)
        runtime.parent.chmod(0o700)
    lease = acquire_lease(data)
    engine = Engine(data, Browser(data))
    monitor_stop = threading.Event()
    def monitor():
        while not monitor_stop.wait(2):
            background_tick(engine)
    threading.Thread(target=monitor,daemon=True).start()
    token, instance = secrets.token_urlsafe(32), args.instance or secrets.token_hex(16)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *unused):
            pass

        def send_json(self, status, value):
            body = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            # No cookies, CORS, browser login endpoints or secrets in query strings.
            return hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token)

        def do_GET(self):
            if not self.authorized():
                return self.send_json(401, {"error":"unauthorized"})
            if self.path != "/health":
                return self.send_json(404, {"error":"not_found"})
            self.send_json(200, {"service":SERVICE,"version":VERSION,"instance":instance,"ok":True,
                                 "local_login_window":os.name=="nt","account_scope":"shared","background_browser":True,"automatic_background":True,"page_resources":True,"source_images":True,"native_teacher_review":True,"quiet_browser":True,"empty_page_recovery":True,
                                 "official_site_families":["chaoxing.com","xuexitong.com"],
                                 "student_list_navigation":True,"student_chapter_player_binding":True,"student_chapter_alternate_line":True,"student_chapter_media_network":True,"student_resource_download":True,"student_resource_request_binding":True,"student_resource_download_max_bytes":DOWNLOAD_LIMIT,
                                 "teacher_course_navigation":True,"teacher_assignment_navigation":True,
                                 "assignment_menu_read":True,"assignment_menu_replay":True,"assignment_menu_evidence":True,"bound_course_shell":True,"bound_course_diagnostic":True,"independent_course_page":True,"native_teacher_course_page":True,"independent_teacher_portal":True,
                                 "answer_snapshot_retirement":True,"answer_snapshot_audit":True,"native_review_readonly":True,"native_review_dynamic_readonly":True,"native_review_class_readonly":True,"native_review_class_option_readonly":True,"native_review_roster_only":True,"native_review_roster_readonly":True,"native_review_grade":True,"native_assignment_class_filter":True})

        def do_POST(self):
            if not self.authorized():
                return self.send_json(401, {"error":"unauthorized"})
            if self.path == "/shutdown":
                self.send_json(200,{"stopping":True})
                threading.Thread(target=self.server.shutdown,daemon=True).start()
                return
            if self.path != "/call":
                return self.send_json(404,{"error":"not_found"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2 * 1024 * 1024:
                    raise ValueError("Request body limit exceeded")
                body = json.loads(self.rfile.read(length))
                role, operation, arguments = body["role"], body["operation"], body.get("arguments", {})
                if role not in {"teacher", "student"} or not isinstance(arguments, dict):
                    raise ValueError("Invalid role or arguments")
                if operation in PLAYER_OPERATIONS:
                    if set(body) != {"role", "operation", "arguments"}:
                        raise ValueError("VIDEO_ARGUMENTS: unexpected request fields")
                    player_arguments(role, operation, arguments)
                if operation == "download_resource":
                    if set(body) != {"role", "operation", "arguments"}:
                        raise ValueError("RESOURCE_DOWNLOAD_ARGUMENTS: unexpected request fields")
                    download_arguments(role, arguments)
                if operation == "download_status":
                    if set(body) != {"role", "operation", "arguments"}:
                        raise ValueError("RESOURCE_DOWNLOAD_ARGUMENTS: unexpected request fields")
                    download_status_arguments(role, arguments)
                # Serialize both roles and account switching against every write.
                with engine.lock, bridge_budget(operation):
                    if operation in ("login","open_login_window"):
                        if set(body)!={"role","operation","arguments"} or arguments:
                            raise ValueError("LOCAL_LOGIN_ARGUMENTS_REFUSED")
                        result = engine.browser.login(role) if operation=="login" else _credentials.launch(engine,role)
                    elif operation == "retire_answer_snapshots":
                        if set(body) != {"role","operation","arguments"}:
                            raise ValueError("SNAPSHOT_AUDIT_SCOPE_INVALID")
                        result = engine.browser.retire_answer_snapshots(role,arguments)
                    elif operation == "audit_answer_snapshots":
                        if set(body) != {"role","operation","arguments"}:
                            raise ValueError("SNAPSHOT_AUDIT_SCOPE_INVALID")
                        result = engine.browser.audit_answer_snapshots(role,arguments)
                    elif operation == "account_status":
                        result = engine.browser.account_status()
                    elif operation == "set_browser_mode":
                        result = engine.browser.set_browser_mode(role,arguments.get("mode"),arguments.get("request_id"),arguments.get("purpose","authentication"))
                    elif operation in {"logout","relogin"}:
                        result = engine.account(role,operation,arguments)
                    elif operation == "inspect":
                        result = engine.snapshot(role,arguments)
                    elif operation in {"prepare", "execute", "reconcile"}:
                        result = getattr(engine, operation)(role, arguments)
                    elif operation=="browse" and arguments.get("view")=="review_native_grade":
                        result = engine.open_native_review(role,arguments)
                    elif operation in PLAYER_OPERATIONS or operation in {"browse", "screenshot", "list_pages", "read_resource", "download_resource", "download_status"}:
                        result = engine.browser.call(role, operation, arguments)
                    else:
                        raise ValueError("Unknown operation")
                self.send_json(200, {"ok":True,"result":result})
            except (ValueError, KeyError, TypeError) as exc:
                self.send_json(400, {"ok":False,"error":client_error(exc)})
            except Exception:
                self.send_json(500, {"ok":False,"error":"Service operation failed; no automatic retry"})

    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    httpd.daemon_threads = True
    fd, temporary = tempfile.mkstemp(prefix=".runtime-",dir=runtime.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as stream:
            json.dump({"service":SERVICE,"version":VERSION,"instance":instance,"pid":os.getpid(),
                       "port":httpd.server_address[1],"token":token},stream)
        os.replace(temporary,runtime)
        print(f"{SERVICE} {VERSION} listening on 127.0.0.1:{httpd.server_address[1]}",flush=True)
        httpd.serve_forever(poll_interval=.1)
    finally:
        monitor_stop.set()
        httpd.server_close()
        if Path(temporary).exists():
            Path(temporary).unlink()
        try:
            if json.loads(runtime.read_text())["instance"] == instance:
                runtime.unlink()
        except (OSError, ValueError, KeyError):
            pass
        lease.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Startup failed: {type(exc).__name__}. Check writable data directory and configuration.",flush=True)
        if os.isatty(0):
            input("Press Enter to close...")
        raise SystemExit(1)
