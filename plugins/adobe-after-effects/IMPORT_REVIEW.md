# adobe-after-effects 0.3.1：Windows 自定义安装发现

本次核对 plugin.json、host.py、controller.py、MCP 启动与相应 Skill。固定产品名及年份、产品目录和已知可执行相对路径匹配开始菜单登记，解析实际本地目标并去重；签名状态如实提示，按用户明确决定不仅因异常阻止正常使用。探测失败标记未知，保留静默启动、宿主锁、已存在窗口与未知写入不重放。新增、删除和修改的人工审批断点均为 0；系统与宿主强制审批不变。

仓库根 AGENTS.md 现有 Adobe 宿主、权限和静默启动要求适用，无需修改；docs/templates/AGENTS.md 同提交单独澄清本次用户要求的子代理入口核验及签名提示，不扩大平台授权。真实宿主连接、面板安装、发布和当前聊天加载分别验证，未验证项不声称完成。

# adobe-after-effects 0.3.0 宿主启动与共享调用审查

按所有者本次要求，明确的打开应用请求及已授权任务所需的普通窗口操作直接执行。沿 plugin.json、Skill、mcp.json、main.py 到 host.py、controller.py 复核，校验管理器原生回执、启用配置、目录、完整包摘要及共享控制器入口，主机路径仅取 After Effects 固定产品目录。平台拒绝、回执未知、窗口干扰不切换启动通道。启动前在本地原子保存无凭据的未决记录，只有明确拒绝或同一进程可见窗口读回成功才标为可续用。按宿主锁定业务工具请求，派发前超时可续接，已发送的未知操作禁止自动重放。窗口观察不取得操作租约，已有宿主仍按文档或项目目标重新核对。

沿用此前列出的宿主权限、外传、文档保护及必要手势条件。新增人工审批 0，删除人工审批 0，修改审批 0，待决 ID：无。平台审批、控制器未安装或不可用、后台启动未验证属于实际外部与技术限制。签名面板、上游载荷和现有调用权限未修改。

根 AGENTS.md 的静默启动、桌面共用及并发要求适用，分发模板 docs/templates/AGENTS.md 的应用启动、授权和资源等待规则同步复核。此次改动不写用户本机偏好。入口验证与待验边界见 VALIDATION.json。

# adobe-after-effects 0.2.0：第三方 CEP 直接接入

发布扫描复核：旧 companion 实际由配置中的 token 动态生成认证头，扫描识别到字符串拼接的授权首部表达式。本次保持业务权限和原 token 来源，明确采用动态模板生成出站首部，入站解析严格 Bearer scheme、单空格和 RFC 6750 token 字符规则后恒时比较 token 字节。新增的格式边界与实际 HTTP 403 验证纳入同一专项测试。重新独立签名、校验和打包，未改动原 Surehand 签名面板。此格式校验不增加人工审批或修改其他仓库规则。

本次沿 `plugin.json` → `mcp.json` → `main.py` → `adapter.json` → `vendor/runtime.zip` 的真实 `server.mjs` → `server-direct.mjs` → 独立签名 `cep-direct/CSXS/manifest.xml`、`index.html`、`bridge.js` 复核。打包变更可通过 `direct/pack_runtime.py` 核对实际 MCP 注册插入点。已有原 Surehand 1.4.1 面板、源归档和权限处理保留。上游 `extension/js/bridge-core.js` 的 `welcome`、`writeStatus`、`health`、`isPaused`、`updateConfig` 和 `authorized` 分支已沿真实源文件核查。上游 `welcome` 在同宿主范围广播，包含内部审批字段。本扩展只提取路由字段，独立 MCP 和 companion 均在发送 Bearer 前核对原 Surehand 同配置目录下的活动实例登记、存活进程、无认证 `/health` 公共标识、配置未变化，另核对 companion 注册和未认证身份。此设计沿用原同用户私有目录及本机信任边界，不能把广播或公共字段当作对抗已篡改私有登记的恶意本机进程的认证。审批字段不持久化、转发或用于审批。仅未发现实例或连续两次健康探测失联后发起 HELLO，健康期间使用串行有界 loopback 探测，避免反复触发上游 welcome。模式以原 `/health` 及配置为准。原签名和新独立签名已逐文件校验，MCP 子进程仍使用现有 Windows 静默入口。

最终断点表沿用所有者既有逐项决定，并纳入本轮明确要求的第三方接口与既有语义保留，不增加普通任务的通用人工审批。

