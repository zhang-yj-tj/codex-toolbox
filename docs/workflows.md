# 完整操作流程

## 首次接入

1. 将 `zhang-yj-tj/codex-toolbox` 作为市场来源添加到 Codex；仅安装 `toolbox-manager`。
2. 新建可执行本地命令的 Codex 任务，调用 `manage-toolbox`。普通网页会话或云执行环境不等同于 Windows 本机。
3. 管理 Skill 定位已有 checkout/ZIP 目录，或在授权工作区克隆仓库。`--repo` 必须指向包含 `catalog/catalog.json` 的根目录。
4. `doctor` 返回 Python、Git、Codex CLI 与 HOME。检查失败不能通过假定环境就绪跳过。
5. `validate` 核验插件和随仓库分发服务的内容摘要；`list` 按用户目标搜索。

只有市场配置、未安装管理插件时，模型不一定有主动读取整个市场或部署服务的流程。首次安装管理插件是必要的自举步骤。

## 按需安装

1. `plan PLUGIN` 检查 ID、平台、依赖和安装状态。
2. 锁定 HOME，恢复任何遗留 journal，读取当前状态。
3. 验证源码目录/下载包；HTTPS ZIP 先验证压缩包摘要，再验证解压后目录摘要。提取拒绝路径越界、链接、Windows 保留名与大小超限。
4. 把服务和插件备份写入 `packages/` 的版本目录；保留发布原包，不改写 MCP 文件。
5. 写历史回退记录，原子切换 state 指针；不创建任何本地市场。
6. 默认调用官方 CLI 从 配置的 Git 市场安装。先检查同名旧市场安装，再添加 配置的 Git 来源、确认 Git 来源、刷新 `codex-toolbox`、比对已审阅插件/依赖、安装 `PLUGIN@codex-toolbox`，最后核对实际缓存摘要和 enabled/version。`--prepare-only` 跳过此步。
7. 启动依赖服务；验证包内容和健康状态；在新 Codex 任务中调用实际 MCP 工具确认客户端加载。

安装操作返回的 `prepared=true` 只表示本项目包准备成功。`registration.status=registered` 仅表示 CLI 确认安装启用；最终工具是否在当前任务可调用需另行核验。CLI 的成功回执不等同于外部服务授权。

## 当前市场安装示例

当前市场提供 `toolbox-manager`、`plugin-importer`、`find-skills` 和 `grill-me`。以下以安装 Grill Me 为例：

```powershell
python main.py --json plan grill-me
python main.py --json install grill-me
python main.py --json verify grill-me
```

Grill Me 是纯 Skill，没有配套服务。原生注册成功后，新建 Codex 任务并使用 `$grill-me:grill-me`。读取实际技能列表和进行真实对话仍属于目标客户端验收。

`local-echo` 与 `echo-service` 已从两个公开目录中移除。源码仅供仓库集成测试；测试程序将 `tests/fixtures/echo-catalog.json` 加入临时测试目录，以继续验证 MCP、服务启停、更新和回滚。不会修改发布目录，也不提供面向用户的安装入口。

## 配置

- 当前 Grill Me 示例无外部账户或服务配置；以后新增服务时按其清单收集必要输入。
- 新业务插件需要路径、账号、密钥时，应在清单/文档说明必要输入，由管理 Skill 收集，并通过对应业务服务的配置接口保存。
- v1 没有通用 `configure` 命令或凭据存储服务，不声称任意第三方 MCP 都能自动配置。
- 同一安装一直使用同一个 HOME；配置与数据放在版本目录之外。Codex 插件缓存内文件不可作为持久配置。
- 管理器不再替换 MCP 的 Python 命令或自动注入 TOOLBOX_HOME。使用自定义 HOME、解释器或业务凭据时，按插件明确支持的设置方式配置；缺少支持时报告未完成。

## 更新

1. 用户要求更新特定插件后，运行 `refresh --ref main`。Git checkout 只 fetch，不执行 pull/reset，不触碰用户未提交文件。
2. 把指定 commit 解出到 `HOME/sources/COMMIT`，校验目录。返回 snapshot 路径；这一步不执行新源码或修改安装版本。
3. 检查变更和兼容性。用新快照作为 `--repo` 运行 `plan`，再 `update PLUGIN`。只安装指定插件；市场刷新不等于更新全部已安装插件。快照与 配置的 Git 发布内容不匹配时返回 pending，需重新刷新、审阅。
4. 更新依赖的服务内容时，暂停运行的已验证实例，切换后重启。原来未运行的服务不会仅因更新自动启动。
5. 校验健康状态，并开启新 Codex 会话验证工具。管理插件更新也要新会话；旧会话不会自动切换正在运行的 Python 代码。

ZIP 分发包没有 `.git`，因此不运行 `refresh`；下载并校验新版 ZIP 后把新目录作为 `--repo` 即可。

当前共享服务必须保持与其他已安装插件固定摘要兼容。不兼容会停止安装；跨插件协调升级尚未实现。数据格式升级也不自动执行，必须先单独设计迁移及备份。

## 回滚

`rollback PLUGIN` 读取该插件上一次版本记录，验证保留的旧文件并检查共享依赖，停止相关运行实例，恢复本地文件/服务版本指针后重启。只安装过一次时会拒绝回滚。结果明确标记 `native_plugin_rolled_back=false`。

这不会回滚 Codex 已安装的插件。当前原生安装使用 配置的 Git main，不能用本地保留文件伪装成历史原生版本。`rollback --register-codex` 在改动前拒绝；随后 register 也会拒绝与 配置的 Git 当前版本不匹配的旧包。需要完整原生回滚时应单独设计发布版本选择机制。服务重启失败返回列表，数据不删除，数据库迁移不会被反向执行。

## 旧安装兼容

新版不会自动删除旧 `codex-toolbox-managed` 市场、卸载旧插件或重写 Codex 配置。检测到目标插件仍从旧市场安装时，返回 pending 和迁移提示，防止同名插件双重加载。清理/迁移需要单独授权；本次升级管理器不隐含迁移现有插件。

## 失败与重试

| 情况 | 行为与下一步 |
|---|---|
| 下载失败/校验失败 | 停止，不切换当前版本；检查来源后重试 |
| 同时重复安装/启动 | 文件锁串行执行；相同内容和已运行实例复用 |
| Codex CLI 缺失/认证失败 | 保留 prepared，返回 pending；解决 CLI 或在桌面 UI 安装 |
| 旧本地市场同名安装 | 返回 pending；单独授权迁移，不自动卸载或重复安装 |
| 配置的 Git 版本与已审阅快照不同 | 原生安装前停止；重新 refresh、审阅和更新 |
| 新服务启动失败 | 尽力恢复旧指针并重启旧版本，必须检查最终状态 |
| journal 遗留 | status 提示；下一次变更先恢复旧指针 |
| 磁盘满/权限不足 | 返回错误；若恢复也失败，保留 journal 供恢复 |
| 服务身份不符 | 不发关闭请求，不按 PID 杀进程 |
| 包目录被修改 | 拒绝运行/覆盖；先保留现场检查，不能绕过摘要 |

退出码：0 成功；1 错误；3 部分完成或验证未通过。模型应读取完整 JSON，尤其检查 registration、services_healthy、restart_failures。

## 维护者发布

新增或修改内容 → 按版本号更新清单和 manifest → `lock-catalog` → 校验/测试 → 提交 → CI → 版本 tag → Release ZIP 和 SHA256SUMS。

首次交付的 Actions 配置在仓库中。是否成功执行，以 Actions 实际状态为准；设置 workflow 不代表已经发布版本包。
