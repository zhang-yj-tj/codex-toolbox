# toolbox-manager 0.4.2：识别旧线程初始化断开

Issue #51 的隔离复现显示，插件更新后，旧线程可能仍尝试运行已移除的入口。宿主返回带服务标识的失败行，原有检查只处理空列表。现在仅接受本地 stdio 在初始化应答前关闭、无服务信息及工具、身份匹配、鉴权状态为 unsupported 的已知回执。检查默认只读。明确修复时仍由原客户端核实安装来源、版本、内容摘要、全局服务和已加载线程，在锁内复查后最多执行一次同版安装，并在同一线程读回健康状态。未知错误、鉴权失败、缓存工具和安装漂移均停止操作。

根 AGENTS.md 与 docs/templates/AGENTS.md 已复核。此次只修正既有故障分类，沿用原授权、来源核对和未知写入读回规则，无新增人工断点、依赖或设备操作。隔离宿主测试使用合成服务，原聊天恢复需由拥有连接的客户端另行验收。

# toolbox-manager 0.4.1：Colab 首装登录接入

本次将 `colab-compute` 加入已验证原生安装的登录入口、安装引导及 GUI/CLI 可选项；先校验登记、内容摘要和随包入口，再调用插件本机授权窗口。已有授权直接复用；账号缺失或确认失效时由 Google 官方页面交互，不传递或记录秘密。旧版已安装、窗口未加载和真实账号状态仍分别报告。没有新增人工审批；账号授权保持 Google 外部机制。根 `AGENTS.md` 无需更改，已有账号型插件规则适用；分发模板增加 Colab 能力及实例清理边界。合成测试覆盖固定入口、同一请求 ID、脱敏结果与未验证安装拒绝；真实 Colab 初始授权由本任务独立实际验证。

# toolbox-manager 0.4.0：真正的一键更新全部

本次为原有管理器的功能扩展，运行时仅使用标准库；新增 `update-all` CLI 和桌面“更新全部”入口，调用同一个 `UpdateAll.run`。已追踪 main.py → cli.py / gui.py → update_all.py → Manager.refresh/install/_register、AntigravityManager.refresh/change/reconcile、AgentsManager.preview/apply，以及 storage 的目录摘要、原子文件和跨进程锁。Skill、references、manifest、版本和目录锁随实际包发布。

## 最终断点及决定

| ID | 变化 | 最终触发与行为 | 决定依据 |
|---|---|---|---|
| MANAGE-MIGRATION-01 | 原有保留 | 旧市场、同名不同来源或无法核实的身份仍返回 pending/unknown，不卸载、不切源。禁用项保持禁用；未管理安装明确跳过 | 已有来源迁移须单独授权的规则，本次只要求全量更新已有可管理项目 |
| MANAGE-ALL-SCOPE-01 | 原编排改为代码实现；没有新增人工等待 | 明确 `update-all` / “更新全部”包括本市场已安装 Codex、可管理反重力及仓库 AGENTS.md 模板；查询和单平台请求不扩大成全量 | 所有者明确要求一键包含三类、跳过未变项，并已有仓库模板唯一源的决定 |
| MANAGE-AGENTS-01 | 原有模板应用流程保留，批次内自动执行已授权步骤 | 模板生成绑定预览、写前复核、旧字节备份及读回；相同字节不写。缺源、无效内容或并发编辑返回未完成，不要求用户“确认绕过” | 所有者已明确全部更新授权整份采用仓库模板；单插件更新不应用全局规则 |
| MANAGE-RECOVERY-01 | 原有未知写入规则保留并扩展至批次 | 同批稳定 request_id、逐项持久回执及未知 add 读回；完成/未知不盲重发，真实 busy 返回等待信息；独立项失败继续其余分类 | 已有多聊天排队、未知结果先核实及本次避免重复操作的要求 |

最终包内人工确认仍仅有原迁移边界，新增人工暂停 0，移除人工审批 0，未决项 0。上述自动流程使用本次已明确的授权范围，没有替用户批准新市场、新安装、凭据输入或平台权限。Git/账号认证、Windows ACL、UAC 和宿主审核是外部机制，保留实际限制；来源不可达不伪报最新版，库存失败不当作空。没有新增第三方依赖、MCP、常驻后台服务或第二个本地市场，运行 Skill 的 allow_implicit_invocation=true 保持。

## AGENTS.md 同步复核

- 根 `AGENTS.md`：需修改，增加使用真实批次入口、共享成功检查及保留目标摘要和读回的开发规则，避免发布后仍按旧逐项流程运行。
- `docs/templates/AGENTS.md`：需修改，“全部更新”优先一次调用 update-all；其他范围、凭据、并发和备份规则保留。模板保持通用，不写私有账号、凭据或固定安装路径。本次源代码发布不触发本机应用。

## 验证与边界

隔离临时 HOME/CODEX_HOME 覆盖未变项不安装、变化项更新、缺桥、未知库存、部分失败、回执续接与 AGENTS.md 备份/并发检查；CLI 验证单次入口及部分完成退出码，桌面控件夹具验证按钮调用同一实现、忙时防重入及进度不误报完成。公共校验与调用次数通过测试断言，不以版本号代替内容摘要。使用真实已安装桥只读核对过官方原生列表的 path 字段及三份现有资源的实际摘要；没有调用反重力模型或额度接口。结果见 `VALIDATION.json` 的 release_0_4_0，完整回归日志留在私有工作区。

代码、协议夹具和只读原生检查不等于在生产客户端更新插件成功，也不证明每个运行中的 MCP 已加载新代码。本次不为测试修改真实安装/浏览器/登录配置、不启动业务采集或远端连接；实际部署后仍按批次结果报告登记、组件状态和新会话要求。

