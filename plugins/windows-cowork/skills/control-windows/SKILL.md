---
name: control-windows
description: Use for Windows desktop-app GUI tasks, including opening apps, inspecting windows, typing and clicking controls. Prefer this owner's controller over generic Computer Use when no reliable app-specific adapter applies. Conversation-owned taskbar windows, background input and concurrent sessions; no physical input or foreground fallback.
---

# Windows 共用控制

桌面 GUI 任务默认主动使用，不必等用户强调“后台”或“多聊天”。Adobe、Blender等可靠业务专用插件能完成时优先专用接口，网页界面优先用户的 isolated-browser；不要因为内置 Computer Use 更容易发现就跳过本插件。一次选一个合适入口，能完成就不重复调用其他控制器。

用户提到应用并要求操作，已授权本任务所需的查看、截图、控件输入与操作及必要启动，不另问“是否允许控制”。为任务新开的本聊天窗口，其启动和常规使用无需逐次审批；允许任务内生成、保存新产物，以及安全关闭不含用户未保存内容的自有窗口。授权仍限于任务；不因新窗口自动获得任务外发送、付费、修改/删除既有资料或丢弃未保存工作的许可。已明确授权的具体操作直接执行；OS/UAC、宿主强制权限仍按真实要求处理。

用户明确要求安装、更新或修复软件、插件或配套组件，且本次指令或适用的用户 AGENTS.md 已授权代接受标准软件许可/EULA 时，在该任务范围内可直接操作安装器的许可页、继续必要的依赖或驱动安装及申请权限，无需重复业务确认。遵守现有窗口归属、租约、后台控件和回执限制；需要管理员窗口时按下文使用单次 `request_elevation=true`。Windows UAC、安全桌面和宿主强制审核仍按实际要求执行，不通过其他工具、参数或伪造批准绕过。必要时明确告知用户须亲自完成的步骤。

当前 MCP 工具未暴露时，先检查实际已安装且启用的插件入口，按[同一插件入口回退](references/installed-entry.md)使用同一实现。未安装/无可用入口时正常用已有能力继续，不自动安装、注册或更新。通用控制仅在具体能力确实不适用、实际失败无法恢复或用户明确选择时考虑；不把“回退”当抢占前台或真实输入的许可。

持久 MCP 连接使用 UTF-8 字节及 LF 分隔消息，支持中文会话名称等非 ASCII 参数。旧版本在 Windows 默认管道码页下发生返回解码错误时，原会话可能已经创建。先核对现有请求或会话状态，保留原回执，避免盲目新建或重复执行。

## 每个聊天独立使用

