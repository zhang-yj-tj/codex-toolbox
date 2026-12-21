"""Native visual onboarding; official OAuth owns and stores authentication."""
import json
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from .engine import Engine
from .login import attempt_login, probe_account
from .state import lock
from .cli import clean


ACCOUNT_LABELS = {
    'signed_in': '已登录，可使用反重力',
    'signed_out': '尚未登录反重力',
    'unknown': '暂未确认登录状态',
    'cli_unavailable': '未找到官方反重力 CLI',
}
ACCOUNT_MESSAGES = {
    'signed_in': '已通过官方 CLI 确认登录。当前账号可以直接复用。',
    'signed_out': '点击“登录反重力”，在官方浏览器页面选择账号并完成授权。',
    'unknown': '暂时无法确认官方登录状态，可以刷新状态或点击登录重新检查。',
    'cli_unavailable': '请先安装官方 Antigravity CLI，再重新打开此窗口。',
}
LOGIN_ERRORS = {
    'AUTH_STATUS_UNAVAILABLE': '无法读取官方登录状态，请刷新后重试。',
    'LOGIN_CANCELLED': '登录已取消，可以重新登录。',
    'LOGIN_TIMEOUT': '等待官方认证超时，可以重新登录。',
    'LOGIN_FAILED': '官方登录未完成，可以重新登录。',
    'LOGIN_NOT_CONFIRMED': '官方状态尚未确认登录成功，可以刷新或重试。',
}


