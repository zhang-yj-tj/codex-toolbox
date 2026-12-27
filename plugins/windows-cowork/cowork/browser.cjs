'use strict';
// A fresh Playwright process, a private pipe and a single owned document.
// No external debugging endpoint, personal profile, selector or script input.
const {chromium}=require(process.argv[2]);
const {randomUUID}=require('node:crypto');
const input=require('node:readline').createInterface({input:process.stdin,terminal:false});
const controls='button,a[href],input[type=button],input[type=submit],[role=button],[role=link]';
let browser,context,page,documentId,revision=0,closing=false,dispatched=false;
const elements=new Map();
function requireState(condition,code){if(!condition)throw Error(code);}
async function close(){
  if(closing)return;
  closing=true;
  if(browser)await browser.close().catch(()=>{});
  input.close();
  process.stdin.pause();
}
async function launch(){
  requireState(!browser,'BROWSER_ALREADY_STARTED');
  dispatched=true;
  browser=await chromium.launch({executablePath:process.argv[3],headless:false,chromiumSandbox:true,timeout:20000,
    args:['--no-startup-window','--no-first-run','--no-default-browser-check','--disable-background-networking','--disable-sync']});
  browser.once('disconnected',()=>{input.close();process.stdin.pause();});
  const client=await browser.newBrowserCDPSession();
  const processes=(await client.send('SystemInfo.getProcessInfo')).processInfo.filter(row=>row.type==='browser');
  requireState(processes.length===1,'BROWSER_PROCESS_AMBIGUOUS');
  context=await browser.newContext({viewport:null,acceptDownloads:false});
  const ids=(await client.send('Target.getBrowserContexts')).browserContextIds;
  requireState(ids.length===1,'BROWSER_CONTEXT_AMBIGUOUS');
  const opened=context.waitForEvent('page',{timeout:10000});
  await client.send('Target.createTarget',{url:'about:blank',background:true,newWindow:true,browserContextId:ids[0]});
  page=await opened;
  page.on('framenavigated',frame=>{if(frame===page.mainFrame()){documentId=randomUUID();elements.clear();}});
  page.once('close',()=>{if(!context.pages().length)void close();});
  context.on('page',p=>p.once('close',()=>{if(!context.pages().length)void close();}));
  return {pid:processes[0].id,started:true,background_requested:true,isolated:true};
}
async function navigate(url){
  const dest=new URL(url);
  requireState(['http:','https:'].includes(dest.protocol)&&!dest.username&&!dest.password,'BROWSER_HTTP_URL_REQUIRED');
  requireState(page&&page.url()==='about:blank'&&context.pages().length===1,'BROWSER_PAGE_CHANGED');
  dispatched=true;
  await page.goto(url,{waitUntil:'domcontentloaded',timeout:18000});
  validPage();
  return {page_ready:true};
}
function describe(el){
  const role=el.getAttribute('role');
  const name=el.getAttribute('aria-label')||el.innerText||
    (el.tagName==='INPUT'&&['button','submit'].includes(el.type)?el.value:'')||el.title||'';
  const style=getComputedStyle(el);
  const visible=el.isConnected&&el.getClientRects().length>0&&style.visibility==='visible'&&style.opacity!=='0';
  const link=el.closest('a[href]');
  const form=el.type==='submit'?el.form:null;
  const destination=link?link.href:form?(el.hasAttribute('formaction')?el.formAction:form.action):null;
  const target=link?link.target:form?(el.hasAttribute('formtarget')?el.formTarget:form.target):'';
  const effectiveTarget=target||((link||form)&&document.querySelector('base[target]')?.target)||'_self';
  let sameWindow=effectiveTarget==='_self'&&!link?.hasAttribute('download');
  if(destination!==null){
    try{
      const u=new URL(destination);
      sameWindow=sameWindow&&['http:','https:'].includes(u.protocol)&&!u.username&&!u.password;
    }catch{sameWindow=false;}
  }
  const enabled=visible&&sameWindow&&style.pointerEvents!=='none'&&!el.isContentEditable&&
    !el.matches(':disabled')&&!el.closest('[aria-disabled="true" i],[inert],[hidden],[aria-hidden="true" i]')&&
    !(el.tagName==='INPUT'&&!['button','submit'].includes(el.type));
  // Keep navigation and submission details in the private pipe worker. The
  // public node and the encrypted locator never contain link query strings.
  const binding=[el.tagName,el.type,role,el.id,el.name,destination,effectiveTarget,
    form?.id,form?.method,el.getAttribute('formmethod'),form?.enctype,el.getAttribute('formenctype'),
    el.getAttribute('onclick'),name];
  return {binding,info:{name:name.trim().slice(0,512),enabled,visible,
    control_type:el.tagName==='A'||role==='link'?'HyperlinkControl':'ButtonControl'}};
}
function validPage(){
  requireState(page&&!page.isClosed()&&context.pages().length===1&&/^https?:\/\//i.test(page.url()),'BROWSER_PAGE_CHANGED');
}
async function snapshot(maximum){
  validPage();
  const current=documentId,batch=++revision;
  const old=Array.from(elements.values());
  elements.clear();
  await Promise.all(old.map(item=>item.handle.dispose().catch(()=>{})));
  const nodes=[],set=page.locator(controls).filter({visible:true});
  const count=await set.count();
  for(let i=0;i<Math.min(count,maximum);i++){
    const handle=await set.nth(i).elementHandle({timeout:1000});
    const details=await handle.evaluate(describe);
    const info=details.info;
    if(!info.visible){await handle.dispose();continue;}
    const token=randomUUID();
    const locator={kind:'chromium-page',document:current,batch,token};
    elements.set(token,{handle,details,href:page.url()});
    nodes.push({...info,patterns:info.enabled&&info.name?['invoke']:[],locator,backend:'chromium-page'});
  }
  const text=(await page.locator('body').innerText({timeout:2000})).slice(0,16000);
  validPage();
  requireState(documentId===current,'BROWSER_PAGE_CHANGED');
  return {nodes,text,truncated:count>maximum||text.length===16000,backend:'chromium-page'};
}
async function invoke(locator){
  validPage();
  const entry=elements.get(locator.token);
  requireState(entry&&locator.document===documentId&&locator.batch===revision&&entry.href===page.url(),'STALE_ELEMENT');
  const details=await entry.handle.evaluate(describe).catch(()=>null);
  requireState(details?.info.enabled&&details.info.name&&JSON.stringify(details)===JSON.stringify(entry.details),'STALE_ELEMENT');
  validPage();
  requireState(entry.href===page.url()&&locator.document===documentId,'BROWSER_PAGE_CHANGED');
  ++revision;
  dispatched=true;
  await entry.handle.click({timeout:2500,noWaitAfter:true});
  return {provider_returned:true,application_result_requires_readback:true,backend:'chromium-page'};
}
async function capture(path){
  validPage();
  const current=documentId;
  const png=await page.screenshot({type:'png',timeout:7000,scale:'css'});
  validPage();
  requireState(current===documentId,'BROWSER_PAGE_CHANGED');
  const width=png.readUInt32BE(16),height=png.readUInt32BE(20);
  requireState(width*height<=16000000&&png.length<=32*1024*1024,'BROWSER_CAPTURE_SIZE_LIMIT');
  dispatched=true;
  await require('node:fs/promises').writeFile(path,png,{flag:'wx'});
  return {path,width,height,source:'browser_viewport',capture_quality:'browser_viewport_verify_visually',
    notice:'Web content only. Browser toolbar and native dialogs are not included.'};
}
(async()=>{
  for await(const line of input){
    let op;dispatched=false;
    try{
      const req=JSON.parse(line);op=req.op;
      let result;
      if(op==='launch')result=await launch();
      else if(op==='navigate')result=await navigate(req.url);
      else if(op==='snapshot')result=await snapshot(req.maximum);
      else if(op==='invoke')result=await invoke(req.locator);
      else if(op==='capture')result=await capture(req.path);
      else throw Error('BROWSER_ACTION_UNSUPPORTED');
      console.log(JSON.stringify({op,result}));
    }catch(e){
      const code=/^(BROWSER_[A-Z_]+|STALE_ELEMENT)$/.test(e.message)?e.message:'BROWSER_OPERATION_FAILED';
      console.log(JSON.stringify({op,error:code,uncertain:dispatched}));
      if(op==='launch')break;
    }
  }
})().finally(close);
