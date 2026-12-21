"""Inspected inventory, bound change plans and native readback; no automatic trust."""
from pathlib import Path
import copy,fnmatch,ipaddress,json,re,shlex,uuid
from .state import Store,Journal,profile,digest,lock,atomic,protect
from . import transport

READ_FAMILIES={'homepage','dnat','stream_ipport','stream_domain','wireguard','static_rt','syslog-sysevent','cflow'}
def command_prefix(node,directory):
 if not directory:return ''
 if node.get('os')=='windows':return "Set-Location -LiteralPath '"+directory.replace("'","''")+"';"
 return 'cd '+shlex.quote(directory)+' || exit 1\n'

def receipt_with_legacy_diagnostic(item):
 result=item.get('result')
 if item['state']=='unknown' and isinstance(result,dict) and isinstance(result.get('error'),str) and not result['error'].strip():
  # Historical receipts did not record the exception type or stage. Explain
  # this at read time without rewriting the original journal or guessing.
  return {**item,'result':{**result,'error':'LEGACY_ERROR_DETAILS_UNAVAILABLE: the original receipt recorded no error details; result unknown, inspect the actual effect before any new submission','error_code':'LEGACY_ERROR_DETAILS_UNAVAILABLE'}}
 return item

class Ops:
 def __init__(self,home):self.home=Path(home);self.store=Store(home);self.journal=Journal(home)
 def profile(self):return profile(self.home)
 def devices(self):
  p=self.profile();result=[]
  for ident,node in p['devices'].items():
   credential=self.store.load(node.get('credential_ref',ident)) if 'credential_ref' in node else None
   result.append({'id':ident,**{k:v for k,v in node.items() if k not in ('credential_ref',)},'credential_configured':bool(credential)})
  return {'devices':result,'policy':p['policy'],'inventory_observed_at':p.get('observed_at'),'snapshot_is_not_live_health':True}
 def services(self,device=None):
  rows=self.profile().get('services',[])
  return {'observed_at':self.profile().get('observed_at'),'cached':True,'services':[r for r in rows if device is None or r.get('device')==device]}
 def inspect(self,device,view='identity'):
  p=self.profile();node=p['devices'][device]
  if node.get('os')=='windows':
   if view=='projects' and not node.get('project_root'):raise ValueError('This device has no default project root; inspect its existing project path instead of assuming the main server layout')
   commands={'identity':"@{hostname=$env:COMPUTERNAME;username=$env:USERNAME;os=(Get-CimInstance Win32_OperatingSystem).Caption}|ConvertTo-Json -Compress",
    'services':"Get-Service|Select-Object Name,Status,DisplayName|ConvertTo-Json -Compress",
    'listeners':"Get-NetTCPConnection -State Listen|Select-Object LocalAddress,LocalPort,OwningProcess|ConvertTo-Json -Compress",
    'projects':"Get-ChildItem -LiteralPath "+("'"+node.get('project_root','D:\\myproject').replace("'","''")+"'")+" -Directory|Select-Object Name,FullName|ConvertTo-Json -Compress"}
   if view not in commands:raise ValueError('Choose identity/services/listeners/projects')
   command=transport.powershell(commands[view])
  else:
   commands={'identity':'uname -n; uname -srmo','services':"systemctl list-units --type=service --state=running --no-pager --plain" if node.get('os')=='linux' else "for f in /etc/init.d/*; do basename \"$f\"; done; docker ps --format '{{.Names}} {{.Image}} {{.Ports}}'",'listeners':'ss -lntup 2>/dev/null || netstat -lntup 2>/dev/null'}
   if view not in commands:raise ValueError('Choose identity/services/listeners')
   command=commands[view]
  with transport.ssh(p,self.store,device) as client:return {'device':device,'fingerprint':transport.fingerprint(client),**transport.run(client,command)}
 def router_read(self,family,param=None):
  if family not in READ_FAMILIES:raise ValueError('Only inspected read families are available; use native UI/code inspection for an additional firmware endpoint')
  if family=='homepage' and param is None:param={'TYPE':'sysstat'}
  if family=='cflow' and param is None:param={'TYPE':'data','KEYWORDS':''}
  router=transport.Router(self.profile(),self.store)
  try:return router.call(family,param)
  finally:router.close()
 def routes(self):
  cfg=transport.gateway(self.profile(),self.store)
  return {'listeners':[{k:v for k,v in listener.items() if k in ('id','name','host','port','tls','enabled','routes')} for listener in cfg['listeners']]}
 def prepare_command(self,device,command,requested_scope,readback_command,expect=None,working_directory=None):
  if not requested_scope or not readback_command:raise ValueError('Requested task scope and a readback command are required')
  if any(not isinstance(code,str) or not code.strip() or len(code)>200000 for code in (command,readback_command)):raise ValueError('Command and readback must be nonempty and at most 200000 characters')
  p=self.profile()
  if any(self.store.redact(code)!=code for code in (command,readback_command)):raise ValueError('Do not place a saved password/token in a command; use a remote existing secret or private setup')
  node=p['devices'][device];directory=working_directory or node.get('project_root')
  if directory and any(v in directory for v in ('\n','\r','\0')):raise ValueError('Invalid working directory')
  prefix=command_prefix(node,directory)
  if any(len(prefix+code)>200000 for code in (command,readback_command)):raise ValueError('Script including working directory exceeds 200000 characters')
  if node.get('os')!='windows':
   for code in (command,readback_command):transport.posix_script_bytes(prefix+code)
  with transport.ssh(p,self.store,device) as client:key=transport.fingerprint(client)
  return self.journal.prepare({'kind':'command','device':device,'command':command,'requested_scope':requested_scope,'readback_command':readback_command,'expect':expect,'working_directory':directory,'profile_hash':digest(p),'fingerprint':key})
 def prepare_gateway(self,service,target,public_sso=None,internal_only=False,lan_route_id=None,public_route_id=None):
  if not re.fullmatch('[a-z][a-z0-9-]{0,50}',service):raise ValueError('Use a service hostname label')
  from urllib.parse import urlsplit
  u=urlsplit(target)
  if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.query or u.fragment:raise ValueError('Provide a nonsecret HTTP(S) upstream URL')
  p=self.profile()
  if not internal_only and public_sso is None:public_sso=p['policy'].get('public_sso_decisions',{}).get(service)
  if not internal_only and type(public_sso) is not bool:raise ValueError('PUBLIC_SSO_CHOICE_REQUIRED: ask the owner for this service, unless already explicitly specified')
  cfg=transport.gateway(p,self.store);new=copy.deepcopy(cfg);changes=[]
  for side,listener_id,domain,route_id in [('lan',p['gateway']['lan_listener_id'],service+'.'+p['policy']['lan_suffix'],lan_route_id),('public',p['gateway']['public_listener_id'],service+'.'+p['policy']['public_suffix'],public_route_id)]:
   listener=next((v for v in new['listeners'] if v['id']==listener_id),None)
   if not listener:raise ValueError('Configured gateway listener is no longer present')
   matches=[r for r in listener.get('routes',[]) if any(fnmatch.fnmatchcase(domain,x.split('/',1)[0]) for x in r.get('patterns',[]))]
   if route_id:
    route=next((r for r in matches if r['id']==route_id),None)
    if not route:raise ValueError('Selected route does not match the requested domain')
   else:
    if len(matches)>1:raise ValueError('ROUTE_SELECTION_REQUIRED: multiple existing routes match '+domain+'; inspect route IDs before changing')
    route=matches[0] if matches else None
   if side=='public' and internal_only:
    if len(matches)>1:raise ValueError('PUBLIC_EXPOSURE_AMBIGUOUS: inspect all matching public aliases before disabling')
    if route:route['enabled']=False;changes.append({'side':side,'id':route['id'],'enabled':False,'patterns':route['patterns']})
    continue
   if route is None:
    route={'id':'owner-ops-'+service+'-'+side,'name':service+' '+side,'patterns':[domain],'enabled':True,'action':'reverse_proxy','targets':[target],'auth_provider':'none'}
    if any(r['id']==route['id'] for r in listener.get('routes',[])):raise ValueError('A stable route ID is already used by another domain; select the existing route')
    listener.setdefault('routes',[]).append(route)
   else:
    route.update(enabled=True,action='reverse_proxy',targets=[target])
    if domain not in route['patterns']:route['patterns'].append(domain)
   route['auth_provider']='none' if side=='lan' or not public_sso else 'builtin_otp'
   changes.append({'side':side,**{k:route[k] for k in ('id','patterns','enabled','targets','auth_provider')}})
  return self.journal.prepare({'kind':'gateway','profile_hash':digest(p),'base_hash':digest(cfg),'desired_hash':digest(new),'service':service,'target':target,'public_sso':public_sso,'internal_only':internal_only,'lan_route_id':lan_route_id,'public_route_id':public_route_id,'changes':changes})
 def prepare_forward(self,action,fields=None,rule_id=None):
  if action not in ('add','edit','delete'):raise ValueError('Choose add/edit/delete')
  p=self.profile();rows=self.router_read('dnat')['results']['data'];fields=fields or {}
  allowed={'enabled','interface','protocol','wan_port','lan_addr','lan_port','tagname','comment','src_addr'}
  if set(fields)-allowed:raise ValueError('Unsupported native forward field')
  for key in ('wan_port','lan_port'):
   if key in fields:
    port=str(fields[key]);parts=port.split('-')
    if len(parts)>2 or not all(x.isdigit() and 1<=int(x)<=65535 for x in parts) or len(parts)==2 and int(parts[0])>int(parts[1]):raise ValueError('Invalid single port or port range')
    fields[key]=port
  if 'lan_addr' in fields:ipaddress.ip_address(fields['lan_addr'])
  if 'protocol' in fields and fields['protocol'] not in ('tcp','udp','tcp+udp'):raise ValueError('Choose tcp/udp/tcp+udp')
  old=next((r for r in rows if r['id']==rule_id),None)
  if action!='add' and old is None:raise ValueError('Select an existing forward ID')
  native=({k:v for k,v in old.items() if k in allowed} if old else {'enabled':'yes','interface':'all','src_addr':{'custom':{},'object':{}},'comment':''})
  native.update(fields)
  if action!='delete' and any(k not in native for k in ('protocol','wan_port','lan_addr','lan_port','tagname')):raise ValueError('Forward protocol, public/internal port, LAN address and tag are required')
  if action!='add':native['id']=rule_id
  if action=='delete':native={'id':rule_id}
  return self.journal.prepare({'kind':'forward','profile_hash':digest(p),'base_hash':digest(rows),'action':action,'fields':native,'rule_id':rule_id,'before':old})
 def remember_sso(self,plan):
  if plan['kind']!='gateway' or plan['internal_only'] or type(plan.get('public_sso')) is not bool:return
  current=self.profile();current['policy'].setdefault('public_sso_decisions',{})[plan['service']]=plan['public_sso']
  atomic(self.home/'inventory.json',current)
 def apply(self,operation_id,plan_hash):
  with lock(self.home):
   item=self.journal.get(operation_id)
   if item['plan_hash']!=plan_hash:raise ValueError('Preview hash mismatch')
   if item['state']!='prepared':return receipt_with_legacy_diagnostic(item) # Never replay running/unknown/completed effects.
   p=self.profile();plan=item['plan']
   if digest(p)!=plan['profile_hash']:raise ValueError('Inventory changed since preview; prepare a new plan')
   # Fail missing SSH credentials before claiming an authorized write. Only
   # this still-prepared operation can open a login fallback without replaying
   # an existing running/unknown/completed operation.
   device=plan['device'] if plan['kind']=='command' else p['gateway']['device'] if plan['kind']=='gateway' else None
   if device is not None and not self.store.load(p['devices'][device]['credential_ref']):
    raise ValueError('CREDENTIAL_REQUIRED: use masked setup for '+device)
   if not self.journal.claim(operation_id,plan_hash):return receipt_with_legacy_diagnostic(self.journal.get(operation_id))
   try:
    if plan['kind']=='command':
     with transport.ssh(p,self.store,plan['device']) as client:
      if transport.fingerprint(client)!=plan['fingerprint']:raise ValueError('Target fingerprint changed since preview')
      def execute(code):
       node=p['devices'][plan['device']];script=command_prefix(node,plan.get('working_directory'))+code
       if node.get('os')=='windows':return transport.run_powershell(client,script)
       return transport.run_posix(client,script)
      result=execute(plan['command'])
      readback=execute(plan['readback_command']);result['readback']=readback
      passed=result['exit_code']==0 and readback['exit_code']==0 and (plan['expect'] is None or plan['expect'] in readback['stdout'])
      result['verified']=passed
    elif plan['kind']=='gateway':
     current=transport.gateway(p,self.store)
     if digest(current)!=plan['base_hash']:raise ValueError('Gateway changed since preview; no update was sent')
     desired=copy.deepcopy(current)
     for change in plan['changes']:
      listener_id=p['gateway']['lan_listener_id' if change['side']=='lan' else 'public_listener_id'];listener=next(v for v in desired['listeners'] if v['id']==listener_id)
      route=next((r for r in listener.get('routes',[]) if r['id']==change['id']),None)
      if route is None:
       route={'name':plan['service']+' '+change['side'],'action':'reverse_proxy'};listener.setdefault('routes',[]).append(route)
      route.update({k:v for k,v in change.items() if k!='side'})
      if 'targets' in change:route['action']='reverse_proxy'
     if digest(desired)!=plan['desired_hash']:raise ValueError('Reconstructed gateway preview differs; no update was sent')
     atomic(self.home/'backups'/(operation_id+'.dpapi'),protect(json.dumps(current).encode(),'backup-'+operation_id),True)
     reply=transport.gateway(p,self.store,'PUT',desired,operation_id)
     actual=transport.gateway(p,self.store);passed=digest(actual)==plan['desired_hash']
     result={'gateway_reply':reply,'verified':passed,'changes':plan['changes']}
    elif plan['kind']=='forward':
     rows=self.router_read('dnat')['results']['data']
     if digest(rows)!=plan['base_hash']:raise ValueError('Port forwarding changed since preview; no mutation was sent')
     atomic(self.home/'backups'/(operation_id+'.json'),rows)
     router=transport.Router(p,self.store)
     try:reply=router.call('dnat',plan['fields'],'del' if plan['action']=='delete' else plan['action'])
     finally:router.close()
     actual=self.router_read('dnat')['results']['data']
     if plan['action']=='delete':passed=not any(r['id']==plan['rule_id'] for r in actual)
     else:passed=any(all(r.get(k)==v for k,v in plan['fields'].items()) for r in actual)
     result={'router_reply':reply,'verified':passed,'readback':actual}
    else:raise ValueError('Unknown operation kind')
    if passed:self.remember_sso(plan)
    safe=self.store.redact(result);self.journal.finish(operation_id,'completed' if passed else 'unknown',safe)
   except Exception as error:
    self.journal.finish(operation_id,'unknown',{**self.store.error_payload(error),'retry_mutation':False});raise
   return self.journal.get(operation_id)
 def operation_status(self,operation_id):
  with lock(self.home,allow_busy=True) as acquired:
   result=receipt_with_legacy_diagnostic(self.journal.get(operation_id));plan=result['plan']
   needs_reconciliation=result['state'] in ('unknown','running') and plan['kind']=='gateway'
   if not acquired:
    # The journal provides a committed receipt even while an independent
    # apply holds the lock. Remote readback and local SSO/receipt writes must
    # wait until this operation can acquire the same lock itself.
    return {**result,'lock_busy':True,'snapshot_only':True,'reconciliation_deferred':needs_reconciliation}
   if needs_reconciliation:
    current=transport.gateway(self.profile(),self.store)
    if digest(current)==plan['desired_hash']:
     self.remember_sso(plan)
     self.journal.finish(operation_id,'completed',{'verified':True,'reconciled_by_readback':True});return self.journal.get(operation_id)
   return result
