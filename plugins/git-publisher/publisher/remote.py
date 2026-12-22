"""Fixed API adapters and bounded Git calls; credentials never enter argv or URLs."""
from pathlib import Path
from urllib.parse import urlsplit,quote,urlencode,parse_qs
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
    def request(self,path,body=None,missing=False,method=None,query=None,with_headers=False):
        if not path.startswith('/') or '?' in path or '\n' in path:raise ValueError('Invalid fixed API path')
        legacy=self.account.get('credential_source')=='plugin-importer-gogs'
        if legacy and (body is not None or method not in (None,'GET')):raise ValueError('API_TOKEN_REQUIRED: legacy password is reused for marketplace Git/Issue transport; use the login window for general API writes')
        headers={'Accept':'application/json','User-Agent':'codex-toolbox-git-publisher','Content-Type':'application/json'}
        if not legacy:headers['Authorization']=('Bearer ' if self.provider=='github' else 'token ')+self.account['token']
        if query is not None and (not isinstance(query,dict) or any(not isinstance(k,str) or not isinstance(v,(str,int)) for k,v in query.items())):raise ValueError('Invalid fixed API query')
        url=self.api+path+('?' + urlencode(query) if query else '')
        request=urllib.request.Request(url,headers=headers,data=json.dumps(body).encode() if body is not None else None,method=method)
        try:
            with urllib.request.build_opener(NoRedirect()).open(request,timeout=25) as response:
                data=response.read(2*1024*1024+1)
                if len(data)>2*1024*1024:raise ValueError('API_RESPONSE_TOO_LARGE')
                value=json.loads(data) if data else None
                return {'data':value,'headers':dict(response.headers)} if with_headers else value
        except urllib.error.HTTPError as error:
            if missing and error.code==404:return None
            if error.code==401:
                if legacy:raise ValueError('API_TOKEN_REQUIRED: this endpoint does not accept the shared Gogs password; use supported native marketplace Issue operations or an existing platform token. The saved password was not shown to be expired') from None
                raise ValueError('AUTH_EXPIRED: reauthenticate this account; saved credentials were preserved') from None
            if error.code==403:raise ValueError('PERMISSION_DENIED: check token scope or server policy; do not replace passwords on a network error') from None
            raise ValueError('API_HTTP_'+str(error.code)+': inspect the existing operation before retrying a mutation') from None
        except (urllib.error.URLError,TimeoutError,OSError):raise ValueError('API_UNAVAILABLE: retain login and inspect status; no browser publication fallback') from None
        except (json.JSONDecodeError,UnicodeDecodeError):raise ValueError('API_INVALID_RESPONSE: check the server endpoint') from None
    def identity(self):
        if self.account.get('credential_source')=='plugin-importer-gogs':
            from .legacy import verify
            verify(self.account);return self.account['login']
        value=self.request('/user');return slug(value.get('login') or value.get('username'))
    def pages(self,path,query=None,max_pages=100):
        """Read every advertised page; partial inventories never authorize creation."""
        params=dict(query or {});params.update(per_page=100,limit=100,page=1);items=[];seen=set()
        for unused in range(max_pages):
            marker=json.dumps(params,sort_keys=True)
            if marker in seen:raise ValueError('PAGINATION_LOOP: inventory is incomplete')
            seen.add(marker);result=self.request(path,query=params,with_headers=True);value=result['data']
            rows=value.get('items',value.get('data',[])) if isinstance(value,dict) else value
            if not isinstance(rows,list):raise ValueError('INVALID_LIST_RESPONSE')
            items.extend(rows);headers={k.lower():v for k,v in result['headers'].items()};link=headers.get('link','')
            next_url=next((m[0] for m in re.findall(r'<([^>]+)>\s*;\s*rel="(\w+)"',link) if m[1]=='next'),None)
            if next_url:
                parsed=urlsplit(next_url);base=urlsplit(self.api)
                if parsed.scheme!=base.scheme or parsed.netloc!=base.netloc or parsed.path!=base.path+path or parsed.username or parsed.password or parsed.fragment:raise ValueError('PAGINATION_DESTINATION_REFUSED')
                params={k:v[-1] for k,v in parse_qs(parsed.query).items()}
            elif len(rows)>=100:params['page']=int(params.get('page',1))+1
            else:return items
        raise ValueError('PAGINATION_LIMIT: complete inventory unavailable; repository creation is blocked')
    def owned_repositories(self):
        repos=[r for r in self.pages('/user/repos',{'affiliation':'owner','sort':'full_name','visibility':'all'}) if (r.get('owner',{}).get('login') or r.get('owner',{}).get('username') or '').casefold()==self.account['login'].casefold()]
        if self.provider=='github':
            result=self.request('/user',with_headers=True);profile=result['data'];expected=profile.get('owned_private_repos')
            headers={k.lower():v for k,v in result['headers'].items()}
            scopes={scope.strip() for scope in headers.get('x-oauth-scopes','').split(',')}
            public=profile.get('public_repos')
            private_count=sum(bool(r.get('private')) for r in repos)
            # Full classic/OAuth repo scope covers private repositories even
            # without read:user, which controls private profile fields only.
            private_verified=(private_count==expected if type(expected) is int else 'repo' in scopes)
            if not private_verified or type(public) is not int or sum(not r.get('private') for r in repos)!=public:raise ValueError('PERSONAL_INVENTORY_VISIBILITY_UNVERIFIED: use a token that can enumerate all owned public/private repositories; do not infer absence from a restricted list')
        return repos
    def readme(self,owner,name):
        value=self.request('/repos/'+slug(owner)+'/'+slug(name)+'/readme',missing=True)
        if not value:return ''
        if value.get('encoding')!='base64' or value.get('size',0)>128*1024:raise ValueError('README_UNINSPECTABLE')
        try:return base64.b64decode(value.get('content',''),validate=False).decode('utf-8')[:50000]
        except (ValueError,UnicodeDecodeError):raise ValueError('README_UNINSPECTABLE') from None
    def repository(self,owner,name):return self.request('/repos/'+slug(owner)+'/'+slug(name),missing=True)
    def create(self,owner,name,private=False,github_source=None):
        if type(private) is not bool:raise ValueError('Repository visibility must be a boolean')
        path='/user/repos' if owner==self.account['login'] else '/orgs/'+slug(owner)+'/repos'
        body={'name':slug(name),'private':private,'auto_init':False}
        if self.provider!='github' and github_source:body['description']='此为镜像站；GitHub 原站：'+github_source
        return self.request(path,body)
    def mirror_notice(self,owner,name,github_source,metadata):
        if self.provider=='github':return 'github-original'
        notice='此为镜像站；GitHub 原站：'+github_source
        if metadata.get('description')==notice:return 'description-and-readme'
        if self.account.get('credential_source')=='plugin-importer-gogs':return 'readme-legacy-api-unavailable'
        try:self.request('/repos/'+slug(owner)+'/'+slug(name),{'description':notice},method='PATCH')
        except ValueError as error:
            if str(error).startswith(('API_HTTP_404:','API_HTTP_405:','API_HTTP_501:')):return 'readme-api-edit-unavailable'
            raise
        current=self.repository(owner,name)
        if not current or current.get('description')!=notice:raise ValueError('MIRROR_NOTICE_NOT_VERIFIED: repository description readback failed')
        return 'description-and-readme'
    def git_url(self,owner,name):return self.origin+'/'+quote(slug(owner))+'/'+quote(slug(name))+'.git'

