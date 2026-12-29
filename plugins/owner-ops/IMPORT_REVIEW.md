## 0.1.12 登录互动恢复兼容审查

## 2026-12-29 监控回执跟进

同步共享启动器的保守监控回执修复；仅在已核验窗口及租约、进程确认退出且终态证据完整时重新读取结果，保留干扰及提交未知保护。真实原场景与安装验收待完成，不新增人工审批断点。

同步四份已审阅共享启动器，保留旧注册表格式、旧未知回执与控制器会话和租约；只有 Git 发布器的显式恢复入口在验证原窗口退出、回执及账号库稳定后允许新的空白登录，不重放旧业务或推断外部授权结果。其他插件的普通登录及审批边界不变。根 AGENTS.md 和分发模板已包含故障反馈、未知回执、会话隔离及真实复验要求，本次无需修改；不得将模拟测试或安装登记当作真实业务验收。

# owner-ops 0.1.9：共享启动器协议同步

复核 manifest、四份运行 Skill、SSH 登录入口及 `interaction_launcher.py`。四个包的共用启动器同步可选 Git 前台回执协议；本包不启用 Git 专用前台请求，原设备、凭据、登录和未知回执处理保持。共享启动器回归通过不代表已验收本包窗口前台或真实 SSH 登录。

下方 OPS-PUBLIC-SSO-01、OPS-DATA-01、OPS-AUTH-INPUT-01、OPS-DPAPI-01、OPS-MISSING-INPUT-01、OPS-IFRAME-01、OPS-SETUP-01、OPS-STDIN-01、OPS-STATUS-01 逐项决定保留；新增、删除及未决人工审批均为 0，运行 Skill 仍允许自动选择。根 `AGENTS.md` 与 `docs/templates/AGENTS.md` 同批同步多仓库安全更新和交互前台原则；本包登录窗尚未适配新前台偏好，本次不自动应用本机全局指令。

# owner-ops 0.1.8：开放Issue维护审查

同步共享登录注册表锁竞争修复。耗时校验不阻塞其他已有交互查询，锁忙不误报需要重新登录，不附重复手动窗口入口；历史观察不冒称当前窗口状态，未知凭据提交继续禁止重放。原设备、SSH账号、私有清单与授权规则不变。

检查最终运行入口、修改后的脚本/桥接和相关测试，并逐项复核下方既有完整断点表。官方认证、明确任务范围、凭据保护、未知写入不重放及宿主强制机制均保留；本次只有传输、进程或登录状态的技术修复，没有新增、删除或尚未决定的人工审批断点。依据为所有者本次修复全部开放Issue及既有授权、静默启动和幂等约定。运行Skill继续允许自动选择。

仓库根AGENTS.md与docs/templates/AGENTS.md分别复核：无需变更。现有能力触发、协作、文件和账号权限规则继续适用；此次不改变使用范围或人工决定，只修实现与诊断。没有自动应用本机全局指令。实际验收和限制记录于本包VALIDATION.json；历史验证不冒充本版新验收。

## 既有完整审查与决定

# owner-ops 0.1.7：首次 SSH 登录及后续认证兜底

所有者要求账号相关插件首次安装检查并主动显示必要的本地轻量登录窗口，后续确需认证且未登录时通过同一入口兜底，已有登录直接复用。0.1.6 的后台入口只打开通常状态窗口，再需要用户打开另一个 Tk Toplevel 凭据窗口，无法保证该子窗口兼容首次非激活显示。本次保留手动管理入口，自动化的 `main.py login`、MCP `login` 与真实缺少 SSH 凭据的操作统一使用 `interaction_launcher.py`、`background_ui.py --purpose login` 和一个 BackgroundTk 根窗口。初次选择一个现有私有 SSH 设备，不要求依次录入其他设备。后续窗口绑定实际缺凭据的设备；另一个目标已有活动窗口时保持交互隔离。无私有设备清单、无已核验离线环境、DPAPI 失败或本机凭据文件无法读取时返回对应真实状态，不猜设备、强制重输或安装环境。

实际最终入口检查涵盖 portable manifest、mcp.json、四份运行 Skill 及 `agents/openai.yaml`、README、main.py 工具分发/登录/手动管理及 stdio、共用启动器的安装/摘要/设备范围/回执、background_ui.py 的单根入口、ownerops/setup_ui.py 的遮罩输入/运行时核验/验证/保存/取消/队列/私有回执、ownerops/runtime.py 的离线依赖及解释器、ownerops/state.py 的 Store/DPAPI/私有清单/锁和 journal、ownerops/transport.py 的严格 SSH 和实际路由器认证、ownerops/operations.py 的预览/应用/状态、ownerops/frames.py 的 HTTP 和内嵌检查。自动窗口保留任务栏且不从子进程启动第二个 GUI。候选凭据只在用户选定设备的 SSH 严格身份验证通过后，以既有 DPAPI 格式保存并读回；密钥内容留在原文件，持久化仅保存路径/口令。取消发生在提交之前时保留原账号，已开始原子提交时等待实际结果，未知提交不冒称取消或成功。保存前核对当前 inventory 与原凭据快照，避免覆盖验证期间出现的新配置。登录回执仅含交互 ID、状态、configured 及固定错误码，绑定已登记的私有路径、home 和设备。

