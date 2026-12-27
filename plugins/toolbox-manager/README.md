# toolbox-manager 0.4.0：一键更新全部

```text
python main.py --repo /path/to/codex-toolbox --json update-all
```

桌面“更新全部”按钮调用同一实现：处理已安装的 Codex 插件、可管理反重力插件和 AGENTS.md，按版本、来源与实际内容跳过未变化项。同批次共享来源刷新、原生库存及成功的完整目录校验；只对变化项准备和安装，并保留目标摘要、锁、恢复回执与写后核验。管理器自身在 Codex 阶段最后更新。没有新增依赖、第二个市场或后台常驻更新器。

逐类返回结果；一项失败仍继续独立项，未完成退出 3。记录首次返回的 request_id，中断后用 `update-all --request-id ID` 续接，未知结果不重装。缺少反重力桥正常跳过，来源或库存不可读记未知，不误报为空或已是最新版。其他来源插件、已禁用项及不可管理项目明确列出；不补装新包、切号、迁移来源或清数据。AGENTS.md 使用仓库模板唯一源，通过绑定预览、备份和读回完整应用，相同内容不写。

已完成回执不代表后续版本仍最新，也不代表当前聊天已加载新工具；具体限制和测试见 VALIDATION.json 及 IMPORT_REVIEW.md。本次发布与本机更新分开，不为代码验收修改真实安装、浏览器或登录状态。

# toolbox-manager 0.3.9  恢复当前聊天的 LHomeDesk 工具

插件已经登记，旧聊天仍可能没有 `connect`。先在受影响的聊天检查工具。普通 `verify lhomedesk-debug` 会给出检查方法，它在客户端之外运行，无法证明某个聊天已经加载服务。全局清单、只按聊天查询的清单和独立进程的 `tools/list` 也不能代替实际调用。

持有当前聊天的客户端可以调用以下 Python 接口。使用与该客户端相同的管理器 HOME、CODEX_HOME、官方 CLI 和已核验的市场。将客户端已有的限时请求函数和当前聊天身份传入。请求函数返回官方 app-server 的 result 对象，失败时抛出异常。

```python
chat = manager.lhomedesk_chat(request, current_thread_id)
status = chat.check()
if status["state"] == "missing" and repair_requested_by_user:
    status = chat.check(repair=True)
```

检查同时指定 `threadId` 与 `serverName`，并在原聊天调用只读 `health`。只有服务缺失、聊天仍加载、已启用的同版插件通过检查时，修复才由原客户端发出一次 `plugin/install`。它会重新读取登记、缓存、工具和健康状态。重复操作沿用同一实例。回执丢失时只读核对，`unconfirmed` 不能重发。未安装、禁用、未核验或需要额外交互的插件不适用。服务在线但活动源或审批表单不可用时，按诊断处理，避免反复重装。

这个接口不会创建新宿主，也不接受命令行或 MCP 传入的聊天身份。桌面客户端没有接入该接口时，保存工作并正常退出客户端，重开后恢复原聊天，再检查下一轮实际工具清单并调用 `health`。不要替用户退出正在工作的客户端。恢复工具不会发起设备连接或代替本人审批。

# toolbox-manager 0.3.7：全部更新默认包含三类

“更新全部插件”和“更新全部”未限定平台时，默认更新 Codex 插件、可用的反重力原生插件和全局 AGENTS.md。用户明确限定某平台或排除项时按限定执行。更新已有项目，缺少反重力桥正常跳过，不自动补装。AGENTS.md 先比较、合并保留个性化偏好，再通过管理器绑定预览、备份和读回应用；不重复确认已授权范围。三类结果分别报告，查询全部仍只读。该历史版本只有对话范围规则；0.4.0 已新增下述实际批处理入口。

# toolbox-manager 0.3.4：后台命令静默启动

Codex/Git 子进程在 Windows 从创建时隐藏控制台；自动刷新禁止凭据助手交互，仍复用有效已存凭据。缺少认证时报告错误，不弹出网页登录。

## 多聊天并行与占用续接

查询版本、计划与状态可并行。同一工具库目录的变更锁超时返回 state=waiting，按 retry_after_ms 继续等待，读回 status、verify、原 request_id 的 operation-status 或 agents diff 后，仅续接尚未生效的步骤。未知注册或安装先核对宿主实际状态，禁止盲重装。发现故障先核对实际加载包、已登记/已安装版本与主源最新 main 中的版本和内容摘要。用独立的只读快照执行 list、plan、verify，旧版已有修复时按既有更新授权恢复并复验。最新版仍失败时走 plugin-importer 的隔离修复流程。
