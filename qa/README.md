# qa/｜AI Credits Hub 验收工作区

维护：额度验收。只写本目录；`backend/`、`frontend/`、`docs/`、`deploy/`、`CONTRACT.md` 等一律只读。

## 1. 目录

| 路径 | 用途 |
|---|---|
| `TEST-MATRIX.md` | 主验收矩阵（T01–T25、P01–P15、A01–A10、D01–D10、N01–N08；§9 为 A/D 可执行命令） |
| `api/` | 单条用例证据（`Txx.md`、`Pxx.md`、`Axx.md`、`Dxx.md`） |
| `deploy-review.md` | deploy/ 与 docs/08/CONTRACT 的静态一致性审查（Docker 未实测） |
| `scripts/` | 可重复验收脚本（无第三方依赖，只写 `qa/`） |
| `e2e/` | Playwright 用例（等前端/后端就位后补；依赖装在 qa/package.json） |
| `screenshots/` | 四尺寸截图 |
| `logs/` | 脚本与服务日志、pytest/Playwright 原始输出 |
| `artifacts/` | 基线哈希、OpenAPI、备份等 |
| `tmp/` | 临时 DB/密钥/崩溃点记录（验收结束可清理） |

## 2. 当前状态（2026-12-16）

- 矩阵首版已建：68 条；`matrix_check.py` 结构检查通过。
- `network_guard.py --static` 已跑：0 命中（backend 尚未交付，frontend/deploy 无真实平台 host 字符串）。
- `deploy-review.md` 已完成静态审查；**Docker 构建/运行/容器资源均未测**（本机无 Docker）。
- Playwright 依赖与配置已建，**尚未 `npm ci`、未安装浏览器**（本轮禁止联网；等总控许可或离线包）。
- 后端未就位：API/前端用例保持 `阻塞`，不伪造 PASS。

## 3. 常用命令（项目根执行）

```powershell
# 矩阵结构与覆盖率自检
python qa/scripts/matrix_check.py

# 网络边界：静态扫描（可立即跑）
python qa/scripts/network_guard.py --static

# 网络边界：包装后端进程，阻断并记录非 loopback（后端就位后）
python qa/scripts/network_guard.py --wrap --workdir backend -- python -m uvicorn app.main:app --host 127.0.0.1 --port 8080 --workers 1

# 崩溃/恢复（只操作 qa/tmp DB）
python qa/scripts/crash_recovery.py --db qa/tmp/qa.db --scenario queued --phase mutate
# 重启后端后
python qa/scripts/crash_recovery.py --db qa/tmp/qa.db --scenario queued --phase verify

# 前端 E2E（依赖就位后；后端需先运行）
cd qa
npm ci
npx playwright install chromium
$env:QA_BASE_URL = 'http://127.0.0.1:8080'
npm test
```

## 4. 证据与判定

- PASS/FAIL 必须有真实命令输出与证据文件；未测必须写原因与替代证据；阻塞必须写缺什么。
- 不修改被验收代码；缺陷只记录复现命令、脱敏请求/响应、期望 vs 实际，交额度总控返工。
- 不访问真实平台、不采集凭据、不部署、不推送；外网请求（除 localhost）为 0。
- 测试数据只用 `CONTRACT.md` §8 的 10 个 mock 账号与 synthetic 夹具。
