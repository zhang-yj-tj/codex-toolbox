from pathlib import Path
import hashlib
import importlib.util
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


if __name__ == '__main__':
    unittest.main()
