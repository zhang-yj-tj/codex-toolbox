# 已检查接口与状态

内网和公网均挂在对应域名根路径。只调用已检查的邮件中心与OpenWrt短信服务；不读取账号/设置接口，不开放任意URL、脚本或SMTP配置工具。

| 服务 | 方法/路径 | 实际契约 |
|---|---|---|
| 邮件 | GET /api/health | status=ok，accounts、同步与清理状态；不发信 |
| 邮件 | POST /api/send?request_id=ID | JSON recipients显式地址列表、subject、body、attachments；每附件filename/content_type/content_base64；合计20MiB；success=true为API确认 |
| 邮件 | GET /api/emails | emails缓存列表；不标记已读；发送副本不等于对方收件/已读 |
| 短信 | GET /api/traffic | 状态预检，实际流量字段；不查短信或清理会话 |
| 短信 | POST /api/send | JSON phone/content/request_id；同时带Idempotency-Key。uHTTPd可能不转发自定义头，因此正文也保留相同ID |
| 短信 | GET /api/sms | messages/count/updated_at；同步可能清理7天未活跃会话、触发已配置通知，所有者已选择沿用 |

邮件CGI通过查询参数传入稳定request_id，后台既有去重保存7天；短信正文request_id既有持久去重24小时。本插件SQLite唯一ID+原子claim在本机永久保留回执，跨MCP进程只发送一次；未确认请求不重放、不因超过服务去重期限而再发。消息正文、附件快照、发送结果和SSO凭据以DPAPI加密保存，不在仓库或stdout日志落明文凭据；实际工具回复按当前任务显示消息预览/查询内容。

SSO使用独立临时Chrome/Edge上下文和随包固定校验的Playwright Core1.66.0；不读取普通浏览器或超星账号，不新建常驻服务。只持久化两个已配置公网来源及登录来源适用的Cookie/存储。TLS正常验证，API重定向不跟随，尤其不将POST重定向重放到登录或其他站点。取消/失败保留旧加密会话，登出使旧登录任务不能重新保存会话。仅本地登出不撤销身份提供方会话。

运行要求：Windows、Python3.11+；需要公网认证窗口时还需Node20+与系统Chrome/Edge。不自动下载浏览器或npm依赖。只读/内网调用不会启动浏览器。默认持久目录为当前用户LOCALAPPDATA/CodexToolbox/robot-messages，ROBOT_MESSAGES_HOME用于明确的隔离目录；升级保留状态，不清理回执。
