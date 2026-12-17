'use strict';
// Add-ons only affect a session-owned profile. No personal browser policy changes.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
function treeHash(root){
  const files=[];function visit(dir){for(const entry of fs.readdirSync(dir,{withFileTypes:true})){const file=path.join(dir,entry.name);if(fs.lstatSync(file).isSymbolicLink())throw Error('ADDON_SNAPSHOT_CHANGED');if(entry.isDirectory())visit(file);else if(entry.isFile())files.push(file);else throw Error('ADDON_SNAPSHOT_CHANGED');}}visit(root);
  const relative=p=>path.relative(root,p).split(path.sep).join('/');files.sort((a,b)=>Buffer.compare(Buffer.from(relative(a)),Buffer.from(relative(b))));const h=crypto.createHash('sha256');
  for(const file of files){h.update(relative(file)+'\0');h.update(crypto.createHash('sha256').update(fs.readFileSync(file)).digest());}return h.digest('hex');
}
function glob(pattern){
  if(typeof pattern!=='string'||pattern.length>1000||pattern.startsWith('/'))throw Error('USERSCRIPT_PATTERN_UNSUPPORTED');
  if(pattern==='<all_urls>')return /^https?:\/\//;
  let source=pattern.replace(/[.+?^${}()|[\]\\]/g,'\\$&').replace(/\*/g,'.*');
  if(pattern.startsWith('*://'))source='https?://'+source.slice(5);
  // Chrome match patterns *.example.com also match the bare domain.
  source=source.replace('://.*\\.', '://(?:[^/]+\\.)?');
  return new RegExp('^'+source+'$');
}
function compile(script){
  const includes=script.matches.concat(script.includes||[]).map(p=>glob(p).source);
  const excludes=(script.excludes||[]).map(p=>glob(p).source);
  const key='__isolated_script_'+script.artifact_id;
  const info={script:{name:script.name,version:script.version},scriptHandler:'IsolatedBrowser DOM runner',version:'0.1.1'};
  return `(function(){const href=location.href;if(!/^https?:/.test(href)||${script.noframes?'window.top!==window.self||':''}!${JSON.stringify(includes)}.some(p=>new RegExp(p).test(href))||${JSON.stringify(excludes)}.some(p=>new RegExp(p).test(href)))return;
const key=${JSON.stringify(key)};if(window[key])return;const state={enabled:true};window[key]=state;
const execute=()=>{if(!state.enabled)return;try{const GM_info=${JSON.stringify(info)},GM_log=(...v)=>console.log(...v),GM_addStyle=css=>{const e=document.createElement('style');e.textContent=css;(document.head||document.documentElement).append(e);return e},GM={info:GM_info,log:GM_log,addStyle:GM_addStyle};(function(GM,GM_info,GM_log,GM_addStyle){\n${script.code}\n}).call(window,GM,GM_info,GM_log,GM_addStyle)}catch(e){console.error('Isolated userscript failed:',${JSON.stringify(script.name)},String(e.message))}};
${script.run_at==='document-start'?'execute();':script.run_at==='document-end'?"if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',execute,{once:true});else execute();":"if(document.readyState==='complete')setTimeout(execute,0);else window.addEventListener('load',()=>setTimeout(execute,0),{once:true});"}
})();`;
}
async function register(s,pid,cdp,script,existing=false){
  const source=compile(script);
  const result=await cdp.send('Page.addScriptToEvaluateOnNewDocument',{source});
  script.registrations.set(pid,result.identifier);
  if(existing)await cdp.send('Runtime.evaluate',{expression:source,returnByValue:true});
}
async function attach(s,pid,cdp){for(const script of s.userscripts?.values()||[])await register(s,pid,cdp,script);}
function extensionPage(s,p){
  const extension=s.extensions?.get(p.extension_id);if(!extension)throw Error('EXTENSION_NOT_OWNED');
  const m=extension.meta;
  const relative=p.view==='popup'?m.action?.default_popup:m.options_ui?.page||m.options_page;
  if(!relative)throw Error('EXTENSION_HAS_NO_REQUESTED_PAGE');
  const u=new URL(relative,'chrome-extension://'+p.extension_id+'/');
  if(u.protocol!=='chrome-extension:'||u.hostname!==p.extension_id)throw Error('EXTENSION_PAGE_INVALID');
  return u.href;
}
async function loadExtension(s,p){
  if(!s.extensionCapable)throw Error('EXTENSION_SESSION_REQUIRED: create a new owned session with enable_extensions=true; do not close or modify existing sessions');
  if(!s.extensions)s.extensions=new Map();
  const previous=[...s.extensions.values()].find(e=>e.meta.artifact_id===p.addon.meta.artifact_id);
  if(previous)return {extension_id:previous.id,loaded:true,reused:true};
  const dir=path.join(s.dir,'extension-'+crypto.randomBytes(12).toString('hex'));
  fs.cpSync(p.addon.path,dir,{recursive:true,force:false,errorOnExist:true});
  if(treeHash(dir)!==p.addon.meta.tree_sha256)throw Error('ADDON_SNAPSHOT_CHANGED');
  let result;
  try{result=await s.rootCdp.send('Extensions.loadUnpacked',{path:dir});}
  catch{throw Error('EXTENSION_LOAD_UNAVAILABLE: browser version or policy refused the official developer API; no policy or personal profile was changed');}
  s.extensions.set(result.id,{id:result.id,meta:p.addon.meta,path:dir});
  return {extension_id:result.id,loaded:true,name:p.addon.meta.name,version:p.addon.meta.version,notice:'Loaded into this session profile only. Extension permissions still apply; no other browser profile was modified.'};
}
async function list(s){
  let actual=null;
  if(s.extensionCapable){try{actual=(await s.rootCdp.send('Extensions.getExtensions')).extensions;}catch{}}
  return {extension_capable:!!s.extensionCapable,extensions:[...(s.extensions?.values()||[])].map(e=>({extension_id:e.id,name:e.meta.name,version:e.meta.version,artifact_id:e.meta.artifact_id,enabled:actual?actual.find(a=>a.id===e.id)?.enabled??false:null})),userscripts:[...(s.userscripts?.values()||[])].map(v=>({artifact_id:v.artifact_id,name:v.name,run_at:v.run_at,matches:v.matches,includes:v.includes})),notice:'Per-session registrations only. Removal stops future script execution; existing DOM changes are not undone.'};
}
async function loadScript(s,p){
  const meta=p.addon.meta;
  if(treeHash(p.addon.path)!==meta.tree_sha256)throw Error('ADDON_SNAPSHOT_CHANGED');
  if(!s.userscripts)s.userscripts=new Map();
  const matches=p.matches||meta.matches;
  const raw=!meta.metadata_present&&p.matches?.length;
  if(!meta.builtin_supported&&!raw)throw Error('USERSCRIPT_MANAGER_REQUIRED: inspect unsupported grants/dependencies and use a real selected userscript-manager extension; no code was executed');
  if(s.userscripts.has(meta.artifact_id))return {loaded:true,reused:true,artifact_id:meta.artifact_id};
  const script={...meta,matches,includes:p.matches?[]:meta.includes,code:fs.readFileSync(path.join(p.addon.path,'script.user.js'),'utf8'),registrations:new Map()};
  try{new (require('vm').Script)('(function(){\n'+script.code+'\n})');}catch{throw Error('USERSCRIPT_SYNTAX_INVALID');}
  compile(script); // Validate all patterns before any execution or registration.
  s.userscripts.set(meta.artifact_id,script);
  try{for(const [pid,cdp]of s.cdp)await register(s,pid,cdp,script,p.run_existing!==false);}
  catch(e){for(const [pid,identifier]of script.registrations)try{await s.cdp.get(pid)?.send('Page.removeScriptToEvaluateOnNewDocument',{identifier});}catch{}s.userscripts.delete(meta.artifact_id);throw e;}
  return {loaded:true,artifact_id:meta.artifact_id,name:meta.name,matches,notice:'DOM script active in this session, including matching future documents. Supported GM helpers only; no host filesystem or credential bridge is exposed.'};
}
async function removeScript(s,p){
  const script=s.userscripts?.get(p.artifact_id);if(!script)return {removed:true,reused:true};
  for(const [pid,identifier]of script.registrations){
    const cdp=s.cdp.get(pid);if(!cdp)continue;
    try{await cdp.send('Page.removeScriptToEvaluateOnNewDocument',{identifier});await cdp.send('Runtime.evaluate',{expression:`if(window[${JSON.stringify('__isolated_script_'+p.artifact_id)}])window[${JSON.stringify('__isolated_script_'+p.artifact_id)}].enabled=false`});}catch(e){if(!s.pages.get(pid)?.isClosed())throw e;}
  }
  s.userscripts.delete(p.artifact_id);return {removed:true,notice:'Future registration removed. Reload matching pages if existing DOM changes must be discarded; no automatic reload or undo was performed.'};
}
module.exports={attach,loadExtension,extensionPage,list,loadScript,removeScript,glob};
