from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import importlib.util,json,os,queue,subprocess,sys,tempfile,threading,unittest
from unittest.mock import patch, Mock, call

ROOT=Path(__file__).resolve().parents[1]
PLUGIN=ROOT/'plugins/windows-cowork'
sys.path.insert(0,str(PLUGIN))
from cowork.state import State,protect
from cowork.engine import Engine
from cowork.backend import Backend,BackendError
from cowork import chromium

def codec(data,decrypt=False):return bytes(v^123 for v in data)

class StateTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.clock=[1000]
  self.store=State(Path(self.tmp.name),codec=codec,clock=lambda:self.clock[0]);self.a=self.session();self.b=self.session()
 def session(self):
  ticket=self.store.ticket('owner')['session_ticket'];r=self.store.create(ticket,'create','owner');return r['session_id'],r['session_key']
 def window(self,cap,identity='one',group='group'):
  row={'identity':identity,'group_identity':group,'hwnd':1,'pid':9,'process_start':4,'desktop':'Default','class':'fixture','title':'fixture'}
  return self.store.discover(*cap,[row])[0]['window_ref']
 def lease(self,cap):return self.store.claim(*cap,self.window(cap))['window_lease']
 def test_default_taskbar_mode_and_capability_auth(self):
  self.assertEqual(self.store.session(*self.a)['mode'],'shared')
  with self.assertRaisesRegex(ValueError,'SESSION'):self.store.session(self.a[0],self.b[1])
 def test_same_ticket_replay_and_owner_binding(self):
  t=self.store.ticket('owner')['session_ticket'];a=self.store.create(t,'stable','owner')
  self.assertEqual(a,self.store.create(t,'stable','owner'))
  with self.assertRaisesRegex(ValueError,'NOT_OWNED'):self.store.create(t,'stable','other')
  with self.assertRaisesRegex(ValueError,'CONFLICT'):self.store.create(t,'different','owner')
 def test_other_process_and_owned_dialog_group_cannot_steal(self):
  self.lease(self.a);other=State(self.store.home,codec=codec,clock=lambda:self.clock[0])
  ref=self.window(self.b,identity='dialog',group='group')
  with self.assertRaisesRegex(ValueError,'WINDOW_BUSY'):other.claim(*self.b,ref)
 def test_browser_owner_survives_release_and_expiry_across_brokers(self):
  other=State(self.store.home,codec=codec,clock=lambda:self.clock[0])
  self.store.reserve_browser(*self.a,'group')
  for stage in ('before-claim','expired','released'):
   if stage=='expired':
    lease=self.lease(self.a)
    self.clock[0]+=901
   if stage=='released':self.store.release(*self.a,lease)
   with self.subTest(stage=stage),self.assertRaisesRegex(ValueError,'WINDOW_BUSY'):
    other.claim(*self.b,self.window(self.b,identity='dialog'))
  self.assertEqual(other.browser_groups(*self.a),{'group'})
  with self.assertRaisesRegex(ValueError,'BROWSER_WINDOWS_REMAIN'):self.store.close(*self.a)
  engine=Engine(self.store.home,backend=FakeBackend(),state=other)
  with patch.object(engine.backend,'call',return_value={'windows':[{'group_identity':'group'}]}):
   with self.assertRaisesRegex(ValueError,'BROWSER_WINDOWS_REMAIN'):engine.close_session(*self.a)
  with patch.object(engine.backend,'call',return_value={'windows':[]}):
   self.assertTrue(engine.close_session(*self.a)['closed'])
 def test_browser_cannot_reserve_already_claimed_group(self):
  self.lease(self.b)
  with self.assertRaisesRegex(ValueError,'WINDOW_BUSY'):self.store.reserve_browser(*self.a,'group')
 def test_unknown_action_with_interference_keeps_receipt_and_stops_lease(self):
  lease=self.lease(self.a)
  record,_=self.store.begin(*self.a,'invoke',{'operation':'control'},lease)
  result=self.store.finish(*self.a,record['operation_id'],'unknown',{'interaction':{'possible_interference':True}})
  self.assertEqual(self.store.operation(*self.a,record['operation_id']),result)
  with self.assertRaisesRegex(ValueError,'INTERFERENCE'):self.store.window(*self.a,lease)
  self.assertTrue(self.store.release(*self.a,lease)['released'])
 def test_cross_conversation_window_release_and_snapshot(self):
  lease=self.lease(self.a)
  with self.assertRaises(ValueError):self.store.release(*self.b,lease)
  snap=self.store.snapshot(*self.a,lease,[{'name':'x','patterns':['set_value'],'locator':{'kind':'fixture'}}])
  with self.assertRaises(ValueError):self.store.element(*self.b,lease,snap['snapshot_id'],snap['elements'][0]['element_id'])
 def test_snapshot_expiration(self):
  lease=self.lease(self.a);snap=self.store.snapshot(*self.a,lease,[{'name':'x','patterns':[],'locator':{}}]);self.clock[0]+=121
  with self.assertRaises(ValueError):self.store.element(*self.a,lease,snap['snapshot_id'],snap['elements'][0]['element_id'])
 def test_cross_process_parallel_claim_one_winner(self):
  refs=[self.window(self.a),self.window(self.b)]
  def claim(index):
   try:return State(self.store.home,codec=codec,clock=lambda:self.clock[0]).claim(*(self.a if index==0 else self.b),refs[index])
   except ValueError:return None
  with ThreadPoolExecutor(2) as pool:result=list(pool.map(claim,range(2)))
  self.assertEqual(sum(r is not None for r in result),1)
 def test_request_conflict_and_unknown_not_replayed(self):
  lease=self.lease(self.a);intent={'op':'set','value':'one'}
  op,send=self.store.begin(*self.a,'request',intent,lease);self.assertTrue(send)
  with self.assertRaisesRegex(ValueError,'RUNNING'):self.store.begin(*self.a,'other',intent,lease)
  done=self.store.finish(*self.a,op['operation_id'],'unknown',{'error':'timeout'})
  self.assertEqual(self.store.begin(*self.a,'request',intent,lease),(done,False))
  with self.assertRaisesRegex(ValueError,'CONFLICT'):self.store.begin(*self.a,'request',{'op':'changed'},lease)
  with self.assertRaisesRegex(ValueError,'UNKNOWN_OPERATION'):self.store.begin(*self.a,'new-id',intent,lease)
 def test_active_work_not_released_or_closed(self):
  lease=self.lease(self.a);self.store.begin(*self.a,'running',{'op':'write'},lease)
  with self.assertRaisesRegex(ValueError,'RUNNING'):self.store.release(*self.a,lease)
  with self.assertRaisesRegex(ValueError,'REMAIN'):self.store.close(*self.a)
 def test_receipts_not_plaintext_in_database(self):
  lease=self.lease(self.a);op,_=self.store.begin(*self.a,'write',{'value':'private marker'},lease)
  self.store.finish(*self.a,op['operation_id'],'completed',{'value':'sensitive-fixture-marker'})
  self.assertNotIn(b'sensitive-fixture-marker',(self.store.home/'broker.sqlite3').read_bytes())

