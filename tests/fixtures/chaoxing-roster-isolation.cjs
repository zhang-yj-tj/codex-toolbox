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
    for(const [markup,total,layout,cardinality,rowFacts] of [
      ['',null,'UNCLASSIFIED','UNAVAILABLE'],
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
        const {row_signals,...shape}=e.review_probe.page_shape;
        assert.deepEqual(shape,{layout,cardinality,position:'LAST',active:'ABSENT'});
        if(rowFacts){
          for(const [key,value] of Object.entries(rowFacts))assert.equal(row_signals?.[key],value,key);
          assert.ok(Object.values(row_signals).every(n=>Number.isInteger(n) && n>=0 && n<=99));
        }else assert.equal(row_signals,undefined);
        assert.doesNotMatch(JSON.stringify(e.review_probe),/PRIVATE_PAYLOAD|4111151|测试甲|暂无|https?:/);
        return true;
      });
      assert.deepEqual(pagerReadLog,['GET:FIRST','GET:FOURTH']);
      assert.equal(previewHits,0);
    }
    reportedTotal=null;
    omitRows=false;
    currentEcho=2;
    await assert.rejects(navigate({...onlyArgs,class_name:'not-bound'}),e=>e.code==='ASSIGNMENT_SELECTION_REQUIRED');
    assert.equal(previewHits,0);
    const prior=pagerReadLog.length;
    emitted=actual.replace('courseid=121','courseid=123');
    await assert.rejects(navigate(onlyArgs),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH');
    assert.equal(pagerReadLog.length,prior);
    emitted=actual;
    assert.deepEqual(kinds,[]);
    assert.deepEqual(outsiders,[]);
    const unchanged=await navigate({...filteredArgs,roster_page:2});
    assert.equal(unchanged.answer_preview.display_name,'测试乙');
    assert.ok(kinds.length>0);
    assert.equal(previewHits,1);
    assert.equal(context.pages().length,1);
    console.log('END_TO_END_ROSTER_ONLY_OK');
 }finally{await browser.close();}
})().catch(e=>{console.error(e.stack);process.exitCode=1;});
