'use strict';

const {createHash}=require('node:crypto');
const httpStatuses=new Set([
 200,201,202,203,204,205,206,207,208,226,300,301,302,303,304,305,307,308,
 400,401,402,403,404,405,406,407,408,409,410,411,412,413,414,415,416,417,418,
 421,422,423,424,425,426,428,429,431,451,500,501,502,503,504,505,506,507,508,510,511,
]);
const networkErrors=new Set([
 'net::ERR_FAILED','net::ERR_ABORTED','net::ERR_TIMED_OUT','net::ERR_CONNECTION_TIMED_OUT',
 'net::ERR_CONNECTION_CLOSED','net::ERR_CONNECTION_RESET','net::ERR_CONNECTION_REFUSED',
 'net::ERR_NAME_NOT_RESOLVED','net::ERR_INTERNET_DISCONNECTED','net::ERR_ADDRESS_UNREACHABLE',
 'net::ERR_SSL_PROTOCOL_ERROR','net::ERR_CERT_COMMON_NAME_INVALID','net::ERR_CERT_DATE_INVALID',
 'net::ERR_CERT_AUTHORITY_INVALID','net::ERR_BLOCKED_BY_CLIENT','net::ERR_BLOCKED_BY_RESPONSE',
 'net::ERR_INVALID_RESPONSE','net::ERR_REQUEST_RANGE_NOT_SATISFIABLE','net::ERR_CONTENT_LENGTH_MISMATCH',
 'net::ERR_EMPTY_RESPONSE','net::ERR_HTTP2_PROTOCOL_ERROR','net::ERR_QUIC_PROTOCOL_ERROR',
]);

function header(headers,name){
 let value=null;
 for(const key of Object.keys(headers||{})){
  if(key.toLowerCase()!==name)continue;
  if(value!==null||typeof headers[key]!=='string'||headers[key].length>512)return '';
  value=headers[key];
 }
 return value;
}

function rangeValid(value){
 if(value===null)return null;
 if(!/^bytes=/i.test(value))return false;
 return value.slice(6).split(',').every(part=>{
  const match=/^(\d{1,20})?-(\d{1,20})?$/.exec(part.trim());
  if(!match)return false;
  const [,first,last]=match;
  if(first===undefined)return last!==undefined&&BigInt(last)>0n;
  return last===undefined||BigInt(last)>=BigInt(first);
 });
}

function contentRangeValid(value){
 if(value===null)return null;
 if(/^bytes \*\/\d{1,20}$/i.test(value))return true;
 const match=/^bytes (\d{1,20})-(\d{1,20})\/(\d{1,20}|\*)$/i.exec(value);
 if(!match)return false;
 const [,first,last,total]=match;
 return BigInt(last)>=BigInt(first)&&(total==='*'||BigInt(total)>BigInt(last));
}

function contentType(value){
 if(value===null)return null;
 const type=value.split(';',1)[0].trim().toLowerCase();
 if(['application/vnd.apple.mpegurl','application/x-mpegurl','audio/mpegurl','audio/x-mpegurl',
     'application/dash+xml'].includes(type))return 'manifest';
 if(/^video\/[a-z0-9.+-]+$/.test(type))return 'video';
 if(/^audio\/[a-z0-9.+-]+$/.test(type))return 'audio';
 if(type==='application/octet-stream')return 'binary';
 if(type==='text/html'||type==='application/xhtml+xml')return 'html';
 if(type==='application/json'||type==='text/json')return 'json';
 if(/^text\/[a-z0-9.+-]+$/.test(type))return 'text';
 return 'other';
}

function sourceDigest(url){
 if(typeof url!=='string'||url.length>16384||!/^https?:\/\//i.test(url))return null;
 return createHash('sha256').update(url.split('#',1)[0]).digest('hex');
}

const uncertain=()=>({status:'uncertain'});

// This is a passive observer on the same CDP session as the selected isolated
// world. Retain only bounded correlation keys and already reduced evidence.
function watchPlayerNetwork(cdp,{id,loaderId},page,frame,signal){
 const candidates=new Map();
 const lineage=new Set();
 for(let f=frame;f;f=f.parentFrame())lineage.add(f);
 let stopped=false;
 let invalid=!loaderId;
 const stop=()=>{
  if(stopped)return;
  stopped=true;
  for(const [name,handler] of events)cdp.removeListener(name,handler);
  page.removeListener('framenavigated',navigation);
  page.removeListener('framedetached',navigation);
  page.removeListener('close',invalidate);
  signal.removeEventListener('abort',invalidate);
 };
 const invalidate=()=>{invalid=true;candidates.clear();stop();};
 const navigation=changed=>{if(lineage.has(changed))invalidate();};
 const request=event=>{
  // Redirects reuse an ID. The initial request cannot be attributed if it
  // started before observation. A captured redirect remains ambiguous.
  if(candidates.has(event.requestId)){
   candidates.get(event.requestId).ambiguous=true;
   return;
  }
  if(event.frameId!==id||event.loaderId!==loaderId||event.type!=='Media'||
     event.request?.method!=='GET'||!Number.isFinite(event.wallTime))return;
  const source=sourceDigest(event.request.url);
  if(!source)return;
  if(candidates.size>=24){invalidate();return;}
  candidates.set(event.requestId,{source,time:event.wallTime*1000,
   ambiguous:!!event.redirectResponse||event.initiator?.type!=='other',
   range_valid:rangeValid(header(event.request.headers,'range'))});
 };
 const response=event=>{
  const row=candidates.get(event.requestId);
  if(!row)return;
  if(event.frameId!==id||event.loaderId!==loaderId||event.type!=='Media'||
     sourceDigest(event.response?.url)!==row.source||row.response){
   row.ambiguous=true;
   return;
  }
  const {status,headers}=event.response;
  row.response={
   http_status:httpStatuses.has(status)?status:null,
   content_type:contentType(header(headers,'content-type')),
   content_range_valid:contentRangeValid(header(headers,'content-range')),
  };
 };
 const failure=event=>{
  const row=candidates.get(event.requestId);
  if(!row)return;
  if(event.type!=='Media'||row.failed){row.ambiguous=true;return;}
  row.failed=true;
  row.network_error=networkErrors.has(event.errorText)?event.errorText:null;
 };
 // ExtraInfo can carry raw cookie and header text. Never subscribe to it.
 const events=[['Network.requestWillBeSent',request],['Network.responseReceived',response],
               ['Network.loadingFailed',failure]];
 for(const [name,handler] of events)cdp.on(name,handler);
 page.on('framenavigated',navigation);
 page.on('framedetached',navigation);
 page.on('close',invalidate);
 signal.addEventListener('abort',invalidate,{once:true});
 if(invalid||signal.aborted)invalidate();
 return {invalidate,finish(evidence){
  stop();
  const bound=!invalid&&Number.isFinite(evidence?.started)&&Number.isFinite(evidence.ended)&&
   evidence.started<=evidence.ended;
  const matches=bound?[...candidates.values()].filter(row=>row.source===evidence.source):[];
  candidates.clear();
  if(matches.length!==1)return uncertain();
  const [row]=matches;
  if(row.ambiguous||row.time<evidence.started||row.time>evidence.ended||(!row.response&&!row.failed))return uncertain();
  return {status:'observed',http_status:row.response?.http_status??null,
   content_type:row.response?.content_type??null,range_valid:row.range_valid,
   content_range_valid:row.response?.content_range_valid??null,network_error:row.network_error??null};
 }};
}

module.exports={watchPlayerNetwork};
