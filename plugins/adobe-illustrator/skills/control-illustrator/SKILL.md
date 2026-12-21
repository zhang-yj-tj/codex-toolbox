---
name: control-illustrator
description: Control Adobe illustrator through the reviewed MCP and native panel for 矢量路径、对象、文字、画板、颜色和导出；CEP 面板实验接入 Use for matching creative tasks, connection checks and explicitly requested setup.
---

# Illustrator · 矢量与画板控制

## 安装与连接

自动选择不意味着自动安装。市场导入/列目录不改本机；用户明确要求安装/更新本插件后才运行插件根 main.py prepare，然后 main.py panel。默认双击 main.py 有状态/准备/所选面板按钮。仅此包的离线校验运行环境和所选面板，不调用上游批量安装器、不注册其他客户端、不安装其他 Adobe 桥接。

Windows x64；Node 包要求已有 Node.js 22.12+，可在 prepare 进程用 ADOBE_MCP_NODE 指向已有 node.exe，路径存私有准备回执供后续 MCP 复用。Illustrator 要求 Python 3.12 x64，完整轮包离线带哈希安装到私有 venv。运行 main.py status 检查 prepared；MCP 启动不下载/安装。TOOLBOX_HOME 可指定工具库私有目录；包原件不被修改。

CEP panel 命令只安装当前面板、保留旧目录备份和 AI connection.json，必要时设置当前用户对应 CSXS 的 PlayerDebugMode=1（启用该 CEP 代际的未签名面板）。AE 保留签名，不改此项。安装后重启目标宿主并从扩展菜单打开面板。PS 返回 UXP manifest 给用户在 Developer Tool 载入并手势授权目录。Adobe 必需设置/认证和 Codex/OS 审批仍由平台决定。

读取此包 mcp.json 后使用已加载 MCP 的 tools/list 与连接/状态工具，不猜工具参数。尚未准备、缺少桥接、宿主忙/版本不兼容要准确说明；prepared、面板文件存在、Codex 注册、宿主真实连接和成功执行分别核验。不要在声称连接成功前只看进程。

## 执行规则

- AI-FILE-01：用户明确要求保存或覆盖具体文件时直接执行；未授权覆盖或丢弃未保存内容先展示影响等确认。PDF/SVG 必须已有保存原文件；这是技术前提，不能伪造已保存。
- overwrite=fail/version/replace 按实际授权选择，不默认 replace。证据检查的 caller 判断由模型核验，不额外要求人工点一次批准；不能伪造视觉证据。
- 优先类型化路径/对象工具，必要脚本遵守 ExtendScript/ES3。读文档/选择及截图，修改后读回。连接配置保留，默认回环 WebSocket 8081；此包 --embedded 随 stdio 管理生命周期，不启动共享后台服务。


## 第三方插件直接调用

先用 `illustrator_plugin_list` 查询同宿主 CEP 扩展与登记的厂商协议。仅调用已核实厂商支持并按插件 README 配置的 operation。用 `illustrator_plugin_invoke` 提交 JSON payload 与稳定唯一的 jobId，按具体厂商文档绑定文档、确认用户授权的业务对象和动作；`acknowledged` 表示收到并核对厂商回执，仍须独立读回业务状态。APPLICATION 广播可能被其他扩展观察，禁止传递凭据或敏感素材。仅明确要求显示时调用 `illustrator_plugin_show`；纯 UI 且无协议的扩展按 unsupported 报告。未知、超时先用原 jobId 查询 `illustrator_job_status` 并核对实际状态，禁止自动切脚本、换 ID 重试或重复开面板。明确授权的已登记原生 .aip selector 可独立用 `illustrator_plugin_send_script_message` 脚本兜底，仍沿用已有文档绑定、文件保护及执行权限。

遵从用户任务范围。超时先只读核对已有结果和目标，不盲目重放修改；遇到无法判断的部分汇报。此实验接入未通过真实 Adobe 版本验收；详情见插件根 IMPORT_REVIEW.md，原包 vendor/source.zip 仅为证据归档，不是可加载 Skill。
