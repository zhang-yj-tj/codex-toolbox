# 本机网络抓包

Windows 本地实验版插件，通过用户已安装的官方 Wireshark / Npcap 进行被动抓包。Dumpcap 持续保存本地 PCAPNG，TShark 独立解析协议元数据，SQLite WAL 持久化允许其他进程实时查询。采集网络数据不会经过另一个代理，也不改变 Clash 或系统现有路由。

## 使用

- Windows、Python 3.11+，本项目 Python 运行时使用标准库。
- 请安装官方 [Wireshark](https://www.wireshark.org/download.html) 及 [Npcap](https://npcap.com/#download)。插件不提供第三方组件安装包和许可证，不自动安装、启动驱动或触发管理员提权。
- 在插件目录执行 `python -B main.py --gui` 或通过 Codex 调用 `open_ui`。窗口以普通任务栏窗口启动并避免主动抢前台。
- 在界面检测网卡。自动定位常见 Wireshark 安装目录，也可以选择包含 `dumpcap.exe` 和 `tshark.exe` 的官方安装目录。
- 选择一个或多个可用网卡，默认选择所有检测到的支持网卡，包括已检测到的 loopback 网卡。单次最多选 16 个网卡，超过时请取消部分选择。点击“开始抓包”和“停止抓包”。如果当前 Npcap 配置仅允许管理员访问，由用户在界面点击“管理员打开”并完成 Windows UAC，再自行开始。
- 采集和解析有各自的状态。若解析器报告失败且采集仍运行，可以手动重试解析。停止后解析未完成的原始 PCAPNG 仍保存在本地，可以用 Wireshark 打开。关闭正在抓包的界面时会先请求停止并等待引擎回执。
- 单次原始文件上限 512 MiB，采集端预留约 1 MiB 用于停止并结束文件，接近上限时自动停止。界面只保留最近 500 包的显示，全部已入库元数据通过 MCP 游标分页访问。

## MCP 接口

| 工具 | 功能 |
|---|---|
| health | 检查版本、文件和上一次检测记录 |
| open_ui | 打开本地原生窗口 |
| status | 共享会话、采集及解析状态 |
| interfaces | 上次 UI 检测到的网卡快照 |
| list_sessions | 会话和状态 |
| read_packets | 按游标实时读取元数据，最大 500 条 |
| packet_detail | 指定会话及数据包游标的详情 |
| summary | 实时协议统计和捕获/解析计数 |
| export_manifest | PCAPNG 位置、文件大小和会话状态 |

运行入口支持 MCP stdio 和单次 JSON 请求。示例 `{"name":"read_packets","arguments":{"session_id":"<会话 UUID>","cursor":0,"limit":100}}`。返回的 next_cursor 用于同一个会话的下一次读取。每次 MCP 调用使用独立只读数据库连接，多个聊天不会共享读游标。

## 本地数据和边界

默认保存在 `%LOCALAPPDATA%\CodexToolbox\network-capture`。SQLite 数据库、会话配置和原始 PCAPNG 不随插件分发。模型接口返回 IP、端口、协议、帧长度、时间、接口编号、有限的 DNS、HTTP 方法/主机/状态码以及 TLS 记录类型与版本等元数据。HTTP 路径、查询、Cookie、Authorization 和原始字节不会由此接口返回。原始文件可能包含敏感网络数据，应按本地资料处理。

采集范围取决于 Npcap 所见的所选网卡及权限。多个网卡可能出现重复包，无法观察到的链路、特定虚拟网卡及内核绕行流量不保证覆盖。不会安装中间人证书或解密 TLS。采集包数及丢包数以实际报告为准，未知值为 null。插件不改写路由、代理或网卡设置。

本版本为实验版。实际使用 TShark 5.0.1 通过持续写入的合成 DNS 数据验证了 EOF 之前的实时解析。本机实际 Npcap 采集兼容性、高吞吐场景和真实低丢包尚未验证；当前 Codex 会话加载也取决于实际安装记录。