以下版本审查属于历史记录，0.4.0 的批处理入口与模板唯一源规则取代旧版逐项编排及本机独立合并建议。

# toolbox-manager 0.3.9  已安装插件的聊天绑定

针对 #51 复查 plugin.json、运行 Skill 和隐式选择配置、Manager.verify、原生登记与缓存核验、toolbox/lhomedesk.py 及 CLI 入口。保留 MANAGE-INSTALL-01 和 MANAGE-MIGRATION-01。按所有者要求修复已安装插件时，只有持有当前聊天的客户端可以在明确请求下刷新同一已启用版本。来源、版本、摘要、宿主身份、可用性或加载状态不明时不写入。查询默认只读。恢复不更改市场来源，不补装、启用、升级或卸载，不接入远程设备。原有登录、平台审批和未知写入不重发规则保留。新增、移除及未决的人工审批均为 0。

在独立临时 Git 市场和官方 app-server 复现旧聊天缺失服务。原连接按当前聊天与服务同时查验，刷新后 0.1.4 与 0.1.5 均可列出九个工具，health 调用及下一轮实际清单均通过。回执中断前后分别验证了不重发。测试使用回环固定回复，未接管其他客户端。根 AGENTS.md 已覆盖原生验收、安装边界和未知回执，分发 docs/templates/AGENTS.md 已规定按实际能力处理及本人批准连接，均无需为本次宿主适配修改。未应用本机全局指令。

# toolbox-manager 0.3.8：Windows 重定向目录校验

针对 Issue #41，实际检查 storage.inside、Manager 的默认 HOME 和 verify/update 路径。Windows 环境中根目录与重定向后子目录使用不同路径拼写，但 os.path.samefile 证实根目录与真实子路径的祖先目录为同一目录。保留相对路径、遍历、根目录本身以及目录外链接目标的拒绝；只有目标的真实祖先与根目录是同一个文件系统目录时，接受不同路径拼写。未更改 HOME 选择、数据迁移或原生登记流程。

审查 plugin.json、main.py、CLI、安装器入口、运行 Skill 及其隐式调用配置。现有安装授权、迁移、认证、抓包和浏览器引导断点保持原状，新增审批断点 0、未决项 0。仓库根 AGENTS.md 与分发 docs/templates/AGENTS.md 均无需修改，本次不改变功能触发条件、权限、依赖或协作规则。修复不自动应用本机全局指令。

验证记录：新增目录别名的身份匹配、缺失子路径和目录外目标回归，并保留原路径遍历检查；真实 Windows 环境中用候选代码以默认 HOME 执行 windows-cowork verify 和 plan/update，均成功，update 复用已核验安装且 changed=false。目录锁与 catalog 校验通过。整仓在原 Windows 用户上下文运行 832 项，其中 6 项在 Git 临时仓库初始化时返回 128、9 项环境跳过，其余通过；这 6 项在相同发现顺序的相关测试组中单独重跑全部通过，整轮错误保留，原因尚未确定。实际目录符号链接夹具因 Windows 权限 1314 未能创建，模拟目录外目标和现有 ZIP 链接检查通过。正式安装与新版本验证另行核验。

# toolbox-manager 0.3.7：未限定平台的全部更新

冻结版本整仓回归 796 项：787 通过、8 项环境跳过、1 项失败、零错误；运行代码及 manifest 摘要与冻结时一致。唯一失败是现有浏览器挂起页面关闭耗时 8.875 秒超过原 8 秒断言；相同代码与阈值不变，单独复验该原测试全部断言通过（含关闭与另一会话可用性），整个测试含夹具共 6.453 秒，不冒称是 close 耗时。原整仓失败保留，不写成整仓一次零失败；未定位根因或修改浏览器代码，Issue #38 保持打开，后续原整仓负载下继续跟踪。本次没有新增安装或全局应用副作用实现，原有真实 stdio、隔离原生登记、反重力来源及 AgentsManager 预览/备份/冲突/读回检查均通过。全量三类更新是对话 Skill 的明确范围与编排规则，未伪称增加批量 CLI、后台关键词监听或执行真实全量升级。

所有者明确要求“更新全部插件”也意味着“更新全部”，包括 Codex、反重力原生插件与 AGENTS.md；明确平台范围优先。本节替代历史版本中与该明确全量授权冲突的“任何更新都不应用 AGENTS”泛化说明，不影响普通更新、查询或其他用户的明确限制。实际复核 plugin.json、两份版本字段、main.py→CLI dispatch、Manager 原生库存/plan/update/verify、AntigravityManager 的桥接与来源守卫、AgentsManager preview/apply，以及运行 Skill 和引用。底层副作用代码不变，增加的是可自动调用 Skill 的完整对话编排；未增加不存在的批量 CLI 或后台升级器。

| ID | 最终处理及明确决定依据 |
|---|---|
| MANAGE-ALL-01 | 新增全量范围解释，用户本次两条明确要求覆盖“更新全部插件”与“更新全部”，未限定平台时处理三类；只读请求不升级为写入。 |
| MANAGE-AGENTS-APPLY-01 | 修改后保留：上述明确全量请求视为授权合并全局指令，保留实际差异审阅、预览绑定、备份、写前检查和读回；不重复询问、不整份覆盖用户偏好。普通更新和明确限定平台不自动应用。 |
| MANAGE-INSTALL-01 / MANAGE-MIGRATION-01 | 保留：仅更新已有且可管理的目标；全量不表示补装、源迁移、切号或数据清理。 |
| MANAGE-AGY-OPTIONAL-01 / MANAGE-AGY-WRITE-01 / MANAGE-AGY-AUTH-01 / MANAGE-AGY-CHECK-01 | 保留真实已安装启用桥、固定摘要、原生库存和稳定请求/未知读回；缺桥跳过，平台失败不冒称空库或完成。 |
| MANAGE-QUEUE-01 / MANAGE-RECOVERY-01 / MANAGE-LOGIN-01 / MANAGE-CAPTURE-01 / MANAGE-BROWSER-01 / MANAGE-BROWSER-VERIFY-01 | 保留锁、真实认证、静默启动、原生验证、人工抓包启停与浏览器接入等既有规则。 |

