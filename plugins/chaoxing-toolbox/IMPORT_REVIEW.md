# 0.4.9 / chaoxing-browser 0.4.7：学生端个人空间、作业和章节导航修复审查

已在共享后台的独立标签复现并复测。个人空间的课表子框架中，Playwright 可以返回标量，但对象或数组会变成 undefined，导致实际读取和课程就绪判断抛出 TypeError。服务现在通过 JSON 字符串读取并校验结构。课程菜单、作业行和章节行分别复验，列表只提取已知只读地址，不执行行内脚本。章节详情与作业详情的导航通过离线 Chromium 夹具验证，未打开个人账号的实际学习详情或提交作业。仅对学生 browse 和 inspect 要求新版导航能力，旧服务仍能读取健康状态和账号状态。

已检查服务 bridge.cjs、readers.cjs、健康接口、MCP 客户端和学生 Skill。原有平台认证、切号与退出、学生最终提交、教师写回和未知结果处理条件全部保留，没有新增、删除或待决的人工审批。Skill 仍允许自动调用。仓库 AGENTS.md 与 docs/templates/AGENTS.md 的账号、只读导航和静默操作规则已覆盖本次兼容修复，均无需因本项变更；两者同批另因 Git 同步和用户交互窗口规则调整。

# 0.4.8 / chaoxing-browser 0.4.6：官方域与子域兼容审查

用户本轮确认普通Chrome已登录学习通并要求修复同步，随后明确要求子域适配。实际后台只读地址栏为i.xuexitong.com；扩展快照的xuexitong.com域族包含认证UID，而chaoxing.com只有fid；旧服务对实际官方URL返回UNSUPPORTED_URL。已确认问题在超星服务单域白名单、固定课程入口及会话过滤，不是浏览器扩展没有同步Cookie。

检查bridge.cjs、readers.cjs、browser.py及HTTP/MCP入口的域识别、原生导航、会话指纹、加密检查点、图片附件与教师/学生绑定。双官方根及合法多级子域采用完整域边界；保留HTTPS/443、无URL凭据、只读路径与目标绑定，Cookie不改域。域不明确不猜写入；明确业务页与账号范围优先。实际Chrome快照导入仅按用户本轮明确授权，在本机内存处理当前任务所需官方域凭据，不读取浏览器数据库、不发布运行资料。

逐项复核既有完整断点表：学生最终提交前确认、教师已授权写回、账号退出/切换明确请求、平台认证/验证码及未知结果不重放保持。新增、删除、未决人工审批均0；URL/域歧义及旧服务能力拒绝是技术检查，不新增例行人工暂停。Skill自动发现仍启用。

分别审阅仓库根AGENTS.md和docs/templates/AGENTS.md：无需变更。两者现有超星共享账号、按真实服务排查、授权来源复用、静默启动、身份和文件保护已覆盖本次修复；域别名属于实现兼容，不改变触发或使用分工。更新本包账号Skill与共享账号文档说明真实目标域和子域边界；不自动覆盖本机全局AGENTS。

验证、发布和真实场景状态见本包VALIDATION.json；历史记录不当作本轮新结果。实际旧拒绝、候选验证、发布及本机安装分别记录。

## 既有完整审查与决定

# chaoxing-toolbox 0.4.6：首装登录与后续认证兜底

所有者明确要求全部有账号的插件首次安装即引导本机可视化登录；有效登录复用，未完成时在真正需要认证的操作前兜底，不要求用户复制命令或在聊天提供秘密。已有共享官方登录入口；首装在配套服务就绪后检查实际会话，确需认证时调用login，后续LOGIN_REQUIRED复用同一入口，不退出/切号、不把网络/零页/角色权限错误当登录失效。扫码、验证码和平台认证留在官方页面；原学生最终提交确认与教师写回授权保留。这里只改实际运行Skill编排与发行版本，未修改浏览器服务或认证接口。

最终受影响项 `AUTH-ONBOARD-01` 为当前明确授权的首装引导，`AUTH-FALLBACK-01` 为真实缺少认证时的同实现入口，均不新增人工总审批。原平台认证、账号切换/退出授权、业务确认和技术校验全部保留；无账户或匿名入口不新增登录。对应原包完整断点表继续适用，新增包内审批0、删除审批0、未决项0。官方页面密码/验证码为必要用户输入，不得冒充插件已取得认证。

仓库根 AGENTS.md：本批需修改，已补随包可视化入口、首装/兜底和未知请求不重放开发规范。docs/templates/AGENTS.md：本批需修改，已补统一本机遮罩输入、有效身份复用、官方认证及真实窗口读回规则。发布源码和模板不等于本机插件更新，本机全局偏好按本次用户明确要求另由管理器合并应用。

实际静态追踪运行Skill引用及现有登录API/CLI，确认未新增认证协议或依赖；结构/目录和整仓检查由本批统一执行。没有在本轮重新登录真实超星/SSO账户，未对第三方浏览器首次不激活作虚假保证。

# chaoxing-toolbox 0.4.5 / chaoxing-browser 0.4.4：Issue #1 共享后台无页面恢复

本轮冻结运行代码的完整回归 664 项：658 通过、6 环境条件跳过、0 失败、0 错误。仅在测试结束后补充本段与验证 JSON，再重锁目录并校验实际 Git 归档；未改运行代码和测试。原场景实测、安装状态与未验收范围仍以上述记录为准。


重新追踪最终 `plugin.json` → 三份运行 Skill/agents 及 workflow → 双角色 `mcp.json` → 插件 `main.py`/health/dispatch → 服务 `main.py` 的业务锁及 `core.py` → `browser.py` 的 endpoint/call/account_status/_bridge → `bridge.cjs` 的 accountDetails/navigationPage/browse/readURL 和 `readers.cjs` 的页面编号。根因是已连接浏览器可能没有任何页面 target，旧 bridge 将无可选超星页的普通异常映射为 `UNSUPPORTED_PAGE`，导致明确的只读导航也无法创建页。现场状态的 session_present 只反映 Cookie 检测；新 account_status 返回 page_recovery_required，并避免以零页结果覆盖既有会话检查点。检测只认 Chaoxing 域的 UID Cookie。

明确的 list_courses 或含受支持 HTTPS 只读 URL 的 browse 可以在当前 background 模式、没有受管页且检测到共享会话时新建页；多个页仍按既有选择规则，显式失效 page_id 直接拒绝，普通 inspect/资源/写回不猜新目标。不添加可见启动、窗口激活、账号轮换、会话导出或业务变更动作。精确接受通用 `/visit/courses/list` 路径并继续原 URL 域名、HTTPS 和危险路径/查询检查；平台拒绝该 URL 时报告 `NAVIGATION_HTTP_ERROR`，无页、创建失败、连接或上下文不可用、错误 URL 和目标跳转均有专门脱敏诊断。认证后仍以平台当前页面验证为准。新客户端强制 health.empty_page_recovery=true；插件 0.4.5 与服务 0.4.4 需配套更新并重启，不将驻留旧版当成本次修复版。

## 最终断点与适用决定

| ID | 最终状态、触发与依据 |
|---|---|
| CX-TEACHER-WRITE-01 | 保留：用户明确批改并提交后按预览执行；既有教师授权、目标绑定、幂等与读回决定适用。 |
| CX-TEACHER-PASSING-01 | 保留：低于平台及格线且未获退回授权时预览并等待本次决定；原 0.4.2 明确逐项决定适用。 |
| CX-TEACHER-MODAL-01 | 保留：未获零分授权时预览并等待本次决定；未批完先补齐，原 0.4.2 决定适用。 |
| CX-STUDENT-SUBMIT-01 | 保留：学生最终提交预览后的本次明确确认；既有学生提交决定适用。 |
| CX-NATIVE-DIALOG-01 | 保留：只处理已授权且匹配的原生确认；既有匹配规则及 0.4.2 两项决定适用。 |
| CX-ACCOUNT-CHANGE-01 | 保留：仅明确退出/切号才轮换账号，无重复确认；既有共享账号及手动切换决定适用。 |
| CX-AUTH-UI-01 | 保留外部认证输入：普通任务只返回认证需求，明确 login 才显示认证窗口；依据既有静默启动和必要认证决定。 |
| CX-MANUAL-UI-01 | 保留：仅明确要求人工导航/调试才选 manual 可见模式；原静默启动、人工模式决定及系统激活限制适用。 |
| CX-SIGNIN-OUT-01 | 保留：课程、作业和评分范围不变；签到刷课无运行入口。 |

最终保留 3 类包内条件人工审批（学生最终提交、未获授权的低分退回、未获授权的零分提交），本次新增、改变或删除 0 项，待决 ID 为空。拒绝无目标页的写回、无权角色视图、危险 URL 和无法确认的页面状态属于自动技术检查。外部认证、DPAPI、宿主权限机制仍适用。三份实际运行 Skill 的 `allow_implicit_invocation: true` 复核通过；固定依赖无变化。仓库根 `AGENTS.md` 无需额外修改：本修复沿用已有静默进程启动、首显保护、发布和复验规则。分发 `docs/templates/AGENTS.md` 无需额外修改：该插件的共享账号、课程/作业能力、平时 HTTP 或无头、仅必要认证显示入口、学生提交及教师写回边界仍准确；变化仅为已有只读导航的后台页面恢复和诊断，已在本包三个 Skill 同步。

原安装插件 0.4.4/服务 0.4.3 现场复现：后台运行、session_present、active_tab_state=none、list_pages 空，回环调试接口实际页面 target 为零，list_courses/inspect_page/显式 URL 均返回 UNSUPPORTED_PAGE。在现有共享后台 CDP 上执行市场源码候选 bridge，候选报告 page_recovery_required，零页 inspect 返回 PAGE_REQUIRED；list_courses 创建并绑定只读页，2 个 frame 返回 48 条去重原生课程链接，后续 list_pages 发现 16 个受管页、无选择歧义。最终候选在同一后台绑定 page_id 再次验证课程列表和 inspect 均返回 48 条去重课程链接，原生课程导航及作业视图成功完成；平台拒绝通用测试 URL 时返回 NAVIGATION_HTTP_ERROR，恢复真实课程列表仍成功。共享账号代次、原回环浏览器、后台模式保持，未安装/替换运行插件源码、未打开可见窗口、退出/切号、评分、提交或导出凭据。不将只读学生租户测试外推到真实写回或其他租户。

