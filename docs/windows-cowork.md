# Windows 共用控制器验收

0.1.0 复用 Windows-MCP 固定提交的 UIA 核心。默认 shared 是当前桌面普通窗口，保留任务栏、启动不激活，并将新进程自己的窗口降到后面。private 是可选独立桌面，不在当前任务栏，不静默启用。

真实验收使用自建窗口，未写入用户原窗口：两个 native 普通窗口并行编辑和按钮提交，文件读回分别正确，拥有窗口截图实际查看；任务栏 UIA 读到一个按应用合并的按钮，注明2个运行窗口。两个 private WPF 窗口通过实际 Windows-MCP SetValue/Invoke 完成同样读回。最终两组的用户前台、光标及输入桌面观察均未改变。

曾观察到 WPF UIA 写入和原生 BM_CLICK 会聚焦窗口。最终 shared 禁止纯 UIA 写入，标准按钮改为父窗口 WM_COMMAND/BN_CLICKED 消息，真实复验通过。不能据此保证所有第三方应用无副作用；兼容性按具体应用验收。实际软件插件连接和当前 Codex 会话加载未测试。

13项新增单元/协议测试覆盖跨进程窗口竞争、对话框组、跨会话凭据/快照隔离、过期、unknown不重放、稳定请求回执、启动幂等、shared UIA拒绝路径、真实当前用户DPAPI，以及健康查询/工具发现不创建环境。

全库检查：`python -B main.py --json validate`；`python -B -X utf8 -m unittest discover -s tests -v`。实际 GUI 验收是显式运行的自有夹具，避免日常单元测试打开窗口：

```powershell
python -B tests/windows_cowork_native.py --work-dir PATH_TO_DISPOSABLE_TEST_DIRECTORY
python -B tests/windows_cowork_native.py --work-dir PATH_TO_ANOTHER_TEST_DIRECTORY --private
```

需要Windows交互桌面、当前用户DPAPI、.NET Framework64 C#编译器。只编译夹具和插件辅助程序到给定测试目录，不安装插件、不更改本机配置、不删除旧产物。测试关闭自己持有的窗口；异常未结束的夹具有超时自行关闭。不要将工作目录或其截图、broker数据库、会话能力密钥提交到源码。使用临时测试目录不等于安装成功。

最终全库回归：313项，311项通过，2项按测试环境跳过，0失败、0错误。两组打包后的GUI验收脚本均实际通过。版本0.1.0；本机插件安装、原生注册与当前会话加载未执行。
