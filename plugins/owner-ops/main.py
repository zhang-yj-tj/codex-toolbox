"""Owner operations: private inventory, shared credentials, SSH and native gateway tools."""
from pathlib import Path
import argparse,json,os,re,subprocess,sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from ownerops.state import default_home,Store,profile,atomic
from ownerops import runtime,VERSION
CURRENT_HOME=default_home()

def tools():
 def tool(name,description,properties=None,required=None,readonly=False):
  return {'name':name,'description':description,'inputSchema':{'type':'object','properties':properties or {},'required':required or [],'additionalProperties':False},'annotations':{'readOnlyHint':readonly,'destructiveHint':not readonly}}
 s={'type':'string'};obj={'type':'object'}
 return [tool('devices','List configured private device endpoints and shared credential availability. DPAPI_UNAVAILABLE means the current-user DPAPI operation failed; see recovery guidance.',readonly=True),
  tool('login','Check the selected private SSH device credentials or request the safe local visual login. Existing saved credentials are reused by default. Use reauthenticate=true with an exact device after known authentication rejection or explicit user-requested credential replacement.',{'device':s,'request_id':s,'reauthenticate':{'type':'boolean'}}),
  tool('services','Read the observed service inventory, explicitly marked cached.',{'device':s},readonly=True),
  tool('inspect_device','Read a fixed live host view; no configuration changes.',{'device':s,'view':{'type':'string','enum':['identity','services','listeners','projects']}},['device'],True),
  tool('router_read','Read inspected native router rules, cflow live flow monitoring, forwards, WireGuard or system logs; never clears logs.',{'family':s,'param':obj},['family'],True),
  tool('gateway_routes','Read current listeners/routes from the real gateway; secret values are redacted.',readonly=True),
  tool('prepare_command','Prepare PowerShell code (Windows) or POSIX shell code for the explicit task and its readback. Long scripts use a short exec request and SSH stdin. Uses the configured project root unless the user specifies another working directory; does not execute during preview.',{'device':s,'command':s,'requested_scope':s,'readback_command':s,'expect':s,'working_directory':s},['device','command','requested_scope','readback_command']),
  tool('prepare_gateway','Plan paired internal/public routes. Internal has no SSO. Public SSO needs the owner explicit choice unless already recorded. internal_only disables the corresponding public exposure.',{'service':s,'target':s,'public_sso':{'type':'boolean'},'internal_only':{'type':'boolean'},'lan_route_id':s,'public_route_id':s},['service','target']),
  tool('prepare_forward','Plan native port forwarding from current firmware data; no write occurs during preview.',{'action':{'type':'string','enum':['add','edit','delete']},'fields':obj,'rule_id':{'type':'integer'}},['action']),
  tool('apply_plan','Apply only an explicitly authorized, matching preview once. Never replays unknown/running effects; reads back the result.',{'operation_id':s,'plan_hash':s},['operation_id','plan_hash']),
  tool('operation_status','Read the committed receipt even during another apply. Reconcile gateway effects only with the operation lock; a busy snapshot defers reconciliation and never resubmits.',{'operation_id':s},['operation_id'],True),
  tool('iframe_audit','Check configured owner web origins for ancestry/header/redirect issues; preserve www outer protection and require browser acceptance for real authenticated framing.',{'url':s,'parent':s},['url'],True)]

def login_request(home,device=None,request_id=None,reauthenticate=False):
 from ownerops.setup_ui import login_status
 if type(reauthenticate) is not bool or reauthenticate and not device:
  raise ValueError('Reauthentication requires a selected private SSH device')
 result=login_status(home,device)
 result.update(manual_entry=str(ROOT/'main.py'),manual_args=['--home',str(Path(home).resolve())])
 if reauthenticate and result['state']=='ready':
  result.update(state='interaction_required',configured=False,window_requested=True,reauthentication_requested=True,
                existing_credential_retained=True)
 if result['state']=='interaction_required':
  import importlib.util
  spec=importlib.util.spec_from_file_location('owner_ops_owned_login_launcher',ROOT/'interaction_launcher.py')
  launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)
  result.update(launcher.launch(purpose='login',home=home,device=device,request_id=request_id))
  if result.get('error_code')=='INTERACTION_STATE_BUSY':
   result.pop('manual_entry',None);result.pop('manual_args',None)
 return result

