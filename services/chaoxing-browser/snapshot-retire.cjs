'use strict';
const fs=require('node:fs');
const path=require('node:path');
const crypto=require('node:crypto');
const readers=require('./readers.cjs');
const {manifest,inspectTarget}=require('./snapshot-audit.cjs');

// Fixed expression in an isolated world. Return only a boolean. The inert
// template stores scoped material references, never form state or scripts.
function isStaticSnapshot(url,digest,identity) {
  const name='只读作答材料';
  const exact=(node,tag,attributes=0)=>node?.localName===tag && node.attributes.length===attributes &&
    !node.shadowRoot && !node.isContentEditable && !node.assignedSlot;
  const text=(node,value)=>node.childNodes.length===1 && node.firstChild.nodeType===3 &&
    node.firstChild.nodeValue===value;
  const root=document.documentElement,head=document.head,body=document.body;
  if (window!==window.top || window.opener || window.name || window.frames.length ||
      document.URL!==url || location.href!==url || document.title!==name ||
      document.readyState!=='complete' || document.designMode!=='off' || document.contentType!=='text/html' ||
      document.childNodes.length!==2 || document.firstChild!==document.doctype ||
      document.doctype?.name!=='html' || document.doctype.publicId || document.doctype.systemId ||
      !exact(root,'html') || root.childNodes.length!==2 || !exact(head,'head') || !exact(body,'body') ||
      head.childNodes.length!==1 || !exact(head.firstChild,'title') || !text(head.firstChild,name) ||
      body.childNodes.length!==2 || !exact(body.firstChild,'p') || !text(body.firstChild,name))return false;
  const t=body.lastChild;
  if (!exact(t,'template',1) || t.id!=='review-materials' || t.childNodes.length ||
      t.content.childNodes.length!==1 || t.content.firstChild.nodeType!==3)return false;
  const raw=t.content.firstChild.nodeValue;
  if (!raw || raw.length>2097152)return false;
  const doc=JSON.parse(raw);
  return doc?.identity===identity && doc.snapshot===digest && Array.isArray(doc.list) &&
    doc.list.length>=1 && doc.list.length<=100 && doc.list.every(item=>item &&
      ['file','image','attachment'].includes(item.kind) && typeof item==='object' && !Array.isArray(item)) &&
    JSON.stringify({identity,snapshot:digest,list:doc.list}).replaceAll('<','\\u003c')===raw;
}
function reserve(directory,generation,id,digest) {
  const key=crypto.createHash('sha256').update(JSON.stringify([generation,id,digest])).digest('hex');
  const receipt=path.join(directory,key+'.attempt');
  let handle;
  try {
    handle=fs.openSync(receipt,'wx',0o600);
    fs.writeFileSync(handle,'attempted\n');
    fs.fsyncSync(handle);
    return true;
  } catch(error) {
    if(error.code==='EEXIST')return false;
    throw error;
  } finally {if(handle!==undefined)fs.closeSync(handle);}
}
async function retire(input,send,claim) {
  const ids=manifest(input);
  const counts={requested:ids.size,closed:0,refused:0,unavailable:0,already_attempted:0,unknown:0};
  const info=async targetId=>(await send('Target.getTargetInfo',{targetId})).targetInfo;
  const valid=(target,id,digest)=>inspectTarget(target,id,digest)==='metadata_only';
  const privateContexts=(await send('Target.getBrowserContexts',{})).browserContextIds;
  if (!Array.isArray(privateContexts))throw Error('scope');
  const current=async url=>{
    const root=readers.platformFamily(new URL(url).hostname);
    const identity=readers.accountIdentity((await send('Storage.getCookies',{})).cookies,root);
    if (identity.conflict || !identity.session)throw Error('identity');
    return identity.session;
  };
  async function matches(t,id,digest) {
    const attached=await send('Target.attachToTarget',{targetId:id,flatten:true});
    const session=attached.sessionId;
    if (!session)throw Error('attach');
    try {
      const inspect=async()=> (await send('Page.getFrameTree',{},session)).frameTree;
      const tree=await inspect();
      const frame=tree.frame;
      if (!frame.id || !frame.loaderId || tree.childFrames?.length ||
          frame.url+(frame.urlFragment||'')!==t.url || frame.unreachableUrl)return false;
      const identity=await current(t.url);
      const {executionContextId}=await send('Page.createIsolatedWorld',{frameId:frame.id},session);
      if (!Number.isInteger(executionContextId))return false;
      const check=await send('Runtime.evaluate',{contextId:executionContextId,returnByValue:true,
        expression:'('+isStaticSnapshot.toString()+')('+[t.url,digest,identity].map(v=>JSON.stringify(v)).join(',')+')',
        silent:true,timeout:1500},session);
      if (check.exceptionDetails || check.result?.type!=='boolean' || check.result.value!==true)return false;
      const after=await inspect();
      return !after.childFrames?.length && after.frame.id===frame.id && after.frame.loaderId===frame.loaderId &&
        after.frame.url+(after.frame.urlFragment||'')===t.url && !after.frame.unreachableUrl &&
        await current(t.url)===identity;
    } finally {await send('Target.detachFromTarget',{sessionId:session});}
  }
  for (const [id,digest] of ids) {
    let attempted=false;
    try {
      const before=await info(id);
      if (!before) {counts.unavailable++;continue;}
      if (!valid(before,id,digest) || !before.browserContextId || privateContexts.includes(before.browserContextId) ||
          !await matches(before,id,digest)) {counts.refused++;continue;}
      const final=await info(id);
      if(!valid(final,id,digest) || final.browserContextId!==before.browserContextId || final.url!==before.url) {
        counts.refused++;continue;
      }
      if (!claim(id,digest)) {counts.already_attempted++;continue;}
      attempted=true;
      const reply=await send('Target.closeTarget',{targetId:id});
      if(reply?.success!==true){counts.unknown++;continue;}
      // Closing a target is asynchronous. Only observation can be retried.
      let gone=false;
      for (const delay of [0,40,120]) {
        if (delay)await new Promise(resolve=>setTimeout(resolve,delay));
        if ((await send('Target.getTargetInfo',{targetId:id}))?.absent===true) {gone=true;break;}
      }
      if(gone)counts.closed++;
      else counts.unknown++;
    } catch {if(attempted)counts.unknown++;else counts.unavailable++;}
  }
  return counts;
}
async function main() {
  const input=JSON.parse(fs.readFileSync(0,'utf8'));
  manifest(input);
  if (!/^ws:\/\/127\.0\.0\.1:([1-9]\d{0,4})\/devtools\/browser\/[a-f0-9-]{36}$/.test(input.owned_socket) ||
      !path.isAbsolute(input.receipt_dir) || !/^[a-f0-9]{32}$/.test(input.generation)) throw Error('scope');
  const socket=new WebSocket(input.owned_socket);
  const deadline=setTimeout(()=>process.exit(2),55000);
  try {
    await new Promise((resolve,reject)=>{
      socket.onopen=resolve;
      socket.onerror=socket.onclose=()=>reject(Error('unavailable'));
    });
    let sequence=0;
    const send=(method,params,sessionId)=>new Promise((resolve,reject)=>{
      const id=++sequence;
      socket.onmessage=({data})=>{
        try {
          const r=JSON.parse(data);
          if (r.id!==id || r.sessionId!==sessionId)return;
          if (r.error) {
            if(method==='Target.getTargetInfo' && r.error.code===-32602 && /^No target with given id found\.?$/.test(r.error.message))
              return resolve({absent:true});
            return reject(Error('cdp'));
          }
          resolve(r.result);
        }catch{reject(Error('transport'));}
      };
      socket.onerror=socket.onclose=()=>reject(Error('transport'));
      socket.send(JSON.stringify({id,method,params,sessionId}));
    });
    const counts=await retire(input,send,(id,digest)=>reserve(input.receipt_dir,input.generation,id,digest));
    process.stdout.write(JSON.stringify(counts));
  } finally {clearTimeout(deadline);socket.close();}
}
module.exports={retire,reserve,isStaticSnapshot};
if(require.main===module)main().catch(()=>{process.stdout.write('{"error":"SNAPSHOT_RETIRE_UNKNOWN"}');process.exitCode=1;});
