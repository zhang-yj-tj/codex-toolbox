# adobe-photoshop 0.3.1：Windows 自定义安装发现

本次核对 plugin.json、host.py、controller.py、MCP 启动与相应 Skill。固定产品名及年份、产品目录和已知可执行相对路径匹配开始菜单登记，解析实际本地目标并去重；签名状态如实提示，按用户明确决定不仅因异常阻止正常使用。探测失败标记未知，保留静默启动、宿主锁、已存在窗口与未知写入不重放。新增、删除和修改的人工审批断点均为 0；系统与宿主强制审批不变。

仓库根 AGENTS.md 现有 Adobe 宿主、权限和静默启动要求适用，无需修改；docs/templates/AGENTS.md 同提交单独澄清本次用户要求的子代理入口核验及签名提示，不扩大平台授权。真实宿主连接、面板安装、发布和当前聊天加载分别验证，未验证项不声称完成。

# adobe-photoshop 0.3.0 宿主启动与共享调用审查

按所有者本次要求，明确的打开应用请求及已授权任务所需的普通窗口操作直接执行。沿 plugin.json、Skill、mcp.json、main.py 到 host.py、controller.py 复核，校验管理器原生回执、启用配置、目录、完整包摘要及共享控制器入口，主机路径仅取 Photoshop 固定产品目录。平台拒绝、回执未知、窗口干扰不切换启动通道。启动前在本地原子保存无凭据的未决记录，只有明确拒绝或同一进程可见窗口读回成功才标为可续用。按宿主锁定业务工具请求，派发前超时可续接，已发送的未知操作禁止自动重放。窗口观察不取得操作租约，已有宿主仍按文档或项目目标重新核对。

沿用此前列出的宿主权限、外传、文档保护及必要手势条件。新增人工审批 0，删除人工审批 0，修改审批 0，待决 ID：无。平台审批、控制器未安装或不可用、后台启动未验证属于实际外部与技术限制。签名面板、上游载荷和现有调用权限未修改。

根 AGENTS.md 的静默启动、桌面共用及并发要求适用，分发模板 docs/templates/AGENTS.md 的应用启动、授权和资源等待规则同步复核。此次改动不写用户本机偏好。入口验证与待验边界见 VALIDATION.json。

# adobe-photoshop 0.2.0：第三方 UXP 直接调用

本次按所有者明确要求接入同 Photoshop 宿主第三方插件的直接能力，保留既有 Action 兜底。本次只改市场源码和运行载荷，未执行用户环境安装、开发者工具加载、业务调用及本机配置。源归档 SHA256 和上游 commit 不变，运行副本的源文件与编译文件及 manifest 已更新，差异见 patches/vendor-direct.diff，UPSTREAM.json 与 adapter.json 指向新运行包。

最终入口复核：plugin.json / mcp.json → 包 main.py → adapter.json → vendor/runtime.zip 的 packages/mcp-server/bin/photoshop-mcp.js → photoshop-tools/src/tools/plugin-ipc.ts、commands/plugin-ipc.ts 及各注册 index → Panel 的 src/index.ts dispatcher → dom/plugin-ipc.ts → UXP pluginManager.plugins/invokeCommand/showPanel。未走自有 executeAsModal 锁及允许列表 Action 执行器来派发其他 UXP 插件。实际 Action 选择器、allowed-action 执行守卫和默认不启用外部处理器代码、配置仍保留。读取第三方 manifest commandId/panelId，验证目标启用和运行时 API，显式输入显示开关；给请求按 ID 绑定同一参数并保留面板内回执，失败/超时未知，Promise 仅派发回执，业务未独立验证。按 Photoshop 2022 UXP Plugin 参考复核，invokeCommand 返回 Promise<void>，showPanel 可以同步返回拒绝文本；运行实现对此返回 unknown，保留原请求回执并拒绝自动重发。外部插件行为和闭源宿主仍属原实验审查边界。

| ID | 最终分类 | 最终条件及触发位置 | 所有者决定依据 |
|---|---|---|---|
| PS-FOLDER-01 | 上游保留，外部手势 | 原 dom/workspace.ts 及面板首次目录选择/开发者工具载入 | 以前明确接受强制平台手势；本次保留脚本兜底 |
| PS-PERM-01 | 修改后保留 | 原四类权限与动作允许列表。新增 IPC 调用和显式展示标记 destructive 权限；用户已授权的具体业务执行，未授权覆盖/删除/丢弃按原约定。只读 list/status | 原权限逐项决定与本次明确要求五款分别接入 |
| PS-IPC-01 | 新增外部事实，保留 | manifest v5 requiredPermissions.ipc.enablePluginCommunication=true；为原目录 picker 声明 localFileSystem=request，显式 loopback ws 网络权限；后续 Adobe 安装/载入可能要求平台许可。本次无安装 | 本次明确授权 UXP 直接接口方案及既有明确安装时可接受必要标准许可；实际平台强制授权仍保留 |

