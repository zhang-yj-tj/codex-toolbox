# Animate · 时间轴与绘图控制（实验版）

文档、时间轴、帧、矢量绘图、元件和导出；CEP/JSFL 实验接入。市场版本 0.2.0，上游 1.0.0。

双击 main.py 检查状态、准备离线环境和安装当前面板；MCP 的常规启动不安装。安装条件、权限与具体调用流程见 [接入 Skill](skills/control-animate/SKILL.md)，导入决定及验收限制见 [IMPORT_REVIEW.md](IMPORT_REVIEW.md)。Windows x64；Node22.12+，AI 使用 Python3.12。

只发布入市场不改本机。上游原包、运行载荷、许可证随包分发；版本摘要见 UPSTREAM.json。

新版扩展调用优先使用 CEP 面板的扩展枚举、显式打开及已登记厂商 JSON 事件协议；另有旧 SWF 公开回调与厂商本地 JSFL 后备。见 [第三方扩展接口](DIRECT_EXTENSIONS.md)。
