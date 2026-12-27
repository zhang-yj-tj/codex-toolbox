"""Antigravity resource repositories and live native installation inventory.

The repository index is not an official marketplace protocol. Native mutation
and readback reuse the reviewed antigravity-bridge, not a second installer.
"""
from pathlib import Path
import hashlib,json,os,re,shutil,subprocess,sys,tempfile,time,tomllib
from .storage import ToolboxError,atomic_json,copy_tree,default_home,identifier,inside,mutation_lock,read_json,safe_unzip,tree_digest
from .catalog import Catalog,validate_market_source

PUBLIC_SOURCE='https://git.home.zhangyjfile.top:8088/zhang-yj/antigravity-toolbox.git'
INTERNAL_SOURCE='https://git.lhome.zhangyjfile.top/zhang-yj/antigravity-toolbox.git'
NATIVE_SCHEMA='https://antigravity.google/schemas/v1/plugin.json'


def installed_bridge(codex_repo=None,home=None):
    """Local discovery only. Repository presence/prepared files are not install evidence."""
    try:
        codex_home=Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex').expanduser().resolve()
        config=tomllib.loads((codex_home/'config.toml').read_text(encoding='utf-8-sig'))
        if config.get('plugins',{}).get('antigravity-bridge@codex-toolbox',{}).get('enabled') is not True:return None
        pins=[]
        receipt=read_json(Path(home or default_home())/'state.json',{}).get('plugins',{}).get('antigravity-bridge')
        if receipt and receipt.get('native_registered'):pins.append((receipt['version'],receipt['installed_sha256']))
        if codex_repo:
            item=Catalog(codex_repo).plugins.get('antigravity-bridge')
            if item:pins.append((item['version'],item['sha256']))
        cache=codex_home/'plugins/cache/codex-toolbox/antigravity-bridge'
        for version,expected in pins:
            if not re.fullmatch(r'\d+\.\d+\.\d+',version):continue
            path=inside(cache,version)
            if not path.is_dir():continue
            manifest=read_json(path/'plugin.json')
            if manifest.get('name')=='antigravity-bridge' and manifest.get('version')==version and tree_digest(path)==expected:
                return {'root':path,'version':version,'sha256':expected}
        # Native/manual installs need not have a manager receipt. Only accept
        # an unambiguous enabled cache entry; never assume the highest cached
        # version is the active one when multiple retained versions exist.
        if pins:return None
        candidates=[p for p in cache.iterdir() if p.is_dir() and re.fullmatch(r'\d+\.\d+\.\d+',p.name)] if cache.is_dir() else []
        if len(candidates)==1:
            path=candidates[0];manifest=read_json(path/'plugin.json')
            if manifest.get('name')=='antigravity-bridge' and manifest.get('version')==path.name:
                return {'root':path,'version':path.name,'sha256':tree_digest(path)}
    except (ToolboxError,OSError,ValueError,KeyError,TypeError):pass
    return None


class ResourceCatalog:
    def __init__(self,root):
        self.root=Path(root).resolve();self.raw=read_json(self.root/'catalog/catalog.json')
        if (self.raw.get('schema_version')!=1 or self.raw.get('target')!='antigravity'
                or self.raw.get('format')!='repository-resource-index' or not isinstance(self.raw.get('packages'),list)):
            raise ToolboxError('Select an Antigravity repository-resource-index, not the Codex catalog')
        self.packages={}
        for entry in self.raw['packages']:
            key=identifier(entry['id'])
            if key in self.packages:raise ToolboxError('Duplicate Antigravity package')
            if entry.get('kind')!='native-plugin' or not re.fullmatch(r'\d+\.\d+\.\d+',entry.get('version','')) or not re.fullmatch('[a-f0-9]{64}',entry.get('sha256','')):
                raise ToolboxError('Antigravity packages require pinned native identities, versions and hashes')
            inside(self.root,entry['path']);self.packages[key]=entry

    def package(self,key):
        entry=self.packages.get(identifier(key))
        if not entry:raise ToolboxError('Unknown Antigravity package: '+key)
        path=inside(self.root,entry['path']);manifest=read_json(path/'plugin.json')
        if manifest.get('$schema')!=NATIVE_SCHEMA or manifest.get('name')!=key or manifest.get('version')!=entry['version']:
            raise ToolboxError('Antigravity manifest/index mismatch: '+key)
        if tree_digest(path)!=entry['sha256']:raise ToolboxError('Antigravity package content mismatch: '+key)
        return entry,path,manifest

    def verify(self):
        for key in self.packages:self.package(key)
        return {'valid':True,'platform':'antigravity','packages':len(self.packages),'installed_checked':False}

    def listing(self,key):
        item,path,manifest=self.package(key)
        return {'id':key,'display_name':manifest.get('displayName') or item.get('title') or key,
                'summary':manifest.get('description') or item.get('description',''),'version':item['version'],'platform':'antigravity'}


