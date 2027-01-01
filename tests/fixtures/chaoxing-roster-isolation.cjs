'use strict';
const assert=require('node:assert/strict');
const {chromium}=require(process.argv[2]);
const bridge=require('../../services/chaoxing-browser/bridge.cjs');
(async()=>{
 const browser=await chromium.launch({executablePath:process.argv[3],headless:true,
    args:['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND']});
 try{
    const context=await browser.newContext({serviceWorkers:'block'});
    await context.addCookies([{name:'_uid',value:'test-only',domain:'.chaoxing.com',path:'/',secure:true}]);
    const page=await context.newPage();
    const outsiders=[];
    await context.route('**/*',r=>{outsiders.push(r.request().method());return r.abort()});
    const host='https://mooc1.chaoxing.com';
    const nativeRow=(n,href,classes)=>'<li id="job'+n+'"><div class="list_li_content"><h3>循环作业</h3><p>'+classes+
      '</p></div><div>待批阅 1</div><div onclick="window.bad=true"></div><div><a class="jb_btn piyueBtn" href="'+
      href+'" onclick="window.bad=true">批阅</a></div></li>';
    const navigate=args=>bridge.browse(page,'teacher',args,'background');
    const isolatedScope='courseid=121&cpi=322',classLabel='Python 1班';
    const shellUrl=host+'/mooc2-ans/mycourse/tch?'+isolatedScope+'&clazzid=99&perspectiveType=';
    // Only the selected class frame can identify the assignment.
    const observedRead=host+'/mooc2-ans/work/mark?'+isolatedScope+
      '&id=3000333&clazzid=444555&evaluation=0&from=&v=2&prePageNum=2&topicid=77&perspectiveType=51&opaqueField=1234883';
    const filterScope=host+'/mooc2-ans/work/list?'+isolatedScope+'&clazzid=99&topicid=77&perspectiveType=51&selectClassid=76543219&pages=1';
    const header=(name,option='')=>'<div class="banji_select_box"><a class="banji_select_name" onclick="showClass(this)" href="javascript:;">'+
      '<span class="banji_select_name_text">'+name+'</span></a><ul hidden>'+option+'</ul></div>';
    const scopedHTML=header(classLabel)+'<input type="hidden" name="topicid" value="77">'+
      '<input type="hidden" id="perspectiveType" value="51"><ul>'+nativeRow(80,observedRead.replace('clazzid=444555','clazzid=76543219'),classLabel)+'</ul>'+
      '<div class="pageDiv"><ul><li class="xl-active">1</li><li>2</li></ul></div>';

    await context.route(shellUrl,r=>r.fulfill({contentType:'text/html;charset=utf-8',body:'<title>测试课程</title><iframe src="'+filterScope+'"></iframe>'}));
    await context.route(filterScope,r=>r.fulfill({contentType:'text/html;charset=utf-8',body:scopedHTML}));
    await page.goto(shellUrl);
    const activated=await bridge.inspect(page,context,'teacher');
    const selectRead={view:'review_readonly',page_id:activated.page_id,assignment_title:'循环作业',class_name:classLabel,course_name:'测试课程'};
    const filteredSummary=activated.frames[1].assignment_list;
    const filteredArgs={...selectRead,view:'review_roster_readonly',assignment_list_id:filteredSummary.list_id,
      assignment_id:filteredSummary.read_only_rows[0].assignment_id};
    const directURL=observedRead.replace('clazzid=444555','clazzid=76543219');
    const directHits=[];
    let changeRoster=body=>body;
    await context.route(directURL,r=>{
      directHits.push(r.request().method());
      return r.fulfill({contentType:'text/html; charset=utf-8',body:changeRoster(
        '<h1>循环作业</h1><a href="#">Python 1班</a><p>待批阅</p>'+
        '<input type="hidden" name="clazzid" value="76543219"><input type="hidden" name="workId" value="3000333">'+
      '<table></table>')});
    });
    const scriptURL=host+'/mooc2-ans/work/js/work-table.js';
    const actual=host+'/mooc2-ans/work/mark-list?courseid=121&clazzid=76543219&workid=3000333&submit=1&status=0&onlyMine=0&cpi=322&evaluation=0&sort=&order=&flag=1&search=&filter=0&topicid=77&pages=1&size=20';
    let emitted=actual;
    const nativeItem=(name,status,answer,belongs='76543219',handler='toMarkWork(this)')=>
      '<ul class="privateCode" data-clazzid="'+belongs+'"><li><input type="checkbox" value="'+answer+'" workAnswerId="'+answer+'"></li>'+
      '<li class="workColumnName"><div class="flName">'+name+'</div></li><li>34564222</li><li>2025-05-02</li><li>A</li>'+
      '<li><span>'+status+'</span></li><li></li><li></li><li><input type="text" name="score"></li>'+
      '<li><p><a href="javascript:;" onclick="'+handler+'">批阅</a></p></li></ul>';
    const nativeDestination=host+'/mooc2-ans/work/library/review-work?courseid=121&clazzid=76543219&workid=3000333'+
      '&workanswerid=4111151&flag=0&from=&sort=&order=&status=0&pages=1&size=20&topicid=77';
    const pairItem=(name,answer,route,action='saveGrade(this)')=>nativeItem(name,'待批阅',answer)
      .replace('<ul class="privateCode" data-clazzid="76543219">','<ul id="912333" data-opaque="'+answer+'">')
      .replace('value="'+answer+'" workAnswerId="'+answer+'"','value=""')
      .replace('<a href="javascript:;"','<a data="'+route+'" href="javascript:;"')
      .replace('</a></p>','</a><a onclick="'+action+'" href="#">退回</a></p>');
    const otherDestination=nativeDestination.replace('4111151','4111152');

    let customRows,hiddenKey=null;
    const filterShell=header(classLabel);
    changeRoster=body=>{
      const table='<table></table>';
      return body.replace(table,filterShell+(hiddenKey?'<input type="hidden" id="'+hiddenKey+'" value="">':'')+'<input type="hidden" name="courseid" value="121"><input type="hidden" name="cpi" value="322">'+
        '<input type="hidden" name="selectClassid" value="76543219"><div id="studentList"></div>'+
        '<script src="'+scriptURL+'"></script>');
    };
    const pagerReadLog=[];
    let currentEcho=2,copyFirst=false,pages=4,omitRows=false,bodyProbe='',reportedTotal=null;
    customRows=pairItem('测试甲',4111151,nativeDestination);
    const declaredRoster=(n,rows)=>rows+'<input type="hidden" name="pages" value="'+n+'">'+
      '<input type="hidden" name="size" value="20"><input type="hidden" name="totalPages" value="'+pages+'">'+
      (reportedTotal===null?'':'<input type="hidden" name="total" value="'+reportedTotal+'">')+
      '<script>pageDiv.pagination();fetch("/unsafe",{method:"POST"})</script>';
    await context.route('**/mooc2-ans/work/mark-list*',r=>{
      const uri=r.request().url();
      pagerReadLog.push(r.request().method()+':'+(uri===actual?'FIRST':uri===actual.replace('&pages=1&size=','&pages=2&size=')?'SECOND':uri===actual.replace('&pages=1&size=','&pages=4&size=')?'FOURTH':'UNKNOWN'));
      const isFirst=uri===actual;
      return r.fulfill({contentType:'text/html; charset=utf-8',body:declaredRoster(isFirst?1:currentEcho,
        omitRows && !isFirst?bodyProbe:isFirst || copyFirst?customRows:pairItem('测试乙',4111152,otherDestination).replace('id="912333"','id="912334"'))});
    });
    await context.route(scriptURL,r=>r.fulfill({contentType:'application/javascript',body:
      'function pageDiv(pages,size){return pages+size;}'+
      'function toMarkWork(obj){window.open(obj.getAttribute("data"))}'+
      'function loadRoster(){var xhr=new XMLHttpRequest();xhr.open("GET","'+emitted+'");xhr.send()}loadRoster();'}));
    let previewHits=0;
    await context.route(otherDestination,r=>{previewHits++;return r.fulfill({contentType:'text/html;charset=utf-8',body:
      '<input type="hidden" name="courseid" value="121"><input type="hidden" name="clazzid" value="76543219">'+
      '<div class="mark_item"><div class="mark_name">变量</div><div class="mark_answer">我的答案：B</div></div>'});});

    const onlyArgs={...filteredArgs,roster_page:2,roster_only:true};
    const kinds=[];
    const oldRoute=Object.getPrototypeOf(page).routeWebSocket;
    Object.getPrototypeOf(page).routeWebSocket=async function(...all){
      kinds.push('legacy');
      return oldRoute.apply(this,all);
    };
    assert.match(bridge.reviewSandboxPolicy(host,true),/connect-src 'none';/);
    assert.ok(bridge.reviewSandboxPolicy(host,false).includes('connect-src '+host+';'));
    const first=await navigate({...onlyArgs,roster_page:1});
    assert.equal(first.roster.native_rows.length,1);
    assert.ok(['CSP','INSPECTOR'].includes(first.dynamic_evidence.bootstrap.wire_block));
    assert.equal(first.roster.visible_pending[0].display_name,'测试甲');
    assert.equal(first.answer_preview,undefined);
    assert.deepEqual(pagerReadLog,['GET:FIRST']);
    pagerReadLog.length=0;
    const only=await navigate(onlyArgs);
    assert.equal(only.roster.pagination.declared.page,2);
    assert.equal(only.roster.visible_pending[0].display_name,'测试乙');
    assert.equal(only.dynamic_evidence.bootstrap.requested_page.verified,1);
    assert.equal(only.answer_preview,undefined);
    assert.equal(previewHits,0);
    assert.deepEqual(pagerReadLog,['GET:FIRST','GET:SECOND']);
    pagerReadLog.length=0;
    pages=1;
    await assert.rejects(navigate(onlyArgs),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH' &&
      e.review_probe?.stage==='ROSTER_FIRST_DECLARATION');
    assert.deepEqual(pagerReadLog,['GET:FIRST']);
    pages=4;
    currentEcho=1;
    await assert.rejects(navigate(onlyArgs),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH' &&
      e.review_probe?.stage==='ROSTER_PAGE_SCOPE' && e.review_probe.roster_cause==='DECLARED_PAGE');
    currentEcho=2;
    copyFirst=true;
    await assert.rejects(navigate(onlyArgs),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH' &&
      e.review_probe?.roster_cause==='MEMBER_OVERLAP');
    copyFirst=false;
    pagerReadLog.length=0;
    currentEcho=4;
    omitRows=true;
    // The very same bound page-4 GET must still fail for every body.
    // A label, login prompt, placeholder, or total never verifies a roster.
    const modeled=(status,label,i)=>nativeItem('样例',status,5111151+i)
      .replace('34564222',String(8111100+i)).replace('>批阅</a>','>'+label+'</a>');
    const batch=(n,status,label)=>Array.from({length:n},(_,i)=>modeled(status,label,i)).join('');
    const viewRows=batch(11,'已批阅','查看');
    const waiting=batch(11,'待批阅','批阅');
    // Provider-like static row attributes are the only independent signals
    // in this diagnostic. Opaque fields and checkbox values carry no authority.
    const keyed=(i,answer,person,extra='',adjust=url=>url)=>{
      const dst=adjust(nativeDestination.replace('4111151',String(answer))+'&userid='+person);
      return modeled('已完成','查看',i).replace('<ul ','<ul '+extra+' ')
        .replace('<a href="javascript:;"','<a data="'+dst+'" href="javascript:;"')
        .replace('</a></p>','</a><a onclick="saveGrade(this)">退回</a></p>');
    };
    const paired=(i,answer,person,adjust)=>keyed(i,answer,person,
      'data-workanswerid="'+answer+'" data-userid="'+person+'"',adjust);
    const anonymous=paired(0,961001,971001)+paired(1,961002,971002)+paired(2,961002,971003)+
      paired(3,961003,971004)+paired(4,961004,971004)+
      keyed(5,961005,971005,'data-answerid="961005"')+
      keyed(6,961006,971006,'data-workanswerid="961006" data-uid="970000"')+
      paired(7,961007,971007,url=>url.replace('clazzid=76543219','clazzid=99999999'))+
      paired(8,961008,971008,url=>url.replace(host,'https://not-the-provider.invalid'))+
      paired(9,961009,971009,url=>url+'&answerId=961009')+
      keyed(10,961010,971010,'data-opaque="961010"');
    for(const [markup,total,layout,cardinality,rowFacts,diagnosis,states,counts] of [
      [anonymous,null,'ROW_MARKUP','UNAVAILABLE',{student_shape:11,native_calls:11},
        {unknown:11,view:11,caption:11},{finished:11,sixth:11,ten_cells:11,score_widget:11,view_return:11},
        {data:10,bound:8,answer:8,person:8,answer_pair:7,person_pair:5,row_echo:0,duplicate:4,conflict:3,both_unique:1}],

      ['',null,'UNCLASSIFIED','UNAVAILABLE'],
      [batch(11,'已提交','查看'),null,'ROW_MARKUP','UNAVAILABLE',{student_shape:11,native_calls:11},
        {unknown:11,view:11,caption:11},{submitted:11,sixth:11,ten_cells:11,score_widget:11,view_return:0}],
      [batch(2,'未交','查看')+batch(2,'已退回','查看')+batch(2,'已 批阅','查看')+
        batch(1,'待批复','查看')+batch(1,'已完成','查看')+batch(1,'待 批阅','查看')+
        batch(2,'已提交','查看').replaceAll('</a></p>','</a><a onclick="saveGrade(this)">退回</a></p>'),
        null,'ROW_MARKUP','UNAVAILABLE',{student_shape:11,native_calls:11},
        {unknown:11,view:11,caption:11},{not_submitted:2,returned:2,compact_graded:2,pending_alias:1,
          finished:1,compact_pending:1,submitted:2,sixth:11,view_return:2}],
      [viewRows.replaceAll('<li><span>已批阅</span></li>', '<li>PRIVATE_PAYLOAD</li><li><span>已批阅</span></li>'),
        null,'ROW_MARKUP','UNAVAILABLE',{student_shape:11,native_calls:11},
        {unknown:11,view:11,caption:11},{other_cell:11,elsewhere:11,ten_cells:0}],
      [viewRows,null,'ROW_MARKUP','UNAVAILABLE',{student_shape:11,native_calls:11,blocked:0},
        {graded:11,view:11,caption:11,parsed:0}],
      [batch(11,'待批阅','查看'),null,'ROW_MARKUP','UNAVAILABLE',{student_shape:11,native_calls:11},
        {pending:11,view:11,caption:11,parsed:0}],
      ['<form>'+waiting+'</form>',null,'ROW_MARKUP','UNAVAILABLE',{student_shape:11,native_calls:0},
        {pending:11,missing:11,parsed:0}],
      [viewRows+batch(3,'待批阅','非标准入口'),null,'ROW_MARKUP','UNAVAILABLE',{student_shape:14,native_calls:14},
        {pending:3,graded:11,view:11,other:3,caption:14,parsed:0}],
      ['<table></table>'+waiting,null,'ROW_MARKUP','UNAVAILABLE',{student_shape:11,native_calls:11,blocked:0},
        {pending:11,review:11,grid:11,parsed:0}],
      ['<div>暂无待批阅的作业</div>',60,'EMPTY_LABEL','AT_BOUNDARY'],
      ['<p>加载中...</p>',61,'LOADING_HINT','ROWS_EXPECTED'],
      ['<div>请先登录</div>',51,'LOGIN_HINT','BELOW_WINDOW'],
      ['<main>PRIVATE_PAYLOAD</main>',100,'OTHER_LAYOUT','OVER_CAPACITY'],
      ['<ul><li>A</li><li>B</li><li>C</li><li>D</li><li>E</li></ul>',null,'ROW_MARKUP','UNAVAILABLE',{list_rows:1,unmatched:1}],
      ['<table><tbody><tr><td colspan="10"><span>暂无数据</span></td></tr></tbody></table>',null,'ROW_MARKUP','UNAVAILABLE',
        {table_rows:1,empty_label:1,student_shape:0}],
      ['<table><tr><td>正在加载…</td></tr><tr hidden><td>暂无数据</td></tr><tr><td></td></tr></table>',null,'ROW_MARKUP','UNAVAILABLE',
        {table_rows:3,loading:1,hidden:1,blank:1,empty_label:0}],
      ['<input type="checkbox" name="selectAll">',null,'ROW_MARKUP','UNAVAILABLE',
        {table_rows:0,list_rows:0,indicators:1,student_shape:0}],
      ['<div role="row"><div role="cell">未提交</div></div>',null,'ROW_MARKUP','UNAVAILABLE',
        {role_rows:1,status_only:1,student_shape:0}],
      ['<ul><li><input type="checkbox"></li><li>PRIVATE_PAYLOAD</li><li>待批阅</li><li></li><li>未知操作</li></ul>',
        null,'ROW_MARKUP','UNAVAILABLE',{list_rows:1,indicators:1,student_shape:1,bound_links:0}],
      ['<div onclick="toMarkWork(this)">未知操作</div>',null,'ROW_MARKUP','UNAVAILABLE',
        {native_calls:1,list_rows:0,student_shape:0}],
      ['<table>'+'<tr><td>暂无记录</td></tr>'.repeat(101)+'</table>',null,'ROW_MARKUP','UNAVAILABLE',
        {table_rows:99,empty_label:99,limited:1}],
      ['<p>暂无数据</p><div role="progressbar"></div>',null,'MIXED_HINTS','UNAVAILABLE'],
      ['<p hidden>暂无数据</p><pre>请先登录</pre>',null,'UNCLASSIFIED','UNAVAILABLE'],
      ['<input type="hidden" name="totalcount" value="76"><input type="hidden" name="total" value="87">',null,'UNCLASSIFIED','CONFLICT']
    ]){
      bodyProbe=markup;
      reportedTotal=total;
      pagerReadLog.length=0;
      await assert.rejects(navigate({...onlyArgs,roster_page:4}),e=>{
        assert.equal(e.code,'ASSIGNMENT_TARGET_MISMATCH');
        assert.equal(e.review_probe?.roster_cause,'NO_NATIVE_ROWS');
        const {row_signals,precheck,unresolved_state,row_keys,...shape}=e.review_probe.page_shape;
        assert.deepEqual(shape,{layout,cardinality,position:'LAST',active:'ABSENT'});
        if(rowFacts){
          for(const [key,value] of Object.entries(rowFacts))assert.equal(row_signals?.[key],value,key);
          assert.ok(Object.values(row_signals).every(n=>Number.isInteger(n) && n>=0 && n<=99));
        }else assert.equal(row_signals,undefined);
        if(precheck){
          assert.equal(precheck.pending+precheck.graded+precheck.unknown,row_signals.student_shape);
          assert.equal(precheck.review+precheck.view+precheck.other,row_signals.student_shape);
          assert.equal(Object.values(precheck).slice(6).reduce((a,b)=>a+b),row_signals.student_shape);
          for(const [key,value] of Object.entries(diagnosis||{}))assert.equal(precheck[key],value,key);
        }else assert.equal(diagnosis,undefined);
        if(states){
          assert.equal(Object.values(unresolved_state).slice(0,11).reduce((a,b)=>a+b),precheck.unknown);
          assert.equal(Object.values(unresolved_state).slice(11,14).reduce((a,b)=>a+b),precheck.unknown);
          for(const [key,value] of Object.entries(states))assert.equal(unresolved_state[key],value,key);
        }else if(!precheck?.unknown)assert.equal(unresolved_state,undefined);
        if(counts)assert.deepEqual(row_keys,counts);
        else if(!unresolved_state?.finished)assert.equal(row_keys,undefined);
        else assert.ok(Object.values(row_keys).every(n=>n===0));
        assert.doesNotMatch(JSON.stringify(e.review_probe),/96100|97100|970000|opaque|workanswerid=|uid=|not-the-provider|已完成|已批阅|已提交|已退回|查看|样例|未提交|批阅|5111151|8111100|PRIVATE_PAYLOAD|4111151|测试甲|暂无|https?:/);
        return true;
      });
      assert.deepEqual(pagerReadLog,['GET:FIRST','GET:FOURTH']);
      assert.equal(previewHits,0);
    }
    // Existing identity and native action gates are still the sole authority.
    // A mixed fragment may only expose the previously eligible pending subset.
    reportedTotal=null;
    for(const [body,expected] of [[waiting,11],[batch(3,'待批阅','批阅')+viewRows,3]]){
      bodyProbe=body;
      pagerReadLog.length=0;
      const result=await navigate({...onlyArgs,roster_page:4});
      assert.equal(result.roster.native_rows.length,expected);
      assert.equal(result.roster.visible_pending.length,expected);
      assert.equal(result.roster.pagination.refusal_shape,undefined);
      assert.equal(result.dynamic_evidence.bootstrap.requested_page.verified,1);
      assert.deepEqual(pagerReadLog,['GET:FIRST','GET:FOURTH']);
      assert.equal(previewHits,0);
    }
    omitRows=false;
    currentEcho=2;
    await assert.rejects(navigate({...onlyArgs,class_name:'not-bound'}),e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    assert.equal(previewHits,0);
    const prior=pagerReadLog.length;
    emitted=actual.replace('courseid=121','courseid=123');
    // The same pre-GET refusal used to cover both a missing page proof
    // and a failed selected-row lookup on the first page.
    for(const [request,stop] of [[onlyArgs,'PAGE_UNVERIFIED'],
        [{...filteredArgs,read_only_row:first.roster.visible_pending[0].read_only_row},'ROW_UNBOUND']]){
      await assert.rejects(navigate(request),e=>{
        assert.equal(e.code,'ASSIGNMENT_TARGET_MISMATCH');
        assert.equal(e.review_probe?.stage,'ROSTER_CAPTURE');
        assert.deepEqual(e.review_probe.capture,{gate:'BINDING',stop});
        assert.equal(e.review_probe.closed,1);
        assert.doesNotMatch(JSON.stringify(e.review_probe),/https?:|PRIVATE_PAYLOAD|5111151|测试甲/);
        return true;
      });
      assert.equal(previewHits,0);
    }
    assert.equal(pagerReadLog.length,prior);
    emitted=actual;
    assert.deepEqual(kinds,[]);
    assert.deepEqual(outsiders,[]);
    const unchanged=await navigate({...filteredArgs,roster_page:2});
    assert.equal(unchanged.answer_preview.display_name,'测试乙');
    assert.ok(kinds.length>0);
    kinds.length=0;
    assert.equal(previewHits,1);
    assert.equal(context.pages().length,1);
    const readers=require('../../services/chaoxing-browser/readers.cjs');
    const answerReads=[];
    await context.route(nativeDestination,r=>{
      answerReads.push(r.request().method());
      return r.fulfill({contentType:'text/html; charset=utf-8',body:
        '<h1>循环作业</h1><span>Python 1班</span><span>测试甲</span>'+
        '<input type="hidden" name="courseid" value="121"><input type="hidden" name="cpi" value="322">'+
        '<input type="hidden" name="workid" value="3000333"><input type="hidden" name="clazzid" value="76543219">'+
        '<input type="hidden" name="workAnswerId" value="4111151"><div class="questionLi">'+
        '<h3 class="question-title">列出结果</h3><div class="student-answer"><pre>print(13)</pre></div></div>'});
    });
    const dual=await navigate({...filteredArgs,read_only_row:first.roster.visible_pending[0].read_only_row});
    assert.equal(dual.roster.selected_row,first.roster.visible_pending[0].read_only_row);
    assert.equal(dual.answer_preview.write_enabled,false);
    assert.deepEqual(answerReads,['GET']);
    await assert.rejects(navigate({...filteredArgs,read_only_row:'a'.repeat(64)}));
    assert.deepEqual(answerReads,['GET']);
    await context.unroute(scriptURL);
    await context.route(scriptURL,r=>r.fulfill({contentType:'application/javascript',body:
      'function toMarkWork(obj){window.open(obj.getAttribute("data"))}'+
      'function initialRoster(){var xhr=new XMLHttpRequest();xhr.open("GET","'+actual+'");xhr.send()}initialRoster();'}));
    let injectDuplicate=false;
    await context.unroute(nativeDestination);
    let mutation='';
    const activeCalls=[], sideEffects=[];
    await context.route('**/fixture/review-write',r=>{sideEffects.push('write');return r.abort();});
    await context.route('**/danger',r=>{sideEffects.push('unexpected');return r.abort();});
    const officialJS=host+'/mooc2-ans/work/js/teacherEntry.js';
    await context.route(officialJS,r=>r.fulfill({contentType:'application/javascript',body:'function updateObjectiveScore(num,max,status){document.getElementById("score"+num).value=status==="right"?String(max):"0";}function markScoreItem(){}function markAction(){throw new Error("Never submit during preflight")}'}));
    await context.route(nativeDestination,r=>{
      activeCalls.push(r.request().method());
      return r.fulfill({headers:{'Content-Security-Policy':"object-src 'none'","Content-Type":"text/html; charset=utf-8"},body:
        mutation+'<script src="'+officialJS+'"></script><input type="hidden" name="courseid" value="121"><input type="hidden" name="clazzid" value="76543219">'+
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
    const boundRead=async()=>navigate({...openingArgs,view:'review_roster_readonly'});
    assert.equal((await boundRead()).answer_preview.review_binding,undefined);
    const identityBadge='<span>测试甲</span>';
    mutation=identityBadge;
    const fresh=(await boundRead()).answer_preview;
    assert.match(fresh.review_binding,/^[a-f0-9]{64}$/);
    assert.notEqual(fresh.review_binding,fresh.snapshot_id);
    mutation=identityBadge+'<span hidden>shift</span>';
    const changed=(await boundRead()).answer_preview;
    assert.notEqual(changed.review_binding,fresh.review_binding);
    mutation='';
    activeCalls.length=0;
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
    mutation=identityBadge;
    const submission=await navigate({...openingArgs,view:'review_native_grade'});
    assert.equal(submission.official_action_count,1,JSON.stringify(submission.control_probe));
    const officialTab=await readers.selectById(context.pages(),submission.page_id);
    assert.equal(submission.prepared,false);
    assert.equal(submission.submitted,false);
    assert.equal(await officialTab.evaluate(()=>typeof window.markAction),'function');
    // Engine.encode serializes snapshots with sort_keys=True before prepare.
    const originalReceipt=submission.source_binding;
    assert.equal(originalReceipt.review_binding,fresh.review_binding);
    const sortedReceipt=JSON.parse(JSON.stringify(originalReceipt,(_,x)=>x && x.constructor===Object ?
      Object.fromEntries(Object.entries(x).sort(([a],[b])=>a.localeCompare(b))) : x));
    assert.notDeepEqual(Object.keys(originalReceipt.source_context),Object.keys(sortedReceipt.source_context));
    assert.equal(await bridge.assertNativeReview(officialTab,context,sortedReceipt),true);
    assert.equal((await bridge.inspect(officialTab,context,'teacher')).native_receipt_required,true);
    assert.deepEqual(activeCalls,['GET','GET']);
    await assert.rejects(bridge.assertNativeReview(officialTab,context,{...submission.source_binding,account:'wrong'}));
    assert.deepEqual(sideEffects,[]);
    assert.deepEqual(kinds,[]);
    assert.deepEqual(outsiders,[]);
    assert.equal(await page.evaluate(()=>typeof WebSocket),'function');
    await officialTab.close();
    injectDuplicate=true;
    const tainted=await navigate({...openingArgs,view:'review_native_grade'});
    assert.equal(tainted.control_probe.phase,'PROVIDER_CALLBACKS');
    assert.equal(tainted.control_probe.closed,1);
    assert.equal(tainted.submitted,false);
    assert.equal(tainted.page_id,undefined);
    assert.deepEqual(sideEffects,[]);
    assert.deepEqual(kinds,[]);
    assert.deepEqual(outsiders,[]);
    assert.equal(context.pages().length,1);
    console.log('END_TO_END_ROSTER_ONLY_OK');
 }finally{await browser.close();}
})().catch(e=>{console.error(e.stack);process.exitCode=1;});
