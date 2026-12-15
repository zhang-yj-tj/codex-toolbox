---
name: manage-operations
description: Inspect the owner private infrastructure inventory and route operations across the main router, OpenWrt gateway, Windows server, DHU and US. Use for self-hosted service checks, logs, failures and maintenance.
---

# 我的设备与运维

先调用 owner-ops.devices/services，读取本机私有清单中的当前设备、角色、地址、项目根目录和 iframe 策略，不凭记忆猜连接地址。services 是带时间的盘点快照，不是实时健康证明；用 inspect_device、router_read 或实际 HTTP/浏览器调用核验。网关是实际自建 Web Gateway，不按原版 Lucky API 猜接口。不要把经反代解析到旁路由的域名 :22 当作被代理设备 SSH。

所有本包 Skill 共用同一 Store 和设备清单。已有账号直接复用；凭据缺失或明确要重新认证时使用插件根 main.py setup 的本机遮罩窗口，不能要求把密码/口令粘贴到聊天、命令参数、报告或源码。网络/权限/主机身份失败不代表密码过期，不重置或反复询问。US 只引用原私钥文件；不输出、复制到包或提交其内容。主机身份严格复用已知记录；未知或变化密钥拒绝，插件不提供自动信任/改写信任记录的入口。

市场包只含代码，设备清单、凭据、操作日志与备份都在本机私有目录。main.py prepare 只在明确安装/更新请求后准备离线 SSH 环境；普通 MCP 启动不安装。默认双击 main.py 打开状态/设备/遮罩设置窗口。实际原生注册与当前会话工具加载分别验证，不能由 prepared 推断。

路由/端口转发使用 configure-network；成对代理及内嵌使用 configure-gateway；项目、进程、服务和部署使用 maintain-servers。参见插件根 IMPORT_REVIEW.md 的最终授权规则和验收边界。
