import base64,copy,io,json,os,shutil,subprocess,sys,tempfile,threading,time,unittest
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch,Mock

ROOT=Path(__file__).resolve().parents[1]
PLUGIN=ROOT if (ROOT/'ownerops').is_dir() else ROOT/'plugins/owner-ops'
sys.path.insert(0,str(PLUGIN))
from ownerops.state import DPAPIUnavailable,SSHCommandFailure,Store,Journal,atomic,digest,profile,protect
from ownerops.operations import Ops,command_prefix
from ownerops import transport,frames
import importlib.util
spec=importlib.util.spec_from_file_location('owner_ops_entry',PLUGIN/'main.py');entry=importlib.util.module_from_spec(spec);spec.loader.exec_module(entry)

class OperationsTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.home=Path(self.temp.name)/'ops'
  self.p={'schema_version':1,'devices':{'server':{'host':'192.0.2.10','port':22,'username':'fixture','os':'windows','project_root':r'D:\myproject','credential_ref':'server-ssh'}},'gateway':{'device':'server','host':'127.0.0.1','port':16601,'lan_listener_id':'lan','public_listener_id':'pub'},'policy':{'lan_suffix':'lan.example.test','public_suffix':'home.example.test','public_sso_decisions':{},'allowed_web_origins':['https://www.example.test','https://home.example.test']}}
  atomic(self.home/'inventory.json',self.p);self.ops=Ops(self.home)
  # These remote-operation fixtures substitute the authenticated SSH and
  # gateway transport; supply its matching synthetic saved-account premise.
  # Missing-account and real DPAPI paths have independent tests.
  credentials=patch.object(Store,'load',return_value={'username':'fixture','password':'synthetic-fixture'});credentials.start();self.addCleanup(credentials.stop)
  self.cfg={'auth':{'otp':{'password':'fixture-backup-secret'}},'certificate':{'unchanged':True},'listeners':[{'id':'lan','port':443,'tls':True,'routes':[]},{'id':'pub','port':8088,'tls':True,'routes':[]}]}
  self.sent=0;self.lose_response=False
  def gateway(p,store,method='GET',body=None,operation_id=None):
   if method=='PUT':
    self.assertTrue(operation_id);self.sent+=1;self.cfg=copy.deepcopy(body)
    if self.lose_response:raise TimeoutError('response lost after save')
    return {'success':True}
   return copy.deepcopy(self.cfg)
  self.patch=patch('ownerops.operations.transport.gateway',side_effect=gateway);self.patch.start();self.addCleanup(self.patch.stop)
  if os.name!='nt':
   # Gateway mutation logic and its real OS lock are independently testable.
   # Substitute only the Windows encryption primitive on unsupported hosts;
   # the Windows run retains the real encrypted backup and DPAPI assertions.
   backup_cipher=patch('ownerops.operations.protect',side_effect=lambda data,target:data[::-1]);backup_cipher.start();self.addCleanup(backup_cipher.stop)
 def test_public_sso_missing_stops_before_any_write(self):
  with self.assertRaisesRegex(ValueError,'PUBLIC_SSO_CHOICE_REQUIRED'):self.ops.prepare_gateway('demo','http://192.0.2.11:8000')
  self.assertEqual(self.sent,0)
 def test_pair_preserves_unrelated_config_and_explicit_no_sso(self):
  before=copy.deepcopy(self.cfg)
  preview=self.ops.prepare_gateway('demo','http://192.0.2.11:8000',False)
  self.assertEqual([r['auth_provider'] for r in preview['preview']['changes']],['none','none'])
  result=self.ops.apply(preview['operation_id'],preview['plan_hash'])
  self.assertEqual(result['state'],'completed');self.assertEqual(self.sent,1)
  self.assertEqual(self.cfg['auth'],before['auth']);self.assertEqual(self.cfg['certificate'],before['certificate'])
  backup=(self.home/'backups'/(preview['operation_id']+'.dpapi')).read_bytes()
  if os.name=='nt':
   self.assertNotIn(b'fixture-backup-secret',backup)
   decoded=protect(backup,'backup-'+preview['operation_id'],True)
  else:decoded=backup[::-1]
  self.assertEqual(json.loads(decoded),before)
  self.ops.apply(preview['operation_id'],preview['plan_hash']);self.assertEqual(self.sent,1)
 @unittest.skipIf(os.name=='nt','unsupported-platform encryption guard')
 def test_gateway_refuses_mutation_without_dpapi(self):
  preview=self.ops.prepare_gateway('demo','http://192.0.2.11:8000',False)
  with patch('ownerops.operations.protect',side_effect=protect):
   with self.assertRaisesRegex(ValueError,'current-user Windows DPAPI'):
    self.ops.apply(preview['operation_id'],preview['plan_hash'])
  self.assertEqual(self.sent,0)
  self.assertFalse(list((self.home/'backups').glob('*')))
  self.assertFalse(self.ops.journal.get(preview['operation_id'])['result']['retry_mutation'])
 def test_sso_only_public_and_internal_only_disables_existing_public(self):
  first=self.ops.prepare_gateway('demo','http://192.0.2.11:8000',True);self.ops.apply(first['operation_id'],first['plan_hash'])
  self.assertEqual(self.cfg['listeners'][0]['routes'][0]['auth_provider'],'none')
  self.assertEqual(self.cfg['listeners'][1]['routes'][0]['auth_provider'],'builtin_otp')
  second=self.ops.prepare_gateway('demo','http://192.0.2.11:8001',internal_only=True);self.ops.apply(second['operation_id'],second['plan_hash'])
  self.assertFalse(self.cfg['listeners'][1]['routes'][0]['enabled']);self.assertTrue(self.cfg['listeners'][0]['routes'][0]['enabled'])
 def test_verified_public_sso_choice_is_reused_across_new_instances(self):
  first=self.ops.prepare_gateway('demo','http://192.0.2.11',False)
  self.assertEqual(self.ops.profile()['policy']['public_sso_decisions'],{})
  self.ops.apply(first['operation_id'],first['plan_hash'])
  later=Ops(self.home).prepare_gateway('demo','http://192.0.2.11:8001')
  self.assertIs(later['preview']['public_sso'],False)
  with self.assertRaisesRegex(ValueError,'PUBLIC_SSO_CHOICE_REQUIRED'):Ops(self.home).prepare_gateway('other','http://192.0.2.11')
 def test_gateway_drift_refuses_overwrite(self):
  p=self.ops.prepare_gateway('demo','http://192.0.2.11:8000',False);self.cfg['certificate']['changed_by_other_operator']=True
  with self.assertRaisesRegex(ValueError,'changed since preview'):self.ops.apply(p['operation_id'],p['plan_hash'])
  self.assertEqual(self.sent,0);self.assertEqual(self.ops.operation_status(p['operation_id'])['state'],'unknown')
 def test_response_lost_reconciles_without_second_put(self):
  p=self.ops.prepare_gateway('demo','http://192.0.2.11:8000',False);self.lose_response=True
  with self.assertRaises(TimeoutError):self.ops.apply(p['operation_id'],p['plan_hash'])
  self.assertEqual(self.ops.journal.get(p['operation_id'])['state'],'unknown')
  self.assertEqual(self.ops.operation_status(p['operation_id'])['state'],'completed')
  self.assertEqual(self.ops.profile()['policy']['public_sso_decisions'],{'demo':False})
  self.ops.apply(p['operation_id'],p['plan_hash']);self.assertEqual(self.sent,1)
 def test_busy_apply_preserves_mutual_exclusion_and_status_receipts(self):
  gateway_plan=self.ops.prepare_gateway('demo','http://192.0.2.11:8000',False)
  self.lose_response=True
  with self.assertRaises(TimeoutError):self.ops.apply(gateway_plan['operation_id'],gateway_plan['plan_hash'])
  @contextmanager
  def ssh(*args):yield object()
  with patch('ownerops.operations.transport.ssh',ssh),patch('ownerops.operations.transport.fingerprint',return_value='fixture-pin'):
   active=self.ops.prepare_command('server','Write-Output effect','first fixture task','Write-Output result')
   waiting=self.ops.prepare_command('server','Write-Output effect','second fixture task','Write-Output result')
  ready=self.home/'holder-ready';release=self.home/'holder-release'
  # Independent process exercises the actual apply and OS file lock. Only
  # the remote SSH transport is substituted with a synchronized fixture.
  holder="""
import json,sys,time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,sys.argv[1])
from ownerops.operations import Ops
home=Path(sys.argv[2]);ready=home/'holder-ready';release=home/'holder-release'
@contextmanager
def ssh(*args):yield object()
def run(*args,**kwargs):
 if not ready.exists():
  ready.touch();deadline=time.monotonic()+40
  while not release.exists():
   if time.monotonic()>deadline:raise TimeoutError('fixture holder release timed out')
   time.sleep(.02)
 return {'exit_code':0,'stdout':'fixture result','stderr':''}
with patch('ownerops.operations.Store.load',return_value={'username':'fixture','password':'synthetic-fixture'}),patch('ownerops.operations.transport.ssh',ssh),patch('ownerops.operations.transport.fingerprint',return_value='fixture-pin'),patch('ownerops.operations.transport.run',side_effect=run):
 result=Ops(home).apply(sys.argv[3],sys.argv[4]);print(json.dumps({'state':result['state']}))
"""
  process=subprocess.Popen([sys.executable,'-B','-c',holder,str(PLUGIN),str(self.home),active['operation_id'],active['plan_hash']],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8')
  try:
   deadline=time.monotonic()+10
   while not ready.exists() and process.poll() is None and time.monotonic()<deadline:time.sleep(.02)
   self.assertTrue(ready.exists(),'Independent apply never entered its effect')
   # The competing apply cannot claim or execute its prepared receipt.
   with patch('ownerops.operations.transport.run') as run:
    with self.assertRaisesRegex(ValueError,'Another operation is running'):
     self.ops.apply(waiting['operation_id'],waiting['plan_hash'])
    run.assert_not_called()
   self.assertEqual(self.ops.journal.get(waiting['operation_id'])['state'],'prepared')
   # A separate stdio MCP process must return each committed receipt while
   # the writer still holds the OS lock, including a deferred gateway readback.
   requested=[waiting,active,gateway_plan]
   requests='\n'.join(json.dumps({'jsonrpc':'2.0','id':i,'method':'tools/call','params':{'name':'operation_status','arguments':{'operation_id':plan['operation_id']}}}) for i,plan in enumerate(requested))+'\n'
   stdio="import sys;sys.path.insert(0,sys.argv[1]);import main;main.mcp(sys.argv[2])"
   reply=subprocess.run([sys.executable,'-B','-c',stdio,str(PLUGIN),str(self.home)],input=requests,capture_output=True,text=True,encoding='utf-8',timeout=8,check=True)
   self.assertIsNone(process.poll(),'Holder exited before status probes completed')
   results=[json.loads(line)['result'] for line in reply.stdout.splitlines()]
   self.assertEqual(len(results),3)
   self.assertFalse(any(row.get('isError') for row in results),[row.get('content',[{}])[0].get('text') for row in results if row.get('isError')])
   receipts=[json.loads(row['content'][0]['text']) for row in results]
   self.assertEqual([row['state'] for row in receipts],['prepared','running','unknown'])
   for receipt,plan,deferred in zip(receipts,requested,[False,False,True]):
    self.assertEqual(receipt['operation_id'],plan['operation_id'])
    self.assertIs(receipt['lock_busy'],True)
    self.assertIs(receipt['snapshot_only'],True)
    self.assertIs(receipt['reconciliation_deferred'],deferred)
   self.assertEqual(self.ops.profile()['policy']['public_sso_decisions'],{})
   self.assertEqual(self.ops.journal.get(gateway_plan['operation_id'])['state'],'unknown')
  finally:
   release.touch();output,error=process.communicate(timeout=45)
  self.assertEqual(process.returncode,0,error)
  self.assertEqual(json.loads(output)['state'],'completed')
  self.assertEqual(self.ops.operation_status(active['operation_id'])['state'],'completed')
  self.assertEqual(self.ops.operation_status(waiting['operation_id'])['state'],'prepared')
  # Once the lock is available, normal readback is safe, and a lost PUT
  # response is reconciled exactly once without another remote submission.
  status=self.ops.operation_status(gateway_plan['operation_id'])
  self.assertEqual(status['state'],'completed');self.assertTrue(status['result']['reconciled_by_readback'])
  self.assertEqual(self.ops.profile()['policy']['public_sso_decisions'],{'demo':False})
  self.assertEqual(self.ops.apply(gateway_plan['operation_id'],gateway_plan['plan_hash']),status)
  self.assertEqual(self.sent,1)
 def test_ambiguous_route_selection_is_reported_without_edit(self):
  self.cfg['listeners'][0]['routes']=[{'id':'one','patterns':['demo.*']},{'id':'two','patterns':['*.lan.example.test']}]
  with self.assertRaisesRegex(ValueError,'SELECTION_REQUIRED'):self.ops.prepare_gateway('demo','http://192.0.2.11',False)
  self.assertEqual(self.sent,0)
 def test_hash_and_inventory_binding_rejects_changed_target(self):
  p=self.ops.prepare_gateway('demo','http://192.0.2.11',False)
  with self.assertRaisesRegex(ValueError,'hash mismatch'):self.ops.apply(p['operation_id'],'wrong')
  self.p['devices']['server']['host']='192.0.2.12';atomic(self.home/'inventory.json',self.p)
  with self.assertRaisesRegex(ValueError,'Inventory changed'):self.ops.apply(p['operation_id'],p['plan_hash'])
  self.assertEqual(self.sent,0)
 def test_command_once_windows_root_and_separate_readback(self):
  @contextmanager
  def ssh(*args):yield object()
  with patch('ownerops.operations.transport.ssh',ssh),patch('ownerops.operations.transport.fingerprint',return_value='fixture-pin'),patch('ownerops.operations.transport.run',side_effect=[{'exit_code':0,'stdout':'effect','stderr':''},{'exit_code':0,'stdout':'verified-result','stderr':''}]) as run:
   p=self.ops.prepare_command('server',"Write-Output 'effect'",'explicit fixture task',"Write-Output 'verified-result'",'verified-result')
   result=self.ops.apply(p['operation_id'],p['plan_hash']);self.assertEqual(result['state'],'completed')
   command=run.call_args_list[0].args[1];decoded=base64.b64decode(command.rsplit(' ',1)[1]).decode('utf-16-le')
   self.assertIn("$ErrorActionPreference='Stop'",decoded);self.assertIn("Set-Location -LiteralPath 'D:\\myproject'",decoded)
   self.ops.apply(p['operation_id'],p['plan_hash']);self.assertEqual(run.call_count,2)
 def test_changed_command_host_identity_never_dispatches(self):
  @contextmanager
  def ssh(*args):yield object()
  with patch('ownerops.operations.transport.ssh',ssh),patch('ownerops.operations.transport.fingerprint',side_effect=['old','new']),patch('ownerops.operations.transport.run') as run:
   p=self.ops.prepare_command('server','Write-Output ok','explicit fixture task','Write-Output ok')
   with self.assertRaisesRegex(ValueError,'fingerprint changed'):self.ops.apply(p['operation_id'],p['plan_hash'])
   run.assert_not_called()
 def test_unknown_command_is_not_replayed(self):
  @contextmanager
  def ssh(*args):yield object()
  with patch('ownerops.operations.transport.ssh',ssh),patch('ownerops.operations.transport.fingerprint',return_value='fixture-pin'),patch('ownerops.operations.transport.run',side_effect=TimeoutError('fixture timeout')) as run:
   p=self.ops.prepare_command('server','Write-Output effect','explicit fixture task','Write-Output result')
   with self.assertRaises(TimeoutError):self.ops.apply(p['operation_id'],p['plan_hash'])
   self.ops.apply(p['operation_id'],p['plan_hash']);self.assertEqual(run.call_count,1)
 def test_posix_plan_uses_complete_script_and_independent_readback_in_bound_directory(self):
  self.p['devices']['server'].update(os='openwrt',project_root='/fixture space/one');atomic(self.home/'inventory.json',self.p)
  code='#'+('中文验收'*1000)+"\nprintf '%s\\n' effect\n";readback="printf '%s\\n' verified-result"
  directory="/fixture space/owner's directory"
  @contextmanager
  def ssh(*args):yield object()
  with patch('ownerops.operations.transport.ssh',ssh),patch('ownerops.operations.transport.fingerprint',return_value='fixture-pin'),patch('ownerops.operations.transport.run',side_effect=[{'exit_code':0,'stdout':'effect','stderr':''},{'exit_code':0,'stdout':'verified-result','stderr':''}]) as run:
   plan=self.ops.prepare_command('server',code,'explicit fixture task',readback,'verified-result',working_directory=directory)
   run.assert_not_called()
   self.assertEqual(plan['preview']['command'],code);self.assertEqual(plan['preview']['working_directory'],directory)
   result=self.ops.apply(plan['operation_id'],plan['plan_hash']);self.assertEqual(result['state'],'completed')
   self.assertTrue(result['result']['verified'])
   prefix=command_prefix(self.p['devices']['server'],directory)
   effect,verify=run.call_args_list
   self.assertLess(len(effect.args[1].encode('utf-8')),transport.POSIX_EXEC_MAX_BYTES)
   self.assertTrue(effect.kwargs['input_data'].startswith((prefix+code).encode('utf-8')))
   self.assertEqual(verify.args[1],prefix+readback);self.assertNotIn('input_data',verify.kwargs)
   self.assertEqual(self.ops.apply(plan['operation_id'],plan['plan_hash']),result);self.assertEqual(run.call_count,2)
 def test_posix_validation_checks_directory_and_nul_before_ssh(self):
  self.p['devices']['server'].update(os='linux',project_root='/fixture');atomic(self.home/'inventory.json',self.p)
  with patch('ownerops.operations.transport.ssh') as ssh:
   for code,readback,directory in [('printf ok\0','true',None),('true','printf ok\0',None),('true','true','/'+('x'*200000)),('true','printf \ud800',None)]:
    with self.subTest(code=repr(code)[:20],readback=repr(readback)[:20],directory_length=len(directory or '')):
     with self.assertRaises(ValueError):self.ops.prepare_command('server',code,'fixture task',readback,working_directory=directory)
   ssh.assert_not_called()
 def test_empty_transport_failure_reports_stage_in_mcp_and_unknown_receipt_without_replay(self):
  self.p['devices']['server'].update(os='openwrt',project_root='/fixture');atomic(self.home/'inventory.json',self.p)
  channel=Mock();channel.exec_command.side_effect=EOFError()
  client=Mock();client.get_transport.return_value.open_session.return_value=channel
  @contextmanager
  def ssh(*args):yield client
  with patch('ownerops.operations.transport.ssh',ssh),patch('ownerops.operations.transport.fingerprint',return_value='fixture-pin'):
   plan=self.ops.prepare_command('server','#'+('字'*4000)+'\ntrue','fixture task','true')
   request={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'apply_plan','arguments':{'operation_id':plan['operation_id'],'plan_hash':plan['plan_hash']}}}
   output=io.StringIO()
   with patch.object(sys,'stdin',io.StringIO(json.dumps(request))),patch.object(sys,'stdout',output):entry.mcp(self.home)
   response=json.loads(output.getvalue())['result'];self.assertTrue(response['isError'])
   payload=response['structuredContent'];self.assertEqual(payload['error_code'],'SSH_COMMAND_FAILED');self.assertEqual(payload['ssh_stage'],'exec_command');self.assertEqual(payload['exception_type'],'EOFError')
   self.assertIn('operation_status',response['content'][0]['text']);self.assertTrue(payload['error'])
   status=self.ops.operation_status(plan['operation_id']);self.assertEqual(status['state'],'unknown');self.assertEqual(status['result'],{**payload,'retry_mutation':False})
   self.assertEqual(self.ops.apply(plan['operation_id'],plan['plan_hash']),status)
   channel.exec_command.assert_called_once();channel.sendall.assert_not_called();channel.close.assert_called_once()
 def test_legacy_empty_command_receipt_explained_without_rewrite_or_replay(self):
  @contextmanager
  def ssh(*args):yield object()
  with patch('ownerops.operations.transport.ssh',ssh),patch('ownerops.operations.transport.fingerprint',return_value='fixture-pin'),patch('ownerops.operations.transport.run') as run:
   plan=self.ops.prepare_command('server','Write-Output effect','fixture task','Write-Output result')
   previous={'error':'','retry_mutation':False};self.ops.journal.finish(plan['operation_id'],'unknown',previous)
   status=self.ops.operation_status(plan['operation_id']);self.assertEqual(status['state'],'unknown');self.assertEqual(status['result']['error_code'],'LEGACY_ERROR_DETAILS_UNAVAILABLE')
   self.assertNotIn('ssh_stage',status['result']);self.assertNotIn('exception_type',status['result'])
   self.assertEqual(self.ops.apply(plan['operation_id'],plan['plan_hash']),status)
   self.assertEqual(self.ops.journal.get(plan['operation_id'])['result'],previous);run.assert_not_called()
 def test_dpapi_error_after_claim_has_status_guidance_and_never_replays(self):
  error=DPAPIUnavailable('unprotect',13)
  @contextmanager
  def ssh(*args):yield object()
  with patch('ownerops.operations.transport.ssh',ssh),patch('ownerops.operations.transport.fingerprint',return_value='fixture-pin'):
   plan=self.ops.prepare_command('server','Write-Output effect','explicit fixture task','Write-Output result')
  with patch('ownerops.operations.transport.ssh',side_effect=error) as connection,patch('ownerops.operations.transport.run') as run:
   with self.assertRaises(DPAPIUnavailable):self.ops.apply(plan['operation_id'],plan['plan_hash'])
   status=self.ops.operation_status(plan['operation_id'])
   self.assertEqual(status['state'],'unknown')
   self.assertEqual(status['result']['error_code'],'DPAPI_UNAVAILABLE')
   self.assertIs(status['result']['retry_mutation'],False)
   self.assertIn('operation_status',status['result']['recovery'])
   self.assertEqual(self.ops.apply(plan['operation_id'],plan['plan_hash']),status)
   connection.assert_called_once();run.assert_not_called()
 def test_forward_fields_validate_without_mutation(self):
  with patch.object(self.ops,'router_read',return_value={'results':{'data':[]}}):
   with self.assertRaisesRegex(ValueError,'Invalid single port'):self.ops.prepare_forward('add',{'wan_port':70000})
   p=self.ops.prepare_forward('add',{'wan_port':'8000-8002','lan_port':'8000-8002','lan_addr':'192.0.2.11','protocol':'tcp','tagname':'fixture'})
   self.assertEqual(p['preview']['action'],'add');self.assertEqual(self.sent,0)
 def test_inventory_import_rejects_credentials_before_replacement(self):
  candidate=copy.deepcopy(self.p);candidate['devices']['server']['password']='not-real-fixture'
  source=self.home/'bad.json';atomic(source,candidate);before=(self.home/'inventory.json').read_bytes()
  with self.assertRaisesRegex(ValueError,'Credentials do not belong'):entry.install_profile(self.home,source)
  self.assertEqual((self.home/'inventory.json').read_bytes(),before)
 def test_flow_monitoring_uses_observed_native_read_contract(self):
  with patch('ownerops.operations.transport.Router') as router:
   self.ops.router_read('cflow')
   router.return_value.call.assert_called_once_with('cflow',{'TYPE':'data','KEYWORDS':''})
   router.return_value.close.assert_called_once()
 def test_forward_delete_uses_native_del_and_reads_back(self):
  rows=[{'id':9,'tagname':'fixture','protocol':'tcp','wan_port':'8000','lan_addr':'192.0.2.11','lan_port':'8000'}]
  with patch.object(self.ops,'router_read',side_effect=[{'results':{'data':rows}},{'results':{'data':rows}},{'results':{'data':[]}}]),patch('ownerops.operations.transport.Router') as router:
   router.return_value.call.return_value={'Result':30000}
   plan=self.ops.prepare_forward('delete',rule_id=9)
   result=self.ops.apply(plan['operation_id'],plan['plan_hash'])
   self.assertEqual(result['state'],'completed')
   router.return_value.call.assert_called_once_with('dnat',{'id':9},'del')

