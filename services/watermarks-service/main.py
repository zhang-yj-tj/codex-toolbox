"""Managed, authenticated loopback wrapper for the pinned upstream cleaner."""
from pathlib import Path
import argparse
import hmac
import json
import os
import secrets
import sys
import tempfile
import threading
from urllib.parse import urlsplit

VERSION = "0.1.0"
SERVICE = "watermarks-service"


def default_home():
    if os.environ.get("TOOLBOX_HOME"):
        return Path(os.environ["TOOLBOX_HOME"]).expanduser().resolve()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "CodexToolbox"
    return Path.home() / ".local/share/codex-toolbox"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-file", type=Path)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--instance", default=None)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args(argv)
    scorer = os.environ.get("WATERMARKS_SYNTHID_SCORER_URL", "")
    if scorer:
        parsed = urlsplit(scorer)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
                or parsed.query or parsed.fragment
                or (parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"})):
            raise ValueError("WATERMARKS_SYNTHID_SCORER_URL must use HTTPS for a remote host, without embedded credentials")
    runtime_file = args.runtime_file or default_home() / "run" / SERVICE / "runtime.json"
    data_dir = args.data_dir or default_home() / "data" / SERVICE
    instance = args.instance or secrets.token_hex(16)
    data_dir.mkdir(parents=True, exist_ok=True)
    runtime_file.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)

    sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
    import server as upstream
    upstream.API_KEY = token
    upstream.VERSION = VERSION

    class Handler(upstream.Handler):
        server_version = "watermarks-service/" + VERSION

        def log_message(self, *unused):
            pass  # No content, request headers or credentials in the log.

        def _authorized(self):
            return hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token)

        def do_GET(self):
            if not self._authorized():
                return self._respond(401, {"ok": False, "error": "unauthorized"})
            if urlsplit(self.path).path == "/health":
                return self._respond(200, {"ok": True, "service": SERVICE, "version": VERSION,
                                          "instance": instance, "upstream_version": "0.7.0"})
            # The upstream OpenAPI includes generation and rewrite operations
            # outside this build. Do not advertise that inaccurate contract.
            if urlsplit(self.path).path != "/capabilities":
                return self._respond(404, {"ok": False, "error": "not_found"})
            capabilities = upstream.capabilities()
            capabilities.pop("text_generators", None)
            return self._respond(200, {"ok": True, **capabilities,
                                      "text_rewrite_executor": "codex-skill"})

        def do_POST(self):
            if not self._authorized():
                return self._respond(401, {"ok": False, "error": "unauthorized"})
            path = urlsplit(self.path).path
            if path == "/shutdown":
                self._respond(200, {"stopping": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if path not in {"/inspect", "/detect", "/clean", "/inspect/batch", "/detect/batch", "/clean/batch"}:
                return self._respond(404, {"ok": False, "error": "not_found"})
            super().do_POST()

    httpd = upstream.ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    httpd.daemon_threads = True
    fd, temporary = tempfile.mkstemp(prefix=".runtime-", dir=runtime_file.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"service": SERVICE, "version": VERSION, "instance": instance,
                       "pid": os.getpid(), "port": httpd.server_port, "token": token}, stream)
        os.chmod(temporary, 0o600)
        os.replace(temporary, runtime_file)
        print(f"Watermarks service {VERSION}: http://127.0.0.1:{httpd.server_port} (authenticated)", flush=True)
        httpd.serve_forever(poll_interval=0.05)
    finally:
        httpd.server_close()
        if os.path.exists(temporary):
            os.unlink(temporary)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        print(f"Watermarks service startup failed: {exc}", file=sys.stderr)
        if len(sys.argv) == 1 and sys.stdin.isatty():
            input("Press Enter to close...")
        raise SystemExit(1)
