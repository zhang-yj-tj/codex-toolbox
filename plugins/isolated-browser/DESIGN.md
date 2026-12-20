# 设计与接口

## 运行方式

Python3.11+标准库主入口main.py提供双击Tk设置、stdio MCP、来源同步后台；Node20+执行固定Playwright-core，只启动插件拥有的Chromium实例。首次setup/已配对来源使用时按需启动本地来源服务，绑定127.0.0.1随机端口并保留该端口供扩展复用。该服务只收来源快照，不提供匿名浏览器控制。关闭Codex会话终止其拥有的浏览器；已配对来源同步服务可继续接收授权配置更新。

来源一份DPAPI文件包含配对凭据、绑定扩展Origin及Cookie快照；接收时同时验证Origin/自定义扩展Origin、配对AES-GCM认证、来源启用状态、Host和大小，拒绝一般网页、错误来源及不合法记录。浏览器扩展仅通过cookies.getAll读取安装它的配置/容器，没有数据库/密码/其他Windows账号路径。Cookie在扩展端按配对密钥派生AES-256-GCM密钥加密，AAD绑定来源ID与扩展Origin；接收端用Node标准库验证/解密，并以HMAC证明接收身份，配对密钥不放HTTP头或URL。时间窗、已见随机请求号及最后时间戳防止旧快照覆盖新登录。即使端口被其他程序占用，也不会发送明文Cookie或配对密钥。Windows DPAPI负责落盘加密。

## 会话隔离与数据流

prepare_session分配随机创建票据（10分钟内首次使用）；new_session凭票据和稳定request_id分配随机session_id/session_key。票据属于当前调用方，不可跨对话共享。会话内启动独立Chromium BrowserServer进程、context和页面；CDP只由该实例连接产生，调用方不能传外部WebSocket地址。即使宿主多个对话共用一个MCP进程，相同人类请求名称也不合并会话。16活动/正在创建会话上限，不自动关闭其他对话。

用户选定的source_id → 检查本机接收端 → 记录本次快照刷新时间与原版本 → 等待扩展下一份经认证的新采样 → DPAPI快照在接收账号内存解密 → stdin传到自有worker → 新context导入Cookie并读回实际记录 → 页面/网络操作。已配对源最多等40秒；首次未配对的新建会话短时等待后提示配置，刷新超时保留旧快照且不自动导入。重复的已创建会话请求在刷新前读取原创建结果。原配置不被控制或写回。浏览器内存状态、localStorage/IndexedDB、设备/SSO/验证码与服务端会话策略仍可能影响网站登录的可用性。

