"""Cross-process capabilities, exclusive window leases and encrypted receipts."""
from contextlib import contextmanager
from pathlib import Path
import ctypes,errno,hashlib,hmac,json,os,re,secrets,sqlite3,time

LEASE_SECONDS=900

def home():
 return Path(os.environ.get('WINDOWS_COWORK_HOME') or Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'CodexToolbox/windows-cowork').resolve()

def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def protect(data,decrypt=False):
 if os.name!='nt':raise ValueError('WINDOWS_DPAPI_REQUIRED')
 from ctypes import wintypes
 class Blob(ctypes.Structure):_fields_=[('length',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]
 def blob(value):
  buffer=ctypes.create_string_buffer(value);return buffer,Blob(len(value),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)))
 buffer,source=blob(data);eb,entropy=blob(b'windows-cowork-v1');out=Blob()
 crypt=ctypes.WinDLL('crypt32',use_last_error=True);kernel=ctypes.WinDLL('kernel32',use_last_error=True)
 fn=crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
 fn.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)];fn.restype=wintypes.BOOL
 kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
 if not fn(ctypes.byref(source),None,ctypes.byref(entropy),None,None,1,ctypes.byref(out)):raise ValueError('DPAPI_UNAVAILABLE: use the same Windows account; no plaintext fallback')
 try:return ctypes.string_at(out.data,out.length)
 finally:kernel.LocalFree(out.data)

class TicketPreparationError(ValueError):
 """A broker failure safe to return even if the underlying exception contains private data."""
 def __init__(self,stage,error,outcome):
  category='INTERNAL_ERROR'
  check_access=False
  codes={}
  if isinstance(error,sqlite3.Error):
   sqlite_code=getattr(error,'sqlite_errorcode',None)
   if isinstance(sqlite_code,int):codes['sqlite_code']=sqlite_code
   primary=sqlite_code&255 if isinstance(sqlite_code,int) else None
   category,check_access={
    sqlite3.SQLITE_PERM:('ACCESS_DENIED',True),
    sqlite3.SQLITE_AUTH:('ACCESS_DENIED',True),
    sqlite3.SQLITE_READONLY:('READ_ONLY',True),
    sqlite3.SQLITE_CANTOPEN:('OPEN_FAILED',True),
    sqlite3.SQLITE_BUSY:('LOCKED',False),
    sqlite3.SQLITE_LOCKED:('LOCKED',False),
    sqlite3.SQLITE_IOERR:('IO_ERROR',True),
    sqlite3.SQLITE_FULL:('STORAGE_FULL',False),
    sqlite3.SQLITE_CORRUPT:('INVALID_DATABASE',False),
    sqlite3.SQLITE_NOTADB:('INVALID_DATABASE',False),
    sqlite3.SQLITE_SCHEMA:('SCHEMA_ERROR',False),
    sqlite3.SQLITE_CONSTRAINT:('CONSTRAINT_FAILED',False),
   }.get(primary,('DATABASE_ERROR',False))
  elif isinstance(error,OSError):
   os_errno=error.errno
   winerror=getattr(error,'winerror',None)
   if isinstance(os_errno,int):codes['os_errno']=os_errno
   if isinstance(winerror,int):codes['winerror']=winerror
   if winerror in (32,33) or os_errno in (errno.EBUSY,errno.EAGAIN):category='LOCKED'
   elif isinstance(error,PermissionError) or winerror in (5,1314):category,check_access='ACCESS_DENIED',True
   elif os_errno==errno.EROFS:category,check_access='READ_ONLY',True
   elif os_errno==errno.ENOSPC:category='STORAGE_FULL'
   elif isinstance(error,(FileNotFoundError,FileExistsError,NotADirectoryError,IsADirectoryError)):
    category,check_access='PATH_UNAVAILABLE',True
   else:category,check_access='IO_ERROR',True
  code='WINDOWS_COWORK_BROKER_'+category
  self.diagnostic={'error':code,'stage':stage,'ticket_outcome':outcome,
                   'automatic_retry':False,'check_state_access':check_access,**codes}
  super().__init__(code)

