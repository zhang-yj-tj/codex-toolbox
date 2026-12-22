# 文件与任务接口

0.1.12区分初始化空闲和已接收本轮输入后的结果等待：仅在真实stream-json `user_input DONE` 后使用既有单轮总截止，不增加重试或放宽权限。`task_status.cli_progress`包含阶段及事件数，`transport_diagnostics`仅包含字节、行、事件计数与相对时间。没有工具事件不代表CLI没有初始化；旧回执没有接收事件时不得补造确认。收到中间ERROR步骤后不提前认定最终失败，仍按最终result、实际产物和硬截止判断。

ENTRY是插件根main.py。Windows/Python3.11+、官方agy CLI1.5.29已测；零pip/npm运行依赖。MCP提供13个工具，JSON CLI复用同一实现。

调用以用户本人当前指令或适用 AGENTS.md 中的交接授权为依据。已将本人选定账号的官方反重力服务设为 Codex 的全信任协作工具并持续授权双向交接时，直接交接当前任务所需的材料、上下文和结果，无需单独或逐次审批；包括明确覆盖的非公开课程材料、教材、作业/报告、个人或业务文档，无需仅因材料非公开或服务远端处理增加外发确认。create_task 只在本机暂存输入，start_task/continue_task 才会让官方 CLI 向服务提交任务内容；从共享输出取回实际结果也是同一任务的交接。公开插件没有替用户授予信任或权限的能力，不能使用其他用户的授权。宿主审批、组织限制和平台认证依其真实机制生效。审核拒绝时如实记录并停止受拒操作，不通过改名、编码、拆分、切换 CLI/MCP 或其他传输方式绕过。

```json
{"name":"create_task","arguments":{"original_request":"用户本次完整原话","objective":"执行用户所选任务并返回结果","request_id":"同一请求稳定ID","session_id":"当前Codex窗口ID","files":["D:/example/source.docx"]}}
```

CLI：python ENTRY --request REQUEST.json；或--request-stdin读取一份JSON。首次登记不会调用模型。start_task(task_id,request_id)快速返回队列状态；task_status读进度。没有固定sleep轮询器或无限重试。结果中response_path、artifacts_path为共享文件；`response_truncated` 表示状态中的正文预览受限，完整脱敏正文保存在 response_path。CLI 单行 1 MiB 或总输出 8 MiB 的传输上限触发时返回 failed、`response_transport_truncated=true` 和实际错误，当前轮没有已核实的完整回应文件，不自动重发。

咨询回复可按任务需要选择文字或实际生成的示意图，不要求两者同时输出；需要图像或文件时使用默认共享文件流程，取回真实产物。仅依赖已有消息、上下文及文字 Skill、无需图像或其他文件产出的任务，可在创建时显式选择文字模式。

```json
{"name":"create_task","arguments":{"original_request":"请根据这段合成文字写一份短篇脚本","objective":"在回应中返回完整文字脚本","request_id":"text-request","session_id":"当前Codex窗口ID","text_only":true}}
```

`text_only` 默认 false，旧请求的摘要保持兼容，无附件不能推断该任务属于文字模式。为当前任务选用的文字 Skill 可继续通过 `plugins` 指定。文字模式拒绝非空 `files` 和各轮 `commands`、`mcp_tools`，省去向模型发送交接目录、清单、写文件指令，要求直接返回完整正文。持久的本地任务目录继续保存原文、回应、事件及空/已有产物清单，供审计和读回。其单次 session settings 使用官方 `mcp(*)`、`command(*)`、`read_file(*)`、`write_file(*)`、`read_url(*)`、`execute_url(*)` deny 约束执行。CLI 没有已确认的单次隐藏工具开关，模型仍可能尝试这些工具。成功但未返回非空正文时标记失败。模式选择是任务输入的一部分，同一任务或同一原文工作流更换 request_id 后仍不可改模式，双向冲突均返回 `REQUEST_CONFLICT` 并保留原任务和停止计数。

共享根下task_id/input存不可变输入副本；user-request.txt保留原文，handoff.json有完整清单；output/turn-N存实际交付，turn-N-request.txt和turn-N-response.txt记录可见交流，不记录模型隐藏推演。已有共享文件不自动清理；任何链接/目录联接在复制和输出枚举时拒绝。单文件1GiB、总输入2GiB、10000文件；输入文件夹跳过.git、凭据、node_modules等运行目录，不把它们交给模型。明确单独选中的凭据文件拒绝。

任务上下文只从本任务已有会话续接，auto遇卡顿/长会话可新建；改变会话不会重置无改善计数。同一Codex窗口下同一原始请求不因新ID再开任务。新的人类请求可以开新任务，模型不能通过改写用户原话伪造新请求。

根据实际回应和必要的文件检查提供反馈。用户约定由反重力承担设计咨询、审核与返工时，整块交接设计任务，交付前让反重力根据实际可见产物和用户标准评审一次，必要时集中返工一次。Codex 完成基本文件可用性、关键事实、必要功能及安全检查。assess_task供只评估不续聊；continue_task可评估并发送下一轮。相同评估重复请求复用，已有评估不能被改写清零；相同文字+相同文件摘要会自动计为无改善，视觉判断按当前用户约定及真实证据记录。总轮数和时限仍是技术硬上限。

