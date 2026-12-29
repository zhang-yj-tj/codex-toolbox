"""Standalone GitHub operations, duplicate repository checks and importer routing."""
from pathlib import Path
import base64
from unittest.mock import patch
import copy,importlib.util,io,json,os,subprocess,sys,tempfile,unittest
from urllib.parse import urlsplit,parse_qs
from urllib.error import HTTPError

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env
ROOT=Path(__file__).resolve().parents[1];PLUGIN=ROOT/'plugins/git-publisher';sys.path.insert(0,str(PLUGIN))
sys.path.insert(0,str(ROOT/'plugins/toolbox-manager'))
from publisher.forge import Forge
from publisher.remote import Client,git
from publisher.state import Store
from publisher.repositories import audit,fingerprint
sys.path.insert(0,str(ROOT/'plugins/plugin-importer'))
import publisher_bridge
from test_git_publisher import FakeHost,write

PROOF={'passed':True,'original_reproduction':'Synthetic issue reproduced before patch','after_fix':'Original isolated fixture passes after patch','method':'isolated integration replay'}

class API:
 def __init__(self):
  self.provider='github';self.origin='https://github.com';self.issues={};self.prs={};self.comments={};self.reviews={};self.refs={};self.releases={};self.writes=0;self.drop=False;self.attempt=1
 def pages(self,path,query=None,max_pages=100):
  if path.endswith('/reviews'):return copy.deepcopy(self.reviews.get(int(path.split('/')[-2]),[]))
  if path.endswith('/comments'):return copy.deepcopy(self.comments.get(int(path.split('/')[-2]),[]))
  if path.endswith('/issues'):return copy.deepcopy(list(self.issues.values()))
  if path.endswith('/pulls'):return copy.deepcopy(list(self.prs.values()))
  raise AssertionError(path)
 def request(self,path,body=None,missing=False,method=None,**kwargs):
  method=method or ('POST' if body is not None else 'GET');base='/repos/demo-owner/example'
  if method=='GET':
   if '/issues/' in path:return copy.deepcopy(self.issues[int(path.rsplit('/',1)[1])])
   if '/pulls/' in path:return copy.deepcopy(self.prs[int(path.rsplit('/',1)[1])])
   if '/git/ref/heads/' in path:return self.refs.get(path.rsplit('/',1)[1])
   if '/releases/tags/' in path:return self.releases.get(path.rsplit('/',1)[1])
   if '/releases/' in path:return next((v for v in self.releases.values() if v['id']==int(path.rsplit('/',1)[1])),None)
   if '/actions/runs/' in path:return {'run_attempt':self.attempt,'conclusion':None}
   raise AssertionError(path)
  self.writes+=1
  if path==base+'/issues':
   number=len(self.issues)+1;value={'number':number,'state':'open','labels':[],'assignees':[],**body};self.issues[number]=value
  elif path.endswith('/comments'):
   number=int(path.split('/')[-2]);value={'id':self.writes,**body};self.comments.setdefault(number,[]).append(value)
  elif '/issues/' in path:
   value=self.issues[int(path.rsplit('/',1)[1])];value.update(body)
   if 'labels' in body:value['labels']=[{'name':name} for name in body['labels']]
  elif path==base+'/pulls':
   number=len(self.prs)+1;value={**body,'number':number,'state':'open','head':{'sha':'a'*40},'mergeable':True,'merged':False};self.prs[number]=value
  elif path.endswith('/reviews'):
   number=int(path.split('/')[-2]);value={'id':self.writes,**body};self.reviews.setdefault(number,[]).append(value)
  elif path.endswith('/merge'):
   number=int(path.split('/')[-2]);value=self.prs[number]
   if value['head']['sha']!=body['sha']:raise ValueError('PR_HEAD_CHANGED')
   value.update(merged=True,state='closed',merge_commit_sha='b'*40)
  elif '/pulls/' in path:value=self.prs[int(path.rsplit('/',1)[1])];value.update(body)
  elif path.endswith('/git/refs'):
   key=body['ref'].removeprefix('refs/heads/');value={'object':{'sha':body['sha']}};self.refs[key]=value
  elif path.endswith('/releases'):
   value={'id':self.writes,**body};self.releases[body['tag_name']]=value
  elif path.endswith('/rerun'):self.attempt+=1;value={}
  else:raise AssertionError(path)
  if self.drop:raise ValueError('API_UNAVAILABLE: synthetic lost response')
  return copy.deepcopy(value)

