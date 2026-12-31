"""Verify consent against the current conversation and reconnect within its activity window."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from typing import NamedTuple

from .activity import ActivityError, ActivityReader, _ordinary_path, message_forms, revoked
from .approval import ApprovalError, ChatLease, IDLE_SECONDS
from .state import StateError, default_home, plain_path, seal

LEGACY_COMMAND = re.compile(r'(?:授权|允许|请)?(重新连接|连接|只读查看)[ \t]*([^\r\n]+?)[。！!]?')
COMMAND = re.compile(
    r'(?:(?:我)?(?:授权|允许|同意)你?|请你?|你?可以)?[ \t]*(?:帮我[ \t]*)?'
    r'((?:(?:(?:通过|使用)[ \t]*)?(?i:SSH)[ \t]*)?(?:重新)?连接|只读查看)[ \t]*(\S[^\r\n]*)'
)
QUESTION = re.compile(r'允许我(通过[ \t]*(?i:SSH)[ \t]*连接|只读查看)[ \t]*「([^「」\r\n]+)」吗[？?]')
DEVICE_QUESTION = re.compile(
    r'(?:你|您)指的是[ \t]*(?:「(?P<quoted>[^「」\r\n]+)」|'
    r'(?P<bold>\*\*|)(?P<plain>[A-Za-z0-9][A-Za-z0-9_-]*)(?P=bold))[ \t]*吗[？?]'
)
SKILL_LINK = (
    r'\[远程调试技能\]\([A-Za-z]:/Users/(?!\.{1,2}/)[\w .-]+/\.codex/plugins/cache/'
    r'codex-toolbox/lhomedesk-debug/[0-9]+\.[0-9]+\.[0-9]+/skills/debug-remote-device/SKILL\.md\)'
)
DEVICE_CANDIDATE_QUESTION = re.compile(
    r'设备列表里与“(?P<query>[^“”\r\n]+)”相近的是 \*\*(?P<name>[^*\[\]\r\n]+)\*\*'
    r'（编号 (?P<device_id>[0-9]{9})）。\r?\n\r?\n你指的是这台吗？'
    r'(?:' + SKILL_LINK +
    r'要求名称不完全匹配时先确认设备，确认后再核验连接方式。)?'
)
DIRECTORY_SSH_QUESTION = re.compile(
    r'实时设备目录中，与“(?P<query>[A-Za-z0-9_-]+)”相近的设备是 \*\*(?P<name>[A-Za-z0-9_-]+)\*\*'
    r'，编号 \*\*(?P<device_id>[0-9]{9})\*\*。\r?\n\r?\n你指的是这台吗？'
    r'确认后我会通过 SSH 测试连接并在结束时断开。'
    r'(?:\r?\n\r?\n(?:' + SKILL_LINK + r')?要求名称不完全匹配时先确认设备。'
    r'目前只读取了设备目录，尚未连接。)?'
)
SELECT_AND_AUTHORIZE_SSH = re.compile(
    r'(?:(?:对的?|是的|没错)(?:[，,][ \t]*就是这台)?|就是这台)[，,][ \t]*'
    r'(?:我)?(?:允许|同意|授权)你[ \t]*'
    r'(?:(?:通过|使用)[ \t]*(?i:SSH)[ \t]*)?连接(?:这台(?:电脑|设备)?)?(?:并测试)?[。！!]?'
)
CONSENT = {'允许', '同意', '可以', '授权', '可以的', '没问题', '好的', '行', '同意了'}
NATURAL_ACTION = re.compile(
    r'(?:(?:我)?(?:授权|允许|同意|可以|没问题|好的)[ \t]*[,，][ \t]*(?:请你?|你|帮我)?|'
    r'(?:我希望|麻烦)?(?:请你?|你|帮我|(?:我)?(?:允许|同意|授权)你?|可以))'
    r'(?:[ \t]|帮我|再|先|直接|去|为我|可以|(?P<ssh>(?:(?:通过|使用|用)[ \t]*)?(?i:SSH)))*'
    r'(?:重新)?(?P<action>连接|连上|接入|登录|登陆|远程查看|只读查看|只读观看|连(?!接|上))'
)
NATURAL_DENY = re.compile(r'(?:不要|不许|不准|不能|不可以|不可|不需要|不必|不再|禁止|拒绝|暂不|暂时不|先不连|先不操作|先别|别(?:再)?(?:连|操作|开始)|无需|无须|不用|撤销|取消|等我|待我|稍后|以后|先问|先确认|确认后|先请示|先征求|经我同意|获得授权|尚未|没说|假如|如果|假设|例如|比如|解释|示例|演示|模拟|怎么|如何|能否|是否|[?？“”‘’"\r\n])')
# A reply without a device can only answer the immediately preceding scoped question.
REPLY = re.compile(
    r'(?:行啊|好啊|好呀|行吧|可以啊|可以呀|行的|准了|没问题|你来吧|交给你了|'
    r'(?:(?:可以|好的|行|没问题)[，,]?[ \t]*)?(?:就这台[，,]?[ \t]*)?'
    r'(?:你)?(?:直接)?(?P<action>连吧|连上吧|连上看看|连接吧|只读看吧|只读查看吧|操作吧|开始吧|用吧|用就行)|'
    r'(?:允许|授权|可以|同意|好的|行)[，,][ \t]*继续(?:排查|检查|诊断|处理|修复)(?:问题|吧)?)'
    r'[。！!]?'
)
# A clarification can retain a pending instruction, never create one or search past another turn.
CONTINUE_CONSENT = re.compile(
    r'(?:(?:刚才|刚刚|之前|上面|前面|原来)的授权(?:仍然|依然|继续|还|照常)?(?:有效|算数|生效)'
    r'(?:[，,][ \t]*继续(?:排查|检查|处理|修复)吧?)?|'
    r'(?:继续沿用|沿用|继续使用)(?:刚才|刚刚|之前|上面|原来)的授权(?:就行|即可|吧)?)[。！!]?'
)
REPAIR_PLUGIN = re.compile(
    r'(?:你)?(?:看看|检查|排查)(?:授权核验)?失败原因[，,][ \t]*'
    r'(?:并)?修复插件(?:到不会再出现类似问题)?[。！!]?'
)
RETRY_APPROVAL = re.compile(
    r'(?:授权核验失败(?:后)?(?:请)?重试(?:[，,][ \t]*不必停止)?|'
    r'(?:修复|恢复)授权核验后(?:请)?重试原连接)[。！!]?'
)
RELEASE_AND_DEBUG = re.compile(r'你(?:自己|自行)更新[、，, \t]*发布(?:与|并|、)调试[。！!]?')
SHORT_DEVICE = r'[A-Za-z][A-Za-z0-9_-]{2,63}'
PLUGIN_VERSION = r'[vV]?[0-9]{1,4}(?:\.[0-9]{1,4}){2}'
PLUGIN_UPDATE_ACTION = (
    rf'(?:(?:更新|升级)(?:插件)?(?:[ \t]*(?:至|到)[ \t]*{PLUGIN_VERSION})?|登记(?:插件)?)'
)
VERIFIED_ISSUE_CLOSE = (
    r'(?:待)?(?:确认(?:正常|(?:问题|故障)(?:已)?(?:修复|解决))|(?:验证|测试|复测)(?:通过|正常))'
    r'(?:之后|后)[，,]?[ \t]*(?:请|再)?关闭[ \t]*(?:(?:该|这个)[ \t]*)?'
    r'(?i:issue)(?:[ \t]*#[1-9][0-9]{0,9})?'
)
CONTINUE_SHORT_DEVICE = re.compile(
    r'(?:(?:请)?你?(?:自己|自行)?(?:先)?(?:完成)?[ \t]*(?:插件[ \t]*)?'
    rf'(?:(?:版本[ \t]*)?{PLUGIN_VERSION}[ \t]*(?:(?:版本|版)[ \t]*)?(?:的[ \t]*)?)?'
    rf'{PLUGIN_UPDATE_ACTION}(?:[ \t]*(?:并|和|与|及|、)[ \t]*{PLUGIN_UPDATE_ACTION})?'
    r'[ \t]*(?:后[，,]?|[，,；;])[ \t]*)?'
    r'(?:(?:然后|接着|再)[ \t]*)?'
    r'(?:请你?)?(?:继续|重新)(?:(?:通过|使用)[ \t]*(?i:SSH)[ \t]*)?连接[ \t]*'
    rf'(?P<short_name>{SHORT_DEVICE})'
    r'(?:[ \t]*(?:测试|检查|调试|验证)(?:一下)?)?'
    rf'(?:[，,][ \t]*{VERIFIED_ISSUE_CLOSE})?[。！!.]?'
)
SELECTED_UPLOAD_FILE = (
    r'(?:(?:这(?:一)?个|该|此|前述|指定的|选定的|(?:先前|此前|刚才)(?:选定|确认|列出)的)[ \t]*)?'
    r'(?:合成|样例|示例)?(?:测试|日志)?文件'
)
SSH_UPLOAD = re.compile(
    r'(?:(?:我)?(?:允许|同意|授权)你|请你?|麻烦你)[ \t]*(?:通过|使用|用)[ \t]*(?i:SSH)[ \t]*'
    rf'(?:(?:把|将)[ \t]*{SELECTED_UPLOAD_FILE}[ \t]*上传|上传[ \t]*{SELECTED_UPLOAD_FILE})'
    rf'[ \t]*(?:到|至)[ \t]*(?P<short_name>{SHORT_DEVICE})'
    rf'(?:[，,][ \t]*(?:继续(?:验证|测试|检查)(?:(?:并(?:在)?|[，,][ \t]*){VERIFIED_ISSUE_CLOSE})?'
    rf'|{VERIFIED_ISSUE_CLOSE}))?[。！!.]?'
)
CONSENT_STYLE = re.compile(
    r'(?:授权|许可)(?:表达|措辞|的说法|方式)?(?:可以|能|用|可以用|说得)?'
    r'(?:很|比较|稍微)?(?:模糊|宽松|随意|口语化|口语|自然|随便)(?:一点|点)?(?:就好|就行|即可)?'
)
CONSENT_MEANING = re.compile(
    r'(?:只要)?(?:能|你能)?(?:确认|看出|知道|理解|听懂|明白)?'
    r'(?:大致|大概|我的|授权的?)?(?:意思|意图|含义)'
    r'(?:清楚|明确|说清楚|是(?:允许|同意|授权)你(?:使用|连接|操作))'
    r'(?:就可以|就行|即可|就好)'
)
NAMED_SSH = re.compile(
    r'就是[ \t]*「(?P<device>[^「」，,。！？?!\r\n]+)」[ \t]*[,，][ \t]*'
    r'你[ \t]*通过[ \t]*(?i:SSH)[ \t]*连接这台(?:电脑|设备)'
    r'(?:[,，][ \t]*(?:继续)?(?:排查|检查|诊断|核对|修复)(?P<task>[^,，。！!「」\r\n]*))?[。！!]?'
)
# The device and SSH grant must be explicit and unquoted, independent of the task description.
CONFIRMED_NAMED_SSH = re.compile(
    r'(?:对的?|是的|没错)[，,][ \t]*就是[ \t]*'
    r'(?:「(?P<quoted>[\w .-]+)」|(?P<plain>[\w .-]+?))[ \t]*[，,][ \t]*'
    r'(?:我)?(?:允许|同意|授权)你[ \t]*(?:通过|使用)[ \t]*(?i:SSH)[ \t]*连接'
    r'(?:[，,][ \t]*(?:继续)?(?:排查|检查|诊断|核对|修复|分析|查看|验证|测试|处理|调试|读取)'
    r'(?P<task>[^。！？?!;；\r\n]{1,200}))?[。！!]?'
)
TASK_LABEL = re.compile(r'“[\w .-]{1,40}”|‘[\w .-]{1,40}’')
TASK_SCOPE_CHANGE = re.compile(
    r'连接(?!(?:失败|故障|问题|中断|异常|超时|错误))|连上|接入|登录|登陆|授权|同意|允许|要是|别|暂缓|暂停|停止|确认|'
    r'引用|转述|原话|等到|等我|再连|然后连|接着连|同时连|并连|另连|'
    r'另一台|其他设备|其他主机|换成|换到|前提|条件|除非|仅当|之后才|再说|先不|作废|并非|这句话|'
    r'(?i:ssh|rdp|vnc)|[「」<>]'
)
NATURAL_WATCH = re.compile(r'(?:只读|观看|远程查看)')
DEVICE_LABEL = re.compile(r'(?:笔记本(?:电脑)?|台式(?:机|电脑)|主机|电脑|设备)[ \t]+')
AFTER_DEVICE = re.compile(
    r'(?:[。！!]*$|(?:吧|就行|就好)[。！!]*$|(?:[,，][ \t]*)?'
    r'(?:(?:然后|接着|继续|进行|帮我|为我)[ \t]*)*'
    r'(?:检查|查看|看看|排查|调试|诊断|读取|修复|核对|验证|处理|测试|解决|分析|只读查看|只读观看))'
)
MORE_CONNECTIONS = re.compile(r'(?:然后|同时|接着|并且?|再)[ \t]*(?:(?:通过|使用)[ \t]*(?i:SSH)[ \t]*)?'
                              r'(?:重新)?(?:连接|连上|接入|登录|登陆|远程查看|只读查看|只读观看)')
LABEL = 'chat-scope-v1'


class Instruction(NamedTuple):
    mode: str | None
    names: set[str]
    legacy_name: str | None = None
    natural: tuple[str, str] | None = None
    device_id: str | None = None
    short_name: str | None = None
    short_name_required: bool = False


class DeviceIdentity(NamedTuple):
    name: str
    device_id: str
    short_name: str


def _confirmed_ssh_identity(instruction):
    if instruction.mode == 'ssh' and instruction.device_id and instruction.short_name:
        name, = instruction.names
        return DeviceIdentity(name, instruction.device_id, instruction.short_name)


def _has_short_name(name, short_name):
    if not isinstance(name, str):
        return False
    prefix = name[:len(short_name)]
    return prefix.isascii() and prefix.lower() == short_name


def _unique_short_name_matches(instruction, devices):
    matches = [device for device in devices if _has_short_name(device.get('name'), instruction.short_name)]
    return (len(matches) == 1 and matches[0].get('target') == instruction.device_id
            and matches[0].get('name') in instruction.names)


def _device_names(value):
    names = message_forms(value)
    for name in tuple(names):
        if name.startswith('「') and name.endswith('」'):
            names.add(name[1:-1])
    return names - {''}


def _mentions_device(phrase, value):
    # Do not accept part of a longer hostname or device identifier.
    return re.search(r'(?<![A-Za-z0-9_-])' + re.escape(value) + r'(?![A-Za-z0-9_-])', phrase) is not None


def _names_direct_device(phrase, value, mode):
    label = DEVICE_LABEL.match(phrase)
    candidates = (phrase, phrase[label.end():]) if label else (phrase,)
    for candidate in candidates:
        for name in (value, '「' + value + '」', '**' + value + '**'):
            if candidate.startswith(name):
                rest = candidate[len(name):].lstrip(' \t')
                if (AFTER_DEVICE.match(rest) and not MORE_CONNECTIONS.search(rest)
                        and not re.search(r'另一台|其他设备|再连|等到|引用|转述|原话|暂缓|暂停|停止|确认|要是|别|先别', rest)
                        and (mode == 'watch' or not NATURAL_WATCH.search(rest))):
                    return True
    return False


def _continues_consent(text):
    text = text.strip()
    text = re.sub(r'^(?:我说了|我已经说过了|我再说一遍|再说明一下|补充一下|我的意思是)[，,][ \t]*', '', text)
    if CONTINUE_CONSENT.fullmatch(text):
        return True
    clauses = re.split(r'[,，。][ \t]*', text.rstrip('。！!'))
    if len(clauses) != 2:
        return False
    first, second = clauses
    return ((CONSENT_STYLE.fullmatch(first) and CONSENT_MEANING.fullmatch(second))
            or (CONSENT_MEANING.fullmatch(first) and CONSENT_STYLE.fullmatch(second)))


def _instruction(text, question):
    natural = text.strip()
    forms = message_forms(text)
    if forms & CONSENT:
        return question if question and question.mode else None
    if explicit := CONFIRMED_NAMED_SSH.fullmatch(natural):
        name = explicit['quoted'] or explicit['plain']
        if question and (question.mode not in (None, 'ssh') or name not in question.names):
            return
        # Inspect the label contents too. A feasibility check can concern work after the grant.
        task = TASK_LABEL.sub(lambda label: label[0][1:-1], explicit['task'] or '')
        task = re.sub(r'(?<=看看)能否(?=恢复|修复|找回|重启|更新|启动|清理|解决|还原|读取)', '', task)
        if (NATURAL_DENY.search(name) or NATURAL_DENY.search(task)
                or NATURAL_WATCH.search(task) or TASK_SCOPE_CHANGE.search(task)):
            return
        return Instruction('ssh', {name}, natural=(natural, ''), device_id=question.device_id if question else None)
    if NATURAL_DENY.search(natural):
        return
    if question and question.mode in (None, 'ssh') and SELECT_AND_AUTHORIZE_SSH.fullmatch(natural):
        return question._replace(mode='ssh')
    reply = REPLY.fullmatch(natural)
    if question and question.mode and reply:
        action = reply['action']
        if action and action not in ('开始吧', '用吧', '用就行'):
            requested = 'watch' if '只读' in action else 'ssh'
            if requested != question.mode:
                return
        return question
    named = NAMED_SSH.fullmatch(natural)
    if named:
        task = named['task'] or ''
        if NATURAL_WATCH.search(task) or re.search(
                r'连接|连上|接入|登录|登陆|授权|同意|要是|别|暂缓|暂停|停止|确认|引用|转述|原话|等到|等我|再连|另一台|其他设备', task):
            return
        return Instruction('ssh', {named['device']}, natural=(natural, ''))
    mode, device_clause = None, None
    names = set()
    for form in forms:
        match = COMMAND.fullmatch(form)
        if not match:
            continue
        mode = 'watch' if match[1] == '只读查看' else 'ssh'
        names.update(_device_names(match[2]))
    # Keep the message and its direct object for resolution against the live directory.
    action = NATURAL_ACTION.match(natural)
    if action:
        mode = 'watch' if NATURAL_WATCH.search(action['action']) else 'ssh'
        if mode == 'watch' and action['ssh']:
            return
        device_clause = (natural, natural[action.end():].lstrip(' \t'))
    if mode:
        # Only an exact pre-upgrade instruction can rehabilitate an unbound 0.1.7 marker.
        legacy = LEGACY_COMMAND.fullmatch(natural)
        return Instruction(mode, names, legacy[2] if legacy else None, device_clause)


def _legacy_ssh(marker, target, stamp):
    """0.1.7 had no binding in the marker. Require independent, contemporaneous host evidence."""
    if os.name != 'nt':
        return False
    info = marker.stat()
    issued = info.st_ctime
    if info.st_size or not stamp <= issued <= stamp + 1800 or not 0 <= time.time() - issued < IDLE_SECONDS:
        return False
    cfg = plain_path(default_home() / 'private-config.dpapi')
    pins = plain_path(Path(os.environ['APPDATA']) / 'LHomeDesk/ssh-host-keys')
    pin = plain_path(pins / (target + '.pub'))
    if not pin.is_file() or cfg.stat().st_mtime > issued:
        return False
    recent = [p for p in pins.glob('*.pub') if 0 <= p.stat().st_ctime - issued < 10]
    stat = pin.stat()
    if recent != [pin] or not 0 <= stat.st_mtime - stat.st_ctime < 1 or not stat.st_size:
        return False
    ps = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    script = """
