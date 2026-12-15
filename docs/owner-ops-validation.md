# 我的运维工具箱 0.1.0：设计与验证

## 交付结构

Windows x64 / Python 3.12 的本地 stdio MCP，11 个工具和四份自动选择 Skill：设备运维、主路由网络、网关/SSO/iframe、主机项目。入口 plugins/owner-ops/main.py；无参数双击打开设置窗口。其他平台不伪称兼容本版离线 wheel。

公共 Git 只分发代码、锁定依赖和非敏感说明。实际设备角色、地址、服务位置、SSH 已知主机、允许 Web 来源、项目根目录都在当前用户私有清单；密码与密钥口令由共享 DPAPI 存储管理。US 仅引用原私钥路径，不复制密钥字节。插件更新、切换 Skill 或工作目录不要求重新输入已保存密码。

## 数据流与操作规则

1. 读私有清单，再实时读取 SSH 身份/服务/监听、路由原生 API 或网关路由；缓存盘点不当健康证明。
2. 原生路由只开放已核对 show 家族，cflow 对应当前分流连接监控，不冒称永久历史记录；DNAT 的 add/edit/del 合同由实机当前界面源码核对。
3. 修改先生成绑定目标、基线、任务范围与读回的计划。用户已明确授权且预览匹配时直接执行；未授权删除/覆盖或影响扩大时等待决定。
4. 默认生成 LAN/public 成对路由，LAN 明确无 SSO；public 必须有该服务的明确决定。LAN-only 关闭对应 public。保留无关字段、已有别名和其他服务。
5. 修改使用稳定 operation_id/plan_hash，网关另有原生 Idempotency-Key。超时/结果未知只读核对，不自动重新提交。备份不进公共仓库；完整网关配置备份加密。
6. Web 维护检查已确认的 WWW 外壳与家中 iframe：应用代码、网关/Nginx、响应头、重定向、登录和浏览器交互。阻挡时按已授权链路修复，允许具体父来源，保留登录及其他 CSP。父站自身 frame-ancestors 不限制其子 frame-src。

原生网关无服务端比较交换接口；客户端基线检查不保证与所有外部操作者原子并发。任意 SSH 脚本仍以登录账号权限执行，计划哈希不是人类授权。生产部署需按任务备份及读回，不可把测试通过当作任意命令安全证明。

## 已完成验证

- 21 项隔离测试通过：DPAPI 共用、凭据损坏不回退、成对路由/SSO、已验证的逐服务 SSO 选择跨实例复用、LAN-only、无关字段保留、加密备份、重复/超时不重放、基线/主机变化拒绝、Windows 默认工作目录与独立读回、DNAT del、cflow 参数、配置拒绝明文凭据、iframe 头语义及未准备时 MCP 不安装。
- 六个 wheel 固定版本/摘要/许可证，离线独立环境准备、重复准备和真实 SSH 调用通过。管理器本身仍只使用标准库；SSH 第三方依赖不安装到全局 Python。
- 实际包 stdio 初始化与 11 工具发现通过；路由 HTTP、四台 SSH 的真实身份读取、原生转发/分流监控、网关当前路由读取通过，覆盖五台物理设备。真实登录跳转 HTTP 链 303→200；只读操作没有改变生产服务。
- 私有清单采用所有者更正的 US 服务域名和主服务器 D 盘项目目录；依据实际服务位置盘点，不将 FreePBX 容器存在当作 SIP 正常。
- 最终仓库完整回归共 147 项：146 通过，1 项真实 Codex 安装集成用例按默认设置跳过，另行执行本次已获授权的实际安装验收。四份 Skill 结构、市场目录和内容锁校验通过。原用户上下文 DPAPI 测试通过，没有关闭或回退加密。
- 使用独立解释器验证 main.py 无参数 GUI 启动并正常关闭，退出码 0，无标准错误。实际本机环境 prepared 与当前客户端工具加载继续分开报告。

## 未声称完成的验收

未为测试创建生产端口转发、修改现有代理/业务代码或重启远端。写入分支使用隔离假服务验证；下一次真实授权任务需要实际读回验收。未宣称所有业务健康、所有固件兼容，或已完成登录后的 iframe 全业务交互。

原生 Codex 注册、包缓存校验与当前会话实际工具加载是三个独立状态。安装后若当前会话没有 owner-ops 工具，需要新建任务再验证；不能把 shell 协议验收当成当前会话已加载。

## 上游技术依据

- [Paramiko SSHClient / host-key policy](https://docs.paramiko.org/en/stable/api/client.html)：复用已有已知主机，拒绝未知身份，不使用自动加入策略。
- [CSP frame-ancestors](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/frame-ancestors) 与 [X-Frame-Options](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/X-Frame-Options)：分别检查父、子与登录重定向，不能清空安全策略来代替兼容性修复。
