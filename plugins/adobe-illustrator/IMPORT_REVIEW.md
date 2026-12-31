# adobe-illustrator 0.3.1：Windows 自定义安装发现

本次核对 plugin.json、host.py、controller.py、MCP 启动与相应 Skill。固定产品名及年份、产品目录和已知可执行相对路径匹配开始菜单登记，解析实际本地目标并去重；签名状态如实提示，按用户明确决定不仅因异常阻止正常使用。探测失败标记未知，保留静默启动、宿主锁、已存在窗口与未知写入不重放。新增、删除和修改的人工审批断点均为 0；系统与宿主强制审批不变。

仓库根 AGENTS.md 现有 Adobe 宿主、权限和静默启动要求适用，无需修改；docs/templates/AGENTS.md 同提交单独澄清本次用户要求的子代理入口核验及签名提示，不扩大平台授权。真实宿主连接、面板安装、发布和当前聊天加载分别验证，未验证项不声称完成。

# adobe-illustrator 0.3.0 宿主启动与共享调用审查

按所有者本次要求，明确的打开应用请求及已授权任务所需的普通窗口操作直接执行。沿 plugin.json、Skill、mcp.json、main.py 到 host.py、controller.py 复核，校验管理器原生回执、启用配置、目录、完整包摘要及共享控制器入口，主机路径仅取 Illustrator 固定产品目录。平台拒绝、回执未知、窗口干扰不切换启动通道。启动前在本地原子保存无凭据的未决记录，只有明确拒绝或同一进程可见窗口读回成功才标为可续用。按宿主锁定业务工具请求，派发前超时可续接，已发送的未知操作禁止自动重放。窗口观察不取得操作租约，已有宿主仍按文档或项目目标重新核对。

沿用此前列出的宿主权限、外传、文档保护及必要手势条件。新增人工审批 0，删除人工审批 0，修改审批 0，待决 ID：无。平台审批、控制器未安装或不可用、后台启动未验证属于实际外部与技术限制。签名面板、上游载荷和现有调用权限未修改。

根 AGENTS.md 的静默启动、桌面共用及并发要求适用，分发模板 docs/templates/AGENTS.md 的应用启动、授权和资源等待规则同步复核。此次改动不写用户本机偏好。入口验证与待验边界见 VALIDATION.json。

# adobe-illustrator 0.2.0：第三方 CEP 直接事件与原生脚本兜底

本次按所有者明确要求接入 Illustrator 第三方 CEP 厂商事件；保留现有 JSX 工具及明确的 .aip app.sendScriptMessage 脚本兜底。本次只改市场源码和运行载荷，未执行 Adobe 安装、真实第三方插件业务操作或用户本机设置。vendor/source.zip、上游 commit 与 MIT 许可不变。实际补丁见 patches/vendor-direct.diff；运行 wheel 的源模块、RECORD、外部 requirements.lock 哈希、面板 dist 和 adapter/UPSTREAM 摘要已同步。

最终入口复核：plugin.json / mcp.json → main.py → adapter.json → vendor/runtime.zip 的 wheel illustrator_mcp.server → tools/__init__.py → plugin_interfaces.py 注册 → host/cep.py → 既有 BridgeJobPolicy → websocket_bridge.py 的独立 cepPlugin 请求与关联回执 → cep-extension/src/transport/inbound.ts → PanelSession.ts 独立分支（在 evalScript 之前）→ CepPlugins.ts → CEP getExtensions/requestOpenExtension/application event/response listener。现有面板忙/请求 ACK/未知作业状态及 guard 逻辑继续使用。旧面板缺 capability 时在发送前拒绝；常规 JSX 请求的文件交接协议不变。Native 固定参数经既有 illustrator_execute_script 的 guard、文档绑定与文件保护执行。没有自动重放或从超时自动切脚本。第三方事件只按已登记厂商协议执行，默认登记为空，示例配置不自动生效。广播消息禁止凭据和敏感内容，用户业务结果须厂商回执与实际读回核实。

| ID | 最终分类 | 最终条件及触发位置 | 所有者决定依据 |
|---|---|---|---|
| AI-FILE-01 | 修改后保留 | 原明确保存/覆写与未授权覆盖/丢失保护；原 PDF/SVG 保存前提，原生脚本兜底走现有保护；CEP 事件的目标文档须按厂商接口明确及读回 | 原 AI 文件逐项决定，本次要求保留脚本兜底 |
| AI-CEP-01 | 新增技术输入，外部事实 | tools/plugin_interfaces.py 只读取实际厂商接口登记 JSON；输入、结果 schema 与明确操作映射，未登记 UI-only 接口返回 unsupported。面板 show=true 只为明确可见请求，CEP 宿主可用性与厂商权限由宿主及目标决定 | 本次明确要求直接调用、分别设计；已有任务授权覆盖相应命令，未知协议属于必要输入而非追加人工审批 |

