# isolated-browser 0.1.9 Issue #28 同步超时诊断与分区 Cookie 复核

所有者反馈 0.1.8 安装后仍发生 Chrome 登录来源同步超时，要求查明原因并实际复验。本次以已发行 0.1.8（`9501a03ab7accd5bd01b225a6bbf73e6678adacf`）为基线，将插件提升至 0.1.9。来源扩展仍为 0.1.3，原扩展脚本、manifest 及权限、Native Messaging 协议、快照协议、MIT 许可、Playwright-core 1.66.0 原包、Windows/.NET Framework、Node 和 DPAPI 依赖沿用。修改本插件接收校验、只读诊断、管理器已支持的返回字段及文档，未新增配套服务或外部分发依赖。

## 实际问题与复验范围

实际 Chrome 浏览器和 0.1.8 接收端处于运行状态，但请求新认证快照在约 40.36 秒后超时，来源旧 revision 109 未增长。浏览器的唯一标准配置仍登记从 0.1.7 版本缓存加载固定 ID 的 unpacked 扩展，目录已被升级清理；原插件已准备好持久目录。仅检查准备状态不足以确认浏览器实际使用的扩展目录。所有者随后在原配置通过扩展管理页加载持久目录，未卸载、清空存储或重新配对。只读登记核验显示路径已改为持久目录，manifest 0.1.3 与扩展摘要匹配，来源 ID 相同。自动同步 revision 从 109 增长到 114，之后两次实际 CLI 同步约用 27.22 秒及 17.33 秒，分别从 revision 120 增长到 121、122 增长到 123，跨过原扩展 30 秒同步周期。同步恢复的证据来自原 Chrome 配置与 0.1.8 接收端。

恢复同步后，两次认证快照均收到 582 条 Cookie、有效 581 条。另有一条分区键被计为 `unsupported_partition_key`，通过原 0.1.8 认证快照确认，字段为字符串 `topLevelSite` 与布尔值 `hasCrossSiteAncestor`，站点是规范的 `chrome-extension://` 加 32 位扩展 ID（`[a-p]{32}`）。它属于已接收快照的分区键兼容性问题，先前同步超时发生在收到新快照之前。本版增加严格的原始字符串全匹配，拒绝非规范 ID、路径（含尾斜杠）、端口、用户信息、查询、片段、空白及控制字符。该校验只用于原已授权来源的 Cookie 分区元数据，原 HTTP(S) 和 0.1.8 `chrome://` 规则及既有 worker 传递、精确标识和读回机制沿用。公开证据仅保留聚合计数、结构和必要时序。

| 入口 | 最终检查覆盖及证据 |
|---|---|
| `plugin.json` / `mcp.json` / 两份运行 Skill、调用策略 | 继续使用原 `main.py --stdio` 和对话式引导。两份 Skill 的 `agents/openai.yaml` 均允许隐式选择，保留原字段并补充持久目录、登记诊断和新快照实测说明。 |
| `browserkit/chrome_load.py:22,55,68,90,109` | 仅在匹配市场安装入口、当前 Windows 用户、已选 Chrome 且标准配置唯一无歧义时，只读检查标准 `Default` 或 `Profile N` 的固定扩展 ID 登记。每文件 8 MiB，拒绝重复键、冲突及不合法路径、链接等，排除非本地及任意自定义路径。只检查登记与已核验持久目录或插件版本缓存的相对关系及存在性，无法核实时返回 `unknown`。返回结构不含实际登记路径、偏好文件内容或 Cookie 值。 |
| `browserkit/native.py:364,380`、`main.py:98,165` | `auth_sources.extension_load.chrome` 返回安全摘要，`onboarding.detected_browsers[].extension_load` 随当前选定 Chrome 行进入管理器原有接口。保留四种接入枚举。旧缓存缺失且单一 Chrome 来源长时间等待刷新时提示恢复，近期已同步的其他实际来源仍可正常刷新。静态登记的 `source_binding_verified=false` 表示未确定配置与来源 UUID 对应关系。 |
| `browserkit/auth.py` 的 `Sources.metadata`、`Sources.refresh`、`valid_partition_key` 和 `accept_snapshot`、`browserkit/native_verify.py:166,203`、`browserkit/runtime.py:198` | 新增最近成功与等待年龄。保留正常 40 秒刷新及新 revision、请求时间校验，实际超时且旧缓存缺失时附安全诊断标记，最后重新读回来源以识别迟到的新快照；验证保留原错误代码及固定诊断字段。扩展站点分区键形态经严格字符串匹配接收，认证、来源绑定、容器、原加密及旧快照保留机制沿用。 |
| `extension/background.js:91,104,138`、`extension/manifest.json`、`native-launcher.cs`、`worker.cjs:51,54,134,143` | 原官方 Cookie API、固定扩展 ID、注册与连接、快照 AES-GCM/HMAC 加密及 30 秒自动同步沿用。独立上下文使用现有 worker 按名称、域、路径、分区站点及祖先跨站标记识别和读回记录。 |

上游依赖审查范围沿用。其他浏览器暂无同类标准配置登记诊断，Firefox 签名、实际 Firefox 和现代 360 原生接入仍未验收。#25 真实应用入队及送达、任意网站的站点登录不属于本次验收。

## 最终断点及决定

