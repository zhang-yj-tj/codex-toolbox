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