现有 `apply_plan` 在原有锁内验证预览 hash、inventory hash 和 prepared 状态后、journal.claim 前检查该 SSH 设备的真实凭据是否存在；缺失时返回目标登录兜底且维持原操作 prepared。SSH 服务器明确拒绝已保存凭据时，读取和准备操作也调用 `main.py login --device ID --reauthenticate` 或等效 MCP 路径，验证新凭据前保留旧记录。已有 running/unknown/completed 或执行中结果未知的写入仍使用原回执，不自动弹窗、不因认证而重发；独立重新认证后先查 `operation_status`，再决定业务。主机密钥未知/变化、网络失败或 DPAPI 不可用仍按既有实际原因处理，不触发重新输入。已保存账号的 `ready` 表示本机凭据配置可读，实时认证仍以业务实际连接为准。

Web 路由器认证实际代码是 `ownerops/transport.py` Router 构造函数，通过既有校验过的 HTTPS 原生 `/Action/login` 接口提交本机 Store 保存的 `login_payload`。包和私有配置的公开架构没有可核验的用户名/密码转换协议。该特殊认证保留实际原生登录方式或已有已验证的适配器；没有实现任意 Web 密码转成 login_payload，也不会把缺少此数据误导到 SSH 窗口。

| ID | 最终状态及位置 | 明确决定依据 |
|---|---|---|
| OPS-PUBLIC-SSO-01 | 保留逐服务公网 SSO 决定，内网无 SSO；configure-gateway Skill、operations.py prepare_gateway | 既有公网逐服务 SSO 规则 |
| OPS-DATA-01 | 保留已授权对象直接执行、未授权数据删除或扩大范围须明确选择；configure-network、maintain-servers、configure-gateway | 既有数据保护与任务范围决定 |
| OPS-AUTH-INPUT-01 | 修改必要认证输入路径；main.py login/dispatch、background_ui.py、setup_ui.py、manage Skill 与子 Skill，首次及 SSH 缺凭据或读取/准备操作确有账号拒绝时自动显示单根遮罩窗口，正常已存凭据复用，用户在本机输入。明确设备的 reauthenticate 参数保留旧记录直至新验证保存，SSH 主机信任与 Router 特定原生协议保留 | 本次统一首装和后续登录兜底要求，包含真实 SSH 账号拒绝时重新认证；既有共享凭据、主机身份、证书/平台权限和不擅自退出换号决定 |
| OPS-DPAPI-01 | 保留当前 Windows 用户 DPAPI、结构化恢复与不自动重输规则；state.py、setup_ui.py、main.py、所有 Skill | 既有 Issue #15 及实际宿主权限和当前用户绑定决定 |
| OPS-MISSING-INPUT-01 | 保留必要设备/对象输入；缺清单、SSH 设备凭据引用或未准备运行环境时报告实际状态，使用本人选择的配置 | 既有实际运维目标与不猜测私有清单要求 |
| OPS-IFRAME-01 | 保留已确认的 www 内嵌修复授权规则；configure-gateway、maintain-servers | 既有明确内嵌来源及认证边界决定 |
| OPS-SETUP-01 | 修改登录可视化启动，离线 runtime.prepare 仍仅在明确安装请求时执行。共用启动器只使用实际已安装且摘要核实的控制器及现有运行时，手动入口仅用于真实需要 | 本次统一登录体验，以及保留显式安装、不新增依赖和不抢前台的决定 |
| OPS-STDIN-01 | 保留长脚本传输、主机/预览绑定、原授权范围和回执不重放；operations.py、transport.py | 既有 Issue #9 与命令传输决定 |
| OPS-STATUS-01 | 保留锁竞争只读回执、对账、未知写不重发；新增 prepared 真实缺 SSH 凭据的 claim 前检查 | 既有 Issue #19 与本次缺登录时原请求兜底决定 |

最终保留两类条件式人工授权边界（公网 SSO 决定、未授权数据/范围变更）。必要凭据输入与运行环境、官方/OS 权限独立列明。新增或删除包内人工审批均为 0，未决 ID 为空。无新增第三方运行依赖、储存格式、信任策略、凭据格式或自动网络写入。全部四份运行 Skill 继续设置 `allow_implicit_invocation: true`。

两份仓库规则复核：根 `AGENTS.md` 现有静默启动、受控单根 Tk、任务验收及导入审查规则已经覆盖本包修改，无需专属改动；`docs/templates/AGENTS.md` 在“账号、运维与操作边界”已同步首装轻量登录、有效账号复用、操作兜底、本机遮罩输入及实际外部认证协议限制，与本包当前能力及缺少原生 Web 密码映射的条件一致。模板改动与应用本机全局设置分别验证。

