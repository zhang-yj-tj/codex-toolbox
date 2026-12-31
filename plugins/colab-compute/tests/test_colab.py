import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from unittest.mock import patch
import threading
import queue
import subprocess
import sys
import os
import io
from contextlib import nullcontext

import auth
import colab
import transfer
import main
import interaction_launcher
import native_ui
from http.server import HTTPServer


SPEC = {'variant': 'VARIANT_CPU', 'accelerator': 'NONE', 'shape': 'SHAPE_STANDARD'}


class FakeClient:
    def creation_rejection(self, runtime):
        return None

    def __init__(self, fail=None):
        self.fail = fail
        self.active = set()
        self.calls = []

    def call(self, name, args, timeout=30):
        self.calls.append(name)
        if name == 'list_runtime_specs':
            return {'runtimeSpecs': [{'key': SPEC, 'eligible': True}]}
        if name == 'create_runtime':
            self.active.add('runtimes/' + args['runtimeId'])
        if name == self.fail:
            raise OSError('simulated failure')
        if name == 'execute_code':
            return {'stdout': 'ok'}
        if name == 'delete_runtime':
            self.active.discard(args['name'])
        if name == 'list_runtimes':
            return {'runtimes': [{'name': x} for x in self.active]}
        return {}


class LifecycleTests(unittest.TestCase):
    def archive_case(self, responses):
        from unittest.mock import MagicMock
        record = self.journal.create()
        job = record['id']
        self.journal.update(job, 'running')
        def response(status, data):
            reply = MagicMock(status=status)
            reply.read.return_value = data
            return reply
        tls = MagicMock()
        tls.getresponse.side_effect = [response(*row) if isinstance(row, tuple) else row for row in responses]
        with patch.object(auth, 'load', return_value={'project': 'test'}), \
                patch.object(auth, 'access_token', return_value='test'), \
                patch.object(colab.request, 'getproxies', return_value={}), \
                patch.object(colab.http.client, 'HTTPSConnection', return_value=tls):
            client = colab.Client('fixture')
            cleanup = colab.close_owned(client, self.journal, job, archive=True)
        return job, cleanup, [(call.args[0], call.args[1]) for call in tls.request.call_args_list]

    def test_archive_requires_owned_delete_then_exact_confirmed_absence(self):
        job, cleanup, calls = self.archive_case([
            (200, b'{}'), (404, b'{"error":{"code":404,"status":"NOT_FOUND"}}')])
        self.assertEqual(cleanup['state'], 'closed')
        self.assertEqual(self.journal.get(job)['state'], 'closed')
        path = '/v1beta/runtimes/codex-' + job
        self.assertEqual(calls, [('DELETE', path + '?allowMissing=true'), ('GET', path)])

    def test_archive_unknowns_keep_journal_and_do_not_replay(self):
        for reply in [TimeoutError(), (404, b'{}'), (404, b'{"error":{"status":"NOT_FOUND","code":403}}'),
                      (200, b'{}'), (503, b'{}'), (302, b'{}'), (404, b'not JSON')]:
            with self.subTest(reply=reply):
                job, cleanup, calls = self.archive_case([(200, b'{}'), reply])
                self.assertEqual(cleanup['state'], 'cleanup_pending')
                self.assertEqual(self.journal.get(job)['state'], 'closing')
                self.assertEqual([method for method, _ in calls], ['DELETE', 'GET'])
        job, result, calls = self.archive_case([TimeoutError()])
        self.assertEqual(result['state'], 'cleanup_pending')
        self.assertEqual(len(calls), 1)
        with patch.object(colab.Client, 'archive_close', return_value=False) as verify:
            colab.close_owned(colab.Client.__new__(colab.Client), self.journal, job, archive=True)
            verify.assert_called_once_with('runtimes/codex-' + job, verify_only=True)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.journal = colab.Journal(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_success_closes_and_reads_back(self):
        client = FakeClient()
        result = colab.execute_once(client, self.journal, SPEC, 'print(1)')
        self.assertEqual((result['state'], result['cleanup']), ('completed', 'closed'))
        self.assertFalse(client.active)
        self.assertEqual(client.calls[-2:], ['delete_runtime', 'list_runtimes'])

    def test_execution_failure_still_closes(self):
        client = FakeClient('execute_code')
        result = colab.execute_once(client, self.journal, SPEC, 'print(1)')
        self.assertEqual((result['state'], result['cleanup']), ('outcome_unknown', 'closed'))
        self.assertEqual(client.calls.count('execute_code'), 1)

    def disconnected_run(self, replies):
        class Service(FakeClient):
            def call(self, name, args, timeout=30):
                if name == 'execute_code':
                    self.calls.append(name)
                    self.code = args['code']
                    raise colab.RemoteError('HTTP_502')
                return super().call(name, args, timeout)
        class Body(io.BytesIO):
            status = 200

        client = Service()
        paths = []
        def read(req, timeout):
            self.assertTrue(client.active)
            self.assertEqual(req.get_method(), 'GET')
            paths.append(urlsplit(req.full_url).path)
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return Body(reply)

        code = 'raise RuntimeError("synthetic")'
        destination = Path(self.temp.name) / 'verified.bin'
        outputs = [{'remote': '/content/result.bin', 'local': str(destination)}]
        with patch.object(transfer, 'connection', return_value=('https://example.invalid', 'dummy')), \
             patch.object(transfer.request, 'build_opener') as opener, patch.object(colab.time, 'sleep'):
            opener.return_value.open.side_effect = read
            result = colab.execute_once(client, self.journal, SPEC, code, outputs=outputs, completion_id='a'*32)
        self.assertEqual(client.code, code)
        self.assertEqual(client.calls.count('execute_code'), 1)
        self.assertEqual(client.calls[-2:], ['delete_runtime', 'list_runtimes'])
        self.assertEqual((result['state'], result['execution_error'], result['cleanup']), ('outcome_unknown', 'HTTP_502', 'closed'))
        self.assertFalse(client.active)
        self.assertFalse(list(Path(self.temp.name).glob('.colab-download-*')))
        return result, paths, destination

    def test_disconnected_job_only_reads_marker_and_verified_files(self):
        data = b'verified data'
        marker = {'id': 'a'*32, 'files': [{'remote': '/content/result.bin', 'bytes': len(data),
                                          'sha256': transfer.hashlib.sha256(data).hexdigest()}]}
        missing = HTTPError('https://example.invalid', 404, 'not ready', None, None)
        result, paths, target = self.disconnected_run([missing, json.dumps(marker).encode(), data])
        expected = '/files/content/codex-done-' + 'a'*32 + '.json'
        self.assertEqual(paths, [expected, expected, '/files/content/result.bin'])
        self.assertEqual(result['output_recovery'], 'verified')
        self.assertNotIn('unsaved_outputs', result)
        self.assertEqual(target.read_bytes(), data)
        self.assertEqual(self.journal.get(result['id'])['outputs'], [])

    def test_default_worker_code_publishes_only_after_success_and_recovers_without_replay(self):
        root = Path(self.temp.name)
        (root / 'account.dpapi').write_bytes(b'synthetic')
        remote = '/content/结果.txt'
        target = root / 'local.txt'
        nonce = 'd' * 32
        code = "from pathlib import Path\nPath('/content/结果.txt').write_bytes(b'finished')"
        outputs = [{'remote': remote, 'local': str(target)}]
        with patch.object(main, 'HOME', root), patch.object(auth, 'save') as save, patch.object(main, 'spawn'):
            main.start_job(nonce, SPEC, code, outputs=outputs)
        payload = save.call_args.args[1]
        self.assertNotIn(str(target), payload['code'])
        marker = root / Path(transfer.marker_path(nonce)).name
        def locally(script):
            # Map the kernel's /content directory to an isolated local fixture.
            replace = os.replace
            temp_file = tempfile.NamedTemporaryFile
            with patch('pathlib.Path', side_effect=lambda value: root / value.split('/')[-1]), \
                 patch.object(tempfile, 'NamedTemporaryFile', side_effect=lambda **kw: temp_file(dir=root, delete=False)), \
                 patch.object(os, 'replace', side_effect=lambda src, dst: replace(src, root / Path(dst).name)):
                exec(script, {})

        with self.assertRaises(RuntimeError):
            locally(transfer.append_completion(code + '\nraise RuntimeError()', nonce, outputs))
        self.assertFalse(marker.exists())
        locally(transfer.append_completion('pass', nonce, outputs + [{'remote': '/content/missing'}]))
        self.assertFalse(marker.exists())

        class Service(FakeClient):
            def call(self, name, args, timeout=30):
                if name == 'execute_code':
                    self.calls.append(name)
                    locally(args['code'])
                    raise colab.RemoteError('HTTP_502')
                return super().call(name, args, timeout)

        class Body(io.BytesIO):
            status = 200

        def read(req, timeout):
            self.assertEqual(req.get_method(), 'GET')
            if req.full_url.endswith(marker.name):
                return Body(marker.read_bytes())
            self.assertTrue(req.full_url.endswith(transfer.remote_name(remote)))
            return Body((root / '结果.txt').read_bytes())

        client = Service()
        with patch.object(transfer, 'connection', return_value=('https://example.invalid', 'dummy')), \
             patch.object(transfer.request, 'build_opener') as opener:
            opener.return_value.open.side_effect = read
            result = colab.execute_once(client, self.journal, **payload)
        self.assertEqual(client.calls.count('execute_code'), 1)
        self.assertEqual((result['state'], result['output_recovery'], result['cleanup']), ('outcome_unknown', 'verified', 'closed'))
        self.assertEqual(target.read_bytes(), b'finished')

    def test_read_only_recovery_survives_a_transient_lookup_and_isolates_bad_outputs(self):
        outputs = [{'remote': '/content/' + name, 'local': str(Path(self.temp.name) / name)}
                   for name in ('a', 'b')]
        job = self.journal.create(outputs)
        result = {}
        with patch.object(transfer, 'read_manifest', side_effect=[colab.RemoteError('HTTP_502'), [{}, {}]]), \
             patch.object(transfer, 'download', side_effect=[ValueError('bad'), {'bytes': 5}]), \
             patch.object(colab.time, 'sleep') as sleep:
            colab.recover_disconnected(FakeClient(), self.journal, job, 'a' * 32, outputs, result)
        sleep.assert_called_once()
        self.assertEqual(result, {'output_recovery': 'unverified', 'files': [{'bytes': 5}]})
        self.assertEqual(self.journal.get(job['id'])['outputs'], outputs[:1])

    def test_invalid_or_incomplete_marker_never_selects_another_path(self):
        item = {'remote': '/content/result.bin', 'bytes': 3, 'sha256': 'a'*64}
        for value in [
            {'id': 'b'*32, 'files': [item]}, {'id': 'a'*32, 'files': []},
            {'id': 'a'*32, 'files': [item, item]}, {'id': 'a'*32, 'files': [dict(item, remote='/content/other')]},
            {'id': 'a'*32, 'files': [dict(item, bytes=True)]},
            {'id': 'a'*32, 'files': [dict(item, bytes=transfer.MAX_DOWNLOAD + 1)]},
            {'id': 'a'*32, 'files': [dict(item, sha256='x'*64)]},
            {'id': 'a'*32, 'files': [dict(item, local='unknown')]},
        ]:
            result, paths, target = self.disconnected_run([json.dumps(value).encode()])
            self.assertEqual((result['output_recovery'], len(paths)), ('invalid_marker', 1))
            self.assertFalse(target.exists())
            self.assertEqual(len(result['unsaved_outputs']), 1)
        for bad in (b'{' , b'x'*16385, b'{"id":"a","id":"b","files":[]}'):
            result, paths, target = self.disconnected_run([bad])
            self.assertEqual(result['output_recovery'], 'invalid_marker')
            self.assertFalse(target.exists())

    def test_corrupt_or_unavailable_file_never_reaches_destination(self):
        item = {'remote': '/content/result.bin', 'bytes': 3, 'sha256': transfer.hashlib.sha256(b'abc').hexdigest()}
        for response in (b'xyz', b'ab', b'abcd', OSError('synthetic-private')):
            marker = json.dumps({'id': 'a'*32, 'files': [item]}).encode()
            result, paths, target = self.disconnected_run([marker, response])
            self.assertEqual(result['output_recovery'], 'unverified')
            self.assertNotIn('synthetic-private', json.dumps(result))
            self.assertFalse(target.exists())
            self.assertEqual(len(result['unsaved_outputs']), 1)

    def test_marker_wait_is_bounded_and_does_not_download_without_proof(self):
        clock = [0]
        def advance(delay):
            clock[0] += delay
        target = str(Path(self.temp.name) / 'missing.bin')
        outputs = [{'remote': '/content/result.bin', 'local': target}]
        for reply in (None, OSError('private')):
            clock[0] = 0
            client = FakeClient('execute_code')
            with patch.object(transfer, 'read_manifest', side_effect=[reply] * 60) as read, \
                 patch.object(transfer, 'download') as download, patch.object(colab.time, 'monotonic', side_effect=lambda: clock[0]), \
                 patch.object(colab.time, 'sleep', side_effect=advance):
                result = colab.execute_once(client, self.journal, SPEC, 'pass', outputs=outputs, completion_id='a'*32)
            self.assertEqual(read.call_count, 60)
            self.assertEqual(clock[0], 300)
            self.assertEqual((result['state'], result['cleanup'], result['output_recovery']), ('outcome_unknown', 'closed', 'marker_timeout'))
            download.assert_not_called()

    def test_invalid_completion_contract_rejected_before_creation(self):
        output = {'remote': '/content/test', 'local': str(Path(self.temp.name) / 'file')}
        client = FakeClient()
        for nonce, outputs in [('a'*31, [output]), ('a'*32, []), ('a'*32, [output, output]),
                               ('b'*32, [dict(output, remote=transfer.marker_path('b'*32))])]:
            with self.assertRaises(ValueError):
                colab.execute_once(client, self.journal, SPEC, 'pass', outputs=outputs, completion_id=nonce)
        self.assertNotIn('create_runtime', client.calls)

    def test_recovery_keeps_existing_destination_and_never_downloads_it(self):
        target = Path(self.temp.name) / 'verified.bin'
        item = {'remote': '/content/result.bin', 'bytes': 3, 'sha256': transfer.hashlib.sha256(b'abc').hexdigest()}
        marker = json.dumps({'id': 'a'*32, 'files': [item]}).encode()
        original = transfer.read_manifest
        def concurrent_writer(*args):
            target.write_bytes(b'existing')
            return original(*args)
        with patch.object(transfer, 'read_manifest', side_effect=concurrent_writer):
            result, paths, dest = self.disconnected_run([marker])
        self.assertEqual(dest.read_bytes(), b'existing')
        self.assertEqual(len(paths), 1)
        self.assertEqual(result['output_recovery'], 'unverified')
        self.assertEqual(len(result['unsaved_outputs']), 1)

    def test_failed_cleanup_after_marker_error_stays_pending(self):
        class Interrupted(FakeClient):
            def call(self, name, args, timeout=30):
                if name == 'execute_code':
                    self.calls.append(name)
                    raise TimeoutError('private')
                return super().call(name, args, timeout)
        client = Interrupted('delete_runtime')
        target = str(Path(self.temp.name) / 'unavailable.bin')
        with patch.object(transfer, 'read_manifest', side_effect=ValueError('invalid')):
            result = colab.execute_once(client, self.journal, SPEC, 'pass',
                                        outputs=[{'remote': '/content/result.bin', 'local': target}], completion_id='a'*32)
        self.assertEqual((result['cleanup'], result['state']), ('cleanup_pending', 'outcome_unknown'))
        self.assertEqual(self.journal.get(result['id'])['state'], 'cleanup_pending')
        self.assertEqual(client.calls.count('execute_code'), 1)

    def test_unknown_execution_closes_and_reports_unsaved(self):
        client = FakeClient('execute_code')
        destination = str(Path(self.temp.name) / 'result.bin')
        with patch.object(transfer, 'download') as download:
            result = colab.execute_once(client, self.journal, SPEC, 'print(1)', outputs=[{'remote': '/content/result.bin', 'local': destination}])
        self.assertEqual(result['cleanup'], 'closed')
        self.assertEqual(len(result['unsaved_outputs']), 1)
        self.assertIn('delete_runtime', client.calls)
        download.assert_not_called()

    def test_crashed_running_job_with_outputs_is_closed(self):
        client = FakeClient()
        job = self.journal.create([{'remote': '/content/result.bin', 'local': str(Path(self.temp.name) / 'result.bin')}])
        self.journal.update(job['id'], 'running')
        client.active.add(job['runtime'])
        result = colab.close_owned(client, self.journal, job['id'])
        self.assertEqual(result['state'], 'closed')
        self.assertIn('delete_runtime', client.calls)
        self.assertEqual(len(self.journal.get(job['id'])['outputs']), 1)

    def test_unknown_create_closes_only_if_observed(self):
        client = FakeClient('create_runtime')
        result = colab.execute_once(client, self.journal, SPEC, 'print(1)')
        self.assertEqual(result['cleanup'], 'closed')
        self.assertFalse(client.active)

    def test_unknown_create_without_remote_evidence_stays_pending(self):
        client = FakeClient()
        job = self.journal.create()
        result = colab.close_owned(client, self.journal, job['id'])
        self.assertEqual(result['state'], 'creation_unresolved')
        self.assertNotIn('delete_runtime', client.calls)
        self.assertEqual(len(self.journal.pending()), 1)

    def run_with_tool_responses(self, responses, tool='create_runtime', outputs=None):
        service = FakeClient()
        requests = []

        def rpc(method, params, timeout):
            name, args = params['name'], params['arguments']
            if name == tool:
                requests.append(json.loads(json.dumps(args)))
                if responses:
                    reply = responses.pop(0)
                    if isinstance(reply, Exception):
                        raise reply
                    return reply
            return {'structuredContent': service.call(name, args, timeout)}

        with patch.object(auth, 'load', return_value={'project': 'example'}):
            client = colab.Client('unused')
        with patch.object(client, 'open'), patch.object(client, 'rpc', side_effect=rpc), \
             patch.object(client, 'creation_rejection', return_value=None):
            result = colab.execute_once(client, self.journal, SPEC, 'print(1)', outputs=outputs)
        return result, requests, service

    def test_execution_continues_on_explicit_status_and_saves_before_close(self):
        deadline = {'isError': True, 'structuredContent': {'error': {'status': 'DEADLINE_EXCEEDED'}}}
        unavailable = {'isError': True, 'content': [{'type': 'text', 'text': 'UNAVAILABLE: private'}]}
        target = str(Path(self.temp.name) / 'synthetic.txt')
        outputs = [{'remote': '/content/synthetic.txt', 'local': target}]
        with patch.object(colab.time, 'sleep') as sleep, patch.object(transfer, 'download', return_value={'path': target}) as download:
            result, calls, service = self.run_with_tool_responses([deadline, unavailable], 'execute_code', outputs)
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls, [calls[0]] * 3)
        self.assertIn('session', calls[0])
        self.assertNotIn('runtime', calls[0])
        self.assertTrue(calls[0]['executionId'])
        self.assertEqual((result['state'], result['cleanup']), ('completed', 'closed'))
        self.assertEqual(result['execution_reattachments'], 2)
        self.assertEqual(result['files'], [{'path': target}])
        self.assertNotIn('unsaved_outputs', result)
        self.assertEqual(service.calls.count('execute_code'), 1)
        self.assertEqual(service.calls.count('create_runtime'), 1)
        self.assertEqual(service.calls.count('delete_runtime'), 1)
        download.assert_called_once()
        sleep.assert_called_once_with(2)

    def test_ambiguous_execution_never_resends_even_after_a_deadline(self):
        deadline = {'isError': True, 'structuredContent': {'status': 'DEADLINE_EXCEEDED'}}
        for replies, expected in [
            ([deadline] * 3, 'DEADLINE_EXCEEDED'),
            ([deadline, TimeoutError('private')], 'CLIENT_TIMEOUT'),
            ([OSError('private')], 'TRANSPORT_ERROR'),
            ([{'isError': True, 'structuredContent': {'status': 'RESOURCE_EXHAUSTED'}}], 'RESOURCE_EXHAUSTED'),
            ([{'isError': True, 'content': [{'type': 'text', 'text': 'maybe UNAVAILABLE: private'}]}], 'REMOTE_TOOL_ERROR'),
            ([{'isError': True, 'structuredContent': {'status': 'UNAVAILABLE'},
               'content': [{'type': 'text', 'text': 'DEADLINE_EXCEEDED'}]}], 'REMOTE_TOOL_ERROR'),
            ([colab.RemoteError('HTTP_503')], 'HTTP_503'),
        ]:
            with self.subTest(expected=expected):
                count = len(replies)
                result, calls, service = self.run_with_tool_responses(replies, 'execute_code')
                self.assertEqual(len(calls), count)
                self.assertEqual((result['state'], result['cleanup']), ('outcome_unknown', 'closed'))
                self.assertEqual(result['execution_error'], expected)
                self.assertNotIn('private', json.dumps(result))
                self.assertFalse(service.active)

    def test_execution_error_in_successful_response_is_not_a_retry_signal(self):
        reply = {'structuredContent': {'executionError': 'DEADLINE_EXCEEDED', 'stderr': 'UNAVAILABLE'}}
        result, calls, service = self.run_with_tool_responses([reply], 'execute_code')
        self.assertEqual(len(calls), 1)
        self.assertEqual((result['state'], result['cleanup']), ('execution_failed', 'closed'))
        self.assertFalse(service.active)

    def test_explicit_create_rejections_are_terminal_and_sanitized(self):
        for code, response in [
            ('FAILED_PRECONDITION', {'structuredContent': {'error': {'status': 'FAILED_PRECONDITION', 'message': 'private'}}}),
            ('RESOURCE_EXHAUSTED', {'content': [{'type': 'text', 'text': 'RESOURCE_EXHAUSTED: private'}]}),
        ]:
            with self.subTest(code=code):
                result, creates, service = self.run_with_tool_responses([{'isError': True, **response}])
                self.assertEqual((result['state'], result['cleanup']), ('creation_failed', 'not_created'))
                self.assertEqual(result['creation_error'], code)
                self.assertNotIn('private', json.dumps(result))
                self.assertEqual(len(creates), 1)
                self.assertEqual(service.calls, ['list_runtime_specs'])
                self.assertFalse(self.journal.pending())
                self.assertEqual(colab.close_owned(service, self.journal, result['id'])['state'], 'not_created')

    def test_deadline_waits_once_with_identical_request_and_executes_once(self):
        deadline = {'isError': True, 'content': [{'type': 'text', 'text': '{"status":"DEADLINE_EXCEEDED"}'}]}
        result, creates, service = self.run_with_tool_responses([deadline])
        self.assertEqual((result['state'], result['cleanup']), ('completed', 'closed'))
        self.assertNotIn('creation_error', result)
        self.assertEqual(len(creates), 2)
        self.assertEqual(creates[0], creates[1])
        self.assertEqual(creates[0]['requestId'], self.journal.get(result['id'])['request_id'])
        self.assertEqual(service.calls.count('execute_code'), 1)
        self.assertFalse(service.active)

    def test_deadline_then_rejection_or_lost_response_preserves_pending_create(self):
        deadline = {'isError': True, 'structuredContent': {'status': 'DEADLINE_EXCEEDED'}}
        for second in (deadline, OSError('network'), {'isError': True, 'structuredContent': {'status': 'RESOURCE_EXHAUSTED'}}):
            result, creates, service = self.run_with_tool_responses([deadline, second])
            self.assertEqual(len(creates), 2)
            self.assertEqual(creates[0], creates[1])
            self.assertEqual((result['state'], result['cleanup']), ('outcome_unknown', 'creation_unresolved'))
            self.assertEqual(service.calls, ['list_runtime_specs', 'list_runtimes', 'get_runtime'])
            self.assertIn(result['creation_wait_error'], ('DEADLINE_EXCEEDED', 'TRANSPORT_ERROR', 'RESOURCE_EXHAUSTED'))
            self.assertEqual(self.journal.get(result['id'])['state'], 'creating')

    def test_ambiguous_create_is_never_replayed_or_inferred_from_empty_list(self):
        for reply in (OSError('network'), {'isError': True, 'content': [{'type': 'text', 'text': 'maybe RESOURCE_EXHAUSTED'}]},
                      {'isError': True, 'structuredContent': {'status': 'FAILED_PRECONDITION'},
                       'content': [{'type': 'text', 'text': 'DEADLINE_EXCEEDED'}]}):
            result, creates, service = self.run_with_tool_responses([reply])
            self.assertEqual((result['state'], result['cleanup']), ('outcome_unknown', 'creation_unresolved'))
            self.assertEqual(len(creates), 1)
            self.assertEqual(service.calls, ['list_runtime_specs', 'list_runtimes', 'get_runtime'])
            self.assertIn(result['creation_error'], ('TRANSPORT_ERROR', 'REMOTE_TOOL_ERROR'))
            self.assertNotIn('network', json.dumps(result))
            self.assertEqual(self.journal.get(result['id'])['state'], 'creating')

    def test_old_create_direct_lookup_is_evidence_only_for_the_owned_name(self):
        job = self.journal.create()
        client = FakeClient()
        for reply in (colab.RemoteError('NOT_FOUND'), {'name': 'runtimes/other'}, {'name': job['runtime']}):
            with patch.object(client, 'call', side_effect=[{'runtimes': []}, reply, {}, {'runtimes': []}]) as call:
                result = colab.close_owned(client, self.journal, job['id'])
                self.assertEqual(call.call_args_list[1].args, ('get_runtime', {'name': job['runtime']}))
                if isinstance(reply, Exception):
                    self.assertEqual(result['runtime_observation'], 'not_found_now')
                if isinstance(reply, dict) and reply['name'] == job['runtime']:
                    self.assertEqual(result['state'], 'closed')
                    self.assertEqual(call.call_args_list[2].args, ('delete_runtime', {'name': job['runtime'], 'allowMissing': True}))
                else:
                    self.assertEqual(result['state'], 'creation_unresolved')
                    self.assertEqual(call.call_count, 2)
                    self.assertEqual(self.journal.get(job['id'])['state'], 'creating')

    def test_historical_operation_refines_only_the_matching_receipt_and_keeps_original(self):
        job = self.journal.create([{'remote': '/content/a', 'local': 'sample'}])
        client = FakeClient('get_runtime')
        proof = {'operation': 'operations/example', 'creation_error': 'FAILED_PRECONDITION'}
        with patch.object(client, 'creation_rejection', return_value=proof) as lookup:
            result = colab.close_owned(client, self.journal, job['id'])
            lookup.assert_called_once_with(job['runtime'])
            self.assertEqual(colab.close_owned(client, self.journal, job['id']), result)
        self.assertEqual(result, {'id': job['id'], 'state': 'not_created', **proof})
        self.assertEqual(client.calls, ['list_runtimes', 'get_runtime'])
        self.assertEqual(self.journal.get(job['id'])['outputs'], [])
        self.assertFalse(self.journal.pending())
        home = Path(self.temp.name)
        (home / 'requests').mkdir()
        request_id = 'f' * 32
        receipt = home / 'requests' / (request_id + '.result')
        receipt.write_bytes(b'original')
        original = {'state': 'outcome_unknown', 'id': job['id'], 'cleanup': 'creation_unresolved'}
        with patch.object(main, 'HOME', home), patch.object(auth, 'load', return_value=original):
            current = main.job_status(request_id)
            self.assertEqual((current['state'], current['cleanup']), ('creation_failed', 'not_created'))
            self.assertEqual(current['creation_error'], proof['creation_error'])
            self.assertEqual(receipt.read_bytes(), b'original')
            self.assertEqual(original['state'], 'outcome_unknown')
            original['id'] = '0' * 32
            self.assertEqual(main.job_status(request_id)['state'], 'outcome_unknown')

    def test_evidence_unavailable_leaves_creation_pending_with_no_write(self):
        job = self.journal.create()
        client = FakeClient('get_runtime')
        with patch.object(client, 'creation_rejection', side_effect=colab.RemoteError('HTTP_503')):
            result = colab.close_owned(client, self.journal, job['id'])
        self.assertEqual(result['operation_lookup_error'], 'HTTP_503')
        self.assertEqual(self.journal.get(job['id'])['state'], 'creating')
        self.assertEqual(client.calls, ['list_runtimes', 'get_runtime'])

    def test_invalid_list_is_not_cleanup_evidence(self):
        for reply in ({'error': 'unknown'}, {'runtimes': [{}]}, {'runtimes': None}):
            job = self.journal.create()
            self.journal.update(job['id'], 'running')
            with patch.object(FakeClient, 'call', side_effect=[{}, reply]):
                self.assertEqual(colab.close_owned(FakeClient(), self.journal, job['id'])['state'], 'cleanup_pending')

    def test_failed_delete_is_pending(self):
        client = FakeClient('delete_runtime')
        result = colab.execute_once(client, self.journal, SPEC, 'print(1)')
        self.assertEqual(result['cleanup'], 'cleanup_pending')
        self.assertEqual(len(self.journal.pending()), 1)

    def test_unknown_delete_readback_precedes_any_retry(self):
        class UnknownDelete(FakeClient):
            def call(self, name, args, timeout=30):
                if name == 'delete_runtime':
                    self.calls.append(name)
                    self.active.discard(args['name'])
                    raise OSError('response lost')
                return super().call(name, args, timeout)
        client = UnknownDelete()
        result = colab.execute_once(client, self.journal, SPEC, 'print(1)')
        self.assertEqual(result['cleanup'], 'cleanup_pending')
        result = colab.close_owned(client, self.journal, result['id'])
        self.assertEqual(result['state'], 'closed')
        self.assertEqual(client.calls.count('delete_runtime'), 1)
        self.assertEqual(client.calls[-1], 'list_runtimes')

    def test_expired_auth_during_cleanup_is_reported_without_false_success(self):
        class ExpiredOnDelete(FakeClient):
            def call(self, name, args, timeout=30):
                if name == 'delete_runtime':
                    raise auth.AuthenticationRequired()
                return super().call(name, args, timeout)
        client = ExpiredOnDelete()
        result = colab.execute_once(client, self.journal, SPEC, 'print(1)')
        self.assertEqual(result['cleanup'], 'cleanup_pending')
        self.assertTrue(result['authentication_required'])
        self.assertTrue(client.active)

    def test_unrelated_runtime_is_never_touched(self):
        client = FakeClient()
        client.active.add('runtimes/user-existing')
        result = colab.execute_once(client, self.journal, SPEC, 'print(1)')
        self.assertEqual(result['cleanup'], 'closed')
        self.assertEqual(client.active, {'runtimes/user-existing'})

    def test_ineligible_spec_creates_nothing(self):
        client = FakeClient()
        with self.assertRaises(ValueError):
            colab.execute_once(client, self.journal, {}, 'print(1)')
        self.assertEqual(self.journal.pending(), [])

    def test_output_download_failure_still_closes(self):
        client = FakeClient()
        destination = str(Path(self.temp.name) / 'result.bin')
        with patch.object(transfer, 'download', side_effect=OSError('network')):
            result = colab.execute_once(client, self.journal, SPEC, 'print(1)', outputs=[{'remote': '/content/result.bin', 'local': destination}])
        self.assertEqual(result['cleanup'], 'closed')
        self.assertTrue(result['output_incomplete'])
        self.assertEqual(len(result['unsaved_outputs']), 1)
        self.assertFalse(client.active)
        self.assertIn('delete_runtime', client.calls)

    def test_successful_download_precedes_deletion(self):
        client = FakeClient()
        destination = str(Path(self.temp.name) / 'result.bin')
        def download(*args):
            self.assertNotIn('delete_runtime', client.calls)
            return {'path': destination, 'bytes': 1}
        with patch.object(transfer, 'download', side_effect=download):
            result = colab.execute_once(client, self.journal, SPEC, 'print(1)', outputs=[{'remote': '/content/result.bin', 'local': destination}])
        self.assertEqual(result['cleanup'], 'closed')

    def test_closed_job_does_not_pretend_outputs_are_recoverable(self):
        client = FakeClient()
        destination = str(Path(self.temp.name) / 'result.bin')
        with patch.object(transfer, 'download', side_effect=OSError('network')):
            result = colab.execute_once(client, self.journal, SPEC, 'print(1)', outputs=[{'remote': '/content/result.bin', 'local': destination}])
        with self.assertRaises(ValueError):
            colab.recover_outputs(client, self.journal, result['id'])

    def test_rejects_remote_path_traversal(self):
        for path in ('/content/../secret', '/etc/passwd', '/content/a\\b'):
            with self.assertRaises(ValueError):
                transfer.remote_name(path)


