from pathlib import Path
import copy
import importlib.util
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
        self.snapshot = {"url":"https://mooc1.chaoxing.com/mooc2/work/view?workId=fixture","session":"fixture-account",
            "fingerprint":"fixture-state","frames":[{"text":"测试课程 作业一 学生甲","controls":[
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
                                 capture_output=True,encoding="utf-8",timeout=45)
        self.assertEqual(process.returncode,0,process.stderr)
        result = json.loads(process.stdout)
        self.assertTrue(result["course_menu_clicked"])
        self.assertTrue(result["assignment_div_navigation"])
        self.assertTrue(result["transient_frame_recovered"])
        self.assertEqual(result["writes"],0)

    def test_bridge_failure_retains_safe_category_even_with_nonzero_exit(self):
        browser = browser_module.Browser(self.temp.name)
        response = subprocess.CompletedProcess([],1,
            json.dumps({"ok":False,"code":"NAVIGATION_NOT_FOUND","error":"cookie=private"}),"private stderr")
        with patch.object(browser,"endpoint",return_value="http://127.0.0.1:1"), \
                patch.object(browser,"node",return_value="node"),patch.object(browser,"package",return_value="unused"), \
                patch.object(browser_module.subprocess,"run",return_value=response):
            with self.assertRaisesRegex(ValueError,"NAVIGATION_NOT_FOUND") as error:
                browser.call("student","browse",{"view":"assignments"})
        self.assertNotIn("private",str(error.exception))
        self.assertNotIn("expired",str(error.exception))


class ChaoxingServiceTests(unittest.TestCase):
    def test_isolated_preparation_lifecycle_auth_and_mcp_discovery(self):
        with tempfile.TemporaryDirectory(prefix="cx-service-") as directory:
            home = Path(directory)
            manager = Manager(ROOT,home)
            manager.install("chaoxing-toolbox",register=False)
            try:
                first = manager.service("start","chaoxing-browser")
                self.assertTrue(first["changed"])
                self.assertFalse(manager.service("start","chaoxing-browser")["changed"])
                self.assertEqual(client.call(home,"teacher","health",{})["service"],"chaoxing-browser")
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
                    self.assertEqual(len(responses[1]["result"]["tools"]),9)
                    self.assertFalse(responses[2]["result"]["isError"])
            finally:
                manager.service("stop","chaoxing-browser")
            self.assertFalse((home / "data/chaoxing-browser/profiles").exists())