专项 17 项全部通过，使用独立临时设备清单、内存凭据 Store 和合成 SSH 验证器，覆盖精确设备、首次缺凭据、已有复用、明确账号拒绝的自动兜底和独立 CLI/MCP 重新认证、网络/主机身份/DPAPI 不触发、遮罩及主线程队列、多击保护、取消后保留、提交时取消实际读回、保存结果未知时禁止换设备或重试并保留未知回执、拒绝覆盖并发变更、保存后读回、固定私有回执、prepared 不 claim 及 running/unknown/completed 不重放。原远端合成业务测试补显式合成已配置 SSH 凭据前提；静默解释器包装专项 10 项全部通过。原 40 项在受限 Windows 身份复跑为 33 通过、1 平台跳过、6 项真实 DPAPI protect 因执行身份限制报错；未修改、跳过这些真实 DPAPI 验证。完整原用户上下文测试及实际窗口映射验收由本批次独立执行记录核对。未测试真实设备登录、生产写入、真实账号或密钥、真实 Web 认证，也未进行本机安装或注册。

# owner-ops 0.1.6：自动工具静默启动

复核最终 manifest、stdio MCP、四份 Skill、main.py、ownerops/runtime.py 和受控 background_ui.py 入口。离线依赖准备、受当前授权触发的交互设置解释器转接及 MCP/CLI 解释器转接均使用下述首次隐藏的专用控制台，保持环境过滤、命令和 stdio。CPython 3.12 的 Windows venv 重定向器启动真实 Python 时使用创建标志 0，并仅转交标准句柄相关 startup flags。给外层 venv 重定向器单独设置 CREATE_NO_WINDOW 不能保证真实 Python 及 ensurepip 的后代静默。venv 子进程采用 CREATE_NEW_CONSOLE 与 STARTF_USESHOWWINDOW/SW_HIDE，使专用控制台从创建起隐藏并由后代继承。先创建无 pip 的 venv，再显式运行原离线 ensurepip 参数，保持 VIRTUAL_ENV、工作目录、PYTHONHOME/PYTHONPATH 清理、输出捕获和异常。受控单根 Tk 入口允许注入已核验的 BackgroundTk，普通手工界面保留。自动流程优先复用凭据和无界面工具；确需凭据输入按受控首次非激活路径或明确的手工入口处理。

- 仓库根 AGENTS.md：需修改并在同一源码变更加入 Windows 非交互进程从创建起静默、保留 MCP stdio、隐式 bootstrap 和重试采用相同规则，以及 GUI 首次显示不激活的要求。最终入口已按适用条款复核。
- docs/templates/AGENTS.md：需修改并同步加入“工具静默启动与前台保护”段落，限制自动打开网页/终端等展示行为，明确真实手工输入与宿主安全机制。该模板同步与应用到用户本机是两项操作。
- 最终断点沿用此前逐项决定依据和触发条件（OPS-PUBLIC-SSO-01、OPS-DATA-01（两类条件式人工授权边界）；必要输入/认证 OPS-AUTH-INPUT-01、OPS-DPAPI-01、OPS-MISSING-INPUT-01；原范围和技术守卫 OPS-IFRAME-01、OPS-SETUP-01、OPS-STDIN-01、OPS-STATUS-01）。实际安装/认证/宿主批准由原明示授权及实际平台机制处理。本次修复依据所有者要求工具静默启动，未新增、删除或修改业务人工审批；待决 ID：无。运行 Skill 的自动选择仍明确启用。
- 验证：test_quiet_wrappers 8 项、test_owner_ops 的 PackagingTests 2 项通过（解释器转接参数与无依赖的 MCP 拒绝路径均检查）。测试验证 Windows 原生 CREATE_NO_WINDOW 子进程 GetConsoleWindow()==0 且 stdin/stdout 往返完整；真实无 pip 临时 venv 重定向器与其默认启动的后代 Python 返回相同的控制台 HWND 且 IsWindowVisible=false，stdin/stdout 完整。Mock 检查命令、stdio、环境及离线 bootstrap 的隐藏创建参数。{limit}

# owner-ops 0.1.5：POSIX 长命令及传输回执复核

真实只读验收已补齐：已安装 0.1.4 在原 OpenWrt 目标对全新精确 10,212 字节纯注释/输出脚本复现空文本 EOFError 和 unknown，未重放。修复源 0.1.5 通过真实 MCP initialize/tools/list/prepare/apply/status，两个 OpenWrt 新操作分别传输 10,212 和 28,000 字节，后者含 Unicode、引号、heredoc 和 EOF read，独立读回均为 12,000 字节；Windows 新操作执行 14,000 字节 PowerShell 并核对数字 42。每项仅一次执行、正文及读回 exit 0、唯一标记各一次、两次状态查询均 completed。没有远端文件、服务或配置写入，没有 SFTP，也未读取或重放旧业务部署脚本。设备具体 SSH 产品/长度上限仍未知。此为修复源实测，本机原生版本及发布状态另核对。

