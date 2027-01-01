from pathlib import Path
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('resource_stage', ROOT / 'services/chaoxing-browser/resource_stage.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
browser_spec = importlib.util.spec_from_file_location('resource_test_browser', ROOT / 'services/chaoxing-browser/browser.py')
browser_module = importlib.util.module_from_spec(browser_spec)
browser_spec.loader.exec_module(browser_module)


class StageTests(unittest.TestCase):
    def test_download_receipt_reuses_completion_and_refuses_conflicting_replay(self):
        class Accounts:
            def ready(self): return 'generation-fixture'
        with tempfile.TemporaryDirectory() as directory:
            browser = browser_module.Browser.__new__(browser_module.Browser)
            browser.data = Path(directory); browser.accounts = Accounts(); calls = []
            browser._browser_request = lambda request, generation: request
            def bridge(request):
                if request.get('operation') == 'inspect':
                    return {'page_id':request['args']['page_id'], 'session':'d'*64}
                binding = request['download_stage']; calls.append(binding['operation_id'])
                target = Path(binding['directory']) / ('.cx-resource-' + binding['operation_id'] + '.part')
                target.write_bytes(b'fixture')
                return {'page_id':request['args']['page_id'], 'resource_id':request['args']['resource_id'],
                        'kind':'attachment', 'extension':'bin', 'mimeType':'application/octet-stream',
                        'operation_id':binding['operation_id'], 'bytes':7, 'account_session':'d'*64,
                        'sha256':hashlib.sha256(b'fixture').hexdigest()}
            browser._bridge = bridge
            args = {'page_id':'fixture-page', 'resource_id':'a'*64, 'request_id':'request-fixture'}
            result = browser._download_resource({'args':args}, 'generation-fixture')
            self.assertEqual(Path(result['path']).read_bytes(), b'fixture')
            self.assertEqual(browser._download_resource({'args':args}, 'generation-fixture')['state'], 'completed')
            self.assertEqual(len(calls), 1)
            Path(result['path']).write_bytes(b'changed')
            self.assertEqual(browser._download_resource({'args':args}, 'generation-fixture')['state'], 'unknown')
            browser._bridge = lambda request: {'page_id':request['args']['page_id'], 'session':'e'*64}
            with self.assertRaisesRegex(ValueError, 'original page or account changed'):
                browser._download_resource({'args':args}, 'generation-fixture')
            with self.assertRaisesRegex(ValueError, 'RESOURCE_REQUEST_CONFLICT'):
                browser._download_resource({'args':{**args, 'resource_id':'b'*64}}, 'generation-fixture')

    def test_pending_receipt_never_replays_unknown_download(self):
        class Accounts:
            def ready(self): return 'generation-fixture'
        with tempfile.TemporaryDirectory() as directory:
            browser = browser_module.Browser.__new__(browser_module.Browser)
            browser.data = Path(directory); browser.accounts = Accounts(); calls = []
            browser._browser_request = lambda request, generation: request
            def bridge(_): calls.append(True); raise ValueError('simulated failure')
            browser._bridge = bridge
            args = {'page_id':'fixture-page', 'resource_id':'a'*64, 'request_id':'request-pending'}
            with self.assertRaisesRegex(ValueError, 'simulated failure'):
                browser._download_resource({'args':args}, 'generation-fixture')
            with self.assertRaisesRegex(ValueError, 'RESOURCE_REQUEST_UNKNOWN'):
                browser._download_resource({'args':args}, 'generation-fixture')
            self.assertEqual(len(calls), 1)

    def test_external_stage_rejects_wrong_digest_before_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            ident = 'c'*32
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                with module.ResourceStage(directory, 50, time.monotonic() + 10, external=True, ident=ident) as stage:
                    stage.path.write_bytes(b'fixture')
                    stage.deliver('out.bin', lambda: True, streamed={'operation_id':ident, 'bytes':7, 'sha256':'0'*64})
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_prepared_delivery_recovers_only_matching_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory); ident = 'd'*32
            receipt = {'operation_id':ident, 'extension':'bin', 'bytes':7, 'sha256':hashlib.sha256(b'fixture').hexdigest()}
            self.assertIsNone(module.recover_delivery(path, ident, receipt))
            (path / (ident+'.bin')).write_bytes(b'incorre')
            self.assertIsNone(module.recover_delivery(path, ident, receipt))
            (path / (ident+'.bin')).write_bytes(b'fixture')
            self.assertEqual(module.recover_delivery(path, ident, receipt)['bytes'],7)

    def test_receipt_write_failure_recovers_only_for_same_account(self):
        class Accounts:
            def ready(self): return 'generation-fixture'
        with tempfile.TemporaryDirectory() as directory:
            browser = browser_module.Browser.__new__(browser_module.Browser)
            browser.data = Path(directory); browser.accounts = Accounts()
            browser._browser_request = lambda request, generation: request
            def bridge(request):
                if request.get('operation') == 'inspect':
                    return {'page_id':request['args']['page_id'], 'session':'d'*64}
                binding = request['download_stage']; target = Path(binding['directory']) / ('.cx-resource-'+binding['operation_id']+'.part')
                target.write_bytes(b'fixture')
                return {'page_id':request['args']['page_id'], 'resource_id':request['args']['resource_id'], 'kind':'attachment',
                        'extension':'bin', 'mimeType':'application/octet-stream', 'operation_id':binding['operation_id'],
                        'bytes':7, 'sha256':hashlib.sha256(b'fixture').hexdigest(), 'account_session':'d'*64}
            browser._bridge = bridge
            args = {'page_id':'fixture-page', 'resource_id':'a'*64, 'request_id':'request-recovery'}
            original = browser_module._stage.write_receipt
            def intermittent(directory, ident, value, **kwargs):
                if value.get('state') == 'completed': raise OSError('synthetic receipt failure')
                return original(directory, ident, value, **kwargs)
            with patch.object(browser_module._stage, 'write_receipt', side_effect=intermittent):
                with self.assertRaisesRegex(ValueError, 'RESOURCE_OUTPUT_ERROR'):
                    browser._download_resource({'args':args}, 'generation-fixture')
            ident = browser_module._stage.operation_id('generation-fixture', args['request_id'])
            stored = browser_module._stage.read_receipt(Path(directory)/'downloads', ident)
            result = browser._view_download_receipt({'args':args}, Path(directory)/'downloads', ident, stored, args['request_id'])
            self.assertEqual(result['state'], 'completed')
            self.assertEqual(Path(result['path']).read_bytes(), b'fixture')

    def test_stream_delivery_and_collision(self):
        with tempfile.TemporaryDirectory() as directory:
            with module.ResourceStage(directory, 8, time.monotonic() + 10) as stage:
                stage.write(b'abc')
                stage.write(b'def')
                result = stage.deliver('file.bin', lambda: True)
            self.assertEqual(Path(result['path']).read_bytes(), b'abcdef')
            self.assertEqual(result['bytes'], 6)
            self.assertEqual(result['sha256'], hashlib.sha256(b'abcdef').hexdigest())
            with self.assertRaises(FileExistsError):
                with module.ResourceStage(directory, 8, time.monotonic() + 10) as stage:
                    stage.write(b'new')
                    stage.deliver('file.bin', lambda: True)
            self.assertEqual(Path(result['path']).read_bytes(), b'abcdef')
            self.assertEqual([p.name for p in Path(directory).iterdir()], ['file.bin'])

    def test_failure_cleans_own_stage_without_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            for action in ('oversize', 'stale', 'traversal', 'timeout'):
                with self.subTest(action=action), self.assertRaises((ValueError, TimeoutError)):
                    with module.ResourceStage(directory, 3, time.monotonic() + (10 if action != 'timeout' else -1)) as stage:
                        stage.write(b'abcd' if action == 'oversize' else b'abc')
                        stage.deliver('../bad' if action == 'traversal' else 'file', lambda: action != 'stale')
                self.assertEqual(list(Path(directory).iterdir()), [])


