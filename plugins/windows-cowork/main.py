"""Windows background sharing MCP; no global mouse/keyboard or focus commands."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import argparse,json,sys,threading
from cowork.engine import Engine
from cowork import VERSION
from cowork.state import home,TicketPreparationError

def tools():
 s={'type':'string'};i={'type':'integer'};b={'type':'boolean'};cap={'session_id':s,'session_key':s};window={**cap,'window_lease':s};write={**window,'request_id':s}
 def t(name,description,p=None,required=None,read=False):return {'name':name,'description':description,'inputSchema':{'type':'object','properties':p or {},'required':required or [],'additionalProperties':False},'annotations':{'readOnlyHint':read,'idempotentHint':name not in ('prepare_session','claim_window'),'destructiveHint':name in ('control','close_window','launch_app','window_state'),'openWorldHint':name in ('control','launch_app')}}
 return [t('health','Preferred owner controller for Windows desktop GUI when no reliable app adapter applies. Task-authorized control and ordinary new-window use need no repeated plugin confirmation. Read availability without starting apps, compiling or creating state.',read=True),
 t('prepare_session','Create a server-generated ticket for THIS conversation. Do not reuse another conversation ticket or capability. A broker failure reports the stage, ticket outcome and whether to check state access. Never automatically repeat this call after a failure or missing receipt.'),
 t('new_session','Create this conversation capability. shared (default): normal taskbar-visible windows launched without activation and lowered behind other windows, plus explicitly selected existing windows. private (opt-in): separate desktop, absent from current taskbar. Does not switch desktop or launch an app.',{'session_ticket':s,'request_id':s,'mode':{'type':'string','enum':['private','shared']},'label':s},['session_ticket','request_id']),
 t('session_status','Read this owned session leases, recent action states and artifact directories. A private desktop is not a VM or account/data isolation.',cap,list(cap),True),
 t('list_windows','List windows only on this session desktop; returns short-lived opaque window_ref. No global screen capture or foreground activation.',cap,list(cap),True),
 t('claim_window','Exclusively lease a window and owned dialogs across chats. Use wait_ms=10000 for automatic acquisition on release. If state=waiting, continue waiting with the same reference while needed. Never retry a mutation to wait.',{**cap,'window_ref':s,'wait_ms':{'type':'integer','minimum':0,'maximum':15000,'default':3000}},[*cap,'window_ref']),
 t('window_state','Change only the verified leased background window. Minimize without activation, restore a minimized window behind others, or lower it. No foreground group or physical input. Check state, minimized and interaction. Reinspect controls after a change.',{**write,'action':{'type':'string','enum':['minimize','restore_background','send_to_back']}},[*write,'action']),
 t('find_apps','Find matching local executable registrations in Windows App Paths by name. Verify the returned path before launch. No shortcut or shell execution.',{'query':s},['query'],True),
  t('inspect_window','Inspect bounded controls without focusing the window. For an Edge or Chrome window created in this stdio session with browser_url, auto or browser returns page controls. Other shared UIA windows stay read-only. Use control on a fresh element and read the result back. Password values are masked. backend=native with request_elevation=true permits one UAC inspection of same-process native buttons.',{**window,'backend':{'type':'string','enum':['auto','uia','native','browser']},'max_nodes':i,'request_elevation':b},list(window),True),
 t('control','Perform a supported background semantic action on a fresh owned element. No SendInput, coordinates, key presses, clipboard, SetFocus or foreground fallback. Current user foreground group is blocked. User-requested task controls and ordinary use of task-owned new windows need no repeated plugin confirmation. Task/data scope and technical guards still apply; providers can fail or self-activate. If a verified same-user administrator window needs elevation, request_elevation=true permits one native shared-mode action via Windows UAC. Reuse neither an unknown receipt nor its intent.',{**write,'snapshot_id':s,'element_id':s,'action':{'type':'string','enum':['set_value','invoke','toggle','select','expand','collapse','set_range','scroll']},'text':s,'number':{'type':'number'},'horizontal':i,'vertical':i,'request_elevation':b},[*write,'snapshot_id','element_id','action']),
 t('screenshot','For a browser_url window capture only its web viewport (no toolbar or native dialogs). Otherwise use PrintWindow on the leased window and check capture_quality. Never capture the user display or restore a minimized window. Verify images visually.',write,list(write)),
 t('launch_app','Use exactly one local executable path or unique exact app_name from find_apps. For an independent background Edge/Chrome window, pass browser_url (HTTP/S), with no other arguments or working directory. Only this fresh window supports inspect_window backend=browser and control invoke. It uses no personal profile. Close disposable browser windows before ending the MCP. Otherwise launch the installed local .exe needed for the authorized task without repeated plugin confirmation on this desktop with SW_SHOWNOACTIVATE; lower newly owned normal windows without activation. Shared mode keeps ordinary taskbar behavior; apps may ignore startup flags. For self-owned, cooperative single-root Tk 8.6 apps explicitly integrate cowork.tk_host.BackgroundTk, then launch that app normally. Known direct raw Tk roots are still rejected before launch; never relaunch a known unsafe entry. Existing windows cannot be moved. If the app is already running, independent_instance=true requires verified separate-instance support/arguments; otherwise refuse possible forwarding. Inspect actual windows afterward.',{**cap,'request_id':s,'executable':s,'app_name':s,'browser_url':s,'arguments':{'type':'array','items':s},'working_directory':s,'independent_instance':b},[*cap,'request_id']),
 t('operation_status','Read this owned action receipt. Unknown actions are not replayed, even with a new request ID. Completed means provider returned, not business-task acceptance.',{**cap,'operation_id':s},[*cap,'operation_id'],True),
 t('close_window','Only for an authorized close: post WM_CLOSE to the owned background window. Never kill processes, discard unsaved work, accept a save dialog or close another conversation window. Read back app state afterward. request_elevation=true permits one verified same-user native shared-mode close via Windows UAC.',{**write,'request_elevation':b},list(write)),
 t('release_window','Release this owned lease, preserving the app and its files.',window,list(window)),
 t('close_session','Close this capability after releasing its leases. Private windows must first be explicitly finished/closed; no process is killed, input desktop switched or output deleted.',cap,list(cap)),
 t('resume_session','Resume only this conversation closed capability, for its preserved private work. Requires its original session_id/key; never takes over another conversation.',cap,list(cap))]

def validate(name,args):
 definitions={t['name']:t['inputSchema'] for t in tools()}
 if name not in definitions or not isinstance(args,dict):raise ValueError('UNKNOWN_TOOL_OR_ARGUMENTS')
 spec=definitions[name]
 if set(args)-set(spec['properties']) or set(spec['required'])-set(args):raise ValueError('MISSING_OR_UNEXPECTED_ARGUMENTS')
 for key,value in args.items():
  typ=spec['properties'][key]['type']
  if typ=='string' and (not isinstance(value,str) or len(value)>(65536 if key=='text' else 32768) or '\0' in value):raise ValueError('INVALID_TEXT_ARGUMENT')
  if typ=='integer' and type(value)is not int:raise ValueError('INTEGER_REQUIRED')
  if typ=='boolean' and type(value)is not bool:raise ValueError('BOOLEAN_REQUIRED')
  if typ=='number' and type(value)not in (float,int):raise ValueError('NUMBER_REQUIRED')
  if typ=='array' and (not isinstance(value,list) or len(value)>100 or any(not isinstance(v,str) or len(v)>8192 or '\0' in v for v in value)):raise ValueError('INVALID_ARGUMENT_LIST')
  if 'enum' in spec['properties'][key] and value not in spec['properties'][key]['enum']:raise ValueError('INVALID_ENUM')

def dispatch(engine,name,args):
 validate(name,args)
 if name=='claim_window':args={'wait_ms':3000,**args}
 return getattr(engine,name)(**args)

def serve(engine):
 output=threading.Lock()
 # MCP messages are UTF-8 JSON lines, independent of the Windows pipe code page.
 source=sys.stdin.buffer;destination=sys.stdout.buffer
 def emit(value):
  data=(json.dumps(value,ensure_ascii=False)+'\n').encode('utf-8')
  with output:
   destination.write(data)
   destination.flush()
 def handle(request):
  ident=request.get('id');method=request.get('method')
  if ident is None:return
  if method=='initialize':
   version=request.get('params',{}).get('protocolVersion','2025-11-25')
   if version not in ('2024-11-05','2025-03-26','2025-06-18','2025-11-25'):version='2025-11-25'
   result={'protocolVersion':version,'capabilities':{'tools':{}},'serverInfo':{'name':'windows-cowork','version':VERSION}}
  elif method=='ping':result={}
  elif method=='tools/list':result={'tools':tools()}
  elif method=='tools/call':
   params=request.get('params',{})
   try:result={'content':[{'type':'text','text':json.dumps(dispatch(engine,params.get('name'),params.get('arguments',{})),ensure_ascii=False)}]}
   except TicketPreparationError as error:result={'isError':True,'content':[{'type':'text','text':json.dumps(error.diagnostic)}]}
   except Exception as error:result={'isError':True,'content':[{'type':'text','text':str(error) if isinstance(error,(ValueError,OSError)) else 'WINDOWS_COWORK_INTERNAL_ERROR; no action was retried'}]}
  else:emit({'jsonrpc':'2.0','id':ident,'error':{'code':-32601,'message':'Unknown method'}});return
  emit({'jsonrpc':'2.0','id':ident,'result':result})
 # Bound queued requests as well as active workers. No single global current window.
 pending=threading.BoundedSemaphore(16)
 with ThreadPoolExecutor(max_workers=4) as pool:
  for raw in source:
   try:
    line=raw.decode('utf-8')
    if len(line)>1000000:raise ValueError('MCP request too large')
    request=json.loads(line)
    if not isinstance(request,dict) or request.get('jsonrpc')!='2.0' or not isinstance(request.get('method'),str):raise ValueError('Invalid JSON-RPC request')
    pending.acquire()
    def job(value=request):
     try:handle(value)
     finally:pending.release()
    pool.submit(job)
   except (ValueError,TypeError):emit({'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Invalid request'}})

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--home',type=Path,default=home());parser.add_argument('--stdio',action='store_true');parser.add_argument('--request',type=Path);parser.add_argument('--request-stdin',action='store_true');args=parser.parse_args();engine=Engine(args.home)
 try:
  if args.stdio:serve(engine)
  elif args.request or args.request_stdin:
   raw=sys.stdin.buffer.read(1000001) if args.request_stdin else args.request.read_bytes()
   if len(raw)>1000000:raise ValueError('REQUEST_TOO_LARGE')
   data=json.loads(raw)
   if data['name']=='launch_app' and 'browser_url' in data.get('arguments',{}):raise ValueError('BROWSER_PERSISTENT_STDIO_REQUIRED')
   print(json.dumps(dispatch(engine,data['name'],data.get('arguments',{})),ensure_ascii=False))
  else:print(json.dumps(engine.health(),ensure_ascii=False))
 finally:engine.shutdown()
if __name__=='__main__':
 try:main()
 except TicketPreparationError as error:
  print(json.dumps(error.diagnostic),file=sys.stderr);raise SystemExit(1)
 except Exception as error:
  print(json.dumps({'error':str(error) if isinstance(error,(ValueError,OSError)) else 'WINDOWS_COWORK_STARTUP_FAILED'}),file=sys.stderr);raise SystemExit(1)
