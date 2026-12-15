# git-publisher 0.1.0 最终导入审查

## 检查范围

原创MIT插件，全部运行源码随包。当前安装清单与实际manifest/.app.json显示原GitHub插件来自OpenAI并要求连接器，本Gogs市场此前没有个人GitHub发布插件。未取得某一次历史连接失败的完整现场，不把全部回退归因于同一已证明的故障；本版移除该依赖，独立MCP与CLI共用实现，无浏览器上传分支。

实际追踪plugin.json/onboardingSkill → Skill/agents/workflow → mcp.json → main.py的14工具/stdio初始化 → publisher.engine/state/remote/sanitize/examples/ui。无隐藏Hooks、远程MCP、下载器或pip/npm依赖。系统Windows/Python/Git/Tk和厂商API为外部平台；可选gh只复用已有登录，并非依赖。

- state：原子写入、进程锁、一个多账号DPAPI库；默认位置独立于项目，错误不转明文、不清旧凭据，不批量读取其他应用密钥。
- remote：厂商固定API路径、HTTPS根地址/TLS、拒绝重定向；令牌不进argv、URL或Git持久配置，授权在单次子进程环境按origin注入；禁交互/钩子/全局配置。不暴露任意HTTP或脚本工具。
- sanitize/examples：受限源码导出，不删真实数据库/配置，不导入原.git；秘密命中只报告位置不输出正文。缺示例、不可检查文件/链接等技术拒绝无确认豁免。SQLite只取结构元数据，去除真实默认值，活动WAL拒绝，不读原业务记录；虚构seed在内存受限SQL验证并配main.py。
- engine：显式项目登记/追加AGENTS，账号和目标绑定、独立历史、首次摘要审批、后续自动更新；默认全平台、明确platforms可限本次，分项回执/读回恢复、无变化no-op。Git不强推；建仓重试始终相同owner/name唯一键，不生成后缀仓库。
- mirror：从GitHub目标派生原站或取用户提供的真实地址；README顶部条件镜像声明，非GitHub创建/可用编辑API写明确简介并读回；旧Gogs无编辑API时报告README标示与接口限制。没有批量修改其他仓库或改变市场主来源。

## 最终完整断点及依据

| ID | 状态/实际位置 | 最终触发和处理 | 所有者明确决定 |
|---|---|---|---|
| GIT-CREATE-01 | 本次新增保留；Skill首次发布、Engine.prepare/execute | 首次发布/新增仓库目标展示全部预览，等待用户批准；同operation_id/plan_hash执行 | 本次明确要求首次建仓手动确认、后续更新不重复确认 |
| GIT-UPDATE-01 | 新增授权范围，无重复审批；Skill后续段、项目AGENTS、Engine.sync | 本机登记项目明确修复完成且检查通过后主动同步；缺省全部绑定平台，明确限制按本次范围 | 本次要求不用反复提醒，随后选择修复后自动同步、无常驻监视 |
| GIT-AUTH-01 | 外部必要输入保留；onboardingSkill/setup/ui.save_login | 首次/真实过期在原生窗口登录，多平台保存复用，不在聊天或命令里传秘密 | 本次要求安装登录、多个平台并存、后续复用 |
| GIT-ACCOUNT-01 | 明确命令边界，无额外总确认；switch_account/logout | 仅按用户要求切换/退出指定身份，不清其他账号；已有repo owner/name保留，切号不等于迁仓 | 本次要求随时切号及多账号共存 |
| GIT-HISTORY-01 | 实现边界，无人工绕过；commit/Transport.push | 只传当前脱敏源码及独立后续历史；首次非空外部历史或冲突拒绝，不强推 | 本次逐项选择独立脱敏历史，保留原历史及远端分支 |
| GIT-DATA-01 | 自动技术发布门槛；sanitize/examples | 不删工作数据；排除数据库必有已检查合成示例，未知内容阻止，不设“批准忽略” | 本次要求不含数据库/账号等敏感资料且附示例数据 |
| GIT-MIRROR-01 | 已授权适配，无审批；README导出/Client.create/mirror_notice | 非GitHub明显注明“此为镜像站”及真实GitHub链接；缺链接为必要输入，不编造 | 本次新增镜像标示和GitHub原站要求 |

最终包内人工审批1类：首次发布/新增仓库目标。登录/身份选择/原站URL为外部认证或必要输入；技术拒绝不能由模型自填批准绕过。后续更新不重复审批。运行Skill明确allow_implicit_invocation=true。无删除的上游断点，待决ID为空。

## 验证与边界

真实本地bare Git模拟两个远端、实际DPAPI、隔离Tk/CLI/MCP；覆盖首次审批、并发重复、no-op、双平台/单平台后全平台同步、失败/丢响应恢复、外部提交拒绝、切号及旧预览失效、秘密/篡改/旧历史隔离、SQLite示例main.py/约束/默认值/WAL、镜像原站说明。API参数及重定向/错误由协议测试覆盖。完整结果见docs/validation.md。

本次不修改/卸载OpenAI插件、不安装本机新插件、不导入真实GitHub令牌、不建真实测试仓库、不写用户实际项目或把市场推到GitHub。市场仍只发布Gogs main。真实API写入、首次登录交互及组织权限待首次批准的真实项目验收，不能把隔离测试当实际客户端已加载。

第一版Windows、HTTPS根地址平台、SQLite自动示例；其他引擎、原始CSV、二进制等未实现格式拒绝发布，不声称已脱敏。扫描不能证明任意混淆内容绝对无秘密；未知内容保持拒绝。系统平台及远端厂商内部不声称逐行审计。代码推送不等于Release/Tag/CI或部署。
