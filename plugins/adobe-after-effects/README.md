# After Effects · 合成与动画控制（实验版）

合成、图层、关键帧、表达式、预检与渲染；Surehand CEP 面板和独立第三方 CEP 协议接入。市场版本 0.3.0，上游 1.4.1。

双击 main.py 检查状态、准备离线环境和安装当前面板；明确要求安装第三方 CEP 接入时可单独运行 `python main.py companion`。MCP 的常规启动不安装。Windows x64，Node 22.12+。安装条件、权限与具体调用流程见 [接入 Skill](skills/control-after-effects/SKILL.md)，导入决定及验收限制见 [IMPORT_REVIEW.md](IMPORT_REVIEW.md)。

## 第三方扩展直接调用

- `ae_cep_status`、`ae_cep_extensions` 检查当前 AE 实例中独立 CEP companion 与 Adobe 扩展列表。
- `ae_cep_call` 使用第三方已公布的 CEP 事件和 JSON 协议进行就绪探测、关联请求和回执。该路径不经 ExtendScript。工具接收实际事件名及关联/目标/成功字段，不能用于猜测闭源插件的私有协议。
- `ae_cep_open_extension` 在用户明确要求展示时请求打开选定扩展；Adobe 可能激活该窗口。任何常规查询或调用都不会自动打开扩展。
- `ae_native_effects_status` 显示本次未提供原生 AEGP 效果桥接二进制。Adobe C++ SDK 尚未取得，未进行原生构建及宿主验证。现有 `ae_apply_effect`、`ae_get_effect_params` 等 Surehand 脚本工具仍可在其原权限范围内使用。

第三方 CEP 协议示例和边界见 [直接接入协议](direct/README.md)。当前仅验证市场运行包经实际 MCP stdio 到 CEP companion 的协议夹具，真实 After Effects 加载和商业扩展兼容性待验收。

只发布入市场不改本机。上游原包、原签名面板、独立新面板、运行载荷、许可证随包分发；版本摘要见 UPSTREAM.json。

## 打开 After Effects

用户要求打开 After Effects 或已授权的应用内任务需要启动时，用 `after_effects_open_app`，CLI 等价入口为 `python -B main.py open-app`。只读查找用 `after_effects_app_status` 或 `python -B main.py app-status`。启动不需要提前安装面板。只检查安装、连接、目录或列工具时不启动应用。已运行时复用现有宿主，优先用本包文档或项目 API 核验目标，随后再操作并读回。

Windows x64 下识别 Program Files/Adobe 标准版本目录，默认使用最新年份。启动依赖已启用并通过回执、目录和摘要核验的 windows-cowork 共享桌面入口。操作系统收到首次显示不激活请求，Adobe 可能自行激活或稍后建窗。工具不会通过前台抢焦点、最小化补救或重复启动来处理拒绝。已有进程、可见窗口、面板连接需要分别核实。若安装位置特殊，可用控制器查询已安装应用并核对具体版本。收到控制器拒绝、交互干扰或未知回执时停止派发，按返回阶段查状态。

启动派发前会在当前用户的本地应用数据目录写入请求编号和待核验状态。有未决记录时，后续打开操作只读回当前状态并返回原记录。通过 `app-status` 查看 `pending_launch` 和实际进程或窗口。窗口后来出现时可通过原生面板核对并继续工作。记录不会因超时、宿主消失或换对话而自动清除。

多对话可能共用同一个 After Effects。本包按宿主串行派发业务工具，等待最多 8 秒。收到 `waiting` 表示请求尚未转发，按 `retry_after_ms` 等待，重新核对当前目标和权限后续接。收到未知写入回执先查原请求和实际结果。每个工具调用结束后都可能切换活动文档，跨多步操作仍须核实绑定。
