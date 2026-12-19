# 文件与任务接口

ENTRY是插件根main.py。Windows/Python3.11+、官方agy CLI1.5.29已测；零pip/npm运行依赖。MCP提供13个工具，JSON CLI复用同一实现。

```json
{"name":"create_task","arguments":{"original_request":"用户本次完整原话","objective":"执行用户所选任务并返回结果","request_id":"同一请求稳定ID","session_id":"当前Codex窗口ID","files":["D:/example/source.docx"]}}
```

CLI：python ENTRY --request REQUEST.json；或--request-stdin读取一份JSON。首次登记不会调用模型。start_task(task_id,request_id)快速返回队列状态；task_status读进度。没有固定sleep轮询器或无限重试。结果中response_path、artifacts_path为共享文件；工具内长内容/清单被明确截断时可读对应文件，不将截断当不存在。

共享根下task_id/input存不可变输入副本；user-request.txt保留原文，handoff.json有完整清单；output/turn-N存实际交付，turn-N-request.txt和turn-N-response.txt记录可见交流，不记录模型隐藏推演。已有共享文件不自动清理；任何链接/目录联接在复制和输出枚举时拒绝。单文件1GiB、总输入2GiB、10000文件；输入文件夹跳过.git、凭据、node_modules等运行目录，不把它们交给模型。明确单独选中的凭据文件拒绝。

任务上下文只从本任务已有会话续接，auto遇卡顿/长会话可新建；改变会话不会重置无改善计数。同一Codex窗口下同一原始请求不因新ID再开任务。新的人类请求可以开新任务，模型不能通过改写用户原话伪造新请求。

每次反馈先真实看图/读文件/检查结果。assess_task供只评估不续聊；continue_task可评估并发送下一轮。相同评估重复请求复用，已有评估不能被改写清零；相同文字+相同文件摘要会自动计为无改善，视觉效果不变但字节变化时由Codex根据证据判定。总轮数和时限仍是硬上限，不保证任何任务在上限内完成。

新调用使用--input-format stream-json通过stdin传消息，避免Windows命令行长度限制；输出只保留最终回应、数值usage、真实工具名和状态。AGY的OAuth缓存仍由官方CLI管理；不传Codex的API密钥环境变量。这里的共享与单次权限是文件交接范围，不能冒充完整OS沙箱。

参考：[官方Headless](https://antigravity.google/docs/cli/headless/)、[执行模式](https://antigravity.google/docs/cli/modes/)、[官方额度](https://antigravity.google/docs/cli/commands/usage/)、[权限](https://antigravity.google/docs/permissions/)。

调用范围来自用户指令，本接口不分类任务、不按媒体扩展名触发。create_task不调用模型；start_task执行已选任务。旧route_task和kind/explicit_request已删除；set_session_enabled提供会话暂停/恢复，恢复只允许后续调用，不自行启动。


## needs_capability 的两种互斥续接

先实际读取 task_status、文件及失败请求，再任选一种，不能混用：

```json
{"name":"continue_task","arguments":{"task_id":"TASK","request_id":"turn-2","context":"reuse","assessment":"blocked","observation":"真实前轮只读命令被拒绝，输出已检查","feedback":"按同一授权继续","commands":["Get-Content -LiteralPath \"D:/shared/input/example.txt\""]}}
```

或者先调用 assess_task(task_id,assessment="blocked",observation="真实观察")，然后调用以下请求，省略 assessment 和 observation：

```json
{"name":"start_task","arguments":{"task_id":"TASK","request_id":"turn-2","context":"reuse","feedback":"按同一授权继续","commands":["Get-Content -LiteralPath \"D:/shared/input/example.txt\""]}}
```

commands 是完整命令，不是程序前缀；上述命令不会授权其他路径、不同引号、额外参数或拼接命令。Windows 的全行匹配见[官方权限说明](https://antigravity.google/docs/permissions/)。桥接转义并锚定字面命令，不放宽全局权限。单条16384字符，失败命令超过工具展示长度时读取 capability_requests_path；标为不可精确授权的脱敏请求不能直接执行。

已有产物时，artifacts_available=true；最终校验受阻会显示 verification_incomplete=true，即使 response 为空也能读取 artifacts_path 中的文件。两轮没有改善仍强制停止，不通过换ID、会话或重新生成绕过。

只有本轮实际进行反重力任务协作（包括继续推进已委派任务或取回并使用新结果）时，在本轮正式交付末尾报告实际剩余额度。配置、安装、插件管理、状态或纯额度查询、代码或Skill阅读修改、仅Codex子Agent协作和旧轮调用均不触发页脚。显式额度问题在正文回答。复用本轮正常协作流程中最后一次实际取得的额度，按模型组/限制窗口展示并注明必要的检查时点；无结果就写本轮未取得，不专为页脚查询quota或派发任务。具体规则见上级Skill的“正式回答末尾报告额度”。
