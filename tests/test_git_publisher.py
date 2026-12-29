"""Independent publisher: real local Git, encrypted login, synthetic data and recovery."""
from pathlib import Path
from contextlib import closing
import hashlib,importlib.util,io,json,os,sqlite3,subprocess,sys,tempfile,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];PLUGIN=ROOT/'plugins/git-publisher'
sys.path.insert(0,str(PLUGIN))
from publisher.state import Store,protect,digest
from publisher.remote import Client,Transport,git,origin
from publisher.engine import Engine
from publisher.policy import configure, status
from publisher.sanitize import build,findings,check_sqlite
from publisher.examples import create
from publisher.ui import save_login
spec=importlib.util.spec_from_file_location('git_publisher_entry',PLUGIN/'main.py');entry=importlib.util.module_from_spec(spec);spec.loader.exec_module(entry)

def write(path,text):path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(text.encode())

class FakeHost:
 def __init__(self,root):self.root=Path(root);self.repos={};self.creates=0;self.pushes=0;self.fail_before=set();self.fail_after=set()
 def client(self,account):
  host=self
  class API:
   origin=account['origin'];provider=account['provider']
   def identity(self):return account['login']
   def owned_repositories(self):return [{'id':number,'name':key[2],'owner':{'login':key[1]},'private':value['private'],'description':value.get('description','')} for number,(key,value) in enumerate(host.repos.items()) if key[0]==account['origin'] and key[1]==account['login']]
   def readme(self,owner,name):return 'Synthetic repository'
   def key(self,owner,name):return (account['origin'],owner,name)
   def repository(self,owner,name):return host.repos.get(self.key(owner,name))
   def git_url(self,owner,name):return account['origin']+'/'+owner+'/'+name+'.git'
   def create(self,owner,name,private,github_source=None):
    key=self.key(owner,name);host.creates+=1
    if key in host.repos:raise ValueError('DUPLICATE_CREATE')
    directory=host.root/str(len(host.repos));directory.mkdir(parents=True);git(directory,'init','--bare','--quiet')
    host.repos[key]={'private':private,'directory':str(directory),'description':'此为镜像站；GitHub 原站：'+github_source if account['provider']!='github' and github_source else ''}
   def mirror_notice(self,owner,name,source,metadata):
    if account['provider']=='github':return 'github-original'
    metadata['description']='此为镜像站；GitHub 原站：'+source;return 'description-and-readme'
  return API()
 def target(self,account,url):
  from urllib.parse import urlsplit
  owner,name=urlsplit(url).path.strip('/').removesuffix('.git').split('/')
  return self.repos[(account['origin'],owner,name)]['directory']
 def head(self,repo,account,url,branch):
  data=git(repo,'ls-remote','--heads',self.target(account,url),'refs/heads/'+branch).decode().strip();return data.split()[0] if data else None
 def dry_run(self,repo,account,url,branch,commit):
  git(repo,'push','--dry-run',self.target(account,url),commit+':refs/heads/'+branch)
 def push(self,repo,account,url,branch,commit):
  self.pushes+=1
  if account['origin'] in self.fail_before:raise ValueError('GIT_TIMEOUT: synthetic network loss before ref update')
  git(repo,'push',self.target(account,url),commit+':refs/heads/'+branch)
  if account['origin'] in self.fail_after:raise ValueError('GIT_TIMEOUT: synthetic lost successful response')

class GitTransportDiagnosticsTests(unittest.TestCase):
 def test_ref_failure_diagnostics_are_classified_and_never_disclose_stderr(self):
  account={'origin':'https://example.invalid','login':'demo','token':'synthetic-diagnostic-token'}
  url=account['origin']+'/demo/repo.git'
  samples={
   b'Could not resolve host':'DNS',b'CONNECT tunnel failed, response 407':'PROXY',
   b'schannel: SSL certificate problem':'TLS',b'The requested URL returned error: 401':'AUTHENTICATION',
   b'The requested URL returned error: 403':'PERMISSION',b'Connection timed out':'TIMEOUT',
   b'Recv failure: Connection was reset':'CONNECTION',b'HTTP/2 stream 1 was not closed cleanly':'PROTOCOL',
   b'The requested URL returned error: 503':'HTTP',b'arbitrary secret remote response':'UNCLASSIFIED'}
  with tempfile.TemporaryDirectory() as folder,patch('publisher.remote.shutil.which',return_value='git.exe'):
   for stderr, category in samples.items():
    with self.subTest(category=category),patch('publisher.remote.subprocess.run',return_value=subprocess.CompletedProcess([],128,b'',stderr+b' synthetic-diagnostic-token https://example.invalid/private-repo.git')) as child:
     with self.assertRaisesRegex(ValueError,rf'^GIT_FAILED: stage=ls-remote; category={category}; exit_code=128$'):
      Transport().head(folder,account,url,'main')
     self.assertEqual(child.call_count,1)
     self.assertEqual(child.call_args.kwargs['env']['LC_ALL'],'C')

 def test_ref_timeout_and_failed_push_keep_distinct_retry_guidance(self):
  account={'origin':'https://example.invalid','login':'demo','token':'synthetic-diagnostic-token'}
  url=account['origin']+'/demo/repo.git'
  transport=Transport()
  with tempfile.TemporaryDirectory() as folder,patch('publisher.remote.shutil.which',return_value='git.exe'),patch('publisher.remote.subprocess.run',side_effect=subprocess.TimeoutExpired(['synthetic-secret'],1)) as child:
   with self.assertRaisesRegex(ValueError,r'^GIT_TIMEOUT: stage=ls-remote; category=TIMEOUT$'):
    transport.head(folder,account,url,'main')
   with self.assertRaisesRegex(ValueError,r'^GIT_TIMEOUT: stage=push-dry-run; category=TIMEOUT$'):
    transport.dry_run(folder,account,url,'main','a'*40)
   with self.assertRaisesRegex(ValueError,'GIT_TIMEOUT: stage=push; category=TIMEOUT; read the target ref'):
    transport.push(folder,account,url,'main','a'*40)
   self.assertEqual(child.call_count,3)

