'use strict';
// Stateful synthetic network/Chrome controller. Never connects to a school.
const {chromium} = require(process.argv[2]);
const readline = require('node:readline');
let context, browser, expired = false, writes = 0, unrelated, active;
const clients = [];
async function command(args) {
  if (args.op === 'failed_inactive_window_creation') {
    const {inactivePage} = require('../../services/chaoxing-browser/bridge.cjs');
    let targets = [], created = 0, closed = [];
    const session = {detach:async()=>{},send:async(method,params)=>{
      if (method === 'Target.getTargets') return {targetInfos:targets};
      if (method === 'Target.createTarget') {
        created++;
        if (args.unknown) throw new Error('response lost');
        targets = [{targetId:'owned-fixture',type:'page',url:params.url},{targetId:'unrelated-fixture',type:'page',url:'https://example.invalid'}];
        return {targetId:'owned-fixture'};
      }
      if (method === 'Browser.getWindowForTarget') throw new Error('window not verified');
      if (method === 'Target.closeTarget') {
        closed.push(params.targetId); targets = targets.filter(target => target.targetId !== params.targetId);
        return {success:true};
      }
      throw new Error(method);
    }};
    const fake = {newBrowserCDPSession:async()=>session};
    const key = '1'.repeat(32);
    let first, retry;
    try { await inactivePage(fake,{pages:()=>[]},{window_key:key,window_retry:false}); } catch(error) { first = error.code; }
    if (args.unknown) {
      try { await inactivePage(fake,{pages:()=>[]},{window_key:key,window_retry:true}); } catch(error) { retry = error.code; }
    }
    return {first,retry,created,closed,remaining:targets.map(target=>target.targetId)};
  }
  if (args.op === 'attach') {
    browser = await chromium.connectOverCDP(args.endpoint);
    clients.push(browser);
    context = browser.contexts()[0];
    active = context.pages().at(-1);
    context.on('page',page => { active = page; });
    await context.route('**/*', route => {
      const url = new URL(route.request().url());
      if (route.request().method() !== 'GET') writes++;
      if (expired && !url.hostname.startsWith('passport')) return route.fulfill({
        status:302,headers:{location:'https://passport2.chaoxing.com/login'},body:''});
      let html;
      if (url.hostname.startsWith('passport')) html = url.pathname === '/verify'
        ? '<input autocomplete="one-time-code"><p>验证码</p>'
        : '<input type="password"><p>登录验证</p>';
      else if (url.pathname === '/verify-embedded') html = '<input type="password"><p>嵌入式认证</p>';
      else if (url.pathname === '/base') html = '<a href="https://mooc1.chaoxing.com/mycourse/studentcourse">Fixture course</a>';
      else if (url.pathname === '/mycourse/studentcourse') html = '<h1>Fixture course</h1><a href="/work/list">作业</a>';
      else html = '<h2>作业名称</h2><p>Fixture assignment</p><p>未交</p>';
      return route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><body>' + html});
    });
    return {attached:true};
  }
  if (args.op === 'seed') {
    // Session-only cookie: native profile persistence alone is insufficient.
    await context.addCookies([{name:'_uid',value:'synthetic-account',domain:'.chaoxing.com',path:'/',secure:true}]);
    if (new URL(context.pages().at(-1).url()).hostname.startsWith('passport')) {
      await context.pages().at(-1).goto('https://i.chaoxing.com/base');
    }
    await context.pages().at(-1).evaluate(() => sessionStorage.setItem('fixture-session','stale-tab-data'));
    active = await context.newPage();
    await active.goto('https://i.chaoxing.com/base');
    await active.bringToFront();
    await active.evaluate(() => sessionStorage.setItem('fixture-session','synthetic-session-data'));
    unrelated = await chromium.launchPersistentContext(process.argv[4],{executablePath:process.argv[3],headless:true});
    await unrelated.pages()[0].setContent('<p>unrelated browser</p>');
    return {seeded:true};
  }
  if (args.op === 'evidence') {
    const page = active;
    return {headless:await page.evaluate(() => navigator.userAgent.includes('HeadlessChrome')),
      session_storage_restored:await page.evaluate(() => sessionStorage.getItem('fixture-session') === 'synthetic-session-data'),
      session_storage_updated:await page.evaluate(() => sessionStorage.getItem('fixture-session') === 'updated-session-data'),
      unrelated_preserved:!!unrelated && await unrelated.pages()[0].textContent('p') === 'unrelated browser',writes};
  }
  if (args.op === 'close') {
    const cdp = await browser.newBrowserCDPSession();
    await cdp.send('Browser.close').catch(() => {});
    return {closed:true};
  }
  if (args.op === 'expire') { expired = true; return {expired:true}; }
  if (args.op === 'empty_owned_pages') {
    await context.newPage();
    for (const page of context.pages()) if (page.url().startsWith('https://')) await page.close();
    return {empty:true};
  }
  if (args.op === 'embedded_challenge') {
    await active.evaluate(url => new Promise(resolve => {
      const frame = document.createElement('iframe');
      frame.id = 'fixture-auth-frame'; frame.onload = resolve; frame.src = url;
      document.body.append(frame);
    }),args.crossOrigin ? 'https://passport2.chaoxing.com/verify' : 'https://i.chaoxing.com/verify-embedded');
    return {embedded:true};
  }
  if (args.op === 'hide_embedded_challenge') {
    await active.evaluate(() => { document.querySelector('#fixture-auth-frame').style.display = 'none'; });
    return {hidden:true};
  }
  if (args.op === 'remove_embedded_challenge') {
    await active.evaluate(() => { document.querySelector('#fixture-auth-frame')?.remove(); });
    return {removed:true};
  }
  if (args.op === 'challenge') {
    await active.goto('https://passport2.chaoxing.com/verify');
    await active.bringToFront();
    const {selectPage} = require('../../services/chaoxing-browser/bridge.cjs');
    if ((await selectPage(context.pages(),context)).page !== active || (await selectPage([...context.pages()].reverse(),context)).page !== active) throw new Error('Active authentication selection changed with tab order');
    return {challenge:true};
  }
  if (args.op === 'resolve_challenge') {
    await active.goto('https://i.chaoxing.com/base');
    await active.bringToFront();
    return {resolved:true};
  }
  if (args.op === 'resolve_challenge_inactive') {
    expired = false;
    await active.goto('https://i.chaoxing.com/base');
    await active.evaluate(() => sessionStorage.setItem('fixture-session','synthetic-session-data'));
    return {resolved:true};
  }
  if (args.op === 'update_storage') {
    await active.evaluate(() => sessionStorage.setItem('fixture-session','updated-session-data'));
    return {updated:true};
  }
  if (args.op === 'unrelated') return {
    preserved:await unrelated.pages()[0].textContent('p') === 'unrelated browser',writes};
  if (args.op === 'finish') {
    if (browser?.isConnected()) await (await browser.newBrowserCDPSession()).send('Browser.close').catch(() => {});
    if (unrelated) await unrelated.close();
    return {finished:true};
  }
  throw new Error('Unknown fixture command');
}
(async () => {
  for await (const line of readline.createInterface({input:process.stdin,crlfDelay:Infinity})) {
    try { process.stdout.write(JSON.stringify({ok:true,result:await command(JSON.parse(line))})+'\n'); }
    catch { process.stdout.write(JSON.stringify({ok:false,error:'Synthetic browser fixture failed'})+'\n'); }
  }
})().catch(() => {process.exitCode=1;});
