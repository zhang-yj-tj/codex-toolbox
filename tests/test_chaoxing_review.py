"""Teacher native markAction actions, bound comments and actual readback."""
from pathlib import Path
import copy,importlib.util,json,subprocess,tempfile,unittest
ROOT=Path(__file__).resolve().parents[1]
def load(name,path):
 spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
browser_module=load('cx_review_browser',ROOT/'services/chaoxing-browser/browser.py')
core=load('cx_review_core',ROOT/'services/chaoxing-browser/core.py')
client=load('cx_review_client',ROOT/'plugins/chaoxing-toolbox/main.py')

class ReviewBrowser:
 def __init__(self,passing='60',value='0'):
  self.writes=0;self.executed=None
  self.snapshot={'url':'https://mooc2-ans.chaoxing.com/mooc2-ans/work/library/review-work','session':'fixture-session','account_generation':'fixture-generation','fingerprint':'fixture-state','frames':[{'index':0,'text':'Course Assignment Student','review_limits':{'full_score':'100','passing_score':passing,'total_score':value,'required_scores':[{'id':'score1','value':value}],'total_terms':[{'id':'score1','value':value}]},'controls':[{'key':'f0:c0','purpose':'score','writable':True,'value':value,'max':'100','counts_toward_total':True,'binding':{'id':'score1','name':'score1'}}],'actions':[{'key':'f0:a0','kind':'grade','label':'提交','native':{'handler':'markAction','mode':1}}]}]}
 def account_generation(self):return 'fixture-generation'
 def call(self,role,operation,args):
  if operation=='inspect':return copy.deepcopy(self.snapshot)
  self.writes+=1;self.executed=copy.deepcopy(args);return {'verified':True}

def prepare(engine,score='50',**scope):
 snapshot=engine.snapshot('teacher')
 return engine.prepare('teacher',{'snapshot_id':snapshot['snapshot_id'],'kind':'grade','action_id':'f0:a0','context':{'course':'Course','assignment':'Assignment','student':'Student'},'changes':[{'control_id':'f0:c0','value':score}],'max_score':100,**scope})

