"""Offline: never contact Google or modify real user credentials."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave
import base64

import credentials
from gallery import render
from main import dispatch
from tts import request as transport
import tts


def audio():
    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", ""))
        wav.writeframes(b"\\x01\\x00" * 2400)
    return stream.getvalue()


def response():
    part = {"type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(audio()).decode()}
    return 200, {"status": "completed", "steps": [{"type": "model_output", "content": [part]}],
                 "usage": {"total_tokens": 11, "other": "secret"}}


class TestSpeech(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.enterContext(patch.dict(os.environ, {"GEMINI_API_KEY": "fixture-credential-only",
                                                "LOCALAPPDATA": self.tmp.name, "GOOGLE_API_KEY": ""}))
        self.remote = self.enterContext(patch("tts.request", return_value=response()))
        self.args = dict(text="合成样本", request_id="job_0011", billable_authorized=True)

    def test_gallery(self):
        self.assertEqual(Path("voices.html").read_text(encoding="utf-8"), render())
        self.assertEqual(len(dispatch("list_voices", {})["voices"]), 30)
        self.assertEqual(render().count("<audio "), 34)
        self.assertTrue(dispatch("list_voices", {"query": "温暖"})["voices"])
        self.assertNotIn("fixture-credential-only", str(tts.status()))
        self.remote.assert_not_called()

    def test_generation_and_replay(self):
        result = tts.synthesize(**self.args, style="轻声", voice="voice_abC123")
        self.assertEqual(result["state"], "completed")
        self.assertEqual(Path(result["wav"]).read_bytes(), audio())
        self.assertEqual(result["usage"], {"total_tokens": 11})
        self.assertEqual(tts.receipt("job_0011"), result)
        self.assertEqual(tts.synthesize(**self.args, style="轻声", voice="voice_abC123"), result)
        self.assertEqual(tts.synthesize(**self.args)["state"], "request_id_conflict")
        self.assertEqual(self.remote.call_count, 1)
        key, route, body = self.remote.call_args.args
        self.assertEqual(route, "interactions")
        payload = json.loads(body)
        self.assertEqual(payload["input"][0]["content"][0]["annotations"][0]["style"], "轻声")
        self.assertFalse(payload["store"])
        self.assertNotIn(key.encode(), body)
        for path in self.work.rglob("*"):
            if path.is_file():
                self.assertNotIn(key.encode(), path.read_bytes())
                self.assertNotIn(self.args["text"].encode(), path.read_bytes())
        Path(result["wav"]).write_bytes(b"broken")
        self.assertEqual(tts.synthesize(**self.args, style="轻声", voice="voice_abC123")["state"],
                         "artifact_missing_or_invalid")
        self.remote.assert_called_once()

    def test_authorization(self):
        self.assertEqual(tts.synthesize("job_0011", "台词")["state"], "authorization_required")
        for args in ({"request_id": "../escape"}, {"voice": "x/../../"}, {"model": "any"}, {"text": ""}):
            with self.assertRaises(ValueError):
                tts.synthesize(**{**self.args, **args})
        with self.assertRaises(ValueError):
            dispatch("synthesize", {**self.args, "api_key": None})
        with self.assertRaises(ValueError):
            dispatch("synthesize", {**self.args, "billable_authorized": "true"})
        self.remote.assert_not_called()

    def test_concurrent(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            values = list(pool.map(lambda i: tts.synthesize(**self.args), range(6)))
        self.remote.assert_called_once()
        self.assertEqual(tts.receipt("job_0011")["state"], "completed")
        self.assertTrue(all(item["state"] in {"completed", "pending_or_unknown"} for item in values))
        self.assertEqual(tts.synthesize(**{**self.args, "request_id": "job_0012"})["state"], "completed")
        self.assertEqual(self.remote.call_count, 2)

    def test_unknown(self):
        self.remote.side_effect = TimeoutError("private")
        result = tts.synthesize(**self.args)
        self.assertEqual(result["state"], "pending_or_unknown")
        self.assertNotIn("private", str(result))
        self.assertEqual(tts.synthesize(**self.args), result)
        self.assertEqual(tts.synthesize(**{**self.args, "request_id": "job_0022"})["state"], "duplicate_request")
        self.remote.assert_called_once()

    def test_bad_audio_and_http(self):
        self.remote.side_effect = [(429, {"secret": "never"}), (403, {}), (503, {}), (200, {}), (401, {})]
        for i, expected in enumerate(["quota_or_rate_limit", "access_denied", "pending_or_unknown",
                                      "pending_or_unknown", "authentication_rejected"]):
            result = tts.synthesize(**{**self.args, "request_id": "test_000" + str(i), "text": str(i)})
            self.assertEqual(result["state"], expected)
            self.assertNotIn("never", str(result))
        for invalid in [b"", audio()[:-1], b"RIFF" + bytes(50)]:
            with self.assertRaises((ValueError, wave.Error, EOFError)):
                tts.verify(invalid)

    def test_library(self):
        self.remote.return_value = 200, {"voices": [{"id": "Kore", "private_data": "hidden"}], "next_page_token": "x"}
        example_cursor = "a&b"
        result = dispatch("voice_library", {"language_code": ["zh-CN", "en-US"], "search": "成 熟", "page_token": example_cursor})
        self.assertNotIn("hidden", str(result))
        self.assertEqual(result["next_page_token"], "x")
        route = self.remote.call_args.args[1]
        self.assertIn("page_token=a%26b", route)
        self.assertIn("language_code=zh-CN&language_code=en-US", route)
        self.remote.return_value = 200, {"id": "voice_xx", "sample_audio": {"mime_type": "audio/wav",
                                          "data": base64.b64encode(audio()).decode()}}
        result = dispatch("get_voice_sample", {"voice_id": "voice_xx"})
        self.assertEqual(Path(result["wav"]).read_bytes(), audio())
        with self.assertRaises(ValueError):
            tts.get_voice_sample("voice_../../")
        with self.assertRaises(ValueError):
            tts.library(page_size=999)

    def test_onboard(self):
        with patch("credentials.launch") as launch:
            self.assertEqual(credentials.onboarding()["state"], "configured")
            launch.assert_not_called()
            with patch("credentials.credential", return_value=(None, "missing")):
                credentials.onboarding()
                launch.assert_called_once()

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_dpapi(self):
        path = self.work / "synthetic.dpapi"
        credentials.save(path, "fixture-credential-only")
        self.assertNotIn(b"fixture-credential-only", path.read_bytes())
        self.assertEqual(credentials.protect(path.read_bytes(), decrypt=True), b"fixture-credential-only")

    def test_no_redirect_and_header_only(self):
        with patch("http.client.HTTPSConnection") as connection:
            server = connection.return_value
            response_object = server.getresponse.return_value.__enter__.return_value
            response_object.status = 307
            response_object.read.return_value = b"private redirect body"
            self.assertEqual(transport("synthetic", "interactions", b"{}"), (307, {}))
            server.request.assert_called_once()
            self.assertEqual(server.request.call_args.args, ("POST", "/v1beta/interactions"))
            self.assertEqual(server.request.call_args.kwargs["headers"]["x-goog-api-key"], "synthetic")
            server.close.assert_called_once()

    def test_storage_and_recovery(self):
        self.remote.side_effect = TimeoutError()
        result = tts.synthesize(**self.args)
        target = credentials.home() / "outputs/tts-job_0011.wav"
        target.write_bytes(audio())
        self.assertEqual(tts.receipt(result["request_id"])["state"], "completed")
        self.remote.assert_called_once()

    def test_stdio(self):
        messages = [{"method": "initialize"}, {"method": "tools/list"},
                    {"method": "tools/call", "params": {"name": "list_voices", "arguments": {"query": "温暖"}}}]
        raw = b"".join((json.dumps(dict(msg, id=i, jsonrpc="2.0"), ensure_ascii=False) + "\n").encode()
                       for i, msg in enumerate(messages))
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        child = subprocess.run([sys.executable, "-B", "main.py", "--stdio"], input=raw, capture_output=True,
                               env={**os.environ, "PYTHONIOENCODING": "cp1252"}, creationflags=flags, timeout=15, check=True)
        self.assertEqual(child.stderr, b"")
        replies = [json.loads(line)["result"] for line in child.stdout.decode("utf-8").splitlines()]
        self.assertEqual(len(replies[1]["tools"]), 7)
        self.assertIn("温暖", replies[2]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
