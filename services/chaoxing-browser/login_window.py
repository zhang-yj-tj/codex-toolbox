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


def taskbar_group():
    """Use a dedicated group instead of hiding the editor among Python windows."""
    import ctypes
    identify=ctypes.WinDLL('shell32').SetCurrentProcessExplicitAppUserModelID
    identify.argtypes=[ctypes.c_wchar_p]
    identify.restype=ctypes.c_long
    return identify('CodexToolbox.Chaoxing.LocalLogin')==0


def show_minimized(root):
    """Tk can activate its withdrawn wrapper during its first idle layout."""
    import ctypes
    from ctypes import wintypes as w
    api=ctypes.WinDLL('user32')
    callback=ctypes.WINFUNCTYPE(ctypes.c_ssize_t,ctypes.c_int,w.WPARAM,w.LPARAM)
    api.SetWindowsHookExW.argtypes=[ctypes.c_int,callback,w.HINSTANCE,w.DWORD]
    api.SetWindowsHookExW.restype=w.HANDLE
    api.CallNextHookEx.argtypes=[w.HANDLE,ctypes.c_int,w.WPARAM,w.LPARAM]
    api.CallNextHookEx.restype=ctypes.c_ssize_t
    api.UnhookWindowsHookEx.argtypes=[w.HANDLE]

    @callback
    def prevent_activation(code,wp,lp):
        if code==5:return 1  # HCBT_ACTIVATE, this editor's UI thread only
        return api.CallNextHookEx(None,code,wp,lp)

    thread=ctypes.WinDLL('kernel32').GetCurrentThreadId()
    hook=api.SetWindowsHookExW(5,prevent_activation,None,thread)  # WH_CBT
    if not hook:return False
    try:
        root.update_idletasks()
        acknowledged=register_button(root)
    finally:
        if not api.UnhookWindowsHookEx(hook):
            root._startup_hook=prevent_activation
            return False
    return acknowledged


def register_button(root):
    """Wait for Explorer's acknowledgement on this window before advertising READY."""
    import ctypes
    from ctypes import wintypes as w
    import time
    api=ctypes.WinDLL('user32')
    controls=ctypes.WinDLL('comctl32')
    api.GetAncestor.argtypes=[w.HWND,w.UINT]
    api.GetAncestor.restype=w.HWND
    api.GetWindow.argtypes=[w.HWND,w.UINT]
    api.GetWindow.restype=w.HWND
    api.ShowWindow.argtypes=[w.HWND,ctypes.c_int]
    api.GetWindowLongW.argtypes=[w.HWND,ctypes.c_int]
    api.SetWindowLongW.argtypes=[w.HWND,ctypes.c_int,w.LONG]
    api.SetWindowPos.argtypes=[w.HWND,w.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,w.UINT]
    api.IsWindowVisible.argtypes=[w.HWND]
    api.IsIconic.argtypes=[w.HWND]
    api.RegisterWindowMessageW.argtypes=[w.LPCWSTR]
    api.RegisterWindowMessageW.restype=w.UINT
    hwnd=api.GetAncestor(root.winfo_id(),2)  # GA_ROOT is Tk's native wrapper.
    message=api.RegisterWindowMessageW('TaskbarButtonCreated')
    if not hwnd or not message or api.GetWindow(hwnd,4):return False  # GW_OWNER
    callback=ctypes.WINFUNCTYPE(ctypes.c_ssize_t,w.HWND,w.UINT,w.WPARAM,w.LPARAM,
                                ctypes.c_size_t,ctypes.c_size_t)
    controls.SetWindowSubclass.argtypes=[w.HWND,callback,ctypes.c_size_t,ctypes.c_size_t]
    controls.RemoveWindowSubclass.argtypes=[w.HWND,callback,ctypes.c_size_t]
    controls.DefSubclassProc.argtypes=[w.HWND,w.UINT,w.WPARAM,w.LPARAM]
    controls.DefSubclassProc.restype=ctypes.c_ssize_t
    registered=False

    @callback
    def observe(handle,event,wp,lp,_key,_data):
        nonlocal registered
        if event==message:registered=True
        return controls.DefSubclassProc(handle,event,wp,lp)

    # Shell decides whether to create a button at first show. A temporary
    # WS_EX_NOACTIVATE can suppress it. SW_SHOWMINNOACTIVE avoids activation.
    app_window=0x40000
    excluded=0x80|0x08000000  # WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    style=api.GetWindowLongW(hwnd,-20)
    api.SetWindowLongW(hwnd,-20,(style|app_window)&~excluded)
    if not api.SetWindowPos(hwnd,None,0,0,0,0,0x0037):return False
    if not controls.SetWindowSubclass(hwnd,observe,1,0):return False
    try:
        api.ShowWindow(hwnd,7)
        if not api.IsIconic(hwnd):return False
        # The companion allows five seconds for startup. Tk intentionally
        # unmaps child controls while iconic. Let a user restore immediately.
        deadline=time.monotonic()+3
        while not registered and time.monotonic()<deadline:
            root.update()
            if not root.winfo_exists():return False
            time.sleep(.012)
        style=api.GetWindowLongW(hwnd,-20)
        return bool(registered and api.IsWindowVisible(hwnd) and style&app_window
                    and not style&excluded and not api.GetWindow(hwnd,4))
    finally:
        if not controls.RemoveWindowSubclass(hwnd,observe,1):
            root._taskbar_callback=observe  # retain until destruction