| ID | 最终处理、位置与触发条件 | 决定依据与范围 |
|---|---|---|
| IB-SOURCE-01 | 修改后保留明确选定登录来源的范围。`manage-browser-auth`、`chrome_load.py`、`native.py:364,380` 与 `Sources.refresh` 增加选定 Chrome 的只读目录诊断；已删除的逐次手动授权继续删除。 | 既有首次选择为配置输入、已授权来源免逐次批准、原配置隔离和本次查明同步超时的明确要求。 |
| IB-ACCOUNT-01 | 修改后保留账号及容器边界。标准 Chrome 配置的静态登记只按当前用户的固定扩展 ID 检查，未建立其与来源 UUID 的确定绑定。`auth.py` 的扩展站点分区键校验沿用原授权数据范围；读取、配对及加密保存依据原容器与账号。 | 既有账号、权限及凭据保护决定，本次要求查明已选来源的真实故障。 |
| IB-EXT-01 / IB-NATIVE-01 | 修改后保留平台加载、扩展权限、签名、网站认证和选定浏览器原生登记。`native.py` 原准备入口、`chrome_load.py` 及两份 Skill 补充实际登记路径核对；0.1.3 扩展已正确登记时继续使用。 | 既有共同扩展、持久目录、平台边界和选定浏览器接入决定。本次已经由所有者通过原配置的浏览器手势完成纠正。 |
| IB-PAIR-01 / IB-PAUSE-01 | 手配 JSON、端口和密钥的旧断点继续删除；原自动配对及显式启停、暂停状态沿用。`extension/background.js`、`native.py`、`auth.py` 对同一扩展实例保留来源。 | 既有扩展装好即用、来源启停及凭据保护的明确决定，本次验证继续使用同一来源。 |
| IB-ENTRY-01 / IB-VERIFY-01 | 修改后保留对话引导、静默诊断、已核验入口及逐来源限时实际导入。`main.py:98,165`、`native_verify.py:166,203`、`runtime.py:198` 补充安全诊断并保留历史回执与新鲜同步的区分。 | 既有真实入口、静默工具启动、逐来源核实和新认证快照决定。本次要求完成原问题真实复验。 |
| IB-CONTEXT-01 / IB-WRITE-01 / IB-BOUNDS-01 | 保留独立上下文、稳定票据与请求、明确任务内写操作授权及容量截止。`runtime.py`、`worker.cjs`、`main.py` 和 `browse-isolated` 原会话与上传入口沿用，新增静态读取有文件大小和路径界限。 | 既有多会话独立、明确任务授权、隐私保护、未知结果先读回及有限读写决定。 |
| IB-DOWNLOAD-01 / IB-TRACE-01 / IB-MEDIA-01 | 保留授权资源、脱敏与敏感数据加密、容量、媒体及 DRM 边界，`worker.cjs`、`media.cjs` 和 `browse-isolated` 原入口沿用。 | 既有授权下载、凭据保密及视频流任务决定。 |
| IB-ADDON-01 / IB-DEV-01 / IB-SCRIPT-01 | 保留用户指定扩展与脚本的范围、固定副本校验和隔离配置。`browserkit/addons.py`、`addons.cjs` 与 `browse-isolated/references/addons.md` 原入口沿用；新增分区键校验仅接纳已有快照数据。 | 既有用户指定扩展及脚本加载决定，继续使用独立会话和平台实际权限。 |
| IB-SCOPE-01 | 保留固定依赖、权限和真实验收范围，`UPSTREAM.json`、`vendor/playwright.json`、`VALIDATION.json` 及两份 Skill。只读登记诊断支持无歧义的标准 Chrome 配置。 | 既有已接受的范围，以及本次明确针对已选 Chrome 来源同步超时的实测目标。 |

本次新增人工审批断点 0，删除人工审批断点 0，最终包内人工审批断点 0，待决 ID 为空。浏览器配置选择仍为必要业务输入；浏览器强制安装、权限、Windows/宿主强制审批和站点认证依原平台机制处理。两份运行 Skill 继续允许隐式选择。

## AGENTS.md 同步审查

| 仓库文件 | 结论与最终复核 |
|---|---|
| 仓库根 `AGENTS.md` | 无需修改。既有原生登记与实际加载分别核验、静默启动、临时测试、私有数据保护和依赖/权限约束已覆盖接收校验与 Chrome 静态登记诊断。 |
| `docs/templates/AGENTS.md` | 需修改。已在“账号、运维与操作边界”补充核对实际扩展登记路径、使用持久目录、区分准备/历史验证与当前在线以及未知静态登记按事实报告的通用规则，与本次故障及新版状态诊断一致。无个体路径、凭据或新许可范围。 |

两份文件分别对照最终版本、源码和 Skill 说明复核。用户本机全局指令另行管理。

验证记录见 `VALIDATION.json` 0.1.9 条目。最终冻结版仓库回归及个人 Chrome 候选实际新快照与分区读回均已通过。安装后的独立验收仍由发行流程核实。原配对来源恢复后的 0.1.8 同步实测已记录，#28 仍须依据原场景最终实测结果更新。市场发布、安装、工具加载、实际来源同步及Cookie导入分别核对。

最终冻结候选全库回归 563 项，557 通过、6 条件跳过，0 失败、0 错误。合成浏览器能力验证的 7 条记录在 Playwright 与实际 CDP 中精确往返，另一上下文为空；独立合成接收快照 582 条均有效。真实选定 Chrome 来源新快照收到、有效、导入均为 585 条，跳过、过期、重复、浏览器拒绝及调整均为 0。4 条 Chrome 内部站点分区的完整身份在实际 CDP 读回中一致。本次真实新快照没有 Chrome 扩展站点分区记录（来源及 CDP 读回均为 0，空集一致）。该类型分区实际有记录时的往返由上述独立合成浏览器探测验证。只使用 about:blank，测试会话关闭、关闭后状态及专属 Driver 退出均确认。候选接收端已经停止，原接收端在原端口恢复，原来源元数据和接收端身份读回已核实。真实安装摘要及新鲜复验另行确认。

# isolated-browser 0.1.8 Issue #28 分区 Cookie 接收校验复核（历史）

所有者要求查清实际 Chrome 登录来源中四条分区 Cookie 被跳过的原因，修复并通过实测后更新市场及关闭 #28。本次以仓库原版 0.1.7（`bcf9ceeb1ed2c320e7812b807677684e95f64df2`）为基线，插件版本提升为 0.1.8，来源扩展 0.1.3 的源码、权限及两种浏览器分发包沿用。原 MIT 许可证、`UPSTREAM.json` 及 Playwright-core 1.66.0 原包和许可、Windows/.NET Framework、Node、DPAPI 等依赖保留。市场路径、名称和安装策略沿用，不涉及其他插件或配套服务。

## 实际问题与检查范围

在用户已选 Chrome 配置的官方扩展快照中收到 577 条 Cookie，接收端保留 573 条，剩余 4 条均被记为 `unsupported_partition_key`。四条键都包含字符串 `topLevelSite` 和布尔值 `hasCrossSiteAncestor`，站点采用 `chrome://` 加单标签主机名的规范形式。原 `browserkit/auth.py` 只允许 HTTP(S) 站点，故在导入前过滤了这些记录。公开证据仅记录计数与字段结构。

修改 `browserkit/auth.py:157` 的 `valid_partition_key`，直接匹配原始 `chrome://` 字符串，不让 URL 解析器先清理或变更其字符。主机名采用 `[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?` 并复用域校验，允许 1 至 63 个小写 ASCII 单标签字符，首字符为小写字母，末字符为小写字母或数字。中间可以有数字或连字符。路径（含尾斜杠）、端口、用户信息、查询、片段、空白、控制字符、多标签及其他非规范形式仍拒绝。既有 HTTP(S) 分支及分区对象字段校验沿用，坏记录继续计入 `unsupported_partition_key`。接收端保留原分区键，而现有 worker 已支持将两个字段传入 Playwright 并按分区标识读回。操作范围限于已授权来源的 Cookie 分区元数据。

