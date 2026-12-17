# owner-ops 0.1.2：打开问题修复复核

Issue #9：超过短命令安全长度自动走 SSH stdin，兼容中文旧编码错误，计划/读回/幂等边界保留。

所有者本次明确要求修复全部打开 Issue，实测修复后关闭；既有自动反馈、凭据复用、Gogs-only main 规则适用。逐项重新追踪修改入口、对应 Skill、MCP/CLI、状态与实际传输。

| ID | 最终处理与触发条件 |
|---|---|
| OPS-PUBLIC-SSO-01 | 公网逐服务既定SSO决定、未决定询问；内网无SSO不变 |
| OPS-DATA-01 | 具体对象/操作已授权直接执行，未授权数据或范围变化先确认 |
| OPS-AUTH-INPUT-01 | 共享既有凭据，缺失/确实失效才输入；主机信任和密钥边界不变 |
| OPS-MISSING-INPUT-01 | 必要设备/对象/目录输入保留，不增加批准 |
| OPS-IFRAME-01 / OPS-SETUP-01 | 既定内嵌检查及明确安装请求规则保留；本次不改路由/服务或安装 |
| OPS-STDIN-01 | 长脚本改走独立SSH stdin，无远端脚本文件；原计划/主机/读回/unknown不重放不变，技术上限在准备时检查 |

新增人工审批0，删除人工审批0，未决项0。上述保留/技术调整均依据现有所有者决定和本次修复目标，不推断未来审批移除。所有运行 Skill 继续 allow_implicit_invocation=true。本次无新第三方依赖、常驻服务、全局权限或本机安装/缓存更改；发布只到既有 Gogs main。原完整审查和来源保留如下，当前变更与真实/夹具验收见 docs/open-issues-20261217.md。

# owner-ops 0.1.1：仓库所有者地址修正

所有者已将项目转入个人账号zhang-yj，本版本将本包仓库/市场/Issue的可执行地址改为该账号名下；不创建仓库、不改认证权限或既定人工断点、不安装本机。固定第三方来源与原始证据保留，历史加密标识仅用于读取原凭据，不能成为网络目标。所有运行Skill的主动选择策略与既定确认条件保持。

ADDR-OWNER-01：地址变更由本次明确迁移要求授权；最终没有新增/删除人工审批。入口仍为既有Skill/MCP/脚本，仅Git发布器与导入器增加同账号旧凭据的只读兼容。版本与内容摘要同步更新；迁移验证见仓库docs/owner-migration.md。

# 我的运维工具箱 0.1.0 最终包审查

本包为原创 Windows x64 / CPython 3.12 stdio MCP + 四份自动选择 Skill。发布目标为本市场的 Gogs main；不发布个人设备清单、地址、账户、密钥路径、真实日志和盘点结果。不增加远端代理服务，不部署新管理网页。私有清单独立于版本，所有 Skill 共用当前 Windows 用户的 DPAPI 凭据。

## 实际检查覆盖

