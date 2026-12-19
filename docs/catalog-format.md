# 市场目录、插件和服务契约

## 原生市场目录

`.agents/plugins/marketplace.json` 使用 Codex 的市场格式。每项指向仓库根目录下的插件目录，包含安装和认证策略；路径相对于市场根目录，不相对于 `.agents/plugins/`。

本项目的 `catalog/catalog.json` 是扩展分发目录，Codex 不会自动解释它的服务字段。由管理器校验和执行。编辑器格式见 `schemas/catalog.schema.json`；运行时与 CI 使用标准库内置校验、内容验证和路径检查，不依赖 jsonschema。

## 插件记录

| 字段 | 含义 |
|---|---|
| id | 小写字母、数字及单连字符组成，匹配插件 manifest 的 name |
| version | 固定 `x.y.z`；匹配 manifest 版本 |
| path | 仓库内相对目录，禁止越界 |
| sha256 | 目录内容摘要，由 `lock-catalog` 生成 |
| platforms | windows、linux、darwin 中实际支持的平台 |
| services | 需要的服务 ID，管理器递归解析依赖 |
| title / description | 给模型和界面检索用的说明 |

管理器 0.2.2 的 list/plan 提供 `display_name`：优先读取插件 `plugin.json` 中的 `extensions.com.openai.interface.displayName`，再兼容 `.codex-plugin/plugin.json` 同字段，最后回退 catalog.title / id。list 的 title 同步为该展示名称，以兼容旧消费者；源 catalog 不变，id 始终用于安装命令，搜索同时支持展示名称与 ID。

管理器 0.2.3 还提供 `summary`：优先使用同一 interface.shortDescription，回退 catalog.description，不覆盖原 description。列表必须包含展示名称、版本和一句功能概述，搜索也匹配简介。

目录摘要算法：按相对路径排序，依次加入 `相对路径的 UTF-8 字节 + NUL + 文件内容 SHA-256 原始字节`，最后计算总 SHA-256。忽略 `.git`、`__pycache__`、`.pytest_cache`；拒绝符号链接和目录联接。文件换行也计入摘要，仓库用 `.gitattributes` 固定 LF。

## 服务记录

除了 ID、版本、描述、平台和 sha256，服务包含：

- `runner: python-http`：v1 唯一支持的生命周期协议。
- `entrypoint: main.py`：相对于该服务包目录的入口。
- `depends_on: []`：其他服务 ID。循环或不存在的依赖会被拒绝。
- `source.type: bundled` + `source.path`：源码随仓库一起分发。
- 或 `source.type: https-zip` + `source.url` + `source.archive_sha256`：从 HTTPS 下载固定 ZIP；ZIP 根目录直接放服务文件，不带外层目录。sha256 仍指解压后的目录摘要。

下载包上限 128 MiB，解压总大小上限 256 MiB，最多 10000 个 ZIP 条目。v1 只有通用 Python 源码包，没有按架构选择二进制文件的解析器。需要二进制的插件应先增加平台 artifact 选择能力及测试。

## python-http 服务契约

管理器通过当前 Python 解释器运行：

```text
python -B main.py --runtime-file ABS_PATH --data-dir ABS_PATH --instance RANDOM_ID --port 0
```

服务必须：

1. 只监听 `127.0.0.1`，让系统选择空闲端口。
2. 创建每实例随机凭据，原子写入 runtime JSON，字段包含 `service`、`version`、`instance`、`pid`、`port`、`token`。
3. `/health` 验证 `Authorization: Bearer TOKEN`，返回 service、version、instance。
4. `/shutdown` 仅接受经过认证的 POST，正常关闭并退出；重复停止由管理器判断已停止。
5. 日志不包含令牌；持久数据只写入指定 data-dir；不得自动删除用户数据。
6. 业务接口根据实际任务定义，不能把示例 `/message` 当作第三方 API 规范。

这是本项目的服务管理协议，不是 MCP 标准的一部分。MCP 适配器使用自己的标准 stdio 协议，再通过本机 HTTP 调用配套服务。

## 添加插件步骤

导入或更新第三方插件前，使用 [import-plugin](../plugins/plugin-importer/skills/import-plugin/SKILL.md) 检查实际包文件、Skill 引用和 MCP/服务调用链。所有导入的运行时 Skill 明确允许自动选择；人工审批断点及无法检查的区域必须报告，由所有者决定保留、具体改造或暂缓。将最终检查和决定记录为插件根目录的 `IMPORT_REVIEW.md`；不要以包简介或搜索无命中代替实际审阅。此流程也适用于导入 Skill 自身，发布不等于本机安装。

修改完成后重新审阅最终包，逐项记录上游保留、修改后保留、本次新增和已删除的断点；每项处理都需有适用的所有者明确决定及依据。用户限定数量/触发条件时必须核对。任何未决项或不符合限定的最终包仅能保留草稿，不提交发布分支/发布目录。发布前向所有者报告完整最终表；已获发布请求且全部有决定时无需再加泛化总审批。

每次新增、更新、融合或修复插件及配套组件，同时审查仓库根 `AGENTS.md` 的开发规则和 `docs/templates/AGENTS.md` 的全局分发模板。需要变化时在同一源码变更中修改仓库文件，并在对应插件的 `IMPORT_REVIEW.md` 分别记录是否需要修改、依据、实际变更和最终复核。分发模板保持通用；本机全局文件通过独立的明确操作管理。

1. 在 `plugins/ID/` 添加 portable `plugin.json`，按需添加 `skills/NAME/SKILL.md`、`mcp.json`、脚本与资源。
2. 新 Python 服务放在 `services/ID/main.py`，遵守上面的契约；保留原有第三方技术栈时先实现相应 runner，当前不支持的不能只写说明假装已部署。
3. 在原生市场和项目 catalog 中分别加记录，必要时加服务依赖。
4. 使用 `main.py lock-catalog` 更新摘要；提交前验证真实安装、服务失败和重复请求。
5. 服务内容或插件行为变更应提升版本；不要复用已发布版本号悄悄替换文件。

## 通知集成

以后添加邮件或短信插件时，复用用户提供的自托管 API。缺少 API 规范时停止在接口设计阶段，不猜测 URL、令牌、参数或成功码。凭据保存于服务端/本地用户配置；通知发送使用稳定业务事件 ID 防重复。当前示例不发送任何邮件或短信。

## 市场 Git 来源

顶层可选 `marketplace_source` 为不含内嵌密码、查询参数或 fragment 的 HTTP(S)/SSH Git URL。管理器将它与固定包一起保存到准备记录，并用于原生来源核对和 refresh；旧目录缺省时兼容原 GitHub 来源。来源更改需要审阅，不自动迁移本机原生市场注册，不修改插件加载缓存。
