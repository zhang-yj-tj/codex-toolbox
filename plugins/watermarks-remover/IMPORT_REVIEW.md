# watermarks-remover 0.2.3：自动工具静默启动

复核最终 manifest、四份 Skill、main.py 的独立 text-inspect/text-clean/text-score 启动链。入口以 Windows CREATE_NO_WINDOW 启动原有文本脚本；当前解释器处于 venv 时，使用 CREATE_NEW_CONSOLE 与 STARTF_USESHOWWINDOW/SW_HIDE 创建不可见且供重定向器后代继承的控制台。保持原参数（包含 -- 分隔）、stdio、返回码及异常。文本脚本、上游来源材料和原有服务访问规则继续复用。

- 仓库根 AGENTS.md：需修改并在同一源码变更加入 Windows 非交互进程从创建起静默、保留 MCP stdio、隐式 bootstrap 和重试采用相同规则，以及 GUI 首次显示不激活的要求。最终入口已按适用条款复核。
- docs/templates/AGENTS.md：需修改并同步加入“工具静默启动与前台保护”段落，限制自动打开网页/终端等展示行为，明确真实手工输入与宿主安全机制。该模板同步与应用到用户本机是两项操作。
- 最终断点沿用此前逐项决定依据和触发条件（WM-NORMALIZE-01（唯一一类包内人工审批），WM-CODE-01、WM-REWRITE-01、WM-INSTALL-01、HUMANIZER-INSTALL-01 沿用下表适用决定）。实际安装/认证/宿主批准由原明示授权及实际平台机制处理。本次修复依据所有者要求工具静默启动，未新增、删除或修改业务人工审批；待决 ID：无。运行 Skill 的自动选择仍明确启用。
- 验证：test_quiet_wrappers 8 项通过，文本客户端返回原子进程退出码，并保留传入参数与 stdio。测试验证 Windows 原生 CREATE_NO_WINDOW 子进程 GetConsoleWindow()==0 且 stdin/stdout 往返完整；真实无 pip 临时 venv 重定向器与其默认启动的后代 Python 返回相同的控制台 HWND 且 IsWindowVisible=false，stdin/stdout 完整。Mock 检查命令、stdio、环境及离线 bootstrap 的隐藏创建参数。{limit}

# watermarks-remover 0.2.2：仓库所有者地址修正

所有者已将项目转入个人账号zhang-yj，本版本将本包仓库/市场/Issue的可执行地址改为该账号名下；不创建仓库、不改认证权限或既定人工断点、不安装本机。固定第三方来源与原始证据保留，历史加密标识仅用于读取原凭据，不能成为网络目标。所有运行Skill的主动选择策略与既定确认条件保持。

ADDR-OWNER-01：地址变更由本次明确迁移要求授权；最终没有新增/删除人工审批。入口仍为既有Skill/MCP/脚本，仅Git发布器与导入器增加同账号旧凭据的只读兼容。版本与内容摘要同步更新；迁移验证见仓库docs/owner-migration.md。

# Watermarks Remover 0.2.1 最终导入审查

本次所有者明确选择“处理顺序：先改写，再去水印”。已检查四份最终运行 Skill、自动选择配置、remove-ai-marks 的 removal-matrix 运行引用、客户端 main.py、原始来源记录和服务入口；只调整 Skill 编排，未修改上游归档、清理脚本、HTTP 协议或服务版本。英文 Humanizer / 中文 Humanizer-zh 是改写阶段，位于确定性清理上游；中英混合按段落选择。可先只读检查原文，不能先做修改性清理；明确将改写后的工作文件交给清理器，最终复检。容器保持原格式和结构，默认保留原件。直接 CLI/HTTP 不自动调用模型，不把提示流程说成程序强制的模型流水线。

| ID | 最终变化、位置和触发 | 明确决定与最终处理 |
|---|---|---|
| WM-REWRITE-01 | 四份运行 Skill、removal-matrix；含文本改写任务先 Humanizer，再清理其产物，最后复检 | 本次明确选择先改写再去水印；既有已请求改写不重复确认。未新增人工等待 |
| WM-CODE-01 | 保留 remove-ai-marks 代码范围；普通清理不修改可执行代码 | 沿用既有“明确要求代码改写直接执行；普通清理不改代码”决定 |
| WM-NORMALIZE-01 | 保留四入口引用的同一激进 Unicode 影响确认 | 沿用既有保留决定；仍唯一一类包内人工审批，不因顺序调整删除 |
| WM-INSTALL-01 / HUMANIZER-INSTALL-01 | 上游独立安装器、Hook、独立市场仍仅为证据归档，不在调用链 | 沿用统一原生市场及仅入库范围，不安装本机或另建市场 |

