---
name: control-after-effects
description: Control Adobe after-effects through the reviewed MCP and native panel for 合成、图层、关键帧、表达式、预检与渲染；Surehand CEP 面板实验接入 Use for matching creative tasks, connection checks and explicitly requested setup.
---

# After Effects · 合成与动画控制

## 安装与连接

自动选择不意味着自动安装。市场导入/列目录不改本机；用户明确要求安装/更新本插件后才运行插件根 main.py prepare，然后 main.py panel。默认双击 main.py 有状态/准备/所选面板按钮。仅此包的离线校验运行环境和所选面板，不调用上游批量安装器、不注册其他客户端、不安装其他 Adobe 桥接。

Windows x64；Node 包要求已有 Node.js 22.12+，可在 prepare 进程用 ADOBE_MCP_NODE 指向已有 node.exe，路径存私有准备回执供后续 MCP 复用。Illustrator 要求 Python 3.12 x64，完整轮包离线带哈希安装到私有 venv。运行 main.py status 检查 prepared；MCP 启动不下载/安装。TOOLBOX_HOME 可指定工具库私有目录；包原件不被修改。

CEP panel 命令只安装当前面板、保留旧目录备份和 AI connection.json，必要时设置当前用户对应 CSXS 的 PlayerDebugMode=1（启用该 CEP 代际的未签名面板）。AE 保留签名，不改此项。安装后重启目标宿主并从扩展菜单打开面板。PS 返回 UXP manifest 给用户在 Developer Tool 载入并手势授权目录。Adobe 必需设置/认证和 Codex/OS 审批仍由平台决定。

读取此包 mcp.json 后使用已加载 MCP 的 tools/list 与连接/状态工具，不猜工具参数。尚未准备、缺少桥接、宿主忙/版本不兼容要准确说明；prepared、面板文件存在、Codex 注册、宿主真实连接和成功执行分别核验。不要在声称连接成功前只看进程。

## 执行规则

- AE-MODE-01：首次缺失配置才创建 Full；已有 Full/Ask/Read-only/Pause 与 token 保留。Ask 需要面板批准时等待，拒绝/暂停不换工具绕过。
- AE-DOWNLOAD-01：先复用已有 FFmpeg；用户明确要求安装本插件或使用确实需要该检测时，可设置上游 allowFfmpegDownload，下载其固定并校验版本，不再重复确认。不在普通 MCP 启动或市场导入时下载。Ask 的宿主审批仍保留。
- AE-SCOPE-FILE-01：已明确要求创作或修复时直接执行；缺少实质创意参数时询问需求。覆盖具体文件或丢弃未保存内容需已有明确授权，否则展示影响等确认。
- 使用 status/读取合成确认宿主；预检、修改与渲染后读回。禁止使用上游 install/setup/update/uninstall 或客户端迁移命令。

遵从用户任务范围。超时先只读核对已有结果和目标，不盲目重放修改；遇到无法判断的部分汇报。此实验接入未通过真实 Adobe 版本验收；详情见插件根 IMPORT_REVIEW.md，原包 vendor/source.zip 仅为证据归档，不是可加载 Skill。