| ID | 最终分类 | 最终位置、触发条件及暂停位置 | 决定依据 |
|---|---|---|---|
| AE-MODE-01 | 修改后保留 | `server-direct.mjs` 的 live mode 检查与 `cep-direct/bridge.js` 的 `gate`、`checkMode` 与操作前二次检查；原 Full、Ask、Read-only、Pause、认证和禁止 shell 的设置仍生效。独立接入无法调用现有 Ask 人工批准，将拒绝不透明操作；不代批、不改变模式。原 Surehand 工具仍有原 Ask 面板。 | 既有 AE 模式决定及本次保持原签名/审批设置的明确范围 |
| AE-DOWNLOAD-01 | 上游保留 | 原有 FFmpeg 许可与检测路径，明确安装或需要检测时才下载经验证的版本；市场制作、启动及新增 CEP 路径都不触发。 | 既有 AE 下载决定 |
| AE-SCOPE-FILE-01 | 修改后保留 | 既有 Skill 文件/创作约定继续适用；现有第三方无响应或可能修改后先读取实际状态；未知写入无自动重试及脚本替代。 | 既有范围决定及本次直接优先、保留脚本备选的明确要求 |
| AE-CEP-OPEN-01 | 本次新增，明确操作目的 | `ae_cep_open_extension` 必须明确填 `allowVisibleOpen: true`，仅用户确实要求打开该扩展的可见窗口时调用，Adobe `requestOpenExtension` 可能激活窗口；CEP 常规列表、调用和接入启动均不打开目标窗口。 | 所有者全局前台保护及本次明确要求的第三方直接调用，打开扩展是单独可选操作 |

必要技术条件包括已准备的运行载荷、独立 companion 的有效签名及同实例活跃 Surehand、第三方公布且支持目标/关联/就绪/结果的 CEP 事件协议、多个 AE 时指定准确 bridge port。CEP API 的 APPLICATION 范围为宿主内事件广播，回执属于接收扩展报告，需另行核实实际项目状态。无凭据或目标协议不明时无法执行，不是额外人工批准。AEGP C++ SDK 尚未取得，未完成原生效果后端编译和 Adobe 宿主验收，本次运行包仅暴露明确 unavailable 的 `ae_native_effects_status`，未打包 `.aex` 或冒充原生模块。待决 ID：无。真实 Adobe 加载和第三方商业扩展的可用性仍未验证，按实验范围保留。

- 仓库根 `AGENTS.md` 需修改。根调度已同步第三方宿主专用接入、未知写操作禁止变更后端重放及真实状态验证边界，最终直接工具行为与该条款一致。
- `docs/templates/AGENTS.md` 需修改。根调度已同步 Adobe 五项能力说明和第三方接入边界，AE 原生效果能力按实际后端能力描述。仅改仓库模板，未修改本机偏好、软件、Adobe 设置或插件安装。
- 实际验收 `python -m unittest discover -s tests -p test_adobe_ae_direct.py -v` 两项均通过。测试临时运行实际 `main.py prepare` 和 `main.py mcp`，以 Unicode stdio 请求调用新旧工具，经实际 companion 与模拟 CEP API 返回，覆盖 readiness/关联、模式变更、失败、超时无重发及签名清单。同一健康签名桥持续在线期间不重发 HELLO，模拟现有桥失联后清除登记并恢复发现，未追加业务事件。伪造 welcome 不发网络请求，公共标识不符的 Surehand 或 companion 端口没有收到 Bearer。Adobe 官方 ZXPSignCmd 4.1.3 Windows x64 验证独立签名成功。签名工具仅用于隔离工作目录中的构建，私钥未分发。未执行实际 Adobe 安装、加载、项目修改或商业扩展调用。隐式 Skill `allow_implicit_invocation: true` 保留。

# adobe-after-effects 0.1.2：自动工具静默启动

复核最终 manifest、stdio MCP、控制 Skill 与共享 main.py。Node 版本探测和 Node MCP 子进程采用 Windows CREATE_NO_WINDOW，Python MCP 与虚拟环境依赖准备使用下述首次隐藏的专用控制台；保持原命令、环境、工作目录、超时、stdout/stderr 与结束码。CPython 3.12 的 Windows venv 重定向器启动真实 Python 时使用创建标志 0，并仅转交标准句柄相关 startup flags。给外层 venv 重定向器单独设置 CREATE_NO_WINDOW 不能保证真实 Python 及 ensurepip 的后代静默。venv 子进程采用 CREATE_NEW_CONSOLE 与 STARTF_USESHOWWINDOW/SW_HIDE，使专用控制台从创建起隐藏并由后代继承。先创建无 pip 的 venv，再显式运行原离线 ensurepip 参数，保持 VIRTUAL_ENV、工作目录、PYTHONHOME/PYTHONPATH 清理、输出捕获和异常。五个接入适配器内容保持逐字节一致，固定第三方源/离线 payload/签名面板仍为原归档。

