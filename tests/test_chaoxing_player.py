import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "services/chaoxing-browser"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


client = load("cx_player_client", ROOT / "plugins/chaoxing-toolbox/main.py")
with patch.object(sys, "path", [str(SERVICE), *sys.path]):
    service = load("cx_player_service", SERVICE / "main.py")

IDS = {"page_id":"synthetic-page", "resource_id":"a" * 64}


class PlayerTests(unittest.TestCase):
    def test_fixed_student_tools_refuse_other_inputs(self):
        names = set(client.PLAYER_TOOLS)
        self.assertEqual(names, {"play_video", "pause_video", "video_status", "video_alternate_line"})
        tools = {item["name"]:item for item in client.tools("student")}
        self.assertTrue(tools["video_status"]["annotations"]["readOnlyHint"])
        self.assertFalse(tools["play_video"]["annotations"]["readOnlyHint"])
        self.assertEqual(tools["video_alternate_line"]["inputSchema"]["properties"]["line"]["enum"], ["公网1", "公网2"])
        self.assertTrue(names.isdisjoint(item["name"] for item in client.tools("teacher")))
        with patch.object(client, "call") as call:
            for arguments in ({"page_id":IDS["page_id"]}, {**IDS, "resource_id":42},
                              *({**IDS, field:"fixture"} for field in ("selector","url","script","seek","rate"))):
                with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                    client.dispatch(Path("."), "student", "play_video", arguments)
            with self.assertRaises(ValueError):
                client.dispatch(Path("."), "teacher", "play_video", IDS)
            for line in (None, 1, {}, "公网3", "https://fixture.invalid"):
                with self.assertRaises(ValueError):
                    client.dispatch(Path("."), "student", "video_alternate_line", {**IDS, "line":line})
            call.assert_not_called()

    def test_browser_dispatch_is_single_shot_for_unknown_outcome(self):
        with tempfile.TemporaryDirectory() as directory:
            browser = service.Browser(directory)
            with patch.object(browser, "_endpoint", return_value="http://127.0.0.1:1234"), \
                 patch.object(browser, "node", return_value="node"), \
                 patch.object(browser, "package", return_value="package"), \
                 patch.object(browser, "maintain_background") as maintain, \
                 patch("subprocess.run", side_effect=subprocess.TimeoutExpired("bridge", 80)) as run:
                with self.assertRaisesRegex(ValueError, "VIDEO_OUTCOME_UNKNOWN.*video_status"):
                    browser.call("student", "play_video", IDS)
                run.assert_called_once()
                request = json.loads(run.call_args.kwargs["input"])
                self.assertEqual(request["operation"], "play_video")
                self.assertEqual(request["args"], IDS)
                self.assertEqual(request["account_generation"], browser.accounts.ready())
                maintain.assert_not_called()
                run.reset_mock()
                with patch.dict(os.environ, {"DEBUG":"pw:protocol", "PWDEBUG":"1", "NODE_DEBUG":"http"}):
                    with self.assertRaisesRegex(ValueError, "VIDEO_OUTCOME_UNKNOWN.*inspect_page"):
                        browser.call("student", "video_alternate_line", {**IDS, "line":"公网1"})
                run.assert_called_once()
                for name in ("DEBUG", "PWDEBUG", "NODE_DEBUG"):
                    self.assertNotIn(name, run.call_args.kwargs["env"])

    def test_service_and_client_protocol(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(service, "Browser") as browser:
            home = Path(directory)
            runtime_file = home / "run/chaoxing-browser/runtime.json"
            browser.return_value.call.return_value = {"outcome":"observed","paused":True}
            thread = threading.Thread(target=service.main, args=([
                "--runtime-file", str(runtime_file), "--data-dir", str(home / "state"),
            ],), daemon=True)
            thread.start()
            deadline = time.monotonic() + 5
            while not runtime_file.is_file() and time.monotonic() < deadline:
                time.sleep(.02)
            runtime = json.loads(runtime_file.read_text())
            temporary_token = runtime["token"]
            scheme = "Bearer"
            auth = {"Authorization": f"{scheme} {temporary_token}"}
            base = f"http://127.0.0.1:{runtime['port']}"
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                self.assertEqual(client.dispatch(home, "student", "video_status", IDS),
                                 {"outcome":"observed","paused":True})
                browser.return_value.call.assert_called_once_with("student", "video_status", IDS)
                for body in (
                    {"role":"student","operation":"play_video","arguments":IDS,"url":"https://fixture.invalid"},
                    {"role":"student","operation":"play_video","arguments":{**IDS,"seek":0}},
                    {"role":"teacher","operation":"pause_video","arguments":IDS},
                    {"role":"student","operation":"video_alternate_line","arguments":{**IDS, "line":"公网3"}},
                    {"role":"student","operation":"video_alternate_line","arguments":{**IDS, "line":"公网1","selector":"video"}},
                    {"role":"student","operation":"video_status","arguments":{**IDS, "line":"公网1"}},
                ):
                    with self.assertRaises(urllib.error.HTTPError) as caught:
                        opener.open(urllib.request.Request(base + "/call", json.dumps(body).encode(), auth), timeout=5)
                    with caught.exception as response:
                        self.assertEqual(response.code, 400)
                        self.assertIn("VIDEO_ARGUMENTS", json.load(response)["error"])
                browser.return_value.call.assert_called_once()
                for line in ("公网1","公网2"):
                    arguments = {**IDS, "line":line}
                    client.dispatch(home, "student", "video_alternate_line", arguments)
                    browser.return_value.call.assert_called_with("student", "video_alternate_line", arguments)
            finally:
                with opener.open(urllib.request.Request(base + "/shutdown", b"", auth), timeout=5):
                    pass
                thread.join(5)
                self.assertFalse(thread.is_alive())

    def test_synthetic_cdp_media_network(self):
        with tempfile.TemporaryDirectory() as directory:
            try:
                node = service.Browser(directory).node()
            except ValueError as error:
                self.skipTest(str(error))
            result = subprocess.run(
                [node, str(ROOT / "tests/fixtures/chaoxing-player-network.cjs")],
                capture_output=True, text=True, encoding="utf-8", timeout=15,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("synthetic CDP media network checks passed", result.stdout)

    def test_real_chromium_with_local_synthetic_media(self):
        with tempfile.TemporaryDirectory() as directory:
            browser = service.Browser(directory)
            try:
                node, executable = browser.node(), browser.browser_path()
            except ValueError as error:
                self.skipTest(str(error))
            result = subprocess.run([
                node, str(ROOT / "tests/fixtures/chaoxing-player.cjs"), str(browser.package()),
                executable, str(Path(directory) / "profile"),
            ], capture_output=True, text=True, encoding="utf-8", timeout=100,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("synthetic player checks passed", result.stdout)
