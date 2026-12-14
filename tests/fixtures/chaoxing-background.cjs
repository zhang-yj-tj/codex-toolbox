'use strict';
// Stateful synthetic network/Chrome controller. Never connects to a school.
const {chromium} = require(process.argv[2]);
const readline = require('node:readline');
let context, browser, expired = false, writes = 0, unrelated;
const clients = [];
async function command(args) {
  if (args.op === 'attach') {
    browser = await chromium.connectOverCDP(args.endpoint);
    clients.push(browser);
    context = browser.contexts()[0];
    await context.route('**/*', route => {
      const url = new URL(route.request().url());
      if (route.request().method() !== 'GET') writes++;
      if (expired && !url.hostname.startsWith('passport')) return route.fulfill({
        status:302,headers:{location:'https://passport2.chaoxing.com/login'},body:''});
      let html;
      if (url.hostname.startsWith('passport')) html = '<input type="password"><p>登录验证</p>';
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
    await context.pages().at(-1).evaluate(() => sessionStorage.setItem('fixture-session','stale-tab-data'));
    const active = await context.newPage();
    await active.goto('https://i.chaoxing.com/base');
    await active.evaluate(() => sessionStorage.setItem('fixture-session','synthetic-session-data'));
    unrelated = await chromium.launchPersistentContext(process.argv[4],{executablePath:process.argv[3],headless:true});
    await unrelated.pages()[0].setContent('<p>unrelated browser</p>');
    return {seeded:true};
  }
  if (args.op === 'evidence') {
    const page = context.pages().at(-1);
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
  if (args.op === 'update_storage') {
    await context.pages().at(-1).evaluate(() => sessionStorage.setItem('fixture-session','updated-session-data'));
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
