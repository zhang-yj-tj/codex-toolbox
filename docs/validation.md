# 验证范围与已知限制

## 2026-12-14：管理器 0.2.3、导入器 0.2.1、超星 0.1.1

- 最终完整回归 91 项，90 通过、1 项真实 Codex 安装集成默认跳过；两项实际 Chromium 夹具、DPAPI、服务生命周期与 MCP 检查均执行。目录锁/validate、5 份相关 Skill 结构/策略、Git diff 检查及便携包通过。
- 目录 7 个插件、2 个配套服务；承接上次未发布的 MifBlender 接入，仍固定关闭生成式。list/plan 实测输出 display_name、summary；简介来自 ChatGPT manifest.shortDescription，回退目录 description。名称/简介检索与回退测试通过。
- Issue #2：按 Gogs 0.14.4 官方源码改用支持 Basic 的固定用户 tokens GET，只检查状态、不读取响应正文或创建 Token。真实已存 DPAPI 密码校验通过；真实 setup 复用验证返回 reused=true，无弹窗，凭据文件更新时间不变。setup/publish/feedback 统一 credential_store；接口/权限/网络错误不当成坏密码。CLI 非交互 EOF 与 Git 精确目录信任测试通过。
- Issue #1：真实 Chromium 拦截网络夹具覆盖课程菜单延迟加载、参数不生效、非 a 标签作业入口、课程中转页延迟跳转、隐藏重复菜单文字、iframe context 销毁重读、菜单歧义拒绝及登录分类；导航夹具未发写请求。原评分/退回/草稿/提交回归路径继续保留。
- 所有者同意测试后，在现有独立学生配置窗口人工登录，使用临时新标签完成真实只读复验：课程列表、原生课程链接进入、作业列表及 iframe 检查均通过。不输出课程/学生私有内容，不改原标签，不评分或提交，不改变实际 Codex 插件或服务安装。当前账号/租户只读路径已验收，不外推全部租户或真实写回能力。
- 修改的所有运行时 Skill 保持 allow_implicit_invocation: true；导入的逐项审批、可见性决定及反馈的提出/关闭确认、超星学生最终提交确认均保留；没有新增人工审批。
- 已有两个 Issue 仅做认证读取和同步。关闭必须在修复证据预览后另获确认；本次发布不自动关闭。

## 2026-12-14：管理器 0.2.2 与 MifBlender 接入 0.1.0

- 当前目录 7 个插件、2 个 python-http 服务；MifBlender 内部 add-on 不计入此服务列表。lock-catalog / validate 通过。
- 完整回归 83 项：82 通过、1 项真实 Codex 安装集成默认跳过。首次沙箱运行仅 Windows DPAPI 测试因用户密钥不可用而失败；未修改测试，在当前 Windows 用户上下文重跑完整套件后通过。测试使用临时 HOME，不操作真实 Codex/Blender 安装配置。
- 管理器 list/plan 实测读取 manifest displayName；中文展示名称与 ID 均可检索，portable 名称优先、兼容清单及 title/id 回退测试通过。返回示例为“我的工具库管理器”“MifBlender · Blender 参数控制”，ID 保留用于命令。源码 catalog 不被读取操作改写。
- 两份修改/新增 Skill 通过结构校验，策略明确 allow_implicit_invocation: true。MifBlender 原创接入的无参数 main.py GUI 入口启动通过（隐藏窗口自动关闭，不触发安装）。
- MifBlender 从官方 PyPI 下载 1.5.5 原包及依赖；31 个 wheel 固定版本和 SHA-256。官方原包的 297 份源文件逐字节匹配审阅 commit，无差异。不把修改版上游源码/Skill/书籍打入市场。
- 在工作区独立 venv 中实际安装固定 wheel；重复 prepare-runtime 返回 changed=false。未执行真实 Blender setup。失败安装不会产生 ready 回执，缺少运行环境时 MCP 启动不会下载或创建用户目录；这些失败分支测试通过。
- 使用真实 MCP SDK 子进程验收：初始化返回 mifblender 1.5.5；tools/list 返回 find_tools、run_python、mif_call；搜索 Blender 几何节点工具和读取 bl_set_node_property 参数通过。即使继承 MIF_GENERATIVE=on，调用 bl_gen_image 仍因强制 off 被拒绝，未运行生成任务。
- 剩余限制：Windows x64 / Python 3.12 是本接入锁支持的环境；其他系统/解释器未验收。Blender 3.6–5.3 兼容范围为上游声明。未安装用户 Blender add-on，未做真实建模、渲染或当前 Codex 会话加载验收；协议测试不能代替这些结果。原包其他后端/所有 SDK 分支未完整审查，已按所有者明确接受的范围导入。
- 问题跟踪：名称问题仅保存本地脱敏草稿，未提出或关闭远端 Issue；已有记录核对未发现待关闭的 open Issue。

