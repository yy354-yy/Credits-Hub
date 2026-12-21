# M17 后端：真实账号永不进 mock + 扫码新账号默认真实执行（业主实测发现）

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/**`、`tests/**`、`backend/REPORT.md`。不改前端、qa、docs、根文档、CONTRACT；不要写 `data/hub.db`、不要重启 8080。

## 业主实测事实（2026-12-17 02:30）

1. 扫码登录两个流程都成功：`POST /accounts/{id}/login` 重登旧号（`authsess_3ffdc385`，AUTHORIZED，bound_account_id 正确）、`POST /auth/sessions` 新增第二个号（`authsess_e93c141a`，AUTHORIZED，account_id=acct-24f7097be0f24a428f386ef18ec85746，label 19310270029）。两条独立记录，旧号凭据未被覆盖。
2. 两个账号真实余额都可查：旧号 2300、新号 2000，`source=LIVE`。
3. 两个账号 `POST /accounts/{id}/token/refresh` 均返回 200 `{refreshed:true}`，有效期更新到 2027-01-13，轮换写回成功。
4. **问题**：新扫码账号 `live_enabled=0`，业主点「签到」产生 `CHECKIN / mode=SIMULATION` 任务，执行器把它送进 MockAdapter，mock 已按要求不生成假数据，于是任务 `NEEDS_HUMAN / CONTRACT_NOT_VERIFIED`，`safe_reason` 是「该账号没有显式模拟夹具；生产路径不生成模拟余额，请使用真实凭据或人工处理」——对真实账号来说这是错的路径和错误的人话。

## 要修

1. **真实凭据账号一律不走 mock**：凡是凭据 format 为 `CLI_AUTH`/`SESSION_JSON` 的账号，任何 operation（BALANCE、CHECKIN、VALIDATE、RECONCILE）**都不得**调用 MockAdapter，与 job.mode 无关。
   - 若真实执行双开关已开 → 直接走真实适配器（mode 记 LIVE 或按既有语义处理，但必须真执行）。
   - 若双开关未开 → `NEEDS_HUMAN`，`safe_reason` 用「真实执行未开启：请在账号/平台设置中开启」，**不得**出现「模拟夹具」「mock」字样。
   - 失败结果的 `evidence` 不得是 `MOCK_FIXTURE`；真实凭据账号的失败 evidence 用 `LIVE` 或 `null`。
2. **扫码登录建的账号默认 `live_enabled=1`**：官方授权拿到的就是真实凭据，默认即可真实执行；平台级开关仍要开（当前 workbuddy_cn 已开）。重登已有账号不改其 `live_enabled`。
3. **前端文案**：后端的 `safe_reason` 面向用户，禁止内部术语（mock/fixture/SIMULATION）；给出可操作的下一步。
4. **测试**：真实凭据 + SIMULATION + CHECKIN 不进 mock（断言 MockAdapter.balance/checkin 未被调用）；双开关关闭时文案不含 mock 字样；扫码建号默认 live=1；失败 evidence 非 MOCK_FIXTURE。全部 MockTransport/Mock 适配器桩，不联网。

## 验证

`cd backend && python -m pytest -q` 全绿（当前基线 165）。回报改动与测试结果。不要动业主已建的账号与凭据。
