# 工具与安装验收

新登记项目默认公开；enroll_project省略private或传false时，各平台创建体private=false。只有用户明确要求私有时传true；首次预览展示实际可见性并沿用原建仓确认，后续同步复用登记值。没有将私有仓库改为公开的自动操作，也不因默认值变更重写既有项目登记。

Windows、Python3.11+、Git for Windows。运行时只用 Python 标准库。无 gh、OpenAI GitHub 插件、浏览器自动化服务、pip/npm 或常驻进程依赖。可选 gh 仅从其已登录账号读取令牌到内存，经平台验证后保存本插件加密库。

双击插件根 main.py 进入原生账号管理窗口；自动安装引导实际调用本包 `login` 的核验后台宿主，已有有效账号直接复用。显式新增账号使用 `login(add_account=true)`，验证和原子加密写入成功后可继续添加或完成。后续授权业务缺少账号或认证被明确拒绝时发起登录兜底，保留原身份和已有业务回执；固定市场的共享密码使用导入器本机登录入口。平台支持 GitHub.com、GitHub Enterprise、HTTPS 根地址的 Gogs/Gitea。当前不支持 SSH 私钥认证、子路径部署或任意 Git 托管商的未知 API；不能把一个 Git URL 假当所有厂商 API 均兼容。

正常路径：health → accounts(probe=true) → 必要时 login → publication_platforms → 首次确认/保存 configure_publication_platforms → 首次 enroll_project → 必要时 create_database_example → prepare_publish → 展示预览/用户首次批准 → publish_project。后续代码修复且检查通过：sync_project。platforms 可选 provider（github/gogs/gitea）或已确认且绑定的完整 origin，仅按用户本次明确范围传；省略则已确认长期清单全部。

MCP 尚未加载时，复用实际安装目录 ENTRY 的同一 CLI；保存不含秘密的请求文件：

```json
{"name":"sync_project","arguments":{"project":"D:/example/project"}}
```

调用 `python -B ENTRY --request REQUEST.json`。登录令牌不进入该文件。自定义 `--home` 必须在源码目录之外；验收使用临时 home，不能使用真实 Codex 安装来替代隔离测试。普通用户直接双击主入口即可，不要求先打开终端登录。

登录接口的参数是可选的 `request_id` 和显式新增账号才用的 `add_account`。状态回执使用 `interaction_launcher.py --status --request-stdin` 和原请求编号，核对同一真实窗口/完成状态。远端业务返回 `authentication_required` 时查看原 `required_accounts`，通知用户选择对应身份。登录成功仅证明保存的身份通过验证，原业务仍需重新核实；未知或部分完成的写入先查询原操作回执。长期平台清单及首次发布预览保持独立确认。

## 0.3.0 独立 CI 策略

`project_status` 返回 `ci_policy`，老登记未存字段时取 `manual_only`。已登记项目例外只依照所有者明确要求持久保存：

```json
{"name":"set_project_ci_policy","arguments":{"project":"D:/example/project","mode":"allow_automatic"}}
```

将 mode 改为 `manual_only` 即恢复默认规则。设置操作只写私有项目登记，改变后先重新准备未执行计划。`scan_project` 和 `prepare_publish` 的 `ci_policy` 报告列出工作流路径、调整前后事件和仍存在的自动事件。无变动同步复用已发布回执，另附 `current_ci_policy`，避免篡改原计划摘要。若 `CI_POLICY_BLOCKED` 或 `ci_policy_blocked`，读取报告路径与原因，处理真实 YAML 或用途，再准备；对已冻结的旧部分发布，保留原操作及提交，核对实际远端，当前版本不自动取消或重写旧回执，未获所有者明确例外时不重推不合规的旧提交。

检查范围为 `.github/workflows/` 直属 `.yml`、`.yaml` 文件，支持简单 `on` 标量、单行列表、缩进列表或 block mapping；保留 `workflow_dispatch` 原输入和 `workflow_call` 的原声明。识别结合工作流与 job 名称、常见 CI 命令以及发布、部署、安全 action、命令、权限等特征。复杂 flow map、多文档、重复键、事件或 job 锚点/别名、无法确认用途的自动工作流、混合职责或不可检查内容作为技术阻塞返回。分类是有界静态检查，任意脚本或第三方 action 的内部行为无法仅靠 YAML 可靠证明。明确独立 CI 的自动事件才会调整；明确保护用途的工作流保持原样并列出实际事件。源文件先过原有敏感信息扫描，导出使用独立副本，运行相关本地测试的规则照常执行。

市场使用实际同源冻结 commit 的 Git 树进行策略审核；PR 使用 GitHub `merge_commit_sha` 代表的试合并提交，核对父提交与 base/head SHA，逐层读取树并验证 workflow blob SHA，准备后发送前再次核对 PR 和 base 分支。只有 GitHub 报告 clean、mergeable=true 的受管理 PR 可继续；未管理仓库仍走原明确写操作路径。GitHub 合并 API 原子绑定 head SHA，最后一次读回与合并之间仍存在 base SHA 远端并发变化窗口。平台权限和分支保护照常执行。仓库级 Actions、required checks、邮件设置、历史远端分支及运行中的 Actions 均由平台原配置管理。

创建或重开 PR 前按 Skill 核对受管理仓库当前真实 base/head 的 workflow 配置。试合并门禁只能约束本插件发送的合并请求；旧默认分支配置以及此前 PR 创建、同步或重开所产生的运行可能已经触发，平台既有规则与外部操作继续独立生效。