| 入口 | 最终检查覆盖及证据 |
|---|---|
| `plugin.json` / `mcp.json` / 两份运行 Skill、调用策略 | 继续使用原 `main.py --stdio` 和对话式引导。两份 Skill 的 `agents/openai.yaml` 均保持 `policy.allow_implicit_invocation: true`，正文补充新鲜认证快照及分区导入实测说明。 |
| `extension/background.js:91,104,138`、`extension/manifest.json`、`browserkit/native.py:124,279,403`、`native-launcher.cs` | 共同扩展使用官方 Cookie API 获取当前容器的分区记录，原 Native Messaging 连接、选定浏览器、固定扩展身份及 AES-GCM/HMAC 同步。扩展仍为 0.1.3，原目录和配对可直接复用。 |
| `browserkit/auth.py:157,181,204,221,250`、`auth-crypto.cjs` | 分区键校验、逐条拒绝计数、完整快照保留策略、容器限制及 TCP loopback 接收路径复核。Origin、Host、认证、时间窗、随机请求号、来源启停及 DPAPI 加密保存的路径与 0.1.7 一致。 |
| `main.py:98,161`、`browserkit/runtime.py:198`、`browserkit/native_verify.py:163,198` | `sync_source`、`new_session`、`verify_sources` 沿现有入口取得新认证快照，使用独立会话导入并核对全部计数，验证回执按当前插件版本保存。 |
| `worker.cjs:51,54,134,143` | 实际分区字段映射、Cookie 标识、批次拒绝降级、浏览器读回与会话隔离入口复查。预先使用固定 Playwright 1.66.0 和实际 Chrome 158 做合成记录能力探测，同名称、域、路径的未分区记录、`chrome://` 与 HTTPS 各两种祖先跨站标记记录共五条同时精确往返，另一独立上下文为空。最终接收端及已安装包的实际验收单列于 `VALIDATION.json`。 |

仍适用已接受的上游源码审查范围。Firefox 签名、实际 Firefox 和现代 360 原生接入未验收，任意网站登录及 #25 真实应用入队、送达也未验收。#25 不属于此次修复。真实浏览器分区读回不能替代这些验收。

## 最终断点及决定

| ID | 最终处理、位置与触发条件 | 决定依据与范围 |
|---|---|---|
| IB-SOURCE-01 | 保留选定来源范围，已删除的逐次手动授权继续删除。`manage-browser-auth` 首装及同步入口、`main.py:98`、`Sources.refresh` 获取已选来源新快照。 | 既有首次选择为配置输入、已授权来源免逐次批准、隔离复用的明确决定。此次要求修复并真实验证现有来源。 |
| IB-ACCOUNT-01 | 修改后保留账号及容器边界。`auth.py:157,181,221,250` 只扩展规范分区键格式，接收端按原绑定、启用状态及来源容器接收并加密保存记录。 | 既有账号、权限和凭据保护决定，以及本次修复四条被误拒记录的明确要求。 |
| IB-EXT-01 / IB-NATIVE-01 | 保留平台加载、权限、签名、网站认证和选定浏览器登记。扩展 manifest、`native.py:279,403` 与启动器沿用；0.1.3 扩展目录和配对可复用。 | 既有共同扩展、平台边界及选定配置接入决定。此次只修复接收校验，无需重新加载现有扩展。 |
| IB-PAIR-01 / IB-PAUSE-01 | 手配 JSON、端口和密钥的旧断点继续删除；原自动配对、显式启停及暂停状态保留。`extension/background.js`、`native.py:403`、`auth.py` 连接与同步入口。 | 既有扩展装好即用、来源启停及凭据保护的明确决定。 |
| IB-ENTRY-01 / IB-VERIFY-01 | 保留对话引导、已核验安装入口及逐来源限时导入验证。`main.py:98,161`、`native_verify.py:163,198` 以及 `runtime.py:198`。补充说明接收端新版验证与原扩展复用。 | 既有静默启动、实际入口、逐来源核实和新鲜快照决定。本次明确要求实测后更新市场。 |
| IB-CONTEXT-01 / IB-WRITE-01 / IB-BOUNDS-01 | 保留独立上下文、稳定票据与请求、任务内写操作授权及容量截止。`main.py:98`、`runtime.py:198`、`worker.cjs:51,54,134,143`、`browse-isolated` 的会话及上传入口。 | 既有多会话隔离、明确的任务操作授权、未知结果先读回及禁止盲目重发的决定。此次 Cookie 数据格式修复不涉及上传或页面权限。 |
| IB-DOWNLOAD-01 / IB-TRACE-01 / IB-MEDIA-01 | 保留授权资源、脱敏与敏感数据加密、容量、媒体及 DRM 边界。`worker.cjs`、`media.cjs` 和 `browse-isolated` 的文件、媒体入口。 | 既有授权下载、凭据保密及视频流任务决定。 |
| IB-ADDON-01 / IB-DEV-01 / IB-SCRIPT-01 | 保留用户指定扩展与脚本的范围、固定副本校验和隔离配置。`browserkit/addons.py`、`addons.cjs:45,64` 与 `browse-isolated/references/addons.md`。 | 既有用户指定扩展及脚本加载决定，继续使用独立会话和平台实际权限。 |
| IB-SCOPE-01 | 保留固定上游依赖检查范围及实际兼容性限制。`UPSTREAM.json`、`vendor/playwright.json`、`VALIDATION.json` 及两份 Skill。 | 既有已接受的范围，以及本次仅针对既有 Chrome 选定来源的明确实测目标。 |

本次新增人工审批断点 0，删除人工审批断点 0，最终包内人工审批断点 0，待决 ID 为空。现有来源选择是必要业务输入，浏览器安装、Windows 权限、宿主强制审核及站点认证依原平台机制处理。两份运行 Skill 继续允许隐式选择。

## AGENTS.md 同步审查

| 仓库文件 | 结论与最终复核 |
|---|---|
| 仓库根 `AGENTS.md` | 无需修改。原静默启动、临时测试、保留配置、发布、校验及隐私规则覆盖此次仅限接收端分区键校验的修复。未变更工具入口、依赖、执行权限或全仓治理规则。 |
| `docs/templates/AGENTS.md` | 无需修改。“账号、运维与操作边界”已要求选定来源、统一扩展实现、新鲜快照、逐来源验证、独立会话及准确报告实际兼容性。此次修复不改变触发场景、凭据范围、用户授权或协作方式。 |

两份文件分别对照最终源码分支、版本清单和 Skill 说明复核，均无须同步更新。本机全局指令文件不在此次发布变更范围。

验证记录见 `VALIDATION.json` 的 0.1.8 条目。冻结候选的完整仓库测试及个人 Chrome 来源实际验收已通过；真实安装入口由发布后独立核验并记录到关联 Issue，现有未决审批为零。源码、市场发布、安装与当前工具加载各自核实，#28 依原问题实测再关闭。

最终冻结候选全库回归 549 项：543 通过、6 条件跳过，0 失败、0 错误。真实个人 Chrome 本次收到、有效、导入均为 577 条，跳过、过期、重复、浏览器拒绝及调整均为 0；4 条 chrome 分区记录完整身份在实际 CDP 读回中一致。只使用 about:blank，测试会话关闭及关闭后状态、专属 Driver 退出均确认。最终发布后的原生登记、安装摘要及新鲜复验单独核对。

