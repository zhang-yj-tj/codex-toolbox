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

安装引导运行main.py setup，建立共享文件夹并打开登录界面。用官方浏览器认证，已有CLI账号直接复用；登录信息仅由官方CLI保存，本包不收集或复制密码、Cookie或Token。宿主未运行引导时首次使用补做，上架不表示已经安装或加载。

共享目录默认D:/Codex/Shared/Antigravity（Windows有D盘时），可在窗口修改。每个任务保留input、逐轮output、完整用户原文、公开回应和文件摘要。原项目不会直接被写回，交付文件应按用户授权检查、整合。

- 发送任意用户选定的消息与任务，可点名已安装Skill；不因领域、文件类型或复杂度自动发起或拒绝调用。
- 可交接文字、媒体及其他文件，返回实际工具事件和结果路径；是否让反重力读取媒体也由用户决定。
- 原生插件安装、卸载、启用、禁用走官方CLI；稳定请求ID去重，写后读回，未知状态不盲目重发。
- 上下文支持auto/reuse/new，仅续接本任务自己的会话。连续两轮无改善停止，换ID或会话不能清零；最多8轮、总2小时，单轮与空闲均有截止时间。
- 额度低于30%提示后继续已授权调用，耗尽自动停止；无法查询标记unknown。用户可暂停/恢复本窗口调用，恢复不会自动启动任务。

## 0.1.1 接口变化

删除route_task及create_task的kind、explicit_request参数，移除运行时任务分类和自动选择规则。set_delegation改为set_session_enabled，仅提供会话暂停/恢复。保留已有delegate-to-antigravity Skill路径供引用，其内容现在只说明调用方法。旧任务文件保留，旧分类字段不再决定执行，也不在状态返回中展示；直接沿原task_id查询或继续，无需重建任务。

Windows不支持官方auto沙箱时使用accept-edits及单次文件、完整字面命令和明确MCP工具级权限；不使用skip-permissions或全局通配，环境Deny/组织限制继续生效。CLI退出0也可能无头权限auto-denied，本包识别为needs_capability，不能当成功。共享目录不是OS安全沙箱。

Python3.11+标准库与官方agy CLI是运行前提，无额外收费第三方服务；正常使用会消耗反重力账号额度。官方CLI1.5.29的中文文件交接、合成MP4/WAV读取已在0.1.0实测，不能据此声称新账号OAuth、真实插件增删或所有应用的任务效果已经验收。本次更新使用隔离夹具，不安装或修改本机配置。

双击main.py打开可视化管理器；JSON CLI支持main.py health、--request REQUEST.json、--request-stdin。完整说明见仓库docs/antigravity-bridge.md及IMPORT_REVIEW.md。

## 自动化静默启动

自动化入口不直接启动普通 Tk 设置窗口。`setup` / `login` 返回 `interaction_required`、`window_opened=false` 和本包 `background_ui.py` 的真实路径；这不是窗口已经打开，也不是新增审批。先复用已保存账号，确需交互才继续。Windows 上核对已安装且启用的 windows-cowork 包根和内容摘要，通过它的本聊天 shared `launch_app` 调用已核对的 Python，参数为 `-B -E <本包/background_ui.py> --cowork-root <已核验控制器包根>`；本包支持 `--home` 时传实际私有状态目录。入口显式使用 `root_factory=BackgroundTk`，首次显示不激活、不置顶并保留任务栏。仅把包名检查当身份提示，不代替调用前的实际安装与摘要核验；不猜缓存路径，不动态搜索加载代码。

没有这个适配器或实际入口不支持时，提供用户可手动运行的原生设置入口及限制，不自动安装控制器、不自动启动裸 Tk，也不先弹出后最小化。密码和配对资料仅在本地字段输入，不能放入聊天或命令参数。官方 OAuth、文件选择与 UAC 等确需本人操作的机制保留；后台进程隐藏控制台不能约束第三方浏览器/应用自身的激活行为。仅检查、发送、查询或恢复失败，不因此打开登录窗口。手动双击的原生界面继续可用。
