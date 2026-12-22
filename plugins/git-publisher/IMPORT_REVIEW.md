# git-publisher 0.3.5：GitHub 浏览器授权

重新检查 manifest、MCP、运行 Skill、登录 UI、认证与凭据存储、共用启动器、市场发布及测试。GitHub.com 新增由用户点击的 Git Credential Manager 官方浏览器授权，读取专用临时 DPAPI 凭据库并调用 `/user` 核验，原子加密保存和身份读回。现有默认账号与已确认平台清单保持；找不到 GCM 时保留令牌和 GitHub CLI 入口。GCM v2.9.1 请求 `repo`、`gist`、`workflow`；OAuth 与平台批准属于外部机制。取消本地保存不撤销用户已在 GitHub 授予的 OAuth 权限。非 GitHub.com 使用原有令牌路径。

发布前扫描曾将 Git 凭据协议的字段前缀误判为字面密码；核实该行不含真实凭据后，改为按第一个等号解析字段名和值，拒绝重复或空的密码字段，并保留值中的等号。原敏感信息检查规则没有放宽；通用扫描误判仍作为独立问题记录。

用户交互窗经控制器领取租约后由自身请求一次前台并读回 `foreground_verified`；系统拒绝时保留任务栏，不冒称前台成功。候选源码已在真实 Windows 桌面返回 `window_opened=true`、`foreground_verified=true`，这一时点观察不保证窗口长期前台。凭据、授权码和原始响应不进入回执。四份共用启动器保持字节一致，其它包不会因此请求前台。正常 Windows 用户上下文测试已覆盖合成凭据的真实 GCM DPAPI 交接；真实 GitHub OAuth 的验收状态以本次最终验证为准，不能用合成结果代替。

逐项沿用下方完整决定表：GIT-PLATFORMS-01、GIT-CREATE-01、GIT-ACCOUNT-01、GIT-UPDATE-01、GIT-HISTORY-01、GIT-DATA-01、GIT-MIRROR-01、GIT-CI-01、FEEDBACK-OPEN-01、FEEDBACK-CLOSE-01、GIT-PR-01 保留；GIT-AUTH-01 修改登录入口和可选官方 OAuth，依据所有者明确要求 GitHub 浏览器授权及交互窗前台。保留两类既有包内人工审批（首次平台清单、首次发布或新目标），新增 0、删除 0、未决 0。Skill 自动选择仍开启；没有扩大平台、切换账号或重放未知写入。

仓库根 `AGENTS.md` 与 `docs/templates/AGENTS.md` 均需修改，已同步核实版本后安全合并的原则及用户交互窗前台、自动任务后台的区分；模板未自动应用本机。其他共用启动器包的当前登录窗口行为仍需分别适配，不能由此宣称全部插件已前台显示。

# git-publisher 0.3.4：开放Issue维护审查

Git 失败提供固定操作阶段、错误类别及退出码，不返回原始stderr、URL或凭据。真实Git失败分类和GitHub ref/API读取已验收；历史间歇网络故障根因未知，不据此触发重登或重试写操作。共享登录校验移出注册表锁，保留未知提交与带时间戳的最后观察，避免重复开窗。

检查最终运行入口、修改后的脚本/桥接和相关测试，并逐项复核下方既有完整断点表。官方认证、明确任务范围、凭据保护、未知写入不重放及宿主强制机制均保留；本次只有传输、进程或登录状态的技术修复，没有新增、删除或尚未决定的人工审批断点。依据为所有者本次修复全部开放Issue及既有授权、静默启动和幂等约定。运行Skill继续允许自动选择。

仓库根AGENTS.md与docs/templates/AGENTS.md分别复核：无需变更。现有能力触发、协作、文件和账号权限规则继续适用；此次不改变使用范围或人工决定，只修实现与诊断。没有自动应用本机全局指令。实际验收和限制记录于本包VALIDATION.json；历史验证不冒充本版新验收。

## 既有完整审查与决定

# git-publisher 0.3.3：首装及业务认证的本机交互

重新审阅 manifest、MCP、运行 Skill、引用、`main.py` 的 stdio/JSON CLI、`publisher/ui.py`、`background_ui.py`、包内 `interaction_launcher.py`、共享导入器登录适配、当前 `publisher/state.py`；核对原 engine/marketplace/forge/remote/policy 调用边界与实际回执。依据所有者本次明确要求，首装通过工具库管理器实际调用 `login`。已存在有效身份时通过对应 Provider 验证并直接复用，不要求用户重复输入；显式新增账号或真实授权业务缺失/Token 认证明确被拒绝时使用经核验的后台轻量遮罩窗。固定市场共享 Gogs 凭据缺失或 Basic 验证明确拒绝时交给验证安装的 plugin-importer 登录入口，原共享密码文件格式与引用继续复用。若配套入口不可用，返回真实限制及手工入口。`accounts(probe=true)` 等普通状态查询仍保持安静。

原窗口只有描述器返回且忙时关闭不响应、验证成功前没有只读回执。新窗口保留多平台、同一平台多个账号及官方 gh 已登录身份复用。选择已有账号时限定原平台、地址及实际身份，新增账号保存不切换原默认账号、不改已确认平台清单；确认保存只是提交必要认证输入。同窗支持重试、取消及依次添加多账号。验证和 DPAPI 加密由工作线程执行，Tk 操作由主线程完成；确认按钮忙中防重复。加密及存储临时数据保留既有格式/锁/原子替换，原子替换前取消阻止提交；已开始原子替换时等待实际结果，超时固定未知码，读回同一账号库再处理。私有回执不含令牌或原始异常。原业务认证失败后返回实际登录互动与可定位的原账号引用，不重放原业务；已有部分/未知操作仍按冻结目标及原回执核对。无新增业务权限、发布范围扩大、账户自动切换或生产远端写入。

