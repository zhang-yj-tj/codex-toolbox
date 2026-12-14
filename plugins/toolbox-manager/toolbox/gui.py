"""A one-click desktop launcher; worker results are handed back to Tk's UI thread."""
from pathlib import Path
import json
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from .manager import Manager
from .storage import default_home


def launch(repo=None, home=None):
    root = tk.Tk()
    root.title("Codex Toolbox · 个人工具库")
    root.geometry("980x680")
    root.minsize(760, 520)
    frame = ttk.Frame(root, padding=16)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Codex Toolbox", font=("Segoe UI", 22, "bold")).pack(anchor="w")
    ttk.Label(frame, text="市场发现 · 插件准备 · 配套服务 · 更新与回滚").pack(anchor="w", pady=(0, 12))
    repo_var = tk.StringVar(value=str(repo) if repo else "")
    home_var = tk.StringVar(value=str(home or default_home()))
    for label, variable in [("源码 / 目录快照", repo_var), ("安装与数据目录", home_var)]:
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=label, width=20).pack(side="left")
        ttk.Entry(row, textvariable=variable).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="选择", command=lambda v=variable: choose(v)).pack(side="right", padx=5)
    selection = tk.StringVar(value="grill-me")
    row = ttk.Frame(frame)
    row.pack(fill="x", pady=10)
    ttk.Label(row, text="插件 ID", width=20).pack(side="left")
    ttk.Entry(row, textvariable=selection).pack(side="left", fill="x", expand=True)
    prepare_only = tk.BooleanVar(value=False)
    ttk.Checkbutton(frame, text="仅准备文件和依赖服务（不安装到 Codex）", variable=prepare_only).pack(anchor="w")
    controls = ttk.Frame(frame)
    controls.pack(fill="x", pady=10)
    output = tk.Text(frame, wrap="word", font=("Consolas", 10), state="disabled")
    output.pack(fill="both", expand=True)
    status = tk.StringVar(value="就绪。先查询目录，再选择插件。")
    ttk.Label(frame, textvariable=status).pack(anchor="w", pady=(8, 0))
    results = queue.Queue()
    buttons, busy = [], False

    def choose(variable):
        value = filedialog.askdirectory(parent=root)
        if value:
            variable.set(value)

    def run(action):
        nonlocal busy
        if busy:
            return
        busy = True
        for button in buttons:
            button.configure(state="disabled")
        status.set("正在执行，请稍候…")
        # Capture every Tk value before the worker starts.
        chosen_repo, chosen_home = repo_var.get(), home_var.get()
        plugin, native = selection.get(), not prepare_only.get()
        def worker():
            try:
                manager = Manager(chosen_repo or None, chosen_home)
                if action == "list": result = manager.list()
                elif action == "doctor": result = manager.doctor()
                elif action == "status": result = manager.status()
                elif action == "plan": result = manager.plan(plugin)
                elif action == "install": result = manager.install(plugin, native)
                elif action == "verify": result = manager.verify(plugin)
                elif action == "rollback": result = manager.rollback(plugin)
                elif action in {"start", "stop"}:
                    ids = list(manager.state()["plugins"].get(plugin, {}).get("requires", {}))
                    result = {"services": [manager.service(action, key) for key in ids]}
                results.put((True, result))
            except Exception as exc:
                results.put((False, {"error": str(exc)}))
        threading.Thread(target=worker, daemon=True).start()

    for title, action in [("查询目录", "list"), ("环境检查", "doctor"), ("安装计划", "plan"),
                          ("安装 / 更新", "install"), ("启动服务", "start"), ("停止服务", "stop"),
                          ("验证", "verify"), ("状态", "status"), ("本地文件回滚", "rollback")]:
        button = ttk.Button(controls, text=title, command=lambda a=action: run(a))
        button.pack(side="left", padx=2)
        buttons.append(button)

    def poll():
        nonlocal busy
        try:
            ok, result = results.get_nowait()
        except queue.Empty:
            pass
        else:
            output.configure(state="normal")
            output.delete("1.0", "end")
            output.insert("end", json.dumps(result, ensure_ascii=False, indent=2))
            output.configure(state="disabled")
            status.set("执行结束，请查看结果中的注册状态和服务状态。" if ok else "执行失败，详情见上方。")
            busy = False
            for button in buttons:
                button.configure(state="normal")
        root.after(100, poll)

    def close():
        if busy:
            status.set("操作仍在进行，请等待完成后关闭窗口。")
        else:
            root.destroy()
    root.protocol("WM_DELETE_WINDOW", close)
    root.after(100, poll)
    root.mainloop()
