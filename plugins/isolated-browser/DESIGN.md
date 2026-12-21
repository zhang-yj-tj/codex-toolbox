# 设计与接口

## 运行方式

Python3.11+标准库主入口main.py提供对话式首次引导、stdio MCP、来源同步后台。Node20+执行固定Playwright-core，只启动插件拥有的Chromium实例。新扩展首次自动接入、旧配对来源使用或带来源会话刷新时按需启动本地接收服务，绑定127.0.0.1随机端口并保留该端口供扩展复用。该服务只收已认证的来源快照，无匿名浏览器控制接口。关闭Codex会话终止其拥有的浏览器，接收服务可继续接收授权配置更新。

## 首次扩展接入与版本维护

`health` 包含 `onboarding` 状态，MCP `setup` 与 `main.py --json setup` 返回当前接入状态与对话式引导。`launch_mode=conversation` 表示无需插件前端界面。用户在对话中选择一个或多个已安装且支持的浏览器，准备后由插件返回每个目标的实际扩展目录；浏览器扩展安装及权限操作仍由平台处理。

Windows 上先使用 `main.py --json onboarding-status` 只读检查已检测浏览器、已选浏览器、已准备浏览器、连接来源数量、扩展版本、现有配置完整性及导入验证回执。`selection_required` 包括尚未选择和已选主机需要重新准备的情形，`awaiting_extension` 表示已准备但尚未完成所有选定浏览器的首次接入，或已取得旧缓存缺失且单一 Chrome 来源长期等待刷新等证据，需要恢复扩展。`browser_unavailable` 表示未找到支持的浏览器。连接状态 `ready` 表示已完成首次认证同步，或存在已经同步的旧配对来源。独立的 `verification` 报告已记录的导入测试状态，实时刷新仍由会话创建流程执行。

准备操作 `main.py --json prepare-native --browser chrome --browser edge` 接收明确选择的浏览器 ID，可重复给出 `--browser`；MCP 对应 `prepare_browser_connections(browsers)`。它只准备已选择且安装、支持的浏览器的当前用户 Native Messaging 注册项，无需扫描或修改浏览器 Profile、Preferences、企业策略或扩展安装列表。Windows 现有 .NET Framework 的 csc.exe 编译本包 C# 源文件生成无控制台子系统启动器，保留 Native Messaging 管道，子进程无控制台且有超时截止。没有编译器时报告实际缺失，不自动下载安装。

本机状态 `native-messaging.json` 保留各浏览器注册、启动器与扩展摘要。启动器与清单在 HOME 的 `native-messaging/<namespace>/<browser>` 下保留，并核对其摘要、绑定的解释器、已安装入口和目标浏览器可执行路径。注册只使用当前用户的专用 Native Messaging 键，发生同名未知注册冲突时停止对应浏览器准备，保留已有状态并报告。每个浏览器使用独立主机名。

0.1.10 的准备回执另存编译时实际 Python 绝对路径和插件入口，静态检查用该绑定重算原启动器 stamp，继续核对登记、清单、launcher 文件内容摘要、浏览器可执行文件和持久扩展完整性。Windows 解释器路径先进行字符串形态检查（本地盘符绝对路径、无设备路径及保留名称），再核对本地驱动类型并从根至目标逐级检查，拒绝网络驱动、链接及重解析点。旧记录依原规则核对；版本或原绑定无法核实时沿用已选浏览器重新准备。`detected_browsers[].native_diagnostic` 返回固定阶段名，`selection_required` 和 `preparation_required` 分别描述是否缺少用户选择与现有选择是否尚未就绪，旧顶层 `state` 枚举保持兼容。`registered_sources_count` 记录已完成来源登记的配置数，`connected_sources_count` 仍要求来源曾成功同步。`context` 返回 HOME 与 Windows 进程令牌账号的脱敏短指纹，供本机不同探测入口比对；其他电脑、账号、HOME、旧驻留进程的状态仅代表其自身环境。