四份 Skill 继续允许自动选择。最终保留 1 类人工审批（WM-NORMALIZE-01），新增 0 类、删除 0 类、未决项为空。所有者既有纯字符/元数据清理不额外改写、事实/引用/代码保护继续有效；输入缺失、服务失败及格式不支持是必要输入或技术状态，不设泛化确认。此次发布只到现有 Gogs main，不修改客户端安装和配置。

验证使用现有来源/许可/路由校验、真实文本/PNG 清理及失败/重复操作回归；四份 Skill 结构校验和最终目录摘要检查。没有为文字调整增加实现同义断言测试，也不把结构检查或合成夹具说成模型始终遵循顺序、真实文档版式或厂商水印检测已验收。最终完整结果见 docs/validation.md。

以下为历史版本审查；旧的“先清理再改写再清理”顺序由上述 0.2.1 规则替代。

# Watermarks Remover 0.2.0 最终导入审查

## 来源与本次范围

以本市场 0.1.0 为基础，服务仍为 watermarks-service 0.1.0。新增两份 MIT 许可纯 Skill：blader/humanizer 5.0.0（a7d8ee075f06e624024beac0d4485b179a5e16ab）及 op7418/Humanizer-zh 2026-09-23 修订（f4518a8eab97b8bfebc66a89d34320a89bef6930）。本次所有者明确要求合入现有 watermarks-remover，不另建插件/市场，不安装本机副本。

新增 HUMANIZERS.json 固定来源、版本/修订、原文摘要和归档文件清单；humanizer-sources.zip 直接读取固定 Git blob，保留原文证据而非执行入口。每份运行 Skill 都保留上游 MIT LICENSE。原 watermarks 的 UPSTREAM.json、upstream-source.zip、服务源码与既有许可不变。

## 实际覆盖与改造

| 入口 | 已检查内容和实际改动 | 边界 |
|---|---|---|
| 上游 humanizer | 根 SKILL.md 全文（26 类）、LICENSE、agents/openai.yaml、Claude/Codex/Cursor manifest、两份 marketplace、package.json、包验证脚本入口及文件树 | 只有根 Skill 作为运行提示；没有 MCP、Hook 或运行脚本依赖；CI/安装包装不执行 |
| 上游 Humanizer-zh | 根 SKILL.md 全文（31 类）、LICENSE、README/CHANGELOG、文件树和只读测试材料 | 根 Skill 自包含，来源链接用于归因，不是必须加载的外部操作入口 |
| 四份最终 Skill | 原 remove-ai-marks、clean-user-facing-text 路由到新增 humanizer/humanizer-zh；复核正文、openai.yaml、相互引用及既有保护约束 | 四份均明确 allow_implicit_invocation: true；按段落语言选择，不机械重写两遍 |
| 英文运行副本 | 新增 task-scoped 融合段；把“可从记忆补充事实”收紧为仅原文/用户来源，并修正两处示例中新添事实/实验方法的问题 | 保留事实、数据、限定、原意、引文、声音及受保护代码，示例不作为新增事实授权 |
| 中文运行副本 | 新增融合段、MIT 标记与 openai.yaml；移除非通用 allowed-tools 名称列表，保留补充必要信息的普通询问 | 不是删除审批；AskUserQuestion 名称本身不授予权限，不增加改写等待 |
| 服务与客户端 | 新增纯 Skill 不改 main.py、服务 server.py 或其余 18 个 vendor 模块；服务依赖保持 0.1.0 | 纯润色由当前 Codex 模型执行，不需服务/外部模型 API；确定性清理仍依原流程真实运行，失败不谎报完成 |

## 最终完整断点与所有者决定

| ID | 来源/变化 | 最终位置及触发条件 | 所有者决定依据与状态 |
|---|---|---|---|
| WM-CODE-01 | 旧版重复审批已删除，本次不恢复 | remove-ai-marks 的 code scope；新 Humanizer 只处理正文，保护代码/命令/标识符 | 既有明确决定：已请求代码改写则按范围直接做，普通清理不改代码；继续落实 |
| WM-NORMALIZE-01 | 旧版保留，新增入口引用同一规则 | 原两份 Skill 的 Retained approval，以及新增 Humanizer 的融合段；激进同形字、NFKC、移除 emoji glue 之前说明影响、等待适用接受决定 | 所有者既有逐项决定明确保留；最终仍为唯一一类包内人工审批，不因四入口变四种 |
| WM-REWRITE-01 | 旧版改造保留，扩展到新增中英规则 | 任务包含润色/改写/降低统计信号时由 Codex 直接改，不重复确认；字符/元数据清理或只审阅不自行增加改写 | 所有者先前明确选择按任务执行，本次要求合入两份改写 Skill；无新增审批 |
| WM-INSTALL-01 | 旧上游全局安装器不可达 | 仅作为原始归档，不执行 install_skill.py/Hook | 已定统一原生市场分发及本次只入库范围；不改本机安装 |
| HUMANIZER-INSTALL-01 | 上游独立安装入口不纳入本融合包 | 上游 .agents marketplace 的 authentication=ON_INSTALL、README npx/clone 安装说明只在源证据归档；最终沿用现有 watermarks 市场条目与策略 | 本次明确“合入 watermarks-remover”及既定单市场分发；不发布独立上游市场，不执行独立安装，不声称取消宿主认证 |

