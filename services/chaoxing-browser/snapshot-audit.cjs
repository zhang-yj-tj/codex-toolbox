'use strict';
// Internal only. The service supplies its already validated browser socket
// via stdin, never as a command-line argument. No operations on page sessions.
function manifest(input) {
  const {generation, expected_generation, pairs} = input;
  if (!generation || typeof generation!=='string' || generation!==expected_generation ||
      !Array.isArray(pairs) || !pairs.length || pairs.length>256) throw Error('scope');
  const ids=new Map();
  for(const pair of pairs) {
    if (!pair || typeof pair.page_id!=='string' || !/^[A-F0-9]{32}$/.test(pair.page_id) ||
        typeof pair.snapshot_id!=='string' || !/^[a-f0-9]{64}$/.test(pair.snapshot_id) ||
        ids.has(pair.page_id)) throw Error('binding');
    ids.set(pair.page_id,pair.snapshot_id);
  }
  return ids;
}
function inspectTarget(t,id,digest) {
  if (!t || t.targetId!==id || t.type!=='page' || t.subtype || t.openerId ||
      t.title!=='只读作答材料' || typeof t.url!=='string') return 'refused';
  const match=/^https:\/\/(mooc1(?:-[0-9]+)?|mooc2-ans)\.(chaoxing\.com|xuexitong\.com)\/#review-snapshot-([a-f0-9]{64})$/.exec(t.url);
  if (!match || match[3]!==digest || match[0]!==t.url) return 'refused';
  return t.attached===false ? 'metadata_only' : 'attached_or_unknown';
}
async function audit(input,getInfo) {
  const ids=manifest(input);
  const counts={requested:ids.size,metadata_only:0,attached_or_unknown:0,refused:0,unavailable:0};
  for (const [id,digest] of ids) {
    const info=await getInfo(id);
    if (!info) counts.unavailable++;
    else counts[inspectTarget(info,id,digest)]++;
  }
  return counts;
}
async function main() {
  const input=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
  manifest(input);
  const m=/^ws:\/\/127\.0\.0\.1:(\d{1,5})\/devtools\/browser\/[a-f0-9-]{36}$/.exec(input.owned_socket);
  if (!m || Number(m[1])<1 || Number(m[1])>65535 || m[0]!==input.owned_socket) throw Error('endpoint');
  const socket=new WebSocket(input.owned_socket);
  const deadline=setTimeout(()=>process.exit(2),18000);
  try {
    await new Promise((resolve,reject)=>{
      socket.onopen=resolve;
      socket.onerror=socket.onclose=()=>reject(Error('unavailable'));
    });
    let sequence=0;
    const result=await audit(input,targetId=>new Promise((resolve,reject)=>{
      const id=++sequence;
      socket.onmessage=({data})=>{
        try {
          const reply=JSON.parse(data);
          if (reply.id===id) resolve(reply.result?.targetInfo || null);
        } catch { reject(Error('invalid')); }
      };
      socket.onclose=socket.onerror=()=>reject(Error('unavailable'));
      socket.send(JSON.stringify({id,method:'Target.getTargetInfo',params:{targetId}}));
    }));
    process.stdout.write(JSON.stringify(result));
  } finally {clearTimeout(deadline);socket.close();}
}
module.exports={audit,manifest,inspectTarget};
if(require.main===module)main().catch(()=>{process.stdout.write('{"error":"SNAPSHOT_AUDIT_UNAVAILABLE"}');process.exitCode=1;});