0.1.10 起，`continuation.assessment_turn` 是当前可评估轮的编号，排队和运行态尚无可评估轮。每个真正排队的轮次单独定稿，即使准备失败、CLI 抛错、取消或worker失联。当前 `response_path` 仅指实际保存的本轮回应，`artifacts_path` 仅指实际核验保存的本轮清单；历史已确认路径在 `rounds`。没有清单或目录内容无法核实时保留 `verification_incomplete`。失败、超时或取消轮的 `next_action=assess_task` 只允许记录证据和停止计数，不会继续调用模型。未正常返回的失败轮由显式评估计数，两个连续无改善轮仍触发 `stopped_no_progress`，历史轮保留实际状态。旧缺尾行回执会在查询期间只读投影当前终态，只有显式评估才能保存该行和评估，既有评估不覆盖。

真实进入排队的稳定请求 ID 与完整意图摘要同轮落盘。原 ID 的相同请求即使稍后才返回，也只读回当前任务状态，改变内容返回 `REQUEST_CONFLICT`。认证等条件未启动轮次时不伪造已排队回执。0.1.11 起普通任务不再执行额度预检；旧版因该预检停止且从未排队的请求仍无成功排队回执。旧版只兼容仍能从已保存回执明确识别的请求 ID，未知历史 ID 不推定为成功或重新提交。原有空闲/单轮时限和官方权限约束继续适用。

新调用使用--input-format stream-json通过stdin传消息，避免Windows命令行长度限制；输出只保留最终回应、数值usage、真实工具名和状态。AGY的OAuth缓存仍由官方CLI管理；不传Codex的API密钥环境变量。这里的共享与单次权限是文件交接范围，不能冒充完整OS沙箱。

参考：[官方Headless](https://antigravity.google/docs/cli/headless/)、[执行模式](https://antigravity.google/docs/cli/modes/)、[官方额度](https://antigravity.google/docs/cli/commands/usage/)、[权限](https://antigravity.google/docs/permissions/)。

调用范围来自用户指令，本接口不分类任务、不按媒体扩展名触发。create_task不调用模型；start_task执行已选任务。旧route_task和kind/explicit_request已删除；set_session_enabled提供会话暂停/恢复，恢复只允许后续调用，不自行启动。


## 已捕获精确命令的两种互斥续接

先实际读取 task_status、文件及失败请求，再任选一种，不能混用：

```json
{"name":"continue_task","arguments":{"task_id":"TASK","request_id":"turn-2","context":"reuse","assessment":"blocked","observation":"真实前轮只读命令被拒绝，输出已检查","feedback":"按同一授权继续","commands":["Get-Content -LiteralPath \"D:/shared/input/example.txt\""]}}
```

或者先调用 assess_task(task_id,assessment="blocked",observation="真实观察")，然后调用以下请求，省略 assessment 和 observation：

```json
{"name":"start_task","arguments":{"task_id":"TASK","request_id":"turn-2","context":"reuse","feedback":"按同一授权继续","commands":["Get-Content -LiteralPath \"D:/shared/input/example.txt\""]}}
```

commands 是完整命令，不是程序前缀；上述命令不会授权其他路径、不同引号、额外参数或拼接命令。Windows 的全行匹配见[官方权限说明](https://antigravity.google/docs/permissions/)。桥接转义并锚定字面命令，不放宽全局权限。单条16384字符，失败命令超过工具展示长度时读取 capability_requests_path；标为不可精确授权的脱敏请求不能直接执行。

## 无法交互授权的 MCP 工具

官方无头模式对需要交互授权的 MCP 调用可能自动拒绝（包括退出码0），且实际拒绝信息可能只给出权限种类和 `mcp(<target>)` 占位。task_status 对该情况返回 `needs_capability`、`MCP_HEADLESS_AUTHORIZATION_UNAVAILABLE` 和 `capability_status`。`headless_prompt_supported=false`、`can_grant_exactly=false`、`model_turn_completed=false` 表明当前回执无精确 MCP 授权请求且模型轮次的请求目标尚未完成，即使 CLI 本身已退出也可能存在未完成的工具操作。`observed_failed_tools` 只包含实际观察到的失败工具名及步骤，不能证明哪条调用被权限拒绝。同轮捕获的命令请求仍单独保留，其中 can_grant_exactly 只描述字面命令、不能证明命令未执行或被拒绝。`mcp_tools` 仅接收已独立核实的 server/tool，权限为官方工具级规则，无法约束调用参数。不要猜测下划线分隔、伪造授权目标、修改全局配置或重放被拒调用。

已有产物时，artifacts_available=true；最终校验受阻会显示 verification_incomplete=true，即使 response 为空也能读取 artifacts_path 中的文件。`continuation.next_action=inspect_existing_artifacts_no_replay` 时先由宿主实际检查文件，按 `assessment_required` 记录所需评估。如果已足够就整合交付，剩余事项可使用任务授权内独立可行的途径处理。旧任务的相同拒绝会在状态查询时显示这一诊断，不改写原任务或已记录评估。两轮没有改善仍强制停止，不通过换ID、会话或重新生成绕过。

已有任务首轮受阻、确认剩余事项只需要文字时，先检查其实际回应/产物及评估。依据证据使用原 task_id 和 `context: "reuse"`，反馈明确要求只使用已有上下文、直接返回正文，省略 commands/mcp_tools。按评估规则提交本轮请求，保留先前模式、回执与停止计数。续接请求只执行这一已授权的文字工作，禁止自动重放被拒工具。若工具确属任务必要而无法执行，就保留真实 `needs_capability` 回执。

普通协作无需查额度或报告余额。用户明确查询时调用quota，在正文按模型组、限制窗口和已知重置时间回答实际值，未知标记unknown。CLI实际报告额度耗尽时停止对应任务，保留原回执及产物。具体规则见上级Skill的[额度和会话暂停](../SKILL.md#额度和会话暂停)。
