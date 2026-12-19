"""A one-click desktop launcher; worker results are handed back to Tk's UI thread."""
from pathlib import Path
import json
import queue
import threading
import uuid
import tkinter as tk
from tkinter import filedialog, ttk

from .manager import Manager
from .storage import default_home


def launch(repo=None, home=None, platform="codex", resource_repo=None, bridge_home=None, root_factory=None):
    from .antigravity import AntigravityManager,installed_bridge
    optional=installed_bridge(repo,home) is not None
    if not optional:platform="codex"
    root = tk.Tk() if root_factory is None else root_factory()
    root.title("Codex Toolbox · 个人工具库")
    root.geometry("980x680")
    root.minsize(760, 520)
    frame = ttk.Frame(root, padding=16)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Codex Toolbox", font=("Segoe UI", 22, "bold")).pack(anchor="w")
    ttk.Label(frame, text="Codex / 反重力 · 仓库目录 · 实际安装清单 · 更新管理" if optional else "市场发现 · 插件准备 · 配套服务 · 更新与回滚").pack(anchor="w", pady=(0, 12))
    platform_var=tk.StringVar(value=platform)
    if optional:
        platform_row=ttk.Frame(frame);platform_row.pack(fill="x",pady=3)
        ttk.Label(platform_row,text="目标宿主",width=20).pack(side="left")
        platform_box=ttk.Combobox(platform_row,textvariable=platform_var,values=["codex","antigravity"],state="readonly",width=20)
        platform_box.pack(side="left")
    repo_var = tk.StringVar(value=str(repo) if repo else "")
    home_var = tk.StringVar(value=str(home or default_home()))
    selected_resource=AntigravityManager(repo,home,resource_repo,bridge_home).repo if optional else None
    resource_var=tk.StringVar(value=str(selected_resource) if selected_resource else "")
    fields=[("Codex 源码 / 快照", repo_var)]+([("反重力资源目录", resource_var)] if optional else [])+[("安装与数据目录", home_var)]
    for label, variable in fields:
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
    ttk.Checkbutton(frame, text="仅准备文件（不安装到所选宿主）", variable=prepare_only).pack(anchor="w")
    controls = ttk.Frame(frame)
    controls.pack(fill="x", pady=10)
    output = tk.Text(frame, wrap="word", font=("Consolas", 10), state="disabled")
    output.pack(fill="both", expand=True)
    status = tk.StringVar(value="就绪。先查询目录，再选择插件。")
    ttk.Label(frame, textvariable=status).pack(anchor="w", pady=(8, 0))
    results = queue.Queue()
    buttons, busy, button_actions = [], False, []

    def update_controls(event=None):
        agy=platform_var.get()=="antigravity"
        for button,action in button_actions:
            unsupported=(agy and action in {"start","stop","rollback"}) or (not agy and action in {"installed","save-repo","uninstall","enable","disable"})
            button.configure(state="disabled" if busy or unsupported else "normal")
    if optional:platform_box.bind('<<ComboboxSelected>>',update_controls)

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
        if optional:platform_box.configure(state="disabled")
        status.set("正在执行，请稍候…")
        # Capture every Tk value before the worker starts.
        chosen_repo, chosen_home = repo_var.get(), home_var.get()
        chosen_platform,chosen_resource=platform_var.get(),resource_var.get()
        plugin, native = selection.get(), not prepare_only.get()
        request_id=uuid.uuid4().hex
        def worker():
            try:
                if chosen_platform=="antigravity":
                    manager=AntigravityManager(chosen_repo or None,chosen_home,chosen_resource or None,bridge_home)
                    if action=="list":result=manager.list()
                    elif action=="installed":result=manager.installed()
                    elif action=="doctor":result=manager.doctor()
                    elif action=="status":result={"repository":manager.repositories(),"inventory":manager.installed()}
                    elif action=="plan":result=manager.plan(plugin)
                    elif action=="verify":result=manager.verify(plugin)
                    elif action=="refresh":result=manager.refresh()
                    elif action=="save-repo":result=manager.set_repository(chosen_resource)
                    elif action in {"install","uninstall","enable","disable"}:result=manager.change(action,plugin,request_id,prepare_only=action=="install" and not native)
                    else:raise ValueError("所选操作仅适用于 Codex；反重力使用原生安装、卸载和启停。")
                    results.put((result.get('available') is not False and result.get('state') not in {'unknown','failed','executing'},result))
                    return
                manager = Manager(chosen_repo or None, chosen_home)
                if action == "list": result = manager.list()
                elif action == "doctor": result = manager.doctor()
                elif action == "status": result = manager.status()
                elif action == "plan": result = manager.plan(plugin)
                elif action == "install": result = manager.install(plugin, native)
                elif action == "verify": result = manager.verify(plugin)
                elif action == "rollback": result = manager.rollback(plugin)
                elif action == "refresh": result = manager.refresh()
                elif action in {"start", "stop"}:
                    ids = list(manager.state()["plugins"].get(plugin, {}).get("requires", {}))
                    result = {"services": [manager.service(action, key) for key in ids]}
                results.put((True, result))
            except Exception as exc:
                results.put((False, {"error": str(exc)}))
        threading.Thread(target=worker, daemon=True).start()

    actions=[("查询目录", "list"), ("环境检查", "doctor"), ("安装计划", "plan"),
                          ("安装 / 更新", "install"), ("启动服务", "start"), ("停止服务", "stop"),
                          ("验证", "verify"), ("状态", "status"), ("本地文件回滚", "rollback"),("刷新仓库", "refresh")]
    if optional:actions += [("反重力已安装", "installed"),("保存反重力仓库", "save-repo"),
                          ("反重力卸载", "uninstall"),("反重力启用", "enable"),("反重力禁用", "disable")]
    for index,(title, action) in enumerate(actions):
        button = ttk.Button(controls, text=title, command=lambda a=action: run(a))
        button.grid(row=index//5,column=index%5,padx=2,pady=3,sticky="ew")
        buttons.append(button)
        button_actions.append((button,action))
    update_controls()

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
            readiness = result.get("capture_readiness") or result.get("registration", {}).get("capture_readiness")
            if ok and readiness and readiness["ready"] is not True:
                status.set("抓包尚未就绪，请按结果中的依赖准备或验证步骤处理。")
            else:
                status.set("执行结束，请查看结果中的注册状态和服务状态。" if ok else "执行失败，详情见上方。")
            busy = False
            update_controls()
            if optional:platform_box.configure(state="readonly")
        root.after(100, poll)

    def close():
        if busy:
            status.set("操作仍在进行，请等待完成后关闭窗口。")
        else:
            root.destroy()
    root.protocol("WM_DELETE_WINDOW", close)
    root.after(100, poll)
    root.mainloop()
