"""Local synthetic HTTP/Chromium fixtures; never access real profiles or accounts."""
from pathlib import Path
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import base64
import errno
import hashlib
import hmac
import importlib.util
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/isolated-browser'
sys.path.insert(0, str(PLUGIN))
from browserkit.runtime import Driver, browser_path, package, ffmpeg_path
from browserkit.mpd import plan as mpd_plan
from browserkit.auth import Sources, SYNC_TIMEOUT, validate_cookies
from browserkit.state import seal, redact
from browserkit.owned import process_alive
from browserkit.addons import Artifacts, Cards, script_info, search, crx, unzip
from unittest.mock import Mock, patch
import io
import zipfile
import struct


FIXTURE_PORTS = range(49152, 65536)
FIXTURE_PORT_ATTEMPTS = 64


def fixture_http_server(handler):
    """Bind the actual fixture on a Chromium-safe loopback port, without a probe/rebind race."""
    last_collision = None
    for port in random.sample(FIXTURE_PORTS, FIXTURE_PORT_ATTEMPTS):
        server = ThreadingHTTPServer(('127.0.0.1', port), handler, bind_and_activate=False)
        server.allow_reuse_address = False
        binding = True
        try:
            server.server_bind()
            binding = False
            server.server_activate()
            return server
        except BaseException as error:
            server.server_close()
            # Windows can reserve ranges of dynamic ports. WSAEACCES on bind
            # is local to this candidate. Never retry a general access denial.
            blocked_port = binding and getattr(error, 'winerror', None) == 10013
            if not isinstance(error, OSError) or (not blocked_port and error.errno != errno.EADDRINUSE and getattr(error, 'winerror', None) != 10048):
                raise
            last_collision = error
    raise last_collision


def answer_source_refresh(future, load_source, sync_source, initial_revision):
    """Wait for the synthetic source to receive and answer its refresh request."""
    deadline = time.monotonic() + SYNC_TIMEOUT
    while True:
        if future.done():
            session = future.result()
            revision = (session.get('cookie_import') or {}).get('snapshot_revision')
            if type(revision) is not int or revision <= initial_revision:
                raise AssertionError('Second source completed without a fresh snapshot revision')
            raise AssertionError('Second source completed before the fixture answered its refresh request')
        source = load_source()
        if future.done():
            continue
        if source['pending']:
            receipt = sync_source()
            if receipt['pending'] or receipt['revision'] <= max(initial_revision, source['revision']):
                raise AssertionError('Second source did not accept a fresh snapshot revision')
            return receipt['revision']
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            if future.done():
                continue
            raise AssertionError('Second source did not request a fresh snapshot')
        time.sleep(min(.05, remaining))


