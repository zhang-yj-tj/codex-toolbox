"""Owned Chromium against local protocol fixtures; never uses the real client."""
import base64
import hashlib
import http.server
import json
import os
from pathlib import Path
import queue
import shutil
import struct
import subprocess
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.parse
import uuid


PLUGIN = Path(__file__).resolve().parents[1] / 'plugins/lhomedesk-debug'


DIRECTORY = '''<!doctype html><html><body>
<select id="transmission-id"><option value="">选择</option>
<option value="111111111">本机</option><option value="222222222">测试设备</option>
<option value="333333333">另一台 · 被控中</option><option value="invalid">invalid</option></select>
<p id="device-list-status"></p><script>
const entries = {'111111111': {name:'本机',active:0}, '222222222':{name:'测试设备',active:0},
 '333333333':{name:'另一台',active:1}};
window.LHomeDeskDevices = {localDeviceId:'111111111',isSelf:id=>id==='111111111',
 get:id=>entries[id],name:id=>entries[id]?.name || ''};
</script></body></html>'''


WATCH = '''<!doctype html><html><body data-session-mode="watch">
<select id="transmission-id"></select><div id="video-container" style="width:320px;height:240px">
<video id="video" muted autoplay playsinline style="width:320px;height:240px"></video></div>
<script>
const target = new URLSearchParams(location.search).get('target');
const select = document.getElementById('transmission-id');
select.add(new Option(target,target)); select.value=target;
let active = true, internalTarget = target;
window.CrossDeskSession={hasSession:()=>active,deviceId:()=>internalTarget};
window.LHomeDeskDevices={localDeviceId:'111111111'};
const ws = new WebSocket(location.origin.replace('http:', 'ws:') + '/signal');
const viewerId = 'C-111111111';
const leave = {type:'user_leave_transmission',transmission_id:target,user_id:viewerId};
window.LHomeDeskPreferences={get:()=> 'lock',set:()=>ws.send(JSON.stringify({type:'fixture_preference_changed'}))};
if(target!=='600000003') window.disconnect=(preserve, options)=>{
 ws.send(JSON.stringify({type:'fixture_disconnect_called',preserve,options}));
 if(target==='600000004') throw new Error('fixture close failure');
 if(target==='600000014') {
   ws.send(JSON.stringify({type:'fixture_dialog',accepted:window.confirm('Unrelated confirmation')}));
   return;
 }
 const command={...leave,after_session:options.after};
 if(options.lockRequest) command.lock_after=options.lockRequest;
 if(target==='600000005') command.after_session='keep_awake_black';
 if(target==='600000006') command.lock_after='0123456789abcdef0123456789abcdef';
 if(target==='600000007') command.transmission_id='333333333';
 if(target==='600000008') command.user_id='C-000000000';
 ws.send(JSON.stringify(command)); active=false;
};
ws.onopen=()=>{
 const command={type:'join_transmission',transmission_id:target+'@',view_only:target!=='777777777',user_id:viewerId};
 ws.send(JSON.stringify(command));
 if(target==='333333333') { // legitimate initial route fallback omits after_session
   ws.send(JSON.stringify(leave));ws.send(JSON.stringify(command));
 }
 if(target==='555555555'||target==='600000015') return; // pending/never receives a frame
 const canvas = document.createElement('canvas'); canvas.width=320; canvas.height=240;
 const context=canvas.getContext('2d'), video=document.getElementById('video');
 let frame=0;
 const draw=()=>{context.fillStyle=target==='333333333'?'#5214d2':'#159f42';context.fillRect(0,0,320,240);
  context.fillStyle='white';context.font='24px serif';context.fillText(target+' '+frame++,30,100);};
 draw();setInterval(draw,50);video.srcObject=canvas.captureStream(20);video.play();
 if(target==='444444444') setTimeout(()=>ws.send(JSON.stringify(command)),1500);
 if(['600000009','600000010','600000011','600000012'].includes(target)) setTimeout(()=>{
   if(target==='600000009') internalTarget='333333333';
   if(target==='600000010') document.body.dataset.sessionMode='control';
   if(target==='600000011') window.LHomeDeskDevices.localDeviceId='000000000';
   if(target==='600000012') video.srcObject.getVideoTracks()[0].stop();
   ws.send(JSON.stringify({type:'fixture_mutation'}));
 },1300);
};
</script></body></html>'''


class FixtureServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(('127.0.0.1', 0), FixtureHandler)
        self.events = []
        self.condition = threading.Condition()
        self.redirect_css = False
        self.config_responses_before_change = None

    @property
    def origin(self):
        return f'http://127.0.0.1:{self.server_port}'

    def record(self, **event):
        with self.condition:
            self.events.append(event)
            self.condition.notify_all()

    def wait_for(self, predicate, timeout=10):
        end = time.monotonic() + timeout
        with self.condition:
            while True:
                for event in self.events:
                    if predicate(event):
                        return event
                remaining = end - time.monotonic()
                if remaining <= 0:
                    raise AssertionError('Fixture did not receive the expected operation')
                self.condition.wait(remaining)


class FixtureHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *_):
        pass

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path)
        if path.path in ('/ssh-terminal', '/signal'):
            return self.websocket(path.path)
        if path.path == '/web/ssh.css':
            if self.server.redirect_css:
                self.send_response(302)
                self.send_header('Location', '/forbidden-target')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            return self.response('text/css', 'body {}', cookie=True)
        if path.path == '/web/lhome-config.js':
            config = {'localDeviceId':'111111111','signalingUrl':self.server.origin.replace('http:', 'ws:') + '/signal',
                      'passwordless':True}
            if self.server.config_responses_before_change is not None:
                if self.server.config_responses_before_change <= 0:
                    config['localDeviceId'] = '000000000'
                else:
                    self.server.config_responses_before_change -= 1
            return self.response('text/javascript', 'window.CROSSDESK_CONFIG=' + json.dumps(config) + ';')
        if path.path == '/web/':
            html = WATCH if path.query else DIRECTORY
            return self.response('text/html', html.replace('<body', '<head><script src="/web/lhome-config.js"></script></head><body', 1))
        if path.path == '/forbidden-target':
            self.server.record(forbidden_navigation=True)
        self.response('text/plain', '', status=404)

    def response(self, mime, body, status=200, cookie=False):
        raw = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        if cookie:
            self.send_header('Set-Cookie', 'fixture_context=' + uuid.uuid4().hex + '; Path=/')
        self.end_headers()
        self.wfile.write(raw)

    def receive_frame(self):
        header = self.rfile.read(2)
        if len(header) != 2:
            return None, b''
        opcode, length = header[0] & 15, header[1] & 127
        if length == 126:
            length, = struct.unpack('!H', self.rfile.read(2))
        elif length == 127:
            length, = struct.unpack('!Q', self.rfile.read(8))
        mask = self.rfile.read(4) if header[1] & 128 else b''
        data = self.rfile.read(length)
        if mask:
            data = bytes(value ^ mask[index % 4] for index, value in enumerate(data))
        return opcode, data

    def send_frame(self, payload, opcode=1):
        if not isinstance(payload, bytes):
            payload = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        size = len(payload)
        length = bytes([size]) if size < 126 else b'\x7e' + struct.pack('!H', size) if size < 65536 else b'\x7f' + struct.pack('!Q', size)
        self.wfile.write(bytes([128 | opcode]) + length + payload)
        self.wfile.flush()

    def websocket(self, path):
        origin = self.headers.get('Origin', '')
        if origin != self.server.origin or self.headers.get('Upgrade', '').lower() != 'websocket':
            self.server.record(path=path, rejected_origin=origin, rejected_upgrade=self.headers.get('Upgrade'))
            return self.response('text/plain', 'wrong origin', status=403)
        key = self.headers['Sec-WebSocket-Key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
        self.send_response(101)
        self.send_header('Upgrade', 'websocket')
        self.send_header('Connection', 'Upgrade')
        self.send_header('Sec-WebSocket-Accept', base64.b64encode(hashlib.sha1(key.encode('ascii')).digest()).decode('ascii'))
        self.end_headers()
        self.close_connection = True
        target = None
        try:
            while True:
                opcode, payload = self.receive_frame()
                if opcode in (None, 8):
                    if opcode == 8:
                        self.send_frame(b'', 8)
                    return
                if opcode == 9:
                    self.send_frame(payload, 10)
                    continue
                if opcode != 1:
                    continue
                command = json.loads(payload.decode('utf-8'))
                if command.get('op') == 'connect':
                    target = command['target']
                if command.get('type') == 'join_transmission':
                    target = command['transmission_id'].split('@')[0]
                self.server.record(path=path, target=target, origin=origin, command=command, cookie=self.headers.get('Cookie'))
                if command.get('op') == 'connect':
                    if target == '999999999':
                        self.send_frame({'event':'error','code':'host_key_changed','message':'sensitive-auth-diagnostic',
                                         'fingerprint':'raw-fixture-fingerprint'})
                    elif target == '999999998':
                        self.send_frame({'event':'error','code':'queue_full','message':'sensitive-auth-diagnostic'})
                    elif target in ('999999997', '999999996'):
                        code = 'ssh_handshake_failed' if target == '999999997' else 'sensitive_unrecognized_code'
                        self.send_frame({'event':'error','code':code,'message':'sensitive-auth-diagnostic'})
                    elif target != '888888888':
                        self.send_frame({'event':'status','state':'connected'})
                        self.send_frame({'event':'output','data':'你好 ' + target + '\r\n'})
                elif command.get('op') == 'input' and command['data'] != 'no-ack':
                    self.send_frame({'event':'output','data':'回显:' + command['data']})
                    self.send_frame({'event':'input_ack','bytes':len(command['data'].encode('utf-8'))})
                    if command['data'] == 'queue-fixture':
                        self.send_frame({'event':'output','data':'x' * 2253})
                        self.send_frame({'event':'error','code':'queue_full','message':'private-fixture'})
                        self.send_frame({'event':'error','code':'peer_disconnected'})
                elif command.get('op') == 'desktop_capture':
                    # Synthetic JPEG header: tests metadata parsing, not image decoding.
                    image=bytes([255,216,255,192,0,8,8,0,2,0,4,1,255,217])
                    self.send_frame({'event':'desktop_frame','desktop':{'x':-100,'y':20,'width':200,'height':100,'jpeg':base64.b64encode(image).decode('ascii')}})
                elif command.get('op') == 'desktop_click' and command.get('point',{}).get('x') != -100:
                    self.send_frame({'event':'desktop_clicked'})
                elif command.get('op') == 'close':
                    self.send_frame({'event':'status','state':'closed'})
                    return
        except (ConnectionError, OSError):
            pass
        finally:
            self.server.record(path=path, target=target, closed=True)


class WorkerErrors(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node required')
    def test_ssh_failure_stages_without_browser_or_network(self):
        script = r"""
const assert = require('node:assert/strict');
const source = require('node:fs').readFileSync(process.argv[1], 'utf8');
const worker = source.slice(0, source.indexOf('const input = readline.createInterface'));
const run = new Function('require', 'assert', worker + `
  verifyService = async () => '111111111';
  ownedPage = async () => { throw new Error('private setup'); };
  const args = {target:'222222222', mode:'ssh', expected_signal:'ws://127.0.0.1',
    expected_controller:'a'.repeat(64), expected_passwordless:true};
  return (async () => {
    const check = async expected => {
      const token = expected;
      await assert.rejects(connect({...args, session:token}), {code:expected, message:expected});
      assert.equal(sessions.get(token).error, expected);
      sessions.delete(token);
    };
    await check('SSH_LOCAL_SETUP_FAILED');
    ownedPage = async () => ({page:{}});
    connectSSH = async () => { throw new Error('private browser exception'); };
    await check('SSH_LOCAL_PAGE_FAILED');
    for (const code of ['ssh_handshake_failed', 'ssh_session_rejected', 'ssh_setup_timeout',
                        'host_key_changed', 'ssh_pty_rejected', 'gateway_login_failed', 'private_value', null]) {
      connectSSH = async session => handleSSHEvent(session, {event:'error', code, message:'private text'});
      await check(!code || code === 'private_value' ? 'SSH_SERVER_ERROR' : code.toUpperCase());
    }
  })();
`);
run(require, assert).catch(error => { console.error(error); process.exitCode = 1; });
"""
        result = subprocess.run([shutil.which('node'), '-e', script, str(PLUGIN / 'worker.cjs')],
                                capture_output=True, timeout=15,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', errors='replace'))


class WorkerFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node = shutil.which('node')
        candidates = [Path(os.environ.get(base, '')) / suffix for base in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA')
                      for suffix in ('Google/Chrome/Application/chrome.exe', 'Microsoft/Edge/Application/msedge.exe')]
        browser = next((str(candidate) for candidate in candidates if candidate.is_file()), None)
        if not node or not browser:
            raise unittest.SkipTest('A system Chromium and existing Node executable are required')
        cls.temp = tempfile.TemporaryDirectory(prefix='lhome-worker-fixture-')
        cls.addClassCleanup(cls.temp.cleanup)
        destination = Path(cls.temp.name)
        archive = PLUGIN / 'vendor/playwright-core.tgz'
        expected = json.loads((PLUGIN / 'vendor/playwright.json').read_text(encoding='utf-8'))['sha256']
        assert hashlib.sha256(archive.read_bytes()).hexdigest() == expected
        with tarfile.open(archive, 'r:gz') as tar:
            for item in tar:
                path = Path(item.name)
                assert path.parts[0] == 'package' and not path.is_absolute() and '..' not in path.parts
                if item.isfile():
                    output = destination / path
                    output.parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(item) as source:
                        output.write_bytes(source.read())
        cls.server = FixtureServer()
        cls.addClassCleanup(cls.server.server_close)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.shutdown)
        env = {k: v for k, v in os.environ.items() if k.upper() not in ('NODE_OPTIONS', 'NODE_PATH')}
        env.update(LHOME_DEBUG_PLAYWRIGHT=str(destination / 'package'), LHOME_DEBUG_BROWSER=browser,
                   LHOME_DEBUG_TEST_ORIGIN=cls.server.origin)
        cls.worker = subprocess.Popen([node, str(PLUGIN / 'worker.cjs'), '--test-mode'],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, env=env,
                                      creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        cls.addClassCleanup(cls.stop_worker)
        cls.responses = queue.Queue()
        cls.stashed = {}
        threading.Thread(target=cls.read_worker, daemon=True).start()
        response = cls.rpc('status')
        if not response['ok']:
            raise AssertionError(response)

    @classmethod
    def read_worker(cls):
        for line in cls.worker.stdout:
            cls.responses.put(json.loads(line.decode('utf-8')))

    @classmethod
    def send(cls, op, **args):
        if op in ('connect', 'devices'):
            args = dict(expected_signal=cls.server.origin.replace('http:', 'ws:') + '/signal',
                        expected_controller=hashlib.sha256(b'111111111').hexdigest(), expected_passwordless=True) | args
        ident = uuid.uuid4().hex
        cls.worker.stdin.write((json.dumps({'id':ident, 'op':op, 'args':args}, ensure_ascii=False) + '\n').encode('utf-8'))
        cls.worker.stdin.flush()
        return ident

    @classmethod
    def receive(cls, ident):
        if ident in cls.stashed:
            return cls.stashed.pop(ident)
        while True:
            value = cls.responses.get(timeout=35)
            if value['id'] == ident:
                return value
            cls.stashed[value['id']] = value

    @classmethod
    def rpc(cls, op, **args):
        return cls.receive(cls.send(op, **args))

    @classmethod
    def stop_worker(cls):
        if cls.worker.poll() is None:
            try:
                cls.rpc('shutdown')
                cls.worker.wait(timeout=8)
            except Exception:
                cls.worker.kill()
                cls.worker.wait(timeout=8)
        cls.worker.stdin.close()
        cls.worker.stdout.close()

    def result(self, op, **args):
        response = self.rpc(op, **args)
        self.assertTrue(response['ok'], response)
        return response['result']

    def test_ssh_accepts_quoted_multibyte_command_and_reads_by_offset(self):
        session = 'quoted-command'
        self.addCleanup(self.rpc, 'close', session=session)
        self.assertEqual(self.result('connect', session=session, target='233333333', mode='ssh')['state'], 'connected')
        start = len('你好 233333333\r\n'.encode('utf-8'))
        text = ('测试🙂"\\' * 36) + '\r'
        sent = self.result('write', session=session, text=text, request_id='quoted')
        self.assertEqual(sent['state'], 'acknowledged')
        self.assertEqual(sent['bytes'], len(text.encode('utf-8')))
        result = self.result('read', session=session, offset=start)
        self.assertEqual(result['text'], '回显:' + text)
        self.assertEqual(result['next_offset'], start + len(result['text'].encode('utf-8')))

    def test_directory_ssh_unicode_isolation_ack_and_close(self):
        entries = self.result('devices')['devices']
        self.assertEqual(entries, [{'target':'222222222','name':'测试设备','active':False},
                                   {'target':'333333333','name':'另一台','active':True}])
        for token, target in [('ssh1', '222222222'), ('ssh2', '333333333')]:
            self.addCleanup(self.rpc, 'close', session=token)
            self.assertEqual(self.result('connect', session=token, target=target, mode='ssh')['state'], 'connected')
        first = self.server.wait_for(lambda event: event.get('target') == '222222222' and event.get('command', {}).get('op') == 'connect')
        second = self.server.wait_for(lambda event: event.get('target') == '333333333' and event.get('command', {}).get('op') == 'connect')
        self.assertEqual(first['origin'], self.server.origin)
        self.assertTrue(first['cookie'] and second['cookie'])
        self.assertNotEqual(first['cookie'], second['cookie'])
        self.assertEqual(first['command'], {'op':'connect','target':'222222222','cols':120,'rows':35})
        sent = self.result('write', session='ssh1', text='中文🙂\r', request_id='one')
        self.assertEqual(sent['state'], 'acknowledged')
        self.assertEqual(sent['bytes'], len('中文🙂\r'.encode('utf-8')))
        self.assertFalse(sent['duplicate'])
        duplicate = self.result('write', session='ssh1', text='中文🙂\r', request_id='one')
        self.assertTrue(duplicate['duplicate'])
        self.assertEqual(self.rpc('write',session='ssh1',text='different',request_id='one')['error'], 'REQUEST_CONFLICT')
        result = self.result('read', session='ssh1', offset=0, limit=65536)
        self.assertIn('你好 222222222', result['text'])
        self.assertIn('回显:中文🙂\r', result['text'])
        self.assertNotIn('333333333', result['text'])
        unicode = self.result('read', session='ssh1', offset=0, limit=4)
        self.assertEqual(unicode['text'], '你')
        self.assertEqual(unicode['next_offset'], 3)
        self.assertNotIn('中文', self.result('read', session='ssh2', offset=0, limit=65536)['text'])
        self.assertEqual(self.result('close',session='ssh2')['state'], 'closed')
        self.assertEqual(self.result('close',session='ssh2')['state'], 'closed')
        self.assertEqual(self.result('status',session='ssh2')['state'], 'closed')
        lost = self.result('write', session='ssh1', text='no-ack', request_id='lost')
        self.assertEqual(lost['state'], 'unknown')
        self.assertEqual(self.result('write', session='ssh1', text='no-ack', request_id='lost')['state'], 'unknown')
        self.assertEqual(self.rpc('write',session='ssh1',text='new',request_id='new')['error'], 'SESSION_NOT_CONNECTED')
        self.assertEqual(self.result('status',session='ssh1')['state'], 'failed')
        inputs = [e['command']['data'] for e in self.server.events if e.get('target') == '222222222' and e.get('command',{}).get('op') == 'input']
        self.assertEqual(inputs, ['中文🙂\r', 'no-ack'])

    def test_ssh_retains_first_transport_error_on_close(self):
        session = 'queue-after-output'
        self.addCleanup(self.rpc, 'close', session=session)
        self.result('connect', session=session, target='233333333', mode='ssh')
        self.result('write', session=session, text='queue-fixture', request_id='queue')
        for _ in range(50):
            state = self.result('read', session=session)
            if state['state'] == 'failed':
                break
            time.sleep(0.02)
        self.assertEqual(state['error'], 'QUEUE_FULL')
        self.assertEqual(state['dropped'], 0)
        self.assertTrue(state['text'].endswith('x' * 2253))
        for _ in range(2):
            self.assertEqual(self.result('close', session=session),
                             {'session': session, 'state': 'closed', 'close_reason': 'QUEUE_FULL'})

    def test_ssh_queue_limit_is_distinct_and_sanitized(self):
        self.addCleanup(self.rpc, 'close', session='busyqueue')
        result = self.rpc('connect', session='busyqueue', target='999999998', mode='ssh')
        self.assertEqual(result['error'], 'QUEUE_FULL')
        self.assertNotIn('sensitive', str(result))

    def test_ssh_connection_errors_are_allowlisted_and_sanitized(self):
        for target, expected in [('999999997', 'SSH_HANDSHAKE_FAILED'), ('999999996', 'SSH_SERVER_ERROR')]:
            with self.subTest(target=target):
                session = 'failure-' + target
                self.addCleanup(self.rpc, 'close', session=session)
                result = self.rpc('connect', session=session, target=target, mode='ssh')
                self.assertEqual(result['error'], expected)
                self.assertNotIn('sensitive', str(result))
                state = self.result('status', session=session)
                self.assertEqual(state['error'], expected)
                self.assertNotIn('sensitive', str(state))

    def test_ssh_desktop_capture_and_single_click(self):
        self.addCleanup(self.rpc, 'close', session='desktop')
        self.assertEqual(self.result('connect', session='desktop', target='222222222', mode='ssh')['state'], 'connected')
        frame=self.result('ssh_screenshot',session='desktop')
        self.assertEqual((frame['width'],frame['height']), (4,2))
        self.assertEqual((frame['desktop_x'],frame['desktop_y'],frame['desktop_width'],frame['desktop_height']),(-100,20,200,100))
        args={'session':'desktop','frame_id':frame['frame_id'],'x':3,'y':1,'request_id':'click-1'}
        self.assertEqual(self.result('ssh_click',**args)['state'],'acknowledged')
        duplicate=self.result('ssh_click',**args)
        self.assertTrue(duplicate['duplicate'])
        event=self.server.wait_for(lambda e:e.get('target')=='222222222' and e.get('command',{}).get('op')=='desktop_click')
        self.assertEqual(event['command']['point'],{'x':50,'y':70,'origin_x':-100,'origin_y':20,'width':200,'height':100})
        self.assertEqual(len([e for e in self.server.events if e.get('target')=='222222222' and e.get('command',{}).get('op')=='desktop_click']),1)
        self.assertEqual(self.rpc('ssh_click',**{**args,'request_id':'another'})['error'],'SSH_FRAME_STALE')

    def test_ssh_desktop_unknown_click_never_replays(self):
        self.addCleanup(self.rpc,'close',session='desktop-unknown')
        self.assertEqual(self.result('connect',session='desktop-unknown',target='222222222',mode='ssh')['state'],'connected')
        frame=self.result('ssh_screenshot',session='desktop-unknown')
        args={'session':'desktop-unknown','frame_id':frame['frame_id'],'x':0,'y':0,'request_id':'click-unknown'}
        self.assertEqual(self.result('ssh_click',**args)['state'],'unknown')
        self.assertTrue(self.result('ssh_click',**args)['duplicate'])
        events=[e for e in self.server.events if e.get('target')=='222222222' and e.get('command',{}).get('op')=='desktop_click' and e['command']['point']['x']==-100]
        self.assertEqual(len(events),1)

    def test_host_key_and_cancel(self):
        self.addCleanup(self.rpc, 'close', session='hostkey')
        response = self.rpc('connect', session='hostkey', target='999999999', mode='ssh')
        self.assertEqual(response['error'], 'HOST_KEY_CHANGED')
        self.assertNotIn('sensitive', str(response))
        self.assertNotIn('accept_host_key', self.server.wait_for(lambda e:e.get('target')=='999999999' and 'command' in e)['command'])
        self.addCleanup(self.rpc, 'close', session='pending')
        pending = self.send('connect', session='pending', target='888888888', mode='ssh')
        self.server.wait_for(lambda e:e.get('target')=='888888888' and 'command' in e)
        self.assertEqual(self.result('close', session='pending')['state'], 'closed')
        self.assertEqual(self.receive(pending)['error'], 'SESSION_CLOSED')
        self.server.wait_for(lambda e:e.get('target')=='888888888' and e.get('closed'))

    def test_binding_and_close_before_connect(self):
        self.assertEqual(self.result('close', session='never-opened')['state'], 'closed')
        self.assertEqual(self.rpc('connect',session='never-opened',target='222222222',mode='ssh')['error'], 'SESSION_CLOSED')
        self.addCleanup(self.rpc, 'close', session='wrong-binding')
        before = len(self.server.events)
        changed = self.rpc('connect', session='wrong-binding', target='222222222', mode='ssh', expected_controller='0'*64)
        self.assertEqual(changed['error'], 'SERVICE_BINDING_CHANGED')
        self.assertEqual(len(self.server.events), before)
        self.assertEqual(self.rpc('devices', expected_signal='wss://invalid.fixture/signal')['error'], 'SERVICE_BINDING_CHANGED')
        self.assertEqual(self.rpc('connect',session='self',target='111111111',mode='watch')['error'], 'SELF_CONNECTION')

    def test_binding_change_and_navigation_never_connect(self):
        self.addCleanup(self.rpc, 'close', session='changed-after-check')
        self.server.config_responses_before_change = 1
        try:
            result = self.rpc('connect',session='changed-after-check',target='222222222',mode='watch')
            self.assertEqual(result['error'], 'SERVICE_BINDING_CHANGED')
        finally:
            self.server.config_responses_before_change = None
        self.addCleanup(self.rpc, 'close', session='redirected')
        self.server.redirect_css = True
        try:
            result = self.rpc('connect',session='redirected',target='222222222',mode='ssh')
            self.assertEqual(result['error'], 'NAVIGATION_DENIED')
        finally:
            self.server.redirect_css = False
        self.assertFalse(any(event.get('forbidden_navigation') for event in self.server.events))
        self.assertFalse(any(event.get('target')=='222222222' and 'command' in event for event in self.server.events))

    def test_watch_actual_frames_fallback_and_guard(self):
        self.addCleanup(self.rpc, 'close', session='watch')
        state = self.result('connect', session='watch', target='333333333', mode='watch')
        self.assertEqual((state['width'], state['height']), (320, 240))
        screenshot = self.result('screenshot', session='watch')
        png = base64.b64decode(screenshot['data'])
        self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
        self.assertEqual(struct.unpack('!II', png[16:24]), (320,240))
        joins = [e['command'] for e in self.server.events if e.get('path')=='/signal' and e.get('target')=='333333333' and e.get('command',{}).get('type')=='join_transmission']
        self.assertEqual(len(joins), 2)
        self.assertTrue(all(command['view_only'] for command in joins))
        self.assertEqual(self.rpc('write',session='watch',text='bad',request_id='bad')['error'], 'INVALID_MODE')
        self.assertEqual(self.result('close',session='watch'), {'session':'watch','state':'closed','watch_leave':'sent_unconfirmed'})
        self.server.wait_for(lambda e:e.get('target')=='333333333' and e.get('closed'))
        leaves = [e['command'] for e in self.server.events if e.get('target')=='333333333' and e.get('command',{}).get('type')=='user_leave_transmission']
        self.assertEqual(leaves, [self.neutral_leave('333333333')] * 2)
        self.addCleanup(self.rpc, 'close', session='unsafe-watch')
        blocked = self.rpc('connect', session='unsafe-watch', target='777777777', mode='watch')
        self.assertEqual(blocked['error'], 'UNAPPROVED_JOIN')
        self.assertFalse(any(e.get('target')=='777777777' and 'command' in e for e in self.server.events))
        self.addCleanup(self.rpc, 'close', session='no-frame')
        pending = self.send('connect', session='no-frame', target='555555555', mode='watch')
        self.server.wait_for(lambda e:e.get('target')=='555555555' and 'command' in e)
        self.assertEqual(self.rpc('screenshot',session='no-frame')['error'], 'SESSION_NOT_CONNECTED')
        self.assertEqual(self.result('close',session='no-frame')['watch_leave'], 'sent_unconfirmed')
        self.assertEqual(self.receive(pending)['error'], 'SESSION_CLOSED')

    def test_watch_refuses_rejoin_after_real_frame(self):
        self.addCleanup(self.rpc, 'close', session='watch-retry')
        self.assertEqual(self.result('connect',session='watch-retry',target='444444444',mode='watch')['state'], 'connected')
        self.server.wait_for(lambda event:event.get('path')=='/signal' and event.get('target')=='444444444' and event.get('closed'))
        status = self.result('status',session='watch-retry')
        self.assertEqual(status['state'], 'failed')
        self.assertEqual(status['error'], 'WATCH_RETRY_DENIED')
        self.assertEqual(sum(event.get('target')=='444444444' and event.get('command',{}).get('type')=='join_transmission' for event in self.server.events), 1)
        self.assertEqual(status['watch_leave'], 'sent_unconfirmed')

    @staticmethod
    def neutral_leave(target):
        return {'type':'user_leave_transmission','transmission_id':target,'user_id':'C-111111111','after_session':'restore'}

    def watch_events(self, target, command_type):
        return [e['command'] for e in self.server.events if e.get('target')==target and e.get('command',{}).get('type')==command_type]

    def test_watch_neutral_close_is_owned_and_idempotent(self):
        for target in ('600000001','600000002'):
            self.addCleanup(self.rpc, 'close', session=target)
            self.result('connect', session=target, target=target, mode='watch')
        result = self.result('close', session='600000001')
        self.assertEqual(result['watch_leave'], 'sent_unconfirmed')
        self.assertEqual(self.result('close', session='600000001'), result)
        self.server.wait_for(lambda e:e.get('target')=='600000001' and e.get('closed'))
        self.assertEqual(self.watch_events('600000001','user_leave_transmission'), [self.neutral_leave('600000001')])
        self.assertEqual(self.watch_events('600000001','fixture_disconnect_called'), [
            {'type':'fixture_disconnect_called','preserve':False,'options':{'after':'restore','lockRequest':'','closeChild':False}}])
        self.assertEqual(self.watch_events('600000001','fixture_preference_changed'), [])
        self.assertEqual(self.result('status',session='600000002')['state'], 'connected')
        self.assertEqual(self.watch_events('600000002','user_leave_transmission'), [])
        self.assertEqual(self.result('close', session='600000002')['watch_leave'], 'sent_unconfirmed')

    def test_watch_missing_throwing_or_unsafe_leave_closes_without_confirmation(self):
        for target in ('600000003','600000004','600000005','600000006','600000007','600000008','600000014'):
            with self.subTest(target=target):
                self.addCleanup(self.rpc,'close',session=target)
                self.result('connect', session=target, target=target, mode='watch')
                result = self.result('close', session=target)
                self.assertEqual(result['watch_leave'], 'unverified')
                self.server.wait_for(lambda e:e.get('target')==target and e.get('closed'))
                self.assertEqual(self.watch_events(target,'user_leave_transmission'), [])
        self.assertEqual(self.watch_events('600000014','fixture_dialog'), [{'type':'fixture_dialog','accepted':False}])

    def test_watch_mode_target_controller_and_live_bridge_changes_skip_explicit_leave(self):
        for target in ('600000009','600000010','600000011'):
            with self.subTest(target=target):
                self.addCleanup(self.rpc,'close',session=target)
                self.result('connect', session=target, target=target, mode='watch')
                self.server.wait_for(lambda e:e.get('target')==target and e.get('command',{}).get('type')=='fixture_mutation')
                self.assertEqual(self.result('close',session=target)['watch_leave'], 'unverified')
                self.server.wait_for(lambda e:e.get('target')==target and e.get('closed'))
                self.assertEqual(self.watch_events(target,'fixture_disconnect_called'), [])
                self.assertEqual(self.watch_events(target,'user_leave_transmission'), [])
        target = '600000013'
        self.addCleanup(self.rpc,'close',session=target)
        self.result('connect',session=target,target=target,mode='watch')
        self.server.config_responses_before_change=0
        try:
            self.assertEqual(self.result('close',session=target)['watch_leave'], 'unverified')
        finally:
            self.server.config_responses_before_change=None
        self.server.wait_for(lambda e:e.get('target')==target and e.get('closed'))
        self.assertEqual(self.watch_events(target,'fixture_disconnect_called'), [])

    def test_watch_live_frame_loss_retires_without_another_join(self):
        target = '600000012'
        self.addCleanup(self.rpc,'close',session=target)
        self.result('connect',session=target,target=target,mode='watch')
        self.server.wait_for(lambda e:e.get('target')==target and e.get('closed'))
        status = self.result('status',session=target)
        self.assertEqual((status['state'],status['error'],status['watch_leave']), ('failed','WATCH_DISCONNECTED','sent_unconfirmed'))
        self.assertEqual(self.watch_events(target,'user_leave_transmission'), [self.neutral_leave(target)])
        self.assertEqual(len(self.watch_events(target,'join_transmission')), 1)

    def test_watch_connect_timeout_uses_same_neutral_leave(self):
        target = '600000015'
        self.addCleanup(self.rpc,'close',session=target)
        self.assertEqual(self.rpc('connect', session=target, target=target, mode='watch')['error'], 'CONNECT_TIMEOUT')
        self.server.wait_for(lambda e:e.get('target')==target and e.get('closed'))
        status = self.result('status', session=target)
        self.assertEqual((status['state'],status['watch_leave']), ('failed','sent_unconfirmed'))
        self.assertEqual(self.watch_events(target,'user_leave_transmission'), [self.neutral_leave(target)])
        self.assertEqual(len(self.watch_events(target,'join_transmission')), 1)


if __name__ == '__main__':
    unittest.main()