@unittest.skipUnless(os.name=='nt','Windows encrypted action journal')
class ForgeTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.home=Path(self.temp.name)/'private';self.api=API();self.account={'id':'github','provider':'github','origin':'https://github.com','login':'demo-owner','token':'synthetic-credential'}
  Store(self.home).save_accounts({'accounts':{'github':self.account},'active':{'https://github.com':'github'},'epoch':'fixture'})
  self.forge=Forge(self.home,lambda account:self.api)
 def tearDown(self):self.temp.cleanup()
 def prepare(self,kind,payload,request_id='fixture'):
  return self.forge.prepare('github','demo-owner','example',kind,payload,request_id,'Authorized synthetic integration task')
 def execute(self,kind,payload,request_id='fixture'):
  plan=self.prepare(kind,payload,request_id);return self.forge.execute(plan['operation_id'])
 def test_shared_gogs_issue_read_uses_native_transport_and_refuses_other_repositories(self):
  from publisher.legacy import ORIGIN,USERNAME
  account={'id':'shared','provider':'gogs','origin':ORIGIN,'login':USERNAME,'token':'synthetic-only','credential_source':'plugin-importer-gogs'}
  store=Store(self.home);store.save_accounts({'accounts':{'shared':account},'active':{ORIGIN:'shared'},'epoch':'fixture'})
  forge=Forge(self.home)
  # Store.account resolves the legacy shared-login reference on every call.
  # Patch the credential boundary as well as the transport, so this fixture
  # never opens the developer's DPAPI receipt or depends on an existing login.
  with patch('publisher.legacy.password',return_value='synthetic-only') as password,patch('publisher.legacy.verify') as verify,patch('publisher.native_gogs.Gogs') as native:
   native.return_value.list_issues.return_value=[{'number':2,'state':'open'}]
   native.return_value.read_issue.return_value={'number':2,'state':'open','body':'fixture','comments':['later observation']}
   self.assertEqual(forge.dispatch('list_issues',{'account_id':'shared','owner':USERNAME,'repository':'codex-toolbox','state':'all'}),[{'number':2,'state':'open'}])
   value=forge.dispatch('read_issue',{'account_id':'shared','owner':USERNAME,'repository':'codex-toolbox','number':2})
   self.assertEqual(value['comments'],[{'body':'later observation'}]);self.assertEqual(value['transport'],'gogs-native')
   with self.assertRaisesRegex(ValueError,'API_TOKEN_REQUIRED'):forge.dispatch('list_issues',{'account_id':'shared','owner':'other','repository':'unrelated'})
   native.return_value.list_issues.assert_called_once_with('all')
   self.assertEqual(password.call_count,3)
   self.assertEqual(verify.call_count,2)
   native.assert_called_with('synthetic-only')
 def test_legacy_token_only_api_rejection_never_claims_saved_password_expired(self):
  from publisher.legacy import ORIGIN,USERNAME
  account={'provider':'gogs','origin':ORIGIN,'login':USERNAME,'token':'synthetic-only','credential_source':'plugin-importer-gogs'}
  with patch('publisher.remote.urllib.request.build_opener') as opener:
   opener.return_value.open.side_effect=HTTPError(ORIGIN,401,'token required',{},None)
   with self.assertRaisesRegex(ValueError,'API_TOKEN_REQUIRED'):Client(account).request('/user')
   request=opener.return_value.open.call_args.args[0];self.assertFalse(request.has_header('Authorization'))
   with self.assertRaisesRegex(ValueError,'AUTH_EXPIRED'):Client({**account,'credential_source':'native-token'}).request('/user')
 def test_issue_auto_create_edit_supplement_and_verified_close_no_manual_gate(self):
  opened=self.execute('issue_create',{'title':'Synthetic error','body':'Detailed steps, expected and observed result'});self.assertEqual(opened['state'],'completed')
  self.assertEqual(self.execute('issue_update',{'number':1,'body':'Reproduced via the isolated fixture; confirmed cause and patch plan','labels':['bug']})['state'],'completed')
  self.assertEqual(self.execute('issue_comment',{'number':1,'body':'Additional reproducible observations'})['state'],'completed')
  with self.assertRaisesRegex(ValueError,'FIX_NOT_VERIFIED'):self.prepare('issue_close',{'number':1,'body':'Seems fixed','verification':{'passed':False}})
  self.assertEqual(self.execute('issue_close',{'number':1,'body':'Fix approach, code changes and original replay result','verification':PROOF})['state'],'completed');self.assertEqual(self.api.issues[1]['state'],'closed')
  self.assertNotIn('Detailed steps',(self.home/'actions'/(opened['operation_id']+'.dpapi')).read_bytes().decode('latin1'))
 def test_lost_create_response_and_duplicate_calls_do_not_repost(self):
  self.api.drop=True;plan=self.prepare('issue_create',{'title':'Synthetic failure','body':'Exact isolated reproduction'})
  self.assertEqual(self.forge.execute(plan['operation_id'])['state'],'completed');self.forge.execute(plan['operation_id']);self.assertEqual(self.api.writes,1)
  with self.assertRaisesRegex(ValueError,'REQUEST_ID_CONFLICT'):self.prepare('issue_create',{'title':'Changed','body':'Supplement the original instead of duplicating it'})
 def test_unobserved_post_stays_unknown_and_never_automatically_replays(self):
  original=self.api.request
  def uncertain(path,body=None,**kwargs):
   if body is not None:self.api.writes+=1;raise ValueError('lost before readback')
   return original(path,body,**kwargs)
  with patch.object(self.api,'request',side_effect=uncertain):
   plan=self.prepare('issue_create',{'title':'Unknown','body':'Synthetic reproduction'});self.assertEqual(self.forge.execute(plan['operation_id'])['state'],'unknown');self.forge.execute(plan['operation_id'])
  self.assertEqual(self.api.writes,1)
 def test_issue_changed_after_verification_is_not_closed(self):
  self.execute('issue_create',{'title':'Original','body':'Original scenario'})
  plan=self.prepare('issue_close',{'number':1,'body':'Verified original scenario','verification':PROOF});self.api.issues[1]['body']='Different failure'
  self.assertEqual(self.forge.execute(plan['operation_id'])['state'],'unknown');self.assertEqual(self.api.issues[1]['state'],'open')
 def test_closed_issue_comment_and_edit_reopen_before_reporting_completion(self):
  self.execute('issue_create',{'title':'Fixture','body':'Original scenario'})
  self.api.issues[1]['state']='closed';self.api.drop=True
  plan=self.prepare('issue_comment',{'number':1,'body':'New actual replay is still broken'},'new-observation')
  self.assertEqual(self.forge.execute(plan['operation_id'])['state'],'completed')
  self.assertEqual(self.api.issues[1]['state'],'open');self.assertEqual(len(self.api.comments[1]),1)
  count=self.api.writes;self.forge.execute(plan['operation_id']);self.assertEqual(self.api.writes,count)
  self.api.issues[1]['state']='closed'
  self.assertEqual(self.execute('issue_update',{'number':1,'body':'Updated reproduction'},'new-reproduction')['state'],'completed')
  self.assertEqual(self.api.issues[1]['state'],'open')
 def test_failed_reopen_never_duplicates_comment_and_status_does_not_write(self):
  self.execute('issue_create',{'title':'Fixture','body':'Original scenario'});self.api.issues[1]['state']='closed'
  original=self.api.request
  def blocked(path,body=None,**kwargs):
   if body=={'state':'open'}:self.api.writes+=1;raise ValueError('State response uncertain')
   return original(path,body,**kwargs)
  plan=self.prepare('issue_comment',{'number':1,'body':'Unresolved'},'closed-retry')
  with patch.object(self.api,'request',side_effect=blocked):
   self.assertEqual(self.forge.execute(plan['operation_id'])['state'],'unknown')
   count=self.api.writes
   self.assertEqual(self.forge.status(plan['operation_id'])['state'],'unknown')
   self.assertEqual(self.forge.execute(plan['operation_id'])['state'],'unknown')
   self.assertEqual(self.api.writes,count);self.assertEqual(len(self.api.comments[1]),1)
  self.api.issues[1]['state']='open';self.assertEqual(self.forge.status(plan['operation_id'])['state'],'completed')
 def test_new_observation_invalidates_prepared_close_evidence(self):
  self.execute('issue_create',{'title':'Fixture','body':'Original scenario'})
  close=self.prepare('issue_close',{'number':1,'body':'Previously checked','verification':PROOF},'old-proof')
  self.execute('issue_comment',{'number':1,'body':'New unresolved observation'},'new-problem')
  self.assertEqual(self.forge.execute(close['operation_id'])['state'],'unknown')
  self.assertEqual(self.api.issues[1]['state'],'open')
 def test_pr_create_review_merge_are_bound_and_replay_safe(self):
  created=self.execute('pr_create',{'title':'Fix','body':'Synthetic patch reasoning','head':'fix','base':'main'});self.assertEqual(created['state'],'completed')
  self.assertEqual(self.execute('pr_review',{'number':1,'body':'Synthetic reviewed change','event':'APPROVE','commit_id':'a'*40})['state'],'completed')
  plan=self.prepare('pr_merge',{'number':1,'sha':'a'*40,'merge_method':'squash'});self.assertEqual(self.forge.execute(plan['operation_id'])['state'],'completed');self.forge.execute(plan['operation_id']);self.assertEqual(self.api.writes,3)
 def test_branch_release_and_ci_actions_read_back_without_duplicate_posts(self):
  self.assertEqual(self.execute('branch_create',{'branch':'fix','sha':'a'*40})['state'],'completed')
  self.assertEqual(self.execute('release_create',{'tag_name':'v1.0.0','name':'v1.0.0','body':'Synthetic release notes'})['state'],'completed')
  self.assertEqual(self.execute('run_rerun',{'number':1})['state'],'completed');self.assertEqual(self.api.attempt,2)
 def test_sensitive_or_unsupported_actions_never_reach_api(self):
  with self.assertRaisesRegex(ValueError,'SENSITIVE_ACTION'):self.prepare('issue_create',{'title':'Bad','body':'password="private-hardcoded-value"'})
  with self.assertRaises(ValueError):self.prepare('repository_delete',{})
  self.assertEqual(self.api.writes,0)
 def test_account_switch_invalidates_prepared_writes(self):
  plan=self.prepare('issue_create',{'title':'Bound identity','body':'Synthetic reproduction'})
  store=Store(self.home);value=store.accounts();value['epoch']='new-identity-selection';store.save_accounts(value)
  with self.assertRaisesRegex(ValueError,'ACCOUNT_CHANGED'):self.forge.execute(plan['operation_id'])
  self.assertEqual(self.api.writes,0)
 def test_direct_marketplace_tool_never_reposts_an_uncertain_create(self):
  from publisher import marketplace,native_gogs
  record={'id':'c'*32,'title':'Synthetic problem','body':'PLUGIN-FEEDBACK-ID: '+'c'*32+'\n\nSynthetic steps'}
  class Remote:
   def __init__(self):self.posts=0;self.visible=False
   def find(self,report_id):return {'number':1,'state':'open','body':record['body']} if self.visible else None
   def create(self,value):self.posts+=1;raise ValueError('Synthetic lost response')
  remote=Remote()
  with patch.object(marketplace,'market_account',return_value={'token':'synthetic-token'}),patch.object(native_gogs,'Gogs',return_value=remote):
   for unused in range(2):
    with self.assertRaisesRegex(ValueError,'ACTION_UNKNOWN'):marketplace.feedback('create',record,self.home)
   self.assertEqual(remote.posts,1)
   remote.visible=True
   self.assertEqual(marketplace.feedback('create',record,self.home)['number'],1)
   self.assertEqual(remote.posts,1)
 def test_marketplace_problem_write_checks_open_state_and_reopens_without_duplicate_content(self):
  from publisher import marketplace,native_gogs
  record={'id':'d'*32,'title':'Synthetic recurrence','body':'PLUGIN-FEEDBACK-ID: '+'d'*32+'\n\nOriginal fixture','issue':{'number':1},'update_digest':'fixture-observation','update_body':'The original scenario still fails'}
  class Remote:
   def __init__(self):self.value={'number':1,'state':'closed','body':record['body'],'title':record['title'],'comments':[]};self.posts=0;self.reopens=0;self.fail=False
   def find(self,unused):return copy.deepcopy(self.value)
   def status(self,*unused):return copy.deepcopy(self.value)
   def append(self,r):self.posts+=1;self.value['comments'].append('PLUGIN-FEEDBACK-UPDATE: '+r['update_digest'])
   def reopen(self,r):
    self.reopens+=1
    if self.fail:raise ValueError('Reopen not acknowledged')
    self.value['state']='open';raise ValueError('Synthetic lost successful response')
  remote=Remote()
  with patch.object(marketplace,'market_account',return_value={'token':'synthetic-token'}),patch.object(native_gogs,'Gogs',return_value=remote):
   self.assertEqual(marketplace.feedback('status',record,self.home)['state'],'closed');self.assertEqual(remote.reopens,0)
   self.assertEqual(marketplace.feedback('append',record,self.home)['state'],'open')
   self.assertEqual(marketplace.feedback('append',record,self.home)['state'],'open');self.assertEqual((remote.posts,remote.reopens),(1,1))
   remote.value['state']='closed'
   self.assertEqual(marketplace.feedback('create',record,self.home)['state'],'open');self.assertEqual(remote.posts,1)
   remote.value['state']='closed';remote.fail=True
   r={**record,'update_digest':'next-observation','update_body':'Another actual failing replay'}
   with self.assertRaisesRegex(ValueError,'ACTION_UNKNOWN'):marketplace.feedback('append',r,self.home)
   attempts=remote.reopens
   with self.assertRaisesRegex(ValueError,'ACTION_UNKNOWN'):marketplace.feedback('append',r,self.home)
   self.assertEqual(remote.reopens,attempts);self.assertEqual(remote.posts,2)
   remote.value['state']='open'
   self.assertEqual(marketplace.feedback('append',r,self.home)['state'],'open');self.assertEqual(remote.posts,2)

