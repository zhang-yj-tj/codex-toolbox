---
name: manage-operations
description: Inspect the owner private infrastructure inventory and route operations across the main router, OpenWrt gateway, Windows server, DHU and US. Use for self-hosted service checks, logs, failures and maintenance.
---

# 我的设备与运维

先调用 owner-ops.devices/services，读取本机私有清单中的当前设备、角色、地址、项目根目录和 iframe 策略，不凭记忆猜连接地址。services 是带时间的盘点快照，不是实时健康证明；用 inspect_device、router_read 或实际 HTTP/浏览器调用核验。网关是实际自建 Web Gateway，不按原版 Lucky API 猜接口。不要把经反代解析到旁路由的域名 :22 当作被代理设备 SSH。

所有本包 Skill 共用同一 Store 和私有设备清单。首次安装完成后用 `main.py login` 或 MCP `login` 检查已保存凭据与本机离线环境。已保存且可读的账号直接复用，真实 SSH 连接时仍按主机身份和账号校验。缺凭据时使用已核验 windows-cowork 自动显示单根轻量登录窗口，由用户选择一个现有 SSH 设备，在本机输入用户名、遮罩密码或原私钥路径及口令。只在当前设备认证通过、当前用户 DPAPI 加密保存并读回后报告完成。取消或失败可在同一窗口重试，已有凭据保留。无私有清单或离线运行环境时先按现有管理入口完成相应配置。

后续确需 SSH 的操作返回 `CREDENTIAL_REQUIRED` 时，以实际设备 ID 启动 `login(device=...)` 兜底。若读取或准备操作收到明确的 `AUTHENTICATION_FAILED`（SSH 服务器拒绝已保存的账号凭据），则使用 `login(device=..., reauthenticate=true)` 或 `main.py login --device ID --reauthenticate` 发起目标设备的重新认证。仅明确账号拒绝或用户明确要求更换凭据时使用重新认证；新凭据验证和保存成功前保留旧记录。普通状态查询、网络/权限/主机身份错误及 DPAPI_UNAVAILABLE 不触发重新输入。

等待登录完成后读回原任务状态，再按既有请求继续。未启动的 prepared 操作保持原计划及 ID；如果有副作用的操作已进入 running/unknown/completed，原调用不自动弹窗或重发。确需修复凭据时独立运行上述明确设备的 `login`，认证后先查询原 `operation_status`，核对实际效果再决定是否需要新的已授权操作。无需重复申请窗口控制许可。没有受支持后台入口时提供手动 `main.py setup --device ID` 及限制。US 只引用原私钥文件。凭据和私钥内容不进入聊天、命令参数、日志或公开包；主机身份严格复用已有记录，未知或变化密钥由现有验证拒绝。

路由器 Web 登录仍沿用已有私有 `login_payload` 与已核验 HTTPS 接口。如果缺少该特殊凭据，使用经授权的官方/原生 Web 登录入口或已有适配器。现有插件没有可证实的通用用户名/密码映射，不以 SSH 表单替代，也不猜 Web 登录参数。

## 当前 Windows 执行身份与 DPAPI 恢复

`DPAPI_UNAVAILABLE`（旧版为 `DPAPI unavailable in this execution identity`）表示当前用户 DPAPI 加解密未成功。CLI 返回 `ok=false`、`error_code`、`dpapi_operation`、Windows 数字错误及 `recovery`，MCP 返回工具错误和同样的结构化信息。沙箱身份、用户配置文件或加密文件完整性均可能相关；该错误本身无法证明账号已失效，也无法单凭错误码确定 SID 差异。`services` 可以读取缓存，并不证明 DPAPI 或实时 SSH 已恢复。

优先调用当前已加载工具；若明确遇到上述执行身份限制，核对本机真实安装回执、版本及 mcp.json，使用同一已验证安装的 `main.py call --tool devices --arguments '{}'`/对应目标工具入口。对已授权的只读操作，在宿主支持的原 Windows 用户执行上下文中按最小范围执行同一调用（Codex CLI 可用的 `require_escalated` 仅用于本次相应命令，遵守宿主真实审批和权限限制）。设备读取恢复后，按任务所需用 `inspect_device` 做实时只读核验。未加载 MCP 的 CLI 入口也沿用实际安装路径和原用户凭据。不要擅自改全局沙箱策略、切换账号、复制或清除凭据、跨用户解密、重装插件或打开重新认证窗口。原用户上下文仍失败时保留现有文件，排查 DPAPI 配置文件及加密文件完整性并如实报告阻塞。

`apply_plan` 等有副作用调用出现该错误或不确定回执时，先在原用户上下文读取对应 `operation_status` 并独立检查实际效果。原有 `operation_id` 的 running/unknown/completed 状态不能重放；不得把只读恢复步骤套用为自动重试写操作。

## SSH 命令传输错误

`SSH_COMMAND_FAILED` 提供 `ssh_stage` 和 `exception_type`，例如 exec_command 阶段的 EOFError。超时、输出超限、连接中断或缺少退出状态时，传输结果未知，先查看原回执并采用独立读命令核验实际效果。只在任务仍有授权并明确核实当前状态后准备新的操作。旧版本持久化的空错误回执显示 `LEGACY_ERROR_DETAILS_UNAVAILABLE`，表示当时未记录具体原因，不能从旧回执还原异常类型或阶段。原 journal 保持原样，原操作 ID 不能重放。

## 并发操作状态

`apply_plan` 报告另一操作运行中时，使用原 operation_id 调用 `operation_status`。锁被占用时，`lock_busy=true` 和 `snapshot_only=true` 表示查询返回该操作的本地已提交回执，可据此查看 prepared/running/unknown/completed；这不证明远端效果或持锁者的身份。`reconciliation_deferred=true` 表示网关对账需要等操作锁空闲。锁空闲后可再次调用同一 status 执行正常读回，不能强制解除其他操作的锁、终止其进程或重放 running/unknown/completed 操作。prepared 回执仍须根据当前任务授权、计划哈希及实际基线执行既有校验。

市场包只含代码，设备清单、凭据、操作日志与备份都在本机私有目录。`main.py prepare` 只在明确安装/更新请求后准备离线 SSH 环境；普通 MCP 启动不安装。默认双击 `main.py` 打开状态/设备管理窗口；本人可用 `main.py setup` 直接进入凭据设置。实际原生注册与当前会话工具加载分别验证。

路由/端口转发使用 configure-network；成对代理及内嵌使用 configure-gateway；项目、进程、服务和部署使用 maintain-servers。参见插件根 IMPORT_REVIEW.md 的最终授权规则和验收边界。

## 多聊天并行与占用续接

各聊天可并行读取和准备计划。同一私有目录的写操作串行。apply_plan 返回 waiting 时按 retry_after_ms 等待，随后读回原 operation_status。snapshot_only 表示仍需继续协调，只有 prepared 且原计划、目标和基线仍一致才沿用原 operation_id 与 plan_hash 继续。running 或 unknown 先查实际目标和回执，禁止自动重发。
