# 架构与职责

## 目标与验收

个人工具库使用 GitHub 管理内容及版本，Codex 提供对话入口和插件加载，管理 Skill 编排流程，确定性安装器处理副作用，配套服务承担实际业务。

第一版目标：Windows 上可双击启动；无需第三方 Python 包；可查询目录、计划安装、校验内容、重复安装、启动/停止服务、实际调用 MCP、按版本更新和回滚；任何失败都能区分准备、运行、注册与加载状态。

## 组件关系

```mermaid
flowchart TD
    U[用户自然语言需求] --> C[Codex 本地会话]
    C --> S[manage-toolbox Skill]
    S --> M[main.py JSON CLI]
    M --> CAT[项目 catalog: 依赖和校验值]
    M --> A[不可变包目录和安装记录]
    M --> N[官方 Codex CLI]
    N --> LM[生成的本地版本市场]
    LM --> P[Codex 安装插件副本]
    P --> MCP[MCP stdio 适配器]
    MCP --> SV[用户级配套服务]
    M --> SV
```

## 两种清单与两个市场

| 文件/市场 | 谁读取 | 作用 |
|---|---|---|
| 仓库 `.agents/plugins/marketplace.json` | Codex | 发现并首次安装管理插件 |
| `catalog/catalog.json` | 本项目管理器 | 固定插件版本、服务依赖、平台和内容摘要 |
| HOME 下生成的市场清单 | Codex | 安装已经校验、注入本机 Python/HOME 的功能插件 |

源市场名为 `codex-toolbox`，生成的本地市场名为 `codex-toolbox-managed`。功能插件只从后者安装，避免源仓库直接安装的插件跳过服务准备。管理器 bootstrap 来自源市场；如要升级管理器本身，可重新安装源市场管理插件并开启新任务。当前不自动迁移或删除另一个市场的同名插件。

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
| `release.py` | 维护内容锁和可复现源码分发包 |

不引入 Web 后端、数据库或常驻安装代理。以后有多设备管理需求再增加网络管理层。

## 安装目录

```text
HOME/
├── operation.lock              操作系统文件锁，进程退出自动释放
├── state.json                  当前已准备版本和最近原生注册记录
├── transaction.json            版本指针提交日志，仅提交过程中存在
├── marketplace/
│   ├── .agents/plugins/marketplace.json
│   └── plugins/ID/VERSION-DIGEST/  已配置插件，不修改 Codex 缓存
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

市场目录与 state 两个指针文件之间通过 journal 恢复到之前的状态。进程在 journal 存在时中断，下一次变更操作会恢复；只读 status 会提示待恢复。该机制不是分布式事务：正在运行的服务和 Codex 自己的安装状态仍需重新核验，不能宣称宕机后所有外部副作用自动回滚。

服务升级先停止已验证实例，再切换和重启。失败时尽力恢复旧指针并重启旧版本，失败项必须报告。原生 Codex 注册在本地版本提交之后执行；注册失败保留已准备状态供重试，不撤销已有用户数据。

## 信任与未来扩展

来源仓库和服务代码仍需要用户信任。固定内容摘要检测意外变化，无法抵抗来源仓库和清单同时被恶意改写。不要将市场说明当作无限权限授权。

v1 只实现 `python-http` 服务契约。容器、Windows Services、独立可执行程序和数据库迁移应各自增加明确的 runner、生命周期和测试，不能直接把任意 shell 命令当作万能安装配方。

参考：[OpenAI 插件打包](https://developers.openai.com/plugins/build/plugins)、[Codex 插件 CLI](https://learn.chatgpt.com/docs/developer-commands)、[MCP 生命周期](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)。
