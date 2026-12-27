"""Conversation-owned windows; no foreground fallback and no hardware input API."""
from pathlib import Path
import hashlib,json,os,secrets,struct,subprocess,threading,time,uuid
from .state import State,home,digest
from . import VERSION
from .backend import Backend,BackendError,plain,stop_observed
from .tk_preflight import check_shared_tk

class Engine:
 # Keep at least two stdio workers available for independent work and releases.
 _wait_slots=threading.BoundedSemaphore(2)
 def __init__(self,folder=None,backend=None,state=None):
  self.home=Path(folder or home()).resolve();self.state=state or State(self.home);self.backend=backend or Backend(self.home);self.owner=uuid.uuid4().hex
 def health(self):return {'plugin':'windows-cowork','version':VERSION,**self.backend.health(),'plugin_confirmation_required':False,'note':'No plugin confirmation prompts; OS/host authentication and authorization still apply. Health does not prove installation/loading or app compatibility.'}
 def prepare_session(self):return self.state.ticket(self.owner)
 def new_session(self,session_ticket,request_id,mode='shared',label=''):
  result=self.state.create(session_ticket,request_id,self.owner,mode,label);record=self.state.session(result['session_id'],result['session_key'])
  self.backend.desktops.ensure(record)
  for key in ('input_dir','output_dir'):plain(result[key]).mkdir(parents=True,exist_ok=True)
  result['notice']='Private Win32 desktop is not a virtual machine or a separate account. Existing windows cannot be moved into it. Shared windows use background patterns with provider-specific limits.'
  return result
 def session(self,session_id,session_key):return self.state.session(session_id,session_key)
 def session_status(self,session_id,session_key):return self.state.status(session_id,session_key)
 def resume_session(self,session_id,session_key):
  result=self.state.resume(session_id,session_key);self.backend.desktops.ensure(self.session(session_id,session_key));return result
 def list_windows(self,session_id,session_key):
  session=self.session(session_id,session_key);result=self.backend.call(session,'list')
  return {'windows':self.state.discover(session_id,session_key,result['windows']),'interaction':result.get('interaction',{}),'mode':session['mode']}
 def claim_window(self,session_id,session_key,window_ref,wait_ms=0):
  if type(wait_ms)is not int or not 0<=wait_ms<=15000:raise ValueError('WAIT_MS_OUT_OF_RANGE')
  if not wait_ms:return self.state.claim(session_id,session_key,window_ref)
  if not self._wait_slots.acquire(blocking=False):
   return {'state':'waiting','reason':'WAIT_SLOTS_BUSY','window_ref':window_ref,'retry_after_ms':500}
  try:return self._wait_claim(session_id,session_key,window_ref,wait_ms)
  finally:self._wait_slots.release()
 def _wait_claim(self,session_id,session_key,window_ref,wait_ms):
  deadline=time.monotonic()+wait_ms/1000
  while True:
   try:return self.state.claim(session_id,session_key,window_ref)
   except ValueError as error:
    reason=str(error).split(':')[0]
    if reason not in ('WINDOW_BUSY','WINDOW_OPERATION_RUNNING'):raise
    remaining=deadline-time.monotonic()
    if remaining<=0:
     return {'state':'waiting','reason':reason,'window_ref':window_ref,'retry_after_ms':500,
             'notice':'Only lease acquisition is pending. Continue claim_window with this reference. If stale, list and verify the same target again.'}
    time.sleep(min(.25,remaining))
 def window_state(self,session_id,session_key,window_lease,request_id,action):
  if action not in ('minimize','restore_background','send_to_back'):raise ValueError('INVALID_WINDOW_STATE')
  session=self.session(session_id,session_key)
  target=self.state.window(session_id,session_key,window_lease)
  intent={'operation':'window_state','target':target['identity'],'action':action}
  return self.perform(session_id,session_key,request_id,session,'window_state',intent,window_lease,target=target,action=action)
 def inspect_window(self,session_id,session_key,window_lease,backend='auto',max_nodes=150,request_elevation=False):
  if backend not in ('auto','uia','native','browser') or type(max_nodes)is not int or not 1<=max_nodes<=300 or type(request_elevation)is not bool:raise ValueError('INVALID_INSPECTION_OPTIONS')
  session=self.session(session_id,session_key);target=self.state.window(session_id,session_key,window_lease)
  if request_elevation and (backend!='native' or session['mode']!='shared'):raise ValueError('ELEVATION_NATIVE_SHARED_ONLY')
  elevation={'request_elevation':True,'dispatch_deadline':int((time.time()+35)*1000)} if request_elevation else {}
  try:result=self.backend.call(session,'snapshot',target=target,backend=backend,max_nodes=max_nodes,**elevation)
  except BackendError as error:
   if stop_observed(error.details):self.state.stop_inspection(session_id,session_key,window_lease)
   raise
  if stop_observed(result.get('interaction',{})):
   self.state.stop_inspection(session_id,session_key,window_lease)
   return {'interaction':result['interaction'],'elements':[],'snapshot_id':None,'stopped':True,
           'notice':'Possible interference during inspection. Stop using this window and release its lease.'}
  if session['mode']=='shared':
   for node in result['nodes']:
    if node['locator']['kind']=='windows-mcp-uia':
     node['provider_patterns']=node['patterns'];node['patterns']=[];node['write_limitation']='UIA providers can activate the window; use an application adapter or explicitly chosen private desktop.'
  snapshot=self.state.snapshot(session_id,session_key,window_lease,result.pop('nodes'))
  return {**result,**snapshot}
 def operation_status(self,session_id,session_key,operation_id):return self.state.operation(session_id,session_key,operation_id)
 def perform(self,sid,key,request,session,op,intent,lease='',preflight=None,**payload):
  record,send=self.state.begin(sid,key,request,intent,lease)
  if not send:return record
  if preflight:
   try:preflight()
   except (OSError,ValueError) as error:return self.state.finish(sid,key,record['operation_id'],'rejected',{'error':str(error),'retry_mutation':False})
  try:
   if payload.get('request_elevation'):
    snapshot_deadline=payload.pop('snapshot_deadline',float('inf'))
    payload['dispatch_deadline']=int(min(time.time()+35,snapshot_deadline)*1000)
   result=self.backend.call(session,op,**payload)
   state='unknown' if result.get('interaction',{}).get('possible_interference') or result.get('interaction',{}).get('desktop_changed') else 'completed'
   if state=='unknown':result['notice']='Possible application interference observed; stop using this window and inspect. No attempt was made to steal focus back.'
   return self.state.finish(sid,key,record['operation_id'],state,result)
  except BackendError as error:
   return self.state.finish(sid,key,record['operation_id'],'unknown' if error.may_have_run else 'rejected',{'error':str(error),'retry_mutation':False,'interaction':error.details,**({'details':error.details['details']} if 'details' in error.details else {})})
  except (OSError,ValueError) as error:
   return self.state.finish(sid,key,record['operation_id'],'unknown',{'error':str(error),'retry_mutation':False})
 def control(self,session_id,session_key,window_lease,snapshot_id,element_id,request_id,action,text=None,number=None,horizontal=2,vertical=2,request_elevation=False):
  allowed=('set_value','invoke','toggle','select','expand','collapse','set_range','scroll')
  if action not in allowed:raise ValueError('BACKGROUND_ACTION_UNSUPPORTED: no key/mouse/coordinate fallback')
  session=self.session(session_id,session_key);target=self.state.window(session_id,session_key,window_lease);node,snapshot_deadline=self.state.element(session_id,session_key,window_lease,snapshot_id,element_id,include_expiry=True)
  if type(request_elevation)is not bool:raise ValueError('BOOLEAN_REQUIRED')
  if action not in node.get('patterns',[]):raise ValueError('BACKGROUND_PATTERN_UNSUPPORTED: use an app-specific plugin or private instance')
  if action=='set_value' and (not isinstance(text,str) or len(text)>65536):raise ValueError('BOUNDED_TEXT_REQUIRED')
  if action=='set_range' and (type(number)not in (int,float) or not __import__('math').isfinite(number)):raise ValueError('FINITE_RANGE_VALUE_REQUIRED')
  if type(horizontal)is not int or horizontal not in range(5) or type(vertical)is not int or vertical not in range(5):raise ValueError('SCROLL_AMOUNT_INVALID')
  intent={'operation':'control','target':target['identity'],'node':node['locator'],'action':action,'text_digest':digest(text),'number':number,'horizontal':horizontal,'vertical':vertical}
  return self.perform(session_id,session_key,request_id,session,'action',intent,window_lease,target=target,node=node,action=action,text=text,number=number,horizontal=horizontal,vertical=vertical,**({'request_elevation':True,'snapshot_deadline':snapshot_deadline} if request_elevation else {}))
 def screenshot(self,session_id,session_key,window_lease,request_id):
  session=self.session(session_id,session_key);target=self.state.window(session_id,session_key,window_lease)
  directory=plain(self.home/'sessions'/session_id/'output');directory.mkdir(parents=True,exist_ok=True);path=directory/(secrets.token_hex(16)+'.png')
  intent={'operation':'capture','target':target['identity']}
  return self.perform(session_id,session_key,request_id,session,'capture',intent,window_lease,target=target,output=str(path))
 def close_window(self,session_id,session_key,window_lease,request_id,request_elevation=False):
  if type(request_elevation)is not bool:raise ValueError('BOOLEAN_REQUIRED')
  session=self.session(session_id,session_key);target=self.state.window(session_id,session_key,window_lease)
  return self.perform(session_id,session_key,request_id,session,'close',{'operation':'close','target':target['identity']},window_lease,target=target,**({'request_elevation':True} if request_elevation else {}))
 def release_window(self,session_id,session_key,window_lease):return self.state.release(session_id,session_key,window_lease)
 def find_apps(self,query):
  from .apps import find_apps
  return find_apps(query)
 def launch_app(self,session_id,session_key,request_id,executable=None,arguments=None,working_directory=None,independent_instance=False,browser_url=None,app_name=None):
  session=self.session(session_id,session_key)
  if (executable is None)==(app_name is None):raise ValueError('EXACTLY_ONE_EXECUTABLE_OR_APP_NAME_REQUIRED')
  if app_name is not None:
   from .apps import resolve_app
   executable=resolve_app(app_name)
  path=plain(executable)
  if not path.is_file() or path.suffix.lower()!='.exe' or str(path).startswith('\\\\'):raise ValueError('LOCAL_EXE_REQUIRED')
  if browser_url is not None:
   from .chromium import validate_launch
   validate_launch(path,browser_url,session['mode'],arguments,working_directory)
   intent={'operation':'browser_launch','executable':str(path),'url_digest':digest(browser_url)}
   reserve=lambda group:self.state.reserve_browser(session_id,session_key,group)
   return self.perform(session_id,session_key,request_id,session,'browser_launch',intent,executable=str(path),url=browser_url,reserve=reserve)
  arguments=arguments or []
  if not isinstance(arguments,list) or len(arguments)>100 or any(not isinstance(arg,str) or '\0' in arg or len(arg)>8192 for arg in arguments):raise ValueError('BOUNDED_ARGUMENTS_REQUIRED')
  directory=plain(working_directory or path.parent)
  if not directory.is_dir():raise ValueError('WORKING_DIRECTORY_UNAVAILABLE')
  if type(independent_instance)is not bool:raise ValueError('INDEPENDENT_INSTANCE_MUST_BE_BOOLEAN')
  command=subprocess.list2cmdline([str(path),*arguments])
  if len(command)>30000:raise ValueError('APP_COMMAND_LINE_TOO_LONG')
  intent={'operation':'launch','executable':str(path),'arguments':arguments,'working_directory':str(directory)}
  def preflight():
   if session['mode']=='shared':check_shared_tk(path,arguments,directory)
   if not independent_instance and self.backend.call(session,'processes',executable=str(path))['running_count']:raise ValueError('APP_ALREADY_RUNNING: use background attachment or verified separate-instance arguments; do not risk single-instance forwarding')
  return self.perform(session_id,session_key,request_id,session,'launch',intent,preflight=preflight,executable=str(path),command_line=command,working_directory=str(directory))
 def close_session(self,session_id,session_key):
  session=self.session(session_id,session_key)
  if session['mode']=='private':
   windows=self.backend.call(session,'list')['windows']
   if windows:raise ValueError('PRIVATE_WINDOWS_REMAIN: finish/save and explicitly close task windows first; no application was killed')
  groups=self.state.browser_groups(session_id,session_key)
  if groups:
   observed=self.backend.call(session,'list')
   windows=observed['windows']
   if stop_observed(observed.get('interaction',{})) or len(windows)>=256:
    raise ValueError('BROWSER_CLOSURE_UNVERIFIED')
   if any(row.get('group_identity') in groups for row in windows):
    raise ValueError('BROWSER_WINDOWS_REMAIN: finish and close task browser windows first')
  result=self.state.close(session_id,session_key,groups);self.backend.desktops.release(session['desktop']);return result
 def shutdown(self):self.backend.close()
