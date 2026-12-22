# 来源与改造

- Han-maker-wp/xuexitong-cli-skill，固定提交 5d3cc47baff692ab67f4cc84c8e85c5730bfbc2e，MIT。运行副本 upstream/extract_questions.js，仅做 LF 换行规范化，保留原注释；用作学生题面/选项/图片读取。许可见 upstream/HAN-LICENSE。
- wearemy008/chaoxing-course-automation，固定提交 0542c0b429952dad4522bdba5051a4c369499383，MIT。bridge.cjs 的课程首页、iframe 和原生菜单导航沿用其方法并重写为受限入口。许可见 upstream/COURSE-AUTOMATION-LICENSE。未采用上游批量删除保护关闭、硬编码路径、自动接受所有弹窗或自动生成视频的流程。
- playwright-core 1.66.0，Apache-2.0，官方 npm 包固定 SHA-256：48c71e982a7bfa578df2dd534f26aab915d19e85ea7aa931ea550da25ef30890。压缩包、来源元数据和 LICENSE/NOTICE 位于 vendor/。不运行安装脚本、不包含浏览器二进制，实际运行时按摘要校验后受限解包到服务数据目录。完整包内保留其他第三方许可证。

source-evidence.zip 保存上述两份 MIT 来源的原始 Git 文件，用于审阅，不作为 Skill/MCP 指令加载。独立实现的角色 MCP、教师评分写回、预览及 SQLite 幂等日志为本项目 MIT 代码。

DanMo661/xuexitong-cli、Imccark/ai-xuexitong-grader 仅参与能力方案比较，未复制运行代码；不额外要求 mcp/requests/Crypto/pydantic、OCR 或外部 AI API。Codex 根据题目和评分量表生成建议，浏览器只负责取证、填写和核验。未取得明确项目许可的 Leoliny87/chaoxing-teaching-mcp、ZJHSteven/chaoxing-agent 未复制或打包。

上游链接：
https://github.com/Han-maker-wp/xuexitong-cli-skill/tree/5d3cc47baff692ab67f4cc84c8e85c5730bfbc2e
https://github.com/wearemy008/chaoxing-course-automation/tree/0542c0b429952dad4522bdba5051a4c369499383
https://registry.npmjs.org/playwright-core/-/playwright-core-1.66.0.tgz

0.4.0 的 readers.cjs 为原创 MIT 接入。附件对象元数据和下载方法依据实际页面引用的 /mooc2-ans/js/questionbank/preview-attach.js（只读检查，未分发脚本）及现有DOM：GET /ananas/status/{objectid} →对象匹配的下载地址。未运行页面提供的附件脚本或通用 onclick，没有新增第三方依赖。
# 0.4.5 inactive authentication window

The owned browser starts without an initial window, then uses the supported [Chrome DevTools Target.createTarget](https://chromedevtools.github.io/devtools-protocol/tot/Target/#method-createTarget) background-window path. The current Windows Chrome path is tested for first-display foreground protection, taskbar eligibility, actual authentication readiness and return to background. Unsupported or unverified inactive display returns a fixed limitation instead of a foreground fallback. Other host/browser versions require their own acceptance.