真实隔离 Chromium 回归覆盖空的受管页集合、外部域 UID、不带目标的读取/写回、过期显式页 ID、歧义与首标签失效认证保守处理、后台创建、课程和作业菜单、已知只读 URL、被拒绝 URL、过期 Cookie 后实际登录跳转、原有无关标签保留，测试网络全用受控合成页面且写请求为零。两个 Python 新回归及脱敏错误分类通过，Node 语法检查与差异检查通过。完整目录/回归结果由市场发布流程统一核对。

# chaoxing-toolbox 0.4.4 / chaoxing-browser 0.4.3：静默浏览器与认证入口

最终重新追踪 `plugin.json` → 三份 Skill/agents 及工作流 → 双角色 `mcp.json` → 插件 `main.py` → 服务 `main.py` 的 health/call、`core.py` → `browser.py` 的 endpoint/login/maintain_background/_open/_bridge → `bridge.cjs` 的 restore_session、account_status。普通业务恢复只能启动无头浏览器，遇未完成的可见认证恢复时返回 `LOGIN_REQUIRED` 和 `interaction_required`，提供 login 入口；显式 login/relogin 或已授权的可见模式仍可使用，认证后空闲监测自动转后台。删除恢复标签页的 `bringToFront` 显式激活动作；Windows 的 Node 探测、桥接和浏览器进程使用 `CREATE_NO_WINDOW`，桥接保留 JSON 管道、退出码和超时。系统 Chrome/Edge 在明确可见启动时仍可能自行激活。服务新增 `health.quiet_browser=true`，客户端拒绝缺少该能力的旧服务，需同时更新并重启配套服务。固定依赖、已有共享账号、配置、检查点格式、请求 ID 及业务写回保持。

| ID | 最终状态、触发与依据 |
|---|---|
| CX-TEACHER-WRITE-01 | 保留：明确批改并提交后预览执行；原教师写回授权、绑定、幂等与读回不变。 |
| CX-TEACHER-PASSING-01 | 保留：低于平台及格线未获退回授权时须预览并等待本次决定；原0.4.2明确逐项决定适用。 |
| CX-TEACHER-MODAL-01 | 保留：未获零分授权时须预览并等待本次决定；未批完先补齐。原0.4.2决定适用。 |
| CX-STUDENT-SUBMIT-01 | 保留：学生最终提交预览后的本次明确确认；既有学生提交决定适用。 |
| CX-NATIVE-DIALOG-01 | 保留：只处理已授权原生确认，不扩大未知弹窗范围；既有匹配规则和0.4.2两项决定适用。 |
| CX-ACCOUNT-CHANGE-01 | 保留：仅明确退出或切号才轮换账号，无重复确认；既有共享账号决定适用。 |
| CX-AUTH-UI-01 | 修改后保留外部认证输入：普通任务只返回认证需求；明确执行登录才显示认证窗口，认证完成自动回后台。依据所有者本次静默启动要求及既有必要人工认证决定。 |
| CX-MANUAL-UI-01 | 保留：仅明确要求人工导航/调试才选择 manual 可见模式；系统浏览器激活限制如实报告，依据本次静默启动与既有人工模式决定。 |
| CX-SIGNIN-OUT-01 | 保留：原课程、作业和评分范围，签到刷课没有运行入口。 |

最终保留3类包内条件人工审批（学生最终提交、未获授权的低分退回、未获授权的零分提交），无新增、删除或改变业务审批；待决 ID 为空。外部登录、验证码、Windows DPAPI 及宿主权限仍有效，三份 Skill 均明确 `allow_implicit_invocation: true`。同一变更已经更新仓库根 `AGENTS.md` 的自动静默启动、GUI 首次显示规则及 `docs/templates/AGENTS.md` 的“工具静默启动与前台保护”；重新核对最终入口、README、Skill 和工作流，现行规则一致，其余业务授权说明无需调整。

八项新静默合成专项通过，包括无 GUI 的 Node 桥接夹具、恢复没有显式焦点请求、自动恢复无头、旧服务能力门槛、隐藏控制台及原管道。原后台 9 项在当前受限沙箱的直接运行中4项通过，4项受既有 DPAPI 上下文限制失败，1项可见 Chromium 测试默认跳过；可见测试逻辑保留，只有在明确授权显示或可靠不激活测试环境下设置 `CHAOXING_VISIBLE_BROWSER_TEST=1` 才执行。真实 Windows 用户上下文的 DPAPI 回归及可见窗口激活行为需分别验收；本次未打开实际窗口，也未访问学校、真实账号或实际写回。

# chaoxing-toolbox 0.4.3：仓库所有者地址修正

所有者已将项目转入个人账号zhang-yj，本版本将本包仓库/市场/Issue的可执行地址改为该账号名下；不创建仓库、不改认证权限或既定人工断点、不安装本机。固定第三方来源与原始证据保留，历史加密标识仅用于读取原凭据，不能成为网络目标。所有运行Skill的主动选择策略与既定确认条件保持。

ADDR-OWNER-01：地址变更由本次明确迁移要求授权；最终没有新增/删除人工审批。入口仍为既有Skill/MCP/脚本，仅Git发布器与导入器增加同账号旧凭据的只读兼容。版本与内容摘要同步更新；迁移验证见仓库docs/owner-migration.md。

# chaoxing-toolbox 0.4.2 最终导入审查

## 0.4.2：Issue #6 原生教师批阅

读取真实Gogs Issue #6并在现有受管后台账号只读复现：原生“提交 / 提交并进入下一份”分别调用markAction(1/0)，旧分类器未识别。已追踪真实页面markAction、pigai、checkPass、comfirmMark、formSubmit及confirmPop2；平台低于及格线会自动打回，零分和未批完另有HTML确认。原始页面、账号和学生数据不入库。

最终入口复核：三份Skill/agents与教师workflow → 两角色mcp.json → 插件main.py工具schema及native_teacher_review门槛 → 服务main.py/Core.prepare/execute/reconcile → Browser.call/bridge.cjs的inspect/setFields/teacherModal/execute/verify。依赖和网络来源未增加；review-work是精确只读导航入口，写入仍只点击已绑定的原生动作。分题/总分限制、UEditor及textarea绑定、原页独立读回、成功回执和幂等均在实际代码与隔离Chrome覆盖。

### 最终完整断点与决定

| ID | 最终状态及实际位置 | 触发与处理 | 所有者明确决定依据 |
|---|---|---|---|
| CX-TEACHER-WRITE-01 | 修改后保留授权边界；teacher/SKILL.md、core.prepare/execute | 明确批改提交范围内预览后执行；仅查看/建议不写。新增原生按钮不扩大任务范围 | 既有明确批改提交不重复总审批，保留预览、幂等、读回 |
| CX-TEACHER-PASSING-01 | 本次新增条件审批；teacher_review_policy、Engine.execute、bridge.execute/teacherModal | 最终总分低于平台及格线可能自动打回；已明确授权退回直接处理，否则展示具体影响等待本次决定，同一operation_id继续 | 本次逐项报告后所有者“好的，就按此调整”：未授权退回需先确认，已有明确授权不重复问 |
| CX-TEACHER-MODAL-01 | 本次新增零分范围审批；同上 | 已明确要求提交零分则处理匹配HTML确认；未授权零分先展示预览等待决定。未批完先补齐，不能确认跳过 | 同次明确同意推荐：零分已明确要求不重复确认，未批完先补齐；不把总发布请求当零分批准 |
| CX-STUDENT-SUBMIT-01 | 既有保留；student/SKILL.md、Engine.execute | 学生最终提交前展示预览，等待本次人工确认；草稿不加确认 | 既有最终提交决定不变；教师确认枚举不向学生开放 |
| CX-NATIVE-DIALOG-01 | 修改后保留；bridge.execute/teacherModal | 原有一次匹配JS confirm；HTML仅精确零分或低分提示、标签、原生回调，分别受上两项授权；未知/未批完拒绝 | 既有仅处理已授权动作原生确认及本次两项决定；不批准无关弹窗 |
| CX-ACCOUNT-CHANGE-01 | 既有边界保留；account Skill/Engine.account/Browser | 仅明确退出或换号时执行，不重复总确认；旧计划失效 | 既有共享账号与手动切换决定不变 |
| CX-MANUAL-UI-01 | 既有边界保留；account Skill/set_browser_mode | 仅明确要求人工导航/调试才手动前台；正常后台，必要认证临时可见 | 既有仅必要输入显示前台及保留人工模式决定 |
| CX-SIGNIN-OUT-01 | 既有排除保持；无对应工具 | 不提供签到、刷课及证据绕过，审批不可达 | 原课程/作业范围不扩大 |

最终包内条件人工审批3类：学生最终提交、未获授权的低分自动打回、未获授权的零分提交。明确授权范围内不重复询问；没有本次删除项，待决ID为空。未批完、未知弹窗、旧服务能力、响应及读回不足属于自动拒绝/unknown，无确认绕过入口。认证、验证码、DPAPI与宿主权限仍为外部事实；三份Skill明确allow_implicit_invocation=true。

真实只读复验识别两个grade动作、分题上限、总分及三处评语，临时读页已关闭；没有真实评分提交。隔离Chromium覆盖零分/低分确认、正常/下一份提交、评论持久化、原页身份和总分读回、伪造动作/弹窗及失败回执、未批完拒绝。源码与完整回归证据见docs/validation.md；不能宣称所有租户或真实写回均验收完成。只发布Gogs main，插件/服务均0.4.2，不改本机安装、账号或配置，Issue关闭另行确认。

以下为历史版本审查，当前完整断点表以上节为准。

