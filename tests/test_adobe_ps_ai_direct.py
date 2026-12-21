"""Exercise the actual offline Adobe PS/AI payloads against synthetic peers."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def disposable_env(home):
    env = dict(os.environ)
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "CODEX_HOME", "TOOLBOX_HOME", "TEMP", "TMP"):
        env[name] = str(home)
    env["PYTHONUTF8"] = "1"
    return env


class OfflinePayloadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.env = disposable_env(self.home)

    def extract(self, name):
        dest = self.home / name
        with zipfile.ZipFile(ROOT / "plugins" / f"adobe-{name}" / "vendor" / "runtime.zip") as archive:
            archive.extractall(dest)
        return dest

    def run_node(self, cwd, script):
        node = shutil.which("node")
        if not node:
            self.skipTest("Existing Node executable required")
        process = subprocess.run([node, "-e", script], cwd=cwd, env=self.env,
                                 text=True, encoding="utf-8", errors="replace",
                                 capture_output=True, creationflags=FLAGS, timeout=60)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertIn("verified", process.stdout)

    def test_photoshop_packed_uxp_ipc_and_tool_registry(self):
        runtime = self.extract("photoshop")
        manifest = json.loads((runtime / "photoshop-uxp/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifestVersion"], 5)
        self.assertTrue(manifest["requiredPermissions"]["ipc"]["enablePluginCommunication"])
        self.assertEqual(manifest["requiredPermissions"]["localFileSystem"], "request")
        self.run_node(runtime, r"""
const assert = require('node:assert/strict');
const path = require('node:path');
const Module = require('node:module');
let invocations=0, shows=0, mode='resolve', showMode='resolve';
const vendor={id:'mock.vendor',enabled:true,
  manifest:{commands:[{commandId:'doThing'}],panels:[{panelId:'myPanel'}]},
  invokeCommand(id,payload) {
    invocations++;assert.equal(id,'doThing');assert.equal(payload.title,'中文');
    if(mode==='reject') return Promise.reject(new Error('busy'));
    if(mode==='never') return new Promise(()=>{});
    return Promise.resolve();
  }, showPanel(id){shows++;assert.equal(id,'myPanel');if(showMode==='denied')return 'Adobe host refused to show the panel';return Promise.resolve();}};
