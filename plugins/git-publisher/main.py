"""Double-click login manager, deterministic JSON CLI and independent stdio MCP."""
from pathlib import Path
import argparse,json,os,re,shutil,sys,tempfile,uuid
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from publisher import VERSION
from publisher.state import Store,default_home,lock

def tools():
    s={'type':'string'};boolean={'type':'boolean'};platforms={'type':'array','items':s,'minItems':1,'maxItems':20}
    def tool(name,description,properties=None,required=None,read=False):
        return {'name':name,'description':description,'inputSchema':{'type':'object','properties':properties or {},'required':required or [],'additionalProperties':False},'annotations':{'readOnlyHint':read,'destructiveHint':False,'idempotentHint':True,'openWorldHint':not read}}
    base=[
      tool('health','Check this independent MCP, local Git and credential-store availability. Never requires the OpenAI GitHub app or opens a browser.',read=True),
      tool('wait_for_availability','Wait up to 15 seconds for the shared publisher state lock. Waiting never publishes or replays an action; continue waiting if busy, then reconcile the original receipt.',{'wait_ms':{'type':'integer','minimum':1,'maximum':15000}},read=True),
      tool('accounts','List saved account identities and defaults without secrets. probe=true verifies each identity through its own provider API.',{'probe':boolean},read=True),
      tool('login','Reuse an actually verified saved account, or open the native multi-platform login window if needed. add_account=true only for an explicitly requested new identity. For an explicitly requested independent empty window after an abandoned UI, pass recover_interaction_id and a fresh stable request_id. Never replay the original action.',{'request_id':s,'add_account':boolean,'recover_interaction_id':s}),
      tool('switch_account','On explicit account-switch request, select a saved identity. Optional project switches its credentials for this origin, preserving its exact repository owner; adding a new origin requires first-publication approval.',{'account_id':s,'project':s},['account_id']),
      tool('logout','Only on explicit logout request: remove this one saved account, retaining every other platform/account. Does not revoke the server token.',{'account_id':s},['account_id']),
      tool('publication_platforms','Read the confirmed persistent publication platform/account list and saved identities, without secrets.',read=True),
      tool('configure_publication_platforms','On the owner’s one-time or explicit revised platform selection, prepare the exact account list; save only with the provided confirmation_digest after the owner approves it. Ordinary login never expands the list.',{'account_ids':platforms,'confirmation_digest':s},['account_ids']),
      tool('reuse_github_cli_login','Reuse the official local GitHub CLI credential, validate the actual identity and save encrypted. Does not change an existing default identity or publication scope.',{'expected_login':s}),
      tool('enroll_project','On first explicit publication request, register this project and every confirmed publication platform. New repositories default to public; private=true is allowed only on the user\'s explicit private-repository request. Persist an AGENTS.md rule for automatic updates after future verified fixes. Derive GitHub original URL from its target when configured; otherwise use an actual original if known. No remote write.',{'project':s,'name':s,'private':{'type':'boolean','default':False,'description':'Public by default. Set true only when the user explicitly requests a private repository.'},'github_source':s},['project','name']),
      tool('project_status','Read project targets and continuous-publication enrollment.',{'project':s},['project'],True),
      tool('set_project_ci_policy','Persist an explicitly requested project CI policy in the private publisher registry. Default manual_only disables automatic standalone CI in publications. allow_automatic is only for the owner’s explicit project exception. No remote write.',{'project':s,'mode':{'type':'string','enum':['manual_only','allow_automatic']}},['project','mode']),
      tool('scan_project','Build and scan a temporary source-only export; no upload, original database deletion, Git history copy or browser.',{'project':s},['project'],True),
      tool('create_database_example','Read only SQLite table metadata, generate new synthetic rows and a double-click main.py example, validate it in memory, and register its paths. Never reads/copies live application rows or overwrites an existing example.',{'project':s,'database':s,'output':s},['project','database']),
      tool('prepare_publish','Scan/freeze source and verify every confirmed applicable target by default. Use platforms (provider names or exact origins) only for an explicit subset. No remote mutation.',{'project':s,'platforms':platforms},['project']),
      tool('publish_project','Execute the exact sanitized plan. First publication/repository creation needs real user approval of its full preview, expressed by that plan_hash; never invent this approval. Subsequent approved-target code updates do not need confirmation.',{'operation_id':s,'confirmation_digest':s},['operation_id']),
      tool('sync_project','After completing authorized project fixes and checks, update every confirmed publication platform by default. platforms may restrict this call only on explicit user instruction. First publication returns a human-approval preview.',{'project':s,'platforms':platforms},['project']),
      tool('publication_status','Read back existing remote refs without publishing or creating another repository.',{'operation_id':s},['operation_id'],True),
      tool('resume_publication','Read the existing target first, then resume only the same approved commit/repository unique owner-name key. Never creates a differently named retry repository, changes identity, or force-pushes.',{'operation_id':s},['operation_id']),
      tool('check_similar_repositories','Compare complete owned personal GitHub inventories including private visibility, project name/README and candidate READMEs. New repository confirmation must include this report.',{'project':s},['project'],True),
      tool('bind_existing_repository','On explicit reuse choice, bind an existing repository using an empty sanitized branch. Preserves existing branches/history; first-publication preview is still required.',{'project':s,'account_id':s,'owner':s,'name':s,'branch':s},['project','account_id','owner','name']),
      tool('reuse_importer_login','Reuse the original encrypted Gogs importer credential by reference, without asking or copying a password. Fixed owner marketplace only.'),
      tool('publish_marketplace','Publish the reviewed codex-toolbox commit to all confirmed existing marketplace repositories by default; explicit platforms may limit this call. Checks all remote heads, permissions and ancestry before a non-force push and verifies each ref.',{'repository_root':s,'platforms':platforms},['repository_root']),
      tool('bind_marketplace_repository','Prepare or save an explicitly chosen existing marketplace repository/branch for a confirmed platform. Verify the real account, visibility, same-history ancestry and exact preview. Never creates a repository.',{'repository_root':s,'account_id':s,'owner':s,'repository':s,'branch':s,'confirmation_digest':s},['repository_root','account_id','owner','repository']),
      tool('marketplace_feedback','Remote Issue transport for the importer: read/find/create/update/append/reopen/verified close in the fixed Gogs repository. Problem writes finish OPEN, reopening closed reports automatically. Automatic policy; no human confirmation. Requires report identity markers, sanitized content and verification for closure.',{'action':{'type':'string','enum':['find','status','create','update','append','reopen','close']},'record':{'type':'object'}},['action','record']),
      tool('pull_project','On explicit pull request, fetch the exact authenticated source and fast-forward the clean current branch. No stash/reset, merge commits, forced checkout, or source overwrite when dirty.',{'project':s,'account_id':s,'owner':s,'repository':s,'branch':s},['project','account_id','owner','repository'])]
    from publisher.forge import tools as forge_tools
    return base+forge_tools()

