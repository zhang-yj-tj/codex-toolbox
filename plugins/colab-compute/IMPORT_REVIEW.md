## 0.1.12 清空旧缓存时兼容入口同步

真实安装器已清空旧版包目录，0.1.11 需要旧包内脚本存在才会迁移。复核 hook_admin.py 的精确命令、独立脚本、旧版本路径、备份及升级测试。仅对原命令完整一致且原独立入口内容与新包一致、旧包文件缺失或一致的情况更新。保留 0.1.11 的四项授权和宿主独立审阅断点。根 AGENTS.md 和 docs/templates/AGENTS.md 已覆盖配置保留、核对与审阅，无授权、能力或协作范围变化。

## 0.1.11 归档时限内核对远端与回执

0.1.10 真实受信主线程归档后，Google 列表已无该实例，原回执仍 owned。核对 colab.py、batch.py、main.py、hook_admin.py、session_end.py、插件注册、Skill、README、回归与分发配置。旧新入口均须本人审查，命令固定安装目录，只迁移已核对的旧命令与脚本，保留备份。保留 COLAB-AUTH-01、COLAB-AUTH-02、COLAB-RUN-01、COLAB-RECOVERY-01，未增删人工断点。根开发规则和 docs/templates/AGENTS.md 已覆盖专属实例、保存和核验、未知状态与用户授权，无需增改。遵守宿主和 Windows 进程期限，未增设后台服务或任务。

对照 Google 官方 Colab v1beta 的公开 discovery 运行时删除与读取定义，沿用同一授权与项目。仅在已完成和保存的所属租约回收时，使用 HTTPS 连接的精确删除、同名 404 NOT_FOUND 证据替代 MCP 重新握手和列表读回。接入代理时保留系统路由，禁重定向。在本机认证环境只读验证专名不存在与列表。断线、同名仍存在、HTTP 失败、无效回执、跨聊天归属和版本迁移有隔离测试。官方主线程归档自动读回须在用户完成对新路径的审阅后另验；网络超时仍应保留任务账本。

## 0.1.9 原生宿主调用身份绑定

通过本机官方 app-server 的两条零模型调用临时聊天和独立协议夹具核查。新线程启动子进程没有 CODEX_THREAD_ID，但每次 tools/call 的 params._meta.threadId 与宿主对应，两个会话实例互异。main.py 依据该字段和原连接私有表核对动态任务，绝不采信工具参数中的线程字符串。同步工具清单、指引和跨线程回归。未更改 SessionEnd 命令、脚本、所有权核对或信任配置。保留 COLAB-AUTH-01、COLAB-AUTH-02、COLAB-RUN-01 和 COLAB-RECOVERY-01 四项授权决策，未增删审批。根 AGENTS.md 与分发模板的同任务复用和跨聊天隔离要求仍一致，无需更改。

## 0.1.8 便携包 SessionEnd 兼容入口

实际读取本机 hooks/list，宿主能列出标准插件的 MCP，却未列出自动或显式声明的便携包钩子；隔离环境对比验证传统包和用户配置均能列出 sessionEnd。保留原插件钩子，新增 hook_admin.py 的独立安装、核验、同步及卸载入口。session_end.py 与已验收的独立标准库脚本摘要一致，挂钩仅读取事件类型和所属线程，官方信任配置不由插件写入。安装器现有 login 接口只同步已登记脚本，普通登录不主动注册新命令。保留 COLAB-AUTH-01、COLAB-AUTH-02、COLAB-RUN-01 和 COLAB-RECOVERY-01 四项，无包内新增、删除或待定人工审批。用户已要求聊天结束清理，宿主强制审阅由本人完成。根 AGENTS.md 和分发模板已覆盖归属、清理与平台权限，本次补充兼容管理流程，未变更计算授权和触发规则，无需改动这两份规则。

## 0.1.7 任务内跨调用复用及回收