@unittest.skipUnless(os.name=='nt','Current-user encrypted credentials require Windows')
class PublisherTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.project=self.root/'project';self.project.mkdir();write(self.project/'main.py','print("demo project")\n')
  self.home=self.root/'private';self.store=Store(self.home);self.accounts={}
  for name,provider,url in [('original','github','https://github.com'),('mirror','gogs','https://git.example.invalid')]:
   self.accounts[name]={'id':name,'provider':provider,'origin':url,'login':'demo-owner','token':'synthetic-'+name+'-credential-value'}
  self.store.save_accounts({'accounts':self.accounts,'active':{a['origin']:a['id'] for a in self.accounts.values()},'epoch':'fixture-epoch'})
  self.host=FakeHost(self.root/'remotes');self.engine=Engine(self.home,self.host.client,self.host)
  configure(self.home,['original','mirror'],configure(self.home,['original','mirror'])['confirmation_digest'])
 def tearDown(self):self.temp.cleanup()
 def enroll(self):return self.engine.enroll(str(self.project),'demo-project')
 def publish(self):
  self.enroll();plan=self.engine.prepare(str(self.project));return self.engine.execute(plan['operation_id'],plan['plan_hash'])
 def test_first_creation_requires_approval_then_all_platform_updates_are_automatic(self):
  self.enroll();plan=self.engine.prepare(str(self.project));self.assertTrue(plan['requires_confirmation']);self.assertEqual(self.host.creates,0)
  self.assertIs(plan['preview']['private'],False)
  with self.assertRaisesRegex(ValueError,'APPROVAL_REQUIRED'):self.engine.execute(plan['operation_id'])
  first=self.engine.execute(plan['operation_id'],plan['plan_hash']);self.assertEqual(first['state'],'published');self.assertEqual(self.host.creates,2)
  self.assertTrue(all(repo['private'] is False for repo in self.host.repos.values()))
  self.engine.execute(plan['operation_id'],plan['plan_hash']);self.assertEqual(self.host.pushes,2)
  write(self.project/'main.py','print("fixed")\n');updated=self.engine.sync(str(self.project));self.assertEqual(updated['state'],'published');self.assertFalse(updated['requires_confirmation']);self.assertEqual(self.host.creates,2)
  self.assertEqual(self.host.pushes,4);self.assertIn('sync_project',(self.project/'AGENTS.md').read_text())
  unchanged=self.engine.sync(str(self.project));self.assertEqual(unchanged['operation_id'],updated['operation_id']);self.assertEqual(self.host.pushes,4)
 def test_explicit_private_is_previewed_and_preserved_on_every_platform(self):
  self.engine.enroll(str(self.project),'demo-project',private=True)
  plan=self.engine.prepare(str(self.project));self.assertIs(plan['preview']['private'],True)
  with self.assertRaisesRegex(ValueError,'APPROVAL_REQUIRED'):self.engine.execute(plan['operation_id'])
  self.assertEqual(self.host.creates,0)
  result=self.engine.execute(plan['operation_id'],plan['plan_hash']);self.assertEqual(result['state'],'published')
  self.assertEqual(len(self.host.repos),2);self.assertTrue(all(repo['private'] is True for repo in self.host.repos.values()))
  write(self.project/'main.py','print("explicit private fix")\n')
  self.assertEqual(self.engine.sync(str(self.project))['state'],'published')
  self.assertTrue(all(repo['private'] is True for repo in self.host.repos.values()))
 def test_double_click_main_opens_settings_without_login_or_network(self):
  sys.path.insert(0,str(ROOT/'plugins/windows-cowork'))
  from cowork.tk_host import BackgroundTk
  from publisher.ui import gui
  observed=[]
  def finish(root):
   try:
    root.update_idletasks();observed.append(root.title())
    pending=[root];fields=[]
    while pending:
     widget=pending.pop();pending.extend(widget.winfo_children())
     if widget.winfo_class() in ('TEntry','TCombobox'):fields.append(widget)
    self.assertEqual(len(fields),6)
    self.assertTrue(all(widget.winfo_parent()==str(widget.grid_info()['in']) for widget in fields if widget.grid_info()),'Each visible login field must belong to the real form layout')
    self.assertEqual(sum(widget.winfo_class()=='TCombobox' for widget in fields),3)
    self.assertEqual(sum(widget.winfo_class()=='TEntry' and widget.cget('show')=='*' for widget in fields),1)
    # BackgroundTk uses the effective requested size when no explicit geometry
    # is set. The login form must grow with the real Windows font metrics.
    required=(root.winfo_reqwidth(),root.winfo_reqheight())
    size=root._explicit_size or required
    self.assertGreaterEqual(size[0],required[0]);self.assertGreaterEqual(size[1],required[1])
    scale=max(1.0,float(root.tk.call('tk','scaling'))/(96/72))
    self.assertLessEqual(size[0],560*scale);self.assertLessEqual(size[1],400*scale)
   finally:root.destroy()
  # Construct the real widgets without raw Tk's first-wrapper activation or
  # showing a test settings window on the user's input desktop.
  with patch.object(BackgroundTk,'mainloop',finish),patch('publisher.ui.Client',side_effect=AssertionError('Opening settings must not authenticate')):gui(self.home,root_factory=BackgroundTk)
  self.assertTrue(observed);self.assertIn('账号登录',observed[0])
 def test_live_schema_defaults_do_not_become_public_credentials(self):
  database=self.project/'app.db'
  with closing(sqlite3.connect(database)) as db:db.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, password TEXT DEFAULT 'private-default-secret')");db.commit()
  result=create(self.project,'app.db');schema=(self.project/result['example']/'schema.sql').read_text();self.assertNotIn('private-default-secret',schema);self.assertIn('DEFAULT NULL',schema)
 def test_live_wal_is_not_checkpointed_or_modified_for_example_generation(self):
  database=self.project/'busy.db';database.write_bytes(b'synthetic-db-snapshot');wal=Path(str(database)+'-wal');wal.write_bytes(b'synthetic-active-wal')
  with self.assertRaisesRegex(ValueError,'DATABASE_SNAPSHOT_REQUIRED'):create(self.project,'busy.db')
  self.assertEqual(wal.read_bytes(),b'synthetic-active-wal');self.assertFalse((self.project/'.git-publisher.json').exists())
 def test_mirrors_have_visible_original_notice_and_same_sanitized_code(self):
  result=self.publish();heads=[]
  for key,metadata in self.host.repos.items():
   head=git(metadata['directory'],'rev-parse','refs/heads/main').decode().strip();heads.append(head)
   readme=git(metadata['directory'],'show',head+':README.md').decode();self.assertIn('此为镜像站',readme);self.assertIn('https://github.com/demo-owner/demo-project',readme)
   if key[0]!='https://github.com':self.assertIn('此为镜像站',metadata['description']);self.assertIn('https://github.com/demo-owner/demo-project',metadata['description'])
  self.assertEqual(len(set(heads)),1)
 def test_explicit_single_platform_update_does_not_silently_skip_later_all_platform_sync(self):
  self.publish();write(self.project/'main.py','print("platform scoped fix")\n')
  result=self.engine.sync(str(self.project),['gogs']);self.assertEqual(result['state'],'published');self.assertEqual(self.host.pushes,3)
  result=self.engine.sync(str(self.project));self.assertEqual(result['state'],'published');self.assertEqual(self.host.pushes,5)
  targets=self.engine.project_status(str(self.project))['targets'];self.assertEqual(targets[0]['expected'],targets[1]['expected'])
 def test_scope_requires_real_initial_confirmation_and_ignores_new_login(self):
  self.store.home.joinpath('publication-platforms.json').unlink()
  with self.assertRaisesRegex(ValueError,'PUBLICATION_PLATFORMS_REQUIRED'):self.enroll()
  preview=configure(self.home,['original','mirror']);self.assertFalse(status(self.store)['configured'])
  with self.assertRaisesRegex(ValueError,'PLATFORM_CONFIRMATION_CHANGED'):configure(self.home,['original','mirror'],'wrong')
  configure(self.home,['original','mirror'],preview['confirmation_digest'])
  third={'id':'extra','provider':'gitea','origin':'https://extra.example.invalid','login':'demo-owner','token':'synthetic-extra-token'}
  saved=self.store.accounts();saved['accounts']['extra']=third;saved['active'][third['origin']]='extra';self.store.save_accounts(saved)
  self.enroll();self.assertEqual(len(self.engine.prepare(str(self.project))['preview']['targets']),2)
  configure(self.home,['original','mirror','extra'],configure(self.home,['original','mirror','extra'])['confirmation_digest'])
  with self.assertRaisesRegex(ValueError,'PROJECT_TARGETS_REQUIRED'):self.engine.prepare(str(self.project))
  self.engine.switch('extra',str(self.project));plan=self.engine.prepare(str(self.project))
  self.assertEqual(len(plan['preview']['targets']),3);self.assertEqual(self.engine.execute(plan['operation_id'],plan['plan_hash'])['state'],'published')
  self.assertEqual(self.host.pushes,3)
 def test_confirmed_gogs_only_publishes_without_inventing_github_url(self):
  configure(self.home,['mirror'],configure(self.home,['mirror'])['confirmation_digest'])
  plan=self.publish();self.assertEqual(plan['state'],'published');self.assertEqual(self.host.pushes,1)
  self.assertIsNone(plan['preview']['github_source'])
 def test_old_subset_readback_reconciles_without_skipping_any_default_target(self):
  self.publish();write(self.project/'main.py','print("next version")')
  original=self.host.head;fail=[False]
  def head(repo,account,url,branch):
   if fail[0] and account['provider']=='github':raise ValueError('GIT_TIMEOUT')
   return original(repo,account,url,branch)
  push=self.host.push
  def push_and_lose_readback(repo,account,url,branch,commit):
   push(repo,account,url,branch,commit);fail[0]=True
  with patch.object(self.host,'head',side_effect=head),patch.object(self.host,'push',side_effect=push_and_lose_readback):
   first=self.engine.sync(str(self.project),['github'])
   self.assertEqual(first['state'],'unknown')
  result=self.engine.sync(str(self.project))
  self.assertEqual(result['state'],'published');self.assertEqual(len(result['preview']['targets']),2)
  self.assertEqual(len(set(t['expected'] for t in self.engine.project_status(str(self.project))['targets'])),1)
 def test_pending_multi_platform_plan_does_not_override_explicit_subset(self):
  self.host.fail_before.add('https://git.example.invalid');first=self.publish();self.assertEqual(first['state'],'partial')
  self.host.fail_before.clear();before=self.host.pushes
  result=self.engine.sync(str(self.project),['github']);self.assertEqual(result['state'],'pending_scope_conflict');self.assertEqual(self.host.pushes,before)
  configure(self.home,['original'],configure(self.home,['original'])['confirmation_digest'])
  with self.assertRaisesRegex(ValueError,'PENDING_SCOPE_CONFLICT'):self.engine.resume(first['operation_id'])
  self.assertEqual(before,self.host.pushes)
 def test_live_sqlite_needs_runnable_synthetic_replacement_and_original_is_preserved(self):
  database=self.project/'data/app.db';database.parent.mkdir()
  with closing(sqlite3.connect(database)) as db:
   db.execute('CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT NOT NULL, password TEXT, email TEXT)');db.execute('INSERT INTO users VALUES(1,?,?,?)',('private-person','private-password','private@example.invalid'));db.commit()
  before=database.read_bytes();self.enroll()
  with self.assertRaisesRegex(ValueError,'DATABASE_EXAMPLE_REQUIRED'):self.engine.prepare(str(self.project))
  result=create(self.project,'data/app.db');self.assertTrue(result['synthetic_only']);self.assertEqual(database.read_bytes(),before)
  self.assertNotIn('private-person',(self.project/result['example']/'seed.sql').read_text())
  demo=self.project/result['example'];process=subprocess.run([sys.executable,'-B',str(demo/'main.py')],cwd=self.root,capture_output=True,timeout=20);self.assertEqual(process.returncode,0,process.stderr)
  with closing(sqlite3.connect(demo/'demo.sqlite3')) as db:self.assertEqual(db.execute('SELECT username FROM users').fetchone()[0],'demo-username')
  # The generated demonstration DB is covered by the same example declaration.
  plan=self.engine.prepare(str(self.project));self.assertEqual(plan['state'],'prepared');self.assertNotIn('data/app.db',self.engine.plan(plan['operation_id'])['manifest']);self.assertEqual(database.read_bytes(),before)
 def test_lost_local_commit_receipt_is_repaired_without_forking_history(self):
  self.enroll();preview=self.engine.prepare(str(self.project));plan=self.engine.plan(preview['operation_id']);commit=self.engine.commit(plan)
  registry=self.engine.registry();registry['projects'][plan['project_id']]['last_commit']=None;self.store.save('projects',registry)
  self.assertEqual(self.engine.commit(plan),commit);self.assertEqual(self.engine.registry()['projects'][plan['project_id']]['last_commit'],commit)
 def test_old_git_history_and_environment_never_enter_publication(self):
  secret='private-historical-password';write(self.project/'.env','PASSWORD='+secret+'\nDATABASE_URL=private-connection\n')
  git(self.project,'init','--quiet');git(self.project,'add','--','.env','main.py');git(self.project,'-c','user.name=Demo','-c','user.email=demo@example.invalid','commit','--quiet','-m','private history')
  result=self.publish();metadata=next(iter(self.host.repos.values()));directory=metadata['directory'];head=git(directory,'rev-parse','main').decode().strip()
  self.assertEqual(git(directory,'rev-list','--count','main').strip(),b'1');names=git(directory,'ls-tree','-r','--name-only',head).decode().splitlines();self.assertNotIn('.env',names);self.assertIn('.env.example',names)
  for name in names:self.assertNotIn(secret.encode(),git(directory,'show',head+':'+name))
  self.assertTrue((self.project/'.env').exists())
 def test_secret_source_and_tampered_export_fail_before_network_mutation(self):
  self.enroll();write(self.project/'config.py','password = "private-hardcoded-value"\n')
  plan=self.engine.prepare(str(self.project));self.assertFalse(plan['safe']);self.assertNotIn('private-hardcoded-value',json.dumps(plan));self.assertEqual(self.host.creates,0)
  (self.project/'config.py').unlink();plan=self.engine.prepare(str(self.project));write(self.home/'exports'/plan['operation_id']/'main.py','print("tampered")\n')
  with self.assertRaisesRegex(ValueError,'EXPORT_CHANGED'):self.engine.execute(plan['operation_id'],plan['plan_hash'])
  self.assertEqual(self.host.creates,0)
 def test_partial_network_failure_resumes_same_commit_without_duplicate_creation(self):
  self.host.fail_before.add('https://git.example.invalid');first=self.publish();self.assertEqual(first['state'],'partial');self.assertEqual(self.host.creates,2)
  before=self.engine.plan(first['operation_id'])['commit'];self.host.fail_before.clear();second=self.engine.sync(str(self.project));self.assertEqual(second['state'],'published');self.assertEqual(self.host.creates,2);self.assertEqual(self.engine.plan(first['operation_id'])['commit'],before)
 def test_lost_successful_push_response_is_read_back_not_pushed_again(self):
  self.host.fail_after.add('https://git.example.invalid');result=self.publish();self.assertEqual(result['state'],'published');self.assertEqual(self.host.pushes,2)
  self.engine.status(result['operation_id']);self.assertEqual(self.host.pushes,2)
 def test_concurrent_duplicate_approval_does_not_create_or_push_twice(self):
  from concurrent.futures import ThreadPoolExecutor
  self.enroll();plan=self.engine.prepare(str(self.project))
  def run():
   try:return self.engine.execute(plan['operation_id'],plan['plan_hash'])['state']
   except ValueError as error:return str(error).split(':')[0]
  with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda unused:run(),range(2)))
  self.assertIn('published',results);self.assertEqual(self.host.creates,2);self.assertEqual(self.host.pushes,2)
 def test_external_commits_block_update_without_force(self):
  self.publish();metadata=list(self.host.repos.values())[0];directory=metadata['directory'];parent=git(directory,'rev-parse','main').decode().strip();tree=git(directory,'rev-parse',parent+'^{tree}').decode().strip()
  other=git(directory,'-c','user.name=Demo','-c','user.email=demo@example.invalid','commit-tree',tree,'-p',parent,'-m','External change').decode().strip();git(directory,'update-ref','refs/heads/main',other)
  write(self.project/'main.py','print("fix")\n')
  with self.assertRaisesRegex(ValueError,'REMOTE_DIVERGED'):self.engine.sync(str(self.project))
  self.assertEqual(self.host.pushes,2)
 def test_switch_preserves_other_accounts_and_repository_owner_but_invalidates_preview(self):
  self.enroll();plan=self.engine.prepare(str(self.project));value=self.store.accounts();value['accounts']['alternate']={**self.accounts['original'],'id':'alternate','login':'demo-second'};self.store.save_accounts(value)
  self.engine.switch('alternate',str(self.project));self.assertEqual(len(self.store.accounts()['accounts']),3)
  target=next(t for t in self.engine.project_status(str(self.project))['targets'] if t['origin']=='https://github.com');self.assertEqual(target['owner'],'demo-owner');self.assertEqual(target['account_id'],'alternate')
  with self.assertRaisesRegex(ValueError,'ACCOUNT_CHANGED'):self.engine.execute(plan['operation_id'],plan['plan_hash'])
  self.assertEqual(self.host.creates,0)
 def test_credentials_are_encrypted_and_login_failure_never_replaces_them(self):
  data=(self.home/'accounts.dpapi').read_bytes();self.assertNotIn(self.accounts['original']['token'].encode(),data)
  with patch('publisher.ui.Client') as api:
   api.return_value.identity.side_effect=ValueError('API_UNAVAILABLE')
   with self.assertRaises(ValueError):save_login(self.home,'github','https://github.com','synthetic-new-token')
  self.assertEqual((self.home/'accounts.dpapi').read_bytes(),data);self.assertNotIn('token',json.dumps(self.store.list_accounts()))
 def test_mcp_discovery_and_health_need_no_connector_credential_or_state_write(self):
  home=self.root/'unconfigured';messages=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{}},{'jsonrpc':'2.0','id':2,'method':'tools/list'},{'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'health','arguments':{}}}]
  result=subprocess.run([sys.executable,'-B',str(PLUGIN/'main.py'),'--home',str(home),'--stdio'],input='\n'.join(json.dumps(x) for x in messages)+'\n',text=True,capture_output=True,timeout=20)
  self.assertEqual(result.returncode,0,result.stderr);responses=[json.loads(line) for line in result.stdout.splitlines()];self.assertTrue({'health','search_github','prepare_forge_action','pull_requests'}.issubset({t['name'] for t in responses[1]['result']['tools']}))
  health=json.loads(responses[2]['result']['content'][0]['text']);self.assertFalse(health['openai_github_required']);self.assertFalse(health['browser_publication_fallback']);self.assertFalse(home.exists())

@unittest.skipUnless(os.name=='nt','Current-user encrypted credentials require Windows')
class MarketplacePublicationTests(unittest.TestCase):
 def setUp(self):
  from publisher.marketplace import ORIGIN,SOURCE
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.repo=self.root/'market';self.repo.mkdir()
  self.home=self.root/'private';self.store=Store(self.home);self.host=FakeHost(self.root/'remotes')
  self.accounts={
   'dogs':{'id':'dogs','provider':'gogs','origin':ORIGIN,'login':'zhang-yj','token':'synthetic-dogs-credential'},
   'github':{'id':'github','provider':'github','origin':'https://github.com','login':'zhang-yj-tj','token':'synthetic-github-credential'},
   'extra':{'id':'extra','provider':'gitea','origin':'https://extra.example.invalid','login':'demo-owner','token':'synthetic-extra-credential'}}
  self.store.save_accounts({'accounts':self.accounts,'active':{a['origin']:a['id'] for a in self.accounts.values()},'epoch':'market-fixture'})
  self.confirm(['dogs','github'])
  git(self.repo,'init','--quiet','-b','main');git(self.repo,'remote','add','origin',SOURCE)
  write(self.repo/'catalog/catalog.json',json.dumps({'marketplace':'codex-toolbox','marketplace_source':SOURCE}));write(self.repo/'README.md','# Fixture')
  self.before=self.commit('Initial synthetic market')
  self.urls={}
  for ident,account in self.accounts.items():
   client=self.host.client(account);name='codex-toolbox' if ident!='extra' else 'existing-market'
   client.create(account['login'],name,False);url=client.git_url(account['login'],name);self.urls[ident]=url
   self.host.push(self.repo,account,url,'main',self.before)
  self.head=self.commit('Synthetic new release','print("synthetic market update")')
  # Old marketplace already current in Gogs; GitHub still needs its update.
  self.host.push(self.repo,self.accounts['dogs'],self.urls['dogs'],'main',self.head)
 def tearDown(self):self.temp.cleanup()
 def confirm(self,ids):configure(self.home,ids,configure(self.home,ids)['confirmation_digest'])
 def commit(self,message,source=None):
  if source:write(self.repo/'main.py',source)
  git(self.repo,'add','--all');git(self.repo,'-c','user.name=Demo','-c','user.email=demo@example.invalid','commit','--quiet','-m',message)
  return git(self.repo,'rev-parse','HEAD').decode().strip()
 def publish(self,platforms=None):
  from publisher.marketplace import publish
  return publish(self.repo,self.home,platforms,self.host.client,self.host)
 def test_protocol_parser_publishes_to_local_git_but_an_assignment_stops_both_updates(self):
  field='password'+'='
  parser=f"def read_field(row):\n    if row.startswith({field!r}): return row.partition('=')[2]\n"
  safe=self.commit('Read only the protocol field',parser)
  report=self.publish()
  self.assertTrue(report['published'])
  self.assertEqual([r['remote_head'] for r in report['results'].values()],[safe,safe])
  before=self.host.pushes
  sample=hashlib.sha256(b'private scanner test payload').hexdigest()[:20]
  self.commit('Refuse embedded credential',parser+f"if row.startswith({field!r}): password = {sample!r}\n")
  with self.assertRaisesRegex(ValueError,'MARKETPLACE_SCAN_REVIEW_REQUIRED: .*literal-password'):
   self.publish()
  self.assertEqual(self.host.pushes,before)
  for name in ('dogs','github'):
   self.assertEqual(self.host.head(self.repo,self.accounts[name],self.urls[name],'main'),safe)
 def test_existing_current_gogs_does_not_skip_github_and_repeat_is_noop(self):
  before=self.host.pushes;result=self.publish()
  self.assertTrue(result['published']);self.assertEqual(self.host.pushes,before+1)
  self.assertEqual(len(result['results']),2);self.assertTrue(all(r['remote_head']==self.head for r in result['results'].values()))
  self.assertFalse(self.publish()['changed']);self.assertEqual(self.host.pushes,before+1)
 def test_partial_keeps_exact_frozen_commit_and_explicit_scope_never_expands(self):
  # Make a new update with both destinations initially behind.
  self.publish();head=self.commit('Next release','print("next")')
  self.host.fail_before.add('https://github.com')
  result=self.publish();self.assertEqual(result['state'],'partial')
  self.host.fail_before.clear();next_head=self.commit('Later release','print("later")')
  before=self.host.pushes;self.assertEqual(self.publish(['github'])['state'],'pending_scope_conflict');self.assertEqual(self.host.pushes,before)
  recovered=self.publish();self.assertTrue(recovered['published']);self.assertEqual(recovered['commit'],head);self.assertTrue(recovered['pending_new_commit'])
  self.assertEqual(self.publish()['commit'],next_head)
 def test_third_platform_requires_explicit_binding_and_subset_is_preserved(self):
  from publisher.marketplace import bind
  self.confirm(['dogs','github','extra']);before=self.host.pushes
  with self.assertRaisesRegex(ValueError,'MARKETPLACE_TARGET_REQUIRED'):self.publish()
  self.assertEqual(before,self.host.pushes)
  kwargs={'repository_root':self.repo,'account_id':'extra','owner':'demo-owner','repository':'existing-market','home':self.home,'client_factory':self.host.client,'transport':self.host}
  preview=bind(**kwargs);self.assertFalse(preview['bound'])
  self.assertTrue(bind(**kwargs,confirmation_digest=preview['confirmation_digest'])['bound'])
  self.assertEqual(len(self.publish()['results']),3)
  self.commit('Scoped release','print("scope")');before=self.host.pushes
  self.assertEqual(list(self.publish(['gitea'])['results']),['https://extra.example.invalid']);self.assertEqual(self.host.pushes,before+1)
 def test_secret_history_or_renamed_runtime_file_blocks_before_write(self):
  # Reuse a blob already present on both remotes under a forbidden path.
  (self.repo/'.env').write_bytes((self.repo/'README.md').read_bytes());self.commit('Bad path')
  before=self.host.pushes
  with self.assertRaisesRegex(ValueError,'SENSITIVE_PATH'):self.publish()
  self.assertEqual(before,self.host.pushes)
 def test_commit_message_is_scanned_even_without_new_blob(self):
  git(self.repo,'-c','user.name=Demo','-c','user.email=demo@example.invalid','commit','--allow-empty','--quiet','-m','password=fixture-no-secret')
  before=self.host.pushes
  # Use an actual known synthetic credential in the message.
  git(self.repo,'-c','user.name=Demo','-c','user.email=demo@example.invalid','commit','--allow-empty','--quiet','-m',self.accounts['github']['token'])
  with self.assertRaisesRegex(ValueError,'COMMIT_MESSAGE_REVIEW_REQUIRED'):self.publish()
  self.assertEqual(before,self.host.pushes)


class ScannerTests(unittest.TestCase):
 def test_python_protocol_field_check_does_not_mask_actual_secrets(self):
  field='password'+'='
  check=f"if row.startswith({field!r}): "
  code=check+"value = 'ordinary text'"
  self.assertFalse(findings(code,'module.py'))
  # Generate the negative fixture at runtime. Do not ship a hard-coded
  # credential assignment that trips the repository's own source review.
  sample=hashlib.sha256(b'local scanner regression fixture').hexdigest()[:16]
  for source,kind in (
      (f"password = {sample!r}",'literal-password'),
      (check+f"password = {sample!r}",'literal-password'),
      (f"data = '{field}{json.dumps(sample)}'",'literal-password'),
      (check+f"token = {sample!r}",'literal-token'),
      (f"row.startswith({field!r} + {sample!r})",'literal-password'),
      (f"row.startswith({field!r} {sample!r})",'literal-password'),
      (f"row.startswith({field!r}) and use({{'password': {sample!r}}})",'literal-password'),
      (f"row.startswith({field!r}) and obj.password == 'token={json.dumps(sample)}'",'literal-token'),
      ("# "+code,'literal-password'),
      ("data = "+json.dumps(code),'literal-password'),
      (code+"\n(", 'literal-password'),
  ):
   with self.subTest(source=source): self.assertEqual(findings(source,'module.py')[0]['kinds'],[kind])
  for filename in ('module.txt','script.js','config.yml','message','config.json','example.go'):
   self.assertTrue(findings(code,filename))
  self.assertIn('saved-account-secret',findings(code,'module.py',['ordinary text'])[0]['kinds'])
  self.assertIn('access-token',findings(check+"x = 'ghp_"+'a'*25+"'",'module.py')[0]['kinds'])
 def test_python_protocol_delimiters_are_token_scoped(self):
  for key in ('password','api_key','token','Authorization','client-secret','username'):
   for method in ('startswith','endswith','removeprefix','removesuffix','partition','rpartition','split','rsplit'):
    marker=key+'='
    parser=f"parsed = row.{method}( {marker!r} ) or 'fallback'"
    with self.subTest(method=method,key=key):
     self.assertFalse(findings(parser,'adapter.py'))
     self.assertFalse(findings(parser,'adapter.pyi'))
  first='token'+'='
  second='password'+'='
  multiple=f"if row.startswith({first!r}) or row.startswith({second!r}): return_value = 'ordinary'"
  self.assertFalse(findings(multiple,'multi.py'))
  numeric=123456
  self.assertTrue(findings(f"if row.startswith({first!r}): token = {numeric}",'multi.py'))
 def test_protocol_checks_do_not_change_other_source_formats_or_assignments(self):
  from publisher.sanitize import TEXT_SUFFIXES
  field='password'+'='
  parser=f"if row.startswith({field!r}): value = 'ordinary text'"
  sample=hashlib.sha256(b'local text suffix assessment').hexdigest()[:18]
  for suffix in TEXT_SUFFIXES:
   with self.subTest(suffix=suffix):
    path='example'+suffix
    self.assertEqual(bool(findings(parser,path)), suffix not in ('.py','.pyi'))
    self.assertEqual(findings(f"password = {sample!r}",path)[0]['kinds'],['literal-password'])
    self.assertIn('saved-account-secret',findings(parser,path,['ordinary text'])[0]['kinds'])
 def test_git_credentials_use_only_scoped_ephemeral_environment(self):
  account={'origin':'https://github.com','login':'demo-owner','token':'synthetic-only-credential'}
  with tempfile.TemporaryDirectory() as temporary,patch('publisher.remote.subprocess.run',return_value=subprocess.CompletedProcess([],0,b'',b'')) as run:
   git(temporary,'ls-remote','https://github.com/demo-owner/project.git',account=account,remote='https://github.com/demo-owner/project.git')
   args=run.call_args;self.assertNotIn(account['token'],repr(args.args));self.assertIn('GIT_CONFIG_COUNT',args.kwargs['env']);self.assertEqual(args.kwargs['env']['GIT_TERMINAL_PROMPT'],'0')
 def test_credential_patterns_do_not_echo_values(self):
  for text in ['DB_PASSWORD=RealPrivateValue','GOGS_TOKEN=RealPrivateValue','username="private-user"','token="private-token-value"','url="https://user:private@host/path"','key="-----BEGIN PRIVATE KEY-----"']:
   with self.subTest(text=text):self.assertTrue(findings(text,'config.txt'));self.assertNotIn('RealPrivateValue',json.dumps(findings(text,'config.txt')))
  self.assertFalse(findings('password="${DB_PASSWORD}"\nusername="demo-user"','config.py'))
 def test_unknown_binary_and_links_are_not_silently_uploaded(self):
  with tempfile.TemporaryDirectory() as temporary:
   root=Path(temporary)/'project';root.mkdir();(root/'picture.png').write_bytes(b'\x89PNG\x00private')
   with self.assertRaisesRegex(ValueError,'UNINSPECTABLE'):build(root,Path(temporary)/'export')
 def test_sql_fixture_cannot_attach_or_read_external_files(self):
  with self.assertRaises(ValueError):check_sqlite('CREATE TABLE demo(id INTEGER);',"ATTACH DATABASE 'private.db' AS source;INSERT INTO demo VALUES(1);")
  check_sqlite('CREATE TABLE demo(id INTEGER PRIMARY KEY);','INSERT INTO demo VALUES(1);')
 def test_redirect_cannot_forward_token(self):
  from publisher.remote import NoRedirect
  with self.assertRaisesRegex(ValueError,'REDIRECT_REFUSED'):NoRedirect().redirect_request(None,None,307,'redirect',{},'https://outside.invalid')
 def test_provider_adapter_uses_own_token_api_and_mirror_description(self):
  api=Client({'provider':'gogs','origin':'https://git.example.invalid','login':'demo-owner','token':'synthetic-token'})
  with patch.object(api,'request',return_value={}) as request:
   api.create('demo-owner','sample',False,'https://github.com/demo-owner/sample')
   self.assertEqual(request.call_args.args[0],'/user/repos');self.assertIn('此为镜像站',request.call_args.args[1]['description'])
  with self.assertRaises(ValueError):origin('https://user:password@host')
 def test_create_payload_defaults_public_and_honors_explicit_private_on_all_providers(self):
  for provider in ['github','gogs','gitea']:
   api=Client({'provider':provider,'origin':'https://git.example.invalid','login':'demo-owner','token':'synthetic-token'})
   with self.subTest(provider=provider),patch.object(api,'request',return_value={}) as request:
    api.create('demo-owner','sample')
    self.assertIs(request.call_args.args[1]['private'],False)
    api.create('demo-owner','sample',private=True)
    self.assertIs(request.call_args.args[1]['private'],True)
    before=request.call_count
    with self.assertRaises(ValueError):api.create('demo-owner','sample',private='false')
    self.assertEqual(request.call_count,before)
