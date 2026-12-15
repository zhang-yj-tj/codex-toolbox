"""Framing diagnostics: evaluate child ancestry separately from parent frame-src."""
from html.parser import HTMLParser
from urllib.parse import urlsplit,urljoin,urlunsplit
import fnmatch,urllib.request,urllib.error

def origin(url):
 u=urlsplit(url);return f'{u.scheme}://{u.hostname}'+((':'+str(u.port)) if u.port and u.port!={'http':80,'https':443}.get(u.scheme) else '')
def safe_url(url):
 u=urlsplit(url);return urlunsplit((u.scheme,u.hostname+((':'+str(u.port)) if u.port else ''),u.path,'',''))
def allows(policy,directive,subject,self_url):
 directives={}
 for part in policy.split(';'):
  if part.strip():
   tokens=part.strip().split();directives.setdefault(tokens[0],tokens[1:])
 values=directives.get(directive)
 if values is None and directive=='frame-src':values=directives.get('child-src',directives.get('default-src'))
 if values is None:return True
 target=origin(subject)
 for value in values:
  if value=="'none'":continue
  if value=="'self'" and target==origin(self_url):return True
  if value=='*':return True
  if value in ('https:','http:') and target.startswith(value+'//'):return True
  if value.startswith(('http://','https://')) and fnmatch.fnmatchcase(target,value.rstrip('/')):return True
 return False
class Page(HTMLParser):
 def __init__(self):super().__init__();self.frames=[]
 def handle_starttag(self,tag,attrs):
  if tag=='iframe':self.frames.append({k:v for k,v in attrs if k in ('src','sandbox','allow')})
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*unused):return None
def audit(profile,url,parent=None):
 allowed=profile['policy']['allowed_web_origins']
 def check(value):
  u=urlsplit(value)
  if origin(value) not in allowed or u.username or u.password or u.scheme not in ('https','http'):raise ValueError('URL is not a configured owner web origin; add the explicitly requested origin to the private inventory')
 check(url)
 if parent:check(parent)
 chain=[];current=url
 for _ in range(6):
  check(current);opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
  try:response=opener.open(current,timeout=12)
  except urllib.error.HTTPError as error:response=error
  with response:
   policies=response.headers.get_all('Content-Security-Policy',[]);xfo=response.headers.get('X-Frame-Options')
   p=Page();p.feed(response.read(512000).decode('utf-8','replace'))
   row={'url':safe_url(current),'status':response.status,'csp':policies,'x_frame_options':xfo,'iframes':[{**f,'src':safe_url(urljoin(current,f['src'])) if f.get('src') else None} for f in p.frames]}
   if parent:
    row['csp_parent_allowed']=all(allows(v,'frame-ancestors',parent,current) for v in policies)
    row['xfo_conflict']=bool(xfo and any(v.strip().upper()=='DENY' or v.strip().upper()=='SAMEORIGIN' and origin(parent)!=origin(current) for v in xfo.split(',')))
    row['framing_headers_allow']=row['csp_parent_allowed'] and not row['xfo_conflict']
   chain.append(row)
   location=response.headers.get('Location')
   if not location or response.status not in (301,302,303,307,308):break
   current=urljoin(current,location) # Preserve the real query in memory, never in the report.
 parent_result=None
 if parent:
  parent_result=audit(profile,parent)
  row=parent_result['chain'][0]
  row['child_origin_allowed']=all(allows(v,'frame-src',url,parent) for v in row['csp'])
 return {'chain':chain,'parent':parent_result,'browser_verification':'required for authenticated navigation, cookies, sandbox and JS frame-breaking; HTTP checks alone are not proof of successful embedding',
  'repair_scope':'Inspect the maintained app and proxy code; allow only configured www ancestors. A parent frame-ancestors none does not block its children. Preserve authentication and other CSP directives; do not use wildcard ancestry.'}
