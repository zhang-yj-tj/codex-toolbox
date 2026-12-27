"""Shared private inventory, encrypted credentials and durable operation receipts."""
from pathlib import Path
from contextlib import contextmanager
import ctypes,errno,hashlib,json,os,re,sqlite3,tempfile,time,uuid

class DPAPIUnavailable(ValueError):
 code='DPAPI_UNAVAILABLE'
 recovery=('Use the same plugin entry point in the original Windows user context via the supported host authorization mechanism. '
           'Retry authorized reads only; for an operation with possible effects, check operation_status before any further submission. '
           'If the error persists there, inspect the Windows DPAPI profile and encrypted file integrity.')
 def __init__(self,operation,winerror):
  self.operation=operation;self.winerror=winerror
  super().__init__('DPAPI_UNAVAILABLE: DPAPI unavailable for the current execution context; use the original Windows user, do not re-enter credentials')
 def payload(self):
  return {'error':str(self),'error_code':self.code,'dpapi_operation':self.operation,'winerror':self.winerror,'recovery':self.recovery}

class SSHCommandFailure(ValueError):
 code='SSH_COMMAND_FAILED'
 def __init__(self,stage,error_type,detail=None):
  self.stage=stage;self.error_type=error_type
  message=detail or 'SSH command transport failed'
  super().__init__(f'{self.code}: {message} during {stage} ({error_type}); result unknown, inspect operation_status before retrying')
 def payload(self):
  return {'error':str(self),'error_code':self.code,'ssh_stage':self.stage,'exception_type':self.error_type}

def default_home():
 return Path(os.environ.get('OWNER_OPS_HOME') or str(Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'CodexToolbox/owner-ops')).resolve()
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def atomic(path,data,binary=False):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 fd,name=tempfile.mkstemp(prefix='.ops-',dir=path.parent)
 try:
  with os.fdopen(fd,'wb' if binary else 'w',**({} if binary else {'encoding':'utf-8'})) as f:
   f.write(data if binary else json.dumps(data,ensure_ascii=False,indent=2));f.flush();os.fsync(f.fileno())
  os.replace(name,path)
 finally:
  if Path(name).exists():Path(name).unlink()
class OperationBusy(ValueError):
 def __init__(self):super().__init__('Another operation is running; inspect status before retrying')

@contextmanager
def lock(home,*,allow_busy=False):
 home=Path(home);home.mkdir(parents=True,exist_ok=True)
 with (home/'operation.lock').open('a+b',buffering=0) as f:
  f.seek(0)
  deadline=time.monotonic()+1
  while True:
   try:
    if os.name=='nt':
     import msvcrt
     msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
    else:
     import fcntl
     fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
   except OSError as error:
    if error.errno not in (errno.EACCES,errno.EAGAIN):raise
    if allow_busy:
     acquired=False
     break
    if time.monotonic()>=deadline:raise OperationBusy() from None
    time.sleep(.05)
   else:
    acquired=True
    break
  if not acquired:
   # Only status queries opt in to a local snapshot on contention. The
   # unsuccessful acquisition must never unlock a different process's lock.
   yield False
   return
  try:yield True
  finally:
   f.seek(0)
   if os.name=='nt':msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
   else:fcntl.flock(f,fcntl.LOCK_UN)
def protect(data,target,decrypt=False):
 if os.name!='nt':raise ValueError('This release uses current-user Windows DPAPI')
 from ctypes import wintypes
 class Blob(ctypes.Structure):_fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]
 def blob(value):
  buffer=ctypes.create_string_buffer(value);return buffer,Blob(len(value),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)))
 b,source=blob(data);eb,entropy=blob(('codex-toolbox-owner-ops-v1|'+target).encode());output=Blob()
 crypt=ctypes.WinDLL('crypt32',use_last_error=True);fn=crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
 fn.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)];fn.restype=wintypes.BOOL
 kernel=ctypes.WinDLL('kernel32',use_last_error=True);kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
 if not fn(ctypes.byref(source),None,ctypes.byref(entropy),None,None,1,ctypes.byref(output)):
  raise DPAPIUnavailable('unprotect' if decrypt else 'protect',ctypes.get_last_error())
 try:return ctypes.string_at(output.data,output.size)
 finally:kernel.LocalFree(output.data)
