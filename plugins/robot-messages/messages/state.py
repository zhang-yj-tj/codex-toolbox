"""Current-user encrypted payloads and cross-process durable send receipts."""
from contextlib import contextmanager
from pathlib import Path
import ctypes,errno,hashlib,json,os,sqlite3,tempfile,time

def default_home():
    return Path(os.environ.get('ROBOT_MESSAGES_HOME') or Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'CodexToolbox/robot-messages').resolve()

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def atomic(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.messages-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False).encode());stream.flush();os.fsync(stream.fileno())
        os.replace(name,path)
    finally:
        if Path(name).exists():Path(name).unlink()

@contextmanager
def lock(home,name='session'):
    Path(home).mkdir(parents=True,exist_ok=True)
    with (Path(home)/(name+'.lock')).open('a+b',buffering=0) as stream:
        stream.seek(0)
        deadline=time.monotonic()+1
        while True:
            try:
                if os.name=='nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except OSError as error:
                if error.errno not in (errno.EACCES,errno.EAGAIN,errno.EWOULDBLOCK):raise
                if time.monotonic()>=deadline:
                    raise ValueError('BUSY: another operation is running; inspect status before retrying') from None
                time.sleep(.05)
        try:yield
        finally:
            stream.seek(0)
            if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(stream,fcntl.LOCK_UN)

def protect(data,decrypt=False):
    if os.name!='nt':raise ValueError('This release requires Windows current-user DPAPI; no plaintext fallback')
    from ctypes import wintypes
    class Blob(ctypes.Structure):_fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]
    def blob(value):
        buf=ctypes.create_string_buffer(value);return buf,Blob(len(value),ctypes.cast(buf,ctypes.POINTER(ctypes.c_ubyte)))
    buf,source=blob(data);eb,entropy=blob(b'codex-toolbox-robot-messages-v1');out=Blob()
    crypt=ctypes.WinDLL('crypt32',use_last_error=True);fn=crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)];fn.restype=wintypes.BOOL
    kernel=ctypes.WinDLL('kernel32',use_last_error=True);kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
    if not fn(ctypes.byref(source),None,ctypes.byref(entropy),None,None,1,ctypes.byref(out)):raise ValueError('DPAPI_UNAVAILABLE: use the original Windows identity; do not re-enter passwords or replace the saved session')
    try:return ctypes.string_at(out.data,out.size)
    finally:kernel.LocalFree(out.data)

class Vault:
    def __init__(self,home):self.home=Path(home)
    def encode(self,value):return protect(json.dumps(value,ensure_ascii=False).encode())
    def decode(self,value):return json.loads(protect(value,True))
    def load(self):
        path=self.home/'session.dpapi'
        return self.decode(path.read_bytes()) if path.exists() else {'epoch':0,'state':{'cookies':[],'origins':[]}}
    def save(self,value):atomic(self.home/'session.dpapi',self.encode(value))

class Journal:
    def __init__(self,home):
        self.home=Path(home);self.home.mkdir(parents=True,exist_ok=True);self.vault=Vault(home)
        self.path=self.home/'messages.sqlite3'
        with self.db() as db:db.execute('CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY,hash TEXT NOT NULL,payload BLOB NOT NULL,state TEXT NOT NULL,result BLOB,created REAL NOT NULL)')
    @contextmanager
    def db(self):
        db=sqlite3.connect(self.path,timeout=10)
        try:
            with db:yield db
        finally:db.close()
    def prepare(self,ident,plan):
        hashed=digest(plan);encoded=self.vault.encode(plan)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            old=db.execute('SELECT hash FROM messages WHERE id=?',(ident,)).fetchone()
            if old and old[0]!=hashed:raise ValueError('REQUEST_ID_CONFLICT: keep the same content for this logical message')
            if not old:db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',(ident,hashed,encoded,'prepared',None,time.time()))
        return self.get(ident)
    def get(self,ident):
        with self.db() as db:row=db.execute('SELECT hash,payload,state,result FROM messages WHERE id=?',(ident,)).fetchone()
        if not row:raise ValueError('Unknown operation_id')
        return {'operation_id':ident,'plan_hash':row[0],'plan':self.vault.decode(row[1]),'state':row[2],'result':self.vault.decode(row[3]) if row[3] else None}
    def claim(self,ident,hashed):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            cursor=db.execute("UPDATE messages SET state='sending' WHERE id=? AND hash=? AND state='prepared'",(ident,hashed))
            return cursor.rowcount==1
    def finish(self,ident,state,result):
        with self.db() as db:db.execute('UPDATE messages SET state=?,result=? WHERE id=?',(state,self.vault.encode(result),ident))
