# 2026-12-15 仓库所有者迁移

两个既有Gogs仓库由toolbox组织转到zhang-yj个人账号。市场名称仍分别是codex-toolbox和antigravity-toolbox；没有另建市场或仓库。

| 市场 | 公网Git主源 | 内网仓库页 |
|---|---|---|
| Codex | https://git.home.zhangyjfile.top:8088/zhang-yj/codex-toolbox.git | https://git.lhome.zhangyjfile.top/zhang-yj/codex-toolbox |
| 反重力 | https://git.home.zhangyjfile.top:8088/zhang-yj/antigravity-toolbox.git | https://git.lhome.zhangyjfile.top/zhang-yj/antigravity-toolbox |

修改可执行来源、manifest仓库/网站、Skill说明、发布检查与Issue表单路由；Codex管理器缺省来源也使用当前Gogs，不回退旧GitHub。原始第三方来源、归档、许可证、固定提交与配套服务地址不改。新版本清单和摘要同步更新。

## 凭据兼容

原共享DPAPI文件的加密熵与原source字段绑定。导入器和Git发布器仅在本地解密时兼容原标识，旧标识从不传给网络；所有Git和Issue请求使用新来源。兼容读取不重写密码文件、不创建另一份、不提示重输；不同账号、损坏或未知来源仍拒绝。新保存以当前来源绑定。没有自动迁移用户安装/缓存/原生市场登记。

## 最终断点复核

| ID/范围 | 最终处理 | 决定依据 |
|---|---|---|
| ADDR-OWNER-01 全部18个已上架包 | 更新仓库地址和补丁版本，无新增确认 | 所有者本次明确要求全部项目在zhang-yj名下、修正所有插件地址 |
| IMPORT-AUTH-01/共享密码 | 原认证权限不变，只读兼容旧加密标识 | 既有一次输入复用要求，以及本次地址迁移 |
| 发布与Issue | 继续现有Gogs main与既定Issue规则，不建仓、不重发历史草稿、不关闭无关Issue | 既有发布/反馈约定不变 |
| 其余插件内人工断点 | 全部保留既定触发条件，主动选择策略不变 | 本次只迁移地址，不改变业务流程或权限 |

待决项为空，未新增或删除人工审批；OS/平台权限仍属于外部机制。

## 版本

- git-publisher: 0.2.0 → 0.2.1
- toolbox-manager: 0.2.5 → 0.2.6
- plugin-importer: 0.3.0 → 0.3.1
- find-skills: 0.1.1 → 0.1.2
- grill-me: 0.1.1 → 0.1.2
- watermarks-remover: 0.2.1 → 0.2.2
- chaoxing-toolbox: 0.4.2 → 0.4.3
- mifblender: 0.1.0 → 0.1.1
- adobe-photoshop: 0.1.0 → 0.1.1
- adobe-after-effects: 0.1.0 → 0.1.1
- adobe-animate: 0.1.0 → 0.1.1
- adobe-illustrator: 0.1.0 → 0.1.1
- adobe-premiere: 0.1.0 → 0.1.1
- owner-ops: 0.1.0 → 0.1.1
- robot-messages: 0.1.1 → 0.1.2

## 验证结果

完整Windows隔离回归运行239项；首次有2条来源校验夹具错误地把新默认来源用作“错误来源”。将夹具改成明确不同的合成域名，未降低原断言或修改防串源行为；受影响管理器51项完整重跑，50通过、1真实Codex安装按既定边界跳过，其余188项在完整回归中通过。最终覆盖238通过、1跳过，未将失败运行描述为一次全绿。新增5项迁移测试覆盖全部manifest与计划来源、旧依赖拒绝、新旧真实临时DPAPI互通/不重写、损坏及跨账号拒绝、真实本地HTTP请求新Issue路由。

线上只读验证：公网两个新仓库200，个人账号页同时列出两个仓库；Git既有main可读取；两个内网仓库页面200；新Issue列表及创建表单可用。原共享密码文件被当前插件成功解密并完成同源认证，字节和修改时间均保持不变；不读取Token列表，不创建Token或真实测试Issue。只读Issue列表未发现打开项，不把本地草稿当远端Issue。

15个已上架插件及两份服务目录校验通过；两份服务的记录与内容摘要保持不变。全部已修改源码/说明已扫描旧组织网络目标，剩余仅两个命名明确的旧加密标识声明，均不用于网络。原始来源zip与既有Git历史保留。静态扫描报告中的固定用户名、运行时Authorization拼接和故意错误凭据测试夹具已逐项复核为非真实秘密；发布器还会用内存中的真实保存密码对本次所有变更做匹配拒绝，不回显值。

实际用户安装/原生市场源迁移/新会话工具加载未执行；宿主MCP权限、插件既定人工审批和数据保留策略不变。本次对工作区checkout的origin按明确迁移要求更新，不改已安装客户端。
