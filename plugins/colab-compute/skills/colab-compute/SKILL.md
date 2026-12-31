---
name: colab-compute
description: Run user-authorized Python tasks using a dedicated Google Colab runtime, preserve requested output files, and verify cleanup.
---

# Colab 算力助手

语音转写、模型训练、经授权安全测试等短时高计算强度任务，结合任务成本和数据授权主动考虑使用本插件；遵守适用的系统安全规则。首次安装先调用 `status` 检查本机配置；已有凭据时先复用，不把文件存在当成服务端验证。账号尚未配置时调用 `login`，由用户在本机窗口主动点击按钮，通过默认浏览器完成 Google 官方授权。用户明确要求重新授权时调用 `account_settings`，然后由用户在窗口中点击“重新授权 Google”；身份不一致时保留原凭据，不静默切换账号。

在尚无应用配置的设备上，用户须拥有启用了 Colab API 的 Google Cloud 项目和桌面应用 OAuth 客户端；缺少本机配置时由 Codex 协助检查和准备，不在普通登录窗口引导用户创建账号。不得在聊天中索取密码、OAuth 客户端密钥、授权码或令牌。客户端配置与用户令牌仅由 Windows 当前用户 DPAPI 加密保存；原下载文件由用户自行管理，不主动删除或同步到其他机器。Google OAuth 测试模式可能要求把账号加入测试用户并定期重新授权。

运行前使用 `runtime_specs` 核对当前可用规格，根据任务需求、模型大小、显存和资格按需选择 CPU 或 GPU；轻量任务优先 CPU，不擅自购买或升级。确认输入文件和需要下载的输出路径。为每个新任务生成 32 位小写 UUID 十六进制 `request_id`；`run` 是后台任务，使用相同 ID 通过 `job_status` 读取结果，不因未知回执换 ID 重发。最多 16 个输入文件、每个 32 MiB，最多 16 个输出文件、每个 256 MiB；远程路径限于 `/content/`，输出不覆盖已有文件。必要时解释资源可用性和使用配额以当前 Google 状态为准。

### 管理本机结束通知

当前 0.1.12 升级后核对唯一 --recover 指向版本 0.1.12，并由本人在宿主重新审阅。旧缓存被移除时，仅迁移脚本与完整旧命令均符合的登记。下文 0.1.11 的核验规则继续沿用。

0.1.11 归档时，对完成下载和逐项核验的本聊天自有实例使用官方 Google Colab REST 删除并精确读回。升级后核对 --recover 指向 0.1.11 并由本人在宿主审阅。三秒内未收到完整证据时，保持原任务的 closing 或 cleanup_pending，原编号 job_status 读回后按需 batch_reconcile。严禁据删除请求成功推断实例已消失。

0.1.10 的兼容命令带 `--recover` 和安装目录，需要本人在宿主重新审阅。更新时只迁移摘要和配置均与已知旧版精确相符的入口。先标记匹配线程，再经原请求摘要和独占锁核对尝试保存并清理。SessionEnd 最长三秒，关闭可能延后至下一次 MCP 启动。主动交付前使用 task_finish，核验所有结果和 cleanup=closed。未读回时报告待回收，保留原编号。

安装、更新、核查会话收尾或移除该插件时先查宿主已加载挂钩。原生插件已提供 SessionEnd 时沿用一份。若宿主忽略便携包的挂钩，按用户授权使用已经验证的安装包 `python -B main.py session-hook install`，用 `session-hook status` 核对本机登记、脚本摘要及宿主 Hooks 列表。插件更新登记沿用已启用的同一兼容入口。重复安装按精确命令去重，脚本仅标记对应聊天的收尾。主机的信任审查由用户在 /hooks 或桌面设置的 Hooks 中完成。只读检查不等同信任，不能替用户伪造信任。明确卸载插件或移除钩子时先收尾当前任务，再从已核验的原包运行 `python -B main.py session-hook remove`，核对原命令消失，保留其他设置和备份。只在插件维护时管理挂钩，普通计算不改用户配置。

### 同一对话任务分次计算

先合并考虑整项工作。已知多步用 `run_batch`。后续代码要根据前一步结果决定时，用 `task_start(request_id, spec, items)`，保留本任务的 request_id 和 MCP 连接。程序仅使用宿主在每次 MCP 调用 params._meta.threadId 中提供的对话标识和该进程持有的租约；无须填写聊天标识，不能从待回收清单借用其他聊天的请求。若宿主缺少标识或不一致，动态入口会返回 thread_unavailable_or_mismatch，未启动时可把已知步骤合并成一个批次。已经启动但回执未知时只查原 ID。各任务独占实例，同一对话内需要兼容算力的后续计算尽量沿用该任务，不跨聊天借用会话。

