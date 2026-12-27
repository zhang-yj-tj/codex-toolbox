# plugin-importer 0.3.10：共享启动器协议同步

复核 manifest、两份运行 Skill、登录及发布桥接入口和 `interaction_launcher.py`。四个包的共用启动器同步可选 Git 前台回执协议；本包仍使用原来的登录窗口行为，不启用 Git 专用的前台请求。Gogs 凭据引用、登录复用、发布及 Issue 流程不变。真实用户上下文原导入器测试含 DPAPI 通过，不能将 Git 窗口观察当作本包前台验收。

下方 IMPORT-CHECKPOINT-01、IMPORT-VISIBILITY-01、IMPORT-AGENTS-REVIEW-01、IMPORT-GIT-BOOTSTRAP-01、IMPORT-AUTH-01、IMPORT-AUTH-LIFECYCLE-01、IMPORT-OS-01、IMPORT-PUBLISH-01 及 FEEDBACK 条目原决定保留；新增、删除及未决人工审批均为 0，运行 Skill 仍可自动选择。根 `AGENTS.md` 与 `docs/templates/AGENTS.md` 同批同步多仓库安全更新和交互前台原则；本包登录窗尚未适配新前台偏好，本次不自动应用本机全局指令。

# plugin-importer 0.3.9：开放Issue维护审查

共享登录控制器的完整校验移出注册表锁，再持锁复核并原子预留交互。锁忙仅报告unknown及明确标为历史的观察，不推荐另开登录窗；跨桥接保留安全字段。COMMIT_OUTCOME_UNKNOWN在窗口或worker退出后仍保持，禁止凭据提交重放。

检查最终运行入口、修改后的脚本/桥接和相关测试，并逐项复核下方既有完整断点表。官方认证、明确任务范围、凭据保护、未知写入不重放及宿主强制机制均保留；本次只有传输、进程或登录状态的技术修复，没有新增、删除或尚未决定的人工审批断点。依据为所有者本次修复全部开放Issue及既有授权、静默启动和幂等约定。运行Skill继续允许自动选择。

仓库根AGENTS.md与docs/templates/AGENTS.md分别复核：无需变更。现有能力触发、协作、文件和账号权限规则继续适用；此次不改变使用范围或人工决定，只修实现与诊断。没有自动应用本机全局指令。实际验收和限制记录于本包VALIDATION.json；历史验证不冒充本版新验收。

## 既有完整审查与决定

# plugin-importer 0.3.8：Gogs 共享密码可视化登录（Issue #36）

复核最终 manifest、两个运行 Skill 与 `agents/openai.yaml`、Gogs 发布/问题工作流及导入审阅引用。原路径 `main.py setup/feedback → publisher_bridge/Git 发布器` 保留。本次 `main.py login` 和 `setup` 共同验证原 DPAPI 凭据，确实缺失或 Basic 认证拒绝旧凭据才调用包内 `interaction_launcher.py → background_ui.py → 已核验 Windows 共用控制器 BackgroundTk → main.py` 的单窗验证、加密保存。Issue `LEGACY_LOGIN_MISSING` 对应 Skill 实际调用登录入口。原流程假 Tk 复现为确认按钮先销毁窗口、随后认证拒绝报错；无法在原窗重试。新实现由主线程遮罩窗和后台线程队列保持窗口响应，忙时阻止重复确认，401 清空密码供重新输入，网络或保存失败保留遮罩值供重试，不清旧文件。取消在原子写入开始前阻止提交；已开始原子替换、取消又无法及时核实的极端情况返回固定未知结果，后续应先核实已有加密凭据。

有效原凭据只读验证，保持 CTB1/DPAPI 当前与历史熵、源账号、凭据路径、共享引用与 Git 操作方式。密码不出现在命令参数、聊天、日志或互动回执；回执由既有私有目录和互动 ID 绑定。后台窗口以首次显示不激活的已核验宿主启动，保留任务栏入口。MCP 无暴露时使用相同控制器的受支持入口，无配套能力时手工 `setup --interactive` 仍可用。登录入口本身不触发依赖安装；原 setup 继续已获授权的 Git 依赖引导，验证成功后绑定共享引用。没有新增服务、外部权限或包内业务确认。

