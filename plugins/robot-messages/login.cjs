'use strict';
// Dedicated ephemeral context, real manual SSO only. Never reads password fields.
const fs=require('node:fs');
let browser;
process.on('SIGTERM',async()=>{try{await browser?.close();}finally{process.exit(1);}});
async function authenticate(chromium,input){
 browser=await chromium.launch({executablePath:input.executable,headless:false});
 try{
  const context=await browser.newContext({storageState:input.state});
  const page=await context.newPage();
  const path=input.channel==='mail'?'/api/health':'/api/traffic';
  const target=input.origin+path;
  await page.goto(target,{waitUntil:'domcontentloaded',timeout:45000});
  const deadline=Date.now()+600000;
  while(!page.isClosed()&&Date.now()<deadline){
   try{
    const response=await context.request.get(target,{maxRedirects:0,timeout:8000});
    if(response.status()===200&&response.headers()['content-type']?.includes('application/json')){
     const value=await response.json();
     const valid=input.channel==='mail'?value.status==='ok'&&'accounts' in value:['CurrentMonthTotalBytes','CurrentConnectTime','CurrentMonthTotal'].some(k=>k in value);
     if(valid){
      const state=await context.storageState();
      const hosts=input.origins.map(raw=>new URL(raw).hostname);
      state.cookies=state.cookies.filter(c=>hosts.some(h=>h===c.domain.replace(/^\./,'')||c.domain.startsWith('.')&&h.endsWith(c.domain)));
      state.origins=state.origins.filter(o=>input.origins.includes(o.origin));
      return {state,user_agent:await page.evaluate(()=>navigator.userAgent)};
     }
    }
    await response.dispose();
   }catch{} // Network failure never becomes an authentication success.
   await new Promise(resolve=>setTimeout(resolve,1000));
  }
  throw Error('SSO not completed');
 }finally{await browser.close();}
}
module.exports={authenticate};
if(require.main===module){const {chromium}=require(process.argv[2]);authenticate(chromium,JSON.parse(fs.readFileSync(0,'utf8'))).then(result=>process.stdout.write(JSON.stringify(result))).catch(()=>{process.stderr.write('SSO window did not complete\n');process.exitCode=1;});}
