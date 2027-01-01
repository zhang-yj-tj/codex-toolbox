'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {execFile}=require('node:child_process');
const {chromium}=require(process.argv[2]);
const readers=require('../../services/chaoxing-browser/readers.cjs');
const bridge=path.resolve(__dirname,'../../services/chaoxing-browser/bridge.cjs');
const profile=process.argv[4];
const origin='https://mooc1.chaoxing.com';
const chapter=origin+'/mycourse/studentstudy?chapterId=synthetic';
const generation='fixture-generation';
const wave=Buffer.alloc(44+8000*2*8);
wave.write('RIFF',0);wave.writeUInt32LE(wave.length-8,4);wave.write('WAVEfmt ',8);
wave.writeUInt32LE(16,16);wave.writeUInt16LE(1,20);wave.writeUInt16LE(1,22);
wave.writeUInt32LE(8000,24);wave.writeUInt32LE(16000,28);wave.writeUInt16LE(2,32);
wave.writeUInt16LE(16,34);wave.write('data',36);wave.writeUInt32LE(wave.length-44,40);
const video='<video controls width="200" height="100" preload="auto" src="data:audio/wav;base64,'+wave.toString('base64')+'"></video>';

async function fixture(policy, run){
 const directory=profile+'-'+policy;
 const context=await chromium.launchPersistentContext(directory,{
  executablePath:process.argv[3],headless:true,serviceWorkers:'block',
  args:['--remote-debugging-port=0','--remote-debugging-address=127.0.0.1',
   '--host-resolver-rules=MAP * ~NOTFOUND','--disable-background-networking','--autoplay-policy='+policy]
 });
 try{
  const identify=value=>context.addCookies([{name:'_uid',value,domain:'.chaoxing.com',path:'/',secure:true,httpOnly:true}]);
  await identify('synthetic-student');
  await context.route('**/*',route=>{
   const url=new URL(route.request().url());
   if(url.origin!==origin||route.request().method()!=='GET')return route.abort();
   if(url.pathname==='/synthetic-player-media'){
    const fakeCookie='fixture=secret-cookie';
    if(url.searchParams.get('line')==='2')return route.abort('connectionreset');
    return route.fulfill({status:403,contentType:'text/html; fixture=secret-content-parameter',
     headers:{'Set-Cookie':fakeCookie,'X-Fixture':'secret-response-header'},body:'secret-response-body'});
   }
   const markup=url.pathname==='/mycourse/studentstudy'?
    '<h1>章节视频</h1>'+video+'<iframe src="/ananas/modules/video/index.html"></iframe><iframe src="/ananas/modules/video/index.html"></iframe>':
    url.pathname==='/ananas/modules/video/index.html'?video:'<h1>其他页面</h1>';
   return route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html>'+markup});
  });
  const [page]=context.pages();
  await page.goto(chapter);
  const ready=async()=>await page.waitForFunction(()=>document.querySelector('video').readyState>=2);
  if(policy==='no-user-gesture-required')await ready();
  const port=fs.readFileSync(path.join(directory,'DevToolsActivePort'),'utf8').split(/\r?\n/)[0];
  const invoke=(operation,args={},role='student',account_generation=generation)=>new Promise((resolve,reject)=>{
   const child=execFile(process.execPath,[bridge,process.argv[2]],{windowsHide:true,timeout:25000},(error,stdout)=>{
    try{resolve(JSON.parse(stdout));}catch{reject(error||Error('Missing bridge response'));}
   });
   child.stdin.end(JSON.stringify({endpoint:'http://127.0.0.1:'+port,role,operation,args,account_generation}));
  });
  const success=async(...args)=>{
   const reply=await invoke(...args);assert.equal(reply.ok,true,JSON.stringify(reply));return reply.result;
  };
  const refused=async(code,...args)=>{
   const reply=await invoke(...args);assert.equal(reply.ok,false,JSON.stringify(reply));assert.equal(reply.code,code);
  };
  const inspect=async()=>{
   const result=await success('inspect',pageId?{page_id:pageId}:{});
   pageId=result.page_id;
   for(const r of result.resources.filter(r=>r.playback_available))assert.equal(r.page_id,pageId);
   return result.resources.filter(r=>r.playback_available).map(({page_id,resource_id,frame_index})=>({page_id,resource_id,frame_index}));
  };
  let pageId;
  const args=({page_id,resource_id})=>({page_id,resource_id});
  await run({context,page,ready,identify,inspect,success,refused,args});
 }finally{await context.close();}
}

