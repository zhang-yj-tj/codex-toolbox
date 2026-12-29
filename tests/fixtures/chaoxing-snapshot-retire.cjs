'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const vm=require('node:vm');
const {retire,reserve}=require('../../services/chaoxing-browser/snapshot-retire.cjs');
const {accountIdentity}=require('../../services/chaoxing-browser/readers.cjs');
const uid=[{name:'_uid',domain:'.chaoxing.com',value:'synthetic-only'}];
const identity=accountIdentity(uid,'chaoxing.com').session;
const id='C'.repeat(32),digest='a'.repeat(64);
const input={generation:'b'.repeat(32),expected_generation:'b'.repeat(32),pairs:[{page_id:id,snapshot_id:digest}]};
const target={type:'page',targetId:id,title:'只读作答材料',url:'https://mooc1.chaoxing.com/#review-snapshot-'+digest,attached:false,browserContextId:'default'};
const node=(localName,children=[],attributes=0)=>({localName,attributes:{length:attributes},childNodes:children,
  firstChild:children[0],lastChild:children.at(-1),isContentEditable:false,shadowRoot:null,assignedSlot:null});
function model(){
  const text=content=>({nodeType:3,nodeValue:content});
  const t=node('template',[],1);t.id='review-materials';
  t.content=node('fragment',[text(JSON.stringify({identity,snapshot:digest,list:[{kind:'image'}]}))]);
  const head=node('head',[node('title',[text(target.title)])]);
  const body=node('body',[node('p',[text(target.title)]),t]);
  const root=node('html',[head,body]),doctype={name:'html',publicId:'',systemId:''};
  const document={head,body,documentElement:root,doctype,URL:target.url,title:target.title,contentType:'text/html',
    readyState:'complete',designMode:'off',childNodes:[doctype,root],firstChild:doctype};
  const window={frames:[],name:'',opener:null};window.top=window;
  return {document,window,location:{href:target.url}};
}
function driver(options={}) {
 const calls=[];
 let attached=false,closed=false,claims=0,inspections=0,reads=0;
 const send=async(method,params,session)=>{
   calls.push(method);
   if (params.targetId)assert.equal(params.targetId,id);
   if (method==='Target.getBrowserContexts')return {browserContextIds:options.incognito?['default']:[]};
   if (method==='Target.getTargetInfo') {
     if(closed)return {absent:true};
     inspections++;
     return {targetInfo:{...target,...options.metadata,...(inspections>1?options.changed:{})}};
   }
   if (method==='Target.attachToTarget'){assert.equal(attached,false);attached=true;return {sessionId:'only'};}
   if (method==='Target.detachFromTarget'){assert.equal(params.sessionId,'only');attached=false;return {};}
   if (method==='Storage.getCookies') {
     reads++;
     return {cookies:options.uid || (options.identityChanged && reads===2?[]:uid)};
   }
   if (method==='Target.closeTarget') {
     assert.equal(attached,false);assert.equal(claims,1);assert.equal(inspections,2);
     if(options.unknown)throw Error('synthetic receipt loss');
     closed=!options.stillOpen;return {success:true};
   }
   assert.equal(session,'only');
   if (method==='Page.getFrameTree')return {frameTree:{frame:{id:'self',url:target.url,loaderId:'fixed'},
     childFrames:options.frames?[{}]:[]}};
   if (method==='Page.createIsolatedWorld')return {executionContextId:11};
   if (method==='Runtime.evaluate'){
     const env=model();options.change?.(env);
     return {result:{type:'boolean',value:vm.runInNewContext(params.expression,env)}};
   }
   throw Error('unexpected operation');
 };
 return {send,calls,claim:()=>++claims===1};
}
(async()=>{
  const ok=driver();
  const good=await retire(input,ok.send,ok.claim);
  assert.deepEqual(good,{requested:1,closed:1,refused:0,unavailable:0,already_attempted:0,unknown:0});
  assert.equal(ok.calls.filter(m=>m==='Target.closeTarget').length,1);
  const rejects=[
    {metadata:{attached:true}}, {metadata:{openerId:'x'}}, {metadata:{type:'iframe'}}, {metadata:{subtype:'prerender'}},
    {metadata:{url:target.url+'?other'}},{metadata:{title:'grade'}},{incognito:true},{frames:true},{uid:[]},
    {uid:[...uid,{...uid[0],value:'conflict'}]},{identityChanged:true},{changed:{attached:true}},
    {changed:{browserContextId:'different'}},{changed:{url:target.url+'#other'}},
    {change:w=>w.document.body.childNodes.push(node('input'))},
    {change:w=>w.document.body.childNodes.push(node('form'))},
    {change:w=>w.document.head.childNodes.push(node('script'))},
    {change:w=>w.document.body.firstChild.isContentEditable=true},
    {change:w=>w.document.designMode='on'},{change:w=>w.window.name='editing'},
    {change:w=>w.document.body.lastChild.content.firstChild.nodeValue='{}'},
    {change:w=>w.document.body.lastChild.content.firstChild.nodeValue=JSON.stringify({identity,snapshot:'f'.repeat(64),list:[{kind:'image'}]})},
    {change:w=>w.document.body.lastChild.content.firstChild.nodeValue=JSON.stringify({identity:'f'.repeat(64),snapshot:digest,list:[{kind:'image'}]})},
  ];
  for (const scenario of rejects) {
    const d=driver(scenario);
    const r=await retire(input,d.send,d.claim);
    assert.equal(r.closed,0);assert.ok(r.refused+r.unavailable===1);
    assert.ok(!d.calls.includes('Target.closeTarget'));
    assert.equal(d.calls.includes('Target.attachToTarget'),d.calls.includes('Target.detachFromTarget'));
  }
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'cx-scope-fixture-'));
  try {
    for(const mode of ['unknown','stillOpen']) {
      const claim=(i,d)=>reserve(dir,input.generation,i,d);
      const d=driver({[mode]:true});
      const req={...input,pairs:[...input.pairs]};
      if(mode==='stillOpen')fs.unlinkSync(path.join(dir,fs.readdirSync(dir)[0]));
      assert.equal((await retire(req,d.send,claim)).unknown,1);
      assert.equal((await retire(req,d.send,claim)).already_attempted,1);
      assert.equal(d.calls.filter(m=>m==='Target.closeTarget').length,1);
      assert.equal(fs.readFileSync(path.join(dir,fs.readdirSync(dir)[0]),'utf8'),'attempted\n');
    }
  } finally {fs.rmSync(dir,{recursive:true,force:true});}
  for (const args of [{expected_generation:'c'.repeat(32)},{pairs:[...input.pairs,...input.pairs]},{pairs:[]}]) {
    const d=driver();
    await assert.rejects(retire({...input,...args},d.send,d.claim));
    assert.equal(d.calls.length,0);
  }
  console.log('PASS exact preview, refusals='+rejects.length+', scope, detach, lost receipts, no replay or network');
})().catch(e=>{console.error(e.stack);process.exitCode=1;});
