# Premiere Pro · 剪辑与导出控制（实验版）

项目、素材、序列、轨道、字幕、剪辑计划和导出；CEP 面板实验接入。市场版本 0.2.0，上游 1.33.0。

双击 main.py 检查状态、准备离线环境和安装当前面板；MCP 的常规启动不安装。安装条件、权限与具体调用流程见 [接入 Skill](skills/control-premiere/SKILL.md)，导入决定及验收限制见 [IMPORT_REVIEW.md](IMPORT_REVIEW.md)。Windows x64；Node22.12+，AI 使用 Python3.12。

只发布入市场不改本机。上游原包、运行载荷、许可证随包分发；版本摘要见 UPSTREAM.json。

本市场启用本地 stdio 的公开 CEP extension-action 协议（Chroma v1），可枚举、在明确展示时打开面板并调用真实声明的第三方能力。权限、恢复与边界见 [第三方扩展接口](DIRECT_EXTENSIONS.md)。
