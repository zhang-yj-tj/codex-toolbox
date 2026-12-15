# robot-messages 0.1.0 最终导入审查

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