| ID | 最终变化、触发、决定依据 |
|---|---|
| IMPORT-CHECKPOINT-01 | 原逐项报告、获取仍未决定的实际审批点决定以及最终包审查门槛保留，`import-plugin/SKILL.md` 的包审查及发布段；依据既有导入规则。 |
| IMPORT-VISIBILITY-01 | 原不可检查区域需报告及由所有者决定是否接受的流程保留，`import-plugin/SKILL.md` 检查范围；依据既有可见性规则。 |
| IMPORT-AGENTS-REVIEW-01 | 原根仓库及通用模板同步审查、需更新则同批调整的流程保留；依据既有每次修改审查要求。 |
| IMPORT-GIT-BOOTSTRAP-01 | 原 setup 引导核验 git-publisher 0.2.5+ 依赖保留，`main.py setup → publisher_bridge.bootstrap`；依据既有明确首次依赖安装决定。`login` 仅处理凭据。 |
| IMPORT-AUTH-01 | 修改后保留真实缺失/认证失败时的必要密码输入，`main.py visual_login/setup/prompt_password`、`background_ui.py`、两份 Skill 及引用。按所有者当前可视化登录修复决定主动发起已核验的后台窗，取消有效，成功才加密保存和继续已授权操作。已有有效凭据直接复用；确认按钮提交认证输入，无额外审批。旧的自动入口仅返回手工指引的正常分支被主动窗口请求替代，缺少受支持入口的手工指引保留。 |
| IMPORT-AUTH-LIFECYCLE-01 | 新增自动审查标准，`import-plugin/SKILL.md` 的所有者规则、登录流程包审查、最终发布门槛及 `references/package-review.md`。依据所有者本次明确要求，有认证插件首装确需登录即实际调用认证入口，后续认证缺失/失效有同一轻量本机交互兜底，有效凭据复用。无账号插件无需新增登录；OAuth/SSO/验证码保留官方入口，不由插件代收官方密码。该审查项不设人工批准；实际发现新的未决审批或不可审查实现仍沿用既有逐项决定流程。 |
| IMPORT-OS-01 | 平台身份认证、DPAPI 当前用户权限、宿主审核/系统权限为真实外部机制，保留；windows-cowork 控制器启用、摘要、入口与首次显示核验属于技术条件，按既有静默启动和平台权限要求执行。 |
| IMPORT-PUBLISH-01 | 原默认全部已确认发布平台、显式单次子集、首次建仓按 Git 发布器决定保留；`main.py publish → publisher_bridge.invoke`。 |
| FEEDBACK-OPEN-01 | 原提出/再次提交/编辑/补充后读回 open，旧关闭条目重开，自动流程保留；依据既有明确 Issue 决定。 |
| FEEDBACK-CLOSE-01 | 原当前故障实测通过并记录结果后才单独关闭，取消人工关闭等待点的决定保留。 |
| FEEDBACK-EDIT-01 | 原 sections/append 编辑去重、未知回执先核对的技术约束和无需人工审批保留。 |

新增人工审批 0，删除人工审批 0，修改必要输入的展示与处理 1 类，新增自动认证生命周期审查 1 项，待决 0。旧报告中已取消的 Issue 人工提出和关闭等待点仍不启用；两份运行 Skill 均继续 `allow_implicit_invocation: true`。实际首次登录和系统批准由外部平台/宿主执行。

| AGENTS.md 审查路径 | 插件范围结论及依据 |
|---|---|
| 仓库根 `AGENTS.md` | 需同步且已复核同批新增 `Account-based plugins` 开发条款。原静默启动、核验单根 BackgroundTk、原数据保护与审批边界适用；新增需认证插件真实首装引导、后续兜底和有效状态复用要求已进入仓库开发规范。 |
| `docs/templates/AGENTS.md` | 需同步且已复核同批新增“统一登录体验”账号规则。原控制器优先、MCP 未暴露时复用受支持入口及不因网络错误重输密码的规则适用；通用模板补充须认证插件首装和后续认证的真实入口、必要官方机制、无秘密状态与复用约定。实际本机全局指令仍独立管理。 |

本插件隔离复现与回归见 `tests/test_importer_login_ui.py`，8/8 通过。模拟同窗错误反馈、线程隔离与重复点击、重试、关闭及加密准备期间取消、原子提交已开始时如实等待结果、原凭据保留、同一互动固定回执、已有凭据复用均已验证。原 `test_importer.py` 其余 11 项通过，真实 DPAPI 临时文件用例在沙箱进程返回 Windows DPAPI error 2，需以实际用户 Windows 执行上下文重新验证。当前实现的本机遮罩和 DPAPI 入口仅适用 Windows 与已核验 Tk 宿主；非 Windows 加密登录、真实市场首次密码录入、其他插件官方 OAuth/SSO/验证码流程未由本插件实现或验收。此次专项未操作真实账号、缓存、安装或远端 Issue；实际后台窗口及启动器验收另见本批验证结果。

# plugin-importer 0.3.7：静默 Git 与发布器桥接子进程

复核两份运行 Skill、引用、manifest、main.py setup/publish/feedback → publisher_bridge → 已核验发布器的 stdin CLI，兼容 Git 路径亦纳入审查。Windows 上直接调用 Git 和发布器 Python 子进程均显式使用 `CREATE_NO_WINDOW`；原有参数、标准输入输出、认证环境、超时与错误边界保留。缺少实际登录输入时，自动入口报告 `interaction_required` 及受支持的交互入口，不创建默认裸 Tk 登录窗口。用户主动登录或已核验 cowork 后台宿主仍可提供原密码输入能力，不新增业务审批或改变认证。第三方程序内部启动窗口的行为需另行验证。

| ID | 最终处理及依据 |
|---|---|
| IMPORT-CHECKPOINT-01 / IMPORT-VISIBILITY-01 / IMPORT-AGENTS-REVIEW-01 | 原逐项审查、未决门槛和两份规则同步审查继续适用。 |
| IMPORT-GIT-BOOTSTRAP-01 / IMPORT-AUTH-01 / IMPORT-OS-01 | 原 Git 依赖、凭据复用、必要输入与外部机制保留，交互展示入口按所有者工具静默启动要求落实。 |
| IMPORT-PUBLISH-01 / FEEDBACK-OPEN-01 / FEEDBACK-CLOSE-01 / FEEDBACK-EDIT-01 | 原多平台、Issue 自动处理及实际复验边界保留。 |

本次依据所有者明确的工具静默启动与前台保护要求，无新增、删除或修改人工审批断点，待决 0；两个运行 Skill 保持隐式选择。发布范围、原密码加密保存和 Git 最低依赖等原有约定保留。实际用户交互和系统审批仍依据真实机制。

| AGENTS.md 审查路径 | 结论 | 同批同步及复核 |
|---|---|---|
| 仓库根 `AGENTS.md` | 需修改 | 同批同步开发与验证的静默启动、自动子进程与必要交互约束。 |
| `docs/templates/AGENTS.md` | 需修改 | 同批同步“工具静默启动与前台保护”，按自动后台运行及必要登录交互落实。 |