def window(home, shared_dir=None, login_now=False, smoke=False, *, root_factory=None,
           purpose='management', interaction_result=None):
    # Keep the old CLI flag accepted, but official OAuth always needs an
    # intentional button click once the window is visible.
    if login_now:
        purpose = 'login'
    if purpose not in {'login', 'management'}:
        raise ValueError('Unknown window purpose')
    login_only = purpose == 'login'
    engine = Engine(home)
    with lock(engine.home, 'visual-manager'):
        engine.setup(shared_dir)
        root = (root_factory or tk.Tk)()
        root.title('登录反重力' if login_only else '反重力协作 · 登录与共享文件夹')
        root.geometry('580x340' if login_only else '820x580')
        if smoke:
            root.withdraw()
        frame = ttk.Frame(root, padding=20)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='登录反重力' if login_only else 'Codex ↔ 反重力',
                  font=('Microsoft YaHei UI', 18)).pack(anchor='w')
        account_label = tk.StringVar(value='正在检查官方登录状态…')
        ttk.Label(frame, textvariable=account_label, font=('Microsoft YaHei UI', 13)).pack(anchor='w', pady=(16, 4))
        details = tk.StringVar(value='请稍候。')
        ttk.Label(frame, textvariable=details, wraplength=520 if login_only else 760).pack(anchor='w', pady=(0, 12))
        shared = tk.StringVar(value=str(engine.shared))
        shared_widgets = []
        if login_only:
            ttk.Label(frame, text='共享文件夹已配置', font=('Microsoft YaHei UI', 10)).pack(anchor='w', pady=(4, 2))
            ttk.Label(frame, textvariable=shared, wraplength=520).pack(anchor='w', pady=(0, 12))
        else:
            row = ttk.Frame(frame)
            row.pack(fill='x', pady=8)
            ttk.Label(row, text='共享文件夹').pack(side='left')
            entry = ttk.Entry(row, textvariable=shared)
            entry.pack(side='left', fill='x', expand=True, padx=8)

            def choose():
                value = filedialog.askdirectory(parent=root, title='选择与反重力共享的文件夹')
                if value:
                    shared.set(value)

            chooser = ttk.Button(row, text='选择…', command=choose)
            chooser.pack(side='left')
            shared_widgets.extend((entry, chooser))

        activity = tk.StringVar(value='')
        ttk.Label(frame, textvariable=activity, wraplength=520 if login_only else 760).pack(anchor='w', pady=(0, 8))
        output = None
        if not login_only:
            output = tk.Text(frame, wrap='word', height=12, state='disabled')
            output.pack(fill='both', expand=True, pady=8)

        controls = ttk.Frame(frame)
        controls.pack(fill='x', pady=4)
        messages = queue.Queue()
        current_action = None
        active_cancel = None
        closing = False
        result_written = False
        receipt_failed = False
        current_account = {'state': 'unknown', 'cli_available': False, 'signed_in': None}
        other_buttons = []

        def receipt(state, signed_in=None, error_code=None):
            nonlocal result_written, receipt_failed
            if interaction_result is not None:
                try:
                    interaction_result.write(state, signed_in=signed_in, error_code=error_code)
                except (OSError, ValueError):
                    # All receipt writes happen outside the running worker.
                    # If feedback is impossible, exit instead of leaving a
                    # disconnected window behind with a misleading status.
                    receipt_failed = True
                    root.destroy()
                    raise ValueError('UI_RECEIPT_FAILED') from None
                result_written = interaction_result.state is not None

        def show_output(value):
            if output is None:
                return
            if isinstance(value, dict) and 'buckets' in value:
                value = '\n\n'.join(row['group'] + '：剩余 ' + str(row['remaining_percent']) + '%\n重置时间：' + str(row.get('reset_time') or '未知') for row in value['buckets']) or '暂时无法查询额度。'
            elif isinstance(value, dict) and value.get('configured'):
                value = '共享文件夹已保存：\n' + value['shared_dir']
            elif isinstance(value, list):
                value = '\n'.join(str(row.get('name', '插件')) + '  ' + str(row.get('version', '')) for row in value if isinstance(row, dict)) or '当前没有安装插件。'
            elif not isinstance(value, str):
                value = json.dumps(value, ensure_ascii=False, indent=2)
            output.configure(state='normal')
            output.delete('1.0', 'end')
            output.insert('end', value)
            output.configure(state='disabled')

        def update_controls():
            idle = current_action is None and not closing
            can_login = idle and current_account['cli_available'] and current_account['signed_in'] is not True
            login_button.configure(state='normal' if can_login else 'disabled')
            refresh_button.configure(state='normal' if idle else 'disabled')
            can_cancel = not closing and current_action == 'login' and not active_cancel.is_set()
            cancel_button.configure(state='normal' if can_cancel else 'disabled')
            close_button.configure(text='完成' if current_account['signed_in'] is True else '关闭',
                                   state='disabled' if closing else 'normal')
            for widget in shared_widgets + other_buttons:
                widget.configure(state='normal' if idle else 'disabled')

        def show_account(value):
            nonlocal current_account
            current_account = value
            account_label.set(ACCOUNT_LABELS[value['state']])
            details.set(ACCOUNT_MESSAGES[value['state']])
            error_code = value.get('error_code')
            activity.set(LOGIN_ERRORS.get(error_code, '') if value['signed_in'] is not True else '登录状态已读回，反重力已就绪。')
            receipt('completed' if value['signed_in'] is True else 'shown',
                    signed_in=value['signed_in'], error_code=error_code)

        def work(kind, label, function):
            nonlocal current_action, active_cancel
            if current_action is not None or closing:
                return
            current_action = kind
            active_cancel = threading.Event()
            cancelled = active_cancel.is_set
            activity.set(label)
            update_controls()

            def run():
                try:
                    messages.put((kind, function(cancelled), None))
                except Exception as error:
                    messages.put((kind, None, clean(str(error))[:1000]))

            threading.Thread(target=run, daemon=True).start()

        def refresh():
            work('account', '正在读取官方登录状态…', lambda _: probe_account(engine.runner))

        def login():
            if not current_account['cli_available'] or current_account['signed_in'] is True:
                return
            selected_shared = shared.get()

            def action(cancelled):
                if not login_only:
                    engine.setup(selected_shared)
                return attempt_login(engine.runner, cancelled)

            work('login', '请在官方浏览器页面选择账号并完成授权，最长等待 4 分钟。', action)

        def cancel_login():
            if current_action == 'login' and active_cancel is not None:
                active_cancel.set()
                activity.set('正在取消本次登录…')
                update_controls()

        def finish_close():
            if result_written:
                receipt('cancelled', signed_in=current_account['signed_in'])
            root.destroy()

        def close():
            nonlocal closing
            closing = True
            if current_action is not None:
                active_cancel.set()
                activity.set('正在停止此窗口启动的操作…')
                update_controls()
            else:
                finish_close()

        def drain():
            nonlocal current_action, active_cancel
            try:
                kind, value, error = messages.get_nowait()
            except queue.Empty:
                pass
            else:
                current_action = active_cancel = None
                if error is not None:
                    activity.set('操作未完成，请重试。')
                    if kind in {'account', 'login'}:
                        code = 'LOGIN_FAILED' if kind == 'login' else 'AUTH_STATUS_UNAVAILABLE'
                        receipt('shown', signed_in=current_account['signed_in'], error_code=code)
                    else:
                        show_output(error)
                elif kind in {'account', 'login'}:
                    show_account(value)
                else:
                    activity.set('操作已完成。')
                    show_output(value)
                if closing:
                    finish_close()
                    return
                update_controls()
            root.after(75, drain)

        login_button = ttk.Button(controls, text='登录反重力', command=login)
        login_button.pack(side='left', padx=(0, 8))
        refresh_button = ttk.Button(controls, text='刷新状态', command=refresh)
        refresh_button.pack(side='left', padx=(0, 8))
        cancel_button = ttk.Button(controls, text='取消登录', command=cancel_login)
        cancel_button.pack(side='left', padx=(0, 8))
        close_button = ttk.Button(controls, text='关闭', command=close)
        close_button.pack(side='right')
        if not login_only:
            def save_shared():
                selected_shared = shared.get()
                work('save', '正在保存配置…', lambda _: engine.setup(selected_shared))

            actions = [('保存共享文件夹', save_shared),
                       ('查看额度', lambda: work('quota', '正在查询额度…', lambda _: engine.runner.quota())),
                       ('已安装插件', lambda: work('plugins', '正在查询插件…', lambda _: engine.plugin_operation('list')))]
            for label, action in actions:
                button = ttk.Button(controls, text=label, command=action)
                button.pack(side='left', padx=3)
                other_buttons.append(button)
        ttk.Label(frame, text='认证由官方浏览器完成。此窗口不收集密码或令牌。',
                  wraplength=520 if login_only else 760).pack(anchor='w', pady=(12, 0))
        root.protocol('WM_DELETE_WINDOW', close)
        update_controls()

        def begin():
            # BackgroundTk calls the Tk event loop only after the verified
            # native frame has mapped. An idle callback would run too early.
            host = getattr(root, '_host', None)
            if host is not None and not host.shown:
                receipt('failed', error_code='UI_FAILED')
                root.destroy()
                return
            receipt('shown')
            refresh()
            root.after(75, drain)

        if smoke:
            root.after(80, root.destroy)
        else:
            root.after(0, begin)
        root.mainloop()
        if receipt_failed:
            raise ValueError('UI_RECEIPT_FAILED')