接收端协议2沿用配对加密及签名回执，快照更新新增本地自增revision、采样时刻、原始Cookie数量、保留和跳过计数及容器标识；拒绝同一配对切换容器及范围不清的混合容器。逐行校验隔离错误，全部无效时保留旧快照。新版接收端检测已运行服务的协议版本；不兼容时明确要求重启正确服务，保留固定端口。来源端调用Cookie官方API的partitionKey:{}，保留来源属性及分区的hasCrossSiteAncestor。目标导入通过Playwright的domain/path组合保存精确作用域，未声明SameSite时保持原始声明状态，session无expiry；已过期Cookie均跳过。浏览器拒绝或调整逐批读回并返回无凭据的统计。参见[Chrome Cookie API](https://developer.chrome.com/docs/extensions/reference/api/cookies)、[Playwright BrowserContext](https://playwright.dev/docs/api/class-browsercontext)。

凭据、来源和加密抓包在%LOCALAPPDATA%/CodexToolbox/isolated-browser；各MCP命名空间的会话产物在sessions/<namespace>/<session>。不做自动清理或Git发布。下载与DOM等产物仍可能含用户资料，默认私有处理。

## 功能接口

health/setup/auth_sources/sync_source；prepare_session/new_session/session_status/close_session；action（页面、定位器、表单、文件、对话框）、snapshot（包括frame_id与各框架DOM）、screenshot、evaluate；devtools/devtools_subscribe/devtools_events；network/console；download_url（URL或本会话network_id）/save_response/downloads/export_capture；media_streams/download_stream；search_addons/prepare_addon/list_addons/load_extension/unload_extension/open_extension/load_userscript/remove_userscript，共31工具。

所有会话操作带session_id/session_key；涉及效果的动作带request_id，不能因HTTP/MCP超时换ID重复操作。操作记录先写executing摘要，再写completed或unknown；不落输入密码、原消息或原始响应。并发同请求共享原Promise，参数变化冲突。worker/宿主断开时不恢复旧动作，只保留产物和事实状态。

示例流程：health → 用户已配对时auth_sources → prepare_session → new_session(ticket,request_id,source_id可选) → action(navigate) → snapshot/network → 所需交互或调试/下载 → 核对实际结果 → close_session。操作45秒、RPC60秒有截止；长下载后台进行并提供状态；超时未完成不冒称成功。取消优先于被卡住的页面操作。

## 调试和下载范围

普通CDP命令自动选择page/browser连接，可用target=page/browser明确选择；只能控制同一自有进程。通过Domain.method和事件订阅读取浏览器实际支持的DOM/CSS/Runtime/Network/Debugger/Profiler/Storage/Tracing等，不捆绑某版本DevTools UI。WebSocket与SSE独立记录；service worker、缓存和长流等需按实际协议定位，不保证所有环境每字节都可见。

默认JSON/HAR掩码常见认证字段；raw=true从可用记录生成DPAPI加密JSON文件，工具只返回文件与加密label。本机程序可用browserkit.state.seal(path.read_bytes(), label, True)解密，不将认证数据粘到聊天或Git。截图/DOM/下载属于私有任务产物，并不等于已脱敏可公开。

单body16MiB、总body256MiB、内存最多10000请求及1000订阅事件，列表分页，超限/缺失明确标注。流式下载不受这个body上限；45秒空闲、1小时总时间有界，持续更新字节数。HTTP206标记partial及Content-Range；exe和包文件与普通媒体一样可保存，不执行。跨源重定向丢弃旧Bearer，每个URL重新按Cookie域匹配；授权失败如实返回。save_response不重放POST。分片/播放清单/MediaSource不自动冒称完整媒体，无DRM、付费墙、密钥保护或系统权限绕过。

## 接入和验收边界

0.1.1可选enable_extensions：Playwright官方launchPersistentContext在会话专属profile启动独立进程，以私有调试pipe调用Extensions.loadUnpacked/getExtensions/uninstall；仅该实例启用--enable-unsafe-extension-debugging，保留chromiumSandbox，不修改系统策略。默认非扩展会话继续BrowserServer+newContext。上下文关闭清理进程，输出/配置保留，不跨会话共享扩展状态。

browserkit/addons.py在不执行源码的情况下搜索公开库、检查下载/ZIP/目录/CRX3及脚本元数据；CRX3校验使用Node标准crypto，核对签名密钥哈希和商店ID。安全解包、数量/体积限制、固定摘要与持久请求回执防止重复操作和未察觉变化。addons.cjs在会话内复制后再核对摘要，通过官方CDP加载；DOM脚本只注册浏览器代码，不给脚本Node或主机文件桥接。完整第三方管理器不随包分发，复杂GM接口不能由内置轻量执行器替代。

media.cjs将实际播放器及网络资源映射为会话内stream_id，HLS递归选择变体/音轨/字幕，DASH经本地Python标准库mpd.py解析。清单不执行脚本或XML外部实体；禁止跟随密钥，自动抓取只在当前清单及已观察媒体来源复用认证，私网目标须匹配浏览器观察的服务器IP，DNS查找后固定本次连接地址。分片/初始化/字节范围写入安全哈希文件名，离线清单不保留外部URL。每轨默认最多1000片、可设最高5000，文件总量及1小时总截止防止无界直播循环。live_snapshot/truncated明确区分完整点播；DASH复杂动态时间轴无法定位时失败而不猜URL。

可选本机FFmpeg仅处理生成的离线清单，协议限制file/pipe/data、禁止覆盖、120秒截止，未配置则不安装。普通HTTP下载/清单抓取可能与浏览器代理或TLS身份不同，不保证所有受设备绑定网站兼容。程序化授权与平台强制手势分开：包内没有额外人工授权对话框；配置输入、浏览器安装权限和网站认证不是可由插件声明免除的步骤。

Chrome/Edge扩展必须首次由用户在目标配置安装并配对；源码不静默修改扩展注册表或真实浏览器配置。Firefox来源扩展为实验版，遵循数据收集声明；长期使用需官方签名，不能禁用签名或自动修改策略。其他Chromium衍生浏览器需分别验证，不能写“所有浏览器无条件支持”。隔离是浏览器进程/存储的独立和正常Chromium sandbox，不是Windows用户隔离、容器或虚拟机。

这次开发已做真实自有Chrome/Edge+本地HTTP/WS合成数据验收，没有个人配置的真实扩展安装和登录迁移，没有真实Codex客户端安装/加载。首次上线仍需用户按选定的授权来源实测目标网站。

Chrome来源扩展manifest.key是用于保持ID稳定的公开SPKI，不含私钥；不会因插件版本目录改变而自动更换来源扩展ID。Firefox长期使用仍需签名。