## 0.4.1：Issue #5 单图固定栏遮挡

已在原作业复现：0.4.0 read_resource 使用图片boundingBox调用页面CDP截图，固定/悬浮栏和相邻元素属于同一合成画面，因而可能遮住单图。loaded=true和字体就绪只说明资源加载，不证明截图完整；旧回归未校验源字节一致性。这不是多MCP进程故障。

最终调用链复核：三份自动选择Skill → mcp.json两个角色入口 → main.py health.source_images门槛/read_resource/媒体序列化 → 服务main.py/core.py → Browser._bridge → readers.resources/readResource/sameOriginGet/anonymousGet。单图改为返回实际DOM引用的源文件字节、尺寸及SHA-256，不再调用页面capture，不隐藏遮挡层、不滚动页面，不在获取失败时回退裁剪。整体页面screenshot仍使用有界CDP。支持受限PNG/JPEG/GIF/WebP、内嵌位图及同来源blob；检查魔数、4MiB与1600万像素限制，返回前再次绑定页面/账号/资源。

HTTPS来源、逐跳校验、私网拒绝和无Cookie匿名CDN读取沿用0.4.0实现，没有新网络来源、依赖、MCP或服务；同来源GET继续限定当前frame。未知格式/来源或取源失败明确报错，不改成执行页面脚本、请求新批准或放宽TLS。新客户端拒绝缺少source_images能力的旧服务，插件与服务都为0.4.1，不能把新Skill配旧服务声称已修复。

### 最终完整断点

| ID | 最终状态/触发 | 明确决定依据 |
|---|---|---|
| CX-TEACHER-WRITE-01 | 既有保留：明确要求批改提交后展示预览执行，保留范围、绑定、幂等和读回 | 所有者既有教师写回决定不变 |
| CX-STUDENT-SUBMIT-01 | 既有保留：学生最终提交预览后等待本次明确确认 | 所有者既有最终提交决定不变，读取源图不构成提交批准 |
| CX-NATIVE-DIALOG-01 | 既有保留：仅已授权动作的一次匹配原生confirm | 新图像读取不点击页面或触发表单 |
| CX-ACCOUNT-CHANGE-01 | 既有边界保留：仅明确要求退出/切号，随后不重复总确认 | 所有者共享账号及手动切换要求不变 |
| CX-SIGNIN-OUT-01 | 既有排除保持：签到/刷课不可达 | 原课程/作业范围未扩大 |

新增/修改/删除人工审批断点均为零；最终仍1类人工审批（学生最终提交），待决ID为空。尺寸、取源、格式或旧服务拒绝为自动完整性校验，不能经模型自填确认绕过。三份Skill继续allow_implicit_invocation=true。认证/DPAPI/宿主权限仍是外部机制。仅更新市场，不为验收修改真实安装或关闭Issue。

实际原账号后台四张返回图片与HTTPS源文件逐字节一致，逐张视觉核对；243×528题图完整包含表头和20行，其他图片也没有页面合成遮挡。隔离Chrome回归覆盖完全遮挡的固定层、CSS缩放、重复取图、跨来源、伪装图片拒绝、页面样式不变和旧服务能力拒绝。无评分/提交、切号或Cookie输出。完整结果见docs/validation.md；取源网络/格式不支持时明确失败，不宣称所有图片格式或离线场景均受支持。

以下为历史版本审查；0.4.0的单图渲染截图描述已由本节替代。

## 0.4.0：Issue #4 作业预览及只读媒体链

最终入口重新追踪：三份 Skill/agents 策略和 workflow → mcp.json 两角色 → main.py 的15个工具及 health.page_resources → 服务 main.py/Engine.snapshot/prepare/execute → Browser.call/_checkpoint/_bridge → bridge.cjs/readers.cjs。无新第三方依赖、浏览器、MCP进程或远端服务；不改受控写回/提交权限，不合并角色架构。

- 只增加精确 /mooc2-ans/work/library/view-work 只读路由，不泛开放 work 写接口。list_pages 使用 CDP Target ID，读取/截图可指定 page_id；预览选择不依赖标签数组顺序，不 bringToFront。快照及新计划绑定页面编号；旧未执行计划不能绕过新的指纹检查，需重新读取。
- inspect 保留文字/代码缩进，返回从当前DOM发现的资源编号。read_resource 不接受用户URL/JS/本地路径，只读当前账号、角色、页面仍存在的图片或附件。图片为有界渲染截图；文本附件返回UTF-8内容，其他支持的小文件用MCP嵌入二进制资源。对附件采用当前原生页面实际的 ananas/status 对象元数据，验证对象一致后读取已检查的HTTPS下载来源；不调用评分、提交、签到、上传或任意 onclick。
- CDN下载不发送账号Cookie/Authorization；公共来源头与兼容UA用于实际CDN防盗链兼容。HTTP仅对已验证原生CDN地址升级为HTTPS，不回退HTTP；保留TLS校验、私网地址拒绝、逐跳来源检查与4MiB实际流式上限。来源、编码、大小或模板不支持只返回技术诊断，不增加人工审批。
- 截图使用有界CDP，不无限等待字体；返回字体和图片加载诊断。多业务页歧义显示 page_selection_required，不冒称登录过期；真实登录/验证码仍保留。显式读取页面可进入加密会话检查点；无可靠活动页的读取必须使用页面编号，不能把检查点顺序当作操作授权。

### 最终完整断点及依据

| ID | 最终变化与条件 | 适用的所有者明确决定 |
|---|---|---|
| CX-TEACHER-WRITE-01 | 既有保留；明确要求批改并提交后展示预览直接执行，仍校验目标/账号/页面、幂等与读回 | 既有教师端逐项决定；本次只读修复不扩张写回范围 |
| CX-STUDENT-SUBMIT-01 | 既有保留；学生最终提交需完整预览后等待本次人工确认 | 既有学生端逐项决定；阅读/下载不是提交批准 |
| CX-NATIVE-DIALOG-01 | 既有保留；仅处理已授权动作的一次匹配JS confirm | 既有原生确认决定；新媒体功能不调用页面点击或表单 |
| CX-ACCOUNT-CHANGE-01 | 既有边界保留；仅明确要求退出/切号时执行，无重复总确认 | 所有者既有共享账号及手动切换要求；页面歧义不触发重登 |
| CX-SIGNIN-OUT-01 | 既有排除保持；签到/刷课仍不可达 | 既有课程与作业范围，不新增自动学习功能 |

新增/删除/修改人工审批断点为零；最终仍只有学生最终提交1类人工审批，待决ID为空。page_id/resource_id是必要目标输入，来源/上限/哈希等是自动校验，不新增“确认后绕过”的路径。平台认证、DPAPI和宿主执行权限仍是外部事实。三份运行Skill继续显式 allow_implicit_invocation=true。

实际原账号后台的源码只读复验已读到原教师预览文字、4张题目图片、截图与文本附件，确认20条数据记录；未评分/提交、未更新本机安装或账号配置。隔离真实Chrome覆盖慢字体、标签顺序、资源读取、账号变化、未知/过大资源拒绝；MCP媒体内容和旧服务拒绝、页面计划绑定由协议/单元测试覆盖。不能将源码桥接验收说成当前已安装旧MCP已升级，或称已兼容所有学校。详细结果见 docs/chaoxing-page-resources.md。

以下为历史版本审查。

## 0.3.1：仅必要认证前台，认证后由服务自动转后台

沿最终三份 Skill、workflow、MCP health/set_browser_mode、服务 background_tick/monitor、Browser.login/maintain_background/set_browser_mode/_open 和 bridge.cjs humanAuthentication/account_status 重新检查。新客户端拒绝缺少 automatic_background 的旧服务。默认 background；有效会话 login 不弹窗；服务每两秒在业务锁空闲时检查，验证码/OTP 未完成保留认证窗口，完成后复用持久内部请求转无头。不依赖模型的后续调用。用户明确要求的 purpose=manual 窗口不自动关闭；业务执行期间不转换。既有0.3.0当前共享资料保留，不采用旧角色账号。

| ID | 来源/变化 | 最终触发/处理 | 所有者决定依据 |
|---|---|---|---|
| CX-AUTH-UI-01 | 外部必要输入保留 | 仅缺失/过期认证、扫码、密码、验证码等必要人工输入显示认证窗口；认证结束自动后台 | 本次明确要求仅特别需要如输入账号密码时前台；平台认证不能绕过 |
| CX-MANUAL-UI-01 | 修改后保留的授权范围 | 仅用户明确要求手动导航/调试/保留窗口才 purpose=manual；普通任务无人工模式确认 | 既有模式切换所有者保留人工操作决定，本次正常任务后台要求；不是新增例行审批 |

其余断点为下方0.3.0表全部继承：学生最终提交等待预览后确认，教师明确提交任务不重复确认，退出换号仅按明确要求。没有新增普通读取/转后台审批，待决项0。新验证码状态检查不读回密码/验证码值。只读故障与模板错误不当成自动换号许可。依赖及归档不变，无新增闭源服务。

最终再审加入活动页识别：固定 Playwright 连接会启用焦点模拟，先在受管页关闭该模拟，再按真实焦点/可见性选择；顺序倒置仍读同一验证码页，歧义拒绝派发。检查点把活动只读页最后保存，恢复到新的受管页以免复用旧标签过时 sessionStorage。这是自动技术校验，不要求新增人工批准；不能唯一定位时明确 PAGE_NOT_READY，不强行操作或丢弃旧页面。新标签只在原有登录/模式恢复阶段创建，仍按必要认证前台/其余无头，不扩展任意导航或写回授权。

验证：真实临时 Chromium 与合成网页通过可见验证码保持、认证后服务监测无头、会话复用不弹窗、manual/忙锁保护、同请求恢复；同时保留会话存储/双角色/重启/失效/退出与无关浏览器验证。没有登录真实学校账号，Issue #3 仍待真实账号验收及所有者单独确认关闭。市场更新不改本机安装与配置。

## 0.3.0：Issue #3 无头后台与会话恢复

