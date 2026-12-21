"""Canonical double-click settings window, JSON CLI and stdio MCP entry."""
from pathlib import Path
import argparse,json,sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from messages.state import default_home

VERSION='0.1.5'
SUPPORTED={'2024-11-05','2025-03-26','2025-06-18','2025-11-25'}
def tools():
    s={'type':'string'};channel={'type':'string','enum':['mail','sms']};mode={'type':'string','enum':['auto','lan','public']};limit={'type':'integer','minimum':1,'maximum':100}
    def t(name,description,props=None,required=None,read=False,idempotent=False,destructive=False):
        return {'name':name,'description':description,'inputSchema':{'type':'object','properties':props or {},'required':required or [],'additionalProperties':False},'annotations':{'readOnlyHint':read,'idempotentHint':idempotent,'destructiveHint':destructive,'openWorldHint':True}}
    return [
      t('service_status','Probe the exact owner mail/SMS API; auto prefers LAN and only falls back to public on network failure. Required public SSO is reported with the login entrypoint; this tool opens no window.',{'channel':channel,'mode':mode},read=True),
      t('login','Explicit interactive login: reuse the shared encrypted public SSO session or open a manual authentication window. The browser may activate on launch. Never sends a message.',{'channel':channel},['channel'],idempotent=True),
      t('session_status','Read local login progress and saved-session availability. A saved session is not proof it is still valid.',read=True,idempotent=True),
      t('logout','Only on explicit request: clear this plugin shared session and cancel its login window. Does not revoke the identity-provider session. Invalidates prepared public messages.',idempotent=True),
      t('prepare_message','Snapshot explicit recipients, content and chosen attachment files into an encrypted immutable plan. No network send. Reuse request_id for the same intent; a new ID is a new send.',{'channel':channel,'request_id':s,'recipients':{'type':'array','items':s,'minItems':1,'maxItems':100},'content':s,'subject':s,'attachments':{'type':'array','items':s,'maxItems':50},'mode':mode},['channel','request_id','recipients','content'],idempotent=True),
      t('send_message','Execute a matching prepared message once, only for an explicit send request. Return sent/sending/unknown or login_required (no window and no POST before authentication; retry the same plan). On BUSY, inspect message_status before retrying. Never automatically retries an unconfirmed POST; no extra human approval if the exact send is already requested.',{'operation_id':s,'plan_hash':s},['operation_id','plan_hash'],idempotent=True),
      t('message_status','Read the local durable receipt only; no inspected remote status endpoint exists. An unknown send is not resubmitted.',{'operation_id':s},['operation_id'],read=True,idempotent=True),
      t('list_sms','Read background-maintained SMS history with its updated_at timestamp. One GET, no CPE connection, manual sync, cleanup, notifications, read marking or deletion; background service updates independently every 30 seconds.',{'limit':limit,'phone':s,'contains':s,'mode':mode},read=True,idempotent=True),
      t('list_emails','Read cached owner mail and attachment metadata, filter subject/body. Does not mark read, delete, download or send.',{'limit':limit,'contains':s,'mode':mode},read=True)]

def dispatch(home,name,args):
    from messages.auth import Auth
    from messages.engine import Engine
    auth=Auth(home)
    if name=='session_status':return auth.status()
    if name=='login':return auth.open(**args)
    if name=='logout':return auth.logout()
    engine=Engine(home,auth=auth)
    mapping={'service_status':engine.status,'prepare_message':engine.prepare,'send_message':engine.send,'message_status':engine.operation_status,'list_sms':engine.list_sms,'list_emails':engine.list_emails}
    if name not in mapping:raise ValueError('Unknown message tool')
    return mapping[name](**args)

