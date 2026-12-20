# 已安装但当前聊天没有原生工具

插件登记与当前聊天加载是不同状态。先依据实际 Codex 插件配置、管理器安装回执/内容摘要或已提供的安装 Skill 路径确认启用状态和包根目录，读取该包 `mcp.json`；不要猜最新版本目录、复制市场源码冒充已安装、编辑缓存或补一个重复的直连 MCP。不存在可用安装入口时正常回退，缺失本身不是故障。

优先用当前环境的持久进程能力连接 `mcp.json` 中的 `python -B <包根>/main.py --stdio`。这是同一插件的工具实现，无需重新安装。使用 UTF-8、以 LF 分隔的 JSON-RPC 消息（initialize → tools/list → tools/call）；会话准备和创建必须发给同一存活进程，工具名、参数和错误以该实际安装版本为准。修复后的 stdio 入口独立于 Windows 默认管道码页。旧版遇到中文返回解码错误时，创建结果可能已经入库，须按现有回执核实规则处理。

0.2.4 起，`prepare_session` 的 broker 错误以 `isError=true` 和 JSON 诊断返回。同进程 Python `dispatch` 会抛出 `entry.TicketPreparationError`，其 `diagnostic` 属性提供相同字段。根据阶段、错误码和 `check_state_access` 核查运行条件，并保留实际回执。结果 `unknown`、`created` 或回执缺失时停止重发；不得通过另设生产 HOME、自动提升或更换执行身份绕过问题。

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
