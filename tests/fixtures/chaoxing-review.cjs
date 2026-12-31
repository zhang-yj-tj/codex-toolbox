'use strict';
// Complete interception: synthetic teacher review, no real school requests.
const assert=require('node:assert/strict');const {chromium}=require(process.argv[2]);
const bridge=require('../../services/chaoxing-browser/bridge.cjs');
(async()=>{
 const context=await chromium.launchPersistentContext(process.argv[4],{executablePath:process.argv[3],headless:true});
 let writes=0,dialogs=0,alterHandler=false,loseIdentity=false,includeSpoofs=true,fixedScore=80,passingScore=60,nativeJS=true,spoofModal=false,rejectWrite=false;
 const saved={alpha:{q1:'0',q2:'0',comment1:'',comment2:'',comment:'',total:'80'},beta:{q1:'0',q2:'0',comment1:'',comment2:'',comment:'',total:'80'}};
 const review='/mooc2-ans/work/library/review-work';
 const html=(student)=>{
  const data=saved[student],reloaded=writes>0;
  const editor=(key,value,total=false)=>`<div class="${total?'workComment':'kark_comment kark_comment_box'}"><span>${total?'作业批语':'题目批语'}</span><div class="kark_comment_text">${value}</div><div style="display:none"><textarea id="${key}" name="${total?'comment':key}">${value}</textarea><div class="edui-editor" data-key="${key}"></div></div></div>`;
  return `<!doctype html><h1>测试课程 作业一 ${loseIdentity?'学生乙':student==='alpha'?'学生甲':'学生乙'}</h1>
   <form id="form1" action="/fixture/review-write"><input id="fullScore" type="hidden" value="100"><input id="passingStandard" type="hidden" value="${passingScore}"><input id="status" type="hidden" value="3">
   ${reloaded?'<label>导航筛选<input id="new-filter" value=""></label>':''}
   <div class="mark_answer_score"><div class="totalScore"><label>客观题评分<input type="text" id="obj_score100" name="obj_score100" readonly value="${fixedScore}"></label>
   <label>第一题评分<input type="text" class="questionScore" id="score101" name="score101" value="${data.q1}" onblur="markScoreItem(this, 7.5);"></label>
   <label>第二题评分<input type="text" class="questionScore" id="score102" name="score102" value="${data.q2}" onblur="markScoreItem(this, 7.5);"></label></div></div>
   ${editor('answer101',data.comment1)}${editor('answer102',data.comment2)}${editor('comment999',data.comment,true)}
   <label>总分<input type="text" id="tmpscore" name="tmpscore" value="${data.total}"></label>
   <a onclick="viewRework()">打回重做</a><a onclick="markAction(0)">提交并进入下一份</a><a onclick="${alterHandler?'markAction(0)':'markAction(1)'}">提交</a>
   ${includeSpoofs?'<a onclick="markAction(2)">提交</a><a onclick="markAction(1);otherAction()">提交</a><a>提交</a><a aria-disabled="true" onclick="markAction(1)">提交</a><div class="mark_item1"><a onclick="markAction(1)">提交</a></div>':''}
   </form><div id="confirmPop2" style="display:none"><p class="checkAnswerTip"></p><a class="confirmHref"></a><a class="cancelHref">取消</a></div><script>
    const student=${JSON.stringify(student)};
    window.UE={instants:{}};
    for(const el of document.querySelectorAll('.edui-editor')){
     const key=el.dataset.key,source=document.getElementById(key);
     window.UE.instants[key]={key,container:el,textarea:source,isReady:1,getContentTxt(){return source.value},setContent(html){const d=document.createElement('div');d.innerHTML=html;this.pending=d.textContent},sync(){source.value=this.pending}};
    }
    function markScoreItem(){document.getElementById('tmpscore').value=String([...document.querySelectorAll('.totalScore input')].reduce((n,e)=>n+Number(e.value||0),0));}
    let nextMode;
    function showNative(tip,label,callback){const root=document.getElementById('confirmPop2');root.style.display='block';root.querySelector('.checkAnswerTip').textContent=tip;const button=root.querySelector('.confirmHref');button.textContent=label;button.setAttribute('onclick',callback);}
    function markAction(mode){nextMode=mode;if(Number(document.getElementById('tmpscore').value)===0){showNative('总分为0，确认要提交批阅结果吗？','提交',${JSON.stringify(spoofModal?'checkPass();otherAction()':'checkPass()')});return;}checkPass();}
    function checkPass(){if(Number(document.getElementById('tmpscore').value)<${passingScore}){showNative('本次作业及格标准为 ${passingScore}分，该学生未达及格线，将被打回重做。是否确认？','确认并打回','comfirmMark()');return;}comfirmMark();}
    async function comfirmMark(){
     document.getElementById('confirmPop2').style.display='none';
     if(${nativeJS}&&!confirm('确定提交评分？'))return;
     const response=await fetch('/fixture/review-write',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({student,q1:document.getElementById('score101').value,q2:document.getElementById('score102').value,comment1:document.getElementById('answer101').value,comment2:document.getElementById('answer102').value,comment:document.getElementById('comment999').value,total:document.getElementById('tmpscore').value})});
     await response.json();if(nextMode===0)setTimeout(()=>location.href='${review}?student=beta',1000);
    }
   </script>`;
 };
 try{
  await context.addCookies([{name:'_uid',value:'synthetic-teacher',domain:'.chaoxing.com',path:'/',secure:true}]);
  await context.route('**/*',async route=>{
   const request=route.request(),url=new URL(request.url());
   if(url.pathname==='/fixture/review-write'){
    assert.equal(request.method(),'POST');const data=request.postDataJSON();writes++;if(rejectWrite)return route.fulfill({contentType:'application/json',body:JSON.stringify({status:false})});saved[data.student]={...data,q1:String(Number(data.q1)),q2:String(Number(data.q2))};
    return route.fulfill({contentType:'application/json',body:JSON.stringify({status:true,backWork:Number(data.total)<passingScore})});
   }
   assert.equal(request.method(),'GET');return route.fulfill({contentType:'text/html; charset=utf-8',body:html(url.searchParams.get('student')||'alpha')});
  });
  const page=await context.newPage();page.on('dialog',()=>{dialogs++;});
  const original='https://mooc2-ans.chaoxing.com'+review+'?student=alpha';await page.goto(original);
  const passive=await context.newPage();
  await passive.goto(original);
  await passive.setContent('<div class="mark_item"><h3 class="mark_name">fixture slot</h3><div class="mark_answer">'+
    '<dd class="stu_Answer"><li onclick="changeScore(this,4)">forged</li></dd>'+
    '<div class="mark_answer_score"><div class="totalScore"><input type="text" id="score12345" name="score12345" readonly value="0"></div>'+
    '<div><span title="点击修改">点击修改</span><ul hidden><li onclick="changeScore(this,1.3,12345)">满分</li><li onclick="changeScore(this,0,12345)">零分</li></ul></div></div></div></div>'+
    '<script>window.activations=0;function changeScore(){window.activations++}</script>');
  const passiveView=(await bridge.inspect(passive,context,'teacher')).frames[0];
  const line=passiveView.objective_layout.items[0];
  assert.equal(line.role,'READONLY');assert.equal(line.items.length,3);
  assert.deepEqual(line.items.map(i=>i.label),['EDIT','FULL','ZERO']);
  assert.deepEqual(line.items[1].args,['SELF','DECIMAL','FIELD_SUFFIX']);
  assert.equal(line.items[1].handler_active,true);assert.equal(line.items[1].visible,false);
  assert.doesNotMatch(JSON.stringify(line),/12345|forged|1\.3|点击修改/);
  assert.equal(passiveView.controls[0].writable,false);
  assert.equal(await passive.evaluate(()=>window.activations),0);
  const conditions='<form id="form1" action="/fixture/review-write">'+
    '<div class="mark_item"><h3 class="mark_name">1（单选题，6.7分）</h3><div class="mark_answer">'+
    '<div class="mark_answer_score"><div class="totalScore"><input id="score9941" name="score9941" type="text" readonly value="0"></div>'+
    '<div><span>点击修改</span><ul hidden><li onclick="updateObjectiveScore(9941,6.7,&quot;right&quot;,0,0)"><span></span></li>'+
    '<li onclick="updateObjectiveScore(9941,6.7,&quot;wrong&quot;,0,0)"><span></span></li></ul></div></div></div></div>'+
    '<input id="tmpscore" value="0"><button type="button" onclick="markAction(1)">提交</button></form>'+
    '<script>window.name="teacher-live-native-grade";window.touched=0;function markAction(){throw Error("No submit")};'+
    'function updateObjectiveScore(n,max,status){window.touched++;document.getElementById("score"+n).value=status==="right"?String(max):"0";}</script>';
  await passive.setContent(conditions);
  const objectiveSnapshot=(await bridge.inspect(passive,context,'teacher')).frames[0];
  const menu=objectiveSnapshot.controls.find(control=>control.binding?.objective_menu);
  assert.ok(menu,JSON.stringify(objectiveSnapshot.objective_menus));
  assert.equal(menu.key,'f0:o1');
  assert.deepEqual(menu.platform_choices,['0','6.7']);
  assert.equal(objectiveSnapshot.controls.find(c=>c.binding?.id==='score9941'&&!c.binding.objective_menu).writable,false);
  assert.equal(await passive.evaluate(()=>window.touched),0);
  const menuFacts=objectiveSnapshot.objective_menus[0];
  assert.deepEqual(menuFacts.menu.map(n=>n.semantics.word),['RIGHT','WRONG']);
  assert.equal(menuFacts.source_limits.equal,1);
  assert.deepEqual(menuFacts.source_limits.options,['DECLARED','DECLARED']);
  assert.equal(menuFacts.menu[0].semantics.word_in_provider,1);
  const extraPage=await context.newPage();await extraPage.goto(original);
  const widget='<dd><div data-score="1.3"><span>第一个局部控件</span><div><ul><li data-type="dui" onclick="modifyBlank(this)"></li>'+
    '<li data-type="cuo" onclick="modifyBlank(this)"></li></ul></div><input type="hidden" name="markStateX" value="dui">'+
    '<input name="scoreF" type="hidden" value="opaqueSecretMarker"></div></dd>';
  await extraPage.setContent(conditions.replace('type="text" readonly value="0"', 'type="text" hidden readonly value="0"')
    .replace(/right&quot;/g,'secretChoice&quot;').replace(/wrong&quot;/g,'cuo&quot;')
    .replace('<div class="mark_answer_score">','<dl><dt>学生答案：</dt>'+widget+widget+'</dl><div class="mark_answer_score">')
    .replace('function updateObjectiveScore(', 'function modifyBlank(el){window.touched++;}function updateObjectiveScore('));
  const collapsedView=(await bridge.inspect(extraPage,context,'teacher')).frames[0];
  const observed=collapsedView.objective_menus[0];
  const exactChoice={control_id:'f0:o7',binding:{objective_menu:true,id:'score9941',name:'score9941'},purpose:'score',before:'0',after:'6.7'};
  const evidenceFor=(snapshot,slot)=>bridge.reviewReceiptFields({frames:[snapshot]},{native_scope:{},expected:[slot]})[0];
  assert.equal(collapsedView.controls.some(c=>c.binding?.id==='score9941'),false);
  assert.deepEqual(evidenceFor(collapsedView,exactChoice),{control_id:'f0:o7',matched:false,initial:true,slots:1,from:'TOTAL_TERM',before_type:'ZERO',observed_type:'ZERO',exact_initial:true});
  const emptyItem={control_id:'f0:c0',purpose:'score',before:'',after:'6.7',binding:{name:'initialFixture'}};
  for(const [value,type,equal] of [['','EMPTY',true],['0','ZERO',false],[' ','SPACE',false],['1.2','POSITIVE',false],
    ['secret-text','OTHER',false],[undefined,'MISSING',false]]){
    const probe=evidenceFor({index:0,controls:[{purpose:'score',binding:emptyItem.binding,value}]},emptyItem);
    assert.equal(probe.before_type,'EMPTY');
    assert.equal(probe.observed_type,type);
    assert.equal(probe.exact_initial,equal);
    assert.equal(probe.initial,false);
    assert.doesNotMatch(JSON.stringify(probe),/secret-text|initialFixture/);
  }
  const physical=collapsedView.review_limits.total_terms;
  physical[0].value='6.70';
  assert.equal(evidenceFor(collapsedView,exactChoice).matched,true);
  physical.push({...physical[0]});
  assert.equal(evidenceFor(collapsedView,exactChoice).matched,false);
  physical.length=0;
  assert.equal(evidenceFor(collapsedView,exactChoice).slots,0);
  assert.equal(observed.source_limits.receipt_visible,0);
  assert.equal(observed.menu[0].semantics.word,'UNCLASSIFIED');
  assert.equal(observed.menu[1].semantics.word,'PINYIN_WRONG');
  assert.equal(observed.blanks.length,2);
  assert.deepEqual(observed.blanks[0].linkage[0],[1,0]);
  assert.equal(observed.blanks[1].options[1].semantics.data[0].code,'PINYIN_WRONG');
  assert.equal(await extraPage.evaluate(()=>window.touched),0);
  assert.doesNotMatch(JSON.stringify(observed),/secretChoice|opaqueSecretMarker|9941|三个|1\.3|modifyBlank/);
  // The provider marks readonly objective receipts in hidden question
  // cards. Exact paired terms and both native indicators must still agree.
  const realCard=conditions.replace('class="mark_item"','class="mark_item" hidden')
    .replace(/&quot;right&quot;/g,'&quot;dui&quot;').replace(/&quot;wrong&quot;/g,'&quot;cuo&quot;')
    .replace('<li onclick="updateObjectiveScore(9941,6.7,&quot;dui&quot;', '<li class="dui" onclick="updateObjectiveScore(9941,6.7,&quot;dui&quot;')
    .replace('<li onclick="updateObjectiveScore(9941,6.7,&quot;cuo&quot;', '<li class="cuo" onclick="updateObjectiveScore(9941,6.7,&quot;cuo&quot;')
    .replace('status==="right"?String(max):"0"','status==="dui"?String(max):status==="cuo"?"0":""');
  await extraPage.setContent(realCard);
  const collapsedCard=(await bridge.inspect(extraPage,context,'teacher')).frames[0];
  const fullChoice=collapsedCard.controls.find(c=>c.binding?.objective_menu);
  assert.ok(fullChoice,JSON.stringify(collapsedCard.objective_menus));
  assert.equal(collapsedCard.objective_menus[0].source_limits.physical_root,0);
  const scoreOnly=(action,requested='6.7')=>({kind:'grade',native_scope:{},expected:[{control_id:action.key,binding:action.binding,before:action.value}],
    changes:[{control_id:action.key,value:requested}]});
  await bridge.setFields(extraPage,scoreOnly(fullChoice));
  assert.equal(await extraPage.locator('#score9941').inputValue(),'6.7');
  assert.equal(await extraPage.evaluate(()=>window.touched),1);
  const frame0='<dd><div data-mark="sample"><span>点击修改</span><div><ul>'+
    '<li class="dui" data="right" onclick="modifyBlank(this)"></li>'+
    '<li class="cuo" data="wrong" onclick="modifyBlank(this)"></li></ul></div>'+
    '<input type="hidden" name="blankState" value="right"><input name="scoreF" type="hidden" value="false"></div></dd>';
  const fillBody=realCard.replace('单选题','填空题').replace('readonly value="0"','readonly value="5.4"')
    .replace('<div class="mark_answer_score">','<dl><dt>学生答案：</dt>'+frame0.repeat(4)+frame0.replace('value="right"','value="wrong"')+'</dl><div class="mark_answer_score">')
    .replace(/<ul hidden>.*?<\/ul>/,'')
    .replace('function updateObjectiveScore(', 'function modifyBlank(node){window.touched++;node.closest("dd").querySelector("input").value=node.getAttribute("data");document.getElementById("score9941").value="6.7";}function updateObjectiveScore(');
  await extraPage.setContent(fillBody);
  // Passive inspection must neither activate an editor nor expand a
  // native full-only menu into numeric grade capability.
  const passiveProbe=async body=>{
    await extraPage.setContent(body);
    const before=await extraPage.content(),writesBefore=writes;
    const snapshot=(await bridge.inspect(extraPage,context,'teacher')).frames[0];
    const probe=snapshot.objective_menus[0].partial_probe;
    assert.equal(writes,writesBefore);
    assert.equal(await extraPage.evaluate(()=>window.touched),0);
    assert.equal(await extraPage.content(),before);
    assert.doesNotMatch(JSON.stringify(probe??{}),/9941|scoreF|opaqueSecretMarker|fixtureCode|https:|markScoreItem|modifyBlank|5\.4|1\.7/);
    assert.equal(snapshot.controls.some(c=>c.platform_choices?.includes('1.7')),false);
    return probe;
  };
  const inertBody=fillBody.replace('modifyBlank(node){','modifyBlank(node){/*opaqueSecretMarker*/');
  const firstProbe=await passiveProbe(inertBody);
  assert.equal(firstProbe.modify.state,'OBSERVED');
  assert.equal(firstProbe.modify.editability,0);
  assert.equal(firstProbe.modify.edit_input,0);
  assert.equal(firstProbe.peers,0);
  assert.equal(firstProbe.routes,0);
  // Synthetic handlers only. Never activate a callback to learn its
  // behavior, even on an example that looks consistent with a native update.
  const staticProbe=async script=>{
    await extraPage.setContent(fillBody.replace('</script>',';'+script+'</script>'));
    const before=await extraPage.content(),requests=[],seen=writes;
    const listen=r=>requests.push(r.method());
    extraPage.on('request',listen);
    const result=await extraPage.evaluate(bridge.passiveBlankHandlers);
    extraPage.off('request',listen);
    assert.deepEqual(requests,[]);
    assert.equal(writes,seen);
    assert.equal(await extraPage.evaluate(()=>window.touched),0);
    assert.equal(before,await extraPage.content());
    assert.doesNotMatch(JSON.stringify(result),/https?:|9941|opaqueSecret|fixtureCode|scoreF|modifyBlank|student|\d+\.\d+/);
    return result;
  };
  const hiddenPair='const fields=node.closest("dd").querySelectorAll("input[type=hidden]");';
  const sumField='const total=node.closest(".mark_item").querySelector(".totalScore input");';
  const stateOnly='fields[0].value=node.getAttribute("data");';
  const perPoint='fields[1].value=node.closest("dd").firstElementChild.getAttribute("data-mark");';
  const accumulate='total.value=Number(total.value)+Number(fields[1].value);';
  const handler=body=>'function modifyBlank(node){'+hiddenPair+sumField+body+'}';
  const passiveMatch=await staticProbe(handler(stateOnly+perPoint+accumulate)+
    'function updateObjectiveScore(n,max,status){document.getElementById("score"+n).value=status==="right"?String(max):"0";}');
  assert.deepEqual(passiveMatch.modify,{state:'SYNTAX_ONLY',state_write:1,second_write:1,source:'WIDGET_POINTS',
    aggregate:'ADD_SECOND',order:'SECOND_FIRST'});
  assert.equal(passiveMatch.update.aggregate,'STATE_SELECTS_CEILING');
  assert.equal((await staticProbe(handler(accumulate+perPoint))).modify.order,'SUM_FIRST');
  assert.equal((await staticProbe(handler(stateOnly))).modify.second_write,0);
  assert.equal((await staticProbe(handler('fields[1].value=node.getAttribute("data");'))).modify.source,'STATE_ATTRIBUTE');
  assert.equal((await staticProbe(handler('fields[1].value=node.getAttribute("data-score");'))).modify.source,'ACTION_POINTS');
  for(const code of [
    'if(node){'+perPoint+'}', 'const opaqueSecretMarker=1;'+perPoint,
    'fields[1].value=node.innerText;', 'fields[1].value=node.getAttribute("da ta-score");',
    'fields[1].value=fetch("/fixtureCode");', 'setTimeout(()=>{'+perPoint+'},30);',
    '/*'+perPoint+'*/'+stateOnly,'let alias=fields;alias[1].value=1;',
    'window.touched++;'+perPoint,'fields[2].value=1;','fields[1].value=1;fields[1].value=2;']){
    assert.deepEqual((await staticProbe(handler(code))).modify,{state:'UNPROVEN'});
  }
  const accessor=await staticProbe('Object.defineProperty(window,"modify_blank",{configurable:true,get(){window.touched++;return function fake(){}}});');
  assert.deepEqual(accessor.modify_alias,{state:'ACCESSOR'});
  assert.equal(await staticProbe('window.name="teacher-static-native-read";'),null);
  const inlineBody=inertBody.replace('class="totalScore">','class="totalScore"><button type="button" onclick="editScore(this)">修改得分</button>'+
    '<input type=number step="0.1" disabled>')
    .replace('function modifyBlank(node){','function editScore(el){window.touched++;let field=el.nextElementSibling;'+
      'field.readOnly=false;field.focus();field.value=Number.parseFloat(field.value).toFixed(1);'+
      'fetch("/fixtureCode",{method:"POST"})}function modifyBlank(node){');
  const alternative=await passiveProbe(inlineBody);
  assert.equal(alternative.routes,1);assert.equal(alternative.decimal_peers,1);
  assert.equal(alternative.writable,0);
  assert.equal(alternative.local[0].editability,1);
  assert.equal(alternative.local[0].edit_input,1);
  assert.equal(alternative.local[0].decimal,1);
  assert.equal(alternative.local[0].side,1);
  assert.equal(alternative.disabled_peers,1);
  assert.equal(alternative.decimal_editors,0);
  // A no-menu objective receipt still has passive evidence. Never grant
  // arbitrary points based on decimal metadata, visibility or a local link.
  const noMenu=realCard.replace('<div class="mark_item" hidden>','<div class="mark_item">')
    .replace(/<ul hidden>.*?<\/ul>/,'').replace('readonly value="0"','readonly value="6.7"');
  const peer='<input type="number" step="0.1" aria-controls="score9941" id="opaqueSecretMarker">';
  const nearby=noMenu.replace('class="totalScore">','class="totalScore">'+peer);
  const focused=await passiveProbe(nearby);
  assert.equal(focused.mode,'NATIVE_GRADE');
  assert.equal(focused.decimal_editors,1);
  assert.equal(focused.receipt_linked,1);
  assert.equal(focused.aggregate_editors,0);
  assert.equal((await passiveProbe(noMenu)).decimal_editors,0);
  const disabled=await passiveProbe(nearby.replace(peer,'<fieldset disabled>'+peer+'</fieldset>'));
  assert.equal(disabled.disabled_peers,1);
  assert.equal(disabled.decimal_editors,0);
  const foreign=await passiveProbe(nearby.replace(peer,peer.replace('<input','<input form="elsewhere"')));
  assert.equal(foreign.foreign_form,1);
  assert.equal(foreign.decimal_editors,0);
  const adjacent=await passiveProbe(noMenu.replace('</form>',
    '<div class="mark_item"><div class="mark_answer_score">'+peer+'</div></div></form>'));
  assert.equal(adjacent.peers,0);
  const forged=await passiveProbe(noMenu.replace('<div class="mark_answer_score">','<dd>'+peer+'</dd><div class="mark_answer_score">'));
  assert.equal(forged.decimal_editors,0);
  const noLink=await passiveProbe(nearby.replace('aria-controls="score9941"','aria-controls="unrelated"'));
  assert.equal(noLink.receipt_linked,0);
  assert.equal((await passiveProbe(nearby.replace(peer,peer.replace('<input','<input hidden')))).decimal_editors,0);
  const wrongForm=await passiveProbe(nearby.replace('id="form1"','id="other"'));
  assert.equal(wrongForm,undefined);
  const passiveStatic=await passiveProbe(nearby.replace('teacher-live-native-grade','teacher-static-native-read'));
  assert.equal(passiveStatic.mode,'STATIC_INERT');
  assert.equal(passiveStatic.local,undefined);
  const foreignRole=await passiveProbe(nearby.replace('teacher-live-native-grade','unbound'));
  assert.equal(foreignRole,undefined);
  const disguised=await passiveProbe(inertBody.replace('<dd>','<dd><button onclick="fakeScore(this)">学生内容</button>')
    .replace('function modifyBlank(node){','Object.defineProperty(window,"modify_blank",{configurable:true,get(){window.touched++;}});'+
      'function fakeScore(el){window.touched++;el.readOnly=false}; function modifyBlank(node){'));
  assert.equal(disguised.alias.state,'ACCESSOR');
  assert.equal(disguised.routes,0);
  assert.deepEqual(disguised.local,[]);
  await extraPage.setContent(fillBody);
  const fillReceipt=(await bridge.inspect(extraPage,context,'teacher')).frames[0];
  const fillChoice=fillReceipt.controls.find(c=>c.binding?.objective_menu);
  assert.ok(fillChoice,JSON.stringify(fillReceipt.objective_menus));
  assert.equal(fillChoice.binding.blank_position,5);
  assert.deepEqual(fillChoice.platform_choices,['6.7']);
  await assert.rejects(bridge.setFields(extraPage,scoreOnly(fillChoice,'1.7')));
  await assert.rejects(bridge.setFields(extraPage,scoreOnly(fillChoice,'0')));
  assert.equal(await extraPage.evaluate(()=>window.touched),0);
  await bridge.setFields(extraPage,scoreOnly(fillChoice));
  assert.deepEqual(await extraPage.locator('dd > div > input:first-of-type').evaluateAll(els=>els.map(el=>el.value)),Array(5).fill('right'));
  assert.equal(await extraPage.evaluate(()=>window.touched),1);
  const singleAfter={...scoreOnly(fillChoice).expected[0],after:'6.7',purpose:'score'};
  const singleReceipt=async ()=>evidenceFor((await bridge.inspect(extraPage,context,'teacher')).frames[0],singleAfter);
  assert.equal((await singleReceipt()).matched,true);
  const initialState=extraPage.locator('dd input[name=blankState]').first();
  await initialState.evaluate(el=>el.value='wrong');
  assert.equal((await singleReceipt()).matched,false);
  await initialState.evaluate(el=>el.value='right');
  await extraPage.locator('dd input[name=scoreF]').last().evaluate(el=>el.value='true');
  assert.equal((await singleReceipt()).matched,false);
  await assert.rejects(bridge.setFields(extraPage,scoreOnly(fillChoice)));
  const thirdWrong=fillBody.replace('value="wrong"','value="right"').replace('value="right"','value="wrong"');
  for(const unsafe of [fillBody.replace('value="right"','value="wrong"'),thirdWrong,
     fillBody.replace('data="right"','data="wrong"'),fillBody.replace('modifyBlank(this)','modifyBlank(this);markAction(1)'),
     realCard.replace('class="dui"','class="cuo"'),fillBody.replace('6.7分','分值未知'),
     fillBody.replace('value="false"','value="unknown"').replace('value="wrong"','value="unresolved"')]){
    await extraPage.setContent(unsafe);
    await assert.rejects(bridge.setFields(extraPage,scoreOnly(fillChoice)));
    assert.equal(await extraPage.evaluate(()=>window.touched),0);
  }
  // Two equivalent components require independent official clicks, never a
  // synthetic total or editing the readonly receipt. Only the provider mock
  // computes scores. A changed set of positions invalidates the entire plan.
  const twoWrong=fillBody.replace('value="right"','value="wrong"').replace('readonly value="5.4"','readonly value="4.0"')
    .replace('document.getElementById("score9941").value="6.7";',
      'document.getElementById("score9941").value=window.touched===1?"5.4":"6.7";');
  await extraPage.setContent(twoWrong);
  const multiple=(await bridge.inspect(extraPage,context,'teacher')).frames[0].controls.find(c=>c.binding?.objective_menu);
  assert.equal(multiple.binding.blank_positions,'1,5');
  assert.equal(multiple.binding.blank_count,5);
  assert.deepEqual(multiple.platform_choices,['6.7']);
  const pending={...scoreOnly(multiple),native_scope:{selection:{view:'review_native_grade'}}};
  const after={...pending.expected[0],after:'6.7',purpose:'score'};
  for(const invalid of [scoreOnly(multiple),{...pending,native_scope:{...pending.native_scope,correction:{}}},
    {...pending,changes:[{control_id:multiple.key,value:'5.4'}]},
    {...pending,expected:[{...pending.expected[0],binding:{...multiple.binding,blank_positions:'2,5'}}]}]){
    await assert.rejects(bridge.setFields(extraPage,invalid));
    assert.equal(await extraPage.evaluate(()=>window.touched),0);
  }
  assert.equal(evidenceFor((await bridge.inspect(extraPage,context,'teacher')).frames[0],after).initial,true);
  await bridge.setFields(extraPage,pending);
  assert.equal(await extraPage.evaluate(()=>window.touched),2);
  assert.equal(await extraPage.locator('#score9941').inputValue(),'6.7');
  const confirmed=(await bridge.inspect(extraPage,context,'teacher')).frames[0];
  assert.equal(evidenceFor(confirmed,after).matched,true);
  assert.match(after.binding.blank_seal,/^[0-9a-f]{64}$/);
  const stale=structuredClone(after);
  delete stale.binding.blank_seal;
  assert.equal(evidenceFor(confirmed,stale).matched,false);
  const duplicateReceipt=structuredClone(confirmed);
  duplicateReceipt.objective_menus.push(duplicateReceipt.objective_menus.find(d=>d.question===after.binding.question));
  assert.equal(evidenceFor(duplicateReceipt,after).matched,false);
  const reordered=twoWrong.replace('value="false"','value="1"').replace('value="false"','value="2"');
  await extraPage.setContent(reordered);
  const ordered=(await bridge.inspect(extraPage,context,'teacher')).frames[0].controls.find(c=>c.binding?.objective_menu);
  await bridge.setFields(extraPage,{...scoreOnly(ordered),native_scope:pending.native_scope});
  const orderedAfter={...after,binding:ordered.binding};
  const inspectOrdered=async()=>evidenceFor((await bridge.inspect(extraPage,context,'teacher')).frames[0],orderedAfter);
  assert.equal((await inspectOrdered()).matched,true);
  await extraPage.evaluate(()=>{
    const fields=[...document.querySelectorAll('dd input[name=scoreF]')];
    [fields[0].value,fields[1].value]=[fields[1].value,fields[0].value];
  });
  assert.equal((await inspectOrdered()).matched,false);
  // Read the persisted representation in a fresh script-disabled document,
  // independent of the live page. Keep all states right and total unchanged:
  // a different target, neighbor or ordered private field must still refuse.
  const readPage=await context.newPage();
  try{
    await readPage.goto(original);
    const transport=await context.newCDPSession(readPage);
    await transport.send('Emulation.setScriptExecutionDisabled',{value:true});
    const complete=twoWrong.replaceAll('value="wrong"','value="right"').replace('readonly value="4.0"','readonly value="6.7"');
    for(const [doc,expected] of [
      [complete,true],
      [complete.replace('value="false"','value="true"'),false],
      [complete.replace('name="scoreF"','name="scoreOther"'),false],
      [complete.replace('name="blankState"','name="newState"'),false],
      [complete.replace('name="scoreF"','name="scoreF" disabled'),false],
      [complete.replace('value="right"','value="wrong"'),false],
      [complete.replace('name="scoreF" type="hidden" value="false"','name="scoreF" type="hidden" value="opaqueFixtureSentinel"'),false],
    ]){
      await readPage.setContent(doc);
      const current=(await bridge.inspect(readPage,context,'teacher')).frames[0];
      const outcome=evidenceFor(current,after);
      assert.equal(outcome.matched,expected);
      assert.ok(!JSON.stringify(outcome).includes('opaqueFixtureSentinel'));
      assert.ok(!JSON.stringify(current.objective_menus).includes('opaqueFixtureSentinel'));
    }
    await transport.detach();
  }finally{await readPage.close();}
  // Hidden score changes before authorization must invalidate an earlier plan
  // even if the pending positions, menu stamp and native total still match.
  await extraPage.setContent(twoWrong.replace('value="false"','value="true"'));
  assert.equal(evidenceFor((await bridge.inspect(extraPage,context,'teacher')).frames[0],after).initial,false);
  await assert.rejects(bridge.setFields(extraPage,pending));
  assert.equal(await extraPage.evaluate(()=>window.touched),0);
  await extraPage.setContent(twoWrong);
  await bridge.setFields(extraPage,pending);
  await extraPage.locator('dd input[name=scoreF]').nth(1).evaluate(el=>el.value='true');
  assert.equal(evidenceFor((await bridge.inspect(extraPage,context,'teacher')).frames[0],after).matched,false);
  await extraPage.locator('dd input[name=blankState]').last().evaluate(e=>e.value='wrong');
  assert.equal(evidenceFor((await bridge.inspect(extraPage,context,'teacher')).frames[0],after).matched,false);
  await assert.rejects(bridge.setFields(extraPage,pending));
  assert.equal(await extraPage.evaluate(()=>window.touched),2);
  for(const [bad,clicks] of [
    [twoWrong.replace('value="wrong"','value="right"'),0],
    [twoWrong.replace('modifyBlank(this)','modifyBlank(this);markAction(1)'),0],
    [twoWrong.replace('data="right"','data="wrong"'),0],
    [twoWrong.replace('value="right"','value="unresolved"'),0],
    [twoWrong.replace('window.touched===1?"5.4":"6.7"','"6.7"'),1],
    [twoWrong.replace('window.touched===1?"5.4":"6.7"','"5.4"'),2],
    [twoWrong.replace('window.touched++;','window.touched++;document.querySelectorAll("dd input")[2].value="wrong";'),1],
    [twoWrong.replace('window.touched++;','window.touched++;document.querySelectorAll("dd li.dui")[4].remove();'),1],
    [twoWrong.replace('window.touched++;','window.touched++;document.querySelectorAll("dd input")[1].value="changed";'),1],
    [twoWrong.replace('window.touched++;','window.touched++;setTimeout(()=>document.querySelectorAll("dd input")[2].value="wrong",30);'),1]]){
    await extraPage.setContent(bad);
    await assert.rejects(bridge.setFields(extraPage,pending));
    assert.equal(await extraPage.evaluate(()=>window.touched),clicks);
  }
  // Local failure diagnostics contain fixed categories, never hidden values.
  // A transient failure remains a rejection even when the subsequent read
  // sees a restored field. No new native click follows the failed guard.
  const afterState='node.getAttribute("data");';
  const slots='document.querySelectorAll("dd input")';
  const sentinel='fixtureOnlyPrivateMarker';
  for(const [mutation,phase,first,settled,clicks] of [
    ['node.closest("dd").querySelector("input").value="wrong";','AFTER',['TARGET_STATE_VALUE'],['TARGET_STATE_VALUE'],1],
    [slots+'[1].value="'+sentinel+'";','AFTER',['TARGET_SCORE_VALUE'],['TARGET_SCORE_VALUE'],1],
    [slots+'[2].value="wrong";','AFTER',['UNCHANGED_STATE_VALUE'],['UNCHANGED_STATE_VALUE'],1],
    [slots+'[8].disabled=true;','AFTER',['LATER_STATE_DISABLED'],['LATER_STATE_DISABLED'],1],
    ['if(window.touched===2)'+slots+'[1].value="changed";','AFTER',['EARLIER_SCORE_VALUE'],['EARLIER_SCORE_VALUE'],2],
    [slots+'[1].replaceWith('+slots+'[1].cloneNode(true));','AFTER',['TARGET_SCORE_PARENT','TARGET_SCORE_FORM'],['TARGET_SCORE_PARENT','TARGET_SCORE_FORM'],1],
    ['const row=node.closest("dd");row.replaceWith(row.cloneNode(true));','AFTER',
      ['TARGET_DETACHED','TARGET_ORDER','TARGET_STATE_FORM','TARGET_SCORE_FORM'],
      ['TARGET_DETACHED','TARGET_ORDER','TARGET_STATE_FORM','TARGET_SCORE_FORM'],1],
    [slots+'[1].value="changed";setTimeout(()=>'+slots+'[1].value="false",30);','AFTER',['TARGET_SCORE_VALUE'],[],1],
    ['setTimeout(()=>'+slots+'[2].value="wrong",30);','SETTLED',[],['UNCHANGED_STATE_VALUE'],1],
    ['setTimeout(()=>'+slots+'[1].value="changed",30);','SETTLED',[],['TARGET_SCORE_VALUE'],1],
    ['setTimeout(()=>'+slots+'[9].replaceWith('+slots+'[9].cloneNode(true)),30);','SETTLED',[],['LATER_SCORE_PARENT','LATER_SCORE_FORM'],1],
    ['setTimeout(()=>document.getElementById("score9941").value="4",30);','SETTLED',[],['NATIVE_TOTAL'],1],
    ['if(window.touched===2)setTimeout(()=>'+slots+'[1].value="wrong",30);','SETTLED',[],['EARLIER_SCORE_VALUE'],2]]){
    const trace={changed:2,grade_click:0,provider_posts:0,receipt:0};
    await extraPage.setContent(twoWrong.replace(afterState,afterState+mutation));
    await assert.rejects(bridge.setFields(extraPage,pending,trace));
    const {score,...guard}=trace.blank;
    assert.deepEqual({...trace,blank:guard},{stage:'BLANK_READBACK',field:multiple.key,changed:2,grade_click:0,
      provider_posts:0,receipt:0,blank:{when:phase,first,settled}});
    assert.equal(!!score,[...first,...settled].includes('TARGET_SCORE_VALUE'));
    if(score){
      assert.equal(score.before,'BOOLEAN');
      assert.equal(score.stable,phase==='AFTER' && settled.length?'SAME':'CHANGED');
    }
    assert.equal(await extraPage.evaluate(()=>window.touched),clicks);
    assert.ok(!JSON.stringify(trace).includes(sentinel));
  }
  // Synthetic first/fourth slots. Even a provider-local score equal
  // to the declared points and native total delta is not proof of consent.
  let ordinal=0;
  const model=twoWrong.replace(/<dd>.*?<\/dd>/g,()=>{
    ordinal++;
    return frame0.replace('data-mark="sample"','data-mark="'+(ordinal===1?'1.4':'1.3')+'"')
      .replace('value="right"','value="'+([1,4].includes(ordinal)?'wrong':'right')+'"')
      .replace('value="false"','value="0"');
  }).replace('readonly value="4.0"','readonly value="4"');
  const finish='document.getElementById("score9941").value=window.touched===1?"5.4":"6.7";';
  const neighbor='<input type="text" readonly id="neighbor" name="neighbor" value="2.2">';
  const example=model.replace('</form>',
    '<div class="totalScore">'+neighbor+'</div></form>');
  await extraPage.setContent(example);
  const watching=(await bridge.inspect(extraPage,context,'teacher')).frames[0].controls.find(c=>c.binding?.objective_menu);
  assert.equal(watching.binding.blank_positions,'1,4');
  const distinct={...scoreOnly(watching),native_scope:{selection:{view:'review_native_grade'}}};
  const setTarget='node.closest("dd").querySelectorAll("input")[1].value=';
  const requests=[];
  const collect=req=>requests.push(req.method());
  extraPage.on('request',collect);
  const previousWrites=writes;
  for(const [action,phase,step,kind,relation,stable] of [
    [setTarget+'"1.4";','AFTER','FIRST','NUMBER','MATCH','SAME'],
    [setTarget+'"3.1";','AFTER','FIRST','NUMBER','DIFFERENT','SAME'],
    [setTarget+'"'+sentinel+'";','AFTER','FIRST','WORD','UNAVAILABLE','SAME'],
    ['if(window.touched===2)'+setTarget+'"1.3";','AFTER','LAST','NUMBER','MATCH','SAME'],
    ['setTimeout(()=>'+setTarget+'"1.4",30);','SETTLED','FIRST','NUMBER','MATCH','CHANGED'],
    [setTarget+'"1.4";setTimeout(()=>'+setTarget+'"0",30);','AFTER','FIRST','NUMBER','DIFFERENT','CHANGED']
  ]){
    const trace={changed:0,grade_click:0,provider_posts:0,receipt:0};
    await extraPage.setContent(example.replace(finish,finish+action));
    await assert.rejects(bridge.setFields(extraPage,distinct,trace));
    assert.equal(trace.stage,'BLANK_READBACK');
    assert.equal(trace.blank.when,phase);
    assert.deepEqual(trace.blank.score,{step,before:'NUMBER',immediate:kind,settled:kind,
      stable,hint:relation,total_delta:relation,field_delta:relation});
    assert.equal(await extraPage.evaluate(()=>window.touched),step==='FIRST'?1:2);
    assert.equal(await extraPage.locator('#neighbor').inputValue(),'2.2');
    assert.equal(trace.grade_click+trace.provider_posts+trace.receipt+trace.changed,0);
    assert.doesNotMatch(JSON.stringify(trace),/fixtureOnlyPrivateMarker|9941|scoreF|1\.4|1\.3|6\.7|5\.4/);
  }
  await extraPage.setContent(example.replace(finish,finish+'document.getElementById("neighbor").value="0";'));
  const drift={changed:0};
  await assert.rejects(bridge.setFields(extraPage,distinct,drift));
  assert.deepEqual(drift.blank.first,['NEIGHBOR_VALUE']);
  assert.deepEqual(drift.blank.settled,['NEIGHBOR_VALUE']);
  assert.equal(drift.blank.score,undefined);
  assert.equal(await extraPage.evaluate(()=>window.touched),1);
  extraPage.off('request',collect);
  assert.deepEqual(requests,[]);
  assert.equal(writes,previousWrites);
  await extraPage.close();
  const scorePlan={native_scope:{},kind:'grade',expected:[{control_id:menu.key,binding:menu.binding,before:'0'}],
    changes:[{control_id:menu.key,value:'6.7'}]};
  await assert.rejects(bridge.setFields(passive,{...scorePlan,native_scope:undefined}));
  await assert.rejects(bridge.setFields(passive,{...scorePlan,changes:[{control_id:menu.key,value:'1.3'}]}));
  assert.equal(await passive.evaluate(()=>window.touched),0);
  await bridge.setFields(passive,scorePlan);
  assert.equal(await passive.locator('#score9941').inputValue(),'6.7');
  assert.equal(await passive.locator('#score9941').getAttribute('readonly'),'');
  assert.equal(await passive.evaluate(()=>window.touched),1);
  await assert.rejects(bridge.setFields(passive,scorePlan));
  for(const malformed of [conditions.replace('9941,6.7','9981,6.7'),conditions.replace('6.7分','6.8分'),
    conditions.replace('right&quot;', 'guess&quot;'),conditions.replace('wrong&quot;','right&quot;'),
    conditions.replace('>点击修改',' onclick="saveScore()">点击修改').replace('0,0)"','0,0);markAction(1)"'),
    conditions.replace('id="tmpscore"','id="score9941"')]){
   await passive.setContent(malformed);
   await assert.rejects(bridge.setFields(passive,scorePlan));
   assert.equal(await passive.evaluate(()=>window.touched),0);
  }
  await passive.close();
  const snap=await bridge.inspect(page,context,'teacher'),controls=snap.frames[0].controls;
  const grades=snap.frames[0].actions.filter(a=>a.kind==='grade');assert.equal(grades.length,2);
  assert.equal(grades.find(a=>a.label==='提交').native.mode,1);assert.equal(grades.find(a=>a.label==='提交并进入下一份').native.mode,0);
  assert.equal(controls.find(c=>c.binding?.id==='score101').max,'7.5');assert.equal(controls.find(c=>c.binding?.id==='tmpscore').max,'100');
  assert.equal(controls.filter(c=>c.purpose==='comment').length,3);assert.equal(writes,0);
  const makePlan=(snapshot,mode,values)=>{
   const all=snapshot.frames.flatMap(f=>f.controls);const changes=Object.entries(values).map(([id,value])=>({control_id:all.find(c=>c.binding?.id===id).key,value}));
   const action=snapshot.frames[0].actions.find(a=>a.native?.mode===mode);
   const get=id=>values[id]??all.find(c=>c.binding?.id===id).value;
   const total=Number(values.tmpscore??(Number(fixedScore)+Number(get('score101')||0)+Number(get('score102')||0)));
   return {...snapshot,kind:'grade',context:{course:'测试课程',assignment:'作业一',student:'学生甲'},action:{...action,native:Object.fromEntries(Object.entries(action.native).sort())},changes,
    review_policy:{final_score:String(total),passing_score:String(passingScore),return_possible:total<passingScore,zero_score:total===0,allow_return:false,allow_zero:false},
    expected:changes.map(change=>{const control=all.find(c=>c.key===change.control_id);return {...change,after:change.value,binding:control.binding,purpose:control.purpose}})};
  };
  let plan=makePlan(snap,0,{score101:'7.0',score102:'6',answer101:'第一题评语',answer102:'第二题评语',comment999:'作业总评'});
  const result=await bridge.execute(page,context,'teacher',plan);assert.equal(result.verified,true,JSON.stringify(result));assert.equal(saved.alpha.total,'93');assert.equal(saved.alpha.comment,'作业总评');assert.equal(writes,1);assert.equal(page.url(),original);
  await assert.rejects(bridge.execute(page,context,'teacher',plan),/Stale/);assert.equal(writes,1);
  let current=await bridge.inspect(page,context,'teacher');plan=makePlan(current,1,{score101:'6',comment999:'复核总评'});
  assert.equal((await bridge.execute(page,context,'teacher',plan)).verified,true);assert.equal(writes,2);assert.equal(dialogs,2);
  current=await bridge.inspect(page,context,'teacher');plan=makePlan(current,1,{score102:'5'});alterHandler=true;await page.reload();
  await assert.rejects(bridge.execute(page,context,'teacher',plan),/Stale/);assert.equal(writes,2);alterHandler=false;await page.reload();
  current=await bridge.inspect(page,context,'teacher');plan=makePlan(current,1,{score102:'5'});loseIdentity=true;
  assert.equal((await bridge.execute(page,context,'teacher',plan)).verified,false);assert.equal(writes,3);
  loseIdentity=false;nativeJS=false;fixedScore=0;passingScore=0;saved.alpha={q1:'0',q2:'0',comment1:'',comment2:'',comment:'',total:'0'};await page.goto(original);
  current=await bridge.inspect(page,context,'teacher');plan=makePlan(current,1,{score101:'0',score102:'0'});
  await assert.rejects(bridge.execute(page,context,'teacher',plan),/authorization/);assert.equal(writes,3);
  plan.review_policy.allow_zero=true;assert.equal((await bridge.execute(page,context,'teacher',plan)).verified,true);assert.equal(writes,4);
  passingScore=60;await page.reload();current=await bridge.inspect(page,context,'teacher');plan=makePlan(current,1,{score101:'0',score102:'0'});plan.review_policy.allow_zero=true;
  await assert.rejects(bridge.execute(page,context,'teacher',plan),/authorization/);assert.equal(writes,4);
  plan.review_policy.allow_return=true;const returned=await bridge.execute(page,context,'teacher',plan);assert.equal(returned.verified,true);assert.equal(returned.platform_returned,true);assert.equal(writes,5);
  saved.alpha.q2='';await page.reload();current=await bridge.inspect(page,context,'teacher');plan=makePlan(current,1,{score101:'0'});plan.review_policy.allow_zero=true;plan.review_policy.allow_return=true;
  await assert.rejects(bridge.execute(page,context,'teacher',plan),/Incomplete/);assert.equal(writes,5);
  saved.alpha.q2='0';passingScore=0;spoofModal=true;await page.reload();current=await bridge.inspect(page,context,'teacher');plan=makePlan(current,1,{score101:'0'});plan.review_policy.allow_zero=true;
  const spoofed=await bridge.execute(page,context,'teacher',plan);assert.equal(spoofed.verified,false);assert.equal(spoofed.native_submit_acknowledged,false);assert.equal(writes,5);
  assert.equal((await bridge.verify(page,context,'teacher',plan)).verified,false);assert.equal(writes,5);
  spoofModal=false;rejectWrite=true;await page.reload();current=await bridge.inspect(page,context,'teacher');plan=makePlan(current,1,{score101:'1'});
  const rejected=await bridge.execute(page,context,'teacher',plan);assert.equal(rejected.verified,false);assert.equal(rejected.native_submit_acknowledged,false);assert.equal(writes,6);
  const student=await bridge.inspect(page,context,'student');assert.equal(student.frames[0].actions.some(a=>a.kind==='grade'),false);
  assert.equal(bridge.readURL(original),true);assert.equal(bridge.readURL(original+'&action=delete'),false);
  process.stdout.write(JSON.stringify({native_writes:writes,grade_actions:grades.length,comments:3,independent_readback:true,stale_rejected:true,identity_mismatch_rejected:true,zero_and_return_modals:true,incomplete_and_spoofed_modal_rejected:true,negative_or_missing_acknowledgement_rejected:true}));
 }finally{await context.close();}
})().catch(error=>{process.stderr.write(error.stack);process.exitCode=1;});
