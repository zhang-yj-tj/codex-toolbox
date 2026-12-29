'use strict';
// Only plugin-owned Chromium processes. No attachment to personal browser tabs.
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const http = require('http');
const https = require('https');
const readline = require('readline');
const {isIP}=require('net');
const {domainToASCII}=require('url');
const {pipeline} = require('stream/promises');
const {chromium} = require(process.argv[2]);
const media=require('./media.cjs');
const addons=require('./addons.cjs');
const ROOT = path.resolve(process.argv[3]);
const EXECUTABLE = process.argv[4];
const PYTHON=process.argv[5],FFMPEG=process.argv[6]||null;
const sessions = new Map();
const creations = new Map();
const tickets = new Map();
let suffixRules;
let pendingCreates=0;
const id = () => crypto.randomBytes(16).toString('hex');
const hash = v => crypto.createHash('sha256').update(JSON.stringify(v)).digest('hex');
const sensitiveName = /(?:authorization|proxy-authorization|cookies?|set-cookie|password|secret|(?:x[-_])?api[-_]?key|(?:[a-z0-9_-]+[-_]|jwt|auth|csrf|xsrf|access|refresh|id)?token)/;
const sensitiveField = new RegExp('^' + sensitiveName.source + '$', 'i');
const sensitiveHeader = new RegExp('^[ \\t]*' + sensitiveName.source + '[ \\t]*:.*$', 'gmi');
const redact = value => {
  if (Array.isArray(value)) return value.map(redact);
  if (value && typeof value === 'object') {
    const sensitivePair = typeof value.name === 'string' && sensitiveField.test(value.name);
    return Object.fromEntries(Object.entries(value).map(([key, item]) => {
      const hidden = sensitiveField.test(key) || (sensitivePair && key === 'value');
      return [key, hidden ? '[REDACTED]' : redact(item)];
    }));
  }
  if(typeof value==='string' && /^\s*[\[{]/.test(value)) {try{return JSON.stringify(redact(JSON.parse(value)));}catch{}}
  return typeof value === 'string' ? value.replace(sensitiveHeader,'[REDACTED HEADER]').replace(/(Bearer\s+\S+|(?:access_token|refresh_token|password|secret|token|api[-_]?key|auth[-_]?key|signature|sig|key)=[^\s&]+)/gi,'[REDACTED]') : value;
};
function atomic(file, value) { const tmp=file+'.'+id()+'.tmp';fs.writeFileSync(tmp,JSON.stringify(value));fs.renameSync(tmp,file); }
function filename(value) {
  const name=path.basename(String(value || 'download.bin')).replace(/[<>:"/\\|?*\x00-\x1f]/g,'_').replace(/[. ]+$/,'').slice(0,160);
  return !name || /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(name) ? 'download.bin' : name;
}
function webUrl(value) { const u=new URL(value);if(!['http:','https:'].includes(u.protocol)||u.username||u.password)throw Error('HTTP(S) URL without embedded credentials required');return u; }
function checked(s, params) {
  const current=sessions.get(params.session_id);
  if(!current || typeof params.session_key!=='string' || params.session_key!==current.key)throw Error('SESSION_NOT_OWNED_OR_EXPIRED');
  return current;
}
function pageOf(s, p) {const page=s.pages.get(p.page_id || s.active);if(!page||page.isClosed())throw Error('PAGE_NOT_OWNED_OR_CLOSED');return page;}
function frameOf(s,p){const page=pageOf(s,p);if(!p.frame_id)return page;const frame=s.frames.get(p.frame_id);if(!frame||frame.page()!==page||frame.isDetached())throw Error('FRAME_NOT_OWNED_OR_DETACHED');return frame;}
function output(s, name) {const file=path.join(s.dir, filename(name));if(fs.lstatSync(s.dir).isSymbolicLink())throw Error('Linked output directory');return file;}
function record(s, category, value) {
  fs.appendFileSync(path.join(s.dir,category+'.jsonl'),JSON.stringify(redact({time:Date.now(),...value}))+'\n');
}
function summary(s) {return {session_id:s.id,pages:[...s.pages].filter(([,p])=>!p.isClosed()).map(([page_id,p])=>({page_id,url:redact(p.url())})),output_dir:s.dir,closed:!!s.closed};}
function har(s){return {log:{version:'1.2',creator:{name:'isolated-browser',version:'0.1.2'},entries:[...s.requests.values()].map(({row:r})=>({startedDateTime:new Date(r.started).toISOString(),time:-1,request:{method:r.method,url:r.url,httpVersion:'',headers:Object.entries(r.headers||{}).map(([name,value])=>({name,value})),queryString:[],cookies:[],headersSize:-1,bodySize:r.post_data?.length||0,postData:r.post_data?{mimeType:'',text:r.post_data}:undefined},response:{status:r.status||0,statusText:'',httpVersion:'',headers:Object.entries(r.response_headers||{}).map(([name,value])=>({name,value})),cookies:[],content:{size:r.body_bytes||0,mimeType:r.response_headers?.['content-type']||'',comment:r.body_skipped||'Body obtainable through the network tool'},redirectURL:'',headersSize:-1,bodySize:r.body_bytes||-1},cache:{},timings:{send:-1,wait:-1,receive:-1}}))}};}
function writeHar(s){const file=path.join(s.dir,'network.har');fs.writeFileSync(file,JSON.stringify(redact(har(s))));return file;}
function cookieIdentity(c) {
  return JSON.stringify([c.name,c.domain,c.path,c.partitionKey||null,c.partitionKey?c._crHasCrossSiteAncestor??true:null]);
}
async function importCookies(context, rows, snapshot) {
  const diagnostics={
    snapshot_revision:snapshot.revision,
    received_count:snapshot.received_cookie_count,
    snapshot_valid_count:rows.length,
    snapshot_skipped_counts:snapshot.skipped_cookie_counts,
    imported_count:0,expired_count:0,duplicate_count:0,browser_rejected_count:0,browser_adjusted_count:0,
    scope_verified_count:0,scope_verified_host_only_count:0,scope_verified_domain_count:0,
    scope_verified_partitioned_count:0,scope_verified_unpartitioned_count:0
  };
  const candidates=new Map(),now=Date.now()/1000;
  for(const r of rows){
    const session=r.session??r.expirationDate===undefined;
    if(!session&&r.expirationDate<=now){diagnostics.expired_count++;continue;}
    const hostOnly=r.hostOnly??!r.domain.startsWith('.');
    const domain=(hostOnly?'':'.')+r.domain.replace(/^\./,'');
    const c={name:r.name,value:r.value,domain,path:r.path,httpOnly:!!r.httpOnly,secure:!!r.secure};
    const sameSite={no_restriction:'None',lax:'Lax',strict:'Strict'}[r.sameSite];
    if(sameSite)c.sameSite=sameSite;
    if(!session)c.expires=r.expirationDate;
    if(r.partitionKey?.topLevelSite){
      c.partitionKey=r.partitionKey.topLevelSite;
      c._crHasCrossSiteAncestor=r.partitionKey.hasCrossSiteAncestor??true;
    }
    const key=cookieIdentity(c);
    if(candidates.has(key))diagnostics.duplicate_count++;
    candidates.set(key,c);
  }
  // Chromium may reject a batch because of one malformed cookie. Split only
  // failed batches, then read back records and report counts without credentials.
  async function addBatch(batch){
    try{await context.addCookies(batch);}
    catch{
      if(batch.length===1)return;
      const midpoint=Math.floor(batch.length/2);
      await addBatch(batch.slice(0,midpoint));
      await addBatch(batch.slice(midpoint));
    }
  }
  const values=[...candidates.values()];
  for(let i=0;i<values.length;i+=128)await addBatch(values.slice(i,i+128));
  const accepted=new Map((await context.cookies()).map(c=>[cookieIdentity(c),c]));
  let missing=0;
  for(const [key,c] of candidates){
    const got=accepted.get(key);
    if(!got||got.value!==c.value){missing++;continue;}
    if(got.httpOnly!==c.httpOnly||got.secure!==c.secure||
       (c.sameSite&&got.sameSite!==c.sameSite)||
       Math.abs(got.expires-(c.expires??-1))>1){
      diagnostics.browser_adjusted_count++;
    }else{
      // The readback identity includes the exact domain (with host-only marker),
      // path, and partition key including its cross-site ancestor flag.
      diagnostics.imported_count++;
      diagnostics.scope_verified_count++;
      diagnostics[c.domain.startsWith('.')?'scope_verified_domain_count':'scope_verified_host_only_count']++;
      diagnostics[c.partitionKey?'scope_verified_partitioned_count':'scope_verified_unpartitioned_count']++;
    }
  }
  diagnostics.browser_rejected_count=missing;
  diagnostics.state=diagnostics.received_count===0?'empty_snapshot':
    diagnostics.imported_count===diagnostics.received_count?'complete':
    diagnostics.imported_count?'partial':'no_cookies_imported';
  return diagnostics;
}
function cookieHostScope(cookie, hostname) {
  const domain=cookie.domain.toLowerCase();
  if(!domain.startsWith('.'))return domain===hostname?'exact_host_only':null;
  if(domain.slice(1)===hostname)return 'exact_domain';
  return hostname.endsWith(domain)?'parent_domain':null;
}
function publicSuffixRules() {
  if(suffixRules)return suffixRules;
  const exact=new Set(),wildcard=new Set(),exception=new Set();
  try{
    const vendor=path.join(__dirname,'vendor');
    const meta=JSON.parse(fs.readFileSync(path.join(vendor,'public-suffix.json'),'utf8'));
    const data=fs.readFileSync(path.join(vendor,'public-suffix-list.txt'));
    if(data.length!==meta.bytes||crypto.createHash('sha256').update(data).digest('hex')!==meta.sha256)throw Error('Public suffix digest mismatch');
    for(const line of data.toString('utf8').split(/\r?\n/)){
      const rule=line.trim();
      if(!rule||rule.startsWith('//'))continue;
      const target=rule.startsWith('!')?exception:rule.startsWith('*.')?wildcard:exact;
      const domain=domainToASCII(rule.replace(/^(?:!|\*\.)/,'')).toLowerCase();
      if(!domain)throw Error('Invalid public suffix');
      target.add(domain);
    }
    if(!exact.has('com')||!exact.has('co.uk')||!wildcard.size||!exception.size)throw Error('Incomplete public suffix list');
  }catch{throw Error('COOKIE_SCOPE_PSL_UNAVAILABLE');}
  suffixRules={exact,wildcard,exception};
  return suffixRules;
}
function mainDomain(domain, rules) {
  const raw=domain.replace(/^\./,'').replace(/\.$/,'').toLowerCase();
  if(isIP(raw.replace(/^\[|\]$/g,'')))return raw;
  const normalized=domainToASCII(raw).toLowerCase();
  if(!normalized)return raw;
  const labels=normalized.split('.');
  let suffixLength=1;
  // The PSL's default rule is '*'; exceptions take priority over exact and wildcard matches.
  for(let index=0;index<labels.length;index++){
    const suffix=labels.slice(index).join('.'),length=labels.length-index;
    if(rules.exception.has(suffix))return suffix;
    if(rules.exact.has(suffix))suffixLength=Math.max(suffixLength,length);
    if(index>0&&rules.wildcard.has(suffix))suffixLength=Math.max(suffixLength,length+1);
  }
  return labels.slice(-Math.min(labels.length,suffixLength+1)).join('.');
}
function cookiePathMatches(cookiePath, requestPath) {
  return requestPath===cookiePath || (requestPath.startsWith(cookiePath) &&
    (cookiePath.endsWith('/') || requestPath[cookiePath.length]==='/'));
}
async function cookieScope(s, p) {
  const page=pageOf(s,p),currentUrl=page.url();
  let url;
  try{url=webUrl(currentUrl);}catch{throw Error('COOKIE_SCOPE_HTTP_PAGE_REQUIRED');}
  let all, forUrl;
  try{[all,forUrl]=await Promise.all([s.context.cookies(),s.context.cookies([url.href])]);}
  catch{throw Error('COOKIE_SCOPE_READ_FAILED');}
  if(page.isClosed()||page.url()!==currentUrl)throw Error('COOKIE_SCOPE_PAGE_CHANGED');
  const hostname=url.hostname.toLowerCase();
  const rules=publicSuffixRules(),main=mainDomain(hostname,rules),groups=new Map();
  const actual=new Map(forUrl.map(cookie=>[cookieIdentity(cookie),cookie]));
  const localHost=hostname==='localhost'||hostname.endsWith('.localhost')||hostname==='[::1]'||/^127\.\d+\.\d+\.\d+$/.test(hostname);
  const result={hostname,main_domain:main,main_domain_cookie_count:0,main_domain_other_host_count:0,
    host_match_count:0,url_match_count:forUrl.length,
    host_scope:{exact_host_only:0,exact_domain:0,parent_domain:0},
    url_scope:{exact_host_only:0,exact_domain:0,parent_domain:0},
    host_match_without_url_count:0,path_excluded_count:0,secure_excluded_count:0,
    other_url_excluded_count:0,partitioned_host_match_count:0,partitioned_url_match_count:0,
    partitioned_url_excluded_count:0,partition_transport_verified:false};
  for(const cookie of all){
    const scope=cookieHostScope(cookie,hostname);
    if(!groups.has(cookie.domain))groups.set(cookie.domain,mainDomain(cookie.domain,rules));
    if(groups.get(cookie.domain)===main){
      result.main_domain_cookie_count++;
      if(!scope)result.main_domain_other_host_count++;
    }
    if(!scope)continue;
    result.host_match_count++;
    result.host_scope[scope]++;
    const partitioned=!!cookie.partitionKey;
    if(partitioned)result.partitioned_host_match_count++;
    const key=cookieIdentity(cookie),got=actual.get(key);
    if(got){
      if(got.value!==cookie.value)throw Error('COOKIE_SCOPE_CHANGED_RETRY');
      actual.delete(key);
      result.url_scope[scope]++;
      if(partitioned)result.partitioned_url_match_count++;
      continue;
    }
    result.host_match_without_url_count++;
    if(partitioned)result.partitioned_url_excluded_count++;
    const pathMismatch=!cookiePathMatches(cookie.path,url.pathname);
    const secureMismatch=cookie.secure&&url.protocol!=='https:'&&!localHost;
    if(pathMismatch)result.path_excluded_count++;
    if(secureMismatch)result.secure_excluded_count++;
    if(!pathMismatch&&!secureMismatch)result.other_url_excluded_count++;
  }
  if(actual.size)throw Error('COOKIE_SCOPE_CHANGED_RETRY');
  return result;
}
function attachPage(s, page) {
  if(s.attachments.has(page))return s.attachments.get(page);
  const pending=(async()=>{
  const pid=id();s.pages.set(pid,page);s.active=pid;
  page.on('close',()=>{if(s.active===pid)s.active=[...s.pages].reverse().find(([,p])=>!p.isClosed())?.[0]||null;});
  page.on('console', msg=>{const v={page_id:pid,type:msg.type(),text:msg.text(),location:msg.location()};s.console.push(v);if(s.console.length>2000)s.console.shift();record(s,'console',v);});
  page.on('pageerror', err=>record(s,'console',{page_id:pid,type:'pageerror',text:err.message}));
  page.on('dialog', d=>{s.dialogs.set(pid,d);record(s,'dialogs',{page_id:pid,type:d.type(),message:d.message()});});
  page.on('download', d=>{
    const did=id();const file=output(s,did+'-'+d.suggestedFilename());const row={id:did,page_id:pid,state:'running',url:d.url(),path:file,source:'browser'};s.downloads.set(did,row);
    d.saveAs(file).then(async()=>{const err=await d.failure();row.state=err?'failed':'completed';if(err)row.error='Browser download failed';else row.bytes=fs.statSync(file).size;record(s,'downloads',row);}).catch(()=>{row.state='failed';record(s,'downloads',row);});
  });
  page.on('websocket', ws=>{
    const emit=(direction,event)=>record(s,'websockets',{page_id:pid,url:ws.url(),direction,payload:typeof event.payload==='string'?event.payload:Buffer.from(event.payload).toString('base64'),binary:typeof event.payload!=='string'});
    ws.on('framesent',e=>emit('sent',e));ws.on('framereceived',e=>emit('received',e));
  });
  const cdp=await s.context.newCDPSession(page);s.cdp.set(pid,cdp);
  await cdp.send('Network.enable');await cdp.send('Page.enable');await cdp.send('DOM.enable');
  await addons.attach(s,pid,cdp);
  cdp.on('Network.eventSourceMessageReceived',e=>record(s,'eventsource',{page_id:pid,...e}));
  cdp.on('Network.requestWillBeSentExtraInfo',e=>record(s,'network-extra',{page_id:pid,...e}));
  cdp.on('Network.responseReceivedExtraInfo',e=>record(s,'network-extra',{page_id:pid,...e}));
  })();s.attachments.set(page,pending);return pending;
}
function creationRequest(p){
  if(!tickets.has(p.session_ticket) || (!creations.has(p.session_ticket) && Date.now()-tickets.get(p.session_ticket)>600000))throw Error('PREPARE_SESSION_REQUIRED: use this conversation own server-generated ticket');
  if(!p.request_id)throw Error('Stable request_id required');
  const {cookies,cookie_revision,cookie_snapshot,...callerParams}=p;
  const signature=hash(Object.fromEntries(Object.entries(callerParams).sort(([a],[b])=>a.localeCompare(b))));
  const previous=creations.get(p.session_ticket);
  if(previous&&previous.signature!==signature)throw Error('REQUEST_CONFLICT');
  return {signature,previous};
}
async function create(p) {
  const {signature,previous}=creationRequest(p);
  if(previous)return previous.promise;
  if([...sessions.values()].filter(s=>!s.closed).length+pendingCreates>=16)throw Error('SESSION_LIMIT: close an owned session before allocating more');
  pendingCreates++;
  let ownedServer,timedOut=false,timer;
  const building=(async()=>{
    const sid=id(),key=crypto.randomBytes(32).toString('hex'),dir=path.join(ROOT,sid);fs.mkdirSync(dir,{recursive:true});
    let server,browser,context;
    if(p.enable_extensions){
      context=await chromium.launchPersistentContext(path.join(dir,'profile'),{executablePath:EXECUTABLE,headless:p.headless!==false,chromiumSandbox:true,timeout:30000,acceptDownloads:true,viewport:{width:1440,height:960},ignoreDefaultArgs:['--disable-extensions'],args:['--enable-unsafe-extension-debugging']});
      browser=context.browser();server={kill:async()=>{await Promise.race([context.close(),new Promise((_,reject)=>setTimeout(()=>reject(Error('EXTENSION_BROWSER_CLOSE_TIMEOUT')),10000).unref())]);}};
    }else{
      server=await chromium.launchServer({executablePath:EXECUTABLE,host:'127.0.0.1',headless:p.headless!==false,chromiumSandbox:true,timeout:30000});
      ownedServer=server;
      browser=await chromium.connect(server.wsEndpoint(),{timeout:15000});
      context=await browser.newContext({acceptDownloads:true,viewport:{width:1440,height:960}});
    }
    ownedServer=server;if(timedOut){await server.kill();throw Error('SESSION_CREATE_TIMEOUT');}
    const rootCdp=await browser.newBrowserCDPSession();
    const s={id:sid,key,dir,server,browser,context,rootCdp,pages:new Map(),frames:new Map(),frameIds:new WeakMap(),attachments:new WeakMap(),cdp:new Map(),dialogs:new Map(),requests:new Map(),requestIds:new WeakMap(),console:[],downloads:new Map(),operations:new Map(),queue:Promise.resolve(),pendingBodies:new Set(),bodyBytes:0,bodyLimit:p.body_limit_mb*1024*1024||16*1024*1024,bodyBudget:256*1024*1024,droppedRequests:0,events:[],subscriptions:new Set(),droppedEvents:0};
    sessions.set(sid,s);
    s.extensionCapable=!!p.enable_extensions;
    try {
      if(p.cookie_snapshot)s.cookieImport=await importCookies(context,p.cookies||[],p.cookie_snapshot);
      s.cookieSnapshotTime=p.cookie_revision||null;
      context.on('request', req=>{
        const rid=id();s.requestIds.set(req,rid);
        if(s.requests.size>=10000){s.droppedRequests++;return;}
        let page_id;try{const page=req.frame().page();page_id=[...s.pages].find(([,p])=>p===page)?.[0];}catch{}
        const row={id:rid,url:req.url(),method:req.method(),type:req.resourceType(),page_id,started:Date.now(),post_data:req.postData(),headers:req.headers()};s.requests.set(rid,{row,request:req});record(s,'network',{event:'request',...row});
      });
      context.on('requestfailed',req=>{const entry=s.requests.get(s.requestIds.get(req));if(entry){entry.row.failed=req.failure()?.errorText;record(s,'network',{event:'failed',...entry.row});}});
      context.on('response',resp=>{
        const entry=s.requests.get(s.requestIds.get(resp.request()));if(!entry)return;
        entry.response=resp;Object.assign(entry.row,{status:resp.status(),response_headers:resp.headers()});
        const pending=(async()=>{
          entry.row.headers=await resp.request().allHeaders();entry.row.response_headers=await resp.allHeaders();
          try{entry.row.server_ip=(await resp.serverAddr())?.ipAddress;}catch{}
          const size=Number(entry.row.response_headers['content-length']||0);
          if(size>s.bodyLimit||s.bodyBytes+size>s.bodyBudget){entry.row.body_skipped='capture_limit; use download_url for full streaming file';return;}
          try{const body=await resp.body();if(body.length>s.bodyLimit||s.bodyBytes+body.length>s.bodyBudget){entry.row.body_skipped='capture_limit; use download_url';return;}entry.body=body;s.bodyBytes+=body.length;entry.row.body_bytes=body.length;}catch{entry.row.body_skipped='body unavailable (redirect, cache, stream or closed request)';}
        })().catch(()=>{entry.row.body_skipped='capture unavailable (closed context or request)';}).finally(()=>{record(s,'network',{event:'response',...entry.row});s.pendingBodies.delete(pending);});s.pendingBodies.add(pending);
      });
      context.on('page',page=>attachPage(s,page).catch(()=>record(s,'errors',{error:'page instrumentation unavailable'})));
      for(const existing of context.pages())await attachPage(s,existing);
      const page=context.pages()[0]||await context.newPage();await attachPage(s,page);
      return {...summary(s),session_key:key,extension_capable:!!p.enable_extensions,source_id:p.source_id||null,cookie_snapshot_time:s.cookieSnapshotTime,cookie_import:s.cookieImport||null,notice:'Independent Chromium process and context. Website account/server-side changes can still affect sessions sharing that account.'};
    } catch(e){sessions.delete(sid);await server.kill();throw e;}
  })();
  building.catch(()=>{ownedServer?.kill().catch(()=>{});});
  const pending=Promise.race([building,new Promise((_,reject)=>{timer=setTimeout(()=>{timedOut=true;ownedServer?.kill().catch(()=>{});reject(Error('SESSION_CREATE_TIMEOUT'));},45000);})]).finally(()=>clearTimeout(timer));
  pending.then(()=>pendingCreates--,()=>pendingCreates--);creations.set(p.session_ticket,{signature,promise:pending});return pending;
}
async function operation(s,p,fn) {
  if(!p.request_id||p.request_id.length>200)throw Error('Stable bounded request_id required');
  const signature=hash(p),key=p.request_id;
  const prev=s.operations.get(key);if(prev){if(prev.signature!==signature)throw Error('REQUEST_CONFLICT');return prev.promise;}
  const journal=path.join(s.dir,'operation-'+hash(key)+'.json');
  if(fs.existsSync(journal))throw Error('OPERATION_UNKNOWN: inspect the original result before retrying');
  const promise=s.queue.then(async()=>{
    if(s.closed||s.closePromise)throw Error('SESSION_CLOSED');
    if(s.uncertain)throw Error('SESSION_OPERATION_UNCERTAIN: inspect state or close this session; no blind replay');
    atomic(journal,{state:'executing',signature});
    let timer;
    try {const result=await Promise.race([fn(),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('OPERATION_TIMEOUT')),45000);})]);atomic(journal,{state:'completed',signature});return result;}
    catch(e){if(e.message==='OPERATION_TIMEOUT')s.uncertain=true;atomic(journal,{state:'unknown',signature});throw e;}finally{clearTimeout(timer);}
  });s.queue=promise.catch(()=>{});s.operations.set(key,{signature,promise});return promise;
}
async function download(s,p) {
  const observed=p.network_id?s.requests.get(p.network_id):null;if(p.network_id&&!observed)throw Error('REQUEST_NOT_OWNED');
  const url=webUrl(observed?observed.row.url:p.url).href;const did=id();const file=output(s,did+'-'+(p.filename||path.basename(new URL(url).pathname)||'download.bin'));
  const entry={id:did,state:'running',url,path:file,bytes:0,source:'http'};s.downloads.set(did,entry);
  const controller=new AbortController();entry.abort=()=>controller.abort();
  const initial=[...s.requests.values()].find(e=>e.row.url===url);
  let baseHeaders={};if(initial)for(const [k,v]of Object.entries(initial.row.headers||{}))if(['accept','authorization','referer','user-agent'].includes(k.toLowerCase()))baseHeaders[k]=v;
  (async()=>{
    let target=url,origin=new URL(url).origin;const timer=setTimeout(()=>controller.abort(),3600000);
    try{
      for(let redirect=0;redirect<16;redirect++){
        const u=webUrl(target),headers={...baseHeaders};
        if(u.origin!==origin){for(const k of Object.keys(headers))if(!['accept','user-agent'].includes(k.toLowerCase()))delete headers[k];}
        const jar=await s.context.cookies(target);if(jar.length)headers.Cookie=jar.map(c=>c.name+'='+c.value).join('; ');
        const response=await new Promise((resolve,reject)=>{const req=(u.protocol==='https:'?https:http).get(u,{headers,signal:controller.signal},resolve);req.setTimeout(45000,()=>req.destroy(Error('DOWNLOAD_IDLE_TIMEOUT')));req.on('error',reject);});
        if([301,302,303,307,308].includes(response.statusCode)&&response.headers.location){response.resume();target=new URL(response.headers.location,target).href;continue;}
        if(response.statusCode<200||response.statusCode>=300){response.resume();throw Error('DOWNLOAD_HTTP_'+response.statusCode);}
        entry.partial=response.statusCode===206;entry.content_range=response.headers['content-range'];
        entry.content_type=response.headers['content-type'];entry.content_disposition=response.headers['content-disposition'];
        response.on('data',buf=>entry.bytes+=buf.length);
        await pipeline(response,fs.createWriteStream(file+'.part',{flags:'wx'}));fs.renameSync(file+'.part',file);entry.state='completed';entry.final_url=target;record(s,'downloads',entry);return;
      }
      throw Error('DOWNLOAD_REDIRECT_LIMIT');
    }catch(e){entry.state=controller.signal.aborted?'cancelled':'failed';entry.error=/^DOWNLOAD_[A-Z0-9_]+$/.test(e.message)?e.message:'DOWNLOAD_FAILED';record(s,'downloads',entry);}finally{clearTimeout(timer);delete entry.abort;}
  })();return {download_id:did,state:'running',path:file,notice:'Streamed asynchronously; query downloads before retrying. Files are never executed.'};
}
async function upload(s,p,page,target) {
  if(!p.trigger_selector){
    await target.locator(p.selector).setInputFiles(p.files);
  }else{
    // Intercept the picker before the application click. A separate click and
    // setInputFiles can cancel the application-owned picker in between calls.
    const [event,clicked]=await Promise.allSettled([
      page.waitForEvent('filechooser',{timeout:15000}),
      target.locator(p.trigger_selector).click({timeout:15000})
    ]);
    if(clicked.status!=='fulfilled')throw Error('FILE_CHOOSER_TRIGGER_FAILED: no files applied; inspect the application state');
    if(event.status!=='fulfilled')throw Error('FILE_CHOOSER_NOT_OBSERVED: no files applied; inspect the application picker');
    const chooser=event.value,input=chooser.element();
    const frame=p.frame_id?target:page.mainFrame();
    if(await input.ownerFrame()!==frame)throw Error('FILE_CHOOSER_TARGET_MISMATCH: chooser belongs to a different frame; no files applied');
    let expected;
    try{
      expected=await target.locator(p.selector).elementHandle({timeout:2000});
      if(!await input.evaluate((element,other)=>element===other,expected))throw Error('Different file input');
    }catch{
      throw Error('FILE_CHOOSER_TARGET_MISMATCH: chooser is not the selected input; no files applied');
    }finally{await expected?.dispose().catch(()=>{});}
    try{await chooser.setFiles(p.files,{timeout:15000});}
    catch{throw Error('UPLOAD_SELECTION_UNCERTAIN: inspect the application queue before continuing; do not retry with a different request ID');}
  }
  return {...summary(s),upload:{mode:p.trigger_selector?'filechooser':'direct_input',
    state:'selection_completed',requested_file_count:p.files.length,queue_state:'unverified',delivery_state:'unverified',
    notice:'The browser selection operation completed. Verify the application queue and delivery separately; the application may clear the input.'}};
}
async function act(s,p) {
  if(p.action==='new_page'){const child=await s.context.newPage();await attachPage(s,child);if(p.url)await child.goto(webUrl(p.url).href,{waitUntil:'domcontentloaded',timeout:30000});return summary(s);}
  const page=pageOf(s,p),target=frameOf(s,p);page.setDefaultTimeout(15000);
  switch(p.action){
    case 'navigate':await page.goto(webUrl(p.url).href,{waitUntil:'domcontentloaded',timeout:30000});break;
    case 'new_page':{const child=await s.context.newPage();await attachPage(s,child);if(p.url)await child.goto(webUrl(p.url).href,{waitUntil:'domcontentloaded',timeout:30000});break;}
    case 'close_page':await page.close();break;
    case 'click':await target.locator(p.selector).click();break;
    case 'fill':await target.locator(p.selector).fill(p.value);break;
    case 'press':await target.locator(p.selector||'body').press(p.value);break;
    case 'select':await target.locator(p.selector).selectOption(p.value);break;
    case 'hover':await target.locator(p.selector).hover();break;
    case 'back':await page.goBack({waitUntil:'domcontentloaded',timeout:30000});break;
    case 'scroll':await page.mouse.wheel(0,Number(p.value)||600);break;
    case 'upload':return upload(s,p,page,target);
    case 'dialog':{const d=s.dialogs.get(p.page_id||s.active);if(!d)throw Error('No pending dialog');if(p.value==='dismiss')await d.dismiss();else await d.accept(p.value||'');s.dialogs.delete(p.page_id||s.active);break;}
    default:throw Error('Unknown browser action');
  }return summary(s);
}
async function call(name,p){
  if(name==='prepare_session'){for(const [key,created]of tickets)if(!creations.has(key)&&Date.now()-created>600000)tickets.delete(key);if(tickets.size>1000)throw Error('TICKET_LIMIT');const ticket=crypto.randomBytes(32).toString('hex');tickets.set(ticket,Date.now());return {session_ticket:ticket,expires_in_seconds:600,notice:'Keep this ticket within this conversation. Identical human-chosen request IDs in different conversations never share a browser.'};}
  if(name==='resume_creation'){const {previous}=creationRequest(p);return previous?{found:true,session:await previous.promise}:{found:false};}
  if(name==='new_session')return create(p);
  const s=checked(null,p);
  if(name==='close_session'){
    if(s.closed)return {closed:true,output_dir:s.dir,har_path:path.join(s.dir,'network.har')};
    if(!s.closePromise){
      s.closePromise=(async()=>{
        for(const d of s.downloads.values())if(d.abort)d.abort();
        let timer;
        try{
          if(s.extensionCapable){
            await Promise.race([s.browser.close(),new Promise(resolve=>{timer=setTimeout(resolve,5000);})]);
            await s.server.kill();
          }else{
            const graceful=await Promise.race([s.server.close().then(()=>true,()=>false),new Promise(resolve=>{timer=setTimeout(()=>resolve(false),5000);})]);
            if(!graceful)await s.server.kill();
          }
          writeHar(s);s.closed=true;
          return {closed:true,output_dir:s.dir,har_path:path.join(s.dir,'network.har')};
        }finally{clearTimeout(timer);}
      })();
      s.closePromise.catch(()=>{s.closePromise=null;});
    }
    return s.closePromise;
  }
  if(s.closePromise && !s.closed && name!=='session_status' && name!=='downloads')throw Error('SESSION_CLOSING');
  if(s.closed && name!=='session_status' && name!=='downloads')throw Error('SESSION_CLOSED');
  if(name==='media_streams')return media.inspect(s,PYTHON,p);
  if(name==='list_addons')return addons.list(s);
  if(name==='session_status')return {...summary(s),cookie_snapshot_time:s.cookieSnapshotTime,cookie_import:s.cookieImport||null,downloads:[...s.downloads.values()].map(({abort,...v})=>redact(v)),capture:{requests:s.requests.size,dropped:s.droppedRequests,body_bytes:s.bodyBytes,body_limit_bytes:s.bodyLimit},pending_dialogs:[...s.dialogs].map(([page_id,d])=>({page_id,type:d.type(),message:redact(d.message())}))};
  if(name==='cookie_scope')return cookieScope(s,p);
  if(name==='network'){
      if(p.network_id){const e=s.requests.get(p.network_id);if(!e)throw Error('REQUEST_NOT_OWNED');const value={...e.row,body_base64:e.body?.toString('base64')};return p.raw?{private_capture:value}:redact({...e.row,body_preview:e.body?.subarray(0,12000).toString('utf8')});}
    const start=p.offset||0;return {requests:[...s.requests.values()].slice(start,start+100).map(e=>redact(e.row)),total:s.requests.size,offset:start,dropped:s.droppedRequests,log:path.join(s.dir,'network.jsonl')};
  }
  if(name==='console')return {messages:redact(s.console.slice(p.offset||0,(p.offset||0)+100)),log:path.join(s.dir,'console.jsonl')};
  if(name==='devtools_events'){const rows=s.events.slice(p.offset||0,(p.offset||0)+(p.limit||25));return p.raw?{private_capture:{events:rows,dropped:s.droppedEvents}}:{events:redact(rows),total:s.events.length,dropped:s.droppedEvents,log:path.join(s.dir,'devtools-events.jsonl')};}
  if(name==='downloads')return {downloads:[...s.downloads.values()].map(({abort,...v})=>redact(v))};
  return operation(s,{...p,method:name},async()=>{
    if(name==='load_extension')return addons.loadExtension(s,p);
    if(name==='unload_extension'){
      if(!s.extensions?.has(p.extension_id))return {removed:true,reused:true};
      await s.rootCdp.send('Extensions.uninstall',{id:p.extension_id});s.extensions.delete(p.extension_id);return {removed:true};
    }
    if(name==='open_extension'){
      const target=addons.extensionPage(s,p),child=await s.context.newPage();await attachPage(s,child);await child.goto(target,{waitUntil:'domcontentloaded',timeout:20000});return summary(s);
    }
    if(name==='load_userscript')return addons.loadScript(s,p);
    if(name==='remove_userscript')return addons.removeScript(s,p);
    if(name==='action')return act(s,p);
    const page=pageOf(s,p);
    if(name==='snapshot'){
      const target=frameOf(s,p),dom=await target.content(),aria=await target.locator('body').ariaSnapshot();const file=output(s,id()+'-dom.html');fs.writeFileSync(file,dom);
      const frames=[];for(const f of page.frames()){let fid=s.frameIds.get(f);if(!fid){fid=id();s.frameIds.set(f,fid);s.frames.set(fid,f);}const row={frame_id:fid,name:f.name(),url:redact(f.url())};try{const name=output(s,id()+'-frame.html');fs.writeFileSync(name,await f.content());row.dom_path=name;}catch{row.unavailable='frame navigated or detached';}frames.push(row);}return {url:redact(page.url()),title:await page.title(),aria:aria.slice(0,24000),aria_truncated:aria.length>24000,dom_path:file,frames};
    }
    if(name==='screenshot'){
      const file=output(s,id()+'.png'),pid=p.page_id||s.active,metrics=s.cdp.get(pid)._ownedMetrics;
      try{await page.screenshot({path:file,fullPage:p.full_page!==false,timeout:20000});}
      finally{if(metrics&&!page.isClosed())await s.cdp.get(pid).send('Emulation.setDeviceMetricsOverride',metrics);}
      return {path:file};
    }
    if(name==='evaluate'){const result=await frameOf(s,p).evaluate(p.expression);return {value:redact(result)};}
    if(name==='devtools'){
      if(!/^[A-Za-z]+\.[A-Za-z]+$/.test(p.command))throw Error('Use a CDP Domain.method name');
      const channel=p.target==='browser'||(p.target!=='page'&&/^(Browser|Target|SystemInfo|Schema|Tracing|Extensions)\./.test(p.command))?s.rootCdp:s.cdp.get(p.page_id||s.active);
      const params=p.params||{},pageChannel=s.cdp.get(p.page_id||s.active);
      // Keep Playwright's viewport in sync: screenshot otherwise restores its
      // original desktop viewport even though the external CDP command passed.
      if(channel===pageChannel&&p.command==='Emulation.setDeviceMetricsOverride'&&params.width>0&&params.height>0){
        if(!channel._originalViewport)channel._originalViewport=page.viewportSize();
        await page.setViewportSize({width:params.width,height:params.height});
      }
      const result=await channel.send(p.command,params);
      if(channel===pageChannel&&p.command==='Emulation.setDeviceMetricsOverride')channel._ownedMetrics={...params};
      if(channel===pageChannel&&p.command==='Emulation.clearDeviceMetricsOverride'){
        delete channel._ownedMetrics;
        if(channel._originalViewport){await page.setViewportSize(channel._originalViewport);delete channel._originalViewport;}
      }
      return p.raw?{private_capture:result}:{value:redact(result)};
    }
    if(name==='devtools_subscribe'){
      for(const event of p.events){
        if(!/^[A-Za-z]+\.[A-Za-z]+$/.test(event))throw Error('Use CDP Domain.event names');
        const page_id=p.page_id||s.active;
        const browserTarget=p.target==='browser'||(p.target!=='page'&&/^(Browser|Target|SystemInfo|Schema|Tracing)\./.test(event));
        const key=(browserTarget?'browser':page_id)+':'+event;if(s.subscriptions.has(key))continue;
        const channel=browserTarget?s.rootCdp:s.cdp.get(page_id);
        channel.on(event,params=>{const row={event,page_id,params};s.events.push(row);if(s.events.length>1000){s.events.shift();s.droppedEvents++;}record(s,'devtools-events',row);});
        s.subscriptions.add(key);
      }return {subscribed:[...s.subscriptions],notice:'Enable the relevant CDP domain with devtools if required; events only concern this owned browser'};
    }
    if(name==='download_url')return download(s,p);
    if(name==='download_stream'){
      const result=await media.capture(s,p,{python:PYTHON,ffmpeg:FFMPEG,redact});
      if(result.direct)return download(s,{...p,network_id:result.candidate.network_id,url:result.candidate.url});
      return result;
    }
    if(name==='save_response'){
      const entry=s.requests.get(p.network_id);if(!entry)throw Error('REQUEST_NOT_OWNED');
      if(!entry.body)throw Error('BODY_NOT_AVAILABLE: inspect capture limits; GET resources can use streaming download_url without replaying POST');
      const name=p.filename||path.basename(new URL(entry.row.url).pathname)||'response.bin';const file=output(s,id()+'-'+name);fs.writeFileSync(file,entry.body,{flag:'wx'});return {path:file,bytes:entry.body.length,network_id:p.network_id,refetched:false};
    }
    if(name==='export_capture'){
      if(p.raw){const value={requests:[...s.requests.values()].map(e=>({...e.row,body_base64:e.body?.toString('base64')})),notice:'Per-response and total capture limits apply; skipped bodies are explicitly marked'};if(Buffer.byteLength(JSON.stringify(value))>8*1024*1024)throw Error('EXPORT_LIMIT: request individual raw network records');return {private_capture:value};}
      const file=output(s,id()+'-capture.json');fs.writeFileSync(file,JSON.stringify(redact({requests:[...s.requests.values()].map(e=>e.row),console:s.console,dropped:s.droppedRequests}),null,2));return {path:file,websockets_path:path.join(s.dir,'websockets.jsonl'),eventsource_path:path.join(s.dir,'eventsource.jsonl'),har_path:writeHar(s),har_redacted:true};
    }
    throw Error('Unknown operation');
  });
}
const input=readline.createInterface({input:process.stdin,crlfDelay:Infinity});
let closing=false;
input.on('line',line=>{
  if(Buffer.byteLength(line)>12*1024*1024){process.stdout.write(JSON.stringify({id:null,error:'REQUEST_TOO_LARGE'})+'\n');return;}
  let message;try{message=JSON.parse(line);}catch{return;}
  Promise.resolve().then(()=>call(message.method,message.params||{})).then(result=>{const line=JSON.stringify({id:message.id,result});if(Buffer.byteLength(line)>24*1024*1024)throw Error('RESULT_LIMIT: request smaller/chunked protocol data; other sessions are unaffected');process.stdout.write(line+'\n');}).catch(err=>process.stdout.write(JSON.stringify({id:message.id,error:redact(String(err.message)).slice(0,1200)})+'\n'));
});
async function shutdown(){if(closing)return;closing=true;await Promise.allSettled([...sessions.values()].map(async s=>{for(const d of s.downloads.values())d.abort?.();await s.server.kill();writeHar(s);}));process.exit(0);}
input.on('close',shutdown);process.on('SIGTERM',shutdown);process.on('SIGINT',shutdown);
