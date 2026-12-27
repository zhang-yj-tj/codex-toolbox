"""Desktop manager with independent Codex, optional Antigravity and AGENTS.md pages."""
import json
import queue
import threading
import uuid
import tkinter as tk
from tkinter import filedialog, ttk

from .agents import AgentsManager, preview_token, unified_diff
from .manager import Manager
from .storage import default_home


def browser_onboarding_text(onboarding):
    """Show the browser configuration handoff in the current manager window."""
    state = onboarding["state"]
    states = {
        "ready": "浏览器扩展已连接，首次同步完成。",
        "selection_required": "请在对话中选择一个或多个浏览器并准备扩展。",
        "awaiting_extension": "已选择浏览器，等待在相应浏览器配置中加载扩展。",
        "browser_unavailable": "未发现支持的浏览器，请先安装或重新检测。",
        "native_unverified": "隔离浏览器的原生注册尚未核验。",
        "native_check_failed": "原生注册检测失败，请重新验证。",
        "registration_changed": "注册状态发生变化，请重新验证。",
        "probe_unsupported": "当前版本需要更新才能使用扩展首次配置引导。",
        "probe_failed": "扩展配置状态暂不可知，请重新验证。",
    }
    selected = set(onboarding.get("selected_browsers") or [])
    heading = states.get(state, "扩展配置尚未完成，请查看验证结果。")
    verification = onboarding.get("verification")
    if state == "selection_required" and selected:
        heading = "已选择的浏览器需要重新准备连接端，请沿用原选择。"
    elif state == "ready" and verification:
        heading = {"ready": "浏览器扩展已连接，逐来源 Cookie 导入验证通过。",
                   "pending": "浏览器扩展已连接，等待逐来源 Cookie 导入验证。",
                   "empty": "浏览器扩展已连接，暂无 Cookie 可导入。",
                   "partial": "浏览器扩展已连接，Cookie 导入验证部分完成。",
                   "failed": "浏览器扩展已连接，部分 Cookie 导入验证失败。"}.get(verification["state"], heading)
    lines = [heading]
    if onboarding.get("extension_version"):
        lines.append(f"扩展版本 {onboarding['extension_version']} · 已连接来源 {onboarding['connected_sources_count']}")
    detected = onboarding.get("detected_browsers") or []
    if detected:
        lines.append("浏览器与选择状态（在对话中可多选）")
        for browser in detected:
            label = "已选择" if browser["id"] in selected else "未选择"
            if not browser["installed"]:
                label = "未检测到"
            elif not browser["supported"]:
                label = "暂不支持自动连接"
            elif browser["id"] in selected and browser.get("native_ready") is False:
                label = "已选择，连接端待准备"
            lines.append(f"  {browser['display_name']} · {label}")
            if browser["id"] in selected and browser.get("native_ready") and browser.get("extension_path"):
                lines.append(f"    扩展安装目录 {browser['extension_path']}")
            if browser["installed"] and browser["supported"] and state != "ready" and browser.get("install_instructions"):
                lines.append(f"    {browser['install_instructions']}")
    if state != "ready" and onboarding.get("compiler_available") is False:
        lines.append("准备本机连接端所需的系统编译工具未检测到，请查看隔离浏览器配置状态。")
    if state == "selection_required" and onboarding.get("prepare_argv"):
        lines.append("在 Codex 对话中说明所选浏览器，插件准备完成后会给出各浏览器扩展的安装目录。")
    if state in {"selection_required", "awaiting_extension"}:
        lines.append("在目标浏览器配置的扩展管理页完成加载，扩展连接后无需复制手动配对资料。")
    if verification:
        verification_labels = {"ready": "逐来源 Cookie 导入验证通过", "pending": "等待逐来源 Cookie 导入验证",
                               "empty": "已连接的来源暂无 Cookie 可导入", "partial": "已有部分来源完成 Cookie 导入验证",
                               "failed": "Cookie 导入验证失败，请查看各来源结果"}
        lines.append(verification_labels.get(verification["state"], "Cookie 导入验证状态待确认"))
        source_labels = {"verified": "已验证", "empty": "无 Cookie 可导入", "pending": "待验证",
                         "awaiting_extension": "等待扩展", "partial": "部分导入", "failed": "失败",
                         "not_tested": "未验证", "disabled": "已停用"}
        for source in verification.get("sources", []):
            lines.append(f"  {source.get('label') or source.get('source_id')} · {source_labels.get(source.get('state'), '未知')}")
        if verification["state"] != "ready" and onboarding.get("verify_sources_argv") and state != "browser_unavailable":
            lines.append("扩展安装后，请在对话中继续，插件会逐来源验证 Cookie 导入并报告实际结果。")
    return "\n".join(lines)


