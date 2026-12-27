# mifblender 0.1.3 本机候选

依赖准备先将官方 PyPI 的锁定 wheel 下载到当前运行版本的专用目录。支持续传的 pip 增加有限重试，失败时报告阶段和校验通过的数量。下载完成后逐个核对记录，再用相同锁文件离线安装。用户显式提供的 wheelhouse 仍只在离线安装阶段读取。版本验证成功后才写就绪回执。未改变官方包、写入范围、生成式开关和手动断点，根 AGENTS.md 和分发模板均无需调整。

Windows x64、Python 3.12 空目录实测从官方 PyPI 下载并校验全部 31 项，安装后上游版本为 1.5.5。独立目录仅预置 30 项时，实际复用 30 项、补齐原先中断的 4 MB 依赖，复验通过，第二次准备直接复用。静帧成功和写出失败后均已读回原场景参数。未向线上发布，也未重新安装现有 Blender。

## 动画格式下的静帧提示

`skills/control-blender/SKILL.md` 增加 FFMPEG 静帧写出的前置检查、临时 PNG 切换、错误后的读回和原设置恢复说明，不修改官方上游包。通过已安装 MCP 连接隔离无界面 Blender 5.2.1 的临时场景，真实复现 FFMPEG 写静帧错误；切换 PNG 成功生成并查看 64×64 图片，再恢复 FFMPEG，格式、媒体类型、颜色、视频编码、分辨率和输出路径读回一致。没有更改已有场景或用户偏好。根 AGENTS.md 与分发模板已审阅，能力和授权边界不变，无需修改；人工断点未新增或移除。候选尚未发布和安装。

# mifblender 0.1.2 自动工具静默启动

复核最终 manifest、stdio MCP、控制 Skill 与 main.py。环境包版本探测、依赖准备、官方 add-on setup/--check 及 MCP 子进程通过下述首次隐藏的专用控制台启动；保持命令、MIF 禁用生成式环境、stdio、超时与结束码。CPython 3.12 的 Windows venv 重定向器启动真实 Python 时使用创建标志 0，并仅转交标准句柄相关 startup flags。给外层 venv 重定向器单独设置 CREATE_NO_WINDOW 不能保证真实 Python 及 ensurepip 的后代静默。venv 子进程采用 CREATE_NEW_CONSOLE 与 STARTF_USESHOWWINDOW/SW_HIDE，使专用控制台从创建起隐藏并由后代继承。先创建无 pip 的 venv，再显式运行原离线 ensurepip 参数，保持 VIRTUAL_ENV、工作目录、PYTHONHOME/PYTHONPATH 清理、输出捕获和异常。官方上游源与锁定依赖内容继续按原固定记录复用。

- 仓库根 AGENTS.md：需修改并在同一源码变更加入 Windows 非交互进程从创建起静默、保留 MCP stdio、隐式 bootstrap 和重试采用相同规则，以及 GUI 首次显示不激活的要求。最终入口已按适用条款复核。
- docs/templates/AGENTS.md：需修改并同步加入“工具静默启动与前台保护”段落，限制自动打开网页/终端等展示行为，明确真实手工输入与宿主安全机制。该模板同步与应用到用户本机是两项操作。
- 最终断点沿用此前逐项决定依据和触发条件（MIF-SETUP-01、MIF-MODE-01、MIF-PROJECT-01、MIF-DESTRUCTIVE-01、MIF-OVERWRITE-01、MIF-WRITE-ROOT-01、MIF-VISIBILITY-01）。实际安装/认证/宿主批准由原明示授权及实际平台机制处理。本次修复依据所有者要求工具静默启动，未新增、删除或修改业务人工审批；待决 ID：无。运行 Skill 的自动选择仍明确启用。
- 验证：test_quiet_wrappers 8 项、test_mifblender 8 项通过（包括准备失败/复用、CLI plan/status 与 MCP 启动参数）。测试验证 Windows 原生 CREATE_NO_WINDOW 子进程 GetConsoleWindow()==0 且 stdin/stdout 往返完整；真实无 pip 临时 venv 重定向器与其默认启动的后代 Python 返回相同的控制台 HWND 且 IsWindowVisible=false，stdin/stdout 完整。Mock 检查命令、stdio、环境及离线 bootstrap 的隐藏创建参数。{limit}

# mifblender 0.1.1：仓库所有者地址修正

所有者已将项目转入个人账号zhang-yj，本版本将本包仓库/市场/Issue的可执行地址改为该账号名下；不创建仓库、不改认证权限或既定人工断点、不安装本机。固定第三方来源与原始证据保留，历史加密标识仅用于读取原凭据，不能成为网络目标。所有运行Skill的主动选择策略与既定确认条件保持。

ADDR-OWNER-01：地址变更由本次明确迁移要求授权；最终没有新增/删除人工审批。入口仍为既有Skill/MCP/脚本，仅Git发布器与导入器增加同账号旧凭据的只读兼容。版本与内容摘要同步更新；迁移验证见仓库docs/owner-migration.md。

