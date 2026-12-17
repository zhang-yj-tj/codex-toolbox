"""Built-in .NET helper; no input injection, desktop switching or package downloads."""
from pathlib import Path
from contextlib import contextmanager
import base64,ctypes,hashlib,json,os,shutil,subprocess,tempfile,threading,time,sys
from .state import protect
ROOT=Path(__file__).resolve().parent
BUILD=r'''$ErrorActionPreference='Stop';[Console]::InputEncoding=[Text.UTF8Encoding]::new($false);[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);$p=[Console]::In.ReadToEnd()|ConvertFrom-Json;Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,WindowsBase,System.Drawing,System.Web.Extensions;$r=@([System.Windows.Automation.AutomationElement].Assembly.Location,[System.Windows.Automation.TreeScope].Assembly.Location,[Windows.Rect].Assembly.Location,[Drawing.Bitmap].Assembly.Location,[Web.Script.Serialization.JavaScriptSerializer].Assembly.Location);Add-Type -TypeDefinition ([IO.File]::ReadAllText($p.source)) -ReferencedAssemblies $r -OutputAssembly $p.output -OutputType ConsoleApplication;[Console]::WriteLine('compiled')'''

class BackendError(ValueError):
 def __init__(self,code,may_have_run=False,details=None):super().__init__(code);self.may_have_run=may_have_run;self.details=details or {}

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
 def __init__(self,folder):self.home=plain(folder);self.desktops=Desktops();self.workers=threading.BoundedSemaphore(4)
 def health(self):return {'windows':os.name=='nt','powershell_available':bool(powershell()),'framework':'Windows .NET Framework/UI Automation','downloads_required':False,'physical_input_supported':False,'desktop_switch_supported':False}
 def helper(self):
  shell=powershell()
  if not shell:raise ValueError('WINDOWS_POWERSHELL_REQUIRED: no dependency was installed')
  source=ROOT/'NativeWorker.cs';source_hash=hashlib.sha256(source.read_bytes()+BUILD.encode()).hexdigest();folder=plain(self.home/'runtime'/source_hash);exe=folder/'CoworkWorker.exe';receipt=folder/'ready.json'
  with build_lock(folder):
   if exe.exists():
    if not receipt.is_file():raise ValueError('HELPER_PARTIAL_BUILD: preserve the runtime for inspection')
    saved=json.loads(receipt.read_text(encoding='utf-8'))
    if saved['source']!=source_hash or saved['sha256']!=hashlib.sha256(exe.read_bytes()).hexdigest():raise ValueError('HELPER_CHANGED: no unverified code was executed')
    return exe
   if receipt.exists():raise ValueError('HELPER_MISSING: preserve the runtime for inspection')
   request=json.dumps({'source':str(source),'output':str(exe)}).encode()
   p=subprocess.run([shell,'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',base64.b64encode(BUILD.encode('utf-16-le')).decode()],input=request,capture_output=True,timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
   if p.returncode or not exe.is_file():raise BackendError('HELPER_COMPILE_FAILED',details={'diagnostic':p.stderr.decode('utf-8','replace')[-1800:]})
   receipt.write_bytes((json.dumps({'source':source_hash,'sha256':hashlib.sha256(exe.read_bytes()).hexdigest()})+'\n').encode())
  return exe
 def call(self,session,op,timeout=20,**args):
  if op=='action' and args['node']['locator']['kind']=='windows-mcp-uia':
   if session['mode']=='shared':raise BackendError('SHARED_UIA_WRITE_UNSAFE: use a background-capable application adapter; private desktop only when explicitly chosen')
   self.native_call(session,'validate',target=args['target'],write='yes')
   return self.uia_call(session,op,timeout,**args)
  if op=='snapshot' and args.get('backend','auto')!='native':
   native=self.native_call(session,op,timeout=8,**{**args,'backend':'native'})
   try:result=self.uia_call(session,op,timeout,**args)
   except BackendError as error:
    if args.get('backend','auto')=='uia':raise
    native['uia_unavailable']=True;native['uia_diagnostic']=str(error);return native
   result['nodes']=(native['nodes']+result['nodes'])[:args.get('max_nodes',150)]
   result['window']=native['window'];return result
  return self.native_call(session,op,timeout,**args)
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
  if not value.get('ok'):raise BackendError(value.get('error','WINDOWS_MCP_UIA_PROVIDER_ERROR'),value.get('mutation_may_have_run',False))
  result=value['data'];result['interaction']={k:value[k] for k in ('desktop_changed','foreground_changed','cursor_changed','input_activity_observed','possible_interference')};return result
 def native_call(self,session,op,timeout=20,**args):
  desktop=self.desktops.ensure(session);exe=self.helper();payload={'op':op,'desktop':desktop,'mode':session['mode'],**args};raw=json.dumps(payload,ensure_ascii=False).encode()
  if len(raw)>1000000:raise ValueError('BACKEND_REQUEST_TOO_LARGE')
  timed_out=False
  with self.workers:
   process=subprocess.Popen([str(exe)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
   try:out,err=process.communicate(raw,timeout=timeout)
   except subprocess.TimeoutExpired:
    process.kill();process.communicate(timeout=3)
    timed_out=True
  if timed_out:
   if op=='snapshot' and args.get('backend','auto')=='auto':
    fallback=self.native_call(session,op,timeout=8,**{**args,'backend':'native'});fallback['uia_timeout_fallback']=True;return fallback
   raise BackendError('BACKGROUND_PROVIDER_TIMEOUT',op in ('action','close','launch'))
  try:value=json.loads(out)
  except (ValueError,UnicodeDecodeError):raise BackendError('HELPER_INVALID_RESPONSE',op in ('action','close','launch')) from None
  if not value.get('ok'):raise BackendError(value.get('error','BACKGROUND_PROVIDER_ERROR'),value.get('mutation_may_have_run',False),value)
  result=value['data'];result['interaction']={k:value[k] for k in ('desktop_changed','foreground_changed','cursor_changed','input_activity_observed','possible_interference')}
  return result
 def close(self):self.desktops.shutdown()