class IsolatedProtocolTests(unittest.TestCase):
    def test_fixture_http_server_binds_an_actual_browser_safe_high_port(self):
        first = fixture_http_server(BaseHTTPRequestHandler)
        self.addCleanup(first.server_close)
        candidates = [first.server_port] + random.sample([port for port in FIXTURE_PORTS if port != first.server_port], FIXTURE_PORT_ATTEMPTS - 1)
        with patch(__name__ + '.random.sample', return_value=candidates):
            second = fixture_http_server(BaseHTTPRequestHandler)
        self.addCleanup(second.server_close)
        for server in (first, second):
            self.assertEqual(server.server_address[0], '127.0.0.1')
            self.assertIn(server.server_port, FIXTURE_PORTS)
            self.assertFalse(server.allow_reuse_address)
        self.assertNotEqual(first.server_port, second.server_port)

    def test_fixture_http_server_retries_only_collisions_and_closes_each_failed_socket(self):
        address_in_use = OSError(errno.EADDRINUSE, 'synthetic collision')
        winsock_collision = OSError('synthetic Winsock collision')
        winsock_collision.winerror = 10048
        servers = [Mock(), Mock(), Mock()]
        servers[0].server_bind.side_effect = address_in_use
        servers[1].server_activate.side_effect = winsock_collision
        ports = [49152, 49153, 49154]
        with patch(__name__ + '.random.sample', return_value=ports), patch(__name__ + '.ThreadingHTTPServer', side_effect=servers) as create:
            result = fixture_http_server(BaseHTTPRequestHandler)
        self.assertIs(result, servers[2])
        self.assertEqual([call.args[0] for call in create.call_args_list], [('127.0.0.1', port) for port in ports])
        self.assertTrue(all(call.kwargs == {'bind_and_activate': False} for call in create.call_args_list))
        servers[0].server_close.assert_called_once_with()
        servers[0].server_activate.assert_not_called()
        servers[1].server_close.assert_called_once_with()
        servers[2].server_close.assert_not_called()
        self.assertTrue(all(not server.allow_reuse_address for server in servers))

    def test_windows_excluded_port_is_retried_only_at_bind(self):
        excluded = PermissionError(errno.EACCES, 'synthetic Windows excluded port')
        excluded.winerror = 10013
        first, second = Mock(), Mock()
        first.server_bind.side_effect = excluded
        with patch(__name__ + '.ThreadingHTTPServer', side_effect=[first, second]):
            self.assertIs(fixture_http_server(BaseHTTPRequestHandler), second)
        first.server_close.assert_called_once_with()
        first.server_activate.assert_not_called()
        second.server_activate.side_effect = excluded
        with patch(__name__ + '.ThreadingHTTPServer', return_value=second) as create:
            with self.assertRaises(PermissionError):
                fixture_http_server(BaseHTTPRequestHandler)
        create.assert_called_once()
        second.server_close.assert_called_once_with()

    def test_fixture_http_server_exhausts_unique_candidates_and_propagates_original_errors(self):
        ports = list(FIXTURE_PORTS)[:FIXTURE_PORT_ATTEMPTS]
        errors = [OSError(errno.EADDRINUSE, f'synthetic collision {port}') for port in ports]
        servers = [Mock() for _ in ports]
        for server, error in zip(servers, errors):
            server.server_bind.side_effect = error
        with patch(__name__ + '.random.sample', return_value=ports) as sampled, patch(__name__ + '.ThreadingHTTPServer', side_effect=servers) as create:
            with self.assertRaises(OSError) as exhausted:
                fixture_http_server(BaseHTTPRequestHandler)
        self.assertIs(exhausted.exception, errors[-1])
        sampled.assert_called_once_with(FIXTURE_PORTS, FIXTURE_PORT_ATTEMPTS)
        self.assertEqual(create.call_count, FIXTURE_PORT_ATTEMPTS)
        for server in servers:
            server.server_close.assert_called_once_with()
        for phase, error in [('bind', PermissionError(errno.EACCES, 'synthetic access denial')), ('activate', RuntimeError('synthetic setup failure'))]:
            with self.subTest(phase=phase):
                server = Mock()
                getattr(server, f'server_{phase}').side_effect = error
                with patch(__name__ + '.ThreadingHTTPServer', return_value=server) as create:
                    with self.assertRaises(type(error)) as failure:
                        fixture_http_server(BaseHTTPRequestHandler)
                self.assertIs(failure.exception, error)
                create.assert_called_once()
                server.server_close.assert_called_once_with()

    def test_source_refresh_fixture_waits_for_delayed_request(self):
        elapsed = 0.0
        sync_times = []
        future = Future()

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        def load_source():
            return {'pending': elapsed >= 9, 'revision': 1}

        def sync_source():
            sync_times.append(elapsed)
            return {'pending': False, 'revision': 2}

        with patch(__name__ + '.time') as clock:
            clock.monotonic.side_effect = lambda: elapsed
            clock.sleep.side_effect = advance
            revision = answer_source_refresh(future, load_source, sync_source, 1)

        self.assertEqual(revision, 2)
        self.assertEqual(len(sync_times), 1)
        self.assertGreaterEqual(sync_times[0], 9)
        self.assertLess(sync_times[0], SYNC_TIMEOUT)

    def test_source_refresh_fixture_preserves_early_failure(self):
        for fail_during_read in (False, True):
            with self.subTest(fail_during_read=fail_during_read):
                future = Future()
                failure = RuntimeError('synthetic driver failure')
                unexpected = lambda: self.fail('Completed future must not trigger a snapshot read or sync')

                def load_source():
                    future.set_exception(failure)
                    return {'pending': True, 'revision': 1}

                if not fail_during_read:
                    future.set_exception(failure)
                    load_source = unexpected
                with self.assertRaises(RuntimeError) as raised:
                    answer_source_refresh(future, load_source, unexpected, 1)
                self.assertIs(raised.exception, failure)

    def test_source_refresh_fixture_rejects_early_completion(self):
        unexpected = lambda: self.fail('Completed future must not trigger a snapshot read or sync')
        for revision, message in ((1, 'without a fresh snapshot revision'),
                                  (2, 'before the fixture answered')):
            with self.subTest(revision=revision):
                future = Future()
                future.set_result({'cookie_import': {'snapshot_revision': revision}})
                with self.assertRaisesRegex(AssertionError, message):
                    answer_source_refresh(future, unexpected, unexpected, 1)

    def test_source_refresh_fixture_rejects_unaccepted_or_stale_sync(self):
        for receipt in ({'pending': True, 'revision': 3},
                        {'pending': False, 'revision': 2}):
            with self.subTest(receipt=receipt):
                future = Future()
                load_source = lambda: {'pending': True, 'revision': 2}
                with self.assertRaisesRegex(AssertionError, 'did not accept a fresh snapshot revision'):
                    answer_source_refresh(future, load_source, lambda: receipt, 1)

    def test_source_refresh_fixture_fails_when_request_never_arrives(self):
        future = Future()
        load_source = lambda: {'pending': False, 'revision': 1}
        unexpected = lambda: self.fail('Snapshot sync requires a pending request')
        with patch(__name__ + '.time') as clock:
            clock.monotonic.side_effect = (0, SYNC_TIMEOUT)
            with self.assertRaisesRegex(AssertionError, 'did not request a fresh snapshot'):
                answer_source_refresh(future, load_source, unexpected, 1)
            clock.sleep.assert_not_called()

    def test_extension_only_reads_its_selected_store_and_posts_loopback(self):
        if not shutil.which('node'):
            self.skipTest('Node required for extension API fixture')
        script = r'''
const fs=require('fs'),vm=require('vm'),nodeCrypto=require('crypto');let listener,filter,posted,readCount=0;
const pairing={endpoint:'http://127.0.0.1:12345',source_id:'a'.repeat(32),secret:'fixture-pair-secret-'.repeat(3),store_id:'chosen-store'};
const event=()=>({addListener:f=>{}});
const api={storage:{local:{get:async()=>({pairing}),set:async()=>{}}},cookies:{getAll:async f=>{filter=f;readCount++;return [{name:'s',value:'fixture-cookie',domain:'localhost',path:'/',storeId:'chosen-store'}]},getAllCookieStores:async()=>[{id:'chosen-store'}],onChanged:event()},alarms:{onAlarm:event(),get:async()=>null,create:()=>{}},action:{onClicked:event()},runtime:{id:'a'.repeat(32),getURL:()=> 'chrome-extension://'+'a'.repeat(32)+'/',onStartup:event(),onInstalled:event(),onMessage:{addListener:f=>listener=f},openOptionsPage:()=>{}}};
const scope={browser:api,URL,setTimeout,clearTimeout,AbortSignal,crypto:nodeCrypto.webcrypto,TextEncoder,btoa,fetch:async(url,options)=>{posted={url,options};
if(options.body.includes('fixture-cookie')||JSON.stringify(options.headers).includes(pairing.secret))throw Error('plaintext pairing/auth material in transport');
const e=JSON.parse(options.body),d=nodeCrypto.createDecipheriv('aes-256-gcm',nodeCrypto.createHash('sha256').update(pairing.secret).digest(),Buffer.from(e.iv,'base64'));d.setAAD(Buffer.from(pairing.source_id+'|'+options.headers['X-Extension-Origin']));d.setAuthTag(Buffer.from(e.tag,'base64'));const payload=JSON.parse(Buffer.concat([d.update(Buffer.from(e.ciphertext,'base64')),d.final()]));
const proof=nodeCrypto.createHmac('sha256',pairing.secret).update(payload.request_nonce+'|'+payload.issued_at).digest('hex');
if(payload.store_id!=='chosen-store')throw Error('store missing from snapshot');
return {ok:true,json:async()=>({cookie_count:1,received_cookie_count:1,revision:1,proof})}}};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),scope);
(async()=>{const result=await new Promise(resolve=>listener({type:'sync'},{id:api.runtime.id},resolve));
if(!result.synced||filter.storeId!=='chosen-store'||JSON.stringify(filter.partitionKey)!=='{}'||!posted.url.startsWith('http://127.0.0.1:12345/source/'))throw Error('extension scope failed');
pairing.endpoint='https://untrusted.invalid';await new Promise(resolve=>listener({type:'sync'},{id:api.runtime.id},resolve));
if(readCount!==1)throw Error('cookies were read for a non-loopback pairing');console.log('ok');})();
'''
        result = subprocess.run(['node', '-e', script, str(PLUGIN / 'extension/background.js')], capture_output=True, text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('ok', result.stdout)

    def test_mcp_discovery_health_no_cookie_access_or_home_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'uncreated'
            messages = [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-11-25'}}, {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'}, {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'health', 'arguments': {}}}]
            result = subprocess.run([sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(home), '--stdio'], input='\n'.join(json.dumps(m) for m in messages) + '\n', capture_output=True, text=True, timeout=10, encoding='utf-8')
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = {r['id']: r['result'] for r in map(json.loads, result.stdout.splitlines())}
            self.assertEqual(len(rows[2]['tools']), 35)
            self.assertIn('cookie_scope', {tool['name'] for tool in rows[2]['tools']})
            expected = json.loads((PLUGIN / 'plugin.json').read_text(encoding='utf-8'))['version']
            self.assertEqual(json.loads(rows[3]['content'][0]['text'])['version'], expected)
            self.assertEqual(rows[1]['serverInfo']['version'], expected)
            self.assertFalse(home.exists())

    def test_loaded_mcp_reports_deleted_package_and_verified_entry_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            copied = root / 'copied-package'
            home = root / 'state'
            shutil.copytree(PLUGIN, copied, ignore=shutil.ignore_patterns('__pycache__'))
            flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            proc = subprocess.Popen([sys.executable, '-B', str(copied / 'main.py'), '--home', str(home), '--stdio'],
                                    cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    creationflags=flags)
            index = 0
            def send(method, params):
                nonlocal index
                index += 1
                proc.stdin.write((json.dumps({'jsonrpc': '2.0', 'id': index, 'method': method, 'params': params}) + '\n').encode())
                proc.stdin.flush()
                row = json.loads(proc.stdout.readline())
                self.assertEqual(row['id'], index)
                return row['result']
            def call(name):
                return send('tools/call', {'name': name, 'arguments': {}})
            try:
                send('initialize', {'protocolVersion': '2025-11-25'})
                before = json.loads(call('health')['content'][0]['text'])
                self.assertTrue(before['runtime_assets']['available'])
                self.assertEqual(copied.resolve(), root / 'copied-package')
                shutil.rmtree(copied)
                after = json.loads(call('health')['content'][0]['text'])
                self.assertEqual(after['version'], before['version'])
                self.assertEqual(after['browser_available'], before['browser_available'])
                self.assertEqual(after['node_available'], before['node_available'])
                self.assertEqual(after['state'], 'reload_required')
                self.assertFalse(after['runtime_assets']['available'])
                self.assertIn('worker.cjs', after['runtime_assets']['unavailable'])
                self.assertFalse(after['session_creation_available'])
                self.assertIn('--stdio', after['recovery'])
                result = call('prepare_session')
                self.assertTrue(result['isError'])
                self.assertTrue(result['content'][0]['text'].startswith('BROWSER_RUNTIME_RELOAD_REQUIRED:'))
                self.assertFalse(home.exists())
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=10)
                finally:
                    if proc.poll() is None:
                        proc.terminate();proc.wait(timeout=10)
                    proc.stdout.close();proc.stderr.close()
            request = {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'health', 'arguments': {}}}
            initialize = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-11-25'}}
            recovered = subprocess.run([sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(home), '--stdio'],
                                       input='\n'.join(map(json.dumps, (initialize, request))) + '\n', text=True, encoding='utf-8',
                                       capture_output=True, timeout=10, creationflags=flags)
            self.assertEqual(recovered.returncode, 0)
            rows = {row['id']: row['result'] for row in map(json.loads, recovered.stdout.splitlines())}
            self.assertTrue(json.loads(rows[2]['content'][0]['text'])['runtime_assets']['available'])
            self.assertFalse(home.exists())

    def test_snapshot_validation_and_common_secret_redaction(self):
        row = {'name': 'session', 'value': 'synthetic-fixture-secret', 'domain': 'localhost', 'path': '/', 'secure': False}
        self.assertEqual(validate_cookies([row]), [row])
        for bad in [{}, {'name': 's', 'value': 'x', 'domain': '../other', 'path': '/'}]:
            with self.assertRaises(ValueError):
                validate_cookies([bad])
        self.assertNotIn('fixture-secret', json.dumps(redact({'Cookie': 'fixture-secret', 'authorization': 'Bearer fixture-secret'})))

    def test_token_redaction_in_headers_har_and_text(self):
        marker = 'synthetic-header-credential'
        for key in ('jwt-token', 'JWT_TOKEN', 'jwtToken', 'X-Jwt-Token', 'X-Auth-Token', 'X-API-Key'):
            with self.subTest(key=key):
                row = {'headers': {key: marker, 'content-type': 'text/plain'},
                       'har': [{'name': key, 'value': marker, 'metadata': {'Cookie': marker}}],
                       'text': f'Other: ok\r\n  {key}: {marker}\r\nNext: ok',
                       'json': '  ' + json.dumps({key: marker}),
                       'url': f'https://example.test/?{key}={marker}&page=2'}
                clean = redact(row)
                self.assertNotIn(marker, json.dumps(clean))
                self.assertEqual(clean['headers']['content-type'], 'text/plain')
                self.assertIn('Next: ok', clean['text'])
                self.assertIn('&page=2', clean['url'])
                self.assertEqual(row['har'][0]['value'], marker)

    def test_dash_template_timeline_ranges_and_entity_rejection(self):
        text='''<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT4S"><Period><AdaptationSet mimeType="video/mp4"><SegmentTemplate timescale="10" initialization="init-$RepresentationID$.mp4" media="part-$Time$-$Number%03d$.m4s"><SegmentTimeline><S t="20" d="10" r="-1"/></SegmentTimeline></SegmentTemplate><Representation id="v1" bandwidth="1200"/></AdaptationSet></Period></MPD>'''
        result=mpd_plan(text,'https://example.test/path/stream.mpd',10)
        rep=result['representations'][0]
        self.assertEqual(rep['segments'][0]['url'],'https://example.test/path/part-20-001.m4s')
        self.assertEqual(rep['initialization']['url'],'https://example.test/path/init-v1.mp4')
        self.assertTrue(rep['segments'])
        with self.assertRaises(ValueError):mpd_plan('<!DOCTYPE x [<!ENTITY e SYSTEM "file:///private">]><MPD/>','https://example.test/a')
        protected=mpd_plan('<MPD><Period><AdaptationSet mimeType="video/mp4"><ContentProtection/><Representation id="v"><BaseURL>v.mp4</BaseURL></Representation></AdaptationSet></Period></MPD>','https://example.test/a')
        self.assertTrue(protected['protected'])

    def test_public_search_returns_candidates_without_install_and_reports_restrictions(self):
        html=b'<a href="./detail/fixture/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" aria-labelledby="title" aria-describedby="desc"></a><div id="title"><h2>Fixture Extension</h2></div><p id="desc">Fixture description</p>'
        with patch('browserkit.addons.fetch',return_value=html):
            result=search('chrome','fixture')
            self.assertFalse(result['installed']);self.assertEqual(result['candidates'][0]['id'],'a'*32)
            self.assertEqual(result['candidates'][0]['name'],'Fixture Extension');self.assertEqual(result['candidates'][0]['description'],'Fixture description')
        data=[{'id':123,'name':'Fixture script','description':'DOM utility','url':'https://greasyfork.org/en/scripts/123','code_url':'https://update.greasyfork.org/scripts/123/script.user.js'}]
        with patch('browserkit.addons.fetch',return_value=json.dumps(data).encode()):self.assertEqual(search('greasyfork','fixture')['candidates'][0]['code_url'],data[0]['code_url'])
        with patch('browserkit.addons.fetch',side_effect=ValueError('ADDON_HTTP_403')):self.assertEqual(search('chrome','fixture')['candidates'],[])

    def test_addon_preparation_is_immutable_idempotent_and_never_executes(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);source=p/'raw.js';source.write_text('throw new Error("must not run during inspection");')
            a=Artifacts(p/'home');first=a.prepare('userscript',str(source),'same')
            self.assertFalse(first['loaded']);self.assertFalse(first['metadata_present'])
            self.assertEqual(a.prepare('userscript',str(source),'same')['artifact_id'],first['artifact_id'])
            with self.assertRaisesRegex(ValueError,'REQUEST_CONFLICT'):a.prepare('extension',str(source),'same')
            folder,_=a.load(first['artifact_id']);(folder/'payload/script.user.js').write_text('changed')
            with self.assertRaisesRegex(ValueError,'SNAPSHOT_CHANGED'):a.load(first['artifact_id'])
            info=script_info('// ==UserScript==\n// @name test\n// @match https://example.test/*\n// @grant GM_xmlhttpRequest\n// @require https://example.test/library.js\n// ==/UserScript==\n')
            self.assertFalse(info['builtin_supported']);self.assertEqual(info['requires'],['https://example.test/library.js'])

    def test_addon_zip_rejects_traversal_case_duplicates_and_symlinks(self):
        for names in [['../outside.js'],['x.js','X.js'],['CON'],['a\\outside.js']]:
            with self.subTest(names=names),tempfile.TemporaryDirectory() as td:
                data=io.BytesIO()
                with zipfile.ZipFile(data,'w') as z:
                    for name in names:
                        entry=zipfile.ZipInfo();entry.filename=name;z.writestr(entry,b'fixture')
                with self.assertRaisesRegex(ValueError,'UNSAFE_ZIP'):unzip(data.getvalue(),Path(td))
        with tempfile.TemporaryDirectory() as td:
            data=io.BytesIO()
            with zipfile.ZipFile(data,'w') as z:
                entry=zipfile.ZipInfo('link');entry.external_attr=0o120777<<16;z.writestr(entry,b'outside')
            with self.assertRaisesRegex(ValueError,'UNSAFE_ZIP'):unzip(data.getvalue(),Path(td))

    @unittest.skipUnless(shutil.which('node'),'Node signature fixture')
    def test_crx3_signature_store_id_and_tamper_are_checked(self):
        def number(n):
            out=bytearray()
            while n>127:out.append((n&127)|128);n>>=7
            out.append(n);return bytes(out)
        def field(n,b):return number(n*8+2)+number(len(b))+b
        js="const c=require('crypto'),{privateKey,publicKey}=c.generateKeyPairSync('rsa',{modulusLength:2048});let s='';process.stdin.on('data',v=>s+=v);process.stdin.on('end',()=>{let p=publicKey.export({format:'der',type:'spki'}),id=c.createHash('sha256').update(p).digest().subarray(0,16),signed=Buffer.concat([Buffer.from([10,16]),id]),zip=Buffer.from(s,'base64'),len=Buffer.alloc(4);len.writeUInt32LE(signed.length);let sig=c.sign('sha256',Buffer.concat([Buffer.from('CRX3 SignedData\\0'),len,signed,zip]),privateKey);console.log(JSON.stringify({key:p.toString('base64'),sig:sig.toString('base64'),signed:signed.toString('base64')}))});"
        blob=io.BytesIO()
        with zipfile.ZipFile(blob,'w') as z:z.writestr('manifest.json','{"manifest_version":3,"name":"Signature fixture","version":"1"}')
        raw=blob.getvalue();r=subprocess.run(['node','-e',js],input=base64.b64encode(raw),capture_output=True,timeout=10)
        self.assertEqual(r.returncode,0,r.stderr);v=json.loads(r.stdout)
        public=base64.b64decode(v['key']);signature=base64.b64decode(v['sig']);signed=base64.b64decode(v['signed'])
        header=field(2,field(1,public)+field(2,signature))+field(10000,signed)
        package=b'Cr24'+struct.pack('<II',3,len(header))+header+raw
        zipdata,key,ident=crx(package);self.assertEqual(zipdata,raw);self.assertEqual(key,v['key'])
        with self.assertRaisesRegex(ValueError,'STORE_ID_MISMATCH'):crx(package,'a'*32 if ident!='a'*32 else 'b'*32)
        with self.assertRaisesRegex(ValueError,'SIGNATURE_INVALID'):crx(package[:-1]+bytes([package[-1]^1]))

    def test_setup_cli_and_legacy_gui_flag_are_conversation_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'state'
            for command in (['setup'], ['--gui'], []):
                result = subprocess.run([sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(home), *command],
                                        capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                self.assertEqual(result.returncode, 0)
                setup = json.loads(result.stdout.decode('utf-8'))
                self.assertEqual(setup['launch_mode'], 'conversation')
                self.assertFalse(setup['window_opened'])
                self.assertFalse(home.exists())


@unittest.skipUnless(os.name == 'nt' and browser_path() and shutil.which('node'), 'Windows current-user DPAPI and existing Chromium/Node required')
class IsolatedBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='isolated-browser-test-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.base = Path(cls.temp.name)
        cls.home = cls.base / 'private'
        cls.payload = b'synthetic binary fixture\x00\xff' * 5000
        cls.media_dir=cls.base/'media';cls.media_dir.mkdir()
        cls.ffmpeg=ffmpeg_path();cls.real_video=False
        if cls.ffmpeg:
            clip=cls.media_dir/'clip.mp4'
            created=subprocess.run([cls.ffmpeg,'-nostdin','-v','error','-f','lavfi','-i','color=c=red:s=64x64:r=12','-f','lavfi','-i','sine=frequency=440:sample_rate=16000','-t','2','-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',str(clip)],capture_output=True,timeout=20)
            if created.returncode==0:
                cls.real_video=True
                for args in [['-hls_time','1','-hls_list_size','0','-hls_segment_filename',str(cls.media_dir/'segment-%03d.ts'),str(cls.media_dir/'vod.m3u8')],['-f','dash','-seg_duration','1',str(cls.media_dir/'stream.mpd')]]:
                    made=subprocess.run([cls.ffmpeg,'-nostdin','-v','error','-i',str(clip),'-c','copy',*args],cwd=cls.media_dir,capture_output=True,timeout=20)
                    assert made.returncode==0,made.stderr.decode(errors='replace')
        if not cls.real_video:
            (cls.media_dir/'vod.m3u8').write_text('#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nsegment-000.ts\n#EXT-X-ENDLIST\n')
            (cls.media_dir/'segment-000.ts').write_bytes(b'synthetic segment bytes')
            (cls.media_dir/'stream.mpd').write_text('<MPD type="static" mediaPresentationDuration="PT1S"><Period><AdaptationSet mimeType="video/mp4"><SegmentTemplate timescale="1" duration="1" initialization="init.m4s" media="part-$Number$.m4s"/><Representation id="v" bandwidth="1000"/></AdaptationSet></Period></MPD>')
            (cls.media_dir/'init.m4s').write_bytes(b'init');(cls.media_dir/'part-1.m4s').write_bytes(b'part')
        (cls.media_dir/'master.m3u8').write_text('#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100000,RESOLUTION=64x64\nvod.m3u8?token=synthetic-stream-signature\n')
        live=(cls.media_dir/'vod.m3u8').read_text().replace('#EXT-X-ENDLIST','')
        (cls.media_dir/'live.m3u8').write_text(live)
        (cls.media_dir/'protected.m3u8').write_text('#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI="must-not-fetch.key",KEYFORMAT="com.apple.streamingkeydelivery"\n#EXTINF:1,\nsegment-000.ts\n#EXT-X-ENDLIST\n')
        cls.key_requests=0
        cls.unexpected_media_requests=0
        cls.counts = {'post': 0, 'file': 0, 'browser_file': 0}
        cls.forwarded = []
        class Other(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_GET(self):
                if self.path == '/unexpected.ts':cls.unexpected_media_requests+=1
                cls.forwarded.append(self.headers.get('Authorization'))
                if self.path == '/frame':
                    body=b'<html><body><input id="inner" value="original"><p>Cross-origin frame</p></body></html>'
                    self.send_response(200);self.send_header('Content-Type','text/html');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body);return
                self.send_response(200);self.send_header('Content-Length', '2');self.end_headers();self.wfile.write(b'OK')
        cls.other = fixture_http_server(Other)
        cls.addClassCleanup(cls.other.server_close)
        threading.Thread(target=cls.other.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.other.shutdown)
        (cls.media_dir/'unobserved.m3u8').write_text('#EXTM3U\n#EXTINF:1,\nhttp://127.0.0.1:'+str(cls.other.server_port)+'/unexpected.ts\n#EXT-X-ENDLIST\n')
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def respond(self, body, content='text/html', extra=None):
                self.send_response(200);self.send_header('Content-Type', content);self.send_header('Content-Length', str(len(body)))
                for k, v in (extra or {}).items():self.send_header(k, v)
                self.end_headers();self.wfile.write(body)
            def do_GET(self):
                if self.path == '/':
                    page='''<!doctype html><html><head><title>Owned fixture</title><style>#x{color:rgb(10,20,30)}</style></head><body><h1 id="x">Isolated fixture</h1><input id="text"><button id="send" onclick="fetch('/write',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:'synthetic-form-secret',message:document.querySelector('#text').value})})">Send</button><a id="download" href="/browser-file" download>Download</a><script>fetch('/api/data').then(r=>r.json()).then(d=>window.observed=d);console.log('fixture console');fetch('/redirect',{headers:{Authorization:'Bearer synthetic-observed-secret'}});let ws=new WebSocket('ws://'+location.host+'/ws');ws.onmessage=e=>{window.socketMessage=e.data;ws.close()};let es=new EventSource('/sse');es.onmessage=e=>{window.sseMessage=e.data;es.close()};</script></body></html>'''
                    page=page.replace('<h1', '<iframe name="fixture-child" src="http://localhost:'+str(cls.other.server_port)+'/frame"></iframe><h1', 1)
                    self.respond(page.encode())
                elif urlsplit(self.path).path=='/player':
                    html='''<html><body><video id="playing" autoplay muted loop src="/media/clip.mp4"></video><script>for(const name of ['master.m3u8','live.m3u8','protected.m3u8','stream.mpd','unobserved.m3u8'])fetch('/media/'+name+'?token=synthetic-stream-signature').then(r=>r.text()).catch(()=>{});</script></body></html>'''
                    self.respond(html.encode())
                elif urlsplit(self.path).path.startswith('/media/'):
                    name=urlsplit(self.path).path.rsplit('/',1)[-1]
                    if name=='must-not-fetch.key':cls.key_requests+=1
                    if 'session=synthetic-login-secret' not in (self.headers.get('Cookie') or ''):
                        self.send_response(403);self.send_header('Content-Length','0');self.end_headers();return
                    file=cls.media_dir/name
                    if not file.is_file():self.send_response(404);self.end_headers();return
                    content={'.m3u8':'application/vnd.apple.mpegurl','.mpd':'application/dash+xml','.mp4':'video/mp4','.m4s':'video/mp4','.ts':'video/mp2t'}.get(file.suffix,'application/octet-stream')
                    self.respond(file.read_bytes(),content)
                elif self.path == '/api/data':
                    self.respond(json.dumps({'cookie_seen': self.headers.get('Cookie'), 'structured': {'ok': True, 'n': 7}}).encode(), 'application/json')
                elif self.path == '/file':
                    cls.counts['file'] += 1;self.respond(cls.payload, 'application/octet-stream')
                elif self.path == '/cookie-response':
                    self.respond(b'ok','text/plain',{'Set-Cookie':'transient=synthetic-response-secret; HttpOnly; Path=/'})
                elif self.path == '/token-response':
                    self.respond(b'ok', 'text/plain', {'JWT-Token': 'synthetic-response-token'})
                elif self.path == '/browser-file':
                    cls.counts['browser_file'] += 1;self.respond(cls.payload, 'application/octet-stream', {'Content-Disposition': 'attachment; filename="fixture-package.exe"'})
                elif self.path == '/redirect':
                    self.send_response(302);self.send_header('Location', 'http://localhost:' + str(cls.other.server_port) + '/target');self.send_header('Content-Length', '0');self.end_headers()
                elif self.path == '/sse':
                    self.respond(b'data: event fixture\n\n', 'text/event-stream')
                elif self.path == '/ws':
                    key = self.headers.get('Sec-WebSocket-Key', '')
                    self.send_response(101);self.send_header('Upgrade', 'websocket');self.send_header('Connection', 'Upgrade');self.send_header('Sec-WebSocket-Accept', base64.b64encode(hashlib.sha1((key+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode());self.end_headers();self.wfile.write(b'\x81\x05hello');self.wfile.flush();time.sleep(.2)
                else:
                    self.respond(b'not found', 'text/plain')
            def do_POST(self):
                self.rfile.read(int(self.headers.get('Content-Length', '0')))
                cls.counts['post'] += 1;self.respond(b'{"accepted":true}', 'application/json')
        cls.http = fixture_http_server(Handler)
        cls.addClassCleanup(cls.http.server_close)
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.http.shutdown)
        cls.url = 'http://127.0.0.1:' + str(cls.http.server_port)
        cls.source = Sources(cls.home).create('Synthetic authorized Chrome profile')
        cls.auth_process = subprocess.Popen([sys.executable, '-B', str(PLUGIN / 'main.py'), '--home', str(cls.home), '--auth-daemon'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        for _ in range(80):
            if (cls.home / 'auth-runtime.json').exists():break
            time.sleep(.1)
        cls.runtime = json.loads((cls.home / 'auth-runtime.json').read_text())
        cls.origin = 'chrome-extension://' + 'a' * 32
        cls.fixture_snapshot={'cookies': [{'name': 'session', 'value': 'synthetic-login-secret', 'domain': '127.0.0.1', 'path': '/', 'hostOnly': True, 'secure': False, 'httpOnly': True, 'sameSite': 'lax'}]}
        cls.sync(cls.fixture_snapshot)
        # Explicit synthetic source emitter for the existing browser integration
        # tests. Production extensions use cookie events and the periodic alarm.
        cls.fixture_stop=threading.Event()
        cls.fixture_errors=[]
        def emit():
            while not cls.fixture_stop.wait(.05):
                try:
                    if Sources(cls.home).load(cls.source['id'])['pending']:
                        cls.sync(cls.fixture_snapshot)
                except Exception as error:
                    cls.fixture_errors.append(type(error).__name__)
                    return
        cls.fixture_thread=threading.Thread(target=emit,daemon=True)
        cls.fixture_thread.start()
        cls.driver = Driver(cls.home)

    @classmethod
    def sync(cls, payload, origin=None, credential=True, stamp=None, tamper=False, *, source=None):
        source = source or cls.source
        headers = {'Content-Type': 'application/json', 'Origin': origin or cls.origin}
        nonce=uuid.uuid4().hex;issued=stamp if stamp is not None else int(time.time()*1000)
        message={**payload,'request_nonce':nonce,'issued_at':issued}
        if credential:
            data={'mode':'encrypt','secret':source['secret'],'source_id':source['id'],'origin':origin or cls.origin,'payload':message}
            result=subprocess.run(['node',str(PLUGIN/'auth-crypto.cjs')],input=json.dumps(data).encode(),capture_output=True,timeout=5,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
            assert result.returncode==0
            envelope=json.loads(result.stdout)
            if tamper:envelope['tag']=base64.b64encode(b'x'*16).decode()
        else:envelope=message
        req = urllib.request.Request('http://127.0.0.1:' + str(cls.runtime['port']) + '/source/' + source['id'] + '/sync', data=json.dumps(envelope).encode(), headers=headers)
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10) as r:
            value=json.load(r)
            assert value['proof']==hmac.new(source['secret'].encode(),(nonce+'|'+str(issued)).encode(),hashlib.sha256).hexdigest()
            return value

    @classmethod
    def tearDownClass(cls):
        cls.fixture_stop.set()
        cls.fixture_thread.join(12)
        cls.driver.close()
        cls.auth_process.terminate();cls.auth_process.wait(timeout=10)
        if cls.fixture_errors:
            raise AssertionError('Synthetic cookie source emitter failed: '+str(cls.fixture_errors))

    def session(self, source=False, request_id=None, enable_extensions=False):
        kwargs = {'request_id': request_id or 'new-' + uuid.uuid4().hex, 'headless': True}
        kwargs.update(self.driver.call('prepare_session', {}))
        kwargs = {k: v for k, v in kwargs.items() if k in {'session_ticket', 'request_id', 'headless'}}
        if source:kwargs['source_id'] = self.source['id']
        if enable_extensions:kwargs['enable_extensions']=True
        value = self.driver.new(**kwargs)
        self.addCleanup(lambda: self.driver.call('close_session', self.cap(value)))
        return value

    def cap(self, value):
        return {k: value[k] for k in ['session_id', 'session_key']}

    def call(self, name, session, **args):
        return self.driver.call(name, {**self.cap(session), **args})

    def navigate(self, s):
        return self.call('action', s, action='navigate', url=self.url, request_id='nav')

    def test_mobile_metrics_survive_full_page_screenshot_and_other_sessions(self):
        mobile=self.session();desktop=self.session();self.navigate(mobile);self.navigate(desktop)
        self.call('evaluate',mobile,request_id='meta',expression="document.head.insertAdjacentHTML('beforeend','<meta name=viewport content=\"width=device-width,initial-scale=1\">')")
        self.call('devtools',mobile,request_id='mobile',command='Emulation.setDeviceMetricsOverride',params={'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
        self.call('devtools',mobile,request_id='touch',command='Emulation.setTouchEmulationEnabled',params={'enabled':True})
        for index,full in enumerate((False,True,False)):
            shot=self.call('screenshot',mobile,request_id='shot-'+str(index),full_page=full)
            self.assertEqual(struct.unpack('>I',Path(shot['path']).read_bytes()[16:20])[0],390)
            state=self.call('evaluate',mobile,request_id='metrics-'+str(index),expression="({width:innerWidth,coarse:matchMedia('(pointer:coarse)').matches})")['value']
            self.assertEqual(state,{'width':390,'coarse':True})
        self.assertEqual(self.call('evaluate',desktop,request_id='desktop',expression='innerWidth')['value'],1440)
        self.call('devtools',mobile,request_id='clear-mobile',command='Emulation.clearDeviceMetricsOverride')
        self.assertEqual(self.call('evaluate',mobile,request_id='reset',expression='innerWidth')['value'],1440)

    def test_authorized_template_is_encrypted_and_web_origins_cannot_sync(self):
        raw = Sources(self.home).path(self.source['id']).read_bytes()
        self.assertNotIn(b'synthetic-login-secret', raw)
        self.assertNotIn(self.source['secret'].encode(), raw)
        for options in [{'origin': 'https://untrusted.invalid'}, {'credential': False}, {'origin': 'chrome-extension://' + 'b' * 32}]:
            with self.assertRaises(urllib.error.HTTPError):self.sync({'cookies': []}, **options)
        with self.assertRaises(urllib.error.HTTPError):self.sync({'cookies':[]},tamper=True)
        previous=Sources(self.home).load(self.source['id'])
        with self.assertRaises(urllib.error.HTTPError):self.sync({'cookies':[]},stamp=previous['last_issued_at']-1)
        self.assertEqual(len(Sources(self.home).snapshot(self.source['id'])['cookies']), 1)
        self.assertNotIn('secret', json.dumps(Sources(self.home).list()))

    def test_chrome_partitioned_cookie_import_roundtrips_without_source_mixing(self):
        base = {'name': 'fixture', 'domain': 'example.test', 'path': '/private', 'session': True,
                'hostOnly': True, 'secure': True, 'httpOnly': True, 'sameSite': 'no_restriction'}
        first_rows = [base | {'value': 'unpartitioned-fixture'}]
        for schemeful_site in ('chrome://synthetic-host', 'https://partition.test', 'chrome-extension://' + 'a' * 32):
            for ancestor in (False, True):
                first_rows.append(base | {'value': schemeful_site + '-' + str(ancestor),
                                         'partitionKey': {'topLevelSite': schemeful_site,
                                                          'hasCrossSiteAncestor': ancestor}})
        second_rows = [base | {'value': 'second-source-fixture', 'partitionKey': {
            'topLevelSite': 'chrome://synthetic-host', 'hasCrossSiteAncestor': False}}]

        def identity(cookie):
            partition = cookie.get('partitionKey') or {}
            return (cookie['name'], cookie['domain'], cookie['path'], cookie['value'],
                    partition.get('topLevelSite'), partition.get('hasCrossSiteAncestor'))

        def assert_owned_cookies(session, expected, tag):
            info = self.call('devtools', session, request_id=tag+'-context', target='page',
                             command='Target.getTargetInfo')['value']['targetInfo']
            capture = self.call('devtools', session, request_id=tag+'-cookies', target='browser',
                                command='Storage.getCookies', params={'browserContextId': info['browserContextId']}, raw=True)
            raw = Path(capture['encrypted_capture_path']).read_bytes()
            cookies = json.loads(seal(raw, capture['encryption_label'], True))['cookies']
            self.assertEqual(len(cookies), len(expected))
            self.assertEqual(Counter(identity(cookie) for cookie in cookies), Counter(identity(cookie) for cookie in expected))
            self.assertTrue(all(cookie['secure'] and cookie['httpOnly'] and cookie['session'] for cookie in cookies))
            imports = session['cookie_import']
            self.assertEqual(imports['state'], 'complete')
            self.assertEqual(imports['received_count'], len(expected))
            self.assertEqual(imports['snapshot_valid_count'], len(expected))
            self.assertEqual(imports['imported_count'], len(expected))
            self.assertEqual(imports['snapshot_skipped_counts'], {})
            for field in ('expired_count', 'duplicate_count', 'browser_rejected_count', 'browser_adjusted_count'):
                self.assertEqual(imports[field], 0)
            self.assertEqual(self.call('session_status', session)['cookie_import'], imports)

        original = type(self).fixture_snapshot
        try:
            type(self).fixture_snapshot = {'cookies': first_rows}
            first = self.session(source=True)
            assert_owned_cookies(first, first_rows, 'first-source')
            second_source = Sources(self.home).create('Synthetic separate Chrome profile')
            second_snapshot = {'cookies': second_rows}
            initial = self.sync(second_snapshot, source=second_source)
            ticket = self.driver.call('prepare_session', {})['session_ticket']
            with ThreadPoolExecutor(1) as pool:
                pending = pool.submit(self.driver.new, session_ticket=ticket, request_id='second-source-create',
                                      source_id=second_source['id'], headless=True)
                fresh_revision = answer_source_refresh(
                    pending, lambda: Sources(self.home).load(second_source['id']),
                    lambda: self.sync(second_snapshot, source=second_source), initial['revision'])
                second = pending.result(timeout=50)
            self.addCleanup(lambda: self.driver.call('close_session', self.cap(second)))
            self.assertEqual(second['cookie_import']['snapshot_revision'], fresh_revision)
            assert_owned_cookies(second, second_rows, 'second-source')
            assert_owned_cookies(first, first_rows, 'first-source-again')
            self.assertEqual(first['pages'][0]['url'], 'about:blank')
            self.assertEqual(second['pages'][0]['url'], 'about:blank')
        finally:
            type(self).fixture_snapshot = original
            self.sync(original)

    def test_duplicate_pairing_creation_reuses_the_original_credential(self):
        with ThreadPoolExecutor(2) as pool:
            a,b=[f.result() for f in [pool.submit(Sources(self.home).create,'Idempotent source','same-pairing-request'),pool.submit(Sources(self.home).create,'Idempotent source','same-pairing-request')]]
        self.assertEqual(a['id'],b['id']);self.assertEqual(a['secret'],b['secret'])
        with self.assertRaisesRegex(ValueError,'PAIRING_REQUEST_CONFLICT'):Sources(self.home).create('Different label','same-pairing-request')

    def test_parallel_processes_isolate_login_storage_and_close(self):
        with ThreadPoolExecutor(2) as pool:
            a, b = [f.result() for f in [pool.submit(self.session, True, 'same-name-in-two-chats'), pool.submit(self.session, True, 'same-name-in-two-chats')]]
        self.assertNotEqual(a['session_id'], b['session_id'])
        self.navigate(a);self.navigate(b)
        self.call('evaluate', a, request_id='storage-a', expression="localStorage.setItem('owner','first')")
        result = self.call('evaluate', b, request_id='storage-b', expression="({owner:localStorage.getItem('owner'),logged:window.observed?.structured.ok})")
        self.assertIsNone(result['value']['owner']);self.assertTrue(result['value']['logged'])
        self.call('devtools', a, request_id='cookie-a', command='Network.setCookie', params={'name':'session','value':'only-first-session','url':self.url,'httpOnly':True})
        observed=self.call('evaluate',b,request_id='cookie-b-still-original',expression="fetch('/api/data').then(r=>r.json()).then(j=>j.cookie_seen==='session=synthetic-login-secret')")
        self.assertTrue(observed['value'])
        pa = self.call('devtools', a, request_id='pid-a', command='SystemInfo.getProcessInfo')['value']['processInfo']
        pb = self.call('devtools', b, request_id='pid-b', command='SystemInfo.getProcessInfo')['value']['processInfo']
        a_pid = int(next(p['id'] for p in pa if p['type'] == 'browser'))
        b_pid = int(next(p['id'] for p in pb if p['type'] == 'browser'))
        self.assertNotEqual(a_pid, b_pid)
        with self.assertRaisesRegex(ValueError, 'SESSION_NOT_OWNED'):
            self.driver.call('session_status', {'session_id': a['session_id'], 'session_key': b['session_key']})
        self.call('close_session', a)
        self.assertTrue(self.call('evaluate', b, request_id='still-live', expression='true')['value'])
        self.assertIsNot(process_alive(a_pid), True)
        self.assertTrue(process_alive(b_pid))

    def test_dom_network_console_websocket_sse_and_exact_encrypted_body(self):
        s = self.session(True);self.navigate(s)
        snap = self.call('snapshot', s, request_id='snapshot')
        self.assertIn('Isolated fixture', snap['aria']);self.assertIn('id="send"', Path(snap['dom_path']).read_text())
        child=next(f for f in snap['frames'] if f['name']=='fixture-child')
        self.assertIn('Cross-origin frame',Path(child['dom_path']).read_text())
        self.call('action',s,request_id='iframe-fill',frame_id=child['frame_id'],action='fill',selector='#inner',value='changed')
        self.assertEqual(self.call('evaluate',s,request_id='iframe-read',frame_id=child['frame_id'],expression="document.querySelector('#inner').value")['value'],'changed')
        self.assertIn('fixture console', json.dumps(self.call('console', s)))
        css = self.call('devtools', s, request_id='dom-protocol', command='DOM.getDocument')
        self.assertIn('root', css['value'])
        self.call('devtools_subscribe', s, request_id='subscribe', events=['Runtime.consoleAPICalled'])
        self.call('devtools', s, request_id='runtime-enable', command='Runtime.enable')
        self.call('evaluate', s, request_id='console-event', expression="console.log('protocol-event')")
        self.assertIn('protocol-event', json.dumps(self.call('devtools_events', s)))
        for _ in range(50):
            rows = self.call('network', s)['requests']
            entry = next((r for r in rows if r['url'].endswith('/api/data') and r.get('body_bytes')), None)
            if entry:break
            time.sleep(.05)
        self.assertIsNotNone(entry)
        self.assertNotIn('synthetic-login-secret', json.dumps(rows))
        saved = self.call('save_response', s, request_id='save-without-refetch', network_id=entry['id'], filename='response.json')
        self.assertTrue(json.loads(Path(saved['path']).read_text())['structured']['ok'])
        image = self.call('screenshot', s, request_id='screenshot')
        self.assertTrue(Path(image['path']).read_bytes().startswith(b'\x89PNG'))
        raw = self.call('network', s, network_id=entry['id'], raw=True)
        file = Path(raw['encrypted_capture_path'])
        self.assertNotIn(b'synthetic-login-secret', file.read_bytes())
        decoded = json.loads(seal(file.read_bytes(), raw['encryption_label'], True))
        body = json.loads(base64.b64decode(decoded['body_base64']))
        self.assertIn('synthetic-login-secret', body['cookie_seen'])
        for _ in range(40):
            streams = list(Path(s['output_dir']).glob('*.jsonl'))
            if any(p.name == 'websockets.jsonl' for p in streams) and any(p.name == 'eventsource.jsonl' for p in streams):break
            time.sleep(.05)
        self.assertIn('hello', (Path(s['output_dir']) / 'websockets.jsonl').read_text())
        self.assertIn('event fixture', (Path(s['output_dir']) / 'eventsource.jsonl').read_text())
        self.call('evaluate',s,request_id='response-cookie-headers',expression="""
            console.log('JWT-Token: synthetic-console-token');
            fetch('/cookie-response').then(() =>
                fetch('/token-response', {headers: {'Jwt-Token': 'synthetic-request-token'}})).then(r=>r.text())
        """)
        export = self.call('export_capture',s,request_id='redacted-response-headers')
        headers = next(r for r in self.call('network', s)['requests'] if r['url'].endswith('/token-response'))
        self.assertEqual(headers['headers']['jwt-token'], '[REDACTED]')
        self.assertEqual(headers['response_headers']['jwt-token'], '[REDACTED]')
        raw = self.call('network', s, network_id=headers['id'], raw=True)
        original = json.loads(seal(Path(raw['encrypted_capture_path']).read_bytes(), raw['encryption_label'], True))
        self.assertEqual(original['headers']['jwt-token'], 'synthetic-request-token')
        self.assertEqual(original['response_headers']['jwt-token'], 'synthetic-response-token')
        for file in [*Path(s['output_dir']).glob('*.jsonl'), Path(export['path']), Path(export['har_path'])]:
            contents = file.read_text(encoding='utf-8')
            for marker in ('synthetic-response-secret', 'synthetic-request-token', 'synthetic-response-token', 'synthetic-console-token'):
                self.assertNotIn(marker, contents, file.name)

    def test_duplicate_submit_and_download_do_not_repeat_effects(self):
        s = self.session();self.navigate(s)
        before = self.counts.copy()
        params = {'action': 'click', 'selector': '#send', 'request_id': 'same-submit'}
        with ThreadPoolExecutor(2) as pool:
            results = [f.result() for f in [pool.submit(self.call, 'action', s, **params), pool.submit(self.call, 'action', s, **params)]]
        self.assertEqual(results[0], results[1])
        self.assertEqual(self.counts['post'] - before['post'], 1)
        first = self.call('download_url', s, request_id='same-file', url=self.url + '/file', filename='fixture.exe')
        again = self.call('download_url', s, request_id='same-file', url=self.url + '/file', filename='fixture.exe')
        self.assertEqual(first['download_id'], again['download_id'])
        for _ in range(100):
            row = next(r for r in self.call('downloads', s)['downloads'] if r['id'] == first['download_id'])
            if row['state'] != 'running':break
            time.sleep(.03)
        self.assertEqual(row['state'], 'completed', row)
        self.assertEqual(Path(row['path']).read_bytes(), self.payload)
        self.assertEqual(self.counts['file'] - before['file'], 1)
        self.call('action', s, request_id='browser-download', action='click', selector='#download')
        for _ in range(100):
            rows = [r for r in self.call('downloads', s)['downloads'] if r['source'] == 'browser']
            if rows and rows[0]['state'] == 'completed':break
            time.sleep(.03)
        self.assertEqual(Path(rows[0]['path']).read_bytes(), self.payload)
        self.assertEqual(self.counts['browser_file'] - before['browser_file'], 1)
        capture = self.call('export_capture', s, request_id='har')
        har = json.loads(Path(capture['har_path']).read_text())
        self.assertEqual(har['log']['version'], '1.2')
        self.assertNotIn('synthetic-form-secret', json.dumps(har))

    def test_application_filechooser_preserves_original_session_and_deduplicates(self):
        session = self.session()
        other = self.session()
        payload = self.base / 'file-picker-fixture.txt'
        payload.write_text('synthetic upload', encoding='utf-8')
        html = '''<button id="pick">Choose file</button><button id="none">No picker</button>
                  <input id="file" type="file" hidden><input id="ordinary" type="file">'''
        setup = '''(() => {
          const input=document.querySelector('#file'), connection={ready:true};
          window.fixture = {session:null,picks:0,cancels:0,changes:0,queue:[],ordinary:0};
          document.querySelector('#pick').onclick=()=>{fixture.picks++;fixture.session=connection;input.click();};
          input.oncancel=()=>{fixture.cancels++;fixture.session=null;};
          input.onchange=()=>{fixture.changes++;const selected=fixture.session;fixture.session=null;
            if(selected===connection && connection.ready && input.files.length)fixture.queue.push(input.files[0].size);
            input.value='';};
          document.querySelector('#ordinary').onchange=()=>fixture.ordinary++;
        })()'''
        for current in (session, other):
            self.call('evaluate', current, request_id='setup-picker', expression='document.body.innerHTML='+json.dumps(html)+';'+setup)
        def state(current, request_id, **args):
            return self.call('evaluate', current, request_id=request_id, **args, expression='({picks:fixture.picks,cancels:fixture.cancels,changes:fixture.changes,queue:fixture.queue,files:document.querySelector("#file").files.length,ordinary:fixture.ordinary})')['value']
        upload = {'action': 'upload', 'selector': '#file', 'files': [str(payload)]}
        direct = self.call('action', session, request_id='direct', **upload)
        self.assertEqual(direct['upload']['mode'], 'direct_input')
        self.assertEqual(state(session, 'direct-state')['queue'], [])
        self.call('action', session, request_id='split-click', action='click', selector='#pick')
        self.assertEqual(state(session, 'split-click-state')['cancels'], 1)
        self.call('action', session, request_id='split-upload', **upload)
        self.assertEqual(state(session, 'split-state')['queue'], [])
        args = {**upload, 'trigger_selector': '#pick', 'request_id': 'atomic-upload'}
        with ThreadPoolExecutor(2) as pool:
            results = [future.result() for future in [pool.submit(self.call, 'action', session, **args),
                                                       pool.submit(self.call, 'action', session, **args)]]
        self.assertTrue(results[0] == results[1], 'duplicate upload did not return the same receipt')
        self.assertEqual(results[0]['upload']['state'], 'selection_completed')
        self.assertEqual(results[0]['upload']['queue_state'], 'unverified')
        self.assertEqual(results[0]['upload']['delivery_state'], 'unverified')
        selected = state(session, 'atomic-state')
        self.assertEqual(selected['queue'], [payload.stat().st_size])
        self.assertEqual(selected['files'], 0)
        self.assertEqual(selected['picks'], 2)
        with self.assertRaisesRegex(ValueError, 'FILE_CHOOSER_TARGET_MISMATCH'):
            self.call('action', session, **{**args, 'request_id': 'wrong-input', 'selector': '#ordinary'})
        with self.assertRaisesRegex(ValueError, 'FILE_CHOOSER_NOT_OBSERVED'):
            self.call('action', session, **{**args, 'request_id': 'no-picker', 'trigger_selector': '#none'})
        self.call('action', session, **{**upload, 'request_id': 'ordinary', 'selector': '#ordinary'})
        after = state(session, 'final-state')
        self.assertEqual(after['ordinary'], 1)
        self.assertEqual(after['queue'], selected['queue'])
        self.assertEqual(state(other, 'other-state')['queue'], [])
        # A frame-bound choice selects exactly its own original input.
        self.call('evaluate', other, request_id='add-frame', expression='''(async()=>{const frame=document.createElement('iframe');
          frame.name='picker-frame';document.body.append(frame);frame.contentDocument.body.innerHTML='''+json.dumps(html)+''';
          frame.contentWindow.eval('''+json.dumps(setup)+''');})()''')
        frames = self.call('snapshot', other, request_id='frames')['frames']
        frame_id = next(frame['frame_id'] for frame in frames if frame['name'] == 'picker-frame')
        self.call('action', other, **{**args, 'request_id': 'frame-upload', 'frame_id': frame_id})
        self.assertEqual(state(other, 'frame-state', frame_id=frame_id)['queue'], [payload.stat().st_size])
        self.assertEqual(state(other, 'other-main-state')['queue'], [])

    def test_existing_worker_recovers_creation_receipt_and_closes_after_package_removal(self):
        with tempfile.TemporaryDirectory(dir=self.base) as temp:
            root = Path(temp).resolve()
            copied = root / 'copied-package'
            shutil.copytree(PLUGIN, copied, ignore=shutil.ignore_patterns('__pycache__'))
            driver = Driver(root / 'state')
            try:
                with patch('browserkit.runtime.ROOT', copied):
                    ticket = driver.call('prepare_session', {})['session_ticket']
                    args = {'session_ticket': ticket, 'request_id': 'existing', 'headless': True}
                    first = driver.new(**args)
                    cap = self.cap(first)
                    unused = driver.call('prepare_session', {})['session_ticket']
                    self.assertEqual(copied.resolve(), root / 'copied-package')
                    shutil.rmtree(copied)
                    with self.assertRaisesRegex(ValueError, 'BROWSER_RUNTIME_RELOAD_REQUIRED'):
                        driver.call('prepare_session', {})
                    with self.assertRaisesRegex(ValueError, 'BROWSER_RUNTIME_RELOAD_REQUIRED'):
                        driver.new(session_ticket=unused, request_id='fresh', headless=True)
                    self.assertTrue(self.cap(driver.new(**args)) == cap, 'original creation receipt was not recovered')
                    self.assertFalse(driver.call('session_status', cap)['closed'])
                    self.assertTrue(driver.call('close_session', cap)['closed'])
                    self.assertTrue(driver.call('close_session', cap)['closed'])
            finally:
                driver.close()

    def test_download_cross_origin_does_not_forward_observed_bearer(self):
        s = self.session();self.navigate(s)
        self.forwarded.clear()
        observed=next(r['id'] for r in self.call('network',s)['requests'] if r['url'].endswith('/redirect'))
        row = self.call('download_url', s, request_id='redirect-download', network_id=observed)
        for _ in range(100):
            item = next(r for r in self.call('downloads', s)['downloads'] if r['id'] == row['download_id'])
            if item['state'] != 'running':break
            time.sleep(.03)
        self.assertEqual(item['state'], 'completed')
        self.assertTrue(self.forwarded)
        self.assertTrue(all(v is None for v in self.forwarded))

    def test_unchanged_request_id_reuses_session_and_library_tamper_is_rejected(self):
        ticket = self.driver.call('prepare_session', {})['session_ticket']
        a = self.driver.new(session_ticket=ticket, request_id='deduplicated-session', headless=True)
        b = self.driver.new(session_ticket=ticket, request_id='deduplicated-session', headless=True)
        self.assertEqual(a['session_id'], b['session_id'])
        self.call('close_session', a)
        with self.assertRaisesRegex(ValueError, 'REQUEST_CONFLICT'):
            self.driver.new(session_ticket=ticket, request_id='deduplicated-session', headless=False)
        dest = package(self.home)
        original = dest.read_bytes()
        try:
            dest.write_bytes(original + b'// tampered fixture')
            with self.assertRaisesRegex(ValueError, 'Cached dependency changed'):package(self.home)
        finally:dest.write_bytes(original)

    def test_hung_page_call_can_be_closed_without_affecting_another_browser(self):
        a = self.session();b = self.session()
        with ThreadPoolExecutor(3) as pool:
            pending = pool.submit(self.driver.call, 'evaluate', {**self.cap(a), 'request_id': 'pending-evaluation', 'expression': 'new Promise(()=>{})'}, 12)
            time.sleep(.2)
            started = time.monotonic()
            first = pool.submit(self.call, 'close_session', a)
            second = pool.submit(self.call, 'close_session', a)
            result = first.result(timeout=8)
            self.assertTrue(result['closed'])
            self.assertEqual(result, second.result(timeout=8))
            self.assertLess(time.monotonic() - started, 8)
            self.assertIn('log', json.loads(Path(result['har_path']).read_text(encoding='utf-8')))
            with self.assertRaises(ValueError):pending.result(timeout=10)
        self.assertEqual(self.call('evaluate', b, request_id='other-still-works', expression='2+2')['value'], 4)

    def media_session(self):
        s=self.session(True)
        self.call('action',s,request_id='player',action='navigate',url=self.url+'/player')
        for _ in range(100):
            info=self.call('media_streams',s)
            if any(v['kind']=='hls' and v.get('variants') for v in info['streams']) and any(v['kind']=='dash' for v in info['streams']):return s,info
            time.sleep(.05)
        self.fail('Player manifests were not observed')

    def wait_download(self,s,download_id):
        for _ in range(200):
            row=next(r for r in self.call('downloads',s)['downloads'] if r['id']==download_id)
            if row['state']!='running':return row
            time.sleep(.05)
        self.fail('Media download remained pending')

    def test_playing_video_and_hls_capture_reuses_login_and_remuxes_locally(self):
        s,info=self.media_session()
        if self.real_video:
            for _ in range(40):
                info=self.call('media_streams',s)
                if any(p['current_time']>0 for p in info['players']):break
                time.sleep(.05)
            self.assertTrue(any(p['current_time']>0 and not p['paused'] for p in info['players']))
        self.assertNotIn('synthetic-stream-signature',json.dumps(info))
        stream=next(v for v in info['streams'] if v['kind']=='hls' and v.get('variants'))
        first=self.call('download_stream',s,request_id='hls',stream_id=stream['stream_id'],remux=self.real_video)
        duplicate=self.call('download_stream',s,request_id='hls',stream_id=stream['stream_id'],remux=self.real_video)
        self.assertEqual(first['download_id'],duplicate['download_id'])
        done=self.wait_download(s,first['download_id']);self.assertEqual(done['state'],'completed',done)
        self.assertTrue(done['complete_vod']);self.assertGreater(done['segments'],0)
        for file in Path(done['path']).glob('*.ts'):self.assertEqual(file.read_bytes(),(self.media_dir/file.name).read_bytes() if (self.media_dir/file.name).exists() else next(self.media_dir.glob('segment-*.ts')).read_bytes())
        if self.real_video:
            self.assertEqual(done['remux']['state'],'completed',done)
            self.assertGreater(Path(done['mp4_path']).stat().st_size,1000)

    def test_dash_clear_segments_and_live_window_are_not_claimed_as_full_live(self):
        s,info=self.media_session()
        dash=next(v for v in info['streams'] if v['kind']=='dash')
        first=self.call('download_stream',s,request_id='dash',stream_id=dash['stream_id'])
        done=self.wait_download(s,first['download_id']);self.assertEqual(done['state'],'completed',done)
        self.assertTrue(done['complete_vod']);self.assertTrue(Path(done['manifest_path']).is_file())
        live=next(v for v in info['streams'] if v['kind']=='hls' and '/live.m3u8' in v['url'])
        record=self.call('download_stream',s,request_id='live-window',stream_id=live['stream_id'])
        snapshot=self.wait_download(s,record['download_id']);self.assertEqual(snapshot['state'],'completed',snapshot)
        self.assertTrue(snapshot['live_snapshot']);self.assertFalse(snapshot['complete_vod'])

    def test_protected_stream_never_fetches_keys_or_claims_playable_video(self):
        s,info=self.media_session();before=self.key_requests
        # Discovery of the other manifests does not mean the protected
        # manifest response has already been parsed. Wait for that specific
        # classification while preserving the no-key-fetch assertion.
        protected=None
        for _ in range(100):
            info=self.call('media_streams',s)
            protected=next((v for v in info['streams'] if v['kind']=='hls' and '/protected.m3u8' in v['url'] and v.get('protected') is True),None)
            if protected:break
            time.sleep(.05)
        self.assertIsNotNone(protected, 'Protected manifest was not classified in time')
        capture=self.call('download_stream',s,request_id='protected',stream_id=protected['stream_id'])
        done=self.wait_download(s,capture['download_id']);self.assertEqual(done['state'],'failed',done)
        self.assertIn('PROTECTED',done['error']);self.assertEqual(self.key_requests,before)

    def test_manifest_cannot_send_cookies_to_unobserved_private_media_origin(self):
        s,info=self.media_session();before=self.unexpected_media_requests
        for _ in range(40):
            info=self.call('media_streams',s)
            if any('/unobserved.m3u8' in v['url'] for v in info['streams']):break
            time.sleep(.05)
        stream=next(v for v in info['streams'] if '/unobserved.m3u8' in v['url'])
        capture=self.call('download_stream',s,request_id='private-origin',stream_id=stream['stream_id'])
        done=self.wait_download(s,capture['download_id'])
        self.assertEqual(done['state'],'failed',done)
        self.assertEqual(done['error'],'MEDIA_PRIVATE_ORIGIN_NOT_OBSERVED')
        self.assertEqual(self.unexpected_media_requests,before)

    def prepared(self,kind,source,request_id):
        meta=Artifacts(self.home).prepare(kind,str(source),request_id)
        folder,meta=Artifacts(self.home).load(meta['artifact_id'])
        return {'artifact_id':meta['artifact_id'],'addon':{'path':str(folder/'payload'),'meta':meta}}

    def test_selected_extension_load_popup_isolation_and_unload(self):
        root=self.base/'synthetic-extension';root.mkdir(exist_ok=True)
        (root/'manifest.json').write_text(json.dumps({'manifest_version':3,'name':'Owned extension fixture','version':'1.0','permissions':['storage'],'content_scripts':[{'matches':['http://127.0.0.1/*'],'js':['run.js']}],'action':{'default_popup':'popup.html'}}))
        # A document_idle extension can become ready after navigation returns.
        # Make that ordering explicit rather than depending on browser scheduling.
        (root/'run.js').write_text('setTimeout(()=>{document.documentElement.dataset.fixtureExtension="loaded";},250);')
        (root/'popup.html').write_text('<html><body>Owned popup fixture</body></html>')
        artifact=self.prepared('extension',root,'extension-prepare')
        normal=self.session();self.navigate(normal)
        with self.assertRaisesRegex(ValueError,'EXTENSION_SESSION_REQUIRED'):self.call('load_extension',normal,request_id='no-extension-mode',**artifact)
        first=self.session(enable_extensions=True);other=self.session(enable_extensions=True)
        loaded=self.call('load_extension',first,request_id='load',**artifact)
        self.assertEqual(self.call('load_extension',first,request_id='load',**artifact)['extension_id'],loaded['extension_id'])
        self.navigate(first);self.navigate(other)
        ready = self.call('evaluate',first,request_id='verify-extension',expression='''new Promise((resolve,reject)=>{
            const deadline=performance.now()+5000;
            function check(){
                if(document.documentElement.dataset.fixtureExtension==='loaded')return resolve('loaded');
                if(performance.now()>=deadline)return reject(new Error('Fixture extension did not become ready'));
                setTimeout(check,25);
            }
            check();
        })''')
        self.assertEqual(ready.get('value'),'loaded',ready)
        self.assertIsNone(self.call('evaluate',other,request_id='verify-isolation',expression='document.documentElement.dataset.fixtureExtension??null')['value'])
        self.assertTrue(self.call('list_addons',first)['extensions'][0]['enabled'])
        self.call('open_extension',first,request_id='popup',extension_id=loaded['extension_id'],view='popup')
        self.assertIn('Owned popup fixture',self.call('evaluate',first,request_id='popup-text',expression='document.body.innerText')['value'])
        self.call('unload_extension',first,request_id='unload',extension_id=loaded['extension_id'])
        self.assertEqual(self.call('list_addons',first)['extensions'],[])
        self.assertEqual(self.call('evaluate',other,request_id='other-still-alive',expression='1+2')['value'],3)

    def test_userscript_runs_only_in_owned_matching_pages_and_removal_stops_future_runs(self):
        source=self.base/'fixture.user.js'
        source.write_text('// ==UserScript==\n// @name Owned DOM fixture\n// @match '+self.url+'/*\n// @grant GM_addStyle\n// @run-at document-end\n// ==/UserScript==\ndocument.documentElement.dataset.scriptRuns=String(Number(document.documentElement.dataset.scriptRuns||0)+1);GM_addStyle("body{--fixture-color:7}");')
        artifact=self.prepared('userscript',source,'script-prepare')
        first=self.session();other=self.session();self.navigate(first);self.navigate(other)
        self.call('load_userscript',first,request_id='load',**artifact)
        self.call('load_userscript',first,request_id='load',**artifact)
        self.assertEqual(self.call('evaluate',first,request_id='count',expression='document.documentElement.dataset.scriptRuns')['value'],'1')
        self.assertIsNone(self.call('evaluate',other,request_id='other-count',expression='document.documentElement.dataset.scriptRuns??null')['value'])
        self.call('action',first,request_id='reload-script',action='navigate',url=self.url)
        self.assertEqual(self.call('evaluate',first,request_id='new-document',expression='document.documentElement.dataset.scriptRuns')['value'],'1')
        self.call('remove_userscript',first,request_id='remove',artifact_id=artifact['artifact_id'])
        self.call('action',first,request_id='after-removal',action='navigate',url=self.url)
        self.assertIsNone(self.call('evaluate',first,request_id='stopped',expression='document.documentElement.dataset.scriptRuns??null')['value'])

    def test_userscript_unsupported_dependencies_do_not_execute_and_plain_js_needs_scope(self):
        source=self.base/'unsupported.user.js';source.write_text('// ==UserScript==\n// @name Unsupported\n// @match '+self.url+'/*\n// @grant GM_xmlhttpRequest\n// ==/UserScript==\ndocument.body.dataset.unsupported="ran";')
        first=self.session();self.navigate(first)
        with self.assertRaisesRegex(ValueError,'USERSCRIPT_MANAGER_REQUIRED'):self.call('load_userscript',first,request_id='unsupported',**self.prepared('userscript',source,'unsupported-prepare'))
        raw=self.base/'plain.js';raw.write_text('document.body.dataset.plain="ran";')
        artifact=self.prepared('userscript',raw,'plain-prepare')
        with self.assertRaisesRegex(ValueError,'USERSCRIPT_MANAGER_REQUIRED'):self.call('load_userscript',first,request_id='no-scope',**artifact)
        self.call('load_userscript',first,request_id='scoped',matches=[self.url+'/*'],**artifact)
        self.assertEqual(self.call('evaluate',first,request_id='plain-result',expression='document.body.dataset.plain')['value'],'ran')


if __name__ == '__main__':unittest.main()