目标为仓库 Issue #3 的当前功能请求：正常工作不持续保留可见窗口，允许人工认证后后台复用；保留账号共享、手动退出换号、提交审批和幂等。采用现有 Chrome/Edge/固定 Playwright 的无头运行，不假造直接 HTTP/API 接口，不引入新安装器、服务或上游包。本次仅源码/市场发布，不修改本机安装、真实账号或窗口。

### 最终入口和实现检查

- plugin.json → chaoxing-account 及教师/学生三份 Skill、workflow 引用与 agents/openai.yaml：全部明确自动选择；正常任务在认证完成后自动转后台，人工扫码/验证码仍在临时可见窗口完成。模式切换在准备新计划前完成，不新增“转后台是否同意”的人工审批。
- 两端 main.py → 服务认证 health/call → Browser.set_browser_mode / endpoint / _open / account_status：新增模式工具，两端各 13 个；新版客户端拒绝没有 background_browser 能力的旧服务。模式请求与原有 Engine 锁串行，账号阶段保持不变；正常关闭同一受管浏览器再以 --headless=new 打开。模式请求有原子日志、完成回执、准备/关闭/打开恢复阶段；重试必须原 ID，不自动重放评分或提交。
- Browser._checkpoint / _restore → session_store.py → bridge.cjs 内部 capture_session / restore_session：只在同一共享阶段恢复超星 Cookie、只读页 sessionStorage；原配置 localStorage/IndexedDB 保留。Windows 当前用户 DPAPI，POSIX 所有者专用文件权限；加密失败不降级。会话内容只在服务和固定本机子进程内部传递，不暴露成 MCP 工具/结果、日志或公开文件。恢复只读页，不恢复页面 POST，不接受任意 JavaScript。
- endpoint 在后台退出后只恢复当前配置；没有配置则明确 LOGIN_REQUIRED。account_status 区分运行/模式/登录/恢复条件及待恢复请求，不把浏览器停止当作会话失效。明确登录页需人工登录，超时和模板错误不自动退出换号。
- account_action 继续先轮换阶段，旧计划失效；退出同时清空旧阶段检查点的恢复载荷，历史目录和记录保留。当前模式请求不能作用于后续账号。只处理受管 CDP，不猜 PID 或关闭日常浏览器。
- core.py 的 prepare/execute/reconcile、bridge 原生写回和限定 dialog 分支仅版本/说明更新，教师/学生操作权限、快照/身份绑定、幂等、独立读回和 unknown 不重提保持。上游归档与 Playwright 包/许可未变，无新远程未审阅依赖。

### 本版最终完整断点表

| ID | 来源/变化 | 最终触发和处理 | 所有者决定与适用依据 |
|---|---|---|---|
| CX-TEACHER-WRITE-01 | 既有保留 | 明确要求批改并提交时展示预览后执行，保留范围、幂等和读回 | 既有教师写回逐项决定；后台需求不扩大授权 |
| CX-STUDENT-SUBMIT-01 | 既有保留 | 最终提交展示完整预览并等待本次人工确认；草稿无该审批 | 既有学生提交决定，模式/账号切换不能重用失效计划 |
| CX-NATIVE-DIALOG-01 | 既有保留 | 只接受已授权动作的一次匹配 JS confirm | 既有原生确认限定决定不变 |
| CX-ACCOUNT-CHANGE-01 | 既有授权边界保留 | 仅明确请求退出/换号时轮换账号，随后直接执行；模式切换不轮换 | 所有者明确要求手动退出换号、无需重复总确认；Issue #3 要求继续保留 |
| CX-SIGNIN-OUT-01 | 既有排除范围保留 | 签到/刷课仍不可达 | 既有课程/作业范围未扩展 |

本次新增、删除、改造人工审批断点均无；最终仍只有学生最终提交 1 类人工审批，待决 ID 为零。账号/模式必要输入与失败恢复属于技术条件；原请求 ID 由模型生成/复用，不要求用户提供。验证码、二次认证、DPAPI 用户身份、浏览器锁和执行权限为外部事实，不宣称绕过。所有者当前修复 Issue #3 的请求覆盖后台模式及同账号恢复，明确要求继续保留原审批；没有待决新断点或泛化发布确认。

### 验证边界

新增后台专项测试已通过，包括真实临时 Chrome 可见窗口→无头、会话级 Cookie/sessionStorage、两角色课程/作业、关闭浏览器并重建服务对象后恢复、登录失效提示、退出撤销恢复、重复/丢失响应及独立浏览器保留。所有数据/页面均为合成，未连接真实学校账号；真实无头风控/租户兼容性、实际客户端加载和教师/学生真实写回仍需用户测试环境验收。完整回归结果见 docs/validation.md，不能用版本升级或合成网页替代真实平台证明。Issue 关闭另待所有者确认，不在发布时自动关闭。

以下为历史审查：

## 0.2.0：统一账号及手动退出/切换

所有者要求全部超星组件共用登录，并可手动要求退出、重新登录其他账号；首次升级明确选择不沿用已有学生账号，下次使用重新登录。本次源码和市场更新实现该选择，不为测试改动真实旧账号、窗口或安装配置。

### 最终入口复核

- plugin.json onboarding → 新 chaoxing-account/SKILL.md；teacher/student 正文及 workflow 引用统一账号 Skill。三份 agents/openai.yaml 均明确 allow_implicit_invocation: true。
- 两角色 mcp.json → main.py 的 12 个工具 → 服务 main.py 的共享账号路由。新 MCP 在业务 POST 前验证 health.account_scope=shared，不能使用旧服务却声称共享。
- Browser → Accounts：shared-account.json 固定当前阶段和退出/重登幂等回执；两端 endpoint/login 只解析当前 shared-GENERATION 配置，不读取或复制旧角色 Cookie。新状态文件原子写入；旧目录和 SQLite 历史保留，不添加清理/GC。
- logout/relogin → 原子轮换阶段 → bridge.cjs close_shared_browser：仅对受管共享配置的回环 CDP 清理 Cookie/关闭浏览器；不猜退出 URL、不终止任意 PID、不关闭日常浏览器。重复请求及进程恢复沿同一 request_id，不再次轮换或退出后来的新账号。
- Engine 继续按角色限定动作和字段；快照/计划新增 account_generation 绑定。轮换立即使两端 prepared 计划 invalidated；即使同 UID 重登也不能执行旧计划。未知写回不借新账号核验；写入和切号仍由现有服务锁串行化。

### 最终完整断点与决定

| ID | 来源/变化 | 最终触发和处理 | 决定依据 |
|---|---|---|---|
| CX-TEACHER-WRITE-01 | 既有保留 | 用户明确要求批改并提交时，展示预览后直接执行；保留作用范围、幂等与读回 | 所有者既有教师写回决定不变，账号共享不改变操作权限 |
| CX-STUDENT-SUBMIT-01 | 既有保留 | 学生最终提交需展示完整预览并等待本次明确确认；草稿无该确认 | 所有者既有学生提交决定不变，新账号不能重用旧计划或旧确认 |
| CX-NATIVE-DIALOG-01 | 既有保留 | 只处理已授权动作的一次匹配 JS confirm | 既有逐项决定不变 |
| CX-ACCOUNT-CHANGE-01 | 本次新增操作授权边界，无额外二次确认 | 仅用户明确要求退出/换号时调用 logout/relogin，随后直接执行；不因角色切换/读页失败擅自切号 | 本次所有者明确要求可随时手动退出重登；明确请求即执行，不增加泛化总审批 |
| CX-SIGNIN-OUT-01 | 既有排除范围保留 | 签到/刷课等仍不可达，与账号登录/退出无关 | 原有课程与作业范围未扩展 |

最终人工审批仍 1 类：CX-STUDENT-SUBMIT-01。账号切换本身按用户明确请求执行，无重复等待确认。验证码/二次认证等平台输入保留为外部事实；request_id 由模型生成并复用，不要求用户提供。transition_pending 是技术恢复条件，不是人工批准。旧账号来源由所有者明确决定不采用，无待决 ID。

### 验证与限制

共享账号专项测试通过：两端同阶段与配置、重启持久化、退出/重登幂等、响应丢失恢复、旧快照/计划跨阶段拒绝、旧服务拒绝。真实 Chromium 的临时共享配置注入合成会话，两角色读回同一会话；退出仅关闭共享浏览器，不影响另一个独立浏览器；重新检查保留配置可确认 Cookie 已清理。服务 HTTP/MCP 路径验证统一账号与两端重复退出回执。

最终完整回归 100 项，99 通过、1 项真实 Codex 安装集成默认跳过；超星专项 18 项通过。三份 Skill 结构/策略、版本 0.2.0、内容锁、catalog 校验和变更检查通过。新增 accounts.py 和所有运行时引用均已复核，所有者的“不沿用旧账号”决定和旧计划失效要求已落实。

真实学校账号不会为此次测试自动迁移或退出，首次使用需按所有者选择在新共享窗口重新登录；本次未重新验收真实教师写回/学生提交。0.1.1 的真实学生只读证据不代替新共享登录的真实账号验收。完整测试/版本/目录结果见 docs/validation.md。

以下为 0.1.1 及更早版本的历史审查，其中旧的分角色登录说明不适用于 0.2.0：

## 0.1.1：Issue #1 导航与诊断

复核最终 plugin.json → 两角色 Skill / workflow → mcp.json → main.py → chaoxing-browser main.py/core.py → browser.py → bridge.cjs。课程入口在真实菜单加载后点击“课程”，不再假定 t=course 已切换 iframe；作业导航识别精确标签的原生 a/button/role/onclick 菜单，多个目标拒绝猜测。等待课程/作业列表可读，无法导航时即使提供 url 也不伪报已切页。读取时对瞬时 iframe 导航/分离做有限只读重试，写回不重试。保留快照指纹、身份、上下文、分数、幂等及原生确认规则。

