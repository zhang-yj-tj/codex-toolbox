# 问题记录命令与数据

使用插件根 `main.py`，Python 3.11+。Windows 默认记录在 `%LOCALAPPDATA%/CodexToolbox/plugin-importer/feedback`，其他平台默认 `~/.local/share/codex-toolbox/plugin-importer/feedback`。可用 `--feedback-home DIR` 指定隔离数据目录。目录和加密凭据位于安装包之外，更新时保留。本地记录可以跨会话继续使用；跨电脑不自动同步本地记录。

## 报告格式

```json
{
  "plugin_id": "watermarks-remover",
  "plugin_version": "0.1.0",
  "signature": "clean/png/operation-error",
  "summary": "清理 PNG 时返回错误",
  "steps": ["输入最小测试文件", "执行清理并核对结果"],
  "expected": "生成清理副本",
  "actual": "未生成，返回错误",
  "environment": {"os": "Windows", "python": "3.12"},
  "error": "仅保留必要且已脱敏的错误摘要"
}
```

signature 是同一故障的稳定标识，避免每次把时间戳/机器目录当成新问题；相同 ID、版本、signature 和 occurrence（默认 1）确定同一记录。确实修复关闭后再次发生的独立事件可显式设置新的 occurrence，并在新预览中说明。不要为了绕过去重或超时状态自动换 occurrence。

辅助脱敏会移除常见认证行、令牌、密钥块、URL 凭据/查询/fragment 及个人路径；无法保证识别所有秘密，仍须人工检查完整预览。不自动上传源日志、附件或二进制文件。

```text
python ENTRY feedback draft --repo REPO --input report.json
python ENTRY feedback preview --id ID
python ENTRY feedback list
```

以上操作仅本地，不读密码、不请求 Gogs。draft 校验插件来自该市场，可记录实际使用的旧版本。同一问题尚在 draft 时可重跑 draft 修正内容，产生新摘要，使旧批准失效；已提交的记录不自动改远端正文。完整正文与 submit_digest 是本次确认对象；没有用户明确同意，停在这里。

```text
python ENTRY feedback submit --id ID --confirm SUBMIT_DIGEST
python ENTRY feedback sync --id ID
python ENTRY feedback check --repo REPO
```

submit 在确认摘要匹配之后才读取已有加密凭据，向固定 Gogs 建 Issue。当前 Gogs 0.14.4 的 Issue 表单允许 Basic 身份，使用真实 `_csrf` 表单字段及 Cookie；无登录绕过，不创建匿名入口，不改服务器权限。复用 0.1.3 的 setup，密码缺失时由本机遮罩窗口初始化；不把密码放报告、参数或输出。

固定仓库：`https://git.home.zhangyjfile.top:8088/toolbox/codex-toolbox`；账号 zhang-yj。不调用 GitHub、不创建 PR、不创建任何 Git 分支或工作树，也不改 main 源码来保存报告。源代码修复由当前任务直接在 main 原源码处理。

## 修复及关闭

```json
{
  "resolution": "具体修复内容",
  "validation": "原复现步骤的真实验证结果；说明模拟和真实平台边界",
  "fix_commit": "适用时填写实际修复提交",
  "fixed_version": "适用时填写实际修复版本"
}
```

resolution、validation 必填；其余字段可省略。版本升级不等于修复成功。

```text
python ENTRY feedback prepare-close --id ID --input fix-evidence.json
python ENTRY feedback close --id ID --confirm CLOSE_DIGEST
```

prepare-close 仅生成本地预览及 close_digest；必须展示并等待人确认后才 close。close 用原生评论表单写入修复证据并设置 status=close；读回状态，已处理记录不重复写。两种摘要不能互换，正文或关闭依据变化后旧批准失效。

## 重复请求和响应丢失

记录由跨进程锁与原子文件写入保护。提交前持久记录 submitting，远端通过正文首行 `PLUGIN-FEEDBACK-ID` 查找对应问题；在固定仓库内分页扫描 open/closed，摘要绑定预览内容。已存在时复用，不重复提出。

任何异常/超时后先读取远端：查到即同步结果；无法确认时保留 submit_unknown 或 close_unknown，不自动重复 POST。只读 sync 可以在下次会话恢复状态；未核验不等于失败。关闭评论带独立标识，若上次评论已到达而状态未关闭，新一次经人工确认的关闭只补状态，不重复评论。技术冲突/模板不匹配应报告问题，不盲目猜接口或跳过确认。

本次源码与测试不提出/关闭真实生产 Issue。真实账号表单仅可只读预检；首次真实提交与关闭仍分别等待用户确认。网页模板与认证行为需以目标服务器为准。
