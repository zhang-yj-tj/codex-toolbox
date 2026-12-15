# 工具与安装验收

Windows、Python3.11+、Git for Windows。运行时只用 Python 标准库。无 gh、OpenAI GitHub 插件、浏览器自动化服务、pip/npm 或常驻进程依赖。可选 gh 仅从其已登录账号读取令牌到内存，经平台验证后保存本插件加密库。

双击插件根 main.py 进入原生账号管理窗口；安装引导执行同一 main.py setup。平台支持 GitHub.com、GitHub Enterprise、HTTPS 根地址的 Gogs/Gitea。当前不支持 SSH 私钥认证、子路径部署或任意 Git 托管商的未知 API；不能把一个 Git URL 假当所有厂商 API 均兼容。

正常路径：health → accounts(probe=true) → 必要时 login → 首次 enroll_project → 必要时 create_database_example → prepare_publish → 展示预览/用户首次批准 → publish_project。后续代码修复且检查通过：sync_project。platforms 可选 provider（github/gogs/gitea）或已绑定完整 origin，仅按用户本次明确范围传；省略则全部。

MCP 尚未加载时，复用实际安装目录 ENTRY 的同一 CLI；保存不含秘密的请求文件：

```json
{"name":"sync_project","arguments":{"project":"D:/example/project"}}
```

调用 `python -B ENTRY --request REQUEST.json`。登录令牌不进入该文件。自定义 `--home` 必须在源码目录之外；验收使用临时 home，不能使用真实 Codex 安装来替代隔离测试。普通用户直接双击主入口即可，不要求先打开终端登录。

私有状态默认在当前用户 LOCALAPPDATA/CodexToolbox/git-publisher：accounts.dpapi 共用多账号，projects.json 保存项目登记，plans 保存回执，exports 保存不可变脱敏副本，history 保存独立 Git 历史。更新不清理任何旧回执或凭据。DPAPI 不可用保留旧文件，不能改成明文或反复覆盖密码。认证过期不会自动注销。

第一次发布只从扫描通过的当前源码建立提交；后续提交以独立历史为父级。原 .git 不导入，不能把旧密码、作者邮箱和数据库随历史推上去。远端有外部提交即拒绝覆盖；Git 的非强制 ref 更新和 owner/name 唯一键用于重复/响应丢失处理。多个平台无法跨服务原子提交，必须逐一报告。

数据库示例格式：

```json
{
  "database_examples": [{
    "database": "data/app.db",
    "engine": "sqlite",
    "schema": "examples/demo/schema.sql",
    "seed": "examples/demo/seed.sql",
    "entrypoint": "examples/demo/main.py",
    "readme": "examples/demo/README.md"
  }]
}
```

SQLite 示例需每张表有新生成记录，禁用真实账号凭据。外键/约束不适用时停下修复样例；不运行数据库内触发器或读取原记录。当前只校验 SQLite：其他引擎和原始数据格式应由后续适配覆盖，不能简单换 engine 字段。二进制、压缩包、超过2MiB的单文件或48MiB源码总量、超过20000个文件等明确阻止；没有上传豁免开关。

原站与镜像：主 README 在所有平台展示统一的原站链接及“在非 GitHub 平台查看时，此为镜像站”条件说明，使源码提交保持相同。非 GitHub create/可用 edit API 另外写简介；旧 Gogs 无通用简介编辑 API 时回执注明 readme-api-edit-unavailable。没有 GitHub 登录的自建 Git 项目仍须提供真实 github_source；不造假链接。

只验证 API 身份不证明有建仓/写入/工作流权限。实际 token 权限应按平台文档设置，不关闭 TLS 或认证：

- [GitHub 令牌认证](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens)
- [GitHub 建仓 API](https://docs.github.com/en/rest/repos/repos#create-a-repository-for-the-authenticated-user)
- [Gogs API 认证](https://github.com/gogs/docs-api#authentication)与[仓库 API](https://github.com/gogs/docs-api/blob/master/Repositories/README.md)
- [Git 配置作用域](https://git-scm.com/docs/git-config)

真实平台验收应由用户选择可恢复测试项目并明确批准第一次目标。市场导入本身不安装插件、不登录、不新建真实测试仓库。成功验收须区分 MCP已发现、身份已验证、首次仓库已确认、每个平台ref已读回、示例可运行和实际应用可运行。