Issue #9 新增 OpenWrt POSIX 长脚本接收失败的真实报告，准备阶段接受约 10 KiB 脚本，执行返回空错误及 unknown。旧传输直接把完整脚本放入 SSH exec 请求，部分 SSH 服务实现有较小的长度上限；设备的具体上限及原异常类型尚未确认。旧 Windows 长脚本的 stdin 方案继续使用。

本次 POSIX 路径按完整脚本（包括工作目录前缀）的 UTF-8 字节数计长，4096 字节及以下走原 exec，超过则通过短命令及 SSH stdin 发送脚本与独立随机结束标记。远端全部读取后先核验结束标记再 eval，在原 shell 执行，保留脚本结尾换行，脚本 stdin 已达到 EOF；传输截断时返回失败并阻止执行。准备阶段检查编码、NUL 和完整脚本字符数。POSIX 工作目录进入失败时终止整个脚本，防止后续语句在错误目录运行。Windows 原有路径和脚本约束保持。执行和独立读回共用分流规则。

`transport.run` 将 channel 打开、exec、stdin 发送与结束、输出和退出状态纳入阶段诊断。命令超时关闭本次 channel，覆盖 Paramiko exec 确认等待及 stdin 传输的停顿；连接打开仍使用原 SSH session 超时。异常回执仅包含固定错误文本、阶段和类型，避免携带原异常内可能存在的命令或数据。清理尝试覆盖 exec 失败，缺少远端退出状态判为未知。channel 和 SSHClient 清理中的二次异常保留首要诊断，单独的 SSHClient 清理失败也提供脱敏阶段错误。原绑定计划、独立读回、锁、unknown 与不重放规则继续生效。历史持久化空错误通过只读回执视图说明 `LEGACY_ERROR_DETAILS_UNAVAILABLE`，保留原 journal 内容，不推测缺失的异常阶段或类型。未新增远端脚本文件、SSH 依赖、服务端改动或信任机制。

最终审查沿 plugin.json / mcp.json → main.py CLI/stdio 工具入口 → operations.py prepare_command、apply 和 operation_status → transport.py 严格 SSH、run、run_posix、run_powershell → state.py 结构化错误、脱敏、锁和 journal。复核 setup_ui.py 凭据、runtime.py 离线准备、四份 Skill 及隐式选择配置；未修改设置入口、准备机制、网关和路由授权规则。两份仓库 AGENTS.md 最终复核均无需修改。根开发规则原已覆盖包版本、策略、测试、摘要及发布，传输内部修复无需新增构建、安装或审批规范；分发模板的运维触发场景、账号复用、授权范围及协作偏好仍准确，本次不添加业务能力或变更这些条件。

| ID | 最终处理 | 所有者决定与适用范围 |
|---|---|---|
| OPS-PUBLIC-SSO-01 | 保留公网逐服务 SSO 决定与内网无 SSO | 沿用已明确的代理规则 |
| OPS-DATA-01 | 保留已授权对象直接执行、超范围操作明确选择的条件 | 沿用已明确的数据保护与任务范围 |
| OPS-AUTH-INPUT-01 / OPS-DPAPI-01 | 保留凭据共享、必要认证输入及原用户恢复指引 | 沿用已授权的凭据复用与真实宿主权限范围 |
| OPS-MISSING-INPUT-01 | 保留必要设备和对象信息输入 | 沿用明确的运维目标和信息要求 |
| OPS-IFRAME-01 / OPS-SETUP-01 | 保留已确认内嵌修复规则和明确安装请求条件 | 本次修复无需额外人工许可 |
| OPS-STDIN-01 | 扩展既有长脚本传输至 POSIX，添加完整接收校验与目录失败终止 | Issue #9 修复目标；原命令范围、主机身份、读回及不重放保护沿用 |
| OPS-STATUS-01 | 保留锁竞争只读回执与对账规则；补充旧空错误的只读说明 | 沿用 Issue #19 锁竞争约束及 Issue #9 非空错误反馈范围，旧回执及原操作 ID 保留 |

最终保留两类条件式人工授权边界（公网 SSO 决定、未授权数据/范围变更），新增人工审批 0、删除人工审批 0、未决项 0。认证输入和外部宿主授权单列。全部四份运行 Skill 继续允许隐式选择；原凭据、主机信任和数据库结构保持。

专项验证在原 Windows 用户上下文运行，共 40 项，39 项通过、1 项不适用平台跳过，0 失败/错误，耗时 6.461 秒。涵盖真实 Windows DPAPI 合成凭据、并发操作锁、Windows 短/长通路及旧中文编码、POSIX UTF-8 字节边界、实际本地 POSIX shell 中的多行脚本、heredoc 和 stdin EOF、完整结束标记及截断阻止执行、含引号目录和目录失败、计划/独立读回绑定、空异常与无退出状态诊断、exec 确认超时及不重放、channel 和 SSHClient 同时清理失败时的首要诊断、单独 SSHClient 清理失败时的脱敏诊断、旧回执只读展示及隐式选择配置。本地与合成传输测试未执行原部署脚本。真实远端只读验收与发布、安装、实际加载另行核实。

