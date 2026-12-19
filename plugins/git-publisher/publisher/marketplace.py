"""Reviewed existing-market publication and automatic diagnostic Issue transport."""
from pathlib import Path
import json,re
from .legacy import ORIGIN,SOURCE,USERNAME,password,verify
from .remote import git,slug,Client,Transport
from .policy import scope
from .sanitize import findings
from .state import Store,digest,lock,default_home
from .ci_policy import audit_commit

def market_account():
    account={'provider':'gogs','origin':ORIGIN,'login':USERNAME,'credential_source':'plugin-importer-gogs','token':password()}
    verify(account);return account

GITHUB_SOURCE='https://github.com/zhang-yj-tj/codex-toolbox.git'
MARKET_TARGETS={
    ORIGIN:{'owner':USERNAME,'name':'codex-toolbox','branch':'main'},
    'https://github.com':{'owner':'zhang-yj-tj','name':'codex-toolbox','branch':'main'},
}

def checkout(repository_root):
    repo=Path(repository_root).resolve()
    read=lambda *args:git(repo,*args).decode().strip()
    if Path(read('rev-parse','--show-toplevel')).resolve()!=repo:raise ValueError('Pass the actual marketplace checkout root')
    catalog=json.loads((repo/'catalog/catalog.json').read_text(encoding='utf-8'))
    if catalog.get('marketplace_source')!=SOURCE or catalog.get('marketplace')!='codex-toolbox':raise ValueError('Fixed Gogs marketplace installation source required')
    if any(read('remote','get-url',*suffix,'origin')!=SOURCE for suffix in ((),('--push',))):raise ValueError('Origin fetch/push must match the fixed Gogs URL')
    if read('status','--porcelain') or read('branch','--show-current')!='main':raise ValueError('Commit reviewed main changes before marketplace publication')
    return repo,read('rev-parse','HEAD')

def inspect_target(repo,commit,account,target,client_factory,transport):
    client=client_factory(account)
    if client.identity()!=account['login']:raise ValueError('ACCOUNT_IDENTITY_CHANGED')
    metadata=client.repository(target['owner'],target['name'])
    if not metadata:raise ValueError('MARKETPLACE_REPOSITORY_REQUIRED: select an existing repository; creating a new one requires the first-publication preview')
    if metadata.get('private') or metadata.get('archived'):raise ValueError('MARKETPLACE_REPOSITORY_NOT_WRITABLE: public, non-archived repository required')
    # The legacy Gogs password authenticates Git but its public API metadata
    # can describe anonymous permissions; verify the Git receive-pack instead.
    if account.get('credential_source')!='plugin-importer-gogs' and metadata.get('permissions',{}).get('push') is False:raise ValueError('MARKETPLACE_REPOSITORY_NOT_WRITABLE')
    url=client.git_url(target['owner'],target['name'])
    head=transport.head(repo,account,url,target['branch'])
    if not head:raise ValueError('MARKETPLACE_BRANCH_REQUIRED: existing branch required')
    try:git(repo,'merge-base','--is-ancestor',head,commit)
    except ValueError:raise ValueError('MARKETPLACE_HISTORY_DIVERGED: select a reviewed same-history target; no force push') from None
    if head!=commit:transport.dry_run(repo,account,url,target['branch'],commit)
    return {**target,'origin':account['origin'],'account_id':account['id'],'url':url,'remote_head':head}

def bind(repository_root,account_id,owner,repository,branch='main',confirmation_digest=None,home=None,client_factory=Client,transport=None):
    from .forge import ref
    slug(owner);slug(repository);ref(branch)
    store=Store(home or default_home());transport=transport or Transport()
    with lock(store.home):
        choices=scope(store)
        if not any(choice['id']==account_id for choice in choices):raise ValueError('PLATFORM_NOT_CONFIGURED')
        account=store.account(account_id);repo,commit=checkout(repository_root)
        if account['origin'] in MARKET_TARGETS and MARKET_TARGETS[account['origin']]!={'owner':owner,'name':repository,'branch':branch}:
            raise ValueError('MARKETPLACE_TARGET_FIXED: retain the existing marketplace repositories')
        target={'owner':owner,'name':repository,'branch':branch}
        pending=store.load('marketplace-publication')
        if pending and pending['state'] in ('running','partial','unknown') and any(t['origin']==account['origin'] and any(t[k]!=target[k] for k in ('owner','name','branch')) for t in pending['targets']):
            raise ValueError('PENDING_SCOPE_CONFLICT: resolve the existing market publication before changing its target')
        verified=inspect_target(repo,commit,account,target,client_factory,transport)
        preview={'account_id':account_id,'login':account['login'],'origin':account['origin'],'owner':owner,'name':repository,'branch':branch,'url':verified['url'],'private':False}
        signature=digest(preview)
        if confirmation_digest is None:return {'bound':False,'requires_confirmation':True,'preview':preview,'confirmation_digest':signature}
        if confirmation_digest!=signature:raise ValueError('MARKETPLACE_TARGET_CHANGED: refresh the exact target preview')
        targets=store.load('marketplace-targets',{});targets[account['origin']]={**target,'account_id':account_id};store.save('marketplace-targets',targets)
        return {'bound':True,'preview':preview}

