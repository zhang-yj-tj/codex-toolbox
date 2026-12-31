# adobe-premiere 0.3.1：Windows 自定义安装发现

本次核对 plugin.json、host.py、controller.py、MCP 启动与相应 Skill。固定产品名及年份、产品目录和已知可执行相对路径匹配开始菜单登记，解析实际本地目标并去重；签名状态如实提示，按用户明确决定不仅因异常阻止正常使用。探测失败标记未知，保留静默启动、宿主锁、已存在窗口与未知写入不重放。新增、删除和修改的人工审批断点均为 0；系统与宿主强制审批不变。

仓库根 AGENTS.md 现有 Adobe 宿主、权限和静默启动要求适用，无需修改；docs/templates/AGENTS.md 同提交单独澄清本次用户要求的子代理入口核验及签名提示，不扩大平台授权。真实宿主连接、面板安装、发布和当前聊天加载分别验证，未验证项不声称完成。

# adobe-premiere 0.3.0 宿主启动与共享调用审查

按所有者本次要求，明确的打开应用请求及已授权任务所需的普通窗口操作直接执行。沿 plugin.json、Skill、mcp.json、main.py 到 host.py、controller.py 复核，校验管理器原生回执、启用配置、目录、完整包摘要及共享控制器入口，主机路径仅取 Premiere Pro 固定产品目录。平台拒绝、回执未知、窗口干扰不切换启动通道。启动前在本地原子保存无凭据的未决记录，只有明确拒绝或同一进程可见窗口读回成功才标为可续用。按宿主锁定业务工具请求，派发前超时可续接，已发送的未知操作禁止自动重放。窗口观察不取得操作租约，已有宿主仍按文档或项目目标重新核对。

沿用此前列出的宿主权限、外传、文档保护及必要手势条件。新增人工审批 0，删除人工审批 0，修改审批 0，待决 ID：无。平台审批、控制器未安装或不可用、后台启动未验证属于实际外部与技术限制。签名面板、上游载荷和现有调用权限未修改。

根 AGENTS.md 的静默启动、桌面共用及并发要求适用，分发模板 docs/templates/AGENTS.md 的应用启动、授权和资源等待规则同步复核。此次改动不写用户本机偏好。入口验证与待验边界见 VALIDATION.json。

# adobe-premiere 0.2.0：第三方插件调用

根据本次所有者明确要求直接调用各 Adobe 第三方插件，市场运行入口设置 PREMIERE_MCP_EXTENSION_ACTIONS=1，实际本地 stdio 注册 list_extension_actions 和 call_extension_action。HTTP gate 与 unsafe-script 保留关闭，复用 list_extensions/open_extension 与 CEP Chroma v1 厂商动作协议。默认 inspect/edit/export/filesystem 权限保留；未增加远程入口或自动配置 UXP。明确显示时才发 open_extension，移除 read no-ack 隐式开窗与二次发送，保留写入无回执 unknown、原 grace/恢复机制。新增版本配对检查：实际运行 CEP 面板须通过动作清单返回 connector_action_protocol version 2、single_dispatch 与 no_auto_open；缺失即拒发。新版 MCP 只派发新版面板支持的 call_extension_action_once，防止更新 Node 后仍沿用旧面板的隐式开窗及二次发送。私有桥目录存储 request_id 的哈希和动作指纹、结果状态，重复 ID 不发广播、不记录原始参数。原 vendor/source.zip、许可证和固定上游归档不变；适配源码、编译 dist 和 patches/direct-extensions.diff 随包。

最终复核入口：plugin.json、mcp.json、main.py、adapter.json、dist/index.js → src/index.ts 设 local stdio → src/server.ts 注册和 authority guard → src/tools/workspace.ts 与 src/security/capabilities.ts → src/bridge/file-bridge.ts → cep-plugin/main.js/panel-commands.cjs/extension-actions.cjs → APPLICATION CSEvent。HTTP transport=http，扩展动作 gate 关闭。既有 scripts、plan/checkpoint、文件、上传、恢复守卫保持。get_capabilities 将四个 CEP 面板工具标明后端及验收边界。未声称任意私有插件动作或 Premiere UXP 25.6+ 已支持。

