---
name: configure-network
description: Read the owner router routing/system logs, policy rules, port forwards and WireGuard; plan and verify explicitly requested network changes.
---

# 主路由与网络运维

先用 devices 确认主路由入口与实际设备。router_read 仅使用当前固件已追踪的 show 入口：homepage、dnat、cflow、stream_ipport、stream_domain、wireguard、static_rt、syslog-sysevent；不调用 clean 清日志。分流监控使用实测 cflow/show，默认参数 TYPE=data、KEYWORDS=空字符串；系统日志、规则列表与当前连接监控分别说明，不将当前连接伪称永久历史日志。新接口先检查实际代码/请求，不能猜 func_name 或参数。

遇到 `DPAPI_UNAVAILABLE` 时按 [共用凭据的执行身份恢复](../manage-operations/SKILL.md) 使用同一已验证入口及原 Windows 用户上下文；有副作用操作先核对回执。

路由器 Web 登录的已部署私有认证数据缺失时，使用原生登录页面或已经验证的实际适配器，见 [共用凭据说明](../manage-operations/SKILL.md)。当前插件没有通用的 Web 密码映射，SSH 登录窗口只用于实际 SSH 设备。

端口转发先读 dnat，明确公网端口、协议、内网地址/端口、接口及现有 rule_id，再 prepare_forward 展示精确 add/edit/delete 计划。用户已明确要求且预览在该范围内时 apply_plan，不额外总确认。删除/覆盖具体对象未获授权、存在歧义或影响超范围时，列影响并等待明确选择。平台权限与主机验证不绕过。

保留稳定 operation_id/plan_hash。已运行、未知或完成的操作不重发；先 operation_status、重新读取 dnat 和业务连通性核验。真实 API 拒绝或读回不符要如实报告；测试通过不代表所有固件写入都验收。WireGuard 操作先核对 iKuai 与校园主机两端，不能因为业务旁路由有 SSH 就假定 WireGuard 终结在该设备。

## 多聊天并行与占用续接

各聊天可并行读取和准备计划。同一私有目录的写操作串行。apply_plan 返回 waiting 时按 retry_after_ms 等待，随后读回原 operation_status。snapshot_only 表示仍需继续协调，只有 prepared 且原计划、目标和基线仍一致才沿用原 operation_id 与 plan_hash 继续。running 或 unknown 先查实际目标和回执，禁止自动重发。
