# 固定依赖与业务契约

- 原创Python标准库MCP、共享Windows DPAPI状态及业务Skill，MIT，zhang-yj。
- playwright-core 1.66.0，Apache-2.0；vendor/playwright.json含来源URL、固定SHA-256及npm完整性值，PLAYWRIGHT-LICENSE/NOTICE保留原许可。只提取固定内容，不执行包安装器或下载浏览器。
- 邮件中心与OpenWrt短信服务是所有者已有的远程业务，不随此插件重新部署。接入字段依据实际源代码及运行页面/API；详细路径和已知副作用见Skill的references/contracts.md。
- 系统Chrome/Edge、Windows DPAPI、Python与Node由运行电脑提供，不分发系统浏览器，不把某次SSO有效期写死为永久有效。
- 0.1.1重新核对所有者SMS服务server.go/current.go/store.go/service.go的后台读取调用链及实际二进制；查询只读、后台更新的当前契约替代0.1.0查询副作用说明，发送字段和去重保持。
