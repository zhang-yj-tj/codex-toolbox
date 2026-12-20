---
name: manage-browser-auth
description: Set up the isolated browser and let the user pair a browser profile they are authorized to use, manage login source metadata and encrypted cookie snapshots, and diagnose browser/Node readiness without extracting other users' credentials.
---

# 选择和管理登录来源

安装引导运行插件根main.py setup，或MCP setup取得非激活的本地设置入口，不直接打开普通 Tk。ENTRY是本文件相对../../main.py。双击main.py也可打开。需要Python3.11+（含Tk）、Node20+及已有Chrome/Edge；Playwright固定原包随插件提供，校验后解包，不执行npm/pip安装器。本包只在Windows提供DPAPI登录模板；发布或开发不代表已安装，禁止为测试操作真实个人配置。

首次在有权使用的目标浏览器配置中安装extension目录的扩展，在本地窗口给来源命名、创建配对资料，再粘贴到该配置的扩展设置页并保存同步。已有扩展请在该浏览器的扩展管理中重新加载新版0.1.1，保留原配对资料。插件不增加手动授权门，不逐次审批复制或导入。Chrome/Edge扩展管理的强制安装/权限手势仍由平台要求；网站自身认证照常。其他Windows用户需在其登录的浏览器中分别明确授权，不借管理员权限绕过其加密。Firefox来源包在extension-firefox中，实验版，长期使用需签名发布；不关闭签名或安全策略来安装。

配对密钥只显示在本地窗口并存入扩展私有存储；传输采用配对AES-GCM加密及HMAC接收端回执，不把密钥当HTTP凭据发送；快照由接收端当前Windows账号DPAPI加密。Cookie通过浏览器官方API读取，只同步所选配置/容器至127.0.0.1；没有公网服务、遥测或第三方收费接口。不让用户在聊天中粘贴密码、Cookie或配对资料。

首次选定后自动变化/周期同步。auth_sources 列出来源名称、首次配对/刷新状态、数量、跳过原因、启用状态和最后同步时间；列表为空表示尚未建立来源。在目标配置保存后检查扩展显示及首次同步时间。不同配置/容器分别配对；需要非默认容器时，在初次配对JSON的 store_id 填写扩展列出的实际ID。同一来源绑定一个容器选择，Cookie可见域由浏览器赋予扩展的实际权限决定。

后续 sync_source 和带 source_id 的新会话等待扩展的新认证快照，最长40秒，可在已配对的原浏览器扩展页查看状态或立即同步。超时、停用、尚未完成配对都会明确报告；原快照保留供诊断，创建会话不自动使用旧登录。AUTH_SERVICE_UPGRADE_REQUIRED 表示现有接收端协议较旧或不兼容；先核实对应本地服务，再重启为新版，保留原固定端口及配对资料。扩展设置页展示已保存/已同步、上次时间、接收及跳过数量与错误类别。窗口可停用来源，旧数据及已运行的独立会话保留；扩展忘记配对也不删除旧快照。

仅在用户明确要求安装这个Codex插件或扩展时实施真实安装；普通制作/上架不安装本机副本。缺Node/浏览器时报告准确前提，不自动下载执行任意程序。凭据/DPAPI、网络及端口故障不当作密码失效，不清旧文件。首次宿主未执行onboarding时使用前补做，不把manifest声明当作已观察到弹窗。

浏览操作见[独立浏览器接口](../browse-isolated/SKILL.md)。已有登录不重问；实际网站仍可能因为Cookie以外状态、到期或设备策略要求重新认证，不能承诺所有浏览器和网站无条件通用。

## 自动化静默启动

自动化入口不直接启动普通 Tk 设置窗口。`setup` / `login` 返回 `interaction_required`、`window_opened=false` 和本包 `background_ui.py` 的真实路径；这不是窗口已经打开，也不是新增审批。先复用已保存账号，确需交互才继续。Windows 上核对已安装且启用的 windows-cowork 包根和内容摘要，通过它的本聊天 shared `launch_app` 调用已核对的 Python，参数为 `-B -E <本包/background_ui.py> --cowork-root <已核验控制器包根>`；本包支持 `--home` 时传实际私有状态目录。入口显式使用 `root_factory=BackgroundTk`，首次显示不激活、不置顶并保留任务栏。仅把包名检查当身份提示，不代替调用前的实际安装与摘要核验；不猜缓存路径，不动态搜索加载代码。

没有这个适配器或实际入口不支持时，提供用户可手动运行的原生设置入口及限制，不自动安装控制器、不自动启动裸 Tk，也不先弹出后最小化。密码和配对资料仅在本地字段输入，不能放入聊天或命令参数。官方 OAuth、文件选择与 UAC 等确需本人操作的机制保留；后台进程隐藏控制台不能约束第三方浏览器/应用自身的激活行为。仅检查、发送、查询或恢复失败，不因此打开登录窗口。手动双击的原生界面继续可用。
