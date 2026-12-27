"""Cooperative native setup window, launched through verified Windows CoWork."""
import queue
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import hmac
import tkinter as tk
from tkinter import ttk

import auth


def callback_handler(expected):
    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            params = parse_qs(urlsplit(self.path).query)
            if urlsplit(self.path).path != '/callback' or not hmac.compare_digest(params.get('state', [''])[0], expected.get('state', '')):
                self.send_error(400)
                return
            self.server.result = params
            body = ('<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer">'
                    '<script>history.replaceState(null,"","/")</script>'
                    '授权已返回，请回到 Colab 算力助手窗口查看结果。').encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'")
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return Callback


def launch(home, root_factory, on_state=None):
    root = root_factory()
    root.title('Colab 算力助手 · 账号配置')
    root.geometry('520x270')
    root.minsize(480, 250)
    home = Path(home)
    events = queue.Queue()
    cancel_event = threading.Event()
    terminal = {'state': None}
    def report(state):
        if on_state:
            on_state({'state': state, 'configured': state == 'completed'})

    def close():
        cancel_event.set()
        if terminal['state'] is None:
            terminal['state'] = 'cancelled'
            report('cancelled')
        root.destroy()

    root.protocol('WM_DELETE_WINDOW', close)
    has_account = (home / 'account.dpapi').is_file()
    status = tk.StringVar(value='本机已有授权，可按需重新授权。' if has_account else '点击下方按钮，使用 Google 账号授权。')
    panel = ttk.Frame(root, padding=18)
    panel.pack(fill='both', expand=True)
    ttk.Label(panel, text='连接 Google Colab', font=('Microsoft YaHei UI', 15, 'bold')).pack(anchor='w')
    ttk.Label(panel, text='点击登录后，Google 官方授权页面将在默认浏览器中打开。', wraplength=460).pack(anchor='w', pady=(12, 4))
    button = ttk.Button(panel, text='重新授权 Google' if has_account else '在 Google 登录')
    button.pack(anchor='w', pady=(16, 5))
    cancel_button = ttk.Button(panel, text='取消等待', command=cancel_event.set, state='disabled')
    cancel_button.pack(anchor='w', pady=(0, 5))
    ttk.Label(panel, textvariable=status, wraplength=460).pack(anchor='w')
    ttk.Label(panel, text='Google 密码只在官方页面输入；授权凭据使用 Windows 当前用户加密保存。', wraplength=460).pack(anchor='w', pady=(12, 0))

    def login():
        try:
            app = auth.load(home / 'app.dpapi')
            project_id, cid, secret = app['project_id'], app['client_id'], app.get('client_secret', '')
            if not all(isinstance(x, str) and x and len(x) < 1024 for x in (project_id, cid)) or not isinstance(secret, str):
                raise ValueError('INVALID_CONFIGURATION')
        except Exception:
            status.set('本机缺少应用配置，请告知 Codex 检查。')
            return
        button.configure(state='disabled')
        cancel_event.clear()
        cancel_button.configure(state='normal')
        status.set('等待 Google 授权；请在默认浏览器中完成登录。')
        def run():
            server = None
            try:
                expected = {}
                server = HTTPServer(('127.0.0.1', 0), callback_handler(expected))
                server.timeout = 1
                server.result = None
                redirect = 'http://127.0.0.1:%d/callback' % server.server_port
                url, expected_state, verifier = auth.authorization(cid, redirect)
                expected['state'] = expected_state
                if not webbrowser.open(url, new=2):
                    raise RuntimeError('BROWSER_UNAVAILABLE')
                deadline = time.monotonic() + 600
                while server.result is None and time.monotonic() < deadline and not cancel_event.is_set():
                    server.handle_request()
                if cancel_event.is_set():
                    events.put(('failed', '已取消等待，可以重新点击登录。'))
                    return
                values = server.result or {}
                if 'code' not in values:
                    events.put(('failed', 'Google 未完成授权；若提示应用处于测试状态，请先将当前账号加入测试用户。'))
                    return
                credentials = auth.exchange(cid, secret, redirect, values['code'][0], verifier)
                if cancel_event.is_set():
                    events.put(('failed', '已取消等待；本机未保存此次授权。'))
                    return
                credentials['project'] = project_id
                auth.save_account(home, credentials)
                events.put(('saved', '授权凭据已加密保存。后续连接结果需要实际验证。'))
            except RuntimeError as exc:
                if str(exc) == 'GOOGLE_ACCOUNT_MISMATCH':
                    events.put(('failed', '所选 Google 账号与已保存账号不一致；原凭据未更改。'))
                else:
                    events.put(('failed', '授权未完成或无法保存。请核对 Google 项目、客户端和网络后重试。'))
            except Exception:
                events.put(('failed', '授权未完成或无法保存。请核对 Google 项目、客户端和网络后重试。'))
            finally:
                if server:
                    server.server_close()
        threading.Thread(target=run, daemon=True).start()

    def poll():
        try:
            state, message = events.get_nowait()
            status.set(message)
            button.configure(state='normal', text='重新授权 Google' if state == 'saved' else button.cget('text'))
            cancel_button.configure(state='disabled')
            if state == 'saved' and terminal['state'] is None:
                terminal['state'] = 'completed'
                report('completed')
        except queue.Empty:
            pass
        root.after(250, poll)
    button.configure(command=login)
    root.after(0, lambda: report('shown'))
    root.after(250, poll)
    root.mainloop()
