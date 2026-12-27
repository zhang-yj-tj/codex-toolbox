# windows-cowork 0.3.0 应用启动和后台窗口管理

优先业务插件，再用可靠的应用接口或代码。需要桌面控件时先用 windows-cowork，最后才用通用 Windows 控制。任务范围内的必要启动和常规控件操作沿用任务授权。系统权限、登录、UAC 和用户前台保护始终生效。

## 查找、等待和窗口状态

1. `find_apps(query="Photoshop")` 在当前用户及本机 32/64 位 App Paths 注册中查找可用本地 exe。核对路径。唯一精确注册名可传 `launch_app(app_name="Photoshop.exe", ...)`，重名或未登记时使用已核验的 `executable`。两者互斥。实际启动共用原有运行实例检查、非激活选项和回执。已运行的任务窗口可直接列举并认领。
2. `claim_window` 在 MCP 和 CLI 默认最多等待 3 秒，`wait_ms` 取 0 到 15000 毫秒。0 表示立即返回或报告占用。带等待的请求在其他会话释放窗口组后自动认领。仍忙则返回 `state=waiting`、`reason` 和 `retry_after_ms`，没有派发任何窗口动作。调用方继续等待并续调认领，原引用过期后重新核对相同目标。每个服务最多同时保留两个等待线程，其他请求可以继续执行。等待期间不持有数据库事务。不要跨会话接管或复用密钥。
3. `window_state` 使用会话、`window_lease`、稳定 `request_id` 和下表的 `action`。仅支持可见、启用、非置顶、无所有者的普通根窗口。当前前台组、访问不匹配、窗口标识变化均拒绝。无提权参数。进程可能自行激活，出现干扰时停止，查原回执及实际窗口状态。

| action | 操作与读回 |
| --- | --- |
| `minimize` | 不激活地最小化，核对 `minimized=true`。已最小化直接读回。 |
| `restore_background` | 仅从最小化状态非激活显示，再以 NOACTIVATE 降低层级。核对 `minimized=false` 与 `behind_applications=true`。 |
| `send_to_back` | 将普通窗口降到应用后方，核对原最小化状态和层级。不隐藏任务栏入口。 |

优先在最小化状态下使用应用接口或原生控件操作。原生 Edit 支持时可以直接写入并读回。截图在最小化时拒绝，受管 Chromium 点击仍需后台恢复后再检查。不同程序处理显示事件的行为可能不同。恢复操作仅核对窗口显示及层级，不能保证复原第三方应用的全屏、最大化布局或渲染状态。异步请求派发后读回不确定会记录 `unknown`，仅查询 `operation_status`，不要重复发送。

## 0.2.6 后台浏览器、截图和会话恢复

## 在独立 Edge 或 Chrome 窗口中点击

网页操作优先使用隔离浏览器。需要在当前 Windows 桌面保留独立任务栏窗口时，可以通过持续连接的 stdio MCP 操作本次新建的网页。使用临时浏览器配置，未登录，不连接个人浏览器、外部调试端口或其他聊天的窗口。一般桌面功能不依赖 Node。

1. 准备 `shared` 会话。将标准安装位置的 `msedge.exe` 或 `chrome.exe` 绝对路径和 `browser_url` 传给 `launch_app`。仅支持 HTTP(S)，不带账号、密码、自定义启动参数或工作目录。每次写入使用稳定的 `request_id`。
2. 核对启动回执的 `page_ready`、`pid` 和干扰标志，再用 `list_windows` 找到这个进程的唯一目标，检查标题和任务栏资格。用 `claim_window` 取得租约。窗口在导航前已经绑定会话，释放租约不会把操作权交给其他聊天。
3. `inspect_window` 使用默认的 `auto` 或显式的 `browser`。对最新检查中允许 `invoke` 的按钮或同窗链接调用 `control`。每次有效点击后重新检查页面和业务状态。旧快照、被替换的元素、链接或表单目标变化、前台和最小化窗口均不能继续点击。标题变化时先检查操作结果，用原会话重新核对进程和窗口再认领。
4. `screenshot` 返回 `source=browser_viewport` 的网页可见区域 PNG，不包括浏览器工具栏、扩展弹窗或 Windows 对话框。实际查看画面后再判断结果。原有非受管窗口仍走原生截图与质量检查。
5. 保存所需结果后，向已获准关闭的任务窗口发 `close_window`，读回已关闭，再释放租约和结束会话。仅释放租约或调用 `close_session` 不会替你关闭浏览器。临时浏览器及其页面连接随 stdio 服务退出而结束，不能用于存放未保存工作。

