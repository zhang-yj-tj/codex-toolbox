# Ponytail · 节省额度

基于 Dietrich Gebert 的 Ponytail 5.4.0 改造的 Codex 插件，市场包版本 0.1.0。通过定位相关文件、集中读取、复用现有代码、减少冗余实现和按实际风险验证，降低开发过程中不必要的上下文和工具开销。

精简版提供一个可自动选用的 `$ponytail:ponytail` Skill，代码审查和项目审计按任务需要读取参考说明。可以在聊天中切换 `ponytail lite`、`ponytail full`（默认）、`ponytail ultra` 或 `ponytail off`。模式偏好依当前可用的对话内容生效。off 停用本 Skill 的可选工作指导，已经进入上下文的内容仍由宿主管理。

插件自身仅提供 Skill 和参考资料，无登录、运行时依赖、后台服务、全局 Hook 或额度统计。插件无法读取实际额度，消耗取决于任务、模型和宿主，暂无可以直接用于本插件的 Codex 节省额度实测数据。

上游使用 MIT 许可证。固定来源及原始材料见 [UPSTREAM.json](UPSTREAM.json)。