(async()=>{
 await fixture('no-user-gesture-required',async({context,page,ready,identify,inspect,success,refused,args})=>{
  const players=await inspect();
  assert.equal(players.length,3);
  assert.deepEqual(await inspect(),players);
  let target=args(players[0]);
  const child=args(players[1]);
  const sibling=args(players[2]);
  assert.notEqual(child.resource_id,sibling.resource_id);
  assert.equal((await success('video_alternate_line',target)).outcome,'unavailable');
  assert.equal((await success('video_status',target)).paused,true);
  await refused('VIDEO_ARGUMENTS','play_video',{...target,url:chapter});
  await refused('VIDEO_ARGUMENTS','play_video',{...target,line:'公网1'});
  await refused('VIDEO_ARGUMENTS','video_alternate_line',{...target,line:chapter});
  await refused('VIDEO_ARGUMENTS','video_alternate_line',{...target,line:'公网1',selector:'video'});
  await refused('VIDEO_ARGUMENTS','play_video',{resource_id:target.resource_id});
  await refused('VIDEO_ARGUMENTS','play_video',target,'teacher');
  const another=await context.newPage();await another.goto(chapter);
  const otherPages=(await success('list_pages')).pages;
  const otherId=otherPages.find(p=>p.page_id!==target.page_id).page_id;
  await refused('VIDEO_BINDING_CHANGED','play_video',{...target,page_id:otherId});
  const played=await success('play_video',child);
  assert.equal(played.outcome,'applied');
  assert.equal(played.paused,false);
  await page.frameLocator('iframe').first().locator('video').evaluate(el=>new Promise(resolve=>{
   const timer=setInterval(()=>{if(el.currentTime>0.05){clearInterval(timer);resolve();}},15);
  }));
  const paused=await success('pause_video',child);
  assert.equal(paused.paused,true);assert.ok(paused.current_time>0);
  assert.equal((await success('video_status',sibling)).paused,true);
  assert.equal((await success('video_status',target)).paused,true);

  // Replace with a visually identical node and invalidate even a detach/reinsert.
  await page.evaluate(()=>{const el=document.querySelector('video');el.replaceWith(el.cloneNode(true));});
  await refused('VIDEO_BINDING_CHANGED','play_video',target);
  const replacement=args((await inspect())[0]);
  assert.notEqual(replacement.resource_id,target.resource_id);
  await page.evaluate(()=>{const el=document.querySelector('video');el.remove();document.body.prepend(el);});
  await refused('VIDEO_BINDING_CHANGED','video_status',replacement);
  target=args((await inspect())[0]);
  await identify('different-student');
  await refused('VIDEO_BINDING_CHANGED','play_video',target);
  await identify('synthetic-student');
  await refused('VIDEO_BINDING_CHANGED','video_status',target);
  target=args((await inspect())[0]);
  await refused('VIDEO_BINDING_CHANGED','play_video',target,'student','different-generation');
  target=args((await inspect())[0]);
  await page.evaluate(()=>{history.pushState({},'','#another');history.replaceState({},'','/mycourse/studentstudy?chapterId=synthetic');});
  await refused('VIDEO_BINDING_CHANGED','pause_video',target);
  target=args((await inspect())[0]);
  await page.reload();await ready();
  await refused('VIDEO_BINDING_CHANGED','video_status',target);
  target=args((await inspect())[0]);

  // Only the synthetic fixture replaces the isolated realm's method, to
  // emulate a native request whose promise never settles.
  const cdp=await context.newCDPSession(page);
  const tree=(await cdp.send('Page.getFrameTree')).frameTree;
  const world=await cdp.send('Page.createIsolatedWorld',{frameId:tree.frame.id,worldName:'chaoxing-chapter-player-v1'});
  const evaluate=expression=>cdp.send('Runtime.evaluate',{contextId:world.executionContextId,expression,returnByValue:true});
  await evaluate('globalThis.playCalls=0;HTMLMediaElement.prototype.play=function(){playCalls++;return new Promise(()=>{});}');
  assert.equal((await success('play_video',target)).outcome,'timeout');
  assert.equal((await success('video_status',target)).paused,true);
  assert.equal((await evaluate('playCalls')).result.value,1);
  await cdp.detach();
 });
 await fixture('no-user-gesture-required',async({context,page,inspect,success,refused,args})=>{
  await page.evaluate(()=>{
   const video=document.querySelector('video');
   const wrap=document.createElement('div');wrap.className='video-js';video.replaceWith(wrap);wrap.append(video);
   wrap.insertAdjacentHTML('beforeend','<label>公网1<input name="ans-vjserrdisplay-opt" type="radio" checked></label><label>公网2<input name="ans-vjserrdisplay-opt" type="radio"></label>');
   video.src='data:video/mp4;base64,AAAA';
  });
  await page.waitForFunction(()=>document.querySelector('video').error!==null);
  const target=args((await inspect())[0]);
  const failed=await success('video_status',target);
  assert.equal(failed.media_error,4);assert.equal(failed.source_protocol,'other');
  assert.ok(['network','decode','format_or_source','other'].includes(failed.media_error_category));
  assert.doesNotMatch(JSON.stringify(failed),/data:video|base64/);
  const outcome=await success('video_alternate_line',target);
  assert.equal(outcome.outcome,'requested');assert.equal(outcome.reinspect_required,true);
  assert.deepEqual(outcome.media_network,{status:'uncertain'});
  assert.equal(await page.locator('input[name="ans-vjserrdisplay-opt"]').nth(1).isChecked(),true);
  await page.evaluate(()=>{
   const video=document.querySelector('video');
   for(const [index,radio] of [...document.querySelectorAll('input[name="ans-vjserrdisplay-opt"]')].entries()){
    radio.addEventListener('click',()=>{video.src='/synthetic-player-media?signature=secret-media-path&line='+(index+1);});
   }
  });
  const readyError=()=>page.waitForFunction(()=>document.querySelector('video').error?.code===4);
  const line1=await success('video_alternate_line',{...target,line:'公网1'});
  assert.equal(line1.outcome,'requested');assert.equal(line1.reinspect_required,true);
  assert.deepEqual(line1.media_network,{status:'observed',http_status:403,content_type:'html',
   range_valid:true,content_range_valid:null,network_error:null});
  assert.doesNotMatch(JSON.stringify(line1),/secret|https:|synthetic-player-media/);
  await readyError();
  await refused('VIDEO_BINDING_CHANGED','video_status',target);
  const next=args((await inspect())[0]);
  const line2=await success('video_alternate_line',{...next,line:'公网2'});
  assert.equal(line2.outcome,'requested');assert.equal(line2.reinspect_required,true);
  assert.deepEqual(line2.media_network,{status:'observed',http_status:null,content_type:null,
   range_valid:true,content_range_valid:null,network_error:'net::ERR_CONNECTION_RESET'});
  await readyError();
  const latest=args((await inspect())[0]);
  const active=await success('video_alternate_line',{...latest,line:'公网2'});
  assert.equal(active.outcome,'unavailable');
  assert.deepEqual(active.media_network,{status:'uncertain'});

  // Lose the response after dispatching one native click on the exact
  // session that enabled Network. Abort must still unhook and detach it.
  const originalSession=context.newCDPSession;
  let watched,dispatches=0,detached=0;
  context.newCDPSession=async function(target){
   const cdp=await originalSession.call(this,target);
   const send=cdp.send.bind(cdp);
   const detach=cdp.detach.bind(cdp);
   cdp.send=async(method,params)=>{
    if(method==='Network.enable')watched=cdp;
    if(method==='Runtime.evaluate'&&params.expression.includes('"mode":"line"')){
     assert.equal(cdp,watched);
     dispatches++;
     await send(method,params);
     return new Promise(()=>{});
    }
    return send(method,params);
   };
   cdp.detach=async()=>{
    if(cdp===watched)detached++;
    return detach();
   };
   return cdp;
  };
  try{
   await assert.rejects(readers.playerControl(page,'student',generation,'video_alternate_line',
    {...latest,line:'公网1'}),{code:'VIDEO_OUTCOME_UNKNOWN',message:/inspect_page/});
  }finally{context.newCDPSession=originalSession;}
  assert.equal(dispatches,1);
  assert.equal(detached,1);
  for(const event of ['Network.requestWillBeSent','Network.responseReceived','Network.loadingFailed']){
   assert.equal(watched.listenerCount(event),0);
  }
  assert.equal(await page.locator('input[name="ans-vjserrdisplay-opt"]').first().isChecked(),true);
  await readyError();
  const beforeNavigation=args((await inspect())[0]);
  await page.evaluate(()=>{
   document.querySelectorAll('input[name="ans-vjserrdisplay-opt"]')[1].addEventListener('click',()=>{
    history.pushState({},'','#synthetic-navigation');
   },{once:true});
  });
  await refused('VIDEO_OUTCOME_UNKNOWN','video_alternate_line',{...beforeNavigation,line:'公网2'});
 });
 await fixture('user-gesture-required',async({context,page,inspect,success,args})=>{
  const player=args((await inspect())[0]);
  const cdp=await context.newCDPSession(page);
  const tree=(await cdp.send('Page.getFrameTree')).frameTree;
  const world=await cdp.send('Page.createIsolatedWorld',{frameId:tree.frame.id,worldName:'chaoxing-chapter-player-v1'});
  await cdp.send('Runtime.evaluate',{contextId:world.executionContextId,
   expression:"HTMLMediaElement.prototype.play=function(){return Promise.reject(new DOMException('blocked','NotAllowedError'))}"});
  const result=await success('play_video',player);
  assert.equal(result.outcome,'native_rejected');
  assert.equal(result.paused,true);
  await cdp.detach();
 });
 console.log('synthetic player checks passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