def window():
    import tkinter as tk
    from tkinter import ttk
    spec=importlib.util.spec_from_file_location('local_vault',Path(__file__).with_name('credential_vault.py'))
    vault=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vault)
    generation=sys.stdin.buffer.readline(40).decode('ascii').strip()
    vault.check(generation)
    if not taskbar_group():return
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
    authorization=ttk.Checkbutton(box,text='允许用当前 Windows 用户加密保存，并在后续需要时填入官方登录页。',variable=consent)
    authorization.grid(row=4,column=0,columnspan=2,sticky='w',pady=(10,3))
    ttk.Label(box,text='请在超星官网自行阅读并勾选协议。验证码和二次验证由本人完成。\n仅识别 passport2.chaoxing.com 的个人密码入口。',foreground='#505967').grid(row=5,column=0,columnspan=2,sticky='w')
    notice=ttk.Label(box,text='登录过期仍可能需要重新验证。切换账号后原保存信息会失效。',wraplength=425)
    notice.grid(row=6,column=0,columnspan=2,sticky='w',pady=(12,9))
    actions=ttk.Frame(box);actions.grid(column=0,row=7,columnspan=2,sticky='ew')
    def clear():
        for e in fields:e.delete(0,'end')
    ready=False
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
        if not ready or closed or sent:return
        if command!='FORGET' and not consent.get():
            notice.configure(text='请先确认仅在本机加密保存并授权使用。');return
        try:
            encrypted=b'' if command=='FORGET' else vault.seal(generation,fields[0].get(),fields[1].get())
        except Exception:
            notice.configure(text='保存失败。请核对输入长度及本机 Windows 加密支持。');return
        clear()
        for widget in controls:widget.configure(state='disabled')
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
    # Explorer registration pumps Tk messages. Keep both the widgets and
    # their commands inert until startup succeeds and READY has been flushed.
    controls=[*fields,authorization,*actions.winfo_children()]
    for widget in controls:widget.configure(state='disabled')
    close_button=ttk.Button(actions,text='关闭',command=close)
    close_button.pack(side='right')
    root.bind('<Escape>',lambda e:close())
    if not show_minimized(root) or closed:
        close()
        return
    try:
        sys.stdout.buffer.write(b'READY\n')
        sys.stdout.buffer.flush()
    except OSError:
        close()
        return
    def acknowledge(value):
        nonlocal ready
        if closed:return
        if value!=b'ACK':
            close()
            return
        ready=True
        for widget in controls:widget.configure(state='normal')
    wait_for_reply(root,receive,lambda:not closed and not ready,acknowledge,timeout=5)
    root.mainloop()


if __name__=='__main__':
    try:
        window()
    except Exception:
        raise SystemExit(1) from None