let manager={plugins:[vendor,{id:'disabled',enabled:false,manifest:{commands:[{commandId:'doThing'}]}}]};
const load=Module._load;
Module._load=function(name,...args){if(name==='uxp') return {pluginManager:manager};return load.call(this,name,...args);};
(async()=>{
 const api=require(path.resolve('photoshop-uxp/dist/dom/plugin-ipc.js'));
 const list=await api.uxpPlugins({});
 assert.deepEqual(list.plugins[0].commands,['doThing']);
 assert.deepEqual(list.plugins[0].panels,['myPanel']);
 let req={pluginId:'mock.vendor',entrypointId:'doThing',requestId:'request-1',data:{title:'中文'}};
 let result=await api.uxpDispatch(req,'command');
 assert.equal(result.status,'dispatched');assert.equal(result.businessVerified,false);
 assert.equal((await api.uxpDispatch(req,'command')).status,'dispatched');assert.equal(invocations,1);
 await assert.rejects(api.uxpDispatch({...req,entrypointId:'foo'},'command'));
 await assert.rejects(api.uxpDispatch({...req,requestId:'missing-id',entrypointId:'missing'},'command'));
 await assert.rejects(api.uxpDispatch({...req,requestId:'disabled-id',pluginId:'disabled'},'command'));
 assert.equal(invocations,1);assert.equal(shows,0);
 await assert.rejects(api.uxpDispatch({pluginId:'mock.vendor',requestId:'p1',entrypointId:'myPanel'},'panel'));
 assert.equal((await api.uxpDispatch({pluginId:'mock.vendor',requestId:'p1',entrypointId:'myPanel',show:true},'panel')).status,'dispatched');
 assert.equal(shows,1);
 showMode='denied';
 const deniedPanel={pluginId:'mock.vendor',requestId:'p-denied',entrypointId:'myPanel',show:true};
 const denied=await api.uxpDispatch(deniedPanel,'panel');
 assert.equal(denied.status,'unknown');assert.equal(denied.businessVerified,false);
 assert.match(denied.detail,/rejection/);
 assert.equal((await api.uxpStatus({requestId:'p-denied'})).receipt.status,'unknown');
 assert.equal((await api.uxpDispatch(deniedPanel,'panel')).status,'unknown');
 assert.equal(shows,2);
 mode='reject';req={...req,requestId:'request-2'};
 assert.equal((await api.uxpDispatch(req,'command')).status,'unknown');
 assert.equal((await api.uxpStatus({requestId:'request-2'})).receipt.status,'unknown');
 assert.equal((await api.uxpDispatch(req,'command')).status,'unknown');assert.equal(invocations,2);
 mode='never';req={...req,requestId:'request-3'};
 const first=api.uxpDispatch(req,'command',10);
 const second=api.uxpDispatch(req,'command',10);
 assert.equal((await api.uxpStatus({requestId:'request-3'})).receipt.status,'pending');
 assert.equal((await first).status,'unknown');assert.equal((await second).status,'unknown');
 assert.equal(invocations,3);assert.equal((await api.uxpStatus({requestId:'absent'})).receipt,null);
 manager.plugins=undefined;await assert.rejects(api.uxpPlugins({}));
 const tools=await import('@photoshop-mcp/photoshop-tools');
 const names=[], commands=[];
 tools.registerPhotoshopTools({register(t){names.push(t.name);}}, {});
 tools.registerPhotoshopCommands({register(name){commands.push(name);}});
 for(const name of ['list','invoke','show','status']) assert(names.includes('photoshop.uxp_plugin.'+name));
 for(const name of ['LIST','INVOKE','SHOW','STATUS']) assert(commands.includes('UXP_PLUGIN_'+name));
 console.log('verified PS UXP direct receipts and production MCP registration');
})().catch(e=>{console.error(e);process.exitCode=1;});
""")

    @unittest.skipUnless(sys.platform == "win32" and sys.version_info[:2] == (3, 12),
                         "Bundled Illustrator wheelhouse targets Windows CPython 3.12")
    def test_illustrator_packed_wheel_protocol_and_registry(self):
        runtime = self.extract("illustrator")
        deps = self.home / "dependencies"
        for wheel in (runtime / "wheels").glob("*.whl"):
            with zipfile.ZipFile(wheel) as archive:
                archive.extractall(deps)
        self.env["PYTHONPATH"] = str(deps)
        manifest = self.home / "plugin-interfaces.json"
        registry = {"adapters": [{
            "kind": "cep_event", "extensionId": "mock.vendor", "operation": "sample",
            "requestEvent": "vendor.mock.request", "responseEvent": "vendor.mock.response",
            "documentation": "https://example.invalid/vendor-protocol",
            "inputSchema": {"type":"object","properties":{"title":{"type":"string"}},
                            "required":["title"],"additionalProperties":False},
            "resultSchema": {"type":"object","required":["receipt"],"properties":{"receipt":{"type":"boolean"}}},
        },{
            "kind":"native_message","operation":"native-test","pluginName":"Vendor Native",
            "selector":"getValue","documentation":"https://example.invalid/vendor-native",
            "inputSchema":{"type":"string","maxLength":100}
        }]}
        manifest.write_text(json.dumps(registry), encoding="utf-8")
        self.env["ILLUSTRATOR_MCP_PLUGIN_INTERFACES"] = str(manifest)
        process = subprocess.run([sys.executable, "-B", "-c", r"""
import asyncio,json,site,os
site.addsitedir(os.environ["PYTHONPATH"])
from unittest.mock import patch
from illustrator_mcp.server import mcp
from illustrator_mcp.tools import plugin_interfaces as plugins
from illustrator_mcp.operations import get
from illustrator_mcp.execution import get_coordinator
from illustrator_mcp.websocket_bridge import WebSocketBridge
from illustrator_mcp.types import CommandMetadata
from illustrator_mcp.results import CanonicalResult,ToolOutcome
from types import SimpleNamespace
async def check_bridge():
    bridge=WebSocketBridge(port=38192)
    bridge.loop=asyncio.get_running_loop()
    frames=[]
    async def fake_send(serialized):
        frame=json.loads(serialized);frames.append(frame)
        if frame.get("type")=="completion_ack":
            return
        assert "script" not in frame and "transport" not in frame
        assert frame["cepPlugin"]=={"action":"list"}
        await bridge._handle_message(json.dumps({"id":frame["id"],"requestToken":frame["requestToken"],
            "jobId":frame["jobId"],"connectionGeneration":frame["connectionGeneration"],"type":"complete",
            "result":{"status":"listed","extensions":["mock.vendor"]},"evaluationRevision":0,
            "evaluationEvidence":{"version":1,"panelSession":"test-panel","kind":"callback",
                                  "originalCallback":True,"outstandingTransport":[]}}))
    bridge.server=SimpleNamespace(is_connected=lambda: True,send=fake_send,endpoint="ws://127.0.0.1:38192")
    bridge._handle_heartbeat({"capabilities":["file-handoff-v1","panel_control_status_v1","execution_evidence_v1",
        "illustrator-cep-plugin-v1"],"panelSession":"test-panel","busy":False})
    answer=await bridge.execute_script_async("",timeout=1,command=CommandMetadata("cep_plugin",params={"action":"list"}))
    assert answer.get("result",{}).get("status")=="listed",answer
    assert [frame.get("type") for frame in frames]==[None,"completion_ack"],frames
    assert bridge.registry.pending_count==0
    bridge._plugin_capable=False
    rejected=await bridge.execute_script_async("",timeout=1,command=CommandMetadata("cep_plugin",params={"action":"list"}))
    assert rejected.get("dispatched") is False and len(frames)==2,rejected
