---
name: inspect-network-capture
description: Open the owner's local Windows network capture UI, read live packet metadata, query capture and parser status, and inspect authorized capture sessions. Use for 本机抓包、网卡流量、实时抓包结果、分析本机网络连接. Capture starts and stops solely through the user's local window buttons.
---

# 本机网络抓包

适用于 Windows 本机通过已经安装的官方 Wireshark 与 Npcap 进行被动抓包。插件采用 Dumpcap 独立采集、TShark 实时解析，保持原有系统路由及代理配置。

1. 调用 `health` 检查本机文件、组件路径和 UI 是否存在；该调用不会启动驱动、采集或安装程序。
2. 用户要求打开窗口时调用 `open_ui`。用户亲自操作开始、停止、重试解析、管理员重开或关闭正在采集的窗口；模型不能使用通用桌面工具代按这些按钮或通过关闭活动窗口间接停止采集。未采集的本任务窗口可以按既有窗口授权安全关闭。
3. 使用 `status` 查看当前会话、采集状态及独立解析状态；`interfaces` 返回 UI 上次完成的网卡检测快照，需要重新检测时告诉用户窗口中的操作入口。
4. 使用 `list_sessions` 查询已保存会话；`read_packets` 以会话 ID、自己的 cursor 和 limit 实时读取已提交的元数据。每次保存返回的 next_cursor，后续读取同一会话时继续使用。实时读取不需要先停止抓包，同一会话可以由多个聊天独立查询。
5. 使用 `packet_detail` 查看单包元数据，使用 `summary` 查询协议统计、采集包数、解析积压及丢包。未知计数保持未知；采集运行不代表实时解析正常。
6. `export_manifest` 只返回本机 PCAPNG 文件位置、大小及状态。模型自动分析仅使用上述元数据，不读取、上传、转发原始包或载荷。用户若明确需要进一步本地处理，应沿用授权范围，区分完整文件和仍在写入的文件。

只观察所选网卡可见的流量，单次最多 16 个网卡且原始文件上限 512 MiB，接近上限时自动停止采集。界面展示最近 500 包，MCP 游标可继续读取全部已经入库的元数据。Wireshark/Npcap 许可及依赖由用户通过官方发行渠道自行管理，本插件不捆绑、不自动下载安装。可能遇到管理员限制、Npcap 驱动未运行、解析积压、跨网卡重复包和加密流量缺少应用层详情。使用被动采集并不保证内核、每个虚拟网卡或每条物理链路的流量都可见。

当前 MCP server 未加载时，可以从已安装并核对的同一插件目录通过 `python -B main.py --request-stdin` 传入上述工具的 JSON 请求，如 `{"name":"status"}`。不另建捕获进程，不改数据目录，不使用通用桌面操作代替用户的启停按钮。