$ErrorActionPreference='Stop'
$c=@(Get-NetTCPConnection -LocalPort 19192 -State Listen)
if($c.Count -ne 1){exit 1}
$p=Get-Process -Id $c[0].OwningProcess
if($p.Name -ne 'LHomeDesk' -or $p.SessionId -ne (Get-Process -Id $PID).SessionId){exit 2}
[DateTimeOffset]::new($c[0].CreationTime).ToUnixTimeMilliseconds()
"""
    result = subprocess.run([str(ps), '-NoProfile', '-NonInteractive', '-Command', script],
                            capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW,
                            env=dict(os.environ, PSModulePath=str(ps.parent / 'Modules')))
    return result.returncode == 0 and result.stdout.strip().isdigit() and int(result.stdout) <= issued * 1000


def _lock(path):
    handle = plain_path(path).open('a+b')
    try:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle
    except OSError:
        handle.close()
        raise ApprovalError('CHAT_APPROVAL_BUSY', 'This chat already owns a live connection.') from None


class ChatReader(ActivityReader):
    def __init__(self, home, thread_id):
        super().__init__(home, thread_id)
        self.instructions = {}
        self.latest = self.last = None
        self.latest_uses_short_name = False
        self.question = None
        self.retry_candidate = self.retry_confirmed = None
        self.expired_identity = None

    def _message(self, record):
        stamp = super()._message(record)
        payload = record['payload']
        if stamp is not None:
            if self.last is not None and stamp < self.last:
                raise ActivityError('Non-monotonic message times.')
            expired = self.last is not None and stamp - self.last >= IDLE_SECONDS
            withdrawn = revoked(record)
            if withdrawn:
                self.expired_identity = None
            elif expired and self.latest:
                self.expired_identity = _confirmed_ssh_identity(self.instructions[self.latest][1])
            if expired or withdrawn:
                self.instructions.clear()
                self.latest = None
                self.latest_uses_short_name = False
                self.question = None
                self.retry_candidate = self.retry_confirmed = None
            self.last = stamp
        if record.get('type') != 'event_msg' or payload.get('type') != 'item_completed':
            if record.get('type') == 'response_item' and payload.get('type') != 'message':
                self.question = None
            return stamp
        # A question has exactly one chance to receive a reply. Never search backwards for one.
        question, self.question = self.question, None
        item = payload['item']
        if payload.get('thread_id') != self.thread_id or item['type'] not in ('UserMessage', 'AgentMessage'):
            return stamp
        user = item['type'] == 'UserMessage'
        previous = self.latest
        if user:
            self.latest = None
            previous_used_short_name = self.latest_uses_short_name
            self.latest_uses_short_name = False
            retry_candidate, retry_confirmed = self.retry_candidate, self.retry_confirmed
            self.retry_candidate = self.retry_confirmed = None
            expired_identity, self.expired_identity = self.expired_identity, None
        ids = [self.thread_id, payload.get('turn_id'), item.get('id')]
        parts = item.get('content')
        if (stamp is None or not all(isinstance(v, str) and v.strip() for v in ids)
                or not isinstance(parts, list) or len(parts) != 1 or not isinstance(parts[0], dict)):
            return stamp
        part = parts[0]
        if not user:
            if set(part) == {'type', 'text'} and part['type'] == 'Text' and isinstance(part['text'], str):
                text = part['text'].strip()
                match = QUESTION.fullmatch(text)
                if match:
                    mode = 'watch' if match[1] == '只读查看' else 'ssh'
                    self.question = Instruction(mode, _device_names(match[2]))
                elif selected := DEVICE_QUESTION.fullmatch(text):
                    self.question = Instruction(None, {selected['quoted'] or selected['plain']})
                elif candidate := (DEVICE_CANDIDATE_QUESTION.fullmatch(text)
                                   or DIRECTORY_SSH_QUESTION.fullmatch(text)):
                    query, name = candidate['query'], candidate['name']
                    short_name = (query.lower() if re.fullmatch(SHORT_DEVICE, query)
                                  and _has_short_name(name, query.lower()) else None)
                    self.question = Instruction(None, {name}, device_id=candidate['device_id'], short_name=short_name)
                if self.question:
                    self.retry_candidate = self.retry_confirmed = None
                    self.expired_identity = None
                    if self.latest and self.instructions[self.latest][1].short_name:
                        self.latest = None
                        self.latest_uses_short_name = False
            return stamp
        if (set(part) - {'type', 'text', 'text_elements'} or part.get('type') != 'text'
                or part.get('text_elements', []) != [] or not isinstance(part.get('text'), str)):
            return stamp
        text = part['text'].strip()
        instruction = None
        if not question:
            if previous and _continues_consent(text):
                self.latest = previous
                self.latest_uses_short_name = previous_used_short_name
                return stamp
            if retry_candidate and retry_candidate == previous and REPAIR_PLUGIN.fullmatch(text):
                # Repair alone pauses the unused instruction. The user must request the retry separately.
                self.retry_candidate = retry_candidate
                return stamp
            if retry_candidate and RETRY_APPROVAL.fullmatch(text):
                self.latest = self.retry_confirmed = retry_candidate
                return stamp
            if retry_confirmed and retry_confirmed == previous and RELEASE_AND_DEBUG.fullmatch(text):
                self.latest = previous
                return stamp
            if (previous or expired_identity) and (upload := SSH_UPLOAD.fullmatch(text)):
                identity = _confirmed_ssh_identity(self.instructions[previous][1]) if previous else expired_identity
                if not identity or identity.short_name != upload['short_name'].lower():
                    return stamp
                instruction = Instruction('ssh', {identity.name}, device_id=identity.device_id,
                                          short_name=identity.short_name, short_name_required=True)
            elif (previous or expired_identity) and (resume := CONTINUE_SHORT_DEVICE.fullmatch(text)):
                short_name = resume['short_name'].lower()
                if previous:
                    pending = self.instructions[previous][1]
                    if pending.short_name is not None:
                        if pending.mode == 'ssh' and pending.short_name == short_name:
                            self.latest = previous
                            self.latest_uses_short_name = True
                        # A scoped continuation cannot be repurposed to select a different target.
                        return stamp
                elif expired_identity.short_name == short_name:
                    instruction = Instruction('ssh', {expired_identity.name}, device_id=expired_identity.device_id,
                                              short_name=short_name, short_name_required=True)
                else:
                    return stamp
        instruction = instruction or _instruction(text, question)
        if instruction:
            # A new request by short name uses the current user's event and timestamp.
            key_input = [*ids, stamp] if instruction.short_name_required else ids
            key = hashlib.sha256(json.dumps(key_input).encode()).hexdigest()
            self.latest = key
            self.instructions[key] = (stamp, instruction)
            if instruction.device_id is not None and instruction.mode == 'ssh':
                self.retry_candidate = key
        return stamp

    def check(self):
        self.poll()
        if self.last is None or self._offset != self._previous_size:
            raise ApprovalError('CHAT_APPROVAL_REQUIRED', 'No complete current instruction.')
        if not 0 <= time.time() - self.last < IDLE_SECONDS:
            raise ApprovalError('CHAT_APPROVAL_EXPIRED', 'This conversation is inactive.')

    def _check_short_name_scope(self, mode, target, devices):
        if not self.latest:
            return
        instruction = self.instructions[self.latest][1]
        if not (self.latest_uses_short_name or instruction.short_name_required):
            return
        if (mode != instruction.mode or target != instruction.device_id
                or not _unique_short_name_matches(instruction, devices)):
            raise ApprovalError('CHAT_APPROVAL_REQUIRED', 'The shortened device name does not identify the approved device.')

    def acquire(self, prompt, devices):
        mode, = prompt['capabilities']
        target = prompt['target_id']
        self.check()
        self._check_short_name_scope(mode, target, devices)
        directory = plain_path(self.home / 'lhomedesk-consumed')
        directory.mkdir(exist_ok=True)
        _ordinary_path(directory, directory=True)
        scope = [self.thread_id, prompt['activation_identity'], prompt['local_identity'], target, mode]
        digest = hashlib.sha256(json.dumps(scope).encode()).hexdigest()
        for key, (stamp, instruction) in reversed(self.instructions.items()):
            kind, names, legacy_name, natural, device_id, _, short_name_required = instruction
            if mode != kind or (device_id is not None and device_id != target):
                continue
            def aliases(device):
                return (value for value in (device.get('target'), device.get('name'))
                        if isinstance(value, str) and value)
            matches = [device for device in devices if any(
                value in names or (natural and _mentions_device(natural[0], value))
                for value in aliases(device)
            )]
            if len(matches) != 1 or matches[0].get('target') != target:
                continue
            if device_id is not None and (
                    matches[0].get('name') not in names
                    or sum(device.get('target') == device_id for device in devices) != 1):
                continue
            if short_name_required and not _unique_short_name_matches(instruction, devices):
                continue
            if natural and not any(
                value in names or _names_direct_device(natural[1], value, mode)
                for value in aliases(matches[0])
            ):
                continue
            marker = plain_path(directory / key)
            if key != self.latest and not marker.exists():
                continue
            lock = _lock(directory / (key + '.lock'))
            try:
                fresh = not marker.exists()
                proof = hashlib.sha256((digest + key).encode()).digest()
                if not fresh:
                    if marker.stat().st_size > 16384:
                        raise ActivityError('Invalid scope record.')
                    data = marker.read_bytes()
                    if data:
                        if seal(data, LABEL, decrypt=True) != proof:
                            raise ApprovalError('CHAT_SCOPE_CHANGED', 'The original binding does not match.')
                    elif (mode == 'ssh' and legacy_name is not None
                          and legacy_name in (target, matches[0].get('name'))
                          and _legacy_ssh(marker, target, stamp)):
                        from .state import atomic
                        atomic(marker, seal(proof, LABEL))
                    else:
                        raise ApprovalError('CHAT_SCOPE_UNVERIFIED', 'The old binding could not be verified.')
                else:
                    encrypted = seal(proof, LABEL)
                self.check()
                if key not in self.instructions or (fresh and self.latest != key):
                    raise ApprovalError('CHAT_APPROVAL_EXPIRED', 'Authorization expired or was revoked.')
                self._check_short_name_scope(mode, target, devices)
                if fresh:
                    with marker.open('xb') as stream:
                        stream.write(encrypted)
                return ChatLease(lock, self.last)
            except BaseException:
                lock.close()
                raise
        raise ApprovalError('CHAT_APPROVAL_REQUIRED', 'Send a device-specific connection instruction.')


def verify_instruction(prompt, devices):
    try:
        return ChatReader(None, prompt['thread_id']).acquire(prompt, devices)
    except (OSError, ActivityError, StateError, subprocess.SubprocessError):
        raise ApprovalError('NO_ACTIVITY_SOURCE', 'Cannot verify current chat authorization.') from None
