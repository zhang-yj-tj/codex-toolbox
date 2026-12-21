"""Exercise the published Animate and Premiere stdio runtimes with synthetic CEP endpoints."""
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
HIDDEN = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

# Both fixtures use the actual packaged panel modules and automate only synthetic local files.
ANIMATE_PANEL = r"""
const fs=require('fs'),path=require('path'),vm=require('vm'),url=require('url');
const root=process.argv[2],dir=process.argv[3],log=process.argv[4];
const context={module:{exports:{}},setTimeout,clearTimeout,setInterval,clearInterval};
vm.runInNewContext(fs.readFileSync(path.join(root,'panel/client/js/direct.js'),'utf8'),context);
const api=context.module.exports;
const fakeFS={
 readFile:p=>{try{return {err:0,data:fs.readFileSync(p,'utf8')}}catch{return {err:1}}},
 writeFile:(p,s)=>{try{fs.writeFileSync(p,s); return {err:0}}catch{return {err:1}}},
 rename:(a,b)=>{try{fs.renameSync(a,b);return {err:0}}catch{return {err:1}}},
 readdir:p=>({err:0,data:fs.readdirSync(p)}),
 stat:p=>({err:fs.existsSync(p)?0:1})
};
let handlers={};const eventId='com.fixture.vendor', ext='com.fixture.bridge';
const record=data=>fs.appendFileSync(log,JSON.stringify(data)+'\n');
const cs={
 getExtensions:()=>[{id:eventId,name:'厂商面板',windowType:'Panel'}],
 requestOpenExtension:(id)=>record({opened:id}),
 getApplicationID:()=> 'FLPR',getExtensionID:()=>ext,
 addEventListener:(name,fn)=>{handlers[name]=fn},
 removeEventListener:(name,fn)=>{if(handlers[name]===fn)delete handlers[name]},
 dispatchEvent:e=>{
  const body=JSON.parse(e.data);record({event:e.type,scope:e.scope,sender:e.extensionId,action:body.action,id:body.id});
  const reply=handlers['fixture.response'];
  if(!reply || body.action==='timeout')return;
  reply({extensionId:eventId,data:JSON.stringify({id:'unrelated',ok:true})});
  reply({extensionId:eventId,data:JSON.stringify({id:body.id,ok:body.action==='malformed'?'yes':body.action!=='failure',echo:body.args})});
 },
 evalScript:(code,cb)=>{
   record({host_script:code});
   const legacy={name:'旧面板',call:(fn,...args)=>fn+':'+args.join(',')};
   const fl={swfPanels:[legacy],getSwfPanel:(name,show)=>name===legacy.name&&!show?legacy:null,runScript:(uri,fn,...args)=>fn+':'+args.join(',')};
   cb(vm.runInNewContext(code,{fl}));
 }
};
function CSEvent(type,scope,appId,extensionId){Object.assign(this,{type,scope,appId,extensionId})}
api.start(cs,CSEvent,fakeFS,dir,p=>url.pathToFileURL(p).href);
"""