| ID | 最终分类 | 最终条件 | 决定依据 |
|---|---|---|---|
| PR-PLAN-01 | 保留 | 现有原生工作流 preview/plan_token 精确绑定并读回 | 既有所有者明确决定 |
| PR-FILE-METADATA-01 | 保留 | 已授权的整理/导出范围直接执行，未定覆盖和超范围先确认 | 既有所有者明确决定 |
| PR-CROSSAPP-01 | 保留 | 送 AE/MOGRT/排队/导入沿原真实预览与范围 | 既有所有者明确决定 |
| PR-DESTRUCTIVE-01 | 保留并适用于扩展动作 | 已明确具体破坏性操作就执行，缺实际授权按原规则 | 既有所有者明确决定 |
| PR-UPLOAD-01 | 保留并适用于扩展动作 | 只有明确指定文件及外部服务的授权才直接上传，其他外传按原规则 | 既有所有者明确决定 |
| PR-DIRECT-01 | 上游技术 gate 修改 | 本市场本地 stdio 注册厂商声明 action，HTTP 和默认 unsafe-script 关闭，不隐式激活面板，不重复广播；实际面板回传新协议能力才派发 | 所有者本次明确要求 Premiere 原生厂商接口优先、脚本后备 |

PR-DIRECT-01 是经授权的能力暴露及技术防重复条件，未增加人工断点。原 5 类授权/平台条件保留；Chroma 回调遵循实际 action schema，既有其他 API 的技术预览令牌保留。待决 ID 无，运行 Skill 仍 allow_implicit_invocation:true。真实厂商许可、文件权限和 Adobe/Codex/OS 外部机制保持。

- 根 AGENTS.md 需修改并由本次根变更同步各宿主专属接口、未知写入不重放及真实验证边界。
- docs/templates/AGENTS.md 需修改并由本次根变更同步第三方插件调用及脚本后备；未应用本机。
- 对最终 ZIP 实际 Node stdio、CEP 模块、临时 HOME、模拟 Chroma JSON 声明和事件回应验证工具注册、权限 gate、schema、响应和重复 ID；另从保留的真实上游 source.zip 载入旧 CEP 模块验证缺能力时新 MCP 拒绝动作、未派发业务及开窗。沙箱中的 Windows 临时路径祖先原 ACL 不符合上游桥保护规则，业务夹具仅模拟该隔离目录的 Windows ACL 检查结果，不修改生产桥守卫。未安装 Adobe 面板或修改个人 CEP 环境，未实测 Premiere 或真实厂商项目，需要实机联调。

# adobe-premiere 0.1.2：自动工具静默启动

复核最终 manifest、stdio MCP、控制 Skill 与共享 main.py。Node 版本探测和 Node MCP 子进程采用 Windows CREATE_NO_WINDOW，Python MCP 与虚拟环境依赖准备使用下述首次隐藏的专用控制台；保持原命令、环境、工作目录、超时、stdout/stderr 与结束码。CPython 3.12 的 Windows venv 重定向器启动真实 Python 时使用创建标志 0，并仅转交标准句柄相关 startup flags。给外层 venv 重定向器单独设置 CREATE_NO_WINDOW 不能保证真实 Python 及 ensurepip 的后代静默。venv 子进程采用 CREATE_NEW_CONSOLE 与 STARTF_USESHOWWINDOW/SW_HIDE，使专用控制台从创建起隐藏并由后代继承。先创建无 pip 的 venv，再显式运行原离线 ensurepip 参数，保持 VIRTUAL_ENV、工作目录、PYTHONHOME/PYTHONPATH 清理、输出捕获和异常。五个接入适配器内容保持逐字节一致，固定第三方源/离线 payload/签名面板仍为原归档。

- 仓库根 AGENTS.md：需修改并在同一源码变更加入 Windows 非交互进程从创建起静默、保留 MCP stdio、隐式 bootstrap 和重试采用相同规则，以及 GUI 首次显示不激活的要求。最终入口已按适用条款复核。
- docs/templates/AGENTS.md：需修改并同步加入“工具静默启动与前台保护”段落，限制自动打开网页/终端等展示行为，明确真实手工输入与宿主安全机制。该模板同步与应用到用户本机是两项操作。
- 最终断点沿用此前逐项决定依据和触发条件（PR-PLAN-01、PR-FILE-METADATA-01、PR-CROSSAPP-01、PR-DESTRUCTIVE-01、PR-UPLOAD-01（五类））。实际安装/认证/宿主批准由原明示授权及实际平台机制处理。本次修复依据所有者要求工具静默启动，未新增、删除或修改业务人工审批；待决 ID：无。运行 Skill 的自动选择仍明确启用。
- 验证：test_quiet_wrappers 8 项、test_adobe_adapters 12 项通过（依赖准备使用 mock、面板文件使用隔离夹具）。测试验证 Windows 原生 CREATE_NO_WINDOW 子进程 GetConsoleWindow()==0 且 stdin/stdout 往返完整；真实无 pip 临时 venv 重定向器与其默认启动的后代 Python 返回相同的控制台 HWND 且 IsWindowVisible=false，stdin/stdout 完整。Mock 检查命令、stdio、环境及离线 bootstrap 的隐藏创建参数。{limit}

