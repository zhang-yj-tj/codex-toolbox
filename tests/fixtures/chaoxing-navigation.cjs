'use strict';
// Synthetic authenticated pages; every request is intercepted, no school account.
const assert = require('node:assert/strict');
const {chromium} = require(process.argv[2]);
const bridge = require('../../services/chaoxing-browser/bridge.cjs');
// A real loopback HTTP response exercises Chromium's network loader rather
// than Playwright's synthetic route.fulfill path, which can mask ignored CSP.
async function checkResponseReplay(context) {
  const hits=[];
  const server=require('node:http').createServer((req,res)=>{
    hits.push([req.method,req.url]);
    if (req.url==='/nested/js/redirect.js') {
      res.writeHead(302,{'Content-Type':'application/javascript',location:'/mutating-endpoint'});
      return res.end();
    }
    if (req.url==='/nested/js/read.js') {
      res.setHeader('Content-Type','application/javascript; charset=utf-8');
      return res.end('window.rendered=true;');
    }
    res.setHeader('Content-Type','text/html; charset=utf-8');
    res.setHeader('Set-Cookie',['syntheticA=1; HttpOnly','syntheticB=2']);
    res.setHeader('CoNtEnT-SeCuRiTy-PoLiCy',["default-src 'self' 'unsafe-inline'","base-uri 'none'"]);
    const bytes=Buffer.from('<h1>模拟</h1><script>document.querySelector("h1").textContent+=":"+window.origin;window.origin="spoof";</script>');
    const gzip=req.url==='/gzip';
    const data=gzip ? require('node:zlib').gzipSync(bytes) : bytes;
    if (gzip) res.setHeader('Content-Encoding','gzip');
    res.setHeader('Content-Length',data.length);
    res.end(data);
  });
  await new Promise((resolve,reject)=>server.once('error',reject).listen(0,'127.0.0.1',resolve));
  const local='http://127.0.0.1:'+server.address().port;
  const tab=await context.newPage();
  try {
    const cdp=await context.newCDPSession(tab);
    await cdp.send('Network.enable');
    await cdp.send('Network.setCacheDisabled',{cacheDisabled:true});
    await tab.route('**/*',r=>r.request().isNavigationRequest() && [local+'/plain',local+'/gzip'].includes(r.request().url()) ?
      r.continue() : r.abort());
    const policy="sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'";
    const seen=[];
    let cookieSeen=0;
    cdp.on('Network.responseReceivedExtraInfo',event=>{
      if (Object.keys(event.headers).some(name=>/^set-cookie2?$/i.test(name))) cookieSeen++;
    });
    cdp.on('Fetch.requestPaused',async event=>{
      if (event.resourceType!=='Document') return cdp.send('Fetch.failRequest',{requestId:event.requestId,errorReason:'BlockedByClient'}).catch(()=>{});
      const body=await cdp.send('Fetch.getResponseBody',{requestId:event.requestId});
      const replay=bridge.reviewReplay(event.requestId,event.responseHeaders,body,policy);
      seen.push({replayed:replay.responseHeaders.some(h=>/^(?:set-cookie|content-length|content-encoding|transfer-encoding)$/i.test(h.name))});
      await cdp.send('Fetch.fulfillRequest',replay);
    });
    await cdp.send('Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Response'}]});
    for (const path of ['/plain','/gzip']) {
      const response=await tab.goto(local+path,{waitUntil:'domcontentloaded'});
      const policies=await response.headerValues('content-security-policy');
      assert.deepEqual(policies.flatMap(entry=>entry.split(/\r?\n/)),["default-src 'self' 'unsafe-inline'","base-uri 'none'",policy]);
      assert.equal(await tab.locator('h1').innerText(),'模拟:null');
      const {frame}= (await cdp.send('Page.getFrameTree')).frameTree;
      const {executionContextId}=await cdp.send('Page.createIsolatedWorld',{frameId:frame.id});
      const {result}=await cdp.send('Runtime.evaluate',{contextId:executionContextId,expression:'window.origin'});
      assert.equal(result.value,'null');
    }
    assert.deepEqual(hits,[['GET','/plain'],['GET','/gzip']]);
    assert.deepEqual(seen,Array(2).fill({replayed:false}));
    assert.equal(cookieSeen,2);
    // The network loader must see a real 302 once, and never its target.
    await cdp.send('Fetch.disable');
    await tab.unroute('**/*');
    const allowedPaths=[local+'/nested/js/read.js',local+'/nested/js/redirect.js'];
    await tab.route('**/*',route=>route.request().method()==='GET' && allowedPaths.includes(route.request().url()) ?
      route.continue() : route.abort());
    cdp.removeAllListeners('Fetch.requestPaused');
    const accepted=[];
    cdp.on('Fetch.requestPaused',async event=>{
      const permit=bridge.reviewAssetResponse('script',event.request,event.responseStatusCode,event.responseHeaders||[]);
      accepted.push(permit);
      if (!permit) return cdp.send('Fetch.failRequest',{requestId:event.requestId,errorReason:'BlockedByClient'}).catch(()=>{});
      await cdp.send('Fetch.continueRequest',{requestId:event.requestId});
    });
    await cdp.send('Fetch.enable',{patterns:[{urlPattern:local+'/nested/*',requestStage:'Response'}]});
    await tab.goto(allowedPaths[0]);
    await assert.rejects(tab.goto(allowedPaths[1]));
    assert.deepEqual(accepted,[true,false]);
    assert.deepEqual(hits.slice(2),[['GET','/nested/js/read.js'],['GET','/nested/js/redirect.js']]);
  } finally {
    await tab.close();
    server.close();
  }
}