包内新增人工审批 0、未决项 0；全部范围与全局应用的处理依据是所有者本次明确决定。平台认证、UAC和宿主机制保持。Skill 继续允许自动调用。根 AGENTS.md 复核无需修改，既有开发与发布规范适用；分发 docs/templates/AGENTS.md 同批新增全部更新范围和合并授权说明。实际全局文件由本次独立明确授权通过管理器预览、备份和读回合并，不由包安装隐式覆盖。

验证范围：本次只改声明版本、运行 Skill、引用和说明，不改安装/服务/AGY/AGENTS 副作用函数；不执行一次真实全量更新，也不借测试改账号或业务插件。最终目录锁、准确归档、仓库检查与发布结果在本批补充。

# toolbox-manager 0.3.6 首装登录与现成本机交互入口

所有者要求修复 #35/#36，并明确所有账号型插件首次安装即登录、确实缺认证时后续兜底、有效身份复用。实际追踪 manifest/onboarding Skill、CLI/GUI、Manager.install/register/原生核验、四个账号插件和共用启动器。只有原生注册成功、实际已启用包及固定安装路径/完整摘要核验后，才在安装写锁外调用登录入口；prepare-only、列表、doctor、verify不偷偷弹窗。安装成功与登录未完成分别报告。当前四个本机账号包有直接入口；官方网页登录包按其实际安装 Skill 的既有认证入口完成，不发明密码协议。

| ID | 最终处理与依据 |
|---|---|
| MANAGE-LOGIN-01 | 按本次明确要求增加首装和登录按钮/CLI。先读有效状态，必要时才显示；用户在本机输入为必要信息，无新增总审批。 |
| MANAGE-LOGIN-DEPENDENCY-01 | 导入器自己的 Git 依赖不另开 PAT 窗，保留原共享凭据引用；显式安装发布器仍正常引导其账号。 |
| MANAGE-LOGIN-RECEIPT-01 | 真实窗口、账号可用与业务执行分别读回，UI回执不是账号证明；不永久复用已结束请求，新交互由当前活动窗口去重，未知不重放。 |
| MANAGE-LOGIN-IDENTITY-01 | 只执行已核验的实际原生账号包，拒绝目录重定向、修改摘要、未登记/未启用或旧版本无入口；桌面MCP未暴露可用同一已装控制器，不自动补装或改用前台。 |
| MANAGE-INSTALL-01 / MANAGE-MIGRATION-01 / MANAGE-CAPTURE-01 / MANAGE-BROWSER-01 / MANAGE-BROWSER-VERIFY-01 | 原目标安装、迁移、抓包、浏览器扩展及验证条件保留。 |
| MANAGE-QUEUE-01 / MANAGE-RECOVERY-01 / MANAGE-AGY-OPTIONAL-01 / MANAGE-AGY-WRITE-01 / MANAGE-AGY-AUTH-01 / MANAGE-AGY-CHECK-01 / MANAGE-AGENTS-APPLY-01 | 原锁、恢复、可选反重力及AGENTS显式应用条件保留；登录不扩展业务目标、账号或写权限。 |

新增包内人工审批0，删除0，未决0。平台登录、OAuth/SSO/MFA/UAC及宿主真实机制保留；既有业务写入或账号切换确认不被移除。运行Skill仍允许自动调用。根 AGENTS.md：本批需修改，已补统一认证入口与执行验证规范；docs/templates/AGENTS.md：本批需修改，已补首装/后续认证兜底和本机遮罩输入。模板应用到实际全局文件须走本次已授权的管理器合并/备份，不因市场更新默认覆盖。

定向测试覆盖真实原生身份和摘要门、未注册不启动、固定安全参数和UTF-8、超时未知不重放、错误/秘密过滤、旧入口不可用、依赖登录窗抑制及当前交互请求范围。四个候选GUI由已安装Windows CoWork后台现场验收，使用虚构认证；共用启动器原字节在隔离宿主通过真实控制器与映射/回执/释放链路。没有实际登录第三方账号、SSH设备或更新本机安装；原始Provider认证与客户端热加载未验收。本批完整回归、目录锁及发布结果另行记录。

# toolbox-manager 0.3.5 隔离浏览器首次扩展配置引导

所有者要求隔离浏览器首次安装时提示配置扩展、可以选择常用浏览器，扩展安装后自动接入。复核实际 `plugin.json` → `skills/manage-toolbox/SKILL.md` 和 operations 引用 → `main.py` → `toolbox/cli.py`、`gui.py`、`manager.py`。管理器仅在 install/update/register 的原生登记流程结束后和 verify 时检查隔离浏览器组件。实际原生身份、启用状态、指定 Git 来源、版本、缓存路径及完整摘要全部匹配，且拒绝目录链接或联接后，才在安装锁外用无窗口进程运行固定只读命令 `main.py --json onboarding-status`。旧版、异常、未配置或配置不完整时返回相应状态，CLI 返回部分完成。精确匹配的既有安装复用后重新读取状态，prepare-only、plan、list、doctor 不执行组件代码。

原生扩展连接、实际导入验证、管理器登记及本会话工具加载分别报告。按最终需求，用户在对话中选择一个或多个浏览器；回执提供已核验组件的准备命令、持久扩展目录和安装说明，不再提供专用设置窗口。管理器现有页面可展示这些状态和位置，不另开配置界面。组件接入后由首装 Skill 主动调用逐来源导入验证，管理器自身的 status/verify 只读。连接完成而导入尚未验证、为空、部分成功或失败时，整体仍返回部分完成（CLI code 3）。已有源码备份、市场源码和未核验缓存不能作为组件执行来源。

