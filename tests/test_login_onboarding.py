"""Native login dispatch must preserve identity, unknown receipts and no-secret output."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugins/toolbox-manager'))
from toolbox.login import native_root, onboarding
from toolbox.manager import Manager
from toolbox.storage import ToolboxError, tree_digest


class LoginOnboardingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'native'
        self.root.mkdir()
        (self.root / 'interaction_launcher.py').write_text('# synthetic packaged adapter\n',encoding='utf-8')
        (self.root / 'main.py').write_text('# synthetic plugin\n',encoding='utf-8')
        self.prepared = {'native_registered':True,'marketplace_source':'https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox.git',
                         'source_sha256':tree_digest(self.root)}
        self.manager = Manager(None, self.base / 'manager')
        self.manager.state = Mock(return_value={'plugins':{'antigravity-bridge':self.prepared,'plugin-importer':self.prepared,'colab-compute':self.prepared}})
        self.manager._verified_native_install = Mock(return_value=str(self.root))

    def response(self, value, code=0):
        return SimpleNamespace(returncode=code,stdout=json.dumps(value).encode('utf-8'),stderr=b'never forward provider output')

    def test_registration_and_fixed_plugin_are_required(self):
        self.prepared['native_registered'] = False
        with patch('toolbox.login.subprocess.run') as run:
            with self.assertRaises(ToolboxError):onboarding(self.manager,'antigravity-bridge')
            with self.assertRaises(ToolboxError):onboarding(self.manager,'unknown-package')
            run.assert_not_called()

    def test_modified_native_package_cannot_execute(self):
        (self.root / 'main.py').write_text('changed',encoding='utf-8')
        with patch('toolbox.login.subprocess.run') as run:
            with self.assertRaises(ToolboxError):onboarding(self.manager,'antigravity-bridge')
            run.assert_not_called()

    def test_missing_old_entry_is_unavailable_without_execution(self):
        (self.root / 'interaction_launcher.py').unlink()
        self.prepared['source_sha256'] = tree_digest(self.root)
        with patch('toolbox.login.subprocess.run') as run:
            result=onboarding(self.manager,'antigravity-bridge')
            self.assertEqual(result['state'],'interaction_unsupported')
            run.assert_not_called()

    def test_uses_fixed_unicode_json_safe_process_and_actual_window_field(self):
        with patch('toolbox.login.subprocess.run',return_value=self.response({'state':'window_opened','window_opened':True,'interaction_id':'a'*32})) as run:
            result=onboarding(self.manager,'antigravity-bridge','首次登录-1')
        self.assertTrue(result['window_opened'])
        args,kw=run.call_args
        self.assertEqual(args[0][-1],'--request-stdin')
        self.assertEqual(json.loads(kw['input'])['arguments']['request_id'],'首次登录-1')
        self.assertEqual(Path(kw['cwd']),self.root)
        self.assertEqual(kw['env']['TOOLBOX_HOME'],str(self.manager.home))
        self.assertIn('creationflags',kw)
        self.assertFalse(kw.get('shell',False))

    def test_timeout_is_unknown_and_no_request_replay(self):
        with patch('toolbox.login.subprocess.run',side_effect=subprocess.TimeoutExpired('synthetic',45)) as run:
            result=onboarding(self.manager,'antigravity-bridge','same-request')
        self.assertEqual(result['state'],'unknown')
        self.assertEqual(run.call_count,1)
        self.assertEqual(result['request_id'],'same-request')

    def test_provider_secrets_and_stderr_are_not_exposed(self):
        value={'state':'ready','window_opened':False,'signed_in':True,'token':'synthetic-sensitive-value','notice':'provider payload'}
        with patch('toolbox.login.subprocess.run',return_value=self.response(value)):
            result=onboarding(self.manager,'antigravity-bridge')
        self.assertTrue(result['signed_in'])
        self.assertNotIn('synthetic-sensitive-value',json.dumps(result))
        self.assertNotIn('notice',result)

    def test_descriptor_cannot_claim_open_without_required_status(self):
        with patch('toolbox.login.subprocess.run',return_value=self.response({'configured':True})):
            result=onboarding(self.manager,'antigravity-bridge')
        self.assertEqual(result['state'],'unknown')
        self.assertFalse(result['window_opened'])

    def test_failed_registration_never_runs_onboarding(self):
        result={'status':'pending'}
        with patch.object(self.manager,'login') as login:
            self.manager._add_login_registration_onboarding(result)
        login.assert_not_called()
        self.assertEqual(result['login_onboarding']['state'],'native_unverified')

    def test_onboarding_problem_does_not_relabel_successful_installation(self):
        result={'status':'registered'}
        with patch.object(self.manager,'login',side_effect=ToolboxError('synthetic unavailable')):
            self.manager._add_login_registration_onboarding(result)
        self.assertEqual(result['status'],'registered')
        self.assertFalse(result['login_onboarding']['window_opened'])

    def test_importer_login_does_not_reinstall_dependency(self):
        with patch('toolbox.login.subprocess.run',return_value=self.response({'state':'ready','window_opened':False,'configured':True})) as run:
            result=onboarding(self.manager,'plugin-importer','request')
        self.assertEqual(run.call_args.args[0][-3:],['login','--request-id','request'])
        self.assertNotIn('setup',run.call_args.args[0])
        self.assertTrue(result['configured'])

    def test_colab_uses_packaged_login_without_secrets(self):
        with patch('toolbox.login.subprocess.run',return_value=self.response({'state':'window_opened','window_opened':True,'interaction_id':'a'*32,'token':'synthetic-sensitive-value'})) as run:
            result=onboarding(self.manager,'colab-compute','same-request')
        self.assertEqual(run.call_args.args[0][-3:],['login','--request-id','same-request'])
        self.assertTrue(result['window_opened'])
        self.assertNotIn('synthetic-sensitive-value',json.dumps(result))

    def test_unspecified_login_does_not_reuse_a_permanent_finished_request(self):
        with patch('toolbox.login.subprocess.run',return_value=self.response({'state':'window_opened','window_opened':True})) as run:
            onboarding(self.manager,'antigravity-bridge')
        self.assertEqual(json.loads(run.call_args.kwargs['input'])['arguments'],{})


if __name__=='__main__':unittest.main()
