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


class FakeGogs:
    def __init__(self):
        self.issue = None
        self.posts = 0
        self.closes = 0
        self.drop = False
        self.offline = False

    def find(self,report_id):
        if self.offline:
            raise ValueError("offline")
        return copy.deepcopy(self.issue)

    def status(self,number,report_id):
        return self.find(report_id)

    def create(self,record):
        self.posts += 1
        self.issue = {"number":1,"url":feedback.ORIGIN + feedback.REPO + "/issues/1","state":"open","comments":[]}
        if self.drop:
            raise TimeoutError("response lost")

    def close(self,record):
        self.closes += 1
        self.issue["state"] = "closed"
        if self.drop:
            raise TimeoutError("response lost")


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="toolbox-feedback-test-")
        self.home = Path(self.temp.name)
        self.remote = FakeGogs()
        self.engine = feedback.Feedback(self.home,self.remote)

    def tearDown(self):
        self.temp.cleanup()

    def draft(self):
        return self.engine.draft(copy.deepcopy(REPORT),CATALOG)

    def test_draft_is_local_deduplicated_redacted_and_requires_confirmation(self):
        first = self.draft();second = self.draft()
        self.assertEqual(first["id"],second["id"])
        self.assertTrue(second["duplicate"])
        content = first["body"]
        for secret in ["synthetic-secret","synthetic-token","C:\\Users\\Test"]:
            self.assertNotIn(secret,content)
        self.assertNotIn("branch",first)
        with self.assertRaises(ValueError):
            self.engine.submit(first["id"],None)
        self.assertEqual(self.remote.posts,0)
        edited = copy.deepcopy(REPORT);edited["summary"] = "修正后的故障描述"
        revised = self.engine.draft(edited,CATALOG)
        self.assertTrue(revised["revised"])
        self.assertEqual(revised["id"],first["id"])
        with self.assertRaises(ValueError):
            self.engine.submit(first["id"],first["submit_digest"])
        self.assertEqual(self.remote.posts,0)

    def test_approved_submission_and_approved_close_each_execute_once(self):
        record = self.draft()
        opened = self.engine.submit(record["id"],record["submit_digest"])
        self.assertEqual(opened["state"],"open")
        self.engine.submit(record["id"],record["submit_digest"])
        with self.assertRaises(ValueError):
            self.engine.prepare_close(record["id"],{"resolution":"looks fixed"})
        plan = self.engine.prepare_close(record["id"],{"resolution":"修复了合成错误","validation":"隔离回归通过","fix_commit":"a"*40})
        self.assertEqual(self.engine.sync(record["id"])["state"],"close_prepared")
        with self.assertRaises(ValueError):
            self.engine.close(record["id"],record["submit_digest"])
        self.assertEqual(self.remote.closes,0)
        self.assertEqual(self.engine.close(record["id"],plan["close_digest"])["state"],"closed")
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
        plan = self.engine.prepare_close(record["id"],{"resolution":"fixed","validation":"test passed"})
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
        plan = restarted.prepare_close(record["id"],{"resolution":"fixed","validation":"test passed"})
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
        self.assertTrue(pending[0]["close_requires_human_confirmation"])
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
        self.assertIn("human approval",result.stdout)
        self.assertFalse((self.home / "not-created.dpapi").exists())


class NativeFormTests(unittest.TestCase):
    def test_real_http_cookie_csrf_redirect_create_close_protocol_and_duplicate_recovery(self):
        issues = {}
        counts = {"create":0,"close":0}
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
                return self.reply(token+content+f'<div id="status-button" data-status-val="{value}"></div>')
            def do_POST(self):
                data = parse_qs(self.rfile.read(int(self.headers['Content-Length'])).decode(),keep_blank_values=True)
                if self.headers.get('Authorization')!=auth or 'fixture_csrf=1' not in self.headers.get('Cookie','') or data.get('_csrf')!=['fixture-token']:
                    return self.reply('csrf/auth',403)
                if self.path == feedback.REPO + '/issues/new':
                    number=len(issues)+1;issues[number]={'body':data['content'][0],'state':'open','comments':[]};counts['create']+=1
                else:
                    number=int(self.path.split('/')[-2]);item=issues[number]
                    if data['content'][0]:item['comments'].append(data['content'][0])
                    item['state']='closed';counts['close']+=1
                return self.reply('',302,feedback.REPO+'/issues/'+str(number))
        server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread = threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory(prefix='feedback-native-http-') as directory,patch.object(feedback,'ORIGIN',f'http://127.0.0.1:{server.server_address[1]}'):
                engine=feedback.Feedback(directory,feedback.Gogs('synthetic-only'))
                record=engine.draft(copy.deepcopy(REPORT),CATALOG)
                self.assertEqual(engine.submit(record['id'],record['submit_digest'])['state'],'open')
                self.assertEqual(engine.sync(record['id'])['issue']['number'],1)
                plan=engine.prepare_close(record['id'],{'resolution':'fixture fixed','validation':'offline fixture passed'})
                self.assertEqual(engine.close(record['id'],plan['close_digest'])['state'],'closed')
                engine.close(record['id'],plan['close_digest'])
                self.assertEqual(counts,{'create':1,'close':1})
                self.assertEqual(len(issues[1]['comments']),1)
        finally:
            server.shutdown();server.server_close();thread.join(timeout=5)