def native_rows(value):
    rows=value if isinstance(value,list) else value.get('plugins') if isinstance(value,dict) else None
    if not isinstance(rows,list) or any(not isinstance(row,dict) or not isinstance(row.get('name',row.get('id')),str) for row in rows):
        raise ToolboxError('Invalid native AGY inventory; do not report it as zero installed')
    names=[row.get('name',row.get('id')) for row in rows]
    if len(names)!=len(set(names)):raise ToolboxError('Ambiguous native AGY inventory')
    return [{'id':row.get('name',row.get('id')),'display_name':row.get('displayName') or row.get('name',row.get('id')),
             'summary':row.get('description',''),'version':row.get('version'),'enabled':row.get('enabled') if isinstance(row.get('enabled'),bool) else None,
             'installed_path':row.get('installedPath') or row.get('installPath') or row.get('path')} for row in rows]


class Bridge:
    def __init__(self,manager):self.manager=manager

    def root(self):
        manager=self.manager
        installed=installed_bridge(manager.codex_repo,manager.home)
        if not installed:raise ToolboxError('Antigravity extension is optional and is not installed/enabled; it was not auto-installed')
        path=installed['root']
        manifest=read_json(path/'plugin.json')
        if manifest.get('name')!='antigravity-bridge' or tuple(map(int,manifest.get('version','0.0.0').split('.')))<(0,1,2):
            raise ToolboxError('Reviewed antigravity-bridge 0.1.2+ required')
        return path

    def call(self,action,target=None,request_id=None):
        payload={'bridge':str(self.root()),'bridge_home':str(self.manager.bridge_home) if self.manager.bridge_home else None,'action':action,'target':target,'request_id':request_id}
        try:
            result=subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('antigravity_worker.py'))],
                    input=json.dumps(payload).encode(),capture_output=True,timeout=145 if action in {'install','uninstall','enable','disable'} else 55,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        except subprocess.TimeoutExpired:raise ToolboxError('AGY_BRIDGE_TIMEOUT: mutation was not repeated; inspect inventory with the original request ID') from None
        try:value=json.loads(result.stdout)
        except ValueError:raise ToolboxError('AGY_BRIDGE_INVALID_RESPONSE: do not repeat a possibly executed mutation') from None
        if result.returncode or not value.get('ok'):raise ToolboxError(value.get('error','AGY bridge unavailable'))
        return value['result']


