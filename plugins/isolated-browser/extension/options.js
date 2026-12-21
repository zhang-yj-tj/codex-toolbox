'use strict';
const isFirefox=(globalThis.browser||globalThis.chrome).runtime.getURL('').startsWith('moz-extension://');
const api=isFirefox?(globalThis.browser||globalThis.chrome):(globalThis.chrome||globalThis.browser);
const status=document.getElementById('status'),sync=document.getElementById('sync'),pause=document.getElementById('pause');
let pending=false;
function diagnostic(code,attempts){
  const safe=value=>typeof value==='string'&&/^[A-Z_]{1,64}$/.test(value);
  if(!safe(code))return '';
  const candidates=Array.isArray(attempts)?attempts.filter(attempt=>
    attempt&&['edge','chrome','firefox','360se','360chromex'].includes(attempt.browser)&&safe(attempt.code)).slice(0,4):[];
  return '\n错误代码：'+code+(code.startsWith('NATIVE_')&&candidates.length?
    '\n本机连接尝试：'+candidates.map(attempt=>attempt.browser+' · '+attempt.code).join('；'):'');
}
function describe(result){
  if(!result.synced)return result.error||'正在等待本机隔离浏览器自动连接。';
  const skipped=Object.values(result.skipped_cookie_counts||{}).reduce((sum,value)=>sum+value,0);
  return '同步完成 · 接收 '+(result.received_cookie_count??result.cookie_count)+' 条，保存 '+result.cookie_count+' 条，跳过 '+skipped+' 条。'+(skipped?'\n部分 Cookie 属性不兼容，详细数量可在隔离浏览器来源状态查看。':'');
}
async function savedStatus(){
  const {pairing,paused,lastSync,lastReport,lastError,lastErrorCode,nativeAttempts}=await api.storage.local.get(['pairing','paused','lastSync','lastReport','lastError','lastErrorCode','nativeAttempts']);
  sync.textContent=paused?'恢复并同步':'立即同步';
  pause.disabled=!!paused||pending;
  const previous=lastSync&&lastReport?'\n上次成功：'+new Date(lastSync).toLocaleString()+'\n'+describe(lastReport):'';
  if(paused)return '当前配置的同步已停用。'+previous;
  if(lastError)return lastError+diagnostic(lastErrorCode,nativeAttempts)+previous;
  if(!pairing)return '尚未连接，请在隔离浏览器的 Codex 对话中准备当前浏览器，扩展会自动重试。';
  return previous?'已自动连接。'+previous:'已连接，等待首次认证快照。';
}
async function refresh(){
  try{const value=await savedStatus();if(!pending)status.textContent=value;}catch{if(!pending)status.textContent='读取扩展状态失败，请重新打开此页面。';}
}
async function run(type){
  if(pending)return;
  pending=true;sync.disabled=true;pause.disabled=true;status.textContent='正在处理…';
  try{const result=await api.runtime.sendMessage({type});status.textContent=describe(result);}
  catch{status.textContent='本地操作未完成，请在隔离浏览器的 Codex 对话中检查接入状态。';}
  finally{pending=false;sync.disabled=false;await refresh();}
}
sync.onclick=async()=>{
  const {paused}=await api.storage.local.get('paused');
  run(paused?'resume':'sync');
};
pause.onclick=()=>run('pause');
api.storage.onChanged.addListener((changes,area)=>{if(area==='local'&&!pending)refresh();});
refresh();
