# Watermarks Remover

市场插件 watermarks-remover 0.2.1，来源为 guillaumemeyer/watermarks-remover 的固定 commit 43f0c346102901656e83c06464a71931b5812687（上游 manifest 0.7.0）。配套服务 watermarks-service 0.1.0 的源码随市场分发。四份 Skill 均允许按任务自动选择。

| Skill | 作用 | 依赖 |
|---|---|---|
| remove-ai-marks | 检查并清理不可见字符和文件 AI/C2PA/EXIF/XMP 元数据；按请求改写文本或代码 | Python 3.11+，本机配套服务；部分格式需可选系统工具 |
| clean-user-facing-text | 文本 Unicode 清理、评分与按请求润色 | Python 3.11+；不需要 HTTP 服务 |
| humanizer | 英文自然表达、去空话与模板句，保留事实和声音 | Codex 直接编辑；无需 HTTP 服务或额外 API |
| humanizer-zh | 中文自然表达与文件正文润色，保留事实、限定与文体 | Codex 直接编辑；无需 HTTP 服务或额外 API |

## 安装与调用

以后需要安装时，在现有市场中选择 watermarks-remover，或让管理器执行：

```text
python main.py --json plan watermarks-remover
python main.py --json install watermarks-remover
python main.py --json service start watermarks-service
python main.py --json verify watermarks-remover
```

正常 install 会准备依赖并原生安装指定插件；直接在桌面 UI 安装 Skill 包时，仍需由管理器准备配套服务。这里的命令是说明，本次市场导入没有执行用户级安装。安装后新任务能否加载，以实际客户端为准。

插件根 main.py 是客户端入口，服务根 main.py 是服务入口。管理器启动服务时分配空闲 loopback 端口与每实例凭据；客户端从相同 TOOLBOX_HOME 的 runtime 记录自动发现端口，凭据不打印。自定义 HOME 可用客户端全局 --home 参数。独立服务 main.py 也可双击启动，监听位置会显示在窗口中。

Skill 使用示例：

- “检查并清理这份文档的来源元数据，保留原文件，不改写正文。”
- “清理这些不可见字符，并按我的原意润色这段文本。”
- “只做 Unicode 审计，不修改文件。”

## 已决定的行为

明确要求代码改写时直接在该范围执行，不再重复确认；普通清理不改代码。文本是否改写取决于请求，HTTP 核心清理不再强制依赖外部模型。服务端 strategy 参数会明确拒绝，不能把它当成已执行改写。

唯一保留的包内人工审批类型：激进 Unicode 归一化前说明对多语言、emoji 和排版的影响，取得用户接受。Codex/OS/账号的外部审批仍由对应平台处理。完整逐项决定见 [IMPORT_REVIEW.md](../plugins/watermarks-remover/IMPORT_REVIEW.md)。

## 功能范围

支持程度以实际 report/capabilities 为准。核心源码使用 Python 标准库；ExifTool、qpdf、Ghostscript、ffmpeg 等可选工具没有随包安装。PDF 深层清理等功能可能降级；删除元数据可能使数字签名失效，因此默认生成清理副本。

GPU 后端、外部评分模型及权重不随包分发，未经实际配置不能声称可用；上游 Claude Hook、全局安装器与 watermark 生成功能不启用。改写不能证明人类原创或保证通过厂商检测。此适配版没有新增 MCP 工具列表，能力通过自动选择 Skill 与本机服务使用。

## Humanizer 融合来源与调用

- 英文：blader/humanizer 5.0.0，固定提交 a7d8ee075f06e624024beac0d4485b179a5e16ab。
- 中文：op7418/Humanizer-zh，2026-09-23 修订，固定提交 f4518a8eab97b8bfebc66a89d34320a89bef6930。

两者 MIT 许可证保存在对应 Skill 目录，原始文本证据及摘要在 humanizer-sources.zip、HUMANIZERS.json。原上游独立市场、安装命令和验证脚本不作为运行入口；只加载融合后的四份 Skill。

纯英文润色选择 humanizer，中文选择 humanizer-zh，混合内容按段落语言使用规则，避免两遍重写全文。含改写与清理的组合任务按“Humanizer 改写 → 确定性清理 → 结果复检”执行：原文可先只读检查，不能先执行修改性清理；最终清理读取改写后的工作文件，不能误传原文件。英文和中文规则是按内容选择，不机械地把全文重写两遍。纯字符/元数据清理跳过改写。容器文档先保留结构完成正文编辑，再清理改写后的同格式文件。英文上游允许从模型记忆补充事实的规则已收紧为仅依据原文/用户材料；保护引文、数值、限定、声音、代码及文件结构。已请求改写直接执行，只有 WM-NORMALIZE-01 的激进 Unicode 处理仍需适用确认。风格改善不证明人类原创或 textGrain 已被移除。

0.2.1 仅调整四份 Skill 及运行引用的编排顺序；CLI/HTTP 仍仅执行确定性清理，不自动运行模型，改写由 Codex 的 Skill 流程完成。上游来源、原始归档、清理脚本及 watermarks-service 0.1.0 保持原版本；不新增运行服务、后台 Hook、第三方模型、npx/pip 安装或客户端配置修改。验证重点是来源一致性、四份自动选择策略、相互引用、既有确认条件及清理回归；不把结构检查当作所有模型的改写效果保证。
