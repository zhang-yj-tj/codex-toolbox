# robot-messages 0.1.5：首装登录与后续认证兜底

所有者明确要求全部有账号的插件首次安装即引导本机可视化登录；有效登录复用，未完成时在真正需要认证的操作前兜底，不要求用户复制命令或在聊天提供秘密。首装检查会话与实际访问模式；匿名内网无需凭空登录，真实公网SSO缺失时按返回的login_arguments调用既有login。后续操作保持原operation_id/plan_hash，认证成功不重发unknown发送。密码只在官方SSO页面输入，不代收、不清原会话。这里只改运行Skill与发行版本，未修改消息接口或既有SSO实现，首次浏览器显示仍有第三方自身激活边界。

最终受影响项 `AUTH-ONBOARD-01` 为当前明确授权的首装引导，`AUTH-FALLBACK-01` 为真实缺少认证时的同实现入口，均不新增人工总审批。原平台认证、账号切换/退出授权、业务确认和技术校验全部保留；无账户或匿名入口不新增登录。对应原包完整断点表继续适用，新增包内审批0、删除审批0、未决项0。官方页面密码/验证码为必要用户输入，不得冒充插件已取得认证。

仓库根 AGENTS.md：本批需修改，已补随包可视化入口、首装/兜底和未知请求不重放开发规范。docs/templates/AGENTS.md：本批需修改，已补统一本机遮罩输入、有效身份复用、官方认证及真实窗口读回规则。发布源码和模板不等于本机插件更新，本机全局偏好按本次用户明确要求另由管理器合并应用。

实际静态追踪运行Skill引用及现有登录API/CLI，确认未新增认证协议或依赖；结构/目录和整仓检查由本批统一执行。没有在本轮重新登录真实超星/SSO账户，未对第三方浏览器首次不激活作虚假保证。

# robot-messages 0.1.4：静默预检与明确登录入口

复核最终 `plugin.json` → `mcp.json` → `main.py` tool schema/dispatch → `messages/engine.py` HTTP 预检、持久计划及 `messages/auth.py` → `login.cjs` 与固定 Playwright 依赖。普通状态、查询及发送预检遇到公网 SSO 时返回 `login_required`、`opened=false`、`interaction_required=true` 和 login 的实际参数；原先的自动 `Auth.open` 调用全部移除。发送预检保留 prepared 记录及原 operation_id/plan_hash，明确 not_sent；POST 后认证或响应异常仍 unknown。显式 login 与用户主动打开的登录管理窗口继续使用原有认证机制。Windows 的 Node 探测、认证辅助进程均无控制台启动，标准输入输出管道按原用途保留；固定 Playwright 含隐藏子进程启动参数，可见系统浏览器的首次激活由应用决定。依赖和账号数据不变，窗口启动回执明确区分工作进程已发起和实际认证完成。

| ID | 最终状态、触发与依据 |
|---|---|
| MSG-SEND-01 | 保留：明确要求发送且目标内容齐全时执行，计划、哈希、原子 claim、状态、unknown 不重放沿用既有决定；未增加一般发送确认。 |
| MSG-AUTH-01 | 修改后保留外部认证：普通任务报告必要 SSO 与入口，明确登录才启动可见认证；依据所有者“工具静默启动与前台保护”和既有公网人工 SSO 决定。 |
| MSG-LOGOUT-01 | 保留：仅明确退出/换号才清共享本地会话；既有账号选择决定继续适用。 |
| MSG-SMS-QUERY-01 | 保留：后台消息只读契约及一次 GET；既有服务改造决定仍适用。 |
| MSG-PUBLIC-SSO-01 | 保留：公网管理员 SSO、内网直连；既有逐服务选择不变。 |