| ID | 最终处理及依据 |
|---|---|
| MANAGE-BROWSER-01 | 新增所有者本次明确要求的首次配置引导。选择所需浏览器是业务输入；已授权的兼容浏览器准备无新增总审批，浏览器本身的扩展安装和权限机制按真实流程处理。所选来源后续自动接入，已有配对保留。 |
| MANAGE-BROWSER-VERIFY-01 | 按所有者补充要求，对话首装在扩展接入后自动逐个来源验证 Cookie 实际导入；来源分别报告、失败不阻断其他来源、空及待接入状态单列。管理器只读回已验证的组件回执，不在状态探测时偷偷开浏览器或执行验证，无新增人工审批。 |
| MANAGE-INSTALL-01 / MANAGE-MIGRATION-01 / MANAGE-CAPTURE-01 | 原目标安装、迁移及抓包准备规则保留；隔离浏览器增加与实际组件就绪独立的读回。 |
| MANAGE-QUEUE-01 / MANAGE-RECOVERY-01 | 保留锁、单次安装、重复请求复用与失败读回；新组件探测在写锁释放后执行。 |
| MANAGE-AGY-OPTIONAL-01 / MANAGE-AGY-WRITE-01 / MANAGE-AGY-AUTH-01 / MANAGE-AGY-CHECK-01 / MANAGE-AGENTS-APPLY-01 | 原其他管理功能及其授权规则保留。 |

新增、删除的人工审批断点均为零，待决断点零，运行 Skill 继续允许自动选择。

| AGENTS.md 审查路径 | 结论 | 同批同步及复核 |
|---|---|---|
| 仓库根 `AGENTS.md` | 无修改影响 | 原有原生登记、缓存、只读验证、静默启动及独立安装要求已经涵盖此适配流程。 |
| `docs/templates/AGENTS.md` | 需修改 | 同批隔离浏览器来源选择条目已说明首次常用浏览器选择、扩展自动接入、保留配对与准确的未完成状态。管理器通用职责仍是安装、更新、回读和配置引导。 |

管理器新增的 10 项隔离测试全部通过，覆盖真实夹具子进程固定参数及锁外运行、Windows 静默标志、源路径冒充、实际缓存目录联接、启用和来源核验、摘要篡改拒绝、重复注册、旧版支持边界、超时及错误状态、浏览器选择展示、独立导入验证状态和 CLI 部分完成回执。最终全库 529 项：523 通过、6 条件跳过，零失败及错误。上述管理器测试使用临时 HOME 及合成原生 CLI，未写生产注册表或配置生产浏览器；真实组件与最终 Chrome 逐来源验收由隔离浏览器发行记录单独说明，不冒充当前客户端已加载新版。

另将本批隔离浏览器候选源码复制到独立临时原生缓存，使用合成登记记录和实际组件命令完成接口检查。只读检测返回 `selection_required`、Chrome 和 Edge 可选，浏览器插件 HOME 未创建。此项未执行真实原生登记。

# toolbox-manager 0.3.4：自动子进程静默启动

重新追踪 manifest、运行 Skill 及引用、main.py → CLI/GUI → Manager._codex/_git、AntigravityManager.git/Bridge.call、services.start 和依赖探测。Windows 非交互 Codex CLI、市场 Git、反重力资源 Git 均显式使用 `CREATE_NO_WINDOW`；原反重力 worker、依赖探测及后台服务已有等效保护。参数、标准输入输出、环境、超时、退出码及原错误处理保留。正常启动参数只适用于直接创建的进程，第三方程序内部再启动窗口的行为需另行验证。

| ID | 最终处理及依据 |
|---|---|
| MANAGE-MIGRATION-01 / MANAGE-INSTALL-01 / MANAGE-CAPTURE-01 | 原来源迁移、明确的目标安装、依赖探测与外部授权边界保留。 |
| MANAGE-QUEUE-01 / MANAGE-RECOVERY-01 | 原锁、超时、回执及恢复路径保留，不引入重复操作。 |
| MANAGE-AGY-OPTIONAL-01 / MANAGE-AGY-WRITE-01 / MANAGE-AGY-AUTH-01 / MANAGE-AGY-CHECK-01 | 原可选桥接、目标授权、交互登录和实际原生验证边界保留。 |
| MANAGE-AGENTS-APPLY-01 | 原明确应用目标、预览摘要、备份、写前检查和读回保留。 |

依据所有者当前工具静默启动与前台保护要求，本次修复自动 CLI 子进程启动方式，无新增、删除或修改人工审批断点，待决 0；运行 Skill 保持 `allow_implicit_invocation: true`。Windows UAC、安全桌面、宿主执行审批及认证仍为独立机制。

| AGENTS.md 审查路径 | 结论 | 同批同步及复核 |
|---|---|---|
| 仓库根 `AGENTS.md` | 需修改 | 同批同步开发与验证的静默启动原则，约束 Windows 自动子进程和必要交互入口。 |
| `docs/templates/AGENTS.md` | 需修改 | 同批同步“工具静默启动与前台保护”，覆盖非交互无窗口启动、后台窗口及实际用户/系统交互。 |

新增 `tests/test_core_silent_launch.py` 的六项隔离验证全部通过，覆盖 Codex CLI、市场 Git、反重力 Git、发布器 Git 及导入器 Git/桥接调用的参数、环境、输出捕获、超时和 Windows 创建标志。其中真实 Windows Python 桥接子进程确认没有附属控制台，JSON stdin/stdout 正常。没有调用生产 CLI、网络或服务安装，未做真实 GUI 或完整第三方进程树的前台验收。

