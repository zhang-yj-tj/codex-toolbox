# owner-ops 0.1.11

修复 Windows 长 PowerShell 命令在 SSH 会话已发送 EOF、子进程输入管道仍保持打开时卡住的问题。短启动命令携带预期 Base64 长度，PowerShell 接收完整脚本后才执行。短命令和未知回执的处理沿用原流程。

# owner-ops 0.1.9

同步共享登录注册表锁竞争修复。耗时校验不阻塞其他已有交互查询，锁忙不误报需要重新登录，不附重复手动窗口入口；历史观察不冒称当前窗口状态，未知凭据提交继续禁止重放。原设备、SSH账号、私有清单与授权规则不变。

## 既有功能与历史说明

首次安装完成后检查已有私有设备清单、离线环境和 SSH 凭据，需要登录时直接显示轻量本地输入窗口。用户可选择一个已配置设备，输入用户名、遮罩密码或原私钥文件路径及口令。设备主机身份及账号验证通过、当前用户 DPAPI 加密保存并读回后才报告登录完成。已有本机加密凭据直接复用；后续确需 SSH 而缺少凭据，或在读取/准备操作中收到明确的 SSH 账号拒绝时，自动显示目标设备的同一窗口。未启动的 prepared 写入保持该状态；已有 running/unknown/completed 操作保留原回执。需要独立重新认证时使用 `main.py login --device ID --reauthenticate`，完成后先读取 `operation_status` 核对原写入状态。

实际路由器的 Web 登录沿用已部署私有 `login_payload` 与经过验证的 HTTPS 接口。其用户名/密码至登录参数的转换协议未被本包验证，缺少此凭据时使用已授权的原生 Web 登录或已有适配器，没有通用 SSH 凭据窗替代。

# owner-ops 0.1.6

Windows 自动执行的虚拟环境 Python 子进程使用从创建起隐藏、由重定向器后代继承的控制台，保持 MCP stdio、CLI 返回码和既有授权范围。虚拟环境的本地 pip bootstrap 同样使用该方式启动。确需凭据等人工输入时，优先使用已核验 windows-cowork 的受控首次非激活入口，或按[运维 Skill](skills/manage-operations/SKILL.md) 使用明确的手工入口。

# owner-ops 0.1.5

Issue #9 新增 POSIX 长脚本修复。完整脚本（含工作目录前缀）超过 4096 个 UTF-8 字节时，通过短 SSH 命令和独立 stdin 发送；远端收到结束标记后才执行，保留多行脚本、中文和结尾换行。脚本本身的 stdin 已结束，`read` 不会读取后续脚本正文。工作目录进入失败时终止脚本。Windows 原短 EncodedCommand 和长 PowerShell stdin 路径继续使用。

SSH 命令传输失败返回 `SSH_COMMAND_FAILED`、`ssh_stage` 和 `exception_type`，异常回执包含可读诊断和未知状态。命令超时、缺失退出状态或旧回执仅记录空错误时均须独立读回，原操作 ID 保持不重放。旧回执展示 `LEGACY_ERROR_DETAILS_UNAVAILABLE`，原始 journal 保持原样。详见 [主机维护 Skill](skills/maintain-servers/SKILL.md) 与 [运维 Skill](skills/manage-operations/SKILL.md)。

# owner-ops 0.1.4

Issue #19：另一进程持有 operation.lock 时，`operation_status` 仍可读取所指定 operation_id 的本地已提交回执。返回 `lock_busy=true`、`snapshot_only=true`，需要网关读回则同时返回 `reconciliation_deferred=true`。锁空闲后正常对账；有副作用操作继续使用互斥锁，未知或已运行的操作不能重放。忙状态仅证明查询时锁被占用，无法据此确定持有者或持续时间。详见 [运维 Skill](skills/manage-operations/SKILL.md)。

# owner-ops 0.1.3

