# 插件导入检查记录

## 来源与范围

本仓库原创，插件 `plugin-importer` 0.1.0，MIT。只包含一个运行时 Skill `import-plugin`、检查分类参考和报告模板，没有 MCP、hook、可执行脚本或配套服务。

## 实际检查覆盖

已逐项阅读 `plugin.json`、`skills/import-plugin/SKILL.md`、`skills/import-plugin/agents/openai.yaml`、引用的 `references/package-review.md` 和 `assets/import-review.template.md`。Skill 引用均随包分发，无额外隐藏入口或远程运行依赖。用户随后提交的第三方插件不在本次检查范围内，需另做包检查。

## 自动选择

`import-plugin` 的 `agents/openai.yaml` 明确声明 `policy.allow_implicit_invocation: true`。正文允许模型在插件导入/改造任务中自动选用；没有要求所有对话强制调用。没有修改用户全局指令或实际安装配置。

## 人工断点与决定

| ID | 位置/触发条件 | 决定及依据 | 最终处理 |
|---|---|---|---|
| IMPORT-REVIEW-01 | SKILL.md“所有者的导入规则”第 2 项：发现尚未决定的人工审批断点后，等待所有者选择再发布 | 保留。这是所有者本次明确要求的导入规则，无需再次询问相同决定 | 所有导入均先检查包并报告；仅未决项阻止发布，已有适用决定可复用 |
| IMPORT-VISIBILITY-01 | SKILL.md“先检查包”：实际插件包或远程实现不可完整检查时，报告限制，等待是否在该限制下导入的决定 | 保留，作为执行上述包检查规则的可见性处理；不将未检查声称为已检查 | 本插件本身无闭源远端实现，未来导入按实际来源逐项处理 |

需求澄清属于必要输入，不因自动选择而伪造答案。Codex 沙箱、账号授权和外部服务审批始终由所在环境控制，本 Skill 不请求关闭这些机制。

## 验证

已通过官方 skill-creator 结构检查（Windows 使用 Python UTF-8 模式）、包内所有 Markdown 引用及 onboarding 入口检查、自动选择策略读取校验、catalog/manifest 内容校验、可复现打包回归及仓库测试：41 项中 40 项通过，1 项可选原生 Codex 测试默认跳过。

语义试读覆盖：包检查与实际启用 Skill 分开；正常访谈等待不自动当审批，但“访谈完成后获得认可才执行”归入审批；包内断点、外部不可移除机制、检查不可见性均需按适用的所有者决定处理。该检查不等于对未来第三方包完成审查，不宣称模型必然自动选用或用户本机已安装。跨平台结果以本提交对应的 CI 为准。