新增 `tests/test_core_silent_launch.py` 六项全部通过。其中真实 Windows 隔离 Python 进程通过桥接入口读取合成 JSON stdin、返回 stdout，检测 `GetConsoleWindow()` 返回空；另外验证两种桥接超时、Git 环境和作用域参数。本次专项无实际安装、身份认证、远程发布、问题写入或真实 GUI 验收。

# plugin-importer 0.3.6：每次改动同步审查 AGENTS.md

本次更新实际两份运行 Skill、导入审查模板及两份引用说明、manifest 和 README。复核现有 main.py setup/publish/feedback → publisher_bridge/Git 插件与自动选择策略，保留其运行逻辑，继续使用固定来源和已核对的 Git 依赖。

| ID | 最终处理及依据 |
|---|---|
| IMPORT-CHECKPOINT-01 / IMPORT-VISIBILITY-01 | 保留所有者的逐项检查、最终审查、无法检查区域报告及未决项不得发布约定。已明确覆盖的安装许可与必要权限继续依原实际用户决定复用。 |
| IMPORT-GIT-BOOTSTRAP-01 / IMPORT-AUTH-01 / IMPORT-OS-01 | 保留最低 Git 依赖及引导、现有凭据复用、实际身份输入与外部系统授权机制。 |
| IMPORT-PUBLISH-01 / FEEDBACK-OPEN-01 / FEEDBACK-CLOSE-01 / FEEDBACK-EDIT-01 | 保留已确认平台发布、Issue 自动提出/编辑/增补后读回 open 与原场景复验后关闭，首次建仓按既定 Git 插件决定。 |
| IMPORT-AGENTS-REVIEW-01 | 按所有者本次要求新增每次导入、更新、融合及修复的两份仓库 AGENTS.md 实际审查、必要源码同步、逐份结论记录。此为自动审查步骤；本次仓库同步无需额外人工批准，本机全局指令通过独立已授权操作管理。 |

两份 Skill 保持隐式选择。新增人工审批断点 0，删除 0，待决 0。当前改动只调整市场源码的审阅流程，不为测试执行真实安装、认证、发布或 Issue 写入。

| AGENTS.md 审查路径 | 结论 | 实际更新及复核 |
|---|---|---|
| 仓库根 `AGENTS.md` | 需修改 | 本批开发规则已经强化每次修改须检查两份文件，要求记录结论及必要同步。 |
| `docs/templates/AGENTS.md` | 需修改 | 插件导入与改造的能力及使用时机已增加 AGENTS.md 同步审查，工具箱管理器的三项独立功能亦已更新。 |

报告模板已增加独立审查表，修复 Skill 及其引用进入相同审查流程；现有审批断点和自动问题提交/关闭规则未增加等待条件。仓库开发规则与分发模板路径已复核，模板保持可分发。

# plugin-importer 0.3.5：复用明确的安装许可授权

本次复核两份运行 Skill 及自动选择配置、审查分类引用与模板、`main.py setup/publish/feedback` → `publisher_bridge` 的引导与实际决定边界；只修改审查说明和版本标识。

| ID | 最终处理及明确依据 |
|---|---|
| IMPORT-CHECKPOINT-01 | 修改后保留逐项报告、最终包复审及未决不得发布的门槛。所有者本次在其用户 AGENTS.md 中明确授予安装许可与必要权限持续授权，覆盖已指定安装、更新、修复中的标准软件许可/EULA 代接受及必要依赖、驱动安装和权限申请。此类项记录实际触发条件、适用依据及已决状态，其他未决项仍逐项取得决定。 |
| IMPORT-GIT-BOOTSTRAP-01 / IMPORT-AUTH-01 | 保留已授权的 Git 依赖引导、既有凭据复用和实际认证输入；普通导入不会安装业务插件。 |
| IMPORT-OS-01 | Windows UAC、安全桌面、宿主强制审核等外部事实单列，保持实际机制及结果；许可接受的任务授权不能代替系统批准。仓库声明仅记录所有者决定，不替其他使用者授权。 |
| IMPORT-PUBLISH-01 / FEEDBACK-OPEN-01 / FEEDBACK-CLOSE-01 / FEEDBACK-EDIT-01 | 保留上一版市场多平台发布、Issue 自动处理、实际复验关闭规则及 Git 插件首次建仓确认约定。 |

导入包的实际人工断点审查流程继续保留，无新增人工断点、无删除人工断点、无待决项。两个运行 Skill 保持自动选择；未执行真实安装或改动当前用户凭据。现有依赖最低版本和发布调用路径保留。

# plugin-importer 0.3.4：长期平台清单与多平台发布

下列历史 Gogs-only 规则由当前所有者明确的新规则替代。安装仍走唯一既定 Gogs 市场；发布委托 git-publisher 0.2.5+，默认已确认的全部平台，允许用户明确指定单次子集。

| ID | 当前处理及依据 |
|---|---|
| IMPORT-CHECKPOINT-01 | 实际包及依赖审查；逐项按所有者决定，既有规则保留。 |
| IMPORT-PUBLISH-01 | 废弃单端直推路径；main publish 与兼容函数均走校验后的 publisher_bridge，用户最新长期平台规则覆盖旧 Gogs-only。 |
| GIT-DEPENDENCY-01 / IMPORT-AUTH-01 | 最低 Git 插件 0.2.5，固定摘要，引导安装/原 DPAPI 凭据复用保留。长期清单确认由 Git 插件统一执行，避免重复。 |
| FEEDBACK-OPEN-01 / FEEDBACK-CLOSE-01 / FEEDBACK-EDIT-01 | 真实问题自动提出、增补后核验打开，原场景复验通过才关闭，继续保留。 |