复核 main.py 的 stdio、独立进程与宿主线程绑定，batch.py 的加密追加计划、独占租约、进度和退出核对，colab.py 的资格过滤、创建与专属读回，transfer.py 的逐步校验，清单、Skill 和测试。沿用所有者要求的同一任务复用、结束回收及按需选卡。保留 COLAB-AUTH-01、COLAB-AUTH-02、COLAB-RUN-01 和 COLAB-RECOVERY-01 共四项，新增、删除和待定人工断点均为零。此版本将原批次独占扩展至同一 MCP 进程绑定的动态任务。显式完成、管道关闭、空闲及进程异常具有不同语义，新增 hooks/hooks.json 的 SessionEnd 命令只将匹配线程的活动标记转为待收尾，不访问网络或对话内容。此宿主钩子须由用户在受支持客户端审阅信任，属于平台强制审查，未代为信任。已检查合成事件的隔离和收尾；宿主真实归档事件须另行验收。真实标准 CPU 两次调用复用变量，分别读回 41、42，保存后关闭且列表核实不存在。崩溃和异常路径由合成测试核对；未申请 GPU。根 AGENTS.md 已覆盖所有权、静默进程和核验，无需改动。同步 docs/templates/AGENTS.md 的任务内复用与主动关闭表述，单插件维护不覆盖本机规则。

## 0.1.6 批次独占实例与原始拒绝分类

复核 plugin.json、mcp.json、Skill、main.py 入口与租约、batch.py 批次顺序和进度、colab.py 创建、执行与所有权校验、transfer.py 清单下载及 auth.py 加密。保留 COLAB-AUTH-01、COLAB-AUTH-02 两项官方授权入口、COLAB-RUN-01 配额和自有实例回收、COLAB-RECOVERY-01 未知回执先核对。共四项，无新增、删除或未决人工断点。沿用所有者授权的上传、保存、独占实例核验与任务结束清理。本次只处理同一批次内已声明步骤，原单次 run 和其他聊天的持有权保留，未引入依赖。复核仓库 AGENTS.md 及 docs/templates/AGENTS.md，现有“多步可在最后关闭”和未知写操作保护已覆盖，规则与全局文件均无需改动。

