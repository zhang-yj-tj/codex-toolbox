# 我的消息机器人 0.1.4

Windows 本地 MCP 与自动调用 Skill，接入所有者现有邮件中心和 OpenWrt 短信服务；市场更新仅发布自建 Gogs。本包不包含 SMTP/路由器密码或个人消息，不新建通知服务器。

支持显式收件人的邮件/短信发送、邮件附件（总计20MiB）、短信筛选及缓存邮件查询。明确要求发送后直接执行，计划快照和哈希校验不增加人工总审批；只写草稿不发送。0.1.1适配新的后台短信接口：查询只读取已有记录，收取、清理、通知由服务后台通常每30秒独立执行。显示源接口更新时间，不提供手动同步或额外标已读/删除/改设置入口。

短信查询、发送前探测和SSO均改用只读消息列表，避免后台首次流量采集前的503导致误判；一次查询只发一次GET。状态查询只显示短信计数/更新时间，既有记录可读不等于CPE在线。发送参数、持久去重、附件快照、账号与SSO规则保持。服务端已更新，市场更新不代表本机插件已升级。

默认优先内网 `mail.lhome.zhangyjfile.top` / `sms.lhome.zhangyjfile.top`；网络不可达可转公网 `mail.home.zhangyjfile.top:8088` / `sms.home.zhangyjfile.top:8088`。公网需要真实管理员 SSO 时，普通状态、查询和发送预检均直接返回 `login_required`、`interaction_required=true` 及 `login` 入口；发送未执行时保留原计划和操作 ID。明确执行登录时才启动独立认证窗口，系统浏览器可能在启动时激活，认证完成后自动关闭。邮件与短信共用当前 Windows 用户 DPAPI 加密会话，有效期内直接 HTTP 调用。服务端有效期决定是否重新认证；仅本地 logout 不撤销身份提供方会话。

运行需要 Python3.11+；公网登录窗口另需 Node20+ 和系统Chrome/Edge。固定Playwright Core随包离线提取，不运行npm安装器、不下载浏览器，不依赖超星服务。双击本目录 main.py 打开登录/状态窗口；Codex使用 mcp.json 的stdio入口。环境不足会明确报错，不自动改全局配置或安装运行时。正常安装通过市场管理器；本次发布不代表当前客户端已经安装或加载。

消息内容和附件快照加密后写入本机SQLite；稳定request_id、唯一约束及发送前原子claim避免跨MCP进程重复提交。已发送复用回执，POST响应不确定记unknown并停止重放；原接口没有经检查的只读发送状态API，message_status只报告本地记录，不假称已确认送达。发送操作不跟随HTTP重定向，不因登录过期将POST重放到SSO。

进程锁被其他操作占用时，返回 `BUSY`，先使用现有 `operation_id` 查询 `message_status`。竞争请求不会进入发送临界区，也不会解锁另一个进程正在使用的锁。

默认数据位于当前用户 LOCALAPPDATA/CodexToolbox/robot-messages，升级保留会话与回执；ROBOT_MESSAGES_HOME可指定隔离目录。无参数为GUI，`main.py --home DIR status`只读本地认证状态，`main.py --home DIR call --input REQUEST.json`调用与MCP相同的命名工具，`main.py mcp`启动协议。附带SSO工作进程最多运行约10分钟，非开机或常驻服务。

审查和逐项决定见 [IMPORT_REVIEW.md](IMPORT_REVIEW.md)；能力细节见 [接口与状态](skills/send-receive-messages/references/contracts.md)，验收边界见仓库 docs/robot-messages.md。未给实际邮箱或号码发测试消息，真实送达仍需所有者指定测试目标和内容。

## 多聊天并行与占用续接

多聊天可同时查询、准备消息及查看回执。发送与注销、替换登录会话共享发送锁。BUSY 时原聊天等待一秒后用原 operation_id 读 message_status，仍占用就继续等。仅 prepared 且摘要、账号与授权仍匹配才能继续同一发送。sending、unknown 和 sent 均不得自动重发。不要换 request_id。
