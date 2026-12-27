from pathlib import Path
from contextlib import nullcontext
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock,patch

ROOT=Path(__file__).resolve().parents[1]
PLUGIN=ROOT/'plugins/windows-cowork'
if not PLUGIN.is_dir():
 PLUGIN=Path(__file__).resolve().parent/'plugin'
sys.path.insert(0,str(PLUGIN))
from cowork.backend import Backend,BackendError,pinned_elevation_helper,powershell
from cowork.engine import Engine
from cowork.state import State,digest
from cowork.uia_worker import native_toggle_observation

def codec(data,decrypt=False):return bytes(v^123 for v in data)

class Desktop:
 def ensure(self,session):return 'Default'
 def release(self,name):pass

class FakeBackend:
 def __init__(self):
  self.desktops=Desktop()
  self.call=Mock(side_effect=BackendError('ELEVATION_REQUIRED',False,{'details':{'access':{'worker_integrity_rid':8192,'target_integrity_rid':12288}}}))

class ElevationBrokerTests(unittest.TestCase):
 def setUp(self):
  temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
  self.folder=Path(temporary.name)
  self.state=State(self.folder,codec=codec)
  self.backend=FakeBackend()
  self.engine=Engine(self.folder,backend=self.backend,state=self.state)
  s=self.engine.new_session(self.engine.prepare_session()['session_ticket'],'create')
  self.cap={k:s[k] for k in ('session_id','session_key')}
  self.target={'hwnd':77,'pid':9,'process_start':4,'identity':'window','group_identity':'group','title':'fixture','class':'Dialog','desktop':'Default'}
  ref=self.state.discover(*self.cap.values(),[self.target])[0]['window_ref']
  self.lease=self.engine.claim_window(**self.cap,window_ref=ref)['window_lease']
  self.locator={'kind':'native','hwnd':8,'id':1,'class':'Button','name':'Commit'}
  self.node={'locator':self.locator,'name':'Commit','is_password':False,'patterns':['invoke'],'native_parent':77,'native_parent_class':'Dialog'}
  snap=self.state.snapshot(*self.cap.values(),self.lease,[self.node])
  self.action={**self.cap,'window_lease':self.lease,'snapshot_id':snap['snapshot_id'],'element_id':snap['elements'][0]['element_id'],'action':'invoke'}

 def test_preflight_rejected_then_one_explicit_dispatch(self):
  first=self.engine.control(**self.action,request_id='preflight')
  self.assertEqual(first['state'],'rejected')
  self.assertEqual(first['result']['error'],'ELEVATION_REQUIRED')
  self.assertEqual(first['result']['details']['access']['worker_integrity_rid'],8192)
  self.assertNotIn('request_elevation',self.backend.call.call_args.kwargs)
  self.backend.call.side_effect=None
  self.backend.call.return_value={'interaction':{},'elevation':{'used':True}}
  second=self.engine.control(**self.action,request_id='explicit',request_elevation=True)
  self.assertEqual(second['state'],'completed')
  sent=self.backend.call.call_args.kwargs
  self.assertTrue(sent['request_elevation'])
  self.assertLessEqual(sent['dispatch_deadline'],int((time.time()+35)*1000))
  self.assertEqual(self.engine.control(**self.action,request_id='explicit'),second)
  self.assertEqual(self.backend.call.call_count,2)

 def test_old_unknown_intent_stays_blocked_with_elevation(self):
  old_intent={'operation':'control','target':'window','node':self.locator,'action':'invoke','text_digest':digest(None),'number':None,'horizontal':2,'vertical':2}
  record,_=self.state.begin(*self.cap.values(),'old',old_intent,self.lease)
  old=self.state.finish(*self.cap.values(),record['operation_id'],'unknown',{'error':'ACTION_UNKNOWN'})
  self.assertEqual(self.engine.control(**self.action,request_id='old',request_elevation=True),old)
  with self.assertRaisesRegex(ValueError,'UNKNOWN_OPERATION'):
   self.engine.control(**self.action,request_id='new',request_elevation=True)
  self.backend.call.assert_not_called()

 def test_readonly_view_stays_separate_from_actionable_snapshot(self):
  observation={'name':'Compatibility mode','class':'Button','automation_id':'1007','enabled':False,
               'checked_state':'unchecked','checked':False,'source':'UIA TogglePattern.CurrentToggleState'}
  self.backend.call.side_effect=None
  self.backend.call.return_value={'nodes':[self.node],'native_toggle_states':[observation]}
  snapshot=self.engine.inspect_window(**self.cap,window_lease=self.lease,backend='uia')
  self.assertEqual(snapshot['native_toggle_states'],[observation])
  self.assertEqual(len(snapshot['elements']),1)
  self.assertEqual(snapshot['elements'][0]['name'],'Commit')
  self.assertNotIn('element_id',snapshot['native_toggle_states'][0])

 def test_explicit_native_read_uses_lease_without_creating_a_write_receipt(self):
  self.backend.call.side_effect=None
  self.backend.call.return_value={'nodes':[self.node],'inspection_scope':'same_process_native_buttons_only','elevation':{'used':True}}
  with patch.object(self.state,'begin',side_effect=AssertionError('inspection must not begin a write')):
   snapshot=self.engine.inspect_window(**self.cap,window_lease=self.lease,backend='native',request_elevation=True)
  sent=self.backend.call.call_args.kwargs
  self.assertTrue(sent['request_elevation'])
  self.assertEqual(sent['backend'],'native')
  self.assertGreater(sent['dispatch_deadline'],int(time.time()*1000))
  self.assertLessEqual(sent['dispatch_deadline'],int((time.time()+35)*1000))
  self.assertEqual(snapshot['inspection_scope'],'same_process_native_buttons_only')
  self.assertEqual(len(snapshot['elements']),1)

 def test_elevation_read_rejects_auto_uia_private_and_malformed_flag(self):
  for backend in ('auto','uia'):
   with self.assertRaisesRegex(ValueError,'ELEVATION_NATIVE_SHARED_ONLY'):
    self.engine.inspect_window(**self.cap,window_lease=self.lease,backend=backend,request_elevation=True)
  with self.assertRaisesRegex(ValueError,'INVALID_INSPECTION_OPTIONS'):
   self.engine.inspect_window(**self.cap,window_lease=self.lease,backend='native',request_elevation=1)
  with patch.object(self.engine,'session',return_value={'mode':'private'}):
   with self.assertRaisesRegex(ValueError,'ELEVATION_NATIVE_SHARED_ONLY'):
    self.engine.inspect_window(**self.cap,window_lease=self.lease,backend='native',request_elevation=True)
  self.backend.call.assert_not_called()

 def test_backend_elevated_snapshot_stays_native(self):
  backend=Backend(self.folder)
  with patch.object(backend,'native_call',return_value={'nodes':[]}) as native,patch.object(backend,'uia_call',side_effect=AssertionError):
   result=backend.call({'mode':'shared'},'snapshot',request_elevation=True,backend='native')
   self.assertEqual(result,{'nodes':[]})
   native.assert_called_once()
   for mode,route in [('shared','auto'),('shared','uia'),('private','native')]:
    with self.assertRaisesRegex(BackendError,'ELEVATION_NATIVE_SHARED_ONLY'):
     backend.call({'mode':mode},'snapshot',request_elevation=True,backend=route)

 @unittest.skipUnless(os.name=='nt','Windows worker creation flags')
 def test_elevated_read_timeout_has_no_mutation_no_fallback(self):
  backend=Backend(self.folder);backend.desktops=Desktop()
  proc=Mock();proc.communicate.side_effect=subprocess.TimeoutExpired('fixture',1)
  with patch.object(backend,'helper',return_value=(self.folder/'helper.exe','hash')),patch('cowork.backend.current_process_start',return_value=100),patch('cowork.backend.pinned_elevation_helper',return_value=nullcontext()),patch('cowork.backend.subprocess.Popen',return_value=proc) as start,patch('cowork.backend.threading.Thread') as reaper:
   with self.assertRaisesRegex(BackendError,'ELEVATION_RESPONSE_UNKNOWN') as caught:
    backend.native_call({'mode':'shared'},'snapshot',backend='native',request_elevation=True,dispatch_deadline=int((time.time()+5)*1000))
  self.assertFalse(caught.exception.may_have_run)
  self.assertEqual(start.call_count,1)
  proc.kill.assert_not_called()
  reaper.return_value.start.assert_called_once()

 def test_close_same_intent_when_elevation_requested(self):
  old_intent={'operation':'close','target':'window'}
  record,_=self.state.begin(*self.cap.values(),'close-old',old_intent,self.lease)
  old=self.state.finish(*self.cap.values(),record['operation_id'],'unknown',{'error':'timeout'})
  self.assertEqual(self.engine.close_window(**self.cap,window_lease=self.lease,request_id='close-old',request_elevation=True),old)
  with self.assertRaisesRegex(ValueError,'UNKNOWN_OPERATION'):
   self.engine.close_window(**self.cap,window_lease=self.lease,request_id='close-new',request_elevation=True)
  self.backend.call.assert_not_called()

 def test_no_unsupported_scope_elevation(self):
  backend=Backend(self.folder)
  for mode,op,params in [('private','close',{}),('shared','launch',{}),('shared','capture',{}),('shared','action',{'node':{'locator':{'kind':'windows-mcp-uia'}}})]:
   with self.subTest(mode=mode,op=op),patch.object(backend,'native_call',side_effect=AssertionError):
    with self.assertRaisesRegex(BackendError,'ELEVATION_NATIVE_SHARED_ONLY'):
     backend.call({'mode':mode},op,request_elevation=True,**params)

 def test_elapsed_elevation_deadline_rejected_without_dispatch(self):
  backend=Backend(self.folder);backend.desktops=Desktop()
  with patch.object(backend,'helper',return_value=(self.folder/'helper.exe','hash')),patch('cowork.backend.current_process_start',return_value=100),patch('cowork.backend.subprocess.Popen',side_effect=AssertionError):
   with self.assertRaisesRegex(BackendError,'ELEVATION_REQUEST_EXPIRED') as caught:
    backend.native_call({'mode':'shared'},'close',request_elevation=True,dispatch_deadline=0)
  self.assertFalse(caught.exception.may_have_run)

 @unittest.skipUnless(os.name=='nt','Windows worker creation flags')
 def test_elevation_timeout_unknown_and_no_kill_or_retry(self):
  backend=Backend(self.folder);backend.desktops=Desktop()
  proc=Mock();proc.communicate.side_effect=subprocess.TimeoutExpired('fixture',1)
  with patch.object(backend,'helper',return_value=(self.folder/'helper.exe','hash')),patch('cowork.backend.current_process_start',return_value=100),patch('cowork.backend.pinned_elevation_helper',return_value=nullcontext()),patch('cowork.backend.subprocess.Popen',return_value=proc) as start,patch('cowork.backend.threading.Thread') as reaper:
   with self.assertRaisesRegex(BackendError,'ELEVATION_RESPONSE_UNKNOWN') as caught:
    backend.native_call({'mode':'shared'},'close',request_elevation=True,dispatch_deadline=int((time.time()+5)*1000))
  self.assertTrue(caught.exception.may_have_run)
  self.assertEqual(start.call_count,1)
  proc.kill.assert_not_called()
  reaper.return_value.start.assert_called_once()

 def test_schema_elevation_only_on_control_close_and_native_inspect(self):
  spec=importlib.util.spec_from_file_location('windows_cowork_elevation_cli',PLUGIN/'main.py')
  module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
  exposed={tool['name'] for tool in module.tools() if 'request_elevation' in tool['inputSchema']['properties']}
  self.assertEqual(exposed,{'control','close_window','inspect_window'})


