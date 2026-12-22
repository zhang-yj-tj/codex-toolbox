"""Git publisher authentication regression fixtures, no live accounts or remote writes."""
from importlib.util import spec_from_file_location, module_from_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock
import hashlib
import json
import os
import queue
import sys
import tempfile
import threading
import time
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / 'plugins/git-publisher'
sys.path.insert(0, str(PACKAGE))
from publisher import ui, state
spec = spec_from_file_location('publisher_git_ui_entry_test', PACKAGE / 'main.py')
entry = module_from_spec(spec)
spec.loader.exec_module(entry)
SECRET = 'test-synthetic-credential-git-window'


class FixtureCipher:
    """Opaque reversible test fixture; no plaintext writes or real DPAPI access."""
    def __init__(self):
        self.values = {}

    def __call__(self, data, decrypt=False):
        if decrypt:
            return self.values[data]
        key = hashlib.sha256(data).digest()
        self.values[key] = data
        return key


class FakeWindow:
    def __init__(self, scenario):
        self.scenario=scenario
        self.variables=[]
        self.entry=[]
        self.combos=[]
        self.buttons={}
        self.bindings={}
        self.callbacks={}
        self.count=0
        self.destroyed=False

    def title(self,*args):pass
    def geometry(self,*args):pass
    def minsize(self,*args):pass
    def bind(self,name,callback):self.bindings[name]=callback
    def protocol(self,name,callback):self.bindings[name]=callback
    def mainloop(self):self.scenario(self)
    def destroy(self):self.destroyed=True;self.callbacks.clear()
    def after_cancel(self,identifier):self.callbacks.pop(identifier,None)
    def after(self,delay,callback):
        self.count+=1;self.callbacks[self.count]=(time.monotonic()+delay/1000,callback);return self.count
    def pump(self,condition):
        deadline=time.monotonic()+3
        while not condition():
            if time.monotonic()>deadline:raise AssertionError('Expected window state not reached')
            for key,(due,callback) in list(self.callbacks.items()):
                if key in self.callbacks and due<=time.monotonic():
                    del self.callbacks[key];callback()
            time.sleep(.002)


class FakeVariable:
    def __init__(self,parent,value=''):self.value=value;parent.variables.append(self)
    @staticmethod
    def check():
        if threading.current_thread() is not threading.main_thread():raise AssertionError('Worker accessed Tk')
    def get(self):self.check();return self.value
    def set(self,value):self.check();self.value=value


class FakeWidget:
    def __init__(self,parent,kind=None,**kwargs):
        self.root=parent if isinstance(parent,FakeWindow) else parent.root
        self.kind=kind;self.settings=kwargs;self.events={}
        if kind=='entry':self.root.entry.append(self)
        if kind=='combo':self.root.combos.append(self)
        if kwargs.get('command'):self.root.buttons[kwargs['text']]=self
    def pack(self,**kwargs):pass
    def grid(self,**kwargs):pass
    def columnconfigure(self,*args,**kwargs):pass
    def bind(self,name,callback):self.events[name]=callback
    def configure(self,**kwargs):
        FakeVariable.check();self.settings.update(kwargs)
    def click(self):self.settings['command']()


FAKE_TK=SimpleNamespace(StringVar=FakeVariable,ttk=SimpleNamespace(
    Frame=FakeWidget,Label=FakeWidget,Button=FakeWidget,
    Combobox=lambda *a,**k:FakeWidget(*a,kind='combo',**k),
    Entry=lambda *a,**k:FakeWidget(*a,kind='entry',**k)))


class GitLoginTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.home = Path(self.directory.name)
        self.cipher = FixtureCipher()
        self.patch_cipher = patch.object(state, 'protect', side_effect=self.cipher)
        self.patch_cipher.start()
        self.addCleanup(self.patch_cipher.stop)
        self.store = state.Store(self.home)

    def saved(self):
        first = {'id':'existing-github','provider':'github','origin':'https://github.com','login':'existing-owner','token':SECRET + '-old'}
        second = {'id':'existing-gogs','provider':'gogs','origin':'https://gogs.example.invalid','login':'gogs-owner','token':SECRET + '-other'}
        value={'accounts':{a['id']:a for a in (first,second)},'active':{a['origin']:a['id'] for a in (first,second)},'epoch':'fixture-epoch'}
        self.store.save_accounts(value)
        return value

    def test_missing_login_launches_supported_adapter_and_valid_account_is_reused(self):
        launch=Mock(return_value={'state':'window_opened','window_opened':True})
        with patch.object(ui,'load_launcher',return_value=SimpleNamespace(launch=launch)):
            self.assertEqual(ui.open_login(self.home,'stable')['state'],'window_opened')
            launch.assert_called_once_with(purpose='login',home=self.home,request_id='stable')
            self.saved()
            with patch.object(ui,'Client',side_effect=lambda account:SimpleNamespace(identity=lambda:account['login'])):
                result=ui.open_login(self.home,'next')
            self.assertTrue(result['configured'])
            self.assertTrue(result['reused'])
            self.assertFalse(result['window_opened'])
            self.assertEqual(launch.call_count,1)

    def test_network_failure_never_opens_or_replaces_saved_accounts(self):
        value=self.saved()
        with patch.object(ui,'Client') as client, patch.object(ui,'load_launcher') as launcher:
            client.return_value.identity.side_effect=ValueError('API_UNAVAILABLE: '+SECRET)
            result=ui.open_login(self.home)
        self.assertEqual(result['error_code'],'AUTHENTICATION_CHECK_UNAVAILABLE')
        self.assertNotIn(SECRET,json.dumps(result))
        launcher.assert_not_called()
        self.assertEqual(self.store.accounts(),value)

    def test_add_account_does_not_switch_default_or_publication_scope(self):
        original=self.saved()
        platforms={'platforms':[{'id':value['id'],'provider':value['provider'],'origin':value['origin'],'login':value['login']} for value in original['accounts'].values()]}
        self.store.save('publication-platforms',platforms)
        before=(self.home/'publication-platforms.json').read_bytes()
        with patch.object(ui,'Client',return_value=SimpleNamespace(identity=lambda:'new-owner')):
            result=ui.save_login(self.home,'github','https://github.com',SECRET,select=False)
        value=self.store.accounts()
        self.assertEqual(value['active'],original['active'])
        self.assertEqual(value['accounts']['existing-gogs'],original['accounts']['existing-gogs'])
        self.assertEqual(value['accounts']['existing-github'],original['accounts']['existing-github'])
        self.assertIn(result['id'],value['accounts'])
        self.assertNotIn(SECRET,json.dumps(result))
        self.assertNotIn(SECRET.encode(),(self.home/'accounts.dpapi').read_bytes())
        self.assertEqual((self.home/'publication-platforms.json').read_bytes(),before)

    def test_selected_account_identity_mismatch_does_not_change_any_account(self):
        original=self.saved()
        with patch.object(ui,'Client',return_value=SimpleNamespace(identity=lambda:'different-owner')):
            with self.assertRaisesRegex(ValueError,'ACCOUNT_IDENTITY_MISMATCH'):
                ui.save_login(self.home,'github','https://github.com',SECRET,expected_login='existing-owner',select=False)
        self.assertEqual(self.store.accounts(),original)

    def test_cancel_while_encryption_is_pending_preserves_previous_store(self):
        original=self.saved()
        entered,release,done=threading.Event(),threading.Event(),threading.Event()
        before=(self.home/'accounts.dpapi').read_bytes()

        def encrypt(data,decrypt=False):
            if not decrypt:
                entered.set();release.wait(3)
            return self.cipher(data,decrypt)

        class Tracked(ui.LoginAttempt):
            def _run(self, operation):
                try:super()._run(operation)
                finally:done.set()

        attempt=Tracked()
        with patch.object(state,'protect',side_effect=encrypt), patch.object(ui,'Client',return_value=SimpleNamespace(identity=lambda:'new-owner')):
            try:
                self.assertTrue(attempt.begin(lambda commit:ui.save_login(self.home,'github','https://github.com',SECRET,select=False,commit=commit)))
                self.assertTrue(entered.wait(2))
                self.assertFalse(attempt.begin(lambda commit:self.fail('duplicate')))
                self.assertTrue(attempt.cancel())
            finally:release.set()
            self.assertTrue(done.wait(2))
        self.assertEqual((self.home/'accounts.dpapi').read_bytes(),before)
        self.assertEqual(self.store.accounts(),original)
        with self.assertRaises(queue.Empty):attempt.events.get_nowait()

    def test_already_begun_atomic_commit_returns_actual_saved_result(self):
        original=self.saved()
        entered,release,done=threading.Event(),threading.Event(),threading.Event()
        replace=os.replace

        def replacing(source,destination):
            entered.set();release.wait(3);replace(source,destination)

        class Tracked(ui.LoginAttempt):
            def _run(self, operation):
                try:super()._run(operation)
                finally:done.set()

        attempt=Tracked()
        with patch.object(ui.os,'replace',side_effect=replacing), patch.object(ui,'Client',return_value=SimpleNamespace(identity=lambda:'new-owner')):
            try:
                self.assertTrue(attempt.begin(lambda commit:ui.save_login(self.home,'github','https://github.com',SECRET,select=False,commit=commit)))
                self.assertTrue(entered.wait(2))
                self.assertFalse(attempt.cancel())
            finally:release.set()
            self.assertTrue(done.wait(2))
        self.assertEqual(attempt.events.get_nowait(),('saving',None))
        kind,result=attempt.events.get_nowait()
        self.assertEqual(kind,'saved')
        self.assertNotIn(SECRET,repr(result))
        self.assertEqual(self.store.accounts()['active'],original['active'])
        self.assertIn(result['id'],self.store.accounts()['accounts'])

    def test_closing_before_unknown_commit_is_reported_uses_same_failure(self):
        completed_attempt = threading.Event()
        original_accounts = state.Store.accounts
        unknown_token = SECRET + '-unknown'
        reports = []
        attempts = []

        class TrackedAttempt(ui.LoginAttempt):
            def __init__(self):
                super().__init__()
                attempts.append(self)

            def _run(self, operation):
                try:
                    super()._run(operation)
                finally:
                    completed_attempt.set()

        def accounts(store):
            value = original_accounts(store)
            if any(account['token'] == unknown_token for account in value['accounts'].values()):
                raise OSError('Synthetic failure reading committed accounts')
            return value

        def scenario(window):
            token, status = window.variables[-2:]
            token.set(SECRET)
            window.buttons['验证并保存'].click()
            self.assertTrue(completed_attempt.wait(2))
            window.pump(lambda: 'prior-owner 已验证并保存' in status.get())

            completed_attempt.clear()
            token.set(unknown_token)
            window.buttons['验证并保存'].click()
            self.assertTrue(completed_attempt.wait(2))
            # The worker has exited, but the window has yet to handle the queued result.
            window.bindings['WM_DELETE_WINDOW']()
            if not window.destroyed:
                self.assertFalse(attempts[0].begin(lambda commit: self.fail('Repeated save')))
            window.pump(lambda: window.destroyed)

        window = FakeWindow(scenario)
        with patch.dict(sys.modules, {'tkinter': FAKE_TK}), \
                patch.object(ui, 'LoginAttempt', TrackedAttempt), \
                patch.object(state.Store, 'accounts', accounts), \
                patch.object(ui, 'Client', side_effect=lambda account: SimpleNamespace(
                    identity=lambda: 'unknown-owner' if account['token'] == unknown_token else 'prior-owner')):
            result = ui.gui(self.home, root_factory=lambda: window, on_state=reports.append)

        self.assertEqual(result, {'state': 'failed', 'configured': False, 'error_code': 'COMMIT_OUTCOME_UNKNOWN'})
        self.assertEqual(reports[-1], result)
        self.assertEqual({account['login'] for account in self.store.accounts()['accounts'].values()},
                         {'prior-owner', 'unknown-owner'})

    def test_business_401_opens_required_target_fallback_once_and_preserves_original_identity(self):
        self.saved()
        args={'account_id':'existing-gogs','owner':'gogs-owner','repository':'sample','state':'all'}
        with patch.object(entry,'_dispatch',side_effect=ValueError('AUTH_EXPIRED: '+SECRET)) as business, \
                patch.object(ui,'open_login',return_value={'state':'window_opened','window_opened':True}) as launch:
            with self.assertRaises(entry.AuthenticationPending) as caught:
                entry.dispatch(self.home,'list_issues',args)
        business.assert_called_once_with(self.home,'list_issues',args)
        launch.assert_called_once_with(self.home,require_input=True)
        result=caught.exception.result
        self.assertEqual(result['required_accounts'],[{'account_id':'existing-gogs','provider':'gogs','origin':'https://gogs.example.invalid','login':'gogs-owner'}])
        self.assertFalse(result['operation_replayed'])
        self.assertEqual(result['operation_state'],'not_executed')
        self.assertNotIn(SECRET,json.dumps(result))

    def test_network_and_unknown_business_states_never_trigger_replay(self):
        args={'operation_id':'a'*64}
        with patch.object(entry,'_dispatch',side_effect=ValueError('API_UNAVAILABLE')) as business,patch.object(ui,'open_login') as launch:
            with self.assertRaisesRegex(ValueError,'API_UNAVAILABLE'):
                entry.dispatch(self.home,'execute_forge_action',args)
        business.assert_called_once()
        launch.assert_not_called()
        pending={'state':'unknown','operation_id':args['operation_id'],'results':{'0':{'state':'unknown'}}}
        with patch.object(entry,'_dispatch',return_value=pending) as business,patch.object(ui,'open_login') as launch:
            self.assertEqual(entry.dispatch(self.home,'resume_publication',args),pending)
        business.assert_called_once()
        launch.assert_not_called()

    def test_masked_window_retries_same_token_and_adds_two_accounts_without_switching(self):
        original=self.saved()
        attempts=[]
        reports=[]

        class Client:
            def __init__(self,account):self.account=account
            def identity(self):
                if threading.current_thread() is threading.main_thread():raise AssertionError('Verification blocked Tk')
                attempts.append((self.account['provider'],self.account['token']))
                if len(attempts)==1:raise ValueError('API_UNAVAILABLE: '+SECRET)
                return 'new-github' if self.account['provider']=='github' else 'new-gitea'

        def scenario(window):
            selection,provider,server,token,status=window.variables
            self.assertEqual(window.entry[1].settings['show'],'*')
            token.set(SECRET)
            window.buttons['验证并保存'].click()
            self.assertEqual(window.entry[1].settings['state'],'disabled')
            window.bindings['<Return>'](None)
            window.pump(lambda:'暂时无法验证' in status.get())
            self.assertEqual(token.get(),SECRET)
            window.buttons['验证并保存'].click()
            window.pump(lambda:'new-github 已验证并保存' in status.get())
            self.assertFalse(window.destroyed)
            self.assertEqual(token.get(),'')
            provider.set('gitea')
            window.combos[1].events['<<ComboboxSelected>>']()
            server.set('https://gitea.example.invalid');token.set(SECRET+'-second')
            window.buttons['验证并保存'].click()
            window.pump(lambda:'new-gitea 已验证并保存' in status.get())
            window.buttons['取消'].click()  # Same button label has changed to 完成.
            self.assertTrue(window.destroyed)

        window=FakeWindow(scenario)
        with patch.dict(sys.modules,{'tkinter':FAKE_TK}),patch.object(ui,'Client',Client):
            result=ui.gui(self.home,root_factory=lambda:window,on_state=reports.append)
        self.assertEqual(result,{'state':'completed','configured':True})
        self.assertEqual(attempts,[('github',SECRET),('github',SECRET),('gitea',SECRET+'-second')])
        self.assertEqual(reports[-1],result)
        self.assertNotIn(SECRET,repr(reports))
        saved=self.store.accounts()
        self.assertEqual(saved['active']['https://github.com'],original['active']['https://github.com'])
        self.assertEqual(saved['active']['https://gogs.example.invalid'],original['active']['https://gogs.example.invalid'])
        self.assertEqual(len(saved['accounts']),4)

    def test_legacy_missing_routes_to_importer_and_does_not_open_token_form(self):
        from publisher import importer_login
        with patch.object(entry,'_dispatch',side_effect=ValueError('LEGACY_LOGIN_MISSING: missing')) as business, \
                patch.object(importer_login,'open_importer_login',return_value={'state':'window_opened','window_opened':True}) as launch, \
                patch.object(ui,'open_login') as pat:
            with self.assertRaises(entry.AuthenticationPending) as caught:
                entry.dispatch(self.home,'marketplace_feedback',{'action':'find','record':{'id':'a'*32}})
        launch.assert_called_once_with(self.home,request_id=None)
        pat.assert_not_called()
        business.assert_called_once()
        self.assertEqual(caught.exception.result['required_accounts'][0]['provider'],'gogs')

    def test_official_cli_reuse_never_places_token_in_arguments_or_result(self):
        with patch.object(ui.shutil,'which',return_value='gh.exe'), \
                patch.object(ui.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=SECRET.encode())) as run, \
                patch.object(ui,'Client',return_value=SimpleNamespace(identity=lambda:'github-account')):
            result=ui.reuse_github_cli_login(self.home,expected_login='github-account')
        self.assertEqual(run.call_args.args[0],['gh.exe','auth','token','--hostname','github.com'])
        self.assertNotIn(SECRET,repr(result))
        self.assertNotIn(SECRET,repr(run.call_args.args))
        self.assertEqual(result['login'],'github-account')

    def test_browser_login_uses_isolated_dpapi_and_saves_only_verified_account(self):
        old = self.saved()
        token_with_padding = SECRET + '=fixture='
        calls = []

        def gcm(executable, arguments, directory, env, cancelled, **options):
            self.assertEqual(executable, 'git-credential-manager.exe')
            self.assertEqual(env['GCM_CREDENTIAL_STORE'], 'dpapi')
            self.assertEqual(Path(env['GCM_DPAPI_STORE_PATH']).parent, Path(directory))
            self.assertNotIn('GCM_TRACE', env)
            self.assertNotIn('GCM_GITHUB_OAUTH_CLIENTSECRET', env)
            self.assertNotIn('GIT_CONFIG_PARAMETERS', env)
            self.assertNotIn(SECRET, repr((arguments, env, options)))
            calls.append((arguments, directory, env['GCM_INTERACTIVE']))
            if arguments[:2] == ['github', 'list']:
                return 'new-owner\r\n'
            if arguments == ['get']:
                self.assertEqual(options['request'], b'protocol=https\nhost=github.com\nusername=new-owner\n\n')
                return f'username=new-owner\r\npassword={token_with_padding}\r\n'

        environment = {**os.environ, 'GCM_TRACE': '1', 'GCM_GITHUB_OAUTH_CLIENTSECRET': 'ignored',
                       'GIT_CONFIG_PARAMETERS': 'ignored'}
        with patch.object(ui.os, 'environ', environment), \
                patch.object(ui, '_find_credential_manager', return_value='git-credential-manager.exe'), \
                patch.object(ui, '_run_credential_manager', side_effect=gcm), \
                patch.object(ui, 'Client', return_value=SimpleNamespace(identity=lambda: 'new-owner')) as client:
            result = ui.github_browser_login(self.home, threading.Event())
        self.assertEqual(calls[0][0], ['github', 'login', '--url', 'https://github.com', '--browser'])
        self.assertEqual([interactive for _, _, interactive in calls], ['1', '0', '0'])
        self.assertEqual(len({directory for _, directory, _ in calls}), 1)
        self.assertFalse(Path(calls[0][1]).exists())
        self.assertEqual(client.call_args.args[0]['token'], token_with_padding)
        self.assertNotIn(SECRET, repr(result))
        self.assertEqual(result['login'], 'new-owner')
        value = self.store.accounts()
        self.assertEqual(value['active'], old['active'])
        self.assertEqual(value['accounts']['existing-github'], old['accounts']['existing-github'])
        self.assertEqual(value['accounts'][result['id']]['token'], token_with_padding)
        self.assertNotIn(SECRET.encode(), (self.home/'accounts.dpapi').read_bytes())

    def test_browser_login_requires_one_exact_nonempty_password_field(self):
        replies = {
            'field absent': f'username=new-owner\npassword_hint={SECRET}\n',
            'separator absent': 'password\n',
            'value empty': 'password=\n',
            'duplicate': f'password={SECRET}\npassword={SECRET}-duplicate\n',
        }
        for case, reply in replies.items():
            with self.subTest(case=case), \
                    patch.object(ui, '_find_credential_manager', return_value='git-credential-manager.exe'), \
                    patch.object(ui, '_run_credential_manager', side_effect=[None, 'new-owner\n', reply]), \
                    patch.object(ui, 'Client') as client:
                with self.assertRaisesRegex(ui.LoginError, 'GITHUB_BROWSER_AUTH_FAILED'):
                    ui.github_browser_login(self.home, threading.Event())
                client.assert_not_called()
        self.assertEqual(self.store.accounts()['accounts'], {})

    def test_browser_login_never_imports_different_or_ambiguous_account(self):
        old = self.saved()
        for reply, code in [('wrong-owner\n', 'ACCOUNT_IDENTITY_MISMATCH'),
                            ('existing-owner\nwrong-owner\n', 'GITHUB_BROWSER_AUTH_FAILED'),
                            ('', 'GITHUB_BROWSER_AUTH_FAILED')]:
            with self.subTest(reply=reply), \
                    patch.object(ui, '_find_credential_manager', return_value='git-credential-manager.exe'), \
                    patch.object(ui, '_run_credential_manager', side_effect=[None, reply]) as command, \
                    patch.object(ui, 'Client') as client:
                with self.assertRaisesRegex(ui.LoginError, code):
                    ui.github_browser_login(self.home, threading.Event(), 'existing-owner')
                self.assertEqual(command.call_count, 2)
                self.assertEqual(command.call_args_list[0].args[1][-2:], ['--username', 'existing-owner'])
                client.assert_not_called()
            self.assertEqual(self.store.accounts(), old)

    def test_credential_manager_browser_wait_can_be_cancelled(self):
        cancelled = threading.Event()
        child = Mock(returncode=None)
        child.poll.return_value = None

        def wait_for_browser(**kwargs):
            cancelled.set()
            raise ui.subprocess.TimeoutExpired('gcm', kwargs['timeout'])

        child.communicate.side_effect = wait_for_browser
        with patch.object(ui.subprocess, 'Popen') as process:
            process.return_value.__enter__.return_value = child
            with self.assertRaises(ui.LoginCancelled):
                ui._run_credential_manager(
                    'git-credential-manager.exe', ['github', 'login', '--browser'],
                    self.home, {}, cancelled, timeout=300)
        child.kill.assert_called_once()
        self.assertEqual(process.call_args.args[0][-2:], ['--browser', '--no-ui'])
        self.assertEqual(process.call_args.kwargs['stderr'], ui.subprocess.DEVNULL)
        self.assertEqual(process.call_args.kwargs['stdout'], ui.subprocess.DEVNULL)

    def test_cancel_after_browser_authorization_prevents_publisher_save(self):
        previous = self.saved()
        entered, release, done = threading.Event(), threading.Event(), threading.Event()

        def verify():
            entered.set()
            if not release.wait(3):
                raise AssertionError('Verification was not released')
            return 'new-owner'

        class TrackedAttempt(ui.LoginAttempt):
            def _run(self, operation):
                try:
                    super()._run(operation)
                finally:
                    done.set()

        attempt = TrackedAttempt()
        with patch.object(ui, '_find_credential_manager', return_value='git-credential-manager.exe'), \
                patch.object(ui, '_run_credential_manager',
                             side_effect=[None, 'new-owner\n', f'password={SECRET}\n']) as gcm, \
                patch.object(ui, 'Client', return_value=SimpleNamespace(identity=verify)):
            self.assertTrue(attempt.begin(
                lambda commit: ui.github_browser_login(self.home, attempt.cancelled, commit=commit),
                wait_on_cancel=True))
            try:
                self.assertTrue(entered.wait(2))
                self.assertFalse(Path(gcm.call_args.args[2]).exists())
                self.assertTrue(attempt.cancel())
            finally:
                release.set()
            self.assertTrue(done.wait(2))
        self.assertEqual(self.store.accounts(), previous)
        self.assertTrue(attempt.events.empty())

    def test_browser_button_runs_one_attempt_and_reports_verified_saved_state(self):
        reports = []
        started, authorized = threading.Event(), threading.Event()

        def sign_in(home, cancelled, expected_login, *, commit):
            self.assertFalse(cancelled.is_set())
            self.assertIsNone(expected_login)
            started.set()
            if not authorized.wait(3):
                raise AssertionError('Browser test did not finish')
            return ui.save_login(home, 'github', 'https://github.com', SECRET, commit=commit)

        def scenario(window):
            button = window.buttons['在浏览器授权 GitHub']
            status = window.variables[-1]
            button.click()
            self.assertTrue(started.wait(2))
            self.assertIn('请留意默认浏览器', status.get())
            self.assertEqual(button.settings['state'], 'disabled')
            button.click()
            authorized.set()
            window.pump(lambda: 'browser-owner 已验证并保存' in status.get())
            window.buttons['取消'].click()

        window = FakeWindow(scenario)
        with patch.dict(sys.modules, {'tkinter': FAKE_TK}), \
                patch.object(ui, 'github_browser_login', side_effect=sign_in) as login, \
                patch.object(ui, 'Client', return_value=SimpleNamespace(identity=lambda: 'browser-owner')):
            result = ui.gui(self.home, root_factory=lambda: window, on_state=reports.append)
        login.assert_called_once()
        self.assertEqual(result, {'state':'completed', 'configured':True})
        self.assertEqual(reports[-1], result)
        self.assertNotIn(SECRET, repr(reports))

    def test_absolute_launcher_is_not_a_different_plugins_module(self):
        marker=SimpleNamespace(_plugin=lambda:'another-plugin')
        with patch.dict(sys.modules,{'interaction_launcher':marker}):
            self.assertEqual(ui.load_launcher()._plugin(),'git-publisher')


if __name__=='__main__':
    unittest.main()
