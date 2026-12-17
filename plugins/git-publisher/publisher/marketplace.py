"""Reviewed existing-market publication and automatic diagnostic Issue transport."""
from pathlib import Path
import json,re
from .legacy import ORIGIN,SOURCE,USERNAME,password,verify
from .remote import git,slug
from .sanitize import findings
from .state import Store,digest,lock,default_home

def market_account():
    account={'provider':'gogs','origin':ORIGIN,'login':USERNAME,'credential_source':'plugin-importer-gogs','token':password()}
    verify(account);return account

def publish(repository_root):
    repo=Path(repository_root).resolve()
    read=lambda *args:git(repo,*args).decode().strip()
    if Path(read('rev-parse','--show-toplevel')).resolve()!=repo:raise ValueError('Pass the actual marketplace checkout root')
    catalog=json.loads((repo/'catalog/catalog.json').read_text(encoding='utf-8'))
    if catalog.get('marketplace_source')!=SOURCE or catalog.get('marketplace')!='codex-toolbox':raise ValueError('Fixed Gogs marketplace required; no GitHub mirror')
    if any(read('remote','get-url',*suffix,'origin')!=SOURCE for suffix in ((),('--push',))):raise ValueError('Origin fetch/push must match the fixed Gogs URL')
    if read('status','--porcelain') or read('branch','--show-current')!='main':raise ValueError('Commit reviewed main changes before marketplace publication')
    head=read('rev-parse','HEAD')
    def remote_head():
        values=read('ls-remote',SOURCE,'refs/heads/main').split()
        if len(values)!=2:raise ValueError('Existing Gogs main required')
        return values[0]
    if remote_head()==head:return {'published':True,'changed':False,'commit':head,'source':SOURCE,'transport':'git-publisher'}
    account=market_account();failed=False
    try:git(repo,'push',SOURCE,'HEAD:refs/heads/main',account=account,remote=SOURCE,timeout=120)
    except ValueError:failed=True
    if remote_head()!=head:raise ValueError('Publication not verified; read the existing ref before retrying')
    return {'published':True,'changed':True,'commit':head,'source':SOURCE,'transport':'git-publisher','reconciled_after_transport_error':failed}