| ID | 最终处理、触发与明确决定依据 |
|---|---|
| GIT-PLATFORMS-01 | 原保留；`configure_publication_platforms` 仅持久保存所有者明确确认的长期平台账号列表，新登录不会扩大清单。依据既有首次一次确认及后续明确修改约定。 |
| GIT-CREATE-01 | 原保留；首次发布/新建仓库或新增目标需要该完整预览批准，查重、脱敏、身份和权限仍为技术校验。依据既有首次发布决定。 |
| GIT-ACCOUNT-01 | 保留原明确切号、退出及既有项目身份绑定规则。窗口新增身份时默认保持现有活动账号，账号变更与发布清单确认使用既有独立入口。依据既有账号选择与持续复用约定。 |
| GIT-AUTH-01 | 修改后保留真实登录输入及官方身份验证，`login`、`publisher/ui.py`、`background_ui.py`、共享导入器入口；本次可视化登录决定明确授权首装/后续业务认证交互。自动描述器分支被真实后台入口替代，缺少受支持入口时的手工说明保留。OAuth/SSO/验证码及平台外部批准继续使用官方机制。 |
| GIT-UPDATE-01 | 原保留；普通业务按确认的平台范围、已登记项目持续同步、未知回执先读回，不重发或换身份。登录完成不等同原业务成功。 |
| GIT-HISTORY-01 | 原保持脱敏独立 Git 历史、市场同历史快进、敏感材料及精确归档审核，未经批准的用户数据不发布。 |
| GIT-DATA-01 | 原实际数据库排除、schema/虚构数据示例、可运行验证技术门槛保留。 |
| GIT-MIRROR-01 | 原真实 GitHub 原站和自建 Git 镜像标识保留，不编造地址；市场已有固定目标继续适用。 |
| GIT-CI-01 | 原独立 CI 默认手动、明确例外和受管理 PR/市场冻结提交检查保留。 |
| FEEDBACK-OPEN-01 | 原自动提出/编辑/补充后读回 open、同条重开、保留未知结果的既有所有者决定保持。 |
| FEEDBACK-CLOSE-01 | 原修复实际复验后记录证据并自动关闭，既有删除人工关 Issue 等待点决定保持。 |
| GIT-PR-01 | 原明确协作写操作范围、分支保护、目标 SHA 及未知回执调和技术边界保留。 |

保留既有两类包内人工审批（长期平台清单和首次发布/新增仓库目标），新增 0、删除 0、待决 0。必要认证输入由用户本机窗口提供，按钮提交输入；不新增总体发布或账号保存审批。真实 Gogs/GitHub/Gitea 身份验证、Windows 用户 DPAPI、宿主审核、OAuth/SSO/MFA 是外部技术/认证机制。运行 Skill 保持 `allow_implicit_invocation: true`。

| AGENTS.md 审查路径 | 同批同步及最终复核 |
|---|---|
| 仓库根 `AGENTS.md` | 需同步且同批已加入 `Account-based plugins` 条款，核对首装认证、已登录复用、后台宿主和后续认证兜底、保留原操作回执的实际要求；现有发布及原始数据保护规则继续适用。 |
| `docs/templates/AGENTS.md` | 需同步且同批已加入“统一登录体验”、遮罩输入及后台登录不足时的具体处理。Git 发布器的账号、长期平台清单、首次确认、持续同步及 Issue 原规则继续适用。模板同步不自动应用到本机。 |

隔离回归使用可逆合成加密夹具、模拟 API 和窗口控件，`tests/test_git_login_ui.py` 12/12 通过，覆盖有效账号复用、缺失窗口请求、指定目标认证兜底、同一遮罩窗重试并添加两平台身份、原默认身份及长期平台清单保留、官方 gh 不将令牌放入参数和回执、取消加密/原子写入及原账号身份校验、Gogs 共享凭据路由与未知业务不重发。旧安静窗口测试调整为受支持入口不可用的明确夹具，整模块 5/5 通过。旧实际控件布局测试改为保持同一 BackgroundTk 注入并检查四种字段及遮罩。真实后台窗口与 Windows DPAPI 及完整回归见本批实际验证记录；未操作真实远端账号、部署、认证写入或清理原数据。非 Windows 认证存储、任意未知厂商 API、SSH 私钥登录、需要自有官方 OAuth/SSO/MFA 登录的第三方平台并未由本包新增对应实现。

# git-publisher 0.3.2：已审阅 Adobe 归档摘要同步

本次五款 Adobe 运行载荷已逐包检查固定来源、保留的上游原件、适配源码差异、真实载荷工具注册及协议夹具，并经独立审查。将其最终运行 ZIP 的确切 SHA-256 同步到 `publisher/market-archives.json`，同步 manifest 与运行版本号。未更改任何扫描器模式、敏感内容/路径限制、归档检查、公开历史基线、凭据使用、平台范围或 CI 策略。新适配补丁使用既有策略支持的 `.diff` 格式，合成测试凭据明确以 `test-` 标记，未增加隐瞒真实秘密的例外。

已复核 `main.py`、MCP、运行 Skill、`marketplace.publish` → `market_review.audit` → 精确归档清单及原认证调用；本次不安装、不刷新本机缓存，也不修改账号配置。旧驻留 MCP 的归档清单不会因市场源码变化自动刷新，发布可经导入器校验后的同实现源码 CLI 完成；这不等同于更新本机插件或使用浏览器上传。

