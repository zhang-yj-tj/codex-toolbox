'use strict';
const api=globalThis.browser||globalThis.chrome;
let busy=null,timer;
const ALARM='local-login-sync';
const ERRORS={
  PAIRING_INVALID:'配对资料无效，请使用本机设置窗口提供的资料。',
  PAIRING_CHANGED:'配对已变更，等待新来源同步。',
  STORE_UNAVAILABLE:'所选Cookie容器不可用，请检查当前浏览器配置及容器。',
  STORE_MIXED:'浏览器返回多个Cookie容器，未同步。请选择一个独立来源。',
  COOKIE_READ_FAILED:'浏览器Cookie读取失败，请检查本扩展的Cookie与网站访问权限。',
  RECEIVER_OFFLINE:'无法连接本机接收服务，请打开本机设置检查服务及端口。',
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
  const {pairing}=await api.storage.local.get('pairing');
  if(!pairing)return null;
  try{return valid(pairing);}catch{throw Error('PAIRING_INVALID');}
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
  try{cookies=await api.cookies.getAll({...filters,partitionKey:{},firstPartyDomain:null});}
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
    await api.storage.local.set({lastSync:Date.now(),lastReport:report,lastError:null});
    return report;
  }catch(error){
    const code=Object.hasOwn(ERRORS,error.message)?error.message:'AUTH_OR_SNAPSHOT_FAILED';
    if(await isCurrent(config))await api.storage.local.set({lastError:ERRORS[code]});
    return {synced:false,error:ERRORS[code],code};
  }
}
async function sync(){
  let config;
  try{config=await current();}catch{return {synced:false,error:ERRORS.PAIRING_INVALID};}
  if(!config)return {configured:false};
  const key=pairingKey(config);
  if(busy){
    const active=busy,result=await active.promise;
    if(active.key===key&&await isCurrent(config))return result;
    return sync();
  }
  const entry={key,promise:null};
  busy=entry;
  entry.promise=perform(config).finally(()=>{if(busy===entry)busy=null;});
  return entry.promise;
}
async function ensureAlarm(){
  const existing=await api.alarms.get(ALARM);
  if(!existing)await api.alarms.create(ALARM,{periodInMinutes:.5});
}
function schedule(){clearTimeout(timer);timer=setTimeout(sync,1000);}
function startup(){ensureAlarm().catch(()=>{});sync();}
api.cookies.onChanged.addListener(schedule);
api.alarms.onAlarm.addListener(a=>{if(a.name===ALARM)sync();});
api.runtime.onStartup.addListener(startup);
api.runtime.onInstalled.addListener(startup);
api.action.onClicked.addListener(()=>api.runtime.openOptionsPage());
api.runtime.onMessage.addListener((message,sender,reply)=>{
  if(sender.id!==api.runtime.id)return false;
  if(message?.type==='sync'){sync().then(reply);return true;}
  return false;
});
// Chrome may clear MV3 alarms on restart. Check each service-worker activation.
ensureAlarm().catch(()=>{});
