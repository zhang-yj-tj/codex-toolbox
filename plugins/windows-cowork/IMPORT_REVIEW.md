# windows-cowork 0.1.0 最终导入审查

所有者明确要求通过 Windows-MCP 等成熟项目改造 Windows 共用控制插件；多聊天并发、任务内不增加审批、不抢实际鼠标键盘/前台；最新修正要求新窗口保留任务栏，因此默认 shared，private 仅明确选择。发布到既有 Gogs main，不安装本机或改 Codex 配置。

## 实际包、入口与依赖

固定 Windows-MCP 0.9.1 commit b4733e65edf49b401cb3dd507e6a8ef1daa4284d，实读 uia/core、controls、patterns、events、cache、desktop服务/输入/协调/审批分支、tree 和包元数据。仅分发 uia 全包及 comtypes 1.4.15 纯Python源码；wheel SHA在UPSTREAM.json，保留 MIT/Apache原始声明、完整许可证。没有运行上游安装器或完整 server。许可为 MIT AND Apache-2.0，不把第三方源码错误声明成原创。

最终入口：plugin.json / mcp.json → main.py JSON-RPC → cowork/engine.py → state.py DPAPI/SQLite窗口租约和幂等状态 → backend.py 有界子进程。原生启动/消息/截图走 NativeWorker.cs；UIA 查询/private 控件写入走 uia_worker.py → 实际 vendored Windows-MCP → comtypes → OS COM。没有其他原版 Desktop/Input/PowerShell/文件/网络工具。所有运行 Skill 允许 implicit invocation；无 hook 或另一个服务器安装器。

## 断点与最终处理

| ID | 上游/原行为 | 最终行为与决定依据 |
|---|---|---|
| WC-CONSENT-01 | Windows-MCP服务层 ControlToolGate、consent窗口和协调overlay | 未引入服务层；白名单facade无例行人工审批，依据所有者“调用不需要审批”。不是用 --no-control 保留物理输入 |
| WC-INPUT-01 | Desktop.click/type/switch_app 与 Control.Click/SendKeys 真实输入/剪贴板/聚焦 | MCP未暴露且facade从不调用；仅语义模式和具体消息。stdlib wrapper不调用真实输入或 SetForegroundWindow |
| WC-DESKTOP-01 | 原设计新窗 private | 按最新明确修正改为 shared 普通任务栏窗口；private仍可选，Skill明确不得静默切换，不新增例行批准 |
| WC-SCOPE-01 | 对象、exe、独立实例参数、租约所需输入 | 保留事实输入和目标校验，不是额外审批；缺目标可询问，不推断允许关闭/丢失用户数据 |
| WC-DATA-01 | 关闭/保存/丢弃等潜在重要数据 | 仅具体授权内执行；未授权覆盖或丢弃按全局规则询问。没有强杀/确认保存对话框工具，沿用用户既定边界 |
| WC-OS-01 | 宿主权限、UAC和Windows访问控制 | 保留外部强制机制，不关闭或伪造；不声称插件声明可免宿主审批 |

最终包例行人工审批0，新增人工审批0，未决项0。private模式及具体任务授权并不被自动调用策略替代。没有新账号、付费服务、上传、遥测或第三方收费内容。

## 真实发现与改造

WPF 的 ValuePattern.SetValue/Invoke 在 shared 测试中自行激活窗口；原生 BM_CLICK 也可进入聚焦路径。最终 shared 不开放纯UIA写入，标准按钮改为 WM_COMMAND/BN_CLICKED 父通知，复验无焦点变化；不靠删除观察或伪造通过掩盖限制。private中控件自身可激活其私有窗口，输入桌面的观察必须用绑定输入桌面的独立线程，不能把私有桌面前台/失败的光标读取当用户前台干扰。

实际验收仅使用自建 Native/WPF 夹具，无用户原窗口写入、私人数据读取或本机插件安装。最终共享窗口两会话并发实际提交不同文本并读文件、截图肉眼核对；private两会话真正调用Windows-MCP完成写入/按钮/读回。测试源码可复现，不发布测试二进制和运行截图/数据库/能力密钥。

可见性限制：未逐行重审 comtypes 全部 COM/服务端实现；已读实际client/cache路径和运行调用，未调用其安装/服务端/第三方下载。上游原包里保留但未暴露的输入函数不是MCP工具，外部模型只能走固定白名单；不构成任意Python沙箱。任意应用provider仍可能失败/自激活/改变系统状态，不能保证全覆盖。最终 runtime和协议/租约测试结果见VALIDATION.json；市场注册、当前会话加载与真实应用验收分别说明。
