'use strict';
// Real Chromium DOM/native-event exercise, entirely intercepted; never contacts Chaoxing.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {spawn} = require('node:child_process');
const {chromium} = require(process.argv[2]);
const bridge = require('../../services/chaoxing-browser/bridge.cjs');
(async () => {
  const context = await chromium.launchPersistentContext(process.argv[4],{
    executablePath:process.argv[3],headless:true,args:['--remote-debugging-port=0','--remote-debugging-address=127.0.0.1']});
  try {
    await context.addCookies([{name:'_uid',value:'offline-user',domain:'.chaoxing.com',path:'/',secure:true}]);
    let saved = '0', answer = '', terminal = '', writes = 0, mode = 'teacher';
    await context.route('**/*', async route => {
      const request = route.request(), url = new URL(request.url());
      if (url.pathname === '/fixture/write') {
        const data = request.postDataJSON();writes++;
        if (data.score !== undefined) saved = data.score;
        if (data.answer !== undefined) answer = data.answer;
        terminal = data.status || '';
        return route.fulfill({contentType:'application/json',body:'{}'});
      }
      const form = mode === 'teacher' ? `<label>评分<input name="score" max="100" value="${saved}"></label>
        <label>评语<textarea name="comment"></textarea></label>
        <button onclick="persist('')">保存评分</button><button onclick="persist('已退回')">退回重做</button>` :
        `<div class="questionLi"><h3 class="mark_name">简答题：说明幂等</h3><textarea id="answer">${answer}</textarea></div>
         <button onclick="persist('')">暂时保存</button><button onclick="persist('已提交')">提交作业</button>`;
      return route.fulfill({contentType:'text/html; charset=utf-8',body:`<!doctype html><html><body>
        <h1>测试课程 作业一 学生甲</h1><p>${terminal}</p>
        ${url.searchParams.has('frame') ? form : '<iframe style="width:100%;height:500px" src="/mooc2/work/view?frame=1"></iframe>'}
        <a href="https://example.org/">external</a><a href="/work/delete?id=1">delete</a>
        <script>async function persist(status){if(status && !confirm(status==='已退回'?'确定退回重做？':'确定提交作业？'))return;
          await fetch('/fixture/write',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
            score:document.querySelector('[name=score]')?.value,answer:document.querySelector('#answer')?.value,status})});}</script>
        </body></html>`});
    });
    const page = await context.newPage();
    const url = 'https://mooc1.chaoxing.com/mooc2/work/view?workId=fixture';
    await page.goto(url);
    const first = await bridge.inspect(page,context,'teacher');
    assert.ok(first.session);
    assert.equal(first.frames[0].links.length,0);
    const port = fs.readFileSync(process.argv[4] + '/DevToolsActivePort','utf8').split(/\r?\n/)[0];
    const childResult = await new Promise((resolve,reject) => {
      const child = spawn(process.execPath,[require.resolve('../../services/chaoxing-browser/bridge.cjs'),process.argv[2]],{stdio:['pipe','pipe','pipe']});
      let out = '',err = '';child.stdout.on('data',b => out += b);child.stderr.on('data',b => err += b);
      child.on('error',reject);child.on('close',code => code === 0 ? resolve(JSON.parse(out)) : reject(new Error(err || out)));
      child.stdin.end(JSON.stringify({endpoint:'http://127.0.0.1:' + port,role:'teacher',operation:'inspect',args:{}}));
    });
    assert.equal(childResult.ok,true);
    assert.equal(childResult.result.session,first.session);
    assert.equal(await page.title(),''); // Child disconnect must not close the browser.
    const score = first.frames.flatMap(f => f.controls).find(c => c.purpose === 'score');
    const makePlan = (snap,kind,changes) => ({...snap,kind,context:{course:'测试课程',assignment:'作业一',student:'学生甲'},
      action:snap.frames.flatMap(f => f.actions).find(a => a.kind === kind),changes,
      expected:changes.map(c => ({control_id:c.control_id,after:c.value}))});
    let plan = makePlan(first,'grade',[{control_id:score.key,value:'88'}]);
    assert.equal((await bridge.execute(page,context,'teacher',plan)).verified,true);
    assert.equal(writes,1);assert.equal(saved,'88');
    await assert.rejects(bridge.execute(page,context,'teacher',plan),/Stale/);
    assert.equal(writes,1);
    const next = await bridge.inspect(page,context,'teacher');
    plan = makePlan(next,'return',[]);
    assert.equal((await bridge.execute(page,context,'teacher',plan)).verified,true);
    assert.equal(writes,2);
    mode = 'student';terminal = '';await page.reload();
    let snap = await bridge.inspect(page,context,'student');
    assert.equal(snap.frames.reduce((n,f) => n + f.questions.count,0),1);
    let field = snap.frames.flatMap(f => f.controls).find(c => c.writable);
    plan = makePlan(snap,'draft',[{control_id:field.key,value:'稳定操作键与结果缓存'}]);
    assert.equal((await bridge.execute(page,context,'student',plan)).verified,true);
    assert.equal(answer,'稳定操作键与结果缓存');
    snap = await bridge.inspect(page,context,'student');
    plan = makePlan(snap,'submit',[]);
    assert.equal((await bridge.execute(page,context,'student',plan)).verified,true);
    assert.equal(writes,4);
    assert.equal(bridge.allowed('https://chaoxing.com.evil.test'),false);
    assert.equal(bridge.readURL('https://mooc1.chaoxing.com/work/markscore'),false);
    process.stdout.write(JSON.stringify({ok:true,native_writes:writes,scope:'offline Chromium fixture only'}));
  } finally { await context.close(); }
})().catch(e => {console.error(e.stack);process.exitCode=1;});
