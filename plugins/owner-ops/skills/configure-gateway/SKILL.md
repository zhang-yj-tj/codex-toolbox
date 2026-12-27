---
name: configure-gateway
description: Configure paired internal/public routes in the owner actual Web Gateway, preserve per-service SSO choices, and inspect/repair the approved www iframe path during maintenance.
---

# 代理、SSO 与 iframe 运维

先 gateway_routes 读实际监听、路由和认证，定位当前服务对应的 route_id；保留无关字段、既有别名和其他服务。默认同时配置内网与公网；内网 auth_provider 永远明确为 none，不依赖继承。只有用户强调仅内网时，才 internal_only 关闭对应公网入口。影响多个通配别名时先列出实际影响，缺少选择再问。

遇到 `DPAPI_UNAVAILABLE` 时按 [共用凭据的执行身份恢复](../manage-operations/SKILL.md) 使用同一已验证入口及原 Windows 用户上下文；有副作用操作先核对回执。

网关 SSH 通道确实缺少凭据或读取/准备操作收到明确账号拒绝时使用 [共用可视化登录](../manage-operations/SKILL.md) 的目标设备窗口，认证完成后按原计划状态继续已授权操作。未知写入必须独立认证后先查原回执。

OPS-PUBLIC-SSO-01：公网 SSO 未明确时先询问；用户当前已明确，或私有清单记录该服务的明确决定时直接采用，不重复问，不把其他服务的决定当全局授权。prepare_gateway 生成双入口精确预览；范围已获授权且匹配时 apply_plan。保留现有认证，不为方便内嵌关闭公网 SSO。网关使用本机私有清单指定的真实原生接口，通过已验身份的旁路由 SSH 通道访问；PUT 带稳定 Idempotency-Key，写前核对基线、加密备份，写后读回。超时先核对，不另造 ID 重提。

每次维护 Web 服务都检查私有清单指定的 www→US 外壳→家中入口 iframe 链路。读取当前应用代码、反代与实际响应头，使用 iframe_audit 辅助检查父页 frame-src、子页 frame-ancestors、X-Frame-Options、重定向和 sandbox；登录态、Cookie、JS 跳出和实际导航还需浏览器验收。父页自己的 frame-ancestors 'none' 不阻止它嵌入子页，不能因此删掉外壳防护。

用户已要求发现阻挡这条已确认链路时修复：在本次维护范围内修改对应应用/代理，允许清单中的具体 www 来源，协调冲突 XFO，保留其他 CSP、登录与 Cookie 安全属性。不设置全网通配 frame-ancestors，不清空整条 CSP、不关闭 SSO。涉及额外应用、未知父来源、超范围覆盖时先明确目标/影响。修复后检查真实返回头并在登录后的 iframe 中打开对应业务，不把 HTTP 200 或静态头检查当作内嵌验收成功。

## 多聊天并行与占用续接

各聊天可并行读取和准备计划。同一私有目录的写操作串行。apply_plan 返回 waiting 时按 retry_after_ms 等待，随后读回原 operation_status。snapshot_only 表示仍需继续协调，只有 prepared 且原计划、目标和基线仍一致才沿用原 operation_id 与 plan_hash 继续。running 或 unknown 先查实际目标和回执，禁止自动重发。