浏览器路径需要本机 Node.js 20+（可用 `ISOLATED_BROWSER_NODE` 指定本地绝对路径）和同一工具库中隔离浏览器随附的 Playwright Core 1.66.0。读取已核验摘要的本地归档，无需联网安装。缺失时按返回的错误检查依赖。普通共享窗口的纯 UIA 写入仍受限制。个人浏览器、系统权限页面、跨窗口跳转和下载不属于此接口的操作范围。

## 原生窗口的诊断

只读检查在固定的 DPI 缩放模式下比较鼠标位置。出现 `possible_interference` 或 `desktop_changed` 时，检查停止，原窗口租约拒绝后续截图和操作。释放租约，不要自动重试。彩色边框包围的单色画面会提示内容无法核实。

首次构建在独立临时目录内编译。较深的运行目录会使用短缓存名，校验仍采用完整摘要。若仍无法为 .NET 启动预留足够路径长度，会在创建进程前返回 `HELPER_PATH_TOO_LONG`。

`health` 成功后，宿主文件沙箱仍可能禁止共享 broker 持久目录的必要写入。旧版 0.2.3 的同进程 `Engine.prepare_session()` 可能抛出 `sqlite3.OperationalError: attempt to write a readonly database`，stdio 可能只返回 `WINDOWS_COWORK_INTERNAL_ERROR`。0.2.4 起的结构化诊断见下文。健康检查不能确认实际运行身份拥有 broker 的必要访问权或 DPAPI 能力。

检查 `check_state_access`、底层错误和任务实际执行身份，确认宿主是否允许数据库及其事务辅助文件的必要目录访问。新版只有 `ticket_outcome=not_created` 且故障已修复时才可重新准备；旧版原生只读异常也要先用当前任务范围内的只读证据核实未创建票据。`unknown`、`created` 或未收到回执时停止重发。原任务已有授权且宿主支持正规权限申请时，可请求最小必要目录访问，或通过宿主批准的原 Windows 用户交互上下文重新运行同一已验证插件入口。保持同一个默认共享 broker、账号及租约，禁止自行修改 ACL、自动提权、更换生产 HOME、复制 broker 或切换锁域。

`new_session` 中的 `DPAPI_UNAVAILABLE` 属于另一阶段。此时 `prepare_session` 可能已生成票据；单独核对本次事务是否回滚、是否已有 session 或窗口。确认无 session/窗口且失败事务已回滚，才可在宿主批准的原 Windows 用户上下文中新建独立会话，保留原失败记录和旧票据的既有有效期。票据绑定原进程，不能跨进程传入，未知结果也不能通过新票据重发。DPAPI 不可用时禁止明文替代或绕过系统保护。授权恢复路径详见 [同一插件入口回退](skills/control-windows/references/installed-entry.md)。

0.2.5 的运行说明记录了历史 0.2.3 的只读错误、原账户创建会话和后台测试，以及目录权限恢复后另遇 DPAPI 失败的两阶段证据。实际运行仍依赖宿主的正规授权和当前账号的 DPAPI 支持。

# windows-cowork 0.2.4 会话票据错误诊断（Issue #32）

`health` 成功后，`prepare_session` 仍可能因为 broker 状态库只读、无法打开、锁占用或其他故障而失败。MCP 返回 `isError=true`，其文本内容是 JSON 诊断。CLI 返回相同诊断到 stderr。

