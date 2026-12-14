# Grill Me · 需求与方案推敲

将 Matt Pocock 的 `grill-me` 入口与 `grilling` 实际工作流封装为一个 Codex 插件。通过分轮追问澄清需求、拆解决策和挑战假设，直到形成共同理解。

## 使用

安装后开启新的 Codex 本地任务，输入：

```text
$grill-me:grill-me 我想做一个个人资料搜索工具，请帮我梳理需求和方案。
```

Codex 运行时为插件技能添加命名空间，因此实际技能名为 `grill-me:grill-me` 和 `grill-me:grilling`。可以在技能选择器中选择 “Grill Me”，或使用上面的完整调用名。从封装版 `0.1.1` 开始，`grill-me` 允许自动调用；同包的 `grilling` 提供完整工作流。对话会根据当前决策依赖分轮提问，并给出建议答案；工作流完成后先确认理解，再进入实施。

## 自动调用与每个新对话默认使用

`agents/openai.yaml` 中的 `allow_implicit_invocation: true` 让 Codex 可以根据任务匹配选择技能，它不是“每条消息必执行”的系统钩子。

如果希望每个新对话都先加载 Grill Me，将 [conversation-default.AGENTS.md](assets/conversation-default.AGENTS.md) 中的托管区块追加到个人 Codex home 的全局指令文件。默认文件为 `~/.codex/AGENTS.md`；若已有非空 `AGENTS.override.md`，应追加到实际生效的 override 文件中。保留原内容，并在修改前备份。

该区块要求在新对话首次实质回复前读取技能，对话中持续遵循；已经明确的决策不重复提问。用户以后要求直接回答或跳过时，以新要求为准。它属于模型级默认指令，仍受更高优先级和项目指令影响，不等同于运行时强制钩子。

安装插件不会自行改写全局指令。启用后新建对话，必要时重启客户端。该偏好只作用于读取这份全局指令的本地 Codex 配置，不会自动同步到其他设备、账户或普通 ChatGPT 会话。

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
- `0.1.1` 是本工具库封装版本，不表示上游发布了同名版本。
- `grilling` 正文及其 OpenAI UI 配置保持上游内容。
- `grill-me` 入口将上游的 `Skill` 工具调用改为读取同包 `../grilling/SKILL.md`，移除其他宿主使用的 `disable-model-invocation` 字段；从 `0.1.1` 起按工具库所有者要求允许自动调用。
- `upstream/` 保留五份上游原文件；`UPSTREAM.json` 记录来源、校验值和适配说明。

更新时先比较上游固定提交的变更，更新保留文件及来源校验值，检查入口适配仍成立，再提升封装版本并重算市场摘要。不要直接把分支最新内容覆盖到已发布版本。