唯一扩展源码位于 `extension/`，含 manifest、后台脚本和选项页。`browserkit.native.extension_payload` 为 Firefox 将 `background.service_worker` 转为 `background.scripts`，移除 Chromium 的公开 key 和最低版本字段，设置固定 Gecko ID、最低版本 140.0 及数据收集声明。三个 JavaScript/HTML 文件按相同字节分发。Chrome、Edge、现代 360 安全浏览器 `360se` 和 360 极速浏览器 X `360chromex` 共享原 Chromium manifest（MV3，最低版本 120）及全部扩展文件。传统 `360chrome` 暂无可准备的 Native Messaging 登记，显示 `requires_modern_core`。Firefox 与现代 360 的兼容性标记为 `experimental`，尚无实际原生连接验收。

扩展按版本和摘要保存到 HOME 的 `native-messaging/extensions/<version>-<digest>/chromium` 或 `firefox`，不在 Codex 安装缓存中持有用户加载的唯一副本。固定摘要复检拒绝意外变化，重复准备可复用已经核验的文件和注册。插件更新时，核对并沿用 `selected_browsers` 重新准备绑定新入口的主机，保留旧扩展目录及来源，不自动选择其他浏览器。如果扩展目录发生变化，应在目标配置内通过浏览器支持的加载步骤使用新目录。

0.1.10 的原生 launcher 对 Python、插件入口、请求帧、子进程启动及回复错误返回固定码；扩展 0.1.4 分类浏览器原生消息拒绝和超时，记录有限候选浏览器及固定码，保留主要候选的有效失败信息。选项页显示实际同步结果与诊断码，不保存浏览器异常原文、路径、请求正文、配对数据以外的新敏感字段。升级自具备自动接入的 0.1.2/0.1.3 时保留暂停状态，尚未首次配对且未停用的配置继续尝试；旧手动忘记配对的保护规则继续适用。扩展 ID、权限、原生协议1与快照协议2不变，正常连接的 0.1.3 仍可同步。

0.1.9 增加 `browserkit.chrome_load` 的只读扩展登记诊断。已选 Chrome 且当前入口为经识别的市场安装包时，从当前 Windows 用户 Chrome 标准目录的 `Local State` 识别唯一且无歧义的 `Default` 或 `Profile N` 配置，读取 `Secure Preferences` 和 `Preferences` 的固定扩展 ID 登记，核对 unpacked 扩展的 `location=4` 及路径。每份输入限制为 8 MiB，拒绝重复 JSON 键、异常字段、冲突登记、非本地绝对路径、未知目录布局、符号链接或重解析点。只有路径与已核验的持久目录一致，或精确匹配当前插件的版本缓存布局，才检查目标目录及 `manifest.json` 是否存在。多个配置、不可读取、其他路径或无法唯一判断时返回 `unknown`。只读探测不启动 Chrome、不改 Preferences，也不访问 Cookie、Login Data、历史或扩展存储数据库。

`onboarding.detected_browsers[]` 的选定 Chrome 行返回 `extension_load`，`auth_sources.extension_load.chrome` 也提供此信息。状态包括 `persistent_path_present`、`cached_path_present`、`missing_cached_extension` 和 `unknown`，仅返回安全的路径类型、目录/manifest 存在性、缓存版本、配置数量及证据来源等字段。`source_binding_verified=false` 始终提示，Native Messaging 的扩展 UUID 与标准 Chrome 配置名没有可据此验证的对应关系。这个字段描述静态登记及文件存在性，不能证明浏览器正在运行扩展工作线程、脚本已经健康同步或网站登录有效。其他浏览器暂无该登记诊断。Chrome 缓存缺失会出现在 `next_action`，保留原有四种接入状态枚举。已有 `ready` 状态时，仅在一个已接入的 Chrome 来源且等待时间、距上次成功时间都至少达到同步等待限额时将状态更新为 `awaiting_extension`。近期成功同步的来源仍可使用。

0.1.10 对已选 Edge 的标准目录应用同一只读诊断及限制，结果还可出现在 `auth_sources.extension_load.edge`；不依据另一台机器的配置猜测该来源。若实际路径严格匹配当前已准备目录所属的版本-摘要父目录中另一个持久 Chromium 副本，存在时以 `retained_persistent` 表示该路径类型。其他未知、自定义或多配置情形仍返回 `unknown`。只有 Chrome 已有的具体缺失缓存超时提示继续参与刷新诊断；Edge 静态登记由调用者结合现场的原生消息结果判断。

