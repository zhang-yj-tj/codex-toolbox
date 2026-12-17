'use strict';
const api=globalThis.browser||globalThis.chrome;
let busy=null,timer;
function valid(config){
  const url=new URL(config.endpoint);
  if(url.protocol!=='http:'||url.hostname!=='127.0.0.1'||!url.port||url.pathname!=='/'||url.search||url.hash||url.username||url.password||!/^[a-f0-9]{32}$/.test(config.source_id)||typeof config.secret!=='string'||config.secret.length<32)throw Error('只能使用本机设置窗口提供的配对资料');
  return config;
}
async function sync(){
  if(busy)return busy;
  busy=(async()=>{
    const {pairing}=await api.storage.local.get('pairing');if(!pairing)return {configured:false};
    const config=valid(pairing),filters=config.store_id?{storeId:config.store_id}:{};
    const cookies=await api.cookies.getAll(filters);
    const origin=api.runtime.getURL('').replace(/\/$/,''),encoder=new TextEncoder();
    const request_nonce=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join(''),issued_at=Date.now();
    const digest=await crypto.subtle.digest('SHA-256',encoder.encode(config.secret)),key=await crypto.subtle.importKey('raw',digest,'AES-GCM',false,['encrypt']);
    const iv=crypto.getRandomValues(new Uint8Array(12));
    const encrypted=new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:encoder.encode(config.source_id+'|'+origin)},key,encoder.encode(JSON.stringify({cookies,request_nonce,issued_at}))));
    const base64=bytes=>btoa(Array.from(bytes,b=>String.fromCharCode(b)).join(''));
    const envelope={iv:base64(iv),ciphertext:base64(encrypted.slice(0,-16)),tag:base64(encrypted.slice(-16))};
    const response=await fetch(config.endpoint+'/source/'+config.source_id+'/sync',{method:'POST',headers:{'Content-Type':'application/json','X-Extension-Origin':origin},body:JSON.stringify(envelope),signal:AbortSignal.timeout(12000)});
    if(!response.ok)throw Error('本地同步未完成：请核对来源启用状态、配对及Windows账号');
    const result=await response.json();
    const proofKey=await crypto.subtle.importKey('raw',encoder.encode(config.secret),{name:'HMAC',hash:'SHA-256'},false,['sign']);
    const proof=Array.from(new Uint8Array(await crypto.subtle.sign('HMAC',proofKey,encoder.encode(request_nonce+'|'+issued_at))),b=>b.toString(16).padStart(2,'0')).join('');
    if(result.proof!==proof)throw Error('接收端配对身份未通过');
    await api.storage.local.set({lastSync:Date.now(),lastCount:result.cookie_count,lastError:null});
    return {synced:true,cookie_count:result.cookie_count};
  })().catch(async()=>{await api.storage.local.set({lastError:'同步离线或配对未通过；原资料保留，不反复索要凭据'});return {synced:false,error:'本地同步未完成，检查设置窗口和来源启用状态'};}).finally(()=>{busy=null;});
  return busy;
}
function schedule(){clearTimeout(timer);timer=setTimeout(sync,1000);}
api.cookies.onChanged.addListener(schedule);
api.alarms.onAlarm.addListener(a=>{if(a.name==='local-login-sync')sync();});
api.runtime.onStartup.addListener(sync);
api.runtime.onInstalled.addListener(()=>{api.alarms.create('local-login-sync',{periodInMinutes:.5});sync();});
api.action.onClicked.addListener(()=>api.runtime.openOptionsPage());
api.runtime.onMessage.addListener((message,sender,reply)=>{
  if(sender.id!==api.runtime.id)return false;
  if(message?.type==='sync'){sync().then(reply);return true;}
  return false;
});
