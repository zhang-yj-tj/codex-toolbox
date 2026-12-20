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
