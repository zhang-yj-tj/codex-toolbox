# windows-cowork 0.3.0 审查记录

复查 `mcp.json`、`main.py` 共 17 个工具、App Paths、Engine、State、后台助手、原生窗口权限和浏览器分支。沿用所有者已决定的任务内启动、后台窗口控制及自动等待，Skill 允许隐式使用。新增和取消的人工审批均为 0，未决为 0。

| 检查项 | 本次处理 |
| --- | --- |
| WC-CONSENT-01 / WC-SCOPE-01 | 已授权任务的必要启动、后台显示调整与控件调用沿用任务授权。保留对象、操作和数据范围。 |
| WC-INPUT-01 / WC-DESKTOP-01 | 默认 shared，保留前台组、桌面和干扰保护。仅请求非激活最小化、非激活显示和后台降序。禁用、置顶及从属窗口限制属于能力边界。 |
| WC-DATA-01 / WC-ENTRY-01 | 增加注册项只读查询、精确唯一名称解析和 window_state 稳定回执。保留原启动预检、共享数据库、窗口组互斥及 unknown 禁重放。限时等待在事务外执行，只续接租约认领。 |
| WC-OS-01 | 沿用同用户、会话、完整性、DPAPI 和宿主审批。窗口状态操作使用普通权限，原有 UAC 单动作范围保持。 |

仓库根 `AGENTS.md` 的静默启动、用户前台保护、真实验收和发布检查继续适用。分发模板 `docs/templates/AGENTS.md` 同步应用启动、优先专用接口和代码、后台窗口管理、冲突等待及自动续接规则。本次包审查未改本机设置。

## 0.2.6 历史审查

## 独立浏览器页面操作与截图（#50、#47）

依据所有者要求，浏览器页面由控制器自行点击，原有共享窗口保护继续生效。复查 `mcp.json` 入口、`main.py` 的工具参数、Engine、State、Backend、`chromium.py` 和 `browser.cjs`。沿用原有 15 项 MCP 工具。增加可选的临时 Edge/Chrome 页面界面，仅对同一持续 stdio 会话创建、持有并已认领的窗口开放。使用本机 Node.js 20+ 和相邻隔离浏览器包内核对过 SHA-256 的 Playwright Core 1.66.0 归档。保留浏览器沙箱，不监听调试端口，不接受自定义脚本、现有配置、额外浏览器参数或外部调试地址。其他功能不依赖此入口。

| 检查项 | 本次处理 |
| --- | --- |
| WC-CONSENT-01 / WC-SCOPE-01 | 保留任务授权、操作对象及数据边界。仅限独立任务窗口，不扩展为个人浏览器、凭据、系统对话框或新网站的授权。 |
| WC-INPUT-01 / WC-DESKTOP-01 | 保留 shared 默认、前台保护、窗口组租约和纯 UIA 写入限制。浏览器单独以后台方式创建窗口，核对真实进程和窗口组后导航。保留 private 仅由用户明确选择的要求。 |
| WC-DATA-01 / WC-ENTRY-01 | 在共享 broker 新增窗口组归属记录。保留稳定请求和未知结果不重放。只向页面传入已登记元素的操作，不在回执中保存导航地址或链接目标。页面截图限本会话输出目录。 |
| WC-OS-01 | 保留同用户检查、DPAPI、ACL、UAC 和宿主审批。页面控件不使用提升路径，也不发送全局键鼠输入。 |

新增、移除和未决人工断点均为 0。运行 Skill 继续允许自动调用。已复查仓库根 `AGENTS.md`，现有静默启动、实际验收和数据隔离要求适用。已更新分发模板 `docs/templates/AGENTS.md` 中独立浏览器任务窗口的调用条件和限制，未因此应用到本机指令。

使用本机真实 Edge 和 Chrome，分别通过持续 stdio MCP 和隔离测试目录中的 Engine 验收。旧快照、标签未变但目标已改的链接与表单、同名替换控件、另一会话的认领均被拒绝。有效按钮的重复请求返回原回执，页面与本机服务均只观察到一次点击。实际查看网页视口截图，并读取窗口关闭状态。未将临时浏览器的验收推断到日常个人窗口或工具栏。

## 只读检查和截图

读取 UIA 的依赖会在导入时更改进程 DPI 感知模式。同一台电脑上，普通坐标在导入前后变化，固定线程缩放后的两次读数一致。观察线程现在显式使用相同的缩放模式并在结束时还原。读取失败、可能干扰或桌面变化时，停止向窗口发出后续操作。旧租约仍能释放。没有使用真实键鼠、切换桌面或恢复用户窗口。

原 Edge 故障截图在编译后的真实辅助程序中测得整图两色、中心单色，修复后明确提示无法验证。正常扩展截图和独立登录窗截图可读。该判定保守处理纯色窗口，无法保证所有 GPU 窗口都能采集。

## 深层目录中的辅助程序