# MifBlender 0.1.0 导入审查

## 来源与分发

- 上游 1.5.5：`https://github.com/mifsopo1/MifBlender`，静态审阅 commit `08e091d56db958c5fb9ffc8bffaa9ff2e7bfc936`。
- 实际执行包：官方 PyPI `mifblender-mcp==1.5.5`，wheel 及全部依赖 SHA-256 见 UPSTREAM.json / requirements-win-py312.lock。官方 wheel 中的 297 份源文件逐字节匹配上述审阅 checkout；无差异。
- 原创接入代码及 Skill 为 MIT；官方原包单独按其许可运行。服务端/上游 Skills 为自定义许可、add-on 为 MIT、书籍为 CC BY-NC-ND 4.0。市场不复制或改造上游服务端/Skills/书籍，仅从官方 PyPI 获取未修改原包。
- 本版 Windows x64 / CPython 3.12 固定 wheel 锁；Blender 支持范围 3.6–5.3 为上游声明，不能代替本机验收。

## 检查覆盖与限制

| 入口 | 实际读取/追踪 | 限制 |
|---|---|---|
| 最终 plugin.json → control-blender/SKILL.md / agents/openai.yaml | 独立编写的引导、工具发现、调用规则和逐项授权边界；策略 true | 模型是否实际选择须在具体会话验证 |
| 最终 mcp.json → main.py → 原包 __main__.py → mcp-server/server.py | 原包入口全文；MCP 注册、find_tools/mif_call 分派、Python 入口、工具包/项目模式/生成式开关；服务端 __main__ 不走 setup | 不把类型和工具数量当作全部工作流验收 |
| main.py prepare → 官方 setup_cli.py | 发现/目标选择/Continue 确认/--yes/--no-clients/安装/读回/令牌；官方 Blender 后台安装脚本 | 未运行用户 Blender 安装；不修改本机客户端 |
| server → add-on | ops_file.py 清理/文件覆盖；ops_nodes.py 已链接接口删除；ops_gen.py 项目模式；cap.py 超限预览；mif_write_roots.py / write_roots.py 路径限制；run_python 偏好与调用链 | 未逐个实测 741 工具、全部 Blender 构建和第三方插件 |
| 上游帮助/引用 | use-mifblender 全文、领域 Skills 的入口/引用、公共 book 规则、tool_help.json / packs.json 对应说明 | 不复制上游 Skill，任务相关内容通过原包 bl_book / mif_help 读取 |
| 第三方依赖/其他后端 | METADATA 依赖与固定 wheel 摘要；Blender 主路径静态追踪 | SDK/所有可选后端和 GPU 分支未完整审阅；所有者已明确接受该范围后导入。Skill 只编排 Blender，原包其他后端仍存在，不宣称技术隔离 |

## 自动选择

唯一运行时 Skill `control-blender`，agents/openai.yaml 明确 `policy.allow_implicit_invocation: true`。原创接入 Skill，未修改上游受限许可 Skills。普通建模、材质、节点、动画和渲染不增加人工审批。

## 最终完整断点表

决定依据：2026-12-14 所有者对本次逐项导入检查的明确选择；只保存必要摘要，不转载私人对话。

| ID | 来源/最终状态 | 实际位置与触发 | 所有者决定及执行范围 |
|---|---|---|---|
| MIF-SETUP-01 | 上游交互保留于原包；本接入用受支持参数不再触发重复 Continue | 上游 setup_cli.py:469-475、609-613；最终 main.py setup_command/prepare、Skill 安装段 | 用户明确要求安装/更新且 blender.exe 目标明确后，--no-clients --blender PATH --yes 直接执行。缺少目标仅补必要输入；入库不运行安装；没有授权不进入 prepare |
| MIF-MODE-01 | 通过官方配置禁用生成式；不触发首次项目模式提问 | 原 server.py:13456-13478 仅在 _GENERATIVE 为 true 时输出选择问题；最终 child_env / mcp.json 固定 MIF_GENERATIVE=off、MIF_ALLOW_GENERATIVE=0 | 所有者选择本插件固定禁用生成式，保持普通建模等功能；不询问或擅自启用生成式，不改 Blender 全局偏好。保留 run_python 但 Skill 禁止用其绕过此决定，不声称任意 Python 被沙箱隔离 |
| MIF-PROJECT-01 | 上游保留，接入明确授权范围 | 上游 server.py:13759-13760、addon cap.py:466-499；最终 Skill 边界段 | 更改操作上限或既有计划需要所有者明确要求，否则展示变更等待确认。参数/预览/读回本身不算人工审批，不拆分绕过既定限制 |
| MIF-DESTRUCTIVE-01 | 确认参数保留；接入按明确操作授权执行 | server.py:5788-5797；addon ops_file.py:1030-1038；ops_nodes.py:1931-1934；最终 Skill 边界段 | 已明确授权对象和删除/清理/断开操作时说明影响并执行，不再重复询问；否则展示对象和影响等待确认。confirm/previewId 不证明人已授权 |
| MIF-OVERWRITE-01 | 上游保留；接入按明确操作授权执行 | addon ops_file.py:571-575；server.py:5117-5118；图片/导出 overwrite/discard_unsaved 分支；最终 Skill 边界段 | 明确授权具体覆盖或丢弃操作后直接执行；未授权先展示影响等待确认，保留路径校验与读回 |
| MIF-WRITE-ROOT-01 | 上游写入范围校验保留；接入按用户指定目录设置 | mif_write_roots.py check / add-on write_roots.py；最终 Skill 边界段 | 用户明确指定输出目录时仅追加该具体目录，保留现有列表；其他扩展先展示目录并等待确认。损坏配置不覆盖，不扩大为磁盘/用户根目录 |
| MIF-VISIBILITY-01 | 审查范围限制已接受，不是运行时审批 | 本报告覆盖表 / UPSTREAM.json | 所有者明确接受 Blender 主路径静态检查及未完整审阅的可选后端/SDK/GPU 分支后导入；不将此接受描述为所有功能已实测 |

