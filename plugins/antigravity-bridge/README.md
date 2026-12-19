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
