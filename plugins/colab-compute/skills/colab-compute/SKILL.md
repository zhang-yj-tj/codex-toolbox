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

声明 `outputs` 时，普通 Python 任务默认在同一次执行末尾自动生成完成清单。请在代码结束前等待写入进程退出并关闭所有结果文件。末尾表达式需要显示时请用 print。使用整单元魔法命令或要求原样执行且无需断线回收时，显式传入 `recover_on_disconnect=false`。无输出时默认原样执行。每个请求沿用首次提交时的行为。

要自行选择交付时点，显式传入 `recover_on_disconnect=true`。此时插件原样提交代码，由任务在目标文件全部关闭并确定可交付后自行原子发布完成清单。两种清单模式均采用本次唯一的 `request_id`（32 位小写十六进制 UUID）作为清单 ID，目标固定为 `/content/codex-done-<request_id>.json`，输入输出均不得占用该路径。按 outputs 原顺序列出 1 到 16 个互异的远端文件，每个最多 256 MiB。清单限 16 KiB UTF-8，格式为 `{"id":"<request_id>","files":[{"remote":"/content/result.txt","bytes":3,"sha256":"<64位小写十六进制摘要>"}]}`，仅含这些字段，无本机目标路径。自写示例：

```python
import hashlib, json, os
from pathlib import Path

# job_id 使用调用 run 时预先生成的同一个 request_id。paths 按 outputs 声明顺序填写。
files = []
for path in paths:
    with Path(path).open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    files.append({'remote': path, 'bytes': Path(path).stat().st_size, 'sha256': digest})
marker = Path('/content') / f'codex-done-{job_id}.json'
temporary = marker.with_suffix('.part')
temporary.write_text(json.dumps({'id': job_id, 'files': files}), encoding='utf-8')
os.replace(temporary, marker)
```

执行回执未知时，自动或自写清单的任务在原实例关闭前最多留出 300 秒只读核对清单及下载。只读取原先声明的目标文件。清单、大小和 SHA-256 均匹配后才发布到本地目标。已核验的文件见 files，全部保存时 output_recovery 为 verified。该标记由任务代码产生，仅证明文件与所声明内容一致。执行状态仍为 outcome_unknown，无法推断后续代码是否成功。若清单缺失、非法或下载失败，核对 unsaved_outputs 和 cleanup。

创建回执丢失时，creation_error 和 creation_wait_error 可记录首次和续等的脱敏错误类别。cleanup 会查列表，再按原实例名称查询。runtime_observation 为 absent_from_list 表示列表未见该实例，not_found_now 表示精确查询明确返回 NOT_FOUND。两者均需另查 Google 操作记录。只有完整分页后找到唯一精确匹配原实例名的创建操作，且该操作已终止、明确拒绝、无成功响应时，才能据此记录 not_created。此时 job_status 返回 creation_failed、服务错误类别和 operation，原加密回执仍保留。无证据或记录冲突时保留 creation_unresolved。只在确认原实例存在时才删除并核对。

无论执行成功、失败或下载失败，先尽力保存指定结果，最终关闭本插件创建的独占实例并读回；不得删除用户既有实例。未保存的结果会报告并可能因关闭而丢失。多步操作可在同一任务代码中完成后关闭。读取 `cleanup` 和 `status`，只有确认 `closed` 才称已关闭。关闭暂时失败会在后台有限重试，启动 MCP 时也会尝试恢复未完成的清理；可用 `cleanup` 续接。未知的执行不得重跑。网络断开、Google 不可达或本机断电时不能保证即时关闭，未确认必须报告待处理状态。
