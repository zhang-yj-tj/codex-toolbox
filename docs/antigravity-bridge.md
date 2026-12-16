# 反重力协作中枢 0.1.0

## 交付与架构

本地 Codex 插件，由独立 stdio MCP、两份允许自动选择的 Skill、Python 标准库适配器及原生 Tk 登录窗口组成。Python 3.11+ 与官方 agy CLI 是运行前提；不引入额外模型 API、第三方付费服务、Node 框架或常驻轮询服务。入口为插件根 main.py，双击打开窗口；MCP 通过同一入口启动。

数据流：用户原文及任务文件 → Codex 判断分流 → 共享 input 与交接清单 → 有界异步官方 CLI 会话 → 逐轮 output、公开回应及工具事件 → Codex 检查实际交付并整合。默认共享目录为 D:/Codex/Shared/Antigravity，有其他需求可在窗口设置；没有 D 盘时使用用户 Documents。原项目不直接交给反重力写回。

14 个 MCP 工具覆盖健康、登录、额度、原生插件管理、分流、文件交接、启动/继续/状态/评估/取消，以及本 Codex 窗口临时禁用。任务使用独立 conversation ID，自动、新建或复用由 Codex 决定，不使用全局 continue。安装引导运行 setup 创建目录并打开官方登录管理；宿主未运行引导时首次使用补做，manifest 声明本身不能证明自动弹窗已执行。

登录由官方浏览器 OAuth 完成，复用官方 CLI 的既有状态；插件不接收密码，不复制 Cookie/Token，不改全局模型配置。不因开发测试安装客户端插件、退出登录或替换账号。

## 候选项目与选择

参考源码已固定提交，实际阅读范围及未覆盖范围见 [UPSTREAM.json](../plugins/antigravity-bridge/UPSTREAM.json)。三者均为 MIT，本包没有复制它们的代码或执行其安装器。

| 项目 | 可取之处 | 本次取舍 |
|---|---|---|
| [black-gravity](https://github.com/Zythenth/black-gravity/tree/b93b56fa1d3030d5b911714c132c7260048375b4) | 隔离任务、流解析、额度与受控整合 | Node 24 及较大实现；本需求采用较小的标准库接入层 |
| [codex-antigravity-bridge](https://github.com/Common-ka/codex-antigravity-bridge/tree/0b89e37eb35d33a1aea8b7d9b0212da0e407ec8a) | Windows CLI/PTY 桥接 | 本机官方流式 stdin 已工作，无需 pywinpty 或临时修改全局模型设置 |
| [antigravity-codex-mcp](https://github.com/ustc-fyk/antigravity-codex-mcp/tree/bf04bd3534804da5f0daaf6d08f5b9d63ea60f13) | MCP 封装和项目控制 | 显式项目启用等流程与本次自动协作目标不同，不整体引入 |

接口依据官方 [headless](https://antigravity.google/docs/cli/headless/)、[modes](https://antigravity.google/docs/cli/modes/)、[usage](https://antigravity.google/docs/cli/commands/usage/) 和 [permissions](https://antigravity.google/docs/permissions/)。使用 stream-json stdin 用户事件，不同时附加 print 提示。媒体通过共享路径由反重力实际 read_file 读取，不只传文件名后推测内容。

## 分流和停止条件

前端、艺术/图像/Blender 等视觉多模态工作、正式论文/报告/Word/PPT、重大变更的视觉验收以及用户明确要求的协作交给反重力；简单问答、后端与架构、普通作业生成文档及轻量格式工作留在 Codex。输入包含音频或视频时，由反重力读取并返回任务需要的结果。是否重视表达和视觉比文件扩展名更重要。

保留用户完整原文与后续修正，另附简洁目标及实测反馈。歧义理解不同优先采用反重力理解；明确用户约束及平台权限继续生效。不给创作内容套严苛模板，可以约束文件格式、输出位置和必要交付结构。

每轮后须检查文件或实际回应，记录具体效果。连续两轮无改善、退步或阻塞即硬停；相同内容及文件重复返回会自动计入。换 request ID、目标描述或对话不能重置同一请求的停止条件。另有单轮600秒、空闲120秒、总任务2小时及8轮上限；超时或取消只清理本插件拥有的进程树。

真实额度按模型组和窗口计算：低于30%通知并继续，不等待用户选择；只有用户明确原话才临时禁用当前 Codex 窗口，其他窗口默认启用。适用额度为0或 CLI 实际报告耗尽时停止。查询失败标记 unknown，不伪造余额，不自动购买、上传付费服务或切 API 兜底。

## 文件、权限与重复操作

共享 input 复制文件并核验摘要，拒绝符号链接、junction、凭据目录和超限输入。输出逐轮独立保存并生成真实文件清单；保留原件，反重力交付不等于已经改好原项目。状态原子写入，工作流与原文绑定，请求 ID 去重；原生插件写操作先后读回，响应丢失时核对实际状态，未知结果不盲目重发。

当前实测 Windows 环境不支持官方 auto 沙箱，使用 accept-edits 和会话内精确文件、命令及 MCP 工具权限。Codex 可按原任务配置必要能力，不额外要求用户批准委派；Deny 和组织限制不能绕过。共享目录不是 OS 沙箱，不使用 skip-permissions 或全局命令通配。

实际发现 CLI 可能退出0、报告 SUCCESS，却因 headless 无法询问 command 权限而 auto-denied，完全没有产出。本包将其识别为 needs_capability；Codex 可在原授权内提供精确命令后继续，仍计入两轮无改善限制。返回的是公开工具事件和实际文件路径，不保存隐藏思考。

完整人工断点与技术停止条件见 [最终包审查](../plugins/antigravity-bridge/IMPORT_REVIEW.md)：委派无新增人工审批；官方认证仍需用户操作；插件管理依用户明确目标执行；额度与进展停止不是审批门槛。

## 2026-12-16 验证

- 全仓 Windows 回归261项，通过259项，跳过2项：真实 Codex 安装未授权，Windows 非特权符号链接夹具不可用。新插件20项覆盖独立 MCP、真实异步 worker、共享原文、幂等、会话隔离、两轮硬停、额度、超时/取消、进程树清理、插件写入读回和隐藏 Tk 窗口。
- 官方 agy CLI 1.5.29：真实登录状态复用、JSON 额度和原生插件列表读取通过；未退出账号或强制重登。
- 真实共享文本任务：合成中文输入由反重力读入，输出复制文件的 SHA-256 与输入完全一致；精确命令权限补充后的真实调用完成。
- 真实媒体任务：反重力读取合成 MP4 和 WAV，正确辨认2秒视频先红后蓝、2秒非语音纯音先低后高；实际提取两张帧图并写出观察文件，独立核对图像像素。文件格式及真实读取均有工具事件和产物证据，不以模拟响应替代。
- 新包入口错误提示补强后，再运行相关20项检查；目录锁定、市场校验、Skill 自动选择与便携包检查随最终提交执行。

没有测试新账号 OAuth、人为安装/卸载真实 AGY 插件或真实已安装 Skill 点名执行，也没有安装本 Codex 插件、修改客户端配置，或验收 Blender、真实论文/PPT 的视觉效果。原生写接口及丢响应处理已由隔离夹具覆盖；不能把它们描述成生产安装验收。真实模型测试使用已有官方账号额度，未引入第三方收费内容。
