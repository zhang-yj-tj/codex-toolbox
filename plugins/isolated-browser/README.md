# isolated-browser 0.1.4：自动启动不抢前台

自动 setup/login 返回真实交互入口，不把控制台隐藏等同于 GUI 不激活；受控界面显式使用 BackgroundTk。手动入口与原认证保留。

# isolated-browser 0.1.3

普通打开网页、阅读、导航、表单、点击和截图也默认优先本插件；业务专用接口、明确指定已有浏览器/标签页和具体不支持能力仍按实际选择。公开网页无需先配对或登录；已授权操作不重复审批。

本次改变发现与使用说明，未扩大底层后台控制能力，也不保证旧聊天自动热加载。详见 IMPORT_REVIEW.md。

# isolated-browser 0.1.2

Issue #7：CDP 指标同步到 Playwright 并在截图后恢复；清除还原原视口，其他页面/会话不变。 真实与隔离验收范围见仓库 docs/open-issues-20261217.md；市场发布不等于本机已安装或当前会话加载。

# 我的隔离浏览器 0.1.1

本地Codex插件：31个MCP功能工具、两份可自动发现的Skill、双击main.py设置窗口。运行前提Python3.11+标准库、Node20+、已有Chrome/Edge；Apache-2.0的固定Playwright-core 1.66.0原包随源码提供，无npm/pip安装步骤、云端服务或第三方收费接口。

每个对话先领取自己的随机创建票据，随后建立独立Chromium进程和上下文；标签页、Cookie、缓存、localStorage和关闭均按会话分离。票据/能力不能在不同对话共享，即使双方用了相同请求名称也不会合并。网站账号在服务端的变更仍可能影响其他使用同一账号的会话，这不是操作系统安全沙箱。

## 登录复用

首次在本地窗口选择有权使用的浏览器配置，再在目标配置中安装来源扩展并配对；插件不增加手动授权门，后续变化/周期同步及导入不逐次确认。浏览器自身强制的扩展安装/权限步骤及网站认证仍需完成。只用浏览器官方Cookie API，不读密码库，不绕过App-Bound Encryption、其他Windows账号或浏览器权限。其他账号须分别登录并明确授权；原浏览器不会被控制或写回。

Chrome/Edge扩展位于extension；Firefox包位于extension-firefox，实验性来源，未做真实Firefox验收，长期安装需签名。不能保证任意厂商浏览器均兼容，也不能保证Cookie可迁移每个网站的设备绑定、SSO、验证码、localStorage/IndexedDB或通行密钥状态。

认证快照传输使用配对AES-GCM加密和接收端身份回执，落盘使用DPAPI；即使端口被别的程序占用，也不发送明文Cookie/配对密钥，密钥不进聊天或仓库。每个来源独立命名/配对，30秒周期及Cookie变化后自动同步，离线保留上次快照并显示时间。停用来源不删除旧数据、不撤销已运行会话或服务端登录。

## 页面、网络与资源

- 页面导航/交互、iframe结构及操作、完整DOM、可访问性结构、截图、页面JS与结构化数据。
- HTTP/HTTPS请求/响应/POST与可用body、控制台、WebSocket、SSE、CDP命令及事件订阅、JSON/HAR导出。
- 协议发到本会话拥有的浏览器，支持其实际CDP域，如DOM/CSS/Network/Runtime/Debugger/Profiler/Storage等；并非每个浏览器版本或DevTools界面项都已实测。
- 任意文件类型的授权HTTP(S)下载，包括媒体、exe、zip和安装构件。浏览器原生下载和后台流式下载均保存文件，不执行；跨源不转发原Bearer，可用network_id下载签名URL而不暴露签名。save_response保存已捕获body，不重放POST。
- 完整敏感抓包以当前Windows用户DPAPI加密JSON保存，普通输出掩码认证字段。DOM/下载等私密产物可能含用户数据，不自动提交Git或上传。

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

双击main.py或main.py setup打开本地配对窗口，main.py health只检查环境；Codex通过main.py --stdio调用。先prepare_session，再new_session，后续每个操作带自己的session_id/session_key，写操作使用稳定request_id。超时查原状态，不盲目重发；close_session可优先终止该会话并保留文件。

固定包和本机Chrome上的合成HTTP/WS测试已覆盖并发进程、登录快照/存储/关闭隔离、相同名称不同票据、来源加密/Origin限制、网络/CDP/DOM/截图、任意文件类型及重复提交/下载。实际个人浏览器扩展安装、真实站点登录迁移、Firefox签名与宿主原生安装仍待首次使用验收；测试不读取真实Cookie或更改本机配置。详细来源和断点见UPSTREAM.json、IMPORT_REVIEW.md。

同一MCP最多16个活动或正在创建的独立浏览器，达到上限时需关闭自己不再使用的会话，不会自动关闭其他对话。详见[设计与接口](DESIGN.md)。

Chrome与Edge的临时配置测试覆盖实际播放的视频、HLS本地MP4合并、DASH分片、直播窗口、下载去重及清单目标边界。精确测试范围见VALIDATION.json；首次真实扩展配对与目标网站登录仍需在所选配置验收。市场发布与本机安装分别报告，不因入库而自动安装。

## 自动化静默启动

自动化入口不直接启动普通 Tk 设置窗口。`setup` / `login` 返回 `interaction_required`、`window_opened=false` 和本包 `background_ui.py` 的真实路径；这不是窗口已经打开，也不是新增审批。先复用已保存账号，确需交互才继续。Windows 上核对已安装且启用的 windows-cowork 包根和内容摘要，通过它的本聊天 shared `launch_app` 调用已核对的 Python，参数为 `-B -E <本包/background_ui.py> --cowork-root <已核验控制器包根>`；本包支持 `--home` 时传实际私有状态目录。入口显式使用 `root_factory=BackgroundTk`，首次显示不激活、不置顶并保留任务栏。仅把包名检查当身份提示，不代替调用前的实际安装与摘要核验；不猜缓存路径，不动态搜索加载代码。

没有这个适配器或实际入口不支持时，提供用户可手动运行的原生设置入口及限制，不自动安装控制器、不自动启动裸 Tk，也不先弹出后最小化。密码和配对资料仅在本地字段输入，不能放入聊天或命令参数。官方 OAuth、文件选择与 UAC 等确需本人操作的机制保留；后台进程隐藏控制台不能约束第三方浏览器/应用自身的激活行为。仅检查、发送、查询或恢复失败，不因此打开登录窗口。手动双击的原生界面继续可用。
