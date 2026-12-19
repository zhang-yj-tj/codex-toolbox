# owner-ops 0.1.4

Issue #19：另一进程持有 operation.lock 时，`operation_status` 仍可读取所指定 operation_id 的本地已提交回执。返回 `lock_busy=true`、`snapshot_only=true`，需要网关读回则同时返回 `reconciliation_deferred=true`。锁空闲后正常对账；有副作用操作继续使用互斥锁，未知或已运行的操作不能重放。忙状态仅证明查询时锁被占用，无法据此确定持有者或持续时间。详见 [运维 Skill](skills/manage-operations/SKILL.md)。

# owner-ops 0.1.3

Issue #15：当前用户 DPAPI 调用失败以 `DPAPI_UNAVAILABLE` 报告，CLI 和 MCP 提供 Windows 数字错误、操作类型和恢复指引。受限身份中的已授权读取使用同一验证过的插件入口，在宿主支持的原 Windows 用户上下文中恢复；不会自动重认证、安装、修改 OS 保护或凭据。缓存盘点与实时 SSH 分开核验。有副作用操作仍须先检查现有回执，详见 [运维 Skill](skills/manage-operations/SKILL.md)。

# owner-ops 0.1.2

Issue #9：超过短命令安全长度自动走 SSH stdin，兼容中文旧编码错误，计划/读回/幂等边界保留。 真实与隔离验收范围见仓库 docs/open-issues-20261217.md；市场发布不等于本机已安装或当前会话加载。

# 我的运维工具箱 0.1.1（实验版）

本地 stdio MCP 与四份自动选择 Skill，共用本机设备清单和当前用户 DPAPI 凭据。提供设备/服务核验、严格 SSH、命令计划与读回、原生路由查询/端口转发计划、成对内外网代理、SSO 决策及 iframe 诊断与维护流程。

Windows x64/Python3.12；SSH 依赖随包离线固定分发，仅显式 main.py prepare 时安装到私有环境。双击 main.py 有状态与遮罩凭据窗口，main.py setup 进入同一设置；MCP 启动不安装。私有清单位于工具库用户数据 owner-ops/inventory.json，也可用 OWNER_OPS_HOME 指定独立目录；凭据不随插件版本/Skill复制。密钥只保存文件路径，不复制内容。其他电脑先导入自己的私有清单，不从公共包猜设备地址。

生产写入只在具体任务授权范围内执行；计划哈希、身份绑定、稳定操作ID、原生网关幂等键、备份和读回保护保留。外部 SSH/账号/OS/Codex 权限不绕过。未知写入不重放。命令计划并不能证明用户已经授权，必须由 Skill 对照真实请求。固件和运行中服务的外部并发改动仍需核对；网关没有服务端比较基线的接口，不承诺跨所有外部操作者的原子事务。

设备地址、拓扑、用户名、私钥路径、凭据、日志、备份和真实盘点均不进入公开市场。源码与调用/授权检查见 IMPORT_REVIEW.md，隔离/实机验证范围见市场 docs/owner-ops-validation.md。
