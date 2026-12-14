# Codex Toolbox · 我的个人工具库

把个人常用的 **Skill、MCP 插件和配套服务**放在一个公开 GitHub 仓库，通过 Codex 对话按需发现、安装、配置、验证、更新和回滚。

**v0.1 可运行基础版，Windows 本机优先。** Python 3.11+，运行时只使用标准库。提供双击启动的桌面管理器、供模型调用的 JSON CLI、管理 Skill 和一套真实运行的 MCP + 独立服务示例。当前支持用户级 Python HTTP 服务；Docker、系统服务和数据库迁移尚未实现。

## 想获得的使用体验

首次添加市场并安装管理插件后，在 Codex 本地任务中说：

> 查询我的工具库，安装本地服务连通测试插件，把依赖服务启动并验证。

管理 Skill 会读取目录、检查环境和依赖，调用安装器准备固定版本，注册插件、启动服务并报告结果。安装器明确区分：文件已准备、服务健康、Codex 已注册、当前会话实际加载。注册成功后通常需要新建 Codex 任务。

## 第一次使用

### 方式一：先用桌面管理器

1. 下载仓库 ZIP 或克隆仓库。解压后保留完整目录。
2. 安装 Python 3.11+（Windows 安装时保留 Tk/Tcl 和 `.py` 文件关联）。
3. **双击项目根目录的 `main.py`**，直接打开管理界面。
4. 点击“查询目录”，选择 `local-echo`，点击“安装 / 更新”准备插件和服务。
5. 点击“启动服务”，再点击“验证”。
6. 如果官方 Codex CLI 已安装且可用，勾选“同时注册到 Codex”后安装。没有 CLI 时，在 Codex 桌面应用添加管理器生成的本地市场目录 `HOME/marketplace`，手动安装该插件。

默认 HOME：Windows 为 `%LOCALAPPDATA%\CodexToolbox`；Linux/macOS 为 `~/.local/share/codex-toolbox`。可在界面选择，或设置 `TOOLBOX_HOME`。自定义 HOME 安装时会写入该插件的 MCP 环境配置，不要求全局修改系统环境。

如果系统没有 `.py` 文件关联，Windows 可右键 `main.py` → 打开方式 → Python。缺少 Tk 时安装官方 Python 的 Tcl/Tk 组件；Linux 桌面可能还需发行版的 `python3-tk` 包。

### 方式二：直接接入 Codex

在 Codex 的“添加插件市场”中填仓库地址：

```text
zhang-yj-tj/codex-toolbox
```

Git ref 填 `main`，Sparse paths 留空（管理器还要读取 catalog 和 services）。先安装 `toolbox-manager`，新建本地任务后说：

> 使用 manage-toolbox，查询这个工具库，并安装 local-echo 和配套服务。先检测环境，完成后报告实际验证结果。

也可用官方 CLI 添加并安装管理插件：

```powershell
codex plugin marketplace add zhang-yj-tj/codex-toolbox --ref main
codex plugin add toolbox-manager@codex-toolbox
```

管理 Skill 首次使用会定位现有源码目录，必要时在工作区克隆仓库。`TOOLBOX_REPO` 可指定已有目录。后续功能插件由管理器生成的 **`codex-toolbox-managed`** 本地市场注册，确保安装的是已经校验和配置过的版本；不要同时从两个市场安装同名功能插件。

## 命令行接口

普通用户直接双击 `main.py`。以下命令供 Codex、自动化和开发调试使用。全局参数放在子命令前；不指定 `--home` 时使用上述用户数据目录。

```powershell
python main.py --json doctor
python main.py --json list
python main.py --json plan local-echo
python main.py --json install local-echo --register-codex
python main.py --json service start echo-service
python main.py --json verify local-echo
python main.py --json status
python main.py --json service stop echo-service
```

缺少 CLI 或认证失败会返回 `registration.status=pending`，保留已准备的文件。解决原因后运行 `register local-echo` 重试，不必重复部署服务。原生 Codex `.exe` 和可识别的官方 npm + Node 安装均可调用；不执行未知 `.cmd`/`.bat` 包装脚本。

## 项目结构

```text
.agents/plugins/marketplace.json    Codex 原生市场目录
catalog/catalog.json               本项目的插件与配套服务依赖清单
schemas/catalog.schema.json        编辑器可用的目录格式规范
plugins/toolbox-manager/           管理 Skill、桌面界面、JSON 安装器
plugins/local-echo/                示例 Skill + MCP stdio 适配器
plugins/grill-me/                  Matt Pocock 的需求追问与方案推敲 Skill
services/echo-service/             独立本地服务，可随项目分发
docs/                             架构、流程、目录格式、测试与发布说明
tests/                            安装、更新、回滚、并发和协议测试
.github/workflows/                 Windows/Linux 检查与版本包发布
main.py                           统一启动入口
```

## 更新和回滚

首个业务插件：[Grill Me](plugins/grill-me/README.md)。同包包含 `grill-me` 和 `grilling`，不需要额外服务。`0.1.1` 允许自动调用，也可用 `$grill-me:grill-me` 手动调用。希望每个新对话先加载时，按插件说明追加个人全局指令；单独的自动调用声明不保证每个对话必选中。

```powershell
python main.py --json refresh --ref main
```

`refresh` 只获取并校验不可变源码快照，不覆盖你的源码、已安装版本或数据。读取返回的 `snapshot_repo`，检查变更，然后：

```powershell
python main.py --repo "返回的快照目录" --json plan local-echo
python main.py --repo "返回的快照目录" --json update local-echo --register-codex
python main.py --json verify local-echo
python main.py --json rollback local-echo --register-codex
```

始终使用相同 HOME。ZIP 用户下载新版 ZIP，选择新版源码目录后更新。旧代码保留，用户数据不随版本切换。详情见[完整操作流程](docs/workflows.md)。

## 文档与验证

- [架构与职责](docs/architecture.md)
- [从首次接入到更新、失败恢复的完整流程](docs/workflows.md)
- [目录格式、服务契约与新增插件](docs/catalog-format.md)
- [开发与发布](CONTRIBUTING.md)
- [测试范围和已知限制](docs/validation.md)
- [安全边界](SECURITY.md)

开发检查：

```powershell
python main.py lock-catalog
python main.py validate
python -m unittest discover -s tests -v
python main.py bundle --output dist
```

SHA-256 用于校验固定内容，不能替代发布者身份验证或代码审核。项目不会要求关闭 Codex 沙箱，不内置任何账号或外部服务凭据。

## 当前边界

- 已收录管理插件、本地连通测试示例和 Grill Me；其他业务插件可按规范逐步加入。
- 原生 Codex 注册通过官方 CLI；本项目不直接修改 Codex 的配置文件或插件缓存。
- 已使用官方 Codex CLI 0.177.4，在隔离配置目录验证原生本地市场安装、插件启用及配套服务；用户当前桌面会话的工具加载仍需安装后新建任务验收。
- 支持用户级、按需启动的服务；不安装为 Windows 系统服务，不自动开机启动。
- 暂无自动卸载、数据清理、数据库迁移、跨插件协调升级和安装器自举替换。

MIT License。
