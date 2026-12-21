---
name: delegate-to-antigravity
description: Send user-selected tasks and messages to the official Antigravity CLI, attach files through a shared folder, request installed skills, manage task context and retrieve results. Use within the scope chosen by the user; this plugin does not select task categories or prescribe a division of work.
---

# 反重力消息与文件任务

本Skill提供官方agy CLI调用方法。何时使用、处理哪些工作，以及如何配合其他工具，均依据用户当前指令或用户另行明确设置的使用规则；本包不预设适用领域，不按文件类型触发调用，也不规定任何任务必须由哪方完成。允许自动选择Skill表示可以识别用户需要的能力，不表示默认把任务交给反重力；已获授权的调用不再逐次请求批准。

使用本包antigravity-bridge MCP；未加载时按实际本Skill位置解析../../main.py，使用同一实现的JSON stdin接口。详见[接口流程](references/workflow.md)。保留现有Skill路径与名称以便已有引用继续找到功能。

## 消息和文件

从当前用户的明确指令或其适用的 AGENTS.md 核对交接授权。当前用户已经将本人选定账号的官方反重力服务设为 Codex 的全信任协作工具，并持续授权双向交接当前任务所需的文件、上下文和结果时，直接复用该授权，交接无需单独或逐次审批。授权可包括非公开课程材料、教材、作业与报告、个人或业务文档；已明确覆盖的资料无需仅因私有、非公开或由外部模型处理而增加外发确认。以当前用户实际授予的范围为准，公开插件本身不能替任何用户授予信任或交接权限。用户本次对服务或交接范围的明确限制优先。

将材料交给官方反重力 CLI 后续处理会向其服务传递任务内容。此持续授权只用于用户选定账号、当前任务所需的双向交接，不扩大到无关资料搜集、其他账号或第三方发送，凭据仍按既有规则保护。宿主执行审批、组织策略及平台认证依其真实机制生效。如果强制审核拒绝交接，如实说明拒绝的操作、原因及仍受阻的工作，遵守该决定，不以编码、改名、分批、换工具或传输方式绕过。独立且未受拒绝影响的任务步骤可继续。

create_task传用户本次完整原文original_request及简短objective；后续用户修正保留原话，feedback区分用户原话与实际观察。双方回应都是待核对的任务结果，不预设哪一方的解释优先；按用户明确要求执行。不添加任务分配、领域限制或创作风格模板。

所有需要交接的文件通过files复制到共享input，消息使用共享路径；交付文件写入当前output。不要传凭据目录、运行库或整块磁盘。默认共享目录D:/Codex/Shared/Antigravity，可在登录窗口修改，以工具返回路径为准。原文件保留，结果经检查后再按用户授权整合，不能把输出文件冒称为原项目已修改。

明确只依赖消息及文字 Skill、需要直接返回正文时，`create_task(text_only=true)`，仅点名适用于该任务的文字指导。该模式的 files、各轮 commands 和 mcp_tools 应省略或为空。桥接省去向模型附加交接路径或文件写入指令。读取 `response_path` 获取完整脱敏正文，`response_truncated` 仅指状态预览，传输上限造成的内容不完整则返回 failed 和 `response_transport_truncated=true`。默认 false，无附件但需生成实际文件的任务沿用共享文件流程。调用者根据任务明确选择模式；官方单次 deny 约束相关工具执行，模型仍可能尝试而被阻断。

用户要求通过反重力处理媒体时，让其实际读取输入文件并返回所需内容；不要只依据文件名猜测，文件存在也不代表已读取。媒体处理是一项可用功能，不会因收到音视频自动调用。

## 任务接口

