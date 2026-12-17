---
name: delegate-to-antigravity
description: Send user-selected tasks and messages to the official Antigravity CLI, attach files through a shared folder, request installed skills, manage task context and retrieve results. Use within the scope chosen by the user; this plugin does not select task categories or prescribe a division of work.
---

# 反重力消息与文件任务

本Skill提供官方agy CLI调用方法。何时使用、处理哪些工作，以及如何配合其他工具，均依据用户当前指令或用户另行明确设置的使用规则；本包不预设适用领域，不按文件类型触发调用，也不规定任何任务必须由哪方完成。允许自动选择Skill表示可以识别用户需要的能力，不表示默认把任务交给反重力；已获授权的调用不再逐次请求批准。

使用本包antigravity-bridge MCP；未加载时按实际本Skill位置解析../../main.py，使用同一实现的JSON stdin接口。详见[接口流程](references/workflow.md)。保留现有Skill路径与名称以便已有引用继续找到功能。

## 消息和文件

create_task传用户本次完整原文original_request及简短objective；后续用户修正保留原话，feedback区分用户原话与实际观察。双方回应都是待核对的任务结果，不预设哪一方的解释优先；按用户明确要求执行。不添加任务分配、领域限制或创作风格模板。

所有需要交接的文件通过files复制到共享input，消息使用共享路径；交付文件写入当前output。不要传凭据目录、运行库或整块磁盘。默认共享目录D:/Codex/Shared/Antigravity，可在登录窗口修改，以工具返回路径为准。原文件保留，结果经检查后再按用户授权整合，不能把输出文件冒称为原项目已修改。

用户要求通过反重力处理媒体时，让其实际读取输入文件并返回所需内容；不要只依据文件名猜测，文件存在也不代表已读取。媒体处理是一项可用功能，不会因收到音视频自动调用。

## 任务接口

1. health/account_status检查运行环境及登录；首次安装或缺登录用manage-antigravity，已有账号直接复用。
2. create_task使用稳定request_id和当前session_id，同一请求沿用同一任务。此步骤只交接文件，不调用模型。可用plugins指定已安装Skill命令，先读取真实插件列表核对名称；消息点名和实际执行证据分别报告。
3. 用户所选调用范围明确后start_task。context支持auto/reuse/new，只能续接当前任务自己的conversation_id，不能使用全局continue。工具没有kind、领域白名单或任务分类接口；简单问答、后端、媒体或文档等都可作为用户选定的任务输入。
4. commands 必须是含全部参数和引号的完整字面命令，单条最多16384字符；python、node或powershell等程序名不能代替带参数的命令。插件转义并锚定整行；mcp_tools 只给精确 server/tool，不用全局通配、skip-permissions，也不改全局设置。needs_capability 的 capability_requests_path 保存完整脱敏请求；仅 can_grant_exactly=true 且确在任务授权内的命令可复制到下一轮 commands，不能把已脱敏或截断的文本冒充精确授权。
5. task_status读取进度和结果，不重复start_task。查看实际文件、回应和工具事件后，每轮评估二选一：在 start_task/continue_task 中内联传 assessment+observation；或先 assess_task，随后 start_task/continue_task 必须省略这两个字段。两条路径互斥，不重写已记录评估；读取 continuation.next_action 决定下一步。不要倾倒内部推演或隐藏思考。
6. response为空也要检查 artifacts_available、artifacts_path 和 verification_incomplete；已有文件可由 Codex 取回实际验证，不因最终命令受阻就重复生成。needs_capability 不等于文件无效，也不证明已有文件已验收。
7. 连续两轮无改善、退步或阻塞强制停止，换会话或ID不能重置；不得编造improved。单轮及空闲时间有上限，总任务最多8轮、2小时。取消只停止本任务拥有的进程，保留文件与其他会话。

## 额度和会话暂停

额度来自官方agy usage --json，按模型组和窗口判断。低于30%告知剩余量与重置时间，已授权的调用默认继续，不等待额外选择。用户明确要求时set_session_enabled可暂停或恢复本窗口CLI调用；启用仅允许调用，不会自动选任务或启动任务。额度警告及沉默都不构成暂停授权。

适用额度为0或CLI实际报告耗尽时停止；查询失败标记unknown，不伪造余额，不购买额度或切换付费API。更换账号只依用户明确要求。交付时说明实际结果路径、验证及未完成事项。

## 正式回答末尾报告额度

当前对话只要实际通过本插件的MCP或等价CLI调用过反重力，正式回答的最后就要补充反重力剩余额度；当前对话后续的正式答复也沿用此要求。只编辑本插件文件或阅读说明不算调用，不把其他聊天的使用记录当成本对话的调用。

正式回答前用 `quota`（等价官方 `agy usage --json`）查询一次。若本次交付流程在最后一次反重力操作后已经查过，可直接使用该结果，不为同一交付重复查询。以工具实际返回为准，优先写本任务使用的模型组；未指定模型时分别列出查询返回的模型组。多个模型组不合并成虚构的总百分比；同组多个限制窗口分别说明，或标明限制最严格的有效窗口。重置时间仅在查询返回时附上，不推算或编造。

最后一行可写为“反重力剩余额度：模型组A xx%；模型组B yy%。”，百分比必须替换为真实结果。查询失败、返回空或无法判定时，最后写“反重力剩余额度：暂无法查询。”；保留已完成成果，不反复重试、不把未知报成0，也不为补齐这一行重新登录、购买额度或调用模型。本规则只增加交付说明，不改变任务分工、暂停授权、低于30%默认继续和额度耗尽停止的既定约定。
