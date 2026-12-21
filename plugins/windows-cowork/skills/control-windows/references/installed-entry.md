# 已安装但当前聊天没有原生工具

插件登记与当前聊天加载是不同状态。先依据实际 Codex 插件配置、管理器安装回执/内容摘要或已提供的安装 Skill 路径确认启用状态和包根目录，读取该包 `mcp.json`；不要猜最新版本目录、复制市场源码冒充已安装、编辑缓存或补一个重复的直连 MCP。不存在可用安装入口时正常回退，缺失本身不是故障。

优先用当前环境的持久进程能力连接 `mcp.json` 中的 `python -B <包根>/main.py --stdio`。这是同一插件的工具实现，无需重新安装。使用 UTF-8、以 LF 分隔的 JSON-RPC 消息（initialize → tools/list → tools/call）；会话准备和创建必须发给同一存活进程，工具名、参数和错误以该实际安装版本为准。修复后的 stdio 入口独立于 Windows 默认管道码页。旧版遇到中文返回解码错误时，创建结果可能已经入库，须按现有回执核实规则处理。

0.2.4 起，`prepare_session` 的 broker 错误以 `isError=true` 和 JSON 诊断返回。同进程 Python `dispatch` 会抛出 `entry.TicketPreparationError`，其 `diagnostic` 属性提供相同字段。根据阶段、错误码和 `check_state_access` 核查运行条件，并保留实际回执。结果 `unknown`、`created` 或回执缺失时停止重发。受限环境中可恢复的权限问题见下节。

## 受限环境和恢复

`health` 成功只证明插件基本能力可用。宿主文件沙箱（例如 workspace-write）可能允许写工作区却禁止写默认共享 broker 所在的 Windows 用户配置目录。旧版 0.2.3 的直接 `Engine.prepare_session()` 可抛出 `sqlite3.OperationalError: attempt to write a readonly database`，该版本的 stdio 可能只有 `WINDOWS_COWORK_INTERNAL_ERROR`。0.2.4 及后续版本可返回 `WINDOWS_COWORK_BROKER_READ_ONLY`，例如 `stage=ticket_write`、`ticket_outcome=not_created`、`automatic_retry=false`、`check_state_access=true`。根据实际回执区分访问拒绝、只读和锁占用等情况。

1. 保留失败回执和当前运行上下文。检查宿主执行身份及默认 broker 持久目录访问条件，包含实际数据库及 SQLite 正常事务所需辅助文件。若新版回执明确 `not_created`，可在真实故障修正后新发一次 `prepare_session`。旧版只读原生异常没有结构化事务结果，应先依据当前任务的只读证据核实票据未创建。`unknown`、`created` 或回执缺失时，禁止盲目重新准备票据。
2. 若业务任务已获授权，且宿主有正规权限审批能力，申请仅当前任务必需的 broker 目录访问，或由宿主批准在原 Windows 用户的正常交互身份下运行同一已验证安装入口。持久 stdio 或同一运行期 Engine 仍使用默认 broker 与跨聊天租约。任务授权本身不等同于宿主已批准；如未获必要权限，保留失败证据并说明技术限制。禁止自行改 ACL、自动提升、复制状态库、另设生产 HOME、更换账号或规避宿主审核。
3. `prepare_session` 已成功但 `new_session` 报 `DPAPI_UNAVAILABLE` 时，单独处理会话创建阶段。DPAPI 保护能力依赖实际 Windows 账号和执行上下文，目录写入恢复不代表该能力可用。保留原票据、失败回执及当前任务的回滚证据，核实没有提交新 session 或启动/认领窗口。若回执与只读证据明确失败事务已回滚且无新 session/窗口，在宿主批准的原 Windows 用户上下文可新建独立会话，重新通过 `prepare_session` → `new_session`。旧票据依原有有效期及绑定处理，不跨进程使用，也不以新票据绕开未知结果。无法核实原会话结果时保持停止写入。禁止禁用 DPAPI、添加明文替代、抄取其他聊天的票据或修改状态库。

历史实际验证表明，0.2.3 在受限执行环境出现 broker 只读，同一已安装 Engine 经正规宿主审批在原 Windows 用户上下文可完成共享会话及任务内的后台操作。另一次恢复目录访问后的 `new_session` 遇到 DPAPI 拒绝，独立只读核对当次未产生 session 或窗口，随后宿主批准的原身份中新建的会话完成后台验收。0.2.4 对只读票据错误已有独立合成库诊断验证。上述证据的版本和状态范围各自独立，0.2.5 仅更新恢复说明，不改变运行机制。

已有 Python 执行能力时，也可在一个本聊天脚本/进程中调用该包的相同分发入口：

```python
from pathlib import Path
import importlib.util
import sys

root = Path(verified_installed_root)  # 从真实安装信息取得，不猜路径
sys.path.insert(0, str(root))
spec = importlib.util.spec_from_file_location("owned_windows_entry", root / "main.py")
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)
engine = entry.Engine()  # 与原生 MCP 相同的默认 broker/租约库
try:
    health = entry.dispatch(engine, "health", {})
    ticket = entry.dispatch(engine, "prepare_session", {})["session_ticket"]
    session = entry.dispatch(engine, "new_session", {
        "session_ticket": ticket, "request_id": conversation_create_request_id,
        "mode": "shared",
    })
    cap = {k: session[k] for k in ("session_id", "session_key")}
    windows = entry.dispatch(engine, "list_windows", cap)
    # 按实际返回和本聊天任务选择目标、租约、快照、操作及读回。
    # 仅在任务结束且租约已释放后 close_session；不要在 unknown 时重发写操作。
finally:
    engine.shutdown()
```

保持进程/本聊天上下文，后续用已返回的本聊天 capability，不每轮新建会话。不把 `prepare_session` 的 ticket 传给另一个 Engine/独立 CLI 进程；它绑定创建者。不要打印 session_key、把它写进命令参数或分享给其他聊天。示例变量由当前任务填入，示例本身不代表已选择任何用户窗口或执行过 UI 验收。

同一默认 broker 保持跨聊天窗口互斥。测试只能显式选择临时 `Engine(test_home)`，不得通过每聊天另设生产 HOME 绕开共享租约。不增加任意脚本注入、真实鼠标键盘、前台激活或跳过内部校验的替代路径。private 模式仍须明确选择，不能靠重启进程维持其桌面生命周期；需要长期交互时使用持久 stdio。
