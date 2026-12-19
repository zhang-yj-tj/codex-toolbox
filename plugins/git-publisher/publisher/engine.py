"""Project enrollment and safe multi-platform publication with durable receipts."""
from pathlib import Path
import hashlib,json,re,tempfile,time,uuid
from urllib.parse import urlsplit,quote
from .state import Store,atomic,digest,lock
from .remote import Client,Transport,git,slug
from .sanitize import build,verify_export,findings
from .policy import scope,unbound_origins,select_targets
from .ci_policy import MANUAL_ONLY,policy as ci_policy,audit_commit

BEGIN='<!-- git-publisher:begin -->';END='<!-- git-publisher:end -->'
RULE='''<!-- git-publisher:begin -->
## Persistent publication workflow

This project is enrolled in the owner's git-publisher plugin. After completing a requested bug fix or code change and passing the relevant checks, invoke git-publisher `sync_project` for this project without waiting for another reminder. Synchronize all configured and applicable project platforms by default; a user may explicitly select a subset. If only one platform is configured, publish to it. Do not silently skip an unavailable or unbound configured platform. Use the saved per-platform accounts; do not ask for login again unless authentication has actually expired.

Use the independent git-publisher MCP or its packaged main.py JSON CLI. If the MCP is not loaded, inspect plugin health and use its CLI; do not silently switch to the OpenAI GitHub connector or upload source through a browser. Browsers may be used for the user's own login only.

Keep standalone CI workflows manual-only on maintenance publications by default. Preserve release, deployment and security workflows, manual inputs and reusable workflow calls. Git Publisher applies this policy to the sanitized export without modifying the source checkout. Continue running relevant local checks before publishing. Only the owner's explicit project exception may set allow_automatic via set_project_ci_policy. Resolve ambiguous workflows by inspecting their purpose and event declarations; keep the existing branch protections.

New repositories default to public on every platform; use private repositories only when the user explicitly requests them. Preserve the visibility of already enrolled projects and existing repositories. The first publication/repository creation requires the user's approval of the exact sanitized preview, account, repository, platforms, and visibility. Later updates of already approved targets need no repeated approval. Never bypass scan failures, publish original Git history, delete the working database, force-push, overwrite someone else's commits, or claim a partial multi-platform update succeeded everywhere. Every omitted live database needs a runnable synthetic example. Unknown outcomes require readback, not a new publication operation.
<!-- git-publisher:end -->
'''

