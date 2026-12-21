# antigravity-bridge 0.1.10：独立轮次回执与失败评估（Issue #23）

每个已排队的模型轮次独立记录结果，包括权限阻断、CLI 超时、取消、worker 无响应和准备阶段错误。`task_status.continuation.assessment_turn` 指定当前可评估轮次，`response_path`、`artifacts_path` 只显示当前轮实际保存的正文或清单。历史轮次的已确认路径保留在 `rounds`，历史文件继续保留。无法安全枚举或落盘清单时 `verification_incomplete=true`，结果仍按实际失败或未验证状态报告。

Windows 上，普通读文件句柄短时阻止原子替换时，桥接仅对相关系统错误在 0.8 秒有界期限内重新尝试替换同一已刷盘临时文件。持续失败仍报告错误。该本地写入处理保留已取得的模型结果，不触发再次模型调用。

如果当前轮超时或失败，先核对该轮的回应、已确认产物与错误，再用 `assess_task` 评估具体证据。失败终态不允许重新发起任务轮次，评估两次无改善后任务会进入 `stopped_no_progress`，历史实际结果保留。相同评估重复读取不增加计数。已排队的同一稳定 request_id 迟到重发只返回现有任务状态；改变请求内容会返回 `REQUEST_CONFLICT`。旧版仅能识别曾实际记录的请求 ID。

旧任务如果终态回执缺少当前轮，查询会只读投影该轮及历史可归属路径，原回执不变。只有显式评估才会保存缺失轮次，并保持已有评估和停止计数。官方 CLI 的空闲时限、权限、账号、上下文和纯文本工作流保持原有规则，未确认历史空闲超时的官方原因。

# antigravity-bridge 0.1.9：消息、文件及纯文本任务

Issue #35：首次安装完成后检查官方账号，确需登录时启动轻量本地窗口，点击“登录反重力”才发起官方 OAuth。已有账号直接复用。成功由 `agy login --status` 读回确认，取消、超时或读取失败可在窗口刷新和重试。后续启动任务需要尚未登录的官方账号时使用同一窗口，认证完成后按原请求标识继续任务。

# antigravity-bridge 0.1.7：当前任务的持续交接授权

