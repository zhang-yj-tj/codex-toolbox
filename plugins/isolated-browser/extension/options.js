'use strict';
const isFirefox=(globalThis.browser||globalThis.chrome).runtime.getURL('').startsWith('moz-extension://');
const api=isFirefox?(globalThis.browser||globalThis.chrome):(globalThis.chrome||globalThis.browser);
const status=document.getElementById('status'),sync=document.getElementById('sync'),pause=document.getElementById('pause');
let pending=false,revision=0,syncAction='sync';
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
  const previous=lastSync&&lastReport?'\n上次成功：'+new Date(lastSync).toLocaleString()+'\n'+describe(lastReport):'';
  let text;
  if(paused)text='同步已停用。点击“恢复并同步”可重新连接。'+previous;
  else if(lastError)text=lastError+diagnostic(lastErrorCode,nativeAttempts)+previous;
  else if(!pairing)text='尚未连接。请先在隔离浏览器中准备当前浏览器，再点击“立即同步”。';
  else text=previous?'已配对。'+previous:'已配对，等待首次同步。';
  return {text,paused:!!paused};
}
async function refresh(notice=''){
  const current=++revision;
  try{
    const {text,paused}=await savedStatus();
    if(pending||current!==revision)return;
    status.textContent=notice||text;
    syncAction=paused?'resume':'sync';
    sync.textContent=paused?'恢复并同步':'立即同步';
    sync.disabled=false;
    pause.disabled=paused;
  }catch{
    if(pending||current!==revision)return;
    status.textContent='读取扩展状态失败，请重新打开此页面。';
    sync.disabled=pause.disabled=true;
  }
}
async function run(type){
  if(pending)return;
  pending=true;++revision;sync.disabled=true;pause.disabled=true;
  status.textContent=type==='pause'?'正在停用同步…':'正在连接本机并同步…';
  let timer,notice='';
  try{
    const result=await Promise.race([api.runtime.sendMessage({type}),new Promise((_,reject)=>{
      timer=setTimeout(()=>reject(Error('timeout')),45000);
    })]);
    if(typeof result?.synced!=='boolean')throw Error('missing reply');
    if(result.synced)notice=describe(result);
  }catch{
    notice='没有收到扩展后台的处理结果。请重新打开弹窗查看状态。';
  }finally{
    clearTimeout(timer);pending=false;await refresh(notice);
  }
}
// Never resume from an old click if another window has since paused sync.
sync.onclick=()=>run(syncAction);
pause.onclick=()=>run('pause');
api.storage.onChanged.addListener((changes,area)=>{if(area==='local'&&!pending)refresh();});
refresh();
