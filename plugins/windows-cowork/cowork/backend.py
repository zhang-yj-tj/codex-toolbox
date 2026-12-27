"""Built-in .NET helper; no input injection, desktop switching or package downloads."""
from pathlib import Path
from contextlib import contextmanager,nullcontext
import base64,ctypes,hashlib,json,os,shutil,subprocess,tempfile,threading,time,sys
from .state import protect
ROOT=Path(__file__).resolve().parent
BUILD=r'''$ErrorActionPreference='Stop';[Console]::InputEncoding=[Text.UTF8Encoding]::new($false);[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);$p=[Console]::In.ReadToEnd()|ConvertFrom-Json;Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,WindowsBase,System.Drawing,System.Web.Extensions;$r=@([System.Windows.Automation.AutomationElement].Assembly.Location,[System.Windows.Automation.TreeScope].Assembly.Location,[Windows.Rect].Assembly.Location,[Drawing.Bitmap].Assembly.Location,[Web.Script.Serialization.JavaScriptSerializer].Assembly.Location,[IO.Pipes.NamedPipeClientStream].Assembly.Location);Add-Type -Path $p.sources -ReferencedAssemblies $r -OutputAssembly $p.output -OutputType ConsoleApplication;[Console]::WriteLine('compiled')'''

class BackendError(ValueError):
 def __init__(self,code,may_have_run=False,details=None):super().__init__(code);self.may_have_run=may_have_run;self.details=details or {}

def stop_observed(flags):
 return bool(flags.get('possible_interference') or flags.get('desktop_changed'))

def plain(value):
 p=Path(value).absolute()
 for x in (p,*p.parents):
  if x.exists() and (x.is_symlink() or getattr(x.lstat(),'st_file_attributes',0)&0x400):raise ValueError('LINKED_RUNTIME_OR_OUTPUT_PATH')
 return p.resolve()

def powershell():
 if os.name!='nt':return None
 folder=ctypes.create_unicode_buffer(32768);ctypes.windll.kernel32.GetSystemDirectoryW(folder,len(folder))
 p=Path(folder.value)/'WindowsPowerShell/v1.0/powershell.exe';return str(p) if p.is_file() else None

@contextmanager
def build_lock(folder):
 folder.mkdir(parents=True,exist_ok=True)
 with (folder/'compile.lock').open('a+b',buffering=0) as stream:
  import msvcrt
  deadline=time.monotonic()+45
  while True:
   try:stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1);break
   except OSError:
    if time.monotonic()>deadline:raise ValueError('HELPER_BUILD_BUSY')
    time.sleep(.05)
  try:yield
  finally:stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)

@contextmanager
def pinned_elevation_helper(exe,expected):
 """Prevent replacement or writes between the reviewed receipt, process start and runas."""
 import msvcrt
 from ctypes import wintypes as w
 k=ctypes.WinDLL('kernel32',use_last_error=True)
 k.CreateFileW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,ctypes.c_void_p,w.DWORD,w.DWORD,w.HANDLE]
 k.CreateFileW.restype=w.HANDLE
 k.CloseHandle.argtypes=[w.HANDLE]
 handle=k.CreateFileW(str(plain(exe)),0x80000000,1,None,3,0x00200000,None)
 if handle in (None,ctypes.c_void_p(-1).value):raise BackendError('ELEVATION_HELPER_LOCK_FAILED',details={'win32_error':ctypes.get_last_error()})
 try:
  fd=msvcrt.open_osfhandle(handle,os.O_RDONLY|os.O_BINARY)
 except OSError:
  k.CloseHandle(handle);raise
 with os.fdopen(fd,'rb') as stream:
  if hashlib.sha256(stream.read()).hexdigest()!=expected:raise BackendError('ELEVATION_HELPER_HASH_MISMATCH')
  yield