# adobe-premiere 0.1.1：仓库所有者地址修正

所有者已将项目转入个人账号zhang-yj，本版本将本包仓库/市场/Issue的可执行地址改为该账号名下；不创建仓库、不改认证权限或既定人工断点、不安装本机。固定第三方来源与原始证据保留，历史加密标识仅用于读取原凭据，不能成为网络目标。所有运行Skill的主动选择策略与既定确认条件保持。

ADDR-OWNER-01：地址变更由本次明确迁移要求授权；最终没有新增/删除人工审批。入口仍为既有Skill/MCP/脚本，仅Git发布器与导入器增加同账号旧凭据的只读兼容。版本与内容摘要同步更新；迁移验证见仓库docs/owner-migration.md。

# Premiere Pro · 剪辑与导出控制 0.1.0 最终导入检查

来源 https://github.com/leancoderkavy/premiere-pro-mcp/tree/7ebfd7f8e2b934d08ee34597ac662c6eea2f3a34，上游 1.33.0，MIT。原包 vendor/source.zip 未修改；摘要和运行包见 UPSTREAM.json。仅发布 Gogs，不安装本机。

检查入口：plugin.json → onboardingSkill 与 mcp.json → main.py → adapter.json → vendor/runtime.zip 固定入口 → 原包主要工具/面板。已读与追踪：src/index.ts、telemetry.ts、bridge/transport-selection.ts；tools/edit-plans.ts、extended-edit-plans.ts、ripple-remove-ranges.ts、scene-review-workflow.ts、editorial-plans.ts、project.ts、timeline-editorial.ts、caption-transcription.ts、MOGRT/cross-app 实现与 workflows/agent-instructions.ts。final main.py 的校验、prepare/panel/mcp、配置保留、备份、幂等和错误分支同时纳入检查。归档上游 Skills 不激活。

## 最终断点及所有者决定

以下逐项取自所有者本次逐项答复（2026-12-15），仅记录决定摘要，不发布私聊原文。除 AN 数据保护源于用户全局保护指令、PS 外部手势源于平台强制机制外，各稳定 ID 均由本次对应答复明确决定。条件性保留不会成为普通已授权任务的总确认。

- PR-PLAN-01：必须获取精确 preview/plan_token；用户已明确要求且预览完全在范围内就 apply，不重复人工确认。缺少选择或影响超范围再问。保留单次 token、目标/版本/校验绑定、执行后读回，不伪造 token。
- PR-FILE-METADATA-01：项目整理、元数据、导出等同样按明确授权及精确预览直接执行；目录/范围/覆盖未定或影响超范围再问。
- PR-CROSSAPP-01：MOGRT、送 AE、渲染排队、导入按上项执行；confirm_export/publish/enqueue/import/send 只代表已获得的具体授权。不将排队当完成；缺少可选桥接或必须人工渲染如实提示。此包不自动安装另一套 PR 专用 AE 桥接。
- PR-DESTRUCTIVE-01：删除使用中的素材、序列内容、覆盖文件或丢弃未保存内容，具体对象/操作已明确授权就执行，否则列影响等确认。confirmed 类参数不得虚构授权。
- PR-UPLOAD-01：只有明确要求将该文件上传该服务转写才直接上传；其他情况先说明音频/视频范围及 ElevenLabs 并确认。要求本地转写不意味着允许外传，凭据不进聊天或仓库。
- 强制 CEP，保留 inspect/edit/export/filesystem 默认权限，不开启 unsafe-script；UXP 25.6+ 功能不激活。上游返回的 required approval 表述按本 Skill 的具体授权规则解释，不能取消技术预览校验。