# toolbox-manager 0.3.3：独立插件与全局 AGENTS.md 管理

本次为仓库原创自维护升级。重新追踪 manifest、实际运行 Skill 和引用、main.py → CLI/GUI → Manager、AntigravityManager、AgentsManager、storage，确认三项管理职责与实际入口对应。GUI 使用同一后台工作队列和原有可选 root_factory，分为 Codex插件、可选反重力插件、AGENTS.md 页。新增标准库 AGENTS 模块，不引入外部依赖、MCP、服务或自动启动动作。

| ID | 最终处理及依据 |
|---|---|
| MANAGE-MIGRATION-01 / MANAGE-INSTALL-01 / MANAGE-CAPTURE-01 | 保留已明确授权的目标安装、旧市场迁移、依赖准备及既有外部机制。 |
| MANAGE-QUEUE-01 / MANAGE-RECOVERY-01 | 保留原插件管理的写锁、后台队列、幂等及读回处理；AGENTS 应用独立锁、备份、稳定预览摘要和读回。 |
| MANAGE-AGY-OPTIONAL-01 / MANAGE-AGY-WRITE-01 / MANAGE-AGY-AUTH-01 / MANAGE-AGY-CHECK-01 | 保留所有者明确决定的可选桥接入口、目标操作授权、官方登录及原生校验。已装并启用且缓存核对通过时构建独立反重力页；缺席时正常隐藏，同名 Codex bridge 插件仍可查询。 |
| MANAGE-AGENTS-APPLY-01 | 新增用户明确要求的 AGENTS.md 管理操作：状态/差异只读；明确合并或整份替换时，预览 ID 绑定来源、当前本机与拟写内容，写前复核旧文件、保留备份并读回。已授权的具体更改无需额外业务确认。模板来源、操作模式及摘要均为输入与技术条件，不能作为用户授权。 |

新增包内人工审批断点 0，删除 0，未决 0。原自动选择、登录及宿主权限边界继续适用。

| AGENTS.md 审查路径 | 结论 | 实际更新及复核 |
|---|---|---|
| 仓库根 `AGENTS.md` | 需修改 | 本批明确要求每次插件与配套组件修改都复核两份规则，开发规则已同步记录。 |
| `docs/templates/AGENTS.md` | 需修改 | 工具库管理器的能力及使用时机涉及 Codex、可选反重力、AGENTS.md 三项入口，已同步插件表，模板继续通用。 |

验证覆盖隔离 CODEX_HOME、完整字节摘要、初建与合并、备份、源/目标/备份目录链接拒绝、外部手改、写失败、重复申请、独立包 JSON CLI，以及有无 bridge 的控件构造和原 root_factory 兼容。17 项 AGENTS 专项及 3 项 GUI 控件构造通过。当前用户真实全局指令、原生插件安装与服务均未通过这些测试修改。模拟测试和写前复核不能保证任意非合作外部编辑器与最后一步原子替换之间不存在竞争；正常手改在写前复查时拒绝，已备份的字节可恢复。

真实 shared 桌面补充验收：使用修复后的生产合作宿主，无桥两页、有合成已核验桥三页，实际图像已查看；连续截图后回调和操作正常。两场均对临时 AGENTS.md 完成编辑、显式应用、原字节备份读回及正常退出，不改真实用户规则。365 次采样未观测前台、光标、输入或桌面变化。该验收不代表调用了反重力原生插件管理或验证当前 Codex 会话加载，相关状态另行核对。

# toolbox-manager 0.3.2：安装许可与必要权限授权说明

重新核对运行 Skill 与 operations 引用、`main.py` → `toolbox/cli.py`、`manager.py` 的安装、登记、固定依赖状态探测和准备窗口参数；本次只改文档和版本标识，无新安装器逻辑。

| ID | 最终处理及明确依据 |
|---|---|
| MANAGE-INSTALL-01 | 所有者当前用户 AGENTS.md 的安装许可与必要权限条款明确授权指定安装、更新、修复中的标准软件许可/EULA 代接受、必要依赖和驱动安装、权限申请无需重复业务确认。Skill 已说明如何依据此类实际用户授权继续；查询、计划或 prepare-only 仍不扩大为安装。 |
| MANAGE-CAPTURE-01 | 通过已验证的 network-capture 准备入口继续处理官方许可和依赖，管理器本身仍只读探测；采集用户本人启停、WinPcap 保护、重启处理沿用现有决定。Windows UAC、安全桌面、宿主强制审核仍根据现实回执处理。 |
| MANAGE-MIGRATION-01 / MANAGE-AGY-WRITE-01 | 原明确迁移目标、明确管理操作的决定保留。标准软件许可授权限于已指定安装目标及必要的软件依赖。 |

新增或删除管理器人工审批断点 0，待决 0。自动选择策略保留，既有登记、安装及恢复路径不变。未因澄清授权执行新的真实安装或将模拟测试当作生产组件验收。

# toolbox-manager 0.3.1：抓包准备状态适配（Issue #21）

所有者要求修复抓包插件依赖纳入安装流程的问题，原生登记验证与依赖就绪独立报告。重新检查 `plugin.json` → `skills/manage-toolbox/SKILL.md` 及 operations 说明 → `main.py` → `toolbox/cli.py`、`gui.py`、`manager.py`、`storage.py`。只针对 network-capture 增加固定的 `--dependency-status` 只读适配，必须在真实原生清单正向确认启用/版本/来源/身份、实际缓存路径和完整摘要后执行；原生安装回执路径也须对应实际缓存。拒绝重定向的缓存目录，不执行市场源码、备份路径或任意 manifest 命令。探测在全局变更锁释放后完成，输出独立组件状态和准备窗口参数；管理器不自动启动 UI、安装依赖、启动捕获或修改驱动。原生登记成功且组件准备待处理/未知时返回部分完成。`verify`只读重新核对，prepare-only、plan、doctor、list均不运行组件。通过已验证的 native 插件准备流程处理官方安装许可、UAC、既有 WinPcap 和重启选择。

