"""Repository/search/Issue/PR workflows with encrypted, replay-safe action journals."""
import json,re,time
from urllib.parse import quote
from .state import Store,digest,lock
from .remote import Client,slug
from .sanitize import findings
from .ci_policy import MANUAL_ONLY,managed_policy,pr_snapshot,github_workflows,inspect_workflows,require_compliant

FIELDS={
 'issue_create':({'title','body','labels','assignees'}, {'title','body'}),
 'issue_update':({'number','title','body','labels','assignees'}, {'number'}),
 'issue_comment':({'number','body'}, {'number','body'}),
 'issue_close':({'number','body','verification'}, {'number','body','verification'}),
 'issue_reopen':({'number','body'}, {'number'}),
 'pr_create':({'title','body','head','base','draft'}, {'title','body','head','base'}),
 'pr_update':({'number','title','body','base'}, {'number'}),
 'pr_comment':({'number','body'}, {'number','body'}),
 'pr_review':({'number','body','event','commit_id'}, {'number','body','event','commit_id'}),
 'pr_merge':({'number','sha','merge_method'}, {'number','sha'}),
 'pr_close':({'number'}, {'number'}),'pr_reopen':({'number'}, {'number'}),
 'branch_create':({'branch','sha'}, {'branch','sha'}),
 'release_create':({'tag_name','name','body','target_commitish','draft','prerelease'}, {'tag_name','name','body'}),
 'release_update':({'number','name','body','draft','prerelease'}, {'number'}),
 'run_rerun':({'number'}, {'number'}),'run_cancel':({'number'}, {'number'})}

def repo_path(owner,repository):return '/repos/'+slug(owner)+'/'+slug(repository)
def ref(value):
    if not isinstance(value,str) or len(value)>200 or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./:@-]*',value) or '..' in value or value.endswith(('/','.','.lock')):raise ValueError('Invalid bounded Git ref')
    return quote(value,safe='')

def verified(value):
    return isinstance(value,dict) and value.get('passed') is True and all(isinstance(value.get(k),str) and value[k].strip() for k in ('original_reproduction','after_fix','method'))

def field_matches(current,key,value):
    actual=current.get(key)
    if key in ('labels','assignees') and isinstance(actual,list):actual=[item.get('name' if key=='labels' else 'login') if isinstance(item,dict) else item for item in actual]
    return actual==value

def tools():
    s={'type':'string'};number={'type':'integer','minimum':1};obj={'type':'object'};common={'account_id':s,'owner':s,'repository':s}
    def t(name,description,props,required,read=True):return {'name':name,'description':description,'inputSchema':{'type':'object','properties':props,'required':required,'additionalProperties':False},'annotations':{'readOnlyHint':read,'idempotentHint':True,'destructiveHint':name=='execute_forge_action','openWorldHint':True}}
    return [
     t('list_repositories','Omit account_id for the configured public Gogs profile. Shared Gogs also returns public-only results, never a private inventory. Token accounts support authenticated inventory.',{'account_id':s,'owner':s},[]),
     t('search_github','Search GitHub repositories, code, issues/PRs, users or commits. Returns incomplete/truncated indicators; never treats a search page as a complete personal inventory.',{'account_id':s,'kind':{'type':'string','enum':['repositories','code','issues','users','commits']},'query':s,'page':number},['account_id','kind','query']),
     t('repository_read','Omit account_id for public repositories on the configured Gogs server. Read metadata, README, files/directories, branches, commits (up to 100 public Git summaries), tree, releases, or GitHub Actions.',{**common,'view':{'type':'string','enum':['metadata','readme','contents','branches','commits','tree','releases','actions']},'path':s,'ref':s},['owner','repository','view']),
     t('list_issues','List authenticated live repository issues. Omit account_id only for the fixed marketplace Issue login.',{**common,'state':{'type':'string','enum':['open','closed','all']}},['owner','repository']),
     t('read_issue','Read an authenticated remote Issue and comments. Omit account_id only for the fixed marketplace Issue login.',{**common,'number':number},['owner','repository','number']),
     t('pull_requests','Read PR list, detail, changed files, reviews, or checks. GitHub supported; unsupported providers fail explicitly.',{**common,'view':{'type':'string','enum':['list','detail','files','reviews','checks']},'number':number,'state':{'type':'string','enum':['open','closed','all']}},[*common,'view']),
     t('prepare_forge_action','Prepare a target-bound Issue/PR/branch/release/CI action. Missing account_id requests secure login only. Select the verified account before preparing. Owner authorizes automatic Issue reporting, editing, additions and verified closure. Other writes require an explicit task. Never create repositories through this tool.',{**common,'kind':{'type':'string','enum':list(FIELDS)},'payload':obj,'request_id':s,'requested_scope':s},['owner','repository','kind','payload','request_id','requested_scope'],False),
     t('execute_forge_action','Execute this exact prepared action once. No repeated human confirmation for authorized operations. Issue close requires actual reproduction and passed post-fix verification. Do not manufacture verification.',{'operation_id':s},['operation_id'],False),
     t('forge_action_status','Reconcile existing actions by their unique marker or exact target state. Never automatically replays an uncertain POST.',{'operation_id':s},['operation_id'])]

