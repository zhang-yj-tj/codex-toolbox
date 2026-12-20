"""A short-lived owned login window; one DPAPI session for both APIs."""
from pathlib import Path
import hashlib,json,os,shutil,subprocess,sys,tarfile,tempfile,time,uuid
from .state import Vault,atomic,lock
from .http import ENDPOINTS,HTTP,LoginRequired
ROOT=Path(__file__).resolve().parents[1]

def executable():
    candidates=[os.environ.get('ROBOT_MESSAGES_BROWSER')]
    for base in (os.environ.get('PROGRAMFILES'),os.environ.get('PROGRAMFILES(X86)'),os.environ.get('LOCALAPPDATA')):
        if base:
            candidates.extend(str(Path(base)/suffix) for suffix in ('Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe'))
    found=next((p for p in candidates if p and Path(p).is_file()),None)
    if not found:raise ValueError('Chrome/Edge is required for the SSO window; no browser was installed')
    return found

def node():
    path=os.environ.get('ROBOT_MESSAGES_NODE') or shutil.which('node')
    if not path or not Path(path).is_file():raise ValueError('Node.js >=20 is required for SSO; no runtime was installed')
    if int(subprocess.check_output([path,'-p','process.versions.node.split(".")[0]'],text=True,timeout=8,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0).strip())<20:raise ValueError('Node.js >=20 is required for SSO')
    return path

def pending(home):
    path=Path(home)/'login.json'
    try:return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:return {'state':'idle'}

def alive(pid):
    if pid is None:return True # Older in-flight receipt: keep the bounded window.
    if type(pid)is not int or pid<=0:return False
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)];kernel.GetExitCodeProcess.restype=wintypes.BOOL
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        handle=kernel.OpenProcess(0x1000,False,pid)
        if not handle:return ctypes.get_last_error()==5
        try:
            code=wintypes.DWORD();return bool(kernel.GetExitCodeProcess(handle,ctypes.byref(code))) and code.value==259
        finally:kernel.CloseHandle(handle)
    try:os.kill(pid,0);return True
    except ProcessLookupError:return False

class Auth:
    def __init__(self,home,http=None):self.home=Path(home);self.vault=Vault(home);self.http=http or HTTP(home)
    def status(self):
        session=self.vault.load();value=pending(self.home)
        return {'saved_session':bool(session.get('state',{}).get('cookies')),'epoch':session.get('epoch',0),'login':{k:v for k,v in value.items() if k in ('state','channel','started','message')},'validity':'checked against the actual API on each use; saved does not mean currently authenticated'}
    def open(self,channel):
        if channel not in ENDPOINTS:raise ValueError('Select mail or sms')
        try:
            self.http.probe(channel,'public')
            return {'state':'authenticated','opened':False,'shared_session':True}
        except LoginRequired:pass
        node();executable() # Fail before creating a receipt when dependencies are missing.
        with lock(self.home):
            existing=pending(self.home)
            if existing.get('state')=='pending' and time.time()-existing.get('started',0)<620 and alive(existing.get('pid')):
                return {'state':'login_required','opened':False,'login_pending':True,'interaction_required':True,'channel':existing.get('channel'),'message':'Complete authentication in the existing SSO window, then retry the same operation_id; nothing was sent'}
            ident=uuid.uuid4().hex;epoch=self.vault.load().get('epoch',0)
            atomic(self.home/'login.json',{'id':ident,'channel':channel,'state':'pending','started':time.time(),'epoch':epoch})
            try:
                process=subprocess.Popen([sys.executable,'-X','utf8','-B',str(ROOT/'main.py'),'--home',str(self.home),'auth-worker','--channel',channel,'--run-id',ident],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            except OSError:
                atomic(self.home/'login.json',{'id':ident,'state':'failed','message':'Could not start the owned login worker'})
                raise ValueError('Could not start the SSO window; saved session retained') from None
            atomic(self.home/'login.json',{'id':ident,'channel':channel,'state':'pending','started':time.time(),'epoch':epoch,'pid':process.pid})
            return {'state':'login_required','opened':True,'window_starting':True,'login_pending':True,'interaction_required':True,'channel':channel,
                    'message':'The SSO worker started; complete authentication when its browser window appears. The system browser may activate on launch. Check session_status for completion, then retry the SAME operation_id. Nothing was sent.'}
    def logout(self):
        with lock(self.home,'send'),lock(self.home):
            epoch=self.vault.load().get('epoch',0)+1
            self.vault.save({'epoch':epoch,'state':{'cookies':[],'origins':[]}})
            atomic(self.home/'login.json',{'state':'cancelled','message':'Local shared session cleared by explicit request'})
        return {'local_session_cleared':True,'server_sso_revoked':False,'prepared_public_messages_invalidated':True}

def worker(home,channel,ident):
    home=Path(home);vault=Vault(home);receipt=pending(home);epoch=receipt.get('epoch')
    if receipt.get('id')!=ident or receipt.get('state')!='pending':return
    try:
        session=vault.load();metadata=json.loads((ROOT/'vendor/playwright.json').read_text());archive=ROOT/'vendor/playwright-core.tgz'
        if hashlib.sha256(archive.read_bytes()).hexdigest()!=metadata['sha256']:raise ValueError('Pinned SSO dependency hash mismatch')
        with tempfile.TemporaryDirectory(prefix='sso-runtime-',dir=home) as temporary:
            base=Path(temporary).resolve()
            with tarfile.open(archive,'r:gz') as bundle:
                total=0
                for member in bundle.getmembers():
                    target=(base/member.name).resolve()
                    if not target.is_relative_to(base) or member.issym() or member.islnk() or not (member.isfile() or member.isdir()):raise ValueError('Unsafe dependency archive')
                    total+=member.size
                    if total>100*1024*1024:raise ValueError('Dependency archive exceeds extraction limit')
                    if member.isdir():target.mkdir(parents=True,exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(bundle.extractfile(member).read())
            payload={'executable':executable(),'origin':ENDPOINTS[channel]['public'],'channel':channel,'state':session.get('state',{}),'origins':[v['public'] for v in ENDPOINTS.values()]+['https://login.home.zhangyjfile.top:8088']}
            proc=subprocess.Popen([node(),str(ROOT/'login.cjs'),str(base/'package/index.js')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            first=True;deadline=time.monotonic()+610
            while True:
                try:
                    out,err=proc.communicate(json.dumps(payload).encode() if first else None,timeout=1);break
                except subprocess.TimeoutExpired:first=False
                current=pending(home)
                if current.get('id')!=ident or current.get('state')!='pending' or time.monotonic()>deadline:
                    proc.terminate()
                    try:proc.communicate(timeout=8)
                    except subprocess.TimeoutExpired:proc.kill();proc.communicate()
                    return
            if proc.returncode:raise ValueError('SSO window closed or timed out; no credentials were changed')
            result=json.loads(out)
        with lock(home,'send'),lock(home):
            current=pending(home);latest=vault.load()
            if current.get('id')!=ident or current.get('state')!='pending' or latest.get('epoch',0)!=epoch:return
            vault.save({'epoch':epoch,'state':result['state'],'user_agent':result['user_agent'],'saved_at':time.time()})
            atomic(home/'login.json',{'id':ident,'state':'authenticated','channel':channel,'message':'SSO session saved with current-user DPAPI; both APIs share this session'})
    except Exception:
        with lock(home):
            current=pending(home)
            if current.get('id')==ident:atomic(home/'login.json',{'id':ident,'state':'failed','channel':channel,'message':'SSO did not complete; saved session retained. Check window, runtime and network; no message was sent.'})
