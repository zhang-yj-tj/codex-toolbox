"""Pinned SSH and specific native router/gateway contracts; credentials stay inside."""
from contextlib import contextmanager
from http.cookies import SimpleCookie
from pathlib import Path
import base64,hashlib,http.client,json,socket,ssl,threading,time,uuid
from .state import SSHCommandFailure

# Keep POSIX exec requests well below the command/string limits on small
# SSH servers, including Dropbear. Count the encoded bytes, not code points.
POSIX_EXEC_MAX_BYTES=4096

@contextmanager
def ssh(profile,store,device):
 import paramiko
 node=profile['devices'].get(device)
 if not node or 'host' not in node:raise ValueError('Select a configured SSH device')
 credential=store.load(node['credential_ref'])
 if not credential:raise ValueError('CREDENTIAL_REQUIRED: use masked setup for '+device)
 client=paramiko.SSHClient();client.load_system_host_keys();client.set_missing_host_key_policy(paramiko.RejectPolicy())
 for filename in profile.get('known_hosts_files',[]):
  if Path(filename).is_file():client.load_host_keys(filename)
 failed=True
 try:
  client.connect(node['host'],port=node.get('port',22),username=credential.get('username',node.get('username')),
   password=credential.get('password'),key_filename=credential.get('key_path'),passphrase=credential.get('key_passphrase'),
   allow_agent=False,look_for_keys=False,timeout=8,banner_timeout=8,auth_timeout=8)
  yield client
  failed=False
 except paramiko.AuthenticationException:raise ValueError('AUTHENTICATION_FAILED: saved credential retained; explicitly reauthenticate '+device) from None
 except paramiko.BadHostKeyException:raise ValueError('HOST_IDENTITY_CHANGED: no trust record or credential was modified') from None
 except (paramiko.SSHException,OSError):raise ValueError('SSH_UNAVAILABLE_OR_UNTRUSTED: inspect network and existing host identity; do not ask for a new password on network failure') from None
 finally:
  try:client.close()
  except Exception as error:
   # Preserve the primary transport error if the connection cleanup also
   # fails. A standalone cleanup failure still has a safe diagnostic.
   if not failed:raise SSHCommandFailure('client_close',type(error).__name__) from None
def fingerprint(client):return 'SHA256:'+base64.b64encode(hashlib.sha256(client.get_transport().get_remote_server_key().asbytes()).digest()).decode().rstrip('=')
def decode_output(data):
 if data.startswith((b'\xff\xfe',b'\xfe\xff')):return data.decode('utf-16'), 'utf-16'
 for encoding in ('utf-8-sig','gb18030','cp1252'):
  try:return data.decode(encoding),encoding
  except UnicodeDecodeError:pass
 return data.decode('utf-8','replace'),'utf-8-replacement'

def run(client,command,timeout=60,input_data=None):
 if not isinstance(command,str) or not command.strip() or len(command)>200000:raise ValueError('Invalid command')
 if input_data is not None and (not isinstance(input_data,bytes) or len(input_data)>2*1024*1024):raise ValueError('Bounded encoded script input required')
 channel=None;timer=None;stage='open_session';out=bytearray();err=bytearray()
 expired=threading.Event();close_lock=threading.Lock();closing=False
 def close_channel():
  nonlocal closing
  with close_lock:
   if channel is None or closing:return
   closing=True
  try:channel.close()
  except Exception:pass # Keep the primary diagnostic or known exit status.
 def expire():
  expired.set()
  close_channel()
 def check_deadline():
  if expired.is_set() or time.monotonic()>deadline:raise SSHCommandFailure(stage,'TimeoutError','Command timed out')
 try:
  channel=client.get_transport().open_session(timeout=8)
  deadline=time.monotonic()+timeout
  # Paramiko's exec acknowledgement has no channel timeout. Closing this
  # particular channel wakes its event wait and terminates stalled stdin.
  stage='exec_command';timer=threading.Timer(timeout,expire);timer.daemon=True;timer.start()
  check_deadline();channel.exec_command(command);check_deadline()
  if input_data is not None:
   stage='stdin_send';channel.settimeout(timeout);channel.sendall(input_data);check_deadline()
   stage='stdin_eof';channel.shutdown_write();check_deadline()
  stage='receive_output'
  while True:
   check_deadline()
   if channel.recv_ready():out.extend(channel.recv(65536))
   if channel.recv_stderr_ready():err.extend(channel.recv_stderr(65536))
   if len(out)+len(err)>1024*1024:raise SSHCommandFailure(stage,'ValueError','Output limit exceeded')
   if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():break
   time.sleep(.02)
  stage='exit_status';exit_code=channel.recv_exit_status();check_deadline()
  if exit_code==-1:raise SSHCommandFailure(stage,'MissingExitStatus','Remote command supplied no exit status')
  stdout,out_encoding=decode_output(bytes(out));stderr,err_encoding=decode_output(bytes(err))
  return {'exit_code':exit_code,'stdout':stdout,'stderr':stderr,'stdout_encoding':out_encoding,'stderr_encoding':err_encoding}
 except SSHCommandFailure:raise
 except Exception as error:
  # Error objects from SSH libraries can contain empty strings or details
  # about the submitted command. Only the stage and type leave this layer.
  if expired.is_set():raise SSHCommandFailure(stage,'TimeoutError','Command timed out') from None
  raise SSHCommandFailure(stage,type(error).__name__) from None
 finally:
  if timer is not None:timer.cancel()
  close_channel()