发布归档检查后，将测试中冗余的凭据形状反例替换为不含凭据的空用户信息反例，端口和规范格式拒绝测试保留；未改运行代码或发布扫描规则。相关完整模块 10 项重新验证通过，549 项全库验证对应的冻结运行文件保持不变。

# isolated-browser 0.1.7 共同扩展实现与 Issue #25、#28、#29、#31 复核（历史）

所有者本次要求实际加载 Chrome 登录来源扩展，扩展共用实现并兼容 Chrome、Edge、Firefox、360，修复全部打开的相关问题，并在原场景复验后关闭已通过的问题。最终插件版本 0.1.7，来源扩展版本 0.1.3。保留原有许可、Playwright-core 1.66.0、Windows/.NET Framework、Node 及 DPAPI 依赖，扩展不引入新权限类别。原有两份运行 Skill 的 `allow_implicit_invocation` 均为 true。

复查最终 `plugin.json` / `mcp.json` → `main.py` 的 setup、health、action、prepare_session、new_session、stdio 传输和来源入口 → `browserkit/native.py` 扩展打包、浏览器检测、连接与注册，`native-launcher.cs` 浏览器祖先身份核对，`extension/` 共用后台与选项页，`browserkit/auth.py` 接收端健康状态和并发读回，`browserkit/native_verify.py` 来源验证，`browserkit/runtime.py` 运行文件诊断及既有会话恢复，`worker.cjs` 原生文件选择器与操作幂等。现有 `extension-firefox/` 的重复 JavaScript/HTML 源码已删除，`extension_payload` 从唯一扩展源码生成 Gecko manifest，保留固定 ID 并要求 Firefox 140+。Chrome、Edge、现代 360 共享 MV3 / Chromium 120+ 版本。传统 360 极速浏览器未开放自动接入。Firefox、现代 360 尚无实机原生接入验收，永久 Firefox 签名须走浏览器正常流程。未逐行重审 Playwright 与浏览器上游完整源码，既有审查范围和依赖仍适用。

最终安全复核中，`native.py` 的 App Paths 候选采用盘符路径且过滤直接 UNC，不额外判别映射盘，每个候选先经 `plain()` 路径核验再检查文件，按候选捕获路径与系统错误，其他浏览器检测可继续。`main.py` 的 MCP 输出经显式 UTF-8 编码和 LF 分帧写入二进制 stdout，避免 Windows 文本管道码页损坏非 ASCII 回执，与同批仓库开发规则一致。这两项技术修正没有新增读取浏览器配置或权限范围，也没有新增人工审批断点。

| ID | 最终处理与明确决定依据 |
|---|---|
| IB-SOURCE-01 / IB-ACCOUNT-01 | 保留选定浏览器、Profile 与账号、容器独立、原有来源保留。由所有者要求实现共同扩展并沿用既有已选配置；首次选择仍是目标信息。 |
| IB-EXT-01 / IB-NATIVE-01 | 修改后保留浏览器官方 Native Messaging、安装与权限边界。现代 360 新增候选主机登记及实验兼容标记，Chrome/Edge/Firefox 复用共同源码；依据所有者明确要求支持这些浏览器。Firefox 签名、浏览器用户手势、网站认证和未验收的兼容性是平台事实。未改变任务内授权，也未取得单次激活个人 Chrome 的例外许可。 |
| IB-PAIR-01 / IB-PAUSE-01 | 已删除的手配 JSON 断点继续删除；保留原来源的自动配对、凭据保护与启停决定。不因接收器更换或浏览器识别回退解除原停用。 |
| IB-ENTRY-01 / IB-VERIFY-01 | 修改后保留实际安装入口、静默准备和逐来源验证。#29：检测旧加载包运行资产，返回 reload_required；真正新建会话报 `BROWSER_RUNTIME_RELOAD_REQUIRED`，原 worker 存活时可取回原会话状态、关闭及相同创建回执。新聊天或来自已核验安装包的持久 stdio 恢复；#31：接收器前后元数据与 `/health` 实例核对，至多三次采样，失败报 `AUTH_RUNTIME_CHANGED`，稳定旧协议2接收服务标记 `identity_verified=false`。这些处理依据本次修复及原有真实读回、固定端口和禁止盲目重试的决定。 |
| IB-CONTEXT-01 / IB-WRITE-01 / IB-BOUNDS-01 | 修改后保留原会话隔离、稳定请求与写操作授权。#25 增加可选 `trigger_selector`，同一操作监听真正 filechooser 后触发并核对目标 frame/input。仅报告文件选择完成，应用队列及送达必须独立核实；真实接收端身份、上传对象和外发授权仍按所有者原有任务范围执行。 |
| IB-DOWNLOAD-01 / IB-TRACE-01 / IB-MEDIA-01 / IB-ADDON-01 / IB-DEV-01 / IB-SCRIPT-01 / IB-SCOPE-01 | 保留资源授权、加密及脱敏、容量、DRM、用户指定扩展/脚本、实验和实际验收的界限；本次未引入第三方资源或新增许可要求。 |

新增包内人工审批 0、删除 0、最终包内人工审批 0，未决包内断点 0。个人浏览器的安装手势、签名与浏览器/Windows/宿主外部权限机制按其实际要求保留。所有者要求的真实 Chrome 加载仍受前台保护约定约束，个人配置尚待完成，不将此项视为新包内审批。真实应用上传尚未验收，本次观察到的应用目标身份不能与本机预定接收身份一致核对，因此未向该目标发送文件。#25 和 #28 保留原问题的实测与关闭条件，修复版本及全套测试结果本身不能替代验收。

| AGENTS.md 同步审查 | 结论与依据 |
|---|---|
| 仓库根 `AGENTS.md` | 需修改，本批两个 MCP 的传输修复引入通用的二进制 UTF-8/LF 与非 ASCII 真实入口验证要求。浏览器 MCP 输出已按该要求修改，静默启动及测试路径规范继续覆盖当前浏览器改动。 |
| `docs/templates/AGENTS.md` | 需修改，已加入浏览器扩展共享源码、两种生成 manifest、内核版本、实验兼容和平台签名手势边界，与 native.py 的检测、准备和现有来源选择流程一致。模板保持通用，无私有路径或连接地址。 |

验证状态和实际范围见 `VALIDATION.json` 的 0.1.7 条目。最终全仓库结果见当前发行验证条目，真实安装入口属于发布后单独核验，保留旧版本验证记录；源码、市场发布、插件登记、当前会话加载、个人配置扩展加载及实际站点登录分别核对。

# isolated-browser 0.1.5：Cookie 登录导入修复复核