Chromium 的 Native Messaging 清单限制稳定的扩展 Origin，Firefox 清单限制扩展 ID。Chrome、Edge、Firefox 和两个现代 360 产品使用不同的主机名。现代 360 的候选登记位置为当前用户 Chromium 与 Chrome Native MessagingHosts 键。共用脚本在 Chromium 上按检测到的产品尝试候选连接，启动器仍核对本次进程的浏览器祖先实际可执行路径，并限制单个消息的长度及等待时间。协议1的本机连接请求包含扩展 Origin、随机实例 UUID 和有限有效时间，不使用 HTTP 发放配对资料。扩展在初次启动时生成并保存独立 UUID，收到协议1的本机连接回执后保存该来源的信息。服务端按浏览器 ID 和实例 UUID 重用同一来源，并核对绑定信息，重试或扩展工作线程重启不会为同一实例重复创建来源。不同浏览器配置分别安装扩展，各自生成 UUID 和独立来源，不合并其他配置或容器。已有扩展私有存储中的旧配对继续使用。Firefox 临时加载和永久签名要求保留。Brave 当前不支持自动接入。

每个来源的DPAPI文件包含配对凭据、绑定扩展Origin及Cookie快照。HTTP接收端使用快照协议2，验证Origin/自定义扩展Origin、AES-GCM认证、来源启用状态、Host和大小，拒绝一般网页、错误来源及不合法记录。浏览器扩展通过cookies.getAll读取安装它的配置/容器，无需访问数据库、密码库或其他Windows账号路径。Cookie在扩展端按配对密钥派生AES-256-GCM密钥加密，AAD绑定来源ID与扩展Origin，接收端用Node标准库验证/解密，并以HMAC证明接收身份。配对密钥不放HTTP头或URL。时间窗、已见随机请求号及最后时间戳防止旧快照覆盖新登录。HTTP端口被其他程序占用时，传输仍保持加密。Windows DPAPI负责落盘加密。

新自动连接与旧配对共用快照协议2。来源停用状态保存在服务端，本机连接拒绝已停用来源。扩展私有存储另行保持暂停状态，扩展启动、定时同步或接收端恢复时不自动清除。用户明确要求启用或停用某来源后使用 `set_source_enabled`，扩展本身暂停时在扩展状态页恢复同步。暂停或停用保留旧快照。

接收端 `/health` 和原子写入的 `auth-runtime.json` 包含 `service`、`version`、`snapshot_protocol`、`port`、`pid` 和随机 `instance`。连接前在请求 health 的两侧读回 runtime 文件，现代接收服务须逐项一致且身份字段有效，至多三次采样。并发更换或身份持续不一致时返回 `AUTH_RUNTIME_CHANGED`，随后检查实际服务再恢复，避免将旧端口与新 PID 拼成一次成功连接。旧的协议2接收服务只有稳定的旧元数据时可继续兼容，`identity_verified=false` 明确其尚无现代接收实例身份验证。

## 逐来源导入验收

用户完成扩展安装后，插件在同一授权任务中有限查询连接状态，随后使用 `verify_sources` MCP 或 `main.py --json verify-sources` CLI，按独立来源逐个等待新的认证快照并导入各自的无头浏览器上下文，读回实际导入计数，再关闭该测试会话。新鲜快照、能力票据和会话环境分别创建，Cookie 不跨来源混用，结果仅返回来源 ID、名称、浏览器、状态、时间和无凭据计数等必要信息。无 Cookie、来源未接入或已停用时明确对应状态。`onboarding-status` 仅读回已记录验证状态，不启动导入测试或浏览器。已有当前版本回执可复用，明确复验时可用 `verify-sources --source-id ID --recheck`。

导入验收关注浏览器对新快照 Cookie 属性的实际接受和保存情况。测试成功不代表后续网站会接纳登录，站点仍可能要求额外认证。管理器将连接完成与导入验证分别显示；未完成逐来源验证时整体首装保持部分完成。

