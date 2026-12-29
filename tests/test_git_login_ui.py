"""Git publisher authentication regression fixtures, no live accounts or remote writes."""
from importlib.util import spec_from_file_location, module_from_spec
from pathlib import Path
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import patch, Mock
import hashlib
import json
import os
import queue
import sqlite3
import sys
import tempfile
import threading
import time
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / 'plugins/git-publisher'
sys.path.insert(0, str(PACKAGE))
from publisher import ui, state, login_recovery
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
        self.labels=[]
        self.combos=[]
        self.buttons={}
        self.bindings={}
        self.callbacks={}
        self.count=0
        self.destroyed=False

    def title(self,*args):pass
    def geometry(self,*args):pass
    def minsize(self,*args):pass
    def winfo_pixels(self,distance):return 320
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
    def __init__(self,parent,value=''):self.value=value;self.writers=[];parent.variables.append(self)
    @staticmethod
    def check():
        if threading.current_thread() is not threading.main_thread():raise AssertionError('Worker accessed Tk')
    def get(self):self.check();return self.value
    def trace_add(self,mode,callback):
        assert mode=='write'
        self.writers.append(callback)
    def set(self,value):
        self.check();self.value=value
        for callback in self.writers:callback()


class FakeWidget:
    def __init__(self,parent,kind=None,**kwargs):
        self.root=parent if isinstance(parent,FakeWindow) else parent.root
        self.kind=kind;self.settings=kwargs;self.events={}
        if kind=='entry':self.root.entry.append(self)
        if kind=='label':self.root.labels.append(self)
        if kind=='combo':self.root.combos.append(self)
        if kwargs.get('command'):self.root.buttons[kwargs['text']]=self
    def pack(self,**kwargs):pass
    def grid(self,**kwargs):self.visible=True
    def grid_remove(self):self.visible=False
    def columnconfigure(self,*args,**kwargs):pass
    def rowconfigure(self,*args,**kwargs):pass
    def winfo_reqheight(self):return 36
    def bind(self,name,callback):self.events[name]=callback
    def configure(self,**kwargs):
        FakeVariable.check();self.settings.update(kwargs)
    def click(self):self.settings['command']()