class AuthTests(unittest.TestCase):
    def test_pkce_and_state(self):
        url, state, verifier = auth.authorization('test-client', 'http://127.0.0.1:1234/callback')
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query['state'], [state])
        self.assertEqual(query['code_challenge_method'], ['S256'])
        self.assertNotIn(verifier, url)
        self.assertEqual(query['scope'], [auth.SCOPE])

    def test_client_configuration_is_local_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as home:
            source = Path(home) / 'synthetic.json'
            source.write_text(json.dumps({'installed': {'project_id': 'test-project', 'client_id': 'example.apps.googleusercontent.com', 'client_secret': 'synthetic'}}), encoding='utf-8')
            destination = Path(home) / 'private'
            with patch.object(auth, 'crypt', side_effect=lambda data, decrypt=False: data):
                result = auth.prepare_app(source, destination)
                self.assertEqual(result, {'state': 'configured'})
                self.assertEqual(auth.load(destination / 'app.dpapi')['project_id'], 'test-project')
                with self.assertRaises(ValueError):
                    auth.prepare_app(source, destination)

    def test_reauthorization_does_not_switch_google_account(self):
        with tempfile.TemporaryDirectory() as home, patch.object(auth, 'crypt', side_effect=lambda data, decrypt=False: data):
            auth.save_account(home, {'subject': 'owner-a', 'refresh_token': 'synthetic-one'})
            with self.assertRaisesRegex(RuntimeError, 'GOOGLE_ACCOUNT_MISMATCH'):
                auth.save_account(home, {'subject': 'owner-b', 'refresh_token': 'synthetic-two'})
            self.assertEqual(auth.load(Path(home) / 'account.dpapi')['subject'], 'owner-a')
            auth.save_account(home, {'subject': 'owner-a', 'refresh_token': 'synthetic-new'})
            self.assertEqual(auth.load(Path(home) / 'account.dpapi')['refresh_token'], 'synthetic-new')

    def test_only_invalid_grant_requests_reauthentication(self):
        invalid = HTTPError('https://example.invalid', 400, 'error', {}, io.BytesIO(b'{"error":"invalid_grant"}'))
        with patch('urllib.request.urlopen', side_effect=invalid):
            with self.assertRaises(auth.AuthenticationRequired):
                auth.token_request({'grant_type': 'refresh_token'})
        unavailable = HTTPError('https://example.invalid', 503, 'error', {}, io.BytesIO(b'{}'))
        with patch('urllib.request.urlopen', side_effect=unavailable):
            with self.assertRaises(RuntimeError) as failure:
                auth.token_request({'grant_type': 'refresh_token'})
            self.assertNotIsInstance(failure.exception, auth.AuthenticationRequired)

    def test_exchange_uses_identity_and_does_not_require_desktop_secret(self):
        with patch.object(auth, 'token_request', return_value={'access_token':'synthetic-access','refresh_token':'synthetic-refresh','expires_in':3600}) as token, \
             patch.object(auth, 'subject', return_value='synthetic-user'):
            credentials = auth.exchange('client', '', 'http://127.0.0.1/callback', 'synthetic-code', 'synthetic-verifier')
        self.assertEqual(credentials['subject'], 'synthetic-user')
        self.assertNotIn('client_secret', token.call_args.args[0])

    def test_native_callback_rejects_wrong_state(self):
        server = HTTPServer(('127.0.0.1', 0), native_ui.callback_handler({'state': 'random-state'}))
        server.result = None
        thread = threading.Thread(target=lambda: [server.handle_request(), server.handle_request()], daemon=True)
        thread.start()
        base = 'http://127.0.0.1:%d/callback?' % server.server_port
        try:
            with self.assertRaises(HTTPError):
                urlopen(base + urlencode({'state': 'wrong', 'code': 'synthetic'}), timeout=5)
            self.assertIsNone(server.result)
            with urlopen(base + urlencode({'state': 'random-state', 'code': 'synthetic'}), timeout=5) as response:
                self.assertEqual(response.status, 200)
            thread.join(5)
            self.assertEqual(server.result['code'], ['synthetic'])
        finally:
            server.server_close()

    @unittest.skipUnless(__import__('os').name == 'nt', 'Windows DPAPI')
    def test_current_user_encrypted_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'a'
            auth.save(path, {'token': 'synthetic secret'})
            self.assertNotIn(b'synthetic secret', path.read_bytes())
            self.assertEqual(auth.load(path), {'token': 'synthetic secret'})