没有新增独立人工审批等待，原 1 类人工授权边界不变；未决 ID 为空。所有运行 Skill 允许隐式调用。原闭源 Illustrator 宿主与第三方业务效果需实际环境验证的边界仍保留。两份 AGENTS 复核：仓库根 AGENTS.md 需修改并已由同次变更更新 host-specific/no replay/验收边界。docs/templates/AGENTS.md 需修改，已同步 Adobe 五款及第三方接口授权规则；仓库模板不自动应用本机。

验证：已有 TS 编译器和 Vite 工具链隔离编译、Python 模块编译通过；实际 wheel 注册器和模拟 vendor 调用、输入不符、未知结果、原 jobId 重复保护通过；实际打包 panel JS 在 Node VM 合成 CEP Native/WebSocket 夹具上检查 discovery、show、有效及错误回执、超时未知、无 JSX 派发，保留旧脚本分支。该 VM 运行发布版会话和连接代码，跳过最终 React DOM 渲染；独立无头 GUI 夹具因本机浏览器 DevTools 调试目录机制拒绝启动，未做真实面板视觉验证。根独立临时 HOME 离线 prepare、重复 prepare、真实 stdio initialize/tools/list 共 17 项（新增四项）通过。真实 Illustrator/厂商 .aip/CEP 插件以及业务效果未验收。

# adobe-illustrator 0.1.2：自动工具静默启动

复核最终 manifest、stdio MCP、控制 Skill 与共享 main.py。Node 版本探测和 Node MCP 子进程采用 Windows CREATE_NO_WINDOW，Python MCP 与虚拟环境依赖准备使用下述首次隐藏的专用控制台；保持原命令、环境、工作目录、超时、stdout/stderr 与结束码。CPython 3.12 的 Windows venv 重定向器启动真实 Python 时使用创建标志 0，并仅转交标准句柄相关 startup flags。给外层 venv 重定向器单独设置 CREATE_NO_WINDOW 不能保证真实 Python 及 ensurepip 的后代静默。venv 子进程采用 CREATE_NEW_CONSOLE 与 STARTF_USESHOWWINDOW/SW_HIDE，使专用控制台从创建起隐藏并由后代继承。先创建无 pip 的 venv，再显式运行原离线 ensurepip 参数，保持 VIRTUAL_ENV、工作目录、PYTHONHOME/PYTHONPATH 清理、输出捕获和异常。五个接入适配器内容保持逐字节一致，固定第三方源/离线 payload/签名面板仍为原归档。

- 仓库根 AGENTS.md：需修改并在同一源码变更加入 Windows 非交互进程从创建起静默、保留 MCP stdio、隐式 bootstrap 和重试采用相同规则，以及 GUI 首次显示不激活的要求。最终入口已按适用条款复核。
- docs/templates/AGENTS.md：需修改并同步加入“工具静默启动与前台保护”段落，限制自动打开网页/终端等展示行为，明确真实手工输入与宿主安全机制。该模板同步与应用到用户本机是两项操作。
- 最终断点沿用此前逐项决定依据和触发条件（AI-FILE-01（一类））。实际安装/认证/宿主批准由原明示授权及实际平台机制处理。本次修复依据所有者要求工具静默启动，未新增、删除或修改业务人工审批；待决 ID：无。运行 Skill 的自动选择仍明确启用。
- 验证：test_quiet_wrappers 8 项、test_adobe_adapters 12 项通过（依赖准备使用 mock、面板文件使用隔离夹具）。测试验证 Windows 原生 CREATE_NO_WINDOW 子进程 GetConsoleWindow()==0 且 stdin/stdout 往返完整；真实无 pip 临时 venv 重定向器与其默认启动的后代 Python 返回相同的控制台 HWND 且 IsWindowVisible=false，stdin/stdout 完整。Mock 检查命令、stdio、环境及离线 bootstrap 的隐藏创建参数。{limit}

# adobe-illustrator 0.1.1：仓库所有者地址修正

所有者已将项目转入个人账号zhang-yj，本版本将本包仓库/市场/Issue的可执行地址改为该账号名下；不创建仓库、不改认证权限或既定人工断点、不安装本机。固定第三方来源与原始证据保留，历史加密标识仅用于读取原凭据，不能成为网络目标。所有运行Skill的主动选择策略与既定确认条件保持。

ADDR-OWNER-01：地址变更由本次明确迁移要求授权；最终没有新增/删除人工审批。入口仍为既有Skill/MCP/脚本，仅Git发布器与导入器增加同账号旧凭据的只读兼容。版本与内容摘要同步更新；迁移验证见仓库docs/owner-migration.md。

# Illustrator · 矢量与画板控制 0.1.0 最终导入检查

来源 https://github.com/jinkeda/Illustrator_MCP/tree/152f21a430c2001fd16330fd9ffa6b1a98b8f27f，上游 4.1.0，MIT。原包 vendor/source.zip 未修改；摘要和运行包见 UPSTREAM.json。仅发布 Gogs，不安装本机。

