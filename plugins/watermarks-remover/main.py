"""Canonical client entry for the watermarks-remover plugin; Python stdlib only."""
from pathlib import Path
import argparse
import base64
import binascii
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from urllib.parse import urlsplit

SERVICE = "watermarks-service"
MAX_INPUT = 32 * 1024 * 1024
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def python_process_options():
    if os.name != "nt" or sys.prefix == sys.base_prefix:
        return {"creationflags": NO_WINDOW}
    # The Windows venv redirector starts the real Python with creation flags 0.
    # A console hidden from creation is inherited by that Python and its children.
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    return {"creationflags": subprocess.CREATE_NEW_CONSOLE, "startupinfo": startup}


def default_home():
    if os.environ.get("TOOLBOX_HOME"):
        return Path(os.environ["TOOLBOX_HOME"]).expanduser().resolve()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "CodexToolbox"
    return Path.home() / ".local/share/codex-toolbox"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Service redirects are refused")


def connection(home):
    url = os.environ.get("WATERMARKS_SERVICE_URL")
    expected = None
    if url:
        key = os.environ.get("WATERMARKS_SERVER_API_KEY", "")
    else:
        path = home / "run" / SERVICE / "runtime.json"
        if not path.is_file():
            raise ValueError("Watermarks service is not started; use manage-toolbox service start watermarks-service")
        runtime = json.loads(path.read_text(encoding="utf-8"))
        port = runtime.get("port")
        if runtime.get("service") != SERVICE or type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Invalid service runtime receipt")
        url, key, expected = f"http://127.0.0.1:{port}", runtime["token"], runtime.get("instance")
    parsed = urlsplit(url)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
            or parsed.query or parsed.fragment):
        raise ValueError("Invalid service URL; use an HTTP(S) URL without credentials or query parameters")
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1"} and parsed.scheme != "https":
        raise ValueError("Remote services require HTTPS")
    return url.rstrip("/"), key, expected


def request(url, key, path, body=None):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url + path, headers=headers,
        data=json.dumps(body).encode() if body is not None else None)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(req, timeout=180 if body is not None else 5) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise ValueError(f"Service rejected the request (HTTP {exc.code}); no output was written") from None
    except urllib.error.URLError:
        raise ValueError("Watermarks service is unreachable; no output was written") from None


def save_output(path, data):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("Refusing to replace a symbolic link")
    if path.is_file() and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    previous_mode = path.stat().st_mode & 0o777 if path.exists() else None
    fd, temporary = tempfile.mkstemp(prefix=".wm-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if previous_mode is not None:
            os.chmod(temporary, previous_mode)
        if path.is_symlink():
            raise ValueError("Output became a symbolic link")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=default_home())
    commands = parser.add_subparsers(dest="command")
    for action in ("health", "capabilities"):
        commands.add_parser(action)
    for action in ("inspect", "detect", "clean"):
        sub = commands.add_parser(action)
        sub.add_argument("input", type=Path)
        if action == "clean":
            sub.add_argument("--output", type=Path)
            sub.add_argument("--options", default="{}", help="JSON options; secrets must never be passed here")
    for action in ("text-inspect", "text-clean", "text-score"):
        sub = commands.add_parser(action)
        sub.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        if argv is None and sys.stdin.isatty():
            input("Press Enter to close...")
        return 0
    if args.command.startswith("text-"):
        script = {"text-inspect": "inspect_text.py", "text-clean": "clean_text.py", "text-score": "score_stylometry.py"}[args.command]
        path = Path(__file__).resolve().parent / "skills/clean-user-facing-text/scripts" / script
        arguments = args.arguments[1:] if args.arguments[:1] == ["--"] else args.arguments
        # Set the handles explicitly so a hidden Windows child keeps redirected streams.
        return subprocess.run([sys.executable, "-B", str(path), *arguments],
                              stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr,
                              check=False, **python_process_options()).returncode
    url, key, expected = connection(args.home.resolve())
    health = request(url, key, "/health")
    if health.get("ok") is not True:
        raise ValueError("Service health check failed")
    if expected and (health.get("instance") != expected or health.get("service") != SERVICE):
        raise ValueError("Service identity does not match the runtime receipt")
    if args.command == "health":
        result = health
    elif args.command == "capabilities":
        result = request(url, key, "/capabilities")
    else:
        if not args.input.is_file() or args.input.stat().st_size > MAX_INPUT:
            raise ValueError("Input must be a regular file no larger than 32 MiB")
        data = args.input.read_bytes()
        body = {"name": args.input.name, "file": base64.b64encode(data).decode("ascii")}
        if args.command == "clean":
            body["options"] = json.loads(args.options)
            if not isinstance(body["options"], dict):
                raise ValueError("Clean options must be a JSON object")
            body["options"].setdefault("normalize_spaces", False)
        result = request(url, key, "/" + args.command, body)
        if result.get("ok") is not True:
            raise ValueError("Service did not confirm success; no output was written")
        if args.command == "clean":
            try:
                cleaned = base64.b64decode(result.pop("cleaned"), validate=True)
            except (binascii.Error, KeyError):
                raise ValueError("Service returned invalid output; no output was written") from None
            output = args.output or args.input.with_name(args.input.stem + ".cleaned" + args.input.suffix)
            result.update({"output": str(output.resolve()), "changed": save_output(output, cleaned)})
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        raise SystemExit(2)
