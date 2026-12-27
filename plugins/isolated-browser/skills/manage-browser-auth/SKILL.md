---
name: manage-browser-auth
description: Guide the user in conversation to select browsers on first installation, give the actual extension paths, verify each authorized cookie source after automatic connection, and manage source status and browser/Node readiness.
---

# 选择和管理登录来源

扩展 0.1.5 的工具栏图标直接显示同步弹窗，扩展选项页仍可用。升级或重新加载 0.1.4 及后续版本不再把未配对配置误设为停用。已保存停用状态的配置保留原选择，可在弹窗点“恢复并同步”。同一图标仍只打开旧选项页时，核对浏览器实际加载的持久目录和扩展版本。不要卸载或清空配对。使用全新快照和独立会话读回验收。

用 `onboarding-status` 对照已选浏览器的 `extension_load.registered_extension_version` 和 `prepared_extension_version`。前者只说明登记目录与其清单版本一致，缺失表示无法确认。无来源且登记版本较旧时，告知用户通过浏览器支持的加载步骤选择新持久目录。只点重新加载会沿用旧目录。原来源工作正常时保留既有连接，不因静态版本差异要求降级或重配。

已加载正确版本仍报 `NATIVE_HOST_NOT_FOUND` 时，检查 `native_diagnostic`。Windows 应用包内看到的登记可能与桌面浏览器不同。插件在应用包缓存目录下通过 Windows 的 StdRegProv 独立核对当前用户的桌面登记。遇到 `desktop_registration_missing`，在已授权的安装或修复范围内为原来选择的浏览器执行准备并读回。`desktop_registration_conflict` 或 `desktop_registration_unreadable` 需要检查登记归属或访问条件，不覆盖、不自行更改权限。

若来源已登记但仍没有快照，另查接收器和 Node.js 运行时。准备时验证 Node.js 20+ 的本地路径和版本，启动器只向本次子进程提供 `ISOLATED_BROWSER_NODE`。发现 `launcher_node_missing`、`launcher_node_binding_invalid` 或旧启动器绑定变化时，核对当前安装入口和可用运行时后重新准备。接收器可能早于本次修复启动，按下文规则核实归属再交接。使用 `verify-sources --recheck` 验证新快照和独立读回，不输出凭据。

安装引导入口为插件根 `main.py`（本文件相对路径 `../../main.py`）。所有本机引导都在对话中完成。需要 Python3.11+、Node20+及已有 Chrome/Edge 作为独立浏览环境，登录来源自动接入使用 Windows DPAPI 和本机 .NET Framework C# 编译工具。Playwright固定原包随插件提供，校验后解包，无需npm/pip安装。发布或开发不代表已安装，禁止为测试操作真实个人配置。

## 首次安装与更新