两份上游正文未发现新增的“先得到同意再润色”审批。必要信息缺失时询问、仅对已授权文件写回是任务输入/范围边界；教学示例中的确认备份或“我不同意”不是代理审批。移除非通用工具名、按语言路由及事实保护不产生新人工等待。

最终包内保留 WM-NORMALIZE-01，共 1 类。未决项：无；新增人工审批：无。以上最终表在发布前报告所有者，既有决定继续覆盖对应触发条件，无额外总发布确认。

## 验证与限制

四份 Skill 结构、自动选择和相对引用检查通过；新增测试核对原始 Git 证据摘要、MIT 许可、四入口与英文事实保护适配；原服务认证/启停、文本与 PNG 清理、离线不写文件、独立文本入口等回归通过。完整市场测试结果与便携包见 docs/validation.md，不将静态测试当作所有模型/所有文体的改写质量保证。

不新增服务、MCP、Hook、模型权重或 npm/pip 安装，不部署本机环境。润色改善不证明人类原创、不保证 textGrain 或任何 AI 检测结果。用作背景的外部研究链接不等同已验证的厂商检测实现。

只读检查本机反馈记录目录未发现已有目录或 watermarks-remover 记录，本次没有提交/关闭 Issue。发布目标为既定 Gogs main；不更新 GitHub，不创建独立分支/工作树。以下保留 0.1.0 的历史审查，旧版本号及“两份 Skill”等描述只适用于历史。

---

## 历史 0.1.0 审查

# Watermarks Remover 0.1.0 最终导入审查

## 来源与范围

- 上游 guillaumemeyer/watermarks-remover，固定 commit 43f0c346102901656e83c06464a71931b5812687；其 manifest 版本为 0.7.0。本市场适配版为 0.1.0，配套 watermarks-service 0.1.0。
- MIT；原许可证在插件与服务根目录。UPSTREAM.json 固定来源及原始材料压缩包摘要。upstream-source.zip 内容直接读取固定 Git commit 的原始 blob，作为不执行的证据，不作为另一组运行时 Skill。
- 运行入口为两个 Skill → 插件根 main.py；独立文本入口调用保留的五个脚本。服务型入口使用带认证的本机 HTTP 服务；没有新增 MCP。Codex 原生安装与管理器服务依赖分别登记。

## 实际覆盖

| 入口 | 实际追踪与复核 | 边界 |
|---|---|---|
| 两份运行时 Skill | 最终正文、agents/openai.yaml、六份 remove-ai-marks 引用及四份文本引用；对 removal-matrix.md 与 detectors.md 的冲突行为同步适配 | 允许自动选择不等于每轮必调用，不扩大账号权限 |
| 插件 main.py | 参数分发、运行记录、服务身份、远程 HTTPS/禁止重定向、文件读写、文本子进程 | 不启动安装器，不改 Codex 配置；新输出/原子替换，同内容输出不重复写入 |
| 服务 main.py → scripts/server.py | 每实例认证与身份、health/shutdown、路由/选项、检查/清理/批处理、文本改写分支 | 原生 watermark 生成与不适用于此适配版的 OpenAPI 入口不暴露 |
| 服务传递依赖 | UPSTREAM.json 列出的 19 个模块；追踪 Unicode/分类/评分、容器与图像/音视频分支、临时文件/备份、子进程、网络及外部后端条件；检查实际操作的上下文，不以无关键词命中代替复核 | 解析器复用上游实现；实测覆盖文本和 PNG，不能称所有格式都已运行验收 |
| 上游安装与 Hook | .claude-plugin/plugin.json、hooks/hooks.json → run_hook.js → hook_written_file.py，install_skill.py 的替换门槛 | Claude PostToolUse 和本机安装器均不作为本适配版运行入口，未启用自动写后清理 |

运行副本与原始快照的差异有明确边界：服务 vendor 模块只有 server.py 修改，取消强制服务端改写并拒绝 strategy 请求；其余模块字节与原始快照一致。新 main.py 适配管理器生命周期、认证和调用接口。没有安装模型、第三方 Python 包、系统工具或后台启动项。

## 最终完整断点与逐项决定

