# After Effects · 合成与动画控制（实验版）

合成、图层、关键帧、表达式、预检与渲染；Surehand CEP 面板和独立第三方 CEP 协议接入。市场版本 0.2.0，上游 1.4.1。

双击 main.py 检查状态、准备离线环境和安装当前面板；明确要求安装第三方 CEP 接入时可单独运行 `python main.py companion`。MCP 的常规启动不安装。Windows x64，Node 22.12+。安装条件、权限与具体调用流程见 [接入 Skill](skills/control-after-effects/SKILL.md)，导入决定及验收限制见 [IMPORT_REVIEW.md](IMPORT_REVIEW.md)。

## 第三方扩展直接调用

- `ae_cep_status`、`ae_cep_extensions` 检查当前 AE 实例中独立 CEP companion 与 Adobe 扩展列表。
- `ae_cep_call` 使用第三方已公布的 CEP 事件和 JSON 协议进行就绪探测、关联请求和回执。该路径不经 ExtendScript。工具接收实际事件名及关联/目标/成功字段，不能用于猜测闭源插件的私有协议。
- `ae_cep_open_extension` 在用户明确要求展示时请求打开选定扩展；Adobe 可能激活该窗口。任何常规查询或调用都不会自动打开扩展。
- `ae_native_effects_status` 显示本次未提供原生 AEGP 效果桥接二进制。Adobe C++ SDK 尚未取得，未进行原生构建及宿主验证。现有 `ae_apply_effect`、`ae_get_effect_params` 等 Surehand 脚本工具仍可在其原权限范围内使用。

第三方 CEP 协议示例和边界见 [直接接入协议](direct/README.md)。当前仅验证市场运行包经实际 MCP stdio 到 CEP companion 的协议夹具，真实 After Effects 加载和商业扩展兼容性待验收。

只发布入市场不改本机。上游原包、原签名面板、独立新面板、运行载荷、许可证随包分发；版本摘要见 UPSTREAM.json。
