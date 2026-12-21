# Animate 第三方扩展接口

animate_extension_status 读取独立 CEP-direct 心跳。Node 将请求写入现有 Documents/animate-mcp-bridge，文件使用 cep-request-<id>.json，原 JSFL 只读取 command-*。CEP 使用 fs.rename 认领为 cep-claim-*，新版面板保持 CEP 与 JSFL 两种心跳，将直接调用结果写入 cep-response-*。旧面板没有新版心跳时返回未执行，原文档工具仍适用。

animate_list_cep_extensions 枚举 CEP 扩展。animate_open_cep_extension 只用于明确的显示请求。用 animate_register_cep_protocol 登记厂商已公开的顶层 JSON 事件契约，然后经 animate_call_cep_extension 调用具体动作。登记范围为当前 MCP 会话。

| 登记字段 | 含义 |
|---|---|
| extension_id, protocol_name | CEP 列表中的扩展 ID 和本会话协议名 |
| request_event, response_event | 厂商公开的请求、响应事件类型 |
| request_id_field, response_id_field | 请求和回应中顶层相关 ID 字段 |
| action_field, args_field | 请求中动作名和 JSON 参数对象的顶层字段 |
| success_field | 回应中布尔成功字段 |
| actions | 厂商公开动作及 name 和 writes 属性 |

CEP 事件采用 APPLICATION scope，通过 CSInterface.dispatchEvent 发送，发送者是本桥面板。回应必须有原 request_id；出现扩展 ID 时也须匹配登记目标。广播可被同宿主其他监听者接收，匹配 ID 不能认证来源。不得发送凭据、令牌或其他秘密，第三方回应视为不可信数据。其他复杂厂商协议需要独立适配，闭源面板存在不能证明其任意私有动作可调用。

若 CEP 厂商接口不可用，已知公开 SWF 回调可用 animate_list_legacy_swf_panels / animate_call_legacy_swf_panel，底层通过 JSFL 的 fl.swfPanels 与 fl.getSwfPanel(name,false).call，不自动激活 SWF 面板。现有可查验的本地厂商 .jsfl 文件与命名函数可通过 animate_run_vendor_jsfl 执行，参数只允许字面量。脚本可具有宿主权限，按当前任务授权调用已核实的文件与函数。

每次请求使用独立或自动生成的 request_id，animate_get_extension_result 读回已有回执。保留原请求记录、认领和结果以支持去重，确认响应也只能报告 committed_unverified。收到 unknown 时检查 Animate 或厂商状态，没有自动补发或切换脚本；只有未知结果明确解决后按实际任务判断。Node 原子发布需本地文件系统支持硬链接，CEP 原子认领需原生 fs.rename。真实 CEP、厂商动作与宿主文档效果仍需联调。

[Adobe CEP 11 HTML 扩展手册](https://github.com/Adobe-CEP/CEP-Resources/blob/master/CEP_11.x/Documentation/CEP%2011.1%20HTML%20Extension%20Cookbook.md)
