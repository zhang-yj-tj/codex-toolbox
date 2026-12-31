'use strict';
const assert=require('node:assert/strict');
const {chromium}=require(process.argv[2]);
const {watchGradeAssets}=require('../../services/chaoxing-browser/bridge.cjs');
const host='https://mooc2-ans.chaoxing.com';
const target=host+'/mooc2-ans/work/library/review-work?synthetic=1';
const asset=host+'/mooc2-ans/work/js/teacherEntry.js';
const src='function modifyBlank(a){throw Error("synthetic-marker");}function updateObjectiveScore(x,y,z){throw Error("synthetic-marker");}';
const success={state:'SNAPSHOT_MATCH',scope:'TWO_CHECKPOINTS_ONLY'};
const failure={state:'UNPROVEN',scope:'TWO_CHECKPOINTS_ONLY'};
const expected={
  STREAM_END:['late_stale','no_end'],LOAD_ORDER:['duplicate_end'],FAMILY_MISSING:['missing_family'],
  NAME_REFERENCES:['ordinary_reference','duplicate_name'],NO_PAUSE_POLICY:['no_skip'],DEBUGGER:['timeout'],
  INTRINSIC:['patched','exception'],LOCATION:['replace','bound'],DESCRIPTOR:['getter'],
  SCRIPT_LOADER:['frame','loader'],SCRIPT_REQUEST:['redirect','dynamic','cross_origin','undeclared'],
  CACHE_OR_WORKER:['memory','cache','sw'],SCRIPT_RESPONSE:['mime'],LOAD_FAILED:['failed'],
  STREAM_BYTES:['truncated','pending'],SCRIPT_MAPPING:['context','source_url','duplicate_script'],
  STREAM_UNAVAILABLE:['unsupported'],SCRIPT_BYTES:['different','drift'],DECLARATION_SHAPE:['wrapper'],
  ALIAS_AMBIGUOUS:['alias']
};
// Mutate only the diagnostic's local evidence; the real browser still sees
// exactly the two synthetic responses. No provider accepts a connection.
function evidence(cdp,mode,commands){
  let request,altered=false;
  return {
    on(event,fn){
      cdp.on(event,e=>{
        if(event==='Network.requestWillBeSent' && e.request.url===asset){
          request=e.requestId;
          if(mode==='frame')e={...e,frameId:'child'};
          if(mode==='loader')e={...e,loaderId:'wrong'};
          if(mode==='redirect')e={...e,redirectResponse:{}};
          if(mode==='dynamic')e={...e,initiator:{type:'script',url:target}};
          if(mode==='cross_origin')e={...e,request:{...e.request,url:'https://invalid.example/blocked.js'}};
        }
        if(e.requestId===request && request){
          if(event==='Network.responseReceived'){
            if(mode==='memory')cdp.emit('Network.requestServedFromCache',{requestId:request});
            if(mode==='cache')e={...e,response:{...e.response,fromDiskCache:true}};
            if(mode==='sw')e={...e,response:{...e.response,fromServiceWorker:true}};
            if(mode==='mime')e={...e,response:{...e.response,headers:{'Content-Type':'text/html'}}};
          }
          if(event==='Network.loadingFinished' && mode==='no_end')return;
          if(event==='Network.loadingFinished' && mode==='late_end'){
            setTimeout(()=>fn(e),95);return;
          }
          if(event==='Network.loadingFinished' && mode==='late_stale'){
            setTimeout(()=>fn(e),600);return;
          }
          if(event==='Network.loadingFinished' && mode==='duplicate_end')fn(e);
          if(event==='Network.loadingFinished' && mode==='failed')cdp.emit('Network.loadingFailed',{requestId:request});
          if(event==='Network.dataReceived' && mode==='truncated')e={...e,data:undefined};
        }
        if(event==='Debugger.scriptParsed' && e.url===asset){
          if(mode==='context')e={...e,executionContextId:e.executionContextId+1};
          if(mode==='source_url')e={...e,hasSourceURL:true};
          if(mode==='duplicate_script')fn({...e,scriptId:'duplicate'});
        }
        fn(e);
      });
    },
    async send(method,args){
      commands.push(method);
      if(mode==='no_skip' && method==='Debugger.setSkipAllPauses')throw Error('synthetic-marker');
      if(mode==='timeout' && method==='Debugger.enable'){
        await cdp.send(method,args);
        await cdp.send('Runtime.evaluate',{expression:'debugger;window.resumedNormally=true'});
        return new Promise(()=>{});
      }
      if(mode==='unsupported' && method==='Network.streamResourceContent')throw Error('synthetic-marker');
      if(mode==='exception' && method==='Runtime.getProperties')throw Error('synthetic-marker');
      if(mode==='pending' && method==='Network.streamResourceContent')return new Promise(()=>{});
      const r=await cdp.send(method,args);
      if(mode==='late_buffer' && method==='Network.streamResourceContent')await new Promise(resolve=>setTimeout(resolve,100));
      if(mode==='truncated' && method==='Network.streamResourceContent')return {bufferedData:''};
      if(mode==='different' && method==='Debugger.getScriptSource')return {scriptSource:src+' '};
      if(mode==='drift' && method==='Debugger.getScriptSource'){
        if(altered)return {scriptSource:src+' '};
        altered=true;
      }
      return r;
    }
  };
}
async function fixture(browser,mode){
  const ctx=await browser.newContext({serviceWorkers:'block'});
  try{
    const tab=await ctx.newPage(),cdp=await ctx.newCDPSession(tab);
    await cdp.send('Network.enable');
    await cdp.send('Network.setCacheDisabled',{cacheDisabled:true});
    const calls=[],commands=[];
    let pauses=0;
    cdp.on('Debugger.paused',()=>{pauses++;cdp.send('Debugger.resume').catch(()=>{});});
    const source=mode==='missing_family'?src.split('function updateObjectiveScore')[0]:
      mode==='ordinary_reference'?src+'function wrapped(){return modifyBlank(1)}':
      mode==='aliases_only'?src.replace('modifyBlank','modify_blank').replace('updateObjectiveScore','update_objective_score'):
      mode==='duplicate_name'?src+'function modifyBlank(a){return a;}':
      mode==='wrapper'?src+"window['modify'+'Blank']=function(v){return v}":
      mode==='bound'?src+"window['modify'+'Blank']=window['modify'+'Blank'].bind(null)":
      mode==='alias'?src+'function modify_blank(a){return a;}':src;
    await tab.route('**/*',route=>{
      const u=route.request().url();
      calls.push([route.request().method(),u===asset?'script':u===target?'doc':'other']);
      if(u===asset)return route.fulfill({status:200,contentType:'application/javascript; charset=utf-8',body:source});
      if(u===target)return route.fulfill({status:200,contentType:'text/html; charset=utf-8',body:'<!doctype html><script src="'+asset+'"></script>'});
      return route.abort();
    });
    const witness=await watchGradeAssets(evidence(cdp,mode,commands),target,new Set(mode==='undeclared'?[]:[asset]));
    await tab.goto(target,{waitUntil:'domcontentloaded'});
    if(mode==='patched')await tab.evaluate(()=>{Object.getOwnPropertyDescriptor=()=>{window.changed=true;return undefined;};});
    if(mode==='pending' || mode==='timeout'){
      await Promise.race([witness.first(),new Promise(resolve=>setTimeout(resolve,130))]);
      await witness.close();
      if(mode==='timeout')assert.equal(await tab.evaluate(()=>window.resumedNormally),true);
    }else await witness.first();
    if(['normal','timeout','no_skip'].includes(mode)){
      assert.equal(await tab.evaluate(()=>{debugger;return 75;}),75);
    }
    if(mode==='restored')await tab.evaluate(()=>{const old=window.modifyBlank;window.modifyBlank=()=>false;window.modifyBlank=old;});
    if(mode==='replace')await tab.evaluate(()=>{window.modifyBlank=function modifyBlank(a){throw Error('synthetic');};});
    if(mode==='getter')await tab.evaluate(()=>{Object.defineProperty(window,'modify_blank',{get(){window.changed=true;throw Error('synthetic');}});});
    const result=await witness.last();
    assert.equal(await witness.close(),true);
    if(mode==='no_skip')assert.equal(commands.includes('Debugger.enable'),false);
    if(commands.includes('Debugger.enable')){
      assert.ok(commands.indexOf('Debugger.setSkipAllPauses')<commands.indexOf('Debugger.enable'));
      assert.equal(commands.filter(c=>c==='Debugger.disable').length,1);
      assert.equal(commands.filter(c=>c==='Runtime.disable').length,1);
    }
    assert.equal(pauses,0);
    await cdp.detach();
    if(['normal','timeout','no_skip'].includes(mode))assert.equal(await tab.evaluate(()=>{debugger;return 88;}),88);
    assert.deepEqual(calls,[['GET','doc'],['GET','script']]);
    assert.equal(await tab.evaluate(()=>!!window.changed),false);
    if(['normal','restored','late_buffer','late_end','aliases_only'].includes(mode))assert.deepEqual(result,success);
    else{
      const cause=Object.keys(expected).find(key=>expected[key].includes(mode));
      assert.ok(cause);
      assert.deepEqual(result,{...failure,cause});
    }
    if(mode==='normal'){
      // Positive control on a separate session after the observer detached:
      // our offline browser actually pauses with an unguarded debugger.
      const control=await ctx.newCDPSession(tab);
      let controlPauses=0;
      control.on('Debugger.paused',()=>{controlPauses++;control.send('Debugger.resume').catch(()=>{});});
      await control.send('Debugger.enable');
      await tab.evaluate(()=>{debugger;});
      await control.detach();
      assert.equal(controlPauses,1);
      assert.equal(pauses,0);
    }
  }finally{await ctx.close();}
}
(async()=>{
  const browser=await chromium.launch({executablePath:process.argv[3],headless:true,args:['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND']});
  try{
    // A change undone before observation remains intentionally invisible.
    const modes=['normal','late_end','late_stale','late_buffer','duplicate_end','missing_family','ordinary_reference','aliases_only','no_skip','timeout','patched','restored','replace','getter','frame','loader','redirect','dynamic','cross_origin',
      'memory','cache','sw','mime','no_end','failed','truncated','context','source_url','duplicate_script',
      'unsupported','exception','pending','different','drift','duplicate_name','wrapper','bound','alias','undeclared'];
    for(const mode of modes)await fixture(browser,mode).catch(()=>{throw Error('Synthetic case failed '+mode);});
    console.log(JSON.stringify({snapshots:true,requests_unchanged:true,cases:modes.length}));
  }finally{await browser.close();}
})().catch(e=>{console.error(e.stack?.slice(0,460));process.exitCode=1;});
