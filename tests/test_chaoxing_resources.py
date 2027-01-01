from pathlib import Path
import base64,importlib.util,io,json,subprocess,sys,tempfile,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];SERVICE=ROOT/'services/chaoxing-browser'
def load(name,path):
 spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
client=load('cx_resource_client',ROOT/'plugins/chaoxing-toolbox/main.py');browser_module=load('cx_resource_browser',SERVICE/'browser.py')
core=load('cx_resource_core',SERVICE/'core.py')
class ResourceTests(unittest.TestCase):
 def test_download_client_requires_fixed_request_binding_capability(self):
  with tempfile.TemporaryDirectory() as directory:
   home=Path(directory);runtime=home/'run/chaoxing-browser/runtime.json';runtime.parent.mkdir(parents=True)
   runtime.write_text(json.dumps({'service':'chaoxing-browser','port':1234,'instance':'fixture','token':'synthetic'}))
   health={'service':'chaoxing-browser','instance':'fixture','account_scope':'shared','background_browser':True,
           'automatic_background':True,'page_resources':True,'source_images':True,'native_teacher_review':True,
           'quiet_browser':True,'empty_page_recovery':True,'official_site_families':['chaoxing.com','xuexitong.com'],
           'student_resource_download':True}
   with patch.object(client.urllib.request,'build_opener') as build:
    build.return_value.open.return_value=io.BytesIO(json.dumps(health).encode())
    with self.assertRaisesRegex(ValueError,'student_resource_request_binding'):
     client.dispatch(home,'student','download_resource',{'page_id':'fixture-page','resource_id':'a'*64,'request_id':'request-fixture'})
    build.return_value.open.assert_called_once()
 def test_real_chromium_preview_page_media_and_readonly_resources(self):
  with tempfile.TemporaryDirectory() as directory:
   browser=browser_module.Browser(directory)
   try:node,exe=browser.node(),browser.browser_path()
   except ValueError as error:self.skipTest(str(error))
   process=subprocess.run([node,str(ROOT/'tests/fixtures/chaoxing-resources.cjs'),str(browser.package()),exe,str(Path(directory)/'profile')],capture_output=True,text=True,encoding='utf-8',timeout=65)
   self.assertEqual(process.returncode,0,process.stderr);self.assertEqual(json.loads(process.stdout)['writes'],0)
 def test_mcp_returns_media_diagnostics_and_embedded_binary_without_data_in_text(self):
  cases=[('image/png','screenshot','image'),('application/pdf','read_resource','resource')]
  for mime,name,kind in cases:
   with self.subTest(mime=mime):
    data={'page_id':'fixture-page','resource_id':'fixture-resource','mimeType':mime,'data':base64.b64encode(b'synthetic bytes').decode(),'diagnostics':{'method':'cdp'}}
    request=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{}},{'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':name,'arguments':{'page_id':'fixture-page',**({'resource_id':'fixture-resource'} if name=='read_resource' else {})}}}]
    output=io.StringIO()
    with patch.object(client,'call',return_value=data),patch.object(sys,'stdin',io.StringIO('\n'.join(json.dumps(x) for x in request))),patch.object(sys,'stdout',output):client.serve(Path('.'),'teacher')
    response=json.loads(output.getvalue().splitlines()[1])['result'];self.assertFalse(response['isError'])
    self.assertEqual(response['content'][1]['type'],kind);self.assertNotIn(data['data'],response['content'][0]['text']);self.assertIn('diagnostics',response['content'][0]['text'])
 def test_resource_tool_refuses_caller_urls_before_service_call(self):
  with patch.object(client,'call') as call:
   with self.assertRaises(ValueError):client.dispatch(Path('.'),'teacher','read_resource',{'page_id':'p','resource_id':'r','url':'https://outside.invalid'})
   call.assert_not_called()
 def test_bound_page_plan_ignores_another_active_tab_and_does_not_repeat_write(self):
  class Browser:
   def __init__(self):self.writes=0;self.selected=[]
   def account_generation(self):return 'account-generation'
   def call(self,role,operation,args):
    if operation=='inspect':
     self.selected.append(args)
     if args.get('page_id')!='owned-tab':raise ValueError('Wrong active tab must not be read')
     return {'url':'https://mooc1.chaoxing.com/work/view','page_id':'owned-tab','session':'current-user','account_generation':'account-generation','fingerprint':'fixture-state','frames':[{'text':'Course Assignment Student','controls':[{'key':'f0:c0','purpose':'score','writable':True,'value':'0','max':'100'}],'actions':[{'key':'f0:a0','kind':'grade','label':'保存评分'}]}]}
    self.writes+=1;self.asserted_page=args['page_id'];return {'verified':True}
  with tempfile.TemporaryDirectory() as directory:
   browser=Browser();engine=core.Engine(directory,browser);snap=engine.snapshot('teacher',{'page_id':'owned-tab'})
   plan=engine.prepare('teacher',{'snapshot_id':snap['snapshot_id'],'kind':'grade','action_id':'f0:a0','context':{'course':'Course','assignment':'Assignment','student':'Student'},'changes':[{'control_id':'f0:c0','value':'88'}],'max_score':100})
   self.assertEqual(plan['preview']['page_id'],'owned-tab')
   args={'operation_id':plan['operation_id']};self.assertEqual(engine.execute('teacher',args)['state'],'completed');engine.execute('teacher',args)
   self.assertEqual(browser.writes,1);self.assertEqual(browser.asserted_page,'owned-tab');self.assertTrue(all(r=={'page_id':'owned-tab'} for r in browser.selected))
 def test_new_client_refuses_old_resource_service_before_post(self):
  with tempfile.TemporaryDirectory() as directory:
   home=Path(directory);runtime=home/'run/chaoxing-browser/runtime.json';runtime.parent.mkdir(parents=True);runtime.write_text(json.dumps({'service':'chaoxing-browser','port':1234,'instance':'fixture','token':'synthetic'}))
   class Response(io.BytesIO):
    def __enter__(self):return self
    def __exit__(self,*unused):self.close()
   class Opener:
    def __init__(self):self.requests=[]
    def open(self,request,timeout):
     self.requests.append(request);return Response(json.dumps({'service':'chaoxing-browser','instance':'fixture','account_scope':'shared','background_browser':True,'automatic_background':True}).encode())
   opener=Opener()
   with patch.object(client.urllib.request,'build_opener',return_value=opener):
    with self.assertRaisesRegex(ValueError,'bound pages'):client.dispatch(home,'teacher','list_pages',{})
   self.assertEqual(len(opener.requests),1);self.assertEqual(opener.requests[0].get_method(),'GET')
 def test_new_client_refuses_composited_image_service_before_post(self):
  with tempfile.TemporaryDirectory() as directory:
   home=Path(directory);runtime=home/'run/chaoxing-browser/runtime.json';runtime.parent.mkdir(parents=True)
   runtime.write_text(json.dumps({'service':'chaoxing-browser','port':1234,'instance':'fixture','token':'synthetic'}))
   health={'service':'chaoxing-browser','instance':'fixture','account_scope':'shared','background_browser':True,'automatic_background':True,'page_resources':True}
   with patch.object(client.urllib.request,'build_opener') as build:
    build.return_value.open.return_value=io.BytesIO(json.dumps(health).encode())
    with self.assertRaisesRegex(ValueError,'complete source-image'):client.dispatch(home,'teacher','read_resource',{'page_id':'p','resource_id':'r'})
    build.return_value.open.assert_called_once()
    self.assertEqual(build.return_value.open.call_args.args[0].get_method(),'GET')
 def test_new_client_refuses_service_without_native_teacher_review_before_post(self):
  with tempfile.TemporaryDirectory() as directory:
   home=Path(directory);runtime=home/'run/chaoxing-browser/runtime.json';runtime.parent.mkdir(parents=True)
   runtime.write_text(json.dumps({'service':'chaoxing-browser','port':1234,'instance':'fixture','token':'synthetic'}))
   health={'service':'chaoxing-browser','instance':'fixture','account_scope':'shared','background_browser':True,'automatic_background':True,'page_resources':True,'source_images':True}
   with patch.object(client.urllib.request,'build_opener') as build:
    build.return_value.open.return_value=io.BytesIO(json.dumps(health).encode())
    with self.assertRaisesRegex(ValueError,'native teacher review'):client.dispatch(home,'teacher','inspect_page',{})
    build.return_value.open.assert_called_once();self.assertEqual(build.return_value.open.call_args.args[0].get_method(),'GET')
