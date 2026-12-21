# 派单：排查国际版 WorkBuddy 网关转发（HTTP 400 · 11128）与「暂无可调用模型」

日期：2026-12-20　派单人：额度总控　执行人：额度后端（deepseek-v4.1-flash）
写边界：只写 `backend/**` 与 `tests/**`；不要重启 8080、不要手动改 `data/hub.db`（真实外呼测试用当前运行中的 8080 接口/服务日志，允许读）。

## 业主原话

> 再检查一下为什么国际的workbuddy调用模型 支持签到和余额查询 · 暂无可调用模型
> 查看转发测试结果
> 国际站拒绝了网关请求（HTTP 400 · 11128）。以下为测试记录，不能据此判断账号的模型权限。
> 自动选择 · auto
> 限时免费 · DeepSeek V4.1 Flash、Hy4 Flash
> 消耗积分 · MiniMax M4
> Pro · GPT-6.3-Astra 失败

## 已知上下文（我已核对）

- 平台 `workbuddy_intl`（display_name「WorkBuddy 国际版」）在 manifest 中存在；账号 `acct-89731b7a4afd4f6495470a07f37b2d69`（label `yuyang9057@gmail.com`）`auth_status=VALID`、`enabled=1`、`live_enabled=1`，更新时间 1797708327。
- `gateway_usage` 里最近全部是 `zhima` / `workbuddy`（国内）的 200，**没有 workbuddy_intl 的 200 记录**；业主看到的是页面「转发测试」返回 `HTTP 400 · 11128`，以及模型列表下方「暂无可调用模型」。
- 国内 WorkBuddy 网关转发是 200 正常的（gateway_usage 154–157）。

## 要查/要做

1. 用真实账号（`acct-89731b7a…`，勿打印/落盘 token）在运行中的本机 8080 上复现国际版 WorkBuddy 的网关转发测试，拿到上游 400/11128 的完整响应体与请求（模型名映射、请求路径、请求头、body 字段差异 vs 国内版）。
2. 判断并修复：是模型 id/displayName 映射错（页面显示 `auto`、`DeepSeek V4.1 Flash`、`Hy4 Flash`、`MiniMax M4`、`GPT-6.3-Astra`，上游要的是别的 id？）、还是国际站要求不同字段/不同 endpoint/需要 req_source 之类、还是该账号对所列模型没权限。能修则修（适配器/网关/模型别名），并在 `backend/REPORT.md` 写清根因与依据。
3. 解释并修掉「暂无可调用模型」：这个文案什么时候出现？为何这些模型被过滤（能力探测？白名单？状态字段？）——如果 international 与 cn 的模型能力表不同，补上/按真实探测结果生成，不要写死错误常量。
4. 如果 11128 是上游账号/风控层面的拒绝（代码层面修不了），明确告诉我是哪种：给出上游原始 message 与判断依据，以及是否应当降级文案（例如不要显示「暂无可调用模型」而应显示账号/模型权限状态）。
5. 单测覆盖修复点；pytest 全绿。

## 交付

回信给我：根因、是否已修、改了哪些文件、真实复测结果（哪个模型/路径 200 或上游原文）、未测项。不要重启 8080，我负责重启并复测。