1. 首次安装后读取已核验插件的 `health`、MCP `setup`、`main.py --json onboarding-status` 或工具库管理器返回的 `browser_onboarding`。核对 `state`、`detected_browsers`、`selected_browsers`、扩展版本、已连接来源数及 `verification`。原生登记、本会话工具加载、扩展连接和实际导入验证分别核对。0.1.10 另提供 `selection_required`、`preparation_required`、每浏览器的 `native_diagnostic` 和 `registered_sources_count`，区分缺少选择、原选择待准备、已登记独立来源与已同步来源。若 CLI/MCP 状态不一致，核对实际版本、同一 HOME 及 Windows 当前账号；`context` 的 `home_fingerprint` 与 `registry_account_fingerprint` 仅用于比较执行环境，`health` 在状态无法读取时另返回 `onboarding_context`（如果可取得）。其他电脑或沙箱账号的状态不能代替发生故障的目标电脑。若 Codex 宿主没有执行 manifest 声明的 onboarding Skill，在首次使用时补做。
2. 尚未选择时，在对话中列出实际检测到、已安装且支持的常用浏览器，询问用户需要哪一个或多个。已明确选择的浏览器直接沿用。调用 `prepare_browser_connections(browsers)` 或在已核验插件包内运行 `python -B main.py --json prepare-native --browser chrome --browser edge` 这样的参数组合，仅传入用户实际选择的 ID。更新或修复按已保存 `selected_browsers` 重新准备新安装入口，已有来源和原选择继续使用，无需重新挑选或自动加入未选浏览器。逐条核对 `results`，编译器、未知注册冲突或检测失败按实际情况报告；单独查询和 verify 不触发准备操作。
3. 在对话中列出每个已准备浏览器返回的实际 `extension_path`（绝对路径）和安装步骤。Chrome 用 `chrome://extensions`，Edge 用 `edge://extensions`，开启开发者模式并通过“加载已解压的扩展”选择该目录。现代 360 安全浏览器 (`360se`) 和 360 极速浏览器 X (`360chromex`) 也使用相同的 Chromium 扩展，可尝试 `chrome://extensions`，需 Manifest V3 和 Chromium 120+。这两个 360 来源仍属实验性，原生接入尚未实机验证。Firefox（实验性，140+）用 `about:debugging` 临时加载生成的 Gecko 包 manifest.json，浏览器重启后需要重新加载，长期安装要求签名发布。传统 360 极速浏览器 (`360chrome`) 和 Brave 暂未支持自动接入。对应配置的浏览器权限及安装手势按平台实际要求处理。保留浏览器安全策略、Preferences 和签名限制。
4. 扩展自动获得本机连接资料、登记独立来源并提交第一次认证快照，无需填写端口、密钥或复制配对 JSON。用户告知安装完成后，检查各选定浏览器的接入状态和 `auth_sources`，可对尚未出现的来源短时有限重查。调用 `verify_sources` MCP 或 `python -B main.py --json verify-sources`，插件逐个获取来源新认证快照、导入独立无头浏览器上下文、读回实际 Cookie 计数并关闭对应测试会话。已有当前版本验证回执自动复用。无需逐项请用户配置或批准导入验证。逐浏览器和逐来源报告通过、部分导入、失败、无 Cookie、等待接入等实际情况，不混用不同来源的 Cookie，不声称 Cookie 计数证明站点登录成功。若来源尚未接入或没有 Cookie，直接报告当前待处理状态。最后再读取 `onboarding-status` 或工具库管理器 verify 核对 `verification`。连接 `state=ready` 只表示已有首次认证同步，整体首装要同时完成独立的 Cookie 导入验证。

准备命令在当前用户下只注册选定浏览器的 Native Messaging 主机和持久扩展目录，使用本机 `.NET Framework csc.exe` 编译，无额外下载。`extension/` 是唯一源码，准备操作按浏览器生成适用的 manifest，Chrome、Edge、现代 360 共享同一 Chromium 路径，Firefox 生成 Gecko manifest 并共享脚本和选项页。扩展文件按版本和摘要保存在隔离浏览器私有 HOME，浏览器使用返回的实际 `extension_path`，避免加载可能随 Codex 插件升级清理的版本缓存。升级时核对目标配置实际登记的加载路径，必要时对状态里原来的浏览器选择重新准备，使启动器绑定当前已安装入口，按浏览器支持的方式恢复持久目录并保留已有来源。自定义 HOME 仅传入插件实际使用的本地路径。

更新会替换旧缓存时，也要交接仍引用旧目录的接收服务。先核对保存的接收实例、实际启动脚本和参数、同一 Windows 用户及进程启动时间，再在已授权更新中停止这个已核验实例；保留来源、配置和固定端口，新版本安装核验后通过其接收入口恢复。不能仅凭旧 `/health` 的协议兼容就认定其运行文件仍存在，也不能只依据 PID 文件停进程。不能核实身份时报告技术限制，保留数据，不操作其他聊天或用户进程。

## 已接入来源与同步

