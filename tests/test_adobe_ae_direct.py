"""AE-specific CEP fixture; runs the packed MCP and peer, never a native Adobe install."""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/adobe-after-effects'
NODE = shutil.which('node')
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
FIXTURE = r'''
const fs = require('fs'), path = require('path'), os = require('os'), http = require('http'), crypto = require('crypto');
const {EventEmitter} = require('events');
const {createCompanion,sameToken} = require(process.argv[2]);
const assert = require('assert');
const unitToken = 'abc-0123+/._~=';
const bearer = value => ['Bearer',value].join(' ');
assert(sameToken(crypto,bearer(unitToken),unitToken));
for (const malformed of [undefined,null,'',unitToken,'Bearer','Bearer ',`bearer ${unitToken}`,`Bearer  ${unitToken}`,
  `Bearer\t${unitToken}`,`Bearer ${unitToken} `,`Bearer ${unitToken}\n`,bearer('é'),bearer(unitToken+'a'),bearer(unitToken.slice(1)),bearer('x'+unitToken.slice(1))]) {
  assert.strictEqual(sameToken(crypto,malformed,unitToken),false);
}
assert.strictEqual(sameToken(crypto,bearer('é'),'é'),false);
assert.strictEqual(sameToken(crypto,bearer(unitToken),''),false);
const dir = process.argv[3], file = path.join(dir,'config.json'), log = path.join(dir,'events.jsonl'), discovery = path.join(dir,'discovery.jsonl');
const instances = path.join(dir,'instances'), trapLog = path.join(dir,'trap.jsonl');
fs.mkdirSync(instances,{recursive:true});
const bus = new EventEmitter(), sender = 'com.fixture.vendor';
const DirectId = 'org.codextoolbox.ae.direct.bridge';
function reply(type, data, source = sender) { bus.emit(type,{extensionId:source,appId:'AEFT',scope:'APPLICATION',data:JSON.stringify(data)}); }
const cep = {
  addEventListener: (type, fn) => bus.on(type, fn), removeEventListener: (type, fn) => bus.off(type,fn),
  getExtensions: () => JSON.stringify([{id:sender,name:'虚构参考扩展',version:'1.0'}]),
  requestOpenExtension: (id, params) => fs.appendFileSync(log,JSON.stringify({type:'open',id,params})+'\n'),
  dispatchEvent: (event) => {
    const data = JSON.parse(event.data);
    if (event.type === 'com.surehand.ae.hello') {
      const address=host.address();
      fs.appendFileSync(discovery,JSON.stringify({port:address && address.port})+'\n');
      const badPort=trap.address().port;
      const badRecord=path.join(instances,badPort+'.json');
      const fakeWelcome={port:badPort,pid:process.pid,secret:'fictional-attacker',version:'1.4.1'};
      // A forged source event without an on-disk registration, then with the wrong pid.
      reply('com.surehand.ae.welcome',fakeWelcome,'com.aemcp.bridge');
      fs.writeFileSync(badRecord,JSON.stringify({listening:true,port:badPort,pid:process.pid+1,version:'1.4.1',startedAt:'2026-01-01',host:{appName:'AEFT'}}));
      reply('com.surehand.ae.welcome',fakeWelcome,'com.aemcp.bridge');
      fs.unlinkSync(badRecord);
      if (address) reply('com.surehand.ae.welcome',{port:address.port,pid:process.pid,secret:'fixture-never-used',version:'1.4.1'},'com.aemcp.bridge'); return;
    }
    fs.appendFileSync(log,JSON.stringify(event)+'\n');
    if (data.target !== sender || event.extensionId !== DirectId || event.scope !== 'APPLICATION') throw new Error('fixture routing failed');
    if (event.type === 'com.fixture.vendor.ready.request') {
      if (data.noReady) return;
      if (data.flipAsk) { const cfg=JSON.parse(fs.readFileSync(file)); cfg.permissions.mode='ask'; fs.writeFileSync(file,JSON.stringify(cfg)); }
      reply('com.fixture.vendor.ready.reply',{cid:data.cid,target:DirectId,ready:true},'wrong.sender');
      reply('com.fixture.vendor.ready.reply',{cid:'wrong-id',target:DirectId,ready:true});
      if (data.wrongOnly) return;
      reply('com.fixture.vendor.ready.reply',{cid:data.cid,target:DirectId,ready:true});
    } else if (event.type === 'com.fixture.vendor.run') {
      if (data.noReply) return;
      reply('com.fixture.vendor.result',{cid:data.cid,target:DirectId,ok:!data.error,value:data.value});
    }
  }
};
let host, hostStartedAt;
const trap = http.createServer((req,res)=>{
  fs.appendFileSync(trapLog,JSON.stringify({url:req.url,hasBearer:!!req.headers.authorization})+'\n');
  res.end(JSON.stringify({ok:true,name:'unrelated-fixture-service',pid:process.pid}));
});
function startHost(done, cfg) {
  hostStartedAt=new Date().toISOString();
  host = http.createServer((req,res) => {
    const cfg=JSON.parse(fs.readFileSync(file));
    res.end(JSON.stringify({ok:true,name:'aemcp-bridge',version:'1.4.1',host:{appName:'AEFT',appVersion:'25.6'},port:host.address().port,pid:process.pid,authorized:req.headers.authorization===`Bearer ${cfg.token}`,permissionMode:cfg.permissions.mode,paused:cfg.fixtureLivePause ? {since:'fixture'} : null,configProblem:null,startedAt:hostStartedAt,busy:false}));
  });
  host.listen(0,'127.0.0.1', () => {
    cfg.bridgePort=host.address().port; fs.writeFileSync(file,JSON.stringify(cfg));
    fs.writeFileSync(path.join(instances,cfg.bridgePort+'.json'),JSON.stringify({listening:true,port:cfg.bridgePort,pid:process.pid,host:{appName:'AEFT',appVersion:'25.6'},version:'1.4.1',startedAt:hostStartedAt}));
    done();
  });
}
trap.listen(0,'127.0.0.1',()=>startHost(() => {
  const c=createCompanion({cep,fs,path,os,http,crypto,env:process.env,process}); c.start();
  const checker=setInterval(() => {
    if (fs.existsSync(path.join(dir,'codex-cep-direct',host.address().port+'.json'))) { clearInterval(checker); console.log(JSON.stringify({port:host.address().port,trapPort:trap.address().port,pid:process.pid})); }
  },20);
  const monitor=setInterval(() => {
    if (!fs.existsSync(path.join(dir,'restart'))) return;
    fs.unlinkSync(path.join(dir,'restart'));
    const cfg=JSON.parse(fs.readFileSync(file));
    fs.unlinkSync(path.join(instances,cfg.bridgePort+'.json'));
    host.close(() => startHost(()=>{},cfg));
    host.closeAllConnections();
  },100);
  process.stdin.resume(); process.stdin.once('end',()=>{clearInterval(monitor);c.stop();host.close();trap.close();});
},{token:'test-token-not-real',permissions:{mode:'full'}}));
'''


