---
name: control-photoshop
description: Open Photoshop in the background, check running windows and control Adobe photoshop through the reviewed MCP and native panel for 图层、选区、蒙版、滤镜、图像处理及保存导出；UXP 面板实验接入 Use for matching creative tasks, connection checks and explicitly requested setup.
---

# Photoshop · 图像与图层控制

Windows 宿主发现支持标准产品目录及开始菜单登记的匹配安装；数字签名异常或不可校验时如实提示，按用户授权正常操作，不能把提示当作桥接成功。发现探测失败应报告未知。

## 打开 Photoshop

用户要求打开 Photoshop 或已授权的应用内任务需要启动时，用 `photoshop_open_app`，CLI 等价入口为 `python -B main.py open-app`。只读查找用 `photoshop_app_status` 或 `python -B main.py app-status`。启动不需要提前安装面板。只检查安装、连接、目录或列工具时不启动应用。已运行时复用现有宿主，优先用本包文档或项目 API 核验目标，随后再操作并读回。

Windows x64 下识别 Program Files/Adobe 标准版本目录，默认使用最新年份。启动依赖已启用并通过回执、目录和摘要核验的 windows-cowork 共享桌面入口。操作系统收到首次显示不激活请求，Adobe 可能自行激活或稍后建窗。工具不会通过前台抢焦点、最小化补救或重复启动来处理拒绝。已有进程、可见窗口、面板连接需要分别核实。若安装位置特殊，可用控制器查询已安装应用并核对具体版本。收到控制器拒绝、交互干扰或未知回执时停止派发，按返回阶段查状态。

启动派发前会在当前用户的本地应用数据目录写入请求编号和待核验状态。有未决记录时，后续打开操作只读回当前状态并返回原记录。通过 `app-status` 查看 `pending_launch` 和实际进程或窗口。窗口后来出现时可通过原生面板核对并继续工作。记录不会因超时、宿主消失或换对话而自动清除。

多对话可能共用同一个 Photoshop。本包按宿主串行派发业务工具，等待最多 8 秒。收到 `waiting` 表示请求尚未转发，按 `retry_after_ms` 等待，重新核对当前目标和权限后续接。收到未知写入回执先查原请求和实际结果。每个工具调用结束后都可能切换活动文档，跨多步操作仍须核实绑定。

应用任务授权已涵盖必要的常规窗口操作、控件点击和后台会话，无需因切换工具再确认。控制优先用专用 API，其次用受支持的脚本，再用 windows-cowork，最后才用有可靠后台能力的 Windows 入口。拒绝、干扰和未知写入均停止派发并核对实际结果。保留 Adobe 既有权限模式、宿主认证和具体文件保护。

## 安装与连接

自动选择不意味着自动安装。市场导入/列目录不改本机；用户明确要求安装/更新本插件后才运行插件根 main.py prepare，然后 main.py panel。默认双击 main.py 有状态/准备/所选面板按钮。仅此包的离线校验运行环境和所选面板，不调用上游批量安装器、不注册其他客户端、不安装其他 Adobe 桥接。

Windows x64；Node 包要求已有 Node.js 22.12+，可在 prepare 进程用 ADOBE_MCP_NODE 指向已有 node.exe，路径存私有准备回执供后续 MCP 复用。Illustrator 要求 Python 3.12 x64，完整轮包离线带哈希安装到私有 venv。运行 main.py status 检查 prepared；MCP 启动不下载/安装。TOOLBOX_HOME 可指定工具库私有目录；包原件不被修改。

CEP panel 命令只安装当前面板、保留旧目录备份和 AI connection.json，必要时设置当前用户对应 CSXS 的 PlayerDebugMode=1（启用该 CEP 代际的未签名面板）。AE 保留签名，不改此项。安装后重启目标宿主并从扩展菜单打开面板。PS 返回 UXP manifest 给用户在 Developer Tool 载入并手势授权目录。Adobe 必需设置/认证和 Codex/OS 审批仍由平台决定。

读取此包 mcp.json 后使用已加载 MCP 的 tools/list 与连接/状态工具，不猜工具参数。尚未准备、缺少桥接、宿主忙/版本不兼容要准确说明；prepared、面板文件存在、Codex 注册、宿主真实连接和成功执行分别核验。不要在声称连接成功前只看进程。

## 执行规则

- PS-FOLDER-01：保留 UXP Developer Tool 载入和目录授权手势，首次在面板选目录，复用有效 token；不能伪造或绕过。
- PS-PERM-01：默认 read/edit/external/destructive 全开。只执行用户授权任务；删除、覆盖、丢弃未保存内容的具体对象和操作已明确授权就执行，否则列影响并等待确认。扩展处理器默认不载入，不因 external 权限自动下载/上传。先检查连接、文档和选区，执行后读回。
- PS 默认固定 8774（位于面板自动扫描范围），避开 AE 常用 8765/8766；端口冲突如实报告，不杀其他进程。


## 第三方插件直接调用

优先用 `photoshop.uxp_plugin.list` 核对同宿主插件启用状态和实际公开的 command ID，按目标厂商文档确认接口及 JSON 参数。用 `photoshop.uxp_plugin.invoke` 派发，提供稳定唯一的 `requestId`。命令只针对已授权任务，第三方可能保存、覆盖或删除时沿 PS-PERM-01。派发返回 `dispatched` 仅证实 IPC Promise 返回，仍需独立读回业务状态。未知结果先查 `photoshop.uxp_plugin.status` 与目标状态，不自动跑脚本或 Action，也不换 ID 重试。面板重载会丢失 IPC 回执；无法核实时如实报告。只有用户明确要求显示目标面板才用 `photoshop.uxp_plugin.show` 的 `show: true`。目标仅有 UI、无公开 command 时按现有授权检查备用 Action，`photoshop.action.run` 只执行面板实际允许列表中的项。第三方插件自身弹窗或宿主批准由目标实现和平台处理，禁止用假回执宣称完成。

遵从用户任务范围。超时先只读核对已有结果和目标，不盲目重放修改；遇到无法判断的部分汇报。此实验接入未通过真实 Adobe 版本验收；详情见插件根 IMPORT_REVIEW.md，原包 vendor/source.zip 仅为证据归档，不是可加载 Skill。
