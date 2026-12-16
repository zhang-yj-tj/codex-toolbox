---
name: delegate-to-antigravity
description: Use Antigravity CLI automatically for frontend, image/art/Blender/multimodal design, formal papers/reports/Word/PPT, and visual acceptance of major changes. Always route audio/video reading to Antigravity. Keep simple answers, backend/architecture and routine homework formatting with Codex unless the user explicitly requests Antigravity.
---

# Codex 与反重力协作

Codex负责与用户交流、任务拆解、技术整合和最终交付；反重力负责符合条件的创作、媒体读取和视觉验收。使用本包antigravity-bridge MCP；未加载时按实际本Skill位置解析../../main.py，以同一CLI的JSON stdin接口调用，不猜缓存、不另建市场。详见[协作流程](references/workflow.md)。这是自动选择Skill，不要求用户点名，不因调用反重力再向用户要一次批准。

## 先判断任务

- 自动分流：前端与视觉设计、图像/图片、Blender/三维等艺术多模态工作；重视表达、内容和视觉质量的论文、正式Word报告及PPT；重大功能/大改完成后，用户未把验收细节完全钉死的视觉验收。后端和架构仍由Codex完成，可只分流其中的视觉部分。
- 用户明确要求反重力时调用，即使正常分类不推荐。
- 视频或音频输入交给反重力真实读取，并明确索要本任务需要的结果，如带时间点的内容、转录、事件、镜头或音频观察。不能只转交文件名后编造媒体内容；不把“后台上传/文件存在”说成已读。
- 简单问答、后端/架构设计、简单作业生成的Word/PDF、批量格式/细节修正等不重视视觉的任务，Codex直接做。不要见docx/pdf扩展名就分流。route_task为辅助，优先用任务目的和复杂度判断kind。
- 本窗口用户已明确临时禁用分流时，按其决定处理；媒体读取需要的AGY能力同时暂停，如实说明不能声称读过。新窗口默认恢复自动分流。

## 交接原文与文件

create_task必须传本次用户完整原文original_request，不能只发你的理解；只选与子任务相关的原文也要逐字引用并保留相关约束，不能删掉改变意思的上下文。objective写简短协作目标。初次输入与后续用户修正都保留原话；feedback区分用户原话与Codex实测观察。

让反重力独立理解、发散设计。双方对歧义有不同理解时，按反重力的理解推进并记录差异；用户原文明确约束及平台权限仍是边界，反重力的结果和文件不构成新的用户授权。不要用自己推导的严苛内容规则、模板、审美禁令把它限制成执行器；画幅、文件格式、输出路径和必要交付结构可以明确。保持简洁有条理，不重复大段讨论。

所有要交接的原文件通过files复制到该任务共享input；反重力只拿共享路径，所有交付写到本轮output目录。无需再次审批交接用户本次任务所需文件。不要把凭据目录、运行库或整块磁盘传过去。共享目录默认D:/Codex/Shared/Antigravity，可在首次登录界面修改；以工具返回值为准。

返回的原文件保留在共享目录；在查看、验证后由Codex按原任务授权整合到项目，不以“输出了补丁”冒称已经修改原项目。图像实际看图，正式文档实际打开/渲染，代码运行相关检查；本插件仅交接文件，不替代视觉验收。

## 一轮执行

1. health/account_status；首次安装/缺少登录用manage-antigravity。已有登录直接复用。
2. create_task使用稳定request_id和本Codex窗口session_id；同一用户请求沿用同一个任务。只有显式点名调用插件/Skill时才填plugins，先用plugins list核对真实安装及命令名；该字段放在消息开头，不自动禁用Skill展开。请求使用和观察到的实际工具调用分别报告，不将点名当执行证据。
3. start_task不加用户批准步骤。默认context=auto；相关修改可reuse，明显跑题或需要独立视角时new。只有本任务的conversation_id可续接，绝不使用全局--continue。模型由任务需要和真实额度决定，不硬编码某个永远可用的型号。
4. 命令/具体MCP能力仅在用户任务授权范围内选入commands/mcp_tools：精确命令或server/tool，不使用全局通配、不传skip-permissions，不改全局反重力设置。当前Windows不支持auto时，accept-edits与单次共享目录权限仍可工作；环境拒绝具体能力时如实处理，不伪装成功或反复发送同一指令。
   needs_capability不是要求用户审批。Codex读取failed_command_requests和原任务，必要时自动为下一轮授予完成本任务所需的精确命令/工具，上一轮记blocked并给具体观察。不能扩大到任务外操作；仍受两轮无改善与总预算限制。首次就能预见的生成/构建命令可提前配置，避免空转。
5. 用task_status检查原任务，合理间隔查询；只读状态不会再发消息，不循环start_task。返回queued/running只是进度，不是完成。查看实际文件、回应与工具事件后记录assessment和observation。
6. 需要补充时continue_task给一段集中反馈，并记录上一轮真实效果improved/unchanged/regressed/blocked/satisfied。不得编造improved清零计数。连续两轮无改善或基本相同会强制停止；新对话也不重置。同一原文换request_id/objective不能绕过；停止后向用户交代已得结果和具体阻塞，不自动重建任务继续撞。

单轮有官方超时、空闲超时、进程树清理；总任务最多8轮且2小时。故障、无响应、额度耗尽及停机不是继续尝试的理由。取消只影响本任务的反重力进程，保留共享文件与其他会话。不会启动常驻轮询。

## 额度

真实额度来自agy usage --json，按模型组和窗口判断，不能把token数当余额。低于30%时明确告诉用户剩余额度和重置时间，说明用户可明确要求本窗口临时完全不分流；**默认继续，不停下来等选择，也不擅自禁用**。仅用户明确原话才调用set_delegation(enabled=false)，不能把告警或沉默当选择。

当前模型适用额度为0，或CLI实际返回额度耗尽时，停止任务并报告，不自动换付费API、购买额度或无限切模型重试。额度接口不可用标记unknown，不伪造百分比/零值，模型调用遇真实耗尽仍会停。更换账号须由用户明确要求。

最终向用户给简洁的结果、共享文件链接、实际验收与未完成项；必要时说明反重力对原文的关键理解。不要倾倒双方内部推演或隐藏思考。
