"""Current-user credentials, atomic receipts and process serialization."""
from contextlib import contextmanager
from pathlib import Path
import ctypes,hashlib,json,os,tempfile,time,uuid

def default_home():
    return Path(os.environ.get('GIT_PUBLISHER_HOME') or Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'CodexToolbox/git-publisher').resolve()

def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def atomic(path,value,*,commit=None):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.publisher-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(value if isinstance(value,bytes) else (json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode());stream.flush();os.fsync(stream.fileno())
        if commit is None:os.replace(name,path)
        else:return commit(name,path)
    finally:
        if Path(name).exists():Path(name).unlink()

@contextmanager
def lock(home):
    Path(home).mkdir(parents=True,exist_ok=True)
    with (Path(home)/'operation.lock').open('a+b',buffering=0) as stream:
        stream.seek(0)
        if os.name=='nt':
            import msvcrt
            try:msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:raise ValueError('BUSY: an operation is running; read its receipt, do not submit again') from None
        else:
            import fcntl
            try:fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except OSError:raise ValueError('BUSY: an operation is running') from None
        try:yield
        finally:
            stream.seek(0)
            if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(stream,fcntl.LOCK_UN)

def wait_available(home,wait_ms=1000):
    """Wait for this user's publisher state lock, without executing any action."""
    if type(wait_ms) is not int or not 1<=wait_ms<=15000:
        raise ValueError('wait_ms must be an integer from 1 to 15000')
    deadline=time.monotonic()+wait_ms/1000
    while True:
        try:
            with lock(home):
                return {'state':'available','available':True,'scope':'publisher_state_lock',
                        'operation_executed':False,'next_action':'reconcile_original_receipt_before_resuming'}
        except ValueError as error:
            if not str(error).startswith('BUSY:'):raise
            remaining=deadline-time.monotonic()
            if remaining<=0:
                return {'state':'waiting','available':False,'scope':'publisher_state_lock',
                        'retry_after_ms':500,'operation_executed':False,
                        'next_action':'wait_again_then_reconcile_original_receipt'}
            time.sleep(min(.05,remaining))

def protect(data,decrypt=False,entropy_value=b'codex-toolbox-git-publisher-v1'):
    if os.name!='nt':raise ValueError('DPAPI_REQUIRED: this release supports Windows; no plaintext credential fallback')
    from ctypes import wintypes
    class Blob(ctypes.Structure):_fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]
    def blob(value):
        buffer=ctypes.create_string_buffer(value);return buffer,Blob(len(value),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)))
    source_buffer,source=blob(data);entropy_buffer,entropy=blob(entropy_value);out=Blob()
    crypt=ctypes.WinDLL('crypt32',use_last_error=True);fn=crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)];fn.restype=wintypes.BOOL
    kernel=ctypes.WinDLL('kernel32',use_last_error=True);kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
    if not fn(ctypes.byref(source),None,ctypes.byref(entropy),None,None,1,ctypes.byref(out)):raise ValueError('DPAPI_UNAVAILABLE: use the original Windows identity; saved credentials were not changed')
    try:return ctypes.string_at(out.data,out.size)
    finally:kernel.LocalFree(out.data)

class Store:
    def __init__(self,home):self.home=Path(home).resolve()
    def load(self,name,default=None):
        path=self.home/(name+'.json');return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default
    def save(self,name,value):atomic(self.home/(name+'.json'),value)
    def accounts(self):
        path=self.home/'accounts.dpapi'
        return json.loads(protect(path.read_bytes(),True)) if path.exists() else {'accounts':{},'active':{},'epoch':uuid.uuid4().hex}
    def save_accounts(self,value,*,commit=None):
        encrypted=protect(json.dumps(value).encode())
        if commit is None:return atomic(self.home/'accounts.dpapi',encrypted)
        return atomic(self.home/'accounts.dpapi',encrypted,commit=commit)
    def list_accounts(self):
        value=self.accounts()
        return {'accounts':[{k:v for k,v in account.items() if k not in ('token','password')} for account in value['accounts'].values()],'active':value['active']}
    def account(self,ident,*,resolve_shared=True):
        account=self.accounts()['accounts'].get(ident)
        if not account:raise ValueError('ACCOUNT_UNAVAILABLE: select a saved account; no browser publication fallback')
        if resolve_shared and account.get('credential_source')=='plugin-importer-gogs':
            from .legacy import password
            account={**account,'token':password()}
        return account
    def secrets(self):return [self.account(ident)['token'] for ident in self.accounts()['accounts']]
    def secure_load(self,ident):
        import re
        if not re.fullmatch('[a-f0-9]{64}',ident):raise ValueError('Invalid forge operation id')
        path=self.home/'actions'/(ident+'.dpapi')
        return json.loads(protect(path.read_bytes(),True)) if path.exists() else None
    def secure_save(self,ident,value):
        import re
        if not re.fullmatch('[a-f0-9]{64}',ident):raise ValueError('Invalid forge operation id')
        atomic(self.home/'actions'/(ident+'.dpapi'),protect(json.dumps(value,ensure_ascii=False).encode()))