class FakeDesktop:
 def ensure(self,s):return 'Default'
 def release(self,s):pass
class FakeBackend:
 def __init__(self):self.desktops=FakeDesktop();self.calls=[]
 def call(self,session,op,**kwargs):
  self.calls.append(op)
  if op=='processes':return {'running_count':0 if self.calls.count('launch')==0 else 1}
  return {'pid':42,'interaction':{'possible_interference':False}}
 def close(self):pass

class BrowserTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.backend=Backend(Path(self.tmp.name))
  environment=patch.dict(os.environ,{'PROGRAMFILES':r'C:\Program Files'})
  environment.start();self.addCleanup(environment.stop)
  self.exe=r'C:\Program Files\Microsoft\Edge\Application\msedge.exe'
  self.session={'id':'one','mode':'shared'}
  self.target={'identity':'tab','group_identity':'group','class':'Chrome_WidgetWin_1','pid':42,
               'executable':self.exe,'taskbar_eligible':True,'enabled':True,'minimized':False,
               'access':{'status':'available'},'interaction':{}}
  self.window=Mock(identity='tab',blocked=False,writes_blocked=False,lock=threading.Lock())
  self.window.process.poll.return_value=None
  self.backend.browsers['one','tab']=self.window
  self.invoke={'target':self.target,'node':{'locator':{'kind':'chromium-page'}},'action':'invoke'}
 def test_only_standard_fresh_shared_http_browser(self):
  from urllib.parse import urlunsplit
  userinfo_url=urlunsplit(('https','fixture-user@example.invalid','','',''))
  for url in ('https://example.invalid/path','http://127.0.0.1:8080/'):
   chromium.validate_launch(self.exe,url,'shared',[],None)
  for url in ('file:///C:/data','edge://settings','chrome://extensions','data:text/html,hi',
              userinfo_url,'https://example.invalid:65536',r'https://host\page',
              ' https://example.invalid','https:///a','http://[invalid'):
   with self.subTest(url=url),self.assertRaisesRegex(ValueError,'HTTP_URL'):
    chromium.validate_launch(self.exe,url,'shared',[],None)
  for exe,mode,args,cwd in [(self.exe,'private',[],None),(r'C:\other\msedge.exe','shared',[],None),
                            (self.exe,'shared',['--profile-directory=Default'],None),(self.exe,'shared',[],'folder')]:
   with self.assertRaisesRegex(ValueError,'UNSUPPORTED'):
    chromium.validate_launch(exe,'https://example.invalid',mode,args,cwd)
 def test_driver_integrity_and_unavailable_runtime(self):
  with patch.object(chromium,'PLAYWRIGHT','0'*64):
   with self.assertRaisesRegex(BackendError,'BROWSER_DRIVER_UNAVAILABLE'):
    chromium.driver(Path(self.tmp.name))
  self.assertFalse(any(Path(self.tmp.name).iterdir()))
  with patch.dict(os.environ,{'ISOLATED_BROWSER_NODE':'relative/node.exe'}):
   with self.assertRaisesRegex(BackendError,'BROWSER_NODE_REQUIRED'):chromium.node_runtime()
  with patch.dict(os.environ,{'ISOLATED_BROWSER_NODE':r'C:\runtime\node.exe'}),patch.object(chromium,'plain') as path,patch.object(subprocess,'run') as run:
   path.return_value.is_file.return_value=True
   run.return_value=Mock(returncode=0,stdout=b'v18.0.0')
   with self.assertRaisesRegex(BackendError,'BROWSER_NODE_VERSION'):chromium.node_runtime()
   run.return_value=Mock(returncode=0,stdout=b'v20.10.4\n')
   self.assertIs(chromium.node_runtime(),path.return_value)
   self.assertNotIn('NODE_OPTIONS',run.call_args.kwargs['env'])
 def test_unmanaged_or_other_session_cannot_use_browser_actions(self):
  with patch.object(self.backend,'native_call') as native:
   for session in ({**self.session,'id':'other'},{**self.session,'mode':'private'}):
    with self.assertRaisesRegex(BackendError,'NOT_OWNED|UNSUPPORTED'):self.backend.call(session,'action',**self.invoke)
   for opt in ({'action':'toggle'},{'request_elevation':True}):
    with self.assertRaisesRegex(BackendError,'UNSUPPORTED|ELEVATION'):
     self.backend.call(self.session,'action',**{**self.invoke,**opt})
   native.assert_not_called();self.window.request.assert_not_called()
 def test_browser_validates_actual_window_before_dispatch(self):
  for change,code in [({'minimized':True},'MINIMIZED'),({'identity':'new'},'WINDOW_CHANGED'),
                      ({'enabled':False},'WINDOW_CHANGED'),({'executable':r'C:\other.exe'},'WINDOW_CHANGED')]:
   with patch.object(self.backend,'native_call',return_value={**self.target,**change}) as validate:
    with self.assertRaisesRegex(BackendError,code):self.backend.call(self.session,'action',**self.invoke)
    validate.assert_called_once_with(self.session,'validate',target=self.target,write='yes')
  with patch.object(self.backend,'native_call',side_effect=BackendError('USER_ACTIVE_WINDOW')):
   with self.assertRaisesRegex(BackendError,'USER_ACTIVE_WINDOW'):self.backend.call(self.session,'action',**self.invoke)
  self.window.request.assert_not_called()
 def test_browser_snapshot_auto_and_capture_path_checks(self):
  with patch.object(self.backend,'native_call',return_value=self.target),patch.object(self.backend,'uia_call') as uia:
   self.window.request.return_value={'nodes':[]}
   self.backend.call(self.session,'snapshot',target=self.target,backend='auto',max_nodes=20)
   self.window.request.assert_called_once_with('snapshot',maximum=20)
   uia.assert_not_called()
   with self.assertRaisesRegex(BackendError,'OUTPUT_INVALID'):
    self.backend.call(self.session,'capture',target=self.target,output=str(Path(self.tmp.name)/'unrelated.png'))
   self.assertEqual(self.window.request.call_count,1)
 def test_unknown_response_allows_readback_but_no_new_click(self):
  window=chromium.BrowserWindow.__new__(chromium.BrowserWindow)
  window.process=Mock();window.process.poll.return_value=None
  window.blocked=window.writes_blocked=False;window.replies=queue.Queue()
  window.replies.put({'op':'invoke','error':'BROWSER_OPERATION_FAILED','uncertain':True})
  window.replies.put({'op':'snapshot','result':{'nodes':[{'patterns':['invoke']}]}})
  window.lock=threading.Lock();window.identity='tab'
  self.backend.browsers['one','tab']=window
  with patch.object(chromium,'observation',return_value={'foreground':2,'input':1,'cursor':(0,0),'desktop':'Default'}),patch.object(self.backend,'native_call',return_value=self.target):
   with self.assertRaises(BackendError) as unknown:self.backend.call(self.session,'action',**self.invoke)
   self.assertTrue(unknown.exception.may_have_run)
   checked=self.backend.call(self.session,'snapshot',target=self.target,backend='browser',max_nodes=1)
   self.assertEqual(checked['nodes'][0]['patterns'],[])
   with self.assertRaisesRegex(BackendError,'RESULT_UNKNOWN'):self.backend.call(self.session,'action',**self.invoke)
   self.assertEqual(window.process.stdin.write.call_count,2)

