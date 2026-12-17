'use strict';
const api=globalThis.browser||globalThis.chrome;
const status=document.getElementById('status');
const field=document.getElementById('pairing');
let pending=false;
async function run(fn){
  if(pending)return;pending=true;document.querySelectorAll('button').forEach(b=>b.disabled=true);status.textContent='正在处理…';
  try{status.textContent=await fn();}catch{status.textContent='操作未完成。仅使用本机窗口提供的正确配对资料，不发送Cookie或配对密钥到聊天。';}
  finally{pending=false;document.querySelectorAll('button').forEach(b=>b.disabled=false);}
}
document.getElementById('save').onclick=()=>run(async()=>{
  const config=JSON.parse(field.value),url=new URL(config.endpoint);
  if(url.protocol!=='http:'||url.hostname!=='127.0.0.1'||!url.port||url.pathname!=='/'||url.username||url.password||url.search||url.hash||!/^[a-f0-9]{32}$/.test(config.source_id)||typeof config.secret!=='string'||config.secret.length<32)throw Error('Invalid local pairing');
  config.endpoint=url.origin;await api.storage.local.set({pairing:config});field.value='';
  const result=await api.runtime.sendMessage({type:'sync'});return result.synced?'当前配置已连接并同步。后续自动复用，无需手动授权或逐次确认。':'资料已保存；同步服务暂不可用，请打开本机设置窗口检查。';
});
document.getElementById('sync').onclick=()=>run(async()=>{const r=await api.runtime.sendMessage({type:'sync'});return r.synced?'同步成功，Cookie数量：'+r.cookie_count:r.error||'请先配对';});
document.getElementById('stores').onclick=()=>run(async()=>JSON.stringify((await api.cookies.getAllCookieStores()).map(s=>({store_id:s.id})),null,2)+'\n如需特定容器，在配对JSON的store_id填写该ID，再保存。');
document.getElementById('forget').onclick=()=>run(async()=>{await api.storage.local.remove('pairing');field.value='';return '此扩展已停止同步。旧隔离会话和本地已保存的快照仍保留；可在插件设置窗口停用该来源。';});
