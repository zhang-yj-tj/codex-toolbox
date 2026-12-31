'use strict';
const assert=require('node:assert/strict'),fs=require('fs'),path=require('path');const {spawn}=require('node:child_process');
const {Readable}=require('node:stream');const downloader=require('../../services/chaoxing-browser/downloads.cjs');
const {chromium}=require(process.argv[2]);const bridge=require('../../services/chaoxing-browser/bridge.cjs');const readers=require('../../services/chaoxing-browser/readers.cjs');
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aX1cAAAAASUVORK5CYII=','base64');
(async()=>{
 const context=await chromium.launchPersistentContext(process.argv[4],{executablePath:process.argv[3],headless:true,args:['--remote-debugging-port=0','--remote-debugging-address=127.0.0.1']});
 let writes=0,unsafe=false,tooLarge=false,invalidImage=false;const seen=[];
 try{
  await context.addCookies([{name:'_uid',value:'synthetic-account',domain:'.chaoxing.com',path:'/',secure:true}]);
  await context.route('**/*',route=>{
   const r=route.request();seen.push(r.url());if(r.method()!=='GET')writes++;
   const u=new URL(r.url());
   if(u.pathname==='/never.woff')return; // Simulate a font that never settles.
   if(u.pathname==='/static/question.png'||u.pathname==='/source.png')return route.fulfill({contentType:'image/png',body:invalidImage?Buffer.from('<html>not an image</html>'):png});
   if(u.pathname==='/ananas/status/fixture-object-123')return route.fulfill({contentType:'application/json',body:JSON.stringify({objectid:'fixture-object-123',filename:'scores.txt',length:tooLarge?5*1024*1024:14,download:unsafe?'https://outside.invalid/secret':'http://d0.cldisk.com/download/fixture?signature=secret-signature'})});
   if(u.pathname==='/resource/scores.txt')return route.fulfill({contentType:'text/plain; charset=utf-8',body:'A 10 20\nB 30 40\n'});
   if(u.pathname==='/broken.png')return route.fulfill({status:404,body:''});
   if(u.pathname==='/mooc2-ans/work/library/view-work')return route.fulfill({contentType:'text/html; charset=utf-8',body:`<!doctype html><title>预览详情</title><style>@font-face{font-family:pending;src:url('/never.woff')}body{font-family:pending}</style><h1>课程 作业预览</h1><div class="questionLi">题目一<img alt="题图" src="/static/question.png?signature=secret-signature" style="width:80px;height:50px"></div><a download href="/resource/scores.txt?signature=secret-signature">scores.txt</a><a href="/work/delete?id=fixture">bad.pdf</a><iframe src="/ananas/common-modules/attachment/insertCloud.html" style="width:500px;height:130px"></iframe>`});
   if(u.pathname==='/ananas/common-modules/attachment/insertCloud.html')return route.fulfill({contentType:'text/html; charset=utf-8',body:'<div class="attach" data="fixture-object-123">scores.txt</div>'});
   return route.fulfill({contentType:'text/html; charset=utf-8',body:'<title>作业列表</title><p>另一个课程页面</p>'});
  });
  const study=await context.newPage();await study.goto('https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId=fixture');
  await study.evaluate(()=>{const f=document.createElement('iframe');f.src='/ananas/modules/downloadfile/index-pc.html?v=fixture';f.style.cssText='width:300px;height:100px';f.setAttribute('module','insertdoc');f.setAttribute('data',JSON.stringify({objectid:'fixture-object-123',name:'resource.zip',download:1}));document.body.append(f);});
  const chapter=(await readers.resources(study,'student')).find(r=>r.label==='resource.zip');
  assert.ok(chapter&&chapter.download_available);
  const stagedir=path.resolve(process.argv[4],'downloads-fixture');fs.mkdirSync(stagedir);
  const operation_id='a'.repeat(32),stagefile=path.join(stagedir,'.cx-resource-'+operation_id+'.part');fs.writeFileSync(stagefile,'');
  let gets=0;
  const request=async(url,headers)=>{
   gets++;const meta=url.pathname.startsWith('/ananas/status/');
   const body=Buffer.from(meta?JSON.stringify({objectid:'fixture-object-123',filename:'resource.zip',length:14,download:'https://d0.cldisk.com/download/fixture?token=secret-signature'}):'12345678901234');
   const response=Readable.from([body.subarray(0,5),body.subarray(5)]);response.statusCode=200;response.headers={'content-type':meta?'application/json':'application/zip','content-length':String(body.length)};response.complete=true;return response;
  };
  const receipt=await downloader.downloadResource(study,'student',chapter.resource_id,{directory:stagedir,operation_id},request);
  assert.equal(gets,2);assert.equal(receipt.bytes,14);assert.equal(fs.readFileSync(stagefile,'utf8'),'12345678901234');assert.doesNotMatch(JSON.stringify(receipt),/secret-signature|cldisk/);
  const second_id='b'.repeat(32);fs.writeFileSync(path.join(stagedir,'.cx-resource-'+second_id+'.part'),'');
  let changedGets=0;const changedRequest=async(url,headers)=>{const response=await request(url,headers);if(++changedGets===2)await context.addCookies([{name:'_uid',value:'changed-account',domain:'.chaoxing.com',path:'/',secure:true}]);return response;};
  await assert.rejects(downloader.downloadResource(study,'student',chapter.resource_id,{directory:stagedir,operation_id:second_id},changedRequest),e=>e.code==='RESOURCE_NOT_FOUND');
  await context.addCookies([{name:'_uid',value:'synthetic-account',domain:'.chaoxing.com',path:'/',secure:true}]);
  await study.evaluate(()=>{for(let i=0;i<2;i++){const f=document.createElement('iframe');f.src='/ananas/common-modules/attachment/insertCloud.html';f.style.cssText='width:300px;height:100px';document.body.append(f);}});
  await study.waitForFunction(()=>[...document.querySelectorAll('iframe')].filter(f=>f.src.includes('insertCloud.html')).every(f=>f.contentDocument?.querySelector('.attach')));
  const duplicates=(await readers.resources(study,'student')).filter(r=>r.object_id==='fixture-object-123'&&!r.chapter);
  assert.equal(duplicates.length,2);assert.notEqual(duplicates[0].resource_id,duplicates[1].resource_id);
  await study.close();
  const preview=await context.newPage();await bridge.browse(preview,'teacher',{url:'https://mooc1.chaoxing.com/mooc2-ans/work/library/view-work?workId=fixture'});
  await preview.locator('img').waitFor();await preview.waitForFunction(()=>document.images[0].complete);
  const other=await context.newPage();await other.goto('https://mooc1.chaoxing.com/mycourse/other');
  const id=await readers.pageId(preview);
  assert.equal(await readers.selectById([other,preview],id),preview);
  const listing=await readers.listPages([other,preview],other);assert.equal(listing.pages.find(p=>p.page_id===id).url.includes('?'),false);
  const snap=await bridge.inspect(preview,context,'teacher');assert.equal(snap.page_id,id);assert.ok(snap.frames.some(f=>f.text.includes('题目一')));
  assert.equal(JSON.stringify(snap).includes('secret-signature'),false);
  assert.equal(snap.resources.filter(r=>r.kind==='image').length,1);assert.equal(snap.resources.filter(r=>r.kind==='attachment').length,1);assert.equal(snap.resources.filter(r=>r.kind==='file').length,1);
  await preview.evaluate(()=>{
   const video=document.createElement('video');video.style.cssText='width:200px;height:100px';
   video.src='https://outside.invalid/private.m3u8?token=secret-signature';document.body.append(video);
   const hidden=document.createElement('video');hidden.style.display='none';document.body.append(hidden);
   const file=document.createElement('iframe');file.setAttribute('objectid','fixture-object-123');
   file.src='/ananas/modules/file/view.html';file.style.cssText='width:200px;height:100px';document.body.append(file);
   const invalid=file.cloneNode();invalid.src='/ananas/modules/file/view.html?token=secret-signature';document.body.append(invalid);
   const native=document.createElement('iframe');native.src='/ananas/modules/downloadfile/index-pc.html?v=2026-1204-2000';
   native.setAttribute('data',JSON.stringify({objectid:'fixture-object-456',name:'resource.zip',download:1}));
   native.setAttribute('module','insertdoc');native.style.cssText='width:200px;height:100px';document.body.append(native);
   const restricted=native.cloneNode();restricted.setAttribute('data',JSON.stringify({objectid:'fixture-object-789',name:'restricted.zip',download:0}));document.body.append(restricted);
   const restrictedNoModule=restricted.cloneNode();restrictedNoModule.removeAttribute('module');document.body.append(restrictedNoModule);
  });
  const videoRows=readers.publicResources(await readers.resources(preview,'student'));
  const video=videoRows.filter(r=>r.kind==='video_diagnostic');
  assert.equal(video.length,1);assert.equal(video[0].download_available,false);
  assert.equal(videoRows.filter(r=>r.kind==='attachment').length,3);
  assert.ok(videoRows.some(r=>r.kind==='attachment'&&r.label==='resource.zip'));
  assert.equal(videoRows.some(r=>r.label==='restricted.zip'),false);
  await assert.rejects(readers.readResource(preview,'student',videoRows.find(r=>r.label==='resource.zip').resource_id),e=>e.code==='RESOURCE_DOWNLOAD_REQUIRED');
  assert.doesNotMatch(JSON.stringify(videoRows),/secret-signature|outside\.invalid|private\.m3u8/);
  await assert.rejects(readers.readResource(preview,'student',video[0].resource_id),e=>e.code==='VIDEO_DIAGNOSTIC_ONLY');
  assert.equal((await readers.resources(preview,'teacher')).some(r=>r.kind==='video_diagnostic'),false);
  await context.addCookies([{name:'_uid',value:'another-account',domain:'.chaoxing.com',path:'/',secure:true}]);
  await assert.rejects(readers.readResource(preview,'student',video[0].resource_id),e=>e.code==='RESOURCE_NOT_FOUND');
  await context.addCookies([{name:'_uid',value:'synthetic-account',domain:'.chaoxing.com',path:'/',secure:true}]);
  await preview.evaluate(()=>{document.images[0].style.transform='scale(.5)';const cover=document.createElement('div');cover.id='fixed-occluder';cover.style.cssText='position:fixed;inset:0;background:#000;z-index:2147483647';document.body.append(cover);});
  const sourceImage=snap.resources.find(r=>r.kind==='image');
  const image=await readers.readResource(preview,'teacher',sourceImage.resource_id);
  assert.deepEqual(Buffer.from(image.data,'base64'),png);assert.equal(image.diagnostics.method,'source-bytes');assert.equal(image.diagnostics.page_composited,false);
  const repeated=await readers.readResource(preview,'teacher',sourceImage.resource_id);assert.equal(repeated.sha256,image.sha256);
  assert.equal(await preview.locator('#fixed-occluder').count(),1);assert.equal(await preview.locator('img').evaluate(el=>el.style.transform),'scale(0.5)');
  invalidImage=true;await assert.rejects(readers.readResource(preview,'teacher',sourceImage.resource_id),e=>e.code==='IMAGE_FORMAT_UNSUPPORTED');invalidImage=false;
  // Cross-origin image bytes use the same credential-free bounded transport.
  await preview.evaluate(()=>{const el=new Image();el.alt='CDN image';el.style.cssText='width:80px;height:50px';el.src='https://p.ananas.chaoxing.com/source.png?signature=secret-signature';document.body.append(el);});
  await preview.waitForFunction(()=>document.images[1].complete);
  const cross=(await readers.resources(preview,'teacher')).find(r=>r.kind==='image'&&r.index===1);
  let crossReads=0;const crossImage=await readers.readResource(preview,'teacher',cross.resource_id,async(url,limit)=>{crossReads++;assert.equal(new URL(url).hostname,'p.ananas.chaoxing.com');assert.equal(limit,4*1024*1024);return {bytes:png,mime:'application/octet-stream'};});
  assert.deepEqual(Buffer.from(crossImage.data,'base64'),png);assert.equal(crossReads,1);
  const started=Date.now();const screenshot=await readers.capture(preview);assert.ok(Date.now()-started<6000);assert.equal(screenshot.diagnostics.method,'cdp');assert.equal(screenshot.diagnostics.fonts_status,'loading');
  const direct=snap.resources.find(r=>r.kind==='file');assert.equal((await readers.readResource(preview,'teacher',direct.resource_id)).text,'A 10 20\nB 30 40\n');
  const attachment=snap.resources.find(r=>r.kind==='attachment');let downloads=0;
  const fetchFixture=async(url,limit)=>{downloads++;assert.ok(url.startsWith('https://d0.cldisk.com/'));assert.equal(limit,4*1024*1024);return {bytes:Buffer.from('A 10 20\n'),mime:'text/plain'};};
  assert.equal((await readers.readResource(preview,'teacher',attachment.resource_id,fetchFixture)).text,'A 10 20\n');
  unsafe=true;await assert.rejects(readers.readResource(preview,'teacher',attachment.resource_id,fetchFixture),e=>e.code==='RESOURCE_ORIGIN_UNSUPPORTED');unsafe=false;
  tooLarge=true;await assert.rejects(readers.readResource(preview,'teacher',attachment.resource_id,fetchFixture),e=>e.code==='RESOURCE_TOO_LARGE');tooLarge=false;assert.equal(downloads,1);
  assert.throws(()=>readers.cdnURL('http://127.0.0.1/file'),e=>e.code==='RESOURCE_ORIGIN_UNSUPPORTED');
  // d0 and p only, HTTPS and the native static raster shape. Both the snapshot
  // and its later read must be scoped to this teacher and unguessable ID.
  const disk='https://d0.cldisk.com/star4/'+'da12'.repeat(8)+'/response_12.png';
  const invalidDisk=[disk+'?token=private',disk+'#ref',disk.replace('https:','http:'),disk.replace('d0.','d1.'),
    disk.replace('d0.','untrusted.'),disk.replace('.com/','.com.example.org/'),disk.replace('.com/','.com:8443/'),
    disk.replace('star4','star5'),disk.replace('response_12.png','save.png'),disk.replace('response_12.png','file.py'),
    disk.replace('response_12.png','nested/a.png'),disk.replace('da12'.repeat(8),'short'),disk.replace('d0.','demo@d0.')];
  const diskProof=await readers.answerSnapshot(context,preview.url(),await readers.pageSession(preview),'e'.repeat(64),
    [disk,...invalidDisk].map(source=>({kind:'image',number:1,part:'response',source})).concat([{kind:'file',number:1,part:'response',source:disk}]));
  assert.equal(diskProof.resources.length,1);
  assert.equal(diskProof.unavailable,invalidDisk.length+1);
  assert.ok(diskProof.unavailable_shapes.some(s=>s.provider==='CLOUD_DISK'));
  assert.ok(diskProof.unavailable_shapes.some(s=>s.provider==='CLOUD_DISK_DOWNLOAD'));
  assert.doesNotMatch(JSON.stringify(diskProof),/private|da12|https?:|demo@|response_12/);
  const roles=['D0','D1','D9','D_NUMBER','P1','IMAGE','S_NUMBER','NESTED','OTHER'];
  const rejected=['d0','d1','d9','d1234','p1','img5','s2','d0.neverexpose','neverexpose'];
  const diagnostic=await readers.answerSnapshot(context,preview.url(),await readers.pageSession(preview),'a'.repeat(64),
    rejected.map(host=>({kind:'image',number:1,part:'response',source:disk.replace('d0.',host+'.')+'?sig=private'})));
  assert.deepEqual(diagnostic.resources,[]);
  assert.deepEqual(diagnostic.unavailable_shapes.map(s=>s.disk_host),roles);
  assert.doesNotMatch(JSON.stringify(diagnostic),/cldisk|private|da12|d1234|neverexpose|https?:|response_12/);
  assert.equal(diskProof.unavailable_shapes.find(s=>s.provider==='OTHER').disk_host,undefined);
  const diskPage=await readers.selectById(context.pages(),diskProof.page_id);
  const diskPng=Buffer.from(await preview.evaluate(()=>{
   const c=document.createElement('canvas');c.width=1;c.height=1;return c.toDataURL().split(',')[1];
  }),'base64');
  let diskGets=0;
  const diskImage=await readers.readResource(diskPage,'teacher',diskProof.resources[0].resource_id,async(url,limit,redirects)=>{
   assert.equal(url,disk);assert.equal(redirects,0);assert.equal(limit,4*1024*1024);diskGets++;
   return {bytes:diskPng,mime:'image/png'};
  });
  assert.equal(diskGets,1);assert.equal(diskImage.width,1);assert.equal(diskImage.height,1);
  assert.deepEqual(Buffer.from(diskImage.data,'base64'),diskPng);
  const pic=disk.replace('d0.','p.');
  const rejectedPics=[...invalidDisk.map(v=>v.replace('d0.','p.')),pic.replace('p.','p0.'),pic.replace('p.','p1234.'),
   pic.replace('p.','evil.p.'),pic.replace('p.','p1.'),pic.replace('p.','p9.'),pic.replace('p.','p@p.'),
   pic.replace('p.','p-alt.'),pic.replace('/response_12.png','/callback.jpg')];
  const safePics=await readers.answerSnapshot(context,preview.url(),await readers.pageSession(preview),'f'.repeat(64),
    [pic,...rejectedPics].map(source=>({kind:'image',number:1,part:'response',source})).concat([{kind:'file',number:1,part:'response',source:pic}]));
  assert.equal(safePics.resources.length,1);
  assert.equal(safePics.unavailable,rejectedPics.length+1);
  assert.ok(safePics.unavailable_shapes.some(v=>v.disk_host==='P_NUMBER'));
  assert.throws(()=>readers.cdnURL(pic),e=>e.code==='RESOURCE_ORIGIN_UNSUPPORTED');
  const picPage=await readers.selectById(context.pages(),safePics.page_id);
  const picImage=await readers.readResource(picPage,'teacher',safePics.resources[0].resource_id,async(url,limit,redirects,family,staticAnswerImage)=>{
   assert.equal(url,pic);assert.equal(redirects,0);assert.equal(limit,4*1024*1024);assert.equal(staticAnswerImage,true);
   return {bytes:diskPng,mime:'image/png'};
  });
  assert.deepEqual(Buffer.from(picImage.data,'base64'),diskPng);
  await picPage.close();
  await diskPage.close();
  const count=seen.length;await assert.rejects(readers.readResource(preview,'teacher','https://outside.invalid/file'),e=>e.code==='RESOURCE_NOT_FOUND');assert.equal(seen.length,count);
  assert.equal(bridge.readURL('https://mooc1.chaoxing.com/mooc2-ans/work/library/delete'),false);
  assert.equal(bridge.readURL('https://mooc1.chaoxing.com/mooc2-ans/work/library/view-work-evil'),false);
  const port=fs.readFileSync(process.argv[4]+'/DevToolsActivePort','utf8').split(/\r?\n/)[0];
  const child=async(operation,args)=>new Promise((resolve,reject)=>{const p=spawn(process.execPath,[require.resolve('../../services/chaoxing-browser/bridge.cjs'),process.argv[2]],{stdio:['pipe','pipe','pipe']});let out='';p.stdout.on('data',v=>out+=v);p.on('error',reject);p.on('close',()=>{try{resolve(JSON.parse(out));}catch{reject(new Error('Invalid fixture bridge response'));}});p.stdin.end(JSON.stringify({endpoint:'http://127.0.0.1:'+port,role:'teacher',operation,args}));});
  const fresh=await child('inspect',{page_id:id});assert.equal(fresh.ok,true);assert.equal(fresh.result.page_id,id);assert.ok(fresh.result.frames.some(f=>f.text.includes('题目一')));
  const shot=await child('screenshot',{page_id:id});assert.equal(shot.ok,true);assert.equal(shot.result.diagnostics.method,'cdp');
  const read=await child('read_resource',{page_id:id,resource_id:direct.resource_id});assert.equal(read.ok,true);assert.equal(read.result.text,direct.text||'A 10 20\nB 30 40\n');
  assert.equal((await child('inspect',{page_id:'nonexistent-page-id'})).code,'PAGE_NOT_FOUND');
  await context.addCookies([{name:'_uid',value:'different-account',domain:'.chaoxing.com',path:'/',secure:true}]);
  await assert.rejects(readers.readResource(preview,'teacher',direct.resource_id),e=>e.code==='RESOURCE_NOT_FOUND');
  assert.equal(writes,0);console.log(JSON.stringify({ok:true,explicit_tab:true,resources:true,screenshot_without_font_wait:true,stale_resource_refused:true,unsafe_origin_refused:true,writes}));
 }finally{await context.close();}
})().catch(e=>{console.error(e.stack);process.exitCode=1;});
