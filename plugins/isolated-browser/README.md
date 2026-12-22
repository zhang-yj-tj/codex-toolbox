# 我的隔离浏览器 0.1.12

按用户选定的浏览器配置复用登录。网站诊断按可注册主域归组，同主域的不同子域不作为不同登录来源；Cookie自身的主机、域、路径、Secure和分区范围保持原样。

导入结果新增实际属性读回计数；`cookie_scope` 只读核对当前受管页面的主域、各子域Cookie汇总和当前URL适用范围，不输出Cookie名/值或全站域名列表、不发额外网络请求。固定离线Public Suffix List包含ICANN和PRIVATE规则，支持co.uk、多租户私有后缀、通配与例外、IDNA；它不决定网站是否已登录，也不证明CHIPS已在实际请求传输。不安装或更新浏览器扩展即可使用本版核心工具；已有持久扩展和配对保持。

## 既有功能与历史说明

# isolated-browser 0.1.11

普通会话关闭改为先关闭真正拥有的BrowserServer并等待进程正常退出；5秒仍未完成或失败才强制终止。并发关闭共享同一结果，确认进程清理并保存HAR后才报告closed。原挂起页面、另一会话不受影响与强杀兜底已用真实Chrome验收；不改8秒测试阈值。另一台电脑的个人Edge首次接入仍需现场验收。

## 既有功能与历史说明

改进 Windows Edge/Chrome 原生消息首次接入（#28）。状态分别记录已选浏览器、当前 Windows 用户的 Native Messaging 登记、编译启动器绑定、首次已登记来源与首次已同步来源。准备时保存实际绑定的 Python 和插件入口；通过另一 Python 入口读取同一登记时，不再因探测进程的解释器路径与绑定解释器不同而误判。新扩展 0.1.4 的状态页显示固定错误代码和按浏览器候选的连接尝试，区分未找到主机、访问被拒、主机启动/通信、连接子进程和接收器故障。当前连接正常的旧扩展 0.1.3、加密协议与来源配对继续兼容。

先在发生故障的实际 Windows 用户和插件入口读取 `health` 或 `onboarding-status`。已选择的浏览器仍使用原选择，按具体 `native_diagnostic` 核对本机连接端；必要时在已授权范围内重新准备。`context` 的 HOME 和注册账号指纹用于判断 CLI/MCP 是否处于同一本机配置，不能代替该用户的实际首次接入和独立导入。另一电脑或沙箱账号的检测结果只代表各自环境。已准备的扩展 0.1.4 在原目标配置通过浏览器支持的方式加载后，可查看新诊断。正常同步的既有配置无需为了本次诊断重配或重新加载。

# isolated-browser 0.1.9（历史）

改进 Chrome 登录来源的同步超时诊断。Chrome 可能仍登记着已在插件升级时清理的旧缓存目录，即使本机已准备好持久扩展目录且接收器正在运行，扩展仍可能无法同步。现在可以在已选 Chrome 的状态中查看浏览器实际登记的目录类型和是否存在，以及来源最近同步和等待时间。登记检查适用于当前 Windows 用户的标准 Chrome 配置，是只读的静态诊断；当前来源是否在线仍以新认证快照为准。

正常同步继续等待新的认证快照。确实超时且发现标准配置登记的旧缓存扩展已缺失时，报告 `LOGIN_SOURCE_REFRESH_TIMEOUT` 并附 `CHROME_DEFAULT_EXTENSION_PATH_MISSING`。若该配置确实是用户选定的来源，通过原配置的扩展管理页加载插件提供的持久目录，保留扩展 ID、存储和已有配对。来源扩展仍为 0.1.3，已使用持久目录并正常同步的配置可直接沿用。其他浏览器尚无同类登记诊断。实测范围见 [验证记录](VALIDATION.json)。

恢复同步后，新的认证快照还出现扩展站点的分区 Cookie。0.1.9 补充接收 `chrome-extension://` 加 32 个 `a` 至 `p` 小写字母的规范扩展站点分区键，保留原站点、祖先跨站标记及读回计数。该项校验只用于 Cookie 分区元数据。

# isolated-browser 0.1.8（历史）