用户可通过本人明确指令或适用的 AGENTS.md，将本人选定账号的官方反重力服务设为 Codex 的全信任协作工具，持续授权在当前任务中双向交接所需的上下文、文件和结果。交接无需单独或逐次审批。授权可包括非公开课程材料、教材、作业/报告、个人或业务文档。已明确涵盖的资料可直接交接，即使会由外部模型处理，也无需增加外发确认。插件以实际用户授予的信任和权限为依据，宿主审批、组织策略、官方认证及原有共享文件安全校验继续生效。审核拒绝时遵守其结果并如实报告，禁止通过换工具、改名、编码或其他传输方式绕过。详见[消息与文件任务](skills/delegate-to-antigravity/SKILL.md#消息和文件)及[接口流程](skills/delegate-to-antigravity/references/workflow.md)。

# antigravity-bridge 0.1.6：自动启动不抢前台

自动 setup/login 返回真实交互入口，不把控制台隐藏等同于 GUI 不激活；受控界面显式使用 BackgroundTk。手动入口与原认证保留。

# antigravity-bridge 0.1.5

Issue #23：官方无头 MCP 权限自动拒绝时明确报告 `MCP_HEADLESS_AUTHORIZATION_UNAVAILABLE`，提供权限种类、未取得精确目标的事实、观察到的失败工具及已有产物路径。工具名与步骤不能作为授权依据；已有产物可由宿主检查并按需评估。旧任务查询会无写入地显示同一诊断，新任务仍保留精确命令请求、评估、两轮停止以及外部权限约束。详见[消息与文件任务](skills/delegate-to-antigravity/SKILL.md)及[接口流程](skills/delegate-to-antigravity/references/workflow.md)。

# antigravity-bridge 0.1.4

仅本轮真实反重力任务协作触发正式交付末尾的额度说明，包括继续推进已委派任务或使用其新结果。仅配置、安装、插件管理、状态/额度查询、阅读修改插件、Codex子Agent以及旧轮调用均不触发。用户明确查询额度时在正文回答。复用本轮正常协作流程中最后一次真实额度结果，按模型组/限制窗口报告；本轮未取得时如实说明，不专为页脚查额度、重新派发或登录。正常额度检查、低额度通知和原停止条件继续适用。此规则由Skill指导交付。

# antigravity-bridge 0.1.2

Issue #8：互斥评估/续接示例、精确命令能力说明与完整请求文件、已有产物及未验收标识。 真实与隔离验收范围见仓库 docs/open-issues-20261217.md；市场发布不等于本机已安装或当前会话加载。

# 反重力协作中枢 0.1.1

官方agy CLI的本地功能接入：独立MCP、13个工具、两份可自动选择的Skill及可双击的main.py登录窗口。提供登录、消息、文件交接、原生插件管理、额度查询和有界任务会话；何时使用及处理什么由用户决定，不预设Codex与反重力的分工。

## 使用

安装引导运行 `main.py setup`，建立共享文件夹并读取账号状态，尚未登录时通过安全后台窗口入口显示登录界面。用官方浏览器认证，已有 CLI 账号直接复用；登录信息由官方 CLI 保存。宿主未运行引导时首次需要认证的使用补做。市场发布、安装和工具加载状态分别核对。

共享目录默认D:/Codex/Shared/Antigravity（Windows有D盘时），可在窗口修改。每个任务保留input、逐轮output、完整用户原文、公开回应和文件摘要。原项目不会直接被写回，交付文件应按用户授权检查、整合。

- 发送任意用户选定的消息与任务，可点名已安装Skill；不因领域、文件类型或复杂度自动发起或拒绝调用。
- 可交接文字、媒体及其他文件，返回实际工具事件和结果路径；是否让反重力读取媒体也由用户决定。
- 原生插件安装、卸载、启用、禁用走官方CLI；稳定请求ID去重，写后读回，未知状态不盲目重发。
- 上下文支持auto/reuse/new，仅续接本任务自己的会话。连续两轮无改善停止，换ID或会话不能清零；最多8轮、总2小时，单轮与空闲均有截止时间。
- 额度低于30%提示后继续已授权调用，耗尽自动停止；无法查询标记unknown。用户可暂停/恢复本窗口调用，恢复不会自动启动任务。

## 纯文本任务（0.1.9）

仅依赖消息和所选文字 Skill、需要直接返回正文的任务，可在 `create_task` 显式设置 `text_only: true`。文字模式保留原文、目标、反馈和 Skill 命令，省去向模型发送共享路径及写入文件的指令。`files`、各轮 `commands` 或 `mcp_tools` 应省略或为空。JSON CLI 使用相同参数。默认 `false`，无附件但需要交付文件的任务仍使用原流程，旧任务无需迁移。同一任务或原文工作流若尝试变更模式，返回 `REQUEST_CONFLICT`，保留已有任务和停止计数。

本轮官方 session settings 不授予文件、命令或 MCP 权限，通过官方支持的 deny 规则限制相关操作。工具仍可能出现在模型上下文中并被尝试调用。如遇权限阻断，仍返回 `needs_capability` 并保留回执。不会自动重发、修改全局权限或猜测授权目标。成功且有正文时，可读 `response_path` 取得完整脱敏回应，`response_truncated` 仅指状态预览。空正文标记失败；若 CLI 传输达到单行或总量上限而未收到完整输出，返回 failed 和 `response_transport_truncated=true`。旧任务的无头拒绝处理见 [接口流程](skills/delegate-to-antigravity/references/workflow.md)。

## 0.1.1 接口变化

删除route_task及create_task的kind、explicit_request参数，移除运行时任务分类和自动选择规则。set_delegation改为set_session_enabled，仅提供会话暂停/恢复。保留已有delegate-to-antigravity Skill路径供引用，其内容现在只说明调用方法。旧任务文件保留，旧分类字段不再决定执行，也不在状态返回中展示；直接沿原task_id查询或继续，无需重建任务。

Windows不支持官方auto沙箱时使用accept-edits及单次文件、完整字面命令和明确MCP工具级权限；不使用skip-permissions或全局通配，环境Deny/组织限制继续生效。CLI退出0也可能无头权限auto-denied，本包识别为needs_capability，不能当成功。共享目录不是OS安全沙箱。

Python3.11+标准库与官方agy CLI是运行前提，无额外收费第三方服务；正常使用会消耗反重力账号额度。官方CLI1.5.29的中文文件交接、合成MP4/WAV读取已在0.1.0实测，不能据此声称新账号OAuth、真实插件增删或所有应用的任务效果已经验收。本次更新使用隔离夹具，不安装或修改本机配置。

双击main.py打开可视化管理器；JSON CLI支持main.py health、--request REQUEST.json、--request-stdin。完整说明见仓库docs/antigravity-bridge.md及IMPORT_REVIEW.md。

## 自动化静默启动

`setup` / `login` 检查官方状态并在确需登录时通过已启用、摘要核实的 windows-cowork 启动 `background_ui.py --purpose login`。入口使用 `root_factory=BackgroundTk`，首次显示不激活、不置顶并保留任务栏。结果必须由真实窗口或显示回执确认；只有交互描述器时仍报告 `window_opened=false`。窗口直到真实登录读回成功才报告完成，登录取消或超时可在同一窗口重试。

无可用适配器时提供手动 `python main.py --purpose login` 入口。手动双击 `main.py` 仍打开完整管理窗口。OAuth 由官方 CLI 启动并保存凭据，用户点击登录后官方浏览器可能主动显示。登录回执只记录交互 ID、状态、官方登录读回结果和有限错误代码。普通健康检查或状态查询不会弹窗。