bridge 返回明确错误类别；Python 即使收到非零退出码也先解析安全 JSON，分别报告 LOGIN_REQUIRED、NAVIGATION_NOT_FOUND/AMBIGUOUS/NOT_READY、PAGE_NOT_READY/TIMEOUT、UNSUPPORTED_PAGE 等。只在明确登录页时报告登录需求，不从超时推断过期。错误不暴露原始 stderr、Cookie 或页面参数。

### 最终断点表

| ID | 最终处理与触发 | 所有者适用决定 |
|---|---|---|
| CX-TEACHER-WRITE-01 | 保留预览、幂等和读回；明确要求批改并提交后直接执行，新增导航不改变写回 | 既有教师端明确提交不重复确认决定 |
| CX-STUDENT-SUBMIT-01 | 保留最终提交前展示内容并等待本次确认；草稿无新增确认 | 既有学生端最终提交确认决定 |
| CX-NATIVE-DIALOG-01 | 仍仅处理当前已授权操作的一次匹配 JS confirm，不批准其他弹窗 | 既有教师/学生限定原生确认决定 |
| CX-SIGNIN-OUT-01 | 签到/刷课等仍不可达 | 原有课程与作业范围，不新增签到能力 |

新增/删除人工断点：无；最终包内人工审批仍 1 类 CX-STUDENT-SUBMIT-01；待决 ID：无。导航不支持时的技术拒绝、目标必要输入和登录认证不是新增包内审批。两份 Skill allow_implicit_invocation: true 不变，服务和插件均升至 0.1.1，仍只发布 Gogs，不安装到用户真实环境。

真实隔离 Chromium 夹具已复现“参数无效直到点击课程菜单”和非 a 标签的作业菜单，新增课程中转页延迟跳转、菜单隐藏重复文字；含动态 iframe、临时 context 销毁、歧义拒绝及零写请求回归。原教师评分/退回、学生草稿/提交路径保持原验证。所有者同意后复用原独立学生配置打开窗口并人工登录，在临时新标签只读实测：课程列表、原生课程链接进入、作业列表及 iframe 检查均通过；不改原标签，不评分或提交，不更改真实插件安装/配置。该结果只证明当前学生测试租户的只读路径，不代表全部学校、教师写回或学生提交均已实测。完整结果见 docs/validation.md。

以下为 0.1.0 历史来源及原始融合审查：

## 来源与范围

本次为新融合插件：两个本地 stdio MCP、两份运行时 Skill、chaoxing-browser 0.1.0 配套服务。以有许可的学生题目提取和课程导航为基础，独立实现教师写回、角色隔离、预览、幂等日志及读回。固定来源/许可见服务包 SOURCES.md；不复制无明确项目许可的候选。

Han-maker-wp/xuexitong-cli-skill：5d3cc47baff692ab67f4cc84c8e85c5730bfbc2e，MIT。wearemy008/chaoxing-course-automation：0542c0b429952dad4522bdba5051a4c369499383，MIT。原始 Git 文件归档在服务 upstream/source-evidence.zip，运行副本与证据分开。Playwright Core 1.66.0 为 Apache-2.0，固定包、摘要、LICENSE/NOTICE 及其内部第三方许可随服务分发。

## 实际检查覆盖

| 最终入口 | 已检查的实际路径与行为 | 检查及运行范围 |
|---|---|---|
| plugin.json / mcp.json | 两个 role 参数指向插件根 main.py；无 Hook、全局安装器或远程 MCP | manifest/协议启动、两角色工具发现与 health 子进程实测 |
| skills/chaoxing-teacher 与 chaoxing-student | 两份 SKILL.md、各自 agents/openai.yaml 和 references/workflow.md | 全文复核自动选择、角色路由、预览/提交、未知结果及平台数据处理 |
| 插件 main.py:22,65,95,107 | 回环服务身份、禁重定向、不走代理、固定工具分发、MCP 通知/错误与截图 | 不改 Codex 配置/缓存、不调用安装器；自定义 HOME 明确传入 |
| 服务 main.py | 认证的 health/call/shutdown、请求大小、角色与操作白名单、串行化及独占数据目录 | 临时 HOME 实测准备/重复启停、认证与干净退出 |
| 服务 core.py | 快照与身份绑定、角色权限、分数有限值/范围、计划预览、学生确认分支、SQLite 状态与原子认领 | 断点、重复调用、解释变化重用计划、响应丢失、进程恢复和只读核验测试 |
| browser.py → bridge.cjs | 固定依赖摘要/受限解包、Node/浏览器检测、独立角色目录、回环 CDP、固定业务操作、表单写入、原生按钮与确认、重新访问读回 | 真实隔离 Chromium 中的嵌套页面、另一个桥接进程接入/断开、评分/退回/草稿/提交四条路径；没有连接真实平台 |
| upstream/extract_questions.js | 实际题根、类型、选项、图片、富文本引用与返回值 | 原 MIT 提取函数作为只读页面回调；没有加载上游 Skill 工作流 |
| vendor/playwright-core.tgz | 包元数据/许可、index.js → bootstrap/coreBundle 的浏览器 API 入口；仅调用 connectOverCDP/页面/框架/控件相关 API | 无外部 npm 依赖或生命周期脚本，不运行 CLI、安装器、MCP Server 模块或下载浏览器；不声称逐行审计完整第三方浏览器引擎 |

## Skill 自动选择

chaoxing-teacher 与 chaoxing-student 均为本项目新增工作流，agents/openai.yaml:5 明确 allow_implicit_invocation: true。描述按角色与任务匹配；不要求每轮调用、不扩大提交范围、不覆盖平台或宿主权限。上游归档不作为运行时 Skill 注册。

## 最终完整断点与逐项决定

| ID | 来源/变化与证据 | 最终触发条件及影响 | 所有者决定与适用范围 | 状态/验证 |
|---|---|---|---|---|
| CX-TEACHER-WRITE-01 | 新增教师写回层；teacher/SKILL.md:18–20；core.py 的 prepare/execute | 明确请求批改并提交时展示预览后直接写回；明确请求退回时执行相应计划。仅建议/查看不触发写入。不增加教师端重复人工确认 | 本次逐项决定：已明确要求批改并提交时直接执行，保留预览、幂等与读回；该选择题已包含评分、评语及退回重做范围 | 已落实，无人工等待分支；离线测试评分和退回 |
| CX-STUDENT-SUBMIT-01 | 上游学生 SKILL.md:28 默认暂存/明确提交；最终 student/SKILL.md:16，core.py execute 的 confirmation 分支 | 最终提交前展示完整内容及目标，等待用户明确同意；确认仅适用于本次计划。草稿无该确认 | 本次逐项决定：最终提交前展示内容并等待确认；暂存不增加确认 | 修改后保留 1 类；缺少确认不写，确认后只执行一次 |
| CX-NATIVE-DIALOG-01 | 上游 cx.mjs:95 全局接受 dialog；最终 bridge.cjs execute 中的限定处理 | 仅处理当前已授权动作的一次、文本匹配的原生 JS confirm；其他弹窗不自动批准。学生最终提交必须先通过上面的用户确认 | 对应教师不重复确认、学生只在最终预览后确认的逐项决定；不批准其他/无关动作 | 全局无条件接受已删除；限定分支离线退回/提交实测，不新增人工审批 |
| CX-SIGNIN-OUT-01 | 上游学生 SKILL.md:30 的签到本人证据/逐次确认；最终包无签到入口、无上游 Skill 运行注册 | 本次请求是课程章节与作业；签到、人脸/二维码证据和刷课未作为融合能力提供，其审批没有被绕过 | 按所有者接受的教师/学生作业融合方案范围导入；不将未请求的签到功能带入 | 不可达，不计入最终包内断点；保留真实平台限制 |

最终包内人工审批共 **1 类：CX-STUDENT-SUBMIT-01**。教师端无新增重复审批；未决 ID：无。最终完整表在发布前报告所有者；已有发布请求和对应逐项决定，不追加总发布确认。

## 外部事实、必要输入与验证边界

- 平台账号认证、验证码、二次认证、课程权限及 Codex/OS 执行审批仍由各自平台控制，不能通过自动选择策略取消。login 明确让用户在独立浏览器登录，不在对话中传递密码、Cookie 或令牌。
- 用户已选择提供测试环境、在成品就绪后本机登录验证。因此本次交付为明确标注的实验版，真实学校/租户网页和服务端实现未完成验收；没有把模拟夹具当作生产成功证据。模板不支持、身份/目标缺失或读回不足时拒绝/返回 unknown，不新增“是否继续”的泛化审批。
- 课程、作业、学生、量表上限、原生控件 ID 是必要任务输入；不能省略或猜测。账号/页面变化和分数校验是自动技术检查，不是人工审批断点。
- 浏览器与 Node 为已有运行环境，本包不自动安装它们；Playwright 随项目分发，无 npm/pip 安装阶段。本机其他同用户进程可能访问调试浏览器，因此独立角色窗口只在任务需要时使用。
- 数据与评分依据保存在本机服务数据目录。截图/页面内容只经本地 MCP 返回 Codex；本包不另配 AI API，不上传到插件作者服务。
- 未提供附件自动上传、特殊考试、自定义页面控件、刷课或签到。此类新增能力需另行检查，不继承“删除所有未来断点”的授权。

## 验证及发布结论

两份 Skill 结构/引用及自动选择策略、固定依赖内容、目录锁定和市场验证通过。Windows 离线 Chromium 四条原生操作路径、跨进程桥接和临时 HOME 的服务/MCP 测试通过；响应丢失与进程中断后的 unknown 不重提，必须只读核验。完整回归 58 项，其中 57 项通过，真实 Codex 安装测试按边界跳过 1 项；最新结果见 docs/validation.md。便携包与 CI 分别记录，不能用静态检查替代真实客户端加载。

可按已定规则发布实验版。**本次不安装到用户真实 Codex、不改配置、不启动真实账号浏览器或部署个人后台服务。** 发布不等于已安装或真实平台验收完成。
# 0.4.22 / chaoxing-browser 0.4.20：教师作业分页资源

