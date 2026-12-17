# Issue 反馈后保持打开：修复与验证

plugin-importer 0.3.2 和 git-publisher 0.2.3：新建、再次提交、编辑或补充问题，完成后必须读回 open；已关闭时重开原条目，保留历史。只读查看不改状态；单独重新实测当前全部未解决问题通过后仍可关闭。

## 原因与修改

旧流程只看正文/评论是否写入，把关闭的 Issue 上存在补充也判作完成。导入器新补充还可能残留旧关闭依据。真实 Gogs #2 确认了该情况。

- publisher/native_gogs.py：身份和 CSRF 约束的原生 HTTP 重开，无浏览器。
- publisher/marketplace.py：内容和 open 作为联合完成条件；持久回执区分评论写入与状态重开，丢响应先读回，不重复 POST。
- plugin-importer/feedback.py：补充时清除旧关闭依据；pending_update 只有内容匹配且 open 才完成；重提关闭报告复用原 Issue。
- publisher/forge.py：通用 API Issue 创建、编辑、评论的 open 后置条件；新评论使已准备的关闭快照失效，状态查询只读。
- Skill、依赖、工作流同步更新；导入器最低要求 git-publisher 0.2.3。新增人工审批 0，未决审批 0。

## 本次反馈修复的验证

修复前新增 test_closed_issue_supplement_reopens_and_invalidates_old_close_evidence 在旧代码断言失败：closed != open。修复后 feedback 12 项及 Git Forge 25 项通过，覆盖重开、编辑、重复调用、丢响应、未知不重发和关闭依据失效。三份运行 Skill 结构校验通过；目录 17 插件、2 服务；其他 15 个插件和 2 个服务内容未变。

真实 Gogs 验收：经本次源码的 Git 发布器向 [Issue #2](https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox/issues/2) 追加后续问题说明，closed → open；再次执行相同动作，补充标记仍只有 1 条。未改变密码或创建 Token。原认证方法问题仍另行跟进，不宣称本次也已修复。

反馈生命周期缺陷记录在 [Issue #11](https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox/issues/11)；问题及修复证据增补后均保持 open，不因发布新版自动关闭。

## 完整回归与剩余限制

首轮完整回归 293 项，唯一失败是旧最低版本断言仍期待 0.2.1，实际正确要求 0.2.3；已修正并扩展为拒绝 0.2.0/0.2.1/0.2.2。该项单独及第二轮完整回归均通过。

第二轮完整 Windows 回归 293 项：290 通过，2 项按环境边界跳过，1 项未改动管理器的 test_concurrent_installs_are_deduplicated 报锁等待超时。栈证实 mutation_lock(timeout=10) 达到既有等待上限；为何该轮持锁超过上限尚未查明，不能把负载或磁盘作为确定原因。

该并发项随后保持原代码和断言，独立连续 3 次通过（4.490 秒）。记录在[独立管理器问题](https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox/issues/12)并保持打开；没有放宽锁保护或宣称偶发问题已修复。完整回归并非全绿，首轮和第二轮失败证据均保留；本次 Issue 流程相关测试均通过，不扩展修改管理器包。

测试使用临时 HOME、合成凭据、隔离 Git/API/浏览器，没有安装真实插件或部署服务。通用 GitHub 写入只有隔离夹具验证；不冒称真实 GitHub 写入或 Codex 加载验收。市场发布与本机加载分开，本次不改本机安装缓存、注册或账号配置；全局 AGENTS.md 同步补充重开规则。