@unittest.skipUnless(os.name=='nt' and os.environ.get('WINDOWS_COWORK_BROWSER_TEST') in ('edge','chrome'),
                     'Opt in to an independent desktop browser with WINDOWS_COWORK_BROWSER_TEST=edge or chrome')
class BrowserIntegrationTests(unittest.TestCase):
 def test_background_page_guarded_click_and_viewport(self):
  import time,uuid
  from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
  edge=os.environ['WINDOWS_COWORK_BROWSER_TEST']=='edge'
  relative='Microsoft/Edge/Application/msedge.exe' if edge else 'Google/Chrome/Application/chrome.exe'
  exe=next((Path(os.environ[k])/relative for k in ('PROGRAMFILES','PROGRAMFILES(X86)','LOCALAPPDATA')
            if os.environ.get(k) and (Path(os.environ[k])/relative).is_file()),None)
  self.assertIsNotNone(exe)
  label=uuid.uuid4().hex
  root='/'+label
  change,changed,clicked=(threading.Event() for _ in range(3))
  requests=[]
  class Page(BaseHTTPRequestHandler):
   def log_message(self,*args):pass
   def do_GET(self):
    if self.path==root:
     data=('''<!doctype html><meta charset="utf-8"><title>'''+label+'''</title>
       <button id="ok">测试操作</button><output>0</output><button disabled>Disabled</button>
       <a href="?mark=private-fixture" id="link">Link</a><button id="gone">Old</button>
       <a href="/new" target="_blank">Popup</a><a href="/save" download>Save</a>
       <form method="post" action="/first"><button>Submit</button><button formtarget="_blank">New</button></form>
       <script>
       document.querySelector('#ok').onclick=()=>{
         document.querySelector('output').textContent++;
         fetch(location.pathname+'/clicked',{method:'POST'});
       };
       fetch(location.pathname+'/change').then(()=>{
         document.querySelector('#link').href='/changed-link';
         document.querySelector('form').action='/changed-form';
         const old=document.querySelector('#gone');old.replaceWith(old.cloneNode(true));
         return fetch(location.pathname+'/changed');
       });
       </script>''').encode()
     self.send_response(200);self.send_header('Content-Type','text/html;charset=utf-8')
     self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data);return
    if self.path==root+'/change':change.wait(15)
    elif self.path==root+'/changed':changed.set()
    elif self.path!='/favicon.ico':requests.append(self.path)
    self.send_response(204);self.end_headers()
   def do_POST(self):
    requests.append(self.path)
    if self.path==root+'/clicked':clicked.set()
    self.send_response(204);self.end_headers()
  with tempfile.TemporaryDirectory() as tmp,ThreadingHTTPServer(('127.0.0.1',0),Page) as server:
   threading.Thread(target=server.serve_forever,daemon=True).start()
   engine=Engine(tmp)
   def new():
    record=engine.new_session(engine.prepare_session()['session_ticket'],'create')
    return (record['session_id'],record['session_key'])
   try:
    cap=new();other=new()
    opts={'executable':str(exe),'browser_url':'http://127.0.0.1:'+str(server.server_port)+root}
    launch=engine.launch_app(*cap,'launch',**opts)
    self.assertEqual(launch['state'],'completed')
    self.assertTrue(launch['result']['page_ready'])
    self.assertEqual(engine.launch_app(*cap,'launch',**opts),launch)
    def matches(user):
     rows=engine.list_windows(*user)
     self.assertFalse(rows['interaction']['possible_interference'])
     return [r['window_ref'] for r in rows['windows'] if r['pid']==launch['result']['pid'] and label in r['title']]
    with self.assertRaisesRegex(ValueError,'WINDOW_BUSY'):engine.claim_window(*other,matches(other)[0])
    self.assertTrue(engine.close_session(*other)['closed'])
    with self.assertRaisesRegex(ValueError,'BROWSER_WINDOWS_REMAIN'):engine.close_session(*cap)
    lease=engine.claim_window(*cap,matches(cap)[0])['window_lease']
    window=(*cap,lease)
    first=engine.inspect_window(*window)
    self.assertEqual(first['backend'],'chromium-page')
    self.assertNotIn('private-fixture',json.dumps(first))
    nodes={n['name']:n for n in first['elements']}
    for name in ('Popup','New','Disabled','Save'):self.assertEqual(nodes[name]['patterns'],[])
    def invoke(name,request):
     return engine.control(*window,first['snapshot_id'],nodes[name]['element_id'],request,'invoke')
    change.set()
    self.assertTrue(changed.wait(5))
    for name in ('Submit','Link','Old'):
     refused=invoke(name,'refuse-'+name)
     self.assertEqual((refused['state'],refused['result'].get('error')),('rejected','STALE_ELEMENT'))
    self.assertFalse(requests)
    click=invoke('测试操作','once')
    self.assertEqual(click['state'],'completed')
    self.assertEqual(invoke('测试操作','once'),click)
    self.assertEqual(invoke('测试操作','different')['state'],'rejected')
    self.assertTrue(clicked.wait(5))
    after=engine.inspect_window(*window,backend='browser')
    self.assertIn('1',after['text'])
    self.assertEqual(requests,[root+'/clicked'])
    capture=engine.screenshot(*window,'screen')
    self.assertEqual(capture['state'],'completed')
    self.assertEqual(capture['result']['source'],'browser_viewport')
    self.assertTrue(Path(capture['result']['path']).read_bytes().startswith(b'\x89PNG\r\n\x1a\n'))
    self.assertEqual(engine.close_window(*window,'close')['state'],'completed')
    self.assertTrue(engine.release_window(*window)['released'])
    for _ in range(15):
     if not matches(cap):break
     time.sleep(.2)
    self.assertFalse(matches(cap))
    self.assertTrue(engine.close_session(*cap)['closed'])
   finally:
    change.set()
    engine.shutdown()
    server.shutdown()

