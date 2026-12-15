"""Reuse the existing importer Gogs credential without copying or prompting."""
from pathlib import Path
import base64,json,os,urllib.request,urllib.error,uuid
from .state import Store,protect,lock,digest
from .remote import NoRedirect

ORIGIN='https://git.home.zhangyjfile.top:8088'
SOURCE=ORIGIN+'/zhang-yj/codex-toolbox.git';USERNAME='zhang-yj'
# Historical DPAPI entropy/receipt identity only; never a request destination.
LEGACY_CREDENTIAL_SOURCE=ORIGIN+'/toolbox/codex-toolbox.git'

def password(path=None):
    path=Path(path) if path else Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'CodexToolbox/credentials/plugin-importer-gogs.dpapi'
    if not path.is_file():raise ValueError('LEGACY_LOGIN_MISSING: run importer setup once; do not put a password in chat')
    data=path.read_bytes()
    if not data.startswith(b'CTB1'):raise ValueError('Invalid legacy credential; preserve the original file')
    for source in (SOURCE,LEGACY_CREDENTIAL_SOURCE):
        try:value=json.loads(protect(data[4:],True,(source+'|'+USERNAME).encode()))
        except (ValueError,UnicodeDecodeError):continue
        if value.get('source')!=source or value.get('username')!=USERNAME or not value.get('password'):raise ValueError('Legacy credential identity mismatch')
        return value['password']
    raise ValueError('Could not unlock shared Gogs credential; preserve the existing file')

def verify(account):
    if account['origin']!=ORIGIN or account['login']!=USERNAME:raise ValueError('Legacy credential destination mismatch')
    header='Basic '+base64.b64encode((USERNAME+':'+account['token']).encode()).decode()
    request=urllib.request.Request(ORIGIN+'/api/v1/users/'+USERNAME+'/tokens',headers={'Authorization':header})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(request,timeout=20) as response:
            if response.status!=200:raise ValueError('LEGACY_AUTH_UNAVAILABLE')
            # Deliberately never read the token-list response body.
    except urllib.error.HTTPError as error:
        if error.code==401:raise ValueError('AUTH_EXPIRED: run the existing importer setup to renew this account') from None
        raise ValueError('LEGACY_AUTH_UNAVAILABLE: preserve saved credentials') from None
    except OSError:raise ValueError('LEGACY_AUTH_UNAVAILABLE: preserve saved credentials') from None

def reuse(home):
    account={'id':digest({'origin':ORIGIN,'login':USERNAME,'legacy':True})[:24],'provider':'gogs','origin':ORIGIN,'login':USERNAME,'credential_source':'plugin-importer-gogs'}
    verify({**account,'token':password()})
    with lock(home):
        store=Store(home);value=store.accounts()
        if account['id'] not in value['accounts']:
            value['accounts'][account['id']]=account
            value['active'].setdefault(ORIGIN,account['id']);value['epoch']=uuid.uuid4().hex;store.save_accounts(value)
    return {'reused':True,'account':account,'shared_credential_file':True}
