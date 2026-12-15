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