@unittest.skipUnless(os.name=='nt','Current-user Windows DPAPI')
class SharedCredentialTests(unittest.TestCase):
 def test_shared_namespace_encryption_redaction_and_no_plaintext_fallback(self):
  with tempfile.TemporaryDirectory() as directory:
   home=Path(directory)/'isolated';a=Store(home);b=Store(home)
   a.save('device-ssh',{'username':'fixture-user','password':'synthetic-private-password','login_payload':{'username':'admin','passwd':'synthetic-hash','pass':'synthetic-encoded-secret'}})
   self.assertEqual(b.load('device-ssh')['username'],'fixture-user')
   self.assertNotIn(b'synthetic-private-password',a.path('device-ssh').read_bytes())
   value=a.redact({'message':'admin synthetic-private-password synthetic-hash synthetic-encoded-secret','password':'anything'})
   self.assertEqual(value['password'],'[REDACTED]');self.assertIn('admin',value['message']);self.assertNotIn('synthetic-',value['message'])
   a.path('device-ssh').write_bytes(b'corrupted')
   with self.assertRaises(DPAPIUnavailable) as error:b.load('device-ssh')
   self.assertEqual(error.exception.operation,'unprotect')
   self.assertIsInstance(error.exception.winerror,int)
   self.assertEqual(a.path('device-ssh').read_bytes(),b'corrupted')