教师作业分页只放行受限官方只读静态资源和已核验列表请求，拒绝非 GET、未知接口及重定向，并在页码和列表稳定读回后确认；保持批阅链接和评分保护。根 AGENTS.md 与 docs/templates/AGENTS.md 已审查，现有只读、绑定和隐私规则覆盖，无需修改；无新增、删除或未决人工审批断点。真实资源模板待复测。

# 0.4.21 / chaoxing-browser 0.4.19：只读教师作业清单

作业链接未获支持时仍可只读列出绑定课程的题名、班级及待批数，并安全分页；不可识别计数标记 unknown，不能从只读行生成批阅选择。根 AGENTS.md 和 docs/templates/AGENTS.md 已审查，现有只读、账号和评分授权规则覆盖，无需修改；无新增、删除或未决人工审批断点。真实页面待复核。

# 0.4.20 / chaoxing-browser 0.4.18：批阅链接字段来源诊断

在页面内存中比较额外键与同页字段，仅返回来源匹配计数，不返回未知键名或值，不改变导航与评分保护。根 AGENTS.md 与 docs/templates/AGENTS.md 已审查，现有隐私与账号规则覆盖，无需修改；无新增、删除或未决人工审批断点。真实页面待核对。

# 0.4.19 / chaoxing-browser 0.4.17：批阅链接额外键诊断

对未知键只统计类别、长度和重复数量，固定安全字段名按白名单返回；不返回未知名称或参数值，不改变导航及评分保护。根 AGENTS.md 和 docs/templates/AGENTS.md 已审查，现有隐私与账号规则覆盖，无需修改；无新增、删除或未决人工审批断点。真实额外键仍待核对。

# 0.4.18 / chaoxing-browser 0.4.16：作业行过滤诊断

只读统计作业行结构、账号绑定与链接校验阶段，不返回参数值，不改变允许条件或写入保护。根 AGENTS.md 和 docs/templates/AGENTS.md 已审查，现有隐私和账号规则覆盖，无需修改；无新增、删除或未决人工审批断点。真实过滤原因待复测。

# 0.4.17 / chaoxing-browser 0.4.15：独立教师课程总览

允许教师在后台新建受限官方课程总览标签，校验账号、站族、只读跳转及原生课程导航；不操作其他标签，不改变评分授权。根 AGENTS.md 与 docs/templates/AGENTS.md 已核对，现有多会话隔离、账号和只读规则覆盖，无需修改；无新增、删除或未决人工审批断点。真实页面仍待验证。

# 0.4.16 / chaoxing-browser 0.4.14：细化跳转脱敏诊断

只读诊断增加固定路径词和未知段、未知键的类型与长度、课程编号等值位置；不返回未知原文或参数值，不放宽跳转或评分写入保护。根 AGENTS.md 和 docs/templates/AGENTS.md 已审查，现有隐私、账号绑定及只读边界覆盖，无需修改；无新增或删除人工审批断点。真实重定向仍需核验。

# 0.4.15 / chaoxing-browser 0.4.13：课程重定向脱敏诊断

保留课程跳转拒绝边界，仅通过双层白名单返回主机、路径类别、键名、值类型与长度以及课程身份比较结果；未知内容不透传，不记录参数值。根 AGENTS.md 与 docs/templates/AGENTS.md 已核对，现有账号保护、隐私和只读规则覆盖，不需修改；无新增、删除或未决人工审批断点。实际拒绝路径待现场读取。

# 0.4.14 / chaoxing-browser 0.4.12：教师课程原生目标页

支持以已观察的受限教师课程目标链接新建后台只读标签，验证站族、账号、课程及完整原生地址，并区分链接、重定向、请求和绑定错误；不修改其他标签或放宽写入保护。根 AGENTS.md 与 docs/templates/AGENTS.md 已审查，既有会话隔离、账号绑定和只读规则覆盖，无需修改；无新增、删除或未决人工审批断点。真实页面验收待完成。

# 0.4.13 / chaoxing-browser 0.4.11：独立课程标签

新增受限的后台独立只读课程标签，校验原生入口和重定向的站族、课程与账号，保留其他页面及既有写入保护。根 AGENTS.md 和 docs/templates/AGENTS.md 已审查，现有多聊天隔离、只读和账号绑定规则覆盖，无需改动；无新增或删除人工审批断点，真实课程场景待验证。

# 0.4.12 / chaoxing-browser 0.4.10：绑定教师作业导航

教师作业列表按当前页、账户、课程、原生作业及完整班级绑定，提供受限分页与新后台页批阅读取；校验列表变化、链接来源、目标身份和可见题名班级，不自动写分。根 AGENTS.md 和 docs/templates/AGENTS.md 已审查，现有共享账户、明确批改授权和写回保护覆盖此变更，不需改规则；无新增、删除或未决人工审批断点。实际分页和目标页仍需验证。

# 0.4.11 / chaoxing-browser 0.4.9：教师作业列表只读诊断

对教师作业列表增加脱敏 DOM 结构诊断，并拒绝未绑定目标的模糊批阅导航；不读取表单值或事件源码，不引入写入。仓库根 AGENTS.md 和 docs/templates/AGENTS.md 已核对：既有只读、身份绑定、批改授权和共享数据保护覆盖该变更，无需修改；无新增、删除或未决人工审批断点。真实页面结构及后续精确导航仍待验收。

# 0.4.10 / chaoxing-browser 0.4.8：教师课程入口

教师课程总览新增受限的“我教的课”导航，检查官方课程页、可见唯一入口及页面状态；点击一次并有界等待，无法确认时返回未确认状态。保留账号绑定、批改写入计划和既有人工确认边界。根 AGENTS.md 与 docs/templates/AGENTS.md 已审查：既有共享账号、后台操作和明确评分授权规则已覆盖此导航，无需修改。本机全局规则不变。无新增、删除或未决的人工审批断点；真实页面和批改写入须单独验收。

# 0.4.7 / chaoxing-browser 0.4.5：认证就绪修复审查

本次修复存活端点但没有可用认证页仍返回可用，以及认证可见阶段被UID/空白页过早判为完成的问题。检查实际服务browser.py、bridge.cjs、后台监护与调用入口，保留同一profile、账号代次、加密检查点和已存在的操作计划；模式切换等待实际拥有的浏览器进程退出，不以旧端点短时消失代替。认证页通过固定官方入口准备。可视路径先无窗口启动，再用支持的CDP非激活创建窗口；无法核实不启动前台替代。

逐项复核下方既有断点与决定：教师已明确评分写回授权、学生最终提交确认、账号退出/切换的明确请求、平台认证/验证码输入、范围绑定与未知操作不重放均保留。新错误状态是技术诊断，不新增人工审批；新增、删除和未决人工断点均为0。依据为所有者本次修复全部开放Issue及既有统一登录、静默启动和账号共享要求，不能由插件自行授予其他用户权限。

仓库根AGENTS.md与docs/templates/AGENTS.md分别检查，无需修改：已有首次非激活、真实窗口读回、必要认证、后台业务、共享账号及文件保护规则已覆盖本次实现。没有自动改本机全局指令。实际平台课程读取与合成认证验收分别记录，不凭发布或UID推定真实登录。

## 既有完整审查与决定

- 0.4.23：仅增加教师列表只读分页与资源策略诊断，复核仓库根 AGENTS.md 与分发模板，无规则或人工确认断点变化。

- 0.4.24：修复零高度分页容器的可见按钮识别，复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.25：空列表页安全翻页及批阅参数脱敏诊断；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.26：增加批阅链接参数绑定的只读诊断；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.27：增加教师单班作业的受限只读入口；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.28：增加原生批阅候选拒绝原因的脱敏计数；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.29：支持未绑定班级原生链接的隔离只读探测，仍不允许评分；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.30：增加只读目的页班级结构脱敏计数；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.31：增加班级原生链接的只读绑定诊断；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.32：增加目的页静态班级绑定证据的脱敏诊断；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.33：增加独立沙箱动态只读探测；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.34：增加隔离批阅探测失败阶段的脱敏回执；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.35：以独立执行环境校验动态只读探测来源；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.36：修复真实 HTTP 动态只读响应的隔离策略生效；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.37：支持原文档解析器声明的官方嵌套静态资源；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.38：修正声明资源相对路径基准并增加脱敏依赖诊断；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.39：增加静态依赖相关性脱敏诊断；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.40：支持原文档唯一声明的受限官方静态资源；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.41：检查批阅页原生框架和事件结构；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.42：增加隔离断网班级控件单次探测；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.43：识别原生自定义班级菜单的只读结构；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.44：核对班级菜单与原生隐藏字段绑定；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.45：增加断网原生班级选项探测；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.46：在断网隔离页支持原生内联班级选项控件；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.47：适配隔离班级选项的非动作装饰并输出固定拒绝类型；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.48：只读核对被阻断的原生班级导航；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.49：增加冻结导航的作业字段形态诊断；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.50：只读核对原始批阅页面的作业与答卷入口关联；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.51：增加限定目标的原生待批名单只读入口；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.52：校验重复的专用作业字段并补充固定拒绝原因；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.53：核对原生批阅跳转参数的页面来源；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.54：区分原生筛选控件与动作参数，并扩展名单结构核对；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.55：核验原生筛选控件到只读查询的调用链；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.56：以原生班级切换请求及其目标校验读取名单；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.57：兼容原生班级控件的不同属性名；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.58：按原生班级事件及双树控件一致性核验只读跳转；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.59：兼容原生班级切换中的空筛选项；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.60：增加班级切换拒绝规则的脱敏诊断；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.61：兼容原生只读切换的非触发状态和空回跳字段；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.62：核对原生班级切换状态字段的页面证据；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.63：添加原生作业列表班级筛选与回读；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.64：诊断原生列表筛选请求的绑定差异；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.65：适配原生精简班级筛选请求并核对筛选后列表；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.66：核对已选班级的原生批阅页和名单绑定；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.67：诊断动态待批名单并识别原生卡片结构；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.68：兼容筛选列表翻页后的班级标题回读；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.69：兼容筛选后列表的未绑定框架班级字段；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.70：识别并受限读取原生动态待批名单；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.71：兼容原生待批名单查询的作业编号别名；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.72：兼容原生名单请求的浏览器事件顺序；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.73：识别浏览器预先阻断的原生名单请求；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.74：识别原生批阅名单中的学生行与控件；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.75：兼容原生名单的姓名列及答卷控件；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.76：核对原生名单控件与单份答卷读取；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.77：兼容原生名单中的隐藏评分输入并诊断行识别；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.78：区分同一名单行的批阅与其他操作；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.79：核对原生答卷跳转的附加参数来源；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.80：核对原生答卷跳转的空字段；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.81：兼容原生答卷内容及绑定资源读取；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.82：兼容原生多题答卷的题面及作答结构；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.83：统一原生答卷编号别名的身份校验；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.84：区分原生题干、学生答案和参考答案；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.85：识别原生学生作答截图及附件；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.86：按原生学生标签及同级作答区域识别截图和附件；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.87：绑定原生学生答案标签，支持核验名单分页与指定学生只读查看；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.88：添加拒绝的作答资源脱敏来源分类，不放宽读取权限；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.89：读取已核验的原生图片服务静态路径；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.90：诊断题目同级附件归属，不读取未确认身份的材料；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.91：修正题级附件的脱敏结构诊断；复核根规则与分发模板，无规则或人工确认断点变化。

