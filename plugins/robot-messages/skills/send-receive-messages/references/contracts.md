# 已检查接口与状态

内网和公网均挂在对应域名根路径。只调用已检查的邮件中心与OpenWrt短信服务；不读取账号/设置接口，不开放任意URL、脚本或SMTP配置工具。

| 服务 | 方法/路径 | 实际契约 |
|---|---|---|
| 邮件 | GET /api/health | status=ok，accounts、同步与清理状态；不发信 |
| 邮件 | POST /api/send?request_id=ID | JSON recipients显式地址列表、subject、body、attachments；每附件filename/content_type/content_base64；合计20MiB；success=true为API确认 |
| 邮件 | GET /api/emails | emails缓存列表；不标记已读；发送副本不等于对方收件/已读 |
| 短信 | GET /api/traffic | 后台最近流量统计；首次采集前可503，0.1.1不再将其作为查询/发送/SSO探针 |
| 短信 | POST /api/send | JSON phone/content/request_id；同时带Idempotency-Key。uHTTPd可能不转发自定义头，因此正文也保留相同ID |
| 短信 | GET /api/sms | 只读后台历史messages/count/updated_at；本插件统一的短信业务及SSO探针。空列表正常，不触发收取/清理/通知 |

新版后台通常每30秒独立收取、清理、通知和采集流量。list_sms只发一次GET并直接过滤返回，附源接口更新时间和后台来源说明；不维护另一个短信缓存、不手动同步、不推进通知游标。service_status仅显示后台历史计数/更新时间，读历史可用不等于CPE在线或收取刚成功。查询副作用的0.1.0说明已失效；服务回退到旧实现时需要重新检查语义，JSON结构相同不是只读能力证明。

邮件CGI通过查询参数传入稳定request_id，后台既有去重保存7天；短信正文request_id既有持久去重24小时。本插件SQLite唯一ID+原子claim在本机永久保留回执，跨MCP进程只发送一次；未确认请求不重放、不因超过服务去重期限而再发。消息正文、附件快照、发送结果和SSO凭据以DPAPI加密保存，不在仓库或stdout日志落明文凭据；实际工具回复按当前任务显示消息预览/查询内容。

SSO使用独立临时Chrome/Edge上下文和随包固定校验的Playwright Core1.66.0；只在明确调用 login 时启动可见认证窗口，系统浏览器可能自行激活。普通状态、查询和发送预检返回 `login_required`、`interaction_required=true`、`opened=false`、`login_tool=login` 和 `login_arguments`；发送还有 `not_sent=true`、原 operation_id/plan_hash 及 `operation_state=prepared`。POST后的未确认状态仍为unknown。插件不读取普通浏览器或超星账号，不新建常驻服务；只持久化两个已配置公网来源及登录来源适用的Cookie/存储。TLS正常验证，API重定向不跟随。取消/失败保留旧加密会话，登出使旧登录任务不能重新保存会话。仅本地登出不撤销身份提供方会话。

运行要求：Windows、Python3.11+；需要公网认证窗口时还需Node20+与系统Chrome/Edge。版本探测和认证辅助子进程均使用无控制台启动，保留工作进程需要的管道。不自动下载浏览器或npm依赖。普通查询、状态及发送调用均不启动浏览器。默认持久目录为当前用户LOCALAPPDATA/CodexToolbox/robot-messages，ROBOT_MESSAGES_HOME用于明确的隔离目录；升级保留状态，不清理回执。