| 字段 | 含义 |
|---|---|
| `error` | 稳定错误码，例如 `WINDOWS_COWORK_BROKER_READ_ONLY`、`WINDOWS_COWORK_BROKER_ACCESS_DENIED`、`WINDOWS_COWORK_BROKER_OPEN_FAILED`、`WINDOWS_COWORK_BROKER_LOCKED`。 |
| `stage` | 实际失败阶段 `ticket_generation`、`state_directory`、`open`、`schema`、`lock`、`ticket_write`、`commit` 或 `close`。 |
| `ticket_outcome` | `not_created` 表示可确认无票据提交，`unknown` 表示结果不能确认，`created` 表示票据已提交但未能返回。 |
| `automatic_retry` | 始终为 `false`。 |
| `check_state_access` | 是否需要核查实际 broker 状态目录及数据库的访问条件。此提示不证明 Windows ACL 是根因。 |
| `sqlite_code`、`os_errno`、`winerror` | 底层错误存在时提供对应数字码。诊断中不含原始异常文本、路径、SQL、票据或用户标识。 |

票据只尝试写入一次。提交结果未确认、已创建却未返回，或传输层未收到回执时停止重发。`not_created` 可在真实故障得到修正后独立发起下一次请求，使用上文的正规宿主权限恢复路径并保持同一个已验证 broker。

在实际受限 Node 子进程中，已安装 0.2.3 的 stdio 入口用独立的合成只读数据库复现了通用错误。0.2.4 的同入口返回 `READ_ONLY / ticket_write / not_created`，票据计数保持 0；独立可写数据库的一次请求计数为 1。历史故障的具体 ACL 或 SQLite 原始错误尚无法追溯。实际用户数据库和本地安装未改动。测试没有创建桌面窗口。

# windows-cowork 0.2.3：MCP stdio UTF-8 编码修复（Issue #30）

Windows 默认管道码页可能是 GBK。旧版使用 Python 文本流直接读写 MCP，带中文标签的 `new_session` 可能读错输入、返回客户端无法解码的字节，甚至在处理请求前退出。会话已经创建时，返回解码失败也不能证明创建未执行。

`--stdio` 现在按 UTF-8 字节读取和输出，每条 JSON-RPC 消息以 LF 分隔。无效 UTF-8 请求返回 JSON-RPC 解析错误，后续独立请求仍可处理。保持原有会话、窗口租约和后台保护机制；无需设置 Windows 系统码页或 `PYTHONIOENCODING`。如更新前已遇到会话创建回执错误，沿用原有状态核实及禁止盲目重试的流程。

# windows-cowork 0.2.2：合作式 Tk 事件循环唤醒

修复自有合作式 Tk 8.6 应用在连续后台截图后定时器可能停止处理的问题（Issue #24）。实际合成应用中，第二次截图返回成功，此后 GUI 心跳与关闭定时器停顿；一次发送至该夹具自身外框的空消息立即恢复心跳。结合 Tcl 8.6.15 Windows notifier 的等待实现，原生消息等待是目前得到实测支持的原因。未取得确切 C 调用栈。

在已验证的自有原生外框创建一个周期为 100 毫秒的原生窗口定时器。其定时消息只用于唤醒消息队列，不执行 Tcl 或应用动作。创建失败则回收隐藏外框并终止启动；关闭时取消定时器并回收窗口。此机制仅在显式使用 `BackgroundTk` 的合作式应用内运行，沿用任务栏、窗口租约、前台保护、原生 UAC 与 shared 控件限制。旧版原始 Tk 入口拒绝策略继续适用。