私有状态默认在当前用户 LOCALAPPDATA/CodexToolbox/git-publisher：accounts.dpapi 共用多账号，publication-platforms.json 保存已确认平台实例/身份引用，projects.json 保存项目登记，plans 保存回执，exports 保存不可变脱敏副本，history 保存独立 Git 历史。更新不清理任何旧回执或凭据。DPAPI 不可用保留旧文件，不能改成明文或反复覆盖密码。认证过期不会自动注销。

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

原站与镜像：主 README 在所有平台展示统一的原站链接及“在非 GitHub 平台查看时，此为镜像站”条件说明，使源码提交保持相同。非 GitHub create/可用 edit API 另外写简介；旧 Gogs 无通用简介编辑 API 时回执注明 readme-api-edit-unavailable。仅自建 Git 且实际存在 GitHub 原站时提供真实 github_source；没有原站则保留真实发布情况。

只验证 API 身份不证明有建仓/写入/工作流权限。实际 token 权限应按平台文档设置，不关闭 TLS 或认证：

- [GitHub 令牌认证](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens)
- [GitHub 建仓 API](https://docs.github.com/en/rest/repos/repos#create-a-repository-for-the-authenticated-user)
- [Gogs API 认证](https://github.com/gogs/docs-api#authentication)与[仓库 API](https://github.com/gogs/docs-api/blob/master/Repositories/README.md)
- [Git 配置作用域](https://git-scm.com/docs/git-config)

真实平台验收应由用户选择可恢复测试项目并明确批准第一次目标。市场导入本身不安装插件、不登录、不新建真实测试仓库。成功验收须区分 MCP已发现、身份已验证、首次仓库已确认、每个平台ref已读回、示例可运行和实际应用可运行。


## 0.2.0新增协作与查重

共29工具；读取/搜索和prepare_forge_action/execute_forge_action/forge_action_status统一使用自己的平台API及加密动作回执。Issue允许自动提出、编辑、补充，完成时必须读回 open；原条目关闭则自动重开，内容写入与重开分别核验，未知结果不重发内容。find/status只读不重开；新补充作废旧关闭依据，关闭须有verification.passed、original_reproduction、after_fix、method真实证据，无人工等待。PR等明确请求后直接执行；SHA/保护/未知状态检查不取消。

personal查重使用/user/repos完整分页（包括私库），核对/user的public_repos。私库覆盖接受响应X-OAuth-Scopes中的完整repo scope，或owned_private_repos与清单相符；有私库计数时即使repo scope存在也必须相符。read:user或user用于返回私有profile字段，并不是已有repo scope的必要补充。细粒度/未知scope令牌须以可用公私计数核对覆盖；无法核对则阻止首次建仓。参见[官方scope定义](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps)。参见[官方用户API](https://docs.github.com/en/rest/users/users#get-the-authenticated-user)与[分页](https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api)。

查重比较全部名称/简介和每账号前12候选README，报告方法、理由及真实链接；不用GitHub搜索1000项上限的结果冒充完整清单。个人清单和本机README比较在本机完成，不把本机私有源码作为搜索词上传。报告放进首次预览，执行前重核及30分钟时效；仓库变化须重新预览同一类首次确认。

复用已有仓库可bind_existing_repository到新脱敏分支（缺省codex-published），不覆盖原分支，也不宣称独立根历史可直接合并PR；继续新建则用户在原建仓确认里作决定。

导入器兼容入口通过publisher_bridge把命令经stdin送给同一个校验包，不落临时明文请求文件。reuse_importer_login按引用共用原密码文件；publish_marketplace 用长期平台清单、捕获的同历史 main SHA 和持久回执发布至已绑定市场仓库；bind_marketplace_repository 支持经真实目标预览确定的其它已有仓库。marketplace_feedback 仍固定Gogs Issue。旧native HTTP/CSRF路径已实际只读核对；不使用浏览器。

共享 Gogs 登录的 repository_read 中，metadata/tree/contents/readme 先读取匿名仓库 API 并核验 full_name 和 private=false。目录和内容使用同来源 HTTPS Git 临时裸仓浅层获取，仅访问公开对象，无账号密码、凭据助手、用户 netrc、全局 Git 配置、重定向、hook、checkout 或子模块递归；默认 ref 按真实 default_branch，支持分支、标签与完整提交 SHA，分支或标签在查询与获取之间变化时拒绝结果。tree 返回完整树与 commit_sha；contents 保留文件对象或目录列表形式，附 commit_sha；README 返回 text 与 commit_sha。未核实公开的仓库需要适当的 Token。HTTP 403、未找到/不可见仓库、缺失 ref/path 和 Git 读取失败分别报告。其他 Token-only API 仍按平台权限处理。

固定 Gogs 的 branches 使用匿名 ls-remote，commits 返回最多 100 条摘要、truncated 和 commit_sha，releases 使用公开 API。匿名用户资料页每页最多 2 MiB，最多 100 页，只提取同名所有者的公开仓库链接，分页只接受页码并重建固定来源地址。公开结果不得充当首次建仓查重清单。

Gogs 报告的仓库历史大小上限为 256 MiB，fetch 后临时对象上限为 128 MiB。fetch 超时为 60 秒，树解析输入限制为 2 MiB，文件内容限制为 1 MiB，README 限制为 128 KiB。仓库大小为前检与事后检查，传输过程由超时限制。Gogs 不支持部分对象传输时每次读取仍需获取浅层包，临时目录随后删除。

支持的协作写操作字段由prepare_forge_action固定白名单限制，不是任意API代理。Issue/评论/PR/Release使用marker或状态读回、稳定request_id；相同逻辑id内容不同会拒绝，应编辑原Issue。发出后unknown不补POST。快进pull不stash/reset、不改脏工作区或运行未知checkout filter。Gogs/Gitea未知PR/Actions明确报不支持；不冒用Github端点。