修复 Chrome 登录来源的分区 Cookie 接收校验（#28）。官方 Cookie API 返回的分区键可能包含 `chrome://` 加合法单标签主机名的规范站点。接收端保留原 `topLevelSite` 和 `hasCrossSiteAncestor`，按原分区导入独立会话并读回实际记录。不合法或尚不支持的分区键仍计入 `unsupported_partition_key`。扩展继续使用 0.1.3，已有扩展及配对可直接复用。更新接收端后，用选定来源的新快照验证实际导入即可。各项实测范围见 [验证记录](VALIDATION.json)。

# isolated-browser 0.1.7（历史）

登录来源扩展升级至 0.1.3。`extension/` 是唯一 JavaScript/HTML 实现，准备时按浏览器生成适用的 manifest。Chrome、Edge 和现代 360 浏览器共享 Chromium 包（Manifest V3，内核至少 120）。Firefox 使用同一脚本和页面的 Gecko 包（140+）。具体兼容性和安装步骤见下文。

该版本修复上传时的原生文件选择器（#25）、已加载 MCP 的运行文件丢失诊断（#29）和登录接收服务身份读回（#31）。上传回执中的 `selection_completed` 只表示浏览器完成文件选择，应用入队和实际送达需独立核实。`health.state=reload_required` 表示当前已加载包的必要运行文件缺失，新建会话不可用。接收服务更换过程中若无法取得一致身份，报告 `AUTH_RUNTIME_CHANGED` 并保留原连接和快照。各项实测范围见 [验证记录](VALIDATION.json)。

# isolated-browser 0.1.6 首次扩展配置与自动接入（历史）

首次安装时，插件在 Codex 对话中列出检测到的常用浏览器，由用户选择一个或多个。准备完成后，插件在对话中给出各浏览器的扩展安装目录。在选定配置中安装登录来源扩展 0.1.2，扩展通过 Native Messaging 自动连接并同步，无需填写配对资料。安装后插件逐个验证来源的 Cookie 导入，分别报告实际连接及导入结果。工具库管理器同时保留原生插件登记状态。

Windows 本机的 .NET Framework C# 编译器用于准备无控制台的连接程序，无额外下载或编译环境安装步骤。扩展文件按版本和摘要保存在隔离浏览器私有 HOME 内，更新 Codex 插件时可以保留原扩展目录和已授权来源。若本机连接程序仍指向旧插件入口，使用已保存的浏览器选择重新准备即可。

# isolated-browser 0.1.5：Cookie 登录导入

Chrome/Edge 来源扩展 0.1.1 修复了分区Cookie读取、容器范围、后台定时同步状态及首次配对反馈。新建带登录来源的会话等待最多40秒的新认证采样，未联机或待配对直接给明确状态。Playwright 导入保留精确域/路径、会话属性、SameSite及分区标志，返回接收、跳过、过期和浏览器实际导入数量。旧扩展应在浏览器扩展管理中重新加载新版；原有配对保留。接收端使用协议2，若旧端仍运行则报告需重启。

# isolated-browser 0.1.4：自动启动不抢前台（历史）

该版本引入无前台交互入口。0.1.6 起首次配置改为在对话中完成，无独立设置窗口。

# isolated-browser 0.1.3

普通打开网页、阅读、导航、表单、点击和截图也默认优先本插件；业务专用接口、明确指定已有浏览器/标签页和具体不支持能力仍按实际选择。公开网页无需先配对或登录；已授权操作不重复审批。

本次改变发现与使用说明，未扩大底层后台控制能力，也不保证旧聊天自动热加载。详见 IMPORT_REVIEW.md。

# isolated-browser 0.1.2

Issue #7：CDP 指标同步到 Playwright 并在截图后恢复；清除还原原视口，其他页面/会话不变。 真实与隔离验收范围见仓库 docs/open-issues-20261217.md；市场发布不等于本机已安装或当前会话加载。

# 我的隔离浏览器 0.1.1

本地Codex插件提供MCP工具和两份可自动发现的Skill。运行前提Python3.11+标准库、Node20+、已有Chrome/Edge；Apache-2.0的固定Playwright-core 1.66.0原包随源码提供，无npm/pip安装步骤、云端服务或第三方收费接口。

每个对话先领取自己的随机创建票据，随后建立独立Chromium进程和上下文；标签页、Cookie、缓存、localStorage和关闭均按会话分离。票据/能力不能在不同对话共享，即使双方用了相同请求名称也不会合并。网站账号在服务端的变更仍可能影响其他使用同一账号的会话，这不是操作系统安全沙箱。