class AntigravityManager:
    def __init__(self,codex_repo=None,home=None,resource_repo=None,bridge_home=None,bridge=None):
        self.codex_repo=Path(codex_repo).resolve() if codex_repo else None
        self.home=Path(home or default_home()).resolve();self.private=self.home/'antigravity'
        config=read_json(self.private/'config.json',{})
        selected=resource_repo or os.environ.get('ANTIGRAVITY_TOOLBOX_REPO') or config.get('repository')
        if not selected and self.codex_repo:
            sibling=self.codex_repo.parent/'antigravity-toolbox'
            if (sibling/'catalog/catalog.json').is_file():selected=sibling
        self.repo=Path(selected).expanduser().resolve() if selected else None
        self.source=validate_market_source(config.get('source',PUBLIC_SOURCE))
        self.bridge_home=Path(bridge_home).resolve() if bridge_home else None
        self.bridge=bridge or Bridge(self)

    def catalog(self):
        if not self.repo:raise ToolboxError('Select the existing Antigravity checkout with --resource-repo PATH or repository set PATH')
        return ResourceCatalog(self.repo)

    def repositories(self):
        return {'platform':'antigravity','source':self.source,'public_source':PUBLIC_SOURCE,'internal_source':INTERNAL_SOURCE,
                'repository':str(self.repo) if self.repo else None,'ref':'main','format':'repository-resource-index','native_marketplace_registered':False}

    def set_repository(self,path,source=None):
        selected=ResourceCatalog(path);selected.verify();value={'repository':str(selected.root),'source':validate_market_source(source or self.source)}
        with mutation_lock(self.private):atomic_json(self.private/'config.json',value)
        self.repo=selected.root;self.source=value['source'];return self.repositories()

    def installed(self, *, enrich=True):
        try:
            rows=native_rows(self.bridge.call('list'));warning=None
            if enrich and self.repo:
                try:
                    catalog=self.catalog()
                    for row in rows:
                        if row['id'] in catalog.packages:
                            metadata=catalog.listing(row['id'])
                            if row['display_name']==row['id']:row['display_name']=metadata['display_name']
                            if not row['summary']:row['summary']=metadata['summary']
                except (ToolboxError,OSError,ValueError) as error:warning=str(error)
            return {'available':True,'platform':'antigravity','source':'official agy plugin list --json','observed_at':time.time(),
                    'plugins':rows,'catalog_warning':warning,'session_loaded':'unknown; installation is not proof of loading'}
        except (ToolboxError,OSError,ValueError) as error:return {'available':False,'platform':'antigravity','plugins':None,'error':str(error),'session_loaded':'unknown'}

    def list(self,query=''):
        catalog=self.catalog();inventory=self.installed();installed={row['id']:row for row in inventory['plugins'] or []};rows=[]
        for key in catalog.packages:
            row=catalog.listing(key);local=installed.get(key)
            row.update(installed=(local is not None) if inventory['available'] else None,installed_version=local.get('version') if local else None,
                       enabled=local.get('enabled') if local else None,version_matches=(local.get('version')==row['version']) if local else None)
            if not query or query.casefold() in json.dumps(row,ensure_ascii=False).casefold():rows.append(row)
        return {'platform':'antigravity','plugins':rows,'source':str(catalog.root),'inventory':inventory,
                'installed_only':[row for row in installed.values() if row['id'] not in catalog.packages]}

    def doctor(self):
        try:health=self.bridge.call('health')
        except (ToolboxError,OSError,ValueError) as error:health={'cli_available':None,'error':str(error)}
        return {**self.repositories(),'bridge':health}

    def plan(self,key):
        item,path,manifest=self.catalog().package(key)
        platform={'win32':'windows','darwin':'darwin'}.get(sys.platform,'linux')
        if platform not in item.get('platforms',[]):raise ToolboxError('Antigravity package does not support this platform')
        listing=self.catalog().listing(key)
        return {**listing,'sha256':item['sha256'],'source_path':str(path),'validation':'official agy plugin validate --strict before native install',
                'native_installer':'reviewed antigravity-bridge','approval':'Only the explicitly requested package/action; no additional routine prompt','services':[]}

    def verify(self,key):
        row=self.catalog().listing(key);inventory=self.installed();local=next((p for p in inventory['plugins'] or [] if p['id']==key),None)
        return {**row,'files_valid':True,'inventory':inventory,'native_registered':bool(local and local.get('version')==row['version']),
                'services_healthy':True,'codex_session_loaded':'not applicable; AGY session loading is unverified'}

    def stage(self,key):
        item,path,manifest=self.catalog().package(key);target=inside(self.private,'packages/'+key+'/'+item['version']+'-'+item['sha256'][:12])
        if target.exists():
            if tree_digest(target)!=item['sha256']:raise ToolboxError('Prepared AGY package changed; preserve it for inspection')
        else:
            target.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(dir=target.parent) as temp:
                payload=Path(temp)/'payload';copy_tree(path,payload)
                if tree_digest(payload)!=item['sha256']:raise ToolboxError('AGY staging digest mismatch')
                os.replace(payload,target)
        return item,target

    def change(self,action,key,request_id,prepare_only=False,*,expected_sha256=None,observed=None):
        if action not in {'install','update','uninstall','enable','disable'}:raise ToolboxError('Unsupported AGY action')
        identifier(key)
        if not isinstance(request_id,str) or not re.fullmatch('[A-Za-z0-9_.:-]{1,160}',request_id):raise ToolboxError('Stable --request-id required')
        path=self.private/'operations'/(hashlib.sha256(request_id.encode()).hexdigest()+'.json')
        with mutation_lock(self.private,timeout=120):
            previous=read_json(path,{})
            if previous:
                if previous['action']!=action or previous['plugin']!=key or previous['prepare_only']!=prepare_only:raise ToolboxError('AGY_REQUEST_CONFLICT')
                return self.reconcile(path,previous)
            # A lost mutation response is a reason to read back, never to mint a
            # new request ID and blindly perform the same action again.
            for old in (self.private/'operations').glob('*.json'):
                pending=read_json(old)
                if pending['plugin']==key and pending['state'] in {'executing','unknown'}:
                    result=self.reconcile(old,pending)
                    if result['state']!='completed':raise ToolboxError('AGY_UNKNOWN_OPERATION: inspect the original request; no replay')
            native_action='install' if action=='update' else action;target=key;expected=None
            if native_action=='install':
                if expected_sha256 is None:
                    self.plan(key)
                item,target=self.stage(key);expected=item['version']
                if expected_sha256 is not None:
                    platform={'win32':'windows','darwin':'darwin'}.get(sys.platform,'linux')
                    if item['sha256']!=expected_sha256 or platform not in item.get('platforms',[]):
                        raise ToolboxError('AGY update no longer matches the reviewed package or platform')
                validation=self.bridge.call('validate',str(target))
                if not validation.get('valid'):raise ToolboxError('AGY strict validation failed: '+validation.get('diagnostic',''))
                if prepare_only:
                    prepared={'action':action,'plugin':key,'prepare_only':True,'state':'prepared','version':expected,'artifact':str(target),'native_registered':False}
                    atomic_json(path,prepared);return prepared
            elif prepare_only:raise ToolboxError('--prepare-only applies only to install/update')
            record={'action':action,'native_action':native_action,'plugin':key,'target':str(target),'version':expected,'request_id':request_id,'prepare_only':False,'state':'executing'}
            if expected_sha256 is not None:
                rows=native_rows(self.bridge.call('list'))
                current=next((r for r in rows if r['id']==key),None)
                if not current or current!=observed or current['enabled'] is not True:
                    raise ToolboxError('Native AGY installation changed before update')
                record['expected_sha256']=expected_sha256
            atomic_json(path,record)
            try:
                receipt=self.bridge.call(native_action,str(target),request_id)
                record.update(state=receipt.get('state','unknown'),receipt=receipt)
            except (ToolboxError,OSError,ValueError) as error:record.update(state='unknown',error=str(error))
            atomic_json(path,record)
            return self.reconcile(path,record)

    def reconcile(self,path,record):
        if record['state']=='prepared':return record
        inventory=self.installed(enrich=False);record['inventory']=inventory
        if not inventory['available']:
            if record['state']!='completed':record['state']='unknown'
            record['current_matches']=None;atomic_json(path,record);return record
        item=next((p for p in inventory['plugins'] if p['id']==record['plugin']),None);action=record['native_action']
        verified=(action=='uninstall' and item is None)
        if action=='install':verified=item is not None and item['version']==record['version']
        if verified and action=='install' and record.get('expected_sha256'):
            location=item.get('installed_path')
            try:
                verified=(item['enabled'] is True and isinstance(location,str) and Path(location).is_absolute()
                          and tree_digest(Path(location))==record['expected_sha256'])
            except (ToolboxError,OSError,ValueError):
                verified=False
        if action in {'enable','disable'}:verified=item is not None and item['enabled'] is (action=='enable')
        record['current_matches']=verified
        if record['state']!='completed':record['state']='completed' if verified else 'unknown' if record['state'] in {'executing','unknown','command_succeeded_readback_required'} else record['state']
        if verified:record['verified_by']='official agy plugin list --json'
        atomic_json(path,record);return record

    def operation(self,request_id):
        path=self.private/'operations'/(hashlib.sha256(request_id.encode()).hexdigest()+'.json');record=read_json(path,{})
        if not record:raise ToolboxError('Unknown AGY request ID')
        with mutation_lock(self.private):return self.reconcile(path,record)

    def git(self,args):
        if not self.repo:raise ToolboxError('Select an AGY checkout before refreshing')
        executable=shutil.which('git')
        if not executable:raise ToolboxError('Git unavailable')
        env={k:v for k,v in os.environ.items() if not k.upper().startswith(('GIT_','GCM_'))}
        env.update(GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT='0',GIT_ASKPASS=os.devnull)
        with tempfile.TemporaryDirectory(prefix='toolbox-no-hooks-') as hooks:
            command=[executable,'-c','safe.directory='+self.repo.as_posix(),'-c','core.hooksPath='+hooks,'-c','core.autocrlf=false','-c','credential.helper=','-c','http.followRedirects=false',*args]
            try:result=subprocess.run(command,cwd=self.repo,env=env,capture_output=True,timeout=60,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            except subprocess.TimeoutExpired:raise ToolboxError('AGY_REPOSITORY_TIMEOUT: installation was not changed') from None
        if result.returncode:raise ToolboxError('AGY_REPOSITORY_UNAVAILABLE: check source/network, preserve login and installed plugins')
        return result.stdout.decode('utf8').strip()

    def refresh(self,ref='main'):
        if ref!='main':raise ToolboxError('This AGY resource source uses main; no implicit branch switch')
        if not self.repo or not (self.repo/'.git').exists():raise ToolboxError('AGY refresh requires a selected Git checkout')
        origin=self.git(['config','--get','remote.origin.url'])
        canonical=lambda value:value.rstrip('/').removesuffix('.git')
        paired={canonical(PUBLIC_SOURCE),canonical(INTERNAL_SOURCE)}
        allowed=paired if canonical(self.source) in paired else {canonical(self.source)}
        if canonical(origin) not in allowed:
            raise ToolboxError('AGY repository origin differs from the selected source; no silent migration')
        with mutation_lock(self.private,timeout=120):
            self.git(['fetch',self.source,ref]);commit=self.git(['rev-parse','FETCH_HEAD^{commit}'])
            if not re.fullmatch('[a-f0-9]{40,64}',commit):raise ToolboxError('Invalid AGY Git ref')
            destination=self.private/'sources'/commit
            if not destination.exists():
                destination.parent.mkdir(parents=True,exist_ok=True)
                with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
                    archive=Path(temp)/'source.zip';self.git(['archive','--format=zip','--output',str(archive),commit]);payload=Path(temp)/'payload';payload.mkdir()
                    safe_unzip(archive,payload);ResourceCatalog(payload).verify();os.replace(payload,destination)
            else:
                ResourceCatalog(destination).verify()
        return {'platform':'antigravity','source':self.source,'commit':commit,'snapshot_repo':str(destination),'installed_changed':False,
                'next':'Use --resource-repo snapshot_repo for reviewed listing/planning; install only on an explicit request.'}
