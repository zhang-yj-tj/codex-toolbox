# Gemini TTS 0.2.0 本地适配审核

使用既有本地 gemini-tts 试听开发包，沿用 voice_catalog.py、gallery.py、MCP 协议及 MIT 授权的工具库 plugin-importer 后台交互宿主和后台 UI 入口。保留协议校验与公开样本。移除隔离浏览器依赖和 Studio 网页检查。新增凭据、音色库、API 请求、任务回执、WAV 校验和用户说明。自动选择已开启。

- G1 本包仅使用 Google AI Studio 的 API Key。首次缺少凭据或现有凭据明确被拒时，credentials.py 的 onboarding / setup 通过 interaction_launcher.py、background_ui.py 和核验后的 windows-cowork 提供本机遮罩窗，等待本人输入。环境变量或可解密密钥直接复用。官方身份、认证与项目权限由 Google 控制。
- G2 tts.py 的 receipt 仅在本次合成已有授权标记时发出请求。台词和风格会外发，费用未知。实际业务中用户明确请求该次合成即可，无逐次重复审批；充值、变更账单和超预算按用户决定。未知回执先查再操作。
- G3 无凭据的本地声音筛选与公开样本独立可用。动态列表与读取已有样本需项目授权。无音色创建、克隆、删除、开通计费和充值入口。
- 仓库开发 AGENTS.md 已覆盖 Python、后台交互、凭据与回执，无需增加通用开发规则。docs/templates/AGENTS.md 的插件速查已补充 gemini-tts 的触发场景、成本、认证和回执说明；不会自动覆盖本机全局规则。
- 验证范围为模拟 API、合成凭据、DPAPI、stdio 协议、目录和回执。真实 API、原生加载、安装与窗口验收以独立回执为准。
- 发布器初次敏感项扫描标记测试中的密钥参数和分页游标。经核对均为虚构测试数据；密钥参数改为空值、游标使用有说明的示例变量，保留拒绝密钥参数和分页编码测试，不修改扫描规则。