def current_process_start():
 from ctypes import wintypes as w
 k=ctypes.WinDLL('kernel32',use_last_error=True)
 k.GetCurrentProcess.restype=w.HANDLE
 k.GetProcessTimes.argtypes=[w.HANDLE,*[ctypes.POINTER(w.FILETIME)]*4]
 k.GetProcessTimes.restype=w.BOOL
 created,exited,kernel,user=w.FILETIME(),w.FILETIME(),w.FILETIME(),w.FILETIME()
 if not k.GetProcessTimes(k.GetCurrentProcess(),*[ctypes.byref(v) for v in (created,exited,kernel,user)]):raise BackendError('BROKER_IDENTITY_UNAVAILABLE')
 return (created.dwHighDateTime<<32)|created.dwLowDateTime

class Desktops:
 def __init__(self):self.handles={};self.lock=threading.RLock()
 def api(self):
  if os.name!='nt':raise ValueError('WINDOWS_REQUIRED')
  from ctypes import wintypes as w
  u=ctypes.WinDLL('user32',use_last_error=True)
  u.OpenInputDesktop.argtypes=[w.DWORD,w.BOOL,w.DWORD];u.OpenInputDesktop.restype=w.HANDLE
  u.OpenDesktopW.argtypes=[w.LPCWSTR,w.DWORD,w.BOOL,w.DWORD];u.OpenDesktopW.restype=w.HANDLE
  u.CreateDesktopW.argtypes=[w.LPCWSTR,ctypes.c_void_p,ctypes.c_void_p,w.DWORD,w.DWORD,ctypes.c_void_p];u.CreateDesktopW.restype=w.HANDLE
  u.CloseDesktop.argtypes=[w.HANDLE];u.CloseDesktop.restype=w.BOOL
  u.GetUserObjectInformationW.argtypes=[w.HANDLE,ctypes.c_int,ctypes.c_void_p,w.DWORD,ctypes.POINTER(w.DWORD)];u.GetUserObjectInformationW.restype=w.BOOL
  return u
 def input(self):
  from ctypes import wintypes as w
  u=self.api();h=u.OpenInputDesktop(0,False,1)
  if not h:raise ValueError('INTERACTIVE_DESKTOP_UNAVAILABLE: no login/UAC bypass')
  try:
   buf=ctypes.create_unicode_buffer(512);size=w.DWORD()
   if not u.GetUserObjectInformationW(h,2,buf,ctypes.sizeof(buf),ctypes.byref(size)):raise ValueError('DESKTOP_QUERY_FAILED')
   if buf.value.lower() in ('winlogon','disconnect'):raise ValueError('PROTECTED_DESKTOP_UNSUPPORTED')
   return buf.value
  finally:u.CloseDesktop(h)
 def ensure(self,session):
  if session['mode']=='shared':return self.input()
  name=session['desktop']
  import re
  if not re.fullmatch('cw_[a-f0-9]{32}',name):raise ValueError('PRIVATE_DESKTOP_NOT_OWNED')
  with self.lock:
   if name not in self.handles:
    u=self.api();h=u.OpenDesktopW(name,0,False,0xc3)
    if not h:h=u.CreateDesktopW(name,None,None,0,0xc3,None)
    if not h:raise ValueError('PRIVATE_DESKTOP_UNAVAILABLE')
    self.handles[name]=h
  return name
 def release(self,name):
  with self.lock:
   handle=self.handles.pop(name,None)
   if handle:self.api().CloseDesktop(handle)
 def shutdown(self):
  for name in list(self.handles):self.release(name)