查看 `job_status`，仅在 state=waiting 时用 `task_append(request_id, offset=completed, items, finish=true/false)` 追加。每项用下文批次格式并提供文件结果，累计不超过 128 项；同一会话可复用已载入的模型和变量。只有 accepted=true 才表示已接收，仍需核对 completed、total 和本地结果。回执未知核对原进度和原偏移，禁止变更偏移重复执行。

最后一组传 finish=true。没有后续计算、取消、任务结束或准备向用户交付最终答复时，对本次尚开放的每个任务调用 `task_finish(request_id)` 并轮询原任务，确认 cleanup=closed 或 not_created。主动结束停止接收新步骤，先完成已接收步骤的结果保存和核验。受支持的本地主线程在宿主中审阅并信任插件挂钩后，SessionEnd 命令按 session_id 通知本聊天的开放任务保存并关闭。子代理没有该事件，切换标签页不会立即触发。MCP 管道断开或空闲默认 900 秒（idle_seconds 可设 60–1800，计算和下载期间不计）也会触发收尾。工作进程异常退出后监视进程等待该任务的锁释放，只核对当前清单并回收，绝不重跑。整机断电、同时丢失监视进程或网络故障时，按原 ID 在下次启动时继续核对。不能承诺关闭聊天的瞬间已删除。

用 `runtime_specs(gpu_gib, high_memory)` 传入整个任务的预计峰值显存 GiB（含安全余量）和主机高内存需求。无显卡需求填 0。结合模型精度、批量、并发和时限，在 suitable_specs 中优先选择够用的最小规格。候选使用保守估值，仅含系统识别且账号有资格的规格；无匹配时检查 runtimeSpecs 和实际需求，不自动升档、购买或重复创建。已创建实例不能就地换规格。

### 多文件任务共用一个独占运行时

同一已授权任务连续处理 1–128 项时优先考虑 `run_batch(request_id, spec, items)`。每项为 `{code, inputs: [{local,remote}], outputs: [{local,remote}]}`。按原顺序增量传输，每项 0–16 个输入、1–16 个输出，每个文件沿用原大小限制。本地使用绝对路径，远端限定 /content/。本地输出及远端输出均须在批次内唯一，不能覆盖旧结果；同批次可以复用一个上传输入位置。每项 Python 代码末尾自动发出独立原子清单，各项共享 session，可在首项载入模型并在后续项复用。环境一次初始化，首项应包含自己的实际输出。

使用同一个 32 位小写十六进制 request_id 查 `job_status`。completed 是已核验并保存的前缀数量，current 是从 0 开始的当前项，total 是总项数。只有 state=completed、completed=total 且 cleanup=closed 时才能声称全部完成并已关闭。每项清单、字节数及 SHA-256 通过后先下载并原子发布到指定目标，再写加密进度，才允许下一项。断连时只读检查原标记和声明文件；若回执未知且缺少有效清单，立即停止后续派发并保留已核实文件。不能改请求 ID 重发未知操作，不能把已保存的前缀当成整批完成。

每个批次有独立账本和当前用户文件租约。MCP 重启后仍存活的后台进程继续持有本批次；已中断工作由 `batch_reconcile(request_id)` 按原 ID 只读检查中断项清单、核验本地文件、关闭并核对此批次独占实例。活动批次会返回 BUSY，不允许抢占。此入口及启动恢复不创建新实例、不运行下一项。清理未确认时保留原 ID，检查状态并续接回收。用户指定等待恢复后仅使用一个实例时，遵守其范围；明确拒绝后也不自动高频重试。资源恢复的判断要区分规格资格、实际分配和运行完成。

旧任务可用 `job_status(request_id, diagnose_creation=true)` 只读查证已经明确未创建的 operation。仅在全部分页中有唯一、已终止、同实例且拒绝类型相符的记录时，才附加白名单 `creation_reason=NO_RUNTIMES`。它表示服务当次没有分配实例，不能据此确定恢复时间、具体配额、容量或购买需要。未核实的 reason 不返回，凭据和服务原始元数据不进入回执。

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