导入器本身无新增人工断点，真实平台/目标确认使用 Git 插件同一流程；隐式选择仍启用。本次源码更新不自动安装插件或修改真实账号。重新追踪 main.py setup/publish/feedback → publisher_bridge → Git 依赖，从原有真实 catalog/管理器回执核对摘要并执行同一 stdin CLI。

### 验证

导入器 12 项、Git 发布器 34 项、Git 协作 27 项、账号迁移 5 项全部通过；完整 Windows 回归 341 项，339 通过、2 项环境原因或隔离注册集成未启用而跳过，0 失败或错误。验证了默认发布委托与显式子集透传、固定依赖摘要/最低版本、隔离 DPAPI 兼容、原共享账号复用与真实本地 Git 多平台结果。当前用户的长期平台清单已通过 Git 发布器真实保存和读回；目录18插件/2服务及三份运行 Skill 显式自动选择验证通过。本机原生安装缓存未更新，生产多端故障与真实首次建仓未做写入测试。详见 [验证记录](../../docs/validation.md)。

# plugin-importer 0.3.3：打开问题修复复核

Issue #2/#10：同步认证说明与最低 Git 依赖；Issue #11 的 0.3.2 自动重开修复继续保留。

所有者本次明确要求修复全部打开 Issue，实测修复后关闭；既有自动反馈、凭据复用、Gogs-only main 规则适用。逐项重新追踪修改入口、对应 Skill、MCP/CLI、状态与实际传输。

| ID | 最终处理与触发条件 |
|---|---|
| IMPORT-REVIEW-01 | 真实包与依赖逐项检查；未决人工断点先报告，已有明确决定复用 |
| FEEDBACK-OPEN-01 | 提出/增补后 open，关闭原条目自动重开，历史保留 |
| FEEDBACK-CLOSE-01 | 当前全部未解决问题实际复验后单独关闭；新增内容作废旧依据 |
| GIT-DEPENDENCY-01 | 最低 git-publisher 0.2.4；首次依赖引导是既有授权，不在本次发布测试中安装 |
| AUTH-INPUT-01 | 共用原凭据，确实缺失/无效才输入，Token-only 401 不作为密码过期证据 |

新增人工审批0，删除人工审批0，未决项0。上述保留/技术调整均依据现有所有者决定和本次修复目标，不推断未来审批移除。所有运行 Skill 继续 allow_implicit_invocation=true。本次无新第三方依赖、常驻服务、全局权限或本机安装/缓存更改；发布只到既有 Gogs main。原完整审查和来源保留如下，当前变更与真实/夹具验收见 docs/open-issues-20261217.md。

# 0.3.2：补充问题后重开同一 Issue

所有者明确要求“所有提出或增补的 Issue，提出问题后是打开状态”，并报告关闭后的新实测没有重开。实读原 Issue #2 确认该情况；旧代码回归复现返回 closed。

| 检查点 | 最终行为 | 决定依据 |
|---|---|---|
| FEEDBACK-OPEN-01 | 新建、编辑、评论/补充及再次提交后核验 open；关闭则自动重开原条目 | 所有者本次明确要求；无人工等待 |
| FEEDBACK-CLOSE-01 | 新补充使旧关闭依据失效；单独重新实测当前问题通过后才关闭 | 沿用实际原场景复验约定 |
| FEEDBACK-RETRY-01 | 内容与状态分别核验；保留回执，未知写入不自动重发；只读状态查询不重开 | 保留原幂等要求 |

新增人工审批：0；删除人工审批：0；未决点：无。首次建仓、导入包逐项审查、平台认证等既有边界不变；运行 Skill 继续允许隐式选择。不修改当前电脑插件安装/缓存与账号配置。Git 发布器补充通用 API Issue 状态校验及新评论使关闭快照失效；导入器依赖提升为 git-publisher 0.2.3+。验证见 docs/validation.md 最新记录。

# plugin-importer 0.3.1：仓库所有者地址修正

所有者已将项目转入个人账号zhang-yj，本版本将本包仓库/市场/Issue的可执行地址改为该账号名下；不创建仓库、不改认证权限或既定人工断点、不安装本机。固定第三方来源与原始证据保留，历史加密标识仅用于读取原凭据，不能成为网络目标。所有运行Skill的主动选择策略与既定确认条件保持。

ADDR-OWNER-01：地址变更由本次明确迁移要求授权；最终没有新增/删除人工审批。入口仍为既有Skill/MCP/脚本，仅Git发布器与导入器增加同账号旧凭据的只读兼容。版本与内容摘要同步更新；迁移验证见仓库docs/owner-migration.md。

# 插件导入与改造 0.3.0 最终包检查

## 0.3.0 Git依赖与自动详细Issue

重新追踪两份Skill/agents及全部引用 → main.py setup/publish/feedback → publisher_bridge → 管理器install/真实回执或catalog摘要校验 → git-publisher 0.2.0+的stdin CLI。新依赖由所有者本次明确要求首次引导安装；不用第二个市场，不因普通包导入安装该业务插件。MCP实际加载、原生登记、prepared分别报告。无脚本下载、隐藏Hook或缓存写入。

setup在获得既有市场checkout后先安装/复用Git插件，再复用或一次性询问原zhang-yj密码，最后reuse_importer_login引用同一个原DPAPI文件。CLI远端发布和Issue操作只代理Git插件；旧纯函数保留给旧代码兼容，不再是CLI/Skill选择的远端实现。缺少源码/回执说明必要输入，由管理器选取既有Gogs主源，不静默换Github、猜缓存或强制第二市场。

