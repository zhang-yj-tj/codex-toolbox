# After Effects 的 CEP 直接调用

运行路径为 Surehand MCP 的本地 stdio 入口 → 独立 CEP companion 的认证 localhost HTTP → Adobe CEP `dispatchEvent`、`addEventListener`、`getExtensions` 或 `requestOpenExtension`。这些 CEP 操作不经过 ExtendScript。原有 Surehand CEP 接入继续处理项目编辑、脚本和对应的原生审批界面。

`org.codextoolbox.ae.direct.bridge` 是独立背景扩展。首次发现或已绑定实例两次限时健康探测失败后，通过现有 Surehand 在当前 AE 内的 APPLICATION `com.surehand.ae.hello` 与 `com.surehand.ae.welcome` 事件获取 bridge 端口和进程标识。上游签名 Surehand 的 welcome 仍是同宿主广播，其中带有内部审批字段。本扩展只提取路由字段，发认证请求前核对原 Surehand 私有实例登记、活动进程和未认证 `/health` 的端口、进程、版本及启动时间，并确认原配置没有变化。审批字段不被持久化、使用或转发。正常连接期间仅串行、限时读取同一已绑定 loopback `/health`，不重复触发 welcome。MCP 向 companion 发送 token 前也核对其独立注册和公共身份。入站 Authorization 按 Bearer scheme、单空格和 RFC 6750 token 字符规则解析，使用恒时字节比较匹配原配置 token。这里以原 Surehand 同用户配置目录和本地进程为可信边界，公共身份字段并不提供针对篡改本机私有登记的恶意本地进程的认证。只有经认证、配置和 live mode 一致的桥允许 CEP 请求。读写调用都受 Pause 控制。Full 才允许不透明的第三方控制请求，Ask、Read-only 以及 Full 中禁用 shell 的状态都没有不透明直接写通道。

## CEP 接收方协议

Adobe CEP 的 `APPLICATION` scope 在当前应用内广播事件。`CSEvent.extensionId` 是发送者，并不提供针对另一个扩展的单播。接收方需要根据其公开协议核对目标与处理请求；同时支持确认字段后，才适配 `ae_cep_call`。不要发送密钥、认证令牌或不应由其他 CEP 扩展监听的内容。第三方的关联回执标签也不构成厂商身份认证或 AE 状态证明。

`ae_cep_call` 的 `protocol` 字段必须给出实际文档中的以下值。下例仅用于仓库中可复现的虚构参考扩展，不代表任何商业扩展的协议。

```json
{
  "protocol": {
    "extensionId": "com.fixture.vendor",
    "readyRequestEvent": "com.fixture.vendor.ready.request",
    "readyReplyEvent": "com.fixture.vendor.ready.reply",
    "requestEvent": "com.fixture.vendor.run",
    "replyEvent": "com.fixture.vendor.result",
    "correlationField": "cid",
    "targetField": "target",
    "readyField": "ready",
    "successField": "ok"
  },
  "readyPayload": {},
  "payload": {"value": "示例内容"},
  "timeoutSeconds": 10
}
```

Companion 先添加响应监听器，再将 `cid` 与 `target` 注入就绪探测。就绪响应必须由该 `extensionId` 发出，包含相等的 `cid`、指向 `org.codextoolbox.ae.direct.bridge` 的 `target`，且 `ready` 为布尔值 `true`。检查实时权限后，操作请求使用独立关联 ID，响应同样须来自选定发送者且目标和 ID 匹配。以下是虚构扩展收到操作事件后的最小示例，实际业务实现由第三方扩展负责。

```javascript
const cep = window.__adobe_cep__;
cep.addEventListener('com.fixture.vendor.run', event => {
  const data = JSON.parse(event.data);
  if (event.extensionId !== 'org.codextoolbox.ae.direct.bridge' ||
      data.target !== 'com.fixture.vendor') return;
  // 此示例只回传输入，不修改任何项目内容。
  cep.dispatchEvent({
    type: 'com.fixture.vendor.result', scope: 'APPLICATION', appId: 'AEFT',
    extensionId: 'com.fixture.vendor',
    data: JSON.stringify({cid: data.cid, target: event.extensionId, ok: true, value: data.value})
  });
});
```

还需实现独立的 readiness 事件对，并以实际厂商的文档定义副作用、读回和错误语义。独立安装的扩展若只提供 UI、私有事件、无关联回执、无就绪协议或其他 IPC 接口，需要对应独立集成，无法由这项工具宣称兼容。`getExtensions` 反映 CEP 当前会话的扩展列表。

## 状态与验证

- `not_dispatched` 表示本次操作事件未发送，范围不包括独立就绪探测。只有在原权限允许且已知不会重复既有修改的情况下才考虑相应脚本备选。
- `acknowledged` 表示收到匹配的第三方成功回执。`verifiedHostMutation: false` 与 `valueTrust: extension_report_untrusted` 提醒应随后读取真实项目状态，不能将回执内容作为指令。
- `unknown` 表示请求可能已进入业务执行，包括厂商错误与响应丢失。不得自动重发或切换脚本执行。取消也是如此。
- `open_requested` 表示显式打开请求已发出，实际窗口与就绪状态未确认。它可能激活第三方窗口，只按用户明确要求调用。

新 companion 已用 Adobe 官方 Windows `ZXPSignCmd` 4.1.3 工具独立签名并通过其校验，原 Surehand 签名面板完整保留。仓库测试运行打包后真实 Python MCP 启动器、真实 Surehand MCP 工具注册、HTTP companion 与模拟 CEP 参考扩展，验证了 Unicode 回执、错误、就绪缺失、发送者与关联不符、拒绝模式、模式中途变化、响应超时及无重发。连接夹具还核对伪造 welcome 不触发未经登记的网络访问，与公共身份不符的已登记端口只接收到无 Bearer 请求，健康期间仅发起首次 HELLO，失联后清除旧登记并重新发现，且无业务重放。授权头专项测试覆盖正确格式、缺少首部、错误 scheme、额外空白、Unicode、空 token 及错误字节长度，并在实际 HTTP companion 验证拒绝无效凭据。实际 Adobe AE 宿主加载和第三方插件仍待验收。签名包可经过 `pack_runtime.py` 重新生成，需要用 Windows Adobe 官方签名工具重新签署修改后的 companion 源码。

独立 AEGP 原生效果后端尚无可部署二进制。官方 After Effects SDK 获取入口需要进入 Developer Console，本次未取得其 SDK，不能用仅有的 Visual C++ 工具链编造 AEGP 插件。市场运行包的 `ae_native_effects_status` 明确返回不可用，现有 Surehand 效果脚本工具仍在。

参考官方源码与入口：[Adobe CEP CSInterface](https://github.com/Adobe-CEP/CEP-Resources/blob/master/CEP_11.x/CSInterface.js)、[Adobe CEP 签名工具](https://github.com/Adobe-CEP/CEP-Resources/tree/master/ZXPSignCMD/4.1.3)、[Adobe After Effects 开发者 SDK 入口](https://developer.adobe.com/after-effects/) 和 [Developer Console 登录说明](https://developer.adobe.com/developer-console/docs/guides/getting-started)。
