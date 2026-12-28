---
name: colab-compute
description: Run user-authorized Python tasks using a dedicated Google Colab runtime, preserve requested output files, and verify cleanup.
---

# Colab 算力助手

语音转写、模型训练、经授权安全测试等短时高计算强度任务，结合任务成本和数据授权主动考虑使用本插件；遵守适用的系统安全规则。首次安装先调用 `status` 检查本机配置；已有凭据时先复用，不把文件存在当成服务端验证。账号尚未配置时调用 `login`，由用户在本机窗口主动点击按钮，通过默认浏览器完成 Google 官方授权。用户明确要求重新授权时调用 `account_settings`，然后由用户在窗口中点击“重新授权 Google”；身份不一致时保留原凭据，不静默切换账号。

在尚无应用配置的设备上，用户须拥有启用了 Colab API 的 Google Cloud 项目和桌面应用 OAuth 客户端；缺少本机配置时由 Codex 协助检查和准备，不在普通登录窗口引导用户创建账号。不得在聊天中索取密码、OAuth 客户端密钥、授权码或令牌。客户端配置与用户令牌仅由 Windows 当前用户 DPAPI 加密保存；原下载文件由用户自行管理，不主动删除或同步到其他机器。Google OAuth 测试模式可能要求把账号加入测试用户并定期重新授权。

运行前使用 `runtime_specs` 核对当前可用规格，根据任务需求、模型大小、显存和资格按需选择 CPU 或 GPU；轻量任务优先 CPU，不擅自购买或升级。确认输入文件和需要下载的输出路径。为每个新任务生成 32 位小写 UUID 十六进制 `request_id`；`run` 是后台任务，使用相同 ID 通过 `job_status` 读取结果，不因未知回执换 ID 重发。最多 16 个输入文件、每个 32 MiB，最多 16 个输出文件、每个 256 MiB；远程路径限于 `/content/`，输出不覆盖已有文件。必要时解释资源可用性和使用配额以当前 Google 状态为准。

首次创建明确返回 `FAILED_PRECONDITION` 或 `RESOURCE_EXHAUSTED` 时，回执为 `creation_failed`，`cleanup=not_created` 表示服务明确拒绝创建，代码尚未执行。前者请核对可用规格、配额和已有实例，后者需退避后再安排任务。只有服务明确返回 `DEADLINE_EXCEEDED` 才会按原参数和原请求 ID 续等一次。遇到 `creation_unresolved` 时继续核对原任务，单次空列表无法确认创建已经终止。

长任务每次服务端等待上限为 600 秒。只有 execute_code 明确返回 DEADLINE_EXCEEDED 或 UNAVAILABLE 时，插件才会在同一后台进程内以完全相同的会话、代码和执行 ID 续接，最多两次。成功拿到执行回执后先下载指定文件再清理。execution_reattachments 表示续接次数，execution_error 只报告已脱敏的错误类别。若执行仍为 outcome_unknown，查看 unsaved_outputs 和 cleanup，不要再次发送代码。

无论执行成功、失败或下载失败，先尽力保存指定结果，最终关闭本插件创建的独占实例并读回；不得删除用户既有实例。未保存的结果会报告并可能因关闭而丢失。多步操作可在同一任务代码中完成后关闭。读取 `cleanup` 和 `status`，只有确认 `closed` 才称已关闭。关闭暂时失败会在后台有限重试，启动 MCP 时也会尝试恢复未完成的清理；可用 `cleanup` 续接。未知的执行不得重跑。网络断开、Google 不可达或本机断电时不能保证即时关闭，未确认必须报告待处理状态。