Windows PowerShell 的 Add-Type 在较长的输出路径下无法创建临时文件。改为先在独立临时目录编译，再在原有构建锁内写入并核对完整摘要。较长目录只缩短缓存目录名，启动前为 .NET 附加的配置文件名留出空间。四种临时路径和运行目录组合均已编译、复用并运行成功。原共享控制器租约下的后台登录窗已实际启动并完成只读检查与截图。

此次长路径和 DPI 修复沿用既有权限、凭据和人工断点。未发布或正式安装。

# windows-cowork 0.2.5 受限执行恢复指引（#32）复核

## 本批最终验收补充

完整仓库回归 778 项，770 通过、8 项按环境条件跳过，零失败、零错误。 本批另在真实已安装 0.2.4、同默认共享 broker 复验新版诊断：普通受限用户仅一次 prepare 返回 BROKER_READ_ONLY/ticket_write/not_created/automatic_retry=false；经宿主正规审批，在原 Windows 用户的同一已核验入口、新独立进程创建并关闭自有 shared 会话，关闭后 lease/operation 均 0，无窗口或输入、未终止应用。该对照不表示受限用户权限已恢复，不改变 ACL、账号、加密或共享锁域。0.2.5 仅补齐恢复文档和版本，原生新版安装及读回在发布后单独核验。分发模板同步通用的分阶段诊断与正规宿主恢复原则，不把用户授权等同于宿主已批准；本机全局 AGENTS.md 未应用。

最新真实补充记录使用已安装的 0.2.3，在 workspace-write 执行上下文中 `health` 成功，直接 `Engine.prepare_session()` 报 `sqlite3.OperationalError: attempt to write a readonly database`。该次没有取得票据。经宿主正规权限审批，原 Windows 用户在同一已安装 Engine 中完成共享会话及任务内后台验收。另一次恢复 broker 目录访问后 `new_session` 在 DPAPI 保护阶段失败，独立只读核实未创建 session/窗口，随后由宿主批准在原交互身份的新独立会话完成后台测试。历史 0.2.4 的实际诊断复验证据见下节。尚未追溯生产状态库最初的具体 ACL，也未认定 DPAPI 在所有受限环境可用。

最终复查 `plugin.json`、`mcp.json`、`main.py` → `dispatch` → `Engine.prepare_session/new_session` → `State.ticket/create/db/protect`，以及 control-windows Skill、同一已安装入口参考文档和 README。此次只更新文档和版本元数据，区分新版结构化票据错误、旧版只读异常及后阶段 DPAPI 问题。注明最小必要持久目录访问、宿主正常单次审批及原 Windows 用户上下文中的同一入口是可支持的恢复条件。确保原 broker、共享锁域与跨聊天会话所有权，不复制生产状态，不自行提权、不改 ACL、HOME 或凭据保护。

| ID | 最终处理及明确决定依据 |
|---|---|
| WC-CONSENT-01 / WC-SCOPE-01 | 保留，任务已有授权不等于宿主已批准。依据既有具体任务授权、真实外部机制以及 #32 建议中最小必要正规审批要求。 |
| WC-INPUT-01 / WC-DESKTOP-01 | 保留 shared 默认、后台任务栏窗口、窗口租约与前台约束。恢复指引仅涉及实际会话创建前的执行条件。 |
| WC-DATA-01 / WC-ENTRY-01 | 修改文档，保留原事务、会话票据与回执规则。只有已确认 not_created 才能重复准备；unknown、created 或丢失回执不得盲目重发。DPAPI 失败需独立证据确认回滚且无 session/窗口，原上下文获准后方可新建独立会话；原票据不可跨进程。依据 #32 原实际回执与既有未知结果不重试决定。 |
| WC-OS-01 | 保留 OS、DPAPI、Windows ACL/UAC、宿主沙箱和正常审批，文档恢复仅指批准后的原用户同入口。未增加自动提权或绕过。 |

新增、删除及未决包内人工审批均为 0。运行 Skill 继续 `allow_implicit_invocation=true`。仓库根 `AGENTS.md` 已复核，既有静默、脱敏、宿主权限、临时测试 home 与验证规则覆盖本次文档维护，无须追加开发规则。分发模板 `docs/templates/AGENTS.md` 已复核，建议在桌面入口与技术限制说明中补充共享 broker 的必要访问、DPAPI 分阶段与正规原用户恢复路径，调用权限及系统边界不变，模板由本批整合统一更新。

本版未改变运行代码（除版本），因此没有执行新的用户窗口或旧失败事务重放。文档已对照真实历史补充、当前 SQLite/DPAPI 事务实现及原有 0.2.4 合成专项证据检查。未改动生产状态、账号、ACL 或安装。0.2.5 原生加载及同一真实执行边界的验收结果需另行记录。

# windows-cowork 0.2.4 会话票据错误诊断（#32）复核

本轮冻结运行代码的完整回归 664 项：658 通过、6 环境条件跳过、0 失败、0 错误。仅在测试结束后补充本段与验证 JSON，再重锁目录并校验实际 Git 归档；未改运行代码和测试。原场景实测、安装状态与未验收范围仍以上述记录为准。


