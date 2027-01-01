'use strict';
// Fixed operations only: no remote code, shell commands or caller-provided JavaScript.
const fs = require('node:fs');
const crypto = require('node:crypto');
const readers = require('./readers.cjs');
const { chromium } = require(process.argv[2]);
const hash = v => crypto.createHash('sha256').update(JSON.stringify(v)).digest('hex');
const clean = s => String(s || '').replace(/\s+/g, ' ').trim();
class BridgeError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}
const transientFrame = error => /Execution context was destroyed|Frame was detached|frame has been detached|Cannot find context/i.test(String(error?.message));
async function bounded(promise,ms,code){let timer;try{return await Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(new BridgeError(code,'Native response did not complete within its read limit')),ms);})]);}finally{clearTimeout(timer);}}
function authenticationURL(raw, pattern) {
  try {
    if (!allowed(raw)) return false;
    const url = new URL(raw);
    const labels=url.hostname.split('.').slice(0,-2);
    return labels.some(label=>/^(?:passport2?|sso)$/i.test(label)) && pattern.test(url.pathname);
  } catch { return false; }
}
function loginPage(page) { return authenticationURL(page.url(),/login|fanyalogin/i); }
async function humanAuthentication(page, conservative = true) {
  if (!page) return false;
  try {
    for (const frame of page.frames()) {
      let visible = true;
      for (let child = frame; child.parentFrame(); child = child.parentFrame()) {
        const element = await child.frameElement();
        try {
          visible = await element.evaluate(el => {
            if (!el.getClientRects().length) return false;
            for (let node = el; node; node = node.parentElement) {
              const style = getComputedStyle(node);
              if (style.display === 'none' || style.visibility !== 'visible' || Number(style.opacity) === 0) return false;
            }
            return true;
          });
        } finally { await element.dispose(); }
        if (!visible) break;
      }
      if (!visible) continue;
      const raw = frame.url();
      if (authenticationURL(raw,/login|verify|captcha|auth|check/i)) return true;
      if (await frame.evaluate(() => [...document.querySelectorAll(
        'input[type="password"],input[autocomplete="one-time-code"],input[name*="captcha" i],input[name*="verifycode" i],input[name*="verification" i]'
      )].some(el => !!el.getClientRects().length && getComputedStyle(el).visibility === 'visible' &&
        (!el.checkVisibility || el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}))))) return true;
    }
    return false;
  } catch {
    // Account monitoring must not close an uncertain authentication window.
    // A requested page read needs a readiness error, not a claim of expired login.
    if (conservative) return true;
    throw new BridgeError('PAGE_NOT_READY','The page changed while checking authentication');
  }
}
async function verifyAuthentication(context) {
  const pages=context.pages().filter(page=>allowed(page.url()));
  const family=await preferredFamily(context,(await selectPage(pages,context)).page,pages);
  const page = await context.newPage();
  try {
    const response = await page.goto(courseURL(family),{waitUntil:'domcontentloaded',timeout:15000});
    if (!allowed(page.url()) || (response && response.status() >= 400)) throw new Error('Account verification page unavailable');
    const deadline = Date.now() + 6000;
    while (Date.now() < deadline) {
      if (await verifiedAuthenticationPage(page)) {
        return {login_state:'login_required',human_input_required:true,authenticated_page_ready:false};
      }
      const details = await accountDetails(context,[page]);
      if (details.account_identity_conflict) throw new BridgeError('SESSION_UID_CONFLICT','Multiple different UID values in the selected official site family');
      if (details.authenticated_page_ready) return details;
      await new Promise(resolve => setTimeout(resolve,200));
    }
  } catch(error) {
    if(error.code==='SESSION_UID_CONFLICT') {
      await page.close().catch(()=>{});
      throw error;
    }
  }
  await page.close().catch(() => {});  // Only the unsuccessful background read we created.
  throw new BridgeError('AUTHENTICATION_UNVERIFIED','Background account verification did not establish a valid course page or authentication challenge');
}
// Invoked only for our just-created, visible password page, once per vault
// authorization. Verification and identity prompts belong to the provider.
function localIdentityGate(details,hasIdentity){
  const verified=details.login_state==='session_present' && details.authenticated_page_ready===true &&
    !details.human_input_required && !details.authentication_tab_present && !details.authentication_family_mismatch &&
    !details.account_identity_conflict && !details.conflicting_site_families?.length;
  if(verified)return {authentication_page_ready:false,authenticated_page_ready:true,login_state:'session_present'};
  if(hasIdentity || details.login_state!=='login_required' || details.authenticated_page_ready ||
     details.account_identity_conflict || details.authentication_family_mismatch || details.conflicting_site_families?.length)
    return {authentication_page_ready:false,authenticated_page_ready:false,login_state:'login_required',local_assistance:'IDENTITY_UNCONFIRMED'};
  return null;
}
async function localLoginAssist(context, page, response, saved, freshTarget, waitMs=18000) {
  const official='https://passport2.chaoxing.com/login';
  if(!freshTarget || !Array.isArray(saved) || saved.length!==2 ||
     saved.some(v=>typeof v!=='string' || !v || /[\x00-\x1f\x7f]/.test(v)) ||
     saved[0].length>30 || /\s/.test(saved[0]) || saved[1].length>20)return 'INELIGIBLE';
  let cdp;
  try {
    const top=page.mainFrame(),req=response?.request();
    if(!response || response.url()!==official || response.status()!==200 || response.fromServiceWorker() ||
       req.method()!=='GET' || req.postData() || req.redirectedFrom() || req.frame()!==top ||
       !req.isNavigationRequest() || page.url()!==official || !/^text\/html(?:;|$)/i.test(response.headers()['content-type']||''))
      return 'INELIGIBLE';
    const exact=async()=>{
      if(page.isClosed() || page.url()!==official || top!==page.mainFrame() || page.frames().length!==1)return false;
      // A stale work-list URL alone is not an active identity. Never reuse
      // or navigate a preexisting business page, authentication or MFA tab.
      const prior=context.pages().filter(t=>t!==page && allowed(t.url()));
      if(readers.uidCookies(await context.cookies()).length)return false;
      for(const other of prior){
        if(loginPage(other) || await humanAuthentication(other,true))return false;
      }
      return !readers.uidCookies(await context.cookies()).length;
    };
    if(!await exact())return 'INELIGIBLE';
    cdp=await context.newCDPSession(page);
    // Playwright can emulate focus on attached pages. Require actual focus
    // on the owned login target, never activating a tab on the user's behalf.
    await cdp.send('Emulation.setFocusEmulationEnabled',{enabled:false});
    const tree=(await cdp.send('Page.getFrameTree')).frameTree;
    if(!tree?.frame?.loaderId || tree.frame.url!==official || tree.childFrames?.length)return 'INELIGIBLE';
    const world=await cdp.send('Page.createIsolatedWorld',{frameId:tree.frame.id,worldName:'chaoxing-local-form-v1'});
    let frozen=false;
    cdp.on('Page.frameNavigated',()=>{frozen=true;});
    cdp.on('Page.navigatedWithinDocument',()=>{frozen=true;});
    await cdp.send('Page.enable');
    // The private inputs never appear in page source, URL, selector strings,
    // generated JavaScript or a locator/debug trace. Values go only as CDP
    // arguments to a fixed function in the original isolated execution world.
    function form(account,secret){
      if (location.href!=='https://passport2.chaoxing.com/login' || window!==top || !isSecureContext ||
          document.baseURI!==location.href || document.readyState==='loading' || document.forms.length!==1 ||
          document.querySelector('iframe,frame,object,embed,base,[contenteditable=true]'))return 'MANUAL';
      const one=selector=>document.querySelectorAll(selector).length===1 && document.querySelector(selector);
      const visible=node=>{
        if (!node || !node.isConnected || !node.getClientRects().length || node.matches(':disabled'))return false;
        for(let e=node;e;e=e.parentElement){
          const s=getComputedStyle(e);
          if(s.visibility!=='visible' || s.display==='none' || Number(s.opacity)<0.5 || s.pointerEvents==='none')return false;
        }
        const r=node.getBoundingClientRect();
        return r.width>=7 && r.height>=7 && node.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));
      };
      const who=one('input#phone'),key=one('input#pwd'),go=one('button#loginBtn'),agree=one('#passportAgreement .checkBox');
      const panel=document.forms[0];
      if(!who || !key || !go || !agree || ![who,key,go].every(el=>el.form===panel && panel.contains(el)) ||
         (panel.getAttribute('action')||'')!=='' || panel.action!==location.href || panel.target ||
         who.type!=='text' || key.type!=='password' || go.type!=='button' || who.readOnly || key.readOnly ||
         who.name || key.name || who.value || key.value || ![who,key,go].every(visible) ||
         document.querySelectorAll('input[type="password"]').length!==1 ||
         !/^\s*hasAgreePolicy\(loginByPhoneAndPwd\)\s*&&\s*loginByPhoneAndPwd\(\)\s*;?\s*$/.test(go.getAttribute('onclick')||''))
        return 'MANUAL';
      if([...document.querySelectorAll('input,textarea,select,#captcha,[id*=captcha i],[class*=captcha i],[id*=verify i],[role=dialog]')]
          .some(el=>el!==who && el!==key && visible(el)))return 'CHALLENGE';
      if(!visible(agree) || !agree.classList.contains('checkedBox'))return 'CONSENT_REQUIRED';
      // Do not transport a secret merely because the provider preselected
      // the policy on an inactive window. Recheck focus also after delivery.
      if(document.visibilityState!=='visible' || document.hasFocus()!==true)
        return secret?'MANUAL':'FOCUS_REQUIRED';
      if(!secret)return 'READY';
      // Never select the agreement or interact with verification controls.
      // A single click invokes only the provider's normal login handler.
      panel.autocomplete='off';who.autocomplete='off';key.autocomplete='off';
      who.value=account;key.value=secret;
      try {
        if(who.value!==account || key.value!==secret || !agree.classList.contains('checkedBox') ||
           !visible(agree) || !visible(go) || location.href!=='https://passport2.chaoxing.com/login')return 'MANUAL';
        go.click();
        return 'OFFICIAL_ACTION';
      } finally {
        key.value='';who.value='';
      }
    }
    const read=async pair=>{
      const reply=await cdp.send('Runtime.callFunctionOn',{executionContextId:world.executionContextId,
        functionDeclaration:form.toString(),arguments:pair?pair.map(value=>({value})):[],
        silent:true,returnByValue:true,generatePreview:false,userGesture:false});
      return !reply.exceptionDetails && reply.result?.value;
    };
    const until=Date.now()+Math.min(18000,Math.max(0,waitMs));
    let state=await read();
    while(['CONSENT_REQUIRED','FOCUS_REQUIRED'].includes(state) && !frozen && Date.now()<until){
      await page.waitForTimeout(Math.min(280,until-Date.now()));
      if(frozen || Date.now()>=until)break;
      state=await read();
    }
    // These states are emitted exclusively before any secret-bearing CDP
    // call. An exception after dispatch is always an unknown outcome.
    if(state!=='READY')return ['CHALLENGE','CONSENT_REQUIRED','FOCUS_REQUIRED'].includes(state)?state:'INELIGIBLE';
    if(frozen || !await exact())return 'INELIGIBLE';
    const active=(await cdp.send('Page.getFrameTree')).frameTree;
    if(frozen || active.frame.id!==tree.frame.id || active.frame.loaderId!==tree.frame.loaderId ||
       active.frame.url!==official || active.childFrames?.length)return 'INELIGIBLE';
    state=await read();
    if(frozen)return 'INELIGIBLE';
    if(state!=='READY')return ['CHALLENGE','CONSENT_REQUIRED','FOCUS_REQUIRED'].includes(state)?state:'INELIGIBLE';
    // An isolated-world click is dispatch evidence only: the site's
    // callback can fail synchronously without throwing back across worlds.
    // Never infer acceptance from it and never release the one-shot hold.
    return await read(saved)==='OFFICIAL_ACTION'?'OFFICIAL_ACTION':'MANUAL';
  } catch {return 'MANUAL';}
  finally {if(cdp)await cdp.detach().catch(()=>{});}
}

async function verifiedAuthenticationPage(page) {
  if (!await humanAuthentication(page,false)) return false;
  const ready = await page.evaluate(() => location.protocol === 'https:' && document.readyState !== 'loading' &&
    !!document.body?.childElementCount).catch(() => false);
  if (!ready) throw new BridgeError('AUTHENTICATION_PAGE_NOT_READY','Official authentication page could not be verified');
  return true;
}
async function selectPage(pages, context) {
  // CDP attachment does not preserve tab array order. Use the actual active tab;
  // ambiguity must never turn an uncompleted authentication into success.
  const states = await Promise.all(pages.map(async page => {
    try {
      // Playwright enables focus emulation on attached targets. Without this
      // reset every tab can report itself focused/visible, hiding a captcha.
      const cdp = await context.newCDPSession(page);
      try { await cdp.send('Emulation.setFocusEmulationEnabled',{enabled:false}); }
      finally { await cdp.detach(); }
      return {page, ...await page.evaluate(() => ({focused:document.hasFocus(), visible:document.visibilityState === 'visible'}))};
    }
    catch { return {page,focused:false,visible:false}; }
  }));
  const focused = states.filter(state => state.focused);
  if (focused.length === 1) return {page:focused[0].page,ambiguous:false};
  const visible = states.filter(state => state.visible);
  if (visible.length === 1) return {page:visible[0].page,ambiguous:false};
  if (pages.length === 1) return {page:pages[0],ambiguous:false};
  return {page:null,ambiguous:pages.length > 1};
}
const allowed=readers.owned;
const familyOf=raw=>allowed(raw)?readers.platformFamily(new URL(raw).hostname):null;
const courseURL=(family,folder=false)=>'https://i.'+family+'/base?t=course'+(folder?'&folder=0':'');
async function preferredFamily(context,page,pages=[],explicit=false) {
  const bound=page&&familyOf(page.url());
  const cookies=await context.cookies();
  const uidFamilies=new Set(readers.uidCookies(cookies).map(cookie=>readers.platformFamily(cookie.domain)));
  const choose=family=>{
    if(readers.accountIdentity(cookies,family).conflict)throw new BridgeError('SESSION_UID_CONFLICT','Multiple different UID values in the selected official site family');
    return family;
  };
  if (bound&&(explicit||!uidFamilies.size||uidFamilies.has(bound))) return choose(bound);
  if (uidFamilies.size===1) return choose([...uidFamilies][0]);
  if (bound) return choose(bound);
  const pageFamilies=new Set(pages.map(p=>familyOf(p.url())).filter(Boolean));
  if (pageFamilies.size===1) return choose([...pageFamilies][0]);
  if (uidFamilies.size>1||pageFamilies.size>1) throw new BridgeError('PAGE_SELECTION_REQUIRED','Multiple official site families are available; select an owned page before navigating');
  return 'chaoxing.com';
}
function taskURL(u) {
  const fields = ['courseId','classId','cpi','workId','answerId','enc'];
  return u.hostname === 'mooc1.'+familyOf(u.href) && u.pathname === '/mooc-ans/mooc2/work/task' &&
    !u.hash && u.searchParams.size === fields.length && fields.every(key =>
      (key === 'enc' ? /^[a-f0-9]{32}$/i : /^\d{1,20}$/).test(u.searchParams.get(key) || ''));
}
function readURL(raw) {
  if (!allowed(raw)) return false;
  const u = new URL(raw);
  if (/delete|remove|submit|save|update|logout|markscore|returnwork|publish/i.test(u.pathname + u.search)) return false;
  if (/^\/visit\/courses\/list\/?$/.test(u.pathname)) return true;
  if (taskURL(u)) return true;
  if (/^\/mooc2-ans\/work\/library\/(?:view-work|review-work)\/?$/.test(u.pathname)) return true;
  return /^\/(?:base|course\/isNewCourse|visit\/stucoursemiddle|mycourse\/|mooc2-ans\/(?:visit\/|mycourse\/|coursedata\/)|mooc2\/work\/|work\/|workmark\/)/.test(u.pathname);
}
// Session and resource identities use exactly the same page-family binding.
const session=(context,page)=>readers.pageSession(page,context);
async function accountDetails(context,pages) {
  const selected = await selectPage(pages,context);
  const current = selected.page;
  const cookies=await context.cookies();
  const uidFamilies = new Set(readers.uidCookies(cookies).map(cookie=>readers.platformFamily(cookie.domain)));
  const identities=new Map([...uidFamilies].map(family=>[family,readers.accountIdentity(cookies,family)]));
  const conflictingFamilies=[...identities].filter(([,identity])=>identity.conflict).map(([family])=>family).sort();
  const pageFamilies=new Set(pages.map(page=>familyOf(page.url())).filter(Boolean));
  const activeFamily=(current&&familyOf(current.url()))||
    (uidFamilies.size===1?[...uidFamilies][0]:pageFamilies.size===1?[...pageFamilies][0]:null);
  const currentIdentity=identities.get(activeFamily)||
    (uidFamilies.size===1?identities.values().next().value:null);
  const identityConflict=!!currentIdentity?.conflict;
  const present = uidFamilies.size>0;
  const authentication = await Promise.all(pages.map(page => humanAuthentication(page)));
  const authenticationTab = authentication.some(Boolean);
  const humanInput = !present || (selected.ambiguous ? authenticationTab : !!authentication[pages.indexOf(current)]);
  const verifiedPages = selected.ambiguous ? pages.filter(page=>familyOf(page.url())===activeFamily) : current ? [current] : [];
  const authenticatedPage = present && (await Promise.all(verifiedPages.map(async page => {
    try {
      const family=familyOf(page.url());
      if (!readURL(page.url())||!identities.get(family)?.session||pages.some((p,index)=>authentication[index]&&familyOf(p.url())===family)) return false;
      const documentReady = await page.evaluate(() => location.protocol === 'https:' &&
        document.readyState !== 'loading' && !!document.body?.innerText.trim());
      return documentReady && await readViewReady(page,'courses');
    } catch { return false; }
  }))).some(Boolean);
  return {account_scope:'shared',
    active_tab_state:selected.ambiguous ? 'ambiguous' : current ? 'identified' : 'none',
    page_selection_required:selected.ambiguous && present && !humanInput,
    page_recovery_required:pages.length === 0 && present,
    authentication_tab_present:authenticationTab,
    authentication_family_mismatch:uidFamilies.size===1&&authenticationTab&&
      !pages.some((p,index)=>authentication[index]&&uidFamilies.has(familyOf(p.url()))),
    account_identity_conflict:identityConflict,
    conflicting_site_families:conflictingFamilies,
    authenticated_page_ready:authenticatedPage,
    human_input_required:humanInput,
    login_state:identityConflict?'identity_conflict':present && !humanInput ? 'session_present' : 'login_required'};
}
async function inactivePage(browser,context,args) {
  if (!/^[a-f0-9]{32}$/.test(args.window_key || '')) throw new BridgeError('INACTIVE_BROWSER_WINDOW_UNAVAILABLE','Missing stable owned window key');
  const marker = 'about:blank#chaoxing-' + args.window_key;
  const cdp = await browser.newBrowserCDPSession();
  let targetId;
  try {
    const {targetInfos} = await cdp.send('Target.getTargets');
    const matching = targetInfos.filter(target => target.type === 'page' && target.url === marker);
    if (matching.length === 1) targetId = matching[0].targetId;
    else if (matching.length || args.window_retry) throw new BridgeError('INACTIVE_BROWSER_WINDOW_PENDING','Previous inactive target outcome is unverified; retry the original request');
    else ({targetId} = await cdp.send('Target.createTarget',{url:marker,newWindow:true,background:true,focus:false}));
    const {bounds} = await cdp.send('Browser.getWindowForTarget',{targetId});
    if (bounds.windowState === 'minimized') throw new Error('Inactive window is minimized');
    const deadline = Date.now() + 5000;
    while (Date.now() < deadline) {
      for (const page of context.pages()) {
        if (page.url() !== marker) continue;
        const session = await context.newCDPSession(page);
        try {
          if ((await session.send('Target.getTargetInfo')).targetInfo.targetId === targetId) return page;
        } finally { await session.detach(); }
      }
      await new Promise(resolve => setTimeout(resolve,50));
    }
    throw new Error('Created target is not attached');
  } catch (error) {
    if (targetId) {
      // The ID was returned for our own unique marker. Never close any other target.
      const closed = await cdp.send('Target.closeTarget',{targetId}).catch(() => null);
      const remaining = await cdp.send('Target.getTargets').catch(() => null);
      if (closed?.success && remaining && !remaining.targetInfos.some(target => target.targetId === targetId)) {
        throw new BridgeError('INACTIVE_BROWSER_WINDOW_UNAVAILABLE','Inactive target was safely closed after verification failed');
      }
    }
    if (error instanceof BridgeError) throw error;
    if (!targetId && /Protocol error \(Target\.createTarget\).*?(invalid parameters|not supported|unknown parameter|method not found)/i.test(String(error?.message))) {
      throw new BridgeError('INACTIVE_BROWSER_WINDOW_UNAVAILABLE','The browser does not support inactive target creation');
    }
    throw new BridgeError('INACTIVE_BROWSER_WINDOW_PENDING','Inactive target outcome could not be verified; the original window request remains pending');
  } finally { await cdp.detach().catch(() => {}); }
}
const navigationLabels = {courses:'课程',taught_courses:'我教的课',chapters:'章节',assignments:'作业',classes:'班级',submissions:'批阅',assignment_page:'作业分页',assignment_class_filter:'作业班级筛选',review_readonly:'批阅只读核对',review_dynamic_readonly:'批阅隔离只读核对',review_class_readonly:'班级入口只读核对',review_class_option_readonly:'班级选项离线核对',review_roster_readonly:'绑定班级只读名单',review_native_answer:'原生教师答卷',review_native_grade:'批阅页原生表单'};
// The generic legacy reader also handles entire menu prefixes. New tabs accept
// only this native course-list link and its observed, identity-bound landing page.
function teacherPortal(raw,role) {
  return role==='teacher' && allowed(raw) && raw===courseURL(familyOf(raw),true);
}
function courseEntry(raw,role) {
  if (typeof raw!=='string' || !readURL(raw) || /[#\s\\]/.test(raw)) return false;
  if (teacherPortal(raw,role)) return true;
  const url=new URL(raw),params=url.searchParams;
  if (role==='teacher' && teacherLanding(url)) return true;
  return url.hostname==='mooc1.'+familyOf(raw) && url.pathname==='/course/isNewCourse' &&
    params.size===6 && ['courseId','cpi'].every(k=>/^\d{1,20}$/.test(params.get(k)||'')) &&
    params.get('edit')==='true' && params.get('v')==='2' && params.get('pageHeader')==='-1' && params.get('single')==='0';
}
function teacherLanding(url) {
  const p=url.searchParams;
  return url.hostname==='mooc2-ans.'+familyOf(url.href) && url.pathname==='/mooc2-ans/mycourse/tch' &&
    !url.hash && p.size===9 && ['courseid','cpi'].every(key=>/^\d{1,20}$/.test(p.get(key)||'')) &&
    /^\d{9}$/.test(p.get('clazzid')||'') && /^[a-f0-9]{32}$/i.test(p.get('enc')||'') &&
    /^\d{13}$/.test(p.get('t')||'') && p.get('pageHeader')==='-1' && p.get('v')==='2' &&
    p.get('hideHead')==='0' && p.get('perspectiveType')==='';
}
function courseDestination(raw,entry,role) {
  if (!allowed(raw) || familyOf(raw)!==familyOf(entry.href)) return false;
  const url=new URL(raw),params=url.searchParams;
  if (url.href===entry.href) return true;
  if (teacherPortal(entry.href,role)) {
    const family=familyOf(entry.href);
    return raw===courseURL(family) || raw==='https://i.'+family+'/base';
  }
  if (teacherLanding(entry)) return false;
  if (role==='teacher' && !teacherLanding(url)) return false;
  const fields=['courseid','clazzid','cpi','enc','t','pageHeader','v','hideHead','perspectiveType'];
  return !url.hash && url.pathname==='/mooc2-ans/mycourse/'+(role==='teacher'?'tch':'stu') &&
    params.size===fields.length && fields.every(key=>params.has(key)) &&
    params.get('courseid')===entry.searchParams.get('courseId') && params.get('cpi')===entry.searchParams.get('cpi');
}
// Do not copy request URLs, arbitrary query names, fragments or provider text
// into an error. Unknown tokens can themselves contain a signature or identity.
function redirectShape(raw,entry,directHop=false) {
  if (!allowed(raw)) return null;
  const url=new URL(raw),family=familyOf(raw);
  const hosts=['mooc1','mooc2-ans','mooc1-ans','mooc2','i','passport2','passport','sso'];
  const paths=['/course/isNewCourse','/mooc2-ans/mycourse/tch','/mooc2-ans/mycourse/stu',
    '/mycourse/teachercourse','/mycourse/studentcourse','/base','/login'];
  const keys=new Set(['courseId','courseid','clazzid','clazzId','classId','classid','cpi','enc','enc2','t','id',
    'pageHeader','v','hideHead','perspectiveType','single','edit','ut','openc','role','type','isTeacher','from','fid']);
  function comparison(names,expected) {
    const values=names.flatMap(k=>url.searchParams.getAll(k));
    if (!values.length) return 'absent';
    if (values.length!==1) return 'duplicate';
    return values[0]===expected ? 'match' : 'different';
  }
  // This diagnostic dictionary is deliberately independent of navigation.
  // Never emit unrecognized names, even when they look like safe identifiers.
  const tokens=new Set(['course','mycourse','mooc2-ans','isNewCourse','tch','stu','teachercourse','studentcourse',
    'visit','stucoursemiddle','courses','list','studentstudy','work','base','login']);
  function form(text) {
    if (!text) return 'empty';
    if (/^[a-z]+$/.test(text)) return 'lower';
    if (/^[a-z]+(?:[A-Z][a-z]*)+$/.test(text)) return 'camel';
    if (/^\d+$/.test(text)) return 'number';
    return 'other';
  }
  const path=paths.includes(url.pathname)?url.pathname:'other';
  // Compare the complete fixed path and decoded key spelling only.
  // No provider text or parameter bytes leave this local comparison.
  const teacherTemplate=url.pathname==='/mooc-ans/mycourse/teachercourse'?'EXACT':'OTHER';
  const courseKeys=[...url.searchParams.keys()].filter(key=>/^courseid$/i.test(key));
  const courseKey=courseKeys.length===0?'ABSENT':courseKeys.length!==1?'DUPLICATE':
    courseKeys[0]==='courseId'?'CAMEL':courseKeys[0]==='courseid'?'LOWER':'OTHER_CASE';
  // These comparisons describe a refused request only. Exact spelling,
  // uniqueness (including case/percent aliases), and value equality are
  // independent of the coarse parameter shapes reported below.
  const query=url.searchParams,first=query.keys().next().value;
  const single=name=>query.getAll(name).length===1 &&
    [...query.keys()].filter(k=>k.toLowerCase()===name.toLowerCase()).length===1;
  const expected=entry.searchParams.get('courseId');
  const matched=teacherTemplate==='EXACT' && entry.pathname==='/course/isNewCourse' &&
    courseEntry(entry.href,'teacher') && first==='moocId' && single('moocId') && courseKey==='ABSENT' &&
    /^[1-9]\d{0,19}$/.test(expected||'') && query.get(first)===expected &&
    [...query.values()].filter(v=>v===expected).length===1;
  const optionsAligned=['edit','v','pageHeader'].every(key=>entry.searchParams.getAll(key).length===1 &&
    single(key) && query.get(key)===entry.searchParams.get(key));
  const parts=path==='other' ? url.pathname.slice(1).split('/',7) : [];
  const segments=parts.slice(0,6).map(part=>[tokens.has(part)?part:form(part),part.length]);
  const fields=[],unknownKeys=[],sameCourseAt=[];
  const course=entry.searchParams.get('courseId')??entry.searchParams.get('courseid');
  for (const [name,value] of url.searchParams) {
    if (fields.length===16) break;
    if (!keys.has(name)) unknownKeys.push([fields.length+1,form(name),name.length]);
    if (value===course) sameCourseAt.push(fields.length+1);
    let type='other';
    if (!value) type='empty';
    else if (/^-?\d+$/.test(value)) type='int';
    else if (/^[a-f0-9]+$/i.test(value)) type='hex';
    else if (/^[a-zA-Z0-9_-]+$/.test(value)) type='word';
    fields.push([keys.has(name) ? name : '?',type,value.length]);
  }
  return {family,host:hosts.find(h=>url.hostname===h+'.'+family)||'other',
    path,teacherTemplate,courseKey,segments,moreSegments:parts.length>6,unknownKeys,sameCourseAt,
    moocCourseMatch:matched,directHop,optionsAligned,sameOrigin:url.origin===entry.origin,
    courseId:comparison(['courseId','courseid'],course),
    cpi:comparison(['cpi'],entry.searchParams.get('cpi')),fields,omitted:url.searchParams.size-fields.length};
}
const courseSourcePages=new WeakMap();
function courseProofFrames(pages,family,origin) {
  // The personal portal embeds its official course list in a sibling
  // origin. This evidence cannot approve the blocked destination.
  const sourcesAllowed=new Set([origin]);
  if (origin==='https://mooc1.xuexitong.com') sourcesAllowed.add('https://mooc2-ans.xuexitong.com');
  const validPortal=page=>!page.isClosed() && [courseURL(family,true),courseURL(family),'https://i.'+family+'/base'].includes(page.url());
  return pages.filter(validPortal).flatMap(page=>page.frames().filter(frame=>{
    if(frame.parentFrame()!==page.mainFrame() || !coursePortal(page,frame))return false;
    const u=new URL(frame.url());
    return sourcesAllowed.has(u.origin) && !u.username && !u.password && !u.hash;
  }));
}
// Keep the observed href and original frame inside this one bridge operation.
// A caller may identify an anchor, but cannot supply its destination.
const boundCourseSources=new WeakMap();
function courseLinkRefusal(stage) {
  const error=new BridgeError('COURSE_LINK_UNCONFIRMED','Use one visible native link in the selected teacher portal');
  error.course_stage=stage;
  return error;
}
// One synchronous DOM read for both the initial binding and redirect
// evidence. A missing rectangle alone cannot exclude a display:contents
// anchor, nor can a hidden parent rule out a visible child override.
function coursePortalSnapshot({expected,entryOrigin,href}) {
  const absent=gate=>href?{frame:'ABSENT'}:gate;
  if(location.origin!==expected || window.origin!==expected)return absent('FRAME_ORIGIN');
  const snapshot=witnessed=>{
    const links=[...document.querySelectorAll('a[href]')].filter(a=>a.origin===entryOrigin && a.pathname==='/course/isNewCourse');
    if(links.length>500)return absent('LINK_LIMIT');
    const visible=n=>n.getClientRects().length>0 && getComputedStyle(n).visibility==='visible';
    const state=a=>{
      const style=getComputedStyle(a),rects=[...a.getClientRects()];
      if(style.visibility==='visible' && rects.some(r=>r.width>0 && r.height>0))return 'VISIBLE';
      let removed=false;
      for(let n=a;n;n=n.parentElement)if(getComputedStyle(n).display==='none'){removed=true;break;}
      if(!removed && !['hidden','collapse'].includes(style.visibility))return 'UNCERTAIN';
      if(a.shadowRoot || [...a.querySelectorAll('*')].some(n=>n.shadowRoot || visible(n)))return 'UNCERTAIN';
      return 'HIDDEN';
    };
    const records=links.filter(a=>!href || a.href===href).map(a=>[a,state(a),
      !!a.closest('form,[aria-hidden=true],[inert],[aria-disabled=true],[contenteditable=true],[disabled]'),a.hasAttribute('download')]);
    // A thumbnail and title may legitimately repeat one native URL. Bind by
    // element identity within this document, never by provider-controlled IDs,
    // matching text, a shared list wrapper or merely a common ancestor.
    const groups=new Map();
    for(const item of records){
      if(!groups.has(item[0].href))groups.set(item[0].href,[]);
      groups.get(item[0].href).push(item);
    }
    const selector='li,article,.courseItem,.course-item,.course_item';
    const cards=new Map();
    const cardGates=new Map();
    function pathTo(node,card){
      const path=[];
      while(node && node!==card && path.length<=8){path.push(node);node=node.parentElement;}
      return node===card?path:null;
    }
    // The reported depth was the first branch only. A deeply nested title
    // cannot be hidden by ordering the thumbnail first. Unknown or unsafe
    // intermediate widgets are refused even when the other branch is flat.
    // Classify inert ancillary controls without reading, filling, focusing
    // or clicking them. No provider names, values or selectors leave this read.
    function ancillary(items,card){
      const controls=[...card.querySelectorAll('form,input,textarea,select,button')];
      const nodes=[...card.querySelectorAll(selector+',ul,ol,[role=list],[role=grid],[role=listitem],[role=row]')];
      const controlKinds=new Map(),nestKinds=new Map();
      const active=n=>n.matches('[tabindex],[contenteditable],[role],[autofocus],[form],[formaction],[formmethod],[popovertarget],[commandfor]') ||
        [...n.attributes].some(attr=>/^on/i.test(attr.name)) || n.shadowRoot;
      for(const el of controls){
        let code=el.tagName;
        if(el.tagName==='INPUT'){
          if(el.type==='hidden'){
            const passive=!el.form && !el.closest('form,a,button,[contenteditable=true],[role=button],[role=link]') &&
              !active(el) && !el.getClientRects().length && state(el)==='HIDDEN';
            code=passive?'HIDDEN_STATIC':'HIDDEN_BOUND';
          } else code=state(el)==='VISIBLE'?'INPUT_VISIBLE':state(el)==='HIDDEN'?'INPUT_CONCEALED':'INPUT_UNCERTAIN';
        }
        controlKinds.set(code,(controlKinds.get(code)||0)+1);
      }
      // An auxiliary menu may have provider listeners. Never dispatch or
      // inspect their bodies. This exception only removes a disjoint subtree
      // from the nested-card test: all whole-card checks still see every node.
      const lists=new Map(),menuFlags=new Set(),witness=[];
      function listKind(list){
        if(!list || !['UL','OL'].includes(list.tagName))return 'REFUSED';
        if(lists.has(list))return lists.get(list);
        const descendants=[...list.querySelectorAll('*')];
        const all=[list,...descendants],flags=new Set();
        const mark=(key,bad)=>{if(bad)flags.add(key);};
        mark('HIDDEN',state(list)==='HIDDEN');
        mark('VISIBLE',state(list)==='VISIBLE');
        mark('UNSET_LAYOUT',state(list)==='UNCERTAIN');
        mark('EVENT',all.some(n=>[...n.attributes].some(attr=>/^on/i.test(attr.name))));
        mark('ACTION',all.some(n=>n.matches('[data-action],[data-command],[role=button],[role=link],[data-href],[data-url]')));
        mark('TARGET',items.some(([a])=>list.contains(a)));
        mark('ANCHOR',all.some(n=>n.matches('a,area,[href],[data-href],[data-url],[ping],[formaction]')));
        mark('CROSS',all.some(n=>n.matches('article,.courseItem,.course-item,.course_item,[role=list],[role=grid],[role=listitem],[role=row],[data-courseid],[data-course-id]')));
        mark('BADGE',all.some(n=>['教','学'].includes(n.textContent.trim())));
        mark('CONTROLS',all.some(n=>n.matches('form,input,textarea,select,button,iframe,object,embed')));
        mark('WRAPPED',!!list.closest('a,form,button,[role=grid],[inert],[contenteditable=true]'));
        mark('NESTED',descendants.some(n=>n.matches('ul,ol') || (n.tagName==='LI' && n.parentElement!==list)));
        mark('SHAPE',!descendants.length || descendants.length>100 || ![...list.children].every(el=>el.tagName==='LI') ||
          descendants.some(el=>!['LI','SPAN','B','I','EM','DIV','STRONG','SMALL','IMG'].includes(el.tagName)));
        mark('GADGET',all.some(n=>n.matches('[contenteditable],[autofocus],[form],[formmethod],[popovertarget],[commandfor],[disabled],[aria-disabled=true],[inert],[download],[tabindex]') ||
          (n.hasAttribute('role') && !['menu','menuitem','presentation','none'].includes(n.getAttribute('role'))) || n.shadowRoot));
        mark('MENU_ROLE',all.some(n=>n.matches('[role=menu],[role=menuitem],[role=presentation],[role=none]')));
        for(const flag of flags)menuFlags.add(flag);
        const isolated=[...flags].every(k=>['EVENT','VISIBLE','HIDDEN','MENU_ROLE'].includes(k));
        const kind=!isolated?'REFUSED':flags.has('EVENT') || flags.has('MENU_ROLE')?'ISOLATED':'PASSIVE';
        if(isolated)witness.push(...all);
        lists.set(list,kind);
        return kind;
      }
      for(const n of nodes){
        const kind=n.matches('article,.courseItem,.course-item,.course_item')?'COURSE_CARD':
          n.matches('[role=list],[role=grid],[role=listitem],[role=row]')?'SEMANTIC':n.tagName;
        const inner=[...n.querySelectorAll('a[href]')];
        const urls=new Set(inner.filter(a=>a.origin===entryOrigin && a.pathname==='/course/isNewCourse').map(a=>a.href));
        const target=items.some(([a])=>n.contains(a));
        const status=kind==='LI'?listKind(n.parentElement):listKind(n);
        const key=kind+'_'+(target?'TARGET':'OUTSIDE')+'_'+(target || urls.size?'REFUSED':status);
        if(!nestKinds.has(key))nestKinds.set(key,{count:0,urls:new Set()});
        const label=nestKinds.get(key);label.count++;
        for(const url of urls)label.urls.add(url);
      }
      const bin=n=>n===0?'ZERO':n===1?'ONE':'MANY';
      const result={
        controls:[...controlKinds].map(([key,n])=>[key,bin(n)]),
        nested:[...nestKinds].map(([key,g])=>[key,bin(g.count),bin(g.urls.size)])};
      if(menuFlags.size)result.menu=[...menuFlags].sort();
      return {result,safeLists:[...nestKinds.keys()].every(k=>k.endsWith('_PASSIVE') || k.endsWith('_ISOLATED')),
        safeControls:[...controlKinds.keys()].every(k=>k==='HIDDEN_STATIC'),witness:[...controls,...nodes,...witness]};
    }
    function divEvidence(items,card,owners) {
      const active=items.filter(m=>m[1]!=='HIDDEN');
      const paths=active.map(([a])=>pathTo(a,card));
      const depth=Math.max(0,...paths.map(path=>path?.length??9));
      const anchors=[...card.querySelectorAll('a')];
      const markers=[...card.querySelectorAll('span,i,b,em,div')].filter(el=>
        state(el)==='VISIBLE' && el.innerText.trim()==='教' && !el.parentElement.closest(selector) &&
        !el.closest('form,[aria-hidden=true],[inert],[aria-disabled=true],[disabled]'));
      const badges=markers.filter(el=>!markers.some(n=>n!==el && el.contains(n)));
      const badge=badges.length===1?badges[0]:null;
      // Report all failing gates in a fixed order. Never return selectors,
      // element attributes, query strings, provider data or exact counts.
      const failed=[];
      const check=(key,ok)=>{if(!ok)failed.push(key);};
      check('LAYOUT',active.length && active.every(m=>m[1]==='VISIBLE'));
      check('CONTEXT',!items.some(m=>m[2] || m[3]));
      check('TEMPLATE',owners.size===1 && owners.has(null) && active.length>=2 && card.tagName==='DIV');
      check('BODY_CHILD',card.parentElement!==document.body);
      check('LINK_DEPTH',depth>=1 && depth<=8);
      check('WRAPPER',paths.every(path=>!path || path.slice(1).every(n=>
        ['DIV','SPAN','P','B','I','STRONG','EM','H2','H3','H4','H5','H6','PICTURE','FIGURE','FIGCAPTION'].includes(n.tagName) &&
        !n.matches('[onclick],[onmousedown],[onmouseup],[role=listitem],[role=row],[role=gridcell],[role=tab],[tabindex]'))));
      check('OUTER_CONTEXT',!card.closest('form,[aria-hidden=true],[inert],[disabled],[aria-disabled=true],[contenteditable=true],[role=list],[role=grid]'));
      const extras=ancillary(items,card);
      check('NESTED_CARD',extras.safeLists);
      check('FORM_CONTROL',extras.safeControls);
      check('EMBED',!card.querySelector('iframe,object,embed,area'));
      check('INTERACTIVE',!card.querySelector('[role=button],[role=link]:not(a),[contenteditable=true],[inert],[disabled],[aria-disabled=true],[download]'));
      check('SHADOW',![...card.querySelectorAll('*')].some(n=>n.shadowRoot));
      check('EMPTY_ANCHOR',anchors.every(a=>a.hasAttribute('href')));
      check('OTHER_HREF',anchors.every(a=>!a.hasAttribute('href') || a.href===items[0][0].href));
      check('ANCHOR_CONTEXT',!anchors.some(a=>a.hasAttribute('ping') || a.hasAttribute('form') || a.closest('[aria-hidden=true]')));
      check('ANCHOR_LAYOUT',!anchors.some(a=>state(a)==='UNCERTAIN'));
      check('CARD_LAYOUT',state(card)==='VISIBLE');
      check('ONE_BADGE',!!badge);
      check('BADGE_CONTEXT',!badges.some(el=>el.closest('a,button,form')));
      check('BADGE_DEPTH',badges.every(el=>el.parentElement===card || el.parentElement?.parentElement===card));
      return {structure:extras.result,depth:['ZERO','ONE','TWO','THREE','FOUR','FIVE','SIX','SEVEN','EIGHT','OVER_EIGHT'][depth],failed,
        witness:failed.length?[]:[card,badge,...extras.witness,...paths.flat(),...items.map(m=>m[0]),...card.querySelectorAll('img')]};
    }
    const divChecks=new Map();
    function classify(items) {
      const active=items.filter(m=>m[1]!=='HIDDEN');
      const scope=active.length?active:items,sameURL=items[0][0].href;
      const owners=new Set(scope.map(([a])=>a.parentElement?.closest(selector)));
      let card=scope[0][0].parentElement.closest(selector);
      if(owners.size!==1 || !card){
        card=scope[0][0].parentElement;
        while(card && !scope.every(([a])=>card.contains(a)))card=card.parentElement;
        if(!card)return 'COMMON_OTHER';
        const evidence=divEvidence(items,card,owners);
        divChecks.set(sameURL,[[evidence.depth,evidence.failed],evidence.structure]);
        if(owners.size!==1)return 'MULTIPLE_CARDS';
        const common='COMMON_'+(['DIV','UL','OL','SECTION','BODY','LI','ARTICLE'].includes(card.tagName)?card.tagName:'OTHER');
        if(evidence.failed.length){
          const gate=evidence.failed[0];
          if(gate==='LAYOUT' || gate==='CONTEXT' || gate==='CARD_LAYOUT')return gate;
          if(gate==='ONE_BADGE')return evidence.failed.includes('TEMPLATE')?common:
            [...card.querySelectorAll('span,i,b,em,div')].some(n=>visible(n) && n.innerText.trim()==='教')?'MANY_BADGES':'NO_BADGE';
          cardGates.set(sameURL,gate);
          return common;
        }
        witnessed.push(...evidence.witness);
        return 'ONE_CARD';
      }
      if(!active.length || active.some(m=>m[1]!=='VISIBLE'))return 'LAYOUT';
      if(items.some(m=>m[2] || m[3]))return 'CONTEXT';
      if(cards.has(card))return cards.get(card);
      if(state(card)!=='VISIBLE')return 'CARD_LAYOUT';
      const same=items[0][0].href;
      const foreign=[...card.querySelectorAll('a[href],area[href]')].some(a=>{
        const raw=a.getAttribute('href').trim();
        return raw && raw!=='#' && !/^javascript:\s*void\(0\);?$/i.test(raw) && a.href!==same;
      });
      if(foreign)return 'OTHER_URL';
      const labels=[...card.querySelectorAll('span,i,b,em,div')].filter(el=>
        state(el)==='VISIBLE' && el.innerText.trim()==='教' && el.parentElement.closest(selector)===card &&
        !el.closest('form,[aria-hidden=true],[inert],[aria-disabled=true],[disabled]'));
      // Count only the innermost marker when a badge has a wrapper.
      const badges=labels.filter(el=>!labels.some(n=>n!==el && el.contains(n)));
      const verdict=badges.length===1?'ONE_CARD':badges.length?'MANY_BADGES':'NO_BADGE';
      cards.set(card,verdict);
      return verdict;
    }
    const summaries=new Map();
    function summary(raw){
      if(summaries.has(raw))return summaries.get(raw);
      const items=groups.get(raw),active=items.filter(m=>m[1]!=='HIDDEN');
      const gate=classify(items),group=active.length?active:items;
      if(gate==='ONE_CARD')return [gate,null];
      let node=group[0][0].parentElement,depth=1;
      while(node && !group.every(([a])=>node.contains(a))){node=node.parentElement;depth++;}
      const tag=['DIV','UL','OL','SECTION','BODY','LI','ARTICLE','MAIN','SPAN','TABLE','TR','TD'].includes(node?.tagName)?node.tagName:'OTHER';
      const bin=n=>!n?'ZERO':n===1?'ONE':'MANY';
      const urls=new Set(links.filter(a=>node?.contains(a) && state(a)!=='HIDDEN').map(a=>a.href));
      const labels=node?[...node.querySelectorAll('span,i,b,em,div')].filter(el=>visible(el) &&
        el.innerText.trim()==='教' && ![...el.children].some(c=>visible(c) && c.innerText.trim()==='教')):[];
      const owners=new Set(group.map(([a])=>a.parentElement?.closest(selector)).filter(Boolean));
      const shape=[tag,depth>=6?'SIX_PLUS':['ZERO','ONE','TWO','THREE','FOUR','FIVE'][depth],
        bin(urls.size),bin(labels.length),bin(owners.size)];
      summaries.set(raw,[gate,shape]);
      return summaries.get(raw);
    }
    if(!href)return records.map(([a,...rest])=>[a.href,...rest,...summary(a.href),cardGates.get(a.href)||null,...(divChecks.get(a.href)||[null,null])]);
    if(!records.length || classify(records)!=='ONE_CARD')return {frame:records.length?'AMBIGUOUS':'NO_LINK'};
    const link=records.find(m=>m[1]==='VISIBLE')[0];
    const tabs=[...document.querySelectorAll('[aria-selected="true"],[aria-current="page"],.active,.current,.cur,.on,.selected')]
      .filter(el=>visible(el) && /^我教的课(?:\s*[（(]?\d+[）)]?)?$/.test(el.innerText.trim()));
    const panel=tabs.length===1 && document.getElementById(tabs[0].getAttribute('aria-controls')||'');
    const controls=[...document.querySelectorAll('input[name],select[name]')].slice(0,256)
      .filter(el=>el.name.length<=40 && /^[0-9]$/.test(el.value)).map(el=>[el.name,el.value,el.type==='hidden']);
    const scripts=[...document.scripts].filter(el=>el.src && !el.hasAttribute('data-src')).map(el=>el.src).slice(0,40);
    const inline=[...document.scripts].filter(el=>!el.src && /^(?:|text\/javascript|application\/javascript|module)$/i.test(el.type))
      .slice(0,24).map(s=>s.textContent.slice(0,65536));
    const names=[...new Set(records.filter(m=>m[1]==='VISIBLE').flatMap(([a])=>[a.title,a.innerText])
      .filter(t=>typeof t==='string' && t.trim().length>=2 && t.length<=160).map(t=>t.replace(/\s+/g,' ').trim()))].slice(0,8);
    return {frame:'UNIQUE',names,selected:tabs.length===1,
      panel:!!panel && visible(panel) && panel.contains(link) && !panel.closest('[aria-busy=true]') &&
        !/加载中|正在加载/.test(panel.innerText) && document.querySelectorAll('[id]').length<10000 &&
        [...document.querySelectorAll('[id]')].filter(el=>el.id===panel.id).length===1,
      card:true,
      archive:[...document.links].some(a=>visible(a) && /归档/.test(a.innerText) && a.origin===location.origin),
      controls,scripts,inline};
  };
  const first=[],observed=snapshot(first);
  if(!first.length)return observed;
  // A background frame can throttle rAF. Keep the second read bounded,
  // compare object identity and the same link/control evidence in this world.
  return new Promise(resolve=>setTimeout(()=>{
    const next=[],rechecked=snapshot(next);
    const stable=first.length===next.length && first.every((node,i)=>node===next[i] && node.isConnected);
    if(!stable || JSON.stringify(observed)!==JSON.stringify(rechecked))
      return resolve(href?{frame:'AMBIGUOUS'}:'FRAME_CHANGED');
    resolve(rechecked);
  },60));
}
async function boundCourseEntry(context,source,digest,phase) {
  const refuse=gate=>{throw courseLinkRefusal(phase+'_'+gate);};
  if(source.isClosed() || source.context()!==context || !allowed(source.url()))return refuse('SOURCE');
  const family=familyOf(source.url()),origin='https://mooc1.'+family;
  if (![courseURL(family,true),courseURL(family),'https://i.'+family+'/base'].includes(source.url())) return refuse('PORTAL');
  const frames=courseProofFrames([source],family,origin);
  if(frames.length!==1)return refuse(frames.length?'MULTIPLE_FRAMES':'NO_FRAME');
  const frame=frames[0],outer=source.url(),before=frame.url();
  const identity=await session(context,source);
  if(!identity)return refuse('ACCOUNT');
  if(!await (await frame.frameElement()).isVisible())return refuse('FRAME_HIDDEN');
  const anchors=await frame.evaluate(coursePortalSnapshot,{expected:new URL(before).origin,entryOrigin:origin});
  if(anchors==='FRAME_ORIGIN' || anchors==='LINK_LIMIT' || anchors==='FRAME_CHANGED')return refuse(anchors);
  if(!Array.isArray(anchors) || !anchors.length)return refuse('NO_ANCHORS');
  const matches=anchors.filter(([href])=>typeof href==='string' &&
    crypto.createHash('sha256').update(href,'utf8').digest('hex')===digest);
  if(!matches.length)return refuse(anchors.some(([href])=>courseEntry(href,'teacher'))?'DIGEST':'NO_TEMPLATE');
  if(!matches.every(([href])=>courseEntry(href,'teacher')))return refuse('ENTRY_TEMPLATE');
  const candidates=matches.filter(m=>m[1]!=='HIDDEN');
  if(matches.length>1 && !matches.every(m=>m[4]==='ONE_CARD')){
    const error=courseLinkRefusal(phase+'_DUPLICATE');
    error.card_shape=matches[0][4];
    error.card_common=matches[0][5];
    error.card_gate=matches[0][6];
    error.card_audit=matches[0][7];
    error.card_structure=matches[0][8];
    error.anchor_counts=['VISIBLE','HIDDEN','UNCERTAIN'].map(kind=>{
      const count=matches.filter(m=>m[1]===kind).length;
      return count===0?'ZERO':count===1?'ONE':'MANY';
    });
    throw error;
  }
  if(!candidates.length || candidates.some(m=>m[1]!=='VISIBLE'))return refuse('LINK_HIDDEN');
  if(candidates[0][2])return refuse('LINK_CONTEXT');
  if(candidates[0][3])return refuse('DOWNLOAD');
  if(candidates[0][4]!=='ONE_CARD'){
    const error=courseLinkRefusal(phase+'_CARD');
    error.card_shape=candidates[0][4];
    error.card_common=candidates[0][5];
    error.card_gate=candidates[0][6];
    error.card_audit=candidates[0][7];
    error.card_structure=candidates[0][8];
    throw error;
  }
  if(source.url()!==outer || frame.url()!==before ||
      !courseProofFrames([source],family,origin).includes(frame))return refuse('FRAME_CHANGED');
  if(await session(context,source)!==identity)return refuse('SESSION_CHANGED');
  return {source,frame,identity,href:candidates[0][0]};

}
// Passive diagnostics for a refused native teacher redirect. No route here
// authorizes navigation or fetches a missing script, document or resource.
async function courseSourceProof(pages,context,entry,target,shape,sessionId) {
  if (!shape?.directHop || !shape.moocCourseMatch || !shape.sameOrigin || !shape.optionsAligned ||
      shape.cpi!=='match' || shape.teacherTemplate!=='EXACT') return;
  const query=new URL(target).searchParams,pairs=[...query],family=familyOf(entry.href);
  if (pairs.length!==10 || new Set(pairs.map(([key])=>key.toLowerCase())).size!==10 ||
      !['moocId','clazzid','edit','v','cpi','pageHeader',null,null,null,'perspectiveType'].every((k,i)=>!k || pairs[i][0]===k) ||
      !pairs.slice(6,9).every(([key,value])=>/^[A-Za-z_][A-Za-z_0-9]{0,39}$/.test(key) && /^\d$/.test(value))) return;
  const frames=courseProofFrames(pages,family,entry.origin);
  const proof={frame:'ABSENT',card:false,archive:false,selected:false,panel:false,script:false,slots:[]};
  shape.sourceProof=proof;
  if (frames.length!==1) { if(frames.length) proof.frame='AMBIGUOUS'; return; }
  const frame=frames[0],page=frame.page(),before=frame.url(),frameOrigin=new URL(before).origin;
  if (await session(context,page)!==sessionId || !await (await frame.frameElement()).isVisible()) return;
  const local=await frame.evaluate(coursePortalSnapshot,{href:entry.href,expected:frameOrigin,entryOrigin:entry.origin});
  if(local.frame!=='UNIQUE'){proof.frame=local.frame;return;}
  const official=new Set(local.scripts.filter(raw=>{
    try {
      const u=new URL(raw);
      return u.origin===frameOrigin && !u.username && !u.password && !u.hash &&
        /^\/[a-zA-Z0-9_./-]+\.js$/.test(u.pathname) && (!u.search || /^\?v=[a-zA-Z0-9_.-]{1,32}$/.test(u.search));
    } catch {return false;}
  }));
  const sources=local.inline,inlineCount=sources.length;
  if (official.size) {
    const client=await context.newCDPSession(page);
    try {
      const tree=(await client.send('Page.getFrameTree')).frameTree;
      const owners=[];
      function walk(node){if(node.frame.url===before) owners.push(node.frame.id);for(const child of node.childFrames||[])walk(child);}
      walk(tree);
      const worlds=new Set(),loaded=[];
      client.on('Runtime.executionContextCreated',({context:c})=>{
        if(owners.length===1 && c.auxData?.frameId===owners[0] && c.auxData.isDefault && c.origin===frameOrigin) worlds.add(c.id);
      });
      client.on('Debugger.scriptParsed',e=>{
        if(worlds.has(e.executionContextId) && !e.hasSourceURL && official.has(e.url) && e.length>0 && e.length<=512000 &&
            loaded.length<12) loaded.push(e.scriptId);
      });
      await client.send('Runtime.enable');
      await client.send('Debugger.enable');
      for (const scriptId of loaded) {
        const result=await client.send('Debugger.getScriptSource',{scriptId});
        if (result.scriptSource && result.scriptSource.length<=512000) { sources.push(result.scriptSource); proof.script=true; }
      }
    } finally {await client.detach().catch(()=>{});}
  }
  if (frame.url()!==before || !courseProofFrames([page],family,entry.origin).includes(frame) ||
      await session(context,page)!==sessionId) return;
  if(shape.shellEvidence){
    const name=pairs[6][0],collect=set=>[...new Set(set.flatMap(body=>shellScriptContext(name,body)))].sort();
    shape.shellSources={frame:local.frame==='UNIQUE',selected:!!local.selected,card:!!local.card,
      same_origin_script:proof.script,inline:collect(sources.slice(0,inlineCount)),loaded:collect(sources.slice(inlineCount))};
  }
  if(shape.shellMode)shape.labels=local.names;
  Object.assign(proof,{frame:'UNIQUE',card:local.card,archive:local.archive,selected:local.selected,panel:local.panel});
  proof.slots=pairs.slice(6,9).map(([name,value])=>{
    const controls=local.controls.filter(([key])=>key===name);
    const hits=sources.filter(source=>source.includes(name));
    const escaped=name.replace(/\$/g,'\\$');
    const match=re=>hits.some(source=>re.test(source));
    const flags=[];
    if(controls.length===1 && controls[0][1]===value) flags.push(controls[0][2]?'HIDDEN':'CONTROL');
    if(hits.length) flags.push('TEXT');
    if(match(new RegExp(String.raw`(?:get|getAll|getParameter|getQueryString)\s*\(\s*['"]${escaped}['"]\s*\)`))) flags.push('READ');
    if(match(new RegExp(String.raw`[?&]${escaped}=`))) flags.push('QUERY');
    if(match(new RegExp(String.raw`(?:^|[^?&a-zA-Z_0-9$])${escaped}\s*[:=](?!=)`))) flags.push('ASSIGN');
    if(match(new RegExp(String.raw`(?:post\s*\(|\.submit\s*\(|\.send\s*\(|method\s*:\s*['"]post['"])[^;{}]{0,180}\b${escaped}\b`,'i'))) flags.push('WRITE_NEAR');
    if(/save|submit|delete|update|remove|publish|send|insert|commit|write|drop|grant|change|logout|action|redirect|callback|returnurl/i.test(name)) flags.push('ACTION');
    if(/token|auth|cookie|ticket|password|session|signature|secret|nonce|credential/i.test(name)) flags.push('SECRET');
    return flags;
  });
}

function validateBrowse(role, args) {
  if(Object.hasOwn(args,'assignment_menu_replay') && (args.assignment_menu_replay!==true || args.assignment_menu_probe!==true))
    throw new BridgeError('UNSUPPORTED_URL','Replay requires an explicit bound assignment menu probe');
  if(Object.hasOwn(args,'assignment_menu_read') && (args.assignment_menu_read!==true || args.assignment_menu_replay!==true))
    throw new BridgeError('UNSUPPORTED_URL','List read requires bound menu replay');
  if(Object.hasOwn(args,'assignment_menu_probe') && (role!=='teacher' || args.assignment_menu_probe!==true ||
     args.course_shell_only!==true || !Object.hasOwn(args,'course_link_digest')))
    throw new BridgeError('UNSUPPORTED_URL','The assignment menu probe requires a verified read-only teacher shell');
  if(Object.hasOwn(args,'course_shell_only') && (!Object.hasOwn(args,'course_link_digest') || args.course_shell_only!==true))
    throw new BridgeError('UNSUPPORTED_URL','A read-only shell requires a bound native teacher link');
  if (Object.hasOwn(args,'course_link_digest')) {
    if (role!=='teacher' || args.new_page!==true || Object.keys(args).length!==3+Number(args.course_shell_only===true)+Number(args.assignment_menu_probe===true)+Number(args.assignment_menu_replay===true)+Number(args.assignment_menu_read===true) ||
        typeof args.page_id!=='string' || !/^[A-Za-z0-9_-]{8,128}$/.test(args.page_id) ||
        typeof args.course_link_digest!=='string' || !/^[a-f0-9]{64}$/.test(args.course_link_digest)) {
      throw new BridgeError('UNSUPPORTED_URL','Specify a teacher portal page ID and an observed native link digest only');
    }
    return;
  }
  if (['assignment_class_filter','review_readonly','review_dynamic_readonly','review_class_readonly','review_class_option_readonly','review_roster_readonly','review_native_answer','review_native_grade'].includes(args.view) || Object.hasOwn(args,'course_name')) {
    const fields=['view','page_id','assignment_list_id','assignment_id','assignment_title','class_name','course_name'];
    if (['review_native_answer','review_native_grade'].includes(args.view) && !Object.hasOwn(args,'read_only_row')) {
      throw new BridgeError('ASSIGNMENT_SELECTION_REQUIRED','Select one exact pending roster row');
    }
    if (['review_roster_readonly','review_native_answer','review_native_grade'].includes(args.view) && Object.hasOwn(args,'read_only_row')) {
      if (!/^[a-f0-9]{64}$/.test(args.read_only_row)) throw new BridgeError('ASSIGNMENT_SELECTION_REQUIRED','Use the exact pending row from this scoped roster');
      fields.push('read_only_row');
    }
    if (Object.hasOwn(args,'correction_of')) {
      if(args.view!=='review_native_grade' || args.roster_filter!=='graded' || typeof args.correction_of!=='string' || !/^[a-f0-9]{64}$/.test(args.correction_of))
        throw reviewSelectionRefusal('CORRECTION_SOURCE');
      fields.push('correction_of');
    }
    if (Object.hasOwn(args,'roster_filter')) {
      if ((!args.correction_of && args.view!=='review_roster_readonly') || args.roster_filter!=='graded')
        throw new BridgeError('ASSIGNMENT_SELECTION_REQUIRED','Only the provider graded status is available for read-only inspection');
      fields.push('roster_filter');
    }
    const rosterOnly=Object.hasOwn(args,'roster_only');
    if (rosterOnly && (args.view!=='review_roster_readonly' || args.roster_only!==true || Object.hasOwn(args,'read_only_row')))
      throw reviewSelectionRefusal('SELECTION_FIELDS');
    const paged=['review_roster_readonly','review_native_answer','review_native_grade'].includes(args.view) && Object.hasOwn(args,'roster_page');
    if (paged && (!Number.isInteger(args.roster_page) || args.roster_page<1 || args.roster_page>1000))
      throw new BridgeError('ASSIGNMENT_SELECTION_REQUIRED','Use a declared positive native roster page');
    if (role!=='teacher' || !['assignment_class_filter','review_readonly','review_dynamic_readonly','review_class_readonly','review_class_option_readonly','review_roster_readonly','review_native_answer','review_native_grade'].includes(args.view) || Object.keys(args).length!==fields.length+Number(paged)+Number(rosterOnly) ||
        !fields.every(key=>typeof args[key]==='string' && args[key].trim()===args[key] && args[key] && args[key].length<=240)) {
      throw reviewSelectionRefusal('SELECTION_FIELDS');
    }
    return;
  }
  if (Object.hasOwn(args,'new_page') && (args.new_page!==true || !['teacher','student'].includes(role) ||
      Object.keys(args).some(key=>!['new_page','url'].includes(key)) || !courseEntry(args.url,role))) {
    throw new BridgeError('UNSUPPORTED_URL','A new background course page accepts only its observed read link');
  }
  if (Object.hasOwn(args,'view') && (typeof args.view !== 'string' || !Object.hasOwn(navigationLabels,args.view) || (role === 'student' && ['taught_courses','classes','submissions','assignment_page'].includes(args.view)))) {
    throw new BridgeError('UNSUPPORTED_VIEW', 'Unsupported view for this role');
  }
  if (Object.hasOwn(args,'url') && (typeof args.url !== 'string' || !readURL(args.url))) throw new BridgeError('UNSUPPORTED_URL','Only recognized read-page HTTPS Chaoxing URLs are accepted');
  if (args.view==='assignment_page' || ['assignment_list_id','assignment_id','assignment_title','class_name','page_number'].some(k=>Object.hasOwn(args,k))) {
    const expected=['view','page_id','assignment_list_id',...(args.view==='assignment_page' ? ['page_number'] : ['assignment_id','assignment_title','class_name'])];
    if (role!=='teacher' || !['assignment_page','submissions'].includes(args.view) ||
        Object.keys(args).some(key=>!expected.includes(key)) || !expected.every(k=>k==='page_number' ?
          Number.isSafeInteger(args[k]) && args[k]>0 && args[k]<=10000 : typeof args[k]==='string' && args[k].trim())) {
      throw new BridgeError('ASSIGNMENT_SELECTION_REQUIRED','Use a bound list selection without a URL');
    }
  }
}
async function navigationPage(context, pages, request) {
  const args = request.args || {};
  if (request.operation === 'browse') validateBrowse(request.role,args);
  if (Object.hasOwn(args,'new_page')) {
    if (request.operation!=='browse' || request.browser_mode!=='background') {
      throw new BridgeError('PAGE_REQUIRED','An independent course read requires the background browser');
    }
    const bound=args.course_link_digest ? await boundCourseEntry(context,
      await readers.selectById(pages,args.page_id),args.course_link_digest,'SOURCE') : null;
    const account=readers.accountIdentity(await context.cookies(),familyOf(bound?.href||args.url));
    if (bound && bound.identity!==account.session)throw new BridgeError('COURSE_BINDING_CHANGED','Course portal identity changed');
    if (account.conflict) throw new BridgeError('SESSION_UID_CONFLICT','The requested site family has conflicting accounts');
    if (!account.session) throw new BridgeError('LOGIN_REQUIRED','The course site family has no shared authenticated account');
    try {
      const tab=await context.newPage();
      if (bound) boundCourseSources.set(tab,bound);
      if (request.role==='teacher') courseSourcePages.set(tab,bound?[bound.source]:pages.slice());
      return tab;
    }
    catch { throw new BridgeError('PAGE_RECOVERY_FAILED','Could not create an independent background course tab'); }
  }
  const selected = Object.hasOwn(args,'page_id') ? {page:await readers.selectById(pages,args.page_id),ambiguous:false} : await selectPage(pages,context);
  if (selected.ambiguous) throw new BridgeError('PAGE_SELECTION_REQUIRED','List owned pages and pass its page_id; no operation was dispatched');
  if (selected.page) {
    // A stale login tab in the other official family must not block an
    // authenticated, explicitly unbound course-list read in the background.
    if (request.browser_mode==='background'&&request.operation==='browse'&&args.view==='courses'&&!args.url&&!args.page_id&&
        !readURL(selected.page.url())&&familyOf(selected.page.url())!==await preferredFamily(context,selected.page,pages)) {
      return context.newPage();
    }
    return selected.page;
  }
  if (!readers.uidCookies(await context.cookies()).length) throw new BridgeError('LOGIN_REQUIRED','No shared Chaoxing session was detected');
  // Only an explicit read navigation has a destination on an empty browser.
  // Do not guess a page for inspect, resources, existing plans or a manual UI.
  if (request.browser_mode !== 'background' || request.operation !== 'browse' || !(args.url || args.view === 'courses')) {
    throw new BridgeError('PAGE_REQUIRED','No owned Chaoxing page; use list_courses or browse with a recognized URL in the background browser first');
  }
  try { return await context.newPage(); }
  catch { throw new BridgeError('PAGE_RECOVERY_FAILED','The shared background browser could not create a read page'); }
}
async function gotoReadPage(page, url) {
  let response;
  try { response = await page.goto(url, {waitUntil:'domcontentloaded'}); }
  catch (error) {
    if (loginPage(page)) throw new BridgeError('LOGIN_REQUIRED','Navigation requires authentication in the shared login window');
    if (error?.name === 'TimeoutError' || transientFrame(error)) throw error;
    throw new BridgeError('NAVIGATION_FAILED','The read-page navigation failed; login expiry is not assumed');
  }
  if (loginPage(page)) throw new BridgeError('LOGIN_REQUIRED','Navigation requires authentication in the shared login window');
  if (!allowed(page.url())) throw new BridgeError('NAVIGATION_TARGET_UNSUPPORTED','Navigation left the supported Chaoxing HTTPS pages');
  if (response && response.status() >= 400) throw new BridgeError('NAVIGATION_HTTP_ERROR','The provider rejected the requested read page');
}
// Read only the two known student row templates. Never execute a row handler,
// dispatch a click, or pass an arbitrary data attribute through as a URL.
function studentLinks(frameURL, rows) {
  const frame = new URL(frameURL), params = frame.searchParams, result = [];
  const host = 'mooc1.' + familyOf(frameURL);
  for (const row of rows) {
    if (!row.label) continue;
    if (frame.pathname === '/mooc2/work/list' && frame.hostname === host) {
      let target;
      try { target = new URL(row.data,frame); } catch { continue; }
      if (target.origin === frame.origin && readURL(target.href) && taskURL(target) &&
          ['courseId','classId','cpi'].every(key=>target.searchParams.get(key) === params.get(key))) {
        result.push({label:row.label,url:target.href});
      }
    } else if (frame.pathname === '/mooc2-ans/mycourse/studentcourse' &&
               frame.hostname === 'mooc2-ans.' + familyOf(frameURL)) {
      const match = /^toOld\(\s*'(\d{1,20})',\s*'(\d{1,20})',\s*'(\d{1,20})',\s*([01])\s*\)\s*;?$/.exec(row.handler);
      if (!match || row.origin !== 'https://'+host || !/^[a-f0-9]{32}$/i.test(row.enc || '') ||
          !/^\d{1,20}$/.test(row.cpi || '') || row.cpi !== params.get('cpi') ||
          match[1] !== params.get('courseid') || match[3] !== params.get('clazzid')) continue;
      // Use the actual fixed study destination, never a caller-controlled transfer redirect.
      const target = new URL('/mycourse/studentstudy',row.origin);
      target.search = new URLSearchParams({chapterId:match[2],courseId:match[1],clazzid:match[3],
        cpi:row.cpi,enc:row.enc,mooc2:'1',hidetype:match[4],fanyaVersion:'0'});
      result.push({label:row.label,url:target.href});
    }
  }
  return result;
}
function teacherWorkList(page,frame) {
  return allowed(frame.url()) && familyOf(page.url()) === familyOf(frame.url()) &&
    /^\/mooc2-ans\/work\/list\/?$/.test(new URL(frame.url()).pathname);
}
// Template diagnostics only. Never return raw DOM, event code, attribute values,
// query values, form contents, assignment text or student data in this field.
function assignmentStructure(publicFields) {
  const visible = el => el.getClientRects().length && getComputedStyle(el).visibility === 'visible' &&
    (!el.checkVisibility || el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));
  const label = el => (el.innerText || '').trim();
  const names = values => [...values].filter(v => /^[a-zA-Z_][a-zA-Z_-]{0,45}$/.test(v)).slice(0,8);
  const node = el => {
    const info = {tag:el.localName, classes:names(el.classList), attributes:names(el.getAttributeNames())};
    const handler = el.getAttribute('onclick');
    if (handler) {
      const match = /^\s*(?:return\s+)?([a-zA-Z_][a-zA-Z_]{0,45})\s*\(([^()]*)\)\s*;?\s*$/.exec(handler);
      info.handler = match ? match[1] : 'compound';
      if (match) info.args = match[2].split(',').slice(0,12).map(arg => {
        const value=arg.trim();
        if (!value || value==='this') return value || 'empty';
        if (/^\d+$/.test(value)) return 'number';
        return /^(['"])\d+\1$/.test(value) ? 'quoted-number' : 'other';
      });
    }
    const href = el.getAttribute('href');
    if (href) {
      try {
        const url=new URL(href,location.href);
        const path=url.pathname.split('/').slice(0,9).map(s=>
          /^(?:mooc2-ans|work|library|list|review|view|mark|review-work|view-work)?$/i.test(s)?s:'*').join('/');
        info.link=url.origin===location.origin ? {path,keys:[...url.searchParams.keys()].filter(k=>publicFields.includes(k)).slice(0,8)} : 'other';
      } catch { info.link='invalid'; }
    }
    return info;
  };
  // Indices join a control to its visible siblings/ancestors without a reusable selector.
  const elements = new Map();
  function describe(el) {
    if (!elements.has(el)) elements.set(el,{index:elements.size,...node(el)});
    return elements.get(el);
  }
  function path(el) {
    const chain=[];
    for (let p=el; p && p!==document.body && chain.length<8; p=p.parentElement) {
      const current=describe(p);
      chain.push(current.index);
      current.children=[...p.children].filter(visible).slice(0,12).map(child=>describe(child).index);
      if (p.children.length>12) break;
    }
    return chain;
  }
  const targets = [...document.querySelectorAll('body *')].filter(el => {
    if (el.children.length>24 || !visible(el) || !/^(批阅|全部班级|下一页|上一页|[0-9]{1,3})$/.test(label(el))) return false;
    return ![...el.children].some(child=>visible(child)&&label(child)===label(el));
  });
  const reviews = targets.filter(el=>label(el)==='批阅');
  const pager = targets.filter(el=>/^[0-9]{1,3}$/.test(label(el)) &&
    el.parentElement && [...el.parentElement.children].filter(c=>visible(c)&&/^\d+$/.test(label(c))).length>=2);
  const result={visible_review_count:reviews.length,review:reviews.slice(0,1).map(path),
    filters:targets.filter(el=>label(el)==='全部班级').slice(0,1).map(path),
    page_candidates:pager.slice(-2).map(path),next:targets.filter(el=>label(el)==='下一页').slice(0,1).map(path)};
  return JSON.stringify({...result,nodes:[...elements.values()]});
}
function readAssignmentDOM() {
  // Only the two public list filters below may be compared to a hidden input.
  // No unknown control value/identifier or script source is transported.
  const scope=new URL(location.href);
  const knownFilters=new Set(['topicid','perspectiveType']);
  const hidden=new Map(),localLinks=new Set(),localForms=new Set(),declarations=new Set();
  function listResource(raw) {
    try {
      const u=new URL(raw,location.href);
      if (u.origin!==scope.origin || u.username || u.password || u.hash ||
          !['/mooc2-ans/work/list','/mooc2-ans/work/library/view-work'].includes(u.pathname)) return null;
      if (!['courseid','cpi'].every(k=>scope.searchParams.getAll(k).length===1 && !!scope.searchParams.get(k) &&
          u.searchParams.getAll(k).length===1 && u.searchParams.get(k)===scope.searchParams.get(k))) return null;
      return u;
    } catch { return null; }
  }
  // Compare fixed native list/preview templates only. Never navigate, request a
  // resource, execute scripts or treat the occurrence of a name as permission.
  for (const a of [...document.querySelectorAll('a[href]')].slice(0,500)) {
    if (a.matches('[onclick],.piyueBtn') || !/^(?:作业列表|全部作业|查看作业|预览作业|预览)$/.test(a.innerText.trim())) continue;
    const link=listResource(a.href);
    if (link) for (const key of link.searchParams.keys()) localLinks.add(key);
  }
  for (const form of [...document.forms].slice(0,32)) {
    if (form.method!=='get' || form.hasAttribute('onsubmit') || !listResource(form.action)) continue;
    for (const el of form.elements) {
      if (el.name && ['SELECT','INPUT'].includes(el.tagName)) localForms.add(el.name);
    }
  }
  for (const script of [...document.querySelectorAll('head > script:not([src]),body > script:not([src])')].slice(0,24)) {
    if (!['','text/javascript','application/javascript','module'].includes(script.type)) continue;
    const code=script.textContent||'';
    if (code.length>131072) continue;
    // A literal declaration is a lexical hint, not a claim about script effects.
    for (const match of code.matchAll(/(?:^|[;{}\n])\s*(?:var|let|const)\s+([A-Za-z]{11})\s*(?:=|;)/g)) declarations.add(match[1]);
  }
  const controls=new Map();
  for (const el of document.querySelectorAll('input,select')) {
    const kind=el.tagName==='SELECT' ? 'select' :
      ['hidden','checkbox','radio','search','text'].includes(el.type) ? el.type : 'other';
    for (const name of [el.name,el.id]) {
      if (!name) continue;
      controls.set(name,controls.has(name) && controls.get(name)!==kind ? 'mixed' : kind);
    }
    if (kind==='hidden') {
      for (const name of new Set([el.name,el.id])) {
        if (knownFilters.has(name)) hidden.set(name,hidden.has(name) ? null : el);
      }
    }
  }
  const controlSlots=[],extraSlots=[];
  const visible=el=>el.getClientRects().length && getComputedStyle(el).visibility==='visible' &&
    (!el.checkVisibility || el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));
  const rows=[],stages={identified:0,visible:0,content:0,any_review:0,last_div_review:0,unique_review:0,
    exact_label:0,title_and_classes:0};
  for (const row of document.querySelectorAll('ul > li[id]')) {
    stages.identified++;
    if (!visible(row)) continue;
    stages.visible++;
    if (!row.querySelector(':scope > div.list_li_content')) continue;
    stages.content++;
    if ([...row.querySelectorAll('a.jb_btn.piyueBtn[href]')].some(visible)) stages.any_review++;
    const links=[...row.querySelectorAll(':scope > div:last-child > a.jb_btn.piyueBtn[href]')].filter(visible);
    if (links.length) stages.last_div_review++;
    if (links.length!==1) continue;
    stages.unique_review++;
    if (links[0].innerText.trim()!=='批阅') continue;
    stages.exact_label++;
    const lines=(row.innerText||'').split(/\r?\n/);
    const titleLine=lines.findIndex(line=>line.trim());
    const classLine=lines.findIndex((line,index)=>index>titleLine && line.trim());
    const title=lines[titleLine]?.trim(),classes=lines[classLine]?.trim();
    if (!title || !classes) continue;
    // Never borrow a number from the title, class, adjacent row or a second
    // counter. Retain the native line breaks for the bounded label match.
    const detail=lines.slice(classLine+1).join('\n');
    const counters=[...detail.matchAll(/(?:^|\s)(\d{1,6})\s{0,8}待批(?:阅|改)?(?=\s|$)/g)];
    const pending=counters.length===1 ? Number(counters[0][1]) : 'unknown';
    stages.title_and_classes++;
    const matched=[],signals=[];
    try {
      let slot=0;
      const parameters=new URL(links[0].href).searchParams;
      for (const [name,value] of parameters) {
        if (controls.has(name)) matched.push([slot,controls.get(name)]);
        if (knownFilters.has(name)) {
          const input=hidden.get(name);
          const status=!hidden.has(name) ? 'absent' : !input ? 'duplicate' :
            !/^\d{1,20}$/.test(value) || !/^\d{1,20}$/.test(input.value) ? 'unsupported' :
            input.value===value ? 'match' : 'different';
          signals.push([slot,status]);
        } else if (/^[A-Za-z]{11}$/.test(name)) {
          signals.push([slot,localLinks.has(name),localForms.has(name),declarations.has(name)]);
        }
        slot++;
      }
    } catch { /* The normal URL validator rejects invalid links. */ }
    controlSlots.push(matched);
    extraSlots.push(signals);
    const anchor=links[0];
    // Only count fixed conditions. No attributes or provider text are exposed.
    if (anchor.tagName!=='A' || !anchor.hasAttribute('href')) stages.bad_anchor=(stages.bad_anchor||0)+1;
    if (anchor.matches('[download],[disabled],[aria-disabled="true"],[ping]')) stages.inactive_link=(stages.inactive_link||0)+1;
    if (anchor.closest('form')) stages.inside_form=(stages.inside_form||0)+1;
    if (anchor.closest('[contenteditable="true"]')) stages.inside_editor=(stages.inside_editor||0)+1;
    if (anchor.querySelector('button,input,form,a[href]')) stages.nested_controls=(stages.nested_controls||0)+1;
    if (row.querySelectorAll('a.jb_btn.piyueBtn[href]').length!==1) stages.multiple_native_links=(stages.multiple_native_links||0)+1;
    const native=anchor.tagName==='A' && anchor.hasAttribute('href') && !anchor.matches('[download],[disabled],[aria-disabled="true"],[ping]') &&
      !anchor.closest('form,[contenteditable="true"]') && !anchor.querySelector('button,input,form,a[href]') &&
      row.querySelectorAll('a.jb_btn.piyueBtn[href]').length===1;
    rows.push({title,classes:classes.split(/[,，、]/).map(v=>v.trim()).filter(Boolean),href:anchor.href,pending,native});
  }
  const pagers=[...document.querySelectorAll('div.pageDiv > ul')].filter(visible);
  const items=pagers.length===1 ? [...pagers[0].children].filter(el=>el.tagName==='LI' && visible(el)) : [];
  const active=items.filter(el=>el.classList.contains('xl-active'));
  const enabled=items.filter(el=>!el.matches('.xl-disabled,[disabled],[aria-disabled="true"],[onclick],:has(a[href],button,input,[onclick])'));
  const number=el=>/^[1-9]\d{0,3}$/.test(el?.innerText.trim()) ? Number(el.innerText.trim()) : null;
  const current=active.length===1 ? number(active[0]) : null;
  const pages=enabled.map(number).filter(n=>n && n!==current);
  if (current && !pages.includes(current+1) && enabled.filter(el=>el.matches('.xl-nextPage')).length===1) pages.push(current+1);
  // A teacher list can contain a page with no native rows and no explicit
  // empty-state message. This is never evidence of zero pending submissions.
  const shell=(document.body?.innerText||'').slice(0,12000);
  const pagerOnly=!!current && pages.length>0 && document.readyState==='complete' && !stages.identified &&
    !document.querySelector('div.list_li_content,a.jb_btn.piyueBtn,[aria-busy="true"],input[type="password"]') &&
    ![...document.querySelectorAll('.loading,.loadingDiv,[role="progressbar"]')].some(visible) &&
    shell.includes('回收站') && /筛选|设置/.test(shell) && !/加载中|请稍候|登录|无权限|访问异常|请求失败/.test(shell);
  // No DOM text, CSS selectors, resource URLs or query names in the public
  // report. A floated child can be visible even when its parent has no area.
  const geometry=el=>{
    const box=el.getBoundingClientRect(),style=getComputedStyle(el);
    return {width:Math.round(box.width),height:Math.round(box.height),positive_area:box.width>0 && box.height>0,
      display:['none','contents','inline','block','inline-block','list-item','flex','grid'].includes(style.display)?style.display:'other',
      visible:visible(el),hidden:style.visibility!=='visible',transparent:Number(style.opacity)===0};
  };
  const pagerLayout=[...document.querySelectorAll('div.pageDiv > ul')].slice(0,3).map(ul=>({
    container:geometry(ul.parentElement),list:geometry(ul),
    controls:[...ul.children].filter(el=>el.tagName==='LI').slice(0,16).map(el=>({
      ...geometry(el),active:el.classList.contains('xl-active'),next:el.classList.contains('xl-nextPage'),
      numeric:!!number(el),disabled:el.matches('.xl-disabled,[disabled],[aria-disabled="true"]')
    }))
  }));
  const assets=[...document.querySelectorAll('link[rel~="stylesheet"][href],script[src]')].slice(0,128).map(el=>{
    if (el.tagName==='SCRIPT') return {type:'script',url:el.src};
    let state='no_sheet';
    try { if (el.sheet) state=el.sheet.cssRules.length ? 'has_rules' : 'empty_rules'; }
    catch { state='opaque_sheet'; }
    return {type:'stylesheet',url:el.href,state};
  });
  return JSON.stringify({source:location.href,rows,current,pages:current ? [...new Set(pages)] : [],stages,controlSlots,extraSlots,pagerLayout,assets,pagerOnly});
}
const reviewKeys=['courseid','clazzid','id','cpi','evaluation','from','v','prePageNum'];
// Diagnostic labels only. Never merge these names into the navigation keys.
const publicReviewFields=[...reviewKeys,'key','courseId','clazzId','classId','workId','answerId','enc','t','pageHeader','hideHead','perspectiveType','newMooc',
  'recycle','pid','status','pages','size','selectClassid','search','topicid','openc','ut','userId','enc2'];
function reviewValueShape(value) {
  if (!value) return 'empty';
  if (value.length>256) return 'over_limit';
  if (/^\d+$/.test(value)) return 'digits';
  if (/^-\d+$/.test(value)) return 'negative';
  if (/^(?:true|false)$/i.test(value)) return 'boolean_text';
  if (/^[a-zA-Z0-9_.~-]+$/.test(value)) return 'safe_text';
  return 'unsupported';
}
function countExtraFields(params,diagnostics,source,outer,slots,extraSlots) {
  const counts=new Map();
  const controlNames=new Map(),positions=new Map(slots);
  const signals=new Map(extraSlots.map(([index,...values])=>[index,values])),observed=new Map();
  let index=0;
  for (const name of params.keys()) {
    if (signals.has(index)) observed.set(name,signals.get(index));
    if (positions.has(index)) controlNames.set(name,positions.get(index));
    index++;
    if (!reviewKeys.includes(name)) counts.set(name,(counts.get(name)||0)+1);
  }
  if (counts.size) diagnostics.links.extra_keys++;
  for (const [name,repetitions] of counts) {
    const key=publicReviewFields.includes(name) ? name : '?';
    let form='other';
    if (!name) form='empty';
    else if (/^\d+$/.test(name)) form='digits';
    else if (/^[A-Za-z]+$/.test(name)) form='letters';
    else if (/^[A-Za-z0-9]+$/.test(name)) form='alphanumeric';
    else if (/^[-_.]+$/.test(name)) form='separators';
    else if (/^[A-Za-z0-9_.-]+$/.test(name)) form='identifier';
    else if (/[^\x00-\x7f]/.test(name)) form='non_ascii';
    let bucket=diagnostics.extra_key_shapes.find(b=>b.key===key && b.form===form &&
      b.length===name.length && b.repetitions===repetitions);
    if (bucket) bucket.groups++;
    else if (diagnostics.extra_key_shapes.length<16) {
      bucket={key,form,length:name.length,repetitions,groups:1};
      diagnostics.extra_key_shapes.push(bucket);
    } else {
      diagnostics.extra_key_groups_omitted++;
      continue;
    }
    for (const [origin,set] of [['frame_query',source.searchParams],['outer_query',outer.searchParams],['control',controlNames]]) {
      if (!name || !set.has(name)) continue;
      const sources=bucket.sources ||= {};
      sources[origin]=(sources[origin]||0)+1;
    }
    // Group by existing redacted shape. Values, control names and unrecognized
    // labels never leave this read; no diagnostic can qualify a review target.
    const valueForm=repetitions>1 ? 'duplicate' : reviewValueShape(params.get(name));
    const values=bucket.value_forms ||= {};
    values[valueForm]=(values[valueForm]||0)+1;
    const control=controlNames.get(name);
    if (['hidden','checkbox','radio','select','search','text','other','mixed'].includes(control)) {
      const kinds=bucket.control_types ||= {};
      kinds[control]=(kinds[control]||0)+1;
    }
    const signal=observed.get(name);
    if (['topicid','perspectiveType'].includes(key)) {
      const counts=bucket.bindings ||= {};
      for (const [location,query] of [['frame',source.searchParams],['outer',outer.searchParams],['hidden',null]]) {
        const values=query?.getAll(name);
        const state=repetitions!==1 ? 'duplicate' : !query ? signal?.[0] :
          !values.length ? 'absent' : values.length>1 ? 'duplicate' :
          !/^\d{1,20}$/.test(values[0]) || !/^\d{1,20}$/.test(params.get(name)) ? 'unsupported' :
          values[0]===params.get(name) ? 'match' : 'different';
        if (!['absent','duplicate','unsupported','match','different'].includes(state)) continue;
        const group=counts[location] ||= {};
        group[state]=(group[state]||0)+1;
      }
    } else if (key==='?' && form==='letters' && name.length===11) {
      const hints=bucket.local_hints ||= {native_link:0,get_form:0,inline_declaration:0};
      for (const [index,label] of ['native_link','get_form','inline_declaration'].entries()) {
        if (signal?.[index]===true) hints[label]++;
      }
    }
  }
}
function classifyAssignmentLink(source,outer,href,diagnostics,slots,extraSlots) {
  let url;
  try { url=new URL(href); } catch { return null; }
  const params=url.searchParams;
  const complete=reviewKeys.every(key=>params.getAll(key).length===1);
  // A zero class is a native list scope, never the identity of a grade target.
  const exact=complete && params.size===reviewKeys.length && /^[1-9]\d{0,19}$/.test(params.get('clazzid'));
  const checks={parsed:true,official:allowed(href),same_origin:url.origin===source.origin,
    review_path:url.pathname==='/mooc2-ans/work/mark',no_fragment:!url.hash,
    id_present:!!params.get('id'),supported_values:reviewKeys.every(key=>/^[a-zA-Z0-9_.~-]{0,256}$/.test(params.get(key)??'')),
    course_alias:source.searchParams.getAll('courseId').every(v=>v===params.get('courseid'))};
  for (const [name,scope] of [['frame',source],['outer',outer]]) {
    for (const key of ['courseid','cpi']) {
      const values=scope.searchParams.getAll(key);
      const status=!values.length ? 'absent' : values.length>1 ? 'duplicate' :
        !params.get(key) ? 'empty_link' : values[0]===params.get(key) ? 'match' : 'different';
      const label=name+'_'+key;
      checks[label]=status==='match';
      if (diagnostics) {
        const counts=diagnostics.bindings[label] ||= {};
        counts[status]=(counts[status]||0)+1;
      }
    }
  }
  if (diagnostics) {
    for (const [key,pass] of Object.entries(checks)) diagnostics.links[key]=(diagnostics.links[key]||0)+Number(pass);
    diagnostics.links.exact_keys=(diagnostics.links.exact_keys||0)+Number(exact);
    countExtraFields(params,diagnostics,source,outer,slots,extraSlots);
    for (const key of reviewKeys) {
      const all=params.getAll(key),value=all[0];
      const kind=!all.length ? 'missing' : all.length>1 ? 'duplicate' : !value ? 'empty' :
        value.length>256 ? 'over_limit' : /^\d+$/.test(value) ? 'digits' : /^-\d+$/.test(value) ? 'negative' :
        /^[a-zA-Z0-9_.~-]+$/.test(value) ? 'safe_text' : 'unsupported';
      const counts=diagnostics.value_shapes[key] ||= {};
      counts[kind]=(counts[kind]||0)+1;
    }
  }
  if (!complete || outer.origin!==source.origin || outer.pathname!=='/mooc2-ans/mycourse/tch' ||
      !Object.values(checks).every(Boolean)) return null;
  return {exact,key:[params.get('id'),params.get('clazzid')]};
}
function assignmentLink(source,outer,href) {
  return classifyAssignmentLink(source,outer,href)?.exact===true;
}
// The native class picker also has a document-only list GET. Its six
// fields are exact. Never synthesise the omitted outer class or defaults.
function compactClassList(params) {
  return params.size===6 && ['courseid','selectClassid','cpi','status','v','topicid'].every(k=>
    params.getAll(k).length===1 && (/^(?:courseid|selectClassid|cpi)$/.test(k) ?
      /^[1-9]\d{0,19}$/.test(params.get(k)) : /^-?\d{1,20}$/.test(params.get(k))));
}
function compactClassRequest(r,source,q,menu) {
  if (r.resourceType()!=='document' || !compactClassList(q)) return false;
  const facts=menu?.facts,src=source.searchParams;
  if (!facts || facts.numeric.length!==1 || facts.numeric[0]!==q.get('selectClassid') ||
      menu.items.length!==1 || menu.items[0][0]?.tag!=='LI' || menu.items[0][0]?.handler!=='CLASS' ||
      menu.items[0][0]?.title!=='TARGET' || menu.items[0][0]?.label!=='TARGET') return false;
  return ['courseid','cpi','status','v','topicid'].every(k=>{
    const controls=facts.fields.filter(([name,id])=>name===k || id===k);
    return src.getAll(k).length===1 && src.get(k)===q.get(k) &&
      controls.length>0 && controls.every(([, ,value])=>value===q.get(k));
  });
}
// The observed template is evidence for one isolated GET, never a normal
// selection, readURL destination, persisted grading snapshot or URL builder.
// Capture this one signed, authenticated initial menu frame only. A
// lookalike template arriving through another page does not inherit it.
// The browser service launches a fresh bridge per call. Keep only a
// generation-scoped hash of both browser-assigned document loaders and their
// exact tab, owner, source and shell. A reload, clone or account change fails.
// Replay provider controls in an anonymous, offline context. Only scripts
// declared by this exact inert list and fetched as anonymous assets are
// fulfilled. Nothing this replica requests is ever forwarded.
async function teacherListControl(page,frame,source,action={}){
  const browser=page.context().browser(),origin=source.origin;
  const report={stage:'TEMPLATE',declared:0,eligible:0,loaded:0,errors:0,events:0,closed:false};
  const result={report};
  const dom=await frame.evaluate(()=>{
    const copy=document.documentElement.cloneNode(true);
    for(const node of copy.querySelectorAll('iframe,object,embed,meta[http-equiv],link,audio,video,source'))node.remove();
    for(const node of copy.querySelectorAll('*')){
      const ui=node.closest('.banji_select_box');
      for(const attr of [...node.attributes])if(/^on/i.test(attr.name) && (!ui || attr.name!=='onclick'))node.removeAttribute(attr.name);
      if(node.tagName==='SCRIPT' && node.closest('li,table,template,[contenteditable]'))node.remove();
    }
    return {html:copy.outerHTML,
    assets:[...document.querySelectorAll('script[src]')].map(n=>n.src),inline:document.scripts.length,
    frames:document.querySelectorAll('iframe').length,base:!!document.querySelector('base,object,embed')};});
  if(!browser || dom.html.length>2097152 || dom.assets.length>30 || dom.inline>44 || dom.base)return result;
  const urls=[...new Set(dom.assets.filter(url=>reviewAssetPolicy(url,'script',origin)==='permitted'))];
  report.declared=dom.assets.length;report.eligible=urls.length;
  const scripts=new Map();
  let index=0,budget=3600000;
  const worker=async()=>{
    while(index<urls.length && budget>0){
      const url=urls[index++];
      const resource=await menuScriptBytes(browser,url).catch(()=>null);
      if(resource?.body && (budget-=Buffer.byteLength(resource.body))>=0)scripts.set(url,resource.body);
    }
  };
  await Promise.all(Array.from({length:Math.min(5,urls.length)},worker));
  report.loaded=scripts.size;
  if(budget<0)return result;
  const sandbox=await browser.newContext({serviceWorkers:'block',acceptDownloads:false,offline:true});
  try{
    const tab=await sandbox.newPage();
    let boot=false,live=false,tainted=false;
    const attempts=[];
    sandbox.on('page',other=>{if(other!==tab){tainted=true;other.close().catch(()=>{});}});
    tab.on('pageerror',error=>{
      report.errors=Math.min(50,report.errors+1);
      const code=({ReferenceError:'REFERENCE',TypeError:'TYPE',SyntaxError:'SYNTAX',
        SecurityError:'BLOCKED'})[error.name]||'OTHER';
      report.faults??={};
      report.faults[code]=(report.faults[code]||0)+1;
    });
    await sandbox.routeWebSocket('**/*',ws=>ws.close());
    await sandbox.route('**/*',async route=>{
      const r=route.request(),url=r.url(),kind=r.resourceType();
      if(!boot && url===source.href && r.method()==='GET' && r.isNavigationRequest() && r.frame()===tab.mainFrame()){
        boot=true;
        return route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html>'+dom.html,
          headers:{'Content-Security-Policy':"default-src 'none'; script-src 'self' 'unsafe-inline'; "+
            "style-src 'unsafe-inline'; connect-src 'self'; form-action 'none'; base-uri 'none'; worker-src 'none'; "+
            "sandbox allow-scripts allow-same-origin",'Referrer-Policy':'no-referrer','Cache-Control':'no-store','X-DNS-Prefetch-Control':'off'}});
      }
      if(!live && kind==='script' && r.method()==='GET' && scripts.has(url) && r.frame()===tab.mainFrame()){
        return route.fulfill({contentType:'text/javascript; charset=utf-8',body:scripts.get(url)});
      }
      if(live && ['document','xhr','fetch'].includes(kind)){
        if(attempts.length || r.method()!=='GET' || r.postData() || r.redirectedFrom() ||
           r.frame()!==tab.mainFrame())tainted=true;
        if(!attempts.length)attempts.push({url,kind});
        report.events=Math.min(20,report.events+1);
        if(kind==='document')return route.fulfill({status:204,headers:{'Cache-Control':'no-store'}});
      }
      return route.abort();
    });
    await tab.goto(source.href,{waitUntil:'domcontentloaded',timeout:4000});
    await tab.waitForTimeout(330);
    if(!boot || tainted || tab.url()!==source.href || sandbox.pages().length!==1)return result;
    const native=readers.frameData(await tab.evaluate(readAssignmentDOM),v=>Array.isArray(v.rows)&&Array.isArray(v.pages));
    const original=readers.frameData(await frame.evaluate(readAssignmentDOM),v=>Array.isArray(v.rows));
    if(hash(native.rows)!==hash(original.rows) || native.source!==original.source){report.stage='ROWS';return result;}
    const n=native.current;
    if(!Number.isSafeInteger(n) || n<1 || n>10000 ||
       n!==Number(source.searchParams.get('pages')||'1')){report.stage='PAGER';return result;}
    result.pager={current:n,pages:native.pages};
    report.stage='READY';
    if(!action.group && !action.number)return result;
    let chosen;
    if(action.group){
      const inspect=phase=>tab.evaluate(assignmentClassMenu,{group:action.group,phase});
      const header=await inspect('open');
      if(!['OPENED','READY'].includes(header.reason)){report.stage='HEADER';return result;}
      await tab.waitForTimeout(300);
      chosen=await inspect('verify');
      // The provider uses a numeric custom LI attribute plus a native
      // callback taking this. Keep the original unique-option proof even
      // when there is no literal argument or recognised attribute spelling.
      const optionId=menu=>{
        const ids=menu?.facts?.numeric;
        if(menu?.reason!=='READY'||menu.header!=='ALL'||ids?.length!==1||
           !/^[1-9]\d{0,19}$/.test(ids[0]) || (menu.scope && menu.scope!==ids[0]) ||
           (action.scope!=='0' && ids[0]!==action.scope))return null;
        const node=menu.items.length===1 && menu.items[0][0];
        return node?.tag==='LI' && node.handler==='CLASS' && node.label==='TARGET' && node.title==='TARGET'?ids[0]:null;
      };
      const {scope,facts,...shapes}=chosen;
      report.option=shapes;
      report.option_id=scope?'EXPLICIT':facts?.numeric?.length===1?'UNIQUE_ATTR':facts?.numeric?.length?'MULTIPLE':'ABSENT';
      const id=optionId(chosen);
      if(!id){report.stage='OPTION';return result;}
      chosen.scope=id;
      live=true;
      const selected=await inspect('select').catch(()=>null);
      if(!selected || optionId(selected)!==id)tainted=true;
    }else{
      if(!native.pages.includes(action.number)){report.stage='PAGE';return result;}
      result.facts=await frame.evaluate(()=>{
        const keys=['courseid','clazzid','cpi','recycle','pid','status','size','selectClassid','search','v','topicid','perspectiveType'];
        const inputs=[...document.querySelectorAll('input[type=hidden],input[type=text],input[type=search]')]
          .filter(el=>!el.closest('li,table'));
        if(inputs.length>240)return null;
        // An invalid or duplicate named field is a conflict, never absence.
        // Match aliases in the original inert response, not in replayed JS.
        return keys.flatMap(k=>inputs.filter(n=>(n.name===k||n.id===k ||
          k==='size' && [n.name,n.id].some(a=>/^(?:pageSize|pageLength)$/i.test(a))) &&
          (n.type==='hidden'||k==='search')).map(n=>[k,/^-?\d{0,20}$/.test(n.value)?n.value:null]));
      });
      result.rowCount=original.rows.length;
      live=true;
      const clicked=await tab.evaluate(number=>{
        const shown=n=>n.getClientRects().length>0 && getComputedStyle(n).visibility==='visible' &&
          !n.matches('.xl-disabled,[disabled],[aria-disabled="true"],[onclick],:has(a[href],button,input,[onclick])');
        const items=[...document.querySelectorAll('div.pageDiv > ul > li')].filter(shown);
        const hit=items.filter(el=>el.innerText.trim()===String(number));
        const active=items.filter(el=>el.matches('.xl-active'));
        if(active.length!==1)return false;
        const controls=hit.length?hit:items.filter(el=>el.classList.contains('xl-nextPage') && Number(active[0].innerText.trim())+1===number);
        if(controls.length!==1 || controls[0].parentElement!==active[0].parentElement)return false;
        HTMLElement.prototype.click.call(controls[0]);return true;
      },action.number).catch(()=>false);
      if(!clicked)tainted=true;
    }
    await tab.waitForTimeout(340);
    if(tainted || attempts.length!==1 || report.events!==1 || sandbox.pages().length!==1 ||
       tab.url()!==source.href){report.stage='EVENT';return result;}
    const hit=attempts[0];
    result.href=hit.url;result.kind=hit.kind;result.menu=chosen;report.stage='OBSERVED';
    return result;
  }finally{
    await sandbox.close();
    report.closed=true;
  }
}

// Discrete rejection classes only. Never propagate the captured request,
// hidden values, class identifier, search text or arbitrary query names.
function pagerControlRefusal(observation,list,action){
  const raw=observation.href,from=list.source;
  let url;try{url=new URL(raw);}catch{return 'ADDRESS';}
  if(url.origin!==from.origin || url.pathname!==from.pathname || url.username || url.password || url.hash)return 'PATH';
  const q=url.searchParams;
  if([...q].some(([k])=>q.getAll(k).length!==1))return 'DUPLICATE';
  if(!['courseid','cpi'].every(k=>from.searchParams.has(k)&&from.searchParams.get(k)===q.get(k)))return 'COURSE';
  if(q.get('pages')!==String(action.number))return 'PAGE_NUMBER';
  if(q.get('selectClassid')!==(from.searchParams.get('selectClassid')||'0'))return 'PAGE_SCOPE';
  if(!['0',from.searchParams.get('clazzid')].includes(q.get('clazzid')))return 'FRAME_CLASS';
  const known=['courseid','clazzid','cpi','recycle','pid','status','pages','size','selectClassid','search','v','topicid','perspectiveType'];
  if(known.some(k=>!q.has(k))||q.size!==known.length)return 'TEMPLATE';
  if(q.get('search')!=='')return 'SEARCH';
  if(!/^[1-9]\d{0,2}$/.test(q.get('size'))||Number(q.get('size'))>100)return 'SIZE';
  if(!['pid','v','status','topicid','perspectiveType','recycle'].every(k=>/^-?\d{1,20}$/.test(q.get(k))))return 'TEMPLATE';
  for(const k of known){
    if(k==='pages')continue;
    if(from.searchParams.has(k)){
      if(from.searchParams.getAll(k).length!==1 || from.searchParams.get(k)!==q.get(k))return 'DRIFT';
      continue;
    }
    if(!Array.isArray(observation.facts))return 'TEMPLATE';
    const facts=observation.facts.filter(([n])=>n===k);
    // Provider pagers may own the page length internally. Accept only the
    // original once-observed GET, an intact 13-key template, and a bounded
    // size covering this first page. Later requests must preserve it exactly.
    // A present control, including a duplicate or malformed one, always wins.
    if(!facts.length && k==='size' && Number.isSafeInteger(observation.rowCount) &&
       observation.rowCount>0 && observation.rowCount<=Number(q.get(k)))continue;
    if(!facts.length && k==='search' && q.get(k)==='')continue;
    if(!facts.length && ['recycle','pid'].includes(k) && q.get(k)==='0')continue;
    if(facts.length!==1 || facts[0][1]!==q.get(k))return 'CONTROL_'+k.toUpperCase();
  }
  return null;
}
function authenticatedControlURL(observation,list,action){
  const {source}=list;
  if(!observation.href || !observation.report.closed || observation.report.stage!=='OBSERVED'||
     !['document','xhr','fetch'].includes(observation.kind))return false;
  const next=new URL(observation.href),q=next.searchParams,from=source.searchParams;
  if(next.href!==observation.href || next.username || next.password || next.hash ||
     next.origin!==source.origin || next.pathname!==source.pathname ||
     !/^[a-zA-Z0-9]+=[-0-9]*(?:&[a-zA-Z0-9]+=[-0-9]*){5,19}$/.test(next.search.slice(1)) ||
     ![...q].every(([k])=>q.getAll(k).length===1) ||
     !['courseid','cpi'].every(k=>from.getAll(k).length===1 && q.get(k)===from.get(k)))return false;
  if(action.group){
    const menu=observation.menu,f=menu?.facts;
    if(!compactClassList(q) || !menu?.scope || q.get('selectClassid')!==menu.scope || (action.scope!=='0' && menu.scope!==action.scope) ||
       !f || f.numeric.length!==1 || f.numeric[0]!==menu.scope ||
       menu.items.length!==1 || menu.items[0][0]?.tag!=='LI' || menu.items[0][0]?.handler!=='CLASS' ||
       menu.items[0][0]?.title!=='TARGET' || menu.items[0][0]?.label!=='TARGET')return false;
    return ['courseid','cpi','status','v','topicid'].every(k=>{
      const fields=f.fields.filter(([name,id])=>name===k || id===k);
      return fields.length===1 && fields[0][2]===q.get(k) && (!from.has(k)||from.get(k)===q.get(k));
    });
  }
  return pagerControlRefusal(observation,list,action)===null;
}
async function replayTeacherList(page,list,args){
  const {source,identity,frame,summary}=list,filter=args.view==='assignment_class_filter';
  const shell=page.url(),outer=new URL(shell);
  const current=async()=>page.url()===shell && !page.isClosed() && await session(page.context(),page)===identity;
  const refused=stage=>{
    const error=new BridgeError('ASSIGNMENT_PAGE_INVALID','Bound provider control not confirmed');
    error.control_stage=stage;
    throw error;
  };
  if(!await current() || !await resumedTeacherList(page,frame,source,outer,identity))return refused('SCOPE');
  const action=filter?{group:args.class_name,scope:list.candidates.find(r=>r.assignment_id===args.assignment_id)?.key[1]}:{number:args.page_number};
  if(filter && !/^(?:0|[1-9]\d{0,19})$/.test(action.scope||''))return refused('UNBOUND_CLASS');
  const capture=await teacherListControl(page,frame,source,action);
  const refusedEvent=(stage)=>filter?{page_id:list.page_id,class_filter:{status:stage,certified:false,activated:!!capture.report.events,
    list_get:0,offline:capture.report}}:refused(stage);
  if(!capture.href || !capture.report.closed)return refusedEvent(capture.report.stage);
  if(!authenticatedControlURL(capture,list,action)){
    if(!filter)return refusedEvent(pagerControlRefusal(capture,list,action)||'NATIVE_FIELDS');
    return refusedEvent('NATIVE_FIELDS');
  }
  if(filter)action.scope=capture.menu.scope;
  const previous=await checkedList(page,args);
  if(previous.frame!==frame || previous.identity!==identity || !await current() ||
     !await resumedTeacherList(page,frame,source,outer,identity))return refused('SOURCE_CHANGED');
  const client=await page.context().newCDPSession(page);
  try{
    await client.send('Network.enable');
    await client.send('Network.setBlockedURLs',{urls:['*']});
    const response=await nativeMenuList(page,client,shell,capture.href,current,identity,null,frame);
    if(response.stage!=='LIST_BOUND' || !await current())return refused('READBACK_'+response.stage);
    const now=await assignmentList(page,frame),q=now.source.searchParams;
    if(now.identity!==identity || now.source.href!==capture.href || !await current() ||
       now.summary.list_id===summary.list_id || !now.visibleKeys.length ||
       now.summary.current_page!==(action.number||1) ||
       !await resumedTeacherList(page,frame,now.source,outer,identity))return refused('READBACK_SCOPE');
    if(filter){
      const header=await frame.evaluate(assignmentClassMenu,{group:action.group,phase:'readback'});
      if(header.header!=='TARGET' || q.get('selectClassid')!==action.scope ||
         now.candidates.some(r=>r.key[1]!==action.scope || r.classes[0]!==action.group))return refused('READBACK_CLASS');
    }
    const snapshot=await inspect(page,page.context(),'teacher');
    if(!snapshot.frames.some(f=>f.assignment_list?.list_id===now.summary.list_id) || !await current())return refused('FINAL');
    return filter?{...snapshot,class_filter:{status:'SELECTED',certified:true,list_get:1,activated:true,
      class_bound:now.candidates.length,matched_work:now.candidates.filter(r=>r.title===args.assignment_title &&
        r.key[0]===list.candidates.find(v=>v.assignment_id===args.assignment_id).key[0]).length}}:snapshot;
  }finally{await client.detach().catch(()=>{});}
}

const loadedListPagers=new WeakMap();
const initialTeacherLists=new WeakMap();
const listStore=process.env.CHAOXING_MENU_RECEIPT_DIR;
async function listDocumentProof(page,frame,source,outer,identity){
  // A provider list may contain inert nested preview frames. The CSP
  // forbids their document loads. Only the unique direct child is certified.
  if(!listStore || !frame || frame.parentFrame()!==page.mainFrame() ||
     page.frames().filter(child=>child.parentFrame()===page.mainFrame()).length!==1)return null;
  const cdp=await page.context().newCDPSession(page);
  try{
    const {frameTree:tree}=await cdp.send('Page.getFrameTree');
    const root=tree.frame,children=tree.childFrames||[],child=children[0]?.frame;
    if(children.length!==1 || !child || child.parentId!==root.id || !root.loaderId || !child.loaderId ||
        root.url!==outer.href || child.url!==source.href || page.url()!==outer.href || frame.url()!==source.href ||
        child.unreachableUrl || root.unreachableUrl)return null;
    const pageId=await readers.pageId(page);
    const file=require('node:path').join(listStore,hash(['teacher-list',pageId]));
    return {file,digest:hash([pageId,identity,root.id,root.loaderId,child.id,child.loaderId,root.url,child.url])};
  }finally{await cdp.detach().catch(()=>{});}
}
async function rememberTeacherList(page,frame,source,outer,identity){
  if(!listStore)return;
  const proof=await listDocumentProof(page,frame,source,outer,identity);
  if(!proof)throw new Error('No stable assignment document');
  await fs.promises.mkdir(listStore,{recursive:true,mode:0o700});
  const pager=loadedListPagers.get(frame)||null;
  const tmp=proof.file+'.'+crypto.randomUUID();
  try{
    await fs.promises.writeFile(tmp,JSON.stringify({binding:hash([proof.digest,pager]),pager}),{flag:'wx',mode:0o600});
    await fs.promises.rename(tmp,proof.file);
  }finally{await fs.promises.unlink(tmp).catch(()=>{});}
}
async function resumedTeacherList(page,frame,source,outer,identity){
  try{
    const proof=await listDocumentProof(page,frame,source,outer,identity);
    if(!proof)return false;
    const wire=await fs.promises.readFile(proof.file,'utf8');
    if(wire===proof.digest)return true;
    const receipt=JSON.parse(wire);
    if(receipt.binding!==hash([proof.digest,receipt.pager]))return false;
    loadedListPagers.set(frame,receipt.pager);
    return true;
  }catch{return false;}
}
async function boundInitialTeacherList(page,frame,source,outer,identity){
  const stored=initialTeacherLists.get(page);
  if(frame.isDetached() || !teacherLanding(outer) ||
     source.origin!==outer.origin || source.pathname!=='/mooc2-ans/work/list' ||
     !['courseid','cpi','clazzid'].every(k=>source.searchParams.getAll(k).length===1 &&
       source.searchParams.get(k)===outer.searchParams.get(k)) ||
     !['courseId','classId','clazzId'].every(k=>source.searchParams.getAll(k).length===1 &&
       source.searchParams.get(k)===outer.searchParams.get(k==='courseId'?'courseid':'clazzid')) ||
     source.searchParams.size!==12)return false;
  if(stored){
    if(stored.frame!==frame || stored.owner!==identity || stored.outer!==outer.href ||
       stored.source!==source.href || !await stored.current())return false;
  }else if(!await resumedTeacherList(page,frame,source,outer,identity))return false;
  const uid=source.searchParams.get('userId');
  return source.searchParams.getAll('userId').length===1 && /^[1-9][0-9]{0,19}$/.test(uid) &&
    hash([familyOf(source.href),[uid]])===identity;
}
function nativeReadCandidate(row,source,outer,signals,counts,initial=false) {
  const url=new URL(row.href),p=url.searchParams;
  const keys=[...p.keys()],wire=url.search.slice(1);
  const extra=keys.filter(k=>!reviewKeys.includes(k) && !['topicid','perspectiveType'].includes(k));
  const observed=new Map(signals.map(([index,status])=>[index,status]));
  // Failure counts overlap. All labels and positions are fixed, never taken
  // from an untrusted parameter, selector, URL, assignment title or class.
  counts.examined++;
  const failed=counts.rejected;
  let accepted=true;
  function requireCheck(ok,label) {
    if (!ok) { failed[label]=(failed[label]||0)+1; accepted=false; }
  }
  requireCheck(row.native,'anchor');
  requireCheck(row.classes.length===1,'single_class');
  requireCheck(/^[A-Za-z0-9]+=\d*(?:&[A-Za-z0-9]+=\d*){10}$/.test(wire),'wire_format');
  requireCheck(p.size===11,'field_count');
  requireCheck(new Set(keys.map(k=>k.toLowerCase())).size===11,'distinct_fields');
  requireCheck(row.href===url.href,'canonical_link');
  const fixed=['courseid','clazzid','id','cpi','evaluation','v','prePageNum','topicid','perspectiveType'];
  fixed.forEach((key,index)=>requireCheck(/^\d{1,20}$/.test(p.get(key)||''),'numeric_'+(index+1)));
  requireCheck(p.get('from')==='','blank_slot');
  const unbound=p.get('clazzid')==='0';
  requireCheck(unbound || /^[1-9]\d{0,19}$/.test(p.get('clazzid')),'positive_class');
  if (unbound) {
    counts.unbound_class++;
    requireCheck(row.classes.length===1 && !/[;；|/／]/.test(row.classes[0]) &&
      !/^(?:全部|全部班级|所有班级|多个班级|合班|未分班|不限班级)$/.test(row.classes[0]),'ambiguous_class_label');
  }
  requireCheck(/^[1-9]\d{0,19}$/.test(p.get('id')),'positive_work');
  requireCheck(extra.length===1,'extension_count');
  if (extra.length===1) {
    requireCheck(/^[A-Za-z]{11}$/.test(extra[0]),'extension_form');
    requireCheck(/^\d{1,20}$/.test(p.get(extra[0])),'extension_numeric');
    requireCheck(!/action|delete|remove|submit|write|post|publish|upload|update|save|score|grade|return|reset|edit|revoke|send|logout|token|secret|session|cookie|redirect|callback|password|auth/i.test(extra[0]),'extension_policy');
  }
  for (const [index,key] of ['topicid','perspectiveType'].entries()) {
    const prefix=index===0?'first_':'second_';
    // The filtered frame omits perspectiveType. Require its unique hidden
    // control, the explicit native row class and exact six-field template.
    const filtered=key==='perspectiveType' && !unbound && compactClassList(source.searchParams) &&
      source.searchParams.get('selectClassid')===p.get('clazzid');
    // The directly observed twelve-field launch has no topic/perspective
    // parameters. Its exact link still needs both independent, unique hidden
    // control matches. A conflict, duplicate or missing control still refuses.
    const initialHidden=initial && !source.searchParams.has(key) &&
      (unbound || p.get('clazzid')===source.searchParams.get('clazzid'));
    if (!filtered && !initialHidden) {
      requireCheck(source.searchParams.getAll(key).length===1,prefix+'frame_unique');
      requireCheck(source.searchParams.get(key)===p.get(key),prefix+'frame_match');
    }
    requireCheck(observed.get(keys.indexOf(key))==='match',prefix+'control_match');
  }
  requireCheck(outer.searchParams.getAll('perspectiveType').length===1,'outer_unique');
  requireCheck(['',p.get('perspectiveType')].includes(outer.searchParams.get('perspectiveType')),'outer_match');
  if (!accepted) {
    if (wire.includes('%')) counts.wire.encoded++;
    if (wire.split('&').some(part=>!part.includes('='))) counts.wire.bare++;
    if (wire.split('&').some(part=>!part)) counts.wire.empty_segment++;
  }
  return accepted;
}
async function assignmentList(page,frame) {
  const raw=readers.frameData(await frame.evaluate(readAssignmentDOM),v=>Array.isArray(v.rows)&&Array.isArray(v.pages));
  const source=new URL(frame.url()),outer=new URL(page.url());
  if (raw.source!==source.href) throw new BridgeError('PAGE_NOT_READY','Work list changed while reading');
  const page_id=await readers.pageId(page), identity=await session(page.context(),page);
  const {stages,controlSlots,extraSlots,pagerLayout,assets,pagerOnly,...evidence}=raw;
  const initial=!!identity && await boundInitialTeacherList(page,frame,source,outer,identity);
  const controlled=initial || !!identity && await resumedTeacherList(page,frame,source,outer,identity);
  // Existing receipts certify this exact document too. Discover the
  // provider pager on first inspect after updating the bridge.
  if(controlled && !raw.current && !loadedListPagers.has(frame)){
    const rendered=await teacherListControl(page,frame,source).catch(()=>null);
    if(rendered?.report.closed && rendered.pager && await session(page.context(),page)===identity &&
       await resumedTeacherList(page,frame,source,outer,identity)){
      loadedListPagers.set(frame,rendered.pager);
      await rememberTeacherList(page,frame,source,outer,identity);
    }
  }
  const pager=controlled && loadedListPagers.get(frame);
  if(!raw.current && pager){
    raw.current=evidence.current=pager.current;raw.pages=evidence.pages=pager.pages;
  }
  const list_id=hash([page_id,identity,outer.href,evidence,initial]);
  const diagnostics={dom:stages,account_bound:!!identity,outer_same_origin:outer.origin===source.origin,
    outer_teacher_path:outer.pathname==='/mooc2-ans/mycourse/tch',links:{parsed:0,extra_keys:0},bindings:{},value_shapes:{},
    extra_key_shapes:[],extra_key_groups_omitted:0,pager_layout:pagerLayout,asset_policy:{stylesheet:{},script:{}}};
  // Existing links can predate interception. Report policy classification and
  // sheet attachment separately; neither is a request history or provider error.
  for (const {type,url,state} of assets) {
    if (!['stylesheet','script'].includes(type)) continue;
    const counts=diagnostics.asset_policy[type],reason=pagerAssetPolicy(type,url);
    counts[reason]=(counts[reason]||0)+1;
    if (type==='stylesheet' && ['no_sheet','has_rules','empty_rules','opaque_sheet'].includes(state)) counts[state]=(counts[state]||0)+1;
  }
  // Display evidence is never a selection. Keep the exact-key gate on both
  // initial review navigation and destination verification.
  const rows=[],visible_rows=[],visibleKeys=[],readOnly=[];
  const probe=diagnostics.native_selection={examined:0,scope_rejected:0,session_rejected:0,exact_template:0,unbound_class:0,
    rejected:{},wire:{encoded:0,bare:0,empty_segment:0},candidate:0,duplicate_target:0,duplicate_label:0,eligible:0};
  for (const [index,row] of raw.rows.entries()) {
    const binding=classifyAssignmentLink(source,outer,row.href,diagnostics,controlSlots[index],extraSlots[index]);
    if (!binding) { probe.scope_rejected++; continue; }
    if (!identity) { probe.session_rejected++; continue; }
    const {key,exact}=binding,{title,classes,pending}=row;
    visibleKeys.push(key);
    visible_rows.push({title,classes,pending,current_page:raw.current});
    if (exact) rows.push({...row,key,assignment_id:hash([list_id,key])});
    if (exact) probe.exact_template++;
    if (!exact && nativeReadCandidate(row,source,outer,extraSlots[index],probe,initial)) {
      const query=new URL(row.href).searchParams;
      const classBinding={};
      for (const [origin,scope,name] of [['outer',outer,'clazzid'],['frame',source,'clazzid'],['filter',source,'selectClassid']]) {
        const values=scope.searchParams.getAll(name);
        classBinding[origin]=!values.length ? 'absent' : values.length!==1 ? 'duplicate' :
          !values[0] ? 'empty' : query.get('clazzid')==='0' ? 'unbound' :
          values[0]===query.get('clazzid') ? 'match' : 'different';
      }
      readOnly.push({...row,key,classBinding,assignment_id:hash(['readonly',list_id,key])});
    }
  }
  if(initial)diagnostics.menu_response=true;
  probe.candidate=readOnly.length;
  const candidates=readOnly.filter(row=>{
    const uniqueTarget=visibleKeys.filter(k=>k[0]===row.key[0] && k[1]===row.key[1]).length===1;
    const uniqueLabel=visible_rows.filter(r=>r.title===row.title && r.classes.includes(row.classes[0])).length===1;
    if (!uniqueTarget) probe.duplicate_target++;
    if (!uniqueLabel) probe.duplicate_label++;
    return uniqueTarget && uniqueLabel;
  });
  probe.eligible=candidates.length;
  diagnostics.accepted=rows.length;
  diagnostics.distinct_targets=new Set(rows.map(row=>row.assignment_id)).size;
  diagnostics.duplicate_rows=rows.length-diagnostics.distinct_targets;
  // Bind a rowless native pager to the exact same identity as visible rows.
  // Unknown templates and loaders must not become usable merely by having a pager.
  const noRows=!!(identity && pagerOnly && diagnostics.outer_same_origin && diagnostics.outer_teacher_path &&
    source.searchParams.getAll('pages').length===1 && source.searchParams.get('pages')===String(raw.current) &&
    ['courseid','cpi'].every(key=>source.searchParams.getAll(key).length===1 && !!source.searchParams.get(key) &&
      outer.searchParams.getAll(key).length===1 && outer.searchParams.get(key)===source.searchParams.get(key)) &&
    source.searchParams.getAll('courseId').every(value=>value===source.searchParams.get('courseid')));
  const summary={list_id,current_page:raw.current,available_pages:raw.pages,diagnostics,visible_rows,
    read_only_rows:candidates.map(({title,classes,pending,assignment_id,classBinding,key})=>({
      title,classes,pending,assignment_id,class_scope:classBinding,class_id_bound:key[1]!=='0'})),
    no_visible_rows_confirmed:noRows,
    rows:rows.map(({title,classes,assignment_id})=>({title,classes,assignment_id}))};
  return {frame,source,identity,page_id,summary,rows,visibleKeys,candidates,controlled};
}
async function checkedList(page,args) {
  const frames=page.frames().filter(frame=>teacherWorkList(page,frame));
  if (frames.length!==1) throw reviewSelectionRefusal('LIST_FRAME');
  const list=await assignmentList(page,frames[0]);
  if (!list.identity || list.page_id!==args.page_id || list.summary.list_id!==args.assignment_list_id) {
    throw new BridgeError('ASSIGNMENT_LIST_CHANGED','The list or its account changed; inspect again');
  }
  return list;
}
const pagerAssets={
  stylesheet:/\.css$/i,script:/\.js$/i,font:/\.(?:woff2?|ttf|otf)$/i,
  image:/\.(?:png|gif|jpe?g|webp|svg|ico)$/i
};
function pagerRead(request,frame,source,number) {
  if (request.method()!=='GET' || request.frame()!==frame || !allowed(request.url())) return false;
  const url=new URL(request.url()),params=url.searchParams;
  const type=request.resourceType();
  if (url.origin===source.origin && url.pathname===source.pathname && ['document','xhr','fetch'].includes(type)) {
    const keys=['courseid','clazzid','cpi','recycle','pid','status','pages','size','selectClassid','search','v','topicid',
      'perspectiveType','courseId','classId','clazzId','openc','ut','userId','enc2','t'];
    return [...params.keys()].every(k=>keys.includes(k) && params.getAll(k).length===1) &&
      ['courseid','cpi'].every(k=>source.searchParams.getAll(k).length===1 && params.get(k)===source.searchParams.get(k)) &&
      ['clazzid','selectClassid','status','search','size'].every(k=>!source.searchParams.has(k) || params.get(k)===source.searchParams.get(k)) &&
      (!params.has('courseId') || params.get('courseId')===source.searchParams.get('courseid')) &&
      (!params.has('pages') || params.get('pages')===String(number));
  }
  return pagerAssetPolicy(type,url.href)==='permitted';
}
function pagerAssetPolicy(type,raw) {
  if (!allowed(raw)) return 'unsupported_origin';
  const url=new URL(raw),params=url.searchParams;
  if (!Object.hasOwn(pagerAssets,type) || !pagerAssets[type].test(url.pathname)) return 'unsupported_suffix';
  if (!/^\/[a-zA-Z0-9_./-]+$/.test(url.pathname)) return 'encoded_path';
  if (!/\/(?:css|js|scripts|styles|static|assets|images|fonts|resources|res|plugins|lib|libs|vendor)\//i.test(url.pathname)) return 'unknown_directory';
  if (/(?:delete|remove|submit|publish|upload|update|save|logout|savescore|markscore)/i.test(url.pathname)) return 'action_path';
  const cacheOnly=!params.size || /^\?[\d_.-]{1,24}$/.test(url.search) ||
    (params.size<=3 && [...params].every(([key,value])=>/^(?:v|ver|version|t|_t|_|timestamp)$/.test(key) &&
      params.getAll(key).length===1 && /^[a-zA-Z0-9_.-]{1,64}$/.test(value)));
  return cacheOnly ? 'permitted' : 'unsupported_query';
}
// This is the work-list header, not the marking page's custom selector.
// Only a unique native option matching the already-read single-class row
// can change this frame. Neither IDs nor navigation targets are caller inputs.
function assignmentClassMenu({group,phase}) {
  const visible=n=>n && n.isConnected && n.getClientRects().length>0 && getComputedStyle(n).visibility==='visible' &&
    !n.closest('[inert],[hidden],[aria-hidden=true],[aria-disabled=true],[disabled]') &&
    (!n.checkVisibility || n.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));
  // Pagination can replace the interactive chooser with a plain label
  // or a form-wrapped header. A readback never executes its handler.
  if (phase==='readback') {
    const headers=[...document.querySelectorAll('div.banji_select_box .banji_select_name_text')]
      .filter(el=>visible(el) && !el.closest('li,table,template,[role=option],[role=menuitem],[contenteditable]'));
    if (headers.length!==1) return {header:'UNKNOWN'};
    const label=headers[0],value=label.innerText.trim();
    if (label.closest('[title]')?.title?.trim() && label.closest('[title]').title.trim()!==group &&
        label.closest('[title]').closest('div.banji_select_box') && value===group) return {header:'CONFLICT'};
    return {header:value===group?'TARGET':'OTHER'};
  }
  const choices=[...document.querySelectorAll('div.banji_select_box > a.banji_select_name')].filter(visible);
  const report={phase,headers:Math.min(choices.length,20),header:'UNKNOWN',visible:0,matching:0,items:[],reason:'HEADER',
    heading_visible:false,placeholder:false,show_handler:false,contains_form:false,visible_lists:0,hidden_lists:0,
    controls:[],present:0,labels:0,blocked_form:false};
  if (choices.length!==1) return report;
  const anchor=choices[0],box=anchor.parentElement;
  const labels=anchor.querySelectorAll('span.banji_select_name_text');
  const inert=n=>!n.matches('[ping],[download],[target],[formaction],[formmethod],[form],[contenteditable]') &&
    !n.closest('table,form,template,textarea,[contenteditable],[role=grid]') &&
    !n.querySelector('textarea,button,input,select,form,[contenteditable]') &&
    (!n.hasAttribute('href') || /^(?:#|javascript:\s*(?:;|void\s*\(\s*0\s*\)\s*;?)?)?$/i.test(n.getAttribute('href').trim()));
  report.heading_visible=labels.length===1 && visible(labels[0]);
  report.placeholder=inert(anchor);
  report.contains_form=!!anchor.closest('form');
  report.show_handler=/^\s*(?:return\s+)?showClass\s*\(\s*this\s*\)\s*;?\s*$/.test(anchor.getAttribute('onclick')||'');
  if (labels.length!==1 || !visible(labels[0]) || !inert(anchor) ||
      !/^\s*(?:return\s+)?showClass\s*\(\s*this\s*\)\s*;?\s*$/.test(anchor.getAttribute('onclick')||'')) return report;
  const text=labels[0].innerText.trim();
  report.header=text==='全部班级'?'ALL':text===group?'TARGET':'OTHER';
  for (const node of [...box.querySelectorAll('ul,ol,dl,[role=menu],[role=listbox]')].slice(0,20)) {
    if (visible(node)) report.visible_lists++;
    else report.hidden_lists++;
  }
  for (const item of [...box.children].slice(0,10)) {
    report.controls.push({tag:['A','UL','OL','LI','DL','DIV','SPAN','P','INPUT'].includes(item.tagName)?item.tagName:'OTHER',
      shown:!!visible(item),anchors:Math.min(200,item.querySelectorAll('a').length),
      entries:Math.min(200,item.querySelectorAll('li,dd,[role=option]').length),
      filters:Math.min(10,item.querySelectorAll('input:not([type=hidden])').length),
      scripts:Math.min(200,item.querySelectorAll('[onclick]').length)});
  }
  const nodes=[...box.querySelectorAll('a,li,span,div,p,dd,[role=option],[role=menuitem]')];
  report.present=nodes.length;
  report.labels=nodes.filter(el=>el.getAttribute('title')?.trim()===group || (!el.children.length && el.textContent.trim()===group)).length;
  if (nodes.length>2200) { report.reason='LIMIT';return report; }
  const options=new Set(),matches=new Set();
  for (const n of nodes) {
    if (n===anchor || anchor.contains(n) || n.contains(anchor) || !visible(n) || n.children.length) continue;
    const item=n.closest('[onclick],a,li,[role=option],[role=menuitem]')||n;
    if (item===box || !box.contains(item) || !visible(item) || item.contains(anchor)) continue;
    options.add(item);
    if (item.innerText.trim()===group || (n.innerText.trim()===group && n.closest('[title]')?.title===group)) matches.add(item);
  }
  report.visible=options.size;
  report.matching=matches.size;
  if (phase==='open' && !options.size) {
    if (report.header!=='ALL') {report.reason='SCOPE';return report;}
    HTMLElement.prototype.click.call(anchor);
    report.reason='OPENED';return report;
  }
  report.reason=matches.size>1?'DUPLICATE':!matches.size?'NOT_FOUND':'UNSUPPORTED';
  for (const el of (matches.size ? matches : options)) {
    if (report.items.length>=6) break;
    const chain=[el,el.parentElement,el.parentElement?.parentElement].filter(n=>n && n!==box && box.contains(n));
    const handlers=chain.filter(n=>n.hasAttribute('onclick'));
    const rows=chain.map(n=>({
      tag:['A','LI','UL','DIV','SPAN','P','DL','DD'].includes(n.tagName)?n.tagName:'OTHER',
      label:n.innerText.trim()===group?'TARGET':n.innerText.trim()==='全部班级'?'ALL':'OTHER',
      title:n.hasAttribute('title') ? n.title.trim()===group?'TARGET':'PRESENT':'ABSENT',
      numeric:[...n.attributes].filter(a=>/^[1-9]\d{0,19}$/.test(a.value)).slice(0,6)
        .map(a=>['id','value','classid','clazzid','data-classid','data-clazzid','data-id','data-value','data-class-id','data-clazz-id'].includes(a.name)?a.name:'other'),
      href:n.hasAttribute('href')?(inert(n)?'PLACEHOLDER':'LINK'):'NONE',
      handler:n.hasAttribute('onclick')?(/(?:class|clazz|banji)/i.test(n.getAttribute('onclick'))?'CLASS':'OTHER'):'NONE'
    }));
    report.items.push(rows);
    if (matches.has(el) && el.closest('form')) report.blocked_form=true;
    if (!matches.has(el) || matches.size!==1 || !inert(el) || handlers.length>1 || report.header!=='ALL' ||
        el.innerText.trim()!==group || el.querySelector('a,button,form,input,select,[onclick]') ||
        chain.some(n=>!inert(n) || /(?:submit|save|edit|update|delete|delete|reset|publish|upload|logout|write|score|grade|remove|drop|addClass|create|apply|returnWork|rename|dispatch|open\s*\(|location|requestSubmit)/i.test(n.getAttribute('onclick')||''))) continue;
    const listener=handlers[0]||el,code=(listener.getAttribute('onclick')||'').trim();
    const arg=/^(?:return\s+)?[a-zA-Z_]\w{0,48}\s*\(\s*([A-Za-z0-9_,\s\x22'\u4e00-\u9fff（）()【】. -]{0,180})\s*\)\s*;?$/.exec(code);
    if (code && (!arg || !/(?:class|clazz|banji|choose|select|filter|switch)/i.test(code.split('(')[0]))) continue;
    const ids=new Set();
    for (const n of chain.slice(0,2)) {
      for (const k of ['classid','clazzid','data-classid','data-clazzid','data-value','data-class-id','data-clazz-id','data-id','value']) {
        const value=n.getAttribute(k);
        if (/^[1-9]\d{0,19}$/.test(value||'')) ids.add(value);
      }
    }
    if (!ids.size && arg) for (const slot of arg[1].split(',')) {
      const hit=/^\s*(["']?)([1-9]\d{4,19})\1\s*$/.exec(slot);
      if (hit) ids.add(hit[2]);
    }
    if (ids.size>1) { report.reason='CONFLICT';continue; }
    report.reason='READY';
    report.scope=[...ids][0]||null;
    // Compare in memory only. An unrecognised attribute can explain the
    // native filter event, but never authorises a request on its own.
    report.facts={
      numeric:[...el.attributes].filter(a=>/^[1-9]\d{0,19}$/.test(a.value)).slice(0,10).map(a=>a.value),
      args:(arg?.[1]||'').split(',').map(v=>v.trim().replace(/^['"]|['"]$/g,'')).filter(v=>/^[1-9]\d{0,19}$/.test(v)),
      fields:[...document.querySelectorAll('input[type=hidden]')].slice(0,100)
        .filter(n=>!n.closest('li,table') && n.value.length<=140)
        .map(n=>[n.name,n.id,n.value])
    };
    if (phase==='select') HTMLElement.prototype.click.call(el);
  }
  return report;
}

// Fixed read-only evidence for a rejected native event. Never return
// request strings, arbitrary parameter names, IDs, or DOM field values.
function classFilterReceipt(r,url,source,shell,frame,menu,requested,requestOpen,approved) {
  const q=url.searchParams,src=source.searchParams,outer=new URL(shell).searchParams;
  const known=new Set(['courseid','cpi','clazzid','selectClassid','pages','topicid','perspectiveType',
    'status','search','size','recycle','courseId','classId','clazzId','ut','userId','enc','enc2','v','t','openc']);
  const same=(params,k,v)=>params.getAll(k).length===1 && params.get(k)===v;
  const facts=menu?.facts;
  const fields=[];
  for (const key of new Set([...q.keys(),...src.keys()])) {
    if (fields.length===28) break;
    const vals=q.getAll(key),v=vals[0];
    const shape=!vals.length?'OMITTED':vals.length!==1?'DUPLICATE':v===''?'EMPTY':v==='0'?'ZERO':
      v==='1'?'ONE':/^[1-9]\d{0,19}$/.test(v)?'NUMBER':'OTHER';
    const match=[];
    if (vals.length===1) {
      if (same(src,key,v)) match.push('LIST');
      if (same(outer,key,v)) match.push('SHELL');
      if (facts?.fields.some(([n,id,value])=>value===v && (n===key || id===key))) match.push('HIDDEN');
      if (v && facts?.numeric.includes(v)) match.push('OPTION');
      if (v && facts?.args.includes(v)) match.push('ARGUMENT');
    }
    fields.push({field:known.has(key)?key:'OTHER',shape,match,delta:!vals.length?'REMOVED':
      !src.has(key)?'ADDED':same(src,key,v)?'SAME':'CHANGED'});
  }
  const sameOrigin=url.origin===source.origin;
  const path=!sameOrigin?'EXTERNAL':url.pathname===source.pathname?'LIST':
    /^\/mooc2-ans\/work\/list\/?$/.test(url.pathname)?'LIST_SLASH':'OTHER';
  const gates={
    event:requestOpen && !approved,method:r.method()==='GET',frame:r.frame()===frame,
    transport:!r.redirectedFrom() && allowed(r.url()) && !r.postData() && !url.hash && !url.username && !url.password && sameOrigin,
    path:path==='LIST',resource:['document','xhr','fetch'].includes(r.resourceType()),
    selection:q.getAll('selectClassid').length===1 && /^[1-9]\d{0,19}$/.test(q.get('selectClassid')),
    option:!requested || requested===q.get('selectClassid'),page:!q.has('pages') || q.get('pages')==='1',
    scope:['courseid','cpi','clazzid'].every(k=>src.getAll(k).length===1 && q.get(k)===src.get(k)),
    filters:['status','search','size'].every(k=>!src.has(k) || q.get(k)===src.get(k)),
    query:[...q].every(([k,v])=>q.getAll(k).length===1 && (['selectClassid','pages'].includes(k) || same(src,k,v)))
  };
  return {method:['GET','POST','HEAD'].includes(r.method())?r.method():'OTHER',
    resource:['document','xhr','fetch','script','stylesheet','image'].includes(r.resourceType())?r.resourceType():'other',
    path,rejected:Object.keys(gates).filter(k=>!gates[k]),fields};
}
async function filterAssignmentClass(page,list,args,mode) {
  const {frame,source,summary}=list;
  const row=list.candidates.filter(r=>r.assignment_id===args.assignment_id && r.title===args.assignment_title &&
    r.classes.length===1 && r.classes[0]===args.class_name);
  const course=()=>page.evaluate(name=>document.title.trim()===name ||
    document.body?.innerText.split(/\r?\n/).some(s=>s.trim()===name),args.course_name);
  if(mode!=='background')throw reviewSelectionRefusal('FILTER_MODE');
  const candidate=list.candidates.filter(r=>r.assignment_id===args.assignment_id);
  if(candidate.length!==1)throw reviewSelectionRefusal('ROW');
  if(candidate[0].title!==args.assignment_title)throw reviewSelectionRefusal('TITLE');
  if(row.length!==1)throw reviewSelectionRefusal('LABEL');
  if(!summary.current_page)throw reviewSelectionRefusal('PAGER');
  if(!await course())throw reviewSelectionRefusal('FILTER_COURSE');
  if(['courseid','cpi'].some(k=>source.searchParams.getAll(k).length!==1 ||
        new URL(page.url()).searchParams.getAll(k).length!==1 ||
        new URL(page.url()).searchParams.get(k)!==source.searchParams.get(k)))throw reviewSelectionRefusal('FRAME_SCOPE');
  if(list.controlled && !source.searchParams.has('selectClassid'))return replayTeacherList(page,list,args);
  if(source.searchParams.getAll('selectClassid').length!==1 || source.searchParams.get('selectClassid')!=='0')
    throw reviewSelectionRefusal('FILTER');
  if(list.controlled)return replayTeacherList(page,list,args);
  const context=page.context(),shell=page.url(),cdp=await context.newCDPSession(page);
  const observe=phase=>frame.evaluate(assignmentClassMenu,{group:args.class_name,phase});
  let requestOpen=false,approved=null,requested=null,interrupted=false,selectedMenu,compactUrl;
  const audit={status:'NO_MENU',certified:false,activated:false,list_get:0,denied:0};
  const finish=(status,menu)=>{
    if (menu) { const {scope,facts,...safe}=menu;audit.menu=safe; }
    return {page_id:list.page_id,class_filter:{...audit,status}};
  };
  const guard=route=>{
    try {
      const r=route.request(),url=new URL(r.url()),q=url.searchParams;
      // Chromium retains the original list frame for an intercepted 204.
      // Never replace it with a network-error document on refusal.
      const refusal=()=>r.resourceType()==='document' ?
        route.fulfill({status:204,headers:{'Cache-Control':'no-store'}}) : route.abort();
      if (!r.redirectedFrom() && r.method()==='GET' && r.frame()===frame && allowed(r.url()) &&
          !r.postData() && !url.hash && !url.username && !url.password && url.origin===source.origin) {
        if (requestOpen && !approved && url.pathname===source.pathname &&
            ['document','xhr','fetch'].includes(r.resourceType()) && q.getAll('selectClassid').length===1 &&
            /^[1-9]\d{0,19}$/.test(q.get('selectClassid')) && (!requested || requested===q.get('selectClassid')) &&
            (!q.has('pages') || q.get('pages')==='1') &&
            [...q].every(([k,v])=>q.getAll(k).length===1 && (['selectClassid','pages'].includes(k) ||
              (source.searchParams.has(k) && v===source.searchParams.get(k)))) &&
            ((['courseid','cpi','clazzid'].every(k=>source.searchParams.getAll(k).length===1 && q.get(k)===source.searchParams.get(k)) &&
              ['status','search','size'].every(k=>!source.searchParams.has(k) || q.get(k)===source.searchParams.get(k))) ||
             compactClassRequest(r,source,q,selectedMenu))) {
          if (compactClassList(q)) compactUrl=url.href;
          approved=q.get('selectClassid');audit.list_get=1;return route.fallback();
        }
        if (approved && pagerAssetPolicy(r.resourceType(),r.url())==='permitted') return route.fallback();
      }
      if (requestOpen && !approved && !audit.refused) {
        audit.refused=classFilterReceipt(r,url,source,shell,frame,selectedMenu,requested,requestOpen,approved);
      }
      audit.denied=Math.min(300,audit.denied+1);
      return refusal();
    } catch {
      audit.denied=Math.min(300,audit.denied+1);
      return route.abort();
    }
  };
  cdp.on('Fetch.requestPaused',e=>{
    const stop=[301,302,303,307,308].includes(e.responseStatusCode);
    if (stop) interrupted=true;
    cdp.send(stop?'Fetch.failRequest':'Fetch.continueRequest',stop?{requestId:e.requestId,errorReason:'BlockedByClient'}:
      {requestId:e.requestId}).catch(()=>{interrupted=true;});
  });
  try {
    await page.route('**/*',guard);
    await cdp.send('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Response'}]});
    const first=await observe('open');
    if (!['OPENED','READY'].includes(first.reason)) return finish('HEADER_UNAVAILABLE',first);
    await page.waitForTimeout(280);
    const menu=await observe('verify');
    if (menu.reason!=='READY') return finish('OPTION_UNAVAILABLE',menu);
    const repeat=await checkedList(page,args);
    if (repeat.identity!==list.identity || repeat.frame!==frame || page.url()!==shell || !await course()) {
      throw new BridgeError('ASSIGNMENT_LIST_CHANGED','Class filter source changed');
    }
    requested=menu.scope;selectedMenu=menu;
    requestOpen=true;
    const active=await observe('select').catch(error=>{if (!transientFrame(error)) throw error;});
    if (active && active.reason!=='READY') return finish('OPTION_CHANGED',active);
    audit.activated=true;
    const deadline=Date.now()+6400;
    let previous='';
    do {
      await page.waitForTimeout(210);
      if (interrupted || (!approved && audit.denied) || frame.isDetached() || page.url()!==shell || !teacherWorkList(page,frame)) break;
      try {
        if (approved) {
          const current=await assignmentList(page,frame),dom=await observe('readback');
          const url=current.source.searchParams;
          if (current.identity!==list.identity || page.url()!==shell || !await course() ||
              !['courseid','cpi'].every(k=>url.get(k)===source.searchParams.get(k))) break;
          if ((!compactUrl || current.source.href===compactUrl) &&
              dom.header==='TARGET' && url.getAll('selectClassid').length===1 && url.get('selectClassid')===approved &&
              current.summary.list_id!==summary.list_id && (current.visibleKeys.length || current.summary.no_visible_rows_confirmed) &&
              await frame.evaluate(()=>document.readyState==='complete')) {
            if (previous===current.summary.list_id) {
              const snapshot=await inspect(page,context,'teacher');
              const live=snapshot.frames.find(f=>f.assignment_list?.list_id===previous);
              if (!live || await session(context,page)!==list.identity || page.url()!==shell) break;
              return {...snapshot,class_filter:{...finish('SELECTED',menu).class_filter,certified:true,
                matched_work:current.candidates.filter(r=>r.title===args.assignment_title && r.classes.length===1 &&
                  r.classes[0]===args.class_name && r.key[0]===row[0].key[0]).length,
                class_bound:current.candidates.filter(r=>r.key[1]===approved && r.classes.length===1 && r.classes[0]===args.class_name).length}};
            }
            previous=current.summary.list_id;
          }
        }
      } catch (e) { if (!transientFrame(e)) throw e; }
    } while (Date.now()<deadline);
    return finish(interrupted?'REDIRECT_DENIED':'READBACK_UNCONFIRMED',menu);
  } finally {
    await cdp.detach().catch(()=>{});
    await page.unroute('**/*',guard);
  }
}
async function turnAssignmentPage(page,list,number) {
  const {frame,source,summary}=list;
  if (!summary.available_pages.includes(number)) throw new BridgeError('ASSIGNMENT_PAGE_INVALID','Choose an available page');
  // Floated controls can have positive area under a zero-height UL. Require
  // the LI itself to be visible, and bind it to its own active sibling below.
  const pager=frame.locator('div.pageDiv > ul > li:visible');
  const numeric=pager.filter({hasText:new RegExp('^\\s*'+number+'\\s*$')});
  const target=await numeric.count() ? numeric : frame.locator('div.pageDiv > ul > li.xl-nextPage:visible');
  if (await target.count()!==1 || !(list.visibleKeys.length || summary.no_visible_rows_confirmed)) {
    throw new BridgeError('ASSIGNMENT_PAGE_INVALID','Page control or list scope is ambiguous');
  }
  if (summary.no_visible_rows_confirmed) {
    // Recheck the settled native shell before dispatching a single read.
    await page.waitForTimeout(350);
    const repeated=await assignmentList(page,frame);
    if (!repeated.summary.no_visible_rows_confirmed || repeated.summary.list_id!==summary.list_id) {
      throw new BridgeError('ASSIGNMENT_LIST_CHANGED','The list is still changing; inspect before turning');
    }
  }
  // The delegated pager may replace the frame document and rebuild its
  // controls from external CSS and JS. Scope this read to its original frame.
  const guard=route=>{
    try {
      if (pagerRead(route.request(),frame,source,number)) return route.fallback();
    } catch { /* Early navigations may not have a bound frame. */ }
    return route.abort();
  };
  // Playwright route handlers see the first URL of a redirect chain. Stop
  // redirects at the response in this tab, before Chrome sends the next hop.
  const cdp=await page.context().newCDPSession(page);
  let interceptionFailed=false;
  cdp.on('Fetch.requestPaused',event=>{
    const {requestId,responseStatusCode}=event;
    const redirect=[301,302,303,307,308].includes(responseStatusCode);
    const outcome=redirect ? cdp.send('Fetch.failRequest',{requestId,errorReason:'BlockedByClient'}) :
      cdp.send('Fetch.continueRequest',{requestId});
    outcome.catch(()=>{interceptionFailed=true;});
  });
  try {
    await page.route('**/*',guard);
    await cdp.send('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Response'}]});
    const clicked=await target.evaluate((el,{number,current})=>{
      const visible=node=>{
        const box=node.getBoundingClientRect(),style=getComputedStyle(node);
        return node.isConnected && box.width>0 && box.height>0 && style.visibility==='visible' &&
          Number(style.opacity)>0 && !node.closest('[hidden],[inert],[aria-hidden="true"]') &&
          (!node.checkVisibility || node.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));
      };
      const active=el.parentElement.querySelectorAll(':scope > li.xl-active');
      if (!el.matches('div.pageDiv > ul > li') || !visible(el) || getComputedStyle(el).pointerEvents==='none' ||
          active.length!==1 || !visible(active[0]) || active[0].innerText.trim()!==String(current) ||
          el.matches('.xl-disabled,[disabled],[aria-disabled="true"],[onclick],:has(a[href],button,input,[onclick])') ||
          !(el.innerText.trim()===String(number) || (el.classList.contains('xl-nextPage') && number===current+1))) return;
      el.click();
      return true;
    },{number,current:summary.current_page});
    if (!clicked) throw new BridgeError('ASSIGNMENT_PAGE_INVALID','Unsupported page control');
    const deadline=Date.now()+6500;
    let previous=null;
    while (Date.now()<deadline) {
      await page.waitForTimeout(180);
      if (interceptionFailed) break;
      if (!teacherWorkList(page,frame) || frame.isDetached()) break;
      try {
        const next=await assignmentList(page,frame);
        if (next.identity!==list.identity || next.source.origin!==source.origin ||
            ['courseid','cpi'].some(k=>next.source.searchParams.get(k)!==source.searchParams.get(k))) break;
        const now=next.summary;
        if (now.current_page && ![number,summary.current_page].includes(now.current_page)) break;
        const rowless=summary.no_visible_rows_confirmed || now.no_visible_rows_confirmed;
        const freshRows=next.visibleKeys.length && hash(next.visibleKeys)!==hash(list.visibleKeys);
        const confirmedTurn=!rowless || (next.source.searchParams.getAll('pages').length===1 &&
          next.source.searchParams.get('pages')===String(number) && next.source.href!==source.href);
        if (now.current_page===number && confirmedTurn && (freshRows || now.no_visible_rows_confirmed) &&
            await frame.evaluate(()=>document.readyState==='complete')) {
          if (previous===now.list_id) return now.list_id;
          previous=now.list_id;
        } else previous=null;
      } catch (error) { if (!transientFrame(error)) throw error; }
    }
  } finally {
    await cdp.detach().catch(()=>{});
    await page.unroute('**/*',guard);
  }
  throw new BridgeError('ASSIGNMENT_PAGE_INVALID','Page change could not be confirmed');
}
// The dynamic probe is a single, bounded observation. No live student API
// template has been confirmed; not even a same-origin XHR is forwarded.
const reviewAction=/(?:submit|grade|delete|remove|publish|upload|update|save|logout|score|returnwork|commit|withdraw|revoke|reset|write|destroy|modify|insert|toggle|undo|send|approve|reject|dispatch|export|download|import|redirect|callback)/i;
function reviewAssetHint(url,reason) {
  const segments=url.pathname.split('/').slice(2);
  const file=segments.pop()||'';
  if (reason!=='action_path') return {};
  // Match the actual policy: an incidental word in a vendor directory
  // does not explain a rejection of an action-shaped filename elsewhere.
  const actionDir=segments.find(part=>{
    const match=reviewAction.exec(part);
    return match && match[0].length===part.length;
  });
  const segment=actionDir || file.replace(/\.(?:js|css)$/i,'');
  const match=reviewAction.exec(segment);
  if (!match) return {};
  const split=i=>i===0 || i===segment.length || /[^a-z0-9]/i.test(segment[i-1]+segment[i]) ||
    /[a-z][A-Z]/.test(segment[i-1]+segment[i]);
  const boundary=segment.length===match[0].length ? 'entire' :
    split(match.index) && split(match.index+match[0].length) ? 'word_part' : 'substring';
  return {action_scope:actionDir ? 'directory' : 'file',boundary};
}
function reviewAssetPolicy(raw,type,base) {
  if (!['script','stylesheet'].includes(type) || !allowed(raw)) return 'unsupported_origin';
  const url=new URL(raw);
  if (url.origin!==base || url.username || url.password || url.hash || !url.pathname.startsWith('/mooc2-ans/')) return 'unsupported_origin';
  const parts=url.pathname.slice('/mooc2-ans/'.length).split('/');
  const file=parts.pop();
  if (!pagerAssets[type].test(file)) return 'unsupported_suffix';
  if (parts.length>10 || !parts.every(dir=>/^[a-z0-9_-][a-z0-9_.-]{0,79}$/i.test(dir)) ||
      !/^[a-z0-9_-][a-z0-9_.-]{0,159}$/i.test(file)) return 'encoded_path';
  // The native page also imports components from versioned vendor paths.
  // Reject action endpoints, without treating e.g. a file-uploader directory
  // as permission to call an upload method.
  if (reviewAction.test(file) || parts.some(dir=>{
    const action=reviewAction.exec(dir);
    return action && action[0].length===dir.length;
  })) return 'action_path';
  if (!url.search || /^\?[\d_.-]{1,24}$/.test(url.search)) return 'permitted';
  const params=url.searchParams;
  const cacheOnly=params.size<=3 && /^\?[a-z0-9_]+=[a-z0-9_.-]+(?:&[a-z0-9_]+=[a-z0-9_.-]+){0,2}$/i.test(url.search) &&
    [...params].every(([k,v])=>/^(?:v|ver|version|t|_t|_|timestamp)$/.test(k) &&
      params.getAll(k).length===1 && /^[a-zA-Z0-9_.-]{1,64}$/.test(v));
  return cacheOnly ? 'permitted' : 'unsupported_query';
}
function reviewAssetResponse(kind,request,responseStatusCode,responseHeaders) {
  if (request.method!=='GET' || responseStatusCode!==200 ||
      responseHeaders.some(h=>/^(?:refresh|location|content-disposition)$/i.test(h.name))) return false;
  const types=responseHeaders.filter(h=>/^content-type$/i.test(h.name));
  const format=kind==='script' ? /^(?:text|application)\/(?:javascript|x-javascript|ecmascript)(?:\s*;|$)/i :
    /^text\/css(?:\s*;|$)/i;
  return types.length===1 && format.test(types[0].value) && !/[\r\n,]/.test(types[0].value);
}

function reviewTraffic(documentURL) {
  const base=new URL(documentURL).origin;
  const declared=new Map(),used=new Set(),parsed=new Set(),loaded=new Set(),excluded=new Map();
  // Playwright routing and CDP parser evidence use separate sessions. Hold
  // the declared request paused until the first matching observation. A
  // later parser event can never redeem a script-created or repeated URL.
  const seenAssets=new Set(),awaitingParser=new Map();
  function observeParser(event,received,mainFrame) {
    const href=event.request?.url;
    if(!declared.has(href))return;
    const repeated=seenAssets.has(href);
    seenAssets.add(href);
    const kind=event.type==='Script'?'script':event.type==='Stylesheet'?'stylesheet':null;
    if(!repeated && received && mainFrame && event.frameId===mainFrame &&
       event.documentURL===documentURL && event.initiator?.type==='parser' && !event.initiator.stack &&
       event.initiator.url===documentURL && !event.redirectResponse && event.request.method==='GET' &&
       kind && declared.get(href)===kind)parsed.add(href);
    else parsed.delete(href);
    awaitingParser.get(href)?.();
  }
  async function awaitParser(href) {
    if(!declared.has(href) || used.has(href) || awaitingParser.has(href))return false;
    if(!seenAssets.has(href)){
      await new Promise(resolve=>{
        const done=()=>{
          clearTimeout(timer);
          awaitingParser.delete(href);
          resolve();
        };
        const timer=setTimeout(()=>{seenAssets.add(href);done();},200);
        awaitingParser.set(href,done);
      });
    }
    return parsed.has(href) && !used.has(href);
  }
  const rejectedScripts=[];
  // This observation is orthogonal to the parser authorization below.
  // The route may be delivered first on a second CDP session.
  const scripts=new Map();
  const scriptKey=href=>/^jquery(?:[.-](?:\d+|min|slim|js)){0,7}\.js$/i.test(new URL(href).pathname.split('/').pop())?'JQUERY':'OTHER';
  function record(href) {
    if(!scripts.has(href) && scripts.size<100)scripts.set(href,{});
    return scripts.get(href);
  }
  function observeAsset(e,received,frame){
    if(e.type!=='Script' || typeof e.request?.url!=='string')return;
    if(!URL.canParse(e.request.url) || new URL(e.request.url).origin!==base)return;
    const state=record(e.request.url);
    if(!state)return;
    const driver=e.initiator||{},origin=driver.url;
    const relation=identifier=>identifier===documentURL?'EXACT':!identifier?'NO_URL':
       URL.canParse(identifier) && new URL(identifier).origin===base?'LOCAL_OTHER':'NONLOCAL';
    const info={family:scriptKey(e.request.url),
      initiator:['parser','script','preload','other'].includes(driver.type)?driver.type:'UNKNOWN',
      stack:!driver.stack?'ABSENT':driver.stack.callFrames?.length || driver.stack.parent || driver.stack.parentId?'FRAMES':'EMPTY',
      document:relation(e.documentURL),source:relation(origin),
      main:Number(!!frame && frame===e.frameId),ready:Number(!!received),
      listed:Number(declared.get(e.request.url)==='script'),redirect:Number(!!e.redirectResponse),method_get:Number(e.request.method==='GET')};
    if(!state.event)state.event=info;
    else state.repeat=1;
    if(state.denial && !state.denial.observed)state.denial.late=1;
  }
  function reportScripts() {
    const groups=[];
    for(const [href,state] of scripts)if(state.denial){
      const hint=state.event||{family:scriptKey(href),initiator:'UNOBSERVED'};
      tally(groups,{...hint,denial:state.denial.reason,late:Number(!!state.denial.late),repeat:Number(!!state.repeat)});
    }
    return groups;
  }
  const summary={sandbox_opaque:1,declared_script:0,declared_stylesheet:0,blocked_asset_template:0,
    received_script:0,received_stylesheet:0,redirect_blocked:0,security_error:0,script_error:0,
    denied_requests:[],declaration_denials:[],script_exceptions:[],omitted:0};
  function tally(groups,fields) {
    const match=groups.find(item=>Object.keys(fields).every(key=>fields[key]===item[key]));
    if (match) match.count=Math.min(9999,match.count+1);
    else if (groups.length<24) groups.push({...fields,count:1});
    else summary.omitted++;
  }
  function classifyError(details) {
    // Sandboxed external scripts may carry the exception only in CDP
    // text. Match fixed tokens locally and discard all descriptions.
    const firstLine=(details.exception?.description || details.text || '').slice(0,128).replace(/^Uncaught /,'');
    const kind=/^(ReferenceError|TypeError|SecurityError|SyntaxError|RangeError|EvalError|URIError):/.exec(firstLine)?.[1] || 'other';
    const location=details.stackTrace?.callFrames?.[0]?.url || details.url;
    const source=loaded.has(location) ? 'native_script' : location===documentURL ? 'document' : 'unknown';
    const missing=/^ReferenceError: ([a-zA-Z_$][a-zA-Z0-9_$]{0,63}) is not defined(?:\r?\n|$)/.exec(firstLine)?.[1];
    const known=['jQuery','Zepto','Vue','layer','layui','axios','require','define','Swiper',
      'UE','UEditor','CKEDITOR','tinymce','MathJax','moment','dayjs','echarts','Handlebars','Mustache',
      'Sortable','CryptoJS','WebUploader','PDFJS','jPlayer','artDialog','Qiniu','SparkMD5','ClipboardJS'];
    const dependency=missing==='$' ? 'dollar' : known.includes(missing) ? missing : 'unclassified';
    const fields={source,kind,dependency};
    if (missing && source==='native_script') {
      // In-memory comparisons only. These hints never grant a network request.
      const id=missing.toLowerCase();
      const matches=rejectedScripts.filter(item=>item.stem===id || item.tokens.includes(id));
      fields.local_matches=matches.length;
      fields.correlation=matches.length>1 ? 'ambiguous' : !matches.length ? 'none' :
        matches[0].stem===id ? 'filename' : 'word_part';
      fields.denial=matches.length===1 ? matches[0].reason : 'unconfirmed';
    }
    tally(summary.script_exceptions,fields);
  }
  function discover(markup) {
    if (markup.length>3000000) return;
    // Suppress inert markup and strings in inline scripts before collecting
    // candidate references. CDP parser attribution is independently required.
    const source=markup.replace(/<!--[\s\S]*?(?:-->|$)|<(script|style|textarea|title|template|noscript)\b([^<>]{0,1600})>[\s\S]*?(?:<\/\1\s*>|$)/gi,
      (all,tag,attributes)=>tag?.toLowerCase()==='script' ? '<script'+attributes+'>' : '');
    const tags=source.match(/<(?:script|link)\b[^<>]{1,1600}>/gi)||[];
    if (tags.length>160) return;
    const references=new Map();
    for (const tag of tags) {
      const type=/^<script\b/i.test(tag) ? 'script' : 'stylesheet';
      if (type==='stylesheet' && !/\srel\s*=\s*["']stylesheet["']/i.test(tag)) continue;
      const ref=(type==='script' ? /\ssrc\s*=\s*["']([^"'<>]+)["']/i : /\shref\s*=\s*["']([^"'<>]+)["']/i).exec(tag);
      if (!ref) continue;
      const raw=ref[1].replace(/&amp;/g,'&');
      if (/[\\#\x00-\x20]|(?:^|\/)\.{1,2}\/|%/i.test(raw) || !URL.canParse(raw,documentURL)) {
        tally(summary.declaration_denials,{type,reason:'unsafe_reference'});
        continue;
      }
      const href=new URL(raw,documentURL).href;
      references.set(href,references.has(href) ? null : type);
    }
    for (const [href,type] of references) {
      if (!type) {
        excluded.set(href,'duplicate');
        tally(summary.declaration_denials,{type:'asset',reason:'duplicate'});
        continue;
      }
      const reason=reviewAssetPolicy(href,type,base);
      if (reason!=='permitted') {
        const url=new URL(href);
        if (type==='script' && !excluded.has(href) && reason==='action_path' &&
            /\.js$/i.test(url.pathname)) {
          const stem=url.pathname.split('/').pop().replace(/\.js$/i,'').replace(/(?:[._-](?:min|bundle|\d+))+$/i,'');
          const words=stem.replace(/([a-z])([A-Z])/g,'$1.$2');
          const tokens=(stem+'.'+words).toLowerCase().split(/[._-]+/);
          rejectedScripts.push({reason,stem:stem.toLowerCase(),tokens});
        }
        excluded.set(href,reason);
        summary.blocked_asset_template++;
        tally(summary.declaration_denials,{type,reason,...reviewAssetHint(url,reason)});
        continue;
      }
      if (declared.size>=64) {
        tally(summary.declaration_denials,{type,reason:'limit'});
        continue;
      }
      declared.set(href,type);
      summary['declared_'+type]++;
    }
  }
  function blocked(request) {
    const method=['GET','POST','PUT','DELETE','PATCH','OPTIONS','HEAD'].includes(request.method()) ? request.method() : 'other';
    const type=['xhr','fetch','script','stylesheet','document','image','websocket','ping'].includes(request.resourceType()) ?
      request.resourceType() : 'other';
    const url=new URL(request.url());
    // Segments can contain credentials and identifiers. Only emit a fixed
    // dictionary and small character classes. Query names and values stay local.
    const dictionary=['mooc2-ans','work','mark','list','library','review-work','js','css','common','static','assets'];
    const shape=url.origin!==base ? 'off_origin' : url.pathname.split('/').slice(1,7).map(s=>{
      if (dictionary.includes(s)) return s;
      const form=/^\d+$/.test(s)?'n':/^[A-Za-z]+$/.test(s)?'a':'x';
      return form+Math.min(s.length,64);
    }).join('/');
    const reason=!['script','stylesheet'].includes(type) ? 'network_gate' :
      excluded.get(url.href) || (!declared.has(url.href) ? 'undeclared' : declared.get(url.href)!==type ? 'type_mismatch' :
      used.has(url.href) ? 'already_used' : !parsed.has(url.href) ? 'non_parser' : 'network_gate');
    if(type==='script' && method==='GET' && url.origin===base && (declared.has(url.href)||excluded.has(url.href))){
      const saved=record(url.href);
      if(saved && !saved.denial)saved.denial={reason,observed:!!saved.event};
    }
    tally(summary.denied_requests,{method,type,shape,reason});
  }
  return {summary,declared,used,parsed,loaded,discover,blocked,classifyError,observeAsset,reportScripts,observeParser,awaitParser};
}
// Fetch.getResponseBody returns decoded bytes. Re-fulfill that same paused
// response: Chromium can ignore header edits on continueResponse after a read.
function reviewReplay(requestId,headers,body,policy) {
  const responseHeaders=[];
  for (const {name,value} of headers) {
    if (/^(?:set-cookie2?|link|report-to|reporting-endpoints|nel|content-encoding|content-length|transfer-encoding|cache-control|referrer-policy)$/i.test(name)) continue;
    // CDP can join duplicate field values with LF. Restore each enforcing
    // policy separately rather than replacing any server restriction.
    if (/^content-security-policy$/i.test(name)) {
      for (const part of value.split(/\r?\n/)) responseHeaders.push({name:'Content-Security-Policy',value:part});
    } else if (/^content-type$/i.test(name) && !body.base64Encoded) {
      responseHeaders.push({name,value:value.split(';')[0]+'; charset=utf-8'});
    } else responseHeaders.push({name,value});
  }
  responseHeaders.push({name:'Content-Security-Policy',value:policy},
    {name:'Referrer-Policy',value:'no-referrer'},{name:'Cache-Control',value:'no-store'});
  return {requestId,responseCode:200,responseHeaders,
    body:body.base64Encoded ? body.body : Buffer.from(body.body,'utf8').toString('base64')};
}

// Inspect only this already-sandboxed top document. No nested document,
// event body, student cell, source string or identifier is returned.
async function reviewShell(cdp,executionContextId,className,initial) {
  const objectGroup='native-review-shell';
  const evidence={available:0};
  try {
    const {result,exceptionDetails}=await cdp.send('Runtime.callFunctionOn',{
      executionContextId,objectGroup,arguments:[{value:className}],timeout:1200,
      functionDeclaration:String(function(label) {
        const parent=new URL(location.href);
        const visible=el=>el.getClientRects().length>0 && getComputedStyle(el).visibility==='visible' &&
          !el.closest('[hidden],[aria-hidden="true"]');
        const frames={total:0,visible:0,inert:0,inline:0,other:0,external:0,same_origin:0,known_work:0,
          work_equal:0,course_equal:0,account_equal:0,class_positive:0,bound_visible:0};
        for (const el of [...document.querySelectorAll('iframe,frame')].slice(0,48)) {
          frames.total++;
          const shown=visible(el);
          if (shown) frames.visible++;
          const raw=el.getAttribute('src')?.trim()||'';
          if (el.hasAttribute('srcdoc')) { frames.inline++; continue; }
          if (!raw || /^(?:#|about:blank)/i.test(raw)) { frames.inert++; continue; }
          if (!URL.canParse(raw,document.baseURI)) { frames.other++; continue; }
          const url=new URL(raw,document.baseURI);
          if (!/^https?:$/.test(url.protocol) || url.username || url.password) { frames.other++; continue; }
          if (url.origin!==parent.origin || url.protocol!=='https:') { frames.external++; continue; }
          frames.same_origin++;
          if (!url.pathname.startsWith('/mooc2-ans/work/')) continue;
          frames.known_work++;
          const single=names=>{
            const values=names.flatMap(name=>url.searchParams.getAll(name));
            return values.length===1 && /^[1-9]\d{0,19}$/.test(values[0]) ? values[0] : null;
          };
          const equal=(names,key)=>parent.searchParams.getAll(key).length===1 && single(names)===parent.searchParams.get(key) &&
            parent.searchParams.has(key);
          const work=equal(['id','workId','workid'],'id'),course=equal(['courseid','courseId'],'courseid');
          const account=equal(['cpi'],'cpi'),positive=!!single(['clazzid','clazzId','classId']);
          if (work) frames.work_equal++;
          if (course) frames.course_equal++;
          if (account) frames.account_equal++;
          if (positive) frames.class_positive++;
          if (shown && work && course && account && positive) frames.bound_visible++;
        }
        const tables=[...document.querySelectorAll('table,[role="table"],[role="grid"]')].slice(0,24);
        const visibleTables=tables.filter(visible);
        const shape={tables:tables.length,visible_tables:visibleTables.length,
          header:Number(visibleTables.some(t=>t.querySelector('thead,th,[role="columnheader"]'))),
          body:Number(visibleTables.some(t=>t.querySelector('tbody,[role="rowgroup"]'))),
          has_cells:Number(visibleTables.some(t=>t.querySelector('tbody td,[role="gridcell"],[role="cell"]'))),
          busy:0,empty:0,host:0,host_empty:0,host_visible:0,ready:Number(document.readyState==='complete')};
        for (const node of [...document.querySelectorAll('section,main,div,ul,ol,tbody,[role="status"],[aria-busy]')].slice(0,2000)) {
          const hint=(node.id+' '+node.className).slice(0,220);
          if (visible(node)) {
            if (node.getAttribute('aria-busy')==='true' || /loading|spinner|skeleton/i.test(hint)) shape.busy=1;
            if (/empty|nodata|no-data|no_result/i.test(hint)) shape.empty=1;
          }
          if (/(student|stu|review|mark|work|answer|submit)[-_]?(list|container|table|data|body|panel|box)/i.test(hint)) {
            shape.host=1;
            if (!node.childElementCount) shape.host_empty=1;
            if (visible(node)) shape.host_visible=1;
          }
        }
        const links=[...document.querySelectorAll('a[href]')].slice(0,600).filter(a=>visible(a) &&
          !a.closest('table,form,textarea,[role="grid"],[contenteditable]') &&
          a.innerText.trim()===label && /^(?:#|javascript:|$)/i.test(a.getAttribute('href').trim()));
        const anchor=links.length===1 ? links[0] : null;
        return {frames,shape,anchor};
      })
    });
    if (exceptionDetails || !result.objectId) return evidence;
    const read=(objectId,body,returnByValue=false)=>cdp.send('Runtime.callFunctionOn',{
      objectId,functionDeclaration:body,returnByValue,objectGroup,timeout:700
    });
    const snapshot=await read(result.objectId,'function(){return {frames:this.frames,shape:this.shape}}',true);
    if (snapshot.exceptionDetails || !snapshot.result.value) return evidence;
    const {frames,shape}=snapshot.result.value;
    shape.frames_changed=Number(frames.total!==initial.frames);
    shape.tables_changed=Number(shape.tables!==initial.tables);
    const events={checked:0,direct:0,ancestors:0,document:0,window:0,keyboard:0,change:0,ready:0};
    let node=(await read(result.objectId,'function(){return this.anchor}')).result;
    if (node.objectId) {
      for (let depth=0;depth<16 && node.objectId;depth++) {
        const scope=node.subtype==='node' ? depth===0 ? 'direct' : 'ancestors' : 'window';
        // DOMDebugger reports registrations in the object's own world.
        // Resolve the identical DOM node in the default world, without
        // evaluating any application code or calling any event handler.
        const target=scope==='window' ? (await cdp.send('Runtime.evaluate',{
          expression:'this',objectGroup,timeout:500
        })).result : (await cdp.send('DOM.resolveNode',{
          backendNodeId:(await cdp.send('DOM.describeNode',{objectId:node.objectId,depth:0})).node.backendNodeId,
          objectGroup
        })).object;
        const {listeners}=await cdp.send('DOMDebugger.getEventListeners',{objectId:target.objectId,depth:1,pierce:false});
        const documentNode=(await read(node.objectId,'function(){return this===document}',true)).result.value;
        for (const {type} of listeners.slice(0,128)) {
          if (/^(?:click|pointerup|mouseup|touchend)$/.test(type)) events[documentNode?'document':scope]++;
          if (/^(?:keydown|keyup)$/.test(type)) events.keyboard++;
          if (type==='change') events.change++;
          if (type==='DOMContentLoaded' || type==='load') events.ready++;
        }
        if (scope==='window') break;
        node=(await read(node.objectId,'function(){return this===document ? window : this.parentNode}')).result;
      }
      events.checked=1;
    }
    return {available:1,frames,shape,events};
  } catch { return evidence; }
  finally { await cdp.send('Runtime.releaseObjectGroup',{objectGroup}).catch(()=>{}); }
}
// Activate a single, re-identified inert class selector. No action, URL,
// argument or program is accepted from the caller. This phase is offline.
async function probeClassAnchor(cdp,contextId,title,label,target,optionGate,sourceBody,sources) {
  const objectGroup='review-class-control';
  const reject=()=>{throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Unique native class selector was not confirmed');};
  try {
    const {result,exceptionDetails}=await cdp.send('Runtime.callFunctionOn',{
      executionContextId:contextId,objectGroup,timeout:1000,
      arguments:[{value:title},{value:label},{value:target}],
      functionDeclaration:String(function(work,group,destination) {
        const locate=()=>{
          if (window.origin!=='null' || location.href!==destination || document.querySelector('base,input[type=password]')) return null;
          const visible=node=>node.getClientRects().length>0 && getComputedStyle(node).visibility==='visible' &&
            !node.closest('[hidden],[aria-hidden="true"],[inert],[aria-disabled="true"],[disabled]');
          const heading=[...document.querySelectorAll('h1,h2,h3,[role="heading"]')].filter(n=>
            visible(n) && !n.closest('table,form,[contenteditable]') && n.innerText.trim()===work);
          const links=[...document.querySelectorAll('a[href]')].filter(n=>visible(n) &&
            !n.closest('form,table,[contenteditable],[role="grid"]') && n.innerText.trim()===group);
          if (heading.length!==1 || links.length!==1) return null;
          const a=links[0],href=a.getAttribute('href').trim();
          if (!/^(?:#|javascript:\s*(?:void\s*\(\s*0\s*\))?\s*;?)?$/i.test(href) ||
              a.matches('[download],[target],[ping],[formaction]') || a.querySelector('a,button,form,input,select') ||
              /(?:save|submit|delete|update|publish|grade|score|批改|提交|打回|保存|删除)/i.test(
                [a.id,a.className,a.getAttribute('data-action'),a.title].join(' '))) return null;
          return a;
        };
        const anchor=locate();
        // Observe only this selector's controlled node or adjacent native
        // menu. Keep the original anchor and all identifiers in this world.
        const positive=value=>/^[1-9]\d{0,19}$/.test(value||'');
        const readHidden=()=>{
          const fields=[...document.querySelectorAll('input[type="hidden"]')].filter(n=>
            !n.closest('table,textarea,[contenteditable],[role="grid"]') &&
            [n.id,n.name].some(key=>['clazzid','clazzId','selectClassid'].includes(key)));
          const values=fields.map(node=>node.value);
          const positives=fields.filter(node=>positive(node.value));
          const fixed={fields:fields.length,zero:values.filter(v=>v==='0').length,
            blank:values.filter(v=>v==='').length,positive:positives.length,
            malformed:values.filter(v=>v!=='' && v!=='0' && !positive(v)).length};
          const unique=positives.length===1 && !fixed.malformed;
          return {fields,values,fixed,field:unique ? positives[0] : null,value:unique ? positives[0].value : null};
        };
        const initialClass=readHidden();
        const unchanged=(a,b)=>a.fields.length===b.fields.length &&
          a.fields.every((node,i)=>node===b.fields[i] && a.values[i]===b.values[i]);
        let candidate=null,activated=false,lockedHandler=null;
        // Only compare literal native statements. Never evaluate a handler or
        // return the URL, argument, attribute, hidden value or class label.
        const bind=(entry,menu,marked)=>{
          const current=readHidden();
          const stable=!!current.field && unchanged(initialClass,current);
          const signal={hidden_stable:Number(stable),selected_singleton:Number(marked),
            hidden_scope:current.fixed,hidden_changed:Number(!unchanged(initialClass,current)),
            attr_conflict:0,handler_conflict:0,handler_mismatch:0,href_conflict:0,handler_present:0,placeholder:0,
            own_equal:0,parent_equal:0,handler_equal:0,native_work_equal:0,conflict:0,
            selector_bound:0,native_mark_ready:0,offline_candidate:0};
          const keys=['data-clazzid','data-clazz-id','data-classid','data-class-id','clazzid','classid'];
          const same=(value,field)=>{
            if (!positive(value) || !stable || value!==current.value) {
              signal.conflict=1;
              signal[field==='handler_equal' ? 'handler_conflict' : field==='native_work_equal' ? 'href_conflict' : 'attr_conflict']=1;
            }
            else signal[field]=1;
          };
          const parent=entry.parentElement;
          const area=parent && parent!==menu && parent.children.length===1 ? [entry,parent] : [entry];
          for (const item of area) {
            const names=keys.filter(k=>item.hasAttribute(k));
            if (names.length>1) signal.conflict=signal.attr_conflict=1;
            if (names.length===1) same(item.getAttribute(names[0]),item===entry ? 'own_equal' : 'parent_equal');
          }
          const handlers=area.filter(n=>n.hasAttribute('onclick')).map(n=>n.getAttribute('onclick').trim());
          const raw=(entry.getAttribute('href')||'').trim();
          const placeholder=/^(?:#|javascript:\s*(?:void\s*\(\s*0\s*\))?\s*;?)?$/i.test(raw);
          signal.placeholder=Number(placeholder);
          if (!placeholder && /^javascript:/i.test(raw)) handlers.push(raw.slice(11).trim());
          else if (!placeholder) {
            const doc=new URL(destination);
            const dest=URL.canParse(raw,document.baseURI) ? new URL(raw,document.baseURI) : null;
            const scoped=dest && dest.protocol==='https:' && dest.origin===doc.origin &&
              !dest.username && !dest.password && !dest.hash && !/[#\\\s]/.test(raw) &&
              !entry.matches('[download],[ping],[target],[formaction]') && dest.pathname===doc.pathname &&
              [...doc.searchParams.keys()].every(k=>doc.searchParams.getAll(k).length===1 &&
                dest.searchParams.getAll(k).length===1 && (k==='clazzid' || dest.searchParams.get(k)===doc.searchParams.get(k))) &&
              dest.searchParams.size===doc.searchParams.size && ['courseid','cpi','id'].every(k=>positive(doc.searchParams.get(k)));
            if (scoped) same(dest.searchParams.get('clazzid'),'native_work_equal');
            else signal.conflict=signal.href_conflict=1;
          }
          signal.handler_present=Number(!!handlers.length);
          if (handlers.length>1) signal.conflict=signal.handler_conflict=1;
          if (handlers.length===1) {
            const match=/^(?:return[ \t]+)?(?:selectClass|selectClazz|changeClass|changeClazz|switchClass|switchClazz)\s*\(\s*(['"]?)([1-9]\d{0,19})\1\s*\)\s*;?$/.exec(handlers[0]);
            if (match) {
              same(match[2],'handler_equal');
              signal.handler_mismatch=signal.handler_conflict;
            }
            else signal.conflict=signal.handler_conflict=1;
          }
          const selector=marked && stable && !signal.conflict &&
            (signal.own_equal || signal.parent_equal || signal.handler_equal || signal.native_work_equal);
          signal.selector_bound=Number(!!selector);
          signal.native_mark_ready=Number(!!selector && !!signal.native_work_equal && !handlers.length);
          signal.offline_candidate=Number(stable && marked && placeholder && !signal.conflict && !handlers.length &&
            !entry.matches('[download],[target],[ping],[disabled],[aria-disabled="true"]'));
          return signal;
        };
        const shape=()=>{
          if (!anchor?.isConnected || window.origin!=='null' || location.href!==destination) return null;
          const visible=node=>node.getClientRects().length>0 && getComputedStyle(node).visibility==='visible' &&
            !node.closest('[hidden],[aria-hidden="true"],[inert]') &&
            (!node.checkVisibility || node.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));
          candidate=null;
          const root=anchor.parentElement;
          const excluded='table,form,textarea,[contenteditable],[role="grid"],[role="row"],[role="cell"]';
          const state={expanded:Number(anchor.getAttribute('aria-expanded')==='true' ||
              root?.getAttribute('aria-expanded')==='true'),controlled:0,adjacent:0,visible:0,
            items:0,matching:0,positive:0,conflict:0,selected:0};
          const scope=new Set();
          const control=anchor.getAttribute('aria-controls')||root?.getAttribute('aria-controls');
          if (control) {
            const nodes=document.querySelectorAll('#'+CSS.escape(control));
            if (nodes.length!==1) return state;
            scope.add(nodes[0]);
            state.controlled=1;
          } else {
            for (const pivot of [anchor,root]) {
              if (!pivot || pivot.matches('html,body,main') || !pivot.parentElement ||
                  pivot.parentElement.matches('html,body,main')) continue;
              for (const next of [pivot.nextElementSibling,pivot.previousElementSibling]) {
                if (!next || next.contains(anchor) || next.closest(excluded)) continue;
                const marker=(next.id+' '+next.className+' '+pivot.parentElement.className).slice(0,320);
                if (next.matches('[role="menu"],[role="listbox"]') ||
                    /(?:clazz|class|banji|dropdown|select|menu)/i.test(marker)) scope.add(next);
              }
            }
            state.adjacent=scope.size;
          }
          const attrs=['data-clazzid','data-clazz-id','data-classid','data-class-id','clazzid','classid'];
          const candidates=new Set();
          let owner;
          for (const menu of scope) {
            if (menu.closest(excluded) || menu.contains(anchor) || !visible(menu)) continue;
            state.visible++;
            owner=menu;
            const nodes=menu.querySelectorAll('a,div,span,li,b,em,strong,small,u,sup,sub,[role="option"],[role="menuitem"]');
            if (nodes.length>400) return null;
            for (const node of nodes) {
              if (!visible(node) || node.closest(excluded) || node.children.length ||
                  node.matches('[aria-disabled="true"],[disabled]')) continue;
              const entry=node.closest('a,li,[role="option"],[role="menuitem"],[data-classid],[data-clazzid],[data-class-id],[data-clazz-id]')||node;
              if (!menu.contains(entry) || entry===anchor || entry.querySelector('input,button,form,textarea,select')) continue;
              if (entry.innerText.trim() && entry.innerText.trim().length<=160) candidates.add(entry);
            }
          }
          state.items=candidates.size;
          for (const entry of candidates) {
            if (entry.innerText.trim()!==group) continue;
            state.matching++;
            if (entry.matches('[aria-selected="true"],[aria-checked="true"],.active,.selected,.current')) state.selected++;
            const ids=attrs.filter(name=>entry.hasAttribute(name)).map(name=>entry.getAttribute(name));
            if (ids.length===1 && /^[1-9]\d{0,19}$/.test(ids[0])) state.positive++;
            else if (ids.length) state.conflict++;
          }
          if (state.visible===1 && state.items===1 && state.matching===1) {
            candidate=[...candidates][0];
            state.binding=bind(candidate,owner,state.selected===1);
          }
          return state;
        };
        const refusal=state=>{
          if (!anchor?.isConnected || anchor.innerText.trim()!==group ||
              [...document.querySelectorAll('h1,h2,h3,[role="heading"]')].filter(n=>
                n.getClientRects().length && n.innerText.trim()===work && !n.closest('table,form,[role="grid"]')).length!==1) return 'DOM_CHANGED';
          const proof=state?.binding;
          if (!proof || !state.selected) return 'NOT_SINGLE_SELECTED';
          if (proof.hidden_changed) return 'HIDDEN_CHANGED';
          if (!proof.hidden_stable) return 'HIDDEN_SCOPE';
          if (proof.attr_conflict) return 'ATTRIBUTE_CONFLICT';
          if (proof.href_conflict || !proof.placeholder) return 'LINK_ACTION';
          if (proof.handler_mismatch) return 'HANDLER_SCOPE';
          // Unknown inline syntax never establishes identity. Only the exact
          // inert target's own registered click is eligible in the frozen tab.
          if (proof.handler_present && !candidate.hasAttribute('onclick')) return 'INLINE_HANDLER';
          // A programmatic click does not target a hover/focus handler or
          // a passive formatting child. Only inspect activation semantics;
          // arbitrary CSS names, tooltips and IDs are not action evidence.
          if (!candidate?.matches('a,li,div,span,[role="option"],[role="menuitem"]')) return 'UNSAFE_CONTROL:TAG';
          if (candidate.closest('form,table,[role="grid"],[contenteditable]:not([contenteditable="false"])')) return 'UNSAFE_CONTROL:CONTEXT';
          const unsafe=(node,part)=>{
            if (node.matches('[download],[target],[ping],[data-url],[data-href],[data-redirect]') ||
                (node!==candidate && node.matches('[href],[xlink\\:href]'))) return 'NAVIGATION';
            if (node.matches('[formaction],[formmethod],[formtarget],[form],[data-submit],[type="submit"],[type="reset"]')) return 'FORM';
            if (node.matches('[disabled],[aria-disabled="true"],[inert]')) return 'DISABLED';
            if (node!==candidate && (node.hasAttribute('onclick') || node.matches('a,button,label,summary,details,form,input,textarea,select,area,object,embed,iframe,[role="button"],[role="link"],[role="option"],[role="menuitem"]'))) return 'SECOND_ACTION';
            if (/^(?:save|submit|delete|update|publish|grade|score|returnwork|commit|批改|提交|打回|保存|删除)(?:$|[._:-])/i.test(
                node.getAttribute('data-action')?.trim()||'')) return 'WRITE_ACTION';
            if (part==='child' && !node.matches('span,em,strong,i,b,u,small,br,div,svg,path,use,img,sup,sub')) return 'CHILD_TYPE';
            return '';
          };
          const children=candidate.querySelectorAll('*');
          if (children.length>32) return 'UNSAFE_CONTROL:CHILD_LIMIT';
          for (const [node,part] of [[candidate,'self'],[candidate.parentElement,'parent'],...[...children].map(child=>[child,'child'])]) {
            if (!node) return 'UNSAFE_CONTROL:DETACHED';
            const reason=unsafe(node,part);
            if (reason) return 'UNSAFE_CONTROL:'+part+'_'+reason;
          }
          return 'READY';
        };
        return {anchor,shape,get option(){return candidate},
          async classTag(salt,body){
            const snapshot=readHidden();
            if (window.origin!=='null' || !snapshot.field || !unchanged(initialClass,snapshot) ||
                !candidate || candidate.getAttribute('onclick')!==lockedHandler) return null;
            const encode=async value=>{
              const bytes=new TextEncoder().encode(JSON.stringify([salt,value]));
              const digest=await crypto.subtle.digest('SHA-256',bytes);
              return [...new Uint8Array(digest)].map(v=>v.toString(16).padStart(2,'0')).join('');
            };
            const doc=new URL(destination),source=doc.searchParams.get('id');
            const value=snapshot.value;
            const evidence={raw_title:0,raw_group:0,raw_scope:0,raw_table:0,raw_pending:0,raw_review:0,live_review:0,
              hidden_source:0,attribute_source:0,handler_source:0,raw_handler_source:0,handler_class:0};
            const types={hidden:[],attribute:[],handler:[],raw_handler:[],native:[],raw_review:[],live_review:[]};
            const add=(bucket,id)=>{
              if (positive(id) && types[bucket].length<32 && !types[bucket].includes(id)) types[bucket].push(id);
            };
            const selected=entry=>entry.matches('[aria-selected="true"],[aria-checked="true"],.active,.selected,.current');
            const numbers=(node,type)=>{
              if (!node) return;
              const raw=node.getAttribute('onclick')||'';
              // Equality of a numeric literal is a hint, never permission.
              for (const m of raw.slice(0,1400).matchAll(/(?:^|[,(])\s*(['"]?)([1-9]\d{0,19})\1\s*(?=[,)])/g)) add(type,m[2]);
            };
            const one=(p,keys)=>{
              const all=keys.flatMap(key=>p.getAll(key));
              return all.length===1 && positive(all[0]) ? all[0] : null;
            };
            const native=(a,bucket)=>{
              const href=a?.getAttribute('href')?.trim();
              if (!href || !URL.canParse(href,destination) || /[#\\\s]/.test(href) ||
                  a.closest('form,[onclick],[contenteditable]') || a.matches('[ping],[download],[target]')) return;
              const url=new URL(href,destination),p=url.searchParams;
              if (url.protocol!=='https:' || url.origin!==doc.origin || url.username || url.password ||
                  new Set([...p.keys()].map(k=>k.toLowerCase())).size!==p.size ||
                  one(p,['courseid','courseId'])!==doc.searchParams.get('courseid') ||
                  one(p,['cpi'])!==doc.searchParams.get('cpi') ||
                  one(p,['clazzid','clazzId','classId'])!==value) return;
              if (bucket==='native' && url.pathname==='/mooc2-ans/work/mark') add(bucket,one(p,['id']));
              if (bucket!=='native' && url.pathname==='/mooc2-ans/work/library/review-work') add(bucket,one(p,['workId','workid']));
            };
            const withLabel=n=>n.textContent.trim()===group && !n.closest('table,form,[role="grid"],[contenteditable]');
            // Inert content from the single original response. Scripts never
            // enter the document, and template resources do not load.
            const inert=document.createElement('template');
            if (body && body.length<=3000000) inert.innerHTML=body;
            const sourceTree=inert.content;
            evidence.raw_title=Number([...sourceTree.querySelectorAll('h1,h2,h3,[role="heading"]')].filter(el=>
              !el.closest('table,[role="grid"],form') && el.textContent.trim()===work).length===1);
            const relevant=[...sourceTree.querySelectorAll('a,li,[role="option"],[role="menuitem"]')].slice(0,800).filter(withLabel);
            evidence.raw_group=Number(relevant.length>0);
            const classFields=[...sourceTree.querySelectorAll('input[type="hidden"]')].filter(n=>!n.closest('table,form textarea,[role="grid"]') &&
              [n.id,n.name].some(k=>['clazzid','clazzId','selectClassid'].includes(k)) && positive(n.value));
            evidence.raw_scope=Number(classFields.length===1 && classFields[0].value===value);
            const marked=relevant.filter(selected);
            if (marked.length===1) {
              numbers(marked[0],'raw_handler');
              native(marked[0],'native');
            }
            const collect=(root,kind)=>{
              for (const field of [...root.querySelectorAll('input[type="hidden"]')].slice(0,128)) {
                if (!field.closest('table,[role="grid"],[contenteditable]') &&
                    [field.name,field.id].some(k=>['id','workId','workid'].includes(k))) add('hidden',field.value);
              }
              for (const table of [...root.querySelectorAll('table')].slice(0,8)) {
                const headers=[...table.querySelectorAll('thead tr,tr:has(> th)')].filter(n=>n.closest('table')===table);
                if (headers.length!==1) continue;
                const headings=[...headers[0].cells].map(cell=>cell.textContent.trim());
                const groupColumns=headings.flatMap((t,i)=>/^(?:班级|所属班级|学生班级|班级名称)$/.test(t) ? [i] : []);
                if (groupColumns.length!==1 || !headings.some(t=>/^(?:姓名|学生姓名|学号|学生学号)$/.test(t)) ||
                    !headings.some(t=>/^(?:状态|批阅状态|提交状态|提交时间|操作)$/.test(t))) continue;
                if (kind==='raw_review') evidence.raw_table=1;
                for (const row of [...table.querySelectorAll('tbody>tr')].slice(0,200)) {
                  if (row.closest('table')!==table || row.cells.length!==headings.length ||
                      [...row.cells].some(cell=>cell.rowSpan!==1 || cell.colSpan!==1) ||
                      row.cells[groupColumns[0]].textContent.trim()!==group) continue;
                  const links=[...row.querySelectorAll('a[href]')].filter(a=>a.closest('tr')===row &&
                    /^(?:批阅|查看作答|查看答卷|查看作业)$/.test(a.textContent.trim()));
                  if (links.length!==1) continue;
                  native(links[0],kind);
                  if (kind==='raw_review' && [...row.cells].some(cell=>/^(?:待批|待批阅|待批改)$/.test(cell.textContent.trim()))) evidence.raw_pending=1;
                }
              }
            };
            collect(sourceTree,'raw_review');
            collect(document,'live_review');
            for (const node of [candidate,candidate.parentElement]) {
              if (!node) continue;
              for (const name of ['data-workid','data-work-id','workid','data-assignment-id']) add('attribute',node.getAttribute(name));
            }
            numbers(candidate,'handler');
            native(candidate,'native');
            evidence.handler_class=Number(types.handler.includes(value));
            const digests={};
            for (const [kind,values] of Object.entries(types)) {
              if (kind!=='native') evidence[kind+'_source']=Number(values.includes(source));
              digests[kind]=await Promise.all(values.map(encode));
            }
            // This assertion is sampled before dispatch from both the inert
            // original and the sandboxed document. A page-wide numeric match,
            // a handler argument or an arbitrary data attribute never suffices.
            const workInputs=root=>{
              const cells=[...root.querySelectorAll('input[type="hidden"]')].filter(n=>
                !n.closest('table,[role="grid"],[contenteditable]') &&
                [n.id,n.name].some(k=>['id','workId','workid'].includes(k)) && positive(n.value));
              const explicit=cells.filter(n=>[n.id,n.name].some(k=>['workId','workid'].includes(k)));
              const consistent=cells.length>0 && cells.length<=8 && new Set(cells.map(n=>n.value)).size===1;
              return {cells,explicit,consistent,one:consistent ? cells[0].value : null};
            };
            const raw=workInputs(sourceTree),live=workInputs(document);
            const exact=raw.one && raw.one===live.one && raw.one!==source && raw.one!==value &&
              !['courseid','cpi'].some(k=>doc.searchParams.get(k)===raw.one);
            // Retain the original singleton rule. Repeated representations
            // qualify only for the same explicit work ID in both trees.
            const duplicateSafe=raw.explicit.length>0 && live.explicit.length>0;
            const single=raw.cells.length===1 && live.cells.length===1;
            const headerSafe=!sourceTree.querySelector('input[type="password"],base[href]');
            const originalScope=exact && (single || duplicateSafe) && headerSafe &&
              evidence.raw_title && evidence.raw_group && evidence.raw_scope;
            const shape=info=>({fields:Math.min(info.cells.length,9),dedicated:Math.min(info.explicit.length,9),
              unique:Number(info.consistent)});
            // Compare declarations under this one random salt. Never return
            // native attribute names, script fragments, parameter values or
            // reusable tokens in any bridge response.
            const collectInputs=root=>{
              const entries=[...root.querySelectorAll('input[type="hidden"][name],input[type="hidden"][id],select[name]')];
              const map=new Map();
              if (entries.length>500) return map;
              for (const input of entries) {
                if (input.closest('table,textarea,[role="grid"],[contenteditable],template,[hidden][data-answer]')) continue;
                const name=input.name||input.id,raw=input.value;
                if (!/^[A-Za-z_][A-Za-z0-9_]{0,39}$/.test(name) || raw.length>96) continue;
                map.set(name,map.has(name) ? null : raw);
              }
              return map;
            };
            const rawControls=collectInputs(sourceTree),liveControls=collectInputs(document);
            const nativePairs=[],nativeKeys=[],declaredUrls=[],getForms=[];
            const declared=[...sourceTree.querySelectorAll('a[href]')].slice(0,400);
            for (const el of declared) {
              if (!withLabel(el) || !selected(el) || el.matches('[download],[ping],[target]') || el.closest('form,[onclick]')) continue;
              const raw=el.getAttribute('href').trim();
              if (!raw || !URL.canParse(raw,destination)) continue;
              const url=new URL(raw,destination);
              if (url.origin===doc.origin && url.pathname===doc.pathname && !url.hash && !url.username && !url.password) {
                declaredUrls.push(url.href);
              }
            }
            for (const form of [...sourceTree.querySelectorAll('form[action]')].slice(0,16)) {
              const action=form.getAttribute('action');
              if (!action || !URL.canParse(action,destination) || (form.getAttribute('method')||'get').trim().toLowerCase()!=='get') continue;
              const endpoint=new URL(action,destination);
              if (endpoint.origin!==doc.origin || endpoint.pathname!==doc.pathname || endpoint.search || endpoint.hash ||
                  endpoint.username || endpoint.password || form.querySelector('[formaction],[formmethod],input[type="password"],table,textarea')) continue;
              const fields=[...form.querySelectorAll('input[name],select[name],button[name]')];
              if (fields.length<4 || fields.length>24 || fields.some(n=>n.type!=='hidden' || n.disabled ||
                  n.closest('[disabled]') || !/^[A-Za-z][A-Za-z0-9_]{0,39}$/.test(n.name) || n.value.length>96)) continue;
              const pairs=fields.map(n=>[n.name,n.value]);
              if (new Set(pairs.map(([key])=>key.toLowerCase())).size!==pairs.length) continue;
              getForms.push(await Promise.all(pairs.map(pair=>encode(pair))));
            }
            // Authored field declarations are hints only. An inline string
            // or the literal text of a handler never authorizes a read.
            const scripts=[...sourceTree.querySelectorAll('script:not([src])')].slice(0,48)
              .map(s=>s.textContent.slice(0,18000)).join('\n').slice(0,220000);
            const declaredKeys=new Set();
            for (const match of scripts.matchAll(/(?:[?&]|^|["'])([A-Za-z_][A-Za-z0-9_]{0,39})\s*(?:=|["']\s*:)/gm)) {
              if (declaredKeys.size>=140) break;
              declaredKeys.add(match[1]);
            }
            for (const [key,val] of rawControls) {
              if (val===null || nativeKeys.length>=100 || !liveControls.has(key) || liveControls.get(key)===null) continue;
              nativeKeys.push(key);
              if (liveControls.get(key)===val) nativePairs.push([key,val]);
            }
            // Associate a stable field with a server-rendered read control.
            // Never execute a handler, inspect a student's row, or export a
            // control name, label, value or reusable identifier.
            const identify=root=>{
              const result=new Map();
              const inputs=[...root.querySelectorAll('input[type=hidden],select')];
              if (inputs.length>500) return result;
              for (const input of inputs) {
                const key=input.name||input.id;
                if (!key || !rawControls.has(key) || rawControls.get(key)!==input.value ||
                    input.closest('table,[role=grid],template,[contenteditable],fieldset[disabled]') ||
                    input.matches('[disabled],[form],[formaction],[formmethod]')) continue;
                let kind='control';
                if (input.closest('form')) {
                  const form=input.closest('form'),action=form.getAttribute('action');
                  kind='foreign';
                  if (action && URL.canParse(action,destination) && form.method==='get' &&
                      !form.matches('[onsubmit],[target]') && !form.querySelector('textarea,table,[formaction],[formmethod],input[type=password]')) {
                    const endpoint=new URL(action,destination);
                    if (endpoint.origin===doc.origin && endpoint.pathname===doc.pathname &&
                        !endpoint.username && !endpoint.password && !endpoint.search && !endpoint.hash) kind='get';
                  }
                }
                if (input.tagName==='SELECT' && !input.multiple && input.options.length>=2 && input.options.length<=12 &&
                    !input.disabled && !input.matches('[onchange],[onclick],[oninput]') && kind!=='foreign') {
                  const options=[...input.options],labels=options.map(o=>o.textContent.trim());
                  const choices=options.map(o=>o.value);
                  if (new Set(choices).size===choices.length && choices.every(v=>/^(?:|-1|[0-9]|true|false)$/.test(v)) &&
                      labels.every(t=>/^(?:全部|全部状态|已提交|未提交|已交|未交|待批阅|待批|已批阅|未批阅|已批|未批|升序|降序)$/.test(t))) {
                    if (labels.includes('已提交') && labels.includes('未提交')) kind='submission';
                    else if (labels.includes('已批阅') && labels.some(t=>['未批阅','待批阅'].includes(t))) kind='marking';
                    else if (labels.includes('升序') && labels.includes('降序')) kind='sorting';
                  }
                }
                result.set(key,result.has(key)?'conflict':kind);
              }
              return result;
            };
            // A custom selector may use a hidden native backing input.
            // Its state still requires independent, authored category labels
            // on the associated control, outside all editable/student areas.
            const labeledInputs=root=>{
              const map=new Map();
              for (const n of [...root.querySelectorAll('input[type=hidden][id]')].slice(0,128)) {
                if (!/^[A-Za-z][A-Za-z0-9_]{0,39}$/.test(n.id) || n.closest('form,table,[role=grid],textarea,[contenteditable]')) continue;
                const name=n.name||n.id;
                if (name!==n.id || !rawControls.has(name) || n.value!==rawControls.get(name)) continue;
                const regions=[...root.querySelectorAll('[role=listbox][aria-controls],[role=menu][aria-controls],[data-filter-for]')]
                  .filter(el=>(el.getAttribute('data-filter-for')||el.getAttribute('aria-controls'))===name);
                if (regions.length!==1 || regions[0].closest('form,table,[role=grid],[contenteditable]') ||
                    regions[0].querySelector('form,[formaction],button[type=submit],a[download],textarea,input')) continue;
                const labels=[...regions[0].querySelectorAll('[role=option],[role=menuitem],li')].map(el=>el.textContent.trim());
                if (labels.length<2 || labels.length>8 || new Set(labels).size!==labels.length) continue;
                if (labels.includes('已提交') && labels.includes('未提交') &&
                    labels.every(t=>['全部','全部状态','已提交','未提交'].includes(t))) map.set(name,'submission');
                if (labels.includes('已批阅') && labels.some(t=>['待批阅','未批阅'].includes(t)) &&
                    labels.every(t=>['全部','全部状态','已批阅','未批阅','待批阅'].includes(t))) map.set(name,'marking');
                if (labels.includes('升序') && labels.includes('降序') && labels.length===2) map.set(name,'sorting');
              }
              return map;
            };
            const authored=identify(sourceTree),rendered=identify(document);
            const labels=labeledInputs(sourceTree),activeLabels=labeledInputs(document);
            // collectInputs already requires a unique hidden/select pair in
            // both the inert source and the live document. Duplicate fields,
            // missing controls and changes do not enter nativePairs.
            const roles=[];
            for (const [key] of nativePairs) {
              const role=authored.get(key);
              const label=labels.get(key);
              const linked=role==='control' && rendered.get(key)===role && label && label===activeLabels.get(key);
              if (role) roles.push([await encode(key),role===rendered.get(key)?role:'conflict',linked?label:'absent']);
            }
            const roots=[...sourceTree.querySelectorAll('script:not([src])')].slice(0,48)
              .filter(n=>!n.matches('[type]:not([type="text/javascript"]):not([type="application/javascript"])') &&
                !n.closest('table,[role=grid],[contenteditable]') && n.textContent.length<=120000);
            const rawHandler=marked.length===1 && marked[0].getAttribute('onclick')===lockedHandler &&
              lockedHandler?.length<=160 ? lockedHandler : '';
            // These four fixed words are the only candidates. Inspect the
            // inert, authored page and live chrome, never answers or form
            // values. Retain only a role and a submit-button association.
            const stateUI=(root,key)=>{
              const matches=[...root.querySelectorAll('input,select,button')].filter(el=>
                (el.name||el.id)===key && !el.closest('table,[role=grid],template,[contenteditable],textarea'));
              if (matches.length!==1) return ['AMBIGUOUS','NONE','NONE'];
              const el=matches[0];
              const kind=el.matches('input[type=hidden]')?'HIDDEN':
                el.matches('input[type=checkbox],input[type=radio],select')?'CHOICE':
                el.matches('button,input[type=submit],input[type=button]')?'BUTTON':'OTHER';
              const owner=el.closest('form');
              let method='NONE';
              if (el.hasAttribute('form')) method='EXTERNAL';
              else if (owner) {
                method='OTHER';
                const raw=owner.getAttribute('action')||destination;
                if (URL.canParse(raw,destination)) {
                  const site=new URL(raw,destination);
                  if (site.origin===doc.origin && site.pathname===doc.pathname && !site.username && !site.password &&
                      !site.hash && !owner.querySelector('[formaction],[formmethod]')) {
                    method=owner.method==='get'?'MARK_GET':'NON_GET';
                  } else if (owner.method!=='get') method='NON_GET';
                }
              }
              const words=new Set();
              for (const n of [...root.querySelectorAll('label[for],[aria-controls],[data-filter-for]')].slice(0,160)) {
                if (![n.getAttribute('for'),n.getAttribute('aria-controls'),n.getAttribute('data-filter-for')].includes(key) ||
                    n.closest('table,[role=grid],[contenteditable],textarea,template')) continue;
                for (const cell of [n,...n.querySelectorAll('li,[role=option],[role=menuitem],option')].slice(0,18)) {
                  const word=cell.textContent.trim();
                  if (/^(?:已提交|未提交|已交|未交|待批阅|已批阅|提交|保存|提交成绩)$/.test(word)) words.add(word);
                }
              }
              const label=words.has('提交')||words.has('保存')||words.has('提交成绩')?'WRITE_LABEL':
                (words.has('已提交')&&words.has('未提交')) || (words.has('已交')&&words.has('未交'))?'SUBMISSION_FILTER':
                words.has('待批阅') && words.has('已批阅')?'REVIEW_FILTER':'NONE';
              return [kind,method,label];
            };
            const fixedStates=[];
            for (const [key] of nativePairs) {
              if (!/^(?:submit|commit)$/i.test(key)) continue;
              const raw=stateUI(sourceTree,key),live=stateUI(document,key);
              fixedStates.push([await encode(key),JSON.stringify(raw)===JSON.stringify(live) ? raw : ['CONFLICT','NONE','NONE']]);
            }
            const sourceForms={roles,fixedStates,rawHandler,bodyScripts:roots.map(n=>n.textContent).join('\n').slice(0,400000),sameControl:await Promise.all(nativePairs.map(encode)),
              declared:await Promise.all(nativeKeys.map(encode)),script:await Promise.all([...declaredKeys].map(encode)),
              selectedLink:await Promise.all(declaredUrls.slice(0,2).map(encode)),getForms};
            return {guard:await encode(value),evidence,digests,sourceForms,
              hiddenProof:{raw:shape(raw),live:shape(live),stable:Number(!!exact),safe:Number(headerSafe)},
              rawOne:raw.one ? await encode(raw.one) : null,liveOne:live.one ? await encode(live.one) : null,
              originalWork:originalScope ? await encode(raw.one) : null};
          },
          status(){
            const code=refusal(shape());
            if (code==='READY') lockedHandler=candidate.getAttribute('onclick');
            return code;
          },
          choose(locked) {
            if (activated || !anchor.isConnected || !locked || !locked.isConnected) return false;
            const state=shape();
            if (candidate!==locked || refusal(state)!=='READY' ||
                locked.getAttribute('onclick')!==lockedHandler) return false;
            activated=true;
            // Dispatch once offline. No handler source is evaluated here.
            HTMLElement.prototype.click.call(locked);
            return true;
          },
          finish(){
            const final=readHidden();
            return {hidden:final.fixed,changed:Number(!unchanged(initialClass,final)),
              positive_equal:Number(!!initialClass.value && initialClass.value===final.value),
              connected:Number(anchor.isConnected),same_label:Number(anchor.isConnected && anchor.innerText.trim()===group)};
          },
          activate(){
          if (!anchor || locate()!==anchor || !anchor.isConnected) return false;
          HTMLElement.prototype.click.call(anchor);
          return true;
        }};
      })
    });
    if (exceptionDetails || !result.objectId) reject();
    const call=(fun,returnByValue)=>cdp.send('Runtime.callFunctionOn',{
      objectId:result.objectId,functionDeclaration:fun,returnByValue,objectGroup,timeout:800
    });
    const node=(await call('function(){return this.anchor}',false)).result;
    if (!node.objectId) reject();
    const clickCount=async reference=>{
      const {node:{backendNodeId}}=await cdp.send('DOM.describeNode',{objectId:reference,depth:0});
      const {object}=await cdp.send('DOM.resolveNode',{backendNodeId,objectGroup});
      const {listeners}=await cdp.send('DOMDebugger.getEventListeners',{objectId:object.objectId,depth:1,pierce:false});
      return Math.min(32,listeners.filter(item=>item.type==='click').length);
    };
    if (await clickCount(node.objectId)!==1) reject();
    const read=async()=>{
      const outcome=await call('function(){return this.shape()}',true);
      if (outcome.exceptionDetails || !outcome.result.value) reject();
      return outcome.result.value;
    };
    const before=await read();
    const response=await call('function(){return this.activate()}',true);
    if (response.exceptionDetails || response.result.value!==true) reject();
    await new Promise(resolve=>setTimeout(resolve,650));
    const after=await read();
    const exposed=after.visible===1 && !before.visible;
    if (!exposed) delete after.binding;
    const option={activated:0,direct:0,reason:'NOT_EXPOSED'};
    if (optionGate && exposed) {
      const current=(await call('function(){return this.option}',false)).result;
      if (current.objectId) {
        option.direct=await clickCount(current.objectId);
        const status=await call('function(){return this.status()}',true);
        if (status.exceptionDetails || typeof status.result.value!=='string') reject();
        const [reason,detail]=status.result.value.split(':');
        option.reason=reason;
        if (reason==='UNSAFE_CONTROL') option.control_refusal=detail;
        if (option.reason==='READY' && option.direct!==1) option.reason='LISTENER_COUNT';
        if (option.reason==='READY') {
          const salt=crypto.randomBytes(24).toString('hex');
          const token=await cdp.send('Runtime.callFunctionOn',{objectId:result.objectId,
            functionDeclaration:'function(salt,body){return this.classTag(salt,body)}',arguments:[{value:salt},{value:sourceBody}],
            awaitPromise:true,returnByValue:true,objectGroup,timeout:800});
          const data=token.result.value;
          if (token.exceptionDetails || !/^[a-f0-9]{64}$/.test(data?.guard||'')) reject();
          const controls=nativeReadChain([...sources,data.sourceForms.bodyScripts],data.sourceForms.rawHandler);
          await optionGate(number=>hash([salt,number])===data.guard,number=>{
            const tag=hash([salt,number]);
            const evidence={...data.evidence,unique_native_hidden:Number(data.originalWork===tag),
              work_inputs:{...data.hiddenProof,raw_equal:Number(data.rawOne===tag),live_equal:Number(data.liveOne===tag)}};
            for (const [kind,values] of Object.entries(data.digests)) evidence[kind+'_target']=Number(values.includes(tag));
            return evidence;
          },(params,target)=>{
            const known=data.sourceForms;
            const tag=value=>hash([salt,value]);
            return {
              usage:controls,
              inspectState:key=>controls.facts(key,known.fixedStates.find(([digest])=>digest===tag(key))?.[1]),
              linked:key=>known.roles.find(([digest])=>digest===tag(key))?.[2]||'absent',
              role:key=>known.roles.find(([digest])=>digest===tag(key))?.[1]||'absent',
              field:(key,value)=>known.sameControl.includes(tag([key,value])) ? 'bound' :
                known.declared.includes(tag(key)) ? 'changed' : known.script.includes(tag(key)) ? 'literal' : 'unknown',
              exactLink:known.selectedLink.length===1 && known.selectedLink[0]===tag(target),
              exactForm:known.getForms.filter(form=>form.length===params.size &&
                [...params].every(pair=>form.includes(tag(pair)))).length===1
            };
          });
          const clicked=await clickCount(current.objectId)!==1 ? null :
            await cdp.send('Runtime.callFunctionOn',{objectId:result.objectId,
            functionDeclaration:'function(locked){return this.choose(locked)}',
            arguments:[{objectId:current.objectId}],returnByValue:true,objectGroup,timeout:900});
          if (!clicked || clicked.exceptionDetails || clicked.result.value!==true) option.reason='DOM_CHANGED';
          else {
            option.activated=1;
            option.reason='OBSERVED';
            await new Promise(resolve=>setTimeout(resolve,650));
          }
        }
      } else option.reason='NOT_SINGLE_SELECTED';
    }
    if (optionGate) {
      const readback=await call('function(){return this.finish()}',true);
      if (readback.exceptionDetails || !readback.result.value) reject();
      option.readback=readback.result.value;
    }
    return {before,after,...(optionGate?{option}:{}),opened:Number(exposed || (!before.expanded && after.expanded)),
      unique_positive_candidate:Number(exposed && after.matching===1 && after.positive===1 && !after.conflict)};
  } finally {
    await cdp.send('Runtime.releaseObjectGroup',{objectGroup}).catch(()=>{});
  }
}
async function classControlShape(cdp,contextId,label) {
  const {result,exceptionDetails}=await cdp.send('Runtime.callFunctionOn',{
    executionContextId:contextId,returnByValue:true,timeout:800,arguments:[{value:label}],
    functionDeclaration:String(function(group) {
      const visible=n=>n.getClientRects().length>0 && getComputedStyle(n).visibility==='visible' &&
        !n.closest('[hidden],[aria-hidden="true"],table,form,[contenteditable]');
      const controls=[...document.querySelectorAll('select,[role="listbox"],[role="menu"]')].filter(visible);
      const options=[...document.querySelectorAll('option,[role="option"],[role="menuitem"],li a[href]')].slice(0,500)
        .filter(el=>visible(el.tagName==='OPTION' ? el.closest('select')||el : el));
      const matching=options.filter(el=>el.innerText.trim()===group);
      return {menus:Math.min(controls.length,32),options:options.length,matching:matching.length,
        selected:matching.filter(n=>n.selected || n.getAttribute('aria-selected')==='true').length,
        frames:Math.min(document.querySelectorAll('iframe,frame').length,48),
        visible_frames:[...document.querySelectorAll('iframe,frame')].slice(0,48).filter(visible).length};
    })
  });
  if (exceptionDetails || !result.value) throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Isolated control scope changed');
  return result.value;
}
// Classify only response bytes already accepted by the parser-only gate.
// Never evaluate source, make a diagnostics request or return a key, stack,
// function name, URL, label, or value. Script hints cannot authorize by
// themselves; the independent semantic label must come from both DOM trees.
function nativeReadChain(scripts,handler) {
  const root=/^\s*(?:return\s+)?([A-Za-z_$][A-Za-z0-9_$]{0,63})\s*\([A-Za-z0-9_,\s'\x22]{0,120}\)\s*;?\s*$/.exec(handler||'');
  const snippets=[];
  if (root) {
    const entry=root[1],functions=new Map();
    for (const source of scripts) {
      if (!source || source.length>700000) continue;
      for (const m of source.matchAll(/\bfunction\s+([A-Za-z_$][A-Za-z0-9_$]{0,63})\s*\([^()]{0,350}\)\s*\{/g)) {
        if (functions.size>500) break;
        // A restricted straight-line string pattern is supporting evidence
        // only. It can never authorize a field of unfamiliar purpose.
        const start=m.index+m[0].length,at=source.slice(start,start+18000).indexOf('}');
        if (at<0) continue;
        const body=source.slice(start,start+at);
        if (/[{\\\x60]|\/\/|\/\*/.test(body)) continue;
        functions.set(m[1],functions.has(m[1]) ? null : body);
      }
    }
    const first=functions.get(entry);
    if (first) {
      snippets.push(first);
      for (const match of first.matchAll(/(?:^|;)\s*(?:return\s+)?([A-Za-z_$]\w{0,63})\s*\(/g)) {
        if (snippets.length<8 && functions.get(match[1])) snippets.push(functions.get(match[1]));
      }
    }
  }
  const inspectKey=key=>{
    if (!/^[A-Za-z_][A-Za-z0-9_]{0,39}$/.test(key)) return 'none';
    const getter=new RegExp(String.raw`(?:document\.getElementById\(\s*["']`+key+String.raw`["']\s*\)\.value|(?:jQuery|\$)\(\s*["']#`+key+String.raw`["']\s*\)\.val\(\s*\))`);
    const query=new RegExp('[?&]'+key+'=');
    let found='none';
    for (const body of snippets) {
      if (!getter.test(body)) continue;
      found='getter';
      if (!query.test(body)) continue;
      found='query';
      if (!/(?:window\.)?location(?:\.href\s*=|\.(?:assign|replace)\s*\()/.test(body) ||
          !/["'](?:\/mooc2-ans\/work\/)?mark\?/.test(body) ||
          /(?:fetch|XMLHttpRequest|ajax|\.post|\.submit|sendBeacon|eval|Function|\/save|\/delete|\/update)\b/i.test(body)) continue;
      const pair=new RegExp(String.raw`[?&]`+key+String.raw`=["']\s*\+\s*`+getter.source+String.raw`(?=\s*(?:\+|;|\)|$))`);
      if (pair.test(body)) return 'forward';
      const alias=new RegExp(String.raw`(?:^|;)\s*(?:const|let|var)\s+([A-Za-z_]\w{0,39})\s*=\s*`+getter.source+String.raw`\s*;`).exec(body)?.[1];
      if (alias && new RegExp('[?&]'+key+'=["\\x27]\\s*\\+\\s*'+alias+'(?=\\s*(?:\\+|;|\\)|$))').test(body) &&
          (body.match(new RegExp('\\b'+alias+'\\s*=(?!=)','g'))||[]).length===1) return 'forward';
    }
    return found;
  };
  // Single-pass, local syntactic evidence. Do not parse new URLs, issue
  // requests, invoke handlers or evaluate provider code. No result is used by
  // the read gate. Absence of a recognized write pattern is never permission.
  inspectKey.facts=(key,ui)=>{
    if (!/^(?:submit|commit)$/i.test(key) || !ui) return null;
    const [control,form,label]=ui;
    const field=/^submit$/i.test(key)?'SUBMIT':'COMMIT';
    const getter=new RegExp(String.raw`(?:document\.getElementById\(\s*["']`+key+String.raw`["']\s*\)\.value|(?:jQuery|\$)\(\s*["']#`+key+String.raw`["']\s*\)\.val\(\s*\))`);
    const query=new RegExp('[?&]'+key+'=');
    const setter=new RegExp(String.raw`(?:document\.getElementById\(\s*["']`+key+String.raw`["']\s*\)\.value\s*=(?!=)|(?:jQuery|\$)\(\s*["']#`+key+String.raw`["']\s*\)\.val\(\s*[^)\s])`);
    const write=/(?:\b(?:fetch|XMLHttpRequest|sendBeacon|markAction|checkPass|submitScore|saveScore|saveMark|submitMark)\s*\(|\.(?:ajax|post|submit|requestSubmit)\s*\(|\/(?:save|submit|delete|update|publish)\b)/i;
    const nav=/(?:\blocation(?:\.href)?\s*=(?!=)|\blocation\.(?:assign|replace)\s*\()/;
    const status=/(?:已提交|未提交|已交|未交|待批阅|已批阅)/;
    const statusCheck=body=>{
      const compare=expr=>new RegExp('(?:if|switch)\\s*\\(\\s*!?\\s*'+expr+'\\s*(?:[)=!<>])').test(body);
      if (compare(getter.source)) return true;
      const alias=new RegExp(String.raw`(?:^|;)\s*(?:var|let|const)\s+([A-Za-z_]\w{0,39})\s*=\s*`+getter.source+String.raw`\s*;`).exec(body)?.[1];
      return !!alias && compare(alias);
    };
    let called=0,sink=0,risk=0,changed=0,bypass=0,statusUse=0,otherGet=0,otherPost=0;
    for (const body of snippets) {
      if (!getter.test(body) || !query.test(body)) continue;
      called=1;
      if (nav.test(body)) sink=1;
      if (write.test(body)) risk=1;
      if (setter.test(body)) changed=1;
      if (/(?:\/work\/mark\?|["']mark\?)/.test(body)) bypass=1;
    }
    let scanned=0;
    for (const source of scripts) {
      if (!source || source.length>700000) continue;
      for (const m of source.matchAll(/\bfunction(?:\s+[A-Za-z_$]\w{0,63})?\s*\([^()]{0,350}\)\s*\{/g)) {
        if (++scanned>1600) break;
        const start=m.index+m[0].length,tail=source.slice(start,start+18000),end=tail.indexOf('}');
        if (end<0) continue;
        const frag=tail.slice(0,end);
        if (getter.test(frag) && status.test(frag) && statusCheck(frag)) statusUse=1;
        if (setter.test(frag)) changed=1;
        if (!getter.test(frag) || !query.test(frag)) continue;
        if (write.test(frag)) otherPost=1;
        if (!snippets.includes(frag) && nav.test(frag) && /\/work\/mark\?/.test(frag)) otherGet=1;
      }
    }
    const branch=risk?'WRITE_REF':called && sink && bypass?'MARK_ROUTE':called && sink?'NAV_QUERY':called?'QUERY_REF':'UNKNOWN';
    return {field,control,form,label,branch,changed,statusUse,otherGet,otherPost};
  };
  return inspectKey;

}
// This is an attempted navigation, never an authorization to follow it.
// A second document, alias collision or modified opaque field rules out a
// class-only transition. Return fixed counters only, including on failure.
function frozenReviewNavigation(source) {
  const original=new URL(source),query=original.searchParams;
  const counts={opt_get:0,opt_other:0,opt_nav:0,nav_get:0,nav_https:0,nav_origin:0,
    nav_mark:0,nav_list:0,nav_course:0,nav_cpi:0,nav_work:0,nav_class:0,nav_unique:0,nav_only_class:0,
    opt_xhr:0,opt_fetch:0,opt_asset:0,opt_external:0,opt_misc:0,opt_data_img:0,work_get:0};
  const unique=params=>new Set([...params.keys()].map(k=>k.toLowerCase())).size===params.size;
  const positive=value=>/^[1-9]\d{0,19}$/.test(value||'');
  let captured=null;
  const observe=(event,mainFrame,equalClass,compareWork,compareForm)=>{
    const get=event.request.method==='GET' && !event.request.hasPostData;
    const key=get ? 'opt_get' : 'opt_other';
    counts[key]=Math.min(200,counts[key]+1);
    if (event.type!=='Document' || event.frameId!==mainFrame) {
      if (!get) return;
      const url=URL.canParse(event.request.url) ? new URL(event.request.url) : null;
      // Chromium's local blocked-navigation error page declares data images.
      // They are browser observations, never provider HTTP requests.
      const group=event.type==='Image' && event.request.url.startsWith('data:image/') ? 'opt_data_img' :
        url?.origin!==original.origin ? 'opt_external' :
        event.type==='XHR' ? 'opt_xhr' : event.type==='Fetch' ? 'opt_fetch' :
        ['Script','Stylesheet','Image','Font','Media'].includes(event.type) ? 'opt_asset' : 'opt_misc';
      counts[group]=Math.min(200,counts[group]+1);
      if (url?.origin===original.origin && url.pathname.startsWith('/mooc2-ans/work/')) {
        counts.work_get=Math.min(200,counts.work_get+1);
      }
      return;
    }
    counts.opt_nav=Math.min(200,counts.opt_nav+1);
    if (counts.opt_nav!==1) {
      for (const key of Object.keys(counts)) if (key.startsWith('nav_')) counts[key]=0;
      delete counts.work_shape;
      delete counts.work_alias;
      delete counts.rest_same;
      delete counts.alias_bound;
      delete counts.binding;
      delete counts.template;
      delete counts.native_form;
      captured=null;
      return;
    }
    counts.nav_get=Number(get && !event.redirectResponse);
    if (!URL.canParse(event.request.url)) return;
    const url=new URL(event.request.url),p=url.searchParams;
    const matches=name=>p.getAll(name).length===1 && query.getAll(name).length===1 &&
      positive(query.get(name)) && p.get(name)===query.get(name);
    counts.nav_https=Number(url.protocol==='https:');
    counts.nav_origin=Number(url.origin===original.origin && !url.username && !url.password);
    counts.nav_mark=Number(url.pathname==='/mooc2-ans/work/mark');
    counts.nav_list=Number(url.pathname==='/mooc2-ans/work/list');
    counts.nav_course=Number(matches('courseid'));
    counts.nav_cpi=Number(matches('cpi'));
    counts.nav_work=Number(matches('id'));
    counts.nav_class=Number(p.getAll('clazzid').length===1 && positive(p.get('clazzid')) && equalClass(p.get('clazzid')));
    counts.nav_unique=Number(unique(p) && unique(query));
    // The native row uses id. Only workId/workid are attested elsewhere
    // in this teacher template. These are comparison labels, never builders.
    if (counts.nav_https && counts.nav_origin && counts.nav_mark) {
      const workShape=values=>{
        if (!values.length) return 'absent';
        if (values.length!==1) return 'duplicate';
        const [value]=values;
        if (!value) return 'empty';
        if (value==='0') return 'zero';
        if (!positive(value)) return 'unsupported';
        return value===query.get('id') ? 'equal' : 'different';
      };
      const direct=p.getAll('id');
      const aliases=['workId','workid'].flatMap(k=>p.getAll(k));
      counts.work_shape=workShape(direct);
      counts.work_alias=workShape(aliases);
      if (compareWork && counts.nav_get && counts.nav_class && counts.nav_course && counts.nav_cpi && counts.nav_unique &&
          ['different','equal'].includes(counts.work_shape) && counts.work_alias==='absent') {
        counts.binding=compareWork(direct[0]);
        const bodyless=!event.request.hasPostData && !event.redirectResponse;
        const allowedKeys=new Set([...query.keys(),...reviewKeys,'topicid','perspectiveType']);
        const unknown=[...p.keys()].filter(k=>!allowedKeys.has(k));
        const frozenFields=['evaluation','topicid','perspectiveType'];
        const validWire=url.href===event.request.url && !url.username && !url.password &&
          !event.request.url.includes('#') && event.request.url.length<=2600 &&
          /^[A-Za-z0-9]+=\d{0,20}(?:&[A-Za-z0-9]+=\d{0,20}){3,10}$/.test(url.search.slice(1));
        counts.template={wire:Number(validWire),unknown:Math.min(10,unknown.length),
          source_shape:Number(query.get('clazzid')==='0'),bodyless:Number(bodyless),
          scope_fixed:Number(frozenFields.every(k=>!p.has(k)||p.get(k)===query.get(k))),
          from_empty:Number(!p.has('from')||p.get('from')===''),
          extension_equal:Number([...p].every(([k,v])=>reviewKeys.includes(k) || ['topicid','perspectiveType'].includes(k) || v===query.get(k))),
          missing:Math.min(12,[...query.keys()].filter(k=>!p.has(k)).length),
          changed:Math.min(12,[...query.keys()].filter(k=>!['id','clazzid'].includes(k)&&p.has(k)&&p.get(k)!==query.get(k)).length)};
        if (compareForm && event.request.url.length<=2600 && p.size<=24) {
          const observed=compareForm(p,event.request.url);
          const summary={pairs:p.size,link:Number(observed.exactLink),form:Number(observed.exactForm),
            hidden:0,changed:0,literal:0,unknown:0,shape:0,read:0,forbidden:0,parts:[]};
          const cache=/^(?:v|_t|t|timestamp|_|version)$/;
          const harmless=/^(?:status|workStatus|reviewStatus|answerStatus|submitStatus|correctStatus|markStatus|selectClassid|selectClazzid|order|sort|sortType|orderBy|page|pages|size|pageSize|pageNum|start|end|isShow|showAll|showScore|isNew|type|workType|listType|showType|newMooc|hideHead|pageHeader|viewType|displayType|timestamp|t|_t|_|key|enc|enc2|openc|ut|search|keyword)$/;
          const action=/(?:save|submit|delete|update|remove|publish|upload|grade|revoke|callback|redirect|logout|token|credential|password|session|secret|modify|approve|insert|destroy|edit|write|returnwork|commit|dispatch|action|command|operation|handler|method|submit|scoreid|answerid|userid|studentid)/i;
          // Classification below is only for the fixed-vocabulary receipt.
          const purpose=key=>{
            if (/^(?:isSubmit|isSubmitted|isSubmited|isNotSubmitted|isUnSubmitted|isUnSubmittedWork|submitState|submitType|submissionStatus|showSubmitted|isShowSubmit|isShowSubmitted|isUnSubmit|isNotSubmit)$/.test(key)) return 'submission';
            if (/^(?:isGrade|isGraded|isUnGrade|isNotGrade|isShowGraded|gradeStatus|gradeState|gradeType|showGrade|isShowGrade|isMark|isMarked|isCorrect|isReview|isReviewed|markType|correctType|reviewType)$/.test(key)) return 'marking';
            if (/^(?:sortBy|orderType|sortField|orderField|sortDirection|orderDirection)$/.test(key)) return 'sorting';
            if (/^(?:isShowScore|isShowName|showName|isShowClass|isShowAll|isShowMark|isShowAnswer|isShowCorrect|showCorrect|showMark|isShowDetail|showDetail|isHide|isHidden|isOpen|isPreview|isNewVersion|isMooc|isNewMooc|isFromMooc|isFromCourse|isFromExam|isExam|isGroup|isGroupWork|isTeam|isTeamWork|isAnonymous|anonymous|isRandom|isMulti|isMobile|isTeacher|isRead|isReadOnly|isView|isBatch|isSimple|isCloud|isOnline|isOffline|isPaper|isCommon|isExamWork|isCommonWork|isNewWork|isNormal|isPersonal|isClass|isPractice|isDiscuss)$/.test(key)) return 'mode';
            if (/^(?:pageIndex|currentPage|currentPageNum|curPage|pageNo|limit|offset|pageCount|totalPage|totalCount)$/.test(key)) return 'paging';
            if (/^(?:searchName|searchKey|searchWord|searchValue|searchText|startTime|endTime|startDate|endDate|submitTime|submitStartTime|submitEndTime|scoreStart|scoreEnd|minScore|maxScore|scoreStatus|scoreType|scoreRange|correctState)$/.test(key)) return 'filter';
            if (/(?:token|credential|password|session|secret|sign|auth|encrypt|cookie|ticket|nonce|salt|^enc)/i.test(key)) return 'credential';
            if (/(?:userid|studentid|answerid|scoreid|personid|account|^uid$|^stuId$)/i.test(key)) return 'identity';
            if (action.test(key)) return 'action';
            if (/(?:submit|grade|score|correct|mark|review|answer)/i.test(key)) return 'assessment';
            if (/(?:show|display|view|mode|type|^is[A-Z]|^has[A-Z]|^can[A-Z])/i.test(key)) return 'flag';
            if (/(?:search|sort|order|filter|time|status|group|class|clazz|page|state|name|query)/i.test(key)) return 'hint';
            return 'other';
          };
          const roles=new Map(unknown.map(key=>[key,observed.role(key)]));
          const uses=new Map(unknown.map(key=>[key,observed.usage(key)]));
          // Only a real class selection can populate this state. Its
          // actual bodyless GET is captured while the tab is frozen. Compare
          // the entire unchanged provider state; never generate a destination
          // or grant authority from a caller-supplied field or arbitrary URL.
          const sensitive=/(?:^_|(?:user|student|person|staff|answer|score|account|teacher|author|owner|member|operator|login)id|^uid$|^sid$|^stuid$|^stu$|^user$|^account$|^admin$|^mode$|^op$|^do$|^cmd$|^task$|ticket|session|credential|password|token|cookie|auth|secret|signature|nonce|callback|redirect|url|^enc|impersonat|switchuser|switchaccount|changepassword)/i;
          const menuShape=bodyless && counts.nav_get && counts.nav_mark && counts.nav_origin && counts.nav_https &&
            counts.nav_course && counts.nav_cpi && counts.nav_class && counts.nav_unique &&
            counts.template.source_shape && counts.template.scope_fixed && counts.template.from_empty &&
            !counts.template.changed && unknown.length>0 && unknown.length<=10;
          const boundControl=k=>roles.get(k)==='control' && observed.field(k,p.get(k))==='bound';
          const echoed=k=>['query','forward'].includes(uses.get(k));
          const scalar=k=>/^(?:|[0-9]{1,20}|-1|true|false)$/.test(p.get(k));
          // A blank roster selector carries no alternate identity. Only the
          // original, unchanged empty control in the same observed native
          // request qualifies. A user ID, account switch, credential or return
          // target is still forbidden even when its transmitted value is empty.
          const blankSelector=k=>menuShape && boundControl(k) && echoed(k) && p.get(k)==='' &&
            purpose(k)==='other' && /^[A-Za-z][A-Za-z0-9]{0,36}id$/i.test(k) &&
            /(?:teacher|staff|owner|operator|member)id$/i.test(k) &&
            !/(?:switch|change|assign|impersonat|login|session|account|credential|ticket|token|redirect|callback|logout|url|^enc)/i.test(k);
          // The empty destination slot cannot carry a URL. Require an
          // authored, unchanged, query-bound control for this frozen event;
          // never exempt a mixed identity, credential or operation field.
          const emptyReturn=k=>menuShape && boundControl(k) && echoed(k) && p.get(k)==='' &&
            purpose(k)==='other' && /^[A-Za-z][A-Za-z0-9_]{0,37}id$/i.test(k) && /url/i.test(k) &&
            !sensitive.test(k.replace(/url/i,'')) &&
            !action.test(k.replace(/url/i,'')) &&
            !/(?:switch|login|logout|impersonat|password|secret|stateToken|impersonate|credential|auth|nonce|user|student|teacher|admin|account|session|cookie|ticket)/i.test(k);
          const protectedField=k=>sensitive.test(k) && !blankSelector(k) && !emptyReturn(k);
          const classState=menuShape && unknown.some(echoed) &&
            unknown.every(k=>boundControl(k) && scalar(k) && !protectedField(k));
          // Check actual operations, not a shared substring of a stable
          // boolean. The state test is per-control; a separate missing or
          // unsafe filter cannot turn an inert switch into a write command.
          const command=/^(?:submit|commit|post|send|save|doSubmit|doCommit|autoSubmit|autoCommit|batchSubmit|batchCommit|submitAll|commitAll|submitNow|commitNow|submitNext|commitNext)$/i;
          const menuState=k=>menuShape && echoed(k) && boundControl(k) && !protectedField(k) &&
            /^(?:true|false)$/.test(p.get(k)) && /(?:submit|commit)/i.test(k) && !command.test(k) &&
            !/^(?:submit|commit)(?:work|answer|result|paper|task|record|assignment|homework|form|data|review|request|change|comment|batch|all|now|next|grade|score)$/i.test(k) &&
            !action.test(k.replace(/(?:submit(?:ted|ed)?|commit(?:ted)?)/i,'')) &&
            !/^(?:do|post|send|save|set|apply|auto|execute|force|run|go|invoke|batch|trigger|confirm|dispatch|perform|replay|re)(?:submit|commit)|(?:submit|commit)(?:now|all|next|immediate|batch|score|grade|publish|finalize|confirm|mutate)$/i.test(k);
          // Failure-only vocabulary. Never attach a regex capture, key,
          // URL, script or parameter value to a bridge error or log.
          const stateReason=k=>{
            if (protectedField(k)) {
              const hit=sensitive.exec(k)?.[0]?.toLowerCase();
              if (hit==='token') return 'TOKEN';
              if (['ticket','credential','password','cookie','auth','secret','signature','nonce','enc'].includes(hit)) return 'AUTH';
              if (hit==='session') return 'SESSION';
              if (['userid','studentid','personid','accountid','loginid','uid','stuid'].includes(hit)) return 'IDENTITY';
              if (hit==='sid') return 'SCOPE_ALIAS';
              if (['answerid','scoreid'].includes(hit)) return 'RECORD';
              if (['teacherid','staffid','ownerid','operatorid','memberid'].includes(hit)) return 'ACTOR';
              if (/^(?:switchuser|switchaccount|impersonat|changepassword)$/.test(hit||'')) return 'SWITCH';
              if (/^(?:callback|redirect|url)$/.test(hit||'')) return 'REDIRECT';
              if (hit==='_') return 'RESERVED';
              return 'SENSITIVE';
            }
            if (!blockedKey(k)) return 'PASS';
            if (command.test(k)) {
              if (/^(?:submit|commit)$/i.test(k) && menuShape && boundControl(k) && echoed(k)) {
                if (p.get(k)==='true') return 'ACTIVE';
                if (p.get(k)==='false') return 'INACTIVE';
              }
              return 'BARE';
            }
            if (/^(?:submit|commit)(?:work|answer|result|paper|task|record|assignment|homework|form|data|review|request|change|comment|batch|all|now|next|grade|score)$/i.test(k)) return 'OPERATION';
            if (!/(?:submit|commit)/i.test(k)) return 'MUTATION';
            const tail=k.replace(/(?:submit(?:ted|ed)?|commit(?:ted)?)/i,'');
            if (action.test(tail)) {
              if (/grade/i.test(tail)) return 'SECOND_GRADE';
              if (/save|update|edit|write|approve|publish|modify|insert/i.test(tail)) return 'SECOND_CHANGE';
              if (/action|command|operation|method|handler/i.test(tail)) return 'SECOND_COMMAND';
              return 'SECOND';
            }
            if (/score|grade/i.test(k)) return 'SCORE';
            if (/^(?:do|post|send|save|set|apply|auto|execute|force|run|go|invoke|batch|trigger|confirm|dispatch|perform|replay|re)(?:submit|commit)/i.test(k)) return 'VERB_PREFIX';
            if (/(?:submit|commit)(?:now|all|next|immediate|batch|publish|finalize|confirm|mutate)$/i.test(k)) return 'VERB_SUFFIX';
            return 'OTHER_ACTION';
          };
          // Only the literal inactive state can be carried by a bare
          // submission switch. Its sibling must be the observed empty return
          // field from this same class click. Never strip, add or flip a bit.
          const dormant=k=>classState && /^(?:submit|commit)$/i.test(k) &&
            p.get(k)==='false' && echoed(k) && boundControl(k) &&
            unknown.filter(emptyReturn).length===1;
          const fromLabel=k=>roles.get(k)==='control' && observed.linked(k)===purpose(k) && uses.get(k)==='forward';
          const nativeFilter=k=>dormant(k) || emptyReturn(k) || menuState(k) || (roles.get(k)===purpose(k) || fromLabel(k)) &&
            ['submission','marking','sorting'].includes(purpose(k));
          const blockedKey=k=>k!=='submitStatus' && action.test(k) && !nativeFilter(k);
          const forbidden=[...p.keys()].some(blockedKey);
          const canonical=(url.href===event.request.url && !url.hash && !event.request.url.includes('#') &&
            !url.username && !url.password && /^[A-Za-z_][A-Za-z0-9_]{0,39}=[A-Za-z0-9_.~-]{0,96}(?:&[A-Za-z_][A-Za-z0-9_]{0,39}=[A-Za-z0-9_.~-]{0,96}){3,23}$/.test(url.search.slice(1)));
          const allSafe=canonical && !forbidden;
          const proof=[bodyless,counts.nav_https,counts.nav_origin,counts.nav_mark,counts.nav_get,counts.nav_unique,
            counts.nav_course,counts.nav_cpi,counts.nav_class,counts.template.source_shape,counts.template.scope_fixed,
            counts.template.from_empty,!counts.template.changed,unknown.length>0 && unknown.length<=10,canonical,!forbidden];
          summary.checks=proof.map(Number).join('');
          const filterOnly=/^(?:status|workStatus|reviewStatus|answerStatus|submitStatus|correctStatus|markStatus|order|sort|sortType|page|pages|size|pageSize|pageNum|showAll|isNew|workType|listType|viewType|displayType|newMooc|hideHead|pageHeader)$/;
          const standard=[...reviewKeys,'topicid','perspectiveType'];
          const slots=[...query.keys()].map(name=>({
            key:standard.includes(name) ? name : 'extension',
            state:!p.has(name) ? 'missing' : p.get(name)===query.get(name) ? 'same' :
              ['id','clazzid'].includes(name) ? 'bound' : 'changed'
          }));
          summary.slots=slots;
          const assigned=[];
          for (const k of unknown) {
            const v=p.get(k),where=observed.field(k,v);
            const name=harmless.test(k) ? k : 'other';
            const shape=!v ? 'blank' : /^\d{1,20}$/.test(v) ? 'number' :
              /^-\d{1,4}$/.test(v) ? 'minus' : /^(?:true|false)$/.test(v) ? 'boolean' :
              /^[A-Za-z0-9_.~-]{1,96}$/.test(v) ? 'text' : 'unsupported';
            summary[where==='bound' ? 'hidden' : where]++;
            const role=roles.get(k),semantic=purpose(k);
            const usage=uses.get(k),attached=observed.linked(k);
            const disposition=!v?'empty':/^(?:true|false)$/.test(v)?'logical':
              /^(?:0|1|-1)$/.test(v)?'switch_number':/^\d{1,7}$/.test(v)?'counter':'opaque';
            const kind=semantic==='action' ?
              (/submit|commit/i.test(k)?'submission_term':/grade/i.test(k)?'marking_term':
               /publish|revoke|returnwork|dispatch/i.test(k)?'release_term':/edit|modify|save|update|write|approve|insert|upload/i.test(k)?'change_term':
               /action|command|operation|handler|method/i.test(k)?'command_term':'blocked') :
              /^(?:[a-z]\w*)?(?:ID|Id|id)$/.test(k)?'identifier':
              /^(?:is|has|show|hide|can|allow|need|enable|disable|open|use)[A-Z]/.test(k)?'switch':
              /^(?:.*)(?:Type|Kind|Mode|Style|Flag|Level)$/.test(k)?'display':
              /(?:status|state|order|sort|page|filter|search|find|query|time|date|range|max|min|begin|end)/i.test(k)?'search_term':'unclassified';
            const steps=[boundControl(k),echoed(k),scalar(k),!protectedField(k),!blockedKey(k)];
            if (blockedKey(k) && /^(?:submit|commit)$/i.test(k) && where==='bound' &&
                /^true$/.test(v) && menuShape && echoed(k) && counts.nav_mark && counts.nav_origin &&
                counts.template.bodyless && observed.inspectState) {
              const profile=observed.inspectState(k);
              if (profile) summary.native_scope=profile;
            }
            const cause=stateReason(k);
            summary.parts.push({name,shape,where,semantic,role,kind,usage,disposition,attached,cause,checks:steps.map(Number).join('')});
            const labeled=where==='bound' && nativeFilter(k) && /^(?:|[0-9]|-1|true|false)$/.test(v);
            const typed=where==='bound' && ((role==='get' && observed.exactForm) ||
               (role==='control' && usage==='forward')) &&
              ((/^(?:isShowScore|isShowName|isShowClass|isShowAll|isShowDetail|isNewVersion|isNewMooc|isReadOnly)$/.test(k) &&
                /^(?:true|false|0|1)$/.test(v)) ||
               (/^(?:currentPage|pageIndex|pageNo|offset|limit)$/.test(k) && /^(?:0|[1-9]\d{0,4})$/.test(v)) ||
               (/^(?:searchName|searchKey|searchWord|searchValue|searchText|startTime|endTime|startDate|endDate)$/.test(k) && !v));
            const definite=where==='bound' && filterOnly.test(k) &&
              /^(?:|0|[1-9]\d{0,7}|-1|true|false)$/.test(v);
            const time=cache.test(k) && /^(?:\d{10}|\d{13})$/.test(v) && Math.abs(Date.now()-Number(v.padEnd(13,'0')))<120000;
            const allow=definite || time || labeled || typed || classState;
            assigned.push(allow);
            summary.parts.at(-1).checks+=Number(allow);
          }
          summary.shape=Number(allSafe);
          summary.forbidden=Number(forbidden);
          // All fields must be accounted for by one frozen native event.
          const exactEvidence=observed.exactLink || observed.exactForm;
          summary.read=Number(allSafe && unknown.length<=10 && !counts.template.changed &&
            ((!unknown.length && validWire) || (unknown.length>0 &&
             (assigned.every(Boolean) || (exactEvidence && unknown.every(k=>filterOnly.test(k) &&
                 /^(?:|0|[1-9]\d{0,7}|-1|true|false)$/.test(p.get(k))))))));
          counts.native_form=summary;
        }
        if (counts.binding.unique_native_hidden && bodyless) captured=event.request.url;
      }
      const originalFields=[...query.keys()].filter(k=>!['clazzid','id'].includes(k));
      const targetFields=[...p.keys()].filter(k=>!['clazzid','id','workId','workid'].includes(k));
      counts.rest_same=Number(counts.nav_unique && originalFields.length===targetFields.length &&
        originalFields.every(k=>p.get(k)===query.get(k)));
      // A conflicting or additional alias must not be treated as a match,
      // even when one of the two independently equals the assignment.
      counts.alias_bound=Number(counts.nav_get && !url.href.includes('#') && counts.nav_course &&
        counts.nav_cpi && counts.nav_class && counts.rest_same && query.get('clazzid')==='0' &&
        counts.work_shape==='absent' && counts.work_alias==='equal' && positive(query.get('id')) &&
        !query.has('workId') && !query.has('workid') && p.size===query.size);
    }
    counts.nav_only_class=Number(counts.nav_get && counts.nav_https && counts.nav_origin && counts.nav_mark &&
      counts.nav_course && counts.nav_cpi && counts.nav_work && counts.nav_class && counts.nav_unique &&
      !url.hash && !url.href.includes('#') && p.size===query.size && query.get('clazzid')==='0' &&
      [...query].every(([name,value])=>p.has(name) && (name==='clazzid' || p.get(name)===value)));
  };
  function take() {
    // A private one-shot capability for a fresh, source-bound read only.
    // The caller never supplies this string. No URL/key is constructed.
    const raw=captured;
    captured=null;
    const refusal=code=>{counts.roster_refusal=code;return null;};
    if (counts.opt_nav!==1 || counts.opt_get-counts.opt_data_img!==1 || counts.opt_other ||
        counts.opt_asset || counts.opt_fetch || counts.opt_xhr || counts.opt_external || counts.opt_misc) return refusal('TRAFFIC');
    if (!counts.nav_https || !counts.nav_origin || !counts.nav_mark || !counts.nav_unique ||
        !counts.nav_get || !counts.nav_course || !counts.nav_cpi || !counts.nav_class ||
        counts.work_shape!=='different' || counts.work_alias!=='absent' || !counts.template?.source_shape) return refusal('NATIVE_SCOPE');
    const proof=counts.binding?.work_inputs,wire=counts.template;
    if (!proof?.safe) return refusal('SOURCE_TEMPLATE');
    if (!proof.raw.fields || !proof.live.fields) return refusal('HIDDEN_MISSING');
    if (!proof.raw.unique || !proof.live.unique) return refusal('HIDDEN_AMBIGUOUS');
    if (!proof.raw_equal || !proof.live_equal || !proof.stable) return refusal('HIDDEN_CHANGED');
    if (!counts.binding.unique_native_hidden || !counts.binding.hidden_target || counts.binding.hidden_source) return refusal('HIDDEN_ROLE');
    if (!raw || !wire.bodyless) return refusal('DOCUMENT_METHOD');
    const native=counts.native_form;
    const supported=native?.read && native.shape && !native.forbidden && !wire.changed;
    if (!wire.wire && !supported) return refusal('QUERY_FORM');
    if (wire.unknown && !supported) return refusal('UNKNOWN_FIELD');
    if (!wire.scope_fixed) return refusal('SCOPE_FIELD');
    if (!wire.from_empty) return refusal('SOURCE_FIELD');
    if (!wire.extension_equal && !supported) return refusal('OPAQUE_FIELD');
    if (wire.changed) return refusal('OPAQUE_FIELD');
    return raw;
  }
  return {counts,observe,take};
}

// The service exposes no URL argument, privileged answer URL, student ID,
// page ID or grading handle here. A later row read must resolve afresh
// against the same teacher account, source row, assignment and native link.
// Observe native roster bootstrap without replaying transport or copying a
// session. Keep no free-form path, body, query name, script or identifier.
function rosterRequests(href,traffic,mainFrameId,initial=null) {
  const doc=new URL(href),scope=doc.searchParams,groups=[];
  const result={groups,omitted:0,gate:'UNOBSERVED',attempts:0,read_get:0,closed:0};
  const scripts=new Map();
  let budget=4000000,approved=null,intercepted=null,consumed=false;
  let approvedId=null,unsafe=false,issuer=null;
  result.wire_block='NONE';
  result.route_seen=0;
  result.route_first=0;
  result.route_aborted=0;
  function declare(url,body) {
    if (scripts.size>=40 || !body?.body || body.body.length>2000000) return;
    const js=body.base64Encoded?Buffer.from(body.body,'base64').toString('utf8'):body.body;
    if (js.length<=budget) {budget-=js.length;scripts.set(url,js);}
  }
  const words=new Set(['mooc2-ans','work','mark','list','review','answer','submit','class','clazz','student','students',
    'get','query','read','ajax','library','workList','getStudentList','studentList','getWorkList','markList',
    'getMarkList','getWorkStudentList','workStudentList','getAnswerList','answerList','getWorkAnswerList',
    'getWorkMarkList','workMarkList','reviewList','getReviewList','getClazzList','clazzList','getClassList']);
  const known=new Set(['courseid','courseId','cpi','id','workId','workid','clazzid','clazzId','classId','selectClassid',
    'page','pages','pageNo','pageSize','size','status','search','keyword','submit','evaluation','isSubmit','filter',
    'topicid','v','perspectiveType','type','order','sort','pageNum','workStatus','markStatus','submitStatus','_']);
  const binding=(fields,names,key)=>{
    const values=names.flatMap(n=>fields.getAll(n));
    if (!values.length) return 'absent';
    if (values.length!==1) return 'duplicate';
    return values[0]===scope.get(key) ? 'match' : !values[0]?'empty':values[0]==='0'?'zero':'different';
  };
  function assess(event,url,frames) {
    const req=event.request,p=url.searchParams;
    // Two teacher routes are characterised by the native script itself.
    // Report only a short, literal operation name under the fixed work prefix
    // when it is declared by an executing provider asset, never a path input.
    const leaf=url.pathname.split('/').pop();
    const scriptsOnStack=frames.filter(f=>scripts.has(f.url)).map(f=>scripts.get(f.url));
    // The list XHR uses lower-case workid. The native row URL itself
    // names the assignment id. Bind either observed case exactly once.
    const workKeys=['workid','workId'].filter(k=>p.has(k));
    const workKey=workKeys.length===1 && p.getAll(workKeys[0]).length===1 ? workKeys[0] : null;
    const leafMatch=event.type==='XHR' && req.method==='GET' && !event.redirectResponse && !req.hasPostData && !req.postData &&
      url.origin===doc.origin && !url.username && !url.password && !url.hash && url.pathname==='/mooc2-ans/work/'+leaf &&
      /^(?:[A-Za-z]{8}|[A-Za-z]{2,6}[-_][A-Za-z]{2,6})$/.test(leaf) && leaf.length<=9 &&
      scriptsOnStack.some(js=>js.includes('/work/'+leaf) || js.includes('"'+leaf+'"') || js.includes("'"+leaf+"'")) &&
      ['courseid','cpi','clazzid'].every(k=>p.getAll(k).length===1 && p.get(k)===scope.get(k)) &&
      workKey && p.get(workKey)===scope.get('id');
    if (leafMatch && p.size===4) result.related_handler=leaf;
    if (leafMatch && p.size===16 && p.has('pages') && p.has('size')) result.list_handler=leaf;
    const exact=['courseid','clazzid',workKey || 'workId','submit','status',null,'cpi','evaluation','sort','order',null,'search',null,'topicid','pages','size'];
    const keys=[...p.keys()];
    // Only the top-level platform script's initial list load is eligible.
    // In particular the unrelated four-key bootstrap call has no read grant.
    if (event.type!=='XHR' || req.method!=='GET' || event.redirectResponse || req.hasPostData || req.postData ||
        url.origin!==doc.origin || url.protocol!=='https:' || url.username || url.password || url.hash ||
        (initial?url.pathname!==initial.route:!url.pathname.startsWith('/mooc2-ans/work/') || !p.has('pages') || !p.has('size'))) return;
    result.attempts=Math.min(9,result.attempts+1);
    approved=null;
    if (result.attempts!==1) {result.gate='AMBIGUOUS';return;}
    result.work_field=workKey==='workid'?'LOWER':workKey==='workId'?'CAMEL':'INVALID';
    const tail=url.pathname.split('/').pop();
    // Match only a provider-declared list operation. No route is built
    // from this vocabulary. Unknown endpoints cannot leave the browser.
    const tokens=tail.replace(/([a-z])([A-Z])/g,'$1-$2').toLowerCase().split(/[-_]/);
    const dictionary=['get','load','query','list','work','mark','student','students','answer','review','table','class','clazz','data','roster','pending','page','search','detail'];
    result.segments=tokens.slice(0,5).map(t=>dictionary.includes(t)?t:'other');
    const framesWithSource=frames.filter(f=>scripts.has(f.url));
    const local=framesWithSource.map(f=>scripts.get(f.url)).filter(text=>text.includes(url.pathname) ||
        text.includes('/work/'+tail) || text.includes('"'+tail+'"') || text.includes("'"+tail+"'"));
    const source=local;
    result.declared=Number(!!framesWithSource.length);
    result.literal=Number(!!source.length);
    result.on_stack=Number(!!local.length);
    result.filter_use=Number(source.some(js=>/\bsubmit\b/.test(js) && /\bstatus\b/.test(js) &&
      /\bpages\b/.test(js) && /\bsize\b/.test(js) && /\b(?:workId|workid)\b/.test(js)));
    if (initial){
      const original=new URL(initial.raw),entries=[...original.searchParams],now=[...p.keys()];
      const raw=original.search.slice(1).split('&'),next=url.search.slice(1).split('&');
      const changed=[],missing=[],duplicates=[],different=[],present=[],unchanged=[];
      const sourceAsset=framesWithSource.filter(f=>initial.issuer.has(f.url)).map(f=>scripts.get(f.url)).filter(x=>source.includes(x));
      const evidence=result.filter_shape={changed,missing,duplicates,different,present,unchanged,
        issuer:Number(!!sourceAsset.length),literal:result.literal,stack:result.on_stack,
        binding:Number(leafMatch && original.pathname===url.pathname),first:Number(p.get('pages')==='1'),
        unique:Number(now.length===new Set(now.map(k=>k.toLowerCase())).size),
        extra:Number(now.some(k=>!original.searchParams.has(k))),ordered:0,declares:[],
        extension:'UNCLASSIFIED'};
      const fieldRole=k=>/^(?:sorttype|sortby|order|sort|orderby|orderbytype|sortfield|ordertype|sortname)$/i.test(k)?'SORT':
        /^(?:filter|type|status|isSubmit|commitStatus|markStatus|workStatus|submitStatus|reviewStatus|onlyMine|showAll|selectType|isShow|showType|isNew)$/i.test(k)?'DISPLAY':'OTHER';
      const positional=[...entries].map(([k])=>k);
      evidence.extension=fieldRole(positional[10]);
      for(let i=0;i<entries.length;i++){
        const [k,v]=entries[i],all=p.getAll(k);
        if(sourceAsset.some(js=>js.includes(k)))evidence.declares.push(i+1);
        if(!all.length)missing.push(i+1);
        else if(all.length!==1)duplicates.push(i+1);
        else {
          present.push(i+1);
          if(all[0]!==v)different.push(i+1);else unchanged.push(i+1);
        }
        if(!all.length || all.length>1 || all[0]!==v)changed.push(i+1);
      }
      evidence.ordered=Number(now.length===present.length && now.every((k,i)=>k===entries[present[i]-1][0]));
      // The platform's isolated menu can serialize the shorter query in
      // a different order. Require the exact retained keys and compare each
      // wire token to its original slot; never reorder the request itself.
      const compact=missing.join(',')==='9,10,11,12,15,16';
      evidence.paging=!p.has('pages')&&!p.has('size')?'OMITTED':evidence.first&&p.has('size')?'FIRST':'OTHER';
      // Keep just one renderer-issued candidate. Duplication, transport,
      // redirects, undeclared scripts and changed identity remain fatal.
      if(!leafMatch || !sourceAsset.length || !result.filter_use || !evidence.unique || evidence.extra ||
          (!compact && !evidence.ordered) || !/^[A-Za-z_][A-Za-z0-9_]*=[^&]*(&[A-Za-z_][A-Za-z0-9_]*=[^&]*){9,15}$/.test(url.search.slice(1))){
        result.gate='FILTER_BINDING';return;
      }
      const slot=now.indexOf('status');
      const slots=new Map(now.map((key,i)=>[key,next[i]]));
      evidence.wire_differences=present.filter(i=>i!==5 && raw[i-1]!==slots.get(entries[i-1][0]));
      if(slot<0 || !/^status=-?\d{1,4}$/.test(next[slot]) || !different.includes(5) ||
         ![1,2,3,4,6,7,8,13,14].every(i=>unchanged.includes(i)) ||
         evidence.wire_differences.length){
        result.gate='FILTER_SCOPE';return;
      }
      if(missing.length && (!compact || !missing.every(i=>evidence.declares.includes(i)))){
        result.gate='FILTER_UNPROVEN_DEFAULTS';return;
      }
      result.gate='CAPTURED';
      approved=req.url;
      approvedId=event.requestId;
      return;
    }
    if (!result.declared || !result.literal || !result.filter_use || !result.on_stack) {result.gate='DECLARATION';return;}
    if (url.pathname!=='/mooc2-ans/work/'+tail || !/^[a-zA-Z]+(?:[-_][a-zA-Z]+){0,3}$/.test(tail) ||
        tokens.some(t=>!dictionary.includes(t)) || !tokens.some(t=>['list','roster','table','students'].includes(t))) {
      result.gate='ROUTE';return;
    }
    result.shape_errors=exact.flatMap((name,i)=>name!==null && keys[i]!==name ? [i+1] : []);
    if (!workKey || keys.length!==exact.length || keys.some((k,i)=>exact[i]!==null && k!==exact[i]) ||
        keys.length!==new Set(keys.map(k=>k.toLowerCase())).size ||
        !/^[A-Za-z_][A-Za-z0-9_]*=[^&]*(&[A-Za-z_][A-Za-z0-9_]*=[^&]*){15}$/.test(url.search.slice(1))) {
      result.gate='SHAPE';return;
    }
    if (!['courseid','cpi','clazzid'].every(k=>scope.getAll(k).length===1 && p.get(k)===scope.get(k)) ||
        scope.getAll('id').length!==1 || p.get(workKey)!==scope.get('id') ||
        p.get('topicid')!==scope.get('topicid') || !/^[1-9]\d{0,19}$/.test(p.get('clazzid'))) {
      result.gate='BINDING';return;
    }
    const policy=/save|delete|modify|remove|submit|publish|update|score|grade|reset|send|dispatch|logout|create|upload|return|insert|token|session|password|callback|redirect|url|action|method|login|userid|studentid|teacherid|operator|commit|edit|write|publish|download/i;
    result.extensions=[5,10,12].map(i=>{
      const k=keys[i],v=p.get(k);
      if (!/^[A-Za-z_][A-Za-z0-9_]{0,35}$/.test(k) || policy.test(k)) return 'POLICY';
      if (!source.some(js=>js.includes(k))) return 'UNDECLARED';
      return /^(?:-?\d{1,20}|true|false|all)?$/i.test(v)?'FILTER':'UNSUPPORTED';
    });
    if (result.extensions.some(x=>x!=='FILTER')) {result.gate='EXTENSION';return;}
    const numeric=/^(?:-?\d{1,4}|true|false|all)?$/i;
    result.filter_flags={first:Number(p.get('pages')==='1'),size:Number(/^[1-9]\d{0,2}$/.test(p.get('size')) && Number(p.get('size'))<=200),
      search:Number(p.get('search')===''),submit:Number(numeric.test(p.get('submit'))),status:Number(numeric.test(p.get('status'))),
      evaluation:Number(numeric.test(p.get('evaluation'))),order:Number(['sort','order'].every(k=>/^[A-Za-z0-9_.-]{0,30}$/.test(p.get(k)) && !policy.test(p.get(k))))};
    if (!Object.values(result.filter_flags).every(Boolean)) {
      result.gate='FILTER';return;
    }
    result.first_page=1;
    result.page_limit=Number(p.get('size'));
    result.gate='CAPTURED';
    approved=req.url;
    issuer=new Set(framesWithSource.filter(f=>source.includes(scripts.get(f.url))).map(f=>f.url));
    approvedId=event.requestId;
  }
  function observe(event) {
    if (!consumed && approvedId && event.requestId===approvedId) unsafe=true;
    if (consumed || !mainFrameId || event.frameId!==mainFrameId || event.documentURL!==href || !['Fetch','XHR','Preflight','Document'].includes(event.type) ||
        !URL.canParse(event.request.url)) return;
    const req=event.request,url=new URL(req.url),params=url.searchParams;
    const same=url.origin===doc.origin;
    const path=!same?'external':url.pathname.split('/').slice(1,7).map(part=>{
      if (words.has(part)) return part;
      return (/^\d+$/.test(part)?'n':/^[a-z]+$/i.test(part)?'a':'x')+Math.min(part.length,64);
    }).join('/');
    const init=event.initiator.stack?.callFrames||[];
    const script=init.some(f=>f.url===href)?'document':init.some(f=>traffic.loaded.has(f.url))?'declared':'other';
    const verb=['GET','POST','OPTIONS','HEAD'].includes(req.method)?req.method:'other';
    const shape={verb,type:event.type,same_origin:Number(same),path,script,redirect:Number(!!event.redirectResponse),
      body:Number(!!(req.hasPostData||req.postData)),write_hint:Number(/save|delete|modify|remove|submit|publish|update|score|grade|reset|send|dispatch|logout|create|upload|return|insert/i.test(url.pathname))};
    if (same) {
      shape.keys=[...params.keys()].slice(0,24).map(k=>known.has(k)?k:'other');
      shape.duplicates=Number(params.size!==new Set([...params.keys()].map(k=>k.toLowerCase())).size);
      shape.course=binding(params,['courseid','courseId'],'courseid');
      shape.account=binding(params,['cpi'],'cpi');
      shape.group=binding(params,['clazzid','clazzId','classId','selectClassid'],'clazzid');
      shape.work=binding(params,['id','workId','workid'],'id');
      shape.operation=Number([...params.keys()].some(k=>/^(?:delete|submit|save|update|write|remove|edit|post|publish|score|action|method|grade|return|upload|dispatch|send|logout)$/i.test(k)));
    }
    if (same) assess(event,url,init);
    const wire=JSON.stringify(shape),seen=groups.find(x=>JSON.stringify(x.shape)===wire);
    if (seen) seen.count=Math.min(200,seen.count+1);
    else if (groups.length<12) groups.push({shape,count:1});
    else result.omitted=Math.min(200,result.omitted+1);
  }
  // CDP and Playwright use separate sessions. A route can arrive first.
  // Keep only one eligible top-frame XHR until both observers have finished.
  // The caller still aborts it. Never match by path, query subset or order.
  function interceptedRequest(r) {
    if (consumed || r.method()!=='GET' || r.postData()!==null || r.isNavigationRequest() ||
        r.resourceType()!=='xhr' || r.redirectedFrom() || !URL.canParse(r.url())) return;
    const raw=r.url(),url=new URL(raw);
    if (url.origin!==doc.origin || url.protocol!=='https:' || url.username || url.password || url.hash ||
        (initial?url.pathname!==initial.route:!url.pathname.startsWith('/mooc2-ans/work/') || !url.searchParams.has('pages') || !url.searchParams.has('size'))) return;
    result.route_seen=Math.min(9,result.route_seen+1);
    if (result.route_seen!==1) {intercepted=null;return;}
    result.route_first=Number(!result.attempts);
    intercepted=raw;
    return ()=>{
      if (!consumed && result.route_seen===1) result.route_aborted=1;
    };
  }
  // Chromium reports renderer-side CSP and inspector denials before
  // a Playwright route can exist. An ordinary loadingFailed (including
  // CORS after an HTTP response) cannot establish the no-send condition.
  function failed(event) {
    if (consumed || !approvedId || event.requestId!==approvedId || event.type!=='XHR') return;
    if (result.wire_block!=='NONE') {unsafe=true;return;}
    if (event.blockedReason==='inspector' || event.blockedReason==='csp') {
      result.wire_block=event.blockedReason==='inspector'?'INSPECTOR':'CSP';
    } else result.wire_block=event.corsErrorStatus?'CORS':'UNPROVEN';
  }
  function external(event) {
    if (!consumed && approvedId && event.requestId===approvedId) unsafe=true;
  }
  function take() {
    if (consumed) return null;
    consumed=true;
    let target=null;
    if (approved) {
      if (unsafe) result.gate='TRANSPORT_SEEN';
      else if (!result.route_seen && ['INSPECTOR','CSP'].includes(result.wire_block)) target=approved;
      else if (!result.route_seen) result.gate='ROUTE_MISSING';
      else if (result.route_seen!==1) result.gate='ROUTE_AMBIGUOUS';
      else if (approved!==intercepted) result.gate='ROUTE_MISMATCH';
      else if (!result.route_aborted) result.gate='ROUTE_UNCONFIRMED';
      else target=approved;
    }
    approved=null;
    approvedId=null;
    intercepted=null;
    scripts.clear();
    return target;
  }
  function forFilter(){
    if(consumed)return null;
    if(!approved || !issuer)return null;
    const gate=rosterRequests(href,traffic,mainFrameId,{route:new URL(approved).pathname,raw:approved,issuer});
    for(const [asset,body] of scripts)gate.declare(asset,{body});
    return gate;
  }
  return {result,observe,declare,interceptedRequest,failed,external,take,forFilter};
}

// A CSP-sandboxed XHR has an opaque origin. Let only the platform's
// actual captured list GET use the same browser context in a scriptless
// tab. Consume the paused response in memory and display an empty document.
// No credential, storage state, URL or free-form network field is exported.
async function receiveRoster(context,nativeURL,referrer,identity,guard,probe) {
  const phase=probe.number>1?'PAGE':'FIRST';
  rosterStage(phase+'_NEW');
  const tab=await context.newPage();
  let allowed=false,body='',blocked=false;
  let transportStage='OPEN',failure='NONE';
  // Preserve a single outbound attempt. Keep only fixed transport classes,
  // never the browser's raw message, referrer, URL or request identifiers.
  tab.on('requestfailed',r=>{
    if(r.url()!==nativeURL || !r.isNavigationRequest() || r.redirectedFrom())return;
    const cause=String(r.failure()?.errorText||'');
    failure=/ERR_(?:TIMED_OUT|CONNECTION_TIMED_OUT)/.test(cause)?'TIMEOUT':
      /ERR_(?:CONNECTION_[A-Z_]+|NETWORK_CHANGED|INTERNET_DISCONNECTED)/.test(cause)?'CONNECTION':
      /ERR_(?:SSL_|CERT_)/.test(cause)?'TLS':/ERR_NAME_NOT_RESOLVED/.test(cause)?'DNS':
      /ERR_BLOCKED_BY/.test(cause)?'BLOCKED':/ERR_ABORTED/.test(cause)?'ABORTED':'OTHER';
  });
  try {
    rosterStage(phase+'_ATTACH');
    const cdp=await context.newCDPSession(tab);
    await cdp.send('Network.enable');
    await cdp.send('Network.setBypassServiceWorker',{bypass:true});
    await cdp.send('Network.setCacheDisabled',{cacheDisabled:true});
    await cdp.send('Emulation.setScriptExecutionDisabled',{value:true});
    await tab.route('**/*',route=>{
      const req=route.request();
      if (!allowed && req.method()==='GET' && req.url()===nativeURL && !req.postData() &&
          req.frame()===tab.mainFrame() && req.isNavigationRequest() && !req.redirectedFrom()) {
        allowed=true;
        probe.read_get=1;
        transportStage='WAIT_HEADERS';
        return route.fallback();
      }
      blocked=true;
      return route.abort();
    });
    cdp.on('Fetch.requestPaused',async e=>{
      const {requestId,responseStatusCode:status,responseHeaders:headers=[]}=e;
      try {
        if(e.responseErrorReason){
          probe.gate='READ_FAILED';
          probe.transport_stage=transportStage;
          const category=e.responseErrorReason;
          probe.network_failure=['ConnectionReset','ConnectionAborted','ConnectionClosed','ConnectionFailed',
            'ConnectionRefused','InternetDisconnected'].includes(category)?'CONNECTION':
            category==='TimedOut'?'TIMEOUT':category==='NameNotResolved'?'DNS':
            ['BlockedByClient','BlockedByResponse','AccessDenied'].includes(category)?'BLOCKED':
            category==='Aborted'?'ABORTED':'OTHER';
          blocked=true;
          return await cdp.send('Fetch.failRequest',{requestId,errorReason:'BlockedByClient'});
        }
        transportStage='HEADERS';
        const mime=headers.filter(h=>h.name.toLowerCase()==='content-type');
        const type=mime[0]?.value?.split(';')[0].trim().toLowerCase();
        probe.http_class=Math.min(5,Math.floor((status||0)/100));
        probe.mime=type==='text/html'?'html':type==='application/json'?'json':type==='text/plain'?'plain':'other';
        if (blocked || !allowed || body || e.resourceType!=='Document' || e.request.url!==nativeURL ||
            e.request.method!=='GET' || status!==200 || mime.length!==1 || probe.mime==='other' ||
            headers.some(h=>/^(?:refresh|location|content-disposition)$/i.test(h.name) ||
              (/^content-length$/i.test(h.name) && (!/^\d{1,8}$/.test(h.value) || Number(h.value)>2500000)))) {
          blocked=true; probe.gate='RESPONSE_REJECTED';
          return await cdp.send('Fetch.failRequest',{requestId,errorReason:'BlockedByClient'});
        }
        transportStage='WAIT_BODY';
        rosterStage(phase+'_BODY');
        const raw=await cdp.send('Fetch.getResponseBody',{requestId});
        body=raw.base64Encoded?Buffer.from(raw.body,'base64').toString('utf8'):raw.body;
        transportStage='INERT_REPLY';
        await cdp.send('Fetch.fulfillRequest',{requestId,responseCode:200,
          responseHeaders:[{name:'Content-Type',value:'text/html; charset=utf-8'},
            {name:'Content-Security-Policy',value:"sandbox; default-src 'none'; form-action 'none'; base-uri 'none'"},
            {name:'Cache-Control',value:'no-store'},{name:'Referrer-Policy',value:'no-referrer'}],
          body:Buffer.from('<!doctype html><title>Read</title>').toString('base64')});
      } catch {
        blocked=true;
        await cdp.send('Fetch.failRequest',{requestId,errorReason:'BlockedByClient'}).catch(()=>{});
      }
    });
    await cdp.send('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Response'}]});
    await guard();
    probe.gate='REQUEST';
    rosterStage(phase+'_NAV');
    const response=await tab.goto(nativeURL,{referer:referrer,waitUntil:'domcontentloaded',timeout:15000});
    if (blocked || !response || response.status()!==200 || tab.url()!==nativeURL ||
        await session(context,tab)!==identity) throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Roster read lost its account or destination');
    await guard();
    if (!body || body.length>2500000 || /\uFFFD/.test(body)) {probe.gate='INVALID_BODY';return null;}
    if (/^\s*[\[{]/.test(body)) {
      let payload;
      try {payload=JSON.parse(body);} catch {probe.gate='INVALID_JSON';return null;}
      const fragments=['html','data','content','list','result'].map(k=>payload?.[k]).filter(v=>typeof v==='string' && /^\s*</.test(v));
      if (fragments.length!==1) {probe.gate='UNSUPPORTED_JSON';return null;}
      body=fragments[0];
    }
    if (!/^\s*</.test(body) || /<base\b|<input\b[^>]*\btype\s*=\s*['"]?password\b|<title\b[^>]*>[^<]*登录|无权访问|请重新登录/i.test(body)) {
      probe.gate='UNSUPPORTED_BODY';return null;
    }
    probe.gate='BODY_READ';
    return body;
  } catch (error) {
    if (error instanceof BridgeError) throw error;
    if (probe.gate==='REQUEST') {
      probe.gate='READ_FAILED';
      probe.transport_stage=transportStage;
      probe.network_failure=error?.name==='TimeoutError'?'TIMEOUT':failure;
    }
    return null;
  } finally {
    rosterStage(phase+'_CLOSE');
    await tab.close({runBeforeUnload:false}).catch(()=>{});
    probe.closed=Number(tab.isClosed());
    if (!probe.closed) throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Roster response tab could not close');
  }
}

// Only a provider-authored spelling of the marking filter is eligible.
// This runs in the isolated, opaque shell before any response fragment is
// present. The candidate action cannot send requests: observe the exact
// denied native GET, then compare every field except its one selected filter.
async function inspectRosterFilter(cdp,world,source,doc,activate){
  const {result,exceptionDetails}=await cdp.send('Runtime.callFunctionOn',{
    executionContextId:world,returnByValue:true,timeout:1200,
    arguments:[{value:source},{value:doc},{value:activate}],
    functionDeclaration:String(function(markup,expected,activate){
      if(window.origin!=='null'||location.href!==expected)return {gate:'SCOPE'};
      const template=document.createElement('template');
      template.innerHTML=markup;
      const classify=root=>{
        const outside='form,table,textarea,[contenteditable],[role=grid],[role=table],#studentList,.mark_item,.mark_answer';
        const key=el=>el.textContent.replace(/\s+/g,'').replace(/[（(]\d{1,6}[）)]$/,'');
        const role=label=>/^(?:已批阅|已批改|已评阅|已批)$/.test(label)?'GRADED':
          /^(?:待批|待批阅|待批改|未批阅|未批改|待评阅|未批)$/.test(label)?'PENDING':
          /^(?:全部|全部状态|全部批阅状态|不限)$/.test(label)?'ALL':'OTHER';
        const candidates=[],matches=[...root.querySelectorAll('option,li,a,span,p,div,[role=option],[role=menuitem]')]
          .filter(el=>!el.closest(outside)&&el.children.length<4&&role(key(el))==='GRADED');
        const result={labels:Math.min(matches.length,9),groups:0,options:0,select:0,custom:0,fields:0,
          state:'UNKNOWN',shape:[],authored_value:0,handler:0};
        const touched=new Set();
        for(const target of matches.slice(0,30)){
          if(target.querySelector('li,option,a,div,span,[role=option],[role=menuitem]'))continue;
          let item=target.closest('option,li,[role=option],[role=menuitem]')||target;
          const group=item.parentElement;
          if(!group || touched.has(group) || group.closest(outside))continue;
          const members=[...group.children];
          if(members.length<2||members.length>12)continue;
          const states=members.map(x=>role(key(x)));
          if(!states.includes('PENDING')||states.filter(x=>x==='GRADED').length!==1)continue;
          touched.add(group);
          result.groups++;result.options+=members.length;
          const select=group.matches('select:not([multiple]):not(:disabled)');
          if(select)result.select++;else result.custom++;
          const raw=['value','data-value','data-status','status','data'].filter(key=>item.hasAttribute(key));
          const values=[...new Set(raw.map(k=>item.getAttribute(k)))];
          const wire=values.length===1&&/^(?:-?\d{1,4}|all)$/.test(values[0])?values[0]:null;
          const trigger=select?group:target.closest('[onclick]')||item;
          const active=members.filter(e=>e.selected||e.matches('[aria-selected=true],[aria-checked=true],.active,.selected,.current,.cur,.on'));
          if(active.length===1)result.state=role(key(active[0]));
          const click=trigger.getAttribute(select?'onchange':'onclick')||'';
          if(click)result.handler++;
          if(wire!==null)result.authored_value++;
          // The provider has a fourth sibling beside All/Pending/Graded.
          // Its label is not a grant: only the unique graded LI may activate.
          const extra=members[states.indexOf('OTHER')];
          const four=!select && group.matches('ul,ol') && members.length===4 &&
            states.join(',')==='ALL,PENDING,GRADED,OTHER' && members.every(el=>el.tagName==='LI') &&
            !!key(extra) && key(extra).length<=24 && !/批阅|批改|评阅|批分|已批|待批|未批/.test(key(extra)) &&
            item===trigger && !!click && !!raw.length;
          const controls='button,input,textarea,[download],[formaction],a[target],img,iframe,script';
          const checks={
            labels:Number((four || !states.includes('OTHER')) && new Set(states).size===states.length),
            containment:Number(select||/^(?:UL|OL|DIV)$/.test(group.tagName)&&item.contains(trigger)),
            inert:Number(!group.querySelector(controls)),
            href:Number([...group.querySelectorAll('a[href]')].every(a=>/^(?:#|javascript:\s*(?:void\(0\))?;?|)$/.test(a.getAttribute('href').trim()))),
            handler:Number(!/submit|publish|save|update|delete|changeScore|gradeScore|dispatch|logout|location|window\.open|\bpost\b|\.send\(/i.test(click)),
            ancestry:Number(!trigger.closest('[contenteditable],[disabled],form,[data-action]')),
            unique_value:Number(wire!==null && members.filter(el=>raw.some(k=>el.getAttribute(k)===wire)).length===1),
            single_control:Number(!item.querySelector('a[onclick],button,[role=button],[role=menuitem],[role=option]') &&
              item.querySelectorAll('[onclick]').length===Number(!select && trigger!==item))
          };
          const safe=Object.values(checks).every(Boolean);
          result.shape.push({kind:select?'SELECT':item.matches('li')?'LI':item.matches('a')?'A':'OTHER',
            labels:states.slice(0,8),value:Number(wire!==null),safe:Number(safe),checks,
            form:raw.length===1?raw[0].toUpperCase().replace('-','_'):'MULTIPLE_OR_NONE',
            extra:!extra?'NONE':/^(?:已退回|退回|已打回|打回|已退回重做)$/.test(key(extra))?'RETURNED':
              /^(?:已交|未交|未提交|未完成|未交作业|已提交)$/.test(key(extra))?'SUBMISSION':'OTHER',
            inline:Number(!!click),menu_trigger:Number(trigger!==item),disabled:Number(item.disabled||item.matches('[aria-disabled=true]'))});
          if(safe && !item.disabled && !item.matches('[aria-disabled=true]') && wire!==null)candidates.push({group,item,trigger,select,wire,click});
        }
        result.fields=[...root.querySelectorAll('input[type=hidden],select')].filter(el=>
          !el.closest(outside) && /^(?:status|markstatus|workstatus|reviewstatus|markstate)$/i.test(el.name||el.id)).length;
        return {result,candidates};
      };
      const raw=classify(template.content),live=classify(document);
      const proof={raw:raw.result,live:live.result,gate:'INSPECTED',activated:0};
      if(!activate)return {proof};
      if(raw.candidates.length!==1 || live.candidates.length!==1 || raw.result.groups!==1 || live.result.groups!==1)
        return {proof:{...proof,gate:'AMBIGUOUS_OR_UNSUPPORTED'}};
      const original=raw.candidates[0],chosen=live.candidates[0];
      const {group,item,trigger,select,wire}=chosen;
      if(original.wire!==wire||original.select!==select ||original.click!==chosen.click ||
        JSON.stringify(raw.result.shape)!==JSON.stringify(live.result.shape) || !group.isConnected || !trigger.isConnected ||
        group.querySelectorAll('option').length>12 || live.result.state==='GRADED')return {proof:{...proof,gate:'CHANGED_OR_ALREADY_ACTIVE'}};
      const tracked=[...document.querySelectorAll('input[type=hidden],select')].filter(el=>
        !el.closest('table,[role=grid],#studentList,.mark_item,.mark_answer,[contenteditable]') &&
        /^(?:status|markstatus|workstatus|reviewstatus|markstate|submit|evaluation)$/i.test(el.name||el.id));
      const before=tracked.map(el=>el.value);
      const ui=()=>({connected:Number(item.isConnected),aria:Number(item.matches('[aria-selected=true],[aria-checked=true],.active,.selected,.on,.cur,.current')),
        value_equal:tracked.filter(n=>n.value===wire).length,
        modified:tracked.filter((n,i)=>n.value!==before[i]).length,
        hidden_group:Number(!group.getClientRects().length||getComputedStyle(group).visibility==='hidden')});
      proof.selection_before=ui();
      const emitted={seen:0,delivered:0,prevented:0};
      const kind=select?'change':'click';
      document.addEventListener(kind,event=>{
        if(event.target!==trigger)return;
        emitted.seen=1;
        queueMicrotask(()=>{emitted.delivered=1;emitted.prevented=Number(event.defaultPrevented);});
      },{capture:true,once:true});
      proof.control_event=emitted;
      if(select){
        if([...group.options].filter(o=>o.value===wire).length!==1)return {proof:{...proof,gate:'DUPLICATE_VALUE'}};
        group.value=wire;
        if(group.selectedOptions.length!==1 || group.selectedOptions[0]!==item)return {proof:{...proof,gate:'SELECTION'}};
        group.dispatchEvent(new Event('change',{bubbles:true}));
      }else trigger.click();
      proof.selection_after=ui();
      const selected=tracked.filter((el,i)=>el.value!==before[i] && el.value===wire);
      const valid=selected.filter(el=>/^(?:status|markstatus|workstatus|reviewstatus|markstate)$/i.test(el.name||el.id));
      proof.control_bound=Number(valid.length===1 && selected.length===1 && tracked.filter(el=>
        /^(?:status|markstatus|workstatus|reviewstatus|markstate)$/i.test(el.name||el.id)).length===1);

      return {proof:{...proof,activated:1,gate:'OBSERVING'},wire};
    })
  });
  return exceptionDetails||!result?.value?.proof?{proof:{gate:'UNAVAILABLE',activated:0}}:result.value;
}

function sameRosterFilter(first,observed,wire){
  if(!first||!observed||typeof wire!=='string'||!wire||first===observed)return false;
  const a=new URL(first),b=new URL(observed);
  const fields=a.search.slice(1).split('&'),other=b.search.slice(1).split('&');
  return a.origin===b.origin && a.pathname===b.pathname && fields.length===16 && other.length===16 &&
    a.searchParams.getAll('status').length===1 && b.searchParams.getAll('status').length===1 &&
    b.searchParams.get('status')===wire && a.searchParams.get('status')!==wire &&
    fields.every((field,i)=>field.startsWith('status=') ? other[i].startsWith('status=') : field===other[i]);
}

// First refusal only. No values, identities, request details or page-authored
// strings leave this gate. Zero recognized rows never establish an empty page.
function requestedRosterRefusal(selected,declared,requestedPage,firstMembers) {
  if (selected.failure) {
    if(selected.active_mismatch===true && selected.failure==='ROSTER_BINDING')return 'ACTIVE_PAGE';
    return ['ROSTER_ORIGIN','AUTH','ROSTER_BASE','ROSTER_BINDING','ROSTER_LIMIT','ROSTER_DUPLICATE','ROSTER_ROW_CHANGED']
      .includes(selected.failure)?selected.failure:'FRAGMENT_REFUSED';
  }
  const pagination=selected.roster.pagination,decl=pagination.declared;
  if (decl?.page!==requestedPage) return 'DECLARED_PAGE';
  if (decl.size!==declared.size) return 'DECLARED_SIZE';
  if (decl.pages!==declared.pages) return 'DECLARED_PAGES';
  if (decl.total!==declared.total) return 'DECLARED_TOTAL';
  if (!pagination.initialized) return 'PAGER_INITIALIZATION';
  if (!pagination.native_scripts) return 'PAGER_SCRIPT';
  const rows=selected.roster.native_rows;
  if (!rows.length) return 'NO_NATIVE_ROWS';
  if (!firstMembers?.size) return 'FIRST_MEMBERS_MISSING';
  if (!selected.members?.size) return 'PAGE_MEMBERS_MISSING';
  if ([...selected.members].some(k=>firstMembers.has(k))) return 'MEMBER_OVERLAP';
  if (rows.length>declared.size) return 'ROW_LIMIT';
  return null;
}

async function readBoundRoster(cdp,world,markup,doc,args,sourceKey,selectedSource,fragment=null,assets=[],requestedPage=1) {
  // Keep protocol descriptions and page-world exceptions inside this process.
  const evaluationFailure=cause=>{
    const error=new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Native roster evaluation failed');
    error.roster_cause=cause;
    return error;
  };
  if (!markup || markup.length>3000000) throw evaluationFailure('DOCUMENT_BOUNDS');
  const {result,exceptionDetails}=await cdp.send('Runtime.callFunctionOn',{
    executionContextId:world,returnByValue:true,timeout:1400,
    arguments:[{value:markup},{value:doc},{value:args.assignment_title},{value:args.class_name},{value:selectedSource},{value:fragment},{value:assets},{value:requestedPage},{value:args.roster_filter==='graded'},
      {value:args.view==='review_roster_readonly' && args.roster_only===true && !args.read_only_row && !args.roster_filter}],
    functionDeclaration:String(function(body,expected,title,label,direct,fragment,assets,requestedPage,marked,listOnly) {
      if (location.href!==expected || window.origin!=='null') return {failure:'ROSTER_ORIGIN'};
      if (document.querySelector('input[type=password]')) return {failure:'AUTH'};
      const url=new URL(expected),qs=url.searchParams;
      const inert=document.createElement('template');
      inert.innerHTML=body;
      const shown=node=>!node.isConnected && fragment ? !node.closest('[hidden],[aria-hidden=true],[inert],[contenteditable],[style*="display:none"],[style*="display: none"]') :
        node.getClientRects().length>0 && getComputedStyle(node).visibility==='visible' &&
        !node.closest('[hidden],[aria-hidden="true"],[contenteditable],[inert]') &&
        (!node.checkVisibility || node.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));
      // Compute fixed identity/structure evidence before looking at a
      // student cell. Inert response and isolated live DOM must both agree.
      const grid='table,[role=table],[role=grid]';
      const evidence={},nativeWork=[];
      const inspect=(root,live)=>{
        const outside=el=>!el.closest('table,[role=grid],[role=table],[contenteditable],textarea');
        const visible=el=>outside(el) && (!live || shown(el));
        const matching=selector=>[...root.querySelectorAll(selector)].filter(visible);
        const headings=matching('h1,h2,h3,h4,[role=heading]').filter(el=>
          !el.closest('form') && el.textContent.trim()===title);
        const labels=matching('a,li,[role=option],[role=menuitem]').filter(el=>
          !el.closest('form') && el.textContent.trim()===label);
        const selected=matching('select').flatMap(el=>[...el.options].filter(o=>
          live ? o.selected : o.hasAttribute('selected')));
        const selectedLabel=selected.filter(o=>o.text.trim()===label);
        const hidden=[...root.querySelectorAll('input[type=hidden]')].filter(outside);
        const shape=(keys,expectedId)=>{
          const values=hidden.filter(el=>[el.name,el.id].some(k=>keys.includes(k))).map(el=>el.value);
          if (!values.length) return 'absent';
          const positive=values.filter(v=>v!=='' && v!=='0');
          if (!positive.length) return 'zero';
          if (positive.some(v=>!/^[1-9]\d{0,19}$/.test(v))) return 'other';
          if (new Set(positive).size!==1) return 'mixed';
          if (positive[0]!==expectedId) return 'different';
          return positive.length===1 ? 'match' : 'repeat';
        };
        const work=shape(['id','workId','workid'],qs.get('id'));
        const group=shape(['clazzid','clazzId','selectClassid'],qs.get('clazzid'));
        const same=value=>value==='match' || value==='repeat';
        const named=selectedLabel.length===1 && selectedLabel[0].value===qs.get('clazzid');
        const summary={title:Math.min(headings.length,2),label:Number(labels.length>0),
          title_leaf:Number(matching('span,a,div,p,strong').some(el=>!el.children.length && el.textContent.trim()===title)),
          class_leaf:Number(matching('span,a,div,p,strong').some(el=>!el.children.length && el.textContent.trim()===label)),
          selected:Number(named),work,group,id:shape(['id'],qs.get('id')),
          work_id:shape(['workId','workid'],qs.get('id')),clazz:shape(['clazzid','clazzId'],qs.get('clazzid')),
          filter:shape(['selectClassid'],qs.get('clazzid')),course:shape(['courseid','courseId'],qs.get('courseid')),
          cpi:shape(['cpi'],qs.get('cpi'))};
        evidence[live?'live':'raw']=summary;
        // The teacher list's exact, positive-class native GET can use a
        // distribution id. Its workId is a separate platform key. Only bind
        // an alias that also occurs in a native, fully scoped review link.
        const workIds=hidden.filter(el=>[el.name,el.id].some(k=>['workId','workid'].includes(k)))
          .map(el=>el.value).filter(v=>/^[1-9]\d{0,19}$/.test(v));
        const declared=workIds[0];
        if (direct && summary.work_id==='different' && (summary.id==='absent' || same(summary.id)) &&
            [...root.querySelectorAll('table a[href],[role=grid] a[href],[role=table] a[href]')].some(a=>{
              const href=a.getAttribute('href');
              if (!href || !URL.canParse(href,expected)) return false;
              const dest=new URL(href,expected),q=dest.searchParams;
              const equals=(keys,v)=>{const values=keys.flatMap(k=>q.getAll(k));return values.length===1 && values[0]===v;};
              return dest.origin===url.origin && dest.pathname==='/mooc2-ans/work/library/review-work' &&
                !dest.username && !dest.password && !dest.hash && equals(['workId','workid'],declared) &&
                equals(['courseid','courseId'],qs.get('courseid')) && equals(['cpi'],qs.get('cpi')) &&
                equals(['clazzid','clazzId','classId'],qs.get('clazzid'));
            })) nativeWork.push(declared);
        const consistent=value=>!['different','mixed','other'].includes(value);
        const projected=direct && (same(work) || work==='absent' || work==='zero' || nativeWork.length===(live?2:1)) &&
          (same(group) || group==='absent' || group==='zero');
        return headings.length===1 && (labels.length>0 || named) && (projected || (same(work) && same(group))) &&
          consistent(summary.course) && consistent(summary.cpi) && selectedLabel.every(o=>o.value===qs.get('clazzid'));
      };
      const rawOK=inspect(inert.content,false),liveOK=inspect(document,true);
      // This fragment is never inserted into an active document.
      const data=document.createElement('template');
      if (fragment) data.innerHTML=fragment;
      const root=fragment ? data.content : document;
      if (fragment && root.querySelector('base[href],input[type=password],iframe,frame,object,embed')) return {failure:'ROSTER_BASE',evidence};
      if (fragment) {
        const fields=[...root.querySelectorAll('input[type=hidden]')].filter(el=>!el.closest(grid));
        for (const [names,parameter] of [[['courseid','courseId'],'courseid'],[['cpi'],'cpi'],
          [['clazzid','clazzId','selectClassid'],'clazzid'],[['workid','workId'],'id']]) {
          if (fields.some(el=>[el.id,el.name].some(k=>names.includes(k)) && el.value && el.value!=='0' &&
            el.value!==qs.get(parameter))) return {failure:'ROSTER_BINDING',evidence};
        }
      }
      const tables=[...root.querySelectorAll(grid)].filter(shown);
      const count=(selector,pattern)=>Math.min(9,[...root.querySelectorAll(selector)].slice(0,120)
        .filter(n=>shown(n) && (!pattern || pattern.test(n.innerText.trim()))).length);
      const headers='table th,[role=columnheader],table thead td';
      const layout=evidence.grid={raw:Math.min(9,inert.content.querySelectorAll(grid).length),live:Math.min(9,tables.length),
        frames:count('iframe'),head:count(headers),name:count(headers,/姓名|学生名称/),group:count(headers,/班级/),
        status:count(headers,/状态|批阅情况|批改情况/),action:count(headers,/操作|批阅|批改/),
        link:count('table a[href],[role=grid] a[href]',/^(?:批阅|批改|查看作业|查看作答)$/),
        base:Number(!!document.querySelector('base[href]')),raw_base:Number(!!inert.content.querySelector('base[href]'))};
      // Non-table templates are common. Compare fixed structural predicates
      // outside text fields before enumerating a bounded, native answer row.
      const review=/^(?:批阅|批改|批阅作业|查看答卷|查看作业|查看作答)$/;
      // The completed variant may replace 批阅 with a viewing caption.
      // Captions alone carry no authority: use only the original read handler
      // inside the exact, scoped, graded ten-column template.
      const gradedLabel=/^(?:查看|查看详情|查看批阅|查看批阅详情|查看批改|查看评分|查看答题|查看批改详情|查看答卷|查阅|已批阅|已批改|已评阅)$/;
      const gradedState=/^(?:已批阅|已批改|已评阅)$/;
      const nativeReader=el=>/^(?:return\s+)?toMarkWork\s*\(\s*this\s*\)\s*;?$/.test(el.getAttribute('onclick')?.trim()||'');
      // On the completed filter the sixth column can describe submission
      // alone. Its caption cannot independently prove this row has a grade.
      const submittedState=/^(?:已交|已提交|已完成)$/;
      const observedCompletedShape=a=>{
        const group=a.closest('ul'),columns=group?[...group.children]:[];
        if(!marked || !fragment || !group || !shown(group) || columns.length!==10 ||
           !columns.every(cell=>cell.tagName==='LI' && shown(cell)) || !submittedState.test(columns[5].innerText.trim()) ||
           !a.matches('a[data][onclick]') || !a.closest('p') || !columns[9].contains(a) ||
           !nativeReader(a) || !gradedLabel.test(a.innerText.replace(/\s+/g,'')) || columns[0].querySelectorAll('input[type=checkbox]').length!==1 ||
           group.querySelectorAll('input[type=checkbox]').length!==1 || group.closest('form,table,[role=grid],[role=table],[contenteditable]'))return null;
        const links=[...columns[9].querySelectorAll('a,button,[role=button],input[type=button]')];
        if(links.length!==2 || links[0]!==a || !links.every(el=>shown(el) && el.matches('a[onclick]') && el.closest('p')?.closest('li')===columns[9]) ||
           !/^(?:退回|打回|发回重做)$/.test(links[1].innerText.replace(/\s+/g,'')) || links[1].hasAttribute('data') ||
           nativeReader(links[1]) || [...group.querySelectorAll('[onclick]')].filter(nativeReader).length!==1)return null;
        const controls=[...columns[8].querySelectorAll('input:not([type=hidden]),select,textarea,[contenteditable]')];
        const score=controls[0];
        if(controls.length!==1 || !score.matches('input[type=text],input[type=number],input[name=score]') ||
           !['text','number'].includes(score.type) || !shown(score) || columns[8].innerText.trim() ||
           !/^(?:0|[1-9]\d{0,3})(?:\.\d{1,3})?$/.test(score.value.trim()))return null;
        return score.value.trim();
      };
      const gradedControl=a=>{
        if(!marked || !fragment || !a.matches('a[data][onclick]') || !gradedLabel.test(a.innerText.replace(/\s+/g,'')) || !nativeReader(a))return false;
        const g=a.closest('ul'),cells=g?[...g.children]:[];
        return cells.length===10 && cells.every(n=>n.tagName==='LI' && shown(n)) && cells[9].contains(a) &&
          (gradedState.test(cells[5].innerText.trim()) || observedCompletedShape(a)!==null) && !g.closest('table,form,[role=table],[role=grid],[contenteditable]');
      };
      const controls=[...root.querySelectorAll('a,button,[role=button]')].slice(0,1500)
        .filter(a=>shown(a) && (review.test(a.innerText.trim()) || gradedControl(a)) && !a.closest('textarea,[contenteditable]'));
      const actions=evidence.actions={visible:0,href:0,placeholder:0,handler:0,native:0,other:0,
        pending_label:0,items:0,containers:0,other_class:0,bound_links:0};
      const candidateGroups=new Set();
      for (const a of controls) {
        if (actions.visible>=200) break;
        actions.visible++;
        if (a.closest('[onclick]')) actions.handler++;
        const dest=a.getAttribute('href')?.trim();
        if (!dest || /^(?:#|javascript:)/i.test(dest)) actions.placeholder++;
        else if (URL.canParse(dest,expected)) {
          actions.href++;
          const u=new URL(dest,expected);
          if (u.origin===url.origin && u.pathname==='/mooc2-ans/work/library/review-work') actions.native++;
          else actions.other++;
        }
        const item=a.closest('li,[role=listitem],article,div[role=row]');
        if (item && !item.closest(grid)) candidateGroups.add(item);
      }
      actions.items=candidateGroups.size;
      actions.containers=new Set([...candidateGroups].map(el=>el.parentElement)).size;
      actions.pending_label=count('span,em,div,p,strong',/^(?:待批|待批阅|待批改|未批阅|未批改)$/);
      if (layout.base || layout.raw_base) return {failure:'ROSTER_BASE',evidence};
      if (!rawOK || !liveOK || (direct && (evidence.raw.work!==evidence.live.work ||
          evidence.raw.group!==evidence.live.group)) ||
          (nativeWork.length && (nativeWork.length!==2 || nativeWork[0]!==nativeWork[1]))) {
        return {failure:'ROSTER_BINDING',evidence};
      }
      const rosterWork=nativeWork[0] || qs.get('id');
      const roster=[];
      const group=qs.get('clazzid');
      // The provider may render a native table or an ARIA grid. Counts
      // are scope-bound and contain no raw student text, IDs or URLs.
      const structure={headers:0,names:0,classes:0,statuses:0,actions:0,pending:0,native:0,
        placeholders:0,other_path:0,scope_mismatch:0,frames:Math.min(32,document.querySelectorAll('iframe').length)};
      const boundReview=a=>{
        const raw=a.getAttribute('href').trim();
        if (/^(?:#|javascript:|$)/i.test(raw)) structure.placeholders++;
        if (a.closest('form,[onclick]') || a.matches('[download],[ping],[aria-disabled="true"]') ||
            (a.hasAttribute('target') && !['_blank','_self'].includes(a.getAttribute('target'))) ||
            !raw || /[#\\\s]/.test(raw) || !URL.canParse(raw,expected)) return null;
        const to=new URL(raw,expected),p=to.searchParams;
        const one=names=>{
          const all=names.flatMap(k=>p.getAll(k));
          return all.length===1 && /^[1-9]\d{0,19}$/.test(all[0]) ? all[0] : null;
        };
        if (to.protocol!=='https:' || to.origin!==url.origin || to.username || to.password ||
            p.size!==new Set([...p.keys()].map(k=>k.toLowerCase())).size) return null;
        if (to.pathname!=='/mooc2-ans/work/library/review-work') { structure.other_path++; return null; }
        structure.native++;
        if (one(['clazzid','clazzId','classId'])!==group || one(['courseid','courseId'])!==qs.get('courseid') ||
            one(['cpi'])!==qs.get('cpi') || one(['workId','workid'])!==rosterWork) { structure.scope_mismatch++; return null; }
        return to;
      };
      if (tables.length>12) return {failure:'ROSTER_LIMIT',evidence};
      for (const table of tables) {
        const tagged=table.tagName==='TABLE';
        const headers=[...table.querySelectorAll(tagged?'thead tr,tr:has(> th)':'[role=row]:has(> [role=columnheader])')]
          .filter(n=>shown(n) && n.closest(grid)===table);
        if (headers.length!==1) continue;
        const columns=[...(tagged ? headers[0].cells : headers[0].children)];
        const simple=el=>shown(el) && (tagged ? el.colSpan===1 && el.rowSpan===1 :
          !el.matches('[aria-colspan],[aria-rowspan],[aria-colindex]'));
        if (!columns.length || columns.length>48 || columns.some(el=>!simple(el)||(!tagged&&el.role!=='columnheader'))) continue;
        structure.headers++;
        const index=pattern=>{
          const matches=columns.flatMap((el,i)=>pattern.test(el.innerText.trim())?[i]:[]);
          return matches.length===1 ? matches[0] : -1;
        };
        const name=index(/^(?:姓名|学生姓名|学生名称)$/);
        const clazz=index(/^(?:班级|学生班级|所属班级|班级名称|教学班级|行政班级)$/);
        const status=index(/^(?:状态|提交状态|批阅状态|批阅情况|批改状态|作业状态)$/);
        const action=index(/^(?:操作|批阅|查看作业|批改|批阅作业)$/);
        if (name>=0) structure.names++;
        if (clazz>=0) structure.classes++;
        if (status>=0) structure.statuses++;
        if (action>=0) structure.actions++;
        // With no class column each native review URL must still independently
        // bind this row to the confirmed class, course, account and work.
        if (name<0 || status<0 || action<0 || (clazz<0 && columns.some(c=>/班级|所属班|行政班|教学班/.test(c.innerText)))) continue;
        const rows=[...table.querySelectorAll(tagged?'tbody>tr':'[role=row]')]
          .filter(tr=>tr!==headers[0] && shown(tr) && tr.closest(grid)===table);
        if (rows.length>200) return {failure:'ROSTER_LIMIT',evidence};
        for (const row of rows) {
          const cells=[...(tagged ? row.cells : row.children)];
          if (cells.length!==columns.length || cells.some(el=>!simple(el)||(!tagged&&!el.matches('[role=cell],[role=gridcell]')) ||
              el.querySelector('table,[role=grid],[role=table],textarea,[contenteditable]'))) continue;
          if ((clazz>=0 && cells[clazz].innerText.trim()!==label) || !/^(?:待批|待批阅|待批改|未批阅|未批改)$/.test(cells[status].innerText.trim())) continue;
          structure.pending++;
          const student=cells[name].innerText.trim();
          const links=[...cells[action].querySelectorAll('a[href]')].filter(a=>shown(a) &&
            /^(?:批阅|查看作答|查看答卷|查看作业|批改|批阅作业)$/.test(a.innerText.trim()));
          if (links.length!==1 || !student || student.length>80 || /[\x00-\x1f<>]|https?:/i.test(student)) continue;
          const to=boundReview(links[0]);
          if (!to) continue;
          roster.push({name:student,href:to.href});
        }
      }
      // Native repeated list cards have no column indexes. Only accept
      // a uniquely labelled name, a separate pending status, and the same
      // fully scoped answer anchor required of table rows. Never click JS.
      if (!tables.length) for (const item of candidateGroups) {
        if (!shown(item) || item.closest('form,[contenteditable]') ||
            item.querySelector('table,[role=grid],[role=table],textarea,[contenteditable],li,[role=listitem]')) continue;
        const links=controls.filter(a=>item.contains(a) && a.matches('a[href]'));
        if (links.length!==1) continue;
        const leaves=[...item.querySelectorAll('div,span,p,em,strong,dt,dd,[role=cell]')]
          .filter(el=>!el.children.length && shown(el) && !el.closest('a,button,[onclick]'));
        const names=leaves.filter(el=>/^(?:姓名|学生姓名|学生名称)\s*[：:]\s*\S/.test(el.innerText.trim()));
        const classes=leaves.filter(el=>/^(?:班级|所属班级|学生班级|教学班级)\s*[：:]/.test(el.innerText.trim()));
        const pending=leaves.filter(el=>/^(?:待批|待批阅|待批改|未批阅|未批改)$/.test(el.innerText.trim()));
        if (names.length!==1 || pending.length!==1 || classes.length>1) continue;
        if (classes.length && classes[0].innerText.trim().replace(/^[^：:]+[：:]\s*/,'')!==label) {
          actions.other_class++;continue;
        }
        const student=names[0].innerText.trim().replace(/^[^：:]+[：:]\s*/,'');
        if (!student || student.length>80 || /[\x00-\x1f<>]|https?:/i.test(student)) continue;
        const dest=boundReview(links[0]);
        if (!dest) continue;
        structure.pending++;
        actions.bound_links++;
        roster.push({name:student,href:dest.href});
      }
      // Roster fragments stay inert. A provider handler is never compiled,
      // called or used to build an answer URL. The source and live identity
      // tests completed above before any name or event binding is projected.
      const templates=[],records=[];
      const listScope=fragment && direct && ['raw','live'].every(which=>
        ['course','cpi','work_id','clazz','filter'].every(k=>['match','repeat'].includes(evidence[which][k])));
      const declarations=[...assets,...[...inert.content.querySelectorAll('script:not([src])')].slice(0,30)
        .map(el=>el.textContent.slice(0,120000))];
      const wordList=['view','go','to','work','read','mark','review','teacher','show','answer','student','paper','detail',
        'get','open','check','start','library','task','question','correct','marking','online','homework','new','page',
        'name','class','clazz','display','user','full','status','state','submit','stu','real','score','group','result',
        'status','item','list','icon','title','label','info','text','data','left','right','time','box','option','row'];
      const shape=value=>value.replace(/([a-z])([A-Z])/g,'$1-$2').toLowerCase().split(/[-_.$]/)
        .slice(0,6).map(w=>wordList.includes(w)?w:'other').join('.');
      const safeValue=v=>v && v.length<=48 && /^[\p{L}][\p{L} .·•'-]*$/u.test(v) &&
        !/^(?:姓名|学生姓名|学生名称|提交状态|学生|班级|待批阅|批阅|批改|操作|未提交|已提交|全部班级)$/.test(v);
      const state=/^(?:待批|待批阅|待批改|未批阅|未批改|未交|未提交|已提交|已批阅|已批改|已退回|已打回|已完成|未完成|已交|待批复|已评阅|待评阅)$/;
      const facts={rows:0,ambiguous:0,name:0,status:0,positive:0,conflict:0,duplicate:0,simple:0,handler:0,
        declared:0,declared_review:0,declared_write:0,answer_number:0,student_number:0,singletons:0,blocked:0,templates};
      const matches=[],sigCache=new Map();
      const eventSignature=(anchor,item)=>{
        const owner=anchor.closest('[onclick]');
        if (!owner || !item.contains(owner)) return null;
        const raw=owner.getAttribute('onclick')?.trim()||'';
        const parsed=/^(?:return\s+)?([a-zA-Z_$][\w$]*(?:\.[a-zA-Z_$][\w$]*)?)\s*\(([^();{}]{0,600})\)\s*;?$/.exec(raw);
        const prefix=/^(?:javascript:\s*)?(?:return\s+)?([a-zA-Z_$][\w$]*(?:\.[a-zA-Z_$][\w$]*)?)\s*\(/.exec(raw);
        const unknown={kind:'COMPLEX',verb:prefix ? shape(prefix[1]):'other',
          ansi:Number(/^[\x20-\x7e]+$/.test(raw)),multi:Number(/;\s*\S/.test(raw)),
          chained:Number(/[()[\]]\s*\./.test(raw)),quoted:Number(/['"]/.test(raw)),href:Number(raw.includes('/work/')),
          helper:Number(/getAttribute|\.attr\(|\.data\(|\.dataset\b/i.test(raw))};
        if (!parsed || raw.length>750) return unknown;
        const name=parsed[1].split('.').pop();
        const slots=parsed[2].trim()?parsed[2].split(',').map(s=>s.trim()):[];
        const args=slots.map(s=>s==='this'?'this':/^(?:true|false|null|undefined|event)$/.test(s)?'state':
          /^(['"]?)\d{1,20}\1$/.test(s)?'number':/^(['"])[^"'\\<>]{0,220}\1$/.test(s)?'literal':'unknown');
        if (slots.length>18 || name.length>55 || args.includes('unknown')) return {...unknown,args:args.slice(0,18)};
        const forbidden=/save|submit|delete|publish|upload|remove|modify|grade|score|write|send|logout|reset|return|assign|dispatch/i;
        if (forbidden.test(name)) return {kind:'WRITE',verb:shape(name),args};
        const controls=slots.map((s,i)=>args[i]==='number'?s.replace(/['"]/g,''):'');
        const signature={kind:'CALL',verb:shape(name),args,source:0,review:0,write:0,scope:[],answer:null,user:null};
        const bodyPattern=new RegExp('(?:function\\s+'+name.replace(/\$/g,'\\$')+'|\\b'+name.replace(/\$/g,'\\$')+
          '\\s*[:=]\\s*function)\\s*\\(([^()]{0,300})\\)\\s*\\{','g');
        const bodies=sigCache.get(name)||[];
        if (!sigCache.has(name) && sigCache.size<16) for (const source of declarations) {
          if (!source.includes(name)) continue;
          bodyPattern.lastIndex=0;
          let m;
          while ((m=bodyPattern.exec(source)) && bodies.length<3) {
            const params=m[1].split(',').map(t=>t.trim());
            const start=bodyPattern.lastIndex;
            let depth=1,end=start,quote='';
            while (end<source.length && end-start<=4500 && depth) {
              const ch=source[end++];
              if (quote) {if (ch==='\\') end++;else if (quote===ch) quote='';continue;}
              if (ch==='"' || ch==="'" || ch==='\x60') {quote=ch;continue;}
              if (ch==='{') depth++;
              if (ch==='}') depth--;
            }
            if (depth) continue;
            if (end>start && end-start<=4500) bodies.push([params,source.slice(start,end)]);
          }
        }
        if (sigCache.size<16) sigCache.set(name,bodies);
        const keys=['workId','workid','courseid','courseId','cpi','clazzid','clazzId','answerId','answerid','workAnswerId',
          'userId','userid','stuId','studentId','uid','workAnswerid','questionId','id'];
        if (bodies.length===1) {
          const [params,body]=bodies[0];
          signature.source=1;
          signature.review=Number(body.includes('/work/library/review-work') && /(?:window\.open|location\.href|\.src\s*=)/.test(body));
          signature.write=Number(/(?:save|delete|submit|publish|post|fetch|ajax|update|logout|reset|remove|write|upload|score|grade)\s*[\s.(=]/i.test(body));
          signature.scope=params.map((k,i)=>keys.includes(k)?k:args[i]==='this'?'this':'other').slice(0,18);
          signature.reader={
            review:Number(body.includes('/work/library/review-work')),mark:Number(/\/work\/mark(?:[?"']|$)/.test(body)),
            work:Number(body.includes('/work/')),library:Number(body.includes('/work/library/')),
            open:Number(/\b(?:window\.)?open\s*\(/.test(body)),location:Number(/\blocation(?:\.href)?\s*=/.test(body)),
            source:Number(/\.src\s*=/.test(body)),ajax:Number(/\.ajax\s*\(|\.get\s*\(|\bfetch\s*\(|XMLHttpRequest/.test(body)),
            nearest:Number(/\.(?:parent|parents|closest)\s*\(/.test(body)),select:Number(/\.find\s*\(/.test(body)),
            checkbox:Number(/checkbox/i.test(body)),val:Number(/\.val\s*\(\s*\)/.test(body)),
            answer:Number(/(?:work)?answerid/i.test(body)),person:Number(/userid|studentid|stuid|uid\b/i.test(body))};
          signature.keys=[...new Set([...body.matchAll(/(?:\.attr|\.data|\.getAttribute)\s*\(\s*['"]([a-zA-Z_-]{1,36})['"]\s*\)/g)].slice(0,32)
            .map(m=>m[1].replace(/^data-/,'').replace(/[-_]/g,'').toLowerCase()).map(key=>
            ['workanswerid','workanswerids','answerid','userid','uid','stuid','studentid','workid','courseid',
              'clazzid','classid','cpi','value','id','name','url','href','status','index','workstatus','answerstatus','type'].includes(key)?key:'other'))];
          signature.source=1;
          signature.review=Number(signature.reader.review && (signature.reader.open || signature.reader.location || signature.reader.source));
          signature.write=Number(/(?:save|delete|submit|publish|post|fetch|ajax|update|logout|reset|remove|write|upload|score|grade)\s*[\s.(=]/i.test(body));
          signature.scope=params.map((k,i)=>keys.includes(k)?k:args[i]==='this'?'this':'other').slice(0,18);
          for (const [k,names] of [['answer',['workAnswerId','workAnswerid','answerId','answerid']],['user',['userId','userid','uid','stuId','studentId']]]) {
            const ids=params.flatMap((name,i)=>names.includes(name) && /^[1-9]\d{0,19}$/.test(controls[i])?[controls[i]]:[]);
            if (ids.length===1) signature[k]=ids[0];
          }
          for (const [names,value] of [[['courseid','courseId'],qs.get('courseid')],[['cpi'],qs.get('cpi')],
              [['workId','workid'],rosterWork],[['clazzid','clazzId'],group]]) {
            const values=params.flatMap((n,i)=>names.includes(n)?[controls[i]]:[]);
            if (values.length && (values.length!==1 || values[0]!==value)) signature.kind='CONFLICT';
          }
        }
        return signature;
      };
      if (listScope && !tables.length && controls.length<=200) for (const a of controls) {
        const li=a.closest('li,[role=listitem],article,div[role=row]');
        if (!li || li.closest('form,[contenteditable],template,textarea') || !shown(li)) continue;
        let row=li;
        for (let depth=0;depth<4;depth++) {
          const parent=row.parentElement;
          if (!parent || parent.matches('body,html,form,table,template,[contenteditable]') ||
              controls.filter(c=>parent.contains(c)).length!==1 || parent.children.length>50) break;
          row=parent;
          if (row.matches('ul,ol,article,[role=row],[role=listitem]') && row.children.length>1) break;
        }
        if ([...row.querySelectorAll('*')].length>150 || row.querySelector('textarea,[contenteditable],form,script,table')) {
          facts.blocked++;continue;
        }
        const leaves=[...row.querySelectorAll('span,b,div,p,strong,em,h3,h4,i,label,li,a,small,dd,[role=cell]')]
          .filter(n=>shown(n) && !n.children.length && !n.contains(a) && !a.contains(n));
        const nameSet=new Set(),states=new Set(),fields=new Set(),proofs=new Set(),groupsFound=new Set();
        const tags=new Set(),classNames=new Set(),workIds=new Set(),clazzIds=new Set(),accounts=new Set(),courses=new Set();
        const acceptName=v=>{const name=v?.trim();if (safeValue(name)) nameSet.add(name);};
        const names=/^(?:姓名|学生姓名|学生名称)\s*[：:]\s*(\S.{0,47})$/;
        const studentRole=/(?:^|[\s_-])(?:student|stu|user|real|full|member|person)[_-]?name(?:$|[\s_-])/i;
        const put=(set,v)=>{if (/^[1-9]\d{0,19}$/.test(v||'')) set.add(v);};
        const all=[row,...row.querySelectorAll('*')];
        for (const el of all) {
          if (!shown(el) && !el.matches('input[type=hidden]')) continue;
          for (const [key,data] of [...el.attributes].slice(0,40).map(att=>[att.name.toLowerCase().replace(/^data-/,'').replace(/[-_]/g,''),att.value])) {
            if (['clazzid','classid','selectclassid'].includes(key)) {put(clazzIds,data);fields.add('group');}
            if (['workid','assignmentid'].includes(key)) {put(workIds,data);fields.add('work');}
            if (key==='courseid') {put(courses,data);fields.add('course');}
            if (key==='cpi') {put(accounts,data);fields.add('cpi');}
            if (['workanswerid','answerid'].includes(key)) {put(proofs,data);fields.add('answer');}
            if (['userid','uid','studentid','stuid'].includes(key)) {put(groupsFound,data);fields.add('user');}
            if (['studentname','stuname','username','realname'].includes(key)) {acceptName(data);fields.add('name');}
          }
          if (el.matches('input[type=hidden],input[type=checkbox]')) {
            const k=(el.name||el.id||'').replace(/[-_]/g,'').toLowerCase();
            if (['workanswerid','answerid'].includes(k)) {put(proofs,el.value);fields.add('answer_control');}
            if (['userid','uid','studentid','stuid'].includes(k)) {put(groupsFound,el.value);fields.add('user_control');}
            if (['studentname','stuname','username','realname'].includes(k)) {acceptName(el.value);fields.add('name_control');}
          }
          if (el.matches('[title]') && !el.children.length) tags.add('title');
          if (el.matches('input[type=checkbox]')) tags.add('checkbox');
          if (el.matches('img')) tags.add('image');
          if (el.matches('input[type=hidden]')) tags.add('hidden');
          if (el.matches('a[href][onclick]')) tags.add('onclick_anchor');
          if (el.hasAttribute('data-url') || el.hasAttribute('data-href')) tags.add('data_link');
          const style=el.getAttribute('class')||'';
          if (studentRole.test(style) && !el.closest('button,textarea,form') && !el.querySelector('input,button,select')) {
            acceptName(el.innerText);acceptName(el.title);
            fields.add('name_role');
          }
          if (/(?:^|[\s_-])(?:clazz|class|banji)[_-]?name(?:$|[\s_-])/i.test(style)) classNames.add(el.innerText.trim());
        }
        for (const el of leaves) {
          const txt=el.innerText.trim(),m=names.exec(txt);
          if (m) acceptName(m[1]);
          if (state.test(txt)) states.add(txt);
          if (/^(?:班级|所属班级|学生班级|教学班级)\s*[：:]/.test(txt)) classNames.add(txt.replace(/^[^：:]+[：:]\s*/,''));
          if (txt===label) tags.add('class_label');
        }
        const code=eventSignature(a,row);
        if (!code) {facts.blocked++;continue;}
        const {answer,user,...event}=code;
        if (answer) put(proofs,answer);
        if (user) put(groupsFound,user);
        const liCells=[...row.children].filter(n=>n.tagName==='LI');
        const box=liCells[0]?.querySelector('input[type=checkbox]');
        // This read path never depends on the presence, type, value or
        // visibility of a scoring widget. Keep a fixed bit for each gate.
        const checkboxCount=liCells[0]?.querySelectorAll('input[type=checkbox]').length||0;
        const isMark=nativeReader;
        const targets=[...(liCells[9]?.querySelectorAll('a[onclick]')||[])].filter(isMark);
        const clickCount=liCells[9]?.querySelectorAll('[onclick]').length||0;
        const gates={
          ul:Number(row.tagName==='UL'),ten:Number(liCells.length===10),shown:Number(liCells.every(shown)),
          last:Number(liCells[9]===li),one_checkbox:Number(checkboxCount===1),one_handler:Number(targets.length===1 && targets[0]===a),
          anchor:Number(a.matches('a[onclick]')),paragraph:Number(a.closest('p')?.closest('li')===li),
          mark_this:Number(/^(?:return\s+)?toMarkWork\s*\(\s*this\s*\)\s*;?$/.test(a.getAttribute('onclick')?.trim()||'')),
          single_call:Number(code.kind==='CALL'),declared:Number(code.source===1),no_write:Number(!code.write)};
        const exactColumns=Object.values(gates).every(Boolean);
        const named=el=>[...el.classList].some(k=>/(?:^|[-_])name$/i.test(k) || /Name$/.test(k));
        const candidates=[...(liCells[1]?.querySelectorAll('div')||[])].filter(node=>
          named(node) && shown(node) && !node.querySelector('button,textarea,input,select,[onclick]') &&
          !node.closest('button,[onclick],[contenteditable]') && safeValue(node.innerText.trim()));
        const statusCell=liCells[5]?.innerText.trim()||'';
        const gateFacts={...gates,passed:Number(exactColumns),checkboxes:Math.min(3,checkboxCount),
          handlers:Math.min(3,clickCount),mark_handlers:Math.min(3,targets.length),visible_cells:Math.min(20,liCells.filter(shown).length),
          name_role:Number(!!liCells[1] && named(liCells[1])),name_leaves:Math.min(3,candidates.length),
          status_slot:Number(state.test(statusCell)),nonhidden_input:Number(!!liCells[8]?.querySelector('input:not([type=hidden])')),
          data_present:Number(!!a.getAttribute('data')?.trim())};
        if (!facts.columns) facts.columns={};
        for (const [key,bit] of Object.entries({...gates,passed:gateFacts.passed,name_role:gateFacts.name_role,
              one_name:Number(candidates.length===1),status_slot:gateFacts.status_slot,nonhidden_input:gateFacts.nonhidden_input,
              data_present:gateFacts.data_present})) facts.columns[key]=(facts.columns[key]||0)+bit;
        // This platform template uses CSS columns instead of labelled text:
        // a single name leaf in slot two and an independent status in six.
        if (exactColumns) {
          fields.add('native_columns');
          if (gateFacts.name_role && candidates.length===1) {
            acceptName(candidates[0].innerText);
            fields.add('native_name');
          }
          if (gateFacts.status_slot) {states.add(statusCell);fields.add('native_status');}
        }
        const fixedAttrs=el=>{
          if (!el) return [];
          const keys=['id','value','name','type','workid','workanswerid','workanswerids','answerid','workuserid','userid','uid',
            'stuid','studentid','user','classid','clazzid','selectclassid','cpi','courseid','status','submit','evaluation','workstatus',
            'markstatus','studentname','stuname','username','realname','name','answer','work','answerkey','action','url','href',
            'data','class','onclick','title','target','tabindex','index','aria-hidden','checked','disabled','topicid','answerstatus','stuworkid'];
          return [...el.attributes].slice(0,28).map(attr=>{
            const key=attr.name.toLowerCase().replace(/^data-/,'').replace(/[-_]/g,'');
            const v=attr.value;
            return {key:keys.includes(key)?key:'other',data:Number(attr.name.startsWith('data-')),
              kind:!v?'EMPTY':v==='0'?'ZERO':/^[1-9]\d{0,19}$/.test(v)?'POSITIVE':/^\d+[_|,.-]\d+$/.test(v)?'PAIR':
                /^(?:https:|\/)/.test(v)?'LINK':/^[a-zA-Z_$][\w$]*\s*\(/.test(v)?'CALL':'OTHER',
              binding:/^[1-9]\d{0,19}$/.test(v) && v===qs.get('courseid')?'COURSE':
                v===rosterWork?'WORK':v===group?'GROUP':v===qs.get('cpi')?'CPI':'OTHER'};
          });
        };
        const nativeFields={row:fixedAttrs(row),checkbox:fixedAttrs(box),action:fixedAttrs(a),parent:fixedAttrs(a.parentElement)};
        if (exactColumns) {
          // Keep unknown provider handles inside the response scope. A
          // checkbox alone is never interpreted as a work answer identifier.
          if (box && !box.disabled && /^[1-9]\d{0,19}$/.test(box.getAttribute('value')||'') &&
              ![rosterWork,group,qs.get('courseid'),qs.get('cpi')].includes(box.value)) {
            fields.add('positive_checkbox');
          }
          const checkboxKeys=['workanswerid','workanswerids','answerid','answerids'];
          if (box && checkboxKeys.includes((box.name||'').replace(/[-_]/g,'').toLowerCase())) put(proofs,box.value);
        }
        const sourceId=exactColumns && /^[1-9]\d{0,19}$/.test(row.id||'') &&
          ![rosterWork,group,qs.get('courseid'),qs.get('cpi')].includes(row.id)?row.id:null;
        const data=a.getAttribute('data')?.trim();
        const nativeTarget=data && data.length<=3800 && !/[\\#\s]/.test(data) && URL.canParse(data,expected)?
          new URL(data,expected):null;
        const link={present:Number(!!data),same:0,path:'UNOBSERVED',keys:[],course:0,cpi:0,work:0,group:0,
          row_equal:0,answer_equal:0,user_equal:0,duplicates:0,action:0};
        if (nativeTarget) {
          const dest=nativeTarget,params=dest.searchParams;
          const access=['courseid','clazzid','classid','cpi','workid','id','answerid','workanswerid','userid','uid','studentid',
            'stuid','workansweruserid','workanswerclassid','answeruserid','workanswer','topicid','status','type',
            'evaluation','search','pages','size','order','sort','mode','from','v','enc','enc2','ut','time','t','perspectivetype','ispreview','selectclassid'];
          link.same=Number(dest.origin===url.origin && !dest.username && !dest.password && dest.protocol==='https:');
          link.path=!link.same?'OFFSITE':dest.pathname==='/mooc2-ans/work/library/review-work'?'LIBRARY_REVIEW':
            dest.pathname==='/mooc2-ans/work/mark'?'MARK':dest.pathname.startsWith('/mooc2-ans/work/')?'WORK':'OTHER';
          link.segments=dest.pathname.split('/').slice(1,7).map(v=>
            ['mooc2-ans','work','library','review-work','review','mark','mark-work','marking','view','answer','answer-detail','paper','work-answer','answer-view','view-work'].includes(v)?v:'other');
          link.keys=[...params.keys()].slice(0,24).map(k=>access.includes(k.toLowerCase())?k.toLowerCase():'other');
          link.duplicates=Number(params.size!==new Set([...params.keys()].map(k=>k.toLowerCase())).size);
          link.action=Number(/save|submit|delete|logout|post|action|publish|remove|remove|update|write|upload|score|grade|reset|logout|dispatch|send|edit|callback|redirect|login|token|password/i.test(dest.pathname+' '+[...params.keys()].join(' ')));
          const bind=(keys,value)=>{
            const values=keys.flatMap(k=>params.getAll(k));
            return Number(!!value && values.length===1 && values[0]===value);
          };
          link.course=bind(['courseid','courseId'],qs.get('courseid'));
          link.cpi=bind(['cpi'],qs.get('cpi'));
          link.work=bind(['workid','workId'],rosterWork);
          link.group=bind(['clazzid','clazzId','classId'],group);
          const answerKeys=['workAnswerId','workAnswerid','workanswerid','answerid','answerId'];
          const personKeys=['userId','userid','uid','studentId','stuId'];
          link.row_equal=bind(answerKeys,sourceId);
          link.answer_equal=Number(proofs.size===1 && bind(answerKeys,[...proofs][0]));
          link.user_equal=Number(groupsFound.size===1 && bind(personKeys,[...groupsFound][0]));
          const rowFields=[...row.attributes].filter(att=>/^[1-9]\d{0,19}$/.test(att.value)).slice(0,12);
          const attrRole=k=>{
            const name=k.toLowerCase().replace(/^data-/,'').replace(/[-_]/g,'');
            return ['id','value','studentid','stuid','userid','uid','userid','answerid','workanswerid','workid','courseid',
              'answeruserid','workuserid','clazzid','classid','cpi','workansweruserid','isanswered','score','index','user',
              'workanswer','workanswerids','answerstatus','answer','workstatus'].includes(name)?name:'other';
          };
          const rowProbe=att=>({field:attrRole(att.name),data:Number(att.name.startsWith('data-')),
            answer:bind(answerKeys,att.value),person:bind(personKeys,att.value),box:Number(box?.value===att.value),
            non_scope:Number(![rosterWork,group,qs.get('courseid'),qs.get('cpi')].includes(att.value)),
            extra:Number([...params].some(([k,v])=>!access.includes(k.toLowerCase()) && v===att.value))});
          link.row_attrs=rowFields.map(rowProbe);
          link.cpi_omitted=Number(![...params.keys()].some(k=>k.toLowerCase()==='cpi'));
          link.answer_positive=Number(answerKeys.flatMap(k=>params.getAll(k)).length===1 &&
            answerKeys.some(k=>/^[1-9]\d{0,19}$/.test(params.get(k)||'')));
          link.unrecognized=[...params].filter(([k])=>!access.includes(k.toLowerCase())).slice(0,4)
            .map(([k,v])=>({form:/^[A-Za-z]{1,20}$/.test(k)?'word':/^[A-Za-z0-9_-]{1,34}$/.test(k)?'identifier':'other',
              length:Math.min(48,k.length),value:!v?'empty':/^0$/.test(v)?'zero':/^[1-9]\d{0,19}$/.test(v)?'positive':
                /^[a-f0-9]{16,128}$/i.test(v)?'digest':'other',matches_row:Number(rowFields.some(att=>att.value===v))}));
          const equivalent=rowFields.filter(att=>bind(answerKeys,att.value) &&
            ![rosterWork,group,qs.get('courseid'),qs.get('cpi')].includes(att.value));
          link.attr_equal=Number(equivalent.length===1 && equivalent[0].name!=='id');
          const alternate=personKeys.flatMap(k=>params.getAll(k));
          link.row_person=bind(personKeys,sourceId);
          if (exactColumns && link.same && link.path==='LIBRARY_REVIEW' && !link.action && !link.duplicates && link.course &&
              (link.cpi || link.cpi_omitted) && link.work && link.group && (link.row_equal || link.answer_equal || link.attr_equal)) {
            if (link.attr_equal) put(proofs,equivalent[0].value);
            if (link.row_equal) put(proofs,sourceId);
            if (alternate.length===1) put(groupsFound,alternate[0]);
          }
        }
        const cells=[...row.children].filter(shown);
        const shortTag=node=>['LI','UL','OL','DIV','P','SPAN','A','BUTTON','EM','INPUT','IMG','I','LABEL','STRONG','TD','TR']
          .includes(node?.tagName)?node.tagName:'OTHER';
        const meta=node=>{
          const content=node.textContent.trim(),names=[...node.attributes].flatMap(a=>{
            if (!a.name.startsWith('data-')) return [];
            const key=a.name.slice(5).replace(/[-_]/g,'').toLowerCase();
            return ['workid','answerid','workanswerid','userid','uid','name','studentname','stuname','username','realname',
              'id','clazzid','classid','cpi','courseid','status','userid','workstatus','workscore','score','state','submit',
              'url','href','link','index','type','studentid','stuid','user','answer','class','work','student'].includes(key)?[key]:['other'];
          });
          const kind=!content?'EMPTY':state.test(content)?'STATUS':content===label?'GROUP':
            review.test(content)?'ACTION':/^\d+$/.test(content)?'NUMBER':
            /^\d{4}[-./年]\d{1,2}[-./月]/.test(content)?'DATE':safeValue(content)?'WORD':'OTHER';
          return {tag:shortTag(node),kind,style:[...node.classList].slice(0,4).map(shape),data:names.slice(0,5),
            title:node.hasAttribute('title')?(node.title.trim()===content?'SAME':'OTHER'):'NONE',
            handler:Number(node.hasAttribute('onclick')),link:Number(node.hasAttribute('href')),
            controls:Math.min(9,node.querySelectorAll('input').length),
            children:[...node.children].slice(0,6).map(c=>[shortTag(c),...Array.from(c.classList).slice(0,2).map(shape)])};
        };
        const summary={native_link:link,native_fields:nativeFields,container:meta(row),columns:cells.slice(0,16).map(meta),
          action_path:[a,a.parentElement,li].filter(el=>el && row.contains(el)).map(meta)};
        const profile={column_gates:gateFacts,tag:row.tagName==='UL'?'UL':row.tagName==='LI'?'LI':row.tagName==='DIV'?'DIV':'OTHER',
          siblings:Math.min(cells.length,24),role_map:cells.slice(0,16).map(c=>{
            const text=c.textContent.trim();
            return c.contains(a)?'ACTION':state.test(text)?'STATUS':text===label?'LABEL':studentRole.test(c.className)?'NAME':
              c.matches('[title]')?'TITLE':/^\d+$/.test(text)?'NUMBER':!text?'EMPTY':'OTHER';
          }),features:[...tags].sort(),fields:[...fields].sort(),handler:event};
        const prior=templates.find(t=>JSON.stringify(t.profile)===JSON.stringify(profile));
        if (prior) prior.count++;
        else if (templates.length<6) templates.push({profile,count:1,...(templates.length<2?{structure:summary}:{})});
        facts.rows++;
        if (row===li) facts.singletons++;
        facts.handler++;
        if (code.kind==='CALL') facts.simple++;
        if (code.source) facts.declared++;
        if (code.review) facts.declared_review++;
        if (code.write) facts.declared_write++;
        if (proofs.size===1) facts.answer_number++;
        if (groupsFound.size===1) facts.student_number++;
        if (nameSet.size===1) facts.name++;
        if (states.size===1) facts.status++;
        if (clazzIds.size>1 || workIds.size>1 || accounts.size>1 || courses.size>1 ||
            classNames.size>1 || [...classNames].some(v=>v!==label) || [...clazzIds].some(v=>v!==group) ||
            [...workIds].some(v=>v!==rosterWork) || [...accounts].some(v=>v!==qs.get('cpi')) ||
            [...courses].some(v=>v!==qs.get('courseid')) || code.kind==='CONFLICT') {
          facts.conflict++;continue;
        }
        if (nameSet.size!==1 || states.size>1 || proofs.size>1 || groupsFound.size>1) {facts.ambiguous++;continue;}
        const checkbox=exactColumns && fields.has('positive_checkbox')?box.value:null;
        if (code.kind!=='CALL' || code.write || (proofs.size!==1 && groupsFound.size!==1 && !checkbox && !sourceId)) {facts.blocked++;continue;}
        const identity=proofs.size?[...proofs][0]:null;
        const person=groupsFound.size?[...groupsFound][0]:null;
        const status=[...states][0]||null;
        const inertClone=el=>{
          const allowed=['UL','LI','DIV','P','SPAN','A','EM','INPUT','I','LABEL','STRONG','SMALL','B','IMG','TIME','H3','H4'];
          const attributes=[...el.attributes].filter(a=>/^(?:class|id|name|type|value|checked|disabled|(?:data-)?[a-zA-Z_-]{1,42})$/.test(a.name) &&
            !/^(?:on|src|href|aria|style|nonce|is$|action|form|integrity|ping|title|role|target|autofocus|download|name$)/i.test(a.name) &&
            /^[A-Za-z0-9_. -]{1,140}$/.test(a.value)).map(a=>[a.name,a.value]);
          const tag=allowed.includes(el.tagName)?el.tagName:'SPAN';
          if (tag==='INPUT' && !['checkbox','hidden'].includes(el.type)) return ['SPAN',[],[]];
          // Remove every sibling action from the detached structural copy.
          // The return control never becomes part of the provider invocation.
          const children=[...el.children].filter(child=>!marked || !liCells[9].contains(el) ||
            child===a || child.contains(a) || a.contains(child));
          return [tag,attributes,children.slice(0,32).map(inertClone),Number(el===a)];
        };
        if (nativeTarget && (!link.same || link.action || link.duplicates ||
            (nativeTarget.searchParams.has('courseid') && !link.course) ||
            (nativeTarget.searchParams.has('cpi') && !link.cpi) ||
            (nativeTarget.searchParams.has('clazzid') && !link.group) ||
            (nativeTarget.searchParams.has('workid') && !link.work))) {facts.conflict++;continue;}
        // Completed rows never become writable controls. Bind their separate
        // read-only key to both the exact native row and its displayed score.
        const submittedScore=marked && exactColumns && row===a.closest('ul') ? observedCompletedShape(a) : null;
        const graded=!!(exactColumns && gateFacts.status_slot && states.size===1 && status===statusCell &&
          (gradedState.test(status) || submittedScore!==null) && identity && nativeTarget && link.same && link.path==='LIBRARY_REVIEW' &&
          link.course && link.group && link.work && (link.answer_equal || link.row_equal || link.attr_equal) && !link.action && !link.duplicates);
        const scores=graded?[...liCells[8].querySelectorAll('input[name=score],input.score,input[type=text]')]:[];
        const original=submittedScore??(graded && scores.length===1 && shown(scores[0]) && !liCells[8].innerText.trim() ? scores[0].value.trim() :
          graded && !liCells[8].children.length?liCells[8].innerText.trim():'');
        const scoredValue=graded && /^(?:0|[1-9]\d{0,3})(?:\.\d{1,3})?$/.test(original)?original:null;
        const trusted=exactColumns && status && (graded || /^(?:待批|待批阅|待批改|未批阅|未批改|待评阅)$/.test(status)) &&
          (identity || checkbox || sourceId) && !code.write && code.source===1;
        matches.push({name:[...nameSet][0],status,identity,person,checkbox,sourceId,rawTarget:exactColumns?nativeTarget?.href:null,control:Number(!!exactColumns),
          graded,prior:scoredValue,graded_source:graded?(submittedScore!==null?'FILTER_AND_SCORE_VIEW':'EXPLICIT_STATE'):null,mirror:trusted ? inertClone(row):null,
          answer_entry:!!(identity && code.review && code.source && !code.write),binding:[identity,person,checkbox,sourceId]});
      }
      for (const item of matches) {
        if (matches.filter(x=>item.identity && item.identity===x.identity || item.person && item.person===x.person || item.checkbox && item.checkbox===x.checkbox || item.sourceId && item.sourceId===x.sourceId || item.rawTarget && item.rawTarget===x.rawTarget).length!==1) {
          facts.duplicate++;continue;
        }
        facts.positive++;
        records.push(item);
      }
      if (fragment) evidence.native_rows=facts;
      // Describe only the native pager and action forms. A numeric button
      // provides no authority to assemble another XHR or to run a handler.
      const numbers=new Set(),active=new Set();
      const pagers=[...root.querySelectorAll('div.pageDiv,.pagination,[role=navigation][aria-label*=页]')].filter(shown).slice(0,8);
      const pagination={containers:pagers.length,current:null,visible_pages:[],next:false,handlers:0,links:0};
      for (const pager of pagers) for (const el of [...pager.querySelectorAll('li,a,button,[role=button]')].slice(0,200)) {
        if (!shown(el) || el.matches('[disabled],[aria-disabled=true],.xl-disabled,.disabled')) continue;
        const value=el.innerText.trim();
        if (/^[1-9]\d{0,3}$/.test(value)) {
          numbers.add(Number(value));
          if (el.matches('.xl-active,.active,[aria-current=page]')) active.add(Number(value));
        }
        if (el.matches('.xl-nextPage,[rel=next]') || value==='下一页') pagination.next=true;
        if (el.matches('[onclick]')) pagination.handlers++;
        if (el.matches('a[href]') && !/^(?:#|javascript:|$)/i.test(el.getAttribute('href').trim())) pagination.links++;
      }
      if (pagers.length===1) {
        pagination.current=active.size===1?[...active][0]:null;
        pagination.visible_pages=[...numbers].sort((a,b)=>a-b).slice(0,20);
      }
      if (fragment) {
        const sourcePages={total:[],page:[],size:[],pages:[]};
        const classify={total:'total',totalcount:'total',totalnum:'total',recordcount:'total',count:'total',totalrecords:'total',
          totalpage:'pages',totalpages:'pages',pagecount:'pages',page:'page',pages:'page',currentpage:'page',
          pagenum:'page',currentpagenum:'page',pageno:'page',pagesize:'size',size:'size'};
        for (const el of [...root.querySelectorAll('input[type=hidden]')].slice(0,900)) {
          if (el.closest('table,li,[role=row],form[method=post]') || !/^(?:0|[1-9]\d{0,4})$/.test(el.value)) continue;
          for (const key of new Set([el.name,el.id].map(k=>k.toLowerCase()))) {
            if (Object.hasOwn(classify,key) && (el.value!=='0' || classify[key]==='total')) sourcePages[classify[key]].push(Number(el.value));
          }
        }
        const project=values=>new Set(values).size===1?values[0]:null;
        pagination.declared=Object.fromEntries(Object.entries(sourcePages).map(([k,values])=>[k,project(values)]));
        const refusedShape=listOnly && requestedPage>1 && !records.length;
        if(marked || refusedShape){
          // Preserve bounded structural facts only. Do not expose captions,
          // names, raw classes, IDs, onclick strings, row text or signed URLs.
          const items=[...root.querySelectorAll('ul,ol,article,tr,[role=row]')].slice(0,450);
          const candidates=items.filter(el=>el.querySelector(':scope>td,:scope>[role=cell]') ||
            el.matches('ul,ol,article') && el.querySelectorAll(':scope>li').length>=5);
          const info={totals:sourcePages.total.length,zero:sourcePages.total.filter(v=>v===0).length,
            contradictory:Number(new Set(sourcePages.total).size>1),html:Math.min(5000,root.children.length),
            tables:tables.length,lists:items.filter(e=>e.matches('ul,ol')).length,structural:candidates.length,
            visible:candidates.filter(shown).length,markers:0,no_grade:0,spinner:0,templates:[]};
          const clean=node=>(node?.textContent||'').replace(/\s+/g,'').replace(/[。！!~～]+$/,'').slice(0,40);
          const indicator=/^(?:暂无(?:相关|符合条件的|更多)?(?:学生|名单|数据|作业|作答|记录|答卷|内容|结果)|暂无(?:已批阅|已批改)(?:的)?(?:学生|学生作业|作业|记录|答卷)|(?:未找到|没有|未查询到|没有找到|未搜索到)(?:符合条件的|相关)?(?:作业|数据|学生|学生作业|记录|结果|名单)|暂无|无数据|无记录)$/;
          const leaves=[...root.querySelectorAll('div,p,li,span,em,td,h2,h3,a,button,b,strong,label')].slice(0,4000)
            .filter(e=>!e.children.length && shown(e));
          for(const leaf of leaves){
            const txt=clean(leaf);
            if(outsideRow(leaf) && indicator.test(txt))info.markers++;
            if(/^(?:暂无已批阅|暂无已批改|暂无已评阅|没有已批阅|暂无批阅记录)/.test(txt))info.no_grade++;
            if(/^(?:加载中|正在加载|请稍候|数据加载中)(?:\.{1,4}|…)?$/.test(txt))info.spinner++;
          }
          function outsideRow(el){return !el.closest('ul:has(> li:nth-child(5)),tr:has(td+td),[role=row],form,textarea,[contenteditable]');}
          const options=[...root.querySelectorAll('a,button,span[onclick],div[onclick],[role=button],input[type=button]')].slice(0,1400);
          const allControls=options.filter(e=>!e.closest('pre,code,form,textarea,[contenteditable]'));
          info.actions={found:allControls.length,shown:allControls.filter(shown).length,
            native:allControls.filter(nativeReader).length,graded:allControls.filter(e=>gradedLabel.test(clean(e))).length,
            accepted:controls.length,old:allControls.filter(e=>review.test(clean(e))).length,
            data:allControls.filter(e=>e.hasAttribute('data')).length};
          info.has_rows=Number(!!root.querySelector('input[type=checkbox],input[name=score],[data-workanswerid],input[workanswerid]'));
          info.scopes=Number(listScope);
          const patterns=new Map();
          for(const r of candidates.slice(0,100)){
            const cells=[...r.children].filter(n=>n.matches('li,td,[role=cell]'));
            const status=s=>gradedState.test(s)?'GRADED':/^(?:待批|待批改|待批阅|未批阅|待评阅|未批改)$/.test(s)?'PENDING':
              /^(?:已退回|已打回|已退回重做|已重批)$/.test(s)?'RETURNED':
              /^(?:已交|未交|未提交|已提交|未完成|已完成)$/.test(s)?'SUBMISSION':'OTHER';
            const category=a=>a.matches('a')?'A':a.matches('button')?'BUTTON':a.matches('span')?'SPAN':a.matches('input')?'INPUT':'OTHER';
            const shapes={kind:r.matches('ul')?'UL':r.matches('tr')?'TR':r.matches('ol')?'OL':'OTHER',
              visible:Number(shown(r)),columns:Math.min(32,cells.length),boxes:Math.min(4,r.querySelectorAll('input[type=checkbox]').length),
              name:Number(!!cells[1] && [...cells[1].classList].some(k=>/(?:^|[-_])name$|Name$/i.test(k))),
              status:status(clean(cells[5])),status_slots:cells.flatMap((e,i)=>status(clean(e))!=='OTHER'?[i+1]:[]).slice(0,4),
              score:!cells[8]?'MISSING':cells[8].querySelector('input:not([type=hidden])')?'INPUT':
                !clean(cells[8])?'EMPTY':/^\d{1,4}(?:\.\d{1,3})?分?$/.test(clean(cells[8]))?'NUMBER':'OTHER',
              tail:[...(cells.at(-1)?.querySelectorAll('a,button,[onclick],[role=button],input[type=button]')||[])].slice(0,5).map(a=>{
                const text=clean(a),inline=a.getAttribute('onclick')||'',data=a.getAttribute('data')||'';
                let target='NONE';
                if(data && URL.canParse(data,expected)){
                  const original=new URL(data,expected);
                  target=original.origin!==url.origin?'FOREIGN':
                    original.pathname==='/mooc2-ans/work/library/review-work'?'LIBRARY_REVIEW':'OTHER';
                }
                return {tag:category(a),shown:Number(shown(a)),action:nativeReader(a)?'NATIVE':
                  /save|delete|submit|write|grade|score|publish|update|edit|modify|returnWork/i.test(inline)?'MUTATION':inline?'OTHER':'NONE',
                  role:review.test(text)?'REVIEW':gradedLabel.test(text)?'VIEW':
                    /^(?:重新批阅|重新批改|重批|修改成绩|修改分数|修改批阅)$/.test(text)?'CHANGE':
                    /^(?:退回|打回|发回重做)$/.test(text)?'RETURN':'OTHER',
                  label:Number(!!text),nested:Number(!!a.closest('p')),data:target};
              })};
            const k=JSON.stringify(shapes);
            if(patterns.has(k))patterns.get(k).count++;
            else if(patterns.size<4)patterns.set(k,{count:1,...shapes});
          }
          info.templates=[...patterns.values()];
          info.classification=info.contradictory?'CONFLICTING_TOTAL':
            candidates.length||allControls.some(nativeReader)||info.has_rows?'ROW_MARKUP':
              info.spinner?'LOADING':pagination.declared.total===0 && info.markers?'DECLARED_EMPTY':
              pagination.declared.total===0?'ZERO_ONLY':info.markers?'EMPTY_LABEL_ONLY':'UNRECOGNIZED';
          if(marked) evidence.fragment_shape=info;
          if(refusedShape){
            // Detached fragment observations cannot prove visibility, an
            // empty list, or session validity. Never project a row from them.
            const labels=leaves.filter(el=>outsideRow(el) &&
              !el.closest('table,ul,ol,pre,code,article,.stu_Answer,.student-answer,.mark_comment'));
            const access=labels.some(el=>/^(?:请先登录|登录已失效|登录已过期|登录超星|请重新登录|会话已过期|请登录后再试)$/.test(clean(el))) ||
              !!root.querySelector('form input[autocomplete=username],form input[autocomplete=current-password]');
            const busy=labels.some(el=>/^(?:加载中|正在加载|请稍候|数据加载中)(?:\.{1,4}|…)?$/.test(clean(el))) ||
              [...root.querySelectorAll('[aria-busy=true],[role=progressbar]')].slice(0,16).some(shown);
            const marker=labels.some(el=>indicator.test(clean(el)) || /^(?:暂无|没有)(?:待批阅|待批改)(?:的)?(?:学生|作业|答卷|记录)?$/.test(clean(el)));
            const shaped=!!(candidates.length || info.has_rows || allControls.some(nativeReader) || roster.length);
            const mixed=Number(access)+Number(busy)+Number(marker)+Number(shaped)>1;
            const layout=mixed?'MIXED_HINTS':access?'LOGIN_HINT':busy?'LOADING_HINT':shaped?'ROW_MARKUP':
              marker?'EMPTY_LABEL':root.querySelector('form,nav,main,article,table,[role=grid]')?'OTHER_LAYOUT':'UNCLASSIFIED';
            const {page,size,pages,total}=pagination.declared;
            const cardinality=info.contradictory?'CONFLICT':total===null?'UNAVAILABLE':total===0?'ZERO':
              total<(page-1)*size?'BELOW_WINDOW':total===(page-1)*size?'AT_BOUNDARY':
              total>pages*size?'OVER_CAPACITY':'ROWS_EXPECTED';
            pagination.refusal_shape={layout,cardinality,
              position:page===pages?'LAST':'INTERIOR',
              active:active.size>1 || pagers.length>1?'AMBIGUOUS':pagination.current===requestedPage?'MATCH':'ABSENT'};
            if(shaped){
              // Observe structure only. Structural resemblance cannot bind
              // a student, prove an empty page or authorize any answer GET.
              const evidenceRows={hidden:0,header:0,empty_label:0,loading:0,blank:0,student_shape:0,
                status_only:0,unmatched:0,table_rows:0,list_rows:0,role_rows:0,
                indicators:Math.min(99,root.querySelectorAll('input[type=checkbox],input[name=score],[data-workanswerid],input[workanswerid]').length),
                native_calls:Math.min(99,info.actions.native),bound_links:Math.min(99,roster.length),
                ambiguous:Math.min(99,facts.ambiguous),conflicts:Math.min(99,facts.conflict),blocked:Math.min(99,facts.blocked),
                limited:Number(items.length===450 || candidates.length>99 || options.length===1400)};
              // Sixth-column state and native action must belong to the
              // same sampled row. Never infer a row identity from a caption.
              const precheck={pending:0,graded:0,unknown:0,review:0,view:0,other:0,
                scope:0,grid:0,limit:0,missing:0,multiple:0,element:0,concealed:0,caption:0,
                container:0,parsed:0,excluded:0};
              const unresolved={submitted:0,finished:0,not_submitted:0,returned:0,pending_alias:0,
                compact_pending:0,compact_graded:0,missing_cell:0,hidden_cell:0,blank_cell:0,other_cell:0,
                sixth:0,elsewhere:0,several:0,ten_cells:0,score_widget:0,view_return:0};
              // The pending and graded parsers keep their exact literals.
              // Compare only fixed status words on unbound, list-only rows.
              const explainStatus=(row,cells,status)=>{
                const compact=status.replace(/\s+/g,'');
                const bucket=!cells[5]?.matches('li')?'missing_cell':!shown(cells[5])?'hidden_cell':
                  !compact?'blank_cell':/^(?:已交|已提交)$/.test(compact)?'submitted':compact==='已完成'?'finished':
                  /^(?:未交|未提交|未完成)$/.test(compact)?'not_submitted':/^(?:已退回|已打回)$/.test(compact)?'returned':
                  compact==='待批复'?'pending_alias':gradedState.test(compact)?'compact_graded':
                  /^(?:待批|待批阅|待批改|未批阅|未批改|待评阅)$/.test(compact)?'compact_pending':'other_cell';
                unresolved[bucket]++;
                const slots=cells.filter(cell=>shown(cell) && state.test(clean(cell)));
                unresolved[slots.length>1?'several':slots[0]===cells[5]?'sixth':'elsewhere']++;
                if(!row.matches('ul') || row.children.length!==10 || cells.length!==10 ||
                   !cells.every(cell=>cell.matches('li') && shown(cell)))return;
                unresolved.ten_cells++;
                const editors=cells[8].querySelectorAll('input:not([type=hidden]),select,textarea,[contenteditable]');
                if(editors.length===1 && shown(editors[0]) && editors[0].matches('input[type=text],input[type=number],input[name=score]'))
                  unresolved.score_widget++;
                const actions=cells[9].querySelectorAll('a,button,[role=button],input[type=button]');
                if(actions.length===2 && [...actions].every(shown) && nativeReader(actions[0]) &&
                   gradedLabel.test(clean(actions[0])) && /^(?:退回|打回|发回重做)$/.test(clean(actions[1])))unresolved.view_return++;
              };
              const nativeControls=allControls.filter(nativeReader);
              // Passive counts only, restricted to the unbound completed
              // caption. No form field, score, callback, link or student key
              // is returned. These maps die with this isolated evaluation.
              const signals={data:0,bound:0,answer:0,person:0,answer_pair:0,person_pair:0,
                row_echo:0,duplicate:0,conflict:0,both_unique:0};
              const seenAnswers=new Map(),seenPeople=new Map(),observations=[];
              const inspectKeys=(row,cells,a)=>{
                if(!a?.matches('a[data][onclick]') || !shown(a) || !cells[9]?.contains(a) ||
                   !gradedLabel.test(clean(a)))return;
                // Restrict to static data metadata. Never dereference this
                // destination or inspect a checkbox, answer or grade value.
                const raw=a.getAttribute('data').trim();
                if(!raw || raw.length>3800 || /[\\#\s]/.test(raw) || !URL.canParse(raw,expected))return;
                const target=new URL(raw,expected),q=target.searchParams;
                if(target.origin!==url.origin || target.protocol!=='https:' || target.username || target.password ||
                   target.pathname!=='/mooc2-ans/work/library/review-work' ||
                   /save|submit|delete|logout|post|action|publish|remove|update|write|upload|score|grade|reset|dispatch|send|edit|callback|redirect|login|token|password/i.test([...q.keys()].join(' ')))return;
                signals.data++;
                const one=keys=>{
                  const values=keys.flatMap(k=>q.getAll(k));
                  return values.length===1 && /^[1-9]\d{0,19}$/.test(values[0])?values[0]:null;
                };
                const answerKeys=['workAnswerId','workAnswerid','workanswerid','answerid','answerId'];
                const personKeys=['userId','userid','uid','studentId','stuId'];
                const keys=[...q.keys()].map(k=>k.toLowerCase());
                const answer=one(answerKeys),person=one(personKeys);
                const repeated=keys.length!==new Set(keys).size ||
                  [answerKeys,personKeys].some(names=>names.flatMap(k=>q.getAll(k)).length>1);
                const consistent=!repeated && listScope && !!rosterWork && !!group && !!qs.get('courseid') &&
                  one(['courseid','courseId'])===qs.get('courseid') &&
                  one(['clazzid','clazzId','classId'])===group && one(['workid','workId'])===rosterWork &&
                  (!keys.includes('cpi') || one(['cpi'])===qs.get('cpi'));
                if(!consistent){signals.conflict++;return;}
                signals.bound++;
                if(answer)signals.answer++;
                if(person)signals.person++;
                // Only typed attributes on the inert row count as independent
                // signals. A generic checkbox, opaque field or link is not one.
                const compare=(names,id)=>{
                  const tags=[...row.attributes].filter(t=>names.includes(t.name.toLowerCase().replace(/^data-/,'').replace(/[-_]/g,'')));
                  if(!tags.length || !id)return 0;
                  return tags.length===1 && tags[0].value===id?1:-1;
                };
                const proof=compare(['workanswerid','answerid'],answer);
                const personProof=compare(['userid','uid','studentid','stuid'],person);
                if(answer && row.id===answer)signals.row_echo++;
                if(proof===1)signals.answer_pair++;
                if(personProof===1)signals.person_pair++;
                const conflict=proof<0 || personProof<0 || !!(answer && answer===person) ||
                  [answer,person].some(v=>v && [rosterWork,group,qs.get('courseid'),qs.get('cpi')].includes(v));
                if(conflict)signals.conflict++;
                if(answer)seenAnswers.set(answer,(seenAnswers.get(answer)||0)+1);
                if(person)seenPeople.set(person,(seenPeople.get(person)||0)+1);
                observations.push({answer,person,paired:!conflict && proof===1 && personProof===1});
              };
              const preflight=(row,cells)=>{
                const status=cells[5]?.matches('li') && shown(cells[5])?cells[5].innerText.trim():'';
                if(/^(?:待批|待批阅|待批改|未批阅|未批改|待评阅)$/.test(status))precheck.pending++;
                else if(gradedState.test(status))precheck.graded++;
                else {precheck.unknown++;explainStatus(row,cells,status);}
                const readers=nativeControls.filter(el=>el.closest('ul,ol,article,tr,[role=row]')===row);
                const a=readers.length===1?readers[0]:null;
                if(status==='已完成')inspectKeys(row,cells,a);
                const label=a?.innerText?.trim()||'';
                if(gradedLabel.test(label) || /^查看(?:答卷|作业|作答)$/.test(label))precheck.view++;
                else if(review.test(label))precheck.review++;
                else precheck.other++;
                // Mirror the first list-entry refusal without invoking any
                // callback. Reaching the parser still conveys no authority.
                if(!listScope)return 'scope';
                if(tables.length)return 'grid';
                if(controls.length>200)return 'limit';
                if(!readers.length)return 'missing';
                if(!a)return 'multiple';
                if(!a.matches('a,button,[role=button]'))return 'element';
                if(!shown(a))return 'concealed';
                if(!review.test(label))return 'caption';
                if(!controls.includes(a))return 'excluded';
                const li=a.closest('li,[role=listitem],article,div[role=row]');
                if(!li || li.closest('form,[contenteditable],template,textarea') || !shown(li))return 'container';
                return 'parsed';
              };
              for(const row of candidates.slice(0,99)){
                const list=row.matches('ul,ol,article');
                evidenceRows[list?'list_rows':row.matches('tr')?'table_rows':'role_rows']++;
                if(!shown(row)){evidenceRows.hidden++;continue;}
                const cells=[...row.children].filter(cell=>cell.matches('td,li,[role=cell]'));
                if(row.closest('thead') || row.querySelector(':scope > th,:scope > [role=columnheader]')){
                  evidenceRows.header++;continue;
                }
                const signal=row.querySelector('input[type=checkbox],input[name=score],[data-workanswerid],input[workanswerid],a[href],[onclick],[role=button],button');
                const captions=cells.filter(shown).map(clean).filter(Boolean);
                if(!signal && captions.length<=1){
                  const label=captions[0]||'';
                  if(!label && !row.querySelector('img,svg,input,select,textarea')){evidenceRows.blank++;continue;}
                  if(indicator.test(label) || /^(?:暂无|没有)(?:待批阅|待批改)(?:的)?(?:学生|作业|答卷|记录)?$/.test(label)){
                    evidenceRows.empty_label++;continue;
                  }
                  if(/^(?:加载中|正在加载|请稍候|数据加载中)(?:\.{1,4}|…)?$/.test(label)){evidenceRows.loading++;continue;}
                }
                const status=captions.some(text=>state.test(text));
                if(status && cells.length>=3 && signal){
                  evidenceRows.student_shape++;
                  precheck[preflight(row,cells)]++;
                }
                else if(status)evidenceRows.status_only++;
                else evidenceRows.unmatched++;
              }
              pagination.refusal_shape.row_signals=evidenceRows;
              if(evidenceRows.student_shape)pagination.refusal_shape.precheck=precheck;
              if(precheck.unknown)pagination.refusal_shape.unresolved_state=unresolved;
              if(unresolved.finished){
                for(const item of observations){
                  if(seenAnswers.get(item.answer)>1 || seenPeople.get(item.person)>1)signals.duplicate++;
                  else if(item.paired)signals.both_unique++;
                }
                pagination.refusal_shape.row_keys=signals;
              }
            }
          }
        }
        pagination.inline_scripts=Math.min(30,root.querySelectorAll('script:not([src])').length);
        pagination.native_scripts=Math.min(30,declarations.filter(js=>/\bpages\b/.test(js) &&
          /\bsize\b/.test(js) && /pageDiv|xlPaging|pagination|paging|pageNum|jumpPage/i.test(js)).length);
        pagination.initialized=Number([...root.querySelectorAll('script:not([src])')].some(el=>
          /pageDiv|xlPaging|pagination|paging/i.test(el.textContent)));
      }
      if (fragment && pagination.current!==null && pagination.current!==requestedPage) return {failure:'ROSTER_BINDING',active_mismatch:true,evidence};
      const entry={declared:0,href:0,delegated:0,placeholder:0,library:0,other:0,answer:0,class:0,course:0,work:0,cpi:0};
      for (const a of controls) {
        entry.declared++;
        if (a.closest('[onclick]')) entry.delegated++;
        const raw=a.getAttribute('href')?.trim();
        if (!raw || /^(?:#|javascript:)/i.test(raw)) {entry.placeholder++;continue;}
        if (!URL.canParse(raw,expected)) continue;
        const dest=new URL(raw,expected),q=dest.searchParams;
        if (dest.origin!==url.origin || dest.username || dest.password || dest.hash) continue;
        entry.href++;
        if (dest.pathname==='/mooc2-ans/work/library/review-work') entry.library++;
        else entry.other++;
        for (const [field,keys,scope] of [['class',['clazzid','clazzId','classId'],group],['course',['courseid','courseId'],qs.get('courseid')],
            ['cpi',['cpi'],qs.get('cpi')],['work',['workId','workid'],rosterWork],['answer',['answerId','answerid','workAnswerId'],null]]) {
          const values=keys.flatMap(k=>q.getAll(k));
          if (values.length===1 && (scope===null?/^[1-9]\d{0,19}$/.test(values[0]):values[0]===scope)) entry[field]++;
        }
      }
      if (new Set(roster.map(row=>row.href)).size!==roster.length) return {failure:'ROSTER_DUPLICATE',evidence};
      return {roster,records,table_seen:Number(tables.length>0),structure,evidence,pagination,entry};
    })
  }).catch(error=>{
    const text=String(error?.message||'');
    if(/execution was terminated/i.test(text))throw evaluationFailure('CDP_TERMINATED');
    if(/timed out|timeout/i.test(text))throw evaluationFailure('CDP_TIMEOUT');
    throw evaluationFailure('CDP_REFUSED');
  });
  if (exceptionDetails) throw evaluationFailure('SCRIPT_EXCEPTION');
  if (!result?.value) throw evaluationFailure('EMPTY_RESULT');
  if (result.value.failure) return {failure:result.value.failure,evidence:result.value.evidence,active_mismatch:result.value.active_mismatch===true};
  const pageKey=requestedPage===1?sourceKey:hash([sourceKey,requestedPage]);
  const nativeRows=(result.value.records||[]).map((item,i)=>({position:i+1,display_name:item.name,
    status:item.status,entry_kind:item.answer_entry?'DECLARED_REVIEW':item.control?'NATIVE_MARK_CONTROL':'NATIVE_ROW',
    read_only_row:hash([pageKey,doc,args.assignment_id,args.class_name,item.binding,item.name,item.status,...(item.graded?[item.prior,item.rawTarget]:[])])}));
  const receipt={review_read_only:true,verified:false,session_confirmed:true,tab_closed:true,
    roster:{scope_confirmed:true,binding:result.value.evidence,native_rows:nativeRows,pagination:result.value.pagination,entry:result.value.entry,table_seen:result.value.table_seen,structure:result.value.structure,visible_pending:result.value.roster.length ? result.value.roster.map((row,index)=>({
      position:index+1,display_name:row.name,read_only_row:hash([pageKey,doc,row.href,row.name])})) : nativeRows.filter(item=>/^(?:待批|待批阅|待批改|未批阅|未批改|待评阅)$/.test(item.status||'')),limit:200}};
  // Only an explicit row in the verified teacher read-only view can
  // activate a completed answer. Never substitute a row by display name.
  receipt.roster.visible_graded=nativeRows.flatMap((item,i)=>{
    const row=result.value.records[i];
    return row.graded && row.mirror ? [{...item,roster_score:row.prior,graded_source:row.graded_source}]:[];
  });
  // A stale or completed row is never replaced by the first pending student.
  // A digest belongs to this account, native work, class and observed identity.
  const eligible=nativeRows.filter((item,i)=>result.value.records[i].mirror &&
    (!args.roster_filter || result.value.records[i].graded) &&
    (!result.value.records[i].graded || ((args.view==='review_roster_readonly' || args.correction_of) && args.read_only_row)) &&
    (!args.read_only_row || item.read_only_row===args.read_only_row));
  if (args.read_only_row && fragment && requestedPage===(args.roster_page||1) && eligible.length!==1) return {failure:'ROSTER_ROW_CHANGED',evidence:result.value.evidence};
  if(fragment) Object.defineProperty(receipt,'members',{value:new Set((result.value.records||[]).map(r=>r.identity||r.sourceId||r.checkbox).filter(Boolean))});
  // A list-only read still verifies every row and the native pager, but
  // never binds an answer control or creates the first student's preview.
  if (args.roster_only!==true && eligible.length && requestedPage===(args.roster_page||1)) {
    const item=eligible[0];
    receipt.roster.selected_row=item.read_only_row;
    Object.defineProperty(receipt,'boundControl',{value:result.value.records[item.position-1]});
  }
  return receipt;
}

// Invoke the declared provider control once against a detached structural
// copy. Only already-approved provider code can be called. The response
// fragment, its event strings and all student text remain inert.
async function observeNativeAnswer(cdp,tab,scope,receipt,assets,guard) {
  const row=receipt.boundControl;
  const check={stage:'NO_BOUND_CONTROL',activated:0,targets:0,origin:0,read_path:0,work:0,group:0,course:0,cpi:0,answer:0,person:0,
    method_get:0,unique:0,blocked:1,read_get:0};
  if (!row?.mirror || !assets.length) return {check};
  check.stage='SCRIPT';
  const records=[];
  const pending=event=>{
    if (event.type==='Document' && records.length<3) records.push({href:event.request.url,method:event.request.method});
  };
  cdp.on('Network.requestWillBeSent',pending);
  try {
    await guard();
    await cdp.send('Network.setBlockedURLs',{urls:['*']});
    const code=await cdp.send('Runtime.evaluate',{
      expression:"Object.getOwnPropertyDescriptor(window,'toMarkWork')?.value",returnByValue:false,timeout:700
    });
    if (code.exceptionDetails || code.result?.type!=='function' || !code.result.objectId) return {check};
    const native=await cdp.send('Runtime.callFunctionOn',{objectId:code.result.objectId,returnByValue:true,timeout:700,
      functionDeclaration:"function(){return Function.prototype.toString.call(this)}"});
    const source=native.result?.value;
    if (typeof source!=='string' || source.length>7500 || !assets.some(js=>js.includes(source)) ||
        !/^function\s*(?:toMarkWork)?\s*\(\s*[a-zA-Z_$][\w$]*\s*\)/.test(source)) return {check};
    if (/\bFunction\s*\(|\bconstructor\s*\(/.test(source) ||
        /(?:\b(?:fetch|XMLHttpRequest|eval|WebSocket|sendBeacon|postMessage|post|submit|save|upload|score|grade|delete|remove|saveGrade|publish|dispatch|edit|upload|write|update|modify|assign|confirm|prompt|alert|reset|logout|print)\s*[\s.(=]|\b(?:localStorage|sessionStorage|indexedDB|cookie|serviceWorker|document\.write)\b|\.ajax\s*\(|\.click\s*\(|\.trigger\s*\()/i.test(source)) {
      check.stage='NON_NAVIGATION';return {check};
    }
    if (!/\b(?:window\.)?open\s*\(|location(?:\.href)?\s*=|\.src\s*=/.test(source)) {
      check.stage='NO_DESTINATION';return {check};
    }
    check.stage='LOCK';
    const {result,exceptionDetails}=await cdp.send('Runtime.callFunctionOn',{
      objectId:code.result.objectId,returnByValue:true,timeout:1100,userGesture:false,arguments:[{value:row.mirror},{value:row.rawTarget||null}],
      functionDeclaration:String(function(tree,targetData) {
        if (window.origin!=='null' || window!==top || this!==window.toMarkWork) return {stage:'POLICY'};
        const nativeOpen=Object.getOwnPropertyDescriptor(window,'open');
        if (nativeOpen && !nativeOpen.configurable) return {stage:'POLICY'};
        let trigger=null,hit=0,total=0;
        const make=(spec,level)=>{
          if (!Array.isArray(spec) || level>12 || ++total>160 ||
              !['UL','LI','DIV','P','SPAN','A','EM','INPUT','I','LABEL','STRONG','SMALL','B','IMG','TIME','H3','H4'].includes(spec[0])) {
            throw new Error('Unsupported row');
          }
          const n=document.createElement(spec[0]);
          for (const [k,v] of spec[1]) {
            if (!k || /^(?:on|href|src|form|style|is$|nonce|download|action|target|name$|poster|ping|autofocus)/i.test(k) ||
                !/^[A-Za-z0-9_. -]{1,140}$/.test(v)) throw new Error('Inert attributes required');
            n.setAttribute(k,v);
          }
          if (spec[3]) {trigger=n;hit++;}
          for (const child of spec[2]) n.append(make(child,level+1));
          return n;
        };
        const root=make(tree,0);
        if (hit!==1 || root.tagName!=='UL' || root.querySelectorAll(':scope>li').length!==10 ||
            !trigger?.matches('ul>li:last-child>p>a') || root.querySelectorAll('input[type=checkbox]').length!==1 ||
            !root.firstElementChild.querySelector('input[type=checkbox]')) return {stage:'ROW'};
        if (targetData) trigger.setAttribute('data',targetData);
        const targets=[];
        const intercept=url=>{if (targets.length<3) targets.push(typeof url==='string' && url.length<3600?url:'');return null;};
        Object.defineProperty(window,'open',{configurable:true,writable:false,value:intercept});
        if (window.open!==intercept) return {stage:'LOCK'};
        let error=0;
        try {
          // No user script, HTML, action attribute, scoring input, or UI
          // click is interpreted. The frozen sandbox has no transport.
          Reflect.apply(this,trigger,[trigger]);
        } catch {error=1;}
        return {stage:'OBSERVED',targets,error};
      })
    });
    if (exceptionDetails || !result.value) {check.stage='CALL_REFUSED';return {check};}
    if (result.value.stage!=='OBSERVED') {check.stage='MIRROR';return {check};}
    check.activated=1;
    check.exception=result.value.error;
    await tab.waitForTimeout(110);
    const destinations=[...result.value.targets.map(href=>({href,method:'GET'})),...records];
    check.targets=destinations.length;
    check.stage='TARGET';
    if (destinations.length!==1) return {check};
    const {href,method}=destinations[0];
    check.method_get=Number(method==='GET');
    if (method!=='GET' || !href || !URL.canParse(href,scope) || /[#\\\s]/.test(href)) return {check};
    const target=new URL(href,scope),q=target.searchParams,doc=new URL(scope),p=doc.searchParams;
    check.origin=Number(target.origin===doc.origin && target.protocol==='https:' && !target.username && !target.password && !target.hash);
    check.read_path=Number(target.pathname==='/mooc2-ans/work/library/review-work');
    check.unique=Number(q.size===new Set([...q.keys()].map(k=>k.toLowerCase())).size);
    const same=(names,value)=>{const all=names.flatMap(k=>q.getAll(k));return Number(!!value && all.length===1 && all[0]===value);};
    check.row_data=Number(!!row.rawTarget && row.rawTarget===target.href);
    // The inert provider control can contribute one trailing presentation
    // flag. Never reconstruct a URL or move a field between two controls.
    const anchor=row.rawTarget && URL.canParse(row.rawTarget) ? new URL(row.rawTarget) : null;
    const src=anchor?[...anchor.searchParams]:[],sent=[...q];
    const delta=check.difference={origin:Number(anchor?.origin===target.origin),path:Number(anchor?.pathname===target.pathname),
      source_count:Math.min(32,src.length),target_count:Math.min(32,sent.length),equal:0,changed:0,renamed:0,
      removed:0,added:0,ordered:0,prefix:0,same_bytes:0,duplicates:0,positions:[],shape:'UNKNOWN',role:'OTHER',
      literal:0,form:0,hidden:0,selected:0,handler:0,argument:0,blank:0,forbidden:0};
    const rawKeys=src.map(([k])=>k.toLowerCase());
    delta.duplicates=Number(rawKeys.length!==new Set(rawKeys).size);
    delta.same_bytes=check.row_data;
    delta.prefix=Number(!!anchor && target.href.startsWith(anchor.href+'&'));
    delta.ordered=Number(src.length>0 && src.every(([k,v],i)=>sent[i]?.[0]===k && sent[i]?.[1]===v));
    for (const [i,[k,v]] of src.entries()) {
      if (!q.has(k)) delta.removed++;
      if (q.getAll(k).length===1 && q.get(k)===v) delta.equal++;
      else delta.changed++;
      if (sent[i]?.[0]!==k) delta.renamed++;
      if ((sent[i]?.[0]!==k || sent[i]?.[1]!==v) && delta.positions.length<16) delta.positions.push(i+1);
    }
    const added=sent.filter(([k])=>!anchor?.searchParams.has(k));
    delta.added=Math.min(20,added.length);
    const kind=v=>v===''?'EMPTY':/^[01]$/.test(v)?'BIT':/^-?\d{1,4}$/.test(v)?'SMALL':
      /^(?:true|false)$/i.test(v)?'BOOLEAN':/^\d{1,20}$/.test(v)?'NUMBER':/^[A-Fa-f0-9]{16,128}$/.test(v)?'DIGEST':
      /^[A-Za-z_-]{1,24}$/.test(v)?'WORD':'OTHER';
    const uiKeys=['perspectiveType','perspective','status','showType','markType','reviewType','reviewMode','viewType','displayType',
      'showName','isShowName','showScore','isShowScore','isPreview','isStudent','isMulti','isFirst','isMark','markMode','isNew',
      'isShow','isShowAnswer','onlyMine','filter','isSubmit','isOnline','isFromMooc','isFromPage','isFromWork','workType',
      'isWork','isBatch','isTeacher','showQuestion','showDetail','isShowQuestion','isRecheck','isShowDetail','isReview',
      'type','from','online','search','sort','order','status','pages','size','topicid','readonly','isReadOnly','isPopup'];
    const role=k=>uiKeys.find(n=>n.toLowerCase()===k.toLowerCase())||'OTHER';
    const reserved=/write|save|submit|send|dispatch|delete|logout|reset|modify|edit|change|update|create|publish|upload|action|score|grade|callback|post|return|redirect|method|url|href|login|password|credential|token|session|cookie|authorize|teacherid|operator|account|course|clazz|classid|workid|answerid|cpi|studentid|userid|target|insert|remove|destroy|grade|modify|upload|commit|returnwork|release/i;
    // Report fixed categories only. A blank display switch or return location
    // is inert only when the provider reads this exact, unique empty control.
    const emptyControl=/^(?:isScore|isGrade|showScore|showGrade|backUrl|returnUrl)$/i;
    const forms=async (key,value)=>{
      if (!/^[a-zA-Z_][a-zA-Z0-9_]{0,35}$/.test(key)) return;
      const literal=new RegExp('[?&]'+key+'=');
      delta.literal=Number(literal.test(source));
      delta.handler=Number(source.includes(key));
      delta.argument=Number(source.includes('&'+key+'='+value) && !!value);
      const selectors=[...new Set([...source.matchAll(/(?:\$|jQuery)\s*\(\s*['"]#([a-zA-Z_][a-zA-Z0-9_-]{0,55})['"]\s*\)\s*\.val\s*\(\s*\)/g)]
        .map(hit=>hit[1]))].slice(0,12);
      const {result}=await cdp.send('Runtime.callFunctionOn',{objectId:code.result.objectId,returnByValue:true,timeout:450,
        arguments:[{value:key},{value:value},{value:selectors}],
        functionDeclaration:String(function(key,expected,ids){
          const nodes=[...document.querySelectorAll('input[type=hidden],select, input[type=radio]:checked, input[type=checkbox]:checked')].slice(0,650)
            .filter(n=>!n.closest('ul,li,table,[role=row],textarea,form[method=post],[contenteditable]'));
          const equal=nodes.filter(n=>n.value===expected);
          const matching=[...document.querySelectorAll('input,select,textarea')].filter(n=>n.id===key || n.name===key);
          const field=matching[0];
          return {bound_empty:Number(!expected && matching.length===1 && ids.length===1 && field.id===ids[0] &&
              field.type==='hidden' && field.defaultValue==='' && equal.includes(field) &&
              (!field.form || field.form.method==='get') && document.querySelectorAll('#'+field.id).length===1),
            form:Number(equal.some(n=>n.id===key || n.name===key)),
            hidden:Number(equal.some(n=>n.type==='hidden' && ids.includes(n.id))),
            selected:Number(equal.some(n=>n.tagName==='SELECT' && ids.includes(n.id))),
            references:Math.min(10,ids.length)};
        })});
      for (const prop of ['form','hidden','selected','references','bound_empty']) delta[prop]=Number(result.value?.[prop]||0);
    };
    if (added.length===1) {
      const [key,value]=added[0];
      delta.role=role(key);
      delta.shape=kind(value);
      delta.length=Math.min(42,key.length);
      delta.identifier=Number(/^[A-Za-z_][A-Za-z0-9_]{0,28}$/.test(key));
      delta.blank=Number(!value);
      delta.forbidden=Number(reserved.test(key));
      delta.rule=reserved.exec(key)?.[0].toUpperCase()||'NONE';
      delta.empty_control=Number(emptyControl.test(key) && !value && target.href===anchor.href+'&'+key+'=');
      await forms(key,value);
    }
    check.group=same(['clazzid','clazzId','classId'],p.get('clazzid'));
    check.work=same(['workid','workId'],p.get('id'));
    check.course=same(['courseid','courseId'],p.get('courseid'));
    check.cpi=same(['cpi'],p.get('cpi'));
    check.answer=same(['workAnswerId','workAnswerid','workanswerid','answerId','answerid'],row.identity||row.sourceId||row.checkbox);
    check.person=same(['studentId','stuId','userId','uid','userid'],row.person);
    const aliases=['workanswerid','answerid','userid','uid','stuid','studentid','courseid','clazzid','classid','cpi','workid'];
    const keys=[...q.keys()].map(k=>k.toLowerCase());
    const nativeFields=['courseid','clazzid','workid','workanswerid',null,'from','sort','order','status','pages','size','topicid'];
    const sourceShape=src.length===nativeFields.length && nativeFields.every((k,i)=>k===null || rawKeys[i]===k);
    check.source_shape=Number(sourceShape);
    const providerExtra=Number(!!(delta.prefix && delta.ordered && delta.equal===12 && delta.added===1 &&
      delta.target_count===13 && delta.origin && delta.path && !delta.duplicates && check.unique &&
      delta.identifier && (!delta.forbidden || (delta.empty_control && delta.bound_empty)) && delta.literal && ['BIT','SMALL','BOOLEAN','EMPTY'].includes(delta.shape) &&
      (delta.hidden || delta.selected || delta.form || delta.argument)));
    check.provider_extension=providerExtra;
    const nativeShape=sourceShape && (check.row_data || providerExtra) && !q.has('cpi') && !keys.includes('cpi') && row.identity &&
      row.sourceId && check.answer && check.group && check.work && check.course;
    check.fields=keys.slice(0,22).map(k=>aliases.includes(k) || nativeFields.includes(k)?k:'other');
    check.cpi_omitted=Number(!keys.includes('cpi'));
    check.native_shape=Number(!!nativeShape);
    if (nativeShape) {
      // Filter fields originate in this exact row's provider control. A
      // blank or numeric extension is not an answer identity or authority.
      const [[extension,extra]]=[...q].slice(4,5);
      const protectedName=/write|action|save|reset|modify|update|delete|upload|submit|score|grade|callback|return|redirect|logout|publish|token|method|url|link|password|user|student|teacher|send|dispatch|post|login|change|remove|insert|session|create|export|download|account|course|clazz|classid|work|cpi|answer|target|share|auth|dispatch|page|size/i;
      check.source_extra={role:role(extension),length:Math.min(42,extension.length),shape:kind(extra),
        action:Number(protectedName.test(extension)),same:Number(anchor.searchParams.get(extension)===extra)};
      check.extension=Number(/^[A-Za-z_][A-Za-z0-9_]{0,28}$/.test(extension) && !protectedName.test(extension) &&
        !aliases.includes(extension.toLowerCase()) && /^(?:-?\d{1,20}|true|false)?$/i.test(extra));
      check.filter_match={topic:Number(q.get('topicid')===p.get('topicid')),first:Number(/^[1-9]\d{0,3}$/.test(q.get('pages')||'')),
        size:Number(/^[1-9]\d{0,2}$/.test(q.get('size')||'') && Number(q.get('size'))<=200),
        filters:['from','sort','order','status'].map(k=>Number(/^[A-Za-z0-9_.-]{0,36}$/.test(q.get(k)) && !protectedName.test(q.get(k))))};
      check.parameters=Number(q.get('topicid')===p.get('topicid') && /^[1-9]\d{0,3}$/.test(q.get('pages')||'') &&
        /^[1-9]\d{0,2}$/.test(q.get('size')||'') && Number(q.get('size'))<=200 &&
        ['from','sort','order','status'].every(k=>/^[A-Za-z0-9_.-]{0,36}$/.test(q.get(k)) && !protectedName.test(q.get(k))));
      if (!check.extension || !check.parameters || !check.origin || !check.read_path || !check.unique ||
          (row.person && !check.person)) return {check};
    } else if (![check.origin,check.read_path,check.unique,check.group,check.work,check.course,check.cpi,check.answer].every(Boolean) ||
        (row.rawTarget && !check.row_data) || keys.some(k=>!aliases.includes(k)) || (row.person && !check.person) ||
        ![...q.values()].every(value=>/^[1-9]\d{0,19}$/.test(value))) return {check};
    check.stage='BOUND';
    return {check,target:target.href,identity:row.identity||row.sourceId||row.checkbox,person:row.person,name:row.name,
      graded:row.graded,prior:row.prior};
  } catch {
    check.stage='ISOLATION';return {check};
  } finally {
    cdp.off('Network.requestWillBeSent',pending);
  }
}
// Return plain question and response text only after both the native
// request and response agree with this unique pending teacher control.
async function boundAnswerPreview(cdp,world,context,scope,identity,args,captured,guard,verifiedDocument=null) {
  const {check,target,name,identity:answer,person}=captured;
  if (!target || check.stage!=='BOUND') return {check};
  const receipt={read_get:0,closed:0};
  const markup=verifiedDocument || await receiveRoster(context,target,scope,identity,guard,receipt);
  check.read_get=receipt.read_get;
  check.closed=receipt.closed;
  check.result=receipt.gate;
  if (!markup) return {check};
  const {result,exceptionDetails}=await cdp.send('Runtime.callFunctionOn',{
    executionContextId:world,returnByValue:true,timeout:3000,
    arguments:[{value:markup},{value:scope},{value:args.assignment_title},{value:args.class_name},
      {value:name},{value:answer},{value:person},{value:target},{value:!!check.native_shape},{value:captured.graded===true},{value:args.view==='review_roster_readonly' && !captured.graded}],
    functionDeclaration:String(function(body,expected,title,group,name,answer,user,target,native,graded,rosterOnlyRead) {
      if (window.origin!=='null' || location.href!==expected) return {reason:'WORLD'};
      const tpl=document.createElement('template');
      tpl.innerHTML=body;
      const root=tpl.content,params=new URL(expected).searchParams;
      const official=[];
      // Only explicit platform control attributes and a single provider
      // declaration outside question or student content may receive a hash.
      const unsafeArea='.mark_answer,.mark_item,.mark_item1,.questionLi,.TiMu,.singleQuesId,.question-item,.mark_name,.stu_Answer,pre,code,dd,[contenteditable]';
      const authority=[...root.querySelectorAll('script:not([src])')].filter(node=>
        !node.closest(unsafeArea) && /^\s*(?:(?:\/\*[^*]{0,128}\*\/|\/\/[^\r\n]{0,120})\s*)*function\s+markAction\s*\(\s*[A-Za-z_$][\w$]*\s*\)\s*\{/.test(node.textContent));
      const declaration=authority.length===1 && authority[0].textContent.length<=35000 ? authority[0].textContent : null;
      const permittedHandlers=[];
      const providerEssay=el=>{
        if(!graded || !el.matches('.mark_answer_score > .totalScore > input.questionScore[type=text]') ||
           el.closest('.mark_name,dd,pre,code,[contenteditable],.student-answer,.studentAnswer,.stuAnswer,.stu_Answer'))return false;
        const panel=el.closest('.mark_answer_score'),item=el.closest('.mark_item,.mark_item1');
        return !!item && panel.parentElement===item.querySelector('.mark_answer') &&
          item.querySelectorAll('.totalScore input[type=text]').length===1 &&
          item.querySelectorAll('.mark_answer_score .questionScore').length===1;
      };
      for(const el of root.querySelectorAll('[onclick],.mark_answer_score .questionScore[onblur]')){
        if(el.closest('.mark_answer,.mark_name,dd,pre,code,[contenteditable]') && !providerEssay(el))continue;
        const click=el.getAttribute('onclick'),blur=el.getAttribute('onblur');
        if(el.matches('a,button,input[type=button]') && !el.closest(unsafeArea) && /^\s*(?:return\s+)?markAction\s*\(\s*1\s*\)\s*;?\s*$/.test(click||''))permittedHandlers.push(click);
        if(el.matches('.mark_answer_score input.questionScore') && /^\s*markScoreItem\s*\(\s*this\s*,\s*\d+(?:\.\d+)?\s*\)\s*;?\s*$/.test(blur||''))permittedHandlers.push(blur);
      }
      const exactObjective=/^\s*(?:return\s+)?(?:updateObjectiveScore|update_objective_score)\s*\(\s*(['"]?)([1-9]\d{0,19})\1\s*,\s*(['"]?)(\d{1,3}(?:\.\d{1,3})?)\3\s*,\s*(['"])(right|wrong|correct|error|incorrect|full|zero|allright|allwrong|dui|cuo)\5\s*,\s*(['"]?)0\7\s*,\s*(['"]?)0\8\s*\)\s*;?\s*$/;
      const objectiveControl=el=>{
        if(!el.matches('li[onclick]') || el.closest('dd,.mark_name,code,pre,[contenteditable]'))return false;
        const item=el.closest('.mark_item,.mark_item1');
        const group=el.closest('.mark_answer_score');
        const score=group?.querySelector('.totalScore input[readonly][type=text]');
        const args=exactObjective.exec(el.getAttribute('onclick'));
        return !!(args && group && item && group.closest('.mark_answer')===item.querySelector('.mark_answer') &&
          group.querySelectorAll('.totalScore input[type=text]').length===1 && score?.id?.match(/\d+$/)?.[0]===args[2]);
      };
      const blankControl=li=>{
        if(!li.matches('li[onclick]') || li.closest('pre,code,[contenteditable],.mark_name,.analysis,.teacher-comment') ||
           !/^\s*(?:return\s+)?(?:modifyBlank|modify_blank)\s*\(\s*this\s*\)\s*;?\s*$/.test(li.getAttribute('onclick')||''))return false;
        const row=li.closest('dd'),scope=row?.parentElement,widget=li.parentElement?.parentElement?.parentElement;
        const official=scope?.parentElement?.closest('.mark_answer');
        if(!row || !widget || widget.parentElement!==row || scope?.tagName!=='DL' || !official ||
           !/(?:学生答案|学生作答|我的答案|我的作答|考生答案|考生作答)\s*[:：]/.test(scope.querySelector(':scope > dt')?.textContent||'') ||
           !official.closest('.mark_item,.mark_item1') || row.querySelector('dl,dt,dd') ||
           widget.querySelectorAll(':scope > input[type=hidden]').length!==2 ||
           widget.querySelectorAll(':scope > div > ul > li[onclick]').length!==2)return false;
        const modes=[...li.attributes].filter(a=>a.name==='data'||a.name.startsWith('data-')).map(a=>a.value);
        return modes.filter(v=>/^(?:right|wrong)$/i.test(v)).length===1;
      };
      for(const el of root.querySelectorAll('dd > div > div > ul > li[onclick]'))
        if(blankControl(el))permittedHandlers.push(el.getAttribute('onclick'));
      for(const el of root.querySelectorAll('.mark_answer_score li[onclick]'))if(objectiveControl(el))permittedHandlers.push(el.getAttribute('onclick'));
      // CSP event hashes are reusable across attributes. Refuse a copied
      // grading callback even on an otherwise ignored image or student node.
      const uniqueCallbacks=[...new Set(permittedHandlers)];
      const gradeCallbacks=uniqueCallbacks.length<=240 && ![...root.querySelectorAll('*')].some(n=>
        [...n.attributes].some(a=>/^on/i.test(a.name) && uniqueCallbacks.includes(a.value) &&
          !(a.name==='onclick' && (objectiveControl(n) || blankControl(n)) || a.name==='onclick' && n.matches('button,a,input[type=button]') && !n.closest(unsafeArea) ||
            a.name==='onblur' && n.matches('.mark_answer_score input.questionScore') && (!n.closest('.mark_answer,.mark_name,dd,pre,code,[contenteditable]') || providerEssay(n))))) ? uniqueCallbacks : null;
      if(!root.querySelector('base,meta[http-equiv=refresh i],input[type=password]')){
        for(const el of root.querySelectorAll('script[src],link[rel=stylesheet][href]')){
          if(el.closest('.mark_item,.mark_item1,.stu_Answer,.student-answer,.mark_answer,dd,[contenteditable],.edui-editor,.mark_name'))continue;
          const raw=el.getAttribute(el.tagName==='SCRIPT'?'src':'href');
          if(URL.canParse(raw,target))official.push([new URL(raw,target).href,el.tagName==='SCRIPT'?'script':'stylesheet']);
        }
      }
      const count=selector=>Math.min(500,root.querySelectorAll(selector).length);
      const sections='.questionLi,.TiMu,.singleQuesId,.question-item,.mark_item,.mark_item1,[role=article]';
      const stem='.mark_name,.question-title,.questionTitle,.Zy_TItle,.Cy_TItle,.qtContent,.stem,[role=heading]';
      const student='.stu_Answer,.studentAnswer,.student-answer,.stuAnswer,.myAnswer,.answerCon,.answer-content,.mark_answer_infor,.mark_answer_content,.mark_answerCon';
      const files='.Attach[data],.attach[data],.attachNew span[data],.attachment-generate-div .attach-item[data],a[download],a.attachment,a.download';
      const exam={frames:count('iframe,frame'),embedded:count('object,embed'),scripts:count('script'),forms:count('form'),
        hidden:count('input[type=hidden]'),textareas:count('textarea'),pre:count('pre,code'),images:count('img'),files:count(files),
        items:count(sections),headers:count(stem),replies:count(student),score_slots:count('.mark_answer_score,.questionScore'),
        mark_item:count('.mark_item,.mark_item1'),mark_answer:count('.mark_answer'),question_li:count('.questionLi'),
        answer_labels:0,blocked:0,states:{}};
      if (root.querySelector('base,input[type=password]')) return {reason:'AUTH_OR_BASE',exam};
      // Keep bounded evidence of declarations before sanitizing. A client
      // renderer can leave an apparently empty DD after its template, iframe
      // or data block is stripped. These nodes never become resource handles.
      const removed='script,style,template,object,iframe,frame,embed,noscript,link,meta,svg,math';
      const erased=[...root.querySelectorAll(removed)],hadPayload=new WeakSet();
      // Compare inert editor scaffolding with populated replies before
      // sanitization. Do not preserve payloads, identifiers or destinations.
      const embeddedCells=new WeakMap();
      // Keep the original, inert owner until native DT/DD validation. Never
      // visit a frame URL or derive an attachment from a sibling data value.
      const frameCells=new WeakMap();
      let hasCandidate=false;
      const frameNode=el=>{
        const raw=el.getAttribute('src')?.trim()||'';
        const url=raw.length<=2048 && URL.canParse(raw,target)?new URL(raw,target):null;
        const same=!!url && url.protocol==='https:' && url.origin===new URL(target).origin &&
          !url.username && !url.password && !url.hash;
        const attrs=['data','data-objectid','objectid','data-object-id'].filter(k=>el.hasAttribute(k));
        const token=attrs.length===1?el.getAttribute(attrs[0]):'';
        const id=/^[a-f0-9]{32}$/.test(token)?token:null;
        const direct=same && !url.search && !/[?#\s]/.test(raw) && !/[\%\\]|(?:^|\/)\.\.?(?:\/|$)/.test(raw) &&
          /^\/(?:files?|downloads?|images?)\/([a-f0-9]{32})\.(py|txt|png|jpe?g|gif|webp)$/i.exec(url.pathname);
        const matched=!!id && !!direct && direct[1]===id;
        const parent=el.parentElement;
        const clean=el.tagName==='IFRAME' && !el.hasAttribute('srcdoc') && !el.hasAttribute('data-src') &&
          !el.hasAttribute('data-original') && !el.hasAttribute('data-url') && !el.hasAttribute('data-attachment') &&
          !el.closest('.editor,.edui-editor,.eduiEditor,button,a,[contenteditable],[hidden],[aria-hidden=true],.mark_answer_score,.teacher-comment,.analysis,.standardAnswer,.referenceAnswer') &&
          (parent?.tagName==='DD' || parent?.parentElement?.tagName==='DD' && parent.matches('div,p') && parent.childElementCount===1);
        const origin=same?'SAME':url?.protocol!=='https:'?'NON_TLS':
          /(?:^|\.)(?:chaoxing\.com|xuexitong\.com)$/i.test(url.hostname)?'PLATFORM':
          /(?:^|\.)cldisk\.com$/i.test(url.hostname)?'DISK':'OTHER';
        const path=(url?.pathname||'').toLowerCase().split('/').filter(Boolean).slice(0,6);
        const family=direct?'DIRECT':path.some(t=>/^(?:editor|ueditor|edui|editor\.html)$/.test(t))?'EDITOR':
          path.some(t=>/^(?:preview|view|viewer|filepreview|fileviewer|show|preview\.html)$/.test(t))?'PREVIEW':
          path.some(t=>/^(?:attach|attachment|download|file|files|upload|resource|object|origin)$/.test(t))?'FILE':
          path.some(t=>/^(?:modules|module|ananas|ananas\.html)$/.test(t))?'MODULE':'OTHER';
        const shape={origin,family,object_attribute:Number(!!id),direct_media:Number(!!direct),id_matches:Number(matched),
          id_query:Number(!!url && [...url.searchParams.keys()].some(k=>/^(?:object_?id|file_?id|attach_?id)$/i.test(k))),
          declared_data:Number(el.hasAttribute('data')),json_data:Number(/^\s*[{[]/.test(token))};
        // Fixed comparisons only. These diagnostics cannot supply an ID,
        // construct a URL, relax the direct-media gate or authorize a read.
        if(rosterOnlyRead){
          const parts=(url?.pathname||'').split('/').filter(Boolean);
          const leaf=parts.at(-1)||'';
          const ext=/[.]([a-z0-9]{1,12})$/i.exec(leaf)?.[1].toLowerCase();
          const suffix=!ext?'NONE':ext==='py'?'PYTHON':ext==='ipynb'?'NOTEBOOK':
            /^(?:png|jpe?g|gif|webp)$/.test(ext)?'IMAGE':/^(?:txt|md|csv)$/.test(ext)?'TEXT':
            /^(?:zip|7z|tar|gz|rar)$/.test(ext)?'ARCHIVE':/^(?:html?|jsp|aspx?|do)$/.test(ext)?'PAGE':
            /^(?:pdf|docx?|pptx?|xlsx?)$/.test(ext)?'DOCUMENT':'OTHER';
          const object_field=!attrs.length?'NONE':attrs.length!==1?'AMBIGUOUS':
            attrs[0]==='data'?'DATA':attrs[0]==='objectid'?'OBJECTID':attrs[0]==='data-objectid'?'DATA_OBJECTID':'DATA_OBJECT_ID';
          const ids=parts.flatMap(p=>p.match(/[0-9a-f]{32}/ig)||[]);
          const path_object=!id?'UNBOUND':!ids.length?'NONE':ids.length!==1?'MULTIPLE':
            ids[0]!==id?'DIFFERENT':leaf===id?'LEAF':leaf.startsWith(id+'.')?'STEM':parts.includes(id)?'SEGMENT':'EMBEDDED';
          const query=new Set(),declared=[];
          for(const [key,value] of url?.searchParams||[]){
            const category=/^object[-_]?id$/i.test(key)?'OBJECT':
              /^(?:file|attach|resource|attachment)[-_]?id$/i.test(key)?'FILE':
              /^(?:id|oid|fid|object)$/i.test(key)?'GENERIC':
              /^(?:name|file_?name|title|type|file_?type|ext|suffix|mime|size)$/i.test(key)?'METADATA':
              /^(?:preview|view|mode|width|height|page|download|zoom)$/i.test(key)?'DISPLAY':
              /^(?:sig|sign|signature|token|expires?|expiretime|auth|key|timestamp)$/i.test(key)?'ACCESS':'OTHER';
            query.add(category);
            if(['OBJECT','FILE','GENERIC'].includes(category))declared.push(value);
          }
          Object.assign(shape,{object_field,path_object,suffix,
            path_layout:!parts.length?'ROOT':parts.length===1?'LEAF':parts.length===2?'PAIR':parts.length===3?'TRIPLE':'DEEP',
            query_types:[...query].sort(),query_object:!declared.length?'ABSENT':!id?'UNBOUND':
              declared.length!==1?'MULTIPLE':declared[0]===id?'MATCH':'DIFFERENT'});
        }
        // The native file viewer declares its attachment as objectid.
        // Its static module page is not a download. Do not follow the frame
        // or copy any URL from it into the resource list.
        const fileModule=rosterOnlyRead && clean && id && attrs[0]==='objectid' && same &&
          !/[?#\s%\\]|(?:^|\/)\.\.?(?:\/|$)/.test(raw) && !el.hasAttribute('data-fileid') &&
          !el.hasAttribute('data-download') && !el.hasAttribute('data-file-id') && !el.hasAttribute('data-object') &&
          !el.closest('.mark_answer_comment,.answer-analysis,.rightAnswer,.correctAnswer,.mark_answer_correct,.mark_answer_right,.standard-answer') &&
          /^\/ananas\/(?:common-)?modules\/file\/[a-z0-9_-]{1,64}\.html?$/i.test(url.pathname);
        return {shape,fileModule,
          asset:matched && clean && !/^(?:\/images?\/.*\.(?:py|txt))$/i.test(url.pathname)?
            {kind:/^(?:py|txt)$/i.test(direct[2])?'file':'image',source:url.href}:null,id};
      };
      for(const node of erased){
        const cell=node.closest('dd');
        if(cell){
          let facts=embeddedCells.get(cell);
          if(!facts){
            facts={editor:0,frame:0,inline:0,remote:0,script:0,plain:0,template:0,other:0};
            embeddedCells.set(cell,facts);
          }
          const add=k=>facts[k]=Math.min(99,facts[k]+1);
          if(node.closest('.editor,.edui-editor,.eduiEditor'))add('editor');
          if(node.matches('iframe,frame')){
            add('frame');
            if(node.hasAttribute('srcdoc'))add('inline');
            const src=node.getAttribute('src')?.trim();
            if(src && src!=='about:blank'){
              add('remote');
              const frame=frameNode(node);
              frameCells.set(cell,frame);
              if(frame.asset || frame.fileModule)hasCandidate=true;
              facts.source_shape=frame.shape;
            }
          }else if(node.matches('script')){
            add('script');
            if(node.matches('script[type="text/plain"]:not([src])'))add('plain');
          }else if(node.matches('template'))add('template');
          else add('other');
        }
        const group=node.closest('dl');
        if(group)hadPayload.add(group);
      }
      const linkedSlots=[];
      const compactKey=k=>k.replace(/^data-/i,'').replace(/[-_]/g,'').toLowerCase();
      const denotesFile=k=>/^(?:(?:student|stu|submit|submission|answer|workanswer|work|paper|reply|response|upload|source)?(?:attachment|attach|file|upload|image|picture|photo|screenshot|object)(?:s|list|ids?|count|url|path|names?|data|info|array)?|studentcode|answercode|submitcode|sourcecode|ansimg|enclosure|fujian|download|richtext|editor)$/.test(k);
      const slotType=v=>/^(?:0|\[\s*\]|\{\s*\})$/.test(v)?'empty':!v?'blank':'set';
      const nodes=root.querySelectorAll('*');
      let capped=nodes.length>30000;
      const teacherArea='.mark_answer_score,.teacher-comment,.mark_answer_comment,.answer-analysis,.analysis,.edui-editor,.kark_comment_box';
      const staticSlots={scripts:0,form_terms:0,whole_media:0,whole_files:0};
      const inc=(bucket,k)=>bucket[k]=Math.min(99,bucket[k]+1);
      for(let i=0;i<Math.min(30000,nodes.length);i++){
        const el=nodes[i],owner=el.closest(sections);
        if(el.closest(stem+',pre,code,'+teacherArea))continue;
        const tokens=[el.getAttribute('id')||'',el.getAttribute('name')||'',...el.classList].filter(Boolean).map(compactKey);
        const keys=[...el.attributes].filter(a=>a.name.startsWith('data-') || /^(?:objectid|fileid)$/i.test(a.name));
        const filesNamed=keys.filter(a=>denotesFile(compactKey(a.name)));
        const family=tokens.some(k=>denotesFile(k)||/(?:attach(?:ment)?|file)(?:list|wrap|panel|block|icon|div|item|btn)?$/.test(k));
        const globalLink=el.matches('a[href],a[onclick]') && /下载附件|提交附件|作答附件|学生附件|附件下载|查看源码|查看图片|下载源码|下载作答|\.(?:py|ipynb|cpp|zip|pdf|rar|java|c|txt)\s*$/i.test(el.textContent.trim().slice(0,90));
        const medium=el.matches('iframe,frame,object,embed,video,audio,canvas,source,picture,input[type=file],template,svg') ||
          !!el.closest('dd') && (el.matches('img,script,style,link,noscript') || !!keys.length);
        const material=el.matches(files+',img.ans_img,[data-objectid],[objectid],[data-fileid],a[download]') || family || filesNamed.length || globalLink;
        const marker=el.matches('input[type=hidden],textarea') && tokens.some(t=>/^(?:studentanswer|stuanswer|answertext|submission|answercontent|workanswercontent|answerhtml|answerbody|answerdata|answerstatus|studentresponse|studentcontent|answerattachments|hasanswer|isanswered)$/.test(t));
        const hydration=el.tagName==='SCRIPT' && !el.hasAttribute('src') && /(?:load|render|get|init|show|query)(?:Student|Stu|Work|Answer|Paper|Submission)?(?:Files?|Attachments?|Answer(?:Text|Content)|StuAnswer|Submissions?|SourceCode|Screenshots?)\b|\b(?:stuAnswer|studentAnswer|workAnswerFiles?|answerFiles?|answerAttachments?|studentAttachments?|submitFiles?|studentFiles?)\s*[:=]/i.test(el.textContent);
        if(!material && !medium && !marker && !hydration)continue;
        if(!owner){
          if(hydration)inc(staticSlots,'scripts');
          if(marker)inc(staticSlots,'form_terms');
          if(medium)inc(staticSlots,'whole_media');
          if(material)inc(staticSlots,'whole_files');
        }
        if(linkedSlots.length>=500){capped=true;break;}
        const raw=el.matches('input,textarea')?el.value:filesNamed[0]?.value??el.getAttribute('data')??'';
        linkedSlots.push({el,owner,media:Number(medium),file:Number(!!material),loaded:Number(!!hydration),field:Number(!!marker),
          shape:slotType((raw||'').trim()),native:Number(tokens.some(k=>/^(?:student|stu|submit|submission|answer|workanswer|response)(?:attachment|attach|file|image|picture|photo|code|object|screenshot)/.test(k)))});
      }
      // An object reused by a key, rubric or another question cannot
      // establish exclusive ownership. Check before any iframe is removed.
      const conflicts=new Set(),seenIds=new Set();
      if(hasCandidate && !capped)for(const item of root.querySelectorAll('[src],[href],[data],[objectid],[data-objectid],[data-object-id],[data-src],[data-original],[data-url]')){
        const ids=new Set();
        for(const attr of item.attributes){
          if(!/^(?:src|href|data|objectid|data-objectid|data-object-id|data-src|data-original|data-url)$/.test(attr.name))continue;
          if(attr.value.length>4096){capped=true;break;}
          for(const val of attr.value.match(/[a-f0-9]{32}/ig)||[])ids.add(val.toLowerCase());
        }
        for(const id of ids){
          if(seenIds.has(id))conflicts.add(id);
          seenIds.add(id);
        }
        if(capped)break;
      }
      // Hidden teacher fields and duplicate declarations can survive
      // outside a labelled DD. They may veto a viewer but never grant one.
      const outsideIds=new Set(),declarations=[];
      const scopedField=el=>{
        const n=el.getAttribute('name')||'';
        if(n==='studentFileIds')return 'STUDENT_FILES';
        if(n==='studentAttachmentIds')return 'STUDENT_ATTACHMENTS';
        if(n==='questionId'||n==='questionid')return 'QUESTION';
        if(n==='workAnswerId'||n==='workanswerid')return 'ANSWER';
        if(n==='studentId'||n==='stuId')return 'STUDENT';
        return 'OTHER';
      };
      const submissionFields='input[type=hidden][name]';
      if(rosterOnlyRead && hasCandidate && !capped)for(const el of root.querySelectorAll('input[type=hidden][value],input[type=hidden][name],[data-fileid],[data-file-id],[data-attachment],[data-original],a[download]')){
        // Only a separate, server-rendered submission field can attest
        // to ownership. Never accept a field in editable rich text or a DD.
        if(el.matches(submissionFields) && ['STUDENT_FILES','STUDENT_ATTACHMENTS'].includes(scopedField(el))){
          if(declarations.length>=100){outsideIds.add(null);break;}
          declarations.push({el,owner:el.closest(sections)});
        }
        const siblingField=declarations.at(-1)?.el===el;
        for(const attr of el.attributes){
          if(siblingField && attr.name==='value' && /^[a-f0-9]{32}$/.test(attr.value))continue;
          if(!/^(?:value|data-fileid|data-file-id|data-attachment|data-original|download)$/.test(attr.name))continue;
          if(attr.value.length>4096){outsideIds.clear();outsideIds.add(null);break;}
          for(const token of attr.value.match(/[a-f0-9]{32}/ig)||[])outsideIds.add(token.toLowerCase());
        }
        if(outsideIds.has(null))break;
      }
      for (const node of erased) node.remove();
      const fields=[...root.querySelectorAll('input[type=hidden]')].filter(el=>!el.closest(sections+',textarea,pre,code,[contenteditable],.mark_answer'));
      const markers=new Set([...root.querySelectorAll('h1,h2,h3,h4,[role=heading],a,span,em,p,strong,div,li,b,dt,dd,label')].filter(el=>
          !el.closest(sections+',table,.subject,[role=row],textarea,pre,code,[contenteditable],.mark_answer,[hidden]') &&
          !el.children.length).map(el=>el.textContent.trim()));
      const seen=v=>Number(!!v && markers.has(v));
      const match=(key,keys,id)=>{
        const all=fields.filter(el=>[el.name,el.id].some(n=>keys.includes(n)));
        exam.states[key]=!all.length?'ABSENT':!id?'UNBOUND':all.every(el=>el.value===id)?'MATCH':'CONFLICT';
        return Number(exam.states[key]==='MATCH');
      };
      Object.assign(exam,{assignment:seen(title),label:seen(group),name:seen(name),
        clazz:match('clazz',['clazzid','classId','clazzId','selectClassid'],params.get('clazzid')),
        work:match('work',['workid','workId'],params.get('id')),course:match('course',['courseid','courseId'],params.get('courseid')),
        cpi:match('cpi',['cpi'],params.get('cpi')),answer:match('answer',['answerId','answerid','workAnswerId','workanswerid','workAnswerid'],answer),
        user:user?match('user',['uid','userId','studentId','stuId'],user):1});
      const questions=[...root.querySelectorAll(sections)].filter(q=>q.querySelector(stem) &&
        ![...q.querySelectorAll(sections)].some(inner=>inner.querySelector(stem)));
      const nativeItems=questions.filter(q=>q.matches('.mark_item,.mark_item1') &&
        q.querySelectorAll('.mark_name').length===1 && q.querySelectorAll('.mark_answer').length===1);
      // Recheck the original destination, including case variants, without
      // normalizing the identity itself or choosing between duplicate keys.
      const answerFields=[...new URL(target).searchParams].filter(([key])=>/^(?:workanswerid|answerid)$/i.test(key));
      exam.paired=nativeItems.length;
      exam.candidates=questions.length;
      exam.native_shape=Number(native);
      const nativeForm=root.getElementById('form1');
      const actionName=nativeForm?.getAttribute('action');
      const submitAddress=actionName && URL.canParse(actionName,target) ? new URL(actionName,target) : null;
      const submissionPath=submitAddress && submitAddress.origin===new URL(target).origin && !submitAddress.username &&
        !submitAddress.password && !submitAddress.hash && /^\/[a-zA-Z0-9_.\/-]{2,160}$/.test(submitAddress.pathname) ?
        submitAddress.origin+submitAddress.pathname : null;
      exam.teacher_layout={forms:count('form'),exact_form:count('form#form1'),inline_submit:count('[onclick*="markAction"]'),
        submit_stay:[...root.querySelectorAll('[onclick]')].filter(e=>/^\s*(?:return\s+)?markAction\s*\(\s*1\s*\)\s*;?\s*$/.test(e.getAttribute('onclick'))).length,
        native_scores:count('.mark_answer_score .questionScore'),native_total:count('#tmpscore'),native_submit_status:count('#status'),
        score_readonly:count('.questionScore[readonly]'),score_disabled:count('.questionScore[disabled]'),
        full:count('#fullScore'),passing:count('#passingStandard'),objective:count('.totalScore input[type=text]'),
        form_action:Number(!!nativeForm?.getAttribute('action')),comments:count('textarea'),
        inline_handler:Number(!!declaration),handler_declared:Number(/function\s+markAction\s*\(/.test(body))};
      if(graded){
        const values=[...root.querySelectorAll('input#tmpscore')].filter(el=>!el.closest(unsafeArea));
        const raw=values.length===1?values[0].value.trim():'';
        const possible=[...root.querySelectorAll('a,button,input[type=button]')].filter(el=>
          !el.closest(unsafeArea) && !el.closest('[hidden],[disabled]') &&
          /^(?:修改成绩|修改分数|修改评分|重新批阅|重新批改|更改成绩|修改分值)$/.test((el.value||el.textContent).trim()));
        const handlers=possible.map(el=>el.getAttribute('onclick')?.trim()||'');
        const callbacks=handlers.map(h=>/^(?:return\s+)?markAction\(\s*1\s*\)\s*;?$/.test(h)?'MARK_STAY':
          /^(?:return\s+)?[a-zA-Z_$][\w$]{0,50}\s*\((?:this|[0-9]*)\)\s*;?$/.test(h)?'OTHER_CALL':h?'OTHER':'NONE');
        const stamp=root.querySelectorAll('#status');
        exam.graded_controls={total_fields:values.length,score:/^(?:0|[1-9]\d{0,3})(?:\.\d{1,3})?$/.test(raw)?raw:null,
          status_slots:stamp.length,links:possible.length,callbacks:callbacks.slice(0,4),declared:Number(!!declaration),
          form:count('form#form1'),stay:exam.teacher_layout.submit_stay,score_fields:exam.teacher_layout.native_scores};
      }
      // Original scores come only from the inert provider response.
      // Never use a model answer, a student's text, the callback maximum,
      // a placeholder or the difference from the total as a grade.
      const gradeField=(item,cap)=>{
        const excluded='.mark_name,.stu_Answer,.stuAnswer,.stuAnswerArea,.student-answer,.studentAnswer,.student-answer-text,.teacher-comment,dd,textarea,pre,code,[contenteditable],.answer-analysis';
        const full=[...item.querySelectorAll('.totalScore input[type=text]')];
        const response=item.querySelector('.mark_answer');
        // The native essay score panel lives inside mark_answer on reviewed
        // work. Only its own direct score slot can carry an original grade.
        const owned=full.filter(x=>!x.closest(excluded) && x.closest(sections)===item &&
          x.parentElement.matches('.totalScore') && x.parentElement.querySelectorAll('input[type=text]').length===1 &&
          x.parentElement.parentElement?.matches('.mark_answer_score,.mark_score'));
        const subjective=owned.filter(x=>x.matches('.questionScore') && x.parentElement.parentElement.matches('.mark_answer_score') &&
          (!x.closest('.mark_answer') || x.parentElement.parentElement.parentElement===response));
        const objective=owned.filter(x=>!x.matches('.questionScore') && x.readOnly && x.closest('.mark_answer')===response);
        const fields=subjective.length?subjective:objective;
        const candidates=[...item.querySelectorAll('.mark_answer_score input.questionScore')].filter(x=>
          !x.closest(excluded) && x.closest(sections)===item &&
          (!x.closest('.mark_answer') || x.closest('.mark_answer_score').parentElement===response));
        const legacy=!full.length && candidates.length===1 && candidates[0].type==='text' && !candidates[0].closest('.mark_answer');
        const field=legacy?candidates[0]:full.length===1 && owned.length===1 && fields.length===1 &&
          candidates.length===subjective.length?fields[0]:null;
        const role=legacy?'SINGLE_REVIEW':!field?'UNBOUND':subjective.length?'SUBJECTIVE':'OBJECTIVE';
        const observed=field || (full.length===1?full[0]:null);
        const raw=observed?.getAttribute('value')?.trim()??'',live=observed?.value.trim()||'';
        const kind=v=>!v?'EMPTY':/^(?:0|[1-9]\d{0,3})(?:\.\d{1,3}0*)?$/.test(v)?'DECIMAL':
          /^(?:0|[1-9]\d{0,3})\.\d{4,18}$/.test(v)?'EXCESS_PRECISION':'OTHER';
        const digits=raw.replace(/(\.\d{3})0+$/,'$1');
        const format=kind(raw),max=observed?.getAttribute('onblur')?.match(/^\s*markScoreItem\s*\(\s*this\s*,\s*([0-9]+(?:\.\d+)?)\s*\)\s*;?\s*$/)?.[1];
        const validCap=kind(raw)==='DECIMAL' && cap!=null && Number.isFinite(cap) && Number(digits)<=cap &&
          (!max||Number(max)===cap);
        const valid=field && raw===live && format==='DECIMAL' && validCap;
        return {value:valid?digits:null,evidence:{role,terms:Math.min(3,full.length),owned:Math.min(3,owned.length),
          subjective:Math.min(3,subjective.length),objective:Math.min(3,objective.length),subject_slots:Math.min(3,candidates.length),
          raw:format,property:kind(live),equal:Number(!!observed && raw===live),value_attr:Number(!!observed?.hasAttribute('value')),
          capped:Number(!!validCap),handler:Number(!!max),native:Number(!!observed?.matches('input.questionScore')),
          item_key:Number(!!observed?.id && !!observed.name && /^score_?\d+$/i.test(observed.id) && /^score_?\d+$/i.test(observed.name)),
          disabled:Number(!!observed?.disabled),readonly:Number(!!observed?.readOnly),
          cohort_slots:Math.min(3,[...item.querySelectorAll('input.questionScore')].length)}};
      };
      const numbers='input:not([type=hidden])';
      const rawControls=[...root.querySelectorAll(numbers)].slice(0,120);
      const scored=rawControls.filter(el=>el.closest('.mark_answer_score')||el.matches('.questionScore'));
      const category=(v,names)=>names.find(k=>v===k)||'OTHER';
      exam.teacher_layout.live_inputs=rawControls.length;
      exam.teacher_layout.item_inputs=rawControls.filter(el=>el.closest('.mark_item,.mark_item1')).length;
      exam.teacher_layout.native_facts=scored.slice(0,8).map(x=>({
        type:category(x.type,['text','number','range','button']),purpose:category((x.name||'').replace(/\d+/g,''),['score','questionScore','fullScore','tmpScore','objectiveScore']),
        id:category((x.id||'').replace(/\d+/g,''),['score','score_','questionScore','scoreInput','tmpscore','inputScore']),
        onblur:Number(!!x.getAttribute('onblur')),item_handler:Number(/^\s*markScoreItem\s*\(\s*this\s*,\s*\d+(?:\.\d+)?\s*\)\s*;?\s*$/.test(x.getAttribute('onblur')||'')),
        max:Number(x.hasAttribute('max')),readonly:Number(x.readOnly),disabled:Number(x.disabled)}));
      exam.answer_keys=Math.min(10,answerFields.length);
      exam.answer_key_match=Number(answerFields.length===1 && !!answer && answerFields[0][1]===answer);
      exam.paired_all=Number(questions.length>0 && nativeItems.length===questions.length && exam.mark_answer===questions.length);
      exam.answer_shape=nativeItems.slice(0,6).map(q=>{
        const area=q.querySelector('.mark_answer');
        const category=el=>[...el.classList].flatMap(v=>v.replace(/([a-z])([A-Z])/g,'$1_$2').toLowerCase().split(/[-_]/))
          .filter(v=>['mark','name','answer','student','stu','my','reply','analysis','correct','score','error','right','wrong','file',
            'attach','attachment','content','item','list','type','option','icon','text','result','title','info','infor','detail','result','con'].includes(v)).slice(0,5);
        return {images:area.querySelectorAll('img').length,attachments:area.querySelectorAll(files+',a[href]').length,
          blocks:[...area.children].slice(0,7).map(el=>({kind:['DIV','P','UL','SPAN','LI','H3','DL'].includes(el.tagName)?el.tagName:'OTHER',
            family:category(el),text:Number(!!el.textContent.trim()),children:Math.min(40,el.children.length)}))};
      });
      // A native row supplies the unique workAnswerId and the one exact
      // bodyless GET. The response can omit fields echoed by classic pages.
      // Reject any contradictory identifiers before reading question content.
      const classic=exam.name && exam.answer && exam.user && !Object.values(exam.states).includes('CONFLICT') &&
        (exam.work || exam.assignment) && (exam.clazz || exam.label) && (exam.course || (exam.assignment && exam.label));
      const direct=native && exam.course && exam.clazz && exam.user && exam.paired_all &&
        !Object.values(exam.states).includes('CONFLICT') && exam.answer_key_match;
      exam.proof=classic?'DESTINATION':direct?'BOUND_NATIVE_ROW':'UNCONFIRMED';
      if (!classic && !direct) return {exam};
      if (questions.length>120) return {exam,reason:'LIMIT'};
      const ignore='button,input,textarea,select,[contenteditable],[hidden],[aria-hidden=true],.mark_answer_score,.mark_answer_comment,.mark_answer_tips,.score,.teacher-comment,.teacherComment,.markingBox,.edui-editor,.kark_comment_box';
      const teacher=/快速打分|题目批语|相似度查询|相似度检测|教师评语|教师点评|教师批语|我的评分|批阅意见|保存批语|常用批语|得分[：:]|提交并进入下一份/;
      const studentTag=/(?:我的答案|学生答案|学生作答|考生答案|我的作答|考生作答|学生的答案|学员答案|作答内容)\s*[：:]/;
      const standardTag=/(?:正确答案|标准答案|参考答案|参考作答|正确选项)\s*[：:]/;
      const boundary=/(?:我的答案|学生答案|学生作答|考生答案|我的作答|考生作答|学生的答案|学员答案|作答内容|正确答案|标准答案|参考答案|参考作答|正确选项|答案解析|解析|教师评语|教师点评|题目批语|快速打分|相似度查询|得分)\s*[：:]/g;
      const standard='.correctAnswer,.standardAnswer,.rightAnswer,.referenceAnswer,.mark_answer_correct,.mark_answer_right,.standard-answer';
      const skip=ignore+',.answer-analysis,.mark_answer_analysis,.answerAnalysis,.analysis';
      const submissionAudit=(section,mine,reply,strict,key,outside,adjacent)=>{
        const guards={reply:0,question:0,document:0,rejected:0,student_declared:0,
          attachment:0,deferred:0,input:0,empty:0,blank:0,set:0,truncated:Number(capped)};
        const count=k=>guards[k]=Math.min(99,guards[k]+1);
        for(const slot of linkedSlots){
          const n=slot.el;
          if(slot.owner && slot.owner!==section && !slot.owner.contains(section))continue;
          if(key?.parentElement?.contains(n) || n.closest(standard+','+teacherArea+','+stem)){
            count('rejected');continue;
          }

          if(!slot.owner && n.closest('nav,header,footer,aside,[role=navigation]'))continue;
          count(mine?.contains(n)?'reply':slot.owner?'question':'document');
          if(slot.native)count('student_declared');
          if(slot.file)count('attachment');
          if(slot.media || slot.loaded)count('deferred');
          if(slot.field)count('input');
          count(slot.shape);
        }
        const label=mine?.previousElementSibling;
        const counter=[...label?.querySelectorAll('span')||[]].filter(n=>[...n.classList].some(k=>compactKey(k)==='wordnumlabel'));
        const meter=counter.length===1?counter[0]:null;
        const wc=v=>!v?'EMPTY':/^(?:0|0字)$/.test(v)?'ZERO':/^[1-9]\d{0,8}字?$/.test(v)?'POSITIVE':'OTHER';
        const panel=mine?.parentElement;
        const nativeLabel=!!mine && panel.parentElement?.parentElement===section &&
          panel.matches('dl') && panel.children.length===2 && panel.firstElementChild===label &&
          !!panel.closest('.mark_answer') && mine.classList.length===1 && compactKey(mine.classList[0])==='stuanswer';
        const bare=!!mine && !mine.children.length && !mine.textContent.trim() && ![...mine.childNodes].some(n=>n.nodeType!==3);
        const detached=Number(!!mine && hadPayload.has(panel));
        const attrs=!!mine && [...mine.attributes,...panel.attributes].some(a=>!['class','id','style','hidden','data-answer-status'].includes(a.name));
        const status=label?[...label.children].filter(n=>!n.children.length &&
          n.matches('.answer-status,.answerStatus,.stuAnswerStatus,.stu_answer_status,[data-answer-status]') &&
          /^(?:未作答|未答题|未答|未提交答案|未提交作答)$/.test(n.textContent.trim())):[];
        const state=panel?.getAttribute('data-answer-status')||mine?.getAttribute('data-answer-status')||'';
        const unattempted=Number(status.length===1 && /^(?:unanswered|not_answered)$/i.test(state) &&
          [panel,mine,...status].every(el=>!el.hasAttribute('data-answer-status') || el.getAttribute('data-answer-status')===state));
        const outsideBound=adjacent.length || outside || guards.question || guards.document || Object.values(staticSlots).some(Boolean);
        const obstructed=guards.reply || detached || outsideBound || capped || attrs || !nativeLabel ||
          !!counter.length && (!meter || wc(meter.textContent.trim())!=='ZERO' || wc(meter.getAttribute('data')?.trim())!=='ZERO');
        return {cell:!strict || mine!==reply?'UNBOUND':
          guards.reply || detached?'DEFERRED_OR_EMBEDDED':!bare?'HAS_DOM':
          outsideBound?'UNRESOLVED_ATTACHMENT_SCOPE':unattempted && !obstructed?'NATIVE_UNANSWERED':'EMPTY_UNCONFIRMED',
          strict_pair:Number(!!nativeLabel),bare:Number(bare),raw_deferred:detached,cell_metadata:Number(attrs),
          word_status:!counter.length?'ABSENT':counter.length!==1?'MULTIPLE':wc(meter.textContent.trim()),
          word_data:!meter?'ABSENT':wc(meter.getAttribute('data')?.trim()),provider_status:unattempted,
          label_slots:Math.min(6,label?.querySelectorAll(':scope > span[data]').length||0),
          status_term:Number(status.length===1),separate_key:Number(!!key),
          slots:guards,whole_document:staticSlots};
      };
      const redact=value=>value.replace(/(?:https?:\/\/|\/\/(?:www\.|[a-z0-9.-]+\.(?:cn|com|net)\/))\S+/ig,'[链接]')
        .replace(/(?:token|cookie|password|sessionid|authorization|signature|access_key)\s*[:=]\s*\S+/ig,'[凭据]')
        .replace(/(?:姓名|学号|手机号|身份证号|工号|账号)\s*[：:]\s*[^\s，,]{1,70}/g,'[身份信息]');
      const text=el=>{
        if (!el) return '';
        const copy=el.cloneNode(true);
        for (const child of copy.querySelectorAll(skip)) child.remove();
        for (const br of copy.querySelectorAll('br')) br.replaceWith('\n');
        for (const p of copy.querySelectorAll('p,div,pre,li,dd,tr')) p.append('\n');
        return redact((copy.textContent||'').trim()).slice(0,12000);
      };
      // Record the question-local shape, never values of inputs, hrefs,
      // handlers, hidden fields or arbitrary identifiers from rich text.
      const layout=q=>{
        const map=new Map(),nodes=[];
        const safeClass=/^(?:mark|answer|option|stem|question|subject|student|stu|attach|file|choice|select|correct|right|wrong|my|reference|result|teacher|score|text|editor|type|topic|item|title|label|file|analysis|data|content|name|test|show|img|small|icon|error|check|clearfix|num|line|fl|fr|ans|gap|word|detail|sort|box|code|radio|list|table|pic|read|view|hide|hidden|choose|answercon|color|gray|con|info|infor|wrap|full|total|unit|t|b|l|r)$/i;
        for(const el of [q,...q.querySelectorAll('*')].slice(0,115)){
          const parent=map.get(el.parentElement)??-1;
          const tag=/^(?:div|h[1-6]|p|ul|li|ol|dd|dt|dl|em|span|strong|b|i|br|a|img|input|textarea|table|tr|td|pre|code|label|select|small|font|u|section)$/i.test(el.tagName)?el.tagName:'OTHER';
          const role=[...el.classList].join('_').replace(/([a-z])([A-Z])/g,'$1_$2').split(/[-_\s]+/).filter(v=>safeClass.test(v)).slice(0,6).join('_');
          const flags=['checked','selected','download','data','data-src','data-original','data-objectid','objectid','href','src','onclick','disabled','readonly','hidden'].filter(k=>el.hasAttribute(k));
          if(el.tagName==='INPUT' && ['checkbox','radio','text','hidden','button'].includes(el.type))flags.push(el.type);
          const raw=[...el.childNodes].filter(n=>n.nodeType===3).map(n=>n.nodeValue).join(' ').trim();
          const hint=teacher.test(raw)?'REVIEW':studentTag.test(raw)?'STUDENT':standardTag.test(raw)?'REFERENCE':
            !raw?'':el.closest(skip)?'CONTROL':/^[A-H][.、:]?$/.test(raw)?'LETTER':'TEXT';
          map.set(el,nodes.length);
          nodes.push([parent,tag,role,flags.join(','),hint]);
        }
        return {nodes,truncated:q.querySelectorAll('*').length>=115};
      };
      const resources=[],list=[],patterns=[];
      const places=new Set();
      const omitted=ignore+',.mark_answer_analysis,.answer-analysis,.mark_answer_comment,.mark_answer_tips,.teacher-comment,.analysis,.mark_answer_edit,.mark_answer_modify,.edit,.modify,.modifyAnswer,.attachEdit,.attachDelete,.delAttach,.operation,.operate,.mark_answer_btn,.mark_answer_icon,.mark_answer_similar,.comment_btn,.marking,.editBtn';
      const objectId=raw=>{
        const valid=v=>typeof v==='string' && /^[a-zA-Z0-9_-]{8,128}$/.test(v);
        if(valid(raw))return raw;
        // Some templates serialize native upload metadata into data. Only
        // the unique object identifier is observed, never a supplied URL.
        if (!raw?.startsWith('{'))return null;
        try{
          const doc=JSON.parse(raw);
          const keys=['objectid','objectId','object_id'].filter(k=>Object.hasOwn(doc,k));
          return keys.length===1 && valid(doc[keys[0]])?doc[keys[0]]:null;
        }catch{return null;}
      };
      const shapes=new Map();
      let limit=80000,missing=exam.frames+exam.embedded;
      const collect=(el,number,part,isolated=false)=>{
        if(isolated)el=el.cloneNode(true);
        if (el.matches('img,'+files+',a[href]')) {
          const holder=document.createElement('div');
          holder.append(el.cloneNode(true));el=holder;
        }
        const nodes=[...el.querySelectorAll('img,'+files+',a[href]')];
        for (const n of nodes) {
          if (n.closest(omitted) || (part==='response' && n.closest(standard))) continue;
          if (n.tagName==='IMG' && (n.closest(files+',a[onclick],button,[role=button]') ||
              n.matches('.icon,.iconfont,.scoreIcon,.editIcon,.rightIcon,.wrongIcon,.answer-icon,.attach-icon,.mark_icon') ||
              /(?:修改|批语|编辑|打分|评分|删除|相似度|正确|错误)/.test(n.getAttribute('alt')||''))) continue;
          if (n.matches('a[href]') && (!n.matches(files) && !/\.(?:py|ipynb|txt|zip|rar|7z|md|pdf|cpp|c|java)(?:$|[?#])/i.test(n.getAttribute('href')||'')))continue;
          if (places.has(n)) continue;
          places.add(n);
          if (resources.length>=100) {missing++;continue;}
          const kind=n.tagName==='IMG'?'image':n.matches('a[href]')?'file':'attachment';
          const raw=kind==='image'?(n.getAttribute('data-original')||n.getAttribute('data-src')||n.getAttribute('data-url')||n.getAttribute('src')):
            kind==='file'?n.getAttribute('href'):n.getAttribute('data');
          if (!raw || raw.length>4096) {missing++;continue;}
          if (kind==='attachment') {
            const object_id=objectId(raw);
            if (!object_id) {missing++;continue;}
            resources.push({kind,object_id,number,part});
          } else {
            if (!URL.canParse(raw,target)) {missing++;continue;}
            resources.push({kind,source:new URL(raw,target).href,number,part});
          }
        }
      };
      const unique=(root,selector)=>{
        const all=[...root.querySelectorAll(selector)].filter(el=>!el.querySelector(selector) && !el.closest(skip));
        return all.length===1?all[0]:null;
      };
      const optionSelector='.mark_letter li,.mark_option li,.mark_options li,.stem_answer .clearfix,.mark_select li,.option-list li,.answerOptions li,.options li,ul.Cy_ul li,.question-options li';
      for (const [index,section] of questions.entries()) {
        const number=index+1,header=section.querySelector(stem),nativeItem=nativeItems.includes(section);
        const prompt=text(header);
        const info=prompt.slice(0,110);
        const question_type=info.match(/(?:单选题|多选题|判断题|填空题|简答题|程序题|编程题|程序设计题|代码题|应用题|计算题|论述题|名词解释|其它题|其他题)/)?.[0]||null;
        const points=info.match(/(?:[（(【\s,，]|满分[：:]?)\s*(\d{1,3}(?:\.\d{1,2})?)\s*分(?:[）)】\s,，]|$)/)?.[1];
        const max_score=points!==undefined?Number(points):null;
        const raw=section.cloneNode(true);
        for(const child of [...raw.children])if(child.matches('div[data]') && !child.matches(stem+',.mark_answer'))child.remove();
        for(const n of raw.querySelectorAll(stem+','+skip))n.remove();
        // A reference cell without a printed label must still terminate
        // student text. Preserve its contents solely in the reference field.
        for(const n of raw.querySelectorAll(standard))n.replaceWith('\n标准答案：\n');
        const transcript=text(raw);
        // Read the original provider's distinct labels. Stop before the
        // next answer, teacher rubric or grading UI, including inline spans.
        const values=[...transcript.matchAll(boundary)];
        const extract=label=>{
          const found=values.flatMap((m,i)=>label.test(m[0])?[transcript.slice(m.index+m[0].length,values[i+1]?.index??transcript.length).split(teacher)[0].trim()]:[]);
          return found.length===1?found[0]:'';
        };
        // In the native picture template both the student and reference
        // live under one .mark_answer. Bind each definition by its own term.
        // Some platform wrappers hide the panel until CSS/JS initialization.
        // Only a labelled, unique inert DD can cross that outer boundary.
        // Layout evidence normalizes class boundaries. Use the provider's
        // actual adjacent DT/DD relationship and label, not its spelling.
        const slots=[];
        for(const dl of section.querySelectorAll('dl')){
          const direct=[...dl.children],terms=direct.filter(x=>x.tagName==='DT'),answers=direct.filter(x=>x.tagName==='DD');
          if(terms.length!==1 || answers.length!==1 || terms[0].nextElementSibling!==answers[0])continue;
          const tags=[...terms[0].querySelectorAll('i,span,b,em,strong')].filter(x=>!x.children.length);
          const hasStudent=tags.some(x=>studentTag.test(x.textContent.trim()));
          const hasReference=tags.some(x=>standardTag.test(x.textContent.trim()));
          if(hasStudent!==hasReference && !dl.closest(stem))slots.push({dl,dd:answers[0],student:hasStudent});
        }
        const studentSlots=slots.filter(r=>r.student),referenceSlots=slots.filter(r=>!r.student);
        const mine=studentSlots.length===1?studentSlots[0].dd:null;
        const key=referenceSlots.length===1?referenceSlots[0].dd:null;
        const nativeReplies=[...section.querySelectorAll('dd')].filter(el=>
          [...el.classList].join('').replace(/[-_\s]+/g,'').toLowerCase()==='stuanswer' || el.matches('dd.stu_Answer'));
        // An unkeyed essay can have a reference DL with only an empty
        // term. Bind the student's unique, labelled DT/DD independently.
        // A second DD, if present, must be a distinct native reference.
        const pairedReference=key && key!==mine && key.parentElement!==mine?.parentElement &&
          key.parentElement.parentElement===mine?.parentElement.parentElement && !key.matches(student) && !key.querySelector(student);
        // A native essay with no reference has only one direct answer DD.
        // Its own adjacent labelled DT is sufficient; CSS spelling and
        // empty reference headings are independent of who supplied the DD.
        const block=mine?.parentElement?.parentElement;
        const ownership={
          student:Number(!!mine),native:Number(nativeItem),reference_absent:Number(!referenceSlots.length),
          independent_key:Number(!!pairedReference),unique_reply:Number(!nativeReplies.length ||
            nativeReplies.length===1 && nativeReplies[0]===mine),
          paired_dd:Number(!!mine && mine.previousElementSibling?.tagName==='DT' && mine.parentElement.tagName==='DL' &&
            mine.parentElement.querySelectorAll(':scope > dd').length===1),
          // This essay wrapper need not carry an answer selector. The
          // unique labelled definition and its sibling DLs belong to this
          // question itself; never climb out through an arbitrary wrapper.
          local_parent:Number(!!block && block.parentElement===section && block.tagName==='DIV' &&
            !block.matches(standard+','+stem+',.mark_answer_score,.teacher-comment,.analysis,[contenteditable]')),
          direct_dd:Math.min(20,block?.querySelectorAll(':scope > dl > dd').length||0),
          sibling_dd:Math.min(20,[...block?.children||[]].filter(n=>n!==mine?.parentElement && n.matches('dl') && n.querySelector('dd')).length),
          plain_cell:Number(!!mine && !mine.querySelector('dd,dt,dl')),
          no_reference:Number(!!mine && !mine.matches(standard) && !mine.querySelector(standard) && !standardTag.test(text(mine))),
          outside_review:Number(!!mine && !mine.closest('.mark_answer_score,.teacher-comment,.mark_answer_comment,.answer-analysis,.analysis')),
          no_teacher_label:Number(!!mine && !teacher.test(text(mine))),
        };
        const referenceFree=ownership.reference_absent && ownership.paired_dd && ownership.local_parent &&
          ownership.direct_dd===1 && !ownership.sibling_dd;
        const providerCell=mine && nativeItem && ownership.unique_reply && (pairedReference || referenceFree) &&
          ownership.plain_cell && ownership.no_reference && ownership.outside_review && ownership.no_teacher_label;
        const explicit=nativeItem && mine && nativeReplies.length?null:nativeReplies.length===1?nativeReplies[0]:nativeReplies.length?null:unique(section,student);
        const reference=pairedReference?key:referenceFree?null:unique(section,standard);
        const reply=providerCell?mine:explicit && !explicit.closest(standard+','+omitted) && !explicit.querySelector(standard) &&
          !standardTag.test(text(explicit)) && !teacher.test(text(explicit))?explicit:null;
        const cleaned=reply?.cloneNode(true);
        if(cleaned)for(const node of cleaned.querySelectorAll(omitted+',a[onclick],.Attach[data],.attach[data]'))node.remove();
        const response=reply?text(cleaned).replace(/^(?:我的答案|学生答案|学生作答|考生答案|我的作答)\s*[：:]\s*/,''):extract(studentTag);
        const correct=referenceFree?'':reference&&!teacher.test(text(reference))?text(reference).replace(/^(?:正确答案|标准答案|参考答案)\s*[：:]\s*/,''):extract(standardTag);
        let bodyKind=reply?'STUDENT_FIELD':response?'STUDENT_LABEL':'UNRESOLVED';
        exam.answer_labels+=Number(studentTag.test(transcript));
        let options=[...section.querySelectorAll(optionSelector)].filter(el=>!el.closest(skip+','+student+','+standard) && !el.closest('.mark_answer'));
        if(!options.length)options=[...section.querySelectorAll('li,dd,p')].filter(el=>!el.closest(skip+','+student+','+standard+',.mark_answer') &&
          /^[A-H]\s*[.、．:：]/.test(el.textContent.trim()) && !el.querySelector('li,dd,p'));
        const choices=options.slice(0,12).map(el=>text(el).slice(0,1600));
        const safePrompt=!teacher.test(prompt)?prompt:'';
        const visible=transcript.split('\n').map(v=>v.trim()).filter(v=>v&&!teacher.test(v)&&!/^(?:评分|分数|满分|批阅|评语|删除|添加批语|操作|保存|重置|查看相似度)/.test(v)).join('\n');
        const residual=nativeItem?visible.slice(0,3500):'';
        if (!response || !(safePrompt || header.querySelector('img'))) exam.blocked++;
        if ((limit-=safePrompt.length+response.length+correct.length+choices.join('').length+residual.length)<0) {missing++;break;}
        collect(header,number,'prompt');
        for(const el of options)collect(el,number,'option');
        if(reply)collect(reply,number,'response',providerCell);
        if(reference)collect(reference,number,'reference',key===reference);
        const embedded=embeddedCells.get(mine),frame=frameCells.get(mine);
        if(frame && embedded.frame===1){
          const exclusive=!capped && seenIds.has(frame.id) && !conflicts.has(frame.id);
          if(frame.id && conflicts.has(frame.id))embedded.source_shape.duplicate=1;
          const owned=providerCell && mine===reply && ownership.paired_dd && ownership.local_parent &&
            ownership.direct_dd===(pairedReference?2:1) && mine.closest(sections)===section;
          const eligible=owned && exclusive && resources.length<100 && rosterOnlyRead &&
            !embedded.inline && !embedded.script && !embedded.template && !embedded.editor;
          if(owned && rosterOnlyRead && frame.shape.family==='FILE' && frame.id){
            // Static schema evidence only. Do not expose raw field names,
            // values, object tokens or markup to the calling model.
            const slots=section.querySelectorAll('input[type=hidden]');
            const direct=new Set(),locations=new Set();
            let same=false,other=false;
            for(const el of [...slots].slice(0,80)){
              const type=scopedField(el);
              if(el.parentElement===section)direct.add(type);
              if(type!=='STUDENT_FILES' && type!=='STUDENT_ATTACHMENTS')continue;
              const location=el.closest(standard)?'REFERENCE':el.closest(teacherArea)?'REVIEW':
                el.parentElement===section?'QUESTION_DIRECT':mine.contains(el)?'STUDENT_CELL':'UNCLASSIFIED';
              locations.add(location);
              if(location==='QUESTION_DIRECT'){
                if(el.value===frame.id)same=true;else other=true;
              }
            }
            embedded.source_shape.declaration={direct:[...direct].sort(),locations:[...locations].sort(),same,other,
              bounded:slots.length<=80 && !capped && !outsideIds.has(null),module:!!frame.fileModule};
          }
          const named=frame.fileModule?declarations.filter(r=>r.owner===section):[];
          const declaration=named?.length===1?named[0].el:null;
          const qids=frame.fileModule?[...section.children].filter(n=>n.matches('input[type=hidden]') && /^(?:questionid|questionId)$/.test(n.name)):[];
          const uniqueQuestion=qids.length===1 && /^[1-9]\d{0,18}$/.test(qids[0].value) &&
            questions.filter(q=>[...q.children].some(x=>x.matches('input[type=hidden]') && /^(?:questionid|questionId)$/.test(x.name) && x.value===qids[0].value)).length===1;
          const studentFields=declaration?fields.filter(x=>/^(?:studentId|stuId)$/.test(x.name)):[];
          const learner=user||studentFields[0]?.value;
          const identityConfirmed=!!learner && /^[1-9]\d{0,18}$/.test(learner) && (user || studentFields.length===1) && studentFields.every(el=>el.value===learner);
          const nativeScope=declaration?[...section.children].filter(el=>el.matches('input[type=hidden][name]')):[];
          const matchesOwner=(kind,expected)=>{
            const slots=nativeScope.filter(el=>scopedField(el)===kind);
            return slots.length===1 && !!expected && slots[0].value===expected;
          };
          const declared=declaration && declaration.parentElement===section && !declaration.closest('dd,dt,dl,.mark_answer,pre,code,[contenteditable],.teacher-comment,.referenceAnswer,.standardAnswer') &&
            declaration.value===frame.id && identityConfirmed && uniqueQuestion &&
            matchesOwner('STUDENT',learner) && matchesOwner('ANSWER',answer) &&
            declarations.filter(r=>r.el.value===frame.id).length===1;
          if(embedded.source_shape.declaration)Object.assign(embedded.source_shape.declaration,{
            unique_question:!!uniqueQuestion,owner_fields:!!declared,external_conflict:outsideIds.has(frame.id)});
          if(eligible && frame.fileModule && declared && embedded.source_shape.declaration?.bounded && !outsideIds.has(null) && !outsideIds.has(frame.id) &&
              !mine.querySelector('textarea,input[type=file],form,iframe,object,[contenteditable]') &&
              !section.querySelector('.mark_answer_score iframe') && embedded.remote===1 && !embedded.other){
            // The existing native attachment reader verifies the exact
            // object with provider metadata on explicit read_resource only.
            resources.push({kind:'attachment',object_id:frame.id,number,part:'response',native_file_frame:true});
            embedded.source_shape.native_attachment=1;
          }
          if(frame.asset && eligible){
            resources.push({...frame.asset,number,part:'response'});
            embedded.source_shape.recovered=1;
          }
        }
        const studentResources=resources.filter(r=>r.number===number && r.part==='response');
        if (!response && studentResources.length)bodyKind='STUDENT_MATERIAL';
        if (bodyKind==='STUDENT_MATERIAL' && safePrompt)exam.blocked--;
        const outside=[...section.querySelectorAll('.Attach[data],img.ans_img')].filter(el=>!places.has(el) &&
          !reply?.contains(el) && !reference?.contains(el) && !el.closest(omitted+','+standard)).length;
        if (outside)missing++;
        // A sibling of the score panel is scoped only to the question.
        // Do not import it into the student's assets or call a metadata
        // endpoint. Classify native declarations locally, without values.
        const siblingFiles=[...section.children].filter(x=>x.tagName==='DIV' && x.hasAttribute('data') &&
          !x.matches(stem+',.mark_answer,.mark_answer_score,.teacher-comment,.correctAnswer') && !x.contains(header) && !x.contains(reply));
        const attachmentEvidence=siblingFiles.slice(0,4).map(host=>{
          const data=host.getAttribute('data')?.trim()||'';
          let payload=null;
          try{if(data.length<=50000 && /^[{[]/.test(data))payload=JSON.parse(data);}catch{}
          const shape=!data?'EMPTY':payload?Array.isArray(payload)?'ARRAY':'OBJECT':/^[0-9]+$/.test(data)?'NUMBER':
            /^[a-fA-F0-9]{24,64}$/.test(data)?'DIGEST':objectId(data)?'NATIVE_TOKEN':
            /^https?:/i.test(data)?'LINK':'OTHER';
          const panel=section.querySelector(':scope > .mark_answer');
          const scoring=host.previousElementSibling;
          const nodes=[host,...host.querySelectorAll('*')].slice(0,160);
          const fixed=['data','objectid','objectId','object_id','data-objectid','data-object-id','data-object_id','data-objectId'];
          const objects=new Set();
          const readKey=v=>String(v||'').replace(/^data-/i,'').replace(/[-_]/g,'').toLowerCase();
          const role=v=>/^(?:studentanswer|stuanswer|answerattachment|studentattachment|stuattach|answerfile|submitfile|studentfile|responseattachment)$/.test(v)?'STUDENT':
            /^(?:teacher|teacherattach|teacherattachment|comment|commentfile|commentattach|teachercomment|replyfile|feedback|scorefile|remark|feedbackfile|markfile|reviewfile)$/.test(v)?'REVIEW':
            /^(?:reference|referenceanswer|standardanswer|correctanswer|rightanswer|refanswer)$/.test(v)?'REFERENCE':
            /^(?:objectid|fileid|attachmentid|attachid|objectids|fileids|attachids)$/.test(v)?'OBJECT':
            /^(?:file|filename|name|type|size|length|download|url|filetype|files|filelist|attachment|attachments|attachlist)$/.test(v)?'FILE':'UNKNOWN';
          const fields=new Set(),flags={links:0,inputs:0,object_attrs:0,native_metadata:0,teachers:0,students:0,references:0,upload:0,code:0,empty:0};
          for (const node of nodes){
            if (node.matches('a[href]'))flags.links++;
            if (node.matches('input,textarea,select,button'))flags.inputs++;
            if (node.matches('input[type=file],form,[contenteditable=true]'))flags.upload++;
            for (const a of node.attributes){
              if(!['id','name','class','data'].includes(a.name) && !a.name.startsWith('data-') && !fixed.includes(a.name))continue;
              if (fixed.includes(a.name) && objectId(a.value)) {
                objects.add(objectId(a.value));flags.object_attrs++;
              }
              if (a.name.startsWith('data-'))fields.add(role(readKey(a.name)));
              if(['class','name','id'].includes(a.name))for(const atom of a.value.split(/\s+/))fields.add(role(readKey(atom)));
            }
            if (node.children.length)continue;
            const txt=node.textContent.trim();
            if (/学生附件|学生上传|学生提交|学生作答|我的答案|学生答案|考生作答|作答附件/.test(txt))flags.students++;
            if (/教师附件|教师评语|评阅附件|批语附件|批阅附件|添加批语|批阅意见|上传批语|评语附件|教师批语/.test(txt))flags.teachers++;
            if (/参考答案|标准答案|正确答案|参考附件/.test(txt))flags.references++;
            if (/\.(?:py|ipynb|cpp|java|c|txt|zip|rar|7z|tar|gz|md|pdf)(?:$|\s)/i.test(txt))flags.code++;
            if (/无附件|未上传|暂无附件|未添加附件/.test(txt))flags.empty++;
          }
          if(payload && typeof payload==='object'){
            for(const entry of (Array.isArray(payload)?payload:[payload]).slice(0,24)){
              if(!entry || typeof entry!=='object')continue;
              for(const k of Object.keys(entry).slice(0,24))fields.add(role(readKey(k)));
              const id=objectId(JSON.stringify(entry));
              if(id){objects.add(id);flags.native_metadata++;}
            }
          }
          const intersects=scope=>!!scope && [scope,...scope.querySelectorAll('[data],[data-objectid],[objectid]')].some(el=>
            fixed.some(k=>objects.has(objectId(el.getAttribute(k)))));
          const sameRow=scope=>scope && [...scope.querySelectorAll('input[type=hidden]')].some(el=>
            /^(?:answerfiles?|studentfiles?|submitfiles?|workanswerfiles?|stuattach(?:ment)?|answerattach(?:ment)?|studentattach(?:ment)?)(?:ids?)?$/i.test(el.name||el.id||'') &&
            Object.keys(el.dataset).length<8 && [...objects].some(id=>el.value.split(',').includes(id)));
          return {scope:'QUESTION_SIBLING_UNCONFIRMED',shape,
            class_shape:host.matches('.Attach')?'EXACT':host.matches('.attach')?'LOWER':
              [...host.classList].some(v=>/(?:^|[-_])attach(?:[-_]|$)|[a-z]Attach/i.test(v))?'FAMILY':'OTHER',
            terms:Number(!!providerCell),unique:Number(siblingFiles.length===1),
            follows_grading:Number(!!scoring?.querySelector('.mark_answer_score,.questionScore')),after_fields:Number(!!panel && !!(panel.compareDocumentPosition(host)&4)),
            nodes:nodes.length,roles:[...fields].sort(),object_count:Math.min(20,objects.size),student_match:Number(intersects(mine)),
            reference_match:Number(intersects(key)),teacher_match:Number(intersects(scoring)),submission_link:Number(!!sameRow(section)),...flags};
        });
        const shape=layout(section);
        const sig=JSON.stringify(shape.nodes);
        if(!shapes.has(sig) && patterns.length<18){
          shapes.set(sig,patterns.length+1);
          patterns.push({id:patterns.length+1,nodes:shape.nodes,truncated:shape.truncated});
        }
        if (bodyKind==='UNRESOLVED' || response.length===12000 || prompt.length===12000 || !correct) missing++;
        const score=graded?gradeField(section,max_score):null;
        list.push({number,prompt:safePrompt,response,answer_source:bodyKind,question_type,max_score,options:choices,
          ...(graded?{original_score:score.value,score_evidence:score.evidence}:{}),
          reference_answer:correct,structure:shapes.get(sig)||null,unclassified_visible:residual,
          ...((nativeReplies.length || index>=13 || section.querySelector('dl dd img'))?{material_binding:{replies:nativeReplies.length,student_term:studentSlots.length,reference_term:referenceSlots.length,
            exact:Number(!!providerCell),bound:Number(!!reply),guards:{...ownership,reference_free:Number(!!referenceFree)},source_images:Math.min(99,mine?.querySelectorAll('img.ans_img').length||0),
            attachment_nodes:Math.min(99,mine?.querySelectorAll(files).length||0),
            ...(embeddedCells.has(mine)?{embedded:embeddedCells.get(mine)}:{}),
            ...(!response && !studentResources.length?{submission_check:submissionAudit(section,mine,reply,providerCell,key,outside,siblingFiles)}:{})}}:{}),
          ...(attachmentEvidence.length?{sibling_attachments:attachmentEvidence}:{}),
          image_count:studentResources.filter(r=>r.kind==='image').length,
          file_count:studentResources.filter(r=>r.kind!=='image').length,unbound_assets:Math.min(100,outside)});
      }
      return {exam,questions:list,resources,missing,patterns,declaration,gradeCallbacks,submissionPath,official:official.slice(0,120)};
    })
  });
  await guard();
  if (exceptionDetails || !result?.value || result.value.reason) {
    check.stage='DESTINATION_UNREADABLE';
    check.reason=exceptionDetails?'EVALUATION':result?.value?.reason||'NO_RESULT';
    if (result?.value?.exam) check.binding=result.value.exam;
    return {check};
  }
  const {exam,questions,resources,missing,patterns}=result.value;
  check.binding=exam;
  if (!questions) {check.stage='DESTINATION_SCOPE';return {check};}
  check.stage=questions.length?'READ_ONLY_ANSWER':'ANSWER_TEMPLATE';
  const snapshot=hash([identity,args.assignment_id,args.class_name,answer,name,markup]);
  const preview={review_read_only:true,display_name:name,scope_confirmed:true,questions,snapshot_id:snapshot,
    binding_source:exam.proof,write_enabled:false,question_layouts:patterns,
    source:'NATIVE_REVIEW_RESPONSE',materials_incomplete:!!(missing || resources.length || exam.blocked || !questions.length)};
  // Compare two independently authenticated, inert provider documents. Never
  // infer an identity from a name, an image, a page number or the tail count.
  // This binds original markup and ordered answers, not bytes behind a URL.
  if (!captured.graded && ['review_roster_readonly','review_native_grade'].includes(args.view) &&
      args.read_only_row && answer && name && exam.course && exam.clazz && exam.answer_key_match &&
      exam.paired_all && (exam.name || (person && exam.states.user==='MATCH')) &&
      questions.every((q,i)=>q.number===i+1)) {
    preview.review_binding=hash(['native-review-v1',identity,answer,snapshot,args.page_id,args.assignment_list_id,
      args.course_name,args.assignment_title,args.roster_page||1,args.read_only_row,
      questions.map(q=>[q.number,q.question_type,q.max_score,q.prompt,q.response,q.answer_source]),
      resources.map(r=>[r.number,r.part,r.kind,r.object_id||null,r.source||null])]);
  }
  if(captured.graded){
    if((args.view!=='review_roster_readonly' && !args.correction_of) || !args.read_only_row)return {check};
    const original=exam.graded_controls?.score;
    const equal=captured.prior!==null && original!=null && Number(original)===Number(captured.prior);
    if(captured.prior!==null && original!=null && !equal){check.stage='GRADED_SCORE_CHANGED';return {check};}
    const terms=questions.map(q=>q.original_score);
    const complete=questions.length>0 && questions.length===exam.paired && questions.length===exam.teacher_layout?.objective &&
      terms.every((v,i)=>v!==null && questions[i].score_evidence?.terms===1);
    const thousandths=n=>Math.round(Number(n)*1000);
    const totalAgrees=complete && equal && terms.reduce((sum,v)=>sum+thousandths(v),0)===thousandths(original);
    preview.graded_readback={row_status:'GRADED',original_score:original??null,score_confirmed:equal,
      read_only_row:args.read_only_row,change_enabled:false,
      read_items:terms.filter(v=>v!=null).length,all_terms:complete,score_sum_confirmed:!!totalAgrees};
  }
  if (['review_native_answer','review_native_grade'].includes(args.view)){
    const fingerprint=hash([identity,args.assignment_id,args.class_name,answer,name,questions,resources.map(
      r=>[r.kind,r.number,r.part,r.object_id||new URL(r.source).pathname])]);
    return {check,preview,native:{target,fingerprint,scope,exam,reviewBinding:preview.review_binding,declaration:result.value.declaration,gradeCallbacks:result.value.gradeCallbacks,submissionPath:result.value.submissionPath,official:result.value.official}};
  }
  if (resources.length) {
    const saved=await readers.answerSnapshot(context,target,identity,snapshot,resources);
    if (saved) Object.assign(preview,saved);
  }
  return {check,preview};
}
// The teacher can open this view only through the scoped pending-row
// control. The browser service retains the receipt, never a caller URL.
function teacherRowProof(identity,args,capture,receipt) {
  const unique=receipt.roster.native_rows.filter(r=>r.read_only_row===args.read_only_row);
  const completed=!!args.correction_of && args.roster_filter==='graded' && capture.graded &&
    receipt.roster.visible_graded.filter(r=>r.read_only_row===args.read_only_row).length===1;
  if (!identity || !capture.identity || !capture.check.native_shape || capture.check.stage!=='BOUND' ||
      !capture.target || receipt.roster.selected_row!==args.read_only_row || unique.length!==1 ||
      unique[0].display_name!==capture.name || !receipt.boundControl ||
      (args.correction_of ? !completed : capture.graded || !/^(?:待批|待批阅|待批改|未批阅|未批改|待评阅)$/.test(unique[0].status))) {
    throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','The unique native submission is no longer pending');
  }
  const q=new URL(capture.target).searchParams;
  return {account:identity,selection:args,destination:hash(capture.target),
    answer_scope:hash([identity,q.get('courseid'),q.get('clazzid'),q.get('workid'),capture.identity]),
    source_context:{course:args.course_name,assignment:args.assignment_title,student:capture.name},
    native_evidence:hash([identity,args.page_id,args.assignment_list_id,args.assignment_id,args.assignment_title,
      args.class_name,args.course_name,args.roster_page||1,args.read_only_row,capture.identity,capture.person,capture.name,
      q.get('courseid'),q.get('clazzid'),q.get('workid'),unique[0].status])};
}

function correctionBaseline(answer) {
  const evidence=answer.preview?.graded_readback,items=answer.preview?.questions;
  if(!answer.native || !evidence?.score_sum_confirmed || !evidence.all_terms || items.length!==15 ||
     ![94,97.7,99].includes(Number(evidence.original_score)) ||
     items[14].score_evidence.role!=='SUBJECTIVE' || Number(items[14].original_score)!==5.7 ||
     items[14].max_score!==6.7 || items[14].score_evidence.disabled || items[14].score_evidence.readonly ||
     !items[14].score_evidence.handler || !items[14].score_evidence.native)throw reviewSelectionRefusal('CORRECTION_BASELINE');
  return {stamp:answer.native.fingerprint,original:evidence.original_score,terms:items.map(q=>q.original_score)};
}

// Bind the provider's exact numbered edit slot and ordered terms independently
// of visible-control indexing. No student-supplied text is a grade or a button.
async function correctionDocument(tab,baseline,after=false,probe={}) {
  const state=await tab.evaluate(()=>{
    const sections='.mark_item,.mark_item1';
    const items=[...document.querySelectorAll(sections)].filter(e=>e.querySelector('.mark_name') &&
      e.querySelectorAll('.mark_answer').length===1);
    const terms=[...document.querySelectorAll('.totalScore input[type=text]')];
    const slots=items.map(item=>item.querySelectorAll('.totalScore input[type=text]'));
    const el=terms[14],panel=el?.closest('.mark_answer_score'),form=document.querySelector('form#form1');
    const scores=[...document.querySelectorAll('input.questionScore')];
    const checks={
      counts:Number(items.length===15 && terms.length===15),
      ordered:Number(slots.every((set,i)=>set.length===1 && set[0]===terms[i])),
      provider:Number(!!panel && panel.parentElement===items[14]?.querySelector('.mark_answer') && el.matches('input.questionScore')),
      outside_student:Number(!!el && !el.closest('dd,pre,code,textarea,[contenteditable],.mark_name,.stu_Answer,.stuAnswer,.student-answer,.studentAnswer')),
      form_owner: !form?'ABSENT':!el?'NO_FIELD':el.form===form?'NATIVE':el.form?'FOREIGN':'OUTSIDE',
      pair:Number(scores.length===2 && scores[0]===terms[13] && scores[1]===el),
      unique:Number(!!el?.id && !!el.name && document.querySelectorAll('#'+CSS.escape(el.id)).length===1),
      enabled:Number(!!el && !el.disabled && !el.readOnly),
      callback:Number(/^\s*markScoreItem\s*\(\s*this\s*,\s*6\.70*\s*\)\s*;?\s*$/.test(el?.getAttribute('onblur')||'')),
      total_unique:Number(document.querySelectorAll('#tmpscore').length===1)};
    // Freezing a grade must never initialize, focus, sync or invoke a
    // provider editor. The CSP can leave dormant UE instances on the page.
    // Persisted textareas and the visible teacher mirrors remain authoritative.
    const textareas=[...document.querySelectorAll('textarea')];
    const drafts=textareas.map(n=>[n.id,n.name,n.value]);
    const previews=[...document.querySelectorAll('.kark_comment_text,.teacher-comment,.teacherComment')]
      .filter(n=>!n.closest('dd,.mark_name,.stu_Answer,pre,code')).map(n=>n.innerHTML);
    const fields=[...document.querySelectorAll('input[type=hidden]')].filter(n=>
      /^(?:comment|answer|remark|teacherComment|markComment|reviewComment)\d*$/i.test(n.name||n.id||'') &&
      !n.closest('dd,.mark_name,.stu_Answer,pre,code')).map(n=>[n.id,n.name,n.value]);
    const surfaces=[...document.querySelectorAll('[contenteditable=true]')].map(n=>n.innerHTML);
    const editors=Object.values(window.UE?.instants||{});
    checks.editors=Math.min(12,editors.length);
    checks.initialized=Number(editors.every(ed=>!!ed?.isReady));
    checks.note_slots=Math.min(16,drafts.length);
    checks.note_previews=Math.min(16,previews.length);
    checks.note_area=Number(textareas.length>0 && textareas.length<=100);
    checks.note_content=Number(drafts.some(n=>n[2].trim()) || previews.some(t=>t.trim()) || fields.some(n=>n[2].trim()));
    // Read actual local editing surfaces when present, without calling UE
    // functions. An active inaccessible editor cannot establish continuity.
    checks.editor_access=1;
    for(const ed of editors){
      try{
        const body=ed.body;
        if(body && body.ownerDocument && typeof body.innerHTML==='string')surfaces.push(body.innerHTML);
        else if(ed.isReady)checks.editor_access=0;
      }catch{checks.editor_access=0;}
    }
    const notes=[drafts,previews,fields,surfaces];
    const persisted=[textareas.map(n=>[n.id,n.name,n.defaultValue]),previews,
      [...document.querySelectorAll('input[type=hidden]')].filter(n=>
        /^(?:comment|answer|remark|teacherComment|markComment|reviewComment)\d*$/i.test(n.name||n.id||'') &&
        !n.closest('dd,.mark_name,.stu_Answer,pre,code')).map(n=>[n.id,n.name,n.defaultValue])];
    return {checks,terms:terms.map(e=>e.value),persisted,
      originals:terms.map(e=>e.getAttribute('value')),notes,field:{id:el?.id,name:el?.name},total:document.querySelector('#tmpscore')?.value};
  });
  const equal=(a,b)=>typeof a==='string' && /^(?:0|[1-9]\d{0,3})(?:\.\d{1,3}0*)?$/.test(a.trim()) && Number(a)===Number(b);
  const {checks}=state;
  checks.total=Number(equal(state.total,Number(baseline.original)+Number(after)));
  checks.values=state.terms.map((v,i)=>Number(equal(v,after && i===14?'6.7':baseline.terms[i]))).slice(0,15).join('');
  checks.attributes=state.originals.map((v,i)=>Number(equal(v,baseline.terms[i]))).slice(0,15).join('');
  checks.binding=Number(!baseline.field || (state.field.id===baseline.field.id && state.field.name===baseline.field.name));
  checks.notes=Number(!baseline.comments || baseline.comments===hash(state.notes));
  probe.correction_guards=checks;
  if(!checks.counts || !checks.ordered || !checks.provider || !checks.outside_student || checks.form_owner!=='NATIVE' ||
     !checks.pair || !checks.unique || !checks.enabled || !checks.callback || !checks.total_unique || !checks.note_area || !checks.editor_access ||
     !checks.total || checks.values!=='1'.repeat(15) || (!after && checks.attributes!=='1'.repeat(15)) ||
     !checks.binding || !checks.notes)throw reviewSelectionRefusal('CORRECTION_DOCUMENT');
  if(baseline.persisted_notes && baseline.persisted_notes!==hash(state.persisted))throw reviewSelectionRefusal('CORRECTION_NOTES');
  return {field:state.field,comments:hash(state.notes),persisted_notes:hash(state.persisted)};
}

async function assertNativeReview(page,context,proof) {
  const deny=()=>new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Review, account or unique pending source no longer agrees');
  if (!proof || !proof.selection || proof.selection.view!=='review_native_grade' ||
     !proof.account || page.isClosed() || proof.page_id!==await readers.pageId(page) ||
     hash(page.url())!==proof.destination || await session(context,page)!==proof.account)throw deny();
  if(await nativeReviewStamp(page)!==proof.document || !await page.evaluate(()=>window.name==='teacher-live-native-grade' && typeof window.markAction==='function'))throw deny();
  const source=await readers.selectById(context.pages(),proof.selection.page_id);
  if (source===page || await session(context,source)!==proof.account)throw deny();
  const current=await openAssignment(source,proof.selection,'background',true);
  if (!!proof.correction!==!!proof.selection.correction_of ||
      (proof.correction && (current?.correction?.stamp!==proof.correction.stamp || !current.correction.stamp)))throw deny();
  if (current?.native_evidence!==proof.native_evidence || current.answer_scope!==proof.answer_scope || current.account!==proof.account ||
      current.destination!==proof.destination || !proof.source_context || Object.keys(proof.source_context).length!==3 ||
      // SQLite snapshots sort object keys. Bind the exact three native
      // values rather than their process-specific JSON insertion order.
      ['course','assignment','student'].some(k=>!current.source_context[k] || current.source_context[k]!==proof.source_context[k]) ||
      await nativeReviewStamp(page)!==proof.document || await session(context,page)!==proof.account)throw deny();
  return true;
}

async function nativeReviewStamp(tab,diagnosis={}) {
  // Read the native grading form and the real submission slots, independently
  // of the score inputs that setFields will legitimately change.
  const value=await tab.evaluate(()=>{
    const qs=new URL(location.href).searchParams;
    const reject=reason=>({reason});
    const answers=[...qs].filter(([k])=>/^(?:workanswerid|answerid)$/i.test(k));
    if (answers.length!==1 || !/^[1-9]\d{0,19}$/.test(answers[0][1]))return reject('ANSWER_KEY');
    if (document.querySelector('input[type=password]'))return reject('LOGIN_FORM');
    const fields=[...document.querySelectorAll('input[type=hidden]')].filter(n=>!n.closest('.questionLi,.TiMu,.singleQuesId,.question-item,.mark_item,.mark_item1,[role=article],.mark_answer,textarea,pre,code,[contenteditable]'));
    const equal=(keys,id,required=true)=>{
      const slots=fields.filter(n=>keys.includes(n.name)||keys.includes(n.id));
      return (!required || slots.length>0) && slots.every(n=>n.value===id);
    };
    if (!equal(['courseId','courseid'],qs.get('courseid')))return reject('COURSE');
    if (!equal(['clazzid','clazzId','classId','selectClassid'],qs.get('clazzid')))return reject('CLASS');
    if (!equal(['workId','workid'],qs.get('workid'),false))return reject('WORK');
    if (!equal(['workanswerid','workAnswerId','workAnswerid','answerId','answerid'],answers[0][1],false))return reject('ANSWER');
    const items=[...document.querySelectorAll('.mark_item,.mark_item1')].filter(n=>n.querySelector('.mark_name') &&
      n.querySelectorAll('.mark_answer').length===1);
    if(!items.length || items.length>120 || items.length!==document.querySelectorAll('.mark_answer').length)return reject('ITEM_PAIR');
    if(document.querySelectorAll('#form1').length!==1)return reject('FORM_COUNT');
    const form=document.getElementById('form1');
    if (form.tagName!=='FORM'||!form.getAttribute('action'))return reject('FORM_ACTION');
    const action=new URL(form.getAttribute('action'),location.href);
    if (action.origin!==location.origin || action.username || action.password || action.hash)return reject('FORM_SCOPE');
    return {reason:'BOUND',slots:[action.href,items.map(item=>[item.querySelector('.mark_name').textContent.trim(),
      [...item.querySelectorAll('.mark_answer dd,.student-answer,.studentAnswer,.stuAnswer,.myAnswer')].map(r=>[
        r.textContent.trim(),[...r.querySelectorAll('img,.Attach[data]')].map(n=>n.getAttribute('src')||n.getAttribute('data'))])])]};
  });
  diagnosis.native_stamp=value?.reason||'EVALUATION';
  return value?.slots && hash(value.slots);
}

// A network witness for the one normal, already-authorized teacher navigation.
// Neither a new request nor a second copy of the document is made. This is
// diagnostic only: two observations cannot prove continuous noninterference.
async function watchGradeAssets(cdp,target,declared){
  let step='DECLARE',reason=null,signal=null;
  const unresolved=()=>({state:'UNPROVEN',scope:'TWO_CHECKPOINTS_ONLY',cause:reason||step});
  const channels=['modifyBlank','modify_blank','updateObjectiveScore','update_objective_score'];
  const assets=new Map(),requests=new Map(),scripts=new Map(),worlds=new Map();
  const origin=new URL(target).origin;
  let loader=null,world=null,invalid=false,budget=3000000,first,open=true;
  let runtime=false,debuggerStarted=false,shutdown;
  // Only fixed literals from this observer. Never propagate CDP error text.
  const deny=(cause=step)=>{invalid=true;reason??=cause;signal?.();};
  const listen=(event,fn)=>cdp.on(event,data=>{if(open)try{fn(data);}catch{deny('PROTOCOL');}});
  const append=(asset,encoded)=>{
    if(!encoded || invalid)return;
    if(typeof encoded!=='string' || encoded.length>1400000)return deny('STREAM_LIMIT');
    const bytes=Buffer.from(encoded,'base64');
    if(bytes.toString('base64')!==encoded || bytes.length>budget || asset.size+bytes.length>1000000)return deny('STREAM_LIMIT');
    budget-=bytes.length;asset.size+=bytes.length;
    return bytes;
  };
  const observe=async()=>{
    if(invalid || !loader || !world || !assets.size || !declared.size || declared.size!==assets.size)return null;
    step='FRAME';
    const {frameTree}=await cdp.send('Page.getFrameTree');
    if(frameTree.frame.id!==root || frameTree.frame.loaderId!==loader || frameTree.frame.url!==target ||
       frameTree.childFrames?.length || !worlds.has(world))return null;
    for(const item of assets.values()){
      step='SCRIPT_MAPPING';
      if(!item.done||!item.response||!item.streaming||!item.script||item.world!==world)return null;
      step='STREAM_BYTES';
      await item.streaming;
      if(invalid||!open||!item.size||item.size!==item.received)return null;
      const bytes=Buffer.concat([item.start,...item.pieces].filter(Boolean));
      step='SCRIPT_BYTES';
      const {scriptSource}=await cdp.send('Debugger.getScriptSource',{scriptId:item.script});
      if(!scriptSource || scriptSource.includes('\uFFFD') || !Buffer.from(scriptSource,'utf8').equals(bytes))return null;
      item.source=scriptSource;
    }
    // Keep a handle to the native intrinsic. An accessor, proxy or JS
    // replacement of the descriptor reader is not a trusted reader.
    step='INTRINSIC';
    const handle=expression=>cdp.send('Runtime.evaluate',{uniqueContextId:worlds.get(world),expression,
      throwOnSideEffect:true,disableBreaks:true,returnByValue:false,generatePreview:false,
      silent:true,objectGroup:'native-grade-snapshot'});
    const receiver=await handle('this'),reader=await handle('Object.getOwnPropertyDescriptor');
    if(receiver.exceptionDetails || reader.exceptionDetails || !receiver.result?.objectId ||
       !reader.result?.objectId || reader.result.type!=='function' || reader.result.subtype ||
       reader.result.description!=='function getOwnPropertyDescriptor() { [native code] }')return null;
    const builtin=await cdp.send('Runtime.getProperties',{objectId:reader.result.objectId,ownProperties:true,generatePreview:false});
    if(builtin.exceptionDetails || !builtin.internalProperties ||
       builtin.internalProperties.some(e=>/FunctionLocation|BoundTarget|ProxyTarget|TargetFunction/.test(e.name)))return null;
    const bindings=[];
    for(const name of channels){
      step='DESCRIPTOR';
      // The only application object passed to this intrinsic is the top
      // window. Inspect the returned descriptor itself, never invoke a getter.
      const info=await cdp.send('Runtime.callFunctionOn',{objectId:reader.result.objectId,
        functionDeclaration:'function(win,key){return this(win,key)}',
        arguments:[{objectId:receiver.result.objectId},{value:name}],throwOnSideEffect:true,
        returnByValue:false,generatePreview:false,silent:true,objectGroup:'native-grade-snapshot'});
      if(info.exceptionDetails)return null;
      if(info.result?.type==='undefined'){bindings.push(null);continue;}
      if(info.result?.type!=='object' || !info.result.objectId || info.result.subtype)return null;
      const descriptor=await cdp.send('Runtime.getProperties',{objectId:info.result.objectId,ownProperties:true,generatePreview:false});
      if(descriptor.exceptionDetails || descriptor.result.some(p=>p.get||p.set||p.name==='get'||p.name==='set'))return null;
      const fn=descriptor.result.find(p=>p.name==='value' && p.isOwn)?.value;
      if(fn?.type!=='function'||!fn.objectId || fn.subtype)return null;
      step='LOCATION';
      const meta=await cdp.send('Runtime.getProperties',{objectId:fn.objectId,ownProperties:true,generatePreview:false});
      const pos=meta.internalProperties?.filter(e=>e.name==='[[FunctionLocation]]');
      if(meta.exceptionDetails || pos?.length!==1 || meta.internalProperties.some(e=>/BoundTarget|ProxyTarget|TargetFunction/.test(e.name)))return null;
      const loc=pos[0].value?.value,asset=scripts.get(loc?.scriptId);
      if(!asset || asset.world!==world || !asset.done || !asset.response || !asset.streaming)return null;
      // A simple named declaration at the actual function location only.
      // An extra named reference, alias, direct assignment, bound
      // function or mismatched definition location remains unproven.
      step='DECLARATION_SHAPE';
      const {lineNumber:line,columnNumber:col}=loc;
      if(!Number.isSafeInteger(line)||!Number.isSafeInteger(col)||line<0||col<0)return null;
      const row=asset.source.split(/\r\n?|\n|\u2028|\u2029/)[line];
      if(!row || col>row.length || !new RegExp('(?:^|[;}]|\\s)function\\s+'+name+'\\s*$').test(row.slice(0,col)) ||
         row[col]!=='(')return null;
      bindings.push({fn:fn.objectId,asset,script:loc.scriptId,line,col});
    }
    // One implementation per family; never silently choose an alias.
    if((bindings[0] && bindings[1]) || (bindings[2] && bindings[3])){
      step='ALIAS_AMBIGUOUS';return null;
    }
    step='FAMILY_MISSING';
    if(!(bindings[0] || bindings[1]) || !(bindings[2] || bindings[3]))return null;
    step='NAME_REFERENCES';
    for(const [i,name] of channels.entries()){
      const defs=new RegExp('\\b'+name+'\\b','g');
      if([...assets.values()].reduce((n,a)=>n+(a.source.match(defs)||[]).length,0)!==Number(!!bindings[i]))return null;
    }
    if(!invalid)step='IDENTITY';
    return invalid?null:bindings;
  };
  let root;
  try{
    root=(await cdp.send('Page.getFrameTree')).frameTree.frame.id;
    listen('Network.requestWillBeSent',e=>{
      if(e.type==='Document' && (e.request.url===target || e.frameId===root)){
        if(loader || e.frameId!==root || !e.loaderId || e.redirectResponse || e.request.url!==target || e.request.method!=='GET' || e.request.hasPostData || e.request.postData)return deny('DOCUMENT_LOADER');
        loader=e.loaderId;return;
      }
      if(e.type!=='Script' && !declared.has(e.request.url) && !requests.has(e.requestId))return;
      const href=e.request.url;
      if(!loader || e.loaderId!==loader || e.frameId!==root)return deny('SCRIPT_LOADER');
      if(!declared.has(href) || e.type!=='Script' ||
         e.request.method!=='GET' || e.request.hasPostData || e.request.postData || e.redirectResponse ||
         e.initiator?.type!=='parser' || e.initiator.url!==target || !e.requestId ||
         reviewAssetPolicy(href,'script',origin)!=='permitted' || assets.has(href) || requests.has(e.requestId))return deny('SCRIPT_REQUEST');
      const asset={pieces:[],size:0,received:0,world:null,done:false,response:false};
      assets.set(href,asset);requests.set(e.requestId,asset);
      asset.streaming=cdp.send('Network.streamResourceContent',{requestId:e.requestId}).then(r=>{
        if(open)asset.start=append(asset,r.bufferedData);
        return asset.start;
      }).catch(()=>deny('STREAM_UNAVAILABLE'));
    });
    listen('Network.requestServedFromCache',e=>{if(requests.has(e.requestId))deny('CACHE_OR_WORKER');});
    listen('Network.loadingFailed',e=>{if(requests.has(e.requestId))deny('LOAD_FAILED');});
    listen('Network.responseReceived',e=>{
      const asset=requests.get(e.requestId);
      if(!asset)return;
      const r=e.response;
      if(r.fromDiskCache || r.fromPrefetchCache || r.fromServiceWorker || r.serviceWorkerResponseSource || r.fromEarlyHints)return deny('CACHE_OR_WORKER');
      if(e.frameId!==root || e.loaderId!==loader || e.type!=='Script' || asset.response || assets.get(r.url)!==asset ||
         !reviewAssetResponse('script',{method:'GET'},r.status,Object.entries(r.headers).map(([name,value])=>({name,value}))))return deny('SCRIPT_RESPONSE');
      asset.response=true;
    });
    listen('Network.dataReceived',e=>{
      const asset=requests.get(e.requestId);
      if(!asset)return;
      if(asset.done || !Number.isSafeInteger(e.dataLength) || e.dataLength<0 || (asset.received+=e.dataLength)>1000000)return deny('STREAM_LIMIT');
      if(e.data && asset.pieces.length<1600)asset.pieces.push(append(asset,e.data));
      else if(e.data)deny('STREAM_LIMIT');
    });
    listen('Network.loadingFinished',e=>{
      const asset=requests.get(e.requestId);
      if(!asset)return;
      if(asset.done || !asset.response)return deny('LOAD_ORDER');
      asset.done=true;
      if(signal && [...assets.values()].every(a=>a.done))signal();
    });
    listen('Runtime.executionContextCreated',({context:c})=>{
      if(!c.auxData?.isDefault || c.auxData.frameId!==root || c.origin!==origin)return;
      if(world!==null || !c.id || !c.uniqueId)return deny('WORLD');
      world=c.id;worlds.set(world,c.uniqueId);
    });
    listen('Runtime.executionContextDestroyed',e=>{if(world && e.executionContextId===world)deny('WORLD');});
    listen('Runtime.executionContextsCleared',()=>{if(world)deny('WORLD');});
    listen('Debugger.scriptFailedToParse',()=>deny('SCRIPT_PARSE'));
    listen('Debugger.scriptParsed',e=>{
      if(!e.url || e.url===target)return;
      const asset=assets.get(e.url);
      if(!asset || asset.script || !e.scriptId || scripts.has(e.scriptId) || e.isModule || e.hasSourceURL ||
         e.startLine!==0 || e.startColumn!==0 || e.executionContextId!==world)return deny('SCRIPT_MAPPING');
      asset.script=e.scriptId;asset.world=e.executionContextId;scripts.set(e.scriptId,asset);
    });
    return {
      async first(){
        try{
          // Enable readback only after the normal document and its browser
          // policy were accepted. This requests no source from the provider.
          if(!open || invalid || !assets.size || assets.size!==declared.size)return;
          // An async script may finish just after DOMContentLoaded. Wait
          // only for already observed, approved responses. Never re-fetch,
          // infer end-of-stream or wait outside the existing first deadline.
          const pending=[...assets.values()].filter(a=>!a.done);
          if(pending.length){
            step='STREAM_END';
            if(pending.some(a=>!a.response))return;
            await new Promise(resolve=>{
              const timer=setTimeout(resolve,160);
              signal=()=>{clearTimeout(timer);resolve();};
            });
            signal=null;
            if(!open || invalid || pending.some(a=>!a.done))return;
          }
          step='NO_PAUSE_POLICY';
          // The only target is our newly-created page. Set the no-pause
          // policy BEFORE enabling the debugger; unsupported => no debugger.
          await cdp.send('Debugger.setSkipAllPauses',{skip:true});
          if(!open || invalid)return;
          step='WORLD';runtime=true;
          await cdp.send('Runtime.enable');
          if(!open || invalid)return;
          step='DEBUGGER';debuggerStarted=true;
          await cdp.send('Debugger.enable',{maxScriptsCacheSize:4000000});
          if(!open || invalid)return;
          first=await observe();
        }catch{deny();}
      },
      async last(){
        try{
          if(!first || invalid || !open)return unresolved();
          const again=await observe();
          if(!again || invalid)return unresolved();
          for(const [i,a] of first.entries()){
            const b=again[i];
            if(!a && !b)continue;
            if(!a || !b || a.script!==b.script || a.line!==b.line || a.col!==b.col)return unresolved();
            const same=await cdp.send('Runtime.callFunctionOn',{objectId:a.fn,
              functionDeclaration:'function(other){return this===other}',arguments:[{objectId:b.fn}],
              returnByValue:true,throwOnSideEffect:true,silent:true});
            if(same.exceptionDetails || same.result?.value!==true)return unresolved();
          }
          return invalid||!open?unresolved():{state:'SNAPSHOT_MATCH',scope:'TWO_CHECKPOINTS_ONLY'};
        }catch{return unresolved();}
      },
      close(){
        if(shutdown)return shutdown;
        open=false;signal?.();
        for(const item of assets.values()){
          item.pieces.length=0;item.start=null;item.source=null;
        }
        assets.clear();requests.clear();scripts.clear();worlds.clear();
        first=null;
        // The owning navigation always detaches this exact session before
        // handing over the page, or closes its own rejected page on error.
        const cleanup=[];
        if(debuggerStarted)cleanup.push(cdp.send('Debugger.disable'));
        if(runtime)cleanup.push(cdp.send('Runtime.disable'));
        shutdown=Promise.allSettled(cleanup).then(results=>results.every(r=>r.status==='fulfilled'));
        return shutdown;
      }
    };
  }catch{return null;}
}

async function openNativeAnswer(context,bound,identity,args,guard) {
  const {target,scope,proof,verifyDocument}=bound;
  let phase='BOUND',decision='UNKNOWN',continued=false,fixed=null,live=null;
  const mismatch=()=>new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Native teacher controls or answer binding unavailable');
  if (!proof || !target || !verifyDocument)throw mismatch();
  // Inspect the sole original top-level navigation while the platform's
  // real response is paused. Continue this response only after inert
  // verification. Neither HTML replay nor a synthetic grading form qualifies.
  const grading=args.view==='review_native_grade';
  const tab=await context.newPage();
  let kept=false,served=false,navigationFailure=null,witness=null;
  const declared=new Set();
  const unavailable=cause=>({state:'UNPROVEN',scope:'TWO_CHECKPOINTS_ONLY',cause});
  let provenance=unavailable('ATTACH'),firstTimedOut=false;
  try {
    await guard();
    const base=new URL(target).origin,assets=new Set();
    const cdp=await context.newCDPSession(tab);
    await cdp.send('Network.enable');
    await cdp.send('Network.setBypassServiceWorker',{bypass:true});
    await cdp.send('Network.setCacheDisabled',{cacheDisabled:true});
    if(grading)witness=await bounded(watchGradeAssets(cdp,target,declared),900,'BROWSER_TIMEOUT').catch(()=>null);
    let evidenceReady=null,approvedDoc=false,seenResponse=0;
    // Static inspection stays inert after disconnect. Grading is a separate
    // teacher-only view restricted to the provider's declared dependencies.
    const hashes=[];
    let writeDestination=null;
    const makeRules=()=>!grading?"sandbox allow-same-origin; default-src 'none'; base-uri 'none'; object-src 'none'; frame-src 'none'; worker-src 'none'; "+
      "script-src 'none'; style-src 'self' 'unsafe-inline'; connect-src 'none'; form-action 'none'; frame-ancestors 'none'":
      "default-src 'none'; base-uri 'none'; object-src 'none'; frame-src 'none'; worker-src 'none'; "+
      "script-src 'unsafe-hashes' "+hashes.join(' ')+' '+[...assets].filter(x=>new URL(x).pathname.endsWith('.js')).map(x=>x.split('?')[0]).join(' ')+
      "; style-src 'self' 'unsafe-inline'; connect-src "+writeDestination+"; form-action "+writeDestination+"; frame-ancestors 'none'";
    // Read Chromium's effective document headers. Playwright also receives
    // ExtraInfo for the unmodified server reply, whose CSP can differ.
    let browserPolicy=false;
    cdp.on('Network.responseReceived',({type,response})=>{
      if(type!=='Document' || response.url!==target || response.status!==200 || !approvedDoc)return;
      browserPolicy=Object.entries(response.headers).some(([key,value])=>
        key.toLowerCase()==='content-security-policy' && value.split(/[,\r\n]+/).some(p=>p.trim()===makeRules()));
    });
    cdp.on('Fetch.requestPaused',async event=>{
      const {requestId,responseHeaders:headers=[],responseStatusCode:code}=event;
      const deny=async()=>{
        navigationFailure='PROVIDER_RESPONSE_DENIED';
        await cdp.send('Fetch.failRequest',{requestId,errorReason:'BlockedByClient'}).catch(()=>{});
      };
      try {
        const ct=headers.filter(h=>h.name.toLowerCase()==='content-type');
        if (++seenResponse!==1 || !served || code!==200 || event.request.url!==target ||
          event.request.method!=='GET' || event.resourceType!=='Document' || ct.length!==1 ||
          !/^text\/html(?:\s*;|$)/i.test(ct[0].value) || headers.some(h=>/^(?:refresh|location|content-disposition)$/i.test(h.name) ||
          /^content-length$/i.test(h.name) && (!/^\d{1,8}$/.test(h.value) || Number(h.value)>2500000)))return await deny();
        phase='RESPONSE_BODY';
        const result=await cdp.send('Fetch.getResponseBody',{requestId});
        const markup=result.base64Encoded?Buffer.from(result.body,'base64').toString('utf8'):result.body;
        if(!markup || markup.length>2500000 || /\uFFFD/.test(markup) || !/^\s*</.test(markup))return await deny();
        phase='AUTHENTICATED_BODY';
        const verified=await verifyDocument(markup);
        if(verified?.exam)fixed=verified.exam.teacher_layout;
        decision=verified?.exam?.proof||'REJECTED';
        if(!verified?.exam?.course || !verified.exam.clazz || !verified.exam.answer_key_match || !verified.exam.paired_all ||
           !verified.fingerprint || verified.target!==target) return await deny();
        phase="DOC_VERIFIED";
        const approved=verified.official;
        if(grading){
          writeDestination=verified.submissionPath;
          fixed.form_same_origin=Number(!!writeDestination);
          if(!writeDestination){phase='NATIVE_FORM_SCOPE';return await deny();}
          if(!verified.gradeCallbacks?.length){phase='PROVIDER_CALLBACKS';return await deny();}
          const authorized=verified.gradeCallbacks.concat(verified.declaration?[verified.declaration]:[]);
          for(const source of authorized)hashes.push("'sha256-"+crypto.createHash('sha256').update(source).digest('base64')+"'");
        }
        if(!approved) return await deny();
        for(const [href,kind] of approved)if((kind==='stylesheet'||grading) && reviewAssetPolicy(href,kind,base)==='permitted')assets.add(href);
        if(grading)for(const [href,kind] of approved){
          if(kind!=='script' || !assets.has(href))continue;
          if(declared.has(href)){witness?.close();witness=null;provenance=unavailable('DUPLICATE_DECLARATION');break;}
          declared.add(href);
        }
        evidenceReady=verified;
        if(grading)fixed.declared_scripts=[...assets].filter(href=>new URL(href).pathname.endsWith('.js')).length;
        phase="LIST_READBACK";
        await guard();
        const extra=[{name:'Content-Security-Policy',value:makeRules()},{name:'Cache-Control',value:'no-store'},
          {name:'Referrer-Policy',value:'no-referrer'}];
        // Preserve provider bytes, origin, page controls and existing CSP.
        // The only header change adds stricter launch restrictions.
        phase="PROVIDER_RESPONSE";
        approvedDoc=true;
        await cdp.send('Fetch.continueResponse',{requestId,responseCode:code,
          responsePhrase:event.responseStatusText || 'OK',responseHeaders:headers.concat(extra)});
        continued=true;
      }catch{await deny();}
    });
    await cdp.send('Fetch.enable',{patterns:[{urlPattern:target.split('?')[0]+'*',resourceType:'Document',requestStage:'Response'}]});
    const admit=async route=>{
      const req=route.request();
      if(!served && req.frame()===tab.mainFrame() && req.method()==='GET' && !req.postData() &&
         req.url()===target && !req.redirectedFrom() && req.isNavigationRequest()){
        served=true;
        return route.fallback();
      }
      if(approvedDoc && req.method()==='GET' && !req.postData() && !req.redirectedFrom() &&
        req.frame()===tab.mainFrame() && !req.isNavigationRequest() && assets.has(req.url()) &&
        reviewAssetPolicy(req.url(),req.resourceType(),base)==='permitted')return route.fallback();
      // A rejected nested document cannot replace the main-frame answer.
      // Missing frame provenance still fails closed.
      if(req.method()!=='GET')navigationFailure='PROVIDER_NON_GET';
      if(req.isNavigationRequest()){
        try { if(req.frame()===tab.mainFrame())navigationFailure='PROVIDER_TOP_NAV'; }
        catch {navigationFailure='PROVIDER_FRAME_UNKNOWN';}
      }
      return route.abort();
    };
    await tab.route('**/*',admit);
    phase='REQUEST';
    const response=await tab.goto(target,{referer:scope,waitUntil:'domcontentloaded',timeout:13500});
    phase='PROVIDER_RESPONSE_STATUS';
    if(!served || !approvedDoc || !evidenceReady || !response?.ok())throw mismatch();
    if(navigationFailure){phase=navigationFailure;throw mismatch();}
    phase='PROVIDER_TAB_CHANGED';
    if(tab.url()!==target)throw mismatch();
    phase='PROVIDER_WIRE_CHANGED';
    if(response.url()!==target)throw mismatch();
    phase='PROVIDER_POLICY';
    if(!browserPolicy)throw mismatch();
    phase='PROVIDER_ACCOUNT';
    if(await session(context,tab)!==identity)throw mismatch();
    phase='PROVIDER_SOURCE';
    await guard();
    phase='LIVE_DOCUMENT';
    const stamp=await nativeReviewStamp(tab,fixed).catch(()=>{fixed.native_stamp='EVALUATION';return null;});
    const shape=await tab.evaluate(()=>({forms:document.querySelectorAll('form').length,
      items:document.querySelectorAll('.mark_item,.mark_item1').length,answers:document.querySelectorAll('.mark_answer').length,
      submit:Number(!!document.querySelector('[onclick*="markAction"]')),password:Number(!!document.querySelector('input[type=password]'))}));
    if(shape.password || !shape.items || shape.answers!==evidenceReady.exam.mark_answer)throw mismatch();
    live=shape;
    if(witness && stamp)await bounded(witness.first(),1400,'BROWSER_TIMEOUT').catch(()=>{
      provenance=unavailable('FIRST_TIMEOUT');firstTimedOut=true;void witness.close();
    });
    phase='PLATFORM_CONTROLS';
    const evidence=await inspect(tab,context,'teacher');
    const doc=evidence.frames[0];
    const submit=doc?.actions.filter(el=>el.native?.handler==='markAction' && el.native.mode===1 && el.kind==='grade');
    if (evidence.session!==identity || evidence.url!==target || !doc)throw mismatch();
    const controls=doc.controls.filter(c=>c.purpose==='score');
    await guard();
    if(navigationFailure){phase=navigationFailure;throw mismatch();}
    if (tab.url()!==target || await session(context,tab)!==identity)throw mismatch();
    const page_id=evidence.page_id;
    if(witness){
      if(!firstTimedOut)provenance=await bounded(witness.last(),1400,'BROWSER_TIMEOUT').catch(()=>unavailable('LAST_TIMEOUT'));
      if(!await bounded(witness.close(),600,'BROWSER_TIMEOUT').catch(()=>false))provenance=unavailable('DETACH');
    }
    await cdp.send('Fetch.disable');
    await cdp.detach();
    if(grading){
      phase='LIVE_FUNCTION';
      if (!stamp){phase='STAMP_'+(fixed.native_stamp||'EMPTY');throw mismatch();}
      if(submit.length!==1){phase='STAY_ACTION';throw mismatch();}
      if(!controls.some(c=>c.writable)){phase='SCORE_FIELDS';throw mismatch();}
      const visibleHandlers=await tab.evaluate(()=>({
        submit_callback:Number(typeof window.markAction==='function'),
        item_callback:Number(typeof window.markScoreItem==='function'),
        grade_click:[...document.querySelectorAll('button,a,input[type=button]')].filter(n=>
          /^\s*(?:return\s+)?markAction\s*\(\s*1\s*\)\s*;?\s*$/.test(n.getAttribute('onclick')||'') &&
          !!n.getClientRects().length && typeof n.onclick==='function').length,
        item_events:[...document.querySelectorAll('.mark_answer_score .questionScore')].filter(el=>typeof el.onblur==='function').length,
        question_fields:document.querySelectorAll('.mark_answer_score .questionScore').length,
        dependencies:Number(typeof window.jQuery==='function'),
      }));
      Object.assign(fixed,visibleHandlers);
      if(!visibleHandlers.submit_callback || visibleHandlers.grade_click!==1)throw mismatch();
      if(visibleHandlers.question_fields && (!visibleHandlers.item_callback ||
          visibleHandlers.item_events!==visibleHandlers.question_fields)){phase='SCORE_CALLBACK';throw mismatch();}
      await guard();
      if (navigationFailure || tab.url()!==target || await session(context,tab)!==identity || await nativeReviewStamp(tab)!==stamp)throw mismatch();
      if(proof.correction){
        phase='CORRECTION_DOCUMENT';
        Object.assign(proof.correction,await correctionDocument(tab,proof.correction,false,fixed));
      }
      await tab.evaluate(()=>{window.name='teacher-live-native-grade';});
      kept=true;
      return {page_id,inspect_required:true,prepared:false,submitted:false,control_count:doc.controls.length,
        grade_capability:{...visibleHandlers,scripts:fixed.declared_scripts,inline_handler:fixed.inline_handler,source_rechecked:true,callback_provenance:provenance},
        official_action_count:submit.length,source_binding:{...proof,page_id,document:stamp,material_digest:evidenceReady.fingerprint,
          ...(evidenceReady.reviewBinding?{review_binding:evidenceReady.reviewBinding}:{})}};
    }
    await tab.evaluate(()=>{window.name='teacher-static-native-read';});
    kept=true;
    return {page_id,review_read_only:true,write_enabled:false,prepared:false,submitted:false,
      scope_confirmed:true,session_confirmed:true,read_get:1,tab_closed:false,material_digest:evidenceReady.fingerprint,
      control_count:doc.controls.length,score_fields:controls.length,score_maxima:controls.filter(c=>c.max).length,
      native_form_bound:Number(!!stamp),official_action_count:submit.length,
      shape:{...evidenceReady.exam.teacher_layout},source:'ORIGINAL_NATIVE_GET'};
  } catch(error) {
    if (error?.code==='SESSION_UID_CONFLICT')throw error;
    if (!tab.isClosed())await tab.close({runBeforeUnload:false}).catch(()=>{});
    if (!tab.isClosed()) throw mismatch();
    await guard();
    return {review_read_only:true,write_enabled:false,prepared:false,submitted:false,verified:false,
      control_probe:{phase,decision,read_get:Number(served),continued:Number(continued),closed:Number(tab.isClosed()),response_verified:Number(!!fixed),
        ...(fixed?{shape:fixed}:{}),...(live?{rendered:live}:{})}};
  } finally {
    witness?.close();
    if(!kept)await tab.close({runBeforeUnload:false}).catch(()=>{});
  }
}
function reviewSelectionRefusal(step) {
  const error=new BridgeError('ASSIGNMENT_SELECTION_REQUIRED','Verify the native assignment list selection');
  error.selection_stage=step;
  return error;
}
// The shell is still blank here. A late setup acknowledgement must never
// resume the navigation, so bound individual awaits, not the whole reader.
function rosterSetup(enabled,budget=20000) {
  const deadline=performance.now()+budget;
  return async (phase,start)=>{
    if(!enabled)return start();
    rosterStage(phase);
    const remaining=Math.ceil(deadline-performance.now());
    try {
      if(remaining<=0)throw new BridgeError('ROSTER_SETUP_TIMEOUT','Isolated roster setup exceeded its limit');
      return await bounded(start(),Math.min(12000,remaining),'ROSTER_SETUP_TIMEOUT');
    } catch(error) {
      if(error instanceof BridgeError && error.code==='ROSTER_SETUP_TIMEOUT')error.setup_phase=phase;
      throw error;
    }
  };
}

function reviewSandboxPolicy(origin,rosterOnly=false) {
  return "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline' "+origin+
    "; style-src 'unsafe-inline' "+origin+"; connect-src "+(rosterOnly?"'none'":origin)+"; form-action 'none'; base-uri 'none'; frame-src 'none'; worker-src 'none'";
}

// Playwright installs its first socket route through a context-wide binding,
// including unrelated tabs. Use this blank shell's CDP session only. The
// replayed document's enforced connect-src 'none' also covers early or
// delayed child worlds even when they expose native socket constructors.
async function installRosterSocketGuard(cdp) {
  await cdp.send('Page.enable');
  const {identifier}=await cdp.send('Page.addScriptToEvaluateOnNewDocument',{
    source:`(()=>{for (const key of ['WebSocket','WebSocketStream','webkitWebSocket','MozWebSocket'])
      Object.defineProperty(globalThis,key,{value:undefined,writable:false,configurable:false});})();`
  });
  if (typeof identifier!=='string' || !identifier)
    throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','The isolated socket guard was not installed');
}

// A provider may schedule the initial list XHR after the shell's minimum
// settle period. Observe for up to 1.8s plus a final 100ms denial drain.
// This helper never issues a request and cannot authorize any transport.
async function observeRosterStart(tab,gate,stopped) {
  if (!gate || stopped() || gate.attempts || gate.route_seen || gate.gate!=='UNOBSERVED') return;
  // Preserve the original quiet interval. Only idle, explicit roster-only
  // calls enter this bounded grace period. Never replay an attempted GET.
  for(let step=0;step<18;step++){
    await tab.waitForTimeout(100);
    if(stopped())return;
    if(gate.attempts || gate.route_seen || gate.gate!=='UNOBSERVED'){
      // Allow the corresponding abort/denial event to reach the other observer.
      await tab.waitForTimeout(100);
      return;
    }
  }
}


async function readNativeReview(page,list,args,mode,landing=null,proofOnly=false) {
  rosterStage('CLASS_BIND');
  const matches=list.candidates.filter(row=>row.assignment_id===args.assignment_id);
  if (matches.length!==1) throw reviewSelectionRefusal('ROW');
  if (matches[0].title!==args.assignment_title) throw reviewSelectionRefusal('TITLE');
  if (matches[0].classes.length!==1 || matches[0].classes[0]!==args.class_name) throw reviewSelectionRefusal('LABEL');
  if (!list.summary.current_page) throw reviewSelectionRefusal('PAGER');
  if (mode!=='background') throw new BridgeError('ASSIGNMENT_BACKGROUND_REQUIRED','Use a background review tab');
  const nativeSource=matches[0],context=page.context();
  const nativeTab=['review_native_answer','review_native_grade'].includes(args.view);
  const roster=nativeTab || args.view==='review_roster_readonly';
  const rosterPage=args.roster_page||1;
  // The selected list row may already carry a positive class. Use only
  // its own declared link when the uniquely active list filter agrees.
  // Never pass through a blocked class-switch request on that page.
  const selectedSource=!landing && roster && nativeSource.key[1]!=='0';
  if (selectedSource) {
    const params=list.source.searchParams;
    const menu=await list.frame.evaluate(assignmentClassMenu,{group:args.class_name,phase:'readback'});
    if (menu.header!=='TARGET') throw reviewSelectionRefusal(
      menu.header==='UNKNOWN'?'HEADER_MISSING':menu.header==='CONFLICT'?'HEADER_CONFLICT':'HEADER_LABEL');
    if (params.getAll('selectClassid').length!==1 || params.get('selectClassid')!==nativeSource.key[1]) {
      throw reviewSelectionRefusal('FILTER');
    }
    landing=nativeSource.href;
  }
  const row=landing ? {...nativeSource,href:landing} : nativeSource;
  const optionOnly=!landing && (roster || args.view==='review_class_option_readonly');
  const classOnly=optionOnly || args.view==='review_class_readonly';
  const dynamic=classOnly || roster || args.view==='review_dynamic_readonly';
  const origin=list.source.origin,traffic=reviewTraffic(row.href);
  let bootstrap=null,filterProbe=null;
  const shellScope=new URL(page.url()).searchParams;
  const compactSelected=selectedSource && compactClassList(list.source.searchParams);
  if (dynamic) {
    if (!selectedSource && row.key[1]!=='0') throw reviewSelectionRefusal('SOURCE');
    if (!list.identity || list.frame.isDetached()) throw reviewSelectionRefusal('ACCOUNT');
    const outer=shellScope.get('clazzid'),frame=list.source.searchParams;
    if (shellScope.getAll('clazzid').length!==1 || !/^[1-9]\d{0,19}$/.test(outer||'')) {
      throw reviewSelectionRefusal('SHELL_SCOPE');
    }
    // The native pager can restore the all-classes frame (literal zero)
    // while retaining the positive filter. Only the direct, selected
    // roster link above binds that filter to the unique row and class.
    const allClasses=selectedSource && frame.get('clazzid')==='0';
    if (!compactSelected && (frame.getAll('clazzid').length!==1 || (!allClasses && outer!==frame.get('clazzid')))) {
      throw reviewSelectionRefusal('FRAME_SCOPE');
    }
  }
  const bound=async(check=(_phase,read)=>read())=>{
    const current=await check('SHELL_BIND_LIST',()=>checkedList(page,args));
    const native=current.candidates.filter(item=>item.assignment_id===args.assignment_id);
    const course=await check('SHELL_BIND_COURSE',()=>page.evaluate(label=>document.title.trim()===label ||
      (document.body?.innerText||'').split(/\r?\n/).some(line=>line.trim()===label),args.course_name));
    const active=!selectedSource || (await check('SHELL_BIND_CLASS',()=>
      current.frame.evaluate(assignmentClassMenu,{group:args.class_name,phase:'readback'}))).header==='TARGET';
    if (!course || !active || current.identity!==list.identity || native.length!==1 || native[0].href!==nativeSource.href) {
      throw new BridgeError('ASSIGNMENT_LIST_CHANGED','Course shell or native review row changed');
    }
  };
  await bound();
  rosterStage('SHELL_NEW');
  const tab=await context.newPage();
  let sent=false,denied=false,received=false,shellEvidence,frozen=false,reviewWorld,optionEvidence,sourceBody;
  const candidateScripts=[];
  let scriptBudget=3000000;
  let stage='SETUP',blockedStage=null,failed=null,transition=null;
  let captureGate='TAKE',captureStop='PRECHECK';
  const probe={get_allowed:0,document:0,http_class:0,html:0,closed:0,cookie_header:0,policy_seen:0};
  // Only the disposable list shell receives this policy. Native answers
  // and provider grading controls open on a separate, independently gated tab.
  const isolatedRoster=roster && (args.roster_only===true || !!args.read_only_row);
  const sandboxPolicy=reviewSandboxPolicy(origin,isolatedRoster);
  function block(reason) {
    denied=true;
    blockedStage ||= reason;
  }
  try {
    // Ignore service workers and cache. Only the exact native top-level GET
    // and declared static assets may leave this tab. Never follow redirects.
    const setup=rosterSetup(isolatedRoster);
    if(!isolatedRoster)rosterStage('SHELL_ATTACH');
    const cdp=await setup('SHELL_ATTACH',()=>context.newCDPSession(tab));
    let probeFrame='';
    if (dynamic) {
      const {frameTree}=await setup('SHELL_FRAME',()=>cdp.send('Page.getFrameTree'));
      probeFrame=frameTree.frame.id;
    }
    if (roster && landing) {
      bootstrap=rosterRequests(row.href,traffic,probeFrame);
      cdp.on('Network.loadingFailed',bootstrap.failed);
      for (const name of ['requestWillBeSentExtraInfo','responseReceived','responseReceivedExtraInfo','dataReceived','loadingFinished','requestServedFromCache']) {
        cdp.on('Network.'+name,bootstrap.external);
      }
      // Apply this before the provider document. The fixed template
      // includes the native pagination names in that exact order.
      await setup('SHELL_BLOCK_LIST',()=>cdp.send('Network.setBlockedURLs',{urls:[origin+'/mooc2-ans/work/*?*pages=*&size=*']}));
    }
    // A declared URL alone cannot authorize a script-created element, a
    // preload or a URL hidden in a comment. Only the native HTML parser
    // may initiate one matching script/stylesheet request per declaration.
    if (dynamic) cdp.on('Network.requestWillBeSent',event=>{
      if(roster)traffic.observeAsset(event,received,probeFrame);
      if(received && filterProbe)filterProbe.observe(event);
      if (received && bootstrap && !frozen) bootstrap.observe(event);
      traffic.observeParser(event,received,probeFrame);
    });
    // Fetch can hide Set-Cookie even when the network stack received it.
    // Retain only the presence bit, never values or account state.
    if (dynamic) cdp.on('Network.responseReceivedExtraInfo',event=>{
      if (Object.keys(event.headers).some(name=>/^set-cookie2?$/i.test(name))) probe.cookie_header=1;
    });
    await setup('SHELL_NETWORK',()=>cdp.send('Network.enable'));
    await setup('SHELL_BYPASS',()=>cdp.send('Network.setBypassServiceWorker',{bypass:true}));
    await setup('SHELL_CACHE',()=>cdp.send('Network.setCacheDisabled',{cacheDisabled:true}));
    if (!dynamic) await cdp.send('Emulation.setScriptExecutionDisabled',{value:true});
    else {
      cdp.on('Runtime.exceptionThrown',event=>traffic.classifyError(event.exceptionDetails));
      await setup('SHELL_RUNTIME',()=>cdp.send('Runtime.enable'));
      await setup('SHELL_WEBSOCKET',()=>isolatedRoster
        ? installRosterSocketGuard(cdp) : tab.routeWebSocket('**/*',socket=>socket.close()));
      tab.on('pageerror',error=>{
        if (error.name==='SecurityError') traffic.summary.security_error++;
        else traffic.summary.script_error++;
      });
      tab.on('dialog',dialog=>dialog.dismiss().catch(()=>{}));
      tab.on('popup',child=>{block('POPUP');child.close({runBeforeUnload:false}).catch(()=>{});});
    }
    await setup('SHELL_ROUTE',()=>tab.route('**/*',async route=>{
      const r=route.request();
      if (!sent && r.method()==='GET' && r.url()===row.href && r.isNavigationRequest() &&
          r.frame()===tab.mainFrame() && !r.redirectedFrom()) {
        sent=true;
        probe.get_allowed=1;
        stage='RESPONSE';
        return route.fallback();
      }
      if (!frozen && dynamic && received && r.method()==='GET' && !r.isNavigationRequest() &&
          r.frame()===tab.mainFrame() && !r.redirectedFrom() && !traffic.used.has(r.url()) &&
          traffic.declared.get(r.url())===r.resourceType() && await traffic.awaitParser(r.url()) &&
          !frozen && !denied && !traffic.used.has(r.url()) && traffic.parsed.has(r.url()) && tab.url()===row.href) {
        traffic.used.add(r.url());
        return route.fallback();
      }
      const gate=filterProbe||(!frozen&&bootstrap);
      const confirmAbort=gate && received && r.frame()===tab.mainFrame() ? gate.interceptedRequest(r) : null;
      if (dynamic) traffic.blocked(r);
      if (r.isNavigationRequest() && r.frame()===tab.mainFrame()) block('NAVIGATION');
      return route.abort().then(()=>confirmAbort?.());
    }));
    cdp.on('Fetch.requestPaused',async event=>{
      try {
      const {requestId,request,responseStatusCode,responseHeaders=[]}=event;
      if (event.resourceType==='Document' && request.url===row.href && request.method==='GET' && Number.isInteger(responseStatusCode)) {
        probe.document=1;
        probe.http_class=Math.floor(responseStatusCode/100);
      }
      const permit=!received && request.method==='GET' && request.url===row.href && responseStatusCode===200 &&
        responseHeaders.some(h=>/^content-type$/i.test(h.name) && /^text\/html(?:\s*;|$)/i.test(h.value)) &&
        !responseHeaders.some(h=>/^(?:refresh|location|content-disposition)$/i.test(h.name));
      const kind=event.resourceType==='Script' ? 'script' : event.resourceType==='Stylesheet' ? 'stylesheet' : null;
      const asset=!frozen && dynamic && !!kind && traffic.used.has(request.url) && traffic.declared.get(request.url)===kind &&
        reviewAssetResponse(kind,request,responseStatusCode,responseHeaders);
      // Chromium may have processed upstream cookies by this point. Do
      // not replay them, copy their contents or mutate the account cookie jar.
      if (responseHeaders.some(h=>/^set-cookie2?$/i.test(h.name))) probe.cookie_header=1;
      let body;
      if (dynamic && (permit || asset)) {
        if (permit) stage='BODY_READ';
        body=await cdp.send('Fetch.getResponseBody',{requestId});
      }
      if (permit) {
        if (dynamic) {
          const markup=body.base64Encoded?Buffer.from(body.body,'base64').toString('utf8'):body.body;
          traffic.discover(markup);
          if ((optionOnly || landing) && markup.length<=3000000) sourceBody=markup;
        }
        received=true;
        probe.html=1;
        stage='CONTINUE';
      } else if (event.resourceType==='Document') {
        block(probe.http_class===3 ? 'REDIRECT' : responseStatusCode===200 ? 'HTML_POLICY' : 'HTTP_STATUS');
      }
      if (asset) {
        traffic.summary['received_'+kind]++;
        if (kind==='script') {
          traffic.loaded.add(request.url);
          if (bootstrap) bootstrap.declare(request.url,body);
          if ((optionOnly || (roster && landing)) && body?.body && body.body.length<=1000000 && candidateScripts.length<24) {
            const source=body.base64Encoded?Buffer.from(body.body,'base64').toString('utf8'):body.body;
            if (source.length<=700000 && source.length<=scriptBudget) {
              scriptBudget-=source.length;
              candidateScripts.push(source);
            }
          }
        }
      }
      if (dynamic && [301,302,303,307,308].includes(responseStatusCode)) traffic.summary.redirect_blocked++;
      let operation;
      if (dynamic && (permit || asset)) {
        operation=cdp.send('Fetch.fulfillRequest',reviewReplay(requestId,responseHeaders,body,sandboxPolicy));
      } else if (permit) {
        operation=cdp.send('Fetch.continueResponse',{requestId,responseCode:200,responseHeaders:[
          ...responseHeaders.filter(h=>!/^set-cookie$/i.test(h.name)),
          {name:'Content-Security-Policy',value:"sandbox; default-src 'none'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'"},
          {name:'Referrer-Policy',value:'no-referrer'},{name:'Cache-Control',value:'no-store'}]});
      } else {
        operation=cdp.send('Fetch.failRequest',{requestId,errorReason:'BlockedByClient'});
      }
      operation.catch(()=>block('RESPONSE_GATE'));
      } catch {
        block(stage==='BODY_READ' ? 'BODY_READ' : 'RESPONSE_GATE');
        await cdp.send('Fetch.failRequest',{requestId:event.requestId,errorReason:'BlockedByClient'}).catch(()=>{});
      }
    });
    await setup('SHELL_FETCH',()=>cdp.send('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Response'}]}));
    stage='SOURCE';
    await bound(setup);
    rosterStage('SHELL_GET');
    stage='GET_GATE';
    const response=await tab.goto(row.href,{waitUntil:'domcontentloaded',timeout:12000,referer:list.source.href});
    rosterStage('SHELL_DOCUMENT');
    stage='DOCUMENT';
    if (!sent || !received || denied || !response || response.status()!==200 || tab.url()!==row.href) {
      throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Native read could not be confirmed');
    }
    stage='SESSION';
    if (await session(context,tab)!==list.identity) throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Native read could not be confirmed');
    if (dynamic) {
      stage='CSP_HEADER';
      const policies=await response.headerValues('content-security-policy');
      if (!policies.some(value=>value.split(/[,\n]/).some(part=>part.trim()===sandboxPolicy))) {
        throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Isolated response policy was not confirmed');
      }
      probe.policy_seen=1;
      stage='ORIGIN_CHECK';
      const initial={frames:await tab.locator('iframe,frame').count(),
        tables:await tab.locator('table,[role="table"],[role="grid"]').count()};
      await tab.waitForTimeout(1400);
      if (selectedSource && bootstrap && args.view==='review_roster_readonly' &&
          args.roster_only===true && !args.read_only_row && !args.roster_filter && !args.correction_of &&
          traffic.summary.declared_script && !initial.tables) {
        await observeRosterStart(tab,bootstrap.result,()=>denied || frozen || tab.isClosed() || tab.url()!==row.href);
      }
      const checkDestination=()=>{
        if (denied || tab.url()!==row.href) {
          stage='URL_CHANGED';
          throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Isolated review target changed');
        }
      };
      checkDestination();
      // Window.origin is replaceable in the page world. Check the serialized
      // environment origin in a fresh world with no cross-origin privileges.
      const {frame}= (await cdp.send('Page.getFrameTree')).frameTree;
      const {executionContextId}=await cdp.send('Page.createIsolatedWorld',{frameId:frame.id});
      const {result,exceptionDetails}=await cdp.send('Runtime.evaluate',{
        contextId:executionContextId,expression:'window.origin',returnByValue:true,timeout:1500
      });
      checkDestination();
      if (exceptionDetails || result.type!=='string') {
        throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Isolated origin check was unavailable');
      }
      if (result.value!=='null') {
        stage='ORIGIN';
        throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Isolated script origin changed');
      }
      reviewWorld=executionContextId;
      shellEvidence=await reviewShell(cdp,executionContextId,args.class_name,initial);
      checkDestination();
    }
    // Only compare the three observed scopes locally. Neither a matching
    // outer filter nor a matching label may substitute for a bound target ID.
    const scopeValue=(url,name)=>{
      const all=url.searchParams.getAll(name);
      return all.length===1 && /^[1-9]\d{0,19}$/.test(all[0]) ? all[0] : null;
    };
    const outerClass=scopeValue(new URL(page.url()),'clazzid');
    const frameClass=scopeValue(list.source,'clazzid'),filterClass=scopeValue(list.source,'selectClassid');
    const sourceEvidence={single_label:Number(row.classes.length===1),native_bound:Number(row.key[1]!=='0'),
      outer_positive:Number(!!outerClass),frame_positive:Number(!!frameClass),filter_positive:Number(!!filterClass),
      outer_frame_equal:Number(!!outerClass && outerClass===frameClass),
      outer_filter_equal:Number(!!outerClass && outerClass===filterClass),
      frame_filter_equal:Number(!!frameClass && frameClass===filterClass)};
    stage='EVALUATE';
    const facts=await tab.evaluate(({title,course,className,clazzid,outerClass,frameClass,filterClass})=>{
      const text=(document.body?.innerText||'').slice(0,80000);
      const lines=text.split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
      const shown=el=>el.getClientRects().length && getComputedStyle(el).visibility==='visible';
      const selected=[...document.querySelectorAll('select')].filter(shown)
        .flatMap(s=>[...s.selectedOptions]).filter(option=>option.text.trim()===className);
      // Never return raw text, control names, option values, student counts or
      // source markup. Bound the walk and ignore submission tables/answer text.
      const local=el=>!el.closest('table,textarea,[contenteditable="true"],[hidden],[aria-hidden="true"]');
      const selects=[...document.querySelectorAll('select')].filter(local);
      const alternatives=selects.flatMap(s=>[...s.options]).filter(o=>o.text.trim()===className);
      const labelsOnly=[...document.querySelectorAll('a,li,span,div,button,label,em,strong,p,[role="option"]')]
        .slice(0,3000).filter(el=>local(el) && !el.children.length && shown(el) && el.innerText?.trim()===className);
      const positive=o=>/^[1-9]\d{0,19}$/.test(o.value);
      // Compare the existing anchor to this already-bound document in memory.
      // Never click it, run a handler, copy a URL, or promote this evidence
      // into a verified class. Unknown paths and aliases confer no authority.
      const anchors=[...new Set(labelsOnly.map(el=>el.closest('a[href]')).filter(Boolean))];
      const link={matched:anchors.length,unique:0,placeholder:0,handler:0,plain:0,same_origin:0,
        mark_path:0,list_path:0,other_path:0,course_equal:0,account_equal:0,work_equal:0,
        class_positive:0,class_duplicate:0,outer_equal:0,frame_equal:0,filter_equal:0,
        only_class_changed:0,strict_shape:0};
      if (anchors.length===1) {
        link.unique=1;
        const a=anchors[0],raw=a.getAttribute('href')?.trim()||'';
        const inert=!raw || /^[#]|^(?:javascript|data|blob):/i.test(raw);
        link.placeholder=Number(inert);
        link.handler=Number([...a.attributes].some(attr=>/^on/i.test(attr.name)));
        link.plain=Number(!inert && !link.handler && shown(a) && a.innerText.trim()===className &&
          !a.matches('[download],[ping],[aria-disabled="true"],[disabled]') &&
          !a.closest('form,[contenteditable="true"],[onclick]') && !a.querySelector('[onclick],button,input,form'));
        const dest=inert ? null : URL.canParse(raw,location.href) ? new URL(raw,location.href) : null;
        const here=new URL(location.href);
        if (dest && dest.protocol==='https:' && dest.origin===here.origin && !dest.username && !dest.password &&
            !dest.hash && !/[#\\\s]/.test(raw) && !document.querySelector('base[href]')) {
          link.same_origin=1;
          link.mark_path=Number(dest.pathname==='/mooc2-ans/work/mark');
          link.list_path=Number(dest.pathname==='/mooc2-ans/work/list');
          link.other_path=Number(!link.mark_path && !link.list_path);
          const p=dest.searchParams,original=here.searchParams;
          const same=key=>p.getAll(key).length===1 && original.getAll(key).length===1 &&
            !!original.get(key) && p.get(key)===original.get(key);
          link.course_equal=Number(same('courseid'));
          link.account_equal=Number(same('cpi'));
          link.work_equal=Number(same('id'));
          link.class_duplicate=Number(p.getAll('clazzid').length>1);
          const cl=p.getAll('clazzid').length===1 ? p.get('clazzid') : null;
          if (/^[1-9]\d{0,19}$/.test(cl||'')) {
            link.class_positive=1;
            link.outer_equal=Number(outerClass===cl);
            link.frame_equal=Number(frameClass===cl);
            link.filter_equal=Number(filterClass===cl);
            link.only_class_changed=Number(original.get('clazzid')==='0' && p.size===original.size &&
              [...original].every(([key,value])=>p.getAll(key).length===1 && (key==='clazzid' || p.get(key)===value)));
          }
          link.strict_shape=Number(labelsOnly.length===1 && link.plain && link.mark_path && link.course_equal &&
            link.account_equal && link.work_equal && link.outer_equal && link.frame_equal && link.only_class_changed);
        }
      }
      const structure={selects:selects.length,visible_selects:selects.filter(shown).length,
        matching_options:alternatives.length,matching_positive_options:alternatives.filter(positive).length,
        matching_selected_options:alternatives.filter(o=>o.selected).length,
        option_outer_equal:alternatives.filter(o=>outerClass && o.value===outerClass).length,
        option_frame_equal:alternatives.filter(o=>frameClass && o.value===frameClass).length,
        option_filter_equal:alternatives.filter(o=>filterClass && o.value===filterClass).length,
        exact_lines:lines.filter(s=>s===className).length,
        grouped_lines:lines.filter(s=>s!==className && s.split(/[,，、]/).some(c=>c.trim()===className)).length,
        text_leaves:labelsOnly.length,
        link_ancestors:labelsOnly.filter(el=>el.closest('a[href]')).length,
        button_ancestors:labelsOnly.filter(el=>el.closest('button,[role="button"]')).length,
        menu_ancestors:labelsOnly.filter(el=>el.closest('li,[role="option"],[role="tab"],[role="menuitem"]')).length,
        selected_ancestors:labelsOnly.filter(el=>el.closest('.current,.active,.selected,[aria-selected="true"]')).length,
        class_markers:labelsOnly.filter(el=>el.closest('[data-clazzid],[data-classid],[data-class-id],[data-clazz-id]')).length};
      // Only aggregate identity evidence. No text, identifier, address, student
      // count or writable target leaves the document, even on a perfect match.
      const scope={hidden_positive:0,hidden_agree:0,hidden_conflict:0,nearby_positive:0,nearby_agree:0,
        table_with_class:0,ambiguous_header:0,student_header:0,status_header:0,usable_table:0,
        matching_cells:0,matching_link:0,placeholder:0,not_native:0,same_origin:0,known_review_path:0,
        matching_course:0,matching_account:0,matching_work:0,positive_class:0,matching_class:0,aligned_shape:0};
      const numeric=s=>/^[1-9]\d{0,19}$/.test(s||'');
      const agrees=s=>numeric(s) && s===outerClass && s===frameClass;
      for (const input of [...document.querySelectorAll('input[type="hidden"]')].filter(local).slice(0,128)) {
        if (![input.name,input.id].some(n=>['clazzid','clazzId','selectClassid'].includes(n)) || !numeric(input.value)) continue;
        scope.hidden_positive++;
        if (agrees(input.value)) scope.hidden_agree++;
        else scope.hidden_conflict++;
      }
      for (const leaf of labelsOnly) {
        const a=leaf.closest('a[href]');
        if (!a || anchors.length!==1) continue;
        for (const el of new Set([leaf,a,a.parentElement])) {
          if (!el || !local(el)) continue;
          for (const attr of ['data-clazzid','data-classid','data-class-id','data-clazz-id']) {
            const value=el.getAttribute(attr);
            if (numeric(value)) { scope.nearby_positive++; if (agrees(value)) scope.nearby_agree++; }
          }
        }
      }
      const doc=new URL(location.href);
      const clear=el=>shown(el) && !el.closest('[hidden],[aria-hidden="true"],[contenteditable="true"]') &&
        (!el.checkVisibility || el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));
      for (const table of [...document.querySelectorAll('table')].filter(clear).slice(0,8)) {
        const header=[...(table.tHead?.rows || table.rows)].filter(tr=>clear(tr) &&
          (tr.parentElement===table.tHead || tr.querySelector(':scope > th'))).slice(0,2);
        const cells=header.length===1 ? [...header[0].cells] : [];
        const headers=cells.map(c=>c.innerText.trim());
        const columns=headers.map((s,i)=>/^(?:班级|所属班级|学生班级|班级名称)$/.test(s)?i:-1).filter(i=>i>=0);
        if (!columns.length) { if (header.length>1) scope.ambiguous_header++; continue; }
        scope.table_with_class++;
        const student=headers.some(s=>/^(?:姓名|学生姓名|学号|学生学号)$/.test(s));
        const status=headers.some(s=>/^(?:状态|批阅状态|提交状态|提交时间|批阅情况|提交情况|操作)$/.test(s));
        if (student) scope.student_header++;
        if (status) scope.status_header++;
        if (columns.length!==1 || cells.some(c=>!clear(c)||c.colSpan!==1||c.rowSpan!==1)) { scope.ambiguous_header++; continue; }
        if (!student || !status) continue;
        scope.usable_table++;
        const body=[...table.tBodies].flatMap(group=>[...group.rows]).filter(clear).slice(0,200);
        for (const tr of body) {
          const fields=[...tr.cells];
          if (fields.length!==cells.length || fields.some(c=>!clear(c)||c.colSpan!==1||c.rowSpan!==1)) continue;
          const cell=fields[columns[0]];
          if (cell.innerText.trim()!==className || cell.querySelector('input,textarea,table,[contenteditable]')) continue;
          scope.matching_cells++;
          const targets=[...tr.querySelectorAll('a[href]')].filter(a=>a.closest('tr')===tr && clear(a) &&
            /^(?:批阅|查看作答|查看答卷|查看作业|批改|批阅作业)$/.test(a.innerText.trim()));
          if (targets.length!==1) continue;
          scope.matching_link++;
          const a=targets[0],raw=a.getAttribute('href')?.trim()||'';
          if (!raw || /^(?:#|javascript:|data:|blob:)/i.test(raw)) { scope.placeholder++; continue; }
          if (a.closest('form,[onclick]') || a.matches('[download],[ping],[aria-disabled="true"]') ||
              document.querySelector('base[href]') || /[#\\\s]/.test(raw) || !URL.canParse(raw,doc.href)) { scope.not_native++; continue; }
          const dest=new URL(raw,doc.href);
          if (dest.origin!==doc.origin || dest.protocol!=='https:' || dest.username || dest.password) continue;
          scope.same_origin++;
          if (dest.pathname!=='/mooc2-ans/work/library/review-work') continue;
          scope.known_review_path++;
          const p=dest.searchParams;
          const one=names=>{
            const values=names.flatMap(key=>p.getAll(key));
            return values.length===1 && numeric(values[0]) ? values[0] : null;
          };
          const courseMatch=one(['courseid','courseId'])===doc.searchParams.get('courseid');
          const accountMatch=one(['cpi'])===doc.searchParams.get('cpi');
          const workMatch=one(['workId','workid'])===doc.searchParams.get('id');
          const group=one(['clazzid','clazzId','classId']);
          if (courseMatch) scope.matching_course++;
          if (accountMatch) scope.matching_account++;
          if (workMatch) scope.matching_work++;
          if (group) scope.positive_class++;
          if (agrees(group)) scope.matching_class++;
          if (courseMatch && accountMatch && workMatch && agrees(group)) scope.aligned_shape++;
        }
      }
      const headings=[...document.querySelectorAll('h1,h2,h3,[role="heading"]')].filter(shown).map(el=>el.innerText.trim());
      const reviewLabels=['批阅','待批','待批阅','已批阅','未提交','已提交','作业批阅','学生姓名','学号','班级','提交时间'];
      const labels=reviewLabels.filter(label=>lines.some(line=>line.split(/\s+/).includes(label)));
      const rows=[...document.querySelectorAll('table tbody tr')].filter(shown).slice(0,200);
      const matches={course:lines.includes(course),title:lines.includes(title),title_heading:headings.includes(title),
        class:lines.some(s=>s.split(/[,，、]/).some(c=>c.trim()===className)),
        selected_class:selected.length===1,class_scope:clazzid!=='0' && selected.length===1 && selected[0].value===clazzid};
      return {matches,labels,structure,link,scope,auth:!!document.querySelector('input[type=password]') || /重新登录|请登录|无权访问|暂无权限|验证码/.test(text),
        table_rows:rows.length,pending_rows:rows.filter(row=>/(?:^|\s)待批(?:改|阅)?(?:\s|$)/.test(row.innerText)).length};
    },{title:row.title,course:args.course_name,className:args.class_name,clazzid:row.key[1],outerClass,frameClass,filterClass});
    stage=facts.auth ? 'AUTH' : tab.url()!==row.href ? 'NAVIGATION' : 'MARKERS';
    if (facts.auth || denied || tab.url()!==row.href || !facts.labels.length) {
      throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','No authenticated review evidence was available');
    }
    stage='SOURCE';
    await bound();
    stage=tab.url()!==row.href ? 'NAVIGATION' : 'SESSION_RECHECK';
    if (denied || tab.url()!==row.href || await session(context,tab)!==list.identity) {
      throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Review scope changed while reading');
    }
    // Only project requested, matched labels and fixed status text. Never
    // return the document URL, HTML, student identifiers or writable handles.
    const {matches:proof,labels,table_rows,pending_rows}=facts;
    if (classOnly) {
      if (!proof.title || !proof.title_heading || !proof.class || !facts.link.unique ||
          !facts.link.placeholder || shellEvidence?.events?.direct!==1) {
        throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','The class selector is not uniquely bound');
      }
      await bound();
      if (denied || tab.url()!==row.href || await session(context,tab)!==list.identity) {
        throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Source scope changed before read');
      }
      // Freeze even previously declared assets before dispatch. No requests
      // may leave the page from here to its unconditional close.
      frozen=true;
      const requestCounts=()=>({get:0,non_get:0,fetch:0,xhr:0,navigation:0,other:0,groups:[],omitted:0});
      const requests=requestCounts(),optionRequests=requestCounts();
      let log=requests,equalClass=null,compareWork=null,compareForm=null;
      const frameId=optionOnly ? (await cdp.send('Page.getFrameTree')).frameTree.frame.id : null;
      const evidence=optionOnly ? frozenReviewNavigation(row.href) : null;
      cdp.on('Network.requestWillBeSent',event=>{
        if (log===optionRequests && equalClass) {
          evidence.observe(event,frameId,equalClass,compareWork,compareForm);
          if (event.type==='Document' && event.frameId===frameId) block('NAVIGATION');
        }
        const method=event.request.method==='GET' ? 'get' : 'non_get';
        const kind=event.type==='Fetch' ? 'fetch' : event.type==='XHR' ? 'xhr' : event.type==='Document' ? 'navigation' : 'other';
        log[method]=Math.min(200,log[method]+1);
        log[kind]=Math.min(200,log[kind]+1);
        // Network.setBlockedURLs can reject before Playwright routing. Only
        // keep bounded, fixed method/path classes and no parameter names.
        const verb=['GET','POST','PUT','DELETE','PATCH','OPTIONS','HEAD'].includes(event.request.method) ? event.request.method : 'other';
        const url=URL.canParse(event.request.url) ? new URL(event.request.url) : null;
        const safe=['mooc2-ans','work','list','mark','library','review-work','js','css','common','static','assets'];
        const pattern=url?.origin!==origin ? 'external' : url.pathname.split('/').slice(1,7).map(part=>{
          if (safe.includes(part)) return part;
          return (/^\d+$/.test(part) ? 'n' : /^[a-z]+$/i.test(part) ? 'a' : 'x')+Math.min(part.length,64);
        }).join('/');
        const same=log.groups.find(g=>g.verb===verb && g.kind===kind && g.pattern===pattern);
        if (same) same.count=Math.min(200,same.count+1);
        else if (log.groups.length<12) log.groups.push({verb,kind,pattern,count:1});
        else log.omitted=Math.min(200,log.omitted+1);
      });
      await cdp.send('Network.setBlockedURLs',{urls:['*']});
      const before=await classControlShape(cdp,reviewWorld,args.class_name);
      if (denied || tab.url()!==row.href) throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Target changed before the read');
      const optionGate=optionOnly ? async (compare,workEvidence,formEvidence)=>{
        await bound();
        if (denied || tab.url()!==row.href || await session(context,tab)!==list.identity) {
          throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Class scope changed before selection');
        }
        await cdp.send('Network.setBlockedURLs',{urls:['*']});
        equalClass=compare;
        compareWork=workEvidence;
        compareForm=formEvidence;
        optionEvidence=evidence.counts;
        log=optionRequests;
      } : null;
      if (roster && (!proof.title || !proof.title_heading || !proof.class)) {
        throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Assignment and class labels changed');
      }
      if (roster && !landing) transition=evidence;
      const menu=await probeClassAnchor(cdp,reviewWorld,row.title,args.class_name,row.href,optionGate,sourceBody,candidateScripts);
      const after=await classControlShape(cdp,reviewWorld,args.class_name);
      await bound();
      if (denied || tab.url()!==row.href || await session(context,tab)!==list.identity) {
        throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Source or destination changed during the read');
      }
      return {review_read_only:true,tab_closed:true,verified:false,session_confirmed:true,
        class_probe:{activations:1+(menu.option?.activated||0),before,after,custom_menu:menu,blocked_requests:requests,
          ...(optionOnly ? {option_blocked:optionRequests} : {}),network_closed:true}};
    }
    if (landing) {
      let answerEvidence,answerPage,capturedPage,keepGuard;
      rosterStage('FREEZE');
      stage='ROSTER_FREEZE';
      frozen=true;
      await cdp.send('Network.setBlockedURLs',{urls:['*']});
      stage=sourceBody ? 'ROSTER_SHELL_BIND' : 'ROSTER_BODY';
      let receipt=await readBoundRoster(cdp,reviewWorld,sourceBody,row.href,args,list.identity,selectedSource);
      const second=args.roster_filter?bootstrap.forFilter():null;
      const refuseGraded=async(proof)=>{
        if(args.read_only_row || rosterPage>1)throw reviewSelectionRefusal('GRADED_FILTER');
        await bound();
        if(denied || tab.url()!==row.href || await session(context,tab)!==list.identity)
          throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Roster filter scope changed');
        return {review_read_only:true,tab_closed:true,session_confirmed:true,verified:false,
          roster:{visible_pending:[],visible_graded:[],native_rows:[],load_state:'FILTER_UNCONFIRMED',marking_filter:proof}};
      };
      stage='ROSTER_CAPTURE';
      let observed=bootstrap.take();
      // Never reveal a request, row, role value or raw protocol message.
      // The first missing proof and the eventual refusal can differ.
      const fixedCapture=['UNOBSERVED','AMBIGUOUS','DECLARATION','ROUTE','SHAPE','BINDING','EXTENSION','FILTER',
        'TRANSPORT_SEEN','ROUTE_MISSING','ROUTE_AMBIGUOUS','ROUTE_MISMATCH','ROUTE_UNCONFIRMED'];
      if(receipt.failure)captureGate='SHELL_REFUSED';
      else if(!selectedSource)captureGate='SOURCE_UNBOUND';
      else if(receipt.roster.table_seen)captureGate='SHELL_TABLE';
      else if(receipt.roster.visible_pending.length)captureGate='SHELL_PENDING';
      else if(!observed)captureGate=fixedCapture.includes(bootstrap.result.gate)?bootstrap.result.gate:'GET_UNCONFIRMED';
      else captureGate='OBSERVED';
      if (!receipt.failure && selectedSource && observed && !receipt.roster.table_seen && !receipt.roster.visible_pending.length) {
        const facts=receipt.roster.binding;
        const confirmed=[facts.raw,facts.live].every(x=>['course','cpi','work_id','clazz','filter'].every(k=>
          ['match','repeat'].includes(x[k])));
        if (!confirmed) {
          captureGate='CONTROL_SCOPE';
          bootstrap.result.gate='CONTROL_SCOPE';
        }
        else {
          const guard=async()=>{
            if(stage==='ROSTER_CAPTURE')captureStop='GUARD_SOURCE';
            await bound();
            if(stage==='ROSTER_CAPTURE')captureStop='GUARD_SESSION';
            if (denied || tab.url()!==row.href || await session(context,tab)!==list.identity) {
              throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Roster source changed before native list read');
            }
          };
          if(args.view==='review_roster_readonly' || args.correction_of){
            await guard();
            const signals={xhr:0,fetch:0,document:0,get:0,post:0,other:0,local:0,route:0,body:0,pager:0,
              errors:0,security:0,fields:[],first_bound:0};
            const observeBlocked=e=>{
              if(!['XHR','Fetch','Document'].includes(e.type) || !URL.canParse(e.request.url))return;
              const q=new URL(e.request.url),p=q.searchParams,original=new URL(observed);
              const add=k=>signals[k]=Math.min(20,signals[k]+1);
              add(e.type.toLowerCase());add(e.request.method==='GET'?'get':e.request.method==='POST'?'post':'other');
              if(e.request.hasPostData||e.request.postData)add('body');
              if(q.origin!==original.origin)return;
              add('local');
              if(q.pathname!==original.pathname)return;
              add('route');
              if(p.has('pages')&&p.has('size'))add('pager');
              const base=[...original.searchParams];
              if(signals.route===1){
                signals.first_bound=Number(e.documentURL===row.href && !e.redirectResponse);
                signals.fields=base.flatMap(([key,v],i)=>p.getAll(key).length!==1||p.get(key)!==v?[i+1]:[]);
                signals.extra=Number([...p.keys()].some(k=>!original.searchParams.has(k)));
              }
            };
            const exception=e=>{
              if(e.exceptionDetails?.exception?.className==='SecurityError')signals.security=1;
              signals.errors=Math.min(9,signals.errors+1);
            };
            if(second){
              filterProbe=second;
              cdp.on('Network.requestWillBeSent',observeBlocked);
              cdp.on('Runtime.exceptionThrown',exception);
              cdp.on('Network.loadingFailed',second.failed);
              for(const k of ['requestWillBeSentExtraInfo','responseReceived','responseReceivedExtraInfo','dataReceived','loadingFinished','requestServedFromCache'])
                cdp.on('Network.'+k,second.external);
            }
            stage='ROSTER_FILTER';
            const {proof,wire}=await inspectRosterFilter(cdp,reviewWorld,sourceBody,row.href,!!second);
            bootstrap.result.marking_filter=proof;
            if(second){
              // The native control can debounce its own list refresh. Keep
              // networking denied while waiting for a single captured action.
              if(proof.activated){
                const until=Date.now()+1800;
                while(!second.result.attempts && Date.now()<until)await tab.waitForTimeout(100);
                await tab.waitForTimeout(250);
              }
              cdp.off('Network.requestWillBeSent',observeBlocked);
              cdp.off('Runtime.exceptionThrown',exception);
              proof.events=signals;
              await guard();
              const filtered=second.take();
              filterProbe=null;
              proof.attempts=second.result.attempts;
              proof.network_denied=second.result.wire_block;
              proof.capture=second.result.gate;
              if(second.result.filter_shape)proof.request_shape=second.result.filter_shape;
              if(filtered){
                const before=new URL(observed),after=new URL(filtered);
                const initial=before.search.slice(1).split('&'),next=after.search.slice(1).split('&');
                proof.delta={route:Number(before.pathname===after.pathname),keys:Number(initial.length===next.length),
                  selected:Number(after.searchParams.get('status')===wire),
                  changed:second.result.filter_shape.changed};
              }
              const compact=second.result.filter_shape?.missing?.join(',')==='9,10,11,12,15,16';
              // No recomposition: the second guard already compared every
              // retained field verbatim and required the original loaded script.
              // A compact GET also needs an actual hidden status transition.
              const authored=proof.control_bound===1 && proof.selection_after.connected===1 &&
                proof.control_event.seen===1 && proof.selection_after.modified===1;
              proof.compact=Number(compact);
              proof.exact_get=Number(!!filtered && signals.route===1 && signals.xhr===1 && signals.get===1 &&
                !signals.post && !signals.body && signals.first_bound===1 && (compact?
                authored && proof.delta?.selected===1 && rosterPage===1 : sameRosterFilter(observed,filtered,wire)));
              if(!proof.exact_get)return await refuseGraded(proof);
              observed=filtered;
            }
          }
          stage='ROSTER_FIRST_GET';
          rosterStage('FIRST_GET');
          const fragment=await receiveRoster(context,observed,row.href,list.identity,guard,bootstrap.result);
          if (fragment) {
            rosterStage('FIRST_BIND');
            stage='ROSTER_FIRST_BIND';
            receipt=await readBoundRoster(cdp,reviewWorld,sourceBody,row.href,args,list.identity,selectedSource,fragment,candidateScripts);
            // Only the observed, script-declared, initially captured GET is
            // a paging template. Preserve the signed spelling of every other
            // field byte for byte. Never execute student fragment scripts.
            if (rosterPage>1 && !receipt.failure) {
              stage='ROSTER_FIRST_DECLARATION';
              const first=receipt.roster.pagination,declared=first.declared;
              const missingPage=()=>new BridgeError('ASSIGNMENT_TARGET_MISMATCH','The requested provider list page could not be confirmed');
              if (declared?.page!==1 || declared.size!==bootstrap.result.page_limit || declared.pages<rosterPage) throw missingPage();
              stage='ROSTER_FIRST_SCRIPT';
              if (!first.native_scripts || !first.initialized) throw missingPage();
              stage='ROSTER_FIRST_TEMPLATE';
              if (!/^https:/.test(observed) || !/&pages=1&size=[1-9]\d{0,2}$/.test(observed)) throw missingPage();
              const actual=observed.replace(/&pages=1&size=/,'&pages='+rosterPage+'&size=');
              const proof=bootstrap.result.requested_page={number:rosterPage,read_get:0,closed:0,verified:0};
              rosterStage('PAGE_GET');
              stage='ROSTER_PAGE_GET';
              const part=await receiveRoster(context,actual,row.href,list.identity,guard,proof);
              if (!part) throw missingPage();
              rosterStage('PAGE_BIND');
              stage='ROSTER_PAGE_SCOPE';
              const selected=await readBoundRoster(cdp,reviewWorld,sourceBody,row.href,args,list.identity,selectedSource,
                part,candidateScripts,rosterPage);
              const refusal=requestedRosterRefusal(selected,declared,rosterPage,receipt.members);
              if (refusal) {
                const error=missingPage();
                error.roster_cause=refusal;
                if(refusal==='NO_NATIVE_ROWS' && args.roster_only===true && !args.roster_filter &&
                   selected.roster.pagination.refusal_shape)error.page_shape=selected.roster.pagination.refusal_shape;
                throw error;
              }
              proof.verified=1;
              receipt=selected;
            }
            if(args.roster_filter && !receipt.failure){
              const filter=bootstrap.result.marking_filter;
              const paging=receipt.roster.pagination?.declared;
              const rows=receipt.roster.native_rows,gradedIds=new Set(receipt.roster.visible_graded.map(r=>r.read_only_row));
              const shape=receipt.roster.binding.fragment_shape;
              const scopeMatch=rows.length===gradedIds.size && rows.every(item=>gradedIds.has(item.read_only_row)) &&
                !receipt.roster.visible_pending.length && shape?.classification==='ROW_MARKUP' && !!shape.scopes &&
                shape.visible===rows.length && shape.actions.native===rows.length &&
                !receipt.roster.binding.native_rows?.duplicate && !receipt.roster.binding.native_rows?.conflict &&
                (paging?.total==null || rows.length<=paging.total);
              filter.confirmed_rows=Number(scopeMatch && rows.length>0);
              filter.list_shape={seen:receipt.roster.native_rows.length,pending:receipt.roster.visible_pending.length,
                graded:receipt.roster.visible_graded.length,
                by_filter:receipt.roster.visible_graded.filter(x=>x.graded_source==='FILTER_AND_SCORE_VIEW').length,
                other:receipt.roster.native_rows.filter(x=>!gradedIds.has(x.read_only_row) &&
                  !/^(?:待批|待批阅|待批改|未批阅|未批改|待评阅|已批阅|已批改|已评阅)$/.test(x.status||'')).length,
                controls:receipt.roster.binding.native_rows?.rows||0,declared:paging||null,
                body:receipt.roster.binding.fragment_shape,grid:receipt.roster.binding.grid?.live||0,
                controls_seen:receipt.roster.binding.actions?.visible||0,checks:receipt.roster.binding.native_rows?.columns||{},
                refused:{conflict:receipt.roster.binding.native_rows?.conflict||0,ambiguous:receipt.roster.binding.native_rows?.ambiguous||0,
                  duplicate:receipt.roster.binding.native_rows?.duplicate||0,blocked:receipt.roster.binding.native_rows?.blocked||0}};
            }
            if(args.roster_filter && (receipt.failure || !bootstrap.result.marking_filter?.confirmed_rows)){
              if(args.read_only_row)throw reviewSelectionRefusal('GRADED_STATUS');
              const detail=bootstrap.result.marking_filter.list_shape;
              const empty=detail?.body?.classification==='DECLARED_EMPTY' && !receipt.failure && !detail.seen &&
                detail.declared?.page===1 && detail.declared?.pages===1 && !detail.controls_seen;

              return {review_read_only:true,tab_closed:true,session_confirmed:true,verified:false,
                roster:{visible_pending:[],visible_graded:[],native_rows:[],load_state:empty?'GRADED_DECLARED_EMPTY':'GRADED_READBACK_UNCONFIRMED',
                  marking_filter:bootstrap.result.marking_filter}};
            }
            if (!receipt.failure && receipt.boundControl) {
              rosterStage('ANSWER');
              const observedAnswer=await observeNativeAnswer(cdp,tab,row.href,receipt,candidateScripts,guard);
              const proof=nativeTab?teacherRowProof(list.identity,args,observedAnswer,receipt):null;
              let baseline;
              if (nativeTab && args.correction_of) {
                const original=await boundAnswerPreview(cdp,reviewWorld,context,row.href,list.identity,args,
                  {...observedAnswer,check:{...observedAnswer.check}},guard);
                baseline=correctionBaseline(original);
              }
              if(nativeTab && proofOnly){
                await guard();
                return {...proof,...(baseline?{correction:baseline}:{})};
              }
              if(nativeTab){
                if(baseline)proof.correction=baseline;
                capturedPage={proof,target:observedAnswer.target,scope:row.href,verifyDocument:async markup=>{
                  const answer=await boundAnswerPreview(cdp,reviewWorld,context,row.href,list.identity,args,observedAnswer,guard,markup);
                  if(baseline && hash(correctionBaseline(answer))!==hash(baseline))throw reviewSelectionRefusal('CORRECTION_CHANGED');
                  return answer.check.stage==='READ_ONLY_ANSWER'?answer.native:{exam:answer.check.binding||null};
                }};
                keepGuard=guard;
              } else {
                const answer=await boundAnswerPreview(cdp,reviewWorld,context,row.href,list.identity,args,observedAnswer,guard);
                answerEvidence=answer.check;
                if (answer.preview) answerPage=answer.preview;
              }
            }
          }
        }
      }
      if(args.roster_filter && (!bootstrap.result.marking_filter?.exact_get || bootstrap.result.gate!=='BODY_READ')){
        const evidence=bootstrap.result;
        return await refuseGraded({...(evidence.marking_filter||{activated:0,exact_get:0}),gate:'NO_BOUND_LIST',
          bootstrap:evidence.gate,attempts:evidence.attempts,raw_table:Number(!!receipt.roster?.table_seen),
          source_bound:Number(!!selectedSource),initial_valid:Number(!receipt.failure),captured:Number(!!observed)});
      }
      if (rosterPage>1 && !bootstrap.result.requested_page?.verified) {
        captureStop='PAGE_UNVERIFIED';
        throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','The native roster page is unavailable');
      }
      if (args.read_only_row && !receipt.failure && !receipt.boundControl) {
        captureStop='ROW_UNBOUND';
        throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','The selected answer is no longer on the native list');
      }
      rosterStage('SOURCE_RECHECK');
      stage='ROSTER_SOURCE';
      await bound();
      stage='ROSTER_SESSION';
      if (denied || tab.url()!==row.href || await session(context,tab)!==list.identity) {
        throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Roster scope changed on readback');
      }
      if (receipt.failure) {
        stage=receipt.failure;
        if (receipt.evidence) probe.roster=receipt.evidence;
        throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Native roster identity did not match');
      }
      if (nativeTab){
        if(!capturedPage)throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','The selected pending answer could not be verified');
        return await openNativeAnswer(context,capturedPage,list.identity,args,keepGuard);
      }
      const trafficEvidence={...traffic.summary,script_sources:traffic.reportScripts(),shape:shellEvidence?.shape,frames:shellEvidence?.frames,
        bootstrap:bootstrap.result,policy_seen:probe.policy_seen};
      return {...receipt,...(answerPage?{answer_preview:answerPage}:{}),dynamic_evidence:trafficEvidence,roster:{...receipt.roster,
        source_pending:nativeSource.pending,complete:false,answer_probe:answerEvidence,
        roster_controls:receipt.roster.binding.native_rows?.rows||0,
        status_confirmed:receipt.roster.binding.native_rows?.status||0,
        page_estimate:args.roster_filter?receipt.roster.pagination.declared?.pages??null:Number.isSafeInteger(nativeSource.pending) && bootstrap.result.page_limit ?
          Math.ceil(nativeSource.pending/bootstrap.result.page_limit):null,
        load_state:receipt.roster.visible_pending.length?'BOUND_ROWS':
          receipt.roster.native_rows.length?'NATIVE_ROWS':receipt.roster.binding.native_rows?.rows?'UNBOUND_CONTROLS':
          receipt.roster.table_seen?'TABLE_WITHOUT_BOUND_ROWS':'NO_VISIBLE_TABLE'}};
    }
    // Never borrow the shell/filter class or rely on a matching label or
    // matching zero option. A row without an ID can only return match flags.
    if (row.key[1]==='0') {
      return {review_read_only:true,tab_closed:true,verified:false,session_confirmed:true,
        ...(dynamic ? {dynamic_evidence:{...traffic.summary,shell:shellEvidence,cookie_header:probe.cookie_header,policy_seen:probe.policy_seen}} : {}),
        identity_evidence:{...proof,class_id_bound:false,class_scope:false},
        class_structure:{source:sourceEvidence,destination:facts.structure,native_link:facts.link,static_scope:facts.scope},
        table_summary:{visible_rows:null,pending_status_rows:null,scope_verified:false}};
    }
    const verified=proof.course && proof.title && proof.title_heading && proof.selected_class && proof.class && proof.class_scope;
    return {review_read_only:true,tab_closed:true,verified,session_confirmed:true,identity_evidence:proof,
      visible_summary:[proof.course && args.course_name,proof.title && row.title,proof.class && args.class_name,...labels].filter(Boolean).join('\n'),
      table_summary:{visible_rows:verified?table_rows:null,pending_status_rows:verified?pending_rows:null,limit:200,scope_verified:verified}};
  } catch (error) {
    if (roster && !landing && denied && blockedStage==='NAVIGATION' && transition) {
      const next=transition.take();
      if (next) {
        await bound();
        // A frozen error document has no provider principal. Recheck the
        // original authenticated teacher shell, followed by the fresh native
        // destination's session before projecting a single row.
        if (await session(context,page)!==list.identity) {
          throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Review identity changed before the roster');
        }
        await tab.close({runBeforeUnload:false}).catch(()=>{});
        if (!tab.isClosed()) throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Isolated source closure failed');
        return readNativeReview(page,list,args,mode,next,proofOnly);
      }
    }
    failed=error instanceof BridgeError ? error :
      new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Isolated review read failed or was blocked');
    throw failed;
  } finally {
    rosterStage('SHELL_CLOSE');
    if (!tab.isClosed()) await tab.close({runBeforeUnload:false}).catch(()=>{});
    probe.closed=Number(tab.isClosed());
    if (dynamic && !probe.closed) {
      failed=new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Isolated review tab closure could not be confirmed');
    }
    if (dynamic && failed?.code==='ASSIGNMENT_TARGET_MISMATCH') {
      const counts=traffic.summary;
      failed.review_probe={stage:probe.closed ? blockedStage||stage : 'CLOSE',...probe,
        ...(probe.closed && !blockedStage && failed.roster_cause ? {roster_cause:failed.roster_cause} : {}),
        ...(probe.closed && !blockedStage && stage==='ROSTER_CAPTURE' && roster ?
          {capture:{gate:captureGate,stop:captureStop}}:{}),
        ...(probe.closed && !blockedStage && stage==='ROSTER_PAGE_SCOPE' && failed.roster_cause==='NO_NATIVE_ROWS' &&
          failed.page_shape?{page_shape:failed.page_shape}:{}),
        scripts:counts.received_script,styles:counts.received_stylesheet,excluded:counts.blocked_asset_template,
        security:counts.security_error,errors:counts.script_error,
        blocked:counts.denied_requests.reduce((n,group)=>n+group.count,counts.omitted),
        ...(optionOnly && optionEvidence ? {navigation:optionEvidence} : {})};
    }
    if (!probe.closed) throw failed || new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Isolated review tab closure could not be confirmed');
  }
}
async function openAssignment(page,args,mode,proofOnly=false) {
  rosterStage('LIST_BIND');
  const list=await checkedList(page,args);
  if (args.view==='assignment_class_filter') return filterAssignmentClass(page,list,args,mode);
  if (['review_readonly','review_dynamic_readonly','review_class_readonly','review_class_option_readonly','review_roster_readonly','review_native_answer','review_native_grade'].includes(args.view)) return readNativeReview(page,list,args,mode,null,proofOnly);
  if (args.view==='assignment_page') {
    if(list.controlled){
      if(mode!=='background'||!list.summary.available_pages.includes(args.page_number))
        throw Object.assign(new BridgeError('ASSIGNMENT_PAGE_INVALID','Choose an available provider page'),{
          control_stage:mode!=='background'?'MODE':'PAGE_NOT_LISTED'});
      return replayTeacherList(page,list,args);
    }
    const id=await turnAssignmentPage(page,list,args.page_number);
    const snapshot=await inspect(page,page.context(),'teacher');
    if (!snapshot.frames.some(f=>f.assignment_list?.list_id===id &&
        (f.assignment_list.visible_rows.length || f.assignment_list.no_visible_rows_confirmed))) {
      throw new BridgeError('ASSIGNMENT_LIST_CHANGED','Page changed before final readback');
    }
    return snapshot;
  }
  const matches=list.rows.filter(row=>row.assignment_id===args.assignment_id);
  if (matches.length!==1 || matches[0].title!==args.assignment_title || !matches[0].classes.includes(args.class_name)) {
    throw new BridgeError('ASSIGNMENT_SELECTION_REQUIRED','Match exactly one visible assignment and class');
  }
  if (mode!=='background') throw new BridgeError('ASSIGNMENT_BACKGROUND_REQUIRED','Use a background review tab');
  const row=matches[0],context=page.context();
  const tab=await context.newPage();
  try {
    await checkedList(page,args);
    const response=await tab.goto(row.href,{waitUntil:'domcontentloaded',timeout:12000,referer:list.source.href});
    if (await humanAuthentication(tab,false)) throw new BridgeError('LOGIN_REQUIRED','Review navigation requires login');
    const expected=new URL(row.href);
    const verified=()=>{
      if (!allowed(tab.url())) return false;
      const actual=new URL(tab.url());
      return assignmentLink(list.source,new URL(page.url()),tab.url()) &&
        ['courseid','cpi','id','clazzid'].every(k=>actual.searchParams.get(k)===expected.searchParams.get(k));
    };
    if (!response?.ok() || !verified()) throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Review destination changed');
    const deadline=Date.now()+6000;
    do {
      const snapshot=await inspect(tab,context,'teacher');
      if (!verified() || snapshot.session!==list.identity) break;
      const confirmed=await tab.evaluate(({title,className})=>{
        const lines=(document.body?.innerText || '').split(/\r?\n/).map(line=>line.trim());
        return lines.includes(title) && lines.some(line=>line.split(/[,，、]/).some(v=>v.trim()===className));
      },{title:row.title,className:args.class_name});
      if (confirmed && verified()) {
        await checkedList(page,args);
        if (!verified() || await session(context,tab)!==list.identity) break;
        return {...snapshot,assignment_selection:{assignment_id:args.assignment_id,title:row.title,class_name:args.class_name,
          source_page_id:args.page_id,source_list_id:args.assignment_list_id}};
      }
      await tab.waitForTimeout(250);
    } while (Date.now()<deadline);
    throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Review assignment and class could not be confirmed');
  } catch (error) {
    if (tab.url()==='about:blank') await tab.close().catch(()=>{});
    throw error;
  }
}
async function frozenTeacherPage(page) {
  if(!URL.canParse(page.url()) || new URL(page.url()).pathname!=='/mooc2-ans/work/library/review-work')return false;
  // The retained inert native document has no execution context for
  // provider JS. Even the inspect/prepare path must not offer actions.
  return await page.evaluate(()=>window.name==='teacher-static-native-read');
}
// Only the already-bound live teacher inspect path requests this static
// classification. The handler text never leaves the evaluation world. A
// recognized statement is syntax evidence, not proof of DOM or grade effects.
function passiveBlankHandlers(){
  if(window.name!=='teacher-live-native-grade')return null;
  const source=Function.prototype.toString;
  function classify(name,blank){
    const descriptor=Object.getOwnPropertyDescriptor(window,name);
    if(!descriptor)return {state:'ABSENT'};
    if(!('value' in descriptor))return {state:'ACCESSOR'};
    if(typeof descriptor.value!=='function')return {state:'NON_FUNCTION'};
    const unknown={state:'UNPROVEN'};
    let text;
    try{text=source.call(descriptor.value);}catch{return unknown;}
    if(!text || text.length>24000 || /[\\`]|\[native code\]|\/\*|\/\//.test(text))return unknown;
    // Recognize only named, straight-line functions with simple formals.
    // No execution, source reconstruction, string interpolation or eval.
    const fn=/^function\s+([a-zA-Z_$][\w$]{0,60})\s*\(([^()]*)\)\s*\{([^{}]*)\}$/.exec(text.trim());
    if(!fn || fn[1]!==name)return unknown;
    const params=fn[2].split(',').map(k=>k.trim());
    if(params.length!==(blank?1:3) || new Set(params).size!==params.length ||
       params.some(k=>!/^[a-zA-Z_$][\w$]{0,40}$/.test(k) || ['Number','String','document','window'].includes(k)))return unknown;
    const statements=fn[3].trim().replace(/;$/,'').split(';');
    if(!statements.length || statements.length>10)return unknown;
    const [item,maximum,mode]=params;
    const symbols=new Set(params);
    let fields=null,total=null,stateWrite=0,second=0,sum=0,origin='NOT_OBSERVED',aggregate='NOT_OBSERVED';
    for(const [i,line] of statements.entries()){
      // Disallow automatic semicolon insertion, comments, string escapes,
      // selector concatenation and token merging inside literals.
      if(/[\n\r\u2028\u2029]/.test(line.trim()))return unknown;
      const stmt=line.trim().replace(/"[^"]*"|'[^']*'|[ \t]+/g,t=>t.trim()?t:'');
      if(!blank){
        const lhs='document.getElementById("score"+'+item+').value=';
        if(statements.length!==1 || !stmt.replace("'score'",'"score"').startsWith(lhs))return unknown;
        const rhs=stmt.slice(lhs.length);
        if(rhs===maximum)aggregate='CEILING_ARG';
        else if(rhs===mode)aggregate='STATE_ARG';
        else if(rhs===mode+'==="right"?String('+maximum+'):"0"' ||
                rhs===mode+"==='right'?String("+maximum+"):'0'")aggregate='STATE_SELECTS_CEILING';
        else return unknown;
        continue;
      }
      const local=/^(?:const|var|let)\s+([a-zA-Z_$][\w$]{0,40})\s*=/.exec(line.trim());
      if(local){
        const key=local[1],expr=stmt.slice(stmt.indexOf('=')+1);
        if(symbols.has(key) || ['Number','String','document','window'].includes(key))return unknown;
        symbols.add(key);
        if(!fields && [item+'.closest("dd").querySelectorAll("input[type=hidden]")',
                      item+".closest('dd').querySelectorAll('input[type=hidden]')"].includes(expr))fields=key;
        else if(!total && [item+'.closest(".mark_item").querySelector(".totalScore input")',
                           item+".closest('.mark_item').querySelector('.totalScore input')"].includes(expr))total=key;
        else return unknown;
        continue;
      }
      const value=stmt.slice(stmt.indexOf('=')+1);
      if(fields && stmt.startsWith(fields+'[0].value=') && !stateWrite &&
         (value===item+'.getAttribute("data")' || value===item+".getAttribute('data')"))stateWrite=i+1;
      else if(fields && stmt.startsWith(fields+'[1].value=') && !second){
        second=i+1;
        if(value===item+'.getAttribute("data")' || value===item+".getAttribute('data')")origin='STATE_ATTRIBUTE';
        else if(value===item+'.getAttribute("data-score")' || value===item+".getAttribute('data-score')")origin='ACTION_POINTS';
        else if(value===item+'.closest("dd").firstElementChild.getAttribute("data-mark")' ||
                value===item+".closest('dd').firstElementChild.getAttribute('data-mark')")origin='WIDGET_POINTS';
        else if(/^['"]?[0-9]{1,3}(?:\.[0-9]{1,3})?['"]?$/.test(value))origin='LITERAL';
        else return unknown;
      }else if(total && !sum && fields && stmt===total+'.value=Number('+total+'.value)+Number('+fields+'[1].value)'){
        sum=i+1;
        aggregate='ADD_SECOND';
      }else return unknown;
    }
    if(blank && !second && !stateWrite)return unknown;
    return {state:'SYNTAX_ONLY',state_write:Number(!!stateWrite),second_write:Number(!!second),source:origin,
      aggregate,order:sum && second?(second<sum?'SECOND_FIRST':'SUM_FIRST'):'UNPROVEN'};
  }
  return {modify:classify('modifyBlank',true),modify_alias:classify('modify_blank',true),
    update:classify('updateObjectiveScore',false),update_alias:classify('update_objective_score',false)};
}

// The platform's objective field is a read-only receipt. A writable
// capability can refer only to the original, unique, semantically labelled
// pair of local grade menu options on this same platform document.
async function objectiveMenu({index,selection=null}) {
  const deny=()=>{throw new Error('Objective grade option changed or was not bound');};
  const items=[],diagnosis=[];
  const visible=el=>el && !!el.getClientRects().length && getComputedStyle(el).visibility!=='hidden';
  const trusted=window.name==='teacher-live-native-grade' && typeof window.markAction==='function';
  const lexeme=raw=>{
    const value=String(raw||'').trim().replace(/^(?:判为|改为|选为|设为|设置为|标记为|判定为)/,'').replace(/\s+/g,'').toLowerCase();
    if(/^(?:正确|对|全对|满分|判对|给满分|right|correct|rightanswer|rightscore|truescore|full|fullscore|allright|alright|success)$/.test(value))return 'FULL';
    if(/^(?:错误|错|全错|零分|判错|给零分|wrong|error|incorrect|wronganswer|wrongscore|falsescore|zero|zeroscore|allwrong)$/.test(value))return 'ZERO';
    return null;
  };
  const classify=node=>{
    const modes=new Set();
    for(const n of [node,...node.querySelectorAll(':scope > span,:scope > i')]){
      for(const t of [n.title,n.getAttribute('aria-label'),n.textContent,...[...n.classList].flatMap(c=>[c,...c.split(/[-_]/)])]){
        const role=lexeme(t);
        if(role)modes.add(role);
      }
    }
    return modes.size===1?[...modes][0]:modes.size?'CONFLICT':'UNKNOWN';
  };
  const valueTag=v=>/^\d{1,3}(?:\.\d{1,3})?$/.test(v)?'NUMBER':!v?'EMPTY':/^[A-Za-z]{1,25}$/.test(v)?'WORD':'OTHER';
  // Passive provider facts. Never include an opaque token, field value,
  // handler source, student text, URL, class name or record identifier.
  function safeRole(raw){
    const v=String(raw||'').trim().replace(/([a-z])([A-Z])/g,'$1_$2').toLowerCase();
    const dictionary={dui:'PINYIN_RIGHT',cuo:'PINYIN_WRONG',zhengque:'PINYIN_CORRECT',cuowu:'PINYIN_ERROR',
      yes:'YES',no:'NO',btnright:'RIGHT_BUTTON',btnwrong:'WRONG_BUTTON',right:'RIGHT',wrong:'WRONG',absolute:'ABSOLUTE',
      error:'ERROR',correct:'CORRECT',incorrect:'INCORRECT',mistake:'MISTAKE',false:'FALSE',true:'TRUE',ok:'OK',
      half:'HALF',middle:'MIDDLE',full:'FULL',all:'ALL',zero:'ZERO',normal:'NORMAL',pass:'PASS',fail:'FAIL',
      max:'MAX',min:'MIN',success:'SUCCESS',failure:'FAILURE',empty:'EMPTY',falseanswer:'FALSE_ANSWER',
      judge:'JUDGE',trueanswer:'TRUE_ANSWER',check:'CHECK',cross:'CROSS',reset:'RESET',clear:'CLEAR',positive:'POSITIVE',
      negative:'NEGATIVE',add:'ADD',reduce:'REDUCE',subtract:'SUBTRACT',score:'SCORE',point:'POINT',
      fill:'FILL',blank:'BLANK',change:'CHANGE',set:'SET',choice:'CHOICE',selected:'SELECTED',active:'ACTIVE',
      mark:'MARK',flag:'FLAG',modify:'MODIFY',work:'WORK',answer:'ANSWER',status:'STATUS',objective:'OBJECTIVE',item:'ITEM',
      input:'INPUT',edit:'EDIT',result:'RESULT',modify:'MODIFY',type:'TYPE',up:'UP',down:'DOWN',red:'RED',green:'GREEN',
      a:'A',b:'B',t:'T',f:'F',y:'Y',n:'N',r:'R',w:'W',x:'X',v:'V',s:'S',z:'Z',on:'ON',off:'OFF',
      this:'SELF',li:'LI',single:'SINGLE',multiple:'MULTIPLE',allright:'ALL_RIGHT',allwrong:'ALL_WRONG'};
    const tokens=v.split(/[^a-z]+/).filter(Boolean);
    return tokens.length>0 && tokens.length<=4 && tokens.every(t=>Object.hasOwn(dictionary,t))?
      tokens.map(t=>dictionary[t]).join('_'):lexeme(v)||(!v?'EMPTY':'UNCLASSIFIED');
  }
  const codeTag=raw=>{
    const v=String(raw||'').trim();
    if(!v || v.length>120)return !v?'EMPTY':'OTHER';
    if(v==='0'||v==='1')return v==='0'?'ZERO':'ONE';
    if(v==='-1')return 'NEGATIVE_ONE';
    if(v==='2')return 'TWO';
    return safeRole(v);
  };
  const semantic=n=>[...new Set([n,...n.querySelectorAll(':scope > span,:scope > i')].flatMap(e=>
    [e.title,e.getAttribute('aria-label'),...[...e.classList].flatMap(c=>[c,...c.split(/[-_]/)])])
    .map(safeRole).filter(k=>!['UNCLASSIFIED','EMPTY'].includes(k)))].slice(0,8);
  const readSemantics=(node,command,fn,field)=>{
    const raw=node.getAttribute('onclick')||'';
    const values=[...node.attributes].filter(a=>a.name.startsWith('data-')||a.name==='data').slice(0,8);
    const candidate=command[2]||'';
    const providerWords=fn.match(/(?:'[^'\r\n]{1,32}'|"[^"\r\n]{1,32}")/g)?.slice(0,150)||[];
    const tagged=providerWords.map(v=>v.slice(1,-1));
    return {word:codeTag(candidate),attributes:semantic(node),third_quoted:Number(/,\s*['"][a-zA-Z_-]{1,26}['"]\s*,/.test(raw)),
      typed_length:candidate.length<=26?candidate.length:27,word_in_provider:Number(!!candidate && tagged.includes(candidate)),
      roles:[...new Set(tagged.map(codeTag).filter(x=>!['EMPTY','UNCLASSIFIED','OTHER'].includes(x)))].slice(0,12),
      grading_path:Number(/\b(?:markScoreItem|calculateScore|updateTotalScore|countTotalScore|calculateTotal|totalScore|tmpscore|scoreValue|changeScore)\b/i.test(fn)),
      mutation:Number(/(?:\.(?:val|value|text|html)\b|\b(?:setAttribute|classList|removeClass|addClass)\b)/.test(fn)),
      current_choice:Number(node.matches('[aria-selected=true],.active,.selected,.checked,.current')),
      data:values.map(a=>({family:/score|point|fraction/i.test(a.name)?'SCORE':/state|status|right|error|correct|type|select|judge|mark|result/i.test(a.name)?'MODE':'OTHER',
        code:codeTag(a.value),type:valueTag(a.value),same_score:Number(a.value===field.value),same_word:Number(!!candidate && a.value===candidate),
        in_provider:Number(!!a.value && tagged.includes(a.value))}))};
  };
  const signatures=(n,field)=>{
    const raw=n.getAttribute('onclick')||'';
    const match=/^\s*(?:return\s+)?(updateObjectiveScore|update_objective_score)\s*\(\s*(['"]?)([1-9]\d{0,19})\2\s*,\s*(['"]?)(\d{1,3}(?:\.\d{1,3})?)\4\s*,\s*(['"]?)([a-zA-Z_-]{1,26})\6\s*,\s*(['"]?)0\8\s*,\s*(['"]?)0\9\s*\)\s*;?\s*$/.exec(raw);
    const bits=/^\s*(?:return\s+)?([\w$]{1,40})\s*\(([^()]*)\)\s*;?\s*$/.exec(raw);
    const symbol=bits?.[1]||'';
    const short=symbol.replace(/([a-z])([A-Z])/g,'$1_$2').toLowerCase().split(/[_$]/)
      .filter(v=>['mark','item','fill','answer','score','change','edit','update','work','set','correct','blank','right','wrong','obj','objective','modify','check','type','show','choose','select'].includes(v)).join('_');
    const command=bits?.[2].split(',').map(k=>k.trim().replace(/^(['"])([^'"]*)\1$/,'$2'))||[];
    const role=classify(n),word=codeTag(command[2]);
    const arg=word==='PINYIN_RIGHT'?'FULL':word==='PINYIN_WRONG'?'ZERO':lexeme(command[2]);
    const mode=arg&&role!=='UNKNOWN' && role!==arg?'CONFLICT':arg||role;
    const target=field.id?.match(/(\d+)$/)?.[1];
    const script=Object.getOwnPropertyDescriptor(window,symbol)?.value;
    const marker=Object.getOwnPropertyDescriptor(window,symbol);
    const implementation=typeof marker?.value==='function'?Function.prototype.toString.call(marker.value):'';
    const activity=implementation && (!/\b(?:fetch|ajax|submit|submitForm|requestSubmit|post|saveScore|markAction|open|XMLHttpRequest|location|sendBeacon|window\.open|eval|callApi|\.send)\b/.test(implementation));
    const info={callback:short||'OTHER',option:mode,role,third:arg||valueTag(command[2]||''),
      semantics:readSemantics(n,command,implementation,field),
      third_form:command[2]==='this'?'THIS':/^\$\(this\)$/.test(command[2]||'')?'JQUERY':/^(?:true|false)$/.test(command[2]||'')?'BOOLEAN':valueTag(command[2]||''),
      side:Number(n.hasAttribute('onmousedown')||n.hasAttribute('onmouseup')||n.hasAttribute('href')),
      direct_action:Number(!!implementation&&!activity),field_equal:Number(!!target&&command[0]===target),native_shape:Number(!!match),native_function:Number(typeof script==='function'),
      inline_ready:Number(typeof n.onclick==='function'),args:command.slice(0,7).map(v=>!v?'EMPTY':v==='this'?'SELF':v==='0'?'ZERO':v==='1'?'ONE':v===target?'FIELD_SUFFIX':valueTag(v))};
    const corroborated=word==='PINYIN_RIGHT'||word==='PINYIN_WRONG' ?
      !!info.semantics.third_quoted && !!info.semantics.word_in_provider && !!info.semantics.mutation &&
      info.semantics.attributes.includes(word) && !info.semantics.attributes.includes(word==='PINYIN_RIGHT'?'PINYIN_WRONG':'PINYIN_RIGHT') : true;
    if(!match || !corroborated || !activity || !target || target!==match[3] || info.side || !arg || !['FULL','ZERO'].includes(mode) ||
       !info.inline_ready || typeof script!=='function')return {info};
    return {info,option:mode,target:n,source:raw,max:match[5]};
  };
  // Evidence only: scan existing, directly bound score markup and already
  // resident native callbacks. No activation, evaluation of source, request,
  // external asset load or value write. Static hints cannot grant a control.
  function partialEvidence(section,owner,box){
    const handlerSource=Function.prototype.toString;
    const click=/^\s*(?:return\s+)?([A-Za-z_$]\w{0,50})\s*\(/;
    const near=[...owner.querySelectorAll('input,button,a,select,textarea,[role=button],[onclick],[ondblclick]')]
      .filter(n=>n!==box && n.closest('.mark_item,.mark_item1')===section &&
        !n.closest('dd,dt,pre,code,.mark_name,.stu_Answer,.student-answer,[contenteditable],.mark_comment')).slice(0,36);
    const textFields=near.filter(n=>n.matches('input[type=text],input[type=number],input:not([type]),textarea'));
    const decimal=el=>/^(?:any|0\.\d{1,3})$/i.test(el.getAttribute('step')||'') || el.inputMode==='decimal';
    // Structural hints only. A sibling editor is never itself a receipt.
    // Exclude controls delegated to another form and controls from answers.
    const editable=n=>!n.matches(':disabled') && !n.readOnly && n.form===box.form;
    const sameSlot=n=>n.closest('.mark_answer_score')===owner &&
      n.closest('.mark_answer')===box.closest('.mark_answer') && n.form===box.form;
    const candidates=textFields.filter(n=>sameSlot(n) && decimal(n) && editable(n) && visible(n));
    const scope={mode:trusted?'NATIVE_GRADE':'STATIC_INERT',
      decimal_editors:candidates.length,
      receipt_linked:candidates.filter(n=>n.getAttribute('aria-controls')===box.id).length,
      aggregate_editors:candidates.filter(n=>terms.includes(n)).length,
      disabled_peers:textFields.filter(n=>n.matches(':disabled')).length,
      foreign_form:textFields.filter(n=>n.form!==box.form).length};
    if(!trusted)return scope;
    const events=['onclick','ondblclick','onfocus','onblur','oninput','onchange','onkeyup','onkeydown'];
    const entry=[box,...near].filter(n=>events.some(k=>n.hasAttribute(k)));
    const names=new Set();
    for(const node of entry)for(const key of events){
      const name=click.exec(node.getAttribute(key)||'')?.[1];
      if(name && /(?:score|point|markItem|objective|blank)/i.test(name))names.add(name);
    }
    // A function from the native grading world can be inspected passively by
    // descriptor. Never dereference a window getter, call a handler, or send
    // arbitrary identifiers, source literals, selectors or record data out.
    const read=name=>{
      const d=Object.getOwnPropertyDescriptor(window,name);
      if(!d)return {state:'ABSENT'};
      if(!('value' in d))return {state:'ACCESSOR'};
      if(typeof d.value!=='function')return {state:'NON_FUNCTION'};
      const body=handlerSource.call(d.value);
      if(!body || body.length>100000 || /\[native code\]/.test(body))return {state:'OPAQUE'};
      const bit=re=>Number(re.test(body));
      return {state:'OBSERVED',
        objective:bit(/(?:obj[_-]?score|objectiveScore|totalScore|obj[_-]?mark)\b/i),
        subjective:bit(/(?:questionScore|markScoreItem)\b/i),
        blank:bit(/(?:\bmodify_?blank\b|blank(?:state|score|status)|[.'"](?:dui|cuo|right|wrong)['"])/i),
        editability:bit(/(?:\b(?:removeAttr|removeAttribute|attr|prop)\s*\(\s*['"](?:readonly|disabled)['"]|\.readOnly\s*=(?!=))/i),
        edit_input:bit(/(?:<input\b|\bcreateElement\s*\(\s*['"]input['"]|\bprompt\s*\(|\.focus\s*\()/i),
        decimal:bit(/\b(?:parseFloat|toFixed|Math\.round|toDecimal|numberFormat|roundNumber)\s*\(/i),
        aggregate:bit(/\b(?:tmpscore|calculateScore|markScoreItem|calcTotalScore|sumScore|totalScore|updateTotalScore)\b/i),
        side:bit(/\b(?:fetch|ajax|submit|submitForm|requestSubmit|post|saveScore|markAction|open|XMLHttpRequest|location|sendBeacon|eval|send)\b/i)};
    };
    const inline=[...names].slice(0,6).map(read);
    return {...scope,entry_events:events.map(k=>Number(box.hasAttribute(k))),step:Number(!!decimal(box)),
      peers:Math.min(12,textFields.length),writable:textFields.filter(editable).length,
      decimal_peers:textFields.filter(decimal).length,visible_peers:textFields.filter(visible).length,
      routes:Math.min(12,entry.length),overflow:Number(near.length===36 || names.size>6),
      local:inline,modify:read('modifyBlank'),alias:read('modify_blank'),update:read('updateObjectiveScore'),
      update_alias:read('update_objective_score'),subject:read('markScoreItem')};
  }
  const terms=[...document.querySelectorAll('.totalScore input[type="text"]')];
  const candidates=[...document.querySelectorAll('.mark_item,.mark_item1')].filter(el=>
    el.querySelectorAll('.mark_name').length===1 && el.querySelectorAll('.mark_answer').length===1);
  for(const [i,section] of candidates.slice(0,120).entries()){
    const slots=terms.filter(input=>section.contains(input));
    if(slots.length!==1 || !slots[0].readOnly)continue;
    const box=slots[0],owner=box.closest('.mark_answer_score')||box.closest('.totalScore')?.parentElement;
    const panel=section.querySelector('.mark_answer');
    if(!owner || !panel.contains(owner) || owner.closest('dd,pre,code,.mark_name,.stu_Answer,.student-answer,[contenteditable]'))continue;
    const operations=[...owner.querySelectorAll('li[onclick]')].filter(li=>!li.closest('dd,pre,code,.mark_name,.stu_Answer,.student-answer,[contenteditable]'));
    const pairs=operations.slice(0,3).map(li=>signatures(li,box));
    const blanks=[...panel.querySelectorAll('dd')].filter(dd=>dd.parentElement?.tagName==='DL' &&
      /(?:学生答案|学生作答|我的答案|我的作答|考生答案|考生作答)\s*[:：]/.test(dd.parentElement.querySelector(':scope > dt')?.textContent||''));
    const blankBindings=[],blankReceipts=[];
    const blankFacts=blanks.slice(0,16).map((dd,blankIndex)=>{
      // Only the provider's direct scoring widget, never arbitrary nested answer HTML.
      const widgets=[...dd.children].filter(el=>el.matches('div') && el.querySelectorAll(':scope > input[type=hidden]').length===2 &&
        el.querySelectorAll(':scope > div > ul > li[onclick]').length===2);
      if(widgets.length!==1)return {widgets:widgets.length};
      const widgetsHere=[...widgets[0].querySelectorAll(':scope > div > ul > li[onclick]')];
      const privateFields=[...widgets[0].querySelectorAll(':scope > input[type=hidden]')];
      const info=widgetsHere.map(m=>signatures(m,box).info);
      const active=privateFields[0].value;
      const roles=info.map(op=>op.semantics?.data?.map(d=>d.code).filter(c=>['RIGHT','WRONG'].includes(c))||[]);
      const paired=widgetsHere[0].parentElement===widgetsHere[1].parentElement &&
        !dd.closest('pre,code,.mark_name,.stu_Answer,.student-answer,[contenteditable],.mark_comment') &&
        widgetsHere.every((li,k)=>/^\s*(?:return\s+)?(?:modifyBlank|modify_blank)\s*\(\s*this\s*\)\s*;?\s*$/.test(li.getAttribute('onclick')||'') &&
          !info[k].side &&
          roles[k].length===1 && info[k].semantics.attributes.includes(roles[k][0]==='RIGHT'?'PINYIN_RIGHT':'PINYIN_WRONG') &&
          !info[k].semantics.attributes.includes(roles[k][0]==='RIGHT'?'PINYIN_WRONG':'PINYIN_RIGHT')) &&
        roles[0][0]!==roles[1][0] && /^(?:right|wrong)$/.test(active) &&
        privateFields.every(m=>!m.disabled && m.form===box.form) &&
        /score/i.test(privateFields[1].name||privateFields[1].id);
      // Read-only response rechecks run with provider scripts disabled.
      if(paired)blankReceipts.push({dd,widget:widgets[0],state:privateFields[0],score:privateFields[1]});
      const supported=paired && info.every(op=>!op.direct_action && op.native_function && op.inline_ready);
      if(supported)blankBindings.push({index:blankIndex+1,state:active,stateField:privateFields[0],scoreField:privateFields[1],
        dd,widget:widgets[0],score:privateFields[1].value,
        right:widgetsHere[roles.findIndex(r=>r[0]==='RIGHT')]});
      return {widgets:1,native_pair:Number(supported),options:info,
        item_data:[...widgets[0].attributes].filter(a=>a.name.startsWith('data-')||a.name==='data').slice(0,6)
          .map(a=>({grade:Number(/score|point|full|fraction/i.test(a.name)),shape:valueTag(a.value),word:codeTag(a.value)})),
        linkage:privateFields.map(h=>widgetsHere.map(w=>[...w.attributes].some(a=>
          a.name.startsWith('data-') && a.value && h.value===a.value)?1:0)),

        hidden:privateFields.map(m=>({name:/score/i.test(m.name||m.id)?'SCORE':/status|right|correct/i.test(m.name||m.id)?'STATE':'OTHER',
           shape:valueTag(m.value||''),state:m.value==='0'?'ZERO':m.value==='1'?'ONE':'OTHER',word:codeTag(m.value)}))};
    });
    const caps=section.querySelector('.mark_name').textContent.trim().slice(0,110).match(/(?:[（(【\s,，]|满分[：:]?)\s*(\d{1,3}(?:\.\d{1,2})?)\s*分(?:[）)】\s,，]|$)/);
    const maximum=caps?.[1];
    const literalMax=operations.map(el=>el.getAttribute('onclick')?.match(/^\s*(?:return\s+)?(?:updateObjectiveScore|update_objective_score)\s*\(\s*['"]?[1-9]\d{0,19}['"]?\s*,\s*['"]?(\d{1,3}(?:\.\d{1,3})?)['"]?\s*,/)?.[1]);
    const headers=section.querySelector('.mark_name')?.textContent.trim().slice(0,120).match(/\d{1,3}(?:\.\d{1,3})?\s*分/g)||[];
    const declarations=headers.map(v=>Number(v.replace(/\s*分$/,'')));
    const compareScore=v=>!v?'ABSENT':Number(v)===0?'ZERO':Number(v)===Number(maximum)?'DECLARED':declarations.includes(Number(v))?'HEADING':'OTHER';

    const hasUniqueId=!!box.id && document.querySelectorAll('[id]').length>0 &&
      [...document.querySelectorAll('[id]')].filter(el=>el.id===box.id).length===1;
    const distinctBinding=hasUniqueId && box.form===document.getElementById('form1') && box.name &&
      [...document.querySelectorAll('input')].filter(el=>el.name===box.name).length===1;
    const wrong=blankBindings.filter(widget=>widget.state==='wrong');
    // Some live pages hide the complete question until the item is expanded.
    // The renderer's readonly receipt cannot authorize any action. Require the
    // original platform menu, unique input and provider-verified item ceiling.
    const providerPair=pairs.length===2 && pairs.every(r=>r.info?.semantics?.word_in_provider &&
      ['PINYIN_RIGHT','PINYIN_WRONG'].includes(r.info.semantics.word) && r.info.semantics.mutation);
    const blankGroup=blanks.length>1 && blanks.length<=16 && blankReceipts.length===blanks.length &&
      blanks.every(el=>el.parentElement===blanks[0].parentElement) && blanks[0].parentElement.querySelectorAll(':scope > dd').length===blanks.length &&
      operations.length===0 && /填空题/.test(section.querySelector('.mark_name').textContent.slice(0,60));
    // The private score field has no proven write contract. Bind its exact
    // ordered representation as immutable evidence; never infer points from
    // its text, edit it or return any field contents. Only the state field
    // may transition, and it must be right in every slot on readback.
    const projection=()=>{
      const rows=blanks[0].parentElement?.querySelectorAll(':scope > dd');
      if(!rows || rows.length!==blankReceipts.length)return null;
      const parts=[];
      for(const [j,{dd,widget,state,score}] of blankReceipts.entries()){
        const fields=widget.querySelectorAll(':scope > input[type=hidden]');
        if(!dd.isConnected || rows[j]!==dd || widget.parentElement!==dd ||
           fields.length!==2 || fields[0]!==state || fields[1]!==score ||
           state.form!==box.form || score.form!==box.form || state.disabled || score.disabled ||
           !/^(?:right|wrong)$/.test(state.value) || !/score/i.test(score.name||score.id))return null;
        const values=[state.id,state.name,score.id,score.name,score.value];
        if(values.some(v=>typeof v!=='string' || v.length>256))return null;
        parts.push(values);
      }
      return JSON.stringify(parts);
    };
    let seal=null,baseline=null;
    if(blankGroup && (baseline=projection()) && window.crypto?.subtle){
      const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(baseline));
      if(projection()===baseline)seal=Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,'0')).join('');
    }
    const onlyBlank=!!seal && blankGroup && blankBindings.length===blanks.length && wrong.length>0;
    const baseValid=trusted && !box.disabled && distinctBinding &&
      box.type==='text' && !box.classList.contains('questionScore') && !owner.querySelector('.questionScore') &&
      /^\d{1,3}(?:\.\d{1,3})?$/.test(box.value) && Number(maximum)>0 && Number(box.value)<=Number(maximum) && declarations.length===1;
    const correctBlank=baseValid && onlyBlank && Number(box.value)<Number(maximum) &&
      (wrong.length===blanks.length ? Number(box.value)===0 : Number(box.value)>0);
    const positions=wrong.map(slot=>slot.index).join(',');
    const valid=correctBlank || baseValid && (visible(box)||providerPair) && !blanks.length &&
      operations.length===2 && operations[0].parentElement===operations[1].parentElement &&
      ['FULL','ZERO'].every(k=>pairs.filter(r=>r.option===k && Number(r.max)===Number(maximum)).length===1);
    diagnosis.push({question:i+1,menu:pairs.map(r=>r.info),enabled:Number(valid),blanks:blankFacts,
      ...(!selection && (trusted || window.name==='teacher-static-native-read') &&
          distinctBinding && box.form?.matches('form#form1') && box.closest('form')===box.form &&
          document.querySelectorAll('[id="form1"]').length===1 && owner.closest('.mark_item,.mark_item1')===section?
        {partial_probe:partialEvidence(section,owner,box)}:{}),
      source_limits:{header_points:headers.length,declared:maximum||null,options:literalMax.map(compareScore),
        equal:Number(literalMax.length===2 && !!literalMax[0] && literalMax[0]===literalMax[1]),
        same_as_header:literalMax.map(v=>Number(!!v && declarations.includes(Number(v)))),
        full_score_seen:Number(Number(box.value)===Number(maximum)),zero_seen:Number(Number(box.value)===0),
        physical:Number(visible(owner)),physical_root:Number(visible(section)),receipt_visible:Number(visible(box)),
        native_bound:Number(box.form===document.getElementById('form1')),named:Number(!!box.name),readonly:Number(box.readOnly)},

      checks:{grade:Number(trusted),visible:Number(visible(box)),bound_id:Number(hasUniqueId),named:Number(!!box.name),
        unique:Number(!!distinctBinding),cap:Number(!!maximum),pair:Number(operations.length===2),
        cap_matches:Number(pairs.length===2 && pairs.every(op=>Number(op.max)===Number(maximum))),
        base_valid:Number(!!baseValid),provider_pair:Number(!!providerPair),blank_pair:Number(!!onlyBlank),
        blank_target:correctBlank && wrong.length===1?wrong[0].index:null,
        ...(blankGroup?{blank_receipt:{count:blanks.length,all_right:blankReceipts.every(v=>v.state.value==='right'),
          wrong_positions:blankReceipts.flatMap((v,k)=>v.state.value==='wrong'?[k+1]:[]).join(','),blank_seal:seal,
          id:box.id,name:box.name,ceiling:maximum}}:{}),
        local_state:Number(!!box.value.trim() && Number(box.value)<=Number(maximum))}});

    if(!valid)continue;
    const binding={id:box.id,name:box.name,objective_menu:true,question:i+1,ceiling:maximum,
      ...(correctBlank?{blank_count:blanks.length,blank_seal:seal,...(wrong.length===1?{blank_position:wrong[0].index}:{blank_positions:positions})}:{})};
    const option={key:'f'+index+':o'+(i+1),label:'原生第'+(i+1)+'题'+(correctBlank?'第'+positions.replaceAll(',','、')+'空判对':'判分菜单'),purpose:'score',tag:'LI',type:'native-choice',
      writable:true,max:maximum,value:box.value,binding,platform_choices:correctBlank?[maximum]:['0',maximum],counts_toward_total:true};
    if(selection?.key===option.key){
      const fail=stage=>selection.diagnose?{stage}:deny();
      const same=Object.keys(selection.binding).length===Object.keys(binding).length && Object.entries(binding).every(([k,v])=>selection.binding[k]===v);
      if(!same || selection.before!==box.value || !option.platform_choices.includes(selection.value) ||
         Number(selection.before)===Number(selection.value))return fail("OBJECTIVE_STALE");
      let recheck;
      const untouched=terms.filter(t=>t!==box).map(t=>[t,t.value]);
      if(correctBlank){
        // The receipt and private fields are readback only. Each approved
        // position must still be the same native control after earlier clicks.
        const initial=blankBindings.map(w=>w.state);
        const provider=wrong.map(w=>[w.right.outerHTML,w.right.onclick]);
        let previous=Number(box.value),expectedText=box.value;
        const group=blanks[0].parentElement;
        // Never serialize the watched nodes or their values. The same DOM
        // references stay in this evaluation world until the route freeze ends.
        const failures=(target)=>{
          const slots=group.querySelectorAll(':scope > dd'),codes=new Set();
          if(!box.isConnected || box.disabled || !box.readOnly || box.value!==expectedText)codes.add('NATIVE_TOTAL');
          if(slots.length!==blanks.length)codes.add('COUNT');
          for(const [j,slot] of blankBindings.entries()){
            const side=slot===target?'TARGET':slot.state==='right'?'UNCHANGED':
              slot.index<target.index?'EARLIER':'LATER';
            const bad=part=>codes.add(side+'_'+part);
            if(!slot.dd.isConnected)bad('DETACHED');
            if(slots[j]!==slot.dd)bad('ORDER');
            if(slot.widget.parentElement!==slot.dd)bad('WIDGET');
            for(const [key,node,value] of [['STATE',slot.stateField,initial[j]],['SCORE',slot.scoreField,slot.score]]){
              if(node.parentElement!==slot.widget)bad(key+'_PARENT');
              if(node.form!==box.form)bad(key+'_FORM');
              if(node.disabled)bad(key+'_DISABLED');
              if(node.value!==value)bad(key+'_VALUE');
            }
          }
          // Check after the field-specific diagnostics, without weakening
          // them or allowing a changed private score to become a new baseline.
          if(!codes.size && projection()!==baseline)codes.add('BLANK_BINDING');
          for(const [node,value] of untouched){
            if(!node.isConnected)codes.add('NEIGHBOR_DETACHED');
            if(node.value!==value)codes.add('NEIGHBOR_VALUE');
          }
          return [...codes];
        };
        const report=(target,when,first,next,baseline)=>{
          const immediate=target.scoreField.value;
          return advance=>{
            const settled=failures(target);
            if(advance){
              if(first.length || settled.length || !next)return fail('BLANK_READBACK');
              return next();
            }
            const result={when:first.length?when:'SETTLED',first,settled,more:!!next};
            // Classify a refused target only. These comparisons never bind
            // a new score, reconcile a failed step or permit another click.
            if(when!=='BEFORE' && (first.includes('TARGET_SCORE_VALUE') || settled.includes('TARGET_SCORE_VALUE'))){
              const final=target.scoreField.value;
              const shape=v=>/^(true|false)$/i.test(v)?'BOOLEAN':valueTag(v);
              const units=v=>valueTag(v)==='NUMBER'?Math.round(Number(v)*1000):null;
              const points=units(final),before=units(target.score),total=units(box.value);
              const evidence=['data-score','data-mark'].map(k=>target.widget.getAttribute(k)).filter(v=>v!==null);
              const compare=n=>points===null || n===null?'UNAVAILABLE':points===n?'MATCH':'DIFFERENT';
              result.score={before:shape(target.score),immediate:shape(immediate),settled:shape(final),
                stable:immediate===final?'SAME':'CHANGED',
                hint:compare(evidence.length===1?units(evidence[0]):null),
                total_delta:compare(total===null?null:total-Math.round(baseline*1000)),
                field_delta:before===null || points===null || total===null?'UNAVAILABLE':
                  points-before===total-Math.round(baseline*1000)?'MATCH':'DIFFERENT'};
            }
            return result;
          };
        };
        // The next provider action stays in the original document. The host
        // must acknowledge a quiet, unchanged interval before each advance.
        const mark=step=>{
          const w=wrong[step];
          const before=failures(w);
          if(before.length && selection.watch)return report(w,'BEFORE',before);
          if(before.length || !w.right.isConnected || !w.widget.contains(w.right) ||
             w.right.outerHTML!==provider[step][0] || w.right.onclick!==provider[step][1])return fail("BLANK_NODE");
          const baseline=previous;
          w.right.click();
          initial[w.index-1]='right';
          expectedText=box.value;
          const after=failures(w);
          if(after.length)return selection.watch?report(w,'AFTER',after,null,baseline):fail("BLANK_READBACK");
          const current=Number(box.value);
          if(!box.isConnected || !box.readOnly || box.disabled || !/^\d{1,3}(?:\.\d{1,3})?$/.test(box.value) ||
             current<=previous || (step+1===wrong.length ? current!==Number(maximum) : current>=Number(maximum)))
            return fail("BLANK_SCORE");
          previous=current;
          if(!selection.watch)return true;
          const stable=box.value;
          const next=step+1<wrong.length ? ()=>{
            if(!box.isConnected || box.disabled || !box.readOnly || box.value!==stable)return fail('BLANK_SCORE');
            return mark(step+1);
          } : null;
          return report(w,'SETTLED',[],next,baseline);
        };
        if(wrong.length>1 && !selection.watch)return fail('BLANK_NODE');
        recheck=mark(0);
        if(selection.watch || recheck!==true)return recheck;
      }else{
        const entry=pairs.find(r=>r.option===(selection.value==='0'?'ZERO':'FULL'));
        if(!entry?.target?.isConnected || entry.target.getAttribute('onclick')!==entry.source)return fail("OBJECTIVE_NODE");
        entry.target.click();
      }
      if(untouched.some(([el,v])=>!el.isConnected || el.value!==v))return fail("OBJECTIVE_NEIGHBOR");
      if(box.value.trim()==='' || Number(box.value)!==Number(selection.value) || !box.readOnly || !box.isConnected)return fail("OBJECTIVE_VALUE");
      return recheck||true;
    }
    items.push(option);
  }
  if(selection?.diagnose)return {stage:'OBJECTIVE_UNAVAILABLE'};
  if(selection)throw deny();
  return {items,diagnosis};
}
async function inspectOnce(page, context, role, generation) {
  if (loginPage(page)) throw new BridgeError('LOGIN_REQUIRED', 'The role browser is on a login page; complete login there');
  const frames = [];
  const originalFrames = page.frames();
  const originalURLs = originalFrames.map(frame => frame.url());
  for (const [index, frame] of originalFrames.entries()) {
    if (!allowed(frame.url())) continue;
    await frame.waitForLoadState('domcontentloaded', {timeout:3000});
    const data = readers.frameData(await frame.evaluate(({index, role}) => {
      const text = s => String(s || '').replace(/\s+/g, ' ').trim();
      const visible = el => !!el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
      const teacherReview = role === 'teacher' && /^\/mooc2-ans\/work\/library\/review-work\/?$/.test(location.pathname);
      const numeric = value => /^(?:\d+(?:\.\d+)?|\.\d+)$/.test(String(value || '').trim()) ? String(value).trim() : null;
      // The objective grade menu belongs to the score panel, never the
      // submitted answer or a generic "edit" link. Inspect literal attributes
      // only. Do not activate handlers, reveal IDs or manufacture input fields.
      function objectiveReviewLayout(){
        const valueKind=raw=>/^\d{1,20}$/.test(raw)?'INTEGER':/^\d{1,3}\.\d{1,4}$/.test(raw)?'DECIMAL':!raw?'EMPTY':'OTHER';
        const keyRole=raw=>(raw||'').replace(/\d+/g,'').replace(/[^a-z]/gi,'').toLowerCase();
        const known=['score','workscore','workanswerscore','questionscore','scores','inputscore','objscore','objective','questionid','answerid','workanswerid','itemid','questiontype','markscore','status','workid'];
        const family=raw=>known.includes(keyRole(raw))?keyRole(raw):raw?'OTHER':'NONE';
        const category=n=>{
          const txt=text(n.innerText||n.textContent||n.title||'').replace(/[\s：:]/g,'');
          if(/^(?:点击)?(?:修改|更改|更改得分|修改得分|修改分值|改分)$/.test(txt))return 'EDIT';
          if(/^(?:全对|正确|满分|对|判对|给满分)$/.test(txt))return 'FULL';
          if(/^(?:全错|错误|零分|错|判错|给零分)$/.test(txt))return 'ZERO';
          if(/^(?:半对|半分|部分正确|部分得分)$/.test(txt))return 'PART';
          if(/^[0-9]{1,3}(?:\.\d{1,3})?分?$/.test(txt))return 'POINTS';
          return txt?'OTHER':'NONE';
        };
        const terms=[...document.querySelectorAll('.totalScore input[type="text"]')];
        const sections=[...document.querySelectorAll('.mark_item,.mark_item1')].filter(el=>
          el.querySelectorAll('.mark_name').length===1 && el.querySelectorAll('.mark_answer').length===1);
        const items=sections.slice(0,120).map((section,index)=>{
          const fields=terms.filter(t=>section.contains(t));
          if(fields.length!==1)return {question:index+1,count:fields.length,role:'UNPAIRED'};
          const box=fields[0],area=box.closest('.totalScore'),panel=box.closest('.mark_answer_score');
          const owner=panel || area?.parentElement;
          if(!owner || !section.contains(owner) || owner.closest('.stu_Answer,.student-answer,.mark_name,dd,pre,code,[contenteditable]'))
            return {question:index+1,count:1,role:'OUTSIDE'};
          const hidden=[...section.querySelectorAll(':scope > input[type=hidden]')];
          const shape=(token)=>{
            const tokenValue=token.trim().replace(/^(['"])([\w.-]+)\1$/,'$2');
            if(tokenValue==='this')return 'SELF';
            if(tokenValue==='event')return 'EVENT';
            if(tokenValue==='true'||tokenValue==='false')return 'BOOL';
            if(tokenValue==='0'||tokenValue==='1')return tokenValue==='0'?'ZERO':'ONE';
            if(tokenValue && tokenValue===box.id)return 'FIELD';
            if(tokenValue && tokenValue===section.id)return 'SECTION';
            if(/^\d{1,20}$/.test(tokenValue) && (box.id||'').match(/\d+/g)?.includes(tokenValue))return 'FIELD_SUFFIX';
            if(tokenValue && hidden.some(el=>el.value===tokenValue))return 'LOCAL_HIDDEN';
            return valueKind(tokenValue);
          };
          const describe=el=>{
            const source=el.getAttribute('onclick')||'';
            const call=/^\s*(?:return\s+)?([\w$]{1,40})\s*\(([^()]*)\)\s*;?\s*$/.exec(source);
            const fn=call?.[1]||'';
            const parts=fn.replace(/([a-z])([A-Z])/g,'$1_$2').toLowerCase().split(/[_$]/)
              .filter(s=>['mark','work','score','set','edit','update','show','answer','correct','item','change','type','question','modify','judge','answer','right','wrong','full','select','choose','add','save','submit','detail','objective','question','obj','total','check','point','reset','redo','status','edit','result','change','state','option'].includes(s));
            const knownName=/^(?:markScoreItem|changeScore|changeScoreItem|updateScore|modifyScore|modifyQuestionScore|setScore|editScore|scoreChange|markScore|correctScore|updateQuestionScore|showScore|showScoreBox|changeMark|showMark|changeQuestionScore|giveScore|judgeScore|rightOrWrong)$/;
            return {tag:el.localName,visible:visible(el),label:category(el),inline:!!source,scope:el.closest('.totalScore')?'TOTAL':'PANEL',
              callback:knownName.test(fn)?fn:parts.join('_')||(!source?'NO_INLINE':!call?'COMPLEX':'OTHER'),
              args:call && call[2].trim()?call[2].split(',').slice(0,10).map(shape):[],
              event:!!(el.getAttribute('onmousedown')||el.getAttribute('onmouseup')),
              handler_active:!!call && typeof Object.getOwnPropertyDescriptor(window,fn)?.value==='function',
              href:!el.hasAttribute('href')?'NONE':/^(?:#|javascript:\s*(?:;|void\s*\(\s*0\s*\)\s*;?)?)?$/i.test(el.getAttribute('href').trim())?'INERT':'ROUTE'};
          };
          return {question:index+1,count:1,role:box.matches('.questionScore')?'SUBJECTIVE':box.readOnly?'READONLY':'OTHER',
            field:{id:family(box.id),name:family(box.name),disabled:box.disabled,visible:visible(box),focus_handler:!!box.getAttribute('onfocus'),
              blur_handler:!!box.getAttribute('onblur'),score_handler:/^\s*markScoreItem\(\s*this\s*,\s*\d+(?:\.\d+)?\s*\)\s*;?\s*$/.test(box.getAttribute('onblur')||''),
              score_state:!box.value?'EMPTY':Number(box.value)===0?'ZERO':Number(box.value)>0?'POSITIVE':'OTHER',max_attribute:!!numeric(box.max)},
            panel:!!panel,panel_in_answer:!!owner.closest('.mark_answer'),direct_hidden:hidden.map(n=>family(n.name||n.id)).slice(0,5),
            label:area?.parentElement?.querySelector('span')?category(area.parentElement.querySelector('span')):'NONE',
            items:[...owner.querySelectorAll('a,[onclick],button,[role=button],li,span[title]')].filter(n=>
              !n.closest('dd,pre,code,.mark_name,.stu_Answer,.student-answer,[contenteditable]')).slice(0,10).map(describe)};
        });
        return {terms:terms.length,sections:sections.length,items};
      }
      const fields = [...document.querySelectorAll('input,textarea,[contenteditable="true"]')]
        .filter(el => visible(el) && !/^(password|hidden|file|button|submit|reset)$/i.test(el.type || ''));
      const controls = fields.map((el, n) => {
        const labels = [...(el.labels || [])].map(l => text(l.innerText)).join(' ');
        const label = text([labels, el.getAttribute('aria-label'), el.placeholder, el.name, el.id].filter(Boolean).join(' '));
        const purpose = role === 'teacher' ? (/comment|remark|评语|批语|评阅意见/i.test(label) ? 'comment' :
          /score|(?:^|\W)mark(?:\d|\W|$)|得分|评分|分数/i.test(label) ? 'score' : 'other') : 'answer';
        let maximum = el.max || null;
        if (teacherReview && el.matches('.questionScore')) {
          const rule = /^\s*markScoreItem\s*\(\s*this\s*,\s*(\d+(?:\.\d+)?)\s*\)\s*;?\s*$/.exec(el.getAttribute('onblur') || '');
          maximum = maximum || (rule ? rule[1] : null);
        }
        if (teacherReview && el.id === 'tmpscore') maximum = maximum || numeric(document.getElementById('fullScore')?.value);
        return {key: `f${index}:c${n}`, label, tag: el.tagName, type: el.type || 'richtext',
          value: el.isContentEditable ? el.innerText : /^(radio|checkbox)$/i.test(el.type) ? String(el.checked) : el.value, max: maximum, purpose,
          ...(teacherReview ? {binding:{id:el.id || null,name:el.name || null},review_total:el.id === 'tmpscore',counts_toward_total:el.matches('.totalScore input[type="text"]')} : {}),
          writable: !el.disabled && !el.readOnly && (!teacherReview || purpose !== 'score' || !!maximum) && (role !== 'student' || !!el.closest('.questionLi,.TiMu,.singleQuesId'))};
      });
      if (role === 'student' && window.UE?.instants) {
        Object.values(window.UE.instants).forEach((ed,n) => {
          if (ed.container?.closest('.questionLi,.TiMu,.singleQuesId')) controls.push({
            key:`f${index}:e${n}`,label:ed.key || ed.container.id || `essay ${n+1}`,
            tag:'UEditor',type:'richtext',value:ed.getContentTxt(),max:null,purpose:'answer',writable:true});
        });
      }
      if (teacherReview && window.UE?.instants) {
        Object.values(window.UE.instants).forEach((ed,n) => {
          const source = document.getElementById(ed.key);
          if (source?.tagName !== 'TEXTAREA' || !ed.isReady || !ed.container || !/^(?:answer|comment)\d+$/.test(ed.key)) return;
          let scope = ed.container.parentElement, preview = null;
          for (let depth=0; scope && depth<5; depth++,scope=scope.parentElement) {
            const candidate = scope.querySelector('.kark_comment_text');
            if (candidate && visible(candidate) && scope.querySelectorAll('.edui-editor').length === 1 && scope.contains(source)) { preview=candidate;break; }
          }
          if (!preview || (!ed.key.startsWith('comment') && !ed.container.closest('.kark_comment_box'))) return;
          controls.push({key:`f${index}:e${n}`,label:`${ed.key.startsWith('comment')?'作业批语':'题目批语'} ${ed.key}`,
            tag:'UEditor',type:'richtext',value:ed.getContentTxt(),max:null,purpose:'comment',
            writable:!source.disabled && !source.readOnly,binding:{id:source.id,name:source.name,editor_key:ed.key,teacher_comment:true}});
        });
      }
      const actions = [...document.querySelectorAll('button,input[type="button"],input[type="submit"],a')]
        .filter(visible).map((el, n) => {
          const label = text(el.innerText || el.value).replace(/\s/g, '');
          let kind = null;
          let native = null;
          if (role === 'teacher') {
            if (/^(保存批阅|保存评分|保存|提交批阅|提交评分|批阅完成|完成批阅)$/.test(label)) kind = 'grade';
            if (/^(退回重做|打回重做|退回)$/.test(label)) kind = 'return';
            const submit = teacherReview && /^\s*(?:return\s+)?markAction\s*\(\s*([01])\s*\)\s*;?\s*$/.exec(el.getAttribute('onclick') || '');
            if (submit && !el.closest('.mark_item1,.questionLi,.TiMu,.singleQuesId,.kark_comment_box,.edui-editor') && label === (submit[1] === '1' ? '提交' : '提交并进入下一份')) {
              const form=document.getElementById('form1');
              let target=null;try {target=new URL(form?.getAttribute('action')||'',location.href);}catch{}
              if (form && target?.origin===location.origin) {
                kind='grade';native={handler:'markAction',mode:Number(submit[1]),after_submit:submit[1] === '1' ? 'stay' : 'next',submit_origin:target.origin,submit_path:target.pathname};
              }
            }
          } else {
            if (/^(暂存|暂时保存|保存草稿)$/.test(label)) kind = 'draft';
            if (/^(提交|提交作业|确认提交)$/.test(label)) kind = 'submit';
          }
          if (el.disabled || el.getAttribute('aria-disabled') === 'true' || el.classList.contains('disabled')) kind=null;
          return {key: `f${index}:a${n}`, label, kind,...(native ? {native} : {})};
        }).filter(a => a.kind);
      const links = [...document.querySelectorAll('a[href]')].filter(visible)
        .map(a => ({label: text(a.innerText || a.title), url: a.href})).filter(a => a.label).slice(0, 1000);
      const images = [...document.querySelectorAll('.questionLi img,.TiMu img,.singleQuesId img')]
        .filter(visible).map(i => ({alt: i.alt, url: i.src})).slice(0, 200);
      const code_blocks=[...document.querySelectorAll('pre,code')].filter(el=>visible(el)&&!(el.tagName==='CODE'&&el.closest('pre'))).map(el=>(el.innerText||el.textContent||'').slice(0,50000)).slice(0,100);
      let rows = [];
      if (role === 'student' && location.pathname === '/mooc2/work/list') {
        rows = [...document.querySelectorAll('li[data][onclick]')].filter(el=>visible(el) &&
          /^goTask\(\s*this\s*\)\s*;?$/.test(el.getAttribute('onclick').trim())).slice(0,1000)
          .map(el=>({label:text(el.querySelector('.right-content .overHidden2')?.innerText || el.innerText),
            data:el.getAttribute('data')}));
      }
      if (role === 'student' && location.pathname === '/mooc2-ans/mycourse/studentcourse' &&
          typeof window.toOld === 'function') {
        const source = Function.prototype.toString.call(window.toOld);
        if (source.includes('/mycourse/studentstudy?chapterId=') && /\bvar fanyaVersion\s*=\s*0\s*;/.test(source)) {
          const enc = /\bvar enc\s*=\s*"([a-f0-9]{32})"\s*;/i.exec(source)?.[1];
          const cpi = /\bvar cpi\s*=\s*(\d{1,20})\s*;/.exec(source)?.[1];
          const origin = window.ServerHost?.mooc1Domain;
          rows = [...document.querySelectorAll('div.chapter_item[onclick]')].filter(visible).slice(0,1000)
            .map(el=>({label:text(el.title || el.innerText),handler:el.getAttribute('onclick').trim(),enc,cpi,origin}));
        }
      }
      return JSON.stringify({index, title: document.title, text: text(document.body?.innerText).slice(0,120000), code_blocks, controls, actions, links, images, rows,
        ...(teacherReview ? {objective_layout:objectiveReviewLayout(),review_limits:{full_score:numeric(document.getElementById('fullScore')?.value),passing_score:numeric(document.getElementById('passingStandard')?.value),total_score:document.getElementById('tmpscore')?.value,
          total_terms:[...document.querySelectorAll('.totalScore input[type="text"]')].map(el=>({id:el.id,name:el.name,value:el.value})),
          required_scores:[...document.querySelectorAll('.mark_answer_score .questionScore')].map(el=>({id:el.id,name:el.name,value:el.value}))},review_status:document.getElementById('status')?.value || null} : {})});
    }, {index, role}), value=>value.index===index && ['links','images','rows','controls','actions'].every(k=>Array.isArray(value[k])));
    data.url = frame.url();
    if(index===0 && role==='teacher' && data.review_limits){
      const menus=await frame.evaluate(objectiveMenu,{index});
      data.controls.push(...menus.items);
      data.objective_menus=menus.diagnosis;
    }
    if (role === 'teacher' && teacherWorkList(page,frame)) {
      data.assignment_structure = readers.frameData(await frame.evaluate(assignmentStructure,publicReviewFields),
        value=>Array.isArray(value.nodes) && Array.isArray(value.review));
      data.assignment_list = (await assignmentList(page,frame)).summary;
    }
    // Task links require the row's course, class, cpi and origin checks below.
    // A generic anchor is not proof of that binding, even on an official host.
    data.links = data.links.filter(l => readURL(l.url) && !taskURL(new URL(l.url)));
    if (role === 'student') data.links.push(...studentLinks(data.url,data.rows));
    delete data.rows;
    data.images = data.images.map(image => {try {const u=new URL(image.url);return {...image,url:u.origin+u.pathname};}catch{return {alt:image.alt};}});
    if (role === 'student') {
      const source = fs.readFileSync(__dirname + '/upstream/extract_questions.js', 'utf8');
      data.questions = readers.frameData(await frame.evaluate(new Function('return JSON.stringify((' + source + ')())')),
        value=>Array.isArray(value.questions));
    }
    frames.push(data);
  }
  if (originalFrames.some(frame => frame.isDetached()) ||
      JSON.stringify(originalURLs) !== JSON.stringify(page.frames().map(frame => frame.url()))) {
    throw new BridgeError('PAGE_NOT_READY', 'Frames changed while reading; no write was attempted');
  }
  if(role==='teacher' && await frozenTeacherPage(page))for(const frame of frames){
    frame.actions=[];
    for(const field of frame.controls)field.writable=false;
    frame.inert_native_review=true;
  }
  const identity = await session(context,page);
  const receiptRequired=role==='teacher' && new URL(page.url()).pathname==='/mooc2-ans/work/library/review-work' &&
    await page.evaluate(()=>window.name==='teacher-live-native-grade');
  const result = {...(receiptRequired?{native_receipt_required:true}:{}),url: page.url(), page_id:await readers.pageId(page), role, session: identity, frames,
    resources:[...readers.publicResources(await readers.resources(page,role,identity)),
      ...await readers.playerResources(page,role,generation,identity)]};
  // Exclude signed URLs and navigation text that can include unrelated dynamic notices.
  // Include visible text and exact writable/action structure: stale evidence must fail closed.
  result.fingerprint = hash({url: result.url, page_id:result.page_id, session: identity,
    resources:result.resources.map(r=>r.resource_id),
    frames: frames.map(f => ({index:f.index,text:f.text,code_blocks:f.code_blocks,controls:f.controls,actions:f.actions,...(f.review_limits ? {review_limits:f.review_limits,review_status:f.review_status} : {})}))});
  return result;
}
async function inspect(page, context, role, generation) {
  for (let attempt = 0; attempt < 3; attempt++) {
    try { return await inspectOnce(page,context,role,generation); }
    catch (error) {
      if (!transientFrame(error) && error.code !== 'PAGE_NOT_READY') throw error;
      if (attempt === 2) throw new BridgeError('PAGE_NOT_READY', 'Frames are still navigating; retry the read after the page settles');
      await page.waitForTimeout(150);
    }
  }
}
function coursePortalURL(page,raw) {
  return allowed(raw) && familyOf(raw)===familyOf(page.url()) &&
    /^\/visit\/interaction\/?$/.test(new URL(raw).pathname);
}
function coursePortal(page, frame) {
  return coursePortalURL(page,frame.url());
}
async function readViewReady(page, view) {
  for (const frame of page.frames()) {
    if (!allowed(frame.url())) continue;
    const path = new URL(frame.url()).pathname;
    try {
      const state = readers.frameData(await frame.evaluate(() => JSON.stringify({
        text: String(document.body?.innerText || '').replace(/\s+/g,' '),
        chapterRows: [...document.querySelectorAll('.chapter_item')].some(el=>el.getClientRects().length),
        links: [...document.querySelectorAll('a[href]')].filter(a => a.getClientRects().length)
          .map(a => a.href).slice(0,1000)
      })),value=>typeof value.text==='string' && Array.isArray(value.links));
      if (view === 'courses' && coursePortal(page,frame) && state.text.includes('我学的课') && state.text.includes('我教的课')) return true;
      if (view === 'courses' && (state.links.some(url => readURL(url) && /\/visit\/stucoursemiddle|\/mycourse\/(?:studentcourse|teachercourse)(?:\/|$)|\/course\/isNewCourse/i.test(new URL(url).pathname)) ||
          /暂无课程|还没有课程|没有加入任何课程|课程列表为空/.test(state.text))) return true;
      if (view === 'chapters' && path === '/mooc2-ans/mycourse/studentcourse' &&
          (state.chapterRows || /暂无章节|没有章节|章节列表为空/.test(state.text))) return true;
      if (view === 'assignments' && (/\/(?:work|workmark)\/(?:list|stuwork|worklist|mywork)(?:\/|$)/i.test(path) ||
          /暂无作业|没有作业|作业列表为空|作业名称|作业截止时间/.test(state.text))) return true;
    } catch (error) { if (!transientFrame(error)) throw error; }
  }
  return false;
}
// The portal delegates clicks to plain tab labels. Never expose them as write actions.
async function openTaughtCourses(page, shape) {
  const matches = [];
  for (const frame of page.frames()) {
    if (!coursePortal(page,frame)) continue;
    const tabs = frame.getByText(/^\s*我教的课(?:\s*[（(]?\d+[）)]?)?\s*$/);
    for (const tab of await tabs.elementHandles()) {
      if (!await tab.isVisible()) continue;
      const safe = await tab.evaluate(el => {
        if (location.pathname.replace(/\/$/,'') !== '/visit/interaction' ||
            !document.body.innerText.includes('我学的课') ||
            el.closest('form,input,textarea,[contenteditable="true"],.chapter_item,.questionLi,.TiMu,.singleQuesId') ||
            el.querySelector('a[href],button,input,textarea,form')) return false;
        const button = el.closest('button');
        if (button && (button.form || button.disabled || button.type === 'submit' && button.hasAttribute('type'))) return false;
        const anchor = el.closest('a[href]');
        return !anchor || anchor.getAttribute('href') === '#' || /^javascript:\s*(?:void\(0\);?)?$/i.test(anchor.getAttribute('href'));
      });
      if (safe) matches.push(tab);
    }
  }
  if (matches.length > 1) throw new BridgeError('NAVIGATION_AMBIGUOUS','Multiple teaching tabs are visible; inspect the course page');
  if (!matches.length) throw new BridgeError('NAVIGATION_NOT_FOUND','Open the native course list and inspect its teaching tab');
  const tab = matches[0];
  await tab.click({timeout:5000});
  // A selected tab can precede its asynchronous list. Confirm only a visible
  // panel explicitly tied to the selected teaching tab, never the old list.
  const deadline = Date.now()+5000;
  while (Date.now() < deadline) {
    if (loginPage(page)) throw new BridgeError('LOGIN_REQUIRED','Teaching tab requires authentication');
    try {
      const evidence = readers.frameData(await tab.evaluate(el => {
        const visible = node => !!node?.getClientRects().length && getComputedStyle(node).visibility === 'visible' &&
          (!node.checkVisibility || node.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}));
        const state = {selected:false, binding:'none', visible:false, loading:false,
          teacher_badge:false, student_badge:false, course_link:false};
        const tabs=el.closest('[role="tab"],li,[aria-controls]') || el;
        state.aria_tab=tabs.hasAttribute('role') && tabs.getAttribute('role')==='tab';
        state.has_controls=tabs.hasAttribute('aria-controls');
        state.has_target=tabs.hasAttribute('data-target') || tabs.hasAttribute('data-tab');
        state.has_teacher_mark=/(?:^|\s)教(?:\s|$)/.test(document.body.innerText);
        const report = (url='',empty=false) => JSON.stringify({state,url,empty});
        const exact = /^我教的课(?:\s*[（(]?\d+[）)]?)?$/;
        const marker = '[aria-selected="true"],[aria-current="page"],.active,.current,.cur,.on,.selected';
        const selected = el.closest(marker);
        if (!el.isConnected || !visible(el) || !selected || !exact.test(selected.innerText.trim()) ||
            selected.closest('[aria-selected="false"]')) return report();
        state.selected=true;
        const owner = tabs===el && !el.hasAttribute('aria-controls') && !el.matches('[role="tab"],li') ? selected : tabs;
        const siblings = [...owner.parentElement.children].filter(node=>visible(node) &&
          /^我学的课(?:\s*[（(]?\d+[）)]?)?$/.test(node.innerText.trim()));
        if (siblings.length !== 1 || siblings[0].matches(marker) || siblings[0].querySelector(marker)) {
          state.binding='conflict';
          return report();
        }
        const controls=owner.getAttribute('aria-controls');
        const panels = controls ? [...document.querySelectorAll('[id]')].filter(n=>n.id===controls) :
          [...document.querySelectorAll('[role="tabpanel"][aria-labelledby]')].filter(n=>
            owner.id && n.getAttribute('aria-labelledby')===owner.id);
        if (panels.length !== 1 || panels[0].contains(el) || panels[0].contains(siblings[0]) ||
            (panels[0].id && siblings[0].getAttribute('aria-controls')===panels[0].id)) {
          state.binding=panels.length ? 'conflict' : 'none';
          // Unknown templates remain unconfirmed. Only fixed structural flags
          // leave this frame; never return provider attributes, labels or URLs.
          if (!controls && !panels.length) {
            const shown = n => visible(n) && !n.closest('[aria-hidden="true"],[hidden],[inert]');
            const nodes=[...document.querySelectorAll('span,i,b,em,strong,small,div,a,li,p,button')];
            const leaves=nodes.filter(n=>!n.childElementCount && shown(n));
            const marks=leaves.filter(n=>n.innerText.trim()==='教');
            const enrolled=leaves.filter(n=>n.innerText.trim()==='学');
            const archives=leaves.filter(n=>n.innerText.trim()==='已删除课程');
            const links=[...document.querySelectorAll('a[href]')].filter(n=>shown(n) &&
              /^\/(?:mycourse\/teachercourse|course\/isNewCourse|mooc2-ans\/mycourse\/tch)\/?$/i.test(n.pathname));
            const count=list=>Math.min(2,list.length);
            const info=state.unbound={teacher_marks:count(marks),student_marks:count(enrolled),
              native_links:count(links),archive_entries:count(archives),visible_panels:count([...document.querySelectorAll('[role="tabpanel"]')].filter(shown)),
              tab_has_id:!!owner.id, paired_tab_ids:!!(owner.id && siblings[0].id && owner.id!==siblings[0].id),
              same_card:false, archive_in_panel:false, archive_in_scope:false, container:'none', tab_relation:'none', busy:false};
            if (!marks.length || marks.length>100 || links.length>300) return report();
            // The narrowest candidate groups the visible marks and native course
            // links without including either role tab or unrelated document text.
            for (let box=marks[0].parentElement;box && box!==document.body && !box.contains(owner);box=box.parentElement) {
              if (!shown(box) || !marks.every(n=>box.contains(n)) || (links.length && !links.some(n=>box.contains(n)))) continue;
              info.container=box.matches('li,article,[role="listitem"]')?'card':box.matches('ul,ol,[role="list"]')?'list':'other';
              info.same_card=marks.every(mark=>{
                const row=mark.closest('li,article,[role="listitem"]');
                return !!row && box.contains(row) && links.some(link=>row.contains(link));
              });
              info.archive_in_panel=archives.length===1 && box.contains(archives[0]);
              info.busy=!!box.closest('[aria-busy="true"]') || /加载中|正在加载/.test(box.innerText);
              for (let scope=box;scope && !scope.contains(owner) && scope!==document.body;scope=scope.parentElement) {
                if (archives.length===1 && scope.contains(archives[0])) info.archive_in_scope=true;
                if (scope.previousElementSibling===owner.parentElement) {
                  info.tab_relation='next';
                  // Diagnose the legacy adjacent list without inferring ownership
                  // from sibling order. Keep all comparisons inside the frame.
                  const local=links.filter(link=>scope.contains(link));
                  const rows=marks.map(mark=>{
                    let node=mark;
                    for (let depth=0;node && node!==scope && depth<8;depth++,node=node.parentElement) {
                      if (node.matches('form,[contenteditable="true"]') || node.contains(owner)) return null;
                      if (!local.some(link=>node.contains(link))) continue;
                      if (marks.filter(m=>node.contains(m)).length!==1) return null;
                      return node;
                    }
                    return null;
                  });
                  const cards=rows.filter(Boolean);
                  const pair=owner.parentElement;
                  const other=siblings[0];
                  const byLabel=scope.getAttribute('aria-labelledby');
                  const peer=scope.nextElementSibling;
                  const linked=(node,id)=>!!id && !!node && (node.getAttribute('aria-labelledby')===id ||
                    ['data-for','data-tab','data-id','data-type'].some(k=>node.getAttribute(k)===id));
                  const roleHints=(node,pattern)=>!!node && pattern.test([node.id,...node.classList].join(' '));
                  info.adjacent={
                    exclusive:pair.querySelectorAll(marker).length===1 && !other.matches(marker),
                    visible:shown(scope),busy:!!scope.closest('[aria-busy="true"]') || /加载中|正在加载/.test(scope.innerText),
                    all_links_local:local.length===links.length && !!local.length,
                    rows_distinct:cards.length===marks.length && new Set(cards).size===marks.length,
                    one_link_per_row:cards.length===marks.length && cards.every(row=>local.filter(link=>row.contains(link)).length===1),
                    common_list:cards.length===marks.length && cards.every(row=>row.parentElement===cards[0].parentElement),
                    student_in_scope:enrolled.some(n=>scope.contains(n)),
                    archive_in_tabs:archives.length===1 && pair.contains(archives[0]),
                    native_label:byLabel ? (byLabel===owner.id?'teacher':byLabel===other.id?'student':'other') : 'none',
                    owner_ref:linked(scope,owner.id), peer_ref:linked(scope,other.id),
                    hidden_peer:!!peer && !shown(peer), paired_peer:!!peer && !shown(peer) && linked(peer,other.id),
                    teacher_hint:roleHints(scope,/(?:teach|tch)/i), student_hint:roleHints(scope,/(?:stu|learn)/i),
                    editable_course:local.some(a=>a.pathname==='/course/isNewCourse' && new URL(a.href).searchParams.get('edit')==='true'),
                    named_link:local.some(a=>a.innerText.trim()), both_ids_unique:!!owner.id && !!other.id &&
                      [owner,other].every(tab=>[...document.querySelectorAll('[id]')].filter(n=>n.id===tab.id).length===1)
                  };
                  break;
                }
                if (scope.parentElement===owner.parentElement.parentElement) info.tab_relation='sibling';
              }
              break;
            }
          }
          return report();
        }
        state.binding=controls?'controls':'labelledby';
        const panel=panels[0];
        state.visible=visible(panel) && !panel.closest('[aria-hidden="true"]');
        if (!state.visible) return report();
        state.loading=!!panel.closest('[aria-busy="true"]') || /加载中|正在加载/.test(panel.innerText);
        if (state.loading) return report();
        const badges=[...panel.querySelectorAll('span,i,b,em,strong,small,div')].filter(visible);
        state.teacher_badge=badges.some(n=>n.innerText.trim()==='教');
        state.student_badge=badges.some(n=>n.innerText.trim()==='学');
        if (state.student_badge) return report();
        const link=[...panel.querySelectorAll('a[href]')].find(a=>visible(a) &&
          a.innerText.trim() && /^\/(?:mycourse\/teachercourse|course\/isNewCourse)\/?$/i.test(a.pathname));
        state.course_link=!!link;
        const empty=!link && !state.teacher_badge && /^(暂无课程|还没有课程|没有创建任何课程|课程列表为空|暂无授课课程)$/.test(panel.innerText.trim());
        return report(link?.href || '',empty);
      }),v=>v.state && typeof v.url==='string' && typeof v.empty==='boolean');
      Object.assign(shape,evidence.state);
      if (evidence.empty || (evidence.url && familyOf(evidence.url)===familyOf(page.url()) && readURL(evidence.url))) return true;
    } catch (error) {
      if (!transientFrame(error)) throw error;
      return false;
    }
    await page.waitForTimeout(150);
  }
  return false;
}
async function clickNavigation(page, label, frames=page.frames()) {
  const exact = new RegExp('^\\s*' + label + '(?:\\s*[（(]?\\s*\\d+\\s*[）)]?)?\\s*$');
  for (const frame of [...frames].reverse()) {
    if (!allowed(frame.url())) continue;
    // Prefer semantic navigation; onclick div/li/span are used by real course shells.
    for (const selector of ['a,button,[role="tab"],[role="menuitem"],[role="link"]', 'li[onclick],div[onclick],span[onclick]']) {
      try {
        // hasText includes hidden duplicates in the real course sidebar.
        // Use it only to narrow candidates, then match the visible label.
        const candidates = frame.locator(selector).filter({hasText:label});
        const visible = [];
        for (let index=0; index < Math.min(await candidates.count(),50); index++) {
          const candidate = candidates.nth(index);
          if (!await candidate.isVisible()) continue;
          if (!exact.test(await candidate.innerText())) continue;
          // A lesson, assignment or submit control may have the same visible
          // name as a menu. Reject nested targets as well as the row itself.
          const href = await candidate.evaluate(el => {
            if (el.closest('.chapter_item,li[data][onclick],[onclick*="goTask"],[onclick*="toOld"],.questionLi,.TiMu,.singleQuesId')) return null;
            const button = el.closest('button,input');
            if (button && (button.type === 'image' || (button.type === 'submit' &&
                (button.form || button.hasAttribute('type'))))) return null;
            const anchor = el.closest('a[href]');
            if (anchor && /^\/(?:mooc-ans\/mooc2\/work\/task|mycourse\/studentstudy)\/?$/.test(anchor.pathname)) return null;
            return anchor?.getAttribute('href') || el.getAttribute('href') || '';
          });
          if (typeof href !== 'string') continue;
          if (href && !/^(?:#|javascript:)/i.test(href) && !readURL(new URL(href,frame.url()).href)) continue;
          visible.push(candidate);
        }
        if (visible.length > 1) throw new BridgeError('NAVIGATION_AMBIGUOUS', 'More than one matching native navigation control; inspect the page instead of guessing');
        if (visible.length === 1) { await visible[0].click({timeout:5000}); return true; }
      } catch (error) { if (!transientFrame(error)) throw error; }
    }
  }
  return false;
}
async function waitReadView(page, view) {
  const deadline = Date.now()+10000;
  while (Date.now() < deadline) {
    if (loginPage(page)) throw new BridgeError('LOGIN_REQUIRED', 'Navigation reached a login page; complete login in the role browser');
    if (await readViewReady(page,view)) return;
    await page.waitForTimeout(150);
  }
  throw new BridgeError('NAVIGATION_NOT_READY', 'The requested list did not become readable; login expiry is not assumed');
}
// The optional shell read is independent from normal navigation. The only
// destination is Chromium's actual direct 302 hop from the pinned anchor.
// Nothing on the rejected or inspected page becomes a grading capability.
const shellDeniedName=/save|submit|delete|update|remove|publish|send|insert|commit|write|drop|grant|change|logout|action|redirect|callback|return|token|auth|cookie|ticket|password|session|signature|secret|nonce|credential|post|create|modify|reset|enroll|join|grade|score|transfer|approve|revoke|sync|execute|forward|target|^url|^do[A-Z]|invite|enable|disable|switch|payment|buy|add|bind|sign|access|command|method/i;
// Enumerate only words already present in the refusal rule. Do not emit
// arbitrary spellings, complements, offsets, argument content or source text.
const shellMutationWords='save submit delete update remove publish send insert commit write drop grant change logout post create modify reset enroll join grade score transfer approve revoke sync execute invite enable disable switch payment buy add bind'.split(' ');
const shellDispatchWords='action redirect callback return forward target command method'.split(' ');
function shellRuleHits(key) {
  const letters=key.toLowerCase(),result=[];
  // A capitalized suffix is not a boundary inside an all-caps run.
  const boundary=i=>i===0 || i===key.length || !/[A-Za-z]/.test(key[i-1]) || !/[A-Za-z]/.test(key[i]) ||
    /[A-Z]/.test(key[i]) && (/[a-z]/.test(key[i-1]) || /[a-z]/.test(key[i+1]||''));
  for(const term of [...shellMutationWords,...shellDispatchWords,'url','do']){
    const anchored=term==='url'||term==='do';
    for(let i=letters.indexOf(term);i!==-1;i=letters.indexOf(term,i+1)){
      if(anchored && (i!==0 || term==='do' && !/^[a-z]/i.test(key[2]||'')))break;
      const left=boundary(i),right=boundary(i+term.length);
      result.push([term==='do'?'DO_PREFIX':term==='url'?'URL_PREFIX':term.toUpperCase(),
        left && right?'WORD':left?'PREFIX':right?'SUFFIX':'INSIDE']);
    }
  }
  return result;
}
// Static proximity is descriptive only. A matching string, even inside a
// display function, cannot prove a server-side GET harmless. Never execute
// provider code or obtain additional assets for this evidence.
function shellScriptContext(name,source){
  const flags=new Set();
  let offset=-1,seen=0;
  while((offset=source.indexOf(name,offset+1))>=0){
    if(++seen>24){flags.add('TRUNCATED');break;}
    const end=offset+name.length;
    if(/[A-Za-z0-9_$]/.test(source[offset-1]||'') || /[A-Za-z0-9_$]/.test(source[end]||'')){
      flags.add('SUBSTRING');continue;
    }
    flags.add('TOKEN');
    const lhs=source.slice(Math.max(0,offset-160),offset).split(/[;}]/).at(-1);
    const rhs=source.slice(end,end+160).split(/[;}]/)[0];
    const quoted=/['"]$/.test(lhs) && rhs[0]===lhs.at(-1);
    if(quoted)flags.add('LITERAL');
    if(quoted && /(?:get|getAll|getParameter|getQueryString)\s*\(\s*['"]$/i.test(lhs) && /^['"]\s*\)/.test(rhs))flags.add('PARAM_READ');
    if(/[?&]$/.test(lhs) && rhs[0]==='=')flags.add('QUERY_APPEND');
    if(/^\s*=(?!=|>)/.test(rhs))flags.add('SET_LOCAL');
    if(/^\s*(?:===?|!==?|[?&|])/.test(rhs) || /\bif\s*\(\s*!?\s*$/.test(lhs))flags.add('BRANCH');
    if(/(?:\.show\s*\(|\.hide\s*\(|\.toggle(?:Class)?\s*\(|\.classList\.|\.style\.|\.addClass\s*\(|\.removeClass\s*\(|\.css\s*\()/.test(lhs+rhs))flags.add('UI_NEAR');
    if(/(?:\.submit\s*\(|\.send\s*\(|\bpost\s*\(|\bmethod\s*:\s*['"](?:post|put|delete|patch)['"])/i.test(lhs+rhs))flags.add('WRITE_NEAR');
    if(/(?:\.get\s*\(|\bfetch\s*\(|\bajax\s*\(|\bopen\s*\(|\.location\s*=|\.href\s*=)/i.test(lhs+rhs))flags.add('NETWORK_NEAR');
  }
  return [...flags].sort();
}
function shellOptionShape(key,index){
  if(index===0)return /^[a-z][A-Za-z]{18}$/.test(key) && /[A-Z]/.test(key);
  if(index===1)return /^[A-Za-z_][A-Za-z0-9_]{12}$/.test(key);
  return index===2 && /^[a-z]$/.test(key);
}
// Report only fixed booleans about an already refused first hop. These
// observations never supply a URL, a navigation permission or a retry.
function shellTargetEvidence(entry,target,location,account) {
  const dest=new URL(target),params=[...dest.searchParams],shape=redirectShape(target,entry,true);
  const fixed=['moocId','clazzid','edit','v','cpi','pageHeader',null,null,null,'perspectiveType'];
  const extra=[6,7,8].map(i=>{
    const [key='',value='']=params[i]||[];
    const mutation=/save|submit|delete|update|remove|publish|send|insert|commit|write|drop|grant|change|logout|post|create|modify|reset|enroll|join|grade|score|transfer|approve|revoke|sync|execute|invite|enable|disable|switch|payment|buy|add|bind/i.test(key);
    const dispatch=/action|redirect|callback|return|forward|target|^url|^do[A-Z]|command|method/i.test(key);
    return {present:!!params[i],shape:shellOptionShape(key,i-6),digit:/^\d$/.test(value),
      ...(i===6 && shellOptionShape(key,0) && (mutation || dispatch) ? {rule_hits:shellRuleHits(key)} : {}),
      length_match:key.length===[19,13,1][i-6],ascii_identifier:/^[A-Za-z_][A-Za-z0-9_]*$/.test(key),
      lowercase:/^[a-z]+$/.test(key),capital:/[A-Z]/.test(key),underscore:/_/.test(key),
      hyphen:/-/.test(key),number_in_key:/\d/.test(key),blank:value==='',mutation,dispatch,
      boolean:/^[01]$/.test(value),other_digit:/^[2-9]$/.test(value),
      action:mutation || dispatch,
      secret:/token|auth|cookie|ticket|password|session|signature|secret|nonce|credential|sign|access/i.test(key),
      denied:shellDeniedName.test(key)};
  });
  const perspective=params[9]?.[1]||'';
  const keys=params.map(([name])=>name.toLowerCase());
  return {
    location_exact:location===target || location===target.slice(entry.origin.length),
    location_absolute:location===target,
    entry_host:entry.origin==='https://mooc1.xuexitong.com',
    entry_template:entry.pathname==='/course/isNewCourse' && courseEntry(entry.href,'teacher'),
    entry_cpi:/^[1-9]\d{0,19}$/.test(entry.searchParams.get('cpi')||''),
    https:dest.protocol==='https:',origin:shape?.sameOrigin===true,
    path:dest.pathname==='/mooc-ans/mycourse/teachercourse',
    prefix:target.startsWith(entry.origin+'/mooc-ans/mycourse/teachercourse?'),
    wire:dest.href===target && target.length<=1800 && !/[%#\\\s;\u0000-\u001f]/.test(target),
    no_credentials:!dest.username && !dest.password,
    count:params.length===10,unique:new Set(keys).size===keys.length,
    edit:dest.searchParams.get('edit')===entry.searchParams.get('edit'),
    version:dest.searchParams.get('v')===entry.searchParams.get('v'),
    header:dest.searchParams.get('pageHeader')===entry.searchParams.get('pageHeader'),
    perspective_digit:/^\d$/.test(perspective),template:shape?.teacherTemplate==='EXACT',direct:shape?.directHop===true,
    positions:fixed.map((key,i)=>!key?!!params[i]:params[i]?.[0]===key),
    course:shape?.moocCourseMatch===true,cpi:shape?.cpi==='match',options:shape?.optionsAligned===true,
    class_positive:/^[1-9]\d{0,19}$/.test(params[1]?.[1]||''),
    perspective_boolean:/^[01]$/.test(perspective),perspective_other_digit:/^[2-9]$/.test(perspective),
    account:account===true,extra
  };
}
// A literal schema label is useful for matching published documentation.
// This exception belongs only to the refusal receipt, after source and target
// evidence. Never include a value or use the spelling to approve navigation.
function refusedShellOption(target,checks,proof){
  if(proof?.sourceProof?.frame!=='UNIQUE' || !proof.sourceProof.card || !proof.sourceProof.selected ||
     !checks.entry_host || !checks.entry_cpi || !checks.https || !checks.origin || !checks.path ||
     !checks.template || !checks.direct || !checks.account || !checks.extra[0].action ||
     !checks.extra[0].mutation || checks.extra[0].dispatch || checks.extra[0].secret ||
     !checks.extra[0].boolean || !checks.extra[0].shape)return;
  const hits=checks.extra[0].rule_hits;
  if(!Array.isArray(hits) || hits.length!==1 || hits[0][0]!=='APPROVE' || hits[0][1]!=='PREFIX')return;
  const key=[...new URL(target).searchParams.keys()][6];
  if(!/^approve[a-z][A-Za-z]{11}$/.test(key) ||
     /token|auth|cookie|ticket|password|session|signature|secret|nonce|credential|sign|access|key|pwd|pass|cred|private|csrf|xsrf|bearer|oauth|jwt|sso|code|salt|hash|hmac|cipher|crypt|encrypt|decrypt|uid|login|user|account|openid|email|name|phone|mobile|seed|pin|otp|cert|saml|proof|digest|principal|device|api|data|payload|security|captcha|client|grant|verify|enc/i.test(key))return;
  return key;
}
// Public teaching-resource links document these two literal options.
// They do not document the live third slot or the server-side semantics.
// This comparison is refusal evidence only; never supply a target or persist provider data.
function publicCoursePair(target,checks,proof){
  const source=proof?.sourceProof;
  if(source?.frame!=='UNIQUE' || !source.selected || !source.card ||
     !checks.entry_host || !checks.entry_template || !checks.entry_cpi || !checks.account ||
     !checks.https || !checks.origin || !checks.path || !checks.prefix || !checks.template ||
     !checks.direct || !checks.location_exact || !checks.wire || !checks.no_credentials ||
     !checks.count || !checks.unique || !checks.positions.every(Boolean) || !checks.course || !checks.cpi ||
     !checks.options || !checks.class_positive || !checks.perspective_boolean ||
     !checks.extra.every(k=>k.shape && k.boolean && !k.secret))return;
  const fields=[...new URL(target).searchParams];
  const first=fields[6][0]==='needVirtualApproved',second=fields[7][0]==='mooc2HideHead';
  const comparison={first_name:first,second_name:second,first_off:first && fields[6][1]==='0',
    second_off:second && fields[7][1]==='0',third_documented:false};
  // The sole literal permitted here is this one-letter option label, solely
  // on the known pair's refusal. Do not return the query or a reusable link.
  const [letter,bit]=fields[8];
  if(comparison.first_off && comparison.second_off && /^[a-z]$/.test(letter) && /^[01]$/.test(bit)){
    comparison.third_key=letter;
    comparison.third_zero=bit==='0';
    comparison.third_one=bit==='1';
  }
  return comparison;
}
function nativeShellTarget(entry,raw) {
  if(entry.origin!=='https://mooc1.xuexitong.com' || entry.pathname!=='/course/isNewCourse' ||
     !courseEntry(entry.href,'teacher') || !/^[1-9]\d{0,19}$/.test(entry.searchParams.get('cpi')||'') ||
     !raw || raw.length>1800 || /[%#\\\s;\u0000-\u001f]/.test(raw))return false;
  const dest=new URL(raw),pairs=[...dest.searchParams];
  const shape=redirectShape(raw,entry,true);
  if(!shape?.directHop || !shape.moocCourseMatch || !shape.sameOrigin || !shape.optionsAligned ||
     shape.teacherTemplate!=='EXACT' || shape.cpi!=='match' || dest.username || dest.password ||
     dest.href!==raw || !raw.startsWith(entry.origin+'/mooc-ans/mycourse/teachercourse?') ||
     pairs.length!==10 || new Set(pairs.map(([k])=>k.toLowerCase())).size!==10 ||
     !['moocId','clazzid','edit','v','cpi','pageHeader',null,null,null,'perspectiveType'].every((k,i)=>!k || pairs[i][0]===k) ||
     !/^[1-9]\d{0,19}$/.test(pairs[1][1]) || !/^[01]$/.test(pairs[9][1]))return false;
  // Exact provider spelling and order, never a rule exception for other
  // approval-like fields. No generic boolean-option template authorizes a GET.
  // The last slot's business semantics are undocumented. Only the literal
  // all-off tuple observed on this bound native read can proceed to role checks.
  const extra=pairs.slice(6,9);
  if(!extra.every(([key],index)=>shellOptionShape(key,index)) ||
      dest.search!=='?'+dest.searchParams.toString() ||
      !['needVirtualApproved','mooc2HideHead','m'].every((key,i)=>extra[i][0]===key && extra[i][1]==='0'))
    return false;
  const hits=shellRuleHits(extra[0][0]);
  return hits.length===1 && hits[0][0]==='APPROVE' && hits[0][1]==='PREFIX' &&
    extra.slice(1).every(([key])=>!shellDeniedName.test(key));
}
// Called only with a detached HTML document in the isolated read world.
// Return a closed vocabulary. Provider HTML, URLs, IDs and text stay local.
function shellDocument(html,expected){
  const doc=new DOMParser().parseFromString(html,'text/html');
  const report={stage:'DOCUMENT',identity:'UNCONFIRMED',title:'ABSENT',assignments:'ABSENT',chapters:'ABSENT'};
  if(!doc.body || doc.querySelector('input[type=password],base,meta[http-equiv=refresh i],object,embed'))return report;
  const normalize=text=>text.replace(/\s+/g,' ').trim();
  const headings=[doc.title,...[...doc.querySelectorAll('h1,.courseName,.course-name,.course_name,[data-course-name]')].slice(0,50)
    .map(el=>el.getAttribute('data-course-name')||el.textContent)].map(normalize).filter(Boolean);
  report.title=headings.some(v=>expected.labels.includes(v))?'MATCH':headings.length?'OTHER':'ABSENT';
  const fields=[...doc.querySelectorAll('input[type=hidden][id],input[type=hidden][name]')];
  const field=(keys,value)=>{
    const data=fields.filter(el=>[el.id,el.name].some(v=>keys.includes(v.toLowerCase()))).map(el=>el.value);
    return !data.length?'ABSENT':data.every(v=>v===value)?'MATCH':'CONFLICT';
  };
  const course=field(['moocid','courseid'],expected.course),cpi=field(['cpi'],expected.cpi);
  if(course==='CONFLICT' || cpi==='CONFLICT'){report.stage='IDENTITY_CONFLICT';return report;}
  // Evidence only. Inspect the already intercepted final provider body in
  // the detached world. No script evaluation, activation, fetch or grant.
  if(expected.landing && report.title==='MATCH' && course==='MATCH' && cpi==='MATCH'){
    const shape={forms:0,fields:0,anchors:0,frames:0,images:0,inline:0,external:0,
      menu_roots:0,empty_frames:0,other_frames:0,truncated:false,
      work:{label:0,href:0,src:0,data_url:0,data_href:0,other_attr:0,handler:0,inline_path:0,
        bound:0,missing:0,conflict:0,foreign:0,beyond_limit:0},
      chapters:{label:0,href:0,src:0,data_url:0,data_href:0,other_attr:0,handler:0,inline_path:0,
        bound:0,missing:0,conflict:0,foreign:0,beyond_limit:0},
      controls:[]};
    report.landing_structure=shape;
    const add=(object,key)=>{object[key]=Math.min(500,object[key]+1);};
    const categories=new Set();
    const routeKind=path=>path==='/mooc2-ans/work/list'?'work':
      /^\/(?:mooc2-ans|mooc-ans)\/(?:chapter|knowledge)\/(?:list|index)$/.test(path)?'chapters':null;
    const holders=[],workLabels=[],inlineSamples=[];
    const evidence=shape.work_source={route:'NONE',label_link:'UNKNOWN',
      hidden:{},declarations:{teacher:0,entry:0,untrusted:0,shell_path:0,menu_path:0,work_path:0,version_only:0},
      inline:{data_read:0,route_literal:0,frame_target:0,formatter:0,click:0,write_near:0,course_read:0,cpi_read:0,
        class_read:0,course_join:0,cpi_join:0,work_linked:0},handler:'ABSENT',fetched:0};
    // The account and fields are already equal above. Only test the presence
    // of allowlisted binding markers, not any unrelated control's value.
    for(const [key,pattern] of [['course',/^(?:moocid|courseid)$/i],['cpi',/^cpi$/i],
        ['class',/^(?:clazzid|classid)$/i],['perspective',/^perspectivetype$/i]]){
      const group=fields.filter(el=>pattern.test(el.id)||pattern.test(el.name));
      evidence.hidden[key]=!group.length?'ABSENT':group.length>1?'MULTIPLE':group[0].id?'ID':'NAME';
    }
    const captureWork=(el,name,raw,dest)=>{
      if(holders.length>1)return;
      const same=[expected.origin,expected.sibling].includes(dest.origin);
      const query=[...dest.searchParams.keys()];
      const hints={
        carrier:kind(el),attribute:name==='data-url'?'DASH':'COMPACT',
        path_style:raw.startsWith('//')?'PROTOCOL_RELATIVE':raw.startsWith('/')?'ROOT_RELATIVE':
          /^https:\/\//i.test(raw)?'HTTPS':/^[a-z]+:/i.test(raw)?'OTHER_SCHEME':'RELATIVE',
        site:dest.origin===expected.origin?'TEACHER':dest.origin===expected.entryOrigin?'ENTRY':'OTHER',
        path_exact:dest.pathname==='/mooc2-ans/work/list' && raw.split(/[?#]/,1)[0].endsWith('/mooc2-ans/work/list') &&
          !/(?:\/\.{1,2}\/|\\|%)/.test(raw.split(/[?#]/,1)[0]),
        has_query:raw.includes('?'),query_tail:raw.endsWith('?') || raw.endsWith('&'),fragment:!!dest.hash,
        credentials:!!dest.username || !!dest.password,duplicate:new Set(query.map(k=>k.toLowerCase())).size!==query.length,
        header_only:!query.length,scope:{},other_key:false,action_key:false,auth_key:false,
        placeholder:/[{}]|<%|%>|\$\(|\$\{|#\{/.test(raw),
        inline_event:el.hasAttribute('onclick'),menu:!!el.closest('nav,[role=menu],[role=navigation],[class*=menu i],[class*=nav i]'),
        limited:!!el.closest('form,[disabled],[inert],[hidden],[aria-disabled=true]')};
      for(const [family,pattern,expectedValue] of [['course',/^(?:moocid|courseid)$/i,expected.course],['cpi',/^cpi$/i,expected.cpi],
          ['class',/^(?:clazzid|classid)$/i,null],['tag',/^(?:topicid|status|pages|size|v|perspectivetype|selectclassid|recycle|classfilter)$/i,null]]){
        const ks=query.filter(k=>pattern.test(k));
        if(!ks.length){hints.scope[family]='ABSENT';continue;}
        if(!expectedValue || !same){hints.scope[family]='PRESENT';continue;}
        // Compare only scope keys covered by the authenticated shell binding.
        const data=dest.searchParams.get(ks[0]);
        hints.scope[family]=ks.length>1?'DUPLICATE':!data?'EMPTY':data===expectedValue?'MATCH':'CONFLICT';
      }
      hints.other_key=query.some(k=>!/^(?:moocid|courseid|cpi|clazzid|classid|topicid|status|pages|size|v|perspectivetype|selectclassid|recycle|classfilter)$/i.test(k));
      hints.action_key=query.some(k=>/save|submit|delete|update|publish|send|drop|change|logout|redirect|returnurl|write|post|approve|release|command|method/i.test(k));
      hints.auth_key=query.some(k=>/token|enc|signature|secret|nonce|credential|auth|cookie|session|pass|ticket/i.test(k));
      holders.push({el,hints});
    };
    const inspectRoute=(value,slot,index,el,name)=>{
      const literal=String(value).trim();
      if(!literal || literal.length>4096)return 'OTHER';
      let dest;
      try{dest=new URL(literal,expected.origin);}catch{return 'OTHER';}
      const key=routeKind(dest.pathname);
      if(!key)return 'OTHER';
      if(key==='work' && slot==='data_url')captureWork(el,name,literal,dest);
      const counts=shape[key];
      add(counts,slot);
      if(index>500)add(counts,'beyond_limit');
      if(![expected.origin,expected.sibling].includes(dest.origin) || dest.username || dest.password || dest.hash){
        add(counts,'foreign');return 'FOREIGN';
      }
      const q=[...dest.searchParams];
      const id=q.filter(([k])=>/^(?:courseid|moocid)$/i.test(k));
      const who=q.filter(([k])=>/^cpi$/i.test(k));
      const status=(arr,value)=>!arr.length?'ABSENT':arr.length===1 && arr[0][1]===value?'MATCH':'CONFLICT';
      const left=status(id,expected.course),right=status(who,expected.cpi);
      if(left==='CONFLICT' || right==='CONFLICT'){add(counts,'conflict');return 'CONFLICT';}
      if(left==='ABSENT' || right==='ABSENT'){add(counts,'missing');return 'PARTIAL';}
      add(counts,'bound');
      return 'BOUND';
    };
    const nodes=doc.querySelectorAll('*');
    const kind=el=>el.matches('a')?'ANCHOR':el.matches('li')?'ITEM':el.matches('button')?'BUTTON':
      el.matches('iframe')?'FRAME':el.matches('span')?'SPAN':el.matches('div')?'DIV':'OTHER';
    const attribute=key=>key==='href'?'href':key==='src'?'src':['data-url','dataurl'].includes(key)?'data_url':
      ['data-href','datahref'].includes(key)?'data_href':key==='onclick'?'handler':'other_attr';
    const label=text=>/^作业(?:管理)?$/.test(text)?'work':/^章节(?:管理)?$/.test(text)?'chapters':null;
    let total=0,scanned=0;
    for(const el of nodes){
      if(++scanned>16000){shape.truncated=true;break;}
      if(el.matches('a[href],iframe[src]'))total++;
      if(el.matches('form'))add(shape,'forms');
      if(el.matches('input[type=hidden]'))add(shape,'fields');
      if(el.matches('a[href]'))add(shape,'anchors');
      if(el.matches('img'))add(shape,'images');
      if(el.matches('nav,[role=navigation],[role=menu],[class*=menu i],[class*=nav i]'))add(shape,'menu_roots');
      if(el.matches('iframe,frame')){
        add(shape,'frames');
        if(!el.getAttribute('src') || /^about:blank$/i.test(el.getAttribute('src')))add(shape,'empty_frames');
        else if(!/\/(?:work|chapter|knowledge)\/(?:list|index)/.test(el.getAttribute('src')))add(shape,'other_frames');
      }
      if(el.tagName==='SCRIPT'){
        if(el.hasAttribute('src')){
          add(shape,'external');
          try{
            const u=new URL(el.getAttribute('src'),expected.origin);
            const owned=[expected.origin,expected.entryOrigin].includes(u.origin) && !u.username && !u.password && !u.hash &&
              /^\/[A-Za-z0-9_./-]+\.js$/.test(u.pathname);
            add(evidence.declarations,!owned?'untrusted':u.origin===expected.origin?'teacher':'entry');
            if(owned){
              if(/(?:^|[\/_.-])(?:course|mycourse|tch|teachercourse|teacher)(?:[\/_.-]|$)/i.test(u.pathname))add(evidence.declarations,'shell_path');
              if(/(?:^|[\/_.-])(?:nav|navigation|menu|sidebar|tab)(?:[\/_.-]|$)/i.test(u.pathname))add(evidence.declarations,'menu_path');
              if(/(?:^|[\/_.-])(?:work|homework|assignment)(?:[\/_.-]|$)/i.test(u.pathname))add(evidence.declarations,'work_path');
              if(!u.search || /^\?v=[a-zA-Z0-9_.-]{1,32}$/.test(u.search))add(evidence.declarations,'version_only');
            }
          }catch{add(evidence.declarations,'untrusted');}
          continue;
        }
        add(shape,'inline');
        const script=el.textContent.slice(0,65536);
        if(inlineSamples.length<24 && /^(?:|text\/javascript|application\/javascript|module)$/i.test(el.type))inlineSamples.push(script);
        if(el.textContent.length>65536 || inlineSamples.length>=24)shape.truncated=true;
        if(script.includes('/mooc2-ans/work/list'))add(shape.work,'inline_path');
        if(/\/(?:mooc2-ans|mooc-ans)\/(?:chapter|knowledge)\/(?:list|index)/.test(script))add(shape.chapters,'inline_path');
        continue;
      }
      if(el.matches('style,textarea,noscript,option,template,title'))continue;
      for(const attr of [...el.attributes].slice(0,40)){
        if(!/\/(?:mooc2-ans|mooc-ans)\/(?:work|chapter|knowledge)\//.test(attr.value))continue;
        const slot=attribute(attr.name);
        if(slot==='handler'){
          if(attr.value.includes('/mooc2-ans/work/list'))add(shape.work,'handler');
          if(/\/(?:mooc2-ans|mooc-ans)\/(?:chapter|knowledge)\/(?:list|index)/.test(attr.value))add(shape.chapters,'handler');
        } else inspectRoute(attr.value,slot,slot==='href'||slot==='src'?total:0,el,attr.name);
      }
      if(el.childElementCount>8 || !el.matches('li,span,div,a,button,b,em,i,p,label,[role=tab],[role=menuitem]'))continue;
      const category=label(normalize(el.textContent));
      if(!category || [...el.children].some(c=>label(normalize(c.textContent))===category))continue;
      add(shape[category],'label');
      if(category==='work' && workLabels.length<2)workLabels.push(el);
      const clickable=el.closest('a,li,button,[onclick],[data-url],[data-href],[dataurl],[role=tab],[role=menuitem]')||el;
      const attr=['href','data-url','data-href','dataurl','datahref','data-src','url','data','src'].find(k=>clickable.hasAttribute(k));
      const val=(attr?clickable.getAttribute(attr):'').trim();
      const link=attr?(val===''?'EMPTY':val.startsWith('#')?'FRAGMENT':/^javascript:/i.test(val)?'SCRIPT':
        /\/(?:mooc2-ans|mooc-ans)\/(?:work|chapter|knowledge)\//.test(val)?'ROUTE':'OTHER'):'ABSENT';
      const flags=[category==='work'?'WORK':'CHAPTER',kind(el),kind(clickable),
        attr?attribute(attr).toUpperCase():'NONE',link,
        clickable.hasAttribute('onclick')?'HANDLER':'PLAIN',
        clickable.closest('form,[disabled],[inert],[hidden],[aria-disabled=true]')?'RESTRICTED':'NORMAL'];
      if(categories.size<12)categories.add(flags.join('/'));
    }
    if(holders.length===1){
      const {el,hints}=holders[0],label=workLabels.length===1?workLabels[0]:null;
      const node=label?.closest('a,li,button,[onclick],[data-url],[dataurl],[role=tab],[role=menuitem]');
      evidence.route='UNIQUE';
      evidence.target=hints;
      evidence.label_link=!label?'NOT_UNIQUE':el===label?'SELF':el===node?'SAME_CONTROL':
        el.contains(label)?'ANCESTOR':label.contains(el)?'DESCENDANT':node?.contains(el)?'CHILD_CONTROL':'SEPARATE';
      const code=node?.getAttribute('href')?.trim()||'';
      evidence.handler=/^javascript:\s*(?:void\s*\(\s*0\s*\)|;?)\s*;?$/i.test(code)?'INERT':
        /^javascript:\s*(?:return\s+)?[A-Za-z_$][A-Za-z0-9_$]*\s*\(/i.test(code)?'CALL':
        /^javascript:/i.test(code)?'COMPOUND':code?'NON_SCRIPT':'ABSENT';
    }else if(holders.length)evidence.route='MULTIPLE';
    // Fixed vocabulary, static co-occurrence only. No body acquisition or
    // evaluation of any declared provider script, selector or handler.
    for(const body of inlineSamples){
      const signals={
        data_read:/(?:getAttribute|\.attr|\.data)\s*\(\s*['"](?:data-?url|url)['"]\s*\)|\.dataset\.url\b/i,
        route_literal:/\/mooc2-ans\/work\/list\b/,
        frame_target:/\b(?:iframe|contentWindow)\b|\.src\s*=|\.attr\s*\(\s*['"]src['"]/i,
        formatter:/(?:URLSearchParams|\.searchParams\b|\.append\s*\(|\.serialize\s*\()/,
        click:/(?:\.click\s*\(|\.on\s*\(\s*['"]click|addEventListener\s*\(\s*['"]click)/i,
        write_near:/(?:\.submit\s*\(|\.send\s*\(|\.post\s*\(|method\s*:\s*['"](?:post|delete|put|patch)['"])/i,
        course_read:/\b(?:courseid|moocid)\b/i,cpi_read:/\bcpi\b/i,class_read:/\b(?:clazzid|classid)\b/i,
        course_join:/[?&](?:courseid|moocid)=|(?:append|set)\s*\(\s*['"](?:courseid|moocid)['"]/i,
        cpi_join:/[?&]cpi=|(?:append|set)\s*\(\s*['"]cpi['"]/i};
      for(const [k,re] of Object.entries(signals))if(re.test(body))add(evidence.inline,k);
      if(signals.route_literal.test(body) && (signals.data_read.test(body) || signals.course_join.test(body) || signals.cpi_join.test(body)))
        add(evidence.inline,'work_linked');
    }
    shape.controls=[...categories];
  }
  const controls=[...doc.querySelectorAll('a[href],iframe[src]')].slice(0,500);
  let matched=false;
  for(const n of controls){
    let u;try{u=new URL(n.getAttribute(n.tagName==='A'?'href':'src'),expected.origin);}catch{continue;}
    if(![expected.origin,expected.sibling].includes(u.origin) || u.username || u.password || u.hash)continue;
    const query=[...u.searchParams];
    const id=query.filter(([k])=>/^(?:courseid|moocid)$/i.test(k)),who=query.filter(([k])=>/^cpi$/i.test(k));
    if(id.length!==1 || id[0][1]!==expected.course || who.length!==1 || who[0][1]!==expected.cpi)continue;
    if(u.pathname==='/mooc2-ans/work/list')report.assignments='NATIVE';
    if(/^\/(?:mooc2-ans|mooc-ans)\/(?:chapter|knowledge)\/(?:list|index)$/.test(u.pathname))report.chapters='NATIVE';
    if(report.assignments==='NATIVE' || report.chapters==='NATIVE')matched=true;
  }
  if(report.title!=='MATCH' || !(matched || course==='MATCH' && cpi==='MATCH')){
    report.stage='SCOPE_UNCONFIRMED';return report;
  }
  report.identity=matched?'BOUND_CONTROL':'BOUND_FIELDS';
  report.stage='SHELL_READ';
  return report;
}
// Pure classification of the already-paused response. No network calls,
// response body, header bytes, raw status text, URL, key or value in receipts.
function shellResponseShape(status,header,entry,target){
  const types=header('content-type'),lengths=header('content-length'),locations=header('location');
  const encodings=header('content-encoding'),dispositions=header('content-disposition'),refresh=header('refresh');
  const count=values=>!values.length?'ABSENT':values.length===1?'ONE':'MULTIPLE';
  const type=types.length===1?types[0].trim():'';
  const mime=type.split(';',1)[0].trim().toLowerCase();
  const charsets=[...type.matchAll(/(?:^|;)\s*charset\s*=\s*(?:"([^"]*)"|'([^']*)'|([^;\s]*))/gi)];
  const charset=(charsets[0]?.slice(1).find(v=>v!==undefined)||'').toLowerCase();
  const encoding=encodings.length===1?encodings[0].trim().toLowerCase():'';
  const length=lengths[0]||'';
  const common=[200,201,202,204,206,301,302,303,304,307,308,400,401,403,404,405,408,409,410,413,415,429,500,502,503,504];
  const bodyType=!types.length?'ABSENT':types.length!==1?'MULTIPLE':mime==='text/html'?'HTML':
    mime==='application/xhtml+xml'?'XHTML':mime==='application/json'?'JSON':mime==='text/plain'?'TEXT':'OTHER';
  const report={
    http_class:status>=100 && status<=599?Math.floor(status/100):0,
    status:common.includes(status)?status:'OTHER',type:bodyType,
    charset:types.length>1 || charsets.length>1?'MULTIPLE':!charsets.length?'ABSENT':
      charset==='utf-8'?'UTF8':charset==='utf8'?'UTF8_ALIAS':charset==='gbk'?'GBK':
      charset==='gb2312'?'GB2312':charset==='gb18030'?'GB18030':charset==='utf-16'?'UTF16':
      charset==='iso-8859-1'?'LATIN1':charset==='us-ascii'?'ASCII':charset?'OTHER':'EMPTY',
    type_allowed:types.length===1 && /^text\/html(?:\s*;\s*charset\s*=\s*["']?utf-8["']?)?$/i.test(types[0]),
    location:count(locations),refresh:count(refresh),disposition:count(dispositions),
    length:lengths.length!==1?count(lengths):!/^\d+$/.test(length)?'INVALID':
      Number(length)===0?'ZERO':Number(length)<2097152?'BELOW_LIMIT':Number(length)===2097152?'AT_LIMIT':'OVER_LIMIT',
    encoding:encodings.length!==1?count(encodings):['gzip','br','deflate','identity','zstd'].includes(encoding)?encoding.toUpperCase():'OTHER',
    same_origin:false,teacher_landing:false,landing_bound:false,teacher_shell:false
  };
  if(locations.length===1 && locations[0].length<=4096){
    try {
      const u=new URL(locations[0],target);
      report.same_origin=u.origin===entry.origin;
      report.teacher_landing=!!(allowed(u.href) && teacherLanding(u));
      report.landing_bound=report.teacher_landing && courseDestination(u.href,entry,'teacher');
      report.teacher_shell=report.same_origin && u.pathname==='/mooc-ans/mycourse/teachercourse';
    } catch {}
  }
  return report;
}
// The only optional second hop is a provider 302 to the existing strict
// native teacher template. The browser supplies the request; never reconstruct
// a target out of course metadata, normalize an alias or call a script URL.
function shellLandingLocation(raw,entry){
  if(typeof raw!=='string' || raw.length>1600 || /[%#\\\s;\u0000-\u001f]/.test(raw) ||
     !raw.startsWith('https://mooc2-ans.'+familyOf(entry.href)+'/mooc2-ans/mycourse/tch?'))return false;
  let url;try {url=new URL(raw);} catch {return false;}
  return !url.username && !url.password && !url.hash && !url.port && url.href===raw &&
    url.search==='?'+url.searchParams.toString() && !raw.includes('&&') &&
    teacherLanding(url) && courseDestination(raw,entry,'teacher');
}
function courseMenuPlan(html,scope) {
  const doc=new DOMParser().parseFromString(html,'text/html');
  const links=[...doc.querySelectorAll('a[data-url]')].filter(a=>a.getAttribute('data-url')==='/mooc2-ans/work/list');
  const anchor=links.length===1?links[0]:null;
  const href=anchor?.getAttribute('href')?.trim()||'';
  // Match the shell's unique innermost WORK label on the same control.
  // The inert parsed document has no layout, so CSS-only hiding is not proof.
  const binding=()=>{
    if(!anchor)return 'NO_CONTROL';
    const children=[...anchor.querySelectorAll('*')];
    if(children.length>32)return 'LIMIT';
    if(children.some(n=>n.matches('a,button,input,select,textarea,form,iframe,script,style,template,object,embed,'+
       'li,[onclick],[data-url],[data-href],[dataurl],[role=tab],[role=menuitem],[role=button],[tabindex],[contenteditable]') ||
       n.getAttributeNames().some(k=>/^on/i.test(k))))return 'NESTED';
    const exact=n=>/^作业(?:管理)?$/.test(n.textContent.trim());
    const labels=children.filter(n=>n.matches('span,div,b,em,i,p,label') && exact(n) &&
      ![...n.children].some(exact));
    if(labels.length!==1)return labels.length?'MULTIPLE':'NO_LABEL';
    const label=labels[0];
    if(label.closest('a,li,button,[onclick],[data-url],[dataurl],[role=tab],[role=menuitem]')!==anchor)return 'DETACHED';
    for(let node=label;node;node=node.parentElement){
      if(node.matches('[hidden],[disabled],[inert],[aria-hidden=true i],[aria-disabled=true i]') ||
         /^(?:none)$/i.test(node.style.display)||/^(?:hidden|collapse)$/i.test(node.style.visibility)||
         node.style.opacity==='0'||node.style.contentVisibility==='hidden')return 'HIDDEN';
    }
    let badge=false,hidden=false;
    for(let node=label;node!==anchor;node=node.parentElement){
      for(const peer of node.parentElement.childNodes){
        if(peer===node || peer.nodeType===8 || !peer.textContent.trim())continue;
        if(peer.nodeType!==1 || !peer.matches('span,b,i,em,sup,small,div'))return 'EXTRA_TEXT';
        if(peer.hidden || peer.style.display==='none'){hidden=true;continue;}
        if(!badge && peer.matches('sup,.badge,.count,.num,[class*=badge i],[class*=count i]') &&
           !peer.childElementCount && /^[0-9]{1,4}\+?$/.test(peer.textContent.trim())){badge=true;continue;}
        return 'EXTRA_TEXT';
      }
    }
    return badge?'BADGE':hidden?'HIDDEN_PEER':'EXACT';
  };
  const label_binding=binding();
  const declarations=[...doc.scripts].filter(n=>n.hasAttribute('src'));
  const candidates=declarations.filter(n=>!n.hasAttribute('data-src') &&
    /^(?:|text\/javascript|application\/javascript)$/i.test(n.type));
  // Mirror the shell parser's inert href vocabulary. Neither attribute is invoked.
  const gates={
    unique:!!anchor,base:!doc.querySelector('base'),embedded:!doc.querySelector('object,embed'),
    refresh:!doc.querySelector('meta[http-equiv=refresh i]'),
    menu:!!anchor?.closest('nav,[role=navigation],[role=menu],[class*=menu i],[class*=nav i]'),
    title:['EXACT','BADGE','HIDDEN_PEER'].includes(label_binding),
    inert:/^javascript:\s*(?:void\s*\(\s*0\s*\)|;?)\s*;?$/i.test(href),
    plain:!!anchor && !anchor.hasAttribute('onclick'),
    enabled:!!anchor && !anchor.closest('form,[hidden],[disabled],[aria-hidden=true],[aria-disabled=true],[inert]'),
    declarations:declarations.length>0,classic:candidates.length>0
  };
  const handler=!href?'ABSENT':/^javascript:\s*;?$/i.test(href)?'EMPTY_SCRIPT':
    /^javascript:\s*void\s*\(\s*0\s*\)\s*;?$/i.test(href)?'VOID':'OTHER';
  const scripts=Object.values(gates).every(Boolean)?candidates.slice(0,40).map(n=>n.getAttribute('src')):[];
  // Project a small inert DOM. Never copy account storage, unrelated controls,
  // inline handlers, original frame documents, hrefs or external resource URLs.
  let replica=null;
  if(scripts.length && anchor){
    const fresh=doc.implementation.createHTMLDocument('');
    let count=0;
    const clone=node=>{
      if(++count>2500)return null;
      const tag=node.localName;
      if(!['nav','div','main','section','aside','header','ul','ol','li','a','em','i','b','span','sup','input','iframe'].includes(tag))return null;
      if(tag==='input' && (node.type!=='hidden' || !/^(?:courseid|moocid|clazzid|classid|cpi)$/i.test(node.id) ||
          !/^[0-9]{1,20}$/.test(node.value)))return null;
      if(tag==='input'){
        const expected=/^cpi$/i.test(node.id)?scope.cpi:/^(?:clazzid|classid)$/i.test(node.id)?scope.group:scope.course;
        if(node.value!==expected || node.name && node.name.toLowerCase()!==node.id.toLowerCase())return null;
      }
      const el=fresh.createElement(tag);
      if(/^[a-z][a-z0-9_-]{0,45}$/i.test(node.id))el.id=node.id;
      el.className=[...node.classList].filter(t=>/^[a-z][a-z0-9_-]{0,48}$/i.test(t)).slice(0,16).join(' ');
      if(tag==='input'){el.type='hidden';el.value=node.value;if(node.name)el.name=node.name;}
      if(tag==='iframe')el.setAttribute('sandbox','');
      if(node===anchor){
        el.setAttribute('data-url',anchor.getAttribute('data-url'));
        const caption=fresh.createElement('span');caption.textContent='作业';el.append(caption);
      }else for(const child of node.children){const copy=clone(child);if(copy)el.append(copy);}
      return el;
    };
    for(const node of doc.body.children){const copy=clone(node);if(copy)fresh.body.append(copy);}
    if(count<=2500 && fresh.querySelectorAll('a[data-url]').length===1 && fresh.body.innerHTML.length<=160000)
      replica=fresh.body.innerHTML;
  }
  // Classify discarded declarations without evaluating inline code.
  const inline=[...doc.scripts].filter(n=>!n.hasAttribute('src')).slice(0,24).map(n=>n.textContent.slice(0,65536));
  const signals={inline_ready:0,inline_click:0,inline_join:0,unavailable_library:0};
  for(const text of inline){
    if(/\.ready\s*\(|DOMContentLoaded|\$\s*\(\s*function/i.test(text))signals.inline_ready++;
    if(/\.click\s*\(|(?:\.on|addEventListener)\s*\(\s*['"]click/i.test(text))signals.inline_click++;
    if(/[?&](?:courseid|moocid|cpi)=/i.test(text))signals.inline_join++;
  }
  for(const raw of scripts){
    try{
      const u=new URL(raw,scope.origin);
      if(u.origin!==scope.origin && /(?:^|[./_-])jquery(?:[./_-]|$)/i.test(u.pathname))signals.unavailable_library++;
    }catch{}
  }
  // The list mode projects only the named bound fields with no storage or draft access.
  const declaredFields=[];
  for(const n of doc.querySelectorAll('input[type=hidden]')){
    for(const k of new Set([n.id,n.name])){
      if(!/^(?:courseid|moocid|clazzid|classid|cpi|enc|openc|enc2|t|ut|userid)$/i.test(k))continue;
      if(declaredFields.length>=72)break;
      declaredFields.push([k,!!n.value,n.id===k && !!replica && freshBinding(k)]);
    }
  }
  function freshBinding(k){
    if(!/^(?:courseid|moocid|clazzid|classid|cpi)$/i.test(k))return false;
    return !!new DOMParser().parseFromString(replica,'text/html').querySelector('input[id="'+k+'"]');
  }
  // A URL fragment, an object property, a comment and a lexical declaration
  // are distinct. These fixed counts describe collisions only; they never
  // choose, interpolate or certify a role. Chromium resolves the binding.
  const sources=[];
  const roles={declarations:0,properties:0,joins:0,references:0,assignments:0,blocks:0,
    templates:0,comments:0,formats:0,truncated:false};
  const roleEvidence=()=>{
    let size=0;
    for(const item of doc.scripts){
      if(item.hasAttribute('src') || item.closest('template'))continue;
      const body=item.textContent;
      if(!/\but\b/.test(body))continue;
      if(!/^(?:|text\/javascript|application\/javascript)$/i.test(item.type) || item.noModule){roles.formats++;continue;}
      if(sources.length>=12 || body.length>131072 || (size+=body.length)>262144 ||
         /<\/?script(?:\s|>|\/)|\x00/i.test(body)){roles.truncated=true;return 'LIMIT';}
      const total=pattern=>Math.min(20,[...body.matchAll(pattern)].length);
      const count=(k,p)=>{roles[k]=Math.min(20,roles[k]+total(p));};
      count('declarations',/\b(?:var|let|const)\s+ut\s*=(?!=)/g);
      count('properties',/(?:^|[,{])\s*['"]?ut['"]?\s*:/g);
      count('joins',/[?&]ut=/g);
      count('references',/\but\b/g);
      count('assignments',/(?:^|[^?&\w$])ut\s*=(?!=)/g);
      count('templates',/[^`]*\but\b[^`]*`/g);
      count('comments',/\/\/[^\r\n]*\but\b|\/\*[^*]*\but\b/g);
      if(/(?:function\s*[\w$]*\s*\(|=>\s*{|if\s*\()/.test(body))roles.blocks++;
      sources.push(body);
    }
    return !sources.length?'ABSENT':sources.length>1?'MULTIPLE_SCRIPTS':roles.assignments>1?'MULTIPLE_SITES':'SINGLE_SCRIPT';
  };
  const native=[],projection=[];
  if(scope.list && replica){
    const host=new DOMParser().parseFromString(replica,'text/html');
    const allInputs=[...doc.querySelectorAll('input')].slice(0,512);
    const names=['enc','openc','t','ut','userId','enc2'];
    // Preserve only already proved identity controls beneath discarded forms.
    for(const el of allInputs){
      if(el.type!=='hidden' || !/^(?:courseid|moocid|clazzid|classid|cpi)$/i.test(el.id) ||
         el.name && el.name.toLowerCase()!==el.id.toLowerCase() || el.disabled ||
         el.closest('template,[inert]') || !/^[0-9]{1,20}$/.test(el.value) ||
         host.getElementById(el.id) || doc.querySelectorAll('[id="'+el.id+'"]').length!==1)continue;
      const expected=/^cpi$/i.test(el.id)?scope.cpi:/^(?:clazzid|classid)$/i.test(el.id)?scope.group:scope.course;
      if(!expected || el.value!==expected)continue;
      const copy=host.createElement('input');copy.type='hidden';copy.id=el.id;
      if(el.name)copy.name=el.name;
      copy.value=el.value;host.body.append(copy);
    }
    for(const key of names){
      const controls=allInputs.filter(n=>n.id===key || n.name===key);
      const exact=controls.filter(n=>n.type==='hidden');
      const matching=allInputs.filter(n=>[n.id,n.name].some(t=>t && t.toLowerCase()===key.toLowerCase()));
      const status={field:({enc:'PROOF',openc:'OPEN_PROOF',t:'TIME',ut:'ROLE',userId:'ACCOUNT',enc2:'SECOND_PROOF'})[key],
        location:controls.length>1?'MULTIPLE':!controls.length?matching.length?'CASE_VARIANT':'ABSENT':
          !exact.length?'NON_HIDDEN':exact[0].name && exact[0].id?'BOTH':exact[0].id?'ID':'NAME',
        value:'UNAVAILABLE',form:'NONE',gate:'NO_SOURCE',
        markup:!!doc.querySelector('[data-'+key.toLowerCase()+']'),
        literal:[...doc.scripts].filter(el=>!el.src).slice(0,20).some(el=>
          new RegExp("(?:^|[^a-zA-Z0-9_$])"+key+"\\s*(?:=|:)").test(el.textContent.slice(0,65536)))};
      projection.push(status);
      if(key==='ut' && !controls.length && !matching.length && status.literal){
        status.declaration=roleEvidence();
        status.evidence=roles;
        if(sources.length && !roles.truncated){
          status.location='INLINE_CANDIDATE';status.gate='PENDING_RUNTIME';continue;
        }
      }
      if(controls.length>1){status.gate='REPEAT';continue;}
      if(controls.length!==1 || exact.length!==1){if(controls.length)status.gate='TYPE';continue;}
      const item=exact[0];
      status.form=item.form?(item.form.method==='post'?'POST_OWNER':'GET_OWNER'):'NONE';
      if(item.disabled || item.closest('[inert],template') || item.matches(':disabled')){status.gate='DISABLED';continue;}
      if(item.hasAttribute('form') || item.id && doc.querySelectorAll('[id="'+key+'"]').length!==1 ||
         item.getAttributeNames().some(k=>/^on/i.test(k))){status.gate='INTERACTIVE';continue;}
      if(item.id && item.id!==key || item.name && item.name!==key){status.gate='CONFLICT';continue;}
      const value=item.value;
      status.value=!value?'EMPTY':/^(?:undefined|null|nan)$/i.test(value)?'PLACEHOLDER':
        /^[1-9][0-9]{0,19}$/.test(value)?'POSITIVE':/^0+$/.test(value)?'ZERO':
        /^\d+$/.test(value)?'DIGITS':/^[A-Za-z0-9._~-]{1,256}$/.test(value)?'SIMPLE_TEXT':'OTHER';
      const valid=/^enc2?$|^openc$/.test(key)?/^[A-Za-z0-9._~-]{8,256}$/.test(value):
        key==='userId'?/^[1-9][0-9]{0,19}$/.test(value):/^[0-9]{1,20}$/.test(value);
      if(!valid || status.value==='PLACEHOLDER'){status.gate='SHAPE';continue;}
      // An associated form's method never runs. Only a unique hidden field
      // is copied, disconnected from its owner and from every submit control.
      const copy=host.createElement('input');copy.type='hidden';
      if(item.id)copy.id=item.id;
      if(item.name)copy.name=item.name;
      copy.value=value;host.body.append(copy);
      native.push([key,value]);status.gate='BOUND';
      for(const f of declaredFields)if(f[0]===key)f[2]=true;
    }
    replica=host.body.innerHTML;
  }
  return {scripts,gates,handler,label_binding,replica,signals,declaredFields,native,projection,sources};
}
async function offlineCourseMenu(browser,plan,bodies,origin,scope,current){
  const outcome={stage:'SETUP',clicked:0,opaque:false,offline:false,closed:false,
    frames:0,other:0,course:0,cpi:0,group:0,conflict:0,unsupported:0,errors:0,eligible:false};
  outcome.dependencies=plan.signals;
  outcome.transient=false;outcome.cleared=false;outcome.popups=0;outcome.navigated=0;
  outcome.exception_types={};
  outcome.handlers={anchor:0,ancestors:0,document:0,window:0};
  outcome.prerequisites={};
  const classify=(error,phase)=>{
    if(outcome.errors>=20)return;
    outcome.errors++;
    const text=String(error?.message||'').slice(0,512);
    const kind=/\b(?:jQuery|\$) is not (?:defined|a function)|\$ is not (?:defined|a function)/i.test(text)?'LIBRARY':
      /(?:localStorage|sessionStorage)/i.test(text)?'STORAGE':/access.*cookie|cookie.*(?:access|denied|sandbox)/i.test(text)?'COOKIE':
      /(?:SecurityError|sandbox|origin .*blocked|permission denied|cross-origin)/i.test(error?.name+' '+text)?'ORIGIN':
      /Cannot (?:read|set) propert(?:y|ies) of (?:null|undefined)/i.test(text)?'MISSING_NODE':
      error?.name==='ReferenceError'?'UNDECLARED':error?.name==='SyntaxError'?'SYNTAX':
      error?.name==='TypeError'?'TYPE':'OTHER';
    const code=phase+'_'+kind;
    outcome.exception_types[code]=(outcome.exception_types[code]||0)+1;
  };
  // These are blocked attempts, never addresses to reuse. Correlate request
  // metadata by browser frame only in memory; output a closed vocabulary.
  const attempts=[],network=new Map(),events=[];
  const note=(source,raw,frame,reason='',method='',type='')=>{
    if(attempts.length>=12){outcome.truncated=true;return;}
    const row={source,phase:live?'CLICK':'INIT',frame:!main || !frame?'UNKNOWN':frame===main?'TOP':'CHILD',
      reason:({scriptInitiated:'SCRIPT',anchorClick:'ANCHOR',formSubmissionGet:'FORM_GET',formSubmissionPost:'FORM_POST',
        metaTagRefresh:'REFRESH',httpHeaderRefresh:'REFRESH',reload:'RELOAD'})[reason]||'OTHER',
      method:!method?'UNOBSERVED':method==='GET'?'GET':method==='POST'?'POST':'OTHER',
      kind:['Document','XHR','Fetch','Script','Image','Stylesheet','Ping','WebSocket'].includes(type)?type.toUpperCase():'OTHER',
      origin:'INVALID',route:'UNKNOWN',scope:{},flags:[],fields:[],misc:0};
    attempts.push(row);
    try{
      const u=new URL(raw);
      row.origin=u.origin===origin?'SAME':u.protocol==='https:'?'EXTERNAL':'OTHER';
      row.route=u.pathname==='/mooc2-ans/work/list'?'WORK_LIST':
        u.pathname==='/mooc2-ans/mycourse/tch'?'TEACHER':
        /^\/mooc2-ans\/work\//.test(u.pathname)?'WORK_OTHER':u.pathname==='/'?'ROOT':'OTHER';
      for(const [name,flag] of [['CREDENTIAL',!!u.username||!!u.password],['HASH',raw.includes('#')],
          ['PATH_ENCODING',/%/.test(raw.split(/[?#]/,1)[0])],['QUERY_ENCODING',/%/.test(u.search)],
          ['SPACE_OR_SLASH',/[\s\\]/.test(raw)],['SEPARATOR',/;/.test(raw)],['TRAILING',/[?&]$/.test(raw)]]){
        if(flag)row.flags.push(name);
      }
      const seen=new Set();
      const all=[...u.searchParams];
      for(const [key,rule] of [['course',/^(?:courseid|moocid)$/i],['cpi',/^cpi$/i],['group',/^(?:clazzid|classid)$/i]]){
        const matches=all.filter(([k])=>rule.test(k));
        row.scope[key]=matches.length>1?'DUPLICATE':!matches.length?'ABSENT':
          !scope[key]?'UNBOUND':matches[0][1]===scope[key]?'MATCH':'CONFLICT';
      }
      const order=['courseid','clazzid','courseId','classId','clazzId','cpi','enc','openc','t','ut','userId','enc2'];
      const required=['course','group','course','group','group','cpi'];
      const actual=u.search.slice(1).split('&');
      // Never normalize or deduplicate a provider navigation for reuse.
      const literal=raw===u.href && !u.hash && !u.username && !u.password &&
        raw.startsWith(origin+'/mooc2-ans/work/list?') && !/[%#\\\s;]/.test(raw) &&
        actual.length===all.length && actual.every((v,p)=>v===all[p][0]+'='+all[p][1]);
      row.binding={order:all.length===order.length && all.every(([name],p)=>name===order[p]),
        literal,slots:[],identity:false,anchor_only:true,exact:false};
      const projected=plan.declaredFields||[];
      for(const [category,re] of [['course',/^(?:courseid|moocid)$/i],['group',/^(?:clazzid|classid)$/i],['cpi',/^cpi$/i]]){
        const subset=all.filter(([key])=>re.test(key)),names=subset.map(([k])=>k);
        const different=new Set(subset.map(([,v])=>v)).size>1;
        const precise=new Set(names).size!==names.length,lower=new Set(names.map(n=>n.toLowerCase())).size!==names.length;
        row.binding[category]={kind:!subset.length?'ABSENT':precise?'EXACT_REPEAT':lower?'CASE_REPEAT':subset.length>1?'ALIAS':'UNIQUE',
          equal:!!subset.length&&!different,expected:!!subset.length && !!scope[category] && subset.every(([,v])=>v===scope[category]),
          zero:subset.some(([,v])=>v==='0')};
      }
      for(const [position,[key,value]] of all.slice(0,20).entries()){
        const slot=order.indexOf(key);
        const hint=slot<0?'UNKNOWN':slot!==position?'REORDERED':'EXACT';
        const field=projected.filter(([k])=>k===key);
        const entry=scope.landing?.searchParams;
        const source=field.length>1?'AMBIGUOUS':field[0]?.[2]?'PROJECTED':field.length?field[0][1]?'WITHHELD':'EMPTY_CONTROL':
          projected.some(([k])=>k.toLowerCase()===key.toLowerCase())?'CASE_ALIAS':'UNDECLARED';
        const item={key:hint,source,landing:entry?.has(key)?(entry.get(key)===value?'MATCH':'DIFFERENT'):'ABSENT',
          content:/^(?:undefined|null|nan)$/i.test(value)?'PLACEHOLDER':!value?'EMPTY':'PRESENT'};
        if(position<required.length)item.bound=scope[required[position]]===value;
        if(key==='userId')row.binding.identity=/^[1-9]\d{0,19}$/.test(value)&&scope.account(value);
        if(position>=6)item.native=plan.native.some(([n,v])=>key===n && value===v);
        row.binding.slots.push(item);
      }
      const bound=row.binding;
      // The ROLE slot is opaque. It is never a course, account or permission
      // assertion. Require the exact native query template and all 11 other
      // independently verified fields before even treating it as a candidate.
      if(nativeChoice && source==='NAV' && live && bound.order && literal &&
         row.frame==='CHILD' && row.origin==='SAME' && row.route==='WORK_LIST' &&
         bound.identity && bound.course.expected && bound.cpi.expected && bound.group.expected &&
         bound.slots.every((v,p)=>v.content==='PRESENT' && (p<6||p===9||v.native))){
        const scalar=all[9][1];
        if(/^[A-Za-z0-9_-]{1,16}$/.test(scalar) && !/^(?:undefined|null|nan|true|false|post|submit|delete|update|write|save|logout|redirect|send|grade|publish|upload|action|remove|create)$/i.test(scalar)){
          bound.slots[9].source='NATIVE_CANDIDATE';
          bound.click_candidate=true;
        }
      }
      bound.exact=bound.order && literal && bound.identity && bound.course.expected && bound.cpi.expected &&
        bound.group.expected && bound.slots.every((v,p)=>v.content==='PRESENT' && (p<6||v.native));
      for(const [name,value] of all.slice(0,20)){
        const k=name.toLowerCase();
        const category=/^(?:courseid|moocid)$/.test(k)?'COURSE':k==='cpi'?'CPI':/^(?:clazzid|classid)$/.test(k)?'GROUP':
          /^(?:topicid|selectclassid|pages|size|search|status|sort|order|recycle|perspectivetype|v|t|ut)$/.test(k)?k.toUpperCase():
          /^(?:uid|userid|user|teacherid|studentid|accountid)$/i.test(k)?'IDENTITY':
          /enc|token|auth|key|signature|ticket|session|sign|credential|cookie|secret|nonce|password/i.test(k)?'PROTECTED':
          /post|submit|delete|create|remove|insert|update|send|edit|write|save|grade|logout|publish|commit|action|upload|redirect|returnurl/i.test(k)?'ACTION':'OTHER';
        if(category==='OTHER')row.misc++;
        const shape=!value?'EMPTY':/^\d+$/.test(value)?'NUMBER':/^(true|false)$/i.test(value)?'BOOLEAN':
          /^[A-Za-z0-9_.-]+$/.test(value)?'SIMPLE_TEXT':'OTHER';
        row.fields.push([category,shape,seen.has(k)?'REPEAT':'SINGLE']);
        seen.add(k);
      }
      row.limited=all.length>20;
    }catch{}
    return row;
  };
  outcome.attempts=attempts;
  outcome.truncated=false;
  if(!plan.replica){outcome.stage='NO_TEMPLATE';return outcome;}
  const isolated=await browser.newContext({serviceWorkers:'block',acceptDownloads:false,offline:true});
  // A top-level synthetic response has no parent with site privileges.
  // Its fresh origin storage is limited to this offline context and one click.
  const nonce=crypto.randomBytes(24).toString('hex');
  const policy="sandbox allow-scripts allow-same-origin; default-src 'none'; script-src 'nonce-"+nonce+
    "'; form-action 'none'; base-uri 'none'; object-src 'none'; worker-src 'none'; frame-src 'none'; connect-src 'none'";
  const role=plan.projection.find(r=>r.field==='ROLE');
  const recover=scope.list && plan.native.length===5 && role?.gate==='RUNTIME_PENDING' && role.join==='NATIVE';
  // No caller value or inferred role is installed for a direct native read.
  // When the shell has no role control and no exact global join, require a
  // verified click through the active same-origin provider menu script.
  const nativeChoice=scope.list && plan.native.length===5 && role?.location==='INLINE_CANDIDATE' &&
    role.join==='UNPROVEN' && role.evidence && !role.evidence.truncated;
  let activeProvider=false;
  const beginCoverage=async()=>{
    await client.send('Debugger.enable',{maxScriptsCacheSize:4500000});
    await client.send('Debugger.setSkipAllPauses',{skip:true});
    await client.send('Profiler.enable');
    await client.send('Profiler.startPreciseCoverage',{callCount:true,detailed:true});
    await client.send('Profiler.takePreciseCoverage');
  };
  const verifyClick=async()=>{
    const {result}=await client.send('Profiler.takePreciseCoverage');
    const expected=scope.providerBody?.replace(/\r\n?/g,'\n');
    if(!expected || result.length>120)return false;
    for(const item of result){
      const called=item.functions.filter(f=>f.ranges[0]?.count>0 && f.ranges[0]?.startOffset>=0 &&
        f.ranges[0].endOffset-f.ranges[0].startOffset>=20);
      if(!called.length)continue;
      const {scriptSource}=await client.send('Debugger.getScriptSource',{scriptId:item.scriptId});
      if(scriptSource?.replace(/\r\n?/g,'\n')!==expected)continue;
      if(called.some(f=>{
        const body=scriptSource.slice(f.ranges[0].startOffset,f.ranges[0].endOffset);
        return /(?:getAttribute|\.attr|\.data)\s*\(\s*['"](?:data-?url|url)['"]\s*\)|\.dataset\.url\b/i.test(body) &&
          (/\biframe\b|\.src\s*=|\.attr\s*\(\s*['"]src['"]/i.test(body) ||
           /\/mooc2-ans\/work\/list|[?&](?:courseid|moocid)=/i.test(body));
      }))return true;
    }
    return false;
  };
  // The browser runs only candidate classic scripts from the one bound
  // document, in a separate, uncredentialed, offline world. No source text,
  // console output, computed name, identifier or scalar is in the result.
  const runtimeRole=async()=>{
    const terminal=reason=>{role.runtime=reason;return null;};
    const {executionContextId:roleWorld}=await client.send('Page.createIsolatedWorld',{frameId:main,
      worldName:'isolated-role-'+nonce});
    const evaluate=(expression,read=false)=>client.send('Runtime.evaluate',{contextId:roleWorld,expression,
      returnByValue:true,silent:true,timeout:180,throwOnSideEffect:read,allowUnsafeEvalBlockedByCSP:false});
    const root=await client.send('Runtime.evaluate',{contextId:roleWorld,expression:'this',silent:true,timeout:180});
    if(!root.result?.objectId)return terminal('WORLD_REFUSED');
    const snapshot=async()=>{
      const properties=await client.send('Runtime.getProperties',{objectId:root.result.objectId,ownProperties:true,
        generatePreview:false,accessorPropertiesOnly:true});
      if(properties.result?.some(p=>p.name==='ut' && (p.get||p.set)))return null;
      const r=await evaluate("typeof ut==='string'||typeof ut==='number'?ut:null",true);
      if(r.exceptionDetails || !['number','string'].includes(r.result?.type))return null;
      const value=String(r.result.value);
      return /^[A-Za-z0-9_-]{1,16}$/.test(value) && !/^(?:undefined|null|true|false|nan)$/i.test(value)?value:null;
    };
    if(await snapshot()!==null)return terminal('PREEXISTING');
    const states=[];
    for(const body of plan.sources){
      // The complete original script runs as a classic script. The CDP
      // timeout and denied network precede this step. Do not eval fragments.
      const initial=await evaluate(body+'\n;void 0');
      if(initial.exceptionDetails){
        const kind=initial.exceptionDetails.exception?.className;
        role.exception=['ReferenceError','TypeError','SyntaxError','SecurityError'].includes(kind)?kind.toUpperCase():'OTHER';
      }
      const value=await snapshot();
      if(value!==null)states.push(value);
      else if(states.length)return terminal('LOST');
    }
    if(!states.length)return terminal('NO_GLOBAL');
    if(new Set(states).size!==1)return terminal('CHANGED');
    const value=states[0];
    if(!await current() || !outcome.offline || !outcome.transient)return terminal('RECHECK');
    const defined=await client.send('Runtime.evaluate',{expression:"typeof ut==='undefined'",throwOnSideEffect:true,
      returnByValue:true,timeout:160,silent:true});
    if(defined.result?.value!==true)return terminal('EXTERNAL_BINDING');
    // Define only the measured scalar in this context's separate menu realm.
    const input=await client.send('Runtime.evaluate',{expression:"Object.defineProperty(window,'ut',{value:"+
      JSON.stringify(value)+",writable:false,configurable:false});void 0",returnByValue:true,timeout:160,silent:true});
    if(input.exceptionDetails)return terminal('INSTALL');
    const read=async()=>{
      const r=await client.send('Runtime.evaluate',{expression:'ut',returnByValue:true,throwOnSideEffect:true,silent:true,timeout:160});
      return !r.exceptionDetails && r.result?.value===value && await snapshot()===value;
    };
    if(!await read())return terminal('MISMATCH');
    role.runtime='CONFIRMED';role.location='RUNTIME_GLOBAL';role.gate='BOUND';
    plan.native.push(['ut',value]);
    return read;
  };
  const html='<!doctype html><meta charset=utf-8>'+plan.replica+
    bodies.map(b=>'<script nonce="'+nonce+'">'+b+'</script>').join('');
  let once=false,live=false,main=null,client=null,world=null,pristine=false,dirty=false;
  try{
    const tab=await isolated.newPage();
    client=await isolated.newCDPSession(tab);
    isolated.on('page',pop=>{
      if(pop!==tab){
        outcome.popups=Math.min(20,outcome.popups+1);
        pop.close({runBeforeUnload:false}).catch(()=>{});
      }
    });
    tab.on('framenavigated',frame=>{if(frame===tab.mainFrame() && frame.url()!==origin+'/')outcome.navigated++;});
    client.on('Network.responseReceived',e=>{
      if(e.type!=='Document' || e.response.url!==origin+'/' || e.response.status!==200)dirty=true;
    });
    await isolated.routeWebSocket('**/*',socket=>{outcome.other++;socket.close().catch(()=>{});});
    await isolated.route('**/*',async route=>{
      const r=route.request();
      if(!once && r.method()==='GET' && r.url()===origin+'/' && r.isNavigationRequest() && r.frame()===tab.mainFrame()){
        once=true;
        // Offline mode, CSP and abort-only routing precede this memory response.
        return route.fulfill({status:200,contentType:'text/html; charset=utf-8',body:html,headers:{
          'Content-Security-Policy':policy,'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
          'X-DNS-Prefetch-Control':'off','X-Content-Type-Options':'nosniff'}});
      }
      outcome.other++;
      note('ROUTE',r.url(),null,'',r.method(),r.resourceType()==='document'?'Document':'Other');
      await route.abort().catch(()=>{});
    });
    // The teacher context is never copied. Explicit list mode projects only the six allowlisted native hidden values.
    tab.on('pageerror',error=>classify(error,live?'CLICK':'LOAD'));
    await client.send('Page.enable');
    await client.send('Network.enable');
    await client.send('Network.setBypassServiceWorker',{bypass:true});
    await client.send('Network.setCacheDisabled',{cacheDisabled:true});
    await isolated.setOffline(true);
    await client.send('Network.emulateNetworkConditions',{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});
    client.on('Network.requestWillBeSent',e=>{
      if(!once || e.request.url===origin+'/' && !main || !e.request.url.startsWith('http'))return;
      const row=note('REQUEST',e.request.url,e.frameId,'',e.request.method,e.type);
      if(row && network.size<12)network.set(e.requestId,row);
    });
    client.on('Network.loadingFailed',e=>{
      const row=network.get(e.requestId);
      if(row)row.outcome=e.blockedReason==='inspector'?'INSPECTOR':e.blockedReason==='csp'?'CSP':'DENIED';
    });
    client.on('Page.frameRequestedNavigation',e=>{
      if(!live || !e.url || e.url==='about:blank')return;
      const hit=note('NAV',e.url,e.frameId,e.reason,'','Document');
      if(hit && events.length<3)events.push({hit,frame:e.frameId,raw:e.url});
      if(e.frameId===main || e.reason!=='scriptInitiated' && !hit?.binding?.exact && !hit?.binding?.click_candidate){outcome.other++;return;}
      try{
        const u=new URL(e.url);
        if(u.origin!==origin || u.pathname!=='/mooc2-ans/work/list' || u.username || u.password || u.hash ||
            /[%#\\\s;]/.test(e.url)){outcome.other++;return;}
        outcome.frames++;
        const all=[...u.searchParams];
        const pick=re=>all.filter(([k])=>re.test(k)).map(([,v])=>v);
        for(const [key,re] of [['course',/^(?:courseid|moocid)$/i],['cpi',/^cpi$/i],['group',/^(?:clazzid|classid)$/i]]){
          const values=pick(re);
          if(values.length===1 && values[0]===scope[key])outcome[key]++;
          else if(values.length && !hit?.binding?.exact && !hit?.binding?.click_candidate)outcome.conflict++;
        }
        if(!hit?.binding?.exact && !hit?.binding?.click_candidate && all.some(([k])=>!/^(?:courseid|moocid|cpi|clazzid|classid)$/i.test(k)))outcome.unsupported++;
      }catch{outcome.other++;}
    });
    if(!await current()){outcome.stage='RECHECK';return outcome;}
    await tab.goto(origin+'/',{waitUntil:'domcontentloaded',timeout:2400});
    if(!once || !await current()){outcome.stage='RECHECK';return outcome;}
    await client.send('Network.setBlockedURLs',{urls:['*']});
    const {frameTree}=await client.send('Page.getFrameTree');main=frameTree.frame.id;
    const {executionContextId}=await client.send('Page.createIsolatedWorld',{frameId:main});
    world=executionContextId;
    const proof=await client.send('Runtime.evaluate',{contextId:executionContextId,returnByValue:true,
      expression:"window.origin==="+JSON.stringify(origin)+" && navigator.onLine===false && document.querySelectorAll('a[data-url]').length===1 && typeof localStorage.length==='number' && typeof sessionStorage.length==='number' && window.top===window && !window.opener" });
    if(proof.result?.value!==true){outcome.stage='SANDBOX';return outcome;}
    outcome.transient=true;outcome.offline=true;
    const anchor=tab.locator('a[data-url="/mooc2-ans/work/list"]');
    if(await anchor.count()!==1 || !await current()){outcome.stage='BINDING';return outcome;}
    // A delegated initializer can run from DOM-ready after the markup
    // commits. Wait once for a listener without calling provider helpers.
    await client.send('Runtime.enable');
    const inspect=async()=>{
      const shape=await client.send('Runtime.evaluate',{contextId:executionContextId,returnByValue:true,
        expression:"({frames:Math.min(20,document.querySelectorAll('iframe').length),course:!!document.querySelector('input[id=courseId i],input[id=moocId i]'),cpi:!!document.querySelector('input[id=cpi i]'),group:!!document.querySelector('input[id=clazzid i],input[id=classid i]')})"});
      if(shape.result?.value)outcome.prerequisites=shape.result.value;
      const {root}=await client.send('DOM.getDocument',{depth:1});
      const {nodeId}=await client.send('DOM.querySelector',{nodeId:root.nodeId,selector:'a[data-url]'});
      if(!nodeId)return;
      const group={anchor:0,ancestors:0,document:0,window:0};
      for(const [where,expression] of [['anchor','this'],['ancestors','this.parentElement'],['document','this.ownerDocument'],['window','this.ownerDocument.defaultView']]){
        let obj=(await client.send('DOM.resolveNode',{nodeId,executionContextId})).object.objectId;
        for(let index=0;index<(where==='ancestors'?10:1);index++){
          const ref=await client.send('Runtime.callFunctionOn',{objectId:obj,functionDeclaration:'function(){return '+expression+'}'});
          obj=ref.result?.objectId;if(!obj)break;
          const target=where==='window'?await client.send('Runtime.evaluate',{expression:'window'}):
            await client.send('DOM.resolveNode',await client.send('DOM.describeNode',{objectId:obj}).then(q=>({backendNodeId:q.node.backendNodeId})));
          const events=await client.send('DOMDebugger.getEventListeners',{objectId:target.object?.objectId||target.result?.objectId,depth:1,pierce:false});
          group[where]=Math.min(20,group[where]+events.listeners.filter(v=>v.type==='click').length);
        }
      }
      outcome.handlers=group;
    };
    await tab.waitForTimeout(125);
    await bounded(inspect(),650,'MENU_LISTENER_UNCONFIRMED').catch(()=>{});
    if(dirty || outcome.popups || outcome.navigated || isolated.pages().length!==1 || tab.url()!==origin+'/' || !await current()){
      outcome.stage='RECHECK';return outcome;
    }
    let sameRole=null;
    if(recover && await current() && !dirty && !outcome.popups && !outcome.navigated){
      sameRole=await runtimeRole().catch(()=>{role.runtime='REFUSED';return null;});
    }
    if(scope.list){
      outcome.controls=plan.projection;
      outcome.account_control=plan.native.some(([k,v])=>k==='userId' && scope.account(v))?'MATCH':'UNPROVEN';
    }
    if(nativeChoice){
      role.gate='CLICK_REQUIRED';
      if(!scope.providerBody || !await current() || !outcome.offline || !outcome.transient ||
          !await beginCoverage().then(()=>true).catch(()=>false)){outcome.stage='CLICK_SCOPE';return outcome;}
    }
    if(scope.list && (plan.native.length!==(nativeChoice?5:6) || !plan.native.some(([name,v])=>name==='userId'&&scope.account(v)))){
      outcome.stage='CONTROL_SCOPE';return outcome;
    }
    live=true;
    await anchor.click({timeout:950,noWaitAfter:true});
    outcome.clicked=1;
    await tab.waitForTimeout(200);
    live=false;
    if(nativeChoice){
      activeProvider=await bounded(verifyClick(),900,'NATIVE_CLICK_UNPROVEN').catch(()=>false);
      role.executed=activeProvider;
    }
    const intact=!dirty && !outcome.popups && !outcome.navigated && isolated.pages().length===1 && tab.url()===origin+'/';
    if(sameRole && (!await sameRole() || !await current())){
      role.runtime='CHANGED';role.gate='MISMATCH';outcome.stage='ROLE_CHANGED';return outcome;
    }
    if(scope.list && intact && outcome.frames===1 && events.length===1 && !outcome.truncated){
      const {hit,frame,raw}=events[0];
      const nativeRoute=nativeChoice && activeProvider && hit.binding?.click_candidate &&
        outcome.attempts.filter(e=>e.phase==='CLICK' && e.source==='NAV').length===1;
      if((hit.binding?.exact || nativeRoute) && hit.frame==='CHILD' && hit.origin==='SAME' && hit.route==='WORK_LIST' &&
         ['SCRIPT','OTHER'].includes(hit.reason) && !outcome.errors && !outcome.navigated){
        try{
          const owner=await client.send('DOM.getFrameOwner',{frameId:frame});
          const node=(await client.send('DOM.describeNode',{backendNodeId:owner.backendNodeId})).node;
          const attrs=node.attributes||[],pos=attrs.indexOf('src');
          const source=pos<0?'':attrs[pos+1];
          hit.owner=node.nodeName==='IFRAME' && !attrs.includes('srcdoc') && !!source &&
            [raw,raw.slice(origin.length)].includes(source) && new URL(source,origin).href===raw;
          if(hit.owner && !outcome.other && !outcome.conflict && !outcome.unsupported && await current()){
            if(nativeRoute){
              role.gate='BOUND';role.location='OBSERVED_MENU';role.runtime='NATIVE_IFRAME';
              hit.binding.slots[9].source='NATIVE_CONTROL';hit.binding.slots[9].native=true;hit.binding.exact=true;
            }
            scope.target=raw;
          }
        }catch{hit.owner=false;}
      }
    }
    outcome.stage=!intact?'BLOCKED_NAVIGATION':await current()?'OBSERVED':'SESSION_CHANGED';
    return outcome;
  }catch{outcome.stage='REFUSED';return outcome;}
  finally{
    try{
      if(client && world){
        const cleared=await client.send('Runtime.evaluate',{contextId:world,returnByValue:true,
          expression:"localStorage.clear();sessionStorage.clear();!localStorage.length && !sessionStorage.length"});
        pristine=cleared.result?.value===true;
      }
      await isolated.clearCookies();
      outcome.cleared=pristine;
    }catch{outcome.cleared=false;}
    await isolated.close();
    outcome.closed=true;
    if(!outcome.cleared){
      outcome.stage='CLEANUP_REFUSED';outcome.attempts=[];
      for(const k of ['course','cpi','group','frames'])outcome[k]=0;
    }
  }
}
async function menuScriptBytes(browser,url){
  // A temporary context without inherited storage acquires one declared JS
  // document. The response is never committed, redirects never continue.
  // One response cannot set ambient cookies for any subsequent asset.
  const ctx=await browser.newContext({serviceWorkers:'block',acceptDownloads:false});
  let tab,client,reason='TRANSPORT';
  let initial=null,answer=null,finish;
  const completed=new Promise(resolve=>{finish=resolve;});
  try{
    tab=await ctx.newPage();client=await ctx.newCDPSession(tab);
    const {frameTree}=await client.send('Page.getFrameTree');
    await client.send('Network.enable');
    await client.send('Network.setBypassServiceWorker',{bypass:true});
    await client.send('Network.setCacheDisabled',{cacheDisabled:true});
    await client.send('Emulation.setScriptExecutionDisabled',{value:true});
    const stop=id=>client.send('Fetch.failRequest',{requestId:id,errorReason:'BlockedByClient'}).catch(()=>{}).finally(finish);
    const guard=async e=>{
      const {requestId:id,request:r,responseStatusCode:status,responseHeaders:headers=[]}=e;
      const deny=category=>{reason=category;return stop(id);};
      if(e.responseErrorReason)return deny('TRANSPORT');
      if(e.redirectedRequestId || status>=300 && status<400 || headers.some(h=>/^location$/i.test(h.name)))return deny('REDIRECT');
      if(e.frameId!==frameTree.frame.id || e.resourceType!=='Document' || r.method!=='GET' || r.url!==url ||
          r.hasPostData || r.postData || r.postDataEntries?.length)return deny('REQUEST');
      if(Object.keys(r.headers).some(n=>/^(cookie|authorization|proxy-authorization)$/i.test(n)))return deny('CREDENTIAL');
      if(!status && !initial){initial=id;return client.send('Fetch.continueRequest',{requestId:id,interceptResponse:true});}
      if(id!==initial)return deny('REQUEST');
      if([401,403,407].includes(status))return deny('AUTH');
      if(status===404 || status===410)return deny('MISSING');
      if(status===429 || headers.some(h=>/^retry-after$/i.test(h.name)))return deny('DEFERRED');
      if([408,500,502,503,504].includes(status))return deny('TRANSIENT');
      if(status!==200)return deny('HTTP');
      if(!reviewAssetResponse('script',r,status,headers))return deny('RESPONSE');
      if(headers.some(h=>/^content-length$/i.test(h.name) && (!/^\d+$/.test(h.value)||Number(h.value)>768000)))return deny('SIZE');
      reason='BODY';
      const result=await client.send('Fetch.getResponseBody',{requestId:id});
      const bytes=Buffer.from(result.body,result.base64Encoded?'base64':'utf8');
      if(!bytes.length || bytes.length>768000)return deny('SIZE');
      reason='ENCODING';
      const text=new TextDecoder('utf8',{fatal:true}).decode(bytes);
      // Retain the previous rejection for mixed markup in a JS response.
      if(/<\/script[\s/>]/i.test(text))return deny('MARKUP');
      answer=text;
      return stop(id);
    };
    client.on('Fetch.requestPaused',e=>guard(e).catch(()=>stop(e.requestId)));
    await client.send('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Request'}]});
    const navigation=tab.goto(url,{waitUntil:'commit',timeout:3500}).catch(()=>null);
    await bounded(completed,4000,'COURSE_REQUEST_UNCONFIRMED').catch(()=>{reason='TIMEOUT';});
    await navigation;
    return answer?{body:answer}:{failure:reason};
  }catch{return {failure:reason};}
  finally{
    // Chromium may process response cookies before Fetch.failRequest. Never
    // reuse this context, inspect cookie values or clear the provider context.
    let cleaned=false;
    try{
      await ctx.setOffline(true);
      await ctx.clearCookies();
      cleaned=true;
    }catch{}
    await ctx.close();
    if(!cleaned)throw new Error('STATIC_STORAGE_UNCONFIRMED');
  }
}
async function courseMenuEvidence(context,plan,landing,current,scope,replay){
  const result={stage:'TEMPLATE',gates:plan.gates,handler:plan.handler,label_binding:plan.label_binding,declared:0,eligible:0,received:0,read_data:0,listen:0,work_path:0,
    frame_target:0,course_join:0,cpi_join:0,write_near:0,linked:0,
    blocked:true,closed:false};
  const origin=new URL(landing).origin;
  if(!plan?.scripts?.length || !await current())return result;
  result.declared=plan.scripts.length;
  const urls=new Set();
  for(const raw of plan.scripts){
    if(typeof raw!=='string' || !raw.startsWith('/') && !raw.startsWith(origin+'/') ||
        /[%#\\\s;]|\/\.{1,2}\//.test(raw) || raw.startsWith('//'))continue;
    try{
      const url=new URL(raw,origin);
      if(!/(?:^|[./_-])(?:post|save|submit|delete|remove|commit|publish|update|approve|grade|send|export|upload|import|create|insert|change|write|logout|login|redirect|action)(?:[./_-]|$)/i.test(url.pathname) &&
         (raw===url.href || raw===url.pathname+url.search) && reviewAssetPolicy(url.href,'script',origin)==='permitted' &&
         (!url.search || /^\?v=[A-Za-z0-9_.-]{1,32}$/.test(url.search)))urls.add(url.href);
    }catch{}
  }
  result.eligible=urls.size;
  if(!urls.size || urls.size>20){result.stage=urls.size?'ASSET_LIMIT':'NO_ELIGIBLE';return result;}
  const browser=context.browser();
  if(!browser){result.stage='NO_BROWSER';return result;}
  result.refused={};
  result.retry={attempted:0,recovered:0};
  const deny=reason=>{result.refused[reason]=(result.refused[reason]||0)+1;};
  const start=Date.now();
  try{
    let budget=3500000;
    const queue=[...urls];
    const documents=new Map();
    let index=0;
    const worker=async()=>{
      while(index<queue.length && budget>0 && Date.now()-start<8700){
        const url=queue[index++];
        if(!await current())return;
        const acquire=()=>menuScriptBytes(browser,url).catch(e=>({
          failure:e?.message==='STATIC_STORAGE_UNCONFIRMED'?'CLEANUP':'CONTEXT'
        }));
        let fetched=await acquire();
        // Only a declared, anonymous, cache-disabled static GET that ended
        // with an explicit transient HTTP response can be reacquired once.
        if(fetched.failure==='TRANSIENT' && !result.retry.attempted && Date.now()-start<7500 && await current() && !result.retry.attempted){
          result.retry.attempted=1;
          fetched=await acquire();
          result.retry.recovered=+!!fetched.body;
        }
        if(fetched.failure){deny(fetched.failure);continue;}
        const body=fetched.body;
        if(body.length>budget){deny('BUDGET');continue;}
        budget-=body.length;
        documents.set(url,body);
      }
    };
    await Promise.all([worker(),worker(),worker()]);
    if(!await current()){result.stage='SESSION_CHANGED';return result;}
    while(index<queue.length){index++;deny(budget<=0?'BUDGET':'DEADLINE');}
    for(const url of queue){
      const body=documents.get(url);
      if(!body)continue;
      result.received++;
      const read=/(?:getAttribute|\.attr|\.data)\s*\(\s*['"](?:data-?url|url)['"]\s*\)|\.dataset\.url\b/i.test(body);
      const click=/\.click\s*\(|\.on\s*\(\s*['"]click|addEventListener\s*\(\s*['"]click/i.test(body);
      const frame=/\biframe\b|\.src\s*=|\.attr\s*\(\s*['"]src['"]/i.test(body);
      const path=body.includes('/mooc2-ans/work/list');
      const ids=/[?&](?:courseid|moocid)=/i.test(body),who=/[?&]cpi=/i.test(body);
      result.read_data+=+read;result.listen+=+click;result.frame_target+=+frame;result.work_path+=+path;
      result.course_join+=+ids;result.cpi_join+=+who;
      result.write_near+=+/(?:\.submit\s*\(|\.post\s*\(|method\s*:\s*['"]post['"])/i.test(body);
      if(read && click && (frame || path))result.linked++;
    }
    if(replay && result.linked===1 && result.received===result.eligible && await current()){
      const bodies=queue.map(url=>documents.get(url));
      if(scope.list && plan.sources?.length){
        // Require the provider's own unique native URL builder and check the actual browser binding.
        const handlers=bodies.filter(b=>
          /(?:getAttribute|\.attr|\.data)\s*\(\s*['"](?:data-?url|url)['"]\s*\)|\.dataset\.url\b/i.test(b) &&
          /\.click\s*\(|\.on\s*\(\s*['"]click|addEventListener\s*\(\s*['"]click/i.test(b) &&
          /\biframe\b|\.src\s*=|\.attr\s*\(\s*['"]src['"]/i.test(b));
        const re=/[?&]ut=['"]\s*\+\s*(?:(?:window|globalThis)\.)?ut\s*\+\s*['"]&userId=/g;
        const unique=handlers.length===1 && [...handlers[0].matchAll(re)].length===1;
        const role=plan.projection.find(p=>p.field==='ROLE');
        // A query fragment is not a write to a JavaScript binding. Other
        // bundles can legitimately define a local variable of the same name.
        // Only the actual menu builder can participate in a confirmed join.
        const mutable=unique && /(?:^|[^?&\w$])ut\s*(?:\+\+|--|=(?!=)|[+\-*/]=)/.test(handlers[0]);
        role.join=unique?'NATIVE':'UNPROVEN';
        if(handlers.length===1)scope.providerBody=handlers[0];
        if(unique && !mutable){
          role.gate='RUNTIME_PENDING';
        }else role.gate=mutable?'MUTATION':'NATIVE_CONTROL_REQUIRED';
      }
      result.observation=await offlineCourseMenu(browser,plan,bodies,origin,scope,current);
    }
    result.stage='STATIC_ONLY';
    return result;
  }catch{return {...result,stage:'PROBE_BLOCKED'};}
  finally{result.closed=true;}
}

// Reuse the already intercepted and verified teacher shell as an inert parent.
// No second shell GET, signing, fallback URL, or script activation is permitted.
// Fixed observations for the already intercepted official list. Parsed in
// a scriptless iframe. No href, identifier, class, title, code or free text
// is included in this receipt.
function nativeListShape(){
  const count=selector=>Math.min(500,document.querySelectorAll(selector).length);
  const scripts=[...document.scripts].filter(n=>!n.src).slice(0,32).map(n=>n.textContent.slice(0,100000));
  const has=re=>scripts.some(body=>re.test(body));
  const text=(document.body?.textContent||'').slice(0,120000);
  const selectors=['courseid','cpi','clazzid','selectClassid','topicid','perspectiveType','pages','v','status'];
  const controls=[...document.querySelectorAll('input[type=hidden]')].slice(0,1200);
  const fields=selectors.map(k=>{
    const all=controls.filter(n=>n.id===k||n.name===k);
    if(all.length!==1)return all.length?'REPEAT':'ABSENT';
    const value=all[0].value;
    return !value?'EMPTY':/^0+$/.test(value)?'ZERO':/^\d{1,20}$/.test(value)?'NUMERIC':'OTHER';
  });
  const entries=[...document.querySelectorAll('a[href]')].slice(0,1000);
  const native={list:0,review:0,non_get:0,offsite:0,conflict:0,bound:0};
  const scope=new URL(location.href);
  for(const el of entries){
    try{
      const u=new URL(el.href,location.href);
      if(u.pathname==='/mooc2-ans/work/list')native.list++;
      if(u.pathname!=='/mooc2-ans/work/mark')continue;
      native.review++;
      if(u.origin!==scope.origin || u.username || u.password || u.hash){native.offsite++;continue;}
      if(el.matches('[onclick],[download],[ping]')||el.closest('form'))native.non_get++;
      if(['courseid','cpi'].every(k=>u.searchParams.getAll(k).length===1 &&
        u.searchParams.get(k)===scope.searchParams.get(k)))native.bound++;else native.conflict++;
    }catch{}
  }
  return {controls:fields,rows:count('ul > li[id]'),content:count('div.list_li_content'),actions:count('a.jb_btn.piyueBtn'),
    pending:Math.min(500,(text.match(/待批(?:阅|改)?/g)||[]).length),review:Math.min(500,(text.match(/批阅/g)||[]).length),
    frames:count('iframe'),tables:count('table'),items:count('li'),headers:count('div.banji_select_box'),
    paging:count('div.pageDiv'),page_items:count('div.pageDiv > ul > li'),hidden:Math.min(1200,controls.length),
    styles:count('link[rel=stylesheet]'),external:count('script[src]'),inline:scripts.length,
    list_script:has(/\/mooc2-ans\/work\/list\b/),xhr:has(/\b(?:ajax|fetch|XMLHttpRequest)\s*\(/i),
    pager_init:has(/(?:pageDiv|pageSize|\.paging\s*\(|\.pagination\s*\()/i),ajax_target:has(/\.(?:load|html)\s*\(/i),
    login:/登录超星|扫码登录|账号登录|请先登录/.test(text),denied:/无权限|没有权限|无权访问|权限不足/.test(text),
    loading:/正在加载|请稍候|加载中/.test(text),native,limited:document.scripts.length>32||entries.length===1000||controls.length===1200};
}
async function nativeMenuList(tab,client,landing,target,current,identity,raw,replacing=null){
  const proof={stage:'BINDING',list_get:0,closed:false,read_only:true,write_enabled:false};
  const context=tab.context();
  let initial=false,sent=false,held=false,denied=false;
  const protect="default-src 'none'; script-src 'none'; connect-src 'none'; object-src 'none'; form-action 'none'; "+
    "worker-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; sandbox allow-same-origin; ";
  const headers=policy=>({'Content-Security-Policy':protect+policy,'Referrer-Policy':'no-referrer',
    'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-DNS-Prefetch-Control':'off'});
  try{
    if(!await current())return proof;
    if(!replacing)await client.send('Fetch.disable');
    // Use the existing isolated target only. The original shell is already
    // intercepted; its parent response is memory-only and contains no JS.
    const shell=new URL(landing);
    const source=new URL(target);
    if(!teacherLanding(shell) || source.origin!==shell.origin || source.pathname!=='/mooc2-ans/work/list' ||
        !await current())return proof;
    const transport=await context.newCDPSession(tab);
    try{
      await transport.send('Network.enable');
      await transport.send('Network.setBypassServiceWorker',{bypass:true});
      await transport.send('Network.setCacheDisabled',{cacheDisabled:true});
      const {frameTree}=await transport.send('Page.getFrameTree');
      const frame=frameTree.frame.id;
      let requestId=null;
      const stop=id=>transport.send('Fetch.failRequest',{requestId:id,errorReason:'BlockedByClient'}).catch(()=>{});
      const reply=(id,body,policy)=>transport.send('Fetch.fulfillRequest',{requestId:id,responseCode:200,
        responseHeaders:Object.entries({'Content-Type':'text/html; charset=utf-8',...headers(policy)}).map(([name,value])=>({name,value})),
        body:Buffer.from(body,'utf8').toString('base64')});
      const guard=async e=>{
        const {requestId:id,request:r,responseStatusCode:status,responseHeaders:fields=[]}=e;
        const refuse=reason=>{denied=true;proof.stage=reason;return stop(id);};
        if(e.resourceType!=='Document')return stop(id);
        if(r.method!=='GET' || r.hasPostData || r.postData || r.postDataEntries?.length ||
           e.responseErrorReason || e.redirectedRequestId || denied)return refuse('REQUEST');
        if(!initial && e.frameId===frame && !status && r.url===landing){
          initial=true;
          if(!await current())return refuse('SESSION_CHANGED');
          const title=(raw.match(/<title[^>]*>[^<]{1,256}<\/title>/i)||[])[0];
          if(!title)return refuse('TITLE');
          return reply(id,'<!doctype html>'+title+'<body></body>',"frame-src "+shell.origin+"/mooc2-ans/work/list");
        }
        if(!initial || e.frameId===frame || r.url!==target)return refuse('DESTINATION');
        if(!status && !sent && !requestId && held){
          requestId=id;
          if(!await current() || tab.url()!==landing || await session(context,tab)!==identity)return refuse('ACCOUNT');
          const {frameTree:now}=await transport.send('Page.getFrameTree');
          if(now.frame.id!==frame || now.frame.url!==landing || now.childFrames?.length!==1 ||
             now.childFrames?.[0]?.frame?.id!==e.frameId || !await current())return refuse('CHILD_SCOPE');
          sent=true;proof.list_get=1;proof.stage='GET';
          return transport.send('Fetch.continueRequest',{requestId:id,interceptResponse:true});
        }
        if(!sent || id!==requestId || status!==200)return refuse('HTTP');
        const h=name=>fields.filter(x=>x.name.toLowerCase()===name).map(x=>x.value);
        const mime=h('content-type'),length=h('content-length');
        if(mime.length!==1 || !/^text\/html(?:\s*;\s*charset\s*=\s*["']?utf-8["']?)?$/i.test(mime[0]) ||
           ['location','refresh','content-disposition'].some(k=>h(k).length) ||
           length.length>1 || length.some(v=>!/^\d+$/.test(v)||Number(v)>2097152))return refuse('MIME');
        const res=await transport.send('Fetch.getResponseBody',{requestId:id});
        const bytes=Buffer.from(res.body,res.base64Encoded?'base64':'utf8');
        if(!bytes.length || bytes.length>2097152 || !await current() || await session(context,tab)!==identity)
          return refuse('READBACK');
        const html=new TextDecoder('utf-8',{fatal:true}).decode(bytes);
        if(/<(?:base|object|embed)\b|<meta\b[^>]*http-equiv\s*=\s*['"]?refresh|<input\b[^>]*type\s*=\s*['"]?password/i.test(html))
          return refuse('UNSAFE_BODY');
        proof.stage='HTML';
        return reply(id,html,"frame-src 'none'");
      };
      transport.on('Fetch.requestPaused',event=>guard(event).catch(()=>{denied=true;proof.stage='GUARD';return stop(event.requestId);}));
      await transport.send('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Request'}]});
      await client.send('Network.setBlockedURLs',{urls:[]});
      if(replacing){
        const {frameTree:tree}=await transport.send('Page.getFrameTree');
        if(tree.frame.url!==landing || tree.childFrames?.length!==1 ||
           tree.childFrames[0].frame.url!==replacing.url() || !await current())return proof;
        initial=true;held=true;proof.stage='TRANSITION';
        // Only this exact authenticated child. The shell and every other
        // tab retain their URL and original browser-assigned identity.
        await replacing.goto(target,{waitUntil:'domcontentloaded',timeout:5800});
      }else{
        proof.stage='SHELL';
        await tab.goto(landing,{waitUntil:'domcontentloaded',timeout:2400});
        if(!initial || denied || !await current() || tab.url()!==landing)return proof;
        held=true;
        const {frameTree:root}=await transport.send('Page.getFrameTree');
        const {executionContextId}=await transport.send('Page.createIsolatedWorld',{frameId:root.frame.id});
        const mounted=await transport.send('Runtime.callFunctionOn',{executionContextId,returnByValue:true,
          functionDeclaration:function(href){
            const frame=document.createElement('iframe');frame.width='1350';frame.height='1200';
            frame.setAttribute('sandbox','allow-same-origin');frame.referrerPolicy='no-referrer';
            frame.src=href;document.body.replaceChildren(frame);return true;
          }.toString(),arguments:[{value:target}]});
        if(!mounted.result?.value)return proof;
        await tab.waitForURL(landing,{timeout:1000,waitUntil:'commit'});
      }
      const ready=tab.frames().find(f=>f.parentFrame()===tab.mainFrame() && f.url()===target) || await tab.waitForEvent('framenavigated',{predicate:f=>f.parentFrame()===tab.mainFrame() && f.url()===target,timeout:4900})
        .catch(()=>tab.frames().find(f=>f.parentFrame()===tab.mainFrame() && f.url()===target));
      if(!ready || proof.stage!=='HTML' || denied || replacing && ready!==replacing)return proof;
      await ready.waitForLoadState('domcontentloaded',{timeout:1800});
      await transport.send('Network.setBlockedURLs',{urls:['*']});
      proof.structure=await ready.evaluate(nativeListShape);
      if(proof.structure.paging && proof.structure.pager_init && !proof.structure.page_items){
        loadedListPagers.set(ready,null);
        const rendered=await teacherListControl(tab,ready,source).catch(()=>({report:{stage:'OFFLINE_FAILED'}}));
        proof.controls=rendered.report;
        if(rendered.report.closed && rendered.pager)loadedListPagers.set(ready,rendered.pager);
      }
      if(!replacing)initialTeacherLists.set(tab,{frame:ready,source:target,outer:landing,owner:identity,current});
      else{
        initialTeacherLists.delete(tab);
        await rememberTeacherList(tab,ready,source,shell,identity);
      }
      const list=await assignmentList(tab,ready);
      const summary=list.summary,diagnostics=summary.diagnostics;
      proof.readback={account:list.identity===identity,session:await current() && await session(context,tab)===identity,
        shell:tab.url()===landing,frame:ready.url()===target && ready.parentFrame()===tab.mainFrame(),denied,
        dom:diagnostics.dom,selection:diagnostics.native_selection,links:diagnostics.links,bindings:diagnostics.bindings,
        visible:summary.visible_rows.length,candidates:list.candidates.length,exact:list.rows.length,
        page:!!summary.current_page,pager:Math.min(50,summary.available_pages.length),assets:diagnostics.asset_policy,
        menu_response:!!diagnostics.menu_response};
      if(list.identity!==identity || !await current() || await session(context,tab)!==identity || tab.url()!==landing ||
          ready.url()!==target || denied || !list.summary.visible_rows.length ||
          !list.candidates.length && !list.rows.length){proof.stage='ROWS_UNCONFIRMED';return proof;}
      if(list.summary.diagnostics.native_selection.scope_rejected || list.summary.diagnostics.native_selection.session_rejected){proof.stage='ROW_SCOPE';return proof;}
      proof.stage='LIST_BOUND';proof.assignment_list=list.summary;proof.page_id=list.page_id;
      return proof;
    }finally{await transport.detach().catch(()=>{});}
  }catch{return proof;}
}
async function readBoundShell(page,bound,entry,identity,menuProbe=false,replay=false,list=false) {
  const context=page.context(),cdp=await context.newCDPSession(page);
  let keep=false;
  const counts={entry_get:0,shell_get:0,landing_get:0,html:0,closed:false};
  const result=stage=>({course_shell:{stage,...counts},read_only:true,write_enabled:false});
  let stage='SETUP',first=null,target=null,next=null,landing=null,finalId=null,raw=null,done;
  const completed=new Promise(resolve=>{done=resolve;});
  const current=async()=>!bound.source.isClosed() && bound.source.context()===context &&
    await session(context,bound.source)===identity && bound.identity===identity &&
    courseProofFrames([bound.source],familyOf(entry.href),entry.origin).includes(bound.frame);
  const refuse=async (id,reason)=>{
    if(stage!=='BODY')stage=reason;
    await cdp.send('Fetch.failRequest',{requestId:id,errorReason:'BlockedByClient'}).catch(()=>{});
    done();
  };
  try {
    if(entry.origin!=='https://mooc1.xuexitong.com' || !await current())return result('SOURCE');
    const {frameTree}=await cdp.send('Page.getFrameTree');
    await cdp.send('Network.enable');
    await cdp.send('Network.setBypassServiceWorker',{bypass:true});
    await cdp.send('Network.setCacheDisabled',{cacheDisabled:true});
    await cdp.send('Emulation.setScriptExecutionDisabled',{value:true});
    const guard=async e=>{
      const {requestId:id,request:r,responseStatusCode:status,responseHeaders:headers=[]}=e;
      if(e.frameId!==frameTree.frame.id || e.resourceType!=='Document' || r.method!=='GET' ||
         r.hasPostData || r.postData || r.postDataEntries?.length || e.responseErrorReason)return refuse(id,'NETWORK_SCOPE');
      const header=name=>headers.filter(h=>h.name.toLowerCase()===name).map(h=>h.value);
      if(!status && stage==='ENTRY' && !first && !e.redirectedRequestId && r.url===entry.href){
        first=id;stage='ENTRY_SENT';counts.entry_get++;
        return cdp.send('Fetch.continueRequest',{requestId:id,interceptResponse:true});
      }
      if(status && id===first && stage==='ENTRY_SENT' && status===302 && r.url===entry.href){
        const locations=header('location');
        if(locations.length!==1 || /[\s\\#%]/.test(locations[0]) || !/^(?:\/[^/]|https:\/\/)/.test(locations[0]))
          return refuse(id,'LOCATION');
        target=new URL(locations[0],entry).href;
        // A normalized path is never a substitute for the actual provider
        // Location. Accept only its exact absolute or root-relative spelling.
        const exact=locations[0]===target || locations[0]===target.slice(entry.origin.length);
        const accepted=exact && nativeShellTarget(entry,target);
        const account=await current();
        if(!accepted || !account){
          counts.target_checks=shellTargetEvidence(entry,target,locations[0],account);
          const checks=counts.target_checks;
          if(exact && account && checks.entry_template && checks.prefix && checks.wire && checks.no_credentials &&
             checks.course && checks.cpi && checks.options && checks.count && checks.unique && checks.positions.every(Boolean) &&
             checks.class_positive && checks.perspective_boolean && checks.extra.every(k=>k.shape && k.boolean && !k.secret) &&
             checks.extra[0].denied && checks.extra.slice(1).every(k=>!k.denied)){
            const proof=redirectShape(target,entry,true);
            proof.shellEvidence=true;
            await bounded(courseSourceProof([bound.source],context,entry,target,proof,identity),
              3500,'COURSE_REQUEST_UNCONFIRMED').catch(()=>{});
            if(proof.shellSources && await current()){
              checks.sources=proof.shellSources;
              const pair=publicCoursePair(target,checks,proof);
              if(pair)checks.public_pair=pair;
              const label=refusedShellOption(target,checks,proof);
              if(label)checks.option_label=label;
            }
          }
          return refuse(id,'TARGET');
        }
        stage='HOP';
        return cdp.send('Fetch.continueResponse',{requestId:id});
      }
      if(!status && stage==='HOP' && e.redirectedRequestId===first && !next && r.url===target){
        stage='CHECKING';
        const proof=redirectShape(r.url,entry,true);
        proof.shellMode=true;
        await bounded(courseSourceProof([bound.source],context,entry,target,proof,identity),3500,'COURSE_REQUEST_UNCONFIRMED');
        bound.labels=proof.labels||[];
        if(stage!=='CHECKING' || proof?.sourceProof?.frame!=='UNIQUE' || !proof.sourceProof.selected || !proof.sourceProof.card ||
            !proof.sourceProof.slots.every(v=>!v.some(k=>['ACTION','SECRET','WRITE_NEAR'].includes(k))) ||
            !await current())return refuse(id,'ROLE_SCOPE');
        next=id;stage='SHELL_SENT';counts.shell_get++;
        return cdp.send('Fetch.continueRequest',{requestId:id,interceptResponse:true});
      }
      if(status && id===next && stage==='SHELL_SENT' && r.url===target){
        counts.response_probe=shellResponseShape(status,header,entry,target);
        if(status===302){
          const locations=header('location');
          if(locations.length!==1 || !shellLandingLocation(locations[0],entry) ||
             header('refresh').length || header('content-disposition').length || !await current())return refuse(id,'RESPONSE');
          landing=locations[0];stage='LANDING_HOP';
          return cdp.send('Fetch.continueResponse',{requestId:id});
        }
      }
      if(!status && stage==='LANDING_HOP' && !finalId && e.redirectedRequestId===next && r.url===landing &&
         shellLandingLocation(r.url,entry)){
        stage='LANDING_CHECK';
        const proof=redirectShape(target,entry,true);
        proof.shellMode=true;
        await bounded(courseSourceProof([bound.source],context,entry,target,proof,identity),3500,'COURSE_REQUEST_UNCONFIRMED');
        if(stage!=='LANDING_CHECK' || proof?.sourceProof?.frame!=='UNIQUE' || !proof.sourceProof.selected || !proof.sourceProof.card ||
           !proof.sourceProof.slots.every(v=>!v.some(k=>['ACTION','SECRET','WRITE_NEAR'].includes(k))) ||
           !Array.isArray(bound.labels) || !bound.labels.length || JSON.stringify(bound.labels)!==JSON.stringify(proof.labels) ||
           !await current())return refuse(id,'LANDING_SCOPE');
        finalId=id;stage='LANDING_SENT';counts.landing_get++;
        return cdp.send('Fetch.continueRequest',{requestId:id,interceptResponse:true});
      }
      const original=status && stage==='SHELL_SENT' && id===next && r.url===target;
      const landed=status && stage==='LANDING_SENT' && id===finalId && r.url===landing;
      if(original || landed){
        if(landed)counts.landing_probe=shellResponseShape(status,header,entry,landing);
        const types=header('content-type'),length=header('content-length');
        if(status!==200 || types.length!==1 || !/^text\/html(?:\s*;\s*charset\s*=\s*["']?utf-8["']?)?$/i.test(types[0]) ||
           header('location').length || header('refresh').length || header('content-disposition').length ||
           length.length>1 || length.some(v=>!/^\d+$/.test(v)||Number(v)>2097152))return refuse(id,'RESPONSE');
        stage='CAPTURE';
        // The decoded-size check below runs after CDP has buffered the
        // response, including when Content-Length was absent or compressed.
        const {body,base64Encoded}=await bounded(cdp.send('Fetch.getResponseBody',{requestId:id}),5000,'COURSE_REQUEST_UNCONFIRMED');
        const bytes=Buffer.from(body,base64Encoded?'base64':'utf8');
        if(!bytes.length || bytes.length>2097152 || !await current())return refuse(id,'READBACK');
        raw=new TextDecoder('utf-8',{fatal:true}).decode(bytes);
        counts.html=1;
        stage='BODY';
        return refuse(id,'BODY'); // Never commit the provider body to the tab.
      }
      return refuse(id,'HOP_REFUSED');
    };
    cdp.on('Fetch.requestPaused',event=>guard(event).catch(()=>refuse(event.requestId,'GUARD_FAILURE')));
    await cdp.send('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Request'}]});
    stage='ENTRY';
    const navigation=page.goto(entry.href,{waitUntil:'commit',timeout:13000}).catch(()=>null);
    await bounded(completed,14500,'COURSE_REQUEST_UNCONFIRMED');
    await bounded(navigation,2000,'COURSE_REQUEST_UNCONFIRMED');
    if(stage!=='BODY' || !raw)return result(stage);
    await cdp.send('Network.setBlockedURLs',{urls:['*']});
    if(!await current())return result('SESSION_CHANGED');
    const {frameTree:now}=await cdp.send('Page.getFrameTree');
    const {executionContextId}=await cdp.send('Page.createIsolatedWorld',{frameId:now.frame.id});
    const parsed=await cdp.send('Runtime.callFunctionOn',{executionContextId,returnByValue:true,
      functionDeclaration:shellDocument.toString(),arguments:[{value:raw},{value:{
        course:entry.searchParams.get('courseId'),cpi:entry.searchParams.get('cpi'),labels:bound.labels,
        landing:!!landing,entryOrigin:entry.origin,origin:landing?new URL(landing).origin:entry.origin,sibling:'https://mooc2-ans.'+familyOf(entry.href)}}]});
    if(parsed.exceptionDetails || !parsed.result?.value || !await current())return result('PARSE_REFUSED');
    const report=parsed.result.value;
    if(landing && report.stage==='SHELL_READ' && (report.title!=='MATCH' ||
        report.assignments!=='NATIVE' || report.identity!=='BOUND_CONTROL'))report.stage='LANDING_UNCONFIRMED';
    if(menuProbe){
      const evidence=report.landing_structure?.work_source,control=evidence?.target;
      report.menu_probe={stage:'NOT_BOUND',blocked:true};
      if(landing && report.identity==='BOUND_FIELDS' && report.title==='MATCH' && report.stage==='LANDING_UNCONFIRMED' &&
         !report.landing_structure.truncated && report.landing_structure.work.label===1 &&
         evidence?.route==='UNIQUE' && evidence.label_link==='SAME_CONTROL' && evidence.handler==='INERT' &&
         control?.carrier==='ANCHOR' && control.attribute==='DASH' && control.path_style==='ROOT_RELATIVE' &&
         control.site==='TEACHER' && control.path_exact && control.header_only && control.menu &&
         !control.has_query && !control.fragment && !control.credentials && !control.duplicate && !control.other_key &&
         !control.action_key && !control.auth_key && !control.placeholder && !control.inline_event && !control.limited){
        const parsedMenu=await cdp.send('Runtime.callFunctionOn',{executionContextId,returnByValue:true,
          functionDeclaration:courseMenuPlan.toString(),arguments:[{value:raw},{value:{list,origin:new URL(landing).origin,
            course:entry.searchParams.get('courseId'),cpi:entry.searchParams.get('cpi'),group:new URL(landing).searchParams.get('clazzid')}}]});
        if(!parsedMenu.exceptionDetails && parsedMenu.result?.value && await current()){
          const scope={list,course:entry.searchParams.get('courseId'),cpi:entry.searchParams.get('cpi'),
            group:new URL(landing).searchParams.get('clazzid'),landing:new URL(landing),
            account:id=>hash([familyOf(landing),[id]])===identity};
          if(list && parsedMenu.result.value.native.some(([name,v])=>name==='userId'&&!scope.account(v)))
            return result('CONTROL_ACCOUNT');
          const probe=await bounded(courseMenuEvidence(context,parsedMenu.result.value,landing,current,scope,replay),
            14000,'COURSE_REQUEST_UNCONFIRMED').catch(()=>({stage:'TIME_LIMIT',blocked:true}));
          if(list)probe.controls=parsedMenu.result.value.projection;
          if(list)probe.read_gate=scope.target && probe.observation?.closed && probe.observation?.cleared &&
            probe.observation?.stage==='OBSERVED'?'READY':'UNPROVEN';
          if(!await current())return result('SESSION_CHANGED');
          if(list && probe.read_gate==='READY' && await current()){
            const listResult=await nativeMenuList(page,cdp,landing,scope.target,current,identity,raw);
            if(listResult.stage==='LIST_BOUND' && await current() && await session(context,page)===identity){
              const ready=page.frames().find(f=>f.parentFrame()===page.mainFrame() && f.url()===scope.target);
              stage='LIST_RECEIPT';
              await rememberTeacherList(page,ready,new URL(scope.target),new URL(landing),identity);
              stage='LIST_ACCOUNT';
              if(!await current() || await session(context,page)!==identity)throw new Error('Teacher source changed');
              keep=true;
              report.assignment_list=listResult.assignment_list;
              report.page_id=listResult.page_id;
              delete listResult.assignment_list;delete listResult.page_id;
            }
            if(!keep){delete listResult.assignment_list;delete listResult.page_id;}
            probe.list=listResult;
          }
          report.menu_probe=probe;
        } else report.menu_probe.stage=parsedMenu.exceptionDetails?'PARSE_ERROR':!parsedMenu.result?.value?'NO_PLAN':'SESSION_CHANGED';
      }
    }
    return {course_shell:{...report,...counts},read_only:true,write_enabled:false};
  } catch {return result(['LIST_RECEIPT','LIST_ACCOUNT'].includes(stage)?stage:'NETWORK_UNCONFIRMED');}
  finally {
    raw=null;
    if(!keep){initialTeacherLists.delete(page);await page.close({runBeforeUnload:false}).catch(()=>{});}
    counts.closed=page.isClosed();
    await cdp.detach().catch(()=>{});
  }
}

async function readNewCourse(page,role,args,mode) {
  if (mode!=='background' || page.url()!=='about:blank') throw new BridgeError('PAGE_REQUIRED','An unused background tab is required');
  const context=page.context(),bound=boundCourseSources.get(page);
  if (bound || args.course_link_digest) {
    boundCourseSources.delete(page);
    if (role!=='teacher' || !bound || !args.course_link_digest || await readers.pageId(bound.source)!==args.page_id)
      throw courseLinkRefusal('BINDING_EXPIRED');
    const current=await boundCourseEntry(context,bound.source,args.course_link_digest,'RECHECK');
    if (current.frame!==bound.frame || current.href!==bound.href || current.identity!==bound.identity)
      throw new BridgeError('COURSE_BINDING_CHANGED','The observed source changed');
  }
  const entry=new URL(bound?.href||args.url);
  const portal=teacherPortal(entry.href,role);
  const identity=readers.accountIdentity(await context.cookies(),familyOf(entry.href));
  if (!identity.session) throw new BridgeError(identity.conflict?'SESSION_UID_CONFLICT':'LOGIN_REQUIRED','The requested account could not be confirmed');
  if(args.course_shell_only){
    if(!bound || bound.identity!==identity.session)throw new BridgeError('COURSE_BINDING_CHANGED','Teacher identity changed');
    const shell=await readBoundShell(page,bound,entry,identity.session,args.assignment_menu_probe===true,args.assignment_menu_replay===true,args.assignment_menu_read===true);
    if(shell.course_shell?.menu_probe?.list)shell.course_shell.menu_probe.list.closed=page.isClosed();
    return {...shell,course_shell:{...shell.course_shell,closed:page.isClosed()}};
  }
  // Tab-scoped interception only. Chrome pauses every HTTP redirect hop, too.
  const cdp=await context.newCDPSession(page);
  let refusal=null,shape=null,entryRequest=null,refusedTarget=null;
  function blocked() {
    const error=new BridgeError(refusal,'Course navigation refused');
    if (refusal==='COURSE_REDIRECT_REFUSED' && shape) error.redirect_shape=shape;
    return error;
  }
  const reads=route=>route.request().method()==='GET' && (!bound || route.request().url()===entry.href) ?
    route.fallback() : route.abort();
  try {
    await page.route('**/*',reads);
    if(bound){
      await cdp.send('Network.setBypassServiceWorker',{bypass:true});
      await cdp.send('Emulation.setScriptExecutionDisabled',{value:true});
    }
    const {frameTree}=await cdp.send('Page.getFrameTree');
    cdp.on('Fetch.requestPaused',event=>{
      const {request,requestId,frameId,resourceType}=event;
      const top=resourceType==='Document' && frameId===frameTree.frame.id;
      const permit=request.method==='GET' && (bound ?
        top && entryRequest===null && !event.redirectedRequestId && request.url===entry.href :
        !top || courseDestination(request.url,entry,role));
      if (top && permit && request.url===entry.href) entryRequest=entryRequest===null?requestId:false;
      if (top && !permit) refusal=authenticationURL(request.url,/login|auth|verify|captcha/i) &&
        familyOf(request.url)===familyOf(entry.href) ? 'LOGIN_REQUIRED' : 'COURSE_REDIRECT_REFUSED';
      const result=permit ? cdp.send('Fetch.continueRequest',{requestId}) :
        cdp.send('Fetch.failRequest',{requestId,errorReason:'BlockedByClient'});
      result.catch(()=>{refusal ||= 'COURSE_REQUEST_UNCONFIRMED';});
      if (!portal && top && refusal==='COURSE_REDIRECT_REFUSED' && !shape) {
        const direct=request.method==='GET' && !!entryRequest && event.redirectedRequestId===entryRequest;
        shape=redirectShape(request.url,entry,direct);
        if (role==='teacher' && direct) refusedTarget=request.url;
      }
    });
    await cdp.send('Fetch.enable',{patterns:[{urlPattern:'*',...(bound?{}:{resourceType:'Document'}),requestStage:'Request'}]});
    try { await gotoReadPage(page,entry.href); }
    catch (error) {
      if (refusal) {
        if (refusedTarget) {
          await bounded(courseSourceProof(courseSourcePages.get(page)||[],context,entry,refusedTarget,shape,identity.session),
            3500,'COURSE_REQUEST_UNCONFIRMED').catch(()=>{});
        }
        throw blocked();
      }
      if (bound && error.code==='NAVIGATION_HTTP_ERROR')throw courseLinkRefusal('ENTRY_HTTP_ERROR');
      if (bound && error.code==='NAVIGATION_FAILED')throw courseLinkRefusal(entryRequest?'ENTRY_FAILED':'ENTRY_UNSEEN');
      if (teacherLanding(entry) && error.code==='NAVIGATION_HTTP_ERROR') {
        throw new BridgeError('COURSE_LINK_UNCONFIRMED','The provider rejected the observed course link');
      }
      throw error;
    }
    if (bound) throw courseLinkRefusal(entryRequest===null?'ENTRY_UNSEEN':entryRequest===false?'ENTRY_REPEATED':'ENTRY_NO_REDIRECT');
    if (await humanAuthentication(page,false)) throw new BridgeError('LOGIN_REQUIRED','Authentication is required');
    if (portal) {
      // Some personal spaces ignore t=course until the native course menu is
      // selected. Use only the new tab and never repeat a click after dispatch.
      const deadline=Date.now()+10000;
      let clicked=false;
      while (Date.now()<deadline) {
        if (refusal) throw blocked();
        if (!courseDestination(page.url(),entry,role) || await session(context,page)!==identity.session) {
          throw new BridgeError('COURSE_BINDING_CHANGED','Course portal identity changed');
        }
        const loaded=page.frames().some(frame=>coursePortal(page,frame));
        if (loaded && await readViewReady(page,'courses')) break;
        if (!clicked && !loaded) clicked=await clickNavigation(page,'课程',[page.mainFrame()]);
        await page.waitForTimeout(150);
      }
    }
    const result=await inspect(page,context,role);
    if (refusal) throw blocked();
    if (!courseDestination(page.url(),entry,role) || result.url!==page.url() || result.session!==identity.session) {
      throw new BridgeError('COURSE_BINDING_CHANGED','Course, account or site family changed before readback');
    }
    if (portal && !result.frames.some(f=>coursePortalURL(page,f.url) && f.text.includes('我学的课') && f.text.includes('我教的课'))) {
      throw new BridgeError('NAVIGATION_NOT_READY','The native course portal did not show both role tabs');
    }
    if (teacherLanding(entry) && !result.frames.some(f=>f.index===0 && f.text.includes('作业') && f.text.includes('章节'))) {
      throw new BridgeError('COURSE_LINK_UNCONFIRMED','The observed native link did not return a readable teacher course');
    }
    return result;
  } finally {
    await cdp.detach().catch(()=>{});
    await page.unroute('**/*',reads).catch(()=>{});
  }
}
async function browse(page, role, args, mode, shape={}) {
  validateBrowse(role,args);
  if (args.new_page) return readNewCourse(page,role,args,mode);
  if (args.assignment_list_id) return openAssignment(page,args,mode);
  if (args.url) {
    await gotoReadPage(page,args.url);
  }
  if (role === 'teacher' && args.view === 'submissions' && page.frames().some(frame=>teacherWorkList(page,frame))) {
    throw new BridgeError('ASSIGNMENT_SELECTION_REQUIRED','Inspect the assignment list before choosing a review target');
  }
  if (args.view === 'taught_courses') {
    return openTaughtCourses(page,shape);
  } else if (args.view === 'courses') {
    const family=await preferredFamily(page.context(),page,[],!!(args.url||args.page_id));
    if (familyOf(page.url())===family&&await readViewReady(page,'courses')) return;
    const currentURL=new URL(page.url());
    if (currentURL.hostname !== 'i.'+family && !(familyOf(page.url())===family&&currentURL.pathname==='/base')) {
      await gotoReadPage(page,courseURL(family,true));
    }
    if (loginPage(page)) throw new BridgeError('LOGIN_REQUIRED', 'Course navigation reached a login page; complete login in the role browser');
    if (await readViewReady(page,'courses')) return;
    let clicked = await clickNavigation(page,'课程');
    if (!clicked) {
      await gotoReadPage(page,courseURL(family,true));
      // Some tenants ignore t=course until the native menu loads and is clicked.
      const deadline = Date.now()+5000;
      do {
        if (loginPage(page)) throw new BridgeError('LOGIN_REQUIRED', 'Course navigation reached a login page; complete login in the role browser');
        if (await readViewReady(page,'courses')) return;
        clicked = await clickNavigation(page,'课程');
        if (clicked) break;
        await page.waitForTimeout(150);
      } while (Date.now() < deadline);
    }
    if (!clicked) throw new BridgeError('NAVIGATION_NOT_FOUND', 'The native course menu was not found; inspect the role browser');
    await waitReadView(page,'courses');
  } else if (args.view) {
    const label = navigationLabels[args.view];
    const waitForList = args.view === 'assignments' || (role === 'student' && args.view === 'chapters' &&
      new URL(page.url()).pathname === '/mooc2-ans/mycourse/stu');
    let clicked = false;
    const deadline = Date.now()+7000;
    do {
      if (loginPage(page)) throw new BridgeError('LOGIN_REQUIRED', 'Navigation reached a login page; complete login in the role browser');
      if (waitForList && await readViewReady(page,args.view)) return;
      clicked = await clickNavigation(page,label);
      if (clicked) break;
      await page.waitForTimeout(150);
    } while (Date.now() < deadline);
    if (!clicked) throw new BridgeError('NAVIGATION_NOT_FOUND', 'The requested native course navigation control was not found; provide its read-page URL or inspect the page');
    if (waitForList) await waitReadView(page,args.view);
    else await page.waitForLoadState('domcontentloaded');
  }
}
async function setFields(page, plan,trace={changed:0}) {
  const bindings = new Map(plan.expected.map(e=>[e.control_id,e.binding]));
  const changes=[...plan.changes].sort((a,b)=>Number(bindings.get(a.control_id)?.id === 'tmpscore')-Number(bindings.get(b.control_id)?.id === 'tmpscore'));
  for (const change of changes) {
    trace.field=/^f\d{1,2}:[oec]\d{1,3}$/.test(change.control_id)?change.control_id:null;
    trace.stage='CONTROL_BINDING';
    const binding=bindings.get(change.control_id);
    if(binding?.objective_menu){
      const expected=plan.expected.find(t=>t.control_id===change.control_id);
      const field=/^f0:o[1-9]\d{0,2}$/.test(change.control_id);
      if(!field || !plan.native_scope || plan.kind!=='grade' || !expected)throw new Error('Bound native grade required');
      if(binding.blank_positions && (plan.native_scope.correction || plan.native_scope.selection?.view!=='review_native_grade' ||
         plan.native_scope.selection.roster_filter || plan.native_scope.selection.correction_of))throw Error('Pending native answer required');
      // A score correction may only change the current page locally.
      // If the widget attempts a network write or a navigation, stop before
      // allowing the existing, separately authorized grading action.
      let blocked=false;
      const freeze=route=>{blocked=true;return route.abort();};
      await page.route('**/*',freeze);
      let watch;
      try{
        trace.stage='OBJECTIVE_LOCAL';
        const selection={key:change.control_id,binding,before:expected.before,value:change.value,diagnose:true};
        const frame=page.mainFrame();
        if(binding.blank_positions || binding.blank_position)watch=await frame.evaluateHandle(objectiveMenu,{index:0,selection:{...selection,watch:true}});
        if(!watch){
          const status=await frame.evaluate(objectiveMenu,{index:0,selection});
          if(status!==true){trace.stage=status?.stage||'OBJECTIVE_REFUSED';throw Error('Native objective mode refused');}
          trace.stage='OBJECTIVE_NETWORK';
          await page.waitForTimeout(180);
        }
        const steps=binding.blank_positions?.split(',').length||(binding.blank_position?1:0);
        for(let step=0;watch && step<steps;step++){
          const status=await watch.evaluate(reply=>typeof reply==='function'?true:reply);
          if(status!==true){trace.stage=status?.stage||'OBJECTIVE_REFUSED';throw Error('Native objective mode refused');}
          trace.stage='OBJECTIVE_NETWORK';
          await page.waitForTimeout(180);
          if(blocked)throw Error('Native objective change attempted a network request');
          trace.stage='BLANK_READBACK';
          const report=await watch.evaluate(check=>check());
          // A late recovery never authorizes a second click or submission.
          const codes=list=>[...new Set(list.filter(code=>typeof code==='string' &&
            /^(?:COUNT|BLANK_BINDING|NATIVE_TOTAL|NEIGHBOR_(?:DETACHED|VALUE)|(?:TARGET|UNCHANGED|EARLIER|LATER)_(?:DETACHED|ORDER|WIDGET|(?:STATE|SCORE)_(?:PARENT|FORM|DISABLED|VALUE)))$/.test(code)))];
          if(!Array.isArray(report?.first) || !Array.isArray(report?.settled) ||
             !['BEFORE','AFTER','SETTLED'].includes(report.when) || report.first.length || report.settled.length){
            if(Array.isArray(report?.first) && Array.isArray(report?.settled))
              trace.blank={when:['BEFORE','AFTER','SETTLED'].includes(report.when)?report.when:'UNKNOWN',
                first:codes(report.first),settled:codes(report.settled)};
            // Rebuild from a closed vocabulary, even for a malformed reply.
            const facts=report?.score,shapes=['EMPTY','BOOLEAN','NUMBER','WORD','OTHER'];
            const relations=['MATCH','DIFFERENT','UNAVAILABLE'];
            if(trace.blank && facts && [...trace.blank.first,...trace.blank.settled].includes('TARGET_SCORE_VALUE') &&
               [facts.before,facts.immediate,facts.settled].every(v=>shapes.includes(v)) &&
               ['SAME','CHANGED'].includes(facts.stable) &&
               [facts.hint,facts.total_delta,facts.field_delta].every(v=>relations.includes(v))){
              trace.blank.score={step:step===0?'FIRST':step===steps-1?'LAST':'INTERMEDIATE',
                before:facts.before,immediate:facts.immediate,settled:facts.settled,stable:facts.stable,
                hint:facts.hint,total_delta:facts.total_delta,field_delta:facts.field_delta};
            }
            throw Error('Native blank evidence changed');
          }
          if(report.more!==(step+1<steps))throw Error('Native blank count changed');
          if(report.more){
            const previous=watch;
            watch=await previous.evaluateHandle(check=>check(true));
            await previous.dispose().catch(()=>{});
            continue;
          }
          if(!blankReceiptMatches({objective_menus:(await frame.evaluate(objectiveMenu,{index:0})).diagnosis},binding))
            throw Error('Native blank state changed after scoring');
          trace.stage='OBJECTIVE_NETWORK';
        }
        if(blocked)throw Error('Native objective change attempted a network request');
      }finally{
        await watch?.dispose().catch(()=>{});
        await page.unroute('**/*',freeze);
      }

      trace.changed++;
      continue;
    }
    trace.stage="SCORE_EVENT";
    const m = /^f(\d+):([ce])(\d+)$/.exec(change.control_id);
    const frame = page.frames()[Number(m[1])];
    await frame.evaluate(({n,type,value,binding}) => {
      if (type === 'e') {
        const ed = binding?.editor_key ? Object.values(window.UE?.instants || {}).find(e=>e.key === binding.editor_key) : Object.values(window.UE?.instants || {})[n];
        if (binding?.teacher_comment) {
          const source=document.getElementById(binding.id);
          if (!/^\/mooc2-ans\/work\/library\/review-work\/?$/.test(location.pathname) || !/^(?:answer|comment)\d+$/.test(binding.editor_key) || !ed?.isReady || !ed.container ||
              source?.tagName !== 'TEXTAREA' || source.name !== binding.name || source.disabled || source.readOnly || ed.key !== source.id) throw new Error('Teacher comment editor binding changed');
          const visible=el=>!!el.getClientRects().length&&getComputedStyle(el).visibility!=='hidden';
          let scope=ed.container.parentElement,found=false;
          for (let depth=0;scope&&depth<5;depth++,scope=scope.parentElement) {
            const preview=scope.querySelector('.kark_comment_text');
            if (preview&&visible(preview)&&scope.querySelectorAll('.edui-editor').length===1&&scope.contains(source)) {found=true;break;}
          }
          if (!found || (!ed.key.startsWith('comment')&&!ed.container.closest('.kark_comment_box'))) throw new Error('Teacher comment preview disappeared');
        } else if (!ed?.container?.closest('.questionLi,.TiMu,.singleQuesId')) throw new Error('Rich editor unavailable');
        ed.setContent('<p>' + value.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/\n/g,'<br>') + '</p>');
        ed.sync?.();
        return;
      }
      const visible = el => !!el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
      const el = [...document.querySelectorAll('input,textarea,[contenteditable="true"]')]
        .filter(el => visible(el) && !/^(password|hidden|file|button|submit|reset)$/i.test(el.type || ''))[n];
      if (!el || el.disabled || el.readOnly) throw new Error('Control no longer writable');
      if (binding && ((binding.id||null)!==(el.id||null)||(binding.name||null)!==(el.name||null))) throw new Error('Control binding changed');
      if (el.isContentEditable) el.innerText = value;
      else if (/^(radio|checkbox)$/i.test(el.type)) {
        if (!['true','false'].includes(value)) throw new Error('Radio/checkbox values must be true or false');
        if (el.checked !== (value === 'true')) el.click();
      } else {
        const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
        Object.getOwnPropertyDescriptor(proto,'value').set.call(el,value);
      }
      el.dispatchEvent(new Event('input',{bubbles:true}));
      el.dispatchEvent(new Event('change',{bubbles:true}));
      el.dispatchEvent(new Event('blur',{bubbles:true}));
    }, {n:Number(m[3]),type:m[2],value:change.value,binding:bindings.get(change.control_id)});
    trace.changed++;
  }
}
// Receipts belong to physical provider fields. A hidden readonly input
// is not a visible browser control. Missing, ambiguous and nonnumeric slots
// are explicit failed checks, never TypeErrors or empty successful reads.
function blankReceiptMatches(frame,binding,initial=false){
  if(!binding || !['blank_position','blank_positions','blank_count','blank_seal'].some(key=>Object.hasOwn(binding,key)))return true;
  const entries=frame?.objective_menus?.filter(d=>d.question===binding.question);
  const receipt=entries?.length===1 && entries[0].checks?.blank_receipt;
  return typeof binding.blank_seal==='string' && /^[0-9a-f]{64}$/.test(binding.blank_seal) &&
    receipt?.blank_seal===binding.blank_seal && receipt.count===binding.blank_count &&
    (initial ? receipt.wrong_positions===String(binding.blank_positions??binding.blank_position) :
      receipt.all_right===true && receipt.wrong_positions==='') &&
    receipt.ceiling===binding.ceiling && receipt.id===binding.id && receipt.name===binding.name;
}
function reviewReceiptFields(current,plan){
  const byKey=new Map(current.frames.flatMap(f=>f.controls).map(c=>[c.key,c]));
  const same=(a,b)=>a && b && Object.keys(a).length===Object.keys(b).length && Object.keys(a).every(k=>a[k]===b[k]);
  const numeric=(a,b)=>String(a??'').trim()!=='' && String(b??'').trim()!=='' &&
    Number.isFinite(Number(a)) && Number.isFinite(Number(b)) && Number(a)===Number(b);
  // A blank grade is distinct from a numeric zero or missing input. Do not
  // disclose scores, comments or markup while explaining initial-state checks.
  const scoreType=v=>v==null?'MISSING':v===''?'EMPTY':typeof v==='string'&&!v.trim()?'SPACE':
    !/^(?:0|[1-9]\d*)(?:\.\d+)?$/.test(String(v))?'OTHER':Number(v)===0?'ZERO':'POSITIVE';
  return plan.expected.map(change=>{
    const frame=Number(/^f(\d+):/.exec(change.control_id)?.[1]);
    const owner=current.frames.find(f=>f.index===frame),binding=change.binding;
    const menu=!!binding?.objective_menu;
    const controls=menu ? (owner?.review_limits?.total_terms||[]).filter(t=>
      !!binding.id && !!binding.name && t.id===binding.id && t.name===binding.name) :
      binding ? (owner?.controls||[]).filter(c=>same(c.binding,binding)) : [byKey.get(change.control_id)].filter(Boolean);
    const field=controls.length===1?controls[0]:null;
    const compare=(expected)=>!!field && (change.purpose==='score' && (menu || field.purpose==='score') ?
      numeric(field.value,expected) : field.value===expected);
    return {control_id:change.control_id,matched:compare(change.after) && blankReceiptMatches(owner,binding),...(plan.native_scope ?
      {initial:compare(change.before) && blankReceiptMatches(owner,binding,true),slots:Math.min(2,controls.length),from:menu?'TOTAL_TERM':'CONTROL',
       ...(change.purpose==='score'?{before_type:scoreType(change.before),observed_type:scoreType(field?.value),
          exact_initial:!!field && (menu||field.purpose==='score') && typeof change.before==='string' && field.value===change.before}:{})}:{})};
  });
}
async function verify(page, context, role, plan) {
  if(!plan.native_scope)return verifyPlatform(page,context,role,plan);
  const scope=plan.native_scope;
  let phase='SESSION',inert=null;
  const data={stage:phase,local:[],local_total:null,official_total:null,
    acknowledged:plan.native_submit_acknowledged===true,readback_get:0};
  const reject=()=>({verified:false,receipt_probe:{...data,stage:phase},
    reason:'Original submission identity or response could not be confirmed; reconcile without another click'});
  try{
    if(role!=='teacher' || !scope.document || scope.page_id!==await readers.pageId(page) ||
       hash(plan.url)!==scope.destination || await session(context,page)!==scope.account)return reject();
    phase='LIVE_READ';
    // This is only local evidence of where a prior attempt stopped. Never
    // infer a successful submission, or permission to retry, from it.
    data.live_document='URL_CHANGED';
    const guardedUrl=new URL(page.url()),referenceUrl=new URL(plan.url);
    data.same_path=guardedUrl.origin===referenceUrl.origin && guardedUrl.pathname===referenceUrl.pathname;
    data.same_wire=data.same_path && guardedUrl.search===referenceUrl.search;
    data.same_url=hash(page.url())===scope.destination;
    if(data.same_url){
      const stampDiagnostics={};
      const liveStamp=await nativeReviewStamp(page,stampDiagnostics);
      data.live_document=liveStamp ? liveStamp===scope.document?'BOUND':'MATERIAL_CHANGED' : stampDiagnostics.native_stamp||'UNAVAILABLE';
      if(liveStamp===scope.document){
        const local=await inspect(page,context,role);
        data.live_identity=local.session===scope.account && local.url===plan.url && local.page_id===scope.page_id;
        if(data.live_identity){
          data.local=reviewReceiptFields(local,plan);
          data.local_total=Number(local.frames[0]?.review_limits?.total_score)===Number(plan.review_policy?.final_score);
        }
      }
    }
    phase='READBACK_TAB';
    inert=await context.newPage();
    const watcher=await context.newCDPSession(inert);
    await watcher.send('Emulation.setScriptExecutionDisabled',{value:true});
    await watcher.send('Network.setBypassServiceWorker',{bypass:true});
    await watcher.send('Network.setCacheDisabled',{cacheDisabled:true});
    let admitted=false;
    await inert.route('**/*',route=>{
      const req=route.request();
      if(!admitted && req.isNavigationRequest() && req.frame()===inert.mainFrame() && !req.redirectedFrom() &&
        req.method()==='GET' && !req.postData() && req.url()===plan.url){
        admitted=true;data.readback_get=1;return route.fallback();
      }
      return route.abort();
    });
    phase='READBACK_RESPONSE';
    const response=await inert.goto(plan.url,{waitUntil:'domcontentloaded',timeout:12000});
    if(!admitted || response?.status()!==200 || response.request().redirectedFrom() || response.url()!==plan.url || inert.url()!==plan.url ||
       !/^text\/html(?:\s*;|$)/i.test(response.headers()['content-type']||''))return reject();
    phase='READBACK_ACCOUNT';
    if(await session(context,inert)!==scope.account)return reject();
    phase='READBACK_DOCUMENT';
    if(await nativeReviewStamp(inert)!==scope.document)return reject();
    phase='READBACK_FIELDS';
    if(scope.correction){
      phase='CORRECTION_READBACK';
      await correctionDocument(inert,{...scope.correction,comments:null},true);
    }
    const result=await verifyPlatform(inert,context,role,plan,data);
    phase=result.verified?'VERIFIED':!data.acknowledged?'ACK_MISSING':
      data.official_total===false?'TOTAL_MISMATCH':'FIELD_MISMATCH';
    return {...result,receipt_probe:{...data,stage:phase}};
  }catch{return reject();}
  finally{
    if(inert)await inert.close({runBeforeUnload:false}).catch(()=>{});
  }
}
async function verifyPlatform(page, context, role, plan,trace=null) {
  let identity;
  try { identity=await session(context,page); }
  catch(error) {
    if(error.code==='SESSION_UID_CONFLICT')return {verified:false,reason:'Conflicting UID identities in the bound official site family'};
    throw error;
  }
  if (identity !== plan.session) return {verified:false,reason:'Session changed'};
  if(!plan.native_scope){
    await page.goto(plan.url, {waitUntil:'domcontentloaded'});
    await page.waitForTimeout(1200);
  }
  const current = await inspect(page, context, role);
  if(current.session!==plan.session)return {verified:false,reason:'Session changed during readback'};
  if (current.url !== plan.url) return {verified:false,reason:'Review page redirected; inspect the platform status manually'};
  const evidence = current.frames.map(f => f.text).join(' ');
  let contextMatched = Object.values(plan.context).every(v => evidence.includes(v));
  if(plan.native_scope){
    const scope=plan.native_scope;
    // The row should no longer be pending after submission. Use the exact
    // original answer readback and its immutable submitted content instead.
    contextMatched=role==='teacher' && plan.action.native?.handler==='markAction' && plan.action.native.mode===1 &&
      scope.document && scope.native_evidence && scope.account===identity &&
      scope.destination===hash(current.url) && scope.document===await nativeReviewStamp(page) &&
      Object.entries(scope.source_context).every(([k,v])=>plan.context[k]===v);
  }
  if (!contextMatched) return {verified:false,reason:'Target identifiers did not match on the reloaded original page'};
  const matched=reviewReceiptFields(current,plan);
  if(trace){
    if(plan.initial_limits){
      const limits=current.frames[0]?.review_limits;
      // Compare the complete ordered initial score set, including untouched
      // and blank fields. Never disclose the raw scores in the receipt.
      trace.baseline_equal=!!limits && ['full_score','passing_score','total_score','required_scores','total_terms']
        .every(k=>Object.hasOwn(limits,k) && JSON.stringify(limits[k])===JSON.stringify(plan.initial_limits[k])) &&
        ['required_scores','total_terms'].every(k=>Array.isArray(limits[k]) && limits[k].every(x=>
          typeof x.value==='string' && /^(?:|(?:0|[1-9]\d*)(?:\.\d+)?)$/.test(x.value)));
    }
    const persisted=current.frames[0]?.review_limits?.total_score;
    trace.official_total=String(persisted??'').trim()!=='' && Number(persisted)===Number(plan.review_policy?.final_score);
  }
  if(role==='teacher'&&plan.action.native?.handler==='markAction'){
    if(plan.native_submit_acknowledged!==true)return {verified:false,readback:matched,reason:'Native submit acknowledgement unavailable; persisted fields alone cannot prove grading submission'};
    const index=Number(/^f(\d+):/.exec(plan.action.key)?.[1]);
    const total=current.frames.find(f=>f.index===index)?.review_limits?.total_score;
    if(!String(total??'').trim()||Number(total)!==Number(plan.review_policy.final_score))return {verified:false,readback:matched,reason:'Persisted native total does not match the grading preview'};
  }
  if (['submit','return'].includes(plan.kind)) {
    const status = plan.kind === 'submit' ? /已提交|提交成功|待批阅|待批改/ : /已退回|待重做|重做中|退回成功/;
    return {verified:contextMatched && status.test(evidence),readback:matched,
      reason:'Requires target identifiers and an explicit terminal status on the reloaded platform page'};
  }
  return {verified:matched.length > 0 && matched.every(e => e.matched), readback:matched,
    reason:'Reloaded original page and compared persisted values'};
}
async function teacherModal(frame, policy, seen) {
  return frame.evaluate(({policy,seen})=>{
    const visible=el=>!!el?.getClientRects().length&&getComputedStyle(el).visibility!=='hidden';
    const root=document.getElementById('confirmPop2');if(!visible(root))return {};
    const button=root.querySelector('.confirmHref'),tip=String(root.querySelector('.checkAnswerTip')?.textContent||'').replace(/\s+/g,' ').trim();
    const label=String(button?.textContent||'').trim(),callback=String(button?.getAttribute('onclick')||'').trim();
    if(/还未批阅完成/.test(tip))return {blocked:'Incomplete questions must be graded before submission'};
    let kind;
    if(/^总分为0[，,].*确认.*提交批阅结果/.test(tip)&&label==='提交'&&/^checkPass\(\)\s*;?$/.test(callback))kind='zero';
    else if(/未达及格线.*打回重做.*是否确认/.test(tip)&&label==='确认并打回'&&/^comfirmMark\(\)\s*;?$/.test(callback))kind='return';
    else return {blocked:'Unrecognized native grading confirmation; no dialog action was taken'};
    if(seen.includes(kind))return {};
    if(kind==='zero'&&!policy.allow_zero||kind==='return'&&!policy.allow_return)return {blocked:'Native grading effect lacks explicit authorization'};
    if(!visible(button))return {blocked:'Native confirmation control unavailable'};
    button.click();return {clicked:kind};
  },{policy,seen});
}
function providerReceipt(value,ok,scoped) {
  if(!value || typeof value!=='object' || Array.isArray(value))return {accepted:false};
  const savedOnly=scoped && (value.savedOnly===true || value.draft===true || value.submitted===false ||
        /^(?:saved|draft|saved_only|已保存|暂存成功|保存成功)$/i.test(String(value.state||value.message||value.msg||'').trim()));
  return {accepted:!savedOnly && ok&&(value.status===true||value.status===1),returned:value.backWork===true,savedOnly};
}
function correctionRoute(page,action,trace) {
  // Browser invocations can be independent processes. Re-establish a single
  // attempt firewall here instead of depending on the browse process route.
  let admitted=0,denied=0;
  const guard=async route=>{
    const req=route.request();
    try{
      const dest=new URL(req.url());
      if(!admitted && !denied && trace.grade_click===1 && ['SUBMIT_CONTROL','SUBMIT_RECEIPT'].includes(trace.stage) && req.frame()===page.mainFrame() &&
         !req.redirectedFrom() && req.method()==='POST' && !req.isNavigationRequest() &&
         ['xhr','fetch'].includes(req.resourceType()) && dest.origin===action.submit_origin && dest.pathname===action.submit_path &&
         !dest.username && !dest.password && !dest.hash && !dest.search && req.postData()){
        admitted++;
        return route.fallback();
      }
    }catch{}
    denied++;trace.correction_blocked=1;
    return route.abort();
  };
  return {guard,single:()=>admitted===1 && denied===0};
}

async function execute(page, context, role, plan) {
  if(!plan.native_scope)return runBoundAction(page,context,role,plan,{});
  const trace={stage:'BINDING',field:null,changed:0,grade_click:0,provider_posts:0,receipt:0};
  const correction=plan.native_scope.correction && correctionRoute(page,plan.action.native,trace);
  // These fields contain fixed stage names and opaque plan control keys only.
  // No browser exception message, URL, student text or answer identifier exits.
  try{
    if(correction)await page.route('**/*',correction.guard);
    const result=await runBoundAction(page,context,role,plan,trace);
    if(correction && result.verified && !correction.single())return {...result,verified:false,execution_trace:trace,receipt_state:'UNKNOWN',
      reason:'Unexpected correction traffic; reconcile without retrying'};
    return {...result,execution_trace:trace};
  }catch{
    return {verified:false,receipt_state:trace.receipt?'ACKNOWLEDGED_UNVERIFIED':'UNKNOWN',
      native_submit_acknowledged:!!trace.receipt,execution_trace:trace,
      reason:'Native grading stopped; read the original document and reconcile without resubmitting'};
  }finally{
    if(correction)await page.unroute('**/*',correction.guard).catch(()=>{});
  }
}
async function runBoundAction(page, context, role, plan,trace) {
  if(plan.native_scope?.correction && plan.correction_protocol!=='BOUND_SINGLE_TERM_V1')throw Error('Inspect a new correction plan');
  if (await frozenTeacherPage(page)) throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','This isolated official read is not a grading tab');
  if(!plan.native_scope && role==='teacher' && await page.evaluate(()=>window.name==='teacher-live-native-grade'))
    throw new Error('Missing registered source receipt');
  if(plan.native_scope){
    if(role!=='teacher' || plan.kind!=='grade' || plan.action.native?.handler!=='markAction' || plan.action.native.mode!==1)
      throw new Error('Only the scoped native stay-on-answer action is eligible');
    trace.stage='PENDING_NATIVE_ROW';
    await assertNativeReview(page,context,plan.native_scope);
  }
  trace.stage="PREVIEW_FINGERPRINT";
  const current = await inspect(page, context, role);
  if (current.fingerprint !== plan.fingerprint || current.session !== plan.session || current.url !== plan.url) throw new Error('Stale page');
  if(plan.native_scope && (plan.page_id!==plan.native_scope.page_id || hash(page.url())!==plan.native_scope.destination ||
      await nativeReviewStamp(page)!==plan.native_scope.document))throw new Error('Native scope changed before filling');
  if(plan.native_scope?.correction){
    const base=plan.native_scope.correction,change=plan.expected[0];
    if(plan.expected.length!==1 || plan.changes.length!==1 || change.binding?.id!==base.field.id ||
       change.binding?.name!==base.field.name || change.purpose!=='score' || !/^6\.70{0,2}$/.test(change.after) ||
       plan.changes[0].value!==change.after || plan.changes[0].control_id!==change.control_id ||
       plan.review_policy.allow_return || plan.review_policy.return_possible)throw Error('Correction selection changed');
    await correctionDocument(page,base);
  }
  await setFields(page, plan,trace);
  trace.stage="AFTER_FIELDS";
  const ready = await inspect(page,context,role);
  const actionNow = ready.frames.flatMap(f => f.actions).find(a => a.key === plan.action.key);
  const nativeEqual=(a,b)=>!a&&!b||a&&b&&Object.keys(a).length===Object.keys(b).length&&Object.keys(a).every(k=>a[k]===b[k]);
  if (!actionNow || actionNow.label !== plan.action.label || actionNow.kind !== plan.kind || !nativeEqual(actionNow.native,plan.action.native) || ready.session !== plan.session) throw new Error('Native action changed while filling');
  const m = /^f(\d+):a(\d+)$/.exec(plan.action.key);
  const frame = page.frames()[Number(m[1])];
  const nativeReview=role==='teacher'&&plan.action.native?.handler==='markAction';
  if(nativeReview){
    trace.stage="REQUIRED_SCORES";
    const limits=ready.frames.find(f=>f.index===Number(m[1]))?.review_limits,policy=plan.review_policy;
    if(!limits||!policy)throw Error('Native teacher review policy unavailable');
    if(limits.required_scores.some(s=>!String(s.value).trim()||!Number.isFinite(Number(s.value))))throw Error('Incomplete questions; complete grading first');
    if(plan.native_scope && plan.expected.some(e=>e.binding?.objective_menu)){
      trace.stage="OBJECTIVE_SUMMARY";
      for(const change of plan.expected.filter(e=>e.binding?.objective_menu)){
        const matched=limits.total_terms.filter(el=>el.id===change.binding.id && el.name===change.binding.name);
        if(!blankReceiptMatches(ready.frames.find(f=>f.index===Number(m[1])),change.binding) ||
           matched.length!==1 || !String(matched[0].value).trim() || Number(matched[0].value)!==Number(change.after))
          throw Error('Native objective readback changed before grading confirmation');
      }
    }
    trace.stage="NATIVE_TOTAL";
    if(plan.native_scope){
      trace.total_matches=String(limits.total_score??'').trim()!=='' && Number(limits.total_score)===Number(policy.final_score);
      trace.passing_matches=String(limits.passing_score??'').trim()!=='' && Number(limits.passing_score)===Number(policy.passing_score);
    }
    if(!String(limits.total_score).trim()||!Number.isFinite(Number(limits.total_score))||Number(limits.total_score)!==Number(policy.final_score)||Number(limits.passing_score)!==Number(policy.passing_score))throw Error('Native computed score or passing boundary changed');
    if(Number(limits.total_score)===0&&!policy.allow_zero||Number(limits.total_score)<Number(limits.passing_score)&&!policy.allow_return)throw Error('Native grading effect lacks explicit authorization');
  }
  if(plan.native_scope){
    if(plan.native_scope.correction)await correctionDocument(page,plan.native_scope.correction,true);
    trace.stage='BEFORE_SUBMIT_DOCUMENT';
    const documentCheck={};
    const actualStamp=await nativeReviewStamp(page,documentCheck);
    if(!actualStamp || actualStamp!==plan.native_scope.document){
      trace.document=actualStamp?'MATERIAL_CHANGED':documentCheck.native_stamp||'UNAVAILABLE';
      throw Error('The original document no longer agrees');
    }
    trace.stage='BEFORE_SUBMIT_BINDING';
    await assertNativeReview(page,context,plan.native_scope);
    if(plan.native_scope.correction)await correctionDocument(page,plan.native_scope.correction,true);
  }
  if(plan.native_scope && (page.url()!==plan.url || ready.page_id!==plan.native_scope.page_id ||
      await nativeReviewStamp(page)!==plan.native_scope.document || await session(context,page)!==plan.native_scope.account))throw new Error('Native scope changed before submit');
  let dialogs = 0;
  // Handle only this authorized action's native JS confirmation; other dialog types stop the action.
  const handler = async d => {
    dialogs++;
    const expected = plan.kind === 'return' ? /退回|重做/ : /保存|提交|批阅|评分|上交/;
    const returnScope=plan.kind==='return'||plan.review_policy?.allow_return||!/退回|打回|重做/.test(d.message());
    if (d.type() === 'confirm' && dialogs === 1 && expected.test(d.message())&&returnScope) await d.accept();
    else await d.dismiss();
  };
  page.on('dialog',handler);
  let acknowledgement,submissionRequests=0;
  const observeRequest=req=>{
    if(!plan.native_scope || req.method()!=='POST')return;
    try{if(req.frame()!==frame)return;}catch{return;}
    const endpoint=new URL(req.url());
    if(endpoint.origin===plan.action.native.submit_origin && endpoint.pathname===plan.action.native.submit_path){submissionRequests++;trace.provider_posts=submissionRequests;}
  };
  const responseHandler=async response=>{
    try{
      const url=new URL(response.url());
      if(!nativeReview||response.request().method()!=='POST'||url.origin!==plan.action.native.submit_origin||url.pathname!==plan.action.native.submit_path||response.request().frame()!==frame)return;
      const value=await bounded(response.json(),3000,'NATIVE_RESPONSE_TIMEOUT');
      acknowledgement=providerReceipt(value,response.ok(),!!plan.native_scope);
    }catch{acknowledgement={accepted:false};}
  };
  if(plan.native_scope)page.on('request',observeRequest);
  if(nativeReview)page.on('response',responseHandler);
  try {
    if(plan.native_scope?.correction){
      await correctionDocument(page,plan.native_scope.correction,true);
      if(await session(context,page)!==plan.native_scope.account)throw Error('Correction identity changed');
    }
    if(trace.correction_blocked)throw Error('Pre-submission provider request denied');
    trace.stage='SUBMIT_CONTROL';
    trace.grade_click=1;
    await frame.evaluate(({n,correcting}) => {
      const visible = el => !!el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
      const el = [...document.querySelectorAll('button,input[type="button"],input[type="submit"],a')].filter(visible)[n];
      if (!el) throw new Error('Native action disappeared');
      if(correcting && (el.disabled || el.closest('[disabled],.mark_item,.mark_item1,.mark_answer') ||
         (el.innerText||el.value||'').trim()!=='提交' || !/^\s*(?:return\s+)?markAction\s*\(\s*1\s*\)\s*;?\s*$/.test(el.getAttribute('onclick')||'')))
        throw Error('The provider stay action changed');
      el.click();
    }, {n:Number(m[2]),correcting:!!plan.native_scope?.correction});
    if(nativeReview){
      trace.stage="SUBMIT_RECEIPT";
      const deadline=Date.now()+18000,seen=[];
      while(Date.now()<deadline&&!acknowledgement){
        let modal={};try{modal=await teacherModal(frame,plan.review_policy,seen);}catch(error){if(!transientFrame(error))throw error;}
        if(modal.blocked)return {verified:false,reason:modal.blocked,native_submit_acknowledged:false};
        if(modal.clicked)seen.push(modal.clicked);
        await page.waitForTimeout(100);
      }
      if(plan.native_scope && submissionRequests!==1)return {verified:false,native_submit_acknowledged:false,receipt_state:'UNKNOWN',reason:'Expected one official grading request; reconcile the operation'};
      if(plan.native_scope && acknowledgement?.savedOnly)return {verified:false,native_submit_acknowledged:false,receipt_state:'SAVED_ONLY',reason:'Platform reported saved fields only; no submission confirmation'};
      if(plan.native_scope && acknowledgement?.returned && !plan.review_policy.allow_return)
        return {verified:false,native_submit_acknowledged:true,unexpected_platform_return:true,receipt_state:'UNEXPECTED_RETURN',reason:'Application unexpectedly returned the submission'};
      if(!acknowledgement?.accepted)return {verified:false,reason:'Native grading submission was not acknowledged; never resubmit automatically',native_submit_acknowledged:false};
      if(acknowledgement.returned&&!plan.review_policy.allow_return)return {verified:false,reason:'Platform returned work beyond the authorized preview',native_submit_acknowledged:true,unexpected_platform_return:true};
      trace.receipt=1;
      await page.waitForTimeout(1200);
    }else await page.waitForTimeout(1800);
  } finally {
    page.off('dialog',handler);
    if(plan.native_scope)page.off('request',observeRequest);
    if(nativeReview)page.off('response',responseHandler);
  }
  if(plan.native_scope){
    const receipt={native_submit_acknowledged:true,platform_returned:!!acknowledgement.returned};
    try{
      const readback=await verify(page,context,role,{...plan,native_submit_acknowledged:true});
      return {...readback,...receipt,receipt_state:readback.verified?'SUBMITTED_VERIFIED':'ACKNOWLEDGED_UNVERIFIED'};
    }catch{
      return {verified:false,...receipt,receipt_state:'ACKNOWLEDGED_UNVERIFIED',reason:'Original provider acknowledged the click; read back without re-submitting'};
    }
  }
  return {...await verify(page, context, role, nativeReview?{...plan,native_submit_acknowledged:true}:plan),...(nativeReview?{native_submit_acknowledged:true,platform_returned:!!acknowledgement.returned}:{})};
}
// One fixed bridge invocation per subprocess. The parent can recover a
// last completed phase marker even if a CDP command never resolves.
let rosterStage=()=>{};
async function main() {
  const request = JSON.parse(fs.readFileSync(0,'utf8'));
  if (!['teacher','student'].includes(request.role) || !/^http:\/\/127\.0\.0\.1:\d+$/.test(request.endpoint)) throw new Error('Invalid bridge request');
  // Connect once, before selecting a page or dispatching any operation.
  // The service marks direct read operations. An inspect nested inside a
  // write must retain its original budget, even before the first interaction.
  const slowRead = request.slow_read===true &&
    ['account_status','list_pages','inspect','browse','screenshot','read_resource','download_resource'].includes(request.operation);
  const playerOperation=Object.hasOwn(readers.playerCommands,request.operation);
  if(playerOperation&&!readers.validPlayerArguments(request.role,request.operation,request.args))
    throw new BridgeError('VIDEO_ARGUMENTS','Use explicit student chapter page and player IDs; native line accepts only 公网1 or 公网2');
  if(request.operation==='download_resource'&&(request.role!=='student'||!request.args||
     Object.keys(request.args).length!==2||typeof request.args.page_id!=='string'||typeof request.args.resource_id!=='string'||
     !/^[a-zA-Z0-9_-]{8,128}$/.test(request.args.page_id)||!/^[a-f0-9]{64}$/.test(request.args.resource_id)))
    throw new BridgeError('RESOURCE_DOWNLOAD_ARGUMENTS','Student page and resource IDs are required');
  let browser;
  if (slowRead && request.role==='teacher' && request.operation==='browse' && request.args?.view==='review_roster_readonly')
    rosterStage=phase=>process.stderr.write('CX_ROSTER_STAGE='+phase+'\n');
  rosterStage('CONNECT');
  const started = performance.now();
  try { browser = await chromium.connectOverCDP(request.endpoint, {timeout:slowRead ? 60000 : 15000}); }
  catch (cause) {
    const elapsed = performance.now()-started;
    const error = new BridgeError('BROWSER_CONNECTION_FAILED','The owned browser debugging connection could not be established');
    error.connection = {
      kind:cause?.name==='TimeoutError' ? 'timeout' : 'other',
      elapsed:elapsed<1000 ? 'under_1s' : elapsed<15000 ? '1_to_15s' : elapsed<60000 ? '15_to_60s' : '60s_plus'
    };
    throw error;
  }
  const context = browser.contexts()[0];
  if (!context) throw new BridgeError('BROWSER_CONTEXT_UNAVAILABLE','The owned browser has no accessible shared context');
  const pages = context.pages().filter(p => allowed(p.url()));
  if (request.operation === 'browser_process') {
    const cdp = await browser.newBrowserCDPSession();
    try {
      const {processInfo} = await cdp.send('SystemInfo.getProcessInfo');
      const pid = processInfo.find(process => process.type === 'browser')?.id;
      if (!Number.isSafeInteger(pid) || pid <= 0) throw new BridgeError('BROWSER_CONNECTION_FAILED','Owned browser process is unavailable');
      process.stdout.write(JSON.stringify({ok:true,result:{pid}}));
    } finally { await cdp.detach(); }
    process.exit(0);
  }
  if (request.operation === 'capture_session') {
    const cookies = readers.providerCookies(await context.cookies());
    const tabs = [];
    const selected = request.args?.page_id ? {page:await readers.selectById(pages,request.args.page_id)} : await selectPage(pages,context);
    const reads = pages.filter(p => readURL(p.url()));
    // Prefer the explicitly read/uniquely active tab. Ambiguous array order is
    // never used to dispatch an operation; normal reads must supply page_id.
    reads.sort((a,b) => Number(a === selected.page) - Number(b === selected.page));
    for (const page of reads) {
      const storage = await page.evaluate(() => Object.entries(sessionStorage));
      tabs.push({url:page.url(),storage});
    }
    // Internal subprocess response only; Browser._checkpoint seals it with
    // current-user DPAPI on Windows. Never forward it as an MCP result.
    process.stdout.write(JSON.stringify({ok:true,result:{cookies,tabs}}));
    process.exit(0);
  }
  if (request.operation === 'restore_session') {
    if (request.browser_mode === 'visible' && request.args.window_retry && pages.length) {
      // An earlier restore may already have navigated successfully before its
      // bridge response was lost. Reuse the provider page without restoring
      // old cookies over a user's current authentication or opening a new tab.
      for (const page of pages) {
        const ready = await page.evaluate(() => location.protocol === 'https:' && document.readyState !== 'loading' &&
          !!document.body?.childElementCount).catch(() => false);
        if (ready) {
          process.stdout.write(JSON.stringify({ok:true,result:{restored:true,resumed_existing_page:true}}));
          process.exit(0);
        }
      }
      throw new BridgeError('INACTIVE_BROWSER_WINDOW_PENDING','Previous restoration page is not yet verifiable');
    }
    const saved = request.args.session || {};
    const cookies = readers.providerCookies(saved.cookies || []);
    if (cookies.length) await context.addCookies(cookies);
    const tabs = (saved.tabs || []).filter(t => readURL(t.url) && Array.isArray(t.storage));
    const savedPage=tabs.length?{url:()=>tabs.at(-1).url}:null;
    const family=await preferredFamily(context,(await selectPage(pages,context)).page||savedPage,pages);
    await context.addInitScript(tabs => {
      const tab = tabs.findLast(t => new URL(t.url).origin === location.origin);
      if (tab) for (const [key,value] of tab.storage) {
        if (typeof key === 'string' && typeof value === 'string' && sessionStorage.getItem(key) === null) sessionStorage.setItem(key,value);
      }
    },tabs);
    // A restored native tab may carry stale sessionStorage from another tab.
    // Restore into a fresh owned tab and leave existing tabs/data untouched.
    const page = request.browser_mode === 'visible' ? await inactivePage(browser,context,request.args) : await context.newPage();
    await page.goto(tabs.findLast(tab=>familyOf(tab.url)===family)?.url || courseURL(family), {waitUntil:'domcontentloaded'});
    process.stdout.write(JSON.stringify({ok:true,result:{restored:true}}));
    process.exit(0);
  }
  if (request.operation === 'account_status') {
    process.stdout.write(JSON.stringify({ok:true,result:await accountDetails(context,pages)}));
    process.exit(0);
  }
  if (request.operation === 'verify_authentication') {
    if (request.browser_mode !== 'background') throw new BridgeError('AUTHENTICATION_UNVERIFIED','Account verification requires the background browser');
    process.stdout.write(JSON.stringify({ok:true,result:await verifyAuthentication(context)}));
    process.exit(0);
  }
  if (request.operation === 'ensure_authentication_page') {
    // A reused browser can contain only blank or unrelated tabs. Prepare the
    // official login page without closing or replacing any existing tab.
    const assisted=request.browser_mode==='visible' && !request.args.window_retry && Array.isArray(request.local_login);
    for (const page of pages) {
      if (await verifiedAuthenticationPage(page)) {
        process.stdout.write(JSON.stringify({ok:true,result:{authentication_page_ready:true,login_state:'login_required',...(assisted?{local_assistance:'EXISTING_LOGIN_PAGE'}:{})}}));
        process.exit(0);
      }
    }
    if (request.args.window_retry && (await accountDetails(context,pages)).authenticated_page_ready) {
      process.stdout.write(JSON.stringify({ok:true,result:{authentication_page_ready:false,authenticated_page_ready:true,login_state:'session_present'}}));
      process.exit(0);
    }
    // An already authenticated profile always wins. An identity cookie
    // alone cannot turn an expired or ambiguous session into success.
    if(assisted){
      const guarded=localIdentityGate(await accountDetails(context,pages),readers.uidCookies(await context.cookies()).length>0);
      if(guarded){
        process.stdout.write(JSON.stringify({ok:true,result:guarded}));
        process.exit(0);
      }
    }
    const family=await preferredFamily(context,(await selectPage(pages,context)).page,pages);
    const page = request.browser_mode === 'visible' ? await inactivePage(browser,context,request.args) : await context.newPage();
    try {
      const response = await page.goto('https://passport2.'+family+'/login',{waitUntil:'domcontentloaded',timeout:20000});
      if (!allowed(page.url()) || (response && response.status() >= 400)) throw new Error('Login navigation unavailable');
      if (await verifiedAuthenticationPage(page)) {
        const assistance=assisted && family==='chaoxing.com'
          ? await localLoginAssist(context,page,response,request.local_login,true) : assisted?'INELIGIBLE':null;
        delete request.local_login;
        process.stdout.write(JSON.stringify({ok:true,result:{authentication_page_ready:true,login_state:'login_required',
          ...(assistance?{local_assistance:assistance}:{})}}));
        process.exit(0);
      }
      if ((await accountDetails(context,[page])).authenticated_page_ready) {
        process.stdout.write(JSON.stringify({ok:true,result:{authentication_page_ready:false,authenticated_page_ready:true,login_state:'session_present'}}));
        process.exit(0);
      }
    } catch {}
    if (!allowed(page.url())) {
      await page.close().catch(() => {});
      if (page.isClosed()) throw new BridgeError('AUTHENTICATION_PAGE_RETRYABLE','Failed authentication page was closed safely');
    }
    throw new BridgeError('AUTHENTICATION_PAGE_NOT_READY','Official authentication page could not be verified');
  }
  if (['close_shared_browser','suspend_shared_browser'].includes(request.operation)) {
    // This endpoint comes only from the owned shared-profile receipt. Do not
    // delete profiles, visit arbitrary logout URLs, or close daily browsers.
    if (request.operation === 'close_shared_browser') await context.clearCookies();
    const cdp = await browser.newBrowserCDPSession();
    try { await cdp.send('Browser.close'); }
    catch (error) { if (browser.isConnected()) throw error; }
    process.stdout.write(JSON.stringify({ok:true,result:{disconnected:true}}));
    process.exit(0);
  }
  if (request.operation === 'list_pages') {
    const selected=await selectPage(pages,context);
    process.stdout.write(JSON.stringify({ok:true,result:await readers.listPages(pages,selected.page)}));process.exit(0);
  }
  if(playerOperation){
    const page=await readers.selectById(pages,request.args.page_id);
    const result=await readers.playerControl(page,request.role,request.account_generation,request.operation,request.args);
    process.stdout.write(JSON.stringify({ok:true,result}));process.exit(0);
  }
  rosterStage('SELECT_PAGE');
  const page = await navigationPage(context,pages,request);
  rosterStage('CHECK_LOGIN');
  const created = !pages.includes(page);
  if (!created && request.operation !== 'screenshot' && await humanAuthentication(page,false)) {
    throw new BridgeError('LOGIN_REQUIRED', 'Complete authentication in the shared login window');
  }
  page.setDefaultTimeout(12000);
  let result;
  if (request.operation === 'inspect') {
    if (request.args?.native_scope) {
      if(request.role!=='teacher')throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','Teacher evidence required');
      await assertNativeReview(page,context,request.args.native_scope);
    }
    if(request.args?.native_scope?.correction)await correctionDocument(page,request.args.native_scope.correction);
    result = await inspect(page,context,request.role,request.account_generation);
    if(request.args?.native_scope && !request.args.native_scope.correction &&
       result.frames[0]?.objective_menus?.some(item=>item.partial_probe?.mode==='NATIVE_GRADE' &&
         item.blanks?.length>1 && item.blanks.every(slot=>slot.native_pair===1))){
      result.blank_handler_probe=await page.evaluate(passiveBlankHandlers);
    }
    if(request.args?.native_scope && (hash(result.url)!==request.args.native_scope.destination ||
       result.page_id!==request.args.native_scope.page_id || result.session!==request.args.native_scope.account ||
       await nativeReviewStamp(page)!==request.args.native_scope.document))throw new BridgeError('ASSIGNMENT_TARGET_MISMATCH','The inspected answer changed');
  }
  else if (request.operation === 'browse') {
    try {
      const shape={};
      const confirmed = await browse(page,request.role,request.args,request.browser_mode,shape);
      if (request.args.assignment_list_id || request.args.new_page) result=confirmed;
      else {
        if (await humanAuthentication(page,false)) throw new BridgeError('LOGIN_REQUIRED','Navigation requires authentication in the shared login window');
        result = await inspect(page,context,request.role,request.account_generation);
      }
      if (request.args.view === 'taught_courses') {
        result.taught_courses_confirmed = confirmed === true;
        result.taught_courses_shape = shape;
      }
    } catch (error) {
      // Avoid piling up failed empty tabs on retries. Keep actual provider
      // pages (including login) and every tab that predates this operation.
      if (created && (request.args?.course_link_digest || page.url()==='about:blank' || (/^https?:/.test(page.url()) && !familyOf(page.url())))) {
        await page.close().catch(() => {});
      }
      throw error;
    }
  }
  else if (request.operation === 'execute') result = await execute(page,context,request.role,request.args);
  else if (request.operation === 'verify') result = await verify(page,context,request.role,request.args);
  else if (request.operation === 'screenshot') result = await readers.capture(page);
  else if (request.operation === 'read_resource') result = await readers.readResource(page,request.role,request.args.resource_id);
  else if (request.operation === 'download_resource') result = await require('./downloads.cjs').downloadResource(page,request.role,request.args.resource_id,request.download_stage);
  else throw new Error('Unknown fixed operation');
  rosterStage('SERIALIZE');
  process.stdout.write(JSON.stringify({ok:true,result}));
  // Do not close the owned browser: the user may be completing login in it.
  process.exit(0);
}
function failure(error) {
  if (error instanceof BridgeError && error.code==='ROSTER_SETUP_TIMEOUT' && error.setup_phase)
    return {ok:false,code:error.code,error:'Isolated roster setup timed out before navigation',setup_phase:error.setup_phase};
  if (error instanceof BridgeError && error.code==='BROWSER_CONNECTION_FAILED' && error.connection)
    return {ok:false,code:error.code,error:'Owned browser connection failed',connection:error.connection};
  if (error instanceof BridgeError && error.code==='COURSE_LINK_UNCONFIRMED' && error.course_stage)
    return {ok:false,code:error.code,error:'Native course selection was refused',course_stage:error.course_stage,
      ...(['SOURCE_DUPLICATE','RECHECK_DUPLICATE','SOURCE_CARD','RECHECK_CARD'].includes(error.course_stage) &&
        ['LAYOUT','CONTEXT','MULTIPLE_CARDS','CARD_LAYOUT','OTHER_URL','NO_BADGE','MANY_BADGES',
         'COMMON_DIV','COMMON_UL','COMMON_OL','COMMON_SECTION','COMMON_BODY','COMMON_LI','COMMON_ARTICLE','COMMON_OTHER'].includes(error.card_shape)?
        {card_shape:error.card_shape,card_common:error.card_common,card_audit:error.card_audit,card_structure:error.card_structure,
          ...(['TEMPLATE','BODY_CHILD','LINK_DEPTH','WRAPPER','OUTER_CONTEXT','NESTED_CARD','FORM_CONTROL','EMBED','INTERACTIVE',
              'SHADOW','EMPTY_ANCHOR','OTHER_HREF','ANCHOR_CONTEXT','ANCHOR_LAYOUT','BADGE_CONTEXT','BADGE_DEPTH']
             .includes(error.card_gate)?{card_gate:error.card_gate}:{})}:{}),
      ...(['SOURCE_DUPLICATE','RECHECK_DUPLICATE'].includes(error.course_stage) && error.anchor_counts ?
        {anchor_counts:error.anchor_counts}:{})};
  if (error instanceof BridgeError && error.code==='ASSIGNMENT_PAGE_INVALID' && error.control_stage) {
    return {ok:false,code:error.code,error:'Native list navigation refused',control_stage:error.control_stage};
  }
  if (error instanceof BridgeError && error.code==='ASSIGNMENT_SELECTION_REQUIRED' && error.selection_stage) {
    return {ok:false,code:error.code,error:'Native row selection refused',selection_stage:error.selection_stage};
  }
  if (error instanceof BridgeError && error.code==='ASSIGNMENT_TARGET_MISMATCH' && error.review_probe) {
    return {ok:false,code:error.code,error:'Isolated review was not verified',review_probe:error.review_probe};
  }
  if (error instanceof BridgeError && error.code==='COURSE_REDIRECT_REFUSED' && error.redirect_shape) {
    return {ok:false,code:error.code,error:'Course navigation refused',redirect_shape:error.redirect_shape};
  }
  if (error instanceof BridgeError || error instanceof readers.ReadError) return {ok:false,code:error.code,error:error.message};
  if (error?.name === 'TimeoutError') return {ok:false,code:'PAGE_TIMEOUT',error:'The browser page or navigation timed out; login expiry is not assumed'};
  if (transientFrame(error)) return {ok:false,code:'PAGE_NOT_READY',error:'A frame navigated while being read; no automatic write retry'};
  return {ok:false,code:'UNSUPPORTED_PAGE',error:'The browser operation failed on the current page; inspect the template and role browser'};
}
module.exports = {localIdentityGate,localLoginAssist,watchGradeAssets,passiveBlankHandlers,reviewSandboxPolicy,installRosterSocketGuard,reviewTraffic,correctionRoute,correctionDocument,reviewReceiptFields,providerReceipt,assertNativeReview,rosterRequests,observeRosterStart,reviewAssetResponse,reviewReplay,allowed,readURL,inspect,browse,setFields,verify,execute,failure,readViewReady,selectPage,navigationPage,accountDetails,inactivePage};
if (require.main === module) main().catch(error => { process.stdout.write(JSON.stringify(failure(error)));process.exit(1); });