- 仓库根 AGENTS.md：需修改并在同一源码变更加入 Windows 非交互进程从创建起静默、保留 MCP stdio、隐式 bootstrap 和重试采用相同规则，以及 GUI 首次显示不激活的要求。最终入口已按适用条款复核。
- docs/templates/AGENTS.md：需修改并同步加入“工具静默启动与前台保护”段落，限制自动打开网页/终端等展示行为，明确真实手工输入与宿主安全机制。该模板同步与应用到用户本机是两项操作。
- 最终断点沿用此前逐项决定依据和触发条件（AE-MODE-01、AE-DOWNLOAD-01、AE-SCOPE-FILE-01（三类））。实际安装/认证/宿主批准由原明示授权及实际平台机制处理。本次修复依据所有者要求工具静默启动，未新增、删除或修改业务人工审批；待决 ID：无。运行 Skill 的自动选择仍明确启用。
- 验证：test_quiet_wrappers 8 项、test_adobe_adapters 12 项通过（依赖准备使用 mock、面板文件使用隔离夹具）。测试验证 Windows 原生 CREATE_NO_WINDOW 子进程 GetConsoleWindow()==0 且 stdin/stdout 往返完整；真实无 pip 临时 venv 重定向器与其默认启动的后代 Python 返回相同的控制台 HWND 且 IsWindowVisible=false，stdin/stdout 完整。Mock 检查命令、stdio、环境及离线 bootstrap 的隐藏创建参数。{limit}

# adobe-after-effects 0.1.1：仓库所有者地址修正

所有者已将项目转入个人账号zhang-yj，本版本将本包仓库/市场/Issue的可执行地址改为该账号名下；不创建仓库、不改认证权限或既定人工断点、不安装本机。固定第三方来源与原始证据保留，历史加密标识仅用于读取原凭据，不能成为网络目标。所有运行Skill的主动选择策略与既定确认条件保持。

ADDR-OWNER-01：地址变更由本次明确迁移要求授权；最终没有新增/删除人工审批。入口仍为既有Skill/MCP/脚本，仅Git发布器与导入器增加同账号旧凭据的只读兼容。版本与内容摘要同步更新；迁移验证见仓库docs/owner-migration.md。

# After Effects · 合成与动画控制 0.1.0 最终导入检查

来源 https://github.com/ConformLabs/surehand-mcp/tree/0073d99e3217bc2bfba0af49aff3937cac7a5987，上游 1.4.1，MIT。原包 vendor/source.zip 未修改；摘要和运行包见 UPSTREAM.json。仅发布 Gogs，不安装本机。

检查入口：plugin.json → onboardingSkill 与 mcp.json → main.py → adapter.json → vendor/runtime.zip 固定入口 → 原包主要工具/面板。已读与追踪：server/src/permissions.ts、config.ts、paths.ts、cli/setup.ts、preflight.ts:128、preflight/ffmpeg.ts、farm.ts；extension/js/bridge-core.js；上游 surehand-ae/delivery Skills。final main.py 的校验、prepare/panel/mcp、配置保留、备份、幂等和错误分支同时纳入检查。归档上游 Skills 不激活。

## 最终断点及所有者决定

以下逐项取自所有者本次逐项答复（2026-12-15），仅记录决定摘要，不发布私聊原文。除 AN 数据保护源于用户全局保护指令、PS 外部手势源于平台强制机制外，各稳定 ID 均由本次对应答复明确决定。条件性保留不会成为普通已授权任务的总确认。

- AE-MODE-01：首次缺失配置才创建 Full；已有 Full/Ask/Read-only/Pause 与 token 保留。Ask 需要面板批准时等待，拒绝/暂停不换工具绕过。
- AE-DOWNLOAD-01：先复用已有 FFmpeg；用户明确要求安装本插件或使用确实需要该检测时，可设置上游 allowFfmpegDownload，下载其固定并校验版本，不再重复确认。不在普通 MCP 启动或市场导入时下载。Ask 的宿主审批仍保留。
- AE-SCOPE-FILE-01：已明确要求创作或修复时直接执行；缺少实质创意参数时询问需求。覆盖具体文件或丢弃未保存内容需已有明确授权，否则展示影响等确认。
- 使用 status/读取合成确认宿主；预检、修改与渲染后读回。禁止使用上游 install/setup/update/uninstall 或客户端迁移命令。

