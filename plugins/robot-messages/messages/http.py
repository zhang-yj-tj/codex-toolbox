"""Exact owner API paths, verified TLS and non-following mutation requests."""
from http.cookiejar import Cookie,CookieJar
import json,urllib.request,urllib.error
from .state import Vault,lock

ENDPOINTS={
 'mail':{'lan':'https://mail.lhome.zhangyjfile.top','public':'https://mail.home.zhangyjfile.top:8088'},
 'sms':{'lan':'https://sms.lhome.zhangyjfile.top','public':'https://sms.home.zhangyjfile.top:8088'}}
PROBE={'mail':'/api/health','sms':'/api/sms'}
ALLOWED={'GET':{'/api/health','/api/traffic','/api/sms','/api/emails'},'POST':{'/api/send'}}
MAX_RESPONSE=8*1024*1024

class LoginRequired(ValueError):pass
class NetworkUnavailable(ValueError):pass
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def valid_probe(channel,value):
    if not isinstance(value,dict):return False
    if channel=='mail':return value.get('status')=='ok' and 'accounts' in value
    return type(value.get('count')) is int and value['count']>=0 and isinstance(value.get('messages'),list)

def cookiejar(state):
    jar=CookieJar()
    for c in state.get('cookies',[]):
        domain=c['domain'];expires=c.get('expires',-1)
        rest={'SameSite':c.get('sameSite','Lax')}
        if c.get('httpOnly'):rest['HttpOnly']=None
        jar.set_cookie(Cookie(0,c['name'],c['value'],None,False,domain,domain.startswith('.'),domain.startswith('.'),c.get('path','/'),True,c.get('secure',True),int(expires) if expires>0 else None,expires<=0,None,None,rest,False))
    return jar

class HTTP:
    def __init__(self,home,opener_factory=None):self.home=home;self.vault=Vault(home);self.opener_factory=opener_factory
    def request(self,channel,mode,path,method='GET',payload=None,request_id=None):
        if channel not in ENDPOINTS or mode not in ('lan','public'):raise ValueError('Unknown service or transport')
        if path not in ALLOWED.get(method,set()):raise ValueError('Unsupported API path')
        if path=='/api/sms' and channel!='sms' or path=='/api/emails' and channel!='mail':raise ValueError('API does not belong to this service')
        if method=='POST' and not request_id:raise ValueError('A stable request_id is required')
        session=self.vault.load() if mode=='public' else {'state':{},'epoch':0}
        jar=cookiejar(session.get('state',{}));origin=ENDPOINTS[channel][mode]
        url=origin+path
        if request_id:
            from urllib.parse import urlencode
            url+='?'+urlencode({'request_id':request_id})
        headers={'Accept':'application/json','Origin':origin,'User-Agent':session.get('user_agent','CodexToolbox-RobotMessages/0.1.1')}
        data=None
        if payload is not None:data=json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode();headers['Content-Type']='application/json'
        if request_id:headers['Idempotency-Key']=request_id
        opener=self.opener_factory(jar) if self.opener_factory else urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPCookieProcessor(jar))
        try:
            try:response=opener.open(urllib.request.Request(url,data,headers,method=method),timeout=120 if method=='POST' else 12)
            except urllib.error.HTTPError as error:response=error
            with response:
                status=response.status;ctype=response.headers.get('Content-Type','');raw=response.read(MAX_RESPONSE+1)
        except OSError:raise NetworkUnavailable('NETWORK_UNAVAILABLE: network/TLS failed; no automatic request retry') from None
        if status in (301,302,303,307,308,401,403) or ('text/html' in ctype and mode=='public'):
            if mode!='public':raise ValueError('UNEXPECTED_LAN_AUTH: inspect the internal route; no public login or message retry was attempted')
            raise LoginRequired('LOGIN_REQUIRED: public SSO must be completed; no redirects or message retry were followed')
        if len(raw)>MAX_RESPONSE:raise ValueError('API response exceeds eight MiB; no response body was logged')
        try:value=json.loads(raw)
        except (ValueError,UnicodeError):raise ValueError('API_PROTOCOL_ERROR: expected JSON; no response body was logged') from None
        if not isinstance(value,dict):raise ValueError('API_PROTOCOL_ERROR: expected an object')
        if mode=='public':
            # Persist sliding cookie expiry without overwriting a concurrent logout/login.
            with lock(self.home):
                latest=self.vault.load()
                if latest.get('epoch',0)==session.get('epoch',0):
                    latest['state']['cookies']=[{'name':c.name,'value':c.value,'domain':c.domain,'path':c.path,'secure':c.secure,'expires':c.expires or -1,'httpOnly':c.has_nonstandard_attr('HttpOnly'),'sameSite':{'strict':'Strict','lax':'Lax','none':'None'}.get(str(c.get_nonstandard_attr('SameSite','Lax')).lower(),'Lax')} for c in jar]
                    self.vault.save(latest)
        return status,value
    def probe(self,channel,mode):
        status,value=self.request(channel,mode,PROBE[channel])
        if status!=200 or not valid_probe(channel,value):raise ValueError('API_UNAVAILABLE: service health/schema did not match; saved SSO retained')
        return value
