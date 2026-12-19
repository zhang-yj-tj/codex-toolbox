# 本机网络抓包

Windows 本地实验版插件，通过官方 Wireshark / Npcap 进行被动抓包。Dumpcap 持续保存本地 PCAPNG，TShark 独立解析协议元数据，SQLite WAL 持久化允许其他进程实时查询。采集网络数据保持现有 Clash 和系统路由。

## 使用

- Windows、Python 3.11+，本项目 Python 运行时使用标准库。
- 安装插件后检查依赖状态。在本插件目录运行 `python -B main.py --dependency-status`，可读取 Wireshark、Dumpcap、TShark、Visual C++ 运行库、Npcap 和 WinPcap 的实际状态。插件登记、依赖准备与网卡检测分别核实。
- 在插件目录执行 `python -B main.py --gui` 或通过 Codex 调用 `open_ui`。窗口以普通任务栏窗口启动并避免主动抢前台。
- 如缺少依赖，点击“准备依赖”，或在明确的安装任务中运行 `python -B main.py --prepare-dependencies`。安装器串行准备缺失或过旧的组件，保留现有兼容组件以及 Windows UAC、Npcap 官方许可和重启流程。安装程序正在运行、返回失败或结果未确认时，再次准备前会先读取实际状态。网卡检测和抓包启停有各自的窗口按钮。
- 若当前用户的明确指令或适用的 AGENTS.md 已授权代接受标准软件许可/EULA，模型可在指定的安装、更新或修复任务内完成 Npcap 官方许可页、必要依赖/驱动安装及权限申请，无需再次业务确认。Windows UAC、安全桌面和宿主强制审核仍按实际要求处理。
- 在界面检测网卡。自动定位常见 Wireshark 安装目录，也可以选择包含 `dumpcap.exe` 和 `tshark.exe` 的官方安装目录。
- 选择一个或多个可用网卡，默认选择所有检测到的支持网卡，包括已检测到的 loopback 网卡。单次最多选 16 个网卡，超过时请取消部分选择。点击“开始抓包”和“停止抓包”。如果当前 Npcap 配置仅允许管理员访问，由用户在界面点击“管理员打开”并完成 Windows UAC，再自行开始。
- 采集和解析有各自的状态。若解析器报告失败且采集仍运行，可以手动重试解析。停止后解析未完成的原始 PCAPNG 仍保存在本地，可以用 Wireshark 打开。关闭正在抓包的界面时会先请求停止并等待引擎回执。
- 单次原始文件上限 512 MiB，采集端预留约 1 MiB 用于停止并结束文件，接近上限时自动停止。界面只保留最近 500 包的显示，全部已入库元数据通过 MCP 游标分页访问。

### 官方依赖

插件使用固定版本和 SHA-256，对下载文件同时验证官方发布者 Authenticode 签名及实际 PE 版本。Wireshark 自动准备支持 Windows x64 和 ARM64；已有可用的其他架构工具也可通过目录选择继续检测。外部安装包不随插件分发。

| 组件 | 来源和版本 | 准备行为 |
|---|---|---|
| Visual C++ v14 | [Microsoft 官方下载说明](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)，固定 14.52.37025.0 | 本次固定 Wireshark 安装版本要求至少 14.52.37025；更高兼容版本复用 |
| Wireshark | [Wireshark 5.0.1 官方发行校验](https://www.wireshark.org/download/SIGNATURES-5.0.1.txt) | 官方 EXE `/S` 模式跳过 Npcap 与 USBPcap（[5.0.1 安装源码](https://gitlab.com/wireshark/wireshark/-/blob/v5.0.1/packaging/nsis/wireshark.nsi)） |
| Npcap | [Npcap 官方发行档案](https://npcap.com/dist/)，1.90 | 保留官方许可页，按实际用户授权接受；使用 `/winpcap_mode=disabled /no_kill=yes` 保留 WinPcap，避免主动终止使用旧组件的进程（[官方安装指南](https://npcap.com/guide/npcap-users-guide.html)） |

若已有官方安装文件，可将其放入独立目录，通过 `--prepare-dependencies --installer-cache <目录>` 复用，仍执行相同版本、签名和哈希校验。文件应保留原始官方文件名。没有匹配文件时按官方固定地址下载。仅检查组件、打开界面和读取元数据不会下载或执行安装器，也不会自动开始抓包。已有 Npcap 但驱动停止时需要单独处理驱动运行状态，安装结果要求重启时，重启后重新检测网卡。

## MCP 接口

| 工具 | 功能 |
|---|---|
| health | 检查依赖的版本、来源、状态、驱动服务、最近安装回执和网卡检测 |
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

本版本为实验版。0.2.1 已实测官方 Npcap 1.90 安装、兼容模式关闭且原有 WinPcap 保留。经用户单次授权，在回环固定 UDP 端口上用实际 dumpcap、TShark 和 MCP stdio 完成短时合成数据验收：采集中读到 9 包，最终捕获及解析均为 12 包，报告丢包为 0，正常清理。测试专用适配器限制了采集过滤器，不代表正式界面提供相同过滤配置，也不改变正式使用手动启停的规则。

高吞吐、长期采集、其它网卡和 VPN/Clash 场景仍需按实际环境验证；这次小样本不能证明全流量覆盖或零漏包。原生登记、当前聊天的工具加载和配套依赖就绪分别核对，不能互相替代。