Issue #15：当前用户 DPAPI 调用失败以 `DPAPI_UNAVAILABLE` 报告，CLI 和 MCP 提供 Windows 数字错误、操作类型和恢复指引。受限身份中的已授权读取使用同一验证过的插件入口，在宿主支持的原 Windows 用户上下文中恢复；不会自动重认证、安装、修改 OS 保护或凭据。缓存盘点与实时 SSH 分开核验。有副作用操作仍须先检查现有回执，详见 [运维 Skill](skills/manage-operations/SKILL.md)。

# owner-ops 0.1.2

Issue #9：超过短命令安全长度自动走 SSH stdin，兼容中文旧编码错误，计划/读回/幂等边界保留。 真实与隔离验收范围见仓库 docs/open-issues-20261217.md；市场发布不等于本机已安装或当前会话加载。

# 我的运维工具箱 0.1.1（实验版）

本地 stdio MCP 与四份自动选择 Skill，共用本机设备清单和当前用户 DPAPI 凭据。提供设备/服务核验、严格 SSH、命令计划与读回、原生路由查询/端口转发计划、成对内外网代理、SSO 决策及 iframe 诊断与维护流程。

Windows x64/Python3.12；SSH 依赖随包离线固定分发，仅显式 `main.py prepare` 时安装到私有环境。双击 `main.py` 打开管理窗口，`main.py setup [--device ID]` 是手动单独打开轻量凭据窗的入口；`main.py login [--device ID] [--request-id ID]` 是安装以及需要认证时的受控自动入口。MCP 启动不安装依赖。私有清单位于工具库用户数据 owner-ops/inventory.json，也可用 OWNER_OPS_HOME 指定独立目录；凭据不随插件版本/Skill 复制。密钥只保存文件路径。其他电脑先导入自己的私有清单。

生产写入只在具体任务授权范围内执行；计划哈希、身份绑定、稳定操作ID、原生网关幂等键、备份和读回保护保留。外部 SSH/账号/OS/Codex 权限不绕过。未知写入不重放。命令计划并不能证明用户已经授权，必须由 Skill 对照真实请求。固件和运行中服务的外部并发改动仍需核对；网关没有服务端比较基线的接口，不承诺跨所有外部操作者的原子事务。

设备地址、拓扑、用户名、私钥路径、凭据、日志、备份和真实盘点均不进入公开市场。源码与调用/授权检查见 IMPORT_REVIEW.md，隔离/实机验证范围见市场 docs/owner-ops-validation.md。

## 自动化静默启动

安装阶段运行 `main.py login` 或 MCP 的 `login` 检查需要认证的设备。缺私有清单或离线环境时提供对应配置步骤；已有凭据时只返回本机配置状态。后续 `CREDENTIAL_REQUIRED` 或读取/准备阶段明确 `AUTHENTICATION_FAILED` 绑定实际 SSH 设备并调用同一安全启动入口。重新认证由 `--reauthenticate` 或 MCP `reauthenticate=true` 显式指定设备，验证新凭据前保留旧记录。通过核对已安装、已启用及摘要匹配的 windows-cowork，启动 `background_ui.py --purpose login`，该入口只创建一个 BackgroundTk 根窗口，首次显示不激活、不置顶并保留任务栏。状态、错误与完成回执只含最少固定字段，凭据留在本机。真实窗口及登录状态分别验证。

无受支持后台入口时提供手动 `main.py setup [--device ID]` 及具体限制。密码和私钥口令只在本机遮罩字段输入。普通状态查询、网络故障、SSH 主机身份拒绝、DPAPI_UNAVAILABLE 均不触发重新输入窗口。手动双击的管理窗口继续可用。

## 多聊天并行与占用续接

各聊天可并行读取和准备计划。同一私有目录的写操作串行。apply_plan 返回 waiting 时按 retry_after_ms 等待，随后读回原 operation_status。snapshot_only 表示仍需继续协调，只有 prepared 且原计划、目标和基线仍一致才沿用原 operation_id 与 plan_hash 继续。running 或 unknown 先查实际目标和回执，禁止自动重发。
