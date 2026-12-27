from pathlib import Path
import ast
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import venv
from unittest.mock import patch

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env

ROOT = Path(__file__).resolve().parents[1] / "plugins"
ADOBE = ("adobe-after-effects", "adobe-animate", "adobe-illustrator",
         "adobe-photoshop", "adobe-premiere")
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def load_entry(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_quiet_test", ROOT / name / "main.py")
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    return entry


class QuietWrapperTests(unittest.TestCase):
    def assert_venv_options(self, kwargs):
        if os.name == "nt":
            self.assertEqual(kwargs["creationflags"], subprocess.CREATE_NEW_CONSOLE)
            self.assertTrue(kwargs["startupinfo"].dwFlags & subprocess.STARTF_USESHOWWINDOW)
            self.assertEqual(kwargs["startupinfo"].wShowWindow, subprocess.SW_HIDE)
        else:
            self.assertEqual(kwargs["creationflags"], 0)
            self.assertNotIn("startupinfo", kwargs)

    def assert_stdio(self, kwargs):
        self.assertIs(kwargs["stdin"], sys.stdin)
        self.assertIs(kwargs["stdout"], sys.stdout)
        self.assertIs(kwargs["stderr"], sys.stderr)

    def test_venv_bootstrap_hides_redirector_and_ensurepip_child(self):
        owner = load_entry("owner-ops")
        entries = [load_entry(name) for name in (*ADOBE, "mifblender")] + [owner.runtime]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "venv"
            for entry in entries:
                with self.subTest(entry=entry.__file__), fixture_env({
                    "PYTHONPATH": "ignored", "PYTHONHOME": "ignored", "FIXTURE_VALUE": "included",
                }), patch.object(entry.venv, "EnvBuilder") as builder, patch.object(
                    entry.subprocess, "check_output"
                ) as check:
                    entry.create_venv(directory)
                    builder.assert_called_once_with(with_pip=False)
                    builder.return_value.create.assert_called_once_with(directory)
                    argv = check.call_args.args[0]
                    kwargs = check.call_args.kwargs
                    self.assertEqual(argv, [str(directory / "Scripts/python.exe"), "-m", "ensurepip",
                                            "--upgrade", "--default-pip"])
                    self.assert_venv_options(kwargs)
                    self.assertEqual(kwargs["cwd"], directory)
                    self.assertEqual(kwargs["stderr"], subprocess.STDOUT)
                    self.assertEqual(kwargs["env"]["VIRTUAL_ENV"], str(directory))
                    self.assertEqual(kwargs["env"]["FIXTURE_VALUE"], "included")
                    self.assertNotIn("PYTHONPATH", kwargs["env"])
                    self.assertNotIn("PYTHONHOME", kwargs["env"])

    def test_adobe_node_probe_and_mcp_preserve_arguments_and_working_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            executable = home / "node.exe"
            executable.touch()
            for name in ADOBE:
                entry = load_entry(name)
                with self.subTest(name=name), fixture_env({"ADOBE_MCP_NODE": str(executable)}), patch.object(
                    entry.subprocess, "check_output", return_value="22.12.0"
                ) as check:
                    self.assertEqual(entry.node(), str(executable))
                    check.assert_called_once_with([str(executable), "-p", "process.versions.node"], text=True,
                                                  timeout=10, creationflags=NO_WINDOW)
                item = {"id": name, "kind": "node", "entry": "server.js"}
                runtime = home / name
                runtime.mkdir()
                (runtime / "ready.json").write_text("{}", encoding="utf-8")
                with patch.object(entry, "status", return_value={"prepared": True}), patch.object(
                    entry, "descriptor", return_value=item
                ), patch.object(entry, "runtime", return_value=runtime), patch.object(
                    entry, "node", return_value=str(executable)
                ), patch.object(entry.subprocess, "call", return_value=7) as call:
                    self.assertEqual(entry.run_mcp(home), 7)
                    call.assert_called_once_with([str(executable), str(runtime / "package/server.js")],
                                                 cwd=home / "data" / name, env=entry.child_env(home),
                                                 stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr,
                                                 creationflags=NO_WINDOW)

    def test_mifblender_mcp_preserves_environment_and_stdio(self):
        entry = load_entry("mifblender")
        verified = subprocess.CompletedProcess([], 0, stdout=entry.VERSION)
        request = b'{"jsonrpc":"2.0","id":17,"method":"tools/call","params":{"name":"mif_call"}}\n'
        probe = """import json, os, sys
raw = sys.stdin.buffer.readline()
assert sys.stdin.buffer.read() == b''
assert json.loads(raw)['params']['name'] == 'mif_call'
print(json.dumps({'jsonrpc': '2.0', 'id': 17, 'result': {'generative': os.environ['MIF_GENERATIVE']}}), flush=True)
print('fixture stderr', file=sys.stderr)
raise SystemExit(4)
"""
        launch = subprocess.Popen

        def start_probe(argv, **options):
            self.assertEqual(argv, [str(entry.interpreter(home)), "-I", "-B", "-m", "mifblender_mcp"])
            self.assert_venv_options(options)
            self.assertEqual(options["env"], entry.child_env())
            self.assertIs(options["stdin"], subprocess.PIPE)
            self.assertIs(options["stdout"], subprocess.PIPE)
            self.assertIs(options["stderr"], sys.stderr)
            return launch([sys.executable, "-I", "-B", "-c", probe], **options)

        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryFile(mode="w+b") as errors:
            home = Path(directory)
            with io.TextIOWrapper(io.BytesIO(request)) as source, io.TextIOWrapper(io.BytesIO()) as sink, \
                    patch.object(sys, "stdin", source), patch.object(sys, "stdout", sink), patch.object(sys, "stderr", errors), \
                    patch.object(entry, "status", return_value={"prepared": True}), \
                    patch.object(entry.subprocess, "run", return_value=verified) as run, \
                    patch.object(entry.subprocess, "Popen", side_effect=start_probe) as spawned:
                self.assertEqual(entry.run_mcp(home), 4)
                self.assertEqual(json.loads(sink.buffer.getvalue()),
                                 {"jsonrpc": "2.0", "id": 17, "result": {"generative": "off"}})
                errors.seek(0)
                self.assertEqual(errors.read().strip(), b"fixture stderr")
                spawned.assert_called_once()
                run.assert_called_once()
                verify = run.call_args.kwargs
                self.assert_venv_options(verify)
                self.assertTrue(verify["capture_output"])
                self.assertEqual(verify["timeout"], 20)
                self.assertEqual(verify["env"], entry.child_env())

    def test_owner_ops_reexec_preserves_arguments_environment_and_stdio(self):
        entry = load_entry("owner-ops")
        home = ROOT / "unused-test-home"
        executable = home / "venv/Scripts/python.exe"
        for args in (["--home", str(home), "mcp"], ["--home", str(home), "setup"]):
            with self.subTest(args=args), patch.object(sys, "argv", ["main.py", *args]), fixture_env({"PYTHONPATH": "ignored", "PYTHONHOME": "ignored"}
            ), patch.object(entry.runtime, "interpreter", return_value=executable), patch.object(
                entry.runtime, "status", return_value={"prepared": True}
            ), patch.object(entry.subprocess, "call", return_value=9) as call:
                self.assertEqual(entry.main(), 9)
                self.assertEqual(call.call_args.args[0], [str(executable), "-I", "-X", "utf8", "-B",
                                                         str(entry.ROOT / "main.py"), *args])
                kwargs = call.call_args.kwargs
                expected = {"env", "creationflags", "stdin", "stdout", "stderr"}
                if os.name == "nt":
                    expected.add("startupinfo")
                self.assertEqual(set(kwargs), expected)
                self.assert_venv_options(kwargs)
                self.assert_stdio(kwargs)
                self.assertNotIn("PYTHONPATH", kwargs["env"])
                self.assertNotIn("PYTHONHOME", kwargs["env"])

    def test_watermarks_text_entry_preserves_child_status_and_arguments(self):
        entry = load_entry("watermarks-remover")
        with patch.object(entry.subprocess, "run", return_value=subprocess.CompletedProcess([], 12)) as run:
            self.assertEqual(entry.main(["text-inspect", "--", "fixture.txt"]), 12)
            self.assertEqual(run.call_args.args[0],
                             [sys.executable, "-B", str(ROOT / "watermarks-remover/skills"
                                                       / "clean-user-facing-text/scripts/inspect_text.py"), "fixture.txt"])
            self.assertFalse(run.call_args.kwargs["check"])
            self.assert_stdio(run.call_args.kwargs)
            if os.name == "nt" and sys.prefix != sys.base_prefix:
                self.assert_venv_options(run.call_args.kwargs)
            else:
                self.assertEqual(run.call_args.kwargs["creationflags"], NO_WINDOW)

    @unittest.skipUnless(os.name == "nt", "Windows process creation and redirected stdio")
    def test_watermarks_text_child_receives_stdin_and_returns_stdout_stderr(self):
        argv = [sys._base_executable, "-B", str(ROOT / "watermarks-remover/main.py"), "text-clean", "--"]
        cleaned = subprocess.run([*argv, "-", "--stats"], input="hello\u200bworld".encode("utf-8"),
                                 capture_output=True, timeout=15, creationflags=NO_WINDOW)
        self.assertEqual(cleaned.returncode, 0, cleaned.stderr)
        self.assertEqual(cleaned.stdout, b"helloworld\r\n")
        self.assertEqual(json.loads(cleaned.stderr)["removed_count"], 1)
        invalid = subprocess.run([*argv, "--no-backup"], input=b"", capture_output=True,
                                 timeout=15, creationflags=NO_WINDOW)
        self.assertEqual(invalid.returncode, 2)
        self.assertEqual(invalid.stdout, b"")
        self.assertIn(b"refusing --no-backup", invalid.stderr)

    @unittest.skipUnless(os.name == "nt", "Windows stdio through silent wrapper processes")
    def test_real_mcp_wrappers_forward_stdio_to_hidden_children(self):
        # Only the entrypoint dependency lookups are replaced. Every subprocess
        # executes its actual Popen path with a benign local Python probe.
        probe = '''
import ctypes
from ctypes import wintypes
import json
import sys
window = ctypes.windll.kernel32.GetConsoleWindow
window.restype = wintypes.HWND
hwnd = window()
visible = ctypes.windll.user32.IsWindowVisible
visible.argtypes = [wintypes.HWND]
data = json.loads(sys.stdin.readline())
print(json.dumps({"data": data, "console": bool(hwnd), "visible": bool(hwnd and visible(hwnd))}))
print("probe stderr", file=sys.stderr)
raise SystemExit(23)
'''
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            (home / "package").mkdir()
            (home / "package/probe.py").write_text(probe, encoding="utf-8")
            (home / "ready.json").write_text("{}", encoding="utf-8")
            (home / "main.py").write_text(probe, encoding="utf-8")
            venv.EnvBuilder(with_pip=False).create(home / "venv")
            executable = home / "venv/Scripts/python.exe"
            site = home / "venv/Lib/site-packages"
            for name in ("quiet_probe", "mifblender_mcp"):
                (site / (name + ".py")).write_text(probe, encoding="utf-8")
            script = f'''
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
from test_quiet_wrappers import load_entry
home = Path({str(home)!r})
executable = Path({str(executable)!r})
name, kind = sys.argv[1:]
entry = load_entry(name)
if name == "owner-ops":
    patch.object(entry, "ROOT", home).start()
    patch.object(entry.runtime, "interpreter", return_value=executable).start()
    patch.object(entry.runtime, "status", return_value={{"prepared": True}}).start()
    sys.argv = ["main.py", "--home", str(home), kind]
    raise SystemExit(entry.main())
patch.object(entry, "status", return_value={{"prepared": True}}).start()
if name == "mifblender":
    patch.object(entry, "verify_runtime").start()
    patch.object(entry, "interpreter", return_value=executable).start()
else:
    module = "quiet_probe" if kind == "python" else "probe.py"
    patch.object(entry, "descriptor", return_value={{"id": name, "kind": kind, "entry": module}}).start()
    patch.object(entry, "runtime", return_value=home).start()
    patch.object(entry, "node", return_value=sys.executable).start()
raise SystemExit(entry.run_mcp(home))
'''
            cases = [(name, "node") for name in ADOBE]
            cases.extend([("adobe-illustrator", "python"), ("mifblender", "python"),
                          ("owner-ops", "mcp"), ("owner-ops", "setup")])
            for name, kind in cases:
                with self.subTest(name=name, kind=kind):
                    result = subprocess.run([sys._base_executable, "-B", "-c", script, name, kind],
                                            input='{"id":7}\n', capture_output=True, text=True,
                                            timeout=15, creationflags=NO_WINDOW)
                    self.assertEqual(result.returncode, 23, result.stderr)
                    self.assertEqual(result.stderr, "probe stderr\n")
                    self.assertEqual(json.loads(result.stdout), {
                        "data": {"id": 7}, "console": kind != "node", "visible": False,
                    })

    def test_all_local_wrapper_launch_calls_set_creation_flags(self):
        paths = [ROOT / name / "main.py" for name in (*ADOBE, "mifblender", "owner-ops", "watermarks-remover")]
        paths.append(ROOT / "owner-ops/ownerops/runtime.py")
        for path in paths:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                func = node.func
                if isinstance(func.value, ast.Name) and func.value.id == "subprocess" and func.attr in {
                    "run", "call", "check_output", "Popen", "check_call"
                }:
                    with self.subTest(path=path, line=node.lineno):
                        flags = [kw for kw in node.keywords if kw.arg == "creationflags"]
                        option_helpers = [kw for kw in node.keywords if kw.arg is None and ast.unparse(kw.value) in {
                            "venv_process_options()", "runtime.venv_process_options()", "python_process_options()",
                            "process_options",
                        }]
                        self.assertTrue(flags or option_helpers)

    @unittest.skipUnless(os.name == "nt", "Windows console behavior")
    def test_no_window_flag_keeps_console_absent_and_stdio_intact(self):
        result = subprocess.run([sys.executable, "-c",
                                 "import ctypes,sys;print(bool(ctypes.windll.kernel32.GetConsoleWindow()));print(sys.stdin.read())"],
                                input="fixture", text=True, capture_output=True, timeout=10,
                                creationflags=NO_WINDOW, check=True)
        self.assertEqual(result.stdout.splitlines(), ["False", "fixture"])
        self.assertEqual(result.stderr, "")


    @unittest.skipUnless(os.name == "nt", "Windows venv redirector console behavior")
    def test_venv_redirector_and_nested_child_share_hidden_console(self):
        entry = load_entry("mifblender")
        with tempfile.TemporaryDirectory() as temporary:
            # No pip, dependencies, network, or production environment are used.
            venv.EnvBuilder(with_pip=False).create(temporary)
            executable = Path(temporary) / "Scripts/python.exe"
            visibility = (
                "import ctypes; from ctypes import wintypes; "
                "window = ctypes.windll.kernel32.GetConsoleWindow; window.restype=wintypes.HWND; "
                "hwnd=window(); visible=ctypes.windll.user32.IsWindowVisible; "
                "visible.argtypes=[wintypes.HWND]; print(bool(hwnd and visible(hwnd)), int(hwnd or 0))"
            )
            script = (
                visibility + "; import subprocess, sys; print(sys.stdin.read()); "
                f"child=subprocess.run([sys.executable,'-c',{visibility!r}],"
                "capture_output=True,text=True,check=True); print(child.stdout.strip())"
            )
            result = subprocess.run([str(executable), "-c", script], input="fixture", capture_output=True,
                                    timeout=20, check=True, text=True, **entry.venv_process_options())
        parent, echoed, child = result.stdout.splitlines()
        self.assertEqual(echoed, "fixture")
        self.assertTrue(parent.startswith("False "))
        self.assertEqual(parent, child)
        self.assertNotEqual(parent, "False 0")
        self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