# owner-ops 0.1.4：并发状态查询复核

Issue #19：独立进程的 apply_plan 占用全局操作锁时，原 `operation_status` 同样因锁竞争失败。现有操作锁仍为独占、非阻塞，所有 apply 及网关对账仍须持锁；状态调用仅在实际锁竞争时使用 SQLite 已提交的指定操作回执。返回 `lock_busy`、`snapshot_only` 及 `reconciliation_deferred`；对账延后期间不读取远端网关、不修改 SSO 决定或回执。锁空闲后恢复原有读回规则。锁本身未记录持有者及开始时间，因此忙状态不推测其他操作的身份、计划内容或时长。其他文件权限和 I/O 错误仍按实际错误报告。

最终复核 plugin.json、mcp.json、main.py 中的 CLI/stdio 工具入口及工具描述 → state.py 中的 Windows/POSIX 文件锁、SQLite journal → operations.py 中 apply、operation_status、remember_sso 和网关读回 → runtime.py 中共用操作锁的离线环境准备及四个 Skill／agents/openai.yaml。既有凭据、主机校验、计划哈希绑定、未知状态保护、读回和包依赖均未改变。

| ID | 最终处理 | 所有者决定与适用范围 |
|---|---|---|
| OPS-PUBLIC-SSO-01 | 保留公网逐服务 SSO 决定与内网无 SSO | 沿用已明确的代理规则 |
| OPS-DATA-01 | 保留已授权对象直接执行、超范围操作明确选择的条件 | 沿用已明确的数据保护与任务范围 |
| OPS-AUTH-INPUT-01 / OPS-DPAPI-01 | 保留凭据共享、必要认证输入及原用户恢复指引 | 沿用已授权的凭据复用与真实宿主权限范围 |
| OPS-MISSING-INPUT-01 | 保留必要设备和对象信息输入 | 沿用明确的运维目标和信息要求 |
| OPS-IFRAME-01 / OPS-SETUP-01 | 保留已确认内嵌修复规则和明确安装请求条件 | 本次无需真实系统写入或安装 |
| OPS-STDIN-01 | 保留长脚本传输、脚本限制和原回执不重放 | 沿用 Issue #9 已明确的范围 |
| OPS-STATUS-01 | 新增技术性锁竞争路径，只读指定操作回执，网关对账仍需原操作锁 | Issue #19 要求忙时状态可读、写操作继续互斥，不强制解除他人操作锁或终止进程 |

最终保留两类条件式人工授权边界（公网 SSO 决定、未授权数据/范围变更），新增人工审批 0，删除人工审批 0，未决项 0；认证输入与外部宿主授权单列。全部四份运行 Skill 继续允许隐式选择。没有新增依赖、注册、安装、数据库迁移、跨任务共享计划内容或锁持有者识别机制。

Windows 原用户上下文隔离复验：独立 Python 进程从真实 apply 调用进入命令执行阶段，实际持有 OS 文件锁，远端传输替换为同步合成夹具。竞争 apply 被拒绝，waiting 回执仍为 prepared；独立 stdio MCP 进程同时查询 prepared、running、unknown（已丢失响应的网关 PUT）三种回执。0.1.2 原安装包在三次状态请求均真实返回 `Another operation is running; inspect status before retrying`；0.1.4 三次均成功返回对应状态、忙状态及快照标记，unknown 网关回执延后对账。持锁 apply 在释放夹具后正常完成；正常 status 读取及网关对账恢复，SSO 决定仅在匹配实际网关后记录，原稳定 operation_id 再 apply 不产生第二次 PUT。27 项专项测试全部通过，包含真实 Windows DPAPI 合成凭据、失联及不重放回归。生产 SSH/网关写入、其他会话长操作及本机安装或注册未执行；本次验证覆盖真实锁竞争、journal 和 stdio 入口，以及受控合成传输。

最终完整回归 355 项：353 通过、2 环境跳过，0 失败/错误，380.620 秒，退出码 0。共用管理 Skill 结构及隐式调用校验通过，MCP initialize 为 0.1.4。最终仅补验证记录和目录锁，提交归档另行独立校验；未修改运行代码或本机安装。

# owner-ops 0.1.3：DPAPI 执行身份恢复复核

Issue #15 涉及已保存凭据在受限 Windows 执行身份中的读取失败。按照所有者已明确的共享凭据使用授权、最小范围宿主执行及外部 OS 权限边界，提供结构化错误和原用户入口恢复说明。现有 DPAPI 加密格式、用户绑定、凭据路径、SSH 主机验证及远端权限保持，错误码仅表明 DPAPI 调用未成功，未据此判断账号失效或推断 Windows 令牌/SID 的具体差异。