PREMIERE_PANEL = r"""
const fs=require('fs'),path=require('path');
const root=process.argv[2],dir=process.argv[3],log=process.argv[4],bundle=process.argv[5];
const api=require(path.join(root,'cep-plugin/panel-commands.cjs')), ea=require(path.join(root,'cep-plugin/extension-actions.cjs'));
const id='com.fixture.premiere',events=ea.EVT;
const listeners={}; const record=x=>fs.appendFileSync(log,JSON.stringify(x)+'\n');
function emit(type,body){for(const fn of listeners[type]||[])fn({data:JSON.stringify(body)});}
const cep={
 getExtensions:()=>JSON.stringify([{id,basePath:bundle,name:'Fixture',windowType:'Panel'}]),
 requestOpenExtension:id=>record({opened:id}),
 getHostEnvironment:()=>JSON.stringify({appId:'PPRO'}),
 getExtensionId:()=> 'fixture.bridge',
 addEventListener:(type,fn)=>{(listeners[type]??=[]).push(fn)},
 removeEventListener:(type,fn)=>{listeners[type]=(listeners[type]||[]).filter(x=>x!==fn)},
 dispatchEvent:event=>{
  const m=JSON.parse(event.data);
  if(event.type===events.ping){emit(events.pong,{v:1,id:m.id,product:'fixture',ready:true});return;}
  record({event:event.type,scope:event.scope,action:m.action,id:m.id});
  if(m.action==='timeout'||m.action==='silent_read')return;
  if(m.action==='failure'){emit(events.ack,{v:1,id:m.id,product:m.product,accepted:false,error:{code:'refused'}});return;}
  const message={v:1,id:m.id,product:m.product,ok:m.action==='malformed'?'yes':true,wrote:true,result:{echo:m.args}};
  emit(events.response,{...message,id:'unrelated'}); emit(events.response,message);
 }
};
let running=false;
setInterval(async()=>{
 if(running)return;
 for(const name of fs.readdirSync(dir)){
  if(!/^cmd_.+\.jsx$/.test(name))continue;
  const current=path.join(dir,name),claim=current+'.fixture';let script;
  try{fs.renameSync(current,claim);script=fs.readFileSync(claim,'utf8');fs.unlinkSync(claim)}catch{continue}
  running=true;
  let result;
  if(api.isPanelCommand(script)){
    record({panel_command:JSON.parse(script.slice(api.MARKER.length)).action});
    result=await api.run(script,cep,{fs,path});
  }
  else{record({script});result={success:false,error:'Unexpected ExtendScript in CEP-only fixture'};}
  fs.writeFileSync(path.join(dir,name.replace(/^cmd_/,'res_').replace(/\.jsx$/,'.json')),JSON.stringify(result));
  running=false;break;
 }
},30);
"""