def mcp(home):
    while True:
        line=sys.stdin.buffer.readline(1024*1024+1)
        if not line:return
        ident=None
        try:
            if len(line)>1024*1024:raise ValueError('MCP input exceeds one MiB')
            request=json.loads(line);ident=request.get('id');method=request.get('method')
            if ident is None:continue
            if method=='initialize':
                requested=request.get('params',{}).get('protocolVersion')
                value={'protocolVersion':requested if requested in SUPPORTED else '2025-03-26','capabilities':{'tools':{}},'serverInfo':{'name':'robot-messages','version':VERSION}}
            elif method=='ping':value={}
            elif method=='tools/list':value={'tools':tools()}
            elif method=='tools/call':
                params=request.get('params',{})
                try:value={'content':[{'type':'text','text':json.dumps(dispatch(home,params['name'],params.get('arguments',{})),ensure_ascii=False)}]}
                except ValueError as error:value={'isError':True,'content':[{'type':'text','text':str(error)}]}
                except Exception:value={'isError':True,'content':[{'type':'text','text':'Message operation failed; inspect its existing receipt. No automatic resend was performed.'}]}
            else:
                print(json.dumps({'jsonrpc':'2.0','id':ident,'error':{'code':-32601,'message':'Unknown method'}}),flush=True);continue
            print(json.dumps({'jsonrpc':'2.0','id':ident,'result':value},ensure_ascii=False),flush=True)
        except Exception:print(json.dumps({'jsonrpc':'2.0','id':ident,'error':{'code':-32700,'message':'Invalid or oversized request'}}),flush=True)

def gui(home):
    import queue,threading,tkinter as tk
    from tkinter import ttk
    from messages.auth import Auth
    root=tk.Tk();root.title('我的消息机器人 · 邮件与短信');root.geometry('760x440');frame=ttk.Frame(root,padding=14);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='内网直接调用；点击登录可启动必要的公网 SSO 窗口。登录会话由当前 Windows 用户加密保存。',wraplength=710).pack(anchor='w')
    output=tk.Text(frame,wrap='word',height=18);output.pack(fill='both',expand=True,pady=12)
    bar=ttk.Frame(frame);bar.pack();buttons=[];events=queue.Queue();busy=False
    def action(name,args):
        nonlocal busy
        if busy:return
        busy=True
        for b in buttons:b.configure(state='disabled')
        output.delete('1.0','end');output.insert('end','处理中，请勿重复操作…')
        def work():
            try:events.put(dispatch(home,name,args))
            except Exception as error:events.put({'error':str(error)})
        threading.Thread(target=work,daemon=True).start()
    def poll():
        nonlocal busy
        try:
            value=events.get_nowait();output.delete('1.0','end');output.insert('end',json.dumps(value,ensure_ascii=False,indent=2));busy=False
            for b in buttons:b.configure(state='normal')
        except queue.Empty:pass
        root.after(150,poll)
    for label,name,args in [('登录邮件公网','login',{'channel':'mail'}),('登录短信公网','login',{'channel':'sms'}),('查看登录状态','session_status',{})]:
        b=ttk.Button(bar,text=label,command=lambda n=name,a=args:action(n,a));b.pack(side='left',padx=5);buttons.append(b)
    action('session_status',{});poll();root.mainloop()

def main():
    parser=argparse.ArgumentParser(description='Owner mail/SMS robot with shared encrypted SSO')
    parser.add_argument('--home',type=Path,default=default_home());sub=parser.add_subparsers(dest='command')
    sub.add_parser('mcp');sub.add_parser('status');sub.add_parser('setup')
    call=sub.add_parser('call');call.add_argument('--input',type=Path,required=True)
    worker=sub.add_parser('auth-worker');worker.add_argument('--channel',choices=['mail','sms'],required=True);worker.add_argument('--run-id',required=True)
    args=parser.parse_args()
    if args.command=='mcp':return mcp(args.home)
    if args.command=='auth-worker':
        from messages.auth import worker
        return worker(args.home,args.channel,args.run_id)
    if args.command in (None,'setup'):return gui(args.home)
    try:
        if args.command=='status':value=dispatch(args.home,'session_status',{})
        else:
            data=json.loads(args.input.read_text(encoding='utf-8'));value=dispatch(args.home,data['name'],data.get('arguments',{}))
        print(json.dumps(value,ensure_ascii=False));return 0
    except Exception as error:
        print(json.dumps({'error':str(error)},ensure_ascii=False),file=sys.stderr);return 1

if __name__=='__main__':
    try:sys.exit(main())
    except Exception:
        if len(sys.argv)==1:
            import tkinter.messagebox
            tkinter.messagebox.showerror('消息机器人启动失败','无法启动窗口。请检查 Python/Tk 和 Windows 用户权限；没有发送消息。')
        else:raise