def launch(repo=None, home=None, platform="codex", resource_repo=None, bridge_home=None, root_factory=None):
    from .antigravity import AntigravityManager, installed_bridge
    optional = installed_bridge(repo, home) is not None
    root = tk.Tk() if root_factory is None else root_factory()
    root.title("Codex Toolbox · 个人工具库")
    root.geometry("980x680")
    root.minsize(760, 520)
    frame = ttk.Frame(root, padding=16)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Codex Toolbox", font=("Segoe UI", 22, "bold")).pack(anchor="w")

    repo_var = tk.StringVar(value=str(repo) if repo else "")
    home_var = tk.StringVar(value=str(home or default_home()))
    results = queue.Queue()
    buttons, entries, busy = [], [], False
    preview = None
    editor_baseline = ""

    def choose(variable):
        value = filedialog.askdirectory(parent=root)
        if value:
            variable.set(value)

    def directory_row(parent, label, variable):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=label, width=20).pack(side="left")
        entry = ttk.Entry(row, textvariable=variable)
        entry.pack(side="left", fill="x", expand=True)
        entries.append(entry)
        button = ttk.Button(row, text="选择", command=lambda: choose(variable))
        button.pack(side="right", padx=5)
        buttons.append(button)

    directory_row(frame, "Codex 源码 / 快照", repo_var)
    directory_row(frame, "安装与数据目录", home_var)
    notebook = ttk.Notebook(frame)
    notebook.pack(fill="both", expand=True, pady=(10, 0))
    status = tk.StringVar(value="就绪。选择管理页后查询或操作。")
    ttk.Label(frame, textvariable=status).pack(anchor="w", pady=(8, 0))

    def scroll_text(parent, *, editable=False):
        holder = ttk.Frame(parent)
        holder.pack(fill="both", expand=True)
        text = tk.Text(holder, wrap="word", font=("Consolas", 10), state="normal" if editable else "disabled", width=35)
        scrollbar = ttk.Scrollbar(holder, orient="vertical", command=text.yview)
        scrollbar.pack(side="right", fill="y")
        text.configure(yscrollcommand=scrollbar.set)
        text.pack(side="left", fill="both", expand=True)
        return text

    def write_text(widget, value, editable=False):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("end", value)
        widget.configure(state="normal" if editable else "disabled")

    pages = {}

    def run_all():
        if busy:
            return
        chosen_repo, chosen_home = repo_var.get(), home_var.get()
        resource = pages["antigravity"]["resource"].get() if optional else None
        request_id = uuid.uuid4().hex

        def work():
            from .update_all import UpdateAll
            def progress(event):
                results.put(("all-progress", "update-all", True, event))
            result = UpdateAll(chosen_repo or None, chosen_home, resource or None, bridge_home).run(request_id, progress)
            return result.get("state") == "completed", result

        submit("all", "update-all", work)

    all_button = ttk.Button(frame, text="更新全部", command=run_all)
    all_button.pack(anchor="e", before=notebook, pady=(4, 0))
    buttons.append(all_button)

    def run_plugin(target, action):
        # Capture all Tk values on the UI thread.
        if busy:
            return
        chosen_repo, chosen_home = repo_var.get(), home_var.get()
        page = pages[target]
        plugin = page["selection"].get()
        native = not page["prepare_only"].get()
        resource = page["resource"].get() if target == "antigravity" else None
        request_id = uuid.uuid4().hex

        def work():
            if target == "antigravity":
                manager = AntigravityManager(chosen_repo or None, chosen_home, resource or None, bridge_home)
                if action == "list": result = manager.list()
                elif action == "installed": result = manager.installed()
                elif action == "doctor": result = manager.doctor()
                elif action == "status": result = {"repository": manager.repositories(), "inventory": manager.installed()}
                elif action == "plan": result = manager.plan(plugin)
                elif action == "verify": result = manager.verify(plugin)
                elif action == "refresh": result = manager.refresh()
                elif action == "save-repo": result = manager.set_repository(resource)
                elif action in {"install", "uninstall", "enable", "disable"}:
                    result = manager.change(action, plugin, request_id, prepare_only=action == "install" and not native)
                else: raise ValueError("未知的反重力管理操作。")
                ok = result.get("available") is not False and result.get("state") not in {
                    "unknown", "failed", "executing", "command_succeeded_readback_required"
                }
                return ok, result
            manager = Manager(chosen_repo or None, chosen_home)
            if action == "list": result = manager.list()
            elif action == "doctor": result = manager.doctor()
            elif action == "status": result = manager.status()
            elif action == "plan": result = manager.plan(plugin)
            elif action == "install": result = manager.install(plugin, native)
            elif action == "verify": result = manager.verify(plugin)
            elif action == "login": result = manager.login(plugin, request_id)
            elif action == "rollback": result = manager.rollback(plugin)
            elif action == "refresh": result = manager.refresh()
            elif action in {"start", "stop"}:
                ids = list(manager.state()["plugins"].get(plugin, {}).get("requires", {}))
                result = {"services": [manager.service(action, key) for key in ids]}
            else: raise ValueError("未知的 Codex 管理操作。")
            return True, result

        submit(target, action, work)

    def plugin_page(target, title, actions, resource=None):
        page = ttk.Frame(notebook, padding=10)
        notebook.add(page, text=title)
        if resource is not None:
            directory_row(page, "反重力资源目录", resource)
        selection = tk.StringVar(value="grill-me" if target == "codex" else "")
        row = ttk.Frame(page)
        row.pack(fill="x", pady=6)
        ttk.Label(row, text="插件 ID", width=20).pack(side="left")
        entry = ttk.Entry(row, textvariable=selection)
        entry.pack(side="left", fill="x", expand=True)
        entries.append(entry)
        prepare_only = tk.BooleanVar(value=False)
        check = ttk.Checkbutton(page, text="仅准备文件（不安装到所选宿主）", variable=prepare_only)
        check.pack(anchor="w")
        entries.append(check)
        controls = ttk.Frame(page)
        controls.pack(fill="x", pady=6)
        login_button = None
        for index, (label, action) in enumerate(actions):
            button = ttk.Button(controls, text=label, command=lambda t=target, a=action: run_plugin(t, a))
            button.grid(row=index // 5, column=index % 5, padx=2, pady=3, sticky="ew")
            buttons.append(button)
            if action == "login":
                login_button = button
        output = scroll_text(page)
        pages[target] = {
            "page": page, "resource": resource, "selection": selection,
            "prepare_only": prepare_only, "output": output,
            "login_button": login_button,
        }
        selection.trace_add("write", lambda *_: update_controls())

    plugin_page("codex", "Codex插件", [
        ("查询目录", "list"), ("环境检查", "doctor"), ("安装计划", "plan"),
        ("安装 / 更新", "install"), ("启动服务", "start"), ("停止服务", "stop"),
        ("验证", "verify"), ("登录 / 凭据", "login"), ("状态", "status"), ("本地文件回滚", "rollback"), ("刷新仓库", "refresh"),
    ])
    if optional:
        resource_error = None
        try:
            selected_resource = AntigravityManager(repo, home, resource_repo, bridge_home).repo
        except Exception as exc:
            selected_resource = None
            resource_error = str(exc)
        resource_var = tk.StringVar(value=str(selected_resource) if selected_resource else "")
        plugin_page("antigravity", "反重力插件", [
            ("查询目录", "list"), ("环境检查", "doctor"), ("安装计划", "plan"),
            ("安装 / 更新", "install"), ("反重力已安装", "installed"),
            ("验证", "verify"), ("状态", "status"), ("刷新仓库", "refresh"),
            ("保存反重力仓库", "save-repo"), ("反重力卸载", "uninstall"),
            ("反重力启用", "enable"), ("反重力禁用", "disable"),
        ], resource_var)
        if resource_error:
            write_text(pages["antigravity"]["output"], resource_error)
        if platform == "antigravity":
            notebook.select(pages["antigravity"]["page"])

    agents_page = ttk.Frame(notebook, padding=10)
    notebook.add(agents_page, text="AGENTS.md")
    source_label = tk.StringVar()
    local_label = tk.StringVar()
    agents_state = tk.StringVar(value="尚未检查。")
    ttk.Label(agents_page, textvariable=source_label, wraplength=880).pack(anchor="w")
    ttk.Label(agents_page, textvariable=local_label, wraplength=880).pack(anchor="w")
    ttk.Label(agents_page, textvariable=agents_state, wraplength=880).pack(anchor="w", pady=(4, 0))
    agents_controls = ttk.Frame(agents_page)
    agents_controls.pack(fill="x", pady=7)
    reload_button = ttk.Button(agents_controls, text="读取状态与差异", command=lambda: run_agents("preview"))
    reload_button.pack(side="left", padx=2)
    buttons.append(reload_button)
    copy_button = ttk.Button(agents_controls, text="将模板放入编辑区", command=lambda: copy_template())
    copy_button.pack(side="left", padx=2)
    compare_button = ttk.Button(agents_controls, text="预览编辑差异", command=lambda: compare_edited())
    compare_button.pack(side="left", padx=2)
    merge_button = ttk.Button(agents_controls, text="应用编辑结果", command=lambda: run_agents("merge"))
    merge_button.pack(side="left", padx=2)
    replace_button = ttk.Button(agents_controls, text="按模板完整替换", command=lambda: run_agents("replace"))
    replace_button.pack(side="left", padx=2)

    editors = ttk.Frame(agents_page)
    editors.pack(fill="both", expand=True)
    diff_panel = ttk.Frame(editors)
    diff_panel.pack(side="left", fill="both", expand=True, padx=(0, 6))
    diff_heading = tk.StringVar(value="本机与仓库模板的差异")
    ttk.Label(diff_panel, textvariable=diff_heading).pack(anchor="w")
    diff_output = scroll_text(diff_panel)
    edit_panel = ttk.Frame(editors)
    edit_panel.pack(side="left", fill="both", expand=True)
    ttk.Label(edit_panel, text="合并编辑（初始为本机内容，缺失时为模板）").pack(anchor="w")
    edit_output = scroll_text(edit_panel)
    ttk.Label(agents_page, text="应用会保留旧文件备份，并核对预览时的文件摘要。").pack(anchor="w", pady=(5, 0))

    def show_paths():
        manager = AgentsManager(repo_var.get() or None)
        source_label.set(f"仓库分发模板：{manager.template_path or '请选定 Codex 源码 / 快照'}")
        local_label.set(f"本机全局指令：{manager.local_path}")

    def update_controls():
        state = "disabled" if busy else "normal"
        for widget in buttons + entries:
            widget.configure(state=state)
        for page in pages.values():
            button = page.get("login_button")
            if button is not None:
                allowed = not busy and page["selection"].get() in {"antigravity-bridge", "plugin-importer", "git-publisher", "owner-ops", "colab-compute"}
                button.configure(state="normal" if allowed else "disabled")
        preview_state = "normal" if not busy and preview and preview["ready_for_preview"] else "disabled"
        for widget in (copy_button, compare_button, merge_button, replace_button, edit_output):
            widget.configure(state=preview_state)

    def invalidate_preview(*_):
        nonlocal preview
        preview = None
        show_paths()
        agents_state.set("源码目录已变更，请重新读取差异。")
        update_controls()

    def copy_template():
        if preview and not busy:
            write_text(edit_output, preview["template_text"], editable=True)

    def compare_edited():
        if preview and not busy:
            current = (preview["local_text"] or "").encode("utf-8")
            desired = edit_output.get("1.0", "end-1c").encode("utf-8")
            diff_heading.set("编辑区差异（点击重新预览）")
            write_text(diff_output, unified_diff(current, desired, "merged/AGENTS.md") or "内容一致。")

    def run_agents(action):
        if busy:
            return
        chosen_repo = repo_var.get()
        merged = None
        token = None
        draft = None
        if action == "preview":
            edited = edit_output.get("1.0", "end-1c")
            if edited != editor_baseline:
                draft = edited
        if action != "preview":
            if not preview or not preview["ready_for_preview"]:
                return
            if action == "replace":
                token = preview["preview_id"]
            else:
                merged = edit_output.get("1.0", "end-1c").encode("utf-8")
                token = preview_token(preview["snapshot_id"], "merge", merged)

        def work():
            manager = AgentsManager(chosen_repo or None)
            if action == "preview":
                return True, {"preview": manager.preview(include_text=True), "draft": draft}
            result = manager.apply(token, merged)
            return True, {"applied": result, "preview": manager.preview(include_text=True)}

        submit("agents", action, work)

    def render_agents(result):
        nonlocal preview, editor_baseline
        preview = result["preview"]
        local, template = preview["local"], preview["template"]
        labels = {"present": "存在", "missing": "缺失", "invalid": "不可用", "unavailable": "未指定"}
        state_labels = {
            "matches_template": "本机与模板一致", "different": "本机与模板存在差异",
            "local_missing": "本机文件缺失", "unavailable": "无法比较",
        }
        message = state_labels[preview["state"]]
        message += f" · 模板 {labels[template['state']]}"
        if template["sha256"]:
            message += f" SHA-256 {template['sha256']}"
        message += f"\n本机 {labels[local['state']]}"
        if local["sha256"]:
            message += f" SHA-256 {local['sha256']}"
        if result.get("applied"):
            applied = result["applied"]
            message += "\n" + ("已应用，备份：" + str(applied["backup"] or "初次创建，无旧文件") if applied["changed"] else "内容一致，无需写入。")
        draft = result.get("draft")
        if draft is not None:
            message += "\n已保留未提交的编辑，请对照最新差异复核。"
        agents_state.set(message)
        diff_heading.set("本机与仓库模板的差异")
        if not preview["ready_for_preview"]:
            write_text(diff_output, "\n".join(filter(None, [template["error"], local["error"], "请选择含 docs/templates/AGENTS.md 的已审阅源码或快照。"])))
            write_text(edit_output, draft if draft is not None else "")
            editor_baseline = ""
            return
        write_text(diff_output, preview["diff"] or "内容一致。")
        local_text = preview["local_text"]
        editor_baseline = preview["template_text"] if local_text is None else local_text
        write_text(edit_output, draft if draft is not None else editor_baseline)

    def submit(target, action, work):
        nonlocal busy
        if busy:
            return
        busy = True
        update_controls()
        status.set("正在执行，请稍候…")

        def worker():
            try:
                ok, result = work()
                results.put((target, action, ok, result))
            except Exception as exc:
                results.put((target, action, False, {"error": str(exc)}))

        threading.Thread(target=worker, daemon=True).start()

    def poll():
        nonlocal busy, preview
        try:
            target, action, ok, result = results.get_nowait()
        except queue.Empty:
            pass
        else:
            if target == "all-progress":
                labels = {"codex": "Codex 插件", "antigravity": "反重力插件", "agents": "AGENTS.md"}
                section = labels.get(result.get("section"), "全部更新")
                status.set(f"{section} · {result.get('id', '')} · {result.get('state', '正在处理')}")
                root.after(100, poll)
                return
            if target == "all":
                write_text(pages["codex"]["output"], json.dumps(result, ensure_ascii=False, indent=2))
                notebook.select(pages["codex"]["page"])
                preview = None
                agents_state.set("全部更新已结束，请重新读取 AGENTS.md 差异；编辑区草稿保留。")
                status.set("全部更新完成，未变化项已跳过。" if ok else "全部更新部分完成，请查看各分类的待处理项。")
            elif target == "agents":
                if ok:
                    render_agents(result)
                    status.set("AGENTS.md 已读取，请查看差异。" if action == "preview" else "AGENTS.md 操作完成，已读回文件。")
                else:
                    preview = None
                    agents_state.set(result["error"])
                    status.set("AGENTS.md 操作失败，请先重新读取差异。")
            else:
                readiness = result.get("capture_readiness") or result.get("registration", {}).get("capture_readiness")
                onboarding = result.get("browser_onboarding") or result.get("registration", {}).get("browser_onboarding")
                login_state = result.get("login_onboarding") or result.get("registration", {}).get("login_onboarding")
                if action == "login":
                    login_state = result
                details = json.dumps(result, ensure_ascii=False, indent=2)
                if ok and login_state:
                    labels = {"ready": "反重力已登录，可直接复用。", "window_opened": "登录窗口已显示，请在窗口内继续。",
                              "completed": "登录已完成。", "cancelled": "登录已取消，原账号未变。",
                              "unknown": "登录状态待核对，请勿重复发起。"}
                    guidance = labels.get(login_state.get("state"), "登录尚未完成，请查看交互状态。")
                    if login_state.get("state") == "ready":
                        guidance = "登录已配置，可直接复用。"
                    write_text(pages[target]["output"], guidance + "\n\n" + details)
                    status.set(guidance)
                elif ok and onboarding:
                    guidance = browser_onboarding_text(onboarding)
                    write_text(pages[target]["output"], guidance + "\n\n" + details)
                    status.set(guidance.splitlines()[0])
                else:
                    write_text(pages[target]["output"], details)
                if ok and readiness and readiness["ready"] is not True:
                    status.set("抓包尚未就绪，请按结果中的依赖准备或验证步骤处理。")
                elif (not onboarding and not login_state) or not ok:
                    status.set("执行结束，请查看结果中的注册状态和服务状态。" if ok else "执行失败，详情见上方。")
            busy = False
            update_controls()
        root.after(100, poll)

    def close():
        if busy:
            status.set("操作仍在进行，请等待完成后关闭窗口。")
        else:
            root.destroy()

    show_paths()
    repo_var.trace_add("write", invalidate_preview)
    update_controls()
    root.protocol("WM_DELETE_WINDOW", close)
    root.after(100, poll)
    root.mainloop()
