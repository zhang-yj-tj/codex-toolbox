"""Read-only public discovery and immutable, inspected local add-on snapshots."""
from pathlib import Path, PurePosixPath
from html.parser import HTMLParser
import base64
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from .state import atomic, fingerprint, lease, plain, read

MAX_DOWNLOAD = 64 * 1024 * 1024
MAX_TREE = 256 * 1024 * 1024
SUPPORTED_GRANTS = {'none', 'GM_addStyle', 'GM.addStyle', 'GM_log', 'GM.log', 'GM_info', 'GM.info'}


def fetch(url, limit=MAX_DOWNLOAD):
    class Redirects(urllib.request.HTTPRedirectHandler):
        max_redirections = 5
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            validate_url(newurl)
            if urllib.parse.urlsplit(req.full_url).scheme == 'https' and urllib.parse.urlsplit(newurl).scheme != 'https':
                raise ValueError('ADDON_HTTPS_DOWNGRADE')
            return super().redirect_request(req, fp, code, msg, headers, newurl)
    validate_url(url)
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept-Encoding': 'identity'})
    try:
        with urllib.request.build_opener(Redirects()).open(req, timeout=18) as response:
            if response.status == 206: raise ValueError('ADDON_PARTIAL_DOWNLOAD')
            data = response.read(limit + 1)
            if len(data) > limit: raise ValueError('ADDON_DOWNLOAD_LIMIT')
            return data
    except urllib.error.HTTPError as error:
        raise ValueError('ADDON_HTTP_' + str(error.code)) from None
    except (OSError, urllib.error.URLError):
        raise ValueError('ADDON_NETWORK_UNAVAILABLE') from None


def validate_url(url):
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ('http', 'https') or not u.hostname or u.username or u.password:
        raise ValueError('ADDON_HTTP_URL_WITHOUT_CREDENTIALS_REQUIRED')


class Cards(HTMLParser):
    def __init__(self):
        super().__init__();self.rows=[];self.current=None;self.stack=[];self.texts={}
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        ident=a.get('id')
        if ident:self.texts.setdefault(ident,[])
        if tag not in ('img','br','input','meta','link','hr','source','wbr','area','base','embed','param','track','col'):self.stack.append((tag,ident))
        if tag=='a' and '/detail/' in a.get('href',''):
            self.current={'url':urllib.parse.urljoin('https://chromewebstore.google.com/',a['href']),'text':[],'labels':a.get('aria-labelledby','').split(),'descriptions':a.get('aria-describedby','').split()}
    def handle_data(self, data):
        if self.current:self.current['text'].append(data)
        for _,ident in self.stack:
            if ident:self.texts[ident].append(data)
    def handle_endtag(self, tag):
        if tag=='a' and self.current:
            m=re.search(r'/([a-p]{32})(?:[/?#]|$)',self.current['url'])
            if m:self.rows.append({'id':m[1],'name':' '.join(self.current['text']).strip()[:500],'url':self.current['url'],'_labels':self.current['labels'],'_descriptions':self.current['descriptions']})
            self.current=None
        for pos in range(len(self.stack)-1,-1,-1):
            if self.stack[pos][0]==tag:del self.stack[pos:];break