## 登录复用

1. 在对话中选择有权接入且已检测到的浏览器，可选择一个或多个。插件仅准备实际选定的浏览器，将各个已准备的持久扩展目录发给用户。
2. 在选定配置中打开对应浏览器的扩展管理入口，使用插件返回的 `extension_path` 安装扩展。每个需要复用的浏览器配置分别安装一次。按下表的版本、入口和浏览器权限要求操作。
3. 安装后扩展自动接入本机接收服务，在 Cookie 变化或定时任务中同步。可在扩展图标打开的状态页查看首次同步及立即同步。扩展连接后无需手动填写端口、密钥或配对 JSON。
4. 回到对话告知安装完成，插件有限等待所选来源接入，逐个尝试在独立无头会话中导入新 Cookie 并读回实际结果，然后关闭测试会话。成功、部分导入、失败、无 Cookie 或等待扩展接入分别报告。导入通过不能证明目标网站的实际登录成功。

| 登录来源 | 扩展及安装入口 | 兼容状态 |
|---|---|---|
| Chrome (`chrome`) | Chromium 包，`chrome://extensions`，开启开发者模式并加载已解压扩展 | Chromium 120+ / Manifest V3 |
| Edge (`edge`) | 同一 Chromium 包，`edge://extensions`，开启开发者模式并加载已解压扩展 | Chromium 120+ / Manifest V3 |
| Firefox (`firefox`) | 生成的 Gecko 包，在 `about:debugging` 临时加载 manifest.json，重启需重新加载，永久安装需签名 | Gecko 140+，原生连接尚无实机验收，实验性 |
| 360 安全浏览器 (`360se`) / 360 极速浏览器 X (`360chromex`) | 同一 Chromium 包，可尝试 `chrome://extensions`，开启开发者模式并加载已解压扩展 | 仅现代 Chromium 120+ / Manifest V3，原生连接尚无实机验收，实验性 |
| 传统 360 极速浏览器 (`360chrome`) / Brave | 暂未提供自动接入 | 传统 360 内核兼容性无法确认 |

浏览器自身的扩展安装及权限步骤、网站认证仍需完成。扩展通过浏览器官方 Cookie API 读取其配置中已授权的域，不读取密码库、其他 Windows 账号的资料，也不绕过 App-Bound Encryption 或浏览器权限。其他账号须在各自配置中分别登录和授权。Cookie 以外的设备绑定、SSO、验证码、localStorage/IndexedDB 或通行密钥状态可能影响目标网站登录。

首次自动接入为每份扩展的独立浏览器配置生成随机 UUID，按浏览器和 UUID 重用相同来源，多个配置之间不合并。已有扩展保留的旧配对继续使用。认证快照传输使用 AES-GCM 加密和 HMAC 接收端身份回执，落盘使用 DPAPI。Native Messaging 只向当前授权扩展返回本机连接资料，即使端口被别的程序占用，HTTP 同步也不会发送明文 Cookie 或配对密钥。30 秒周期及 Cookie 变化后自动同步，离线或超时保留上次快照并显示时间，新会话等待新认证快照。扩展状态页可以暂停同步和主动恢复。用户也可在对话中明确要求停用或启用来源，插件用 `set_source_enabled` 处理。暂停及服务端停用状态会持久保存，均不会自动恢复，旧快照保留。

升级后先读取 `onboarding-status` 的 `selected_browsers`，原来已准备的浏览器需要恢复连接端时继续使用原选择。重新准备后，插件在对话中列出需要使用的持久目录和扩展状态。核对当前实际登记的扩展目录，避免从可能随插件升级清理的版本缓存加载。已登记正确持久目录且成功同步时可直接沿用；登记路径错误或已缺失时按对应浏览器的扩展管理页操作，保留旧来源及原配置。浏览器若生成独立扩展实例会建立独立来源。

## 页面、网络与资源

