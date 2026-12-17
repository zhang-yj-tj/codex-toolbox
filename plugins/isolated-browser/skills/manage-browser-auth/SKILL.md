---
name: manage-browser-auth
description: Set up the isolated browser and let the user pair a browser profile they are authorized to use, manage login source metadata and encrypted cookie snapshots, and diagnose browser/Node readiness without extracting other users' credentials.
---

# 选择和管理登录来源

安装引导运行插件根main.py setup，或MCP setup打开本地设置窗口。ENTRY是本文件相对../../main.py。双击main.py也可打开。需要Python3.11+（含Tk）、Node20+及已有Chrome/Edge；Playwright固定原包随插件提供，校验后解包，不执行npm/pip安装器。本包只在Windows提供DPAPI登录模板；发布或开发不代表已安装，禁止为测试操作真实个人配置。

首次在有权使用的目标浏览器配置中安装extension目录的扩展，在本地窗口给来源命名、创建配对资料，再粘贴到该配置的扩展设置页并保存同步。插件不增加手动授权门，不逐次审批复制或导入。Chrome/Edge扩展管理的强制安装/权限手势仍由平台要求；网站自身认证照常。其他Windows用户需在其登录的浏览器中分别明确授权，不借管理员权限绕过其加密。Firefox来源包在extension-firefox中，实验版，长期使用需签名发布；不关闭签名或安全策略来安装。

配对密钥只显示在本地窗口并存入扩展私有存储；传输采用配对AES-GCM加密及HMAC接收端回执，不把密钥当HTTP凭据发送；快照由接收端当前Windows账号DPAPI加密。Cookie通过浏览器官方API读取，只同步所选配置/容器至127.0.0.1；没有公网服务、遥测或第三方收费接口。不让用户在聊天中粘贴密码、Cookie或配对资料。

首次选定后自动变化/周期同步；后续sync_source、新会话导入已有来源不逐次确认。auth_sources只列来源名称、数量、启用与最后同步时间。不同配置/容器分别配对，不能因电脑上存在配置就擅自全选或合并账号。窗口可停用来源；停用阻止新的同步/导入，保留旧数据及已运行的独立会话，不宣称撤销网站所有会话。扩展忘记配对也不删除旧快照。

仅在用户明确要求安装这个Codex插件或扩展时实施真实安装；普通制作/上架不安装本机副本。缺Node/浏览器时报告准确前提，不自动下载执行任意程序。凭据/DPAPI、网络及端口故障不当作密码失效，不清旧文件。首次宿主未执行onboarding时使用前补做，不把manifest声明当作已观察到弹窗。

浏览操作见[独立浏览器接口](../browse-isolated/SKILL.md)。已有登录不重问；实际网站仍可能因为Cookie以外状态、到期或设备策略要求重新认证，不能承诺所有浏览器和网站无条件通用。