| ID | 最终决定与依据 |
|---|---|
| MANAGE-MIGRATION-01 | 保留现有来源/旧市场迁移单独授权的约定；不自动迁移。 |
| MANAGE-INSTALL-01 | 保留明确目标的安装/更新授权，登记、准备、实际客户端加载和抓包就绪分别核验。抓包只读探测自动执行，依赖准备调用插件既定机制。 |
| MANAGE-QUEUE-01 / MANAGE-RECOVERY-01 | 原持锁、回执及恢复规则保留；新增只读探测在变更锁外，不重试写安装器。 |
| MANAGE-AGY-OPTIONAL-01 / MANAGE-AGY-WRITE-01 / MANAGE-AGY-AUTH-01 / MANAGE-AGY-CHECK-01 | 0.3.0 的反重力可选管理及登录、写入授权和自动校验规则继续适用。 |
| MANAGE-CAPTURE-01 | 本次仅接入专用只读依赖就绪状态，既有明确安装授权涵盖准备引导；真实安装由抓包插件的准备入口完成，外部许可/UAC和手动捕获规则仍由其既有约定控制。 |

新增或删除管理器人工审批断点均为零，待决 ID 为空。自动选择仍开启。验证使用隔离 HOME、合成原生 CLI、真实进程命令与全局锁，检查原生来源/缓存拒绝、依赖与接口检测待处理、超时/异常、重复 register/verify、prepare-only/查询无副作用；不安装或修改当前用户的生产插件。真实驱动和包的可用状态由 network-capture 自身及 Issue 验收分别确认。Issue #13 的配套 GUI 入口增加可选 `root_factory`，调用方主动注入窗口根构造器时使用它；默认仍使用 `tk.Tk`，不自动打开或依赖其他插件。这一兼容入口未新增任何授权或交互要求。

# 0.3.0 验证补充

20项新增专项测试通过：可选入口、bridge自身的Codex可见性、准备与安装区分、原生清单为空/不可用、版本/启用状态、仓库外已装项、内容锁、原生strict校验、请求幂等/丢响应只读核对，以及公网/内网源对应同一Gogs仓库。当前Windows账号只读实测读到3个0.1.1原生包，全部启用；Gogs资源源读取到提交8ba44772c6f13e90deaea3318bdf158955a1d9ac；未安装、卸载或启停生产包，也未更新本机管理器缓存。

GUI条件使用不创建窗口的控件构造测试验证。两次真实Tk夹具后台启动都触发前台变化，控制器返回unknown，测试已停止后续写入，夹具自行退出；未完成无抢焦点截图验收。该兼容性记录在[Issue 13](https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox/issues/13)，没有通过静默private切换或抢回焦点掩盖问题。全库结果及真实验证边界见VALIDATION.json。本次仍未新增人工审批断点。

# 0.3.0 可选反重力管理最终审查

本次所有者要求工具库管理器管理其反重力资源仓库并读取原生已装插件；进一步明确：未安装antigravity-bridge时隐藏相关反重力原生包及安装功能，但bridge本身仍是Codex插件，继续正常展示和安装。保留Codex默认行为，不把可选组件加入强制依赖，不更新本机安装或配置。

实际入口追踪：main.py→toolbox/cli.py动态参数/平台分派；gui.py本地检测后才创建反重力控件；antigravity.py原生缓存/启用状态检测、独立资源索引、快照、source staging、持久操作和readback；antigravity_worker.py只开放health/list/validate/install/uninstall/enable/disable，调用内容校验过的已装bridge Engine/Runner，使用其既有CLI/登录与超时处理。无新增第三方库、MCP、hook或服务；全部Skill保持implicit invocation=true。不会执行资源库main.py或Skill正文来完成目录校验。

| ID | 本次处理与授权依据 |
|---|---|
| MANAGE-MIGRATION-01 | 原Codex旧市场迁移仍需单独授权，条件不变；本次不迁移 |
| MANAGE-AGY-OPTIONAL-01 | 明确要求可选及bridge仍可展示；只读本机启用信息+实际缓存，源码/已准备副本不算安装；缺失正常隐藏、不询问安装 |
| MANAGE-AGY-WRITE-01 | 沿用bridge既定规则：用户明确包及安装/更新/卸载/启停后直接执行；不重复总确认；只读请求不扩为写入 |
| MANAGE-AGY-AUTH-01 | 复用官方当前登录，认证、OS/宿主机制保留；本次不启动登录，不传Gogs密码给AGY |
| MANAGE-AGY-CHECK-01 | 索引hash、原生strict校验、稳定request_id及unknown只读读回均为技术检查，不是人工审批；不提供绕过选项 |

本次新增/删除人工审批0，待决0；既有Codex迁移边界保留，无新重复批准点。资源仓库选择是必要输入/明确设置，不改变原生官方市场或客户端来源。测试用临时HOME与合成bridge接口验证写操作，真实当前账号只读查询、资源校验与远端读取；没有为了验收安装/卸载/启停生产插件。实际原生安装状态不等于当前AGY会话加载。范围是两种管理界面的功能，不替反重力插件内容做新的导入审查。旧报告保留如下。

# toolbox-manager 0.2.7：打开问题修复复核

Issue #12：长持锁下并发请求不再受旧10秒窗口影响；减少写锁内只读工作并保留120秒截止。

所有者本次明确要求修复全部打开 Issue，实测修复后关闭；既有自动反馈、凭据复用、Gogs-only main 规则适用。逐项重新追踪修改入口、对应 Skill、MCP/CLI、状态与实际传输。