class DpapiRecoveryTests(unittest.TestCase):
 def test_typed_dpapi_error_payload_never_attempts_decryption_for_redaction(self):
  with tempfile.TemporaryDirectory() as directory:
   store=Store(directory);error=DPAPIUnavailable('unprotect',13)
   with patch.object(store,'redact',side_effect=AssertionError('No additional DPAPI attempt')):
    payload=store.error_payload(error)
   self.assertEqual(payload['error_code'],'DPAPI_UNAVAILABLE')
   self.assertEqual(payload['dpapi_operation'],'unprotect')
   self.assertEqual(payload['winerror'],13)
   self.assertIn('do not re-enter credentials',payload['error'])
   self.assertIn('original Windows user context',payload['recovery'])
   self.assertIn('operation_status',payload['recovery'])
 def test_mcp_reports_structured_dpapi_failure_and_preserves_ordinary_error_contract(self):
  requests='\n'.join(json.dumps({'jsonrpc':'2.0','id':i,'method':'tools/call','params':{'name':'devices','arguments':{}}}) for i in (1,2))
  output=io.StringIO()
  with tempfile.TemporaryDirectory() as directory,patch.object(sys,'stdin',io.StringIO(requests)),patch.object(sys,'stdout',output),patch.object(entry,'dispatch',side_effect=[DPAPIUnavailable('unprotect',13),ValueError('CREDENTIAL_REQUIRED: fixture')]):
   entry.mcp(directory)
  first,second=[json.loads(line)['result'] for line in output.getvalue().splitlines()]
  self.assertTrue(first['isError'])
  self.assertIn('DPAPI_UNAVAILABLE',first['content'][0]['text'])
  self.assertIn('operation_status',first['content'][0]['text'])
  self.assertEqual(first['structuredContent']['dpapi_operation'],'unprotect')
  self.assertEqual(second,{'isError':True,'content':[{'type':'text','text':'CREDENTIAL_REQUIRED: fixture'}]})
 def test_generic_empty_error_has_type_without_fabricating_ssh_stage(self):
  with tempfile.TemporaryDirectory() as directory:
   store=Store(directory)
   self.assertEqual(store.error_payload(TimeoutError()),{'error':'TimeoutError (no error message)'})
   self.assertEqual(store.error_payload(ValueError('  ')),{'error':'ValueError (no error message)'})