所有者要求修复实际受限环境中 `prepare_session` 只有通用 INTERNAL_ERROR 的诊断问题。最终复查 `plugin.json`、`mcp.json` → `main.py --stdio`/`--request-stdin` → `dispatch` → `Engine.prepare_session` → `State.ticket`/`db` SQLite 初始化、事务和回执；并复查已安装同实现入口、control-windows Skill 及后台动作保护。改动沿用原数据库结构、超时、事务、票据生成和 owner 绑定，给票据准备阶段的 SQLite/文件系统例外提供白名单类别及数字码，标记实际阶段、票据是否提交、访问条件检查提示和禁止自动重试。错误文本不含路径、SQL 或票据。未增加工具、依赖、配置、更改状态库位置或权限。运行 Skill 保持 `allow_implicit_invocation=true`。

| ID | 最终处理与明确决定依据 |
|---|---|
| WC-CONSENT-01 / WC-SCOPE-01 | 保留原有任务内授权、必要启动、对象及租约要求；依据所有者既有明确授权和本次诊断修复要求，无新增人工确认。 |
| WC-INPUT-01 / WC-DESKTOP-01 | 保留不抢前台、真实输入禁令、shared 默认、private 仅明确选择、后台控件和应用兼容性保护。诊断路径在启动窗口前执行。 |
| WC-DATA-01 / WC-ENTRY-01 | 修改后保留同一 broker、会话所有权与不重试 unknown 回执。根据所有者明确的未知结果不得重复提交约定，票据准备单次写入，提交或回滚结果不明时返回 unknown 并停重发。 |
| WC-OS-01 | 保留 Windows ACL、UAC、宿主沙箱/审核及原有有限提升路径。访问条件提示不触发提权、改变 ACL 或更换账号。 |

新增、删除及未决包内人工审批均为 0。最终包、Skill 自动调用策略与既有决定一致。本次源代码冻结验收未安装或修改本机插件。真实受限 Node 执行条件下，已安装 0.2.3 原入口用独立合成只读数据库复现 generic INTERNAL_ERROR，候选 0.2.4 同入口返回 `READ_ONLY / ticket_write / not_created` 且无票据。独立正常数据库单次返回票据，读回 1 张。实际 Windows SQLite 只读、初始化失败、锁占用及正常写入均经过独立测试；注入异常覆盖提交回执未知、回滚未知、关闭异常已提交。票据计数读回和 11 项新增专项通过见 `VALIDATION.json`。原历史生产数据库的具体错误未能追溯，本次诊断验收未改变其状态；受限环境内既有 DPAPI 测试也在旧版入口失败，完整仓库测试需有相应正常账户上下文。

| AGENTS.md 同步审查 | 结论与依据 |
|---|---|
| 仓库根 `AGENTS.md` | 共用控制器无需专属修改。既有静默进程、UTF-8 stdio、脱敏、公有仓库与临时测试 home 开发要求覆盖本次修改，未改变安装或依赖。 |
| `docs/templates/AGENTS.md` | 共用控制器无需专属修改。既有技术拒绝、未知回执不重发、保护权限边界、默认 shared 及跨聊天租约规则与本次诊断字段一致，调用条件和授权无变化。 |

# windows-cowork 0.2.3 MCP stdio UTF-8（#30）复核

所有者明确要求修复打开的问题并在原场景复验通过后关闭。复查 `plugin.json`、`mcp.json` → `main.py --stdio` → Engine/State 的会话创建及读回、control-windows Skill 与同实现安装入口、原有会话和窗口租约、后台控件、UAC 和 unknown 回执。原 stdio 入口按默认文本码页读写 JSON-RPC，在 Windows 非 UTF-8 环境会使中文输入或输出损坏。新入口使用二进制 stdin/stdout、显式 UTF-8 编解码及 LF 分帧，解析错误返回 JSON-RPC 错误并允许后续独立请求继续。未新增依赖、服务或控件能力。版本 0.2.3，运行 Skill 保持 `allow_implicit_invocation=true`。

| ID | 最终处理及明确决定依据 |
|---|---|
| WC-CONSENT-01 / WC-SCOPE-01 | 原有任务内授权、必要启动、具体对象和租约事实输入保留；本次编码修复无需新增批准，依据所有者既有任务授权及本次修复要求。 |
| WC-INPUT-01 / WC-DESKTOP-01 | 保留 shared 默认、普通任务栏入口和前台保护。编码修复与桌面选择、后台控件及真实输入无关。 |
| WC-DATA-01 / WC-ENTRY-01 | 修改后保留实际入口、原会话和操作回执的既有规则。旧版返回中文解码错误后先核对原状态，避免重复创建或操作。依据本次原场景故障和既有 unknown 不重发的明确决定。 |
| WC-OS-01 | 保留既有管理员窗口受限单次正常 UAC、Windows ACL、安全桌面与宿主审核机制；编码处理无需提升，也未放宽原权限范围。 |

新增、删除及未决包内人工审批均为 0。所有权、任务范围、OS 及宿主外部权限要求继续适用。Windows 非 UTF-8 码页下的 stdio 定向回归共 15 项通过。全仓库测试及最终部署后实际入口的原问题复验结果见 `VALIDATION.json` 的 0.2.3 条目；当前条目记录冻结源码验收，本机入口在发布后单独核验。