def dispatch(home,name,args):
 if name=='login':return login_request(home,**args)
 from ownerops.operations import Ops
 from ownerops.state import OperationBusy
 engine=Ops(home)
 mapping={'devices':engine.devices,'services':engine.services,'inspect_device':engine.inspect,'router_read':engine.router_read,'gateway_routes':engine.routes,'prepare_command':engine.prepare_command,'prepare_gateway':engine.prepare_gateway,'prepare_forward':engine.prepare_forward,'apply_plan':engine.apply,'operation_status':engine.operation_status}
 if name=='iframe_audit':
  from ownerops.frames import audit
  value=audit(engine.profile(),**args)
 elif name in mapping:
  try:value=mapping[name](**args)
  except OperationBusy:
   return {'state':'waiting','retry_after_ms':1000,'operation_id':args.get('operation_id'),'operation_status_required':True}
  except ValueError as error:
   missing=re.fullmatch(r'CREDENTIAL_REQUIRED: use masked setup for ([a-z][a-z0-9-]{0,63})',str(error))
   rejected=re.fullmatch(r'AUTHENTICATION_FAILED: saved credential retained; explicitly reauthenticate ([a-z][a-z0-9-]{0,63})',str(error))
   if (missing or rejected) and name in {'inspect_device','gateway_routes','prepare_command','prepare_gateway','apply_plan'}:
    if name=='apply_plan' and engine.journal.get(args['operation_id'])['state']!='prepared':raise
    result=login_request(home,rejected.group(1),reauthenticate=True) if rejected else login_request(home,missing.group(1))
    result.update(operation_performed=False,login_required=True)
    if name=='apply_plan':result.update(operation_id=args['operation_id'],operation_status_required=True)
    return result
   raise
 else:raise ValueError('Unknown operations tool')
 return engine.store.redact(value)
def mcp(home):
 store=Store(home)
 for line in sys.stdin:
  try:
   if len(line)>1024*1024:raise ValueError('MCP request too large')
   request=json.loads(line);ident=request.get('id');method=request.get('method')
   if ident is None:continue
   if method=='initialize':
    requested=request.get('params',{}).get('protocolVersion');supported={'2024-11-05','2025-03-26','2025-06-18','2025-11-25'}
    value={'protocolVersion':requested if requested in supported else '2025-03-26','capabilities':{'tools':{}},'serverInfo':{'name':'owner-ops','version':VERSION}}
   elif method=='ping':value={}
   elif method=='tools/list':value={'tools':tools()}
   elif method=='tools/call':
    params=request.get('params',{})
    try:
     result=dispatch(home,params.get('name'),params.get('arguments',{}));value={'content':[{'type':'text','text':json.dumps(result,ensure_ascii=False)}]}
    except Exception as error:
     payload=store.error_payload(error);message=payload['error']
     if 'recovery' in payload:message+='\n'+payload['recovery']
     value={'isError':True,'content':[{'type':'text','text':message}]}
     if 'error_code' in payload:value['structuredContent']=payload
   else:
    print(json.dumps({'jsonrpc':'2.0','id':ident,'error':{'code':-32601,'message':'Unknown method'}}),flush=True);continue
   print(json.dumps({'jsonrpc':'2.0','id':ident,'result':value},ensure_ascii=False),flush=True)
  except Exception as error:
   print(json.dumps({'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Invalid request'}}),flush=True)
def gui(home, *, root_factory=None):
 import queue,threading,tkinter as tk
 from tkinter import ttk,filedialog
 root=(root_factory or tk.Tk)();root.title('我的运维工具箱');root.geometry('820x490');frame=ttk.Frame(root,padding=12);frame.pack(fill='both',expand=True)
 output=tk.Text(frame,wrap='word',height=19);output.pack(fill='both',expand=True);bar=ttk.Frame(frame);bar.pack(pady=8);events=queue.Queue();buttons=[];busy=False
 def show(value):output.delete('1.0','end');output.insert('end',json.dumps(value,ensure_ascii=False,indent=2))
 def action(fn):
  nonlocal busy
  if busy:return
  busy=True
  for b in buttons:b.configure(state='disabled')
  show({'status':'处理中，请勿重复操作'})
  def worker():
   try:events.put(fn())
   except Exception as error:events.put(Store(home).error_payload(error))
  threading.Thread(target=worker,daemon=True).start()
 def poll():
  nonlocal busy
  try:
   show(events.get_nowait());busy=False
   for b in buttons:b.configure(state='normal')
  except queue.Empty:pass
  root.after(100,poll)
 def import_profile():
  name=filedialog.askopenfilename(title='选择本机私有设备清单',filetypes=[('JSON','*.json')])
  if name:action(lambda:install_profile(home,Path(name)))
 def setup():
  from ownerops.setup_ui import credential_window
  credential_window(root,home)
 for label,fn in [('状态',lambda:action(lambda:{'runtime':runtime.status(home),'profile_present':(Path(home)/'inventory.json').exists()})),('准备离线环境',lambda:action(lambda:runtime.prepare(home))),('设备清单',lambda:action(lambda:dispatch(home,'devices',{}))),('首次凭据',setup),('导入私有清单',import_profile)]:
  b=ttk.Button(bar,text=label,command=fn);b.pack(side='left',padx=4);buttons.append(b)
 show({'runtime':runtime.status(home),'profile_present':(Path(home)/'inventory.json').exists(),'note':'账号、地址及密钥引用保存在本机；市场包不包含这些资料。'});poll();root.mainloop()
