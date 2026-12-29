"""Official CLI contract, durable task guards and isolated shared files; no login/install."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/antigravity-bridge'
sys.path.insert(0, str(PLUGIN))
from bridge.engine import Engine
from bridge.cli import Runner, quota_policy
from bridge.state import atomic, digest, file_digest, lock
from bridge.process_job import process_alive
import bridge.state as bridge_state


class FakeCLI:
    def __init__(self):
        self.fraction = .8
        self.models = 0
        self.prompts = []
        self.calls = []
        self.installed = []
        self.error = None
        self.fail_after_install = False

    def auth(self):
        return {'signed_in': True}

    def quota(self):
        return {'available': True, 'buckets': [{'group': 'Gemini Models', 'description': 'Gemini test', 'remaining_percent': self.fraction * 100, 'reset_time': 'synthetic-reset', 'window': 'weekly'}]}

    def data(self, args):
        return [dict(row) for row in self.installed]

    def run(self, args, **kwargs):
        self.calls.append(args)
        if args[:2] == ['plugin', 'install']:
            self.installed = [{'name': args[2], 'version': '1.0.0', 'enabled': True}]
            if self.fail_after_install:
                raise ValueError('TURN_TIMEOUT: synthetic lost response')
            return {'exit_code': 0, 'stdout': 'installed', 'stderr': ''}
        if args[:2] == ['plugin', 'uninstall']:
            self.installed = []
            return {'exit_code': 0, 'stdout': 'removed', 'stderr': ''}
        if self.error:
            raise ValueError(self.error)
        self.models += 1
        message = json.loads(kwargs['input_text'])['message']['content']
        self.prompts.append(message)
        folder = Path(kwargs['cwd'])
        number = int(Path(args[args.index('--settings') + 1]).stem.rsplit('-', 1)[1])
        target = folder / 'output' / ('turn-' + str(number)) / 'concept.svg'
        target.write_text('<svg>same real fixture</svg>', encoding='utf-8')
        emit = kwargs['event']
        emit({'event': 'init', 'conversation_id': '12345678-1234-1234-1234-123456789012'})
        emit({'event': 'step_update', 'step_update': {'step_type': 'thinking', 'text_delta': 'HIDDEN_REASONING_FIXTURE'}})
        emit({'event': 'step_update', 'step_update': {'step_type': 'tool', 'tool_name': 'write_to_file', 'state': 'DONE', 'step_index': 2,
                                                     'tool_info': {'parameters': {'token': 'synthetic-sensitive-tool-argument'}}}})
        emit({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'A concept is ready.', 'conversation_id': '12345678-1234-1234-1234-123456789012', 'usage': {'total_tokens': 123}}})
        return {'exit_code': 0, 'stdout': '', 'stderr': ''}


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='antigravity-bridge-test-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.fake = FakeCLI()
        self.engine = Engine(self.base / 'state', self.fake)
        self.engine.setup(self.base / 'shared')
        self.source = self.base / '原始 input.txt'
        self.source.write_text('authorized source\n', encoding='utf-8')

    def create(self, **args):
        return self.engine.create(**{'original_request': '请做一份视觉设计\n保留我的原话，别只传概括。', 'objective': '交付可查看的效果图', 'request_id': 'stable-request',
                                      'session_id': 'test-chat', 'files': [str(self.source)], **args})

    def start(self, task_id, request_id='turn-1', **kwargs):
        return self.engine.launch(task_id, request_id, spawn=False, **kwargs)

    def stdio_task_call(self, name, args, env=None):
        messages = [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}},
                    {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}}]
        data = ''.join(json.dumps(message, ensure_ascii=False) + '\n' for message in messages).encode('utf-8')
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        result = subprocess.run([sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(self.engine.home), '--stdio'],
                                input=data, capture_output=True, timeout=30, env=env, creationflags=flags)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(result.stderr)
        reply = json.loads(result.stdout.decode('utf-8').splitlines()[1])['result']
        if reply.get('isError'):
            return reply
        return json.loads(reply['content'][0]['text'])

    def test_shared_verbatim_input_and_stable_retries(self):
        task = self.create()
        duplicate = self.create()
        self.assertEqual(task['task_id'], duplicate['task_id'])
        folder = Path(task['shared_dir'])
        self.assertEqual((folder / 'user-request.txt').read_text(encoding='utf-8'), '请做一份视觉设计\n保留我的原话，别只传概括。')
        staged = Path(task['inputs'][0]['path'])
        self.assertEqual(staged.read_bytes(), self.source.read_bytes())
        with self.assertRaisesRegex(ValueError, 'REQUEST_CONFLICT'):
            self.create(objective='changed same id')
        same_work = self.create(request_id='different-id', objective='do not reset')
        self.assertTrue(same_work['duplicate_workflow'])
        self.assertEqual(same_work['task_id'], task['task_id'])

    def test_prompt_preserves_original_explicit_skill_and_own_conversation(self):
        task = self.create(plugins=['creative-aesthetics'])
        self.start(task['task_id'])
        result = self.engine.run(task['task_id'])
        self.assertEqual(result['state'], 'completed')
        self.assertTrue(self.fake.prompts[0].startswith('/creative-aesthetics'))
        self.assertIn('保留我的原话，别只传概括。', self.fake.prompts[0])
        self.assertNotIn(str(self.source), self.fake.prompts[0])
        self.assertTrue(Path(result['artifacts'][0]['path']).is_relative_to(Path(task['shared_dir'])))
        self.assertTrue(Path(result['response_path']).is_file())
        self.assertEqual(result['events'][0]['tool'], 'write_to_file')
        saved = (self.engine.home / 'tasks' / (task['task_id'] + '.json')).read_text(encoding='utf-8')
        self.assertNotIn('HIDDEN_REASONING_FIXTURE', saved)
        self.assertNotIn('synthetic-sensitive-tool-argument', saved)
        self.start(task['task_id'], 'turn-2', assessment='improved', observation='Viewed fixture output and verified the shape', context='reuse')
        self.engine.run(task['task_id'])
        self.assertTrue(any(arg.startswith('--conversation=12345678') for arg in self.fake.calls[-1]))
        self.assertNotIn('--continue', self.fake.calls[-1])

    def test_text_only_prompt_keeps_user_text_and_skills_with_no_handoff_directions(self):
        task = self.create(files=[], text_only=True, plugins=['writing-skill'], objective='返回完整文字脚本')
        self.assertTrue(task['text_only'])
        folder = Path(task['shared_dir'])
        response = '这是直接返回的完整正文。' * 8000 + '\n正文末尾😀'
        self.assertGreater(len(response), 80000)
        def text_response(args, **kwargs):
            prompt = json.loads(kwargs['input_text'])['message']['content']
            self.assertTrue(prompt.startswith('/writing-skill\n'))
            self.assertIn('保留我的原话，别只传概括。', prompt)
            self.assertIn('返回完整文字脚本', prompt)
            self.assertIn('直接在最终回应中返回完整文本', prompt)
            self.assertNotIn(str(folder), prompt)
            self.assertNotIn('handoff.json', prompt)
            self.assertNotIn('本轮输出目录', prompt)
            self.assertNotIn('文件从共享输入读取', prompt)
            settings = json.loads(Path(args[args.index('--settings') + 1]).read_text(encoding='utf-8'))
            self.assertEqual(settings['permissions']['allow'], [])
            self.assertEqual(set(settings['permissions']['deny']), {'mcp(*)', 'command(*)', 'read_file(*)', 'write_file(*)', 'read_url(*)', 'execute_url(*)'})
            self.fake.calls.append(args)
            kwargs['event']({'event': 'init', 'conversation_id': '12345678-1234-1234-1234-123456789012'})
            kwargs['event']({'event': 'result', 'result': {'status': 'SUCCESS', 'response': response}})
            return {'exit_code': 0, 'stdout': '', 'stderr': ''}
        self.fake.run = text_response
        self.start(task['task_id'])
        result = self.engine.run(task['task_id'])
        self.assertEqual(result['state'], 'completed')
        self.assertTrue(result['response_truncated'])
        self.assertEqual(len(result['response']), 4000)
        self.assertFalse(result.get('response_transport_truncated', False))
        self.assertEqual(Path(result['response_path']).read_text(encoding='utf-8'), response)
        self.assertEqual(json.loads(Path(result['artifacts_path']).read_text(encoding='utf-8')), [])
        self.assertFalse(result['artifacts_available'])
        self.assertEqual(self.start(task['task_id'], 'turn-2', assessment='satisfied', observation='Read full direct text', feedback='继续本轮具体修订', context='reuse')['turn'], 2)
        self.assertEqual(self.engine.run(task['task_id'])['state'], 'completed')
        self.assertTrue(any(arg.startswith('--conversation=') for arg in self.fake.calls[-1]))
        self.assertIn('继续本轮具体修订', (folder / 'turn-2-request.txt').read_text(encoding='utf-8'))

    def test_text_only_creation_and_launch_conflicts_keep_idempotency_and_legacy_digest(self):
        with self.assertRaisesRegex(ValueError, 'TEXT_ONLY_CONFLICT'):
            self.create(text_only=True)
        with self.assertRaisesRegex(ValueError, 'boolean'):
            self.create(text_only='true', files=[])
        task = self.create(text_only=True, files=[])
        self.assertEqual(self.create(text_only=True, files=[])['task_id'], task['task_id'])
        with self.assertRaisesRegex(ValueError, 'REQUEST_CONFLICT'):
            self.create(text_only=False, files=[])
        with self.assertRaisesRegex(ValueError, 'REQUEST_CONFLICT'):
            self.create(request_id='new-id', files=[], text_only=False)
        duplicate = self.create(request_id='new-id', files=[], text_only=True)
        self.assertTrue(duplicate['duplicate_workflow'])
        self.assertTrue(duplicate['text_only'])
        for grant in [{'commands': ['echo text']}, {'mcp_tools': ['fixture/read']}]:
            with self.assertRaisesRegex(ValueError, 'TEXT_ONLY_CONFLICT'):
                self.start(task['task_id'], **grant)
        self.assertEqual(self.engine.task(task['task_id'])['turn'], 0)
        self.assertEqual(self.start(task['task_id'])['turn'], 1)
        self.assertEqual(self.start(task['task_id'])['turn'], 1)
        self.assertEqual(self.fake.models, 0)
        legacy = self.create(session_id='legacy-chat')
        value = self.engine.task(legacy['task_id'])
        value.pop('text_only')
        original_intent = {'original_request': value['original_request'], 'objective': value['objective'],
                           'files': [str(self.source)], 'session_id': value['session_id'], 'plugins': []}
        self.assertEqual(value['request_digest'], digest(original_intent))
        self.engine.store.save_task(value)
        self.assertFalse(self.create(session_id='legacy-chat', text_only=False)['text_only'])
        self.assertFalse(self.create(session_id='legacy-chat')['text_only'])
        with self.assertRaisesRegex(ValueError, 'REQUEST_CONFLICT'):
            self.create(files=[], session_id='legacy-chat', text_only=True)
        with self.assertRaisesRegex(ValueError, 'REQUEST_CONFLICT'):
            self.create(request_id='new-id', files=[], session_id='legacy-chat', text_only=True)
        duplicate = self.create(request_id='new-id', session_id='legacy-chat')
        self.assertTrue(duplicate['duplicate_workflow'])
        self.assertEqual(duplicate['task_id'], legacy['task_id'])
        self.start(legacy['task_id'])
        legacy_result = self.engine.run(legacy['task_id'])
        self.assertEqual(legacy_result['state'], 'completed')
        self.assertIn('本轮输出目录', self.fake.prompts[-1])
        self.assertTrue(legacy_result['artifacts_available'])

    def test_mode_conflict_cannot_reset_workflow_state_or_return_wrong_task(self):
        for mode in (False, True):
            with self.subTest(text_only=mode):
                kwargs = {'session_id': f'blocked-{mode}', 'files': [] if mode else [str(self.source)], 'text_only': mode}
                task = self.create(**kwargs)
                value = self.engine.task(task['task_id'])
                value.update(state='stopped_no_progress', no_progress=2, turn=3)
                self.engine.store.save_task(value)
                receipt = self.engine.home / 'tasks' / (task['task_id'] + '.json')
                workflows = (self.engine.home / 'workflows.json').read_bytes()
                before = receipt.read_bytes()
                kwargs.update(request_id='different-id', files=[])
                with self.assertRaisesRegex(ValueError, 'REQUEST_CONFLICT'):
                    self.create(**{**kwargs, 'text_only': not mode})
                same_mode = self.create(**kwargs)
                self.assertTrue(same_mode['duplicate_workflow'])
                self.assertEqual(same_mode['task_id'], task['task_id'])
                self.assertEqual((same_mode['state'], same_mode['no_progress'], same_mode['turn']), ('stopped_no_progress', 2, 3))
                self.assertEqual(receipt.read_bytes(), before)
                self.assertEqual((self.engine.home / 'workflows.json').read_bytes(), workflows)
                self.assertFalse((self.engine.shared / digest({'session': kwargs['session_id'], 'request': kwargs['request_id']})[:32]).exists())
                self.assertEqual(self.fake.models, 0)

    def test_text_only_needs_capability_preserves_denial_and_never_replays(self):
        task = self.create(files=[], text_only=True)
        def denied(args, **kwargs):
            self.fake.models += 1
            kwargs['event']({'event': 'step_update', 'step_update': {'step_type': 'tool', 'tool_name': 'mcp_fixture_search', 'step_index': 8, 'state': 'ERROR'}})
            kwargs['event']({'event': 'step_update', 'step_update': {'step_type': 'tool', 'tool_name': 'run_command', 'step_index': 9, 'state': 'ERROR', 'tool_info': {'parameters': {'CommandLine': 'echo text'}}}})
            return {'exit_code': 0, 'stdout': '', 'stderr': 'a tool required the "mcp" permission that headless mode cannot prompt for, so it was auto-denied.'}
        self.fake.run = denied
        ident = task['task_id']
        self.start(ident)
        result = self.engine.run(ident)
        self.assertEqual(result['state'], 'needs_capability')
        self.assertFalse(result['response'])
        self.assertEqual(result['artifacts'], [])
        self.assertEqual(result['continuation']['next_action'], 'inspect_existing_artifacts_no_replay')
        self.assertEqual(result['capability_status']['observed_failed_tools'], [{'step_index': 8, 'tool': 'mcp_fixture_search'}])
        self.assertFalse(result['capability_requests'][0]['can_grant_exactly'])
        self.assertEqual(self.start(ident)['state'], 'needs_capability')
        self.assertEqual(self.fake.models, 1)
        with self.assertRaisesRegex(ValueError, 'TEXT_ONLY_CONFLICT'):
            self.start(ident, 'new', mcp_tools=['fixture/search'], assessment='blocked', observation='Attempted a prohibited search')
        self.assertFalse(self.engine.task(ident)['rounds'][0].get('assessment'))
        self.start(ident, 'turn-2', context='reuse', feedback='只依据已有上下文返回正文', assessment='blocked', observation='No response or artifacts')
        self.assertEqual(self.engine.run(ident)['state'], 'stopped_no_progress')
        self.assertEqual(self.fake.models, 2)
        with self.assertRaisesRegex(ValueError, 'TASK_HALTED'):
            self.start(ident, 'turn-3', context='new')

    def test_text_only_empty_response_is_not_delivered(self):
        task = self.create(files=[], text_only=True)
        def empty(args, **kwargs):
            kwargs['event']({'event': 'result', 'result': {'status': 'SUCCESS', 'response': '  \n'}})
            return {'exit_code': 0, 'stdout': '', 'stderr': ''}
        self.fake.run = empty
        self.start(task['task_id'])
        result = self.engine.run(task['task_id'])
        self.assertEqual(result['state'], 'failed')
        self.assertIn('TEXT_RESPONSE_EMPTY', result['error'])

    def test_text_only_transport_caps_stop_with_explicit_incomplete_response(self):
        script = self.base / 'overflow-cli.py'
        script.write_text('''import sys
sys.stdin.buffer.read()
if sys.argv[1]=='line':
 print('x'*(1024*1024),flush=True)
else:
 for _ in range(9):
  print('x'*(1024*1023),flush=True)
''', encoding='utf-8')
        for kind, expected_error in [('line', 'CLI_LINE_TOO_LARGE'), ('total', 'CLI_OUTPUT_LIMIT')]:
            with self.subTest(cap=kind):
                task = self.create(files=[], text_only=True, session_id='limit-' + kind)
                def response(args, **kwargs):
                    kwargs['event']({'event': 'result', 'result': {'status': 'SUCCESS', 'response': '前轮完整正文'}})
                    return {'exit_code': 0, 'stdout': '', 'stderr': ''}
                self.fake.run = response
                self.start(task['task_id'])
                previous = self.engine.run(task['task_id'])
                self.assertEqual(previous['state'], 'completed')
                previous_path = Path(previous['response_path'])
                self.fake.run = Runner([sys.executable, str(script), kind]).run
                self.start(task['task_id'], 'turn-2', assessment='improved', observation='Read first complete response')
                result = self.engine.run(task['task_id'])
                self.assertEqual(result['state'], 'failed')
                self.assertIn(expected_error, result['error'])
                self.assertTrue(result['response_transport_truncated'])
                self.assertNotIn('response', result)
                self.assertNotIn('response_path', result)
                self.assertFalse((Path(task['shared_dir']) / 'turn-2-response.txt').exists())
                self.assertEqual(previous_path.read_text(encoding='utf-8'), '前轮完整正文')
                self.assertEqual(self.start(task['task_id'], 'turn-2', assessment='improved', observation='Read first complete response')['state'], 'failed')
                with self.assertRaisesRegex(ValueError, 'TASK_HALTED'):
                    self.start(task['task_id'], 'turn-3')

    def test_ordinary_task_lifecycle_never_queries_quota(self):
        with patch.object(self.fake, 'quota', side_effect=AssertionError('unexpected quota query')) as quota:
            self.engine.setup(self.engine.shared)
            task = self.create()
            ident = task['task_id']
            for result in (task, self.engine.status(ident), self.start(ident),
                           self.engine.run(ident), self.engine.status(ident)):
                self.assertNotIn('quota', result)
            self.engine.assess(ident, 'improved', 'Viewed actual fixture output')
            result = self.start(ident, 'turn-2', feedback='Finish the design')
            self.assertEqual(result['state'], 'queued')
            self.assertNotIn('quota', result)
            self.assertEqual(self.engine.run(ident)['state'], 'completed')
            quota.assert_not_called()
        self.assertFalse(self.engine.store.read('sessions', {}))
        self.assertEqual(self.fake.models, 2)
        self.assertNotIn('quota', self.engine.task(ident))

    def test_actual_cli_exhaustion_preserves_queued_receipt_and_stops(self):
        task = self.create()
        ident = task['task_id']
        def exhausted(args, **kwargs):
            self.fake.models += 1
            kwargs['event']({'event': 'result', 'result': {'status': 'RESOURCE_EXHAUSTED', 'error': 'Official quota exhausted'}})
            return {'exit_code': 1, 'stdout': '', 'stderr': ''}
        self.fake.run = exhausted
        with patch.object(self.fake, 'quota', side_effect=AssertionError('unexpected quota query')) as quota:
            self.assertEqual(self.start(ident)['state'], 'queued')
            result = self.engine.run(ident)
            self.assertEqual(result['state'], 'stopped_quota')
            self.assertEqual(result['error'], 'Official quota exhausted')
            self.assertEqual(result['rounds'][0]['state'], 'stopped_quota')
            self.assertEqual(self.start(ident)['state'], 'stopped_quota')
            with self.assertRaisesRegex(ValueError, 'TASK_HALTED'):
                self.start(ident, 'another-request')
            quota.assert_not_called()
        self.assertEqual(self.fake.models, 1)
        self.assertEqual(self.engine.task(ident)['launch_receipts'][digest('turn-1')]['turn'], 1)

    def test_legacy_quota_preflight_stop_is_read_only_and_not_a_launch_receipt(self):
        task = self.create()
        ident = task['task_id']
        value = self.engine.task(ident)
        self.fake.fraction = 0
        value.update(state='stopped_quota', quota=quota_policy(self.fake.quota()))
        self.engine.store.save_task(value)
        receipt = self.engine.home / 'tasks' / (ident + '.json')
        before = receipt.read_bytes()
        with patch.object(self.fake, 'quota', side_effect=AssertionError('unexpected quota query')) as quota:
            status = self.engine.status(ident)
            self.assertEqual(status['state'], 'stopped_quota')
            self.assertEqual(status['turn'], 0)
            self.assertNotIn('quota', status)
            self.assertNotIn('quota', self.create())
            with self.assertRaisesRegex(ValueError, 'TASK_HALTED'):
                self.start(ident, 'old-unexecuted-request')
            quota.assert_not_called()
        self.assertNotIn('launch_receipts', self.engine.task(ident))
        self.assertEqual(receipt.read_bytes(), before)

    def test_only_explicit_session_optout_and_new_sessions_restore_defaults(self):
        with self.assertRaises(ValueError):
            self.engine.set_session_enabled('test-chat', False, '')
        self.engine.set_session_enabled('test-chat', False, '本窗口暂时完全不用反重力')
        task = self.create()
        self.assertEqual(self.start(task['task_id'])['state'], 'session_disabled')
        self.engine.set_session_enabled('test-chat', True, '恢复本窗口的反重力调用')
        self.assertEqual(self.engine.status(task['task_id'])['state'], 'session_disabled')
        self.assertEqual(self.fake.models, 0)
        self.assertEqual(self.start(task['task_id'])['state'], 'queued')
        other = self.create(session_id='new-chat')
        self.assertEqual(self.start(other['task_id'])['state'], 'queued')

    def test_two_no_improvements_stop_even_with_new_context_or_request_id(self):
        task = self.create()
        self.start(task['task_id'])
        self.engine.run(task['task_id'])
        self.start(task['task_id'], 'turn-2', assessment='unchanged', observation='The layout still has the original overlap', context='new')
        result = self.engine.run(task['task_id'])
        self.assertEqual(result['state'], 'stopped_no_progress')
        self.assertEqual(self.fake.models, 2)
        with self.assertRaisesRegex(ValueError, 'TASK_HALTED'):
            self.start(task['task_id'], 'turn-3', context='new')
        self.assertEqual(self.create(request_id='try-to-reset')['state'], 'stopped_no_progress')

    def test_assessment_required_and_cannot_be_rewritten_to_clear_counter(self):
        task = self.create()
        self.start(task['task_id'])
        self.engine.run(task['task_id'])
        with self.assertRaisesRegex(ValueError, 'ASSESS_RESULT_REQUIRED'):
            self.start(task['task_id'], 'turn-2')
        self.engine.assess(task['task_id'], 'unchanged', 'Actual preview unchanged')
        self.engine.assess(task['task_id'], 'unchanged', 'Actual preview unchanged')
        with self.assertRaisesRegex(ValueError, 'ASSESSMENT_ALREADY_RECORDED'):
            self.engine.assess(task['task_id'], 'improved', 'A fabricated reset')
        self.assertEqual(self.engine.task(task['task_id'])['no_progress'], 1)

    def test_delayed_prior_launch_readback_never_queues_third_turn(self):
        for legacy in (False, True):
            with self.subTest(legacy_latest_only=legacy):
                task = self.create(session_id=f'late-replay-{legacy}')
                ident = task['task_id']
                self.start(ident, 'A')
                self.engine.run(ident)
                self.engine.assess(ident, 'improved', 'First output read')
                if legacy:
                    value = self.engine.task(ident)
                    value.pop('launch_receipts')
                    self.engine.store.save_task(value)
                receipt = self.engine.home / 'tasks' / (ident + '.json')
                before = receipt.read_bytes()
                self.assertEqual(self.start(ident, 'A')['turn'], 1)
                self.assertEqual(receipt.read_bytes(), before)
                self.start(ident, 'B', feedback='Second output', context='reuse')
                self.engine.run(ident)
                self.engine.assess(ident, 'improved', 'Second output read')
                before = receipt.read_bytes()
                models = self.fake.models
                returned = self.start(ident, 'A')
                self.assertEqual((returned['turn'], returned['state']), (2, 'completed'))
                self.assertNotIn('launch_receipts', returned)
                self.assertNotIn('last_launch_digest', returned)
                self.assertFalse(any('launch_receipts' in row for row in returned['rounds']))
                with self.assertRaisesRegex(ValueError, 'REQUEST_CONFLICT'):
                    self.start(ident, 'A', feedback='Different first-turn content')
                self.assertEqual(self.start(ident, 'B', feedback='Second output', context='reuse')['turn'], 2)
                self.assertEqual(receipt.read_bytes(), before)
                self.assertEqual(self.fake.models, models)
                self.assertEqual(set(self.engine.task(ident)['launch_receipts']), {digest('A'), digest('B')})

    def test_auth_timeout_is_not_a_model_timeout(self):
        runner = Runner(['synthetic-cli'])
        for error in (ValueError('TURN_TIMEOUT: synthetic'), ValueError('IDLE_TIMEOUT: synthetic'),
                      subprocess.TimeoutExpired(['login', '--status'], 15)):
            with self.subTest(kind=type(error).__name__), patch.object(runner, 'run', side_effect=error):
                result = runner.auth()
                self.assertIsNone(result['signed_in'])
                self.assertFalse(result['state_known'])
                self.assertEqual(result['phase'], 'account_status')
                self.assertEqual(result['error_code'], 'AUTH_STATUS_TIMEOUT')
                self.assertNotIn('TURN_TIMEOUT', json.dumps(result))
        with patch.object(runner, 'run', side_effect=ValueError('AGY_NOT_FOUND: missing')):
            with self.assertRaisesRegex(ValueError, 'AGY_NOT_FOUND'):
                runner.auth()

    def test_stale_bridge_does_not_claim_a_turn_or_replay_when_reloaded(self):
        ident = self.create()['task_id']
        with patch('bridge.engine.BRIDGE_ROOT', self.base / 'removed-cache'), \
             patch.object(self.fake, 'auth', side_effect=AssertionError('no authentication on stale entry')), \
             patch('bridge.engine.subprocess.Popen', side_effect=AssertionError('no missing worker spawn')):
            pending = self.engine.launch(ident, 'stable')
            self.assertEqual((pending['state'], pending['turn']), ('prepared', 0))
            self.assertEqual(pending['launch_preflight']['error_code'], 'BRIDGE_RELOAD_REQUIRED')
            self.assertFalse(pending['launch_preflight']['task_started'])
            self.assertFalse(pending['launch_preflight']['queued'])
            self.assertTrue(pending['launch_preflight']['retry_same_request'])
            self.assertIn('Reload', self.engine.status(ident)['continuation']['next_action'])
            self.assertNotIn('launch_receipts', self.engine.task(ident))
            with self.assertRaisesRegex(ValueError, 'REQUEST_CONFLICT'):
                self.engine.launch(ident, 'changed')
        current = Engine(self.engine.home, self.fake)
        self.assertEqual(current.launch(ident, 'stable', spawn=False)['turn'], 1)
        self.assertEqual(current.run(ident)['state'], 'completed')
        self.assertEqual(current.launch(ident, 'stable')['turn'], 1)
        self.assertEqual(self.fake.models, 1)

    def test_early_worker_exit_before_entry_is_not_a_deadline(self):
        ident = self.create()['task_id']
        self.start(ident)
        row = self.engine.task(ident)
        row.update(worker_pid=12345, worker_progress={'phase': 'spawned'})
        self.engine.store.save_task(row)
        self.engine.store.save(self.engine.worker_receipt_name(ident, 1, 12345, 'exit'), {'exit_code': 2})
        with patch('bridge.engine.process_alive', return_value=False):
            result = self.engine.status(ident)
        self.assertEqual(result['state'], 'failed')
        self.assertIn('WORKER_START_FAILED', result['error'])
        self.assertEqual(self.fake.models, 0)

    def test_auth_timeout_durable_readback_then_retry_only_once(self):
        ident = self.create()['task_id']
        unknown = {'signed_in': None, 'state_known': False, 'error_code': 'AUTH_STATUS_TIMEOUT'}
        with patch.object(self.fake, 'auth', return_value=unknown):
            pending = self.start(ident)
        self.assertEqual((pending['state'], pending['turn']), ('prepared', 0))
        self.assertEqual(self.fake.models, 0)
        read = Engine(self.engine.home, self.fake).status(ident)
        self.assertEqual(pending['launch_preflight'], read['launch_preflight'])
        self.assertFalse(read['launch_preflight']['task_started'])
        self.assertFalse(read['launch_preflight']['queued'])
        self.assertNotIn('pending_launch_digest', read)
        self.assertNotIn('launch_receipts', self.engine.task(ident))
        with self.assertRaisesRegex(ValueError, 'REQUEST_CONFLICT'):
            self.start(ident, feedback='different')
        queued = self.start(ident)
        self.assertNotIn('launch_preflight', queued)
        self.assertEqual(queued['turn'], 1)
        self.assertEqual(self.engine.run(ident)['state'], 'completed')
        self.assertEqual(self.start(ident)['turn'], 1)
        self.assertEqual(self.fake.models, 1)

    def test_preflight_cancellation_and_inline_review_do_not_restart(self):
        ident = self.create()['task_id']
        self.start(ident)
        self.engine.run(ident)
        args = dict(request_id='second', assessment='unchanged', observation='Checked output')
        with patch.object(self.fake, 'auth', return_value={'signed_in': None, 'state_known': False}):
            for _ in range(2):
                outcome = self.start(ident, **args)
                self.assertEqual((outcome['turn'],outcome['no_progress']), (1, 1))
        self.assertEqual(self.start(ident, **args)['turn'], 2)
        self.assertEqual(self.fake.models, 1)
        other = self.create(request_id='other', original_request='another review')['task_id']
        with patch.object(self.fake, 'auth', return_value={'signed_in': None}):
            self.start(other)
        self.assertFalse(self.engine.cancel(other)['launch_preflight']['retry_same_request'])
        with self.assertRaisesRegex(ValueError, 'TASK_HALTED'):
            self.start(other)

    def test_launch_preflight_does_not_record_unexecuted_request(self):
        task = self.create()
        ident = task['task_id']
        auth = self.fake.auth
        self.fake.auth = lambda: {'signed_in': False}
        with self.assertRaisesRegex(ValueError, 'LOGIN_REQUIRED'):
            self.start(ident, 'preflight')
        self.assertNotIn('launch_receipts', self.engine.task(ident))
        self.fake.auth = auth
        self.assertEqual(self.start(ident, 'preflight')['turn'], 1)
        self.assertEqual(len(self.engine.task(ident)['launch_receipts']), 1)

    def test_capability_recovery_preserves_long_exact_command_artifacts_and_assessment(self):
        task=self.create();original=self.fake.run;command='python -c "print(\''+'x'*2400+'\')"'
        def denied(args,**kwargs):
            folder=Path(kwargs['cwd']);(folder/'output/turn-1/available.svg').write_text('<svg/>')
            kwargs['event']({'event':'step_update','step_update':{'step_type':'tool','tool_name':'run_command','step_index':1,'state':'ERROR','tool_info':{'parameters':{'CommandLine':command}}}})
            return {'exit_code':1,'stdout':'','stderr':'permission denied: headless mode cannot prompt'}
        self.fake.run=denied;self.start(task['task_id']);result=self.engine.run(task['task_id'])
        self.assertEqual(result['state'],'needs_capability');self.assertTrue(result['artifacts_available']);self.assertTrue(result['verification_incomplete'])
        self.assertEqual(result['failed_command_requests'],[command]);self.assertTrue(result['capability_requests'][0]['can_grant_exactly'])
        self.assertEqual(json.loads(Path(result['capability_requests_path']).read_text())[0]['command'],command)
        self.assertTrue(result['continuation']['assessment_required'])
        self.engine.assess(task['task_id'],'blocked','Read the actual generated SVG; command verification remains blocked')
        self.assertTrue(self.engine.status(task['task_id'])['continuation']['already_assessed'])
        entry_spec=importlib.util.spec_from_file_location('bridge_entry_review',PLUGIN/'main.py');entry=importlib.util.module_from_spec(entry_spec);entry_spec.loader.exec_module(entry)
        args={'task_id':task['task_id'],'request_id':'turn-2','feedback':'Use the same exact authorized command','commands':[command]}
        entry.validate('continue_task',args)
        self.start(task['task_id'],'turn-2',feedback=args['feedback'],commands=[command]);self.fake.run=original
        self.assertEqual(self.engine.run(task['task_id'])['state'],'completed')
        settings=json.loads((Path(task['shared_dir'])/'session-settings-2.json').read_text())
        rule=next(value for value in settings['permissions']['allow'] if value.startswith('command(regex:'))
        pattern=rule[len('command(regex:'):-1]
        self.assertIsNotNone(re.fullmatch(pattern,command));self.assertIsNone(re.fullmatch(pattern,command+' && other'))

    def test_timeout_and_stale_worker_never_remain_in_progress(self):
        task = self.create()
        self.start(task['task_id'])
        self.fake.error = 'IDLE_TIMEOUT: synthetic no activity'
        self.assertEqual(self.engine.run(task['task_id'])['state'], 'timed_out')
        other = self.create(session_id='stale-chat')
        value = self.engine.task(other['task_id'])
        value.update(state='queued', queued_at=time.time() - 100)
        self.engine.store.save_task(value)
        result = self.engine.status(other['task_id'])
        self.assertEqual(result['state'], 'timed_out')
        self.assertTrue(result['cancel_requested'])

    @unittest.skipUnless(os.name == 'nt', 'Windows file sharing semantics')
    def test_atomic_windows_transient_reader_reuses_fsynced_temporary_file(self):
        target = self.base / 'receipt.json'
        atomic(target, {'state': 'running'})
        ready, release = threading.Event(), threading.Event()
        def read():
            with target.open('r', encoding='utf-8'):
                ready.set()
                release.wait(5)
        reader = threading.Thread(target=read)
        reader.start()
        self.assertTrue(ready.wait(5))
        original_replace = os.replace
        attempts, sharing_errors = [], []
        def replace(source, destination):
            attempts.append((source, destination))
            try:
                original_replace(source, destination)
            except PermissionError as error:
                sharing_errors.append(error.winerror)
                release.set()
                raise
        try:
            with patch('bridge.state.os.replace', side_effect=replace), patch('bridge.state.os.fsync', wraps=os.fsync) as fsync:
                atomic(target, {'state': 'timed_out'})
                self.assertEqual(fsync.call_count, 1)
        finally:
            release.set()
            reader.join(5)
        self.assertFalse(reader.is_alive())
        self.assertTrue(sharing_errors)
        self.assertTrue(all(code in {5, 32, 33} for code in sharing_errors))
        self.assertGreaterEqual(len(attempts), 2)
        self.assertEqual(len(set(attempts)), 1)
        self.assertEqual(json.loads(target.read_text(encoding='utf-8')), {'state': 'timed_out'})
        self.assertEqual(list(self.base.glob('.bridge-*')), [])

    @unittest.skipUnless(os.name == 'nt', 'Windows file sharing semantics')
    def test_atomic_windows_persistent_reader_stops_with_original_sharing_error(self):
        target = self.base / 'persistent.json'
        atomic(target, {'state': 'running'})
        before = target.read_bytes()
        with target.open('r', encoding='utf-8'), patch('bridge.state.os.replace', wraps=os.replace) as replace, patch('bridge.state.os.fsync', wraps=os.fsync) as fsync:
            start = time.monotonic()
            with self.assertRaises(PermissionError) as failure:
                atomic(target, {'state': 'timed_out'})
            elapsed = time.monotonic() - start
            self.assertIn(failure.exception.winerror, {5, 32, 33})
            self.assertGreaterEqual(replace.call_count, 2)
            self.assertEqual(fsync.call_count, 1)
        self.assertGreaterEqual(elapsed, .5)
        self.assertLess(elapsed, 2)
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(list(self.base.glob('.bridge-*')), [])

    def test_atomic_other_platform_error_or_missing_temporary_file_is_not_retried(self):
        target = self.base / 'not-retried.json'
        for platform, code, remove in [('posix', 5, False), ('nt', 123, False), ('nt', 5, True)]:
            with self.subTest(platform=platform, code=code, missing=remove):
                error = PermissionError('synthetic replace denial')
                error.winerror = code
                attempts = []
                def replace(source, destination):
                    attempts.append(source)
                    if remove:
                        Path(source).unlink()
                    raise error
                fake_os = SimpleNamespace(name=platform, fdopen=os.fdopen, fsync=os.fsync, replace=replace)
                with patch.object(bridge_state, 'os', fake_os), self.assertRaises(PermissionError) as failure:
                    atomic(target, {'state': 'failed'})
                self.assertIs(failure.exception, error)
                self.assertEqual(len(attempts), 1)
                self.assertFalse(target.exists())
                self.assertEqual(list(self.base.glob('.bridge-*')), [])

    @unittest.skipUnless(os.name == 'nt', 'Windows file sharing semantics')
    def test_idle_timeout_terminal_receipt_survives_reader_and_never_replays_model(self):
        task = self.create()
        ident = task['task_id']
        receipt = self.engine.home / 'tasks' / (ident + '.json')
        def denied(args, **kwargs):
            self.fake.models += 1
            kwargs['event']({'event': 'result', 'result': {'response': ''}})
            return {'exit_code': 0, 'stdout': '', 'stderr': 'a tool required the "mcp" permission that headless mode cannot prompt for, so it was auto-denied.'}
        self.fake.run = denied
        self.start(ident, 'A')
        self.assertEqual(self.engine.run(ident)['state'], 'needs_capability')
        self.engine.assess(ident, 'blocked', 'First turn denied')
        self.start(ident, 'B', context='reuse')
        release = threading.Event()
        readers, sharing_errors = [], []
        def timeout(args, **kwargs):
            self.fake.models += 1
            (Path(kwargs['cwd']) / 'output/turn-2/partial.txt').write_text('synthetic partial', encoding='utf-8')
            ready = threading.Event()
            def hold_receipt():
                with receipt.open('r', encoding='utf-8'):
                    ready.set()
                    release.wait(5)
            reader = threading.Thread(target=hold_receipt)
            readers.append(reader)
            reader.start()
            self.assertTrue(ready.wait(5))
            raise ValueError('IDLE_TIMEOUT: fixture')
        self.fake.run = timeout
        original_replace = os.replace
        def replace(source, destination):
            try:
                original_replace(source, destination)
            except PermissionError as error:
                if destination == receipt:
                    sharing_errors.append(error.winerror)
                    release.set()
                raise
        try:
            with patch('bridge.state.os.replace', side_effect=replace):
                second = self.engine.run(ident, 2)
        finally:
            release.set()
            for reader in readers:
                reader.join(5)
        self.assertTrue(sharing_errors)
        self.assertEqual(second['state'], 'timed_out')
        self.assertIn('IDLE_TIMEOUT', second['error'])
        self.assertTrue(second['artifacts_path'].endswith('turn-2-artifacts.json'))
        self.assertEqual(second['artifacts'][0]['relative'], 'partial.txt')
        with patch('bridge.engine.process_alive', return_value=False):
            self.assertIn('IDLE_TIMEOUT', self.engine.status(ident)['error'])
        self.assertEqual(self.engine.assess(ident, 'blocked', 'Second turn timed out')['no_progress'], 2)
        self.assertEqual(self.start(ident, 'A')['state'], 'stopped_no_progress')
        self.assertEqual(self.start(ident, 'B', context='reuse')['state'], 'stopped_no_progress')
        self.assertEqual(self.fake.models, 2)

    def test_attachment_timeout_has_own_round_paths_and_assessment(self):
        source = self.base / 'attachment.txt'
        source.write_bytes(b'synthetic attachment\n' * 2500)
        for partial in (False, True):
            with self.subTest(partial=partial):
                task = self.create(files=[str(source)], session_id=f'timeout-{partial}')
                ident = task['task_id']
                def denied(args, **kwargs):
                    self.fake.models += 1
                    kwargs['event']({'event': 'init', 'conversation_id': '12345678-1234-1234-1234-123456789012'})
                    kwargs['event']({'event': 'step_update', 'step_update': {'step_type': 'tool', 'tool_name': 'mcp_fixture_read', 'step_index': 1, 'state': 'ERROR'}})
                    kwargs['event']({'event': 'result', 'result': {'response': '', 'usage': {'total_tokens': 7}}})
                    return {'exit_code': 0, 'stdout': '', 'stderr': 'a tool required the "mcp" permission that headless mode cannot prompt for, so it was auto-denied.'}
                self.fake.run = denied
                self.start(ident)
                first = self.engine.run(ident)
                self.assertEqual(first['state'], 'needs_capability')
                self.assertEqual(first['continuation']['assessment_turn'], 1)
                paths = [Path(first['response_path']), Path(first['artifacts_path'])]
                before = [path.read_bytes() for path in paths]
                self.engine.assess(ident, 'blocked', 'Observed no response or deliverable')
                raw_first = dict(self.engine.task(ident)['rounds'][0])
                def timeout(args, **kwargs):
                    self.fake.models += 1
                    self.assertIn('--conversation=12345678-1234-1234-1234-123456789012', args)
                    if partial:
                        (Path(kwargs['cwd']) / 'output/turn-2/partial.txt').write_text('partial fixture', encoding='utf-8')
                    raise ValueError('IDLE_TIMEOUT: fixture')
                self.fake.run = timeout
                launch = {'feedback': 'Use prior context for remaining work', 'context': 'reuse'}
                queued = self.start(ident, 'second', **launch)
                self.assertEqual(queued['turn'], 2)
                self.assertFalse(queued['continuation']['assessment_required'])
                self.assertIsNone(queued['continuation']['assessment_turn'])
                for field in ('response_path', 'artifacts_path', 'usage', 'worker_pid', 'started_at', 'heartbeat', 'finished_at', 'events', 'capability_status'):
                    self.assertNotIn(field, queued)
                second = self.engine.run(ident)
                self.assertEqual(second['state'], 'timed_out')
                self.assertEqual(second['no_progress'], 1)
                self.assertEqual([row['turn'] for row in second['rounds']], [1, 2])
                self.assertEqual(second['rounds'][0]['response_path'], str(paths[0]))
                self.assertEqual(second['rounds'][0]['artifacts_path'], str(paths[1]))
                self.assertNotIn('response_path', second)
                self.assertNotIn('usage', second)
                self.assertTrue(second['artifacts_path'].endswith('turn-2-artifacts.json'))
                self.assertEqual(len(second['artifacts']), int(partial))
                self.assertEqual(second['verification_incomplete'], partial)
                self.assertEqual(second['continuation']['assessment_turn'], 2)
                self.assertTrue(second['continuation']['assessment_required'])
                self.assertEqual(second['continuation']['next_action'], 'assess_task')
                self.assertFalse(second['rounds'][1]['automatic_no_progress'])
                self.assertEqual(self.engine.task(ident)['rounds'][0], raw_first)
                final = self.engine.assess(ident, 'blocked', 'Observed no response or deliverable')
                self.assertEqual((final['state'], final['no_progress']), ('stopped_no_progress', 2))
                self.assertEqual(final['rounds'][1]['state'], 'timed_out')
                self.assertTrue(final['continuation']['already_assessed'])
                self.assertEqual(self.engine.assess(ident, 'blocked', 'Observed no response or deliverable')['no_progress'], 2)
                with self.assertRaisesRegex(ValueError, 'ASSESSMENT_ALREADY_RECORDED'):
                    self.engine.assess(ident, 'improved', 'Different result')
                self.assertEqual(self.start(ident, 'second', **launch)['state'], 'stopped_no_progress')
                with self.assertRaisesRegex(ValueError, 'TASK_HALTED'):
                    self.start(ident, 'third')
                self.assertEqual([path.read_bytes() for path in paths], before)
                self.assertEqual(self.engine.task(ident)['rounds'][0], raw_first)

    def test_queued_cancel_running_cancel_and_spawn_failure_record_their_own_round(self):
        queued = self.create(session_id='queued-cancel')
        self.start(queued['task_id'])
        result = self.engine.cancel(queued['task_id'])
        self.assertEqual((result['state'], result['rounds'][0]['turn']), ('cancelled', 1))
        self.assertNotIn('artifacts_path', result)
        self.assertEqual(self.engine.run(queued['task_id'], 1)['state'], 'cancelled')
        first = self.create(session_id='spawn-failure')
        with patch('bridge.engine.subprocess.Popen', side_effect=OSError('synthetic command detail')):
            result = self.engine.launch(first['task_id'], 'spawn-fails')
        self.assertEqual(result['state'], 'failed')
        self.assertIn('WORKER_START_FAILED', result['error'])
        self.assertNotIn('synthetic command detail', result['error'])
        self.assertEqual(result['continuation']['assessment_turn'], 1)
        self.assertEqual(self.engine.assess(first['task_id'], 'blocked', 'Worker launch failed')['no_progress'], 1)
        running = self.create(session_id='running-cancel')
        started, release = threading.Event(), threading.Event()
        def cancelled(args, **kwargs):
            started.set()
            self.assertTrue(release.wait(5))
            self.assertTrue(kwargs['cancelled']())
            raise ValueError('CANCELLED: fixture')
        self.fake.run = cancelled
        self.start(running['task_id'])
        outcome = []
        worker = threading.Thread(target=lambda: outcome.append(self.engine.run(running['task_id'], 1)))
        worker.start()
        try:
            self.assertTrue(started.wait(5))
            self.assertEqual(self.engine.cancel(running['task_id'])['state'], 'running')
        finally:
            release.set()
            worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(outcome[0]['state'], 'cancelled')
        self.assertEqual(outcome[0]['rounds'][0]['state'], 'cancelled')
        self.assertEqual(outcome[0]['continuation']['next_action'], 'assess_task')

    def test_status_does_not_overwrite_completed_or_newer_turn_and_late_worker_cannot_publish(self):
        task = self.create()
        ident = task['task_id']
        self.start(ident)
        observed, release = threading.Event(), threading.Event()
        def stale_observation(value):
            observed.set()
            self.assertTrue(release.wait(5))
            return True
        outputs = []
        with patch.object(self.engine, 'worker_expired', side_effect=stale_observation):
            watcher = threading.Thread(target=lambda: outputs.append(self.engine.status(ident)))
            watcher.start()
            try:
                self.assertTrue(observed.wait(5))
                self.assertEqual(self.engine.run(ident, 1)['state'], 'completed')
                self.start(ident, 'second', assessment='improved', observation='New result requested')
            finally:
                release.set()
                watcher.join(10)
        self.assertFalse(watcher.is_alive())
        self.assertEqual((outputs[0]['state'], outputs[0]['turn']), ('queued', 2))
        self.assertEqual(self.engine.run(ident, 1)['state'], 'queued')
        self.assertEqual(self.fake.models, 1)
        entered, finish = threading.Event(), threading.Event()
        def late(args, **kwargs):
            entered.set()
            self.assertTrue(finish.wait(10))
            kwargs['event']({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'late uncommitted response'}})
            return {'exit_code': 0, 'stdout': '', 'stderr': ''}
        self.fake.run = late
        outcomes = []
        worker = threading.Thread(target=lambda: outcomes.append(self.engine.run(ident, 2)))
        worker.start()
        try:
            self.assertTrue(entered.wait(5))
            with lock(self.engine.home, 'state-' + ident, timeout=2):
                stale = self.engine.task(ident)
                stale['queued_at'] = time.time() - 700
                self.engine.store.save_task(stale)
            timed_out = self.engine.status(ident)
            self.assertEqual(timed_out['state'], 'timed_out')
            self.assertTrue(timed_out['verification_incomplete'])
            self.engine.assess(ident, 'blocked', 'Observed a deadlined worker without response')
            receipt = self.engine.home / 'tasks' / (ident + '.json')
            before = receipt.read_bytes()
        finally:
            finish.set()
            worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(outcomes[0]['state'], 'timed_out')
        self.assertEqual(receipt.read_bytes(), before)
        self.assertFalse((Path(task['shared_dir']) / 'turn-2-response.txt').exists())
        self.assertEqual(self.engine.task(ident)['rounds'][1]['assessment'], 'blocked')

    def test_spawn_return_after_finalization_cannot_overwrite_timeout(self):
        for failed in (False, True):
            with self.subTest(spawn_failed=failed):
                task = self.create(session_id=f'late-spawn-{failed}')
                ident = task['task_id']
                class LateProcess:
                    pid = 4321
                    def wait(self):
                        return None
                def late_spawn(*args, **kwargs):
                    with lock(self.engine.home, 'state-' + ident, timeout=2):
                        pending = self.engine.task(ident)
                        pending['queued_at'] = time.time() - 100
                        self.engine.store.save_task(pending)
                    self.assertEqual(self.engine.status(ident)['state'], 'timed_out')
                    if failed:
                        raise OSError('synthetic launch failure')
                    return LateProcess()
                with patch('bridge.engine.subprocess.Popen', side_effect=late_spawn):
                    result = self.engine.launch(ident, 'late')
                self.assertEqual(result['state'], 'timed_out')
                self.assertNotIn('worker_pid', result)
                self.assertEqual(len(result['rounds']), 1)
                self.assertIn('WORKER_DEADLINE', result['error'])

    def test_preparation_and_inventory_errors_finalize_without_false_empty_inventory(self):
        for mode in ('directory', 'scan', 'inventory-write'):
            with self.subTest(mode=mode):
                task = self.create(session_id='failure-' + mode)
                ident = task['task_id']
                self.start(ident)
                if mode == 'directory':
                    (Path(task['shared_dir']) / 'output/turn-1').write_text('not a directory')
                    result = self.engine.run(ident)
                elif mode == 'scan':
                    with patch.object(self.engine, 'artifacts', side_effect=OSError('synthetic read failure')):
                        result = self.engine.run(ident)
                else:
                    def write(path, content):
                        if Path(path).name == 'turn-1-artifacts.json':
                            raise OSError('synthetic inventory write failure')
                        return atomic(path, content)
                    with patch('bridge.engine.atomic', side_effect=write):
                        result = self.engine.run(ident)
                self.assertEqual(result['state'], 'failed')
                self.assertEqual(result['continuation']['assessment_turn'], 1)
                self.assertTrue(result['verification_incomplete'])
                self.assertNotIn('artifacts_path', result)
                if mode != 'inventory-write':
                    self.assertNotIn('artifacts', result)
                self.assertFalse(result['rounds'][0]['automatic_no_progress'])

    def test_legacy_missing_round_status_is_read_only_and_assess_materializes_current_turn(self):
        task = self.create()
        ident = task['task_id']
        folder = Path(task['shared_dir'])
        old_response = folder / 'turn-1-response.txt'
        old_inventory = folder / 'turn-1-artifacts.json'
        atomic(old_response, b'')
        atomic(old_inventory, [])
        prior = {'turn': 1, 'state': 'needs_capability', 'response': '', 'artifacts': [], 'signature': 'legacy-signature',
                 'assessment': 'blocked', 'observation': 'Known prior block', 'assessment_digest': 'legacy-assessment-digest'}
        value = self.engine.task(ident)
        value.update(turn=2, state='timed_out', rounds=[prior], no_progress=1, error='IDLE_TIMEOUT: fixture',
                     response_path=str(old_response), artifacts_path=str(old_inventory), usage={'total_tokens': 9}, artifacts=[])
        self.engine.store.save_task(value)
        receipt = self.engine.home / 'tasks' / (ident + '.json')
        before = receipt.read_bytes()
        result = self.stdio_task_call('task_status', {'task_id': ident})
        self.assertEqual(result['state'], 'timed_out')
        self.assertEqual([row['turn'] for row in result['rounds']], [1, 2])
        self.assertEqual(result['rounds'][0]['response_path'], str(old_response))
        self.assertEqual(result['rounds'][0]['artifacts_path'], str(old_inventory))
        for key in ('response_path', 'artifacts_path', 'usage', 'artifacts'):
            self.assertNotIn(key, result)
        self.assertEqual(result['continuation']['assessment_turn'], 2)
        self.assertEqual(result['continuation']['next_action'], 'assess_task')
        self.assertEqual(receipt.read_bytes(), before)
        args = {'task_id': ident, 'assessment': 'blocked', 'observation': 'Observed the current timeout'}
        final = self.stdio_task_call('assess_task', args)
        self.assertEqual((final['state'], final['no_progress']), ('stopped_no_progress', 2))
        after = self.engine.task(ident)
        self.assertEqual({key: after['rounds'][0][key] for key in prior}, prior)
        self.assertEqual(after['rounds'][1]['state'], 'timed_out')
        self.assertEqual(after['rounds'][1]['assessment'], 'blocked')
        self.assertEqual(self.stdio_task_call('assess_task', args)['no_progress'], 2)
        self.assertTrue(self.stdio_task_call('assess_task', {**args, 'assessment': 'improved'})['isError'])
        self.assertEqual(old_response.read_bytes(), b'')
        self.assertEqual(json.loads(old_inventory.read_text()), [])

    def test_real_stdio_and_cli_worker_reproduce_attachment_denial_then_idle_timeout(self):
        source = self.base / 'synthetic-attachment.txt'
        source.write_bytes(b'attachment fixture\n' * 3000)
        script = self.base / 'synthetic-two-turn-cli.py'
        script.write_text('''import json,sys,time
from pathlib import Path
args=sys.argv[1:]
if args[:2]==['login','--status']:
 print('Signed in');raise SystemExit(0)
if args[:1]==['usage']:
 print(json.dumps({'command':{'data':{'groups':[{'name':'Gemini','buckets':[{'remaining_fraction':.8}]}]}}}));raise SystemExit(0)
sys.stdin.buffer.read()
turn=Path(args[args.index('--settings')+1]).stem.rsplit('-',1)[1]
print(json.dumps({'event':'init','conversation_id':'12345678-1234-1234-1234-123456789012'}),flush=True)
print(json.dumps({'event':'step_update','step_update':{'step_type':'tool','tool_name':'view_file','state':'DONE','step_index':1}}),flush=True)
if turn=='1':
 print(json.dumps({'event':'step_update','step_update':{'step_type':'tool','tool_name':'mcp_fixture_search','state':'ERROR','step_index':2}}),flush=True)
 print(json.dumps({'event':'result','result':{'response':'','usage':{'total_tokens':7}}}),flush=True)
 print('a tool required the "mcp" permission that headless mode cannot prompt for, so it was auto-denied.',file=sys.stderr,flush=True)
else:
 assert '--conversation=12345678-1234-1234-1234-123456789012' in args
 (Path.cwd()/'output/turn-2/partial.txt').write_text('synthetic partial output',encoding='utf-8')
 time.sleep(4)
''', encoding='utf-8')
        # This per-fixture hook shortens only the test CLI's idle wait. Production
        # Runner settings and the real MCP/worker code are unchanged.
        hook = self.base / 'sitecustomize.py'
        hook.write_text('''from bridge.cli import Runner
original=Runner.run
def bounded(self,args,**kwargs):
 if '--input-format' in args and any(str(p).endswith('synthetic-two-turn-cli.py') for p in self.command):
  kwargs['idle']=1
 return original(self,args,**kwargs)
Runner.run=bounded
''', encoding='utf-8')
        atomic(self.engine.home / 'config.json', {'shared_dir': str(self.engine.shared), 'command': [sys.executable, str(script)]})
        env = dict(os.environ, PYTHONIOENCODING='cp936', PYTHONPATH=os.pathsep.join([str(self.base), str(PLUGIN)]), PYTHONDONTWRITEBYTECODE='1')
        def call(name, args):
            return self.stdio_task_call(name, args, env)
        task = call('create_task', {'original_request': '读取合成附件并按目标处理', 'objective': '返回文字结果',
                                    'session_id': 'actual-stdio-timeout', 'request_id': 'create', 'files': [str(source)]})
        ident = task['task_id']
        def wait_turn():
            for _ in range(160):
                if self.engine.task(ident)['state'] not in {'queued', 'running'}:
                    break
                time.sleep(.05)
            return call('task_status', {'task_id': ident})
        call('start_task', {'task_id': ident, 'request_id': 'turn-1'})
        first = wait_turn()
        self.assertEqual(first['state'], 'needs_capability', first)
        self.assertEqual(first['capability_status']['observed_failed_tools'][0]['tool'], 'mcp_fixture_search')
        self.assertEqual(first['continuation']['assessment_turn'], 1)
        path = Path(first['response_path'])
        first_response = path.read_bytes()
        assessment = {'task_id': ident, 'assessment': 'blocked', 'observation': 'Observed denied search without a response'}
        self.assertEqual(call('assess_task', assessment)['no_progress'], 1)
        launch = {'task_id': ident, 'request_id': 'turn-2', 'context': 'reuse', 'feedback': '仅使用已有上下文'}
        call('continue_task', launch)
        second = wait_turn()
        self.assertEqual(second['state'], 'timed_out', second)
        self.assertIn('IDLE_TIMEOUT', second['error'])
        self.assertEqual(second['continuation']['assessment_turn'], 2)
        self.assertNotIn('response_path', second)
        self.assertTrue(second['artifacts_path'].endswith('turn-2-artifacts.json'))
        self.assertEqual(second['artifacts'][0]['relative'], 'partial.txt')
        self.assertTrue(second['verification_incomplete'])
        final = call('assess_task', {**assessment, 'observation': 'Observed timeout and partial output'})
        self.assertEqual((final['state'], final['no_progress']), ('stopped_no_progress', 2))
        self.assertEqual(call('continue_task', launch)['turn'], 2)
        self.assertEqual(path.read_bytes(), first_response)

    def test_cancel_only_target_and_input_integrity(self):
        first = self.create()
        second = self.create(session_id='other-chat')
        self.engine.cancel(first['task_id'])
        self.assertEqual(self.engine.task(second['task_id'])['state'], 'prepared')
        self.start(second['task_id'])
        Path(second['inputs'][0]['path']).write_text('changed handoff', encoding='utf-8')
        self.assertEqual(self.engine.run(second['task_id'])['state'], 'failed')
        self.assertEqual(self.source.read_text(encoding='utf-8'), 'authorized source\n')
        self.assertEqual(self.fake.models, 0)

    def test_plugin_lost_response_readback_and_retry_never_reinstall(self):
        self.fake.fail_after_install = True
        result = self.engine.plugin_operation('install', 'synthetic-plugin', 'same-install')
        self.assertEqual(result['state'], 'completed')
        again = self.engine.plugin_operation('install', 'synthetic-plugin', 'same-install')
        self.assertEqual(again['state'], 'completed')
        self.assertEqual(len(self.fake.calls), 1)
        with self.assertRaisesRegex(ValueError, 'REQUEST_CONFLICT'):
            self.engine.plugin_operation('uninstall', 'synthetic-plugin', 'same-install')
        self.assertEqual(self.engine.plugin_operation('uninstall', 'synthetic-plugin', 'remove')['state'], 'completed')

    def test_exit_zero_with_native_soft_denial_is_not_reported_completed(self):
        task = self.create()
        self.start(task['task_id'])
        original = self.fake.run
        def deny(*args, **kwargs):
            result = original(*args, **kwargs)
            result['stderr'] = 'jetski: no output produced — a tool required the "command" permission that headless mode cannot prompt for, so it was auto-denied.'
            return result
        self.fake.run = deny
        self.assertEqual(self.engine.run(task['task_id'])['state'], 'needs_capability')

    def test_headless_mcp_denial_preserves_existing_output_without_inventing_grant(self):
        task = self.create()
        original = self.fake.run
        command = 'python -c "print(1)"'
        def denied(args, **kwargs):
            folder = Path(kwargs['cwd'])
            (folder / 'output/turn-1/available.svg').write_text('<svg/>', encoding='utf-8')
            emit = kwargs['event']
            emit({'event': 'step_update', 'step_update': {'step_type': 'tool', 'tool_name': 'mcp_fixture_server_apply_edits', 'step_index': 16,
                                                        'state': 'ACTIVE', 'tool_info': {'parameters': {'private': 'synthetic-unrecorded-argument'}}}})
            emit({'event': 'step_update', 'step_update': {'step_type': 'tool', 'tool_name': 'mcp_fixture_server_apply_edits', 'step_index': 16,
                                                        'state': 'ERROR', 'tool_info': {'error': 'synthetic-unrecorded-error'}}})
            emit({'event': 'step_update', 'step_update': {'step_type': 'tool', 'tool_name': 'run_command', 'step_index': 17, 'state': 'ERROR',
                                                        'tool_info': {'parameters': {'CommandLine': command}}}})
            return {'exit_code': 0, 'stdout': '', 'stderr': 'a tool required the "mcp" permission that headless mode cannot prompt for, so it was auto-denied. mcp(<target>)'}
        self.fake.run = denied
        self.start(task['task_id'])
        result = self.engine.run(task['task_id'])
        self.assertEqual(result['state'], 'needs_capability')
        self.assertIn('MCP_HEADLESS_AUTHORIZATION_UNAVAILABLE', result['error'])
        status = result['capability_status']
        self.assertEqual(status['kind'], 'mcp')
        self.assertFalse(status['headless_prompt_supported'])
        self.assertFalse(status['can_grant_exactly'])
        self.assertFalse(status['model_turn_completed'])
        self.assertEqual(status['observed_failed_tools'], [{'step_index': 16, 'tool': 'mcp_fixture_server_apply_edits'}])
        self.assertEqual(result['continuation']['next_action'], 'inspect_existing_artifacts_no_replay')
        self.assertTrue(result['continuation']['assessment_required'])
        self.assertFalse(result['response'])
        self.assertTrue(result['artifacts_available'])
        self.assertTrue(result['verification_incomplete'])
        self.assertEqual(file_digest(result['artifacts'][0]['path']), result['artifacts'][0]['sha256'])
        # A known command request remains separate; the MCP event yields no grant.
        self.assertEqual(result['capability_requests'], [{'command': command, 'can_grant_exactly': True}])
        self.assertEqual(result['mcp_tools'], [])
        self.assertEqual(self.engine.task(task['task_id'])['capability_status'], status)
        saved = (self.engine.home / 'tasks' / (task['task_id'] + '.json')).read_text(encoding='utf-8')
        self.assertNotIn('synthetic-unrecorded-argument', saved)
        self.assertNotIn('synthetic-unrecorded-error', saved)
        self.engine.assess(task['task_id'], 'improved', 'Inspected the artifact, use a separate supported action for remaining work')
        self.assertTrue(self.engine.status(task['task_id'])['continuation']['already_assessed'])
        self.fake.run = original
        queued = self.start(task['task_id'], 'turn-2', feedback='Use independently supported steps for remaining work')
        self.assertNotIn('capability_status', queued)
        self.assertNotIn('capability_requests_path', queued)
        self.assertEqual(self.engine.run(task['task_id'])['state'], 'completed')

    def test_legacy_headless_mcp_receipt_has_read_only_diagnostic_and_preserves_assessment(self):
        task = self.create()
        value = self.engine.task(task['task_id'])
        value.update(state='needs_capability', turn=1, no_progress=1,
                     error='TASK_CAPABILITY_DENIED: Codex may grant the exact authorized task action',
                     stderr_notice='a tool required the "mcp" permission that headless mode cannot prompt for, so it was auto-denied. mcp(<target>)',
                     events=[{'tool': 'mcp_fixture_ambiguous_name', 'state': 'ACTIVE', 'step_index': 3},
                             {'tool': 'mcp_fixture_ambiguous_name', 'state': 'ERROR', 'step_index': 3}],
                     rounds=[{'turn': 1, 'state': 'needs_capability', 'assessment': 'blocked', 'assessment_digest': 'fixture'}], response='')
        self.engine.store.save_task(value)
        source = self.engine.home / 'tasks' / (task['task_id'] + '.json')
        before = source.read_bytes()
        result = self.engine.status(task['task_id'])
        self.assertIn('MCP_HEADLESS_AUTHORIZATION_UNAVAILABLE', result['error'])
        self.assertEqual(result['continuation']['next_action'], 'inspect_existing_artifacts_no_replay')
        self.assertTrue(result['continuation']['already_assessed'])
        self.assertFalse(result['continuation']['assessment_required'])
        self.assertEqual(result['capability_status']['target_details'], 'unavailable_in_receipt')
        self.assertFalse(result['capability_status']['can_grant_exactly'])
        self.assertEqual(result['capability_status']['observed_failed_tools'], [{'step_index': 3, 'tool': 'mcp_fixture_ambiguous_name'}])
        self.assertNotIn('capability_requests', result)
        self.assertNotIn('capability_requests_path', result)
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(self.fake.models, 0)

    def test_mcp_tool_error_without_headless_denial_is_not_permission_evidence(self):
        task = self.create()
        original = self.fake.run
        def tool_error(args, **kwargs):
            kwargs['event']({'event': 'step_update', 'step_update': {'step_type': 'tool', 'tool_name': 'mcp_fixture_tool', 'step_index': 1, 'state': 'ERROR'}})
            return original(args, **kwargs)
        self.fake.run = tool_error
        self.start(task['task_id'])
        result = self.engine.run(task['task_id'])
        self.assertEqual(result['state'], 'completed')
        self.assertNotIn('capability_status', result)

    def test_links_and_credentials_are_not_shared(self):
        credential = self.base / '.env'
        credential.write_text('SYNTHETIC_SECRET=fixture')
        with self.assertRaises(ValueError):
            self.create(files=[str(credential)])
        target = self.base / 'linked.txt'
        try:
            target.symlink_to(self.source)
        except OSError:
            self.skipTest('Windows cannot create an unprivileged symlink fixture')
        with self.assertRaises(ValueError):
            self.create(request_id='link', files=[str(target)])

    def test_user_selected_tasks_have_no_category_gate_or_automatic_execution(self):
        media = self.base / 'input.wav'
        media.write_bytes(b'synthetic attachment; no model should read it before start')
        for index, request in enumerate(['简单回答问题', '设计后端架构', '前端视觉设计', '普通作业生成Word和PDF', '读取这段音频']):
            with self.subTest(request=request):
                task = self.create(original_request=request, request_id='selected-' + str(index), files=[str(media if index == 4 else self.source)])
                self.assertEqual(self.fake.models, index)
                self.assertEqual(task['state'], 'prepared')
                self.assertNotIn('routing', task)
                self.assertEqual(self.start(task['task_id'])['state'], 'queued')
                self.assertEqual(self.engine.run(task['task_id'])['state'], 'completed')

    def test_legacy_task_classification_does_not_block_or_reappear(self):
        task = self.create(original_request='让反重力帮我设计后端')
        value = self.engine.task(task['task_id'])
        value['routing'] = {'delegate': False, 'kind': 'backend'}
        self.engine.store.save_task(value)
        self.assertNotIn('routing', self.engine.status(task['task_id']))
        self.assertEqual(self.start(task['task_id'])['state'], 'queued')
        self.assertEqual(self.engine.run(task['task_id'])['state'], 'completed')

    def test_quota_model_group_and_multiple_windows(self):
        rows = [{'group': 'Gemini', 'description': 'Gemini test', 'remaining_percent': 0},
                {'group': 'Claude', 'description': 'Claude test', 'remaining_percent': 90}]
        self.assertFalse(quota_policy({'buckets': rows}, 'Claude')['exhausted'])
        self.assertTrue(quota_policy({'buckets': rows}, 'Gemini')['exhausted'])
        same_group = [{**rows[0], 'remaining_percent': 90}, rows[0]]
        self.assertTrue(quota_policy({'buckets': same_group})['exhausted'])
        self.assertTrue(quota_policy({'buckets': []})['quota_unknown'])

    def test_actual_stream_json_mcp_health_has_no_setup_or_model_side_effect(self):
        home = self.base / 'fresh-health'
        messages = [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}},
                    {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
                    {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'health', 'arguments': {}}}]
        result = subprocess.run([sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(home), '--stdio'],
                                input='\n'.join(json.dumps(m) for m in messages) + '\n', text=True, capture_output=True, encoding='utf-8', timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = [json.loads(line) for line in result.stdout.splitlines()]
        definitions = {tool['name']: tool for tool in rows[1]['result']['tools']}
        self.assertEqual(len(definitions), 14)
        self.assertEqual(len(rows[1]['result']['tools']), len(definitions))
        wait = definitions['wait_for_availability']
        self.assertTrue(wait['annotations']['readOnlyHint'])
        self.assertEqual(wait['inputSchema']['properties']['wait_ms'],
                         {'type': 'integer', 'minimum': 1, 'maximum': 15000})
        self.assertNotIn('route_task', definitions)
        self.assertNotIn('kind', definitions['create_task']['inputSchema']['properties'])
        self.assertIn('set_session_enabled', definitions)
        published_version = json.loads((PLUGIN / 'plugin.json').read_text(encoding='utf-8'))['version']
        self.assertEqual(rows[0]['result']['serverInfo']['version'], published_version)
        health = json.loads(rows[2]['result']['content'][0]['text'])
        self.assertEqual(health['version'], published_version)
        self.assertTrue(health['worker_runtime']['available'])
        self.assertFalse(health['worker_runtime']['reload_required'])
        self.assertFalse(home.exists())

    def test_actual_stdio_and_json_cli_text_only_task_uses_synthetic_cli(self):
        script = self.base / 'text-cli.py'
        script.write_text('''import json,sys
from pathlib import Path
args=sys.argv[1:]
if args[:2]==['login','--status']:
 print('Signed in');raise SystemExit(0)
if args[:1]==['usage']:
 with Path(__file__).with_suffix('.usage').open('a', encoding='utf-8') as log: log.write('usage'+chr(10))
 print(json.dumps({'command':{'data':{'groups':[{'name':'Gemini','buckets':[{'remaining_fraction':.29,'reset_time':'synthetic-reset','window':'weekly'}]}]}}}));raise SystemExit(0)
prompt=json.loads(sys.stdin.buffer.read())['message']['content']
settings=json.loads(Path(args[args.index('--settings')+1]).read_text(encoding='utf-8'))
assert not settings['permissions']['allow'] and 'mcp(*)' in settings['permissions']['deny']
assert prompt.startswith('/writing-skill') and 'handoff.json' not in prompt and str(Path.cwd()) not in prompt
assert 'Unicode: 合成脚本😀' in prompt
print(json.dumps({'event':'result','result':{'status':'SUCCESS','response':'合成文字😀'}}),flush=True)
''', encoding='utf-8')
        atomic(self.engine.home / 'config.json', {'shared_dir': str(self.engine.shared), 'command': [sys.executable, str(script)]})
        command = [sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(self.engine.home)]
        env = dict(os.environ, PYTHONIOENCODING='cp936')
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        def call_stdio(*calls):
            messages = [{'jsonrpc': '2.0', 'id': 0, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}}]
            for index, (method, params) in enumerate(calls, 1):
                messages.append({'jsonrpc': '2.0', 'id': index, 'method': method, 'params': params})
            data = ''.join(json.dumps(message, ensure_ascii=False) + '\n' for message in messages).encode()
            result = subprocess.run([*command, '--stdio'], input=data, capture_output=True, timeout=25, env=env, creationflags=flags)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(result.stderr)
            return [json.loads(line)['result'] for line in result.stdout.decode('utf-8').splitlines()][1:]
        arguments = {'original_request': 'Unicode: 合成脚本😀', 'objective': '完整文字结果', 'request_id': 'same-create',
                     'session_id': 'text-pipe', 'text_only': True, 'plugins': ['writing-skill']}
        definitions, prepared, invalid = call_stdio(('tools/list', {}),
            ('tools/call', {'name': 'create_task', 'arguments': arguments}),
            ('tools/call', {'name': 'create_task', 'arguments': {**arguments, 'text_only': 'true'}}))
        schema = next(t for t in definitions['tools'] if t['name'] == 'create_task')['inputSchema']
        self.assertEqual(schema['properties']['text_only'], {'type': 'boolean', 'default': False})
        self.assertNotIn('text_only', schema['required'])
        self.assertTrue(invalid['isError'])
        self.assertFalse(prepared.get('isError', False))
        task = json.loads(prepared['content'][0]['text'])
        self.assertTrue(task['text_only'])
        duplicate = subprocess.run([*command, '--request-stdin'], input=json.dumps({'name': 'create_task', 'arguments': arguments}, ensure_ascii=False).encode(),
                                   capture_output=True, timeout=10, env=env, creationflags=flags)
        self.assertEqual(duplicate.returncode, 0, duplicate.stderr)
        self.assertEqual(json.loads(duplicate.stdout)['task_id'], task['task_id'])
        turn = {'task_id': task['task_id'], 'request_id': 'same-turn'}
        rejected, launched, repeated = call_stdio(
            ('tools/call', {'name': 'start_task', 'arguments': {**turn, 'mcp_tools': ['fixture/search']}}),
            ('tools/call', {'name': 'start_task', 'arguments': turn}),
            ('tools/call', {'name': 'start_task', 'arguments': turn}))
        self.assertTrue(rejected['isError'])
        self.assertIn('TEXT_ONLY_CONFLICT', rejected['content'][0]['text'])
        self.assertEqual(json.loads(launched['content'][0]['text'])['turn'], 1)
        self.assertEqual(json.loads(repeated['content'][0]['text'])['turn'], 1)
        for _ in range(100):
            if self.engine.status(task['task_id'])['state'] not in {'queued', 'running'}:
                break
            time.sleep(.05)
        final, = call_stdio(('tools/call', {'name': 'task_status', 'arguments': {'task_id': task['task_id']}}))
        result = json.loads(final['content'][0]['text'])
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual(result['response'], '合成文字😀')
        self.assertEqual(Path(result['response_path']).read_text(encoding='utf-8'), result['response'])
        self.assertEqual(result['artifacts'], [])
        self.assertEqual(result['turn'], 1)
        self.assertNotIn('quota', result)
        usage_log = script.with_suffix('.usage')
        self.assertFalse(usage_log.exists())
        read_quota, = call_stdio(('tools/call', {'name': 'quota', 'arguments': {'model': 'Gemini'}}))
        quota = json.loads(read_quota['content'][0]['text'])
        self.assertTrue(quota['available'])
        self.assertTrue(quota['low_quota'])
        self.assertEqual(quota['notice'], '')
        self.assertEqual(quota['buckets'][0]['remaining_percent'], 29)
        self.assertEqual(quota['buckets'][0]['reset_time'], 'synthetic-reset')
        self.assertEqual(quota['buckets'][0]['window'], 'weekly')
        self.assertEqual(usage_log.read_text(encoding='utf-8'), 'usage\n')

    def test_real_pipe_watchdog_handles_unread_large_input(self):
        script = self.base / 'hang.py'
        script.write_text('import time\ntime.sleep(30)\n')
        runner = Runner([sys.executable, str(script)])
        start = time.monotonic()
        with self.assertRaisesRegex(ValueError, 'TIMEOUT'):
            runner.run([], input_text='x' * 200000, timeout=1, idle=1)
        self.assertLess(time.monotonic() - start, 8)

    def test_real_runner_counts_partial_pipe_bytes_and_reassembles_utf8_lines(self):
        script = self.base / 'fragmented-cli.py'
        script.write_text('''import json,sys,time
if sys.argv[1]=='stdout':
 data='中文😀'.encode('utf-8')
 parts=[b'{"event":"step_update","text":"',data[:1],data[1:2],data[2:4],data[4:7],data[7:],b'"}']
 for part in parts:
  sys.stdout.buffer.write(part);sys.stdout.buffer.flush();time.sleep(.25)
 sys.stdout.buffer.write(b'\\n');sys.stdout.buffer.flush()
else:
 for _ in range(7):
  sys.stderr.buffer.write(b'progress\\r');sys.stderr.buffer.flush();time.sleep(.25)
 sys.stderr.buffer.write(b'x'*15000);sys.stderr.buffer.flush()
sys.stdout.buffer.write(json.dumps({'event':'result','result':{'status':'SUCCESS','response':'完成😀'}},ensure_ascii=False).encode('utf-8'))
sys.stdout.buffer.flush()
''', encoding='utf-8')
        runner = Runner([sys.executable, str(script)])
        for source in ('stdout', 'stderr'):
            with self.subTest(source=source):
                events = []
                wire = runner.run([source], timeout=6, idle=1, event=events.append)
                self.assertEqual(wire['exit_code'], 0)
                self.assertEqual(events[-1]['result']['response'], '完成😀')
                self.assertEqual(json.loads(wire['stdout'].splitlines()[-1]), events[-1])
                if source == 'stdout':
                    self.assertEqual(events[0], {'event': 'step_update', 'text': '中文😀'})
                else:
                    self.assertEqual(len(wire['stderr']), 12000)
                    self.assertTrue(wire['stderr'].startswith('progress\r' * 7))

    def test_real_runner_partial_bytes_do_not_extend_turn_deadline(self):
        script = self.base / 'continuous-pipe.py'
        script.write_text('''import sys,time
for _ in range(100):
 sys.stdout.buffer.write(b'x');sys.stdout.buffer.flush();time.sleep(.1)
''', encoding='utf-8')
        runner = Runner([sys.executable, str(script)])
        start = time.monotonic()
        with self.assertRaisesRegex(ValueError, '^TURN_TIMEOUT'):
            runner.run([], timeout=1.4, idle=.7)
        self.assertLess(time.monotonic() - start, 5)

    def test_real_runner_awaits_accepted_stream_result_through_silence_and_recovery(self):
        script = self.base / 'recovering-stream.py'
        script.write_text('''import json,sys,time
def emit(row):
 print(json.dumps(row),flush=True)
emit({'event':'init','conversation_id':'private-fixture-id'})
emit({'event':'step_update','step_update':{'step_type':'user_input',sys.argv[1]:'DONE'}})
time.sleep(1.4)
emit({'event':'step_update','step_update':{'step_type':'agent_response','state':'ERROR'}})
emit({'event':'step_update','step_update':{'step_type':'error_message','state':'DONE','text':'private diagnostic'}})
time.sleep(1.4)
emit({'event':'result','result':{'status':'SUCCESS','response':'private response'}})
''', encoding='utf-8')
        runner = Runner([sys.executable, str(script)])
        flags = ['--input-format', 'stream-json', '--output-format=stream-json']
        for state_key in ('state', 'status'):
            with self.subTest(state_key=state_key):
                events = []
                wire = runner.run([state_key, *flags], timeout=6, idle=1, event=events.append, await_result=True)
                self.assertEqual(wire['exit_code'], 0)
                self.assertEqual(events[-1]['result']['status'], 'SUCCESS')
                diagnostics = wire['transport_diagnostics']
                self.assertEqual(diagnostics['init_events'], 1)
                self.assertEqual(diagnostics['user_input_done_events'], 1)
                self.assertEqual(diagnostics['agent_response_error_events'], 1)
                self.assertEqual(diagnostics['error_message_done_events'], 1)
                self.assertEqual(diagnostics['result_events'], 1)
                self.assertEqual(diagnostics['stdout_bytes'], len(wire['stdout'].encode('utf-8')))
                self.assertEqual(diagnostics['stdout_lines'], 5)
                self.assertGreater(diagnostics['result_seconds'] - diagnostics['accepted_seconds'], 2)
                self.assertTrue(all(type(value) in (int, float) for value in diagnostics.values()))

    def test_real_runner_await_result_preserves_startup_exit_and_absolute_watchdogs(self):
        script = self.base / 'stalled-stream.py'
        script.write_text('''import json,sys,time
def emit(row):
 print(json.dumps(row),flush=True)
mode=sys.argv[1]
emit({'event':'init'})
if mode!='init':
 emit({'event':'step_update','step_update':{'step_type':'user_input','state':'ACTIVE' if mode=='not-accepted' else 'DONE'}})
if mode=='result':
 emit({'event':'result','result':{'status':'SUCCESS'}})
time.sleep(10)
''', encoding='utf-8')
        runner = Runner([sys.executable, str(script)])
        flags = ['--input-format', 'stream-json', '--output-format', 'stream-json']
        cases = [('init', True, flags, 'IDLE_TIMEOUT'),
                 ('not-accepted', True, flags, 'IDLE_TIMEOUT'),
                 ('accepted', False, flags, 'IDLE_TIMEOUT'),
                 ('accepted', True, [], 'IDLE_TIMEOUT'),
                 ('accepted', True, [*flags, '--output-format', 'json'], 'IDLE_TIMEOUT'),
                 ('result', True, flags, 'IDLE_TIMEOUT'),
                 ('accepted', True, flags, 'TURN_TIMEOUT')]
        for mode, await_result, args, expected in cases:
            with self.subTest(mode=mode, await_result=await_result, args=args):
                with self.assertRaisesRegex(ValueError, '^' + expected) as failure:
                    runner.run([mode, *args], timeout=2.5, idle=1, event=lambda row: None, await_result=await_result)
                diagnostics = failure.exception.transport_diagnostics
                self.assertEqual(diagnostics['init_events'], 1)
                self.assertEqual(diagnostics['user_input_done_events'], int(mode not in ('init', 'not-accepted')))
                self.assertEqual(diagnostics['result_events'], int(mode == 'result'))
                self.assertGreater(diagnostics['stdout_bytes'], 0)
                self.assertTrue(all(type(value) in (int, float) for value in diagnostics.values()))

    def test_real_runner_official_quota_shape_and_filtered_environment(self):
        script = self.base / 'cli.py'
        script.write_text('import json,os\nprint(json.dumps({"command":{"data":{"groups":[{"name":"Gemini","buckets":[{"remaining_fraction":0.29}]}]}},"env_leaked": "OPENAI_API_KEY" in os.environ}))\n')
        runner = Runner([sys.executable, str(script)])
        with fixture_env({'OPENAI_API_KEY': 'synthetic-never-forward'}):
            raw = runner.data([])
        self.assertFalse(raw['env_leaked'])
        self.assertEqual(runner.quota()['buckets'][0]['remaining_percent'], 29)

    def test_real_async_worker_uses_configured_cli_and_readback(self):
        script = self.base / 'fake official cli.py'
        script.write_text('''import json,sys
from pathlib import Path
args=sys.argv[1:]
if args[:2]==['login','--status']:
 print('Signed in');raise SystemExit(0)
if args[:1]==['usage']:
 print(json.dumps({'command':{'data':{'groups':[{'name':'Gemini','buckets':[{'remaining_fraction':.8}]}]}}}));raise SystemExit(0)
message=json.loads(sys.stdin.read())['message']['content']
turn=Path(args[args.index('--settings')+1]).stem.rsplit('-',1)[1]
output=Path.cwd()/'output'/('turn-'+turn)/'result.txt';output.write_text('Actual subprocess output',encoding='utf-8')
print(json.dumps({'event':'init','conversation_id':'12345678-1234-1234-1234-123456789012'}),flush=True)
print(json.dumps({'event':'result','result':{'status':'SUCCESS','response':'Completed async fixture','conversation_id':'12345678-1234-1234-1234-123456789012'}}),flush=True)
''', encoding='utf-8')
        atomic(self.engine.home / 'config.json', {'shared_dir': str(self.engine.shared), 'command': [sys.executable, str(script)]})
        engine = Engine(self.engine.home)
        task = self.create()
        engine.launch(task['task_id'], 'async-real')
        for _ in range(100):
            value = engine.status(task['task_id'])
            if value['state'] not in {'queued', 'running'}:
                break
            time.sleep(.05)
        self.assertEqual(value['state'], 'completed', value)
        self.assertEqual(Path(value['artifacts'][0]['path']).read_text(), 'Actual subprocess output')
        self.assertEqual(engine.launch(task['task_id'], 'async-real')['turn'], 1)

    def test_real_timeout_cleans_the_owned_descendant(self):
        pidfile = self.base / 'child.pid'
        script = self.base / 'tree.py'
        script.write_text('import subprocess,sys,time\nfrom pathlib import Path\np=subprocess.Popen([sys.executable,"-c","import time;time.sleep(30)"])\nPath(sys.argv[1]).write_text(str(p.pid))\ntime.sleep(30)\n')
        with self.assertRaisesRegex(ValueError, 'TIMEOUT'):
            Runner([sys.executable, str(script)]).run([str(pidfile)], timeout=1, idle=1)
        pid = int(pidfile.read_text())
        for _ in range(20):
            if process_alive(pid) is not True:
                break
            time.sleep(.05)
        self.assertIsNot(process_alive(pid), True, 'The owned child must not survive the bounded CLI call')

    def test_real_running_call_can_be_cancelled_without_another_turn(self):
        script = self.base / 'cancel.py'
        script.write_text('import time\ntime.sleep(30)\n')
        cancelled = threading.Event()
        timer = threading.Timer(.25, cancelled.set)
        timer.start()
        try:
            start = time.monotonic()
            with self.assertRaisesRegex(ValueError, 'CANCELLED'):
                Runner([sys.executable, str(script)]).run([], timeout=10, cancelled=cancelled.is_set)
            self.assertLess(time.monotonic() - start, 5)
        finally:
            timer.cancel()

    @unittest.skipUnless(os.name == 'nt', 'Windows native Tk startup smoke')
    def test_visual_login_window_builds_without_login_or_real_config(self):
        from bridge.ui import window
        sys.path.insert(0, str(ROOT / 'plugins/windows-cowork'))
        from cowork.tk_host import BackgroundTk
        window(self.base / 'ui-state', self.base / 'ui-shared', smoke=True, root_factory=BackgroundTk)
        self.assertTrue((self.base / 'ui-state/config.json').is_file())
        self.assertEqual(list((self.base / 'ui-shared').iterdir()), [self.base / 'ui-shared/.gitignore'])


if __name__ == '__main__':
    unittest.main()