FAKE_TK=SimpleNamespace(StringVar=FakeVariable,ttk=SimpleNamespace(
    Frame=FakeWidget,Label=lambda *a,**k:FakeWidget(*a,kind='label',**k),Button=FakeWidget,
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
        launcher=ui.load_launcher()
        launcher._root=lambda *args:self.home/'interactions'
        launcher.launch=launch
        with patch.object(ui,'load_launcher',return_value=launcher):
            self.assertEqual(ui.open_login(self.home,'stable')['state'],'window_opened')
            launch.assert_called_once_with(purpose='login',home=self.home,request_id='stable')
            self.saved()
            with patch.object(ui,'Client',side_effect=lambda account:SimpleNamespace(identity=lambda:account['login'])):
                result=ui.open_login(self.home,'next')
            self.assertTrue(result['configured'])
            self.assertTrue(result['reused'])
            self.assertFalse(result['window_opened'])
            self.assertEqual(launch.call_count,1)

    def abandoned(self):
        """Persistent UI record and older synthetic vault, independent of the signed-in desktop."""
        saved=self.saved()
        del saved['accounts']['existing-github'],saved['active']['https://github.com']
        self.store.save_accounts(saved)
        launcher=ui.load_launcher()
        root=self.home/'git-publisher'/'interactions'
        root.mkdir(parents=True)
        launcher._root=lambda *args:root
        ident='a'*32
        scope=launcher._scope(self.home)
        created=time.time()-5
        os.utime(self.home/'accounts.dpapi',(created-30,created-30))
        record={'target':str(self.home),'scope':scope,'worker_pid':11,'worker_start':22,
                'window_opened':False,'created':created,'updated':time.time(),'state':'unknown',
                'phase':'finished','error_code':'WORKER_OUTCOME_UNKNOWN','ticket_outcome':'',
                'device':None,'check_state_access':False}
        launcher._save(root,{'requests':{launcher._request_hash(scope,'old'):ident},'records':{ident:record}})
        launcher._atomic(launcher._result_path(root,ident),{'interaction_id':ident,'state':'shown','configured':False})
        launcher.verify_controller=Mock(return_value=self.home)
        launcher._process=Mock(return_value=('gone',0))
        return launcher,root,ident


    def orphan(self):
        launcher, root, ident = self.abandoned()
        value = launcher._registry(root)
        value['records'][ident].update(created=time.time()-5000, updated=time.time()-4600)
        launcher._save(root, value)
        self.saved()  # Newer readable account store including GitHub.
        broker = self.home / 'broker.sqlite3'
        detail = json.dumps({'started': True, 'pid': 33, 'process_start': 44}).encode()
        window = json.dumps({'pid': 33, 'process_start': 44, 'class': 'CoWorkTkHost_9'}).encode()
        with closing(sqlite3.connect(broker)) as db, db:
            db.executescript('''
                CREATE TABLE sessions(id,request,state,mode,label);
                CREATE TABLE operations(session,request,state,payload);
                CREATE TABLE leases(session,payload,expires);
                CREATE TABLE browser_owners(session);
            ''')
            db.execute("INSERT INTO sessions VALUES(1,?,'open','shared','git-publisher login')",(ident+'-session',))
            db.execute("INSERT INTO operations VALUES(1,?,'completed',?)",(ident+'-launch',detail))
            db.execute("INSERT INTO leases VALUES(1,?,?)",(window,time.time()-3500))
        controller = SimpleNamespace(home=self.home, unseal=json.loads)
        codec = patch.object(login_recovery, '_controller_state', return_value=controller)
        codec.start()
        self.addCleanup(codec.stop)
        return launcher, root, ident, broker

    def observed_successor(self):
        launcher, root, old, broker = self.orphan()
        with patch.object(launcher.subprocess,'Popen',side_effect=OSError('synthetic')):
            first = login_recovery.independent_login(launcher,self.home,'fresh',old)
        ident = first['interaction_id']
        registry = launcher._registry(root)
        registry['records'][ident].update(worker_pid=55,worker_start=66,state='unknown',phase='finished',
                                         error_code='WINDOW_OBSERVATION_UNKNOWN',window_opened=False,
                                         created=time.time()-1200,updated=time.time()-1100)
        launcher._save(root,registry)
        receipt = {'interaction_id':ident,'state':'completed','configured':True,'foreground_verified':True}
        launcher._atomic(launcher._result_path(root,ident),receipt)
        payload = json.dumps({'started':True,'pid':77,'process_start':88}).encode()
        with closing(sqlite3.connect(broker)) as db, db:
            db.execute("INSERT INTO sessions VALUES(2,?,'closed','shared','git-publisher login')",(ident+'-session',))
            db.execute("INSERT INTO operations VALUES(2,?,'completed',?)",(ident+'-launch',payload))
        return launcher,root,old,ident,broker

    def test_explicit_terminal_successor_preserves_both_historical_unknowns(self):
        launcher,root,old,ident,broker = self.observed_successor()
        original = launcher._registry(root)
        prior_audit = (root/(old+'.independent.json')).read_bytes()
        old_db = broker.read_bytes()
        vault = (self.home/'accounts.dpapi').read_bytes()
        def recover(previous, key):
            return ui.open_login(self.home,key,recover_interaction_id=previous)
        with patch.object(ui,'load_launcher',return_value=launcher), \
                patch.object(launcher.subprocess,'Popen',side_effect=OSError('synthetic')) as start, \
                patch.object(ui,'github_browser_login') as oauth, patch.object(ui,'save_login') as save:
            self.assertFalse(recover(ident,'old')['window_requested'])
            self.assertFalse(recover(ident,'fresh')['window_requested'])
            self.assertFalse(recover(old,'third')['window_requested'])
            result = recover(ident,'third')
            new = result['interaction_id']
            self.assertNotIn(new,[old,ident])
            self.assertEqual(result['previous_provider_outcome'],'unknown')
            self.assertEqual(recover(ident,'third')['interaction_id'],new)
            self.assertEqual(recover(old,'fresh')['interaction_id'],ident)
            self.assertEqual(start.call_count,1)
            oauth.assert_not_called()
            save.assert_not_called()
            for key, expected in [('old',old),('fresh',ident)]:
                receipt = ui.open_login(self.home,key)
                self.assertEqual((receipt['state'],receipt['interaction_id']),('unknown',expected))
            self.assertEqual(ui.open_login(self.home,'third')['interaction_id'],new)
        stored = launcher._registry(root)
        self.assertEqual(stored['records'][old],original['records'][old])
        self.assertEqual(stored['records'][ident],original['records'][ident])
        audit = launcher._independent_logins(root,stored)
        self.assertEqual(audit[old]['successor'],ident)
        self.assertEqual(audit[ident]['successor'],new)
        self.assertEqual(audit[ident]['provider_outcome'],'unknown')
        self.assertEqual((root/(old+'.independent.json')).read_bytes(),prior_audit)
        self.assertEqual(broker.read_bytes(),old_db)
        self.assertEqual((self.home/'accounts.dpapi').read_bytes(),vault)

    def test_terminal_follow_up_requires_exact_receipt_closed_session_and_no_lease(self):
        launcher,root,old,ident,broker = self.observed_successor()
        path = launcher._result_path(root,ident)
        receipt = launcher._read(path)
        original = launcher._registry(root)
        def reject():
            result=login_recovery.independent_login(launcher,self.home,'third',ident)
            self.assertFalse(result['window_requested'])
            self.assertEqual(launcher._registry(root),original)
        with patch.object(launcher.subprocess,'Popen') as start:
            for mutation in ({'configured':False},{'interaction_id':old},{'error_code':'COMMIT_OUTCOME_UNKNOWN'},
                             {'state':'shown','configured':False},{'state':'cancelled','configured':False}):
                with self.subTest(mutation=mutation):
                    launcher._atomic(path,{**receipt,**mutation})
                    reject()
            launcher._atomic(path,receipt)
            for pid in (55,77):
                launcher._process.side_effect=lambda p,identity:('alive' if p==pid else 'gone',identity)
                reject()
            launcher._process.side_effect=None
            for code in ('COMMIT_OUTCOME_UNKNOWN','WINDOW_LAUNCH_OUTCOME_UNKNOWN','WINDOW_OR_RECEIPT_UNVERIFIED'):
                altered=launcher._registry(root)
                altered['records'][ident]['error_code']=code
                launcher._save(root,altered)
                self.assertFalse(login_recovery.independent_login(launcher,self.home,'third',ident)['window_requested'])
                launcher._save(root,original)
            baseline=broker.read_bytes()
            for sql in ("UPDATE sessions SET state='open' WHERE id=2",
                        "INSERT INTO leases VALUES(2,NULL,NULL)",
                        "INSERT INTO leases SELECT 2,payload,expires FROM leases WHERE session=1",
                        "INSERT INTO operations VALUES(2,'other','running',NULL)",
                        "INSERT INTO browser_owners VALUES(2)"):
                with self.subTest(change=sql):
                    broker.write_bytes(baseline)
                    with closing(sqlite3.connect(broker)) as db, db:
                        db.execute(sql)
                    reject()
            start.assert_not_called()

    def test_explicit_independent_login_is_atomic_and_preserves_unknown(self):
        launcher, root, ident, broker = self.orphan()
        old = launcher._registry(root)
        old_ui = launcher._result_path(root,ident).read_bytes()
        before = broker.read_bytes(), (self.home/'accounts.dpapi').read_bytes()
        with patch.object(ui,'load_launcher',return_value=launcher), \
                patch.object(launcher.subprocess,'Popen',side_effect=OSError('no actual UI')) as spawn, \
                patch.object(ui,'github_browser_login') as browser, patch.object(ui,'save_login') as save, \
                patch.object(ui,'saved_login_state') as probe:
            def recover(key):
                return entry.dispatch(self.home,'login',{'request_id':key,'recover_interaction_id':ident})
            self.assertFalse(recover('old')['window_requested'])
            self.assertEqual(launcher._registry(root),old)
            result = recover('fresh')
            new = result['interaction_id']
            self.assertNotEqual(ident,new)
            self.assertEqual(result['previous_provider_outcome'],'unknown')
            self.assertEqual(result['error_code'],'WORKER_START_FAILED')
            self.assertEqual(recover('fresh')['interaction_id'],new)
            self.assertFalse(recover('different')['window_requested'])
            self.assertEqual(launcher.status('old',home=self.home)['state'],'unknown')
            self.assertEqual(ui.open_login(self.home,'old')['state'],'unknown')
            self.assertEqual(ui.open_login(self.home,'fresh')['interaction_id'],new)
            self.assertEqual(launcher.status(interaction_id=ident,home=self.home)['interaction_id'],ident)
            self.assertEqual(spawn.call_count,1)
            browser.assert_not_called()
            save.assert_not_called()
            probe.assert_not_called()
        stored = launcher._registry(root)
        record = stored['records'][ident]
        audit = launcher._independent_logins(root,stored)[ident]
        # An old worker can read, validate, and save the original schema.
        self.assertEqual(set(record),set(old['records'][ident]))
        self.assertEqual(set(stored),{'records','requests'})
        launcher._save(root,stored)
        self.assertEqual(launcher._independent_logins(root,launcher._registry(root))[ident],audit)
        self.assertEqual(record,old['records'][ident])
        self.assertEqual(audit['store_observation'],'mtime_since_start')
        self.assertEqual(audit['provider_outcome'],'unknown')
        self.assertEqual(audit['successor'],new)
        self.assertEqual(stored['requests'][audit['request_hash']],new)
        self.assertEqual(launcher._result_path(root,ident).read_bytes(),old_ui)
        self.assertEqual((broker.read_bytes(),(self.home/'accounts.dpapi').read_bytes()),before)
        self.assertNotIn(SECRET,json.dumps(stored))


    def test_independent_reservation_crash_and_tampered_link_preserve_guard(self):
        launcher, root, ident, broker = self.orphan()
        original = launcher._registry(root)
        def request(key):
            return login_recovery.independent_login(launcher,self.home,key,ident)
        with patch.object(launcher.subprocess,'Popen',side_effect=OSError('fixture')) as spawn:
            with patch.object(launcher,'_save',side_effect=OSError('before registry save')):
                self.assertFalse(request('stable')['window_requested'])
            self.assertEqual(launcher._registry(root),original)
            self.assertEqual(launcher._independent_logins(root,original),{})
            self.assertFalse(request('unrelated')['window_requested'])
            self.assertEqual(launcher.status('old',home=self.home)['state'],'unknown')
            spawn.assert_not_called()
            audit = root/(ident+'.independent.json')
            reservation = launcher._read(audit)
            result = request('stable')
            self.assertEqual(result['interaction_id'],reservation['successor'])
            self.assertEqual(spawn.call_count,1)
            launcher._atomic(audit,{**reservation,'provider_outcome':'failed'})
            self.assertEqual(request('stable')['error_code'],'INTERACTION_STATE_INVALID')
            self.assertEqual(launcher.status('old',home=self.home)['state'],'unknown')
            self.assertEqual(spawn.call_count,1)

    def test_concurrent_independent_windows_have_one_successor(self):
        launcher, root, ident, broker = self.orphan()
        # Both requests see valid evidence before either can reserve.
        barrier = threading.Barrier(2)
        entered = threading.Event()
        def verify(*args):
            entered.set()
            barrier.wait(timeout=5)
            return self.home
        launcher.verify_controller.side_effect=verify
        results = {}
        def attempt(key):
            results[key]=login_recovery.independent_login(launcher,self.home,key,ident)
        with patch.object(launcher.subprocess,'Popen',side_effect=OSError('synthetic')) as start:
            threads = [threading.Thread(target=attempt,args=(key,)) for key in ('first','second')]
            threads[0].start()
            self.assertTrue(entered.wait(timeout=4))
            threads[1].start()
            for thread in threads:
                thread.join(timeout=9)
            self.assertEqual(len(results),2)
            self.assertEqual(start.call_count,1)
            self.assertEqual(sum(r['window_requested'] for r in results.values()),1)
            self.assertEqual(len(launcher._registry(root)['records']),2)

    def test_explicit_recovery_rejects_live_or_unresolved_controller_activity(self):
        launcher, root, ident, broker = self.orphan()
        old = launcher._registry(root)
        changes = ["UPDATE leases SET expires=9999999999",
                   "INSERT INTO operations VALUES(1,'other','running',NULL)",
                   "INSERT INTO browser_owners VALUES(1)",
                   "INSERT INTO leases SELECT * FROM leases",
                   "UPDATE operations SET state='unknown'",
                   "UPDATE sessions SET mode='isolated'",
                   "UPDATE leases SET payload='{}'",
                   "UPDATE operations SET payload='{}'",
                   "UPDATE sessions SET request='different'"]
        with patch.object(launcher.subprocess,'Popen') as spawn:
            baseline = broker.read_bytes()
            for change in changes:
                with self.subTest(change=change):
                    broker.write_bytes(baseline)  # Synthetic fixture only.
                    with closing(sqlite3.connect(broker)) as db, db:
                        db.execute(change)
                    result = login_recovery.independent_login(launcher,self.home,'new',ident)
                    self.assertEqual(result.get('error_code'),'LOGIN_RECOVERY_UNVERIFIED')
                    self.assertEqual(launcher._registry(root),old)
            spawn.assert_not_called()

    def test_independent_login_rechecks_worker_ui_and_receipt_at_reservation(self):
        launcher, root, ident, broker = self.orphan()
        original = launcher._registry(root)
        def check():
            result = login_recovery.independent_login(launcher,self.home,'new',ident)
            self.assertEqual(result['error_code'],'LOGIN_RECOVERY_UNVERIFIED')
            self.assertEqual(launcher._registry(root),original)
        with patch.object(launcher.subprocess,'Popen') as spawn:
            for state in ['alive','unknown']:
                for pid in [11,33]:
                    launcher._process.side_effect=lambda p,started:(state if p==pid else 'gone',started)
                    check()
            launcher._process.side_effect=None
            def recheck(change):
                def verify(*args):
                    change()
                    return self.home
                launcher.verify_controller.side_effect=verify
                check()
            recheck(self.saved)
            def renew():
                with closing(sqlite3.connect(broker)) as db, db:
                    db.execute('UPDATE leases SET expires=?',(time.time()+800,))
            recheck(renew)
            spawn.assert_not_called()

    def test_dead_window_reconciles_only_explicit_fresh_add_and_never_replays_oauth(self):
        launcher,root,ident=self.abandoned()
        vault=(self.home/'accounts.dpapi').read_bytes()
        old=launcher._registry(root)
        with patch.object(ui,'load_launcher',return_value=launcher), \
                patch.object(login_recovery,'_closed_window',return_value=True) as proof, \
                patch.object(ui,'github_browser_login') as oauth,patch.object(ui,'save_login') as save, \
                patch.object(launcher.subprocess,'Popen',side_effect=OSError('no test desktop')) as start:
            self.assertEqual(ui.open_login(self.home,'old',add_account=True)['state'],'unknown')
            proof.assert_not_called()
            self.assertEqual(launcher._registry(root),old)
            result=ui.open_login(self.home,'new',add_account=True)
            self.assertEqual(result['previous_interaction_id'],ident)
            self.assertEqual(result['previous_provider_outcome'],'unknown')
            self.assertEqual(result['error_code'],'WORKER_START_FAILED')
            self.assertNotEqual(result['interaction_id'],ident)
            self.assertEqual(ui.open_login(self.home,'new',add_account=True)['interaction_id'],result['interaction_id'])
            self.assertEqual(ui.open_login(self.home,'old',add_account=True)['interaction_id'],ident)
            self.assertEqual(start.call_count,1)
            oauth.assert_not_called()
            save.assert_not_called()
        audit=launcher._read(root/(ident+'.closed.json'))
        self.assertEqual(audit['original'],old['records'][ident])
        self.assertEqual(audit['receipt'],launcher._ui_result(root,ident))
        self.assertEqual((self.home/'accounts.dpapi').read_bytes(),vault)
        self.assertNotIn(SECRET,json.dumps(audit))

    def test_login_recovery_refuses_ambiguous_evidence_or_newer_save(self):
        launcher,root,ident=self.abandoned()
        original=launcher._registry(root)
        for process,closed in [('alive',True),('unknown',True),('gone',False)]:
            launcher._process.return_value=(process,0)
            with patch.object(login_recovery,'_closed_window',return_value=closed):
                self.assertIsNone(login_recovery.reconcile_closed_login(launcher,self.home,'new'))
            self.assertEqual(launcher._registry(root),original)
        with patch.object(login_recovery,'_closed_window',return_value=True):
            for error in ['COMMIT_OUTCOME_UNKNOWN','WINDOW_LAUNCH_OUTCOME_UNKNOWN']:
                changed=launcher._registry(root)
                changed['records'][ident]['error_code']=error
                launcher._save(root,changed)
                self.assertIsNone(login_recovery.reconcile_closed_login(launcher,self.home,'new'))
                self.assertEqual(launcher._registry(root),changed)
            launcher._save(root,original)
            self.store.save_accounts(self.store.accounts())
            self.assertIsNone(login_recovery.reconcile_closed_login(launcher,self.home,'new'))
            self.assertEqual(launcher._registry(root),original)
            self.assertFalse((root/(ident+'.closed.json')).exists())

    def test_recovery_does_not_release_a_window_changed_during_broker_read(self):
        launcher,root,ident=self.abandoned()
        def concurrent(*_):
            value=launcher._registry(root)
            value['records'][ident]['error_code']='COMMIT_OUTCOME_UNKNOWN'
            launcher._save(root,value)
            return True
        with patch.object(login_recovery,'_closed_window',side_effect=concurrent):
            self.assertIsNone(login_recovery.reconcile_closed_login(launcher,self.home,'fresh'))
        self.assertEqual(launcher.status('old',home=self.home)['error_code'],'COMMIT_OUTCOME_UNKNOWN')
        self.assertFalse((root/(ident+'.closed.json')).exists())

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
            window.buttons['继续添加账号'].click()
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

    def test_missing_shared_password_only_prompts_importer_for_fixed_issues(self):
        from publisher.legacy import USERNAME
        args={'owner':USERNAME,'repository':'codex-toolbox','number':7}
        # marketplace imports password by name, possibly before this fixture runs.
        with patch('publisher.marketplace.password',side_effect=ValueError('LEGACY_LOGIN_MISSING: fixture')) as password, \
                patch('publisher.marketplace.verify') as verify, \
                patch('publisher.importer_login.open_importer_login',return_value={'state':'window_opened'}) as importer, \
                patch.object(ui,'open_login') as token,patch('publisher.native_gogs.Gogs') as remote:
            with self.assertRaises(entry.AuthenticationPending) as pending:
                entry.dispatch(self.home,'read_issue',args)
            self.assertFalse(pending.exception.result['operation_replayed'])
            password.assert_called_once_with()
            verify.assert_not_called()
            importer.assert_called_once()
            token.assert_not_called()
            remote.assert_not_called()

    def test_gogs_password_window_displays_password_and_masks_token(self):
        def scenario(window):
            selection,provider,server,username,auth_mode,credential,status=window.variables
            provider.set('Gogs')
            window.combos[1].events['<<ComboboxSelected>>']()
            server.set('https://gogs.example.invalid')
            username.set('test-user')
            credential.set('synthetic password with spaces')
            self.assertEqual(auth_mode.get(),'密码')
            self.assertEqual(window.entry[1].settings['show'],'')
            auth_mode.set('令牌')
            window.combos[2].events['<<ComboboxSelected>>'](None)
            self.assertEqual(window.entry[1].settings['show'],'*')
            auth_mode.set('密码')
            window.combos[2].events['<<ComboboxSelected>>'](None)
            credential.set('synthetic password with spaces')
            self.assertEqual(window.entry[1].settings['show'],'')
            self.assertFalse(window.buttons['在浏览器授权 GitHub'].visible)
            window.buttons['验证并保存'].click()
            window.pump(lambda:'test-user 已验证并保存' in status.get())
            self.assertEqual(credential.get(),'')
            window.buttons['取消'].click()
        window=FakeWindow(scenario)
        saved={'id':'fixture','provider':'gogs','origin':'https://gogs.example.invalid','login':'test-user'}
        with patch.dict(sys.modules,{'tkinter':FAKE_TK}), \
                patch('publisher.gogs_login.password_login',return_value=saved) as login, \
                patch.object(ui,'github_browser_login') as browser:
            result=ui.gui(self.home,root_factory=lambda:window)
        self.assertEqual(result['state'],'completed')
        self.assertEqual(login.call_count,1)
        browser.assert_not_called()

    def test_gogs_password_token_creation_and_unknown_response_recovery(self):
        from publisher import gogs_login
        issued={}
        class Response:
            def __init__(self,value):self.value=value
            def __enter__(self):return self
            def __exit__(self,*unused):pass
            def read(self,*unused):return json.dumps(self.value).encode()
        class Opener:
            def open(self,request,timeout):
                if request.get_method()=='GET':
                    return Response([issued] if issued else [])
                self.posts+=1
                data=json.loads(request.data)
                issued.update(name=data['name'],sha1='synthetic-token')
                if self.posts==1:raise TimeoutError('synthetic unknown response')
                return Response(issued)
            posts=0
        opener=Opener()
        saved={'id':'fixture','provider':'gogs','origin':'https://gogs.example.invalid','login':'test-user'}
        with patch('publisher.gogs_login.urllib.request.build_opener',return_value=opener), \
                patch.object(ui,'save_login',return_value=saved) as save:
            with self.assertRaisesRegex(ValueError,'GOGS_TOKEN_OUTCOME_UNKNOWN'):
                gogs_login.password_login(self.home,'https://gogs.example.invalid','test-user','synthetic password')
            result=gogs_login.password_login(self.home,'https://gogs.example.invalid','test-user','synthetic password')
        self.assertEqual(result,saved)
        self.assertEqual(opener.posts,1)
        self.assertEqual(save.call_count,1)
        for path in self.home.rglob('*'):
            if path.is_file():
                self.assertNotIn(b'synthetic-token',path.read_bytes())
                self.assertNotIn(b'synthetic password',path.read_bytes())

    def test_gogs_password_rejection_does_not_create_an_account(self):
        from publisher import gogs_login
        import urllib.error
        class Opener:
            def open(self,request,timeout):
                raise urllib.error.HTTPError(request.full_url,401,'Unauthorized',{},None)
        with patch('publisher.gogs_login.urllib.request.build_opener',return_value=Opener()), \
                patch.object(ui,'save_login') as save:
            with self.assertRaisesRegex(ValueError,'AUTH_EXPIRED'):
                gogs_login.password_login(self.home,'https://gogs.example.invalid','test-user','wrong password')
        save.assert_not_called()
        self.assertFalse(self.store.accounts()['accounts'])

    def test_gogs_password_saves_token_encrypted_without_changing_other_default(self):
        from publisher import gogs_login
        previous=self.saved()
        case=self
        class Response:
            def __init__(self,value):self.value=value
            def __enter__(self):return self
            def __exit__(self,*unused):pass
            def read(self,*unused):return json.dumps(self.value).encode()
        class Opener:
            def open(self,request,timeout):
                case.assertEqual(request.full_url,'https://gogs.example.invalid/api/v1/users/test-user/tokens')
                case.assertEqual(request.get_method(),'POST')
                case.assertTrue(request.get_header('Authorization').startswith('Basic '))
                case.assertNotIn('synthetic password',request.full_url)
                name=json.loads(request.data)['name']
                return Response({'name':name,'sha1':'synthetic-token'})
        with patch('publisher.gogs_login.urllib.request.build_opener',return_value=Opener()), \
                patch.object(ui,'Client',return_value=SimpleNamespace(identity=lambda:'test-user')):
            result=gogs_login.password_login(self.home,'https://gogs.example.invalid','test-user','synthetic password')
        accounts=self.store.accounts()
        self.assertEqual(result['login'],'test-user')
        self.assertEqual(accounts['active'],previous['active'])
        self.assertEqual(accounts['accounts'][result['id']]['token'],'synthetic-token')
        for path in self.home.rglob('*'):
            if path.is_file():
                self.assertNotIn(b'synthetic-token',path.read_bytes())
                self.assertNotIn(b'synthetic password',path.read_bytes())

    def test_gogs_recovery_checks_password_before_reusing_issued_token(self):
        from publisher import gogs_login
        import urllib.error
        class Response:
            def __init__(self,value):self.value=value
            def __enter__(self):return self
            def __exit__(self,*unused):pass
            def read(self,*unused):return json.dumps(self.value).encode()
        class Opener:
            def open(self,request,timeout):
                if request.get_method()=='GET':
                    raise urllib.error.HTTPError(request.full_url,401,'Unauthorized',{},None)
                return Response({'name':json.loads(request.data)['name'],'sha1':'synthetic-token'})
        with patch('publisher.gogs_login.urllib.request.build_opener',return_value=Opener()), \
                patch.object(ui,'save_login',side_effect=ValueError('API_UNAVAILABLE')) as save:
            with self.assertRaisesRegex(ValueError,'API_UNAVAILABLE'):
                gogs_login.password_login(self.home,'https://gogs.example.invalid','test-user','correct')
            with self.assertRaisesRegex(ValueError,'AUTH_EXPIRED'):
                gogs_login.password_login(self.home,'https://gogs.example.invalid','test-user','wrong')
        self.assertEqual(save.call_count,1)

    def test_gogs_repeat_password_login_reuses_verified_existing_token(self):
        from publisher import gogs_login
        class Response:
            def __init__(self,value):self.value=value
            def __enter__(self):return self
            def __exit__(self,*unused):pass
            def read(self,*unused):return json.dumps(self.value).encode()
        class Opener:
            posts=0
            def open(self,request,timeout):
                if request.get_method()=='GET':return Response([])
                self.posts+=1
                return Response({'name':json.loads(request.data)['name'],'sha1':'synthetic-token'})
        opener=Opener()
        with patch('publisher.gogs_login.urllib.request.build_opener',return_value=opener), \
                patch.object(ui,'Client',return_value=SimpleNamespace(identity=lambda:'test-user')), \
                patch.object(gogs_login,'Client',return_value=SimpleNamespace(identity=lambda:'test-user')):
            first=gogs_login.password_login(self.home,'https://gogs.example.invalid','test-user','password')
            second=gogs_login.password_login(self.home,'https://gogs.example.invalid','test-user','password')
        self.assertEqual(first,second)
        self.assertEqual(opener.posts,1)

    def test_gogs_repeat_login_rejects_wrong_password_without_new_token(self):
        from publisher import gogs_login
        import urllib.error
        class Response:
            def __init__(self,value):self.value=value
            def __enter__(self):return self
            def __exit__(self,*unused):pass
            def read(self,*unused):return json.dumps(self.value).encode()
        class Opener:
            posts=0
            def open(self,request,timeout):
                if request.get_method()=='GET':
                    raise urllib.error.HTTPError(request.full_url,401,'Unauthorized',{},None)
                self.posts+=1
                return Response({'name':json.loads(request.data)['name'],'sha1':'synthetic-token'})
        opener=Opener()
        with patch('publisher.gogs_login.urllib.request.build_opener',return_value=opener), \
                patch.object(ui,'Client',return_value=SimpleNamespace(identity=lambda:'test-user')):
            gogs_login.password_login(self.home,'https://gogs.example.invalid','test-user','correct')
            with self.assertRaisesRegex(ValueError,'AUTH_EXPIRED'):
                gogs_login.password_login(self.home,'https://gogs.example.invalid','test-user','wrong')
        self.assertEqual(opener.posts,1)

    def test_gogs_repeat_login_reissues_only_after_token_expired(self):
        from publisher import gogs_login
        class Response:
            def __init__(self,value):self.value=value
            def __enter__(self):return self
            def __exit__(self,*unused):pass
            def read(self,*unused):return json.dumps(self.value).encode()
        class Opener:
            posts=0
            def open(self,request,timeout):
                if request.get_method()=='GET':return Response([])
                self.posts+=1
                return Response({'name':json.loads(request.data)['name'],'sha1':'synthetic-token-'+str(self.posts)})
        opener=Opener()
        with patch('publisher.gogs_login.urllib.request.build_opener',return_value=opener), \
                patch.object(ui,'Client',return_value=SimpleNamespace(identity=lambda:'test-user')), \
                patch.object(gogs_login,'Client',return_value=SimpleNamespace(identity=Mock(side_effect=ValueError('AUTH_EXPIRED: revoked')))):
            gogs_login.password_login(self.home,'https://gogs.example.invalid','test-user','password')
            gogs_login.password_login(self.home,'https://gogs.example.invalid','test-user','password')
        self.assertEqual(opener.posts,2)

    def test_irreversible_login_cannot_be_cancelled_during_request(self):
        attempt=ui.LoginAttempt()
        started=threading.Event()
        release=threading.Event()
        def operation(commit):
            started.set()
            release.wait(2)
            return {'id':'fixture','provider':'gogs','origin':'https://example.invalid','login':'test-user'}
        self.assertTrue(attempt.begin(operation,wait_on_cancel=True,irreversible=True))
        self.assertTrue(started.wait(2))
        self.assertFalse(attempt.cancel())
        release.set()

    def test_missing_issue_token_and_write_account_prompt_without_replay(self):
        from publisher.legacy import ORIGIN,USERNAME
        account={'id':'shared','provider':'gogs','origin':ORIGIN,'login':USERNAME,'credential_source':'plugin-importer-gogs'}
        self.store.save_accounts({'accounts':{'shared':account},'active':{ORIGIN:'shared'},'epoch':'fixture'})
        issue={'owner':'demo','repository':'unrelated','number':1}
        action={'owner':'demo','repository':'sample','kind':'issue_create','payload':{'title':'fixture','body':'fixture'},
                'request_id':'fixture-issue','requested_scope':'fixture'}
        with patch.object(ui,'open_login',return_value={'state':'window_opened'}) as login, \
                patch('publisher.importer_login.open_importer_login') as importer,patch('publisher.remote.Client.request') as api, \
                patch('publisher.legacy.password',return_value=SECRET):
            for name,args,code in [('read_issue',issue,'API_TOKEN_REQUIRED'),('prepare_forge_action',action,'ACCOUNT_UNAVAILABLE'),
                                   ('prepare_forge_action',{**action,'account_id':'shared'},'API_TOKEN_REQUIRED')]:
                with self.assertRaises(entry.AuthenticationPending) as pending:
                    entry.dispatch(self.home,name,args)
                self.assertEqual(pending.exception.result['error'],code)
                self.assertFalse(pending.exception.result['operation_replayed'])
                self.assertNotIn(SECRET,json.dumps(pending.exception.result))
            login.assert_called_with(self.home,require_input=True)
            self.assertEqual(login.call_count,3)
            importer.assert_not_called()
            api.assert_not_called()
            self.assertFalse((self.home/'actions').exists())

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
            selection,provider,server,username,auth_mode,token,status=window.variables
            self.assertEqual(window.entry[1].settings['show'],'*')
            token.set(SECRET)
            window.buttons['验证并保存'].click()
            self.assertEqual(window.entry[1].settings['state'],'disabled')
            window.entry[1].events['<Return>'](None)
            window.pump(lambda:'暂时无法验证' in status.get())
            self.assertEqual(token.get(),SECRET)
            self.assertIn('HTTPS 地址',status.get())
            self.assertIn('验证并保存',window.labels[-1].settings['text'])
            self.assertIn('回车',window.labels[-1].settings['text'])
            self.assertEqual(window.labels[-2].settings['foreground'],'#a32222')
            window.buttons['验证并保存'].click()
            window.pump(lambda:'new-github 已验证并保存' in status.get())
            self.assertFalse(window.destroyed)
            self.assertEqual(token.get(),'')
            self.assertIn('new-github',selection.get())
            self.assertEqual(provider.get(),'GitHub')
            self.assertIn('已加密',window.labels[-1].settings['text'])
            self.assertEqual(window.labels[-2].settings['foreground'],'#166534')
            self.assertNotIn('error_code',reports[-1])
            self.assertFalse(window.entry[1].visible)
            self.assertFalse(window.buttons['验证并保存'].visible)
            self.assertTrue(window.buttons['继续添加账号'].visible)
            window.buttons['继续添加账号'].click()
            self.assertEqual(selection.get(),'添加账号')
            self.assertTrue(window.entry[1].visible)
            self.assertEqual(window.buttons['取消'].settings['text'],'关闭')
            self.assertEqual(window.labels[-2].settings['foreground'],'')
            provider.set('Gitea')
            window.combos[1].events['<<ComboboxSelected>>']()
            self.assertFalse(window.buttons['在浏览器授权 GitHub'].visible)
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
            self.assertIn('browser-owner',window.variables[0].get())
            self.assertEqual(window.buttons['取消'].settings['text'],'完成')
            self.assertFalse(button.visible)
            self.assertFalse(window.entry[1].visible)
            self.assertEqual(button.settings['state'],'disabled')
            saved=status.get()
            # Even queued events from now-hidden actions cannot start another login.
            button.click()
            window.buttons['验证并保存'].click()
            window.entry[1].events['<Return>'](None)
            self.assertEqual(status.get(),saved)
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

    def test_missing_cli_and_empty_token_do_not_offer_broken_actions(self):
        def scenario(window):
            selection,provider,server,username,auth_mode,token,status = window.variables
            cli=window.buttons['复用 GitHub CLI 登录']
            save=window.buttons['验证并保存']
            self.assertFalse(cli.visible)
            self.assertTrue(window.buttons['在浏览器授权 GitHub'].visible)
            self.assertIn('填写访问令牌',window.labels[-1].settings['text'])
            self.assertEqual(cli.settings['state'],'disabled')
            self.assertEqual(save.settings['state'],'disabled')
            cli.click()
            self.assertIn('未检测到 GitHub CLI',status.get())
            token.set(SECRET+' ')
            self.assertEqual(save.settings['state'],'disabled')
            self.assertIn('空格',window.labels[-1].settings['text'])
            window.entry[1].events['<Return>'](None)
            token.set(SECRET)
            self.assertEqual(save.settings['state'],'normal')
            server.set('invalid')
            self.assertEqual(token.get(),'')
            self.assertEqual(save.settings['state'],'disabled')
            self.assertEqual(window.buttons['在浏览器授权 GitHub'].settings['state'],'disabled')
            server.set('https://enterprise.example.invalid')
            self.assertNotIn('浏览器授权',status.get())
            window.buttons['取消'].click()
        window=FakeWindow(scenario)
        with patch.dict(sys.modules,{'tkinter':FAKE_TK}),patch.object(ui.shutil,'which',return_value=None), \
                patch.object(ui,'reuse_github_cli_login') as cli,patch.object(ui,'Client') as client:
            result=ui.gui(self.home,root_factory=lambda:window)
        self.assertEqual(result['state'],'cancelled')
        cli.assert_not_called()
        client.assert_not_called()

    def test_failed_second_login_is_distinct_from_first_success_and_can_retry(self):
        reports=[]
        def scenario(window):
            selection,provider,server,username,auth_mode,token,status=window.variables
            cli=window.buttons['复用 GitHub CLI 登录']
            token.set(SECRET)
            window.buttons['验证并保存'].click()
            window.pump(lambda:'first-owner 已验证并保存' in status.get())
            self.assertFalse(cli.visible)
            cli.click()
            self.assertIn('已验证并保存',status.get())
            window.buttons['继续添加账号'].click()
            self.assertEqual(selection.get(),'添加账号')
            self.assertEqual(token.get(),'')
            cli.click()
            window.pump(lambda:'无法复用 GitHub CLI 登录' in status.get())
            self.assertEqual(window.buttons['取消'].settings['text'],'关闭')
            self.assertNotIn('暂时无法验证',status.get())
            self.assertNotIn(SECRET,status.get())
            self.assertEqual(reports[-1]['error_code'],'AUTHENTICATION_CHECK_UNAVAILABLE')
            token.set(SECRET+'-other')
            window.buttons['验证并保存'].click()
            window.pump(lambda:'平台拒绝访问' in status.get())
            self.assertNotIn('CLI',status.get())
            self.assertEqual(token.get(),SECRET+'-other')
            window.buttons['取消'].click()
        window=FakeWindow(scenario)
        with patch.dict(sys.modules,{'tkinter':FAKE_TK}),patch.object(ui.shutil,'which',return_value='gh.exe'), \
                patch.object(ui,'reuse_github_cli_login',side_effect=ValueError('GH_LOGIN_UNAVAILABLE: '+SECRET)) as cli, \
                patch.object(ui,'Client') as client:
            client.return_value.identity.side_effect=['first-owner',ValueError('PERMISSION_DENIED: '+SECRET)]
            result=ui.gui(self.home,root_factory=lambda:window,on_state=reports.append)
        cli.assert_called_once()
        self.assertEqual(result,{'state':'completed','configured':True})
        self.assertEqual([a['login'] for a in self.store.list_accounts()['accounts']],['first-owner'])
        self.assertNotIn(SECRET,repr(reports))

    def test_absolute_launcher_is_not_a_different_plugins_module(self):
        marker=SimpleNamespace(_plugin=lambda:'another-plugin')
        with patch.dict(sys.modules,{'interaction_launcher':marker}):
            self.assertEqual(ui.load_launcher()._plugin(),'git-publisher')


if __name__=='__main__':
    unittest.main()
