'use strict';
const assert=require('node:assert/strict');
const {audit,inspectTarget}=require('../../services/chaoxing-browser/snapshot-audit.cjs');
const pairs=Array.from({length:176},(_,i)=>({page_id:(i+1).toString(16).toUpperCase().padStart(32,'0'),snapshot_id:'b'.repeat(64)}));
const input={generation:'synthetic',expected_generation:'synthetic',pairs};
const target={type:'page',targetId:pairs[0].page_id,title:'只读作答材料',url:'https://mooc1.chaoxing.com/#review-snapshot-'+pairs[0].snapshot_id,attached:false};
(async()=>{
 let calls=0;
 const back=await audit(input, async id=>{
   assert.equal(id,pairs[calls++].page_id);
   return {...target,targetId:id};
 });
 assert.deepEqual(back,{requested:176,metadata_only:176,attached_or_unknown:0,refused:0,unavailable:0});
 assert.doesNotMatch(JSON.stringify(back),/https|devtools|snapshot-|synthetic|只读|bbbbb/);
 for(const change of [{type:'iframe'},{title:'Other'},{targetId:pairs[1].page_id},{openerId:'other'},{subtype:'prerender'},
   {url:target.url+'?other=1'},{url:target.url+'\n'},{url:target.url.replace('mooc1.','mooc1.fake.')},
   {url:target.url.replace('chaoxing.com','chaoxing.com.evil.invalid')},{url:target.url.replace('/#','/work/edit#')},
   {url:(()=>{const u=new URL(target.url);u.username='synthetic';return u.href;})()},{url:target.url.replace(/b{64}/,'c'.repeat(64))}]){
   assert.equal(inspectTarget({...target,...change},pairs[0].page_id,pairs[0].snapshot_id),'refused');
 }
 assert.equal(inspectTarget({...target,attached:true},pairs[0].page_id,pairs[0].snapshot_id),'attached_or_unknown');
 for(const scope of [{generation:'other'},{pairs:[pairs[0],pairs[0]]},{pairs:[]},{pairs:[{...pairs[0],page_id:'unknown'}]}]){
   await assert.rejects(audit({...input,...scope},()=>{throw Error('unexpected query');}),/scope|binding/);
 }
 assert.equal(calls,176);
 console.log('PASS synthetic bindings=176, mismatches=12, scope refusals=4, no browser or page writes');
})().catch(e=>{console.error(e);process.exitCode=1;});
