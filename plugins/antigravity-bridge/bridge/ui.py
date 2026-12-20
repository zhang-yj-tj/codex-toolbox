"""Native visual onboarding; official OAuth owns and stores authentication."""
import json
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from .engine import Engine
from .state import lock
from .cli import clean


def window(home, shared_dir=None, login_now=False, smoke=False, *, root_factory=None):
    engine = Engine(home)
    engine.setup(shared_dir)
    with lock(engine.home, 'visual-manager'):
        root = (root_factory or tk.Tk)()
        root.title('反重力协作 · 登录与共享文件夹')
        root.geometry('820x580')
        if smoke:
            root.withdraw()
        frame = ttk.Frame(root, padding=20)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='Codex ↔ 反重力', font=('Microsoft YaHei UI', 18)).pack(anchor='w')
        ttk.Label(frame, text='首次使用请登录。已有官方 CLI 登录可直接复用，密码和令牌不会进入共享文件夹。', wraplength=770).pack(anchor='w', pady=10)
        shared = tk.StringVar(value=str(shared_dir or engine.shared))
        row = ttk.Frame(frame)
        row.pack(fill='x', pady=8)
        ttk.Label(row, text='共享文件夹').pack(side='left')
        ttk.Entry(row, textvariable=shared).pack(side='left', fill='x', expand=True, padx=8)
        def choose():
            value = filedialog.askdirectory(parent=root, title='选择与反重力共享的文件夹')
            if value:
                shared.set(value)
        ttk.Button(row, text='选择…', command=choose).pack(side='left')
        status = tk.StringVar(value='请保存共享文件夹，然后核对登录状态。')
        ttk.Label(frame, textvariable=status, wraplength=760).pack(anchor='w', pady=8)
        output = tk.Text(frame, wrap='word', height=14)
        output.pack(fill='both', expand=True, pady=8)
        buttons = []
        busy = False
        closing = threading.Event()
        def readable(value):
            if isinstance(value, dict) and 'signed_in' in value:
                return ('已登录，可复用官方账号。' if value['signed_in'] else '尚未登录，请点击“登录 / 复用登录”并在官方浏览器完成认证。') + '\n' + value.get('notice', '')
            if isinstance(value, dict) and 'buckets' in value:
                return '\n\n'.join(row['group'] + '：剩余 ' + str(row['remaining_percent']) + '%\n重置时间：' + str(row.get('reset_time') or '未知') for row in value['buckets']) or '暂时无法查询额度；不会把未知状态当作零余额。'
            if isinstance(value, dict) and value.get('configured'):
                return '共享文件夹已保存：\n' + value['shared_dir']
            if isinstance(value, list):
                return '\n'.join(str(row.get('name', '插件')) + '  ' + str(row.get('version', '')) for row in value if isinstance(row, dict)) or '当前没有安装插件。'
            return json.dumps(value, ensure_ascii=False, indent=2)
        def work(label, function):
            nonlocal busy
            if busy:
                return
            busy = True
            for button in buttons:
                button.configure(state='disabled')
            status.set(label + '…')
            def done(value, error=False):
                nonlocal busy
                busy = False
                if not root.winfo_exists():
                    return
                status.set('操作失败：' + value if error else '已完成')
                output.delete('1.0', 'end')
                output.insert('end', value)
                for button in buttons:
                    button.configure(state='normal')
            def run():
                try:
                    value = function()
                    text = readable(value)
                    root.after(0, lambda: done(text))
                except Exception as error:
                    text = clean(str(error))[:2000]
                    try:
                        root.after(0, lambda: done(text, True))
                    except tk.TclError:
                        pass
            threading.Thread(target=run, daemon=True).start()
        def login():
            selected_shared = shared.get()
            def action():
                engine.setup(selected_shared)
                auth = engine.runner.auth()
                if auth['signed_in']:
                    return {**auth, 'reused': True, 'notice': '已复用当前官方账号；换号请先明确要求退出。'}
                result = engine.runner.run(['login'], timeout=240, idle=240, cancelled=closing.is_set, own_tree=False)
                return {**engine.runner.auth(), 'exit_code': result['exit_code']}
            work('正在通过官方浏览器登录，请在浏览器完成认证', action)
        controls = ttk.Frame(frame)
        controls.pack(fill='x')
        def save_shared():
            selected_shared = shared.get()
            work('保存配置', lambda: engine.setup(selected_shared))
        actions = [('保存共享文件夹', save_shared),
                   ('登录 / 复用登录', login), ('检查登录', lambda: work('检查登录', engine.runner.auth)),
                   ('查看额度', lambda: work('查询额度', engine.runner.quota)),
                   ('已安装插件', lambda: work('查询插件', lambda: engine.plugin_operation('list')))]
        for label, action in actions:
            button = ttk.Button(controls, text=label, command=action)
            button.pack(side='left', padx=3)
            buttons.append(button)
        ttk.Label(frame, text='认证由官方 agy login 完成；界面不收集账号密码。任务结果保存在共享目录，可随时取消当前任务。', wraplength=760).pack(anchor='w', pady=10)
        if smoke:
            root.after(80, root.destroy)
        elif login_now:
            root.after(150, login)
        else:
            root.after(150, lambda: work('检查登录', engine.runner.auth))
        def close():
            closing.set()
            if busy:
                status.set('正在停止此窗口启动的操作…')
                root.after(100, close)
            else:
                root.destroy()
        root.protocol('WM_DELETE_WINDOW', close)
        root.mainloop()
