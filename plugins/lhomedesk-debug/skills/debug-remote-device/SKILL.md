---
name: debug-remote-device
description: Debug a user-selected LHomeDesk device through SSH and optionally a read-only screen. Obtain real user connection approval, reuse it only in the same active conversation and disconnect after three hours of inactivity.
---

# 远程设备调试

在远程调试、查服务、读日志和排查另一台设备时主动选择。先读取 `health`，激活后用 `list_devices` 确认目标，不能根据设备名称猜 ID，也不连接当前主控本机。

`connect` 默认 SSH，需稳定 `request_id`。工具通过宿主 MCP elicitation 向真实用户说明目标及“SSH 调试＋只读画面”范围；只在接受且明确勾选后连接。拒绝、取消、超时、宿主不支持、缺少可信聊天身份或活动记录时不连接。不要用命令行、另一个插件、自造批准参数、伪造 Origin 或另一聊天的授权绕过。

批准绑定当前系统用户、聊天、激活服务、本地主控及目标设备，不跨账号、目标或聊天复用。相同绑定在活动期内复用。计入当前聊天真实用户消息和正常助手回复；工具调用、心跳、轮询、系统注入和其他聊天不续期。连续三小时无活动先撤销授权，关闭本插件自己的 SSH 和画面；后来一条消息不恢复旧批准。不要为了续期自动发送空话。停止和关闭不需要再次批准。进程退出清除全部内存授权。

优先 `send_ssh` 和 `read_ssh`。这是交互 PTY 输入/输出，`acknowledged` 仅表示输入被接收，**不表示命令执行成功或退出码为零**。按输出实际判断；命令必须在用户的调试任务内。稳定请求 ID 去重；`unknown` 或超时先读状态，不重发可能执行过的输入。无 exec、SFTP、端口转发或管理员提升能力，不虚构这些接口。原生主机身份变更拒绝连接，由用户通过客户端正规机制核实，插件不自动接受新指纹。

需要辅助看图时连接同一已批准目标的 `watch`，再 `capture_screen`。仅可观看，不发送键鼠、剪贴板、文件、接管、踢出或提权操作；有任务需要这些能力时如实说明本插件范围。只有实际收到活动视频帧后才交付截图，不把加载页或旧画面当现场。截图和终端输出可能含用户资料，只用于本任务，不自动上传仓库或第三方。

完成后 `disconnect` 并读回关闭。不得关闭其他聊天的连接、原生客户端或用户现有远控。激活过期、服务绑定改变、活动源失效时停止新操作并关闭受影响连接，不重复派发。真实插件故障用所有者的 Issue 流程脱敏记录；缺少未安装组件不当作故障。