class NativeToggleObservationTests(unittest.TestCase):
 def setUp(self):
  self.node=Mock(ClassName='Button',IsPassword=False,Name='Compatibility mode',
                 AutomationId='1007',IsEnabled=False,ControlTypeName='CheckBoxControl')
  self.pattern=Mock()
  self.pattern.Toggle.side_effect=AssertionError('query must never toggle')
  self.get_pattern=Mock(return_value=self.pattern)

 def test_readonly_native_toggle_states(self):
  for state,expected,boolean in [(0,'unchecked',False),(1,'checked',True),(2,'indeterminate',None)]:
   with self.subTest(state=state):
    self.pattern.ToggleState=state
    observation=native_toggle_observation(self.node,self.get_pattern)
    self.assertEqual(observation['checked_state'],expected)
    self.assertIs(observation['checked'],boolean)
    self.assertEqual(observation['source'],'UIA TogglePattern.CurrentToggleState')
    self.assertFalse(observation['enabled'])
    self.assertFalse({'locator','patterns','element_id','hwnd'} & set(observation))
    self.get_pattern.assert_called_with(self.node,'toggle')
  self.pattern.Toggle.assert_not_called()

 def test_unavailable_pattern_never_defaults_unchecked(self):
  self.get_pattern.return_value=None
  observation=native_toggle_observation(self.node,self.get_pattern)
  self.assertEqual(observation['checked_state_error'],'UIA_TOGGLE_PATTERN_UNAVAILABLE')
  self.assertIsNone(observation['checked_state'])
  self.assertIsNone(observation['checked'])
  self.node.ControlTypeName='ButtonControl'
  self.assertIsNone(native_toggle_observation(self.node,self.get_pattern))

 def test_provider_exception_sanitized_and_unknown_state_is_null(self):
  class AccessDenied(Exception):
   hresult=-2147024891
  class DeniedPattern:
   @property
   def ToggleState(self):raise AccessDenied('private provider message')
  self.get_pattern.return_value=DeniedPattern()
  observation=native_toggle_observation(self.node,self.get_pattern)
  self.assertEqual(observation['checked_state_hresult'],'0x80070005')
  self.assertEqual(observation['checked_state_error'],'UIA_TOGGLE_STATE_UNAVAILABLE')
  self.assertIsNone(observation['checked'])
  self.assertNotIn('private provider message',json.dumps(observation))
  for state in (None,True,False,3,'0'):
   self.pattern.ToggleState=state;self.get_pattern.return_value=self.pattern
   observation=native_toggle_observation(self.node,self.get_pattern)
   self.assertEqual(observation['checked_state_error'],'CHECK_STATE_UNRECOGNIZED')
   self.assertIsNone(observation['checked'])
   self.assertIsNone(observation['checked_state'])

 def test_non_button_is_not_queried_and_password_name_is_masked(self):
  self.node.ClassName='Edit'
  self.assertIsNone(native_toggle_observation(self.node,self.get_pattern))
  self.get_pattern.assert_not_called()
  self.node.ClassName='WindowsForms10.BUTTON.app.0.test'
  self.node.IsPassword=True;self.pattern.ToggleState=0
  observation=native_toggle_observation(self.node,self.get_pattern)
  self.assertEqual(observation['name'],'[PROTECTED]')