| AGENTS.md 同步审查 | 结论与依据 |
|---|---|
| 仓库根 `AGENTS.md` | 需修改，新增 MCP stdio 二进制 UTF-8/LF 和非 ASCII 真实入口验证通用开发规则，覆盖 Windows 管道默认码页问题。 |
| `docs/templates/AGENTS.md` | 共用控制器无需专属修改。既有受支持安装入口、授权、会话、前台及回执规则已覆盖本次内部编码修复；本批浏览器共享扩展兼容性条款已单独修订。 |

# windows-cowork 0.2.2：合作式 Tk 截图后事件循环唤醒（#24）

本次按真实问题修复需求，复核 `plugin.json`、control-windows Skill、原有 `main.py` MCP/schema → engine/backend/NativeWorker 的窗口启动、租约、截图与关闭，以及 `cowork/tk_host.py` 合作式宿主及独立测试。实际修改仅在合作式 Tk 原生外框建立一个 100 毫秒的原生窗口定时器，窗口过程处理自身固定 ID 的 WM_TIMER 时直接返回。创建失败在显示前回收隐藏外框；销毁先取消定时器，仍尝试回收外框与类并如实报告失败。Win32 UINT_PTR 使用指针宽度类型。保留原有应用入口、公开签名及 GUI 队列。

| ID | 最终处理与明确依据 |
|---|---|
| WC-INPUT-01 / WC-DESKTOP-01 | 保留自有 Tk 8.6 合作式应用、shared 默认和任务栏窗口约定。保留真实前台、光标、输入、桌面观察、raw Tk 启动检查、用户活动窗口与不安全的 shared UIA 写入保护。新增原生唤醒属于宿主内部技术修复，工作线程和截图沿用既有协议。 |
| WC-CONSENT-01 / WC-SCOPE-01 | 保留目标与任务内授权的实际边界、新进程单根自有 Tk 8.6 合作式接入，已授权操作无需例行确认。 |
| WC-DATA-01 / WC-ENTRY-01 | 保留本聊天目标权限、窗口租约、请求幂等、unknown 后的读回及操作保护。 |
| WC-OS-01 | 管理员窗口单次原生提升、系统 UAC 和授权的标准安装许可流程保留。新定时器不涉及提升。 |

新增包内人工断点 0，删除 0，未决 0，自动选择保留。新机制既不调用 Tk 业务函数，也不投递任意跨进程消息、输入或激活请求。定时器只关联显式合作宿主本身创建的外框。

| AGENTS.md 同步审查 | 结论与依据 |
|---|---|
| 仓库根 `AGENTS.md` | 本批需更改的逐次双文件审查开发规范已更新；本次内部稳定性修复不需要额外开发规则。 |
| `docs/templates/AGENTS.md` | 本批管理器、导入器及音视频分工的描述已同步。共用控制器的能力、触发、授权、依赖、任务栏与后台接入约定在此修复中保持原有语义，无需追加专属模板条款。 |

原场景证据：三次隔离的合作 Tk 夹具后台截图后停顿，第三次 Python 堆栈停在 Tk mainloop。单次只向该自有夹具外框投递 WM_NULL，心跳停滞约 1.203 秒后恢复，同一夹具后续 probe 成功。Tcl 8.6.15 的 Win notifier 从 PeekMessage 到 GetMessage 的等待路径与这一现象一致，精确 C 调用栈仍未获取。16 项不启动窗口的定向测试通过（包括 12 项宿主专项、4 项 raw Tk 入口检查，6 项新增定时器覆盖）。当前真实应用入口、原生安装和当前用户全局指令未通过这些测试写入，最终新宿主真实 GUI 验证状态见 VALIDATION.json。

补丁原场景已实测：无桥及合成已核验桥两种场景，实际管理器页签分别为两页/三页；11 次后台截图及其中 6 次连续截图后的探测均完成，合成 AGENTS.md 编辑、显式应用、原 CRLF 字节备份与读回通过。没有测试唤醒线程、WM_NULL 或宿主消息 monkeypatch，使用生产定时器。365 次外部采样未观测前台、光标、输入和桌面变化；窗口及进程全部正常退出。定时器释放以销毁和进程退出间接验证，未枚举内核定时器，也不保证任意第三方程序完全无干扰。早期失败、诊断及其脚本确认缺陷保留，不将它们改记为通过。

# windows-cowork 0.2.1：管理员目标单次运行提升复审（#22）

本次任务为修复高完整性窗口的后台控制失败。继续沿用所有者的任务内控件授权、不抢前台、不进行真实输入、不绕过 Windows/宿主权限的决定。原问题中普通 worker 和目标的完整性确实分别为 medium/high；消息无 last-error 的历史 unknown 不足以判定真实派发状态，保留原保护。