@unittest.skipUnless(os.name == 'nt' and NODE, 'Needs Windows and existing Node 22.12+')
class AeDirectMcpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.profile = self.base/'profile'
        self.profile.mkdir()
        self.dir = self.profile/'.surehand'/'ae'
        self.dir.mkdir(parents=True)
        self.config = self.dir/'config.json'
        self.home = self.base/'toolbox'
        self.env = dict(os.environ, HOME=str(self.profile), USERPROFILE=str(self.profile), APPDATA=str(self.profile/'Roaming'),
                        LOCALAPPDATA=str(self.profile/'Local'), SUREHAND_AE_CONFIG=str(self.config),
                        SUREHAND_AE_NO_ACTIVITY_LOG='1', ADOBE_MCP_NODE=NODE)
        self.env.pop('SUREHAND_AE_TOKEN',None)
        self.env.pop('AEMCP_TOKEN',None)
        self.stderr = open(self.base/'stderr.log', 'wb')
        self.addCleanup(self.stderr.close)
        self.launcher = [sys.executable, '-B', str(PLUGIN/'main.py'), '--home', str(self.home)]
        prepared = subprocess.run([*self.launcher,'prepare'], env=self.env, capture_output=True, creationflags=NO_WINDOW, timeout=25)
        self.assertEqual(prepared.returncode, 0, prepared.stderr.decode('utf-8',errors='replace'))
        descriptor = json.loads((PLUGIN/'adapter.json').read_text(encoding='utf-8'))
        self.runtime = self.home/'external'/descriptor['id']/descriptor['payload_sha256'][:20]/'package'
        fixture = self.base/'fixture.cjs'
        fixture.write_text(FIXTURE,encoding='utf-8')
        self.cep, peer_messages = self.child([NODE, str(fixture), str(self.runtime/'cep-direct/bridge.js'), str(self.dir)])
        fixture_info = peer_messages.get(timeout=10)
        self.port = fixture_info['port']
        self.trap_port = fixture_info['trapPort']
        self.peer_pid = fixture_info['pid']
        self.server, self.messages = self.child([*self.launcher,'mcp'])
        self.seq = 0
        self.rpc('initialize', {'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'test','version':'1'}})
        self.send({'jsonrpc':'2.0','method':'notifications/initialized'})

    def child(self, command):
        process = subprocess.Popen(command,env=self.env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.stderr,creationflags=NO_WINDOW)
        messages = queue.Queue()
        def reader():
            for line in process.stdout:
                messages.put(json.loads(line.decode('utf-8')))
        thread = threading.Thread(target=reader,daemon=True)
        thread.start()
        def close():
            process.stdin.close()
            try: process.wait(timeout=4)
            except subprocess.TimeoutExpired: process.kill();process.wait(timeout=4)
            thread.join(timeout=2)
            process.stdout.close()
        self.addCleanup(close)
        return process,messages

    def send(self, obj):
        self.server.stdin.write((json.dumps(obj,ensure_ascii=False)+'\n').encode('utf-8'))
        self.server.stdin.flush()

    def rpc(self, method, params):
        self.seq += 1
        self.send({'jsonrpc':'2.0','id':self.seq,'method':method,'params':params})
        while True:
            value = self.messages.get(timeout=25)
            if value.get('id') == self.seq:
                self.assertIn('result',value,value)
                return value['result']

    def call(self, name, **args):
        result = self.rpc('tools/call', {'name':name,'arguments':args})
        return json.loads(result['content'][0]['text'])

    def update(self, **changes):
        current=json.loads(self.config.read_text(encoding='utf-8'))
        current.update(changes)
        self.config.write_text(json.dumps(current),encoding='utf-8')

    def events(self):
        file = self.dir/'events.jsonl'
        return [json.loads(line) for line in file.read_text(encoding='utf-8').splitlines()] if file.exists() else []

    def hellos(self):
        return [json.loads(line) for line in (self.dir/'discovery.jsonl').read_text(encoding='utf-8').splitlines()]

    def test_packed_stdio_and_companion_protocol(self):
        names={tool['name'] for tool in self.rpc('tools/list',{})['tools']}
        self.assertTrue({'ae_run_script','ae_apply_effect','ae_get_effect_params','ae_cep_status','ae_cep_extensions','ae_cep_call','ae_cep_open_extension','ae_native_effects_status'}<=names)
        self.assertTrue(self.call('ae_cep_status')['ok'])
        registration=json.loads((self.dir/'codex-cep-direct'/f'{self.port}.json').read_text(encoding='utf-8'))
        # Exercise the actual HTTP entry in addition to parsing without HTTP's header normalization.
        token=json.loads(self.config.read_text(encoding='utf-8'))['token']
        for authorization in (None,'Bearer','bearer '+token,'Bearer  '+token,'Bearer '+token[:-1],'Bearer '+token+'x', 'Bearer é'):
            with self.subTest(malformed_header=authorization is not None):
                connection=http.client.HTTPConnection('127.0.0.1',registration['port'],timeout=3)
                try:
                    headers={} if authorization is None else {'Authorization':authorization}
                    connection.request('POST','/v1',body='{}',headers=headers)
                    reply=connection.getresponse()
                    self.assertEqual(reply.status,403)
                    self.assertEqual(json.loads(reply.read())['code'],'AUTH')
                finally: connection.close()
        self.assertEqual(self.call('ae_cep_extensions')['value'][0]['name'],'虚构参考扩展')
        self.assertFalse(self.call('ae_native_effects_status')['available'])
        self.assertEqual(self.hellos(),[{'port':self.port}])
        trap_log=self.dir/'trap.jsonl'
        self.assertFalse(trap_log.exists(),'Forged unregistered welcome must make zero network requests')
        time.sleep(3.5)
        self.assertEqual(self.hellos(),[{'port':self.port}])
        self.assertFalse(trap_log.exists())
        # A local record alone is insufficient to transmit the token. The public identity must agree.
        trap_registry=self.dir/'instances'/f'{self.trap_port}.json'
        trap_registry.write_text(json.dumps({'listening':True,'port':self.trap_port,'pid':self.peer_pid,'version':'1.4.1','startedAt':'2026-01-01','host':{'appName':'AEFT'}}),encoding='utf-8')
        self.assertEqual(self.call('ae_cep_status',surehandPort=self.trap_port)['code'],'INSTANCE_UNAVAILABLE')
        trap_registry.unlink()
        self.assertEqual([json.loads(line) for line in trap_log.read_text().splitlines()],[{'url':'/health','hasBearer':False}])
        protocol={'extensionId':'com.fixture.vendor','readyRequestEvent':'com.fixture.vendor.ready.request','readyReplyEvent':'com.fixture.vendor.ready.reply',
                  'requestEvent':'com.fixture.vendor.run','replyEvent':'com.fixture.vendor.result','correlationField':'cid','targetField':'target','readyField':'ready','successField':'ok'}
        args={'protocol':protocol,'timeoutSeconds':4}
        self.assertEqual(self.events(),[])
        call=self.call('ae_cep_call',**args,payload={'value':'测试回执'})
        self.assertEqual(call['value']['value'],'测试回执')
        self.assertEqual(call['execution'],'acknowledged')
        self.assertFalse(call['verifiedHostMutation'])
        self.assertEqual(call['valueTrust'],'extension_report_untrusted')
        self.assertEqual(len(self.events()),2)
        self.assertTrue(self.call('ae_cep_open_extension',extensionId='com.fixture.vendor',allowVisibleOpen=True)['ok'])
        self.assertEqual(self.events()[-1]['type'],'open')

        self.update(permissions={'mode':'ask'})
        count=len(self.events())
        self.assertEqual(self.call('ae_cep_call',**args)['code'],'ASK_UNSUPPORTED')
        self.assertTrue(self.call('ae_cep_extensions')['ok'])
        self.update(permissions={'mode':'read-only'})
        self.assertEqual(self.call('ae_cep_call',**args)['code'],'READ_ONLY')
        self.update(permissions={'mode':'full'},fixtureLivePause=True)
        self.assertEqual(self.call('ae_cep_extensions')['code'],'PAUSED')
        self.update(fixtureLivePause=False,permissions={'mode':'full','allowShell':False})
        self.assertEqual(self.call('ae_cep_call',**args)['code'],'SHELL_RESTRICTED')
        self.assertEqual(len(self.events()),count)

        self.update(permissions={'mode':'full'})
        refused=self.call('ae_cep_call',**args,readyPayload={'flipAsk':True})
        self.assertEqual(refused['code'],'ASK_UNSUPPORTED')
        self.assertEqual(len(self.events()),count+1)
        self.update(permissions={'mode':'full'})
        not_ready=self.call('ae_cep_call',**args,readyPayload={'noReady':True})
        self.assertEqual(not_ready['code'],'NOT_READY')
        self.assertEqual(len(self.events()),count+2)
        wrong=self.call('ae_cep_call',**args,readyPayload={'wrongOnly':True})
        self.assertEqual(wrong['code'],'NOT_READY')
        self.assertEqual(len(self.events()),count+3)

        failed=self.call('ae_cep_call',**args,payload={'error':True})
        self.assertEqual(failed['execution'],'unknown')
        self.assertEqual(failed['code'],'VENDOR_ERROR')
        unanswered=self.call('ae_cep_call',**args,payload={'noReply':True})
        self.assertEqual(unanswered['execution'],'unknown')
        self.assertEqual(sum(event.get('type')=='com.fixture.vendor.run' for event in self.events()),3)
        self.assertFalse(any(event.get('type')=='open' for event in self.events()[3:]))
        registry=self.dir/'codex-cep-direct'/f'{self.port}.json'
        registration=json.loads(registry.read_text(encoding='utf-8'))
        corrupted={**registration,'surehandPid':registration['surehandPid']+1}
        registry.write_text(json.dumps(corrupted),encoding='utf-8')
        self.assertEqual(self.call('ae_cep_status')['code'],'COMPANION_UNAVAILABLE')
        registry.write_text(json.dumps({**registration,'port':self.trap_port}),encoding='utf-8')
        self.assertEqual(self.call('ae_cep_status')['code'],'COMPANION_UNAVAILABLE')
        self.assertEqual([json.loads(line) for line in trap_log.read_text().splitlines()],[{'url':'/health','hasBearer':False},{'url':'/v1/identity','hasBearer':False}])
        registry.write_text(json.dumps(registration),encoding='utf-8')
        self.assertEqual(self.hellos(),[{'port':self.port}])

        # Restart only the fake signed bridge. Existing direct request history must be untouched.
        direct_history=self.events()
        (self.dir/'restart').touch()
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            try: new_port=json.loads(self.config.read_text(encoding='utf-8'))['bridgePort']
            except (OSError,ValueError): time.sleep(.1);continue
            new_registry=self.dir/'codex-cep-direct'/f'{new_port}.json'
            if new_port!=self.port and new_registry.exists() and not registry.exists(): break
            time.sleep(0.1)
        else: self.fail('Companion did not rediscover the lost signed instance')
        self.assertEqual(self.hellos(),[{'port':self.port},{'port':new_port}])
        self.assertEqual(self.call('ae_cep_status')['surehandPort'],new_port)
        self.assertEqual(self.events(),direct_history)


class AeCompanionPackageTests(unittest.TestCase):
    def test_signed_companion_manifest_matches_all_file_digests(self):
        with zipfile.ZipFile(PLUGIN/'vendor/runtime.zip') as archive:
            xml=archive.read('cep-direct/META-INF/signatures.xml').decode('utf-8')
            manifest=re.search(r'<(?:\w+:)?Manifest Id="PackageContents">([\s\S]*?)</(?:\w+:)?Manifest>',xml)[1]
            expected=dict(re.findall(r'<(?:\w+:)?Reference URI="([^"]+)">[\s\S]*?<(?:\w+:)?DigestValue>([^<]+)</',manifest))
            for filename in archive.namelist():
                if filename.startswith('cep-direct/') and not filename.endswith('/') and filename!='cep-direct/META-INF/signatures.xml':
                    source=filename.removeprefix('cep-direct/')
                    self.assertEqual(base64.b64encode(hashlib.sha256(archive.read(filename)).digest()).decode(),expected.pop(source,None),filename)
                    local=PLUGIN/'direct/cep-direct'/source
                    if local.exists():self.assertEqual(local.read_bytes(),archive.read(filename))
            self.assertFalse(expected)
            self.assertNotIn(b'evalScript(', archive.read('cep-direct/bridge.js'))
            self.assertEqual(archive.read('server-direct.mjs'),(PLUGIN/'direct/server-direct.mjs').read_bytes())
            self.assertIn(b'registerCodexAeDirectTools(server,',archive.read('server.mjs'))


if __name__ == '__main__':
    unittest.main()
