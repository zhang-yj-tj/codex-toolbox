# 超星共享账号与后台设计

## 官方域兼容（插件0.4.8 / 服务0.4.6）

学习通实际页面可能使用 `i.xuexitong.com`，旧版仅访问 `i.chaoxing.com` 会把另一个域未登录误报为用户登录丢失。服务现对 `chaoxing.com`、`xuexitong.com` 保留相同的 HTTPS、原生只读路径及资源边界，并依据已有页面或认证 Cookie 选择课程和登录入口。保存、恢复和账号指纹覆盖两域族，Cookie 的原 domain 保持不变，不把某站的凭据改域发送给另一站。新客户端先检查服务明确声明双域支持，避免更新客户端后继续静默调用旧服务。

浏览器快照导入成功不等于目标站点已登录。定位时核对用户实际已登录的域和来源容器，再实际读取课程及作业；不要因为只检查旧域没有 UID 而让用户反复登录。学生最终提交与教师授权、验证码、账号共享和幂等规则均不变。

账号指纹以当前绑定页面的官方主域及去重 UID 表示。相同 UID 的子域/大小写别名重复、子域 Token 差异不会再导致旧的 Cookie 分布哈希变化；另一个主域的 Cookie 变化也不改变本页身份。真实 UID 冲突明确拒绝绑定新计划或资源，不把它当成需要重复登录。升级前按旧指纹准备的计划仍须重新检查当前快照，不能通过兼容修复绕过身份和单次执行校验。

## Issue #3：后台运行

