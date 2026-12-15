"""Fixed API adapters and bounded Git calls; credentials never enter argv or URLs."""
from pathlib import Path
from urllib.parse import urlsplit,quote
import base64,json,os,re,shutil,subprocess,tempfile,urllib.error,urllib.request

def origin(value):
    parsed=urlsplit(value)
    try:port=parsed.port
    except ValueError:raise ValueError('Invalid Git server port') from None
    if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('','/') or any(c.isspace() for c in value):raise ValueError('Use an HTTPS server origin without credentials, query, or path')
    return 'https://'+parsed.netloc.lower()

def slug(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}',value) or value in ('.','..') or value.endswith('.git'):raise ValueError('Invalid account/repository name')
    return value

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*unused):raise ValueError('REDIRECT_REFUSED: check the configured server, no credentials were forwarded')

class Client:
    def __init__(self,account):
        self.account=account;self.origin=origin(account['origin']);self.provider=account['provider']
        if self.provider not in ('github','gogs','gitea'):raise ValueError('Unsupported provider')
        self.api=('https://api.github.com' if self.origin=='https://github.com' else self.origin+'/api/v3') if self.provider=='github' else self.origin+'/api/v1'
    def request(self,path,body=None,missing=False,method=None):
        if not path.startswith('/') or '?' in path or '\n' in path:raise ValueError('Invalid fixed API path')
        token=self.account['token']
        headers={'Authorization':('Bearer ' if self.provider=='github' else 'token ')+token,'Accept':'application/json','User-Agent':'codex-toolbox-git-publisher','Content-Type':'application/json'}
        request=urllib.request.Request(self.api+path,headers=headers,data=json.dumps(body).encode() if body is not None else None,method=method)
        try:
            with urllib.request.build_opener(NoRedirect()).open(request,timeout=25) as response:
                data=response.read(2*1024*1024+1)
                if len(data)>2*1024*1024:raise ValueError('API_RESPONSE_TOO_LARGE')
                return json.loads(data) if data else None
        except urllib.error.HTTPError as error:
            if missing and error.code==404:return None
            if error.code==401:raise ValueError('AUTH_EXPIRED: reauthenticate this account; saved credentials were preserved') from None
            if error.code==403:raise ValueError('PERMISSION_DENIED: check token scope or server policy; do not replace passwords on a network error') from None
            raise ValueError('API_HTTP_'+str(error.code)+': inspect the existing operation before retrying a mutation') from None
        except (urllib.error.URLError,TimeoutError,OSError):raise ValueError('API_UNAVAILABLE: retain login and inspect status; no browser publication fallback') from None
        except (json.JSONDecodeError,UnicodeDecodeError):raise ValueError('API_INVALID_RESPONSE: check the server endpoint') from None
    def identity(self):
        value=self.request('/user');return slug(value.get('login') or value.get('username'))
    def repository(self,owner,name):return self.request('/repos/'+slug(owner)+'/'+slug(name),missing=True)
    def create(self,owner,name,private,github_source=None):
        path='/user/repos' if owner==self.account['login'] else '/orgs/'+slug(owner)+'/repos'
        body={'name':slug(name),'private':private,'auto_init':False}
        if self.provider!='github' and github_source:body['description']='此为镜像站；GitHub 原站：'+github_source
        return self.request(path,body)
    def mirror_notice(self,owner,name,github_source,metadata):
        if self.provider=='github':return 'github-original'
        notice='此为镜像站；GitHub 原站：'+github_source
        if metadata.get('description')==notice:return 'description-and-readme'
        try:self.request('/repos/'+slug(owner)+'/'+slug(name),{'description':notice},method='PATCH')
        except ValueError as error:
            if str(error).startswith(('API_HTTP_404:','API_HTTP_405:','API_HTTP_501:')):return 'readme-api-edit-unavailable'
            raise
        current=self.repository(owner,name)
        if not current or current.get('description')!=notice:raise ValueError('MIRROR_NOTICE_NOT_VERIFIED: repository description readback failed')
        return 'description-and-readme'
    def git_url(self,owner,name):return self.origin+'/'+quote(slug(owner))+'/'+quote(slug(name))+'.git'

def git(repo,*args,account=None,remote=None,timeout=60,input_data=None,index=None):
    executable=shutil.which('git')
    if not executable:raise ValueError('GIT_REQUIRED: install Git for Windows; no browser fallback')
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('GIT_','GCM_','GH_','GITHUB_'))}
    env.update(GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT='0',GCM_INTERACTIVE='Never',GIT_ASKPASS=os.devnull)
    configs=[('credential.helper',''),('http.followRedirects','false'),('core.fsmonitor','false'),('core.autocrlf','false'),('commit.gpgsign','false'),('core.logAllRefUpdates','false'),('gc.auto','0')]
    if index:env['GIT_INDEX_FILE']=str(Path(index).resolve())
    if account:
        parsed=urlsplit(remote or '')
        if origin('https://'+parsed.netloc)!=account['origin'] or parsed.scheme!='https' or parsed.username or parsed.password or parsed.query or parsed.fragment:raise ValueError('Credential destination mismatch')
        credentials=base64.b64encode((account['login']+':'+account['token']).encode()).decode()
        configs.append(('http.'+account['origin']+'/.extraheader','Authorization: Basic '+credentials))
    env['GIT_CONFIG_COUNT']=str(len(configs))
    for index,(key,value) in enumerate(configs):env['GIT_CONFIG_KEY_'+str(index)]=key;env['GIT_CONFIG_VALUE_'+str(index)]=value
    with tempfile.TemporaryDirectory(prefix='publisher-no-hooks-') as hooks:
        argv=[executable,'-c','safe.directory='+Path(repo).resolve().as_posix(),'-c','core.hooksPath='+hooks,*args]
        try:result=subprocess.run(argv,cwd=repo,env=env,capture_output=True,input=input_data,timeout=timeout)
        except subprocess.TimeoutExpired:raise ValueError('GIT_TIMEOUT: read the target ref before retrying; the push may have succeeded') from None
    if result.returncode:raise ValueError('GIT_FAILED: check network, permission, or conflicting remote commits; no force push or browser fallback')
    return result.stdout

class Transport:
    def head(self,repo,account,url,branch):
        output=git(repo,'ls-remote','--heads',url,'refs/heads/'+branch,account=account,remote=url).decode().strip()
        if not output:return None
        sha=output.split()[0]
        if not re.fullmatch('[0-9a-f]{40,64}',sha):raise ValueError('Invalid remote reference response')
        return sha
    def push(self,repo,account,url,branch,commit):
        return git(repo,'push','--porcelain',url,commit+':refs/heads/'+branch,account=account,remote=url)
