'use strict';
// Real cookie/Chrome-process acceptance in temporary profiles; no school login.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {spawn} = require('node:child_process');
const {chromium} = require(process.argv[2]);
const sharedProfile = process.argv[4];
const bridgePath = require.resolve('../../services/chaoxing-browser/bridge.cjs');
async function request(endpoint,role,operation) {
  return new Promise((resolve,reject) => {
    const child = spawn(process.execPath,[bridgePath,process.argv[2]],{stdio:['pipe','pipe','pipe']});
    let out='',err='';
    child.stdout.on('data',b => out+=b);child.stderr.on('data',b => err+=b);
    child.on('error',reject);
    child.on('close',code => code === 0 ? resolve(JSON.parse(out).result) : reject(new Error(err || out)));
    child.stdin.end(JSON.stringify({endpoint,role,operation,args:{}}));
  });
}
(async () => {
  const options = {executablePath:process.argv[3],headless:true,
    args:['--remote-debugging-port=0','--remote-debugging-address=127.0.0.1']};
  const shared = await chromium.launchPersistentContext(sharedProfile,options);
  const unrelated = await chromium.launchPersistentContext(sharedProfile+'-unrelated',options);
  let restored;
  try {
    await shared.route('**/*',route => route.fulfill({contentType:'text/html',body:'<p>Account fixture</p>'}));
    await shared.addCookies([{name:'_uid',value:'one-synthetic-account',domain:'.chaoxing.com',path:'/',secure:true,expires:Date.now()/1000+3600}]);
    const page = await shared.newPage();
    await page.goto('https://i.chaoxing.com/base');
    const port = fs.readFileSync(sharedProfile+'/DevToolsActivePort','utf8').split(/\r?\n/)[0];
    const endpoint = 'http://127.0.0.1:'+port;
    const teacher = await request(endpoint,'teacher','inspect');
    const student = await request(endpoint,'student','inspect');
    assert.ok(teacher.session);
    assert.equal(teacher.session,student.session);
    const status = await request(endpoint,'teacher','account_status');
    assert.equal(status.login_state,'session_present');
    const unrelatedPage = await unrelated.newPage();
    await unrelatedPage.setContent('<p>Keep this browser open</p>');
    await request(endpoint,'student','close_shared_browser');
    await new Promise(resolve => setTimeout(resolve,200));
    assert.equal(page.isClosed(),true);
    assert.equal(await unrelatedPage.textContent('p'),'Keep this browser open');
    // Only for this synthetic fixture, reopen the retained profile to check that
    // logout cleared cookies. Product code never automatically reuses it.
    restored = await chromium.launchPersistentContext(sharedProfile,options);
    assert.equal((await restored.cookies()).filter(c => c.name==='_uid').length,0);
    console.log(JSON.stringify({both_roles_same_session:true,shared_browser_closed:true,
      unrelated_browser_preserved:true,cookies_cleared:true}));
  } finally {
    if (restored) await restored.close();
    await shared.close().catch(()=>{});
    await unrelated.close();
  }
})().catch(error => {console.error(error.stack);process.exitCode=1;});
