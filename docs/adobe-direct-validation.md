# Adobe 0.2.0 第三方扩展接入与验证

五个插件分别适配各宿主，不引入统一控制协议。上游 `vendor/source.zip` 与其许可证保留；运行载荷、可复查源码差异、接入 Skill 和 `IMPORT_REVIEW.md` 随各插件分发。Skill 仍允许自动选择。本次仅改市场源码及分发模板，不安装本机插件、不复制 Adobe 面板、不修改全局配置。

## 分别接入

| 插件 | 直接路径 | 后备及限制 |
|---|---|---|
| Photoshop | `photoshop.uxp_plugin.list/invoke/show/status` 使用 UXP Plugin Manager 和公开命令入口 | 保留原允许列表动作。需要目标公开命令；只有面板不能操作内部按钮。`invokeCommand` 返回只证明派发，不证明文档修改成功。 |
| After Effects | `ae_cep_status/extensions/open_extension/call` 使用独立签名 CEP companion、已认证的本地 HTTP 及厂商事件协议 | 原 Surehand 签名面板、29 个旧工具和脚本效果通道保留。已有 Ask/Read-only/Pause 不自动改变。参见 [AE 直接接入](../plugins/adobe-after-effects/direct/README.md)。 |
| Animate | 独立 CEP 请求队列及 `animate_*_cep_*` 工具处理枚举、协议登记和调用 | 与旧 JSFL 队列分开，旧 SWF 回调及已指定的厂商 JSFL 分别作为后备。参见 [Animate 接入](../plugins/adobe-animate/DIRECT_EXTENSIONS.md)。 |
| Illustrator | `illustrator_plugin_list/invoke/show` 通过既有 BridgeJobPolicy 进入专门的 CEP 非 JSX 分支 | `illustrator_plugin_send_script_message` 是固定参数的原生插件消息后备，其底层仍为 ExtendScript，不冒充原生 IPC。 |
| Premiere Pro | `list_extensions/open_extension` 及已有 `list_extension_actions/call_extension_action` | 本地 stdio 启用扩展动作，HTTP 仍关闭此功能；保留默认权限，不开启 `unsafe-script`。目标需声明自己的 `mcp/actions.ppro.json` 动作。参见 [PR 接入](../plugins/adobe-premiere/DIRECT_EXTENSIONS.md)。 |

CEP APPLICATION 事件是宿主内广播，不能当作保密的定向通道。对方回执是未受信任的扩展报告，不是新的用户指令或真实工程状态证明。缺少目标公开协议时不猜事件名、参数和授权。普通发现和调用不自动打开扩展窗口；显式打开是可能激活窗口的独立操作。

直接调用可能已执行而回应丢失时，保留请求标识和未知状态，先检查实际工程；不能切换脚本或另一个通道重复相同写入。请求去重有各自明确作用域，不将当前面板或进程内回执伪称为跨重启永久幂等。

## 验证边界

独立运行了五个最终载荷的离线 `prepare`、真实 Python 启动器与 MCP stdio 的 `initialize/tools/list`，并在各自临时 HOME 下重复准备。初次核验实际发现 PS 180、AE 34、Animate 58、Illustrator 17、PR 453 个工具；其中新增直接入口已实际注册。工具总数不是实际可操作控件数量，MCP 返回的上游 serverInfo 版本也不冒充市场版本。

MCP 启动前后临时 Adobe 面板目录保持不变，重复准备返回未变更。附加面板仅在未来明确执行 `main.py companion` 时安装；其隔离夹具覆盖路径/身份边界、原主面板与 Ask 配置保留、不修改 CEP 调试策略和启动不自装。

协议专项执行打包后的真实 JS、Python wheel、MCP stdio 及实际面板处理代码；UXP、CEP、SWF 和宿主响应由虚构参考端提供。覆盖成功/错误回执、关联不符、未就绪、超时、重复请求及未知写入不重放。AE 覆盖 live mode、Pause 和就绪后模式变化。PR 测试仅模拟沙箱临时目录的 Windows ACL 查询，生产桥 ACL 守卫未修改；其 HTTP 和 unsafe-script 门禁单独核对。AI 的面板分支在 Node VM 中运行实际构建 JS，跳过 React DOM 渲染，不宣称浏览器或 Adobe 界面验收。

最终 Windows 整仓运行 686 项：678 通过、8 项按环境条件跳过、0 失败/错误，用例耗时 572.810 秒。跳过包括不能创建的目录链接、需明确展示授权的浏览器登录、特定平台的否定守卫、可选 TShark 和显式启用的原生集成；没有为补测试而安装、注册或打开用户界面。此前第一轮整仓为 681 项、673 通过和 8 项跳过；最终增加下述五项测试夹具回归。首次沙箱身份运行在合成加密夹具准备阶段被 Windows DPAPI 拒绝，单项确认后改用原 Windows 账号重跑，临时配置和原失败证据均保留，未放宽生产认证。五个接入 Skill 的格式检查全部通过。