| ID | 最终处理与触发条件 |
|---|---|
| MANAGE-MIGRATION-01 | 旧市场/来源冲突仍为 pending，仅明确迁移请求才处理，不自动卸载/切源 |
| MANAGE-INSTALL-01 | 安装/更新只按明确目标；准备、原生注册与当前工具加载分别核验 |
| MANAGE-QUEUE-01 | 全库只读校验移出写锁，选中内容落盘仍复检；最长120秒排队后重读回执，不增加人工暂停 |
| MANAGE-RECOVERY-01 | 稳定回执、事务恢复、保留旧产物及不盲目重试规则保留 |

新增人工审批0，删除人工审批0，未决项0。上述保留/技术调整均依据现有所有者决定和本次修复目标，不推断未来审批移除。所有运行 Skill 继续 allow_implicit_invocation=true。本次无新第三方依赖、常驻服务、全局权限或本机安装/缓存更改；发布只到既有 Gogs main。原完整审查和来源保留如下，当前变更与真实/夹具验收见 docs/open-issues-20261217.md。

# toolbox-manager 0.2.6：仓库所有者地址修正

所有者已将项目转入个人账号zhang-yj，本版本将本包仓库/市场/Issue的可执行地址改为该账号名下；不创建仓库、不改认证权限或既定人工断点、不安装本机。固定第三方来源与原始证据保留，历史加密标识仅用于读取原凭据，不能成为网络目标。所有运行Skill的主动选择策略与既定确认条件保持。

ADDR-OWNER-01：地址变更由本次明确迁移要求授权；最终没有新增/删除人工审批。入口仍为既有Skill/MCP/脚本，仅Git发布器与导入器增加同账号旧凭据的只读兼容。版本与内容摘要同步更新；迁移验证见仓库docs/owner-migration.md。

# toolbox-manager 0.2.5 最终包审查

## 0.2.5 定向安装超时与缓存连带失败修复

复核最终 plugin.json → Skill / references，以及 main.py → cli.py → Manager._register/_codex/_git/_refresh_market_source/_verified_native_install → Git 源码与原生 plugin add。未限定市场的 plugin list 会触发无关远端目录请求；marketplace upgrade 还会刷新同市场已安装缓存，其他缓存备份失败会阻断当前安装。这些是注册编排缺陷，不能推断相关 MCP 业务失效。

最终改为限定目标与旧市场查询；通过 CLI 读回并核对既有 Git 来源和根目录，仅 fetch main、快进更新干净的市场源码及其原生 revision 元数据。保留来源/分支/本地修改/历史分歧自动拒绝、原生元数据字段、已发布摘要/依赖核对、精确缓存复用和单次安装后读回。不运行 marketplace upgrade，不 reset/force，不删缓存或改权限，不创建第二个市场，不编辑已安装插件文件。Git safe.directory 仅对当前命令的确切根目录生效，没有全局信任变更。超时转换为明确错误，仍不自动重复写入。

最终完整人工断点只有原 MANAGE-MIGRATION-01，触发条件与既有明确决定不变。源码本地改动、origin/ref 漂移、分歧或并发元数据变化属于自动完整性拒绝，不新增“人确认后继续”的分支。新增/修改/删除人工审批均为零，待决项为零，自动选择 true 保持。用户本次明确要求修复安装问题，故发布后仅更新本机管理器；学习通只做 Issue/架构分析，不借此更新、切号、提交或关闭 Issue。

已实测源码版连续两次注册既有插件，每次约 1.9 秒，均为 reused_verified_installation；全部原有插件缓存摘要、版本及开关前后相同。原生 Git 源更新另用真实本地 Git 覆盖快进、重复、保留元数据、脏目录拒绝、分歧拒绝和来源/ref 拒绝；不把模拟 CLI 当成原生客户端验收。最终完整回归和本机更新验收见 docs/validation.md。

以下为历史版本审查，不代表本次仍使用其全市场刷新步骤。

## 0.2.4 重复安装幂等修复

本次复核最终 plugin.json → manage-toolbox/SKILL.md → references/operations.md，以及 main.py → toolbox/cli.py → Manager.install/register/_register/_verified_native_install → storage.tree_digest/atomic_json。原生同名正确来源市场直接复用注册并刷新，不重复 add 市场；刷新后仍验证已发布插件与依赖等于审阅包，然后重新读取原生身份、安装/启用状态、版本与来源，校验实际 Codex 缓存完整摘要。只有全部相同才复用并同步本地登记；不能用列表 source.path 指向的市场源码代替安装缓存。缓存定位按官方 PluginStore 的 CODEX_HOME（缺省 ~/.codex）/plugins/cache/市场/插件/版本布局，未采用用户固定路径。

单次 plugin add 失败或超时后只读核验一次；实际状态完整匹配才报告已核验复用，否则保留 pending，不自动重试安装、不删除缓存、不改变权限。服务文件、来源/旧市场冲突边界、实际客户端加载判断保持不变。更新只涉及既有官方 CLI 和标准库，无新依赖、MCP、hooks 或额外服务。

最终完整断点仍只有下表 MANAGE-MIGRATION-01，属于既有边界保留；依据为所有者持续要求从指定 Git 市场安装、迁移须单独授权且发布不改本机安装/配置。该项触发条件与决定适用范围不变。本次新增、修改、删除人工审批断点均为零，待决 ID 为零。自动选择 true 保持。执行权限、Git 认证、OS 文件锁仍是外部机制，不能声称被消除。故障记录属于本地草稿，不因代码修复擅自提交或关闭远端 Issue。隔离测试和验证范围见 docs/validation.md。

## 0.2.3 功能简介