同一扩展实例使用持久保存的随机 UUID，按浏览器和 UUID 登记及复用独立来源。多个浏览器配置分别安装扩展，各自的来源不能合并。旧版扩展中已有的配对保留并继续同步。来源端只通过浏览器官方 Cookie API 读取所选配置和容器，容器混合或发生变化时报告，Cookie可见域由浏览器实际授权决定。其他 Windows 用户须在其登录的浏览器分别明确授权，不借管理员权限绕过其加密或浏览器权限。

Native Messaging 协议1只负责受授权扩展的本机连接，扩展将配对资料存入私有存储。HTTP 快照协议2沿用 AES-GCM 加密和 HMAC 接收端回执，落盘由当前 Windows 账号 DPAPI 加密。配对密钥不放 HTTP 凭据，快照仅发送至127.0.0.1。不得将密码、Cookie 或配对资料粘贴进聊天、命令参数或源码。

扩展按 Cookie 变化和30秒周期进行同步。`auth_sources` 列出来源名称、首次配对或刷新状态、数量、跳过原因、启用状态及最后同步时间。后续 `sync_source` 和带 `source_id` 的新会话等待新认证快照，最长40秒，已配对的来源同步无需逐次审批。超时、停用或尚未接入明确报错，旧快照保留供诊断，创建会话不使用旧登录。扩展状态页显示实际同步时间、接收及跳过数量、错误，并提供立即同步、暂停和主动恢复。用户明确要求启停某来源时调用 `set_source_enabled(source_id, enabled)`，CLI 对应 `source-enable --source-id ID` 或 `source-disable --source-id ID`，原数据和现有独立会话保留。扩展暂停在重启及定时任务中保持，服务端停用也不会被连接动作自动解除。

0.1.9 新增 `auth_sources` 的 `last_success_age_seconds` 与 `pending_age_seconds`，并在 `auth_sources.extension_load.chrome` 及 `onboarding-status.detected_browsers` 选定 Chrome 行中提供静态扩展登记状态。检查限于当前 Windows 用户已选且无歧义的标准 Chrome 配置，不读取 Cookie 数据库或扩展存储，不返回实际登记路径。`persistent_path_present` 或 `cached_path_present` 说明登记目录及 manifest 存在，`missing_cached_extension` 说明版本缓存中的登记目标缺失，`unknown` 表示无法可靠判断。`source_binding_verified=false` 表示无法仅凭 Chrome 配置名认定它对应哪一个来源 UUID。

0.1.10 对已选 Edge 标准配置提供同样的静态登记状态（`auth_sources.extension_load.edge`）。已有旧版本持久目录实际被加载时，可报告 `persistent_path_present` 和 `path_kind=retained_persistent`。对于首次接入失败，先在发生故障的电脑及原 Windows 账号检查 `native_diagnostic`。`registration_missing` 表示固定主机登记缺失，`registration_conflict` 表示同名登记与预期清单冲突，`registration_unreadable` 表示登记无法读取；`manifest_*`、`launcher_*`、`browser_executable_missing`、`extension_copy_invalid` 分别指向对应的静态核验阶段。继续使用现有浏览器选择，只有实际未准备或绑定失效才在已授权范围内重新准备。冲突按实际登记检查，未知同名登记不可自动覆盖。正常来源继续使用原扩展和已保存配对。

首次连接仍失败时，在目标浏览器配置扩展选项页点击“立即同步”，读取 0.1.4 的实际固定错误码及候选浏览器尝试。`NATIVE_HOST_NOT_FOUND`、`NATIVE_HOST_FORBIDDEN`、`NATIVE_HOST_START_FAILED`、`NATIVE_HOST_DISCONNECTED` 分别描述浏览器报告的主机查找、权限、启动与断开；`NATIVE_PYTHON_MISSING`、`NATIVE_ENTRY_MISSING`、`NATIVE_CHILD_*` 指向启动器绑定或子进程；`NATIVE_DPAPI_UNAVAILABLE`、`NATIVE_SOURCE_*`、`NATIVE_RECEIVER_*` 指向来源及本机接收端。浏览器无法识别的原始错误文本归类为 `NATIVE_API_FAILED`，无需提交原始异常、路径、Cookie、密钥或配对资料。已有正常 0.1.3 配置可继续同步，需新版故障诊断的配置使用已准备的 0.1.4 持久扩展，由浏览器支持的加载步骤完成，保留同一个扩展 ID、既有配对和暂停状态。现场首次来源登记后再执行新鲜快照及独立导入验证。

