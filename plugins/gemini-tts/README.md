# Gemini TTS 0.2.1

本地 Codex 插件，适用于 Windows 与 Python 3.11+，仅使用标准库。入口为 main.py，mcp.json 注册 gemini-tts，首次认证需要已启用的 windows-cowork。原有试听室可直接打开 [voices.html](voices.html)，也可运行 python -B gallery.py 重建。本地检索命令为 python -B main.py 温暖。

### 接入项目

在 [AI Studio](https://aistudio.google.com/apikey) 选择实际用于配音的项目。首次使用调用 tts_setup，把该项目的 API key 粘贴进本机遮罩窗。通过当前 Windows 用户 DPAPI 加密写入 %LOCALAPPDATA%/CodexToolbox/credentials/gemini-tts.dpapi。通过 Windows CoWork 核对已登记、启用的版本和内容摘要后启动。仅手动运行 python -B main.py setup --interactive 才会直接显示普通窗口。已配置 GEMINI_API_KEY 或 GOOGLE_API_KEY 的宿主优先使用环境变量，顺序如前。密钥仅在访问固定 Google 主机时以 x-goog-api-key 头发送。

tts_status 只看本地凭据来源。用户本人完成 Google 项目选择与条款确认。管理员可在 [项目控制台](https://aistudio.google.com/usage) 查看用量和限额，并在计费账号核实赠金规则。工具始终把可用额度、赠金适用性和实际费用视为未知。只在已授权的范围提交。单次文本最多 8000 字符、风格最多 500 字符，响应上限 64 MiB。当前支持 [3.8 Flash 和 Flash-Lite TTS](https://ai.google.dev/gemini-api/docs/speech-generation)，使用 v1beta Interactions API 与 store=false。服务的计费和数据处理规则以 [价格](https://ai.google.dev/gemini-api/docs/pricing) 和 [账单](https://ai.google.dev/gemini-api/docs/billing) 为准。

### 在 Codex 中使用

- list_voices 按预设名或中英文风格筛选。试听页含 4 个 Google 公开 Gemini 例子和 30 个 Chirp 3 HD 参考音，页面只在播放时读取公开样本，实际合成可能不同。
- voice_library 查询 [扩展音色库](https://ai.google.dev/gemini-api/docs/speech-generation#voice-library)，每页 1–30 项，默认 15。筛选示例为 {"language_code":["zh-CN"],"pitch":["medium","low"],"page_size":10}。下一页使用 page_token。结果可能包含当前项目自定义音色。get_voice_sample 读取已有提示词设计音色的官方 WAV。也可在 [Studio 音色库](https://aistudio.google.com/generate-speech) 试听。查询和读样本的收费情况未知。
- synthesize 支持 request_id、text、voice、style、model 和 billable_authorized。授权标记默认关闭；调用方必须先核实本次合成免费或在用户授权的赠金及预算范围内，或者已获得用户对潜在自付费用的明确授权。工具无法自行验证赠金覆盖、扣费顺序或账单余额，费用条件不明且可能自付时不得提交。只向 Google 发送指定台词、风格与语音参数，用量只返回响应里存在的计数。
- tts_receipt 以原 request_id 获取回执，读回并校验 RIFF、PCM 16 位单声道 24 kHz、非空帧、长度和 SHA-256。输出固定在 %LOCALAPPDATA%/CodexToolbox/gemini-tts/outputs。请按需要另存 WAV。

### 并发与故障

发送前在 SQLite 中独占预留本机业务编号，事务提交后再发一次 POST。相同编号相同输入读回，变更输入返回冲突。未决的相同输入跨编号也会被拦截。完成后再次明确要求生成时可换新编号。库中保存内容摘要、模型、音色和脱敏结果，正文和密钥仅留在内存，WAV 包含所读台词。超时、响应损坏、进程中断和服务器错误会保留 pending_or_unknown，先查原编号与官方用量，勿自动重发。当地目录或回执丢失、切换用户或机器时无法保证跨环境去重。HTTP 401、403、429 分别按认证拒绝、权限、额度或限速处理。请保留本地回执和已有文件。

离线测试运行 python -B -X utf8 -m unittest -v test_tts。使用临时目录、合成密钥和模拟响应。Windows DPAPI 需要已加载的用户配置。真实账号、接口、音质、赠金和计费需依据实际请求及项目账单另行验收。