class State:
 def __init__(self,folder=None,codec=protect,clock=time.time):self.home=Path(folder or home()).resolve();self.codec=codec;self.clock=clock
 def seal(self,value):return self.codec(json.dumps(value,ensure_ascii=False).encode())
 def unseal(self,value):return json.loads(self.codec(value,True))
 @contextmanager
 def db(self,*,preparing_ticket=False):
  db=None
  stage='state_directory'
  failure=None
  try:
   self.home.mkdir(parents=True,exist_ok=True)
   stage='open'
   db=sqlite3.connect(self.home/'broker.sqlite3',timeout=8,isolation_level=None)
   db.row_factory=sqlite3.Row
   stage='schema'
   db.executescript('''PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS tickets(id TEXT PRIMARY KEY,owner TEXT,created REAL,session TEXT);
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,key_hash TEXT,key_blob BLOB,ticket TEXT UNIQUE,request TEXT,mode TEXT,label TEXT,desktop TEXT,state TEXT,created REAL,touched REAL);
CREATE TABLE IF NOT EXISTS discoveries(id TEXT PRIMARY KEY,session TEXT,payload BLOB,expires REAL);
CREATE TABLE IF NOT EXISTS leases(id TEXT PRIMARY KEY,session TEXT,identity TEXT UNIQUE,payload BLOB,expires REAL);
CREATE TABLE IF NOT EXISTS browser_owners(identity TEXT PRIMARY KEY,session TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS snapshots(id TEXT PRIMARY KEY,lease TEXT,session TEXT,payload BLOB,created REAL);
CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY,session TEXT,request TEXT,intent TEXT,state TEXT,lease TEXT,identity TEXT,payload BLOB,touched REAL,UNIQUE(session,request));''')
   stage='lock'
   db.execute('BEGIN IMMEDIATE')
   stage='ticket_write'
   yield db
   stage='commit'
   db.commit()
  except BaseException as error:
   failure=error
   rolled_back=False
   rollback_failed=False
   if db is not None:
    try:
     if db.in_transaction:
      db.rollback()
      rolled_back=True
    except Exception:
     if not preparing_ticket:raise
     rollback_failed=True
   if preparing_ticket and isinstance(error,Exception):
    # A commit can succeed before its acknowledgement fails. Only a successful
    # rollback of the still-active transaction proves it did not commit.
    ambiguous=(stage=='commit' and not rolled_back) or (stage=='ticket_write' and rollback_failed)
    raise TicketPreparationError(stage,error,'unknown' if ambiguous else 'not_created') from None
   raise
  finally:
   if db is not None:
    try:db.close()
    except Exception as error:
     if not preparing_ticket:raise
     if failure is None:
      # Commit already succeeded, even though the capability cannot be returned.
      raise TicketPreparationError('close',error,'created') from None
 def ticket(self,owner):
  try:token=secrets.token_hex(32)
  except Exception as error:raise TicketPreparationError('ticket_generation',error,'not_created') from None
  with self.db(preparing_ticket=True) as db:db.execute('INSERT INTO tickets VALUES(?,?,?,NULL)',(token,owner,self.clock()))
  return {'session_ticket':token,'expires_in':600}
 def create(self,ticket,request,owner,mode='shared',label=''):
  if mode not in ('private','shared') or not isinstance(request,str) or not request or len(request)>160:raise ValueError('INVALID_SESSION_REQUEST')
  if len(label)>100:raise ValueError('LABEL_TOO_LONG')
  with self.db() as db:
   row=db.execute('SELECT * FROM tickets WHERE id=?',(ticket,)).fetchone()
   if not row or row['owner']!=owner:raise ValueError('SESSION_TICKET_NOT_OWNED')
   if row['session']:
    existing=db.execute('SELECT * FROM sessions WHERE id=?',(row['session'],)).fetchone()
    if existing['request']!=request or existing['mode']!=mode or existing['label']!=label:raise ValueError('SESSION_REQUEST_CONFLICT')
    return self.public(existing)
   if self.clock()-row['created']>600:raise ValueError('SESSION_TICKET_EXPIRED')
   if db.execute("SELECT COUNT(*) FROM sessions WHERE state='open'").fetchone()[0]>=16:raise ValueError('SESSION_LIMIT: release an owned completed session')
   sid=secrets.token_hex(16);key=secrets.token_urlsafe(32);desktop='cw_'+sid if mode=='private' else ''
   db.execute('INSERT INTO sessions VALUES(?,?,?,?,?,?,?,?,?,?,?)',(sid,digest(key),self.seal(key),ticket,request,mode,label,desktop,'open',self.clock(),self.clock()))
   db.execute('UPDATE tickets SET session=? WHERE id=?',(sid,ticket))
   return self.public(db.execute('SELECT * FROM sessions WHERE id=?',(sid,)).fetchone())
 def public(self,row):return {'session_id':row['id'],'session_key':self.unseal(row['key_blob']),'mode':row['mode'],'desktop':row['desktop'],'label':row['label'],'state':row['state'],'input_dir':str(self.home/'sessions'/row['id']/'input'),'output_dir':str(self.home/'sessions'/row['id']/'output')}
 def auth(self,db,sid,key,closed=False):
  row=db.execute('SELECT * FROM sessions WHERE id=?',(sid,)).fetchone()
  if not row or not isinstance(key,str) or not hmac.compare_digest(row['key_hash'],digest(key)):raise ValueError('SESSION_NOT_OWNED')
  if row['state']!='open' and not closed:raise ValueError('SESSION_CLOSED')
  db.execute('UPDATE sessions SET touched=? WHERE id=?',(self.clock(),sid));return row
 def session(self,sid,key):
  with self.db() as db:return dict(self.auth(db,sid,key))
 def discover(self,sid,key,rows):
  result=[]
  with self.db() as db:
   self.auth(db,sid,key)
   for row in rows:
    ref=secrets.token_hex(16);db.execute('INSERT INTO discoveries VALUES(?,?,?,?)',(ref,sid,self.seal(row),self.clock()+120))
    result.append({**{k:v for k,v in row.items() if k not in ('hwnd','process_start')},'window_ref':ref})
  return result
 def reserve_browser(self,sid,key,identity):
  # Reserve the native owner group while the page is still blank. A lease
  # can expire or be released during navigation without transferring the tab.
  with self.db() as db:
   self.auth(db,sid,key)
   if db.execute('SELECT 1 FROM leases WHERE identity=? AND session<>?',(identity,sid)).fetchone():
    raise ValueError('WINDOW_BUSY')
   if db.execute('SELECT 1 FROM browser_owners WHERE identity=?',(identity,)).fetchone():
    raise ValueError('BROWSER_ALREADY_RESERVED')
   db.execute('INSERT INTO browser_owners VALUES(?,?)',(identity,sid))
 def browser_groups(self,sid,key):
  with self.db() as db:
   self.auth(db,sid,key)
   return {r[0] for r in db.execute('SELECT identity FROM browser_owners WHERE session=?',(sid,))}
 def claim(self,sid,key,reference):
  with self.db() as db:
   self.auth(db,sid,key);row=db.execute('SELECT * FROM discoveries WHERE id=? AND session=?',(reference,sid)).fetchone()
   if not row or row['expires']<self.clock():raise ValueError('STALE_WINDOW_LIST: list windows again')
   target=self.unseal(row['payload']);identity=target.get('group_identity',target['identity']);existing=db.execute('SELECT * FROM leases WHERE identity=?',(identity,)).fetchone()
   if db.execute('SELECT 1 FROM browser_owners WHERE identity=? AND session<>?',(identity,sid)).fetchone():
    raise ValueError('WINDOW_BUSY: browser belongs to another conversation')
   if existing and existing['session']!=sid and existing['expires']>self.clock():raise ValueError('WINDOW_BUSY: another conversation owns this window')
   if existing and db.execute("SELECT 1 FROM operations WHERE lease=? AND state='running'",(existing['id'],)).fetchone():raise ValueError('WINDOW_OPERATION_RUNNING')
   if existing:
    db.execute('DELETE FROM leases WHERE id=?',(existing['id'],))
   lease=secrets.token_hex(16);db.execute('INSERT INTO leases VALUES(?,?,?,?,?)',(lease,sid,identity,self.seal(target),self.clock()+LEASE_SECONDS))
   return {'window_lease':lease,'window':{k:v for k,v in target.items() if k not in ('hwnd','process_start')},'lease_seconds':LEASE_SECONDS}
 def target(self,db,sid,key,lease):
  self.auth(db,sid,key);row=db.execute('SELECT * FROM leases WHERE id=? AND session=?',(lease,sid)).fetchone()
  if not row or row['expires']<self.clock():raise ValueError('WINDOW_LEASE_NOT_OWNED_OR_EXPIRED')
  target=self.unseal(row['payload'])
  if target.get('_inspection_stopped'):raise ValueError('WINDOW_INTERFERENCE: release the stopped window lease')
  db.execute('UPDATE leases SET expires=? WHERE id=?',(self.clock()+LEASE_SECONDS,lease));return target
 def stop_inspection(self,sid,key,lease):
  with self.db() as db:
   target=self.target(db,sid,key,lease)
   target['_inspection_stopped']=True
   db.execute('UPDATE leases SET payload=? WHERE id=? AND session=?',(self.seal(target),lease,sid))
 def window(self,sid,key,lease):
  with self.db() as db:return self.target(db,sid,key,lease)
 def snapshot(self,sid,key,lease,nodes):
  snap=secrets.token_hex(16);public=[];private={}
  with self.db() as db:
   self.target(db,sid,key,lease)
   for node in nodes:
    ident=secrets.token_hex(16);private[ident]=node;public.append({**{k:v for k,v in node.items() if k not in ('locator','hwnd','native_parent','native_parent_class')},'element_id':ident})
   db.execute('INSERT INTO snapshots VALUES(?,?,?,?,?)',(snap,lease,sid,self.seal(private),self.clock()))
   old=db.execute('SELECT id FROM snapshots WHERE lease=? ORDER BY created DESC LIMIT -1 OFFSET 16',(lease,)).fetchall()
   for row in old:db.execute('DELETE FROM snapshots WHERE id=?',(row['id'],))
  return {'snapshot_id':snap,'elements':public,'expires_in':120}
 def element(self,sid,key,lease,snapshot,element,include_expiry=False):
  with self.db() as db:
   self.target(db,sid,key,lease);row=db.execute('SELECT * FROM snapshots WHERE id=? AND session=? AND lease=?',(snapshot,sid,lease)).fetchone()
   if not row or self.clock()-row['created']>120:raise ValueError('STALE_SNAPSHOT: inspect window again')
   node=self.unseal(row['payload']).get(element)
   if not node:raise ValueError('ELEMENT_NOT_OWNED')
   return (node,row['created']+120) if include_expiry else node
 def begin(self,sid,key,request,intent,lease=''):
  if not isinstance(request,str) or not request or len(request)>160:raise ValueError('STABLE_REQUEST_ID_REQUIRED')
  signature=digest(intent)
  with self.db() as db:
   self.auth(db,sid,key);target=self.target(db,sid,key,lease) if lease else None
   identity=target.get('group_identity',target['identity']) if target else ''
   previous=db.execute('SELECT * FROM operations WHERE session=? AND request=?',(sid,request)).fetchone()
   if previous:
    if previous['intent']!=signature:raise ValueError('REQUEST_CONFLICT: inspect the original operation')
    return self.operation_row(previous),False
   if lease and db.execute("SELECT 1 FROM operations WHERE identity=? AND state='running'",(identity,)).fetchone():raise ValueError('WINDOW_OPERATION_RUNNING')
   if db.execute("SELECT 1 FROM operations WHERE identity=? AND intent=? AND state='unknown'",(identity,signature)).fetchone():raise ValueError('UNKNOWN_OPERATION: inspect the original result; no replay with a new ID')
   ident=secrets.token_hex(16);db.execute('INSERT INTO operations VALUES(?,?,?,?,?,?,?,?,?)',(ident,sid,request,signature,'running',lease,identity,self.seal({}),self.clock()))
   return {'operation_id':ident,'state':'running'},True
 def finish(self,sid,key,operation,state,result):
  if state not in ('completed','unknown','rejected'):raise ValueError('Invalid operation state')
  with self.db() as db:
   self.auth(db,sid,key);row=db.execute('SELECT * FROM operations WHERE id=? AND session=?',(operation,sid)).fetchone()
   if not row:raise ValueError('OPERATION_NOT_OWNED')
   interaction=result.get('interaction') or {}
   if row['lease'] and (interaction.get('possible_interference') or interaction.get('desktop_changed')):
    held=db.execute('SELECT payload FROM leases WHERE id=? AND session=?',(row['lease'],sid)).fetchone()
    if held:
     stopped={**self.unseal(held['payload']),'_inspection_stopped':True}
     db.execute('UPDATE leases SET payload=? WHERE id=? AND session=?',(self.seal(stopped),row['lease'],sid))
   db.execute('UPDATE operations SET state=?,payload=?,touched=? WHERE id=?',(state,self.seal(result),self.clock(),operation))
   return self.operation_row(db.execute('SELECT * FROM operations WHERE id=?',(operation,)).fetchone())
 def operation_row(self,row):return {'operation_id':row['id'],'state':row['state'],'result':self.unseal(row['payload'])}
 def operation(self,sid,key,operation):
  with self.db() as db:
   self.auth(db,sid,key);row=db.execute('SELECT * FROM operations WHERE id=? AND session=?',(operation,sid)).fetchone()
   if not row:raise ValueError('OPERATION_NOT_OWNED')
   # A dead client may have issued an action; never infer it did not happen.
   if row['state']=='running' and self.clock()-row['touched']>60:
    db.execute("UPDATE operations SET state='unknown' WHERE id=?",(operation,));row=db.execute('SELECT * FROM operations WHERE id=?',(operation,)).fetchone()
   return self.operation_row(row)
 def release(self,sid,key,lease):
  with self.db() as db:
   self.auth(db,sid,key)
   if not db.execute('SELECT 1 FROM leases WHERE id=? AND session=?',(lease,sid)).fetchone():raise ValueError('WINDOW_LEASE_NOT_OWNED_OR_EXPIRED')
   if db.execute("SELECT 1 FROM operations WHERE lease=? AND state='running'",(lease,)).fetchone():raise ValueError('WINDOW_OPERATION_RUNNING')
   db.execute('DELETE FROM leases WHERE id=? AND session=?',(lease,sid))
  return {'released':True,'window_closed':False}
 def close(self,sid,key,verified_closed=()):
  with self.db() as db:
   self.auth(db,sid,key,True)
   if db.execute('SELECT 1 FROM leases WHERE session=?',(sid,)).fetchone():raise ValueError('WINDOW_LEASES_REMAIN: explicitly release owned windows first')
   if db.execute("SELECT 1 FROM operations WHERE session=? AND state='running'",(sid,)).fetchone():raise ValueError('SESSION_OPERATION_RUNNING')
   owned={r[0] for r in db.execute('SELECT identity FROM browser_owners WHERE session=?',(sid,))}
   if owned-set(verified_closed):raise ValueError('BROWSER_WINDOWS_REMAIN')
   db.execute('DELETE FROM browser_owners WHERE session=?',(sid,))
   db.execute("UPDATE sessions SET state='closed' WHERE id=?",(sid,))
  return {'closed':True,'applications_terminated':False}

 def status(self,sid,key):
  with self.db() as db:
   session=self.auth(db,sid,key,True)
   return {'session_id':sid,'mode':session['mode'],'state':session['state'],'leases':[{'window_lease':row['id'],'expires_at':row['expires'],'expired':row['expires']<self.clock()} for row in db.execute('SELECT * FROM leases WHERE session=?',(sid,))],'recent_operations':[{'operation_id':row['id'],'state':row['state']} for row in db.execute('SELECT * FROM operations WHERE session=? ORDER BY touched DESC LIMIT 20',(sid,))]}
 def resume(self,sid,key):
  with self.db() as db:
   row=self.auth(db,sid,key,True);db.execute("UPDATE sessions SET state='open' WHERE id=?",(sid,))
   return {'session_id':sid,'resumed':True,'mode':row['mode']}
