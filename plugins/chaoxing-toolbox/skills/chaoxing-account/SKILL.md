---
name: chaoxing-account
description: Manage the single shared Chaoxing/Xuexitong account used by teacher and student components. Use for login status, 登录超星, 退出超星账号, 重新登录 or switching accounts; only log out or switch on the user's explicit request.
---

# 超星统一账号

本包全部超星组件共用 chaoxing-browser 的同一账号会话。教师/学生 MCP 是操作范围不同的入口，不是两套登录；任一端登录一次，另一端直接复用。自动选择本 Skill 不授权自动退出或切换账号。

## 状态与首次使用

1. 使用当前可用的 chaoxing-teacher 或 chaoxing-student MCP 调用 health，再调用 account_status。服务需 0.2.0+，health.account_scope 必须为 shared；旧服务不支持时由管理器按已授权更新任务更新并重启，不能把旧的分角色会话说成已经共享。
2. 0.2.0 首次使用按所有者决定**不采用旧 teacher/student 登录资料**。在用户请求登录或使用超星、但共享窗口未打开时调用 login，用户在新共享窗口登录。不要复制旧 Cookie、合并旧账号或读取日常浏览器资料；导入市场或安装插件本身不触发账号登录。
3. login 重复调用复用同一共享窗口，不要求两端各登录一次。验证码、扫码、二次认证在窗口由用户完成，密码和 Cookie 不进入聊天、命令行或公开仓库。平台登录失效时仍可能需要重新认证，不承诺永不失效。
4. account_status 的 session_present 只表示检测到当前会话，不证明所有课程/教师权限；应以实际页面和平台授权为准。使用教师端需要该账号拥有相应教师权限，不能通过切换 MCP 获得权限。

## 手动退出、重新登录和切换

- 用户明确说“退出超星账号”时调用 logout；明确说“换个账号/重新登录”时调用 relogin。可以使用任一角色的同名工具，作用范围均为全部相关组件。**用户已明确要求后直接执行，不再加一次总确认。** 不因角色切换、权限不足或普通读页错误擅自退出、换号。
- 模型为本次账号操作生成 request_id（例如 UUID，8–128 位字母/数字/下划线/连字符）；无需用户提供。重复调用、网络超时或响应丢失必须复用同一 ID，不能每次生成新 ID。相同 ID 不能改成另一种 action。
- logout 先使旧账号阶段失效，再清理当前共享配置的 Cookie、关闭该共享浏览器，并切换到未登录的干净配置；两端的旧待执行计划一并失效。relogin 做同样的退出后打开新共享登录窗口，用户自行登录其他账号。不会自动提交尚未提交的答案/成绩，也不擅自关闭用户日常浏览器。
- 历史操作和旧配置资料保留，但不会作为下一账号的自动登录来源；不是删除文件或清理全部历史。新账号必须重新检查课程/作业/权限并准备新计划，不能沿用旧账号的审批或 operation_id。
- account_status 显示 transition_pending 时，只重试 pending_request_id 对应的原动作；不要另开一轮切换。结果不明先读取状态并沿原 ID 恢复。服务会在账号切换过程中阻止两端继续操作，避免使用旧会话。

学生最终提交仍需原有预览后的明确确认；教师明确要求批改并提交后按原流程执行。账号共享不改变这些规则。只有当前包的共享配置和同一工具库 HOME 内的组件共用会话；不自动接管外部第三方超星工具或日常浏览器。
