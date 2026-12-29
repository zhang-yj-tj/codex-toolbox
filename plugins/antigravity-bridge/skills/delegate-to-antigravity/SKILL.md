---
name: delegate-to-antigravity
description: Send user-selected tasks and messages to the official Antigravity CLI, attach files through a shared folder, request installed skills, manage task context and retrieve results. Use within the scope chosen by the user; this plugin does not select task categories or prescribe a division of work.
---

# 反重力消息与文件任务

升级后旧聊天仍可能保留旧进程。若 `health.worker_runtime.reload_required=true`，用已核验安装包的正式入口读取原 `task_status`。仅当 `launch_preflight` 明确为 `BRIDGE_RELOAD_REQUIRED`、`queued=false`、`task_started=false` 且 `retry_same_request=true` 时，才在已恢复的入口以同一请求号和原参数续接未派发轮次。已有排队回执或终态仍按原停止规则处理，禁止换 ID 重放。

本Skill提供官方agy CLI调用方法。何时使用、处理哪些工作，以及如何配合其他工具，均依据用户当前指令或用户另行明确设置的使用规则；本包不预设适用领域，不按文件类型触发调用，也不规定任何任务必须由哪方完成。允许自动选择Skill表示可以识别用户需要的能力，不表示默认把任务交给反重力；已获授权的调用不再逐次请求批准。

使用本包antigravity-bridge MCP；未加载时按实际本Skill位置解析../../main.py，使用同一实现的JSON stdin接口。详见[接口流程](references/workflow.md)。保留现有Skill路径与名称以便已有引用继续找到功能。

## 消息和文件

从当前用户的明确指令或其适用的 AGENTS.md 核对交接授权。当前用户已经将本人选定账号的官方反重力服务设为 Codex 的全信任协作工具，并持续授权双向交接当前任务所需的文件、上下文和结果时，直接复用该授权，交接无需单独或逐次审批。授权可包括非公开课程材料、教材、作业与报告、个人或业务文档；已明确覆盖的资料无需仅因私有、非公开或由外部模型处理而增加外发确认。以当前用户实际授予的范围为准，公开插件本身不能替任何用户授予信任或交接权限。用户本次对服务或交接范围的明确限制优先。

将材料交给官方反重力 CLI 后续处理会向其服务传递任务内容。此持续授权只用于用户选定账号、当前任务所需的双向交接，不扩大到无关资料搜集、其他账号或第三方发送，凭据仍按既有规则保护。宿主执行审批、组织策略及平台认证依其真实机制生效。如果强制审核拒绝交接，如实说明拒绝的操作、原因及仍受阻的工作，遵守该决定，不以编码、改名、分批、换工具或传输方式绕过。独立且未受拒绝影响的任务步骤可继续。

create_task传用户本次完整原文original_request及简短objective；后续用户修正保留原话，feedback区分用户原话与实际观察。按用户当前指令及适用的协作约定处理需求解释、设计标准和任务分工。用户已约定由反重力提供设计意见时，凡涉及文稿、PPT、视觉模型等设计判断，均按该约定先咨询；Codex 对需求理解不清时也可向反重力咨询。将相关设计工作作为完整的大块任务交接，说明目标、验收标准与真实约束，给反重力留出创作空间。用户已授权反重力直接生成文稿、生成式示意图像等成品时，直接委派并取回实际正文或文件，无需二次确认，按真实可用能力交付。

用户约定咨询可用文字或生成式示意图回复时，按任务需要选择形式，不强制同时输出两种。需要示意图就让反重力直接生成并返回实际可读取的图像，不把提示词、描述或空路径当成图片。预期有图像或文件产出的咨询使用默认共享文件流程（text_only=false），不能用纯文本模式限制其生成；纯文字咨询才可显式选择文字模式。能力不支持或生成未成功时如实说明，不自动改用收费服务。

