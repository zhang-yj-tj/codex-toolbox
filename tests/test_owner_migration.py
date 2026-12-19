"""Owner transfer: real encrypted receipts and native HTTP routing, no user state."""
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
import importlib.util
import json
import os
import platform
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugins/git-publisher'))
sys.path.insert(0, str(ROOT / 'plugins/toolbox-manager'))
sys.path.insert(0, str(ROOT / 'plugins/plugin-importer'))
from publisher import legacy, native_gogs
from toolbox.catalog import Catalog, DEFAULT_MARKET_SOURCE
from toolbox.storage import ToolboxError
import publisher_bridge

spec = importlib.util.spec_from_file_location('owner_migration_importer', ROOT / 'plugins/plugin-importer/main.py')
importer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(importer)


class OwnerMigrationTests(unittest.TestCase):
    def test_canonical_catalog_plan_and_every_published_plugin_repository(self):
        expected = legacy.ORIGIN + '/zhang-yj/codex-toolbox'
        catalog = Catalog(ROOT)
        self.assertEqual(catalog.marketplace_source, expected + '.git')
        self.assertEqual(DEFAULT_MARKET_SOURCE, expected + '.git')
        self.assertEqual(importer.SOURCE, expected + '.git')
        self.assertEqual(publisher_bridge.SOURCE, expected + '.git')
        self.assertEqual(native_gogs.REPO, '/zhang-yj/codex-toolbox')
        for item in catalog.plugins.values():
            manifest = json.loads((ROOT / item['path'] / 'plugin.json').read_text(encoding='utf-8'))
            self.assertEqual(manifest['repository'], expected, item['id'])
            host = platform.system().lower()
            unsupported = [entry['id'] for entry in (item, *catalog.dependencies(item['id']))
                           if host not in entry.get('platforms', ['windows', 'linux', 'darwin'])]
            if unsupported:
                with self.assertRaisesRegex(ToolboxError, f'Unsupported platform for {unsupported[0]}: {host}'):
                    catalog.plan(item['id'], {})
            else:
                self.assertEqual(catalog.plan(item['id'], {})['marketplace_source'], expected + '.git')

    def test_old_git_dependency_refused_before_execution(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for version in ('0.2.0', '0.2.1', '0.2.2', '0.2.3', '0.2.4'):
                with self.subTest(version=version):
                    (root / 'plugin.json').write_text(json.dumps({'name': 'git-publisher', 'version': version}))
                    with self.assertRaisesRegex(ValueError, r'0\.2\.5\+'):
                        publisher_bridge.verify_root(root, 'unused')

    @unittest.skipUnless(os.name == 'nt', 'Windows current-user DPAPI required')
    def test_both_receipt_generations_shared_without_rewrite_or_prompt(self):
        secret = 'synthetic-migration-only-密码'
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'synthetic.dpapi'
            for source in [importer.LEGACY_CREDENTIAL_SOURCE, importer.SOURCE]:
                receipt = {'source': source, 'username': importer.USERNAME, 'password': secret}
                raw = b'CTB1' + importer.protect(json.dumps(receipt).encode(), source=source)
                path.write_bytes(raw)
                stamp = path.stat().st_mtime_ns
                with patch.object(importer, 'prompt_password', side_effect=AssertionError('No second prompt')):
                    self.assertEqual(importer.Store(path).load(), secret)
                    self.assertEqual(legacy.password(path), secret)
                self.assertEqual(path.read_bytes(), raw)
                self.assertEqual(path.stat().st_mtime_ns, stamp)
            importer.Store(path).save(secret)
            self.assertEqual(legacy.password(path), secret)

    @unittest.skipUnless(os.name == 'nt', 'Windows current-user DPAPI required')
    def test_corrupt_and_different_account_receipts_rejected_and_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'synthetic.dpapi'
            wrong = {'source': importer.LEGACY_CREDENTIAL_SOURCE, 'username': 'synthetic-other-user', 'password': 'synthetic-only'}
            cases = [b'CTB1corrupt', b'CTB1' + importer.protect(json.dumps(wrong).encode(), source=importer.LEGACY_CREDENTIAL_SOURCE)]
            for raw in cases:
                path.write_bytes(raw)
                for read in [lambda: importer.Store(path).load(), lambda: legacy.password(path)]:
                    with self.assertRaises(ValueError):
                        read()
                    self.assertEqual(path.read_bytes(), raw)

    def test_native_issue_read_uses_new_owner_and_refuses_old_route(self):
        paths = []
        report = 'a' * 32
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                paths.append(self.path)
                body = ('<h1 id="issue-title">Synthetic issue</h1>'
                        '<button id="status-button" data-status-val="close"></button>'
                        '<div class="raw-content">PLUGIN-FEEDBACK-ID: ' + report + '\nSynthetic report</div>').encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.object(native_gogs, 'ORIGIN', 'http://127.0.0.1:' + str(server.server_port)):
                remote = native_gogs.Gogs('synthetic-only')
                value = remote.status(7, report)
                self.assertEqual(value['state'], 'open')
                self.assertTrue(value['url'].endswith('/zhang-yj/codex-toolbox/issues/7'))
                old_path = '/' + 'toolbox' + '/codex-toolbox/issues/7'
                with self.assertRaisesRegex(ValueError, 'Invalid fixed-repository'):
                    remote.request(old_path)
            self.assertEqual(paths, ['/zhang-yj/codex-toolbox/issues/7'])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == '__main__':
    unittest.main()
