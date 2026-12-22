"""Verified Git publisher dependency/bootstrap and a secret-free stdin bridge."""
from pathlib import Path
import hashlib,json,os,re,subprocess,sys
ROOT=Path(__file__).resolve().parent
SOURCE='https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox.git'

class PublisherAuthenticationRequired(ValueError):
    """Keep the supported local login response without disguising a failed write."""
    def __init__(self, value):
        code=value.get('error','AUTHENTICATION_REQUIRED')
        if code not in {'LEGACY_LOGIN_MISSING','AUTH_EXPIRED','API_TOKEN_REQUIRED','ACCOUNT_UNAVAILABLE','PUBLICATION_PLATFORMS_REQUIRED'}:
            code='AUTHENTICATION_REQUIRED'
        super().__init__(code)
        incoming=value.get('login') if isinstance(value.get('login'),dict) else {}
        fields={'state','window_opened','window_requested','interaction_id','error_code','configured','reused','signed_in','login_plugin','authentication_required','business_replayed'}
        public={key:incoming[key] for key in fields if key in incoming}
        if incoming.get('automatic_retry') is False:
            public['automatic_retry']=False
        observed=incoming.get('last_observed')
        if incoming.get('error_code')=='INTERACTION_STATE_BUSY' and isinstance(observed,dict):
            public['last_observed']={key:observed[key] for key in ('state','window_opened','updated','error_code') if key in observed}
        self.result={'state':'authentication_required','error':code,
                     'login':public,
                     'operation_replayed':False,
                     'operation_state':value.get('operation_state','inspect_existing_receipt')}

def home():return Path(os.environ.get('TOOLBOX_HOME') or Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'CodexToolbox').resolve()

def tree(path):
    entries=[]
    for root,dirs,names in os.walk(path,followlinks=False):
        for name in dirs+names:
            item=Path(root)/name
            if item.is_symlink() or getattr(item,'is_junction',lambda:False)():raise ValueError('Linked dependency refused')
        dirs[:]=sorted(n for n in dirs if n not in ('.git','__pycache__','.pytest_cache'))
        for name in sorted(names):
            item=Path(root)/name
            entries.append(item)
    value=hashlib.sha256()
    for item in sorted(entries,key=lambda p:p.relative_to(path).as_posix()):value.update(item.relative_to(path).as_posix().encode()+b'\0'+hashlib.sha256(item.read_bytes()).digest())
    return value.hexdigest()

def checkout(repo=None):
    candidates=[Path(repo)] if repo else ([Path(os.environ['TOOLBOX_REPO'])] if os.environ.get('TOOLBOX_REPO') else [])+[ROOT.parents[1]]
    for candidate in candidates:
        path=candidate.resolve();catalog=path/'catalog/catalog.json'
        if catalog.is_file() and json.loads(catalog.read_text(encoding='utf-8')).get('marketplace_source')==SOURCE:return path
    return None

def verify_root(root,expected):
    root=Path(root).resolve();manifest=json.loads((root/'plugin.json').read_text(encoding='utf-8'))
    if manifest.get('name')!='git-publisher' or not re.fullmatch(r'\d+\.\d+\.\d+',manifest.get('version','')) or tuple(map(int,manifest['version'].split('.')))<(0,2,5):raise ValueError('Git publisher 0.2.5+ is required')
    if tree(root)!=expected:raise ValueError('Git publisher content differs from its verified catalog/receipt')
    return root

def locate(repo=None):
    selected=checkout(repo)
    if selected:
        catalog=json.loads((selected/'catalog/catalog.json').read_text(encoding='utf-8'));item=next((p for p in catalog['plugins'] if p['id']=='git-publisher'),None)
        if not item:raise ValueError('Configured marketplace has no git-publisher package')
        candidate=(selected/item['path']).resolve()
        if not candidate.is_relative_to(selected):raise ValueError('Publisher path escapes the selected marketplace')
        return verify_root(candidate,item['sha256'])
    state_path=home()/'state.json'
    state=json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {}
    item=state.get('plugins',{}).get('git-publisher')
    if not item or item.get('marketplace_source')!=SOURCE:raise ValueError('GIT_PUBLISHER_REQUIRED: run first-install bootstrap through the toolbox manager')
    native=item.get('native_installed_path')
    if item.get('native_registered') and native:return verify_root(Path(native),item['source_sha256'])
    return verify_root(home()/item['artifact'],item['installed_sha256'])

def bootstrap(repo=None,manager_home=None,register=True):
    selected=checkout(repo)
    if not selected:raise ValueError('MARKETPLACE_CHECKOUT_REQUIRED: use manage-toolbox to select/clone the existing Gogs market, then run setup --repo; do not create another market')
    sys.path.insert(0,str(selected/'plugins/toolbox-manager'))
    from toolbox.manager import Manager
    # The importer owns this first-login interaction. Its Git dependency will
    # reuse that credential by reference instead of opening a second PAT form.
    manager=Manager(selected,manager_home);result=manager.install('git-publisher',register=register,interactive_onboarding=False)
    if register and result.get('registration',{}).get('status')!='registered':raise ValueError('GIT_PUBLISHER_INSTALL_PENDING: package prepared but native registration is not verified; inspect its existing receipt')
    item=manager.state()['plugins']['git-publisher'];path=verify_root(Path(item.get('native_installed_path') or manager.home/item['artifact']),item['source_sha256'] if item.get('native_registered') else item['installed_sha256'])
    return {'plugin':'git-publisher','version':item['version'],'prepared':True,'native_registered':bool(item.get('native_registered')),'new_session_required':bool(register),'root':str(path)}

def invoke(name,arguments,repo=None,publisher_root=None):
    root=Path(publisher_root) if publisher_root else locate(repo)
    request=json.dumps({'name':name,'arguments':arguments},ensure_ascii=False).encode()
    if len(request)>1024*1024:raise ValueError('Publisher request too large')
    try:result=subprocess.run([sys.executable,'-B',str(root/'main.py'),'--request-stdin'],input=request,
                              capture_output=True,timeout=600 if name=='publish_marketplace' else 240,
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    except subprocess.TimeoutExpired:raise ValueError('PUBLISHER_TIMEOUT: reconcile the existing remote action; never assume it failed') from None
    try:value=json.loads(result.stdout)
    except (ValueError,UnicodeDecodeError):raise ValueError('Publisher returned an invalid response; no alternative transport was used') from None
    if result.returncode:
        if value.get('state')=='authentication_required':raise PublisherAuthenticationRequired(value)
        raise ValueError(value.get('error','Publisher operation failed'))
    return value

class Remote:
    ensures_open=True
    def __init__(self,repo=None):self.repo=repo
    def call(self,action,record):return invoke('marketplace_feedback',{'action':action,'record':record},repo=self.repo)
    def find(self,report_id):return self.call('find',{'id':report_id})
    def status(self,number,report_id):return self.call('status',{'id':report_id,'issue':{'number':number}})
    def create(self,record):return self.call('create',record)
    def close(self,record):return self.call('close',record)
    def update(self,record):return self.call('update',record)
    def append(self,record):return self.call('append',record)
    def reopen(self,record):return self.call('reopen',record)
