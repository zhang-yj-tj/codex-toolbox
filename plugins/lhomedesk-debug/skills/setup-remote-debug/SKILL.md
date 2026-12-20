---
name: setup-remote-debug
description: Configure the user's chosen LHomeDesk activation API and verify prerequisites for SSH debugging and read-only screen assistance. Use for activation, installation onboarding and setup failures.
---

# 激活与准备远程调试

使用本插件 `health` 检查实际能力。需要 Windows、Python 3.11+、Node 20+、已安装的 Chrome 或 Edge、已运行的 LHomeDesk **完整版** 本机控制台。Lite 不能作为主控。不因缺少这些前提而自行安装或启动软件。

本插件自 0.1.1 起提供所有者明确要求的内外网两个默认激活入口，可直接调用无参数 `activate` 使用默认地址对，后续沿用当前用户加密保存的成对选择。需要自定义时收集 `lan_url` 与 `public_url`，二者均为可信 HTTPS `/api/activation`，不能用一个地址暗中补入另一个站点。公开包没有密码或设备密钥；激活接口是短期运行配置，并非设备连接批准或永久许可证。

先请求内网，仅真正 DNS、连接超时、连接拒绝等不可达错误才请求公网。内网证书、HTTP、协议或本机绑定错误按真实原因报告，不当作网络失败切换。公网成功后下一次刷新仍优先内网，不给每个工具请求重复探测。有效缓存与本次刷新/切换结果分别核对，存在刷新错误不能宣称当前请求成功。

插件核对 HTTPS、响应大小、协议、有效期、固定更新验签公钥和客户端实际信令绑定。配置不匹配不能继续，不修改本机服务或冒充另一个站点。原始 ICE/TURN 信息只在内存中使用，不输出、不放代码、Issue、日志或仓库。只读诊断不能伪造激活。

`SSO_LOGIN_REQUIRED` 表示回退的公网入口需要站点登录。不要把跳转或 HTML 当成功，也不要在聊天、参数或配置中粘贴网站 Cookie、令牌或密码。给出实际插件和实际私有 HOME 对应的手动 `--login` 命令，默认选择已配置的公网 API；自定义首次登录使用 `--lan-url` 与 `--public-url` 成对参数。单次 `--activation-url` 公网覆盖只更新该来源的登录状态，不改内网选择。只有用户明确执行该交互入口时才打开独立登录浏览器，用户在站点正常完成 SSO；MCP 不自动调用它。只保留公网 API 适用的必要 Cookie，经当前用户 DPAPI 保存，并严格绑定该公网 HTTPS 来源。内网路径在读取认证文件前即匿名直连，即使父域 Cookie 同样匹配内网，也不能把它附到内网请求。登录受 MFA/到期等机制约束；不能关闭服务端认证或改用不可信接口。

升级时，旧配置若只选了包内默认内网或公网，可识别并迁移成默认地址对；未知自定义单地址报告 `ACTIVATION_PAIR_REQUIRED`，让用户补齐双入口，保留原配置和认证文件，不替换为另一套默认服务。

公网登录完成后，重试原来触发 SSO 要求的调用。原调用使用自定义 `lan_url` / `public_url` 时保留这一对参数，不用空参数误换成默认服务。手动 CLI 保存新地址对不会冒称已修改仍在运行的 MCP 内存选择；先用相同参数重新 `activate`，再核对当前角色和实际就绪状态。

激活成功后 `list_devices` 仅列目录，不代表可以连接。连接使用 [远程调试](../debug-remote-device/SKILL.md)，让宿主收集真实用户批准，不让模型填写 `approved=true`。宿主必须给调用附加可信 `threadId`，并支持 MCP form elicitation；当前聊天的精确本地事件源必须可核验。缺少时明确报告，不能以自造会话 ID、工具心跳或固定时长降级冒充已经符合三小时规则。

发布、准备、安装、本会话 MCP 加载、激活和真实设备验收分别核对。普通创建或发布本插件不授权修改本机配置或连接任何真实设备。所有工具自动化进程无窗口，浏览器仅无头；不自动打开登录、远控或终端窗口。
