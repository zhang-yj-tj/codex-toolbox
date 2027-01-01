---
name: chaoxing-account
description: Manage the single shared Chaoxing/Xuexitong account used by teacher and student components. Use for login status, 登录超星, 退出超星账号, 重新登录 or switching accounts; only log out or switch on the user's explicit request.
---

# 超星统一账号

本包全部超星组件共用 chaoxing-browser 的同一账号会话。教师/学生 MCP 是操作范围不同的入口，不是两套登录；任一端登录一次，另一端直接复用。自动选择本 Skill 不授权自动退出或切换账号。

## Windows 本机登录窗口

用户明确要输入、保存、更新或删除超星本机登录信息时，先核实 health.local_login_window=true，再调用任一角色的无参数 open_login_window。只让用户在本机窗口填写，禁止在聊天、MCP 参数、命令或配置里输入账号密码。窗口以最小化形式创建在任务栏，用户自行恢复，不定时关闭。工具返回 opened 只表示界面启动，是否保存由本机窗口确认。两个角色共用同一账号代次。

勾选本机保存授权后可选“仅保存”或“保存并登录”。使用 Windows 当前用户 DPAPI 加密；没有可用 DPAPI 时拒绝保存。登录先复用有效会话。只有本次新开的精确官方个人密码页、身份无冲突、表单结构与来源均通过检查时，才可能辅助填写并点击一次原生登录。请在官网自行阅读、勾选协议并完成验证码、扫码或二次验证。旧窗口、跳转、表单变化、未确认状态或其他域族均退回人工；未确认时不连续尝试。应使用 account_status 和实际课程读回确认有效身份，避免把已发送动作当作登录成功。

“删除本机保存”删除这份加密记录，保留当前会话。显式登出或切换共享账号后，新代次无法读取旧记录。平台仍可要求重新验证；Windows 当前系统账号下的其他同权限进程属于本机信任边界。

## 官方站点与登录来源

支持 `chaoxing.com` 与 `xuexitong.com` 两个官方域族（服务0.4.6+，`health.official_site_families` 列出两者）。用户登录其中一站，不代表另一域已经认证；先核对实际页面和账号会话，课程入口沿用实际已认证站点。Cookie 保持其原域，不改域复制，也不把旧域没有 UID 当作用户没有登录。确认问题时分别说明浏览器来源快照、目标域、真实课程读取结果，不能只报总 Cookie 数。

同一官方主域下，账号身份按去重后的真实 UID 归组，不把子域、UID 别名/大小写重复或各子域 Token 的差异当作多个登录。当前明确页面的身份不因另一官方主域增删 Cookie 而改变；两个主域的凭据不强行合并或改域。发现同一主域存在多个真实 UID 时返回 `SESSION_UID_CONFLICT`，保留资料并核对账号，不自动退出、重登或掩盖冲突。Cookie 分区和实际访问范围继续由浏览器执行，分组不替代业务认证。

用户明确要求复用选定浏览器登录时，可在该授权范围内使用已有浏览器插件的官方扩展快照；只转交当前任务需要的官方站点凭据，保留其他站点隔离。不读取日常浏览器 Cookie/密码数据库，不要求用户在聊天粘贴凭据；没有受支持的导入入口就准确说明能力边界，不编造 MCP 工具。普通登录仍使用下方统一账号入口，不自动接管任意浏览器或旧角色配置。

## 状态与首次使用

1. 使用当前可用的 chaoxing-teacher 或 chaoxing-student MCP 调用 health，再调用 account_status。服务需 0.4.4+、health.page_resources=true、source_images=true、native_teacher_review=true、quiet_browser=true 与 empty_page_recovery=true，health.account_scope 必须为 shared、background_browser 与 automatic_background 均为 true；旧服务不支持时由管理器按已授权更新任务更新并重启。
2. 共享账号首次使用仍按所有者决定**不采用旧 teacher/student 登录资料**。首次安装完成配套服务准备后检查当前共享账号；确实没有登录时直接调用 login，提供本机的官方认证窗口。普通任务出现 LOGIN_REQUIRED、interaction_required=true 时，同样使用 login 兜底，不把命令交给用户复制，也不重复询问是否允许登录窗口。已有 can_resume_background=true 的当前账号，browser_running=false 时先继续只读任务，让服务后台恢复；仅 session_present 未验证时先按真实平台响应判断，不因网络、无页或页面选择问题重登。不要复制旧角色 Cookie、合并旧账号或读取日常浏览器资料。纯导入市场不登录、不触碰本机账号；平台验证码、扫码及必要官方交互仍由用户完成。
3. login 重复调用复用同一共享窗口，不要求两端各登录一次。验证码、扫码、二次认证在窗口由用户完成，密码和 Cookie 不进入聊天、命令行或公开仓库。平台登录失效时仍可能需要重新认证，不承诺永不失效。
4. page_selection_required=true 表示当前共享账号存在但活动业务标签不明确。用 list_pages 列出受管页，再给业务读取传入 page_id；这不是要求人工登录，不调用 relogin，不为此切到前台。真实认证页/验证码仍保留原人工输入与自动后台规则。
5. account_status 的 session_present 只表示检测到当前会话，不证明所有课程/教师权限；应以实际页面和平台授权为准。使用教师端需要该账号拥有相应教师权限，不能通过切换 MCP 获得权限。
6. page_recovery_required=true 表示共享会话检测到 Cookie 但没有可绑定的超星页面。后台模式下使用 list_courses 或带受支持只读 URL 的 browse 恢复只读页，再 list_pages、inspect_page；PAGE_REQUIRED 表明当前没有可检查的对象。恢复无需退出或切号，平台明确要求认证时仍按 login 流程。无页状态下 account_status 暂不覆盖既有页面检查点。

