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

生成的 `dist/codex-toolbox-0.1.0.zip` 是完整源码便携包，仍需要 Python，包含桌面与 CLI。不是独立 `.exe`。打包器在 `release.py` 使用当前产品版本命名，发布下一产品版本时同步修改名称与 `toolbox.__version__`。

发布流程：创建与产品版本一致的 tag（首版 `v0.1.0`），推送后 Release workflow 校验、测试、打包并上传 ZIP 和 SHA256SUMS。workflow 只在版本 tag 执行时具有 contents:write；CI 为只读。

GitHub 公开仓库不自动等于 OpenAI 公共插件目录上架。自己的 Git 市场用于本项目分发；公共目录需要另外申请并遵守相关审核要求。

本地验证不改用户现有 Codex 配置。测试使用临时 HOME 和隔离服务实例；默认模拟原生 CLI 回执，另可按下述方式运行真实 CLI 测试。目标桌面客户端会话加载仍需单独验收。

可选真实 CLI 测试：设置 `TOOLBOX_CODEX_EXE` 为官方 Codex 可执行文件的绝对路径后运行同一测试命令。该测试会创建临时 CODEX_HOME，真实安装本地市场插件、验证启用状态及配套服务，最后停止服务并清理临时目录。它不证明用户当前桌面会话已经加载工具。
