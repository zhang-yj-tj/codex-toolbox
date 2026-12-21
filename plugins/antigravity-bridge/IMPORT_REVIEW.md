# antigravity-bridge 0.1.9：纯文本协作入口（Issue #23）

## 本批最终验收补充

完整仓库回归 778 项，770 通过、8 项按环境条件跳过，零失败、零错误。 候选 0.1.9 另完成一次真实官方 AGY 纯文本首轮验收：当前三个既有插件保持启用，裸 Skill 命令 humanizer-zh；完整保留合成样例原文，未附交接路径或写文件指令。结果 completed、正文 110 字/328 UTF-8 字节，全部样例事实与不确定程度已实际核对；无工具事件、附件、授权 grant 或产物，未发生传输截断。首轮预检的技能元数据形状与测试脚本不符，尚未创建任务；只读确认后保留原失败回执、沿同一稳定请求显式恢复，实际只调用模型一轮，未重发业务。没有修改官方全局权限、账号或插件。单次成功不保证模型永不尝试工具，外部无头授权限制保持。分发模板已增加显式纯文本能力，本机全局 AGENTS.md 未应用。

基线为 0.1.8（市场 HEAD `8226848`）。历史 0.1.6 纯文本任务的一轮实际调用尝试 `mcp_agy-fast_fast_batch_search`，随后返回 `needs_capability`、空回应、空产物。同一个原任务经证据评估、明确只用已有上下文返回正文后得到 29,181 字节文本。此证据不能证明授权或 MCP 本身有故障，也不能证明任意任务都能恢复。现有 0.1.8 连无文件任务也会附共享路径、清单和写入目录指令，可能促使模型使用本来无必要的文件工具。官方 AGY 1.5.29 CLI 帮助及 [settings schema](https://antigravity.google/schemas/v1/settings.json)、[权限说明](https://antigravity.google/docs/permissions/) 未确认单次隐藏 MCP 的受支持方法。官方 deny 约束工具执行，模型仍可尝试并被拒绝。

最终复查 `plugin.json`、`mcp.json` → `main.py`（stdio MCP 和 JSON CLI）→ `Engine.create/launch/run`，`bridge/cli.py` 单次传输及 settings、`bridge/state.py` 私有状态与共享目录，`delegate-to-antigravity` Skill、workflow、manage Skill、两份 `agents/openai.yaml` 和 README。新增可选布尔 `text_only`，只有显式 true 才启用；同一请求的 false/省略保持原摘要，已有收据无需迁移。该模式拒绝 files 及各轮 command/MCP grants，提示仅包含用户原文、目标、反馈、所选文字 Skill 和直接返回正文的要求。本地审计目录继续保留。单次配置无文件 allow，使用官方已确认的 `mcp(*)`、`command(*)`、`read_file(*)`、`write_file(*)`、`read_url(*)`、`execute_url(*)` deny。没有新增工具、配置迁移、全局权限改动或依赖。

| ID | 最终状态、位置及明确决定依据 |
|---|---|
| AG-DELEGATE-01 / AG-INTENT-01 | 保留用户决定任务范围、用户原文、目标和反馈；调用者只对明确需直接文本的任务选 `text_only`（`main.py`、`engine.py`、delegate Skill），业务分工不由插件自动选择。依据本次 #23 修复与既有用户选择任务要求。 |
| AG-CAPABILITY-01 | 修改后保留外部官方权限规则。`engine.py` 仅文字模式省去文件授权并设置单轮 deny，仍按真实权限拒绝返回 `needs_capability`。已有任务明确剩余目标只需文字且证据允许时，原 ID、原会话手动续接，禁止推定 MCP grant、全局修改与重放被拒工具。 |
| AG-SHARE-01 / AG-HANDOFF-01 | 保留用户明确交接授权、原文件与共享目录校验，以及逐轮本地审计。文字模式不复制输入文件。既有共享任务行为保持。 |
| AG-CONTEXT-01 / AG-PROGRESS-01 | 原幂等、作用域、已有任务摘要、同原文工作流、评估与两轮无改善硬停止均保留。空正文的成功回执在文字模式标记失败。 |
| AG-LOGIN-01 / AG-BACKGROUND-01 / AG-HOST-REVIEW-01 / AG-PLUGIN-01 | 保留官方 OAuth、一个已确认账号复用、正常宿主审批和登录兜底、安装管理仅明确请求；本次没有相关代码或新增外部机制。 |
| AG-QUOTA-LOW-01 / AG-QUOTA-ZERO-01 / AG-QUOTA-REPORT-01 | 原真实额度、耗尽停止、低额度告知后默认继续、本轮实际协作页脚规则保留。 |

新增、删除及未决包内人工审批均为 0。两份运行 Skill 继续 `allow_implicit_invocation: true`。仓库根 `AGENTS.md` 已复核，无需新增开发规则。分发模板 `docs/templates/AGENTS.md` 已复核，建议在既有反重力使用指导同步一条显式文字模式说明，不改变任务分工、交接授权、停止与配额规则，模板由本批整合统一更新。模板改变与本机用户实际配置分别处理。

独立审查发现跨 request_id 的工作流去重需要校验原模式，以及旧的 80,000 字截断会使长正文不完整。已修正，双向模式冲突保留原 task、回执、工作流键及停止计数；完整脱敏正文保存在回应文件，状态预览保留既有 4,000 字限制，CLI 单行或总量上限失败明确标记 `response_transport_truncated`，不复用上轮回应文件充当当前轮结果。最终冻结候选非 GUI 桥测试 31 项执行，30 通过、1 项 Windows 非特权符号链接环境跳过，新增 7 项全过。覆盖实际原文和所选 Skill、单次配置、超过 80,000 字的完整正文、旧摘要及跨 ID 双向冲突、附件及能力矛盾、权限回执、停止保护、空回应、实际合成子进程的单行/总量输出上限、实际 stdio MCP 和 JSON stdin 等。中文及非 BMP 字符在 cp936 子进程环境通过 UTF-8 读回。未发真实模型、额度、登录请求，未改本机安装、原任务、实际用户材料或官方权限；本次未验证真实模型一定遵循文字模式指导。本批真实官方合成文字任务验收需独立记录。

# antigravity-bridge 0.1.8：首次及后续登录窗口（Issue #35）

基线为提交 `2970b3e99e972a9c2e27e61cc24fda1432b44178` 的 0.1.7。首次安装时官方 CLI 未登录，旧 setup 只返回 `interaction_required/window_opened=false`，用户没有直接可操作的登录窗口；后续首次需要官方认证时也只有错误文本。所有者要求统一账号相关插件在首次安装主动检查并显示必要登录交互，后续确需认证而未登录时提供同一轻量本机窗口兜底，已有登录直接复用。反重力保留官方 OAuth 认证方式及用户账号选择，点击本地“登录反重力”才发起授权，账号密码与令牌由官方页面和 CLI 处理。

检查实际 portable manifest、mcp.json、两份运行 Skill、两份 `agents/openai.yaml`、workflow、README、`main.py` 的 setup/login/任务分发、`interaction_launcher.py` 的已安装控制器验证及互动记录、`background_ui.py` 受控窗口入口、`bridge/ui.py` 主线程操作、`bridge/login.py` 的官方状态读回/登录结果及私有回执、`bridge/cli.py` 官方身份和命令传输、`bridge/engine.py` 任务与插件操作、`bridge/state.py` 共享路径与锁、`bridge/process_job.py` 进程清理。轻量窗口先读取当前账号，防止重复点击启动多个认证，超时和取消可重试；取消仅停止该次直接 CLI 进程。官方 OAuth 完成与否以 `agy login --status` 的独立读回为准，回执字段仅含交互 ID、状态、是否已确认登录和固定错误代码。任务已有的复用、配额、评估和停止守卫继续生效，认证过程本身不重放写操作。

| ID | 最终状态、位置与触发 | 所有者明确决定依据 |
|---|---|---|
| AG-LOGIN-01 | 修改后保留外部认证。`main.py` setup/login/任务登录兜底，manage Skill、`background_ui.py`、`bridge/ui.py`、`bridge/login.py`、`bridge/cli.py`；无账号在官方页面选账号和授权，已有官方状态确认登录则直接复用 | 本次 Issue #35 及统一首装、后续兜底登录要求；既有不擅自换号或退出的决定 |
| AG-BACKGROUND-01 | 修改后保留。`interaction_launcher.py`、`background_ui.py`、`bridge/ui.py`、manage Skill；已验证的控制器首次非激活映射并保留任务栏，只在收到真实显示和读回证据时报告；确实无受支持路径保留手动入口 | 本次统一可视化登录要求以及既有静默启动、用户本人官方交互决定 |
| AG-DELEGATE-01 | 原有授权范围保留。delegate Skill、`engine.py` create/launch 由用户选定任务，无类别门或额外审批 | 既有由用户决定分工和当前已授权任务范围要求 |
| AG-HANDOFF-01 | 原有持续交接授权保留。delegate/manage Skill、workflow、README 明确实际用户本人选择的全信任双向交接范围，无逐次审批 | 0.1.7 所有者持续交接权限及具体材料范围决定 |
| AG-HOST-REVIEW-01 | 外部强制审批保留。delegate/manage Skill、workflow；宿主或组织拒绝时遵守实际结果并报告，不绕过 | 既有强制外部机制和平台边界决定 |
| AG-PLUGIN-01 | 原有明确目标限制保留，`engine.py` plugin_operation、manage Skill 使用稳定请求和实际列表读回 | 既有明确安装、卸载、启停目标的决定 |
| AG-SHARE-01 | 原有技术校验保留，`engine.py`、`state.py`、delegate Skill、workflow 共享路径/摘要/原件/凭据排除 | 既有共享目录、原件与凭据保护决定 |
| AG-CONTEXT-01 | 原有会话隔离保留，`engine.py` launch、`cli.py` session_args 仅允许续接本任务 | 既有会话隔离及停止保护决定 |
| AG-PROGRESS-01 | 原有互斥评估、两轮无改善硬停止、时间和轮数限制保留，`engine.py`、delegate Skill | 既有两轮停止和评估修复决定 |
| AG-INTENT-01 | 原有原文、目标、反馈和真实结果要求保留，delegate Skill、`engine.py` | 既有用户原文和授权范围决定 |
| AG-QUOTA-LOW-01 | 原有低额度提示后默认继续，用户可明确暂停，`cli.py`、`engine.py`、delegate Skill | 既有低余额通知、默认继续及暂停决定 |
| AG-QUOTA-ZERO-01 | 原有耗尽停止，未知余额如实标记，`engine.py`、delegate Skill | 既有耗尽停止决定 |
| AG-QUOTA-REPORT-01 | 原有正式交付规则保留，两份 Skill 与 main.py 的 quota 工具说明；仅本轮实际任务协作报告，复用本轮结果 | 既有 Issue #17 及额度说明决定 |
| AG-CAPABILITY-01 | 原有官方权限约束保留，`engine.py`、`cli.py`、workflow 只使用准确匹配的任务命令和明确工具授权，禁止推测权限、自动重放 | 既有 Issue #23 与精确能力、平台权限决定 |

最终包内执行审批人工断点仍为 0，新增和删除包内审批均为 0。已有 1 类外部官方认证开始路径和 1 类静默启动实现修改，依据所有者当前登录体验要求；未决 ID 为空。没有自动调用模型、索取第三方账号密码、复制个人凭据或新增登录批准流程。两份运行 Skill 保持 `allow_implicit_invocation: true`。官方 CLI 的闭源 OAuth 流程及宿主审核仍由外部平台执行。

两份仓库规则复核结果：仓库根 `AGENTS.md` 无需反重力专属修改，现有静默启动、验证以及逐项审查规则仍准确；分发模板 `docs/templates/AGENTS.md` 需要同步并已新增“账号、运维与操作边界”下统一登录体验、本机输入与官方 OAuth、首次非激活窗口和后续请求兜底三条约定，和本包轻量窗口行为一致。此次更新不把市场模板变化等同本机全局指令已应用。

使用临时状态、fake 官方 CLI 子进程以及主线程假控件完成专项回归，覆盖复用、显式按键、重复点击、超时与取消、保留模拟浏览器子进程、CLI 退出但状态未确认、结果丢失后的读回及同窗重试、私有固定字段回执与拒绝覆盖。既有反重力测试 25 项，24 通过、1 项 Windows 非特权符号链接环境跳过；原 BackgroundTk smoke 通过。真实账号未退出、未换号、未输入真实账号或启动真实官方 OAuth，未实际调用模型、额度或安装。后台窗口首次映射及安装后的实际衔接验证以本批次独立验收记录为准。

# antigravity-bridge 0.1.7：当前任务的持续交接授权

基线为提交 `35ec52db4cc4380bb5f5ef38c686cb5f2e17eb52` 中的 0.1.6。所有者报告宿主自动审核曾拒绝非公开课程材料交接，并明确授权本人 Codex 将本人选定账号的官方反重力视为全信任协作工具，持续双向交接当前已授权任务所需的文件、上下文和结果。已涵盖非公开课程材料、教材、作业/报告、个人和业务文档，无需单独或逐次征求同意。公开插件仅依据当前用户本人实际授予的信任与权限执行；本次决定不替其他用户授权。尚未取得原审核回执或实测其服务端处理，不能由本包指令变更认定宿主审核已修复。

复核 portable manifest、mcp.json、两份实际运行 Skill、两份 `agents/openai.yaml`、workflow、README、main.py 工具参数/分发/启动入口、engine.py 创建/启动/共享输入输出/评估/原生插件操作、state.py 路径与锁、cli.py 官方命令传输/权限/认证/额度，以及 background_ui.py、ui.py、process_job.py。`main.py:78` 将 create_task 直接交给 `bridge/engine.py:109`；只验证原文、逻辑请求、现有输入、共享/私有状态边界、链接、凭据文件、数量/大小和 SHA-256。创建只暂存本地输入，`engine.py:317` 才通过 `cli.py:40` 向官方 CLI 提交任务内容并校验输出。实读入口不存在按私有、课程、文件类别决定转交或等待用户追加同意的分支。本次更新仅澄清用户授权在指令层的适用范围，保留原技术校验、任务隔离和真实外发性质。官方 CLI 的闭源认证/权限实现与 Codex 宿主审核不由本包管理；无新增依赖或权限。

| ID | 最终位置、状态和触发 | 所有者明确决定依据 |
|---|---|---|
| AG-LOGIN-01 | 外部认证保留。`main.py:67,78`、`bridge/ui.py`、manage Skill 的登录和换号流程；无登录时需官方用户认证，有账号则复用 | 既有官方登录、账号复用和不擅自退出/换号决定 |
| AG-DELEGATE-01 | 原有授权范围限制保留。delegate Skill 的开头和任务接口、`engine.py:109,199` 由实际用户选定任务；无领域分类、类型触发、调用自动分工或额外确认机制 | 既有由用户决定分工的要求，本次仍限当前已授权任务 |
| AG-HANDOFF-01 | 修改授权说明。delegate Skill:14、manage Skill:20、workflow:5、README:3、分发模板:136 明确本人已授权的全信任双向交接；无需单独或逐次审批，已涵盖材料私有/非公开/由外部模型处理时无需增加外发确认 | 本次所有者明确授予持续交接权限及具体材料范围；其他用户需自己的实际授权 |
| AG-HOST-REVIEW-01 | 外部审批保留并明确说明。delegate Skill:16、manage Skill:20、workflow:5、分发模板:138；宿主或组织强制审批拒绝时停止受拒操作并如实报告，不绕过；官方服务收到任务内容属于实际外发 | 本次变更限于用户交接授权，既有强制外部机制及平台边界继续适用 |
| AG-PLUGIN-01 | 原有目标限制保留。`engine.py:443`、manage Skill 原生插件操作段；有明确目标才执行，稳定请求及实际列表读回 | 既有明确安装/卸载/启停目标的决定 |
| AG-SHARE-01 | 原有技术校验保留。`engine.py:51,109,301,317`、`state.py:46`、delegate Skill:20、workflow 文件范围段；共享目录分任务，原件/摘要、路径、凭据排除、输出枚举约束 | 既有共享目录、原件与凭据保护决定，本次授权只覆盖当前任务所需材料 |
| AG-CONTEXT-01 | 原有会话隔离保留。`engine.py:199`、`cli.py:171`；会话仅续接本任务，不能混用其他任务、账号、窗口 | 既有会话隔离与停止保护决定 |
| AG-PROGRESS-01 | 原有运行限制保留。`engine.py:199,268,283,317`、delegate Skill:24-32；互斥评估、两轮无改善硬停止、轮数/时限、任务进程取消 | 既有两轮停止和评估修复决定 |
| AG-INTENT-01 | 原有输入要求保留。delegate Skill:18、`engine.py:109,317`；原话、目标、后续反馈、实际结果按用户确定范围处理 | 既有用户原文、范围要求 |
| AG-QUOTA-LOW-01 | 原有额度提醒保留。`cli.py:157`、`engine.py:190`、delegate Skill:36；低额度提醒后继续已授权调用，显式暂停 | 既有低余额通知、默认继续及暂停决定 |
| AG-QUOTA-ZERO-01 | 原有技术停止保留。`engine.py:199,317`、delegate Skill:38；适用额度为零或真实耗尽时停止，未知如实标记 | 既有耗尽停止决定 |
| AG-QUOTA-REPORT-01 | 原有交付规则保留。两份 Skill 的额度说明及 main.py 的 quota 工具说明；仅本轮实际协作报告，不额外查询 | 既有 Issue #17 及额度使用决定 |
| AG-CAPABILITY-01 | 原有官方权限约束保留。`engine.py:199,317`、`cli.py:171`、workflow 的权限拒绝段；只提供准确匹配的任务命令或已确认工具标识，拒绝推定授权和重放 | 既有 Issue #23、精确能力和平台权限决定 |
| AG-BACKGROUND-01 | 原有静默启动边界保留。`main.py:67`、background_ui.py、manage Skill:28；可用时使用已核实 BackgroundTk，手动入口及外部必要交互保留 | 既有静默启动和用户交互决定 |

最终包内执行审批人工断点 0 类，新增和删除包内人工审批均为 0，修改既有授权解释 1 项，外部宿主审批的处理说明 1 项，新增的资料分类审批 0，未决 ID 为空。官方认证和强制审批是外部机制，任务输入、文件校验和评估是技术/业务条件。两份运行 Skill 均保持 `allow_implicit_invocation: true`。未赋予全局工具权限，未改动 MCP/CLI 传输路线、执行守卫或凭据处理。

仓库根 `AGENTS.md` 复核结论：无需修改，已有保留外部机制、逐项审查和分发模板同步开发约定覆盖本次工作。分发模板 `docs/templates/AGENTS.md` 需修改并已在“交接内容与创作空间”同步两段用户授权及适用范围，其他模板规则保留。分发模板的改动不会替其他用户授予权限；是否将相应段落合入所有者实际全局 AGENTS 由其明确授权及本机应用另行实测确认。本审查不将市场源改动报作本机安装或客户端加载。

隔离定向回归 11 项，10 通过、1 项 Windows 非特权符号链接环境跳过（在跳过前已验证明确凭据文件拒绝）。覆盖无任务类别门、用户原文及共享摘要重试、实际 MCP 握手与版本/健康读回、旧分类、会话、输入完整性、两个无改善轮次、额度与状态、已有产物和权限拒绝诊断、过滤环境变量。使用临时用户/桥接状态目录及模拟 CLI，没有真实课程资料、官方调用、额度消耗或本机安装。宿主审核拒绝原场景未真实复验，因此未给出外部审核已通过或问题已修复的结论。

# antigravity-bridge 0.1.5：无头 MCP 权限拒绝诊断

Issue #23 源码基线为 `d9b1dfc0d7790d19d87aa5bc2827062ece5c6192` 中的 0.1.4。已检查最终 portable manifest、MCP 配置、两份运行 Skill 及调用策略、workflow 引用、README、main.py 的工具说明及 JSON/MCP 分发、engine.py 的任务启动/事件归约/状态投影/评估/原生插件管理、cli.py 的传输/权限/额度、state.py 的持久化/锁、process_job.py 的进程清理及 ui.py 的登录窗口。外部官方 AGY CLI 的闭源权限实现仍由平台负责，参考其无头模式与权限文档以及实际历史事务。无新增运行依赖、权限或预设任务分工。

原任务的 CLI 拒绝信息仅明确 MCP 权限需要交互，且含 `mcp(<target>)` 占位；工具事件出现失败，返回没有精确目标或请求参数。旧错误文本统一建议精确授权，容易诱导猜测。修复在同一 `needs_capability` 状态增加 `MCP_HEADLESS_AUTHORIZATION_UNAVAILABLE` 与 `capability_status`，返回实际观察到的失败工具名/步骤、无法取得精确授权的事实和已有产物验证提示。旧事务在查询时产生同一诊断，无写入迁移。官方工具级权限继续使用既有严格名称规则，无自动授权或重放逻辑；完整命令请求、外部 Deny、额度、任务评估和停止保护继续生效。

| ID | 最终状态、位置及触发 | 所有者决定依据 |
|---|---|---|
| AG-LOGIN-01 | 外部认证保留。main.py setup/login、ui.py 首次官方认证需用户操作，已有账号复用 | 既有可视化首次登录与账号复用决定 |
| AG-DELEGATE-01 | 上游保留。engine.py create/launch 和两份 Skill 由用户决定调用范围，无预设领域分类或文件类型触发 | 插件本体仅提供功能、用户决定调用范围 |
| AG-PLUGIN-01 | 上游保留。engine.py plugin_operation 原生插件操作需明确目标，稳定请求和实际读回 | 既有原生插件管理决定 |
| AG-SHARE-01 | 上游保留。engine.py create/artifacts、state.py plain_path 的共享文件校验、凭据排除和输出限制 | 既有文件范围及凭据保护决定 |
| AG-CONTEXT-01 | 上游保留。engine.py launch、cli.py session_args 限于本任务上下文 | 既有任务上下文控制决定 |
| AG-PROGRESS-01 | 上游保留。engine.py assess/launch/run 与 cli.py Runner 的互斥评估、两轮无改善停止、轮数及时间限制 | 既有停止条件、Issue #8 的评估修复决定 |
| AG-INTENT-01 | 上游保留。Skill 及 engine.py prompt 保留用户原话、执行确定范围 | 既有要求与本次继续保留插件的功能边界决定 |
| AG-QUOTA-LOW-01 | 上游保留。cli.py quota_policy、engine.py set_session_enabled 的低额度通知后默认继续、显式暂停 | 既有低额度通知与暂停决定 |
| AG-QUOTA-ZERO-01 | 上游保留。engine.py launch/run 额度耗尽停止，未知保留未知 | 既有额度停止决定 |
| AG-QUOTA-REPORT-01 | 上游保留。工具说明和两份 Skill 仅本轮真实协作触发额度说明，复用已取得结果 | 既有 Issue #17 修正和不额外查询决定 |
| AG-CAPABILITY-01 | 修改后保留。engine.py run/view 的 MCP 无头拒绝诊断及旧任务只读投影；工具说明和引用明确不可从工具事件名推断授权；已有精确命令请求单独保留 | 本次 Issue #23 修复目标与既有平台权限制约、精确命令授权决定 |

执行审批人工断点0类，新增人工审批0，删除人工审批0，未决项0。官方认证和工具级权限作为外部事实保留。任务评估是实际结果的技术记录。两份运行 Skill 均保持 `allow_implicit_invocation: true`，并通过结构校验。无法从实际历史请求确定官方 MCP 拒绝目标或参数，诊断对此明确标记，无权限提升承诺。

仓库规则同步已复核：本诊断修复无需另改全局任务触发或授予权限；本批 `AGENTS.md` 开发规范因导入审查新要求补充逐次影响检查，`docs/templates/AGENTS.md` 因管理器能力和用户明确的音视频分工修正而同步修改。反重力包仍只提供功能，不把这些任务分工写进插件或自动覆盖本机规则。第三项静默运行要求仅为方案，本包未改变启动或窗口策略。

本轮另由仍加载的 0.1.4 独立完成一次真实新复现，MCP 无头权限拒绝同样出现，回应为空且未产生文件。验收通过修复源 0.1.5 的独立 MCP 握手与 `task_status` 读取 Issue #23 的真实原事务和本轮的新复现，均明确返回 MCP 无头拒绝、当前回执无精确授权请求、原模型轮次目标未完成。两份事务已评估的事实和无改善计数得到保留，其状态文件字节及修改时间无变化；原事务实际一份产物摘要和大小一致，新复现则无产物。专项隔离回归25项，24项通过、1项 Windows 符号链接环境跳过。夹具覆盖新事件、退出0的真实形状、混合精确命令请求、旧状态无写投影、普通工具错误、下一轮诊断清理及既有停止保护。修复源复验未重新发起真实事务、未安装、未查询额度、未执行真实授权。完整数据见 VALIDATION.json。

# antigravity-bridge 0.1.4：本轮任务协作的额度说明

所有者明确要求收窄0.1.3的额度页脚触发范围，并同步全局偏好。既有“整个会话曾调用过”及交付前额外额度查询规则由本次决定替代。Issue #17记录了真实会话中的旧行为，即本轮并未让反重力协作处理任务，却额外查询额度并附加了额度页脚。源码基线为提交64c3d1a7ead2da9c8daa3dc939e65cca6b37fe7f中的0.1.3版本。检查portable manifest、onboarding与MCP配置、两份运行Skill及调用策略、workflow引用、README、main.py的tools/dispatch/serve、bridge的任务启动、状态读回、Runner.quota及quota_policy分支，并复核既有断点。无额外运行依赖和权限变化。

| ID | 最终处理与触发条件 | 依据 |
|---|---|---|
| AG-QUOTA-REPORT-01 | 修改交付说明。仅本轮实际任务协作（含继续推进或取回及使用新结果）触发；本轮仅配置、登录、插件管理、状态/额度查询、暂存、代码/Skill阅读修改、Codex子Agent或复用旧轮结果均不触发。复用本轮正常协作取得的真实额度结果，无可用结果注明本轮未取得；删除专为页脚查询额度及跨轮继承触发的要求。主动额度问题在正文回答。 | 所有者本次明确改造既有报告规则，适用于报告范围与查询触发。非人工审批。 |
| AG-LOGIN-01 | 保留官方OAuth的外部认证与已有登录复用；登录/设置仍需相应任务授权。 | 既有可视化首次登录、账号复用和平台认证决定。 |
| AG-DELEGATE-01 | 保留用户选定调用范围；接口不预设分工，不额外审批。 | 既有取消分类、由用户决定范围的决定。 |
| AG-PLUGIN-01 | 保留原生插件管理的明确目标及稳定请求/读回。 | 既有明确插件管理目标后直接执行的决定。 |
| AG-SHARE-01 | 保留输入共享范围及文件校验。 | 既有共享文件和凭据边界。 |
| AG-CONTEXT-01 | 保留本任务上下文限制及稳定任务。 | 既有上下文控制决定。 |
| AG-PROGRESS-01 | 保留两轮无改善硬停止、运行轮数/时间限制及评估互斥。 | 既有停止条件及Issue #8修复决定。 |
| AG-INTENT-01 | 保留用户原文及确定的调用范围。 | 既有用户决定调用范围和交接原文的要求。 |
| AG-QUOTA-LOW-01 | 保留调度前及执行中必要的额度检查、低于30%通知后默认继续和用户可选暂停。 | 既有低额度通知及暂停授权决定。 |
| AG-QUOTA-ZERO-01 | 保留适用额度为0或实际耗尽即停止、未知保留未知。 | 既有额度耗尽停止决定。 |
| AG-CAPABILITY-01 | 保留精确能力授权范围及官方外部权限，禁止通配。 | 既有任务内授权和平台约束决定。 |

新增人工审批0，删除人工审批0，未决项0。两份Skill继续allow_implicit_invocation=true。此次调整交付指令、MCP工具说明和发行元数据，已将同一偏好应用到本机全局AGENTS及仓库分发模板并核对两者逐字节一致。运行时额度引擎、登录、任务和插件管理行为保持此前决定。官方认证仍由用户完成，新规则无法由MCP机械注入聊天回复。

冻结运行文件后的全仓回归342项，340项通过、2项环境跳过、0失败或错误。实际MCP握手、工具列表和health读回匹配0.1.4，相关22项测试21通过、1环境跳过。未调用真实反重力任务或额度、未更新本机已安装插件缓存，真实新会话的模型遵循指令和原场景尚未验收。Issue #17已读回打开状态。完整结果见VALIDATION.json，测试之后仅补验收记录并重新生成目录摘要。既有审查保留如下。

# antigravity-bridge 0.1.2：打开问题修复复核

Issue #8：互斥评估/续接示例、精确命令能力说明与完整请求文件、已有产物及未验收标识。

所有者本次明确要求修复全部打开 Issue，实测修复后关闭；既有自动反馈、凭据复用、Gogs-only main 规则适用。逐项重新追踪修改入口、对应 Skill、MCP/CLI、状态与实际传输。

| ID | 最终处理与触发条件 |
|---|---|
| AG-LOGIN-01 / AG-PLUGIN-01 | 官方登录和明确插件管理目标边界保留，无重复总批准 |
| AG-DELEGATE-01 / AG-INTENT-01 | 插件本体只提供功能，保留用户原文，不重新引入 Codex/AGY 分工 |
| AG-SHARE-01 | 文件/摘要/目录隔离和凭据保护保留 |
| AG-CONTEXT-01 / AG-PROGRESS-01 | 本任务上下文、两轮无改善硬停止、时限/轮数不变；评估两种路径互斥，不清零计数 |
| AG-QUOTA-LOW-01 / AG-QUOTA-ZERO-01 | 低30%提示后默认继续、用户可暂停、零额度停止不变 |
| AG-CAPABILITY-01 | 完整字面命令转义锚定、禁止通配、Deny/组织策略保留；单条16KiB和恢复文件是技术边界，无人工门 |

新增人工审批0，删除人工审批0，未决项0。上述保留/技术调整均依据现有所有者决定和本次修复目标，不推断未来审批移除。所有运行 Skill 继续 allow_implicit_invocation=true。本次无新第三方依赖、常驻服务、全局权限或本机安装/缓存更改；发布只到既有 Gogs main。原完整审查和来源保留如下，当前变更与真实/夹具验收见 docs/open-issues-20261217.md。

# antigravity-bridge 0.1.1 最终包审查

## 来源与调用链

原创Python标准库适配器，参考三种MIT桥接的固定提交；实际阅读范围及没有复制代码的声明见UPSTREAM.json。候选源码与安装器未执行，未审阅的候选实现不在本包运行链。没有新增依赖或收费第三方API。

入口：portable plugin.json/onboarding → manage-antigravity/delegate-to-antigravity及agents/openai.yaml → main.py JSON/MCP → engine/state/cli/process_job/ui → 官方agy CLI。两份Skill均allow_implicit_invocation=true，支持发现用户所需功能，不预设任务分配。默认双击为Tk登录窗口，任务用有界隐藏worker，官方OAuth管理凭据。

本次用户决定：只保留功能，调用时机、范围与双方配合由用户决定，删除包内分工内容。已删除任务分类函数、领域枚举、MCP分类工具及参数、调用前的类别判断、音视频强制选择、双方解释优先和领域触发Skill描述；不会将这些改成新的人工批准门槛。

## 最终完整断点表

| ID | 最终状态 | 位置与触发 | 明确决定依据 |
|---|---|---|---|
| AG-LOGIN-01 | 外部认证保留 | main.py setup/login、ui.py；首次官方认证需用户操作，已有账号复用 | 既有可视化首次登录与账号复用要求，本次保留功能 |
| AG-DELEGATE-01 | 修改：删除预设任务选择，无新增审批 | engine.py create/launch、main.py tools、两份Skill；只执行用户选定范围，类别和媒体不触发/阻止 | 本次明确调用时机和范围由用户决定，删除分工 |
| AG-PLUGIN-01 | 保留明确目标边界，不重复确认 | engine.py plugin_operation；明确安装/卸载/启停目标后执行，去重读回 | 既有原生插件管理及不得擅自安装约定 |
| AG-SHARE-01 | 保留文件交接技术校验 | engine.py create/artifacts、state.py plain_path；共享复制/摘要，拒绝链接、凭据及超限，不新增审批 | 既有共享交接、原件与凭据保护，本次保留功能 |
| AG-CONTEXT-01 | 保留会话接口，不规定分工 | engine.py launch、cli.py session_args；auto/reuse/new只续接当前任务，不借切换清除停止计数 | 既有上下文控制及不得死循环，本次保留功能 |
| AG-PROGRESS-01 | 保留硬停止条件 | engine.py assess/launch/run、cli.py Runner；两轮无改善、时间或轮数上限自动停止 | 既有两轮无改善停止，本次未要求移除运行保护 |
| AG-INTENT-01 | 修改：删除解释优先，保留原文 | Skill及engine.py prompt；不再偏向任一工具的解释，只按用户要求传原文与返回结果 | 本次仅提供功能并删除双方分工内容 |
| AG-QUOTA-LOW-01 | 保留提示与用户可选暂停，不等待选择 | cli.py quota_policy、engine.py set_session_enabled；低于30%告知后继续已授权调用，用户原话可暂停/恢复，启用不自动开始 | 既有低额度提示后默认继续，暂停需用户明确要求；本次取消自动任务选择 |
| AG-QUOTA-ZERO-01 | 保留技术停止 | engine.py launch/run；适用额度0或实际耗尽停止，unknown如实，不付费兜底 | 既有额度耗尽自动停止，本次保留功能 |
| AG-CAPABILITY-01 | 保留官方外部权限 | engine.py run、cli.py；会话内精确能力，soft-deny不报成功，不绕过Deny/组织限制 | 既有不重复批准已授权调用及平台权限保护 |

执行审批人工断点0类；官方认证是必要手动输入，低额度可选暂停不构成等待门。无新增人工断点、无未决项，不改变其他插件和账号。旧状态只读取并忽略旧分类，不删除文件、迁移账号或重置任务停止计数。

## 验证范围

21项隔离检查覆盖13工具真实MCP、真实异步worker、用户选定不同领域均可执行、媒体不自动触发、旧任务分类不再拒绝、原文/文件/稳定请求、会话暂停、额度、两轮硬停、取消/超时、Windows进程树及隐藏Tk窗口；20通过、符号链接夹具1跳过。全仓回归、目录锁和便携包随最终发布检查，记录见仓库docs/antigravity-bridge.md及docs/validation.md。

0.1.0已用官方CLI1.5.29完成中文文件字节交接与合成MP4/WAV读取；此次不为文字与分类逻辑变更重复消耗模型额度。新账号OAuth、真实AGY插件增删/点名执行及实际Codex新会话加载仍未验收，不安装本机插件或退出当前账号来测试。

## 静默启动与 AGENTS 同步复核

审查实际 main.py、UI 根构造、background_ui.py 与安装 Skill。原自动 setup/login 的隐藏控制台仍可能创建会激活的裸 Tk，因此改为返回真实未打开状态及合作式入口，显式注入已核验 windows-cowork 的 BackgroundTk；不替换第三方构造器、不搜索缓存、不自动打开 OAuth。用户手动入口保留，账号/配对/平台认证不变。静默工具启动是所有者本次明确要求，没有新增人工审批点，既有授权和必要认证保留。

仓库根 AGENTS.md：需修改，已补自动子进程隐藏、首次不激活、失败不回落前台、保留 stdio/UAC 与兼容性边界。docs/templates/AGENTS.md：需修改，已同步“工具静默启动与前台保护”并纠正自动开页、登录前台及先置后用语。全局文件的本机应用另有本次用户授权，不能推定其他用户自动应用。实际测试结果见本次发行验证记录；不把静态参数审查说成所有第三方窗口已验收。
