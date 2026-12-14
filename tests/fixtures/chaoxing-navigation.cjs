'use strict';
// Synthetic authenticated pages; every request is intercepted, no school account.
const assert = require('node:assert/strict');
const {chromium} = require(process.argv[2]);
const bridge = require('../../services/chaoxing-browser/bridge.cjs');
(async () => {
  const context = await chromium.launchPersistentContext(process.argv[4], {
    executablePath:process.argv[3],headless:true});
  let posts = 0;
  let loggedIn = true;
  try {
    await context.addCookies([{name:'_uid',value:'synthetic',domain:'.chaoxing.com',path:'/',secure:true}]);
    await context.route('**/*', route => {
      if (route.request().method() !== 'GET') posts++;
      const url = new URL(route.request().url());
      if (!loggedIn && url.hostname === 'i.chaoxing.com') return route.fulfill({
        status:302,headers:{location:'https://passport2.chaoxing.com/login'},body:''});
      let html = '';
      if (url.hostname.startsWith('passport')) html = '<input type="password"><button>登录</button>';
      else if (url.pathname === '/base') html = `
        <a href="#" onclick="document.body.dataset.clicked='yes';setTimeout(()=>document.querySelector('iframe').src='https://mooc1.chaoxing.com/visit/course-list',120);return false">课程</a>
        <p>个人空间首页：t=course 参数不会自动进入课程列表</p><iframe style="width:100%;height:400px"></iframe>`;
      else if (url.pathname === '/visit/course-list') html = '<a href="https://mooc1.chaoxing.com/visit/stucoursemiddle?courseid=fixture">Fixture course</a>';
      else if (url.pathname === '/visit/stucoursemiddle') html = `<p>Course redirect in progress</p><script>setTimeout(()=>location.href='/mooc2-ans/mycourse/stu',120)</script>`;
      else if (url.pathname === '/mooc2-ans/mycourse/stu') html = `
        <h1>Fixture course</h1><div onclick="setTimeout(()=>document.querySelector('iframe').src='/mooc2/work/list',100)">作业 (2)<span style="display:none">作业</span></div>
        <iframe style="width:100%;height:400px"></iframe>`;
      else if (url.pathname === '/mooc2/work/list') html = '<h2>作业名称</h2><a href="/mooc2/work/view?workId=fixture">Fixture assignment</a><p>待做</p>';
      else if (url.pathname === '/mycourse/ambiguous') html = '<div onclick="window.clicked=true">作业</div><div onclick="window.clicked=true">作业</div>';
      else if (url.pathname === '/mycourse/no-menu') html = '<p>Unsupported course navigation</p>';
      else html = '<p>Empty read page</p>';
      return route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><html><body>' + html + '</body></html>'});
    });
    const page = await context.newPage();
    await page.goto('https://i.chaoxing.com/base?t=course&folder=0');
    assert.equal(await bridge.readViewReady(page,'courses'),false);
    await bridge.browse(page,'student',{view:'courses'});
    assert.equal(await page.locator('body').getAttribute('data-clicked'),'yes');
    let snap = await bridge.inspect(page,context,'student');
    const course = snap.frames.flatMap(f => f.links).find(l => l.label === 'Fixture course');
    assert.ok(course);
    await bridge.browse(page,'student',{url:course.url,view:'assignments'});
    assert.equal(await bridge.readViewReady(page,'assignments'),true);
    snap = await bridge.inspect(page,context,'student');
    assert.ok(snap.frames.some(f => f.text.includes('Fixture assignment')));
    // Deterministic reproduction of a real Playwright navigation race.
    const frame = page.frames().find(f => f.url().includes('/mooc2/work/list'));
    const evaluate = frame.evaluate.bind(frame);
    let calls = 0;
    frame.evaluate = async (...args) => {
      if (calls++ === 0) throw new Error('Execution context was destroyed, most likely because of a navigation.');
      return evaluate(...args);
    };
    snap = await bridge.inspect(page,context,'student');
    assert.ok(calls > 1);
    assert.ok(snap.frames.some(f => f.text.includes('Fixture assignment')));
    frame.evaluate = evaluate;
    await assert.rejects(bridge.browse(page,'student',{url:'https://mooc1.chaoxing.com/mycourse/no-menu',view:'assignments'}),
      e => e.code === 'NAVIGATION_NOT_FOUND');
    await assert.rejects(bridge.browse(page,'student',{url:'https://mooc1.chaoxing.com/mycourse/ambiguous',view:'assignments'}),
      e => e.code === 'NAVIGATION_AMBIGUOUS');
    assert.equal(await page.evaluate(() => window.clicked),undefined);
    await page.goto('https://passport2.chaoxing.com/login');
    await assert.rejects(bridge.inspect(page,context,'student'),e => e.code === 'LOGIN_REQUIRED');
    loggedIn = false;
    await assert.rejects(bridge.browse(page,'student',{view:'courses'}),e => e.code === 'LOGIN_REQUIRED');
    assert.equal(posts,0);
    console.log(JSON.stringify({ok:true,course_menu_clicked:true,assignment_div_navigation:true,
      transient_frame_recovered:true,ambiguous_navigation_refused:true,login_classified:true,writes:posts}));
  } finally { await context.close(); }
})().catch(error => {console.error(error.stack);process.exitCode=1;});