重新检查 plugin.json、mcp.json、main.py 15 个工具的参数、control-windows Skill 和 installed-entry、Engine/State → Backend → NativeWorker.cs / Elevation.cs、固定 helper 的编译和内容摘要以及新测试。原有 control/close_window 与 inspect_window 增加可选 request_elevation 字段。提权读取只允许已有 shared 租约和 native 后端、同一目标进程的标准按钮/复选框；逐项核 root-owner、父/子 PID、目标存活及剩余时限，不读高权限 Edit，不接受输出路径、UIA 或其他新操作。逻辑 intent 的内容及旧控件 locator 保持一致。没有新增任意执行、真实输入、提升文件写入、启动应用、持久管理员服务或额外依赖。

| ID | 状态及适用依据 |
|---|---|
| WC-CONSENT-01 / WC-SCOPE-01 | 原有决定保留。任务内的受权 shared 原生动作或关闭可显式使用单次提升参数，不增加例行插件批准。目标、会话、租约、控件和请求身份均重新核实。|
| WC-OS-01 | 修改后保留外部强制机制。原生高完整性目标需使用 Windows 正常 ShellExecuteEx runas，UAC、OS 权限及宿主审批仍有效。UAC 取消明确记录，未获得操作结果时仍保留 unknown。没有凭据处理、策略修改、安全桌面自动输入或常驻管理员组件。此决定沿用所有者既有 OS/UAC 边界。|
| WC-INPUT-01 / WC-DESKTOP-01 | 保留不抢前台、真实输入和 shared 默认的规则。提升后的原生请求也要核验 Default/交互桌面、已拥有窗口和前台，私有桌面不会被自动采用。|
| WC-DATA-01 / WC-ENTRY-01 | 保留既有任务外数据边界、会话入口和租约机制。提升通道仅传一次允许的原生动作或关闭；无任意文件输出路径。原 unknown intent 和回执仍阻止重复写入。|

WC-CONSENT-01 / WC-OS-01 补充决定：所有者已在持续任务授权（用户 AGENTS.md 的安装许可与必要权限条款）中明确允许模型在指定安装、更新或修复范围代接受标准软件许可/EULA，继续必要依赖、驱动安装及权限申请。运行 Skill 和 README 已据此说明可在合适的原生安装器窗口使用本次受限提升入口。既有租约、窗口与控件校验及 UAC/安全桌面/宿主强制审核仍有效；实际没有完成的系统批准按真实回执报告。此项仅澄清任务授权，未改动提升实现；适用依据来自市场所有者的明确决定，其他用户按其实际授权。

插件自身人工审批新增 0、删除 0、未决 0。保留 Windows 的正常 UAC 外部机制。隐式调用策略继续为 true。

补充复核：原生复选状态区分消息成功且返回 0、选中、三态、访问拒绝和超时；UIA TogglePattern.CurrentToggleState 只作为独立只读补充，不改变原生写节点。低权限真实安装器返回错误 5 和空 UIA 状态时没有推断为未选，也没有发送 Install。随后通过受限单次正常 UAC 只读确认该选项 unchecked/false，再执行独立 Install，原先 I Agree 的 unknown 回执未改写或重发。读取传输失败不标记业务变更、不返回可用快照，不自动再次提权或换后端。回执未知后仅允许独立核实稳定的新业务状态并继续已授权的不同步骤；标题变化、换 ID 或参数均不是放行依据。Windows 定向 42 项通过；实际安装器最终完成及采集结果见本轮问题验收记录。

静态与定向实际验证包含编译两份固定 C# 源、文件锁拒写及摘要匹配、真实本机 70 KiB 双向异步管道交换/PID 读取、Token protection 状态、四类消息错误及部分执行处理、幂等及旧 unknown、超时未 kill/重试、入口参数范围。独立原生管理员夹具真实测试完成。普通 RID8192 worker 预检返回 rejected/ELEVATION_REQUIRED、mutation_may_have_run=false，真实计数为 0。显式单次正常 runas 后 RID12288 worker 对同用户、同会话的原生窗口执行 invoke，业务计数从 0 变为 1，相同请求和 operation_status 回执一致，读取后仍为 1。业务操作前后测得桌面、前台、光标无变化，输入活动存在。该测试未操作真实安装器；提升后的 set_value、toggle、close 未做真实高窗验收，UAC 取消和超时仅覆盖代码分类与模拟超时逻辑。

# windows-cowork 0.2.0 · Issue #13 合作式 Tk 窗口

本轮检查范围为最终 plugin.json / mcp.json → main.py → Engine.launch_app → perform → tk_preflight.check_shared_tk，以及新的应用显式入口 cowork/tk_host.py（BackgroundTk → 本应用主线程的自建 Win32 frame / WS_CHILD container → Tk 8.6 的 `-use` 嵌入协议 → 首次布局、显示、应用 WM_DELETE_WINDOW 与资源清理）。运行 Skill、README 和 VALIDATION.json 同步更新。原有 Windows-MCP、comtypes 依赖及许可未改变。未引入新工具、后台服务、全局钩子、控制外部 HWND 或配置修改。原包未覆盖项及上游检查边界沿用 0.1.1，Skill 保持 allow_implicit_invocation=true。