## v0.2.1 自建 Git 适配验证

验证日期：2026-12-14。Windows、Python 3.12、官方 Codex CLI 0.177.4。所有安装/服务测试使用临时 HOME，原生测试使用临时 CODEX_HOME，不修改用户实际插件、市场或配置。

当前市场包含 Watermarks Remover 后，默认测试共 51 项：Windows 本地 50 项通过，1 项真实 Codex 安装集成默认跳过。本次不执行插件安装；历史 0.2.0 曾单独启用该集成并通过，不代替本版自建源验收。Linux 还会跳过 Windows 专用 npm shim 测试。Windows/Linux 3.11/3.12 的最终跨平台结果以本次 GitHub Actions 实际运行记录为准。

自动测试覆盖：

- 公开市场收录管理器、插件导入 Skill、Find Skills、Grill Me 和 Watermarks Remover；下架示例仅在临时测试 catalog 中加入。
- Watermarks 的临时 HOME 实测覆盖服务认证/身份与重复启停、无外部模型的 Unicode 清理、PNG 元数据清理与像素流保留、离线不写输出、重复清理不重写相同文件、独立文本入口，以及原始快照/vendor 一致性。全部文件格式和外部 GPU/评分模型未在本次运行验收。
- 默认 install/update 发起原生安装，`--prepare-only` 明确跳过；缺少 CLI 返回 pending 和退出码 3。
- 原生安装使用 catalog 配置的 `codex-toolbox` Git 来源，准备记录保留该 URL，刷新市场并安装指定插件；不生成本地市场。
- 来源不符、市场刷新失败、发布内容漂移、错误版本/未启用回执均不得报成功。
- 同名旧 `codex-toolbox-managed` 安装阻止重复安装，不执行自动卸载或迁移。
- 插件备份与发布内容一致，不再注入本机 Python 路径或 HOME。
- 重复/并发安装去重；真实服务并发启动复用同一实例。Windows 空文件锁竞争已修复。
- 本机服务启动、健康检查、拒绝未认证请求、正常退出及 MCP 初始化/工具调用。
- 本地服务更新、回滚和失败恢复保留数据；原生历史回滚在任何切换前拒绝。
- 旧版 artifact 路径和恢复日志可读取，恢复不重新生成旧市场。
- 内容篡改、路径越界、依赖循环、共享服务冲突、HTTPS 摘要和受限 ZIP 提取。
- 根 main.py 的 JSON 接口、错误退出码、便携包可复现与 Git 不可变快照。
- 官方 Windows npm shim 通过 Node 参数数组执行，不经过 shell。
- 自建来源保留在准备记录，脱离源码目录也能注册；仅来源变化复用包；同名不同来源在任何原生市场写入前停止；refresh 不使用错误的 origin。

