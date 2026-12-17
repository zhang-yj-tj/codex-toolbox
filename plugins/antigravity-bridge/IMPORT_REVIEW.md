# antigravity-bridge 0.1.3：正式回答额度说明

所有者明确要求：当前对话调用过反重力，正式回答最后说明剩余额度。实际审查两份运行Skill、消息流程引用、main.py quota工具说明及原quota/Runner实现；仅增加输出规则与工具描述，复用既有只读官方usage接口，不增加任务选择、常驻任务、登录、写操作或外部服务。

AG-QUOTA-REPORT-01：新增交付说明，不是人工审批。当前对话实际调用后持续适用，文件编辑不算调用；正式答复前一次真实查询，同交付流程已有最后操作后的查询可复用；按组/窗口报告，不虚构总百分比/重置时间，失败标未知，不强制登录或反复查询。AG-QUOTA-LOW-01 / ZERO-01、LOGIN/PLUGIN/CONTEXT/PROGRESS/CAPABILITY等既有边界及所有者决定不变；不引入Codex/反重力分工。

新增/删除人工审批0，待决0；两份Skill继续allow_implicit_invocation=true。更新仅发布既有Gogs市场，不更新本机安装、缓存、账号或全局AGENTS。指令约束模型交付，不声称宿主会机械注入回复。版本与内容锁一起更新，验证结果见VALIDATION.json。旧审查保留如下。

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
