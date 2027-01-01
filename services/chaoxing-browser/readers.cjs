'use strict';
// Resources and native chapter controls scoped to this owned page.
const crypto=require('node:crypto');
const https=require('node:https');
const dns=require('node:dns');
const net=require('node:net');
const {watchPlayerNetwork}=require('./player-network.cjs');
const LIMIT=4*1024*1024;
class ReadError extends Error {constructor(code,message){super(message);this.code=code;}}
// In the portal's schedule frame Playwright can return undefined for objects
// and arrays, even when evaluating a scalar works. Only transport JSON text.
function frameData(raw, valid){
 let data;
 try{if(typeof raw==='string')data=JSON.parse(raw);}catch{}
 if(!data||!valid(data))throw new ReadError('PAGE_NOT_READY','The page did not return a complete read snapshot');
 return data;
}
const hash=v=>crypto.createHash('sha256').update(JSON.stringify(v)).digest('hex');
const families=['chaoxing.com','xuexitong.com'];
function platformFamily(host){
 const domain=String(host||'').toLowerCase().replace(/^\./,'');
 if(domain.length>253||!domain.split('.').every(label=>/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label)))return null;
 return families.find(family=>domain===family||domain.endsWith('.'+family))||null;
}
const owned=raw=>{try{const u=new URL(raw);return u.protocol==='https:'&&!u.username&&!u.password&&(!u.port||u.port==='443')&&!u.hostname.startsWith('.')&&!!platformFamily(u.hostname);}catch{return false;}};
const providerCookies=cookies=>cookies.filter(cookie=>platformFamily(cookie.domain));
function uidApplies(cookie){
 if(cookie.partitionKeyOpaque)return false;
 if(!cookie.partitionKey)return true;
 // A cookie partition used under another top-level site is not an account
 // identity for this site's own page. Preserve it in the raw checkpoint.
 return typeof cookie.partitionKey==='string'&&owned(cookie.partitionKey)&&
   platformFamily(new URL(cookie.partitionKey).hostname)===platformFamily(cookie.domain);
}
const uidCookies=cookies=>providerCookies(cookies).filter(cookie=>/^_?uid$/i.test(cookie.name)&&typeof cookie.value==='string'&&cookie.value.length>0&&uidApplies(cookie));
function accountIdentity(cookies,family){
 const root=platformFamily(family);
 const values=[...new Set(uidCookies(cookies).filter(cookie=>platformFamily(cookie.domain)===root).map(cookie=>cookie.value))].sort();
 return {session:values.length===1?hash([root,values]):null,present:values.length>0,conflict:values.length>1};
}
async function pageSession(page,context=page.context()){
 const family=owned(page.url())?platformFamily(new URL(page.url()).hostname):null;
 const identity=accountIdentity(await context.cookies(),family);
 if(identity.conflict)throw new ReadError('SESSION_UID_CONFLICT','Multiple different UID values were found in the selected official site family');
 return identity.session;
}
const publicURL=raw=>{const u=new URL(raw);return u.origin+u.pathname;};
function directFileURL(raw){
 if(!owned(raw))return false;
 const u=new URL(raw);
 return /^\/(?:resources?|downloads?|files?|ananas\/(?:download|file|origin)|star\/origin|ueditorupload\/download)(?:\/|$)/i.test(u.pathname)&&!/delete|remove|submit|save|update|logout|markscore|returnwork|publish/i.test(u.pathname+u.search);
}
function studentResourceOrigin(raw){
 if(!owned(raw))return false;
 const u=new URL(raw), family=platformFamily(u.hostname);
 return ['mooc1.'+family,'mooc2-ans.'+family].includes(u.hostname);
}
function studentResourcePage(raw){
 return studentResourceOrigin(raw)&&/^\/(?:mycourse\/studentstudy|visit\/stucoursemiddle|mooc2-ans\/mycourse\/studentcourse|mooc2\/work\/list|mooc-ans\/mooc2\/work\/task)\/?$/.test(new URL(raw).pathname);
}
function progressiveVideoURL(raw,frameURL){
 if(!studentResourceOrigin(frameURL)||!directFileURL(raw))return false;
 const u=new URL(raw);
 return u.origin===new URL(frameURL).origin&&!u.search&&!u.hash&&
   /^\/[a-z0-9_./-]+\.mp4$/i.test(u.pathname);
}
const ids=new WeakMap();
async function pageId(page){
 if(ids.has(page))return ids.get(page);
 const cdp=await page.context().newCDPSession(page);
 try{const r=await cdp.send('Target.getTargetInfo');ids.set(page,r.targetInfo.targetId);return r.targetInfo.targetId;}finally{await cdp.detach();}
}
async function selectById(pages,id){
 if(typeof id!=='string'||!/^[a-zA-Z0-9_-]{8,128}$/.test(id))throw new ReadError('PAGE_NOT_FOUND','Use a page_id returned by list_pages');
 for(const page of pages)if(await pageId(page)===id)return page;
 throw new ReadError('PAGE_NOT_FOUND','The selected owned page no longer exists; list pages again');
}
async function listPages(pages,active){
 return {pages:await Promise.all(pages.map(async p=>({page_id:await pageId(p),url:publicURL(p.url()),title:(await p.title()).slice(0,300),active:p===active}))),selection_required:!active&&pages.length>1};
}
// Preserve only inert, scoped pointers across the one-shot bridge calls.
// No provider HTML, automatic asset loads, scripts, links or grading controls.
// Only the fixed origin family and static /star4/digest/raster-file
// template observed under native answer headers and labelled DDs. A different
// endpoint, image query, userinfo or redirect never inherits its read grant.
function nativePicture(url){
 return !url.search && !url.hash && !url.username && !url.password && url.protocol==='https:' && !url.port &&
   (url.hostname==='d0.cldisk.com' || url.hostname==='p.cldisk.com' || /^(?:p|image|img)\.ananas\.(?:chaoxing\.com|xuexitong\.com)$/i.test(url.hostname)) &&
   /^\/star4\/[a-f0-9]{24,64}\/[a-z0-9_-][a-z0-9_.-]{0,171}\.(?:png|jpe?g|gif|webp)$/i.test(url.pathname) &&
   !url.pathname.includes('..') && !/(?:^|[-_/.])(?:submit|save|delete|logout|redirect|update|returnwork|publish|score|grade|write|callback)(?:[-_/.]|$)/i.test(url.pathname);
}
// Report only a predefined host category. This classification grants no
// access; neither a free-form subdomain nor a tenant label is returned.
function diskHostRole(host){
 const label=host.slice(0,-'.cldisk.com'.length);
 if(label.includes('.'))return 'NESTED';
 if(/^d[0-9]$/.test(label))return label.toUpperCase();
 if(/^d[0-9]+$/.test(label))return 'D_NUMBER';
 if(label==='p')return 'P_IMAGE';
 if(/^p[0-9]$/.test(label))return label.toUpperCase();
 if(/^p[0-9]+$/.test(label))return 'P_NUMBER';
 if(/^(?:img|image)[0-9]*$/.test(label))return 'IMAGE';
 if(/^s[0-9]+$/.test(label))return 'S_NUMBER';
 return 'OTHER';
}
function reviewAssets(target,assets){
 const origin=new URL(target).origin;
 const report=[];
 const list=assets.filter(item=>{
  if(item.kind==='attachment')return /^[a-zA-Z0-9_-]{8,128}$/.test(item.object_id);
  const url=new URL(item.source);
  // The provider's download host is not a session origin. Only a static
  // native raster on that exact host is eligible for an inert answer snapshot.
  const known=owned(item.source) || (item.kind==='image' && nativePicture(url));
  const action=!!url.search && /(?:action|submit|save|delete|logout|redirect|callback|grade|score|write|returnwork)/i.test(url.search);
  const accepted=known && (item.kind==='file'?url.origin===origin&&directFileURL(url.href):item.kind==='image'&&!action&&
   (url.origin===origin?directFileURL(url.href)||/^\/(?:images?|static|ueditorupload|assets)\/[a-z0-9_./-]+\.(?:jpg|jpeg|webp|png|gif)$/i.test(url.pathname):
    /^(?:p\d+|image\d*|img\d*|d\d+|s\d+)\.(?:chaoxing\.com|xuexitong\.com)$/i.test(url.hostname) ||
    nativePicture(url) || /^(?:p|image|img)\.ananas\.(?:chaoxing\.com|xuexitong\.com)$/i.test(url.hostname) &&
      /^\/(?:star\d*\/(?:origin|thumb|image)|ananas\/origin)\/[a-z0-9_./-]{6,512}$/i.test(url.pathname)));
  if(!accepted && report.length<32){
   // Never return a hostname, free-form path component, signed field, URL,
   // object id or query value. Only fixed hosts and media-template roles.
   const family=platformFamily(url.hostname);
   const possible=/^[a-z0-9-]+(?:\.[a-z0-9-]+)*\.cldisk\.com$/i.test(url.hostname);
   const sub=family?url.hostname.slice(0,-family.length-1):'';
   const type=url.origin===origin?'SAME':family?/^(?:p|img|image)\.ananas$/i.test(sub)?'ANANAS_PICTURE':
     /^p\d*$/.test(sub)?'PICTURE':/^(?:img|image)\d*$/.test(sub)?'IMAGE':/^(?:mooc\d+(?:-ans)?|mooc|work)$/.test(sub)?'MOOC':
     /^((?:p\d*|img\d*|image\d*)\.(?:ananas|pan|cloud|disk|yd))$/.test(sub)?'PLATFORM_CDN':'PLATFORM':
     url.hostname==='d0.cldisk.com'?'CLOUD_DISK_DOWNLOAD':possible?'CLOUD_DISK':'OTHER';
   const vocab=['star','star1','star2','star3','star4','star5','star6','ananas','origin','thumb','image','img','images','static',
     'ueditorupload','assets','upload','ueditor','url','asset','preview','view','show','download','file','files','resource','resources',
     'raw','full','original','previewimage','attachment','resize','object','thumbnail','status','photo','work','common','workanswer','worksubmit','data','open','answer','ans','pic'];
   const tokens=url.pathname.split('/').slice(1,8).map(v=>{
     if(vocab.includes(v.toLowerCase()))return v.toLowerCase();
     if(/^[a-fA-F0-9]{24,64}$/.test(v))return 'DIGEST';
     if(/^\d{1,4}[_x]\d{1,4}$/.test(v))return 'DIMENSION';
     if(/\.(?:jpe?g|png|gif|bmp|webp)$/i.test(v))return 'IMAGE_FILE';
     if(/^\d+$/.test(v))return 'NUMBER';
     return !v?'EMPTY':v.length<=15?'SHORT':v.length<=40?'MEDIUM':'LONG';
   });
   const query=[...url.searchParams.keys()].slice(0,10).map(k=>
     /^(?:width|height|size|quality|resize|imageView|thumbnail|rw|w|h|type|format)$/i.test(k)?'IMAGE':
     /^(?:enc|token|sig|key|auth|signature|timestamp|expires|sign|t|v)$/i.test(k)?'SIGNED':
     /^(?:objectid|id|fileid|resourceid|imageid|object|file|fid|uuid)$/i.test(k)?'OBJECT':'OTHER');
   report.push({number:item.number,part:item.part,kind:item.kind,
    protocol:url.protocol==='https:'?'HTTPS':url.protocol==='http:'?'HTTP':url.protocol==='data:'?'INLINE':'OTHER',
    provider:type,...(possible?{disk_host:diskHostRole(url.hostname)}:{}),segments:family||possible?tokens:[],keys:family||possible?query:[],
    credentials:Number(!!(url.username||url.password)),port:Number(!!url.port),
    cause:!known?'ORIGIN':action?'QUERY':url.origin===origin?'SAME_PATH':'STATIC_PATH'});
  }
  return accepted;
 });
 return {list,report};
}
async function answerSnapshot(context,target,identity,snapshot,assets){
 const origin=new URL(target).origin;
 const {list,report}=reviewAssets(target,assets);
 if(!list.length)return {resources:[],unavailable:assets.length,unavailable_shapes:report};
 const tab=await context.newPage();
 try{
  const location=origin+'/#review-snapshot-'+snapshot;
  const content=JSON.stringify({identity,snapshot,list}).replaceAll('<','\\u003c');
  await tab.route('**/*',route=>{
   const req=route.request();
   if(req.frame()!==tab.mainFrame()||!req.isNavigationRequest()||req.url()!==origin+'/'||req.method()!=='GET')return route.abort();
   return route.fulfill({status:200,headers:{'Content-Type':'text/html;charset=utf-8','Cache-Control':'no-store',
    'Content-Security-Policy':"default-src 'none'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    'Referrer-Policy':'no-referrer'},body:'<!doctype html><title>只读作答材料</title><p>只读作答材料</p><template id="review-materials">'+content+'</template>'});
  });
  await tab.goto(location,{waitUntil:'domcontentloaded',timeout:4500});
  await tab.unroute('**/*');
  const items=await resources(tab,'teacher',identity);
  if(items.length!==list.length)throw new ReadError('RESOURCE_NOT_FOUND','Static reference mismatch');
  return {page_id:await pageId(tab),resources:publicResources(items),unavailable:assets.length-items.length,unavailable_shapes:report};
 }catch{
  await tab.close({runBeforeUnload:false}).catch(()=>{});
  return null;
 }
}
async function resources(page,role,expectedIdentity){
 const pid=await pageId(page);const identity=await pageSession(page);const result=[];
 if(expectedIdentity!==undefined&&identity!==expectedIdentity)throw new ReadError('PAGE_NOT_READY','Account identity changed while reading the page');
 for(const [frame_index,frame] of page.frames().entries()){
  if(!owned(frame.url()))continue;
  // A child document may have visible elements even when its iframe is hidden.
  let frameVisible=true;
  for(let f=frame;role==='student'&&f!==page.mainFrame();f=f.parentFrame()){
   if(!f){frameVisible=false;break;}
   try{
    const element=await f.frameElement();
    try{
     if(!await element.evaluate(el=>!!el.getClientRects().length&&getComputedStyle(el).visibility==='visible'&&
       (!el.checkVisibility||el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})))){
      frameVisible=false;break;
     }
    }finally{await element.dispose();}
   }catch{frameVisible=false;break;}
  }
  if(role==='teacher'&&identity&&frame===page.mainFrame()&&/^#review-snapshot-[a-f0-9]{64}$/.test(new URL(frame.url()).hash)){
   const doc=frameData(await frame.evaluate(()=>document.querySelector('template#review-materials')?.content.textContent),
      x=>Array.isArray(x.list)&&x.list.length<=100);
   if(doc.identity!==identity||new URL(frame.url()).hash!=='#review-snapshot-'+doc.snapshot)continue;
   for(const [index,r] of doc.list.entries()){
    if(!['attachment','image','file'].includes(r.kind)||
        (r.kind==='attachment'?!/^[a-zA-Z0-9_-]{8,128}$/.test(r.object_id):!owned(r.source)&&!(r.kind==='image' && nativePicture(new URL(r.source)))) ||
        (r.kind==='file'&&!directFileURL(r.source)))continue;
    const resource_id=hash([pid,role,identity,frame.url(),index,r]);
    result.push({...r,label:'第'+r.number+'题'+(({response:'作答',prompt:'题干',reference:'参考',option:'选项'})[r.part]||'未分类')+(r.kind==='image'?'图片':'附件'),
      resource_id,frame,frame_index,page_id:pid,snapshot:true});
   }
   continue;
  }
  const rows=frameData(await frame.evaluate(includeVideo=>{
   const visible=el=>!!el.getClientRects().length&&getComputedStyle(el).visibility==='visible';const out=[];
   const downloadVisible=el=>visible(el)&&(!el.checkVisibility||el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));
   [...document.images].forEach((el,index)=>{const r=el.getBoundingClientRect();if(visible(el)&&r.width>=32&&r.height>=20)out.push({kind:'image',index,source:el.currentSrc||el.src,label:el.alt||'图片',loaded:el.complete&&el.naturalWidth>0,width:el.naturalWidth,height:el.naturalHeight});});
   [...document.querySelectorAll('.attach[data],.attachNew span[data],.attachment-generate-div .attach-item[data]')].forEach((el,index)=>{
    const object_id=el.getAttribute('data');if(visible(el)&&/^[a-zA-Z0-9_-]{8,128}$/.test(object_id||''))out.push({kind:'attachment',index,object_id,label:(el.innerText||el.textContent||el.getAttribute('title')||'附件').trim().slice(0,250)});
   });
   const links=[...document.querySelectorAll('a[href]')];
   links.forEach((el,index)=>{if(visible(el)&&(el.hasAttribute('download')||/\.(txt|csv|json|pdf|docx?|xlsx?|pptx?|zip)(?:$|[?#])/i.test(el.textContent||'')||/attachment|download/i.test(el.className)))out.push({kind:'file',index,source:el.href,label:(el.innerText||el.getAttribute('download')||'附件').trim().slice(0,250)});});
   // The native file module carries the objectid on the iframe itself. Its
   // static viewer is never treated as the file or fetched as a download.
   if(includeVideo) [...document.querySelectorAll('iframe[objectid][src]')].forEach((el,index)=>{
    const raw=el.getAttribute('src')||'', id=el.getAttribute('objectid')||'';
    if(!downloadVisible(el)||el.hasAttribute('srcdoc')||!/^\/[a-z0-9_./-]+$/i.test(raw)||
       !/^\/ananas\/(?:common-)?modules\/file\/[a-z0-9_-]{1,64}\.html?$/i.test(raw)||
       !/^[a-zA-Z0-9_-]{8,128}$/.test(id))return;
    out.push({kind:'attachment',index:'file-frame-'+index,object_id:id,viewer:el.src,chapter:true,label:'附件'});
   });
   // The native chapter downloadfile component reads a JSON data attribute
   // from its containing iframe; never execute the provider's attribute text.
   if(includeVideo) [...document.querySelectorAll('iframe[data][src]')].forEach((el,index)=>{
    let u, data;
    try { u=new URL(el.getAttribute('src'),location.href); data=JSON.parse(el.getAttribute('data')); } catch { return; }
    if(!downloadVisible(el)||el.hasAttribute('srcdoc')||u.origin!==location.origin||
       u.pathname!=='/ananas/modules/downloadfile/index-pc.html'||
       !data||typeof data!=='object'||Array.isArray(data)||
       !/^[a-zA-Z0-9_-]{8,128}$/.test(data.objectid||'')||
       (Object.hasOwn(data,'download')&&Number(data.download)!==1)||
       (el.getAttribute('module')==='insertdoc'&&Number(data.download)!==1))return;
    out.push({kind:'attachment',index:'download-frame-'+index,object_id:data.objectid,
      viewer:u.origin+u.pathname,chapter:true,label:typeof data.name==='string'?data.name.slice(0,250):'附件'});
   });
   // A visible native download link for the same direct source is required.
   // This is only a candidate until the downloaded container is validated.
   if(includeVideo) [...document.querySelectorAll('video')].forEach((el,index)=>{
    if(!visible(el))return;
    const source=el.currentSrc||(el.getAttribute('src')?el.src:el.querySelector('source')?.src)||'';
    const shape=!source?'none':source.startsWith('blob:')?'blob':source.startsWith('data:')?'inline':
      /\.m3u8(?:[?#]|$)/i.test(source)?'hls':/\.mpd(?:[?#]|$)/i.test(source)?'dash':
      /^https?:/i.test(source)?'http':'other';
    const encrypted=!!(el.mediaKeys||el.webkitKeys);
    const direct=shape==='http'&&!encrypted&&el.controls&&!el.srcObject&&!!el.getAttribute('src')&&
      el.src===source&&!el.querySelector('source')&&!el.controlsList?.contains('nodownload')&&
      downloadVisible(el)&&links.some(a=>a.hasAttribute('download')&&a.href===source&&downloadVisible(a));
    out.push({kind:'video_diagnostic',index,shape,encrypted,ready:el.readyState,...(direct?{source}:{})});
   });
   return JSON.stringify(out.slice(0,200));
  },role==='student'&&!!identity&&frameVisible),Array.isArray);
  for(const row of rows){
   const studentDownload=role==='student'&&!!identity&&frameVisible&&studentResourcePage(page.url())&&studentResourceOrigin(frame.url())&&
     platformFamily(new URL(frame.url()).hostname)===platformFamily(new URL(page.url()).hostname);
   if(row.kind==='video_diagnostic'){
    if(studentDownload&&progressiveVideoURL(row.source,frame.url()))row.kind='video';
    else delete row.source;
    row.label=row.kind==='video'?'视频（可检验的 MP4 下载）':'视频播放器（仅诊断）';
    row.resource_id=hash([pid,role,identity,page.url(),frame.url(),frame_index,row.kind,row.index,row.shape,row.encrypted,row.source]);
    result.push({...row,frame,frame_index,page_id:pid});continue;
   }
   if(row.kind==='image'&&new URL(frame.url()).pathname.startsWith('/ananas/common-modules/attachment/'))continue;
   if(row.kind==='file'&&!directFileURL(row.source))continue;
   row.resource_id=hash([pid,role,identity,frame.url(),frame_index,row.kind,row.index,row.source||row.object_id,
     ...(role==='student'&&row.kind==='attachment'?[page.url(),row.viewer]:[])]);
   result.push({...row,frame,frame_index,page_id:pid,download_available:studentDownload&&row.kind==='attachment'&&
     (!row.viewer||new URL(row.viewer).origin===new URL(frame.url()).origin)});
  }
 }
 return result;
}
function publicResources(rows){return rows.map(r=>({resource_id:r.resource_id,page_id:r.page_id,frame_index:r.frame_index,kind:r.kind,label:r.label,...(r.snapshot?{number:r.number,part:r.part}:r.kind==='video_diagnostic'||r.kind==='video'?{source_shape:r.shape,media_keys_present:r.encrypted,ready_state:r.ready,download_available:r.kind==='video'}:r.kind==='image'?{loaded:r.loaded,width:r.width,height:r.height}:r.download_available?{download_available:true}:{})}));}

const playerCommands=Object.freeze({play_video:'play',pause_video:'pause',video_status:'status',video_alternate_line:'line'});
const lineNames=Object.freeze(['公网1','公网2']);
function validPlayerArguments(role,operation,args){
 if(role!=='student'||!args||typeof args!=='object'||Array.isArray(args))return false;
 if(Object.keys(args).some(key=>key!=='page_id'&&key!=='resource_id'&&!(operation==='video_alternate_line'&&key==='line')))return false;
 return typeof args.page_id==='string'&&/^[a-zA-Z0-9_-]{8,128}$/.test(args.page_id)&&
   typeof args.resource_id==='string'&&/^[a-f0-9]{64}$/.test(args.resource_id)&&
   (!Object.hasOwn(args,'line')||lineNames.includes(args.line));
}
const chapterPage=url=>studentResourceOrigin(url)&&/^\/mycourse\/studentstudy\/?$/.test(new URL(url).pathname);
const chapterFrame=url=>studentResourceOrigin(url)&&/^\/(?:mooc-ans\/)?knowledge\/cards\/?$|^\/ananas\/(?:common-)?modules\/video\/(?:index|index-pc)\.html?$/.test(new URL(url).pathname);
const playerChanged=()=>new ReadError('VIDEO_BINDING_CHANGED','The original student chapter player is no longer bound; inspect the current page');

// Runs in a named Chromium isolated world. References and document lifetime
// survive separate bridge connections, with no DOM attributes or page scripts.
async function playerDocument({url,scope,mode,stamp,token,deadline,line,observe}){
 if(location.href!==url)return null;
 if(!globalThis.chapterPlayers){
  let documentId, account, nodes, documentRoot;
  const reset=()=>{
   documentId=crypto.randomUUID();nodes=new WeakMap();documentRoot=document.documentElement;
  };
  reset();
  for(const [target,event] of [[window,'pagehide'],[window,'popstate'],[window,'hashchange'],[window.navigation,'navigate']])
   target?.addEventListener(event,reset);
  const invalidate=records=>{
   for(const record of records){
    if(record.type==='attributes'){
     const video=record.target.closest('video');
     if(video)nodes.delete(video);
    }
    for(const removed of record.removedNodes){
     if(removed.nodeType!==Node.ELEMENT_NODE)continue;
     if(removed instanceof HTMLVideoElement)nodes.delete(removed);
     for(const video of removed.querySelectorAll('video'))nodes.delete(video);
    }
    if(record.type==='childList'&&[...record.addedNodes,...record.removedNodes].some(n=>n instanceof HTMLSourceElement)){
     const video=record.target.closest?.('video');
     if(video)nodes.delete(video);
    }
   }
  };
  const observer=new MutationObserver(invalidate);
  observer.observe(document,{subtree:true,childList:true,attributes:true,attributeFilter:['src']});
  globalThis.chapterPlayers=identity=>{
   invalidate(observer.takeRecords());
   if(account!==identity||documentRoot!==document.documentElement){reset();account=identity;}
   return {documentId,nodes};
  };
 }
 const visible=el=>el.isConnected&&!!el.getClientRects().length&&el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true});
 const state=globalThis.chapterPlayers(scope);
 if(mode==='document')return state.documentId;
 const frameVisible=()=>{
  for(let w=window;w!==w.top;w=w.parent){
   if(!w.frameElement||!visible(w.frameElement))return false;
  }
  return true;
 };
 if(!frameVisible())return null;
 const videos=[...document.querySelectorAll('video')].slice(0,200).filter(visible);
 if(mode==='bind'||mode==='lookup'){
  const tokens=[];
  for(const video of videos){
   let binding=state.nodes.get(video);
   if(mode==='bind'&&(!binding||binding.source!==video.srcObject)){
    binding={token:crypto.randomUUID(),source:video.srcObject};state.nodes.set(video,binding);
   }
   if(binding&&binding.source===video.srcObject)tokens.push(binding.token);
  }
  return {stamp:state.documentId,tokens};
 }
 if(state.documentId!==stamp||Date.now()>deadline)return null;
 const video=videos.find(el=>state.nodes.get(el)?.token===token&&state.nodes.get(el).source===el.srcObject);
 if(!video)return null;
 if(mode==='line'){
  // Resolve the visible native radio group inside the selected player.
  const player=video.closest('.video-js')||document;
  if(player.querySelectorAll('video').length!==1)return {outcome:'unavailable'};
  const radios=[...player.querySelectorAll('input[type="radio"][name="ans-vjserrdisplay-opt"]')]
   .filter(el=>visible(el)&&(el.closest('.video-js')||document)===player);
  const labels=radios.map(el=>[...(el.labels||[])].filter(label=>visible(label)&&player.contains(label))
   .map(label=>label.textContent.trim()));
  const index=labels.findIndex(names=>names.length===1&&names[0]===line);
  if(!video.error||radios.length!==2||index<0||labels.some(names=>names.length!==1)||
     !labels.some(names=>names[0]==='公网1')||!labels.some(names=>names[0]==='公网2')||
     radios[index].checked||radios[index].matches(':disabled'))return {outcome:'unavailable'};
  const requested={outcome:'requested',reinspect_required:true};
  // A CDP Media event has no element ID. Require the original element's
  // trusted loadstart as well as an unambiguous HTTP(S) currentSrc.
  const soleMedia=()=>document.querySelectorAll('audio,video').length===1;
  if(!observe||!soleMedia()||video.mediaKeys||video.srcObject){
   radios[index].click();
   return requested;
  }
  let source,ambiguous=false;
  const parents=[];
  for(let node=video;node;node=node.parentNode)parents.push(node);
  const changed=records=>{
   if(records.some(record=>[...record.removedNodes].some(node=>parents.includes(node))))ambiguous=true;
  };
  const observer=new MutationObserver(changed);
  observer.observe(document,{subtree:true,childList:true});
  const load=event=>{
   if(!event.isTrusted)return;
   if(event.target!==video||source!==undefined){ambiguous=true;return;}
   source=video.currentSrc;
  };
  document.addEventListener('loadstart',load,true);
  const started=Date.now();
  try{
   radios[index].click();
   await new Promise(resolve=>setTimeout(resolve,1200));
  }finally{
   document.removeEventListener('loadstart',load,true);
   changed(observer.takeRecords());
   observer.disconnect();
  }
  if(location.href!==url||globalThis.chapterPlayers(scope).documentId!==stamp||!frameVisible())return null;
  if(ambiguous||!visible(video)||!soleMedia()||video.mediaKeys||video.srcObject||
     !source||source!==video.currentSrc||source.length>16384||!/^https?:\/\//i.test(source))return requested;
  const ended=Date.now();
  const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(source.split('#',1)[0]));
  return {...requested,evidence:{source:[...new Uint8Array(hash)].map(byte=>byte.toString(16).padStart(2,'0')).join(''),
   started,ended}};
 }
 let outcome='observed';
 if(mode==='play'){
  let timer;
  try{
   outcome=await Promise.race([
    HTMLMediaElement.prototype.play.call(video).then(()=> 'applied',()=> 'native_rejected'),
    new Promise(resolve=>{timer=setTimeout(()=>resolve('timeout'),3000);})
   ]);
  }catch{outcome='native_rejected';}
  finally{clearTimeout(timer);}
 }else if(mode==='pause'){
  HTMLMediaElement.prototype.pause.call(video);
  outcome='applied';
 }
 const current=globalThis.chapterPlayers(scope);
 if(location.href!==url||current.documentId!==stamp||!frameVisible()||!visible(video)||
    current.nodes.get(video)?.token!==token||current.nodes.get(video).source!==video.srcObject)return null;
 const {paused,ended,seeking,currentTime,duration,readyState,error}=video;
 const message=String(error?.message||'').toLowerCase();
 const category=!error?null:/403|forbidden/.test(message)?'http_forbidden':
   /404|not found/.test(message)?'http_not_found':/certificate|ssl|tls/.test(message)?'tls':
   /mixed.content/.test(message)?'mixed_content':/network|connection|dns|http/.test(message)?'network':
   /decode|decoder/.test(message)?'decode':/demux|format|unsupported|source/.test(message)?'format_or_source':'other';
 const source=video.currentSrc||video.src||'';
 const protocol=/^https:/i.test(source)?'https':/^http:/i.test(source)?'http':/^blob:/i.test(source)?'blob':source?'other':'none';
 return {outcome,paused,ended,seeking,current_time:Number.isFinite(currentTime)?currentTime:null,
   duration:Number.isFinite(duration)?duration:null,ready_state:readyState,media_error:error?.code??null,
   media_error_category:category,source_protocol:protocol,network_state:video.networkState};
}

async function playerWorld(page,frame,use,signal){
 // A child in the parent's renderer uses that target's session. A child
 // in its own renderer has its own session. Duplicate frame URLs fail closed.
 const context=page.context();
 let root=frame, cdp;
 while(root){
  try{cdp=await context.newCDPSession(root===page.mainFrame()?page:root);break;}
  catch(error){if(!/does not have a separate CDP session/.test(error.message)||!root.parentFrame())throw error;root=root.parentFrame();}
 }
 let detach;
 const close=()=>detach??=bounded(cdp.detach(),2000,'PAGE_TIMEOUT').catch(()=>{});
 signal?.addEventListener('abort',close,{once:true});
 try{
  if(signal?.aborted)return null;
  const {frameTree}=await cdp.send('Page.getFrameTree');
  const chain=[];
  for(let f=frame;f!==root;f=f.parentFrame())chain.unshift(f);
  let tree=frameTree;
  const urlOf=f=>f.url+(f.urlFragment||'');
  if(urlOf(tree.frame)!==root.url())return null;
  for(const f of chain){
   const matches=(tree.childFrames||[]).filter(t=>urlOf(t.frame)===f.url());
   if(matches.length===1&&f.parentFrame().childFrames().filter(x=>x.url()===f.url()).length===1){tree=matches[0];continue;}
   if(!matches.length)return null;
   // The provider commonly embeds multiple players with the same URL. Match
   // the actual frame owner node in its parent document, never array order.
   const owner=await f.frameElement();
   try{
    const index=await owner.evaluate(el=>[...document.querySelectorAll('iframe,frame')].indexOf(el));
    if(index<0)return null;
    const parentWorld=await cdp.send('Page.createIsolatedWorld',{frameId:tree.frame.id,worldName:'chaoxing-chapter-player-v1'});
    const found=[];
    for(const candidate of matches){
     const {backendNodeId}=await cdp.send('DOM.getFrameOwner',{frameId:candidate.frame.id});
     const {object}=await cdp.send('DOM.resolveNode',{backendNodeId,executionContextId:parentWorld.executionContextId});
     const value=await cdp.send('Runtime.callFunctionOn',{objectId:object.objectId,
      functionDeclaration:"function(){return [...document.querySelectorAll('iframe,frame')].indexOf(this)}",returnByValue:true});
     await cdp.send('Runtime.releaseObject',{objectId:object.objectId}).catch(()=>{});
     if(value.result.value===index)found.push(candidate);
    }
    if(found.length!==1||await owner.evaluate(el=>[...document.querySelectorAll('iframe,frame')].indexOf(el))!==index)return null;
    tree=found[0];
   }finally{await owner.dispose();}
  }
  const {executionContextId}=await cdp.send('Page.createIsolatedWorld',{frameId:tree.frame.id,worldName:'chaoxing-chapter-player-v1'});
  if(signal?.aborted)return null;
  return await use(async args=>{
   if(signal?.aborted)return null;
   const reply=await cdp.send('Runtime.evaluate',{contextId:executionContextId,
    expression:'('+playerDocument.toString()+')('+JSON.stringify(args)+')',
    awaitPromise:true,returnByValue:true,userGesture:false});
   if(reply.exceptionDetails)return null;
   return reply.result.value;
  },cdp,tree.frame);
 }finally{
  signal?.removeEventListener('abort',close);
  await close();
 }
}

async function playerIdentity(page){
 try{return await pageSession(page);}
 catch(error){if(error.code==='SESSION_UID_CONFLICT')return null;throw error;}
}

async function playerBindings(page,role,generation,expectedIdentity,mode='bind'){
 const url=page.url();
 if(role!=='student'||!chapterPage(url))return [];
 const identity=await playerIdentity(page);
 if(identity!==expectedIdentity)return [];
 const page_id=await pageId(page);
 const scope=hash([page_id,role,generation,identity]);
 const documents=new Map();
 const root=page.mainFrame();
 const rootStamp=await playerWorld(page,root,run=>run({url,scope,mode:'document'}));
 if(!identity||!rootStamp)return [];
 documents.set(root,rootStamp);
 const rows=[];
 for(const [frame_index,frame] of page.frames().entries()){
  const frameURL=frame.url();
  if(frame!==page.mainFrame()&&(!chapterFrame(frameURL)||
      new URL(frameURL).origin!==new URL(url).origin))continue;
  const ancestors=[];
  let valid=true;
  for(let f=frame.parentFrame();f;f=f.parentFrame()){
   const parentURL=f.url();
   if(f!==root&&(!chapterFrame(parentURL)||new URL(parentURL).origin!==new URL(url).origin)){valid=false;break;}
   if(!documents.has(f))documents.set(f,await playerWorld(page,f,run=>run({url:parentURL,scope,mode:'document'})));
   const stamp=documents.get(f);
   if(!stamp){valid=false;break;}
   ancestors.push({frame:f,url:parentURL,stamp});
  }
  if(!valid)continue;
  const binding=await playerWorld(page,frame,run=>run({url:frameURL,scope,mode}));
  if(!binding)continue;
  for(const token of binding.tokens){
   const resource_id=hash([scope,url,frameURL,ancestors.map(a=>[a.url,a.stamp]),binding.stamp,token]);
   rows.push({resource_id,page_id,frame_index,frame,frameURL,stamp:binding.stamp,token,scope,ancestors});
  }
 }
 return page.url()===url&&await playerIdentity(page)===identity?rows:[];
}

async function playerResources(page,role,generation,identity){
 try{
  const rows=await bounded(playerBindings(page,role,generation,identity),5000,'PAGE_TIMEOUT');
  return rows.map(({resource_id,page_id,frame_index})=>({resource_id,page_id,frame_index,
   kind:'video_player',label:'章节视频播放器',playback_available:true}));
 }catch{return [];}
}

async function playerControl(page,role,generation,operation,args){
 const mode=Object.hasOwn(playerCommands,operation)?playerCommands[operation]:null;
 if(!validPlayerArguments(role,operation,args))throw playerChanged();
 const {page_id,resource_id,line='公网2'}=args;
 if(role!=='student'||!mode||page_id!==await pageId(page))throw playerChanged();
 const url=page.url();
 const identity=await playerIdentity(page);
 const rows=await bounded(playerBindings(page,role,generation,identity,'lookup'),5000,'PAGE_TIMEOUT');
 const item=rows.find(row=>row.resource_id===resource_id);
 if(!item)throw playerChanged();
 const current=async()=>{
  if(page.url()!==url||item.frame.url()!==item.frameURL||await pageSession(page)!==identity)return false;
  for(const ancestor of item.ancestors){
   if(await playerWorld(page,ancestor.frame,run=>run({url:ancestor.url,scope:item.scope,mode:'document'}))!==ancestor.stamp)return false;
  }
  return page.url()===url&&item.frame.url()===item.frameURL&&await pageSession(page)===identity;
 };
 if(!await bounded(current(),5000,'PAGE_TIMEOUT'))throw playerChanged();
 const deadline=Date.now()+2000;
 const parameters={url:item.frameURL,scope:item.scope,mode,stamp:item.stamp,token:item.token,deadline};
 const outcomeUnknown=()=>new ReadError('VIDEO_OUTCOME_UNKNOWN',mode==='line'?
  'The line switch could not be confirmed; inspect_page again before any further action. No action was retried':
  'The original player could not be verified; no action was retried');
 let result;
 if(mode==='line'){
  const controller=new AbortController();
  const {signal}=controller;
  try{
   result=await bounded(playerWorld(page,item.frame,async(run,cdp,cdpFrame)=>{
    const observer=watchPlayerNetwork(cdp,cdpFrame,page,item.frame,signal);
    try{
     let observe=false;
     if(cdpFrame.loaderId){
      try{
       await bounded(cdp.send('Network.enable',{maxPostDataSize:0}),650,'PAGE_TIMEOUT');
       observe=true;
      }catch{observer.invalidate();}
     }
     if(signal.aborted||!await current())return null;
     const reply=await run({...parameters,line,observe});
     const media_network=observer.finish(observe?reply?.evidence:null);
     if(!reply||!await current()||
        await run({...parameters,mode:'document'})!==item.stamp)return null;
     if(reply.outcome!=='requested')return {outcome:'unavailable',media_network};
     return {outcome:'requested',reinspect_required:true,media_network};
    }finally{observer.invalidate();}
   },signal),6000,'VIDEO_OUTCOME_UNKNOWN');
   if(!result)throw outcomeUnknown();
   return {page_id,resource_id,...result};
  }catch{throw outcomeUnknown();}
  finally{controller.abort();}
 }else{
  result=await bounded(playerWorld(page,item.frame,run=>run(parameters)),6000,'VIDEO_OUTCOME_UNKNOWN');
 }
 if(!result||!await bounded(current(),5000,'VIDEO_OUTCOME_UNKNOWN'))throw new ReadError(
   mode==='status'?'VIDEO_BINDING_CHANGED':'VIDEO_OUTCOME_UNKNOWN','The original player could not be verified; no action was retried');
 return {page_id,resource_id,...result};
}

async function bounded(promise,ms,code){let timer;try{return await Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(new ReadError(code,'The selected page render did not respond in time; no operation was retried')),ms);})]);}finally{clearTimeout(timer);}}
async function capture(page,clip){
 if(page.isClosed())throw new ReadError('PAGE_NOT_FOUND','The selected page was closed');
 const state=await bounded(page.evaluate(()=>({fonts:document.fonts?.status||'unknown',scrollX,scrollY,images:[...document.images].filter(i=>i.getClientRects().length).map(i=>({loaded:i.complete&&i.naturalWidth>0})),viewport:{width:innerWidth,height:innerHeight}})),5000,'RENDER_TIMEOUT');
 if(clip){clip={x:Math.max(0,clip.x+state.scrollX),y:Math.max(0,clip.y+state.scrollY),width:clip.width,height:clip.height,scale:1};}
 else clip={x:state.scrollX,y:state.scrollY,width:state.viewport.width,height:state.viewport.height,scale:1};
 if(!Number.isFinite(clip.width)||!Number.isFinite(clip.height)||clip.width<1||clip.height<1||clip.width*clip.height>16000000)throw new ReadError('RESOURCE_TOO_LARGE','Image capture exceeds the bounded viewport size');
 const cdp=await page.context().newCDPSession(page);
 try{
  // Direct CDP avoids waiting indefinitely for document.fonts.ready. Do not
  // disable fonts, mutate styles, bring visible windows forward, or click UI.
  const shot=await bounded(cdp.send('Page.captureScreenshot',{format:'png',captureBeyondViewport:true,fromSurface:true,clip}),15000,'RENDER_TIMEOUT');
  if(shot.data.length>8*1024*1024)throw new ReadError('RESOURCE_TOO_LARGE','Screenshot exceeds the response limit');
  return {mimeType:'image/png',data:shot.data,page_id:await pageId(page),diagnostics:{method:'cdp',fonts_status:state.fonts,loaded_images:state.images.filter(i=>i.loaded).length,unloaded_images:state.images.filter(i=>!i.loaded).length}};
 }finally{await bounded(cdp.detach(),2000,'RENDER_TIMEOUT').catch(()=>{});}
}
async function sameOriginGet(frame,raw,limit=LIMIT){
 const u=new URL(raw);
 if((!owned(raw)&&u.protocol!=='blob:')||u.origin!==new URL(frame.url()).origin)throw new ReadError('RESOURCE_ORIGIN_UNSUPPORTED','The resource is outside this frame read origin');
 const result=await frame.evaluate(async({url,limit})=>{
  const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),15000);
  try{
   const r=await fetch(url,{credentials:'same-origin',redirect:'error',signal:controller.signal});
   if(!r.ok)return {error:'RESOURCE_HTTP_ERROR'};
   if(Number(r.headers.get('content-length'))>limit)return {error:'RESOURCE_TOO_LARGE'};
   const reader=r.body.getReader();const chunks=[];let size=0;
   while(true){const chunk=await reader.read();if(chunk.done)break;size+=chunk.value.length;if(size>limit){await reader.cancel();return {error:'RESOURCE_TOO_LARGE'};}chunks.push(chunk.value);}
   const bytes=new Uint8Array(size);let at=0;for(const chunk of chunks){bytes.set(chunk,at);at+=chunk.length;}
   let text='';for(let n=0;n<bytes.length;n+=8192)text+=String.fromCharCode(...bytes.subarray(n,n+8192));
   return {data:btoa(text),mime:r.headers.get('content-type')||'application/octet-stream'};
  }catch{return {error:'RESOURCE_HTTP_ERROR'};}finally{clearTimeout(timer);}
 },{url:raw,limit});
 if(result.error)throw new ReadError(result.error,'The observed resource could not be read within its origin and size limits');
 return {bytes:Buffer.from(result.data,'base64'),mime:result.mime};
}
function cdnURL(raw,staticAnswerImage=false){
 const u=new URL(raw);
 // A snapshot-only image origin cannot be reused for downloads or redirects.
 if(staticAnswerImage && u.hostname==='p.cldisk.com' && nativePicture(u))return u;
 if(u.protocol==='http:'&&u.hostname==='d0.cldisk.com')u.protocol='https:';
 if(u.protocol!=='https:'||u.username||u.password||(u.port&&u.port!=='443')||u.hostname.startsWith('.')||!(u.hostname==='d0.cldisk.com'||platformFamily(u.hostname)))throw new ReadError('RESOURCE_ORIGIN_UNSUPPORTED','The download origin is not an inspected HTTPS Chaoxing resource provider');
 return u;
}
const blockedIPv4=new net.BlockList(), globalIPv6=new net.BlockList(), blockedIPv6=new net.BlockList();
for(const [address,bits] of [['0.0.0.0',8],['10.0.0.0',8],['100.64.0.0',10],['127.0.0.0',8],['169.254.0.0',16],
 ['172.16.0.0',12],['192.0.0.0',24],['192.0.2.0',24],['192.88.99.0',24],['192.168.0.0',16],['198.18.0.0',15],
 ['198.51.100.0',24],['203.0.113.0',24],['224.0.0.0',3]])blockedIPv4.addSubnet(address,bits);