自建 Gogs 接入已在 Windows 使用官方 Codex CLI 0.177.4 和工作区隔离 CODEX_HOME 验证：添加 HTTPS Git 来源、列出四个候选插件，installed 为空；未执行插件安装。home/lhome 两个 HTTPS Git 地址均通过 ls-remote；无需 SSO。本次没有改动用户真实 Codex 配置或安装。桌面列表/新会话加载仍需后续客户端验收。

历史 0.2.0 真实 Codex 集成测试从 GitHub 安装 Grill Me，核对安装缓存中的两个 Skill、来源配置和启用状态，确认没有生成旧本地市场。随后仅在临时 HOME 准备测试服务、启动并健康检查；该示例不重新上架。

## 必须区分的验证层次

| 层次 | 验证方式 |
|---|---|
| 安装器、服务、本地更新/回滚 | 临时目录真实运行及失败测试 |
| MCP 协议与服务调用 | 真实子进程和 HTTP 调用 |
| Codex Git 安装 | 本版模拟错误回执；历史 0.2.0 官方 0.177.4 隔离真实安装 |
| 桌面入口 | 根 main.py 启动和查询目录检查 |
| 用户当前桌面插件列表、新会话加载 | 仍需目标客户端验收，CLI 回执不能替代 |
| Windows/Linux CI | 查看对应 GitHub Actions 运行结果 |

管理 Skill 另做结构校验。结构通过不证明每次模型选用或外部授权都正确。

## 目标客户端验收

1. 在单独授权客户端迁移后选择配置的 codex-toolbox Git 来源，更新管理器到 0.2.1，开启新本地任务。
2. 若存在同名旧市场插件，先报告并取得单独迁移授权；测试不自动处理用户旧安装。
3. 请求安装 Grill Me，检查结果显示 `grill-me@codex-toolbox`、0.1.1 和 registered。
4. 重复安装应复用本地备份；不得出现第二个生成的本地市场。
5. 重启/开启新任务后检查桌面插件列表和实际 Skill 加载。

## 当前边界

- 原生插件从配置的 Git main 安装；不支持原生历史版本回滚。rollback 只恢复本地文件/服务，结果明确标记 native_plugin_rolled_back=false。
- 服务 runner 仅为本项目约定的 Python HTTP 服务；没有通用 MCP 配置注入、任意第三方部署、Docker、系统服务或数据库迁移。
- 自定义服务 HOME 和解释器依赖插件自身支持的配置机制，不修改 Codex 缓存。
- 旧市场/插件不自动迁移或卸载，代码、配置和数据保留，无垃圾回收。
- native_registered 是最近一次确认，不感知用户后来手动卸载、禁用或切换账号。
- SHA-256 不是签名，来源整体被篡改时仍需发布者验证。

## 超星融合插件 0.1.0（实验版）

新增 7 项测试，当前共 58 项，Windows 本地 57 通过、1 项真实 Codex 安装测试按边界跳过。新增范围：两角色 MCP 握手/工具发现/服务 health，认证与重复启停；教师无需重复审批，学生提交必须先确认；快照、账号、目标、分数和角色校验；SQLite 幂等认领、重复请求、响应丢失及执行中重启；真实隔离 Chromium 下嵌套页面、跨桥接进程断开不关闭浏览器、评分保存/退回/草稿/最终提交的原生事件及重新访问读回。

浏览器夹具用本地路由拦截全部页面/请求，只使用临时浏览器目录和合成账号 Cookie，不访问真实 Chaoxing。缺 Node 20/Chrome/Edge 的环境会跳过该浏览器测试并明确说明原因。没有执行真实 Codex 安装、账号登录或修改本机安装/配置。Node/浏览器是预先存在的运行环境；固定 Playwright 包从服务源码解包，不执行 npm/pip。

用户将用自己的测试环境完成首次真实平台验收；测试步骤在插件两份 Skill 的 references/workflow.md。真实学校定制模板、评分状态文字、UEditor/自定义控件兼容及实际客户端加载尚未验证。unknown 是待核验状态，不应自动重提。跨平台 GitHub Actions 结果以对应提交运行记录为准。

