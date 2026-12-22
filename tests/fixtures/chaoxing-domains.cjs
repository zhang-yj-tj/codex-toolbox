'use strict';
// Two official site families, with browser requests intercepted in a temporary profile.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {spawn}=require('node:child_process');
const {chromium}=require(process.argv[2]);
const bridge=require('../../services/chaoxing-browser/bridge.cjs');
const readers=require('../../services/chaoxing-browser/readers.cjs');
(async()=>{
  const context=await chromium.launchPersistentContext(process.argv[4],{executablePath:process.argv[3],headless:true,
    args:['--remote-debugging-port=0','--remote-debugging-address=127.0.0.1']});
  let writes=0;
  const requests=[];
  try {
    await context.route('**/*',route=>{
      const request=route.request(), url=new URL(request.url());
      requests.push(url.hostname);if(request.method()!=='GET')writes++;
      const family=readers.platformFamily(url.hostname);
      if(!family)return route.fulfill({status:403,body:'Outside official scope'});
      if(url.pathname==='/files/fixture.txt')return route.fulfill({contentType:'text/plain',body:'domain resource'});
      const courseHost=family==='xuexitong.com'?'school.mooc1.'+family:'mooc1.'+family;
      const html=url.hostname.split('.').includes('passport2')?'<input type="password"><p>登录</p>':
        url.pathname==='/base'?`<a href="https://${courseHost}/visit/stucoursemiddle?courseid=fixture">Fixture course</a>`:
        url.pathname==='/visit/stucoursemiddle'?'<h2>Fixture course</h2><a href="/mooc2/work/list">作业</a>':
        url.pathname==='/mooc2/work/list'?'<h2>作业名称</h2><p>Fixture assignment</p><a href="/files/fixture.txt" download>fixture.txt</a>':'<p>Unsupported fixture route</p>';
      return route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><body>'+html});
    });
    const port=fs.readFileSync(process.argv[4]+'/DevToolsActivePort','utf8').split(/\r?\n/)[0];
    const child=async(operation,args={},role='student')=>new Promise((resolve,reject)=>{
      const p=spawn(process.execPath,[require.resolve('../../services/chaoxing-browser/bridge.cjs'),process.argv[2]],{stdio:['pipe','pipe','pipe'],windowsHide:true});
      let out='';p.stdout.on('data',v=>out+=v);p.on('error',reject);p.on('close',()=>{try{resolve(JSON.parse(out));}catch{reject(new Error('Invalid bridge response'));}});
      p.stdin.end(JSON.stringify({endpoint:'http://127.0.0.1:'+port,role,operation,args,browser_mode:'background'}));
    });
    const read=async(...args)=>{const result=await child(...args);assert.equal(result.ok,true,result.code);return result.result;};
    const baseIdentity=[{name:'_uid',domain:'.xuexitong.com',value:'fixture-a'}];
    const baseFingerprint=readers.accountIdentity(baseIdentity,'xuexitong.com').session;
    assert.equal(readers.accountIdentity([...baseIdentity,{name:'UID',domain:'school.xuexitong.com',value:'fixture-b',partitionKey:'https://chaoxing.com'}],
      'xuexitong.com').session,baseFingerprint);
    assert.equal(readers.accountIdentity([...baseIdentity,{name:'UID',domain:'school.xuexitong.com',value:'fixture-b',partitionKey:'https://xuexitong.com'}],
      'xuexitong.com').conflict,true);
    await read('restore_session',{session:{cookies:[],tabs:[]}});
    assert.equal(requests.at(-1),'i.chaoxing.com');
    assert.equal((await read('account_status')).login_state,'login_required');
    for(const family of ['chaoxing.com','xuexitong.com']) {
      for(const page of context.pages())if(page.url()!=='about:blank')await page.close();
      await context.clearCookies();
      const other=family==='chaoxing.com'?'xuexitong.com':'chaoxing.com';
      await context.addCookies([
        {name:'_uid',value:'synthetic-account',domain:'.'+family,path:'/',secure:true},
        {name:'other-platform-marker',value:'fixture',domain:'.'+other,path:'/',secure:true},
        {name:'_uid',value:'unrelated-fixture',domain:'.fixture.invalid',path:'/',secure:true}
      ]);
      let status=await read('account_status');assert.equal(status.page_recovery_required,true);assert.equal(status.authenticated_page_ready,false);
      status=await read('verify_authentication');assert.equal(status.authenticated_page_ready,true);
      assert.equal(requests.at(-1),'i.'+family);
      const student=await read('browse',{view:'courses'});
      assert.equal(new URL(student.url).hostname,'i.'+family);
      const teacher=await read('browse',{view:'courses',page_id:student.page_id},'teacher');
      assert.equal(student.session,teacher.session);
      const nativeCourse=student.frames.flatMap(frame=>frame.links).find(link=>link.label==='Fixture course');
      assert.equal(new URL(nativeCourse.url).hostname,family==='xuexitong.com'?'school.mooc1.'+family:'mooc1.'+family);
      const assignment=await read('browse',{url:nativeCourse.url,view:'assignments',page_id:student.page_id});
      assert.ok(assignment.frames.some(frame=>frame.text.includes('Fixture assignment')));
      const file=assignment.resources.find(resource=>resource.kind==='file');assert.ok(file);
      assert.equal((await read('read_resource',{page_id:assignment.page_id,resource_id:file.resource_id})).text,'domain resource');
      // Subdomain-scoped UID aliases and ordinary host tokens are distribution
      // details of one root account. A different root is a separate identity.
      await context.addCookies([
        {name:'UID',value:'synthetic-account',domain:'school.mooc1.'+family,path:'/',secure:true},
        {name:'_UiD',value:'synthetic-account',domain:'passport2.'+family,path:'/',secure:true},
        {name:'ordinary-token',value:'rotated-token',domain:'i.'+family,path:'/',secure:true},
        {name:'_uid',value:'synthetic-account',domain:'.'+other,path:'/',secure:true}
      ]);
      const same=await read('inspect',{page_id:assignment.page_id});
      assert.equal(same.session,assignment.session);
      assert.equal(same.fingerprint,assignment.fingerprint);
      assert.equal(same.resources.find(resource=>resource.kind==='file').resource_id,file.resource_id);
      assert.equal((await read('read_resource',{page_id:assignment.page_id,resource_id:file.resource_id})).text,'domain resource');
      const alternate=await context.newPage();await alternate.goto('https://i.'+other+'/base?t=course');
      const altSnapshot=await read('inspect',{page_id:await readers.pageId(alternate)});
      assert.notEqual(altSnapshot.session,assignment.session);
      const crossRoot=await read('verify',{page_id:altSnapshot.page_id,url:assignment.url,session:assignment.session});
      assert.equal(crossRoot.verified,false);
      await alternate.close();
      await context.addCookies([{name:'_uid',value:'separate-family-account',domain:'.'+other,path:'/',secure:true}]);
      assert.equal((await read('inspect',{page_id:assignment.page_id})).session,assignment.session);
      // A genuine differing UID in the same family is an explicit conflict,
      // not another harmless copy and not a request for automatic login.
      await context.addCookies([{name:'_uid',value:'different-account',domain:'other.mooc1.'+family,path:'/',secure:true}]);
      assert.equal((await child('inspect',{page_id:assignment.page_id})).code,'SESSION_UID_CONFLICT');
      assert.equal((await child('read_resource',{page_id:assignment.page_id,resource_id:file.resource_id})).code,'SESSION_UID_CONFLICT');
      assert.equal((await child('execute',{page_id:assignment.page_id,url:assignment.url,session:assignment.session,fingerprint:assignment.fingerprint})).code,'SESSION_UID_CONFLICT');
      const conflicted=await read('verify',{page_id:assignment.page_id,url:assignment.url,session:assignment.session});
      assert.equal(conflicted.verified,false);assert.match(conflicted.reason,/Conflicting UID/);
      const conflictStatus=await read('account_status');assert.equal(conflictStatus.login_state,'identity_conflict');
      assert.equal(conflictStatus.account_identity_conflict,true);assert.deepEqual(conflictStatus.conflicting_site_families,[family]);
      await context.clearCookies();
      await context.addCookies([{name:'_uid',value:'different-account',domain:'.'+family,path:'/',secure:true}]);
      const changed=await read('inspect',{page_id:assignment.page_id});
      assert.notEqual(changed.session,assignment.session);
      assert.equal((await child('read_resource',{page_id:assignment.page_id,resource_id:file.resource_id})).code,'RESOURCE_NOT_FOUND');
      assert.equal((await read('verify',{page_id:assignment.page_id,url:assignment.url,session:assignment.session})).verified,false);
      await context.clearCookies();
      await context.addCookies([
        {name:'_uid',value:'synthetic-account',domain:'.'+family,path:'/',secure:true},
        {name:'other-platform-marker',value:'fixture',domain:'.'+other,path:'/',secure:true},
        {name:'_uid',value:'unrelated-fixture',domain:'.fixture.invalid',path:'/',secure:true}
      ]);
      const saved=await read('capture_session',{page_id:assignment.page_id});
      assert.ok(saved.cookies.every(cookie=>readers.platformFamily(cookie.domain)));
      assert.equal(saved.cookies.find(cookie=>cookie.name==='_uid').domain,'.'+family);
      assert.equal(saved.cookies.filter(cookie=>cookie.name==='_uid').length,1);
      assert.ok(saved.cookies.some(cookie=>cookie.domain==='.'+other&&cookie.name==='other-platform-marker'));
      for(const page of context.pages())if(page.url()!=='about:blank')await page.close();
      await context.clearCookies();
      await read('restore_session',{session:{cookies:saved.cookies,tabs:[]}});
      const restored=await context.cookies();
      assert.equal(restored.find(cookie=>cookie.name==='_uid').domain,'.'+family);
      assert.equal(restored.filter(cookie=>cookie.name==='_uid').length,1);
      assert.equal((await read('account_status')).authenticated_page_ready,true);
      assert.equal(requests.at(-1),'i.'+family);
      const pages=await read('list_pages');assert.ok(pages.pages.every(page=>new URL(page.url).hostname.endsWith(family)));
    }
    // A stale login tab on the opposite site family cannot stand in for the
    // unique xuexitong UID. The background verification selects the latter.
    const stale=await context.newPage();await stale.goto('https://school.passport2.chaoxing.com/login');
    assert.equal((await read('account_status')).authentication_family_mismatch,true);
    assert.equal((await read('verify_authentication')).authenticated_page_ready,true);
    assert.equal(requests.at(-1),'i.xuexitong.com');
    assert.equal(stale.isClosed(),false);
    for(const page of context.pages())if(page.url()!=='about:blank')await page.close();
    const auth=await read('ensure_authentication_page');assert.equal(auth.authentication_page_ready,true);
    assert.equal(requests.at(-1),'passport2.xuexitong.com');
    for(const page of context.pages())if(page.url()!=='about:blank')await page.close();
    // With UID cookies for two families and no selected page, never choose an
    // account merely by the ordering of cookies or host names.
    await context.addCookies([{name:'_uid',value:'second-fixture-account',domain:'.chaoxing.com',path:'/',secure:true}]);
    const count=context.pages().length;
    assert.equal((await child('verify_authentication')).code,'PAGE_SELECTION_REQUIRED');
    assert.equal((await child('browse',{view:'courses'})).code,'PAGE_SELECTION_REQUIRED');
    assert.equal(context.pages().length,count);
    const bound=await context.newPage();await bound.goto('https://custom.school.xuexitong.com/base?t=course');
    const boundId=await readers.pageId(bound);
    const boundRead=await read('browse',{view:'courses',page_id:boundId});
    assert.equal(new URL(boundRead.url).hostname,'custom.school.xuexitong.com');
    // Build a synthetic userinfo URL through the URL API; no stored credential.
    const userinfoURL=new URL('https://i.xuexitong.com/base');userinfoURL.username='fixture-user';
    for(const url of ['https://evilxuexitong.com/base','https://xuexitong.com.evil/base','https://i.xuexitong.com:444/base',
      'https://a..xuexitong.com/base','https://.xuexitong.com/base',
      userinfoURL.href,'http://i.xuexitong.com/base','https://mooc1.xuexitong.com/work/delete']){
      assert.equal(bridge.readURL(url),false);
      assert.equal((await child('browse',{url})).code,'UNSUPPORTED_URL');
    }
    assert.throws(()=>readers.cdnURL('https://xuexitong.com.evil/files/x'),e=>e.code==='RESOURCE_ORIGIN_UNSUPPORTED');
    assert.equal(readers.cdnURL('https://p.ananas.xuexitong.com/files/x').hostname,'p.ananas.xuexitong.com');
    assert.equal(writes,0);
    console.log(JSON.stringify({ok:true,families:2,roles:2,empty_page_verified:true,original_cookie_domains_preserved:true,course_and_assignment_reads:true,resource_read:true,dual_family_selection_guard:true,legacy_default:true,root_identity_stable:true,uid_conflict_blocked:true,cross_root_verify_rejected:true,writes}));
  } finally {await context.close();}
})().catch(error=>{console.error(error.stack);process.exitCode=1;});