| 入口 | 已读与追踪 | 范围/限制 |
|---|---|---|
| plugin.json / mcp.json | main.py CLI、无参数 GUI、setup、prepare、stdio 注册和工具分派 | 注册成功与当前会话加载分别验证 |
| 四份 skills/*/SKILL.md → agents/openai.yaml | 设备盘点、网络、代理/SSO/iframe、主机维护全文；全部 allow_implicit_invocation=true | 自动选择不授予额外系统权限 |
| main.py → ownerops/state.py | 私有清单、共享 DPAPI、脱敏、文件锁、SQLite 计划及操作状态 | 真实凭据只在本机，公版没有静态密码 |
| main.py → runtime.py / setup_ui.py | 固定离线 wheel、哈希、独立 venv、显式准备、遮罩窗口、认证后保存 | MCP 启动不安装；失败不覆盖旧凭据 |
| operations.py → transport.py | 严格 SSH 主机校验、原文件密钥引用、Windows PowerShell、原生路由登录及 show、DNAT、网关 GET/PUT | 任意 SSH 命令在用户账号权限内运行，没有伪装成沙箱；不自动信任主机 |
| prepare/apply/status | 任务范围、主机/清单绑定、基线、备份、操作 ID、原生幂等键、独立读回、未知状态不重发 | 网关没有服务端 CAS，不能保证与所有外部操作者原子并发 |
| frames.py → configure-gateway | 真实查询保留而输出去查询、重定向、父 frame-src 与子 frame-ancestors/XFO 分开 | 登录 Cookie、JS 跳出及实际交互仍需浏览器验收 |
| 当前设备原生界面与服务 | 实测路由 show 请求；当前前端 cflow TYPE=data/KEYWORDS 空串；DNAT 删除原生 action=del；实际网关原生源码与幂等行为 | 固件升级要重新核对，连接监控不等于永久历史日志；写操作未在生产制造变更测试 |
| 依赖 | 六个固定 wheel 的元数据、许可证、依赖关系、摘要及实际离线安装/SSH 调用 | 来源与摘要见 DEPENDENCIES.json；不声称对密码库二进制做了形式化证明或全量逆向 |

## 最终完整人工断点与决定

依据为所有者本次明确运维要求、明确发布并安装选择，以及适用的全局 AGENTS 数据保护规则。这里只记录决定摘要，不转载私人对话。原创包无上游人工断点；没有被隐藏的依赖 Skill、额外总审批或全轮手动调用限制。

| ID | 来源与最终状态 | 最终位置 / 条件 | 明确决定及适用范围 |
|---|---|---|---|
| OPS-PUBLIC-SSO-01 | 按用户要求新增，保留 | configure-gateway/SKILL.md；operations.py prepare_gateway 的 PUBLIC_SSO_CHOICE_REQUIRED | 用户要求公网逐服务询问是否 SSO；已明确说明不再重复问。内网明确 none。不能把其他服务的决定当作本服务授权 |
| OPS-DATA-01 | 全局数据保护规则保留 | configure-network、maintain-servers、configure-gateway；删除、覆盖、丢弃数据或扩大范围未获具体授权时 | 用户提供 AGENTS 要求高影响数据变更明确确认；明确对象和操作已授权则直接执行，不新增重复确认 |
| OPS-AUTH-INPUT-01 | 按用户要求新增，必要认证输入 | setup_ui.py credential_window；共享凭据缺失或用户明确要求重新认证 | 只首次询问并保存到系统，其他 Skill/版本直接复用。网络、权限、主机身份错误不误判密码失效。US 仅文件引用，不存私钥内容 |
| OPS-MISSING-INPUT-01 | 必要信息输入，非审批 | 选择设备、路由歧义、缺少确切对象/端口/项目范围 | 仅补完成真实任务所需信息；不能把缺少参数伪称例行批准。匹配多服务的通配路由必须展示实际影响，不能擅改无关服务 |
| OPS-IFRAME-01 | 用户新增规则，直接实施而非审批 | configure-gateway / maintain-servers；维护 Web 项目时 | 自动检查已确认 www→US→家中入口的应用代码、反代头和实际内嵌；阻挡时在该维护范围内修复。限定明确父来源，保留登录和其他 CSP，不加全网通配、不关闭 SSO。新来源或其他项目不能借此取得授权 |
| OPS-SETUP-01 | 已授权安装，重复总询问不触发 | main.py prepare / runtime.py | 用户明确要求发布并安装本机；可准备独立离线依赖及原生安装，只安装本包，不更新无关插件。后续自动使用不会自行安装新依赖 |

最终保留 **2 类条件式人工授权边界**：公网 SSO 决定、未授权数据/范围变更。首次认证与必要信息输入分别单列。未知/变化 SSH 主机密钥拒绝、HTTPS 校验、OS/Codex/服务端认证是外部强制机制，包不修改信任记录或关闭校验。未收到主机信任策略的新决定，因此没有实现 TOFU 或密钥替换入口。

所有者未限定本包只保留一个断点。待决的包内审批项：无。没有新增统一“发布前再批准”、已授权运维前再批准或 iframe 修复前再批准。计划/哈希/主机绑定是自动校验，不是人类等待。

## 验证与交付边界

21 项隔离单元测试通过，包括共享 DPAPI、成对代理/SSO、已验证的公网 SSO 决定跨实例复用、LAN-only 关闭公网、重复/丢响应、基线变化、主机身份变化、Windows 工作目录、原生 DNAT del、cflow 只读参数及 iframe 语义。真实 stdio 初始化/工具发现及五台设备管理通道只读验收通过；四台 SSH 身份与路由 HTTP、网关原生读取均实际验证。真实 iframe HTTP 跳转到登录页通过，不冒称已登录业务的内嵌交互验收。

没有为了测试创建生产端口转发、改代理、重启远端或修改业务代码。隔离写入测试不是生产写入验收；FreePBX 容器存在也不等于电话业务健康。市场发布、用户本机准备/注册、当前会话实际加载分别报告。仓库完整测试与最终安装验证见 docs/owner-ops-validation.md。
