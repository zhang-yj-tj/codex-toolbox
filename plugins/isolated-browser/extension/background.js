'use strict';
const isFirefox=(globalThis.browser||globalThis.chrome).runtime.getURL('').startsWith('moz-extension://');
const api=isFirefox?(globalThis.browser||globalThis.chrome):(globalThis.chrome||globalThis.browser);
let busy=null,timer;
let migration=Promise.resolve();
const ALARM='local-login-sync';
const HOST_NAMESPACE='com.codextoolbox.isolated_browser';
const NATIVE_PROTOCOL=1;
const ERRORS={
  PAIRING_INVALID:'已保存的本地连接异常，请在隔离浏览器的 Codex 对话中检查原登录来源。',
  NATIVE_UNAVAILABLE:'尚未连接。请先在隔离浏览器的 Codex 对话中选择并准备当前浏览器，扩展随后自动重试。',
  NATIVE_NOT_PREPARED:'本机接入尚未准备完成，请在隔离浏览器的 Codex 对话中准备当前浏览器。',
  NATIVE_CONFIGURATION_INVALID:'本机接入配置无法读取，请检查原配置状态。',
  NATIVE_INSTANCE_INVALID:'扩展实例标识无效，请核对当前扩展配置。',
  NATIVE_HOST_NOT_FOUND:'浏览器没有找到本机消息主机，请核对当前 Windows 用户的原生登记。',
  NATIVE_HOST_FORBIDDEN:'浏览器拒绝访问本机消息主机，请核对扩展允许来源和浏览器策略。',
  NATIVE_HOST_START_FAILED:'浏览器找到了本机消息主机，启动未成功，请核对主机清单和启动器。',
  NATIVE_HOST_DISCONNECTED:'本机消息主机在回复前断开，请核对启动器及当前插件入口。',
  NATIVE_HOST_COMMUNICATION_FAILED:'浏览器与本机消息主机通信失败。',
  NATIVE_API_FAILED:'浏览器原生消息请求失败，浏览器未提供可识别的具体错误。',
  NATIVE_PROTOCOL_INVALID:'本机消息协议不兼容，请检查当前实际加载的插件版本。',
  NATIVE_FRAME_INVALID:'本机消息帧无效，请检查连接程序。',
  NATIVE_REQUEST_EXPIRED:'本机接入请求已过期，请核对本机时间后重试。',
  NATIVE_REQUEST_TIMEOUT:'启动器未在期限内收到浏览器请求。',
  NATIVE_CONNECTION_TIMEOUT:'启动器等待本机连接程序回复超时。',
  NATIVE_PYTHON_MISSING:'本机启动器绑定的 Python 不可用，请重新准备原已选择的浏览器。',
  NATIVE_ENTRY_MISSING:'本机启动器绑定的插件入口不可用，请重新准备原已选择的浏览器。',
  NATIVE_CHILD_START_FAILED:'本机启动器未能启动 Python 连接程序。',
  NATIVE_CHILD_RESPONSE_INVALID:'Python 连接程序未返回有效的原生消息。',
  NATIVE_RESPONSE_INVALID:'本机消息主机返回了无效连接回执。',
  NATIVE_DPAPI_UNAVAILABLE:'当前 Windows 用户无法访问来源加密状态，请在已授权的来源所属账号中核对。',
  NATIVE_PAIRING_CONFLICT:'同一扩展实例的既有来源绑定不一致，请检查原来源。',
  NATIVE_SOURCE_STATE_FAILED:'本机无法登记或读取来源状态，请核对当前账户及来源文件。',
  NATIVE_SOURCE_BUSY:'来源正在处理其他请求，稍后自动重试。',
  NATIVE_RECEIVER_UPGRADE_REQUIRED:'本机接收服务协议不兼容，请核对当前实际运行版本。',
  NATIVE_RECEIVER_PORT_IN_USE:'本机接收服务端口被其他进程占用。',
  NATIVE_RECEIVER_RUNTIME_CHANGED:'本机接收服务身份在连接过程中发生变化。',
  NATIVE_RECEIVER_BUSY:'本机接收服务正在启动，稍后自动重试。',
  NATIVE_RECEIVER_START_FAILED:'本机接收服务启动或身份检查失败。',
  NATIVE_BROWSER_UNVERIFIED:'本机接入未能验证当前浏览器，请检查选定的浏览器及安装路径。',
  NATIVE_EXTENSION_UNAUTHORIZED:'本机接入未接受扩展身份，请使用插件提供的扩展目录。',
  NATIVE_SOURCE_DISABLED:'此登录来源已通过 Codex 对话停用，需在对话中启用后才会同步。',
  NATIVE_CONNECTION_FAILED:'本机自动连接失败。请检查隔离浏览器接入状态和本地接收服务。',
  CONNECTION_CHANGED:'原连接身份发生变化。请检查原登录来源，已有连接保留。',
  SYNC_PAUSED:'当前配置的扩展同步已停用。',
  PAIRING_CHANGED:'配对已变更，等待新来源同步。',
  STORE_UNAVAILABLE:'所选Cookie容器不可用，请检查当前浏览器配置及容器。',
  STORE_MIXED:'浏览器返回多个Cookie容器，未同步。请选择一个独立来源。',
  COOKIE_READ_FAILED:'浏览器Cookie读取失败，请检查本扩展的Cookie与网站访问权限。',
  RECEIVER_OFFLINE:'无法连接本机接收服务，请在隔离浏览器的 Codex 对话中检查服务及端口。',
  AUTH_OR_SNAPSHOT_FAILED:'接收端未接受快照，请检查配对、来源启用状态及Windows账号。',
  PROOF_FAILED:'接收端配对身份未通过，旧资料保留。',
  RECEIVER_UPGRADE_REQUIRED:'接收服务仍是旧版本，请启动新版接收服务后同步。',
  SNAPSHOT_COOKIE_LIST_INVALID:'快照格式或数量超过接收范围，旧资料保留。',
  SNAPSHOT_ALL_COOKIES_REJECTED:'快照中Cookie全部被拒绝，旧资料保留。',
  COOKIE_STORE_INVALID:'Cookie容器标识无效。',
  COOKIE_STORE_CHANGED:'来源的Cookie容器发生变更，请为另一个容器建立独立来源。'
};
function valid(config){
  const url=new URL(config.endpoint);
  if(url.protocol!=='http:'||url.hostname!=='127.0.0.1'||!url.port||url.pathname!=='/'||url.search||url.hash||url.username||url.password||!/^[a-f0-9]{32}$/.test(config.source_id)||typeof config.secret!=='string'||config.secret.length<32||('store_id' in config&&typeof config.store_id!=='string')||(config.store_id||'').length>128)throw Error('PAIRING_INVALID');
  return {...config,endpoint:url.origin,store_id:config.store_id||''};
}
async function current(){
  const {pairing,paused}=await api.storage.local.get(['pairing','paused']);
  if(paused||!pairing)return null;
  try{return valid(pairing);}catch{throw Error('PAIRING_INVALID');}
}
function browserCandidates(){
  if(isFirefox)return ['firefox'];
  const agent=globalThis.navigator;
  const edge=agent?.userAgentData?.brands?.some(brand=>brand.brand==='Microsoft Edge')||/\bEdg\//.test(agent?.userAgent||'');
  // A Chromium browser may omit its product brand. Native launchers validate the actual executable path.
  return [...(edge?['edge','chrome']:['chrome','edge']),'360se','360chromex'];
}
function nativeApiError(error){
  // Classify stable browser API errors. Never persist raw exception strings:
  // Chromium/Gecko can include local paths or extensions in their messages.
  const message=typeof error?.message==='string'?error.message:'';
  if(/(?:native (?:messaging )?host|native application).*(?:not found|does not exist|not installed)|\bhost not found\b|no such native application/i.test(message))return 'NATIVE_HOST_NOT_FOUND';
  if(/(?:access|permission).*(?:native (?:messaging )?host|native application).*(?:forbidden|denied)|(?:forbidden|not allowed|permission denied).*(?:native (?:messaging )?host|native application)/i.test(message))return 'NATIVE_HOST_FORBIDDEN';
  if(/(?:failed|unable|could not) to (?:start|launch).*(?:native (?:messaging )?host|native application)/i.test(message))return 'NATIVE_HOST_START_FAILED';
  if(/(?:native (?:messaging )?host|native application).*(?:exited|disconnected|closed)|message port closed/i.test(message))return 'NATIVE_HOST_DISCONNECTED';
  if(/(?:communicating|communication).*(?:native (?:messaging )?host|native application)/i.test(message))return 'NATIVE_HOST_COMMUNICATION_FAILED';
  return 'NATIVE_API_FAILED';
}
async function connect(force=false){
  await migration;
  const {paused,instanceId}=await api.storage.local.get(['paused','instanceId']);
  if(paused)throw Error('SYNC_PAUSED');
  const previous=await current();
  if(previous&&(!previous.native||!force))return previous;
  if(typeof api.runtime.sendNativeMessage!=='function'){
    await api.storage.local.set({nativeAttempts:[]});
    throw Error('NATIVE_UNAVAILABLE');
  }
  let instance=instanceId;
  if(!instance){
    instance=crypto.randomUUID();
    // Save before requesting a source. Every retry and worker restart uses the same instance.
    await api.storage.local.set({instanceId:instance});
  }
  const origin=api.runtime.getURL('').replace(/\/$/,'');
  let response;
  const attempts=[];
  for(const product of browserCandidates()){
    try{
      response=await api.runtime.sendNativeMessage(HOST_NAMESPACE+'.'+product,
        {type:'connect',protocol:NATIVE_PROTOCOL,instance_id:instance,origin,issued_at:Date.now()});
    }catch(error){
      attempts.push({browser:product,code:nativeApiError(error)});
      continue;
    }
    if(response?.ok&&response.protocol===NATIVE_PROTOCOL){attempts.push({browser:product,code:'NATIVE_CONNECTED'});break;}
    const code=response?.ok?'NATIVE_PROTOCOL_INVALID':Object.hasOwn(ERRORS,response?.error)?response.error:'NATIVE_RESPONSE_INVALID';
    attempts.push({browser:product,code});
    if(code==='NATIVE_BROWSER_UNVERIFIED'){
      continue;
    }
    await api.storage.local.set({nativeAttempts:attempts});
    throw Error(code);
  }
  await api.storage.local.set({nativeAttempts:attempts});
  if(!response?.ok||response.protocol!==NATIVE_PROTOCOL){
    // A fallback host for a different product rejecting the caller cannot
    // erase an actionable failure from the preferred browser's host.
    const preferred=attempts[0]?.code;
    const relevant=attempts.find(attempt=>!['NATIVE_HOST_NOT_FOUND','NATIVE_BROWSER_UNVERIFIED','NATIVE_API_FAILED'].includes(attempt.code));
    throw Error(relevant?.code||preferred||'NATIVE_UNAVAILABLE');
  }
  const config=valid({...response.pairing,native:true});
  // Preserve a prior binding even if an unexpected host/receiver returns another key or source.
  if(previous&&(previous.source_id!==config.source_id||previous.secret!==config.secret||previous.store_id!==config.store_id))
    throw Error('CONNECTION_CHANGED');
  if((await api.storage.local.get('paused')).paused)throw Error('SYNC_PAUSED');
  await api.storage.local.set({pairing:config});
  return config;
}
function pairingKey(config){return JSON.stringify([config.endpoint,config.source_id,config.secret,config.store_id]);}
async function isCurrent(config){
  const pairing=await current().catch(()=>null);
  return !!pairing&&pairingKey(pairing)===pairingKey(config);
}
async function readCookies(config){
  const filters=config.store_id?{storeId:config.store_id}:{};
  if(config.store_id){
    const stores=await api.cookies.getAllCookieStores().catch(()=>[]);
    if(!stores.some(store=>store.id===config.store_id))throw Error('STORE_UNAVAILABLE');
  }
  let cookies;
  try{cookies=await api.cookies.getAll({...filters,partitionKey:{},...(isFirefox?{firstPartyDomain:null}:{})});}
  catch{throw Error('COOKIE_READ_FAILED');}
  const stores=new Set(cookies.map(cookie=>cookie.storeId));
  if(stores.size>1||stores.has(undefined)||config.store_id&&stores.size&&!stores.has(config.store_id))throw Error('STORE_MIXED');
  return cookies;
}
async function perform(config){
  try{
    const issued_at=Date.now(),cookies=await readCookies(config);
    const origin=api.runtime.getURL('').replace(/\/$/,''),encoder=new TextEncoder();
    const request_nonce=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
    const digest=await crypto.subtle.digest('SHA-256',encoder.encode(config.secret)),key=await crypto.subtle.importKey('raw',digest,'AES-GCM',false,['encrypt']);
    const iv=crypto.getRandomValues(new Uint8Array(12));
    const encrypted=new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:encoder.encode(config.source_id+'|'+origin)},key,encoder.encode(JSON.stringify({cookies,request_nonce,issued_at,store_id:config.store_id||''}))));
    const base64=bytes=>btoa(Array.from(bytes,b=>String.fromCharCode(b)).join(''));
    const envelope={iv:base64(iv),ciphertext:base64(encrypted.slice(0,-16)),tag:base64(encrypted.slice(-16))};
    if(!await isCurrent(config))throw Error('PAIRING_CHANGED');
    let response;
    try{response=await fetch(config.endpoint+'/source/'+config.source_id+'/sync',{method:'POST',headers:{'Content-Type':'application/json','X-Extension-Origin':origin},body:JSON.stringify(envelope),signal:AbortSignal.timeout(12000)});}catch{throw Error('RECEIVER_OFFLINE');}
    if(!response.ok){
      const error=(await response.json().catch(()=>({}))).error;
      const known=['SNAPSHOT_COOKIE_LIST_INVALID','SNAPSHOT_ALL_COOKIES_REJECTED','COOKIE_STORE_INVALID','COOKIE_STORE_CHANGED'];
      throw Error(known.includes(error)?error:'AUTH_OR_SNAPSHOT_FAILED');
    }
    const result=await response.json();
    const proofKey=await crypto.subtle.importKey('raw',encoder.encode(config.secret),{name:'HMAC',hash:'SHA-256'},false,['sign']);
    const proof=Array.from(new Uint8Array(await crypto.subtle.sign('HMAC',proofKey,encoder.encode(request_nonce+'|'+issued_at))),b=>b.toString(16).padStart(2,'0')).join('');
    if(result.proof!==proof)throw Error('PROOF_FAILED');
    if(!Number.isInteger(result.revision))throw Error('RECEIVER_UPGRADE_REQUIRED');
    if(!await isCurrent(config))throw Error('PAIRING_CHANGED');
    const report={synced:true,cookie_count:result.cookie_count,received_cookie_count:result.received_cookie_count,
      skipped_cookie_counts:result.skipped_cookie_counts||{},revision:result.revision};
    await api.storage.local.set({lastSync:Date.now(),lastReport:report,lastError:null,lastErrorCode:null});
    return report;
  }catch(error){
    const code=Object.hasOwn(ERRORS,error.message)?error.message:'AUTH_OR_SNAPSHOT_FAILED';
    if(await isCurrent(config))await api.storage.local.set({lastError:ERRORS[code],lastErrorCode:code});
    return {synced:false,error:ERRORS[code],code};
  }
}
async function sync(force=false){
  if(busy)return busy;
  const run=async()=>{
    try{
      let config=await connect(force);
      let result=await perform(config);
      if(config.native&&result.code==='RECEIVER_OFFLINE'&&!force){
        config=await connect(true);
        result=await perform(config);
      }
      return result;
    }catch(error){
      const code=Object.hasOwn(ERRORS,error.message)?error.message:'NATIVE_CONNECTION_FAILED';
      await api.storage.local.set({lastError:ERRORS[code],lastErrorCode:code});
      return {synced:false,error:ERRORS[code],code};
    }
  };
  busy=run().finally(()=>{busy=null;});
  return busy;
}
async function ensureAlarm(){
  const existing=await api.alarms.get(ALARM);
  if(!existing)await api.alarms.create(ALARM,{periodInMinutes:.5});
}
function schedule(){clearTimeout(timer);timer=setTimeout(sync,1000);}
function startup(){ensureAlarm().catch(()=>{});sync(true);}
api.cookies.onChanged.addListener(schedule);
api.alarms.onAlarm.addListener(a=>{if(a.name===ALARM)sync();});
api.runtime.onStartup.addListener(startup);
api.runtime.onInstalled.addListener(details=>{
  migration=(async()=>{
    // Only the legacy manual-pairing releases could have forgotten a source
    // without recording an explicit pause. A reload of an unpaired MV3
    // release must not silently opt the user out of first connection.
    if(details?.reason==='update'&&(!details.previousVersion||/^0\.1\.[01]$/.test(details.previousVersion))){
      const {pairing,instanceId,paused}=await api.storage.local.get(['pairing','instanceId','paused']);
      // The previous extension used a forget button that erased pairing without retaining an opt-out flag.
      if(!pairing&&!instanceId&&typeof paused!=='boolean')await api.storage.local.set({paused:true});
    }
  })();
  migration.then(startup).catch(()=>{});
});
api.runtime.onMessage.addListener((message,sender,reply)=>{
  if(sender.id!==api.runtime.id)return false;
  if(message?.type==='sync'){sync(true).then(reply);return true;}
  if(message?.type==='pause'){api.storage.local.set({paused:true}).then(()=>reply({synced:false,error:ERRORS.SYNC_PAUSED}));return true;}
  if(message?.type==='resume'){api.storage.local.set({paused:false}).then(()=>sync(true)).then(reply);return true;}
  return false;
});
// Chrome may clear MV3 alarms on restart. Check each service-worker activation.
ensureAlarm().catch(()=>{});
