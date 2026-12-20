"""Local-only profile selection and pairing; no credentials pass through chat."""
from pathlib import Path
import json
import tkinter as tk
from tkinter import ttk, messagebox
import threading
from datetime import datetime
import uuid

from .auth import Sources, ensure
from .runtime import ROOT, browser_path
from .state import lease


def window(home, smoke=False, *, root_factory=None):
    with lease(home, 'setup-ui'):
        root = (root_factory or tk.Tk)()
        root.title('隔离浏览器 · 选择登录来源')
        root.geometry('860x670')
        if smoke:
            root.withdraw()
        frame = ttk.Frame(root, padding=18)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='每个对话独立浏览器 · 复用你选定的登录', font=('Microsoft YaHei UI', 17)).pack(anchor='w')
        ttk.Label(frame, text='首次请在目标浏览器配置安装或重新加载扩展，然后创建配对并保存同步。后续自动同步；新隔离会话等待真实的最新快照。\n浏览器关闭、扩展未接入或未通过认证时会提示原因，旧快照保留。网站可能仍要求重新认证。', wraplength=800).pack(anchor='w', pady=10)
        ttk.Label(frame, text='隔离浏览器：' + (browser_path() or '未发现Chrome/Edge，请安装后重开')).pack(anchor='w')
        ttk.Label(frame, text='Chrome/Edge：扩展管理 → 开发者模式 → 加载已解压扩展，选择：\n' + str(ROOT / 'extension') + '\nFirefox：使用extension-firefox目录（临时加载仅供测试；长期使用需浏览器签名发布）。', wraplength=800).pack(anchor='w', pady=8)
        row = ttk.Frame(frame)
        row.pack(fill='x')
        ttk.Label(row, text='浏览器/配置名称').pack(side='left')
        label = tk.StringVar(value='我的Chrome个人配置')
        ttk.Entry(row, textvariable=label).pack(side='left', fill='x', expand=True, padx=8)
        listing = tk.Listbox(frame, height=5)
        listing.pack(fill='x', pady=10)
        output = tk.Text(frame, height=10, wrap='word')
        output.pack(fill='both', expand=True)
        status = tk.StringVar(value='选择目标浏览器配置后创建配对资料；只在扩展的设置页面粘贴，不发到聊天。')
        ttk.Label(frame, textvariable=status, wraplength=800).pack(anchor='w', pady=8)
        buttons = []
        busy = False
        rows = []
        pairing_requests = {}
        def refresh():
            nonlocal rows
            selected = listing.curselection()
            selected_id = rows[selected[0]]['id'] if selected and rows else None
            rows = Sources(home).list()
            listing.delete(0, 'end')
            states = {'disabled': '已停用', 'awaiting_pairing': '待首次配对',
                      'awaiting_refresh': '等待新快照', 'snapshot_available': '已有快照'}
            for index, v in enumerate(rows):
                synced = datetime.fromtimestamp(v['synced_at']).strftime('%m-%d %H:%M:%S') if v['synced_at'] else '无'
                skipped = sum(v['skipped_cookie_counts'].values())
                listing.insert('end', f"{v['label']} · {states[v['state']]} · 接收 {v['received_cookie_count']} / 保存 {v['cookie_count']} / 跳过 {skipped} · 最后同步 {synced}")
                if v['id'] == selected_id:
                    listing.selection_set(index)
        def work(fn):
            nonlocal busy
            if busy:
                return
            busy = True
            for button in buttons:
                button.configure(state='disabled')
            def done(value, failed=False):
                nonlocal busy
                busy = False
                output.delete('1.0', 'end')
                output.insert('end', value)
                status.set('操作失败，请检查本机账号和运行环境。' if failed else '资料仅用于本地扩展。可关闭此窗口，自动同步服务继续运行。')
                refresh()
                for button in buttons:
                    button.configure(state='normal')
            def run():
                try:
                    value = fn()
                    root.after(0, lambda: done(value))
                except Exception as error:
                    code = str(error).split(':', 1)[0]
                    messages = {
                        'AUTH_SERVICE_UPGRADE_REQUIRED': '已有旧版接收服务正在运行，请重启已确认的本地接收服务以使用新版插件。',
                        'AUTH_SERVICE_START_FAILED': '本机接收服务启动失败，请检查固定配对端口、Node.js及Windows账号。',
                        'AUTH_PORT_IN_USE': '固定配对端口被意外服务占用，请检查本地服务状态。',
                        'DPAPI_UNAVAILABLE': '当前Windows账号无法打开配对资料，请检查原账号及权限。'}
                    value = messages.get(code, '操作未完成。请确认使用原Windows账号、Node.js及浏览器环境；旧凭据保留。')
                    root.after(0, lambda: done(value, True))
            threading.Thread(target=run, daemon=True).start()
        def create():
            selected = label.get()
            request_id = pairing_requests.setdefault(selected, uuid.uuid4().hex)
            def action():
                runtime = ensure(home)
                value = Sources(home).create(selected, request_id)
                return '把下面这份本地配对JSON粘贴到目标浏览器扩展的“设置”页面：\n\n' + json.dumps({'endpoint': 'http://127.0.0.1:' + str(runtime['port']), 'source_id': value['id'], 'secret': value['secret'], 'store_id': ''}, ensure_ascii=False, indent=2)
            work(action)
        def show_pairing():
            chosen = listing.curselection()
            if not chosen:
                return
            ident = rows[chosen[0]]['id']
            def action():
                runtime = ensure(home)
                value = Sources(home).load(ident)
                return '仅在所选配置的本地扩展设置中使用：\n\n' + json.dumps({'endpoint': 'http://127.0.0.1:' + str(runtime['port']), 'source_id': ident, 'secret': value['secret'], 'store_id': value.get('store_id', '')}, ensure_ascii=False, indent=2)
            work(action)
        def toggle():
            chosen = listing.curselection()
            if not chosen:
                return
            selected = rows[chosen[0]]
            Sources(home).enable(selected['id'], not selected['enabled'])
            refresh()
        controls = ttk.Frame(frame)
        controls.pack(fill='x')
        for title, fn in [('创建此配置的配对资料', create), ('查看所选配对资料', show_pairing), ('刷新状态', refresh), ('停用 / 启用所选来源', toggle)]:
            button = ttk.Button(controls, text=title, command=fn)
            button.pack(side='left', padx=4)
            buttons.append(button)
        def close():
            if busy:
                status.set('正在完成本地操作，请稍候…')
                root.after(100, close)
            else:
                root.destroy()
        root.protocol('WM_DELETE_WINDOW', close)
        if smoke:
            root.after(70, root.destroy)
        else:
            refresh()
        root.mainloop()