class Stdio:
    def __init__(self, entry, cwd, env, preload=None):
        self.messages = queue.Queue()
        self.id = 0
        self.process = subprocess.Popen(
            [NODE, *(["--require", str(preload)] if preload else []), str(entry)], cwd=cwd, env=env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=HIDDEN,
        )

        def read():
            for line in self.process.stdout:
                try:
                    self.messages.put(json.loads(line.decode("utf-8")))
                except (ValueError, UnicodeError):
                    self.messages.put({"invalid_line": line.hex()})

        threading.Thread(target=read, daemon=True).start()
        self.rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                 "clientInfo": {"name": "direct-fixture", "version": "1"}})
        self.write({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def write(self, value):
        self.process.stdin.write((json.dumps(value, ensure_ascii=False) + "\n").encode("utf-8"))
        self.process.stdin.flush()

    def rpc(self, method, params=None):
        self.id += 1
        current = self.id
        self.write({"jsonrpc": "2.0", "id": current, "method": method, "params": params or {}})
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            try:
                message = self.messages.get(timeout=1)
            except queue.Empty:
                if self.process.poll() is not None:
                    raise AssertionError(self.process.stderr.read().decode("utf-8", errors="replace"))
                continue
            if message.get("id") == current:
                if "error" in message:
                    raise AssertionError(message["error"])
                return message["result"]
            if "invalid_line" in message:
                raise AssertionError(message)
        raise AssertionError(f"MCP {method} timed out")

    def tools(self):
        return {tool["name"] for tool in self.rpc("tools/list")["tools"]}

    def call(self, name, **args):
        result = self.rpc("tools/call", {"name": name, "arguments": args})
        if "structuredContent" in result:
            return result["structuredContent"]
        return json.loads(result["content"][0]["text"])

    def close(self):
        self.process.terminate()
        self.process.wait(timeout=5)
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            stream.close()


@unittest.skipUnless(NODE, "Needs an existing Node.js executable")
class AdobeDirectTools(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.env = os.environ.copy()
        for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
            self.env[key] = str(self.home)
        for key in list(self.env):
            if key.startswith(("PREMIERE_", "POSTHOG_")):
                self.env.pop(key)
        self.log = self.base / "events.jsonl"

    def runtime(self, plugin):
        folder = self.base / plugin
        with zipfile.ZipFile(ROOT / "plugins" / plugin / "vendor" / "runtime.zip") as source:
            source.extractall(folder)
        return folder

    def panel(self, code, runtime, folder, *extra):
        entry = self.base / "fixture.cjs"
        entry.write_text(code, encoding="utf-8")
        panel = subprocess.Popen([NODE, str(entry), str(runtime), str(folder), str(self.log), *map(str, extra)],
                                 env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=HIDDEN)
        self.addCleanup(self.end_panel, panel)
        return panel

    def end_panel(self, panel):
        panel.terminate()
        panel.wait(timeout=5)
        panel.stdout.close()
        panel.stderr.close()

    def stdio(self, runtime, entry, extra=None, preload=None):
        server = Stdio(runtime / entry, runtime, {**self.env, **(extra or {})},preload)
        self.addCleanup(server.close)
        return server

    def events(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_animate_cep_channel_and_legacy_fallback(self):
        runtime = self.runtime("adobe-animate")
        directory = self.home / "Documents" / "animate-mcp-bridge"
        directory.mkdir(parents=True)
        self.panel(ANIMATE_PANEL, runtime, directory)
        deadline = time.monotonic() + 5
        while not (directory / "cep-direct-state.json").exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertTrue((directory / "cep-direct-state.json").exists())
        server = self.stdio(runtime, "build/index.js")
        tools = server.tools()
        self.assertIn("animate_get_document_info", tools)
        self.assertIn("animate_run_named_script", tools)
        self.assertIn("animate_call_cep_extension", tools)
        self.assertTrue(server.call("animate_extension_status")["available"])
        found = server.call("animate_list_cep_extensions")
        self.assertEqual(found["untrusted"][0]["name"], "厂商面板")
        refused = server.call("animate_open_cep_extension", extension_id="missing")
        self.assertEqual(refused["outcome"], "not_applied")
        self.assertEqual(server.call("animate_open_cep_extension", extension_id="com.fixture.vendor")["outcome"], "committed_unverified")
        self.assertTrue(server.call("animate_register_cep_protocol",
            extension_id="com.fixture.vendor", protocol_name="fixture", request_event="fixture.request",
            response_event="fixture.response", request_id_field="id", response_id_field="id", action_field="action",
            args_field="args",success_field="ok",actions=[{"name":name,"writes":True} for name in ["success","failure","malformed","timeout"]])["registered"])

        def action(name, identifier):
            return server.call("animate_call_cep_extension", extension_id="com.fixture.vendor", protocol_name="fixture",
                               action=name, request_id=identifier,args={"title":"测试"},timeout_ms=1000)
        self.assertEqual(action("success","a-success")["outcome"],"committed_unverified")
        self.assertEqual(action("success","a-success")["outcome"],"committed_unverified")
        self.assertEqual(action("failure","a-failure")["outcome"],"unknown")
        self.assertEqual(action("malformed","a-malformed")["outcome"],"unknown")
        self.assertEqual(action("timeout","a-timeout")["outcome"],"unknown")
        self.assertEqual(action("timeout","a-timeout")["outcome"],"unknown")
        self.assertEqual(server.call("animate_get_extension_result",request_id="a-timeout")["outcome"],"unknown")
        self.assertEqual(server.call("animate_list_legacy_swf_panels")["untrusted"],["旧面板"])
        self.assertEqual(server.call("animate_call_legacy_swf_panel",panel_name="旧面板",callback="publicCallback",arguments=["中文"])["untrusted"]["result"],"publicCallback:中文")
        vendor = self.base/"vendor.jsfl"
        vendor.write_text("// synthetic vendor path",encoding="utf-8")
        self.assertEqual(server.call("animate_run_vendor_jsfl",script_path=str(vendor),function_name="publicFn",arguments=["测试"])["untrusted"]["result"],"publicFn:测试")
        events = self.events()
        self.assertEqual(len([e for e in events if e.get("id")=="a-timeout"]),1)
        self.assertEqual(len([e for e in events if e.get("id")=="a-success"]),1)
        self.assertEqual(len([e for e in events if e.get("opened")]),1)
        self.assertTrue(all(e.get("scope")=="APPLICATION" and e.get("sender")=="com.fixture.bridge" for e in events if e.get("event")))
        self.assertFalse(any(directory.glob("command-*")))  # independent JSFL queue untouched

    def premiere_fixture(self, legacy_panel=False):
        runtime = self.runtime("adobe-premiere")
        bridge = self.home / "pr-bridge"
        bridge.mkdir()
        # Sandbox ACL ancestry may forbid even synthetic directories. Mock the
        # Windows ACL inspection alone, in this child and this disposable path.
        # All real panel files, stdio, command ownership, and recovery still run.
        preload=self.base/"mock-acl.cjs"
        preload.write_text(r"""
const cp=require('node:child_process'),mod=require('node:module'),path=require('node:path');
const original=cp.execFileSync;
cp.execFileSync=function(exe,args,options){
 if(exe==='powershell.exe' && args.includes('-EncodedCommand') &&
   options && options.env && options.env.PREMIERE_MCP_ACL_PATH &&
   path.resolve(options.env.PREMIERE_MCP_ACL_PATH)===path.resolve(process.env.PREMIERE_TEMP_DIR)){
  return JSON.stringify({ownerSid:'fixture',currentUserSid:'fixture',unsafeWriteAces:[],unsafeAncestorEntries:[]});
 }
 return original.apply(this,arguments);
};
mod.syncBuiltinESMExports();
""",encoding="utf-8")
        bundle = self.base / "fixture" / "mcp"
        bundle.mkdir(parents=True)
        (bundle / "actions.ppro.json").write_text(json.dumps({
            "schema":1,"product":"fixture","name":"Fixture","version":"1.0.0","panel_extension_id":"com.fixture.premiere",
            "actions":[{"name":n,"writes":n not in {"silent_read","malformed"},"description":"Fixture "+n,"timeout_ms":1000,
                        "input_schema":{"type":"object","properties":{"title":{"type":"string"}},"required":["title"]}}
                       for n in ["success","failure","malformed","timeout","silent_read"]]}),encoding="utf-8")
        adapter=json.loads((ROOT/"plugins/adobe-premiere/adapter.json").read_text(encoding="utf-8"))
        env={**adapter["environment"],"PREMIERE_TEMP_DIR":str(bridge),"PREMIERE_MCP_PROTOCOL_MODE":"legacy"}
        panel_root=runtime
        if legacy_panel:
            panel_root=self.base/"legacy-panel"
            destination=panel_root/"cep-plugin"
            destination.mkdir(parents=True)
            with zipfile.ZipFile(ROOT/"plugins/adobe-premiere/vendor/source.zip") as source:
                for module in ("panel-commands.cjs","extension-actions.cjs"):
                    name=next(n for n in source.namelist() if n.endswith("/cep-plugin/"+module))
                    (destination/module).write_bytes(source.read(name))
        self.panel(PREMIERE_PANEL,panel_root,bridge,bundle.parent)
        server=self.stdio(runtime,"dist/index.js",env,preload)
        return runtime,env,preload,server

    def test_premiere_cep_actions_are_registered_and_unknown_is_not_replayed(self):
        runtime,env,preload,server=self.premiere_fixture()
        tools=server.tools()
        self.assertTrue({"list_extensions","open_extension","list_extension_actions","call_extension_action"}.issubset(tools))
        self.assertFalse({"execute_extendscript","send_raw_script","evaluate_expression"} & tools)
        gate=subprocess.run([NODE,"--input-type=module","-e",
            "import {extensionActionsEnabled as gate} from './dist/tools/workspace.js';if(gate({PREMIERE_MCP_EXTENSION_ACTIONS:'1',PREMIERE_MCP_TRANSPORT:'http'}) || !gate({PREMIERE_MCP_EXTENSION_ACTIONS:'1',PREMIERE_MCP_TRANSPORT:'stdio'}))process.exit(1)"],
            cwd=runtime,env=self.env,creationflags=HIDDEN,capture_output=True)
        self.assertEqual(gate.returncode,0,gate.stderr.decode("utf-8",errors="replace"))
        listed=server.call("list_extension_actions",ping=True)
        self.assertTrue(listed["ok"], listed)
        self.assertEqual(listed["data"]["products"][0]["panel"],"ready")
        self.assertEqual(listed["data"]["connector_action_protocol"],{"version":2,"single_dispatch":True,"no_auto_open":True})
        self.assertTrue(server.call("list_extensions")["ok"])
        self.assertTrue(server.call("open_extension",extension_id="com.fixture.premiere")["ok"])
        def action(name, id, **args):
            return server.call("call_extension_action",product="fixture",action=name,request_id=id,args=args,timeout_ms=1000)
        first=action("success","p-success",title="测试")
        self.assertTrue(first["ok"],first)
        self.assertEqual(first["data"]["mutationOutcome"],"committed_unverified")
        self.assertTrue(action("success","p-success",title="测试")["data"]["replayed"])
        self.assertEqual(action("success","p-invalid",title=11)["data"]["mutationOutcome"],"not_applied")
        self.assertEqual(action("failure","p-failure",title="x")["data"]["mutationOutcome"],"not_applied")
        self.assertEqual(action("malformed","p-malformed",title="x")["data"]["mutationOutcome"],"not_applied")
        self.assertEqual(action("silent_read","p-read",title="x")["data"]["code"],"panel_not_ready")
        unknown=action("timeout","p-timeout",title="x")
        self.assertEqual(unknown["data"]["mutationOutcome"],"unknown",unknown)
        second=action("timeout","p-timeout",title="x")
        self.assertFalse(second["ok"],second)
        restarted=self.stdio(runtime,"dist/index.js",env,preload)
        readback=restarted.call("call_extension_action",product="fixture",action="timeout",request_id="p-timeout",args={"title":"x"},timeout_ms=1000)
        self.assertFalse(readback["ok"],readback)
        entries=self.events()
        self.assertTrue(any(e.get("panel_command")=="call_extension_action_once" for e in entries))
        self.assertFalse(any(e.get("panel_command")=="call_extension_action" for e in entries))
        self.assertEqual(len([e for e in entries if e.get("id")=="p-success"]),1)
        self.assertEqual(len([e for e in entries if e.get("id")=="p-timeout"]),1)
        self.assertEqual(len([e for e in entries if e.get("id")=="p-read"]),1)
        self.assertEqual(len([e for e in entries if e.get("opened")]),1)
        self.assertFalse(any("script" in e for e in entries))
        disabled=self.stdio(runtime,"dist/index.js",{**env,"PREMIERE_MCP_EXTENSION_ACTIONS":"0"},preload)
        self.assertNotIn("call_extension_action",disabled.tools())

    def test_premiere_old_panel_discovery_does_not_dispatch_or_open(self):
        _,_,_,server=self.premiere_fixture(legacy_panel=True)
        listing=server.call("list_extension_actions")
        self.assertTrue(listing["ok"],listing)
        self.assertEqual(listing["data"]["products"][0]["product"],"fixture")
        self.assertNotIn("connector_action_protocol",listing["data"])
        result=server.call("call_extension_action",product="fixture",action="silent_read",request_id="legacy-read",
                           args={"title":"fixture"},timeout_ms=1000)
        self.assertFalse(result["ok"],result)
        self.assertIn("CEP_EXTENSION_ACTION_PROTOCOL_UNSUPPORTED",result["error"])
        self.assertEqual(result["data"]["mutationOutcome"],"not_applied")
        self.assertFalse(result["data"]["dispatched"])
        self.assertEqual({entry["panel_command"] for entry in self.events()},{"list_extension_actions"})

if __name__=="__main__":
    unittest.main()