def validate(args,definition):
    if not isinstance(args,dict) or set(args)-set(definition['properties']) or set(definition['required'])-set(args):raise ValueError('Unexpected or missing tool arguments')
    for name,value in args.items():
        kind=definition['properties'][name]['type']
        if kind=='string' and (not isinstance(value,str) or not value or len(value)>8192):raise ValueError('Use bounded nonempty strings')
        if kind=='boolean' and type(value) is not bool:raise ValueError('Use boolean values')
        if kind=='integer' and (type(value) is not int or not 1<=value<=10**12):raise ValueError('Use a bounded positive integer')
        if kind=='object' and (not isinstance(value,dict) or len(json.dumps(value))>256*1024):raise ValueError('Use a bounded object')
        if 'enum' in definition['properties'][name] and value not in definition['properties'][name]['enum']:raise ValueError('Unsupported argument value')
        if kind=='array' and (not isinstance(value,list) or not 1<=len(value)<=20 or any(not isinstance(item,str) or not item or len(item)>1024 for item in value)):raise ValueError('Use a bounded nonempty platform list')

def _dispatch(home,name,args):
    from publisher.engine import Engine
    definitions={t['name']:t['inputSchema'] for t in tools()}
    if name not in definitions:raise ValueError('Unknown tool')
    validate(args,definitions[name]);store=Store(home)
    if name=='wait_for_availability':
        from publisher.state import wait_available
        return wait_available(home,**args)
    if name=='health':return {'plugin':'git-publisher','version':VERSION,'git_available':bool(shutil.which('git')),'credential_encryption':'Windows current-user DPAPI','accounts':len(store.accounts()['accounts']),'openai_github_required':False,'browser_publication_fallback':False,'source_only':True,'automatic_sync':'enrolled-projects-after-verified-fixes'}
    if name=='accounts':
        result=store.list_accounts()
        if args.get('probe'):
            from publisher.remote import Client
            for account in result['accounts']:
                try:account['connection']='verified' if Client(store.account(account['id'])).identity()==account['login'] else 'identity_mismatch'
                except ValueError as error:
                    code=str(error).split(':',1)[0]
                    account['connection']=code if code in {'AUTH_EXPIRED','PERMISSION_DENIED','API_UNAVAILABLE','API_TOKEN_REQUIRED','LEGACY_LOGIN_MISSING','DPAPI_UNAVAILABLE','REDIRECT_REFUSED'} else 'connection_unavailable'
        return result
    if name=='login':
        from publisher.ui import open_login
        return open_login(home,request_id=args.get('request_id'),add_account=args.get('add_account',False),
                          recover_interaction_id=args.get('recover_interaction_id'))
    if name=='logout':
        with lock(home):
            value=store.accounts();account=value['accounts'].pop(args['account_id'],None)
            if account and value['active'].get(account['origin'])==account['id']:value['active'].pop(account['origin'])
            value['epoch']=uuid.uuid4().hex;store.save_accounts(value)
            return {'logged_out':bool(account),'other_accounts_preserved':True}
    engine=Engine(home)
    if name=='publication_platforms':
        from publisher.policy import status
        return status(store)
    if name=='configure_publication_platforms':
        from publisher.policy import configure
        return configure(home,**args)
    if name=='reuse_github_cli_login':
        from publisher.ui import reuse_github_cli_login
        return reuse_github_cli_login(home,**args)
    if name=='reuse_importer_login':
        from publisher.legacy import reuse
        return reuse(home)
    if name in ('publish_marketplace','bind_marketplace_repository','marketplace_feedback','pull_project'):
        from publisher.marketplace import dispatch as market_dispatch
        return market_dispatch(home,name,args)
    if name=='scan_project':
        from publisher.sanitize import build
        from publisher.ci_policy import policy as ci_policy
        with tempfile.TemporaryDirectory(prefix='publisher-inspect-') as temporary:
            project=args['project'];registered=engine.registry()['projects'].get(engine.ident(project),{})
            result=build(engine.root(project),Path(temporary)/'export',engine.known_secrets(),ci_policy=ci_policy(registered));result.pop('manifest',None);return result
    if name=='create_database_example':
        from publisher.examples import create
        with lock(home):return create(engine.root(args['project']),args['database'],args.get('output'),engine.known_secrets())
    methods={'switch_account':engine.switch,'enroll_project':engine.enroll,'project_status':engine.project_status,'set_project_ci_policy':engine.set_ci_policy,'prepare_publish':engine.prepare,'publish_project':engine.execute,'sync_project':engine.sync,'publication_status':engine.status,'resume_publication':engine.resume,'check_similar_repositories':engine.duplicate_check,'bind_existing_repository':engine.bind_repository}
    if name in methods:return methods[name](**args)
    from publisher.forge import Forge
    return Forge(home).dispatch(name,args)