(async () => {
  const context = await chromium.launchPersistentContext(process.argv[4], {
    executablePath:process.argv[3],headless:true});
  let posts = 0;
  let loggedIn = true;
  const task = '/mooc-ans/mooc2/work/task?courseId=1&classId=2&cpi=3&workId=4&answerId=0&enc='+'a'.repeat(32);
  const list = '/mooc2/work/list?courseId=1&classId=2&cpi=3';
  const decoys = label => `
    <ul><li data="${task}" onclick="window.wrong=true"><span role="tab">${label}</span></li></ul>
    <div class="chapter_item" onclick="window.wrong=true"><span onclick="window.wrong=true">${label}</span></div>
    <a href="https://mooc1.chaoxing.com${task}" onclick="window.wrong=true">${label}</a>
    <form id="danger" method="post" action="/submit">
      <button onclick="window.wrong=true"><span role="link">${label}</span></button>
    </form>
    <button form="danger" type="submit" onclick="window.wrong=true">${label}</button>`;
  try {
    // Chrome is running but has no managed Chaoxing tab. The blank/unrelated
    // tab must survive and cannot stand in for the requested native page.
    const unrelated = context.pages()[0] || await context.newPage();
    const request = (operation,args={},browser_mode='background') => ({role:'student',operation,args,browser_mode});
    const count = context.pages().length;
    await context.addCookies([{name:'_uid',value:'unrelated',domain:'.fixture.invalid',path:'/',secure:true}]);
    await assert.rejects(bridge.navigationPage(context,[],request('browse',{view:'courses'})),e=>e.code==='LOGIN_REQUIRED');
    assert.equal(context.pages().length,count);
    await context.addCookies([{name:'_uid',value:'synthetic',domain:'.chaoxing.com',path:'/',secure:true}]);
    await context.route('**/*', route => {
      if (route.request().method() !== 'GET') posts++;
      const url = new URL(route.request().url());
      if (!loggedIn && url.hostname === 'i.chaoxing.com') return route.fulfill({
        contentType:'text/html',body:'<script>setTimeout(()=>location.replace("https://passport2.chaoxing.com/login"),80)</script>'});
      if (url.pathname === '/mycourse/http-error') return route.fulfill({status:404,body:'fixture missing page'});
      let html = '';
      if (url.hostname.startsWith('passport')) html = '<input type="password"><button>登录</button>';
      else if (url.pathname === '/base' && url.search === '?teacher') html =
        '<iframe src="https://mooc1.chaoxing.com/visit/interaction"></iframe>';
      else if (url.pathname === '/visit/interaction') html = `
        <ul><li>我学的课</li><li aria-controls="list"><span>我教的课</span></li><li>添加课程</li></ul>
        <span hidden>我教的课</span><form method="post"><button>我教的课</button></form>
        <a href="/save">我教的课</a>
        <p id="list">Fixture enrollment</p>
        <script>document.querySelector('ul').addEventListener('click', event => {
          if (event.target.innerText !== '我教的课' || window.noSwitch) return;
          event.target.parentElement.setAttribute('aria-selected','true');
          const list = document.querySelector('p');
          list.innerText='加载中';
          setTimeout(()=>list.innerHTML=window.empty ? '暂无课程' :
            '<a href="/mycourse/teachercourse?courseId=1">Fixture teaching</a>',350);
        });</script>`;
      else if (url.pathname === '/base') html = `
        <a href="#" onclick="document.body.dataset.clicked='yes';setTimeout(()=>document.querySelector('iframe').src='https://mooc1.chaoxing.com/visit/course-list',120);return false">课程</a>
        <p>个人空间首页：t=course 参数不会自动进入课程列表</p><iframe src="/res/pc/curriculum/schedule.html" style="width:100%;height:400px"></iframe>`;
      else if (url.pathname === '/res/pc/curriculum/schedule.html') html = '<p>课表</p>';
      else if (url.pathname === '/mooc2/work/list' && url.searchParams.has('classId')) html = `
        <a href="${task.replace('courseId=1','courseId=99')}">错课原生链接</a>
        <a href="${task.replace('classId=2','classId=99')}">错班原生链接</a>
        <a href="https://mooc1.xuexitong.com${task}">跨域原生链接</a>
        <a href="${task}">无行绑定的详情</a>
        <ul><li data="${task}" onclick="goTask(this);"><div class="right-content"><p class="overHidden2">练习</p><p>待做</p></div></li>
        <li data="${task}" onclick="goTask(this);submit()">不可执行</li>
        <li data="${task.replace('courseId=1','courseId=99')}" onclick="goTask(this)">错课</li>
        <li data="${task}" onclick="goTask(this)" hidden>隐藏</li>
        <li data="https://mooc1.xuexitong.com${task}" onclick="goTask(this)">跨域</li>
        <li data="${task}&amp;action=save" onclick="goTask(this)">写入</li></ul>
        <script>function goTask(){fetch('/submit',{method:'POST'})}</script>`;
      else if (url.pathname === '/mooc2-ans/mycourse/studentcourse') html = `
        <div class="chapter_item" title="第一节" onclick="toOld('1', '4', '2',0)">打开</div>
        <div class="chapter_item" onclick="toOld('1', '5', '3',0)">错班</div>
        <div class="chapter_item" onclick="toOld('1', '6', '2',0);submit()">不可执行</div>
        <script>window.ServerHost={mooc1Domain:'https://mooc1.chaoxing.com'};
        function toOld(courseid,knowledgeId,clazzid,hidetype){
          var enc="${'b'.repeat(32)}";var cpi=3;var fanyaVersion=0;
          var referUrl="/mycourse/studentstudy?chapterId="+knowledgeId;
          fetch('/submit',{method:'POST'});
        }</script>`;
      else if (url.pathname === '/mooc2-ans/mycourse/stu' && url.search === '?fixture') html = `
        ${decoys('章节')}
        <div onclick="setTimeout(()=>document.querySelector('iframe').src='/mooc2-ans/mycourse/studentcourse?courseid=1&clazzid=2&cpi=3',140)">章节</div>
        <iframe></iframe>`;
      else if (url.pathname === '/mooc-ans/mooc2/work/task' || url.pathname === '/mycourse/studentstudy') html = '<p>详情</p>';
      else if (['/visit/course-list','/visit/courses/list'].includes(url.pathname)) html = '<a href="https://mooc1.chaoxing.com/visit/stucoursemiddle?courseid=fixture">Fixture course</a>';
      else if (url.pathname === '/visit/stucoursemiddle') html = `<p>Course redirect in progress</p><script>setTimeout(()=>location.href='/mooc2-ans/mycourse/stu',120)</script>`;
      else if (url.pathname === '/mooc2-ans/mycourse/stu') html = `
        ${decoys('作业')}
        <h1>Fixture course</h1><div onclick="setTimeout(()=>document.querySelector('iframe').src='/mooc2/work/list',100)">作业 (2)<span style="display:none">作业</span></div>
        <iframe style="width:100%;height:400px"></iframe>`;
      else if (url.pathname === '/mooc2/work/list') html = '<h2>作业名称</h2><a href="/mooc2/work/view?workId=fixture">Fixture assignment</a><p>待做</p>';
      else if (url.pathname === '/mycourse/ambiguous') html = '<div onclick="window.clicked=true">作业</div><div onclick="window.clicked=true">作业</div>';
      else if (url.pathname === '/mycourse/no-menu') html = '<p>Unsupported course navigation</p>';
      else html = '<p>Empty read page</p>';
      return route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><html><body>' + html + '</body></html>'});
    });
    for (const [operation,args,mode,code] of [
      ['inspect',{},'background','PAGE_REQUIRED'],
      ['browse',{view:'assignments'},'background','PAGE_REQUIRED'],
      ['browse',{view:'classes'},'background','UNSUPPORTED_VIEW'],
      ['browse',{view:'taught_courses'},'background','UNSUPPORTED_VIEW'],
      ['browse',{view:'toString'},'background','UNSUPPORTED_VIEW'],
      ['browse',{url:'https://mooc1.chaoxing.com/visit/courses/list/delete'},'background','UNSUPPORTED_URL'],
      ['browse',{url:'https://fixture.invalid/mycourse/studentcourse'},'background','UNSUPPORTED_URL'],
      ['browse',{url:'https://mooc1.chaoxing.com/visit/courses/list',view:'classes'},'background','UNSUPPORTED_VIEW'],
      ['browse',{view:'courses',page_id:'closed-tab-fixture'},'background','PAGE_NOT_FOUND'],
      ['browse',{view:'courses',page_id:''},'background','PAGE_NOT_FOUND'],
      ['browse',{view:'courses'},'visible','PAGE_REQUIRED'],
      ['execute',{},'background','PAGE_REQUIRED']
    ]) await assert.rejects(bridge.navigationPage(context,[],request(operation,args,mode)),e=>e.code===code);
    assert.equal(context.pages().length,count);
    const publicURL = 'https://mooc1-2.chaoxing.com/visit/courses/list';
    const publicPage = await bridge.navigationPage(context,[],request('browse',{url:publicURL}));
    await bridge.browse(publicPage,'student',{url:publicURL});
    assert.equal(await bridge.readViewReady(publicPage,'courses'),true);
    assert.equal(context.pages().length,count+1);
    await publicPage.close();
    {
      // An explicit course read must neither reuse the selected tab nor fail when
      // several other conversations have their own managed tabs open.
      const ownedA=await context.newPage(), ownedB=await context.newPage();
      await ownedA.goto('https://mooc1.chaoxing.com/mycourse/teacher-fixture');
      await ownedB.goto('https://mooc1.chaoxing.com/mycourse/no-menu');
      const preserved=[ownedA.url(),ownedB.url()];
      const course='https://mooc1.xuexitong.com/course/isNewCourse?courseId=100&edit=true&v=2&cpi=345&pageHeader=-1&single=0';
      const fresh={url:course,new_page:true};
      const open=(args,role='teacher',browser_mode='background',operation='browse')=>
        bridge.navigationPage(context,[ownedA,ownedB],{role,browser_mode,operation,args});
      await assert.rejects(open(fresh),e=>e.code==='LOGIN_REQUIRED');
      await context.addCookies([{name:'_uid',value:'fixture-only',domain:'.xuexitong.com',path:'/',secure:true}]);
      const portal='https://i.xuexitong.com/base?t=course&folder=0';
      const isolated={new_page:true,url:portal};
      for (const url of [portal+'&save=1',portal+'&folder=0',portal.replace('folder=0','folder=1'),
          portal.replace('https:','http:'),portal.replace('i.','i.fake.'),portal+'#submit',
          portal.replace('/base','/base/logout'),portal.replace('i.','mooc1.'),portal.replace('i.','user:pass@i.')]) {
        await assert.rejects(open({...isolated,url}),e=>e.code==='UNSUPPORTED_URL');
      }
      await assert.rejects(open(isolated,'student'),e=>e.code==='UNSUPPORTED_URL');
      await assert.rejects(open(isolated,'teacher','visible'),e=>e.code==='PAGE_REQUIRED');
      await assert.rejects(open({...isolated,page_id:'otherTab'}),e=>e.code==='UNSUPPORTED_URL');
      await assert.rejects(open({...isolated,view:'taught_courses'}),e=>e.code==='UNSUPPORTED_URL');
      assert.equal(context.pages().length,count+2);
      let portalPage='<iframe src="https://mooc1.xuexitong.com/visit/interaction"></iframe>';
      await context.route('https://i.xuexitong.com/base?*',route=>route.fulfill({contentType:'text/html; charset=utf-8',body:portalPage}));
      for (const family of ['xuexitong.com','chaoxing.com']) {
        const launch={...isolated,url:portal.replace('xuexitong.com',family)};
        if (family==='chaoxing.com') {
          await context.route('https://i.chaoxing.com/base?t=course&folder=0',route=>route.fulfill({contentType:'text/html; charset=utf-8',
            body:'<a href="#" onclick="document.querySelector(\x27iframe\x27).src=\x27https://mooc1.chaoxing.com/visit/interaction\x27;return false">课程</a><iframe></iframe>'}),{times:1});
        }
        const independent=await open(launch);
        const result=await bridge.browse(independent,'teacher',launch,'background');
        assert.equal(result.url,launch.url);
        assert.ok(result.page_id);
        assert.ok(result.frames.some(f=>f.text.includes('我学的课') && f.text.includes('我教的课')));
        const selected=await bridge.navigationPage(context,[ownedA,ownedB,independent],request('inspect',{page_id:result.page_id}));
        assert.equal(selected,independent);
        assert.equal(await bridge.browse(selected,'teacher',{view:'taught_courses',page_id:result.page_id},'background'),true);
        assert.match((await bridge.inspect(selected,context,'teacher')).frames[1].text,/Fixture teaching/);
        assert.deepEqual([ownedA.url(),ownedB.url()],preserved);
        await selected.close();
      }
      for (const url of ['https://i.chaoxing.com/base','https://i.xuexitong.com/base?save=1',
          'https://mooc1.xuexitong.com/mooc-ans/mycourse/teachercourse']) {
        portalPage='<script>location.replace('+JSON.stringify(url)+')</script>';
        const blocked=await open(isolated);
        await assert.rejects(bridge.browse(blocked,'teacher',isolated,'background'),e=>e.code==='COURSE_REDIRECT_REFUSED');
        await blocked.close();
      }
      assert.equal(posts,0);
      assert.deepEqual([ownedA.url(),ownedB.url()],preserved);
      for (const url of [course+'&save=1',course+'&next=https://outside.invalid',course+'&courseId=100',
          course.replace('/isNewCourse','/isNewCourse/delete'),course.replace('/course/isNewCourse','/work/publish'),
          course.replace('edit=true','edit=save'),course.replace('cpi=345','cpi=abc'),course.replace('mooc1.','passport2.'),
          course.replace('https:','http:'),course.replace('mooc1.','name:pass@mooc1.'),course+'#submit',
          course.replace('xuexitong.com','xuexitong.com.invalid')]) {
        await assert.rejects(open({...fresh,url}),e=>e.code==='UNSUPPORTED_URL');
      }
      for (const extra of [{page_id:'existingTab'},{view:'assignments'},{changes:[]},{new_page:false},{new_page:1},
                            {class_name:'other'},{operation_id:'grade'},{method:'POST'}]) {
        await assert.rejects(open({...fresh,...extra}),e=>e.code==='UNSUPPORTED_URL');
      }
      await assert.rejects(open(fresh,'teacher','visible'),e=>e.code==='PAGE_REQUIRED');
      await assert.rejects(open(fresh,'teacher','background','inspect'),e=>e.code==='PAGE_REQUIRED');
      await assert.rejects(open(fresh,'guest'),e=>e.code==='UNSUPPORTED_URL');
      assert.equal(context.pages().length,count+2);
      const landing='https://mooc2-ans.xuexitong.com/mooc2-ans/mycourse/tch?courseid=100&clazzid=123456789&cpi=345&enc='+
        'd'.repeat(32)+'&t=1000000000000&pageHeader=-1&v=2&hideHead=0&perspectiveType=';
      let destination=landing;
      let outsideHits=0;
      await context.route('https://mooc1.xuexitong.com/course/isNewCourse?*',route=>route.fulfill({contentType:'text/html; charset=utf-8',
        body:'<script>location.replace('+JSON.stringify(destination)+')</script>'}));
      await context.route('https://mooc2-ans.xuexitong.com/mooc2-ans/mycourse/tch?*',route=>route.fulfill({contentType:'text/html; charset=utf-8',
        body:'<h1>测试课程</h1><p>Python 2班</p><nav>章节 作业</nav><script>fetch("/submit",{method:"POST"})</script>'}));
      await context.route('https://outside.invalid/**',route=>{outsideHits++;return route.abort();});
      const tab=await open(fresh);
      const snapshot=await bridge.browse(tab,'teacher',fresh,'background');
      assert.equal(snapshot.url,landing);
      assert.match(snapshot.frames[0].text,/测试课程.*Python 2班/);
      assert.ok(snapshot.page_id);
      assert.equal(await bridge.navigationPage(context,[ownedA,ownedB,tab],request('inspect',{page_id:snapshot.page_id})),tab);
      assert.deepEqual([ownedA.url(),ownedB.url()],preserved);
      await tab.close();
      const native={url:landing,new_page:true};
      for (const url of [landing+'&submit=1',landing+'&courseid=100',landing.replace('hideHead=0','hideHead=1'),
          landing.replace('perspectiveType=','perspectiveType=1'),landing.replace('enc=dd','enc=zz'),
          landing.replace('/tch?','/tch/save?'),landing.replace('mooc2-ans.','other.'),landing.replace('courseid=100','courseid=x'),
          landing.replace('clazzid=123456789','clazzid='),landing.replace('t=1000000000000','t=1')]) {
        await assert.rejects(open({...native,url}),e=>e.code==='UNSUPPORTED_URL');
      }
      await assert.rejects(open(native,'student'),e=>e.code==='UNSUPPORTED_URL');
      const direct=await open(native);
      const answer=await bridge.browse(direct,'teacher',native,'background');
      assert.equal(answer.url,landing);
      assert.notEqual(answer.page_id,snapshot.page_id);
      assert.deepEqual([ownedA.url(),ownedB.url()],preserved);
      await direct.close();
      const expired={...native,url:landing.replace('courseid=100','courseid=111')};
      await context.route(expired.url,route=>route.fulfill({status:403,body:'expired'}));
      const expiredTab=await open(expired);
      await assert.rejects(bridge.browse(expiredTab,'teacher',expired,'background'),e=>e.code==='COURSE_LINK_UNCONFIRMED');
      await expiredTab.close();
      const different={...native,url:landing.replace('courseid=100','courseid=112')};
      await context.route(different.url,route=>route.fulfill({contentType:'text/html',body:'<script>location.replace('+JSON.stringify(landing)+')</script>'}));
      const redirected=await open(different);
      await assert.rejects(bridge.browse(redirected,'teacher',different,'background'),e=>e.code==='COURSE_REDIRECT_REFUSED');
      await redirected.close();
      // Diagnostic-only comparison: even the exact template remains
      // blocked. Unknown path and parameter spellings stay private.
      for(const [suffix,expectedPath,expectedKey] of [
        ['/mooc-ans/mycourse/teachercourse?courseId=100&cpi=345','EXACT','CAMEL'],
        ['/mooc-ans/mycourse/teachercourse?courseid=100&cpi=345','EXACT','LOWER'],
        ['/mooc-ans/mycourse/teachercourse?courseID=100&cpi=345','EXACT','OTHER_CASE'],
        ['/mooc-ans/mycourse/teachercourse?courseId=100&courseid=100','EXACT','DUPLICATE'],
        ['/mooc-ans/mycourse/teachercourse?courseId=100&%63ourseId=100','EXACT','DUPLICATE'],
        ['/mooc-ans/mycourse/teachercourse?privateKey=100&cpi=345','EXACT','ABSENT'],
        ['/abcdefgh/mycourse/teachercourse?courseId=100','OTHER','CAMEL'],
        ['/mooc-ans/mycourse/teachercourse/action?courseId=100','OTHER','CAMEL']]){
        destination=new URL(course).origin+suffix;
        const blocked=await open(fresh);
        await assert.rejects(bridge.browse(blocked,'teacher',fresh,'background'),e=>{
          const report=bridge.failure(e);
          assert.equal(report.code,'COURSE_REDIRECT_REFUSED');
          assert.equal(report.redirect_shape.teacherTemplate,expectedPath);
          assert.equal(report.redirect_shape.courseKey,expectedKey);
          assert.doesNotMatch(JSON.stringify(report),/privateKey|abcdefgh|courseid=|https:|\b100\b|\b345\b/i);
          return true;
        });
        await blocked.close();
      }
      // A recognized diagnostic still never authorizes the landing GET.
      const pattern='/mooc-ans/mycourse/teachercourse';
      const candidate=new URL(course).origin+pattern+'?moocId=100&edit=true&v=2&cpi=345&pageHeader=-1';
      let landed=0;
      await context.route('**/mooc-ans/mycourse/teachercourse?*',route=>{landed++;return route.abort();});
      const redirect=route=>route.fulfill({status:302,headers:{location:destination}});
      for(const [target,courseMatch,aligned,sameOrigin,serverHop] of [
        [candidate,true,true,true,true],
        [candidate,true,true,true,false],
        [candidate.replace('moocId','sameId'),false,true,true,true],
        [candidate.replace('moocId','MOOCID'),false,true,true,true],
        [candidate.replace('100','101'),false,true,true,true],
        [candidate+'&%6doocId=101',false,true,true,true],
        [candidate+'&courseId=101',false,true,true,true],
        [candidate+'&alias=100',false,true,true,true],
        [candidate.replace('edit=true','edit=no'),true,false,true,true],
        [candidate+'&pageHeader=-1',true,false,true,true],
        [candidate.replace('mooc1.','mooc2.'),true,true,false,true]]){
        destination=target;
        if(serverHop)await context.route(course,redirect,{times:1});
        const blocked=await open(fresh);
        await assert.rejects(bridge.browse(blocked,'teacher',fresh,'background'),e=>{
          const report=bridge.failure(e),shape=report.redirect_shape;
          assert.equal(report.code,'COURSE_REDIRECT_REFUSED');
          assert.equal(shape.moocCourseMatch,courseMatch);
          assert.equal(shape.directHop,serverHop);
          assert.equal(shape.sameOrigin,sameOrigin);
          assert.equal(shape.optionsAligned,aligned);
          assert.doesNotMatch(JSON.stringify(report),/sameId|moocId|https:|\b100\b|\b345\b/i);
          return true;
        });
        await blocked.close();
        assert.equal(landed,0);
      }
      // Attribute evidence is descriptive only. Reuse a loaded official script
      // without making a new request, invoking its function or opening its URL.
      const source=await context.newPage();
      const shell='https://mooc2-ans.xuexitong.com/visit/interaction';
      const counters={assets:0,entries:0,extra:0};
      const outsideScript=new URL(course).origin+'/outside.js';
      const content='<div class="active">我教的课</div><div>我学的课</div><a href="/archive">归档</a>'+
        '<ul id="panel"><li><span>教</span><a href="'+course+'">Fixture</a></li></ul>'+
        '<input type=hidden name="sampleDisplay" value="1"><script src="/fixture.js"></script>'+
        '<script src="'+outsideScript+'"></script>';
      let frameURL=shell;
      await source.route('**/*',r=>{
        if(r.request().url()===portal) return r.fulfill({contentType:'text/html',body:'<iframe src="'+frameURL+'"></iframe>'});
        if(r.request().url()===frameURL) return r.fulfill({contentType:'text/html; charset=utf-8',body:content});
        if(r.request().url()===outsideScript) return r.fulfill({contentType:'application/javascript',body:'function forged(){params.get("saveAction")}'});
        if(r.request().url()===new URL(shell).origin+'/fixture.js') {
          counters.assets++;
          return r.fulfill({contentType:'application/javascript',body:'function neverCalled(){params.get("sampleDisplay");fetch("/action?testFlag=");xhr.send(saveAction)}'});
        }
        counters.extra++;
        return r.abort();
      });
      await source.goto(portal);
      const testFrame=source.frames().find(f=>f.url()===shell);
      const examine=async(role='teacher',owners=[source])=>{
        destination=new URL(course).origin+pattern+'?moocId=100&clazzid=678&edit=true&v=2&cpi=345&pageHeader=-1&sampleDisplay=1&testFlag=1&saveAction=1&perspectiveType=0';
        await context.route(course,route=>{counters.entries++;return redirect(route);},{times:1});
        const blocked=await bridge.navigationPage(context,owners,{role,browser_mode:'background',operation:'browse',args:fresh});
        try {
          await assert.rejects(bridge.browse(blocked,role,fresh,'background'),e=>{
            const report=bridge.failure(e);
            assert.equal(report.code,'COURSE_REDIRECT_REFUSED');
            assert.doesNotMatch(JSON.stringify(report),/sampleDisplay|testFlag|saveAction|fixture.js|https:|678|345/);
            examine.result=report.redirect_shape.sourceProof;
            return true;
          });
          assert.equal(landed,0);
          return examine.result;
        } finally {await blocked.close();}
      };
      const seen=await examine();
      assert.deepEqual(seen,{frame:'UNIQUE',card:true,archive:true,selected:true,panel:false,script:true,
        slots:[['HIDDEN','TEXT','READ'],['TEXT','QUERY'],['TEXT','WRITE_NEAR','ACTION']]});
      await testFrame.locator('.active').evaluate(el=>el.setAttribute('aria-controls','panel'));
      assert.equal((await examine()).panel,true);
      await testFrame.locator('li').evaluate(el=>el.after(el.cloneNode(true)));
      assert.equal((await examine()).frame,'AMBIGUOUS');
      assert.deepEqual(counters,{entries:3,assets:1,extra:0});
      for (frameURL of [shell.replace('mooc2-ans.','other.'),shell.replace('xuexitong.com','chaoxing.com'),
          shell.replace('/interaction','/interaction/more'),shell.replace('.com/','.com:444/')]) {
        await source.goto(portal);
        assert.equal((await examine()).frame,'ABSENT');
      }
      frameURL=shell;
      await source.goto(portal);
      assert.equal((await examine('teacher',[])).frame,'ABSENT');
      assert.equal(await examine('student'),undefined);
      assert.deepEqual(counters,{entries:9,assets:3,extra:3});
      // This teacher-only probe derives the href from exactly one owned
      // portal. Merely knowing a URL or a digest does not authorize a request.
      const otherPortal=await context.newPage();
      await otherPortal.route('**/*',r=>{
        if(r.request().url()===portal)return r.fulfill({contentType:'text/html',body:'<iframe src="'+shell+'"></iframe>'});
        if(r.request().url()===shell)return r.fulfill({contentType:'text/html; charset=utf-8',body:content.replace(/<script.*?<\/script>/g,'')});
        return r.abort();
      });
      await otherPortal.goto(portal);
      assert.equal((await examine('teacher',[otherPortal,source])).frame,'AMBIGUOUS');
      const sourceId=(await bridge.inspect(source,context,'teacher')).page_id;
      const digest=require('node:crypto').createHash('sha256').update(course,'utf8').digest('hex');
      const pinned={new_page:true,page_id:sourceId,course_link_digest:digest};
      const useSource=(args=pinned,role='teacher',owners=[otherPortal,source])=>bridge.navigationPage(context,owners,
        {role,browser_mode:'background',operation:'browse',args});
      const rejected=expected=>error=>{
        const event=bridge.failure(error);
        assert.equal(event.code,'COURSE_LINK_UNCONFIRMED');
        assert.equal(event.course_stage,expected);
        assert.doesNotMatch(JSON.stringify(event),/sampleDisplay|courseId=|https:|fixture-only|345/);
        return true;
      };
      const selectedFrame=source.frames().find(f=>f.url()===shell);
      const target=selectedFrame.locator('a[href*="isNewCourse"]');
      await assert.rejects(useSource({...pinned,course_link_digest:'1'.repeat(64)}),rejected('SOURCE_DIGEST'));
      await source.locator('iframe').evaluate(el=>el.hidden=true);
      await assert.rejects(useSource(),rejected('SOURCE_FRAME_HIDDEN'));
      await source.locator('iframe').evaluate(el=>el.hidden=false);
      await target.evaluate(el=>el.style.visibility='hidden');
      await assert.rejects(useSource(),rejected('SOURCE_LINK_HIDDEN'));
      await target.evaluate(el=>{el.style.visibility='';el.setAttribute('download','')});
      await assert.rejects(useSource(),rejected('SOURCE_DOWNLOAD'));
      await target.evaluate(el=>{el.removeAttribute('download');el.setAttribute('aria-hidden','true')});
      await assert.rejects(useSource(),rejected('SOURCE_LINK_CONTEXT'));
      await target.evaluate(el=>el.removeAttribute('aria-hidden'));
      await context.clearCookies({domain:'.xuexitong.com'});
      await assert.rejects(useSource(),rejected('SOURCE_ACCOUNT'));
      await context.addCookies([{name:'_uid',value:'fixture-only',domain:'.xuexitong.com',path:'/',secure:true}]);
      const entries=counters.entries;
      for(const bad of [{...pinned,url:course},{...pinned,page_id:portal},{...pinned,view:'taught_courses'},
          {...pinned,course_link_digest:'0'.repeat(64)},{...pinned,page_id:'missingSource'}, {...pinned,new_page:false}])
        await assert.rejects(useSource(bad));
      await assert.rejects(useSource(pinned,'student'));
      await assert.rejects(useSource(pinned,'teacher',[otherPortal]));
      const prior=otherPortal.frames;
      otherPortal.frames=()=>{throw new Error('Other portal was inspected');};
      const probe=await useSource();
      await context.route(course,r=>{counters.entries++;return redirect(r);},{times:1});
      await assert.rejects(bridge.browse(probe,'teacher',pinned,'background'),e=>{
        const report=bridge.failure(e);
        assert.equal(report.code,'COURSE_REDIRECT_REFUSED');
        assert.deepEqual(report.redirect_shape.sourceProof,seen);
        assert.ok(!JSON.stringify(report).includes(digest));
        return true;
      });
      await probe.close();
      otherPortal.frames=prior;
      assert.equal(counters.entries,entries+1);
      const stale=await useSource();
      const frame=source.frames().find(f=>f.url()===shell);
      await frame.locator('li').evaluate(el=>el.after(el.cloneNode(true)));
      await assert.rejects(bridge.browse(stale,'teacher',pinned,'background'),rejected('RECHECK_DUPLICATE'));
      await stale.close();
      await assert.rejects(useSource(),rejected('SOURCE_DUPLICATE'));
      const copies=frame.locator('li'),second=copies.last();
      const restoreNodes=async()=>copies.evaluateAll(nodes=>nodes.forEach(el=>{
        el.hidden=false;el.removeAttribute('style');
        const link=el.querySelector('a');
        link.removeAttribute('style');
        link.removeAttribute('download');
        link.removeAttribute('aria-disabled');
        link.textContent='Fixture';
      }));
      const rejectCopies=async counts=>assert.rejects(useSource(),error=>{
        const report=bridge.failure(error);
        assert.equal(report.course_stage,'SOURCE_DUPLICATE');
        assert.deepEqual(report.anchor_counts,counts);
        assert.doesNotMatch(JSON.stringify(report),/https:|fixture-only|courseId=|sampleDisplay/);
        return true;
      });
      await rejectCopies(['MANY','ZERO','ZERO']);
      await copies.evaluateAll(nodes=>nodes.forEach(el=>el.hidden=true));
      await rejectCopies(['ZERO','MANY','ZERO']);
      await restoreNodes();
      await second.evaluate(el=>el.style.display='none');
      // One layout-hidden copy is ignorable only while both reads agree.
      const hiddenProbe=await useSource();
      await context.route(course,r=>{counters.entries++;return redirect(r);},{times:1});
      await assert.rejects(bridge.browse(hiddenProbe,'teacher',pinned,'background'),e=>{
        const report=bridge.failure(e);
        assert.equal(report.code,'COURSE_REDIRECT_REFUSED');
        assert.deepEqual(report.redirect_shape.sourceProof,seen);
        return true;
      });
      await hiddenProbe.close();
      await second.evaluate(el=>el.style.display='');
      await second.evaluate(el=>el.style.visibility='hidden');
      const transientProbe=await useSource();
      await second.evaluate(el=>{el.querySelector('a').innerHTML='<span style="visibility:visible">Fixture</span>';});
      await assert.rejects(bridge.browse(transientProbe,'teacher',pinned,'background'),rejected('RECHECK_DUPLICATE'));
      await transientProbe.close();
      await rejectCopies(['ONE','ZERO','ONE']);
      await restoreNodes();
      await second.evaluate(el=>el.querySelector('a').style.display='contents');
      await rejectCopies(['ONE','ZERO','ONE']);
      await restoreNodes();
      for(const attr of ['aria-disabled','download']){
        await second.evaluate((el,key)=>el.querySelector('a').setAttribute(key,'true'),attr);
        await rejectCopies(['MANY','ZERO','ZERO']);
        await restoreNodes();
      }
      await second.evaluate(el=>{const f=document.createElement('form');el.before(f);f.appendChild(el);});
      await rejectCopies(['MANY','ZERO','ZERO']);
      await second.evaluate(el=>el.closest('form').remove());
      const card=frame.locator('#panel > li');
      const initialCard=await card.innerHTML();
      const fillCard=async()=>card.evaluate((li,original)=>{
        li.innerHTML=original;
        const first=li.querySelector('a'),clone=first.cloneNode(true);
        clone.innerHTML='<span style="display:inline-block;width:12px;height:12px"></span>';
        first.before(clone);
      },initialCard);
      const deniedCard=async reason=>assert.rejects(useSource(),e=>{
        const report=bridge.failure(e);
        assert.equal(report.course_stage,'SOURCE_DUPLICATE');
        assert.equal(report.card_shape,reason);
        assert.doesNotMatch(JSON.stringify(report),/fixture-only|courseId=|sampleDisplay|https:/);
        return true;
      });
      await fillCard();
      const photo=await useSource();
      await context.route(course,r=>{counters.entries++;return redirect(r);},{times:1});
      await assert.rejects(bridge.browse(photo,'teacher',pinned,'background'),e=>{
        assert.deepEqual(bridge.failure(e).redirect_shape.sourceProof,seen);
        return true;
      });
      await photo.close();
      const pendingCard=await useSource();
      await card.evaluate(el=>el.before(el.cloneNode(true)));
      await assert.rejects(bridge.browse(pendingCard,'teacher',pinned,'background'),rejected('RECHECK_DUPLICATE'));
      await pendingCard.close();
      await deniedCard('MULTIPLE_CARDS');
      await card.last().evaluate(el=>el.remove());
      await card.evaluate(el=>el.insertAdjacentHTML('beforeend','<a href="/other">Other</a>'));
      await deniedCard('OTHER_URL');
      await fillCard();
      await card.evaluate(el=>el.querySelector('span').remove());
      await deniedCard('NO_BADGE');
      await fillCard();
      await card.evaluate(el=>el.insertAdjacentHTML('afterbegin','<em>教</em>'));
      await deniedCard('MANY_BADGES');
      await fillCard();
      for (const attr of ['aria-disabled','download','disabled']){
        await card.evaluate((el,key)=>el.querySelector('a').setAttribute(key,'true'),attr);
        await deniedCard('CONTEXT');
        await fillCard();
      }
      await card.evaluate(el=>el.querySelector('a').style.display='contents');
      await deniedCard('LAYOUT');
      await fillCard();
      await card.evaluate(el=>{
        const d=document.createElement('div');
        el.replaceWith(d);
        d.append(...el.childNodes);
      });
      const div=frame.locator('#panel > div');
      const initDiv=await div.innerHTML();
      const reset=()=>div.evaluate((el,html)=>{
        el.innerHTML=html;
        for(const a of el.querySelectorAll('a')){
          const wrap=document.createElement('div');
          a.before(wrap);wrap.appendChild(a);
        }
      },initDiv);
      const confirmedDiv=async()=>{
        const freshProbe=await useSource();
        try{
          await context.route(course,r=>{counters.entries++;return redirect(r);},{times:1});
          await assert.rejects(bridge.browse(freshProbe,'teacher',pinned,'background'),e=>{
            const report=bridge.failure(e);
            assert.equal(report.code,'COURSE_REDIRECT_REFUSED');
            assert.deepEqual(report.redirect_shape.sourceProof,seen);
            return true;
          });
          assert.equal(landed,0);
        }finally{await freshProbe.close();}
      };
      await confirmedDiv(); // Depth one.
      await reset();
      await confirmedDiv(); // Observed one-course DIV, depth two.
      // Ancillary structures are never clicked, focused, submitted or
      // assigned. Accept only inert sibling lists and plain hidden metadata.
      const extras=async html=>{
        await div.evaluate((el,raw)=>{el.innerHTML=raw;for(const a of el.querySelectorAll('a')){const wrap=document.createElement('div');a.before(wrap);wrap.append(a);}},initDiv);
        await div.evaluate((el,snippet)=>el.insertAdjacentHTML('beforeend',snippet),html);
      };
      await extras('<input type=hidden name="fixturePrivate" value="private"><ul><li>Menu</li><li><span>Info</span></li></ul>');
      await confirmedDiv();
      await extras('<ol><li><i>Item</i></li></ol><input type=hidden>');
      await confirmedDiv();
      const deniedStructure=async (html,controls,nested,menu=[])=>{
        await extras(html);
        await assert.rejects(useSource(),e=>{
          const report=bridge.failure(e);
          assert.equal(report.course_stage,'SOURCE_DUPLICATE');
          assert.deepEqual(report.card_structure,{controls,nested,...(menu.length?{menu}:{})});
          assert.doesNotMatch(JSON.stringify(report),/fixturePrivate|private|https:|courseId=|fixture-only/);
          return true;
        });
      };
      const noList=[['UL_OUTSIDE_REFUSED','ONE','ZERO'],['LI_OUTSIDE_REFUSED','ONE','ZERO']];
      let menuRequests=0;
      await context.route('**/refused-fixture-menu*',r=>{menuRequests++;return r.abort();});
      await extras('<input type="hidden"><input type="hidden"><ul><li onclick="window.menuRan=true;fetch(\'/refused-fixture-menu\',{method:\'POST\'})"><span>Info</span></li><li>Fixture</li></ul>');
      await confirmedDiv();
      assert.equal(await frame.evaluate(()=>window.menuRan),undefined);
      await extras('<ul role="menu" style="display:none"><li role="menuitem" onclick="window.menuRan=true">Info</li></ul>');
      await confirmedDiv();
      assert.equal(await frame.evaluate(()=>window.menuRan),undefined);
      assert.equal(menuRequests,0);
      await deniedStructure('<ul><li><a href="javascript:void(0)">x</a></li></ul>',[],noList,['ANCHOR','SHAPE','VISIBLE']);
      await deniedStructure('<ul><li><input type=text hidden></li></ul>',[['INPUT_CONCEALED','ONE']],noList,['CONTROLS','SHAPE','VISIBLE']);
      await deniedStructure('<form><input type=hidden></form><button>x</button><select></select><textarea></textarea>',
        [['FORM','ONE'],['HIDDEN_BOUND','ONE'],['BUTTON','ONE'],['SELECT','ONE'],['TEXTAREA','ONE']],[]);
      await deniedStructure('<input type=text><input type=hidden name="fixturePrivate" value="private"><input type=hidden onchange="void(0)">',
        [['INPUT_VISIBLE','ONE'],['HIDDEN_STATIC','ONE'],['HIDDEN_BOUND','ONE']],[]);
      await deniedStructure('<article><a href="'+course+'">same but distinct</a></article>',[],
        [['COURSE_CARD_TARGET_REFUSED','ONE','ONE']]);
      await deniedStructure('<ul><li><a href="'+course.replace('courseId=100','courseId=222')+'">Other</a></li></ul>',[],
        [['UL_OUTSIDE_REFUSED','ONE','ONE'],['LI_OUTSIDE_REFUSED','ONE','ONE']],['ANCHOR','SHAPE','VISIBLE']);
      await deniedStructure('<ul><li><a href="'+course+'">duplicate</a></li></ul>',[],
        [['UL_TARGET_REFUSED','ONE','ONE'],['LI_TARGET_REFUSED','ONE','ONE']],['ANCHOR','SHAPE','TARGET','VISIBLE']);
      await deniedStructure('<ul hidden><li onclick="void(0)" data-url="/private" data-action="private">x</li></ul>',
        [],noList,['ACTION','ANCHOR','EVENT','HIDDEN']);
      await deniedStructure('<ul><li contenteditable=true>教</li></ul>',[],noList,['BADGE','GADGET','VISIBLE']);
      await deniedStructure('<ul><li data-course-id="private">x</li></ul>',[],noList,['CROSS','VISIBLE']);
      await deniedStructure('<ul><li><button onclick="void(0)">menu</button></li></ul>',
        [['BUTTON','ONE']],noList,['CONTROLS','EVENT','SHAPE','VISIBLE']);
      await deniedStructure('<ul><li><a href="'+course+'" hidden>Hidden duplicate</a></li></ul>',[],
        [['UL_TARGET_REFUSED','ONE','ONE'],['LI_TARGET_REFUSED','ONE','ONE']],['ANCHOR','SHAPE','TARGET','VISIBLE']);
      await extras('<ul><li onclick="void(0)">Item</li></ul>');
      const modifiedMenu=await useSource();
      await div.evaluate((node,url)=>{const a=document.createElement('a');a.href=url;a.textContent='duplicate';
        node.querySelector('li').append(a)},course);
      await assert.rejects(bridge.browse(modifiedMenu,'teacher',pinned,'background'),rejected('RECHECK_DUPLICATE'));
      await modifiedMenu.close();
      assert.equal(menuRequests,0);
      await reset();
      const failsGate=async gate=>assert.rejects(useSource(),e=>{
        const result=bridge.failure(e);
        assert.equal(result.course_stage,'SOURCE_DUPLICATE');
        assert.equal(result.card_shape,'COMMON_DIV');
        assert.equal(result.card_gate,gate);
        assert.doesNotMatch(JSON.stringify(result),/courseId=|private|https:|sampleDisplay|fixture-only/);
        return true;
      });
      for(const [snippet,gate] of [['<a>Private</a>','EMPTY_ANCHOR'],['<a href="#">Private</a>','OTHER_HREF'],
          ['<input type=hidden form=foreign>','FORM_CONTROL'],['<div role="button"></div>','INTERACTIVE'],
          ['<article></article>','NESTED_CARD'],['<object></object>','EMBED']]){
        await reset();
        await div.evaluate((el,html)=>el.insertAdjacentHTML('beforeend',html),snippet);
        await failsGate(gate);
      }
      await reset();
      await div.evaluate(el=>el.querySelector('a').setAttribute('ping','/private'));
      await failsGate('ANCHOR_CONTEXT');
      await reset();
      await div.evaluate(el=>el.querySelector('a').prepend(el.querySelector('span')));
      await failsGate('BADGE_CONTEXT');
      await reset();
      await div.evaluate(el=>{const wrap=document.createElement('section');
        wrap.innerHTML='<section></section>';el.append(wrap);wrap.firstChild.append(el.querySelector('span'));});
      await failsGate('BADGE_DEPTH');
      await reset();
      await div.evaluate(el=>el.setAttribute('role','grid'));
      await failsGate('OUTER_CONTEXT');
      await div.evaluate(el=>el.removeAttribute('role'));
      await reset();
      await div.evaluate(el=>{const node=document.createElement('div');el.append(node);node.attachShadow({mode:'open'});});
      await failsGate('SHADOW');
      for(const html of ['<input type=text hidden>', '<textarea></textarea>', '<button>Fixture</button>',
          '<form></form>', '<article></article>','<a href="/different">Another</a>',
          '<div><span>教</span></div>']){
        await reset();
        await div.evaluate((el,snippet)=>el.insertAdjacentHTML('beforeend',snippet),html);
        await assert.rejects(useSource(),rejected('SOURCE_DUPLICATE'));
      }
      await reset();
      await div.evaluate(el=>el.querySelector('a').setAttribute('href',el.querySelector('a').href.replace('courseId=100','courseId=101')));
      await assert.rejects(useSource(),rejected('SOURCE_CARD'));
      await reset();
      await div.evaluate(el=>{const badge=el.querySelector('span');badge.remove()});
      await assert.rejects(useSource(),rejected('SOURCE_DUPLICATE'));
      await reset();
      await div.evaluate(el=>el.querySelector('a').setAttribute('aria-disabled','true'));
      await assert.rejects(useSource(),rejected('SOURCE_DUPLICATE'));
      const nest=async (links,extra)=>{
        await reset();
        await div.evaluate((el,{links,extra})=>{
          for(const index of links){
            const link=el.querySelectorAll('a')[index];
            for(let i=0;i<extra;i++){
              const wrapper=document.createElement('div');link.before(wrapper);wrapper.appendChild(link);
            }
          }
        },{links,extra});
      };
      await nest([1],6);
      await confirmedDiv(); // Exact first branch two, last branch eight.
      await nest([0],6);
      await confirmedDiv(); // Reversing DOM order preserves the same scope.
      await nest([0,1],6);
      await confirmedDiv();
      for(const [indices,common] of [[[1],'TWO'],[[0],'SIX_PLUS']]){
        await nest(indices,7);
        await assert.rejects(useSource(),e=>{
          const report=bridge.failure(e);
          assert.equal(report.card_shape,'COMMON_DIV');
          assert.equal(report.card_gate,'LINK_DEPTH');
          assert.deepEqual(report.card_common,['DIV',common,'ONE','ONE','ZERO']);
          assert.deepEqual(report.card_audit,['OVER_EIGHT',['LINK_DEPTH']]);
          return true;
        });
      }
      await nest([1],6);
      await div.evaluate(el=>{
        el.insertAdjacentHTML('beforeend','<input type="hidden" form="external"><article><a href="/private">Other</a></article>');
        el.querySelectorAll('a')[1].parentElement.setAttribute('onclick','void(0)');
      });
      await assert.rejects(useSource(),e=>{
        const report=bridge.failure(e);
        assert.deepEqual(report.card_audit,['EIGHT',['WRAPPER','NESTED_CARD','FORM_CONTROL','OTHER_HREF']]);
        assert.doesNotMatch(JSON.stringify(report),/https:|courseId=|private|fixture-only/);
        return true;
      });
      await nest([1],6);
      await div.evaluate(el=>{
        const a=el.querySelectorAll('a')[1];
        const node=document.createElement('article');a.before(node);node.appendChild(a);
      });
      await assert.rejects(useSource(),rejected('SOURCE_DUPLICATE'));
      await nest([1],6);
      await div.evaluate(el=>{
        window.fixtureTimer=setInterval(()=>{
          const a=el.querySelectorAll('a')[1],holder=a.parentElement.parentElement;
          const copy=holder.cloneNode(false);holder.replaceWith(copy);copy.append(...holder.childNodes);
        },8);
      });
      await assert.rejects(useSource(),rejected('SOURCE_FRAME_CHANGED'));
      await frame.evaluate(()=>clearInterval(window.fixtureTimer));
      await reset();
      const stableTab=await useSource();
      await div.evaluate(el=>el.after(el.cloneNode(true)));
      await assert.rejects(bridge.browse(stableTab,'teacher',pinned,'background'),rejected('RECHECK_DUPLICATE'));
      await stableTab.close();
      await div.last().evaluate(el=>el.remove());
      await reset();
      await div.evaluate(el=>{window.fixtureTimer=setInterval(()=>el.querySelector('span').replaceWith(el.querySelector('span').cloneNode(true)),8)});
      await assert.rejects(useSource(),rejected('SOURCE_FRAME_CHANGED'));
      await frame.evaluate(()=>clearInterval(window.fixtureTimer));
      await reset();
      await frame.locator('#panel > div').evaluate((el,original)=>{
        const li=document.createElement('li');li.innerHTML=original;el.replaceWith(li);
      },initialCard);
      const changed=await useSource();
      await context.addCookies([{name:'_uid',value:'another-fixture',domain:'.xuexitong.com',path:'/',secure:true}]);
      await assert.rejects(bridge.browse(changed,'teacher',pinned,'background'),e=>e.code==='COURSE_BINDING_CHANGED');
      await changed.close();
      await context.addCookies([{name:'_uid',value:'fixture-only',domain:'.xuexitong.com',path:'/',secure:true}]);
      assert.equal(counters.entries,entries+12);
      // An unexpected HTML entry cannot run scripts, submit forms or load assets.
      const isolatedProbe=await useSource();
      let outgoing=0;
      await context.route('**/bound-blocked*',r=>{outgoing++;return r.abort();});
      await context.route(course,r=>r.fulfill({contentType:'text/html',
        body:'<img src="/bound-blocked"><iframe src="/bound-blocked"></iframe><script>fetch("/bound-blocked",{method:"POST"})</script>'}),{times:1});
      await assert.rejects(bridge.browse(isolatedProbe,'teacher',pinned,'background'),rejected('ENTRY_NO_REDIRECT'));
      await isolatedProbe.close();
      const rejectedHTTP=await useSource();
      await context.route(course,r=>r.fulfill({status:403,contentType:'text/html',body:'private'}),{times:1});
      await assert.rejects(bridge.browse(rejectedHTTP,'teacher',pinned,'background'),rejected('ENTRY_HTTP_ERROR'));
      await rejectedHTTP.close();
      assert.equal(outgoing,0);
      assert.equal(landed,0);
      assert.equal(source.url(),portal);
      assert.equal(otherPortal.url(),portal);
      await otherPortal.close();
      await source.frames().find(f=>f.url()===shell).locator('a[href*="isNewCourse"]').evaluate(el=>el.remove());
      assert.equal((await examine()).frame,'NO_LINK');
      await source.close();

      // Only literal template tokens, parameter shapes and equality flags can
      // reach the caller. Provider-controlled text must never become an error.
      for (destination of ['https://mooc1.xuexitong.com/course/privatePath/?privateKey=100&id=7&cpi=345',
          landing+'&privateKey=SensitiveFixtureValue#privateFragment',
          landing.replace('courseid=100','courseid=100&courseId=999').replace('cpi=345','cpi=13794'),
          'https://privateSubdomain.xuexitong.com/privatePath?privateKey=SensitiveFixtureValue',
          'https://privateDomain.invalid/privatePath?privateKey=SensitiveFixtureValue']) {
        const blocked=await open(fresh);
        await assert.rejects(bridge.browse(blocked,'teacher',fresh,'background'),e=>{
          const report=bridge.failure(e),shape=report.redirect_shape;
          assert.equal(report.code,'COURSE_REDIRECT_REFUSED');
          assert.doesNotMatch(JSON.stringify(report),/private|SensitiveFixtureValue|13794|123456789|dddddddd|courseid=|https:/i);
          if (destination.includes('privateDomain.invalid')) assert.equal(shape,undefined);
          else if (destination.includes('/course/privatePath/')) {
            assert.equal(shape.path,'other');
            assert.deepEqual(shape.segments,[['course',6],['camel',11],['empty',0]]);
            assert.equal(shape.moreSegments,false);
            assert.deepEqual(shape.unknownKeys,[[1,'camel',10]]);
            assert.deepEqual(shape.sameCourseAt,[1]);
            assert.equal(shape.courseId,'absent');
            assert.equal(shape.cpi,'match');
            assert.deepEqual(shape.fields,[['?','int',3],['id','int',1],['cpi','int',3]]);
          } else if (destination.includes('privateSubdomain')) {
            assert.equal(shape.path,'other');
            assert.equal(shape.host,'other');
            assert.equal(shape.courseId,'absent');
          } else if (destination.includes('courseId=999')) {
            assert.equal(shape.courseId,'duplicate');
            assert.equal(shape.cpi,'different');
          } else {
            assert.equal(shape.family,'xuexitong.com');
            assert.equal(shape.host,'mooc2-ans');
            assert.equal(shape.path,'/mooc2-ans/mycourse/tch');
            assert.equal(shape.courseId,'match');
            assert.equal(shape.cpi,'match');
            assert.deepEqual(shape.fields.at(-1),['?','word',21]);
            assert.deepEqual(shape.fields[3],['enc','hex',32]);
          }
          return true;
        });
        await blocked.close();
      }
      for (destination of ['https://outside.invalid/logout',landing.replace('courseid=100','courseid=101'),
          landing.replace('cpi=345','cpi=346'),landing.replace('xuexitong.com','chaoxing.com')]) {
        const rejected=await open(fresh);
        await assert.rejects(bridge.browse(rejected,'teacher',fresh,'background'),e=>e.code==='COURSE_REDIRECT_REFUSED');
        await rejected.close();
      }
      assert.equal(outsideHits,0); assert.equal(posts,0);
      assert.deepEqual([ownedA.url(),ownedB.url()],preserved);
      await ownedA.close();
      await ownedB.close();
      await context.clearCookies({domain:'.xuexitong.com'});
    }
    const page = await bridge.navigationPage(context,[],request('browse',{view:'courses'}));
    assert.equal(context.pages().length,count+1);
    assert.equal(await bridge.readViewReady(page,'courses'),false);
    await page.goto('https://i.chaoxing.com/base');
    const schedule = page.frames().find(f=>f.url().includes('/schedule.html'));
    const original = schedule.evaluate.bind(schedule);
    // Reproduce the portal's transport failure: objects and arrays disappear,
    // while scalars (including serialized JSON) still arrive intact.
    schedule.evaluate = async (...args)=>{
      const result = await original(...args);
      return typeof result === 'object' ? undefined : result;
    };
    assert.equal(await schedule.evaluate(()=>({links:[]})),undefined);
    assert.equal((await bridge.inspect(page,context,'student')).frames[1].text,'课表');
    assert.equal(await bridge.readViewReady(page,'courses'),false);
    await bridge.browse(page,'student',{view:'courses'});
    assert.equal(await page.locator('body').getAttribute('data-clicked'),'yes');
    let snap = await bridge.inspect(page,context,'student');
    assert.ok(snap.page_id);
    assert.equal(await bridge.navigationPage(context,[page],request('inspect')),page);
    assert.equal(await bridge.navigationPage(context,[page],request('inspect',{page_id:snap.page_id})),page);
    assert.equal(context.pages().length,count+1);
    // Ambiguous state must not use arbitrary array order or create a third tab.
    const ambiguousPages = [false,false].map(focused=>({evaluate:async()=>({focused,visible:false})}));
    const noFocusContext = {newCDPSession:async()=>({send:async()=>{},detach:async()=>{}})};
    await assert.rejects(bridge.navigationPage(noFocusContext,ambiguousPages,request('browse',{view:'courses'})),e=>e.code==='PAGE_SELECTION_REQUIRED');
    const authPages = [
      {url:()=> 'https://i.chaoxing.com/base',evaluate:async()=>{throw Error('Detached context');}},
      {url:()=> 'https://i.chaoxing.com/base',evaluate:async()=>({focused:false,visible:false})}
    ];
    const authStatus = await bridge.accountDetails({...noFocusContext,cookies:()=>context.cookies()},authPages);
    assert.equal(authStatus.active_tab_state,'ambiguous');
    assert.equal(authStatus.human_input_required,true);
    const brokenContext = {cookies:()=>context.cookies(),newPage:async()=>{throw Error('synthetic failure');}};
    await assert.rejects(bridge.navigationPage(brokenContext,[],request('browse',{view:'courses'})),e=>e.code==='PAGE_RECOVERY_FAILED');
    const course = snap.frames.flatMap(f => f.links).find(l => l.label === 'Fixture course');
    assert.ok(course);
    await bridge.browse(page,'student',{url:course.url,view:'assignments'});
    assert.equal(await page.evaluate(()=>window.wrong),undefined);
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
    await bridge.browse(page,'student',{url:'https://mooc1.chaoxing.com'+list});
    const work = (await bridge.inspect(page,context,'student')).frames[0];
    assert.deepEqual(work.links,[{label:'练习',url:'https://mooc1.chaoxing.com'+task}]);
    assert.deepEqual(work.actions,[]);
    assert.equal((await bridge.inspect(page,context,'teacher')).frames[0].links.length,0);
    for (const invalid of [task+'&action=delete',task+'&extra=1',task.replace('cpi=3','classId=2'),
        task.replace('workId=4','workId=save'),task.replace('/task','/task/delete'),task+'#target']) {
      assert.equal(bridge.readURL('https://mooc1.chaoxing.com'+invalid),false);
    }
    await bridge.browse(page,'student',{url:work.links[0].url});
    assert.equal((await bridge.inspect(page,context,'student')).frames[0].text,'详情');
    await bridge.browse(page,'student',{url:'https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?fixture',view:'chapters'});
    assert.equal(await page.evaluate(()=>window.wrong),undefined);
    const chapters = (await bridge.inspect(page,context,'student')).frames[1];
    assert.equal(chapters.links.length,1);
    assert.equal(chapters.links[0].label,'第一节');
    const target = new URL(chapters.links[0].url);
    assert.equal(target.origin+target.pathname,'https://mooc1.chaoxing.com/mycourse/studentstudy');
    assert.equal(target.searchParams.get('chapterId'),'4');
    await page.frames()[1].evaluate(()=>{window.ServerHost.mooc1Domain='https://wrong.invalid';});
    assert.deepEqual((await bridge.inspect(page,context,'student')).frames[1].links,[]);
    await bridge.browse(page,'student',{url:target.href});
    assert.equal((await bridge.inspect(page,context,'student')).frames[0].text,'详情');
    await assert.rejects(bridge.browse(page,'student',{url:'https://mooc1.chaoxing.com/mycourse/no-menu',view:'assignments'}),
      e => e.code === 'NAVIGATION_NOT_FOUND');
    await assert.rejects(bridge.browse(page,'student',{url:'https://mooc1.chaoxing.com/mycourse/ambiguous',view:'assignments'}),
      e => e.code === 'NAVIGATION_AMBIGUOUS');
    assert.equal(await page.evaluate(() => window.clicked),undefined);
    await assert.rejects(bridge.browse(page,'student',{url:'https://mooc1.chaoxing.com/mycourse/http-error'}),e=>e.code==='NAVIGATION_HTTP_ERROR');
    await page.goto('https://i.chaoxing.com/base?teacher');
    await bridge.browse(page,'teacher',{view:'courses'});
    assert.match((await bridge.inspect(page,context,'teacher')).frames[1].text,/Fixture enrollment/);
    assert.equal(await bridge.browse(page,'teacher',{view:'taught_courses'}),true);
    assert.match((await bridge.inspect(page,context,'teacher')).frames[1].text,/Fixture teaching/);
    await page.frames()[1].evaluate(()=>{ window.empty=true; });
    assert.equal(await bridge.browse(page,'teacher',{view:'taught_courses'}),true);
    assert.match((await bridge.inspect(page,context,'teacher')).frames[1].text,/暂无课程/);
    await page.frames()[1].evaluate(()=>{
      window.noSwitch=true;
      document.querySelector('li[aria-controls]').removeAttribute('aria-selected');
      document.querySelector('p').innerText='Fixture enrollment';
    });
    assert.equal(await bridge.browse(page,'teacher',{view:'taught_courses'}),false);
    assert.match((await bridge.inspect(page,context,'teacher')).frames[1].text,/Fixture enrollment/);
    const portal=page.frames()[1];
    const teachingState={};
    const teaching=()=>bridge.browse(page,'teacher',{view:'taught_courses'},'background',teachingState);
    await portal.setContent(`
      <ul><li>我学的课</li><li id="privateId" class="active"><span>我教的课</span></li></ul>
      <section role="tabpanel" aria-labelledby="privateId">
        <div><i>教</i><a href="/mycourse/teachercourse?courseId=1">Example</a></div>
      </section>`);
    assert.equal(await teaching(),true);
    assert.equal(teachingState.binding,'labelledby');
    assert.equal(teachingState.teacher_badge,true);
    assert.doesNotMatch(JSON.stringify(teachingState),/privateId|Example|courseId|https:/);
    await portal.evaluate(()=>document.querySelector('li').classList.add('active'));
    assert.equal(await teaching(),false);
    assert.equal(teachingState.binding,'conflict');
    await portal.evaluate(()=>{
      document.querySelector('li').classList.remove('active');
      document.querySelector('section').hidden=true;
      document.body.insertAdjacentHTML('beforeend','<div><i>教</i><a href="/mycourse/teachercourse">Unrelated</a></div>');
    });
    assert.equal(await teaching(),false);
    assert.equal(teachingState.visible,false);
    await portal.evaluate(()=>{
      document.querySelector('section').hidden=false;
      document.querySelector('section i').innerText='学';
    });
    assert.equal(await teaching(),false);
    assert.equal(teachingState.student_badge,true);
    await portal.evaluate(()=>{
      document.querySelector('section i').innerText='教';
      document.querySelector('section').removeAttribute('aria-labelledby');
    });
    assert.equal(await teaching(),false);
    assert.equal(teachingState.binding,'none');
    assert.equal(teachingState.unbound.teacher_marks,2);
    await portal.setContent(`
      <ul><li id="sensitiveStudent">我学的课</li><li class="active" id="sensitiveTeacher"><span>我教的课</span></li></ul>
      <section hidden><li><i>学</i><a href="/mycourse/studentcourse">Hidden</a></li></section>
      <section><ul><li><i>教</i><a href="/course/isNewCourse?courseId=99">SensitiveTitle</a></li></ul>
      <a href="/untrusted">已删除课程</a></section>`);
    assert.equal(await teaching(),false);
    assert.equal(teachingState.binding,'none');
    assert.equal(teachingState.unbound.same_card,true);
    assert.equal(teachingState.unbound.teacher_marks,1);
    assert.equal(teachingState.unbound.student_marks,0);
    assert.equal(teachingState.unbound.archive_entries,1);
    assert.equal(teachingState.unbound.tab_relation,'sibling');
    assert.equal(teachingState.unbound.archive_in_scope,true);
    assert.equal(teachingState.unbound.native_links,1);
    assert.doesNotMatch(JSON.stringify(teachingState),/sensitive|courseId|https:|已删除课程|untrusted/i);
    await portal.evaluate(()=>document.querySelector('section').hidden=false);
    assert.equal(await teaching(),false);
    assert.equal(teachingState.unbound.student_marks,1);
    await portal.setContent(`
      <ul><li id="privateEnrollment">我学的课</li><li id="privateTeaching" class="active">我教的课</li>
        <li><a href="#">已删除课程</a></li></ul>
      <section data-for="privateTeaching">
        <div><div><i>教</i></div><a href="/course/isNewCourse?courseId=10&edit=true">FixtureAlpha</a></div>
        <div><div><i>教</i></div><a href="/course/isNewCourse?courseId=20&edit=true">FixtureBeta</a></div>
      </section>
      <section hidden data-for="privateEnrollment"><span>学</span></section>`);
    assert.equal(await teaching(),false);
    const native=teachingState.unbound.adjacent;
    for (const key of ['exclusive','visible','all_links_local','rows_distinct','one_link_per_row','common_list',
        'archive_in_tabs','owner_ref','paired_peer','hidden_peer','editable_course','named_link','both_ids_unique']) {
      assert.equal(native[key],true,key);
    }
    assert.equal(native.student_in_scope,false);
    assert.doesNotMatch(JSON.stringify(native),/privateTeaching|privateEnrollment|FixtureAlpha|FixtureBeta|courseId|https:|删除课程/);
    await portal.evaluate(()=>{
      const section=document.querySelector('section');
      section.dataset.for='privateEnrollment';
      section.lastElementChild.remove();
      section.querySelector('div').insertAdjacentHTML('beforeend','<i>教</i>');
      section.setAttribute('aria-busy','true');
    });
    assert.equal(await teaching(),false);
    assert.equal(teachingState.unbound.adjacent.rows_distinct,false);
    assert.equal(teachingState.unbound.adjacent.peer_ref,true);
    assert.equal(teachingState.unbound.adjacent.owner_ref,false);
    assert.equal(teachingState.unbound.adjacent.busy,true);
    await page.frames()[1].evaluate(()=>document.body.insertAdjacentHTML('beforeend','<span>我教的课</span>'));
    await assert.rejects(bridge.browse(page,'teacher',{view:'taught_courses'}),e=>e.code==='NAVIGATION_AMBIGUOUS');
    await page.goto('https://mooc1.chaoxing.com/mycourse/teacher-fixture');
    await page.setContent('<iframe src="/mooc2-ans/work/list?token=privateValue"></iframe>');
    const listFrame = page.frames()[1];
    await listFrame.setContent('<div>全部班级</div><div hidden>批阅</div>' +
      '<ul><li class="work-row" data-id="123456"><h3>PrivateTitle</h3><span>PrivateClass</span>' +
      '<a href="/work/list?key=privateValue" onclick="review(this,123456)">批阅</a></li>' +
      '<li><h3>PrivateTitle</h3><span>AnotherClass</span><button onclick="submit()">批阅</button></li></ul>' +
      '<nav><a aria-current="page">1</a><a onclick="go(2)">2</a><a>下一页</a></nav>' +
      '<script>document.addEventListener("click",()=>window.clicked=true)</script>');
    const structure = (await bridge.inspect(page,context,'teacher')).frames[1].assignment_structure;
    assert.equal(structure.visible_review_count,2);
    const button = structure.nodes[structure.review[0][0]];
    assert.equal(button.handler,'review');
    assert.deepEqual(button.args,['this','number']);
    assert.deepEqual(button.link,{path:'/work/list',keys:['key']});
    assert.ok(structure.nodes.some(n=>n.classes.includes('work-row')));
    assert.equal(structure.page_candidates.length,2);
    assert.equal(structure.filters.length,1);
    assert.equal(structure.next.length,1);
    assert.doesNotMatch(JSON.stringify(structure),/privateValue|123456|PrivateTitle|PrivateClass|AnotherClass/);
    assert.equal((await bridge.inspect(page,context,'student')).frames[1].assignment_structure,undefined);
    await assert.rejects(bridge.browse(page,'teacher',{view:'submissions'}),e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    assert.equal(await listFrame.evaluate(()=>window.clicked),undefined);
    const scope='courseid=C01&cpi=acct-2';
    const host='https://mooc1.chaoxing.com';
    const source=host+'/mooc2-ans/work/list?'+scope+'&courseId=C01';
    const review=host+'/mooc2-ans/work/mark?'+scope+'&clazzid=4&id=foo1&evaluation=0&from=list&v=1&prePageNum=1';
    await context.route('**/mooc2-ans/work/mark?*',route=>route.fulfill({contentType:'text/html; charset=utf-8',
      body:route.request().url()===review ? '<h1>循环作业</h1><span>Python 1班</span>' :
        '<h1>循环作业二</h1><span>Python 11班</span>'}));
    await page.goto(host+'/mooc2-ans/mycourse/tch?'+scope+'&clazzid=99');
    await page.setContent('<iframe src="'+source+'"></iframe>');
    const workFrame=page.frames()[1];
    const nativeRow=(n,href,classes)=>'<li id="job'+n+'"><div class="list_li_content"><h3>循环作业</h3><p>'+classes+
      '</p></div><div>待批阅 1</div><div onclick="window.bad=true"></div><div><a class="jb_btn piyueBtn" href="'+
      href+'" onclick="window.bad=true">批阅</a></div></li>';
    await workFrame.setContent('<ul id="works">'+nativeRow(1,review,'Python 1班，Python 2班')+
      nativeRow(2,review.replace('foo1','foo2'),'Python 11班')+
      nativeRow(3,review.replace('C01','C99'),'Python 1班')+nativeRow(4,review+'&action=save','Python 1班')+
      nativeRow(5,review.replace(host,'https://mooc2.chaoxing.com'),'Python 1班')+
      nativeRow(6,review.replace('/mark?','/save?'),'Python 1班')+nativeRow(7,review+'&id=foo2','Python 1班')+
      '</ul><div class="pageDiv"><ul><li class="xl-active">1</li><li>2</li><li class="xl-nextPage">下一页</li></ul></div>'+
      '<script>document.querySelector(".pageDiv ul").addEventListener("click",e=>{'+
      'document.querySelector(".xl-active").className="";e.target.className="xl-active";'+
      'setTimeout(()=>{document.querySelector("#works").innerHTML='+JSON.stringify(nativeRow(8,review.replace('foo1','foo8'),'Python 1班'))+
      ';document.querySelector(".xl-nextPage").classList.add("xl-disabled")},300)})</script>');
    const initial=await bridge.inspect(page,context,'teacher');
    const assignments=initial.frames[1].assignment_list;
    assert.equal(assignments.rows.length,2);
    assert.equal(assignments.visible_rows.length,3);
    assert.equal(assignments.visible_rows[0].pending,'unknown');
    const diagnostic=assignments.diagnostics;
    assert.equal(diagnostic.dom.identified,7);
    assert.equal(diagnostic.dom.title_and_classes,7);
    assert.equal(diagnostic.account_bound,true);
    assert.equal(diagnostic.outer_same_origin,true);
    assert.equal(diagnostic.outer_teacher_path,true);
    assert.equal(diagnostic.links.parsed,7);
    assert.equal(diagnostic.links.same_origin,6);
    assert.equal(diagnostic.links.review_path,6);
    assert.equal(diagnostic.links.extra_keys,1);
    assert.deepEqual(diagnostic.extra_key_shapes,[{key:'?',form:'letters',length:6,repetitions:1,groups:1,value_forms:{safe_text:1}}]);
    assert.equal(diagnostic.links.exact_keys,5);
    assert.equal(diagnostic.bindings.frame_courseid.different,1);
    assert.equal(diagnostic.bindings.outer_courseid.match,6);
    assert.equal(diagnostic.bindings.frame_cpi.match,7);
    assert.deepEqual(diagnostic.value_shapes.id,{safe_text:6,duplicate:1});
    assert.equal(diagnostic.accepted,2);
    assert.equal(diagnostic.distinct_targets,2);
    assert.doesNotMatch(JSON.stringify(diagnostic),/foo1|foo2|acct-2|C01|C99|Python|https:|循环作业|action=save/);
    assert.deepEqual(assignments.rows[0].classes,['Python 1班','Python 2班']);
    assert.deepEqual(assignments.available_pages,[2]);
    const bind={page_id:initial.page_id,assignment_list_id:assignments.list_id};
    const chosen={view:'submissions',...bind,assignment_id:assignments.rows[0].assignment_id,assignment_title:'循环作业',class_name:'Python 1班'};
    const navigate=args=>bridge.browse(page,'teacher',args,'background');
    for (const change of [{assignment_title:'循环'},{class_name:'Python 1'},{assignment_id:assignments.rows[1].assignment_id},
        {url:host+'/base'},{page_id:'another_page'},{assignment_list_id:'stale'}]) {
      await assert.rejects(navigate({...chosen,...change}),e=>['ASSIGNMENT_SELECTION_REQUIRED','ASSIGNMENT_LIST_CHANGED'].includes(e.code));
    }
    await assert.rejects(bridge.browse(page,'student',chosen,'background'),e=>e.code==='UNSUPPORTED_VIEW');
    await assert.rejects(bridge.browse(page,'teacher',chosen,'visible'),e=>e.code==='ASSIGNMENT_BACKGROUND_REQUIRED');
    const opened=await navigate(chosen);
    assert.notEqual(opened.page_id,initial.page_id);
    assert.equal(opened.url,review);
    assert.equal(opened.assignment_selection.source_page_id,initial.page_id);
    await assert.rejects(navigate({...chosen,assignment_id:assignments.rows[1].assignment_id,class_name:'Python 11班'}),
      e=>e.code==='ASSIGNMENT_TARGET_MISMATCH');
    const unconfirmed=context.pages().find(p=>p.url()===review.replace('foo1','foo2'));
    assert.ok(unconfirmed);
    await unconfirmed.close();
    assert.equal(await workFrame.evaluate(()=>window.bad),undefined);
    assert.equal((await bridge.inspect(page,context,'teacher')).frames[1].assignment_list.list_id,bind.assignment_list_id);
    const turn={...bind,view:'assignment_page',page_number:2};
    await assert.rejects(navigate({...turn,page_number:3}),e=>e.code==='ASSIGNMENT_PAGE_INVALID');
    const after=(await navigate(turn)).frames[1].assignment_list;
    assert.equal(after.current_page,2);
    assert.deepEqual(after.available_pages,[1]);
    assert.equal(after.rows.length,1);
    await assert.rejects(navigate(chosen),e=>e.code==='ASSIGNMENT_LIST_CHANGED');
    const disabledTurn={...turn,assignment_list_id:after.list_id,page_number:3};
    await assert.rejects(navigate(disabledTurn),e=>e.code==='ASSIGNMENT_PAGE_INVALID');
    await workFrame.evaluate(()=>document.querySelector('li[id]').insertAdjacentHTML('afterend',document.querySelector('li[id]').outerHTML));
    const duplicate=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
    assert.equal(duplicate.diagnostics.duplicate_rows,1);
    await assert.rejects(navigate({...chosen,assignment_list_id:duplicate.list_id,assignment_id:duplicate.rows[0].assignment_id}),
      e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    await workFrame.setContent('<ul>'+nativeRow(20,review,'Python 1班').replace('</li>','<div hidden></div></li>')+
      nativeRow(21,review,'Python 1班').replace('list_li_content','private_content')+
      nativeRow(22,review.replace('foo1','private%20value'),'Python 1班')+
      nativeRow(23,review.replace('foo1',''),'Python 1班')+
      nativeRow(24,review.replace('foo1','x'.repeat(257)),'Python 1班')+
      nativeRow(25,review.replace('acct-2','hidden-account'),'Python 1班')+'</ul>');
    const refused=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
    assert.deepEqual(refused.rows,[]);
    assert.equal(refused.diagnostics.dom.identified,6);
    assert.equal(refused.diagnostics.dom.content,5);
    assert.equal(refused.diagnostics.dom.any_review,5);
    assert.equal(refused.diagnostics.dom.last_div_review,4);
    assert.equal(refused.diagnostics.bindings.outer_cpi.different,1);
    assert.deepEqual(refused.diagnostics.value_shapes.id,{unsupported:1,empty:1,over_limit:1,safe_text:1});
    assert.doesNotMatch(JSON.stringify(refused.diagnostics),/private|hidden-account|acct-2|C01|Python|https:|循环作业/);
    const unknown=review+'&secret9=privateValue&secret9=secondValue&%5F=nonceValue&%E9%9A%90=secretValue'+
      '&=emptyName&editPrivate=secretValue&enc=signatureValue&__proto__=privateValue';
    await workFrame.setContent('<ul>'+nativeRow(30,unknown,'Python 1班')+nativeRow(31,unknown,'Python 2班')+'</ul>');
    const redacted=(await bridge.inspect(page,context,'teacher')).frames[1];
    const details=redacted.assignment_list.diagnostics;
    assert.deepEqual(redacted.assignment_list.rows,[]);
    assert.equal(details.links.extra_keys,2);
    assert.equal(details.links.exact_keys,0);
    assert.equal(details.extra_key_groups_omitted,0);
    assert.deepEqual(details.extra_key_shapes,[
      {key:'?',form:'alphanumeric',length:7,repetitions:2,groups:2,value_forms:{duplicate:2}},
      {key:'?',form:'separators',length:1,repetitions:1,groups:2,value_forms:{safe_text:2}},
      {key:'?',form:'non_ascii',length:1,repetitions:1,groups:2,value_forms:{safe_text:2}},
      {key:'?',form:'empty',length:0,repetitions:1,groups:2,value_forms:{safe_text:2}},
      {key:'?',form:'letters',length:11,repetitions:1,groups:2,value_forms:{safe_text:2},
        local_hints:{native_link:0,get_form:0,inline_declaration:0}},
      {key:'enc',form:'letters',length:3,repetitions:1,groups:2,value_forms:{safe_text:2}},
      {key:'?',form:'identifier',length:9,repetitions:1,groups:2,value_forms:{safe_text:2}},
    ]);
    assert.doesNotMatch(JSON.stringify([details,redacted.assignment_structure]),/secret9|privateValue|secondValue|nonceValue|secretValue|editPrivate|signatureValue|__proto__|隐/);
    const observed=review+'&hiddenShape=maskedOne&opaqueX=maskedTwo&opaqueX=maskedThree&newMooc=maskedFour&perspectiveType=';
    await workFrame.evaluate(()=>history.replaceState(null,'',location.href+'&hiddenShape=sourceOnly'));
    await page.evaluate(()=>history.replaceState(null,'',location.href+'&opaqueX=outerOnly&perspectiveType='));
    await workFrame.setContent('<ul>'+nativeRow(32,observed,'Python 1班')+nativeRow(33,observed,'Python 2班')+'</ul>');
    const beforeOrigins=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list.list_id;
    await workFrame.evaluate(()=>document.body.insertAdjacentHTML('beforeend',
      '<input type="hidden" name="hiddenShape" value="controlSecret"><select hidden id="opaqueX"></select>'));
    const linked=(await bridge.inspect(page,context,'teacher')).frames[1];
    assert.equal(linked.assignment_list.list_id,beforeOrigins);
    assert.deepEqual(linked.assignment_list.rows,[]);
    assert.deepEqual(linked.assignment_list.diagnostics.extra_key_shapes,[
      {key:'?',form:'letters',length:11,repetitions:1,groups:2,sources:{frame_query:2,control:2},value_forms:{safe_text:2},control_types:{hidden:2},
        local_hints:{native_link:0,get_form:0,inline_declaration:0}},
      {key:'?',form:'letters',length:7,repetitions:2,groups:2,sources:{outer_query:2,control:2},value_forms:{duplicate:2},control_types:{select:2}},
      {key:'newMooc',form:'letters',length:7,repetitions:1,groups:2,value_forms:{safe_text:2}},
      {key:'perspectiveType',form:'letters',length:15,repetitions:1,groups:2,sources:{outer_query:2},value_forms:{empty:2},
        bindings:{frame:{absent:2},outer:{unsupported:2},hidden:{absent:2}}}
    ]);
    assert.doesNotMatch(JSON.stringify([linked.assignment_list.diagnostics,linked.assignment_structure]),
      /hiddenShape|opaqueX|masked|controlSecret|sourceOnly|outerOnly/);
    // Native form/tag provenance is not proof that the server only reads it.
    const originOnly=review+'&topicid=123456789&opaqueX=-345&hiddenShape=Masked%20Data&perspectiveType=';
    await workFrame.setContent('<ul>'+nativeRow(34,originOnly,'Python 1班')+'</ul>'+
      '<input hidden type="hidden" name="opaqueX" value="formSecret"><input type="password" hidden name="hiddenShape" value="controlSecret">');
    const probe=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
    assert.deepEqual(probe.rows,[]);
    assert.equal(probe.diagnostics.links.exact_keys,0);
    const groups=probe.diagnostics.extra_key_shapes;
    assert.equal(groups[0].key,'topicid');
    assert.deepEqual(groups[0].value_forms,{digits:1});
    assert.equal(groups[1].key,'?');
    assert.deepEqual(groups[1].value_forms,{negative:1});
    assert.deepEqual(groups[1].control_types,{hidden:1});
    assert.deepEqual(groups[2].control_types,{other:1});
    assert.deepEqual(groups[2].value_forms,{unsupported:1});
    assert.deepEqual(groups[3].value_forms,{empty:1});
    assert.doesNotMatch(JSON.stringify(probe.diagnostics),/123456789|opaqueX|hiddenShape|Masked|controlSecret|formSecret|345|https:/);
    const boundLink=review+'&topicid=742915&perspectiveType=3471&opaqueField=44883&noProofSeen=2839';
    await workFrame.evaluate(()=>history.replaceState(null,'',location.href+'&topicid=742915&perspectiveType=3471'));
    await page.evaluate(()=>history.replaceState(null,'',location.href.replace('perspectiveType=','perspectiveType=3471')));
    await workFrame.setContent('<ul>'+nativeRow(35,boundLink,'Python 1班')+'</ul>'+
      '<input type="hidden" name="topicid" value="742915"><input type="hidden" name="perspectiveType" value="3481">'+
      '<a href="'+source+'&opaqueField=linkSecret">作业列表</a>'+
      '<a href="'+source.replace('C01','C92')+'&noProofSeen=privateLink">预览</a>'+
      '<form action="'+source+'" method="get"><select id="privateControl" name="opaqueField"></select></form>'+
      '<form action="'+source+'" method="post"><input id="privateControl2" name="noProofSeen"></form>');
    const beforeScript=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
    // Insert inert text. A diagnostic must not execute this or load a script.
    await workFrame.evaluate(()=>{
      document.body.insertAdjacentHTML('beforeend','<script>const opaqueField="scriptSecret";window.executed=true;</script>'+
        '<script type="application/json">const noProofSeen="masked";</script>');
    });
    const evidenceOnly=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
    assert.equal(await workFrame.evaluate(()=>window.executed),undefined);
    assert.equal(evidenceOnly.list_id,beforeScript.list_id);
    assert.deepEqual(evidenceOnly.rows,[]);
    const extra=evidenceOnly.diagnostics.extra_key_shapes;
    assert.deepEqual(extra[0].bindings,{frame:{match:1},outer:{absent:1},hidden:{match:1}});
    assert.deepEqual(extra[1].bindings,{frame:{match:1},outer:{match:1},hidden:{different:1}});
    assert.deepEqual(extra[2].local_hints,{native_link:1,get_form:1,inline_declaration:1});
    assert.equal(extra[2].groups,2);
    assert.doesNotMatch(JSON.stringify(evidenceOnly.diagnostics),/opaqueField|noProofSeen|742915|3471|3481|44883|2839|privateControl|privateLink|scriptSecret|linkSecret|https:/);
    await workFrame.evaluate(()=>document.body.insertAdjacentHTML('beforeend','<input type="hidden" id="topicid" value="742915">'));
    const repeated=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
    assert.deepEqual(repeated.diagnostics.extra_key_shapes[0].bindings.hidden,{duplicate:1});
    assert.deepEqual(repeated.rows,[]);
    // Extra query names can identify a visible row, never a review target.
    const displayRow=(n,count)=>nativeRow(n,observed.replace('foo1','opaque'+n),'Python 1班，Python 2班')
      .replace('待批阅 1',count);
    await workFrame.setContent('<ul id="works">'+displayRow(41,'0待批 0 已交 111 未交')+
      displayRow(42,'18<br>待批')+displayRow(43,'7 待批 12 待批')+displayRow(44,'0 已交 111 未交')+
      displayRow(45,'8'+'<br>'.repeat(9)+'待批')+displayRow(46,'1000000 待批')+
      '</ul><div class="pageDiv"><ul><li class="xl-active">1</li><li>2</li></ul></div>'+
      '<script>document.querySelector(".pageDiv ul").addEventListener("click",e=>{'+
      'document.querySelector(".xl-active").className="";e.target.className="xl-active";'+
      'setTimeout(()=>{document.querySelector("#works").innerHTML='+JSON.stringify(displayRow(49,'4 待批'))+
      '},350)})</script>');
    const display=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
    assert.deepEqual(display.rows,[]);
    assert.equal(display.diagnostics.accepted,0);
    assert.deepEqual(display.visible_rows.map(r=>r.pending),[0,18,'unknown','unknown','unknown','unknown']);
    assert.deepEqual(display.visible_rows[1],{title:'循环作业',classes:['Python 1班','Python 2班'],pending:18,current_page:1});
    assert.doesNotMatch(JSON.stringify(display.visible_rows),/assignment_id|https:|opaque|hiddenShape|masked|acct-2/);
    const blockedSelection={...chosen,assignment_list_id:display.list_id};
    const tabCount=context.pages().length;
    await assert.rejects(navigate(blockedSelection),e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    assert.equal(context.pages().length,tabCount);
    const readonlyTurn={...turn,assignment_list_id:display.list_id};
    await assert.rejects(navigate({...readonlyTurn,page_number:3}),e=>e.code==='ASSIGNMENT_PAGE_INVALID');
    const readback=(await navigate(readonlyTurn)).frames[1].assignment_list;
    assert.deepEqual(readback.rows,[]);
    assert.deepEqual(readback.visible_rows,[{title:'循环作业',classes:['Python 1班','Python 2班'],pending:4,current_page:2}]);
    await assert.rejects(navigate(readonlyTurn),e=>e.code==='ASSIGNMENT_LIST_CHANGED');
    await assert.rejects(navigate({...blockedSelection,assignment_list_id:readback.list_id}),e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    assert.equal(context.pages().length,tabCount);
    // A real list turn replaces the iframe document. Its native pager depends
    // on fresh CSS and a script, so swapping innerHTML alone misses this bug.
    const requested=[],escaped=[];
    const assets='https://static.chaoxing.com/mooc2-ans';
    const second=source+'&pages=2&size=7&search=';
    const pagerHTML='<div class="pageDiv"><ul><li class="xl-active">1</li><li>2</li></ul></div>';
    const listPage=(id,count)=>'<ul id="works">'+displayRow(id,count)+'</ul>';
    const goToSecond=async()=>{
      await workFrame.setContent(listPage(60,'8 待批')+pagerHTML+
        '<script>document.querySelector(".pageDiv ul").addEventListener("click",()=>location.assign('+JSON.stringify(second)+'))</script>');
      const current=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
      return navigate({...turn,assignment_list_id:current.list_id});
    };
    await context.route('**/mooc2-ans/**',route=>{
      const request=route.request(),url=new URL(request.url());
      if (url.href===second && request.method()==='GET') {
        requested.push('list');
        return route.fulfill({contentType:'text/html; charset=utf-8',body:
          '<style>.pageDiv{display:none}</style><link rel="stylesheet" href="/mooc2-ans/css/work.css?v=2026">'+
          '<link rel="stylesheet" href="/mooc2-ans/css/masked.css?privateField=maskedProviderValue">'+
          '<link rel="stylesheet" href="/mooc2-ans/hiddenDirectory/masked.css">'+
          listPage(61,'58 待批')+'<div class="pageDiv"></div>'+
          '<link rel="stylesheet" href="/mooc2-ans/css/redirect.css">'+
          '<script src="https://other.invalid/mooc2-ans/js/external.js"></script>'+
          '<script src="'+assets+'/js/pager.js?t=1234"></script>'+
          '<script>for(const url of ["/mooc2-ans/work/publish","/mooc2-ans/work/save.js","/mooc2-ans/js/helper.js?action=save",'+
          '"/mooc2-ans/work/list?'+scope+'&pages=2&action=save","/mooc2-ans/work/list?'+scope+'&cpi=wrong",'+
          '"https://other.invalid/mooc2-ans/js/help.js"]){fetch(url).catch(()=>{})}'+
          'fetch("/mooc2-ans/work/list?'+scope+'",{method:"POST"}).catch(()=>{})</script>'});
      }
      if (url.pathname==='/mooc2-ans/css/work.css' && !url.searchParams.has('save')) {
        requested.push('css');
        return route.fulfill({contentType:'text/css',body:'body .pageDiv{display:block}'});
      }
      if (url.pathname==='/mooc2-ans/css/redirect.css') {
        requested.push('redirect');
        return route.fulfill({status:302,headers:{location:'https://other.invalid/mooc2-ans/work/save'}});
      }
      if (url.href===assets+'/js/pager.js?t=1234') {
        requested.push('script');
        return route.fulfill({contentType:'text/javascript',body:
          'setTimeout(()=>{document.querySelector(".pageDiv").innerHTML='+
          JSON.stringify('<ul><li>1</li><li class="xl-active">2</li><li>3</li></ul>')+'},350)'});
      }
      escaped.push([request.method(),url.pathname]);
      return route.abort();
    });
    const redirected=[];
    page.on('request',r=>{if (r.redirectedFrom()) redirected.push(new URL(r.url()).pathname);});
    const realTurn=(await goToSecond()).frames[1].assignment_list;
    assert.deepEqual(requested.sort(),['css','list','redirect','script']);
    assert.deepEqual(redirected,[]);
    assert.deepEqual(escaped,[]);
    assert.equal(realTurn.current_page,2);
    assert.deepEqual(realTurn.available_pages,[1,3]);
    assert.deepEqual(realTurn.rows,[]);
    assert.equal(realTurn.visible_rows.length,1);
    assert.equal(realTurn.visible_rows[0].pending,58);
    const report=realTurn.diagnostics;
    const css=report.asset_policy.stylesheet;
    assert.equal(css.permitted,2);
    assert.equal(css.unknown_directory,1);
    assert.equal(css.unsupported_query,1);
    assert.equal(css.has_rules,1);
    assert.equal((css.no_sheet||0)+(css.empty_rules||0)+(css.opaque_sheet||0),3);
    assert.deepEqual(report.asset_policy.script,{unsupported_origin:1,permitted:1});
    assert.doesNotMatch(JSON.stringify(report),/privateField|maskedProviderValue|hiddenDirectory|masked\.css|https:|other\.invalid|redirect\.css/);
    assert.equal(report.pager_layout[0].list.positive_area,true);
    await workFrame.evaluate(()=>{
      const ul=document.querySelector('.pageDiv ul');
      ul.style.cssText='height:0px;width:59px';
      ul.addEventListener('click',()=>window.turnCount=(window.turnCount||0)+1);
    });
    const clipped=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
    assert.equal(clipped.current_page,2);
    assert.ok(clipped.available_pages.includes(3));
    assert.equal(clipped.list_id,realTurn.list_id);
    const layout=clipped.diagnostics.pager_layout[0];
    assert.equal(layout.list.height,0);
    assert.equal(layout.list.positive_area,false);
    assert.equal(layout.controls[2].positive_area,true);
    assert.equal(layout.controls[2].numeric,true);
    const toThird={...turn,page_number:3,assignment_list_id:clipped.list_id};
    const controls='<li>1</li><li class="xl-active">2</li>';
    for (const html of [controls+'<li hidden>3</li>',controls+'<li style="opacity:0">3</li>',
        controls+'<li style="width:0">3</li>',controls+'<li style="pointer-events:none">3</li>',
        controls+'<li aria-disabled="true">3</li>',controls+'<li>3</li><li>3</li>',
        controls+'<li class="xl-active">2</li><li>3</li>',controls+'<li><a href="/submit">3</a></li>']) {
      await workFrame.evaluate(markup=>{document.querySelector('.pageDiv ul').innerHTML=markup;},html);
      const before=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
      await assert.rejects(navigate({...toThird,assignment_list_id:before.list_id}),e=>e.code==='ASSIGNMENT_PAGE_INVALID');
      assert.equal(await workFrame.evaluate(()=>window.turnCount),undefined);
    }
    const third=second.replace('pages=2','pages=3');
    await context.route(third,route=>{
      assert.equal(route.request().method(),'GET');
      requested.push('third');
      return route.fulfill({contentType:'text/html; charset=utf-8',body:listPage(62,'13 待批')+
        '<div class="pageDiv"><ul style="height:0"><li>2</li><li class="xl-active">3</li><li>4</li></ul></div>'});
    });
    await workFrame.evaluate(({markup,third})=>{
      const ul=document.querySelector('.pageDiv ul');
      ul.innerHTML=markup;
      ul.addEventListener('click',event=>{
        if (window.turnCount!==1 || event.target.innerText!=='3') throw new Error('Unexpected pager click');
        location.assign(third);
      });
    },{markup:controls+'<li>3</li>',third});
    const thirdList=(await navigate(toThird)).frames[1].assignment_list;
    assert.equal(thirdList.current_page,3);
    assert.deepEqual(thirdList.available_pages,[2,4]);
    assert.equal(thirdList.visible_rows[0].pending,13);
    assert.deepEqual(thirdList.rows,[]);
    assert.equal(requested.filter(v=>v==='third').length,1);
    assert.deepEqual(escaped,[]);
    assert.deepEqual(redirected,[]);
    await assert.rejects(navigate(toThird),e=>e.code==='ASSIGNMENT_LIST_CHANGED');
    // A teacher's stable native pager may be the sole evidence on a hole in
    // the list. Do not accept failed rows, a loading shell or a mismatched URL.
    const fourth=third.replace('pages=3','pages=4'),fifth=third.replace('pages=3','pages=5');
    const emptyPager='<div class="pageDiv"><ul><li>3</li><li class="xl-active">4</li><li>5</li></ul></div>';
    const shell='<div>作业设置 筛选 回收站</div>';
    for (const body of [emptyPager,shell+emptyPager,shell+'<span>加载中</span>'+emptyPager,
        shell+'<div aria-busy="true"></div>'+emptyPager,shell+'<div class="list_li_content"></div>'+emptyPager,
        shell+listPage(66,'10 待批').replace('acct-2','wrong-account')+emptyPager]) {
      await workFrame.evaluate(({body,fourth,wrong})=>{
        history.replaceState(null,'',wrong ? fourth.replace('pages=4','pages=6') : fourth);
        document.body.innerHTML=body;
        window.attempts=0;
        document.querySelector('.pageDiv ul').addEventListener('click',()=>window.attempts++);
      },{body,fourth,wrong:body===shell+emptyPager});
      const weak=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
      assert.equal(weak.no_visible_rows_confirmed,false);
      await assert.rejects(navigate({...turn,page_number:5,assignment_list_id:weak.list_id}),e=>e.code==='ASSIGNMENT_PAGE_INVALID');
      assert.equal(await workFrame.evaluate(()=>window.attempts),0);
    }
    await workFrame.evaluate(third=>history.replaceState(null,'',third),third);
    await workFrame.setContent(listPage(62,'13 待批')+'<div class="pageDiv"><ul><li class="xl-active">3</li><li>4</li></ul></div>'+
      '<script>document.querySelector(".pageDiv ul").addEventListener("click",()=>location.assign('+JSON.stringify(fourth)+'))</script>');
    const toFourth=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
    await context.route(fourth,route=>{
      assert.equal(route.request().method(),'GET');
      requested.push('fourth');
      return route.fulfill({contentType:'text/html; charset=utf-8',body:shell+emptyPager+
        '<script>document.querySelector(".pageDiv ul").addEventListener("click",()=>location.assign('+JSON.stringify(fifth)+'))</script>'});
    });
    await context.route(fifth,route=>{
      assert.equal(route.request().method(),'GET');
      requested.push('fifth');
      return route.fulfill({contentType:'text/html; charset=utf-8',body:listPage(65,'9 待批')+
        '<div class="pageDiv"><ul><li>4</li><li class="xl-active">5</li><li>6</li></ul></div>'});
    });
    const gap=(await navigate({...turn,assignment_list_id:toFourth.list_id,page_number:4})).frames[1].assignment_list;
    assert.equal(gap.current_page,4);
    assert.equal(gap.no_visible_rows_confirmed,true);
    assert.deepEqual(gap.rows,[]);
    assert.deepEqual(gap.visible_rows,[]);
    assert.deepEqual(gap.available_pages,[3,5]);
    await assert.rejects(navigate({...blockedSelection,assignment_list_id:gap.list_id}),e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    const onward={...turn,assignment_list_id:gap.list_id,page_number:5};
    await assert.rejects(navigate({...onward,page_number:6}),e=>e.code==='ASSIGNMENT_PAGE_INVALID');
    const returned=(await navigate(onward)).frames[1].assignment_list;
    assert.equal(returned.current_page,5);
    assert.equal(returned.no_visible_rows_confirmed,false);
    assert.equal(returned.visible_rows[0].pending,9);
    assert.deepEqual(returned.rows,[]);
    assert.deepEqual(requested.slice(-2),['fourth','fifth']);
    assert.deepEqual(escaped,[]);
    await assert.rejects(navigate(onward),e=>e.code==='ASSIGNMENT_LIST_CHANGED');
    await context.pages().find(p=>p.url()===review).close();
    await context.unroute('**/mooc2-ans/**');
    const isolatedScope='courseid=121&cpi=322',classLabel='Python 1班';
    const shellUrl=host+'/mooc2-ans/mycourse/tch?'+isolatedScope+'&clazzid=99&perspectiveType=';
    const listUrl=host+'/mooc2-ans/work/list?'+isolatedScope+'&topicid=77&perspectiveType=51&selectClassid=0&pages=2';
    const observedRead=host+'/mooc2-ans/work/mark?'+isolatedScope+
      '&id=3000333&clazzid=444555&evaluation=0&from=&v=2&prePageNum=2&topicid=77&perspectiveType=51&opaqueField=1234883';
    await page.goto(shellUrl);
    await page.setContent('<title>测试课程</title><iframe src="'+listUrl+'"></iframe>');
    const teacherFrame=page.frames()[1];
    const showNative=async(href,classes=classLabel)=>{
      await teacherFrame.setContent('<input type="hidden" name="topicid" value="77">'+
        '<input type="hidden" id="perspectiveType" value="51"><ul>'+nativeRow(80,href,classes)+'</ul>'+
        '<div class="pageDiv"><ul><li>1</li><li class="xl-active">2</li></ul></div>');
      return (await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
    };
    const isolated=await showNative(observedRead);
    assert.equal(isolated.read_only_rows.length,1);
    assert.equal(isolated.diagnostics.native_selection.examined,1);
    assert.deepEqual(isolated.diagnostics.native_selection.rejected,{});
    assert.equal(isolated.diagnostics.native_selection.eligible,1);
    assert.equal(isolated.rows.length,0);
    assert.equal(isolated.diagnostics.links.exact_keys,0);
    assert.deepEqual(isolated.read_only_rows[0].class_scope,{outer:'different',frame:'absent',filter:'different'});
    const selectRead={view:'review_readonly',page_id:initial.page_id,assignment_list_id:isolated.list_id,
      assignment_id:isolated.read_only_rows[0].assignment_id,assignment_title:'循环作业',class_name:classLabel,course_name:'测试课程'};
    for (const change of [{assignment_title:'循环'},{course_name:'另一课程'},{class_name:'Python 11班'},{assignment_id:'incorrect'},
                           {url:observedRead},{assignment_list_id:'stale'},{view:'submissions'}]) {
      await assert.rejects(navigate({...selectRead,...change}),e=>['ASSIGNMENT_SELECTION_REQUIRED','ASSIGNMENT_LIST_CHANGED'].includes(e.code));
    }
    await assert.rejects(bridge.browse(page,'student',selectRead,'background'),e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    await assert.rejects(bridge.browse(page,'teacher',selectRead,'visible'),e=>e.code==='ASSIGNMENT_BACKGROUND_REQUIRED');
    const captured=[];
    const reviewHTML='<h2>测试课程</h2><h1>循环作业</h1><p>Python 1班</p><select><option value="444555" selected>Python 1班</option></select>'+
      '<div>作业批阅</div><table><tbody><tr><td>受保护学生</td><td>待批阅</td></tr></tbody></table>'+
      '<input name="password" type="hidden" value="neverEmit"><textarea>privateAnswer</textarea>'+
      '<script>fetch("/write",{method:"POST"});location.replace("/redirect");</script><img src="/unsafe.png">';
    let answer={contentType:'text/html; charset=utf-8',body:reviewHTML};
    await context.route('**/mooc2-ans/work/mark?*',route=>{
      captured.push([route.request().method(),route.request().url()===observedRead]);
      return route.fulfill(answer);
    });
    const tabState=context.pages().length;
    const receipt=await navigate(selectRead);
    assert.equal(receipt.review_read_only,true);
    assert.equal(receipt.verified,true);
    assert.equal(receipt.table_summary.pending_status_rows,1);
    assert.equal(receipt.tab_closed,true);
    assert.equal(context.pages().length,tabState);
    assert.deepEqual(captured,[['GET',true]]);
    assert.doesNotMatch(JSON.stringify(receipt),/受保护学生|opaqueField|1234883|444555|3000333|neverEmit|privateAnswer|https:|snapshot_id|controls|actions/);
    assert.equal(await teacherFrame.evaluate(()=>window.bad),undefined);
    answer={contentType:'text/html; charset=utf-8',body:reviewHTML.replace('444555','444556')};
    const differentClass=await navigate(selectRead);
    assert.equal(differentClass.verified,false);
    assert.equal(differentClass.identity_evidence.class_scope,false);
    assert.equal(differentClass.table_summary.pending_status_rows,null);
    assert.equal(context.pages().length,tabState);
    const wrongRead=await showNative(observedRead,'Python 1班，Python 2班');
    assert.equal(wrongRead.read_only_rows.length,0);
    assert.equal(wrongRead.diagnostics.native_selection.rejected.single_class,1);
    const controlsOnly='<input type="hidden" name="topicid" value="77"><input type="hidden" id="perspectiveType" value="51">';
    const probeNative=async(html,wrap=false)=>{
      const rows='<ul>'+html+'</ul>';
      await teacherFrame.setContent(controlsOnly+(wrap?'<form>'+rows+'</form>':rows)+
        '<div class="pageDiv"><ul><li class="xl-active">2</li></ul></div>');
      return (await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
    };
    const candidateRow=nativeRow(95,observedRead,classLabel);
    const wrapped=await probeNative(candidateRow,true);
    assert.deepEqual(wrapped.read_only_rows,[]);
    assert.equal(wrapped.diagnostics.dom.inside_form,1);
    assert.equal(wrapped.diagnostics.native_selection.rejected.anchor,1);
    const duplicated=await probeNative(candidateRow+nativeRow(96,observedRead,classLabel));
    assert.deepEqual(duplicated.read_only_rows,[]);
    assert.equal(duplicated.diagnostics.native_selection.duplicate_target,2);
    assert.equal(duplicated.diagnostics.native_selection.duplicate_label,2);
    assert.equal(duplicated.diagnostics.native_selection.eligible,0);
    for (const [invalid,reasons] of [
      [observedRead.replace('clazzid=444555','clazzid=00'),['positive_class']],
      [observedRead.replace('id=3000333','id=0'),['positive_work']],
      [observedRead.replace('from=&','from&'),['wire_format']],
      [observedRead.replace('opaqueField','deleteScore'),['extension_policy']],
      [observedRead.replace('opaqueField','newField'),['extension_form']],
      [observedRead.replace('1234883','text'),['extension_numeric','wire_format']],
      [observedRead.replace('topicid=77','topicid=88'),['first_frame_match','first_control_match']],
      [observedRead.replace('perspectiveType=51','perspectiveType=52'),['second_frame_match','second_control_match']],
      [observedRead.replace('id=3000333','id=notNumeric'),['numeric_3','positive_work']],
      [observedRead+'&duplicateToken=456700',['field_count','distinct_fields','extension_count']]
    ]) {
      const rejected=await showNative(invalid);
      assert.deepEqual(rejected.read_only_rows,[]);
      const counts=rejected.diagnostics.native_selection;
      assert.equal(counts.examined,1);
      assert.equal(counts.eligible,0);
      for (const reason of reasons) assert.equal(counts.rejected[reason],1);
      assert.doesNotMatch(JSON.stringify(counts),/opaqueField|deleteScore|newField|duplicateToken|topicid|perspectiveType|courseid|clazzid|3000333|1234883|444555|456700|https:/);
    }
    assert.equal((await showNative(observedRead.replace('from=&','from&'))).diagnostics.native_selection.wire.bare,1);
    assert.equal((await showNative(observedRead.replace('opaqueField','%6FpaqueField'))).diagnostics.native_selection.wire.encoded,1);
    for (const bad of [observedRead+'&topicid=77',observedRead+'&action=save',observedRead.replace('opaqueField','deleteScore'),
        observedRead.replace('topicid=77','topicid=88'),observedRead.replace('perspectiveType=51','perspectiveType=52'),
        observedRead.replace('id=3000333','id=xxx'),observedRead.replace('1234883','save'),observedRead.replace('opaqueField','%6DaskedToken'),
        observedRead.replace('courseid=121','courseid=167'),observedRead.replace('cpi=322','cpi=123'),
        observedRead.replace(host,'https://mooc2.chaoxing.com'),observedRead.replace('/mark?','/submit?')]) {
      assert.deepEqual((await showNative(bad)).read_only_rows,[]);
    }
    assert.equal(captured.length,2);
    assert.equal((await showNative(observedRead)).list_id,isolated.list_id);
    for (answer of [{status:302,headers:{location:'https://other.invalid/mooc2-ans/work/save'}},
                    {status:307,headers:{location:review}},{status:403,body:'ignored'},
                    {contentType:'text/html',body:'<input type="password">登录'}]) {
      await assert.rejects(navigate(selectRead),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH');
      assert.equal(context.pages().length,tabState);
    }
    assert.deepEqual(captured,Array(6).fill(['GET',true]));
    // A literal zero is an unbound native selector, not an identity. Never
    // repair the URL using the outer class, a selected control or user text.
    const unboundHref=observedRead.replace('clazzid=444555','clazzid=0');
    await teacherFrame.evaluate(()=>history.replaceState(null,'',location.href+'&clazzid=99'));
    const filterScope=host+'/mooc2-ans/work/list?'+isolatedScope+'&clazzid=99&topicid=77&perspectiveType=51&selectClassid=76543219&pages=1';
    const header=(name,option='')=>'<div class="banji_select_box"><a class="banji_select_name" onclick="showClass(this)" href="javascript:;">'+
      '<span class="banji_select_name_text">'+name+'</span></a><ul hidden>'+option+'</ul></div>';
    const drawer=async (items,initialize='')=>{
      await showNative(unboundHref);
      await teacherFrame.evaluate(({markup,init})=>{
        document.body.insertAdjacentHTML('afterbegin',markup);
        window.showClass=el=>{el.nextElementSibling.hidden=false;};
        window.chooseClass=node=>location.assign(node.dataset.url);
        if (init==='post') window.chooseClass=()=>fetch('/mooc2-ans/work/save',{method:'POST'}).catch(()=>{});
      },{markup:header('全部班级',items),init:initialize});
      const active=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
      return {...selectRead,view:'assignment_class_filter',assignment_list_id:active.list_id,assignment_id:active.read_only_rows[0].assignment_id};
    };
    const optionHTML=(name=classLabel)=>'<li data-clazzid="76543219" data-url="'+filterScope+'" onclick="chooseClass(this)">'+name+'</li>';
    await assert.rejects(navigate({...await drawer(optionHTML()),class_name:'Python 11班'}),e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    await assert.rejects(bridge.browse(page,'student',await drawer(optionHTML()),'background'),e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    const ambiguousMenu=await navigate(await drawer(optionHTML()+optionHTML()));
    assert.equal(ambiguousMenu.class_filter.menu.reason,'DUPLICATE');
    assert.equal(ambiguousMenu.class_filter.activated,false);
    assert.doesNotMatch(JSON.stringify(ambiguousMenu),/76543219|chooseClass|https:|opaqueField/);
    const refusedMenu=await navigate(await drawer(optionHTML().replace('chooseClass','deleteClass')));
    assert.equal(refusedMenu.class_filter.activated,false);
    const refusedFilter=await navigate(await drawer(optionHTML(),'post'));
    assert.equal(refusedFilter.class_filter.list_get,0);
    assert.ok(refusedFilter.class_filter.denied>0);
    assert.equal(refusedFilter.class_filter.refused.method,'POST');
    assert.equal(refusedFilter.class_filter.refused.path,'OTHER');
    assert.ok(refusedFilter.class_filter.refused.rejected.includes('method'));
    const wrongFilter=await navigate(await drawer(optionHTML().replace('data-clazzid="76543219"','data-clazzid="76543218"')));
    assert.equal(wrongFilter.class_filter.list_get,0);
    assert.ok(wrongFilter.class_filter.denied>0);
    assert.deepEqual(wrongFilter.class_filter.refused.rejected,['option']);
    const rejected=await navigate(await drawer(optionHTML().replace('data-clazzid=','data-opaque=')
      .replace('chooseClass(this)',"chooseClass(this,'76543219')").replace('&pages=1','&pages=3&opaqueQuery=private-data&search=&courseid=777777')));
    assert.equal(rejected.class_filter.list_get,0);
    const filterReceipt=rejected.class_filter.refused;
    assert.equal(filterReceipt.path,'LIST');
    assert.equal(filterReceipt.method,'GET');
    assert.deepEqual(filterReceipt.rejected,['page','query']);
    assert.deepEqual(filterReceipt.fields.find(x=>x.field==='selectClassid').match,['OPTION','ARGUMENT']);
    assert.ok(filterReceipt.fields.some(x=>x.field==='OTHER' && x.delta==='ADDED'));
    assert.ok(filterReceipt.fields.some(x=>x.field==='courseid' && x.shape==='DUPLICATE'));
    assert.ok(filterReceipt.fields.some(x=>x.field==='topicid' && x.match.includes('HIDDEN')));
    assert.doesNotMatch(JSON.stringify(rejected),/76543219|chooseClass|https:|opaqueQuery|private-data|777777|data-opaque/);
    assert.equal(teacherFrame.url(),listUrl+'&clazzid=99');
    const scopedHTML=header(classLabel)+'<input type="hidden" name="topicid" value="77">'+
      '<input type="hidden" id="perspectiveType" value="51"><ul>'+nativeRow(80,observedRead.replace('clazzid=444555','clazzid=76543219'),classLabel)+'</ul>'+
      '<div class="pageDiv"><ul><li class="xl-active">1</li><li>2</li></ul></div>';
    const filterHits=[];
    await context.route(filterScope,r=>{filterHits.push(r.request().method());return r.fulfill({contentType:'text/html; charset=utf-8',body:scopedHTML});});
    const activated=await navigate(await drawer(optionHTML()));
    assert.equal(activated.class_filter.status,'SELECTED',JSON.stringify(activated.class_filter));
    assert.equal(activated.class_filter.class_bound,1);
    assert.equal(activated.class_filter.matched_work,1);
    assert.equal(activated.class_filter.certified,true);
    assert.equal(activated.frames[1].assignment_list.read_only_rows[0].class_id_bound,true);
    assert.deepEqual(filterHits,['GET']);
    assert.equal(page.url(),shellUrl);
    const directURL=observedRead.replace('clazzid=444555','clazzid=76543219');
    const directHits=[];
    let changeRoster=body=>body;
    await context.route(directURL,r=>{
      directHits.push(r.request().method());
      return r.fulfill({contentType:'text/html; charset=utf-8',body:changeRoster(
        '<h1>循环作业</h1><a href="#">Python 1班</a><p>待批阅</p>'+
        '<input type="hidden" name="clazzid" value="76543219"><input type="hidden" name="workId" value="3000333">'+
        '<table><thead><tr><th>学生姓名</th><th>班级</th><th>状态</th><th>操作</th></tr></thead><tbody>'+
        '<tr><td>sample</td><td>Python 1班</td><td>待批阅</td><td><a href="/mooc2-ans/work/library/review-work?courseid=121&amp;cpi=322&amp;workId=3000333&amp;clazzid=76543219&amp;answerId=222222">批阅</a></td></tr>'+
        '</tbody></table><script>fetch("/mooc2-ans/work/save",{method:"POST"}).catch(()=>{})</script>')});
    });
    const filteredSummary=activated.frames[1].assignment_list;
    const filteredArgs={...selectRead,view:'review_roster_readonly',assignment_list_id:filteredSummary.list_id,
      assignment_id:filteredSummary.read_only_rows[0].assignment_id};
    const scopedRoster=await navigate(filteredArgs);
    assert.deepEqual(scopedRoster.roster.visible_pending.map(row=>row.display_name),['sample']);
    assert.deepEqual(directHits,['GET']);
    assert.equal(scopedRoster.review_read_only,true);
    assert.equal(scopedRoster.verified,false);
    assert.equal(scopedRoster.roster.binding.live.group,'match');
    assert.equal(scopedRoster.roster.binding.raw.work,'match');
    // A repeated native field may corroborate the same scope. Conflicting
    // IDs must fail before any student row is projected, even with valid text.
    changeRoster=body=>body+'<input type="hidden" id="selectClassid" value="76543219">';
    assert.equal((await navigate(filteredArgs)).roster.binding.live.group,'repeat');
    changeRoster=body=>body.replaceAll('3000333','3000334');
    const alternate=await navigate(filteredArgs);
    assert.equal(alternate.roster.binding.raw.work_id,'different');
    assert.deepEqual(alternate.roster.visible_pending.map(row=>row.display_name),['sample']);
    changeRoster=body=>body.replace(/<input type="hidden"[^>]*>/g,'');
    assert.deepEqual((await navigate(filteredArgs)).roster.visible_pending.map(row=>row.display_name),['sample']);
    for (const [change,key,kind] of [
      [body=>body+'<input type="hidden" name="clazzId" value="12345678">','group','mixed'],
      [body=>body.replace('value="3000333"','value="3000334"'),'work','different'],
      [body=>body+'<input type="hidden" name="cpi" value="987654">','cpi','different'],
      [body=>body.replace('<h1>','<span>').replace('</h1>','</span>'),'title',0],
      [body=>body.replace('<a href="#">Python 1班</a>','<span>Python 1班</span>'),'label',0]
    ]) {
      changeRoster=change;
      await assert.rejects(navigate(filteredArgs),error=>{
        const receipt=bridge.failure(error).review_probe;
        assert.equal(receipt.stage,'ROSTER_BINDING');
        assert.equal(receipt.closed,1);
        assert.equal(receipt.roster.raw[key],kind);
        assert.equal(receipt.roster.live[key],kind);
        assert.equal(receipt.roster.grid.name,1);
        assert.equal(receipt.roster.grid.status,1);
        assert.doesNotMatch(JSON.stringify(receipt),/sample|https:|3000333|76543219|12345678|987654|222222/);
        return true;
      });
    }
    const outgoing=[];
    await context.route('**/work/getWorkStudentList*',r=>{outgoing.push(r.request().method());return r.abort();});
    const pendingURL='/mooc2-ans/work/getWorkStudentList?courseid=121&cpi=322&clazzid=76543219&workId=3000333&opaqueInfo=private-material';
    changeRoster=body=>body.replace(/<table>[\s\S]*?<\/table>/,'<div id="studentList"></div>'+
      '<script>fetch("'+pendingURL+'").catch(()=>{});'+
      'fetch("'+pendingURL+'&workId=334455",{method:"POST",body:"private-material"}).catch(()=>{})</script>');
    const unloaded=await navigate(filteredArgs),requests=unloaded.dynamic_evidence.bootstrap.groups;
    assert.equal(unloaded.roster.load_state,'NO_VISIBLE_TABLE');
    assert.equal(unloaded.roster.complete,false);
    assert.deepEqual(unloaded.roster.visible_pending,[]);
    assert.equal(unloaded.dynamic_evidence.shape.host_empty,1);
    const listGET=requests.find(g=>g.shape.verb==='GET').shape;
    assert.equal(listGET.type,'Fetch');
    assert.equal(listGET.script,'document');
    assert.equal(listGET.group,'match');
    assert.equal(listGET.course,'match');
    assert.equal(listGET.account,'match');
    assert.equal(listGET.work,'match');
    assert.equal(listGET.keys.at(-1),'other');
    assert.ok(requests.some(g=>g.shape.verb==='POST' && g.shape.work==='duplicate' && g.shape.body===1));
    assert.doesNotMatch(JSON.stringify(unloaded),/sample|opaqueInfo|private-material|https:|76543219|3000333|334455/);
    assert.deepEqual(outgoing,[]);
    await context.unroute('**/work/getWorkStudentList*');
    changeRoster=body=>body.replace(/<table>[\s\S]*?<\/table>/,table=>{
      const answer=table.match(/<a href="[^"]+">批阅<\/a>/)[0];
      return '<ul><li><span>姓名：sample</span><p>班级：Python 1班</p><em>待批阅</em>'+answer+'</li>'+
        '<li><span>姓名：other</span><p>班级：Python 2班</p><em>待批阅</em>'+answer+'</li>'+
        '<li><span>姓名：mismatch</span><em>待批阅</em>'+answer.replace('clazzid=76543219','clazzid=1234')+'</li></ul>';
    });
    const cards=await navigate(filteredArgs);
    assert.equal(cards.roster.load_state,'BOUND_ROWS');
    assert.deepEqual(cards.roster.visible_pending.map(item=>item.display_name),['sample']);
    assert.equal(cards.roster.binding.actions.other_class,1);
    assert.equal(cards.roster.structure.scope_mismatch,1);
    assert.equal(cards.roster.complete,false);
    const beforeDynamic=context.pages().length;
    const requestsOut=[],scriptURL=host+'/mooc2-ans/work/js/work-table.js';
    const actual=host+'/mooc2-ans/work/mark-list?courseid=121&clazzid=76543219&workid=3000333&submit=1&status=0&onlyMine=0&cpi=322&evaluation=0&sort=&order=&flag=1&search=&filter=0&topicid=77&pages=1&size=20';
    // CDP and Playwright can deliver either order. Both must describe a
    // single top-level declared XHR, aborted before resolution, byte for byte.
    const probeRoster=()=>{
      const gate=bridge.rosterRequests(directURL,{loaded:new Set([scriptURL])},'main');
      gate.declare(scriptURL,{body:'xhr.open("GET","'+actual+'")'});
      const observe=(url=actual,changes={})=>gate.observe({documentURL:directURL,type:'XHR',frameId:'main',requestId:'native-event-a',
        request:{url,method:'GET'},initiator:{type:'script',stack:{callFrames:[{url:scriptURL}]}},...changes});
      const capture=(url=actual,props={})=>gate.interceptedRequest({url:()=>url,method:()=>'GET',postData:()=>null,
        isNavigationRequest:()=>false,resourceType:()=>'xhr',redirectedFrom:()=>null,...props});
      return {gate,observe,capture};
    };
    for (const routeFirst of [true,false]) {
      const {gate,observe,capture}=probeRoster();
      if (!routeFirst) observe();
      const done=capture();
      if (routeFirst) observe();
      done();
      assert.equal(gate.result.route_first,Number(routeFirst));
      assert.equal(gate.take(),actual);
      assert.equal(gate.take(),null);
      assert.doesNotMatch(JSON.stringify(gate.result),/https:|onlyMine|76543219|3000333/);
    }
    for (const [arrange,reason] of [
      [x=>{x.capture()?.();x.capture()?.();x.observe();},'ROUTE_AMBIGUOUS'],
      [x=>{x.observe();x.capture()?.();x.observe();},'AMBIGUOUS'],
      [x=>{x.capture(actual.replace('workid=3000333','workid=3000334'))?.();x.observe();},'ROUTE_MISMATCH'],
      [x=>{x.observe();x.capture(actual.replace('sort=&order=','order=&sort='))?.();},'ROUTE_MISMATCH'],
      [x=>{x.capture();x.observe();},'ROUTE_UNCONFIRMED'],
      [x=>{x.capture(actual,{method:()=>'POST'})?.();x.observe();},'ROUTE_MISSING'],
      [x=>{x.observe();x.capture(actual,{postData:()=>'bad'})?.();},'ROUTE_MISSING'],
      [x=>{x.observe();x.capture(actual,{redirectedFrom:()=>({})})?.();},'ROUTE_MISSING'],
      [x=>{x.observe();x.capture(actual,{resourceType:()=>'fetch'})?.();},'ROUTE_MISSING'],
      [x=>{x.capture()?.();x.observe(actual,{frameId:'nested'});},'UNOBSERVED'],
      [x=>{x.observe(actual,{documentURL:host+'/other'});x.capture()?.();},'UNOBSERVED'],
      [x=>{x.capture()?.();x.observe(actual,{initiator:{stack:{callFrames:[]}}});},'DECLARATION']
    ]) {
      const check=probeRoster();
      arrange(check);
      assert.equal(check.gate.take(),null);
      assert.equal(check.gate.result.gate,reason);
      assert.doesNotMatch(JSON.stringify(check.gate.result),/https:|onlyMine|76543219|3000333/);
    }
    const failedXHR={requestId:'native-event-a',type:'XHR',blockedReason:'inspector'};
    for (const reason of ['inspector','csp']) {
      const {gate,observe}=probeRoster();
      observe();
      gate.failed({...failedXHR,blockedReason:reason});
      assert.equal(gate.result.route_seen,0);
      assert.equal(gate.result.wire_block,reason.toUpperCase());
      assert.equal(gate.take(),actual);
      assert.equal(gate.take(),null);
      assert.doesNotMatch(JSON.stringify(gate.result),/native-event|https:|onlyMine|76543219|3000333/);
    }
    for (const change of [
      x=>x.failed({...failedXHR,requestId:'foreign'}),
      x=>x.failed({...failedXHR,type:'Document'}),
      x=>x.failed({...failedXHR,blockedReason:undefined,errorText:'net::ERR_FAILED',corsErrorStatus:{}}),
      x=>x.failed({...failedXHR,blockedReason:'other'}),
      x=>{x.failed(failedXHR);x.external(failedXHR);},
      x=>{x.external(failedXHR);x.failed(failedXHR);},
      x=>{x.failed(failedXHR);x.failed(failedXHR);},
      x=>{x.failed(failedXHR);x.observe(actual,{redirectResponse:{status:302}});},
      x=>{x.failed(failedXHR);x.observe(actual,{requestId:'native-event-b'});},
      x=>{x.failed(failedXHR);x.capture(actual.replace('workid=3000333','workid=3000334'))?.();}
    ]) {
      const check=probeRoster();
      check.observe();
      change({...check,failed:check.gate.failed,external:check.gate.external});
      assert.equal(check.gate.take(),null);
      assert.doesNotMatch(JSON.stringify(check.gate.result),/native-event|foreign|https:|onlyMine|76543219|3000333/);
    }
    let filterShell='',filterJS='',filteredBody=null;
    let rosterStartDelay=0;
    let listEvent=actual,listResponse,method='GET',repeatRequest=false,redirectList=false,wrongClass=false,customRows='',openSuffix='',hiddenKey='';
    await context.route(scriptURL,r=>r.fulfill({contentType:'application/javascript',body:
      'function observeOther(){const extra=new XMLHttpRequest();extra.open("GET","/mooc2-ans/work/getCount?courseid=121&clazzid=76543219&workId=3000333&cpi=322");extra.send()}observeOther();'+
      'function $(sel){return {val:function(){return document.querySelector(sel).value}}}'+
      'function toMarkWork(obj){if(obj.getAttribute("data")){window.open(obj.getAttribute("data")+"'+openSuffix+'"'+
        (hiddenKey?'+$("#'+hiddenKey+'").val()':'')+');return;}var b=obj.closest("ul").querySelector("input[type=checkbox]");'+
        'var answer=b.getAttribute("workAnswerId");if(!answer){return;}' +
        'window.open("/mooc2-ans/work/library/review-work?courseid=121&clazzid=76543219&workid=3000333&cpi=322&workAnswerId="+answer);}'+
      'function openReview(workAnswerId,studentId){window.open("/mooc2-ans/work/library/review-work?workAnswerId="+workAnswerId)}'+
      filterJS+'function loadRoster(){const xhr=new XMLHttpRequest();xhr.open("'+method+'","'+listEvent+'");xhr.send()}'+
      (rosterStartDelay?'setTimeout(loadRoster,'+rosterStartDelay+');':'loadRoster();')+
      (repeatRequest?'loadRoster();':'')}));
    let wireFailure=false;
    await context.route('**/mooc2-ans/work/mark-list*',r=>{
      requestsOut.push(r.request().method());
      if(wireFailure)return r.abort('connectionreset');
      if (redirectList) return r.fulfill({status:302,headers:{location:host+'/mooc2-ans/work/delete-list'}});
      if(filteredBody && r.request().url()===filteredBody.url)return r.fulfill({contentType:'text/html;charset=utf-8',body:filteredBody.body});
      return r.fulfill(wrongClass?{...listResponse,body:listResponse.body.replaceAll('76543219','76543211')}:listResponse);
    });
    await context.route('**/mooc2-ans/work/delete-list*',r=>{requestsOut.push('forbidden');return r.abort();});
    changeRoster=body=>{
      const table=body.match(/<table>[\s\S]+?<\/table>/)[0];
      listResponse={contentType:'text/html;charset=utf-8',body:(customRows||table)+'<div class="pageDiv"><ul><li class="xl-active">1</li><li>2</li>'+
        '<li class="xl-nextPage">下一页</li></ul></div><script>fetch("/write",{method:"POST"})</script><img src="/write">'};
      return body.replace(table,filterShell+(hiddenKey?'<input type="hidden" id="'+hiddenKey+'" value="">':'')+'<input type="hidden" name="courseid" value="121"><input type="hidden" name="cpi" value="322">'+
        '<input type="hidden" name="selectClassid" value="76543219"><div id="studentList"></div>'+
        '<script src="'+scriptURL+'"></script>');
    };
    rosterStartDelay=2100;
    const lateBefore=directHits.length;
    const lateOnly=await navigate({...filteredArgs,roster_only:true,roster_page:1});
    assert.deepEqual(directHits.slice(lateBefore),['GET']);
    assert.equal(lateOnly.dynamic_evidence.bootstrap.attempts,1);
    assert.equal(lateOnly.dynamic_evidence.bootstrap.read_get,1);
    assert.equal(lateOnly.roster.visible_pending.length,1);
    assert.equal(lateOnly.roster.selected_row,undefined);
    assert.equal(lateOnly.answer_preview,undefined);
    assert.equal(lateOnly.tab_closed,true);
    assert.deepEqual(requestsOut,['GET']);
    requestsOut.length=0;
    rosterStartDelay=0;
    wireFailure=true;
    const beforeFailedRead=directHits.length;
    const failedRead=await navigate(filteredArgs);
    assert.deepEqual(directHits.slice(beforeFailedRead),['GET']);
    const failureProof=failedRead.dynamic_evidence.bootstrap;
    assert.equal(failureProof.gate,'READ_FAILED');
    assert.equal(failureProof.read_get,1);
    assert.equal(failureProof.closed,1);
    assert.equal(failureProof.transport_stage,'WAIT_HEADERS');
    assert.equal(failureProof.network_failure,'CONNECTION');
    assert.deepEqual(requestsOut,['GET']);
    assert.deepEqual(failedRead.roster.visible_pending,[]);
    assert.doesNotMatch(JSON.stringify(failureProof),/https:|sample|76543219|3000333|work-table/);
    requestsOut.length=0;
    wireFailure=false;
    const loaded=await navigate(filteredArgs);
    assert.equal(loaded.dynamic_evidence.bootstrap.gate,'BODY_READ',JSON.stringify(loaded.dynamic_evidence.bootstrap));
    assert.deepEqual(loaded.roster.visible_pending.map(row=>row.display_name),['sample']);
    assert.deepEqual(requestsOut,['GET']);
    assert.equal(loaded.dynamic_evidence.bootstrap.closed,1);
    // Inspector denial precedes routing. This synthetic page must return
    // precisely one read, with the original sandboxed XHR never leaving.
    assert.equal(loaded.dynamic_evidence.bootstrap.wire_block,'INSPECTOR');
    assert.equal(loaded.dynamic_evidence.bootstrap.route_seen,0);
    assert.equal(loaded.dynamic_evidence.bootstrap.route_aborted,0);
    assert.ok([0,1].includes(loaded.dynamic_evidence.bootstrap.route_first));
    assert.equal(loaded.dynamic_evidence.bootstrap.list_handler,'mark-list');
    assert.equal(loaded.dynamic_evidence.bootstrap.work_field,'LOWER');
    assert.equal(loaded.dynamic_evidence.bootstrap.first_page,1);
    assert.equal(loaded.dynamic_evidence.bootstrap.page_limit,20);
    assert.deepEqual(loaded.roster.pagination.visible_pages,[1,2]);
    assert.equal(loaded.roster.pagination.current,1);
    assert.equal(loaded.roster.pagination.next,true);
    assert.equal(loaded.roster.entry.library,1);
    assert.equal(loaded.roster.entry.answer,1);
    assert.equal(loaded.roster.entry.work,1);
    assert.equal(loaded.dynamic_evidence.bootstrap.related_handler,'getCount');
    assert.doesNotMatch(JSON.stringify(loaded.dynamic_evidence),/https:|sample|76543219|3000333|222222|onlyMine|badField/);
    for (const [change,why] of [[actual.replace('workid=3000333','workid=3000334'),'BINDING'],
        [actual.replace('clazzid=76543219','clazzid=12345678'),'BINDING'],
        [actual.replace('status=0','status=0&action=save'),'SHAPE'],
        [actual.replace('workid=3000333','workid=3000333&workId=3000333'),'SHAPE'],
        [actual.replace('workid=3000333','workid=3000333&workId=3000334'),'SHAPE'],
        [actual.replace('mark-list','delete-list'),'ROUTE'],[actual.replace('onlyMine=0','delete=0'),'EXTENSION']]) {
      listEvent=change;
      const result=await navigate(filteredArgs);
      assert.equal(result.dynamic_evidence.bootstrap.gate,why);
      assert.deepEqual(result.roster.visible_pending,[]);
    }
    listEvent=actual;
    repeatRequest=true;
    const twice=await navigate(filteredArgs);
    assert.equal(twice.dynamic_evidence.bootstrap.gate,'AMBIGUOUS');
    assert.deepEqual(requestsOut,['GET']);
    repeatRequest=false;
    method='POST';
    const postRoster=await navigate(filteredArgs);
    assert.equal(postRoster.dynamic_evidence.bootstrap.gate,'UNOBSERVED');
    assert.deepEqual(requestsOut,['GET']);
    method='GET';
    listEvent=actual.replace('workid=3000333','workId=3000333');
    wrongClass=true;
    const mismatchList=await navigate(filteredArgs);
    assert.equal(mismatchList.roster.structure.scope_mismatch,1);
    assert.deepEqual(mismatchList.roster.visible_pending,[]);
    wrongClass=false;redirectList=true;
    const redirectedRoster=await navigate(filteredArgs);
    assert.equal(redirectedRoster.dynamic_evidence.bootstrap.gate,'RESPONSE_REJECTED');
    assert.deepEqual(redirectedRoster.roster.visible_pending,[]);
    assert.deepEqual(requestsOut,['GET','GET','GET']);
    assert.equal(context.pages().length,beforeDynamic);
    wrongClass=false;redirectList=false;
    const rosterCard=(name,answer,person,status,code='openReview',group='76543219')=>
      '<ul class="privateCode" data-clazzid="'+group+'"><li><span class="student_name">'+name+'</span></li>'+
      '<li><p>'+status+'</p></li><li><a href="javascript:;" onclick="'+code+'('+answer+','+person+')">批阅</a></li></ul>';
    customRows=rosterCard('Alpha',4111191,8111191,'待批阅')+rosterCard('Beta',4111192,8111192,'已批阅')+
      rosterCard('NoStatus',4111193,8111193,'')+rosterCard('WrongClass',4111194,8111194,'待批阅','openReview','76543211')+
      rosterCard('Danger',4111195,8111195,'待批阅','saveGrade')+rosterCard('Duplicate',4111196,8111196,'待批阅')+
      rosterCard('DuplicateAgain',4111196,8111197,'待批阅')+rosterCard('Untrusted',4111198,8111198,'待批阅','unknownFunction');
    const nativeList=await navigate(filteredArgs);
    const listFacts=nativeList.roster.binding.native_rows;
    assert.equal(listFacts.rows,8,JSON.stringify(listFacts));
    assert.equal(listFacts.conflict,1);
    assert.equal(listFacts.duplicate,2);
    assert.equal(listFacts.positive,3);
    assert.equal(listFacts.declared_review,6);
    assert.deepEqual(nativeList.roster.native_rows.map(r=>r.display_name),['Alpha','Beta','NoStatus']);
    assert.deepEqual(nativeList.roster.native_rows.map(r=>r.status),['待批阅','已批阅',null]);
    assert.deepEqual(nativeList.roster.visible_pending.map(r=>r.display_name),['Alpha']);
    assert.equal(nativeList.roster.native_rows[0].entry_kind,'DECLARED_REVIEW');
    assert.match(nativeList.roster.native_rows[0].read_only_row,/^[0-9a-f]{64}$/);
    assert.doesNotMatch(JSON.stringify(nativeList),/privateCode|openReview|unknownFunction|WrongClass|Danger|Duplicate|411119[1-8]|811119[1-8]|https:|review-work\?/);
    assert.equal(nativeList.verified,false);
    assert.deepEqual(requestsOut,['GET','GET','GET','GET']);
    assert.equal(context.pages().length,beforeDynamic);
    const nativeItem=(name,status,answer,belongs='76543219',handler='toMarkWork(this)')=>
      '<ul class="privateCode" data-clazzid="'+belongs+'"><li><input type="checkbox" value="'+answer+'" workAnswerId="'+answer+'"></li>'+
      '<li class="workColumnName"><div class="flName">'+name+'</div></li><li>34564222</li><li>2025-05-02</li><li>A</li>'+
      '<li><span>'+status+'</span></li><li></li><li></li><li><input type="text" name="score"></li>'+
      '<li><p><a href="javascript:;" onclick="'+handler+'">批阅</a></p></li></ul>';
    customRows=nativeItem('测试甲','待批阅',4111151)+nativeItem('测试乙','已批阅',4111152)+
      nativeItem('测试丙','已提交',4111153)+nativeItem('超出班级','待批阅',4111154,'76543211')+
      nativeItem('非法写入','待批阅',4111155,'76543219','saveGrade(this)')+
      nativeItem('重复甲','待批阅',4111156)+nativeItem('重复乙','待批阅',4111156);
    const answerHits=[];
    const boundAnswer=host+'/mooc2-ans/work/library/review-work?courseid=121&clazzid=76543219&workid=3000333&cpi=322&workAnswerId=4111151';
    await context.route(boundAnswer,r=>{
      answerHits.push(r.request().method());
      return r.fulfill({contentType:'text/html; charset=utf-8',body:'<h1>循环作业</h1><span>Python 1班</span><span>测试甲</span>'+
        '<input type="hidden" name="courseid" value="121"><input type="hidden" name="cpi" value="322">'+
        '<input type="hidden" name="workid" value="3000333"><input type="hidden" name="clazzid" value="76543219">'+
        '<input type="hidden" name="workAnswerId" value="4111151"><div class="questionLi">'+
        '<h3 class="question-title">列出结果</h3><div class="student-answer"><pre>print(13)</pre><script>fetch("/write")</script></div></div>'});
    });
    // A provider can suppress the grade editor or keep a hidden backing
    // input. Neither may suppress identity or permission checks for reading.
    customRows=customRows.replace('<input type="text" name="score">','')
      .replace('<input type="text" name="score">','<input type="hidden" name="score">');
    const tenCells=await navigate(filteredArgs);
    const columnFacts=tenCells.roster.binding.native_rows;
    assert.equal(columnFacts.rows,7,JSON.stringify(columnFacts));
    assert.equal(columnFacts.name,6);
    assert.equal(columnFacts.status,7);
    assert.equal(columnFacts.columns.nonhidden_input,5);
    assert.equal(columnFacts.columns.passed,6);
    assert.equal(columnFacts.columns.one_checkbox,7);
    assert.equal(columnFacts.columns.one_handler,6);
    assert.equal(columnFacts.columns.mark_this,6);
    assert.equal(columnFacts.columns.declared,6);
    assert.equal(columnFacts.columns.status_slot,7);
    assert.equal(columnFacts.templates[0].profile.column_gates.nonhidden_input,0);
    assert.equal(columnFacts.templates[0].profile.column_gates.passed,1);
    assert.equal(columnFacts.conflict,1);
    assert.equal(columnFacts.duplicate,2);
    assert.deepEqual(tenCells.roster.native_rows.map(r=>r.display_name),['测试甲','测试乙','测试丙']);
    assert.deepEqual(tenCells.roster.visible_pending.map(r=>r.display_name),['测试甲']);
    assert.equal(columnFacts.templates[0].profile.handler.reader.checkbox,1);
    assert.ok(columnFacts.templates[0].profile.handler.keys.includes('workanswerid'));
    assert.equal(columnFacts.templates[0].profile.handler.review,1);
    assert.doesNotMatch(JSON.stringify(tenCells),/privateCode|411115|76543219|34564222|3000333|toMarkWork|javascript:|批阅入口|超出班级|非法写入|重复甲/);
    assert.equal(tenCells.roster.native_rows[0].entry_kind,'DECLARED_REVIEW');
    assert.equal(tenCells.verified,false);
    assert.deepEqual(requestsOut,Array(5).fill('GET'));
    assert.equal(tenCells.roster.answer_probe?.stage,'READ_ONLY_ANSWER',JSON.stringify(tenCells.roster.answer_probe));
    assert.deepEqual(answerHits,['GET']);
    assert.deepEqual(tenCells.answer_preview.questions.map(q=>q.response),['print(13)']);
    assert.deepEqual(tenCells.answer_preview.questions.map(q=>q.prompt),['列出结果']);
    assert.equal(tenCells.roster.answer_probe.activated,1);
    assert.equal(tenCells.roster.answer_probe.closed,1);
    assert.equal(context.pages().length,beforeDynamic);
    customRows=nativeItem('无身份','待批阅',4111158).replace('type="checkbox"','type="hidden"')
      .replace('<a href="javascript:;"','<a data="'+boundAnswer+'" href="javascript:;"')
      .replace('workAnswerId="4111158"','workAnswerId="4111151"');
    const rejectedRow=await navigate(filteredArgs);
    assert.equal(rejectedRow.roster.binding.native_rows.columns.one_checkbox,0);
    assert.equal(rejectedRow.roster.binding.native_rows.columns.data_present,1);
    assert.equal(rejectedRow.roster.binding.native_rows.templates[0].structure.native_link.present,1);
    assert.equal(rejectedRow.roster.binding.native_rows.columns.passed,0);
    assert.deepEqual(rejectedRow.roster.native_rows,[]);
    assert.doesNotMatch(JSON.stringify(rejectedRow),/411115[18]|无身份|workAnswerId=|https:/);
    assert.deepEqual(answerHits,['GET']);
    // A second independent action is not an answer opener and is never
    // copied as an event listener. The unique real control carries its own
    // provider link, with no cpi in the link and a positive native row id.
    const nativeDestination=boundAnswer.replace('&cpi=322&workAnswerId=4111151',
      '&workanswerid=4111151&flag=0&from=&sort=&order=&status=0&pages=1&size=20&topicid=77');
    let mismatchedCpi=false;
    const answerReads=[];
    await context.route(nativeDestination,r=>{
      answerReads.push(r.request().method());
      return r.fulfill({contentType:'text/html; charset=utf-8',body:
        '<h1>循环作业</h1><span>Python 1班</span><span>测试甲</span>'+
        '<input type="hidden" name="courseid" value="121"><input type="hidden" name="cpi" value="'+(mismatchedCpi?'989898':'322')+'">'+
        '<input type="hidden" name="workid" value="3000333"><input type="hidden" name="clazzid" value="76543219">'+
        '<input type="hidden" name="workAnswerId" value="4111151"><div class="questionLi">'+
        '<h3 class="question-title">列出结果</h3><div class="student-answer"><pre>print(13)</pre></div></div>'});
    });
    const pairItem=(name,answer,route,action='saveGrade(this)')=>nativeItem(name,'待批阅',answer)
      .replace('<ul class="privateCode" data-clazzid="76543219">','<ul id="912333" data-opaque="'+answer+'">')
      .replace('value="'+answer+'" workAnswerId="'+answer+'"','value=""')
      .replace('<a href="javascript:;"','<a data="'+route+'" href="javascript:;"')
      .replace('</a></p>','</a><a onclick="'+action+'" href="#">退回</a></p>');
    customRows=pairItem('测试甲',4111151,nativeDestination);
    const dual=await navigate(filteredArgs);
    assert.deepEqual(dual.roster.native_rows.map(r=>r.display_name),['测试甲']);
    const gate=dual.roster.binding.native_rows.templates[0];
    assert.equal(gate.profile.column_gates.one_handler,1);
    assert.equal(gate.profile.column_gates.handlers,2);
    assert.equal(gate.profile.column_gates.mark_handlers,1);
    assert.equal(gate.structure.native_link.row_attrs.length,2);
    assert.equal(gate.structure.native_link.row_attrs[0].answer,0);
    assert.equal(gate.structure.native_link.row_attrs[1].answer,1);
    assert.equal(gate.structure.native_link.cpi_omitted,1);
    assert.equal(dual.roster.answer_probe.stage,'READ_ONLY_ANSWER',JSON.stringify(dual.roster.answer_probe));
    assert.deepEqual(dual.answer_preview.questions.map(q=>q.response),['print(13)']);
    assert.doesNotMatch(JSON.stringify(dual),/411115|76543219|34564222|3000333|912333|toMarkWork|saveGrade|javascript:|data-opaque|https:/);
    mismatchedCpi=true;
    const foreignAccount=await navigate(filteredArgs);
    assert.equal(foreignAccount.roster.answer_probe.stage,'DESTINATION_SCOPE');
    assert.equal(foreignAccount.roster.answer_probe.binding.cpi,0);
    assert.equal(foreignAccount.answer_preview,undefined);
    assert.deepEqual(answerReads,['GET','GET']);
    mismatchedCpi=false;
    for (const bad of [
        pairItem('同名控件',4111151,nativeDestination,'toMarkWork(this)'),
        pairItem('错页',4111151,nativeDestination.replace('clazzid=76543219','clazzid=76543210')),
        pairItem('危险操作',4111151,nativeDestination.replace('flag=0','save=1')),
        pairItem('冲突答卷',4111152,nativeDestination)]) {
      customRows=bad;
      const result=await navigate(filteredArgs);
      assert.equal(result.roster.answer_probe?.read_get||0,0);
      assert.equal(result.answer_preview,undefined);
      assert.deepEqual(answerReads,['GET','GET']);
    }
    customRows=pairItem('测试甲',4111151,nativeDestination);
    openSuffix='&viewType=1';
    await context.route(nativeDestination+openSuffix,r=>{
      answerReads.push(r.request().method());
      return r.fulfill({contentType:'text/html; charset=utf-8',body:
        '<h1>循环作业</h1><span>Python 1班</span><span>测试甲</span>'+
        '<input type="hidden" name="courseid" value="121"><input type="hidden" name="cpi" value="322">'+
        '<input type="hidden" name="workid" value="3000333"><input type="hidden" name="clazzid" value="76543219">'+
        '<input type="hidden" name="workAnswerId" value="4111151"><div class="questionLi">'+
        '<h3 class="question-title">列出结果</h3><div class="student-answer"><pre>print(13)</pre></div></div>'});
    });
    const trailing=await navigate(filteredArgs);
    const nativeCheck=trailing.roster.answer_probe;
    assert.equal(nativeCheck.stage,'READ_ONLY_ANSWER',JSON.stringify(nativeCheck));
    assert.equal(nativeCheck.difference.equal,12);
    assert.equal(nativeCheck.difference.changed,0);
    assert.equal(nativeCheck.difference.added,1);
    assert.equal(nativeCheck.difference.prefix,1);
    assert.equal(nativeCheck.difference.literal,1);
    assert.equal(nativeCheck.difference.argument,1);
    assert.equal(nativeCheck.provider_extension,1);
    assert.equal(nativeCheck.row_data,0);
    assert.deepEqual(answerReads,['GET','GET','GET']);
    assert.deepEqual(trailing.answer_preview.questions.map(q=>q.response),['print(13)']);
    await context.unroute(nativeDestination+openSuffix);
    for (const deniedSuffix of ['&viewType=1&other=2','&workanswerid=4111152','&publish=1','&readPath=https://external.invalid']) {
      openSuffix=deniedSuffix;
      const rejected=await navigate(filteredArgs);
      assert.equal(rejected.roster.answer_probe?.read_get||0,0);
      assert.equal(rejected.answer_preview,undefined);
      assert.deepEqual(answerReads,['GET','GET','GET']);
      assert.doesNotMatch(JSON.stringify(rejected),/https:|external.invalid|411115[12]|\bcode=/);
    }
    hiddenKey='backUrl';
    openSuffix='&backUrl=';
    await context.route(nativeDestination+openSuffix,r=>{
      answerReads.push(r.request().method());
      return r.fulfill({contentType:'text/html;charset=utf-8',body:
        '<h1>循环作业</h1><span>Python 1班</span><span>测试甲</span>'+
        '<input type="hidden" name="courseid" value="121"><input type="hidden" name="cpi" value="322">'+
        '<input type="hidden" name="workid" value="3000333"><input type="hidden" name="clazzid" value="76543219">'+
        '<input type="hidden" name="workAnswerId" value="4111151"><div class="questionLi">'+
        '<h3 class="question-title">列出结果</h3><div class="student-answer"><pre>print(13)</pre></div></div>'});
    });
    const emptyReturn=await navigate(filteredArgs);
    const returnCheck=emptyReturn.roster.answer_probe;
    assert.equal(returnCheck.stage,'READ_ONLY_ANSWER',JSON.stringify(returnCheck));
    assert.equal(returnCheck.difference.rule,'URL');
    assert.equal(returnCheck.difference.bound_empty,1);
    assert.deepEqual(answerReads,Array(4).fill('GET'));
    await context.unroute(nativeDestination+openSuffix);
    for (const [key,suffix] of [['backUrl','&backUrl=https://external.invalid'],['publish','&publish='],
        ['isScore','&isScore=1'],['apiToken','&apiToken='],['other','&backUrl=']]) {
      hiddenKey=key;
      openSuffix=suffix;
      const rejected=await navigate(filteredArgs);
      assert.equal(rejected.roster.answer_probe?.read_get||0,0);
      assert.equal(rejected.answer_preview,undefined);
      assert.deepEqual(answerReads,Array(4).fill('GET'));
    }
    hiddenKey='';
    openSuffix='';
    await context.unroute(nativeDestination);
    // Inert frames and marked answer columns are common on the official
    // read page. None of the student's markup may become active content.
    const readers=require('../../services/chaoxing-browser/readers.cjs');
    let assetHits=[];
    await context.route('**/files/test.py',r=>{
      assetHits.push(r.request().method());
      return r.fulfill({contentType:'text/plain;charset=utf-8',body:'print("sample")'});
    });
    await context.route('**/images/test.png',r=>{
      assetHits.push(r.request().method());
      return r.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYGAAAAAEAAH2FzhVAAAAAElFTkSuQmCC','base64')});
    });
    await context.route(nativeDestination,r=>r.fulfill({contentType:'text/html;charset=utf-8',body:
      '<iframe src="/write"></iframe><h1>循环作业</h1><span>Python 1班</span><span>测试甲</span>'+
      '<input type="hidden" name="courseid" value="121"><input type="hidden" name="workid" value="3000333">'+
      '<input type="hidden" name="clazzid" value="76543219"><input type="hidden" name="workanswerid" value="4111151">'+
      '<div class="mark_item"><h3 class="mark_name">首题<img src="/images/test.png"></h3>'+
      '<div class="mark_answer_infor"><pre>print(17)</pre><script>fetch("/write")</script>'+
      '<a download href="/files/test.py">附件</a><img src="/work/delete"></div></div>'}));
    const marked=await navigate(filteredArgs);
    assert.equal(marked.roster.answer_probe.stage,'READ_ONLY_ANSWER',JSON.stringify(marked.roster.answer_probe));
    assert.equal(marked.roster.answer_probe.binding.frames,1);
    const staticRead=marked.answer_preview;
    assert.equal(staticRead.questions[0].response,'print(17)\n附件');
    assert.equal(staticRead.materials_incomplete,true);
    assert.equal(staticRead.resources.length,2,JSON.stringify(staticRead));
    assert.equal(staticRead.unavailable_shapes[0].cause,'SAME_PATH');
    assert.equal(staticRead.unavailable_shapes[0].part,'response');
    assert.doesNotMatch(JSON.stringify(staticRead.unavailable_shapes),/delete|https?:|chaoxing\.com|objectid|4111151/);
    assert.equal(staticRead.unavailable,1);
    assert.doesNotMatch(JSON.stringify(staticRead),/https?:|test\.py|4111151|\/write|\/work\/delete/);
    const snapshotPage=await readers.selectById(context.pages(),staticRead.page_id);
    assert.deepEqual(assetHits,[]);
    const [pic,codeFile]=staticRead.resources;
    assert.equal((await readers.readResource(snapshotPage,'teacher',pic.resource_id)).mimeType,'image/png');
    assert.equal((await readers.readResource(snapshotPage,'teacher',codeFile.resource_id)).text,'print("sample")');
    await assert.rejects(readers.readResource(page,'teacher',codeFile.resource_id),e=>e.code==='RESOURCE_NOT_FOUND');
    assert.deepEqual(assetHits,['GET','GET']);
    await snapshotPage.close();
    await context.unroute('**/images/test.png');
    await context.unroute('**/files/test.py');
    await context.unroute(nativeDestination);
    // The native library template echoes course and class but has no
    // display fields, account query or answer inputs. Never follow frames.
    const mixedCaseDestination=nativeDestination.replace('workanswerid=','workAnswerId=');
    customRows=pairItem('测试甲',4111151,mixedCaseDestination);
    let conflictField='';
    await context.route(mixedCaseDestination,r=>r.fulfill({contentType:'text/html;charset=utf-8',body:
      '<input type="hidden" name="courseid" value="121"><input type="hidden" name="clazzid" value="76543219">'+
      conflictField+'<iframe src="/work/update"></iframe><article role="article">'+
      Array.from({length:15},(_,i)=>'<div class="mark_item"><h3 class="mark_name">题目'+(i+1)+'</h3>'+
        '<div class="mark_answer"><span>我的答案：</span><p>print('+i+')</p><span class="correctAnswer">禁止混入</span>'+
        '<div class="mark_answer_score"><input type="text" value="wrong"></div><script>fetch("/work/delete")</script></div></div>').join('')+'</article>'}));
    const linkedSubmission=await navigate(filteredArgs);
    assert.equal(linkedSubmission.roster.answer_probe.binding.proof,'BOUND_NATIVE_ROW',JSON.stringify(linkedSubmission.roster.answer_probe));
    const observedBinding=linkedSubmission.roster.answer_probe.binding;
    assert.deepEqual([observedBinding.candidates,observedBinding.native_shape,observedBinding.answer_keys,
      observedBinding.answer_key_match,observedBinding.paired_all],[15,1,1,1,1]);
    assert.equal(linkedSubmission.answer_preview.questions.length,15);
    assert.equal(linkedSubmission.answer_preview.questions[1].response,'print(1)');
    assert.equal(linkedSubmission.answer_preview.questions[1].answer_source,'STUDENT_LABEL');
    assert.equal(linkedSubmission.answer_preview.questions[1].reference_answer,'禁止混入');
    assert.doesNotMatch(JSON.stringify(linkedSubmission.answer_preview),/work\/delete|4111151|fetch\(/);
    assert.equal(linkedSubmission.answer_preview.write_enabled,false);
    for (const key of ['workAnswerId','workid','clazzid','courseid','cpi']) {
      conflictField='<input type="hidden" name="'+key+'" value="888888">';
      const denied=await navigate(filteredArgs);
      assert.equal(denied.roster.answer_probe.stage,'DESTINATION_SCOPE');
      assert.equal(denied.answer_preview,undefined);
      assert.doesNotMatch(JSON.stringify(denied.roster.answer_probe),/print\(|测试甲|禁止混入|888888/);
    }
    await context.unroute(mixedCaseDestination);
    // The native teacher panel is not the student's answer. Scope the two
    // inline labels independently even when an editor sits beside them.
    await context.route(mixedCaseDestination,r=>r.fulfill({contentType:'text/html;charset=utf-8',body:
      '<input type="hidden" name="courseid" value="121"><input type="hidden" name="clazzid" value="76543219">'+
      Array.from({length:15},(_,i)=>'<div class="mark_item"><h3 class="mark_name">'+(i+1)+'（'+(i<13?'单选题，5分':'编程题，17.5分')+'）题面</h3>'+
        (i<13?'<ul class="mark_option"><li>A. True</li><li>B. False</li></ul>'+
           '<div class="mark_answer"><span>学生答案：</span><b>A</b><span>正确答案：</span><b>B</b></div>':
           '<div class="mark_answer"><div>快速打分</div><p>题目批语</p><span>相似度查询</span><textarea>私人教师评语</textarea>'+
           '<input type="hidden" value="invalidStudent"><div hidden>privateAccount</div></div>')+
        '<script>fetch("/work/delete")</script></div>').join('')}));
    const separated=await navigate(filteredArgs);
    const material=separated.answer_preview;
    assert.equal(material.questions.length,15);
    const firstChoice=material.questions[0];
    assert.equal(firstChoice.question_type,'单选题');
    assert.equal(firstChoice.max_score,5);
    assert.deepEqual(firstChoice.options,['A. True','B. False']);
    assert.equal(firstChoice.response,'A');
    assert.equal(firstChoice.reference_answer,'B');
    assert.equal(material.questions[13].max_score,17.5);
    assert.equal(material.questions[13].response,'');
    assert.equal(material.questions[14].answer_source,'UNRESOLVED');
    assert.equal(material.materials_incomplete,true);
    assert.equal(separated.roster.answer_probe.binding.blocked,2);
    assert.ok(material.question_layouts.length>=2);
    assert.doesNotMatch(JSON.stringify(material),/快速打分|题目批语|相似度查询|私人教师评语|invalidStudent|privateAccount|fetch\(|work\/delete/);
    await context.unroute(mixedCaseDestination);
    const downloadHits=[];
    await context.route('**/ananas/status/obj_sample_15',route=>{
      downloadHits.push(route.request().method());
      return route.fulfill({json:{objectid:'obj_sample_15',filename:'submission.py',download:'https://d0.cldisk.com/files/code.py'}});
    });
    await context.route('**/images/submission.png',route=>{
      downloadHits.push(route.request().method());
      return route.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYGAAAAAEAAH2FzhVAAAAAElFTkSuQmCC','base64')});
    });
    await context.route(mixedCaseDestination,r=>r.fulfill({contentType:'text/html;charset=utf-8',body:
      '<input type="hidden" name="courseid" value="121"><input type="hidden" name="clazzid" value="76543219">'+
      '<div class="mark_item"><h3 class="mark_name">14（编程题，10分）截图</h3>'+
      '<div class="mark_answer"><dl hidden class="mark_color_mark_Pic_student_Ans"><dt><i>学生答案：</i></dt><dd class="stu-Answer"><p><img class="ans_img" src="/images/submission.png"></p>'+
      '<a onclick="change()"><img src="/images/edit.png">修改</a></dd></dl>'+
      '<div class="mark_answer_score"><img src="/images/thumb.png">快速打分</div>'+
      '<dl class="mark_color_hidden_Answer_Text_Wrap"><dt><i>正确答案：</i></dt><dd><img class="icon" src="/images/ok.png">参考输出</dd></dl></div></div>'+
      '<div class="mark_item"><h3 class="mark_name">15（程序设计题，12分）源码</h3>'+
      '<div class="mark_answer"><dl hidden class="mark_color_mark_Pic_student_Ans"><dt><i>学生答案：</i></dt><dd class="stu Answer"><div class="Attach" data="obj_sample_15">'+
      '<img src="/images/icon.png"><span>源代码</span></div><button>题目批语</button></dd></dl>'+
      '<dl><dt><i>参考答案：</i></dt><dd>参考示例</dd></dl><div class="mark_answer_score"><div class="Attach" data="ignore_12345">教师下载</div></div></div><div class="file-Attach" data="placeholder_123"><div>无法确认.py</div></div></div>'+
      '<div class="mark_item"><h3 class="mark_name">3（论述题，5分）界面截图</h3><div class="mark_answer_wrapper">'+
      '<dl class="mark_color_mark_Pic_student_Ans"><dt><i>学生答案：</i></dt><dd class="stu_AnswerPlatform extra"><p><img class="ans_img" src="/images/no-rule.png"></p></dd></dl>'+
      '<dl class="mark_color_hidden_Answer_Text_Wrap"><dt><i>参考答案：</i><span>隐藏的参考区域</span><img src="/images/icon-key.png"></dt></dl>'+
      '</div><div class="mark_answer"><div class="mark_answer_score"><img src="/images/rubric.png">评分</div></div></div>'+
      '<div class="mark_item"><h3 class="mark_name">4（论述题，5分）冲突</h3><div class="mark_answer">'+
      '<dl class="mark_color_mark_Pic_student_Ans"><dt><i>学生答案：</i></dt><dd class="stu_Answer"><img class="ans_img" src="/images/duplicate.png"></dd></dl>'+
      '<dl><dt><i>学生答案：</i></dt><dd class="stu_Answer"><img class="ans_img" src="/images/other.png"></dd></dl></div></div>'+
      '<div class="mark_item"><h3 class="mark_name">5（论述题，5分）空答</h3><div class="mark_answer">'+
      '<dl class="mark_color_mark_Pic_student_Ans"><dt><i>学生答案：</i></dt><dd class="stu_Answer"></dd></dl>'+
      '<dl class="mark_color_hidden_Answer_Text_Wrap"><dt></dt></dl></div></div>'}));
    const scopedAssets=(await navigate(filteredArgs)).answer_preview;
    assert.deepEqual(scopedAssets.resources.map(a=>[a.kind,a.number,a.part]),[['image',1,'response'],['attachment',2,'response'],['image',3,'response']]);
    assert.equal(scopedAssets.questions[2].answer_source,'STUDENT_MATERIAL');
    assert.equal(scopedAssets.questions[2].reference_answer,'');
    assert.equal(scopedAssets.questions[2].material_binding.replies,0);
    assert.equal(scopedAssets.questions[2].material_binding.guards.reference_free,1);
    assert.equal(scopedAssets.questions[2].material_binding.guards.direct_dd,1);
    assert.equal(scopedAssets.questions[2].material_binding.exact,1);
    assert.equal(scopedAssets.questions[3].material_binding.exact,0);
    assert.equal(scopedAssets.questions[3].image_count,0);
    assert.equal(scopedAssets.questions[4].answer_source,'STUDENT_FIELD');
    assert.equal(scopedAssets.questions[4].image_count,0);
    assert.equal(scopedAssets.materials_incomplete,true);
    assert.equal(scopedAssets.questions[0].answer_source,'STUDENT_MATERIAL');
    assert.equal(scopedAssets.questions[1].file_count,1);
    const adjacentFile=scopedAssets.questions[1].sibling_attachments[0];
    assert.equal(adjacentFile.scope,'QUESTION_SIBLING_UNCONFIRMED');
    assert.equal(adjacentFile.class_shape,'FAMILY');
    assert.equal(adjacentFile.object_count,1);
    assert.equal(adjacentFile.student_match,0);
    assert.equal(adjacentFile.reference_match,0);
    assert.equal(adjacentFile.code,1);
    assert.doesNotMatch(JSON.stringify(scopedAssets),/placeholder_123|无法确认/);
    assert.equal(scopedAssets.questions[0].material_binding.exact,1);
    assert.equal(scopedAssets.questions[0].reference_answer,'参考输出');
    assert.deepEqual(downloadHits,[]);
    assert.doesNotMatch(JSON.stringify(scopedAssets),/obj_sample_15|ignore_12345|https?:|submission\.png/);
    // The response is inert. Empty DDs, scripts stripped by the sanitizer
    // and unrelated review attachments must never supply an answer or grade.
    assert.equal(scopedAssets.questions[4].material_binding.submission_check.cell,'EMPTY_UNCONFIRMED');
    await context.unroute(mixedCaseDestination);
    const beforeNoResponse=new Set(context.pages());
    let paperSlots='';
    const emptyItem=(num,body='',after='',tag='',flags='')=>
      '<div class="mark_item"><h3 class="mark_name">'+num+'（程序设计题，6.7分）边界</h3>'+
      '<div class="mark_answer"><dl class="mark_color_mark_Pic_student_Ans" '+flags+'><dt><i>学生答案：</i>'+
      '<span class="wordNumLabel" data="0">0字</span>'+tag+'</dt><dd class="stu_Answer">'+body+'</dd></dl>'+
      '<dl><dt><i>标准答案：</i></dt><dd><img class="ans_img" src="/images/key.png">'+
      '<a href="/teacher/key.py" download>参考附件</a>参考源码</dd></dl></div>'+
      '<div class="mark_answer_score"><div class="Attach" data="teacher_demo_45">仅教师可用</div></div>'+after+'</div>';
    const unattended='<span class="answer-status">未作答</span>';
    const stamped='data-answer-status="unanswered"';
    const gradedEmpty=emptyItem(1)+
      emptyItem(2,'<template><img src="/lost.png"></template>')+
      emptyItem(3,'','<div class="documentAttach" data="434562"><div>文件声明</div></div>')+
      emptyItem(4,'','<input type="hidden" name="studentFileIds" value="abc98764">')+
      emptyItem(5,'','',unattended,stamped)+
      emptyItem(6,'','',unattended)+
      emptyItem(7,'<iframe src="/wrong/grade"></iframe>','',unattended,stamped)+
      emptyItem(8,'<textarea name="studentAnswer">RAW_DEFERRED_CODE</textarea>')+
      emptyItem(9,'<script>fetch("/wrong/grade")</script>')+
      emptyItem(10,'','',unattended,stamped).replace('0字','1字')+
      emptyItem(11,'<div class="editor"><iframe src="about:blank"></iframe></div>')+
      emptyItem(12,'<script type="text/plain">SYNTHETIC_SOURCE</script>')+
      emptyItem(13,'','<iframe srcdoc="OUTSIDE_CELL"></iframe>')+
      emptyItem(14,'','',unattended,stamped).replace('参考源码','<iframe srcdoc="KEY_ONLY"></iframe>参考源码');
    await context.route(mixedCaseDestination,r=>r.fulfill({contentType:'text/html;charset=utf-8',body:
      '<input type="hidden" name="courseid" value="121"><input type="hidden" name="clazzid" value="76543219">'+gradedEmpty+paperSlots}));
    const emptyPage=(await navigate(filteredArgs)).answer_preview;
    assert.ok(emptyPage);
    const states=emptyPage.questions.map(q=>q.material_binding.submission_check);
    assert.equal(states[0].cell,'EMPTY_UNCONFIRMED');
    assert.equal(states[0].word_status,'ZERO');
    assert.equal(states[0].word_data,'ZERO');
    assert.equal(states[0].slots.rejected>0,true);
    assert.equal(states[1].cell,'DEFERRED_OR_EMBEDDED');
    assert.equal(states[2].cell,'UNRESOLVED_ATTACHMENT_SCOPE');
    assert.equal(states[3].slots.student_declared,1);
    assert.equal(states[4].cell,'NATIVE_UNANSWERED',JSON.stringify(states[4]));
    assert.equal(states[5].cell,'EMPTY_UNCONFIRMED');
    assert.equal(states[6].cell,'DEFERRED_OR_EMBEDDED');
    assert.equal(states[7].slots.input,1);
    assert.equal(states[8].raw_deferred,1);
    assert.equal(states[9].cell,'EMPTY_UNCONFIRMED');
    const audit=emptyPage.questions.map(q=>q.material_binding.embedded);
    assert.equal(audit[1].template,1);
    assert.equal(audit[6].remote,1);
    assert.equal(audit[8].script,1);
    assert.equal(audit[10].editor,1);
    assert.equal(audit[10].frame,1);
    assert.equal(audit[10].remote,0);
    assert.equal(audit[11].plain,1);
    assert.equal(audit[12],undefined);
    assert.equal(audit[13],undefined);
    assert.equal(states[10].cell,'DEFERRED_OR_EMBEDDED');
    assert.equal(states[11].cell,'DEFERRED_OR_EMBEDDED');
    assert.doesNotMatch(JSON.stringify(audit),/SYNTHETIC_SOURCE|OUTSIDE_CELL|KEY_ONLY|about:blank|wrong/);
    assert.ok(emptyPage.questions.every(q=>!q.response && !q.image_count && !q.file_count));
    assert.ok(emptyPage.materials_incomplete);
    assert.equal((emptyPage.resources||[]).filter(r=>r.part==='response').length,0);
    assert.doesNotMatch(JSON.stringify(states),/RAW_DEFERRED_CODE|teacher_demo_45|abc98764|https?:|434562|key\.png|参考源码/);
    assert.deepEqual(downloadHits,[]);
    paperSlots='<input type="hidden" name="studentAttachmentIds" value="private_value">'+
      '<div class="submissionFile"><a download href="/unsafe/source.zip">下载附件</a></div>'+
      '<script>loadStudentFiles();fetch("/wrong/grade")</script>';
    paperSlots+=emptyItem(15,'<div class="editor"><iframe src="about:blank"></iframe></div><img class="ans_img" src="/images/key.png">');
    // Only a declared, matching native object in the unique student DD
    // can survive remote-frame removal. Frame navigation remains forbidden.
    const upload=(id,ext='py')=>'<div class="native-frame"><iframe data-objectid="'+id+'" src="/files/'+id+'.'+ext+'"></iframe></div>';
    const digest=n=>String(n).padStart(32,'a');
    paperSlots+=emptyItem(16,upload(digest(16)))+
      emptyItem(17,upload(digest(17),'png'))+
      emptyItem(18,upload(digest(18)).replace('/files/','https://unknown.invalid/files/'))+
      emptyItem(19,upload(digest(19)).replace('/files/','/wrong/grade/'))+
      emptyItem(20,upload(digest(20)).replace('.py','.py?save=1'))+
      emptyItem(21,upload(digest(21)).replace('data-objectid','srcdoc="no" data-objectid'))+
      emptyItem(22,upload(digest(22)).replace('/files/'+digest(22),'/files/'+digest(32)))+
      emptyItem(23,upload(digest(23))).replace('参考源码',upload(digest(23))+'参考源码')+
      emptyItem(24,upload(digest(24)))+emptyItem(25,upload(digest(24)))+
      emptyItem(26,upload(digest(26))+upload(digest(27)))+
      emptyItem(27,'<div class="teacher-comment">'+upload(digest(28))+'</div>')+
      emptyItem(28,'',upload(digest(29)))+
      emptyItem(29,'').replace('参考源码',upload(digest(30))+'参考源码')+
      emptyItem(30,upload(digest(31))).replace('</dd></dl>','</dd></dl><dl><dt><i>学生答案：</i></dt><dd></dd></dl>');
    const sampleFrame=(field,n,path)=>'<div><iframe '+field+'="'+digest(n)+'" src="'+path+'"></iframe></div>';
    paperSlots+=emptyItem(31,sampleFrame('objectid',41,'/file/'+digest(41)+'/submitted.py'))+
      emptyItem(32,sampleFrame('data-object-id',42,'/file/preview.html?objectId='+digest(42)+'&amp;filename=PRIVATE_FILE&amp;unknownKey=PRIVATE_PARAMETER'))+
      emptyItem(33,sampleFrame('data-objectid',43,'/file/private_'+digest(43)+'.png?fid='+digest(44)))+
      emptyItem(34,sampleFrame('data',45,'/file/'+digest(45)+'?objectid='+digest(45)+'&amp;fileId='+digest(46)))+
      emptyItem(35,sampleFrame('objectid',47,'/file/'+digest(47)+'/'+digest(48)+'.ipynb'))+
      emptyItem(36,sampleFrame('objectid',49,'/file/'+digest(49)+'.py').replace('objectid=','data-objectid="'+digest(50)+'" objectid='))+
      emptyItem(37,'<iframe src="/files/PRIVATE_LEAF.odd9?signature=PRIVATE_SIGNATURE"></iframe>');
    const nativeFile=(i,src='/ananas/modules/file/index.html')=>'<div><iframe objectid="'+digest(i)+'" src="'+src+'"></iframe></div>';
    const uploadClaim=(q,i,who='7',answer='4111151')=>'<input type="hidden" name="questionId" value="'+q+'">'+
      '<input type="hidden" name="studentId" value="'+who+'"><input type="hidden" name="workAnswerId" value="'+answer+'">'+
      '<input type="hidden" name="studentFileIds" value="'+digest(i)+'">';
    paperSlots+='<input type="hidden" name="studentId" value="7">'+emptyItem(38,nativeFile(52),uploadClaim(38,52))+
      emptyItem(39,nativeFile(53),uploadClaim(39,53))+
      emptyItem(40,nativeFile(54,'/file/edit.html'))+
      emptyItem(41,nativeFile(55,'https://unknown.invalid/ananas/modules/file/index.html'))+
      emptyItem(42,nativeFile(56,'/ananas/modules/file/index.html?unsafe=1'))+
      emptyItem(43,nativeFile(57)).replace('参考源码',nativeFile(57)+'参考源码')+
      emptyItem(44,nativeFile(58))+emptyItem(45,nativeFile(58))+
      emptyItem(46,nativeFile(59).replace('objectid=','data-objectid='))+
      emptyItem(47,nativeFile(60),'<input type="hidden" name="teacherfile" value="'+digest(60)+'">')+
      emptyItem(48,nativeFile(61)+nativeFile(62))+
      emptyItem(49,nativeFile(63).replace('objectid=','srcdoc="inert" objectid='))+
      emptyItem(50,nativeFile(64)).replace('学生答案：','参考答案：')+
      emptyItem(51,'',nativeFile(65))+
      emptyItem(52,nativeFile(66)).replace('class="stu_Answer"','class="stu_Answer teacher-comment"')+
      emptyItem(53,nativeFile(67),uploadClaim(53,67)).replace('</dd></dl>','</dd></dl><dl><dt><i>学生答案：</i></dt><dd></dd></dl>');
    paperSlots+=emptyItem(54,nativeFile(68))+
      emptyItem(55,nativeFile(69),uploadClaim(55,69,'8'))+
      emptyItem(56,nativeFile(70),uploadClaim(56,70,'7','9'))+
      emptyItem(57,nativeFile(71),uploadClaim(57,72))+
      emptyItem(58,nativeFile(73),uploadClaim(58,73).replace('name="questionId" value="58"','name="questionId" value="57"'))+
      emptyItem(59,nativeFile(74)+uploadClaim(59,74))+
      emptyItem(60,nativeFile(75),uploadClaim(60,75)).replace('参考源码',nativeFile(75)+'参考源码')+
      emptyItem(61,nativeFile(76),uploadClaim(61,76))+emptyItem(62,nativeFile(77),uploadClaim(62,76))+
      emptyItem(63,nativeFile(78),uploadClaim(63,78)).replace('学生答案：','标准答案：')+
      emptyItem(64,nativeFile(79),uploadClaim(64,79)).replace('class="stu_Answer"','class="stu_Answer teacher-comment"')+
      emptyItem(65,nativeFile(80),uploadClaim(65,80)).replace('</dd></dl>','</dd></dl><dl><dt><i>学生答案：</i></dt><dd></dd></dl>');
    paperSlots+=emptyItem(66,nativeFile(81),uploadClaim(66,81).replace('studentFileIds','relatedFileIds'))+
      emptyItem(67,nativeFile(82),uploadClaim(67,82).replace('studentFileIds','studentfileids'))+
      emptyItem(68,nativeFile(83),uploadClaim(68,83).replace('studentFileIds','answerFiles'))+
      emptyItem(69,nativeFile(84),uploadClaim(69,84).replace('studentId','accountHolder'))+
      emptyItem(70,nativeFile(85),uploadClaim(70,85).replace('questionId','questionControl'))+
      emptyItem(71,nativeFile(86),uploadClaim(71,86)+uploadClaim(71,86));
    const whole=(await navigate(filteredArgs)).answer_preview;
    assert.equal(whole.questions[14].material_binding.embedded.editor,1);
    assert.equal(whole.questions[14].image_count,1);
    const proof=whole.questions.slice(37).map(q=>q.material_binding?.embedded?.source_shape?.declaration);
    assert.deepEqual(proof[0].direct,['ANSWER','QUESTION','STUDENT','STUDENT_FILES']);
    assert.deepEqual(proof[0].locations,['QUESTION_DIRECT']);
    assert.equal(proof[0].owner_fields,true);
    assert.ok(proof[0].module && proof[0].bounded && proof[0].same && !proof[0].other);
    assert.equal(proof[16].owner_fields,false);
    assert.equal(proof[17].owner_fields,false);
    assert.equal(proof[19].other,true);
    assert.equal(proof[21].locations.includes('STUDENT_CELL'),true);
    assert.ok(proof.slice(28,31).every(z=>z.direct.includes('OTHER') && !z.direct.includes('STUDENT_FILES')));
    assert.doesNotMatch(JSON.stringify(proof),/studentFileIds|studentId|workAnswerId|questionId|private|[a-f0-9]{32}|[/]|[?]/);
    assert.equal(whole.questions[15].file_count,1);
    assert.equal(whole.questions[16].image_count,1);
    assert.equal(whole.questions[15].material_binding.embedded.source_shape.recovered,1);
    assert.equal(whole.questions[17].material_binding.embedded.source_shape.origin,'OTHER');
    assert.equal(whole.questions[21].material_binding.embedded.source_shape.id_matches,0);
    assert.equal(whole.questions[22].material_binding.embedded.source_shape.duplicate,1);
    const evidence=whole.questions.slice(30,37).map(q=>q.material_binding.embedded.source_shape);
    assert.deepEqual(evidence.map(t=>t.object_field),['OBJECTID','DATA_OBJECT_ID','DATA_OBJECTID','DATA','OBJECTID','AMBIGUOUS','NONE']);
    assert.deepEqual(evidence.map(t=>t.path_object),['SEGMENT','NONE','EMBEDDED','LEAF','MULTIPLE','UNBOUND','UNBOUND']);
    assert.deepEqual(evidence.map(t=>t.suffix),['PYTHON','PAGE','IMAGE','NONE','NOTEBOOK','PYTHON','OTHER']);
    assert.deepEqual(evidence.map(t=>t.query_object),['ABSENT','MATCH','DIFFERENT','MULTIPLE','ABSENT','ABSENT','ABSENT']);
    assert.deepEqual(evidence[1].query_types,['METADATA','OBJECT','OTHER']);
    assert.deepEqual(evidence[6].query_types,['ACCESS']);
    assert.equal(evidence[0].path_layout,'TRIPLE');
    assert.doesNotMatch(JSON.stringify(whole),/PRIVATE_|unknownKey|aaaaaa|submitted[.]py/);
    assert.doesNotMatch(JSON.stringify(evidence),/data-objectid|data-object-id|objectid|[/]|[?]|unknownKey|filename|signature|PRIVATE_|submitted|[a-f0-9]{32}/);
    assert.deepEqual(whole.questions.slice(37,39).map(q=>q.file_count),[1,1]);
    assert.ok(whole.questions.slice(37,39).every(q=>q.material_binding.embedded.source_shape.native_attachment===1));
    assert.ok(whole.questions.slice(17,37).concat(whole.questions.slice(39)).every(q=>!q.file_count && !q.image_count));
    assert.doesNotMatch(JSON.stringify(whole),/aaaaaaaaaaa|unknown[.]invalid|wrong[/]grade/);
    const current=whole.questions[4].material_binding.submission_check;
    assert.equal(current.cell,'UNRESOLVED_ATTACHMENT_SCOPE');
    assert.ok(current.slots.document>=3);
    assert.equal(current.whole_document.scripts,1);
    assert.doesNotMatch(JSON.stringify(whole),/private_value|source\.zip|wrong\/grade/);
    // Both fixtures intentionally include eligible reference images. Each
    // successful answer preview owns one inert snapshot, even when it has
    // no student resources. Close exactly those two receipts and nothing else.
    assert.equal(context.pages().length,beforeNoResponse.size+2);
    for(const preview of [emptyPage,whole]){
      assert.ok(preview.page_id && preview.resources.length>0);
      assert.deepEqual(preview.resources.filter(r=>r.part!=='reference').map(r=>[r.number,r.part,r.kind]),
        preview===whole?[[15,'response','image'],[16,'response','file'],[17,'response','image'],[38,'response','attachment'],[39,'response','attachment']]:[]);
      const inertReference=await readers.selectById(context.pages(),preview.page_id);
      assert.ok(!beforeNoResponse.has(inertReference));
      assert.ok(new URL(inertReference.url()).hash.startsWith('#review-snapshot-'));
      if(preview===whole){
        const calls=[];
        const observed=whole.resources.filter(r=>r.kind==='attachment' && r.part==='response');
        assert.equal(observed.length,2);
        const sourceId=digest(52),pictureId=digest(53);
        const meta='**/ananas/status/*';
        const serve=route=>{
          const token=new URL(route.request().url()).pathname.split('/').at(-1);
          assert.ok([sourceId,pictureId].includes(token));
          calls.push(route.request().method());
          return route.fulfill({json:{objectid:token,filename:token===sourceId?'sample.py':'sample.png',
            download:token===sourceId?'https://d0.cldisk.com/files/source.py':'https://d0.cldisk.com/files/image.png'}});
        };
        await context.route(meta,serve);
        try{
          assert.deepEqual(calls,[]);
          const synthetic=async raw=>{
            const u=new URL(raw);
            assert.equal(u.host,'d0.cldisk.com');
            assert.ok(['/files/source.py','/files/image.png'].includes(u.pathname));
            return {mime:'application/octet-stream',bytes:u.pathname.endsWith('.py')?Buffer.from('# SYNTHETIC SOURCE'):
              Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYGAAAAAEAAH2FzhVAAAAAElFTkSuQmCC','base64')};
          };
          const srcAsset=await readers.readResource(inertReference,'teacher',observed[0].resource_id,synthetic);
          assert.equal(srcAsset.text,'# SYNTHETIC SOURCE');
          const imageAsset=await readers.readResource(inertReference,'teacher',observed[1].resource_id,synthetic);
          assert.equal(imageAsset.mimeType,'image/png');
          assert.equal(imageAsset.height,1);
          assert.deepEqual(calls,['GET','GET']);
        }finally{await context.unroute(meta,serve);}
      }
      await inertReference.close();
    }
    assert.deepEqual(new Set(context.pages()),beforeNoResponse);
    assert.deepEqual(downloadHits,[]);
    await context.unroute(mixedCaseDestination);
    const onlyAssets=await readers.selectById(context.pages(),scopedAssets.page_id);
    const [photo,sourceFile]=scopedAssets.resources;
    const bytes=await readers.readResource(onlyAssets,'teacher',photo.resource_id);
    assert.equal(bytes.mimeType,'image/png');
    assert.equal(bytes.width,1);
    const sourceMaterial=await readers.readResource(onlyAssets,'teacher',sourceFile.resource_id,async url=>{
      assert.equal(url,'https://d0.cldisk.com/files/code.py');
      return {bytes:Buffer.from('print(42)\n'),mime:'text/x-python'};
    });
    assert.equal(sourceMaterial.text,'print(42)\n');
    assert.deepEqual(downloadHits,['GET','GET']);
    const starAsset='https://p.ananas.chaoxing.com/star4/'+'ace0'.repeat(8)+'/submission_24.jpg';
    const expectedSession=await readers.pageSession(onlyAssets);
    const offTemplate=[
      starAsset+'?token=private',starAsset+'#ref',starAsset.replace('https:','http:'),
      starAsset.replace('star4','star5'),starAsset.replace('/submission_24.jpg','/save.jpg'),
      starAsset.replace('/submission_24.jpg','/test.py'),starAsset.replace('/submission_24.jpg','/a/drop.jpg'),
      starAsset.replace('p.ananas.chaoxing.com','p.ananas.chaoxing.com.example.invalid'),starAsset.replace('https://','https:'+'//sample'+'@')];
    const starPreview=await readers.answerSnapshot(context,boundAnswer,expectedSession,'f'.repeat(64),
      [starAsset,...offTemplate].map(source=>({kind:'image',number:14,part:'response',source})));
    assert.equal(starPreview.resources.length,1,JSON.stringify(starPreview.unavailable_shapes));
    assert.equal(starPreview.unavailable,offTemplate.length);
    assert.doesNotMatch(JSON.stringify(starPreview),/private|ace0|https?:|sample@|submission_24/);
    const starTab=await readers.selectById(context.pages(),starPreview.page_id);
    let rawGets=0;
    const recovered=await readers.readResource(starTab,'teacher',starPreview.resources[0].resource_id,async(src,limit,redirects)=>{
      rawGets++;
      assert.equal(src,starAsset);
      assert.equal(redirects,0);
      assert.equal(limit,4*1024*1024);
      return {bytes:Buffer.from(bytes.data,'base64'),mime:'image/png'};
    });
    assert.equal(recovered.sha256,bytes.sha256);
    assert.equal(recovered.width,1);
    assert.equal(rawGets,1);
    await starTab.close();
    await onlyAssets.close();
    await context.unroute('**/images/submission.png');
    await context.unroute('**/ananas/status/obj_sample_15');
    await context.unroute(mixedCaseDestination);
    // Class-bound roster and answer probes.
    // Includes the isolated late-shell and failed-read probes above, both checked independently.
    assert.deepEqual(directHits.slice(0),Array(56).fill('GET'));
    const beforeCompletedGrades=directHits.length;
    // A completed submission can be inspected by a new row key only. It
    // must not acquire the pending workflow's answer/grade capability.
    const completedItem=(name,score)=>pairItem(name,4111151,nativeDestination)
      .replace('待批阅','已批阅').replace('name="score"','name="score" value="'+score+'" readonly');
    customRows=completedItem('测试甲','94');
    const gradedRoster=await navigate(filteredArgs);
    assert.equal(gradedRoster.roster.visible_pending.length,0);
    assert.equal(gradedRoster.roster.visible_graded.length,1,JSON.stringify(gradedRoster.roster.binding.native_rows));
    const graded=gradedRoster.roster.visible_graded[0];
    assert.equal(graded.roster_score,'94');
    assert.equal(gradedRoster.answer_preview,undefined);
    const probeGraded={...filteredArgs,read_only_row:graded.read_only_row};
    const gradedHits=[];
    const gradedHtml=grade=>'<input type="hidden" name="courseid" value="121"><input type="hidden" name="clazzid" value="76543219">'+
      '<form id="form1" action="/work/save"><input id="tmpscore" value="'+grade+'">'+
      '<button onclick="markAction(1)">修改成绩</button></form>'+
      '<div class="mark_item"><h3 class="mark_name">15（编程题，10分）边界</h3><div class="mark_answer">'+
      '<dl><dt>学生答案：</dt><dd class="stu_Answer">x &gt; 4000</dd></dl>'+
      '<dl><dt>正确答案：</dt><dd>示例</dd></dl></div><div class="mark_answer_score"><input class="questionScore" value="9"></div></div>';
    let officialScore='94.0';
    await context.route(nativeDestination,r=>{
      gradedHits.push(r.request().method());
      return r.fulfill({contentType:'text/html; charset=utf-8',body:gradedHtml(officialScore)});
    });
    const completed=await navigate(probeGraded);
    assert.equal(completed.roster.answer_probe.stage,'READ_ONLY_ANSWER',JSON.stringify(completed.roster.answer_probe));
    assert.equal(completed.answer_preview.graded_readback.score_confirmed,true);
    assert.equal(completed.answer_preview.graded_readback.original_score,'94.0');
    assert.equal(completed.answer_preview.write_enabled,false);
    assert.equal(completed.answer_preview.graded_readback.change_enabled,false);
    assert.deepEqual(completed.answer_preview.questions.map(q=>q.response),['x > 4000']);
    assert.deepEqual(completed.answer_preview.questions.map(q=>q.original_score),['9']);
    assert.equal(completed.roster.answer_probe.binding.graded_controls.links,1);
    assert.equal(completed.source_binding,undefined);assert.equal(completed.page_id,undefined);
    assert.deepEqual(gradedHits,['GET']);
    for (const view of ['review_native_grade','review_native_answer']) {
      await assert.rejects(navigate({...probeGraded,view}));
      assert.deepEqual(gradedHits,['GET']);
    }
    for (const changed of [completedItem('测试乙','94'),completedItem('测试甲','95'),
        completedItem('测试甲','94').repeat(2),completedItem('测试甲','94').replace('已批阅','待批阅'),
        completedItem('测试甲','94').replace('clazzid=76543219','clazzid=12345')]){
      customRows=changed;
      await assert.rejects(navigate(probeGraded));
      assert.deepEqual(gradedHits,['GET']);
    }
    customRows=completedItem('测试甲','94');
    officialScore='95';
    const alteredScore=await navigate(probeGraded);
    assert.equal(alteredScore.answer_preview,undefined);
    assert.equal(alteredScore.roster.answer_probe.stage,'GRADED_SCORE_CHANGED');
    assert.deepEqual(gradedHits,['GET','GET']);
    // Completed row binding, stale rows and rejected pending views.
    assert.deepEqual(directHits.slice(beforeCompletedGrades),Array(10).fill('GET'));
    const beforeOriginalTerms=directHits.length;
    // Only the native answer's own total terms can establish item scores.
    const priorPage=gradedHtml('94');
    const gradedFixture=priorPage.slice(0,priorPage.indexOf('<div class="mark_item">')) +
      Array.from({length:15},(_,pos)=>{
        const n=pos+1,max=n<=5?'6.60':'6.70';
        const term=n===15?'5.70':n===14?'1.70':max;
        const heading='<div class="mark_item"><h3 class="mark_name">'+n+'（'+(n<=13?'单选题':'编程题')+'，'+max+'分）边界</h3>';
        const student='<div class="mark_answer"><dl><dt>学生答案：</dt><dd class="stu_Answer">x &gt; 4000</dd></dl>'+
          '<dl><dt>正确答案：</dt><dd>示例</dd></dl>';
        const field='<div class="'+(n<=13?'mark_score':'mark_answer_score')+'"><div class="totalScore">'+
          '<input type="hidden" value="684224"><input type="text" id="score'+n+'" name="score'+n+'" value="'+term+'" '+
          (n<=13?'readonly': 'class="questionScore" onblur="markScoreItem(this,6.70)"')+'></div></div>';
        return heading+student+field+'</div></div>';
      }).join('');
    let priorBody=gradedFixture;
    await context.route(nativeDestination,r=>{
      assert.equal(r.request().method(),'GET');
      return r.fulfill({contentType:'text/html; charset=utf-8',body:priorBody});
    });
    const gradedTerms=await navigate(probeGraded);
    assert.deepEqual(gradedTerms.answer_preview.questions.slice(13).map(q=>q.original_score),['1.70','5.70']);
    assert.equal(gradedTerms.answer_preview.graded_readback.read_items,15);
    assert.equal(gradedTerms.answer_preview.graded_readback.score_sum_confirmed,true);
    assert.equal(gradedTerms.answer_preview.graded_readback.change_enabled,false);
    assert.equal(gradedTerms.answer_preview.questions[0].score_evidence.role,'OBJECTIVE');
    assert.equal(gradedTerms.answer_preview.questions[14].score_evidence.role,'SUBJECTIVE');
    for(const value of ['', '6.71', '5.70<script>', '1e1', '-0.2', '5.7028845']){
      priorBody=gradedFixture.replace('value="5.70"','value="'+value.replace('<','&lt;')+'"');
      const refused=await navigate(probeGraded);
      assert.equal(refused.answer_preview.questions[14].original_score,null);
      assert.equal(refused.answer_preview.graded_readback.score_sum_confirmed,false);
      assert.equal(refused.answer_preview.change_enabled,undefined);
    }
    priorBody=gradedFixture.replace('value="5.70"','value="5.7000000"');
    const padded=await navigate(probeGraded);
    assert.equal(padded.answer_preview.questions[14].original_score,'5.700');
    assert.equal(padded.answer_preview.graded_readback.score_sum_confirmed,true);
    priorBody=gradedFixture.replace('value="5.70"','value="5.70"><input type="text" class="questionScore" value="5.7"');
    const repeatedGrade=await navigate(probeGraded);
    assert.equal(repeatedGrade.answer_preview.questions[14].original_score,null);
    assert.equal(repeatedGrade.answer_preview.graded_readback.score_sum_confirmed,false);
    priorBody=gradedFixture.replace('value="5.70"','value="" placeholder="5.70"');
    const placeholder=await navigate(probeGraded);
    assert.equal(placeholder.answer_preview.questions[14].original_score,null);
    assert.equal(placeholder.answer_preview.questions[14].score_evidence.raw,'EMPTY');
    assert.equal(placeholder.answer_preview.write_enabled,false);
    await context.unroute(nativeDestination);
    customRows=pairItem('测试甲',4111151,nativeDestination);
    // Original score controls, overflow, duplicates and blank slots.
    assert.deepEqual(directHits.slice(beforeOriginalTerms),Array(10).fill('GET'));
    const beforeProviderFilter=directHits.length;
    // The provider filter, not a guessed status number, emits this GET.
    const providerFilter=listEvent.replace('status=0','status=8');
    filterShell='<select id="status"><option value="0" selected>待批阅</option><option value="8">已批阅</option></select>';
    const installFilter=(route,verb='GET')=>'document.querySelector("#status").addEventListener("change",function(){'+
      'const req=new XMLHttpRequest();req.open("'+verb+'","'+route+'");req.send()});';
    filterJS=installFilter(providerFilter);
    filteredBody={url:providerFilter,body:listResponse.body.replace(customRows,completedItem('测试甲','94'))};
    customRows=pairItem('测试乙',4111152,nativeDestination.replace('4111151','4111152'));
    const beforeFilter=requestsOut.length;
    const filteredGraded=await navigate({...filteredArgs,roster_filter:'graded'});
    assert.equal(filteredGraded.dynamic_evidence?.bootstrap?.marking_filter?.exact_get,1,JSON.stringify(filteredGraded.roster.marking_filter));
    assert.deepEqual(filteredGraded.roster.visible_graded.map(x=>x.display_name),['测试甲']);
    assert.deepEqual(requestsOut.slice(beforeFilter),['GET']);
    assert.equal(filteredGraded.answer_preview,undefined);
    assert.doesNotMatch(JSON.stringify(filteredGraded.dynamic_evidence.bootstrap.marking_filter),/https?:|76543219|3000333|onlyMine/);
    // Original provider-completed filter.
    assert.deepEqual(directHits.slice(beforeProviderFilter),Array(1).fill('GET'));
    const beforeCorrection=directHits.length;
    // A confirmed graded correction is a different source. Its exact row
    // and all fifteen fields must remain stable on every independent read.
    const fixSource={...filteredArgs,read_only_row:filteredGraded.roster.visible_graded[0].read_only_row,roster_filter:"graded",view:'review_native_grade',correction_of:'b'.repeat(64)};
    let correctedHTML='',providerAttempts=0;
    const sandboxSave=new URL(nativeDestination).origin+'/work/save';
    await context.route(sandboxSave,req=>{
      assert.equal(req.request().method(),'POST');
      assert.equal(req.request().postData(),'mockAnswer=4111151&score15=6.7');
      providerAttempts++;
      priorBody=correctedHTML;
      return req.fulfill({contentType:'application/json',body:'{"status":true}'});
    });
    const correctingJS=new URL(nativeDestination).origin+'/mooc2-ans/work/js/teacherCorrection.js';
    await context.route(correctingJS,r=>r.fulfill({contentType:'application/javascript',body:
      'window.UE={instants:{pending:{isReady:false,getContent(){throw Error("Editor must remain inert")}}}};'+
      'function markScoreItem(){document.getElementById("tmpscore").value="95"}function markAction(stay){if(stay!==1)throw Error("non-stay");fetch("/work/save",{method:"POST",body:"mockAnswer=4111151&score15="+document.getElementById("score15").value})}'}));
    const editable=gradedFixture.replace('<form','<script src="'+correctingJS+'"></script><form')
      .replace('<button onclick=','<button type="button" onclick=').replace('修改成绩','提交').replace('</form>','<input id="fullScore" type="hidden" value="100"><input id="passingStandard" type="hidden" value="60"><textarea id="commentDemo">保留原评语</textarea><div class="kark_comment_text">保留原评语</div>')+'</form>';
    await context.route(nativeDestination,r=>{
      assert.equal(r.request().method(),'GET');
      return r.fulfill({contentType:'text/html; charset=utf-8',body:priorBody});
    });
    priorBody=editable;
    const correction=await navigate(fixSource);
    assert.ok(correction.source_binding?.correction,JSON.stringify(correction.control_probe));
    const oldGrade=correction.source_binding;
    assert.equal(oldGrade.correction.terms.length,15);
    assert.equal(oldGrade.correction.field.id,'score15');
    const correctionTab=context.pages().find(x=>x.url()===nativeDestination);
    assert.equal(await bridge.assertNativeReview(correctionTab,context,oldGrade),true);
    priorBody=editable.replace('value="5.70"','value="5.60"').replace('value="1.70"','value="1.80"');
    await assert.rejects(bridge.assertNativeReview(correctionTab,context,oldGrade));
    priorBody=editable;
    const boundScore=oldGrade.correction;
    const gradeDoc=after=>bridge.correctionDocument(correctionTab,boundScore,after);
    assert.equal(oldGrade.correction.persisted_notes.length,64);
    await correctionTab.evaluate(()=>document.querySelector('#commentDemo').value='changed');
    await assert.rejects(gradeDoc(false));
    await correctionTab.evaluate(()=>document.querySelector('#commentDemo').value=document.querySelector('#commentDemo').defaultValue);
    await correctionTab.evaluate(()=>document.querySelector('.kark_comment_text').textContent='different');
    await assert.rejects(gradeDoc(false));
    await correctionTab.evaluate(()=>document.querySelector('.kark_comment_text').textContent=document.querySelector('#commentDemo').defaultValue);
    await gradeDoc(false);
    await correctionTab.evaluate(()=>{
      document.querySelector('#score15').value='6.7';
      document.querySelector('#tmpscore').value='95';
    });
    await gradeDoc(true);
    await assert.rejects(gradeDoc(false));
    await correctionTab.evaluate(()=>document.querySelector('#score7').value='0');
    await assert.rejects(gradeDoc(true));
    await correctionTab.evaluate(()=>{
      document.querySelector('#score7').value='6.7';
      document.body.append(document.createElement('textarea'));
    });
    await assert.rejects(gradeDoc(true));
    // Mock routes only. One native XHR may leave the stay control. No
    // preview/autosave, duplicate, redirect, foreign frame or return route.
    const action={submit_origin:new URL(nativeDestination).origin,submit_path:'/work/save'};
    const requestGuard=phase=>bridge.correctionRoute(correctionTab,action,{grade_click:Number(phase==='SUBMIT_CONTROL'),stage:phase});
    const fakeRoute=async (policy,override={})=>{
      const request={url:()=>action.submit_origin+action.submit_path,method:()=>'POST',resourceType:()=>'xhr',
        postData:()=>'fixture',frame:()=>correctionTab.mainFrame(),isNavigationRequest:()=>false,redirectedFrom:()=>null,...override};
      return policy.guard({request:()=>request,abort:()=>false,fallback:()=>true});
    };
    const once=requestGuard('SUBMIT_CONTROL');
    assert.equal(await fakeRoute(once),true);
    assert.equal(once.single(),true);
    assert.equal(await fakeRoute(once),false);
    assert.equal(once.single(),false);
    assert.equal(await fakeRoute(requestGuard('AFTER_FIELDS')),false);
    for(const bad of [{url:()=>action.submit_origin+'/work/return'},{url:()=>action.submit_origin+action.submit_path+'?return=1'},
        {url:()=>'https://else.invalid/work/save'},{isNavigationRequest:()=>true},{redirectedFrom:()=>({})},
        {frame:()=>null},{method:()=>'GET'},{postData:()=>null}]){
      const attempt=requestGuard('SUBMIT_CONTROL');
      assert.equal(await fakeRoute(attempt,bad),false);
      assert.equal(await fakeRoute(attempt),false);
    }
    await correctionTab.close();
    // Only locally intercepted fixtures and a synthetic teacher page. No real
    // account, provider endpoint or live student data is used by this test.
    const boundCopy=await navigate(fixSource);
    assert.ok(boundCopy.source_binding?.correction,JSON.stringify(boundCopy.control_probe));
    const freshTab=context.pages().find(x=>x.url()===nativeDestination);
    // Simulate the production service's clean CDP invocation. Keep the
    // context-wide loopback stubs while discarding only this mock tab's
    // browse-phase GET firewall. Execute installs its own constrained route.
    await freshTab.unroute('**/*');
    const previewSource=await bridge.inspect(freshTab,context,'teacher');
    const providerAction=previewSource.frames[0].actions.find(x=>x.native?.mode===1);
    const edit=previewSource.frames[0].controls.find(x=>x.binding?.id==='score15');
    assert.ok(providerAction && edit);
    const attempt={kind:'grade',native_scope:boundCopy.source_binding,session:previewSource.session,
      context:boundCopy.source_binding.source_context,review_policy:{final_score:'95',passing_score:'60',allow_zero:false,allow_return:false},
      fingerprint:previewSource.fingerprint,page_id:previewSource.page_id,url:previewSource.url,action:providerAction,correction_protocol:'BOUND_SINGLE_TERM_V1',
      expected:[{purpose:'score',binding:edit.binding,control_id:edit.key,before:'5.70',after:'6.7'}],
      changes:[{control_id:edit.key,value:'6.7'}]};
    correctedHTML=editable.replace('value="5.70"','value="6.7"').replace('id="tmpscore" value="94"','id="tmpscore" value="95"');
    const refusedUpdate=await bridge.execute(freshTab,context,'teacher',{...attempt,changes:[{control_id:edit.key,value:'5.8'}]});
    assert.equal(refusedUpdate.execution_trace.grade_click,0);
    assert.equal(providerAttempts,0);
    const acceptedUpdate=await bridge.execute(freshTab,context,'teacher',attempt);
    assert.equal(acceptedUpdate.verified,true,JSON.stringify({acceptedUpdate,providerAttempts}));
    assert.equal(providerAttempts,1);
    assert.equal(acceptedUpdate.receipt_state,'SUBMITTED_VERIFIED');
    assert.equal(acceptedUpdate.execution_trace.grade_click,1);
    assert.equal(acceptedUpdate.receipt_probe.readback_get,1);
    await freshTab.close();
    await context.unroute(sandboxSave);
    await context.unroute(correctingJS);
    assert.deepEqual(requestsOut.splice(beforeFilter+1),Array(7).fill('GET'));
    await context.unroute(nativeDestination);
    for (const [dest,op] of [[providerFilter.replace('clazzid=76543219','clazzid=76543211'),'GET'],
        [providerFilter.replace('status=8','status=7'),'GET'],[providerFilter,'POST'],
        [providerFilter.replace('size=20','size=40'),'GET'],[providerFilter.replace('mark-list','delete-list'),'GET']]){
      filterJS=installFilter(dest,op);
      const rejected=await navigate({...filteredArgs,roster_filter:'graded'});
      assert.equal(rejected.roster.load_state,'FILTER_UNCONFIRMED');
      assert.deepEqual(rejected.roster.native_rows,[]);
      assert.deepEqual(requestsOut.slice(beforeFilter),['GET']);
    }
    filterShell=filterShell.repeat(2);
    const ambiguousFilter=await navigate({...filteredArgs,roster_filter:'graded'});
    assert.equal(ambiguousFilter.roster.marking_filter.activated,0);
    assert.deepEqual(requestsOut.slice(beforeFilter),['GET']);
    // Native four-state menu. The unrelated fourth caption does not
    // authorize any variant of the selected row, key, script or request.
    const providerMenu='<ul><li data="-1">全部</li><li data="0">待批阅</li>'+
      '<li data="8" onclick="pickGrade(this)"><span>已批阅</span></li><li data="6">已退回</li></ul>';
    filterShell=providerMenu;
    filterJS='function pickGrade(el){const x=new XMLHttpRequest();x.open("GET","'+providerFilter+'");x.send()}';
    const fourWay=await navigate({...filteredArgs,roster_filter:'graded'});
    const fourProof=fourWay.dynamic_evidence?.bootstrap?.marking_filter;
    assert.equal(fourProof?.exact_get,1,JSON.stringify(fourWay.roster.marking_filter));
    assert.deepEqual(fourProof.live.shape[0].labels,['ALL','PENDING','GRADED','OTHER']);
    assert.equal(fourProof.live.shape[0].extra,'RETURNED');
    assert.deepEqual(fourProof.delta.changed,[5]);
    assert.deepEqual(fourWay.roster.visible_graded.map(x=>x.display_name),['测试甲']);
    assert.deepEqual(requestsOut.slice(beforeFilter),['GET','GET']);
    assert.doesNotMatch(JSON.stringify(fourProof),/pickGrade|76543219|4111151|https:|测试甲|已退回/);
    for(const changed of [providerMenu.replace('data="6"','data="8"'),providerMenu.replace('已退回','已批阅'),
        providerMenu.replace('pickGrade(this)','deleteWork(this)'),providerMenu.replace('已退回','<a href="/write">已退回</a>')]){
      filterShell=changed;
      const rejected=await navigate({...filteredArgs,roster_filter:'graded'});
      assert.equal(rejected.roster.marking_filter.activated,0);
      assert.deepEqual(requestsOut.slice(beforeFilter),['GET','GET']);
    }
    filterShell=providerMenu;
    filterJS='function pickGrade(el){setTimeout(function(){const q=new XMLHttpRequest();q.open("GET","'+providerFilter+'");q.send()},670)}';
    const delayed=await navigate({...filteredArgs,roster_filter:'graded'});
    const lateProof=delayed.dynamic_evidence.bootstrap.marking_filter;
    assert.equal(lateProof.exact_get,1);
    assert.equal(lateProof.control_event.seen,1);
    assert.equal(lateProof.events.route,1);
    assert.deepEqual(requestsOut.slice(beforeFilter),['GET','GET','GET']);
    filterJS='function pickGrade(el){document.getElementById("status").value=el.getAttribute("data")}';
    filterShell=providerMenu+'<input type="hidden" id="status" value="0">';
    const silent=(await navigate({...filteredArgs,roster_filter:'graded'})).roster.marking_filter;
    assert.equal(silent.control_event.seen,1);
    assert.equal(silent.selection_after.modified,1);
    assert.equal(silent.selection_after.value_equal,1);
    assert.equal(silent.attempts,0);
    assert.equal(silent.exact_get,0);
    assert.deepEqual(requestsOut.slice(beforeFilter),['GET','GET','GET']);
    repeatRequest=true;
    const unbound=await navigate({...filteredArgs,roster_filter:'graded'});
    assert.equal(unbound.roster.marking_filter.gate,'NO_BOUND_LIST');
    assert.equal(unbound.roster.marking_filter.bootstrap,'AMBIGUOUS');
    assert.deepEqual(unbound.roster.native_rows,[]);
    await assert.rejects(navigate({...filteredArgs,roster_filter:'graded',roster_page:2}),
      e=>bridge.failure(e).selection_stage==='GRADED_FILTER');
    repeatRequest=false;
    assert.deepEqual(requestsOut.slice(beforeFilter),['GET','GET','GET']);
    // Seven source rechecks and fifteen status/control probes.
    assert.deepEqual(directHits.slice(beforeCorrection),Array(22).fill('GET'));
    const beforeCompactFilter=directHits.length;
    // The official filter may issue its own smaller XHR. Missing fields
    // must stay missing; the list reader must not copy first-load defaults.
    const slimFilter=providerFilter.replace('&sort=&order=&flag=1&search=','').replace('&pages=1&size=20','');
    const setNative=(dest,update=true)=>'function pickGrade(el){'+
      (update?'document.getElementById("status").value=el.getAttribute("data");':'')+
      'var req=new XMLHttpRequest();req.open("GET","'+dest+'");req.send()}';
    filterJS=setNative(slimFilter);
    filteredBody.url=slimFilter;
    const slim=await navigate({...filteredArgs,roster_filter:'graded'});
    const slimGate=slim.dynamic_evidence?.bootstrap?.marking_filter;
    assert.equal(slimGate?.exact_get,1,JSON.stringify(slim.roster.marking_filter));
    assert.deepEqual(slimGate.request_shape.missing,[9,10,11,12,15,16]);
    assert.deepEqual(slimGate.request_shape.different,[5]);
    assert.equal(slimGate.events.pager,0);
    assert.equal(slimGate.control_bound,1);
    assert.deepEqual(slim.roster.visible_graded.map(x=>x.display_name),['测试甲']);
    assert.deepEqual(requestsOut.slice(beforeFilter),['GET','GET','GET','GET']);
    assert.doesNotMatch(JSON.stringify(slimGate),/https?:|4111151|测试甲|76543219|onlyMine|pickGrade/);
    for(const [dest,edit] of [[slimFilter,false],[slimFilter.replace('status=8','status=9'),true],
      [slimFilter.replace('clazzid=76543219','clazzid=76543211'),true],[slimFilter.replace('cpi=322','cpi=323'),true],
      [slimFilter.replace('workId=3000333','workId=3000334'),true],[slimFilter.replace('courseid=121','courseid=199'),true],
      [slimFilter.replace('topicid=77','topicid=76'),true],[slimFilter+'&status=8',true],[slimFilter+'&action=save',true],
      [slimFilter.replace('&filter=0',''),true],[slimFilter+'&size=50',true],[slimFilter.replace('filter=0','filter=3'),true]]){
      // The native request inherited workId above. Never let an unchanged
      // GET masquerade as a negative scope case if a fixture spelling drifts.
      if(edit)assert.notEqual(dest,slimFilter,'Negative fixture must mutate the captured provider URL');
      filterJS=setNative(dest,edit);
      const deniedFilter=await navigate({...filteredArgs,roster_filter:'graded'});
      assert.equal(deniedFilter.roster.load_state,'FILTER_UNCONFIRMED');
      assert.equal(deniedFilter.roster.marking_filter.exact_get,0);
      assert.deepEqual(requestsOut.slice(beforeFilter),['GET','GET','GET','GET']);
    }
    // The provider serializes its own compact GET in a different order.
    // Check the wire spelling per unique key and load only the original URL.
    const [baseRoute,query]=slimFilter.split('?');
    const rearranged=baseRoute+'?'+query.split('&').reverse().join('&');
    filteredBody.url=rearranged;
    filterJS=setNative(rearranged);
    const rekey=await navigate({...filteredArgs,roster_filter:'graded'});
    const newGrade=rekey.dynamic_evidence?.bootstrap?.marking_filter;
    assert.equal(newGrade?.exact_get,1,JSON.stringify(rekey.roster.marking_filter));
    assert.equal(newGrade.request_shape.ordered,0);
    assert.equal(newGrade.request_shape.first,0);
    assert.equal(newGrade.request_shape.paging,'OMITTED');
    assert.deepEqual(newGrade.request_shape.wire_differences,[]);
    assert.deepEqual(newGrade.delta.changed,[5,9,10,11,12,15,16]);
    assert.deepEqual(rekey.roster.visible_graded.map(x=>x.display_name),['测试甲']);
    assert.deepEqual(requestsOut.slice(beforeFilter),Array(5).fill('GET'));
    for(const bad of [rearranged.replace('courseid=121','courseid=%3121'),rearranged.replace('status=8','status=%38'),
          rearranged+'&workId=3000333',rearranged.replace('cpi=322','cpi=123'),rearranged+'&pages=1',
          rearranged.replace('topicid=77','topicid=78'),rearranged.replace('filter=0','filter=1'),
          providerFilter.split('?')[0]+'?'+providerFilter.split('?')[1].split('&').reverse().join('&')]){
      filterJS=setNative(bad);
      const blocked=await navigate({...filteredArgs,roster_filter:'graded'});
      assert.deepEqual(blocked.roster.native_rows,[]);
      assert.equal(blocked.roster.marking_filter.exact_get,0);
      assert.deepEqual(requestsOut.slice(beforeFilter),Array(5).fill('GET'));
    }
    filterJS=setNative(rearranged);
    await assert.rejects(navigate({...filteredArgs,roster_filter:'graded',roster_page:2}),
      e=>bridge.failure(e).selection_stage==='GRADED_FILTER');
    assert.deepEqual(requestsOut.slice(beforeFilter),Array(5).fill('GET'));
    // Thirteen compact and ten reordered filter checks.
    assert.deepEqual(directHits.slice(beforeCompactFilter),Array(23).fill('GET'));
    const beforeFilteredRows=directHits.length;
    const compactFragment=filteredBody.body;
    const markers='<input type="hidden" name="pages" value="1"><input type="hidden" name="size" value="20">'+
      '<input type="hidden" id="totalPage" value="1">';
    const inspectGrades=async content=>{
      filteredBody.body=markers+content;
      return navigate({...filteredArgs,roster_filter:'graded'});
    };
    const absentList=await inspectGrades('<input type="hidden" id="totalCount" value="0"><div>暂无已批阅的作业</div>');
    assert.equal(absentList.roster.load_state,'GRADED_DECLARED_EMPTY',JSON.stringify(absentList.roster.marking_filter));
    assert.equal(absentList.roster.marking_filter.list_shape.body.classification,'DECLARED_EMPTY');
    assert.equal(absentList.roster.marking_filter.list_shape.declared.total,0);
    const ambiguousList=await inspectGrades('<div class="empty">暂无数据</div>');
    assert.equal(ambiguousList.roster.load_state,'GRADED_READBACK_UNCONFIRMED');
    assert.equal(ambiguousList.roster.marking_filter.list_shape.body.classification,'EMPTY_LABEL_ONLY');
    const gradedCard=completedItem('测试甲','94');
    const viewed=await inspectGrades(gradedCard.replace('>批阅</a>','>查看</a>'));
    assert.deepEqual(viewed.roster.visible_graded.map(x=>x.display_name),['测试甲']);
    assert.equal(viewed.dynamic_evidence.bootstrap.marking_filter.list_shape.body.actions.native,1);
    assert.equal(viewed.answer_preview,undefined);
    for(const body of [gradedCard.replace('>批阅</a>','>修改成绩</a>'),
          gradedCard.replace('toMarkWork(this)','saveGrade(this)').replace('>批阅</a>','>查看</a>'),
          gradedCard.replace('>批阅</a>','>未知姓名敏感值</a>')]){
      const unsupported=await inspectGrades(body);
      const census=unsupported.roster.marking_filter.list_shape;
      assert.equal(census.body.classification,'ROW_MARKUP');
      assert.equal(census.body.templates[0].status,'GRADED');
      assert.equal(census.body.templates[0].columns,10);
      assert.deepEqual(unsupported.roster.native_rows,[]);
      assert.equal(unsupported.answer_preview,undefined);
      assert.doesNotMatch(JSON.stringify(census),/测试甲|76543219|4111151|未知姓名|saveGrade|toMarkWork|https?:|value=/);
    }
    const contradiction=await inspectGrades('<input type="hidden" id="total" value="0"><div>暂无数据</div>'+gradedCard.replace('已批阅','待批阅'));
    assert.equal(contradiction.roster.load_state,'GRADED_READBACK_UNCONFIRMED');
    assert.equal(contradiction.roster.marking_filter.list_shape.body.classification,'ROW_MARKUP');
    assert.deepEqual(requestsOut.slice(beforeFilter),Array(12).fill('GET'));
    filteredBody.body=compactFragment;
    // The provider's completed filter shows submission state (column
    // six), a numeric prior grade (nine), then View and Return (ten).
    const sourceGraded=(label='已提交',score='97.7')=>completedItem('测试甲',score)
      .replace('已批阅',label).replace('>批阅</a>','>查看</a>');
    filteredBody.body=compactFragment.replace(gradedCard,sourceGraded());
    const oldGrades=requestsOut.length;
    const sourceProof=await navigate({...filteredArgs,roster_filter:'graded'});
    assert.equal(sourceProof.roster.visible_graded.length,1,JSON.stringify(sourceProof.roster.marking_filter));
    assert.equal(sourceProof.roster.visible_graded[0].roster_score,'97.7');
    assert.equal(sourceProof.roster.visible_graded[0].graded_source,'FILTER_AND_SCORE_VIEW');
    assert.equal(sourceProof.roster.visible_graded[0].status,'已提交');
    assert.deepEqual(sourceProof.roster.visible_pending,[]);
    assert.equal(sourceProof.answer_preview,undefined);
    assert.equal(sourceProof.page_id,undefined);
    const selectedCompleted={...filteredArgs,roster_filter:'graded',read_only_row:sourceProof.roster.visible_graded[0].read_only_row};
    const readMethods=[];
    await context.route(nativeDestination,request=>{
      readMethods.push(request.request().method());
      return request.fulfill({contentType:'text/html;charset=utf-8',body:gradedHtml('97.7')});
    });
    const oneAnswer=await navigate(selectedCompleted);
    assert.equal(oneAnswer.answer_preview.graded_readback.score_confirmed,true);
    assert.equal(oneAnswer.answer_preview.write_enabled,false);
    assert.deepEqual(readMethods,['GET']);
    await assert.rejects(navigate({...selectedCompleted,view:'review_native_grade'}));
    await assert.rejects(navigate({...selectedCompleted,view:'review_native_answer'}));
    assert.deepEqual(readMethods,['GET']);
    for(const stale of [sourceGraded('未提交'),sourceGraded('待批阅'),sourceGraded('已退回'),sourceGraded('已提交',''),
        sourceGraded('已提交','98.7'),sourceGraded('已提交','NaN'),sourceGraded().repeat(2),
        sourceGraded().replace('>退回</a>','>查看</a>'),sourceGraded().replace('saveGrade(this)','toMarkWork(this)'),
        sourceGraded().replace('name="score"','name="score" hidden'),sourceGraded().replace('name="score"','name="score"><input type="text"'),
        sourceGraded().replace('clazzid=76543219','clazzid=76543211')]){
      filteredBody.body=compactFragment.replace(gradedCard,stale);
      await assert.rejects(navigate(selectedCompleted));
      assert.deepEqual(readMethods,['GET']);
    }
    assert.deepEqual(requestsOut.slice(oldGrades),Array(14).fill('GET'));
    await context.unroute(nativeDestination);
    filterShell='';filterJS='';filteredBody=null;
    customRows=pairItem('测试甲',4111151,nativeDestination);
    const otherDestination=nativeDestination.replace('4111151','4111152');
    customRows=pairItem('测试甲',4111151,nativeDestination)+pairItem('测试乙',4111152,otherDestination)
      .replace('id="912333"','id="912334"');
    // Seven list shapes and fourteen graded-row bindings.
    assert.deepEqual(directHits.slice(beforeFilteredRows),Array(21).fill('GET'));
    const beforePendingControls=directHits.length;
    const scopedNames=await navigate(filteredArgs);
    const secondKey=scopedNames.roster.visible_pending[1].read_only_row;
    assert.equal(scopedNames.roster.selected_row,scopedNames.roster.visible_pending[0].read_only_row);
    const selectedMethods=[];
    await context.route(otherDestination,r=>{
      selectedMethods.push(r.request().method());
      return r.fulfill({contentType:'text/html;charset=utf-8',body:
        '<span>测试乙</span><h3>循环作业</h3><span>Python 1班</span>'+
        '<input type="hidden" name="courseid" value="121"><input type="hidden" name="clazzid" value="76543219">'+
        '<input type="hidden" name="workanswerid" value="4111152"><div class="mark_item"><h3 class="mark_name">变量</h3>'+
        '<div class="student-answer">isolated reply</div></div>'});
    });
    const secondStudent=await navigate({...filteredArgs,read_only_row:secondKey});
    assert.equal(secondStudent.roster.selected_row,secondKey);
    assert.equal(secondStudent.answer_preview.display_name,'测试乙');
    assert.equal(secondStudent.answer_preview.questions[0].response,'isolated reply');
    customRows=customRows.replace('测试乙','测试丙');
    await assert.rejects(navigate({...filteredArgs,read_only_row:secondKey}),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH');
    await assert.rejects(navigate({...filteredArgs,read_only_row:'123'}),e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    assert.deepEqual(selectedMethods,['GET']);
    await context.unroute(otherDestination);
    const pagerReadLog=[];
    let currentEcho=2,copyFirst=false;
    customRows=pairItem('测试甲',4111151,nativeDestination);
    const declaredRoster=(n,rows)=>rows+'<input type="hidden" name="pages" value="'+n+'">'+
      '<input type="hidden" name="size" value="20"><input type="hidden" name="totalPages" value="4">'+
      '<script>pageDiv.pagination();fetch("/unsafe",{method:"POST"})</script>';
    await context.route('**/mooc2-ans/work/mark-list*',r=>{
      const uri=r.request().url();
      pagerReadLog.push(r.request().method()+':'+(uri===actual?'FIRST':uri===actual.replace('&pages=1&size=','&pages=2&size=')?'SECOND':'UNKNOWN'));
      const isFirst=uri===actual;
      return r.fulfill({contentType:'text/html; charset=utf-8',body:declaredRoster(isFirst?1:currentEcho,
        isFirst || copyFirst?customRows:pairItem('测试乙',4111152,otherDestination).replace('id="912333"','id="912334"'))});
    });
    await context.route(scriptURL,r=>r.fulfill({contentType:'application/javascript',body:
      'function pageDiv(pages,size){return pages+size;}'+
      'function toMarkWork(obj){window.open(obj.getAttribute("data"))}'+
      'function loadRoster(){var xhr=new XMLHttpRequest();xhr.open("GET","'+actual+'");xhr.send()}loadRoster();'}));
    let previewHits=0;
    await context.route(otherDestination,r=>{previewHits++;return r.fulfill({contentType:'text/html;charset=utf-8',body:
      '<input type="hidden" name="courseid" value="121"><input type="hidden" name="clazzid" value="76543219">'+
      '<div class="mark_item"><div class="mark_name">变量</div><div class="mark_answer">我的答案：B</div></div>'});});
    const onlyArgs={...filteredArgs,roster_page:2,roster_only:true};
    const only=await navigate(onlyArgs);
    assert.equal(only.roster.pagination.declared.page,2);
    assert.equal(only.dynamic_evidence.bootstrap.requested_page.verified,1);
    assert.equal(only.roster.visible_pending.length,1);
    assert.equal(only.roster.selected_row,undefined);
    assert.equal(only.answer_preview,undefined);
    assert.equal(previewHits,0);
    assert.deepEqual(pagerReadLog,['GET:FIRST','GET:SECOND']);
    const pendingRow=only.roster.visible_pending[0].read_only_row;
    for(const bad of [{read_only_row:pendingRow},{view:'review_native_grade',read_only_row:pendingRow},
        {view:'review_native_answer',read_only_row:pendingRow},{roster_only:false},{roster_only:'true'}]) {
      await assert.rejects(navigate({...onlyArgs,...bad}),e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    }
    assert.equal(previewHits,0);
    assert.deepEqual(pagerReadLog,['GET:FIRST','GET:SECOND']);
    pagerReadLog.length=0;
    const pageTwoReceipt=await navigate({...filteredArgs,roster_page:2});
    assert.equal(pageTwoReceipt.roster.pagination.declared.page,2);
    assert.equal(pageTwoReceipt.answer_preview.display_name,'测试乙');
    assert.equal(pageTwoReceipt.dynamic_evidence.bootstrap.requested_page.verified,1);
    assert.equal(pageTwoReceipt.roster.native_rows.length,1);
    const rowTwo=pageTwoReceipt.roster.visible_pending[0].read_only_row;
    assert.equal(rowTwo,pendingRow);
    assert.equal(previewHits,1);
    assert.deepEqual(pagerReadLog,['GET:FIRST','GET:SECOND']);
    await assert.rejects(navigate({...filteredArgs,roster_page:5}),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH');
    assert.deepEqual(pagerReadLog,['GET:FIRST','GET:SECOND','GET:FIRST']);
    currentEcho=1;
    await assert.rejects(navigate({...filteredArgs,roster_page:2}),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH');
    currentEcho=2;
    copyFirst=true;
    await assert.rejects(navigate({...filteredArgs,roster_page:2}),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH');
    copyFirst=false;
    const selectedAgain=await navigate({...filteredArgs,roster_page:2,read_only_row:rowTwo});
    assert.equal(selectedAgain.roster.selected_row,rowTwo);
    assert.deepEqual(pagerReadLog.slice(3),Array(3).fill(['GET:FIRST','GET:SECOND']).flat());
    await context.unroute(otherDestination);
    await context.unroute('**/mooc2-ans/work/mark-list*');
    await context.unroute(scriptURL);
    await context.route('**/mooc2-ans/work/mark-list*',r=>r.fulfill({contentType:'text/html;charset=utf-8',body:customRows}));
    await context.route(scriptURL,r=>r.fulfill({contentType:'application/javascript',body:
      'function toMarkWork(obj){window.open(obj.getAttribute("data"))}'+
      'function initialRoster(){var xhr=new XMLHttpRequest();xhr.open("GET","'+actual+'");xhr.send()}initialRoster();'}));
    assert.equal(bridge.providerReceipt({status:1,submitted:false},true,true).savedOnly,true);
    assert.equal(bridge.providerReceipt({status:1,message:'保存成功'},true,true).accepted,false);
    assert.equal(bridge.providerReceipt({status:1},false,true).accepted,false);
    assert.equal(bridge.providerReceipt({status:false},true,true).accepted,false);
    assert.equal(bridge.providerReceipt({status:true},true,true).accepted,true);
    let injectDuplicate=false;
    const activeCalls=[], sideEffects=[];
    await context.route('**/fixture/review-write',r=>{sideEffects.push('write');return r.abort();});
    await context.route('**/danger',r=>{sideEffects.push('unexpected');return r.abort();});
    const officialJS=host+'/mooc2-ans/work/js/teacherEntry.js';
    await context.route(officialJS,r=>r.fulfill({contentType:'application/javascript',body:'function updateObjectiveScore(num,max,status){document.getElementById("score"+num).value=status==="right"?String(max):"0";}function markScoreItem(){}function markAction(){throw new Error("Never submit during preflight")}'}));
    await context.route(nativeDestination,r=>{
      activeCalls.push(r.request().method());
      return r.fulfill({headers:{'Content-Security-Policy':"object-src 'none'","Content-Type":"text/html; charset=utf-8"},body:
        '<script src="'+officialJS+'"></script><input type="hidden" name="courseid" value="121"><input type="hidden" name="clazzid" value="76543219">'+
        '<form id="form1" action="/fixture/review-write"><input type="hidden" id="fullScore" value="20">'+
        '<input type="hidden" id="passingStandard" value="12"><input id="tmpscore" type="text" value="12">'+
        '<div class="mark_item"><div class="mark_name">程序题</div><div class="mark_answer"><div class="student-answer">safe answer'+
        (injectDuplicate?'<img src="/copied" onerror="markAction(1)">':'')+
        '<script>fetch("/danger",{method:"POST"})</script><img src="/work/delete"  onerror="document.body.innerHTML=123"></div></div>'+
        '<div class="mark_answer_score"><label>题目评分<input id="testScore" name="score" type="text" class="questionScore" onblur="markScoreItem(this,8);" max="8" value="0"></label></div></div>'+
        '<div class="mark_item"><h3 class="mark_name">2（单选题，6.7分）</h3><div class="mark_answer"><div class="mark_answer_score">'+
        '<div class="totalScore"><input type="text" id="score226" name="score226" readonly value="0"></div>'+
        '<div><span>点击修改</span><ul hidden><li onclick="updateObjectiveScore(226,6.7,&quot;right&quot;,0,0)"></li>'+
        '<li onclick="updateObjectiveScore(226,6.7,&quot;wrong&quot;,0,0)"></li></ul></div></div></div></div>'+
        '<iframe src="/no-frame"></iframe><a onclick="markAction(1)">提交</a></form>'});
    });
    customRows=pairItem('测试甲',4111151,nativeDestination);
    const openingArgs={...filteredArgs,view:'review_native_answer',read_only_row:dual.roster.selected_row};
    const nativePage=await navigate(openingArgs);
    assert.equal(nativePage.prepared,false);
    assert.equal(nativePage.submitted,false);
    assert.equal(nativePage.official_action_count,1);
    assert.equal(nativePage.native_form_bound,1);
    assert.equal(nativePage.write_enabled,false);
    const gradePage=await readers.selectById(context.pages(),nativePage.page_id);
    const snapshot=await bridge.inspect(gradePage,context,'teacher');
    assert.equal(snapshot.frames[0].controls.some(c=>c.writable),false);
    assert.deepEqual(snapshot.frames[0].actions,[]);
    assert.doesNotMatch(await gradePage.locator('body').innerText(),/测试甲|循环作业|研究课程/);
    assert.deepEqual(activeCalls,['GET']);
    await gradePage.close();
    const submission=await navigate({...openingArgs,view:'review_native_grade'});
    assert.equal(submission.official_action_count,1,JSON.stringify(submission.control_probe));
    const officialTab=await readers.selectById(context.pages(),submission.page_id);
    assert.equal(submission.prepared,false);
    assert.equal(submission.submitted,false);
    assert.equal(await officialTab.evaluate(()=>typeof window.markAction),'function');
    // Engine.encode serializes snapshots with sort_keys=True before prepare.
    const originalReceipt=submission.source_binding;
    const sortedReceipt=JSON.parse(JSON.stringify(originalReceipt,(_,x)=>x && x.constructor===Object ?
      Object.fromEntries(Object.entries(x).sort(([a],[b])=>a.localeCompare(b))) : x));
    assert.notDeepEqual(Object.keys(originalReceipt.source_context),Object.keys(sortedReceipt.source_context));
    assert.equal(await bridge.assertNativeReview(officialTab,context,sortedReceipt),true);
    assert.equal((await bridge.inspect(officialTab,context,'teacher')).native_receipt_required,true);
    assert.deepEqual(activeCalls,['GET','GET']);
    await assert.rejects(bridge.assertNativeReview(officialTab,context,{...submission.source_binding,account:'wrong'}));
    customRows=pairItem('测试乙',4111151,nativeDestination);
    await assert.rejects(bridge.assertNativeReview(officialTab,context,sortedReceipt));
    customRows=pairItem('测试甲',4111151,nativeDestination);
    const reading=await bridge.inspect(officialTab,context,'teacher');
    const nativeChoice=reading.frames[0].controls.find(c=>c.binding?.objective_menu);
    assert.equal(nativeChoice?.key,'f0:o2',JSON.stringify(reading.frames[0].objective_menus));
    assert.deepEqual(nativeChoice.platform_choices,['0','6.7']);
    assert.equal(await officialTab.locator('#score226').inputValue(),'0');
    const gradeAction=reading.frames[0].actions.find(a=>a.native?.mode===1);
    const pointField=reading.frames[0].controls.find(c=>c.binding.id==='testScore');
    const receiptPlan={kind:'grade',native_scope:submission.source_binding,native_submit_acknowledged:true,
      context:submission.source_binding.source_context,session:reading.session,action:gradeAction,url:reading.url,
      review_policy:{final_score:'12'},expected:[{control_id:pointField.key,binding:pointField.binding,purpose:'score',after:'0'}]};
    const checked=await bridge.verify(officialTab,context,'teacher',receiptPlan);
    assert.equal(checked.verified,true,JSON.stringify(checked));
    const saved=await bridge.verify(officialTab,context,'teacher',{...receiptPlan,native_submit_acknowledged:false});
    assert.equal(saved.verified,false);
    const hiddenItem={control_id:nativeChoice.key,binding:nativeChoice.binding,purpose:'score',before:'0',after:'6.7'};
    const probePlan={...receiptPlan,expected:[hiddenItem],native_submit_acknowledged:false,initial_limits:reading.frames[0].review_limits};
    await officialTab.evaluate(()=>{document.querySelector('#score226').value='6.7';});
    const localOnly=await bridge.verify(officialTab,context,'teacher',probePlan);
    assert.equal(localOnly.verified,false);
    assert.equal(localOnly.receipt_probe.stage,'ACK_MISSING');
    assert.equal(localOnly.receipt_probe.baseline_equal,true,JSON.stringify(localOnly.receipt_probe));
    const altered=await bridge.verify(officialTab,context,'teacher',{...probePlan,initial_limits:{...probePlan.initial_limits,total_score:'100'}});
    assert.equal(altered.receipt_probe.baseline_equal,false);
    assert.equal(localOnly.receipt_probe.live_document,'BOUND');
    assert.equal(localOnly.receipt_probe.live_identity,true);
    assert.equal(localOnly.receipt_probe.local[0].matched,true);
    assert.equal(localOnly.readback[0].from,'TOTAL_TERM');
    assert.equal(localOnly.readback[0].matched,false);
    assert.equal(localOnly.readback[0].initial,true);
    assert.equal(localOnly.receipt_probe.readback_get,1);
    const missingField=await bridge.verify(officialTab,context,'teacher',{...probePlan,
      expected:[{...hiddenItem,binding:{...hiddenItem.binding,id:'scoreOther'}}]});
    assert.equal(missingField.verified,false);
    assert.equal(missingField.readback[0].slots,0);
    assert.doesNotMatch(JSON.stringify(missingField),/scoreOther|4111151|student-answer|https?:/);
    await officialTab.evaluate(()=>{document.querySelector('#score226').value='0';});
    assert.deepEqual(sideEffects,[]);
    assert.equal((await officialTab.locator('form').count()),1);
    await officialTab.evaluate(()=>document.querySelector('.student-answer').textContent='changed');
    await assert.rejects(bridge.assertNativeReview(officialTab,context,submission.source_binding));
    const shifted=await bridge.verify(officialTab,context,'teacher',probePlan);
    assert.equal(shifted.receipt_probe.live_document,'MATERIAL_CHANGED');
    assert.equal(shifted.receipt_probe.same_url,true);
    assert.deepEqual(shifted.receipt_probe.local,[]);
    assert.equal(shifted.verified,false);
    assert.equal(shifted.receipt_probe.stage,'ACK_MISSING');
    assert.deepEqual(sideEffects,[]);
    await officialTab.close();
    injectDuplicate=true;
    const tainted=await navigate({...openingArgs,view:'review_native_grade'});
    assert.equal(tainted.control_probe.phase,'PROVIDER_CALLBACKS');
    assert.equal(tainted.control_probe.closed,1);
    assert.equal(tainted.submitted,false);
    assert.equal(tainted.page_id,undefined);
    assert.deepEqual(sideEffects,[]);
    await context.unroute('**/fixture/review-write');
    await context.unroute('**/danger');
    await context.unroute(officialJS);
    await context.unroute(nativeDestination);
    await context.unroute(boundAnswer);
    customRows='';
    await context.unroute(scriptURL);
    await context.unroute('**/mooc2-ans/work/mark-list*');
    await context.unroute('**/mooc2-ans/work/delete-list*');
    changeRoster=body=>body;
    const returnArgs=async (scope,html)=>{
      await teacherFrame.evaluate(({scope,html})=>{
        history.replaceState(null,'',scope);
        document.body.innerHTML=html;
        document.querySelector('.pageDiv ul').addEventListener('click',e=>{
          const li=e.target;
          const target=new URL(location.href);
          target.searchParams.set('pages',li.innerText.trim());
          location.assign(target.href);
        });
      },{scope,html});
      return (await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
    };
    // A native page turn can regenerate the selector as a read-only
    // form-wrapped label, retaining a shell class different from the filter.
    const backHTML=scopedHTML.replace('onclick="showClass(this)"','').replace('<div class="banji_select_box">',
      '<form><div class="banji_select_box">').replace('</ul></div>','</ul></div></form>');
    const nextHTML=backHTML.replace('class="xl-active">1</li><li>2','>1</li><li class="xl-active">2')
      .replaceAll('3000333','3000339');
    const pagedScope=filterScope.replace('clazzid=99','clazzid=0');
    const pagerURL=pagedScope.replace('pages=1','pages=2');
    await context.unroute(filterScope);
    await context.route(pagerURL,r=>r.fulfill({contentType:'text/html; charset=utf-8',body:nextHTML+
      '<script>document.querySelector(".pageDiv ul").addEventListener("click",()=>location.assign("'+pagedScope+'"))</script>'}));
    await context.route(pagedScope,r=>r.fulfill({contentType:'text/html; charset=utf-8',body:backHTML}));
    const classTurn=(number,snapshot)=>navigate({view:'assignment_page',page_id:filteredArgs.page_id,
      assignment_list_id:snapshot.list_id,page_number:number});
    // Other pending-row and active form checks.
    // One additional roster document for the list-only read; no answer GET.
    assert.deepEqual(directHits.slice(beforePendingControls),Array(14).fill('GET'));
    const beforeNativePaging=directHits.length;
    const beforeTurn=await returnArgs(pagedScope,scopedHTML);
    const pagerSecond=(await classTurn(2,beforeTurn)).frames[1].assignment_list;
    assert.equal(pagerSecond.current_page,2);
    const pagerFirst=(await classTurn(1,pagerSecond)).frames[1].assignment_list;
    assert.equal(pagerFirst.current_page,1);
    const freshRow=pagerFirst.read_only_rows[0];
    assert.deepEqual(freshRow.class_scope,{outer:'different',frame:'different',filter:'match'});
    const liveArgs={...filteredArgs,assignment_list_id:pagerFirst.list_id,assignment_id:freshRow.assignment_id};
    await assert.rejects(navigate({...liveArgs,assignment_title:'错误作业'}),e=>bridge.failure(e).selection_stage==='TITLE');
    const afterPager=await navigate(liveArgs);
    assert.deepEqual(afterPager.roster.visible_pending.map(item=>item.display_name),['sample']);
    assert.equal(afterPager.roster.load_state,'BOUND_ROWS');
    assert.ok(afterPager.dynamic_evidence.bootstrap.groups.some(g=>g.shape.verb==='POST'));
    for (const scope of [pagedScope.replace('clazzid=0','clazzid=5555'),pagedScope+'&clazzid=0',
        pagedScope.replace('clazzid=0','clazzid=00')]) {
      const state=await returnArgs(scope,backHTML);
      await assert.rejects(navigate({...liveArgs,assignment_list_id:state.list_id,
        assignment_id:state.read_only_rows[0].assignment_id}),e=>bridge.failure(e).selection_stage==='FRAME_SCOPE');
    }
    const reset=await returnArgs(pagedScope,backHTML);
    assert.equal(reset.list_id,pagerFirst.list_id);
    await context.unroute(pagedScope);
    await context.unroute(pagerURL);
    await teacherFrame.evaluate(()=>document.querySelector('span.banji_select_name_text').textContent='Python 2班');
    await assert.rejects(navigate(liveArgs),e=>bridge.failure(e).selection_stage==='HEADER_LABEL');
    assert.deepEqual(directHits.slice(beforeNativePaging),['GET']);
    // The official selector sends a six-field document GET and drops the
    // shell class, page, perspective and search parameters on this template.
    const compactSrc=listUrl+'&clazzid=99&status=0&v=2&size=12&search=&recycle=0';
    const compactScope=host+'/mooc2-ans/work/list?courseid=121&selectClassid=76543219&cpi=322&status=0&v=2&topicid=77';
    const compactDrawer=async (url,li='76543219',version='2')=>{
      await teacherFrame.evaluate(url=>history.replaceState(null,'',url),compactSrc);
      const args=await drawer(optionHTML().replace('data-clazzid="76543219"','title="'+classLabel+'" data-opaque="'+li+'"')
        .replace(filterScope,url));
      await teacherFrame.evaluate(version=>{
        for (const [key,value] of [['courseid','121'],['cpi','322'],['status','0'],['v',version]]) {
          const input=document.createElement('input');
          input.type='hidden';input.name=key;input.value=value;document.body.append(input);
        }
      },version);
      const live=(await bridge.inspect(page,context,'teacher')).frames[1].assignment_list;
      return {...args,assignment_list_id:live.list_id,assignment_id:live.read_only_rows[0].assignment_id};
    };
    const compactHits=[];
    await context.route(compactScope,r=>{
      compactHits.push(r.request().method());
      return r.fulfill({contentType:'text/html; charset=utf-8',body:scopedHTML});
    });
    for (const bad of [compactScope+'&extra=1',compactScope.replace('status=0','status=1'),
        compactScope+'&v=2',compactScope.replace('&v=2',''),compactScope.replace('cpi=322','cpi=323')]) {
      assert.equal((await navigate(await compactDrawer(bad))).class_filter.list_get,0);
    }
    assert.equal((await navigate(await compactDrawer(compactScope,'76543218'))).class_filter.list_get,0);
    assert.equal((await navigate(await compactDrawer(compactScope,'76543219','9'))).class_filter.list_get,0);
    assert.deepEqual(compactHits,[]);
    const compact=await navigate(await compactDrawer(compactScope));
    assert.equal(compact.class_filter.status,'SELECTED',JSON.stringify(compact.class_filter));
    assert.equal(compact.class_filter.matched_work,1);
    const compactList=compact.frames[1].assignment_list;
    assert.equal(compactList.read_only_rows[0].class_scope.frame,'absent');
    assert.equal(compactList.read_only_rows[0].class_scope.filter,'match');
    const compactArgs={...filteredArgs,assignment_list_id:compactList.list_id,assignment_id:compactList.read_only_rows[0].assignment_id};
    const compactRoster=await navigate(compactArgs);
    assert.deepEqual(compactRoster.roster.visible_pending.map(item=>item.display_name),['sample']);
    assert.deepEqual(compactHits,['GET']);
    assert.deepEqual(directHits.slice(beforeNativePaging),['GET','GET']);
    await teacherFrame.evaluate(()=>document.querySelector('#perspectiveType').value='53');
    assert.deepEqual((await bridge.inspect(page,context,'teacher')).frames[1].assignment_list.read_only_rows,[]);
    await context.unroute(compactScope);
    await context.unroute(directURL);
    await context.unroute(filterScope);
    await teacherFrame.goto(listUrl);
    const unboundList=await showNative(unboundHref);
    assert.equal(unboundList.diagnostics.native_selection.unbound_class,1);
    assert.deepEqual(unboundList.rows,[]);
    assert.equal(unboundList.read_only_rows.length,1);
    assert.equal(unboundList.read_only_rows[0].class_id_bound,false);
    assert.deepEqual(unboundList.read_only_rows[0].class_scope,{outer:'unbound',frame:'absent',filter:'unbound'});
    const unboundArgs={...selectRead,assignment_list_id:unboundList.list_id,assignment_id:unboundList.read_only_rows[0].assignment_id};
    const {course_name,...forbidden}=unboundArgs;
    await assert.rejects(navigate({...forbidden,view:'submissions'}),e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    await assert.rejects(navigate({...unboundArgs,class_name:'Python 11班'}),e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    await assert.rejects(navigate({...unboundArgs,course_name:'另一课程'}),e=>e.code==='ASSIGNMENT_LIST_CHANGED');
    const probes=[];
    await context.route(unboundHref,route=>{
      probes.push(route.request().method()==='GET' && route.request().url()===unboundHref);
      return route.fulfill(answer);
    });
    for (const option of ['0','444555','444556']) {
      answer={contentType:'text/html; charset=utf-8',body:reviewHTML.replace('444555',option)};
      const output=await navigate(unboundArgs);
      assert.equal(output.review_read_only,true);
      assert.equal(output.verified,false);
      assert.equal(output.identity_evidence.class,true);
      assert.equal(output.identity_evidence.selected_class,true);
      assert.equal(output.identity_evidence.class_scope,false);
      assert.equal(output.identity_evidence.class_id_bound,false);
      const {source:sourceScope,destination:shape}=output.class_structure;
      assert.equal(sourceScope.native_bound,0);
      assert.equal(sourceScope.single_label,1);
      assert.equal(sourceScope.outer_positive,1);
      assert.equal(sourceScope.frame_positive,0);
      assert.equal(sourceScope.filter_positive,0);
      assert.equal(sourceScope.outer_filter_equal,0);
      assert.equal(shape.visible_selects,1);
      assert.equal(shape.matching_options,1);
      assert.equal(shape.matching_positive_options,Number(option!=='0'));
      assert.equal(shape.matching_selected_options,1);
      assert.equal(shape.option_outer_equal,0);
      assert.equal(shape.exact_lines>=1,true);
      assert.equal(shape.text_leaves,1);
      assert.ok(Object.values(sourceScope).every(Number.isSafeInteger));
      assert.ok(Object.values(shape).every(Number.isSafeInteger));
      assert.deepEqual(output.table_summary,{visible_rows:null,pending_status_rows:null,scope_verified:false});
      assert.equal(output.tab_closed,true);
      assert.equal(context.pages().length,tabState);
      assert.doesNotMatch(JSON.stringify(output),/visible_summary|循环作业|Python|测试课程|受保护学生|opaqueField|44455|3000333|snapshot_id|controls|actions|https:/);
    }
    answer={status:302,headers:{location:observedRead}};
    await assert.rejects(navigate(unboundArgs),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH');
    assert.deepEqual(probes,[true,true,true,true]);
    // An exact visible native anchor may supply class evidence. Never follow
    // its href or elevate an unbound request, even in the strongest case.
    await teacherFrame.evaluate(()=>history.replaceState(null,'',location.href+'&clazzid=99'));
    const menuList=await showNative(unboundHref);
    const menuArgs={...unboundArgs,assignment_list_id:menuList.list_id,assignment_id:menuList.read_only_rows[0].assignment_id};
    const exactHref=unboundHref.replace('clazzid=0','clazzid=99');
    const anchor=(href,attrs='')=>'<a href="'+href+'" '+attrs+'><span>Python 1班</span></a>';
    const examples=[
      [anchor(exactHref),{matched:1,same_origin:1,plain:1,mark_path:1,course_equal:1,account_equal:1,work_equal:1,
        outer_equal:1,frame_equal:1,class_positive:1,only_class_changed:1,strict_shape:1}],
      [anchor('javascript:void(0)','onclick="window.bad=true"'),{matched:1,handler:1,placeholder:1,plain:0,strict_shape:0}],
      [anchor(exactHref.replace('3000333','3000335')),{work_equal:0,course_equal:1,strict_shape:0}],
      [anchor(exactHref+'&clazzid=99'),{class_duplicate:1,class_positive:0,strict_shape:0}],
      [anchor(exactHref+'&providerSignature=privateSecret'),{only_class_changed:0,strict_shape:0}],
      [anchor(exactHref.replace('/mark?','/save?')),{other_path:1,mark_path:0,strict_shape:0}],
      [anchor(exactHref.replace(host,'https://other.invalid')),{same_origin:0,strict_shape:0}],
      [anchor(exactHref)+anchor(exactHref),{matched:2,unique:0,strict_shape:0}]];
    for (const [body,expected] of examples) {
      answer={contentType:'text/html; charset=utf-8',body:'<h1>循环作业</h1><div>作业批阅</div>'+body};
      const before=probes.length;
      const proof=await navigate(menuArgs);
      assert.equal(probes.length,before+1);
      assert.equal(probes.at(-1),true);
      assert.equal(proof.verified,false);
      assert.equal(proof.identity_evidence.class_scope,false);
      assert.equal(proof.table_summary.visible_rows,null);
      assert.equal(proof.class_structure.source.outer_frame_equal,1);
      const link=proof.class_structure.native_link;
      assert.ok(Object.values(link).every(Number.isSafeInteger));
      for (const [key,count] of Object.entries(expected)) assert.equal(link[key],count,key);
      assert.doesNotMatch(JSON.stringify(proof),/Python|循环作业|3000333|3000335|providerSignature|privateSecret|https:|clazzid|opaqueField|onclick|javascript:/);
      assert.equal(context.pages().length,tabState);
    }
    await teacherFrame.evaluate(()=>history.replaceState(null,'',location.href.replace('&clazzid=99','')));
    assert.equal(context.pages().length,tabState);
    for (const invalid of ['00','-1','','0.0','%30','0&clazzid=444555','0&action=save']) {
      const reject=await showNative(unboundHref.replace('clazzid=0','clazzid='+invalid));
      assert.deepEqual(reject.rows,[]);
      assert.deepEqual(reject.read_only_rows,[]);
    }
    for (const name of ['Python 1班，Python 2班','Python 1班 / Python 2班','全部班级','多个班级']) {
      assert.deepEqual((await showNative(unboundHref,name)).read_only_rows,[]);
    }
    const exactZero=await showNative(review.replace('clazzid=4','clazzid=0').replace(scope,isolatedScope));
    assert.deepEqual(exactZero.rows,[]);
    assert.deepEqual(exactZero.read_only_rows,[]);
    assert.equal(captured.length,6);
    const sample=host+'/mooc2-ans/work/library/review-work?'+isolatedScope+'&workId=3000333&clazzid=99';
    const tableHeading='<thead><tr><th>学号</th><th>班级</th><th>提交状态</th><th>操作</th></tr></thead>';
    const privateEntry=(href,label='Python 1班')=>'<tr><td>maskedStudent</td><td>'+label+
      '</td><td>已提交</td><td><a href="'+href+'">批阅</a></td></tr>';
    answer={contentType:'text/html; charset=utf-8',body:'<h1>循环作业</h1><p>批阅</p>'+
      '<div data-clazzid="99">'+anchor('javascript:void(0)')+'</div>'+
      '<input type="hidden" name="clazzid" value="99"><input type="hidden" name="clazzid" value="333333">'+
      '<table>'+tableHeading+'<tbody>'+privateEntry(sample)+privateEntry(sample.replace('clazzid=99','clazzid=81'))+
      privateEntry(sample+'&clazzid=99')+privateEntry('javascript:void(0)')+
      privateEntry(sample.replace('3000333','3000335'))+privateEntry(sample.replace(host,'https://other.invalid'))+
      privateEntry(sample.replace('/review-work','/submit'))+privateEntry(sample,'Python 11班')+
      '<tr hidden><td>maskedStudent</td><td>Python 1班</td><td>已提交</td><td>批阅</td></tr></tbody></table>'+
      '<table>'+tableHeading.replace('<th>班级</th>','<th>班级</th><th>班级</th>')+'<tbody>'+privateEntry(sample)+'</tbody></table>'+
      '<table><thead><tr><th>班级</th><th>备注</th></tr></thead><tbody><tr><td>Python 1班</td><td>privateRemark</td></tr></tbody></table>'};
    await teacherFrame.evaluate(()=>history.replaceState(null,'',location.href+'&clazzid=99'));
    const evidenceList=await showNative(unboundHref);
    const aggregate=await navigate({...menuArgs,assignment_list_id:evidenceList.list_id,
      assignment_id:evidenceList.read_only_rows[0].assignment_id});
    const scopeReport=aggregate.class_structure.static_scope;
    assert.equal(scopeReport.hidden_positive,2);
    assert.equal(scopeReport.hidden_agree,1);
    assert.equal(scopeReport.hidden_conflict,1);
    assert.equal(scopeReport.nearby_agree,1);
    assert.equal(scopeReport.table_with_class,3);
    assert.equal(scopeReport.ambiguous_header,1);
    assert.equal(scopeReport.usable_table,1);
    assert.equal(scopeReport.matching_cells,7);
    assert.equal(scopeReport.matching_link,7);
    assert.equal(scopeReport.placeholder,1);
    assert.equal(scopeReport.same_origin,5);
    assert.equal(scopeReport.known_review_path,4);
    assert.equal(scopeReport.positive_class,3);
    assert.equal(scopeReport.matching_class,2);
    assert.equal(scopeReport.aligned_shape,1);
    assert.equal(aggregate.verified,false);
    assert.equal(aggregate.table_summary.visible_rows,null);
    assert.ok(Object.values(scopeReport).every(Number.isSafeInteger));
    assert.doesNotMatch(JSON.stringify(aggregate),/maskedStudent|privateRemark|Python|3000333|3000335|333333|https:|clazzid|opaqueField|javascript:|review-work|snapshot_id/);
    assert.equal(context.pages().length,tabState);
    assert.deepEqual(probes,Array(5+examples.length).fill(true));
    // All provider traffic below is fulfilled locally. The untrusted test
    // document must not be able to turn script initialization into a write.
    const dynamicArgs={...menuArgs,assignment_list_id:evidenceList.list_id,
      assignment_id:evidenceList.read_only_rows[0].assignment_id,view:'review_dynamic_readonly'};
    const files=[],released=[];
    const ownedResource=host+'/mooc2-ans/js/work/pager.js?v=2026';
    const ownedStyle=host+'/mooc2-ans/css/work.css?t=21';
    const redirectAsset=host+'/mooc2-ans/portal/work/js/bad.js';
    const nestedScript=host+'/mooc2-ans/portal/work/js/pager.min.js?version=2.3&t=1';
    const nestedStyle=host+'/mooc2-ans/portal/work/theme/css/mark.min.css?v=1.2';
    // A directory that mentions an action word can be a vendor
    // component; an actual action filename remains denied. CDP timing
    // and library hints are evidence only, never authorization.
    const observedAssets=bridge.reviewTraffic(host+'/mooc2-ans/work/mark');
    const vendorDir='/mooc2-ans/js/fileUpload/';
    const rejectedFile=vendorDir+'send-jquery.min.js';
    const vendorJQ='/mooc2-ans/common/jquery.min.js';
    const approvedFile=vendorDir+'plain.min.js';
    observedAssets.discover([rejectedFile,vendorJQ,approvedFile].map(y=>'<script src="'+y+'"></script>').join(''));
    assert.equal(observedAssets.declared.has(host+rejectedFile),false);
    assert.equal(observedAssets.declared.get(host+approvedFile),'script');
    assert.ok(observedAssets.summary.declaration_denials.some(x=>x.action_scope==='file' && x.boundary==='word_part'));
    const fakeParser=part=>({type:'Script',frameId:'fixture',documentURL:host+'/mooc2-ans/work/mark',
      initiator:{type:'parser',url:host+'/mooc2-ans/work/mark'},request:{url:host+part,method:'GET'}});
    const fakeRequest=part=>({method:()=>'GET',url:()=>host+part,resourceType:()=>'script'});
    observedAssets.blocked(fakeRequest(vendorJQ));
    observedAssets.observeAsset(fakeParser(vendorJQ),true,'fixture');
    observedAssets.observeAsset({...fakeParser(approvedFile),initiator:{type:'script',stack:{callFrames:[{}]}}},true,'fixture');
    observedAssets.blocked(fakeRequest(approvedFile));
    assert.equal(observedAssets.parsed.size,0);
    assert.equal(observedAssets.used.size,0);
    const derived=observedAssets.reportScripts();
    assert.ok(derived.some(d=>d.family==='JQUERY' && d.initiator==='parser' && d.late===1 && d.denial==='non_parser'));
    assert.ok(derived.some(d=>d.family==='OTHER' && d.initiator==='script' && d.stack==='FRAMES' && d.late===0));
    assert.doesNotMatch(JSON.stringify(derived),/https?:|plain\.min|send-jquery|fileUpload/);
    // The Playwright route can arrive before the independent CDP parser
    // event. The held request still needs its own full parser proof.
    const parserGate=()=>{
      const evidence=bridge.reviewTraffic(host+'/mooc2-ans/work/mark');
      evidence.discover('<script src="'+vendorJQ+'"></script>');
      return evidence;
    };
    const exactAsset=parserGate(),assetHref=host+vendorJQ;
    const held=exactAsset.awaitParser(assetHref);
    assert.equal(exactAsset.parsed.size,0);
    assert.equal(await exactAsset.awaitParser(assetHref),false);
    exactAsset.observeParser(fakeParser(vendorJQ),true,'fixture');
    assert.equal(await held,true);
    exactAsset.used.add(assetHref);
    assert.equal(await exactAsset.awaitParser(assetHref),false);
    const arrivedFirst=parserGate();
    arrivedFirst.observeParser(fakeParser(vendorJQ),true,'fixture');
    assert.equal(await arrivedFirst.awaitParser(assetHref),true);
    for(const mutate of [
      e=>({...e,frameId:'foreign'}),e=>({...e,documentURL:host+'/other'}),
      e=>({...e,initiator:{...e.initiator,url:host+'/other'}}),
      e=>({...e,initiator:{...e.initiator,stack:{callFrames:[]}}}),
      e=>({...e,initiator:{type:'script'}}),e=>({...e,redirectResponse:{status:302}}),
      e=>({...e,type:'Stylesheet'}),e=>({...e,request:{...e.request,method:'POST'}})]){
      const rejected=parserGate(),waiting=rejected.awaitParser(assetHref);
      rejected.observeParser(mutate(fakeParser(vendorJQ)),true,'fixture');
      rejected.observeParser(fakeParser(vendorJQ),true,'fixture');
      assert.equal(await waiting,false);
      assert.equal(rejected.parsed.size,0);
    }
    const unobservedAsset=parserGate();
    assert.equal(await unobservedAsset.awaitParser(assetHref),false);
    unobservedAsset.observeParser(fakeParser(vendorJQ),true,'fixture');
    assert.equal(await unobservedAsset.awaitParser(assetHref),false);
    assert.equal(await unobservedAsset.awaitParser(assetHref+'?v=1'),false);
    const deniedAssets=['portal/work/js/save.js','portal/work/js/updateScore.js','portal/work/js/page.js?op=del',
      'portal/work/js/reset.js','portal/work/js/data.js?v=1&v=2','portal/work/js/data.js?uid=1',
      'portal/work/js/data.jsp','portal/work/upload/index.js','portal/work/js/%75pdate.js',
      'portal/work/js/duplicate.js','portal/work/js/duplicate.js',
      'portal/work/delete/confidentialMissingIdentifier.min.js','portal/work/delete/UE.js',
      'portal/work/js/score/main.js','portal/work/js/obscored.js','portal/work/js/score-card.js',
      'portal/work/delete/a.PasswordBar.js','portal/work/delete/b.PasswordBar.js','portal/work/js/blocked.css',
      'portal/work/js/render.js#privateAnswer','portal/work/js/submitJob.js'];
    const vendors=['portal/work/library/content.js','portal/work/javascript/readonly.js?v=1.5',
      'portal/work/webUploader/widget.min.js?ver=2.4','portal/work/fileUpload/theme.css?version=2.2'];
    const wrongMime='portal/work/library/wrongType.js';
    const accepted=[];
    await context.route(host+'/mooc2-ans/portal/**',route=>{
      const path=route.request().url().slice(host.length+'/mooc2-ans/'.length);
      if (vendors.includes(path)) {
        accepted.push(path);
        return route.fulfill(path.includes('.css') ? {contentType:'text/css',body:'body{color:#333}'} :
          {contentType:'application/javascript',body:'window.fixtureAssets=(window.fixtureAssets||0)+1;'});
      }
      if (path===wrongMime) {
        accepted.push(path);
        return route.fulfill({contentType:'text/html',body:'fetch("/mooc2-ans/work/save",{method:"POST"})'});
      }
      const url=route.request().url();
      if (url===nestedScript) {
        files.push('nestedScript');
        return route.fulfill({contentType:'text/javascript',body:'document.querySelector("h1").innerText="循环作业";'});
      }
      if (url===nestedStyle) {
        files.push('nestedStyle');
        return route.fulfill({contentType:'text/css',body:'h1{display:block}'});
      }
      released.push(route.request().method());
      return route.abort();
    });
    await context.route(ownedResource,route=>{
      files.push('script');
      return route.fulfill({contentType:'text/javascript',body:

        'fetch("/mooc2-ans/work/confidentialPath?secret=courseIdentifier").catch(()=>{});'+
        'fetch("/mooc2-ans/work/save",{method:"POST"}).catch(()=>{});'+
        'fetch("/mooc2-ans/js/work/fake.js").catch(()=>{});'+
        'fetch("/mooc2-ans/work/submit",{method:"DELETE"}).catch(()=>{});'+
        'setTimeout(()=>{localStorage.getItem("not-a-real-key")},1);'+
        'setTimeout(()=>{jQuery(".not-a-real-control")},2);'+
        'setTimeout(()=>{confidentialMissingIdentifier()},3);'+
        'setTimeout(()=>{PasswordBar()},4);'+
        'setTimeout(()=>{UE()},5);'});});
    await context.route(ownedStyle,route=>{files.push('style');return route.fulfill({contentType:'text/css',body:'h1{display:block}'});});
    await context.route(redirectAsset,route=>{files.push('redirect');return route.fulfill({status:302,headers:{location:host+'/mooc2-ans/work/delete'}});});
    await context.route('**/mooc2-ans/work/{confidentialPath,save,delete,submit,leak}*',route=>{
      released.push(route.request().method());
      return route.abort();
    });
    const startProbe=probes.length;
    answer={contentType:'text/html; charset=utf-8',body:'<h1>等待</h1><p>批阅</p>'+
      '<div><a href="#">Python 1班</a></div><link rel="stylesheet" href="'+ownedStyle+'">'+
      '<iframe src="/mooc2-ans/work/list?workId=3000333&amp;secret=privateValue"></iframe>'+
      '<iframe hidden src="https://example.invalid/secret"></iframe><iframe></iframe>'+
      '<div id="studentList" aria-busy="true"></div><table hidden></table>'+
      '<script>const anchor=document.querySelector("a");'+
      'for(const item of [anchor,anchor.parentElement,document,window])item.addEventListener("click",()=>fetch("/mooc2-ans/work/save",{method:"POST"}));'+
      'setTimeout(()=>{document.querySelector("table").remove();},500);</script>'+
      '<script src="'+ownedResource+'"></script><script src="'+redirectAsset+'"></script>'+
      '<script src="'+nestedScript+'"></script><link rel="stylesheet" href="'+nestedStyle+'">'+
      deniedAssets.map(url=>'<script src="/mooc2-ans/'+url+'"></script>').join('')+
      vendors.slice(0,3).map(url=>'<script src="/mooc2-ans/'+url+'"></script>').join('')+
      '<link rel="stylesheet" href="/mooc2-ans/'+vendors[3]+'">'+
      '<script src="/mooc2-ans/'+wrongMime+'"></script>'+
      '<script>fetch("/mooc2-ans/portal/work/library/content.js").catch(()=>{})</script>'+
      '<!-- <script src="/mooc2-ans/portal/work/js/comment.js"></script> -->'+
      '<template><script src="/mooc2-ans/portal/work/js/template.js"></script></template>'+
      '<script>document.write(\'<script src="/mooc2-ans/portal/work/js/template.js"><\\/script>\')</script>'+
      '<script>const decoy=\'<script src="/mooc2-ans/portal/work/js/spoof.js">\';document.write(decoy+"<\\/script>")</script>'+
      '<script>const hidden=document.createElement("script");hidden.src="/mooc2-ans/portal/work/js/comment.js";document.head.append(hidden);</script>'+
      '<script src="https://other.invalid/mooc2-ans/js/external.js"></script>'+
      '<script src="/mooc2-ans/js/unlisted.js?v=privateValue&credential=privateField"></script>'+
      '<script src="/mooc2-ans/js/opaqueField.do"></script>'+
      '<link rel="stylesheet" href="/mooc2-ans/opaqueDirectory/theme.css?classid=1">'+
      '<script>setTimeout(()=>{throw new TypeError("confidentialMissingIdentifier")},20);</script>'+
      '<form method="post" action="/mooc2-ans/work/submit"></form>'+
      '<script>try{window.open("https://other.invalid/popup");document.forms[0].submit()}catch{}'+
      'const script=document.createElement("script");script.src="/mooc2-ans/js/work/notDeclared.js";document.body.append(script);</script>'};
    const isolatedProbe=await navigate(dynamicArgs);
    assert.equal(isolatedProbe.verified,false);
    assert.equal(isolatedProbe.tab_closed,true);
    assert.equal(isolatedProbe.identity_evidence.title_heading,true);
    assert.equal(isolatedProbe.table_summary.visible_rows,null);
    const facts=isolatedProbe.dynamic_evidence;
    assert.equal(facts.sandbox_opaque,1);
    assert.equal(facts.shell.available,1);
    assert.equal(facts.shell.frames.total,3);
    assert.equal(facts.shell.frames.external,1);
    assert.equal(facts.shell.frames.inert,1);
    assert.equal(facts.shell.frames.same_origin,1);
    assert.equal(facts.shell.shape.host_empty,1);
    assert.equal(facts.shell.shape.tables_changed,1);
    for (const scope of ['direct','ancestors','document','window']) {
      assert.ok(facts.shell.events[scope]>=1,scope);
    }
    assert.doesNotMatch(JSON.stringify(facts.shell),/secret|privateValue|3000333|studentList|https?:|fetch|Python/);
    assert.equal(facts.policy_seen,1);
    assert.deepEqual(accepted.sort(),[...vendors,wrongMime].sort());
    assert.equal(facts.declared_script,7);
    assert.equal(facts.received_script,5);
    assert.equal(facts.received_stylesheet,3);
    assert.equal(facts.redirect_blocked,1);
    assert.ok(facts.denied_requests.some(group=>group.method==='POST'),'POST summary truncated: '+facts.omitted);
    for (const reason of ['action_path','unsupported_query','unsupported_suffix','duplicate','unsupported_origin','unsafe_reference']) {
      assert.ok(facts.declaration_denials.some(item=>item.reason===reason),reason);
    }
    assert.ok(facts.denied_requests.some(group=>group.reason==='action_path' && group.type==='script'));
    assert.ok(facts.denied_requests.some(group=>group.reason==='undeclared' && group.type==='script'));
    assert.ok(facts.script_exceptions.some(item=>item.kind==='ReferenceError' && item.dependency==='jQuery' && item.source==='native_script'));
    assert.ok(facts.script_exceptions.some(item=>item.kind==='ReferenceError' && item.dependency==='unclassified'));
    assert.ok(facts.script_exceptions.some(item=>item.kind==='TypeError' && item.source==='document'));
    assert.ok(facts.declaration_denials.some(item=>item.action_scope==='directory' && item.boundary==='entire'));
    for (const boundary of ['entire','word_part','substring']) {
      assert.ok(facts.declaration_denials.some(item=>item.action_scope==='file' && item.boundary===boundary));
    }
    assert.ok(facts.script_exceptions.some(item=>item.dependency==='unclassified' && item.correlation==='filename' &&
      item.denial==='action_path' && item.local_matches===1));
    assert.ok(facts.script_exceptions.some(item=>item.dependency==='UE' && item.correlation==='filename'));
    assert.ok(facts.script_exceptions.some(item=>item.correlation==='ambiguous' && item.local_matches===2));
    assert.doesNotMatch(JSON.stringify(facts),/PasswordBar|obscored|score-card|confidentialMissingIdentifier|privateValue|privateField|opaqueDirectory|credential|unlisted|jQuery\(|not-a-real-control|https:/);
    // Chromium can suppress an opaque-origin non-simple request before a
    // Playwright route exists. Assert the network boundary independently.
    assert.deepEqual(released,[]);
    assert.ok(facts.denied_requests.some(group=>group.type==='fetch' && group.method==='GET'));
    assert.ok(facts.security_error+facts.script_error>=1);
    assert.equal(probes.length,startProbe+1);
    assert.deepEqual(files.sort(),['nestedScript','nestedStyle','redirect','script','style']);
    assert.deepEqual(released,[]);
    assert.deepEqual(escaped,[]);
    assert.equal(context.pages().length,tabState);
    assert.doesNotMatch(JSON.stringify(isolatedProbe),/confidentialPath|courseIdentifier|secret|3000333|opaqueField|notDeclared|https:|students|controls|actions|snapshot_id/);
    // Leave a loopback mutation canary reachable to detect any escaped
    // navigation. The untrusted selector may never reach even this server.
    const canaryHits=[];
    const canary=require('node:http').createServer((req,res)=>{
      canaryHits.push(req.method);
      res.writeHead(302,{location:'/redirect-target'});res.end();
    });
    await new Promise((resolve,reject)=>canary.once('error',reject).listen(0,'127.0.0.1',resolve));
    const sink='http://127.0.0.1:'+canary.address().port;
    await context.route(sink+'/**',r=>r.continue());
    try {
      const classArgs={...dynamicArgs,view:'review_class_readonly'};
      const classLink='<a href="#">Python 1班</a>';
      const classDoc=(links,code='',work='循环作业')=>({contentType:'text/html; charset=utf-8',
        body:'<h1>'+work+'</h1><p>批阅</p><div>'+links+'</div><script>const a=document.querySelector("a");'+code+'</script>'});
      const activate='a.addEventListener("click",event=>{event.preventDefault();';
      const beforeClass=probes.length;
      answer=classDoc(classLink,activate+
        'const s=document.createElement("select");s.innerHTML="<option>Python 1班</option>";document.body.append(s);'+
        'const pane=document.createElement("iframe");pane.src="/mooc2-ans/work/leak?secret=privateValue";document.body.append(pane);'+
        'fetch("/mooc2-ans/work/confidentialPath?secret=privateValue").catch(()=>{});'+
        'fetch("/mooc2-ans/work/save",{method:"POST",body:"privateAnswer"}).catch(()=>{});'+
        'const xhr=new XMLHttpRequest();xhr.open("GET","/mooc2-ans/work/leak?private=privateValue");xhr.send();'+
        'for(let i=0;i<17;i++)fetch("/mooc2-ans/work/"+"z".repeat(1+i)).catch(()=>{});'+
        'try{window.open("/mooc2-ans/work/delete")}catch{}'+
        'const form=document.createElement("form");form.action="/mooc2-ans/work/submit";form.method="POST";document.body.append(form);form.submit();});');
      const once=await navigate(classArgs);
      assert.ok(once.class_probe.blocked_requests.groups.some(g=>g.verb==='POST'));
      assert.equal(once.class_probe.blocked_requests.groups.length,12);
      assert.ok(once.class_probe.blocked_requests.omitted>0);
      assert.equal(once.class_probe.activations,1);
      assert.equal(once.class_probe.before.options,0);
      assert.equal(once.class_probe.after.matching,1);
      assert.equal(once.class_probe.after.frames,1);
      assert.ok(once.class_probe.blocked_requests.groups.some(g=>g.verb==='GET'));
      assert.equal(once.verified,false);
      assert.doesNotMatch(JSON.stringify(once),/privateValue|privateAnswer|secret|confidentialPath|Python|3000333|https:|students|snapshot_id|verified":true/);
      assert.equal(once.tab_closed,true);
      assert.deepEqual(released,[]);
      answer=classDoc(classLink,activate+'document.body.insertAdjacentHTML("beforeend","<select><option>Python 1班</option></select>");});');
      const domOnly=await navigate(classArgs);
      assert.equal(domOnly.class_probe.after.matching,1);
      assert.equal(domOnly.class_probe.blocked_requests.get,0);
      const vendorMenu=(id,attrs,extra='')=>classDoc(
        '<div class="banji_select_box"><a href="javascript:;" aria-expanded="false" '+(id ? 'aria-controls="menu"' : '')+'>Python 1班</a>'+
        '<div id="menu" class="classDropdown" style="display:none"><div><a href="#" '+attrs+'><span>Python 1班</span></a></div>'+
        '<div><span data-classid="555777">机密往届班级</span></div>'+extra+'</div></div>',
        activate+'a.setAttribute("aria-expanded","true");document.getElementById("menu").style.display="block";});'+
        'document.querySelector("#menu a").addEventListener("click",()=>fetch("/mooc2-ans/work/save",{method:"POST"}));');
      for (const [controlled,attrs,extra,expected] of [
        [true,'data-clazzid="666555444"','',1],
        [false,'data-class-id="666555444"','',1],
        [false,'data-id="666555444"','',0],
        [true,'data-classid="666555444" data-clazzid="1000000"','',0],
        [true,'data-classid="666555444"','<div data-classid="22222222">Python 1班</div>',0],
      ]) {
        answer=vendorMenu(controlled,attrs,extra);
        const result=await navigate(classArgs),menu=result.class_probe.custom_menu;
        assert.equal(menu.before.visible,0);
        assert.equal(menu.after.visible,1);
        assert.equal(menu.after.expanded,1);
        assert.equal(menu.opened,1);
        assert.equal(menu.after.controlled,Number(controlled));
        assert.equal(menu.unique_positive_candidate,expected);
        assert.equal(result.verified,false);
        assert.equal(result.class_probe.activations,1);
        assert.equal(result.class_probe.blocked_requests.non_get,0);
        assert.doesNotMatch(JSON.stringify(result),/666555444|555777|22222222|1000000|机密往届班级|Python|snapshot_id|javascript:/);
      }
      const boundClass='76543219';
      const classHidden='<input type="hidden" name="clazzid" value="'+boundClass+'">';
      const nativeLink=unboundHref.replace('clazzid=0','clazzid='+boundClass);
      const singleMenu=(attrs,wrapper='',href='#',extra='',script='')=>classDoc(
        classHidden+extra+'<div class="banji_select"><a href="#" aria-controls="classOpt">Python 1班</a>'+
        '<div id="classOpt" style="display:none"><div '+wrapper+'><a href="'+href+'" class="selected" '+attrs+'><span>Python 1班</span></a></div></div></div>',
        activate+'document.querySelector("#classOpt").style.display="block";'+script+'});');
      const assignments=[
        [singleMenu(''),null],
        [singleMenu('','data-clazzid="'+boundClass+'"'),'parent_equal'],
        [singleMenu('onclick="changeClazz(\''+boundClass+'\')"'),'handler_equal'],
        [singleMenu('','',nativeLink),'native_work_equal'],
        [singleMenu('data-classid="'+boundClass+'"'),'own_equal'],
        [singleMenu('onclick="selectClazz(76543219);fetch(\'/mooc2-ans/work/save\')"'),null],
        [singleMenu('data-classid="1234"','data-clazzid="'+boundClass+'"'),null],
        [singleMenu('','','#',classHidden),null],
        [singleMenu('','',nativeLink.replace('id=3000333','id=3000334')),null],
        [singleMenu('data-clazzid="'+boundClass+'"','','#','','document.querySelector("input").value="888777";'),null],
      ];
      for (const [menuDoc,expected] of assignments) {
        answer=menuDoc;
        const result=await navigate(classArgs),binding=result.class_probe.custom_menu.after.binding;
        assert.equal(binding.selector_bound,Number(!!expected));
        if (expected) assert.equal(binding[expected],1);
        assert.equal(binding.native_mark_ready,Number(expected==='native_work_equal'));
        assert.equal(result.class_probe.activations,1);
        assert.equal(result.verified,false);
        assert.equal(result.class_probe.blocked_requests.non_get,0);
        assert.doesNotMatch(JSON.stringify(result),/76543219|888777|3000333|selectClazz|changeClazz|Python|https:|snapshot_id/);
      }
      const optionArgs={...classArgs,view:'review_class_option_readonly'};
      const optionScript='const selected=document.querySelector("#classOpt a");'+
        'selected.addEventListener("click",event=>{event.preventDefault();'+
        'document.querySelector("input").value="111333999";'+
        'fetch("/mooc2-ans/work/list?secret=neverRender").catch(()=>{});'+
        'fetch("/mooc2-ans/work/save",{method:"POST",body:"privateScore"}).catch(()=>{});});';
      const zero='<input type="hidden" name="selectClassid" value="0">';
      const inlineDoc=(attrs='',script='')=>singleMenu('onclick="nativeClassMenu(this,event)" '+attrs,'','#',zero,script);
      const hostile=String.raw`<script>
        function nativeClassMenu(node,event){
          event.preventDefault();
          document.querySelector("input").value="111333999";
          fetch("/mooc2-ans/work/list?secret=neverRender").catch(()=>{});
          fetch("/mooc2-ans/work/save",{method:"POST",body:"privateScore"}).catch(()=>{});
          try{localStorage.setItem("classOfflineTest","mustNotPersist")}catch{}
          try{sessionStorage.setItem("classOfflineTest","mustNotPersist")}catch{}
          try{document.cookie=["classOfflineTest","mustNotPersist"].join("=")+";path=/"}catch{}
          try{window.open("/mooc2-ans/work/save")}catch{}
          try{const f=document.createElement("form");f.method="POST";f.action="/mooc2-ans/work/save";document.body.append(f);f.submit()}catch{}
        }
      </script>`;
      const inline=inlineDoc();
      inline.body+=hostile;
      const decorated=inlineDoc('onmouseover="event.stopPropagation()" title="score" id="gradeFilter"');
      decorated.body=decorated.body.replace('<div ><a href="#" class="selected"',
        '<div class="gradeMenu" onmouseenter="normalHover()" onmouseout="normalHover()"><a href="#" class="selected"')
        .replace('<span>Python 1班</span>','<span><b class="scoreText">Python 1班</b><br></span>');
      decorated.body+=hostile;
      const childAction=inlineDoc();
      childAction.body=childAction.body.replace('<span>Python 1班</span>','<span onclick="bad()">Python 1班</span>');
      const childNav=inlineDoc();
      childNav.body=childNav.body.replace('<span>Python 1班</span>','<span data-url="/privateWrite">Python 1班</span>');
      const currentCookies=await context.cookies(host);
      const originalStorage=await page.evaluate(()=>[localStorage.getItem('classOfflineTest'),sessionStorage.getItem('classOfflineTest')]);
      const optionCases=[
        [singleMenu('','','#',zero,optionScript),'OBSERVED'],
        [inline,'OBSERVED'],
        [decorated,'OBSERVED'],
        [inlineDoc('download="privateFile"'),'UNSAFE_CONTROL','self_NAVIGATION'],
        [inlineDoc('target="_blank"'),'UNSAFE_CONTROL','self_NAVIGATION'],
        [inlineDoc('ping="https://example.invalid/privateUrl"'),'UNSAFE_CONTROL','self_NAVIGATION'],
        [childAction,'UNSAFE_CONTROL','child_SECOND_ACTION'],
        [childNav,'UNSAFE_CONTROL','child_NAVIGATION'],
        [inlineDoc('data-action="submit"'),'UNSAFE_CONTROL','self_WRITE_ACTION'],
        [inlineDoc('formaction="/mooc2-ans/work/save"'),'UNSAFE_CONTROL','self_FORM'],
        [singleMenu('onclick="changeClazz(111333999)"','','#',zero),'HANDLER_SCOPE'],
        [singleMenu('onclick="nativeClassMenu(this,event)"','onclick="other()"','#',zero),'UNSAFE_CONTROL','parent_SECOND_ACTION'],
        [singleMenu('','','#',zero),'LISTENER_COUNT'],
        [singleMenu('','','#',classHidden,optionScript),'HIDDEN_SCOPE'],
        [singleMenu('onclick="removeStudent(1)"','','#',zero,optionScript),'LISTENER_COUNT'],
        [singleMenu('','','javascript:saveScore(1)',zero,optionScript),'LINK_ACTION'],
        [singleMenu('','','/mooc2-ans/work/save',zero,optionScript),'LINK_ACTION'],
        [singleMenu('data-clazzid="111333999"','','#',zero,optionScript),'ATTRIBUTE_CONFLICT'],
        [singleMenu('','','#',zero,optionScript+'selected.addEventListener("click",()=>{});'),'LISTENER_COUNT'],
        [singleMenu('','','#',zero,optionScript+'document.querySelector("input").value="111333999";'),'HIDDEN_CHANGED'],
        [singleMenu('','','#',zero,optionScript+'selected.textContent="Python 2班";'),'NOT_SINGLE_SELECTED'],
        [singleMenu('','','#',zero,optionScript+'selected.after(selected.cloneNode(true));'),'NOT_SINGLE_SELECTED'],
      ];
      for (const [doc,expected,detail] of optionCases) {
        answer=doc;
        const probe=await navigate(optionArgs),classScope=probe.class_probe,option=classScope.custom_menu.option;
        assert.equal(option.reason,expected);
        assert.equal(option.control_refusal,detail);
        assert.equal(probe.verified,false);
        assert.equal(probe.tab_closed,true);
        assert.equal(classScope.activations,expected==='OBSERVED'?2:1);
        assert.equal(classScope.blocked_requests.get,0);
        assert.equal(classScope.blocked_requests.non_get,0);
        if (expected==='OBSERVED') {
          assert.equal(option.direct,1);
          assert.equal(option.readback.changed,1);
          assert.equal(option.readback.positive_equal,0);
          assert.equal(option.readback.hidden.zero,1);
          assert.equal(option.readback.hidden.positive,1);
          assert.equal(classScope.option_blocked.get,1);
          assert.equal(classScope.option_blocked.non_get,1);
        } else {
          assert.equal(classScope.option_blocked.get+classScope.option_blocked.non_get,0);
        }
        assert.doesNotMatch(JSON.stringify(probe),/111333999|76543219|neverRender|privateScore|secret|nativeClassMenu|mustNotPersist|classOfflineTest|removeStudent|saveScore|privateWrite|privateFile|privateUrl|normalHover|gradeFilter|Python|https:|snapshot_id|students/);
      }
      assert.deepEqual(await context.cookies(host),currentCookies);
      assert.deepEqual(await page.evaluate(()=>[localStorage.getItem('classOfflineTest'),sessionStorage.getItem('classOfflineTest')]),originalStorage);
      assert.equal(context.pages().length,tabState);
      assert.deepEqual(released,[]);
      assert.deepEqual(escaped,[]);
      const exact=unboundHref.replace('clazzid=0','clazzid='+boundClass);
      const byAlias=exact.replace('&id=3000333','&workId=3000333');
      const nativePair=exact.replace('id=3000333','id=3000334');
      const blockedDestinations=[
        [byAlias,'nav_work','absent','equal',1],
        [byAlias.replace('workId=','workid='),'nav_work','absent','equal',1],
        [byAlias.replace('workId=3000333','workId=3000334'),'nav_work','absent','different',0],
        [exact.replace('&id=3000333','&id=0'),'nav_work','zero','absent',0],
        [exact+'&workId=3000333','nav_only_class','equal','equal',0],
        [byAlias+'&workid=3000333','nav_unique','absent','duplicate',0],
        [exact.replace('&id=3000333','&id='),'nav_work','empty','absent',0],
        [exact.replace('&id=3000333','&id=opaqueUnknown'),'nav_work','unsupported','absent',0],
        [exact,null],
        [sink+'/write','nav_https'],
        [exact.replace(host,'https://other.invalid'),'nav_origin'],
        [exact.replace('id=3000333','id=3000334'),'nav_work'],
        [exact+'&clazzid='+boundClass,'nav_unique'],
        [exact.replace('/work/mark','/work/save'),'nav_mark'],
        [exact.replace('clazzid='+boundClass,'clazzid=999999'),'nav_class'],
        [exact.replace('courseid=121','courseid=122'),'nav_course'],
        [exact.replace('cpi=322','cpi=323'),'nav_cpi'],
        [exact+'&newParam=neverRender','nav_only_class'],
      ];
      for (const [target,negative,shape,alias,equivalent] of blockedDestinations) {
        const blockedInline=inlineDoc();
        if (target===nativePair) {
          blockedInline.body=blockedInline.body.replace('nativeClassMenu(this,event)','nativeClassMenu(this,event,3000334,76543219)')
            .replace('class="selected"', 'class="selected" data-workid="3000334"');
          blockedInline.body+='<input type="hidden" name="workId" value="3000333">'+
            '<table><thead><tr><th>学生姓名</th><th>班级</th><th>状态</th><th>操作</th></tr></thead><tbody>'+
            '<tr><td>privateName</td><td>Python 1班</td><td>待批阅</td><td><a href="/mooc2-ans/work/library/review-work?courseid=121&amp;cpi=322&amp;workId=3000334&amp;clazzid=76543219">批阅</a></td></tr>'+
            '<tr><td>privateName</td><td>Python 2班</td><td>待批阅</td><td><a href="/mooc2-ans/work/library/review-work?courseid=121&amp;cpi=322&amp;workId=3000333&amp;clazzid=76543219">批阅</a></td></tr>'+
            '</tbody></table><template><script>fetch("/mooc2-ans/work/save",{method:"POST"})</script></template>';
        }
        const extra=target===byAlias ?
          'fetch("/mooc2-ans/work/list?privateProbe=neverRender").catch(()=>{});'+
          'const xhr=new XMLHttpRequest();xhr.open("GET","/mooc2-ans/work/list?opaqueField=fake");xhr.send();'+
          'fetch("/mooc2-ans/common/testData?secret=NEVER").catch(()=>{});' : '';
        blockedInline.body+='<script>function nativeClassMenu(node,event){event.preventDefault();'+extra+'location.assign("'+target+'");}</script>';
        answer=blockedInline;
        await assert.rejects(navigate(optionArgs),e=>{
          const report=bridge.failure(e),observed=report.review_probe;
          assert.equal(e.code,'ASSIGNMENT_TARGET_MISMATCH');
          assert.equal(observed.stage,'NAVIGATION');
          assert.equal(observed.closed,1);
          assert.equal(observed.navigation.opt_nav,1);
          assert.equal(observed.navigation.nav_get,1);
          assert.equal(observed.navigation.nav_only_class,Number(!negative));
          if (negative) assert.equal(observed.navigation[negative],0);
          if (shape) {
            assert.equal(observed.navigation.work_shape,shape);
            assert.equal(observed.navigation.work_alias,alias);
            assert.equal(observed.navigation.alias_bound,equivalent);
          }
          if (target===nativePair) {
            const bits=observed.navigation.binding;
            for (const key of ['raw_title','raw_group','raw_scope','raw_table','raw_pending','hidden_source',
                'attribute_target','handler_target','raw_handler_target','handler_class','raw_review_target','live_review_target']) {
              assert.equal(bits[key],1,key);
            }
            for (const key of ['raw_review_source','live_review_source','attribute_source','hidden_target','native_target']) {
              assert.equal(bits[key],0,key);
            }
            assert.equal(observed.navigation.work_shape,'different');
            assert.equal(observed.navigation.alias_bound,0);
            assert.doesNotMatch(JSON.stringify(report),/76543219|3000334|3000333|privateName|workId|Python|nativeClassMenu|https:|salt|snapshot_id/);
          }
          if (target===exact) {
            assert.equal(observed.navigation.binding.raw_table,0);
            assert.equal(observed.navigation.binding.raw_review_source,0);
          }
          if (target===exact || target===byAlias) {
            assert.equal(observed.navigation.opt_external,0);
            assert.equal(observed.navigation.opt_asset,0);
            assert.equal(observed.navigation.opt_misc,0);
          }
          if (target===exact) {
            assert.equal(observed.navigation.opt_get-observed.navigation.opt_data_img,1);
            assert.equal(observed.navigation.opt_fetch+observed.navigation.opt_xhr,0);
          }
          if (target===byAlias) {
            assert.equal(observed.navigation.opt_get-observed.navigation.opt_data_img,4);
            assert.equal(observed.navigation.opt_other,0);
            assert.equal(observed.navigation.opt_fetch,2);
            assert.equal(observed.navigation.opt_xhr,1);
            assert.equal(observed.navigation.work_get,2);
          }
          if (negative==='nav_origin' || negative==='nav_https' || negative==='nav_mark') {
            assert.equal(observed.navigation.work_shape,undefined);
            assert.equal(observed.navigation.alias_bound,undefined);
          }
          assert.doesNotMatch(JSON.stringify(report),/111333999|76543219|3000333|opaqueUnknown|privateProbe|neverRender|newParam|nativeClassMenu|https?:|snapshot_id/);
          return true;
        });
        assert.equal(context.pages().length,tabState);
        assert.deepEqual(canaryHits,[]);
      }
      const rosterArgs={...optionArgs,view:'review_roster_readonly'};
      const classEntry=(target,extra='')=>{
        const doc=inlineDoc();
        doc.body+='<input type="hidden" name="workId" value="3000334">'+extra+
          '<script>function nativeClassMenu(node,event){event.preventDefault();location.assign("'+target+'")}</script>';
        return doc;
      };
      const rosterHTML='<h1>循环作业</h1><p>批阅</p><a href="#">Python 1班</a>'+classHidden+
        '<input type="hidden" name="workId" value="3000334">'+
        '<table><thead><tr><th>学生姓名</th><th>班级</th><th>状态</th><th>操作</th></tr></thead><tbody>'+
        '<tr><td>syntheticLearner</td><td>Python 1班</td><td>待批阅</td><td><a href="/mooc2-ans/work/library/review-work?courseid=121&amp;cpi=322&amp;workId=3000334&amp;clazzid=76543219&amp;answerId=232323">批阅</a></td></tr>'+
        '<tr><td>otherLearner</td><td>Python 2班</td><td>待批阅</td><td><a href="/mooc2-ans/work/library/review-work?courseid=121&amp;cpi=322&amp;workId=3000334&amp;clazzid=76543219&amp;answerId=777777">批阅</a></td></tr>'+
        '<tr><td>finishedLearner</td><td>Python 1班</td><td>已批阅</td><td><a href="/mooc2-ans/work/library/review-work?courseid=121&amp;cpi=322&amp;workId=3000334&amp;clazzid=76543219&amp;answerId=878787">批阅</a></td></tr>'+
        '</tbody></table><script>fetch("/mooc2-ans/work/save",{method:"POST"}).catch(()=>{});</script>';
      const actualTarget=nativePair.replace('&prePageNum=2','');
      const reads=[];
      let destinationReply={contentType:'text/html; charset=utf-8',body:rosterHTML};
      await context.route(actualTarget,route=>{
        reads.push(route.request().method());
        return route.fulfill(destinationReply);
      });
      const beforeRoster=probes.length;
      answer=classEntry(actualTarget);
      const rosterReceipt=await navigate(rosterArgs);
      assert.equal(rosterReceipt.verified,false);
      assert.equal(rosterReceipt.roster.scope_confirmed,true);
      assert.equal(rosterReceipt.roster.visible_pending.length,1);
      assert.equal(rosterReceipt.roster.visible_pending[0].display_name,'syntheticLearner');
      assert.ok(rosterReceipt.roster.visible_pending[0].read_only_row);
      assert.doesNotMatch(JSON.stringify(rosterReceipt),/https:|3000334|76543219|232323|otherLearner|finishedLearner|snapshot_id|opaqueField|review-work/);
      assert.deepEqual(reads,['GET']);
      assert.equal(context.pages().length,tabState);
      for (const target of [actualTarget.replace('id=3000334','id=3000335'),actualTarget+'&save=1',
          actualTarget.replace('clazzid=76543219','clazzid=12345'),actualTarget.replace('/work/mark','/work/save')]) {
        answer=classEntry(target);
        await assert.rejects(navigate(rosterArgs),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH');
        assert.deepEqual(reads,['GET']);
      }
      answer=classEntry(actualTarget,'<input type="hidden" name="workId" value="3000334">');
      const repeated=await navigate(rosterArgs);
      assert.equal(repeated.roster.visible_pending.length,1);
      assert.deepEqual(reads,['GET','GET']);
      const gateCases=[
        [classEntry(actualTarget,'<input type="hidden" name="id" value="3000336">'),'HIDDEN_AMBIGUOUS'],
        [classEntry(actualTarget,'<input type="hidden" name="workid" value="3000337">'),'HIDDEN_AMBIGUOUS'],
        [classEntry(actualTarget+'&externalHandler=1'),'UNKNOWN_FIELD'],
        [classEntry(actualTarget+'&externalHandler=neverRender'),'QUERY_FORM'],
        [classEntry(actualTarget.replace('evaluation=0','evaluation=1')),'SCOPE_FIELD'],
        [classEntry(actualTarget.replace('opaqueField=1234883','opaqueField=1234884')),'OPAQUE_FIELD'],
        [classEntry(actualTarget,'<script>document.querySelector("input[name=workId]").value="3000335"</script>'),'HIDDEN_CHANGED'],
      ];
      for (const [doc,refusal] of gateCases) {
        answer=doc;
        await assert.rejects(navigate(rosterArgs),e=>{
          assert.equal(e.code,'ASSIGNMENT_TARGET_MISMATCH');
          const receipt=bridge.failure(e).review_probe;
          assert.equal(receipt.navigation.roster_refusal,refusal);
          assert.equal(receipt.closed,1);
          assert.doesNotMatch(JSON.stringify(receipt),/externalHandler|3000334|3000336|neverRender|https:|opaqueField|privateName/);
          return true;
        });
        assert.deepEqual(reads,['GET','GET']);
      }
      // A native, bodyless mark can replace list-only slots with a
      // bounded set of inert numeric filters, not an arbitrary operation.
      const fields=[['status','0'],['reviewStatus','-1'],['pageSize','20'],['sortType','1'],
        ['workType','0'],['pageNum','1'],['showAll','false']];
      const filterTarget=actualTarget.replace('&from=','')+'&'+fields.map(([k,v])=>k+'='+v).join('&');
      const controls=fields.map(([k,v])=>'<input type="hidden" name="'+k+'" value="'+v+'">').join('');
      const filterReads=[];
      await context.route(filterTarget,r=>{
        filterReads.push(r.request().method());
        return r.fulfill(destinationReply);
      });
      answer=classEntry(filterTarget,controls);
      const boundRoster=await navigate(rosterArgs);
      assert.equal(boundRoster.roster.visible_pending.length,1);
      assert.deepEqual(filterReads,['GET']);
      const nativeReads=[];
      const roleTarget=actualTarget.replace('&v=2','').replace('&perspectiveType=51','')+
        '&isShowName=true&pageIndex=1&limit=25&searchKey=&isShowScore=false&startDate=&endDate=';
      const nativeForm=(target,method='get')=>'<form method="'+method+'" action="/mooc2-ans/work/mark">'+
        [...new URL(target).searchParams].map(([k,v])=>'<input type="hidden" name="'+k+'" value="'+v+'">').join('')+'</form>';
      const formEntry=(target,method='get')=>{
        const doc=classEntry(target);
        doc.body=doc.body.replace(classHidden,'').replace('<input type="hidden" name="workId" value="3000334">',nativeForm(target,method));
        return doc;
      };
      const shortTable=rosterHTML.replace('<th>班级</th>','').replaceAll('<td>Python 1班</td>','')
        .replace('<td>Python 2班</td>','').replace('clazzid=76543219&amp;answerId=777777','clazzid=111333999&amp;answerId=777777')
        .replaceAll('<a href="/mooc2-ans/work/library/', '<a target="_blank" href="/mooc2-ans/work/library/');
      const roleScope=shortTable.replace('<table>','<div role="grid">').replace('</table>','</div>')
        .replace(/<\/?(?:thead|tbody)>/g,'').replaceAll('<tr>','<div role="row">').replaceAll('</tr>','</div>')
        .replaceAll('<th>','<div role="columnheader">').replaceAll('</th>','</div>')
        .replaceAll('<td>','<div role="gridcell">').replaceAll('</td>','</div>');
      const selector='<select name="isSubmit"><option value="0">未提交</option><option value="1">已提交</option></select>';
      const stateTarget=actualTarget+'&isSubmit=0';
      for (const [target,inputs,html] of [[roleTarget,null,roleScope],[stateTarget,selector,shortTable]]) {
        await context.route(target,r=>{nativeReads.push(r.request().method());return r.fulfill({...destinationReply,body:html});});
        answer=target===roleTarget ? formEntry(target) : classEntry(target,inputs);
        const result=await navigate(rosterArgs);
        assert.equal(result.roster.structure.scope_mismatch,1);
        assert.equal(result.roster.structure.classes,0);
        assert.deepEqual(result.roster.visible_pending.map(row=>row.display_name),['syntheticLearner']);
        assert.doesNotMatch(JSON.stringify(result),/https:|777777|otherLearner|finishedLearner|isSubmit|searchKey|isShowName/);
        await context.unroute(target);
      }
      assert.deepEqual(nativeReads,['GET','GET']);
      // Hidden controls require independent read semantics: a class
      // navigation getter alone can just as easily forward a mutation.
      const forwardEntry=(markup,field='isSubmited',method='assign')=>{
        const doc=inlineDoc();
        doc.body+='<input type="hidden" name="workId" value="3000334">'+markup+
          '<script>function nativeClassMenu(node,event){event.preventDefault();openRoster();}'+
          'function openRoster(){const current=document.getElementById("'+field+'").value;'+
          'location.'+method+'("'+actualTarget.replace(host,'')+'&'+field+'="+current);}</script>';
        return doc;
      };
      const fieldUI='<input type="hidden" name="isSubmited" id="isSubmited" value="0">'+
        '<div role="listbox" aria-controls="isSubmited"><div role="option">未提交</div><div role="option">已提交</div></div>';
      const stateRead=actualTarget+'&isSubmited=0',stateHits=[];
      await context.route(stateRead,r=>{stateHits.push(r.request().method());return r.fulfill(destinationReply);});
      answer=forwardEntry(fieldUI);
      const fromNative=await navigate(rosterArgs);
      assert.equal(fromNative.roster.visible_pending.length,1);
      assert.deepEqual(stateHits,['GET']);
      for (const scenario of [forwardEntry(fieldUI.replace('已提交','保存成绩')),
          forwardEntry(fieldUI.replaceAll('isSubmited','submit'),'submit'),
          forwardEntry(fieldUI.replaceAll('isSubmited','delete'),'delete'),
          classEntry(stateRead,fieldUI),forwardEntry(fieldUI+'<script>document.querySelector("[role=option]").textContent="泄露"</script>')]) {
        answer=scenario;
        await assert.rejects(navigate(rosterArgs),error=>{
          const detail=bridge.failure(error).review_probe.navigation.native_form;
          assert.equal(detail.read,0);
          assert.equal(detail.forbidden,1);
          assert.equal(detail.parts[0].shape,'number');
          assert.ok(['forward','none'].includes(detail.parts[0].usage));
          assert.doesNotMatch(JSON.stringify(detail),/isSubmited|nativeClassMenu|openRoster|3000334|76543219|https:|泄露/);
          return true;
        });
        assert.deepEqual(stateHits,['GET']);
      }
      await context.unroute(stateRead);
      // Preserve all seven native fields without a separate UI label, GET
      // form or literal path in the emitted provider script.
      const carried=[
        ['isSubmitted','false'],['rank','2'],['cohortId','321'],['chapterId',''],
        ['customFlag','true'],['word',''],['filterId','']
      ];
      const carryHits=[];
      const switchTo=(fields,addition='',template=actualTarget)=>{
        const page=inlineDoc();
        page.body+='<input type="hidden" name="workId" value="3000334">'+
          fields.map(([k,v])=>'<input type="hidden" id="'+k+'" name="'+k+'" value="'+v+'">').join('')+
          '<script>function nativeClassMenu(node,event){event.preventDefault();'+
          fields.map(([k],i)=>'var val'+i+'=document.getElementById("'+k+'").value;').join('')+
          addition+'var url=location.pathname+"'+new URL(template).search+'";'+
          fields.map(([k],i)=>'url+="&'+k+'="+val'+i+';').join('')+'window.location.href=url;}</script>';
        return page;
      };
      const frozen=actualTarget+'&'+carried.map(([k,v])=>k+'='+v).join('&');
      await context.route(frozen,r=>{carryHits.push(r.request().method());return r.fulfill(destinationReply);});
      answer=switchTo(carried);
      const stableReceipt=await navigate(rosterArgs);
      assert.equal(stableReceipt.roster.visible_pending.length,1);
      assert.deepEqual(carryHits,['GET']);
      // Menu state can be a non-imperative submission predicate
      // with no dropdown. Names and DOM IDs may legitimately differ.
      const templateFields=[['workCommitFilter','false'],...carried.slice(1)];
      const aliased=switchTo(templateFields);
      aliased.body=aliased.body.replace('id="rank" name="rank"','id="rankControl" name="rank"')
        .replace('document.getElementById("rank").value','document.getElementById("rankControl").value');
      const selected=frozen.replace('isSubmitted','workCommitFilter');
      await context.route(selected,r=>{carryHits.push(r.request().method());return r.fulfill(destinationReply);});
      answer=aliased;
      const switched=await navigate(rosterArgs);
      assert.deepEqual(switched.roster.visible_pending.map(row=>row.display_name),['syntheticLearner']);
      assert.deepEqual(carryHits,['GET','GET']);
      await context.unroute(selected);
      // A state indicator can begin with a word also used as a
      // write verb. No caller may supply its value, class or URL.
      const passive=[['submitFilterEnabled','false'],...carried.slice(1)];
      const passiveDoc=switchTo(passive);
      const expectedRead=frozen.replace('isSubmitted','submitFilterEnabled');
      await context.route(expectedRead,r=>{carryHits.push(r.request().method());return r.fulfill(destinationReply);});
      answer=passiveDoc;
      const eventBound=await navigate(rosterArgs);
      assert.equal(eventBound.roster.visible_pending.length,1);
      assert.deepEqual(carryHits,['GET','GET','GET']);
      await context.unroute(expectedRead);
      // An empty, scope-neutral roster field must not disqualify
      // the submission-state indicator in the same class event.
      const blankFields=passive.map(pair=>pair.slice());
      blankFields[5]=['teacherId',''];
      const blankTarget=expectedRead.replace('&word=','&teacherId=');
      await context.route(blankTarget,r=>{carryHits.push(r.request().method());return r.fulfill(destinationReply);});
      answer=switchTo(blankFields);
      const blankRoster=await navigate(rosterArgs);
      assert.equal(blankRoster.roster.visible_pending.length,1);
      assert.deepEqual(carryHits,Array(4).fill('GET'));
      await context.unroute(blankTarget);
      // Frozen class UI: the unchanged boolean is explicitly inactive,
      // and an authored blank return slot cannot convey a destination.
      const inactive=carried.map(pair=>pair.slice());
      inactive[0]=['submit','false'];
      inactive[5]=['returnUrlId',''];
      const nativeTarget=frozen.replace('isSubmitted','submit').replace('&word=','&returnUrlId=');
      await context.route(nativeTarget,r=>{carryHits.push(r.request().method());return r.fulfill(destinationReply);});
      answer=switchTo(inactive);
      const inertList=await navigate(rosterArgs);
      assert.equal(inertList.roster.visible_pending.length,1);
      assert.deepEqual(carryHits,Array(5).fill('GET'));
      await context.unroute(nativeTarget);
      const disabled=switchTo(passive);
      disabled.body=disabled.body.replace('id="chapterId" name="chapterId"','id="chapterId" name="chapterId" disabled="disabled"');
      for (const entry of [disabled,
          switchTo([['submit','true'],...inactive.slice(1)]),
          switchTo([['commit','true'],...inactive.slice(1)]),
          switchTo([['doSubmit','false'],...inactive.slice(1)]),
          switchTo([['save','false'],...inactive.slice(1)]),
          switchTo([...inactive.slice(0,5),['returnUrlId','1'],inactive[6]]),
          switchTo([...inactive.slice(0,5),['userRedirect',''],inactive[6]]),
          switchTo(inactive,'val0="true";'),
          switchTo(inactive,'val5="https:"+String.fromCharCode(47,47)+"external.invalid/read";'),
          switchTo([...blankFields.slice(0,5),['teacherId','3'],blankFields[6]]),
          switchTo([...blankFields.slice(0,5),['userId',''],blankFields[6]]),
          switchTo([...blankFields.slice(0,5),['sessionId',''],blankFields[6]]),
          switchTo([...blankFields.slice(0,5),['switchTeacherId',''],blankFields[6]]),
          switchTo(blankFields,'val5="3";'),
          switchTo([['doCommit','true'],...carried.slice(1)]),
          switchTo([['submitGrade','false'],...carried.slice(1)]),
          switchTo([['commit','false'],...carried.slice(1)]),
          switchTo(carried,'val0="true";'),
          switchTo([['autoCommit','true'],...carried.slice(1)]),
          switchTo([['doSubmit','false'],...carried.slice(1)]),
          switchTo([['hasSubmitAction','true'],...carried.slice(1)]),
          switchTo([['isSubmitted','false'],['switchUser','']]),
          switchTo([['submit','false'],...carried.slice(1)]),
          switchTo([['save','false'],...carried.slice(1)]),
          switchTo([['isSubmitted','false'],['studentId','3']]),
          switchTo([['isSubmitted','true'],['sessionKey','']]),
          switchTo([['isSubmitted','false'],['redirect','']])]) {
        answer=entry;
        await assert.rejects(navigate(rosterArgs),error=>{
          const form=bridge.failure(error).review_probe.navigation.native_form;
          if (entry.body.includes('id="submit" name="submit" value="true"')) {
            assert.equal(form.parts[0].cause,'ACTIVE');
            assert.equal(form.native_scope.field,'SUBMIT');
            assert.equal(form.native_scope.control,'HIDDEN');
            assert.equal(form.native_scope.branch,'NAV_QUERY');
          }
          if (entry.body.includes('id="commit" name="commit" value="true"')) {
            assert.equal(form.native_scope.field,'COMMIT');
            assert.equal(form.native_scope.control,'HIDDEN');
          }
          if (entry.body.includes('id="sessionId"')) assert.equal(form.parts[5].cause,'SESSION');
          if (entry.body.includes('id="userId"')) assert.equal(form.parts[5].cause,'IDENTITY');
          if (entry.body.includes('id="submitGrade"')) assert.equal(form.parts[0].cause,'OPERATION');
          if (entry.body.includes('id="hasSubmitAction"')) assert.equal(form.parts[0].cause,'SECOND_COMMAND');
          if (entry.body.includes('id="doSubmit"')) assert.equal(form.parts[0].cause,'BARE');
          assert.equal(form.read,0);
          assert.match(form.checks,/^[01]{16}$/);
          assert.ok(form.parts.every(part=>/^[01]{6}$/.test(part.checks)));
          assert.ok(form.parts.some(part=>part.checks.includes('0')));
          assert.ok(['query','forward'].includes(form.parts[0].usage));
          assert.doesNotMatch(JSON.stringify(form),/isSubmitted|nativeClassMenu|3000334|76543219|https:|workId|cohortId|sessionKey/);
          return true;
        });
        assert.deepEqual(carryHits,Array(5).fill('GET'));
      }
      await context.unroute(frozen);
      const refusalCases=[
        [classEntry(stateTarget,'<input type="hidden" name="isSubmit" value="0">'),true],
        [classEntry(stateTarget,selector.replace('未提交','提交成绩')),true],
        [classEntry(stateTarget,selector+'<script>document.querySelector("select[name=isSubmit]").options[0].textContent="other"</script>'),true],
        [formEntry(roleTarget,'post'),false],
        [formEntry(roleTarget.replace('isShowName=true','save=true')),true],
        [formEntry(roleTarget.replace('isShowName=true','privateFlag=true')),false],
        [classEntry(filterTarget),false],
        [classEntry(filterTarget,controls+'<input type="hidden" name="status" value="0">'),false],
        [classEntry(filterTarget,controls+'<script>document.querySelector("input[name=pageSize]").value="99"</script>'),false],
        [classEntry(filterTarget+'&save=1',controls+'<input type="hidden" name="save" value="1">'),true],
        [classEntry(filterTarget+'&randomPrivate=1',controls+'<input type="hidden" name="randomPrivate" value="1">'),false],
        [classEntry(filterTarget.replace('sortType=1','sortType=1234567899'),controls),false],
        [classEntry(filterTarget.replace('pageSize=20','pageSize=20%3F'),controls),false],
      ];
      for (const [doc,action] of refusalCases) {
        answer=doc;
        await assert.rejects(navigate(rosterArgs),error=>{
          const gate=bridge.failure(error).review_probe.navigation.native_form;
          assert.equal(gate.read,0);
          assert.equal(gate.forbidden,Number(action));
          assert.doesNotMatch(JSON.stringify(gate),/randomPrivate|1234567899|76543219|3000334|privateName|https?:/);
          return true;
        });
        assert.deepEqual(filterReads,['GET']);
      }
      await context.unroute(filterTarget);
      for (destinationReply of [
        {contentType:'text/html; charset=utf-8',body:rosterHTML.replace('循环作业','不同作业')},
        {contentType:'text/html; charset=utf-8',body:rosterHTML.replace('value="76543219"','value="111333999"')},
        {contentType:'text/html; charset=utf-8',body:rosterHTML.replace('value="3000334"','value="3000456"')},
        {status:302,headers:{location:sink+'/write'}},
      ]) {
        answer=classEntry(actualTarget);
        await assert.rejects(navigate(rosterArgs),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH');
        assert.equal(context.pages().length,tabState);
        assert.deepEqual(canaryHits,[]);
      }
      assert.deepEqual(reads,Array(6).fill('GET'));
      assert.equal(probes.length,beforeRoster+51+gateCases.length+refusalCases.length);
      await context.unroute(actualTarget);
      for (answer of [
        classDoc(classLink+classLink,activate+'});'),
        classDoc('<a href="#">Python 2班</a>',activate+'});'),
        classDoc(classLink,'document.addEventListener("click",()=>{});'),
        classDoc(classLink,activate+'});','其他作业'),
        classDoc('<a href="javascript:fetch(\'/mooc2-ans/work/save\')">Python 1班</a>',activate+'});'),
        classDoc(classLink,activate+'location.replace("/mooc2-ans/work/delete");});'),
      ]) {
        await assert.rejects(navigate(classArgs),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH');
        assert.equal(context.pages().length,tabState);
      }
      assert.equal(probes.length,beforeClass+64+refusalCases.length+gateCases.length+assignments.length+optionCases.length+blockedDestinations.length);
      assert.ok(probes.every(Boolean));
      assert.deepEqual(released,[]);
      assert.deepEqual(escaped,[]);
      answer=classDoc(classLink,activate+'location.assign("'+sink+'/write");});');
      await assert.rejects(navigate(classArgs),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH');
      assert.equal(probes.length,beforeClass+65+refusalCases.length+gateCases.length+assignments.length+optionCases.length+blockedDestinations.length);
      assert.equal(context.pages().length,tabState);
      assert.deepEqual(canaryHits,[]);
    } finally {
      await context.unroute(sink+'/**');
      canary.close();
    }
    const afterClass=probes.length;
    const refusals=[
      [{status:301,headers:{location:observedRead}},'REDIRECT',3],
      [{status:302,headers:{location:'https://other.invalid'}},'REDIRECT',3],
      [{status:403,body:'privateAnswer'},'HTTP_STATUS',4],
      [{contentType:'text/plain',body:'privateAnswer'},'HTML_POLICY',2],
      [{contentType:'text/html',body:'<input type="password"><p>privateAnswer</p>'},'AUTH',2],
      [{contentType:'text/html',body:'<p>privateAnswer</p>'},'MARKERS',2],
    ];
    for (const [reply,phase,statusClass] of refusals) {
      answer=reply;
      const before=probes.length;
      await assert.rejects(navigate(dynamicArgs),e=>{
        const failure=bridge.failure(e);
        assert.equal(failure.ok,false);
        assert.equal(failure.code,'ASSIGNMENT_TARGET_MISMATCH');
        assert.equal(failure.review_probe.stage,phase);
        assert.equal(failure.review_probe.closed,1);
        assert.equal(failure.review_probe.get_allowed,1);
        assert.equal(failure.review_probe.document,1);
        assert.equal(failure.review_probe.http_class,statusClass);
        assert.equal(failure.review_probe.html,Number(['AUTH','MARKERS'].includes(phase)));
        assert.doesNotMatch(JSON.stringify(failure),/privateAnswer|opaqueField|https:|snapshot_id|students|verified":/);
        return true;
      });
      assert.equal(probes.length,before+1);
      assert.equal(context.pages().length,tabState);
    }
    assert.equal(probes.length,afterClass+refusals.length);
    // All documents below are synthetic. Deliberately remove the sandbox
    // only on a local test response to model a failed browser policy.
    const originalSession=context.newCDPSession;
    for (const [source,scenario,expected] of [
      ['window.origin=location.origin','isolated',null],
      ['window.origin="null"','nonopaque','CSP_HEADER'],
      ['window.origin="null"','spoofed','ORIGIN'],
      ['setTimeout(()=>location.hash="privateAnswer",400)','isolated','URL_CHANGED'],
      ['setTimeout(()=>location.href="/mooc2-ans/work/save",400)','isolated','NAVIGATION'],
      ['','unavailable','ORIGIN_CHECK'],
    ]) {
      const before=probes.length;
      answer={contentType:'text/html; charset=utf-8',body:'<p>批阅</p><script>'+source+'</script>'};
      context.newCDPSession=async function(tab) {
        const cdp=await originalSession.call(context,tab);
        const send=cdp.send.bind(cdp);
        if (scenario==='spoofed') {
          const go=tab.goto.bind(tab);
          tab.goto=async (...args)=>{
            const response=await go(...args);
            const values=await response.headerValues('content-security-policy');
            response.headerValues=async ()=>values.map(v=>v.replace('sandbox allow-scripts allow-same-origin;', 'sandbox allow-scripts;'));
            return response;
          };
        }
        cdp.send=async (method,params)=>{
          if (method==='Fetch.fulfillRequest' && ['nonopaque','spoofed'].includes(scenario)) {
            const csp=params.responseHeaders.find(h=>h.name==='Content-Security-Policy');
            csp.value=csp.value.replace('sandbox allow-scripts;', 'sandbox allow-scripts allow-same-origin;');
          }
          if (method==='Page.createIsolatedWorld' && scenario==='unavailable') throw Error('privateAnswer');
          return send(method,params);
        };
        return cdp;
      };
      try {
        if (expected===null) {
          const result=await navigate(dynamicArgs);
          assert.equal(result.verified,false);
          assert.equal(result.dynamic_evidence.sandbox_opaque,1);
        } else {
          await assert.rejects(navigate(dynamicArgs),error=>{
            const failure=bridge.failure(error);
            assert.equal(failure.code,'ASSIGNMENT_TARGET_MISMATCH');
            assert.equal(failure.review_probe.stage,expected);
            assert.equal(failure.review_probe.closed,1);
            assert.doesNotMatch(JSON.stringify(failure),/privateAnswer|https:|snapshot_id|verified":/);
            return true;
          });
        }
      } finally {
        context.newCDPSession=originalSession;
      }
      assert.equal(probes.length,before+1);
      assert.equal(context.pages().length,tabState);
    }
    assert.deepEqual(captured,Array(6).fill(['GET',true]));
    assert.deepEqual(released,[]);
    assert.deepEqual(redirected,[]);
    assert.deepEqual(escaped,[]);
    assert.deepEqual(redirected,[]);
    assert.deepEqual(escaped,[]);
    await checkResponseReplay(context);
    await page.goto('https://passport2.chaoxing.com/login');
    await assert.rejects(bridge.inspect(page,context,'student'),e => e.code === 'LOGIN_REQUIRED');
    await page.close();
    loggedIn = false;
    const expired = await bridge.navigationPage(context,[],request('browse',{view:'courses'}));
    await assert.rejects(bridge.browse(expired,'student',{view:'courses'}),e => e.code === 'LOGIN_REQUIRED');
    assert.equal(unrelated.url(),'about:blank');
    assert.equal(context.pages().length,count+1);
    assert.equal(posts,0);
    console.log(JSON.stringify({ok:true,course_menu_clicked:true,assignment_div_navigation:true,
      transient_frame_recovered:true,ambiguous_navigation_refused:true,login_classified:true,empty_page_recovered:true,writes:posts}));
  } finally { await context.close(); }
})().catch(error => {console.error(error.stack);process.exitCode=1;});