def publish(repository_root,home=None,platforms=None,client_factory=Client,transport=None):
    repo,requested_commit=checkout(repository_root);store=Store(home or default_home());transport=transport or Transport()
    with lock(store.home):
        choices=scope(store,platforms);configured=store.load('marketplace-targets',{})
        pending=store.load('marketplace-publication')
        commit=requested_commit
        frozen=None
        if pending and pending['state'] in ('running','partial','unknown'):
            frozen=pending['targets']
            selected_ids={(choice['origin'],choice['id']) for choice in choices}
            if str(repo)!=pending['repository_root'] or selected_ids!={(target['origin'],target['account_id']) for target in frozen}:
                return {**pending,'published':False,'state':'pending_scope_conflict','requested_commit':requested_commit}
            commit=pending['commit']
            try:git(repo,'merge-base','--is-ancestor',commit,requested_commit)
            except ValueError:raise ValueError('MARKETPLACE_PENDING_HISTORY_CONFLICT: preserve the frozen publication commit') from None
        selected=[];results={}
        for choice in choices:
            account=store.account(choice['id']);origin=choice['origin']
            target=configured.get(origin) or MARKET_TARGETS.get(origin)
            if not target:raise ValueError('MARKETPLACE_TARGET_REQUIRED: bind the existing marketplace repository for '+origin)
            if target.get('account_id',account['id'])!=account['id']:raise ValueError('MARKETPLACE_ACCOUNT_CHANGED: bind the confirmed identity to the exact existing repository')
            if origin in MARKET_TARGETS and account['login']!=MARKET_TARGETS[origin]['owner']:
                raise ValueError('MARKETPLACE_ACCOUNT_CHANGED: existing marketplace identity does not match')
            verified=inspect_target(repo,commit,account,target,client_factory,transport)
            if frozen:
                old=next(t for t in frozen if t['origin']==origin)
                if any(old[key]!=verified[key] for key in ('origin','account_id','url','branch')):
                    return {**pending,'published':False,'state':'pending_scope_conflict','requested_commit':requested_commit}
                if verified['remote_head'] not in (old['remote_head'],commit):
                    raise ValueError('MARKETPLACE_PENDING_HISTORY_CONFLICT: external remote change; inspect the frozen publication')
            selected.append((account,verified))
        from .market_review import audit
        audit(repo,commit,[target['remote_head'] for account,target in selected],store.secrets())
        ci_report=audit_commit(repo,commit)
        changed=False
        receipt={'published':False,'state':'running','commit':commit,'repository_root':str(repo),'source':SOURCE,'scope':'explicit' if platforms is not None else 'all-configured','selected_platforms':[choice['origin'] for choice in choices],'targets':frozen or [target for account,target in selected],'results':results,'transport':'git-publisher','ci_policy':ci_report}
        store.save('marketplace-publication',receipt)
        for account,target in selected:
            origin=target['origin'];before=target['remote_head'];url=target['url'];branch=target['branch']
            result={'url':url,'branch':branch,'account_id':account['id'],'before':before,'commit':commit,'state':'unknown'}
            results[origin]=result
            store.save('marketplace-publication',receipt)
            try:
                # Re-read before pushing. A retry after a successful but lost
                # response reads the same exact captured commit without writing.
                current=transport.head(repo,account,url,branch)
                if current!=commit:
                    if current!=before:raise ValueError('REMOTE_DIVERGED')
                    changed=True
                    transport.push(repo,account,url,branch,commit)
            except (ValueError,OSError):result['transport_error']=True
            try:
                result['remote_head']=transport.head(repo,account,url,branch)
                if result['remote_head']==commit:result['state']='published'
            except (ValueError,OSError):pass
            store.save('marketplace-publication',receipt)
        completed=sum(result['state']=='published' for result in results.values())
        published=completed==len(results)
        receipt.update(published=published,state='published' if published else 'partial' if completed else 'unknown',changed=changed)
        store.save('marketplace-publication',receipt)
        return {**receipt,'requested_commit':requested_commit,'pending_new_commit':commit!=requested_commit}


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
    if name=='publish_marketplace':return publish(**args,home=home)
    if name=='bind_marketplace_repository':return bind(**args,home=home)
    if name=='marketplace_feedback':return feedback(**args,home=home)
    if name=='pull_project':return pull(home,**args)
    raise ValueError('Unknown marketplace tool')