反馈draft要求版本、signature、触发步骤、期望/实际；补齐环境、复现状态、原因/假设、修复计划及限制。新sections编辑正文，append去重评论，保留报告ID、远端正文绑定及未知结果核验。prepare-close要求实际原复现、修复后观察、方法和passed声明，关闭前正文变化拒绝；版本变化不关闭。声明必须来自Agent真实工具证据，不能由程序凭空证明测试已发生。

| ID | 最终变化/位置 | 最终行为 | 明确决定依据 |
|---|---|---|---|
| IMPORT-CHECKPOINT-01 | 既有保留；import-plugin全文审查流程 | 导入包实际人工断点仍先逐项报告并按既有/本次决定处理，未决包不发布 | 所有者原逐项导入审查要求，未被Issue新规则取消 |
| IMPORT-GIT-BOOTSTRAP-01 | 本次新增已授权安装，无重复总确认；setup/bridge/bootstrap | 首次引导安装或复用Git插件，校验摘要/原生登记；不以测试安装真实环境 | 本次明确要求首次安装时安装Git发布插件 |
| IMPORT-AUTH-01 | 外部必要输入保留；setup/legacy | 原密码文件一次输入、全部Skill及Git传输按引用复用，不复制或重复询问 | 既有共享密码及本次统一Git操作要求 |
| FEEDBACK-SUBMIT-01 | 原人工点已删除；Feedback.submit/Skill | 真实相关问题自动提出，尽量详细可复现，未知复现/原因如实标注 | 所有者最新明确去掉Issue两个人工断点、允许自行提出 |
| FEEDBACK-CLOSE-01 | 原人工点已删除；prepare_close/close/Skill | 实际复验后自动写修复思路、改动/版本/证据并关闭；未实测只补充 | 同次新要求自测修复后记录思路 |
| FEEDBACK-EDIT-01 | 本次新增自动范围；Feedback.update/bridge | 编辑原报告sections及追加去重评论，不重新开同问题，外部变化不覆盖 | 本次明确要求Issue编辑和补充 |
| IMPORT-PUBLISH-01 | 已授权市场发布路径调整；main publish→Git插件 | 仅既有Gogs main，不创建新仓库/分支/PR，不向旧Github推送 | 既有Gogs-only及本次远端操作统一Git插件要求 |

本包提出/关闭Issue人工审批共0类。导入本身的逐项检查仍保留；Git插件新仓首次确认不受取消影响。无未决项；两份Skill继续allow_implicit_invocation=true。--confirm仅兼容内容完整性校验，不是待人工批准；系统/平台权限仍是外部机制。

实际测试：依赖在临时HOME准备、不原生安装；stdin路由、摘要和版本拒绝、原密码格式/DPAPI复用、自动Issue去重、编辑/补充、真实HTTP/CSRF和实际验证门槛。线上仅只读核对原生表单路由；最终发布使用Git插件执行Gogs既有main更新。不安装本机、不改现有账号/配置、不把历史草稿当远端Issue或批量补提交。完整回归及剩余真实平台验收见docs/validation.md。

以下是历史审查，涉及Issue人工审批的旧规则已由本节替代。

## 0.2.1：Issue #2 与共享凭据

所有者要求修复 Gogs 认证错误，并要求插件内所有 Skill 复用已保存密码。本次复核最终 main.py 的 setup/status/publish/feedback、credential_store、Store、check_password、safe_environment/git、非交互退出，以及两份 Skill 和其引用。全部入口通过同一个 credential_store 使用原 DPAPI 文件，不按 Skill/版本/工作目录新建凭据；只保留显式 --credential-file 隔离测试能力。已输入的密码验证通过并复用，没有再次询问、迁移或覆盖用户凭据。

认证改为固定用户的 Basic GET /api/v1/users/zhang-yj/tokens，只检查 200，不读取响应正文或创建 Token。已核对 Gogs v0.14.4 官方 api.go：/user 需 reqToken，tokens 路由需 reqBasicAuth。401 与 403/404/405/网络错误分类，不把接口或权限问题当成坏密码。git 仅在子进程信任明确选择的精确 checkout，仍禁 Hook、trace、凭据助手和跳转，不写全局 Git 配置。CLI 参数调用不暂停；双击入口的暂停捕获 EOF，保留原始错误。

### 0.2.1 最终完整断点复核

| ID | 最终状态及触发 | 既有/本次决定依据 |
|---|---|---|
| IMPORT-REVIEW-01 | 保留：实际包及最终包未决审批必须逐项报告/取得决定 | 所有者既有逐项导入规则不变 |
| IMPORT-VISIBILITY-01 | 保留：无法检查的实现需报告并由所有者决定是否接受 | 所有者既有规则不变 |
| IMPORT-GOGS-AUTH-01 | 有效共享凭据直接复用；仅明确 setup 且缺失/确实失效时输入；接口/身份环境错误不重复询问 | 所有者要求所有内部 Skill 共用密码、已输入则复用；首次安装凭据输入决定仍适用 |
| FEEDBACK-SUBMIT-01 | 保留：完整脱敏 Issue 预览确认后提出 | 所有者要求提出问题须人工确认 |
| FEEDBACK-CLOSE-01 | 保留：修复证据和关闭预览确认后关闭，不因更新版本自动关闭 | 所有者要求关闭须另行人工确认 |