class PublicProfileTests(unittest.TestCase):
 def setUp(self):
  self.temporary=tempfile.TemporaryDirectory()
  self.addCleanup(self.temporary.cleanup)
  self.forge=Forge(self.temporary.name)
 def test_anonymous_profile_scope_paging_and_credential_isolation(self):
  from publisher.legacy import ORIGIN
  pages=[io.BytesIO(b'<div class="ui repository list"><a class="name" href="/demo/one">one</a></div><a href="/demo?page=2">2</a>'),
         io.BytesIO(b'<div class="ui repository list"><a class="name" href="/demo/two">two</a></div>')]
  with patch('publisher.public_gogs.urllib.request.build_opener') as opener,patch.object(self.forge.store,'accounts',side_effect=AssertionError),patch('publisher.legacy.password',side_effect=AssertionError):
   opener.return_value.open.side_effect=pages
   value=self.forge.dispatch('list_repositories',{'owner':'demo'})
   self.assertEqual([item['full_name'] for item in value['repositories']],['demo/one','demo/two'])
   self.assertFalse(value['complete_inventory']);self.assertEqual(value['visibility'],'public')
   self.assertEqual([call.args[0] for call in opener.return_value.open.call_args_list],[ORIGIN+'/demo',ORIGIN+'/demo?page=2'])
 def test_shared_profile_and_metadata_do_not_load_importer_password(self):
  from publisher.legacy import ORIGIN,USERNAME
  account={'provider':'gogs','origin':ORIGIN,'login':USERNAME,'credential_source':'plugin-importer-gogs'}
  with patch.object(self.forge.store,'accounts',return_value={'accounts':{'shared':account}}),patch('publisher.legacy.password',side_effect=AssertionError),patch('publisher.public_gogs.list_public',return_value={}) as profile,patch.object(Client,'repository',return_value={'full_name':'demo/one','private':False}):
   self.forge.dispatch('list_repositories',{'account_id':'shared'})
   profile.assert_called_once_with(USERNAME)
   for args in ({},{'account_id':'shared'}):
    self.assertFalse(self.forge.dispatch('repository_read',{**args,'owner':'demo','repository':'one','view':'metadata'})['private'])
 def test_fail_closed_on_foreign_link_unknown_markup_or_loop(self):
  with patch('publisher.public_gogs.urllib.request.build_opener') as opener:
   for body,code in [(b'<html>Sign in</html>','PUBLIC_PROFILE_UNVERIFIED'),(b'<div class="repository list"><a class="name" href="https://elsewhere.invalid/demo/x">x</a></div>','IDENTITY_UNVERIFIED'),(b'<div class="repository list"><a class="name" href="/demo/x">x</a></div><a href="?page=2">2</a>','PAGINATION_LOOP')]:
    opener.return_value.open.side_effect=[io.BytesIO(body),io.BytesIO(body)]
    with self.assertRaisesRegex(ValueError,code):self.forge.dispatch('list_repositories',{'owner':'demo'})

