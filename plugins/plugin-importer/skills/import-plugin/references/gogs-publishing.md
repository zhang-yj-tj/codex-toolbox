# 统一Git发布依赖与Gogs凭据

唯一安装主源为 https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox.git，main，固定用户 zhang-yj。发布使用已确认长期平台清单；既有 GitHub 同源仓为 https://github.com/zhang-yj-tj/codex-toolbox.git，main。明确单次平台可用 --platform，省略时全部。

首次引导：选择已存在的该市场checkout，经工具库管理器安装/核实git-publisher 0.2.5+，再运行：

```text
python ENTRY setup --repo REPO
```

setup通过管理器注册Git插件，核对版本、摘要、原生登记；原生pending不能说已加载，必要时新会话。已有一致安装直接复用，不清缓存、不另建本地市场。宿主未运行onboardingSkill时首次使用补做。此为所有者明确要求的依赖引导，不是普通导入时安装被导入插件。

原密码仍由现有当前用户DPAPI文件保存；已有则验证复用，首次缺失或认证明确拒绝时由 setup 自动请求包内遮罩窗口。也可单独运行 `python ENTRY login`，其不安装依赖。实际显示时通知用户通过任务栏输入，验证及加密写入成功后继续 setup 的共享引用绑定。Git发布器reuse_importer_login引用该文件，不读取Token列表、不新建Token或复制密码，不在Skill/聊天/命令/回执中传秘密。网络/权限/DPAPI错误不清空或反复索要。其他Git账号使用Git发布器自己的多账号登录窗口，与市场固定账号的选择分开。

发布完整检查后的现有市场提交：

```text
python ENTRY publish --repo REPO
```

此兼容命令只通过校验过的Git插件stdin CLI调用publish_marketplace：确认真实checkout、catalog来源、origin fetch/push、干净main、既有远端ref；按已确认平台清单逐端预检，仅非强制推送选定既有目标并读回。保留市场既有已发布历史，保留同源既有公开历史并核对每一端；新建仓仍需原首次预览批准。普通用户项目仍用Git发布器的脱敏副本、独立历史和首次建仓确认规则。

publisher_bridge从明确市场catalog或管理器真实state回执发现可执行包，核对摘要与最低版本；不猜缓存、不信同名目录。MCP未加载复用同一包CLI，不回退浏览器、OpenAI连接器或导入器旧远端实现。首次没有checkout时先由manage-toolbox选取/取得已配置Gogs主源；缺失信息说明必要输入，不建第二市场。

问题处理使用feedback draft/submit/sync/update/prepare-close/close。只读和草稿留在导入器，所有远端动作调用Git插件marketplace_feedback。Issue两个人工断点已按所有者新决定删除；详细复现、脱敏、去重和实际复验后关闭仍强制。见反馈Skill。

测试只能传临时HOME/manager_home；--credential-file为旧密码格式的隔离测试，不执行真实依赖安装或远端反馈。发布授权不代表当前电脑已安装/加载Git插件；只更新市场时不能以测试为由安装本机依赖。
