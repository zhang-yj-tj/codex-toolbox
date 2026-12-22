import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cx_domains_browser", ROOT / "services/chaoxing-browser/browser.py")
browser_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(browser_module)


class OfficialDomainTests(unittest.TestCase):
    def test_uid_conflict_does_not_dispatch_login_or_automatic_window_change(self):
        with tempfile.TemporaryDirectory(prefix="cx-identity-conflict-") as directory:
            browser = browser_module.Browser(directory)
            details = {"login_state":"identity_conflict","account_identity_conflict":True,"authenticated_page_ready":False}
            endpoint = browser_module.BrowserEndpoint("http://127.0.0.1:1","visible")
            with patch.object(browser,"_endpoint",return_value=endpoint), \
                    patch.object(browser,"_bridge",return_value=details), \
                    patch.object(browser,"set_browser_mode") as transition:
                with self.assertRaisesRegex(ValueError,"SESSION_UID_CONFLICT"):
                    browser.login("student")
                self.assertFalse(browser.maintain_background()["changed"])
            transition.assert_not_called()

    def test_real_chromium_read_and_recover_both_official_site_families(self):
        with tempfile.TemporaryDirectory(prefix="cx-domains-") as directory:
            browser = browser_module.Browser(directory)
            try:
                node, executable = browser.node(), browser.browser_path()
            except ValueError as error:
                self.skipTest(str(error))
            process = subprocess.run([node,str(ROOT / "tests/fixtures/chaoxing-domains.cjs"),
                str(browser.package()),executable,str(Path(directory) / "profile")],
                capture_output=True,text=True,encoding="utf-8",timeout=90,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            self.assertEqual(process.returncode,0,process.stderr)
            result = json.loads(process.stdout)
            self.assertEqual(result["families"],2)
            self.assertEqual(result["roles"],2)
            self.assertTrue(result["original_cookie_domains_preserved"])
            self.assertTrue(result["course_and_assignment_reads"])
            self.assertTrue(result["resource_read"])
            self.assertTrue(result["dual_family_selection_guard"])
            self.assertTrue(result["legacy_default"])
            self.assertTrue(result["root_identity_stable"])
            self.assertTrue(result["uid_conflict_blocked"])
            self.assertTrue(result["cross_root_verify_rejected"])
            self.assertEqual(result["writes"],0)
