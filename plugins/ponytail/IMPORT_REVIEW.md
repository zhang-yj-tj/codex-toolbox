# Ponytail 0.1.0 导入审查

## 来源与范围

- 上游为 [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail/tree/c01848810e995f356b91dfcf5d1d24fa8c5dda67)，固定提交 `c01848810e995f356b91dfcf5d1d24fa8c5dda67`，上游 manifest 版本 `5.4.0`，本市场适配包版本 `0.1.0`。
- 归档 SHA-256 为 `88aa19cd940d831366cd1af8ebdb379b43ca319da7f73150dd473e7df55a52ac`，已与上游完整 Git 递归树逐文件核对 234 个文件，均匹配对象 ID。内容校验用于来源固定，作者身份由现有来源记录说明。
- 所有者明确选择精简版，保留核心开发方法与按需代码审查、审计，排除 Hooks、统计、PR 自动工作流。运行包仅含一个 Skill 及其两份参考资料。保留根 `LICENSE`、`upstream/LICENSE`、三份原始 Skill、`UPSTREAM.json`；原始文件哈希与运行副本映射见 `UPSTREAM.json`。

## 实际检查

| 上游入口 | 已检查的文件及行为 | 最终包处置 |
|---|---|---|
| Codex 插件 | `.agents/plugins/marketplace.json`、`.codex-plugin/plugin.json`、`INSTALL.md`、`package.json`，以及其他宿主的清单、命令与适配入口。上游 Codex 加载 Skill 和 Node 生命周期 Hooks。 | 使用本市场 portable `plugin.json` 和 `skills/`，其余入口不接入。 |
| 七个 Skill | `skills/ponytail`、`ponytail-review`、`ponytail-audit`、`ponytail-debt`、`ponytail-gain`、`ponytail-help`、`ponytail-task-to-pr` 下的 `SKILL.md` 正文及对应命令；确认 review/audit 仅报告。 | 核心改造为单一 Skill，review/audit 作为按需参考，另外四项入口排除。 |
| Hooks 与状态 | `hooks/claude-codex-hooks.json`、`ponytail-runtime.js`、`ponytail-config.js`、`ponytail-mode-tracker.js`、`ponytail-activate.js`、`ponytail-instructions.js`、`ponytail-map.js`、`ponytail-subagent.js`，核对自动注入规则、索引及本地状态。 | 无 Hooks、配置、状态文件和自动上下文注入。 |
| 统计、外部写操作、维护脚本 | Claude `hooks/claude-band.json`、`hooks/band/register.tsx`、`hooks/band/metrics.ts`、会话导入及账本调用，PR Skill 的 `gh` 外发及循环调用，`scripts/cursor-hooks.js`、`scripts/uninstall.js`、`scripts/publish-openclaw-skills.js`。 | 这些入口及依赖均排除。 |

上游审查为静态阅读与对象核对。其它宿主的安装和执行、第三方服务内部实现、统计计算各运行分支及上游基准未实际运行或逐项复算。它们均不属于最终运行包的依赖或调用路径。

## Skill 自动选择

| 实际运行 Skill | 原策略 | 最终策略及正文适配 |
|---|---|---|
| `skills/ponytail/SKILL.md` | 上游正文自动用于编程，生命周期 Hook 负责跨轮注入；无 Codex `agents/openai.yaml`。 | `skills/ponytail/agents/openai.yaml` 明确 `allow_implicit_invocation: true`。默认 full，另有 lite、ultra 和 off，通过当前对话偏好生效。 |
| `skills/ponytail/references/review.md`、`audit.md` | 原来是两个独立 Skill。 | 两份渐进加载的参考资料，由核心 `SKILL.md` 按当前审查需求引用。 |

保留上游三个原始 Skill 字节。它们在 `upstream/`，位于根 `skills/` 运行目录之外，运行时内容及引用均指向改造后的副本。

## 最终包审批断点与逐项决定

上游 PR 文件指 `skills/ponytail-task-to-pr/SKILL.md`，行号来自固定提交。所有者的明确精简范围覆盖整项 PR 工作流的排除。最终包只有核心及按需参考，无可达 PR 外发或循环入口。

| ID | 旧位置与触发 | 决定依据与最终状态 |
|---|---|---|
| PR-ENTRY | PR 文件 7–11 行，用户点名才启动推送与评论流程。 | 用户选择排除 PR 流程，入口连同触发限制删除。 |
| PR-GO | PR 文件 37–40 行，计划包含外发，等待用户同意。 | 同一精简决定。该流程及审批均不接入，已删除。 |
| PR-SCOPE | PR 文件 40–41 行，扩大获批范围前再次询问。 | 同一精简决定，流程内追加授权断点已删除；当前任务的普通授权范围继续适用。 |
| PR-MORE | PR 文件 167–173 行，10 轮后须让用户决定是否继续。 | 同一精简决定，自动评审循环及追加轮数断点已删除。 |

