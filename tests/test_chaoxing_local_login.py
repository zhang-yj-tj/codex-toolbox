"""Credential-only regressions. Synthetic examples, temporary vault, no live service."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

from test_chaoxing import browser_module, client, ROOT
vault=browser_module._credentials


class LocalLoginTests(unittest.TestCase):
    def test_no_tool_parameters(self):
        for role in ('teacher','student'):
            definitions={v['name']:v for v in client.tools(role)}
            for name in ('login','open_login_window'):
                self.assertEqual(definitions[name]['inputSchema']['properties'],{})
                self.assertFalse(definitions[name]['inputSchema']['additionalProperties'])
                with patch.object(client,'call') as call:
                    with self.assertRaises(ValueError):
                        client.dispatch(Path('.'),role,name,{'untrusted':'synthetic'})
                    call.assert_not_called()
        with patch.object(vault.os,'name','posix'):
            with self.assertRaisesRegex(ValueError,'WINDOWS_ONLY'):
                vault.dpapi(b'synthetic', 'a'*32)

    @unittest.skipUnless(os.name=='nt','DPAPI requires Windows')
    def test_fake_secret_binding_tamper_lock_and_delete(self):
        with tempfile.TemporaryDirectory() as directory:
            store=vault.Vault(directory)
            gen='b'*32
            clear=('synthetic_mail_only','synthetic_pass_only')
            crypt=vault.seal(gen,*clear)
            for raw in clear:self.assertNotIn(raw.encode('utf8'),crypt)
            with self.assertRaises(ValueError):vault.open_seal('c'*32,crypt)
            with self.assertRaises(ValueError):vault.open_seal(gen,crypt[:-2]+bytes([crypt[-2]^1])+crypt[-1:])
            store.replace(gen,crypt)
            self.assertEqual(store.path.read_bytes(),crypt)
            self.assertIsNone(store.claim('a'*32))
            self.assertEqual(store.claim(gen),clear)
            self.assertIsNone(store.claim(gen))
            store.confirmed(gen)
            self.assertEqual(store.claim(gen),clear)
            with patch.object(vault.os,'replace',side_effect=OSError):
                with self.assertRaises(OSError):store.replace(gen,crypt)
            self.assertEqual(len(list(Path(directory).iterdir())),2)
            store.forget()
            self.assertEqual(list(Path(directory).iterdir()),[])
            self.assertIsNone(store.claim(gen))

    def test_whitelist_envelope_and_silence_failure(self):
        pair=('synthetic_login','dummy-Sensitive01')
        with tempfile.TemporaryDirectory() as tmp:
            b=browser_module.Browser(tmp)
            request={'role':'student','operation':'ensure_authentication_page',
                     'args':{'window_retry':False},'browser_mode':'visible','endpoint':'http://127.0.0.1:12345'}
            reply={'ok':True,'result':{'login_state':'login_required','authentication_page_ready':True,
                'local_assistance':'OFFICIAL_ACTION','provider_message':pair[1]}}
            with patch.object(b,'node',return_value='node'),patch.object(b,'package',return_value='package'),patch.object(subprocess,'run',return_value=Mock(returncode=0,stdout=json.dumps(reply).encode())) as call,patch.dict(os.environ,{'DEBUG':'*','NODE_OPTIONS':'fake','PLAYWRIGHT_TRACE':'1'}),patch.object(subprocess,'CREATE_NO_WINDOW',0,create=True):
                result=b._local_login_bridge(request,pair)
                self.assertEqual(result['local_assistance'],'OFFICIAL_ACTION')
                self.assertNotIn(pair[1],repr(result))
                self.assertNotIn(pair[1],repr(call.call_args.args))
                self.assertTrue(all(k not in call.call_args.kwargs['env'] for k in ('DEBUG','NODE_OPTIONS','PLAYWRIGHT_TRACE')))
                self.assertNotIn('local_login',request)
                self.assertEqual(call.call_args.kwargs['stderr'],subprocess.DEVNULL)
                call.side_effect=ValueError(pair[1])
                with self.assertRaisesRegex(ValueError,'LOCAL_LOGIN_UNCONFIRMED') as cm:
                    b._local_login_bridge(request,pair)
                self.assertNotIn(pair[1],str(cm.exception))
                for operation in ['browse','inspect','login','browse_native_grade']:
                    with self.assertRaisesRegex(ValueError,'SCOPE_REFUSED'):
                        b._local_login_bridge({**request,'operation':operation},pair)
                with self.assertRaisesRegex(ValueError,'SCOPE_REFUSED'):
                    b._local_login_bridge({**request,'args':{'window_retry':True}},pair)

    def test_existing_identity_never_uses_secret(self):
        with tempfile.TemporaryDirectory() as d:
            b=browser_module.Browser(d)
            ep=browser_module.BrowserEndpoint('http://127.0.0.1:13262','background')
            with patch.object(b,'_endpoint',return_value=ep),patch.object(b,'_authentication_status',return_value={'login_state':'session_present','authenticated_page_ready':True}),patch.object(b,'maintain_background'),patch.object(vault.Vault,'claim') as claim,patch.object(b,'_local_login_bridge') as assist:
                self.assertEqual(b.login('teacher')['login_state'],'session_present')
                claim.assert_not_called();assist.assert_not_called()

    def test_specific_intent_generation_visible_only_and_no_replay(self):
        with tempfile.TemporaryDirectory() as d:
            b=browser_module.Browser(d)
            ep=browser_module.BrowserEndpoint('http://127.0.0.1:13262','visible')
            g=b.accounts.ready()
            def act():
                return b._prepare_authentication(g,'student')
            with patch.object(b,'_endpoint',return_value=ep),patch.object(b,'_browser_pid',return_value=7),patch.object(vault.Vault,'claim',return_value=('fixture','synthetic')) as claim,patch.object(b,'_bridge',return_value={'manual':True}),patch.object(b,'_local_login_bridge',return_value={'safe':True}) as local:
                self.assertTrue(act()['manual'])
                claim.assert_not_called()
                tok=browser_module._login_intent.set(g)
                try:
                    self.assertTrue(act()['safe'])
                    self.assertEqual(claim.call_count,1)
                    local.side_effect=ValueError('LOCAL_LOGIN_UNCONFIRMED')
                    with self.assertRaisesRegex(ValueError,'UNCONFIRMED'):act()
                    self.assertTrue(act()['manual'])
                    self.assertEqual(claim.call_count,2)
                    self.assertEqual(local.call_count,2)
                finally:browser_module._login_intent.reset(tok)

    def test_untrusted_window_packets_or_stale_generation_cannot_change_the_vault(self):
        import io
        import threading
        from types import SimpleNamespace
        for scenario in ('stale','gibberish','login_error','remove','malformed'):
            child=Mock()
            child.poll.return_value=None
            child.stdin=Mock()
            child.stdout=io.BytesIO(b'READY\n'+{'remove':b'FORGET:\n','gibberish':b'FAKE:\n','malformed':b'LOGIN:!\n'}.get(scenario,b'LOGIN:ZW5jcnlwdGVk\n'))
            done=threading.Event();child.wait.side_effect=lambda:done.set()
            gen='a'*32
            owner=SimpleNamespace(lock=threading.RLock(),browser=Mock())
            owner.browser._login_editor=None
            owner.browser.data=Path.cwd()
            owner.browser.accounts.ready.side_effect=[gen,'b'*32 if scenario=='stale' else gen]
            owner.browser.login.side_effect=ValueError('SyntheticFixtureMarker')
            with patch.object(vault.subprocess,'Popen',return_value=child) as popen,patch.object(vault.Vault,'replace') as replace,patch.object(vault.Vault,'forget') as forget,patch.object(vault.os,'name','nt'),patch.object(vault.subprocess,'CREATE_NO_WINDOW',0,create=True):
                result=vault.launch(owner,'teacher')
                self.assertTrue(done.wait(2))
                self.assertEqual(result['window'],'opened')
                self.assertNotIn('SyntheticFixtureMarker',repr(result)+repr(child.stdin.write.call_args_list))
                self.assertNotIn('encrypted',repr(popen.call_args))
                self.assertEqual(replace.call_count,int(scenario=='login_error'))
                self.assertEqual(forget.call_count,int(scenario=='remove'))
                self.assertEqual(owner.browser.login.call_count,int(scenario=='login_error'))

    def test_release_occurs_only_for_a_verified_pre_submit_refusal(self):
        with tempfile.TemporaryDirectory() as d:
            b=browser_module.Browser(d)
            ep=browser_module.BrowserEndpoint('http://127.0.0.1:13262','visible')
            g=b.accounts.ready()
            for status in ('CHALLENGE','CONSENT_REQUIRED','FOCUS_REQUIRED','INELIGIBLE','EXISTING_LOGIN_PAGE','IDENTITY_UNCONFIRMED','OFFICIAL_ACTION','MANUAL',None):
                returned={'login_state':'login_required','authentication_page_ready':status!='IDENTITY_UNCONFIRMED','local_assistance':status}
                with patch.object(b,'_endpoint',return_value=ep),patch.object(b,'_browser_pid',return_value=7),patch.object(vault.Vault,'claim',return_value=('fixture','synthetic')),patch.object(vault.Vault,'confirmed') as release,patch.object(b,'_local_login_bridge',return_value=returned):
                    token=browser_module._login_intent.set(g)
                    try:b._prepare_authentication(g,'teacher')
                    finally:browser_module._login_intent.reset(token)
                    self.assertEqual(release.call_count,int(status in ('CHALLENGE','CONSENT_REQUIRED','INELIGIBLE','FOCUS_REQUIRED','IDENTITY_UNCONFIRMED','EXISTING_LOGIN_PAGE')))

    @unittest.skipUnless(os.name=='nt','Requires an interactive Windows desktop')
    def test_show_window_without_activation_on_own_offscreen_dummy_only(self):
        import ctypes, tkinter as tk
        from tkinter import ttk
        from ctypes import wintypes
        from test_chaoxing import load
        gui=load('cx_login_offscreen_only',ROOT/'services/chaoxing-browser/login_window.py')
        root=tk.Tk()
        try:
            root.withdraw()
            root.geometry('260x98+28200+28200')
            root.title('Isolated synthetic window check')
            items=[ttk.Entry(root),ttk.Entry(root,show='*')]
            for row,field in enumerate(items):field.grid(row=row)
            root.update_idletasks()
            api=ctypes.WinDLL('user32')
            api.GetForegroundWindow.restype=wintypes.HWND
            api.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT]
            api.GetAncestor.restype=wintypes.HWND
            api.GetWindowLongW.argtypes=[wintypes.HWND,ctypes.c_int]
            prior=api.GetForegroundWindow()
            self.assertTrue(gui.show_inactive(root,items))
            root.update()
            self.assertEqual(prior,api.GetForegroundWindow())
            self.assertEqual(root.state(),'normal')
            self.assertTrue(all(e.winfo_viewable() and e.instate(['!disabled']) for e in items))
            style=api.GetWindowLongW(api.GetAncestor(root.winfo_id(),2),-20)
            self.assertTrue(style&0x40000)
            self.assertFalse(style&(0x80|0x08000000))
        finally:
            root.destroy()

    def test_receipt_thread_does_not_block_ui_and_ignores_late_results(self):
        import threading,time
        from test_chaoxing import load
        ui=load('local_auth_queued',ROOT/'services/chaoxing-browser/login_window.py')
        for mode in ('arrived','timeout','close','lost'):
            send=threading.Event();started=threading.Event();called=[];queued=[];done=threading.Event()
            def reader():
                started.set()
                send.wait(2)
                done.set()
                if mode=='lost':raise OSError('synthetic only')
                return b'OFFICIAL'
            root=Mock();root.after.side_effect=lambda ms,fn:queued.append(fn)
            active=[True]
            ui.wait_for_reply(root,reader,lambda:active[0],called.append,timeout=0 if mode=='timeout' else 8)
            self.assertTrue(started.wait(1));self.assertFalse(done.is_set())
            self.assertEqual(len(queued),1)
            if mode=='close':active[0]=False
            queued.pop(0)()
            self.assertEqual(called,[b''] if mode=='timeout' else [])
            send.set();self.assertTrue(done.wait(1))
            for _ in range(90):
                if not queued:break
                time.sleep(.002);queued.pop(0)()
            self.assertEqual(called,[] if mode=='close' else [b'OFFICIAL' if mode=='arrived' else b''])
            self.assertEqual(len(queued),0)

    def test_reject_stale_session_success_and_accept_only_verified_business_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            obj=browser_module.Browser(tmp)
            req={'operation':'ensure_authentication_page','browser_mode':'visible','args':{'window_retry':False}}
            with patch.object(obj,'node',return_value='node'),patch.object(obj,'package',return_value='fixture'),patch.object(subprocess,'run') as call,patch.object(subprocess,'CREATE_NO_WINDOW',0,create=True):
                for anchor in (None,False,True):
                    mock={'login_state':'session_present','authentication_page_ready':False,'authenticated_page_ready':anchor}
                    call.return_value=Mock(returncode=0,stdout=json.dumps({'ok':True,'result':mock}).encode())
                    if anchor:self.assertTrue(obj._local_login_bridge(req,('fixture','synthetic'))['authenticated_page_ready'])
                    else:
                        with self.assertRaisesRegex(ValueError,'LOCAL_LOGIN_UNCONFIRMED'):obj._local_login_bridge(req,('fixture','synthetic'))

    def test_official_form_assistance_in_offline_chromium(self):
        with tempfile.TemporaryDirectory() as d:
            b=browser_module.Browser(d)
            process=subprocess.run([b.node(),str(ROOT/'tests/fixtures/chaoxing-local-login.cjs'),str(b.package()),b.browser_path()],capture_output=True,timeout=80,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.assertEqual(process.returncode,0,'Offline synthetic browser guard refused the fixture')
            self.assertEqual(json.loads(process.stdout),{'cases':26,'provider_clicks':5,'secrets_returned':False})
