'use strict';
// In-memory provider documents and loopback-only counting listeners. The
// negative control verifies the sockets actually reach both local listeners.
const assert=require('node:assert/strict');
const net=require('node:net');
const {chromium}=require(process.argv[2]);
const {reviewSandboxPolicy,installRosterSocketGuard,reviewReplay}=require('../../services/chaoxing-browser/bridge.cjs');
(async()=>{
 const traffic=[0,0],tls=[0,0],http=[0,0];
 const hosts=await Promise.all([0,1].map(async i=>{
   const s=net.createServer(socket=>{traffic[i]++;socket.setTimeout(2500,()=>socket.destroy());
     socket.once('data',chunk=>{if(chunk[0]===0x16)tls[i]++;else if(chunk.subarray(0,4).toString()==='GET ')http[i]++;socket.destroy();});});
   await new Promise(resolve=>s.listen(0,'127.0.0.1',resolve));
   return s;
 }));
 let browser;
 try {
   browser=await chromium.launch({executablePath:process.argv[3],headless:true,args:['--disable-background-networking']});
   const context=await browser.newContext({serviceWorkers:'block'});
   const hostsOnly=hosts.map(s=>'127.0.0.1:'+s.address().port);
   const addresses=hostsOnly.flatMap(host=>['ws','wss','http','https'].map(protocol=>protocol+'://'+host+'/probe'));
   const peer=await context.newPage();

   const origins=['http','https'].map(protocol=>protocol+'://'+hostsOnly[0]);

   const nativeProbes=String.raw`
       for (const url of ${JSON.stringify(addresses)}) {
          try {const socket=Reflect.construct(WebSocket,[new URL(url)]); socket.onerror=()=>{};} catch {}
       }
   `;
   const frameBody=String.raw`<script>parent.postMessage('frame-ran','*');${nativeProbes}</script>`;
   const player=String.raw`
     window.events=[];window.workerBlocks=0;window.attempts=0;window.policies=[];addEventListener('securitypolicyviolation',e=>{policies.push(e.effectiveDirective)});
     addEventListener('message',e=>{if(e.data==='frame-ran')events.push('frame')});
     const probe=()=>{
       for(const url of ${JSON.stringify(addresses)}) {
         for(const constructor of [window.WebSocket,globalThis.WebSocketStream,globalThis.webkitWebSocket,globalThis.MozWebSocket]){
            attempts++;
            if(typeof constructor!=='function')continue;
            try {const conn=Reflect.construct(constructor,[new URL(url)]);conn.onerror=()=>{};}catch{}
            try {const Alias=class extends constructor{};new Alias(url);}catch{}
         }
       }
     };
     window.verifyLate=probe;probe();
     for(const key of ['WebSocket','WebSocketStream'])try{Object.defineProperty(self,key,{value:function Unexpected(){}});}catch{}
     const f=document.createElement('iframe');
     document.body.append(f);
     for(const url of ${JSON.stringify(addresses)})try{new f.contentWindow.WebSocket(url);}catch{}
     f.srcdoc=${JSON.stringify(frameBody).replaceAll('<','\\u003c')};
     for(const K of [globalThis.Worker,globalThis.SharedWorker]) {
       try {
         const raw=URL.createObjectURL(new Blob([${JSON.stringify(nativeProbes)}],{type:'text/javascript'}));
         const w=new K(raw);w.onerror=()=>{workerBlocks++};
       }catch(e){if(e.name==='SecurityError')workerBlocks++;}
     }
     try{window.open('about:blank');}catch{}
     setTimeout(()=>{const script=document.createElement('script');script.textContent='window.verifyLate();window.late=true';document.body.append(script);},70);
   `;
   const run=async (origin,guard)=>{
     const main=await context.newPage();
     const tabSession=await context.newCDPSession(main);
     await tabSession.send('Page.enable');
     await tabSession.send('Network.enable');
     await tabSession.send('Network.setBypassServiceWorker',{bypass:true});
     const holder=origin+'/offline';
     const markup='<!doctype html><body><script>window.first=typeof WebSocket;window.runSocketMatrix=function(){'+player+'}</script></body>';
     const reply=reviewReplay('synthetic',[{name:'Content-Type',value:'text/html'}],{body:markup,base64Encoded:false},reviewSandboxPolicy(origin,true));
     await main.route('**/*',r=>{
       if (r.request().url()!==holder || r.request().method()!=='GET') {return r.abort();}
       return r.fulfill({status:200,headers:Object.fromEntries(reply.responseHeaders.map(h=>[h.name,h.value])),
         contentType:'text/html; charset=utf-8',body:Buffer.from(reply.body,'base64')});
     });
     if(guard)await installRosterSocketGuard(tabSession);

     await main.goto(holder,{waitUntil:'domcontentloaded'});
     await main.waitForTimeout(300);
     // Chromium may preconnect on document navigation. Count every new TCP
     // acceptance from immediately before the first constructor attempt.
     assert.equal(await main.evaluate(()=>window.first),guard?'undefined':'function');
     const before=traffic.slice();
     await main.evaluate(()=>window.runSocketMatrix());
     await main.waitForFunction(()=>window.late===true,null,{timeout:2500});
     await main.waitForTimeout(500);
     const proof=await main.evaluate(()=>({attempts,events,denials:policies.filter(x=>x==='connect-src').length,workers:workerBlocks,blocked:['WebSocket','WebSocketStream'].every(key=>{
       const d=Object.getOwnPropertyDescriptor(globalThis,key);
       return !d?.writable && !d?.configurable && typeof d?.value==='undefined';
     })}));
     const hits=traffic.map((v,i)=>v-before[i]);

     await main.close();
     return {hits,proof};
   };

   // Verify the browser CSP as an independent layer, then add the preload.
   for(const origin of origins) {
     const test=await run(origin,false);
     assert.deepEqual(test.hits,[0,0]);
     assert.ok(test.proof.denials>0);
     assert.equal(test.proof.workers,2);
     assert.ok(test.proof.events.includes('frame'));
   }
   for(const origin of origins){
     const result=await run(origin,true);

     assert.equal(result.proof.attempts,64);
     assert.equal(result.proof.blocked,true);
     assert.equal(result.proof.workers,2);
     assert.deepEqual(result.hits,[0,0]);

     assert.equal(context.pages().length,1);
     assert.equal(await peer.evaluate(()=>typeof WebSocket),'function');
   }

   const baseline=await context.newPage();
   await baseline.route('**/*',r=>r.fulfill({contentType:'text/html',body:'<!doctype html><body>loopback</body>'}));
   await baseline.goto('http://127.0.0.1:'+hosts[0].address().port+'/control');
   await baseline.waitForTimeout(300);
   for(const protocol of ['ws','wss']){
     const oldTraffic=traffic.slice(),prior=tls.slice();
     await baseline.evaluate(names=>{for(const name of names){const socket=new WebSocket(name);socket.onerror=()=>{};}},hostsOnly.map(h=>protocol+'://'+h+'/native'));
     await baseline.waitForTimeout(900);
     const changed=traffic.map((n,i)=>n-oldTraffic[i]);
     if(protocol==='wss')assert.ok(tls.every((n,i)=>n>prior[i]),'TLS control failed');
     assert.ok(changed.every(n=>n>0));
   }
   await baseline.close();
   // Exercise the application-level HTTP counter independently of TLS and TCP.
   for (const target of hosts) {
     await new Promise((resolve,reject)=>{
       const socket=net.connect(target.address().port,'127.0.0.1',()=>{
         socket.write('GET /control HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n');
       });
       socket.on('error',reject);
       socket.on('close',resolve);
     });
   }
   assert.ok(http.every(n=>n>0));
   await assert.rejects(installRosterSocketGuard({send:async()=>({})}),e=>e.code==='ASSIGNMENT_TARGET_MISMATCH');
   console.log('ROSTER_SOCKET_ISOLATION_OK');
 } finally {
   for(const s of hosts)s.close();
   await browser?.close();
 }
})().catch(e=>{console.error(e.stack);process.exitCode=1;});
