---
name: manage-operations
description: Inspect the owner private infrastructure inventory and route operations across the main router, OpenWrt gateway, Windows server, DHU and US. Use for self-hosted service checks, logs, failures and maintenance.
---

# 我的设备与运维

先调用 owner-ops.devices/services，读取本机私有清单中的当前设备、角色、地址、项目根目录和 iframe 策略，不凭记忆猜连接地址。services 是带时间的盘点快照，不是实时健康证明；用 inspect_device、router_read 或实际 HTTP/浏览器调用核验。网关是实际自建 Web Gateway，不按原版 Lucky API 猜接口。不要把经反代解析到旁路由的域名 :22 当作被代理设备 SSH。

所有本包 Skill 共用同一 Store 和设备清单。已有账号直接复用；凭据缺失或明确要重新认证时，通过本包 background_ui.py 及已核验 windows-cowork 的 shared launch_app 打开首次不激活的状态窗口，参数和限制见插件 README。由用户点击“首次凭据”输入；该用户交互子窗口尚未作不激活兼容承诺。没有受支持后台入口时提供用户手动 main.py setup，不自动启动普通 Tk，不新增“是否允许显示”审批。不能要求把密码/口令粘贴到聊天、命令参数、报告或源码。网络/权限/主机身份失败不代表密码过期，不重置或反复询问。US 只引用原私钥文件；不输出、复制到包或提交其内容。主机身份严格复用已知记录；未知或变化密钥拒绝，插件不提供自动信任/改写信任记录的入口。

## 当前 Windows 执行身份与 DPAPI 恢复

`DPAPI_UNAVAILABLE`（旧版为 `DPAPI unavailable in this execution identity`）表示当前用户 DPAPI 加解密未成功。CLI 返回 `ok=false`、`error_code`、`dpapi_operation`、Windows 数字错误及 `recovery`，MCP 返回工具错误和同样的结构化信息。沙箱身份、用户配置文件或加密文件完整性均可能相关；该错误本身无法证明账号已失效，也无法单凭错误码确定 SID 差异。`services` 可以读取缓存，并不证明 DPAPI 或实时 SSH 已恢复。

优先调用当前已加载工具；若明确遇到上述执行身份限制，核对本机真实安装回执、版本及 mcp.json，使用同一已验证安装的 `main.py call --tool devices --arguments '{}'`/对应目标工具入口。对已授权的只读操作，在宿主支持的原 Windows 用户执行上下文中按最小范围执行同一调用（Codex CLI 可用的 `require_escalated` 仅用于本次相应命令，遵守宿主真实审批和权限限制）。设备读取恢复后，按任务所需用 `inspect_device` 做实时只读核验。未加载 MCP 的 CLI 入口也沿用实际安装路径和原用户凭据。不要擅自改全局沙箱策略、切换账号、复制或清除凭据、跨用户解密、重装插件或打开重新认证窗口。原用户上下文仍失败时保留现有文件，排查 DPAPI 配置文件及加密文件完整性并如实报告阻塞。

`apply_plan` 等有副作用调用出现该错误或不确定回执时，先在原用户上下文读取对应 `operation_status` 并独立检查实际效果。原有 `operation_id` 的 running/unknown/completed 状态不能重放；不得把只读恢复步骤套用为自动重试写操作。

## SSH 命令传输错误

`SSH_COMMAND_FAILED` 提供 `ssh_stage` 和 `exception_type`，例如 exec_command 阶段的 EOFError。超时、输出超限、连接中断或缺少退出状态时，传输结果未知，先查看原回执并采用独立读命令核验实际效果。只在任务仍有授权并明确核实当前状态后准备新的操作。旧版本持久化的空错误回执显示 `LEGACY_ERROR_DETAILS_UNAVAILABLE`，表示当时未记录具体原因，不能从旧回执还原异常类型或阶段。原 journal 保持原样，原操作 ID 不能重放。

## 并发操作状态

`apply_plan` 报告另一操作运行中时，使用原 operation_id 调用 `operation_status`。锁被占用时，`lock_busy=true` 和 `snapshot_only=true` 表示查询返回该操作的本地已提交回执，可据此查看 prepared/running/unknown/completed；这不证明远端效果或持锁者的身份。`reconciliation_deferred=true` 表示网关对账需要等操作锁空闲。锁空闲后可再次调用同一 status 执行正常读回，不能强制解除其他操作的锁、终止其进程或重放 running/unknown/completed 操作。prepared 回执仍须根据当前任务授权、计划哈希及实际基线执行既有校验。

市场包只含代码，设备清单、凭据、操作日志与备份都在本机私有目录。main.py prepare 只在明确安装/更新请求后准备离线 SSH 环境；普通 MCP 启动不安装。默认双击 main.py 打开状态/设备/遮罩设置窗口。实际原生注册与当前会话工具加载分别验证，不能由 prepared 推断。

路由/端口转发使用 configure-network；成对代理及内嵌使用 configure-gateway；项目、进程、服务和部署使用 maintain-servers。参见插件根 IMPORT_REVIEW.md 的最终授权规则和验收边界。
