from pathlib import Path
import copy
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "services/chaoxing-browser"
sys.path.insert(0,str(ROOT / "plugins/toolbox-manager"))
from toolbox.manager import Manager
from toolbox.services import runtime_path
from toolbox.storage import read_json


def load(name,path):
    spec = importlib.util.spec_from_file_location(name,path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


core = load("cx_core",SERVICE / "core.py")
browser_module = load("cx_browser",SERVICE / "browser.py")
client = load("cx_client",ROOT / "plugins/chaoxing-toolbox/main.py")


class FakeBrowser:
    def __init__(self):
        self.writes = 0
        self.fail = False
        self.verified = True
        self.generation = "fixture-generation"
        self.snapshot = {"url":"https://mooc1.chaoxing.com/mooc2/work/view?workId=fixture","session":"fixture-account",
            "account_generation":self.generation,"fingerprint":"fixture-state","frames":[{"text":"测试课程 作业一 学生甲","controls":[
                {"key":"f0:c0","value":"0","max":"100","purpose":"score","writable":True},
                {"key":"f0:c1","value":"","purpose":"answer","writable":True}],
                "actions":[{"key":"f0:a0","kind":"grade","label":"保存评分"},
                           {"key":"f0:a1","kind":"submit","label":"提交作业"},
                           {"key":"f0:a2","kind":"draft","label":"暂时保存"}]}]}

    def call(self,role,operation,args):
        if operation == "inspect":
            return copy.deepcopy(self.snapshot)
        if operation == "execute":
            self.writes += 1
            if self.fail:
                raise TimeoutError("private session URL should never escape")
        return {"verified":self.verified}

    def account_generation(self):
        return self.generation

    def account_action(self,role,action,request_id):
        self.generation = request_id
        self.snapshot["account_generation"] = self.generation
        return {"account_generation":self.generation}


class ChaoxingCoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="cx-offline-")
        self.browser = FakeBrowser()
        self.engine = core.Engine(self.temp.name,self.browser)

    def tearDown(self):
        self.temp.cleanup()

    def prepare(self,role="teacher",**overrides):
        snap = self.engine.snapshot(role)
        args = {"snapshot_id":snap["snapshot_id"],"kind":"grade","action_id":"f0:a0",
                "changes":[{"control_id":"f0:c0","value":"88"}],"max_score":100,
                "context":{"course":"测试课程","assignment":"作业一","student":"学生甲"}}
        if role == "student":
            args.update(kind="submit",action_id="f0:a1",changes=[],context={"course":"测试课程","assignment":"作业一"})
        args.update(overrides)
        return self.engine.prepare(role,args)

    def test_teacher_explicit_scope_has_no_extra_confirmation_and_duplicate_executes_once(self):
        first = self.prepare();second = self.prepare(rationale="Same request with additional explanation")
        self.assertEqual(first["operation_id"],second["operation_id"])
        self.assertFalse(first["requires_user_confirmation"])
        args = {"operation_id":first["operation_id"]}
        self.assertEqual(self.engine.execute("teacher",args)["state"],"completed")
        self.assertTrue(self.engine.execute("teacher",args)["replayed"])
        self.assertEqual(self.browser.writes,1)

    def test_student_final_submission_checkpoint_and_draft_has_none(self):
        plan = self.prepare("student")
        self.assertTrue(plan["requires_user_confirmation"])
        args = {"operation_id":plan["operation_id"]}
        with self.assertRaisesRegex(ValueError,"approval"):
            self.engine.execute("student",args)
        self.assertEqual(self.browser.writes,0)
        args["confirmation"] = "user-approved-final-submission"
        self.assertEqual(self.engine.execute("student",args)["state"],"completed")
        draft = self.prepare("student",kind="draft",action_id="f0:a2",changes=[{"control_id":"f0:c1","value":"answer"}])
        self.assertFalse(draft["requires_user_confirmation"])

    def test_lost_response_restart_and_reconcile_never_repeat_write(self):
        plan = self.prepare();args = {"operation_id":plan["operation_id"]}
        self.browser.fail = True
        result = self.engine.execute("teacher",args)
        self.assertEqual(result["state"],"unknown")
        self.assertNotIn("private",json.dumps(result))
        engine = core.Engine(self.temp.name,self.browser)
        self.assertEqual(engine.execute("teacher",args)["state"],"unknown")
        self.assertEqual(engine.reconcile("teacher",args)["state"],"completed")
        self.assertEqual(self.browser.writes,1)

    def test_crash_in_executing_is_unknown_after_restart(self):
        plan = self.prepare()
        with self.engine.db() as db:
            db.execute("UPDATE operations SET state='executing' WHERE id=?",(plan["operation_id"],))
        engine = core.Engine(self.temp.name,self.browser)
        self.assertEqual(engine.execute("teacher",{"operation_id":plan["operation_id"]})["state"],"unknown")
        self.assertEqual(self.browser.writes,0)

    def test_logout_invalidates_prepared_writes_for_both_roles_and_old_snapshots(self):
        teacher = self.prepare()
        student = self.prepare("student")
        snapshot = self.engine.snapshot("teacher")
        self.engine.account("student","logout",{"request_id":"manual-logout-request"})
        for role,plan in (("teacher",teacher),("student",student)):
            result = self.engine.execute(role,{"operation_id":plan["operation_id"],"confirmation":"user-approved-final-submission"})
            self.assertEqual(result["state"],"invalidated")
        with self.assertRaisesRegex(ValueError,"old account session"):
            self.prepare(snapshot_id=snapshot["snapshot_id"])
        self.assertEqual(self.browser.writes,0)

    def test_same_uid_after_new_login_cannot_execute_or_verify_old_plan(self):
        plan = self.prepare()
        self.browser.generation = "same-uid-new-session"
        with self.assertRaisesRegex(ValueError,"old account session"):
            self.engine.execute("teacher",{"operation_id":plan["operation_id"]})
        self.assertEqual(self.browser.writes,0)
        self.browser.generation = "fixture-generation"
        self.browser.fail = True
        self.assertEqual(self.engine.execute("teacher",{"operation_id":plan["operation_id"]})["state"],"unknown")
        self.browser.generation = "another-generation"
        self.assertEqual(self.engine.reconcile("teacher",{"operation_id":plan["operation_id"]})["state"],"unknown")

    def test_stale_role_context_invalid_score_and_arbitrary_controls_fail_closed(self):
        for value in ["-1","101","NaN","inf"]:
            with self.assertRaises(ValueError):
                self.prepare(changes=[{"control_id":"f0:c0","value":value}])
        with self.assertRaises(ValueError):
            self.prepare(changes=[{"control_id":"f0:c1","value":"not a grade"}])
        with self.assertRaises(ValueError):
            self.prepare(context={"course":"OTHER","assignment":"作业一","student":"学生甲"})
        plan = self.prepare();args={"operation_id":plan["operation_id"]}
        with self.assertRaises(ValueError):
            self.engine.execute("student",args)
        self.browser.snapshot["session"] = "different-account"
        with self.assertRaisesRegex(ValueError,"Stale"):
            self.engine.execute("teacher",args)
        self.assertEqual(self.browser.writes,0)

    def test_real_chromium_dom_fixture_without_network_or_user_profile(self):
        browser = browser_module.Browser(self.temp.name)
        try:
            node,exe = browser.node(),browser.browser_path()
        except ValueError as exc:
            self.skipTest(str(exc))
        process = subprocess.run([node,str(ROOT / "tests/fixtures/chaoxing-browser.cjs"),str(browser.package()),exe,str(Path(self.temp.name) / "fixture-profile")],
            capture_output=True,encoding="utf-8",timeout=70)
        self.assertEqual(process.returncode,0,process.stderr)
        self.assertEqual(json.loads(process.stdout)["native_writes"],4)

    def test_real_chromium_lazy_course_menu_and_assignment_navigation(self):
        browser = browser_module.Browser(self.temp.name)
        try:
            node,exe = browser.node(),browser.browser_path()
        except ValueError as exc:
            self.skipTest(str(exc))
        process = subprocess.run([node,str(ROOT / "tests/fixtures/chaoxing-navigation.cjs"),str(browser.package()),
                                  exe,str(Path(self.temp.name) / "navigation-profile")],
                                 capture_output=True,encoding="utf-8",timeout=1200,
                                 creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        self.assertEqual(process.returncode,0,process.stderr)
        result = json.loads(process.stdout)
        self.assertTrue(result["course_menu_clicked"])
        self.assertTrue(result["assignment_div_navigation"])
        self.assertTrue(result["transient_frame_recovered"])
        self.assertTrue(result["empty_page_recovered"])
        self.assertEqual(result["writes"],0)

    def test_cdp_connection_budget_and_sanitized_failures(self):
        browser = browser_module.Browser(self.temp.name)
        adapter = Path(self.temp.name) / "fake-cdp.cjs"
        adapter.write_text("""
let now=0, calls=0;
Object.defineProperty(globalThis,'performance',{value:{now:()=>now}});
exports.chromium={async connectOverCDP(endpoint,options) {
  const scenario=new URL(endpoint).port;
  const expected=scenario==='15001' ? 15000 : 60000;
  if (++calls!==1 || options.timeout!==expected) process.exit(2);
  now=Number(scenario);
  if (scenario==='16500') return {contexts:()=>[{pages:()=>[]}]};
  const failure=new Error('timeout ws://127.0.0.1:1/devtools/browser/private');
  if (scenario==='60000') failure.name='TimeoutError';
  throw failure;
}};
""",encoding="utf-8")
        with patch.object(browser,"package",return_value=adapter), browser_module.bridge_budget("list_pages"):
            def invoke(port):
                return browser._bridge({"role":"teacher","operation":"list_pages","args":{},
                                        "endpoint":f"http://127.0.0.1:{port}"})
            self.assertEqual(invoke(16500)["pages"],[])
            for port,kind,bucket in ((60000,"timeout","60s_plus"),(5,"other","under_1s"),
                                     (1000,"other","1_to_15s"),(15000,"other","15_to_60s")):
                with self.subTest(port=port), self.assertRaises(ValueError) as failure:
                    invoke(port)
                self.assertEqual(str(failure.exception),f"BROWSER_CONNECTION_FAILED: stage=connect kind={kind} elapsed={bucket}")
        # A simulated connection error occurs before any business dispatch.
        with patch.object(browser,"package",return_value=adapter):
            for op in ("execute","verify","close_shared_browser","restore_session","inspect"):
                with self.subTest(op=op), browser_module.bridge_budget("execute"):
                    with self.assertRaisesRegex(ValueError,"stage=connect kind=other elapsed=15_to_60s"):
                        browser._bridge({"role":"teacher","operation":op,"args":{},"endpoint":"http://127.0.0.1:15001"})
        packet=json.dumps({"ok":True,"result":{}})
        with patch.object(browser,"package",return_value=adapter), patch.object(browser,"node",return_value="node"), \
                patch.object(browser_module.subprocess,"run",return_value=subprocess.CompletedProcess([],0,packet,"")) as run:
            for outer,inner,timeout in (("inspect","inspect",125),("browse","browse",125),("account_status","account_status",125),
                    ("execute","inspect",80),("execute","execute",80),("execute","verify",80),
                    ("reconcile","verify",80),("login","account_status",80),("logout","close_shared_browser",80)):
                with self.subTest(outer=outer,inner=inner), browser_module.bridge_budget(outer):
                    browser._bridge({"operation":inner})
                    self.assertEqual(run.call_args.kwargs["timeout"],timeout)
                    self.assertEqual(json.loads(run.call_args.kwargs["input"])["slow_read"],timeout==125)
            browser._bridge({"operation":"inspect"})
            self.assertEqual(run.call_args.kwargs["timeout"],80)
        for detail in ({"kind":"private","elapsed":"60s_plus"},{"kind":"other","elapsed":"private"}):
            packet=json.dumps({"ok":False,"code":"BROWSER_CONNECTION_FAILED","connection":detail})
            with patch.object(browser,"package",return_value=adapter), patch.object(browser,"node",return_value="node"), \
                    patch.object(browser_module.subprocess,"run",return_value=subprocess.CompletedProcess([],1,packet,"private")):
                with self.assertRaisesRegex(ValueError,"BROWSER_CONNECTION_FAILED") as failure:
                    invoke(5)
                self.assertNotIn("private",str(failure.exception))

    def test_teacher_snapshot_audit_rejects_unbound_or_sensitive_inputs(self):
        browser=browser_module.Browser(self.temp.name)
        args={"account_generation":"a"*32,"pairs":[{"page_id":"D"*32,"snapshot_id":"b"*64}]}
        teacher={item["name"]:item for item in client.tools("teacher")}
        self.assertTrue(teacher["audit_answer_snapshots"]["annotations"]["readOnlyHint"])
        self.assertNotIn("audit_answer_snapshots",{item["name"] for item in client.tools("student")})
        with patch.object(browser.accounts,"ready",return_value="a"*32), patch.object(browser,"_endpoint") as checked:
            for role,packet in [("student",args),("teacher",{**args,"owned_socket":"private"}),
                    ("teacher",{**args,"account_generation":"b"*32}),("teacher",{**args,"pairs":args["pairs"]*2}),
                    ("teacher",{**args,"pairs":[{**args["pairs"][0],"endpoint":"private"}]})]:
                with self.assertRaisesRegex(ValueError,"SNAPSHOT_AUDIT_"):
                    browser.audit_answer_snapshots(role,packet)
            checked.assert_not_called()
        with self.assertRaisesRegex(ValueError,"Unexpected"):
            client.dispatch(self.temp.name,"teacher","audit_answer_snapshots",{**args,"owned_socket":"private"})
        safe={"requested":1,"metadata_only":1,"attached_or_unknown":0,"refused":0,"unavailable":0}
        socket="ws://127.0.0.1:1234/devtools/browser/private"
        endpoint=browser_module.BrowserEndpoint("http://127.0.0.1:1234","background",audit_socket=socket)
        with patch.object(browser.accounts,"ready",return_value="a"*32), patch.object(browser,"_endpoint",return_value=endpoint), \
                patch.object(browser,"node",return_value="node"),patch.object(browser_module.subprocess,"run") as run:
            run.return_value=subprocess.CompletedProcess([],0,json.dumps(safe),"private")
            self.assertEqual(browser.audit_answer_snapshots("teacher",args),safe)
            self.assertNotIn("private",repr(run.call_args.args))
            self.assertEqual(json.loads(run.call_args.kwargs["input"])["owned_socket"],socket)
            run.return_value=subprocess.CompletedProcess([],0,json.dumps({**safe,"debug":socket}),"private")
            with self.assertRaisesRegex(ValueError,"^SNAPSHOT_AUDIT_UNAVAILABLE$"):
                browser.audit_answer_snapshots("teacher",args)
        process=subprocess.run([browser.node(),str(ROOT / "tests/fixtures/chaoxing-snapshot-audit.cjs")],
            capture_output=True,encoding="utf-8",timeout=20,creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0)
        self.assertEqual(process.returncode,0,process.stderr)

    def test_retire_only_teacher_owned_inert_snapshots(self):
        browser=browser_module.Browser(self.temp.name)
        generation="a"*32
        packet={"account_generation":generation,"pairs":[{"page_id":"D"*32,"snapshot_id":"b"*64}]}
        self.assertNotIn("retire_answer_snapshots",{tool["name"] for tool in client.tools("student")})
        tools={tool["name"]:tool for tool in client.tools("teacher")}
        self.assertTrue(tools["retire_answer_snapshots"]["annotations"]["destructiveHint"])
        with patch.object(browser.accounts,"ready",return_value=generation), patch.object(browser,"_endpoint") as checked:
            for role,change in (("student",{}),("teacher",{"account_generation":"b"*32}),
                    ("teacher",{"receipt_dir":"untrusted"}),("teacher",{"pairs":packet["pairs"]*2}),
                    ("teacher",{"pairs":[{**packet["pairs"][0],"url":"private"}]})):
                with self.assertRaisesRegex(ValueError,"SNAPSHOT_AUDIT_"):
                    browser.retire_answer_snapshots(role,{**packet,**change})
            checked.assert_not_called()
        receipt={"requested":1,"closed":1,"refused":0,"unavailable":0,"already_attempted":0,"unknown":0}
        socket="ws://127.0.0.1:1234/devtools/browser/private"
        endpoint=browser_module.BrowserEndpoint("http://127.0.0.1:1234","background",audit_socket=socket)
        state={"generations":{generation:{"mode":"background","ready":True}}}
        with patch.object(browser.accounts,"ready",return_value=generation), patch.object(browser,"_endpoint",return_value=endpoint), \
                patch.object(browser,"node",return_value="node"),patch.object(browser_module.subprocess,"run") as run, \
                patch.object(browser,"_mode_state",return_value=state):
            run.return_value=subprocess.CompletedProcess([],0,json.dumps(receipt),"private")
            self.assertEqual(browser.retire_answer_snapshots("teacher",packet),receipt)
            self.assertNotIn("private",repr(run.call_args.args))
            self.assertEqual(json.loads(run.call_args.kwargs["input"])["owned_socket"],socket)
            run.return_value=subprocess.CompletedProcess([],0,json.dumps({**receipt,"debug":socket}),"private")
            with self.assertRaisesRegex(ValueError,"^SNAPSHOT_RETIRE_UNKNOWN"):
                browser.retire_answer_snapshots("teacher",packet)
            before=run.call_count
            state["generations"][generation]["ready"]=False
            with self.assertRaisesRegex(ValueError,"^SNAPSHOT_RETIRE_UNKNOWN"):
                browser.retire_answer_snapshots("teacher",packet)
            self.assertEqual(run.call_count,before)
        run=subprocess.run([browser.node(),str(ROOT / "tests/fixtures/chaoxing-snapshot-retire.cjs")],
            capture_output=True,encoding="utf-8",timeout=20,creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0)
        self.assertEqual(run.returncode,0,run.stderr)

    def test_direct_roster_timeout_only_reports_fixed_bridge_phases(self):
        browser=browser_module.Browser(self.temp.name)
        request={"role":"teacher","operation":"browse","endpoint":"http://127.0.0.1:1",
                 "args":{"view":"review_roster_readonly","roster_only":True,"roster_page":2}}
        with patch.object(browser,"package",return_value="mock"), patch.object(browser,"node",return_value="node"), \
                patch.object(browser_module.subprocess,"run") as run:
            for change,stderr,want in (
                    ({},b"CX_ROSTER_STAGE=CONNECT\nCX_ROSTER_STAGE=PAGE_BODY\r\nprivate", "PAGE_BODY"),
                    ({},'CX_ROSTER_STAGE=FIRST_CLOSE\nCX_ROSTER_STAGE=PAGE_GET?private\n',"FIRST_CLOSE"),
                    ({},b"CX_ROSTER_STAGE=private\r\n","NO_MARKER"),({},None,"NO_MARKER"),
                    ({"operation":"execute"},b"CX_ROSTER_STAGE=CONNECT\n",None),
                    ({"role":"student"},b"CX_ROSTER_STAGE=CONNECT\n",None),
                    ({"args":{"view":"review_native_grade"}},b"CX_ROSTER_STAGE=PAGE_GET\n",None)):
                run.reset_mock()
                run.side_effect=subprocess.TimeoutExpired(["fake"],125,output=b"private",stderr=stderr)
                with self.subTest(want=want,change=change),browser_module.bridge_budget("browse"):
                    with self.assertRaisesRegex(ValueError,"BROWSER_TIMEOUT") as raised:
                        browser._bridge({**request,**change})
                self.assertEqual(run.call_count,1)
                self.assertNotIn("private",str(raised.exception))
                if want is None:
                    self.assertNotIn("stage=",str(raised.exception))
                else:
                    self.assertIn("stage="+want,str(raised.exception))

    def test_roster_only_transport_isolation(self):
        browser=browser_module.Browser(self.temp.name)
        try:
            node,exe=browser.node(),browser.browser_path()
        except ValueError as exc:
            self.skipTest(str(exc))
        for script,marker in (("chaoxing-roster-ws.cjs","ROSTER_SOCKET_ISOLATION_OK"),
                              ("chaoxing-roster-isolation.cjs","END_TO_END_ROSTER_ONLY_OK")):
            with self.subTest(script=script):
                fixture=ROOT/"tests/fixtures"/script
                run=subprocess.run([node,str(fixture),str(browser.package()),exe],capture_output=True,
                    encoding="utf-8",timeout=100,creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0)
                self.assertEqual(run.returncode,0,run.stderr)
                self.assertEqual(run.stdout.strip(),marker)

    def test_roster_preflight_deadline_never_dispatches_navigation_after_late_attach(self):
        browser=browser_module.Browser(self.temp.name)
        packet={"role":"teacher","operation":"browse","args":{"view":"review_roster_readonly","roster_only":True}}
        result={"ok":False,"code":"ROSTER_SETUP_TIMEOUT","setup_phase":"SHELL_BIND_LIST","error":"private"}
        with patch.object(browser,"node",return_value="node"),patch.object(browser,"package",return_value="mock"), \
                patch.object(browser_module.subprocess,"run") as run:
            for phase in browser_module._ROSTER_SETUP_PHASES:
                run.return_value=subprocess.CompletedProcess([],1,json.dumps({**result,"setup_phase":phase}),"private")
                with browser_module.bridge_budget("browse"),self.assertRaisesRegex(ValueError,"ROSTER_SETUP_TIMEOUT: stage="+phase):
                    browser._bridge(packet)
            picked={"view":"review_roster_readonly","read_only_row":"a"*64}
            run.return_value=subprocess.CompletedProcess([],1,json.dumps({**result,"setup_phase":"SHELL_ATTACH"}),"private")
            with browser_module.bridge_budget("browse"),self.assertRaisesRegex(ValueError,"ROSTER_SETUP_TIMEOUT: stage=SHELL_ATTACH"):
                browser._bridge({**packet,"args":picked})
            for change in ({"view":"review_native_grade"},{"view":"review_native_answer"},{"read_only_row":"private"}):
                with browser_module.bridge_budget("browse"),self.assertRaisesRegex(ValueError,"UNSUPPORTED_PAGE"):
                    browser._bridge({**packet,"args":{**picked,**change}})
            run.return_value=subprocess.CompletedProcess([],1,json.dumps({**result,"setup_phase":"private"}),"private")
            with browser_module.bridge_budget("browse"),self.assertRaisesRegex(ValueError,"UNSUPPORTED_PAGE") as error:
                browser._bridge(packet)
            self.assertNotIn("private",str(error.exception))
        fixture=ROOT/"tests/fixtures/chaoxing-roster-setup.cjs"
        process=subprocess.run([browser.node(),str(fixture)],capture_output=True,encoding="utf-8",timeout=18,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0)
        self.assertEqual(process.returncode,0,process.stderr)
        self.assertEqual(process.stdout.strip(),"ROSTER_SETUP_OFFLINE_OK")

    def test_roster_phase_marker_has_no_endpoint_and_never_appears_for_grading(self):
        browser=browser_module.Browser(self.temp.name)
        adapter=Path(self.temp.name)/"owned-test-only.cjs"
        adapter.write_text("exports.chromium={connectOverCDP:async()=>({contexts:()=>[{pages:()=>[]}]})};",encoding="utf-8")
        for op,view,marker in [("browse","review_roster_readonly",True),("browse","review_native_grade",False),("execute","review_roster_readonly",False)]:
            req={"role":"teacher","operation":op,"slow_read":True,"endpoint":"http://127.0.0.1:1",
                 "args":{"view":view,"page_id":"b"*32,"assignment_list_id":"a"*64,"assignment_id":"f"*64,
                         "assignment_title":"synthetic","class_name":"untrusted","course_name":"private",
                         "roster_only":True}}
            process=subprocess.run([browser.node(),str(SERVICE/"bridge.cjs"),str(adapter)],input=json.dumps(req),
                capture_output=True,encoding="utf-8",timeout=12,creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0)
            self.assertEqual(process.returncode,1)
            expected=["CX_ROSTER_STAGE=CONNECT","CX_ROSTER_STAGE=SELECT_PAGE"] if marker else []
            self.assertEqual(process.stderr.splitlines(),expected)
            self.assertNotIn("private",process.stdout+process.stderr)
            if marker:self.assertEqual(json.loads(process.stdout)["code"],"PAGE_NOT_FOUND")

    def test_bridge_failure_retains_safe_category_even_with_nonzero_exit(self):
        browser = browser_module.Browser(self.temp.name)
        for code in ("NAVIGATION_NOT_FOUND","PAGE_REQUIRED","PAGE_RECOVERY_FAILED","BROWSER_CONNECTION_FAILED",
                     "BROWSER_CONTEXT_UNAVAILABLE","UNSUPPORTED_URL","NAVIGATION_FAILED","NAVIGATION_HTTP_ERROR","NAVIGATION_TARGET_UNSUPPORTED"):
            with self.subTest(code=code):
                response = subprocess.CompletedProcess([],1,
                    json.dumps({"ok":False,"code":code,"error":"cookie=private"}),"private stderr")
                with patch.object(browser,"endpoint",return_value="http://127.0.0.1:1"), \
                        patch.object(browser,"node",return_value="node"),patch.object(browser,"package",return_value="unused"), \
                        patch.object(browser_module.subprocess,"run",return_value=response):
                    with self.assertRaisesRegex(ValueError,code) as error:
                        browser.call("student","browse",{"view":"assignments"})
                self.assertNotIn("private",str(error.exception))
                self.assertNotIn("expired",str(error.exception))

    def test_empty_page_status_preserves_checkpoint_and_recovery_uses_background_mode(self):
        browser = browser_module.Browser(self.temp.name)
        generation = browser.account_generation()
        browser._save_modes({"schema":1,"generations":{generation:{"mode":"background","ready":True}},"requests":{}})
        details = {"active_tab_state":"none","login_state":"session_present","page_recovery_required":True}
        with patch.object(browser,"_endpoint",return_value="http://127.0.0.1:1"), \
                patch.object(browser,"_bridge",return_value=details),patch.object(browser,"_checkpoint") as checkpoint:
            status = browser.account_status()
            self.assertTrue(status["page_recovery_required"])
            self.assertFalse(status["interaction_required"])
            self.assertFalse(status["session_checkpoint_saved"])
            checkpoint.assert_not_called()
        with patch.object(browser,"_endpoint",return_value="http://127.0.0.1:1"), \
                patch.object(browser,"_bridge",return_value={"page_id":"fixture-page"}) as bridge, \
                patch.object(browser,"_checkpoint") as checkpoint:
            recovered = browser.call("student","browse",{"view":"courses"})
            self.assertEqual(bridge.call_args.args[0]["browser_mode"],"background")
            checkpoint.assert_called_once_with(generation,"http://127.0.0.1:1","fixture-page")
            self.assertTrue(recovered["session_checkpoint_saved"])


class ChaoxingServiceTests(unittest.TestCase):
    def test_updated_mcp_requires_service_with_empty_page_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            runtime = home / "run/chaoxing-browser/runtime.json"
            runtime.parent.mkdir(parents=True)
            runtime.write_text(json.dumps({"service":"chaoxing-browser","port":1234,"instance":"fixture","token":"synthetic"}))
            health = {"service":"chaoxing-browser","instance":"fixture","account_scope":"shared",
                      "background_browser":True,"automatic_background":True,"page_resources":True,"source_images":True,
                      "native_teacher_review":True,"quiet_browser":True}
            with patch.object(client.urllib.request,"build_opener") as build:
                build.return_value.open.return_value = io.BytesIO(json.dumps(health).encode())
                with self.assertRaisesRegex(ValueError,"shared background page recovery"):
                    client.dispatch(home,"student","list_courses",{})
                build.return_value.open.assert_called_once()

    def test_isolated_preparation_lifecycle_auth_and_mcp_discovery(self):
        with tempfile.TemporaryDirectory(prefix="cx-service-") as directory:
            home = Path(directory)
            manager = Manager(ROOT,home)
            manager.install("chaoxing-toolbox",register=False)
            try:
                first = manager.service("start","chaoxing-browser")
                self.assertTrue(first["changed"])
                self.assertFalse(manager.service("start","chaoxing-browser")["changed"])
                actual_health=client.call(home,"teacher","health",{})
                self.assertEqual(actual_health["service"],"chaoxing-browser")
                self.assertEqual(actual_health["official_site_families"],["chaoxing.com","xuexitong.com"])
                self.assertIs(actual_health["student_list_navigation"],True)
                teacher = client.dispatch(home,"teacher","account_status",{})
                student = client.dispatch(home,"student","account_status",{})
                self.assertEqual(teacher["account_generation"],student["account_generation"])
                self.assertEqual(teacher["account_scope"],"shared")
                first_exit = client.dispatch(home,"teacher","logout",{"request_id":"service-logout-request"})
                second_exit = client.dispatch(home,"student","logout",{"request_id":"service-logout-request"})
                self.assertNotEqual(first_exit["account_generation"],teacher["account_generation"])
                self.assertTrue(second_exit["replayed"])
                self.assertEqual(first_exit["account_generation"],second_exit["account_generation"])
                import urllib.request
                import urllib.error
                runtime = read_json(runtime_path(home,"chaoxing-browser"))
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{runtime['port']}/health")
                self.assertEqual(error.exception.code,401)
                for role in ["teacher","student"]:
                    messages = [
                        {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25"}},
                        {"jsonrpc":"2.0","method":"notifications/initialized"},
                        {"jsonrpc":"2.0","id":2,"method":"tools/list"},
                        {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"health","arguments":{}}}]
                    process = subprocess.run([sys.executable,"-B",str(ROOT / "plugins/chaoxing-toolbox/main.py"),
                        "--home",str(home),"--role",role,"--stdio"],input="\n".join(map(json.dumps,messages))+"\n",
                        capture_output=True,encoding="utf-8",timeout=10)
                    self.assertEqual(process.returncode,0,process.stderr)
                    responses = [json.loads(l) for l in process.stdout.splitlines()]
                    self.assertEqual(len(responses),3)
                    self.assertEqual(len(responses[1]["result"]["tools"]),21 if role=="student" else 18)
                    names = {tool["name"] for tool in responses[1]["result"]["tools"]}
                    self.assertIn("open_login_window", names)
                    self.assertEqual({"download_resource", "download_status"}.issubset(names), role=="student")
                    self.assertFalse(responses[2]["result"]["isError"])
            finally:
                manager.service("stop","chaoxing-browser")
            self.assertFalse((home / "data/chaoxing-browser/profiles").exists())

    def test_new_mcp_refuses_old_nonshared_service_before_post(self):
        from io import BytesIO
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            target = home / "run/chaoxing-browser/runtime.json"
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps({"service":"chaoxing-browser","port":1234,"instance":"fixture","token":"synthetic"}))
            class Response(BytesIO):
                def __enter__(self): return self
                def __exit__(self,*unused): self.close()
            class Opener:
                def __init__(self): self.requests = []
                def open(self,request,timeout):
                    self.requests.append(request)
                    return Response(json.dumps({"service":"chaoxing-browser","instance":"fixture","version":"0.1.1"}).encode())
            opener = Opener()
            with patch.object(client.urllib.request,"build_opener",return_value=opener):
                with self.assertRaisesRegex(ValueError,"requires a shared account"):
                    client.dispatch(home,"teacher","login",{})
            self.assertEqual(len(opener.requests),1)
            self.assertEqual(opener.requests[0].get_method(),"GET")

    def test_new_mcp_refuses_shared_service_without_background_capability_before_post(self):
        from io import BytesIO
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            target = home / "run/chaoxing-browser/runtime.json"
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps({"service":"chaoxing-browser","port":1234,"instance":"fixture","token":"synthetic"}))
            class Response(BytesIO):
                def __enter__(self): return self
                def __exit__(self,*unused): self.close()
            class Opener:
                def __init__(self): self.requests = []
                def open(self,request,timeout):
                    self.requests.append(request)
                    return Response(json.dumps({"service":"chaoxing-browser","instance":"fixture",
                                                "version":"0.2.0","account_scope":"shared"}).encode())
            opener = Opener()
            with patch.object(client.urllib.request,"build_opener",return_value=opener):
                with self.assertRaisesRegex(ValueError,"background browser support"):
                    client.dispatch(home,"teacher","login",{})
            self.assertEqual(len(opener.requests),1)
            self.assertEqual(opener.requests[0].get_method(),"GET")

    def test_new_mcp_refuses_background_service_without_automatic_return_before_post(self):
        from io import BytesIO
        with tempfile.TemporaryDirectory() as directory:
            home=Path(directory)
            target=home/"run/chaoxing-browser/runtime.json"
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps({"service":"chaoxing-browser","port":1234,"instance":"fixture","token":"synthetic"}))
            class Response(BytesIO):
                def __enter__(self):return self
                def __exit__(self,*unused):self.close()
            class Opener:
                def __init__(self):self.requests=[]
                def open(self,request,timeout):
                    self.requests.append(request)
                    return Response(json.dumps({"service":"chaoxing-browser","instance":"fixture","version":"0.3.0",
                        "account_scope":"shared","background_browser":True}).encode())
            opener=Opener()
            with patch.object(client.urllib.request,"build_opener",return_value=opener):
                with self.assertRaisesRegex(ValueError,"automatic return to background"):
                    client.dispatch(home,"teacher","login",{})
            self.assertEqual(len(opener.requests),1)
            self.assertEqual(opener.requests[0].get_method(),"GET")