| ID | 最终处理和所有者决定依据 |
|---|---|
| WC-INPUT-01 | 修改后保留。所有者要求实际修复 shared Tk 干扰问题并授权测试。针对已授权修改的自有 Tk 8.6 应用提供显式合作式根窗入口，保留 raw Tk 拒绝、shared UIA 写入限制、活动窗口保护与 unknown 不重放逻辑；不使用抢前台或真实输入。|
| WC-DESKTOP-01 | 保留。所有者已明确 shared 默认及实际任务栏入口，private 仅明确选择；嵌入根窗在当前输入桌面中创建自有普通窗口，不迁移既有窗口。|
| WC-CONSENT-01 / WC-SCOPE-01 | 保留。任务内操作已有授权，自有合作式应用按原 launch_app 使用，不增加例行人工确认；目标、启动参数、独立实例与聊天租约仍按既有规则核对。|
| WC-DATA-01 | 保留。所有者确认的业务、既有资料及关闭权限范围继续适用。原生 WM_CLOSE 只触发应用现有 WM_DELETE_WINDOW，应用可拒绝关闭或自行提示。|
| WC-OS-01 / WC-ENTRY-01 | 保留。OS/宿主限制、已核验安装入口及同一 broker 的会话/租约继续生效。没有新的凭据、账号、不受控脚本注入或服务端审批。|

新增、删除及未决人工审批均为 0。应用显式接入是技术兼容条件，原始 Tk 仍技术拒绝，无审批绕过。未改真实安装、市场缓存或配置。

## 实际复验与限制

