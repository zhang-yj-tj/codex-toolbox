# Codex Toolbox · 我的个人工具库

[工具库管理器](plugins/toolbox-manager/README.md) **0.4.0**：新增实际 `update-all` 命令与桌面“更新全部”按钮，一次处理本市场已安装 Codex 插件、可管理反重力插件与仓库 AGENTS.md 模板。跳过未变化项，共享批次检查，部分失败继续独立项，并支持按请求编号续接；明确限定平台时仍按限定执行。

> **GitHub 原站**：[zhang-yj-tj/codex-toolbox](https://github.com/zhang-yj-tj/codex-toolbox)
>
> **非 GitHub 平台声明：此为镜像站。** 在 Gogs 等平台查看本项目时可通过上述地址访问 GitHub 原站。

本次更新：[隔离浏览器](plugins/isolated-browser/README.md) **0.1.10**（来源扩展 **0.1.4**）修复跨 Python 入口的连接就绪误判并细化 Edge 诊断，保留正常旧扩展与配对；[反重力桥](plugins/antigravity-bridge/README.md) **0.1.11** 保留纯文本回应、续接回执和跨轮去重，额度改为用户询问时查询，普通任务不预检余额或附额度页脚；[Windows 共用控制器](plugins/windows-cowork/README.md) **0.2.5** 补齐受限状态库和 DPAPI 分阶段诊断的正规恢复说明。实际验收范围分别记录在各插件的导入审查中。

分发的 [AGENTS.md 模板](docs/templates/AGENTS.md) 改为有实际必要才委派子 Agent，优先 Terra/Sol、默认 medium；设计工作先咨询反重力，整块交接，交付前一次视觉审核与最多一次集中返工。插件安装或更新不会自动覆盖用户的全局规则，明确要求后才通过管理器合并应用。

本轮实测、安装读回与仍待现场验证的范围见[插件修复验收记录](docs/issue-repairs-20261221.md)。

新增 [Ponytail · 节省额度](plugins/ponytail/README.md) **0.1.0**：改造自 DietrichGebert/ponytail，复用已有实现、减少过度设计和重复请求；核心自动选择，审查与审计按需读取。不含 Hooks、会话统计和 PR 循环，无额外服务、账号或收费依赖。节省效果取决于任务，不承诺固定比例。

当前管理器 **0.3.3** 提供 Codex 插件、可选反重力插件、AGENTS.md 管理三个功能；导入器 **0.3.6** 在每次变更中检查并按需同步仓库开发规则及全局分发模板。反重力桥 **0.1.5** 明确报告无头 MCP 授权限制，区分模型未完成与可验证的已有产物，不推断授权或重放任务。

[运维工具箱 **0.1.5**](plugins/owner-ops/README.md) 修复 OpenWrt 长 POSIX 脚本的传输及空错误诊断，长脚本完整接收后执行，保留原 Windows 长脚本通路、严格主机信任和 unknown 不重放。已用同目标的只读合成输入实测前后结果；不代表重放或验收原业务部署。

AGENTS.md 页可比较仓库 `docs/templates/AGENTS.md` 与本机全局指令，编辑合并并显式应用；应用前复核预览摘要、备份原文并读回，普通刷新或插件更新不会覆盖本机规则。独立 CLI 可使用 `python main.py --repo . --json agents status` 和 `python main.py --repo . --json agents diff`，应用命令见[管理说明](plugins/toolbox-manager/skills/manage-toolbox/references/operations.md)。仓库根 `AGENTS.md` 只管理开发规范，不作为个人全局模板。

开放问题修复：Windows 共用控制器 **0.2.2** 支持合作式 Tk 后台宿主、截图后的局部消息唤醒及管理员窗口的单次标准 UAC 读写；网络抓包 **0.2.1** 与管理器将官方依赖准备和就绪读回接入安装；相关 Skill 复用用户已明确授予的标准软件许可及必要安装权限；消息机器人 **0.1.3** 对齐 POSIX 锁忙状态。真实依赖安装与运行中读取回环抓包已通过，旧 WinPcap 保留。常规抓包仍由用户手动启停，CI 仍仅手动触发。版本、实测及限制见[问题记录](docs/issues-20261219.md)。以下较低版本条目保留其历史发布背景，当前版本以目录和插件 manifest 为准。

新增 [本机网络抓包台（实验版）](plugins/network-capture/README.md) **0.1.0**：Npcap 与 dumpcap 独立采集，TShark 实时解析；用户在 Windows 界面点击开始和停止，Codex 打开界面、读取状态并按游标查询实时结果。多聊天共享同次抓包的只读结果，不接管 Clash/VPN 路由。需已有官方 Wireshark/Npcap 环境；上架不安装驱动或本机插件。覆盖与验收范围见插件说明。

工具库管理器 **0.3.0** 新增[可选反重力管理](docs/toolbox-antigravity.md)：安装并启用Codex插件 `antigravity-bridge` 后，才显示反重力资源仓库、原生已装列表和安装/更新/卸载/启停。未安装时保留Codex界面，bridge自身仍正常列在Codex市场里；不自动安装依赖。实际安装状态来自原生CLI，显示名称与功能概述来自对应manifest。


新增 [Windows 共用控制器（实验版）](plugins/windows-cowork/README.md) **0.1.0**：复用 Windows-MCP 的 UIA 核心，默认在普通桌面启动任务栏可见窗口，不请求激活或置顶；多个聊天通过窗口租约避免交叉编辑。支持标准控件后台消息、UIA 查询和拥有窗口截图，明确选择时可使用私有桌面。shared 下禁止可能自行聚焦的纯 UIA 写入，不能保证所有软件都支持后台控制。已实测两个普通窗口并发操作和任务栏合并图标，以及两个 private WPF 窗口；未安装本机。


2026-12-17 的历史问题修复版本：git-publisher **0.2.5**、plugin-importer **0.3.4**、isolated-browser / antigravity-bridge / owner-ops **0.1.2**、toolbox-manager **0.2.7**。覆盖 Gogs 共享认证、移动视口、CLI续接、Windows长命令和并发安装；验收见 [打开问题修复记录](docs/open-issues-20261217.md)。历史发布记录保留。

仓库已转至个人账号 **zhang-yj**：[当前仓库](https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox)。本次全部上架插件已更新地址与补丁版本，见[迁移与版本记录](docs/owner-migration.md)。已安装旧副本需要按新主源更新；发布本身不修改客户端配置。

[我的 Git 发布器](plugins/git-publisher/README.md) 0.3.0：新仓库默认公开，明确指定时允许私有；独立GitHub/Gogs/Gitea连接，提供搜索、Issue编辑补充/验证关闭、PR、分支、Release、CI与快进拉取。维护的项目默认将独立 CI 校验改为手动触发，覆盖新旧登记项目；保留本机必要检查与各自的发布、部署和安全流程。个人仓库查重纳入首次建仓确认，后续修复自动同步；保留脱敏历史、SQLite虚构示例及镜像原站说明。不依赖OpenAI GitHub插件，不回退网页上传。当前Windows、可检查文本源码，其他数据库/二进制需适配后才发布。

新增 [反重力协作中枢](plugins/antigravity-bridge/README.md) **0.1.1**：官方 agy CLI 的独立 MCP、两份功能 Skill 和可双击登录界面；提供消息、共享文件、原生插件管理、额度及防卡死。使用时机与任务范围由用户决定，不预设任务分类或双方分工。当前版本额度按需查询，实际 CLI 耗尽或连续两轮无改善停止。见[方案与验证](docs/antigravity-bridge.md)。

把个人常用的 **Skill、MCP 插件和配套服务**放在自建 Gogs 的公开 Git 仓库，通过 Codex 对话按需发现、安装、配置、验证、更新和回滚。

新增 [我的隔离浏览器](plugins/isolated-browser/README.md) **0.1.1**：31个本地MCP工具、两份自动选择Skill。每个对话独立浏览器进程，复用选定来源Cookie而不逐次审批；支持页面/iframe/开发者协议/网络结构、任意文件类型下载、正在播放的视频与HLS/DASH清单及分片，已有FFmpeg可选合并MP4；新增Chrome扩展库/Greasy Fork搜索及用户指定扩展、DOM脚本加载管理。Chrome/Edge优先，Firefox来源实验性；不因上架安装本机副本，真实目标网站登录需验收。见[设计与接口](plugins/isolated-browser/DESIGN.md)。

**管理器 v0.2.6，Windows 本机优先。** Python 3.11+，管理器运行时只使用标准库。管理器从 catalog 中配置的 `codex-toolbox` Git 市场安装插件，不再生成第二个本地市场。市场列表展示 ChatGPT 插件名称、版本和功能简介，保留 ID 供命令调用；名称和简介取自 manifest，缺失时回退目录信息。安装会复用已核实来源、版本、启用状态及完整缓存摘要的现有插件，避免同版本重复安装引发缓存备份错误。提供双击启动的桌面管理器、JSON CLI 和管理 Skill。当前支持用户级 Python HTTP 服务，Docker、系统服务和数据库迁移尚未实现。

新增 [MifBlender · Blender 参数控制](plugins/mifblender/README.md) 0.1.1：独立接入官方 1.5.5 原包，覆盖建模、材质、节点、动画和渲染。固定关闭生成式，不分发修改版服务端；其 Windows x64/Python 3.12 配套环境由插件安装引导准备，不是管理器 python-http 服务。仅发布市场包不等于安装或 Blender 实测完成。

plugin-importer 0.3.4 首次引导安装Git发布器，发布和Issue统一代理；复用原DPAPI密码文件。Issue提出、关闭的人工断点已取消，自动维护详细可复现报告；新建/编辑/补充后保证打开，关闭的原条目自动重开，新内容使旧关闭依据失效。单独重新实测当前问题后才关闭。chaoxing-toolbox / chaoxing-browser 0.1.1 修复登录后课程菜单、作业导航和瞬时 iframe 读取错误；仍保留学生最终提交确认，真实学校租户兼容性需测试账号复验。

chaoxing-toolbox / chaoxing-browser **0.3.1** 支持共享账号的无头后台：临时可见窗口完成认证后转后台，两端读取课程作业；后台退出或服务重启后恢复当前会话。保留 0.2.0 的当前 shared 配置，支持显式退出换号、模式请求去重及旧计划失效；平台角色权限和学生提交确认不变。Windows 会话恢复检查点使用当前用户 DPAPI；仍需 Chrome/Edge，真实平台无头兼容性需分别验收。更新时需同时更新插件与服务。见[共享账号与后台设计](docs/chaoxing-shared-account.md)。

新增 [我的运维工具箱（实验版）](plugins/owner-ops/README.md) 0.1.1：四份自动选择 Skill 与 11 个本地 MCP 工具，使用独立私有清单和共享 DPAPI 凭据管理路由、旁路由、Windows 主机及远端节点。支持分流监控、SSH 计划与读回、成对内外网代理、逐服务公网 SSO 和既定 iframe 链路维护。固定离线 SSH 环境，市场不包含设备地址、账号或私钥。见[设计与验证](docs/owner-ops-validation.md)。

超星融合工具箱 **0.4.3** / 浏览器服务 **0.4.2** 支持教师原生提交、分题评分和评语，核对平台响应及原作业持久结果；低分打回需授权，明确零分不重复询问，未批完先补齐。保留完整源图读取、共享账号、后台模式与学生最终提交确认。见[教师批阅设计](docs/chaoxing-teacher-review.md)与[页面资源](docs/chaoxing-page-resources.md)。

新增 [我的消息机器人](plugins/robot-messages/README.md) 0.1.2：自建邮件/附件与短信发送、后台短信只读查询、共享加密公网SSO与持久发送去重。内网直接调用，公网按需打开登录窗口；明确发送任务不重复审批。适配独立后台收取，查询不触发清理/通知，流量首次采集未就绪不再阻塞短信业务。见[设计与验收](docs/robot-messages.md)。

## 想获得的使用体验

首次添加市场并安装管理插件后，在 Codex 本地任务中说：

> 查询我的工具库，安装 Grill Me，并验证安装状态。

管理 Skill 会读取目录、检查环境和依赖，调用安装器准备固定版本，注册插件、启动服务并报告结果。安装器明确区分：文件已准备、服务健康、Codex 已注册、当前会话实际加载。注册成功后通常需要新建 Codex 任务。

## 第一次使用

### 方式一：先用桌面管理器

1. 下载仓库 ZIP 或克隆仓库。解压后保留完整目录。
2. 安装 Python 3.11+（Windows 安装时保留 Tk/Tcl 和 `.py` 文件关联）。
3. **双击项目根目录的 `main.py`**，直接打开管理界面。
4. 点击“查询目录”，选择 `grill-me`，点击“安装 / 更新”；默认通过官方 Codex CLI 从 catalog 配置的 Git 市场安装。
5. 点击“验证”。Grill Me 没有额外服务，不需要启动后台进程。
6. 没有 CLI 时，管理器报告 `pending`；可在桌面应用中对应来源的 `codex-toolbox` 市场中手动安装。勾选“仅准备文件和依赖服务”可跳过原生安装；不会生成本地市场。

默认 HOME：Windows 为 `%LOCALAPPDATA%\CodexToolbox`；Linux/macOS 为 `~/.local/share/codex-toolbox`。可在界面选择，或设置 `TOOLBOX_HOME`。HOME 保存服务、数据和校验后的备份；真正的插件副本由 Codex 缓存。管理器不改写 MCP 文件；使用自定义服务路径时，需按该插件支持的配置方式设置，不能假定自动注入。

如果系统没有 `.py` 文件关联，Windows 可右键 `main.py` → 打开方式 → Python。缺少 Tk 时安装官方 Python 的 Tcl/Tk 组件；Linux 桌面可能还需发行版的 `python3-tk` 包。

### 方式二：直接接入 Codex

在 Codex 的“添加插件市场”中填仓库地址：

```text
https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox.git
```

Git ref 填 `main`，Sparse paths 留空（管理器还要读取 catalog 和 services）。先安装 `toolbox-manager`，新建本地任务后说：

> 使用 manage-toolbox，查询这个工具库，并安装 grill-me。先检测环境，完成后报告实际验证结果。

也可用官方 CLI 添加并安装管理插件：

```powershell
codex plugin marketplace add https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox.git --ref main
codex plugin add toolbox-manager@codex-toolbox
```

管理 Skill 首次使用会定位现有源码目录，必要时在工作区克隆仓库。`TOOLBOX_REPO` 可指定已有目录。管理器与业务插件统一从 **catalog 指定来源的 `codex-toolbox` 市场**安装；本地 `packages/plugins/` 只是备份目录，不会注册为市场。

如果之前安装过 `PLUGIN@codex-toolbox-managed`，新版会提示迁移并停止该插件的注册。它不会自动卸载旧插件、删除旧市场或改动已有数据；迁移需要单独授权。

## 将新插件导入市场

市场中的 **插件导入与改造**（`plugin-importer` 0.2.0）提供 `$plugin-importer:import-plugin`。例如：

> 检查这个插件包，列出人工审批断点，按我的决定改造或直接导入我的市场。

它会先读取实际包及调用链，统一将所有运行时 Skill 设置为允许自动选择，再报告 Skill、MCP、脚本和服务中的人工确认断点。发现断点后，由所有者决定保留导入、具体改造或暂缓；外部实现不可检查的限制也会报告。导入记录保存在插件的 `IMPORT_REVIEW.md`，不会因此自动安装本机插件。

允许自动选择不保证每次对话都会调用，也不关闭 Codex 或账号的外部审批。详见 [导入 Skill](plugins/plugin-importer/skills/import-plugin/SKILL.md)。该流程依赖实际包审阅和所有者决定，静态搜索不能证明不存在任何运行时断点。0.1.3 固定 Gogs 发布地址和用户名 zhang-yj；首次安装引导以本地遮罩窗口询问密码，当前 Windows 用户 DPAPI 加密保存后复用。0.3.4 起默认同步已确认平台清单。详见 [Gogs 发布与凭据](plugins/plugin-importer/skills/import-plugin/references/gogs-publishing.md)。

0.1.1 增加最终包发布门槛：改造后重新审查全部断点及新增/删除项；每项处理对应可核对的所有者决定；有未决项或不符合所有者数量/触发条件限定时只保留草稿。满足已有发布请求后自主发布，不另加一次总审批。

## 寻找 Skill 并审批安装

**Find Skills · 技能发现**（`find-skills` 0.1.1）改编自 Vercel Labs 的 [find-skills](https://github.com/vercel-labs/skills/tree/d6a9216cb6f70efaec9906aa923dd4a3d4b1f5a3/skills/find-skills)。可使用 `$find-skills:find-skills`，或让模型按任务自动选用。

它会只读搜索、核对实际来源，列出带编号的候选、用途、链接及安装方案，然后等待你明确批准安装哪一个。即使只有一项也等待；不会替你默认全选、全局安装或将外部候选自动导入市场。搜索不需要 Node.js 或 Skills CLI，安装仍需对应的执行能力。详见 [插件说明](plugins/find-skills/README.md) 和 [导入检查](plugins/find-skills/IMPORT_REVIEW.md)。

0.1.1 仅保留这一个包内审批断点：安装范围和可预见依赖在列候选前准备，一次选择后执行；运行时方案失效则报告未完成，不追加范围变化、服务或覆盖冲突的“是否继续”审批。平台自身强制权限/认证仍由平台处理。

## Watermarks Remover

`watermarks-remover` 0.2.1 包含四份允许自动选择的 Skill：`remove-ai-marks`、`clean-user-facing-text`、英文 `humanizer` 与中文 `humanizer-zh`。配套 `watermarks-service` 0.1.0 的源码随市场分发，由管理器准备和启停；不会因入库而安装本机服务。含文本改写的任务先按中英 Humanizer 改写，再清理改写产物并复检；普通清理不强制调用改写模型，文本/代码改写按当前请求执行；保留激进 Unicode 清理前的影响确认。详见 [使用说明](docs/watermarks-remover.md) 和 [最终导入审查](plugins/watermarks-remover/IMPORT_REVIEW.md)。

## 命令行接口

普通用户直接双击 `main.py`。以下命令供 Codex、自动化和开发调试使用。全局参数放在子命令前；不指定 `--home` 时使用上述用户数据目录。

```powershell
python main.py --json doctor
python main.py --json list
python main.py --json plan grill-me
python main.py --json install grill-me
python main.py --json install grill-me --prepare-only
python main.py --json verify grill-me
python main.py --json status
```

`install` / `update` 默认完成原生安装；`--prepare-only` 仅准备文件，旧 `--register-codex` 参数仍兼容。缺少 CLI 或认证失败会返回 `registration.status=pending` 和退出码 3，保留已准备的文件。解决原因后运行 `register grill-me` 重试。原生 Codex `.exe` 和可识别的官方 npm + Node 安装均可调用；不执行未知 `.cmd`/`.bat` 包装脚本。

## 项目结构

```text
.agents/plugins/marketplace.json    Codex 原生市场目录
catalog/catalog.json               本项目的插件与配套服务依赖清单
schemas/catalog.schema.json        编辑器可用的目录格式规范
plugins/toolbox-manager/           管理 Skill、桌面界面、JSON 安装器
plugins/plugin-importer/           实际包检查、断点审阅及市场导入 Skill
plugins/find-skills/               搜索并列出候选，等待人工选择后安装
plugins/local-echo/                仅供 CI 的 MCP 测试夹具，已从市场下架
plugins/grill-me/                  Matt Pocock 的需求追问与方案推敲 Skill
plugins/watermarks-remover/        四份清理/中英文 Humanizer Skill 和客户端
services/echo-service/             仅供 CI 的配套服务测试夹具
services/watermarks-service/       带认证与管理器生命周期的核心清理服务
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
python main.py --repo "返回的快照目录" --json plan grill-me
python main.py --repo "返回的快照目录" --json update grill-me
python main.py --json verify grill-me
```

始终使用相同 HOME。ZIP 用户下载新版 ZIP，选择新版源码目录后更新。安装器刷新配置的 Git 市场并核对所选插件与依赖是否匹配已审阅快照，版本漂移时停止原生安装，不自动更新其他插件。

`rollback PLUGIN` 仅恢复保留的本地文件和配套服务，不回滚 Codex 插件。当前不支持原生历史版本回滚；`rollback --register-codex` 会在改动前拒绝。旧代码和用户数据保留。详情见[完整操作流程](docs/workflows.md)。

## 文档与验证

- [架构与职责](docs/architecture.md)
- [从首次接入到更新、失败恢复的完整流程](docs/workflows.md)
- [目录格式、服务契约与新增插件](docs/catalog-format.md)
- [Codex 全局指令模板（AGENTS.md）](docs/templates/AGENTS.md)，随工具库维护，可与本机的全局指令比较后按需合并。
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

- 市场收录工具库管理器、插件导入与改造、Find Skills、Grill Me、Watermarks Remover 和超星融合工具箱（实验版）。本地连通测试仅供 CI 使用，不会出现在市场或管理器目录中。
- 原生 Codex 注册通过官方 CLI；本项目不直接修改 Codex 的配置文件或插件缓存。
- 历史原生安装集成测试使用隔离 CODEX_HOME 从 GitHub 安装 Grill Me；自建 Git 接入另外使用隔离 CODEX_HOME 验证市场目录读取，不修改用户实际插件。桌面插件列表和新任务加载需在目标客户端验收，不能由 CLI 回执代替。
- 支持用户级、按需启动的服务；不安装为 Windows 系统服务，不自动开机启动。
- 暂无自动卸载、数据清理、数据库迁移、跨插件协调升级和安装器自举替换。

MIT License。

## 自建 Git 主源

**安装主源**：Gogs https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox.git 。

发布由 Git 发布器按所有者确认并持久保存的长期平台清单执行。默认同步每个平台，明确指定时可临时选择子集；本市场已知的既有同历史目标为 Gogs/GitHub 的 main。新增平台必须绑定实际仓库。catalog.marketplace_source 用于安装并维持唯一逻辑市场。

已注册 GitHub 来源的客户端不会在这次服务器部署中被修改。以后切换同名市场来源需单独执行客户端迁移；不要把两个地址当成两套市场同时安装同名插件。

## 超星融合插件（实验版）

[chaoxing-toolbox 0.3.1](plugins/chaoxing-toolbox/README.md) 提供教师/学生两个 MCP、三份自动选择 Skill 和受管理的 chaoxing-browser 服务。复用 MIT 许可的题目提取与课程导航；教师写回独立实现。要求 Python 3.11+、Node 20+ 和已有 Chrome/Edge；安装器不自动安装 Node/浏览器。两角色共享账号及后台浏览器，教师按明确提交请求执行，学生最终提交等待人工确认；保留预览、持久幂等日志和读回核验。临时真实浏览器与合成网页验证已覆盖，真实学校/租户验收待用户在测试环境登录。导入本市场不改动本机安装与配置。

## 插件问题反馈与修复跟踪

plugin-importer 0.2.0 新增自动选择 Skill `report-plugin-problem`：市场插件使用失败时自动整理本地脱敏草稿，经用户确认才向固定 Gogs 仓库提出 Issue；修复/更新后主动核对记录、验证原问题，再经用户确认关闭并记录修复依据。所有者明确选择 Issue，不创建反馈分支或 PR；源代码直接修改 main。版本变化只提示验证候选，不证明已经修复。复用已有 Windows 加密凭据，超时/未知结果先只读核验，不自动重复提交或关闭。详见[反馈工作流](plugins/plugin-importer/skills/report-plugin-problem/SKILL.md)。本版在当前会话流程内检查，不增加后台轮询或跨会话守护服务。

## Adobe 面板接入（实验版）

Photoshop、After Effects、Animate、Illustrator、Premiere Pro 五个独立插件更新至 0.2.0，保留中文显示名、功能简介和自动选择 Skill。第三方扩展分别采用 PS 的 UXP 命令、AE 的独立 CEP 通信面板、Animate 的 CEP/旧 SWF 接入、Illustrator 的 CEP 消息与原生插件脚本消息兜底、PR 的已有扩展动作协议，不建立统一控制协议。保留各自的脚本兜底；没有公开协议的面板不被标为可调用，未知写入结果不跨通道重放。

离线校验准备，明确安装时才安装所选面板；AE 的附加面板使用独立显式 `companion` 入口，原 Surehand 面板和既有权限模式保留。AE 的纯原生 AEGP 效果后端未随本版提供，效果操作仍可使用原有脚本工具。来源、授权规则及实际验收边界见 [Adobe 接入验证](docs/adobe-validation.md) 与 [第三方扩展接入验证](docs/adobe-direct-validation.md)。市场更新不自动安装插件、修改 Adobe 配置或应用本机全局规则。
