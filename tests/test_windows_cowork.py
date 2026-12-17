from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import importlib.util,json,os,subprocess,sys,tempfile,unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
PLUGIN=ROOT/'plugins/windows-cowork'
sys.path.insert(0,str(PLUGIN))
from cowork.state import State,protect
from cowork.engine import Engine
from cowork.backend import Backend,BackendError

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

class EngineTests(unittest.TestCase):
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
   result=subprocess.run([sys.executable,'-B',str(PLUGIN/'main.py'),'--home',str(home),'--stdio'],input='\n'.join(map(json.dumps,messages))+'\n',capture_output=True,text=True,timeout=15)
   self.assertEqual(result.returncode,0,result.stderr);self.assertFalse(home.exists());responses={r['id']:r for r in map(json.loads,result.stdout.splitlines())}
   self.assertEqual(len(responses[2]['result']['tools']),15)
   names={r['name'] for r in responses[2]['result']['tools']};self.assertTrue({'launch_app','claim_window','control'}<=names)
   health=json.loads(responses[3]['result']['content'][0]['text']);self.assertFalse(health['physical_input_supported']);self.assertFalse(health['plugin_confirmation_required'])
 @unittest.skipUnless(os.name=='nt','Windows DPAPI')
 def test_real_dpapi_credential_roundtrip(self):
  raw=b'fixture capability and readback';encrypted=protect(raw);self.assertNotIn(raw,encrypted);self.assertEqual(protect(encrypted,True),raw)

if __name__=='__main__':unittest.main()
