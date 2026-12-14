# Grill Me · 需求与方案推敲

将 Matt Pocock 的 `grill-me` 入口与 `grilling` 实际工作流封装为一个 Codex 插件。通过分轮追问澄清需求、拆解决策和挑战假设，直到形成共同理解。

## 使用

安装后开启新的 Codex 本地任务，输入：

```text
$grill-me:grill-me 我想做一个个人资料搜索工具，请帮我梳理需求和方案。
```

Codex 运行时为插件技能添加命名空间，因此实际技能名为 `grill-me:grill-me` 和 `grill-me:grilling`。可以在技能选择器中选择 “Grill Me”，或使用上面的完整调用名。`grill-me` 保留显式调用策略；同包的 `grilling` 提供完整工作流。对话会根据当前决策依赖分轮提问，并给出建议答案；工作流完成后先确认理解，再进入实施。

这是纯 Skill 插件，无 MCP 服务、后台进程、网络凭据或额外服务依赖。通过本工具库管理器安装时，管理器本身仍需要 Python。

## 通过工具库安装

先刷新工具库到包含此插件的版本，再运行：

```powershell
python main.py --json plan grill-me
python main.py --json install grill-me --register-codex
python main.py --json verify grill-me
```

或者在已有 `toolbox-manager` 的 Codex 本地任务中说：“刷新我的工具库，安装 grill-me。” 管理器将插件注册到 `codex-toolbox-managed`；安装后新建任务。

无额外服务时 `services_healthy=true` 表示没有需要启动的依赖，不代表模型的访谈效果已获得验证。原生插件安装、技能发现与实际对话表现是不同验收层次。

## 来源与适配

- 上游：[mattpocock/skills](https://github.com/mattpocock/skills)
- 固定提交：`dc4eb4d7e5e8c7a6720fb10d7823984ad11b49bf`
- 许可：MIT，原作者版权声明见 [LICENSE](LICENSE)。
- `0.1.0` 是本工具库封装版本，不表示上游发布了同名版本。
- `grilling` 正文及两份 OpenAI UI 配置保持上游内容。
- `grill-me` 入口将上游的 `Skill` 工具调用改为读取同包 `../grilling/SKILL.md`；显式调用策略由 `agents/openai.yaml` 保留，移除其他宿主使用的 `disable-model-invocation` 字段。
- `upstream/` 保留五份上游原文件；`UPSTREAM.json` 记录来源、校验值和适配说明。

更新时先比较上游固定提交的变更，更新保留文件及来源校验值，检查入口适配仍成立，再提升封装版本并重算市场摘要。不要直接把分支最新内容覆盖到已发布版本。
