from pathlib import Path
import importlib.util
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cx_background", ROOT / "services/chaoxing-browser/browser.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
service_spec = importlib.util.spec_from_file_location("cx_foreground_monitor",ROOT / "services/chaoxing-browser/main.py")
service = importlib.util.module_from_spec(service_spec)
with patch.dict(sys.modules,{"browser":module,"core":SimpleNamespace(Engine=object,VERSION="test")}):
    service_spec.loader.exec_module(service)


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="cx-background-")
        self.data = Path(self.temp.name)
        self.browser = module.Browser(self.data)

    def tearDown(self):
        self.temp.cleanup()

    def test_session_checkpoint_is_private_bound_and_logout_revokes_recovery(self):
        generation = self.browser.account_generation()
        store = module._sessions.SessionStore(self.data, generation)
        payload = {"cookies":[{"name":"_uid","value":"synthetic-private-cookie"}],"tabs":[]}
        store.save(payload)
        self.assertEqual(store.load(),payload)
        if os.name == "nt":
            self.assertNotIn(b"synthetic-private-cookie",store.path.read_bytes())
        else:
            self.assertEqual(store.path.stat().st_mode & 0o077,0)
        with patch.object(self.browser,"_endpoint",side_effect=ValueError("closed")):
            self.browser.account_action("student","logout","revoke-session-request")
        self.assertEqual(store.load(),{"cookies":[],"tabs":[]})
        self.assertIsNone(module._sessions.SessionStore(self.data,self.browser.account_generation()).load())
        store.path.write_bytes(b"corrupt-private-file")
        with self.assertRaisesRegex(ValueError,"SESSION_STORAGE_UNAVAILABLE"):
            store.load()

    def simulate(self):
        generation = self.browser.account_generation()
        self.browser.accounts.profile().mkdir(parents=True)
        state = self.browser._mode_state()
        state["generations"][generation] = {"mode":"visible","ready":True,"pending":None}
        self.browser._save_modes(state)
        self.running = True
        def endpoint(_):
            if not self.running: raise ValueError("closed")
            return "http://127.0.0.1:1"
        def bridge(request):
            if request["operation"] == "suspend_shared_browser": self.running = False
            return {"cookies":[],"tabs":[]}
        def opened(generation,mode):
            self.running = True
            state = self.browser._mode_state()
            state["generations"][generation].update(mode=mode,ready=True)
            self.browser._save_modes(state)
            return {"opened":True,"account_generation":generation}
        return endpoint,bridge,opened

    def test_mode_switch_and_response_loss_are_idempotent_across_roles_and_restart(self):
        endpoint,bridge,opened = self.simulate()
        original = self.browser.account_generation()
        with patch.object(self.browser,"_endpoint",side_effect=endpoint), \
                patch.object(self.browser,"_bridge",side_effect=bridge) as commands, \
                patch.object(self.browser,"_open",side_effect=opened) as launches:
            first = self.browser.set_browser_mode("teacher","background","background-request-one")
            repeat = self.browser.set_browser_mode("student","background","background-request-one")
        self.assertTrue(repeat["replayed"])
        self.assertEqual(first["account_generation"],original)
        self.assertEqual(launches.call_count,1)
        self.assertEqual([call.args[0]["operation"] for call in commands.call_args_list],
                         ["capture_session","suspend_shared_browser"])
        restored = module.Browser(self.data)
        with patch.object(restored,"_open",side_effect=AssertionError("No repeated launch")):
            self.assertTrue(restored.set_browser_mode("student","background","background-request-one")["replayed"])
        with patch.object(restored,"_endpoint",side_effect=ValueError("closed")):
            restored.account_action("student","logout","different-account-request")
        with self.assertRaisesRegex(ValueError,"another account session"):
            restored.set_browser_mode("student","background","background-request-one")

    def test_failed_checkpoint_does_not_close_browser_and_pending_can_resume(self):
        endpoint,bridge,opened = self.simulate()
        with patch.object(self.browser,"_endpoint",side_effect=endpoint), \
                patch.object(self.browser,"_bridge",side_effect=bridge) as commands, \
                patch.object(module._sessions.SessionStore,"save",side_effect=ValueError("unavailable")):
            with self.assertRaisesRegex(ValueError,"unavailable"):
                self.browser.set_browser_mode("student","background","retry-storage-request")
        self.assertTrue(self.running)
        self.assertEqual([c.args[0]["operation"] for c in commands.call_args_list],["capture_session"])
        with self.assertRaisesRegex(ValueError,"BROWSER_MODE_PENDING"):
            self.browser.endpoint("teacher")
        with patch.object(self.browser,"_endpoint",side_effect=endpoint), \
                patch.object(self.browser,"_bridge",side_effect=bridge),patch.object(self.browser,"_open",side_effect=opened):
            self.browser.set_browser_mode("teacher","background","retry-storage-request")

    def test_lost_close_response_resumes_without_recapturing_or_switching_account(self):
        endpoint,bridge,opened = self.simulate()
        def lost(request):
            value = bridge(request)
            if request["operation"] == "suspend_shared_browser": raise ValueError("response lost")
            return value
        generation = self.browser.account_generation()
        with patch.object(self.browser,"_endpoint",side_effect=endpoint),patch.object(self.browser,"_bridge",side_effect=lost):
            with self.assertRaisesRegex(ValueError,"response lost"):
                self.browser.set_browser_mode("student","background","lost-browser-response")
        restored = module.Browser(self.data)
        with patch.object(restored,"_endpoint",side_effect=endpoint),patch.object(restored,"_open",side_effect=opened), \
                patch.object(restored,"_bridge",side_effect=AssertionError("Already closed; no second capture/close")):
            restored.set_browser_mode("teacher","background","lost-browser-response")
        self.assertEqual(restored.account_generation(),generation)

    def test_first_use_needs_login_and_closed_profile_recovers_in_background(self):
        with patch.object(self.browser,"_endpoint",side_effect=ValueError("closed")),patch.object(self.browser,"_open") as opened:
            with self.assertRaisesRegex(ValueError,"LOGIN_REQUIRED"):
                self.browser.endpoint("student")
            opened.assert_not_called()
        self.browser.accounts.profile().mkdir(parents=True)
        with patch.object(self.browser,"_endpoint",side_effect=[ValueError("closed"),"http://127.0.0.1:1"]), \
                patch.object(self.browser,"_open") as opened:
            self.browser.endpoint("teacher")
        opened.assert_called_once_with(self.browser.account_generation(),"background")

    def test_automatic_background_respects_manual_purpose_and_inflight_lock(self):
        generation = self.browser.account_generation()
        self.browser._save_modes({"schema":1,"generations":{
            generation:{"mode":"visible","purpose":"manual","pending":None}},"requests":{}})
        with patch.object(self.browser,"_endpoint",side_effect=AssertionError("Manual UI must remain visible")):
            self.assertFalse(self.browser.maintain_background()["changed"])
        locked = threading.Lock()
        locked.acquire()
        with patch.object(self.browser,"maintain_background") as tick:
            service.background_tick(SimpleNamespace(lock=locked,browser=self.browser))
            tick.assert_not_called()
        locked.release()

    def test_authenticated_session_rejects_unnecessary_authentication_window(self):
        endpoint,_,_ = self.simulate()
        with patch.object(self.browser,"_endpoint",side_effect=endpoint), \
                patch.object(self.browser,"_bridge",return_value={"login_state":"session_present","human_input_required":False}), \
                patch.object(self.browser,"_open",side_effect=AssertionError("Do not open a login UI")):
            with self.assertRaisesRegex(ValueError,"AUTHENTICATION_NOT_REQUIRED"):
                self.browser.set_browser_mode("teacher","visible","unnecessary-window-request")

    def test_automatic_transition_reuses_pending_request_after_failure(self):
        generation = self.browser.account_generation()
        pending = "auto-background-pending-request"
        self.browser._save_modes({"schema":1,"generations":{
            generation:{"mode":"visible","purpose":"authentication","pending":pending}},
            "requests":{pending:{"generation":generation,"mode":"background","phase":"closing","result":None}}})
        with patch.object(self.browser,"set_browser_mode",return_value={"recovered":True}) as change:
            self.assertTrue(self.browser.maintain_background()["recovered"])
        change.assert_called_once_with("student","background",pending)

    @unittest.skipUnless(os.environ.get("CHAOXING_VISIBLE_BROWSER_TEST") == "1",
                         "Visible Chromium test needs explicitly authorized display or a supported non-activating GUI path; set CHAOXING_VISIBLE_BROWSER_TEST=1 there")
    def test_real_visible_login_headless_shared_reads_restart_expiry_and_logout(self):
        if os.name != "nt" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            self.skipTest("Temporary visible-login acceptance requires a display")
        try:
            node,exe = self.browser.node(),self.browser.browser_path()
        except ValueError as error:
            self.skipTest(str(error))
        controller = subprocess.Popen([node,str(ROOT / "tests/fixtures/chaoxing-background.cjs"),
            str(self.browser.package()),exe,str(self.data / "unrelated-profile")],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        responses = queue.Queue()
        def reader():
            for line in controller.stdout: responses.put(line)
        threading.Thread(target=reader,daemon=True).start()
        def request(**args):
            controller.stdin.write(json.dumps(args) + "\n");controller.stdin.flush()
            response = json.loads(responses.get(timeout=30))
            self.assertTrue(response["ok"],response)
            return response["result"]
        real_bridge = self.browser._bridge
        def routed_bridge(value):
            if value["operation"] == "restore_session": request(op="attach",endpoint=value["endpoint"])
            return real_bridge(value)
        try:
            with patch.object(self.browser,"_bridge",side_effect=routed_bridge):
                self.browser.login("student")
                request(op="seed")
                self.assertFalse(request(op="evidence")["headless"])
                request(op="challenge")
                verification = self.browser.account_status()
                self.assertTrue(verification["human_input_required"])
                self.assertEqual(verification["login_state"],"login_required")
                self.browser.maintain_background()
                self.assertFalse(request(op="evidence")["headless"])
                request(op="resolve_challenge")
                resolved = self.browser.account_status()
                self.assertEqual(resolved["login_state"],"session_present",resolved)
                original = self.browser.account_generation()
                # Invoke the exact service monitor tick: no model/user mode tool.
                service.background_tick(SimpleNamespace(lock=threading.RLock(),browser=self.browser))
                evidence = request(op="evidence")
                self.assertTrue(evidence["headless"])
                self.assertTrue(evidence["session_storage_restored"])
                self.assertTrue(evidence["unrelated_preserved"])
                self.assertEqual(self.browser.login("teacher")["browser_mode"],"background")
                self.assertTrue(request(op="evidence")["headless"])
                request(op="update_storage")
                teacher = self.browser.call("teacher","browse",{"url":"https://i.chaoxing.com/base?t=course","view":"courses"})
                self.assertTrue(request(op="evidence")["session_storage_updated"])
                student = self.browser.call("student","browse",{"view":"courses"})
                self.assertEqual(teacher["session"],student["session"])
                assignment = self.browser.call("student","browse",{
                    "url":"https://mooc1.chaoxing.com/mycourse/studentcourse","view":"assignments"})
                self.assertIn("Fixture assignment",assignment["frames"][0]["text"])
                request(op="close")
                self.browser._wait_closed(original)
                # Simulate service restart too: children/process state is not required.
                restored = module.Browser(self.data)
                real_restored_bridge = restored._bridge
                def restored_bridge(value):
                    if value["operation"] == "restore_session": request(op="attach",endpoint=value["endpoint"])
                    return real_restored_bridge(value)
                with patch.object(restored,"_bridge",side_effect=restored_bridge):
                    recovered = restored.call("teacher","inspect",{})
                    self.assertEqual(recovered["session"],student["session"])
                    self.assertTrue(request(op="evidence")["headless"])
                    request(op="expire")
                    with self.assertRaisesRegex(ValueError,"LOGIN_REQUIRED"):
                        restored.call("student","browse",{"view":"courses"})
                    self.assertEqual(restored.account_status()["login_state"],"login_required")
                    restored.account_action("student","logout","real-background-logout")
                    self.assertNotEqual(restored.account_generation(),original)
                    with self.assertRaisesRegex(ValueError,"LOGIN_REQUIRED"):
                        restored.endpoint("teacher")
                final = request(op="unrelated")
                self.assertTrue(final["preserved"])
                self.assertEqual(final["writes"],0)
        finally:
            try: request(op="finish")
            finally:
                controller.stdin.close()
                controller.wait(timeout=15)
                controller.stdout.close()
                for child in self.browser.children.values():
                    child.wait(timeout=15)