最终审查沿 plugin.json / mcp.json → main.py CLI、stdio 和状态窗口 → state.py DPAPI、错误脱敏、Store → operations.py 计划及读回事务，复核 setup_ui.py 的既有凭据加载、验证保存、错误提示，并核对四份 Skill 与相互引用及隐式选择配置。离线依赖、SSH/网关/路由传输和 iframe 机制保持原完整审查中的约定与限制。

| ID | 最终处理 | 所有者决定与适用范围 |
|---|---|---|
| OPS-PUBLIC-SSO-01 | 保留公网逐服务 SSO 决定与内网无 SSO | 沿用已明确的代理规则 |
| OPS-DATA-01 | 保留已授权对象直接执行、超范围操作明确选择的条件 | 沿用已明确的数据保护与任务范围 |
| OPS-AUTH-INPUT-01 | 保留缺少/确需更新认证的遮罩输入；修改 DPAPI 不可用时的提示及窗口提交状态 | 已保存凭据持续复用；身份限制不触发重新输入、清除或替换凭据 |
| OPS-MISSING-INPUT-01 | 保留必要设备和对象信息输入 | 沿用明确的运维目标和信息要求 |
| OPS-IFRAME-01 / OPS-SETUP-01 | 保留已确认内嵌修复规则和明确安装请求条件 | 本次无需安装或变更用户服务 |
| OPS-STDIN-01 | 保留长脚本传输、脚本限制和原回执不重放 | 沿用 Issue #9 已明确的范围 |
| OPS-DPAPI-01 | 新增技术性错误标识、原用户恢复提示和结构化失败回执；保持宿主强制授权为外部机制 | 所有者明确要求尊重当前用户绑定，允许已授权操作通过受支持的最小宿主执行恢复；不放宽全局权限，不为已授权操作设置额外人工等待点 |

最终保留两类条件式人工授权边界（公网 SSO 决定、未授权数据/范围变更），新增人工审批 0，删除人工审批 0，未决项 0；认证输入与实际宿主授权单列。全部四份运行 Skill 允许隐式选择。没有新增第三方依赖、注册、安装、全局策略或源码内的账号切换机制。

本机实际 CLI 验收：0.1.2 安装版与 0.1.3 源码版分别先在受限身份只读 devices，均真实触发 DPAPI 失败；0.1.3 返回 `DPAPI_UNAVAILABLE` 和恢复信息。`services` 在同一受限身份返回缓存，独立标记。随后分别在原用户宿主上下文执行同一版本入口，两次 devices 均成功，OpenWrt 的固定 identity 视图经既有严格 SSH 主机校验实际退出 0、有身份输出。0.1.3 源码 stdio 在受限身份工具调用返回 `isError`、结构化 DPAPI 错误、数字 Windows 错误与恢复信息。26 项 owner-ops 专项测试全部通过，覆盖旧凭据损坏后的错误、异常返回及未知状态不重放，其中测试凭据为独立临时合成夹具。遮罩设置窗口的新 DPAPI 错误显示仅经源码审查，未操作真实凭据窗口。未更新本机插件缓存或原生注册；未测试生产写入、改变 Windows 执行身份保护或修改凭据文件。源代码实际复验与安装加载、市场发布分别记录。

最终全仓重新运行 349 项：347 通过、2 环境跳过、0 失败/错误，368.674 秒。Windows 包的 CRLF 导致首轮 Git 快照摘要不一致，统一 LF 并重锁后原单项和完整回归均通过。最终仅补验证文档与目录摘要；提交归档再独立校验。未更新真实插件安装或注册。

# owner-ops 0.1.2：打开问题修复复核

Issue #9：超过短命令安全长度自动走 SSH stdin，兼容中文旧编码错误，计划/读回/幂等边界保留。

所有者本次明确要求修复全部打开 Issue，实测修复后关闭；既有自动反馈、凭据复用、Gogs-only main 规则适用。逐项重新追踪修改入口、对应 Skill、MCP/CLI、状态与实际传输。

| ID | 最终处理与触发条件 |
|---|---|
| OPS-PUBLIC-SSO-01 | 公网逐服务既定SSO决定、未决定询问；内网无SSO不变 |
| OPS-DATA-01 | 具体对象/操作已授权直接执行，未授权数据或范围变化先确认 |
| OPS-AUTH-INPUT-01 | 共享既有凭据，缺失/确实失效才输入；主机信任和密钥边界不变 |
| OPS-MISSING-INPUT-01 | 必要设备/对象/目录输入保留，不增加批准 |
| OPS-IFRAME-01 / OPS-SETUP-01 | 既定内嵌检查及明确安装请求规则保留；本次不改路由/服务或安装 |
| OPS-STDIN-01 | 长脚本改走独立SSH stdin，无远端脚本文件；原计划/主机/读回/unknown不重放不变，技术上限在准备时检查 |