class DownloadProtocolTests(unittest.TestCase):
    def test_student_stdio_to_http_service_to_node_bridge(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is required for the real bridge subprocess")
        service = ROOT / "services/chaoxing-browser"
        plugin = ROOT / "plugins/chaoxing-toolbox/main.py"
        launch_service = """
import os
from pathlib import Path
import main

main.Browser.maintain_background = lambda self: None
main.Browser.endpoint = lambda self, role: "http://127.0.0.1:1"
main.Browser.package = lambda self: Path(os.environ["CX_TEST_PLAYWRIGHT"])
main.main()
"""
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            runtime = home / "run/chaoxing-browser/runtime.json"
            data = home / "data"
            fixture = home / "playwright.cjs"
            bridge_log = home / "bridge.jsonl"
            # Keep the bridge entry point, stdin parser and page binding real.
            # This stand-in has no browser, accounts or network access.
            fixture.write_text("""
const fs = require('node:fs');
const read = fs.readFileSync;
fs.readFileSync = function (source, ...options) {
  const contents = read(source, ...options);
  if (source !== 0) return contents;
  fs.appendFileSync(process.env.CX_TEST_BRIDGE_LOG, contents + '\\n');
  const request = JSON.parse(contents);
  if (request.args.page_id === 'invalid-bridge-args') {
    request.args.unexpected = true;
  }
  if (request.args.page_id === 'missing-bridge-response') process.exit(1);
  return JSON.stringify(request);
};
exports.chromium = {connectOverCDP: async () => ({
  contexts: () => [{pages: () => []}]
})};
""", encoding="utf-8")
            env = {**os.environ, "TOOLBOX_HOME":str(home), "CHAOXING_NODE":node,
                   "CX_TEST_PLAYWRIGHT":str(fixture), "CX_TEST_BRIDGE_LOG":str(bridge_log),
                   "PYTHONIOENCODING":"cp1252"}
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            with subprocess.Popen(
                [sys.executable, "-B", "-c", launch_service, "--runtime-file", str(runtime), "--data-dir", str(data)],
                cwd=service, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=flags,
            ) as process:
                try:
                    deadline = time.monotonic() + 15
                    while not runtime.is_file() and process.poll() is None and time.monotonic() < deadline:
                        time.sleep(.02)
                    self.assertTrue(runtime.is_file(), "Offline companion did not start")

                    args = {"page_id":"missing-fixture-page", "resource_id":"a"*64, "request_id":"request-fixture-private"}
                    invalid = {**args, "page_id":"invalid-bridge-args", "request_id":"request-invalid-private"}
                    unknown = {**args, "page_id":"missing-bridge-response", "request_id":"request-unknown-private"}
                    status = {"request_id":args["request_id"]}
                    invalid_status = {"request_id":invalid["request_id"]}
                    unknown_status = {"request_id":unknown["request_id"]}
                    calls = [
                        ("download_status", status),
                        ("download_resource", args),
                        ("download_status", status),
                        ("download_resource", args),
                        ("download_resource", {**args, "resource_id":"b"*64}),
                        ("download_resource", invalid),
                        ("download_status", invalid_status),
                        ("download_resource", {**args, "url":"https://invalid.example/test"}),
                        ("download_resource", unknown),
                        ("download_status", unknown_status),
                        ("download_resource", unknown),
                    ]
                    rpc = [{"jsonrpc":"2.0", "id":"initialize", "method":"initialize", "params":{}}]
                    rpc.extend(
                        {"jsonrpc":"2.0", "id":f"下载-{i}", "method":"tools/call",
                         "params":{"name":name, "arguments":arguments}}
                        for i, (name, arguments) in enumerate(calls)
                    )
                    payload = "".join(json.dumps(request, ensure_ascii=False) + "\n" for request in rpc).encode("utf-8")
                    mcp = subprocess.run(
                        [sys.executable, "-B", str(plugin), "--home", str(home), "--role", "student", "--stdio"],
                        input=payload, capture_output=True, env=env, timeout=30, creationflags=flags,
                    )
                    self.assertEqual(mcp.returncode, 0, mcp.stderr)
                    initialized, *responses = [json.loads(line) for line in mcp.stdout.decode("utf-8").splitlines()]
                    self.assertEqual(initialized["result"]["serverInfo"]["name"], "chaoxing-student")
                    self.assertEqual([r["id"] for r in responses], [r["id"] for r in rpc[1:]])
                    results = [r["result"] for r in responses]
                    self.assertEqual([r["isError"] for r in results], [
                        False, True, False, True, True, True, False, True, True, False, True
                    ])
                    messages = [r["content"][0]["text"] for r in results]
                    self.assertEqual(json.loads(messages[0]), {"state":"not_found", **status})
                    self.assertTrue(messages[1].startswith("PAGE_NOT_FOUND:"), messages[1])
                    self.assertEqual(json.loads(messages[2]), {"state":"failed", "code":"PAGE_NOT_FOUND", **status})
                    self.assertTrue(messages[3].startswith("RESOURCE_REQUEST_FAILED:"))
                    self.assertTrue(messages[4].startswith("RESOURCE_REQUEST_CONFLICT:"))
                    self.assertTrue(messages[5].startswith("RESOURCE_DOWNLOAD_ARGUMENTS:"))
                    self.assertEqual(json.loads(messages[6]), {"state":"failed", "code":"RESOURCE_DOWNLOAD_ARGUMENTS", **invalid_status})
                    self.assertTrue(messages[8].startswith("BRIDGE_PROTOCOL_ERROR:"))
                    self.assertEqual(json.loads(messages[9]), {"state":"unknown", **unknown_status})
                    self.assertTrue(messages[10].startswith("RESOURCE_REQUEST_UNKNOWN:"))

                    bridge_input = bridge_log.read_text(encoding="utf-8")
                    requests = [json.loads(line) for line in bridge_input.splitlines()]
                    self.assertEqual([r["args"] for r in requests], [
                        {"page_id":item["page_id"], "resource_id":item["resource_id"]}
                        for item in (args, invalid, unknown)
                    ])
                    receipts = sorted((data / "downloads").iterdir())
                    self.assertEqual(len(receipts), 3)
                    states = []
                    for receipt in receipts:
                        self.assertTrue(receipt.name.startswith(".cx-receipt-"))
                        stored = receipt.read_text(encoding="utf-8")
                        states.append(json.loads(stored)["state"])
                        for request_id in (args["request_id"], invalid["request_id"], unknown["request_id"]):
                            self.assertNotIn(request_id, receipt.name + stored + bridge_input)
                    self.assertCountEqual(states, ["failed", "failed", "running"])
                finally:
                    process.terminate()
                    process.wait(timeout=10)


if __name__ == '__main__':
    unittest.main()