class MockGateway:
    def __init__(self): self.calls=[]; self.reply="success"
    async def call_cep_plugin(self, request, *, timeout):
        self.calls.append(request)
        assert "script" not in request and request["requestEvent"]=="vendor.mock.request"
        if self.reply=="unknown": return {"execution":"unknown","error":"timeout"}
        if self.reply=="invalid": return {"result":{"status":"acknowledged","result":{"receipt":"wrong"}}}
        return {"result":{"status":"acknowledged","extensionId":"mock.vendor","result":{"receipt":True}}}
async def main():
    tools={x.name for x in await mcp.list_tools()}
    assert {"illustrator_plugin_list","illustrator_plugin_show","illustrator_plugin_invoke","illustrator_plugin_send_script_message"} <= tools
    await check_bridge()
    target=MockGateway()
    async def fake_raw(guarded):
        assert "app.sendScriptMessage" in guarded.script and guarded.params=={"pluginName":"Vendor Native","selector":"getValue","input":"safe-input"}
        return ToolOutcome(result=CanonicalResult(tool="illustrator_execute_script",execution="succeeded",data={"result":"reply"}))
    native=get("illustrator_plugin_send_script_message").fn
    with patch("illustrator_mcp.operations.get",return_value=SimpleNamespace(fn=fake_raw)):
        value=await native(plugins.NativeInput(operation="native-test",input="safe-input",jobId="native-job-1"))
        assert value.result.data["transport"]=="extendscript_sendScriptMessage" and value.result.data["businessVerified"] is False
    fn=get("illustrator_plugin_invoke").fn
    with patch.object(plugins,"current_gateway",return_value=target):
        params=plugins.InvokeInput(operation="sample", payload={"title":"中文"}, jobId="sample-job-1")
        result=await fn(params)
        assert result.result.execution=="succeeded", result
        duplicate=await fn(params)
        assert duplicate.result.execution=="succeeded", duplicate
        assert len(target.calls)==1
        unsupported=await fn(plugins.InvokeInput(operation="ui-only",payload={},jobId="sample-job-2"))
        assert unsupported.result.execution=="failed"
        invalid=await fn(plugins.InvokeInput(operation="sample",payload={"title":2},jobId="sample-job-3"))
        assert invalid.result.execution=="failed"
        assert len(target.calls)==1
        target.reply="unknown"
        params=plugins.InvokeInput(operation="sample",payload={"title":"中文"},jobId="sample-job-4")
        timed=await fn(params); assert timed.result.execution=="unknown", timed
        repeated=await fn(params); assert repeated.result.execution=="unknown", repeated
        assert len(target.calls)==2, target.calls
        assert get_coordinator().get("sample-job-4") is not None
    print("verified Illustrator wheel operations, mock vendor dispatch, repeat and timeout")
