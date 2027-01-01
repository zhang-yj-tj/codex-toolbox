'use strict';

const assert=require('node:assert/strict');
const {createHash}=require('node:crypto');
const {EventEmitter}=require('node:events');
const {watchPlayerNetwork}=require('../../services/chaoxing-browser/player-network.cjs');

const url='https://private-cdn.invalid/secret-path?signature=secret-signature';
const scope={id:'private-frame-id',loaderId:'private-document-id'};
const evidence={source:createHash('sha256').update(url).digest('hex'),started:10000,ended:11000};
const uncertain={status:'uncertain'};

function fixture(run, frameScope=scope){
 const cdp=new EventEmitter();
 const page=new EventEmitter();
 const parent={parentFrame:()=>null};
 const frame={parentFrame:()=>parent};
 const controller=new AbortController();
 const watcher=watchPlayerNetwork(cdp,frameScope,page,frame,controller.signal);
 const fakeCookie='secret-cookie', fakeToken='secret-token', fakeSetCookie='secret-set-cookie';
 const request=(patch={},requestPatch={})=>cdp.emit('Network.requestWillBeSent',{
  frameId:scope.id,loaderId:scope.loaderId,requestId:'private-request-id',type:'Media',wallTime:10.5,
  initiator:{type:'other',url:'secret-initiator',stack:{secret:'private-stack'}},
  request:{url,method:'GET',headers:{rAnGe:'bytes=0-',Cookie:fakeCookie,
   Authorization:fakeToken,Referer:'secret-referrer'},postData:'secret-request-body',...requestPatch},...patch,
 });
 const response=(patch={},responsePatch={})=>cdp.emit('Network.responseReceived',{
  frameId:scope.id,loaderId:scope.loaderId,requestId:'private-request-id',type:'Media',
  response:{url,status:206,statusText:'secret-status-text',mimeType:'secret-browser-mime',
   headers:{'Content-Range':'bytes 0-99/100','CONTENT-TYPE':'video/mp4; private=secret-param',
    'Set-Cookie':fakeSetCookie},remoteIPAddress:'secret-host',...responsePatch},...patch,
 });
 const fail=(errorText='net::ERR_CONNECTION_RESET',patch={})=>cdp.emit('Network.loadingFailed',{
  requestId:'private-request-id',type:'Media',errorText,blockedReason:'secret-blocked-reason',...patch,
 });
 const cleaned=()=>{
  assert.deepEqual(cdp.eventNames(),[]);
  assert.deepEqual(page.eventNames(),[]);
  assert.equal(require('node:events').getEventListeners(controller.signal,'abort').length,0);
 };
 run({request,response,fail,watcher,page,frame,parent,controller,cleaned});
 cleaned();
}

fixture(({request,response,watcher})=>{
 request();
 response();
 assert.deepEqual(watcher.finish(evidence),{status:'observed',http_status:206,content_type:'video',
  range_valid:true,content_range_valid:true,network_error:null});
});
fixture(({request,response,fail,watcher})=>{
 request({}, {headers:{range:'bytes=5-3,0-2'}});
 response({}, {status:799,headers:{'Content-Type':'private/secret','Content-Range':'bytes 0-99/99'}});
 fail('net::ERR_RESET https://private-cdn.invalid/secret');
 assert.deepEqual(watcher.finish(evidence),{status:'observed',http_status:null,content_type:'other',
  range_valid:false,content_range_valid:false,network_error:null});
});
fixture(({request,fail,watcher})=>{
 request({}, {headers:{Range:'bytes=-12, 20-30'}});
 fail();
 assert.deepEqual(watcher.finish(evidence),{status:'observed',http_status:null,content_type:null,
  range_valid:true,content_range_valid:null,network_error:'net::ERR_CONNECTION_RESET'});
});
fixture(({request,response,watcher,page})=>{
 request();
 response();
 page.emit('framenavigated',{});
 assert.equal(watcher.finish(evidence).status,'observed');
});
for(const emit of [
 ({response,fail})=>{response();fail();},
 ({request,response})=>{request({frameId:'sibling-frame'});response();},
 ({request,response})=>{request({loaderId:'stale-document'});response();},
 ({request,response})=>{request({type:'Fetch'});response();},
 ({request,response})=>{request({initiator:{type:'script'}});response();},
 ({request,response})=>{request({wallTime:9});response();},
 ({request,response})=>{request({wallTime:12});response();},
 ({request,response})=>{request({}, {url:url+'&unrelated=1'});response();},
 ({request,response})=>{request();response({frameId:'sibling-frame'});},
 ({request,response})=>{request();response({loaderId:'stale-document'});},
 ({request,response})=>{request();response({}, {url:'https://other.invalid/video.mp4'});},
 ({request,response})=>{request({redirectResponse:{url}});response();},
 ({request,response})=>{request();request({redirectResponse:{url}});response();},
 ({request,response})=>{request();request({requestId:'same-source-other-request'});response();},
 ({request})=>request(),
 ()=>{},
]){
 fixture(test=>{
  emit(test);
  assert.deepEqual(test.watcher.finish(evidence),uncertain);
 });
}
fixture(({request,response,watcher})=>{
 request();response();
 assert.deepEqual(watcher.finish(),uncertain);
});
fixture(({request,response,watcher})=>{
 request();response();
 assert.deepEqual(watcher.finish(evidence),uncertain);
},{id:scope.id});
for(const cancel of [
 ({page,parent})=>page.emit('framenavigated',parent),
 ({page,frame})=>page.emit('framedetached',frame),
 ({page})=>page.emit('close'),
 ({controller})=>controller.abort(),
 ({watcher})=>watcher.invalidate(),
]){
 fixture(test=>{
  test.request();test.response();
  cancel(test);
  test.cleaned();
  test.request();test.response();
  assert.deepEqual(test.watcher.finish(evidence),uncertain);
 });
}

console.log('synthetic CDP media network checks passed');
