# MifBlender · Blender 参数控制

本市场的原创接入插件 0.1.0，连接官方 MifBlender 1.5.5。上游列出 741 个工具/33 个功能包；默认按需发现，不一次把所有工具塞进模型上下文。支持建模、材质、着色/几何节点、骨骼动画、模拟、灯光、渲染与导出。本插件固定关闭模型生成式功能；不依赖 ComfyUI。

## 安装与运行

本版接入的依赖锁针对 **Windows x64 / Python 3.12**；上游 Blender 支持声明为 3.6–5.3。市场插件安装与 Blender 配套环境准备是两个状态，不能把插件已安装说成 Blender 已可控制。

用户明确要求安装后，由 onboarding Skill 调用本目录的 main.py；双击 main.py 也可选择 blender.exe 并点击安装。先关闭目标 Blender，准备脚本不强制关闭任何进程，不改 Codex 或其他 AI 客户端配置。需要从官方 PyPI 下载，GitHub 不参与正常安装；网络不可用时会失败并报告，不降级到未校验来源。

```text
python main.py status
python main.py plan --blender ABSOLUTE_BLENDER_EXE
python main.py prepare --blender ABSOLUTE_BLENDER_EXE
```

prepare 创建 `TOOLBOX_HOME/external/mifblender/版本-锁摘要/venv`（默认工具库数据目录），只装官方 wheel，检查全部 31 个固定版本 wheel 的 SHA-256，然后执行上游 setup --no-clients --blender PATH --yes 和 --check。不改官方源码；失败不标记运行环境 ready。setup 阶段失败单独报告，不伪称完整安装。重试复用已准备运行环境；不同锁使用新目录，保留旧文件。不提供自动卸载、数据清理或全局 Python 包安装。

`prepare-runtime` 只准备独立环境。默认从官方 PyPI 下载锁定的 wheel，逐个校验后离线安装。下载中断时会报告已校验数量，可用相同的 `--home` 重试，复用完整文件。指定 `--wheelhouse PATH` 时只使用给定缓存，仍强制校验锁摘要。Blender 内部 add-on 由官方 setup 单独管理。

随后打开 Blender 的 MifBridge 面板，确认监听；新 Codex 会话通过 MCP 的 mif_call 调用 bl_status。默认只公开 find_tools、mif_call、run_python 三个入口；按需查找其余工具。MCP 启动不自动安装。run_python 可以执行 Blender 进程权限内的 Python，受官方偏好控制，不是受限表达式解释器。配置真实令牌只使用原包受支持机制，默认由本机令牌文件连接，不在市场中保存。

## 更新和许可

接入包、锁与 Skill 的更新仅发布到本 Gogs 市场。官方版本固定 1.5.5，不浮动更新；升级先审查新原包、依赖与断点，再更新版本和哈希。上游服务端/插件文件不是 MIT：见 [官方服务端许可](https://github.com/mifsopo1/MifBlender/blob/08e091d56db958c5fb9ffc8bffaa9ff2e7bfc936/src/mifblender_mcp/mcp-server/LICENSE)。Blender add-on 为 MIT，书籍为 CC BY-NC-ND 4.0。

本目录 MIT 仅覆盖原创接入代码/Skill，不覆盖从官方 PyPI 获取的原包。市场不分发修改版服务端，不复制或修改上游 Skills、书籍。来源、官方 wheel 摘要与已审阅源码的逐文件比对见 UPSTREAM.json，断点处理见 IMPORT_REVIEW.md。

## 多聊天并行与占用续接

若任务需要打开 Blender，先查本聊天窗口和 bl_status。桥接未就绪且需要启动时，用 windows-cowork 的 find_apps 查明 Blender，再用 launch_app 的 app_name 或经核验路径在本聊天后台启动，读回窗口和 bl_status。已有任务占用时等待，禁止抢占用户活动窗口。共享同一工具库目录的进程按单次场景调用排队，find_tools 可并行。state=waiting 且 dispatched=false 时按 retry_after_ms 等待，自行读回场景后续接原调用。调用之间可能切换工程，临时设置恢复前须核对文件和当前值，涉及连续写操作时用受支持的单次批处理。写入结果未知时先查 bl_call_log 和实际场景。