- 页面导航/交互、iframe结构及操作、完整DOM、可访问性结构、截图、页面JS与结构化数据。
- HTTP/HTTPS请求/响应/POST与可用body、控制台、WebSocket、SSE、CDP命令及事件订阅、JSON/HAR导出。
- 协议发到本会话拥有的浏览器，支持其实际CDP域，如DOM/CSS/Network/Runtime/Debugger/Profiler/Storage等；并非每个浏览器版本或DevTools界面项都已实测。
- 任意文件类型的授权HTTP(S)下载，包括媒体、exe、zip和安装构件。浏览器原生下载和后台流式下载均保存文件，不执行；跨源不转发原Bearer，可用network_id下载签名URL而不暴露签名。save_response保存已捕获body，不重放POST。
- 完整敏感抓包以当前Windows用户DPAPI加密JSON保存，普通输出掩码认证字段。DOM/下载等私密产物可能含用户数据，不自动提交Git或上传。

文件上传使用 `action(action="upload", selector, files, request_id, ...)`。普通文件输入可直接设置文件。网站通过独立按钮打开原生选择器时，还应传 `trigger_selector`，同一次调用先等待原生 `filechooser` 再点击按钮，核对选择器属于指定输入及 frame 后设置文件。遇到超时或不确定回执先检查原请求及网页状态。上传成功回执只有 `upload.state=selection_completed`，`queue_state` 与 `delivery_state` 初始为 `unverified`。网站可能在选完后清空 input，因此需要从待发送队列、实际请求和送达回执核实业务进度。

抓的是隔离浏览器的开发者协议信息，不是机器上所有进程的TCP/UDP。最多保留10000条请求、单body默认16MiB、body总缓存256MiB，超限/不可用明确标记；流式下载不按文件扩展名或该body缓存上限截断。CDP事件、WebSocket/SSE有独立日志，事件内存窗口1000条。长流、缓存、服务工作线程和浏览器协议支持可能限制可见信息；可以按需用CDP定位，不能承诺捕获任何环境的所有字节。

服务器401/403、DRM、未提供的资源不会被绕过。206下载标记partial，分片/播放清单不等于完整影片；不执行下载程序，不下载解密密钥或自动安装媒体工具。

## 正在播放的视频流

media_streams直接列出video/audio当前地址、播放进度和状态，并结合实际网络请求识别直链、HLS主清单/清晰度/音轨、DASH表示和初始化/媒体分片。blob/MediaSource关联底层请求；签名查询不输出到聊天，后续使用本会话stream_id。

download_stream异步保存选定的未加密流：HLS选择清晰度、音轨和字幕，DASH解析常用SegmentTemplate、Timeline、SegmentList和单文件结构，重写为本地清单及安全文件名，保留初始化和分片。复用本上下文Cookie/已观察认证；自动清单中的新内网目标必须已经是当前浏览器观察到的媒体来源，不向无关来源带出凭据。

直播只保存当前有限窗口，返回live_snapshot；达到max_segments会标记truncated，均不冒称完整点播。复杂或不能解析的动态DASH明确报错，可继续保存已观察到的单个分片。可选remux=true仅使用本机已有FFmpeg流复制合并MP4，不下载安装；只有成功时返回mp4_path，缺失/失败时保留原清单和分片。支持ISOLATED_BROWSER_FFMPEG指定已有程序路径。该下载器采用本机HTTP连接，站点代理、TLS指纹、临时签名和设备认证可能影响兼容性，需要在目标网站验收；不承诺任意网站的视频均可合并。

## 扩展库、用户指定扩展与脚本

search_addons返回Chrome官方扩展商店、Greasy Fork的实际候选名称/简介/链接；搜索不自动安装。用户已指定内容时，prepare_addon检查固定源码、权限、脚本匹配范围和依赖，再加载到当前对话的独立会话，不增加例行确认。支持解包目录、ZIP、已验签CRX3、Chrome商店ID/URL及脚本文件/URL；新版本需重新准备，不自动跟随远端更新。

扩展会话用enable_extensions=true创建，采用独立持久配置和仅该实例的官方开发者协议开关，保持Chromium沙箱；支持加载、列出、打开弹窗/选项和卸载。不会改变个人浏览器、注册表或企业策略。默认普通会话维持原隔离方式；从普通会话转用扩展时另建会话并保留旧会话，不暗中迁移未保存状态。

内置脚本执行器支持普通DOM JS、网址匹配/排除、运行时机、GM addStyle/log/info。原始JS必须明确matches；其他GM接口或远程依赖明确拒绝并需真实、用户选定的Tampermonkey/Violentmonkey等管理器，不忽略声明、不冒称完整油猴兼容。管理器的真实UI导入、原生权限/脚本开关及账号流程依其实际行为处理；本版未验收全部第三方管理器。移除脚本停止后续注入，既有页面改动/定时器需通过重载或关闭结束。详见[操作流程](skills/browse-isolated/references/addons.md)。