新增人工审批0，删除人工审批0，未决项0。上述保留/技术调整均依据现有所有者决定和本次修复目标，不推断未来审批移除。所有运行 Skill 继续 allow_implicit_invocation=true。本次无新第三方依赖、常驻服务、全局权限或本机安装/缓存更改；发布只到既有 Gogs main。原完整审查和来源保留如下，当前变更与真实/夹具验收见 docs/open-issues-20261217.md。

# owner-ops 0.1.1：仓库所有者地址修正

所有者已将项目转入个人账号zhang-yj，本版本将本包仓库/市场/Issue的可执行地址改为该账号名下；不创建仓库、不改认证权限或既定人工断点、不安装本机。固定第三方来源与原始证据保留，历史加密标识仅用于读取原凭据，不能成为网络目标。所有运行Skill的主动选择策略与既定确认条件保持。

ADDR-OWNER-01：地址变更由本次明确迁移要求授权；最终没有新增/删除人工审批。入口仍为既有Skill/MCP/脚本，仅Git发布器与导入器增加同账号旧凭据的只读兼容。版本与内容摘要同步更新；迁移验证见仓库docs/owner-migration.md。

# 我的运维工具箱 0.1.0 最终包审查

本包为原创 Windows x64 / CPython 3.12 stdio MCP + 四份自动选择 Skill。发布目标为本市场的 Gogs main；不发布个人设备清单、地址、账户、密钥路径、真实日志和盘点结果。不增加远端代理服务，不部署新管理网页。私有清单独立于版本，所有 Skill 共用当前 Windows 用户的 DPAPI 凭据。

## 实际检查覆盖

