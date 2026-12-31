import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import auth
import batch
import colab
import main
import transfer


SPEC = {'shape': 'synthetic'}


class Service:
    def archive_close(self, name, *, verify_only):
        if not verify_only:
            self.call('delete_runtime', {'name': name})
        return name not in self.runtimes

    def __init__(self):
        self.calls = []
        self.cells = []
        self.runtimes = {'runtimes/unrelated'}
        self.unknown = None
        self.failure = None

    def call(self, name, args, timeout=30):
        self.calls.append(name)
        if name == 'list_runtime_specs':
            return {'runtimeSpecs': [{'key': SPEC, 'eligible': True}]}
        if name == 'create_runtime':
            self.runtimes.add('runtimes/' + args['runtimeId'])
        if name == 'execute_code':
            self.cells.append(args)
            if len(self.cells) == self.unknown:
                raise colab.RemoteError('HTTP_502')
            if len(self.cells) == self.failure:
                return {'executionError': {'message': 'synthetic private text'}}
        if name == 'list_runtimes':
            return {'runtimes': [{'name': r} for r in self.runtimes]}
        if name == 'delete_runtime':
            self.runtimes.remove(args['name'])
        return {}


class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.client = Service()
        self.ident = 'a' * 32
        self.steps = []
        for number in range(3):
            source = self.root / f'input{number}'
            source.write_bytes(b'test')
            self.steps.append({'code': f'print({number})',
                               'inputs': [{'local': str(source), 'remote': '/content/input'}],
                               'outputs': [{'local': str(self.root / f'out{number}'), 'remote': f'/content/out{number}'}]})
        self.args = {'request_id': self.ident, 'spec': SPEC, 'items': self.steps}
        self.events = []
        def download(client, runtime, source, target, *, expected, deadline):
            self.events.append('download')
            Path(target).write_bytes(b'data')
        self.manifest = [{'remote': '/content/test', 'bytes': 4, 'sha256': hashlib.sha256(b'data').hexdigest()}]
        for ctx in (patch.object(main, 'HOME', self.root), patch.object(auth, 'crypt', side_effect=lambda data,*a: data),
                    patch.object(main, 'spawn'), patch.object(colab, 'Client', return_value=self.client),
                    patch.object(transfer, 'upload', side_effect=lambda *args: self.events.append('upload')),
                    patch.object(transfer, 'download', side_effect=download),
                    patch.object(transfer, 'read_manifest', return_value=self.manifest)):
            ctx.start()
            self.addCleanup(ctx.stop)
        (self.root / 'account.dpapi').write_bytes(b'synthetic')
        main.dispatch('run_batch', self.args)

    def run_batch(self, reconcile=False):
        return batch.worker(self.root, self.ident, main.operation_lock, reconcile=reconcile)

    def start_task(self):
        self.ident = 'b' * 32
        self.addCleanup(main.TASKS.pop, self.ident, None)
        self.owner = {'request_id': self.ident}
        self.thread = 'synthetic-thread'
        request = dict(self.owner, spec=SPEC, items=self.steps[:1])
        self.assertEqual(main.dispatch('task_start', request, host_thread=self.thread)['state'], 'started_unverified')
        main.TASKS[self.ident][1].poll.return_value = None
        return request

    def test_dynamic_items_share_one_session_and_close_after_final_download(self):
        self.start_task()
        args = dict(self.owner, offset=1, items=self.steps[1:], finish=True)
        def on_idle(_):
            self.assertTrue((self.root / 'out0').exists())
            self.assertFalse((self.root / 'out1').exists())
            self.assertEqual(main.job_status(self.ident)['state'], 'waiting')
            self.assertEqual(main.dispatch('task_append', dict(args, thread_id='another'), host_thread=self.thread)['accepted'], False)
            with self.assertRaisesRegex(ValueError, 'NOT_OWNED'):
                main.dispatch('task_finish', self.owner, host_thread='other')
            with self.assertRaisesRegex(ValueError, 'NOT_OWNED'):
                main.dispatch('task_append', args, host_thread='other')
            with patch.object(main, 'TASKS', {}), self.assertRaisesRegex(ValueError, 'OWNED'):
                main.dispatch('task_finish', self.owner, host_thread=self.thread)
            with self.assertRaisesRegex(ValueError, 'OFFSET'):
                main.dispatch('task_append', dict(args, offset=2), host_thread=self.thread)
            with self.assertRaisesRegex(ValueError, 'OUTPUT_EXISTS'):
                main.dispatch('task_append', dict(args, items=self.steps[:1]), host_thread=self.thread)
            self.assertTrue(main.dispatch('task_append', args, host_thread=self.thread)['accepted'])
            self.assertTrue(main.dispatch('task_append', args, host_thread=self.thread)['accepted'])
        disconnected = threading.Event()
        with patch.object(disconnected, 'wait', side_effect=on_idle):
            result = batch.worker(self.root, self.ident, main.operation_lock, disconnected=disconnected)
        self.assertEqual((result['completed'], result['end_reason'], result['cleanup']), (3, 'explicit', 'closed'))
        self.assertEqual(self.client.calls.count('create_runtime'), 1)
        self.assertEqual(self.client.calls.count('delete_runtime'), 1)
        self.assertEqual(len({row['session'] for row in self.client.cells}), 1)
        self.assertEqual(len(self.client.cells), 3)
        self.assertEqual(self.client.runtimes, {'runtimes/unrelated'})

    def test_finish_is_idempotent(self):
        self.start_task()
        event = threading.Event()
        def finish(_):
            for _ in range(2):
                self.assertTrue(main.dispatch('task_finish', self.owner, host_thread=self.thread)['closing'])
        with patch.object(event, 'wait', side_effect=finish):
            result = batch.worker(self.root, self.ident, main.operation_lock, disconnected=event)
        self.assertEqual((result['end_reason'], result['cleanup']), ('explicit', 'closed'))

    def test_session_end_signals_only_the_matching_chat_and_drains_work(self):
        self.start_task()
        other = batch.thread_folder(self.root, 'unrelated')
        other.mkdir(parents=True)
        foreign = other / ('d' * 32 + '.active')
        foreign.touch()
        lease = batch.thread_folder(self.root, self.thread) / (self.ident + '.active')
        batch.end_session(self.root, {'hook_event_name': 'Stop', 'session_id': self.thread})
        self.assertTrue(lease.exists())
        batch.end_session(self.root, {'hook_event_name': 'SessionEnd', 'session_id': self.thread})
        self.assertTrue(lease.with_suffix('.ended').exists())
        result = batch.worker(self.root, self.ident, main.operation_lock, disconnected=threading.Event())
        self.assertEqual((result['end_reason'], result['cleanup'], result['completed']), ('session_end', 'closed', 1))
        self.assertTrue((self.root / 'out0').exists())
        self.assertTrue(foreign.is_file())
        self.assertEqual(self.client.runtimes, {'runtimes/unrelated'})

    def test_transport_loss_drains_accepted_work(self):
        self.start_task()
        event = threading.Event()
        event.set()
        result = batch.worker(self.root, self.ident, main.operation_lock, disconnected=event)
        self.assertEqual((result['completed'], result['end_reason'], result['cleanup']), (1, 'transport_closed', 'closed'))
        self.assertTrue((self.root / 'out0').exists())
        self.assertEqual(self.client.runtimes, {'runtimes/unrelated'})

    def test_idle_expiry_uses_only_waiting_time(self):
        self.start_task()
        folder = self.root / 'batches' / self.ident
        auth.save(folder / 'plan.dpapi', {'items': self.steps[:1], 'finish': False})
        progress = dict(completed=1)
        with patch.object(batch.time, 'monotonic', side_effect=[0, 901]):
            self.assertIsNone(batch.wait_next(folder, main.operation_lock, threading.Event(), progress, lambda: None))
        self.assertEqual(progress['end_reason'], 'idle_timeout')
        self.assertTrue(auth.load(self.root / 'batches' / self.ident / 'plan.dpapi')['finish'])

    def test_unbound_host_cannot_start_a_lease(self):
        self.assertFalse(main.dispatch('task_start', self.args)['accepted'])
        self.assertFalse(main.dispatch('task_start', dict(self.args, thread_id='synthetic'))['accepted'])
        self.assertFalse(main.dispatch('task_start', dict(self.args, _meta={'threadId': 'fake'}))['accepted'])
        self.assertFalse(main.TASKS)

    def test_crash_recovery_never_replays(self):
        self.start_task()
        with patch.object(batch, 'wait_next', side_effect=SystemExit), self.assertRaises(SystemExit):
            batch.worker(self.root, self.ident, main.operation_lock, disconnected=threading.Event())
        batch.monitor(self.root, self.ident, main.operation_lock)
        self.assertEqual(len(self.client.cells), 1)
        self.assertEqual(self.client.runtimes, {'runtimes/unrelated'})

    def test_host_kills_entire_mcp_job_before_session_end(self):
        self.start_task()
        def lose_job(*args, **kwargs):
            raise SystemExit()
        # A process tree kill does not run the worker's Python finally block.
        with patch.object(batch, 'wait_next', side_effect=lose_job), \
                patch.object(colab, 'close_owned', side_effect=SystemExit), self.assertRaises(SystemExit):
            batch.worker(self.root, self.ident, main.operation_lock, disconnected=threading.Event())
        self.assertTrue((self.root / 'out0').exists())
        self.assertEqual(len(self.client.runtimes), 2)
        event = {'hook_event_name': 'SessionEnd', 'session_id': self.thread}
        foreign = batch.thread_folder(self.root, 'other')
        foreign.mkdir(parents=True)
        (foreign / (self.ident + '.active')).touch()
        with self.assertRaisesRegex(RuntimeError, 'SESSION_CLEANUP_PENDING'):
            main.session_end(dict(event, session_id='other'))
        self.assertEqual(len(self.client.runtimes), 2)
        main.session_end(event)
        main.session_end(event)
        report = main.job_status(self.ident)
        self.assertEqual((report['end_reason'], report['cleanup'], report['completed']),
                         ('session_end', 'closed', 1))
        self.assertEqual(len(self.client.cells), 1)
        self.assertEqual(self.client.calls.count('delete_runtime'), 1)
        self.assertEqual(self.client.runtimes, {'runtimes/unrelated'})

    def test_hard_deadline_preserves_pending_lease_for_startup(self):
        self.start_task()
        event = {'hook_event_name': 'SessionEnd', 'session_id': self.thread}
        with patch.object(main.time, 'monotonic', side_effect=[1, 5]), \
                self.assertRaisesRegex(RuntimeError, 'SESSION_CLEANUP_PENDING'):
            main.session_end(event)
        self.assertTrue((batch.thread_folder(self.root, self.thread) / (self.ident + '.ended')).exists())
        self.assertFalse(self.client.cells)

    def test_resource_filter_uses_eligibility_and_memory(self):
        specs = {'runtimeSpecs': [{'eligible': name != 'H100', 'key': {
            'variant': 'VARIANT_GPU', 'accelerator': name, 'shape': 'SHAPE_STANDARD'}}
            for name in ('A100', 'L4', 'T4', 'H100')]}
        self.assertEqual([row['accelerator'] for row in colab.suitable_specs(specs, 12)], ['T4', 'L4', 'A100'])
        self.assertEqual([row['accelerator'] for row in colab.suitable_specs(specs, 20)], ['L4', 'A100'])
        self.assertEqual(colab.suitable_specs(specs, 60), [])
        self.assertEqual(colab.suitable_specs(specs, 10, True), [])

    def test_single_runtime_same_session_and_durable_each_item(self):
        self.assertIn('run_batch', [row['name'] for row in main.schemas()])
        result = self.run_batch()
        self.assertEqual((result['state'], result['completed'], result['cleanup']), ('completed', 3, 'closed'))
        self.assertEqual(self.client.calls.count('create_runtime'), 1)
        self.assertEqual(self.client.calls.count('delete_runtime'), 1)
        self.assertEqual(self.client.runtimes, {'runtimes/unrelated'})
        self.assertEqual(len({row['session'] for row in self.client.cells}), 1)
        self.assertEqual(len({row['executionId'] for row in self.client.cells}), 3)
        self.assertEqual(self.events, ['upload', 'download'] * 3)
        self.assertEqual(main.dispatch('run_batch', self.args)['completed'], 3)
        self.assertEqual(self.run_batch()['completed'], 3)
        self.assertEqual(len(self.client.cells), 3)
        self.assertFalse(batch.pending(self.root))
        with self.assertRaisesRegex(ValueError, 'CONFLICT'):
            main.dispatch('run_batch', dict(self.args, items=self.steps[:1]))

    def test_502_only_reads_marker_then_continues_next_when_verified(self):
        self.client.unknown = 2
        result = self.run_batch()
        self.assertEqual(result['recovered_items'], [1])
        self.assertEqual(len(self.client.cells), 3)
        self.assertEqual(result['completed'], 3)

    def test_502_without_marker_stops_and_keeps_verified_prefix(self):
        self.client.unknown = 2
        with patch.object(transfer, 'read_manifest', side_effect=[self.manifest, ValueError('invalid')]):
            result = self.run_batch()
        self.assertEqual((result['state'], result['completed'], result['cleanup']), ('outcome_unknown', 1, 'closed'))
        self.assertEqual(len(self.client.cells), 2)
        self.assertEqual((self.root / 'out0').read_bytes(), b'data')
        self.assertFalse((self.root / 'out1').exists())
        self.assertEqual(self.run_batch(True)['state'], 'outcome_unknown')
        self.assertEqual(len(self.client.cells), 2)

    def test_failure_does_not_infer_completion_or_execute_next(self):
        self.client.failure = 2
        result = self.run_batch()
        self.assertEqual((result['state'], result['completed'], result['cleanup']), ('execution_failed', 1, 'closed'))
        self.assertNotIn('synthetic private text', json.dumps(result))
        self.assertEqual(len(self.client.cells), 2)

    def test_legacy_recovery_and_other_requests_cannot_claim_live_lease(self):
        with main.operation_lock():
            with main.operation_lock(folder=self.root / 'batches' / ('b' * 32)):
                def check(*args):
                    self.assertFalse(colab.Journal(self.root).pending())
                    with self.assertRaisesRegex(ValueError, 'BUSY'):
                        self.run_batch(True)
                    return self.manifest
                with patch.object(transfer, 'read_manifest', side_effect=check):
                    self.assertEqual(self.run_batch()['completed'], 3)

    def test_crash_recovery_only_verifies_current_step_never_dispatches_more(self):
        class Interrupted(BaseException):
            pass
        # Simulate abrupt loss of the process after a durable pre-dispatch checkpoint.
        folder = self.root / 'batches' / self.ident
        with main.operation_lock(folder=folder):
            journal = colab.Journal(folder)
            payload = auth.load(self.root / 'requests' / (self.ident + '.payload'))
            progress = {'state': 'preparing', 'completed': 0, 'total': 3}
            def save():
                auth.save(folder / 'progress.dpapi', progress)
            with patch.object(transfer, 'read_manifest', side_effect=Interrupted), self.assertRaises(Interrupted):
                batch.run(self.client, journal, payload, progress, save)
        (self.root / 'out0').write_bytes(b'data')
        result = self.run_batch(True)
        self.assertEqual((result['state'], result['completed'], result['cleanup']), ('interrupted', 1, 'closed'))
        self.assertEqual(len(self.client.cells), 1)
        self.assertEqual(self.client.calls.count('delete_runtime'), 1)

    def test_reject_bad_late_item_before_allocating_and_never_overwrite(self):
        (self.root / 'out2').write_bytes(b'keep')
        result = self.run_batch()
        self.assertEqual(result['state'], 'batch_failed')
        self.assertEqual((self.root / 'out2').read_bytes(), b'keep')
        self.assertEqual(self.client.calls, [])

    def test_creation_rejection_preserves_only_verified_reason(self):
        original = self.client.call
        def refuse(name, args, timeout=30):
            if name == 'create_runtime':
                raise colab.CreateError('FAILED_PRECONDITION')
            return original(name, args, timeout)
        self.client.call = refuse
        self.client.creation_rejection = lambda runtime: {
            'operation': 'operations/test', 'creation_error': 'FAILED_PRECONDITION', 'creation_reason': 'NO_RUNTIMES'}
        result = self.run_batch()
        self.assertEqual((result['state'], result['cleanup'], result['creation_reason']),
                         ('creation_failed', 'not_created', 'NO_RUNTIMES'))
        self.assertFalse(self.client.cells)
        self.assertNotIn('delete_runtime', self.client.calls)

    def test_historical_error_info_is_opt_in_and_does_not_modify_original(self):
        journal = colab.Journal(self.root)
        record = journal.create()
        journal.creation_rejected(record['id'])
        prior = {'state': 'creation_failed', 'cleanup': 'not_created', 'id': record['id'],
                 'creation_error': 'FAILED_PRECONDITION', 'operation': 'operations/old'}
        receipt = self.root / 'requests' / (self.ident + '.result')
        auth.save(receipt, prior)
        before = receipt.read_bytes()
        evidence = {'operation': 'operations/other', 'creation_error': 'FAILED_PRECONDITION',
                    'creation_reason': 'NO_RUNTIMES'}
        with patch.object(self.client, 'creation_rejection', create=True, return_value=evidence) as read:
            self.assertNotIn('creation_reason', main.job_status(self.ident))
            read.assert_not_called()
            self.assertNotIn('creation_reason', main.job_status(self.ident, diagnose_creation=True))
            evidence['operation'] = 'operations/old'
            self.assertEqual(main.job_status(self.ident, diagnose_creation=True)['creation_reason'], 'NO_RUNTIMES')
            read.assert_called_with(record['runtime'])
        self.assertEqual(receipt.read_bytes(), before)

    def test_pending_cleanup_retries_only_owned_delete_and_never_reallocates(self):
        call = self.client.call
        def reject(name, args, timeout=30):
            if name == 'delete_runtime':
                raise colab.RemoteError('HTTP_502')
            return call(name, args, timeout)
        self.client.call = reject
        self.assertEqual(self.run_batch()['cleanup'], 'cleanup_pending')
        self.assertEqual(len(batch.pending(self.root)), 1)
        self.client.call = call
        self.assertEqual(self.run_batch(True)['cleanup'], 'closed')
        self.assertEqual(self.client.runtimes, {'runtimes/unrelated'})
        self.assertEqual(len(self.client.cells), 3)
        self.assertEqual(self.client.calls.count('create_runtime'), 1)

    def test_duplicate_local_or_remote_across_steps_rejected(self):
        for field in ('local', 'remote'):
            with self.subTest(field=field):
                items = json.loads(json.dumps(self.steps))
                items[2]['outputs'][0][field] = items[0]['outputs'][0][field]
                with self.assertRaisesRegex(ValueError, 'CONFLICT'):
                    batch.validate(items)

    def test_hash_mismatch_after_rename_never_confirms_unknown_step(self):
        self.client.unknown = 1
        def conflict(*args):
            (self.root / 'out0').write_bytes(b'bad!')
            return self.manifest
        with patch.object(transfer, 'read_manifest', side_effect=conflict):
            result = self.run_batch()
        self.assertEqual((result['completed'], result['state'], result['cleanup']), (0, 'outcome_unknown', 'closed'))
        self.assertEqual(len(self.client.cells), 1)
        self.assertEqual((self.root / 'out0').read_bytes(), b'bad!')


if __name__ == '__main__':
    unittest.main()