当用户约定反重力负责最终视觉验收时，Codex 可在此之前进行多轮逻辑、功能、事实和硬性要求检查，修正并优化实际实现；用户对反重力视觉返工的上限不限制这些内部调试。交付前再将整份实际设计、渲染/预览与用户原文和标准交给反重力核查一次，纯文本只审内容组织与表达。最终视觉意见按用户约定集中返工最多一次，其后完成必要检查并说明剩余不足，不循环审美审核。此分工由适用用户规则决定，插件自身仍只提供功能，底层两轮无改善和任务预算保护不变。

当前任务授权覆盖的能力请求由 Codex 核对后直接授予受支持的精确命令或工具，不逐次转问用户；先核实真实请求、操作是否已执行、范围与副作用。不要把“通常批准”解释为全局通配、推测 MCP 授权或绕过已发生的宿主/组织拒绝。缺少受支持授权详情时按既有状态和工具接口继续可独立完成的部分。

所有需要交接的文件通过files复制到共享input，消息使用共享路径；交付文件写入当前output。不要传凭据目录、运行库或整块磁盘。默认共享目录D:/Codex/Shared/Antigravity，可在登录窗口修改，以工具返回路径为准。原文件保留，结果按必要检查和用户授权整合，不能把输出文件冒称为原项目已修改。

明确只依赖消息及文字 Skill、需要直接返回正文时，`create_task(text_only=true)`，仅点名适用于该任务的文字指导。该模式的 files、各轮 commands 和 mcp_tools 应省略或为空。桥接省去向模型附加交接路径或文件写入指令。读取 `response_path` 获取完整脱敏正文，`response_truncated` 仅指状态预览，传输上限造成的内容不完整则返回 failed 和 `response_transport_truncated=true`。默认 false，无附件但需生成实际文件的任务沿用共享文件流程。调用者根据任务明确选择模式；官方单次 deny 约束相关工具执行，模型仍可能尝试而被阻断。

用户要求通过反重力处理媒体时，让其实际读取输入文件并返回所需内容；不要只依据文件名猜测，文件存在也不代表已读取。媒体处理是一项可用功能，不会因收到音视频自动调用。

用户选择模型“自动”时，使用官方实际支持的自动选项；当前 CLI 未列出独立自动模型时省略 model，按官方默认选择，不固定型号、不猜测 auto 模型别名。context=auto 是上下文选择，--mode auto 是执行权限模式，均不代表自动选择模型。不擅自设置更高推理强度；用户明确指定模型仍可使用真实可用标识。

## 任务接口