## 会话隔离与数据流

prepare_session分配随机创建票据（10分钟内首次使用）；new_session凭票据和稳定request_id分配随机session_id/session_key。票据属于当前调用方，不可跨对话共享。会话内启动独立Chromium BrowserServer进程、context和页面；CDP只由该实例连接产生，调用方不能传外部WebSocket地址。即使宿主多个对话共用一个MCP进程，相同人类请求名称也不合并会话。16活动/正在创建会话上限，不自动关闭其他对话。

`health` 只读检查当前 MCP 源码目录的必要运行文件及 Node/浏览器可用性，返回 `runtime_assets.available`、缺失文件的相对路径和 `session_creation_available`。若旧缓存被替换或运行文件为空，状态为 `reload_required`，准备新票据及真正新建会话返回 `BROWSER_RUNTIME_RELOAD_REQUIRED`。已有 worker 仍在运行时，原会话查询、关闭及同一票据和请求的成功创建回执仍可取回。使用当前已核验的安装包，在新聊天中重新加载或建立本聊天专属持久 stdio 连接后再创建新会话。

用户选定的source_id → 检查本机接收端 → 记录本次快照刷新时间与原版本 → 等待扩展下一份经认证的新采样 → DPAPI快照在接收账号内存解密 → stdin传到自有worker → 新context导入Cookie并读回实际记录 → 页面/网络操作。已配对源最多等40秒；首次未配对的新建会话短时等待后提示配置，刷新超时保留旧快照且不自动导入。重复的已创建会话请求在刷新前读取原创建结果。原配置不被控制或写回。浏览器内存状态、localStorage/IndexedDB、设备/SSO/验证码与服务端会话策略仍可能影响网站登录的可用性。

来源元数据新增 `last_success_age_seconds` 与 `pending_age_seconds`，仅在相应时间有效时返回秒数。新会话和验证仍完整执行有界的新快照采样，需要 revision 增长且采样时间不早于本次请求。Chrome 来源实际刷新超时后，再查询上述静态登记，最后重新读取来源以识别迟到但符合本次请求条件的快照。仍超时且登记指向已缺失的版本缓存时，在原 `LOGIN_SOURCE_REFRESH_TIMEOUT` 后附 `CHROME_DEFAULT_EXTENSION_PATH_MISSING`。`verify_sources` 对这个情况保留原错误代码及安全诊断标记，不保存偏好文件内容或实际登记路径。若确认该标准配置是用户选定的来源，恢复原扩展在持久目录的登记并重新同步验证即可。

