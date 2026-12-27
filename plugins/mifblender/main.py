"""Original MifBlender connector: isolated official package, no source patches."""
from contextlib import contextmanager
from pathlib import Path
import argparse
import hashlib
import errno
import time
import threading
import json
import os
import platform
import subprocess
import sys
import tempfile
import venv

ROOT = Path(__file__).resolve().parent
VERSION = "1.5.5"
LOCK = ROOT / "requirements-win-py312.lock"


def default_home():
    if os.environ.get("TOOLBOX_HOME"):
        return Path(os.environ["TOOLBOX_HOME"]).expanduser().resolve()
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "CodexToolbox"


def runtime(home):
    digest = hashlib.sha256(LOCK.read_bytes()).hexdigest()[:16]
    return Path(home).resolve() / "external/mifblender" / (VERSION + "-" + digest)


def interpreter(home):
    return runtime(home) / "venv/Scripts/python.exe"


def child_env():
    env = os.environ.copy()
    for key in ("PYTHONHOME", "PYTHONPATH"):
        env.pop(key, None)
    # A supported upstream switch, reapplied on every startup, including setup.
    env.update(MIF_GENERATIVE="off", MIF_ALLOW_GENERATIVE="0", MIF_TOOL_PACKS="lean",
               MIF_PREVIEW_BACKENDS="", PYTHONIOENCODING="utf-8")
    return env


def status(home):
    receipt = runtime(home) / "ready.json"
    expected = {"version": VERSION, "lock_sha256": hashlib.sha256(LOCK.read_bytes()).hexdigest()}
    try:
        ready = json.loads(receipt.read_text(encoding="utf-8")) == expected
    except (OSError, ValueError):
        ready = False
    return {"prepared": ready and interpreter(home).is_file(), "upstream_version": VERSION,
            "generative": "off", "runtime": str(runtime(home)),
            "blender_live_tested": False, "codex_session_loaded": "unknown"}


class ResourceBusy(ValueError):
    pass


def acquire(home, name, timeout=2):
    folder = Path(home).resolve() / "external/mifblender"
    folder.mkdir(parents=True, exist_ok=True)
    stream = (folder / (name + ".lock")).open("a+b", buffering=0)
    deadline = time.monotonic() + timeout
    while True:
        try:
            stream.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return stream
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN):
                stream.close()
                raise
            if time.monotonic() >= deadline:
                stream.close()
                raise ResourceBusy("Another MifBlender " + name + " operation is running") from None
            time.sleep(.05)


@contextmanager
def operation_lock(home):
    with acquire(home, "operation"):
        yield


def check_platform():
    if os.name != "nt" or sys.version_info[:2] != (3, 12) or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise ValueError("This release requires Windows x64 and Python 3.12; the manager itself still supports Python 3.11+")


def verify_runtime(home):
    result = subprocess.run([str(interpreter(home)), "-I", "-B", "-c",
                             "from importlib.metadata import version; print(version('mifblender-mcp'))"],
                            capture_output=True, text=True, timeout=20, env=child_env(), **venv_process_options())
    if result.returncode or result.stdout.strip() != VERSION:
        raise ValueError("Isolated official MifBlender package version check failed")


def venv_process_options():
    if os.name != "nt":
        return {"creationflags": 0}
    # The Windows venv redirector starts the real Python with creation flags 0.
    # A console hidden from creation is inherited by that Python and its children.
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    return {"creationflags": subprocess.CREATE_NEW_CONSOLE, "startupinfo": startup}


def create_venv(directory):
    """Bootstrap bundled pip, keeping the redirector and ensurepip descendants hidden."""
    directory = Path(directory).resolve()
    venv.EnvBuilder(with_pip=False).create(directory)
    interpreter = str(directory / "Scripts/python.exe")
    env = os.environ.copy()
    env["VIRTUAL_ENV"] = str(directory)
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    subprocess.check_output(
        [interpreter, "-m", "ensurepip", "--upgrade", "--default-pip"],
        cwd=directory, env=env, stderr=subprocess.STDOUT, **venv_process_options(),
    )


def verified_wheels(directory, records):
    """Only count complete, pinned artifacts. Leave unrelated files alone."""
    complete = 0
    for item in records:
        wheel = directory / item["wheel"]
        if wheel.is_file():
            with wheel.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == item["sha256"]:
                    complete += 1
    return complete


