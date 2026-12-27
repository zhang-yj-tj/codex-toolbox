"""Exercise the real background worker through queue-claim conflicts."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env


PLUGIN = Path(__file__).resolve().parents[1] / 'plugins/antigravity-bridge'
sys.path.insert(0, str(PLUGIN))
from bridge.engine import Engine, WORKER_QUEUE_SECONDS
from bridge.process_job import process_alive
from bridge.state import atomic, lock


class WorkerStartupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='agy-worker-start-')
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.script = self.base / 'synthetic-cli.py'
        self.script.write_text('''import json,sys
from pathlib import Path
if sys.argv[1:3]==['login','--status']:
 print('Signed in');raise SystemExit(0)
sys.stdin.buffer.read()
with Path(__file__).with_suffix('.calls').open('a',encoding='utf-8') as log: log.write('model\\n')
print(json.dumps({'event':'init','conversation_id':'12345678-1234-1234-1234-123456789012'}),flush=True)
print(json.dumps({'event':'result','result':{'status':'SUCCESS','response':'Synthetic review'}}),flush=True)
''', encoding='utf-8')
        engine = Engine(self.base / 'state')
        engine.setup(self.base / 'shared')
        atomic(engine.home / 'config.json', {'shared_dir': str(engine.shared), 'command': [sys.executable, str(self.script)]})
        self.engine = Engine(engine.home)

    def first_round(self):
        task = self.engine.create('Design consultation and audit', 'Review the synthetic result', 'create', 'test')
        ident = task['task_id']
        self.engine.launch(ident, 'first', spawn=False)
        self.assertEqual(self.engine.run(ident, 1)['state'], 'completed')
        self.engine.assess(ident, 'improved', 'First review inspected')
        return ident

    def wait_for(self, predicate, seconds=12):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(.05)
        self.fail('Timed out waiting for the synthetic worker condition')

    def terminal(self, ident):
        record = self.engine.status(ident)
        return record if record['state'] not in {'queued', 'running'} else None

    def calls(self):
        return self.script.with_suffix('.calls').read_text(encoding='utf-8').splitlines()

    def wait_for_worker_exit(self, queued):
        # The parent reaper writes one more file after the worker has exited.
        name = self.engine.worker_receipt_name(queued['task_id'], queued['turn'], queued['worker_pid'], 'exit')
        self.wait_for(lambda: 'exit_code' in self.engine.store.read(name, {}))

    def test_second_real_worker_survives_prior_turn_lock_beyond_two_seconds(self):
        ident = self.first_round()
        duplicate = None
        self.addCleanup(lambda: duplicate.kill() if duplicate is not None and duplicate.poll() is None else None)
        with lock(self.engine.home, 'task-' + ident):
            queued = self.engine.launch(ident, 'second', context='reuse')
            self.assertEqual(queued['state'], 'queued')
            pid = queued['worker_pid']
            # A terminal receipt can precede worker exit and file release.
            self.addCleanup(self.wait_for_worker_exit, queued)
            def waiting():
                status = self.engine.status(ident)
                return status if status.get('worker_progress', {}).get('phase') == 'waiting_task_lock' else None
            self.wait_for(waiting)
            time.sleep(2.4)
            self.assertEqual(self.engine.status(ident)['state'], 'queued')
            self.assertTrue(process_alive(pid))
            self.assertEqual(self.calls(), ['model'])
            self.assertEqual(self.engine.launch(ident, 'second', context='reuse')['turn'], 2)
            # A stale worker is harmless even while the new turn is queued.
            self.assertEqual(self.engine.run_worker(ident, 1)['turn'], 2)
            flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
            duplicate = subprocess.Popen([sys.executable, '-B', str(PLUGIN/'main.py'), '--home', str(self.engine.home),
                                          '--worker', ident, '--worker-turn', '2'], stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
                                         start_new_session=os.name != 'nt')
        final = self.wait_for(lambda: self.terminal(ident))
        self.assertEqual(final['state'], 'completed', final.get('error'))
        self.assertEqual(duplicate.wait(timeout=5), 0)
        self.assertEqual(final['worker_pid'], pid)
        self.assertEqual(final['worker_progress']['phase'], 'claimed')
        self.assertEqual(final['rounds'][-1]['worker_progress']['phase'], 'claimed')
        self.assertEqual(self.calls(), ['model', 'model'])

    def test_real_startup_receipt_write_failure_has_fixed_diagnostic_and_no_replay(self):
        ident = self.first_round()
        hook = self.base / 'sitecustomize.py'
        hook.write_text('''from bridge.state import Store
original=Store.save_task
def fail_claim(self,value):
 if value.get('state')=='running': raise PermissionError(13,'private fixture failure')
 return original(self,value)
Store.save_task=fail_claim
''', encoding='utf-8')
        search = os.pathsep.join([str(self.base), str(PLUGIN)])
        with fixture_env({'PYTHONPATH': search}):
            queued = self.engine.launch(ident, 'second', context='reuse')
        self.addCleanup(self.wait_for_worker_exit, queued)
        self.assertEqual(queued['turn'], 2)
        final = self.wait_for(lambda: self.terminal(ident))
        self.assertEqual(final['state'], 'failed', final.get('error'))
        self.assertTrue(final['error'].startswith('WORKER_START_FAILED'))
        progress = final['worker_progress']
        self.assertEqual(progress['phase'], 'failed')
        self.assertEqual(progress['failure_stage'], 'claiming')
        self.assertEqual(progress['failure_code'], 'RECEIPT_IO_ERROR')
        self.assertNotIn('private fixture failure', json.dumps(progress))
        self.assertNotIn('started_at', final)
        self.assertEqual(self.calls(), ['model'])
        self.wait_for(lambda: self.engine.status(ident)['worker_progress'].get('exit_code') == 1)
        self.assertEqual(self.engine.launch(ident, 'second', context='reuse')['state'], 'failed')
        self.engine.assess(ident, 'blocked', 'Startup receipt confirms the model turn was not entered')
        with self.assertRaisesRegex(ValueError, 'TASK_HALTED'):
            self.engine.launch(ident, 'third')
        self.assertEqual(self.calls(), ['model'])

    def test_expired_queue_cannot_be_claimed_by_late_worker(self):
        ident = self.first_round()
        self.engine.launch(ident, 'second', context='reuse', spawn=False)
        pending = self.engine.task(ident)
        pending['queued_at'] = time.time() - WORKER_QUEUE_SECONDS - 1
        self.engine.store.save_task(pending)
        final = self.engine.run_worker(ident, 2)
        self.assertEqual(final['state'], 'timed_out')
        self.assertTrue(final['error'].startswith('WORKER_DEADLINE'))
        self.assertEqual(final['worker_progress']['phase'], 'queue_deadline')
        self.assertEqual(self.calls(), ['model'])


if __name__ == '__main__':
    unittest.main()