@unittest.skipUnless(os.name=='nt' and powershell(),'Windows PowerShell/.NET Framework')
class RealHelperTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.temp.cleanup)
  cls.home=Path(cls.temp.name)
  cls.exe,cls.sha256=Backend(cls.home/'compile').helper(with_digest=True)

 def test_helper_lock_uses_receipt_hash_and_prevents_writes(self):
  with self.assertRaisesRegex(BackendError,'ELEVATION_HELPER_HASH_MISMATCH'):
   with pinned_elevation_helper(self.exe,'0'*64):self.fail('unexpected unlocked helper')
  with pinned_elevation_helper(self.exe,self.sha256):
   with self.assertRaises(OSError):
    with self.exe.open('r+b'):self.fail('helper write sharing was unexpectedly available')

 def test_real_local_pipe_and_native_failure_classification(self):
  csc=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
  if not csc.is_file():self.skipTest('64-bit Framework compiler unavailable')
  source=self.home/'PipeSmoke.cs';source.write_text(PIPE_SMOKE,encoding='utf-8')
  exe=self.home/'PipeSmoke.exe'
  compiled=subprocess.run([str(csc),'/nologo','/target:exe','/out:'+str(exe),str(source)],capture_output=True,text=True,timeout=30,creationflags=subprocess.CREATE_NO_WINDOW)
  self.assertEqual(compiled.returncode,0,compiled.stdout+compiled.stderr)
  result=subprocess.run([str(exe),str(self.exe)],capture_output=True,text=True,timeout=12,creationflags=subprocess.CREATE_NO_WINDOW)
  self.assertEqual(result.returncode,0,result.stdout+result.stderr)
  self.assertIn('pipe exchange',result.stdout)

 def test_native_checkbox_readback_and_unavailable_states(self):
  csc=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
  if not csc.is_file():self.skipTest('64-bit Framework compiler unavailable')
  source=self.home/'CheckboxSmoke.cs';source.write_text(CHECKBOX_SMOKE,encoding='utf-8')
  exe=self.home/'CheckboxSmoke.exe'
  compiled=subprocess.run([str(csc),'/nologo','/target:exe','/out:'+str(exe),str(source)],capture_output=True,text=True,timeout=30,creationflags=subprocess.CREATE_NO_WINDOW)
  self.assertEqual(compiled.returncode,0,compiled.stdout+compiled.stderr)
  result=subprocess.run([str(exe),str(self.exe)],capture_output=True,text=True,timeout=12,creationflags=subprocess.CREATE_NO_WINDOW)
  self.assertEqual(result.returncode,0,result.stdout+result.stderr)
  self.assertIn('checkbox state readback',result.stdout)

 def test_capture_quality_rejects_blank_center_with_colored_border(self):
  env={**os.environ,'COWORK_TEST_HELPER':str(self.exe)}
  result=subprocess.run([powershell(),'-NoProfile','-NonInteractive','-Command',CAPTURE_PS],env=env,capture_output=True,text=True,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
  self.assertEqual(result.returncode,0,result.stdout+result.stderr)
  self.assertIn('capture classification',result.stdout)

CAPTURE_PS=r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
$type=[Reflection.Assembly]::LoadFrom($env:COWORK_TEST_HELPER).GetType('CoWorkNative')
$image=New-Object Drawing.Bitmap 100,100
$graphics=[Drawing.Graphics]::FromImage($image)
try {
 $graphics.Clear([Drawing.Color]::Black);$graphics.DrawRectangle([Drawing.Pens]::Magenta,0,0,99,99)
 $blank=[CoWorkNative]::AnalyzeCapture($image,$true)
 if($blank['capture_quality'] -ne 'uniform_or_unavailable_do_not_claim_visual_verification'){exit 1}
 $graphics.FillRectangle([Drawing.Brushes]::White,40,40,20,20)
 $rendered=[CoWorkNative]::AnalyzeCapture($image,$true)
 if($rendered['capture_quality'] -ne 'rendered_verify_visually'){exit 2}
 $failed=[CoWorkNative]::AnalyzeCapture($image,$false)
 if($failed['capture_quality'] -ne 'uniform_or_unavailable_do_not_claim_visual_verification'){exit 3}
 'capture classification'
} finally {$graphics.Dispose();$image.Dispose()}
"""

CHECKBOX_SMOKE=r"""
using System;
using System.Collections.Generic;
using System.Reflection;
using System.Runtime.InteropServices;

public static class CheckboxSmoke {
 static Type worker;
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr CreateWindowEx(uint ex,string cls,string name,uint style,int x,int y,int width,int height,IntPtr parent,IntPtr menu,IntPtr instance,IntPtr parameter);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr SendMessage(IntPtr hwnd,uint message,IntPtr wparam,IntPtr lparam);
 [DllImport("user32.dll")] static extern bool DestroyWindow(IntPtr hwnd);
 [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
 [DllImport("user32.dll")] static extern IntPtr GetFocus();
 [DllImport("user32.dll")] static extern IntPtr GetActiveWindow();
 [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
 static Dictionary<string,object> Call(string name,params object[] values){
  return (Dictionary<string,object>)worker.GetMethod(name,BindingFlags.Static|BindingFlags.NonPublic).Invoke(null,values);
 }
 static bool CheckScope(string name,params object[] values){
  return (bool)worker.GetMethod(name,BindingFlags.Static|BindingFlags.NonPublic).Invoke(null,values);
 }
 static void Assert(bool ok,string detail){if(!ok)throw new Exception(detail);}
 static IntPtr Control(IntPtr parent,int id,uint style) {
  var result=CreateWindowEx(0,"Button","Fixture checkbox",0x40000000U|style,0,0,100,25,parent,new IntPtr(id),IntPtr.Zero,IntPtr.Zero);
  Assert(result!=IntPtr.Zero,"fixture creation failed");
  return result;
 }
 public static void Main(string[] args) {
  worker=Assembly.LoadFrom(args[0]).GetType("CoWorkNative");
  foreach(int error in new int[]{5,1460,0,87}){
   var missing=Call("CheckStateResult",false,(ulong)0,error);
   Assert(missing["checked"]==null&&missing["checked_state"]==null&&(int)missing["checked_state_win32_error"]==error,"failed getter became unchecked");
   string expected=error==5?"WIN32_ACCESS_DENIED":error==1460?"WIN32_MESSAGE_TIMEOUT":"WIN32_MESSAGE_FAILED";
   Assert((string)missing["checked_state_error"]==expected,"incorrect error classification");
  }
  var invalid=Call("CheckStateResult",true,(ulong)19,0);
  Assert(invalid["checked"]==null&&invalid["checked_state"]==null&&(string)invalid["checked_state_error"]=="CHECK_STATE_UNRECOGNIZED","unexpected state became unchecked");
  var parent=CreateWindowEx(0,"Static","Own hidden checkbox fixture",0x80000000,0,0,300,300,IntPtr.Zero,IntPtr.Zero,IntPtr.Zero,IntPtr.Zero);
  Assert(parent!=IntPtr.Zero,"hidden parent creation failed");
  try{
   var focus=GetFocus();var active=GetActiveWindow();var foreground=GetForegroundWindow();
   for(int state=0;state<=2;state++){
    // Two disabled checkboxes plus one disabled three-state checkbox.
    uint style=state==2?6U:3U;
    var child=Control(parent,state+1,0x08000000U|style);
    uint pid=(uint)System.Diagnostics.Process.GetCurrentProcess().Id;
    Assert(CheckScope("ScopedButton",parent,pid,child),"same-process child button was excluded");
    Assert(!CheckScope("ScopedButton",parent,pid+1,child),"wrong PID admitted");
    // Set the known fixture state before the read-only test; no user window is touched.
    SendMessage(child,0xF1,new IntPtr(state),IntPtr.Zero);
    var before=SendMessage(child,0xF0,IntPtr.Zero,IntPtr.Zero);
    var node=Call("NativeNode",child);
    var after=SendMessage(child,0xF0,IntPtr.Zero,IntPtr.Zero);
    string expected=state==0?"unchecked":state==1?"checked":"indeterminate";
    Assert((string)node["checked_state"]==expected,"native check-state mismatch");
    Assert(state==2?node["checked"]==null:(bool)node["checked"]==(state==1),"native boolean mismatch");
    Assert(!(bool)node["enabled"]&&!IsWindowVisible(child),"fixture should remain disabled and hidden");
    Assert(before.ToInt64()==state&&after==before,"read changed checkbox state");
    var locator=(Dictionary<string,object>)node["locator"];
    Assert(locator.Count==5&&!locator.ContainsKey("checked_state")&&!locator.ContainsKey("checked"),"read changed locator identity");
   }
   var push=Control(parent,9,0);
   var edit=CreateWindowEx(0,"Edit","fixture edit",0x40000000,0,50,100,20,parent,new IntPtr(10),IntPtr.Zero,IntPtr.Zero);
   Assert(edit!=IntPtr.Zero,"edit fixture creation failed");
   Assert(!CheckScope("ScopedButton",parent,(uint)System.Diagnostics.Process.GetCurrentProcess().Id,edit),"edit admitted to elevated button scope");
   Assert(!CheckScope("ScopedButton",push,(uint)System.Diagnostics.Process.GetCurrentProcess().Id,parent),"nonchild admitted to elevated button scope");
   var argsScope=new Dictionary<string,object>{{"mode","shared"},{"op","snapshot"},{"target",new Dictionary<string,object>()},{"backend","native"},{"max_nodes",150}};
   Assert(CheckScope("NativeElevatable",argsScope),"native read not admitted");
   argsScope["backend"]="auto";Assert(!CheckScope("NativeElevatable",argsScope),"auto elevated read admitted");
   argsScope["backend"]="uia";Assert(!CheckScope("NativeElevatable",argsScope),"UIA elevated read admitted");
   argsScope["backend"]="native";argsScope["mode"]="private";Assert(!CheckScope("NativeElevatable",argsScope),"private elevated read admitted");
   argsScope["mode"]="shared";argsScope["output"]="fixture.png";Assert(!CheckScope("NativeElevatable",argsScope),"output path admitted by elevated read");
   var pushNode=Call("NativeNode",push);
   Assert(!pushNode.ContainsKey("checked_state"),"push button should not expose a checkbox state");
   Assert(GetFocus()==focus&&GetActiveWindow()==active,"fixture read moved thread focus or active window");
   var current=GetForegroundWindow();
   Assert(current!=parent&&current!=push&&current==foreground,"fixture read moved foreground");
  }finally{DestroyWindow(parent);}
  Console.WriteLine("checkbox state readback, no mutation/focus, and error classification passed");
 }
}
"""

PIPE_SMOKE=r"""
using System;
using System.IO;
using System.IO.Pipes;
using System.Reflection;
using System.Security.Principal;
using System.Threading;
using System.Diagnostics;

public static class PipeSmoke {
 static Type worker;
 static object Call(string name,params object[] values){return worker.GetMethod(name,BindingFlags.Static|BindingFlags.NonPublic).Invoke(null,values);}
 static void Assert(bool ok,string detail){if(!ok)throw new Exception(detail);}
 public static void Main(string[] args) {
  worker=Assembly.LoadFrom(args[0]).GetType("CoWorkNative");
  var self=Call("Token",Call("GetCurrentProcess"));
  var protectedField=self.GetType().GetField("Protected");
  Assert(!(bool)protectedField.GetValue(self),"normal process misclassified as protected");
  string name="CodexCowork-"+Guid.NewGuid().ToString("N");
  long deadline=(long)Call("EpochMilliseconds")+6000;
  Exception fault=null;
  using(var pipe=(NamedPipeServerStream)Call("CreateElevationPipe",name,self)) {
   var wait=pipe.BeginWaitForConnection(null,null);
   var thread=new Thread(()=>{
    try{
     using(var client=new NamedPipeClientStream(".",name,PipeDirection.InOut,PipeOptions.Asynchronous,TokenImpersonationLevel.Identification)){
      client.Connect(4000);
      byte[] request=(byte[])Call("ReceivePipe",client,deadline);
      Assert(request.Length==70000&&request[69999]==17,"client request mismatch");
      Call("SendPipe",client,new byte[]{5,8,13},deadline);
     }
    }catch(Exception error){fault=error;}
   });
   thread.Start();
   Call("AwaitPipe",wait,deadline);pipe.EndWaitForConnection(wait);
   object[] identify={pipe.SafePipeHandle,(uint)0};
   Assert((bool)Call("GetNamedPipeClientProcessId",identify)&&(uint)identify[1]==(uint)Process.GetCurrentProcess().Id,"client PID mismatch");
   byte[] raw=new byte[70000];raw[69999]=17;Call("SendPipe",pipe,raw,deadline);
   byte[] response=(byte[])Call("ReceivePipe",pipe,deadline);
   Assert(response.Length==3&&response[2]==13,"server response mismatch");
   thread.Join(1000);
   if(fault!=null)throw fault;
  }
  foreach(int error in new int[]{5,1460,0,87}) {
   foreach(bool partial in new bool[]{false,true}) {
    object failure=Call("MessageFailure",error,(uint)0x111,true,partial);
    bool unknown=(bool)failure.GetType().GetField("MayHaveRun").GetValue(failure);
    Assert(unknown==(partial||error!=5),"native mutation error classification");
   }
  }
  Console.WriteLine("pipe exchange, peer PID, token protection and native error classification passed");
 }
}


"""
if __name__=='__main__':unittest.main()