class Backend:
 def __init__(self,folder):
  self.home=plain(folder);self.desktops=Desktops();self.workers=threading.BoundedSemaphore(4)
  self.browsers={};self.browser_lock=threading.RLock();self.browser_starts=0
 def health(self):return {'windows':os.name=='nt','powershell_available':bool(powershell()),'framework':'Windows .NET Framework/UI Automation','downloads_required':False,'physical_input_supported':False,'desktop_switch_supported':False,'single_native_elevation_supported':os.name=='nt'}
 def helper(self,with_digest=False):
  shell=powershell()
  if not shell:raise ValueError('WINDOWS_POWERSHELL_REQUIRED: no dependency was installed')
  sources=[ROOT/'NativeWorker.cs',ROOT/'Elevation.cs']
  source_hash=hashlib.sha256(b''.join(source.read_bytes() for source in sources)+BUILD.encode()).hexdigest()
  # Framework also probes <exe>.config at startup. Keep headroom on long
  # paths. Only the cache name is shortened; both full digests stay pinned.
  folder=plain(self.home/'runtime'/source_hash)
  def units(path):return len(str(path).encode('utf-16-le'))//2
  if units(folder/'CoworkWorker.exe')>240:folder=plain(self.home/'runtime'/source_hash[:32])
  exe=folder/'CoworkWorker.exe';receipt=folder/'ready.json'
  if units(exe)>250:raise ValueError('HELPER_PATH_TOO_LONG: no worker was launched')
  with build_lock(folder):
   if exe.exists():
    if not receipt.is_file():raise ValueError('HELPER_PARTIAL_BUILD: preserve the runtime for inspection')
    saved=json.loads(receipt.read_text(encoding='utf-8'))
    if saved['source']!=source_hash or saved['sha256']!=hashlib.sha256(exe.read_bytes()).hexdigest():raise ValueError('HELPER_CHANGED: no unverified code was executed')
    return (exe,saved['sha256']) if with_digest else exe
   if receipt.exists():raise ValueError('HELPER_MISSING: preserve the runtime for inspection')
   # Framework Add-Type cannot create its temporary output beside a deeply
   # nested assembly. Compile in a private short-lived folder, then publish
   # under the original build lock, even when TEMP is on another volume.
   with tempfile.TemporaryDirectory(prefix='wc-') as scratch:
    built=plain(Path(scratch)/'worker.exe')
    request=json.dumps({'sources':[str(source) for source in sources],'output':str(built)}).encode()
    p=subprocess.run([shell,'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',base64.b64encode(BUILD.encode('utf-16-le')).decode()],input=request,capture_output=True,timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
    if p.returncode or not built.is_file():raise BackendError('HELPER_COMPILE_FAILED',details={'diagnostic':p.stderr.decode('utf-8','replace')[-1800:]})
    data=plain(built).read_bytes()
    expected=hashlib.sha256(data).hexdigest()
    fd,temporary=tempfile.mkstemp(dir=folder,prefix='.build-')
    try:
     with os.fdopen(fd,'wb') as stream:stream.write(data)
     os.rename(temporary,exe)
    finally:
     Path(temporary).unlink(missing_ok=True)
   if hashlib.sha256(plain(exe).read_bytes()).hexdigest()!=expected:raise ValueError('HELPER_CHANGED: no unverified code was executed')
   receipt.write_bytes((json.dumps({'source':source_hash,'sha256':expected})+'\n').encode())
  return (exe,expected) if with_digest else exe
 def call(self,session,op,timeout=20,**args):
  if args.get('request_elevation'):
   allowed=op=='close' or (op=='action' and args['node']['locator']['kind']=='native') or (op=='snapshot' and args.get('backend')=='native')
   if session['mode']!='shared' or not allowed:raise BackendError('ELEVATION_NATIVE_SHARED_ONLY')
  if op=='browser_launch':return self.open_browser(session,**args)
  if op=='capture' or (op=='snapshot' and args.get('backend','auto')=='auto'):
   with self.browser_lock:owned=(session.get('id'),args.get('target',{}).get('identity')) in self.browsers
   if owned:return self.browser_call(session,op,**args)
  if (op=='snapshot' and args.get('backend')=='browser') or (op=='action' and args['node']['locator']['kind']=='chromium-page'):
   return self.browser_call(session,op,**args)
  if op=='action' and args['node']['locator']['kind']=='windows-mcp-uia':
   if session['mode']=='shared':raise BackendError('SHARED_UIA_WRITE_UNSAFE: use a background-capable application adapter; private desktop only when explicitly chosen')
   self.native_call(session,'validate',target=args['target'],write='yes')
   return self.uia_call(session,op,timeout,**args)
  if op=='snapshot' and args.get('backend','auto')!='native':
   native=self.native_call(session,op,timeout=8,**{**args,'backend':'native'})
   if stop_observed(native.get('interaction',{})):return native
   try:result=self.uia_call(session,op,timeout,**args)
   except BackendError as error:
    if args.get('backend','auto')=='uia' or stop_observed(error.details):raise
    native['uia_unavailable']=True;native['uia_diagnostic']=str(error);return native
   result['nodes']=(native['nodes']+result['nodes'])[:args.get('max_nodes',150)]
   result['window']=native['window'];return result
  return self.native_call(session,op,timeout,**args)
 def open_browser(self,session,executable,url,reserve):
  from .chromium import BrowserWindow,browser_target,validate_launch
  validate_launch(executable,url,session['mode'],None,None)
  self.desktops.ensure(session)
  with self.browser_lock:
   self.browsers={key:v for key,v in self.browsers.items() if v.process.poll() is None}
   if len(self.browsers)+self.browser_starts>=8:raise BackendError('BROWSER_WINDOW_LIMIT')
   self.browser_starts+=1
  window=None
  registered=False
  try:
   window=BrowserWindow(executable)
   with window.lock:
    result=window.request('launch')
    if stop_observed(result['interaction']):return result
    rows=self.native_call(session,'list')
    if stop_observed(rows['interaction']):return {**result,'interaction':rows['interaction']}
    matches=[w for w in rows['windows'] if w['pid']==result['pid'] and browser_target(w) and Path(w['executable'])==Path(executable)]
    if len(matches)!=1:raise BackendError('BROWSER_WINDOW_AMBIGUOUS',True)
    target=matches[0]
    reserve(target['group_identity'])
    current=self.native_call(session,'validate',target=target,write='yes')
    if stop_observed(current['interaction']):return {**result,'interaction':current['interaction']}
    if not browser_target(current) or current['minimized'] or current['identity']!=target['identity']:
     raise BackendError('BROWSER_WINDOW_CHANGED',True)
    window.identity=target['identity']
    with self.browser_lock:
     self.browsers[session['id'],window.identity]=window
     registered=True
    try:navigation=window.request('navigate',url=url)
    except BackendError as error:
     raise BackendError(str(error),True,{**error.details,'pid':result['pid']}) from None
    return {**result,**navigation}
  finally:
   with self.browser_lock:self.browser_starts-=1
   if window is not None and not registered:window.disconnect()
 def browser_call(self,session,op,**args):
  from .chromium import browser_target
  target=args['target']
  if session['mode']!='shared' or not browser_target(target):raise BackendError('BROWSER_TARGET_UNSUPPORTED')
  if op=='action' and args.get('action')!='invoke':raise BackendError('BROWSER_ACTION_UNSUPPORTED')
  with self.browser_lock:window=self.browsers.get((session['id'],target['identity']))
  if window is None:raise BackendError('BROWSER_WINDOW_NOT_OWNED: use launch_app with browser_url for an independent page')
  with window.lock:
   if window.blocked:raise BackendError('BROWSER_BRIDGE_UNAVAILABLE')
   current=self.native_call(session,'validate',target=target,write='yes' if op=='action' else 'no')
   if stop_observed(current.get('interaction',{})):
    window.blocked=True
    raise BackendError('WINDOW_INTERFERENCE',details=current['interaction'])
   if not browser_target(current) or current['identity']!=window.identity:raise BackendError('WINDOW_CHANGED')
   if op=='capture':
    if current['minimized']:raise BackendError('CAPTURE_MINIMIZED_UNSUPPORTED')
    output=plain(args['output'])
    if output.parent!=plain(self.home/'sessions'/session['id']/'output') or output.suffix!='.png':
     raise BackendError('BROWSER_OUTPUT_INVALID')
    return window.request('capture',path=str(output))
   if op=='action':
    if current['minimized']:raise BackendError('BROWSER_WINDOW_MINIMIZED')
    return window.request('invoke',locator=args['node']['locator'])
   result=window.request('snapshot',maximum=args['max_nodes'])
   if window.writes_blocked:
    for node in result['nodes']:node.update(patterns=[],write_limitation='BROWSER_RESULT_UNKNOWN')
   return result
 def uia_call(self,session,op,timeout=20,**args):
  desktop=self.desktops.ensure(session)
  cache=plain(self.home/'runtime'/('com-cache-'+str(sys.version_info.major)+str(sys.version_info.minor)))
  payload={'op':op,'desktop':desktop,'mode':session['mode'],'cache':str(cache),**args}
  with self.workers:
   p=subprocess.Popen([sys.executable,'-B',str(ROOT/'uia_worker.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
   try:out,err=p.communicate(json.dumps(payload).encode(),timeout=timeout)
   except subprocess.TimeoutExpired:
    p.kill();p.communicate(timeout=3);raise BackendError('WINDOWS_MCP_UIA_TIMEOUT',op=='action') from None
  try:value=json.loads(out)
  except (ValueError,UnicodeDecodeError):raise BackendError('WINDOWS_MCP_UIA_INVALID_RESPONSE',op=='action') from None
  if not value.get('ok'):
   flags={k:value[k] for k in ('desktop_changed','foreground_changed','cursor_changed','input_activity_observed','possible_interference') if k in value}
   raise BackendError(value.get('error','WINDOWS_MCP_UIA_PROVIDER_ERROR'),value.get('mutation_may_have_run',False),flags)
  result=value['data'];result['interaction']={k:value[k] for k in ('desktop_changed','foreground_changed','cursor_changed','input_activity_observed','possible_interference')};return result
 def native_call(self,session,op,timeout=20,**args):
  desktop=self.desktops.ensure(session);payload={'op':op,'desktop':desktop,'mode':session['mode'],**args}
  elevation=bool(payload.get('request_elevation'))
  if elevation:
   exe,expected=self.helper(with_digest=True)
   payload.update(broker_pid=os.getpid(),broker_start=current_process_start(),helper_sha256=expected)
   # The broker starts an absolute deadline when it authorizes the operation or explicit read.
   remaining=payload['dispatch_deadline']/1000-time.time()
   if remaining<=0:raise BackendError('ELEVATION_REQUEST_EXPIRED')
   timeout=remaining+13
  else:exe=self.helper()
  raw=json.dumps(payload,ensure_ascii=False).encode()
  if len(raw)>1000000:raise ValueError('BACKEND_REQUEST_TOO_LARGE')
  timed_out=False
  with self.workers,(pinned_elevation_helper(exe,expected) if elevation else nullcontext()):
   if elevation:
    remaining=payload['dispatch_deadline']/1000-time.time()
    if remaining<=0:raise BackendError('ELEVATION_REQUEST_EXPIRED')
    timeout=remaining+13
   process=subprocess.Popen([str(exe)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
   try:out,err=process.communicate(raw,timeout=timeout)
   except subprocess.TimeoutExpired:
    if elevation:
     # A late UAC response must not lead to a later dispatch. The worker's absolute deadline
     # and live-peer handshake enforce that independently. Do not kill or replay a possible mutation.
     threading.Thread(target=process.communicate,daemon=True).start()
    else:
     process.kill();process.communicate(timeout=3)
    timed_out=True
  if timed_out:
   if not elevation and op=='snapshot' and args.get('backend','auto')=='auto':
    fallback=self.native_call(session,op,timeout=8,**{**args,'backend':'native'});fallback['uia_timeout_fallback']=True;return fallback
   raise BackendError('ELEVATION_RESPONSE_UNKNOWN' if elevation else 'BACKGROUND_PROVIDER_TIMEOUT',op in ('action','close','launch','window_state'))
  try:value=json.loads(out)
  except (ValueError,UnicodeDecodeError):raise BackendError('HELPER_INVALID_RESPONSE',op in ('action','close','launch','window_state')) from None
  if not value.get('ok'):raise BackendError(value.get('error','BACKGROUND_PROVIDER_ERROR'),value.get('mutation_may_have_run',False),value)
  result=value['data'];result['interaction']={k:value[k] for k in ('desktop_changed','foreground_changed','cursor_changed','input_activity_observed','possible_interference')}
  return result
 def close(self):
  with self.browser_lock:
   windows=list(self.browsers.values())
   self.browsers.clear()
  for window in windows:window.disconnect()
  self.desktops.shutdown()