| ID | 来源/变化 | 原始证据 → 最终位置 | 最终行为 | 所有者明确决定及范围 | 状态 |
|---|---|---|---|---|---|
| WM-CODE-01 | 修改后删除重复审批 | 原 remove-ai-marks/SKILL.md:265、removal-matrix.md:46 → 最终 remove-ai-marks/SKILL.md 的 Requested rewriting、适配后的 removal-matrix.md | 已明确请求代码改写时按范围执行，不再等待第二次同意；普通清理不改标识符/可执行字符串 | 本次所有者逐项选择“明确要求代码改写时直接执行，不重复确认；普通清理不改代码” | 已落实；没有另设代码改写总确认 |
| WM-NORMALIZE-01 | 上游保留 | 原 clean-user-facing-text/SKILL.md:104 → 最终两份 Skill 的 Retained approval WM-NORMALIZE-01 | 激进同形字、NFKC、emoji glue 清理前说明影响，缺少适用接受决定时等待用户确认 | 本次所有者逐项选择“保留：激进归一化前确认影响” | 保留 1 类；两个入口执行同一条件 |
| WM-REWRITE-01 | 流程冲突已改造，不新增审批 | 原 remove-ai-marks/SKILL.md:240–265、server.py:1254–1265 → 最终两份 Skill、removal-matrix.md、服务 server.py 的文本分支 | 已要求文本改写就由 Codex 执行；仅字符/元数据清理不额外改写。HTTP 纯文本清理无需另配模型，服务端 strategy 请求报错，不静默忽略 | 本次所有者逐项选择“按任务执行：已要求改写就直接做；只要求字符或元数据清理时不额外改写” | 已落实；原“总是提出改写选项”不再引出额外等待 |
| WM-INSTALL-01 | 上游安装器门槛在本运行包中不可达 | install_skill.py:233、286 的 --force 替换要求 → 本包无该安装入口 | Codex 原生市场安装由既有管理器处理；不运行上游全局安装器 | 所有者已明确采用原生 Git 市场安装，不另建本地市场；本次请求为入库，持续限定不改本机安装/配置 | 不进入运行链；不是绕过客户端或 OS 的审批 |

最终包内保留的人工审批：WM-NORMALIZE-01，共 1 类；重复代码审批已删除，文本改写冲突已统一。新增人工审批：无。未决 ID：无。最终表在发布前已向所有者报告，三项处理均采用其对应选择；没有新增总发布确认。

## 外部事实、输入与限制

- Codex 执行审批、OS 权限、账号认证不由包内 Skill 取消。原技术校验、认证、健康失败停止保留；新增来源/身份/HTTPS校验属于自动检查，不要求用户多批准一次。
- 真正缺少的输入、输出位置和操作范围是任务参数，不被改写为“是否允许继续”的通用审批。
- 核心服务默认不需要远程改写模型；已配置外部模型的服务端文本 strategy 也不会在此构建中执行。图像评分器若另行配置，远程地址需 HTTPS，拒绝内嵌凭据与重定向。
- ExifTool/qpdf/Ghostscript/ffmpeg 等是可选系统依赖；没有它们时依据 report/capabilities 报告降级。GPU 外部实现和权重未打包、未安装、未运行，不纳入本次核心功能的已验证范围。部分上游重型组件不可公开再分发或有研究用途限制，未将它们复制进仓库。
- 上游研究说明不是私有检测器的实现，不能声称已核验任何厂商密钥、水印全部消失或输出必然通过第三方 AI 检测。保留来源归因与必要披露。

## 验证

- 隔离 HOME 准备插件/服务；两份 Skill 结构校验与明确 allow_implicit_invocation: true 检查通过。
- 新增真实流程测试：认证、身份和重复启停；文本无外部模型也可清理；拒绝服务端改写；PNG 元数据与像素流；服务离线保留输出；重复清理不重写相同文件；独立文本入口；原始材料摘要与 vendor 模块一致性。
- 完整市场回归、目录锁定、便携包构建和跨平台 CI 的实际结果见本次发布记录。静态规则与模拟回执不证明未来模型每次决策都会正确。
- 本次没有安装任何插件到用户真实 Codex，也没有部署本机服务；只在隔离临时目录运行测试。

静默转发专项复验：Windows 默认标准句柄继承会在新增静默创建选项时丢失输出或等待输入。现对转发型调用显式传递 stdin/stdout/stderr，保持原退出码；10项包装器专项通过，其中9次真实进程链使用合成子程序验证JSON输入输出、stderr、退出23及直接/venv隐藏状态，另验证真实文本工具的Unicode流和错误退出2。不将合成MCP入口子程序等同于实际Adobe/Blender业务验收。该未发布回归与修复记录见市场Issue #27；无新审批点，两份AGENTS的标准流保留规范持续适用。