class Engine:
    def __init__(self,home,client_factory=Client,transport=None):
        self.store=Store(home);self.home=self.store.home;self.client_factory=client_factory;self.transport=transport or Transport()
    def registry(self):return self.store.load('projects',{'projects':{}})
    def root(self,project):
        root=Path(project).resolve()
        if not root.is_dir() or root==Path(root.anchor) or self.home.is_relative_to(root) or root.is_relative_to(self.home):raise ValueError('Select a project directory separate from the private publisher state')
        return root
    def ident(self,project):return hashlib.sha256(str(self.root(project)).casefold().encode()).hexdigest()[:24]
    def known_secrets(self):return self.store.secrets()
    def enroll(self,project,name,private=False,github_source=None):
        slug(name)
        if type(private) is not bool:raise ValueError('Repository visibility must be explicit')
        root=self.root(project);ident=self.ident(project)
        with lock(self.home):
            accounts=self.store.accounts();registry=self.registry();existing=registry['projects'].get(ident)
            if existing:
                if existing['name']!=name or existing['private']!=private:raise ValueError('Project already bound; inspect its existing targets before changing repository or visibility')
                return self.project_status(project)
            choices=scope(self.store)
            targets=[]
            for choice in choices:
                account_id=choice['id'];account=accounts['accounts'][account_id];targets.append({'account_id':account_id,'origin':account['origin'],'owner':account['login'],'name':name,'branch':'main','expected':None,'published':False})
            originals=[self.client_factory(accounts['accounts'][t['account_id']]).git_url(t['owner'],t['name']).removesuffix('.git') for t in targets if accounts['accounts'][t['account_id']]['provider']=='github']
            source=github_source or (originals[0] if originals else None)
            parsed=urlsplit(source or '')
            if source and (parsed.scheme!='https' or parsed.username or parsed.password or parsed.query or parsed.fragment or not re.fullmatch('/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',parsed.path) or (not originals and parsed.hostname!='github.com') or (originals and source not in originals)):raise ValueError('Use the exact GitHub original URL, without credentials or query')
            instructions=root/'AGENTS.md'
            if instructions.is_symlink() or getattr(instructions,'is_junction',lambda:False)():raise ValueError('AGENTS.md must be a regular project file')
            text=instructions.read_text(encoding='utf-8') if instructions.exists() else ''
            if BEGIN not in text:
                atomic(instructions,(text.rstrip()+'\n\n'+RULE).lstrip().encode())
            elif END not in text:raise ValueError('Incomplete git-publisher instruction block; preserve and repair it first')
            registry['projects'][ident]={'root':str(root),'name':name,'private':private,'github_source':source,'targets':targets,'published':False,'last_commit':None,'ci_policy':MANUAL_ONLY}
            self.store.save('projects',registry)
            return self.project_status(project)
    def project_status(self,project):
        value=self.registry()['projects'].get(self.ident(project))
        if not value:raise ValueError('PROJECT_NOT_ENROLLED: enroll the requested project before publication')
        missing=unbound_origins(self.store,value['targets'])
        result={'project':value['root'],'name':value['name'],'private':value['private'],'github_source':value['github_source'],'automatic_sync':True,'ci_policy':ci_policy(value),'targets':value['targets'],'published':False,'unbound_configured_origins':missing}
        try:
            chosen=select_targets(self.store,value['targets'],None)
            result['published']=bool(value['last_commit']) and all(t['published'] and t['expected']==value['last_commit'] for t in chosen)
        except ValueError as error:result['configuration_status']=str(error).split(':',1)[0]
        return result
    def set_ci_policy(self,project,mode):
        mode=ci_policy({'ci_policy':mode})
        with lock(self.home):
            registry=self.registry();entry=registry['projects'].get(self.ident(project))
            if not entry:raise ValueError('PROJECT_NOT_ENROLLED')
            entry['ci_policy']=mode;self.store.save('projects',registry)
            return self.project_status(project)
    def switch(self,account_id,project=None):
        with lock(self.home):
            accounts=self.store.accounts();account=accounts['accounts'].get(account_id)
            if not account:raise ValueError('Unknown saved account')
            accounts['active'][account['origin']]=account_id;accounts['epoch']=uuid.uuid4().hex
            if project:
                registry=self.registry();entry=registry['projects'].get(self.ident(project))
                if not entry:raise ValueError('Project is not enrolled')
                targets=[t for t in entry['targets'] if t['origin']==account['origin']]
                if targets:
                    # Switch identity while preserving the exact approved repository.
                    for target in targets:target['account_id']=account_id
                else:
                    entry['targets'].append({'account_id':account_id,'origin':account['origin'],'owner':account['login'],'name':entry['name'],'branch':'main','expected':None,'published':False})
                    entry['published']=False
                    if account['provider']=='github':entry['github_source']=self.client_factory(account).git_url(account['login'],entry['name']).removesuffix('.git')
                self.store.save('projects',registry)
            self.store.save_accounts(accounts)
            return {'active':accounts['active'],'project_targets_changed':bool(project),'repository_owner_preserved':True}
    def shadow(self,ident):
        directory=self.home/'history'/ident
        if not directory.exists():
            directory.mkdir(parents=True);git(directory,'init','--bare','--quiet')
        if not (directory/'HEAD').is_file():raise ValueError('Private publication history unavailable; never substitute original .git history')
        return directory
    def plan(self,operation_id):
        if not re.fullmatch('[a-f0-9]{64}',operation_id):raise ValueError('Invalid operation id')
        value=self.store.load('plans/'+operation_id)
        if not value:raise ValueError('Unknown publication operation')
        return value
    def save_plan(self,plan):self.store.save('plans/'+plan['operation_id'],plan)
    def public_plan(self,plan):
        return {k:plan[k] for k in ('operation_id','plan_hash','project','state','requires_confirmation','preview','results')}
    def duplicate_check(self,project,platforms=None):
        from .repositories import audit
        entry=self.registry()['projects'].get(self.ident(project))
        if not entry:raise ValueError('Project is not enrolled')
        return audit(self.home,project,entry['name'],self.client_factory,platforms)
    def bind_repository(self,project,account_id,owner,name,branch='codex-published'):
        """Reuse the chosen repository without touching its existing branches."""
        slug(owner);slug(name)
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,99}',branch) or '..' in branch or branch.endswith(('/','.','.lock')):raise ValueError('Invalid branch')
        with lock(self.home):
            ident=self.ident(project);registry=self.registry();entry=registry['projects'].get(ident)
            if not entry:raise ValueError('Project is not enrolled')
            for path in (self.home/'plans').glob('*.json') if (self.home/'plans').exists() else []:
                pending=json.loads(path.read_text(encoding='utf-8'))
                if pending['project_id']==ident and pending['state'] in ('running','partial','unknown'):raise ValueError('Resolve the existing publication before rebinding its repository')
            account=self.store.account(account_id);client=self.client_factory(account);metadata=client.repository(owner,name)
            if not metadata:raise ValueError('EXISTING_REPOSITORY_REQUIRED: this operation never creates a repository')
            if bool(metadata.get('private'))!=entry['private']:raise ValueError('Repository visibility does not match the project')
            if self.transport.head(self.shadow(ident),account,client.git_url(owner,name),branch):raise ValueError('BRANCH_NOT_EMPTY: select a new sanitized branch; existing history is preserved')
            replacement={'account_id':account_id,'origin':account['origin'],'owner':owner,'name':name,'branch':branch,'expected':None,'published':False}
            targets=[t for t in entry['targets'] if t['origin']!=account['origin']];targets.append(replacement);entry['targets']=targets
            if account['provider']=='github':entry['github_source']=client.git_url(owner,name).removesuffix('.git')+('/tree/'+quote(branch,safe='/') if branch!='main' else '')
            entry['published']=False;self.store.save('projects',registry)
            return self.project_status(project)
    def check_plan_targets(self,plan):
        accounts=self.store.accounts()
        active=self.registry()['projects'][plan['project_id']]['targets']
        fields=('account_id','origin','owner','name','branch')
        if any(t['registry_index']>=len(active) or any(active[t['registry_index']].get(k)!=t.get(k) for k in fields) for t in plan['targets']):
            raise ValueError('PROJECT_TARGETS_CHANGED: prepare the selected reuse/new-repository targets again')
        # Recovery keeps the frozen destinations but must respect a later
        # explicit removal of a platform or change of confirmed identity.
        if plan.get('authorized'):
            from .policy import configured
            allowed={(choice['origin'],choice['id']) for choice in configured(self.store)}
            if any((target['origin'],target['account_id']) not in allowed for target in plan['targets']):
                raise ValueError('PENDING_SCOPE_CONFLICT: a frozen publication destination is no longer confirmed; inspect its status')
        if not plan.get('authorized') and not plan.get('selected_platforms'):
            selected=select_targets(self.store,active,None)
            if {t['origin'] for t in selected}!={t['origin'] for t in plan['targets']}:raise ValueError('PROJECT_TARGETS_CHANGED: prepare a fresh all-platform plan')
        if not plan.get('authorized') and plan.get('selected_platforms'):
            selected=select_targets(self.store,active,plan['selected_platforms'])
            if {t['origin'] for t in selected}!={t['origin'] for t in plan['targets']}:raise ValueError('PROJECT_TARGETS_CHANGED: prepare a fresh selected-platform plan')
        for t in plan['targets']:
            account=accounts['accounts'].get(t['account_id'])
            if not account or account['origin']!=t['origin']:raise ValueError('ACCOUNT_UNAVAILABLE: select the saved target identity')
    def preflight(self,plan,allow_created=False):
        """Check every selected destination before the first remote write."""
        for target in plan['targets']:
            account=self.store.account(target['account_id']);client=self.client_factory(account)
            if client.identity()!=account['login']:raise ValueError('ACCOUNT_IDENTITY_CHANGED')
            metadata=client.repository(target['owner'],target['name'])
            if metadata:
                if bool(metadata.get('private'))!=plan['preview']['private']:raise ValueError('REPOSITORY_VISIBILITY_CHANGED')
                if metadata.get('archived') or (account.get('credential_source')!='plugin-importer-gogs' and metadata.get('permissions',{}).get('push') is False):raise ValueError('REPOSITORY_NOT_WRITABLE')
                current=self.transport.head(self.shadow(plan['project_id']),account,target['url'],target['branch'])
                if current!=target['expected'] and not (allow_created and current==plan['commit']):raise ValueError('REMOTE_DIVERGED')
                if target['create'] and not allow_created:raise ValueError('REPOSITORY_INVENTORY_CHANGED: show a fresh first-publication preview')
            elif not target['create']:raise ValueError('REMOTE_MISSING_OR_INACCESSIBLE')
    def prepare(self,project,platforms=None):
        root=self.root(project);ident=self.ident(project)
        with lock(self.home):
            registry=self.registry();entry=registry['projects'].get(ident)
            if not entry:raise ValueError('PROJECT_NOT_ENROLLED: enroll this project first')
            accounts=self.store.accounts()
            selected=select_targets(self.store,entry['targets'],platforms)
            for path in (self.home/'plans').glob('*.json') if (self.home/'plans').exists() else []:
                previous=json.loads(path.read_text(encoding='utf-8'))
                if previous['project_id']==ident and previous['state'] in ('running','unknown','partial'):
                    frozen={(t['origin'],t['account_id']) for t in previous['targets']}
                    requested={(t['origin'],t['account_id']) for t in selected}
                    if frozen!=requested:
                        reconciled=self.reconcile_locked(previous)
                        if reconciled['state']!='published':
                            return {**reconciled,'state':'pending_scope_conflict','pending_scope':sorted(origin for origin,ident in frozen),'requested_scope':sorted(origin for origin,ident in requested)}
                        entry=self.registry()['projects'][ident]
                        selected=select_targets(self.store,entry['targets'],platforms)
                        continue
                    try:audit_commit(self.shadow(ident),previous['commit'],ci_policy(entry))
                    except ValueError as error:
                        if not str(error).startswith('CI_POLICY_BLOCKED:'):raise
                        reconciled=self.reconcile_locked(previous)
                        if reconciled['state']=='published':
                            entry=self.registry()['projects'][ident]
                            selected=select_targets(self.store,entry['targets'],platforms)
                            continue
                        return {**reconciled,'state':'ci_policy_blocked','pending_state':reconciled['state'],'error':str(error),'pending_commit':previous['commit']}
                    return self.public_plan(previous)
            shadow=self.shadow(ident)
            with tempfile.TemporaryDirectory(prefix='publisher-scan-') as temporary:
                stage=Path(temporary)/'export';scan=build(root,stage,self.known_secrets(),entry['github_source'],ci_policy(entry))
                if not scan['safe']:return {'safe':False,'state':'blocked','scan':scan}
                targets=[]
                for registry_index,target in enumerate(entry['targets']):
                    if target not in selected:continue
                    account=self.store.account(target['account_id'])
                    if not account or account['origin']!=target['origin']:raise ValueError('Account binding changed; select the saved target identity')
                    client=self.client_factory(account)
                    if client.identity()!=account['login']:raise ValueError('Account identity changed')
                    metadata=client.repository(target['owner'],target['name']);url=client.git_url(target['owner'],target['name'])
                    if metadata and (metadata.get('archived') or (account.get('credential_source')!='plugin-importer-gogs' and metadata.get('permissions',{}).get('push') is False)):raise ValueError('REPOSITORY_NOT_WRITABLE')
                    if metadata and bool(metadata.get('private'))!=entry['private']:raise ValueError('REPOSITORY_VISIBILITY_CHANGED: do not publish to an unexpected audience')
                    head=self.transport.head(shadow,account,url,target['branch']) if metadata else None
                    if head!=target['expected']:raise ValueError('REMOTE_DIVERGED: use an empty first target or reconcile external commits; no overwrite or original-history upload')
                    if not metadata and target['published']:raise ValueError('REMOTE_MISSING_OR_INACCESSIBLE: check existence and token permissions; no automatic recreation')
                    if not metadata and account.get('credential_source')=='plugin-importer-gogs':raise ValueError('API_TOKEN_REQUIRED: legacy Gogs login is reused for the existing market; add a Gogs API token before creating a new project repository')
                    targets.append({**target,'registry_index':registry_index,'url':url,'create':metadata is None})
                if entry.get('last_operation') and {t['origin'] for t in self.plan(entry['last_operation'])['targets']}=={t['origin'] for t in targets} and all(t['published'] and t.get('last_tree')==scan['tree_digest'] and t['expected']==entry['last_commit'] for t in targets):
                    old=self.public_plan(self.plan(entry['last_operation']));return {**old,'current_ci_policy':scan['ci_policy'],'unchanged':True,'selected_platforms':[t['origin'] for t in targets]}
                requires=any(t['create'] or not t['published'] for t in targets)
                duplicate_audit=self.duplicate_check(project,platforms) if requires else None
                preview={'name':entry['name'],'private':entry['private'],'github_source':entry['github_source'],'mirror_notice':'non-GitHub targets: 此为镜像站 + GitHub original URL' if entry['github_source'] else 'No GitHub original configured','branch':'main','targets':[{k:v for k,v in t.items() if k!='expected'} for t in targets],'tree_digest':scan['tree_digest'],'file_count':scan['files'],'excluded':scan['excluded'],'database_examples':scan['databases'],'history':'sanitized-only','automatic_updates':True,'scope':'explicit' if platforms is not None else 'all-configured'}
                preview['ci_policy']=scan['ci_policy']
                if duplicate_audit:preview['duplicate_check']=duplicate_audit
                preview['branch']=targets[0]['branch'] if len({t['branch'] for t in targets})==1 else 'per-target'
                body={'project_id':ident,'tree':scan['tree_digest'],'targets':targets,'selected_platforms':platforms,'epoch':accounts['epoch'],'private':entry['private'],'parent':entry['last_commit']}
                body['ci_policy']=scan['ci_policy']
                if duplicate_audit:
                    from .repositories import fingerprint
                    body['duplicate_check']=fingerprint(duplicate_audit)
                operation=digest(body);old=self.store.load('plans/'+operation)
                if old:
                    if old['state']=='prepared' and duplicate_audit and time.time()-old['preview']['duplicate_check']['checked_at']>1800:
                        old['preview']=preview;old['plan_hash']=digest(preview);self.save_plan(old)
                    return self.public_plan(old)
                directory=self.home/'exports'/operation
                directory.parent.mkdir(parents=True,exist_ok=True)
                if directory.exists():raise ValueError('Export receipt missing; preserve the old directory and inspect it')
                import shutil
                shutil.copytree(stage,directory)
                plan={'operation_id':operation,'plan_hash':digest(preview),'project':str(root),'project_id':ident,'state':'prepared','requires_confirmation':requires,'preview':preview,'manifest':scan['manifest'],'selected_platforms':platforms,'epoch':accounts['epoch'],'targets':targets,'parent':entry['last_commit'],'commit':None,'results':{}}
                self.save_plan(plan);return self.public_plan(plan)
    def commit(self,plan):
        entry=self.registry()['projects'][plan['project_id']];current=entry['last_commit'];mode=ci_policy(entry)
        if current not in (plan['parent'],plan['commit']):raise ValueError('PUBLISH_HISTORY_CHANGED: prepare a new preview against the current sanitized history')
        if plan['commit']:
            shadow=self.shadow(plan['project_id']);git(shadow,'cat-file','-e',plan['commit']+'^{commit}');audit_commit(shadow,plan['commit'],mode);git(shadow,'update-ref','refs/heads/sanitized',plan['commit'])
            registry=self.registry();registry['projects'][plan['project_id']]['last_commit']=plan['commit'];self.store.save('projects',registry)
            return plan['commit']
        shadow=self.shadow(plan['project_id']);directory=self.home/'exports'/plan['operation_id'];index=self.home/'indexes'/plan['operation_id']
        index.parent.mkdir(parents=True,exist_ok=True)
        paths=sorted(plan['manifest']);inputs=''.join(json.dumps((directory/path).as_posix(),ensure_ascii=False)+'\n' for path in paths).encode()
        blobs=git(shadow,'hash-object','-w','--no-filters','--stdin-paths',input_data=inputs).decode().splitlines()
        if len(blobs)!=len(paths) or any(not re.fullmatch('[0-9a-f]{40,64}',sha) for sha in blobs):raise ValueError('Git blob preparation failed')
        git(shadow,'read-tree','--empty',index=index)
        entries=b''.join(('100644 '+sha+'\t'+path+'\0').encode() for path,sha in zip(paths,blobs))
        git(shadow,'update-index','-z','--index-info',input_data=entries,index=index)
        tree=git(shadow,'write-tree',index=index).decode().strip()
        args=['-c','user.name=Git Publisher','-c','user.email=publisher@example.invalid','commit-tree',tree]
        if plan['parent']:args+=['-p',plan['parent']]
        commit=git(shadow,*args,'-m','Publish sanitized source '+plan['preview']['tree_digest'][:12]).decode().strip()
        audit_commit(shadow,commit,mode)
        plan['commit']=commit;self.save_plan(plan)
        git(shadow,'update-ref','refs/heads/sanitized',commit)
        registry=self.registry();registry['projects'][plan['project_id']]['last_commit']=commit;self.store.save('projects',registry)
        return commit
    def execute(self,operation_id,confirmation_digest=None):
        with lock(self.home):
            plan=self.plan(operation_id)
            if plan['state']!='prepared':return self.reconcile_locked(plan)
            if plan['requires_confirmation'] and confirmation_digest!=plan['plan_hash']:raise ValueError('FIRST_PUBLICATION_APPROVAL_REQUIRED: show the full preview and obtain explicit approval before creating repositories/publishing')
            if self.store.accounts()['epoch']!=plan['epoch']:raise ValueError('ACCOUNT_CHANGED: prepare a new preview with the selected identity')
            self.check_plan_targets(plan)
            entry=self.registry()['projects'][plan['project_id']]
            mode=ci_policy(entry)
            if plan['preview'].get('ci_policy',{}).get('mode')!=mode:
                raise ValueError('CI_POLICY_CHANGED: prepare a fresh publication under the current project policy')
            if plan['requires_confirmation']:
                from .repositories import fingerprint
                report=plan['preview'].get('duplicate_check')
                if not report or not report.get('complete') or time.time()-report['checked_at']>1800:raise ValueError('DUPLICATE_CHECK_REQUIRED: refresh the complete personal repository comparison before approval')
                if fingerprint(self.duplicate_check(plan['project'],plan.get('selected_platforms')))!=fingerprint(report):raise ValueError('REPOSITORY_INVENTORY_CHANGED: recheck similar repositories and show a fresh first-publication preview')
            directory=self.home/'exports'/operation_id;verify_export(directory,plan['manifest'],self.known_secrets())
            with tempfile.TemporaryDirectory(prefix='publisher-recheck-') as temporary:
                fresh=build(plan['project'],Path(temporary)/'export',self.known_secrets(),plan['preview']['github_source'],mode)
                if not fresh['safe'] or fresh['manifest']!=plan['manifest'] or fresh['ci_policy']!=plan['preview']['ci_policy']:raise ValueError('SOURCE_CHANGED: prepare a new sanitized publication')
            self.preflight(plan)
            plan['authorized']=True;self.save_plan(plan)
            commit=self.commit(plan);plan['state']='running';self.save_plan(plan)
            for number,target in enumerate(plan['targets']):
                key=str(number);account=self.store.account(target['account_id']);client=self.client_factory(account)
                result={'state':'checking','url':target['url'],'commit':commit};plan['results'][key]=result;self.save_plan(plan)
                try:
                    if target['create']:
                        result['state']='creating';self.save_plan(plan)
                        client.create(target['owner'],target['name'],plan['preview']['private'],plan['preview']['github_source'])
                    metadata=client.repository(target['owner'],target['name'])
                    if not metadata or bool(metadata.get('private'))!=plan['preview']['private']:raise ValueError('Target repository/visibility does not match the preview')
                    result['mirror_notice']=client.mirror_notice(target['owner'],target['name'],plan['preview']['github_source'],metadata) if plan['preview']['github_source'] or account['provider']=='github' else 'no-github-original'
                    current=self.transport.head(self.shadow(plan['project_id']),account,target['url'],target['branch'])
                    if current!=target['expected']:raise ValueError('REMOTE_DIVERGED: no force push was attempted')
                    result['state']='pushing';self.save_plan(plan)
                    self.transport.push(self.shadow(plan['project_id']),account,target['url'],target['branch'],commit)
                except (ValueError,OSError) as error:
                    code=str(error).split(':',1)[0];result.update(state='unknown',error_code=code if re.fullmatch('[A-Z_0-9]+',code) else 'TARGET_OPERATION_FAILED')
                self.read_target(plan,number)
            return self.finish(plan)
    def read_target(self,plan,number):
        key=str(number);target=plan['targets'][number];result=plan['results'].setdefault(key,{'state':'unknown','url':target['url'],'commit':plan['commit']})
        result['state']='unknown';result.pop('remote_head',None)
        try:
            account=self.store.account(target['account_id']);client=self.client_factory(account);metadata=client.repository(target['owner'],target['name'])
            if not metadata or bool(metadata.get('private'))!=plan['preview']['private']:
                self.save_plan(plan);return
            head=self.transport.head(self.shadow(plan['project_id']),account,target['url'],target['branch']);result['remote_head']=head
            if head==plan['commit'] and plan['commit']:
                result['state']='published';registry=self.registry();entry=registry['projects'][plan['project_id']]
                for bound in entry['targets']:
                    if all(bound[field]==target[field] for field in ('account_id','origin','owner','name','branch')):
                        bound.update(expected=head,published=True,last_tree=plan['preview']['tree_digest']);self.store.save('projects',registry)
            elif result['state']=='published':result['state']='unknown'
        except (ValueError,OSError):result['state']='unknown'
        self.save_plan(plan)
    def finish(self,plan):
        states=[r['state'] for r in plan['results'].values()]
        plan['state']='published' if len(states)==len(plan['targets']) and all(s=='published' for s in states) else 'partial' if 'published' in states else 'unknown'
        if plan['state']=='published':
            registry=self.registry();entry=registry['projects'][plan['project_id']];entry.update(published=all(t['published'] and t['expected']==plan['commit'] for t in entry['targets']),last_operation=plan['operation_id']);self.store.save('projects',registry)
        self.save_plan(plan);return self.public_plan(plan)
    def reconcile_locked(self,plan):
        if plan['state'] in ('running','unknown','partial'):
            for number in range(len(plan['targets'])):self.read_target(plan,number)
            return self.finish(plan)
        return self.public_plan(plan)
    def status(self,operation_id):
        with lock(self.home):return self.reconcile_locked(self.plan(operation_id))
    def resume(self,operation_id):
        """Reconcile first; reuse the exact repository unique key and commit."""
        with lock(self.home):
            plan=self.plan(operation_id)
            if not plan.get('authorized') or not plan.get('commit'):return self.public_plan(plan)
            if plan['state'] not in ('running','partial','unknown'):return self.public_plan(plan)
            self.check_plan_targets(plan)
            verify_export(self.home/'exports'/operation_id,plan['manifest'],self.known_secrets())
            entry=self.registry()['projects'][plan['project_id']]
            if any(entry['targets'][t['registry_index']]['account_id']!=t['account_id'] for t in plan['targets']):raise ValueError('ACCOUNT_CHANGED: inspect the old operation before using a different identity')
            for number in range(len(plan['targets'])):self.read_target(plan,number)
            if all(plan['results'][str(number)]['state']=='published' for number in range(len(plan['targets']))):
                return self.finish(plan)
            try:audit_commit(self.shadow(plan['project_id']),plan['commit'],ci_policy(entry))
            except ValueError as error:
                if str(error).startswith('CI_POLICY_BLOCKED:'):
                    pending=self.finish(plan)
                    return {**pending,'state':'ci_policy_blocked','pending_state':pending['state'],'error':str(error),'pending_commit':plan['commit']}
                raise
            self.preflight(plan,allow_created=True)
            for number,target in enumerate(plan['targets']):
                if plan['results'][str(number)]['state']=='published':continue
                try:
                    account=self.store.account(target['account_id']);client=self.client_factory(account);metadata=client.repository(target['owner'],target['name'])
                    if not metadata and target['create']:
                        # Owner/name is a provider-enforced unique key. Never add
                        # a suffix or change identity after an uncertain create.
                        try:client.create(target['owner'],target['name'],plan['preview']['private'],plan['preview']['github_source'])
                        except ValueError:pass
                        metadata=client.repository(target['owner'],target['name'])
                    if not metadata or bool(metadata.get('private'))!=plan['preview']['private']:continue
                    plan['results'][str(number)]['mirror_notice']=client.mirror_notice(target['owner'],target['name'],plan['preview']['github_source'],metadata) if plan['preview']['github_source'] or account['provider']=='github' else 'no-github-original'
                    current=self.transport.head(self.shadow(plan['project_id']),account,target['url'],target['branch'])
                    if current!=target['expected']:continue
                    self.transport.push(self.shadow(plan['project_id']),account,target['url'],target['branch'],plan['commit'])
                except (ValueError,OSError):pass
                self.read_target(plan,number)
            return self.finish(plan)
    def sync(self,project,platforms=None):
        plan=self.prepare(project,platforms)
        if plan.get('state') in ('partial','unknown','running'):
            recovered=self.resume(plan['operation_id'])
            if recovered.get('state')!='published':return recovered
            plan=self.prepare(project,platforms)
        if plan.get('state')!='prepared' or plan.get('requires_confirmation'):return plan
        return self.execute(plan['operation_id'])
