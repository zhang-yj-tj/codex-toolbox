---
name: control-animate
description: Control Adobe animate through the reviewed MCP and native panel for 文档、时间轴、帧、矢量绘图、元件和导出；CEP/JSFL 实验接入 Use for matching creative tasks, connection checks and explicitly requested setup.
---

# Animate · 时间轴与绘图控制

## 安装与连接

自动选择不意味着自动安装。市场导入/列目录不改本机；用户明确要求安装/更新本插件后才运行插件根 main.py prepare，然后 main.py panel。默认双击 main.py 有状态/准备/所选面板按钮。仅此包的离线校验运行环境和所选面板，不调用上游批量安装器、不注册其他客户端、不安装其他 Adobe 桥接。

Windows x64；Node 包要求已有 Node.js 22.12+，可在 prepare 进程用 ADOBE_MCP_NODE 指向已有 node.exe，路径存私有准备回执供后续 MCP 复用。Illustrator 要求 Python 3.12 x64，完整轮包离线带哈希安装到私有 venv。运行 main.py status 检查 prepared；MCP 启动不下载/安装。TOOLBOX_HOME 可指定工具库私有目录；包原件不被修改。

CEP panel 命令只安装当前面板、保留旧目录备份和 AI connection.json，必要时设置当前用户对应 CSXS 的 PlayerDebugMode=1（启用该 CEP 代际的未签名面板）。AE 保留签名，不改此项。安装后重启目标宿主并从扩展菜单打开面板。PS 返回 UXP manifest 给用户在 Developer Tool 载入并手势授权目录。Adobe 必需设置/认证和 Codex/OS 审批仍由平台决定。

读取此包 mcp.json 后使用已加载 MCP 的 tools/list 与连接/状态工具，不猜工具参数。尚未准备、缺少桥接、宿主忙/版本不兼容要准确说明；prepared、面板文件存在、Codex 注册、宿主真实连接和成功执行分别核验。不要在声称连接成功前只看进程。

## 执行规则

- 已追踪固定工具 schema→文件队列→JSFL 分发，未发现单独的包内人工审批等待点；普通已授权绘图不加总审批。
- 文档、帧、选择、图形、元件和导出优先用类型化工具。只用宿主支持的 ES3 JSFL；不将现代 JS/Node 代码直接发给 JSFL。
- 明确授权具体删除、覆盖或丢弃对象后执行；其他破坏性动作先列出影响等确认。这是用户通用数据保护要求，不是额外普通绘图审批。宿主文件/导出/未保存文档必要窗口仍保留。
- 队列使用用户 Documents/animate-mcp-bridge；先读连接和文档状态。超时先查队列/结果，不自动重发修改。

遵从用户任务范围。超时先只读核对已有结果和目标，不盲目重放修改；遇到无法判断的部分汇报。此实验接入未通过真实 Adobe 版本验收；详情见插件根 IMPORT_REVIEW.md，原包 vendor/source.zip 仅为证据归档，不是可加载 Skill。
