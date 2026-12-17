'use strict';
// Authorized, finite stream capture. No license/key fetching or media decryption.
const fs=require('fs'),path=require('path'),crypto=require('crypto'),http=require('http'),https=require('https');
const {pipeline}=require('stream/promises');const {Transform}=require('stream');
const {spawn,execFile}=require('child_process');const {promisify}=require('util');
const dns=require('dns').promises;
const runFile=promisify(execFile);
const id=()=>crypto.randomBytes(16).toString('hex');
function url(value,base){const u=new URL(value,base);if(!['http:','https:'].includes(u.protocol)||u.username||u.password)throw Error('MEDIA_HTTP_URL_REQUIRED');return u.href;}
function display(value){try{const u=new URL(value),query=!!u.search;u.search='';u.hash='';return u.href+(query?'?[query omitted]':'');}catch{return '';}}
function attrs(line){const result={};for(const m of line.matchAll(/([A-Z0-9-]+)=("[^"]*"|[^,]*)/g))result[m[1]]=m[2].replace(/^"|"$/g,'');return result;}
function hls(text,source){
  const lines=text.replace(/^\uFEFF/,'').split(/\r?\n/);if(lines[0].trim()!=='#EXTM3U')throw Error('INVALID_HLS');
  const variants=[],renditions=[];let next=null,protectedMedia=false,duration=0,segments=0;
  for(const line of lines){
    if(/^#EXT-X-(?:SESSION-)?KEY:/.test(line)&&attrs(line).METHOD!=='NONE')protectedMedia=true;
    if(line.startsWith('#EXT-X-STREAM-INF:'))next=attrs(line);
    else if(line.startsWith('#EXT-X-MEDIA:'))renditions.push({...attrs(line),url:attrs(line).URI?url(attrs(line).URI,source):null});
    else if(line.startsWith('#EXTINF:')){duration+=Number(line.slice(8).split(',')[0])||0;segments++;}
    else if(line.trim()&&!line.startsWith('#')&&next){variants.push({...next,url:url(line.trim(),source),bandwidth:Number(next.BANDWIDTH)||0});next=null;}
  }
  return {kind:'hls',variants,renditions,protected:protectedMedia,live:!lines.some(l=>l.trim()==='#EXT-X-ENDLIST'),duration_seconds:duration,segments};
}
function observedUrl(s,value){
  const wanted=new URL(value);if(wanted.search)return wanted.href;
  const match=[...s.requests.values()].reverse().find(e=>{try{const u=new URL(e.row.url);return u.origin===wanted.origin&&u.pathname===wanted.pathname&&e.row.method==='GET'&&u.search;}catch{return false;}});
  return match?match.row.url:wanted.href;
}
function privateIp(value){const ip=value.replace(/^::ffff:/i,'').toLowerCase();if(ip.includes(':'))return ip==='::'||ip==='::1'||/^(fc|fd|fe[89ab])/.test(ip);const n=ip.split('.').map(Number);return n[0]===0||n[0]===10||n[0]===127||n[0]>=224||n[0]===169&&n[1]===254||n[0]===172&&n[1]>=16&&n[1]<=31||n[0]===192&&n[1]===168||n[0]===100&&n[1]>=64&&n[1]<=127;}
function mediaEntry(e){return /^(video|audio)\/|mpegurl|dash\+xml/i.test(e.row.response_headers?.['content-type']||'')||/\.(m3u8|mpd|mp4|m4s|ts|webm|aac|m4a)(?:\?|$)/i.test(e.row.url);}
async function get(s,value,{base,range,signal,limit=8*1024*1024,file,onBytes}={}){
  const source=url(value);let target=observedUrl(s,source);
  const fallback=base?[...s.requests.values()].reverse().find(e=>e.row.url===base):null;
  for(let hop=0;hop<16;hop++){
    const u=new URL(target),headers={};
    const exact=[...s.requests.values()].reverse().find(e=>e.row.url===target);
    const sameBase=base&&new URL(base).origin===u.origin;
    const observed=[...s.requests.values()].filter(e=>{try{return new URL(e.row.url).origin===u.origin&&e.row.status>=200&&e.row.status<300&&(sameBase||mediaEntry(e));}catch{return false;}});
    const addresses=await dns.lookup(u.hostname.replace(/^\[|\]$/g,''),{all:true,verbatim:true});
    const chosenIp=addresses.find(a=>!privateIp(a.address)||observed.some(e=>String(e.row.server_ip||'').replace(/^::ffff:/i,'')===a.address.replace(/^::ffff:/i,'')));
    if(!chosenIp)throw Error('MEDIA_PRIVATE_ORIGIN_NOT_OBSERVED');
    const allowedAuth=!!sameBase||observed.some(mediaEntry);
    const chosen=allowedAuth?(exact?.row.headers||((fallback&&sameBase)?fallback.row.headers:{})):{};
    for(const [k,v]of Object.entries(chosen||{}))if(!k.startsWith(':')&&!['host','cookie','range','content-length','accept-encoding','connection','transfer-encoding','proxy-authorization','proxy-connection','upgrade'].includes(k.toLowerCase()))headers[k]=v;
    const jar=allowedAuth?await s.context.cookies(target):[];if(jar.length)headers.Cookie=jar.map(c=>c.name+'='+c.value).join('; ');
    if(range)headers.Range='bytes='+range.start+'-'+range.end;
    const lookup=(host,options,callback)=>options.all?callback(null,[chosenIp]):callback(null,chosenIp.address,chosenIp.family);
    const response=await new Promise((resolve,reject)=>{const req=(u.protocol==='https:'?https:http).get(u,{headers,signal,lookup},resolve);req.setTimeout(45000,()=>req.destroy(Error('MEDIA_IDLE_TIMEOUT')));req.on('error',reject);});
    if([301,302,303,307,308].includes(response.statusCode)&&response.headers.location){response.resume();target=url(response.headers.location,target);continue;}
    if(response.statusCode<200||response.statusCode>=300){response.resume();throw Error('MEDIA_HTTP_'+response.statusCode);}
    if(response.statusCode===206){const m=/bytes (\d+)-(\d+)\/(\d+|\*)/.exec(response.headers['content-range']||'');if(!m||(range&&(Number(m[1])!==range.start||Number(m[2])!==range.end))||(!range&&(m[1]!=='0'||Number(m[2])+1!==Number(m[3])))){response.resume();throw Error('MEDIA_PARTIAL_RESPONSE');}}
    if(!file){const chunks=[];let bytes=0;for await(const chunk of response){bytes+=chunk.length;if(bytes>limit){response.destroy();throw Error('MANIFEST_SIZE_LIMIT');}chunks.push(chunk);}return {body:Buffer.concat(chunks),url:target,headers:response.headers};}
    let bytes=0,position=0;const filter=new Transform({transform(chunk,encoding,callback){
      let value=chunk;if(range&&response.statusCode===200){const start=Math.max(0,range.start-position),end=Math.min(chunk.length,range.end+1-position);value=end>start?chunk.subarray(start,end):Buffer.alloc(0);position+=chunk.length;}
      bytes+=value.length;onBytes?.(value.length);callback(null,value);
    }});
    await pipeline(response,filter,fs.createWriteStream(file+'.part',{flags:'wx'}));
    if(range&&bytes!==range.end-range.start+1)throw Error('MEDIA_RANGE_LENGTH_MISMATCH');
    fs.renameSync(file+'.part',file);return {bytes,url:target,headers:response.headers};
  }throw Error('MEDIA_REDIRECT_LIMIT');
}
async function manifest(s,candidate,signal){
  const entry=candidate.network_id?s.requests.get(candidate.network_id):null;
  if(entry?.body?.length&&entry.row.status>=200&&entry.row.status<300)return {body:entry.body,url:entry.row.url};
  if(entry&&entry.row.method!=='GET')throw Error('MANIFEST_BODY_UNAVAILABLE_NO_POST_REPLAY');
  return get(s,candidate.url,{signal,base:candidate.base});
}
async function mpd(text,source,python,limit){
  const child=spawn(python,['-B','-X','utf8',path.join(__dirname,'browserkit','mpd.py')],{stdio:['pipe','pipe','pipe'],windowsHide:true});let out='',err='';child.stdout.setEncoding('utf8');child.stderr.setEncoding('utf8');
  const done=new Promise((resolve,reject)=>{child.on('error',reject);child.on('exit',code=>code?reject(Error('DASH_MANIFEST_UNSUPPORTED_OR_INVALID')):resolve());child.stdout.on('data',c=>{out+=c;if(out.length>12*1024*1024)child.kill();});child.stderr.on('data',c=>{err+=c;if(err.length>4096)child.kill();});});
  child.stdin.on('error',()=>{});child.stdin.end(JSON.stringify({xml:text,url:source,limit}));const timer=setTimeout(()=>child.kill(),10000);try{await done;return JSON.parse(out);}finally{clearTimeout(timer);}
}
function kind(entry){const type=(entry.row.response_headers?.['content-type']||'').toLowerCase(),u=entry.row.url.split('?')[0];if(/mpegurl/.test(type)||/\.m3u8$/i.test(u)||entry.body?.subarray(0,7).toString()==='#EXTM3U')return 'hls';if(/dash\+xml/.test(type)||/\.mpd$/i.test(u))return 'dash';if(/^(video|audio)\//.test(type)||entry.row.type==='media'||/\.(mp4|webm|m4a|mp3|aac|ogg|flac|ts|m4s)$/i.test(u))return 'direct';return null;}
async function inspect(s,python,p={}){
  if(!s.mediaStreams){s.mediaStreams=new Map();s.mediaKeys=new Map();}
  const players=[];for(const [page_id,page]of s.pages){if(page.isClosed())continue;try{const list=await page.evaluate(()=>Array.from(document.querySelectorAll('video,audio')).map((v,index)=>({index,tag:v.tagName.toLowerCase(),current_src:v.currentSrc||v.src,paused:v.paused,current_time:v.currentTime,duration:Number.isFinite(v.duration)?v.duration:null,ready_state:v.readyState,encrypted:!!v.mediaKeys})));for(const p of list)players.push({page_id,...p});}catch{}}
  const entries=[...s.requests.values()].map(e=>({entry:e,kind:kind(e)})).filter(x=>x.kind);
  for(const p of players)if(/^https?:/.test(p.current_src)&&!entries.some(x=>x.entry.row.url===p.current_src))entries.push({kind:'direct',entry:{row:{url:p.current_src,type:'media',page_id:p.page_id}}});
  const unique=[...new Map(entries.map(e=>[e.kind+'|'+e.entry.row.url,e])).values()];
  const ordered=[...unique.filter(e=>e.kind!=='direct'),...unique.filter(e=>e.kind==='direct')];
  const offset=p.offset||0,limit=p.limit||20,deadline=Date.now()+20000;
  const chosenEntries=ordered.slice(offset,offset+limit);
  const found=[];for(const {entry,kind:format}of chosenEntries){
    const key=format+'|'+entry.row.url;let sid=s.mediaKeys.get(key);if(!sid){sid=id();s.mediaKeys.set(key,sid);}
    const candidate={stream_id:sid,url:entry.row.url,network_id:entry.row.id,kind:format,page_id:entry.row.page_id,encrypted_player:players.some(p=>p.encrypted&&p.current_src===entry.row.url)};s.mediaStreams.set(sid,candidate);
    let info={};if(entry.body?.length&&format==='hls'){try{const plan=hls(entry.body.toString('utf8'),candidate.url);info={...plan,variants:plan.variants.sort((a,b)=>b.bandwidth-a.bandwidth).map((v,variant_index)=>({...v,variant_index,url:display(v.url)})),renditions:plan.renditions.map(v=>({...v,URI:undefined,url:v.url?display(v.url):null}))};}catch{info={manifest_error:'Unparseable HLS'};}}
    if(entry.body?.length&&format==='dash'&&Date.now()<deadline){try{const plan=await mpd(entry.body.toString('utf8'),candidate.url,python,20);info={live:plan.live,duration_seconds:plan.duration_seconds,protected:plan.protected,representations:plan.representations.map(r=>({id:r.id,kind:r.kind,bandwidth:r.bandwidth,width:r.width,height:r.height,codecs:r.codecs,language:r.language,sampled_segments:r.segments.length,truncated:r.truncated,needs_observed_segments:!!r.needs_observed_segments}))};}catch{info={manifest_error:'Unsupported DASH manifest'};}}
    found.push({...candidate,url:display(candidate.url),matches_player:players.some(p=>p.current_src===candidate.url),mime_type:entry.row.response_headers?.['content-type'],...info});
  }
  return {players:players.slice(0,100).map(p=>({...p,current_src:display(p.current_src)||p.current_src})),streams:found,total:ordered.length,offset,notice:'HTTP media, HLS/DASH and their observed assets are discoverable. blob/MediaSource refers to underlying manifests/segments; an encrypted player is not a decryptable stream.'};
}
function assetName(value,range){const ext=/\.([a-zA-Z0-9]{1,8})$/.exec(new URL(value).pathname)?.[1]||'bin';return crypto.createHash('sha256').update(value+'|'+JSON.stringify(range||null)).digest('hex').slice(0,24)+'.'+ext;}
function rangeValue(value,offset=0){if(!value)return null;const m=/^(\d+)(?:@(\d+))?$/.exec(value);if(!m)throw Error('HLS_RANGE_INVALID');const start=m[2]===undefined?offset:Number(m[2]);return {start,end:start+Number(m[1])-1};}
async function remux(ffmpeg,input,output,signal){
  if(!ffmpeg)return {state:'unavailable',notice:'Bundle saved; no configured existing FFmpeg. Nothing was downloaded or executed from the page.'};
  try{await runFile(ffmpeg,['-nostdin','-v','error','-n','-protocol_whitelist','file,pipe,data','-allowed_extensions','ALL','-i',input,'-map','0:v?','-map','0:a?','-c','copy','-movflags','+faststart',output],{timeout:120000,windowsHide:true,maxBuffer:256*1024,signal});return {state:'completed',path:output};}catch{return {state:'failed',notice:'Local stream-copy remux failed; saved bundle is retained and no playable MP4 is claimed'};}
}
async function capture(s,p,{python,ffmpeg,redact}){
  const source=s.mediaStreams?.get(p.stream_id);if(!source)throw Error('STREAM_NOT_OWNED: inspect media_streams in this conversation first');
  if(source.kind==='direct'){if(source.encrypted_player)throw Error('ENCRYPTED_PLAYER_NOT_DECRYPTED');return {direct:true,candidate:source};}
  const did=id(),folder=path.join(s.dir,did+'-media');fs.mkdirSync(folder);
  const row={id:did,source:'media',kind:source.kind,state:'running',path:folder,bytes:0,files:0,segments:0,complete_vod:false};s.downloads.set(did,row);
  const controller=new AbortController();row.abort=()=>controller.abort();const signal=controller.signal,max=p.max_segments||1000;
  const saved=new Map(),playlists=new Map(),rangeEnds=new Map();let allocated=0,live=false,truncated=false,rootFile;
  async function save(value,range,base){
    value=url(value);const key=value+'|'+JSON.stringify(range||null);if(saved.has(key))return saved.get(key);
    if(++allocated>max*4+100)throw Error('MEDIA_SEGMENT_LIMIT');const name=assetName(value,range);saved.set(key,name);
    await get(s,value,{base,range,signal,file:path.join(folder,name),onBytes:n=>row.bytes+=n});row.files++;return name;
  }
  async function playlist(value,depth=0){
    if(depth>6)throw Error('HLS_PLAYLIST_DEPTH_LIMIT');if(playlists.has(value))return playlists.get(value);
    const name='playlist-'+playlists.size+'.m3u8';playlists.set(value,name);
    const data=await manifest(s,{url:value,network_id:value===source.url?source.network_id:null,base:source.url},signal);const text=data.body.toString('utf8'),plan=hls(text,data.url);
    if(plan.protected)throw Error('PROTECTED_HLS_NOT_DECRYPTED');
    if(plan.variants.length){
      const sorted=plan.variants.slice().sort((a,b)=>b.bandwidth-a.bandwidth),chosen=sorted[depth===0?(p.variant_index||0):0];if(!chosen)throw Error('HLS_VARIANT_NOT_FOUND');
      const child=await playlist(chosen.url,depth+1);let output='#EXTM3U\n#EXT-X-VERSION:7\n',extra='';
      for(const type of ['AUDIO','SUBTITLES']){
        const group=chosen[type];const matches=plan.renditions.filter(r=>r.TYPE===type&&r['GROUP-ID']===group&&r.url);if(!matches.length)continue;
        const r=matches.find(r=>p.audio_language&&r.LANGUAGE===p.audio_language)||matches.find(r=>r.DEFAULT==='YES')||matches[0];const local=await playlist(r.url,depth+1),gid=type.toLowerCase();
        output+=`#EXT-X-MEDIA:TYPE=${type},GROUP-ID="${gid}",NAME="saved",DEFAULT=YES,AUTOSELECT=YES,URI="${local}"\n`;extra+=`,${type}="${gid}"`;
      }
      const codecs=chosen.CODECS?`,CODECS="${chosen.CODECS.replace(/["\r\n]/g,'')}"`:'';const resolution=/^\d+x\d+$/.test(chosen.RESOLUTION||'')?`,RESOLUTION=${chosen.RESOLUTION}`:'';
      output+=`#EXT-X-STREAM-INF:BANDWIDTH=${chosen.bandwidth||1}${codecs}${resolution}${extra}\n${child}\n`;fs.writeFileSync(path.join(folder,name),output);row.files++;return name;
    }
    live ||= plan.live;let pendingRange=null,count=0;const lines=[];
    for(let line of text.replace(/^\uFEFF/,'').split(/\r?\n/)){
      if(line.startsWith('#EXT-X-PRELOAD-HINT')||line.startsWith('#EXT-X-RENDITION-REPORT')||line.startsWith('#EXT-X-START:'))continue;
      if(line.startsWith('#EXT-X-BYTERANGE:')){pendingRange=line.slice(17);continue;}
      if(line.trim()&&!line.startsWith('#')){
        if(++count>max){truncated=true;if(lines.at(-1)?.startsWith('#EXTINF:'))lines.pop();break;}const media=url(line.trim(),data.url);const range=rangeValue(pendingRange,rangeEnds.get(media)||0);if(range)rangeEnds.set(media,range.end+1);pendingRange=null;
        line=await save(media,range,data.url);row.segments++;
      }else if(line.includes('URI=')){
        const a=attrs(line);if(a.URI){const media=url(a.URI,data.url),range=rangeValue(a.BYTERANGE);const local=await save(media,range,data.url);line=line.replace(/URI=("[^"]*"|[^,]*)/,'URI="'+local+'"').replace(/,?BYTERANGE=("[^"]*"|[^,]*)/,'');}
      }
      lines.push(line);
    }
    if(!lines.some(l=>l.trim()==='#EXT-X-ENDLIST'))lines.push('#EXT-X-ENDLIST');
    fs.writeFileSync(path.join(folder,name),lines.join('\n'));row.files++;return name;
  }
  const timer=setTimeout(()=>controller.abort(),3600000);
  (async()=>{
    try{
      if(source.kind==='hls'){rootFile=await playlist(source.url);if(!row.segments)throw Error('HLS_NO_COMPLETE_SEGMENTS');row.output_kind='hls_bundle';}
      else{
        const data=await manifest(s,source,signal),plan=await mpd(data.body.toString('utf8'),data.url,python,max);if(plan.protected)throw Error('PROTECTED_DASH_NOT_DECRYPTED');live=plan.live;
        const selected=[];for(const r of plan.representations){if(r.protected)continue;const key=r.period+'|'+r.kind;const previous=selected.findIndex(v=>v.key===key);if(previous<0)selected.push({key,r});else if(r.bandwidth>selected[previous].r.bandwidth)selected[previous]={key,r};}
        if(!selected.length)throw Error('DASH_NO_REPRESENTATIONS');
        const escape=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c]));
        const periods=new Map();
        for(const {r}of selected){
          let body='';truncated ||= r.truncated;
          if(r.single_file)body='<BaseURL>'+await save(r.single_file.url,null,data.url)+'</BaseURL>';
          else{
            if(!r.segments.length)throw Error('DASH_SEGMENTS_NOT_RESOLVED: inspect observed network assets instead of guessing live URLs');
            const scale=r.timescale||1;body=`<SegmentList timescale="${scale}"${r.duration?' duration="'+r.duration+'"':''}${r.presentation_time_offset?' presentationTimeOffset="'+r.presentation_time_offset+'"':''}>`;
            function bytes(value){const m=/^(\d+)-(\d+)$/.exec(value||'');return m?{start:Number(m[1]),end:Number(m[2])}:null;}
            if(r.initialization)body+='<Initialization sourceURL="'+await save(r.initialization.url,bytes(r.initialization.range),data.url)+'"/>';
            if(r.segments.every(v=>v.duration))body+='<SegmentTimeline>'+r.segments.map(v=>`<S t="${v.time}" d="${v.duration}"/>`).join('')+'</SegmentTimeline>';
            for(const seg of r.segments){body+='<SegmentURL media="'+await save(seg.url,bytes(seg.range),data.url)+'"/>';row.segments++;}body+='</SegmentList>';
          }
          const node=`<AdaptationSet mimeType="${escape(r.mime_type)}" contentType="${escape(r.kind)}"><Representation id="${escape(r.id)}" bandwidth="${r.bandwidth}" codecs="${escape(r.codecs)}"${r.width?' width="'+escape(r.width)+'"':''}${r.height?' height="'+escape(r.height)+'"':''}>${body}</Representation></AdaptationSet>`;
          const part=periods.get(r.period)||{start:r.period_start,duration:r.period_duration,nodes:[]};part.nodes.push(node);periods.set(r.period,part);
        }
        const document='<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static"'+(plan.duration_seconds?' mediaPresentationDuration="PT'+plan.duration_seconds+'S"':'')+'>'+[...periods.values()].map(v=>'<Period start="PT'+(v.start||0)+'S"'+(v.duration?' duration="PT'+v.duration+'S"':'')+'>'+v.nodes.join('')+'</Period>').join('')+'</MPD>';
        rootFile='stream.mpd';fs.writeFileSync(path.join(folder,rootFile),document);row.files++;row.output_kind='dash_bundle';
      }
      row.manifest_path=path.join(folder,rootFile);row.live_snapshot=live;row.truncated=truncated;row.complete_vod=!live&&!truncated;
      if(p.remux){row.remux=await remux(ffmpeg,row.manifest_path,path.join(folder,'video.mp4'),signal);if(row.remux.state==='completed')row.mp4_path=row.remux.path;}
      row.state='completed';fs.writeFileSync(path.join(folder,'capture.json'),JSON.stringify(redact({...row,abort:undefined}),null,2));
    }catch(e){row.state=signal.aborted?'cancelled':'failed';row.error=/^[A-Z][A-Z0-9_: ]+$/.test(e.message)?e.message:'MEDIA_CAPTURE_FAILED';row.complete_vod=false;}
    finally{clearTimeout(timer);delete row.abort;}
  })();return {download_id:did,state:'running',path:folder,notice:'Finite capture of the selected clear stream; query downloads. Live windows/limits are reported, and only a successful local remux yields mp4_path.'};
}
module.exports={inspect,capture,hls,mpd};