AUTH_OPERATIONS = frozenset({
    'enroll_project','prepare_publish','publish_project','sync_project','resume_publication',
    'check_similar_repositories','bind_existing_repository','publish_marketplace',
    'bind_marketplace_repository','pull_project','list_repositories','search_github',
    'repository_read','list_issues','read_issue','pull_requests','prepare_forge_action',
    'execute_forge_action','configure_publication_platforms','marketplace_feedback','reuse_importer_login',
})
MUTATING_OPERATIONS = frozenset({'publish_project','sync_project','resume_publication',
                                 'publish_marketplace','pull_project','execute_forge_action','marketplace_feedback'})
AUTH_CODES = frozenset({'AUTH_EXPIRED','ACCOUNT_UNAVAILABLE','API_TOKEN_REQUIRED'})


class AuthenticationPending(ValueError):
    def __init__(self, result):
        super().__init__(result['error'])
        self.result = result


def authentication_targets(home, name, args):
    """Return only original account references, never select a replacement."""
    if name in {'marketplace_feedback','reuse_importer_login'} or (name in {'list_issues','read_issue'} and not args.get('account_id')):
        from publisher.legacy import ORIGIN, USERNAME
        target={'provider':'gogs','origin':ORIGIN}
        if name in {'marketplace_feedback','reuse_importer_login'} or (args.get('owner')==USERNAME and args.get('repository')=='codex-toolbox'):
            target['login']=USERNAME
        return [target]
    store=Store(home)
    try:
        saved=store.accounts()['accounts']
        configured=store.load('publication-platforms',{}) or {}
        choices=configured.get('platforms',[])
        identities=[]
        if args.get('account_id'):
            identities.append(args['account_id'])
        if args.get('account_ids'):
            identities.extend(args['account_ids'])
        if isinstance(args.get('operation_id'),str) and re.fullmatch('[a-f0-9]{64}',args['operation_id']):
            if name=='execute_forge_action':
                record=store.secure_load(args['operation_id']) or {}
                identities.append(record.get('account_id'))
            elif name in {'publish_project','resume_publication'}:
                record=store.load('plans/'+args['operation_id'],{}) or {}
                identities.extend(target['account_id'] for target in record.get('targets',[]))
        if not identities and name in {'enroll_project','prepare_publish','sync_project','check_similar_repositories','publish_marketplace'}:
            platforms=args.get('platforms')
            identities.extend(choice['id'] for choice in choices if platforms is None or
                              choice['provider'] in platforms or choice['origin'] in platforms)
        result=[]
        for ident in dict.fromkeys(identities):
            if not isinstance(ident,str):continue
            account=saved.get(ident) or next((choice for choice in choices if choice['id']==ident),None)
            if account:
                result.append({'account_id':ident,**{key:account[key] for key in ('provider','origin','login') if key in account}})
        return result
    except (ValueError,OSError,KeyError,TypeError):
        return []