globalIPv6.addSubnet('2000::',3,'ipv6');
for(const [address,bits] of [['2001::',23],['2001:db8::',32],['2002::',16],['3fff::',20]])blockedIPv6.addSubnet(address,bits,'ipv6');
function privateAddress(address){
 const family=net.isIP(address);
 return family===4?blockedIPv4.check(address):
   family!==6||address.includes('%')||!globalIPv6.check(address,'ipv6')||blockedIPv6.check(address,'ipv6');
}
function publicResourceLookup(name,options,callback){
 dns.lookup(name,{all:true},(error,addresses)=>{
  if(error)return callback(error);
  if(!addresses.length||addresses.some(a=>privateAddress(a.address)))return callback(new Error('Private resource address refused'));
  if(options.all)callback(null,addresses);else callback(null,addresses[0].address,addresses[0].family);
 });
}
function anonymousGet(raw,limit=LIMIT,redirects=0,family,staticAnswerImage=false){
 const u=cdnURL(raw,staticAnswerImage && redirects===0);
 family=platformFamily(family)||platformFamily(u.hostname)||'chaoxing.com';
 return new Promise((resolve,reject)=>{
  const fail=code=>reject(new ReadError(code,'The observed HTTPS download failed; credentials and signed URLs were not exposed'));
  // The observed CDN enforces browser-compatible UA/origin hotlink checks.
  // Send only a public platform origin, never account cookies or signed Referer.
  const request=https.get(u,{headers:{'User-Agent':'Mozilla/5.0','Referer':'https://mooc1.'+family+'/'},lookup:publicResourceLookup},response=>{
   if([301,302,303,307,308].includes(response.statusCode)){
    response.resume();if(nativePicture(u)||redirects>=3)return fail('RESOURCE_HTTP_ERROR');
    try{const next=cdnURL(new URL(response.headers.location,u).href);anonymousGet(next.href,limit,redirects+1,family).then(resolve,reject);}catch(error){reject(error);}return;
   }
   if(response.statusCode!==200){response.resume();return fail('RESOURCE_HTTP_ERROR');}
   if(Number(response.headers['content-length'])>limit){response.destroy();return fail('RESOURCE_TOO_LARGE');}
   const chunks=[];let count=0;
   response.on('data',chunk=>{count+=chunk.length;if(count>limit){response.destroy();fail('RESOURCE_TOO_LARGE');}else chunks.push(chunk);});
   response.on('end',()=>resolve({bytes:Buffer.concat(chunks),mime:response.headers['content-type']||'application/octet-stream'}));
   response.on('error',()=>fail('RESOURCE_HTTP_ERROR'));
  });
  const timer=setTimeout(()=>{request.destroy();fail('RESOURCE_HTTP_ERROR');},15000);
  request.on('close',()=>clearTimeout(timer));request.on('error',()=>fail('RESOURCE_HTTP_ERROR'));
 });
}
async function checkedSnapshotImage(page,role,id,item,result){
  if(!Buffer.isBuffer(result.bytes)||!result.bytes.length||result.bytes.length>LIMIT)throw new ReadError('RESOURCE_TOO_LARGE','Image exceeds the bounded source-byte read limit');
  const bytes=result.bytes;
  const mime=bytes.subarray(0,8).equals(Buffer.from([137,80,78,71,13,10,26,10]))?'image/png':
   bytes.length>=3&&bytes[0]===255&&bytes[1]===216&&bytes[2]===255?'image/jpeg':
   /^(?:GIF87a|GIF89a)$/.test(bytes.subarray(0,6).toString('ascii'))?'image/gif':
   bytes.length>=12&&bytes.subarray(0,4).toString('ascii')==='RIFF'&&bytes.subarray(8,12).toString('ascii')==='WEBP'?'image/webp':null;
  if(!mime)throw new ReadError('IMAGE_FORMAT_UNSUPPORTED','The endpoint did not return a supported source image; no page crop was substituted');
  if(item.snapshot){
   const dimensions=await bounded(item.frame.evaluate(async data=>{
    const bytes=Uint8Array.from(atob(data),c=>c.charCodeAt(0));
    const image=await createImageBitmap(new Blob([bytes]));
    try{return [image.width,image.height];}finally{image.close();}
   },bytes.toString('base64')),4000,'IMAGE_FORMAT_UNSUPPORTED');
   [item.width,item.height]=dimensions;
   if(!item.width||!item.height||item.width*item.height>16000000)throw new ReadError('RESOURCE_TOO_LARGE','Source image dimensions exceed the bounded read limit');
  }
  if(!(await resources(page,role)).some(r=>r.resource_id===id))throw new ReadError('RESOURCE_NOT_FOUND','Page, account or source image changed during the read; inspect again');
  // A page-region screenshot composites fixed/sticky overlays and neighbours.
  // Return the bounded original bytes instead; never silently fall back to it.
  return {mimeType:mime,data:bytes.toString('base64'),page_id:item.page_id,resource_id:id,label:item.label,
   width:item.width,height:item.height,bytes:bytes.length,sha256:crypto.createHash('sha256').update(bytes).digest('hex'),
   diagnostics:{method:'source-bytes',page_composited:false}};
}
async function readResource(page,role,id,download=anonymousGet){
 const item=(await resources(page,role)).find(r=>r.resource_id===id);
 if(!item)throw new ReadError('RESOURCE_NOT_FOUND','The resource is not on this page/account anymore; inspect again');
 const family=platformFamily(new URL(item.frame.url()).hostname);
 if(item.chapter)throw new ReadError('RESOURCE_DOWNLOAD_REQUIRED','Use download_resource for native chapter attachments');
 if(item.kind==='video_diagnostic')throw new ReadError('VIDEO_DIAGNOSTIC_ONLY','Player metadata does not authorize media retrieval');
 if(item.kind==='video')throw new ReadError('RESOURCE_DOWNLOAD_REQUIRED','Use download_resource to validate and save the MP4');
 if(item.kind==='image'){
  if(!item.snapshot&&!item.loaded)throw new ReadError('IMAGE_NOT_LOADED','The image has not loaded; inspect the page network/template rather than inventing its content');
  if(!item.snapshot&&(!Number.isSafeInteger(item.width)||!Number.isSafeInteger(item.height)||item.width<1||item.height<1||item.width*item.height>16000000))throw new ReadError('RESOURCE_TOO_LARGE','Source image dimensions exceed the bounded read limit');
  let result;
  if(item.source.startsWith('data:')){
   if(item.source.length>Math.ceil(LIMIT/3)*4+256)throw new ReadError('RESOURCE_TOO_LARGE','Embedded image exceeds the four MiB read limit');
   const match=/^data:image\/(?:png|jpeg|gif|webp);base64,([A-Za-z0-9+/\r\n]*={0,2})$/i.exec(item.source);
   if(!match)throw new ReadError('IMAGE_FORMAT_UNSUPPORTED','The source image format is not supported; no page crop was substituted');
   result={bytes:Buffer.from(match[1],'base64')};
  }else{
   const u=new URL(item.source);
   result=u.origin===new URL(item.frame.url()).origin?await sameOriginGet(item.frame,item.source):await download(cdnURL(item.source,!!item.snapshot).href,LIMIT,0,family,!!item.snapshot);
  }
  return checkedSnapshotImage(page,role,id,item,result);
 }
 let result,label=item.label;
 if(item.kind==='attachment'){
  const metadata=await sameOriginGet(item.frame,new URL('/ananas/status/'+encodeURIComponent(item.object_id),item.frame.url()).href,65536);
  let data;try{data=JSON.parse(metadata.bytes.toString('utf8'));}catch{throw new ReadError('RESOURCE_METADATA_INVALID','Native attachment metadata was not recognized');}
  if(data.objectid!==item.object_id||typeof data.download!=='string')throw new ReadError('RESOURCE_METADATA_INVALID','Native attachment metadata did not match the observed object');
  if(Number(data.length)>LIMIT)throw new ReadError('RESOURCE_TOO_LARGE','Attachment exceeds the four MiB read limit');
  label=String(data.filename||label).slice(0,250);
  if(item.native_file_frame){
   if(!item.snapshot || role!=='teacher' || item.part!=='response' ||
      !/\.(?:py|txt|ipynb|png|jpe?g|gif|webp)$/i.test(label) || /[\x00-\x1f\\/]/.test(label))
    throw new ReadError('RESOURCE_METADATA_INVALID','The declared upload is not a supported student source or raster');
   if(!(await resources(page,role)).some(r=>r.resource_id===id))throw new ReadError('RESOURCE_NOT_FOUND','Answer snapshot changed before reading the uploaded file');
  }
  result=await download(cdnURL(data.download).href,LIMIT,0,family);
 }else result=await sameOriginGet(item.frame,item.source);
 if(/text\/html|javascript/i.test(result.mime))throw new ReadError('RESOURCE_HTTP_ERROR','The file endpoint returned an HTML or script page instead of an attachment');
 if(item.native_file_frame){
  if(!(await resources(page,role)).some(r=>r.resource_id===id))throw new ReadError('RESOURCE_NOT_FOUND','Answer snapshot changed while reading the uploaded file');
  if(!result.bytes.length || result.bytes.length>LIMIT)throw new ReadError('RESOURCE_TOO_LARGE','The declared upload size is not readable');
  if(/\.(?:py|txt|ipynb)$/i.test(label)){
   if(result.bytes.includes(0) || /<\s*(?:!doctype\s+html|html|script|iframe)\b/i.test(result.bytes.subarray(0,512).toString('utf8')))
    throw new ReadError('RESOURCE_HTTP_ERROR','The file endpoint did not return readable student source');
   result.mime='text/plain';
  }else return checkedSnapshotImage(page,role,id,{...item,label},result);
 }
 const base={page_id:item.page_id,resource_id:id,label,bytes:result.bytes.length,sha256:crypto.createHash('sha256').update(result.bytes).digest('hex'),mimeType:result.mime.split(';')[0].trim()};
 if(/^text\//.test(result.mime)||/\.(txt|csv|json|md)$/i.test(label)){
  let text;try{text=new TextDecoder('utf-8',{fatal:true}).decode(result.bytes);}catch{throw new ReadError('RESOURCE_ENCODING_UNSUPPORTED','The attachment is not UTF-8; preserve the original bytes instead of guessing text');}
  return {...base,text,encoding:'utf-8'};
 }
 return {...base,data:result.bytes.toString('base64')};
}
module.exports={answerSnapshot,ReadError,frameData,pageId,selectById,listPages,resources,publicResources,playerResources,playerControl,playerCommands,validPlayerArguments,capture,readResource,cdnURL,privateAddress,publicResourceLookup,anonymousGet,platformFamily,owned,providerCookies,uidCookies,accountIdentity,pageSession,directFileURL,studentResourceOrigin,studentResourcePage,progressiveVideoURL};