class CorrectionTests(unittest.TestCase):
 def setUp(self):
  temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
  outer=self
  class CorrectionBrowser(ReviewBrowser):
   def call(self,role,operation,args):
    if operation=='browse':
     return {'page_id':'grade','account_generation':self.account_generation(),'source_binding':{**outer.scope,'selection':args}}
    if operation=='execute':
     self.writes+=1
     return copy.deepcopy(outer.receive)
    return super().call(role,operation,args)
  self.parent='a'*64
  self.browser=CorrectionBrowser(value='94')
  self.engine=core.Engine(temp.name,self.browser)
  self.generation=self.browser.account_generation()
  self.source={'view':'review_native_grade','course_name':'Course','class_name':'Group','assignment_title':'Assignment',
     'read_only_row':'synthetic-completed','roster_filter':'graded','correction_of':self.parent}
  original={**self.source,'read_only_row':'synthetic-pending'}
  original.pop('roster_filter');original.pop('correction_of')
  self.field={'id':'score15','name':'score15'}
  terms=['6.6']*5+['6.7']*8+['1.7','5.7']
  self.scope={'selection':self.source,'answer_scope':'fixture-answer','document':'material','source_context':{
      'course':'Course','assignment':'Assignment','student':'Student'},'account':'fixture-session','material_digest':'captured',
      'native_evidence':'graded-row','destination':core.digest(self.browser.snapshot['url']),'page_id':'grade',
      'correction':{'field':self.field,'terms':terms,'original':'94','stamp':'baseline','comments':'fixture-comment'}}
  old={'kind':'grade','native_scope':{**self.scope,'selection':original},'session':'fixture-session',
      'review_policy':{'final_score':'94'},'account_generation':self.generation,
      'expected':[{'purpose':'score','after':'5.7','binding':self.field}]}
  old['native_scope'].pop('correction')
  self.receive={'verified':True,'receipt_state':'SUBMITTED_VERIFIED','native_submit_acknowledged':True}
  with self.engine.db() as db:
   db.execute("INSERT INTO operations VALUES (?,'teacher',?,'completed',?)",(self.parent,core.encode(old),core.encode(self.receive)))
   db.execute("INSERT INTO native_review_claims VALUES (?,?)",('fixture-answer',self.parent))
  self.browser.snapshot.update(page_id='grade',native_receipt_required=True)
  frame=self.browser.snapshot['frames'][0]
  limits=frame['review_limits']
  limits['total_terms']=[{'id':'score'+str(k),'name':'score'+str(k),'value':v} for k,v in enumerate(terms,1)]
  limits['required_scores']=limits['total_terms'][13:]
  frame['controls'][0].update(binding=self.field,max='6.7',value='5.7')
  frame['actions'][0]['native']['after_submit']='stay'
  self.engine.open_native_review('teacher',self.source)
 def test_exact_change_one_claim_and_preserve_verified_parent(self):
  plan=prepare(self.engine,'6.7')
  self.assertEqual(plan['preview']['review_policy']['final_score'],'95.0')
  self.assertEqual(len(plan['preview']['expected']),1)
  self.assertEqual(self.browser.writes,0)
  op={'operation_id':plan['operation_id']}
  self.assertEqual(self.engine.execute('teacher',op)['state'],'completed')
  self.assertTrue(self.engine.execute('teacher',op)['replayed'])
  self.assertEqual(self.browser.writes,1)
  with self.engine.db() as db:
   self.assertEqual(db.execute("SELECT operation_id FROM native_review_claims").fetchone()[0],self.parent)
   self.assertEqual(db.execute("SELECT parent_id,operation_id FROM native_correction_claims").fetchone(),(self.parent,op['operation_id']))
 def test_unknown_blocks_even_a_new_snapshot(self):
  op=prepare(self.engine,'6.7')['operation_id']
  self.receive={'verified':False,'receipt_state':'UNKNOWN'}
  self.assertEqual(self.engine.execute('teacher',{'operation_id':op})['state'],'unknown')
  self.browser.snapshot['fingerprint']='fresh'
  another=prepare(self.engine,'6.7')['operation_id']
  with self.assertRaisesRegex(ValueError,'correction attempt'):
   self.engine.execute('teacher',{'operation_id':another})
  self.assertEqual(self.browser.writes,1)
 def test_prior_identity_and_all_controls_required(self):
  for value in ('5.7','6','7','6.699'):
   with self.assertRaises(ValueError):prepare(self.engine,value)
  for key in ('account','document','answer_scope'):
   with self.assertRaises(ValueError),self.engine.db() as db:
    core.correction_parent(db,{**self.scope,key:'different'},self.generation)
  for change in ('allow_platform_return','allow_zero_grade'):
   with self.assertRaises(ValueError):prepare(self.engine,'6.7',**{change:True})
  terms=self.browser.snapshot['frames'][0]['review_limits']['total_terms']
  terms[0]['value']='5.6';terms[1]['value']='7.6'
  with self.assertRaises(ValueError):prepare(self.engine,'6.7')
  terms[0]['value']=terms[1]['value']='6.6'
  with self.engine.db() as db:db.execute("UPDATE operations SET state='unknown' WHERE id=?",(self.parent,))
  with self.assertRaises(ValueError):prepare(self.engine,'6.7')
  self.assertEqual(self.browser.writes,0)