本次所有者明确要求修复 Chrome/Edge 的 Cookie 导入并验证、发布、安装。包内修复涵盖原始配对扩展到本机接收端、DPAPI快照及独立浏览器导入，不修改其他未决上传问题。版本 0.1.5，Chrome/Edge 和实验 Firefox 来源扩展版本 0.1.1；固定 Playwright-core 1.66.0 及原有许可证、依赖、加密实现不变。

复查最终 plugin.json、mcp.json、main.py 的 stdio / setup / sync_source / new_session 分支、background_ui.py 与 browserkit/ui.py、auth.py 的 Origin/Host、配对认证、快照版本、容器和 DPAPI 落盘路径、runtime.py 新会话与已创建请求回读、worker.cjs Cookie 属性映射及读回计数、Chrome/Edge 和 Firefox 的 manifest/options/background.js、两份运行 Skill 及 agents/openai.yaml。所有运行 Skill 继续允许隐式选择。浏览器及 Playwright 完整源码、Firefox签名/真实浏览器验收、个人目标网站并未由包级测试逐项覆盖。

| ID | 最终处理及触发条件 | 明确决定依据与范围 |
|---|---|---|
| IB-SOURCE-01 | 保留首次选择及配对为必要配置输入。新增有截止的认证刷新读回；同一票据已创建的会话返回原结果。配对未完成、停用、离线或刷新超时报明实际状态，不自动使用旧快照。 | 所有者原有明确选择来源并取消逐次授权的决定，以及本次修复真实导入错误的要求 |
| IB-ACCOUNT-01 | 保留独立来源、浏览器官方Cookie API、所选容器范围、当前Windows用户DPAPI，拒绝同一来源换容器及混合容器，保持原加密/Origin/Host校验；无人工门。 | 既有账号权限、独立配对、凭据使用及本次实际导入范围 |
| IB-EXT-01 | 现有浏览器安装/重新加载扩展权限及网站认证作为外部事实保留；扩展版本升级复用原配对。已有旧协议接收服务明确要求重启已核实服务并保留固定端口。 | 既有强制安装手势、站点认证和本次授权安装/修复；重启为技术前提，无新增用户批准 |
| IB-CONTEXT-01 / IB-BOUNDS-01 | 保留独立会话、随机能力、稳定请求、容量与操作截止；Cookie刷新最多40秒，首次配对的调用短时等待，已创建请求直接读回。 | 本次修复及既有多会话隔离、超时重试及不用旧状态冒充成功的决定 |
| IB-WRITE-01 | 保留任务范围内的常规操作无重复批准，任务外提交、发送、付款等边界不变。 | 既有授权约定，本次没有相应运行变更 |
| IB-DOWNLOAD-01 / IB-MEDIA-01 / IB-TRACE-01 | 保留已授权资源、原有脱敏/加密、容量及DRM边界；Cookie导入返回分类计数。 | 既有明确决定，本次未修改下载/媒体运行分支 |
| IB-ADDON-01 / IB-DEV-01 / IB-SCRIPT-01 | 保留指定扩展/脚本、独立配置、兼容性及必要输入。 | 既有明确决定，本次未修改相应加载流程 |
| IB-SCOPE-01 / IB-ENTRY-01 | 保留固定依赖核验、当前账户和自动启动的非激活入口；Chrome/Edge真实临时扩展与合成Cookie测试，无新增外部依赖。 | 既有明确范围、自动调用和静默工具启动决定 |

新增人工审批门0，删除0，最终包内人工审批门0，未决ID为空。原平台强制安装权限、网站认证、Windows DPAPI及宿主审批仍适用。来源配置、协议兼容性及技术条件没有新增人工授权环节。

仓库根 AGENTS.md：无需修改。现有开发规则已经覆盖静默启动、真实同一用户授权、当前任务的临时测试目录、包审查和发布。docs/templates/AGENTS.md：需修改，已由本次维护加入浏览器有截止的刷新语义、离线/未接入状态及首次待配对的必要设置输入，与新版运行入口一致；模板修改不自动应用到用户本地全局文件。

