'use strict';
// All domains intercepted locally. Fake values are never sent to a provider.
const {chromium}=require(process.argv[2]);
const {localLoginAssist,localIdentityGate}=require('../../services/chaoxing-browser/bridge.cjs');
const assert=require('node:assert/strict');
const portal='https://passport2.chaoxing.com/login';
const proof=['synthetic@example.invalid','NoRealLoginValue'];
const form='<form action=""><input id="phone" type="text" maxlength="30"><input id="pwd" type="password" maxlength="20">'+
  '<button type="button" id="loginBtn" onclick="hasAgreePolicy(loginByPhoneAndPwd)&amp;&amp;loginByPhoneAndPwd();">Login</button>'+
  '<p id="passportAgreement"><span class="checkBox checkedBox" style="display:block;width:16px;height:16px">✔</span></p></form>'+
  '<div id="captcha" style="display:none"></div>'+
  '<script>window.hits=0;function hasAgreePolicy(){return document.querySelector(".checkBox").classList.contains("checkedBox");}'+
  'function loginByPhoneAndPwd(){window.hits++;window.complete=!!document.querySelector("#phone").value&&!!document.querySelector("#pwd").value;}</script>';
async function offline(browser,mode){
  const ctx=await browser.newContext({serviceWorkers:'block'}),calls=[];
  try{
    const page=await ctx.newPage();
    let doc=mode==='captcha'?form.replace('display:none','display:block;width:90px;height:45px'):
      mode==='extra'?form+'<input id="pwd" type="password">':
      mode==='challenge'?form+'<input type="text" required>':
      ['consent','consent-focus'].includes(mode)?form.replace('checkBox checkedBox','checkBox'):
      mode==='provider-throws'?form.replace('window.hits++;','window.hits++;throw Error("synthetic refusal");'):
      mode==='prior-key'?form.replace('type="password"','type="password" value="existing"'):
      mode==='foreign-action'?form.replace('action=""','action="https://foreign.invalid/"'):
      mode==='prefilled'?form.replace('type="text"','type="text" value="existing"'):
      mode==='handler'?form.replace('onclick="hasAgreePolicy','onclick="otherRule'):
      mode==='hidden'?form.replace('id="pwd"','id="pwd" hidden'):
      mode==='frame'?form+'<iframe srcdoc="local"></iframe>':form;
    await ctx.route('**/*',route=>{
      calls.push(route.request().method());
      const u=route.request().url();
      if(u==='https://passport2.chaoxing.com/entry')return route.fulfill({status:302,headers:{Location:portal}});
      if([portal,'https://passport2.chaoxing.com.invalid/login',portal+'?unsafe=1'].includes(u))
        return route.fulfill({status:200,contentType:'text/html; charset=utf-8',body:doc});
      return route.abort();
    });
    const target=mode==='spoof'?'https://passport2.chaoxing.com.invalid/login':
      mode==='query'?portal+'?unsafe=1':portal;
    const loaded=await page.goto(target,{waitUntil:'load'});
    const response=mode!=='redirect'?loaded:{url:()=>portal,status:()=>200,fromServiceWorker:()=>false,
      request:()=>({method:()=>'GET',postData:()=>null,redirectedFrom:()=>({}),frame:()=>page.mainFrame()})};
    let adjacent;
    if(['stale','other-login','other-challenge'].includes(mode)){
      adjacent=await ctx.newPage();
      await adjacent.route('**/*',route=>route.fulfill({status:200,contentType:'text/html',
        body:mode==='stale'?'<main>synthetic expired course</main>':'<input type=password>'}));
      await adjacent.goto(mode==='other-login'?portal:'https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/tch');
      await page.bringToFront();
    }
    if(mode==='identity')await ctx.addCookies([{name:'_uid',value:'50123',url:'https://passport2.chaoxing.com/'}]);
    let credentialCalls=0,preflights=0;
    const attach=ctx.newCDPSession.bind(ctx);
    ctx.newCDPSession=async tab=>{
      const session=await attach(tab),send=session.send.bind(session);
      session.send=async(method,payload)=>{
        if(method==='Runtime.callFunctionOn'){
          const entering=payload.arguments.length===2;
          if(entering)credentialCalls++;else preflights++;
          if(mode==='consent-focus' && preflights===2 && !entering)
            await page.locator('#passportAgreement .checkBox').click();
          const active=!['never-focus','race-dispatch','loses-focus'].includes(mode) &&
              (mode!=='consent-focus' || preflights>1) && (mode!=='later-focus' || preflights>1);
          const focus=(mode==='race-dispatch' && !entering) || (mode==='loses-focus' && preflights<2) || active;
          if(mode==='still-loading'){
            await send('Runtime.evaluate',{contextId:payload.executionContextId,expression:"Object.defineProperty(document,'readyState',{get(){return 'loading'},configurable:true})"});
          }
          // Controlled, isolated test-world visibility. No actual window
          // focus or physical input is changed by this test.
          await send('Runtime.evaluate',{contextId:payload.executionContextId,expression:
            "Object.defineProperty(document,'hasFocus',{configurable:true,value:()=>"+String(focus)+"})"});
          if(mode==='exception'&&entering)throw new Error('Redacted simulated CDP failure');
        }
        return send(method,payload);
      };
      return session;
    };
    const allowedModes=['normal','stale','consent-focus','later-focus'];
    const success=allowedModes.includes(mode);
    if(mode==='consent-focus')await page.evaluate(()=>{
      document.querySelector('#passportAgreement .checkBox').addEventListener('click',event=>{
        if(event.isTrusted)event.currentTarget.classList.add('checkedBox');
      },{once:true});
    });
    const outcome=await localLoginAssist(ctx,page,response,proof,mode!=='other-tab',['consent-focus','later-focus'].includes(mode)?1400:0);
    assert.equal(credentialCalls,Number(success || ['race-dispatch','provider-throws','exception'].includes(mode)));
    if(mode==='never-focus'||mode==='loses-focus')assert.equal(outcome,'FOCUS_REQUIRED');
    if(['race-dispatch','exception'].includes(mode))assert.equal(outcome,'MANUAL');
    // A synchronous exception in the provider world can be swallowed by
    // DOM dispatch. Either outcome is post-secret and must stay locked.
    if(mode==='provider-throws')assert.ok(['MANUAL','OFFICIAL_ACTION'].includes(outcome));
    if(['consent-focus','later-focus'].includes(mode))assert.ok(preflights>=3);
    if(adjacent){assert.equal(adjacent.isClosed(),false);assert.equal(await adjacent.locator('input').count(),mode==='stale'?0:1);}
    const status=await page.evaluate(()=>({hits:window.hits,complete:!!window.complete,blank:[...document.querySelectorAll('input')].every(e=>!e.value||e.value==='existing')}));
    assert.equal(status.hits,success||mode==='provider-throws'?1:0);
    assert.equal(status.complete,success);
    assert.equal(status.blank,true);
    if(mode!=='provider-throws')assert.equal(outcome==='OFFICIAL_ACTION',success);
    assert.ok(!proof.some(v=>outcome.includes(v)));
    assert.equal(calls.length,1);
    assert.ok(calls.every(x=>x==='GET'));
  }finally{await ctx.close();}
}
(async()=>{
  const browser=await chromium.launch({executablePath:process.argv[3],headless:true,
    args:['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND']});
  try{
    const shadow=localIdentityGate({login_state:'session_present',authenticated_page_ready:false},true);
    assert.equal(shadow.local_assistance,'IDENTITY_UNCONFIRMED');assert.equal(shadow.login_state,'login_required');
    assert.equal(localIdentityGate({login_state:'session_present',authenticated_page_ready:true,human_input_required:false},true).login_state,'session_present');
    assert.equal(localIdentityGate({login_state:'login_required',authenticated_page_ready:false},false),null);
    assert.equal(localIdentityGate({login_state:'session_present',authenticated_page_ready:true,account_identity_conflict:true},true).login_state,'login_required');
    const modes=['normal','other-tab','never-focus','later-focus','consent-focus','loses-focus','race-dispatch','still-loading','prior-key','provider-throws','exception','stale','other-login','other-challenge','consent','challenge','captcha','extra','spoof','redirect','query','identity','foreign-action','handler','prefilled','frame'];
    for(const name of modes)await offline(browser,name).catch(()=>{throw Error('offline classification '+name);});
    console.log(JSON.stringify({cases:modes.length,provider_clicks:5,secrets_returned:false}));
  }finally{await browser.close();}
})().catch(e=>{console.error(/^offline classification [a-z-]+$/.test(e.message)?e.message:'offline error');process.exitCode=1;});
