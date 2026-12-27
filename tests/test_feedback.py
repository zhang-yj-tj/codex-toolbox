from pathlib import Path
import base64
import copy
import html
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import importlib.util
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.parse import parse_qs,urlsplit
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "plugins/plugin-importer"
spec = importlib.util.spec_from_file_location("feedback_tested",ENTRY / "feedback.py")
feedback = importlib.util.module_from_spec(spec)
spec.loader.exec_module(feedback)
CATALOG = {"marketplace":"codex-toolbox","marketplace_source":feedback.SOURCE,
           "plugins":[{"id":"watermarks-remover","version":"0.1.0"}]}
REPORT = {"plugin_id":"watermarks-remover","plugin_version":"0.1.0","signature":"fixture-clean-failure",
          "summary":"合成的清理失败","steps":["运行隔离夹具"],"expected":"生成清理结果","actual":"返回错误",
          "error":"Authorization: Bearer synthetic-secret\nhttps://example.test/path?token=synthetic-token\nC:\\Users\\Test\\private.txt"}
PROOF={'passed':True,'original_reproduction':'Synthetic original failure reproduced in the isolated fixture','after_fix':'The exact synthetic reproduction passes after the fix','method':'isolated integration fixture'}


class FakeGogs:
    def __init__(self):
        self.issue = None
        self.posts = 0
        self.closes = 0
        self.drop = False
        self.offline = False
        self.edits=0;self.appends=0

    def find(self,report_id):
        if self.offline:
            raise ValueError("offline")
        return copy.deepcopy(self.issue)

    def status(self,number,report_id):
        return self.find(report_id)

    def create(self,record):
        self.posts += 1
        self.issue = {"number":1,"url":feedback.ORIGIN + feedback.REPO + "/issues/1","state":"open","title":record['title'],'body':record['body'],"comments":[]}
        if self.drop:
            raise TimeoutError("response lost")

    def close(self,record):
        self.closes += 1
        self.issue["state"] = "closed"
        if self.drop:
            raise TimeoutError("response lost")
    def update(self,record):
        if self.issue['body']!=record['body'] or self.issue['title']!=record['title']:self.edits+=1
        self.issue.update(body=record['body'],title=record['title'])
        if self.drop:raise TimeoutError('response lost')
    def append(self,record):
        marker='PLUGIN-FEEDBACK-UPDATE: '+record['update_digest']
        if not any(marker in value for value in self.issue['comments']):self.appends+=1;self.issue['comments'].append(marker+'\n\n'+record['update_body'])
        if self.drop:raise TimeoutError('response lost')
    def reopen(self,record):
        self.issue['state']='open'
        if self.drop:raise TimeoutError('response lost')


