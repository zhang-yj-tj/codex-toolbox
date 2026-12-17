# 可选的反重力插件管理

工具库管理器0.3.0保留原有Codex管理能力。`antigravity-bridge`始终是Codex市场里的普通插件，可搜索、查看和按明确要求安装。

只有确认本机已安装并启用bridge、且实际缓存可校验时，才显示反重力宿主选择、资源仓库、原生包列表与安装/卸载/启停入口。源码目录或准备文件不算安装；未安装时不探测CLI、不提示登录、不自动安装依赖。原生包数量为0不代表bridge缺失，因此不会隐藏已经可用的管理入口。安装、启用或卸载bridge后，重新打开管理器会重新判断。

反重力资源源为Gogs同账号的antigravity-toolbox：[公网](https://git.home.zhangyjfile.top:8088/zhang-yj/antigravity-toolbox)、[内网](https://git.lhome.zhangyjfile.top/zhang-yj/antigravity-toolbox)。它是自定义资源索引，不注册为另一个Codex市场，也不冒充反重力官方市场协议。刷新保留原checkout及已装插件，只生成校验后的快照。

```text
python ENTRY --repo CODEX_REPO --platform antigravity --resource-repo AGY_REPO --json repository show
python ENTRY --repo CODEX_REPO --platform antigravity --resource-repo AGY_REPO --json refresh
python ENTRY --repo CODEX_REPO --platform antigravity --resource-repo SNAPSHOT_REPO --json list
python ENTRY --repo CODEX_REPO --platform antigravity --resource-repo AGY_REPO --json installed
python ENTRY --repo CODEX_REPO --platform antigravity --resource-repo AGY_REPO --json plan agy-fast
python ENTRY --repo CODEX_REPO --platform antigravity --resource-repo AGY_REPO --json install agy-fast --request-id TASK_ID
python ENTRY --repo CODEX_REPO --platform antigravity --resource-repo AGY_REPO --json operation-status TASK_ID
```

ENTRY为本管理器main.py的真实路径，选项放在子命令前。`--home`保留既有管理器HOME；测试必须显式选择临时HOME，不运行真实安装。原生操作复用已安装bridge的官方CLI、现有账号、幂等及结果核验。没有复制Gogs密码或反重力登录密钥，没有自动下载依赖。安装/更新前运行官方strict验证；卸载/启停只操作明确目标。更新使用原生install当前固定包，不虚构官方update命令。

列表展示名称、版本、功能简介、实际安装版本和启用状态，仓库外的已装包另列。CLI失败/返回异常标未知，不能报“已装0个”。完成的旧操作不因用户后来卸载或停用而自动重做；以新查询展示当前状态。unknown操作只读核对，不重复执行。准备文件、原生安装与当前对话加载分别说明。

验证：完整回归333项，331项通过，2项按环境跳过；新增20项专项测试通过。当前账号只读原生查询、Gogs刷新和strict校验通过。写操作在合成接口验证，未对生产插件执行安装/卸载/启停。GUI条件构建通过；真实Tk后台截图验收因前台变化停止，未声称通过，见Issue #13。