官方 [create_runtime](https://developers.google.com/colab/api/reference/mcp/tools_list/create_runtime) 建议复用运行时，[execute_code](https://developers.google.com/colab/api/reference/mcp/tools_list/execute_code) 允许同一 session 复用，成功后同一 ID 也可能重跑。故逐项派发，HTTP 502 不重发，只有官方续接状态才按原 executionId 续接；未知时只读原清单。原拒绝诊断仅白名单提取经核验的 ErrorInfo.reason。真实历史只读联查与本地模拟租约、崩溃、断线和校验均须分别报告，不用合成测试声称真实资源已分配。

## 0.1.5 普通文件任务断线回收与创建核对

复核 plugin.json、允许自动调用的 Skill、mcp.json、main.py 的请求去重和后台入口、colab.py 的创建与清理路径、transfer.py 的原子清单和下载。保留 COLAB-AUTH-01、COLAB-AUTH-02 的官方登录与自选重新授权，COLAB-RUN-01 的独占运行时下载和清理，COLAB-RECOVERY-01 的未知写入保护。共保留四项，无新增、删除或待决审批。沿用所有者对必要文件传递、原请求核对、保存和清理的授权。补齐 MCP 清单的 schema，原 stdio 入口、依赖和登录程序沿用原包。

声明输出且省略 recover_on_disconnect 时，在同一次 Python 执行的末尾自动生成仅含任务 ID 和远端文件信息的原子清单。原始任务指纹沿用 0.1.4，显式 true 继续使用任务自写清单，显式 false 原样执行。代码异常、缺失清单或校验失败不能据此报告全部文件已验证。参考 [Google execute_code](https://developers.google.com/colab/api/reference/mcp/tools_list/execute_code)，HTTP 502 后只读核验，保留执行结果未知。根据 [Google get_runtime](https://developers.google.com/colab/api/reference/mcp/tools_list/get_runtime) 按原名称补查，查不到仍保留历史创建记录，防止重发或误报关闭。已关闭实例的遗失文件无法靠新清单追溯。

另核对 [Google operations.list](https://developers.google.com/colab/api/reference/rest/v1beta/operations/list) 与 [runtimes.create](https://developers.google.com/colab/api/reference/rest/v1beta/runtimes/create)。只读 GET 复用现有账号和项目，完整分页后要求唯一的 CreateRuntimeMetadata、原实例名精确匹配、done 为真、无 response，且 error.code 为整数 9 或 8。新证据仅在本机 SQLite 事务内将原 creating 更新为 not_created 并记入操作名和标准类别，保留原加密回执。列表缺失、精确查询失败、冲突和分页中断都不能单独写终态。此路径沿用 COLAB-RECOVERY-01。

隔离测试覆盖默认、手写和关闭回收、原请求去重、实际运行合成 Python 尾部、模拟 HTTP 502 后只读核验下载，以及旧创建记录精确核对。按 mcp.json 实际参数验证 UTF-8 工具发现。真实 Windows 用户环境首轮 57 项全通过，含 DPAPI。真实 CPU 合成任务 330 秒，省略断线选项，HTTP 502 后校验保存 36 字节，SHA-256 为 `06f137ab6c3fbd1aefb15628df07758f13f75beffbd5b4ec3e7066744563855b`，output_recovery=verified，cleanup=closed。真实只读检查完整分页 25 条 Google 操作，两个历史未知创建各有唯一匹配且均为 FAILED_PRECONDITION。根 AGENTS.md 已覆盖 MCP 启动、未知写入保护和发布复核，docs/templates/AGENTS.md 已覆盖 Colab 文件授权、关闭和待处理读回，无需修改。

## 0.1.4 失联后只读回收指定输出

核对 plugin.json、允许自动调用的 Skill、mcp.json、main.py 的 run 和任务回执、colab.py 的执行与回收、transfer.py 的下载校验。沿用 COLAB-AUTH-01 和 COLAB-AUTH-02 的官方首次登录与用户自选重新授权，保留 COLAB-RUN-01 的独占实例清理与 COLAB-RECOVERY-01 的未知写入保护。四项保留，无新增、删除和待决审批。沿用所有者对必要材料传输、原请求核验和下载后清理的授权。选填 recover_on_disconnect 仅用于显式提供完成清单的新任务，旧请求摘要、登录、安装入口、权限和依赖沿用原包。

[Google get_runtime](https://developers.google.com/colab/api/reference/mcp/tools_list/get_runtime) 支持只读下载。回执未知时按原请求编号读取固定标记，在限时内核验输出名称、大小和 SHA-256，先保存已验证文件，再按既有要求关闭并核对。沿用 [execute_code](https://developers.google.com/colab/api/reference/mcp/tools_list/execute_code) 明确服务状态的续接，HTTP 502 不重发代码。任务自行生成清单，只能说明文件完整性。合成测试覆盖中断、标记缺失、内容冲突、下载校验、清理和幂等，未访问真实实例或重放历史任务。

根 AGENTS.md 已覆盖未知写入与稳定请求语义，无需修改。docs/templates/AGENTS.md 已覆盖按需使用、尽力保存和关闭核对，无需修改。

## 0.1.3 执行回执与下载审查

复核 plugin.json、允许自动调用的 Skill、mcp.json、main.py 任务入口、colab.py 的请求和清理路径及 transfer.py 的独占下载。沿用所有者对官方登录和自选重新授权的决定（COLAB-AUTH-01、COLAB-AUTH-02），保留独占实例回收与核对原操作的要求（COLAB-RUN-01、COLAB-RECOVERY-01）。保留四项，无新设、删除或待决审批。登录、权限、安装入口和依赖沿用原包。

依据 [Google execute_code 文档](https://developers.google.com/colab/api/reference/mcp/tools_list/execute_code)，仅对服务明确给出的 DEADLINE_EXCEEDED 和 UNAVAILABLE 以同一 session、executionId 和代码续接，最多两次。成功后立即结束续接，按已有流程先下载再核对清理。未知网络回执、冲突状态、业务代码异常均不重发。模拟核对请求标识、续接上限、脱敏回执、结果保存和清理。未连接真实账号或重放历史任务，旧回执缺失原始错误，无法归因。

根 AGENTS.md 已要求原请求核对并保护未知操作，无需更改。docs/templates/AGENTS.md 已覆盖 Colab 调用授权、下载、关闭及读回边界，无需更改。

## 0.1.2 创建回执和幂等续接审查

复核 plugin.json、允许自动调用的 Skill、mcp.json、main.py 的 run / job_status / cleanup 入口，以及 colab.py 的工具响应、任务日志、执行与回收路径。COLAB-AUTH-01 和 COLAB-AUTH-02 仍保留官方登录与用户自选重新授权，COLAB-RUN-01 仍按原授权使用和回收独占实例。COLAB-RECOVERY-01 细化创建回执，沿用所有者核对原操作、避免重复执行和如实报告清理状态的要求。共保留四项，新增和删除均为零，无待决审批。依赖、安装入口和登录程序沿用原包。

依据 [Google create_runtime 文档](https://developers.google.com/colab/api/reference/mcp/tools_list/create_runtime)，首次创建明确拒绝才记录 not_created。服务端明确超时后只使用原 requestId、runtimeId 和规格续等一次。续等失败、传输中断或错误含混时仍核对原实例，空列表不结束未知创建。历史未知记录缺乏原始证据，保留待核对。回执仅输出识别出的状态码。

根 AGENTS.md 已要求稳定请求和未知写入保护，无需更改。docs/templates/AGENTS.md 已覆盖 Colab 调用、按需选择规格、关闭后核对及未确认状态，无需更改。隔离模拟验证了拒绝、超时续接、网络中断和清理，未连接真实账号或重现历史请求。沙箱内合成凭据的 Windows DPAPI 回环返回 DPAPI_UNAVAILABLE，未验证真实登录或远端错误封装。

## 0.1.1 独立 EXE 集成审查

独立登录 EXE 包含本插件登录实现及已安装 Windows CoWork 的 tkinter 窗口宿主；插件通过验证后的控制器启动，检查单文件启动器及其同路径子进程、窗口身份和本机回执。以隔离账号状态在真实 Windows 桌面实测完整启动、窗口租约、显示、取消和最终回执链，结果为 cancelled；Google 授权完成回执尚未重新实测，既有凭据保留。

候选 EXE 用 PyInstaller 6.22.3、CPython 3.12.10 构建；解压 1305 个项目并在内存与本机 Google 配置和凭据精确比对，无命中或私钥数据库文件。编译代码的 exe_ui、interaction_launcher、native_ui、auth 和 cowork.tk_host 与各自审阅源码的字节码逐项一致。二进制全文摘要及归档结构受 git-publisher 限定审查，摘要本身不代表出版方认证，第三方机器码未做形式化分析；分发时附 Python、Tcl/Tk、PyInstaller 许可。根 AGENTS.md 和分发模板已覆盖窗口、凭据及审查边界，无须修改。保留官方登录和用户自选重新授权，不新增人工断点。

# Colab 算力助手 0.1.0 审查

来源为本仓库新开发代码；Windows 运行时使用 Python 标准库、当前用户 DPAPI、已安装并启用且摘要核验的 Windows CoWork，以及 Google 官方 OAuth / Colab MCP。`interaction_launcher.py` 基于同仓库 MIT 许可的 git-publisher 实现适配，见 NOTICE。未引入第三方付费服务或二进制依赖。已追踪 `plugin.json` → Skill → `mcp.json` → `main.py` → `auth.py` / `native_ui.py` / `background_ui.py` / `interaction_launcher.py` / `colab.py` / `transfer.py`；最终 Skill 允许自动调用。

## 最终边界与决定

| ID | 最终行为 | 已有决定与依据 |
|---|---|---|
| COLAB-AUTH-01 | 首次使用和已确认失效时经本机窗口、默认浏览器完成 Google 官方 OAuth；客户端及令牌在本机当前用户 DPAPI 加密。其他设备首次需要本地准备自己的客户端配置。 | 所有者要求一键打开官方授权、加密保存复用；平台认证由本人完成。 |
| COLAB-AUTH-02 | 用户可选择重新授权；用户信息接口验证账号标识与原账号一致，不一致时不覆盖。 | 所有者明确要求重新授权；换号和退出须独立明确指令。 |
| COLAB-RUN-01 | 按需主动选择规格并使用独占实例，尽力下载指定输出；成功、失败及下载失败时均尝试关闭并读回，绝不删除其他实例。 | 所有者明确要求使用后的实例关闭及完整生命周期。 |
| COLAB-RECOVERY-01 | 未知创建或执行不盲重发；未保存输出会报告，按要求仍关闭实例，远端输出可能丢失。短期后台重试，后续 MCP 启动恢复待处理清理。断网、断电、认证失效时保留状态，不宣称一定已关闭。 | 所有者要求真实回执、重要数据保护与关闭后核验；外部服务可用性不能保证。 |

本次无须新的包内人工审批；OAuth 登录、平台授权和必要项目准备为外部机制或必要输入，不自动代填密码或确认付款。输出无法保存时会记录未保存的目标，并依照用户明确要求继续关闭。

## 仓库规则复核

- 根 `AGENTS.md`：无需更改；现有开发规则已覆盖静默启动、首装认证、数据保护和发布验证。
- `docs/templates/AGENTS.md`：最新模板已包含本插件的发现和清理边界，并已通过管理器预览、备份和应用到用户当前全局文件。

## 验证及限制

在本机真实 Google 账号完成官方授权与规格查询；实际创建专用 CPU 实例、上传虚构输入、执行 Python、下载并核对虚构输出、删除实例，随后通过 Google 运行时列表再次确认该实例不存在。另执行真实合成错误并确认关闭和远端列表中不存在。未创建 GPU 实例；额度与资源可用性以 Google 当时返回为准。窗口通过已核验 Windows CoWork 在真实桌面测试并截图，初始登录与重新授权入口、非激活启动和受控关闭分别检查；重新授权的同账号检测使用合成测试，未重复真实账号授权。标准输入输出及异常、重复请求、未知执行、输出恢复、关闭读回和 DPAPI 分别以合成测试验证。未验证断电时的即时回收；实际断网或服务拒绝时保留待处理状态。
## 0.1.10 主聊天归档后回收

Windows 官方主线程实测 0.1.9 的受信入口成功转换所属任务标记，但归档同时中断 MCP 工作与监视进程，实例仍在。复核 main.py、session_end.py、hook_admin.py、batch.py、hooks/hooks.json、算力 Skill、README 和测试。兼容脚本先落结束标记，再在本线程和已认领请求下抢占空闲锁、核验保存结果及清理；不重放未知执行。新命令依赖已核验安装路径，只迁移精确已登记的旧命令，备份原配置；脚本变更须本人重新审阅，无自动信任。宿主最多三秒，超时保留原任务账本供后续启动恢复；网络或认证故障可能延迟完成。保留 COLAB-AUTH-01、COLAB-AUTH-02、COLAB-RUN-01、COLAB-RECOVERY-01，新增、移除、待定包内人工审批均为零。根 AGENTS.md 与 docs/templates/AGENTS.md 已涵盖外部审阅、独占归属、显式收尾和失败待核对，未改变计算权限、依赖和触发范围。

真实复验使用已信任旧入口归档，确认专有标记后，下一原生 MCP 启动自动恢复两份已核验计算结果，Google 读回实例不存在，本任务无待处理。跨线程、进程组中断、硬截止和迁移采用独立夹具。新命令的宿主审阅及单独归档立即关闭须另外实测。