def posix_script_bytes(code):
 if not isinstance(code,str) or not code.strip() or len(code)>200000 or '\0' in code:raise ValueError('POSIX shell script must be nonempty, NUL-free and at most 200000 characters')
 try:return code.encode('utf-8')
 except UnicodeEncodeError:raise ValueError('POSIX shell script must be valid UTF-8 text') from None

def run_posix(client,code,timeout=60):
 payload=posix_script_bytes(code)
 if len(payload)<=POSIX_EXEC_MAX_BYTES:return run(client,code,timeout=timeout)
 nonce=uuid.uuid4().hex
 marker='OWNER_OPS_END_'+nonce
 while marker in code:
  nonce=uuid.uuid4().hex;marker='OWNER_OPS_END_'+nonce
 variable='_owner_ops_script_'+nonce
 # The shell reads the entire payload before evaluation. The marker guards
 # against truncated transfers and preserves trailing newlines through $(cat).
 # The script's stdin is already at EOF, so read cannot consume its source.
 # Evaluate in the same shell context and remove the temporary shell variable.
 bootstrap=(f'{variable}=$(cat) || exit 125\n'
            f'case "${variable}" in\n'
            f'*{marker}) eval "unset {variable}\n${{{variable}%{marker}}}" ;;\n'
            "*) printf '%s\\n' 'SSH_POSIX_STDIN_INCOMPLETE' >&2; exit 125 ;;\n"
            'esac')
 return run(client,bootstrap,timeout=timeout,input_data=payload+marker.encode('ascii'))
def powershell(code):return 'powershell.exe -NoLogo -NoProfile -NonInteractive -EncodedCommand '+base64.b64encode(("$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);"+code+";if ((Test-Path variable:LASTEXITCODE) -and $LASTEXITCODE -ne 0) {exit $LASTEXITCODE}").encode('utf-16-le')).decode()

def run_powershell(client,code,timeout=60):
 if not isinstance(code,str) or not code.strip() or len(code)>200000:raise ValueError('PowerShell script must be nonempty and at most 200000 characters')
 command=powershell(code)
 if len(command.encode('utf-16-le'))//2<=7500:return run(client,command,timeout=timeout)
 payload=command.rsplit(' ',1)[1].encode('ascii')
 # A Windows SSH host may keep the child stdin pipe open after channel EOF.
 # Read the exact ASCII length and reject a short read before running any code.
 bootstrap=powershell(
  f'$opsInput=[char[]]::new({len(payload)});'
  "if ([Console]::In.ReadBlock($opsInput,0,$opsInput.Length) -ne $opsInput.Length) "
  "{[Console]::Error.WriteLine('SSH_POWERSHELL_STDIN_INCOMPLETE');exit 125};"
  '$opsScript=[Text.Encoding]::Unicode.GetString([Convert]::FromBase64CharArray($opsInput,0,$opsInput.Length));'
  '[Console]::SetIn([IO.TextReader]::Null);& ([ScriptBlock]::Create($opsScript))')
 return run(client,bootstrap,timeout=timeout,input_data=payload)
def gateway(profile,store,method='GET',body=None,operation_id=None):
 node=profile['gateway']
 if method not in ('GET','PUT'):raise ValueError('Unsupported gateway method')
 if method=='PUT' and not operation_id:raise ValueError('Idempotency key required')
 with ssh(profile,store,node['device']) as client:
  channel=client.get_transport().open_channel('direct-tcpip',(node['host'],node['port']),('127.0.0.1',0),timeout=8)
  connection=http.client.HTTPConnection(node['host'],node['port'],timeout=25);connection.sock=channel
  try:
   headers={'Content-Type':'application/json'}
   if operation_id:headers['Idempotency-Key']='owner-ops-'+operation_id
   connection.request(method,'/api/config',json.dumps(body).encode() if body is not None else None,headers)
   response=connection.getresponse();value=json.loads(response.read(2*1024*1024+1))
   if response.status!=200:raise ValueError('Gateway request rejected: '+str(response.status))
   return value
  finally:connection.close()
class Router:
 def __init__(self,profile,store):
  from urllib.parse import urlsplit
  self.config=profile['router'];url=urlsplit(self.config['url'])
  if url.scheme!='https' or url.username or url.password or url.query:raise ValueError('Router requires a configured verified HTTPS origin')
  secret=store.load(self.config['credential_ref'])
  if not secret:raise ValueError('Router login payload missing; use masked setup/import from the existing deployed account')
  self.connection=http.client.HTTPSConnection(url.hostname,url.port or 443,context=ssl.create_default_context(),timeout=20)
  self.connection.request('POST','/Action/login',json.dumps(secret['login_payload']),{'Content-Type':'application/json'})
  response=self.connection.getresponse();value=json.loads(response.read(1024*1024))
  if value.get('code') not in (0,10000):self.close();raise ValueError('Router authentication failed; saved credential retained')
  cookie=SimpleCookie()
  for name,value in response.getheaders():
   if name.lower()=='set-cookie':cookie.load(value)
  self.cookie='; '.join(m.OutputString().split(';',1)[0] for m in cookie.values())
  if not self.cookie:self.close();raise ValueError('Router returned no authenticated session')
 def call(self,family,param=None,action='show'):
  self.connection.request('POST','/Action/call',json.dumps({'func_name':family,'action':action,'param':param or {'TYPE':'data,total','limit':'0,100'}}),{'Content-Type':'application/json','Cookie':self.cookie})
  response=self.connection.getresponse();value=json.loads(response.read(2*1024*1024))
  if value.get('code')!=0:raise ValueError('Router request unavailable: '+family+'/'+action)
  return value
 def close(self):self.connection.close()
