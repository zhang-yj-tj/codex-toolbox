# 架构与职责

## 目标与验收

个人工具库使用 Git 仓库管理内容及版本，Codex 提供对话入口和插件加载，管理 Skill 编排流程，确定性安装器处理副作用，配套服务承担实际业务。

v0.2 目标：Windows 上可双击启动；无需第三方 Python 包；管理器直接从 配置的 Git 原生市场安装与更新插件，负责服务准备和启停；任何失败都能区分准备、运行、注册与加载状态。本地文件/服务可回滚，原生插件历史回滚不在本版实现。

## 组件关系

```mermaid
flowchart TD
    U[用户自然语言需求] --> C[Codex 本地会话]
    C --> S[manage-toolbox Skill]
    S --> M[main.py JSON CLI]
    M --> CAT[项目 catalog: 依赖和校验值]
    M --> A[不可变包目录和安装记录]
    M --> N[官方 Codex CLI]
    N --> GH[codex-toolbox Git 市场]
    GH --> P[Codex 安装插件副本]
    P --> MCP[MCP stdio 适配器]
    MCP --> SV[用户级配套服务]
    M --> SV
```

## 两种清单与一个市场

| 文件/市场 | 谁读取 | 作用 |
|---|---|---|
| 仓库 `.agents/plugins/marketplace.json` | Codex | 发现并安装管理器及业务插件 |
| `catalog/catalog.json` | 本项目管理器 | 固定插件版本、服务依赖、平台和内容摘要 |

安装来源由 `catalog/catalog.json.marketplace_source` 配置，当前主源为自建 Gogs，ref 为 `main`，市场名为 `codex-toolbox`；旧目录缺省时也使用当前个人账号 Gogs 地址。准备记录保留来源，注册验证同一 URL，refresh 从配置来源获取快照；不会改用户现有的客户端来源注册。管理器通过官方 CLI 添加/刷新该市场、检查发布内容，再安装 `PLUGIN@codex-toolbox`。不创建本地市场，不修改插件包。插件实际缓存、登记和启用由 Codex 管理。

HOME 的 `packages/plugins` 仅保存已校验备份。旧版 `codex-toolbox-managed` 的记录与目录保持可读取；检测到同名旧安装时返回 pending，迁移和卸载必须单独授权。更新管理器本身后需要新会话。

## 发布平台与安装来源

Git 发布器 0.2.5 持久保存所有者首次确认的平台实例及账号引用。凭据仍由 DPAPI 独立保管。默认发布长期清单的所有平台；明确单次选择使用子集。登录、切换默认账号和失效都不会自动增删此清单。普通已登记项目缺绑定时需选定实际目标并遵守首次建仓预览；市场发布支持 Gogs 与 GitHub 既有同源 main，以及明确绑定的其他既有仓库。安装端继续只使用既定 Gogs catalog 主源。

## 安装器架构

运行代码位于 `plugins/toolbox-manager/toolbox/`，管理插件自身打包这些模块，避免安装后依赖仓库外部 Python 包。根 `main.py` 转入插件入口；插件内的 `main.py` 也可独立运行。

| 模块 | 职责 |
|---|---|
| `catalog.py` | 清单校验、平台校验、服务依赖拓扑排序 |
| `storage.py` | 路径边界、SHA-256、受限 ZIP 提取、原子写入、跨进程锁 |
| `manager.py` | 包准备、版本指针、历史记录、原生注册、更新和回滚 |
| `services.py` | 用户级进程启动、身份探测、认证关闭与退出等待 |
| `cli.py` | JSON 接口、错误与部分完成状态 |
| `gui.py` | Tk 桌面入口，后台工作线程和按钮防重复点击 |
| `agents.py` | 全局 AGENTS.md 模板状态、差异、合并应用、备份及写前摘要复核 |
| `release.py` | 维护内容锁和可复现源码分发包 |

不引入 Web 后端、数据库或常驻安装代理。以后有多设备管理需求再增加网络管理层。

管理器 0.3.3 提供三个独立管理入口：Codex 插件、反重力插件和 AGENTS.md。反重力入口保持原有已安装并启用 bridge 及实际缓存核对条件；其余两个页始终可用。AGENTS.md 的分发来源是选定仓库或已审阅快照的 `docs/templates/AGENTS.md`，本机目标是 `CODEX_HOME/AGENTS.md`（缺省 `~/.codex/AGENTS.md`），仓库根开发指令与管理器 HOME 各自独立。CLI 的 `agents status`、`agents diff` 及图形页读取状态不产生文件，只有明确选择合并内容或整份模板并按摘要应用时写入本机。变更锁及原字节备份保存在 CODEX_HOME 下的 `.toolbox-agents`；写入前检查路径、UTF-8 及预览摘要，更新后读回。普通安装、更新、刷新及启动不触发模板应用。