def search(source, query, limit=10):
    if not query.strip() or len(query)>200 or not 1<=limit<=20:raise ValueError('Bounded search query required')
    q=urllib.parse.quote(query.strip(),safe='')
    if source=='chrome':
        link='https://chromewebstore.google.com/search/'+q+'?hl=zh-CN'
        try:
            parser=Cards();parser.feed(fetch(link,4*1024*1024).decode('utf-8'))
            for row in parser.rows:
                label=' '.join(' '.join(parser.texts.get(i,[])) for i in row.pop('_labels')).strip()
                row['name']=label[:500] or row['name'] or urllib.parse.unquote(row['url'].split('/detail/',1)[1].split('/')[0])
                row['description']=' '.join(' '.join(parser.texts.get(i,[])) for i in row.pop('_descriptions')).strip()[:1200]
            rows=list({r['id']:r for r in parser.rows}.values())[:limit]
        except ValueError as e:return {'source':source,'status':str(e),'candidates':[],'search_url':link,'installed':False}
    elif source=='greasyfork':
        link='https://greasyfork.org/zh-CN/scripts?q='+q
        try:
            value=json.loads(fetch('https://api.greasyfork.org/en/scripts.json?q='+q,4*1024*1024))
            if not isinstance(value,list):raise ValueError('ADDON_SEARCH_FORMAT_CHANGED')
            rows=[{k:r.get(k) for k in ('id','name','description','url','code_url','version','license','total_installs','daily_installs')} for r in value[:limit]]
        except (ValueError,TypeError):return {'source':source,'status':'unavailable_or_restricted','candidates':[],'search_url':link,'installed':False}
    else:raise ValueError('Choose chrome or greasyfork')
    return {'source':source,'status':'results' if rows else 'no_results_or_page_changed','candidates':rows,'search_url':link,'installed':False,'notice':'Search never loads code. Present candidates; load only the user-selected item.'}


def script_info(code):
    block=re.search(r'//\s*==UserScript==([\s\S]*?)//\s*==/UserScript==',code)
    meta={}
    if block:
        for key,value in re.findall(r'^\s*//\s*@([\w-]+)\s+([^\r\n]+)',block[1],re.M):meta.setdefault(key,[]).append(value.strip())
    grants=meta.get('grant',['none'])
    unsupported=[g for g in grants if g not in SUPPORTED_GRANTS]
    requires=meta.get('require',[]);resources=meta.get('resource',[])
    supported=bool(block and (meta.get('match') or meta.get('include')) and not unsupported and not requires and not resources and meta.get('run-at',['document-idle'])[0] in ('document-start','document-end','document-idle'))
    return {'name':meta.get('name',['Local script'])[0],'version':meta.get('version',['unknown'])[0],'matches':meta.get('match',[]),'includes':meta.get('include',[]),'excludes':meta.get('exclude',[])+meta.get('exclude-match',[]),'grants':grants,'requires':requires,'resources':resources,'connect':meta.get('connect',[]),'run_at':meta.get('run-at',['document-idle'])[0],'noframes':bool(meta.get('noframes')) or bool(block and re.search(r'//\s*@noframes\s*(?:\r?\n|$)',block[1])),'builtin_supported':supported,'unsupported_grants':unsupported,'metadata_present':bool(block),'notice':'Built-in DOM script runner supports none/addStyle/log/info only. Other GM APIs/dependencies require a real user-selected script-manager extension; nothing is silently ignored.'}


def tree_hash(root):
    h=hashlib.sha256();total=0;count=0
    for p in sorted(root.rglob('*'),key=lambda p:p.relative_to(root).as_posix()):
        plain(p)
        if p.is_file():
            b=p.read_bytes();total+=len(b);count+=1
            if len(b)>MAX_DOWNLOAD or total>MAX_TREE or count>3000:raise ValueError('ADDON_TREE_LIMIT')
            h.update(p.relative_to(root).as_posix().encode()+b'\0'+hashlib.sha256(b).digest())
    if not count:raise ValueError('ADDON_EMPTY')
    return h.hexdigest()


def unzip(data, dest):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos=z.infolist();seen=set()
        if len(infos)>3000 or sum(i.file_size for i in infos)>MAX_TREE:raise ValueError('ADDON_ZIP_LIMIT')
        for i in infos:
            raw=i.orig_filename
            parts=PurePosixPath(raw).parts
            key=raw.rstrip('/').casefold()
            if not parts or raw.startswith('/') or '\\' in raw or ':' in raw or re.search(r'[\x00-\x1f]',raw) or any(v in ('.','..') or v.endswith(('.', ' ')) or re.match(r'^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)',v,re.I) for v in parts) or key in seen or (i.external_attr>>16)&0o170000==0o120000 or i.file_size>MAX_DOWNLOAD:raise ValueError('ADDON_UNSAFE_ZIP')
            seen.add(key)
            target=dest.joinpath(*parts);plain(target)
            if i.is_dir():target.mkdir(parents=True,exist_ok=True)
            else:target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(z.read(i))


