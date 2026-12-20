"""Bound message plans, attachment snapshots and never-replayed unknown sends."""
from pathlib import Path
from email.utils import parseaddr
import base64,hashlib,mimetypes,re
from .state import Journal,Vault,lock
from .http import HTTP,LoginRequired,NetworkUnavailable
from .auth import Auth

class Engine:
    def __init__(self,home,http=None,auth=None):
        self.home=Path(home);self.journal=Journal(home);self.vault=Vault(home);self.http=http or HTTP(home);self.auth=auth or Auth(home,self.http)
    def resolve(self,channel,mode):
        if channel not in ('mail','sms') or mode not in ('auto','lan','public'):raise ValueError('Select mail/sms and auto/lan/public')
        if mode=='auto':
            try:return 'lan',self.http.probe(channel,'lan')
            except NetworkUnavailable:mode='public'
        return mode,self.http.probe(channel,mode)
    @staticmethod
    def login_required(channel):
        return {'state':'login_required','opened':False,'interaction_required':True,
                'channel':channel,'transport':'public','login_tool':'login',
                'login_arguments':{'channel':channel},
                'message':'Public SSO requires manual authentication. Use the login tool when ready to open its browser window.'}
    def status(self,channel='mail',mode='auto'):
        try:
            selected,data=self.resolve(channel,mode)
            if channel=='sms':data={'count':data['count'],'updated_at':data.get('updated_at'),'source':'background-history','update_interval_seconds':30,'read_only':True}
            return {'channel':channel,'transport':selected,'reachable':True,'api':data,'session':self.auth.status()}
        except LoginRequired:return {**self.login_required(channel),'reachable':False}
    def prepare(self,channel,request_id,recipients,content,subject='',attachments=None,mode='auto'):
        if channel not in ('mail','sms') or mode not in ('auto','lan','public'):raise ValueError('Select mail/sms and auto/lan/public')
        if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',request_id):raise ValueError('Use one stable request_id (8–80 letters/digits/_/-) per user-requested message; reuse it after timeout')
        if not isinstance(content,str) or not content.strip() or len(content)>200000:raise ValueError('Message content must contain 1–200000 characters')
        if attachments is not None and (not isinstance(attachments,list) or len(attachments)>50 or not all(isinstance(p,str) for p in attachments)):raise ValueError('Choose up to 50 attachment file paths')
        if not isinstance(recipients,list) or not recipients or not all(isinstance(r,str) and r.strip() and not any(c in r for c in '\r\n\0') for r in recipients):raise ValueError('Explicit recipients are required; no server default recipient is used')
        recipients=[r.strip() for r in recipients]
        if channel=='sms':
            if len(recipients)!=1 or not re.fullmatch(r'\+?[0-9]{3,20}',recipients[0]):raise ValueError('Select exactly one valid SMS phone number')
            if attachments or subject:raise ValueError('SMS does not accept attachments or a subject')
            payload={'phone':recipients[0],'content':content,'request_id':'robot-'+request_id}
        else:
            if not isinstance(subject,str) or len(subject)>998 or any(c in subject for c in '\r\n\0'):raise ValueError('Invalid mail subject')
            if len(recipients)>100 or any(parseaddr(r)[1]!=r or r.count('@')!=1 or any(c.isspace() for c in r) for r in recipients):raise ValueError('Use explicit plain email addresses (up to 100)')
            payload={'recipients':recipients,'subject':subject or '无主题','body':content,'attachments':[]}
        overview=[];total=0
        for raw in attachments or []:
            path=Path(raw)
            if not path.is_absolute() or path.is_symlink() or not path.is_file() or path.stat().st_size<1:raise ValueError('Attachments require explicit absolute paths to non-empty regular files')
            with path.open('rb') as stream:data=stream.read(20*1024*1024-total+1)
            if not data:raise ValueError('Attachment became empty before its snapshot; nothing was prepared')
            total+=len(data)
            if total>20*1024*1024:raise ValueError('Attachments exceed the server total limit of 20 MiB')
            if any(c in path.name for c in '\r\n\0'):raise ValueError('Invalid attachment filename')
            payload['attachments'].append({'filename':path.name,'content_type':mimetypes.guess_type(path.name)[0] or 'application/octet-stream','content_base64':base64.b64encode(data).decode()})
            overview.append({'filename':path.name,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})
        plan={'channel':channel,'mode':mode,'request_id':'robot-'+request_id,'payload':payload,'attachments':overview,'epoch':self.vault.load().get('epoch',0)}
        return self.public(self.journal.prepare('robot-'+request_id,plan))
    @staticmethod
    def public(item):
        p=item['plan'];payload=p['payload']
        return {k:v for k,v in item.items() if k!='plan'}|{'preview':{'channel':p['channel'],'mode':p['mode'],'recipients':payload.get('recipients',[payload.get('phone')]),'subject':payload.get('subject'),'content':payload.get('body',payload.get('content')),'attachments':p['attachments']}}
    def send(self,operation_id,plan_hash):
        # Serializes sends with logout/session replacement, including separate MCP processes.
        with lock(self.home,'send'):
            item=self.journal.get(operation_id);plan=item['plan']
            if item['plan_hash']!=plan_hash:raise ValueError('Message preview changed; nothing was sent')
            if item['state']!='prepared':return self.public(item)
            try:mode,_=self.resolve(plan['channel'],plan['mode'])
            except LoginRequired:return {**self.public(item),**self.login_required(plan['channel']),
                'not_sent':True,'operation_state':'prepared',
                'message':'Public SSO is required. Use the login tool when ready to open its browser window, then retry this SAME operation_id/plan_hash. Nothing was sent.'}
            if mode=='public' and self.vault.load().get('epoch',0)!=plan['epoch']:raise ValueError('ACCOUNT_CHANGED: prepare a new plan after reviewing the message; old public plan cannot execute')
            if not self.journal.claim(operation_id,plan_hash):return self.public(self.journal.get(operation_id))
            try:
                status,value=self.http.request(plan['channel'],mode,'/api/send','POST',plan['payload'],plan['request_id'])
                if 200<=status<300 and value.get('success') is True:
                    result={k:value[k] for k in ('success','message','request_id','from','to','local_saved','sent_copy_status','warning') if k in value}
                    result.update(transport=mode,delivery='accepted by owner API; not a recipient delivery/read receipt')
                    self.journal.finish(operation_id,'sent',result)
                else:self.journal.finish(operation_id,'unknown',{'http_status':status,'retry_sent':False,'message':'API did not confirm success. Check the actual service; do not create another request_id to resend.'})
            except Exception:
                self.journal.finish(operation_id,'unknown',{'retry_sent':False,'message':'Response unconfirmed (including SSO expiring after preflight). Do not resend or change request_id; inspect the service.'})
            return self.public(self.journal.get(operation_id))
    def operation_status(self,operation_id):
        value=self.public(self.journal.get(operation_id));value['remote_reconciled']=False
        value['note']='Local durable receipt only. Existing APIs have no inspected read-only operation-status endpoint; unknown is never resent.'
        return value
    def list_sms(self,limit=20,phone='',contains='',mode='auto'):
        if type(limit)is not int or not 1<=limit<=100:raise ValueError('limit must be 1–100')
        try:
            selected,data=self.resolve('sms',mode)
        except LoginRequired:return self.login_required('sms')
        rows=[m for m in data['messages'] if phone in str(m.get('phone','')) and contains in str(m.get('content',''))]
        return {'transport':selected,'updated_at':data.get('updated_at'),'total_matching':len(rows),'messages':rows[:limit],'source':'background-history','update_interval_seconds':30,'read_only':True}
    def list_emails(self,limit=20,contains='',mode='auto'):
        if type(limit)is not int or not 1<=limit<=100:raise ValueError('limit must be 1–100')
        try:
            selected,_=self.resolve('mail',mode);status,data=self.http.request('mail',selected,'/api/emails')
        except LoginRequired:return self.login_required('mail')
        rows=data.get('emails')
        if status!=200 or not isinstance(rows,list):raise ValueError('Mail response schema did not match')
        rows=[m for m in rows if contains in str(m.get('subject','')) or contains in str(m.get('body',''))]
        return {'transport':selected,'cached':True,'total_matching':len(rows),'emails':rows[:limit]}
