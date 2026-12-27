# Illustrator · 矢量与画板控制（实验版）

矢量路径、对象、文字、画板、颜色和导出；CEP 面板实验接入。市场版本 0.3.0，上游 4.1.0。

双击 main.py 检查状态、准备离线环境和安装当前面板；MCP 的常规启动不安装。安装条件、权限与具体调用流程见 [接入 Skill](skills/control-illustrator/SKILL.md)，导入决定及验收限制见 [IMPORT_REVIEW.md](IMPORT_REVIEW.md)。Windows x64；Node22.12+，AI 使用 Python3.12。

只发布入市场不改本机。上游原包、运行载荷、许可证随包分发；版本摘要见 UPSTREAM.json。

## 第三方 CEP 扩展与原生插件

本包从 CEP 面板直接发出厂商公开的 application-scope 事件，支持按请求标识等待匹配回执；CEP 操作不会进入文档 JSX 执行分支。CEP 插件列表本身无法证明有可调用接口。面板的 `requestOpenExtension` 仅用于明确的显示请求。对于 UI-only 扩展，直接操作返回 unsupported。

| MCP 工具 | 用途 |
|---|---|
| `illustrator_plugin_list` | 读取 Illustrator 同宿主 CEP 扩展 ID 和显式配置的厂商接口登记。 |
| `illustrator_plugin_invoke` | 输入配置的 `operation`、`payload`、稳定唯一的 `jobId`；可选等待秒数 `timeout`。 |
| `illustrator_plugin_show` | 用户明确需要显示时，输入已枚举的 `extensionId`、`show: true`、稳定唯一的 `jobId`。 |
| `illustrator_plugin_send_script_message` | 针对厂商公开的原生 .aip 接口，使用登记的 `operation`、字符串 `input`、`jobId` 通过现有受控 ExtendScript 固定调用 `app.sendScriptMessage(pluginName, selector, input)`；这是脚本兜底。 |

### 配置已知厂商接口

默认无厂商接口登记。仅在已经有厂商公开协议的情况下，将 [plugin-interfaces.example.json](plugin-interfaces.example.json) 中的示例改成实际接口，再保存到用户自己的 `~/.illustrator-mcp/plugin-interfaces.json`，也可以通过进程环境变量 `ILLUSTRATOR_MCP_PLUGIN_INTERFACES` 指定该 JSON 的绝对路径。示例中的名字、地址与 ID 均为虚构夹具。本包读取配置而不自动登记、安装、启动陌生扩展或修改配置。每个 operation 对应确切事件名或 native selector，输入通过配置中的 JSON Schema 验证；事件结果也通过登记的 JSON Schema 验证。Schema 必须自包含，禁止外部引用。

当前配置支持以下厂商协议形态。请求 event type 为配置中的 `requestEvent`，scope 为 APPLICATION，appId 为 ILST，事件的 extensionId 指向发送方 `com.illustrator.mcp`，data 为 JSON 文本，例如：

```json
{"requestId":"correlation-1","fromExtensionId":"com.illustrator.mcp","extensionId":"com.example.responder","payload":{"documentKey":"vendor-visible-token"}}
```

厂商 responder 使用配置中的 `responseEvent`，appId 为 ILST，CEP 事件 extensionId 为 responder 自身 ID，data 为 JSON 文本：

```json
{"requestId":"correlation-1","extensionId":"com.example.responder","ok":true,"result":{"count":4}}
```

明确拒绝的回执采用 `ok:false` 与 `error` 字符串。未匹配、格式不合法、超时或发送异常均不会触发另一次派发；返回业务未知时通过 `illustrator_job_status` 使用原 jobId 查询，随后从厂商或 Illustrator 读回实际状态。保留原生面板会话内的关联、ACK 与现有执行协调逻辑；jobId 的重放保护保留在当前 MCP 进程内的原作业账本，进程重启后需要独立核实。插件响应只代表厂商回执。CEP APPLICATION 是广播，同应用其他扩展可能观察消息；严禁传递凭据或敏感素材。该协议需由厂商明确支持，没有统一 Illustrator 第三方事件协议。目标自身弹窗、连接状态和 Adobe 宿主权限仍需真实验证。

已有文档绑定、预览、文件处理和脚本工具沿用原行为；直接事件的文档定位由目标厂商接口负责，按其文档提供对应文档标识并执行只读核对。只有明确知道无副作用的备用路径时才单独调用脚本兜底；超时后先核实，禁止自动重放。真实 .aip、第三方插件及 Illustrator GUI 未在本次离线测试中操作。

CEP API 依据 [Adobe CEP 12 CSInterface](https://github.com/Adobe-CEP/CEP-Resources/blob/master/CEP_12.x/CSInterface.js)。固定上游源码和 MIT 许可原样保留，实际运行补丁见 [vendor-direct.diff](patches/vendor-direct.diff)。

## 打开 Illustrator

用户要求打开 Illustrator 或已授权的应用内任务需要启动时，用 `illustrator_open_app`，CLI 等价入口为 `python -B main.py open-app`。只读查找用 `illustrator_app_status` 或 `python -B main.py app-status`。启动不需要提前安装面板。只检查安装、连接、目录或列工具时不启动应用。已运行时复用现有宿主，优先用本包文档或项目 API 核验目标，随后再操作并读回。

Windows x64 下识别 Program Files/Adobe 标准版本目录，默认使用最新年份。启动依赖已启用并通过回执、目录和摘要核验的 windows-cowork 共享桌面入口。操作系统收到首次显示不激活请求，Adobe 可能自行激活或稍后建窗。工具不会通过前台抢焦点、最小化补救或重复启动来处理拒绝。已有进程、可见窗口、面板连接需要分别核实。若安装位置特殊，可用控制器查询已安装应用并核对具体版本。收到控制器拒绝、交互干扰或未知回执时停止派发，按返回阶段查状态。

启动派发前会在当前用户的本地应用数据目录写入请求编号和待核验状态。有未决记录时，后续打开操作只读回当前状态并返回原记录。通过 `app-status` 查看 `pending_launch` 和实际进程或窗口。窗口后来出现时可通过原生面板核对并继续工作。记录不会因超时、宿主消失或换对话而自动清除。

多对话可能共用同一个 Illustrator。本包按宿主串行派发业务工具，等待最多 8 秒。收到 `waiting` 表示请求尚未转发，按 `retry_after_ms` 等待，重新核对当前目标和权限后续接。收到未知写入回执先查原请求和实际结果。每个工具调用结束后都可能切换活动文档，跨多步操作仍须核实绑定。
