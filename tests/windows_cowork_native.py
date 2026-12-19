from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json,sys,time,uuid,os,subprocess
import argparse,shutil
parser=argparse.ArgumentParser(description="Opt-in real Windows background control acceptance; own fixtures only")
parser.add_argument('--work-dir',type=Path,required=True);parser.add_argument('--private',action='store_true');options=parser.parse_args()
repo=Path(__file__).resolve().parents[1];plugin=repo/'plugins/windows-cowork'
base=options.work_dir.resolve();base.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(plugin))
framework=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319'
for fixture in ('NativeTaskbarFixture','WpfFixture'):
 command=[str(framework/'csc.exe'),'/nologo','/target:winexe','/out:'+str(base/(fixture+'.exe'))]
 if fixture=='WpfFixture':
  command+=['/reference:'+str(framework/'WPF'/name) for name in ('PresentationFramework.dll','PresentationCore.dll','WindowsBase.dll','UIAutomationTypes.dll')]
  command+=['/reference:'+str(framework/'System.Xaml.dll')]
 command+=[str(repo/'tests/fixtures'/('windows-'+fixture+'.cs'))]
 subprocess.run(command,check=True,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
from cowork.engine import Engine
run=base/('accept-'+uuid.uuid4().hex[:10]);run.mkdir()
engine=Engine(run/'runtime');results=[];sessions=[]
try:
 private=options.private
 fixture=base/('WpfFixture.exe' if private else 'NativeTaskbarFixture.exe')
 for index in range(2):
  options={'mode':'private'} if private else {}
  session=engine.new_session(engine.prepare_session()['session_ticket'],'create-'+str(index),label='own fixture '+str(index),**options);sessions.append(session)
  cap={k:session[k] for k in ('session_id','session_key')};out=run/str(index);out.mkdir()
  launch=engine.launch_app(**cap,request_id='launch',executable=str(fixture),arguments=[str(out)],independent_instance=True)
  print('launch',index,launch['state'],launch['result']['interaction'],flush=True)
  assert launch['state']=='completed',launch
  session['test_pid']=launch['result']['pid']
  target=next(w for w in engine.list_windows(**cap)['windows'] if w['pid']==session['test_pid'])
  assert target['taskbar_eligible'] and not target['topmost'],target
  lease=engine.claim_window(**cap,window_ref=target['window_ref'])['window_lease'];session['test_lease']=lease
  snapshot=engine.inspect_window(**cap,window_lease=lease)
  print('snapshot',index,'elements',len(snapshot['elements']),'uia_error',snapshot.get('uia_diagnostic'),flush=True)
  assert not snapshot.get('uia_unavailable'),snapshot
  edits=[(v['element_id'],v) for v in snapshot['elements'] if 'set_value' in v['patterns'] and v['automation_id']==('input' if private else '1001')]
  buttons=[(v['element_id'],v) for v in snapshot['elements'] if 'invoke' in v['patterns'] and 'Commit' in v['name']]
  assert edits and buttons and edits[0][1]['backend']==('windows-mcp-uia' if private else 'win32'),snapshot
  session['test_snapshot']=snapshot;session['test_edit']=edits[0][0];session['test_button']=buttons[0][0]
 if not private:
  taskbar=subprocess.run([sys.executable,'-B',str(repo/'tests/fixtures/windows-check-taskbar.py'),str(plugin),str(run/'taskbar-cache')],capture_output=True,text=True,timeout=20)
  print('taskbar',taskbar.returncode,taskbar.stdout,taskbar.stderr[-300:],flush=True)
  assert taskbar.returncode==0,'Actual taskbar items were not verified'
 def control(session):
  cap={k:session[k] for k in ('session_id','session_key')};value='background-'+session['label']
  common={**cap,'window_lease':session['test_lease'],'snapshot_id':session['test_snapshot']['snapshot_id']}
  result={'expected':value}
  try:
   for name,fn in (
    ('edit',lambda:engine.control(**common,element_id=session['test_edit'],request_id='edit',action='set_value',text=value)),
    ('click',lambda:engine.control(**common,element_id=session['test_button'],request_id='commit',action='invoke')),
    ('capture',lambda:engine.screenshot(**cap,window_lease=session['test_lease'],request_id='capture')),
   ):
    result[name]=fn()
    if result[name]['state']!='completed':
     session['stop_writes']=True
     print('operation stopped',session['label'],name,json.dumps(result[name],ensure_ascii=True),flush=True)
     return result
  except Exception as error:
   session['stop_writes']=True
   print('operation exception; stopped',session['label'],type(error).__name__,str(error),flush=True)
   result['exception']=str(error)
  return result
 with ThreadPoolExecutor(2) as pool:results=list(pool.map(control,sessions))
 for index,result in enumerate(results):
  for op in ('edit','click','capture'):assert op in result and result[op]['state']=='completed',result
  assert (run/str(index)/'committed.txt').read_text(encoding='utf-8-sig')==result['expected'],result
 report={'passed':True,'run':str(run),'mode':'private' if private else 'shared-default','windows_mcp_real_actions':private,'concurrent_sessions':2,'results':results}
 (run/'RESULT.json').write_text(json.dumps(report,indent=2),encoding='utf8');print('PASSED',str(run),flush=True)
finally:
 for session in sessions:
  cap={k:session[k] for k in ('session_id','session_key')}
  if 'test_lease' in session:
   try:
    if not session.get('stop_writes'):
     closed=engine.close_window(**cap,window_lease=session['test_lease'],request_id='close')
     print('cleanup',closed,flush=True)
     if closed['state']!='completed':session['stop_writes']=True
     else:
      time.sleep(0.5)
      remaining=[w for w in engine.list_windows(**cap)['windows'] if w['pid']==session['test_pid']]
      print('cleanup readback',session['label'],'remaining',len(remaining),flush=True)
    else:print('cleanup skipped unknown window; fixture has its own timeout',session['label'],flush=True)
    engine.release_window(**cap,window_lease=session['test_lease'])
   except Exception as error:print('cleanup diagnostic',str(error),flush=True)
  try:engine.close_session(**cap)
  except Exception as error:print('session cleanup diagnostic',str(error),flush=True)
 engine.shutdown()