def install_profile(home,path):
 import tempfile
 data=json.loads(Path(path).read_text(encoding='utf-8'))
 def check(v):
  if isinstance(v,dict):
   for k,x in v.items():
    if k.lower() in ('password','passwd','secret','token','private_key','key_passphrase','login_payload'):raise ValueError('Credentials do not belong in an inventory; use the encrypted setup')
    check(x)
  elif isinstance(v,list):
   for x in v:check(x)
 check(data)
 with tempfile.TemporaryDirectory() as d:atomic(Path(d)/'inventory.json',data);profile(d)
 target=Path(home)/'inventory.json'
 if target.exists():atomic(Path(home)/'inventory-before-import.json',json.loads(target.read_text(encoding='utf-8')))
 atomic(target,data);return {'imported':True,'devices':len(data['devices']),'credentials_modified':False}
def main():
 global CURRENT_HOME
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--home',type=Path,default=default_home());parser.add_argument('action',nargs='?',choices=['prepare','status','setup','login','mcp','call','import-profile']);parser.add_argument('--tool');parser.add_argument('--input',type=Path);parser.add_argument('--arguments',default='{}');parser.add_argument('--device');parser.add_argument('--request-id');parser.add_argument('--reauthenticate',action='store_true');args=parser.parse_args()
 CURRENT_HOME=args.home
 if args.action=='prepare':result=runtime.prepare(args.home)
 elif args.action=='status':result={'runtime':runtime.status(args.home),'profile_present':(args.home/'inventory.json').exists()}
 elif args.action=='import-profile':result=install_profile(args.home,args.input)
 elif args.action=='login':result=login_request(args.home,args.device,args.request_id,reauthenticate=args.reauthenticate)
 elif args.action in (None,'setup'):
  if runtime.status(args.home)['prepared'] and Path(sys.prefix).resolve()!=runtime.interpreter(args.home).parent.parent.resolve():
   return subprocess.call([str(runtime.interpreter(args.home)),'-I','-X','utf8','-B',str(ROOT/'main.py'),*sys.argv[1:]],
    env={k:v for k,v in os.environ.items() if k.upper() not in ('PYTHONPATH','PYTHONHOME')},
    stdin=sys.stdin,stdout=sys.stdout,stderr=sys.stderr,**runtime.venv_process_options())
  if args.action=='setup':
   from ownerops.setup_ui import credential_window
   return credential_window(None,args.home,device=args.device)
  return gui(args.home)
 else:
  if not runtime.status(args.home)['prepared']:raise ValueError('Prepare the offline environment after an explicit install request; MCP startup does not install anything')
  executable=runtime.interpreter(args.home)
  if Path(sys.prefix).resolve()!=(executable.parent.parent).resolve():
   return subprocess.call([str(executable),'-I','-X','utf8','-B',str(ROOT/'main.py'),*sys.argv[1:]],
    env={k:v for k,v in os.environ.items() if k.upper() not in ('PYTHONPATH','PYTHONHOME')},
    stdin=sys.stdin,stdout=sys.stdout,stderr=sys.stderr,**runtime.venv_process_options())
  if args.action=='mcp':return mcp(args.home)
  result=dispatch(args.home,args.tool,json.loads(args.input.read_text(encoding='utf-8')) if args.input else json.loads(args.arguments))
 print(json.dumps({'ok':True,'result':result},ensure_ascii=False));return 0
if __name__=='__main__':
 if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
 try:raise SystemExit(main())
 except Exception as error:
  print(json.dumps({'ok':False,**Store(CURRENT_HOME).error_payload(error)},ensure_ascii=False),file=sys.stderr)
  if len(sys.argv)==1:
   try:input('按 Enter 关闭……')
   except EOFError:pass
  raise SystemExit(1)
