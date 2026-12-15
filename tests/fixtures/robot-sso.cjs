'use strict';
// Real Chromium + local HTTP identity fixture. All login clicks are synthetic.
const http=require('node:http');const assert=require('node:assert/strict');
const {chromium}=require(process.argv[2]);const {authenticate}=require('../../plugins/robot-messages/login.cjs');
(async()=>{
 let clicks=0,posts=0,trafficReads=0;
 const server=http.createServer((req,res)=>{
  if(req.method!=='GET'){posts++;res.writeHead(405);res.end();return;}
  if(req.url==='/api/traffic'){trafficReads++;res.writeHead(503,{'Content-Type':'application/json'});res.end(JSON.stringify({success:false,error:'waiting for background update'}));return;}
  if(req.url==='/api/health'||req.url==='/api/sms'){
   if(!req.headers.cookie?.includes('owner_session=synthetic-cookie')){res.writeHead(303,{Location:'/login?next='+encodeURIComponent(req.url)});res.end();return;}
   res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(req.url==='/api/sms'?{count:0,messages:[]}:{status:'ok',accounts:1}));return;
  }
  const next=new URL(req.url,'http://fixture').searchParams.get('next')==='/api/sms'?'/api/sms':'/api/health';
  res.writeHead(200,{'Content-Type':'text/html'});res.end('<button id="login" onclick="document.cookie=\'owner_session=synthetic-cookie;Path=/;Max-Age=600;SameSite=Lax\';location.href=\''+next+'\'">Synthetic manual login</button>');
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const origin='http://127.0.0.1:'+server.address().port;
 const wrapped={launch:async options=>{
  const browser=await chromium.launch({...options,headless:true});const create=browser.newContext.bind(browser);
  browser.newContext=async config=>{
   const context=await create(config);
   context.on('page',page=>page.on('domcontentloaded',async()=>{
    if(new URL(page.url()).pathname==='/login'){clicks++;await page.locator('#login').click().catch(()=>{});}
   }));return context;
  };return browser;
 }};
 try{
  for(const channel of ['mail','sms']){
   const previous=clicks;const input={executable:process.argv[3],origin,channel,state:{cookies:[],origins:[]},origins:[origin]};
   const result=await authenticate(wrapped,input);assert.equal(result.state.cookies[0].value,'synthetic-cookie');assert.equal(clicks,previous+1);assert.ok(result.user_agent.includes('Chrome'));
   const reused=await authenticate(wrapped,{...input,state:result.state});assert.equal(clicks,previous+1);assert.equal(reused.state.cookies[0].value,'synthetic-cookie');
  }
  assert.equal(posts,0);assert.equal(trafficReads,0);
  process.stdout.write(JSON.stringify({login_clicks:clicks,reused_without_login:true,posts,trafficReads,closed_owned_contexts:true}));
 }finally{await new Promise(r=>server.close(r));}
})().catch(error=>{process.stderr.write(error.stack);process.exitCode=1;});