最终包内新增、删除或修改人工审批均为零，待决 ID 为空；需要用户完成的外部认证保持。只有运行时 Skill 仍显式 `allow_implicit_invocation: true`。依照本次静默启动要求，同一变更已更新仓库根 `AGENTS.md` 的自动进程和 GUI 首次显示规则、`docs/templates/AGENTS.md` 的“工具静默启动与前台保护”；最终入口、README、Skill 和契约与两份文件一致，无其他触发/授权规则需要增补。

`tests/test_quiet_browser.py` 八项合成专项全部通过；验证状态及两种查询和发送预检不启动浏览器，发送仍可用同一计划仅执行一次，明确登录才启动隐藏辅助进程，Node 探测保持管道。原 `RobotTests` 11项全部通过。本次未打开真实登录界面、发送真实消息、读取真实账号或安装本机插件；没有实测第三方可见浏览器的首次窗口激活。

# robot-messages 0.1.3：进程锁竞争异常修复（Issue #20）

GitHub Actions Ubuntu runner 的非阻塞 `flock` 竞争返回 `EAGAIN`，旧版本没有将它转换成 `BUSY` 业务错误。`messages/state.py` 现在统一处理实际锁竞争的 `EACCES/EAGAIN/EWOULDBLOCK`，由 `main.py` 的 MCP `ValueError` 分支返回状态查询提示，其他 I/O 错误仍正常上报。锁未取得时不会进入临界区或执行解锁，不改变 SQLite claim、request_id 或发送/会话授权规则。

重新核对实际 `plugin.json` → `mcp.json` → `main.py` → `messages/engine.py`、`messages/auth.py` → `messages/state.py`；运行 Skill 及接口契约、`login.cjs`、固定 Playwright 元数据和自动调用策略继续适用。生产加密仍需当前 Windows 用户 DPAPI。测试覆盖同步控制下的真实竞争、独立进程 MCP 的 BUSY 回执与释放后的状态、Windows 实际 DPAPI 和合成 Chromium SSO。Ubuntu 的完整运行结果由本次 Issue 的云端矩阵验收记录确认。

| ID | 最终决定与依据 |
|---|---|
| MSG-SEND-01 | 保留明确请求直接发送；本次锁竞争修复不新增发送确认，原回执/预览/幂等仍保留。 |
| MSG-AUTH-01 | 保留必要外部 SSO 及身份输入，未改动认证流程。 |
| MSG-LOGOUT-01 | 保留仅在用户明确要求时清除共享本地会话。 |
| MSG-SMS-QUERY-01 | 保留 0.1.1 已验证的后台消息只读查询。 |
| MSG-PUBLIC-SSO-01 | 保留既有公网管理员 SSO、内网直连的所有者决定，未修改部署。 |

本次仅修复 Issue 所记录的竞争错误，未新增、删除或改变人工审批，待决 ID 为空；既有决定见下文。本次测试仅向本地合成端点发送，不调用真实消息服务。

# robot-messages 0.1.2：仓库所有者地址修正

所有者已将项目转入个人账号zhang-yj，本版本将本包仓库/市场/Issue的可执行地址改为该账号名下；不创建仓库、不改认证权限或既定人工断点、不安装本机。固定第三方来源与原始证据保留，历史加密标识仅用于读取原凭据，不能成为网络目标。所有运行Skill的主动选择策略与既定确认条件保持。

ADDR-OWNER-01：地址变更由本次明确迁移要求授权；最终没有新增/删除人工审批。入口仍为既有Skill/MCP/脚本，仅Git发布器与导入器增加同账号旧凭据的只读兼容。版本与内容摘要同步更新；迁移验证见仓库docs/owner-migration.md。

# robot-messages 0.1.1 最终导入审查

## 0.1.1：适配独立后台收取

本次重新读取实际SMS server.go → current.go Messages/Traffic → store.go Snapshot，以及service.go monitorOnce/syncSMS/SendSMSIdempotent、gateway.go、对应后台只读回归。OpenWrt正在运行的二进制与上述源码产物SHA-256一致；实际重复GET返回原结构和源更新时间，观察窗口内历史/去重文件均未变。仅核验既有服务，不重新部署、重启或改网关/配置。