既有 `GIT-PLATFORMS-01/GIT-CREATE-01` 首次清单及建仓条件保留，其他身份、脱敏、镜像、手动 CI、问题状态和明确协作范围条件均无变更。新增人工审批 0、删除 0、待决 ID：无。实际 Skill 的自动选择配置不变。

- 仓库根 `AGENTS.md`：无需为摘要登记额外修改；已对照本批的宿主接口与实际验证条款，发布器原多平台及严格检查规则保持。
- `docs/templates/AGENTS.md`：无需为发布器新增能力说明；本批只同步 Adobe 能力说明，Git 发布器的身份、平台、Issue 和 CI 约定保持，模板未应用本机。
- 归档摘要仅表示本次审阅的精确字节，不代替来源认证、许可证或真实 Adobe 宿主验收。SDK、私钥、登录会话和运行日志不随包分发。

# git-publisher 0.3.1：静默 Git 子进程和交互登录入口

复核 manifest、MCP、运行 Skill 及引用、main.py → engine/marketplace/forge/remote.git 和 UI 登录路径。Windows Git 操作显式使用 `CREATE_NO_WINDOW`，包括准备、检查、公开读取、推送及同步的共用 Git 调用。协议保留参数、二进制 stdin/stdout、临时环境、超时及错误处理。原 GitHub CLI 凭据探测也已使用静默创建标志。Windows 自动登录入口不再自动创建裸 Tk，实际缺少凭据时提供 `interaction_required` 及受支持交互入口；已核验的 cowork 后台宿主可构造 `root_factory`。用户主动启动登录时按既有登录流程继续。第三方程序内部启动窗口的行为需另行验证。

| ID | 最终处理及依据 |
|---|---|
| GIT-PLATFORMS-01 / GIT-CREATE-01 | 长期平台清单确认、首次发布或新增目标的原预览批准保留。 |
| GIT-ACCOUNT-01 / GIT-AUTH-01 / GIT-UPDATE-01 | 既有明确切号、实际身份与登录输入、已登记项目同步保留，登录展示入口遵循本次所有者静默启动要求，不增设登录审批。 |
| GIT-HISTORY-01 / GIT-DATA-01 / GIT-MIRROR-01 / GIT-CI-01 | 原脱敏历史、示例、镜像标识、市场同源快进与 CI 技术边界保留。 |
| FEEDBACK-OPEN-01 / FEEDBACK-CLOSE-01 / GIT-PR-01 | 原自动问题反馈、原场景复验及明确要求协作写入的边界保留。 |

所有者当前工具静默启动与前台保护要求覆盖本次技术实现。既有两类包内人工审批保留，新增 0、删除 0、待决 0。运行 Skill 保持 `allow_implicit_invocation: true`；凭据保存、认证范围和系统外部授权机制保留。

| AGENTS.md 审查路径 | 结论 | 同批同步及复核 |
|---|---|---|
| 仓库根 `AGENTS.md` | 需修改 | 同批同步开发与验证的静默启动原则、非交互调用和必要交互入口约束。 |
| `docs/templates/AGENTS.md` | 需修改 | 同批同步“工具静默启动与前台保护”，明确后台流程与必要本人交互的入口。 |

新增 `tests/test_core_silent_launch.py` 六项通过，验证真实 Windows 桥接子进程无附属控制台、Git 调用保留 binary stdin、环境、超时和静默创建标志。测试只使用合成输入和隔离目录，未登录、推送、部署或操作实际 GUI；该进程测试不代表已完成第三方 Git 或 Tk 的前台行为验收。

# git-publisher 0.3.0：独立 CI 默认手动触发

所有者本次要求所有插件维护的项目均默认不触发自动校验。Git 发布器在新旧项目登记、普通发布及同步、市场发布和受管理 GitHub PR 合并入口中落实独立 CI 的 `manual_only` 策略。依据已授权的当前任务维护范围，保留本机发布前检查和已识别的发布、部署、安全工作流，允许原手动参数及 `workflow_call` 显式复用接口。普通项目例外仅按所有者明确要求保存至私有登记；市场同历史目标始终应用默认设置。

## 最终调用链及范围

manifest、MCP、Skill 与引用 → main.py 的 MCP/JSON CLI → engine/sanitize/ci_policy（新旧登记缺省、原文敏感检查、有限 YAML 识别、导出副本、计划及摘要复查、已冻结 Git 提交检查）；marketplace/market_review/ci_policy（冻结同源 commit、原有对象敏感检查和 CI 声明审核）；forge/ci_policy（受管理目标匹配、GitHub 实际试合并提交的 base/head 父提交、Git 树、blob 身份及发送前复核）。普通项目 AGENTS 追加策略，旧登记无需批量迁移。工作流文件名含 secret 等字样时仍检查实际原文，保留已识别的安全工作流。旧未完成的发布若当前策略不允许冻结提交，则只读调和已发布目标，保留原回执和历史，未获明确例外不推送该提交。已准备但未执行的旧预览需重新生成。

YAML 只支持有界的简单 `on` 声明及可检查 job 定义，以工作流/job 标识、命令及权限等静态特征判断；用途不明、混合职责、复杂声明或不可核实内容直接返回路径和技术原因。不会通过 skip-ci、删除工作流、修改分支保护、关闭 Actions、自动取消运行或更改账号通知设置来满足策略。GitHub PR 要求受管理目标的实际合并状态 clean 和 mergeable=true；合并 API 只原子比较 head SHA，base 在最后读回后仍可能并发变更。范围为登记目标与固定/已绑定市场仓库的 GitHub Actions `workflow` 声明，其他远端分支、外部 CI、平台内建检查、任意脚本内部行为及平台之外的操作不在自动覆盖范围。