def authentication_fallback(home, name, args, code, *, prior_result=None, legacy=False):
    try:
        if legacy:
            from publisher.importer_login import open_importer_login
            login=open_importer_login(home,request_id=args.get('request_id'))
        else:
            from publisher.ui import open_login
            login=open_login(home,require_input=True)
    except Exception:login={'state':'failed','window_opened':False,'window_requested':False,'error_code':'WINDOW_UNAVAILABLE'}
    return {'state':'authentication_required','error':code,'login':login,
            'required_accounts':authentication_targets(home,name,args),'operation_replayed':False,
            'operation_state':'inspect_existing_receipt' if name in MUTATING_OPERATIONS or prior_result else 'not_executed'}


def dispatch(home,name,args):
    try:
        result=_dispatch(home,name,args)
    except ValueError as error:
        code=str(error).split(':',1)[0]
        if name not in AUTH_OPERATIONS:
            raise
        # Shared marketplace passwords belong to the importer login flow.
        if code=='LEGACY_LOGIN_MISSING' or str(error).startswith('AUTH_EXPIRED: run the existing importer setup'):
            raise AuthenticationPending(authentication_fallback(home,name,args,code,legacy=True)) from None
        if code=='PUBLICATION_PLATFORMS_REQUIRED' and not Store(home).accounts()['accounts']:
            raise AuthenticationPending(authentication_fallback(home,name,args,code)) from None
        if code in AUTH_CODES:
            raise AuthenticationPending(authentication_fallback(home,name,args,code)) from None
        raise
    # A partially completed publication may explicitly record a 401. Keep
    # its original result and frozen targets; a login never replays it.
    if name in {'publish_project','sync_project','resume_publication'} and isinstance(result,dict) and result.get('state') in {'partial','unknown'}:
        targets=result.get('preview',{}).get('targets',[])
        try:saved=Store(home).accounts()['accounts']
        except (ValueError,OSError):saved={}
        expired=[target['account_id'] for index,target in enumerate(targets)
                 if result.get('results',{}).get(str(index),{}).get('error_code')=='AUTH_EXPIRED' and target['account_id'] in saved]
        if expired:
            legacy=saved[expired[0]].get('credential_source')=='plugin-importer-gogs'
            selected=[ident for ident in expired if (saved[ident].get('credential_source')=='plugin-importer-gogs')==legacy]
            result={**result,'authentication':authentication_fallback(home,name,{'account_ids':selected},'AUTH_EXPIRED',prior_result=result,legacy=legacy)}
    return result