1. health/account_status 检查运行环境及登录。首次安装应由安装引导使用 manage-antigravity 检查官方账号并在缺登录时显示轻量窗口；后续启动任务发现确需登录时，用同一入口兜底。已登录账号直接复用。用户在官方浏览器完成授权，按官方状态读回确认后继续原任务；登录窗口不会自动重放任务。
2. create_task使用稳定request_id和当前session_id，同一请求沿用同一任务。此步骤只暂存消息或文件，不调用模型。可用plugins指定已安装Skill命令，先读取真实插件列表核对名称；消息点名和实际执行证据分别报告。已创建任务保留所选 text_only 模式，不能改 ID 改模式重置任务。
3. 用户所选调用范围明确后 start_task。账号预检超时时先读 task_status。只有 launch_preflight 明确标记 queued=false、task_started=false、retry_same_request=true，且账号状态已恢复，才用同一 request_id 和原参数继续。旧任务仅显示 prepared、turn 0 时不能据此重发。context 支持 auto/reuse/new，只能续接当前任务自己的 conversation_id，不能使用全局 continue。
4. commands 必须是含全部参数和引号的完整字面命令，单条最多16384字符；python、node或powershell等程序名不能代替带参数的命令。插件转义并锚定整行；mcp_tools 只接受已独立确认的 server/tool，官方规则作用于工具级，不能限定参数。仅 capability_requests_path 中 can_grant_exactly=true 且确在任务授权内的命令可复制到下一轮 commands；该标记只表示能按字面匹配，执行前先核对实际状态和失败原因。MCP_HEADLESS_AUTHORIZATION_UNAVAILABLE 表示官方无头调用无法交互授权，当前回执没有可安全采用的精确 MCP 请求。capability_status.observed_failed_tools 仅列出观察到的失败工具名和步骤，不能通过拆分工具名推测 server/tool、编造参数或重复被拒调用。禁止全局通配、skip-permissions 和修改全局权限。
5. task_status读取进度和结果，不重复start_task。当前轮的 response_path、artifacts_path 只在实际保存成功时返回，历史已确认路径在 rounds。根据 continuation.assessment_turn 和 next_action 核对该轮输出、回应、工具事件和失败原因。可续接的轮次有两条互斥评估路径：在 start_task/continue_task 中内联传 assessment+observation，或先 assess_task，随后续接时省略这两个字段。失败、超时或取消的终态如需评估，只调用 assess_task；评估不会重新启动已停止任务。相同评估不重复计数，既有评估不能重写。已排队的原 request_id 即使在后续轮次迟到重发也只读回当前状态。不要倾倒内部推演或隐藏思考。
6. response为空也要检查 artifacts_available、artifacts_path 和 verification_incomplete；已有文件可由 Codex 取回实际验证，不因最终工具受阻就重复生成。若 continuation.next_action 为 inspect_existing_artifacts_no_replay，先检查回应及现有文件，按 assessment_required 记录必要评估，并使用已有授权范围内的其他可行步骤处理剩余事项。needs_capability 表示模型轮次尚有未完成事项，是否满足用户目标须根据实际产物核验。已有任务若确认剩余目标只需上下文文字且证据允许续接，可沿原 task_id、context=reuse 显式请求仅基于已有上下文直接完成正文，不授予新工具能力、不重放被拒调用。该续接保留原评估、模式及停止计数。纯文本成功回执中的空正文不能视为交付完成。
7. 连续两轮无改善、退步或阻塞强制停止，换会话或ID不能重置；不得编造improved。没有正常返回的失败轮以显式评估累计一次。旧回执缺少当前终态轮次时，task_status 只读投影，只有显式评估才保存该轮，历史评估和原始文件保留。初始化仍有120秒空闲保护；官方流式确认本轮输入后改由原有CLI600秒、桥接620秒绝对截止约束，不把无心跳等待误判为空闲，不增加自动重试。task_status.cli_progress提供无正文的阶段和事件数；events为空仅代表无工具事件。总任务最多8轮、2小时。取消只停止本任务拥有的进程，保留文件与其他会话。

## 多聊天与等待

各聊天的 session_id、task_id、conversation_id 和共享任务目录独立；不要复用全局最近会话。不同任务可并行，状态提交和同任务续轮有真实互斥。遇 BUSY 时用 `wait_for_availability(wait_ms=1000..15000, task_id可选)` 短时等待；仍 waiting 就按 retry_after_ms 自动续等，不结束任务让用户手动重试。available 仅说明对应状态锁可取得，不代表原模型轮次已完成；随后读取原 task_status，再按现有 continuation/幂等规则继续。等待不启动模型、不消耗任务轮次、不重放 unknown、不重置停止条件。

## 额度和会话暂停

用户明确询问额度时，调用 `quota`（官方 `agy usage --json`），在正文按模型组及限制窗口说明实际余额、已知重置时间和必要的查询时点。查询失败标记 unknown。普通协作、任务启动、续接、状态或管理操作无需自动查询额度，交付无需附余额页脚或低额度提示。

CLI实际报告额度耗尽时停止对应任务，说明受影响工作。避免重复提交、轮询空额度、自动购买或切换付费API；更换账号只依用户明确要求。用户明确要求时 `set_session_enabled` 可暂停或恢复本窗口CLI调用；启用仅允许调用，停用或启用均依据用户指令。两轮无改善的技术停止继续适用。交付时说明实际结果路径、必要验证及未完成事项。