| ID | 最终位置与处理 | 所有者决定 |
|---|---|---|
| GIT-CI-01 | 新增自动技术规则；ci_policy、engine、sanitize、marketplace、forge。默认关闭独立 CI 自动事件，明确项目例外可保存；未知用途报告技术阻塞，没有人工作为绕过条件 | 本次明确要求插件维护项目默认停用自动校验 |
| GIT-PLATFORMS-01 / GIT-CREATE-01 | 保留既有长期平台清单确认、首次建仓/新增目标的原预览批准；首次预览新增实际 CI 报告 | 既有长期平台和首次发布决定适用 |
| GIT-ACCOUNT-01 / GIT-AUTH-01 / GIT-UPDATE-01 | 保留既有明确切号/退出范围、实际身份认证、已授权修复通过本机检查后的默认全目标持续同步 | 既有账号复用、持续同步及明确单次范围决定适用 |
| GIT-HISTORY-01 / GIT-DATA-01 / GIT-MIRROR-01 | 保留独立脱敏历史、合成示例、市场同源快进和真实原站/镜像标识；追加原文检查后导出适配及冻结提交核验 | 本次策略要求和既有隐私、原站及快进发布决定 |
| FEEDBACK-OPEN-01 / FEEDBACK-CLOSE-01 | 保留问题自动反馈、补充后读回 open 及实测关闭 | 既有已取消人工断点的 Issue 决定 |
| GIT-PR-01 | 明确要求协作写操作的原边界保留；受管理仓库增加实际合并树核验和保护状态检查，既有未知回执只读调和 | 既有 PR 写操作范围与本次 CI 规则 |

保留既有两类包内人工审批（长期平台确认、首次发布或新增目标确认），新增 0、删除 0、待决 0。运行 Skill 的 `allow_implicit_invocation=true`；无新增第三方依赖、后台监视、安装、账号配置或权限改动。未使用真实远端测试建仓、PR 合并或触发 Actions。

## 验证

Windows 隔离 DPAPI 与本地真实 Git 裸仓定向回归 14 项通过，覆盖工作流标量/列表/块映射与手动输入，明示的 release/security、未知和混合职责，原文敏感检查、新旧登记、明确例外、导出和原文件保留、重复同步、预览策略漂移、旧部分发布冻结、市场实际 commit gate，以及 GitHub 协议形状的真实对象身份检查 fixture（试合并父提交、树、blob、base 变化、受管与未受管目标、旧回执与分支保护状态）。在沙箱中首次运行 DPAPI 受限，获准使用宿主 DPAPI 的隔离运行通过。真实账户平台和 PR 写入未做测试；本机安装及宿主加载状态需另行核对。

最终完整回归 369 项中 367 通过、2 环境跳过，0 失败/错误，405.819 秒，退出码 0。Skill 结构和隐式调用检查通过；冻结源码的实际 stdio initialize/health 均为 0.3.0，tools/list 包含 set_project_ci_policy。后续只补验证记录及目录锁；提交归档与逐平台发布读回另行核对，不进行云端 CI 或本机缓存更新。

# git-publisher 0.2.6：公开 Gogs 仓库读取

Issue #18：共享 Gogs 登录可通过账号 probe 核验身份，公开市场 repository_read(tree, ref=main) 却返回 API_TOKEN_REQUIRED。线上只读请求实测，公开仓库元数据 API 返回 200、private=false，tree 与 contents API 返回 401，README API 返回 404，公开 Git 上传包广告返回 200。Gogs 0.14.4 的路由注册源码确认元数据 GET 单独公开、contents/tree 属于 reqToken 路由组；仓库大小经 git-module 转换为字节。

最终入口为 manifest/MCP/自动 Skill/工作流 → main.py 的 stdio 和 stdin dispatch → Forge.repository_read → public_gogs.read_public → Client.repository / remote.git。仅共享 Gogs 登录的四项只读 view 使用新路径，核对固定来源、账号和仓库的身份及公开属性。Git 获取使用临时裸仓、实际分支/标签/完整提交 SHA 与受检对象，不使用共享密码、用户 netrc、重定向或工作树；临时对象和读取大小受检查，文件符号链接和子模块仅返回元数据。私有/不可见仓库、权限错误、ref/path 不存在按实际结果报告。其余认证路径沿用原规则。

| ID | 最终处理与依据 |
|---|---|
| GIT-AUTH-01 | 既有共享凭据复用与 Token-only API 分类保留；本次按公开读取问题增设无需凭据传输的只读路径，无新认证、Token 创建或人工确认。 |
| GIT-PLATFORMS-01 / GIT-CREATE-01 / GIT-UPDATE-01 | 既有长期清单与首次新建仓库确认、后续持续同步边界保留。 |
| GIT-HISTORY-01 / GIT-DATA-01 / GIT-MIRROR-01 | 原脱敏及发布约定保留。 |
| FEEDBACK-OPEN-01 / FEEDBACK-CLOSE-01 / GIT-PR-01 | 原自动反馈、实测关闭和明确协作写操作边界保留。 |

新增人工断点 0，删除 0，待决 0。运行 Skill 明确允许自动调用。无新增第三方依赖、远程写入、本机安装或账号配置变更。

