---
name: setup-remote-debug
description: Configure the user's chosen LHomeDesk activation API and verify prerequisites for SSH debugging and read-only screen assistance. Use for activation, installation onboarding and setup failures.
---

# 激活与准备远程调试

使用本插件 `health` 检查实际能力。需要 Windows、Python 3.11+、Node 20+、已安装的 Chrome 或 Edge、已运行的 LHomeDesk **完整版** 本机控制台。Lite 不能作为主控。不因缺少这些前提而自行安装或启动软件。

首次询问用户自己的可信激活 API 完整 HTTPS 地址，路径为 `/api/activation`，调用 `activate`。包中没有默认私人服务器、密码或设备密钥。后续沿用当前用户加密保存的选择。激活接口是短期运行配置，并非设备连接批准或永久许可证。

插件核对 HTTPS、响应大小、协议、有效期、固定更新验签公钥和客户端实际信令绑定。配置不匹配不能继续，不修改本机服务或冒充另一个站点。原始 ICE/TURN 信息只在内存中使用，不输出、不放代码、Issue、日志或仓库。只读诊断不能伪造激活。

`SSO_LOGIN_REQUIRED` 表示可信入口要求站点登录。不要把跳转或 HTML 当成功，也不要在聊天、参数或配置中粘贴网站 Cookie、令牌或密码。给出用户可手动运行的命令 `python -B <实际插件根>/main.py --login --activation-url <用户可信HTTPS地址>`。只有用户明确执行该交互入口时才打开独立登录浏览器，用户在站点正常完成 SSO；MCP 不自动调用它。只保留该 API 同站点的必要 Cookie，经当前用户 DPAPI 保存，后续正常 HTTPS 请求在有效期内复用。不会复制个人浏览器配置或把 SSO 提供者的 Cookie 发送给激活 API。登录受站点 MFA/到期等机制约束；不能关闭服务端认证或改用不可信接口。

激活成功后 `list_devices` 仅列目录，不代表可以连接。连接使用 [远程调试](../debug-remote-device/SKILL.md)，让宿主收集真实用户批准，不让模型填写 `approved=true`。宿主必须给调用附加可信 `threadId`，并支持 MCP form elicitation；当前聊天的精确本地事件源必须可核验。缺少时明确报告，不能以自造会话 ID、工具心跳或固定时长降级冒充已经符合三小时规则。

发布、准备、安装、本会话 MCP 加载、激活和真实设备验收分别核对。普通创建或发布本插件不授权修改本机配置或连接任何真实设备。所有工具自动化进程无窗口，浏览器仅无头；不自动打开登录、远控或终端窗口。