相关实现和文档见 [Tcl Windows notifier](https://github.com/tcltk/tcl/blob/core-8-6-15/win/tclWinNotify.c#L440-L501)、[SetTimer](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-settimer) 及 [KillTimer](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-killtimer)。定向测试与真实验收状态见 [验证](VALIDATION.json)。

# windows-cowork 0.2.1：管理员窗口的单次后台读写

窗口列表和原生控件检查的 `access` 返回当前辅助程序和目标进程的完整性级别（RID）、提升状态、UIAccess、是否同用户及同会话，以及访问状态。普通辅助程序无法向更高完整性目标发送写入消息时，预检返回 `ELEVATION_REQUIRED`、`rejected` 和 `mutation_may_have_run=false`。无法核实身份、系统/受保护进程和不同用户/会话的目标会被拒绝。这个预检只根据 Windows 令牌状态判断能力，不能解释过去缺少 Win32 错误码的 unknown。

对于已经授权的本聊天 shared 窗口，标准 Edit、Button 的原生 `set_value`、`invoke`、`toggle` 或 `close_window` 可显式设置 `request_elevation=true`。普通窗口继续使用普通辅助程序。需要获得高完整性时，控制器验证同一用户、交互会话和窗口/进程身份，再通过正常 Windows UAC 临时启动固定哈希的同一程序。仅在目标是高完整性等级的管理员窗口、原生标准控件和原有窗口租约范围内发出一次请求；UAC 与安全桌面由 Windows 处理。取消 UAC 时未派发则返回 `ELEVATION_CANCELLED / rejected`。明确 `ELEVATION_REQUIRED / rejected` 后，可为实际提升操作使用一个新的稳定 request_id；旧 unknown 和相同逻辑意图仍被原回执保护，禁止更换 ID 重发。

提升通道采用仅本机、单实例、随机名称的命名管道，使用当前用户、SYSTEM、Administrators 的显式 ACL，限制令牌模拟级别，并核实双方进程句柄、PID、创建时间、用户和会话。控制器持有已验证辅助程序的只读拒写锁。请求文本仅在管道内传输，命令行只有随机 ID、带私有随机量的摘要、发起辅助程序的身份与时限。写入请求受原快照时限和操作回执保护约束；只读请求受租约复核、35 秒截止和存活校验约束。提升后的辅助程序重新验证目标、控件及对应操作的桌面/前台条件。回执与本次请求绑定。窗口关闭仍只发 WM_CLOSE，提升程序没有任意命令、启动其他程序、文件写入、截图或 UIA 接口，并在这一请求结束后退出。

明确的安装、更新或修复任务中，若实际用户指令或适用的 AGENTS.md 已授予代接受标准软件许可/EULA 的权限，模型可在任务范围内处理许可页、必要依赖或驱动安装和权限申请，无需再次业务确认。普通安装器窗口仍受窗口租约和后台控件限制；高完整性原生目标可使用上述单次 `request_elevation=true`。Windows UAC、安全桌面及宿主强制审核按真实要求处理，授权本身不能替代实际系统批准。

Win32 消息返回失败时读取实际 last-error。错误 5 为明确的访问拒绝；错误 1460 为超时；其他错误及返回 0 但无错误码视为无法确认的消息失败。toggle 已成功改变复选状态后若后续派发失败，操作仍为 unknown。可能已派发的超时和回执丢失均为 unknown，不终止后重试。管理员控件依然可能使用自绘元素、自己抢前台或受应用特定消息规则限制。普通截图和 shared 纯 UIA 写入的限制保持原有约定；UAC、登录安全桌面不可操作。

读取管理员安装器的复选状态时，可显式调用 `inspect_window(backend="native", request_elevation=true)`。单次正常 UAC 读取仅返回同一目标进程的原生按钮与复选框，结果带 `inspection_scope=same_process_native_buttons_only`；不读取提权 Edit，不输出文件。禁用复选框仍可有选中状态，读取失败、缺失或不确定均不当作未选。普通 native 读取还报告准确的消息错误；普通 UIA 可在独立的 `native_toggle_states` 中提供只读补充，不成为可写节点。

已用独立原生 Win32 管理员夹具实际验证：普通 RID 8192 辅助程序面对同用户/会话的 RID 12288 窗口，预检拒绝且计数保持 0。单次提升后按钮操作完成，计数变为 1；相同请求与 operation_status 读回一致，计数仍为 1。业务操作前后桌面、前台和光标读数无变化，观察到输入活动。另在真实 Npcap 1.90 安装器中，普通读取的 Win32 错误 5 被如实保留；单次提权只读明确核实 WinPcap 兼容选项未选，独立的 Install 步骤已实际执行。安装器换页的某些同步调用仍可能超时，保留其原始 unknown，通过稳定的新页面及实际组件状态核实后，仅继续不同且已授权的后续步骤，不重发原动作。提升后的 set_value、toggle、close、真实 UAC 取消和超时恢复的普遍兼容性仍未全面验收。

相关 Windows 文档：[SendMessageTimeout](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-sendmessagetimeoutw)、[ShellExecuteEx](https://learn.microsoft.com/windows/win32/api/shellapi/nf-shellapi-shellexecuteexw)、[CreateNamedPipe](https://learn.microsoft.com/windows/win32/api/namedpipeapi/nf-namedpipeapi-createnamedpipew)、[命名管道权限](https://learn.microsoft.com/windows/win32/ipc/named-pipe-security-and-access-rights)。定向验证和实际高权限应用覆盖范围见 [验证](VALIDATION.json)。

# windows-cowork 0.2.0

shared 模式支持自有 Python/Tk 8.6 单根程序显式使用 `BackgroundTk`，可按原有 `launch_app` 协议启动。适配器在应用主线程创建隐藏的原生普通外框，将 Tk 根窗嵌入真正的 `WS_CHILD` 子容器。完成初始布局和父子关系校验后，以不激活、置于底层的方式显示外框，清除启动期的 NOACTIVATE 样式。用户可正常点击窗口；不会修改应用任务栏分组身份。已知 raw Tk 入口仍在进程创建前拒绝。

## 自有应用接入

检查实际安装、启用状态和包根路径，参考 [已安装入口](skills/control-windows/references/installed-entry.md)。对于允许修改的自有脚本，把原本唯一的 `tkinter.Tk()` 根窗显式改成 `BackgroundTk()`，其余初始控件和事件循环保留。下面脚本的第一个参数是已核验包含此适配器的 `windows-cowork` 包根目录。

```python
from pathlib import Path
import sys
from tkinter import ttk

sys.path.insert(0, str(Path(sys.argv[1]).resolve(strict=True)))
from cowork.tk_host import BackgroundTk

root = BackgroundTk()
root.title("我的应用")
root.geometry("620x320")
root.minsize(300, 160)
ttk.Label(root, text="准备就绪").pack()
root.mainloop()
```

用已核对的本地 `python.exe` 调用 `launch_app`，`arguments` 为 `["-B", "-E", 脚本绝对路径, 已核验的插件包根目录]`，确保脚本确实支持独立实例再设置 `independent_instance=true`。沿用本聊天的 shared 会话凭据及稳定 request_id，正常核对启动、认领窗口、截图和关闭回执。不要将适配器用于第三方原始 Tk 脚本的动态构造器替换。Codex Toolbox 管理器提供显式 `toolbox.gui.launch(..., root_factory=BackgroundTk)` 参数，管理器默认独立启动保持原有行为。

接入范围为 Windows、Tk 8.6（实测 8.6.15）、新进程、主线程、单根窗，支持构造后的初始标题、`WIDTHxHEIGHT`、初始 minsize、普通子控件和应用自己的 `WM_DELETE_WINDOW` 关闭处理。适配器跳过 Tk 用户启动 profile，以免隐式执行额外 GUI 脚本。额外 `Toplevel`、多根窗、菜单、动态窗口几何与状态、主动聚焦、弹出对话框、完整快捷键和应用主动激活行为尚未兼容验收；调用方需遵循此接入范围。shared 纯 UIA 写入仍受原有技术限制。观察到实际干扰或 unknown 时停止写入并读回，既不重发也不换真实输入或私有桌面。

真实 shared 输入桌面上，使用显式根窗工厂分别验证了 Codex Toolbox 两种管理器界面。两次窗口实际截图完整、实际任务栏唯一身份出现与移除、关闭读回、前台/光标/输入/桌面观察均通过。测试中的独立任务栏身份仅用于测量。已安装缓存和 Codex 原生会话加载没有在本次修复中改变。详见 [验证](VALIDATION.json) 与 [审查](IMPORT_REVIEW.md)。

# windows-cowork 0.1.2（历史）

默认 shared 模式会在启动前检查常见 Python/Tk 入口。首次创建 Tk 顶层窗口时，先 withdraw 再设置 NOACTIVATE 仍可能影响前台。识别到直接构造 Tk 根窗、实例化根窗子类、用该子类替换 tkinter.Tk 或 `-m tkinter` 时，`launch_app` 返回 `rejected / SHARED_TK_STARTUP_UNSAFE`，不会创建进程。请用应用专用接口或无界面检查。不要换参数绕过拒绝、抢回焦点或自行改为 private。

检查限于常见解释器名称、直接本地 .py/.pyw 入口（最多 512 KiB）、常见 -c 调用和 -m tkinter。静态检查可能误判未执行的分支，无法识别所有间接导入、打包程序、动态参数或不可检查的文件。未命中时保留原有观察与 unknown 保护。0.1.2 当时尚未提供合作式适配器。

# windows-cowork 0.1.1

优先承担普通桌面 GUI 任务，不必先强调后台/并发；用户任务内的应用控制和新窗口常规操作不重复审批。当前聊天未加载工具时，核对已安装入口后可使用同一插件实现，不因入口缺失直接转通用电脑控制。保留 no-focus、独占租约、幂等、OS/宿主权限与原有数据边界。

本次改变发现与使用说明，未扩大底层后台控制能力，也不保证旧聊天自动热加载。详见 IMPORT_REVIEW.md。

# Windows 共用控制器（实验版）0.1.0

基于固定版本 [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) 的真实 UI Automation 核心改造，增加每聊天能力凭据、跨进程独占窗口租约、幂等回执、超时和后台 Win32 适配。不是原版鼠标键盘工具的改名。

**默认普通桌面窗口：保留任务栏入口，启动不激活、不置顶，置于其他窗口后面。** 不永久设置 NOACTIVATE；用户仍可正常点击窗口。每个聊天使用自己的窗口，其他聊天不能通过租约意外同时编辑同一窗口。当前前台窗口不写入。任务栏可按应用分组，工具窗口与单实例启动器不保证有独立按钮；启动会报告实际观察。

shared 默认模式支持窗口列表、UIA 树、标准 Edit/按钮后台消息与拥有窗口截图；按钮直接发标准父窗口通知，避免 BM_CLICK 聚焦路径。**纯 UIA 写入在 shared 下禁用**：实测 WPF 的 SetValue/Invoke 会由 provider 自行激活窗口，不能仅靠不调用 SetFocus 保证后台安全。遇到这类控件用已安装的专用应用适配器，或在用户明确选择后使用 private；不会自动抢真实鼠标键盘。

private 是明确可选的独立 Win32 桌面，不切换用户桌面，可使用 Windows-MCP 的 Value/Invoke/Toggle/Selection/Expand/Range/Scroll 模式；这些窗口不出现在当前任务栏。不把 private 当账户/文件/安全隔离，不把现有窗口搬过去。

运行环境：Windows 交互用户会话、Python 3.12（实测3.12.10）、系统 Windows PowerShell/.NET Framework。管理器无需安装 Python 第三方依赖；包内附固定版本纯源码 comtypes，首次操作编译自有 C# 辅助程序并缓存到私有运行目录，不修改系统环境，不下载代码。健康查询不编译、不启动应用、不创建运行目录。没有安装/登录弹窗；宿主执行审批、OS 权限、UAC 与当前任务授权不能被插件关闭。

通过既有 codex-toolbox 市场安装 `windows-cowork`，需要时新建聊天加载。此次上架不代表已安装或当前会话已加载。无参数 `python -B main.py` 仅查询健康，`--stdio` 为持久 MCP 入口；不提供任意 PowerShell/鼠标坐标/键盘注入/杀进程工具。

运行数据默认 `%LOCALAPPDATA%/CodexToolbox/windows-cowork`，也可显式 `WINDOWS_COWORK_HOME` 或 `--home`。会话 key、窗口目标、控件快照及回执使用当前 Windows 用户 DPAPI 保存；截图/交接文件是该用户目录内普通文件。更新不删除运行数据/旧截图，也不杀应用。窗口租约默认15分钟、快照2分钟；超时不自动重放，不以截图存在代表视觉验证。

已验收：两个普通任务栏资格测试窗口并发写入/按钮→文件读回与实际截图；两个 private WPF 窗口通过真正上游 UIA 实际操作。两组最终验收的输入桌面、前台和光标观察无变化。尚未对所有日常应用、高权限进程、自绘控件或 GPU 截图验收，不承诺任意应用完全无副作用。详见 [审查](IMPORT_REVIEW.md)、[验证](VALIDATION.json) 和 [来源许可](NOTICE.md)。