class FramingTests(unittest.TestCase):
 def test_outer_ancestry_does_not_block_its_children(self):
  self.assertTrue(frames.allows("frame-ancestors 'none'; frame-src https:",'frame-src','https://home.example.test','https://www.example.test'))
  self.assertFalse(frames.allows("frame-ancestors 'none'",'frame-ancestors','https://www.example.test','https://home.example.test'))
  self.assertTrue(frames.allows("frame-ancestors 'self' https://www.example.test",'frame-ancestors','https://www.example.test','https://home.example.test'))
 def test_first_duplicate_directive_is_effective_and_multiple_policies_intersect(self):
  self.assertFalse(frames.allows("frame-ancestors 'none'; frame-ancestors *",'frame-ancestors','https://www.example.test','https://home.example.test'))
 def test_unconfigured_external_origin_refused_without_request(self):
  with patch('ownerops.frames.urllib.request.build_opener') as opener:
   with self.assertRaisesRegex(ValueError,'not a configured'):frames.audit({'policy':{'allowed_web_origins':['https://www.example.test']}},'https://outside.invalid')
   opener.assert_not_called()

class WindowsCommandTests(unittest.TestCase):
 def test_short_encoded_command_remains_unchanged(self):
  code="Write-Output 'fixture'"
  with patch('ownerops.transport.run',return_value={'exit_code':0}) as run:
   client=object();transport.run_powershell(client,code)
   run.assert_called_once_with(client,transport.powershell(code),timeout=60)
 def test_long_unicode_script_uses_stdin_and_short_bootstrap(self):
  code='#'+('中文验收'*1000)+"\nWrite-Output 'fixture-only'"
  self.assertGreater(len(transport.powershell(code)),8191)
  with patch('ownerops.transport.run',return_value={'exit_code':0}) as run:
   transport.run_powershell(object(),code)
   self.assertLess(len(run.call_args.args[1]),7500)
   payload=base64.b64decode(run.call_args.kwargs['input_data']).decode('utf-16-le')
   self.assertIn(code,payload);self.assertIn("$ErrorActionPreference='Stop'",payload)
   self.assertNotIn(code,run.call_args.args[1]);run.assert_called_once()
 @unittest.skipUnless(os.name=='nt' and shutil.which('powershell.exe'),'Windows PowerShell required')
 def test_long_script_runs_with_open_pipe_and_rejects_truncation(self):
  code='#'+('中文🙂'*3000)+"\nif ([Console]::In.Read() -ne -1) {exit 96}; Write-Output '执行一次🙂'; exit 7"
  with patch('ownerops.transport.run') as run:
   transport.run_powershell(object(),code)
  bootstrap=run.call_args.args[1];payload=run.call_args.kwargs['input_data']
  options={'stdout':subprocess.PIPE,'stderr':subprocess.PIPE,'creationflags':subprocess.CREATE_NO_WINDOW}
  with subprocess.Popen(bootstrap,stdin=subprocess.PIPE,**options) as child:
   def write_payload():
    child.stdin.write(payload);child.stdin.flush()
   writer=threading.Thread(target=write_payload,daemon=True)
   writer.start()
   try:
    self.assertEqual(child.wait(timeout=10),7)
   finally:
    if child.poll() is None:child.kill()
    writer.join(timeout=10)
   stdout,_=child.communicate()
   self.assertEqual(stdout.decode('utf-8').splitlines(),['执行一次🙂'])
  truncated=subprocess.run(bootstrap,input=payload[:-4],timeout=10,**options)
  self.assertEqual(truncated.returncode,125)
  self.assertEqual(truncated.stdout,b'')
  self.assertIn(b'SSH_POWERSHELL_STDIN_INCOMPLETE',truncated.stderr)
 def test_stdin_is_sent_once_closed_and_legacy_windows_error_is_readable(self):
  channel=Mock();channel.recv_ready.side_effect=[False,False];channel.recv_stderr_ready.side_effect=[True,False,False]
  channel.recv_stderr.return_value='命令行太长。'.encode('gbk');channel.exit_status_ready.return_value=True;channel.recv_exit_status.return_value=1
  client=Mock();client.get_transport.return_value.open_session.return_value=channel
  result=transport.run(client,'fixture-only',input_data=b'c3ludGhldGlj')
  self.assertEqual(result['stderr'],'命令行太长。');self.assertEqual(result['stderr_encoding'],'gb18030')
  channel.sendall.assert_called_once_with(b'c3ludGhldGlj');channel.shutdown_write.assert_called_once();channel.close.assert_called_once()