class PreinputTests(unittest.TestCase):
 def setUp(self):
  folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
  self.fail={'verified':False,'receipt_state':'UNKNOWN','native_submit_acknowledged':False,
      'execution_trace':{'stage':'PENDING_NATIVE_ROW','field':None,'changed':0,'grade_click':0,'provider_posts':0,'receipt':0}}
  field={'control_id':'f0:c0','slots':1,'from':'CONTROL','observed_type':'EMPTY','exact_initial':True}
  self.proof={'verified':False,'receipt_probe':{'stage':'ACK_MISSING','live_document':'BOUND','live_identity':True,
      'acknowledged':False,'readback_get':1,'baseline_equal':True,'local':[field]},'readback':[copy.deepcopy(field)]}
  test=self
  class Bound(ReviewBrowser):
   pending=True
   def call(self,role,operation,args):
    if operation=='browse':
     return {'page_id':'native','account_generation':'fixture-generation','source_binding':{'selection':args,'page_id':'native',
       'account':'fixture-session','answer_scope':'one','native_evidence':'row','document':'document','material_digest':'material',
       'destination':core.digest(self.snapshot['url']),'source_context':{'course':'Course','assignment':'Assignment','student':'Student'}}}
    if operation=='inspect' and not self.pending:raise ValueError('not pending')
    if operation=='verify':
     test.assertEqual(args['initial_limits'],self.snapshot['frames'][0]['review_limits'])
     return copy.deepcopy(test.proof)
    if operation=='execute':
     self.writes+=1
     if self.writes==1:return copy.deepcopy(test.fail)
     if test.crash:raise TimeoutError()
     return {'verified':True}
    return super().call(role,operation,args)
  self.crash=False
  self.browser=Bound(value='')
  self.browser.snapshot.update(page_id='native',native_receipt_required=True)
  self.engine=core.Engine(folder.name,self.browser)
  self.engine.open_native_review('teacher',{'view':'review_native_grade','read_only_row':'fixture'})
  self.first=prepare(self.engine,'83')['operation_id']
  self.assertEqual(self.engine.execute('teacher',{'operation_id':self.first})['state'],'unknown')
 def test_explicit_continuation_only_after_confirmed_initial_state(self):
  self.assertEqual(self.engine.execute('teacher',{'operation_id':self.first})['state'],'unknown')
  second=prepare(self.engine,'83')['operation_id']
  self.assertNotEqual(self.first,second)
  self.assertEqual(prepare(self.engine,'83')['operation_id'],second)
  self.assertEqual(self.browser.writes,1)
  self.assertEqual(self.engine.get('teacher',self.first)[1],'unknown')
  self.browser.pending=False
  with self.assertRaisesRegex(ValueError,'not pending'):self.engine.execute('teacher',{'operation_id':second})
  self.browser.pending=True
  for part,name,value in [('readback','exact_initial',False),('readback','slots',2),('local','observed_type','MISSING'),
                           ('receipt_probe','baseline_equal',False),('receipt_probe','live_identity',False),('receipt_probe','acknowledged',True)]:
   obj=self.proof[part][0] if part=='readback' else self.proof['receipt_probe']['local'][0] if part=='local' else self.proof[part]
   original=obj[name];obj[name]=value
   with self.assertRaisesRegex(ValueError,'claim'):self.engine.execute('teacher',{'operation_id':second})
   obj[name]=original
   self.assertEqual(self.engine.get('teacher',self.first)[1],'unknown')
  self.assertEqual(self.browser.writes,1)
  other=prepare(self.engine,'82')['operation_id']
  with self.assertRaisesRegex(ValueError,'already has a grading attempt'):self.engine.execute('teacher',{'operation_id':other})
  self.assertEqual(self.engine.execute('teacher',{'operation_id':second})['state'],'completed')
  self.assertEqual(self.engine.get('teacher',self.first)[1],'stopped_before_input')
  self.assertEqual(self.engine.get('teacher',self.first)[2],self.fail)
  self.assertTrue(self.engine.execute('teacher',{'operation_id':self.first})['replayed'])
  self.assertTrue(self.engine.execute('teacher',{'operation_id':second})['replayed'])
  self.assertEqual(self.browser.writes,2)
 def test_claim_transfer_rolls_back_and_lost_new_response_stays_locked(self):
  second=prepare(self.engine,'83')['operation_id']
  with self.engine.db() as db:
   db.execute("CREATE TRIGGER halt BEFORE UPDATE OF state ON operations WHEN NEW.state='executing' BEGIN SELECT RAISE(ABORT,'synthetic interruption'); END")
  with self.assertRaisesRegex(core.sqlite3.IntegrityError,'synthetic interruption'):
   self.engine.execute('teacher',{'operation_id':second})
  with self.engine.db() as db:
   self.assertEqual(db.execute('SELECT operation_id FROM native_review_claims').fetchone()[0],self.first)
   db.execute('DROP TRIGGER halt')
  self.assertEqual(self.engine.get('teacher',self.first)[1],'unknown')
  self.crash=True
  self.assertEqual(self.engine.execute('teacher',{'operation_id':second})['state'],'unknown')
  self.assertEqual(prepare(self.engine,'83')['operation_id'],self.first)
  self.assertTrue(self.engine.execute('teacher',{'operation_id':second})['replayed'])
  self.assertEqual(self.browser.writes,2)
 def test_restart_rechecks_original_recorded_tab_and_pending_source(self):
  self.engine=core.Engine(self.engine.path.parent,self.browser)
  self.browser.pending=False
  with self.assertRaisesRegex(ValueError,'not pending'):prepare(self.engine,'83')
  self.assertEqual(self.engine._review_tabs,{})
  self.browser.pending=True
  self.browser.snapshot['fingerprint']='changed'
  with self.assertRaisesRegex(ValueError,'Reopen the grade page'):prepare(self.engine,'83')
  self.assertEqual(self.engine._review_tabs,{})
  self.browser.snapshot['fingerprint']='fixture-state'
  fresh=prepare(self.engine,'83')
  self.assertEqual(fresh['preview']['preinput_parent'],self.first)
  self.assertEqual(self.browser.writes,1)
  self.assertEqual(self.engine.execute('teacher',{'operation_id':fresh['operation_id']})['state'],'completed')
  self.assertEqual(self.browser.writes,2)
 def test_legacy_unknown_cannot_restore_a_review_tab(self):
  with self.engine.db() as db:
   db.execute('UPDATE operations SET result=? WHERE id=?',(core.encode({'verified':False,'receipt_state':'UNKNOWN'}),self.first))
  self.engine=core.Engine(self.engine.path.parent,self.browser)
  with self.assertRaisesRegex(ValueError,'Reopen the grade page'):prepare(self.engine,'83')
  self.assertEqual(self.engine._review_tabs,{})
  self.assertEqual(self.browser.writes,1)
 def test_local_blank_readback_is_never_an_unwritten_claim(self):
  for phase in ['BEFORE','AFTER','SETTLED']:
   trace={'stage':'BLANK_READBACK','field':'f0:o11','changed':2,'grade_click':0,'provider_posts':0,'receipt':0,
          'blank':{'when':phase,'first':['TARGET_SCORE_VALUE'],'settled':[],
                    'score':{'step':'FIRST','before':'NUMBER','immediate':'NUMBER','settled':'NUMBER',
                             'stable':'SAME','hint':'MATCH','total_delta':'MATCH','field_delta':'MATCH'}}}
   failure=dict(self.fail,execution_trace=trace)
   self.assertFalse(core.stopped_before_input(failure))
   with self.engine.db() as db:
    db.execute('UPDATE operations SET result=? WHERE id=?',(core.encode(failure),self.first))
   self.assertEqual(self.engine.execute('teacher',{'operation_id':self.first})['state'],'unknown')
   restarted=core.Engine(self.engine.path.parent,self.browser)
   with self.assertRaisesRegex(ValueError,'Reopen the grade page'):prepare(restarted,'83')
   self.assertEqual(self.browser.writes,1)
 def test_only_exact_original_preinput_trace_is_eligible(self):
  self.assertTrue(core.stopped_before_input(self.fail))
  for k,v in [('stage','CONTROL_BINDING'),('field','f0:c0'),('changed',1),('grade_click',1),('receipt',1),
              ('provider_posts',1),('changed',False),('stage','BEFORE_SUBMIT_BINDING')]:
   self.assertFalse(core.stopped_before_input({**self.fail,'execution_trace':{**self.fail['execution_trace'],k:v}}))
  for invalid in [None,{},dict(self.fail,execution_trace=None),dict(self.fail,native_submit_acknowledged=True),
                  dict(self.fail,receipt_state='SAVED_ONLY'),dict(self.fail,unexpected_platform_return=True)]:
   self.assertFalse(core.stopped_before_input(invalid))


