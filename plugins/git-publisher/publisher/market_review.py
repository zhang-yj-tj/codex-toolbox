"""Scan the fixed marketplace's reviewed public history and new Git objects."""
from pathlib import Path
import hashlib,json,re
from .remote import git
from .sanitize import PATTERNS,DB_SUFFIXES,TEXT_SUFFIXES,SKIP_DIRS,PRIVATE_NAMES,findings
from .ci_policy import workflow_path,private_named_workflow,Unsupported
from . import market_exe

BASE='66c9470a501fcf7db5ad8e56c63fa3650929b6a8'
ARCHIVES=json.loads(Path(__file__).with_name('market-archives.json').read_text(encoding='utf-8'))['archives']
# Exact synthetic scanner fixtures from previously reviewed public source.
FIXTURES={'tests/test_feedback.py': ['006dcd30e62c6e2858a101d26fa8913bf4e78c172de7db71dc4e9770d255d1e4'], 'tests/test_git_publisher.py': ['3e9c9a1b3eb5f19e96686d852af158cc21665a757b54744db5debdae1ed26982', 'c5737d6004f128e0e484d32d1f8b44145e8058d3e7c95fa59b905474fae74b8f'], 'tests/test_isolated_browser.py': ['9052cdad663ce7123951f916004822abcb1eeaac7d90cf14d610d4c0c7cdb904'], 'tests/test_toolbox.py': ['72f69422b87b9fbc138ac012b3f47964d104592b076ca083848a65e1da36cf59']}

def objects(repo,lines):
    entries={}
    for line in lines.decode().splitlines():
        oid,_,path=line.partition(' ')
        if path:entries[oid]=path
    if not entries:return []
    metadata=git(repo,'cat-file','--batch-check',input_data=('\n'.join(entries)+'\n').encode()).decode().splitlines()
    blobs=[]
    for line in metadata:
        oid,kind,size=line.split()
        if kind=='blob':blobs.append((oid,entries[oid],int(size)))
    return blobs

def scan_path(path):
    relative=Path(path);name=relative.name;parts=relative.parts;ext=relative.suffix.lower()
    if any(part in SKIP_DIRS for part in parts[:-1]) or (PRIVATE_NAMES.search(name) and ext not in ('.py','.pyi','.js','.mjs','.cjs','.ts','.tsx','.jsx','.go','.md') and not workflow_path(path)) or (any(part in ('data','storage','runtime','cache') for part in parts[:-1]) and ext in ('.json','.jsonl','.csv','.tsv','.txt')) or ext in DB_SUFFIXES or ext in ('.dpapi','.pem','.key','.p12','.pfx','.log') or name.startswith('.env') and not name.endswith(('.example','.sample','.template')):
        raise ValueError('MARKETPLACE_SENSITIVE_PATH: '+path)
    if ext == '.exe' and path not in market_exe.PINS:
        raise ValueError('MARKETPLACE_EXE_REVIEW_REQUIRED: '+path)
    if ext not in TEXT_SUFFIXES and ext not in ('.diff','.zip','.tgz','.whl','.exe','') and name not in ('.gitignore','.gitattributes'):
        raise ValueError('MARKETPLACE_FILE_UNINSPECTABLE: '+path)
    return ext

