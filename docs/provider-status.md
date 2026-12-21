# 供应商接入核对

2026-12-20 按[参考项目渠道清单](https://github.com/Ebony-Vinyl/dsh-our-free-model/blob/main/docs/features.md)和各站公开说明核对。活动按账号、地区和套餐开放，卡片的“领取”只表示有领取接口。实际到账以当前账号的签到结果为准。

| 供应商 | 登录入口 | 免费签到及使用范围 |
| --- | --- | --- |
| [TRAE 国内版](https://docs.trae.cn/ide_plans-and-billing) | 选择已有的登录文件 | 免费会员每月登录赠送 500 积分，每日签到 50 积分，限时福利。尚未确认个人版开放扫码授权。 |
| [WorkBuddy 国内站](https://www.codebuddy.cn/docs/workbuddy/Pricing) | 扫码 | 国内体验版每月基础积分 500。未核实统一的每日签到额度。[国际站](https://www.workbuddy.ai/docs/zh/ide/Account/check-in-credits)独立扫码登录，免费档每日签到 25 积分。国际站按有效额度包查询余额。 |
| [Qoder 国内版](https://forum.qoder.com/t/qoder-cn-qoder-cn-ide/14123) | 个人访问令牌 | 官方回复说明签到限 Pro 试用和个人订阅。[国际版体验方案](https://docs.qoder.com/zh/account/pricing)支持限量基础模型，未确认免费签到。 |
| MiniMax Code | 官网设备码 | 国内站按活动返回值领取，国际站账号绑定未验证，客户端未见签到入口，列为待接入。未确认所有免费用户均有奖励。 |
| [OpenRouter](https://openrouter.ai/docs/use-cases/oauth-pkce) | 官网授权创建密钥 | 可查询密钥剩余美元限额，未设限额显示未知。[免费模型](https://openrouter.ai/docs/api/reference/limits)按请求数限流，无需签到。 |
| [DeepSeek](https://api-docs.deepseek.com/zh-cn/api/get-user-balance/) | API Key | 查询账户总可用余额，包含充值及赠金。优先显示人民币，无人民币时显示美元。 |
| [华为云码道](https://support.huaweicloud.com/offers-codeartsagent/codeartsagent_offers_0004.html) | 人工 | 已升级积分计费的个人体验版可在“限时福利”中每日领 50 积分，当天有效，活动截至 2026-12-31 北京时间。 |
| [千问办公](https://help.aliyun.com/zh/qwenwork/personal-benefits) | 人工 | 新用户首次进入个人版限时赠 300 积分，3 个月有效。新注册用户无每日登录赠送。 |
| [讯飞星火](https://www.xfyun.cn/doc/spark/HTTP调用文档.html) | API 口令 | 官网申请免费额度，具体模型、数量及期限以领取页面为准。 |
| [Gemini API](https://ai.google.dev/gemini-api/docs/pricing) | 待接入 | 部分模型设有免费层，受地区与项目限额约束。 |
| [Cline](https://docs.cline.bot/core-workflows/task-management) | 待接入 | 在 Cline 提供商下搜索 free，具体模型以实时列表为准。 |

## 使用说明

- 新增 OpenRouter 和 DeepSeek 仅用于校验及额度查询，未用于网关转发。新账号默认停用。授权后可在账号管理中启用并查询额度。
- OpenRouter 需要 HTTPS 或 localhost，允许官网弹窗。前后端同域部署时请确保可直接访问 `/openrouter-callback.html` 和 `/openrouter-callback.js`。重新授权会生成新密钥。如需吊销旧密钥，请在 OpenRouter 官方控制台处理。
- LobsterAI、Loomy、Raccoon、ZCode、Cline、Gemini 暂未核实可用的个人免费签到和自动领取流程，保留在暂未接入分类。
- 总览按应用时区和业务日期统计。签到入账仅采用真实成功任务返回的金额，同一账号同一天只算一次。已签但没有奖励凭据的记录不计入金额。余额按账号逐条展示，选中停用账号时仍可查看最近快照。
- 标记已处理对当前用户当天生效，不取消调度、不修改任务结果。恢复按钮恢复当天所有账号的提醒。
