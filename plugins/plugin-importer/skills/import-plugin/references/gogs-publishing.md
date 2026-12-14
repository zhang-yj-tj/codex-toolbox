# 固定 Gogs 发布与凭据

| 项目 | 固定值 |
|---|---|
| Git URL / 唯一发布地址 | https://git.home.zhangyjfile.top:8088/toolbox/codex-toolbox.git |
| 网页 | https://git.home.zhangyjfile.top:8088/toolbox/codex-toolbox |
| 分支 / 市场名 | main / codex-toolbox |
| 用户名 | zhang-yj |
| 认证校验 | HTTPS Basic GET 同站 `/api/v1/users/zhang-yj/tokens`，只检查 200 状态，不读取令牌列表正文、不创建 Token |
| Windows 密码存储 | 当前用户 DPAPI；`%LOCALAPPDATA%/CodexToolbox/credentials/plugin-importer-gogs.dpapi` |

不把现有密码静态写入公开包。账号名可以公开；密码、API token、Authorization 头及其 Base64 都属于秘密，不打印、不放命令行、不提交、不粘贴到对话。服务端已有的私有凭据文件不是此客户端脚本的数据来源，不访问或复制服务器密钥。

## 安装引导与复用

安装引导执行插件根（不是市场根）的 main.py：

```text
python -B <plugin-root>/main.py setup
python -B <plugin-root>/main.py status
```

setup 在首次需要时弹出本地遮罩密码框；已有凭据先验证并复用。status 只返回 configured、公开用户名和地址，不返回密码，不发网络请求。不要把密码作为 setup 的参数；脚本没有此参数。窗口取消不保存，验证失败不保存，网络失败保留原凭据并报告问题。用户账号密码被修改后，再执行 setup 输入新的当前密码。

**所有内部 Skill、所有安装版本和源码 checkout 共用上表同一份 DPAPI 文件。** setup、publish、远端 feedback submit/sync/close 都经 main.py 的 credential_store 解析同一路径；切换 Skill、插件版本、工作目录或反馈数据目录不能另建密码文件。`--credential-file` 仅用于明确指定的隔离测试/特殊环境；普通操作省略它。反馈已保存的密码可直接用于导入/发布，反之亦然。发布/反馈不自动弹窗；只有明确执行 setup 且凭据缺失或确已失效时才需要输入。DPAPI 身份不匹配时使用原 Windows 用户上下文读取，不能当成缺密码重建文件。

Gogs 0.14.4 的 `/api/v1/user` 受 reqToken 保护，不能用于密码 Basic 校验；其 401 不代表密码错误。当前固定账号的 tokens GET 受 reqBasicAuth 保护，成功状态确认 Basic 凭据有效，响应正文完全不读取。401 才报告认证失败；403、404/405、网络故障分别报告权限/接口不支持/网络问题，不因这些错误询问新密码。依据：[Gogs v0.14.4 官方路由](https://github.com/gogs/gogs/blob/v0.14.4/internal/route/api/v1/api.go)。

DPAPI 必须在用户自己的 Windows 登录上下文运行；受限沙箱/其他服务身份无法访问用户密钥时，由用户直接双击入口或使用宿主支持的本机执行流程，不能降级为明文或声称已保存。DPAPI 绑定 Windows 用户，通常还绑定电脑；换账号/电脑需重新输入密码，不能复制文件后谎称可用。当前脚本的加密凭据入口只支持 Windows。Linux/macOS 上仍可使用包检查 Skill；发布认证需使用当地已有的安全钥匙串/凭据助手，不允许以明文 JSON、`.env`、git-credentials 或弱加密替代，不能声称本 Windows 脚本在其他平台可用。

manifest 的 onboardingSkill 由宿主决定何时执行。安装后未运行引导时，首次使用必须补做 setup；本包没有安装 Hook、常驻 MCP 或后台进程来强制触发窗口。模型不能自行填写或把取消当作输入。

## 发布

先完成 Skill 规定的实际包审查、断点逐项决定、版本提升、lock-catalog、validate、相关测试及打包。保持原有两个导入审批条件；凭据存在并不代表任何插件都已获准发布。

```text
git status --short
git add <only-reviewed-files>
git commit -m <reviewed-change-description>
python -B <plugin-root>/main.py publish --repo <marketplace-checkout>
```

脚本核对仓库根目录、catalog 的固定来源、origin fetch/push、干净 main 分支；从加密文件读取密码，先校验账号，再仅推送 `HEAD:refs/heads/main` 到固定 Gogs。只快进，不推标签、不调用 GitHub。Git 子进程禁用凭据助手、重定向、trace 及仓库 Hook；认证头仅通过该子进程的临时环境传入，不进入 argv、Git 配置文件或输出。仅在已审阅的可信市场 checkout 执行发布。

远端已是同一提交时返回 changed=false。推送超时/异常后读回 Gogs main；匹配即返回已发布，无法确认则报告未核验，先只读查询再决定下一步。非快进失败应检查并整合远端更新，不 force，不重置用户修改。

本次更新只把这些能力放入市场；不执行用户实际凭据初始化，不在当前电脑保存真实密码，也不升级本机插件。需要安装时由用户调用管理器/客户端流程，随后运行上述引导。

实现依据：[Microsoft DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)、[Git 配置](https://git-scm.com/docs/git-config)。