def audit(repo,head,remote_heads,secrets):
    """Only used for the already-public codex-toolbox marketplace history."""
    # Inspect the union of the Git objects that any selected repository lacks.
    blobs={}
    for remote in set(remote_heads):
        for oid,path,size in objects(repo,git(repo,'rev-list','--objects',head,'^'+remote)):
            blobs[oid]=(path,size)
    historical=set()
    try:
        git(repo,'merge-base','--is-ancestor',BASE,head)
        historical={oid for oid,path,size in objects(repo,git(repo,'rev-list','--objects',BASE))}
    except ValueError:
        # Synthetic checkouts and future independent histories receive strict
        # scanning instead of relying on the reviewed public baseline.
        pass
    strong={kind for kind,pattern in PATTERNS} | {'saved-account-secret'}
    def payloads():
        batch=[];total=0
        def read_batch(ids):
            output=git(repo,'cat-file','--batch',input_data=('\n'.join(ids)+'\n').encode());offset=0
            for oid in ids:
                end=output.index(b'\n',offset);actual,kind,size=output[offset:end].decode().split()
                if actual!=oid or kind!='blob':raise ValueError('MARKETPLACE_OBJECT_READ_FAILED')
                begin=end+1;end=begin+int(size)
                yield oid,output[begin:end];offset=end+1
        for oid,(path,size) in blobs.items():
            ext=scan_path(path)
            if size>32*1024*1024 or (ext not in ('.zip','.tgz','.whl','.exe') and size>2*1024*1024):
                raise ValueError('MARKETPLACE_FILE_TOO_LARGE: '+path)
            if total+size>4*1024*1024 and batch:
                yield from read_batch(batch);batch=[];total=0
            batch.append(oid);total+=size
        if batch:yield from read_batch(batch)
    for oid,data in payloads():
        path,size=blobs[oid];ext=scan_path(path)
        if ext == '.exe':
            market_exe.inspect(data,path,secrets)
            continue
        if ext in ('.zip','.tgz','.whl'):
            if hashlib.sha256(data).hexdigest()!=ARCHIVES.get(path):
                raise ValueError('MARKETPLACE_ARCHIVE_REVIEW_REQUIRED: verify the exact vendor archive and pin its reviewed SHA-256: '+path)
            continue
        if b'\x00' in data:raise ValueError('MARKETPLACE_FILE_UNINSPECTABLE: '+path)
        try:text=data.decode('utf-8-sig')
        except UnicodeDecodeError:raise ValueError('MARKETPLACE_FILE_UNINSPECTABLE: '+path) from None
        if text.startswith('SQLite format 3'):raise ValueError('MARKETPLACE_DATABASE_REFUSED: '+path)
        previous=set()
        if historical and oid not in historical:
            try:
                baseline=git(repo,'show',BASE+':'+path).decode('utf-8-sig')
                previous={line for line in baseline.splitlines()}
            except (ValueError,UnicodeDecodeError):pass
        lines=text.splitlines()
        for item in findings(text,path,secrets):
            line=lines[item['line']-1]
            kinds=set(item['kinds'])
            if 'saved-account-secret' in kinds:raise ValueError('MARKETPLACE_SECRET_FOUND: '+path)
            # Previously public fixture text and unchanged reviewed source
            # still receive the saved-secret check. Avoid false alarms for
            # unchanged code literals; new credential-like literals fail.
            if oid in historical:kinds &= strong
            if not kinds:continue
            if line in previous or hashlib.sha256(line.strip().encode()).hexdigest() in FIXTURES.get(path,[]):continue
            raise ValueError('MARKETPLACE_SCAN_REVIEW_REQUIRED: '+path+':'+str(item['line'])+' '+','.join(sorted(kinds)))
        if workflow_path(path) and PRIVATE_NAMES.search(Path(path).name):
            try:private_named_workflow(text)
            except Unsupported as error:raise ValueError('MARKETPLACE_SENSITIVE_PATH: '+path+': '+str(error)) from None
    # Review new commit messages as well as file contents, including empty
    # commits. The old public history remains subject to strong indicators
    # and matching saved credentials.
    new_range=BASE+'..'+head if historical else None
    if new_range:
        messages=git(repo,'log','--format=%B',new_range).decode('utf-8')
        if findings(messages,'commit-message',secrets):raise ValueError('MARKETPLACE_COMMIT_MESSAGE_REVIEW_REQUIRED')
    # Inspect every changed path too, even if Git reused a blob under a new name.
    for remote in set(remote_heads):
        messages=git(repo,'log','--format=%B',remote+'..'+head).decode('utf-8')
        for item in findings(messages,'commit-message',secrets):
            raise ValueError('MARKETPLACE_COMMIT_MESSAGE_REVIEW_REQUIRED')
        names=git(repo,'log','--format=','--name-only','-z',remote+'..'+head).decode().split('\x00')
        for name in names:
            if name.strip():scan_path(name.strip())
