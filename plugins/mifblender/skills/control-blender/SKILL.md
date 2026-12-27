---
name: control-blender
description: Control Blender through MifBlender for modeling, materials, shader and geometry nodes, rigging, animation, simulation, lighting and rendering. Inspect and verify scene results, or set up this connector after an explicit installation request.
---

## 动画格式下的静帧写出

使用 `bl_render_still` 且 `write_still=true` 前，先用 `bl_render_info` 读回场景输出格式及相关颜色、视频编码设置。若 `fileFormat` 为 `FFMPEG`，Blender 不能用该动画格式写单张图片：记录原设置，通过 `bl_set_render_settings` 临时切换到所需静帧格式（如 `file_format='PNG'`），再渲染并检查 `wroteFile`、文件和实际画面。无论渲染成功或失败，都按已读取的原值恢复格式与受影响设置，再用 `bl_render_info` 核对；恢复不完整时明确报告，不擅自保存场景。遇到错误先读回实际状态，不盲目重放写文件操作。其他视频格式是否兼容按当前 Blender 实测判断，不把文件扩展名当成输出格式。

# MifBlender · Blender 参数控制

这是原创接入 Skill；官方 MifBlender 1.5.5 原包保持不变。入口 ENTRY 为本 Skill 的 `../../main.py`。允许按任务自动选择，普通建模、材质、节点、动画和渲染不增加例行确认。

## 安装引导（仅在用户已要求安装/更新时）

市场导入、查询及使用帮助不授权安装。先执行 `python -B ENTRY status` 和 `python -B ENTRY plan`；本版依赖 Windows x64、Python 3.12，以及已有 Blender（上游声明支持 3.6–5.3）。缺少环境时如实报告，不自动升级系统 Python 或安装其他软件。

确定目标 blender.exe：复用用户指定的路径；有多个且无法确定时询问选择，这是必要输入。运行 `python -B ENTRY plan --blender ABSOLUTE_BLENDER_EXE` 检查计划，然后在同一已授权安装任务中执行 `python -B ENTRY prepare --blender ABSOLUTE_BLENDER_EXE`。使用管理器现有 TOOLBOX_HOME；自定义 HOME 时向 ENTRY 传递相同的 `--home`，并通过宿主支持的环境设置为该 MCP 提供 TOOLBOX_HOME，不编辑 Codex 缓存。

prepare 在工具库数据目录创建独立 venv，按含哈希的锁文件从官方 PyPI 获取未修改的原包和依赖，再调用官方 setup 的 `--no-clients --blender PATH --yes`，不改写任何 AI 客户端配置。已明确要求且目标明确后不重复 Continue 确认。Blender 正在运行时上游会拒绝，报告原因，不强制关闭进程。检查通过也不等于实时场景验收：打开 Blender，确认 MifBridge 监听，再在新 Codex 会话实际调用状态工具。MCP 启动本身不下载或安装依赖。

## 操作与验证

1. 默认只列出 `find_tools`、`mif_call`、`run_python`，不是功能缺失。用 `mif_call('bl_status', {})` 确认实际 Blender、版本和打开的文件，用 `bl_scene_info` / `bl_list_objects` 读取已有内容。
2. 先用 `find_tools` 查找任务对应的 Blender 工具。调用 `mif_call('mif_help', {'tool': TOOL_NAME})` 与 `mif_call('bl_describe_op', {'op': OP_NAME})` 获取实际参数及限制，不猜参数或跨版本节点 socket 标识。
3. 在会话首次进行建模、材质/烘焙、几何节点、骨骼、动画、模拟、灯光、渲染或导出等领域前，调用 `mif_call('bl_book', {'query': TASK})` 读取原包本地书籍的相关章节。无需审批；市场不复制或修改上游书籍和 Skills。
4. 优先使用带参数检查和读回的 `bl_` 工具。仅当专用工具确实不覆盖时用 `run_python(app='blender', code=...)`；它运行于 Blender 进程，拥有该进程的文件/执行权限，不是沙箱。遵守既有 Allow run_python 偏好，不能用 Python 绕过生成式关闭、文件范围、操作上限或下列授权要求。
5. 先后依赖结果的步骤分别调用；已知的独立操作可用 `bl_batch`，读取每步结果。`error` 表示失败，即使同时返回 ok。读回目标参数，必要时渲染并检查局部细节。超时先查 `bl_call_log`、`bl_status` 及目标实际状态，再决定是否重试，避免重复创建或导出。

## 所有者决定的边界

- **MIF-MODE-01：本插件固定禁用生成式。** 启动器每次强制 `MIF_GENERATIVE=off`、`MIF_ALLOW_GENERATIVE=0`。不询问每个项目是否启用、不调用 ComfyUI/模型生成，不通过 Python 或改环境绕过。工具名含 generate 不必然是生成式：Rigify 等常规程序化 Blender 操作可以使用。此设置不改变其他客户端或 Blender 全局偏好，不声称能阻止任意 Python 做任何事。
- **MIF-PROJECT-01：更改项目操作上限 change_cap 或既有 roadmap 前，需要用户明确要求；否则说明变更并等待确认。** 预览、参数校验、读回本身不是人工确认；不要通过拆分或脚本绕过既定限制。仅对 Blender 调用 `mif_project_mode(project='blender', ...)`。
- **MIF-DESTRUCTIVE-01 / MIF-OVERWRITE-01：** 清理孤立数据、删除对象、断开已链接节点接口、覆盖具体文件或丢弃未保存内容，已有明确对象与操作授权时先说明影响、再按上游真实 confirm/overwrite/previewId 参数执行，无需重复确认。授权范围不明或未授权时，展示对象及影响并等待确认。普通“优化/整理”不授权删除、覆盖或丢弃；不得自己填写虚构的用户同意。保留预览、作用范围检查和读回；磁盘文件写入不能靠 Blender Undo 恢复。
- **MIF-WRITE-ROOT-01：** 写入范围遵守官方项目/临时/允许目录校验。用户明确指定输出目录时，可以将该具体目录追加到现有允许列表，保留其他条目；先读取并核对，不改成磁盘根目录或全用户目录，不覆盖损坏配置。未明确指定目录时，展示拟加入的目录并等待确认。配置位置由原包拒绝结果中的 setting 或 `MIF_WRITE_ROOTS_FILE` 确定，不猜配置路径；不能通过 Python 绕过拒绝。

此接入只编排 Blender；原包仍含其他后端，不将本 Skill 的范围限制说成服务端技术隔离。不要激活其他编辑器或预览后端。账号认证、令牌、宿主执行审批和 OS 权限仍由其自身机制执行；令牌不写公开包、不打印。

完成时区分：市场发布、插件安装、独立环境准备、Blender 插件静态检查、真实 Blender 操作及本会话 MCP 加载。提供实际读回与未验证部分。

## 多聊天并行与占用续接

若任务需要打开 Blender，先查本聊天窗口和 bl_status。桥接未就绪且需要启动时，用 windows-cowork 的 find_apps 查明 Blender，再用 launch_app 的 app_name 或经核验路径在本聊天后台启动，读回窗口和 bl_status。已有任务占用时等待，禁止抢占用户活动窗口。共享同一工具库目录的进程按单次场景调用排队，find_tools 可并行。state=waiting 且 dispatched=false 时按 retry_after_ms 等待，自行读回场景后续接原调用。调用之间可能切换工程，临时设置恢复前须核对文件和当前值，涉及连续写操作时用受支持的单次批处理。写入结果未知时先查 bl_call_log 和实际场景。