def feedback(action,record,home=None):
    from .native_gogs import Gogs
    if not isinstance(record,dict) or not re.fullmatch('[a-f0-9]{32}',record.get('id','')):raise ValueError('A fixed-market report id is required')
    account=market_account();remote=Gogs(account['token'])
    if action=='find':return remote.find(record['id'])
    if action=='status':return remote.status(int(record['issue']['number']),record['id'])
    if not record.get('body','').startswith('PLUGIN-FEEDBACK-ID: '+record['id']+'\n'):raise ValueError('Report identity marker required')
    text='\n'.join(str(record.get(key,'')) for key in ('title','body','close_body','update_body'))
    if findings(text,'marketplace-report',[account['token']]):raise ValueError('SENSITIVE_REPORT: sanitize report text before automatic transmission')
    if action=='close':
        from .forge import verified
        if not verified(record.get('verification')):raise ValueError('FIX_NOT_VERIFIED: retain the Issue and supplement progress until the original failure is actually retested')
    if action not in ('create','update','append','reopen','close'):raise ValueError('Unknown marketplace feedback action')
    # The MCP endpoint must remain safe even without the importer's outer
    # receipt: serialize callers and never replay a POST with a lost response.
    store=Store(Path(home or default_home())/'marketplace-feedback')
    identity={'report':record['id'],'action':action}
    fields=('title','body') if action in ('create','update') else ('update_body','update_digest') if action=='append' else ('id','issue') if action=='reopen' else ('title','body','close_body','close_digest','verification')
    content=digest({key:record.get(key) for key in fields})
    if action!='create':identity['content']=content
    operation=digest(identity)
    def reconcile():
        current=remote.find(record['id']) if action=='create' else remote.status(record['issue']['number'],record['id'])
        if not current:return None
        if action=='reopen':return current
        if action=='create':return current
        if action=='update':return current if current.get('body')==record['body'] and current.get('title')==record['title'] else None
        marker=('PLUGIN-FEEDBACK-UPDATE: '+record['update_digest']) if action=='append' else ('PLUGIN-FEEDBACK-CLOSE: '+record['close_digest'])
        return current if any(marker in value for value in current.get('comments',[])) and (action!='close' or current['state']=='closed') else None
    with lock(store.home):
        previous=store.secure_load(operation)
        if previous and previous['content']!=content:raise ValueError('MARKETPLACE_REQUEST_CONFLICT: reconcile or edit the original report instead of creating another')
        def complete(current):
            if action in ('create','update','append','reopen') and current.get('state')!='open':
                if current.get('state')!='closed':raise ValueError('MARKETPLACE_ISSUE_STATE_UNKNOWN')
                latest=store.secure_load(operation)
                if latest and latest.get('state') in ('reopening','open_unknown'):
                    raise ValueError('MARKETPLACE_ACTION_UNKNOWN: reopening not verified; no uncertain state POST was replayed')
                store.secure_save(operation,{'content':content,'state':'reopening'})
                try:remote.reopen({**record,'issue':{'number':current['number']}})
                except (ValueError,OSError):pass
                try:current=reconcile()
                except (ValueError,OSError):current=None
                if not current or current.get('state')!='open':
                    store.secure_save(operation,{'content':content,'state':'open_unknown'})
                    raise ValueError('MARKETPLACE_ACTION_UNKNOWN: content may exist but Issue reopening is not verified')
            store.secure_save(operation,{'content':content,'state':'completed'});return current
        current=reconcile()
        if current:
            return complete(current)
        if previous:raise ValueError('MARKETPLACE_ACTION_UNKNOWN: reconcile this existing action; an uncertain POST was not replayed')
        store.secure_save(operation,{'content':content,'state':'executing'})
        try:getattr(remote,action)(record)
        except (ValueError,OSError):pass
        current=reconcile()
        if not current:raise ValueError('MARKETPLACE_ACTION_UNKNOWN: reconcile this existing action before any new write')
        return complete(current)

def pull(home,project,account_id,owner,repository,branch='main'):
    from .remote import Client
    from .forge import ref
    account=Store(home).account(account_id);client=Client(account);url=client.git_url(slug(owner),slug(repository));root=Path(project).resolve();ref(branch)
    if Path(git(root,'rev-parse','--show-toplevel').decode().strip()).resolve()!=root:raise ValueError('Select the actual checkout root')
    if git(root,'status','--porcelain').strip():raise ValueError('WORKTREE_DIRTY: no stash, reset or checkout was performed')
    if git(root,'branch','--show-current').decode().strip()!=branch:raise ValueError('BRANCH_MISMATCH: explicitly select the intended local branch first')
    # Checkout filters can run external programs; do not invoke them implicitly.
    config=git(root,'config','--local','--list').decode(errors='replace')
    if re.search(r'(?im)^filter\..*\.(?:process|smudge|clean)=.+',config):raise ValueError('FILTERED_CHECKOUT_UNSUPPORTED: inspect external filters before pulling')
    before=git(root,'rev-parse','HEAD').decode().strip()
    git(root,'-c','fetch.recurseSubmodules=false','fetch','--no-tags',url,'refs/heads/'+branch,account=account,remote=url)
    target=git(root,'rev-parse','FETCH_HEAD').decode().strip()
    git(root,'-c','merge.autostash=false','merge','--ff-only','FETCH_HEAD')
    after=git(root,'rev-parse','HEAD').decode().strip()
    if after!=target:raise ValueError('Pull readback failed; preserve the checkout and inspect it')
    return {'updated':before!=after,'before':before,'commit':after,'source':url,'branch':branch,'fast_forward_only':True}

def dispatch(home,name,args):
    if name=='publish_marketplace':return publish(**args)
    if name=='marketplace_feedback':return feedback(**args,home=home)
    if name=='pull_project':return pull(home,**args)
    raise ValueError('Unknown marketplace tool')
