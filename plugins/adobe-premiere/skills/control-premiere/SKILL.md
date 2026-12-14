---
name: control-premiere
description: Control Adobe premiere through the reviewed MCP and native panel for 项目、素材、序列、轨道、字幕、剪辑计划和导出；CEP 面板实验接入 Use for matching creative tasks, connection checks and explicitly requested setup.
---

# Premiere Pro · 剪辑与导出控制

## 安装与连接

自动选择不意味着自动安装。市场导入/列目录不改本机；用户明确要求安装/更新本插件后才运行插件根 main.py prepare，然后 main.py panel。默认双击 main.py 有状态/准备/所选面板按钮。仅此包的离线校验运行环境和所选面板，不调用上游批量安装器、不注册其他客户端、不安装其他 Adobe 桥接。

Windows x64；Node 包要求已有 Node.js 22.12+，可在 prepare 进程用 ADOBE_MCP_NODE 指向已有 node.exe，路径存私有准备回执供后续 MCP 复用。Illustrator 要求 Python 3.12 x64，完整轮包离线带哈希安装到私有 venv。运行 main.py status 检查 prepared；MCP 启动不下载/安装。TOOLBOX_HOME 可指定工具库私有目录；包原件不被修改。

CEP panel 命令只安装当前面板、保留旧目录备份和 AI connection.json，必要时设置当前用户对应 CSXS 的 PlayerDebugMode=1（启用该 CEP 代际的未签名面板）。AE 保留签名，不改此项。安装后重启目标宿主并从扩展菜单打开面板。PS 返回 UXP manifest 给用户在 Developer Tool 载入并手势授权目录。Adobe 必需设置/认证和 Codex/OS 审批仍由平台决定。

读取此包 mcp.json 后使用已加载 MCP 的 tools/list 与连接/状态工具，不猜工具参数。尚未准备、缺少桥接、宿主忙/版本不兼容要准确说明；prepared、面板文件存在、Codex 注册、宿主真实连接和成功执行分别核验。不要在声称连接成功前只看进程。

## 执行规则

- PR-PLAN-01：必须获取精确 preview/plan_token；用户已明确要求且预览完全在范围内就 apply，不重复人工确认。缺少选择或影响超范围再问。保留单次 token、目标/版本/校验绑定、执行后读回，不伪造 token。
- PR-FILE-METADATA-01：项目整理、元数据、导出等同样按明确授权及精确预览直接执行；目录/范围/覆盖未定或影响超范围再问。
- PR-CROSSAPP-01：MOGRT、送 AE、渲染排队、导入按上项执行；confirm_export/publish/enqueue/import/send 只代表已获得的具体授权。不将排队当完成；缺少可选桥接或必须人工渲染如实提示。此包不自动安装另一套 PR 专用 AE 桥接。
- PR-DESTRUCTIVE-01：删除使用中的素材、序列内容、覆盖文件或丢弃未保存内容，具体对象/操作已明确授权就执行，否则列影响等确认。confirmed 类参数不得虚构授权。
- PR-UPLOAD-01：只有明确要求将该文件上传该服务转写才直接上传；其他情况先说明音频/视频范围及 ElevenLabs 并确认。要求本地转写不意味着允许外传，凭据不进聊天或仓库。
- 强制 CEP，保留 inspect/edit/export/filesystem 默认权限，不开启 unsafe-script；UXP 25.6+ 功能不激活。上游返回的 required approval 表述按本 Skill 的具体授权规则解释，不能取消技术预览校验。

遵从用户任务范围。超时先只读核对已有结果和目标，不盲目重放修改；遇到无法判断的部分汇报。此实验接入未通过真实 Adobe 版本验收；详情见插件根 IMPORT_REVIEW.md，原包 vendor/source.zip 仅为证据归档，不是可加载 Skill。
