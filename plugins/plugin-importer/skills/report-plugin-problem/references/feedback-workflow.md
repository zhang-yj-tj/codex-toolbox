# 自动Issue命令与数据

ENTRY是导入器根main.py。首次引导先由管理器安装git-publisher 0.2.5+；现有市场密码按引用复用，不复制或二次索要。收到 `LEGACY_LOGIN_MISSING` 时通过 `python ENTRY login` 实际请求本机遮罩窗；报告和回执不包含密码。密码验证与保存成功后按原状态核对、恢复当前任务，不为未知远端写入生成第二个报告。全部远端操作由Git插件承担。报告保存在源码之外。

## 报告

```json
{
  "plugin_id": "example-plugin",
  "plugin_version": "1.0.0",
  "signature": "component/native-action-not-recognized",
  "summary": "特定页面的原生按钮未被识别",
  "steps": ["准备合成测试页面与已登录角色", "调用指定读取工具", "观察动作列表缺少该按钮"],
  "expected": "返回绑定目标的原生动作ID",
  "actual": "页面存在按钮但动作列表不包含它",
  "environment": {"os": "Windows", "role": "teacher", "mode": "background"},
  "reproduction": {"reproduced": false, "status": "待实际复验；不要把模板示例当证据"},
  "impact": "当前已知受影响的操作范围",
  "frequency": "实际观察次数或尚不确定",
  "root_cause": "未证实；仅列已观察事实和有依据的假设",
  "fix_plan": "追踪识别分支，修复后重放最小复现并验证重复执行",
  "limitations": "不附账号、原库或原始敏感日志"
}
```

plugin_id须在市场中，版本为实际受影响版本；signature+occurrence保证同故障复用同id。缺环境/原因/复现等会标注未确认，不能伪造。原复现和后续补充都保持脱敏。

```text
python ENTRY feedback draft --repo REPO --input report.json
python ENTRY feedback submit --id ID
python ENTRY feedback sync --id ID
python ENTRY feedback check --repo REPO
```

不再需要--confirm。旧--confirm仅兼容校验内容摘要，不代表或要求人工批准；内容被改动时拒绝陈旧摘要。submit_unknown等状态不新建报告重发。

## 编辑与补充

```json
{"sections":{"root_cause":"实际证实的原因、证据与位置","fix_plan":"计划或已经实施的具体改动","reproduction":{"reproduced":true,"method":"填写实际执行的方法","observations":"真实观察"}}}
```

或单独补充：

```json
{"append":"新的脱敏观察、验证进度或修复思路；同内容使用同摘要去重"}
```

```text
python ENTRY feedback update --id ID --input update.json
```

sections修改原报告部分；append追加去重评论；title可按明确编辑需要修改。保留PLUGIN-FEEDBACK-ID，编辑前读取实际正文并核对原内容，不覆盖外部变化。新建、再次提交、sections编辑、append补充都以远端 open 为完成条件；已关闭就重开同一条，不重复开单。评论写入但仍 closed 时保持 update_unknown；sync只读，不自动改变状态。需要继续写操作时沿同一回执核验/完成重开，不重复POST。所有新增问题信息使旧关闭依据失效；补充修复记录也保持打开，另经原场景复验后单独准备并执行关闭。

## 仓库同步失败时保留可应用代码

先把审核过的统一差异补丁写入模块源码外的本地 JSON。新报告在原有 draft 结构中增加 patch 字段，已有 Issue 使用原 ID 执行 feedback update，输入仅包含 patch。示例中的基线和代码为合成数据，实际取自本次修复。

~~~json
{"patch":{"candidate_version":"0.3.11","base_commit":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","validation":"临时目录重放，已验证修复后的返回值。主源发布缺登录，其他平台尚未核实。","diff":"--- a/plugins/demo/main.py\n+++ b/plugins/demo/main.py\n@@ -1 +1 @@\n-return 0\n+return 1\n"}}
~~~

必须包含准确路径、完整改动、基线和验证记录。预先在对应基线的独立目录执行 git apply --check，再做回归。Python 源码中从受支持的无参数凭据读取函数取值，或仅按变量名读取环境，补丁会保留原行。凭据字面值、含默认口令的环境读取、带敏感参数的链接与二进制补丁会被拦截。无法确认安全的行留在私有工作目录复核，明确记录“补丁未提交”，不要把截断的片段当完整补丁。不要使用真实业务数据。过大的补丁按可独立复验的文件分批续交并逐段核对，单个 JSON 上限 128 KiB。更新前先落盘原报告内的 patch_draft，not_submitted 代表尚未提交，submission_unknown 先 sync 检查原标记。恢复登录后按原报告、原补丁内容核对再继续，不用新 ID。已有原报告时先查重，重复 draft 可保存待补交的补丁，须继续在原 Issue 上 update。读回评论中的补丁和 open 后才报告补交成功。发布恢复后另行记录各仓库实际提交及版本，原问题未完整复验时保持打开。

## 实测修复与关闭

涉及插件或配套组件源码修改时，执行 import-plugin 的 AGENTS.md 同步审查，记录根开发规则与全局分发模板是否需要修改以及依据。需要改动的仓库文件与修复一起提交，并更新对应 `IMPORT_REVIEW.md`；只有查询、反馈或状态同步时不产生无关源码改动。

```json
{
  "resolution": "修复思路及为何能解决原故障",
  "root_cause": "由实际复现证实的原因",
  "changes": "具体文件、关键行为变化与保留行为",
  "validation": "实际执行的原复现与回归，分别说明真实平台/模拟范围",
  "fix_commit": "实际修复提交",
  "fixed_version": "实际发布版本",
  "verification": {
    "passed": true,
    "original_reproduction": "实际复现前失败记录；不得照抄模板",
    "after_fix": "实际重放后的通过观察",
    "method": "实际工具、步骤及证据位置"
  },
  "limitations": "未验收的剩余范围"
}
```

```text
python ENTRY feedback prepare-close --id ID --input fix-evidence.json
python ENTRY feedback close --id ID
```

无人工等待；代码要求实际验证声明及具体观察，Agent必须来自真实工具实测，不能自己编造。未满足就update补充并保持打开。close写修复记录并关闭、读回；已关闭不重复评论。版本变化不是验证通过。关闭前正文变化会拒绝，需要重新理解并实测。
