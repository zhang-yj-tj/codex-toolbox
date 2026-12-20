"""Optional native login window: secrets stay out of chat and MCP arguments."""
from pathlib import Path
import os,queue,shutil,subprocess,threading,uuid
from .state import Store,digest,lock
from .remote import Client,origin

def save_login(home,provider,server,token,expected_login=None,select=True):
    if provider not in ('github','gogs','gitea') or not token or any(c.isspace() for c in token):raise ValueError('Select a provider and a valid personal access token')
    account={'provider':provider,'origin':origin(server),'token':token};account['login']=Client(account).identity()
    if expected_login and account['login']!=expected_login:raise ValueError('ACCOUNT_IDENTITY_MISMATCH: the existing CLI login belongs to a different account')
    account['id']=digest({'origin':account['origin'],'provider':provider,'login':account['login']})[:24]
    with lock(home):
        store=Store(home);value=store.accounts();value['accounts'][account['id']]=account
        if select or account['origin'] not in value['active']:value['active'][account['origin']]=account['id']
        value['epoch']=uuid.uuid4().hex;store.save_accounts(value)
    return {k:v for k,v in account.items() if k!='token'}

def reuse_github_cli_login(home,expected_login=None,select=False):
    """Reuse the official local CLI login in memory and the existing DPAPI store."""
    executable=shutil.which('gh')
    if not executable:raise ValueError('GH_NOT_AVAILABLE: GitHub CLI is optional; use an existing saved publisher account')
    env={k:v for k,v in os.environ.items() if k.upper() not in ('GH_TOKEN','GITHUB_TOKEN','GH_ENTERPRISE_TOKEN','GITHUB_ENTERPRISE_TOKEN')}
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    try:value=subprocess.run([executable,'auth','token','--hostname','github.com'],env=env,capture_output=True,timeout=15,creationflags=flags)
    except (OSError,subprocess.TimeoutExpired):raise ValueError('GH_LOGIN_UNAVAILABLE: preserve saved accounts and inspect the local CLI') from None
    if value.returncode:raise ValueError('GH_LOGIN_UNAVAILABLE: no usable CLI credential was returned; existing accounts were preserved')
    return save_login(home,'github','https://github.com',value.stdout.decode().strip(),expected_login,select)

def alive(pid):
    if not isinstance(pid,int) or pid<=0:return False
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True);kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)];kernel.GetExitCodeProcess.restype=wintypes.BOOL
        kernel.CloseHandle.argtypes=[wintypes.HANDLE];kernel.CloseHandle.restype=wintypes.BOOL
        handle=kernel.OpenProcess(0x1000,False,pid)
        if not handle:return False
        try:
            code=wintypes.DWORD();return bool(kernel.GetExitCodeProcess(handle,ctypes.byref(code))) and code.value==259
        finally:kernel.CloseHandle(handle)
    try:os.kill(pid,0);return True
    except OSError:return False

def open_login(home):
    import sys
    with lock(home):
        store=Store(home);old=store.load('login',{})
        if old.get('state')=='open' and alive(old.get('pid')):return {'state':'login_window_open','reused':True}
        return {'state':'interaction_required','reused':False,'window_opened':False,'launch_mode':'background_tk','entry':str(Path(__file__).resolve().parents[1]/'background_ui.py'),'home':str(Path(home).resolve()),'notice':'Use the verified windows-cowork launch_app entry. Without it, provide the manual setup entry; never automatically launch a normal Tk root.'}

def gui(home, *, root_factory=None):
    import tkinter as tk
    from tkinter import ttk
    root=(root_factory or tk.Tk)();
    with lock(home):Store(home).save('login',{'state':'open','pid':os.getpid()})
    root.title('我的 Git 发布器 · 多平台登录');root.geometry('830x580')
    frame=ttk.Frame(root,padding=14);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='独立连接 GitHub / Gogs / Gitea，无需 OpenAI GitHub 插件。可保存多个账号，发布时复用。',wraplength=790).pack(anchor='w')
    form=ttk.Frame(frame);form.pack(fill='x',pady=12)
    provider=tk.StringVar(value='github');server=tk.StringVar(value='https://github.com');token=tk.StringVar()
    fields=[('平台',lambda parent:ttk.Combobox(parent,textvariable=provider,values=['github','gogs','gitea'],state='readonly')),('服务器 HTTPS 地址',lambda parent:ttk.Entry(parent,textvariable=server)),('个人访问令牌（加密保存）',lambda parent:ttk.Entry(parent,textvariable=token,show='*'))]
    for label,make_widget in fields:
        row=ttk.Frame(form);row.pack(fill='x',pady=4);ttk.Label(row,text=label,width=25).pack(side='left');make_widget(row).pack(side='left',fill='x',expand=True)
    ttk.Label(frame,text='令牌需有代码、Issue/PR及所需写权限。建仓查重还需可枚举全部个人公私库；classic/OAuth可凭完整 repo scope核对私库覆盖；否则需私有profile计数相符。工作流文件另需权限。令牌仅当前 Windows 用户加密保存，不进项目。',wraplength=780).pack(anchor='w')
    output=tk.Text(frame,height=15,wrap='word');output.pack(fill='both',expand=True,pady=10)
    events=queue.Queue();busy=False;buttons=[]
    def show(value):
        import json
        output.delete('1.0','end');output.insert('end',json.dumps(value,ensure_ascii=False,indent=2))
    def action(fn):
        nonlocal busy
        if busy:return
        busy=True
        for button in buttons:button.configure(state='disabled')
        show({'status':'正在处理，请勿重复点击'})
        def worker():
            try:events.put(('result',fn()))
            except ValueError as error:events.put(('error',str(error)))
            except Exception:events.put(('error','登录未完成，原有凭据已保留。请检查网络、权限和当前 Windows 身份。'))
        threading.Thread(target=worker,daemon=True).start()
    def poll():
        nonlocal busy
        try:
            kind,value=events.get_nowait();show({kind:value});busy=False;token.set('')
            for button in buttons:button.configure(state='normal')
        except queue.Empty:pass
        root.after(100,poll)
    def signin():
        p,s,t=provider.get(),server.get(),token.get();action(lambda:save_login(home,p,s,t))
    def gh_login():
        action(lambda:reuse_github_cli_login(home,select=True))
    bar=ttk.Frame(frame);bar.pack(fill='x')
    for label,callback in [('验证并保存账号',signin),('复用 GitHub CLI 已登录账号',gh_login),('查看所有账号',lambda:show(Store(home).list_accounts()))]:
        button=ttk.Button(bar,text=label,command=callback);button.pack(side='left',padx=4);buttons.append(button)
    def close():
        if busy:return
        with lock(home):Store(home).save('login',{'state':'closed','pid':os.getpid()})
        root.destroy()
    root.protocol('WM_DELETE_WINDOW',close);root.after(100,poll);show(Store(home).list_accounts());root.mainloop()