- 0.4.92：增加绑定名单的原站评分控件只读检查，禁写且不构造评分动作；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.93：补充原生控件只读入口会话检查和失败阶段诊断；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.94：修正原文安全策略回读并细化检查阶段；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.95：区分原生页面与被阻止的子框架导航；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.96：只读诊断原生评分表单的绑定字段；复核根规则和分发模板，无规则或人工确认断点变化。

- 0.4.97：绑定原生教师评分页、待批学生和提交回执，拒绝重复操作；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.98：修复评分绑定字段次序影响复核，保持逐字段严格比较；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.99：支持无参考答案时绑定学生图片并只读诊断客观题调分结构；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.100：按唯一学生标签及直接相邻答区绑定无参考答案材料；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.101：按独立相邻学生标签核对无参考答卷；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.102：修复无参考答案的学生答区父容器识别；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.103：绑定并预览可验证的原生客观题评分选项；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.104：只读诊断客观题菜单和填空评分结构；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.105：按平台原生选项绑定客观题及唯一错误填空改分；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.106：修复客观题隐藏分数只读回执核验，未知状态仍禁止重发；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.107：支持指定平台云盘静态原图及未知回执分层诊断；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.108：增加云盘主机与原始分值只读分类，不解除未知操作锁定；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.109：受限支持明确前置停止的评分安全续接和指定平台云盘静态原图；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.110：仅在原提交前停止凭据完整且原答卷复核通过时恢复绑定；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.111：只读核验已批答卷的原成绩及修改入口；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.112：按平台原生筛选只读查找已批名单；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.113：识别含四个状态选项的原生已批筛选；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.114：修复延迟原生状态筛选的只读捕获并诊断筛选失败；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.115：核验并读取平台筛选产生的无分页原生请求；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.116：按原始键值核验已批列表的紧缩筛选请求；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.117：只读核验已批列表行结构与明确空状态；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.118：核对已批筛选下的提交状态、原分与只读查看入口；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.119：只读核验已批答卷逐题原分与总分一致性；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.120：适配已批试卷客观与主观题原生计分区层级；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.121：只读预览绑定原回执的已批成绩更正，执行仍禁用；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.122：只读诊断已批更正表单核验阶段；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.123：只读核验更正前评语，不调用未初始化富文本编辑器；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.124：仅允许已核验单题更正，经唯一请求和独立逐题回读确认；复核根规则及分发模板，无规则或人工确认断点变化。

- 0.4.125: Preserve bounded evidence of deferred student submission carriers before sanitization; keep ambiguous empty answers unconfirmed. Synthetic isolated navigation tests cover student, teacher, reference, and whole-document attachment scopes.
- 0.4.125: When all incorrectly judged blanks of a pending question are explicitly assessed correct, bind their positions and execute verified provider-native marks sequentially; preserve original no-replay safeguards and require final per-blank readback. Synthetic grading fixtures cover multi-step drift and refusal.
- 0.4.125: Resolve independent browser/CDP event ordering for declared static resources using a bounded held-route wait and the same origin, frame, parser and no-redirect gates. Synthetic tests cover delayed parser evidence and fail-closed negative paths; actual original incident cause remains unproven.
- Repository AGENTS.md and docs/templates/AGENTS.md reviewed: no rule change needed; the existing teacher grading authorization and native readback constraints remain unchanged, while parser timing and per-blank binding are internal implementation details.
- 0.4.126: Add bounded, value-free diagnostics for fail-closed multi-blank checks and for a refused teacher-course redirect template. No authorization, route allowlist, retry or UNKNOWN-claim policy changed. AGENTS.md and docs/templates/AGENTS.md remain applicable without changes.
- 0.4.127: Expose only validated fixed-enum redirect diagnostics in Python error summaries. Unknown keys and URL values remain redacted; no navigation permission or grading policy changed. AGENTS.md and distributable template require no changes.
- 0.4.128: Add fixed-enum evidence for course candidate, source redirect, origin and options. Unknown destinations remain blocked; no authorization or grading policy changed. Existing root and distributed AGENTS rules remain applicable.
- 0.4.129: Add bounded, passive teacher-portal and refused-redirect diagnostics, and verify each native blank correction settles before the next. Unknown destinations and uncertain operations remain blocked. Reviewed root AGENTS.md and distributed template; neither needs modification for this scoped adapter change. Live course and multi-blank behavior remain to be verified.
- 0.4.130: Classify unbound teacher portal structure and match the exact official portal frame host when collecting passive source evidence. Unknown destinations remain refused. Root and distributed AGENTS rules remain applicable; no permission or approval change. Real course and grading acceptance remain outstanding.
- 0.4.131: Add source-page-bound passive course redirect evidence and classify adjacent portal structure. Unknown redirect targets remain blocked; no grading authority or uncertain operation policy changes. Root and distributed AGENTS rules remain applicable; real course and grading acceptance remain outstanding.
- 0.4.132: Expose fixed, value-free rejection stages for the source-bound course diagnostic. Navigation and grading protections remain unchanged; root and distributed AGENTS rules remain applicable. Real entry and grading verification remains outstanding.
- 0.4.133: Permit a unique visible native course link despite provably hidden copies, retaining rejection for visible or uncertain duplicates and unsafe contexts; add value-free duplicate counts. This only affects the blocked redirect diagnostic. Root and distributed AGENTS rules remain applicable. Real entry and grading verification remains outstanding.
- 0.4.134: Bind equivalent visible anchors only when they belong to one verified teacher course card; classify unsupported card structures without exposing content. The redirect remains blocked. Root and distributed AGENTS rules remain applicable; real entry and grading verification remain outstanding.
- 0.4.135: Recognize the observed adjacent DIV course-card shape for passive source binding with strict unique course, role marker and stability checks. The redirect remains blocked. Root and distributed AGENTS rules remain applicable; real entry and grading verification remain outstanding.
- 0.4.136: Expose fixed, value-free course-card refusal categories without changing navigation or scoring protections. Root and distributed AGENTS rules remain applicable; real entry and grading verification remain outstanding.
- 0.4.137: Support deeper stable native course-card links with strict scope and report all fixed refusal categories. Redirect destinations remain blocked. Root and distributed AGENTS rules remain applicable; real entry and grading verification remain outstanding.
- 0.4.138: Recognize isolated passive menu lists and hidden data fields in course cards, with fixed structural diagnostics; block interactive or cross-course structures and all redirect targets. Root and distributed AGENTS rules remain applicable; real entry and grading verification remain outstanding.
- 0.4.139: Recognize an isolated menu subtree without links or controls in the source card; its handlers are never executed. Redirect remains blocked and other scope checks unchanged. Root and distributed AGENTS rules remain applicable; real entry and grading verification remain outstanding.
- 0.4.140: Add an explicitly requested, source-bound, one-hop read-only course shell probe. It blocks scripts, extra requests, and writes, and does not create a grading capability. Missing Content-Length is checked after response body retrieval, not streamed. Root and distributed AGENTS rules remain applicable; real course and grading verification remain outstanding.
- 0.4.141: Add closed-vocabulary checks for refused shell targets without exposing query keys or values. GET gating is unchanged. Root and distributed AGENTS rules remain applicable; real course and grading verification remain outstanding.
- 0.4.142: Classify action-word boundaries and source-script context for refused shell targets using fixed enumerations. GET gating is unchanged. Root and distributed AGENTS rules remain applicable; real course and grading verification remain outstanding.
- 0.4.143: Expose only a narrowly validated non-credential option name for refused shell diagnostics. Query values, URLs and identities stay private; GET gating remains unchanged. Root and distributed AGENTS rules remain applicable; real course and grading verification remain outstanding.
- 0.4.144: Compare observed shell options against publicly documented teacher-course link examples and report the remaining single-character option only under strict source and identity binding. Unknown targets remain blocked. Root and distributed AGENTS rules remain applicable; real course and grading verification remain outstanding.
- 0.4.145: Allow a bounded longer CDP connection for direct reads, with sanitized failure stages; writes and their nested reads retain their prior timeouts and no retry. Root and distributed AGENTS rules remain applicable; real connection, course and grading verification remain outstanding.
- 0.4.146: Add teacher-only, account-generation-bound metadata audit of explicitly supplied answer snapshot identifiers. The audit does not attach to, modify or close pages. Root and distributed AGENTS rules remain applicable; real recovery, course and grading verification remain outstanding.
- 0.4.147: Permit explicitly requested release of task-owned inert answer snapshots only after exact generation, target, URL, account and document checks; record attempts and never repeat an uncertain close. Root and distributed AGENTS rules remain applicable; real recovery, course and grading verification remain outstanding.
- 0.4.148: Allow one sandboxed shell read for the exact observed native redirect with needVirtualApproved=0, mooc2HideHead=0 and m=0, after source and identity checks. The first two appear in published educational course links; m semantics remain undocumented. No grading authority is created. Root and distributed AGENTS rules remain applicable; real course and grading verification remain outstanding.
- 0.4.149: Add bounded, value-free response classification to the one-hop shell probe without allowing additional requests. Root and distributed AGENTS rules remain applicable; real course and grading verification remain outstanding.
- 0.4.150: Allow one verified native teacher landing hop in the sandboxed shell probe, binding its account, course and cpi and retaining all write restrictions. Root and distributed AGENTS rules remain applicable; real course and grading verification remain outstanding.