def proto(data):
    def integer(pos):
        value=0
        for shift in range(0,70,7):
            if pos>=len(data):raise ValueError('ADDON_INVALID_CRX')
            b=data[pos];pos+=1;value|=(b&127)<<shift
            if b<128:return value,pos
        raise ValueError('ADDON_INVALID_CRX')
    pos=0;out={}
    while pos<len(data):
        tag,pos=integer(pos)
        if tag&7==0:_,pos=integer(pos);continue
        if tag&7!=2:raise ValueError('ADDON_INVALID_CRX')
        size,pos=integer(pos)
        if size>len(data)-pos:raise ValueError('ADDON_INVALID_CRX')
        out.setdefault(tag>>3,[]).append(data[pos:pos+size]);pos+=size
    return out


def crx(data, expected=None):
    if len(data)<12 or data[:4]!=b'Cr24' or struct.unpack('<I',data[4:8])[0]!=3:raise ValueError('ADDON_CRX3_REQUIRED')
    length=struct.unpack('<I',data[8:12])[0];offset=12+length
    if length>1024*1024 or offset>=len(data):raise ValueError('ADDON_INVALID_CRX')
    header=proto(data[12:offset]);signed=header.get(10000,[b''])[0];identity=proto(signed).get(1,[b''])[0]
    if len(identity)!=16:raise ValueError('ADDON_CRX_ID_INVALID')
    ext_id=''.join(chr(97+(v>>4))+chr(97+(v&15)) for v in identity)
    if expected and ext_id!=expected:raise ValueError('ADDON_STORE_ID_MISMATCH')
    node=os.environ.get('ISOLATED_BROWSER_NODE') or shutil.which('node')
    if not node:raise ValueError('Node required to verify CRX3 signature')
    for proof in header.get(2,[])+header.get(3,[]):
        row=proto(proof);public=row.get(1,[b''])[0];signature=row.get(2,[b''])[0]
        if hashlib.sha256(public).digest()[:16]!=identity:continue
        message=b'CRX3 SignedData\x00'+struct.pack('<I',len(signed))+signed+data[offset:]
        payload=json.dumps({'key':base64.b64encode(public).decode(),'signature':base64.b64encode(signature).decode(),'data':base64.b64encode(message).decode()}).encode()
        js="let s='';process.stdin.on('data',c=>s+=c);process.stdin.on('end',()=>{try{let v=JSON.parse(s);process.stdout.write(String(require('crypto').verify('sha256',Buffer.from(v.data,'base64'),{key:Buffer.from(v.key,'base64'),format:'der',type:'spki'},Buffer.from(v.signature,'base64'))))}catch{process.stdout.write('false')}});"
        r=subprocess.run([node,'-e',js],input=payload,capture_output=True,timeout=10,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        if r.returncode==0 and r.stdout==b'true':return data[offset:],base64.b64encode(public).decode(),ext_id
    raise ValueError('ADDON_CRX_SIGNATURE_INVALID')


class Artifacts:
    def __init__(self, home):self.home=plain(home)
    def load(self, ident):
        if not re.fullmatch(r'[a-f0-9]{64}',ident):raise ValueError('ADDON_ID_INVALID')
        folder=plain(self.home/'addons'/ident);meta=read(folder/'review.json')
        if not meta or tree_hash(folder/'payload')!=meta['tree_sha256']:raise ValueError('ADDON_SNAPSHOT_CHANGED')
        return folder,meta
    def prepare(self,kind,source,request_id):
        if kind not in ('extension','userscript') or not request_id or len(request_id)>200:raise ValueError('Invalid preparation')
        signature=fingerprint({'kind':kind,'source':source});receipt=self.home/'addon-requests'/(fingerprint(request_id)+'.json')
        with lease(self.home,'addon-prepare'):
            previous=read(receipt)
            if previous:
                if previous['signature']!=signature:raise ValueError('REQUEST_CONFLICT')
                _,meta=self.load(previous['artifact_id']);return meta
            self.home.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(prefix='addon-prepare-',dir=self.home) as td:
                temp=Path(td);payload=temp/'payload';payload.mkdir();public_key=None;store_id=None
                if kind=='extension' and (re.fullmatch(r'[a-p]{32}',source) or re.match(r'https://chromewebstore\.google\.com/detail/',source)):
                    m=re.search(r'([a-p]{32})(?:[/?#]|$)',source)
                    if not m:raise ValueError('ADDON_STORE_ID_INVALID')
                    store_id=m[1]
                    source='https://clients2.google.com/service/update2/crx?response=redirect&prodversion=158.0.0.0&acceptformat=crx3&x='+urllib.parse.quote('id='+store_id+'&installsource=ondemand&uc',safe='')
                local=None if source.startswith(('http://','https://')) else plain(source)
                if local and local.is_dir():
                    if kind!='extension':raise ValueError('Choose a userscript file')
                    tree_hash(local)
                    for p in local.rglob('*'):
                        target=payload/p.relative_to(local)
                        if p.is_dir():target.mkdir(parents=True,exist_ok=True)
                        elif p.is_file():target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(p.read_bytes())
                    original_sha=tree_hash(payload)
                else:
                    if local and (not local.is_file() or local.stat().st_size>MAX_DOWNLOAD):raise ValueError('ADDON_FILE_UNAVAILABLE_OR_TOO_LARGE')
                    data=local.read_bytes() if local else fetch(source)
                    original_sha=hashlib.sha256(data).hexdigest()
                    if kind=='userscript':
                        code=data.decode('utf-8-sig')
                        if len(data)>2*1024*1024:raise ValueError('ADDON_SCRIPT_LIMIT')
                        (payload/'script.user.js').write_bytes(code.encode())
                    else:
                        if data.startswith(b'Cr24'):data,public_key,store_id=crx(data,store_id)
                        elif store_id:raise ValueError('ADDON_STORE_CRX_REQUIRED')
                        unzip(data,payload)
                if kind=='extension':
                    manifest=payload/'manifest.json'
                    if not manifest.is_file():
                        candidates=list(payload.glob('*/manifest.json'))
                        if len(candidates)!=1:raise ValueError('ADDON_CHOOSE_MANIFEST_DIRECTORY')
                        actual=candidates[0].parent;target=temp/'extension';actual.rename(target);payload=target;manifest=payload/'manifest.json'
                    m=json.loads(manifest.read_text(encoding='utf-8-sig'))
                    if m.get('manifest_version')!=3:raise ValueError('ADDON_MANIFEST_V3_REQUIRED')
                    if public_key:
                        if m.get('key') and hashlib.sha256(base64.b64decode(m['key'])).digest()[:16]!=hashlib.sha256(base64.b64decode(public_key)).digest()[:16]:raise ValueError('ADDON_MANIFEST_ID_MISMATCH')
                        m['key']=public_key;manifest.write_bytes((json.dumps(m,ensure_ascii=False,indent=2)+'\n').encode())
                    info={'name':m.get('name','Unnamed extension'),'version':m.get('version'),'permissions':m.get('permissions',[]),'host_permissions':m.get('host_permissions',[]),'optional_permissions':m.get('optional_permissions',[]),'optional_host_permissions':m.get('optional_host_permissions',[]),'content_scripts':m.get('content_scripts',[]),'background':m.get('background',{}),'externally_connectable':m.get('externally_connectable'),'store_id':store_id,'crx_signature_verified':bool(public_key),'action':m.get('action',{}),'options_ui':m.get('options_ui',{}),'options_page':m.get('options_page')}
                else:info=script_info((payload/'script.user.js').read_text(encoding='utf-8'))
                digest=tree_hash(payload);ident=fingerprint({'kind':kind,'tree':digest})
                folder=self.home/'addons'/ident
                meta={'artifact_id':ident,'kind':kind,'original_sha256':original_sha,'tree_sha256':digest,'review_path':str(folder/'payload'),'loaded':False,**info}
                if not folder.exists():
                    folder.mkdir(parents=True);payload.rename(folder/'payload');atomic(folder/'review.json',meta)
                else:_,meta=self.load(ident)
                atomic(receipt,{'signature':signature,'artifact_id':ident})
                return meta