1. health/account_status 检查运行环境及登录。首次安装应由安装引导使用 manage-antigravity 检查官方账号并在缺登录时显示轻量窗口；后续启动任务发现确需登录时，用同一入口兜底。已登录账号直接复用。用户在官方浏览器完成授权，按官方状态读回确认后继续原任务；登录窗口不会自动重放任务。
2. create_task使用稳定request_id和当前session_id，同一请求沿用同一任务。此步骤只暂存消息或文件，不调用模型。可用plugins指定已安装Skill命令，先读取真实插件列表核对名称；消息点名和实际执行证据分别报告。已创建任务保留所选 text_only 模式，不能改 ID 改模式重置任务。
3. 用户所选调用范围明确后start_task。context支持auto/reuse/new，只能续接当前任务自己的conversation_id，不能使用全局continue。工具没有kind、领域白名单或任务分类接口；简单问答、后端、媒体或文档等都可作为用户选定的任务输入。
4. commands 必须是含全部参数和引号的完整字面命令，单条最多16384字符；python、node或powershell等程序名不能代替带参数的命令。插件转义并锚定整行；mcp_tools 只接受已独立确认的 server/tool，官方规则作用于工具级，不能限定参数。仅 capability_requests_path 中 can_grant_exactly=true 且确在任务授权内的命令可复制到下一轮 commands；该标记只表示能按字面匹配，执行前先核对实际状态和失败原因。MCP_HEADLESS_AUTHORIZATION_UNAVAILABLE 表示官方无头调用无法交互授权，当前回执没有可安全采用的精确 MCP 请求。capability_status.observed_failed_tools 仅列出观察到的失败工具名和步骤，不能通过拆分工具名推测 server/tool、编造参数或重复被拒调用。禁止全局通配、skip-permissions 和修改全局权限。
5. task_status读取进度和结果，不重复start_task。当前轮的 response_path、artifacts_path 只在实际保存成功时返回，历史已确认路径在 rounds。根据 continuation.assessment_turn 和 next_action 核对该轮输出、回应、工具事件和失败原因。可续接的轮次有两条互斥评估路径：在 start_task/continue_task 中内联传 assessment+observation，或先 assess_task，随后续接时省略这两个字段。失败、超时或取消的终态如需评估，只调用 assess_task；评估不会重新启动已停止任务。相同评估不重复计数，既有评估不能重写。已排队的原 request_id 即使在后续轮次迟到重发也只读回当前状态。不要倾倒内部推演或隐藏思考。
6. response为空也要检查 artifacts_available、artifacts_path 和 verification_incomplete；已有文件可由 Codex 取回实际验证，不因最终工具受阻就重复生成。若 continuation.next_action 为 inspect_existing_artifacts_no_replay，先检查回应及现有文件，按 assessment_required 记录必要评估，并使用已有授权范围内的其他可行步骤处理剩余事项。needs_capability 表示模型轮次尚有未完成事项，是否满足用户目标须根据实际产物核验。已有任务若确认剩余目标只需上下文文字且证据允许续接，可沿原 task_id、context=reuse 显式请求仅基于已有上下文直接完成正文，不授予新工具能力、不重放被拒调用。该续接保留原评估、模式及停止计数。纯文本成功回执中的空正文不能视为交付完成。
7. 连续两轮无改善、退步或阻塞强制停止，换会话或ID不能重置；不得编造improved。没有正常返回的失败轮以显式评估累计一次。旧回执缺少当前终态轮次时，task_status 只读投影，只有显式评估才保存该轮，历史评估和原始文件保留。单轮及空闲时间有上限，总任务最多8轮、2小时。取消只停止本任务拥有的进程，保留文件与其他会话。

## 额度和会话暂停

额度来自官方agy usage --json，按模型组和窗口判断。低于30%告知剩余量与重置时间，已授权的调用默认继续，不等待额外选择。用户明确要求时set_session_enabled可暂停或恢复本窗口CLI调用；启用仅允许调用，不会自动选任务或启动任务。额度警告及沉默都不构成暂停授权。

适用额度为0或CLI实际报告耗尽时停止；查询失败标记unknown，不伪造余额，不购买额度或切换付费API。更换账号只依用户明确要求。交付时说明实际结果路径、验证及未完成事项。

## 正式回答末尾报告额度

**仅本轮实际通过本插件的MCP或等价CLI让反重力协作处理任务时，在本轮正式交付末尾报告反重力剩余额度。** 触发范围包括本轮把任务、消息、媒体或文件交给反重力处理、继续推进已委派的任务，以及取回并实际使用反重力的新结果。仅调用create_task暂存输入而未让反重力处理、配置、登录、安装或插件管理、状态或额度查询、阅读或修改本插件代码与Skill、仅调用Codex子Agent，以及沿用前几轮已交付的结果，均不触发页脚。每轮按实际协作判断，不继承本会话前几轮的调用记录。用户明确询问额度时，在正文回答即可。

保留协作调度前和执行中必要的额度检查。交付时复用本轮正常协作流程中最后一次实际获得的额度结果（包括任务接口返回的额度），注明必要的检查时点，例如任务启动前。不要专为补页脚调用 `quota`（等价官方 `agy usage --json`），也不要为此重新派发任务。以真实返回为准，优先写本任务使用的模型组。未指定模型时分别列出已取得的模型组。同组多个限制窗口分别说明，或标明限制最严格的有效窗口。重置时间仅在实际返回时附上，不虚构总百分比或重置时间。

本轮协作没有取得可用的额度结果时，末尾如实写“反重力剩余额度：本轮未取得。” 不反复重试，不把未知报成0，也不为补齐页脚重新登录、购买额度或调用模型。低于30%的提示及默认继续、额度耗尽停止和两轮无改善停止的既定约定继续适用。
