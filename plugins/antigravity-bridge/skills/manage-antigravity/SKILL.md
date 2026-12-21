---
name: manage-antigravity
description: Set up the Antigravity CLI collaboration plugin with a native visual login manager and shared folder, reuse official OAuth, read real quota, and install/uninstall/enable/disable explicitly requested Antigravity plugins.
---

# 反重力登录、插件与额度

本Skill是安装引导。插件根ENTRY为本文件相对../../main.py。首次安装时运行python ENTRY setup，静默创建共享文件夹并返回非激活界面入口；确需登录时按下方方式显示窗口，由用户点击官方登录。已有官方CLI登录可直接复用，不重问密码、不复制Token、不强迫退出。宿主没有执行onboardingSkill时首次使用补做；不能声称manifest可以强迫宿主一定弹窗。仅开发、发布或格式校验不属于本机安装授权，不为测试修改真实配置。

双击main.py也会打开同一个窗口。UI提供共享目录、官方登录/复用、账号状态、真实额度与插件列表；先核对任务窗口，再使用相应工具。缺少CLI或Tk时报明确原因，需要官方安装完成后才能用；不偷偷下载安装器、关闭权限、启用付费API或读取浏览器Cookie。源码不含第三方收费内容；宿主原有模型额度照常消耗。

MCP未加载可用ENTRY --request REQUEST.json或--request-stdin调用同一实现。health与account_status不调用模型；quota查询使用官方agy usage --json。低于30%告诉用户但默认继续；只有用户明确要求才暂停本窗口CLI调用。额度为0停止本任务。额度无法查询说明unknown，不把不可用当零余额。

plugins(action=list)列出实际原生安装。安装、卸载、启停只在用户当前明确请求或用户已明确批准的安装任务内执行；不要因相关就擅自安装其他插件。对明确目标直接执行，不再加“是否继续”总确认。使用稳定request_id，不把超时当失败后重装；未知状态先用原request_id/列表核对。command succeeded与真实列表读回分别报告。

target可以是官方支持的插件目录、包/市场引用或安装来源。自建Gogs资源市场需先克隆既有antigravity-toolbox到用户工作区，读取catalog/catalog.json与摘要，选择真实plugins/<id>目录，原生validate --strict后再安装；不能把自定义catalog冒充官方Marketplace协议。用户只明确安装某个包时不连带装全部市场。

本人的反重力资源仓库：[公网](https://git.home.zhangyjfile.top:8088/zhang-yj/antigravity-toolbox)、[内网](https://git.lhome.zhangyjfile.top/zhang-yj/antigravity-toolbox)，main。CLI登录、插件写入和本机配置由官方CLI负责。不要将Gogs密码传给反重力。

消息与文件接口及持续交接授权范围见同包[消息与文件任务](../delegate-to-antigravity/SKILL.md#消息和文件)。用户已将所选官方反重力账号设为 Codex 的全信任协作工具并授予交接权限时，无需单独或逐次审批该任务的交接。登录是平台认证的必要人工动作，宿主执行审批和组织策略仍依实际机制处理。需要退出/换号时仅按用户明确要求操作官方agy logout后重新登录，不能把网络故障当授权退出。

## 正式回答末尾报告额度

额度页脚仅适用于本轮实际让反重力协作处理任务的正式交付，包括本轮推进已委派的任务或取回并实际使用其新结果。仅配置、登录、安装或插件管理、健康/状态或额度查询、暂存文件、只编辑或阅读插件、仅使用Codex子Agent、复用旧轮结果，均不触发页脚。每轮独立判断。用户明确询问额度时在正文回答即可。

需要报告页脚时，复用本轮正常协作流程中最后一次实际获得的额度结果，说明必要的检查时点。没有可用结果就如实写本轮未取得。勿专为补页脚调用quota、重新派发、登录或购买额度。正常的协作调度前及执行中额度检查、低于30%告知并默认继续、耗尽停止及两轮无改善停止继续适用。详细规则见[消息与文件任务](../delegate-to-antigravity/SKILL.md#正式回答末尾报告额度)。

## 自动化静默启动

自动化入口不直接启动普通 Tk 设置窗口。`setup` / `login` 返回 `interaction_required`、`window_opened=false` 和本包 `background_ui.py` 的真实路径；这不是窗口已经打开，也不是新增审批。先复用已保存账号，确需交互才继续。Windows 上核对已安装且启用的 windows-cowork 包根和内容摘要，通过它的本聊天 shared `launch_app` 调用已核对的 Python，参数为 `-B -E <本包/background_ui.py> --cowork-root <已核验控制器包根>`；本包支持 `--home` 时传实际私有状态目录。入口显式使用 `root_factory=BackgroundTk`，首次显示不激活、不置顶并保留任务栏。仅把包名检查当身份提示，不代替调用前的实际安装与摘要核验；不猜缓存路径，不动态搜索加载代码。

没有这个适配器或实际入口不支持时，提供用户可手动运行的原生设置入口及限制，不自动安装控制器、不自动启动裸 Tk，也不先弹出后最小化。密码和配对资料仅在本地字段输入，不能放入聊天或命令参数。官方 OAuth、文件选择与 UAC 等确需本人操作的机制保留；后台进程隐藏控制台不能约束第三方浏览器/应用自身的激活行为。仅检查、发送、查询或恢复失败，不因此打开登录窗口。手动双击的原生界面继续可用。