接收端协议2沿用配对加密及签名回执，快照更新新增本地自增revision、采样时刻、原始Cookie数量、保留和跳过计数及容器标识；拒绝同一配对切换容器及范围不清的混合容器。逐行校验隔离错误，全部无效时保留旧快照。新版接收端检测已运行服务的协议版本；不兼容时明确要求重启正确服务，保留固定端口。来源端调用Cookie官方API的partitionKey:{}，保留来源属性及分区的hasCrossSiteAncestor。目标导入通过Playwright的domain/path组合保存精确作用域，未声明SameSite时保持原始声明状态，session无expiry；已过期Cookie均跳过。浏览器拒绝或调整逐批读回并返回无凭据的统计。参见[Chrome Cookie API](https://developer.chrome.com/docs/extensions/reference/api/cookies)、[Playwright BrowserContext](https://playwright.dev/docs/api/class-browsercontext)。

0.1.8 修复接收端 `valid_partition_key`（#28）。Chrome 官方 Cookie API 会在分区键中返回 `chrome://` 站点。新增分支直接匹配原始字符串，允许 `chrome://` 加 1 至 63 个 ASCII 字符的单标签主机名，首字符须为小写字母，末字符须为小写字母或数字，中间可包含小写字母、数字和连字符。端口、路径（包括尾斜杠）、用户信息、查询、片段、空白和控制字符等非规范形式继续拒绝。原 HTTP(S) 校验继续使用，分区对象仍按 `topLevelSite` 字符串和可选布尔值 `hasCrossSiteAncestor` 校验，其他字段及不支持的分区形式继续拒绝。接收端保留原分区值。现有 worker 将 `topLevelSite` 和祖先跨站标记传给 Playwright `addCookies`，读回时将两者与域、路径和名称一起作为 Cookie 标识。这一分支的作用限于 Cookie 分区元数据的校验与导入。来源扩展仍为 0.1.3，继续使用原协议、官方 API、权限和加密流程。独立会话中的导入及站点认证分别验收。

0.1.9 进一步允许 `chrome-extension://[a-p]{32}` 的原始字符串全匹配。扩展 ID 恰为 32 个 ASCII 小写字符 `a` 至 `p`，尾斜杠、路径、端口、用户信息、查询、片段、空白、控制字符及其他非规范形式仍拒绝。该分支也只接纳已有认证快照中的分区元数据。原 HTTP(S) 与 `chrome://` 校验，以及 worker 的分区字段映射、精确标识和读回机制沿用。

凭据、来源和加密抓包在%LOCALAPPDATA%/CodexToolbox/isolated-browser；各MCP命名空间的会话产物在sessions/<namespace>/<session>。不做自动清理或Git发布。下载与DOM等产物仍可能含用户资料，默认私有处理。

## 功能接口

health/setup/prepare_browser_connections/auth_sources/sync_source/verify_sources/set_source_enabled；prepare_session/new_session/session_status/close_session；action（页面、定位器、表单、文件、对话框）、snapshot（包括frame_id与各框架DOM）、screenshot、evaluate；devtools/devtools_subscribe/devtools_events；network/console；download_url（URL或本会话network_id）/save_response/downloads/export_capture；media_streams/download_stream；search_addons/prepare_addon/list_addons/load_extension/unload_extension/open_extension/load_userscript/remove_userscript，共34工具。

所有会话操作带session_id/session_key；涉及效果的动作带request_id，不能因HTTP/MCP超时换ID重复操作。操作记录先写executing摘要，再写completed或unknown；不落输入密码、原消息或原始响应。并发同请求共享原Promise，参数变化冲突。worker/宿主断开时不恢复旧动作，只保留产物和事实状态。

示例流程：health → 用户已配对时auth_sources → prepare_session → new_session(ticket,request_id,source_id可选) → action(navigate) → snapshot/network → 所需交互或调试/下载 → 核对实际结果 → close_session。操作45秒、RPC60秒有截止；长下载后台进行并提供状态；超时未完成不冒称成功。取消优先于被卡住的页面操作。

`action` 的 `upload` 需要 `selector`（文件 input）、存在且有权上传的 `files`，可选 `trigger_selector`（应用打开文件选择器的按钮）。无触发定位器时使用 Playwright 的 `setInputFiles`。有触发定位器时先订阅原生 `filechooser`，同一次 action 点击按钮，核验选择器的 frame、input 元素身份后使用 `chooser.setFiles`。点击失败、事件未出现或输入不匹配均明确报错，选择中途发生错误时报告 `UPLOAD_SELECTION_UNCERTAIN`，先读回业务队列再考虑后续步骤。两种方式成功时只报告 `selection_completed` 及请求文件数，`queue_state` 和 `delivery_state` 为 `unverified`，须依据网站待发队列、网络或实际送达回执核对。页面可能已经消费并清空文件输入，不能仅靠此 input 判断上传结果。

## 调试和下载范围

普通CDP命令自动选择page/browser连接，可用target=page/browser明确选择；只能控制同一自有进程。通过Domain.method和事件订阅读取浏览器实际支持的DOM/CSS/Runtime/Network/Debugger/Profiler/Storage/Tracing等，不捆绑某版本DevTools UI。WebSocket与SSE独立记录；service worker、缓存和长流等需按实际协议定位，不保证所有环境每字节都可见。

默认JSON/HAR掩码常见认证字段；raw=true从可用记录生成DPAPI加密JSON文件，工具只返回文件与加密label。本机程序可用browserkit.state.seal(path.read_bytes(), label, True)解密，不将认证数据粘到聊天或Git。截图/DOM/下载属于私有任务产物，并不等于已脱敏可公开。

单body16MiB、总body256MiB、内存最多10000请求及1000订阅事件，列表分页，超限/缺失明确标注。流式下载不受这个body上限；45秒空闲、1小时总时间有界，持续更新字节数。HTTP206标记partial及Content-Range；exe和包文件与普通媒体一样可保存，不执行。跨源重定向丢弃旧Bearer，每个URL重新按Cookie域匹配；授权失败如实返回。save_response不重放POST。分片/播放清单/MediaSource不自动冒称完整媒体，无DRM、付费墙、密钥保护或系统权限绕过。

## 接入和验收边界

0.1.1可选enable_extensions：Playwright官方launchPersistentContext在会话专属profile启动独立进程，以私有调试pipe调用Extensions.loadUnpacked/getExtensions/uninstall；仅该实例启用--enable-unsafe-extension-debugging，保留chromiumSandbox，不修改系统策略。默认非扩展会话继续BrowserServer+newContext。上下文关闭清理进程，输出/配置保留，不跨会话共享扩展状态。

browserkit/addons.py在不执行源码的情况下搜索公开库、检查下载/ZIP/目录/CRX3及脚本元数据；CRX3校验使用Node标准crypto，核对签名密钥哈希和商店ID。安全解包、数量/体积限制、固定摘要与持久请求回执防止重复操作和未察觉变化。addons.cjs在会话内复制后再核对摘要，通过官方CDP加载；DOM脚本只注册浏览器代码，不给脚本Node或主机文件桥接。完整第三方管理器不随包分发，复杂GM接口不能由内置轻量执行器替代。

media.cjs将实际播放器及网络资源映射为会话内stream_id，HLS递归选择变体/音轨/字幕，DASH经本地Python标准库mpd.py解析。清单不执行脚本或XML外部实体；禁止跟随密钥，自动抓取只在当前清单及已观察媒体来源复用认证，私网目标须匹配浏览器观察的服务器IP，DNS查找后固定本次连接地址。分片/初始化/字节范围写入安全哈希文件名，离线清单不保留外部URL。每轨默认最多1000片、可设最高5000，文件总量及1小时总截止防止无界直播循环。live_snapshot/truncated明确区分完整点播；DASH复杂动态时间轴无法定位时失败而不猜URL。

可选本机FFmpeg仅处理生成的离线清单，协议限制file/pipe/data、禁止覆盖、120秒截止，未配置则不安装。普通HTTP下载/清单抓取可能与浏览器代理或TLS身份不同，不保证所有受设备绑定网站兼容。程序化授权与平台强制手势分开：包内没有额外人工授权对话框；配置输入、浏览器安装权限和网站认证不是可由插件声明免除的步骤。

首次使用在对话中选择实际检测到、支持接入的浏览器，准备后在有权使用的每个目标配置内按浏览器要求安装扩展，接入和同步随后自动完成。准备操作仅更新明确所选的当前用户 Native Messaging 主机，扩展安装与权限授予通过浏览器正常入口完成。Firefox、现代 360 为实验性来源，需要实机验收，Firefox 长期使用仍需官方签名。传统 360 极速浏览器与 Brave 暂未支持自动接入。浏览器进程及存储相互独立，并使用正常 Chromium sandbox。操作系统用户隔离、容器或虚拟机不在此插件实现范围内。

已完成的 Chrome/Edge 临时浏览器配置、本地HTTP/WS合成数据及本批 Native Messaging 接入验收范围见VALIDATION.json和IMPORT_REVIEW.md。日常个人配置、真实目标网站及Firefox永久签名流程需按实际环境验收。插件登记、扩展就绪以及Codex当前会话工具加载分别核对。通过工具库管理器安装后，组件就绪待处理返回部分完成；独立 Codex 安装由本包 onboarding Skill 提供首次引导，宿主未触发时在首次使用补做。

Chrome来源扩展manifest.key是用于保持ID稳定的公开SPKI，不含私钥；不会因插件版本目录改变而自动更换来源扩展ID。Firefox长期使用仍需签名。