从最终 `plugin.json`、`skills/ponytail/SKILL.md`、`agents/openai.yaml` 和两份引用逐项复核。核心 lite/full/ultra/off 以及两份参考资料均无包内强制等待确认，ultra 中按需处理实质决策仅复用普通业务输入及授权边界。无新增人工审批断点。

## 外部事实和必要输入

| ID | 旧证据与行为 | 最终范围 |
|---|---|---|
| HOOK-TRUST | `INSTALL.md:5,21–30`、`.codex-plugin/plugin.json:13–14`、`hooks/claude-codex-hooks.json:3–39`，原 Codex 安装要求审阅并信任生命周期 Hook。 | 用户选择排除 Hooks，因而本包无相应信任步骤；宿主对其它操作的审批保持有效。 |
| PR-MERGE | PR 文件 16–17、175–179 行，把实际合并留给用户，交付无需等待合并。 | 精简范围排除 PR 工作流及合并操作。 |
| PR-INPUT | PR 文件 24–36、138–140 行，缺少工单或设计意图时询问。 | 上游 PR 工作流排除，普通任务必要输入继续按用户要求处理。 |
| PR-EXTERNAL | PR 文件 19–20、31–34、59–60、91–105、112–119、144–164 行，依赖 Git、登录的 gh、仓库和工单服务。 | 精简范围内无这些运行依赖、登录或外发入口。 |
| MODE | `skills/ponytail/SKILL.md:50–52`、`skills/ponytail-help/SKILL.md:17–19`，lite 给出精简建议，ultra 提出必要性问题。 | 保留轻量与主动质疑复杂性的模式；常规选择自主推进。 |
| DEBT | `skills/ponytail-debt/SKILL.md:41–44`，有明确要求才写清单。 | 排除持久化清单与强制 `shortcut:` 标记。 |
| CLAUDE-OPTIONS | `hooks/ponytail-activate.js:73–165`、`hooks/ponytail-mode-tracker.js:85–111`、`.claude-plugin/plugin.json:9–39`，可选配置面板、历史导入及 Webhook。 | 用户明确选择排除统计与 Hooks。最终包无会话历史读取、用量数据、遥测或 Webhook。 |

上游 `authentication: ON_INSTALL` 是市场元数据，本次纯 Skill 包按同类无账号插件采用市场 `ON_USE` 策略，实际无认证入口、外部业务请求或服务依赖。

## AGENTS.md 同步审查

| 仓库文件 | 结论及依据 | 同步范围 |
|---|---|---|
| 根 `AGENTS.md` | 无需修改，现有纯 Skill 目录、自动调用、导入审批、验证和发布规则完整覆盖。 | 无新增开发规范。 |
| `docs/templates/AGENTS.md` | 需要新增 Ponytail 能力及主动匹配时机。 | Codex 插件用途表加入 `ponytail`，说明编程任务匹配使用、默认 full、其余模式、任务所需验证与按需审查。由同一市场变更完成。 |

本机全局 AGENTS.md 的应用属于独立操作，本次未获得本机修改请求。

## 验证和发布核对

- 最终运行目录内仅一个 `SKILL.md` 与一个 `agents/openai.yaml`，两个 Markdown 参考文件。`plugin.json` 不声明 Hooks、MCP、脚本或 onboarding，`quick_validate.py` 校验 Skill 结构通过。来源记录中的原始材料与改造副本分开。
- 包内审批最终保留 0，待决 0。已删除的上游审批 ID 为 PR-ENTRY、PR-GO、PR-SCOPE、PR-MORE，整项相关工作流排除。Hook 信任、PR 合并边界和必要输入等外部事实见上表。
- 市场目录、原生列表、README 和分发模板已同步；根开发规则最终复核无需变化。`lock-catalog` 和 `validate` 通过，市场共 21 个插件、2 项服务。管理器 plan 实际返回中文展示名、简介、版本及空服务列表；独立临时 HOME 的 `install --prepare-only` 返回 `prepared=true`、`registration.status=not_requested`。这些检查未安装或注册本机插件。
- 最终入口和两份参考经独立二审通过，许可证及四项原始证据摘要匹配固定来源。全仓回归与发布仍由发布流程单独核实，不以上述结构检查替代。实际 Codex Skill 加载及额度节省幅度尚无实测。
