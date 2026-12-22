"""Cross-plugin login receipts preserve failed operations and current auth state."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'plugins/plugin-importer'))
import publisher_bridge


def agy_entry():
    path=ROOT/'plugins/antigravity-bridge'
    sys.path.insert(0,str(path))
    spec=importlib.util.spec_from_file_location('login_integration_agy',path/'main.py')
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LoginIntegrationTests(unittest.TestCase):
    def test_importer_bridge_keeps_safe_auth_receipt_without_false_success(self):
        response={'ok':False,'state':'authentication_required','error':'LEGACY_LOGIN_MISSING',
                  'operation_state':'inspect_existing_receipt','login':{'state':'window_opened',
                  'window_opened':True,'interaction_id':'a'*32,'token':'test-secret-not-for-receipt'}}
        completed=SimpleNamespace(returncode=1,stdout=json.dumps(response).encode('utf-8'))
        with patch.object(publisher_bridge,'locate',return_value=ROOT/'plugins/git-publisher'), \
             patch.object(publisher_bridge.subprocess,'run',return_value=completed) as run:
            with self.assertRaises(publisher_bridge.PublisherAuthenticationRequired) as error:
                publisher_bridge.invoke('marketplace_feedback',{'action':'create','record':{}})
        value=error.exception.result
        self.assertTrue(value['login']['window_opened'])
        self.assertEqual(value['operation_state'],'inspect_existing_receipt')
        self.assertFalse(value['operation_replayed'])
        self.assertNotIn('test-secret-not-for-receipt',json.dumps(value))
        self.assertEqual(run.call_count,1)

    def test_busy_snapshot_survives_both_importer_bridge_boundaries(self):
        sys.path.insert(0,str(ROOT/'plugins/git-publisher'))
        from publisher import importer_login, ui
        observation={'state':'unknown','window_opened':True,'updated':123.5,'error_code':'COMMIT_OUTCOME_UNKNOWN'}
        busy={'state':'unknown','error_code':'INTERACTION_STATE_BUSY','window_requested':True,
              'window_opened':False,'automatic_retry':False,'interaction_id':'a'*32,
              'last_observed':{**observation,'token':'synthetic-private-marker'}}
        with tempfile.TemporaryDirectory() as directory:
            home=Path(directory)
            codex=home/'codex';codex.mkdir()
            (codex/'config.toml').write_text('[plugins."plugin-importer@codex-toolbox"]\nenabled=true\n',encoding='utf-8')
            root=codex/'plugins/cache/codex-toolbox/plugin-importer/0.3.8'
            registered={'native_registered':True,'version':'0.3.8','native_marketplace':'codex-toolbox',
                        'native_installed_path':str(root),'source_sha256':'a'*64}
            loaded=SimpleNamespace(_toolbox_home=lambda:home,_codex_home=lambda:codex,_file=Path,_path=Path,
                                   _tree_digest=lambda _:registered['source_sha256'])
            loaded._read=lambda path,*args: {'plugins':{'plugin-importer':registered}} if path.name=='state.json' else {'name':'plugin-importer','version':'0.3.8'}
            process=SimpleNamespace(returncode=0,stdout=json.dumps(busy).encode())
            with patch.object(ui,'load_launcher',return_value=loaded),patch.object(importer_login.subprocess,'run',return_value=process) as run:
                receipt=importer_login.open_importer_login(request_id='original')
            run.assert_called_once()
        wrapped=publisher_bridge.PublisherAuthenticationRequired({'error':'LEGACY_LOGIN_MISSING','login':receipt}).result
        for value in (receipt,wrapped['login']):
            self.assertEqual(value['state'],'unknown')
            self.assertFalse(value['window_opened'])
            self.assertFalse(value['automatic_retry'])
            self.assertEqual(value['interaction_id'],'a'*32)
            self.assertEqual(value['last_observed'],observation)
            self.assertNotIn('synthetic-private-marker',json.dumps(value))
        self.assertFalse(wrapped['operation_replayed'])

    def test_importer_bridge_does_not_convert_non_auth_failure_into_login(self):
        response=SimpleNamespace(returncode=1,stdout=b'{"ok":false,"error":"MARKETPLACE_SCAN_REVIEW_REQUIRED"}')
        with patch.object(publisher_bridge,'locate',return_value=ROOT/'plugins/git-publisher'), \
             patch.object(publisher_bridge.subprocess,'run',return_value=response):
            with self.assertRaisesRegex(ValueError,'MARKETPLACE_SCAN_REVIEW_REQUIRED') as error:
                publisher_bridge.invoke('publish_marketplace',{})
        self.assertNotIsInstance(error.exception,publisher_bridge.PublisherAuthenticationRequired)

    def test_importer_dependency_has_one_owner_for_initial_login(self):
        fake=Mock()
        fake.install.return_value={'registration':{'status':'registered'}}
        fake.state.return_value={'plugins':{'git-publisher':{'native_registered':True,'version':'0.3.3',
                               'native_installed_path':str(ROOT/'plugins/git-publisher'),'source_sha256':'a'*64}}}
        sys.path.insert(0,str(ROOT/'plugins/toolbox-manager'))
        with patch.object(publisher_bridge,'checkout',return_value=ROOT), \
             patch('toolbox.manager.Manager',return_value=fake), \
             patch.object(publisher_bridge,'verify_root',return_value=ROOT/'plugins/git-publisher'):
            result=publisher_bridge.bootstrap(ROOT)
        fake.install.assert_called_once_with('git-publisher',register=True,interactive_onboarding=False)
        self.assertTrue(result['native_registered'])

    def test_long_business_request_keeps_auth_request_within_supported_scope(self):
        module=agy_entry()
        engine=SimpleNamespace(runner=object(),home=Path('test-home'),launch=Mock(side_effect=ValueError('LOGIN_REQUIRED: missing')))
        account={'state':'signed_out','signed_in':False,'cli_available':True}
        with patch.object(module,'Engine',return_value=engine), \
             patch.object(module,'probe_account',return_value=account), \
             patch.object(module,'open_window',return_value={'state':'window_opened','window_opened':True}) as window:
            result=module.dispatch('test-home','start_task',{'task_id':'a'*32,'request_id':'r'*200})
        self.assertFalse(result['task_started'])
        self.assertNotIn('request_id',window.call_args.kwargs)
        self.assertEqual(engine.launch.call_args.kwargs['request_id'],'r'*200)

    def test_auth_unknown_does_not_turn_a_network_problem_into_login(self):
        module=agy_entry()
        engine=SimpleNamespace(runner=object(),home=Path('test-home'),launch=Mock(side_effect=ValueError('LOGIN_REQUIRED: missing')))
        with patch.object(module,'Engine',return_value=engine), \
             patch.object(module,'probe_account',return_value={'state':'unknown','signed_in':None,'cli_available':True}), \
             patch.object(module,'open_window') as window:
            result=module.dispatch('test-home','start_task',{'task_id':'a'*32,'request_id':'request'})
        self.assertEqual(result['state'],'authentication_unknown')
        self.assertFalse(result['window_opened'])
        window.assert_not_called()

    def test_existing_halted_or_completed_task_is_not_replayed_for_login(self):
        module=agy_entry()
        engine=SimpleNamespace(launch=Mock(return_value={'state':'halted'}))
        with patch.object(module,'Engine',return_value=engine),patch.object(module,'open_window') as window:
            result=module.dispatch('test-home','start_task',{'task_id':'a'*32,'request_id':'request'})
        self.assertEqual(result['state'],'halted')
        window.assert_not_called()
        self.assertEqual(engine.launch.call_count,1)


if __name__=='__main__':unittest.main()