外部事实：UXP 用户手势、Adobe 宿主必要脚本/网络设置、CEP 未签名加载与账号/OS/Codex 审批均保留。所有者接受这些外部限制与实验检查范围。新增接入不设泛化安装/发布确认；所选面板的备份与 debug 设置属于明确安装请求的实现。缺少必需路径/实质选择属于必要输入；未授权破坏性动作按所有者规则等待，不伪造授权。

状态分类：上游技术验证（目录 token/权限/预览绑定/读回/保存前提）保留；RULES 中明确任务授权足够的项目为“修改后保留”，重复人工等待删除，仅保留其列出的条件；AN 数据保护为本次新增且依据用户全局指令。待决 ID：无。每份实际运行 Skill 的 allow_implicit_invocation=true；这不赋予额外外部权限。

## 按 ID 核对最终分类

最终运行位置为 skills/control-after-effects/SKILL.md 的同名条目；平台/模式检查在固定 MCP/面板原入口，准备机制位于 main.py。

| ID | 最终分类 | 最终条件 | 决定依据 |
|---|---|---|---|
| AE-MODE-01 | 上游保留 | 仅新配置 Full，已有 Ask/Read-only/Pause 不改；Ask 面板批准保留 | 本次 AE 模式答复 |
| AE-DOWNLOAD-01 | 修改后保留 | 明确安装或使用所需检测后可下载固定验证 FFmpeg，无重复下载确认；已有 Ask 仍等面板 | 本次 AE 下载答复 |
| AE-SCOPE-FILE-01 | 修改后保留 | 明确创作/修复直接做，未授权覆写/丢未保存先确认 | 本次 AE 任务和文件答复 |

本包共 3 类授权/平台条件。修改后保留项删除已获具体授权后的重复人工等待，未删除范围/预览/实际平台守卫。未决0，无额外总审批。

## 实际改造与分发

Surehand 编译入口仅加 CODEX_ADOBE_MANAGED 门控以跳过旧 ~/.aemcp 自动迁移；NO_AUTOSETUP/NO_UPDATE_CHECK 关闭自动面板安装和检查更新。原签名面板不改；仅缺失配置创建 Full，已有模式/token 保留。 Python 适配器只在明确 prepare/panel 时准备当前插件，默认 MCP 不自装、无 npm/联网 pip；不启上游全客户端注册/遥测。Node 生产依赖离线分发；AI 完整 Windows x64 CPython 3.12 wheelhouse --no-index --require-hashes。运行目录与旧版本分开，损坏不覆盖。CEP 原目录备份后替换，连接配置保留，真实宿主加载单独验证。只修改对应 CSXS 当前用户 debug 标志。PS 固定 UXP、PR 固定 CEP，PR PostHog 环境变量从子进程移除，不启 unsafe-script 或可选 AE 桥接。AI 使用官方 --embedded 生命周期。

## 检查边界和验收

已固定源码、沿主要工具/面板审批分支静态追踪、隔离构建；标准测试检查离线准备/重复操作/篡改拒绝/面板保留/stdio MCP initialize 与 tools/list。具体执行结果见 docs/adobe-validation.md。无真实 Adobe 读写/保存/重开验证；PS 27.2、AE 25.6、AN 22、AI 30.1、PR 23.5 均待用户实测，尤其 PS27.2 和 AN22。PR 来源为固定 1.33.0 源码构建，不能当作上游已发布 1.32.0 的实测。未逐行审核全部第三方依赖、闭源宿主及可选外部后端；所有者已明确接受此审查范围，以实验版导入。

静默转发专项复验：Windows 默认标准句柄继承会在新增静默创建选项时丢失输出或等待输入。现对转发型调用显式传递 stdin/stdout/stderr，保持原退出码；10项包装器专项通过，其中9次真实进程链使用合成子程序验证JSON输入输出、stderr、退出23及直接/venv隐藏状态，另验证真实文本工具的Unicode流和错误退出2。不将合成MCP入口子程序等同于实际Adobe/Blender业务验收。该未发布回归与修复记录见市场Issue #27；无新审批点，两份AGENTS的标准流保留规范持续适用。