- [Tk 8.6.15 UpdateWrapper](https://github.com/tcltk/tk/blob/core-8-6-15/win/tkWinWm.c#L2199-L2213) 首次包装期间明确调用 SetActiveWindow。采用 [同线程嵌入协议](https://github.com/tcltk/tk/blob/core-8-6-15/win/tkWinEmbed.c#L264-L321) 让 Tk wrapper 属于自建 WS_CHILD 容器，避开原始顶层激活路径；真实外框只在完成初始布局与资源核对后用非激活方式显示。无外部 HWND 输入参数，附加子窗口需同线程且父关系匹配。
- Python 3.12.10 / Tk 8.6.15 的非输入桌面结构测试通过，初始 620×320、正确嵌入、隐藏普通外框、无激活消息、无活动窗口、正常注销类。
- 实际当前输入桌面，生产 0.2.0 控制器按正常 launch_app 协议启动两份自有管理器夹具，显式使用管理器的 root_factory 扩展，分别模拟反重力插件未安装与已安装。未改管理器默认 GUI 启动行为。每份实测均为 980×680 真实界面（22、32 个非空控件文本），原生任务栏 UIA 唯一身份出现后移除（0→1→0），PrintWindow 返回且截图人工核对内容完整。稳定基线后约 2ms 前台观察分别采样 1253、1273 次，两份前台偏离、NULL 前台、夹具前台、光标、输入时钟、桌面偏离均为 0。launch、screenshot、close 均 completed，无干扰观察；关闭与读回完成。独立 CIM 只读检查两夹具的存活进程数为 0。测试的唯一任务栏身份仅用于观测，不在生产适配器设置。两次旧 raw Tk 拒绝的后端调用均为 0，回执稳定。
- 专项 23 项（含原有 raw guard，用真实 Windows 账户完成 DPAPI 往返）通过；其中新增小型无 GUI 回归覆盖显式根窗、容器身份/线程、构造与显示失败清理、应用自有关闭处理、raw 拦截依然有效。
- 接入只覆盖 Windows / Tk 8.6 新进程主线程的自有单根应用，初始 geometry、title、minsize 与普通控件已验证。Tk 用户 profile 在此入口跳过。额外 Toplevel、多根窗、主动聚焦、菜单、弹窗、完整快捷键、交互后动态窗口几何与任意 Tk 程序未验收。shared 下不能借此开放纯 UIA 写入。未观察到干扰的结论仅适用于两份真实验收样本。

# windows-cowork 0.1.2 · Issue #13 预防性拒绝（历史）

变更范围为 plugin.json / mcp.json → main.py → Engine.launch_app → perform → tk_preflight.check_shared_tk，以及运行 Skill、README、验证记录。版本由 manifest 和 cowork.VERSION 统一。检查只分析有界的直接入口，不执行或导入目标脚本，不输出其源码。未命中时沿用原 backend、NativeWorker、交互观察及 unknown 回执，不改变 private 启动路径。未增加第三方依赖、后台服务、系统钩子或配置变更。原有 vendor 许可、未覆盖项及应用兼容性边界沿用 0.1.1。Skill 保留 allow_implicit_invocation=true。

| ID | 最终处理和依据 |
|---|---|
| WC-INPUT-01 | 修改后保留。按所有者禁止抢前台、真实输入和恢复焦点的要求，对识别出的 shared Tk 根窗启动返回技术拒绝。无需审批，不能用审批绕过。|
| WC-DESKTOP-01 | 保留。用户指定的 shared 默认、任务栏入口及仅明确选择 private 的边界不变，不自动换桌面。|
| WC-CONSENT-01 / WC-SCOPE-01 | 保留。按既有任务内窗口操作授权，不增加人工确认，仍需真实任务目标、启动参数和会话所有权。|
| WC-DATA-01 | 保留。用户既有数据、覆盖、丢弃和外发范围不因本次变更而扩大。|
| WC-OS-01 / WC-ENTRY-01 | 保留。系统权限、宿主限制、原有同一实现入口、会话和租约均不变。|

新增、删除及未决人工审批均为 0。实验适配器未进入分发包，未改真实安装。此次只降低已知入口重演风险，**#13 未通过 shared 无干扰显示验收，保持打开**。

## 证据与边界

- [Tk 8.6.15 官方源码 UpdateWrapper](https://github.com/tcltk/tk/blob/core-8-6-15/win/tkWinWm.c#L2207-L2212) 的首窗分支显式请求激活。在非输入测试桌面，Tk 8.6.15 两种自有夹具都在 withdraw 后的 update_idletasks 期间、窗口仍不可见时出现一次激活和两次焦点请求，早于手工设置 NOACTIVATE。源码与事件顺序吻合，未借此推定每次前台变化的唯一成因。
- 仅实验的自有 UI 线程首帧拦截在非输入桌面下得到可见且非活动的窗口。真实 shared 第一次有输入活动及短暂前台偏离，无法归因。第二次在输入稳定后运行，666 个样本中目标前台 0 次，但空前台 149 次，控制器返回 unknown。无输入时钟、光标或输入桌面变化。停止写入，两次夹具均按 45 秒定时器自行退出。未通过任务栏和截图验收，不再重试。
- 最终包针对原管理器测试脚本使用临时 HOME、真实 DPAPI 和 Engine.launch_app。安全断言禁止到达后端，实际调用数为 0。返回 rejected / SHARED_TK_STARTUP_UNSAFE，同请求和 operation_status 读回一致。专项 17 项通过。检查可能漏掉间接、动态或打包入口，也可能拦截未执行的代码分支，不能代替真实应用验收。

# windows-cowork 0.1.1：桌面任务发现与授权说明复核

本次所有者要求：所指应用的任务内控制不重复审批，新建任务窗口常规使用不重复审批；排查优先选择通用 Chrome/Computer Use 的原因。已实际核对安装配置和包摘要、原生工具清单、持久 stdio 握手、同实现 dispatch 会话流程；安装/启用与当前聊天加载分别报告。未加载本身是正常缺失，不报成包损坏；不把源码入口检查当原生聊天加载成功。

修改入口为 plugin.json、control-windows 的 SKILL/agents/openai.yaml/installed-entry.md、MCP 工具描述、版本常量、README、目录锁。main.py → dispatch → Engine → State/Backend 的操作路径未改变；版本声明统一引用 VERSION。复读目标/快照/幂等/租约、shared UIA 拒绝、前台拒绝及 launch/close 分支；未增删控件能力、进程权限或依赖。上游固定版本、许可及上一版检查边界继续适用。

| ID | 最终状态及处理 | 决定依据与范围 |
|---|---|---|
| WC-CONSENT-01 | 修改后仍无例行人工审批；明确桌面任务内控件操作、必要启动及新任务窗常规使用不重复确认 | 本次明确要求；仅任务内应用控制，不扩大为无关资料处理 |
| WC-SCOPE-01 | 修改 Skill 的“只启动明确要求 exe”为任务所需已安装 exe；必要启动已有任务授权。目标、实例参数、会话与租约仍需真实事实 | 本次已有授权及原有独立窗口要求；缺失目标是输入，不加总批准 |
| WC-DATA-01 | 保留任务外发送、付费、既有文件覆盖/删除与未保存数据边界；具体操作已授权则直接执行 | 既有文件/业务规则与本次全局指令，不因新窗口扩大权限 |
| WC-INPUT-01 | 保留不使用真实输入、不抢前台；技术拒绝与 unknown 不重发，不询问用户以绕过技术限制 | 既有共用电脑约定，当前要求未撤销 |
| WC-DESKTOP-01 | shared 默认及任务栏入口保留；private 只在明确选择时使用 | 既有明确模式决定，本次不改 |
| WC-OS-01 | OS/UAC/宿主强制机制保留；不修改 approval_policy、沙箱或其他插件 | 既有用户授权与执行权限区分规则 |
| WC-ENTRY-01 | 新增同实现受支持入口说明，无人工门；同 broker、同 Engine 创建 ticket/session、当前聊天能力隔离，不能用另设生产 HOME 绕过租约 | 本次要求改进工具选择；沿用原会话隔离/不自动安装约定 |

包内例行人工审批0，新增人工审批0，删除人工审批0，未决ID为空。属于原有授权说明细化，不取消上述明确保留的任务外确认条件或平台认证。allow_implicit_invocation=true。未改本机缓存/登记，不新装插件；全局规则的本机应用单独完成并备份，非插件发布的隐式副作用。

实际验证：已安装0.1.0握手/health/15工具且不创建运行目录；0.1.1同实现分发完成临时 shared ticket→session→status→close，无应用启动或用户窗口控制。当前旧聊天仍未暴露 Windows 工具，无法证明新版模型选择与真实任意应用兼容；Issue #13 的 Tk 激活问题未修复，不因本次说明更新关闭。完整回归结果见 VALIDATION.json 本次条目；旧条目属于历史验收。

# windows-cowork 0.1.0 最终导入审查

所有者明确要求通过 Windows-MCP 等成熟项目改造 Windows 共用控制插件；多聊天并发、任务内不增加审批、不抢实际鼠标键盘/前台；最新修正要求新窗口保留任务栏，因此默认 shared，private 仅明确选择。发布到既有 Gogs main，不安装本机或改 Codex 配置。

## 实际包、入口与依赖

固定 Windows-MCP 0.9.1 commit b4733e65edf49b401cb3dd507e6a8ef1daa4284d，实读 uia/core、controls、patterns、events、cache、desktop服务/输入/协调/审批分支、tree 和包元数据。仅分发 uia 全包及 comtypes 1.4.15 纯Python源码；wheel SHA在UPSTREAM.json，保留 MIT/Apache原始声明、完整许可证。没有运行上游安装器或完整 server。许可为 MIT AND Apache-2.0，不把第三方源码错误声明成原创。

最终入口：plugin.json / mcp.json → main.py JSON-RPC → cowork/engine.py → state.py DPAPI/SQLite窗口租约和幂等状态 → backend.py 有界子进程。原生启动/消息/截图走 NativeWorker.cs；UIA 查询/private 控件写入走 uia_worker.py → 实际 vendored Windows-MCP → comtypes → OS COM。没有其他原版 Desktop/Input/PowerShell/文件/网络工具。所有运行 Skill 允许 implicit invocation；无 hook 或另一个服务器安装器。

## 断点与最终处理

| ID | 上游/原行为 | 最终行为与决定依据 |
|---|---|---|
| WC-CONSENT-01 | Windows-MCP服务层 ControlToolGate、consent窗口和协调overlay | 未引入服务层；白名单facade无例行人工审批，依据所有者“调用不需要审批”。不是用 --no-control 保留物理输入 |
| WC-INPUT-01 | Desktop.click/type/switch_app 与 Control.Click/SendKeys 真实输入/剪贴板/聚焦 | MCP未暴露且facade从不调用；仅语义模式和具体消息。stdlib wrapper不调用真实输入或 SetForegroundWindow |
| WC-DESKTOP-01 | 原设计新窗 private | 按最新明确修正改为 shared 普通任务栏窗口；private仍可选，Skill明确不得静默切换，不新增例行批准 |
| WC-SCOPE-01 | 对象、exe、独立实例参数、租约所需输入 | 保留事实输入和目标校验，不是额外审批；缺目标可询问，不推断允许关闭/丢失用户数据 |
| WC-DATA-01 | 关闭/保存/丢弃等潜在重要数据 | 仅具体授权内执行；未授权覆盖或丢弃按全局规则询问。没有强杀/确认保存对话框工具，沿用用户既定边界 |
| WC-OS-01 | 宿主权限、UAC和Windows访问控制 | 保留外部强制机制，不关闭或伪造；不声称插件声明可免宿主审批 |

最终包例行人工审批0，新增人工审批0，未决项0。private模式及具体任务授权并不被自动调用策略替代。没有新账号、付费服务、上传、遥测或第三方收费内容。

## 真实发现与改造

WPF 的 ValuePattern.SetValue/Invoke 在 shared 测试中自行激活窗口；原生 BM_CLICK 也可进入聚焦路径。最终 shared 不开放纯UIA写入，标准按钮改为 WM_COMMAND/BN_CLICKED 父通知，复验无焦点变化；不靠删除观察或伪造通过掩盖限制。private中控件自身可激活其私有窗口，输入桌面的观察必须用绑定输入桌面的独立线程，不能把私有桌面前台/失败的光标读取当用户前台干扰。

实际验收仅使用自建 Native/WPF 夹具，无用户原窗口写入、私人数据读取或本机插件安装。最终共享窗口两会话并发实际提交不同文本并读文件、截图肉眼核对；private两会话真正调用Windows-MCP完成写入/按钮/读回。测试源码可复现，不发布测试二进制和运行截图/数据库/能力密钥。

可见性限制：未逐行重审 comtypes 全部 COM/服务端实现；已读实际client/cache路径和运行调用，未调用其安装/服务端/第三方下载。上游原包里保留但未暴露的输入函数不是MCP工具，外部模型只能走固定白名单；不构成任意Python沙箱。任意应用provider仍可能失败/自激活/改变系统状态，不能保证全覆盖。最终 runtime和协议/租约测试结果见VALIDATION.json；市场注册、当前会话加载与真实应用验收分别说明。


最终冻结源码全库回归：546 项，540 通过，6 条件跳过，0 失败、0 错误。最终当前版验证见 VALIDATION.json 对应发行条目；发布后的原生登记和真实安装摘要单独核对，不声称现有宿主已热加载。