def download_wheels(destination, pip):
    import ensurepip
    directory = destination / "wheels"
    directory.mkdir(exist_ok=True)
    records = json.loads((ROOT / "UPSTREAM.json").read_text(encoding="utf-8"))["wheel_records"]
    total = len(records)
    if verified_wheels(directory, records) == total:
        return directory
    command = [*pip, "--no-cache-dir", "download", "--only-binary=:all:", "--require-hashes",
               "--index-url", "https://pypi.org/simple", "--dest", str(directory),
               "--timeout", "45", "--retries", "6", "-r", str(LOCK)]
    # Older Python 3.12 releases bundle pip without HTTP range retries.
    if tuple(map(int, ensurepip.version().split(".")[:2])) >= (25, 1):
        command += ["--resume-retries", "20"]
    try:
        result = subprocess.run(command, stdout=sys.stderr, env=child_env(), timeout=900, **venv_process_options())
        failure = f"exit {result.returncode}" if result.returncode else ""
    except subprocess.TimeoutExpired:
        failure = "timeout"
    count = verified_wheels(directory, records)
    if failure or count != total:
        reason = failure or "incomplete or mismatched hashes"
        raise ValueError(f"Official wheel download failed ({reason}), {count}/{total} verified. "
                         "Retry prepare-runtime with the same home to reuse complete wheels. "
                         "Runtime is not marked ready")
    return directory


