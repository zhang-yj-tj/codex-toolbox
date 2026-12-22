"""Public progress metadata survives success/failure without streamed content."""
from pathlib import Path
import json
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugins/antigravity-bridge'))
from bridge.engine import Engine


class ProgressCLI:
    def __init__(self, fail=False):
        self.fail = fail
        self.accepted_policy = False
        self.observe_acceptance = None

    def auth(self):
        return {'signed_in': True}

    def run(self, args, **kwargs):
        self.accepted_policy = kwargs.get('await_result') is True
        emit = kwargs['event']
        emit({'event': 'init', 'conversation_id': '12345678-1234-1234-1234-123456789012'})
        emit({'event': 'step_update', 'step_update': {'step_type': 'user_input', 'state': 'DONE'}})
        if self.observe_acceptance:
            self.observe_acceptance()
        emit({'event': 'step_update', 'step_update': {'step_type': 'thinking', 'text_delta': 'PRIVATE_STREAM_FIXTURE'}})
        if self.fail:
            error = ValueError('TURN_TIMEOUT: bounded fixture')
            error.transport_diagnostics = {'stdout_bytes': 120, 'accepted_seconds': 0.2, 'secret': 'PRIVATE_STREAM_FIXTURE', 'other_events': float('nan')}
            raise error
        emit({'event': 'result', 'result': {'status': 'SUCCESS', 'response': '完整合成正文'}})
        return {'exit_code': 0, 'stdout': '', 'stderr': '', 'transport_diagnostics': {'stdout_bytes': 200, 'result_events': 1, 'secret': 'PRIVATE_STREAM_FIXTURE'}}


class ProgressTests(unittest.TestCase):
    def run_case(self, fail):
        with tempfile.TemporaryDirectory() as folder:
            cli = ProgressCLI(fail)
            engine = Engine(Path(folder) / 'home', runner=cli)
            engine.setup(Path(folder) / 'shared')
            task = engine.create('合成任务', '只返回正文', 'fixture-create', 'fixture-session', text_only=True)
            cli.observe_acceptance = lambda: self.assertTrue(engine.status(task['task_id'])['cli_progress']['input_accepted'])
            engine.launch(task['task_id'], 'fixture-turn', spawn=False)
            value = engine.run(task['task_id'])
            self.assertTrue(cli.accepted_policy)
            progress = value['cli_progress']
            self.assertTrue(progress['input_accepted'])
            self.assertEqual(progress['result_received'], not fail)
            self.assertEqual(progress['events_received'], 3 if fail else 4)
            self.assertEqual(value['events'], [])
            self.assertEqual(value['rounds'][-1]['cli_progress'], progress)
            self.assertEqual(value['rounds'][-1]['transport_diagnostics'], value['transport_diagnostics'])
            self.assertEqual(value['transport_diagnostics']['stdout_bytes'], 120 if fail else 200)
            self.assertNotIn('secret', value['transport_diagnostics'])
            self.assertNotIn('other_events', value['transport_diagnostics'])
            self.assertNotIn('PRIVATE_STREAM_FIXTURE', json.dumps(value))
            self.assertEqual(value['state'], 'timed_out' if fail else 'completed')
            self.assertEqual(progress['phase'], 'awaiting_result' if fail else 'result_received')

    def test_completed_turn_has_content_free_progress(self):
        self.run_case(False)

    def test_failed_turn_retains_acceptance_without_claiming_result(self):
        self.run_case(True)