检查入口：plugin.json → onboardingSkill 与 mcp.json → main.py → adapter.json → vendor/runtime.zip 固定入口 → 原包主要工具/面板。已读与追踪：illustrator_mcp/server.py、config.py、tools/_export.py、execution/evidence.py、CEP dispatch 与保存/导出上下文。final main.py 的校验、prepare/panel/mcp、配置保留、备份、幂等和错误分支同时纳入检查。归档上游 Skills 不激活。

## 最终断点及所有者决定

以下逐项取自所有者本次逐项答复（2026-12-15），仅记录决定摘要，不发布私聊原文。除 AN 数据保护源于用户全局保护指令、PS 外部手势源于平台强制机制外，各稳定 ID 均由本次对应答复明确决定。条件性保留不会成为普通已授权任务的总确认。

- AI-FILE-01：用户明确要求保存或覆盖具体文件时直接执行；未授权覆盖或丢弃未保存内容先展示影响等确认。PDF/SVG 必须已有保存原文件；这是技术前提，不能伪造已保存。
- overwrite=fail/version/replace 按实际授权选择，不默认 replace。证据检查的 caller 判断由模型核验，不额外要求人工点一次批准；不能伪造视觉证据。
- 优先类型化路径/对象工具，必要脚本遵守 ExtendScript/ES3。读文档/选择及截图，修改后读回。连接配置保留，默认回环 WebSocket 8081；此包 --embedded 随 stdio 管理生命周期，不启动共享后台服务。

外部事实：UXP 用户手势、Adobe 宿主必要脚本/网络设置、CEP 未签名加载与账号/OS/Codex 审批均保留。所有者接受这些外部限制与实验检查范围。新增接入不设泛化安装/发布确认；所选面板的备份与 debug 设置属于明确安装请求的实现。缺少必需路径/实质选择属于必要输入；未授权破坏性动作按所有者规则等待，不伪造授权。

状态分类：上游技术验证（目录 token/权限/预览绑定/读回/保存前提）保留；RULES 中明确任务授权足够的项目为“修改后保留”，重复人工等待删除，仅保留其列出的条件；AN 数据保护为本次新增且依据用户全局指令。待决 ID：无。每份实际运行 Skill 的 allow_implicit_invocation=true；这不赋予额外外部权限。

## 按 ID 核对最终分类

最终运行位置为 skills/control-illustrator/SKILL.md 的同名条目；平台/模式检查在固定 MCP/面板原入口，准备机制位于 main.py。

| ID | 最终分类 | 最终条件 | 决定依据 |
|---|---|---|---|
| AI-FILE-01 | 修改后保留 | 明确保存/覆写具体文件直接做，否则覆盖/丢未保存等确认；PDF/SVG 保存原件前提保留 | 本次 AI 文件逐项答复 |

本包共 1 类授权/平台条件。修改后保留项删除已获具体授权后的重复人工等待，未删除范围/预览/实际平台守卫。未决0，无额外总审批。

## 实际改造与分发

不改上游工具逻辑，使用固定源码的编译产物与生产依赖；原创接入 Skill 适配人工等待规则。 Python 适配器只在明确 prepare/panel 时准备当前插件，默认 MCP 不自装、无 npm/联网 pip；不启上游全客户端注册/遥测。Node 生产依赖离线分发；AI 完整 Windows x64 CPython 3.12 wheelhouse --no-index --require-hashes。运行目录与旧版本分开，损坏不覆盖。CEP 原目录备份后替换，连接配置保留，真实宿主加载单独验证。只修改对应 CSXS 当前用户 debug 标志。PS 固定 UXP、PR 固定 CEP，PR PostHog 环境变量从子进程移除，不启 unsafe-script 或可选 AE 桥接。AI 使用官方 --embedded 生命周期。

## 检查边界和验收

已固定源码、沿主要工具/面板审批分支静态追踪、隔离构建；标准测试检查离线准备/重复操作/篡改拒绝/面板保留/stdio MCP initialize 与 tools/list。具体执行结果见 docs/adobe-validation.md。无真实 Adobe 读写/保存/重开验证；PS 27.2、AE 25.6、AN 22、AI 30.1、PR 23.5 均待用户实测，尤其 PS27.2 和 AN22。PR 来源为固定 1.33.0 源码构建，不能当作上游已发布 1.32.0 的实测。未逐行审核全部第三方依赖、闭源宿主及可选外部后端；所有者已明确接受此审查范围，以实验版导入。

静默转发专项复验：Windows 默认标准句柄继承会在新增静默创建选项时丢失输出或等待输入。现对转发型调用显式传递 stdin/stdout/stderr，保持原退出码；10项包装器专项通过，其中9次真实进程链使用合成子程序验证JSON输入输出、stderr、退出23及直接/venv隐藏状态，另验证真实文本工具的Unicode流和错误退出2。不将合成MCP入口子程序等同于实际Adobe/Blender业务验收。该未发布回归与修复记录见市场Issue #27；无新审批点，两份AGENTS的标准流保留规范持续适用。