1. 首次先 `health`。`prepare_session` → `new_session` 得到本聊天独有的 session_id/key，保留在当前任务上下文；不读其他聊天凭据，不从全局“最近会话”接管。使用持续 stdio MCP，ticket 只能由生成它的进程使用。`prepare_session` 失败可读取脱敏诊断 `error`、`stage`、`ticket_outcome` 和 `check_state_access`（含义参见 [README](../../README.md)）。旧版 0.2.3 直接 Engine 调用可能报 `sqlite3.OperationalError: attempt to write a readonly database`。`automatic_retry=false`，`unknown`、`created` 或没有回执时停止重发。确认 `not_created` 后，若任务已经获授权且宿主允许，可以请求实际 broker 持久状态目录必要的最小访问权限，或经正常审批在原 Windows 用户上下文运行同一已验证入口。保持共享 broker 和租约。`new_session` 的 `DPAPI_UNAVAILABLE` 需要独立核实失败事务已回滚、未创建 session/窗口，再考虑经宿主批准的新独立会话，禁止跨进程使用旧票据。详细恢复路径见[受限环境](references/installed-entry.md#受限环境和恢复)。
2. **默认 `mode=shared`**：新开普通桌面窗口，显示在当前任务栏，不请求激活、不置顶，将新进程自己的窗口降到其他窗口后面。不设置永久 NOACTIVATE，不改变用户正常点击激活。任务栏可能按应用合并图标；工具窗口/无主界面/启动器未产生普通窗口时如实报告，不能把 `taskbar_eligible` 当作已亲眼看到图标。
3. 仅用户明确选择隔离桌面时用 `mode=private`。这类窗口不在当前任务栏中；不能为扩大可控范围静默改为 private。不是 VM、独立账户或文件隔离，现有窗口不能搬过去。无桌面切换工具。
4. `launch_app` 启动用户任务所需的已安装本地 exe；必要启动已包含在任务授权内，不要求用户再说一次“打开”。已运行应用先附加明确目标；只有查证应用支持独立实例及其启动参数时才用 `independent_instance=true`，不能猜参数或任由单实例转发到用户窗口。成功后 `list_windows` 核对实际进程、窗口、任务栏资格和启动观察。
5. `list_windows` 选择任务目标 → `claim_window` 得到独占租约。多个聊天/服务器进程共享同一当前用户 broker，窗口及其所有者对话框组只能一个聊天占有。不抢别的聊天窗口，不修改全局当前窗口。
6. `inspect_window` 取得短期 snapshot_id/element_id，只用返回的 `patterns` 操作。shared 下普通 Edit/RichEdit/WinForms Edit 与标准按钮支持后台消息；**UIA provider 可能自行聚焦，shared 下其纯 UIA 写入会被技术性拒绝**，`provider_patterns` 仅说明上游能力，不代表可写。用专用应用接口完成，必要时说明兼容性限制；不偷偷改模式。
7. 写入用稳定 request_id。重复同一请求读取原回执，不换 ID 重发 unknown。已出现干扰、超时或结果不明时停止该窗口的写入，核对回执/控件/文件；不能用重复点击尝试“修好”。completed 仅表示 provider 返回，仍需读回真实业务效果。不得自动换成真实鼠标、键盘、剪贴板、SetFocus 或抢前台。
8. 检查一旦出现 `stopped`、`possible_interference` 或 `desktop_changed`，停止该窗口操作并释放租约，不自动重新认领。只对仍可操作的自有窗口调用 `screenshot`，用本地看图能力实际查看。若中心单色或返回 `uniform_or_unavailable_do_not_claim_visual_verification`，不能依据截图回执判断页面状态。空白、不支持、最小化截图如实说明，不恢复或激活窗口来截图。
9. 结束时保留用户文件；只有任务明确允许关闭时 `close_window`，随后核对窗口/保存对话框，不能强杀或丢弃未保存内容。`release_window` 不关软件，`close_session` 不终止进程或删除产物。释放 private 会话前必须处理其剩余窗口，必要时沿用本聊天凭据恢复会话。

## 独立的后台 Edge 或 Chrome

普通网页优先用隔离浏览器。确需 Windows 任务栏窗口时，在持续 stdio MCP 的 `shared` 会话用 `launch_app` 指定实际安装的标准浏览器路径以及 `browser_url`。仅用 HTTP(S) 地址，不带凭据、其他启动参数或工作目录。使用本机 Node.js 20+ 和同一工具库隔离浏览器的固定离线依赖。窗口为独立临时配置，不继承个人登录。单次 CLI 请求不能维持此连接。

确认 `page_ready` 和干扰标志，用返回的进程号与 `list_windows` 中的标题、程序和窗口逐一核对，再 `claim_window`。在 `inspect_window` 的 `auto` 或 `browser` 模式下，只对最新快照中明确允许 `invoke` 的页面元素执行 `control`。未知结果查原回执和页面，不换请求重试。页面变化后重新检查。标题变化时先核对原操作结果，确认仍是本会话同一进程再认领。前台、最小化、其他聊天或非本 MCP 创建的浏览器不能使用此写入路径。共享 UIA 保护不变。

受管网页的 `screenshot` 仅返回网页视口，不含浏览器工具栏、扩展弹窗或系统对话框。实际查看图片。任务完成后保存结果，明确关窗并读回，再释放租约、结束会话。关闭 stdio 服务会结束临时浏览器，不能用于保留未保存的页面工作。参数和限制见 [README](../../README.md)。

## 自有 Python/Tk 程序的 shared 接入

适用于已获授权修改的自有应用、新进程、Windows 主线程、Tk 8.6 单根窗。在核对实际安装版本和包根目录后，让应用显式 `from cowork.tk_host import BackgroundTk` 并将唯一的 Tk 根窗构造为 `root = BackgroundTk()`，正常构建初始控件并调用 `root.mainloop()`。有 `root_factory` 参数的 Codex Toolbox 管理器可显式 `launch(..., root_factory=BackgroundTk)`。按普通 `launch_app` 启动已接入的应用、读回实际窗口及任务栏观察；[可运行脚本和参数见接入说明](../../README.md)。不猜插件缓存路径，不全局替换第三方应用 Tk 构造器。额外 Toplevel、弹出对话框、多根窗、动态几何和主动激活等尚未兼容验收，shared 纯 UIA 写入的保护仍适用。

已知 raw Tk 即使先 withdraw，首次创建顶层窗口时也可能影响前台。shared 对已识别的直接 raw Tk 根窗入口仍返回 `rejected / SHARED_TK_STARTUP_UNSAFE`，进程没有启动。无法合作接入时用专用接口或无界面检查，不改参数绕过拒绝、不静默切换 private。已知不安全的入口不能因为预检未命中就试启动。

## 超时后的状态核实

`unknown` 不证明没有执行。先停止该窗口写入，只读核对原回执和实际应用状态；保留原回执，不将页面前进自动改记为 RPC `completed`，不重发原动作。单独记录观察到的业务状态、时点和不确定的归因。

`input_activity_observed=true` 时的光标变化不能单独归因于控制器，也不表示缺少用户批准。结合 `possible_interference`、桌面、前台保护和业务读回判断，不把用户全程停用鼠标键盘作为默认条件。明确的干扰、桌面变化和 `USER_ACTIVE_WINDOW` 等拒绝仍须停止，不能消除保护或抢回焦点。

只有两次新快照都表明旧步骤特征已消失、新步骤的独立特征稳定出现，且进程与创建时间、窗口组、账号、权限、关键选项、前台保护均核实，没有安装已启动或冲突弹窗，才可对最新快照中本已获授权的**不同后续业务步骤**发一次新请求。例如许可页已消失、选项页与 Install 按钮稳定出现，并实际核实不会替换要保留的组件。仅标题变化不够；不能修改名字、locator、请求 ID、会话或提升参数来绕过原动作的未知保护。新步骤也返回 unknown 时，再次停止并独立读回，绝不重发该步骤。无法核实就保持停止。

## 管理员窗口

普通读取若不能确认管理员窗口的复选状态，可以在已授权任务内调用 `inspect_window(backend="native", request_elevation=true)`，按正常 UAC 做一次只读核对。提权结果的 `inspection_scope=same_process_native_buttons_only` 仅表示同一目标进程的原生按钮和复选框，包含禁用的复选框，不是完整控件树；不读取高权限 Edit，不写文件。读取错误、缺失或 `indeterminate` 不能当作未勾选。读取无有效结果时保留错误并核对现有请求，不自动 fallback 或反复申请提权；读取许可也不替代任何后续写操作的授权。

检查 `list_windows` 或 `inspect_window` 返回的 `access`。同一用户、同一会话的高完整性目标若需要提升，可以为任务内已授权的 shared 原生标准控件写入或关闭操作显式传 `request_elevation=true`。Windows 正常 UAC 可能要求用户手动完成系统授权。无需再增加插件确认。提升仅限该次动作，保持已有租约、快照、控件校验和前台保护。先前为 `ELEVATION_REQUIRED / rejected` 且确认没有派发时，实际提升操作可用新的稳定 request_id；先前 unknown 仍不可重发，包括更换 ID 或加提升参数。UAC 取消或超时根据真实回执判断，不能代替用户操作安全桌面。

仅原生合适控件的 set_value/invoke/toggle 与 close_window 支持单次提升。截图仍用普通辅助程序，shared 纯 UIA 写入仍有原有技术限制。系统、受保护进程、不同用户或会话及身份不可验证的目标会被拒绝。任何潜在部分执行先读回，返回 Win32 实际错误码时用它诊断，不将错误 5 一律称为超时。

## 能力边界

当前前台窗口组的 shared 写入会被拒绝，避免和用户同时编辑同一窗口。`USER_ACTIVE_WINDOW`、`SHARED_UIA_WRITE_UNSAFE`、租约忙及 unknown 都是技术/并发限制，不表示缺少人工批准；不反复请用户批准同一任务，也不靠批准绕过。优先可用专用接口或本聊天兼容的后台窗口，没有办法则说明限制。普通应用仍可能自行激活、打开对话框或改变全局状态；任何观察到的干扰都要停止，不“把焦点抢回来”。后台 UIA 查询也不能保证所有第三方 provider 完全无副作用；已知不兼容路径不要重试。管理员应用的原生消息兼容性具有应用差异。UAC、登录安全桌面、自绘画布、GPU/最小化截图、单实例程序和任意复杂 UI 尚未全面验收。报告真实覆盖范围，不承诺控制所有 Windows 软件。

原包及适配检查见 [审查](../../IMPORT_REVIEW.md)，来源见 [NOTICE](../../NOTICE.md)。实际使用故障按全局规则调用可用的问题反馈插件，脱敏后写入所有者 Gogs Issue；没有反馈插件时保留证据并说明，不向第三方发帖。