def _prepare_runtime(home, wheelhouse=None):
    check_platform()
    if status(home)["prepared"]:
        verify_runtime(home)
        return {"changed": False, **status(home)}
    destination = runtime(home)
    destination.mkdir(parents=True, exist_ok=True)
    # Keep the final path during creation: venv launchers embed their original path.
    create_venv(destination / "venv")
    pip = [str(interpreter(home)), "-I", "-B", "-m", "pip", "--isolated", "--disable-pip-version-check"]
    directory = Path(wheelhouse).resolve() if wheelhouse else download_wheels(destination, pip)
    command = [*pip, "install", "--only-binary=:all:", "--require-hashes", "--no-index",
               "--find-links", str(directory), "-r", str(LOCK)]
    # Installation diagnostics belong on stderr; stdout remains clean JSON / MCP.
    try:
        result = subprocess.run(command, stdout=sys.stderr, env=child_env(), timeout=600, **venv_process_options())
    except subprocess.TimeoutExpired:
        raise ValueError("Offline package installation timed out. Runtime is not marked ready") from None
    if result.returncode:
        raise ValueError("Official package installation failed; runtime is not marked ready")
    verify_runtime(home)
    payload = {"version": VERSION, "lock_sha256": hashlib.sha256(LOCK.read_bytes()).hexdigest()}
    fd, name = tempfile.mkstemp(dir=destination, prefix=".ready-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream)
        os.replace(name, destination / "ready.json")
    finally:
        if os.path.exists(name):
            os.unlink(name)
    return {"changed": True, **status(home)}


def prepare_runtime(home, wheelhouse=None):
    with operation_lock(home):
        return _prepare_runtime(home, wheelhouse)


def setup_command(home, blender, check=False):
    target = Path(blender).expanduser().resolve()
    if not target.is_file() or target.name.lower() != "blender.exe":
        raise ValueError("Select the actual existing blender.exe; no other executable is accepted")
    return [str(interpreter(home)), "-I", "-B", "-m", "mifblender_mcp", "setup",
            "--no-clients", "--blender", str(target), "--check" if check else "--yes"]


def prepare(home, blender, wheelhouse=None):
    command = setup_command(home, blender)  # Validate target before creating files.
    with operation_lock(home):
        result = _prepare_runtime(home, wheelhouse)
        # Upstream retains its running-Blender check, token handling and readback.
        applied = subprocess.run(command, env=child_env(), stdout=sys.stderr, timeout=360, **venv_process_options())
        if applied.returncode:
            raise ValueError("Runtime prepared, but Blender add-on setup did not succeed; inspect stderr, do not claim installation complete")
        checked = subprocess.run(setup_command(home, blender, check=True), env=child_env(),
                                 stdout=sys.stderr, timeout=360, **venv_process_options())
        if checked.returncode:
            raise ValueError("Add-on setup returned success, but upstream --check failed")
        return {**result, "addon_checked": True, "blender": str(Path(blender).resolve()),
                "native_client_config_changed": False, "blender_live_tested": False}


def run_mcp(home):
    if not status(home)["prepared"]:
        raise ValueError("MifBlender runtime is not prepared. Run this plugin's main.py prepare --blender PATH after an installation request")
    verify_runtime(home)
    with subprocess.Popen([str(interpreter(home)), "-I", "-B", "-m", "mifblender_mcp"],
                          env=child_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=sys.stderr, **venv_process_options()) as child:
        return relay(home, child, sys.stdin.buffer, sys.stdout.buffer)


def relay(home, child, source, sink):
    # The upstream process has one shared bridge to Blender. Release only on
    # a matching terminal response, never on a progress/cancel notification.
    output = threading.Lock()
    pending = {}

    def emit(raw):
        with output:
            sink.write(raw)
            sink.flush()

    def responses():
        for raw in child.stdout:
            try:
                reply = json.loads(raw)
            except (UnicodeError, ValueError):
                emit(raw)
                continue
            if 'method' not in reply and ('result' in reply or 'error' in reply):
                lease = pending.pop(reply.get('id'), None)
                if lease:
                    lease.close()
            emit(raw)

    reader = threading.Thread(target=responses, daemon=True)
    reader.start()
    try:
        for raw in source:
            request = json.loads(raw)
            if request.get('method') == 'tools/call' and request.get('params', {}).get('name') != 'find_tools':
                ident = request['id']
                if ident in pending:
                    raise ValueError('Duplicate live MCP request ID')
                try:
                    pending[ident] = acquire(home, "scene")
                except ResourceBusy:
                    state = {"state": "waiting", "retry_after_ms": 1000, "dispatched": False}
                    result = {"content": [{"type": "text", "text": json.dumps(state)}]}
                    emit((json.dumps({"jsonrpc": "2.0", "id": ident, "result": result}) + "\n").encode())
                    continue
            child.stdin.write(raw)
            child.stdin.flush()
        child.stdin.close()
        return child.wait()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        reader.join()
        for lease in pending.values():
            lease.close()


def gui():
    import threading
    import queue
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    root = tk.Tk()
    root.title("MifBlender · Blender 参数控制")
    root.geometry("720x260")
    frame = ttk.Frame(root, padding=18)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="官方原包 1.5.5 · Windows x64 / Python 3.12 · 生成式已关闭").pack(anchor="w")
    selected = tk.StringVar()
    ttk.Entry(frame, textvariable=selected, width=88).pack(fill="x", pady=12)
    buttons = []
    messages = queue.Queue()
    busy = False
    label = tk.StringVar(value="选择已关闭的 Blender 的 blender.exe。安装仅修改该 Blender 的插件和独立运行环境。")
    ttk.Label(frame, textvariable=label, wraplength=660).pack(anchor="w", pady=8)

    def choose():
        value = filedialog.askopenfilename(title="选择 blender.exe", filetypes=[("Blender", "blender.exe")])
        if value:
            selected.set(value)

    def install():
        nonlocal busy
        if busy:
            return
        target = selected.get()
        try:
            setup_command(default_home(), target)
        except ValueError as error:
            messagebox.showerror("目标无效", str(error), parent=root)
            return
        busy = True
        for button in buttons:
            button.configure(state="disabled")
        label.set("正在准备并验证，请稍候；请勿重复启动安装。")
        def worker():
            try:
                messages.put((True, prepare(default_home(), target)))
            except Exception as error:
                messages.put((False, str(error)))
        threading.Thread(target=worker, daemon=True).start()

    for text, command in (("选择 Blender", choose), ("安装 / 验证", install)):
        button = ttk.Button(frame, text=text, command=command)
        button.pack(side="left", padx=6)
        buttons.append(button)

    def poll():
        nonlocal busy
        try:
            ok, result = messages.get_nowait()
        except queue.Empty:
            pass
        else:
            busy = False
            for button in buttons:
                button.configure(state="normal")
            label.set("插件安装与静态验证通过；请打开 Blender，在新 Codex 会话调用 bl_status。" if ok else str(result))
        root.after(100, poll)
    root.after(100, poll)
    root.mainloop()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=["status", "plan", "prepare-runtime", "prepare", "mcp"])
    parser.add_argument("--home", type=Path, default=default_home())
    parser.add_argument("--blender")
    parser.add_argument("--wheelhouse", type=Path, help="Optional official-wheel cache; every artifact hash is still checked")
    args = parser.parse_args(argv)
    if args.action is None:
        gui()
        return 0
    try:
        if args.action == "mcp":
            return run_mcp(args.home)
        if args.action == "status":
            result = status(args.home)
        elif args.action == "plan":
            result = {**status(args.home), "changed": False,
                      "addon_command": setup_command(args.home, args.blender) if args.blender else None,
                      "source": "https://pypi.org/project/mifblender-mcp/1.5.5/",
                      "requires": "Windows x64, Python 3.12, existing Blender 3.6-5.3",
                      "native_client_config_changed": False}
        elif args.action == "prepare-runtime":
            result = prepare_runtime(args.home, args.wheelhouse)
        else:
            if not args.blender:
                raise ValueError("prepare requires --blender with the selected blender.exe")
            result = prepare(args.home, args.blender, args.wheelhouse)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        if len(sys.argv) > 1:
            raise
        try:
            from tkinter import messagebox
            messagebox.showerror("MifBlender 启动失败", str(error))
        except Exception:
            print(str(error), file=sys.stderr)
            input("按 Enter 关闭…")
