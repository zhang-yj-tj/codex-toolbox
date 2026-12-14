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
