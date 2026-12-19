"""One shared first-use masked SSH setup; no password tool or chat arguments."""
from pathlib import Path
import queue,threading
from .state import DPAPIUnavailable,Store,profile
def credential_window(parent,home):
 import tkinter as tk
 from tkinter import ttk
 from . import transport,runtime
 import sys,subprocess,json
 p=profile(home);store=Store(home);nodes={k:v for k,v in p['devices'].items() if 'host' in v}
 root=tk.Toplevel(parent);root.title('运维账号：共用加密凭据');root.geometry('650x330');frame=ttk.Frame(root,padding=16);frame.pack(fill='both',expand=True)
 selected=tk.StringVar(value=next(iter(nodes)));username=tk.StringVar();key_path=tk.StringVar();password=tk.StringVar();message=tk.StringVar();busy=False;events=queue.Queue()
 ttk.Label(frame,text='设备').grid(row=0,column=0,sticky='w');combo=ttk.Combobox(frame,textvariable=selected,values=list(nodes),state='readonly',width=44);combo.grid(row=0,column=1,pady=6)
 def dpapi_blocked():
  username.set('');key_path.set('');password.set('');button.configure(state='disabled')
  message.set('DPAPI_UNAVAILABLE：当前执行上下文无法使用 DPAPI。请回到原 Windows 用户环境重新打开本插件，不要重输、清除或覆盖凭据。')
 def choose(*unused):
  item=nodes[selected.get()]
  try:saved=store.load(item['credential_ref']) or {}
  except DPAPIUnavailable:
   dpapi_blocked();return
  if not busy:button.configure(state='normal')
  username.set(saved.get('username',item.get('username','')));key_path.set(saved.get('key_path',''));password.set('');message.set('已配置：普通使用直接复用；只有明确要重新认证时才在这里更新。' if saved else '首次使用：密码/密钥口令只在此窗口输入；成功后加密保存。')
 combo.bind('<<ComboboxSelected>>',choose)
 for row,label,var,masked in [(1,'用户名',username,False),(2,'私钥文件路径（可留空）',key_path,False),(3,'密码或密钥口令',password,True)]:
  ttk.Label(frame,text=label).grid(row=row,column=0,sticky='w');ttk.Entry(frame,textvariable=var,show='●' if masked else '',width=47).grid(row=row,column=1,pady=6)
 ttk.Label(frame,textvariable=message,wraplength=600).grid(row=4,column=0,columnspan=2,pady=12)
 def submit():
  nonlocal busy
  if busy:return
  if not runtime.status(home)['prepared']:message.set('先在主窗口准备离线环境，再打开凭据窗口。');return
  node=nodes[selected.get()];candidate={'username':username.get().strip()}
  if key_path.get().strip():candidate.update(key_path=key_path.get().strip(),key_passphrase=password.get() or None)
  else:candidate['password']=password.get()
  if not candidate['username'] or not candidate.get('key_path') and not candidate.get('password'):message.set('请填写用户名，以及密码或私钥路径。');return
  busy=True;button.configure(state='disabled');combo.configure(state='disabled');message.set('验证已有主机身份和账号；不会自动信任未知主机。')
  def worker():
   class Candidate:
    def load(self,target):return candidate if target==node['credential_ref'] else store.load(target)
   try:
    with transport.ssh(p,Candidate(),selected_device):pass
    store.save(node['credential_ref'],candidate);events.put(True)
   except DPAPIUnavailable as error:events.put(error)
   except Exception as error:events.put(type(error).__name__)
  selected_device=selected.get();threading.Thread(target=worker,daemon=True).start()
 def poll():
  nonlocal busy
  try:
   result=events.get_nowait();busy=False;password.set('');combo.configure(state='readonly')
   if isinstance(result,DPAPIUnavailable):dpapi_blocked()
   else:
    button.configure(state='normal');message.set('身份和账号验证成功，已加密保存；所有运维 Skill 共用。' if result is True else '未更新凭据：'+result+'。网络/主机身份问题不代表密码失效。')
  except queue.Empty:pass
  root.after(150,poll)
 button=ttk.Button(frame,text='验证并保存 / 重新认证',command=submit);button.grid(row=5,column=1,sticky='e');choose();poll()