最终入口再次追踪：manifest/mcp/main.py → engine.resolve/list_sms/status/send → HTTP.PROBE/valid_probe，以及auth.open/worker → login.cjs。查询/发送预检/SSO改为只读GET /api/sms，空列表可用；不依赖首次流量采集，查询直接复用这一次GET的数据。status只输出短信计数和源时间，不暴露正文、不当成CPE健康。没有新增手动同步、消息缓存或后台服务，没有依赖/域名/账号文件变化。

### 本次最终完整断点表

| ID | 最终状态、位置与变化 | 明确决定依据 |
|---|---|---|
| MSG-SEND-01 | 既有保持：Skill发送段/main.send_message/engine.send；明确任务直接执行，不重复确认；预览、哈希和幂等保持 | 所有者既有明确发送后直接执行决定 |
| MSG-AUTH-01 | 外部认证保持：Auth.open/worker及login.cjs；必要SSO人工输入与会话复用保持，仅换只读探针 | 所有者既有公网SSO决定；不扩大认证范围、不打开真实测试登录 |
| MSG-LOGOUT-01 | 既有保持：仅明确要求退出/切号才清共享本地会话，无额外确认 | 所有者既有账号复用/手动切换决定 |
| MSG-SMS-QUERY-01 | 旧副作用警告删除：当前服务查询已只读，main.list_sms标readOnly/idempotent且非destructive；Skill/contract不再称查询触发清理通知 | 所有者已更改接口并要求同步检查；最终实际实现/部署与测试支持，不把旧接受副作用决定当成永远保留错误说明的要求 |
| MSG-PUBLIC-SSO-01 | 既有部署策略保持：公网管理员SSO、内网直连；本次不改配置 | 所有者既有逐服务明确选择 |

新增人工审批零、既有人为确认规则不变，待决ID为空；本次只删除已不成立的副作用说明，没有绕过或删除人工批准。唯一必要人工输入仍为真实外部SSO；正常查询与明确发送不增加确认。三十秒为后台名义周期，不声称每个查询都是实时收取。固定Skill仍allow_implicit_invocation=true，依赖、认证、宿主权限、unknown不重发及真实投递验收边界不变。

专项覆盖流量503时查询/发送/SSO可用、空历史、仅一次GET、状态不含正文、去重和账号边界；实际重复只读GET与二进制身份核验通过。完整结果见docs/robot-messages.md。本次不安装本机插件、不发送真实消息、不新增同步或关闭Issue。

以下0.1.0审查为历史；其“查询触发清理/通知”描述已由0.1.1实际只读契约替代。

## 0.1.0 历史审查

## 来源和实际入口

原创接入，连接所有者现有邮件中心与OpenWrt短信服务，不导入任意公开机器人包或新消息供应商。实际读取既有Go实现的邮件http.go/mail.go/storage.go、短信server.go/service.go/store.go/gateway.go/notification.go及已部署邮件前端字段，实时核对网关LAN/public路由和API返回结构。原短信GET接口的清理与通知副作用已发现、报告并由所有者明确选择保留；不是根据GET方法推断只读。

最终链：plugin.json/onboardingSkill、mcp.json → main.py的9个工具 → messages.engine/Journal/HTTP/Auth → 固定HTTPS域名与具体API。Skill引用仅contracts.md；agents明确allow_implicit_invocation=true。没有hooks、任意URL/SSH/脚本工具或远程代码下载。SSO为main.py auth-worker → 已校验vendor档案 → login.cjs → 系统Chrome/Edge临时独立上下文；仅读必要身份状态，不读取或填入密码/验证码字段。最终包代码与引用重新检查，未通过归档或模板引入隐藏审批。