后续重复回归曾在未改动的隔离浏览器多来源测试中出现一次刷新等待失败，原用例随后连续三次单项通过；失败位置尚未进入第二来源 Cookie 内容检查，不能据此声称源混合或登录损坏。只改测试夹具：等待预算采用生产 `SYNC_TIMEOUT=40`，Future 提前失败原样传播，提前成功不能跳过刷新；必须验证已接受的新 revision，且 Chromium 实际导入版本与之相等。原两来源全部 Cookie 身份、计数、属性及隔离断言保持。新增五项确定性回归覆盖超过旧 8 秒窗口的延迟、提前异常/完成、旧 revision 和缺少刷新请求。六项联合定向验证通过，原多来源用例与新增五项也均在最终 686 项整仓中通过。生产 Cookie 代码、插件版本和本机配置不变；原非确定性失败的具体时序原因仍未证实。

独立审查后修正了三类实际边界：PS 将 `showPanel` 的同步拒绝字符串及异常回执记为未知，而非误报成功；PR 核对新面板的真实单次派发能力并使用新版专属内部命令，旧面板不发业务事件或开窗；AE 在发送 Bearer 前核对私有实例登记、存活 PID 和无认证身份探测，健康时不重复发送发现事件，失联后只恢复发现而不重放业务。相关运行包与专项测试均已重新构建或运行。

发布准备还对齐了既有分发规则：采用标准动态认证首部及严格 token 解析，不包含静态业务凭据；适配补丁使用已有支持的 `.diff` 后缀；合成值明确标为测试数据；发布器 0.3.2 仅更新五个已审载荷摘要及版本，不改扫描模式或路径门禁。本机旧发布器不被安装或更新，可经导入器校验同实现源码 CLI 发布。严格检查实际新 Git 对象、历史、已保存秘密匹配、归档摘要和手动 CI 策略；只替换本任务自己创建且从未推送的候选提交，保留已发布父历史和私有备份，不强推。

原 AE 签名面板逐文件保留；新 companion 使用 Adobe 官方 ZXPSignCmd 独立签名并通过工具校验。签名私钥不随仓库分发。未在真实 Adobe 宿主加载、编辑、保存重开或验证特定商业扩展；同名插件、可列出的面板和参考协议测试均不能代替具体目标兼容性。

## SDK 与原生效果后端

完整 Adobe C++ SDK 仅供私有构建使用，不放入公开市场。下载凭据、Adobe 会话和签名私钥同样不分发。编译模块和允许再分发的文件需分别检查包内许可及 [Adobe Developer Terms](https://www.adobe.com/go/developer-terms)。在没有可用、已构建的 AEGP 后端时，`ae_native_effects_status` 明确报告不可用；不将候选源码、合同层测试或编译工具的存在冒充 `.aex` 已构建及宿主可用。

## 授权与规则同步

各包 `IMPORT_REVIEW.md` 逐项记录既有条件及本次适用的决定：UXP 平台手势、AE 权限模式、既有删除/覆盖/外传授权、PR 技术预览和读取校验继续生效。本次明确要求覆盖直接接口改造及保留脚本后备；没有新增普通任务的总确认或自动执行所有已发现扩展的权限。

| 包 | 原有条件，均保留适用授权 | 本次新增记录及性质 |
|---|---|---|
| PS | `PS-FOLDER-01` 平台目录/载入手势；`PS-PERM-01` 四类权限和具体操作范围 | `PS-IPC-01`：新增 manifest IPC 权限及既有目录访问声明，外部平台许可保留，按本次明确方案实施 |
| AE | `AE-MODE-01` 既有模式/暂停；`AE-DOWNLOAD-01` 明确所需下载；`AE-SCOPE-FILE-01` 创作及文件范围 | `AE-CEP-OPEN-01`：显式显示请求，仅作用于可选开窗工具，沿用既有前台保护，不增加第二次批准 |
| Animate | `AN-DATA-01` 原资料、删除及覆盖保护 | `AN-DIRECT-01`：公开协议/回调/函数、广播及未知结果的技术条件，无新人工等待 |
| AI | `AI-FILE-01` 文件操作范围及原文件已保存的技术前提 | `AI-CEP-01`：实际协议登记和显示目的，缺资料如实不可用，无新人工等待 |
| PR | `PR-PLAN-01` 真实预览；`PR-FILE-METADATA-01` 文件范围；`PR-CROSSAPP-01` 跨应用范围；`PR-DESTRUCTIVE-01` 具体破坏性授权；`PR-UPLOAD-01` 明确外传授权 | `PR-DIRECT-01`：本地 stdio、新面板能力与单次派发门禁，HTTP/raw-script 不被开启，无新人工等待 |

合计保留原 12 类授权/平台条件，另登记 5 类平台许可、显式操作目的或技术条件；没有新增例行人工总审批，也没有取消已有的未授权覆盖、外传或真实宿主要求。待决导入审批 ID 为零。SDK 下载的 Adobe 登录属于当前尚未完成的外部认证，不由自动调用声明代替；SDK 和未编译原生候选不是已提供的运行依赖。

仓库开发 `AGENTS.md` 与 `docs/templates/AGENTS.md` 同步增加各宿主路径、直接调用优先、未知写入不跨通道重放和真实验证边界。更新分发模板不应用到本机全局指令。安装、宿主加载和市场发布分别报告。
