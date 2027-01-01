"""Explicit, local-only credential UI. Run only as the companion's child."""
import base64
import importlib.util
import os
from pathlib import Path
import sys


def wait_for_reply(root, reader, active, notify, timeout=90):
    """The owner can be waiting on a browser/account lock. Never block Tk."""
    from queue import SimpleQueue, Empty
    import threading
    import time
    handoff=SimpleQueue()
    deadline=time.monotonic()+timeout
    def listen():
        # This daemon owns a duplicate raw handle, not the interpreter's
        # buffered stdin lock. The editor can exit during a lost receipt.
        try:
            reply=reader()
        except Exception:
            reply=b''
        handoff.put(reply)
    def collect():
        if not active():return
        try: value=handoff.get_nowait()
        except Empty:
            if time.monotonic()<deadline:
                root.after(90,collect)
                return
            value=b''
        notify(value)
    threading.Thread(target=listen,daemon=True).start()
    root.after(90,collect)


def receive():
    duplicate=os.dup(sys.stdin.fileno())
    try:
        response=bytearray()
        while len(response)<24:
            part=os.read(duplicate,24-len(response))
            if not part:break
            response.extend(part)
            if b'\n' in response:break
        return bytes(response[:-1]) if response.endswith(b'\n') else b''
    finally:
        os.close(duplicate)


def show_inactive(root,fields):
    import ctypes
    from ctypes import wintypes
    api=ctypes.WinDLL('user32')
    api.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT];api.GetAncestor.restype=wintypes.HWND
    api.ShowWindow.argtypes=[wintypes.HWND,ctypes.c_int]
    api.GetWindowLongW.argtypes=[wintypes.HWND,ctypes.c_int]
    api.SetWindowLongW.argtypes=[wintypes.HWND,ctypes.c_int,wintypes.LONG]
    api.SetWindowPos.argtypes=[wintypes.HWND,wintypes.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,wintypes.UINT]
    api.IsWindowVisible.argtypes=[wintypes.HWND]
    hwnd=api.GetAncestor(root.winfo_id(),2)
    if not hwnd:return False
    # Keep this task's editor accessible from the taskbar without taking
    # focus on first show. Remove NOACTIVATE so a real click can activate it.
    style=(api.GetWindowLongW(hwnd,-20)|0x40000)&~0x80
    api.SetWindowLongW(hwnd,-20,style|0x08000000)
    api.ShowWindow(hwnd,4)
    root.update()
    api.SetWindowLongW(hwnd,-20,style&~0x08000000)
    api.SetWindowPos(hwnd,None,0,0,0,0,0x0037)
    style=api.GetWindowLongW(hwnd,-20)
    if (not api.IsWindowVisible(hwnd) or not root.winfo_ismapped() or not fields[1].winfo_viewable()
            or not style&0x40000 or style&(0x80|0x08000000)):
        return False
    return True