Playwright Core1.66.0是既有工具库采用的固定Apache-2.0依赖，随包元数据记录SHA-256；已检查浏览器启动、上下文存储/请求与关闭使用链及安全提取，未逐行审阅完整第三方依赖或系统浏览器。邮件SMTP/IMAP服务器、CPE固件和身份提供方仍为外部服务，连接不等于对所有内部实现或真实送达作出保证。主要HTTP接口源代码可读，协议与真实只读探测通过；真实发送未作为未获目标授权的测试执行。

## 最终完整断点与决定

| ID | 最终位置/触发、变化 | 所有者明确决定与范围 |
|---|---|---|
| MSG-SEND-01 | Skill发送段、main.py send_message、engine.send；不保留已明确任务内的重复发送确认 | 本次选择明确要求发送后直接执行，不重复确认；目标/内容/附件必须符合当前任务；草稿不发送 |
| MSG-AUTH-01 | Auth.open/worker、login.cjs；外部SSO/密码/验证码保留，首次或远端过期按需显示窗口 | 本次明确要求公网弹窗SSO、有效期内复用；不伪造认证，不缓存密码明文 |
| MSG-LOGOUT-01 | Skill登录段、Auth.logout；仅明确要求退出/切换时清本地会话，无另一次确认 | 延续所有者账号凭据复用和手动换号要求；不得因网络故障擅自清空会话；不宣称服务端全局登出 |
| MSG-SMS-QUERY-01 | Skill查询段、main.py list_sms注解、engine.list_sms → 现有GET /api/sms；既有自动清理/通知保持，未添加人工审批 | 本次已完整告知7天未活跃会话清理及通知影响，所有者选择沿用现有接口、接受行为；不升级服务、不变更原清理/通知配置 |
| MSG-PUBLIC-SSO-01 | 部署层既有短信公网路由；新增与邮件相同builtin_otp/admin，内网保持无SSO | 本次单独明确同意同步启用公网短信SSO；仅修改该路由认证字段并加密备份、读回，不动其他业务 |

最终没有包内重复人工审批；MSG-AUTH-01是必要外部身份输入，发送及查询范围均有明确决定。没有本次删除的既有运行断点，也没有未决ID。收件人/内容/附件路径不全属于必要业务输入；格式/大小/哈希/重复/账号阶段不匹配与unknown拒绝为自动校验，不允许模型自填批准绕过。平台、Windows DPAPI和宿主权限保持。

## 行为边界与验证

message_status是本机持久回执，不是远端送达查询；既有服务未提供已检查的只读操作状态接口，超时后不重发，发信成功不声称对方已读。附件限20MiB并加密快照；用户明确选取才读取。API路径固定，不接受调用方任意URL，不跟随POST重定向，正常TLS校验；同一个逻辑request_id传入服务器既有去重字段。账号与消息只保存在本机私有状态，不放源码或公开日志。

隔离验证覆盖真实Chromium合成SSO登录与会话复用、真实Windows DPAPI、9工具stdio握手、固定接口参数、301/302/303/307/308不重放、附件快照与超限、并发重复发送、持久unknown、账号退出和旧登录恢复拒绝、网络/协议故障区分。实际内网邮件健康/缓存与短信流量/消息读取通过；公网监听匿名邮件/短信均303到真实SSO，内网仍200。真实用户SSO和完整回归结果见仓库docs/robot-messages.md；不能以合成测试冒称真实发送或当前客户端已安装。

## 0.1.6 多聊天审查

多聊天可同时查询、准备消息及查看回执。发送与注销、替换登录会话共享发送锁。BUSY 时原聊天等待一秒后用原 operation_id 读 message_status，仍占用就继续等。仅 prepared 且摘要、账号与授权仍匹配才能继续同一发送。sending、unknown 和 sent 均不得自动重发。不要换 request_id。

已检查运行入口、锁的获取与释放、Skill、manifest 和原验证记录。依照所有者本轮明确的并行与等待要求保留已有授权和人工断点，未增加人工确认。仓库根 AGENTS.md 的发布开发规则继续适用，分发模板 docs/templates/AGENTS.md 已同步多聊天续接与独立修复职责。