- 0.4.151: Add only redacted static structure counts to the identity-bound read-only course shell probe. Existing request and grading gates remain unchanged. Root AGENTS.md and distributable rule templates were reviewed; no rule change is required for internal diagnostics.

- 0.4.152: Classify only redacted menu and identity evidence within the already bound read-only course shell; no additional request or grading authority. Root AGENTS.md and distribution templates were reviewed; no rule change is required.

- 0.4.153: Add opt-in source-bound anonymous static menu-script diagnostics; runtime execution and business requests remain blocked. Root AGENTS.md and distribution templates were reviewed; no rule changes are required.

- 0.4.154: Align inert link checks and report redacted static menu-probe gates. Existing account, network and grading restrictions remain. Root AGENTS.md and distribution templates were reviewed; no rule changes are required.

- 0.4.155: Bind the exact same-control work label with inert numeric badges; reject conflicting labels and nested actions. Source, network and grading gates remain unchanged. Root AGENTS.md and distribution templates reviewed; no rule change needed.

- 0.4.156: Isolate each anonymous declared-script request and return redacted rejection categories. No script execution, credentials, business GET or grading access added. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.157: Isolate upstream static response cookies within per-resource anonymous contexts; clear and verify storage before returning the read-only result. No credentials, business GET, script execution or grading access added. Root AGENTS.md and templates reviewed; no rule change required.

- 0.4.158: Optional offline isolated replay captures only redacted native menu-navigation evidence; all business requests and grading remain blocked. Root AGENTS.md and templates reviewed; no rule change required.

- 0.4.159: Redact and classify offline menu replay errors and listener/control presence. No network or grading access added. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.160: Replay the native menu in an isolated transient same-origin context with network blocked and verified storage cleanup. No business GET or grading access added. Root AGENTS.md and templates reviewed; no rule change required.

- 0.4.161: Classify offline native menu navigation attempts without exposing URLs or values. No business request or grading access added. Root AGENTS.md and templates reviewed; no rule change required.

- 0.4.162: Bind the observed native assignment list to the original teacher shell, identity and provider fields; admit a single scoped read-only GET only after validation. Existing grading locks remain. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.163: Read identity-bound hidden controls within inert form containers without importing forms; classify rejection. No write access added. Root AGENTS.md and templates reviewed; no rule change required.

- 0.4.164: Bind a provider role constant only when same-response declaration, native script use and observed target agree; retry one explicitly transient static read. Grading locks remain. Root AGENTS.md and templates reviewed; no rule change required.

- 0.4.165: Verify the provider role binding through isolated runtime, native script and observed iframe agreement; continue blocking unverified targets and preserving grading locks. Root AGENTS.md and distribution templates reviewed; no rule change needed.

- 0.4.166: Bind the observed native menu-generated read-only target to executed provider code, account and course fields; retain grading locks. Root AGENTS.md and templates reviewed; no rule change required.

- 0.4.167: Bind native first-list row filters to the verified shell and classify incomplete list responses; close unsuccessful temporary pages. Existing grading protections retained. Root AGENTS.md and templates reviewed; no rule change required.

- 0.4.168: Retain privacy-preserving first-list provenance across bridge processes, with fresh account, loader and frame verification. Grading locks unchanged. Root AGENTS.md and templates reviewed; no rule change required.

- 0.4.169: Bind the unique direct list frame while permitting inert descendant frames; retain loader and account checks. Root AGENTS.md and templates reviewed; no rule change required.

- 0.4.170: Restore source-bound native class selection and pagination via isolated control replay and verified read-only GETs. Existing grading locks retained. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.171: Report fixed rejection stages for teacher class filtering and pagination, preserving existing gates. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.172: Bind native class option identifiers and align paging diagnostics with execution. Teacher account and grading locks remain. Root AGENTS.md and templates reviewed; no rule change required.

- 0.4.173: Bind native pagination controls and allow a bounded single roster-read wait with diagnostic status. No automatic retry or grading lock changes. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.174: Add an explicit roster-only read and passive evidence diagnostics for embedded materials and objective-score controls; preserve existing grading gates. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.175: Report fixed, sanitized stages on roster bridge timeout without changing grading, retry, lock or cleanup behavior. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.176: Bound and diagnose read-only roster preflight waits before navigation, preserving binding and cleanup gates. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.177: Isolate roster-only socket blocking to its own CDP session with a stricter connect-src policy; preserve binding and native GET gates. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.178: Extend passive objective-score diagnostics to uniquely bound questions without a menu; no new grading or write ability. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.179: Add bounded, sanitized roster-stage and failed multi-blank readback diagnostics; preserve all grading and identity gates. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.180: Distinguish fixed reasons for roster page-scope refusal while preserving empty-page and identity gates. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.181: Classify bound roster zero-row responses passively without granting empty-page or grading authority. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.182: Passively classify bounded roster row structures without exposing identities or weakening any refusal. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.183: Isolate selected-row roster shells and classify refused page status without weakening identity or write gates. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.184: Passively classify unknown roster status fragments without exposing personal data or granting grading authority. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.185: Report anonymous, bounded native roster identity evidence without exposing identifiers or changing any scoring gates. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.186: Classify native blank callback semantics passively within bound teacher inspections; no callback execution or scoring-gate changes. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.187: Classify roster capture refusal stages without altering requests, binding or write gates. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.188: Recover only uniquely bound direct student frame assets and classify bound grading callback provenance at two checkpoints; neither grants new scoring authority. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.189: Add bounded source-frame shape and script-observation failure categories, with short guarded completion wait; no additional scoring authority. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.190: Bind single- and multiple-blank receipt checks to ordered private field state and expose native file uploads only when separately declared student, answer, question and object identifiers all agree. Unproven provider field semantics and missing ownership declarations continue to refuse; real-site acceptance remains required. Root AGENTS.md and distribution templates reviewed; no rule change required.

- 0.4.191 candidate: Add bounded student chapter attachment discovery and private staged downloads, plus narrowly verified clear MP4 candidates. Preserve page/account binding, explicit student final-submission approval and existing teacher gates. Root AGENTS.md and the distributable template were reviewed: the existing task-scoped authorized course material and explicit submission rules already cover this read capability, so no rule change is needed. Real-site media format and acceptance remain unverified.

- 0.4.192: Add an explicit Windows local account window, DPAPI-protected per-generation credential storage and narrowly guarded official-form assistance. Existing verified sessions take precedence; ambiguous identity, MFA, agreements and unknown outcomes remain manual. Root AGENTS.md and distribution template reviewed; existing account security and UI rules remain applicable. Actual expired-session authentication remains to be verified by the owner.

- 0.4.193 candidate: Keep the request ID in the service receipt and pass only the two bound page/resource IDs to the browser bridge. Classify explicit bridge failures separately from unknown outcomes. Existing root AGENTS.md and distribution template already cover retry and readback requirements; no rule change is needed. Real-site download and video acceptance remain pending.

- 0.4.194 candidate: Add bound native student chapter playback, pause and state inspection. Respect provider limits and unknown outcomes; do not expose arbitrary scripts, seek or media extraction. Root AGENTS.md and distribution template reviewed; existing account and task-scoped course rules apply without rule changes. Synthetic tests do not establish actual provider playback or audio access.

- 0.4.195: Launch the authorized local login editor minimized with an Explorer taskbar acknowledgement and a parent/child startup handshake; retain unsaved input until the user closes it. Existing account and authorization boundaries are unchanged. Root AGENTS.md and distribution template reviewed; no changes required.

- 0.4.196 candidate: Allow only the bound player’s visible provider error-dialog alternative. Do not expose arbitrary controls or bypass access restrictions. Existing AGENTS and distribution rules apply without changes; original-site recovery remains unverified.

- 0.4.197 candidate: Match the actual provider error dialog radio name when selecting its visible alternative. Current AGENTS and distribution template still apply. Real-site recovery remains unverified.

- 0.4.198 candidate: Expose only bounded, sanitized media error category, protocol and network state in player status, without media URL or raw errors. Existing AGENTS and distribution template remain applicable. Real-site diagnosis and recovery are pending.

- 0.4.199 candidate: Observe only attributable media request categories during an explicit native line switch, with bounded cleanup and no raw URLs, headers, credentials or bodies. Support both visible provider lines. Existing root AGENTS and distribution template apply without changes; real-site acceptance is pending.

- 0.4.200 candidate: Bound passive observation of an already authorized roster-only initial request and retain a sanitized terminal roster refusal in full; do not infer missing identities or alter automatic grading. Teacher guidance preserves platform automatic scores when only subjective grading is requested. Existing root AGENTS and distribution template need no change because triggers, authorization and dependencies are unchanged. Real-site acceptance remains pending.

- 0.4.201 candidate: Preserve only strictly validated bounded roster-shape refusals through the teacher MCP error boundary; generic errors remain capped. No new access, authorization, dependencies or instruction-template change. Live teacher roster acceptance is pending.

- 0.4.202 candidate: Expose a bound digest to compare a readonly answer preview and native grading page without exposing the source document or identities. External image/file bytes still require independent review; digest equality does not authorize a grade. Existing root AGENTS and distribution template need no change because triggers, authorizations and dependencies are unchanged. Live matching remains unverified.