所有者补充要求每次列出插件时简介其功能。复核 list/plan → Catalog.listing，以及 manage-toolbox 最终正文：输出 display_name、summary，优先读取 ChatGPT manifest displayName / shortDescription；缺少简介时回退目录 description，原始 description 保留。Skill 明确每行展示名称、版本和一句功能概述，ID 单列，不能仅输出英文 ID/版本。新增简介搜索和回退测试。新增或删除人工审批断点均无；原 MANAGE-MIGRATION-01 边界不变，待决项为零。

## 0.2.2 显示名称修复

所有者要求市场查询使用 ChatGPT 插件展示名称。已复核最终入口 main.py → toolbox/cli.py → Manager.list / Catalog.plan → Catalog.listing，以及 manage-toolbox 的正文和 references/operations.md。listing 优先读取 portable plugin.json 的 extensions.com.openai.interface.displayName，其次兼容清单同字段，最后回退 catalog.title / id。输出 display_name 及兼容 title；ID、版本、安装来源和状态不变，读取不修改 manifest/catalog。查询匹配名称和英文 ID。Skill 明确以展示名称为主，当前市场查询先 refresh，失败时说明缓存状态。自动选择策略保持 true。

这次仅增加读取和展示，无新包内人工断点；下面 MANAGE-MIGRATION-01 原有迁移边界保留，适用的所有者决定和触发条件均未变化。最终待决项为零，不修改本机安装或配置。新增名称优先级、中文搜索、ID 搜索、兼容清单和回退测试；最终运行结果记录在 docs/validation.md。

以下为继承的自建来源实现与断点审查：

本仓库原创，MIT；基于 0.2.0，适配自建 Git 来源。运行入口为 plugin.json → skills/manage-toolbox/SKILL.md → references/operations.md，以及 main.py → toolbox/cli.py → manager.py。复核 catalog.py 的来源解析、manager.py 的准备/原生注册/refresh/回滚路径；gui.py、storage.py、services.py、release.py 沿用既有实现并由隔离回归测试覆盖。没有本插件自带 MCP、hooks 或远端闭源运行依赖。官方 Codex CLI、Git 和 OS 的实现不是本包代码，原生服务加载不由静态审查证明。

manage-toolbox 的 agents/openai.yaml 明确设置 allow_implicit_invocation: true；此前未写策略，默认允许自动选择，本次只显式声明，不改变调用权限。

## 最终完整断点表

| ID | 来源/变化 | 最终位置/证据 | 条件及效果 | 所有者决定与适用范围 | 最终状态 |
|---|---|---|---|---|---|
| MANAGE-MIGRATION-01 | 既有边界保留，增加同名不同来源的自动检测 | skills/manage-toolbox/SKILL.md 的 Discover 第 3 步、末段；toolbox/manager.py 的 _register | 旧市场安装或同名市场来源冲突时返回 pending；只有用户另行请求迁移，才在其他任务中处理客户端迁移。不会停在交互输入，也不自动卸载或切源 | 所有者既有要求直接从既定 Git 市场安装；本次指定部署自建来源，持续限定不改本机安装/配置。因此保留该迁移边界；本次不执行迁移 | 保留；来源冲突回归测试证明 add/upgrade/install 前停止 |

新增包内人工确认断点：无；删除断点：无；最终保留迁移边界 1 类，待决 ID：无。来源 URL/摘要/版本/服务身份校验均自动运行，不增加所有者的总审批。必要业务选择、目录、凭据是输入；Codex 执行审批、Git 写入认证和 OS 权限为外部机制，未被取消。

## 改动与验证

- 可选 catalog.marketplace_source 限定 HTTP(S)/SSH Git URL，不允许内嵌密码等参数；缺省兼容旧 GitHub 来源。
- 准备记录持久化来源；来源单独变化也更新记录，复用相同插件文件。register 无源码 checkout 时使用已记录来源。
- refresh 获取配置来源而非不确定的 origin，返回审阅用不可变快照；同名来源冲突在任何市场变更前自动拒绝。
- 已向所有者报告最终断点：原迁移边界保留，无新增人工审批；Find Skills 保持 0.1.1 与其单一候选选择断点。
- 验证使用隔离 HOME；来源保留、冲突、旧记录兼容、版本漂移、重复操作、恢复和真实服务/MCP 通路由仓库测试检查。原生安装集成默认跳过，本次不安装插件；自建源目录读取另做隔离客户端验证，实际结果见 docs/validation.md。

本次仅发布源文件和市场更新，不改用户本机插件/配置。所有表项都有适用决定；无待决项，可依照既有部署和发布请求继续。

自动 Git 刷新同时使用每进程 `GCM_INTERACTIVE=0` 和单次 `credential.interactive=false`，避免仅禁用终端提示后凭据助手仍打开 GUI；不修改用户全局 Git 配置、不删除登录。依据 [GCM 环境文档](https://github.com/git-ecosystem/git-credential-manager/blob/main/docs/environment.md) 与 [Git 配置文档](https://git-scm.com/docs/git-config)。

## 0.3.10 多聊天审查

查询版本、计划与状态可并行。同一工具库目录的变更锁超时返回 state=waiting，按 retry_after_ms 继续等待，读回 status、verify、原 request_id 的 operation-status 或 agents diff 后，仅续接尚未生效的步骤。未知注册或安装先核对宿主实际状态，禁止盲重装。发现故障先核对实际加载包、已登记/已安装版本与主源最新 main 中的版本和内容摘要。用独立的只读快照执行 list、plan、verify，旧版已有修复时按既有更新授权恢复并复验。最新版仍失败时走 plugin-importer 的隔离修复流程。

已检查运行入口、锁的获取与释放、Skill、manifest 和原验证记录。依照所有者本轮明确的并行与等待要求保留已有授权和人工断点，未增加人工确认。仓库根 AGENTS.md 的发布开发规则继续适用，分发模板 docs/templates/AGENTS.md 已同步多聊天续接与独立修复职责。
