'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {createRequire}=require('node:module');
const file=require.resolve('../../services/chaoxing-browser/bridge.cjs');
// Exercise the actual isolated-shell try/finally with synthetic provider data.
// All browser and CDP methods below are offline fixtures.
process.argv[2]='node:assert';
const make=new Function('require','module',fs.readFileSync(file,'utf8')+
  '\nreturn (checked,mark)=>{ checkedList=checked; rosterStage=mark; const original=rosterSetup; rosterSetup=args=>original(args,35); return {readNativeReview,readBoundRoster,requestedRosterRefusal,failure}; };');
const args={view:'review_roster_readonly',roster_only:true,class_name:'synthetic',assignment_title:'offline',
    assignment_id:'fixture',course_name:'offline'};
async function simulate(stop,request=args) {
  const calls=[];
  let closed=false,late;
  const source=new URL('https://mooc1.chaoxing.com/synthetic?clazzid=1&selectClassid=1');
  const list={source,identity:'offline',summary:{current_page:1},frame:{isDetached:()=>false,evaluate:async()=>({header:'TARGET'})},
    candidates:[{assignment_id:args.assignment_id,title:args.assignment_title,classes:[args.class_name],
      href:'https://mooc1.chaoxing.com/synthetic-work',key:['X','1']}]};
  const mark=name=>calls.push(name);
  const gate=(name,value)=>name===stop ? new Promise(resolve=>{late=()=>resolve(value)}) : value;
  const {readNativeReview,failure}=make(createRequire(file),{})(async()=>calls.includes('SHELL_FETCH')?
    gate('SHELL_BIND_LIST',list):list,mark);
  const session={on(){},send:async method=>gate(method==='Page.getFrameTree'?'SHELL_FRAME':
      method==='Page.addScriptToEvaluateOnNewDocument'?'SHELL_WEBSOCKET':
      method==='Fetch.enable'?'SHELL_FETCH':'OTHER',{identifier:'offline',frameTree:{frame:{id:'synthetic'}}})};
  const tab={close:async opts=>{assert.deepEqual(opts,{runBeforeUnload:false});closed=true;calls.push('CLOSED');},
    isClosed:()=>closed,on(){},routeWebSocket:async()=>{calls.push('SHARED_BINDING');throw Error('Unexpected context registration');},route:async()=>gate('SHELL_ROUTE',true),
    goto:async()=>{calls.push('DISPATCHED');throw Error('fixture refused a navigation');}};
  const context={newPage:async()=>tab,newCDPSession:async()=>gate('SHELL_ATTACH',session)};
  const sourcePage={context:()=>context,url:()=>source.href,evaluate:async()=>true};
  let report;
  try {await readNativeReview(sourcePage,list,request,'background');}
  catch(error){report=failure(error);}
  assert.equal(report.code,'ROSTER_SETUP_TIMEOUT',JSON.stringify({stop,calls,code:report?.code}));
  assert.equal(report.setup_phase,stop);
  assert.equal(closed,true);
  assert.equal(calls.filter(item=>item==='CLOSED').length,1);
  late();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(calls.includes('DISPATCHED'),false);
  assert.equal(calls.includes('SHELL_GET'),false);
  assert.equal(calls.includes('SHARED_BINDING'),false);
  assert.equal(calls.at(-1),'CLOSED');
  assert.doesNotMatch(JSON.stringify(report),/https?:|private|synthetic/);
}
(async()=>{
  for(const phase of ['SHELL_ATTACH','SHELL_FRAME','SHELL_WEBSOCKET','SHELL_ROUTE','SHELL_FETCH','SHELL_BIND_LIST'])await simulate(phase);
  // Selected-row shells and native-entry shells must also refuse
  // late CDP sessions and never fall back to a shared socket binding.
  for(const view of ['review_roster_readonly','review_native_answer','review_native_grade']){
    const {roster_only,...rest}=args;
    for(const phase of ['SHELL_ATTACH','SHELL_WEBSOCKET'])
      await simulate(phase,{...rest,view,read_only_row:'a'.repeat(64)});
  }
  const {readBoundRoster}=make(createRequire(file),{})(null,()=>{});
  for(const [cause,reply] of [
    ['DOCUMENT_BOUNDS',null],
    ['CDP_TERMINATED',new Error('Execution was terminated PRIVATE')],
    ['CDP_TIMEOUT',new Error('Protocol timeout PRIVATE')],
    ['CDP_REFUSED',new Error('PRIVATE')],
    ['SCRIPT_EXCEPTION',{exceptionDetails:{text:'PRIVATE'}}],
    ['EMPTY_RESULT',{result:{type:'undefined'}}]
  ]){
    let sent=0;
    const cdp={send:async(method,spec)=>{
      sent++;
      assert.equal(method,'Runtime.callFunctionOn');
      assert.equal(spec.timeout,1400);
      if(reply instanceof Error)throw reply;
      return reply;
    }};
    await assert.rejects(readBoundRoster(cdp,42,reply?'<main></main>':'','offline',args,'offline',true),error=>
      error.code==='ASSIGNMENT_TARGET_MISMATCH' && error.roster_cause===cause &&
      !JSON.stringify(error).includes('PRIVATE'));
    assert.equal(sent,Number(!!reply));
  }
  const {requestedRosterRefusal:refuse}=make(createRequire(file),{})(null,()=>{});
  const declared={page:1,pages:4,size:20,total:61};
  const fixture=()=>({members:new Set(['last']),roster:{native_rows:[{}],
    pagination:{initialized:1,native_scripts:1,declared:{...declared,page:4}}}});
  const first=new Set(['first']);
  assert.equal(refuse(fixture(),declared,4,first),null);
  for(const field of ['page','pages','size','total']){
    const scope=fixture();
    scope.roster.pagination.declared[field]=null;
    assert.equal(refuse(scope,declared,4,first),'DECLARED_'+field.toUpperCase());
  }
  for(const [expected,mutate] of [
    ['ACTIVE_PAGE',s=>{s.failure='ROSTER_BINDING';s.active_mismatch=true;}],
    ['ROSTER_BINDING',s=>{s.failure='ROSTER_BINDING';}],
    ['FRAGMENT_REFUSED',s=>{s.failure='private';}],
    ['PAGER_INITIALIZATION',s=>{s.roster.pagination.initialized=0;}],
    ['PAGER_SCRIPT',s=>{s.roster.pagination.native_scripts=0;}],
    ['NO_NATIVE_ROWS',s=>{s.roster.native_rows=[];s.members.clear();}],
    ['PAGE_MEMBERS_MISSING',s=>s.members.clear()],
    ['MEMBER_OVERLAP',s=>s.members.add('first')],
    ['ROW_LIMIT',s=>{s.roster.native_rows=Array(21).fill({});}]
  ]){
    const scope=fixture();
    mutate(scope);
    assert.equal(refuse(scope,declared,4,first),expected);
  }
  assert.equal(refuse(fixture(),declared,4,new Set()),'FIRST_MEMBERS_MISSING');
  console.log('ROSTER_SETUP_OFFLINE_OK');
})().catch(e=>{console.error(e.stack);process.exitCode=1;});
