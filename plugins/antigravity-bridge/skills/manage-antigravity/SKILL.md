---
name: manage-antigravity
description: Set up the Antigravity CLI collaboration plugin with a native visual login manager and shared folder, reuse official OAuth, read real quota, and install/uninstall/enable/disable explicitly requested Antigravity plugins.
---

# 反重力登录、插件与额度

本Skill是安装引导。插件根ENTRY为本文件相对../../main.py。首次安装时运行python ENTRY setup，自动创建共享文件夹并打开可视化登录窗口；要求用户通过官方浏览器认证。已有官方CLI登录可直接复用，不重问密码、不复制Token、不强迫退出。宿主没有执行onboardingSkill时首次使用补做；不能声称manifest可以强迫宿主一定弹窗。仅开发、发布或格式校验不属于本机安装授权，不为测试修改真实配置。

双击main.py也会打开同一个窗口。UI提供共享目录、官方登录/复用、账号状态、真实额度与插件列表；先核对任务窗口，再使用相应工具。缺少CLI或Tk时报明确原因，需要官方安装完成后才能用；不偷偷下载安装器、关闭权限、启用付费API或读取浏览器Cookie。源码不含第三方收费内容；宿主原有模型额度照常消耗。

MCP未加载可用ENTRY --request REQUEST.json或--request-stdin调用同一实现。health与account_status不调用模型；quota查询使用官方agy usage --json。低于30%告诉用户但默认继续；只有用户明确要求才暂停本窗口CLI调用。额度为0停止本任务。额度无法查询说明unknown，不把不可用当零余额。

plugins(action=list)列出实际原生安装。安装、卸载、启停只在用户当前明确请求或用户已明确批准的安装任务内执行；不要因相关就擅自安装其他插件。对明确目标直接执行，不再加“是否继续”总确认。使用稳定request_id，不把超时当失败后重装；未知状态先用原request_id/列表核对。command succeeded与真实列表读回分别报告。

target可以是官方支持的插件目录、包/市场引用或安装来源。自建Gogs资源市场需先克隆既有antigravity-toolbox到用户工作区，读取catalog/catalog.json与摘要，选择真实plugins/<id>目录，原生validate --strict后再安装；不能把自定义catalog冒充官方Marketplace协议。用户只明确安装某个包时不连带装全部市场。

本人的反重力资源仓库：[公网](https://git.home.zhangyjfile.top:8088/zhang-yj/antigravity-toolbox)、[内网](https://git.lhome.zhangyjfile.top/zhang-yj/antigravity-toolbox)，main。CLI登录、插件写入和本机配置由官方CLI负责。不要将Gogs密码传给反重力。

消息与文件接口见同包[消息与文件任务](../delegate-to-antigravity/SKILL.md)。登录是平台认证的必要人工动作；已授权的调用不增设用户审批。需要退出/换号时仅按用户明确要求操作官方agy logout后重新登录，不能把网络故障当授权退出。