交付采用 Chrome/Edge 的统一无头模式；官方说明见 [Chrome Headless](https://developer.chrome.com/docs/automation-and-testing/headless)、[Playwright 持久配置](https://playwright.dev/docs/api/class-browsertype#browser-type-launch-persistent-context)。既有实现基于平台页面控件，当前来源没有足以覆盖教师写回和学生流程的稳定公开 HTTP 契约，因此不假造平台 API；本版仍依赖浏览器引擎，正常任务无需可见窗口。

默认后台恢复当前账号；任一端必要可见认证完成 → 服务空闲监测自动 set_browser_mode(background, 稳定内部 request_id) → 两端共享后台读取。验证码/二次认证输入仍在时保留可见窗口；业务锁忙时监测跳过，明确要求的 purpose=manual 窗口保留。模式切换先保存当前阶段的私有会话，再正常关闭受管浏览器，同一配置以 --headless=new 重启。需要认证或人工操作时 login 切回 visible，不轮换账号。只恢复经白名单识别的只读页面，不重放 POST 或提交按钮；未保存的页面编辑内容可能丢失，写回前仍重新检查快照/身份。后台/服务退出后下一次业务调用自动以 background 恢复当前配置，没有当前配置或明确登录页时提示登录，不自动切号。

配套服务 0.4.3 增加 `health.quiet_browser=true`：普通业务保持无头或使用准备完成的已有会话，认证需求返回 `LOGIN_REQUIRED`、`interaction_required=true` 及 `login` 入口；明确执行 login 或可见模式才显示窗口。删除 restore_session 的显式 bringToFront；Windows 的 Node 探测、桥接及浏览器子进程使用无控制台启动。可见模式由系统 Chrome/Edge 创建，仍可能在启动时自行激活。

browser-modes.json 保存当前阶段模式、准备/关闭/打开阶段和 request_id 回执，不含凭据。模式转换与业务操作复用服务锁；重复请求跨角色/重启只读回已完成结果。关闭响应丢失后沿同一请求继续，不反复关闭/重启。待恢复模式转换阻止业务，状态工具给出原请求 ID 和目标模式；旧账号请求拒绝作用于新账号。

sessions/GENERATION.session 保存 Cookie 与只读页 sessionStorage 的私有检查点，以补足仅靠原生配置无法保证保存的会话级数据。Windows 用当前用户 DPAPI 并以固定用途熵隔离，失败不降级明文；POSIX 为 0700 目录/0600 文件。原生配置自身保留 localStorage/IndexedDB。本版未实现特殊认证介质、所有页面内存或任意附件恢复，也不保证平台永不过期。检查点只在 Python 服务与固定本地 Node 子进程间传递，不经 MCP、参数、日志或仓库；恢复仅允许超星域 Cookie 和白名单只读页面。退出轮换账号后清空旧阶段检查点载荷，保留历史文件，不将旧账号重新采用。

health 增加 background_browser=true、automatic_background=true；0.3.1 MCP 的两端各 13 个工具，set_browser_mode(mode,request_id,purpose=authentication/manual)。新客户端在任何调用前拒绝缺少共享账号/后台能力的旧服务。account_status 返回实际模式、是否运行、登录状态、后台可恢复条件、待恢复请求；它不把浏览器停止误判为凭据失效。session_present 仍不是所有权限证明。

0.3.1 不依赖 CDP 标签数组顺序：先恢复受管标签的原生焦点语义，再按焦点/可见性选择当前页；无法唯一判断时不执行业务，不将认证当成完成。Playwright 固定包在连接时开启焦点模拟，本实现仅在受管配置内用 [CDP setFocusEmulationEnabled](https://chromedevtools.github.io/devtools-protocol/tot/Emulation/#method-setFocusEmulationEnabled) 关闭该模拟；不会置顶窗口。检查点将实际活动的只读标签放到末位；恢复进新的受管标签，避免从其他旧标签继承过时 sessionStorage。只有显式人工窗口才保留前台，普通恢复仍为无头。Issue #4 的其他预览路由、图片、附件和截图问题不据此宣称全部解决。

验收以临时 Chrome/Edge 及合成网页验证：可见→无头、同一会话级 Cookie/sessionStorage、两端课程/作业、关闭浏览器并新建服务对象恢复、登录重定向、退出撤销恢复、无写请求及无关浏览器保持。真实学校账号的无头兼容性需单独验收，不把此前有头只读结果或合成网页等同生产验收。以下为继续适用的共享账号基础设计。

## 交付与范围

教师、学生 MCP 和三份 Skill 使用同一 chaoxing-browser 服务、同一工具库 HOME、同一共享浏览器配置。不复制 Cookie，也不按角色分别登录。平台本身决定账号是否拥有教师/学生权限；操作类型、评分字段、最终提交确认仍按角色限定。外部第三方工具和日常浏览器不被接管。

首次升级采用所有者明确选择：不沿用旧账号。保留旧 profiles/teacher、profiles/student 和 SQLite 历史，创建独立共享阶段；下次使用在新的共享窗口人工登录。没有覆盖旧文件、合并 Cookie 或自动删除配置目录。

## 数据和接口

- data/shared-account.json：schema=1、当前 generation、pending 请求、按 request_id 保存的退出/重登回执。无密码、Cookie 或令牌；原子写入并 fsync。
- data/profiles/shared-GENERATION：当前受管 Chrome 配置；登录资料由浏览器保存。旧阶段资料保留，不自动恢复为当前账号。
- operations.sqlite3 保持原表结构；新快照/计划绑定 account_generation。退出/切换使两端 prepared 计划 invalidated；历史 completed/unknown 保留。
- health.account_scope=shared。新客户端在任何业务 POST 前核对此能力，旧服务需更新并重启。
- account_status 只读；login 重复调用复用当前共享窗口。logout(request_id) 退出两端；relogin(request_id) 退出并打开新的共享登录窗口。

## 变更顺序与响应丢失

服务复用现有独占数据目录锁和 Engine RLock，串行化两角色读写及账号操作。退出/换号先原子记录新阶段和请求回执，立即阻止旧账号继续被组件采用；随后清理当前受管配置的 Cookie、关闭其浏览器。logout 完成后保持未登录，relogin 打开干净的新配置。只操作按共享阶段路径验证的回环 CDP 端点，不按 PID 杀进程、不关闭日常浏览器、不猜平台退出 URL。

同一 request_id 重试或跨角色调用不再轮换阶段；已完成的旧请求也不会退出后来登录的新账号。关闭/打开响应丢失时保留 pending，普通业务被阻止，只沿原 ID 恢复，不能换 ID 强行开始另一轮。不会自动提交尚未提交的作业/成绩。

账号轮换后，即使用户再次登录同一 UID，旧阶段的计划仍被拒绝。未知结果不使用新账号自动读回、认领为成功；已有写回不自动重试。SQLite 状态更新前发生崩溃时，持久阶段绑定仍能阻止旧计划执行。

## 验收

使用临时数据目录验证：两端解析同一阶段/配置、重启保留阶段、重复退出/换号无重复效果、响应丢失恢复、旧快照/计划不能跨账号重用、未知写回不能由另一账号核验、旧服务能力被拒绝、旧配置文件保留。

真实 Chromium 夹具完全拦截网络，在临时共享配置注入合成会话；两角色桥接读取同一会话，退出关闭该共享浏览器，另一个独立浏览器仍可使用；保留配置重新检查时 Cookie 已清除。该测试不登录真实学校账号。先前 0.1.1 的学生端只读实测仍是导航兼容性证据，不代替新的真实账号重新登录验收。
