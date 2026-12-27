"""Build a bounded source-only export; never copy Git history or live databases."""
from collections import deque
from pathlib import Path
import hashlib,io,json,os,re,sqlite3,tokenize
from .remote import git
from .state import atomic,digest
from .ci_policy import MANUAL_ONLY,inspect_workflows,workflow_path,private_named_workflow,Unsupported

SKIP_DIRS={'.git','.hg','.svn','.venv','venv','node_modules','__pycache__','.pytest_cache','.mypy_cache','.next','dist','build','.ssh','.aws','.azure','.codex','.idea','logs','backups','credentials','sessions','uploads','staging'}
DB_SUFFIXES={'.db','.sqlite','.sqlite3','.mdb','.accdb','.rdb','.dump','.bak'}
PRIVATE_NAMES=re.compile(r'(?i)(?:^|[._-])(?:credentials?|secrets?|accounts?|cookies?|sessions?|tokens?)(?:[._-]|$)')
TEXT_SUFFIXES={'.py','.pyi','.js','.mjs','.cjs','.jsx','.ts','.tsx','.json','.jsonc','.yaml','.yml','.toml','.ini','.cfg','.conf','.txt','.md','.rst','.html','.htm','.css','.scss','.svg','.xml','.sql','.sh','.ps1','.bat','.cmd','.go','.mod','.sum','.rs','.c','.h','.cpp','.hpp','.java','.kt','.cs','.fs','.vb','.php','.rb','.vue','.svelte','.lock','.csv','.tsv','.graphql','.proto','.ipynb','.gradle','.properties','.sample','.example'}
PLACEHOLDER=re.compile(r'(?i)^(?:|\*+|<[^>]*>|\$\{[^}]*\}|\[(?:REDACTED(?: [A-Z_ ]+)?|LOCAL_PATH|USER_HOME)\]|(?:demo|example|synthetic|fixture|test|changeme|replace_me|redacted|your[_-]|disabled|not[_-]for[_-]login)[\w .@!:/-]*)$')
PATTERNS=[('private-key',re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----')),
 ('access-token',re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[A-Z0-9]{16}|xox[baprs]-[A-Za-z0-9-]{12,})\b')),
 ('credential-url',re.compile(r'\b[a-z][a-z0-9+.-]*://[^\s/"\'<>]+@',re.I)),
 ('authorization-value',re.compile(r'\b(?:Bearer|Basic)\s+[A-Za-z0-9+/_.=-]{16,}')),
 ('cookie-header',re.compile(r'\b(?:Cookie|Set-Cookie)\s*:\s*[A-Za-z0-9_.-]+=',re.I)),
 ('token-header',re.compile(r'\bAuthorization\s*:\s*token\s+[A-Za-z0-9_-]{16,}',re.I)),
 ('jwt',re.compile(r'\beyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\b'))]
ASSIGN=re.compile(r'''(?ix)["']?\b((?:[a-z0-9]+[_-])?(?:password|passwd|pwd|api[_-]?key|(?:access[_-])?token|client[_-]?secret|secret[_-]?key|private[_-]?key|authorization|cookie|username|user_name|user))\b["']?\s*[:=]\s*["']([^"'\r\n]*)["']''')
ENV_ASSIGN=re.compile(r'(?im)^\s*([A-Z0-9_]*(?:PASSWORD|PASSWD|API_KEY|TOKEN|CLIENT_SECRET|SECRET_KEY|USERNAME|DB_USER)[A-Z0-9_]*)\s*=\s*([A-Za-z0-9_@.!/+:-]+)\s*(?:#.*)?$')
NUMERIC_SECRET=re.compile(r'''(?ix)["']?\b(?:password|passwd|pwd|api[_-]?key|(?:access[_-])?token)\b["']?\s*[:=]\s*\d+''')

FIELD_METHODS={'startswith','endswith','removeprefix','removesuffix','partition','rpartition','split','rsplit'}
FIELD_LITERAL=re.compile(r'''(?:[bBrR]{0,2})(["'])[\w-]+[:=]\1''')

def python_field_delimiters(text):
    """Locate standalone protocol markers used as the first method argument.

    Never exempt an entire line, quoted configuration, comment, interpolated
    value, or concatenation. Ambiguous input keeps the stricter scan.
    """
    # Keep tokenizer row numbers aligned with findings() and audit() below.
    if re.search(r'\r(?!\n)|[\v\f\x1c-\x1e\x85\u2028\u2029]',text):return {}
    positions={};recent=deque(maxlen=3);pending=None
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type==tokenize.ERRORTOKEN:return {}
            if token.type in (tokenize.NL,tokenize.COMMENT):continue
            if pending and token.string in (')',','):
                row,col=pending
                positions.setdefault(row,[]).append(col)
            pending=None
            if (token.type==tokenize.STRING and len(recent)==3 and recent[0]=='.'
                    and recent[1] in FIELD_METHODS and recent[2]=='(' and FIELD_LITERAL.fullmatch(token.string)):
                pending=(token.end[0],token.end[1]-2)
            recent.append(token.string)
    except (tokenize.TokenError,SyntaxError,UnicodeError):
        return {}
    return positions

def safe(root,relative):
    root=Path(root).resolve()
    if not isinstance(relative,str) or not relative or Path(relative).is_absolute() or '..' in Path(relative).parts or '\\' in relative:raise ValueError('Use a relative project path')
    path=root/relative
    current=path
    while current!=root:
        if current.is_symlink() or getattr(current,'is_junction',lambda:False)():raise ValueError('LINK_REFUSED: symlinks and junctions cannot enter a publication')
        current=current.parent
    if not path.resolve().is_relative_to(root):raise ValueError('Path is outside the selected project')
    return path

def findings(text,path,known_secrets=()):
    result=[]
    fields={}
    if Path(path).suffix.lower() in ('.py','.pyi') and ASSIGN.search(text):
        fields=python_field_delimiters(text)
    for number,line in enumerate(text.splitlines(),1):
        kinds=[kind for kind,pattern in PATTERNS if pattern.search(line)]
        if NUMERIC_SECRET.search(line):kinds.append('numeric-credential')
        assignment_line=line
        if number in fields:
            chars=list(line)
            for position in fields[number]:
                if position<len(chars) and chars[position] in ':=':chars[position]='_'
            assignment_line=''.join(chars)
        for match in ASSIGN.finditer(assignment_line):
            if not PLACEHOLDER.fullmatch(match[2]):kinds.append('literal-'+match[1].lower())
        for match in ENV_ASSIGN.finditer(line):
            if match[2] not in ('None','null','true','false','True','False') and not PLACEHOLDER.fullmatch(match[2].strip().strip('"\'')):kinds.append('environment-credential')
        if any(len(value)>=4 and value in line for value in known_secrets):kinds.append('saved-account-secret')
        if kinds:result.append({'path':path,'line':number,'kinds':sorted(set(kinds))})
    return result

def read_text(path):
    if path.stat().st_size>2*1024*1024:raise ValueError('FILE_TOO_LARGE: bound source files to two MiB')
    value=path.read_bytes()
    if b'\x00' in value:raise ValueError('UNINSPECTABLE_BINARY: exclude private/binary artifacts or supply inspectable source assets')
    try:return value.decode('utf-8-sig')
    except UnicodeDecodeError:raise ValueError('UNINSPECTABLE_ENCODING: use UTF-8 source files') from None

def check_sqlite(schema,seed):
    """Only table/index creation and synthetic inserts in memory, no external I/O."""
    db=sqlite3.connect(':memory:')
    try:
        allowed={sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_CREATE_INDEX,sqlite3.SQLITE_INSERT,sqlite3.SQLITE_READ,sqlite3.SQLITE_SELECT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_TRANSACTION,sqlite3.SQLITE_PRAGMA,sqlite3.SQLITE_RECURSIVE}
        def authorize(action,a,b,c,d):
            if action==sqlite3.SQLITE_FUNCTION:return sqlite3.SQLITE_OK if (b or a or '').lower() in ('count','like') else sqlite3.SQLITE_DENY
            if action not in allowed:return sqlite3.SQLITE_DENY
            if action==sqlite3.SQLITE_UPDATE and a!='sqlite_master':return sqlite3.SQLITE_DENY
            if action==sqlite3.SQLITE_PRAGMA and a not in ('foreign_keys','defer_foreign_keys'):return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        db.set_authorizer(authorize);db.set_progress_handler(lambda:1,200000)
        db.executescript('PRAGMA foreign_keys=ON;BEGIN;PRAGMA defer_foreign_keys=ON;\n'+schema+'\n'+seed+'\nCOMMIT;')
        tables=db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
        if not tables or not all(db.execute('SELECT count(*) FROM "'+name.replace('"','""')+'"').fetchone()[0]>0 for (name,) in tables):raise ValueError('Demo must contain synthetic rows for every table')
    except sqlite3.Error:raise ValueError('DEMO_NOT_RUNNABLE: repair schema/seed constraints; no live records were copied') from None
    finally:db.close()

def example_checks(root,databases,files):
    if not databases:return []
    policy=files.get('.git-publisher.json')
    if policy is None:raise ValueError('DATABASE_EXAMPLE_REQUIRED: provide .git-publisher.json and runnable synthetic schema/seed for excluded databases')
    try:entries=json.loads(policy)['database_examples']
    except (ValueError,KeyError,TypeError):raise ValueError('Invalid database_examples declaration') from None
    covered=[]
    for source in databases:
        matches=[entry for entry in entries if entry.get('database')==source or str(Path(entry.get('entrypoint','')).parent/'demo.sqlite3').replace('\\','/')==source]
        if len(matches)!=1:raise ValueError('DATABASE_EXAMPLE_REQUIRED: every excluded database needs exactly one example declaration')
        entry=matches[0]
        if entry.get('engine')!='sqlite':raise ValueError('DEMO_ENGINE_UNSUPPORTED: this release verifies SQLite; other engines need an inspected adapter before publication')
        values=[]
        for key in ('schema','seed','readme','entrypoint'):
            relative=entry.get(key);safe(root,relative)
            if relative not in files or not files[relative].strip():raise ValueError('DATABASE_EXAMPLE_INCOMPLETE: schema, synthetic seed, README and main.py must be exported')
            values.append(files[relative])
        if Path(entry['entrypoint']).name!='main.py':raise ValueError('Demo entrypoint must be main.py')
        check_sqlite(values[0],values[1]);covered.append(source)
    return covered

def build(root,destination,known_secrets=(),github_source=None,ci_policy=MANUAL_ONLY):
    root=Path(root).resolve();destination=Path(destination).resolve()
    if not root.is_dir() or destination.is_relative_to(root):raise ValueError('Export must use a separate private staging directory')
    available=None
    if (root/'.git').exists():
        available={p.decode('utf-8') for p in git(root,'ls-files','--cached','--others','--exclude-standard','-z').split(b'\0') if p}
    files={};excluded=[];databases=[];problems=[];visited=0;total=0;environment={}
    for directory,dirs,names in os.walk(root,followlinks=False):
        for name in dirs:
            path=Path(directory)/name
            if path.is_symlink() or getattr(path,'is_junction',lambda:False)():raise ValueError('LINK_REFUSED: project contains a directory link')
        for name in dirs:
            if name in SKIP_DIRS:excluded.append({'path':(Path(directory)/name).relative_to(root).as_posix()+'/','reason':'private-or-generated-directory'})
        dirs[:]=sorted(name for name in dirs if name not in SKIP_DIRS)
        for name in sorted(names):
            visited+=1
            if visited>20000:raise ValueError('PROJECT_TOO_LARGE: exclude generated directories before publishing')
            path=Path(directory)/name;relative=path.relative_to(root).as_posix();safe(root,relative)
            if path.suffix.lower() in ('.csv','.tsv','.jsonl') and 'examples' not in path.relative_to(root).parts:
                raise ValueError('DATA_FIXTURE_REQUIRED: raw CSV/TSV/JSONL datasets need an inspected synthetic example adapter, never upload them as ordinary source')
            is_database=path.suffix.lower() in DB_SUFFIXES or bool(re.search(r'(?i)\.(?:db|sqlite3?)-(?:wal|shm|journal)$',name))
            if path.suffix.lower()=='.sql':
                text=read_text(path)
                is_database=bool(re.search(r'(?im)^\s*(?:-- (?:MySQL|PostgreSQL) database dump|COPY .+ FROM stdin;|INSERT\s+INTO)',text)) and 'examples' not in path.relative_to(root).parts
            if is_database:
                # Sidecars are part of their base database, not a separate example.
                if not re.search(r'-(?:wal|shm|journal)$',name):databases.append(relative)
                excluded.append({'path':relative,'reason':'live-database'});continue
            if name.startswith('.env') and not name.endswith(('.example','.sample','.template')):
                for line in read_text(path).splitlines():
                    match=re.match(r'\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=',line)
                    if match:environment[match[1]]=''
                excluded.append({'path':relative,'reason':'private-environment'});continue
            if PRIVATE_NAMES.search(name) and path.suffix.lower() not in ('.py','.js','.ts','.go','.md') and not workflow_path(relative) or name.endswith(('.pem','.key','.p12','.pfx','.dpapi','.log')):
                excluded.append({'path':relative,'reason':'credential-or-runtime-file'});continue
            if any(part in ('data','storage','runtime','cache') for part in path.relative_to(root).parts[:-1]) and path.suffix.lower() in ('.json','.jsonl','.csv','.tsv','.txt'):
                excluded.append({'path':relative,'reason':'private-runtime-data'});continue
            if available is not None and relative not in available:
                excluded.append({'path':relative,'reason':'git-ignored'});continue
            if path.suffix.lower() not in TEXT_SUFFIXES and path.suffix and name not in ('.gitignore','.gitattributes'):raise ValueError('UNINSPECTABLE_FILE_TYPE: '+relative)
            text=read_text(path)
            if text.startswith('SQLite format 3'):raise ValueError('DATABASE_DISGUISED: rename/classify the database and provide a synthetic example')
            problems.extend(findings(text,relative,known_secrets));files[relative]=text
            total+=len(text.encode())
            if total>48*1024*1024:raise ValueError('EXPORT_TOO_LARGE: maximum 48 MiB of inspectable source')
    if environment and '.env.example' not in files:files['.env.example']='# Set local values; never commit your real .env\n'+''.join(key+'=\n' for key in sorted(environment))
    if problems:return {'safe':False,'findings':problems[:150],'excluded':excluded,'files':len(files),'databases':databases}
    for relative,source in files.items():
        if workflow_path(relative) and PRIVATE_NAMES.search(Path(relative).name):
            try:private_named_workflow(source)
            except Unsupported as error:
                return {'safe':False,'findings':[],'excluded':excluded,'files':len(files),'databases':databases,'error_code':'CI_POLICY_BLOCKED','ci_policy':{'mode':ci_policy,'workflows':[],'blocked':[{'path':relative,'reason':str(error)}]}}
    covered=example_checks(root,databases,files)
    ci_report=inspect_workflows(files,ci_policy,rewrite=True)
    if ci_report['blocked']:
        return {'safe':False,'findings':[],'excluded':excluded,'files':len(files),'databases':covered,'ci_policy':ci_report,'error_code':'CI_POLICY_BLOCKED'}
    if not files:raise ValueError('EMPTY_EXPORT: no inspectable source files')
    if github_source:
        key=next((name for name in files if '/' not in name and name.lower()=='readme.md'),'README.md')
        text=files.get(key,'')
        text=re.sub(r'^<!-- git-publisher:source -->[\s\S]*?<!-- git-publisher:source-end -->\s*','',text)
        files[key]='<!-- git-publisher:source -->\n> **GitHub 原站**：['+github_source+']('+github_source+')\n>\n> **非 GitHub 平台声明：此为镜像站。** 如果您在 Gogs、Gitea 等其他 Git 平台查看本项目，请以以上 GitHub 原站为准。\n<!-- git-publisher:source-end -->\n\n'+text
    if destination.exists():raise ValueError('Immutable export directory already exists')
    destination.mkdir(parents=True)
    for relative,text in files.items():
        path=destination/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(text.encode('utf-8'))
    manifest={relative:hashlib.sha256(text.encode()).hexdigest() for relative,text in files.items()}
    return {'safe':True,'tree_digest':digest(manifest),'manifest':manifest,'excluded':excluded,'files':len(files),'databases':covered,'findings':[],'ci_policy':ci_report}

def verify_export(directory,manifest,known_secrets=()):
    directory=Path(directory);actual={}
    for path in directory.rglob('*'):
        relative=path.relative_to(directory).as_posix();safe(directory,relative)
        if path.is_dir():continue
        data=path.read_bytes();actual[relative]=hashlib.sha256(data).hexdigest()
        if findings(read_text(path),relative,known_secrets):raise ValueError('EXPORT_CHANGED_OR_UNSAFE: recreate the sanitized preview')
    if actual!=manifest:raise ValueError('EXPORT_CHANGED: immutable sanitized content does not match the approved plan')