| 入口 | 已读与追踪 | 范围/限制 |
|---|---|---|
| plugin.json / mcp.json | main.py CLI、无参数 GUI、setup、prepare、stdio 注册和工具分派 | 注册成功与当前会话加载分别验证 |
| 四份 skills/*/SKILL.md → agents/openai.yaml | 设备盘点、网络、代理/SSO/iframe、主机维护全文；全部 allow_implicit_invocation=true | 自动选择不授予额外系统权限 |
| main.py → ownerops/state.py | 私有清单、共享 DPAPI、脱敏、文件锁、SQLite 计划及操作状态 | 真实凭据只在本机，公版没有静态密码 |
| main.py → runtime.py / setup_ui.py | 固定离线 wheel、哈希、独立 venv、显式准备、遮罩窗口、认证后保存 | MCP 启动不安装；失败不覆盖旧凭据 |
| operations.py → transport.py | 严格 SSH 主机校验、原文件密钥引用、Windows PowerShell、原生路由登录及 show、DNAT、网关 GET/PUT | 任意 SSH 命令在用户账号权限内运行，没有伪装成沙箱；不自动信任主机 |
| prepare/apply/status | 任务范围、主机/清单绑定、基线、备份、操作 ID、原生幂等键、独立读回、未知状态不重发 | 网关没有服务端 CAS，不能保证与所有外部操作者原子并发 |
| frames.py → configure-gateway | 真实查询保留而输出去查询、重定向、父 frame-src 与子 frame-ancestors/XFO 分开 | 登录 Cookie、JS 跳出及实际交互仍需浏览器验收 |
| 当前设备原生界面与服务 | 实测路由 show 请求；当前前端 cflow TYPE=data/KEYWORDS 空串；DNAT 删除原生 action=del；实际网关原生源码与幂等行为 | 固件升级要重新核对，连接监控不等于永久历史日志；写操作未在生产制造变更测试 |
| 依赖 | 六个固定 wheel 的元数据、许可证、依赖关系、摘要及实际离线安装/SSH 调用 | 来源与摘要见 DEPENDENCIES.json；不声称对密码库二进制做了形式化证明或全量逆向 |

## 最终完整人工断点与决定

依据为所有者本次明确运维要求、明确发布并安装选择，以及适用的全局 AGENTS 数据保护规则。这里只记录决定摘要，不转载私人对话。原创包无上游人工断点；没有被隐藏的依赖 Skill、额外总审批或全轮手动调用限制。

| ID | 来源与最终状态 | 最终位置 / 条件 | 明确决定及适用范围 |
|---|---|---|---|
| OPS-PUBLIC-SSO-01 | 按用户要求新增，保留 | configure-gateway/SKILL.md；operations.py prepare_gateway 的 PUBLIC_SSO_CHOICE_REQUIRED | 用户要求公网逐服务询问是否 SSO；已明确说明不再重复问。内网明确 none。不能把其他服务的决定当作本服务授权 |
| OPS-DATA-01 | 全局数据保护规则保留 | configure-network、maintain-servers、configure-gateway；删除、覆盖、丢弃数据或扩大范围未获具体授权时 | 用户提供 AGENTS 要求高影响数据变更明确确认；明确对象和操作已授权则直接执行，不新增重复确认 |
| OPS-AUTH-INPUT-01 | 按用户要求新增，必要认证输入 | setup_ui.py credential_window；共享凭据缺失或用户明确要求重新认证 | 只首次询问并保存到系统，其他 Skill/版本直接复用。网络、权限、主机身份错误不误判密码失效。US 仅文件引用，不存私钥内容 |
| OPS-MISSING-INPUT-01 | 必要信息输入，非审批 | 选择设备、路由歧义、缺少确切对象/端口/项目范围 | 仅补完成真实任务所需信息；不能把缺少参数伪称例行批准。匹配多服务的通配路由必须展示实际影响，不能擅改无关服务 |
| OPS-IFRAME-01 | 用户新增规则，直接实施而非审批 | configure-gateway / maintain-servers；维护 Web 项目时 | 自动检查已确认 www→US→家中入口的应用代码、反代头和实际内嵌；阻挡时在该维护范围内修复。限定明确父来源，保留登录和其他 CSP，不加全网通配、不关闭 SSO。新来源或其他项目不能借此取得授权 |
| OPS-SETUP-01 | 已授权安装，重复总询问不触发 | main.py prepare / runtime.py | 用户明确要求发布并安装本机；可准备独立离线依赖及原生安装，只安装本包，不更新无关插件。后续自动使用不会自行安装新依赖 |

最终保留 **2 类条件式人工授权边界**：公网 SSO 决定、未授权数据/范围变更。首次认证与必要信息输入分别单列。未知/变化 SSH 主机密钥拒绝、HTTPS 校验、OS/Codex/服务端认证是外部强制机制，包不修改信任记录或关闭校验。未收到主机信任策略的新决定，因此没有实现 TOFU 或密钥替换入口。

所有者未限定本包只保留一个断点。待决的包内审批项：无。没有新增统一“发布前再批准”、已授权运维前再批准或 iframe 修复前再批准。计划/哈希/主机绑定是自动校验，不是人类等待。

## 验证与交付边界

21 项隔离单元测试通过，包括共享 DPAPI、成对代理/SSO、已验证的公网 SSO 决定跨实例复用、LAN-only 关闭公网、重复/丢响应、基线变化、主机身份变化、Windows 工作目录、原生 DNAT del、cflow 只读参数及 iframe 语义。真实 stdio 初始化/工具发现及五台设备管理通道只读验收通过；四台 SSH 身份与路由 HTTP、网关原生读取均实际验证。真实 iframe HTTP 跳转到登录页通过，不冒称已登录业务的内嵌交互验收。

没有为了测试创建生产端口转发、改代理、重启远端或修改业务代码。隔离写入测试不是生产写入验收；FreePBX 容器存在也不等于电话业务健康。市场发布、用户本机准备/注册、当前会话实际加载分别报告。仓库完整测试与最终安装验证见 docs/owner-ops-validation.md。

静默转发专项复验：Windows 默认标准句柄继承会在新增静默创建选项时丢失输出或等待输入。现对转发型调用显式传递 stdin/stdout/stderr，保持原退出码；10项包装器专项通过，其中9次真实进程链使用合成子程序验证JSON输入输出、stderr、退出23及直接/venv隐藏状态，另验证真实文本工具的Unicode流和错误退出2。不将合成MCP入口子程序等同于实际Adobe/Blender业务验收。该未发布回归与修复记录见市场Issue #27；无新审批点，两份AGENTS的标准流保留规范持续适用。

## 0.1.10 多聊天审查

各聊天可并行读取和准备计划。同一私有目录的写操作串行。apply_plan 返回 waiting 时按 retry_after_ms 等待，随后读回原 operation_status。snapshot_only 表示仍需继续协调，只有 prepared 且原计划、目标和基线仍一致才沿用原 operation_id 与 plan_hash 继续。running 或 unknown 先查实际目标和回执，禁止自动重发。

已检查运行入口、锁的获取与释放、Skill、manifest 和原验证记录。依照所有者本轮明确的并行与等待要求保留已有授权和人工断点，未增加人工确认。仓库根 AGENTS.md 的发布开发规则继续适用，分发模板 docs/templates/AGENTS.md 已同步多聊天续接与独立修复职责。

## 0.1.11 Windows 长脚本传输审查

合成 Paramiko SSH 通道传输了 213880 字节和 SSH EOF。测试服务保持 Windows PowerShell 子进程的输入管道打开时，旧引导程序在 `receive_output` 超时。改为完整定长读取后，子进程在输入管道打开及关闭两种情况下均只执行一次，Unicode 输出正确。真实 PowerShell 回归还验证了显式退出码及截断拒绝。生产 OpenSSH 和原设备仍需另行验收。

仓库根 AGENTS.md 和分发模板 docs/templates/AGENTS.md 已审查。补丁仅调整既有 SSH 路径的传输，现有触发条件、授权、主机身份校验、未知结果读回及禁止自动重放规则继续适用。无需修改两份 AGENTS.md。