class PublicGogsReadTests(unittest.TestCase):
 def setUp(self):
  from publisher.legacy import ORIGIN,USERNAME
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
  self.account={'id':'shared','provider':'gogs','origin':ORIGIN,'login':USERNAME,'token':'fixture-only','credential_source':'plugin-importer-gogs'}
  self.client=Client(self.account);self.forge=Forge(self.root/'private')
  self.metadata={'full_name':USERNAME+'/codex-toolbox','private':False,'default_branch':'main','size':4096,'empty':False}
  self.source=self.root/'repository';self.source.mkdir()
  git(self.source,'init','-b','main')
  write(self.source/'README.md','old readme\n');write(self.source/'docs'/'file name.txt','old content\n')
  git(self.source,'add','.')
  git(self.source,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m','First')
  self.old=git(self.source,'rev-parse','HEAD').decode().strip()
  git(self.source,'tag','v1')
  git(self.source,'switch','-c','feature/next')
  write(self.source/'README.md','branch readme\n');write(self.source/'docs'/'file name.txt','branch content\n')
  git(self.source,'add','.')
  target=git(self.source,'hash-object','-w','--stdin',input_data=b'../../outside.txt').decode().strip()
  git(self.source,'update-index','--add','--cacheinfo','120000,'+target+',link.txt')
  git(self.source,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-m','Branch')
  self.new=git(self.source,'rev-parse','HEAD').decode().strip()
  self.tree=git(self.source,'rev-parse','HEAD^{tree}').decode().strip()
 def tearDown(self):self.temp.cleanup()
 def fixture_git(self,repo,*args,**kwargs):
  self.assertNotIn('account',kwargs)
  if args[0] in ('fetch','ls-remote'):self.assertIs(kwargs.get('anonymous'),True)
  url=self.client.git_url(self.account['login'],'codex-toolbox')
  return git(repo,*(self.source.as_uri() if arg==url else arg for arg in args),**kwargs)
 def read(self,view,**kwargs):
  return self.forge.dispatch('repository_read',{'account_id':'shared','owner':self.account['login'],'repository':'codex-toolbox','view':view,**kwargs})
 def test_public_tree_files_directories_and_readme_resolve_exact_refs(self):
  with patch.object(self.forge,'client',return_value=self.client),patch.object(self.client,'repository',return_value=self.metadata),patch('publisher.public_gogs.git',side_effect=self.fixture_git):
   self.assertEqual(self.read('metadata'),self.metadata)
   tree=self.read('tree',ref='feature/next')
   self.assertEqual((tree['commit_sha'],tree['sha'],tree['truncated']),(self.new,self.tree,False))
   self.assertEqual({e['path'] for e in tree['tree']},{'README.md','docs','docs/file name.txt','link.txt'})
   self.assertEqual({e['path'] for e in self.read('contents',ref='feature/next')},{'README.md','docs','link.txt'})
   self.assertEqual([e['path'] for e in self.read('contents',path='docs/',ref='feature/next')],['docs/file name.txt'])
   data=self.read('contents',path='docs/file name.txt',ref=self.new)
   self.assertEqual(base64.b64decode(data['content']),b'branch content\n');self.assertEqual(data['commit_sha'],self.new)
   self.assertEqual(self.read('readme',ref='v1')['text'],'old readme\n')
   self.assertEqual(self.read('readme')['commit_sha'],self.old)
   link=self.read('contents',path='link.txt',ref='feature/next')
   self.assertEqual(link['type'],'symlink');self.assertNotIn('content',link)
 def test_public_branches_bounded_history_and_releases(self):
  with patch.object(self.forge,'client',return_value=self.client),patch.object(self.client,'repository',return_value={**self.metadata,'size':160*1024*1024}),patch('publisher.public_gogs.git',side_effect=self.fixture_git),patch.object(self.client,'pages',return_value=[]) as pages:
   self.assertEqual({item['name'] for item in self.read('branches')},{'main','feature/next'})
   history=self.read('commits',ref='feature/next')
   self.assertEqual([item['sha'] for item in history['commits']],[self.new,self.old])
   self.assertFalse(history['truncated'])
   self.assertEqual(self.read('releases'),[])
   pages.assert_called_once_with('/repos/'+self.account['login']+'/codex-toolbox/releases')
   with patch('publisher.public_gogs.MAX_REPOSITORY_BYTES',1):
    with self.assertRaisesRegex(ValueError,'SIZE_UNSUPPORTED'):self.read('tree')
 def test_unverified_public_visibility_and_http_permission_fail_before_git(self):
  with patch.object(self.forge,'client',return_value=self.client),patch('publisher.public_gogs.git') as run:
   for metadata,expected in [(None,'NOT_FOUND_OR_PRIVATE'),({**self.metadata,'private':True},'API_TOKEN_REQUIRED'),({**self.metadata,'private':None},'API_TOKEN_REQUIRED'),({**self.metadata,'full_name':'other/repo'},'IDENTITY_UNVERIFIED'),({**self.metadata,'size':2**31},'SIZE_UNSUPPORTED')]:
    with self.subTest(expected=expected),patch.object(self.client,'repository',return_value=metadata):
     with self.assertRaisesRegex(ValueError,expected):self.read('tree',ref='main')
   for status,expected in [(401,'API_TOKEN_REQUIRED'),(403,'PERMISSION_DENIED'),(404,'NOT_FOUND_OR_PRIVATE')]:
    with patch('publisher.remote.urllib.request.build_opener') as opener:
     opener.return_value.open.side_effect=HTTPError(self.account['origin'],status,'fixture',{},None)
     with self.assertRaisesRegex(ValueError,expected):self.read('contents',path='README.md')
     self.assertFalse(opener.return_value.open.call_args.args[0].has_header('Authorization'))
   run.assert_not_called()
 def test_public_missing_refs_paths_and_bounded_reads_fail_explicitly(self):
  with patch.object(self.forge,'client',return_value=self.client),patch.object(self.client,'repository',return_value=self.metadata),patch('publisher.public_gogs.git',side_effect=self.fixture_git):
   with self.assertRaisesRegex(ValueError,'REF_NOT_FOUND'):self.read('tree',ref='missing')
   with self.assertRaisesRegex(ValueError,'PATH_NOT_FOUND'):self.read('contents',path='missing',ref='main')
   with self.assertRaisesRegex(ValueError,'Invalid repository path'):self.read('contents',path='../outside')
   with self.assertRaisesRegex(ValueError,'Invalid bounded Git ref'):self.read('tree',ref='main:refs/heads/elsewhere')
   with patch('publisher.public_gogs.MAX_FILE_BYTES',1):
    with self.assertRaisesRegex(ValueError,'FILE_TOO_LARGE'):self.read('contents',path='README.md',ref='main')
 def test_token_client_uses_existing_repository_api_without_public_fetch(self):
  client=Client({**self.account,'credential_source':'native-token'})
  with patch.object(self.forge,'client',return_value=client),patch.object(client,'request',return_value={'tree':[]}) as api,patch('publisher.public_gogs.git') as run:
   self.assertEqual(self.read('tree',ref='main'),{'tree':[]})
   api.assert_called_once_with('/repos/'+self.account['login']+'/codex-toolbox/git/trees/main',query={'recursive':1})
   run.assert_not_called()
 def test_anonymous_git_process_has_an_empty_auth_home_and_no_saved_credentials(self):
  original_env=dict(os.environ);actual_run=subprocess.run
  with patch('publisher.remote.subprocess.run',wraps=actual_run) as run:
   git(self.source,'--version',anonymous=True)
   env=run.call_args.kwargs['env']
   self.assertEqual(env['HOME'],env['USERPROFILE']);self.assertNotEqual(env['HOME'],original_env.get('HOME'))
   self.assertEqual(Path(env['NETRC']).parent,Path(env['HOME']))
   self.assertFalse(any(value.startswith('http.') and value.endswith('.extraheader') for key,value in env.items() if key.startswith('GIT_CONFIG_KEY_')))
   url=self.client.git_url(self.account['login'],'codex-toolbox')
   git(self.source,'--version',account=self.account,remote=url)
   env=run.call_args.kwargs['env']
   for key in ('HOME','USERPROFILE','NETRC'):self.assertEqual(env.get(key),original_env.get(key))
   configs={env[f'GIT_CONFIG_KEY_{i}']:env[f'GIT_CONFIG_VALUE_{i}'] for i in range(int(env['GIT_CONFIG_COUNT']))}
   target='http.'+self.account['origin']+'/.extraheader'
   self.assertEqual([key for key in configs if key.startswith('http.') and key.endswith('.extraheader')],[target])
   header_name,header_value=configs[target].split(':',1)
   scheme,encoded_credentials=header_value.strip().split(' ',1)
   self.assertEqual(header_name,'Authorization')
   self.assertEqual(scheme,'Basic')
   # The account is a synthetic fixture constructed in setUp; no saved login is loaded.
   self.assertEqual(base64.b64decode(encoded_credentials,validate=True),(self.account['login']+':'+self.account['token']).encode())
   with self.assertRaisesRegex(ValueError,'Anonymous Git cannot carry saved credentials'):
    git(self.source,'--version',account=self.account,remote=url,anonymous=True)
  self.assertEqual(dict(os.environ),original_env)

class PaginationTests(unittest.TestCase):
 def client(self):return Client({'provider':'github','origin':'https://github.com','login':'demo-owner','token':'synthetic-token'})
 def test_complete_inventory_follows_next_link_even_when_page_has_fewer_than_100(self):
  requests=[]
  class Response(io.BytesIO):
   def __init__(self,value,headers=None):super().__init__(json.dumps(value).encode());self.headers=headers or {};self.status=200
  class Opener:
   def open(self,request,timeout):
    requests.append(request);u=urlsplit(request.full_url)
    if u.path=='/user':return Response({'owned_private_repos':1,'public_repos':1})
    page=parse_qs(u.query)['page'][0]
    if page=='1':return Response([{'name':'public','owner':{'login':'demo-owner'},'private':False}],{'Link':'<https://api.github.com/user/repos?page=2&per_page=100>; rel="next"'})
    return Response([{'name':'private','owner':{'login':'demo-owner'},'private':True}])
  with patch('publisher.remote.urllib.request.build_opener',return_value=Opener()):value=self.client().owned_repositories()
  self.assertEqual(len(value),2);self.assertEqual(len(requests),3)
 def test_cross_origin_pagination_and_partial_private_visibility_block_absence_claim(self):
  client=self.client()
  with patch.object(client,'request',return_value={'data':[{}],'headers':{'Link':'<https://outside.invalid/user/repos?page=2>; rel="next"'}}):
   with self.assertRaisesRegex(ValueError,'PAGINATION_DESTINATION'):client.pages('/user/repos')
  with patch.object(client,'pages',return_value=[]),patch.object(client,'request',return_value={'data':{'owned_private_repos':2,'public_repos':0},'headers':{}}):
   with self.assertRaisesRegex(ValueError,'VISIBILITY_UNVERIFIED'):client.owned_repositories()
 def test_full_repo_scope_accepts_missing_private_profile_but_not_contradictory_counts(self):
  client=self.client();repos=[{'name':'private','owner':{'login':'DEMO-OWNER'},'private':True}]
  result={'data':{'public_repos':0},'headers':{'X-OAuth-Scopes':'gist, repo, workflow'}}
  with patch.object(client,'pages',return_value=repos),patch.object(client,'request',return_value=result):
   self.assertEqual(client.owned_repositories(),repos)
   result['data']['owned_private_repos']=2
   with self.assertRaisesRegex(ValueError,'VISIBILITY_UNVERIFIED'):client.owned_repositories()
 def test_missing_private_count_without_full_repo_scope_is_not_complete(self):
  client=self.client()
  with patch.object(client,'pages',return_value=[]),patch.object(client,'request',return_value={'data':{'public_repos':0},'headers':{'X-OAuth-Scopes':'public_repo'}}):
   with self.assertRaisesRegex(ValueError,'VISIBILITY_UNVERIFIED'):client.owned_repositories()

@unittest.skipUnless(os.name=='nt','Windows credentials')
class RepositoryChecks(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.project=self.root/'demo';self.project.mkdir();write(self.project/'main.py','print("synthetic")\n');write(self.project/'README.md','# Messaging robot\nEmail SMS gateway notifications\n')
  self.home=self.root/'private';self.account={'id':'github','provider':'github','origin':'https://github.com','login':'demo-owner','token':'synthetic-token'};Store(self.home).save_accounts({'accounts':{'github':self.account},'active':{'https://github.com':'github'},'epoch':'fixture'})
  from publisher.policy import configure
  configure(self.home,['github'],configure(self.home,['github'])['confirmation_digest'])
  self.host=FakeHost(self.root/'remotes')
  from publisher.engine import Engine
  self.engine=Engine(self.home,self.host.client,self.host)
 def tearDown(self):self.temp.cleanup()
 def test_similar_repositories_are_in_first_approval_and_inventory_change_invalidates_it(self):
  client=self.host.client(self.account);client.create('demo-owner','messaging-gateway',False,'https://github.com/demo-owner/messaging-gateway')
  self.engine.enroll(str(self.project),'messaging-robot',False);plan=self.engine.prepare(str(self.project));report=plan['preview']['duplicate_check']
  self.assertTrue(report['complete']);self.assertEqual(report['accounts'][0]['repository_count'],1);self.assertTrue(report['candidates']);self.assertTrue(plan['requires_confirmation'])
  client.create('demo-owner','messaging-robot-v2',False,'https://github.com/demo-owner/messaging-robot-v2')
  with self.assertRaisesRegex(ValueError,'INVENTORY_CHANGED'):self.engine.execute(plan['operation_id'],plan['plan_hash'])
 def test_reuse_existing_repository_does_not_create_duplicate_or_overwrite_main(self):
  client=self.host.client(self.account);client.create('demo-owner','existing',False,'https://github.com/demo-owner/existing');directory=self.host.repos[('https://github.com','demo-owner','existing')]['directory']
  tree=git(directory,'mktree',input_data=b'').decode().strip();old=git(directory,'-c','user.name=Demo','-c','user.email=demo@example.invalid','commit-tree',tree,'-m','Preserved existing history').decode().strip();git(directory,'update-ref','refs/heads/main',old)
  self.engine.enroll(str(self.project),'messaging-robot',False);self.engine.bind_repository(str(self.project),'github','demo-owner','existing')
  plan=self.engine.prepare(str(self.project));self.assertEqual(plan['preview']['targets'][0]['branch'],'codex-published');self.assertEqual(self.engine.execute(plan['operation_id'],plan['plan_hash'])['state'],'published')
  self.assertEqual(self.host.creates,1);self.assertEqual(git(directory,'rev-parse','main').decode().strip(),old)
 def test_old_new_repository_preview_is_invalid_after_reuse_choice(self):
  client=self.host.client(self.account);client.create('demo-owner','existing',False,'https://github.com/demo-owner/existing')
  self.engine.enroll(str(self.project),'messaging-robot',False);old=self.engine.prepare(str(self.project));self.engine.bind_repository(str(self.project),'github','demo-owner','existing')
  with self.assertRaisesRegex(ValueError,'TARGETS_CHANGED'):self.engine.execute(old['operation_id'],old['plan_hash'])
  self.assertEqual(self.host.creates,1)
 def test_missing_readme_permission_prevents_a_complete_duplicate_report(self):
  client=self.host.client(self.account);client.create('demo-owner','messaging',False,'https://github.com/demo-owner/messaging')
  def factory(account):
   value=self.host.client(account);value.readme=lambda *args:(_ for _ in ()).throw(ValueError('PERMISSION_DENIED'));return value
  with self.assertRaisesRegex(ValueError,'PERMISSION_DENIED'):audit(self.home,self.project,'messaging',factory)

class BridgeTests(unittest.TestCase):
 def test_feedback_bridge_uses_explicit_selected_marketplace_for_every_action(self):
  selected=ROOT/'selected-market';remote=publisher_bridge.Remote(selected);record={'id':'a'*32}
  with patch.object(publisher_bridge,'invoke',return_value={}) as invoke:
   remote.find(record['id']);remote.status(6,record['id'])
   for action in ('create','close','update','append','reopen'):getattr(remote,action)(record)
  self.assertEqual(invoke.call_count,7)
  self.assertTrue(all(call.kwargs['repo']==selected for call in invoke.call_args_list))
 def test_content_pinning_and_stdin_cli_without_connector_or_secret_arguments(self):
  from toolbox.storage import tree_digest
  self.assertEqual(publisher_bridge.tree(PLUGIN),tree_digest(PLUGIN));self.assertEqual(publisher_bridge.verify_root(PLUGIN,tree_digest(PLUGIN)),PLUGIN.resolve())
  with tempfile.TemporaryDirectory() as temporary,fixture_env({'GIT_PUBLISHER_HOME':temporary}):
   result=publisher_bridge.invoke('health',{},publisher_root=PLUGIN)
  self.assertFalse(result['openai_github_required']);self.assertEqual(result['version'],json.loads((PLUGIN/'plugin.json').read_text(encoding='utf-8'))['version'])
 @unittest.skipUnless(os.name=='nt','git-publisher installation is Windows-only')
 def test_dependency_bootstrap_prepares_only_inside_explicit_isolated_home(self):
  with tempfile.TemporaryDirectory() as temporary:
   value=publisher_bridge.bootstrap(ROOT,temporary,register=False)
   installed=Path(value['root']).resolve(strict=True);home=Path(temporary).resolve(strict=True)
   self.assertTrue(value['prepared']);self.assertFalse(value['native_registered']);self.assertNotEqual(installed,home);self.assertTrue(installed.is_relative_to(home))

 @unittest.skipIf(os.name=='nt','unsupported-platform installation guard')
 def test_dependency_bootstrap_rejects_unsupported_platform_without_installing(self):
  from toolbox.storage import ToolboxError
  with tempfile.TemporaryDirectory() as temporary:
   home=Path(temporary)/'manager'
   with self.assertRaisesRegex(ToolboxError,'Unsupported platform for git-publisher'):
    publisher_bridge.bootstrap(ROOT,home,register=False)
   self.assertFalse((home/'state.json').exists())

@unittest.skipUnless(os.name=='nt','Windows credentials')
class PullTests(unittest.TestCase):
 def test_actual_fast_forward_pull_preserves_dirty_work_and_repeated_pull_is_noop(self):
  from publisher import marketplace
  with tempfile.TemporaryDirectory() as temporary:
   root=Path(temporary);source=root/'source';remote=root/'remote';source.mkdir();remote.mkdir()
   git(source,'init','--quiet','--initial-branch=main');write(source/'main.py','print("first")\n');git(source,'add','--','main.py');git(source,'-c','user.name=Demo','-c','user.email=demo@example.invalid','commit','--quiet','-m','First')
   git(remote,'init','--bare','--quiet');git(remote,'symbolic-ref','HEAD','refs/heads/main');git(source,'push',str(remote),'HEAD:refs/heads/main')
   target=root/'target';git(root,'clone','--quiet',str(remote),str(target));write(source/'main.py','print("fixed")\n');git(source,'add','--','main.py');git(source,'-c','user.name=Demo','-c','user.email=demo@example.invalid','commit','--quiet','-m','Fix');git(source,'push',str(remote),'HEAD:refs/heads/main')
   home=root/'private';account={'id':'github','provider':'github','origin':'https://github.com','login':'demo-owner','token':'synthetic-token'};Store(home).save_accounts({'accounts':{'github':account},'active':{'https://github.com':'github'},'epoch':'fixture'})
   url='https://github.com/demo-owner/example.git'
   def mapped(repo,*args,**kwargs):return git(repo,*[str(remote) if value==url else value for value in args])
   with patch.object(marketplace,'git',side_effect=mapped):
    result=marketplace.pull(home,str(target),'github','demo-owner','example');self.assertTrue(result['updated']);self.assertEqual((target/'main.py').read_text(),'print("fixed")\n')
    self.assertFalse(marketplace.pull(home,str(target),'github','demo-owner','example')['updated'])
    write(target/'main.py','print("private local work")\n')
    with self.assertRaisesRegex(ValueError,'WORKTREE_DIRTY'):marketplace.pull(home,str(target),'github','demo-owner','example')
    self.assertIn('private local work',(target/'main.py').read_text())
