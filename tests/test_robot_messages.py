"""Verify message effects and auth boundaries without sending real messages."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
import importlib.util,io,json,os,shutil,subprocess,sys,tempfile,threading,time,unittest,urllib.parse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env

ROOT=Path(__file__).resolve().parents[1];PLUGIN=ROOT/'plugins/robot-messages'
sys.path.insert(0,str(PLUGIN))
from messages import state,http,auth
from messages.engine import Engine

class FakeHTTP:
    def __init__(self):self.calls=[];self.fail=False;self.need_login=False
    def probe(self,channel,mode):
        self.calls.append(('probe',channel,mode))
        if self.need_login:raise http.LoginRequired('LOGIN_REQUIRED')
        return {'status':'ok','accounts':1} if channel=='mail' else {'count':1,'messages':[{'phone':'1234','content':'synthetic','date':'2026-01-01'}],'updated_at':'2026-01-01 00:00:00'}
    def request(self,channel,mode,path,method='GET',payload=None,request_id=None):
        self.calls.append((method,channel,mode,path,payload,request_id))
        if self.fail:raise http.NetworkUnavailable('lost response after effect')
        if method=='POST':return 200,{'success':True,'request_id':request_id}
        return 200,{'messages':[{'phone':'1234','content':'synthetic','date':'2026-01-01'}],'emails':[{'subject':'sample','body':'body'}]}

class FakeAuth:
    def __init__(self):self.opens=0
    def open(self,channel):self.opens+=1;return {'state':'login_required','opened':True}
    def status(self):return {'saved_session':False}

class RobotTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.home=Path(self.temporary.name)
        # Test-only reversible cipher. Production has no injected/plaintext fallback.
        self.cipher=patch.object(state,'protect',side_effect=lambda data,decrypt=False:data[::-1]);self.cipher.start()
    def tearDown(self):self.cipher.stop();self.temporary.cleanup()
    def engine(self,wire=None):return Engine(self.home,wire or FakeHTTP(),FakeAuth())
    def plan(self,engine,**kwargs):
        return engine.prepare('mail','synthetic-001',['owner@example.test'],'hello',**kwargs)
    def test_attachment_snapshot_id_conflict_and_durable_duplicate_send(self):
        wire=FakeHTTP();engine=self.engine(wire);file=self.home/'attachment.txt';file.write_text('before')
        plan=self.plan(engine,attachments=[str(file)])
        file.write_text('after')
        self.assertNotIn('content_base64',json.dumps(plan));self.assertEqual(plan['preview']['attachments'][0]['bytes'],6)
        result=engine.send(plan['operation_id'],plan['plan_hash']);self.assertEqual(result['state'],'sent')
        self.engine(wire).send(plan['operation_id'],plan['plan_hash'])
        sent=[x for x in wire.calls if x[0]=='POST'];self.assertEqual(len(sent),1)
        self.assertEqual(sent[0][4]['attachments'][0]['content_base64'],'YmVmb3Jl')
        with self.assertRaisesRegex(ValueError,'CONFLICT'):self.plan(engine,subject='different')
        self.assertNotIn(b'hello',engine.journal.path.read_bytes())
    def test_timeout_survives_engine_restart_and_never_replays(self):
        wire=FakeHTTP();wire.fail=True;engine=self.engine(wire);plan=self.plan(engine)
        result=engine.send(plan['operation_id'],plan['plan_hash']);self.assertEqual(result['state'],'unknown')
        self.engine(wire).send(plan['operation_id'],plan['plan_hash'])
        self.assertEqual(sum(c[0]=='POST' for c in wire.calls),1)
        self.assertFalse(engine.operation_status(plan['operation_id'])['remote_reconciled'])
    def test_hash_mismatch_and_concurrent_calls_send_at_most_once(self):
        wire=FakeHTTP();engine=self.engine(wire);plan=self.plan(engine)
        with self.assertRaisesRegex(ValueError,'preview changed'):engine.send(plan['operation_id'],'wrong')
        started=threading.Event();release=threading.Event();request=wire.request
        def delayed_request(*args,**kwargs):
            started.set()
            if not release.wait(10):raise AssertionError('Fixture did not release the first send')
            return request(*args,**kwargs)
        wire.request=delayed_request
        def send():
            try:return self.engine(wire).send(plan['operation_id'],plan['plan_hash'])['state']
            except ValueError as error:return str(error)
        with ThreadPoolExecutor(2) as pool:
            first=pool.submit(send)
            try:
                self.assertTrue(started.wait(10),'First send did not enter the transport')
                second=pool.submit(send)
                self.assertEqual(second.result(timeout=10),'BUSY: another operation is running; inspect status before retrying')
                self.assertEqual(engine.operation_status(plan['operation_id'])['state'],'sending')
            finally:release.set()
            self.assertEqual(first.result(timeout=10),'sent')
        self.assertEqual(send(),'sent');self.assertEqual(sum(c[0]=='POST' for c in wire.calls),1)
    def test_expired_sso_before_post_preserves_plan_and_requires_same_id(self):
        wire=FakeHTTP();wire.need_login=True;engine=self.engine(wire);plan=self.plan(engine,mode='public')
        result=engine.send(plan['operation_id'],plan['plan_hash'])
        self.assertEqual(result['state'],'login_required');self.assertFalse(any(c[0]=='POST' for c in wire.calls))
        self.assertEqual(engine.journal.get(plan['operation_id'])['state'],'prepared')
        wire.need_login=False
        self.assertEqual(engine.send(plan['operation_id'],plan['plan_hash'])['state'],'sent')
    def test_logout_invalidates_pending_public_send_and_clears_both_services(self):
        engine=self.engine();plan=self.plan(engine,mode='public');a=auth.Auth(self.home)
        state.Vault(self.home).save({'epoch':0,'state':{'cookies':[{'name':'synthetic','value':'secret'}],'origins':[]}})
        a.logout();self.assertFalse(a.status()['saved_session'])
        with self.assertRaisesRegex(ValueError,'ACCOUNT_CHANGED'):engine.send(plan['operation_id'],plan['plan_hash'])
    def test_auto_only_falls_back_on_network_failure(self):
        wire=FakeHTTP();engine=self.engine(wire)
        def probe(channel,mode):
            if mode=='lan':raise http.NetworkUnavailable('network')
            return {'status':'ok','accounts':1}
        wire.probe=probe;self.assertEqual(engine.resolve('mail','auto')[0],'public')
        wire.probe=lambda *args:(_ for _ in ()).throw(ValueError('protocol mismatch'))
        with self.assertRaisesRegex(ValueError,'protocol mismatch'):engine.resolve('mail','auto')
    def test_sms_query_is_readonly_uses_one_probe_and_returns_background_time(self):
        wire=FakeHTTP();engine=self.engine(wire);result=engine.list_sms(phone='1234')
        self.assertEqual(len(result['messages']),1);self.assertTrue(result['read_only']);self.assertEqual(result['updated_at'],'2026-01-01 00:00:00')
        self.assertNotIn('service_side_effects',result);self.assertEqual(wire.calls,[('probe','sms','lan')])
        spec=importlib.util.spec_from_file_location('robot_entry',PLUGIN/'main.py');entry=importlib.util.module_from_spec(spec);spec.loader.exec_module(entry)
        query=next(x for x in entry.tools() if x['name']=='list_sms');self.assertTrue(query['annotations']['readOnlyHint']);self.assertFalse(query['annotations']['destructiveHint']);self.assertTrue(query['annotations']['idempotentHint'])
        status=engine.status(channel='sms',mode='lan');self.assertNotIn('synthetic',json.dumps(status));self.assertNotIn('messages',status['api'])
    def test_validation_rejects_implicit_recipient_and_attachment_overflow(self):
        engine=self.engine()
        with self.assertRaisesRegex(ValueError,'recipients'):engine.prepare('mail','test-1234',[],'text')
        with self.assertRaisesRegex(ValueError,'exactly one'):engine.prepare('sms','test-1234',['1234','5678'],'text')
        with self.assertRaisesRegex(ValueError,'subject'):engine.prepare('mail','test-1234',['a@example.test'],'text',subject='x\nBcc: bad')
        file=self.home/'big';file.write_bytes(b'0'*(20*1024*1024+1))
        with self.assertRaisesRegex(ValueError,'20 MiB'):self.plan(engine,attachments=[str(file)])
    def test_existing_login_is_reused_and_pending_window_deduplicated(self):
        wire=FakeHTTP();a=auth.Auth(self.home,wire);self.assertFalse(a.open('mail')['opened'])
        wire.need_login=True
        state.atomic(self.home/'login.json',{'state':'pending','channel':'mail','started':time.time()})
        with patch.object(auth,'node',return_value='node'),patch.object(auth,'executable',return_value='chrome'),patch.object(auth.subprocess,'Popen') as popen:
            result=a.open('sms');self.assertTrue(result['login_pending']);popen.assert_not_called()
    def test_session_cipher_failure_does_not_reset_or_trigger_login(self):
        path=self.home/'session.dpapi';path.write_bytes(b'corrupt')
        with self.assertRaises((ValueError,UnicodeError)):auth.Auth(self.home).status()
        self.assertEqual(path.read_bytes(),b'corrupt')
    def test_cancelled_worker_cannot_restore_old_login(self):
        state.atomic(self.home/'login.json',{'state':'pending','id':'test-login','epoch':0,'channel':'mail'})
        home=self.home
        class Process:
            returncode=0
            def communicate(self,*args,**kwargs):
                auth.Auth(home).logout()
                return json.dumps({'state':{'cookies':[{'name':'old','value':'must-not-return'}],'origins':[]},'user_agent':'synthetic'}).encode(),b''
        with patch.object(auth,'node',return_value='node'),patch.object(auth,'executable',return_value='chrome'),patch.object(auth.subprocess,'Popen',return_value=Process()):
            auth.worker(self.home,'mail','test-login')
        self.assertEqual(state.Vault(self.home).load()['epoch'],1)
        self.assertFalse(auth.Auth(self.home).status()['saved_session'])
        self.assertEqual(auth.pending(self.home)['state'],'cancelled')

class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.home=Path(self.temp.name);self.received=[];self.redirect=None
        test=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                test.received.append(('GET',self.path,self.headers, b''));body=b'{"status":"ok","accounts":1}'
                if self.path=='/api/traffic':self.send_response(503);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(b'{"success":false,"error":"waiting for background update"}');return
                if self.path=='/api/sms':body=b'{"count":0,"messages":[],"updated_at":"service-time"}'
                self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(body)
            def do_POST(self):
                data=self.rfile.read(int(self.headers.get('Content-Length',0)));test.received.append(('POST',self.path,self.headers,data))
                if test.redirect:
                    self.send_response(test.redirect);self.send_header('Location','/must-not-follow');self.end_headers();return
                self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(b'{"success":true}')
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=self.server.serve_forever,daemon=True).start()
        origin='http://127.0.0.1:'+str(self.server.server_port)
        self.endpoints=patch.dict(http.ENDPOINTS,{c:{'lan':origin,'public':origin} for c in ('mail','sms')});self.endpoints.start()
    def tearDown(self):self.server.shutdown();self.server.server_close();self.endpoints.stop();self.temp.cleanup()
    def test_actual_http_mutation_never_follows_any_redirect(self):
        for status in (301,302,303,307,308):
            self.redirect=status;self.received.clear()
            with self.assertRaises(http.LoginRequired):http.HTTP(self.home).request('mail','public','/api/send','POST',{'body':'synthetic'},'same-id')
            self.assertEqual(len(self.received),1);self.assertEqual(self.received[0][0],'POST')
        with self.assertRaisesRegex(ValueError,'UNEXPECTED_LAN_AUTH') as error:http.HTTP(self.home).request('mail','lan','/api/send','POST',{'body':'synthetic'},'same-id')
        self.assertNotIsInstance(error.exception,http.LoginRequired)
    def test_exact_body_query_header_and_no_unrelated_paths(self):
        value={'phone':'1234','content':'synthetic','request_id':'same-id'}
        status,_=http.HTTP(self.home).request('mail','lan','/api/send','POST',value,'same-id')
        self.assertEqual(status,200);record=self.received[0]
        self.assertEqual(record[1],'/api/send?request_id=same-id');self.assertEqual(record[2]['Idempotency-Key'],'same-id');self.assertEqual(json.loads(record[3]),value)
        with self.assertRaisesRegex(ValueError,'Unsupported API'):http.HTTP(self.home).request('mail','lan','/_web/settings')
        jar=http.cookiejar({'cookies':[{'name':'readable','value':'synthetic','domain':'example.test','httpOnly':False,'sameSite':'None'},{'name':'private','value':'synthetic','domain':'example.test','httpOnly':True,'sameSite':'Strict'}]})
        attrs={cookie.name:cookie.has_nonstandard_attr('HttpOnly') for cookie in jar}
        self.assertEqual(attrs,{'readable':False,'private':True})
        self.assertEqual({c.name:c.get_nonstandard_attr('SameSite') for c in jar},{'readable':'None','private':'Strict'})
    def test_empty_sms_history_does_not_wait_for_traffic_warmup(self):
        engine=Engine(self.home)
        listed=engine.list_sms(mode='lan');self.assertEqual(listed['messages'],[]);self.assertEqual(listed['updated_at'],'service-time')
        self.assertEqual([(r[0],r[1]) for r in self.received],[('GET','/api/sms')])
        self.received.clear();status=engine.status('sms','lan');self.assertTrue(status['reachable']);self.assertEqual(status['api']['count'],0)
        self.assertEqual([(r[0],r[1]) for r in self.received],[('GET','/api/sms')])
    @unittest.skipUnless(os.name=='nt','send payloads use current-user DPAPI')
    def test_sms_send_not_blocked_by_traffic_warmup_and_keeps_id(self):
        engine=Engine(self.home);plan=engine.prepare('sms','warmup-test-001',['1234'],'synthetic',mode='lan')
        result=engine.send(plan['operation_id'],plan['plan_hash']);self.assertEqual(result['state'],'sent')
        self.assertEqual([(r[0],r[1].split('?')[0]) for r in self.received],[('GET','/api/sms'),('POST','/api/send')])
        self.assertEqual(json.loads(self.received[1][3])['request_id'],'robot-warmup-test-001')
        engine.send(plan['operation_id'],plan['plan_hash']);self.assertEqual(sum(r[0]=='POST' for r in self.received),1)
    def test_sms_probe_rejects_old_traffic_or_invalid_history_payload(self):
        for bad in ({'CurrentMonthTotalBytes':0},{'count':True,'messages':[]},{'count':0,'messages':None},{'count':-1,'messages':[]}):self.assertFalse(http.valid_probe('sms',bad))
        self.assertTrue(http.valid_probe('sms',{'count':0,'messages':[]}))
    @unittest.skipUnless(os.name=='nt','send payloads use current-user DPAPI')
    def test_independent_processes_do_not_duplicate_effect(self):
        engine=Engine(self.home);plan=engine.prepare('mail','cross-process-001',['owner@example.test'],'synthetic',mode='lan')
        script='''import json,sys
sys.path.insert(0,sys.argv[1])
from messages import http
from messages.engine import Engine
http.ENDPOINTS['mail']['lan']=sys.argv[2]
try:result=Engine(sys.argv[3]).send(sys.argv[4],sys.argv[5])
except ValueError as error:result={'state':'busy','error':str(error)}
print(json.dumps({'state':result['state']}))
'''
        args=[sys.executable,'-X','utf8','-B','-c',script,str(PLUGIN),http.ENDPOINTS['mail']['lan'],str(self.home),plan['operation_id'],plan['plan_hash']]
        children=[subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for _ in range(2)]
        values=[]
        for child in children:
            out,err=child.communicate(timeout=20);self.assertEqual(child.returncode,0,err);values.append(json.loads(out)['state'])
        self.assertIn('sent',values);self.assertEqual(sum(x[0]=='POST' for x in self.received),1)

class ProtocolTests(unittest.TestCase):
    def test_stdio_busy_send_reports_status_guidance_from_other_process(self):
        with tempfile.TemporaryDirectory() as directory:
            request={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'send_message','arguments':{'operation_id':'synthetic','plan_hash':'synthetic'}}}
            def call():
                process=subprocess.run([sys.executable,'-X','utf8','-B',str(PLUGIN/'main.py'),'--home',directory,'mcp'],input=json.dumps(request)+'\n',capture_output=True,text=True,timeout=15)
                self.assertEqual(process.returncode,0,process.stderr)
                return json.loads(process.stdout)['result']
            with state.lock(directory,'send'):
                result=call()
                self.assertTrue(result['isError'])
                self.assertEqual(result['content'][0]['text'],'BUSY: another operation is running; inspect status before retrying')
            self.assertEqual(call()['content'][0]['text'],'Unknown operation_id')
    @unittest.skipUnless(os.name=='nt','current-user DPAPI requires Windows')
    def test_current_user_dpapi_is_encrypted_and_shared(self):
        with tempfile.TemporaryDirectory() as directory:
            value={'epoch':3,'state':{'cookies':[{'name':'test','value':'synthetic-auth-token'}],'origins':[]}}
            state.Vault(directory).save(value)
            self.assertNotIn(b'synthetic-auth-token',(Path(directory)/'session.dpapi').read_bytes())
            self.assertEqual(state.Vault(directory).load(),value)
            self.assertTrue(auth.Auth(directory).status()['saved_session'])
    def test_real_chromium_sso_and_valid_session_reuse(self):
        spec=importlib.util.spec_from_file_location('robot_fixture_browser',ROOT/'services/chaoxing-browser/browser.py');bridge=importlib.util.module_from_spec(spec);spec.loader.exec_module(bridge)
        with tempfile.TemporaryDirectory() as directory:
            browser=bridge.Browser(Path(directory))
            # Windows exercises the standard application discovery. POSIX
            # runs the same real headless login fixture with a system browser
            # exposed through the application's existing explicit override.
            executable=os.environ.get('ROBOT_MESSAGES_BROWSER')
            if not executable and os.name!='nt':
                executable=next((path for name in ('google-chrome','google-chrome-stable','chromium','chromium-browser','microsoft-edge') if (path:=shutil.which(name))),None)
            if executable:
                with fixture_env({'ROBOT_MESSAGES_BROWSER':executable}):selected=auth.executable()
            else:
                try:selected=auth.executable()
                except ValueError as error:self.skipTest(f'Real Chromium SSO fixture unavailable: {error}')
            try:node=auth.node()
            except ValueError as error:
                if os.environ.get('ROBOT_MESSAGES_NODE'):raise
                self.skipTest(f'Real Chromium SSO fixture unavailable: {error}')
            process=subprocess.run([node,str(ROOT/'tests/fixtures/robot-sso.cjs'),str(browser.package()),selected],capture_output=True,text=True,timeout=45)
            self.assertEqual(process.returncode,0,process.stderr)
            result=json.loads(process.stdout);self.assertTrue(result['reused_without_login']);self.assertEqual(result['posts'],0)
    def test_stdio_handshake_discovery_and_harmless_session_status(self):
        with tempfile.TemporaryDirectory() as directory:
            requests=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-11-25'}},{'jsonrpc':'2.0','id':2,'method':'tools/list'},{'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'session_status','arguments':{}}}]
            process=subprocess.run([sys.executable,'-X','utf8','-B',str(PLUGIN/'main.py'),'--home',directory,'mcp'],input=''.join(json.dumps(v)+'\n' for v in requests),text=True,capture_output=True,timeout=15)
            self.assertEqual(process.returncode,0,process.stderr);rows=[json.loads(x) for x in process.stdout.splitlines()]
            self.assertEqual(rows[0]['result']['serverInfo']['version'],json.loads((PLUGIN/'plugin.json').read_text(encoding='utf-8'))['version']);self.assertEqual(len(rows[1]['result']['tools']),9)
            self.assertFalse(json.loads(rows[2]['result']['content'][0]['text'])['saved_session'])
            self.assertFalse((Path(directory)/'session.dpapi').exists())