没有新增独立人工审批等待。show=true 是必要的显式显示请求参数，不触发第二次审批；请求 ID 是机器生成的幂等键。未决 ID 为空。运行 Skill allow_implicit_invocation 仍为 true。Adobe 闭源 IPC 和目标插件实际副作用由使用时的文档和实际读回核对。两份 AGENTS 复核：仓库根 AGENTS.md 需修改，已由同次变更更新 host-specific 接口、未知结果禁止重放与实际验收边界。docs/templates/AGENTS.md 需修改，已同步 Adobe 五款能力和第三方接口授权的全局模板规则；不应用用户本机。

验证：复用离线现有 TypeScript 工具链编译通过，实际发布 payload 的 UXP JS 在合成 Adobe 模块上演练 list、调用、显式 show、无入口/禁用/无 API、错误、超时、showPanel 同步文本拒绝及同 ID 不重发、并发相同 ID、回执及不同参数拒绝；生产注册器存在新增四工具。根独立临时 HOME 离线 prepare、repeat prepare unchanged、真实 stdio initialize/tools/list 共 180 项（新增四项）通过。未实际运行 Photoshop、第三方插件或业务编辑。Manifest v5 在真实 Adobe 载入和宿主行为仍待验证。

# adobe-photoshop 0.1.2：自动工具静默启动

复核最终 manifest、stdio MCP、控制 Skill 与共享 main.py。Node 版本探测和 Node MCP 子进程采用 Windows CREATE_NO_WINDOW，Python MCP 与虚拟环境依赖准备使用下述首次隐藏的专用控制台；保持原命令、环境、工作目录、超时、stdout/stderr 与结束码。CPython 3.12 的 Windows venv 重定向器启动真实 Python 时使用创建标志 0，并仅转交标准句柄相关 startup flags。给外层 venv 重定向器单独设置 CREATE_NO_WINDOW 不能保证真实 Python 及 ensurepip 的后代静默。venv 子进程采用 CREATE_NEW_CONSOLE 与 STARTF_USESHOWWINDOW/SW_HIDE，使专用控制台从创建起隐藏并由后代继承。先创建无 pip 的 venv，再显式运行原离线 ensurepip 参数，保持 VIRTUAL_ENV、工作目录、PYTHONHOME/PYTHONPATH 清理、输出捕获和异常。五个接入适配器内容保持逐字节一致，固定第三方源/离线 payload/签名面板仍为原归档。

- 仓库根 AGENTS.md：需修改并在同一源码变更加入 Windows 非交互进程从创建起静默、保留 MCP stdio、隐式 bootstrap 和重试采用相同规则，以及 GUI 首次显示不激活的要求。最终入口已按适用条款复核。
- docs/templates/AGENTS.md：需修改并同步加入“工具静默启动与前台保护”段落，限制自动打开网页/终端等展示行为，明确真实手工输入与宿主安全机制。该模板同步与应用到用户本机是两项操作。
- 最终断点沿用此前逐项决定依据和触发条件（PS-FOLDER-01、PS-PERM-01（两类））。实际安装/认证/宿主批准由原明示授权及实际平台机制处理。本次修复依据所有者要求工具静默启动，未新增、删除或修改业务人工审批；待决 ID：无。运行 Skill 的自动选择仍明确启用。
- 验证：test_quiet_wrappers 8 项、test_adobe_adapters 12 项通过（依赖准备使用 mock、面板文件使用隔离夹具）。测试验证 Windows 原生 CREATE_NO_WINDOW 子进程 GetConsoleWindow()==0 且 stdin/stdout 往返完整；真实无 pip 临时 venv 重定向器与其默认启动的后代 Python 返回相同的控制台 HWND 且 IsWindowVisible=false，stdin/stdout 完整。Mock 检查命令、stdio、环境及离线 bootstrap 的隐藏创建参数。{limit}

# adobe-photoshop 0.1.1：仓库所有者地址修正

所有者已将项目转入个人账号zhang-yj，本版本将本包仓库/市场/Issue的可执行地址改为该账号名下；不创建仓库、不改认证权限或既定人工断点、不安装本机。固定第三方来源与原始证据保留，历史加密标识仅用于读取原凭据，不能成为网络目标。所有运行Skill的主动选择策略与既定确认条件保持。

ADDR-OWNER-01：地址变更由本次明确迁移要求授权；最终没有新增/删除人工审批。入口仍为既有Skill/MCP/脚本，仅Git发布器与导入器增加同账号旧凭据的只读兼容。版本与内容摘要同步更新；迁移验证见仓库docs/owner-migration.md。

# Photoshop · 图像与图层控制 0.1.0 最终导入检查

来源 https://github.com/drmedia/photoshop-mcp/tree/c9e4ed0ee98e02536c221a57b1f4967788cddecd，上游 0.1.0，MIT。原包 vendor/source.zip 未修改；摘要和运行包见 UPSTREAM.json。仅发布 Gogs，不安装本机。

