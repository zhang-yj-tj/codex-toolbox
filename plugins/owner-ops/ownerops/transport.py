"""Pinned SSH and specific native router/gateway contracts; credentials stay inside."""
from contextlib import contextmanager
from http.cookies import SimpleCookie
from pathlib import Path
import base64,hashlib,http.client,json,socket,ssl,time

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
 try:
  client.connect(node['host'],port=node.get('port',22),username=credential.get('username',node.get('username')),
   password=credential.get('password'),key_filename=credential.get('key_path'),passphrase=credential.get('key_passphrase'),
   allow_agent=False,look_for_keys=False,timeout=8,banner_timeout=8,auth_timeout=8)
  yield client
 except paramiko.AuthenticationException:raise ValueError('AUTHENTICATION_FAILED: saved credential retained; explicitly reauthenticate '+device) from None
 except paramiko.BadHostKeyException:raise ValueError('HOST_IDENTITY_CHANGED: no trust record or credential was modified') from None
 except (paramiko.SSHException,OSError):raise ValueError('SSH_UNAVAILABLE_OR_UNTRUSTED: inspect network and existing host identity; do not ask for a new password on network failure') from None
 finally:client.close()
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
 channel=client.get_transport().open_session(timeout=8);channel.exec_command(command);out=bytearray();err=bytearray();deadline=time.monotonic()+timeout
 try:
  if input_data is not None:
   channel.settimeout(timeout);channel.sendall(input_data);channel.shutdown_write()
  while True:
   if channel.recv_ready():out.extend(channel.recv(65536))
   if channel.recv_stderr_ready():err.extend(channel.recv_stderr(65536))
   if len(out)+len(err)>1024*1024:raise ValueError('Output limit exceeded; result unknown, inspect operation status')
   if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():break
   if time.monotonic()>deadline:raise ValueError('Command timed out; result unknown, do not repeat automatically')
   time.sleep(.02)
  stdout,out_encoding=decode_output(bytes(out));stderr,err_encoding=decode_output(bytes(err))
  return {'exit_code':channel.recv_exit_status(),'stdout':stdout,'stderr':stderr,'stdout_encoding':out_encoding,'stderr_encoding':err_encoding}
 finally:channel.close()
def powershell(code):return 'powershell.exe -NoLogo -NoProfile -NonInteractive -EncodedCommand '+base64.b64encode(("$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);"+code+";if ((Test-Path variable:LASTEXITCODE) -and $LASTEXITCODE -ne 0) {exit $LASTEXITCODE}").encode('utf-16-le')).decode()

def run_powershell(client,code,timeout=60):
 if not isinstance(code,str) or not code.strip() or len(code)>200000:raise ValueError('PowerShell script must be nonempty and at most 200000 characters')
 command=powershell(code)
 if len(command.encode('utf-16-le'))//2<=7500:return run(client,command,timeout=timeout)
 # SSH transports stdin separately from cmd.exe's command line. Only base64
 # ASCII crosses stdin; the same reviewed script and error policy execute once.
 bootstrap='powershell.exe -NoLogo -NoProfile -NonInteractive -Command "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);$opsScript=[Text.Encoding]::Unicode.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd()));& ([ScriptBlock]::Create($opsScript))"'
 return run(client,bootstrap,timeout=timeout,input_data=command.rsplit(' ',1)[1].encode('ascii'))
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