线上 stdio tools/call 复验针对现有公开市场的 main：元数据正常，目录树 684 条含目录，提交及树对象与实际发布的本地 HEAD 一致；catalog/catalog.json 和 README.md 返回的内容与对应发布提交逐字节一致。仓库大小 70,141,952 字节，完整读取耗时约 20–23 秒。增加匿名 Git 子进程认证目录隔离后，原 tree 操作再次实测通过（22.781 秒）。无新 Token 或共享密码传输。隔离真实 Git 夹具 5 项通过，验证分支/标签/SHA、目录、文件、链接、路径和 ref 缺失、权限与公开可见性、大小限制、匿名子进程环境及原 Token 路径。128 MiB 为仓库报告大小前检及获取后的对象大小检查，fetch 超时 60 秒，限制适用范围见工作流。

上游依据：[Gogs 0.14.4 API 路由](https://github.com/gogs/gogs/blob/v0.14.4/internal/route/api/v1/api.go)、[Gogs 仓库元数据](https://github.com/gogs/gogs/blob/v0.14.4/internal/database/repo.go)、[git-module 对象大小](https://github.com/gogs/git-module/blob/v1.8.9/repo.go)。

最终完整回归 354 项中 352 通过、2 环境跳过，0 失败/错误，431.321 秒，退出码 0；Git 发布器 Skill 结构与自动选择校验通过，实际 stdio initialize 为 0.2.6。发布扫描随后识别到测试中的 Authorization 前缀字面量；将断言增强为解析请求头、认证方案和合成凭据，不放宽扫描器。增强后完整 Git 协作模块 32/32（19.127 秒）及改动单项 1/1（1.232 秒）均通过；完整回归不冒称覆盖后续增强断言，运行代码未再改动。随后补验证记录、重锁并执行提交归档校验。本机缓存与加载状态不作为已升级报告。

# git-publisher 0.2.5：长期发布平台与市场同步

当前版本覆盖下方历史 Gogs-only 规则。所有者最新明确要求首次询问实际发布平台数及身份并保存，以后默认向所有确认平台发布；明确选择单次范围或长期只有一端时支持单平台，也支持多个实际实例。

| ID | 当前处理及依据 |
|---|---|
| GIT-PLATFORMS-01 | 新增一次性长期平台清单预览/确认与保存；所有者明确指定这一步，增删仅在其明确要求时重新确认。 |
| GIT-CREATE-01 | 原首次建仓及新目标真实预览批准保留，查重/权限/脱敏仍为技术核验；市场已有同源 Gogs/GitHub 目标沿已授权同步，无重复建仓确认。 |
| GIT-AUTH-01 | 提取既有 gh 登录读取流程；复用接口按持续授权调用，核对身份、只在本机内存和DPAPI中处理凭据，不重选其他默认账号。 |
| GIT-UPDATE-01 | 默认已确认范围；明确单次子集，恢复冻结目标并核对所选范围及实际远端；清单缺失仍要输入实际目标。 |
| GIT-HISTORY-01 / GIT-DATA-01 / GIT-MIRROR-01 | 普通项目独立脱敏历史及数据库示例；已公开市场仅同源快进，检查新对象、归档精确摘要和逐端读回。真实原站及镜像标识保留。 |
| FEEDBACK-OPEN-01 / FEEDBACK-CLOSE-01 / GIT-PR-01 | 原自动反馈、实测关闭和明确协作写操作边界保留。 |

新增人工确认一类（长期平台清单，用户已明确要求）；原首次发布确认保留；无其它新增断点。全部实际运行 Skill 隐式调用配置保持。实际执行入口 main.py → policy/engine/marketplace/market_review/ui/remote/state/repositories，导入器 bridge 调用同一实现；无额外依赖。源码隔离验证与真实发布状态分别记录。

### 验证

完整 Windows 回归 341 项，339 通过、2 跳过、0 失败或错误（362.430 秒）。两项跳过分别为不可用的非特权符号链接夹具和未启用的隔离 Codex 原生注册集成。Git 发布器 34 项、Git 协作 27 项、账号迁移 5 项及导入器 12 项均通过。临时 DPAPI、本地裸仓、三平台、单平台与显式子集测试通过；既有市场 Gogs 已最新时仍补推落后的 GitHub 夹具，部分恢复冻结同一提交，旧范围冲突不继续推送。0.2.4 的越范围恢复在合成连接失败的真实本地 Git 仓库复现，0.2.5 回归通过，Issue #16 已记录并保持打开。

长期清单已在当前用户环境真实保存并读回 Gogs 与 GitHub 的已确认身份，原凭据安全复用。18 插件/2 服务目录和三份运行 Skill 自动调用检查通过。真实平台部分故障场景、生产新建仓与本机新插件客户端加载未验证，安装缓存与原生登记未更新。具体回归范围见 [验证记录](../../docs/validation.md)。

# git-publisher 0.2.4：打开问题修复复核

Issue #2/#10：固定市场 list_issues/read_issue 直接复用原生 Gogs HTTP/CSRF 适配；API 认证方式与凭据失效分别处理。

所有者本次明确要求修复全部打开 Issue，实测修复后关闭；既有自动反馈、凭据复用、Gogs-only main 规则适用。逐项重新追踪修改入口、对应 Skill、MCP/CLI、状态与实际传输。

| ID | 最终处理与触发条件 |
|---|---|
| GIT-CREATE-01 | 首次建仓预览与批准保留；公开默认/明确私有、查重和脱敏规则不变 |
| FEEDBACK-OPEN-01 | 新建/编辑/补充后 open 与自动重开保留，无人工等待 |
| FEEDBACK-CLOSE-01 | 原场景实测和最新问题核对后才单独关闭，无人工批准 |
| GIT-AUTH-01 | 固定市场共享密码可原生列出/读取 Issue；其他 Token-only API 明确 API_TOKEN_REQUIRED，不误报密码过期，不新建 Token |
| GIT-PR-01 | PR 等写操作仍只执行用户明确要求，必要身份/参数不是例行批准 |

新增人工审批0，删除人工审批0，未决项0。上述保留/技术调整均依据现有所有者决定和本次修复目标，不推断未来审批移除。所有运行 Skill 继续 allow_implicit_invocation=true。本次无新第三方依赖、常驻服务、全局权限或本机安装/缓存更改；发布只到既有 Gogs main。原完整审查和来源保留如下，当前变更与真实/夹具验收见 docs/open-issues-20261217.md。

# 0.2.3：补充问题后重开同一 Issue

所有者明确要求“所有提出或增补的 Issue，提出问题后是打开状态”，并报告关闭后的新实测没有重开。实读原 Issue #2 确认该情况；旧代码回归复现返回 closed。

| 检查点 | 最终行为 | 决定依据 |
|---|---|---|
| FEEDBACK-OPEN-01 | 新建、编辑、评论/补充及再次提交后核验 open；关闭则自动重开原条目 | 所有者本次明确要求；无人工等待 |
| FEEDBACK-CLOSE-01 | 新补充使旧关闭依据失效；单独重新实测当前问题通过后才关闭 | 沿用实际原场景复验约定 |
| FEEDBACK-RETRY-01 | 内容与状态分别核验；保留回执，未知写入不自动重发；只读状态查询不重开 | 保留原幂等要求 |

新增人工审批：0；删除人工审批：0；未决点：无。首次建仓、导入包逐项审查、平台认证等既有边界不变；运行 Skill 继续允许隐式选择。不修改当前电脑插件安装/缓存与账号配置。Git 发布器补充通用 API Issue 状态校验及新评论使关闭快照失效；导入器依赖提升为 git-publisher 0.2.3+。验证见 docs/validation.md 最新记录。

# git-publisher 0.2.2：默认公开，明确指定时允许私有

本次所有者进一步澄清为“只是默认公开仓库，但是明确要求时仍然可以是私有”。这取代“禁止私库”的解释，不引入私库禁令或可见性迁移。

最终入口：自动Skill及workflow → MCP/CLI enroll_project（private默认false）→ Engine.enroll默认False → 已登记可见性进入冻结预览、计划摘要 → Client.create默认False、显式True保持 → 各目标读回核对实际可见性及提交。首次建仓确认、完整个人公私库查重、脱敏、示例、镜像、幂等和未知状态核验原样保留。新增AGENTS片段说明此默认规则；不改已有项目文件或任何真实仓库/本机安装。

| ID | 最终状态与触发 | 明确决定依据 |
|---|---|---|
| GIT-VISIBILITY-01 | 配置默认值修改，不是人工断点：未指定用公开；明确要求私有仍用True；旧登记和已有仓库不改可见性 | 本次最新澄清：默认公开，明确要求时可私有 |
| GIT-CREATE-01 | 保留原首次建仓确认；同一预览展示真实可见性，不另询问公开还是私有 | 既有首次建仓确认，本次没有取消 |
| GIT-UPDATE-01及其余原表项 | 保留：已批准目标自动同步、原隐私与实际验证门槛不变 | 本次仅改变新建默认值，未授权其他行为变化 |

人工审批仍只有首次发布/新增目标这一类；没有新增或删除暂停条件，自动调用策略不变。待决项为空。验证覆盖默认公开的真实本地多平台建仓/推送、显式私有的首次预览/确认/同步保持，以及GitHub/Gogs/Gitea的实际请求体参数。记录见仓库docs/git-publisher-public-default.md。

# git-publisher 0.2.1：仓库所有者地址修正

所有者已将项目转入个人账号zhang-yj，本版本将本包仓库/市场/Issue的可执行地址改为该账号名下；不创建仓库、不改认证权限或既定人工断点、不安装本机。固定第三方来源与原始证据保留，历史加密标识仅用于读取原凭据，不能成为网络目标。所有运行Skill的主动选择策略与既定确认条件保持。

ADDR-OWNER-01：地址变更由本次明确迁移要求授权；最终没有新增/删除人工审批。入口仍为既有Skill/MCP/脚本，仅Git发布器与导入器增加同账号旧凭据的只读兼容。版本与内容摘要同步更新；迁移验证见仓库docs/owner-migration.md。

# git-publisher 0.2.0 最终导入审查

## 0.2.0 实际调用链与检查范围

重新追踪manifest/MCP/自动Skill/引用 → main.py的29个工具及stdin CLI → engine/repositories/forge/remote/state/legacy/marketplace/native_gogs。新增模块为本项目源码，标准库运行，无远程MCP、OpenAI连接器、下载器、Hooks或第三方依赖。

个人仓库查重沿Client.pages/owned_repositories → repositories.audit → Engine.prepare/execute：读取全部分页，拒绝跨origin/错误路径Link，核对公开计数、完整repo scope或私有profile计数、身份及README权限；逐个比较所有仓库元数据，读取每账号前12候选README，报告方法/相似理由/真实URL。报告进入首次预览摘要，执行前重核清单及30分钟时效。无法查全不输出“没有类似仓库”。复用可绑定已有仓库新脱敏分支，不覆盖原历史；不把无共同祖先历史自动合入旧分支。

Forge工具提供GitHub搜索（仓库/代码/Issue与PR/用户/提交），仓库/文件/树/分支/提交/Release/Actions读取，Issue完整常用生命周期，PR列表/详情/文件/审查/检查及创建/编辑/评论/审查/合并/开关，分支/Release写入、CI重跑/取消。写操作经加密journal、稳定request_id、唯一marker或实际状态读回；相同逻辑id内容变化拒绝，unknown不自动补POST。Issue关闭要求原复现与实测后结果，正文变化拒绝；PR写回绑定head SHA，服务器保护不绕过。pull_project只在干净当前分支fetch后快进，无stash/reset。

导入器从catalog/管理器真实回执按摘要定位此插件，通过stdin CLI或MCP代理；本包不依赖导入器代码。固定市场publish_marketplace保留原main已发布历史和Gogs-only边界，不走新建仓/镜像；marketplace_feedback使用本包的原生HTTP/CSRF适配，不是浏览器自动化。legacy按引用读取既有DPAPI文件，旧密码只用于固定Gogs，不传GitHub，不读取Token列表/生成Token，不清旧库。旧密码格式兼容与Token登录分开。

已实读当前Gogs原生Issue页面与/js/gogs.js，核对title/content编辑URL、CSRF、正文编辑context及评论/关闭协议。线上只读，没有实际测试发帖、编辑、关闭或GitHub写入。

固定市场Issue写入也有独立加密回执和跨进程锁，直接MCP调用不依赖导入器外层去重；丢响应只核对，不自动补POST。原生关闭在最终发送前再次比较正文及标题。GitHub已有登录经本次明确授权仅在内存只读验证，完整仓库分页及搜索通过，未保存CLI令牌或变更登录权限。

### 最终完整断点表

| ID | 最终变化与位置 | 条件及处理 | 所有者决定 |
|---|---|---|---|
| GIT-CREATE-01 | 既有保留；Engine.prepare/execute、Skill | 首次发布/新增目标完整预览后人工批准；新增查重和复用选项并入同一份预览，不另问一次 | 既有首次建仓确认；本次选择合并查重到首次确认 |
| GIT-DUPLICATE-01 | 本次新增自动检查，无人工绕过；repositories/Engine | 全部分页及可见性不足、清单变化即拒绝，不能用“确认继续”伪称已查全 | 本次明确先仔细看个人Github，说明相似项目防止重复 |
| GIT-ISSUE-SUBMIT-01 | 旧人工断点已删除；Forge/marketplace_feedback | 当前任务真实问题可自动提出、编辑、补充，必须脱敏/详细/尽量可复现；不发任务外上游帖 | 所有者最新明确取消Issue提出与关闭两个人工确认点 |
| GIT-ISSUE-CLOSE-01 | 旧人工断点已删除；Forge/marketplace/反馈Skill | 实际原复现/修复后检查通过，写修复思路、改动、版本/提交、证据后自动关闭；未验证保留打开 | 同次新决定要求自测修复记录思路，并可编辑补充 |
| GIT-FORGE-WRITE-01 | 本次新增明确命令边界，无重复确认；Forge | PR创建/评论/审查/合并等仅明确要求才做；已要求直接执行，未要求只读/草稿 | 本次逐项选择“按此规则执行” |
| GIT-UPDATE-01 | 既有自动范围保留；Skill/AGENTS/Engine.sync | 已登记项目明确修复且相关检查通过后同步所有绑定平台，特殊指令优先 | 既有自动更新决定不变 |
| GIT-AUTH-01 | 外部输入保留；ui/legacy/state | 首次/真实过期登录，多账号加密复用，已有Gogs文件直接引用 | 既有一次登录及本次统一Git连接要求 |
| GIT-ACCOUNT-01 | 既有明确命令边界保留 | 切号/退出只按要求，不改原目标owner或其他登录 | 既有随时切号、保留其他账号要求 |
| GIT-HISTORY-01 / GIT-DATA-01 | 既有技术门槛保留 | 脱敏历史、示例、未知格式/分支冲突拒绝，不强推、不删除工作数据 | 既有隐私及独立历史决定 |
| GIT-MIRROR-01 | 既有适配保留 | 非Github醒目镜像与真实原站，旧Gogs编辑API不足报告README保证 | 既有镜像标注决定 |

本包人工审批仅1类：首次发布/新增仓库目标。Issue的两处已删除，查重不新增人工点；实际验证、摘要、未知状态和权限是技术条件，无确认豁免。全部运行Skill允许自动选择，待决ID为空。

### 验证边界

隔离真实Git/HTTP、DPAPI、Tk/CLI/MCP及伪平台API覆盖重复/超时、Issue编辑补充/实际验证关闭、PR与CI/Release、分页跨来源拒绝、公私库覆盖、相似候选及清单变化、复用仓库不覆盖main、管理器隔离依赖准备和stdin路由；完整结果见docs/validation.md。

GitHub功能为常用开发工作流，不声称实现全部管理员/安全/Projects/Discussion端点或发行二进制上传；Gogs/Gitea未知PR/Actions明确拒绝。用户Token须提供足够权限，查重接受classic/OAuth完整repo scope并交叉核对可用profile计数；其他令牌需公私库计数相符；不足不当坏密码反复询问。SQLite/文本格式范围和隐私限制不变。宿主onboarding需实际运行Skill引导，不能由manifest保证UI出现。只发布市场，不为测试安装本机或改登录配置。

以下是历史审查，涉及Issue人工审批的旧规则已由本节替代。

## 检查范围

原创MIT插件，全部运行源码随包。当前安装清单与实际manifest/.app.json显示原GitHub插件来自OpenAI并要求连接器，本Gogs市场此前没有个人GitHub发布插件。未取得某一次历史连接失败的完整现场，不把全部回退归因于同一已证明的故障；本版移除该依赖，独立MCP与CLI共用实现，无浏览器上传分支。

实际追踪plugin.json/onboardingSkill → Skill/agents/workflow → mcp.json → main.py的14工具/stdio初始化 → publisher.engine/state/remote/sanitize/examples/ui。无隐藏Hooks、远程MCP、下载器或pip/npm依赖。系统Windows/Python/Git/Tk和厂商API为外部平台；可选gh只复用已有登录，并非依赖。

- state：原子写入、进程锁、一个多账号DPAPI库；默认位置独立于项目，错误不转明文、不清旧凭据，不批量读取其他应用密钥。
- remote：厂商固定API路径、HTTPS根地址/TLS、拒绝重定向；令牌不进argv、URL或Git持久配置，授权在单次子进程环境按origin注入；禁交互/钩子/全局配置。不暴露任意HTTP或脚本工具。
- sanitize/examples：受限源码导出，不删真实数据库/配置，不导入原.git；秘密命中只报告位置不输出正文。缺示例、不可检查文件/链接等技术拒绝无确认豁免。SQLite只取结构元数据，去除真实默认值，活动WAL拒绝，不读原业务记录；虚构seed在内存受限SQL验证并配main.py。
- engine：显式项目登记/追加AGENTS，账号和目标绑定、独立历史、首次摘要审批、后续自动更新；默认全平台、明确platforms可限本次，分项回执/读回恢复、无变化no-op。Git不强推；建仓重试始终相同owner/name唯一键，不生成后缀仓库。
- mirror：从GitHub目标派生原站或取用户提供的真实地址；README顶部条件镜像声明，非GitHub创建/可用编辑API写明确简介并读回；旧Gogs无编辑API时报告README标示与接口限制。没有批量修改其他仓库或改变市场主来源。

## 最终完整断点及依据

| ID | 状态/实际位置 | 最终触发和处理 | 所有者明确决定 |
|---|---|---|---|
| GIT-CREATE-01 | 本次新增保留；Skill首次发布、Engine.prepare/execute | 首次发布/新增仓库目标展示全部预览，等待用户批准；同operation_id/plan_hash执行 | 本次明确要求首次建仓手动确认、后续更新不重复确认 |
| GIT-UPDATE-01 | 新增授权范围，无重复审批；Skill后续段、项目AGENTS、Engine.sync | 本机登记项目明确修复完成且检查通过后主动同步；缺省全部绑定平台，明确限制按本次范围 | 本次要求不用反复提醒，随后选择修复后自动同步、无常驻监视 |
| GIT-AUTH-01 | 外部必要输入保留；onboardingSkill/setup/ui.save_login | 首次/真实过期在原生窗口登录，多平台保存复用，不在聊天或命令里传秘密 | 本次要求安装登录、多个平台并存、后续复用 |
| GIT-ACCOUNT-01 | 明确命令边界，无额外总确认；switch_account/logout | 仅按用户要求切换/退出指定身份，不清其他账号；已有repo owner/name保留，切号不等于迁仓 | 本次要求随时切号及多账号共存 |
| GIT-HISTORY-01 | 实现边界，无人工绕过；commit/Transport.push | 只传当前脱敏源码及独立后续历史；首次非空外部历史或冲突拒绝，不强推 | 本次逐项选择独立脱敏历史，保留原历史及远端分支 |
| GIT-DATA-01 | 自动技术发布门槛；sanitize/examples | 不删工作数据；排除数据库必有已检查合成示例，未知内容阻止，不设“批准忽略” | 本次要求不含数据库/账号等敏感资料且附示例数据 |
| GIT-MIRROR-01 | 已授权适配，无审批；README导出/Client.create/mirror_notice | 非GitHub明显注明“此为镜像站”及真实GitHub链接；缺链接为必要输入，不编造 | 本次新增镜像标示和GitHub原站要求 |

最终包内人工审批1类：首次发布/新增仓库目标。登录/身份选择/原站URL为外部认证或必要输入；技术拒绝不能由模型自填批准绕过。后续更新不重复审批。运行Skill明确allow_implicit_invocation=true。无删除的上游断点，待决ID为空。

## 验证与边界

真实本地bare Git模拟两个远端、实际DPAPI、隔离Tk/CLI/MCP；覆盖首次审批、并发重复、no-op、双平台/单平台后全平台同步、失败/丢响应恢复、外部提交拒绝、切号及旧预览失效、秘密/篡改/旧历史隔离、SQLite示例main.py/约束/默认值/WAL、镜像原站说明。API参数及重定向/错误由协议测试覆盖。完整结果见docs/validation.md。

本次不修改/卸载OpenAI插件、不安装本机新插件、不导入真实GitHub令牌、不建真实测试仓库、不写用户实际项目或把市场推到GitHub。市场仍只发布Gogs main。真实API写入、首次登录交互及组织权限待首次批准的真实项目验收，不能把隔离测试当实际客户端已加载。

第一版Windows、HTTPS根地址平台、SQLite自动示例；其他引擎、原始CSV、二进制等未实现格式拒绝发布，不声称已脱敏。扫描不能证明任意混淆内容绝对无秘密；未知内容保持拒绝。系统平台及远端厂商内部不声称逐行审计。代码推送不等于Release/Tag/CI或部署。

真实合作式后台登录窗口验收发现表单控件未显示，已记录 [Issue #26](https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox/issues/26)。修复为先创建行再创建其子控件；同一路径重新截图实际核对下拉框、服务器和遮罩输入框已显示，启动/截图/关闭未观察到前台、光标或桌面变化，关闭后窗口消失。任务栏仅核实资格，不冒称肉眼图标已验收；未进行真实令牌登录。
