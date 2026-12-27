"""Consume one direct device instruction from the host's current local chat."""
import hashlib
import json
import re
import time

from .activity import ActivityError, ActivityReader, _ordinary_path
from .approval import ApprovalError

MAX_AGE = 30 * 60
COMMAND = re.compile(r'(?:授权|允许|请)?(重新连接|连接|只读查看)[ \t]*([^\r\n]+?)[。！!]?')


class ChatReader(ActivityReader):
    candidate = None

    def _message(self, record):
        stamp = super()._message(record)
        payload = record['payload']
        if (record.get('type') != 'event_msg' or payload.get('type') != 'item_completed'
                or payload.get('thread_id') != self.thread_id or payload['item']['type'] != 'UserMessage'):
            return stamp
        # A newer user turn invalidates the previous instruction, even if malformed.
        self.candidate = None
        item = payload['item']
        ids = [self.thread_id, payload.get('turn_id'), item.get('id')]
        parts = item.get('content')
        if (stamp is None or not all(isinstance(v, str) and v.strip() for v in ids)
                or not isinstance(parts, list) or len(parts) != 1 or not isinstance(parts[0], dict)):
            return stamp
        part = parts[0]
        if (set(part) - {'type', 'text', 'text_elements'} or part.get('type') != 'text'
                or part.get('text_elements', []) != [] or not isinstance(part.get('text'), str)):
            return stamp
        match = COMMAND.fullmatch(part['text'].strip())
        if match:
            mode = 'watch' if match[1] == '只读查看' else 'ssh'
            key = hashlib.sha256(json.dumps(ids).encode()).hexdigest()
            self.candidate = (stamp, mode, match[2], key)
        return stamp

    def consume(self, target, mode, devices):
        self.poll()
        event = self.candidate
        if not event or event[1] != mode or self._offset != self._previous_size:
            return False
        stamp, _, selection, key = event
        matches = [d for d in devices if selection in (d.get('target'), d.get('name'))]
        if len(matches) != 1 or matches[0].get('target') != target:
            return False
        if not 0 <= time.time() - stamp < MAX_AGE:
            raise ApprovalError('CHAT_APPROVAL_EXPIRED', 'Send a fresh connection instruction.')
        # The host home is independent of --home and request_id. Store no text
        # or credential. Exclusive creation arbitrates concurrent MCP/CLI calls.
        directory = self.home / 'lhomedesk-consumed'
        directory.mkdir(exist_ok=True)
        _ordinary_path(directory, directory=True)
        try:
            with (directory / key).open('xb'):
                pass
        except FileExistsError:
            raise ApprovalError('CHAT_APPROVAL_USED', 'This instruction was already used.') from None
        self.poll()
        return (self.candidate == event and self._offset == self._previous_size
                and 0 <= time.time() - stamp < MAX_AGE)


def verify_instruction(prompt, devices):
    try:
        mode, = prompt['capabilities']
        reader = ChatReader(None, prompt['thread_id'])
        if reader.consume(prompt['target_id'], mode, devices):
            return True
    except (OSError, ActivityError):
        raise ApprovalError('NO_ACTIVITY_SOURCE', 'Cannot verify current chat instruction.') from None
    raise ApprovalError('CHAT_APPROVAL_REQUIRED', 'Send a device-specific connection instruction in this chat.')
