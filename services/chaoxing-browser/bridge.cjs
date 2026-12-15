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
function loginPage(page) {
  try {
    const url = new URL(page.url());
    return /^(?:passport2?|sso)\./.test(url.hostname) && /login|fanyalogin/i.test(url.pathname);
  } catch { return false; }
}
async function humanAuthentication(page) {
  if (!page) return false;
  if (loginPage(page)) return true;
  try {
    const url = new URL(page.url());
    if (/^(?:passport2?|sso)\./.test(url.hostname) && /login|verify|captcha|auth|check/i.test(url.pathname)) return true;
    return await page.evaluate(() => [...document.querySelectorAll(
      'input[type="password"],input[autocomplete="one-time-code"],input[name*="captcha" i],input[name*="verifycode" i],input[name*="verification" i]'
    )].some(el => !!el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden'));
  } catch { return true; } // Navigating authentication UI is not proof login completed.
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
function allowed(raw) {
  try {
    const u = new URL(raw);
    return u.protocol === 'https:' && !u.username && !u.password &&
      (u.hostname === 'chaoxing.com' || u.hostname.endsWith('.chaoxing.com')) && (!u.port || u.port === '443');
  } catch { return false; }
}
function readURL(raw) {
  if (!allowed(raw)) return false;
  const u = new URL(raw);
  if (/delete|remove|submit|save|update|logout|markscore|returnwork|publish/i.test(u.pathname + u.search)) return false;
  if (u.pathname === '/mooc2-ans/work/library/view-work' || u.pathname === '/mooc2-ans/work/library/view-work/') return true;
  return /^\/(?:base|course\/isNewCourse|visit\/stucoursemiddle|mycourse\/|mooc2-ans\/(?:visit\/|mycourse\/|coursedata\/)|mooc2\/work\/|work\/|workmark\/)/.test(u.pathname);
}
async function session(context) {
  const cookies = (await context.cookies()).filter(c => /(^_?uid$|^UID$)/i.test(c.name));
  // Public tool results contain only this fingerprint. Private recovery stays
  // inside the local service and is sealed before being persisted.
  return cookies.length ? hash(cookies.map(c => [c.domain, c.name, c.value]).sort()) : null;
}
async function inspectOnce(page, context, role) {
  if (loginPage(page)) throw new BridgeError('LOGIN_REQUIRED', 'The role browser is on a login page; complete login there');
  const frames = [];
  const originalFrames = page.frames();
  const originalURLs = originalFrames.map(frame => frame.url());
  for (const [index, frame] of originalFrames.entries()) {
    if (!allowed(frame.url())) continue;
    await frame.waitForLoadState('domcontentloaded', {timeout:3000});
    const data = await frame.evaluate(({index, role}) => {
      const text = s => String(s || '').replace(/\s+/g, ' ').trim();
      const visible = el => !!el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
      const fields = [...document.querySelectorAll('input,textarea,[contenteditable="true"]')]
        .filter(el => visible(el) && !/^(password|hidden|file|button|submit|reset)$/i.test(el.type || ''));
      const controls = fields.map((el, n) => {
        const labels = [...(el.labels || [])].map(l => text(l.innerText)).join(' ');
        const label = text([labels, el.getAttribute('aria-label'), el.placeholder, el.name, el.id].filter(Boolean).join(' '));
        const purpose = role === 'teacher' ? (/comment|remark|评语|批语|评阅意见/i.test(label) ? 'comment' :
          /score|(?:^|\W)mark(?:\d|\W|$)|得分|评分|分数/i.test(label) ? 'score' : 'other') : 'answer';
        return {key: `f${index}:c${n}`, label, tag: el.tagName, type: el.type || 'richtext',
          value: el.isContentEditable ? el.innerText : /^(radio|checkbox)$/i.test(el.type) ? String(el.checked) : el.value, max: el.max || null, purpose,
          writable: !el.disabled && !el.readOnly && (role !== 'student' || !!el.closest('.questionLi,.TiMu,.singleQuesId'))};
      });
      if (role === 'student' && window.UE?.instants) {
        Object.values(window.UE.instants).forEach((ed,n) => {
          if (ed.container?.closest('.questionLi,.TiMu,.singleQuesId')) controls.push({
            key:`f${index}:e${n}`,label:ed.key || ed.container.id || `essay ${n+1}`,
            tag:'UEditor',type:'richtext',value:ed.getContentTxt(),max:null,purpose:'answer',writable:true});
        });
      }
      const actions = [...document.querySelectorAll('button,input[type="button"],input[type="submit"],a')]
        .filter(visible).map((el, n) => {
          const label = text(el.innerText || el.value).replace(/\s/g, '');
          let kind = null;
          if (role === 'teacher') {
            if (/^(保存批阅|保存评分|保存|提交批阅|提交评分|批阅完成|完成批阅)$/.test(label)) kind = 'grade';
            if (/^(退回重做|打回重做|退回)$/.test(label)) kind = 'return';
          } else {
            if (/^(暂存|暂时保存|保存草稿)$/.test(label)) kind = 'draft';
            if (/^(提交|提交作业|确认提交)$/.test(label)) kind = 'submit';
          }
          return {key: `f${index}:a${n}`, label, kind};
        }).filter(a => a.kind);
      const links = [...document.querySelectorAll('a[href]')].filter(visible)
        .map(a => ({label: text(a.innerText || a.title), url: a.href})).filter(a => a.label).slice(0, 1000);
      const images = [...document.querySelectorAll('.questionLi img,.TiMu img,.singleQuesId img')]
        .filter(visible).map(i => ({alt: i.alt, url: i.src})).slice(0, 200);
      const code_blocks=[...document.querySelectorAll('pre,code')].filter(el=>visible(el)&&!(el.tagName==='CODE'&&el.closest('pre'))).map(el=>(el.innerText||el.textContent||'').slice(0,50000)).slice(0,100);
      return {index, title: document.title, text: text(document.body?.innerText).slice(0,120000), code_blocks, controls, actions, links, images};
    }, {index, role});
    data.url = frame.url();
    data.links = data.links.filter(l => readURL(l.url));
    data.images = data.images.map(image => {try {const u=new URL(image.url);return {...image,url:u.origin+u.pathname};}catch{return {alt:image.alt};}});
    if (role === 'student') {
      const source = fs.readFileSync(__dirname + '/upstream/extract_questions.js', 'utf8');
      data.questions = await frame.evaluate(new Function('return (' + source + ')')());
    }
    frames.push(data);
  }
  if (originalFrames.some(frame => frame.isDetached()) ||
      JSON.stringify(originalURLs) !== JSON.stringify(page.frames().map(frame => frame.url()))) {
    throw new BridgeError('PAGE_NOT_READY', 'Frames changed while reading; no write was attempted');
  }
  const identity = await session(context);
  const result = {url: page.url(), page_id:await readers.pageId(page), role, session: identity, frames,
    resources:readers.publicResources(await readers.resources(page,role))};
  // Exclude signed URLs and navigation text that can include unrelated dynamic notices.
  // Include visible text and exact writable/action structure: stale evidence must fail closed.
  result.fingerprint = hash({url: result.url, page_id:result.page_id, session: identity,
    resources:result.resources.map(r=>r.resource_id),
    frames: frames.map(f => ({index:f.index,text:f.text,code_blocks:f.code_blocks,controls:f.controls,actions:f.actions}))});
  return result;
}
async function inspect(page, context, role) {
  for (let attempt = 0; attempt < 3; attempt++) {
    try { return await inspectOnce(page,context,role); }
    catch (error) {
      if (!transientFrame(error) && error.code !== 'PAGE_NOT_READY') throw error;
      if (attempt === 2) throw new BridgeError('PAGE_NOT_READY', 'Frames are still navigating; retry the read after the page settles');
      await page.waitForTimeout(150);
    }
  }
}
async function readViewReady(page, view) {
  for (const frame of page.frames()) {
    if (!allowed(frame.url())) continue;
    const path = new URL(frame.url()).pathname;
    try {
      const state = await frame.evaluate(() => ({
        text: String(document.body?.innerText || '').replace(/\s+/g,' '),
        links: [...document.querySelectorAll('a[href]')].filter(a => a.getClientRects().length)
          .map(a => a.href).slice(0,1000)
      }));
      if (view === 'courses' && (state.links.some(url => readURL(url) && /\/visit\/stucoursemiddle|\/mycourse\/(?:studentcourse|teachercourse)(?:\/|$)|\/course\/isNewCourse/i.test(new URL(url).pathname)) ||
          /暂无课程|还没有课程|没有加入任何课程|课程列表为空/.test(state.text))) return true;
      if (view === 'assignments' && (/\/(?:work|workmark)\/(?:list|stuwork|worklist|mywork)(?:\/|$)/i.test(path) ||
          /暂无作业|没有作业|作业列表为空|作业名称|作业截止时间/.test(state.text))) return true;
    } catch (error) { if (!transientFrame(error)) throw error; }
  }
  return false;
}
async function clickNavigation(page, label) {
  const exact = new RegExp('^\\s*' + label + '(?:\\s*[（(]?\\s*\\d+\\s*[）)]?)?\\s*$');
  for (const frame of [...page.frames()].reverse()) {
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
          const href = await candidate.getAttribute('href');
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
  throw new BridgeError('NAVIGATION_NOT_READY', 'The requested course or assignment list did not become readable; login expiry is not assumed');
}
async function browse(page, role, args) {
  const labels = {courses:'课程',chapters:'章节',assignments:'作业',classes:'班级',submissions:'批阅'};
  if (args.view && (!labels[args.view] || (role === 'student' && ['classes','submissions'].includes(args.view)))) {
    throw new BridgeError('UNSUPPORTED_VIEW', 'Unsupported view for this role');
  }
  if (args.url) {
    if (!readURL(args.url)) throw new Error('Only recognized read-page HTTPS Chaoxing URLs are accepted');
    await page.goto(args.url, {waitUntil:'domcontentloaded'});
    if (loginPage(page)) throw new BridgeError('LOGIN_REQUIRED', 'Navigation reached a login page; complete login in the role browser');
  }
  if (args.view === 'courses') {
    if (new URL(page.url()).hostname !== 'i.chaoxing.com') {
      await page.goto('https://i.chaoxing.com/base?t=course&folder=0', {waitUntil:'domcontentloaded'});
    }
    if (loginPage(page)) throw new BridgeError('LOGIN_REQUIRED', 'Course navigation reached a login page; complete login in the role browser');
    if (await readViewReady(page,'courses')) return;
    let clicked = await clickNavigation(page,'课程');
    if (!clicked) {
      await page.goto('https://i.chaoxing.com/base?t=course&folder=0', {waitUntil:'domcontentloaded'});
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
    const label = labels[args.view];
    if (args.view === 'assignments' && await readViewReady(page,'assignments')) return;
    let clicked = false;
    const deadline = Date.now()+7000;
    do {
      if (loginPage(page)) throw new BridgeError('LOGIN_REQUIRED', 'Navigation reached a login page; complete login in the role browser');
      if (args.view === 'assignments' && await readViewReady(page,'assignments')) return;
      clicked = await clickNavigation(page,label);
      if (clicked) break;
      await page.waitForTimeout(150);
    } while (Date.now() < deadline);
    if (!clicked) throw new BridgeError('NAVIGATION_NOT_FOUND', 'The requested native course navigation control was not found; provide its read-page URL or inspect the page');
    if (args.view === 'assignments') await waitReadView(page,'assignments');
    else await page.waitForLoadState('domcontentloaded');
  }
}
async function setFields(page, plan) {
  for (const change of plan.changes) {
    const m = /^f(\d+):([ce])(\d+)$/.exec(change.control_id);
    const frame = page.frames()[Number(m[1])];
    await frame.evaluate(({n,type,value}) => {
      if (type === 'e') {
        const ed = Object.values(window.UE?.instants || {})[n];
        if (!ed?.container?.closest('.questionLi,.TiMu,.singleQuesId')) throw new Error('Rich editor unavailable');
        ed.setContent('<p>' + value.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/\n/g,'<br>') + '</p>');
        ed.sync?.();
        return;
      }
      const visible = el => !!el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
      const el = [...document.querySelectorAll('input,textarea,[contenteditable="true"]')]
        .filter(el => visible(el) && !/^(password|hidden|file|button|submit|reset)$/i.test(el.type || ''))[n];
      if (!el || el.disabled || el.readOnly) throw new Error('Control no longer writable');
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
    }, {n:Number(m[3]),type:m[2],value:change.value});
  }
}
async function verify(page, context, role, plan) {
  if (await session(context) !== plan.session) return {verified:false,reason:'Session changed'};
  await page.goto(plan.url, {waitUntil:'domcontentloaded'});
  await page.waitForTimeout(1200);
  const current = await inspect(page, context, role);
  if (current.url !== plan.url) return {verified:false,reason:'Review page redirected; inspect the platform status manually'};
  const controls = new Map(current.frames.flatMap(f => f.controls).map(c => [c.key,c]));
  const matched = plan.expected.map(e => ({control_id:e.control_id,matched:controls.get(e.control_id)?.value === e.after}));
  if (['submit','return'].includes(plan.kind)) {
    const evidence = current.frames.map(f => f.text).join(' ');
    const contextMatched = Object.values(plan.context).every(v => evidence.includes(v));
    const status = plan.kind === 'submit' ? /已提交|提交成功|待批阅|待批改/ : /已退回|待重做|重做中|退回成功/;
    return {verified:contextMatched && status.test(evidence),readback:matched,
      reason:'Requires target identifiers and an explicit terminal status on the reloaded platform page'};
  }
  return {verified:matched.length > 0 && matched.every(e => e.matched), readback:matched,
    reason:'Reloaded original page and compared persisted values'};
}
async function execute(page, context, role, plan) {
  const current = await inspect(page, context, role);
  if (current.fingerprint !== plan.fingerprint || current.session !== plan.session || current.url !== plan.url) throw new Error('Stale page');
  await setFields(page, plan);
  const ready = await inspect(page,context,role);
  const actionNow = ready.frames.flatMap(f => f.actions).find(a => a.key === plan.action.key);
  if (!actionNow || actionNow.label !== plan.action.label || actionNow.kind !== plan.kind || ready.session !== plan.session) throw new Error('Native action changed while filling');
  const m = /^f(\d+):a(\d+)$/.exec(plan.action.key);
  const frame = page.frames()[Number(m[1])];
  let dialogs = 0;
  // Handle only this authorized action's native JS confirmation; other dialog types stop the action.
  const handler = async d => {
    dialogs++;
    const expected = plan.kind === 'return' ? /退回|重做/ : /保存|提交|批阅|评分|上交/;
    if (d.type() === 'confirm' && dialogs === 1 && expected.test(d.message())) await d.accept();
    else await d.dismiss();
  };
  page.on('dialog',handler);
  try {
    await frame.evaluate(n => {
      const visible = el => !!el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
      const el = [...document.querySelectorAll('button,input[type="button"],input[type="submit"],a')].filter(visible)[n];
      if (!el) throw new Error('Native action disappeared');
      el.click();
    }, Number(m[2]));
    await page.waitForTimeout(1800);
  } finally { page.off('dialog',handler); }
  return verify(page, context, role, plan);
}
async function main() {
  const request = JSON.parse(fs.readFileSync(0,'utf8'));
  if (!['teacher','student'].includes(request.role) || !/^http:\/\/127\.0\.0\.1:\d+$/.test(request.endpoint)) throw new Error('Invalid bridge request');
  const browser = await chromium.connectOverCDP(request.endpoint, {timeout:15000});
  const context = browser.contexts()[0];
  const pages = context.pages().filter(p => allowed(p.url()));
  if (request.operation === 'capture_session') {
    const cookies = (await context.cookies()).filter(c => /(^|\.)chaoxing\.com$/.test(c.domain));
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
    const saved = request.args.session || {};
    const cookies = (saved.cookies || []).filter(c => /(^|\.)chaoxing\.com$/.test(c.domain));
    if (cookies.length) await context.addCookies(cookies);
    const tabs = (saved.tabs || []).filter(t => readURL(t.url) && Array.isArray(t.storage));
    await context.addInitScript(tabs => {
      const tab = tabs.findLast(t => new URL(t.url).origin === location.origin);
      if (tab) for (const [key,value] of tab.storage) {
        if (typeof key === 'string' && typeof value === 'string' && sessionStorage.getItem(key) === null) sessionStorage.setItem(key,value);
      }
    },tabs);
    // A restored native tab may carry stale sessionStorage from another tab.
    // Restore into a fresh owned tab and leave existing tabs/data untouched.
    const page = await context.newPage();
    await page.goto(tabs.at(-1)?.url || 'https://i.chaoxing.com/base?t=course', {waitUntil:'domcontentloaded'});
    await page.bringToFront();
    process.stdout.write(JSON.stringify({ok:true,result:{restored:true}}));
    process.exit(0);
  }
  if (request.operation === 'account_status') {
    const selected = await selectPage(pages,context);
    const current = selected.page;
    const present = !!await session(context);
    const humanInput = !present || (selected.ambiguous ? (await Promise.all(pages.map(humanAuthentication))).some(Boolean) : await humanAuthentication(current));
    process.stdout.write(JSON.stringify({ok:true,result:{account_scope:'shared',
      active_tab_state:selected.ambiguous ? 'ambiguous' : current ? 'identified' : 'none',
      page_selection_required:selected.ambiguous && present && !humanInput,
      human_input_required:humanInput,
      login_state:present && !humanInput ? 'session_present' : 'login_required'}}));
    process.exit(0);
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
  const selected = request.args?.page_id ? {page:await readers.selectById(pages,request.args.page_id),ambiguous:false} : await selectPage(pages,context);
  if (selected.ambiguous) throw new BridgeError('PAGE_SELECTION_REQUIRED', 'List owned pages and pass its page_id; no operation was dispatched');
  const page = selected.page;
  if (!page) throw new Error('No Chaoxing tab; log in in the isolated role browser');
  if (request.operation !== 'screenshot' && await humanAuthentication(page)) {
    throw new BridgeError('LOGIN_REQUIRED', 'Complete authentication in the shared login window');
  }
  page.setDefaultTimeout(12000);
  let result;
  if (request.operation === 'inspect') result = await inspect(page,context,request.role);
  else if (request.operation === 'browse') { await browse(page,request.role,request.args); result = await inspect(page,context,request.role); }
  else if (request.operation === 'execute') result = await execute(page,context,request.role,request.args);
  else if (request.operation === 'verify') result = await verify(page,context,request.role,request.args);
  else if (request.operation === 'screenshot') result = await readers.capture(page);
  else if (request.operation === 'read_resource') result = await readers.readResource(page,request.role,request.args.resource_id);
  else throw new Error('Unknown fixed operation');
  process.stdout.write(JSON.stringify({ok:true,result}));
  // Do not close the owned browser: the user may be completing login in it.
  process.exit(0);
}
function failure(error) {
  if (error instanceof BridgeError || error instanceof readers.ReadError) return {ok:false,code:error.code,error:error.message};
  if (error?.name === 'TimeoutError') return {ok:false,code:'PAGE_TIMEOUT',error:'The browser page or navigation timed out; login expiry is not assumed'};
  if (transientFrame(error)) return {ok:false,code:'PAGE_NOT_READY',error:'A frame navigated while being read; no automatic write retry'};
  return {ok:false,code:'UNSUPPORTED_PAGE',error:'The browser operation failed on the current page; inspect the template and role browser'};
}
module.exports = {allowed,readURL,inspect,browse,setFields,verify,execute,failure,readViewReady,selectPage};
if (require.main === module) main().catch(error => { process.stdout.write(JSON.stringify(failure(error)));process.exit(1); });
