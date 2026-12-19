# 开发与发布

Python 3.11+；所有正常启动通过根 `main.py`，双击打开桌面管理器。运行时和测试均无 pip 依赖。

1. 阅读 [架构](docs/architecture.md)和[目录格式](docs/catalog-format.md)。
2. 修改功能及相应测试；不要把个人配置、运行状态和日志复制进仓库。
3. 插件/服务有行为变化时提升各自版本，更新 manifest 与 catalog。
4. 执行：

```powershell
python main.py lock-catalog
python main.py validate
python -m unittest discover -s tests -v
python main.py bundle --output dist
```

生成的 `dist/codex-toolbox-0.2.0.zip` 是完整源码便携包，仍需要 Python，包含桌面与 CLI。不是独立 `.exe`。打包器从管理插件 manifest 读取版本命名；提升版本时同步 `toolbox.__version__` 和 catalog。

独立 CI 校验仅保留手动运行，不在 push、PR 或定时事件中自动触发。本机提交前的校验和测试仍按上述命令执行。Git 发布器的新旧登记项目沿用这个默认策略，明确指定的项目例外另行保存；混合用途工作流需确认用途并保留部署、发布及安全语义。

发布流程：创建与产品版本一致的 tag（首版 `v0.1.0`），推送后 Release workflow 校验、测试、打包并上传 ZIP 和 SHA256SUMS。这个版本包发布流程保留；workflow 只在版本 tag 执行时具有 contents:write；独立 CI 为只读。

本工具库通过 Git 发布器同步所有者已确认的长期平台清单，默认包含 Gogs 主源与 GitHub 既有仓库。仅在用户明确指定时临时选择平台子集；首次设置仅保存选定平台和账号。发布前运行本地校验、测试与打包，并分别核对本次所选远端的精确提交。Gogs 仍是唯一安装主源。公开 Git 仓库不自动等于 OpenAI 公共插件目录上架；公共目录需另外申请并遵守相关审核要求。

本地验证不改用户现有 Codex 配置。测试使用临时 HOME 和隔离服务实例；默认模拟原生 CLI 回执，另可按下述方式运行真实 CLI 测试。目标桌面客户端会话加载仍需单独验收。

可选真实 CLI 测试：设置 `TOOLBOX_CODEX_EXE` 为官方 Codex 可执行文件的绝对路径后运行同一测试命令。该测试需要访问 GitHub，创建临时 CODEX_HOME，真实从 GitHub 安装 Grill Me 并验证缓存与启用状态；服务测试夹具仅准备到临时 HOME，启动并健康检查，最后停止服务并清理临时目录。它不证明用户当前桌面会话已经加载工具。不要为了测试把下架示例重新加入公开市场。

## 全局指令模板维护

[docs/templates/AGENTS.md](docs/templates/AGENTS.md) 保存通用的 Codex 全局指令，供用户按需采用。仓库开发遵循根目录的 `AGENTS.md`。实际任务授权以用户已采用的指令和当前要求为准。

新增、重命名、下架插件，或调整插件的使用时机、授权及协作方式时，在同一次维护中审查模板并按需更新。与这些规则无关的修复无需修改模板。测试会核对模板中的 Codex 插件 ID 与 catalog。

实际市场地址、账号、发布平台清单、项目目录和凭据由各插件的私有配置保存。模板随仓库和源码发布包更新。本机采用新版时，先比较已有全局指令和模板，再处理冲突、合并所需变更并保留个人修改。应用新版由用户明确要求，本机个人修改留在本机。
