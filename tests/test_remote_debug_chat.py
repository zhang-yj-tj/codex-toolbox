"""Synthetic rollout tests. No real chat, remote device or authentication."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_remote_debug_approval import Clock, Rollout, ApprovalError
from remotedebug.chat_approval import ChatReader, IDLE_SECONDS, verify_instruction


class ChatApprovalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.clock = Clock()
        self.rollout = Rollout(self.home, 'one', self.clock)
        self.rows = [{'name': '测试机001', 'target': '123456789'}]
        self.seq = 0
        self.prompt = dict(thread_id='one', local_identity='controller', activation_identity='service',
                           target_id='123456789', capabilities=['ssh'])
        sealing = patch('remotedebug.chat_approval.seal', side_effect=lambda b, label, decrypt=False: b[::-1])
        sealing.start()
        self.addCleanup(sealing.stop)
        clock = patch('remotedebug.chat_approval.time.time', lambda: self.clock.wall)
        clock.start()
        self.addCleanup(clock.stop)

    def write(self, text='授权连接测试机001\n', *, thread='one', role='UserMessage', **extra):
        self.seq += 1
        item = dict(type=role, id=str(self.seq), client_id='client',
                    content=[dict(type='text', text=text, text_elements=[])])
        item.update(extra)
        self.rollout.append('event_msg', dict(type='item_completed', thread_id=thread, item=item,
                            completed_at_ms=int(self.clock.wall*1000), turn_id='turn'))

    def acquire(self, **kw):
        return ChatReader(self.home, 'one').acquire(dict(self.prompt, **kw), self.rows)

    def consume(self, mode='ssh', target='123456789'):
        try:
            lease = self.acquire(capabilities=[mode], target_id=target)
        except ApprovalError as exc:
            if exc.code == 'CHAT_APPROVAL_REQUIRED':
                return False
            raise
        lease.close()
        return True

    def test_resume_scope_and_revocation(self):
        self.write()
        self.assertFalse(self.consume('watch'))
        self.assertFalse(self.consume(target='999999999'))
        self.assertTrue(self.consume())
        self.write('继续检查旧问题')
        self.assertTrue(self.consume())
        for kw in (dict(local_identity='other'),dict(activation_identity='other')):
            with self.assertRaises(ApprovalError) as e:
                self.acquire(**kw)
            self.assertEqual(e.exception.code, 'CHAT_SCOPE_CHANGED')
        self.rows[0]['target'] = '999999999'
        with self.assertRaises(ApprovalError) as e:
            self.acquire(target_id='999999999')
        self.assertEqual(e.exception.code, 'CHAT_SCOPE_CHANGED')
        self.rows[0]['target'] = '123456789'
        self.write('撤销远控授权')
        self.assertFalse(self.consume())

    def test_deadline_survives_restart_and_new_activity_cannot_revive_after_gap(self):
        self.write()
        self.assertTrue(self.consume())
        self.clock.advance(IDLE_SECONDS-1)
        self.assertTrue(self.consume())
        self.write(role='AgentMessage', phase='commentary')
        self.clock.advance(IDLE_SECONDS-1)
        self.assertTrue(self.consume())
        self.clock.advance(1)
        self.write('继续')
        self.assertFalse(self.consume())
        self.write()
        self.assertTrue(self.consume())

    def test_unbound_old_marker_cannot_restore_without_evidence(self):
        self.write()
        self.assertTrue(self.consume())
        marker, = [p for p in (self.home/'lhomedesk-consumed').iterdir() if not p.suffix]
        marker.write_bytes(b'')
        with patch('remotedebug.chat_approval._legacy_ssh',return_value=False), self.assertRaises(ApprovalError) as e:
            self.acquire()
        self.assertEqual(e.exception.code,'CHAT_SCOPE_UNVERIFIED')
        with patch('remotedebug.chat_approval._legacy_ssh',return_value=True):
            self.assertTrue(self.consume())
        self.assertTrue(marker.stat().st_size > 0)

    def test_later_user_message_supersedes_and_tools_cannot_grant(self):
        self.write()
        self.write('先不要连接')
        self.write(role='AgentMessage', phase='commentary')
        self.write(thread='other')
        self.rollout.append('response_item', {'role': 'user', 'content': '授权连接测试机001'})
        self.assertFalse(self.consume())

    def test_no_approval_from_quotes_conditions_prefixes_or_attachments(self):
        for text in ('重新连接', '“授权连接测试机001”', '请解释授权连接测试机001', '授权连接测试机001吗？',
                     '授权连接测试机001\n等我确认', '授权连接测试机0012', '授权连接测试机001，先不要操作'):
            self.write(text)
            self.assertFalse(self.consume(), text)
        for fields in ({'client_id': None}, {'id': ''}, {'content': []},
                       {'content': [{'type':'text','text':'授权连接测试机001','text_elements':[{}]}]}):
            self.write(**fields)
            self.assertFalse(self.consume())

    def test_ambiguous_name_and_explicit_watch(self):
        self.rows.append({'name': '测试机001', 'target': '987654321'})
        self.write()
        self.assertFalse(self.consume())
        self.write('授权只读查看 123456789。')
        self.assertFalse(self.consume())
        self.assertTrue(self.consume('watch'))

    def test_expiry_and_clock_rollback(self):
        self.write()
        for delta in (-1, IDLE_SECONDS + 1):
            self.clock.advance(delta)
            with self.assertRaises(ApprovalError) as e:
                self.consume()
            self.assertEqual(e.exception.code, 'CHAT_APPROVAL_EXPIRED')

    def test_concurrent_consumption(self):
        self.write()
        def attempt(_):
            try:
                lease = self.acquire()
                self.addCleanup(lease.close)
                return True
            except ApprovalError as exc:
                self.assertEqual(exc.code, 'CHAT_APPROVAL_BUSY')
                return False
        with ThreadPoolExecutor(2) as executor:
            self.assertEqual(sum(executor.map(attempt, range(2))), 1)

    def test_host_verifier_rejects_partial_record_and_accepts_new_message(self):
        prompt = self.prompt
        self.write()
        with patch('remotedebug.activity._host_home', return_value=self.home):
            with self.rollout.path.open('ab') as stream:
                stream.write(b'{"type":"event_msg",')
            with self.assertRaises(ApprovalError) as e:
                verify_instruction(prompt, self.rows)
            self.assertEqual(e.exception.code, 'CHAT_APPROVAL_REQUIRED')
            with self.rollout.path.open('ab') as stream:
                stream.write(b'"payload":{"type":"task_started"}}\n')
            self.write('允许连接 测试机001')
            verify_instruction(prompt, self.rows).close()