检查入口：plugin.json → onboardingSkill 与 mcp.json → main.py → adapter.json → vendor/runtime.zip 固定入口 → 原包主要工具/面板。已读与追踪：photoshop-uxp/src/dom/workspace.ts:125、extension-registry.ts；packages/photoshop-bridge/src/permission.ts 与 Command Engine 分支。final main.py 的校验、prepare/panel/mcp、配置保留、备份、幂等和错误分支同时纳入检查。归档上游 Skills 不激活。

## 最终断点及所有者决定

以下逐项取自所有者本次逐项答复（2026-12-15），仅记录决定摘要，不发布私聊原文。除 AN 数据保护源于用户全局保护指令、PS 外部手势源于平台强制机制外，各稳定 ID 均由本次对应答复明确决定。条件性保留不会成为普通已授权任务的总确认。

- PS-FOLDER-01：保留 UXP Developer Tool 载入和目录授权手势，首次在面板选目录，复用有效 token；不能伪造或绕过。
- PS-PERM-01：默认 read/edit/external/destructive 全开。只执行用户授权任务；删除、覆盖、丢弃未保存内容的具体对象和操作已明确授权就执行，否则列影响并等待确认。扩展处理器默认不载入，不因 external 权限自动下载/上传。先检查连接、文档和选区，执行后读回。
- PS 默认固定 8774（位于面板自动扫描范围），避开 AE 常用 8765/8766；端口冲突如实报告，不杀其他进程。

外部事实：UXP 用户手势、Adobe 宿主必要脚本/网络设置、CEP 未签名加载与账号/OS/Codex 审批均保留。所有者接受这些外部限制与实验检查范围。新增接入不设泛化安装/发布确认；所选面板的备份与 debug 设置属于明确安装请求的实现。缺少必需路径/实质选择属于必要输入；未授权破坏性动作按所有者规则等待，不伪造授权。

状态分类：上游技术验证（目录 token/权限/预览绑定/读回/保存前提）保留；RULES 中明确任务授权足够的项目为“修改后保留”，重复人工等待删除，仅保留其列出的条件；AN 数据保护为本次新增且依据用户全局指令。待决 ID：无。每份实际运行 Skill 的 allow_implicit_invocation=true；这不赋予额外外部权限。

## 按 ID 核对最终分类

最终运行位置为 skills/control-photoshop/SKILL.md 的同名条目；平台/模式检查在固定 MCP/面板原入口，准备机制位于 main.py。

| ID | 最终分类 | 最终条件 | 决定依据 |
|---|---|---|---|
| PS-FOLDER-01 | 上游保留/外部手势 | 首次 UXP 载入、面板选目录必须用户手势；有效 token 复用 | 接受保留强制平台手势 |
| PS-PERM-01 | 修改后保留 | 四类权限开启；已授权对象/操作直接做，未授权删除/覆盖/丢弃等影响预览后确认 | 本次 PS 权限逐项答复 |

本包共 2 类授权/平台条件。修改后保留项删除已获具体授权后的重复人工等待，未删除范围/预览/实际平台守卫。未决0，无额外总审批。

## 实际改造与分发

不改上游工具逻辑，使用固定源码的编译产物与生产依赖；原创接入 Skill 适配人工等待规则。 Python 适配器只在明确 prepare/panel 时准备当前插件，默认 MCP 不自装、无 npm/联网 pip；不启上游全客户端注册/遥测。Node 生产依赖离线分发；AI 完整 Windows x64 CPython 3.12 wheelhouse --no-index --require-hashes。运行目录与旧版本分开，损坏不覆盖。CEP 原目录备份后替换，连接配置保留，真实宿主加载单独验证。只修改对应 CSXS 当前用户 debug 标志。PS 固定 UXP、PR 固定 CEP，PR PostHog 环境变量从子进程移除，不启 unsafe-script 或可选 AE 桥接。AI 使用官方 --embedded 生命周期。

## 检查边界和验收

已固定源码、沿主要工具/面板审批分支静态追踪、隔离构建；标准测试检查离线准备/重复操作/篡改拒绝/面板保留/stdio MCP initialize 与 tools/list。具体执行结果见 docs/adobe-validation.md。无真实 Adobe 读写/保存/重开验证；PS 27.2、AE 25.6、AN 22、AI 30.1、PR 23.5 均待用户实测，尤其 PS27.2 和 AN22。PR 来源为固定 1.33.0 源码构建，不能当作上游已发布 1.32.0 的实测。未逐行审核全部第三方依赖、闭源宿主及可选外部后端；所有者已明确接受此审查范围，以实验版导入。

静默转发专项复验：Windows 默认标准句柄继承会在新增静默创建选项时丢失输出或等待输入。现对转发型调用显式传递 stdin/stdout/stderr，保持原退出码；10项包装器专项通过，其中9次真实进程链使用合成子程序验证JSON输入输出、stderr、退出23及直接/venv隐藏状态，另验证真实文本工具的Unicode流和错误退出2。不将合成MCP入口子程序等同于实际Adobe/Blender业务验收。该未发布回归与修复记录见市场Issue #27；无新审批点，两份AGENTS的标准流保留规范持续适用。
