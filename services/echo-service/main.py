"""Read-only demo companion service; loopback only, per-instance bearer credential."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import argparse
import hmac
import json
import os
import secrets
import tempfile
import threading

VERSION = "0.1.0"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime-file", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--instance", required=True)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    args.data_dir.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *unused):
            pass  # never log Authorization or user data

        def reply(self, status, body):
            payload = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def allowed(self):
            return hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token)

        def do_GET(self):
            if not self.allowed():
                return self.reply(401, {"error": "authentication_required"})
            if self.path == "/health":
                return self.reply(200, {"service": "echo-service", "version": VERSION, "instance": args.instance})
            if self.path == "/message":
                return self.reply(200, {"message": "Hello from your companion service", "version": VERSION})
            self.reply(404, {"error": "not_found"})

        def do_POST(self):
            if not self.allowed():
                return self.reply(401, {"error": "authentication_required"})
            if self.path != "/shutdown":
                return self.reply(404, {"error": "not_found"})
            self.reply(200, {"stopping": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    args.runtime_file.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=args.runtime_file.parent, prefix=".runtime-")
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump({"service": "echo-service", "version": VERSION, "instance": args.instance,
                   "pid": os.getpid(), "port": server.server_port, "token": token}, stream)
    os.replace(temporary, args.runtime_file)
    try:
        server.serve_forever(poll_interval=0.05)
    finally:
        server.server_close()
        # Keep the receipt: a stale receipt is harmless and helps diagnose exits.


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 1:
        print("This is a managed companion service. Double-click the repository's main.py to install and start it.")
        input("Press Enter to close...")
    else:
        main()