class EngineTests(unittest.TestCase):
 def test_cursor_comparison_uses_constant_dpi_and_restores_on_error(self):
  from cowork.uia_worker import read_cursor
  for available in (True,False):
   user=Mock()
   user.SetThreadDpiAwarenessContext.side_effect=[17,23]
   user.GetCursorPos.return_value=available
   if available:self.assertEqual(read_cursor(user),(0,0))
   else:
    with self.assertRaisesRegex(ValueError,'INPUT_OBSERVATION_UNAVAILABLE'):read_cursor(user)
   self.assertEqual(user.SetThreadDpiAwarenessContext.call_args_list,[call(-3),call(17)])
 def test_interrupted_snapshot_blocks_further_use_of_owned_lease(self):
  for signal in ('possible_interference','desktop_changed'):
   with self.subTest(signal=signal),tempfile.TemporaryDirectory() as tmp:
    state=State(Path(tmp),codec=codec);backend=FakeBackend();engine=Engine(tmp,state=state,backend=backend)
    session=engine.new_session(engine.prepare_session()['session_ticket'],'claim')
    cap=(session['session_id'],session['session_key'])
    ref=state.discover(*cap,[{'identity':'fixture','pid':42}])[0]['window_ref']
    lease=engine.claim_window(*cap,ref)['window_lease']
    with patch.object(backend,'call',return_value={'nodes':[],'interaction':{signal:True}}) as call:
     read=engine.inspect_window(*cap,lease)
     self.assertTrue(read['stopped']);self.assertIsNone(read['snapshot_id'])
     with self.assertRaisesRegex(ValueError,'WINDOW_INTERFERENCE'):engine.screenshot(*cap,lease,'no-capture')
     with self.assertRaisesRegex(ValueError,'WINDOW_INTERFERENCE'):engine.inspect_window(*cap,lease)
     with self.assertRaisesRegex(ValueError,'WINDOW_INTERFERENCE'):engine.control(*cap,lease,'snap','node','no-write','invoke')
     self.assertEqual(call.call_count,1)
    self.assertTrue(engine.release_window(*cap,lease)['released'])
    engine.close_session(*cap)
 def test_native_interference_skips_uia_and_failed_uia_signal_is_preserved(self):
  with tempfile.TemporaryDirectory() as tmp:
   backend=Backend(Path(tmp));session={'mode':'shared'}
   warning={'possible_interference':True,'cursor_changed':True}
   with patch.object(backend,'native_call',return_value={'nodes':[],'interaction':warning}),patch.object(backend,'uia_call') as provider:
    self.assertEqual(backend.call(session,'snapshot')['interaction'],warning)
    provider.assert_not_called()
   with patch.object(backend,'native_call',return_value={'nodes':[]}),patch.object(backend,'uia_call',side_effect=BackendError('PROVIDER_ERROR',details=warning)):
    with self.assertRaisesRegex(BackendError,'PROVIDER_ERROR'):backend.call(session,'snapshot')
 @unittest.skipUnless(os.name=='nt','Windows Framework helper')
 def test_deep_runtime_path_build_and_readback(self):
  with tempfile.TemporaryDirectory() as tmp:
   depth=250-len(str(Path(tmp)/'runtime'/('0'*64)/'CoworkWorker.exe'))-1
   if not 1<=depth<=240:self.skipTest('temporary root cannot host the target length')
   backend=Backend(Path(tmp)/('r'*depth))
   try:
    helper,expected=backend.helper(with_digest=True)
    self.assertEqual((helper,expected),backend.helper(with_digest=True))
    self.assertLessEqual(len(str(helper)),240)
    self.assertEqual(len(json.loads((helper.parent/'ready.json').read_text())['source']),64)
    self.assertIn('running_count',backend.call({'mode':'shared','desktop':'Default'},'processes',executable=str(helper)))
    self.assertTrue(helper.is_file())
   finally:backend.close()
 def test_launch_stable_receipt_precedes_changed_running_process_state(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);exe=root/'fixture.exe';exe.write_bytes(b'not executable; mocked backend')
   backend=FakeBackend();engine=Engine(root/'home',backend=backend,state=State(root/'home',codec=codec))
   s=engine.new_session(engine.prepare_session()['session_ticket'],'create');cap={k:s[k] for k in ('session_id','session_key')}
   first=engine.launch_app(**cap,request_id='launch',executable=str(exe));second=engine.launch_app(**cap,request_id='launch',executable=str(exe))
   self.assertEqual(first,second);self.assertEqual(backend.calls,['processes','launch']);self.assertEqual(s['mode'],'shared')
 def test_shared_uia_write_rejected_before_any_process_or_input(self):
  with tempfile.TemporaryDirectory() as tmp:
   backend=Backend(Path(tmp))
   with patch.object(backend,'uia_call',side_effect=AssertionError('must not call provider')):
    with self.assertRaisesRegex(BackendError,'SHARED_UIA_WRITE_UNSAFE'):backend.call({'mode':'shared'},'action',node={'locator':{'kind':'windows-mcp-uia'}})
 def test_health_and_mcp_discovery_do_not_create_home_or_compile(self):
  with tempfile.TemporaryDirectory() as tmp:
   home=Path(tmp)/'uncreated';messages=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-11-25'}},{'jsonrpc':'2.0','id':2,'method':'tools/list'},{'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'health','arguments':{}}}]
   result=subprocess.run([sys.executable,'-B',str(PLUGIN/'main.py'),'--home',str(home),'--stdio'],input=('\n'.join(map(json.dumps,messages))+'\n').encode('utf-8'),capture_output=True,timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
   self.assertEqual(result.returncode,0,result.stderr);self.assertFalse(home.exists());responses={r['id']:r for r in map(json.loads,result.stdout.splitlines())}
   self.assertEqual(len(responses[2]['result']['tools']),17)
   names={r['name'] for r in responses[2]['result']['tools']};self.assertTrue({'launch_app','find_apps','claim_window','control','window_state'}<=names)
   health=json.loads(responses[3]['result']['content'][0]['text']);self.assertFalse(health['physical_input_supported']);self.assertFalse(health['plugin_confirmation_required'])
 @unittest.skipUnless(os.name=='nt','Windows DPAPI')
 def test_real_dpapi_credential_roundtrip(self):
  raw=b'fixture capability and readback';encrypted=protect(raw);self.assertNotIn(raw,encrypted);self.assertEqual(protect(encrypted,True),raw)


class McpStdioTests(unittest.TestCase):
    def test_utf8_messages_and_invalid_bytes_are_framed_independently(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'uncreated'
            env = {**os.environ, 'PYTHONIOENCODING': 'gbk', 'PYTHONUTF8': '0'}
            ident = '中文请求😀'
            ping = {'jsonrpc': '2.0', 'id': ident, 'method': 'ping'}
            following = {'jsonrpc': '2.0', 'id': 2, 'method': 'ping'}
            fixture_secret = b'private-fixture-marker'
            payload = (
                (json.dumps(ping, ensure_ascii=False) + '\n').encode('utf-8')
                + b'\xff' + fixture_secret + b'\n'
                + (json.dumps(following) + '\r\n').encode('utf-8')
            )
            args = [sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(home), '--stdio']
            result = subprocess.run(
                args, input=payload, capture_output=True, env=env, timeout=15,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            self.assertEqual(result.returncode, 0)
            self.assertFalse(bool(result.stderr))
            self.assertFalse(home.exists())
            self.assertTrue(result.stdout.endswith(b'\n'))
            self.assertNotIn(b'\r', result.stdout)
            self.assertNotIn(fixture_secret, result.stdout)
            self.assertNotIn(fixture_secret, result.stderr)
            responses = {r['id']: r for r in map(json.loads, result.stdout.decode('utf-8').splitlines())}
            self.assertEqual(responses[ident]['result'], {})
            self.assertEqual(responses[None]['error']['code'], -32700)
            self.assertEqual(responses[2]['result'], {})

    @unittest.skipUnless(os.name == 'nt', 'Real Windows DPAPI and shared desktop')
    def test_real_mcp_chinese_session_in_default_and_legacy_codepages(self):
        for encoding in (None, 'utf-8', 'gbk'):
            with self.subTest(encoding=encoding), tempfile.TemporaryDirectory() as tmp:
                env = os.environ.copy()
                if encoding is not None:
                    env.update(PYTHONIOENCODING=encoding, PYTHONUTF8='0')
                args = [sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', tmp, '--stdio']
                with subprocess.Popen(
                    args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    env=env, creationflags=subprocess.CREATE_NO_WINDOW,
                ) as process:
                    lines = queue.Queue()

                    def read_lines():
                        for line in process.stdout:
                            lines.put(line)
                        lines.put(b'')

                    reader = threading.Thread(target=read_lines, daemon=True)
                    reader.start()
                    counter = 0

                    def request(method, params=None, escaped=False):
                        nonlocal counter
                        counter += 1
                        message = {'jsonrpc': '2.0', 'id': counter, 'method': method}
                        if params is not None:
                            message['params'] = params
                        process.stdin.write((json.dumps(message, ensure_ascii=escaped) + '\n').encode('utf-8'))
                        process.stdin.flush()
                        raw = lines.get(timeout=15)
                        self.assertTrue(bool(raw), 'MCP process closed its response stream')
                        self.assertTrue(raw.endswith(b'\n'))
                        response = json.loads(raw.decode('utf-8'))
                        self.assertEqual(response['id'], counter)
                        return response['result']

                    def call(name, arguments, escaped=False):
                        result = request('tools/call', {'name': name, 'arguments': arguments}, escaped)
                        self.assertFalse(result.get('isError', False), f'{name} returned an MCP tool error')
                        return json.loads(result['content'][0]['text'])

                    try:
                        initialized = request('initialize', {'protocolVersion': '2025-11-25'})
                        self.assertEqual(initialized['serverInfo']['name'], 'windows-cowork')
                        for escaped, label in ((False, '中文设置标签'), (True, '中文设置标签😀')):
                            ticket = call('prepare_session', {})['session_ticket']
                            session = call('new_session', {
                                'session_ticket': ticket,
                                'request_id': f'encoding-fixture-{escaped}',
                                'mode': 'shared',
                                'label': label,
                            }, escaped)
                            self.assertEqual(session['label'], label)
                            cap = {key: session[key] for key in ('session_id', 'session_key')}
                            status = call('session_status', cap)
                            self.assertEqual(status['state'], 'open')
                            self.assertEqual(status['leases'], [])
                            self.assertEqual(call('close_session', cap), {'closed': True, 'applications_terminated': False})
                            self.assertEqual(call('session_status', cap)['state'], 'closed')
                    finally:
                        process.stdin.close()
                        try:
                            process.wait(timeout=15)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=5)
                            self.fail('MCP process did not shut down after stdin EOF')
                        reader.join(timeout=2)
                    self.assertEqual(process.returncode, 0)
                    self.assertFalse(bool(process.stderr.read()))


if __name__=='__main__':unittest.main()
