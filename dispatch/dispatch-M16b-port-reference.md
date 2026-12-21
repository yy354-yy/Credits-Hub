业主批准「直接移植开源实现，保证质量」。参考仓库源码已由总控下载到项目内，可直接读：

dispatch/reference/workbuddy-checkin/
  - workbuddy_checkin.py   （35KB，含 refresh_token / ensure_token_valid / is_session_dead / billing_base / http_post_json / billing_headers 等）
  - login.sh               （24KB，含 auth state / 轮询 token / 取账号信息 / 保存凭据）
  - login_quick.py         （8KB，完整登录流程的最小实现）
  - README.md / LICENSE    （MIT）

要求：
1) 原样移植核心函数，不要自己设计流程：auth state 获取、token 轮询、账号信息获取、refresh 调用、过期判定、失效判定（12153 或 Offline user session not found）、CN/Global base 选择、header 构造、轮询间隔与 15 分钟上限、到期前 24h 窗口。协议细节以源码为准；我们自己的 API 形状以 CONTRACT §12 为准。
2) 只允许替换这几层：JSON 文件存储改为现有加密 SQLite 凭据（CLI_AUTH，按 account_id）；终端交互改为服务端后台轮询（浏览器只拿 auth_url 和状态）；print/通知改走现有 outbox；日志脱敏（token 永不出现）。
3) 每个移植函数在 docstring 标注来源文件与函数名；根 NOTICE 由总控写，你不用管许可证文本。
4) 顺序不变：先交登录会话（auth/sessions + accounts/{id}/login），再保持 keepalive。
5) 质量门槛：pytest 全绿；真实 refresh 至少跑一次并把新 token 写回（轮换不能丢）；真实登录会话由总控扫码验证。不要动 data/hub.db 现有账号，不要重启 8080。

如果你已经按自研方式写了部分，保留能用的、把协议细节对齐源码，不要为了更优雅偏离参考实现。
