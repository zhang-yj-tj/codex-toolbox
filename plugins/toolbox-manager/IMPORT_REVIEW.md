# toolbox-manager 0.2.1 最终包审查

本仓库原创，MIT；基于 0.2.0，适配自建 Git 来源。运行入口为 plugin.json → skills/manage-toolbox/SKILL.md → references/operations.md，以及 main.py → toolbox/cli.py → manager.py。复核 catalog.py 的来源解析、manager.py 的准备/原生注册/refresh/回滚路径；gui.py、storage.py、services.py、release.py 沿用既有实现并由隔离回归测试覆盖。没有本插件自带 MCP、hooks 或远端闭源运行依赖。官方 Codex CLI、Git 和 OS 的实现不是本包代码，原生服务加载不由静态审查证明。

manage-toolbox 的 agents/openai.yaml 明确设置 allow_implicit_invocation: true；此前未写策略，默认允许自动选择，本次只显式声明，不改变调用权限。

## 最终完整断点表

| ID | 来源/变化 | 最终位置/证据 | 条件及效果 | 所有者决定与适用范围 | 最终状态 |
|---|---|---|---|---|---|
| MANAGE-MIGRATION-01 | 既有边界保留，增加同名不同来源的自动检测 | skills/manage-toolbox/SKILL.md 的 Discover 第 3 步、末段；toolbox/manager.py 的 _register | 旧市场安装或同名市场来源冲突时返回 pending；只有用户另行请求迁移，才在其他任务中处理客户端迁移。不会停在交互输入，也不自动卸载或切源 | 所有者既有要求直接从既定 Git 市场安装；本次指定部署自建来源，持续限定不改本机安装/配置。因此保留该迁移边界；本次不执行迁移 | 保留；来源冲突回归测试证明 add/upgrade/install 前停止 |

新增包内人工确认断点：无；删除断点：无；最终保留迁移边界 1 类，待决 ID：无。来源 URL/摘要/版本/服务身份校验均自动运行，不增加所有者的总审批。必要业务选择、目录、凭据是输入；Codex 执行审批、Git 写入认证和 OS 权限为外部机制，未被取消。

## 改动与验证

- 可选 catalog.marketplace_source 限定 HTTP(S)/SSH Git URL，不允许内嵌密码等参数；缺省兼容旧 GitHub 来源。
- 准备记录持久化来源；来源单独变化也更新记录，复用相同插件文件。register 无源码 checkout 时使用已记录来源。
- refresh 获取配置来源而非不确定的 origin，返回审阅用不可变快照；同名来源冲突在任何市场变更前自动拒绝。
- 已向所有者报告最终断点：原迁移边界保留，无新增人工审批；Find Skills 保持 0.1.1 与其单一候选选择断点。
- 验证使用隔离 HOME；来源保留、冲突、旧记录兼容、版本漂移、重复操作、恢复和真实服务/MCP 通路由仓库测试检查。原生安装集成默认跳过，本次不安装插件；自建源目录读取另做隔离客户端验证，实际结果见 docs/validation.md。

本次仅发布源文件和市场更新，不改用户本机插件/配置。所有表项都有适用决定；无待决项，可依照既有部署和发布请求继续。