asyncio.run(main())
"""], cwd=self.home, env=self.env, text=True, encoding="utf-8", errors="replace",
                                 capture_output=True, creationflags=FLAGS, timeout=60)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertIn("verified", process.stdout)

    def test_illustrator_packed_panel_direct_branch(self):
        runtime = self.extract("illustrator")
        self.run_node(runtime, r"""
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
(async()=>{
 const sent=[],events=[],opens=[],evals=[],listeners=new Map();
 let mode='success',socket,dispose;
 const context={console,setTimeout,clearTimeout,setInterval,clearInterval,performance,URL,
   document:{createElement(){return {relList:{supports:()=>true},style:{},setAttribute(){}}}},
   navigator:{userAgent:''},getSelection(){return null},
   addEventListener(name,fn){if(name==='unload')dispose=fn;},removeEventListener(){},
   cep_node:{require:n=>n==='fs'?{readFileSync(){let e=new Error();e.code='ENOENT';throw e;}}:
       {isAbsolute:()=>true,join:(a,b)=>a+'/'+b}},
   __adobe_cep__:{
     getSystemPath:()=>'/fixture',getHostEnvironment:()=>JSON.stringify({appId:'ILST'}),
     getExtensionId:()=> 'com.illustrator.mcp',
     getExtensions:()=>JSON.stringify([{id:'com.illustrator.mcp'},{id:'mock.vendor'}]),
     requestOpenExtension:(id,p)=>opens.push([id,p]),
     evalScript:(code,cb)=>{evals.push(code);cb('{"result":"legacy"}')},
     addEventListener:(name,fn)=>{if(!listeners.has(name))listeners.set(name,new Set());listeners.get(name).add(fn);},
     removeEventListener:(name,fn)=>listeners.get(name)?.delete(fn),
     dispatchEvent:event=>{
       events.push(event);const payload=JSON.parse(event.data);
       const reply={type:'vendor.mock.response',appId:'ILST',extensionId:'mock.vendor',
          data:JSON.stringify({requestId:payload.requestId,extensionId:'mock.vendor',ok:mode!=='failure',
            result:{receipt:true},error:'rejected by vendor'})};
       if(mode==='timeout')return;
       listeners.get(reply.type)?.forEach(fn=>fn({...reply,extensionId:'wrong.source'}));
       listeners.get(reply.type)?.forEach(fn=>fn(reply));
     }
   },
   WebSocket:class{
     constructor(){socket=this;this.readyState=0;setTimeout(()=>{this.readyState=1;this.onopen();},0);}
     send(value){sent.push(JSON.parse(value));}
     close(){this.readyState=3;this.onclose?.({code:1000});}
   }
 };
 context.window=context;context.self=context;vm.createContext(context);
 vm.runInContext(fs.readFileSync('panel/dist/CSInterface.js','utf8'),context);
 const compiled=fs.readFileSync('panel/dist/assets/index.js','utf8');
 // Leave all packed JavaScript, including the real PanelSession instantiation and
 // its connection hooks, intact. Omit only the final React DOM render call.
 const mount=compiled.lastIndexOf('.createRoot(document.getElementById("root")).render(');
 assert(mount>0);
 const begin=compiled.lastIndexOf(';',mount)+1;
 assert(begin>0&&/^\w+$/.test(compiled.slice(begin,mount)));
 try {
   vm.runInContext(compiled.slice(0,begin),context);
   await new Promise(r=>setTimeout(r,20));
   assert(sent.some(x=>x.capabilities?.includes('illustrator-cep-plugin-v1')));
   async function request(id,cepPlugin,script){
    const token='test-request-'+String(id);
    socket.onmessage({data:JSON.stringify({id,requestToken:token,jobId:'test-'+id,
      connectionGeneration:1,executionEvidenceVersion:1,...(cepPlugin?{cepPlugin}:{script})})});
    for(let i=0;i<200&&!sent.some(x=>x.type==='complete'&&x.id===id);i++)await new Promise(r=>setTimeout(r,5));
    const result=sent.find(x=>x.type==='complete'&&x.id===id);
    assert(result,'Expected completion '+id);
    socket.onmessage({data:JSON.stringify({type:'completion_ack',requestToken:token,evaluationRevision:0})});
    return result;
   }
   let result=await request(1,{action:'list'});
   assert.deepEqual(result.result.extensions,['mock.vendor']);
   result=await request(2,{action:'show',extensionId:'mock.vendor',show:true});
   assert.equal(result.result.status,'dispatched');
   const event={action:'event',extensionId:'mock.vendor',requestEvent:'vendor.mock.request',
     responseEvent:'vendor.mock.response',payload:{title:'中文'},timeoutMs:100};
   result=await request(3,event);assert.equal(result.result.status,'acknowledged');
   assert.equal(result.result.result.receipt,true);
   mode='failure';result=await request(4,event);assert.equal(result.result.status,'failed');
   mode='timeout';result=await request(5,event);assert.equal(result.execution,'unknown');
   assert.equal(events.length,3);assert.equal(opens.length,1);assert.equal(evals.length,0);
   assert.equal(events[0].scope,'APPLICATION');assert.equal(JSON.parse(events[0].data).payload.title,'中文');
   result=await request(6,null,'synthetic script');assert.equal(result.result,'legacy');
   assert.equal(evals.length,1);
   console.log('verified actual packed Illustrator panel CEP list/show/events/timeout and legacy script branch');
 }finally{dispose?.();}
})().catch(e=>{console.error(e);process.exitCode=1;});
""")


if __name__ == "__main__":
    unittest.main()