class FeedbackTests(unittest.TestCase):
    def test_patch_preserves_code_and_survives_missing_issue_authentication(self):
        diff = "--- a/plugins/demo/main.py\n+++ b/plugins/demo/main.py\n@@ -1 +1 @@\n-return 0\n+return 1\n"
        patch = {'base_commit': 'a'*40, 'candidate_version': '0.3.11',
                 'validation': 'Fixture returned 1 after replay', 'diff': diff}
        report = self.engine.draft({**REPORT, 'patch': patch}, CATALOG)
        self.assertIn(diff, report['body'])
        self.assertIn('0.3.11', report['body'])
        self.engine.submit(report['id'])
        with self.assertRaises(PermissionError), unittest.mock.patch.object(self.remote, 'status', side_effect=PermissionError):
            self.engine.update(report['id'], {'patch': patch})
        saved = self.engine.load(report['id'])['patch_draft']
        self.assertEqual(saved['state'], 'not_submitted')
        self.assertIn(diff, saved['body'])
        self.assertEqual(self.remote.appends, 0)
        self.remote.drop = True
        result = self.engine.update(report['id'], {'patch': patch})
        self.assertIn(diff, self.remote.issue['comments'][-1])
        self.assertNotIn('patch_draft', result)
        self.assertEqual(result['state'], 'open')
        with unittest.mock.patch.object(self.remote, 'append', side_effect=lambda row:
                self.remote.issue['comments'].append('PLUGIN-FEEDBACK-UPDATE: ' + row['update_digest'])):
            partial = self.engine.update(report['id'], {'patch': {**patch, 'candidate_version': '0.3.13'}})
            self.assertEqual(partial['state'], 'update_unknown')
            self.assertIn('0.3.13', partial['patch_draft']['body'])
        newer = {**patch, 'candidate_version': '0.3.12'}
        duplicate = self.engine.draft({**REPORT, 'patch': newer}, CATALOG)
        self.assertTrue(duplicate['duplicate'])
        self.assertIn('0.3.12', duplicate['patch_draft']['body'])
        self.assertIn(diff, duplicate['patch_draft']['body'])
        self.assertEqual(self.remote.posts, 1)
        for bad in ('+password=synthetic', '+Bearer synthetic', '+person@example.test'):
            with self.assertRaises(ValueError):
                self.engine.draft({**REPORT, 'patch': {**patch, 'diff': diff.replace('+return 1', bad)}}, CATALOG)
        with self.assertRaises(ValueError):
            self.engine.update(report['id'], {'patch': {**patch, 'diff': 'a fix is planned'}})

    def test_public_patch_allows_only_credential_lookups_without_embedded_values(self):
        header = "--- a/plugins/demo/login.py\n+++ b/plugins/demo/login.py\n@@ -1 +1,2 @@\n-    return None\n"
        diff = header + '+    token = load_saved_credential()\n+    password = os.environ.get("SERVICE_LOGIN")\n'
        detail = {'base_commit': 'b'*40, 'candidate_version': '0.3.11', 'validation': 'Isolated fixture', 'diff': diff}
        report = self.engine.draft({**REPORT, 'patch': detail}, CATALOG)
        self.assertIn(diff, report['body'])
        self.engine.submit(report['id'])
        self.assertIn(diff, self.remote.issue['body'])
        updated = diff.replace('load_saved_credential()', 'os.environ["SERVICE_TOKEN"]').replace(
            'os.environ.get("SERVICE_LOGIN")', 'os.getenv("SERVICE_LOGIN")')
        self.engine.update(report['id'], {'patch': {**detail, 'diff': updated}})
        self.assertIn(updated, self.remote.issue['comments'][-1])
        # Construct synthetic rejection cases without embedding credential-shaped assignments in source.
        def fixture_assignment(field, expression):
            return field + ' = ' + expression

        def fixture_literal(field, value):
            return fixture_assignment(field, json.dumps(value))

        fake_url = 'https://' + 'admin:private' + '@example.test/path?key=x'
        fake_key_header = '-----BEGIN ' + 'PRIVATE KEY-----'
        for source in (fixture_literal('token', 'sample-private-value'),
                       fixture_literal('password', 'sample-saved-value'),
                       fixture_literal('cookie', 'session-value'),
                       fixture_literal('secret', 'saved-value'),
                       fixture_assignment('password', 'os.environ.get("NAME", "insecure-default")'),
                       fixture_assignment('token', 'load_saved_credential("unsafe-argument")'),
                       fixture_assignment('password', 'os.getenv("NAME") # ' + 'password' + '=' + 'extra-value'),
                       fixture_assignment('token', 'load_saved_credential(); other = "embedded-value"'),
                       fixture_assignment('token', 'os.environ["NAME"] or "fallback-value"'),
                       fixture_literal('path', fake_url),
                       fixture_literal('text', fake_key_header), 'GIT binary patch'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                feedback.patch_markdown({**detail, 'diff': header + '+    ' + source + '\n'})
        with self.assertRaises(ValueError):
            feedback.patch_markdown({**detail, 'diff': diff.replace('login.py', 'login.txt')})

    def test_independent_report_locks_and_invalid_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            with feedback.lock(Path(folder), "a"*32):
                with feedback.lock(Path(folder), "b"*32):
                    self.assertTrue((Path(folder) / ("b"*32 + ".lock")).is_file())
                with patch.object(feedback.time, "monotonic", side_effect=[0, 15]):
                    with self.assertRaises(feedback.FeedbackBusy):
                        with feedback.lock(Path(folder), "a"*32):
                            self.fail("Same report dispatched twice")
            with self.assertRaises(ValueError):
                with feedback.lock(Path(folder), "../escape"):
                    self.fail("Unexpected lock path")

    def test_closed_issue_supplement_reopens_and_invalidates_old_close_evidence(self):
        record=self.draft();self.engine.submit(record['id'])
        self.engine.prepare_close(record['id'],{'resolution':'fixture fixed','validation':'original replay passed','verification':PROOF})
        self.engine.close(record['id']);self.assertEqual(self.remote.issue['state'],'closed')
        self.remote.drop=True
        result=self.engine.update(record['id'],{'append':'Actual later replay still fails; keep investigating'})
        self.assertEqual(result['state'],'open');self.assertEqual(self.remote.issue['state'],'open')
        for key in ('close_body','close_digest','verification'):self.assertNotIn(key,result)
        with self.assertRaises(ValueError):self.engine.close(record['id'])
        self.engine.update(record['id'],{'append':'Actual later replay still fails; keep investigating'})
        self.assertEqual((self.remote.posts,self.remote.appends),(1,1))

    def test_resubmitting_closed_report_reopens_without_creating_another_issue(self):
        record=self.draft();self.engine.submit(record['id']);self.remote.issue['state']='closed'
        self.assertEqual(self.engine.sync(record['id'])['state'],'closed')
        self.assertEqual(self.engine.submit(record['id'])['state'],'open');self.assertEqual(self.remote.posts,1)

    def test_pending_supplement_is_not_completed_while_remote_issue_stays_closed(self):
        record=self.draft();self.engine.submit(record['id']);self.remote.issue['state']='closed'
        with patch.object(self.remote,'reopen',side_effect=ValueError('unavailable')):
            result=self.engine.update(record['id'],{'append':'New unresolved observation'})
        self.assertEqual(result['state'],'update_unknown');self.assertIn('pending_update',result)
        self.assertEqual(self.engine.sync(record['id'])['state'],'update_unknown')
        self.assertEqual(self.engine.update(record['id'],{'append':'New unresolved observation'})['state'],'open')
        self.assertEqual(self.remote.appends,1)

    def test_detailed_issue_edits_and_supplements_do_not_create_duplicate_issues(self):
        record=self.draft();self.engine.submit(record['id']);self.remote.drop=True
        updated=self.engine.update(record['id'],{'sections':{'reproduction':{'reproduced':True,'steps':['isolated trigger'],'method':'fixture'},'root_cause':'Confirmed fixture cause','fix_plan':'Change the bound parser then replay the fixture'}})
        self.assertEqual(updated['state'],'open');self.assertIn('Confirmed fixture cause',self.remote.issue['body'])
        self.engine.update(record['id'],{'append':'Synthetic retest detail and remaining uncertainty'})
        self.engine.update(record['id'],{'append':'Synthetic retest detail and remaining uncertainty'})
        self.assertEqual((self.remote.posts,self.remote.edits,self.remote.appends),(1,1,1))
        with self.assertRaisesRegex(ValueError,'FIX_NOT_VERIFIED'):self.engine.prepare_close(record['id'],{'resolution':'proposed fix','validation':'unit test only, original scenario not retested'})
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="toolbox-feedback-test-")
        self.home = Path(self.temp.name)
        self.remote = FakeGogs()
        self.engine = feedback.Feedback(self.home,self.remote)

    def tearDown(self):
        self.temp.cleanup()

    def draft(self):
        return self.engine.draft(copy.deepcopy(REPORT),CATALOG)

    def test_draft_is_local_deduplicated_redacted_then_submission_needs_no_approval(self):
        first = self.draft();second = self.draft()
        self.assertEqual(first["id"],second["id"])
        self.assertTrue(second["duplicate"])
        content = first["body"]
        for secret in ["synthetic-secret","synthetic-token","C:\\Users\\Test"]:
            self.assertNotIn(secret,content)
        self.assertNotIn("branch",first)
        self.assertEqual(self.remote.posts,0)
        edited = copy.deepcopy(REPORT);edited["summary"] = "修正后的故障描述"
        revised = self.engine.draft(edited,CATALOG)
        self.assertTrue(revised["revised"])
        self.assertEqual(revised["id"],first["id"])
        with self.assertRaises(ValueError):
            self.engine.submit(first["id"],first["submit_digest"])
        self.assertEqual(self.remote.posts,0)
        self.assertEqual(self.engine.submit(first['id'])['state'],'open');self.assertEqual(self.remote.posts,1)

    def test_automatic_submission_and_verified_close_each_execute_once(self):
        record = self.draft()
        opened = self.engine.submit(record["id"])
        self.assertEqual(opened["state"],"open")
        self.engine.submit(record["id"],record["submit_digest"])
        with self.assertRaises(ValueError):
            self.engine.prepare_close(record["id"],{"resolution":"looks fixed"})
        plan = self.engine.prepare_close(record["id"],{"resolution":"修复了合成错误","validation":"隔离回归通过","fix_commit":"a"*40,'verification':PROOF})
        self.assertEqual(self.engine.sync(record["id"])["state"],"close_prepared")
        with self.assertRaises(ValueError):
            self.engine.close(record["id"],record["submit_digest"])
        self.assertEqual(self.remote.closes,0)
        self.assertEqual(self.engine.close(record["id"])["state"],"closed")
        self.engine.close(record["id"],plan["close_digest"])
        self.assertEqual((self.remote.posts,self.remote.closes),(1,1))

    def test_report_or_resolution_changes_invalidate_previous_approval(self):
        record = self.draft()
        changed = self.engine.load(record["id"])
        changed["body"] += "\nnew public content"
        self.engine.save(changed)
        with self.assertRaises(ValueError):
            self.engine.submit(record["id"],record["submit_digest"])
        self.engine.save(record)
        self.engine.submit(record["id"],record["submit_digest"])
        plan = self.engine.prepare_close(record["id"],{"resolution":"fixed","validation":"test passed",'verification':PROOF})
        changed = copy.deepcopy(plan);changed["close_body"] += "\nchanged"
        self.engine.save(changed)
        with self.assertRaises(ValueError):
            self.engine.close(record["id"],plan["close_digest"])
        self.assertEqual(self.remote.closes,0)

    def test_response_loss_restart_and_readonly_sync_do_not_repeat_mutations(self):
        record = self.draft();self.remote.drop = True
        self.assertEqual(self.engine.submit(record["id"],record["submit_digest"])["state"],"open")
        restarted = feedback.Feedback(self.home,self.remote)
        restarted.submit(record["id"],record["submit_digest"])
        plan = restarted.prepare_close(record["id"],{"resolution":"fixed","validation":"test passed",'verification':PROOF})
        self.assertEqual(restarted.close(record["id"],plan["close_digest"])["state"],"closed")
        self.assertEqual((self.remote.posts,self.remote.closes),(1,1))

    def test_unknown_submission_never_automatically_reposts(self):
        record = self.draft()
        def uncertain(value):
            self.remote.posts += 1
            self.remote.offline = True
            raise TimeoutError()
        self.remote.create = uncertain
        result = self.engine.submit(record["id"],record["submit_digest"])
        self.assertEqual(result["state"],"submit_unknown")
        self.remote.offline = False
        self.assertEqual(self.engine.submit(record["id"],record["submit_digest"])["state"],"submit_unknown")
        self.assertEqual(self.remote.posts,1)

    def test_new_plugin_version_only_suggests_validation_and_never_closes(self):
        record = self.draft()
        self.engine.submit(record["id"],record["submit_digest"])
        updated = copy.deepcopy(CATALOG);updated["plugins"][0]["version"] = "0.1.1"
        pending = self.engine.check(updated)
        self.assertTrue(pending[0]["version_changed"])
        self.assertTrue(pending[0]["needs_actual_validation"])
        self.assertFalse(pending[0]["close_requires_human_confirmation"])
        self.assertEqual(self.remote.closes,0)

    def test_cli_local_draft_and_missing_confirmation_do_not_require_real_credentials(self):
        repo = self.home / "catalog-repo"; (repo / "catalog").mkdir(parents=True)
        (repo / "catalog/catalog.json").write_text(json.dumps(CATALOG),encoding="utf-8")
        report = self.home / "report.json";report.write_text(json.dumps(REPORT),encoding="utf-8")
        data = self.home / "data"
        command = [sys.executable,"-B",str(ENTRY / "main.py"),"feedback"]
        result = subprocess.run(command + ["draft","--repo",str(repo),"--input",str(report),"--feedback-home",str(data)],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        record = json.loads(result.stdout)
        result = subprocess.run(command + ["submit","--id",record["id"],"--feedback-home",str(data),"--credential-file",str(self.home / "not-created.dpapi")],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,1)
        self.assertIn("Isolated credential mode",result.stdout)
        self.assertFalse((self.home / "not-created.dpapi").exists())


class NativeFormTests(unittest.TestCase):
    def test_real_http_cookie_csrf_redirect_create_close_protocol_and_duplicate_recovery(self):
        issues = {}
        counts = {"create":0,"close":0,'edit':0,'append':0,'reopen':0}
        auth = "Basic " + base64.b64encode(b"zhang-yj:synthetic-only").decode()
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*unused):pass
            def reply(self,body,status=200,location=None):
                data = body.encode()
                self.send_response(status)
                self.send_header("Set-Cookie","fixture_csrf=1; Path=/")
                self.send_header("Content-Type","text/html; charset=utf-8")
                self.send_header("Content-Length",str(len(data)))
                if location:self.send_header("Location",location)
                self.end_headers();self.wfile.write(data)
            def do_GET(self):
                if self.headers.get("Authorization") != auth:return self.reply("auth",401)
                path = urlsplit(self.path).path
                token = '<input type="hidden" name="_csrf" value="fixture-token">'
                if path == feedback.REPO + "/issues/new":return self.reply(token)
                if path == feedback.REPO + "/issues":
                    state = parse_qs(urlsplit(self.path).query).get("state",["open"])[0]
                    page = parse_qs(urlsplit(self.path).query).get("page",["1"])[0]
                    links = ''.join(f'<a href="{feedback.REPO}/issues/{n}">{n}</a>' for n,v in issues.items() if v['state']==state) if page == "1" else ""
                    return self.reply(token + links)
                number = int(path.rsplit('/',1)[1]);item = issues[number]
                content = ''.join('<div class="raw-content hide">'+html.escape(x)+'</div>' for x in [item['body'],*item['comments']])
                value = "close" if item['state']=='open' else "reopen"
                edits=f'<span id="issue-title">{html.escape(item["title"])}</span><button id="save-edit-title" data-update-url="{feedback.REPO}/issues/{number}/title"></button><div class="edit-content-zone" data-update-url="{feedback.REPO}/issues/{number}/content"></div>'
                return self.reply(token+content+edits+f'<div id="status-button" data-status-val="{value}"></div>')
            def do_POST(self):
                data = parse_qs(self.rfile.read(int(self.headers['Content-Length'])).decode(),keep_blank_values=True)
                if self.headers.get('Authorization')!=auth or 'fixture_csrf=1' not in self.headers.get('Cookie','') or data.get('_csrf')!=['fixture-token']:
                    return self.reply('csrf/auth',403)
                if self.path == feedback.REPO + '/issues/new':
                    number=len(issues)+1;issues[number]={'body':data['content'][0],'title':data['title'][0],'state':'open','comments':[]};counts['create']+=1
                else:
                    number=int(self.path.split('/')[-2]);item=issues[number]
                    if self.path.endswith('/content'):item['body']=data['content'][0];counts['edit']+=1;return self.reply('{}')
                    if self.path.endswith('/title'):item['title']=data['title'][0];counts['edit']+=1;return self.reply('{}')
                    if data['content'][0]:item['comments'].append(data['content'][0])
                    if data.get('status')==['close']:item['state']='closed';counts['close']+=1
                    elif data.get('status')==['reopen']:item['state']='open';counts['reopen']+=1
                    else:counts['append']+=1
                return self.reply('',302,feedback.REPO+'/issues/'+str(number))
        server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread = threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            sys.path.insert(0,str(ROOT/'plugins/git-publisher'))
            from publisher import native_gogs
            with tempfile.TemporaryDirectory(prefix='feedback-native-http-') as directory,patch.object(native_gogs,'ORIGIN',f'http://127.0.0.1:{server.server_address[1]}'):
                engine=feedback.Feedback(directory,native_gogs.Gogs('synthetic-only'))
                record=engine.draft(copy.deepcopy(REPORT),CATALOG)
                self.assertEqual(engine.submit(record['id'],record['submit_digest'])['state'],'open')
                self.assertEqual(engine.sync(record['id'])['issue']['number'],1)
                self.assertEqual(engine.update(record['id'],{'title':'Synthetic detailed issue','sections':{'root_cause':'Synthetic parser cause','fix_plan':'Use the bound native action'}})['state'],'open')
                self.assertEqual(engine.update(record['id'],{'append':'Synthetic post-fix replay observations'})['state'],'open')
                plan=engine.prepare_close(record['id'],{'resolution':'fixture fixed','validation':'offline fixture passed','verification':PROOF})
                title=issues[1]['title'];issues[1]['title']='Changed original scenario'
                with self.assertRaisesRegex(ValueError,'ISSUE_CHANGED'):native_gogs.Gogs('synthetic-only').close(plan)
                self.assertEqual(counts['close'],0);issues[1]['title']=title
                self.assertEqual(engine.close(record['id'],plan['close_digest'])['state'],'closed')
                engine.close(record['id'],plan['close_digest'])
                self.assertEqual(counts,{'create':1,'close':1,'edit':2,'append':1,'reopen':0})
                self.assertEqual(len(issues[1]['comments']),2)
                result=engine.update(record['id'],{'append':'Later real scenario still fails'})
                self.assertEqual(result['state'],'open');self.assertEqual(issues[1]['state'],'open')
                self.assertEqual(counts['reopen'],1);self.assertEqual(counts['create'],1)
                engine.update(record['id'],{'append':'Later real scenario still fails'})
                self.assertEqual(counts['append'],2);self.assertEqual(counts['reopen'],1)
                issues[1]['state']='closed'
                self.assertEqual(engine.update(record['id'],{'sections':{'actual':'A new failing replay'}})['state'],'open')
                self.assertEqual(counts['reopen'],2)
        finally:
            server.shutdown();server.server_close();thread.join(timeout=5)
