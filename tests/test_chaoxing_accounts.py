from pathlib import Path
import importlib.util
import json
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cx_shared_browser",ROOT / "services/chaoxing-browser/browser.py")
browser_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(browser_module)


class SharedAccountTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="cx-account-")
        self.data = Path(self.temp.name)
        self.browser = browser_module.Browser(self.data)

    def tearDown(self):
        self.temp.cleanup()

    def test_first_use_never_adopts_old_role_login_and_both_roles_resolve_same_profile(self):
        legacy = self.data / "profiles/student"
        legacy.mkdir(parents=True)
        (legacy / "synthetic-marker").write_text("retain old profile, do not import it")
        generation = self.browser.account_generation()
        self.assertNotEqual(self.browser.accounts.profile(),legacy)
        self.assertFalse(self.browser.accounts.profile().exists())
        with patch.object(self.browser,"_endpoint",return_value="http://127.0.0.1:1") as endpoint:
            self.assertEqual(self.browser.endpoint("teacher"),self.browser.endpoint("student"))
            self.assertEqual([c.args[0] for c in endpoint.call_args_list],[generation,generation])
        self.assertEqual(browser_module.Browser(self.data).account_generation(),generation)
        self.assertTrue((legacy / "synthetic-marker").is_file())

    def test_logout_replays_across_roles_and_restarts_without_disconnect_of_new_account(self):
        with patch.object(self.browser,"_endpoint",side_effect=ValueError("not running")):
            first = self.browser.account_action("teacher","logout","logout-request-one")
        restored = browser_module.Browser(self.data)
        with patch.object(restored,"_endpoint",side_effect=AssertionError("Replay must not close a window")):
            repeated = restored.account_action("student","logout","logout-request-one")
        self.assertTrue(repeated["replayed"])
        self.assertEqual(first["account_generation"],repeated["account_generation"])
        with patch.object(restored,"_endpoint",side_effect=ValueError("not running")):
            newer = restored.account_action("student","logout","logout-request-two")
        restored.account_action("teacher","logout","logout-request-one")
        self.assertEqual(restored.account_generation(),newer["account_generation"])
        with self.assertRaisesRegex(ValueError,"another account action"):
            restored.account_action("teacher","relogin","logout-request-one")

    def test_lost_close_response_blocks_both_roles_and_retry_keeps_same_generation(self):
        previous = self.browser.account_generation()
        with patch.object(self.browser,"_endpoint",return_value="http://127.0.0.1:1"), \
                patch.object(self.browser,"_bridge",side_effect=ValueError("response lost")):
            with self.assertRaises(ValueError):
                self.browser.account_action("teacher","logout","lost-response-request")
        rotated = self.browser.account_generation()
        self.assertNotEqual(rotated,previous)
        for role in ("teacher","student"):
            with self.assertRaisesRegex(ValueError,"ACCOUNT_CHANGE_PENDING"):
                self.browser.endpoint(role)
        restored = browser_module.Browser(self.data)
        with patch.object(restored,"_endpoint",side_effect=ValueError("already closed")):
            restored.account_action("student","logout","lost-response-request")
        self.assertEqual(restored.account_generation(),rotated)
        self.assertIsNone(restored.accounts.load()["pending"])

    def test_relogin_is_one_clean_session_and_opens_once_for_duplicate_requests(self):
        original = self.browser.account_generation()
        with patch.object(self.browser,"_endpoint",side_effect=ValueError("closed")), \
                patch.object(self.browser,"_prepare_authentication",return_value={"authentication_page_ready":True}), \
                patch.object(self.browser,"_open",return_value={"opened":True}) as opened:
            first = self.browser.account_action("student","relogin","switch-request-one")
            repeated = self.browser.account_action("teacher","relogin","switch-request-one")
        opened.assert_called_once_with(first["account_generation"],"visible")
        self.assertNotEqual(first["account_generation"],original)
        self.assertEqual(first["login_state"],"login_required")
        self.assertTrue(repeated["replayed"])

    def test_invalid_input_or_corrupt_state_never_resets_user_data(self):
        before = self.browser.accounts.path.read_bytes()
        with self.assertRaises(ValueError):
            self.browser.account_action("student","logout","../../bad")
        self.assertEqual(self.browser.accounts.path.read_bytes(),before)
        with self.assertRaises(ValueError):
            self.browser.accounts.profile("../../teacher")
        self.browser.accounts.path.write_text("invalid saved state",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"unreadable"):
            self.browser.account_generation()
        self.assertEqual(self.browser.accounts.path.read_text(),"invalid saved state")

    def test_real_chromium_same_login_for_two_roles_and_close_only_owned_shared_browser(self):
        try:
            node,exe = self.browser.node(),self.browser.browser_path()
        except ValueError as error:
            self.skipTest(str(error))
        result = subprocess.run([node,str(ROOT / "tests/fixtures/chaoxing-shared-account.cjs"),
            str(self.browser.package()),exe,str(self.browser.accounts.profile())],
            capture_output=True,text=True,encoding="utf-8",timeout=45)
        self.assertEqual(result.returncode,0,result.stderr)
        evidence = json.loads(result.stdout)
        self.assertTrue(evidence["both_roles_same_session"])
        self.assertTrue(evidence["shared_browser_closed"])
        self.assertTrue(evidence["unrelated_browser_preserved"])
        self.assertTrue(evidence["cookies_cleared"])