外部事实：UXP 用户手势、Adobe 宿主必要脚本/网络设置、CEP 未签名加载与账号/OS/Codex 审批均保留。所有者接受这些外部限制与实验检查范围。新增接入不设泛化安装/发布确认；所选面板的备份与 debug 设置属于明确安装请求的实现。缺少必需路径/实质选择属于必要输入；未授权破坏性动作按所有者规则等待，不伪造授权。

状态分类：上游技术验证（目录 token/权限/预览绑定/读回/保存前提）保留；RULES 中明确任务授权足够的项目为“修改后保留”，重复人工等待删除，仅保留其列出的条件；AN 数据保护为本次新增且依据用户全局指令。待决 ID：无。每份实际运行 Skill 的 allow_implicit_invocation=true；这不赋予额外外部权限。

## 按 ID 核对最终分类

最终运行位置为 skills/control-premiere/SKILL.md 的同名条目；平台/模式检查在固定 MCP/面板原入口，准备机制位于 main.py。

| ID | 最终分类 | 最终条件 | 决定依据 |
|---|---|---|---|
| PR-PLAN-01 | 修改后保留 | 预览完全在明确任务内直接执行，缺选择/超范围才询问，单次 token 绑定读回保留 | 本次 PR 计划组合答复 |
| PR-FILE-METADATA-01 | 修改后保留 | 整理/导出明确范围预览相符直接执行；未定覆盖和超范围等确认 | 本次 PR 计划组合答复 |
| PR-CROSSAPP-01 | 修改后保留 | 明确送 AE/MOGRT/排队/导入且预览相符直接执行；缺桥接/必需人工渲染提示，超范围等确认 | 本次 PR 计划组合答复 |
| PR-DESTRUCTIVE-01 | 修改后保留 | 具体对象及操作已授权直接执行，否则先列影响等确认 | 本次 PR 破坏性操作答复 |
| PR-UPLOAD-01 | 修改后保留 | 指定文件及指定外部服务的上传转写请求直接执行；其他外传先确认，本地转写不外传 | 本次 PR 外传答复 |

本包共 5 类授权/平台条件。修改后保留项删除已获具体授权后的重复人工等待，未删除范围/预览/实际平台守卫。未决0，无额外总审批。

## 实际改造与分发

不改上游工具逻辑，使用固定源码的编译产物与生产依赖；原创接入 Skill 适配人工等待规则。 Python 适配器只在明确 prepare/panel 时准备当前插件，默认 MCP 不自装、无 npm/联网 pip；不启上游全客户端注册/遥测。Node 生产依赖离线分发；AI 完整 Windows x64 CPython 3.12 wheelhouse --no-index --require-hashes。运行目录与旧版本分开，损坏不覆盖。CEP 原目录备份后替换，连接配置保留，真实宿主加载单独验证。只修改对应 CSXS 当前用户 debug 标志。PS 固定 UXP、PR 固定 CEP，PR PostHog 环境变量从子进程移除，不启 unsafe-script 或可选 AE 桥接。AI 使用官方 --embedded 生命周期。

## 检查边界和验收

已固定源码、沿主要工具/面板审批分支静态追踪、隔离构建；标准测试检查离线准备/重复操作/篡改拒绝/面板保留/stdio MCP initialize 与 tools/list。具体执行结果见 docs/adobe-validation.md。无真实 Adobe 读写/保存/重开验证；PS 27.2、AE 25.6、AN 22、AI 30.1、PR 23.5 均待用户实测，尤其 PS27.2 和 AN22。PR 来源为固定 1.33.0 源码构建，不能当作上游已发布 1.32.0 的实测。未逐行审核全部第三方依赖、闭源宿主及可选外部后端；所有者已明确接受此审查范围，以实验版导入。

静默转发专项复验：Windows 默认标准句柄继承会在新增静默创建选项时丢失输出或等待输入。现对转发型调用显式传递 stdin/stdout/stderr，保持原退出码；10项包装器专项通过，其中9次真实进程链使用合成子程序验证JSON输入输出、stderr、退出23及直接/venv隐藏状态，另验证真实文本工具的Unicode流和错误退出2。不将合成MCP入口子程序等同于实际Adobe/Blender业务验收。该未发布回归与修复记录见市场Issue #27；无新审批点，两份AGENTS的标准流保留规范持续适用。