新增包内审批断点：无；删除审批断点：无；待决 ID：无。两份 Skill 自动选择 true 不变。无 MCP/Hook/新服务依赖。认证只读验证及现有 Issue 只读同步已通过，单元/回归结果见 docs/validation.md；没有提交、评论或关闭真实 Issue。只发布 Gogs main，不修改真实插件安装/配置。

以下为 0.2.0 及更早版本的历史审查，不代表当前认证接口：

本仓库原创，MIT，plugin-importer 0.2.0。保留导入/凭据/发布能力，新增 report-plugin-problem 自动选择 Skill 与标准库 feedback.py；不增加 MCP、Hook、常驻服务或外部依赖。以下为当前报告，旧版内容保留为历史。

## 所有者决定与范围

- I1/I4/I5 继续适用：检查实际包、逐项报告审批，更新只进自建 Gogs，固定账号与本机加密凭据复用。
- I6：所有者要求插件故障自动记录，向仓库提出问题和修复后关闭都必须人工确认。随后明确选择 **Issue**，全部代码直接改原 main，不创建独立反馈分支/PR。
- 本次只发布包源码。没有为测试提出/关闭生产 Issue，没有修改用户真实安装、配置、凭据或 Gogs 匿名权限。

## 最终检查覆盖

| 入口 | 实际调用链与检查 | 验证边界 |
|---|---|---|
| plugin.json / 两份 Skill | 原 import-plugin 的路由和修复后检查；新增 report-plugin-problem 正文、agents/openai.yaml、feedback-workflow.md；原审阅/凭据/模板引用复核 | 两份运行 Skill allow_implicit_invocation: true；onboarding 保持原流程 |
| main.py feedback CLI | draft/preview/list/check/prepare-close 只操作本地；submit/close 在确认摘要匹配后才读密码/发网络；sync 只读远端 | 缺少/失效确认不读取真实凭据、不提交/关闭；没有 Git 创建分支、checkout 或 worktree 操作 |
| feedback.py 草稿/状态 | 字段/插件来源、版本、脱敏、稳定 ID、本地跨进程锁、原子写、草稿修订、摘要绑定、版本变更候选 | 原始日志不上传；自动脱敏非完备保证，人审完整预览；源码目录不用于存放报告 |
| feedback.py Gogs | 固定 HTTPS 仓库和账号、Basic 身份、Cookie/_csrf 原生表单、禁跳转、分页找 exact marker、状态/修复记录读回 | 根据实际 Gogs 0.14.4 表单/路由实现，不假设 PR API；使用 Issue，不建反馈分支 |
| 提出/关闭状态机 | 状态先落盘，再写远端；重复/超时先查；unknown 不自动补 POST；两种摘要不可互换；修订正文/依据使旧批准失效 | 合成 HTTP 服务覆盖认证、Cookie、CSRF、重定向、真实往返及同一动作仅一次；未向真实 Gogs 发写请求 |
| 目标平台只读预检 | 复用已授权服务器私有凭据，只读访问目标 /issues/new 及 /issues 列表 | 已观察认证成功、CSRF 可用、列表可读；mutations=0，不代表真实创建/关闭已验收 |

## 最终完整断点与逐项决定

| ID | 来源/变化 | 最终位置和触发条件 | 决定与最终状态 |
|---|---|---|---|
| IMPORT-REVIEW-01 | 旧版保留 | import-plugin 的实际包/最终包发现未决审批时，同次报告后取得逐项决定；无未决不再加总发布确认 | I1；保留 |
| IMPORT-VISIBILITY-01 | 旧版保留 | 来源实现无法完整检查时，同次报告由所有者决定该限制下是否导入 | I1；保留 |
| IMPORT-GOGS-AUTH-01 | 旧版保留 | 首次 setup 或认证失效请求本机密码；有效加密凭据直接复用 | I5；保留，不因每个反馈重复询问密码 |
| FEEDBACK-SUBMIT-01 | 本次新增 | report-plugin-problem/SKILL.md:16–17；main.py 的确认前置检查；feedback.py submit | I6 明确要求提出需人工确认；展示完整脱敏报告，确认后仅建该 Issue，内容改变旧摘要失效 |
| FEEDBACK-CLOSE-01 | 本次新增 | report-plugin-problem/SKILL.md:23–24；main.py 的确认前置检查；feedback.py close | I6 明确要求关闭需人工确认；验证原故障、展示依据后确认关闭；版本提升或“修好了”不自动等于关闭授权 |

反馈流程恰好新增两个人工确认点：提出、关闭；自动记录、脱敏、读取状态、准备预览不加审批。原有导入审阅条件与认证输入独立保留，没有删除项、待决项或泛化发布总审批。无需为实现 I6 再问一次是否保留其明确要求的断点。最终表在发布前向所有者报告。

## 验证、限制和发布结论

新增 8 项测试，完整回归 72 项中 71 项通过、1 项真实 Codex 安装测试按边界跳过；修订草稿/失效摘要的后续相关测试通过。两份 Skill 结构、引用、自动选择、manifest/catalog 0.2.0、内容锁和便携包验证通过，详见 docs/validation.md。

在真实 Gogs 仅执行认证表单与列表只读预检；生产 Issue 的提出/关闭留待用户分别确认后的首次实测。表单变更/状态无法识别时报告未核验，不盲写或假报成功。模型是否实际获得聊天批准仍由 Skill 的对话流程承担，摘要只能绑定内容，不能证明人类曾发言。

“及时”指本次会话的故障与修复/更新流程主动核对；没有后台轮询、跨会话实时监控或定时任务。其他人员完成的修复在下次调用时检查。未授权新增此类服务。可按已定范围发布 0.2.0，仅 Gogs main；本机不安装。