def _git_stage(args):
    # Some callers prepend fixed, per-invocation Git configuration options.
    while args[:1] == ('-c',) and len(args) >= 3:
        args = args[2:]
    command = args[0] if args else ''
    if command == 'push':
        return 'push-dry-run' if '--dry-run' in args else 'push'
    return command if command in ('ls-remote', 'fetch') else 'local'

def _git_category(stderr):
    # Git/curl messages can contain URLs, authorization data and attacker-
    # controlled remote text. Classify bounded bytes, never return their text.
    message = (stderr or b'')[-65536:].lower()
    patterns = (
        ('DNS', rb'could not resolve host|could not resolve proxy|name or service not known|no such host is known'),
        ('PROXY', rb'proxy authentication required|proxy connect aborted|connect tunnel failed|returned error: 407\b'),
        ('TLS', rb'ssl certificate|certificate verification|ssl connect|schannel|tls connect|tls handshake|certificate problem'),
        ('AUTHENTICATION', rb'authentication failed|could not read username|terminal prompts disabled|returned error: 401\b'),
        ('PERMISSION', rb'permission denied|access denied|returned error: 403\b'),
        ('TIMEOUT', rb'timed out|timeout was reached|operation too slow'),
        ('CONNECTION', rb'failed to connect|could not connect|connection reset|connection was reset|recv failure|send failure|empty reply|connection refused'),
        ('PROTOCOL', rb'http/2|http2|rpc failed|unexpected disconnect|invalid packet|bad line length|early eof'),
        ('REMOTE_REJECTED', rb'non-fast-forward|remote rejected|failed to push some refs'),
        ('HTTP', rb'returned error: [45][0-9]{2}\b'),
    )
    return next((category for category, pattern in patterns if re.search(pattern, message)), 'UNCLASSIFIED')