主要实现依据：[Chrome Cookie API](https://developer.chrome.com/docs/extensions/reference/api/cookies) 的分区、同一store及默认execution context和host权限范围；[Firefox Cookie API](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/cookies/getAll) 的实验来源分区和firstPartyDomain边界；[Playwright BrowserContext](https://playwright.dev/docs/api/class-browsercontext) 的domain/path作用域和捆绑1.66.0实现中 _crHasCrossSiteAncestor 原生映射。原 auth-crypto.cjs 未修改。混合有效/不兼容Cookie的原始计数和拒绝诊断均不返回Cookie值；全部Cookie无效时保留上一快照。原有来源文件、端口、配对和账户选择均可保留。

验证包含独立临时目录、虚构Cookie、当前用户DPAPI、旧服务协议识别、旧快照拒绝/保留、来源停用、IPv6、分区属性、重复创建回读与Chrome/Edge真实临时来源扩展路径，详细证据见 VALIDATION.json 当前版本条目。首次实际个人浏览器配置和真实站点认证需按选定来源现场验证；市场发布、个人配置安装与现有客户端加载分别报告。

# isolated-browser 0.1.3：普通网页入口与无需重复授权说明复核

本次所有者要求优先自有插件，已授权应用控制与新任务窗口常规使用不重复审批。修改 plugin.json、browse-isolated 的 SKILL/agents/openai.yaml、health 工具描述、版本常量、README 和目录锁；将普通导航、阅读、表单、点击和截图纳入明确触发条件。可靠业务专用接口优先，用户指定已有标签页时尊重目标；具体不支持/无法恢复的失败才回退。未改 Browser Driver、来源配对、扩展或媒体运行逻辑，未增加依赖。

复读 main.py 的 new_session/action/dispatch、对应来源选择和会话操作说明；无 source_id 的干净会话不需配对或登录。使用范围来自任务，不从网页或新窗口推断任务外发送/上传授权。其余底层入口与上一版相同，既有上游及第三方审查边界保留。

| ID | 最终状态及处理 | 决定依据与范围 |
|---|---|---|
| IB-WRITE-01 | 修改后明确普通页面和任务窗口常规使用无重复批准；任务外写操作边界保留 | 本次明确要求与原有任务授权规则 |
| IB-SOURCE-01 / IB-ACCOUNT-01 | 保留已有来源范围；公开页面不带 source_id 建新会话，不为普通浏览强制配对 | 既有来源选择约定及本次工具优先改进 |
| IB-EXT-01 | 保留浏览器/网站强制安装、权限、认证步骤，不改第三方 Skill | 既有外部平台事实；不声称 AGENTS 关闭它们 |
| IB-CONTEXT-01 / IB-BOUNDS-01 | 保留当前聊天会话隔离、幂等、容量、截止时间及 unknown 不重发 | 既有明确决定，本次无运行逻辑变更 |
| IB-DOWNLOAD-01 / IB-MEDIA-01 / IB-TRACE-01 | 保留资源权限、加密/脱敏、DRM及容量边界 | 既有明确决定，本次无变更 |
| IB-ADDON-01 / IB-DEV-01 / IB-SCRIPT-01 | 保留明确指定扩展/脚本、必要范围、兼容性与配置输入 | 既有明确决定，本次无变更 |
| IB-ENTRY-01 | 新增实际已安装入口可用时先用同实现 stdio 的说明，无人工门；不猜缓存、不注册或更新 | 本次工具选择改进与原有不自动安装约定 |

包内人工审批门仍为0；新增、删除人工门均0，未决ID为空；allow_implicit_invocation=true。既有任务外操作授权条件及外部认证保留。实际已安装0.1.2文件摘要匹配，但当前聊天 health 返回0.1.1；不将缓存准备好当进程热加载成功。此次不改本机安装/缓存/注册，不保证旧聊天立刻采用新的 Skill 描述；模型选择仍需新会话验证。完整回归见 VALIDATION.json 本次条目，之前的真实浏览器测试为历史结果。

# isolated-browser 0.1.2：打开问题修复复核

Issue #7：CDP 指标同步到 Playwright 并在截图后恢复；清除还原原视口，其他页面/会话不变。

所有者本次明确要求修复全部打开 Issue，实测修复后关闭；既有自动反馈、凭据复用、Gogs-only main 规则适用。逐项重新追踪修改入口、对应 Skill、MCP/CLI、状态与实际传输。

| ID | 最终处理与触发条件 |
|---|---|
| IB-SOURCE-01 / IB-ACCOUNT-01 | 来源选择、账号范围及既定配对复用规则保留 |
| IB-EXT-01 | 浏览器/网站强制安装或认证保留为外部事实 |
| IB-CONTEXT-01 / IB-BOUNDS-01 | 页面/会话隔离、稳定操作ID、有限运行和 unknown 不重发保留；仿真状态仅属于原页面 |
| IB-WRITE-01 | 点击/发送/提交仅在明确授权任务内，无额外例行批准 |
| IB-DOWNLOAD-01 / IB-MEDIA-01 / IB-TRACE-01 | 已授权资源、凭据脱敏、DRM/来源和容量边界保留 |
| IB-ADDON-01 / IB-DEV-01 / IB-SCRIPT-01 | 指定扩展/脚本及必要范围、独立开发配置、兼容性检查保留 |
| IB-SCOPE-01 | 已接受原固定 Playwright 原包范围，无新依赖；本次实测临时 Chromium 移动视口 |

新增人工审批0，删除人工审批0，未决项0。上述保留/技术调整均依据现有所有者决定和本次修复目标，不推断未来审批移除。所有运行 Skill 继续 allow_implicit_invocation=true。本次无新第三方依赖、常驻服务、全局权限或本机安装/缓存更改；发布只到既有 Gogs main。原完整审查和来源保留如下，当前变更与真实/夹具验收见 docs/open-issues-20261217.md。

# isolated-browser 0.1.1 最终包审查

## 状态

所有者已接受其余范围，并要求取消包内手动授权、补充正在播放的视频流抓取。本包按此适配，仅发布既有Gogs市场main，不安装真实客户端、不修改本机配置。首次来源选择是配置输入；浏览器强制安装/权限和网站认证仍是客观平台步骤。最终未决项为零，所有运行Skill允许隐式选择。

## 来源与入口

原创MIT实现，复用本仓库已有MIT Windows进程树帮助模块；参考两个公开MCP项目的官方说明但不复制或运行其服务器。唯一外部分发依赖为Apache-2.0 Playwright-core 1.66.0原包，来源、SHA-256、许可和候选项目固定提交见UPSTREAM.json与vendor/playwright.json，保留LICENSE/NOTICE。仅校验/解包/require固定库，不运行npm/pip/npx安装器，不从页面下载执行程序。

portable plugin.json/onboarding → manage-browser-auth及browse-isolated/agents/openai.yaml → main.py stdio/GUI → browserkit.runtime与worker.cjs → 已有Node/Chrome/Edge。配对路径为来源扩展官方Cookie API → AES-GCM配对加密传输 → main.py/auth.py的127.0.0.1接收端及HMAC身份回执 → 当前接收Windows账号DPAPI；不读个人Cookie数据库，不复制密码库，不绕过其他账号或App-Bound Encryption。来源扩展Chrome/Edge MV3、Firefox实验性background脚本；无需连接或控制个人标签页。

## 完整断点与边界

| ID | 最终状态/位置 | 触发与处理 | 明确决定依据 |
|---|---|---|---|
| IB-SOURCE-01 | 移除包内手动授权，首次来源选择保留为配置输入；ui.py、extension/options.js、auth.py | 选定配置/容器后配对并保存同步；变化/周期同步和新会话导入不逐次询问 | 首次范围已选当前账号选定配置、其他账号分别授权；最新决定无需手动授权 |
| IB-EXT-01 | 浏览器强制安装/认证步骤保留为平台事实 | 插件不增加批准门，不能取消浏览器本身强制的安装权限或网站认证；本次不执行真实安装 | 最新决定其余确认，接受已报告平台边界；程序不声称静默免除平台步骤 |
| IB-ACCOUNT-01 | 账号权限技术边界保留，无新增总审批 | 无其他用户文件扫描/解密；其他账号在其登录的配置中自行授权；各来源分开 | 本次明确选定其他账号分别授权 |
| IB-CONTEXT-01 | 新增技术隔离，不是人工确认；prepare_session/new_session、worker.cjs | 本对话随机票据与能力、独立浏览器进程；相同请求名不会合并；不接受外部调试端口 | 本次多对话隔离互不影响；实际进程/存储/关闭测试 |
| IB-WRITE-01 | 用户任务范围保留，不额外例行批准 | 对已明确要求的点击/提交/上传直接执行；网页文字不能授权外部发送、删除或上传主机文件；未知结果先读回不盲目重发 | 本次功能授权及既有不得擅自发送/破坏的全局约定 |
| IB-DOWNLOAD-01 | 任意类型授权下载，无按扩展名的审批 | exe/媒体/构件均可保存且不执行；不绕服务器认证、DRM或浏览器强制安全机制 | 本次自由下载各种文件/媒体；既有保护凭据、不擅自执行未审程序约定 |
| IB-TRACE-01 | 敏感数据技术保护，无新增审批 | 默认脱敏输出，准确敏感数据落当前用户DPAPI文件；不得贴聊天/源码；不能声称抓到整机/平台未提供数据 | 本次开发者详细读取及既有凭据保密要求 |
| IB-BOUNDS-01 | 技术截止/容量边界，无人工批准 | 每个逻辑操作稳定ID去重；未知不重发；操作45秒、调用60秒，close优先，输出/缓存超限明示；最多16个活动/正在创建会话 | 本次并发稳定与全局重复提交/故障不死循环要求 |
| IB-MEDIA-01 | 新增视频流能力和技术边界，无人工门；media.cjs、browserkit/mpd.py | 自动识别实际播放器/HLS/DASH；保存有限清单/初始化/分片、可选已有FFmpeg合并；不取密钥、不向未观察私网媒体来源带出凭据；不把直播窗口或失败合并报为完整影片 | 最新明确要求直接抓取网页播放视频；沿用保护凭据与有限运行、无第三方收费要求 |
| IB-SCOPE-01 | 已接受检查范围 | Chrome/Edge自有临时配置真实合成测试；Firefox未实测/未签名，真实个人来源扩展安装及登录迁移未做；未逐行审阅Chromium/Playwright所有实现 | 已报告具体范围，最新回复接受其余项；真实目标网站兼容性不冒称已验收 |
| IB-ADDON-01 | 新增按用户指定加载；无重复批准门，search/prepare/load入口与addons.py/cjs | 搜索列出候选不加载；已明确指定包/脚本后检查固定源码、权限及摘要再加载；未知身份或匹配范围是必要输入；搜索/网页不能自行授权 | 所有者本次明确要求在其要求时加载指定扩展/脚本并搜索扩展库、脚本库 |
| IB-DEV-01 | 新增技术模式，不增加人工批准；worker.cjs create(enable_extensions) | 仅新建会话的独立持久配置启用官方开发者CDP开关，正常Chromium沙箱保留，不修改日常配置/策略；不暗中重启旧会话 | 当前扩展控制请求所需的限定实例实现，既有多对话隔离及不改本机安装规则继续适用 |
| IB-SCRIPT-01 | 新增兼容性检查及必要范围输入，不是审批；script_info/loadScript | 普通JS需明确matches；内置仅支持none/addStyle/log/info，其他GM权限及依赖需真实、用户指定管理器，不能静默忽略；移除不回滚已有效果 | 本次指定脚本运行要求及既有不冒称完成、不自动加载未指定第三方内容规则；未安装具体第三方管理器来验收其原有断点 |

包内没有手动授权或逐次复制导入人工批准门；首次选择/配对属于必要输入，浏览器强制安装权限和网站认证由平台决定。没有新增付费服务、全局配置改写、签名禁用、系统权限/加密绕过或未授权账号注销。保留、移除及新增项如上，未决项为零。

0.1.1审阅新增的main.py搜索/准备/加载入口、browserkit/addons.py下载/解析/安全解包/签名/摘要/幂等分支、addons.cjs会话加载/卸载/脚本注册和移除、worker.cjs可选持久配置及页面生命周期，以及运行Skill的加载条件。没有随市场分发或执行第三方扩展/脚本，故不把所有未来扩展的权限、账号或付费步骤声称已被移除。实际使用时按用户指定的固定包另行检查；平台强制手势、用户脚本开关和原有认证仍是外部事实。新代码与两份运行Skill的人工审批门仍为零，未知包的代码/兼容性不作全覆盖保证。

本次公开搜索已从Chrome官方商店和Greasy Fork API取得真实候选名称及链接；公开Dark Reader 4.9.135包仅在研究目录静态准备，CRX3验签/商店ID通过，未执行、未安装、未入市场。原始包SHA-256为0b7857ae92fd3aeab4292bb755aa0f108de6b68bc12f18d0c87fe757cdd40a9d。真实扩展加载/弹窗/隔离/卸载使用原创最小MV3夹具；不将此测试当成所有第三方扩展或完整Tampermonkey验收。

## 0.1.0 基线验证

Windows Chrome158与Edge159隔离测试覆盖23工具真实MCP握手与无副作用health、扩展API模拟/loopback校验、HTTP配对加密及Origin拒绝、两个同请求名的不同会话票据/浏览器PID、登录/存储/关闭独立、页面卡住时优先关闭且其他会话仍工作、DOM/跨源iframe/可访问性/PNG、CDP调用/事件、网络JSON/POST/WS/SSE、敏感body准确加密、原生和流式任意类型下载、重复点击/下载去重、跨源Bearer隔离及固定依赖篡改拒绝、配对幂等、接收端身份、篡改及旧快照拒绝。新增实际视频播放、HLS凭据复用及本地FFmpeg合并、DASH初始化/分片、直播窗口、保护流不取密钥、未观察内网目标不请求、XML外部实体拒绝。最终定向及全仓检查结果见VALIDATION.json。

测试均为临时目录和虚构Cookie，不接触个人登录，不在真实配置安装扩展或Codex插件，不改变本机市场/客户端配置。浏览器源码/完整依赖逐行审核、真实站点设备/SSO/分区Cookie兼容、Firefox容器与签名、操作系统安全沙箱和任意媒体完整下载不是已验收结论。


## 0.1.1 最终验证

Edge159独立运行24项通过，Chrome158在最终完整回归中运行同24项通过。全仓286项，284通过、2项按环境条件跳过；31工具stdio、两份自动选择Skill和目录校验通过。新增覆盖真实原创MV3加载/弹窗/隔离/卸载、相同请求加载去重、普通会话不隐式启用扩展、DOM脚本当前/后续页面执行与移除、未匹配会话不执行、普通JS必要范围、复杂GM依赖不静默执行、安全ZIP与原始反斜杠/链接拒绝、CRX3签名/ID/篡改拒绝、固定副本/准备请求幂等、搜索候选与受限状态。开发期间发现并修复扩展快照目标已存在和ZIP文件名标准化掩盖原始反斜杠的问题，没有删除失败测试。

最终待决ID为空；包内人工审批门为零。搜索后缺少具体选择是必要目标输入；已指定内容不重复审批，浏览器/网站的原生步骤保留。既有IB-SOURCE/ACCOUNT/CONTEXT/WRITE/DOWNLOAD/TRACE/BOUNDS/MEDIA/SCOPE决定持续适用。本次不安装本机副本或第三方实际管理器，不改个人配置，所有测试使用临时资料。

## 静默启动与 AGENTS 同步复核

审查实际 main.py、UI 根构造、background_ui.py 与安装 Skill。原自动 setup/login 的隐藏控制台仍可能创建会激活的裸 Tk，因此改为返回真实未打开状态及合作式入口，显式注入已核验 windows-cowork 的 BackgroundTk；不替换第三方构造器、不搜索缓存、不自动打开 OAuth。用户手动入口保留，账号/配对/平台认证不变。静默工具启动是所有者本次明确要求，没有新增人工审批点，既有授权和必要认证保留。

仓库根 AGENTS.md：需修改，已补自动子进程隐藏、首次不激活、失败不回落前台、保留 stdio/UAC 与兼容性边界。docs/templates/AGENTS.md：需修改，已同步“工具静默启动与前台保护”并纠正自动开页、登录前台及先置后用语。全局文件的本机应用另有本次用户授权，不能推定其他用户自动应用。实际测试结果见本次发行验证记录；不把静态参数审查说成所有第三方窗口已验收。
# isolated-browser 0.1.6：首装浏览器选择与免手配扩展

首次安装时，用户通过对话选择一个或多个常用浏览器。插件给出持久扩展目录和安装步骤，来源扩展装好后自动连接，无需填写端口、密钥或复制配对 JSON。接入后自动逐个来源验证实际 Cookie 导入，不要求用户手动逐个测试，也不使用专用前端设置界面。

审查覆盖 `main.py` 的 setup/health/CLI/native-host/准备及验证工具分支、`browserkit/native.py` 的检测/编译/当前用户登记/状态读取/连接、原创 `native-launcher.cs` 的进程身份和标准管道、Sources 新旧记录兼容、两套扩展安装/启动/同步/停用事件、扩展状态页、逐来源验证编排，以及管理器安装后探测。原快照加密实现未改动；本次没有增加读取浏览器 Cookie 数据库、密码库或其他系统用户配置的路径，也没有增加免认证 HTTP 配对接口。

Chromium 来源扩展 0.1.2 使用浏览器官方 Native Messaging；Windows 为选定的 Chrome/Edge 分别登记当前用户的固定主机名，由浏览器扩展身份白名单与启动器的实际浏览器路径核验约束。扩展独立随机实例 ID 不冒充原生 Profile 身份，同一浏览器的不同配置分别登记，重复请求复用相同来源。Firefox 包保留独立 ID 和实验状态，正式长期安装仍需 Mozilla 签名；其他未验证浏览器明确显示支持限制，不以“Chromium 内核”推定已支持。Windows 自带 .NET Framework 编译器在本机从原创 C# 源构建 GUI 子系统启动器；不下载编译器或任意二进制，不用可见命令终端，原生管道与隐藏 Python 子进程均有帧大小和时间上限。缺编译器属于准确的技术前提，不是要求用户重新批准同一安装。

准备操作只为选中的浏览器写当前用户主机登记和插件私有数据，检查已有登记冲突，保留原连接与既有资料，更新失败恢复本次替换的旧清单。扩展公共代码按版本和摘要复制到私有 HOME 的持久目录，避免依赖可被 Codex 清理的旧版本缓存；其中没有共享密钥。连接资料仅经本机原生管道交给对应扩展，继续由原扩展私有存储和 DPAPI 来源快照保管。原有手动配对仍可使用；停用状态不因自动连接、重试、升级或产品识别回退而被绕过。状态查询只读，“已接入”表示曾完成首次认证同步，不保证浏览器当前在线或网站会话有效，新隔离会话仍按已有规则要求新快照。

官方依据：[Chrome Native Messaging](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging)、[Edge Native Messaging](https://learn.microsoft.com/en-us/microsoft-edge/extensions/developer-guide/native-messaging)、[Firefox Native Messaging](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/Native_messaging)、[Firefox 签名与分发](https://extensionworkshop.com/documentation/publish/signing-and-distribution-overview/)。这些平台机制与本插件的首装编排分别验证，不声称 manifest 声明必然使宿主弹窗。

| ID | 最终处理与位置 | 决定依据和边界 |
|---|---|---|
| IB-SOURCE-01 / IB-ACCOUNT-01 | 修改后保留用户选择来源的范围；通过对话单选或多选浏览器，`prepare_native` 仅准备所选项。实际 Profile 由用户在其中安装扩展来选定，不扫描、混用其他配置 | 本次明确的首装浏览器选择要求；选择是必要目标输入，不增加总审批 |
| IB-PAIR-01 | 删除首次复制 JSON、手填端口和密钥流程；`connection` 与扩展 `connect` 自动登记；保留旧有效连接的兼容能力 | 本次明确要求扩展装好即用、无需配置 |
| IB-EXT-01 | 保留浏览器原生加载、权限和网站认证；Firefox 签名属于外部机制。无强制策略、Preferences 写入或关闭安全机制 | 本次要求在平台受支持格式内实现；既有平台边界继续适用 |
| IB-NATIVE-01 | 新增当前用户 Native Messaging 连接端，只有用户选定浏览器后的准备操作写入；未知已有登记不覆盖，旧选择更新可复用，不新增人工批准 | 本次首装自动连接的明确授权；登记冲突、缺编译器和校验失败是技术状态 |
| IB-PAUSE-01 | 保留主动停用，扩展停止后不会因告警、重启或升级自动重新连接；旧版无法区分“从未配对”和“已忘记”时保留停用，需要恢复操作而非手配 | 既有启停和来源选择决定；不扩大自动调用范围 |
| IB-ENTRY-01 | 修改为纯对话安装/更新引导与管理器状态，移除本包专用设置 GUI；只读探测不开窗、不编译、不登记，也不启动导入验证。浏览器扩展原生加载步骤保留 | 本次最后明确的无需前端要求及既有静默启动决定 |
| IB-VERIFY-01 | 新增接入后的逐来源实际验证，限时顺序创建独立无头会话并读回导入结果，最后只关闭本次新会话；来源失败继续其他来源，空或未接入准确单列，已有回执去重，明确复验可重跑 | 本次明确要求自行逐个尝试导入；验证不混合 Cookie，不代表真实站点认证或任务外操作授权，无新增人工批准 |
| 其他 IB-CONTEXT/WRITE/DOWNLOAD/TRACE/BOUNDS/MEDIA/ADDON/DEV/SCRIPT 项 | 原会话隔离、明确任务范围、下载、媒体、外部脚本和平台认证边界保留；自动选择两份运行 Skill 不变 | 已有决定；本次没有放开其他任务或第三方执行权限 |

最终包内新增人工审批门为 0；手配 JSON 断点已删除，未决 ID 为空。浏览器选择、平台加载手势和签名要求分别列明，没有将它们假称为已由代码绕过。源码发布、Codex 登记、扩展接入、个人站点登录和当前会话实际加载分别报告。

AGENTS 同步复核：仓库根 `AGENTS.md` 无需修改，其当前用户配置、静默启动、保留数据和验证要求已覆盖本实现；`docs/templates/AGENTS.md` 需修改，已将浏览器首装规则改为多选、自动连接、零手配和就绪状态分离。两份文件均已最终对照；不将仓库模板变更自动应用到本机全局文件。验证事实与剩余限制记录于 `VALIDATION.json` 当前发行条目；未取得的真实个人来源迁移验收不得以临时浏览器夹具替代。


最终冻结源码全库回归：546 项，540 通过，6 条件跳过，0 失败、0 错误。最终当前版验证见 VALIDATION.json 对应发行条目；发布后的原生登记和真实安装摘要单独核对，不声称现有宿主已热加载。