超星 0.3.1 的账号状态由同一个 chaoxing-browser 服务管理，两角色 MCP 共用登录与无头后台模式，操作权限及计划仍按角色约束。保留现有 shared 配置；仅首次从旧角色会话迁入统一账号时不采用旧账号。模式切换使用同阶段持久配置、私有会话检查点及请求回执，后台停止后只恢复当前账号，不重放提交。手动退出/换号、幂等恢复、历史保留及验收设计见 [共享账号与后台设计](chaoxing-shared-account.md)。

## 安装目录

```text
HOME/
├── operation.lock              操作系统文件锁，进程退出自动释放
├── state.json                  当前已准备版本和最近原生注册记录
├── transaction.json            版本指针提交日志，仅提交过程中存在
├── packages/plugins/ID/VERSION-DIGEST/  已校验备份，不是安装来源
├── packages/services/ID/VERSION-DIGEST/
├── history/PLUGIN/RECEIPT.json  旧插件/服务版本指针
├── data/SERVICE/               持久数据，不参加版本目录切换
├── config/                    预留给实际业务服务的用户配置位置
├── run/SERVICE/runtime.json    本实例端口、随机凭据与身份
├── logs/SERVICE.log
├── sources/COMMIT/             Git 只读内容快照（没有 .git）
└── staging/                    临时提取目录
```

`config/` 是业务扩展约定；示例服务没有用户配置，因此不会创建无用途配置文件。运行凭据保存在用户应用数据目录，不提交仓库，不输出到 JSON 状态。

## 事务、幂等与恢复

每个变更操作持有跨进程文件锁。文件写入使用同目录临时文件和 `os.replace`。包目录不可原地更新：先校验来源，再准备新目录，最后切换版本指针。重复操作复用已经验证的包；运行服务按实例身份复用。

state 提交保留 journal 以兼容旧版中断恢复；下一次变更操作恢复旧 state，只读 status 提示待恢复。恢复过程不会重新生成旧市场。该机制不是分布式事务：正在运行的服务和 Codex 自己的安装状态仍需重新核验，不能宣称宕机后所有外部副作用自动回滚。

服务升级先停止已验证实例，再切换和重启。失败时尽力恢复旧指针并重启旧版本，失败项必须报告。原生 Codex 注册在本地版本提交之后执行；注册失败保留已准备状态供重试，不撤销已有用户数据。

原生安装前核对 配置的 Git 市场的插件版本、目录摘要和服务依赖是否匹配本地审阅内容；安装后再次检查缓存摘要及 enabled/version 回执。不匹配时返回 pending，不把准备成功当成插件安装成功。配置的 Git main 的安装机制不提供本项目旧版的本地包回滚能力，因此原生历史回滚参数在任何切换前被拒绝。

管理器 0.2.4 在完成发布内容核对后读取原生安装身份、来源、启用状态和版本，校验实际缓存完整摘要；完全匹配时跳过 plugin add 并同步登记，避免同版本缓存重备份。已注册的正确来源市场也不重复 add。单次安装失败/超时只读核验结果，不盲目重试或清除缓存；只有完整结果匹配才返回已核验状态。市场源码目录不能作为安装缓存证据，服务和会话加载仍分别验证。

配套服务路径与解释器按插件公开支持的配置机制处理；本版没有通用 MCP 配置注入器。服务未就绪、缺少解释器或自定义 HOME 未配置时应明确报告，不能悄悄修改 Codex 缓存。

## 信任与未来扩展

来源仓库和服务代码仍需要用户信任。固定内容摘要检测意外变化，无法抵抗来源仓库和清单同时被恶意改写。不要将市场说明当作无限权限授权。

v1 只实现 `python-http` 服务契约。容器、Windows Services、独立可执行程序和数据库迁移应各自增加明确的 runner、生命周期和测试，不能直接把任意 shell 命令当作万能安装配方。

参考：[OpenAI 插件打包](https://developers.openai.com/plugins/build/plugins)、[Codex 插件 CLI](https://learn.chatgpt.com/docs/developer-commands)、[MCP 生命周期](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)。

管理器 0.2.5 将查询限定到目标和旧市场，避免无关远端目录阻塞。原生 marketplace upgrade 会刷新已安装缓存，因此定向安装改为核对 CLI 确认的既有 Git 来源、main、干净工作区与原生元数据，只 fetch/快进市场源码并更新 revision，再使用官方 plugin add 安装目标。保留元数据其他字段，不重置分歧或覆盖本地修改，不更换市场，不触碰其他插件缓存。发布内容核对、完整缓存复用和实际客户端加载的分离规则不变。
