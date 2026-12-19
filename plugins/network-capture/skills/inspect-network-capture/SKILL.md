---
name: inspect-network-capture
description: Open the owner's local Windows network capture UI, read live packet metadata, query capture and parser status, and inspect authorized capture sessions. Use for 本机抓包、网卡流量、实时抓包结果、分析本机网络连接. Capture starts and stops solely through the user's local window buttons.
---

# 本机网络抓包

适用于 Windows 本机通过官方 Wireshark 与 Npcap 进行被动抓包。插件采用 Dumpcap 独立采集、TShark 实时解析，保持原有系统路由及代理配置。

## 安装及首次准备

确认插件实际已安装并启用后，从已核对的本插件目录运行 `python -B main.py --dependency-status`，或调用 `health`，读回每个组件的路径、版本、来源、驱动服务状态及上次安装回执。插件登记完成、依赖可用于检测、抓包网卡就绪是三个独立状态。`ready: true` 要求当前依赖和实际网卡检测快照对应；`dependencies_ready: true` 时可检测网卡。

用户明确要求安装、更新或修复此插件及其依赖时，依赖准备可运行 `python -B main.py --prepare-dependencies`。也可打开 `open_ui`，在窗口点击“准备依赖”。安装器依次准备缺失或过旧的运行库、Wireshark 及 Npcap，校验固定官方包的 SHA-256、发布者 Authenticode 和版本，安装结束后重新读取实际组件；兼容组件直接复用。可以用 `--installer-cache <目录>` 复用按同样规则校验的官方安装文件。已存在窗口时使用窗口按钮，避免并行准备。

当前固定版本为 Wireshark 5.0.1、Npcap 1.90；该 Wireshark 安装包要求 Visual C++ v14 至少 14.52.37025。Wireshark 官方安装器的静默模式跳过 Npcap 和 USBPcap，Npcap 通过独立官方图形安装器安装，锁定 WinPcap 兼容模式为关闭，保留旧 WinPcap。Npcap 保留官方许可页和系统 UAC，Windows 重启要求按实际回执处理。当检测到安装程序仍运行、UAC 取消、文件校验失败、已有工具不完整或需要重启时，查看对应状态，并在原因解决后重新准备未就绪项。已有 Npcap 但驱动未运行或需管理员时，使用官方系统服务处理或窗口“管理员打开”，无需重新安装。

若当前用户指令或适用的用户 AGENTS.md 已授权代接受标准软件许可/EULA，模型可在明确的安装、更新或修复任务范围内操作 Npcap 官方许可页（及其他必要组件的标准软件许可），继续依赖、驱动安装及必要权限申请，无需再问是否接受许可。官方安装器和许可条款实际有效；按现有 Windows 窗口控制约定操作安装器。UAC、安全桌面、宿主强制审核仍按真实要求处理；不能用替代命令、工具或参数绕过拒绝或未完成的批准。确实需要用户亲自操作时，说明具体步骤和原因。用户在抓包窗口亲自启停的约定继续适用。

普通查询、打开抓包窗口、实时读取和网卡检测只读检查依赖；无需为了这些操作自动安装。当前客户端未执行 onboarding 时，已授权的安装流程继续完成上述检查和准备。准备依赖和网卡检测均不会开始抓包。

## 采集与读取

1. 调用 `health` 检查本机文件、组件路径、驱动服务和 UI 是否存在；该调用不会启动驱动、采集或安装程序。
2. 用户要求打开窗口时调用 `open_ui`。用户亲自操作开始、停止、重试解析、管理员重开或关闭正在采集的窗口；模型不能使用通用桌面工具代按这些按钮或通过关闭活动窗口间接停止采集。未采集的本任务窗口可以按既有窗口授权安全关闭。
3. 使用 `status` 查看当前会话、采集状态及独立解析状态；`interfaces` 返回 UI 上次完成的网卡检测快照，需要重新检测时告诉用户窗口中的操作入口。
4. 使用 `list_sessions` 查询已保存会话；`read_packets` 以会话 ID、自己的 cursor 和 limit 实时读取已提交的元数据。每次保存返回的 next_cursor，后续读取同一会话时继续使用。实时读取不需要先停止抓包，同一会话可以由多个聊天独立查询。
5. 使用 `packet_detail` 查看单包元数据，使用 `summary` 查询协议统计、采集包数、解析积压及丢包。未知计数保持未知；采集运行不代表实时解析正常。
6. `export_manifest` 只返回本机 PCAPNG 文件位置、大小及状态。模型自动分析仅使用上述元数据，不读取、上传、转发原始包或载荷。用户若明确需要进一步本地处理，应沿用授权范围，区分完整文件和仍在写入的文件。

只观察所选网卡可见的流量，单次最多 16 个网卡且原始文件上限 512 MiB，接近上限时自动停止采集。界面展示最近 500 包，MCP 游标可继续读取全部已经入库的元数据。外部组件由官方渠道获取，不随插件分发。可能遇到管理员限制、Npcap 驱动未运行、解析积压、跨网卡重复包和加密流量缺少应用层详情。使用被动采集并不保证内核、每个虚拟网卡或每条物理链路的流量都可见。

当前 MCP server 未加载时，可以从已安装并核对的同一插件目录通过 `python -B main.py --request-stdin` 传入上述工具的 JSON 请求，如 `{"name":"status"}`。不另建捕获进程，不改数据目录，不使用通用桌面操作代替用户的启停按钮。
