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