class Store:
 def __init__(self,home):
  self.home=Path(home).resolve()
  standard=(Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'CodexToolbox/owner-ops').resolve()
  self.root=(self.home.parent/'credentials/owner-ops') if self.home==standard else self.home/'credentials'
 def path(self,target):
  if not re.fullmatch('[a-z][a-z0-9-]{0,63}',target):raise ValueError('Invalid credential ID')
  return self.root/(target+'.dpapi')
 def load(self,target):
  p=self.path(target);return json.loads(protect(p.read_bytes(),target,True)) if p.exists() else None
 def save(self,target,value):atomic(self.path(target),protect(json.dumps(value).encode(),target),True)
 def error_payload(self,error):
  # These typed errors contain fixed diagnostics and safe metadata only.
  # Do not try decrypting every saved credential to redact them.
  if isinstance(error,(DPAPIUnavailable,SSHCommandFailure)):return error.payload()
  message=str(error)
  if not message.strip():message=type(error).__name__+' (no error message)'
  return {'error':self.redact(message)}
 def redact(self,value):
  secrets=[]
  for p in self.root.glob('*.dpapi') if self.root.exists() else []:
   try:
    def collect(v):
     if isinstance(v,dict):
      for k,x in v.items():
       if re.search('password|passwd|secret|token|passphrase|login_payload|^pass$',k,re.I):
        def strings(y):
         if isinstance(y,str) and len(y)>=4:secrets.append(y)
         elif isinstance(y,dict):
          for name,z in y.items():
           if name.lower() not in ('username','user','remember_password'):strings(z)
         elif isinstance(y,list):
          for z in y:strings(z)
        strings(x)
       else:collect(x)
     elif isinstance(v,list):
      for x in v:collect(x)
    collect(self.load(p.stem))
   except (OSError,ValueError):continue
  def clean(v):
   if isinstance(v,dict):return {k:('[REDACTED]' if re.search(r'password|passwd|secret|token|cookie|private.?key|preshared|login_payload|authorization',k,re.I) else clean(x)) for k,x in v.items()}
   if isinstance(v,list):return [clean(x) for x in v]
   if isinstance(v,str):
    for secret in sorted(set(secrets),key=len,reverse=True):v=v.replace(secret,'[REDACTED]')
    v=re.sub(r'-----BEGIN [^-]*PRIVATE KEY-----[\s\S]*?-----END [^-]*PRIVATE KEY-----','[PRIVATE KEY OMITTED]',v)
    v=re.sub(r'(?im)^.*(?:password|passwd|private.?key|preshared.?key|authorization|set-cookie|client_secret)\s*[=:].*$','[CREDENTIAL LINE OMITTED]',v)
   return v
  return clean(value)
class Journal:
 def __init__(self,home):
  Path(home).mkdir(parents=True,exist_ok=True);self.path=Path(home)/'operations.sqlite3'
  with self.db() as db:db.execute('CREATE TABLE IF NOT EXISTS ops(id TEXT PRIMARY KEY,hash TEXT,plan TEXT,state TEXT,result TEXT,created REAL)')
 @contextmanager
 def db(self):
  connection=sqlite3.connect(self.path,timeout=10)
  try:
   with connection:yield connection
  finally:connection.close()
 def prepare(self,plan):
  ident=uuid.uuid4().hex;hashed=digest(plan)
  with self.db() as db:db.execute('INSERT INTO ops VALUES(?,?,?,?,?,?)',(ident,hashed,json.dumps(plan), 'prepared',None,time.time()))
  return {'operation_id':ident,'plan_hash':hashed,'preview':plan,'state':'prepared'}
 def get(self,ident):
  with self.db() as db:row=db.execute('SELECT hash,plan,state,result FROM ops WHERE id=?',(ident,)).fetchone()
  if not row:raise ValueError('Unknown operation')
  return {'operation_id':ident,'plan_hash':row[0],'plan':json.loads(row[1]),'state':row[2],'result':json.loads(row[3]) if row[3] else None}
 def claim(self,ident,hashed):
  with self.db() as db:
   db.execute('BEGIN IMMEDIATE');row=db.execute('SELECT hash,state FROM ops WHERE id=?',(ident,)).fetchone()
   if not row or row[0]!=hashed:raise ValueError('Operation preview hash changed')
   if row[1]!='prepared':return False
   db.execute("UPDATE ops SET state='running' WHERE id=?",(ident,));return True
 def finish(self,ident,state,result):
  with self.db() as db:db.execute('UPDATE ops SET state=?,result=? WHERE id=?',(state,json.dumps(result),ident))
def profile(home):
 p=Path(home)/'inventory.json'
 if not p.exists():raise ValueError('Private inventory missing; run setup/import-profile. No addresses are bundled in the public plugin')
 d=json.loads(p.read_text(encoding='utf-8'))
 if d.get('schema_version')!=1 or not isinstance(d.get('devices'),dict):raise ValueError('Unsupported private inventory')
 for ident,node in d['devices'].items():
  if not re.fullmatch('[a-z][a-z0-9-]{0,63}',ident) or not isinstance(node,dict):raise ValueError('Invalid device inventory')
  if 'host' in node and (not isinstance(node['host'],str) or not node['host'] or any(x in node['host'] for x in ['\n','\r','/','@',' '])):raise ValueError('Invalid SSH hostname')
  if 'port' in node and (type(node['port']) is not int or not 1<=node['port']<=65535):raise ValueError('Invalid SSH port')
 return d
