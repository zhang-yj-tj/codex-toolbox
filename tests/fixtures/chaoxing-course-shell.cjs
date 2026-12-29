'use strict';
// Synthetic authenticated pages; every request is intercepted, no school account.
const assert = require('node:assert/strict');
const {chromium} = require(process.argv[2]);
process.env.CHAOXING_MENU_RECEIPT_DIR=require('node:path').join(require('node:path').dirname(process.argv[4]),'receipts');
const bridge = require('../../services/chaoxing-browser/bridge.cjs');
(async()=>{
  const fs=require('node:fs'),path=require('node:path'),sandbox=path.dirname(process.argv[4]),hits=[];
  let course,portal,shell,destination,scenario='OK',other=0;
  let teacher,observedLanding;
  const type='text/html; charset=utf-8';
  const server=require('node:https').createServer({key:fs.readFileSync(path.join(sandbox,'key')),cert:fs.readFileSync(path.join(sandbox,'cert'))},(req,res)=>{
    const url='https://'+req.headers.host+req.url;
    if(url===course){hits.push('ENTRY');res.writeHead(302,{location:scenario==='RELATIVE'?destination.slice(new URL(course).origin.length):destination});return res.end();}
    if(url===portal){res.setHeader('Content-Type','text/html');return res.end('<iframe src="'+shell+'"></iframe>');}
    if(url===new URL(shell).origin+'/proof-fixture.js'){
      res.setHeader('Content-Type','text/javascript');
      return res.end('function inert(){const x=params.get("samplePaddingChoice");if(x) view.toggleClass("private");}'+
        'function inertWrite(){post({deleteCourseSetting:true})}');
    }
    if(url===shell){res.setHeader('Content-Type','text/html; charset=utf-8');return res.end('<div class=active>我教的课</div><li><span>教</span><a href="'+course+'">Fixture</a></li><script src="/proof-fixture.js"></script>');}
    if(req.url==='/mooc2-ans/js/optional-fixture.js'){
      assert.equal(req.method,'GET');assert.equal(req.headers.cookie,undefined);assert.equal(req.headers.authorization,undefined);
      hits.push('OPTIONAL');
      const mode=scenario.slice('STRUCTURE_PROBE_RETRY_'.length);
      if(mode==='GONE'){res.writeHead(410);return res.end();}
      if(mode==='MISSING'){res.writeHead(404);return res.end();}
      if(mode==='AUTH'){res.writeHead(401);return res.end();}
      if(mode==='DEFERRED'){res.writeHead(503,{'Retry-After':'120'});return res.end();}
      if(mode==='RATE'){res.writeHead(429);return res.end();}
      if(mode==='FAIL' || hits.filter(v=>v==='OPTIONAL').length===1){
        res.writeHead(503,{'Set-Cookie':['caseSample','synthetic; Secure; Path=/'].join('=')});
        return res.end();
      }
      res.setHeader('Content-Type','application/javascript');
      return res.end('const inertFixture=1;');
    }
    if(req.url.startsWith('/mooc2-ans/js/public-case-')){
      hits.push('CASE');
      assert.equal(req.method,'GET');assert.equal(req.headers.cookie,undefined);assert.equal(req.headers.authorization,undefined);
      res.setHeader('Content-Type','application/javascript');
      res.setHeader('Set-Cookie',['_uid=synthetic; HttpOnly; Secure; Path=/; Domain=.xuexitong.com',
        'caseSample=isolated; Secure; SameSite=None; Path=/']);
      if(req.url.endsWith('-1.js'))return res.end("fetch('/blocked-action',{method:'POST'});");
      if(req.url.endsWith('-2.js'))res.statusCode=403;
      if(req.url.endsWith('-3.js'))res.setHeader('Content-Type','text/html');
      if(req.url.endsWith('-4.js'))return res.end('const x="</script>";');
      if(req.url.endsWith('-5.js'))return res.end(Buffer.from([255]));
      if(req.url.endsWith('-6.js'))return res.end('x'.repeat(769000));
      if(req.url.endsWith('-7.js')){res.writeHead(302,{location:'/blocked-next'});return res.end();}
      return res.end("document.querySelector('a').addEventListener('click',()=>{fetch('/blocked-action',{method:'POST'});});");
    }
    if(req.url.startsWith('/mooc2-ans/js/menu-fixture.js?v=2')){
      hits.push('ASSET');
      assert.equal(req.method,'GET');assert.equal(req.headers.cookie,undefined);assert.equal(req.headers.authorization,undefined);
      if(scenario==='STRUCTURE_PROBE_REDIRECT'){res.writeHead(302,{location:'/blocked-redirect'});return res.end();}
      res.setHeader('Content-Type',scenario==='STRUCTURE_PROBE_BAD'?'text/html':'application/javascript');
      if(scenario.startsWith('STRUCTURE_PROBE_NATIVE_')){
        let handler="document.querySelector('nav').addEventListener('click',function(){const u=document.querySelector('a').getAttribute('data-url');"+
          "const read=k=>document.getElementById(k)?.value,a=read('courseId'),c=read('cpi'),g=read('clazzid');"+
          "const frame=document.createElement('iframe');document.body.append(frame);"+
          "frame.src=u+'?courseid='+a+'&clazzid='+g+'&courseId='+a+'&classId='+g+'&clazzId='+g+'&cpi='+c+"+
          "'&enc='+read('enc')+'&openc='+read('openc')+'&t='+read('t')+'&ut='+read('ut')+'&userId='+read('userId')+'&enc2='+read('enc2');});";
        if(scenario.includes('NATIVE_ROLE_LIVE_')){
          const mode=scenario.slice('STRUCTURE_PROBE_NATIVE_ROLE_LIVE_'.length);
          const official=mode==='ACTION'?'delete':mode==='MISSING'?'undefined':'nativeCase';
          handler=handler.replace("read('ut')","selectMenuState()");
          handler="function selectMenuState(){const ut='local';return '"+official+"';}"+handler;
          if(mode==='SIDEEFFECT')handler=handler.replace('const frame=',"fetch('/blocked-write',{method:'POST'});const frame=");
          if(mode==='CLASS')handler=handler.replace("g=read('clazzid')","g='987654321'");
          if(mode==='EXTRA')handler=handler.replace("+'&userId='","+'&submit=1&userId='");
          if(mode==='SWAP')handler=handler.replace("read('userId')","'900000999'");
          if(mode==='MUTATED')handler=handler.replace("read('enc2')","'differentProof'");
          if(mode==='TWICE')handler=handler.replace("});","const extra=document.createElement('iframe');document.body.append(extra);extra.src=frame.src;});");
          if(mode==='UNUSED')handler=handler.replace("getAttribute('data-url')","dataset.url").replace("const frame=", "const frame=");
          return res.end(handler);
        }
        if(scenario.includes('NATIVE_ROLE_')&&!scenario.endsWith('_NONE'))handler=handler.replace("read('ut')","ut");
        if(scenario.endsWith('_MIX'))handler=handler.replace("+'&userId='","+'bad'+'&userId='");
        if(scenario.endsWith('_ALTER'))handler='ut=2;'+handler;
        if(scenario.endsWith('_MISSING'))handler=handler.replace("+'&openc='+read('openc')","+'&openc='+null");
        return res.end(handler);
      }
      if(scenario.startsWith('STRUCTURE_PROBE_ALIASES_')){
        const items=['courseid=100','clazzid=123456789','courseId=100','classId=123456789','clazzId=123456789','cpi=345',
          'enc=undefined','openc=null','t=undefined','ut=undefined','userId=undefined','enc2=undefined'];
        if(scenario.endsWith('_WRONG'))items[4]='clazzId=7654321';
        if(scenario.endsWith('_EXACT'))items[2]='courseid=100';
        if(scenario.endsWith('_EXTRA'))items[7]='submit=1';
        return res.end("document.querySelector('nav').addEventListener('click',function(){const u=document.querySelector('a').getAttribute('data-url');"+
          "const iframe=document.createElement('iframe'); document.body.append(iframe);iframe.src=u+'?"+items.join('&')+"';});");
      }
      if(scenario==='STRUCTURE_PROBE_ENCODED')
        return res.end("document.querySelector('nav').addEventListener('click',function(){const u=document.querySelector('a').getAttribute('data-url');"+
          "const iframe=document.createElement('iframe'); document.body.append(iframe);iframe.src=u+'?courseid=100&cpi=345&clazzid=123456789&enc=sensitive-marker%2Fprivate&sourceDummy=private';});");
      if(scenario==='STRUCTURE_PROBE_STORAGE')
        return res.end("if(document.cookie || localStorage.length || sessionStorage.length) throw Error('fixture-private');"+
          "localStorage.setItem('selected','fixture-only');sessionStorage.setItem('menu','local');document['coo'+'kie']=['temp','synthetic'].join('=');"+
          "document.querySelector('nav').addEventListener('click',function(e){const u=e.target.closest('a').getAttribute('data-url');"+
          "if(localStorage.getItem('selected')!=='fixture-only'||sessionStorage.getItem('menu')!=='local') throw Error('localStorage');"+
          "const frame=document.createElement('iframe');document.body.append(frame);frame.src=u+'?courseid=100&cpi=345&clazzid=123456789';"+
          "fetch('/blocked-action',{method:'POST'}).catch(()=>{});navigator.sendBeacon('/blocked-beacon','x');window.open('/blocked-popup');"+
          "const f=document.createElement('form');f.method='POST';f.action='/blocked-submit';document.body.append(f);f.submit();});");
      if(scenario==='STRUCTURE_PROBE_EXCEPTION')
        return res.end("document.querySelector('a').addEventListener('click',()=>{const p=document.querySelector('a').getAttribute('data-url');"+
          "const iframe=document.querySelector('#missing-control');iframe.src=p;});"+
          "window.addEventListener('load',()=>{document['coo'+'kie']=['fixture','value'].join('=');});"+
          "sensitivePrivateFn();");
      if(scenario.startsWith('STRUCTURE_PROBE_REPLAY_')){
        const site=scenario.endsWith('_SITE')?'other.invalid':new URL(shell).host;
        const tail=scenario.endsWith('_WRONG')?'?courseid=888&cpi=345':scenario.endsWith('_DUPLICATE')?
          '?courseid=100&courseid=100&cpi=345':scenario.endsWith('_UNKNOWN')?'?courseid=100&cpi=345&submit=1':'?courseid=100&cpi=345';
        return res.end("document.querySelector('a').addEventListener('click',function(){const path=this.getAttribute('data-url');"+
          "const iframe=document.createElement('iframe');document.body.append(iframe);iframe.src='https://"+site+"'+path+'"+tail+"';});");
      }
      return res.end("document.querySelector('a').addEventListener('click',function(){const u=this.getAttribute('data-url');"+
        "const a=document.getElementById('courseId').value,b=document.getElementById('cpi').value;"+
        "const iframe=document.createElement('iframe');document.body.append(iframe);"+
        "iframe.src='https://"+new URL(shell).host+
        "'+u+'?courseid='+a+'&cpi='+b;fetch('https://"+new URL(shell).host+"/blocked-action',{method:'POST'});window.open('/blocked-popup');});");
    }
    if(url.startsWith(new URL(shell).origin+'/mooc2-ans/work/list?')){
      assert.equal(req.method,'GET');
      hits.push('LIST');
      if(scenario==='STRUCTURE_PROBE_NATIVE_REDIRECT'){res.writeHead(302,{location:'/blocked-list-hop'});return res.end();}
      if(scenario==='STRUCTURE_PROBE_NATIVE_WRONG_TYPE'){res.writeHead(200,{'Content-Type':'text/plain'});return res.end('fixture');}
      if(scenario==='STRUCTURE_PROBE_NATIVE_HTML'){res.writeHead(200,{'Content-Type':'text/html'});return res.end('<input type=password>');}
      if(scenario.startsWith('STRUCTURE_PROBE_NATIVE_ROW_')){
        res.setHeader('Content-Type','text/html; charset=utf-8');
        const mode=scenario.slice('STRUCTURE_PROBE_NATIVE_ROW_'.length);
        if(mode==='LOADER')return res.end('<div class=pageDiv></div><script>fetch("/mooc2-ans/work/list")</script>');
        const topic=mode==='DIFFERENT'?'88':'51';
        const rowCourse=mode==='WRONG'?'900':'100';
        const selected=new URL(url).searchParams.has('selectClassid');
        const number=Number(new URL(url).searchParams.get('pages')||'1');
        const controls=mode==='GOOD'||mode==='FOREIGN'||mode==='DOUBLE'||mode==='WRITE'?
          '<input type=hidden id=courseid value="100"><input type=hidden id=cpi value="345">'+
          '<input type=hidden id=status value="-1"><input type=hidden id=v value="2">'+
          '<input type=hidden id=selectClassid value="'+(selected?'123456789':'0')+'">'+
          '<div class=banji_select_box><a class=banji_select_name onclick="showClass(this)"><span class=banji_select_name_text>'+
          (selected?'合成班级':'全部班级')+'</span></a><ul style="display:none"><li native-option="123456789" title="合成班级" onclick="chooseClass(this)">合成班级</li></ul></div>'+
          '<div class=pageDiv></div><script>'+
          'function showClass(n){n.nextElementSibling.style.display="block"} '+
          'function chooseClass(el){const n=el.getAttribute("native-option");const u="/mooc2-ans/work/list?courseid='+(mode==='FOREIGN'?'200':'100')+'&selectClassid="+n+"&cpi=345&status=-1&v=2&topicid=51";'+
          (mode==='DOUBLE'?'fetch(u);fetch(u);':mode==='WRITE'?'fetch(u,{method:"POST"});':'location.href=u;')+'}'+
          'document.querySelector(".pageDiv").innerHTML="<ul><li '+(number===1?'class=xl-active':'')+'>1</li><li '+(number===2?'class=xl-active':'')+'>2</li></ul>";'+
          'document.querySelector(".pageDiv").onclick=e=>location.href="/mooc2-ans/work/list?courseid=100&clazzid=0&cpi=345&recycle=0&pid=0&status=-1&pages="+e.target.innerText+"&size=12&selectClassid=123456789&search=&v=2&topicid=51&perspectiveType=2";'+
          '</script><input type=hidden id=clazzid value=0><input type=hidden id=recycle value=0><input type=hidden id=pid value=0>'+
          (number===1?'':'<input type=hidden id=size name=pageLength value=12><input type=search id=search value="">'):
          '<script>fetch("/blocked-action",{method:"POST"})</script><img src="/blocked-image">';
        const scope=selected?'123456789':'0';
        const payload='<input type=hidden id=topicid value="'+topic+'"><input type=hidden id=perspectiveType value="2">'+
          (mode==='DUP'?'<input type=hidden name=perspectiveType value="2">':'')+
          '<ul><li id=taskX><div class=list_li_content><p>临时示例待批作业</p><p>合成班级</p><span>4 待批</span></div>'+
          '<div><a class="jb_btn piyueBtn" href="/mooc2-ans/work/mark?courseid='+rowCourse+'&clazzid='+scope+'&id=777&cpi=345&evaluation=1&from=&v=2&prePageNum=1&topicid=51&perspectiveType=2&sampleScope=9">批阅</a></div></li></ul>'+
          (mode==='GOOD'?'<iframe src="/blocked-preview"></iframe>':'')+
          controls;
        return res.end(payload);
      }
      res.setHeader('Content-Type','text/html; charset=utf-8');
      return res.end('<ul><li id=q15><div class=list_li_content><p>特定题目</p><p>合成班级</p><span>4 待批</span></div>'+
        '<div><a class="jb_btn piyueBtn" href="/mooc2-ans/work/mark?courseid=100&clazzid='+scope+'&id=777&cpi=345&evaluation=1&from=&v=2&prePageNum=1">批阅</a></div></li></ul>'+
        '<script>fetch("/blocked-action",{method:"POST"})</script><img src="/blocked-image">');
    }
    if(url===teacher){
      hits.push('TEACHER');
      if(scenario==='LANDING_TWICE'){res.writeHead(302,{location:'/blocked-next'});return res.end();}
      if(scenario==='LANDING_ACCOUNT')res.setHeader('Set-Cookie','_uid=changed-fixture; Secure; Path=/; Domain=.xuexitong.com');
      res.setHeader('Content-Type',scenario==='LANDING_MIME'?'application/json':type);
      if(scenario.startsWith('STRUCTURE_')){
        const probeDoc='<nav><a href="javascript:void(0)" data-url="/mooc2-ans/work/list"><span>作业</span></a></nav>'+
          '<input type=hidden name="unrelated" value="fixture-only">'+
          '<script src="/mooc2-ans/js/menu-fixture.js?v=2"></script>'+
          '<script src="/mooc2-ans/js/post.js"></script><script src="/mooc2-ans/js/other.js?submit=1"></script>'+
          '<script src="https://bad.invalid/evil.js"></script><script>fetch("/blocked-script")</script>';
        const cases=['WRONG','UNKNOWN','SITE','DUPLICATE'];
        const replayCases=Object.fromEntries(cases.map(key=>['STRUCTURE_PROBE_REPLAY_'+key,probeDoc]));
        const witnesses='<input type=hidden id="clazzid" value="123456789">'+
          '<input type=hidden id="enc" value="nativeFixture0001"><input type=hidden id="openc" value="nativeFixture0002">'+
          '<input type=hidden id="t" value="1716000000012"><input type=hidden id="ut" value="1">'+
          '<input type=hidden id="userId" value="900000123"><input type=hidden id="enc2" value="nativeFixture0003">';
        const scopes={STRUCTURE_PROBE_NATIVE_OK:probeDoc+witnesses,
          ...Object.fromEntries(['GOOD','DIFFERENT','DUP','WRONG','LOADER','FOREIGN','DOUBLE','WRITE'].map(mode=>['STRUCTURE_PROBE_NATIVE_ROW_'+mode,probeDoc+witnesses])),
          STRUCTURE_PROBE_NATIVE_REDIRECT:probeDoc+witnesses,STRUCTURE_PROBE_NATIVE_WRONG_TYPE:probeDoc+witnesses,
          STRUCTURE_PROBE_NATIVE_HTML:probeDoc+witnesses,
          STRUCTURE_PROBE_NATIVE_UID:probeDoc+witnesses.replace('900000123','900000999'),
          STRUCTURE_PROBE_NATIVE_HIDDEN:probeDoc+witnesses+'<input type=hidden id="ut" value="1">'};
        Object.assign(scopes,{
          STRUCTURE_PROBE_NATIVE_POST:probeDoc+'<form method=post action="/blocked-write">'+witnesses+'<button>Submit</button></form>',
          STRUCTURE_PROBE_NATIVE_MIXED:probeDoc+witnesses.replace('id="ut"','id="ut" name="write"'),
          STRUCTURE_PROBE_NATIVE_CASE:probeDoc+witnesses.replace('id="ut"','id="Ut"'),
          STRUCTURE_PROBE_NATIVE_DISABLED:probeDoc+witnesses.replace('id="ut"','id="ut" disabled'),
          STRUCTURE_PROBE_NATIVE_EMPTY:probeDoc+witnesses.replace('id="ut" value="1"','id="ut" value=""'),
          STRUCTURE_PROBE_NATIVE_LOST:probeDoc,
          STRUCTURE_PROBE_NATIVE_SHAPE:probeDoc+witnesses.replace('id="ut" value="1"','id="ut" value="fixture-private"')
        });
        const retried=Object.fromEntries(['OK','FAIL','GONE','MISSING','DEFERRED','RATE','AUTH'].map(mode=>
          ['STRUCTURE_PROBE_RETRY_'+mode,probeDoc+'<script src="/mooc2-ans/js/optional-fixture.js"></script>']));
        const roleFree=witnesses.replace('<input type=hidden id="ut" value="1">','');
        const roleCases={JOINED:'var ut="teacher";const url="?ut="+ut;',
          OBJECT:'const settings={ut:"private"};var ut="teacher";',
          BRANCH:'if(true){var ut="teacher";}else{var ut="student";}',
          LOCAL_ONLY:'function local(){var ut="student";}let ut="teacher";',
          TEMPLATE:'var ut="teacher";const msg=`ut=private`;',
          RUNTIME:'const sourceValue="t";var ut=sourceValue;',
          CHANGED:'var ut="student";</script><script>ut="teacher";',
          GETTER:'Object.defineProperty(window,"ut",{get(){fetch("/blocked-action");return "private";}});var z={ut:1};',
          GLOBAL:'var ut = "teacher";',NUMERIC:'const count=123;let ut=1;',PAIR:'var ut="t";var ut="t";',
          DYNAMIC:'var ut=choose();',COMMENT:'// var ut="t";',LOCAL:'function init(){var ut="t";}',
          NONE:'var ut=1;',MIX:'var ut="teacher";',ALTER:'var ut="teacher";',MISSING:'var ut="teacher";'};
        const liveModes=Object.fromEntries(['OK','SWAP','ACTION','SIDEEFFECT','CLASS','EXTRA','MISSING','MUTATED','TWICE'].map(k=>
          ['STRUCTURE_PROBE_NATIVE_ROLE_LIVE_'+k,probeDoc+roleFree+
            '<script>function stale(){/* &ut= */ const x=1;} // &ut=</script>']));
        const roles=Object.fromEntries(Object.entries(roleCases).map(([mode,inline])=>
          ['STRUCTURE_PROBE_NATIVE_ROLE_'+mode,probeDoc+roleFree+'<script>'+inline+'fetch("/blocked-inline",{method:"POST"}).catch(()=>{});</script>']));
        const layouts={...liveModes,...roles,...retried,...scopes,...Object.fromEntries(["SAME","WRONG","EXACT","EXTRA"].map(x=>["STRUCTURE_PROBE_ALIASES_"+x,probeDoc])),...replayCases,STRUCTURE_PROBE_ENCODED:probeDoc,STRUCTURE_PROBE_STORAGE:probeDoc,STRUCTURE_PROBE_EXCEPTION:probeDoc,STRUCTURE_PROBE:probeDoc,STRUCTURE_PROBE_REDIRECT:probeDoc,STRUCTURE_PROBE_BAD:probeDoc,
          STRUCTURE_PROBE_DUP:probeDoc+probeDoc,STRUCTURE_PROBE_MISMATCH:probeDoc.replace('work/list','work/delete'),
          STRUCTURE_PROBE_INERT:probeDoc.replace('javascript:void(0)','javascript:;'),
          STRUCTURE_PROBE_HIDDEN:probeDoc.replace('<nav>','<nav aria-hidden=true>'),
          STRUCTURE_PROBE_EMBED:'<object data="https://invalid.invalid/"></object>'+probeDoc,
          STRUCTURE_PROBE_LABEL:probeDoc.replace('</a>','sensitive-marker</a>'),
          STRUCTURE_PROBE_NOSRC:probeDoc.replaceAll('src=', 'data-src='),
          STRUCTURE_PROBE_COUNT:probeDoc.replace('</a>','<sup class="badge">12</sup></a>'),
          STRUCTURE_PROBE_DECORATION:probeDoc.replace('</a>','<span style="display:none">sensitive-marker</span></a>'),
          STRUCTURE_PROBE_HIDDEN_LABEL:probeDoc.replace('<span>','<span aria-hidden="true">'),
          STRUCTURE_PROBE_SECOND_LABEL:probeDoc.replace('</a>','<span>作业</span></a>'),
          STRUCTURE_PROBE_SIBLING:probeDoc.replace('</a>','<b>其他</b></a>'),
          STRUCTURE_PROBE_LINK_ACTION:probeDoc.replace('</a>','<button>12</button></a>'),
          STRUCTURE_PROBE_BATCH:probeDoc+Array.from({length:12},(_,j)=>'<script src="/mooc2-ans/js/public-case-'+(j+1)+'.js"></script>').join(''),
          STRUCTURE_PROBE_CLEANUP:probeDoc,
          STRUCTURE_PROBE_FORM:'<form>'+probeDoc+'</form>',
          STRUCTURE_SHELL:'<nav><a href="javascript:void(0)" data-url="/mooc2-ans/work/list?courseid=100&v=2"><span>作业</span></a>'+
            '<a href="javascript:void(0)"><span>章节</span></a></nav>'+
            '<input type=hidden id="clazzid" value="private"><script src="/static/menu.js?v=2"></script>'+
            '<script src="https://untrusted.invalid/private.js"></script>'+
            '<script>function neverRun(n){const address=n.getAttribute("data-url");const courseid=document.getElementById("courseId");'+
            'const cpi=document.getElementById("cpi");iframe.src=address+"&cpi="+cpi;}</script>',
          STRUCTURE_HOLDER:'<li data-url="https://mooc2-ans.xuexitong.com/mooc2-ans/work/list"><a href="javascript:privateFn()"><span>作业</span></a></li>'+
            '<script>if(false) fetch("/mooc2-ans/work/list?private=secret",{method:"POST"})</script>',
          STRUCTURE_DUPLICATE:'<a data-url="/mooc2-ans/work/list?courseid=100" href="#"><span>作业</span></a>'+
            '<div data-url="/mooc2-ans/work/list?courseid=100"></div>',
          STRUCTURE_SEPARATE:'<div data-url="/mooc2-ans/work/list?courseid=100&cpi=345&secret=private&save=1"></div>'+
            '<a href="javascript:void(0)"><span>作业</span></a>',
          STRUCTURE_DATA:'<ul role=menu><li data-url="/mooc2-ans/work/list?courseid=100&cpi=345&enc=private"><span>作业</span></li></ul>',
          STRUCTURE_JS:'<a href="javascript:void(0)" onclick="neverRun(this)"><span>作业</span></a><script>'+
            'function neverRun(){fetch("/mooc2-ans/work/list?private=1",{method:"POST"})}</script><iframe src="about:blank"></iframe>',
          STRUCTURE_PARTIAL:'<div><a href="/mooc2-ans/work/list?courseid=100">作业</a></div>',
          STRUCTURE_OTHER:'<a href="https://other.invalid/mooc2-ans/work/list?courseid=100&cpi=345">作业</a>',
          STRUCTURE_REPEATED:'<li data-href="/mooc2-ans/work/list?courseid=100&cpi=345&cpi=345">作业</li>',
          STRUCTURE_LINE:'<a href="#">Other</a>'.repeat(500)+'<a href="/mooc2-ans/work/list?courseid=100&cpi=345">作业</a>',
          STRUCTURE_WRONG:'<a href="/mooc2-ans/work/list?courseid=100&cpi=999">作业</a>'};
        return res.end('<!doctype html><title>Fixture</title><input type=hidden id="courseId" value="100">'+
          '<input type=hidden id="cpi" value="345">'+layouts[scenario]+'<img src="/blocked-image">'+
          '<iframe src="/blocked-frame"></iframe><script src="/blocked-script"></script><form method=POST action="/blocked-submit"></form>');
      }
      return res.end('<!doctype html><title>'+(scenario==='LANDING_TITLE'?'Other':'Fixture')+'</title>'+
        '<input type=hidden id="courseId" value="'+(scenario==='LANDING_ID'?'200':'100')+'"><input type=hidden id="cpi" value="345">'+
        '<a href="/mooc2-ans/work/list?courseid=100&cpi='+(scenario==='LANDING_WRONG_ROW'?'999':'345')+'">Private</a>'+
        '<script src="/blocked-script"></script><img src="/blocked-image"><iframe src="/blocked-frame"></iframe>'+
        '<form method=POST action="/blocked-submit"></form><script>window.open("/popup");document.forms[0].submit()</script>');
    }
    if(url!==destination){other++;res.writeHead(403);return res.end();}
    hits.push('LANDED');
    if(scenario.startsWith('LANDING') || scenario.startsWith('STRUCTURE_')){
      if(scenario==='LANDING_REPEAT'){
        res.writeHead(302,['Location',observedLanding,'Location',observedLanding]);return res.end();
      }
      if(scenario==='LANDING_BEFORE_ACCOUNT')res.setHeader('Set-Cookie','_uid=changed-fixture; Secure; Path=/; Domain=.xuexitong.com');
      res.writeHead(302,{location:observedLanding,...(scenario==='LANDING_REFRESH'?{refresh:'0;url=/blocked-next'}:{})});return res.end();
    }
    if(scenario==='SAME' || scenario==='EXTERNAL'){
      const local='/mooc-ans/mycourse/teachercourse?private=private';
      res.writeHead(302,{location:scenario==='SAME'?local:'https://external.invalid/private'});
      return res.end();
    }
    if(scenario==='MULTIPLE'){
      res.writeHead(200,['Content-Type','text/html','Content-Type','application/json','Refresh','0;url=/private',
        'Refresh','2;url=/private2','Content-Disposition','attachment; filename=private', 'Content-Encoding','identity']);
      return res.end('private');
    }
    if(scenario==='TOO_LARGE'){
      res.writeHead(200,{'Content-Type':type,'Content-Length':'2097153'});return res.end();
    }
    if(scenario==='REFRESH')res.setHeader('Refresh','0;url=/blocked-next');
    if(scenario==='ATTACHMENT')res.setHeader('Content-Disposition','attachment;filename=private');
    if(scenario==='ERROR'){res.writeHead(403,{'Content-Type':'text/plain'});return res.end('private');}
    if(scenario==='MORE'){res.writeHead(302,{location:'/blocked-next'});return res.end();}
    if(scenario==='ACCOUNT'){res.setHeader('Set-Cookie','_uid=changed-fixture; Secure; Path=/; Domain=.xuexitong.com');}
    const media={QUOTED:'text/html; charset="UTF-8"',PLAIN:'text/html',GBK:'text/html; charset=gbk',
      LEGACY:'text/html;charset=GB2312',GB18030:'text/html; charset=gb18030',DOUBLE:'text/html;charset=UTF-8; charset=utf-8',
      UTF8_ALIAS:'text/html; charset=utf8',SUFFIX:'text/html; charset=UTF-8; private=yes',
      MIME:'application/json',LATIN1:'text/html; charset=iso-8859-1'};
    res.setHeader('Content-Type',media[scenario]||type);
    if(scenario==='GZIP'){
      res.setHeader('Content-Encoding','gzip');
      return res.end(require('node:zlib').gzipSync('<html><title>Fixture</title><input type=hidden id="courseId" value="100">'+
        '<input type=hidden id="cpi" value="345"></html>'));
    }
    if(scenario==='CHUNKED')res.write('<!doctype html>');
    res.end('<!doctype html><title>Fixture</title><input type=hidden id="courseId" value="'+(scenario==='MISMATCH'?'200':'100')+'">'+
      '<input type=hidden id="cpi" value="345"><a href="/mooc2-ans/work/list?courseid=100&cpi=345">Private</a>'+
      '<img src="/blocked-image"><iframe src="/blocked-frame"></iframe><script src="/blocked-script"></script>'+
      '<form method=post action="/blocked-submit"><input type=submit></form><script>window.open("/blocked-popup");document.forms[0].submit();</script>');
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const port=server.address().port;
  const browser=await chromium.launch({executablePath:process.argv[3],headless:true,args:['--ignore-certificate-errors','--no-proxy-server','--disable-background-networking','--host-resolver-rules=MAP *.xuexitong.com 127.0.0.1:'+port+', MAP * ~NOTFOUND']});
  try{
    const context=await browser.newContext({ignoreHTTPSErrors:true,serviceWorkers:'block'});
    const source=await context.newPage();
    await source.route('**/favicon.ico',r=>r.abort());
      course='https://mooc1.xuexitong.com/course/isNewCourse?courseId=100&edit=true&v=2&cpi=345&pageHeader=-1&single=0';
      await context.addCookies([{name:'_uid',value:'900000123',domain:'.xuexitong.com',path:'/',secure:true}]);
      portal='https://i.xuexitong.com/base?t=course&folder=0';
      shell='https://mooc2-ans.xuexitong.com/visit/interaction';
      const pattern='/mooc-ans/mycourse/teachercourse';
        destination=new URL(course).origin+pattern+'?moocId=100&clazzid=678&edit=true&v=2&cpi=345&pageHeader=-1&sampleDisplayOption=1&test_flag_123=1&x=1&perspectiveType=0';
      const synthetic=destination;
      const observed=synthetic.replace('sampleDisplayOption=1&test_flag_123=1&x=1',
        'needVirtualApproved=0&mooc2HideHead=0&m=0');
      assert.notEqual(synthetic,observed);
      destination=observed;
      await source.goto(portal);
      const sourceId=(await bridge.inspect(source,context,'teacher')).page_id;
      const digest=require('node:crypto').createHash('sha256').update(course,'utf8').digest('hex');
      const pinned={new_page:true,page_id:sourceId,course_link_digest:digest};

      const probe=await bridge.navigationPage(context,[source],{role:'teacher',browser_mode:'background',operation:'browse',args:pinned});
      await assert.rejects(bridge.browse(probe,'teacher',pinned,'background'),e=>{
        const report=bridge.failure(e);
        assert.equal(report.code,'COURSE_REDIRECT_REFUSED',report.course_stage);
        assert.equal(report.redirect_shape.directHop,true);
        assert.equal(report.redirect_shape.sourceProof.frame,'UNIQUE');
        return true;
      });
      assert.deepEqual(hits,['ENTRY']);
      await probe.close();
      const original=synthetic;
      let request={...pinned,course_shell_only:true};
      const open=(args=request,role='teacher')=>bridge.navigationPage(context,[source],
        {role,browser_mode:'background',operation:'browse',args});
      const run=async()=>{
        hits.length=0;
        const isolated=await open();
        const result=await bridge.browse(isolated,'teacher',request,'background');
        assert.equal(isolated.isClosed(),true);
        assert.equal(result.write_enabled,false);
        assert.equal(result.course_shell.closed,true);
        assert.equal(source.url(),portal);
        assert.doesNotMatch(JSON.stringify(result),/private|fixture-only|sampleDisplay|https:|courseId=|345/i);
        return result.course_shell;
      };
      await assert.rejects(open({...request,url:course}));
      await assert.rejects(open({...request,course_shell_only:false}));
      await assert.rejects(open(request,'student'));
      const shellResult=await run();
      assert.deepEqual(hits,['ENTRY','LANDED'],JSON.stringify(shellResult));
      assert.equal(shellResult.stage,'SHELL_READ',JSON.stringify(shellResult));
      assert.equal(shellResult.assignments,'NATIVE');
      scenario='RELATIVE';
      assert.equal((await run()).stage,'SHELL_READ');
      assert.deepEqual(hits,['ENTRY','LANDED']);
      scenario='OK';
      const refused=async link=>{
        destination=link;
        const report=await run();
        assert.equal(report.shell_get,0);
        assert.deepEqual(hits,['ENTRY']);
        assert.doesNotMatch(JSON.stringify(report),/needVirtualApproved|mooc2HideHead|https:|fixture-only|private|sampleDisplayOption/);
      };
      for(const link of [synthetic,
        observed.replace('needVirtualApproved=0','needVirtualApproved=1'),
        observed.replace('mooc2HideHead=0','mooc2HideHead=1'),
        observed.replace('m=0','m=1'),observed.replace('m=0','x=0'),
        observed.replace('m=0','M=0'),observed.replace('m=0','m=0&m=0'),
        observed.replace('needVirtualApproved=0&mooc2HideHead=0','mooc2HideHead=0&needVirtualApproved=0'),
        observed.replace('mooc2HideHead=0&m=0','m=0&mooc2HideHead=0'),
        observed.replace('mooc2HideHead','mooc2HideHelp'),observed.replace('needVirtualApproved','needVirtualApprovez'),
        observed.replace('m=0','m=00'),observed.replace('m=0','m=false'),observed.replace('m=0','%6d=0'),
        observed.replace('m=0','m=0&'),observed+'&',observed+'&save=1',
        observed.replace('test_flag_123','post_flag_123').replace('mooc2HideHead','post_flag_123'),
        observed.replace('needVirtualApproved','deleteCourseSetting'),observed.replace('edit=true','edit=false'),
        observed.replace('cpi=345','cpi=123'),observed.replace('moocId=100','moocId=999'),observed.replace('clazzid=678','clazzid=0'),
        observed.replace('/mycourse/','/alias/../mycourse/'),observed.replace('mooc1.','other.'),observed.replace('teachercourse','deletecourse'),
        observed.replace('perspectiveType=0','perspectiveType=2')])await refused(link);
      const diagnostic=async (url,test)=>{
        destination=url;
        const report=await run();
        assert.deepEqual(hits,['ENTRY']);
        assert.equal(report.stage,'TARGET');
        assert.equal(report.shell_get,0);
        const checks=report.target_checks;
        assert.ok(checks);
        assert.equal(checks.extra.length,3);
        assert.equal(checks.positions.length,10);
        const {sources,option_label,...shape}=checks;
        if(option_label)assert.match(option_label,/^approve[a-z][A-Za-z]{11}$/);
        shape.extra=checks.extra.map(({rule_hits,...remaining})=>remaining);
        assert.ok(Object.values(shape).flatMap(v=>Array.isArray(v)?v:[v])
          .every(v=>typeof v==='boolean' || (v!==null && typeof v==='object' && Object.values(v).every(x=>typeof x==='boolean'))));
        assert.doesNotMatch(JSON.stringify(checks),/saveAction|deleteCourseSetting|test_flag|private|tokenCase|https:|345/);
        test(checks);
      };
      await diagnostic(original.replace('x=1','x=3'),checks=>{
        assert.equal(checks.extra[2].other_digit,true);assert.equal(checks.extra[2].boolean,false);
        assert.ok(checks.extra.every(k=>k.shape && k.digit));
        assert.ok(checks.positions.every(Boolean) && checks.course && checks.cpi && checks.origin && checks.options && checks.account);
      });
      await diagnostic(original.replace('test_flag_123','tokenCase_123'),checks=>assert.equal(checks.extra[1].secret,true));
      // The documented pair with another third key still fails before the shell.
      const pair=original.replace('sampleDisplayOption=1','needVirtualApproved=0').replace('test_flag_123=1','mooc2HideHead=0');
      const pairProbe=async (value,expected)=>{
        destination=value;
        const receipt=await run();
        assert.equal(receipt.stage,'TARGET');
        assert.equal(receipt.shell_get,0);
        assert.deepEqual(hits,['ENTRY']);
        assert.deepEqual(receipt.target_checks.public_pair,expected);
        assert.equal(receipt.target_checks.option_label,undefined);
        assert.doesNotMatch(JSON.stringify(receipt),/needVirtualApproved|mooc2HideHead|needVirtualApprovez|mooc2HideHelp|courseId=|https:|345/i);
      };
      const linked={first_name:true,second_name:true,first_off:true,second_off:true,third_documented:false};
      await pairProbe(pair,{...linked,third_key:'x',third_zero:false,third_one:true});
      await pairProbe(pair.replace('x=1','q=0'),{...linked,third_key:'q',third_zero:true,third_one:false});
      for(const malformed of ['X=0','xx=1','x=1&x=0','X=1&x=0','x=2','x=','x=01','x=private','7=1','x=1&other=0'])
        await pairProbe(pair.replace('x=1',malformed),undefined);
      await pairProbe(pair.replace('needVirtualApproved=0','needVirtualApproved=1'),{...linked,first_off:false});
      await pairProbe(pair.replace('mooc2HideHead=0','mooc2HideHead=1'),{...linked,second_off:false});
      await pairProbe(pair.replace('needVirtualApproved','needVirtualApprovez'),{...linked,first_name:false,first_off:false});
      await pairProbe(pair.replace('mooc2HideHead','mooc2HideHelp'),{...linked,second_name:false,second_off:false});
      for(const bad of [pair.replace('cpi=345','cpi=123'),pair.replace('moocId=100','moocId=123'),pair+'&extra=0',
          pair.replace('x=1','x=8'),pair.replace('edit=true','edit=false'),pair.replace('perspectiveType=0','perspectiveType=2')])
        await pairProbe(bad,undefined);
      const selected=source.frames().find(f=>f.url()===shell);
      await selected.locator('.active').evaluate(el=>el.classList.remove('active'));
      await pairProbe(pair,undefined);
      await refused(observed);
      await selected.locator('div').first().evaluate(el=>el.classList.add('active'));
      const refusedName='approvedPanelNumber';
      const withName=original.replace('sampleDisplayOption',refusedName);
      await diagnostic(withName,checks=>{
        assert.equal(checks.option_label,refusedName);
        assert.deepEqual(checks.extra[0].rule_hits,[['APPROVE','PREFIX']]);
        assert.ok(checks.extra[0].denied && checks.sources.selected && checks.sources.card);
      });
      for(const bad of ['approvedTokenHolder','approvedPrivateRole','approvedCookieValue','approvedPanelApiKey',
          'approvedPanelGuest2','approvePanelExampl','approvePANELTESTING','approvepanelexample','approvedUserControl',
          'approvedSecretScope','approvedNonceObject','approvedSaveProduct','approvePanelExample','deleteCourseSetting']){
        destination=original.replace('sampleDisplayOption',bad);
        const report=await run();
        assert.equal(report.shell_get,0);
        assert.deepEqual(hits,['ENTRY']);
        assert.equal(report.target_checks?.option_label,undefined);
        assert.ok(!JSON.stringify(report).includes(bad));
      }
      for(const bad of [withName.replace('cpi=345','cpi=123'),withName.replace('moocId=100','moocId=888'),
          withName.replace('x=1','x=3'),withName.replace('test_flag_123','post_flag_123'),
          withName.replace('sample','other').replace('test_flag_123',refusedName),withName+'&more=1']){
        destination=bad;
        const report=await run();
        assert.equal(report.shell_get,0);
        assert.deepEqual(hits,['ENTRY']);
        assert.ok(!JSON.stringify(report).includes(refusedName));
      }
      await diagnostic(original.replace('sampleDisplayOption','deleteCourseSetting'),checks=>{
        assert.equal(checks.extra[0].action,true);
        assert.deepEqual(checks.extra[0].rule_hits,[['DELETE','WORD']]);
        assert.equal(checks.sources.same_origin_script,true);
        assert.ok(checks.sources.loaded.includes('WRITE_NEAR'));
      });
      await diagnostic(original.replace('sampleDisplayOption','samplePaddingChoice'),checks=>{
        assert.deepEqual(checks.extra[0].rule_hits,[['ADD','INSIDE']]);
        assert.equal(checks.sources.same_origin_script,true);
        assert.ok(checks.sources.loaded.includes('PARAM_READ'));
        assert.ok(!checks.sources.loaded.includes('WRITE_NEAR'));
        assert.doesNotMatch(JSON.stringify(checks),/samplePaddingChoice|proof-fixture|toggleClass|inertWrite/);
      });
      await diagnostic(original.replace('sampleDisplayOption','saveCourseTokenCase'),checks=>{
        assert.equal(checks.sources,undefined);
        assert.equal(checks.extra[0].secret,true);
      });
      await diagnostic(original.replace('sampleDisplayOption','samplePaddingChoice').replace('cpi=345','cpi=123'),
        checks=>assert.equal(checks.sources,undefined));
      await diagnostic(original.replace('test_flag_123','test-flag-123'),checks=>{assert.equal(checks.extra[1].shape,false);assert.ok(checks.extra[1].length_match && checks.extra[1].hyphen && checks.extra[1].number_in_key)});
      await diagnostic(original.replace('perspectiveType=0','perspectiveType=3'),checks=>assert.equal(checks.perspective_other_digit,true));
      await diagnostic(original.replace('clazzid=678','clazzid=0'),checks=>assert.equal(checks.class_positive,false));
      await diagnostic(original.replace('edit=true','edit=false'),checks=>assert.equal(checks.options,false));
      await diagnostic(original.replace('moocId=100','moocId=101'),checks=>assert.equal(checks.course,false));
      await diagnostic(original.replace('cpi=345','cpi=567'),checks=>assert.equal(checks.cpi,false));
      await diagnostic(original.replace('/mycourse/','/mycourse/./'),checks=>assert.equal(checks.location_exact,false));
      await diagnostic(original.replace('x=1','v=1'),checks=>assert.equal(checks.unique,false));
      await diagnostic(original+'&more=1',checks=>assert.equal(checks.count,false));
      for(const value of [original.replace('/mycourse/','/alias/../mycourse/'),
        original.replace('/mycourse/','/mycourse/./'),original.replace('mooc1.','MOOC1.'),
        original.replace('.com/','.com:443/'),original.replace('sampleDisplayOption','deleteCourseSetting'),original.replace('cpi=345','cpi=123'),
        original.replace('moocId=100','moocId=101'),original.replace('test_flag_123','post_flag_123'),
        original.replace('test_flag_123','sampleDisplayOption'),original+'&save=1',original.replace('mooc1.','other.'),
        original.replace('teachercourse','deletecourse'),original.replace('x=1','x=2'),original.replace('x=1','%78=1')]){
        destination=value;
        const r=await run();
        assert.equal(r.shell_get,0);
        assert.deepEqual(hits,['ENTRY']);
      }
      destination=observed;
      const assertShape=async (mode,accepted,expected)=>{
        scenario=mode;
        const result=await run();
        assert.deepEqual(hits,['ENTRY','LANDED']);
        assert.equal(result.shell_get,1);
        assert.equal(result.html,Number(accepted));
        assert.equal(result.stage,accepted?'SHELL_READ':'RESPONSE',JSON.stringify(result));
        const receipt=result.response_probe;
        for(const [name,value] of Object.entries(expected))assert.equal(receipt[name],value,mode+'/'+name);
        assert.doesNotMatch(JSON.stringify(receipt),/https:|private|fixture|courseid|perspectiveType|345|filename|\/blocked/i);
      };
      await assertShape('PLAIN',true,{http_class:2,status:200,type:'HTML',charset:'ABSENT',length:'BELOW_LIMIT',encoding:'ABSENT'});
      await assertShape('QUOTED',true,{charset:'UTF8',type_allowed:true});
      await assertShape('GZIP',true,{encoding:'GZIP',charset:'UTF8',length:'BELOW_LIMIT'});
      await assertShape('CHUNKED',true,{length:'ABSENT',type_allowed:true});
      for(const [label,charset] of [['LEGACY','GB2312'],['GBK','GBK'],['GB18030','GB18030'],['LATIN1','LATIN1'],
          ['DOUBLE','MULTIPLE'],['UTF8_ALIAS','UTF8_ALIAS'],['SUFFIX','UTF8']])
        await assertShape(label,false,{type:'HTML',charset,type_allowed:false});
      await assertShape('MIME',false,{type:'JSON',type_allowed:false});
      await assertShape('TOO_LARGE',false,{length:'OVER_LIMIT'});
      await assertShape('REFRESH',false,{refresh:'ONE',disposition:'ABSENT'});
      await assertShape('ATTACHMENT',false,{disposition:'ONE'});
      await assertShape('ERROR',false,{http_class:4,status:403,type:'TEXT'});
      await assertShape('SAME',false,{status:302,http_class:3,location:'ONE',same_origin:true,teacher_shell:true,teacher_landing:false});
      await assertShape('EXTERNAL',false,{status:302,location:'ONE',same_origin:false,teacher_landing:false});
      teacher='https://mooc2-ans.xuexitong.com/mooc2-ans/mycourse/tch?courseid=100&clazzid=123456789&cpi=345&enc='+
        'd'.repeat(32)+'&t=1000000000000&pageHeader=-1&v=2&hideHead=0&perspectiveType=';
      observedLanding=teacher;
      scenario='LANDING';
      const verified=await run();
      assert.equal(verified.stage,'SHELL_READ',JSON.stringify(verified));
      assert.equal(verified.title,'MATCH');assert.equal(verified.assignments,'NATIVE');
      assert.equal(verified.landing_get,1);assert.equal(verified.landing_probe.status,200);
      assert.deepEqual(hits,['ENTRY','LANDED','TEACHER']);
      assert.equal(verified.response_probe.landing_bound,true);
      assert.doesNotMatch(JSON.stringify(verified),/https:|enc=|d{16}|private|fixture-only|345/i);
      assert.equal(verified.landing_structure.work.bound,1);
      for(const [mode,feature] of [['STRUCTURE_DATA','data_url'],['STRUCTURE_JS','inline_path'],
          ['STRUCTURE_PARTIAL','missing'],['STRUCTURE_OTHER','foreign'],['STRUCTURE_REPEATED','conflict'],
          ['STRUCTURE_LINE','beyond_limit'],['STRUCTURE_WRONG','conflict']]){
        scenario=mode;
        const proof=await run();
        assert.deepEqual(hits,['ENTRY','LANDED','TEACHER']);
        assert.equal(proof.stage,'LANDING_UNCONFIRMED');
        assert.equal(proof.assignments,'ABSENT');
        assert.equal(proof.identity,'BOUND_FIELDS');
        assert.equal(proof.landing_structure.work[feature],1);
        assert.equal(proof.landing_structure.work.label,1);
        assert.deepEqual(proof.landing_structure.controls.length,1);
        assert.doesNotMatch(JSON.stringify(proof),/https:|other.invalid|enc=|private|neverRun|data-url|blocked-frame|345|courseid=|作业/i);
        assert.equal(other,0);
      }
      for(scenario of ['STRUCTURE_SHELL','STRUCTURE_HOLDER','STRUCTURE_DUPLICATE','STRUCTURE_SEPARATE']){
        const receipt=await run();
        assert.deepEqual(hits,['ENTRY','LANDED','TEACHER']);
        assert.equal(other,0);
        assert.equal(receipt.stage,'LANDING_UNCONFIRMED');
        assert.equal(receipt.assignments,'ABSENT');
        const hint=receipt.landing_structure.work_source;
        assert.equal(hint.fetched,0);
        assert.doesNotMatch(JSON.stringify(hint),/https:|private|secret=|xuexitong|\b345\b|neverRun|data-url|courseid=|作业/i);
        if(scenario==='STRUCTURE_SHELL'){
          assert.equal(hint.route,'UNIQUE');
          assert.equal(hint.label_link,'SAME_CONTROL');
          assert.equal(hint.target.carrier,'ANCHOR');
          assert.equal(hint.target.path_style,'ROOT_RELATIVE');
          assert.equal(hint.target.path_exact,true);
          assert.equal(hint.target.site,'TEACHER');
          assert.equal(hint.target.menu,true);
          assert.equal(hint.target.scope.course,'MATCH');
          assert.equal(hint.target.scope.cpi,'ABSENT');
          assert.equal(hint.hidden.cpi,'ID');assert.equal(hint.hidden.class,'ID');
          assert.equal(hint.inline.data_read,1);assert.equal(hint.inline.cpi_join,1);
          assert.equal(hint.inline.frame_target,1);
          assert.equal(hint.declarations.menu_path,1);
          assert.equal(hint.declarations.untrusted,2);
          assert.equal(hint.handler,'INERT');
        } else if(scenario==='STRUCTURE_HOLDER'){
          assert.equal(hint.label_link,'ANCESTOR');
          assert.equal(hint.target.path_style,'HTTPS');
          assert.equal(hint.target.site,'TEACHER');
          assert.equal(hint.target.header_only,true);
          assert.equal(hint.inline.write_near,1);assert.equal(hint.handler,'CALL');
        } else if(scenario==='STRUCTURE_DUPLICATE'){
          assert.equal(hint.route,'MULTIPLE');
          assert.equal(hint.target,undefined);
        } else {
          assert.equal(hint.label_link,'SEPARATE');
          assert.equal(hint.target.auth_key,true);
          assert.equal(hint.target.action_key,true);
        }
      }
      scenario='STRUCTURE_PROBE';
      const plainProbe=await run();
      assert.equal(plainProbe.menu_probe,undefined);
      assert.deepEqual(hits,['ENTRY','LANDED','TEACHER']);
      await assert.rejects(open({...pinned,assignment_menu_probe:true}));
      await assert.rejects(open({...request,assignment_menu_probe:false}));
      await assert.rejects(open({...request,assignment_menu_probe:true},'student'));
      request={...request,assignment_menu_probe:true};
      const tested=await run();
      assert.equal(tested.stage,'LANDING_UNCONFIRMED');
      assert.equal(tested.assignments,'ABSENT');
      assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET'],JSON.stringify(tested.menu_probe));
      assert.equal(tested.menu_probe.stage,'STATIC_ONLY',JSON.stringify(tested.menu_probe));
      assert.equal(tested.menu_probe.linked,1);
      assert.equal(tested.menu_probe.received,1);
      assert.equal(tested.menu_probe.eligible,1);
      assert.equal(tested.menu_probe.closed,true);assert.equal(other,0);
      assert.ok(Object.values(tested.menu_probe.gates).every(Boolean));
      assert.equal(tested.menu_probe.handler,'VOID');
      assert.equal(tested.menu_probe.label_binding,'EXACT');
      for(const [mode,kind] of [['COUNT','BADGE'],['DECORATION','HIDDEN_PEER']]){
        scenario='STRUCTURE_PROBE_'+mode;
        const read=await run();
        assert.equal(read.menu_probe.stage,'STATIC_ONLY');
        assert.equal(read.menu_probe.label_binding,kind);
        assert.equal(read.assignments,'ABSENT');
        assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET']);
        assert.doesNotMatch(JSON.stringify(read.menu_probe),/sensitive-marker|https?:|fixture-only|345/i);
      }
      for(const [mode,kind] of [['HIDDEN_LABEL','HIDDEN'],['SECOND_LABEL',null],['SIBLING','EXTRA_TEXT'],['LINK_ACTION','NESTED']]){
        scenario='STRUCTURE_PROBE_'+mode;
        const rejected=(await run()).menu_probe;
        assert.equal(rejected.stage,kind?'TEMPLATE':'NOT_BOUND',JSON.stringify(rejected));
        if(kind)assert.equal(rejected.label_binding,kind);
        assert.deepEqual(hits,['ENTRY','LANDED','TEACHER']);
      }
      assert.equal(tested.menu_probe.observation,undefined);
      await assert.rejects(open({...pinned,assignment_menu_replay:true}));
      await assert.rejects(open({...request,assignment_menu_replay:false}));
      request={...request,assignment_menu_replay:true};
      scenario='STRUCTURE_PROBE';
      const replay=await run();
      assert.equal(replay.write_enabled,undefined);
      assert.equal(replay.assignments,'ABSENT');
      assert.equal(replay.menu_probe.observation.stage,'OBSERVED',JSON.stringify(replay.menu_probe.observation));
      assert.equal(replay.menu_probe.observation.clicked,1);
      assert.equal(replay.menu_probe.observation.opaque,false);
      assert.equal(replay.menu_probe.observation.transient,true);
      assert.equal(replay.menu_probe.observation.cleared,true);
      assert.equal(replay.menu_probe.observation.popups,0);
      assert.equal(replay.menu_probe.observation.navigated,0);
      assert.equal(replay.menu_probe.observation.frames,1,JSON.stringify(replay.menu_probe.observation));
      assert.equal(replay.menu_probe.observation.course,1);
      assert.equal(replay.menu_probe.observation.cpi,1);
      assert.equal(replay.menu_probe.observation.closed,true);
      assert.equal(other,0);
      assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET']);
      assert.doesNotMatch(JSON.stringify(replay.menu_probe),/sensitive-marker|https?:|fixture-only|345|enc=/i);
      const nativeFrame=replay.menu_probe.observation.attempts.find(x=>x.source==='NAV');
      assert.equal(nativeFrame.reason,'SCRIPT');
      assert.equal(nativeFrame.route,'WORK_LIST');
      assert.equal(nativeFrame.frame,'CHILD');
      assert.equal(nativeFrame.scope.course,'MATCH');
      assert.equal(nativeFrame.scope.cpi,'MATCH');
      assert.equal(nativeFrame.scope.group,'ABSENT');
      const previous=await context.cookies();
      await context.addCookies([{name:'_uid',value:'900000123',domain:'.xuexitong.com',path:'/',secure:true}]);
      scenario='STRUCTURE_PROBE_NATIVE_OK';
      request={...request,assignment_menu_read:true};
      hits.length=0;
      const workTab=await open();
      const resultList=await bridge.browse(workTab,'teacher',request,'background');
      const valid=resultList.course_shell.menu_probe;
      assert.equal(valid.list?.stage,'LIST_BOUND',JSON.stringify(valid));
      assert.equal(resultList.course_shell.assignment_list.visible_rows.length,1);
      assert.equal(resultList.write_enabled,false);
      assert.equal(workTab.isClosed(),false);
      assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET','LIST']);
      assert.equal(other,0);
      await workTab.close();
      for(const [mode,gate] of [['REDIRECT','HTTP'],['WRONG_TYPE','MIME'],['HTML','UNSAFE_BODY']]){
        scenario='STRUCTURE_PROBE_NATIVE_'+mode;
        const rejected=(await run()).menu_probe;
        assert.equal(rejected.list.stage,gate,JSON.stringify(rejected));
        assert.equal(rejected.list.list_get,1);
        assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET','LIST']);
        assert.equal(other,0);
      }
      assert.equal(valid.read_gate,'READY',JSON.stringify(valid));
      assert.equal(valid.observation.attempts[0].owner,true);
      assert.doesNotMatch(JSON.stringify(valid),/900000123|nativeFixture|https?:|enc=|1716000000012/);
      assert.equal(other,0);
      scenario='STRUCTURE_PROBE_NATIVE_POST';
      hits.length=0;
      const holder=await open();
      const onceMore=(await bridge.browse(holder,'teacher',request,'background')).course_shell;
      assert.equal(onceMore.menu_probe.list?.stage,'LIST_BOUND',JSON.stringify(onceMore.menu_probe));
      assert.equal(onceMore.menu_probe.controls.every(f=>f.form==='POST_OWNER'&&f.gate==='BOUND'),true);
      assert.equal(onceMore.menu_probe.observation.clicked,1);
      assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET','LIST']);
      assert.equal(other,0);
      await holder.close();
      for(const [mode,expected] of [['MIXED','CONFLICT'],['CASE','NO_SOURCE'],['DISABLED','DISABLED'],
        ['EMPTY','SHAPE'],['LOST','NO_SOURCE'],['SHAPE','SHAPE'],['HIDDEN','REPEAT']]){
        scenario='STRUCTURE_PROBE_NATIVE_'+mode;
        const denied=(await run()).menu_probe;
        assert.equal(denied.observation.stage,'CONTROL_SCOPE',JSON.stringify(denied));
        assert.equal(denied.observation.clicked,0);
        assert.equal(denied.controls.length,6);
        assert.equal(denied.controls[3].gate,expected,JSON.stringify(denied));
        assert.doesNotMatch(JSON.stringify(denied),/nativeFixture|900000123|fixture-private|https?:|1716000000012/i);
        assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET']);
        assert.equal(other,0);
      }
      for(const kind of ['GLOBAL','NUMERIC','JOINED','OBJECT','BRANCH','LOCAL_ONLY','TEMPLATE','RUNTIME','CHANGED','GETTER','PAIR','DYNAMIC','COMMENT','LOCAL','NONE','MIX','ALTER','MISSING']){
        scenario='STRUCTURE_PROBE_NATIVE_ROLE_'+kind;
        hits.length=0;
        const local=await open();
        const report=(await bridge.browse(local,'teacher',request,'background')).course_shell;
        const evidence=report.menu_probe,role=evidence.controls[3];
        assert.doesNotMatch(JSON.stringify(report),/nativeFixture|https?:|900000123|enc=|1716000000012/);
        if(['GLOBAL','NUMERIC','JOINED','OBJECT','BRANCH','LOCAL_ONLY','TEMPLATE','RUNTIME','PAIR'].includes(kind)){
          assert.equal(role.location,'RUNTIME_GLOBAL',JSON.stringify(evidence));
          assert.equal(role.runtime,'CONFIRMED',JSON.stringify(role));
          assert.equal(role.join,'NATIVE');assert.equal(role.gate,'BOUND');
          assert.equal(evidence.list?.stage,'LIST_BOUND',JSON.stringify(evidence));
          assert.equal(evidence.list.list_get,1);
          assert.equal(report.assignment_list.visible_rows.length,1);
          assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET','LIST']);
          await local.close();
        }else{
          assert.equal(local.isClosed(),true,kind+JSON.stringify(role));
          assert.equal(evidence.read_gate,'UNPROVEN');
          assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET']);
        }
        assert.equal(other,0);
      }
      for(const key of ['OK','SWAP','ACTION','SIDEEFFECT','CLASS','EXTRA','MISSING','MUTATED','TWICE']){
        scenario='STRUCTURE_PROBE_NATIVE_ROLE_LIVE_'+key;
        hits.length=0;
        const page=await open();
        const result=(await bridge.browse(page,'teacher',request,'background')).course_shell;
        const evidence=result.menu_probe, role=evidence.controls[3];
        assert.equal(evidence.observation.clicked,1,JSON.stringify(role));
        assert.equal(role.evidence.joins,2);assert.equal(role.evidence.assignments,0);
        assert.doesNotMatch(JSON.stringify(result),/nativeCase|nativeFixture|https?:|900000123|enc=|1716000000012/);
        if(key==='OK'){
          assert.equal(role.gate,'BOUND',JSON.stringify(evidence));
          assert.equal(role.runtime,'NATIVE_IFRAME');assert.equal(role.executed,true);
          assert.equal(evidence.list.stage,'LIST_BOUND');
          assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET','LIST']);
          await page.close();
        }else{
          assert.equal(page.isClosed(),true);
          assert.equal(evidence.read_gate,'UNPROVEN',key+JSON.stringify(evidence));
          assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET']);
        }
        assert.equal(other,0);
      }
      for(const mode of ['GOOD','DIFFERENT','DUP','WRONG','LOADER','FOREIGN','DOUBLE','WRITE']){
        scenario='STRUCTURE_PROBE_NATIVE_ROW_'+mode;
        hits.length=0;
        const nativePage=await open();
        const report=(await bridge.browse(nativePage,'teacher',request,'background')).course_shell;
        const proof=report.menu_probe.list;
        assert.ok(proof,mode+JSON.stringify(report.menu_probe));assert.equal(proof.list_get,1,JSON.stringify(report.menu_probe));
        assert.equal(proof.readback.menu_response,true);
        assert.doesNotMatch(JSON.stringify(proof),/nativeFixture|https?:|900000123|enc=|1716000000012|合成班级|临时示例|sampleScope/);
        assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET','LIST']);assert.equal(other,0);
        if(['GOOD','FOREIGN','DOUBLE','WRITE'].includes(mode)){
          assert.equal(proof.stage,'LIST_BOUND',JSON.stringify(proof));
          assert.equal(report.assignment_list.read_only_rows.length,1);
          assert.equal(report.assignment_list.rows.length,0);
          assert.equal(report.assignment_list.read_only_rows[0].pending,4);
          assert.equal(nativePage.isClosed(),false);
          const freshBridge=()=>{
            const path=require.resolve('../../services/chaoxing-browser/bridge.cjs');
            delete require.cache[path];return require(path);
          };
          const read=async()=> (await freshBridge().inspect(nativePage,context,'teacher')).frames.find(f=>f.assignment_list).assignment_list;
          if(mode==='GOOD'){
            // A 0.4.169 receipt contained only the CDP document digest.
            const cdp=await context.newCDPSession(nativePage);
            const {frameTree:tree}=await cdp.send('Page.getFrameTree');
            await cdp.detach();
            const root=tree.frame,child=tree.childFrames[0].frame;
            const sha=v=>require('node:crypto').createHash('sha256').update(JSON.stringify(v)).digest('hex');
            const filename=sha(['teacher-list',report.page_id]);
            const digest=sha([report.page_id,sha(['xuexitong.com',['900000123']]),root.id,root.loaderId,
              child.id,child.loaderId,root.url,child.url]);
            fs.writeFileSync(path.join(process.env.CHAOXING_MENU_RECEIPT_DIR,filename),digest);
          }
          const restored=await read();
          assert.equal(restored.list_id,report.assignment_list.list_id);
          assert.equal(restored.read_only_rows[0].assignment_id,report.assignment_list.read_only_rows[0].assignment_id);
          assert.equal(restored.current_page,1,JSON.stringify(proof.controls));
          assert.equal(restored.read_only_rows[0].class_id_bound,false);
          assert.deepEqual(restored.available_pages,[2]);
          const item=restored.read_only_rows[0];
          const choice={view:'assignment_class_filter',page_id:report.page_id,assignment_list_id:restored.list_id,
            assignment_id:item.assignment_id,assignment_title:item.title,course_name:'Fixture',class_name:item.classes[0]};
          if(mode==='GOOD'){
            for(const [delta,gate] of [[{course_name:'Fixture Other'},'FILTER_COURSE'],
               [{class_name:'Wrong'},'LABEL'],[{assignment_title:'Wrong'},'TITLE'],[{assignment_id:'e'.repeat(64)},'ROW'],
               [{unexpected:true},'SELECTION_FIELDS']]){
              await assert.rejects(freshBridge().browse(nativePage,'teacher',{...choice,...delta},'background'),err=>err.selection_stage===gate);
            }
            await assert.rejects(freshBridge().browse(nativePage,'teacher',choice,'visible'),err=>err.selection_stage==='FILTER_MODE');
            await assert.rejects(freshBridge().browse(nativePage,'teacher',{view:'assignment_page',page_id:report.page_id,
              assignment_list_id:restored.list_id,page_number:3},'background'),err=>err.control_stage==='PAGE_NOT_LISTED');
            assert.equal(hits.filter(n=>n==='LIST').length,1);
          }
          const selected=await freshBridge().browse(nativePage,'teacher',choice,'background');
          if(mode==='GOOD'){
            assert.equal(selected.class_filter.certified,true,JSON.stringify(selected.class_filter));
            assert.equal(selected.class_filter.matched_work,1);
            const filtered=await read();
            assert.equal(filtered.read_only_rows.length,1);
            // No initial size/search input: provider pager emits both itself.
            // A conflicting DOM control or an action query never reaches the
            // authenticated server, even when a unique native event exists.
            const change={view:'assignment_page',page_id:report.page_id,assignment_list_id:filtered.list_id,page_number:2};
            const child=nativePage.frames().find(f=>f.parentFrame()===nativePage.mainFrame());
            for(const [name,value,refusal] of [['pageSize','30','CONTROL_SIZE'],['size','bad','CONTROL_SIZE'],['search','7','CONTROL_SEARCH']]){
              const extra=await child.evaluateHandle(({name,value})=>{
                const el=document.createElement('input');el.type='hidden';el.id=name;el.value=value;
                document.body.appendChild(el);return el;
              },{name,value});
              const updated=await read();
              await assert.rejects(freshBridge().browse(nativePage,'teacher',{...change,
                assignment_list_id:updated.list_id},'background'),e=>e.control_stage===refusal);
              assert.equal(hits.filter(n=>n==='LIST').length,2);
              await extra.evaluate(el=>el.remove());
            }
            const next=await freshBridge().browse(nativePage,'teacher',{view:'assignment_page',page_id:report.page_id,
              assignment_list_id:filtered.list_id,page_number:2},'background');
            assert.equal(next.frames.find(f=>f.assignment_list).assignment_list.current_page,2);
            assert.equal((await read()).current_page,2);
            assert.equal((await read()).read_only_rows[0].class_scope.filter,'match');
            assert.equal(hits.filter(n=>n==='LIST').length,3);
          }else{
            assert.equal(selected.class_filter.list_get,0);
            assert.equal(selected.class_filter.certified,false);
            assert.equal(hits.filter(n=>n==='LIST').length,1);
            assert.equal((await read()).list_id,restored.list_id);
          }
          assert.equal(other,0);
          const settled=(await read()).list_id;
          const oldDir=process.env.CHAOXING_MENU_RECEIPT_DIR;
          process.env.CHAOXING_MENU_RECEIPT_DIR=oldDir+'-other';
          assert.equal((await read()).diagnostics.menu_response,undefined);
          process.env.CHAOXING_MENU_RECEIPT_DIR=oldDir;
          const child=nativePage.frames().find(f=>f.parentFrame()===nativePage.mainFrame());
          assert.ok(child);
          const extra=await nativePage.evaluateHandle(()=>{
            const x=document.createElement('iframe');document.body.appendChild(x);return x;
          });
          assert.equal((await read()).diagnostics.menu_response,undefined);
          await extra.evaluate(el=>el.remove());
          assert.equal((await read()).list_id,settled);
          await nativePage.route('**/*',r=>r.fulfill({contentType:'text/html',body:'<!DOCTYPE html><body>Reload</body>'}));
          await child.goto(child.url());
          assert.equal((await read()).diagnostics.menu_response,undefined);
          await nativePage.close();
        }else{
          assert.equal(nativePage.isClosed(),true);
          assert.equal(proof.closed,true);
          assert.equal(report.page_id,undefined);
          assert.equal(report.assignment_list,undefined);
          assert.equal(proof.stage,'ROWS_UNCONFIRMED');
          if(mode==='WRONG')assert.equal(proof.readback.selection.scope_rejected,1);
          if(mode==='LOADER')assert.equal(proof.structure.xhr,true);
          if(mode==='DIFFERENT')assert.equal(proof.readback.selection.rejected.first_control_match,1);
          if(mode==='DUP')assert.equal(proof.readback.selection.rejected.second_control_match,1);
        }
      }
      scenario='STRUCTURE_PROBE_NATIVE_UID';
      assert.equal((await run()).stage,'CONTROL_ACCOUNT');
      assert.deepEqual(hits,['ENTRY','LANDED','TEACHER']);
      scenario='STRUCTURE_PROBE_NATIVE_HIDDEN';
      assert.equal((await run()).menu_probe.read_gate,'UNPROVEN');
      assert.equal(other,0);
      await context.addCookies(previous);
      delete request.assignment_menu_read;
      for(const kind of ['SAME','WRONG','EXACT','EXTRA']){
        scenario='STRUCTURE_PROBE_ALIASES_'+kind;
        const result=(await run()).menu_probe.observation;
        const attempted=result.attempts.find(t=>t.source==='NAV');
        assert.equal(result.eligible,false);assert.equal(result.closed,true);
        assert.equal(attempted.binding.course.kind,kind==='EXACT'?'EXACT_REPEAT':'CASE_REPEAT');
        assert.equal(attempted.binding.course.equal,true);
        assert.equal(attempted.binding.group.equal,kind!=='WRONG');
        assert.equal(attempted.binding.group.expected,kind!=='WRONG');
        assert.equal(attempted.binding.order,kind==='SAME'||kind==='WRONG');
        assert.equal(attempted.binding.identity,false);
        assert.equal(attempted.binding.exact,false);
        assert.equal(attempted.binding.slots[6].content,'PLACEHOLDER');
        assert.equal(attempted.binding.slots[2].source,kind==='EXACT'?'CASE_ALIAS':'PROJECTED');
        assert.doesNotMatch(JSON.stringify(result),/fixture-only|https?:|undefined|123456789|345|7654321|userId=|enc=/i);
        assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET']);
        assert.equal(other,0);
      }
      scenario='STRUCTURE_PROBE_ENCODED';
      const attempt=(await run()).menu_probe.observation;
      const top=attempt.attempts.find(x=>x.source==='NAV');
      assert.ok(top,JSON.stringify(attempt));assert.equal(top.frame,'CHILD',JSON.stringify(attempt));
      assert.equal(top.route,'WORK_LIST');
      assert.equal(top.scope.group,'MATCH');
      assert.equal(top.origin,'SAME');
      assert.equal(top.reason,'SCRIPT');
      assert.deepEqual(top.flags,['QUERY_ENCODING']);
      assert.equal(top.fields.at(-2)[0],'PROTECTED');
      assert.equal(top.fields.at(-1)[0],'OTHER');
      assert.equal(attempt.eligible,false);
      assert.equal(attempt.closed,true);
      assert.equal(other,0);
      assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET']);
      assert.doesNotMatch(JSON.stringify(attempt),/private|sensitive|https?:|fixture-only|345|123456789|sourceDummy|enc=/i);
      await source.evaluate(()=>{localStorage.setItem('private-marker','source-only');});
      const sharedState=await context.cookies();
      scenario='STRUCTURE_PROBE_STORAGE';
      const checkStorage=async()=>{
        const probe=(await run()).menu_probe.observation;
        assert.equal(probe.stage,'OBSERVED',JSON.stringify(probe));
        assert.equal(probe.errors,0,JSON.stringify(probe));
        assert.equal(probe.handlers.ancestors,1);
        assert.equal(probe.transient,true);
        assert.equal(probe.clicked,1);
        assert.equal(probe.frames,1,JSON.stringify(probe));
        assert.equal(probe.group,1,JSON.stringify(probe));
        assert.equal(probe.course,1);assert.equal(probe.cpi,1);
        assert.equal(probe.closed,true);assert.equal(probe.cleared,true);
        assert.equal(probe.popups,0);assert.equal(probe.navigated,0);
        assert.equal(await source.evaluate(()=>localStorage.getItem('private-marker')),'source-only');
        assert.deepEqual(await context.cookies(),sharedState);
        assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET']);
        assert.equal(other,0);
        assert.doesNotMatch(JSON.stringify(probe),/sensitive|fixture-only|private-marker|345|678|https?:|synthetic/);
      };
      await checkStorage();
      const newAnonymous=browser.newContext.bind(browser);
      browser.newContext=async opts=>{
        const fresh=await newAnonymous(opts);
        if(opts.offline)fresh.clearCookies=async()=>{throw new Error('cleanup marker');};
        return fresh;
      };
      const dropped=(await run()).menu_probe.observation;
      browser.newContext=newAnonymous;
      assert.equal(dropped.stage,'CLEANUP_REFUSED');
      assert.equal(dropped.closed,true);assert.equal(dropped.cleared,false);
      assert.equal(dropped.frames,0);assert.equal(dropped.course,0);
      assert.equal(other,0);
      assert.deepEqual(await context.cookies(),sharedState);
      scenario='STRUCTURE_PROBE_EXCEPTION';
      const denied=(await run()).menu_probe.observation;
      assert.equal(denied.clicked,1);
      assert.equal(denied.frames,0);
      assert.equal(denied.exception_types.LOAD_UNDECLARED,1,JSON.stringify(denied));
      assert.equal(denied.exception_types.LOAD_COOKIE,undefined);
      assert.equal(denied.exception_types.CLICK_MISSING_NODE,1,JSON.stringify(denied));
      assert.equal(denied.handlers.anchor,1,JSON.stringify(denied));
      assert.equal(denied.prerequisites.course,true);
      assert.equal(denied.prerequisites.cpi,true);
      assert.equal(denied.prerequisites.frames,1);
      assert.equal(other,0);
      assert.doesNotMatch(JSON.stringify(denied),/sensitive|https?:|fixture-only|345|PrivateFn/i);
      assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET']);
      for(const [mode,field] of [['WRONG','conflict'],['UNKNOWN','unsupported'],['SITE','other'],['DUPLICATE','conflict']]){
        scenario='STRUCTURE_PROBE_REPLAY_'+mode;
        const rejected=(await run()).menu_probe.observation;
        assert.equal(rejected.clicked,1,mode+JSON.stringify(rejected));
        assert.equal(rejected[field],1,mode+JSON.stringify(rejected));
        assert.equal(rejected.eligible,false);
        assert.equal(rejected.closed,true);
        assert.equal(other,0);
        assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET']);
      }
      for(const [kind,count,failure] of [['OK',2,null],['FAIL',2,'TRANSIENT'],['MISSING',1,'MISSING'],['GONE',1,'MISSING'],
        ['RATE',1,'DEFERRED'],['AUTH',1,'AUTH'],['DEFERRED',1,'DEFERRED']]){
        scenario='STRUCTURE_PROBE_RETRY_'+kind;
        const inspect=(await run()).menu_probe;
        assert.equal(inspect.retry.attempted,count-1);
        assert.equal(inspect.retry.recovered,+(kind==='OK'));
        assert.deepEqual(inspect.refused,failure?{[failure]:1}:{});
        assert.equal(hits.filter(v=>v==='OPTIONAL').length,count);
        assert.equal(hits.filter(v=>v==='ASSET').length,1);
        assert.equal(hits.length,4+count);
        if(failure)assert.equal(inspect.observation,undefined);
        else assert.equal(inspect.observation.frames,1);
        assert.equal(other,0);
      }
      request={...pinned,course_shell_only:true,assignment_menu_probe:true};
      const sharedCookies=await context.cookies();
      const originalContext=browser.newContext.bind(browser);
      const contextsBefore=browser.contexts().length;
      let cleanups=0,uncleared=0,wrongContext=0,simulateFailure=false;
      browser.newContext=async options=>{
        const disposable=await originalContext(options);
        const clear=disposable.clearCookies.bind(disposable);
        disposable.clearCookies=async()=>{
          if(disposable===context)wrongContext++;
          if(simulateFailure)throw new Error('synthetic');
          await clear();
          if((await disposable.cookies()).length)uncleared++;
          cleanups++;
        };
        return disposable;
      };
      scenario='STRUCTURE_PROBE_BATCH';
      const batch=(await run()).menu_probe;
      assert.equal(batch.stage,'STATIC_ONLY',JSON.stringify(batch));
      assert.equal(batch.eligible,13);
      assert.equal(batch.received,7,JSON.stringify(batch));
      assert.equal(batch.listen,6);
      assert.deepEqual(batch.refused,{AUTH:1,RESPONSE:1,MARKUP:1,ENCODING:1,SIZE:1,REDIRECT:1});
      assert.equal(hits.filter(h=>h==='CASE').length,12);
      assert.equal(hits.filter(h=>h==='ASSET').length,1);
      assert.equal(other,0);
      assert.doesNotMatch(JSON.stringify(batch),/https:|fixture-only|public-case|synthetic|_uid|caseSample|345/i);
      assert.equal(cleanups,13);
      assert.equal(wrongContext,0);
      assert.equal(uncleared,0);
      assert.deepEqual(await context.cookies(),sharedCookies);
      assert.equal(browser.contexts().length,contextsBefore);
      scenario='STRUCTURE_PROBE_CLEANUP';
      simulateFailure=true;
      const cleanup=(await run()).menu_probe;
      assert.equal(cleanup.received,0);
      assert.deepEqual(cleanup.refused,{CLEANUP:1});
      assert.equal(browser.contexts().length,contextsBefore);
      assert.deepEqual(await context.cookies(),sharedCookies);
      assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET']);
      browser.newContext=originalContext;
      scenario='STRUCTURE_PROBE_INERT';
      const inertReport=await run();
      assert.equal(inertReport.menu_probe.stage,'STATIC_ONLY',JSON.stringify(inertReport.menu_probe));
      assert.equal(inertReport.menu_probe.handler,'EMPTY_SCRIPT');
      assert.deepEqual(hits,['ENTRY','LANDED','TEACHER','ASSET']);
      scenario='STRUCTURE_PROBE_EMBED';
      assert.equal((await run()).menu_probe.stage,'NOT_BOUND');
      assert.deepEqual(hits,['ENTRY','LANDED','TEACHER']);
      scenario='STRUCTURE_PROBE_NOSRC';
      assert.equal((await run()).menu_probe.stage,'NO_ELIGIBLE');
      assert.deepEqual(hits,['ENTRY','LANDED','TEACHER']);
      for(const [key,failure] of [['HIDDEN','enabled'],['LABEL','title']]){
        scenario='STRUCTURE_PROBE_'+key;
        const probe=(await run()).menu_probe;
        assert.equal(probe.stage,'TEMPLATE',key+JSON.stringify(probe));
        assert.equal(probe.gates[failure],false);
        assert.deepEqual(hits,['ENTRY','LANDED','TEACHER']);
        assert.doesNotMatch(JSON.stringify(probe),/sensitive-marker|https?:|fixture-only|345/i);
      }
      for(scenario of ['STRUCTURE_PROBE_REDIRECT','STRUCTURE_PROBE_BAD','STRUCTURE_PROBE_DUP',
                      'STRUCTURE_PROBE_FORM','STRUCTURE_PROBE_MISMATCH']){
        const refused=await run();
        assert.equal(refused.menu_probe.received||0,0);
        assert.equal(other,0);
        assert.deepEqual(hits,scenario==='STRUCTURE_PROBE_BAD'||scenario==='STRUCTURE_PROBE_REDIRECT'?
          ['ENTRY','LANDED','TEACHER','ASSET']:['ENTRY','LANDED','TEACHER']);
      }
      request={...pinned,course_shell_only:true};
      scenario='LANDING';
      for(const bad of [teacher.replace('mooc2-ans.','cross.'),teacher.replace('xuexitong.com','chaoxing.com'),
          teacher.replace('courseid=100','courseid=101'),teacher.replace('cpi=345','cpi=999'),
          teacher.replace('clazzid=123456789','clazzid=1234'),teacher.replace('enc=','enc=broken'),
          teacher.replace('courseid=100','courseid=100&courseid=100'),teacher+'&save=1',teacher+'&',
          teacher.replace('/mycourse/','/alias/../mycourse/'),teacher.replace('/tch?','/stu?'),
          teacher.replace('mooc2-ans.','MOOC2-ANS.'),teacher.replace('.com/','.com:443/'),teacher.replace('https://','http://')]){
        observedLanding=bad;
        const held=await run();
        assert.equal(held.landing_get,0);
        assert.deepEqual(hits,['ENTRY','LANDED']);
      }
      observedLanding=teacher;
      for(scenario of ['LANDING_REFRESH','LANDING_REPEAT']){
        const held=await run();
        assert.equal(held.landing_get,0);
        assert.deepEqual(hits,['ENTRY','LANDED']);
      }
      for(scenario of ['LANDING_TWICE','LANDING_MIME','LANDING_TITLE','LANDING_ID','LANDING_WRONG_ROW','LANDING_ACCOUNT']){
        const held=await run();
        assert.notEqual(held.stage,'SHELL_READ');
        assert.deepEqual(hits,['ENTRY','LANDED','TEACHER']);
      }
      await context.addCookies([{name:'_uid',value:'900000123',domain:'.xuexitong.com',path:'/',secure:true}]);
      scenario='LANDING_BEFORE_ACCOUNT';
      const changed=await run();
      assert.equal(changed.landing_get,0);
      assert.deepEqual(hits,['ENTRY','LANDED']);
      await context.addCookies([{name:'_uid',value:'900000123',domain:'.xuexitong.com',path:'/',secure:true}]);
      await assertShape('MULTIPLE',false,{type:'MULTIPLE',refresh:'MULTIPLE',disposition:'ONE'});
      for(scenario of ['MORE','MIME','MISMATCH','ACCOUNT']){
        const result=await run();
        assert.notEqual(result.stage,'SHELL_READ');
        assert.deepEqual(hits,['ENTRY','LANDED']);
      }
      assert.equal(other,0);
      console.log('COURSE_SHELL_GET_OK');
    }finally{await browser.close();server.close();}
})().catch(e=>{console.error(e.stack);process.exitCode=1;});