def git(repo,*args,account=None,remote=None,timeout=60,input_data=None,index=None,anonymous=False):
    executable=shutil.which('git')
    if not executable:raise ValueError('GIT_REQUIRED: install Git for Windows; no browser fallback')
    if anonymous and account:raise ValueError('Anonymous Git cannot carry saved credentials')
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('GIT_','GCM_','GH_','GITHUB_'))}
    env.update(GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT='0',GCM_INTERACTIVE='Never',GIT_ASKPASS=os.devnull,LC_ALL='C')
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
        if anonymous:
            # libcurl can otherwise discover a per-user .netrc even with the
            # Git credential helper disabled. Isolate only this child process.
            env.update(HOME=hooks,USERPROFILE=hooks,NETRC=str(Path(hooks)/'empty-netrc'))
        argv=[executable,'-c','safe.directory='+Path(repo).resolve().as_posix(),'-c','core.hooksPath='+hooks,*args]
        stage = _git_stage(args)
        try:result=subprocess.run(argv,cwd=repo,env=env,capture_output=True,input=input_data,timeout=timeout,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        except subprocess.TimeoutExpired:
            guidance = '; read the target ref before retrying because the push may have succeeded' if stage == 'push' else ''
            raise ValueError(f'GIT_TIMEOUT: stage={stage}; category=TIMEOUT{guidance}') from None
        except OSError:
            raise ValueError(f'GIT_FAILED: stage={stage}; category=PROCESS_START') from None
    if result.returncode:
        category = _git_category(result.stderr) if stage != 'local' else 'UNCLASSIFIED'
        guidance = '; read the target ref before retrying; no force push or browser fallback' if stage == 'push' else ''
        raise ValueError(f'GIT_FAILED: stage={stage}; category={category}; exit_code={result.returncode}{guidance}')
    return result.stdout

class Transport:
    def head(self,repo,account,url,branch):
        output=git(repo,'ls-remote','--heads',url,'refs/heads/'+branch,account=account,remote=url).decode().strip()
        if not output:return None
        sha=output.split()[0]
        if not re.fullmatch('[0-9a-f]{40,64}',sha):raise ValueError('Invalid remote reference response')
        return sha
    def dry_run(self,repo,account,url,branch,commit):
        return git(repo,'push','--dry-run','--porcelain',url,commit+':refs/heads/'+branch,account=account,remote=url,timeout=120)
    def push(self,repo,account,url,branch,commit):
        return git(repo,'push','--porcelain',url,commit+':refs/heads/'+branch,account=account,remote=url,timeout=120)
