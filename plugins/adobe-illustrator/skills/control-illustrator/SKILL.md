---
name: control-illustrator
description: Open Illustrator in the background, check running windows and control Adobe illustrator through the reviewed MCP and native panel for 矢量路径、对象、文字、画板、颜色和导出；CEP 面板实验接入 Use for matching creative tasks, connection checks and explicitly requested setup.
---

# Illustrator · 矢量与画板控制

Windows 宿主发现支持标准产品目录及开始菜单登记的匹配安装；数字签名异常或不可校验时如实提示，按用户授权正常操作，不能把提示当作桥接成功。发现探测失败应报告未知。

## 打开 Illustrator

用户要求打开 Illustrator 或已授权的应用内任务需要启动时，用 `illustrator_open_app`，CLI 等价入口为 `python -B main.py open-app`。只读查找用 `illustrator_app_status` 或 `python -B main.py app-status`。启动不需要提前安装面板。只检查安装、连接、目录或列工具时不启动应用。已运行时复用现有宿主，优先用本包文档或项目 API 核验目标，随后再操作并读回。

Windows x64 下识别 Program Files/Adobe 标准版本目录，默认使用最新年份。启动依赖已启用并通过回执、目录和摘要核验的 windows-cowork 共享桌面入口。操作系统收到首次显示不激活请求，Adobe 可能自行激活或稍后建窗。工具不会通过前台抢焦点、最小化补救或重复启动来处理拒绝。已有进程、可见窗口、面板连接需要分别核实。若安装位置特殊，可用控制器查询已安装应用并核对具体版本。收到控制器拒绝、交互干扰或未知回执时停止派发，按返回阶段查状态。

启动派发前会在当前用户的本地应用数据目录写入请求编号和待核验状态。有未决记录时，后续打开操作只读回当前状态并返回原记录。通过 `app-status` 查看 `pending_launch` 和实际进程或窗口。窗口后来出现时可通过原生面板核对并继续工作。记录不会因超时、宿主消失或换对话而自动清除。

多对话可能共用同一个 Illustrator。本包按宿主串行派发业务工具，等待最多 8 秒。收到 `waiting` 表示请求尚未转发，按 `retry_after_ms` 等待，重新核对当前目标和权限后续接。收到未知写入回执先查原请求和实际结果。每个工具调用结束后都可能切换活动文档，跨多步操作仍须核实绑定。

应用任务授权已涵盖必要的常规窗口操作、控件点击和后台会话，无需因切换工具再确认。控制优先用专用 API，其次用受支持的脚本，再用 windows-cowork，最后才用有可靠后台能力的 Windows 入口。拒绝、干扰和未知写入均停止派发并核对实际结果。保留 Adobe 既有权限模式、宿主认证和具体文件保护。

## 安装与连接

自动选择不意味着自动安装。市场导入/列目录不改本机；用户明确要求安装/更新本插件后才运行插件根 main.py prepare，然后 main.py panel。默认双击 main.py 有状态/准备/所选面板按钮。仅此包的离线校验运行环境和所选面板，不调用上游批量安装器、不注册其他客户端、不安装其他 Adobe 桥接。

Windows x64；Node 包要求已有 Node.js 22.12+，可在 prepare 进程用 ADOBE_MCP_NODE 指向已有 node.exe，路径存私有准备回执供后续 MCP 复用。Illustrator 要求 Python 3.12 x64，完整轮包离线带哈希安装到私有 venv。运行 main.py status 检查 prepared；MCP 启动不下载/安装。TOOLBOX_HOME 可指定工具库私有目录；包原件不被修改。

CEP panel 命令只安装当前面板、保留旧目录备份和 AI connection.json，必要时设置当前用户对应 CSXS 的 PlayerDebugMode=1（启用该 CEP 代际的未签名面板）。AE 保留签名，不改此项。安装后重启目标宿主并从扩展菜单打开面板。PS 返回 UXP manifest 给用户在 Developer Tool 载入并手势授权目录。Adobe 必需设置/认证和 Codex/OS 审批仍由平台决定。

读取此包 mcp.json 后使用已加载 MCP 的 tools/list 与连接/状态工具，不猜工具参数。尚未准备、缺少桥接、宿主忙/版本不兼容要准确说明；prepared、面板文件存在、Codex 注册、宿主真实连接和成功执行分别核验。不要在声称连接成功前只看进程。

## 执行规则

- AI-FILE-01：用户明确要求保存或覆盖具体文件时直接执行；未授权覆盖或丢弃未保存内容先展示影响等确认。PDF/SVG 必须已有保存原文件；这是技术前提，不能伪造已保存。
- overwrite=fail/version/replace 按实际授权选择，不默认 replace。证据检查的 caller 判断由模型核验，不额外要求人工点一次批准；不能伪造视觉证据。
- 优先类型化路径/对象工具，必要脚本遵守 ExtendScript/ES3。读文档/选择及截图，修改后读回。连接配置保留，默认回环 WebSocket 8081；此包 --embedded 随 stdio 管理生命周期，不启动共享后台服务。


## 第三方插件直接调用

先用 `illustrator_plugin_list` 查询同宿主 CEP 扩展与登记的厂商协议。仅调用已核实厂商支持并按插件 README 配置的 operation。用 `illustrator_plugin_invoke` 提交 JSON payload 与稳定唯一的 jobId，按具体厂商文档绑定文档、确认用户授权的业务对象和动作；`acknowledged` 表示收到并核对厂商回执，仍须独立读回业务状态。APPLICATION 广播可能被其他扩展观察，禁止传递凭据或敏感素材。仅明确要求显示时调用 `illustrator_plugin_show`；纯 UI 且无协议的扩展按 unsupported 报告。未知、超时先用原 jobId 查询 `illustrator_job_status` 并核对实际状态，禁止自动切脚本、换 ID 重试或重复开面板。明确授权的已登记原生 .aip selector 可独立用 `illustrator_plugin_send_script_message` 脚本兜底，仍沿用已有文档绑定、文件保护及执行权限。

遵从用户任务范围。超时先只读核对已有结果和目标，不盲目重放修改；遇到无法判断的部分汇报。此实验接入未通过真实 Adobe 版本验收；详情见插件根 IMPORT_REVIEW.md，原包 vendor/source.zip 仅为证据归档，不是可加载 Skill。