class Forge:
    def __init__(self,home,client_factory=Client):self.store=Store(home);self.home=self.store.home;self.client_factory=client_factory
    def client(self,account_id,*,resolve_shared=True):
        return self.client_factory(self.store.account(account_id,resolve_shared=resolve_shared))
    def merge_policy(self,client,owner,repository,payload,pr):
        mode=managed_policy(self.store,client.origin,owner,repository)
        if mode and (pr.get('state')!='open' or pr.get('mergeable') is not True or pr.get('head',{}).get('sha')!=payload['sha'] or pr.get('draft') is True or pr.get('mergeable_state')!='clean'):
            raise ValueError('CI_POLICY_PR_UNVERIFIED: PR protection or merge readiness is unresolved')
        if mode!=MANUAL_ONLY:return {'mode':mode} if mode else None
        path=repo_path(owner,repository)
        snapshot=pr_snapshot(pr,payload['sha'])
        report=require_compliant(inspect_workflows(github_workflows(client,path,snapshot)))
        # The test merge tree is immutable, but the base and head refs are not.
        # Re-read the actual PR and base branch just before sending the merge.
        current=client.request(path+'/pulls/'+str(payload['number']))
        branch=client.request(path+'/git/ref/heads/'+ref(snapshot['branch']))
        if pr_snapshot(current,payload['sha'])!=snapshot or not isinstance(branch,dict) or branch.get('object',{}).get('sha')!=snapshot['base']:
            raise ValueError('CI_POLICY_PR_UNVERIFIED: PR or base changed during workflow inspection')
        return {**report,'merge_snapshot':snapshot}
    def dispatch(self,name,args):
        args=dict(args)
        if name=='prepare_forge_action':
            if not args.get('account_id'):
                raise ValueError('ACCOUNT_UNAVAILABLE: select a verified account before preparing a write')
            return self.prepare(**args)
        if name=='execute_forge_action':return self.execute(**args)
        if name=='forge_action_status':return self.status(**args)
        ident=args.pop('account_id',None)
        if name in ('list_repositories','repository_read') and not ident:
            from .legacy import ORIGIN,USERNAME
            client=Client({'provider':'gogs','origin':ORIGIN,'login':USERNAME,'credential_source':'plugin-importer-gogs'})
        elif name in ('list_issues','read_issue') and not ident:
            from .marketplace import market_account
            from .native_gogs import REPO
            if repo_path(args['owner'],args['repository'])!='/repos'+REPO:
                raise ValueError('API_TOKEN_REQUIRED: select a token account for the requested repository')
            client=self.client_factory(market_account())
        else:
            client=self.client(ident,resolve_shared=name not in ('list_repositories','repository_read'))
        if name=='list_repositories':
            if client.provider=='gogs' and client.account.get('credential_source')=='plugin-importer-gogs':
                from .public_gogs import list_public,ORIGIN,USERNAME
                if client.origin!=ORIGIN or client.account['login']!=USERNAME:
                    raise ValueError('PUBLIC_PROFILE_IDENTITY_UNVERIFIED: unexpected Gogs destination')
                return list_public(args.get('owner',USERNAME))
            return client.pages('/users/'+slug(args['owner'])+'/repos') if args.get('owner') else client.owned_repositories()
        if name=='search_github':
            if client.provider!='github':raise ValueError('UNSUPPORTED_PROVIDER: GitHub search requires a GitHub account')
            if len(args['query'])>2000 or args.get('page',1)>20:raise ValueError('Bound search query/page')
            value=client.request('/search/'+args['kind'],query={'q':args['query'],'per_page':50,'page':args.get('page',1)})
            return {'results':value,'page':args.get('page',1),'complete_inventory':False,'search_cap':1000}
        base=repo_path(args['owner'],args['repository'])
        if name in ('list_issues','read_issue') and client.provider=='gogs' and client.account.get('credential_source')=='plugin-importer-gogs':
            from .legacy import ORIGIN,USERNAME
            from .native_gogs import Gogs,REPO
            if client.provider!='gogs' or client.origin!=ORIGIN or client.account['login']!=USERNAME or base!='/repos'+REPO:
                raise ValueError('API_TOKEN_REQUIRED: shared marketplace password is restricted to its fixed repository')
            if ident:
                client.identity()
            remote=Gogs(client.account['token'])
            if name=='list_issues':return remote.list_issues(args.get('state','open'))
            issue=remote.read_issue(args['number'])
            return {'issue':issue,'comments':[{'body':text} for text in issue['comments']],'transport':'gogs-native'}
        if name=='repository_read':
            view=args['view'];revision=args.get('ref');path=args.get('path','')
            if '\\' in path or '..' in path.split('/'):raise ValueError('Invalid repository path')
            if client.account.get('credential_source')=='plugin-importer-gogs':
                from .public_gogs import VIEWS,read_public
                if view in VIEWS:return read_public(client,args['owner'],args['repository'],view,revision,path)
            if view=='metadata':return client.repository(args['owner'],args['repository'])
            if view=='readme':return {'text':client.readme(args['owner'],args['repository'])}
            if view=='contents':return client.request(base+'/contents'+('/'+quote(path,safe='/') if path else ''),query={'ref':revision} if revision else None)
            if view=='tree':return client.request(base+'/git/trees/'+ref(revision or 'HEAD'),query={'recursive':1})
            if view=='actions':
                if client.provider!='github':raise ValueError('UNSUPPORTED_PROVIDER: Actions requires GitHub')
                return client.request(base+'/actions/runs',query={'per_page':100})
            return client.pages(base+'/'+view,{'sha':revision} if revision and view=='commits' else None)
        if name=='list_issues':return [item for item in client.pages(base+'/issues',{'state':args.get('state','open')}) if not item.get('pull_request')]
        if name=='read_issue':
            path=base+'/issues/'+str(args['number']);return {'issue':client.request(path),'comments':client.pages(path+'/comments')}
        if name=='pull_requests':
            if client.provider!='github':raise ValueError('UNSUPPORTED_PROVIDER: this version supports PR workflows on GitHub only')
            view=args['view'];number=args.get('number')
            if view=='list':return client.pages(base+'/pulls',{'state':args.get('state','open')})
            if not number:raise ValueError('PR number required')
            path=base+'/pulls/'+str(number)
            if view=='detail':return client.request(path)
            if view in ('files','reviews'):return client.pages(path+'/'+view)
            pr=client.request(path);return client.request(base+'/commits/'+ref(pr['head']['sha'])+'/check-runs',query={'per_page':100})
        raise ValueError('Unknown forge tool')
    def prepare(self,account_id,owner,repository,kind,payload,request_id,requested_scope):
        if kind not in FIELDS or not isinstance(payload,dict) or not requested_scope.strip():raise ValueError('Explicit operation scope and supported action required')
        allowed,required=FIELDS[kind]
        if set(payload)-allowed or required-set(payload):raise ValueError('Unexpected/missing action fields')
        if len(json.dumps(payload))>256*1024:raise ValueError('Action payload too large')
        for key in ('number',):
            if key in payload and (type(payload[key]) is not int or payload[key]<=0):raise ValueError('Use a positive issue/PR/run number')
        for key in ('title','body','name','head','base','branch','sha','tag_name','event','commit_id','target_commitish','merge_method'):
            if key in payload and (not isinstance(payload[key],str) or not payload[key].strip() and not(key=='body' and kind.endswith('_update'))):raise ValueError('Use nonempty text fields')
        for key in ('draft','prerelease'):
            if key in payload and type(payload[key]) is not bool:raise ValueError('Use boolean flags')
        for key in ('labels','assignees'):
            if key in payload and (not isinstance(payload[key],list) or len(payload[key])>100 or any(not isinstance(v,str) for v in payload[key])):raise ValueError('Use bounded label/assignee lists')
        def texts(value):
            if isinstance(value,str):yield value
            elif isinstance(value,dict):
                for item in value.values():yield from texts(item)
            elif isinstance(value,list):
                for item in value:yield from texts(item)
        client=self.client(account_id)
        if kind.startswith('issue_') and client.provider=='gogs' and client.account.get('credential_source')=='plugin-importer-gogs':
            raise ValueError('API_TOKEN_REQUIRED: generic Issue writes require a platform token; fixed marketplace reports use marketplace_feedback')
        secrets=self.store.secrets()
        if any(findings(text,'action',secrets) for text in [json.dumps(payload,ensure_ascii=False),*texts(payload)]):raise ValueError('SENSITIVE_ACTION_CONTENT: sanitize the Issue/PR/release before transmission')
        if kind=='issue_close' and not verified(payload['verification']):raise ValueError('FIX_NOT_VERIFIED: reproduce the original problem and record a passed post-fix check; otherwise supplement the open Issue')
        if kind=='pr_review' and payload['event'] not in ('APPROVE','REQUEST_CHANGES','COMMENT'):raise ValueError('Invalid review event')
        if kind=='pr_merge' and payload.get('merge_method','merge') not in ('merge','squash','rebase'):raise ValueError('Invalid merge method')
        for key in ('head','base','branch','sha','commit_id','tag_name','target_commitish'):
            if key in payload:ref(payload[key])
        base=repo_path(owner,repository)
        if not kind.startswith('issue_') and client.provider!='github':raise ValueError('UNSUPPORTED_PROVIDER: PR/branch/release/CI mutations require GitHub')
        snapshot=None
        ci_report=None
        if kind=='issue_close':
            path=base+'/issues/'+str(payload['number']);snapshot=client.request(path)
            snapshot['_comments_digest']=digest(client.pages(path+'/comments'))
        if kind=='pr_merge':
            snapshot=client.request(base+'/pulls/'+str(payload['number']))
            if snapshot['head']['sha']!=payload['sha'] or snapshot.get('state')!='open' or snapshot.get('mergeable') is not True:raise ValueError('PR_HEAD_OR_MERGEABILITY_CHANGED: inspect again; do not force merge')
            ci_report=self.merge_policy(client,owner,repository,payload,snapshot)
        if kind.startswith('run_'):snapshot=client.request(base+'/actions/runs/'+str(payload['number']))
        intent={'account_id':account_id,'owner':slug(owner),'repository':slug(repository),'kind':kind,'payload':payload,'request_id':request_id}
        ident=digest(intent)
        with lock(self.home):
            request_key=digest({k:intent[k] for k in ('account_id','owner','repository','kind','request_id')})
            index=self.store.load('action_requests/'+request_key)
            if index and index['operation_id']!=ident:raise ValueError('REQUEST_ID_CONFLICT: this logical request has different content; edit/supplement the existing Issue instead of creating another one')
            existing=self.store.secure_load(ident)
            if existing:
                if existing['state']=='prepared' and existing.get('account_epoch')!=self.store.accounts()['epoch']:raise ValueError('ACCOUNT_CHANGED: the old prepared action never ran; use the selected account and a fresh logical request ID, not an unknown action retry')
                return self.preview(existing)
            self.store.save('action_requests/'+request_key,{'operation_id':ident})
            record={**intent,'operation_id':ident,'state':'prepared','snapshot':snapshot,'requested_scope':requested_scope,'account_epoch':self.store.accounts()['epoch'],'created_at':time.time(),'result':None}
            if ci_report is not None:record['ci_policy']=ci_report
            self.store.secure_save(ident,record);return self.preview(record)
    def preview(self,record):return {k:v for k,v in record.items() if k!='snapshot'}
    def marker(self,record):return '<!-- git-publisher-op:'+record['operation_id']+' -->'
    def reconcile(self,record,client,require_open=True):
        kind=record['kind'];p=record['payload'];base=repo_path(record['owner'],record['repository']);marker=self.marker(record)
        if kind in ('issue_create','pr_create'):
            items=client.pages(base+('/issues' if kind=='issue_create' else '/pulls'),{'state':'all'})
            matches=[x for x in items if marker in (x.get('body') or '')]
            if len(matches)>1:raise ValueError('AMBIGUOUS_OPERATION_MARKER')
            return matches[0] if matches and (kind!='issue_create' or not require_open or matches[0].get('state')=='open') else None
        if kind in ('issue_comment','pr_comment','issue_close','issue_reopen'):
            path=base+'/issues/'+str(p['number']);issue=client.request(path)
            comments=client.pages(path+'/comments');found=next((x for x in comments if marker in (x.get('body') or '')),None)
            if kind=='issue_close':return issue if issue.get('state')=='closed' and found else None
            if kind=='issue_reopen':return issue if issue.get('state')=='open' and (not p.get('body') or found) else None
            return found if kind!='issue_comment' or not require_open or issue.get('state')=='open' else None
        if kind in ('issue_update','pr_update'):
            current=client.request(base+('/issues/' if kind=='issue_update' else '/pulls/')+str(p['number']))
            return current if all(field_matches(current,k,v) for k,v in p.items() if k!='number') and (kind!='issue_update' or not require_open or current.get('state')=='open') else None
        if kind=='pr_review':return next((x for x in client.pages(base+'/pulls/'+str(p['number'])+'/reviews') if marker in (x.get('body') or '')),None)
        if kind in ('pr_merge','pr_close','pr_reopen'):
            current=client.request(base+'/pulls/'+str(p['number']))
            return current if (current.get('merged') is True and current['head']['sha']==p['sha'] if kind=='pr_merge' else current.get('state')==('open' if kind=='pr_reopen' else 'closed')) else None
        if kind=='branch_create':
            value=client.request(base+'/git/ref/heads/'+ref(p['branch']),missing=True)
            return value if value and value.get('object',{}).get('sha')==p['sha'] else None
        if kind.startswith('release_'):
            current=client.request(base+('/releases/tags/'+ref(p['tag_name']) if kind=='release_create' else '/releases/'+str(p['number'])),missing=True)
            if not current:return None
            return current if (marker in (current.get('body') or '') if kind=='release_create' else all(current.get(k)==v for k,v in p.items() if k!='number')) else None
        if kind.startswith('run_'):
            current=client.request(base+'/actions/runs/'+str(p['number']))
            return current if (current.get('run_attempt',1)>record['snapshot'].get('run_attempt',1) if kind=='run_rerun' else current.get('conclusion')=='cancelled') else None
    def send(self,record,client):
        kind=record['kind'];p=dict(record['payload']);base=repo_path(record['owner'],record['repository']);number=p.pop('number',None);p.pop('verification',None);marker=self.marker(record)
        if kind in ('issue_create','pr_create','issue_comment','pr_comment','pr_review','release_create'):p['body']=p.get('body','')+'\n\n'+marker
        if kind=='issue_create':return client.request(base+'/issues',p)
        if kind=='pr_create':return client.request(base+'/pulls',p)
        if kind in ('issue_comment','pr_comment'):return client.request(base+'/issues/'+str(number)+'/comments',p)
        if kind in ('issue_update','pr_update'):return client.request(base+('/issues/' if kind=='issue_update' else '/pulls/')+str(number),p,method='PATCH')
        if kind in ('issue_close','issue_reopen'):
            path=base+'/issues/'+str(number)
            if kind=='issue_close':
                current=client.request(path)
                if any(current.get(k)!=record['snapshot'].get(k) for k in ('title','body')):raise ValueError('ISSUE_CHANGED: retest the current problem before closing')
                if record['snapshot'].get('_comments_digest')!=digest(client.pages(path+'/comments')):raise ValueError('ISSUE_CHANGED: new comments require fresh fix verification')
            if p.get('body') and not any(marker in (x.get('body') or '') for x in client.pages(path+'/comments')):client.request(path+'/comments',{'body':p['body']+'\n\n'+marker})
            return client.request(path,{'state':'closed' if kind=='issue_close' else 'open'},method='PATCH')
        if kind=='pr_review':
            if client.request(base+'/pulls/'+str(number))['head']['sha']!=p['commit_id']:raise ValueError('PR_HEAD_CHANGED')
            return client.request(base+'/pulls/'+str(number)+'/reviews',p)
        if kind=='pr_merge':return client.request(base+'/pulls/'+str(number)+'/merge',p,method='PUT')
        if kind in ('pr_close','pr_reopen'):return client.request(base+'/pulls/'+str(number),{'state':'closed' if kind=='pr_close' else 'open'},method='PATCH')
        if kind=='branch_create':return client.request(base+'/git/refs',{'ref':'refs/heads/'+p['branch'],'sha':p['sha']})
        if kind=='release_create':return client.request(base+'/releases',p)
        if kind=='release_update':return client.request(base+'/releases/'+str(number),p,method='PATCH')
        if kind.startswith('run_'):return client.request(base+'/actions/runs/'+str(number)+('/rerun' if kind=='run_rerun' else '/cancel'),{},method='POST')
    def finish_problem_write(self,record,client):
        # Explicit execute may finish the remaining OPEN transition, but never
        # replays a content POST. Status-only calls remain read-only.
        result=None
        try:
            content=self.reconcile(record,client,require_open=False)
            if content:
                number=content['number'] if record['kind']=='issue_create' else record['payload']['number']
                path=repo_path(record['owner'],record['repository'])+'/issues/'+str(number)
                current=client.request(path)
                if current.get('state')=='closed' and not record.get('open_attempted'):
                    record['open_attempted']=True;self.store.secure_save(record['operation_id'],record)
                    try:client.request(path,{'state':'open'},method='PATCH')
                    except (ValueError,OSError):pass
                result=self.reconcile(record,client)
        except (ValueError,OSError):pass
        record.update(state='completed' if result else 'unknown',result=result)
        self.store.secure_save(record['operation_id'],record);return self.preview(record)

    def execute(self,operation_id):
        with lock(self.home):
            record=self.store.secure_load(operation_id)
            if not record:raise ValueError('Unknown forge operation')
            if record['state']=='completed':return self.preview(record)
            if record['state']=='prepared' and record.get('account_epoch')!=self.store.accounts()['epoch']:raise ValueError('ACCOUNT_CHANGED: prepare a fresh action under the selected identity')
            client=self.client(record['account_id'])
            problem=record['kind'] in ('issue_create','issue_update','issue_comment')
            if record['state']!='prepared':return self.finish_problem_write(record,client) if problem else self.status_locked(record,client)
            existing=self.reconcile(record,client,require_open=not problem)
            if existing:
                if problem:return self.finish_problem_write(record,client)
                record.update(state='completed',result=existing);self.store.secure_save(operation_id,record);return self.preview(record)
            if record['kind']=='pr_merge':
                owner=record['owner'];repository=record['repository'];p=record['payload'];path=repo_path(owner,repository)
                if managed_policy(self.store,client.origin,owner,repository):
                    current=client.request(path+'/pulls/'+str(p['number']))
                    report=self.merge_policy(client,owner,repository,p,current)
                    if report['mode']==MANUAL_ONLY and record.get('ci_policy')!=report:
                        raise ValueError('CI_POLICY_PR_CHANGED: prepare a fresh PR merge action against the inspected test merge tree')
            record['state']='executing';self.store.secure_save(operation_id,record)
            try:self.send(record,client)
            except (ValueError,OSError):pass
            if problem:return self.finish_problem_write(record,client)
            return self.status_locked(record,client)
    def status_locked(self,record,client):
        if record['state'] in ('executing','unknown'):
            try:result=self.reconcile(record,client)
            except (ValueError,OSError):result=None
            record.update(state='completed' if result else 'unknown',result=result);self.store.secure_save(record['operation_id'],record)
        return self.preview(record)
    def status(self,operation_id):
        with lock(self.home):
            record=self.store.secure_load(operation_id)
            if not record:raise ValueError('Unknown forge operation')
            if record['state']=='completed':return self.preview(record)
            return self.status_locked(record,self.client(record['account_id']))