## 启动与验收

`main.py --json setup` 与 MCP `setup` 只返回对话式引导、已检测浏览器及接入状态。以下命令在已核验插件包入口执行，默认使用实际插件 HOME，或按需传入 `--home`。

```powershell
python -B main.py --json health
python -B main.py --json onboarding-status
python -B main.py --json prepare-native --browser chrome --browser edge
python -B main.py --json verify-sources
```

前两项只读检查环境和接入状态。第三项示例仅用于已经选定 Chrome、Edge 的配置或修复任务，准备所选浏览器的当前用户 Native Messaging 主机和持久扩展文件，首次也可用 MCP `prepare_browser_connections` 代为准备。更新后根据已保存的浏览器选择执行准备，不自动增加其他浏览器。第四项在扩展安装后由插件自动逐个验证来源，MCP 对应 `verify_sources`，已有当前版本的验证回执可复用。可在需要时指定来源或重新验证。扩展安装和首次权限依浏览器实际流程完成。`selection_required`、`awaiting_extension`、`browser_unavailable` 均表示扩展接入尚未就绪，`state=ready` 表示选定来源完成首次认证同步或已有旧配对来源。独立的 `verification` 报告 Cookie 导入验证状态，两项均就绪才完成首装验收，新会话仍读取实时快照。

Codex通过main.py --stdio调用。先prepare_session，再new_session，后续每个操作带自己的session_id/session_key，写操作使用稳定request_id。超时查原状态，不盲目重发；close_session可优先终止该会话并保留文件。

`health` 同时检查当前包的必要运行文件、Node 和浏览器。`state=reload_required`、`runtime_assets.available=false` 或 `BROWSER_RUNTIME_RELOAD_REQUIRED` 表示旧 MCP 进程引用的包已缺文件。已经运行的原会话可在原进程仍可用时查询、关闭，已成功创建的同一票据和请求也可读回。新建会话使用新聊天加载当前已核验的安装包，或连接该安装包 `mcp.json` 声明的持久 `python -B main.py --stdio` 入口，保有本聊天独立能力。若接收服务回执 `AUTH_RUNTIME_CHANGED`，检查原服务身份和端口后再恢复；旧协议 2 接收服务若只具备稳定的旧元数据，会明确提供 `identity_verified=false`。

固定包和本机Chrome上的合成HTTP/WS测试已覆盖并发进程、登录快照/存储/关闭隔离、相同名称不同票据、来源加密/Origin限制、网络/CDP/DOM/截图、任意文件类型及重复提交/下载。实际个人浏览器扩展安装、真实站点登录迁移、Firefox签名与宿主原生安装仍待首次使用验收；测试不读取真实Cookie或更改本机配置。详细来源和断点见UPSTREAM.json、IMPORT_REVIEW.md。

同一MCP最多16个活动或正在创建的独立浏览器，达到上限时需关闭自己不再使用的会话，不会自动关闭其他对话。详见[设计与接口](DESIGN.md)。

Chrome与Edge的临时配置测试覆盖实际播放的视频、HLS本地MP4合并、DASH分片、直播窗口、下载去重及清单目标边界。本批 Native Messaging 接入的实测范围见VALIDATION.json 和 IMPORT_REVIEW.md。日常个人配置与目标网站登录仍需按所选来源验收。市场发布与本机安装分别报告，直接由官方 Codex 安装时使用本包的 onboarding Skill 完成首装引导。宿主未触发该 Skill，可在首次使用时补做。

## 自动化静默启动

首次配置在对话中完成。`setup`、`onboarding-status` 只读，返回实际安装目录、浏览器及验证状态，不创建设置窗口或启动浏览器。编译器及 Native Messaging 连接程序以无窗口方式启动，逐来源 Cookie 导入测试使用独立无头浏览器。浏览器内部的扩展加载和权限操作依其实际行为。配对资料通过扩展与本机连接程序交换，仅在扩展私有存储及本机加密状态中使用，密码和配对资料不放进聊天或命令参数。官方 OAuth、文件选择、UAC 等需要用户处理的机制继续适用。
