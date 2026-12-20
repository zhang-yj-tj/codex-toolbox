'use strict';
const api=globalThis.browser||globalThis.chrome;
const status=document.getElementById('status');
const field=document.getElementById('pairing');
let pending=false;
function describe(result){
  if(!result.synced)return result.error||'尚未配对，请先保存本机设置窗口给出的资料。';
  const skipped=Object.values(result.skipped_cookie_counts||{}).reduce((sum,value)=>sum+value,0);
  return '同步完成 · 接收 '+(result.received_cookie_count??result.cookie_count)+' 条，保存 '+result.cookie_count+' 条，跳过 '+skipped+' 条。'+(skipped?'\n部分Cookie属性不兼容，详细数量可在隔离浏览器来源状态查看。':'');
}
async function savedStatus(){
  const {pairing,lastSync,lastReport,lastError}=await api.storage.local.get(['pairing','lastSync','lastReport','lastError']);
  if(!pairing)return '尚未配对。请先在目标配置中保存本机配对资料。';
  const previous=lastSync&&lastReport?'\n上次成功：'+new Date(lastSync).toLocaleString()+'\n'+describe(lastReport):'';
  if(lastError)return lastError+previous;
  return previous?'资料已保存。'+previous:'资料已保存，等待首次认证快照。';
}
async function run(fn){
  if(pending)return;pending=true;document.querySelectorAll('button').forEach(b=>b.disabled=true);status.textContent='正在处理…';
  try{status.textContent=await fn();}catch{status.textContent='操作未完成。仅使用本机窗口提供的正确配对资料，不发送Cookie或配对密钥到聊天。';}
  finally{pending=false;document.querySelectorAll('button').forEach(b=>b.disabled=false);}
}
document.getElementById('save').onclick=()=>run(async()=>{
  const config=JSON.parse(field.value),url=new URL(config.endpoint);
  if(url.protocol!=='http:'||url.hostname!=='127.0.0.1'||!url.port||url.pathname!=='/'||url.username||url.password||url.search||url.hash||!/^[a-f0-9]{32}$/.test(config.source_id)||typeof config.secret!=='string'||config.secret.length<32||('store_id' in config&&typeof config.store_id!=='string')||(config.store_id||'').length>128)throw Error('Invalid local pairing');
  config.endpoint=url.origin;config.store_id=config.store_id||'';
  const {pairing:old}=await api.storage.local.get('pairing');
  if(!old||old.source_id!==config.source_id||old.endpoint!==config.endpoint||old.secret!==config.secret||(old.store_id||'')!==config.store_id)await api.storage.local.remove(['lastSync','lastReport','lastError','lastCount']);
  await api.storage.local.set({pairing:config});field.value='';
  const result=await api.runtime.sendMessage({type:'sync'});return result.synced?'当前配置已连接。'+describe(result):'资料已保存。'+describe(result);
});
document.getElementById('sync').onclick=()=>run(async()=>{const r=await api.runtime.sendMessage({type:'sync'});return describe(r);});
document.getElementById('stores').onclick=()=>run(async()=>JSON.stringify((await api.cookies.getAllCookieStores()).map(s=>({store_id:s.id})),null,2)+'\n如需特定容器，在配对JSON的store_id填写该ID，再保存。');
document.getElementById('forget').onclick=()=>run(async()=>{await api.storage.local.remove(['pairing','lastSync','lastReport','lastError','lastCount']);field.value='';return '此扩展已停止同步。旧隔离会话和本地已保存的快照仍保留；可在插件设置窗口停用该来源。';});

savedStatus().then(value=>{if(!pending)status.textContent=value;}).catch(()=>{if(!pending)status.textContent='读取本地配对状态失败，请重新打开设置页。';});