最终接入保留 4 类条件式人工授权边界（PROJECT、DESTRUCTIVE、OVERWRITE、WRITE-ROOT）；重复 SETUP 提问不触发，生成式首次模式提问不触发。删除/覆盖等已有明确授权则不重复确认。没有新增例行总审批；路径/令牌/版本/哈希校验为自动校验，必要目标输入和外部执行审批单列。所有者未限定必须只有一个断点。待决 ID：无。

## 外部事实

Codex/OS 执行权限、Blender 本地令牌、Allow run_python 偏好及官方正在运行 Blender 时的拒绝均保留，不伪造或关闭。run_python 在 Blender 进程权限内执行，不能将自动选择说成额外权限。官方原包可能在 .mifbridge 写本地令牌/日志；不将这些文件加入仓库。

市场 services 为空，不把 Blender 内部插件假装为 python-http 服务。管理器只负责市场插件安装，首次环境准备由 onboarding Skill/本插件 main.py 负责；prepare-runtime 不等于 Blender add-on 安装完成。

## 验证

- 官方 wheel 与审阅源码 297 文件比对一致，31 个依赖包固定版本/摘要；上游源码未修改。
- 隔离安装与重复准备成功；真实 stdio 初始化、工具发现/帮助和生成式拒绝通过。GUI 无参数入口通过。完整回归 83 项，82 通过，真实 Codex 安装集成 1 项默认跳过；Skill 结构及 catalog 校验通过。DPAPI 测试在当前 Windows 用户上下文通过，未降低加密要求。
- 最终入口、安装范围、生成式强制关闭、授权边界、自动选择与引用均重新复核；安装/失败/重复请求与真实 MCP 协议检查结果记录到 docs/validation.md。
- 全部测试仅在工作区隔离目录；不操作用户实际 Blender、Codex 缓存和安装配置。
- 尚未验证：真实 Blender 场景操作、所有版本/第三方插件、当前 Codex 会话已加载。不能把协议检查当成这些验收。

静默转发专项复验：Windows 默认标准句柄继承会在新增静默创建选项时丢失输出或等待输入。现对转发型调用显式传递 stdin/stdout/stderr，保持原退出码；10项包装器专项通过，其中9次真实进程链使用合成子程序验证JSON输入输出、stderr、退出23及直接/venv隐藏状态，另验证真实文本工具的Unicode流和错误退出2。不将合成MCP入口子程序等同于实际Adobe/Blender业务验收。该未发布回归与修复记录见市场Issue #27；无新审批点，两份AGENTS的标准流保留规范持续适用。

## 0.1.4 多聊天审查

若任务需要打开 Blender，先查本聊天窗口和 bl_status。桥接未就绪且需要启动时，用 windows-cowork 的 find_apps 查明 Blender，再用 launch_app 的 app_name 或经核验路径在本聊天后台启动，读回窗口和 bl_status。已有任务占用时等待，禁止抢占用户活动窗口。共享同一工具库目录的进程按单次场景调用排队，find_tools 可并行。state=waiting 且 dispatched=false 时按 retry_after_ms 等待，自行读回场景后续接原调用。调用之间可能切换工程，临时设置恢复前须核对文件和当前值，涉及连续写操作时用受支持的单次批处理。写入结果未知时先查 bl_call_log 和实际场景。

已检查运行入口、锁的获取与释放、Skill、manifest 和原验证记录。依照所有者本轮明确的并行与等待要求保留已有授权和人工断点，未增加人工确认。仓库根 AGENTS.md 的发布开发规则继续适用，分发模板 docs/templates/AGENTS.md 已同步多聊天续接与独立修复职责。保留上游原包和生成式关闭策略，启动调用已验证的 windows-cowork 能力。