class EntryTests(unittest.TestCase):
    def test_exe_children_refuses_ambiguous_results(self):
        class Outcome:
            returncode = 0
            stdout = b'101\n102\n'
        with patch.object(interaction_launcher.os, 'name', 'nt'), \
             patch.object(interaction_launcher.shutil, 'which', return_value='powershell.exe'), \
             patch.object(interaction_launcher, '_process', return_value=('alive', 123)), \
             patch.object(interaction_launcher.subprocess, 'run', return_value=Outcome()):
            with self.assertRaises(interaction_launcher.InteractionError):
                interaction_launcher._exe_children(99, 123, 'colab-login.exe')

    def test_exe_children_does_not_trust_a_dead_parent(self):
        with patch.object(interaction_launcher.os, 'name', 'nt'), \
             patch.object(interaction_launcher, '_process', return_value=('gone', 0)), \
             patch.object(interaction_launcher.subprocess, 'run') as run:
            self.assertEqual(interaction_launcher._exe_children(99, 123, 'colab-login.exe'), set())
            run.assert_not_called()

    def test_account_settings_allows_user_to_open_reauthorization_window(self):
        with patch.object(main, 'setup', return_value={'state': 'window_opened'}) as setup:
            result = main.dispatch('account_settings', {'request_id': 'same-id'})
        self.assertEqual(result['state'], 'window_opened')
        setup.assert_called_once_with(reconnect=True, request_id='same-id')

    def test_cancelled_receipt_reconciles_only_with_absent_processes(self):
        with tempfile.TemporaryDirectory() as home:
            row = {'phase': 'finished', 'state': 'unknown', 'error_code': 'WINDOW_OBSERVATION_UNKNOWN',
                   'worker_pid': 1, 'worker_start': 2, 'target': home, 'window_opened': False}
            with patch.object(interaction_launcher, '_process', return_value=('gone', 2)), \
                 patch.object(interaction_launcher, '_ui_result', return_value={'state': 'cancelled'}), \
                 patch.object(interaction_launcher, '_cancelled_ui_absent', return_value=False):
                self.assertFalse(interaction_launcher._refresh(Path(home), 'a'*32, row))
                self.assertEqual(row['state'], 'unknown')
            with patch.object(interaction_launcher, '_process', return_value=('gone', 2)), \
                 patch.object(interaction_launcher, '_ui_result', return_value={'state': 'cancelled'}), \
                 patch.object(interaction_launcher, '_cancelled_ui_absent', return_value=True):
                self.assertTrue(interaction_launcher._refresh(Path(home), 'a'*32, row))
                self.assertEqual(row['state'], 'cancelled')

    def test_login_uses_native_launcher_and_reuses_saved_credentials(self):
        with tempfile.TemporaryDirectory() as home, patch.object(main, 'HOME', Path(home)), patch.object(interaction_launcher, 'launch', return_value={'state': 'starting'}) as launch:
            self.assertEqual(main.setup('same-id')['state'], 'starting')
            launch.assert_called_once_with(home=Path(home), request_id='same-id')
            (Path(home) / 'account.dpapi').write_bytes(b'synthetic')
            with patch.object(colab, 'Client') as client:
                client.return_value.call.return_value = {'runtimeSpecs': []}
                self.assertEqual(main.setup()['state'], 'ready')
            self.assertEqual(launch.call_count, 1)

    def test_network_error_does_not_prompt_for_reauthentication(self):
        with tempfile.TemporaryDirectory() as home, patch.object(main, 'HOME', Path(home)), patch.object(interaction_launcher, 'launch') as launch:
            (Path(home) / 'account.dpapi').write_bytes(b'synthetic')
            with patch.object(colab, 'Client', side_effect=OSError('network')):
                self.assertEqual(main.setup()['state'], 'saved_unverified')
            launch.assert_not_called()

    def test_confirmed_expired_login_opens_reauthorization(self):
        with tempfile.TemporaryDirectory() as home, patch.object(main, 'HOME', Path(home)), patch.object(interaction_launcher, 'launch', return_value={'state': 'window_opened'}) as launch:
            (Path(home) / 'account.dpapi').write_bytes(b'synthetic')
            with patch.object(colab, 'Client', side_effect=auth.AuthenticationRequired()):
                self.assertEqual(main.setup()['state'], 'window_opened')
            launch.assert_called_once()

    def test_auth_rejection_is_distinct_from_permission_failure(self):
        with tempfile.TemporaryDirectory() as home, patch.object(main, 'HOME', Path(home)), patch.object(interaction_launcher, 'launch', return_value={'state': 'window_opened'}) as launch:
            (Path(home) / 'account.dpapi').write_bytes(b'synthetic')
            with patch.object(colab, 'Client', side_effect=colab.RemoteError('HTTP_403')):
                self.assertEqual(main.setup()['state'], 'saved_unverified')
            launch.assert_not_called()
            with patch.object(colab, 'Client', side_effect=colab.RemoteError('HTTP_401')):
                self.assertEqual(main.setup()['state'], 'window_opened')
            launch.assert_called_once()

    def test_stdio_utf8_tool_discovery(self):
        root = Path(main.__file__).parent
        config = json.loads((root / 'mcp.json').read_text('utf-8'))
        self.assertEqual(config['$schema'], 'https://agent-plugins.org/schemas/1.0.0/mcp.schema.json')
        server = config['mcpServers']['colab-compute']
        self.assertEqual((server['type'], server['command']), ('stdio', 'python'))
        command = [sys.executable, *(arg.replace('${PLUGIN_ROOT}', str(root)) for arg in server['args'])]
        data = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list', 'params': {}}, ensure_ascii=False).encode('utf-8') + b'\n'
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, PYTHONIOENCODING='cp1252', COLAB_COMPUTE_HOME=home)
            result = subprocess.run(command, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=10,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertEqual(result.returncode, 0)
        body = json.loads(result.stdout.decode('utf-8'))
        self.assertIn('run', [x['name'] for x in body['result']['tools']])
        self.assertIn('打开', body['result']['tools'][0]['description'])

    def test_recovery_opt_in_is_bound_to_the_original_request_without_altering_code(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(main, 'HOME', Path(folder)), \
             patch.object(auth, 'save') as save, patch.object(main, 'spawn') as spawn:
            (Path(folder) / 'account.dpapi').write_bytes(b'synthetic')
            request_id = 'b' * 32
            code = 'raise RuntimeError("unchanged")'
            outputs = [{'remote': '/content/result.bin', 'local': str(Path(folder) / 'file')}]
            main.start_job(request_id, SPEC, code, outputs=outputs, recover_on_disconnect=True)
            payload = save.call_args.args[1]
            self.assertEqual(payload['completion_id'], request_id)
            self.assertEqual(payload['code'], code)
            main.start_job(request_id, SPEC, code, outputs=outputs, recover_on_disconnect=True)
            with self.assertRaises(ValueError):
                main.start_job(request_id, SPEC, code, outputs=outputs)
            other = 'c' * 32
            main.start_job(other, SPEC, code, outputs=outputs)
            self.assertEqual(save.call_args.args[1]['completion_id'], other)
            self.assertTrue(save.call_args.args[1]['code'].startswith(code + '\n'))
            main.start_job(other, SPEC, code, outputs=outputs, recover_on_disconnect=False)
            plain = 'd' * 32
            main.start_job(plain, SPEC, code, outputs=outputs, recover_on_disconnect=False)
            self.assertNotIn('completion_id', save.call_args.args[1])
            self.assertEqual(save.call_args.args[1]['code'], code)
            main.start_job(plain, SPEC, code, outputs=outputs)
            self.assertEqual(spawn.call_count, 3)
            self.assertEqual(save.call_count, 3)

    def test_duplicate_request_is_not_replayed(self):
        with tempfile.TemporaryDirectory() as home, patch.object(main, 'HOME', Path(home)), patch.object(auth, 'save'), patch.object(main, 'spawn') as spawn:
            (Path(home) / 'account.dpapi').write_bytes(b'synthetic')
            request_id = 'a' * 32
            first = main.start_job(request_id, SPEC, 'print(1)')
            second = main.start_job(request_id, SPEC, 'print(1)')
            self.assertEqual(first['state'], 'started_unverified')
            self.assertEqual(second['state'], 'running_or_unknown')
            self.assertEqual(spawn.call_count, 1)
            with self.assertRaises(ValueError):
                main.start_job(request_id, SPEC, 'print(2)')

    def test_expired_login_resumes_only_when_nothing_started(self):
        with tempfile.TemporaryDirectory() as home, patch.object(main, 'HOME', Path(home)):
            account = Path(home) / 'account.dpapi'
            account.write_bytes(b'old-synthetic')
            payload = {'spec': SPEC, 'code': 'print(1)', 'inputs': [], 'outputs': []}
            with patch.object(auth, 'load', return_value=payload), patch.object(auth, 'save') as save, \
                 patch.object(main, 'operation_lock', side_effect=lambda **kwargs: nullcontext()), \
                 patch.object(main, 'setup', return_value={'state': 'window_opened'}) as login, \
                 patch.object(colab, 'Client'), patch.object(colab, 'Journal'), \
                 patch.object(colab, 'execute_once', side_effect=[auth.AuthenticationRequired(), {'state': 'completed', 'cleanup': 'closed'}]) as run, \
                 patch.object(main.time, 'sleep', side_effect=lambda _: account.write_bytes(b'new-synthetic')):
                main.job_worker('a'*32)
            self.assertEqual(run.call_count, 2)
            login.assert_called_once_with(reconnect=True)
            self.assertEqual(save.call_args_list[-1].args[1]['cleanup'], 'closed')

    def test_restart_reconciles_owned_pending_without_running_code(self):
        with tempfile.TemporaryDirectory() as home, patch.object(main, 'HOME', Path(home)):
            (Path(home) / 'account.dpapi').write_bytes(b'synthetic')
            journal = colab.Journal(home)
            job = journal.create()
            journal.update(job['id'], 'cleanup_pending')
            client = FakeClient()
            client.active.add(job['runtime'])
            with patch.object(main, 'operation_lock', side_effect=lambda **kwargs: nullcontext()), \
                 patch.object(colab, 'Client', return_value=client):
                main.recover_worker()
            self.assertEqual(journal.get(job['id'])['state'], 'closed')
            self.assertNotIn('execute_code', client.calls)
            self.assertNotIn('create_runtime', client.calls)

    def test_passive_recovery_does_not_open_login_window(self):
        with tempfile.TemporaryDirectory() as home, patch.object(main, 'HOME', Path(home)):
            (Path(home) / 'account.dpapi').write_bytes(b'synthetic')
            journal = colab.Journal(home)
            job = journal.create()
            journal.update(job['id'], 'cleanup_pending')
            class Expired(FakeClient):
                def call(self, name, args, timeout=30):
                    raise auth.AuthenticationRequired()
            with patch.object(main, 'operation_lock', side_effect=lambda **kwargs: nullcontext()), \
                 patch.object(colab, 'Client', return_value=Expired()), patch.object(main, 'setup') as setup:
                main.recover_worker()
            setup.assert_not_called()
            self.assertEqual(journal.get(job['id'])['state'], 'cleanup_pending')


class TransportTests(unittest.TestCase):
    def lookup_operations(self, pages):
        class Body(io.BytesIO):
            status = 200

        def read(req, timeout):
            self.assertEqual(req.get_method(), 'GET')
            self.assertEqual(req.full_url.partition('?')[0], colab.OPERATIONS)
            self.assertEqual(req.get_header('Authorization'), 'Bearer dummy')
            self.assertEqual(req.get_header('X-goog-user-project'), 'sample')
            return Body(json.dumps(pages.pop(0)).encode())

        with patch.object(auth, 'load', return_value={'project': 'sample'}), \
             patch.object(auth, 'access_token', return_value='dummy'), \
             patch.object(colab.request, 'build_opener') as opener:
            opener.return_value.open.side_effect = read
            proof = colab.Client('unused').creation_rejection('runtimes/codex-' + 'b' * 32)
            return proof, opener.return_value.open.call_args_list

    def test_creation_operations_require_complete_pages_and_one_exact_final_rejection(self):
        runtime = 'runtimes/codex-' + 'b' * 32
        meta = {'@type': colab.CREATE_METADATA, 'runtime': runtime}
        item = {'name': 'operations/example', 'metadata': meta, 'done': True,
                'error': {'code': 9, 'message': 'private'}}
        for reason in ('NO_RUNTIMES', 'UNREVIEWED_VALUE'):
            details = [{'@type': 'type.googleapis.com/google.rpc.ErrorInfo', 'reason': reason,
                        'metadata': {'location': 'private'}}]
            info, _ = self.lookup_operations([{'operations': [dict(item, error={'code': 9, 'details': details})]}])
            self.assertEqual(info.get('creation_reason'), reason if reason == 'NO_RUNTIMES' else None)
            self.assertNotIn('private', json.dumps(info))
        for code, status in ((9, 'FAILED_PRECONDITION'), (8, 'RESOURCE_EXHAUSTED')):
            proof, calls = self.lookup_operations([
                {'operations': [dict(item, metadata=dict(meta, runtime=runtime + '-other'))], 'nextPageToken': 'a+b='},
                {'operations': [dict(item, error={'code': code, 'message': 'private'})]}])
            self.assertEqual(proof, {'operation': item['name'], 'creation_error': status})
            self.assertIn('pageToken=a%2Bb%3D', calls[1].args[0].full_url)
        for other in [dict(item, done=False), dict(item, done=1), dict(item, response={}),
                      dict(item, metadata={'@type': 'Other', 'runtime': runtime}),
                      dict(item, metadata=dict(meta, runtime=runtime + 'a')),
                      dict(item, error={'code': '9'}), dict(item, error={'code': 6}),
                      dict(item, error={'code': 9.0}), dict(item, name='invalid')]:
            self.assertIsNone(self.lookup_operations([{'operations': [other]}])[0])
        for later in [{'operations': [item]}, {'operations': [dict(item, response={})]},
                      {'operations': [dict(item, done=False)]}, {'nextPageToken': 'again'}, {'operations': None}]:
            proof, _ = self.lookup_operations([{'operations': [item], 'nextPageToken': 'again'}, later])
            self.assertIsNone(proof)

    def test_mcp_initialize_notification_and_sse_result(self):
        requests = []
        class Response:
            def __init__(self, body, headers): self.body, self.headers = body, headers
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, size=-1): return self.body
        def open_request(req, timeout):
            obj = json.loads(req.data)
            requests.append(obj['method'])
            self.assertEqual(req.get_header('Authorization'), 'Bearer synthetic')
            if obj['method'] == 'initialize':
                return Response(json.dumps({'jsonrpc': '2.0', 'id': obj['id'], 'result': {}}).encode(), {'Content-Type': 'application/json', 'Mcp-Session-Id': 'test-session'})
            if obj['method'] == 'notifications/initialized':
                return Response(b'', {})
            self.assertEqual(req.get_header('Mcp-session-id'), 'test-session')
            payload = {'jsonrpc': '2.0', 'id': obj['id'], 'result': {'structuredContent': {'runtimeSpecs': []}}}
            return Response(('event: message\ndata: ' + json.dumps(payload) + '\n\n').encode(), {'Content-Type': 'text/event-stream'})
        with patch.object(auth, 'load', return_value={'project': 'example'}), patch.object(auth, 'access_token', return_value='synthetic'), patch('urllib.request.urlopen', side_effect=open_request):
            self.assertEqual(colab.Client('unused').call('list_runtime_specs', {}), {'runtimeSpecs': []})
        self.assertEqual(requests, ['initialize', 'notifications/initialized', 'tools/call'])

    def test_download_never_overwrites_existing_output(self):
        with tempfile.TemporaryDirectory() as home:
            target = Path(home) / 'out.bin'
            target.write_bytes(b'keep')
            with self.assertRaises(ValueError):
                transfer.download(None, 'unused', '/content/out.bin', target)
            self.assertEqual(target.read_bytes(), b'keep')

    def test_download_uses_token_header_and_saves_exact_bytes(self):
        class Response:
            status = 200
            def __init__(self): self.stream = io.BytesIO(b'synthetic result')
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, size): return self.stream.read(size)
        opener = unittest.mock.Mock()
        opener.open.return_value = Response()
        with tempfile.TemporaryDirectory() as home, patch.object(transfer, 'connection', return_value=('https://example.invalid', 'synthetic-token')), patch('urllib.request.build_opener', return_value=opener):
            target = Path(home) / 'out.bin'
            result = transfer.download(None, 'unused', '/content/out.bin', target)
            self.assertEqual(target.read_bytes(), b'synthetic result')
            self.assertEqual(result['bytes'], len(b'synthetic result'))
            self.assertEqual(opener.open.call_args.args[0].get_header('X-colab-runtime-proxy-token'), 'synthetic-token')


if __name__ == '__main__':
    unittest.main()