def serve(home):
    initialized=False
    while True:
        raw=sys.stdin.buffer.readline(1024*1024+1)
        if not raw:return
        ident=None
        try:
            if len(raw)>1024*1024:raise ValueError('Request too large')
            request=json.loads(raw)
            if not isinstance(request,dict) or request.get('jsonrpc')!='2.0':raise ValueError('Invalid JSON-RPC')
            ident=request.get('id');method=request.get('method')
            if ident is None:continue
            if method=='initialize':
                requested=request.get('params',{}).get('protocolVersion');supported={'2024-11-05','2025-03-26','2025-06-18','2025-11-25'}
                value={'protocolVersion':requested if requested in supported else '2025-11-25','capabilities':{'tools':{}},'serverInfo':{'name':'git-publisher','version':VERSION}};initialized=True
            elif not initialized:
                print(json.dumps({'jsonrpc':'2.0','id':ident,'error':{'code':-32002,'message':'Initialize first'}}),flush=True);continue
            elif method=='ping':value={}
            elif method=='tools/list':value={'tools':tools()}
            elif method=='tools/call':
                params=request.get('params',{})
                try:value={'content':[{'type':'text','text':json.dumps(dispatch(home,params.get('name'),params.get('arguments',{})),ensure_ascii=False)}]}
                except AuthenticationPending as error:value={'isError':True,'content':[{'type':'text','text':json.dumps(error.result,ensure_ascii=False)}]}
                except ValueError as error:value={'isError':True,'content':[{'type':'text','text':str(error)}]}
                except Exception:value={'isError':True,'content':[{'type':'text','text':'Publisher operation failed. Inspect its existing receipt; do not switch to browser upload or repeat repository creation.'}]}
            else:
                print(json.dumps({'jsonrpc':'2.0','id':ident,'error':{'code':-32601,'message':'Unknown method'}}),flush=True);continue
            print(json.dumps({'jsonrpc':'2.0','id':ident,'result':value},ensure_ascii=False),flush=True)
        except Exception:print(json.dumps({'jsonrpc':'2.0','id':ident,'error':{'code':-32700,'message':'Invalid or oversized request'}}),flush=True)

def main():
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description='Independent GitHub/Gogs/Gitea publisher')
    parser.add_argument('--home',type=Path,default=default_home());parser.add_argument('--stdio',action='store_true');parser.add_argument('--request',type=Path);parser.add_argument('--request-stdin',action='store_true');parser.add_argument('command',nargs='?',choices=['setup','health'])
    args=parser.parse_args()
    if args.stdio:return serve(args.home)
    if args.request or args.request_stdin:
        data=sys.stdin.buffer.read(1024*1024+1) if args.request_stdin else args.request.read_bytes()
        if len(data)>1024*1024:raise ValueError('Request too large')
        request=json.loads(data);print(json.dumps(dispatch(args.home,request['name'],request.get('arguments',{})),ensure_ascii=False));return
    if args.command=='health':print(json.dumps(dispatch(args.home,'health',{}),ensure_ascii=False));return
    if args.command=='setup' or (len(sys.argv)==1 and sys.stdin and sys.stdin.isatty()):
        from publisher.ui import gui
        from tkinter import Tk
        return gui(args.home,root_factory=Tk)
    print(json.dumps(dispatch(args.home,'login',{}),ensure_ascii=False))

if __name__=='__main__':
    try:main()
    except Exception as error:
        value=error.result if isinstance(error,AuthenticationPending) else {'error':str(error) if isinstance(error,ValueError) else 'Publisher startup failed; check Python/Git, token permission and Windows identity.'}
        print(json.dumps({'ok':False,**value},ensure_ascii=False))
        if len(sys.argv)==1 and sys.stdin and sys.stdin.isatty():
            try:input('Press Enter to close...')
            except EOFError:pass
        raise SystemExit(1)
