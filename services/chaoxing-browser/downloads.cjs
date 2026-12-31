'use strict';
const crypto=require('node:crypto');
const fs=require('node:fs');
const https=require('node:https');
const path=require('node:path');
const readers=require('./readers.cjs');
const {ReadError}=readers;

const LIMIT=512*1024*1024;
const TIMEOUT=85000;
const fail=(code,message)=>new ReadError(code,message);
const transportError=()=>fail('RESOURCE_HTTP_ERROR','The authorized HTTPS resource could not be read');
const scopeError=()=>fail('RESOURCE_ORIGIN_UNSUPPORTED','The resource is outside the permitted download origin and path');
const videoError=()=>fail('VIDEO_CONTAINER_UNSUPPORTED','Only a supported clear, non-fragmented MP4 can be saved');
const drmError=()=>fail('VIDEO_DRM_UNSUPPORTED','Protected or encrypted video cannot be saved');
const stagingError=()=>fail('RESOURCE_OUTPUT_ERROR','The service could not write its private download stage');

// Every socket uses the checked lookup result. An anonymous redirect goes
// through the origin/path checks again and never inherits browser cookies.
function getResponse(url,headers,signal){
 return new Promise((resolve,reject)=>{
  const request=https.get(url,{headers,signal,agent:false,rejectUnauthorized:true,lookup:readers.publicResourceLookup},resolve);
  request.setTimeout(15000,()=>request.destroy());
  request.on('error',()=>reject(transportError()));
 });
}
function contentType(response){
 return String(response.headers['content-type']||'').split(';',1)[0].trim().toLowerCase();
}
function sizeHeader(response){
 const value=response.headers['content-length'];
 if(value===undefined)return null;
 if(typeof value!=='string'||!/^\d{1,15}$/.test(value))throw transportError();
 return Number(value);
}
function checkResponse(response,limit){
 if(response.statusCode!==200||(response.headers['content-encoding']||'identity')!=='identity')throw transportError();
 const declared=sizeHeader(response);
 if(declared!==null&&declared>limit)throw fail('RESOURCE_TOO_LARGE','The resource exceeds the local download limit');
 return declared;
}

