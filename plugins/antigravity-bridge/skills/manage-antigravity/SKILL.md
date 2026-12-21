---
name: manage-antigravity
description: Set up the Antigravity CLI collaboration plugin with a native visual login manager and shared folder, reuse official OAuth, read real quota, and install/uninstall/enable/disable explicitly requested Antigravity plugins.
---

# 反重力登录、插件与额度

本Skill是安装引导。插件根ENTRY为本文件相对../../main.py。首次安装完成后由工具库管理器或宿主运行 `python ENTRY setup`，创建共享文件夹并读取官方登录状态。已确认登录可直接使用现有账号，无需重复登录。首次尚未登录时显示轻量本地窗口，用户点击“登录反重力”后在官方浏览器选择账号并授权。宿主没有执行安装引导时，首次需要认证的使用应补做；后续任务需要账号且未登录时，打开同一登录窗口作为兜底，完成认证后读回状态再按原请求标识继续，登录本身不会重放待执行的任务。仅开发、发布或格式校验不属于本机安装授权。

双击 `main.py` 打开完整管理窗口，提供共享目录、官方登录、真实额度与插件列表。用户本人也可运行 `python ENTRY --purpose login` 打开轻量登录窗。窗口显示当前账号状态、登录、刷新、取消及完成按钮。按下登录后仅发起一次官方授权，成功以官方 `agy login --status` 重新读回为准。取消或超时后可以在当前窗口重试。反重力采用官方 OAuth，密码与令牌由官方服务和 CLI 处理。缺少 CLI 或 Tk 时如实报告具体原因，不自动安装未经要求的软件。

MCP未加载可用ENTRY --request REQUEST.json或--request-stdin调用同一实现。health与account_status不调用模型；quota查询使用官方agy usage --json。低于30%告诉用户但默认继续；只有用户明确要求才暂停本窗口CLI调用。额度为0停止本任务。额度无法查询说明unknown，不把不可用当零余额。

plugins(action=list)列出实际原生安装。安装、卸载、启停只在用户当前明确请求或用户已明确批准的安装任务内执行；不要因相关就擅自安装其他插件。对明确目标直接执行，不再加“是否继续”总确认。使用稳定request_id，不把超时当失败后重装；未知状态先用原request_id/列表核对。command succeeded与真实列表读回分别报告。

target可以是官方支持的插件目录、包/市场引用或安装来源。自建Gogs资源市场需先克隆既有antigravity-toolbox到用户工作区，读取catalog/catalog.json与摘要，选择真实plugins/<id>目录，原生validate --strict后再安装；不能把自定义catalog冒充官方Marketplace协议。用户只明确安装某个包时不连带装全部市场。

本人的反重力资源仓库：[公网](https://git.home.zhangyjfile.top:8088/zhang-yj/antigravity-toolbox)、[内网](https://git.lhome.zhangyjfile.top/zhang-yj/antigravity-toolbox)，main。CLI登录、插件写入和本机配置由官方CLI负责。不要将Gogs密码传给反重力。

消息与文件接口及持续交接授权范围见同包[消息与文件任务](../delegate-to-antigravity/SKILL.md#消息和文件)。用户已将所选官方反重力账号设为 Codex 的全信任协作工具并授予交接权限时，无需单独或逐次审批该任务的交接。登录是平台认证的必要人工动作，宿主执行审批和组织策略仍依实际机制处理。需要退出/换号时仅按用户明确要求操作官方agy logout后重新登录，不能把网络故障当授权退出。

仅依赖消息及文字 Skill 的正文任务，可在 `create_task` 使用 `text_only=true`，无需修改已启用插件或全局工具权限。实际调用和既有阻断续接规则见[纯文本任务接口](../delegate-to-antigravity/references/workflow.md)。

## 正式回答末尾报告额度

额度页脚仅适用于本轮实际让反重力协作处理任务的正式交付，包括本轮推进已委派的任务或取回并实际使用其新结果。仅配置、登录、安装或插件管理、健康/状态或额度查询、暂存文件、只编辑或阅读插件、仅使用Codex子Agent、复用旧轮结果，均不触发页脚。每轮独立判断。用户明确询问额度时在正文回答即可。

需要报告页脚时，复用本轮正常协作流程中最后一次实际获得的额度结果，说明必要的检查时点。没有可用结果就如实写本轮未取得。勿专为补页脚调用quota、重新派发、登录或购买额度。正常的协作调度前及执行中额度检查、低于30%告知并默认继续、耗尽停止及两轮无改善停止继续适用。详细规则见[消息与文件任务](../delegate-to-antigravity/SKILL.md#正式回答末尾报告额度)。

## 自动化静默启动

`setup` / `login` 先检查官方账号。如果需要认证，使用本包共用交互启动器，通过已启用且内容摘要校验通过的 windows-cowork 启动 `background_ui.py --purpose login`，使用 `root_factory=BackgroundTk` 首次非激活显示并保留任务栏。只有实际窗口或显示回执确认后才能报告窗口打开；仅看到 `interaction_required` 和 `window_opened=false` 时仍需处理交互入口。等待用户在弹窗点击登录，官方浏览器授权完成后通过 `account_status` 读回当前状态。重复 setup 或 login 使用稳定 `request_id`，复用已有可操作窗口或已登录状态。只读健康、状态检查及普通网络错误不触发登录弹窗。

没有这个适配器或实际入口不支持时，提供用户可手动运行的 `main.py --purpose login` 入口和具体限制。自动化不会启动裸 Tk 或安装额外控制器。官方 OAuth、文件选择与 UAC 等保留本人交互步骤；官方浏览器自身可能在用户点击登录后显示或激活。官方账户密码、令牌及 OAuth 链接不进入聊天、私有交互回执、共享文件夹或命令参数。手动双击的完整管理窗口继续可用。
