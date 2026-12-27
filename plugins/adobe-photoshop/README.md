# Photoshop · 图像与图层控制（实验版）

图层、选区、蒙版、滤镜、图像处理及保存导出；UXP 面板实验接入。市场版本 0.3.0，上游 0.1.0。

双击 main.py 检查状态、准备离线环境和安装当前面板；MCP 的常规启动不安装。安装条件、权限与具体调用流程见 [接入 Skill](skills/control-photoshop/SKILL.md)，导入决定及验收限制见 [IMPORT_REVIEW.md](IMPORT_REVIEW.md)。Windows x64；Node22.12+，AI 使用 Python3.12。

只发布入市场不改本机。上游原包、运行载荷、许可证随包分发；版本摘要见 UPSTREAM.json。

## 第三方 UXP 插件调用

同 Photoshop 宿主中的第三方 UXP 插件可以公开 command 和 panel 入口。本包运行面板使用 UXP Plugin Manager，保留已有 Adobe 原生文档工具和允许列表中的 Action 兜底。第三方目标的可见面板、脚本及外部处理器是独立能力，随包外部处理器仍默认禁用。

| MCP 工具 | 用途 |
|---|---|
| `photoshop.uxp_plugin.list` | 读取同宿主已安装插件及 manifest 声明的 command/panel ID、启用状态和 API 可用性；可传目标 `pluginId`。 |
| `photoshop.uxp_plugin.invoke` | 按厂商文档直接派发 command，输入 `pluginId`、`entrypointId`、稳定唯一的 `requestId` 及可选 JSON `data`。 |
| `photoshop.uxp_plugin.status` | 使用同一 `requestId` 读取本面板会话中的 IPC 回执。 |
| `photoshop.uxp_plugin.show` | 用户明确要求显示面板时，指定 `pluginId`、`entrypointId`、`requestId` 和 `show: true`。 |

先读取实际工具 schema，再按目标厂商文档提供参数。目标未安装、禁用、API 不可用或入口未声明时拒绝派发。JSON 输入按厂商接口准备，不传函数及代码。Command 调用不自动打开面板，第三方自身是否弹窗仍由其实现决定。UXP manifest v5 使用 `ipc.enablePluginCommunication=true` 并声明原工作目录选择器所需的 `localFileSystem=request`，网络权限保留为本机 loopback WebSocket。宿主重新载入面板时可能展示安装权限。

`dispatched` 表示 IPC Promise 已返回，`businessVerified=false` 表示实际业务结果仍需查阅目标的状态或 Photoshop 文档。Adobe showPanel 同步返回拒绝文本、Promise 拒绝或超时均为 `unknown`，相同请求 ID 和参数只返回既有回执，修改参数使用同一 ID 会被拒绝。回执只保存在当前面板实例内，面板重载后缺失回执不能证明操作没有发生。先核对实际结果，避免再次派发或自动切换同等 Action/脚本。确认未派发且有已授权、可明确定位的备用 Action 时，再单独调用 `photoshop.action.declared` / `photoshop.action.run`。

实现依据 [Adobe UXP 插件通信](https://developer.adobe.com/uxp/guides/how-to/inter-plugin-comm/) 和 [Photoshop Manifest v5](https://developer.adobe.com/photoshop/uxp/2022/guides/uxp-guide/uxp-misc/manifest-v5/)。固定上游源码归档不变，实际运行补丁见 [vendor-direct.diff](patches/vendor-direct.diff)。

## 打开 Photoshop

用户要求打开 Photoshop 或已授权的应用内任务需要启动时，用 `photoshop_open_app`，CLI 等价入口为 `python -B main.py open-app`。只读查找用 `photoshop_app_status` 或 `python -B main.py app-status`。启动不需要提前安装面板。只检查安装、连接、目录或列工具时不启动应用。已运行时复用现有宿主，优先用本包文档或项目 API 核验目标，随后再操作并读回。

Windows x64 下识别 Program Files/Adobe 标准版本目录，默认使用最新年份。启动依赖已启用并通过回执、目录和摘要核验的 windows-cowork 共享桌面入口。操作系统收到首次显示不激活请求，Adobe 可能自行激活或稍后建窗。工具不会通过前台抢焦点、最小化补救或重复启动来处理拒绝。已有进程、可见窗口、面板连接需要分别核实。若安装位置特殊，可用控制器查询已安装应用并核对具体版本。收到控制器拒绝、交互干扰或未知回执时停止派发，按返回阶段查状态。

启动派发前会在当前用户的本地应用数据目录写入请求编号和待核验状态。有未决记录时，后续打开操作只读回当前状态并返回原记录。通过 `app-status` 查看 `pending_launch` 和实际进程或窗口。窗口后来出现时可通过原生面板核对并继续工作。记录不会因超时、宿主消失或换对话而自动清除。

多对话可能共用同一个 Photoshop。本包按宿主串行派发业务工具，等待最多 8 秒。收到 `waiting` 表示请求尚未转发，按 `retry_after_ms` 等待，重新核对当前目标和权限后续接。收到未知写入回执先查原请求和实际结果。每个工具调用结束后都可能切换活动文档，跨多步操作仍须核实绑定。
