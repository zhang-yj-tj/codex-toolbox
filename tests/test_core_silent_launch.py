"""Background-only subprocess options and unchanged CLI protocols."""
from pathlib import Path
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
for name in ("toolbox-manager", "git-publisher", "plugin-importer"):
    sys.path.insert(0, str(ROOT / "plugins" / name))

from toolbox.manager import Manager
from toolbox.antigravity import AntigravityManager
from publisher import remote
import publisher_bridge

spec = importlib.util.spec_from_file_location("silent_importer_entry", ROOT / "plugins/plugin-importer/main.py")
importer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(importer)


class SilentLaunchTests(unittest.TestCase):
    def assert_silent(self, call, timeout):
        self.assertEqual(call.kwargs["creationflags"], subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        self.assertTrue(call.kwargs["capture_output"])
        self.assertEqual(call.kwargs["timeout"], timeout)

    def test_manager_codex_and_git_keep_arguments_and_no_window(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            manager = Manager(repo, repo / "toolbox")
            with patch("toolbox.manager.shutil.which", return_value="codex.exe"), \
                    patch("toolbox.manager.subprocess.run", return_value=subprocess.CompletedProcess([], 0, '{"result": true}', "")) as run:
                self.assertEqual(manager._codex(["plugin", "list", "--json"]), {"result": True})
                self.assert_silent(run.call_args, 120)
                self.assertEqual(run.call_args.args[0], ["codex.exe", "plugin", "list", "--json"])
                self.assertEqual(run.call_args.kwargs["encoding"], "utf-8")

            with patch("toolbox.manager.shutil.which", return_value="git.exe"), \
                    patch("toolbox.manager.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "main\n", "")) as run:
                self.assertEqual(manager._git(repo, ["branch", "--show-current"]), "main")
                self.assert_silent(run.call_args, 60)
                self.assertEqual(run.call_args.args[0][-2:], ["branch", "--show-current"])
                self.assertEqual(run.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
                self.assertEqual(run.call_args.kwargs["env"]["GCM_INTERACTIVE"], "0")
                self.assertIn("credential.interactive=false", run.call_args.args[0])

    def test_antigravity_resource_git_keeps_environment_and_no_window(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            manager = AntigravityManager(ROOT, repo / "toolbox", repo)
            with patch("toolbox.antigravity.shutil.which", return_value="git.exe"), \
                    patch("toolbox.antigravity.subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"origin\n", b"")) as run:
                self.assertEqual(manager.git(["remote"]), "origin")
                self.assert_silent(run.call_args, 60)
                self.assertEqual(run.call_args.args[0][-1], "remote")
                self.assertEqual(run.call_args.kwargs["cwd"], repo)
                self.assertEqual(run.call_args.kwargs["env"]["GIT_CONFIG_GLOBAL"], os.devnull)

    def test_publisher_git_preserves_binary_input_and_environment(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch("publisher.remote.shutil.which", return_value="git.exe"), \
                patch("publisher.remote.subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"result", b"")) as run:
            data = b"binary fixture\x00\n"
            self.assertEqual(remote.git(directory, "hash-object", "--stdin", input_data=data, timeout=17), b"result")
            self.assert_silent(run.call_args, 17)
            self.assertEqual(run.call_args.args[0][-2:], ["hash-object", "--stdin"])
            self.assertEqual(run.call_args.kwargs["input"], data)
            self.assertEqual(run.call_args.kwargs["cwd"], directory)
            self.assertEqual(run.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")

    def test_importer_git_keeps_scope_and_no_window(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(importer.shutil, "which", return_value="git.exe"), \
                patch.object(importer.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "ok\n", "")) as run:
            repo = Path(directory)
            self.assertEqual(importer.git(repo, "status", "--porcelain", timeout=32), "ok")
            self.assert_silent(run.call_args, 32)
            self.assertIn("safe.directory=" + repo.resolve().as_posix(), run.call_args.args[0])
            self.assertEqual(run.call_args.args[0][-2:], ["status", "--porcelain"])
            self.assertEqual(run.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")

    def test_importer_bridge_preserves_json_stdin_and_timeouts(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(publisher_bridge.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b'{"ok": true}', b"")) as run:
            for name, timeout in (("health", 240), ("publish_marketplace", 600)):
                arguments = {"sample": "请求"}
                self.assertEqual(publisher_bridge.invoke(name, arguments, publisher_root=directory), {"ok": True})
                self.assert_silent(run.call_args, timeout)
                self.assertEqual(run.call_args.args[0], [sys.executable, "-B", str(Path(directory) / "main.py"), "--request-stdin"])
                self.assertEqual(json.loads(run.call_args.kwargs["input"]), {"name": name, "arguments": arguments})

    @unittest.skipUnless(os.name == "nt", "Windows console process probe")
    def test_importer_bridge_real_consoleless_worker_uses_pipes(self):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / "main.py"
            script.write_text(
                "import ctypes, json, sys\n"
                "request = json.load(sys.stdin)\n"
                "ctypes.windll.kernel32.GetConsoleWindow.restype = ctypes.c_void_p\n"
                "print(json.dumps({'console': bool(ctypes.windll.kernel32.GetConsoleWindow()), 'request': request}))\n",
                encoding="utf-8",
            )
            actual_run = subprocess.run

            def verified_run(*args, **kwargs):
                # Prevent the regression test itself opening a console if the flag is absent.
                self.assertEqual(kwargs.get("creationflags"), subprocess.CREATE_NO_WINDOW)
                return actual_run(*args, **kwargs)

            with patch.object(publisher_bridge.subprocess, "run", side_effect=verified_run):
                result = publisher_bridge.invoke("probe", {"sample": 42}, publisher_root=directory)
            self.assertFalse(result["console"])
            self.assertEqual(result["request"], {"name": "probe", "arguments": {"sample": 42}})


if __name__ == "__main__":
    unittest.main()