async function browserHeaders(page,frame,url){
 const origin=new URL(frame.url()).origin, family=readers.platformFamily(url.hostname);
 if(url.origin!==origin||!readers.studentResourceOrigin(url.href))throw scopeError();
 for(let current=frame;current;current=current.parentFrame()){
  if(!readers.owned(current.url())||readers.platformFamily(new URL(current.url()).hostname)!==family)throw scopeError();
  if(current!==page.mainFrame()){
   const element=await current.frameElement();
   try{
    if(!await element.evaluate(el=>!el.hasAttribute('credentialless')&&
        (!el.hasAttribute('sandbox')||el.sandbox.contains('allow-same-origin'))))throw scopeError();
   }finally{await element.dispose();}
  }
 }
 // Playwright selects the domain/path/secure scope for this specific URL.
 // Partitioned cookies cannot be reproduced by this server-side request.
 const cookies=(await page.context().cookies([url.href])).filter(cookie=>
   !Object.hasOwn(cookie,'partitionKey')&&!cookie.partitionKeyOpaque&&
   /^[!#$%&'*+.^_\x60|~A-Za-z0-9-]+$/.test(cookie.name)&&
   /^[\x21\x23-\x2b\x2d-\x3a\x3c-\x5b\x5d-\x7e]*$/.test(cookie.value));
 cookies.sort((a,b)=>b.path.length-a.path.length);
 return cookies.length?{Cookie:cookies.map(cookie=>cookie.name+'='+cookie.value).join('; ')}:{};
}

function providerURL(raw,family){
 let u;
 try{u=readers.cdnURL(raw);}catch{throw scopeError();}
 if(u.hash||u.href.length>8192||/%(?:2f|5c|00|0a|0d)/i.test(u.pathname)||
     !readers.directFileURL(u.href)&&
      !(u.hostname==='d0.cldisk.com'&&/^\/(?:download|file|star\d*\/origin)\/[a-z0-9_.%/-]+$/i.test(u.pathname)))throw scopeError();
 if(u.hostname!=='d0.cldisk.com'&&readers.platformFamily(u.hostname)!==family)throw scopeError();
 return u;
}
async function metadata(item,page,check,signal,request){
 const url=new URL('/ananas/status/'+encodeURIComponent(item.object_id),item.frame.url());
 const headers=await browserHeaders(page,item.frame,url);
 await check();
 const response=await request(url,headers,signal);
 try{
  checkResponse(response,65536);
  if(!['application/json','text/plain'].includes(contentType(response)))
   throw fail('RESOURCE_METADATA_INVALID','Native attachment metadata format is unsupported');
  const chunks=[];let size=0;
  for await(const chunk of response){
   size+=chunk.length;
   if(size>65536)throw fail('RESOURCE_METADATA_INVALID','Native attachment metadata is too large');
   chunks.push(chunk);
  }
  let data;
  try{data=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(Buffer.concat(chunks)));}catch{}
  if(!data||data.objectid!==item.object_id||typeof data.download!=='string'||
     (Object.hasOwn(data,'status')&&data.status!=='success')||
     !['number','string'].includes(typeof data.length)||!/^\d{1,15}$/.test(String(data.length)))
   throw fail('RESOURCE_METADATA_INVALID','Native attachment metadata did not match the visible object, address and size');
  if(Number(data.length)>LIMIT)throw fail('RESOURCE_TOO_LARGE','The attachment exceeds the local download limit');
  const mediaName=/\.(?:mp4|m4[sv]|mov|mkv|webm|m3u8|mpd|ts|ismv)(?:$|[?#])/i;
  if(mediaName.test(String(data.filename||''))||mediaName.test(data.download))
   throw fail('VIDEO_DIAGNOSTIC_ONLY','Use a supported clear player download for media');
  return {length:Number(data.length),source:data.download};
 }finally{response.destroy();}
}

async function fileResponse(item,page,source,check,signal,request){
 const origin=new URL(item.frame.url()).origin, family=readers.platformFamily(new URL(origin).hostname);
 let url=item.kind==='video'?new URL(source):providerURL(source,family);
 const authenticated=url.origin===origin;
 const headers=authenticated?await browserHeaders(page,item.frame,url):
   {'User-Agent':'Mozilla/5.0',Referer:'https://mooc1.'+family+'/'};
 for(let redirects=0;;redirects++){
  await check();
  const response=await request(url,headers,signal);
  if(![301,302,303,307,308].includes(response.statusCode))return response;
  response.destroy();
  if(authenticated||redirects>=3)throw transportError();
  try{
   if(typeof response.headers.location!=='string'||!response.headers.location)throw scopeError();
   url=providerURL(new URL(response.headers.location,url).href,family);
  }catch{throw scopeError();}
 }
}

async function openStage(stage){
 if(!stage||typeof stage.directory!=='string'||!path.isAbsolute(stage.directory)||
     !/^[a-f0-9]{32}$/.test(stage.operation_id||''))throw stagingError();
 const target=path.join(stage.directory,'.cx-resource-'+stage.operation_id+'.part');
 let file;
 try{
  const directory=await fs.promises.lstat(stage.directory);
  if(!directory.isDirectory()||directory.isSymbolicLink()||
      path.relative(stage.directory,await fs.promises.realpath(stage.directory)))throw stagingError();
  const before=await fs.promises.lstat(target,{bigint:true});
  if(!before.isFile()||before.nlink!==1n||before.size!==0n)throw stagingError();
  file=await fs.promises.open(target,fs.constants.O_RDWR|(fs.constants.O_NOFOLLOW||0));
  const opened=await file.stat({bigint:true});
  if(!opened.isFile()||opened.dev!==before.dev||opened.ino!==before.ino||opened.nlink!==1n||opened.size!==0n)throw stagingError();
  return file;
 }catch{
  if(file)await file.close().catch(()=>{});
  throw stagingError();
 }
}

const types=new Map([
 ['application/pdf','pdf'],['application/zip','zip'],['application/json','json'],['text/plain','txt'],
 ['text/csv','csv'],['image/png','png'],['image/jpeg','jpg'],
 ['application/vnd.openxmlformats-officedocument.wordprocessingml.document','docx'],
 ['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','xlsx'],
 ['application/vnd.openxmlformats-officedocument.presentationml.presentation','pptx'],
]);
async function streamFile(response,file,expected,video){
 const limit=expected??LIMIT, declared=checkResponse(response,limit), mime=contentType(response);
 if(expected!==null&&declared!==null&&declared!==expected)throw transportError();
 if(video&&mime!=='video/mp4')throw videoError();
 if(/^(?:text\/html|application\/xhtml\+xml)$|javascript/i.test(mime))throw transportError();
 if(!video&&/^(?:video\/|audio\/)|mpegurl|dash\+xml/i.test(mime))
  throw fail('VIDEO_DIAGNOSTIC_ONLY','Use a supported clear player download for media');
 const digest=crypto.createHash('sha256');
 let bytes=0;
 for await(const chunk of response){
  bytes+=chunk.length;
  if(bytes>limit)throw fail('RESOURCE_TOO_LARGE','The response exceeds the permitted resource size');
  try{await file.writeFile(chunk);}catch{throw stagingError();}
  digest.update(chunk);
 }
 if(!response.complete||(declared!==null&&bytes!==declared)||(expected!==null&&bytes!==expected))throw transportError();
 if(video){
  await clearMP4(file,bytes);
  return {bytes,sha256:digest.digest('hex'),mimeType:'video/mp4',extension:'mp4'};
 }
 const prefix=Buffer.alloc(Math.min(512,bytes));
 await file.read(prefix,0,prefix.length,0);
 const text=prefix.toString('utf8').trimStart();
 if(/^<(?:!doctype\s+html|html|head|body|script|iframe)\b/i.test(text))throw transportError();
 if(/^(?:#EXTM3U|(?:<\?xml[^>]*>\s*)?<MPD\b)/i.test(text)||
     /^(?:ftyp|styp|moof|moov|mdat)$/.test(prefix.toString('ascii',4,8))||
     prefix.subarray(0,4).equals(Buffer.from([0x1a,0x45,0xdf,0xa3])))
  throw fail('VIDEO_DIAGNOSTIC_ONLY','The attachment bytes identify a media container or playlist');
 return {bytes,sha256:digest.digest('hex'),mimeType:types.has(mime)?mime:'application/octet-stream',extension:types.get(mime)||'bin'};
}

async function downloadResource(page,role,id,stage,request=getResponse){
 if(role!=='student')throw fail('RESOURCE_DOWNLOAD_ARGUMENTS','Student page and resource IDs are required');
 const pageURL=page.url(), identity=await readers.pageSession(page);
 if(!identity)throw fail('LOGIN_REQUIRED','The selected student page has no active account');
 if(!readers.studentResourcePage(pageURL))throw fail('RESOURCE_DOWNLOAD_UNSUPPORTED','Unrecognized student download page; inspect the actual course or assignment page');
 const found=()=>readers.resources(page,role,identity);
 const item=(await found()).find(row=>row.resource_id===id);
 if(!item)throw fail('RESOURCE_NOT_FOUND','The selected page or resource changed; inspect it again');
 if(item.kind==='video_diagnostic'){
  if(item.encrypted)throw drmError();
  throw fail('VIDEO_DIAGNOSTIC_ONLY','No supported direct MP4 download is exposed by the player');
 }
 if(item.kind!=='video'&&!item.download_available)
  throw fail('RESOURCE_DOWNLOAD_UNSUPPORTED','No supported native student attachment was found for this resource');
 const frames=new Set();
 for(let frame=item.frame;frame;frame=frame.parentFrame())frames.add(frame);
 let navigated=false;
 const onNavigation=frame=>{if(frames.has(frame))navigated=true;};
 page.on('framenavigated',onNavigation);
 page.on('framedetached',onNavigation);
 const signal=AbortSignal.timeout(TIMEOUT);
 const check=async()=>{
  if(signal.aborted)throw transportError();
  const unchanged=()=>!navigated&&!page.isClosed()&&page.url()===pageURL;
  if(!unchanged()||await readers.pageSession(page)!==identity||
      !(await found()).some(row=>row.resource_id===id&&row.frame===item.frame&&
           (row.kind==='video'||row.download_available))||await readers.pageSession(page)!==identity||!unchanged())
   throw fail('RESOURCE_NOT_FOUND','The page, account or resource changed during the download');
  if(signal.aborted)throw transportError();
 };
 let file,response;
 try{
  await check();
  const binding=item.kind==='attachment'?await metadata(item,page,check,signal,request):{source:item.source,length:null};
  file=await openStage(stage);
  response=await fileResponse(item,page,binding.source,check,signal,request);
  const result=await streamFile(response,file,binding.length,item.kind==='video');
  await file.sync();
  await file.close();
  file=null;
  await check();
  return {...result,operation_id:stage.operation_id,page_id:item.page_id,resource_id:id,kind:item.kind,account_session:identity};
 }catch(error){
  if(error instanceof ReadError)throw error;
  throw transportError();
 }finally{
  response?.destroy();
  if(file)await file.close().catch(()=>{});
  page.off('framenavigated',onNavigation);
  page.off('framedetached',onNavigation);
 }
}

// Inspect the sample descriptions in a bounded moov box and reject fragment
// layouts. Never open a manifest, request a license or process encryption.
const encryptionBoxes=new Set(['pssh','sinf','schm','tenc','encv','enca','senc','saio','saiz','drms','drmi']);
function boxHeader(buffer,offset,end){
 if(buffer.length-offset<8)throw videoError();
 const type=buffer.toString('latin1',offset+4,offset+8);
 if(encryptionBoxes.has(type))throw drmError();
 let size=buffer.readUInt32BE(offset),header=8;
 if(size===1){
  if(buffer.length-offset<16)throw videoError();
  size=Number(buffer.readBigUInt64BE(offset+8));header=16;
 }
 if(!Number.isSafeInteger(size)||size<header||offset+size>end)throw videoError();
 return {type,size,header};
}
function children(buffer,allowed,start=0){
 const result=[];
 for(let offset=start;offset<buffer.length;){
  const box=boxHeader(buffer,offset,buffer.length);
  if(!allowed.includes(box.type)||result.length>=512)throw videoError();
  result.push({type:box.type,data:buffer.subarray(offset+box.header,offset+box.size)});
  offset+=box.size;
 }
 if(start>buffer.length)throw videoError();
 return result;
}
function one(boxes,type){
 const found=boxes.filter(box=>box.type===type);
 if(found.length!==1)throw videoError();
 return found[0].data;
}
function clearTrack(track){
 const mdia=one(children(track,['tkhd','edts','mdia','udta','free']),'mdia');
 const fields=children(mdia,['mdhd','hdlr','minf','elng','free']);
 const handler=one(fields,'hdlr').toString('ascii',8,12);
 const minf=one(fields,'minf');
 const stbl=one(children(minf,['vmhd','smhd','dinf','stbl','free']),'stbl');
 const tables=children(stbl,['stsd','stts','ctts','stsc','stsz','stz2','stco','co64','stss','sdtp','free']);
 const stsd=one(tables,'stsd');
 if(stsd.length<8||stsd.readUInt32BE(0)!==0||stsd.readUInt32BE(4)!==1)throw videoError();
 const entry=children(stsd,handler==='vide'?['avc1','avc3']:handler==='soun'?['mp4a']:[],8);
 if(entry.length!==1)throw videoError();
 const sample=entry[0].data;
 if(handler==='vide')one(children(sample,['avcC','pasp','btrt','colr','clap','fiel'],78),'avcC');
 else{
  if(sample.length<28||sample.readUInt16BE(8)!==0)throw videoError();
  one(children(sample,['esds','btrt'],28),'esds');
 }
 return handler;
}
async function clearMP4(file,bytes){
 const header=Buffer.alloc(16);
 let ftyp=false,media=false,movie=false;
 for(let offset=0,boxes=0;offset<bytes;){
  if(++boxes>512)throw videoError();
  const count=Math.min(header.length,bytes-offset);
  if((await file.read(header,0,count,offset)).bytesRead!==count)throw videoError();
  const box=boxHeader(header.subarray(0,count),0,bytes-offset);
  if(!ftyp&&box.type!=='ftyp')throw videoError();
  if(box.type==='ftyp'){
   if(ftyp||box.header!==8||box.size-box.header<8||!/^(?:isom|iso[2-6]|mp4[12]|avc1)$/.test(header.toString('ascii',8,12)))throw videoError();
   ftyp=true;
  }else if(box.type==='mdat'){
   if(box.size===box.header)throw videoError();
   media=true;
  }else if(box.type==='moov'){
   if(movie||box.size>8*1024*1024)throw videoError();
   const data=Buffer.alloc(box.size-box.header);
   if((await file.read(data,0,data.length,offset+box.header)).bytesRead!==data.length)throw videoError();
   const childrenOfMovie=children(data,['mvhd','trak','udta','free']);
   one(childrenOfMovie,'mvhd');
   const tracks=childrenOfMovie.filter(child=>child.type==='trak').map(child=>clearTrack(child.data));
   if(!tracks.includes('vide'))throw videoError();
   movie=true;
  }else if(!['free','skip','wide'].includes(box.type))throw videoError();
  offset+=box.size;
 }
 if(!ftyp||!media||!movie)throw videoError();
}

module.exports={downloadResource};
