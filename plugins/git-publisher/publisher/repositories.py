"""Personal GitHub inventory, explainable similarity and bounded README inspection."""
from difflib import SequenceMatcher
from pathlib import Path
import json,re,time
from .state import Store,digest
from .remote import Client

def terms(text):
    text=text.casefold();words=set(re.findall(r'[a-z0-9]{3,}',text))
    words-={'the','and','for','with','this','that','from','your','project','github','readme','main','http','https','com'}
    for part in re.findall(r'[\u4e00-\u9fff]+',text):
        words.update(part[n:n+2] for n in range(len(part)-1))
    return words

def local_context(root,name):
    root=Path(root);description='';readme=''
    for filename in ('README.md','readme.md','README.rst','README.txt'):
        path=root/filename
        if path.is_file() and not path.is_symlink() and path.stat().st_size<=256*1024:
            readme=path.read_text(encoding='utf-8',errors='replace')[:50000];break
    package=root/'package.json'
    if package.is_file() and not package.is_symlink() and package.stat().st_size<256*1024:
        try:
            meta=json.loads(package.read_text(encoding='utf-8'));description=str(meta.get('description',''))[:1000]
        except ValueError:pass
    return {'name':name,'description':description,'readme':readme,'root_name':root.name}

def audit(home,project,name,client_factory=Client,platforms=None):
    store=Store(home)
    from .policy import configured,scope
    # A restricted publication still checks the actual configured personal
    # GitHub account(s) before first creation. Exact non-GitHub destinations
    # are checked by Engine.prepare; legacy Gogs has no full token inventory.
    github=[choice for choice in configured(store) if choice['provider']=='github']
    choices=github or scope(store,platforms)
    profiles=[store.account(choice['id']) for choice in choices]
    context=local_context(project,name);wanted=terms(name+' '+context['root_name']+' '+context['description']+' '+context['readme'][:12000]);inventories=[];candidates=[]
    normalized=lambda value:re.sub(r'[^a-z0-9\u4e00-\u9fff]','',value.casefold())
    for account in profiles:
        client=client_factory(account)
        if client.identity()!=account['login']:raise ValueError('ACCOUNT_IDENTITY_CHANGED')
        repos=client.owned_repositories();metadata=[];ranked=[]
        for repo in repos:
            owner=(repo.get('owner',{}).get('login') or repo.get('owner',{}).get('username'))
            if owner!=account['login']:raise ValueError('PERSONAL_INVENTORY_OWNER_MISMATCH')
            repo_name=repo['name'];text=repo_name+' '+str(repo.get('description') or '')
            similarity=max(SequenceMatcher(None,normalized(repo_name),normalized(part)).ratio() for part in (name,context['root_name']))
            overlap=terms(text)&wanted;ratio=len(overlap)/max(1,len(terms(text)))
            score=.65*similarity+.35*ratio
            metadata.append({'id':repo.get('id'),'name':repo_name,'owner':owner,'description':repo.get('description'),'private':repo.get('private'),'archived':repo.get('archived'),'fork':repo.get('fork')})
            ranked.append((score,similarity,overlap,repo))
        # Every repository's name/description is compared. Inspect the top
        # 12 README candidates even when lexical metadata is weak.
        for score,similarity,overlap,repo in sorted(ranked,key=lambda r:r[0],reverse=True)[:12]:
            text=client.readme(account['login'],repo['name']);shared=terms(text)&wanted
            document_score=len(shared)/max(1,min(len(wanted),len(terms(text))))
            score=max(score,.5*similarity+.5*document_score)
            if similarity>=.55 or score>=.35 or len(shared)>=6:
                candidates.append({'account_id':account['id'],'full_name':account['login']+'/'+repo['name'],'url':client.origin+'/'+account['login']+'/'+repo['name'],'private':bool(repo.get('private')),'archived':bool(repo.get('archived')),'description':repo.get('description') or '',
                  'score':round(score,3),'reasons':{'name_similarity':round(similarity,3),'shared_terms':sorted(overlap|shared)[:16],'readme_inspected':True},'readme_digest':digest(text)})
        inventories.append({'account_id':account['id'],'origin':account['origin'],'login':account['login'],'repository_count':len(repos),'visibility_coverage':'verified-public-and-private-counts' if account['provider']=='github' else 'provider-inventory-visible-to-account','metadata_digest':digest(sorted(metadata,key=lambda r:r['name']))})
    return {'complete':True,'checked_at':time.time(),'accounts':inventories,'candidates':sorted(candidates,key=lambda r:r['score'],reverse=True),'local_context_digest':digest(context),'method':'all visible owned repository metadata + top 12 candidate READMEs per checked account; GitHub public/private coverage verified when applicable','choice':'reuse an existing repository or explicitly create a new one in the first-publication approval'}

def fingerprint(report):return digest({k:v for k,v in report.items() if k!='checked_at'})