收到 `LOGIN_SOURCE_REFRESH_TIMEOUT` 和附加诊断 `CHROME_DEFAULT_EXTENSION_PATH_MISSING` 时，先核对用户选定的 Chrome 配置当前使用的目录。若确认是该缺失登记，通过原配置的 `chrome://extensions` 加载工具返回的持久目录，无须卸载扩展、清空存储或重新配对。多个配置或未知登记无法精确对应来源时，按实际情况报告。已有 0.1.3 扩展登记在正确持久目录且当前同步正常时，无需再次加载。刷新以 revision 增长和本次请求之后的认证快照为准，随后对已授权来源执行实际导入读回。历史验证或静态登记不足以判断当前是否可用。

再次请求导入验收时可运行 `verify_sources` 指定来源 ID，或 CLI `verify-sources --source-id ID`。首次批次达到截止时，对回执中尚未实际测试的来源继续下一有限批次，避免遗漏用户已安装的来源；若返回忙，先读取已有验证状态，避免重复测试。已失败的测试按其实际原因报告，需要明确复验时传 `recheck=true` 或 `--recheck`。工具返回来源状态与实际导入计数，不包含 Cookie 值。

Chrome 来源中的规范 `chrome://` 站点和 0.1.9 新增支持的 `chrome-extension://[a-p]{32}` 分区键保留至实际导入。按已有更新流程核对接收端版本，从已选来源取得新认证快照，再执行 `verify_sources`（明确复验使用 `recheck=true`）读回实际导入计数。报告实际接收、有效、跳过及导入数量，保留不兼容分区的诊断。

`AUTH_SERVICE_UPGRADE_REQUIRED` 表示已有接收端协议不兼容，先核实对应本地服务，再重启为新版，保留原固定端口及配对。仅在用户已授权安装、更新、修复本插件或配置登录来源时执行准备及浏览器扩展安装流程。普通制作或上架不得操作本机插件。缺 Node、浏览器或本机编译器时报告实际前提，不自动下载执行任意程序。凭据、DPAPI、网络、端口等问题按真实错误诊断，保留原有数据。浏览器配置的选择属于业务输入，无额外总审批条件。

`AUTH_RUNTIME_CHANGED` 表示接收端 PID、随机 instance、协议、版本、端口等运行记录在请求期间发生变化，或读取后与 health 始终不一致。接入端最多采样三次，错误后先核实原接收服务实际身份及状态，不能据此直接再起另一个接收器。稳定的旧协议2接收器可继续兼容，结果明确标记 `identity_verified=false`。如果本次 MCP 的 `health` 返回 `reload_required` 或准备、验证、同步报 `BROWSER_RUNTIME_RELOAD_REQUIRED`，需从已核验的新安装包恢复实际工具入口，原会话在原进程仍存活时可继续状态读回和清理。

浏览操作见[独立浏览器接口](../browse-isolated/SKILL.md)。已有登录不重问；实际网站仍可能因为Cookie以外状态、到期或设备策略要求重新认证，不能承诺所有浏览器和网站无条件通用。

## 静默启动

`setup` 为只读对话引导，返回 `launch_mode=conversation` 和 `window_opened=false`。引导通过当前对话完成，无独立前端设置窗口。编译器、原生连接程序使用无控制台后台入口；导入测试使用插件拥有的无头浏览器。官方 OAuth、文件选择、UAC 及浏览器的扩展权限交互依实际机制完成。第三方浏览器内部激活行为按真实结果判断，只读检查不触发安装窗口或任何导入测试。
