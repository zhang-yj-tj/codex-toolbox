# Colab 算力助手 0.1.0 目录校验复核（#52）

基线 `2143721f16079fa49e08dda17617f68a9602d20c` 的 Git 归档含 15 个插件文件。仓库以 `.gitattributes` 固定 LF。采用管理器的路径、NUL 与逐文件 SHA-256 原始字节排序聚合，归档摘要为 `d482f304eb6d1e2347feca69b2ae4afd3374f22ee205e53275543ce25d22b920`。穷举各文件的 LF/CRLF 组合，只有将 `IMPORT_REVIEW.md` 与 `plugin.json` 同时恢复为 CRLF 时，才精确得到已发布目录值 `9766b0a7a2ce5bb5553d4f52aa603ba3ca23387de589eb2c22d87bdf536f3326`。发布当时的工作区及操作顺序无法从 Git 历史直接查证。

核对 manifest、自动调用策略、Skill、MCP、任务入口、授权与本地加密存储、Windows CoWork 控制器核验与登录窗口、文件传输、独占实例创建和清理路径。原包审查中的 COLAB-AUTH-01、COLAB-AUTH-02、COLAB-RUN-01、COLAB-RECOVERY-01 全部保留，未决项为零。此次仅在独立 Git 归档执行 `python -B main.py --json lock-catalog`，复核差异仅一条 SHA-256。包内容与版本、入口、依赖、权限、并发及协作要求不变，沿用包内 `IMPORT_REVIEW.md`，根开发规则和分发模板无需因本次摘要修复增补。

隔离 HOME 与 CODEX_HOME 下运行 `python -B main.py --json validate`，原归档报 `Plugin content mismatch: colab-compute`，修正后通过 22 个插件和 2 个服务。独立 Git checkout 分别设置 `core.autocrlf=true` 和 `false`，15 个文件逐字节等于归档，补丁均能直接应用并通过完整校验。今后可在提交前从已暂存的 Git 树导出干净副本，使用相同校验核对实际分发字节。

插件目录执行 `python -B -m unittest discover -s tests`，36 项中 35 项通过。合成加密往返测试在当前沙箱返回 `DPAPI_UNAVAILABLE`，原归档与修复副本均可用合成输入复现 Windows 错误 2。未在本次校验中授权 Google 账号或创建付费资源。

主流程随后以实际 Windows 用户单独复验 `test_current_user_encrypted_roundtrip`，合成数据往返通过；本次受影响 Colab 套件共 36 项均已通过（35 项隔离检查及 1 项正确用户环境复验），规则模板目录一致性检查另行通过。全库 catalog 校验已恢复为 22 个插件、2 个服务有效。

同次按所有者要求复核了仓库开发规则和全局模板：明确维护授权包含当前工作机安装，区分发现缺口与已授权维护，分别组织维护/规则同步与更新全部，并保留静默、凭据、并发和未知结果保护。以上规则调整不改 Colab 插件载荷和既有人工认证断点。