2026-12-14 发布来源调整：后续只更新自建 Gogs，停止 GitHub 镜像。上述 GitHub Actions 内容描述已有历史；新 Gogs 提交采用本地校验、相关测试与便携包验证，不为触发 CI 向 GitHub 推送。此策略没有自动修改用户客户端来源。

## plugin-importer 0.1.3：Gogs 凭据与发布

Windows 本地完整回归 64 项，63 项通过、1 项真实 Codex 安装测试未启用。新增六项覆盖首次询问与后续复用、取消/认证/网络失败保留原凭据、真实当前用户 DPAPI 加密文件存取、Git trace/认证环境隔离、拒绝 GitHub 发布目标、推送响应丢失后的远端核对及重复发布无操作。

DPAPI 实测在正常 Windows 用户执行上下文、临时目录内使用合成密码通过；受限沙箱初次无法访问用户 DPAPI 密钥，未降级加密或隐去错误，改为用户原生上下文完成验证。真实密码遮罩窗口、实际用户加密凭据及新脚本凭据的真实推送留待首次安装引导验收。本次市场发布沿用服务器已有私有发布通道，不初始化本机真实凭据，不修改已安装插件/配置，不向 GitHub 推送。

Skill 结构、所有引用、自动选择 true、manifest/catalog 版本 0.1.3、内容锁和便携包验证通过。安装引导由宿主执行；未执行时第一次使用需补做 setup，不能把 onboardingSkill 声明当作已观察到安装自动弹窗。

## plugin-importer 0.2.0：人工确认的故障 Issue 流程

完整 Windows 回归 72 项中 71 通过、1 项真实 Codex 安装测试按边界跳过。新增 8 项覆盖本地记录/脱敏/去重和草稿修订、两个独立确认摘要、预览/修复依据变化失效、重复提出/关闭仅一次、响应丢失及重启核验、unknown 不自动重提、版本提升只提示验证、CLI 缺批准不读真实凭据，以及本地 HTTP 中的 Basic/Cookie/CSRF/302 原生 Issue 表单流程。

真实自建 Gogs 0.14.4 只读预检已确认认证后的新 Issue 表单、CSRF 和列表可用；未创建或关闭任何生产 Issue。完整生产写入验收必须等待用户对具体报告/关闭预览的分别确认。两份 Skill 结构和自动选择通过，仓库内容锁、目录校验及便携包通过。本版没有新增分支、工作树、MCP、常驻服务或后台定时任务；只在当前故障/修复流程主动核对，实际代码直接修改 main。未改本机安装、配置及真实凭据，未向 GitHub 发布。

## watermarks-remover 0.2.0：Humanizer 中英融合

最终 Windows 完整回归 73 项中 72 通过、1 项真实 Codex 安装测试按边界跳过。新增来源与完整性测试核验两份固定 Git Skill 原文摘要、原始材料 ZIP、MIT 许可、四份运行 Skill 的明确自动选择、所有相对引用以及英文事实保护适配；四份 Skill 结构校验通过，原文本/PNG/服务/离线/幂等清理回归通过。静态检查不等于所有模型/文体的风格改写效果已实测。

首轮完整回归期间更新审查文件曾造成一项内容摘要竞争失败；固定最终插件内容、重新锁定后完整重跑通过，不忽略失败。最终包正文和服务代码未在重跑过程中修改。目录验证与便携包通过，服务保持 watermarks-service 0.1.0。只读检查未发现本机已有反馈记录目录；没有为了本次入库提出/关闭 Issue。

只发布到自建 Gogs main，不创建独立插件/市场或分支，不安装本机 Skill/服务，不改 Codex 配置。唯一保留的包内审批仍为 WM-NORMALIZE-01；已请求的改写直接执行，单纯字符/元数据清理不增加改写。新 Humanizer/中文 Skill 可在纯润色时独立工作，无 HTTP/额外模型依赖，不能将其输出视为水印已被验证移除。