## 无头后台与恢复

- 服务默认无头。首次安装或真实认证失效需要人工输入时，已授权的登录引导直接调用 login；普通读页、探测、恢复及角色切换保持静默。已有有效会话时 login 直接复用后台。密码由用户在官方认证页面输入，或在明确授权后输入上述本机加密账号窗口；验证码只在官方认证页面输入，均不在聊天中索取。恢复无显式窗口激活动作；启动可见窗口时系统 Chrome/Edge 仍可能激活，因此如实说明浏览器边界，不声称第三方窗口绝不抢前台。
- 认证完成后，服务每两秒在空闲时检查页面并自动返回 background，不依赖模型再调用模式工具；检测到验证码/验证输入时即使已有 UID Cookie 也保留可见认证窗口。业务锁忙时跳过，不中断正在执行的操作。只恢复当前共享阶段，不切号、不重放评分或提交。
- 用户明确要求手动导航/调试/保留窗口时才用 set_browser_mode(visible,purpose=manual,request_id=稳定ID)；服务不会自动关闭这个人工窗口。完成后按用户要求或继续正常任务改回 background。purpose=authentication 只用于必要认证，已登录且无需认证会被拒绝。临时窗口切换可能丢失未保存页面编辑，准备新计划前核对当前目标。后台仍使用 Chrome/Edge，不宣称已有直接 HTTP 平台后端。
- set_browser_mode 的 request_id 与退出/重登 ID 一样由模型生成，无须用户输入；失败、超时或响应丢失后复用原 ID。mode_transition_pending 时，读取 pending_mode_request_id / pending_browser_mode 并沿原请求恢复，不用新 ID 重启；不要手动删文件或强杀浏览器。相同请求跨角色/重启只执行一次，旧账号请求不能切换新账号。
- account_status 区分 browser_running、browser_mode、login_state、can_resume_background 和切换待恢复状态。后台停止或服务重启后，下一次调用只恢复当前共享阶段的配置并读取；没有当前资料时明确 LOGIN_REQUIRED。恢复后平台会话已过期则提示登录，不能承诺永久免登录，不自动重复评分/提交。
- 会话检查点只在本地服务内部保存当前共享配置的 Cookie 和 sessionStorage；Windows 使用当前用户 DPAPI，加密失败不降级明文。其他系统使用所有者专用目录/文件权限。不得读取、打印或上传检查点，也不把内部 capture_session/restore_session 当作可调用 MCP 工具。session_checkpoint_saved=false 时不宣称恢复资料已保存。

## 手动退出、重新登录和切换

- 用户明确说“退出超星账号”时调用 logout；明确说“换个账号/重新登录”时调用 relogin。可以使用任一角色的同名工具，作用范围均为全部相关组件。**用户已明确要求后直接执行，不再加一次总确认。** 不因角色切换、权限不足或普通读页错误擅自退出、换号。
- 模型为本次账号操作生成 request_id（例如 UUID，8–128 位字母/数字/下划线/连字符）；无需用户提供。重复调用、网络超时或响应丢失必须复用同一 ID，不能每次生成新 ID。相同 ID 不能改成另一种 action。
- logout 先使旧账号阶段失效，再清理当前共享配置的 Cookie、关闭该共享浏览器，并切换到未登录的干净配置；两端的旧待执行计划一并失效。relogin 做同样的退出后打开新共享登录窗口，用户自行登录其他账号。不会自动提交尚未提交的答案/成绩，也不擅自关闭用户日常浏览器。
- 历史操作和旧配置资料保留，但不会作为下一账号的自动登录来源；不是删除文件或清理全部历史。新账号必须重新检查课程/作业/权限并准备新计划，不能沿用旧账号的审批或 operation_id。
- account_status 显示 transition_pending 时，只重试 pending_request_id 对应的原动作；不要另开一轮切换。结果不明先读取状态并沿原 ID 恢复。服务会在账号切换过程中阻止两端继续操作，避免使用旧会话。

学生最终提交仍需原有预览后的明确确认；教师明确要求批改并提交后按原流程执行。账号共享不改变这些规则。只有当前包的共享配置和同一工具库 HOME 内的组件共用会话；不自动接管外部第三方超星工具或日常浏览器。