---

## 历史 0.1.3 报告（旧描述仅适用于对应版本）

# 插件导入与改造 0.1.3 最终包检查

本仓库原创、MIT；版本 0.1.3。新增 Windows 本机凭据与固定目标发布脚本；不新增常驻 MCP、安装 Hook 或服务。0.1.2 报告作为下方历史记录保留，其中“没有脚本”等描述仅适用于历史版本。

## 本次决定

- I4：所有者明确要求以后仅更新自建 Gogs，停止 GitHub 镜像。本次固定市场地址、main 分支及发布账号 zhang-yj。
- I5：所有者明确要求把地址、方法及静态用户名写入 Skill，首次安装询问密码，后续保存复用；允许 Skill、MCP 或组合。本版采用 Skill + Python 标准库脚本，Windows 当前用户 DPAPI 加密保存，密码不进入公开包。
- I1 的逐项审批/可见性报告与最终包发布门槛继续适用；本次市场源码更新不授权修改真实本机安装或配置。

## 最终实际检查覆盖

| 入口 | 实际检查的调用链 | 结果与边界 |
|---|---|---|
| plugin.json | 0.1.3、Gogs repository、原 onboardingSkill → import-plugin/SKILL.md | 无新增自动执行 Hook；引导是否被宿主执行不作虚假保证 |
| Skill 与引用 | 完整正文、agents/openai.yaml、references/package-review.md、references/gogs-publishing.md、assets/import-review.template.md | 自动选择 true；保留旧审阅门槛，新增固定 Gogs/用户名与首次密码流程 |
| 根 main.py setup/status | Store → 当前用户 DPAPI；本机遮罩窗口；HTTPS /api/v1/user → 返回账号核对 → 原子保存 | 密码只在进程内和加密文件；status 不输出秘密；取消、认证失败或网络错误不覆盖旧数据 |
| 根 main.py publish | 固定市场校验、干净 main、origin 两方向核对 → 解密 → 认证 → 无 force 的固定单分支 push → ls-remote 读回 | 不推 GitHub；不推 tags/all；禁 Git trace/助手/重定向/Hook，认证头仅在子进程临时环境；不打印 Git 错误内容 |
| 测试 | test_importer.py 六项：首次输入/后续复用、失败与取消保留、真实 DPAPI 临时文件、Git 环境、GitHub 目标拒绝、推送超时后核对与重复无操作 | 合成密码；真实当前用户 DPAPI 在 Windows 原生执行上下文通过，受限沙箱密钥访问受限不能冒充成功 |

## 最终完整断点及决定

| ID | 变化与最终证据 | 触发条件与处理 | 决定依据与状态 |
|---|---|---|---|
| IMPORT-REVIEW-01 | 旧版保留；SKILL.md 所有者规则、发布门槛及报告模板 | 实际包/最终改造包存在未决审批，向所有者逐项报告，未决只留草稿；不另加总发布确认 | I1；保留 |
| IMPORT-VISIBILITY-01 | 旧版保留；SKILL.md 实际包检查与无法验证处理 | 无法完整检查来源实现时，在同一报告中由所有者决定该限制下是否导入 | I1；保留 |
| IMPORT-GOGS-AUTH-01 | 本次新增；SKILL.md 首次安装与凭据；main.py prompt_password/setup | 安装引导要求输入固定用户名的密码；已有有效加密凭据直接复用，不再人工确认。缺失/认证失效才请求密码；网络故障不换密；取消不保存、不发布 | I5 明确要求首次询问和后续保存复用；新增已获决定，不追加审批 |

最终保留两类原有审阅条件，新增一个由所有者明确要求的凭据输入断点；无删除的旧审批，无未决 ID。没有增设“保存密码前再同意”“每次推送再确认”或总发布审批。Gogs 身份/来源、Windows 用户密钥访问、环境执行权限为技术/外部边界，不能靠 Skill 取消。

## 发布和验证边界

版本及 catalog 锁同步更新；Skill 结构与自动选择通过。新增六项测试通过，真实 DPAPI 测试只在临时目录使用合成密码；没有读取/初始化真实本机凭据，没有弹出真实密码窗口。完整市场回归 64 项中 63 项通过，1 项真实 Codex 安装测试按边界跳过；目录验证、Skill 结构及便携包通过，详见 docs/validation.md。本版不再触发 GitHub CI。

当前自动加密脚本仅支持 Windows；其他平台可继续使用包检查 Skill，发布需既有系统安全钥匙串，不允许明文降级。宿主未执行 onboardingSkill 时首次使用必须补做 setup，不能声称安装必定自动弹窗。真实用户首次密码输入窗口/该凭据的实际推送由用户后续安装验证，本次发布沿用已授权的服务器私有发布通道，未把真实密码写入客户端测试或仓库。

最终完整表在发布前已向所有者报告，逐项决定覆盖 I1/I4/I5，待决为零；发布至既定自建 Gogs，不改实际安装或配置。

---

## 历史 0.1.2 报告（不描述 0.1.3 的脚本与凭据能力）

# 插件导入与改造 0.1.2 最终包检查

## 来源、覆盖与决定依据

本仓库原创，plugin-importer 0.1.2，MIT。本次来源适配以 0.1.1 为基础（其三条门槛由 0.1.0 升级而来）；最终重新阅读 plugin.json、skills/import-plugin/SKILL.md、agents/openai.yaml 及正文引用的 references/package-review.md、assets/import-review.template.md。没有 MCP、脚本、hooks、服务或其他运行时 Skill；自动选择策略继续为 true。