def window():
    import tkinter as tk
    from tkinter import ttk
    spec=importlib.util.spec_from_file_location('local_vault',Path(__file__).with_name('credential_vault.py'))
    vault=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vault)
    generation=sys.stdin.buffer.readline(40).decode('ascii').strip()
    vault.check(generation)
    root=tk.Tk()
    root.withdraw()
    root.title('超星 · 本机登录')
    root.resizable(False,False)
    root.report_callback_exception=lambda *_:None
    box=ttk.Frame(root,padding=(22,18));box.grid(sticky='nsew')
    ttk.Label(box,text='超星账号',font=('Microsoft YaHei UI',14,'bold')).grid(row=0,column=0,columnspan=2,sticky='w')
    ttk.Label(box,text='教师和学生共用当前账号。已有有效登录时将直接复用。').grid(row=1,column=0,columnspan=2,sticky='w',pady=(3,15))
    fields=[]
    for i,label in enumerate(('手机号或邮箱','密码'),2):
        ttk.Label(box,text=label).grid(column=0,row=i,sticky='w',pady=5)
        entry=ttk.Entry(box,show='●' if i==3 else '',width=34,exportselection=False)
        entry.grid(row=i,column=1,sticky='ew',padx=(10,0),pady=5)
        for event in ('<<Copy>>','<<Cut>>','<Button-2>','<Control-Insert>','<Shift-Delete>','<Control-c>','<Control-x>'):
            entry.bind(event,lambda _:'break')
        fields.append(entry)
    consent=tk.BooleanVar(value=False)
    ttk.Checkbutton(box,text='允许用当前 Windows 用户加密保存，并在后续需要时填入官方登录页。',variable=consent).grid(row=4,column=0,columnspan=2,sticky='w',pady=(10,3))
    ttk.Label(box,text='请在超星官网自行阅读并勾选协议。验证码和二次验证由本人完成。\n仅识别 passport2.chaoxing.com 的个人密码入口。',foreground='#505967').grid(row=5,column=0,columnspan=2,sticky='w')
    notice=ttk.Label(box,text='登录过期仍可能需要重新验证。切换账号后原保存信息会失效。',wraplength=425)
    notice.grid(row=6,column=0,columnspan=2,sticky='w',pady=(12,9))
    actions=ttk.Frame(box);actions.grid(column=0,row=7,columnspan=2,sticky='ew')
    def clear():
        for e in fields:e.delete(0,'end')
    pending=False
    sent=False
    closed=False
    def close():
        nonlocal closed
        if not closed:
            closed=True
            clear();root.destroy()
    root.protocol('WM_DELETE_WINDOW',close)
    def submit(command):
        nonlocal pending,sent
        if closed or sent:return
        if command!='FORGET' and not consent.get():
            notice.configure(text='请先确认仅在本机加密保存并授权使用。');return
        try:
            encrypted=b'' if command=='FORGET' else vault.seal(generation,fields[0].get(),fields[1].get())
        except Exception:
            notice.configure(text='保存失败。请核对输入长度及本机 Windows 加密支持。');return
        clear()
        for widget in [*fields,*actions.winfo_children()]:widget.configure(state='disabled')
        sent=pending=True
        close_button.configure(text='关闭（结果未确认）',state='normal')
        notice.configure(text='等待回执，可关闭。关闭不取消已发送的请求，结果未确认时切勿重复提交。请切至官方窗口阅读并确认协议。')
        root.update_idletasks()
        try:
            sys.stdout.buffer.write(command.encode('ascii')+b':'+base64.b64encode(encrypted)+b'\n')
            sys.stdout.buffer.flush()
        except Exception:
            finish(b'');return
        wait_for_reply(root,receive,lambda:not closed and pending,finish)

    def finish(status):
        nonlocal pending
        if closed or not pending:return
        pending=False
        close_button.configure(text='关闭')
        notice.configure(text={
            b'SAVED':'已加密保存。下次确需认证时使用。',
            b'FORGOTTEN':'已删除本机保存的登录信息。当前浏览器会话独立保留。',
            b'MANUAL':'已保存。未确认登录结果，请查看官方窗口，勿重复提交。',
            b'REUSED':'已保存，当前有效会话继续使用。',
            b'OFFICIAL':'已触发一次官方登录，尚未确认结果。请在官网检查状态或完成二次验证，勿重复提交。',
            b'EXISTING':'已有官方认证标签，未接管也未填入。请切回该官方窗口，手动输入并按提示完成验证。',
            b'MANUAL_FORM':'未自动填入。请在官方窗口核实来源后手动输入并完成验证。',
            b'CONSENT':'未确认官网协议，未自动填入。请在官方窗口自行阅读确认，再手动登录。',
            b'FOCUS':'官方窗口未获焦点，未自动填入。请切到该窗口手动登录。',
            b'CHALLENGE':'官网要求人工验证，未自动填入。请在官方窗口完成验证码或二次验证。',
            b'IDENTITY':'已有身份信息，但无法确认有效登录。未填入或切换账号，请先在官网核对当前身份。'
        }.get(status,'未收到操作回执，请检查本机服务和账号状态，勿重复提交。'))

    for title,action in [('保存并登录','LOGIN'),('仅保存','SAVE'),('删除本机保存','FORGET')]:
        ttk.Button(actions,text=title,command=lambda cmd=action:submit(cmd)).pack(side='left',padx=(0,8))
    close_button=ttk.Button(actions,text='关闭',command=close)
    close_button.pack(side='right')
    root.bind('<Escape>',lambda e:close())
    root.after(180000,close)
    root.update_idletasks()
    # The owner opens this account window explicitly. Use SW_SHOWNOACTIVATE.
    if not show_inactive(root,fields):
        root.destroy();return
    sys.stdout.buffer.write(b'READY\n');sys.stdout.buffer.flush()
    root.mainloop()


if __name__=='__main__':
    try:
        window()
    except Exception:
        raise SystemExit(1) from None