class PosixCommandTests(unittest.TestCase):
 @staticmethod
 def shell():
  shell=shutil.which('sh')
  if shell is None and os.name=='nt':
   git=shutil.which('git')
   if git:
    candidate=Path(git).resolve().parents[1]/'usr/bin/sh.exe'
    if candidate.is_file():shell=str(candidate)
  return shell
 def test_utf8_byte_boundary_and_payload_preserves_source_exactly(self):
  limit=transport.POSIX_EXEC_MAX_BYTES
  exact='#'+('字'*((limit-1)//3))+('x'*((limit-1)%3))
  long_code=exact+'\n'+"printf '%s\\n' \"fixture: '$()'\"\n\n"
  self.assertEqual(len(exact.encode('utf-8')),limit);self.assertLess(len(long_code),limit)
  client=object()
  with patch('ownerops.transport.run',return_value={'exit_code':0}) as run:
   transport.run_posix(client,exact);run.assert_called_once_with(client,exact,timeout=60);run.reset_mock()
   transport.run_posix(client,long_code);run.assert_called_once()
   bootstrap=run.call_args.args[1];payload=run.call_args.kwargs['input_data'];original=long_code.encode('utf-8');marker=payload[len(original):]
   self.assertLess(len(bootstrap.encode('utf-8')),limit);self.assertNotIn(long_code,bootstrap)
   self.assertEqual(payload,original+marker);self.assertIn(marker.decode('ascii'),bootstrap)
   self.assertNotIn(marker,original)
 def test_bootstrap_real_shell_preserves_heredoc_utf8_stdin_eof_and_blocks_truncation(self):
  shell=self.shell()
  if not shell:self.skipTest('A POSIX shell is not available on this host')
  original='#'+('中文验收'*1000)+"\nif IFS= read -r from_stdin; then printf 'unexpected input\\n'; else printf 'eof\\n'; fi\ncat <<'DATA'\n引号'\" $dollar `literal`\nDATA\nprintf '%s\\n' end\n\n"
  with patch('ownerops.transport.run') as run:
   transport.run_posix(object(),original)
  bootstrap=run.call_args.args[1];payload=run.call_args.kwargs['input_data']
  env={**os.environ,'PATH':str(Path(shell).parent)+os.pathsep+os.environ.get('PATH','')}
  def execute(code,data):return subprocess.run([shell,'-c',code],input=data,capture_output=True,timeout=10,env=env)
  direct=execute(original,b'');long=execute(bootstrap,payload)
  self.assertEqual(direct.returncode,0,direct.stderr);self.assertEqual(long.returncode,0,long.stderr);self.assertEqual(direct.stderr,b'');self.assertEqual(long.stderr,b'')
  self.assertEqual(long.stdout,direct.stdout);self.assertIn(b'eof',long.stdout);self.assertIn(b'end',long.stdout)
  truncated=execute(bootstrap,payload[:-1]);self.assertEqual(truncated.returncode,125);self.assertEqual(truncated.stdout,b'');self.assertIn(b'SSH_POSIX_STDIN_INCOMPLETE',truncated.stderr)
  with tempfile.TemporaryDirectory(prefix="ops fixture ' ") as directory:
   existing=Path(directory).as_posix();missing=existing+'/missing-subdir'
   script="\nprintf 'unexpected-after-cd-failure\\n'\n"
   for location in (existing,missing):
    source=command_prefix({'os':'linux'},location)+original+script
    with patch('ownerops.transport.run') as run:transport.run_posix(object(),source)
    result=execute(run.call_args.args[1],run.call_args.kwargs['input_data'])
    if location==existing:self.assertEqual(result.returncode,0,result.stderr);self.assertIn(b'unexpected-after-cd-failure',result.stdout)
    else:self.assertEqual(result.returncode,1,result.stderr);self.assertEqual(result.stdout,b'')

class SSHCommandTransportTests(unittest.TestCase):
 def channel(self):
  channel=Mock();channel.recv_ready.return_value=False;channel.recv_stderr_ready.return_value=False;channel.exit_status_ready.return_value=True;channel.recv_exit_status.return_value=0
  client=Mock();client.get_transport.return_value.open_session.return_value=channel
  return client,channel
 def test_stage_errors_close_once_and_never_include_exception_text(self):
  for stage,method in [('exec_command','exec_command'),('stdin_send','sendall'),('stdin_eof','shutdown_write'),('receive_output','recv_ready'),('exit_status','recv_exit_status')]:
   with self.subTest(stage=stage):
    client,channel=self.channel();getattr(channel,method).side_effect=EOFError('fixture-command-or-secret');channel.close.side_effect=RuntimeError('fixture-close-secret')
    with self.assertRaises(SSHCommandFailure) as error:transport.run(client,'fixture-command-or-secret',input_data=b'fixture-input')
    self.assertEqual(error.exception.stage,stage);self.assertEqual(error.exception.error_type,'EOFError');self.assertNotIn('fixture-',str(error.exception));channel.close.assert_called_once()
    if stage=='exec_command':channel.sendall.assert_not_called()
 def test_ssh_client_cleanup_preserves_primary_error_and_sanitizes_standalone_failure(self):
  client,channel=self.channel()
  paramiko=Mock();paramiko.SSHClient.return_value=client
  paramiko.AuthenticationException=type('AuthenticationException',(Exception,),{})
  paramiko.BadHostKeyException=type('BadHostKeyException',(Exception,),{})
  paramiko.SSHException=type('SSHException',(Exception,),{})
  profile={'devices':{'fixture':{'host':'192.0.2.1','credential_ref':'fixture-ssh'}}}
  store=Mock();store.load.return_value={'username':'fixture','password':'fixture-synthetic-secret'}
  client.close.side_effect=OSError('fixture-synthetic-secret');channel.close.side_effect=OSError('fixture-synthetic-secret');channel.exec_command.side_effect=EOFError()
  with patch.dict(sys.modules,{'paramiko':paramiko}):
   with self.assertRaises(SSHCommandFailure) as error:
    with transport.ssh(profile,store,'fixture') as connected:transport.run(connected,'fixture-command')
   self.assertEqual(error.exception.stage,'exec_command');self.assertEqual(error.exception.error_type,'EOFError');self.assertNotIn('fixture-',str(error.exception))
   client.close.assert_called_once();channel.close.assert_called_once();channel.sendall.assert_not_called()
   client.close.reset_mock()
   with self.assertRaises(SSHCommandFailure) as error:
    with transport.ssh(profile,store,'fixture'):pass
   self.assertEqual(error.exception.stage,'client_close');self.assertEqual(error.exception.error_type,'OSError');self.assertNotIn('fixture-',str(error.exception));client.close.assert_called_once()
 def test_exec_ack_timeout_closes_only_channel_and_does_not_submit_stdin(self):
  client,channel=self.channel();closed=threading.Event();channel.close.side_effect=closed.set
  def stalled_exec(command):
   if not closed.wait(2):raise AssertionError('SSH exec wait was not released by channel close')
  channel.exec_command.side_effect=stalled_exec
  with self.assertRaises(SSHCommandFailure) as error:transport.run(client,'fixture-only',timeout=.1,input_data=b'fixture-input')
  self.assertEqual(error.exception.stage,'exec_command');self.assertEqual(error.exception.error_type,'TimeoutError');self.assertIn('timed out',str(error.exception));channel.close.assert_called_once();channel.sendall.assert_not_called()
 def test_missing_exit_status_is_unknown_even_when_channel_closed(self):
  client,channel=self.channel();channel.recv_exit_status.return_value=-1
  with self.assertRaises(SSHCommandFailure) as error:transport.run(client,'fixture-only')
  self.assertEqual(error.exception.stage,'exit_status');self.assertEqual(error.exception.error_type,'MissingExitStatus');channel.close.assert_called_once()

class PackagingTests(unittest.TestCase):
 def test_unprepared_mcp_never_installs_or_creates_home(self):
  with tempfile.TemporaryDirectory() as directory:
   home=Path(directory)/'unprepared'
   process=subprocess.run([sys.executable,'-X','utf8','-B',str(PLUGIN/'main.py'),'--home',str(home),'mcp'],input='',capture_output=True,text=True,encoding='utf-8',timeout=15)
   self.assertNotEqual(process.returncode,0);self.assertFalse(home.exists());self.assertIn('does not install',process.stderr)
 def test_four_automatic_skills_and_pinned_wheels(self):
  import hashlib
  rows=json.loads((PLUGIN/'DEPENDENCIES.json').read_text(encoding='utf-8'));self.assertEqual(len(rows),6)
  for row in rows:
   self.assertEqual(hashlib.sha256((PLUGIN/'vendor/wheels'/row['wheel']).read_bytes()).hexdigest(),row['sha256']);self.assertTrue(row['license_files_inside_wheel'])
  skills=list((PLUGIN/'skills').glob('*/agents/openai.yaml'));self.assertEqual(len(skills),4)
  for path in skills:self.assertIn('allow_implicit_invocation: true',path.read_text(encoding='utf-8'))