决定 I1：所有者既有明确要求为导入前检查实际包，报告断点并由所有者决定保留或改造。本次要求按三条强化：审查最终包、每项对应明确决定、待决只能留草稿。

决定 I2：本次用户明确要求将增强后的导入 Skill 更新到市场，保持本机安装和配置不变。该范围允许本次源文件修改与市场发布，不包含本机安装。

## 最终完整断点表

以下位置相对最终 skills/import-plugin/SKILL.md。两类待决情况并入同一次断点报告/决定流程，不新增一次总发布审批。

| ID | 来源/变化 | 最终位置与证据 | 触发条件及影响 | 决定及适用依据 | 最终状态与核验 |
|---|---|---|---|---|---|
| IMPORT-REVIEW-01 | 修改后保留 | SKILL.md:13、39 | 实际包或改造后的最终包存在尚未决定的审批条件，向所有者逐项报告；没有适用决定不能发布 | I1 明确要求逐项决定，不允许模型自行推断授权 | 保留；范围涵盖自加确认条件和最终数量核验 |
| IMPORT-VISIBILITY-01 | 上游保留（本仓库旧版流程） | SKILL.md:29 | 无法完整检查来源实现时如实列项，由所有者在同一报告中决定该限制下是否导入 | I1 的实际包检查与所有者决定规则；本次不移除既有检查限制报告 | 保留；本包不存在此类远端不可见实现 |

本次新增的是自动核验要求：最终包重审、变更类型标记、逐项决定证据、数量核对、待决 ID 与草稿门槛。它们检查既有决定是否足够，不要求所有者在已有明确发布请求且无未决项时再批准一次。

## 外部事实与输入

自动选择不新增 Codex、OS 或账号权限。外部审批与真正缺失的信息单列，不能把实际需要同意的自设条件归成信息输入而隐藏。本包所有运行入口和引用均可读取，无未决检查盲区。

## 发布核对

- 所有者限定：强化上述三条门槛；未限定本导入 Skill 的待决情形数量，不增设总发布审批。
- 最终保留记录：IMPORT-REVIEW-01 与 IMPORT-VISIBILITY-01，两类触发情况，属于同一次报告/决定流程。
- 本次新增人工审批：无；新增的是最终包核验，不是发布总审批。
- 逐项决定依据：I1 覆盖断点审阅与最终包核验，I2 覆盖本次市场更新及不改本机边界。
- 待决 ID：无。最终内容与 I1/I2 相符；具体表项在发布前向所有者报告。
- 本次不执行任何原生插件安装，不改本机安装与配置；测试使用临时数据目录。
- 验证：Skill 结构、引用、自动选择配置、catalog/manifest 一致性与仓库回归测试；实际结果以本次检查记录和 CI 为准，不以规则存在代替对未来执行效果的验证。

此前 0.1.1 的检查结果：两份 Skill 结构校验通过；自动选择、入口、引用与上游材料校验通过；目录内容验证与便携包构建通过；仓库测试 41 项中 40 项通过，1 项原生安装测试未启用并跳过。未执行原生插件安装。

## 本次来源适配决定 I3

所有者明确要求部署自建 Git 服务，并指定 home/lhome 代理且不使用 SSO。本次将发布目标解析为已审阅的 catalog.marketplace_source，保留原有断点规则和自动选择策略。新增的是来源/remote 一致性核验，不新增人工审批或客户端迁移。推送来源不匹配时报告准备未完成；本机安装和配置不在本次执行范围。原两项断点均未增加或删除，待决项仍为零。

0.1.2 最终检查：重新复核运行时 Skill、策略与两份引用；IMPORT-REVIEW-01 和 IMPORT-VISIBILITY-01 触发条件未改变，分别继续使用 I1 的逐项决定及检查限制决定，I3 仅改变目标来源解析。无新增/删除项，无未决 ID；已在发布前向所有者报告最终表项与数量。两份修改 Skill 的结构校验通过；45 项仓库测试中 44 项通过，1 项原生插件安装集成跳过。本次只在隔离 CODEX_HOME 读取自建市场目录，未安装插件。

## 0.3.11 多聊天审查

不同报告可并行。同一报告按 ID 互斥，遇到 waiting 按 retry_after_ms 继续等待，以原 ID 读回 preview 和 sync。仅草稿且远端无相同标记时才续接首次提交。待核实的编辑、补充、关闭和发布先读回，禁止换 ID 重发。

已检查运行入口、锁的获取与释放、Skill、manifest 和原验证记录。依照所有者本轮明确的并行与等待要求保留已有授权和人工断点，未增加人工确认。仓库根 AGENTS.md 的发布开发规则继续适用，分发模板 docs/templates/AGENTS.md 已同步多聊天续接与独立修复职责。

### 0.3.11 仓库同步失败与代码交付

审阅 feedback.py、CLI、本地原子回执和 Git 发布器追加评论与核验入口。沿用原 Issue 自动处理和发布范围。使用者已明确要求发布失败时必须提供具体修复代码，已同步两份 Skill 和反馈工作流。新增 patch 字段支持可应用的统一差异补丁，拒绝有脱敏损失的代码。认证失败前先保存本地修复内容，未知提交按原标记读回。没有新增人工断点。仓库根 AGENTS.md 和分发模板同步修复发布责任。

补丁检查只在 Python 差异块中识别单行直接读取凭据的赋值。按语法树检查调用与参数，只暂时屏蔽扫描副本中该赋值的等号，正文、评论和本地草稿保留逐行源代码。敏感行、附带默认值和二进制的拒绝覆盖在 tests/test_feedback.py。权限与发布断点继续沿用原决定。