class ReviewTests(unittest.TestCase):
 def test_native_receipt_rechecks_source_and_claims_the_answer_once(self):
  class BoundBrowser(ReviewBrowser):
   def call(self,role,operation,args):
    if operation=='browse':
     return {'page_id':'native','account_generation':'fixture-generation','source_binding':{'selection':args,'page_id':'native','account':'fixture-session',
      'answer_scope':'one-answer','native_evidence':'row','document':'document','material_digest':'material',
      'destination':core.digest(self.snapshot['url']),'source_context':{'course':'Course','assignment':'Assignment','student':'Student'}}}
    if operation=='inspect' and args.get('native_scope') and self.changed:raise ValueError('roster changed')
    return super().call(role,operation,args)
  with tempfile.TemporaryDirectory() as directory:
   browser=BoundBrowser();browser.changed=False
   browser.snapshot.update(page_id='native',native_receipt_required=True)
   browser.snapshot['frames'][0]['text']='Platform submission form'
   engine=core.Engine(directory,browser)
   with self.assertRaises(ValueError):engine.snapshot('teacher',{'page_id':'native','native_scope':{}})
   with self.assertRaises(ValueError):engine.snapshot('teacher')
   selection={'view':'review_native_grade','read_only_row':'fixture'}
   with self.assertRaises(ValueError):engine.open_native_review('student',selection)
   engine.open_native_review('teacher',selection)
   snap=engine.snapshot('teacher',{'page_id':'native'})
   args={'snapshot_id':snap['snapshot_id'],'kind':'grade','action_id':'f0:a0','context':{'course':'Course','assignment':'Assignment','student':'Student'},
         'changes':[{'control_id':'f0:c0','value':'81'}],'max_score':100}
   with self.assertRaises(ValueError):engine.prepare('teacher',{**args,'context':{**args['context'],'student':'Other'}})
   browser.snapshot['frames'][0]['controls'].append({'key':'f0:o7','purpose':'score','writable':True,'value':'0',
     'max':'6.7','counts_toward_total':True,'binding':{'id':'score7','name':'score7','objective_menu':True,'question':7,'ceiling':'6.7'},
     'platform_choices':['0','6.7']})
   browser.snapshot['frames'][0]['review_limits']['total_terms'].append({'id':'score7','name':'score7','value':'0'})
   scoped=engine.snapshot('teacher',{'page_id':'native'})
   changes={'snapshot_id':scoped['snapshot_id'],'changes':args['changes']+[{'control_id':'f0:o7','value':'6.7'}]}
   preview=engine.prepare('teacher',{**args,**changes})
   self.assertEqual(preview['preview']['review_policy']['final_score'],'87.7')
   changes['changes'][1]['value']='1.3'
   with self.assertRaisesRegex(ValueError,'exact provider choice'):engine.prepare('teacher',{**args,**changes})
   self.assertEqual(browser.writes,0)
   first=engine.prepare('teacher',args)
   args['changes'][0]['value']='82'
   other=engine.prepare('teacher',args)
   browser.changed=True
   with self.assertRaisesRegex(ValueError,'roster changed'):engine.execute('teacher',{'operation_id':first['operation_id']})
   self.assertEqual(browser.writes,0)
   browser.changed=False
   completed=engine.execute('teacher',{'operation_id':first['operation_id']})
   self.assertEqual(completed['state'],'completed')
   self.assertEqual(completed['result']['receipt_state'],'SUBMITTED_VERIFIED')
   self.assertTrue(engine.execute('teacher',{'operation_id':first['operation_id']})['replayed'])
   with self.assertRaisesRegex(ValueError,'already has a grading attempt'):engine.execute('teacher',{'operation_id':other['operation_id']})
   self.assertEqual(browser.writes,1)
   restarted=core.Engine(directory,browser)
   with self.assertRaisesRegex(ValueError,'Reopen'):restarted.snapshot('teacher',{'page_id':'native'})
 def test_unexpected_platform_return_cannot_be_reconciled_as_authorized_success(self):
  with tempfile.TemporaryDirectory() as directory:
   browser=ReviewBrowser();engine=core.Engine(directory,browser);plan=prepare(engine,'80')
   evidence={'verified':False,'native_submit_acknowledged':True,'unexpected_platform_return':True}
   with engine.db() as db:db.execute("UPDATE operations SET state='unknown',result=? WHERE id=?",(core.encode(evidence),plan['operation_id']))
   result=engine.reconcile('teacher',{'operation_id':plan['operation_id']})
   self.assertEqual(result['state'],'unknown');self.assertEqual(result['result'],evidence);self.assertEqual(browser.writes,0)
 def test_return_approval_precedes_writes_and_reuses_same_operation(self):
  with tempfile.TemporaryDirectory() as directory:
   browser=ReviewBrowser();engine=core.Engine(directory,browser);plan=prepare(engine)
   self.assertEqual(plan['required_teacher_approvals'],['teacher-return'])
   with self.assertRaisesRegex(ValueError,'return authorization'):engine.execute('teacher',{'operation_id':plan['operation_id']})
   self.assertEqual(engine.get('teacher',plan['operation_id'])[1],'prepared');self.assertEqual(browser.writes,0)
   args={'operation_id':plan['operation_id'],'confirmation':'user-approved-teacher-return'}
   self.assertEqual(engine.execute('teacher',args)['state'],'completed');engine.execute('teacher',args)
   self.assertEqual(browser.writes,1);self.assertTrue(browser.executed['review_policy']['allow_return'])
 def test_explicit_return_and_zero_scope_needs_no_second_approval(self):
  with tempfile.TemporaryDirectory() as directory:
   browser=ReviewBrowser();engine=core.Engine(directory,browser)
   plan=prepare(engine,'0',allow_platform_return=True,allow_zero_grade=True)
   self.assertFalse(plan['requires_user_confirmation']);self.assertEqual(plan['required_teacher_approvals'],[])
   self.assertEqual(engine.execute('teacher',{'operation_id':plan['operation_id']})['state'],'completed');self.assertEqual(browser.writes,1)
 def test_combined_zero_and_return_must_authorize_both_effects(self):
  with tempfile.TemporaryDirectory() as directory:
   browser=ReviewBrowser();engine=core.Engine(directory,browser);plan=prepare(engine,'0');args={'operation_id':plan['operation_id']}
   self.assertEqual(plan['required_teacher_approvals'],['teacher-return','teacher-zero-grade'])
   for confirmation in ('user-approved-teacher-return','user-approved-zero-grade','user-approved-final-submission'):
    with self.assertRaises(ValueError):engine.execute('teacher',{**args,'confirmation':confirmation})
   self.assertEqual(browser.writes,0)
   self.assertEqual(engine.execute('teacher',{**args,'confirmation':'user-approved-zero-grade-and-return'})['state'],'completed')
 def test_incomplete_grading_is_not_an_approval_bypass(self):
  with tempfile.TemporaryDirectory() as directory:
   browser=ReviewBrowser();browser.snapshot['frames'][0]['review_limits']['required_scores'].append({'id':'score2','value':''})
   engine=core.Engine(directory,browser)
   with self.assertRaisesRegex(ValueError,'complete the missing grading'):prepare(engine,'0',allow_platform_return=True,allow_zero_grade=True)
   self.assertEqual(browser.writes,0)
   with engine.db() as db:self.assertEqual(db.execute('SELECT count(*) FROM operations').fetchone()[0],0)
 def test_teacher_approval_inputs_are_not_student_tool_arguments(self):
  teacher={t['name']:t['inputSchema'] for t in client.tools('teacher')};student={t['name']:t['inputSchema'] for t in client.tools('student')}
  self.assertIn('allow_platform_return',teacher['prepare_plan']['properties']);self.assertNotIn('allow_platform_return',student['prepare_plan']['properties'])
  self.assertEqual(student['execute_plan']['properties']['confirmation']['enum'],['user-approved-final-submission'])
 def test_teacher_grade_script_snapshot_is_passive_and_fails_closed(self):
  with tempfile.TemporaryDirectory() as directory:
   browser=browser_module.Browser(directory)
   process=subprocess.run([browser.node(),str(ROOT/'tests/fixtures/chaoxing-grade-assets.cjs'),str(browser.package()),browser.browser_path()],capture_output=True,text=True,encoding='utf-8',timeout=100,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
   self.assertEqual(process.returncode,0,process.stderr)
   self.assertEqual(json.loads(process.stdout),{'snapshots':True,'requests_unchanged':True,'cases':32})
 def test_real_chromium_native_teacher_submit_and_next_comments_readback(self):
  with tempfile.TemporaryDirectory() as directory:
   browser=browser_module.Browser(directory)
   process=subprocess.run([browser.node(),str(ROOT/'tests/fixtures/chaoxing-review.cjs'),str(browser.package()),browser.browser_path(),str(Path(directory)/'profile')],capture_output=True,text=True,encoding='utf-8',timeout=100)
   self.assertEqual(process.returncode,0,process.stderr);result=json.loads(process.stdout)
   self.assertEqual(result['native_writes'],6);self.assertEqual(result['grade_actions'],2);self.assertTrue(result['identity_mismatch_rejected']);self.assertTrue(result['zero_and_return_modals']);self.assertTrue(result['incomplete_and_spoofed_modal_rejected']);self.assertTrue(result['negative_or_missing_acknowledgement_rejected'])
 def test_plan_preserves_native_binding_and_enforces_each_question_limit(self):
  class Browser:
   def account_generation(self):return 'synthetic-generation'
   def call(self,role,op,args):return copy.deepcopy(self.snapshot)
  browser=Browser();browser.snapshot={'url':'https://mooc2-ans.chaoxing.com/mooc2-ans/work/library/review-work?student=synthetic','session':'synthetic-session','account_generation':'synthetic-generation','fingerprint':'synthetic-fingerprint','frames':[{'index':0,'text':'测试课程 作业一 学生甲','review_limits':{'full_score':'100','passing_score':'0','total_score':'0','required_scores':[{'id':'score101','value':'0'}],'total_terms':[{'id':'score101','value':'0'}]},'controls':[{'key':'f0:c0','label':'第一题评分','purpose':'score','writable':True,'value':'0','max':'7.5','counts_toward_total':True,'binding':{'id':'score101','name':'score101'}}],'actions':[{'key':'f0:a0','label':'提交','kind':'grade','native':{'handler':'markAction','mode':1,'after_submit':'stay'}}]}]}
  with tempfile.TemporaryDirectory() as directory:
   engine=core.Engine(directory,browser);snap=engine.snapshot('teacher')
   args={'snapshot_id':snap['snapshot_id'],'kind':'grade','action_id':'f0:a0','changes':[{'control_id':'f0:c0','value':'7'}],'max_score':100,'context':{'course':'测试课程','assignment':'作业一','student':'学生甲'}}
   prepared=engine.prepare('teacher',args);self.assertEqual(prepared['preview']['expected'][0]['binding']['id'],'score101');self.assertEqual(prepared['preview']['expected'][0]['purpose'],'score')
   self.assertFalse(prepared['requires_user_confirmation']);args['changes'][0]['value']='8'
   with self.assertRaisesRegex(ValueError,'outside'):engine.prepare('teacher',args)
