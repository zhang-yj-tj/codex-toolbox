# 工具输入与首次验收

环境：Python 3.11+、Node.js 20+、已安装 Chrome/Edge。Playwright Core 1.66.0 随服务分发，不下载浏览器，不运行 npm/pip。可用 CHAOXING_NODE、CHAOXING_BROWSER 指定绝对可执行文件路径；服务需继承这些环境变量。0.2.0 起账号统一保存在服务 data 的 profiles/shared-会话阶段，shared-account.json 记录共享阶段及幂等回执；不得提交 Git。旧角色目录保留但不自动使用。

通过工具库管理器安装/准备本插件并启动 chaoxing-browser 后，重新加载 Codex 插件会话；服务健康、MCP 列表和实际客户端加载分别核验。导入市场本身不安装本机插件。

1. 任一端调用 account_status；已有 can_resume_background 时先继续只读任务触发后台恢复。需要认证时 login，在临时共享窗口登录一次；account_status 检测到 session_present 后 set_browser_mode(mode=background,request_id=稳定ID)。确认 browser_mode=background 且两端均可读取，无需保留可见窗口。需要退出或换号时按明确请求调用 logout / relogin，细节见 [统一账号](../../chaoxing-account/SKILL.md)。
2. list_courses，打开返回的课程链接，browse 的 chapters/assignments；教师另外读取 classes/submissions。菜单或链接不识别时，手动在该角色窗口进入页面，inspect_page 留下实际模板证据。
3. 选一份可恢复的测试作业，核对题面、图片、已有答案和身份。当前页必须同时包含 context 中的可见课程、作业及教师场景的学生标识；不符合时拒绝写回，不能用猜测替代。
4. prepare_plan 只准备预览。例如教师 kind=grade，changes=[{control_id:来自快照的评分框,value:"88"}]、max_score=100、action_id=快照中保存评分的 key。另给出实际 context、snapshot_id、rationale。教师明确提交范围后可执行。
5. 学生先 draft，验证暂存后重新打开仍可读；再预览最终答案，等待用户同意后 submit。需要原生二次确认时，仅匹配本次动作文本的 confirm 才被处理；其他弹窗不自动批准，结果无法核验时返回 unknown。
6. 检查结果 completed/unknown；重复同一个 operation_id 不增加提交次数。模拟超时后用 operation_status 只读核验。核对平台真实成绩/状态后记录验收结果。

所有 MCP 调用经认证的回环服务。operation_id、快照及评分依据存于本地 operations.sqlite3；不发往作者或额外模型 API。读回不足以验证时返回 unknown，不宣称成功。不要删除数据库来“解决”重复提交。

0.1.1 的导航错误按代码区分：LOGIN_REQUIRED 才要求在角色窗口登录；NAVIGATION_NOT_FOUND/AMBIGUOUS/NOT_READY 应检查原生菜单或提供已识别的只读页面 URL；PAGE_NOT_READY/TIMEOUT 先等待页面稳定再重读，不直接断言登录过期。读取有有限重试，评分/提交等写回仍不自动重试。

当前支持普通可见文本、单选/多选输入和有 UE.instants 的富文本框。自定义控件、上传附件、特殊考试/防作弊页面和学校定制评分框需要针对真实页面校准；本版本不提供视频刷课、签到、人脸验证或绕过验证码。浏览器本地调试端口用于受管独立目录，只绑定回环；本机其他同用户进程仍可能访问。0.3.0 的后台和会话恢复检查点只属于当前共享阶段，不导出给模型。额外验收：关闭受管浏览器并重启服务后两端后台恢复；模拟登录失效应提示可见认证；退出后两端不能恢复旧账号，旧请求不能切换新账号。真实平台未验收前不得仅凭合成网页宣称兼容。
