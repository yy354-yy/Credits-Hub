"""Local browser authorization helper for WorkBuddy CN (M10).

What it does
------------
1. Logs into the local Hub as the single admin (cookie + CSRF token).
2. Launches **the locally installed Microsoft Edge** through Playwright with a
   dedicated ``user_data_dir`` (never the user's daily browser profile).
3. Opens ``https://copilot.tencent.com`` and waits for the human to finish the
   real login (QR / SMS). Nothing is automated about the login itself.
4. Captures cookies plus only whitelisted ``localStorage`` keys and POSTs them
   to the Hub's SESSION_JSON endpoint. Encryption happens server-side.

Hard rules
----------
* No token, cookie value or session body is ever printed, logged or written to
  a file. Only counts, URLs of the Hub, and the returned job id are shown.
* ``--dry-run`` launches Edge and checks the CDP connection, then exits without
  navigating or capturing anything.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

HUB_BASE_DEFAULT = "http://127.0.0.1:8080"
TARGET_URL = "https://copilot.tencent.com"
STORAGE_HINTS = ("token", "authorization", "user")
_AUTH_COOKIE_NAMES = {
    "access_token",
    "authorization",
    "token",
    "x-token",
    "hy_user",
    "hy_token",
}
_BLOCKED_PATH_HINTS = ("login", "passport", "signin", "authorize")


def _storage_key_allowed(key: str) -> bool:
    lowered = key.strip().lower()
    return bool(lowered) and any(hint in lowered for hint in STORAGE_HINTS)


def _cookie_value_ok(cookie: dict) -> bool:
    return bool(cookie.get("name")) and cookie.get("value") not in (None, "")


def _looks_logged_in(url: str, storage: dict[str, str], cookies: list[dict]) -> bool:
    lowered_url = (url or "").lower()
    if any(hint in lowered_url for hint in _BLOCKED_PATH_HINTS):
        return False
    # 访客态也可能写入 user/短 token，必须要求足够长的令牌值
    has_storage_token = any(
        _storage_key_allowed(key) and len(str(value).strip()) >= 20 for key, value in storage.items()
    )
    has_auth_cookie = any(
        _cookie_value_ok(cookie)
        and str(cookie.get("name", "")).lower() in _AUTH_COOKIE_NAMES
        and "copilot.tencent.com" in str(cookie.get("domain", ""))
        for cookie in cookies
    )
    return has_storage_token or has_auth_cookie


def _probe_in_page(page, storage: dict[str, str]) -> list[int]:
    """在页面上下文里用当前登录态打一次只读状态接口，确认身份真的有效。

    返回 HTTP 状态码列表；401/-1 表示未登录或请求失败。只读、不带业务参数。
    """
    token = next(
        (
            str(value)
            for key, value in storage.items()
            if _storage_key_allowed(key) and len(str(value).strip()) >= 20
        ),
        None,
    )
    script = """
    async (token) => {
      const url = 'https://copilot.tencent.com/v2/billing/meter/checkin-activity-status';
      const out = [];
      const tryOne = async (extra) => {
        try {
          const headers = Object.assign({'Content-Type': 'application/json'}, extra || {});
          const r = await fetch(url, {method: 'POST', credentials: 'include', headers, body: '{}'});
          return r.status;
        } catch (e) { return -1; }
      };
      out.push(await tryOne(null));
      if (token) out.push(await tryOne({'Authorization': 'Bearer ' + token}));
      return out;
    }
    """
    try:
        result = page.evaluate(script, token)
    except Exception:
        return []
    return [int(x) for x in result] if isinstance(result, list) else []


def _capture_storage(page) -> dict[str, str]:
    script = """
    () => {
      const out = {};
      for (let i = 0; i < localStorage.length; i += 1) {
        const key = localStorage.key(i);
        if (!key) continue;
        const low = key.toLowerCase();
        if (low.indexOf('token') === -1 && low.indexOf('authorization') === -1
            && low.indexOf('user') === -1) continue;
        const value = localStorage.getItem(key);
        if (value !== null) out[key] = value;
      }
      return out;
    }
    """
    try:
        result = page.evaluate(script)
    except Exception:
        return {}
    return result if isinstance(result, dict) else {}


def _copilot_cookies(context) -> list[dict[str, Any]]:
    cookies = []
    for cookie in context.cookies():
        domain = str(cookie.get("domain") or "")
        if "tencent.com" not in domain:
            continue
        if not _cookie_value_ok(cookie):
            continue
        cookies.append(
            {
                "name": cookie.get("name"),
                "value": cookie.get("value"),
                "domain": domain,
                "path": cookie.get("path") or "/",
                "expires": cookie.get("expires"),
            }
        )
    return cookies


def _hub_login(base: str, username: str, password: str) -> httpx.Client:
    client = httpx.Client(base_url=base, timeout=20.0, follow_redirects=False)
    response = client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    if response.status_code != 200:
        client.close()
        raise RuntimeError(f"Hub 管理员登录失败（HTTP {response.status_code}）")
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return client


def _check_account(client: httpx.Client, account_id: str) -> str:
    # v1 没有 GET /accounts/{id}；用授权状态端点确认账号存在，再从列表取平台。
    response = client.get(f"/api/v1/accounts/{account_id}/authorization/status")
    if response.status_code != 200:
        raise RuntimeError(f"Hub 中不存在该账号（HTTP {response.status_code}）")
    platform_id = ""
    try:
        listing = client.get("/api/v1/accounts", params={"limit": 100})
        if listing.status_code == 200:
            for item in listing.json().get("items", []):
                if item.get("id") == account_id:
                    platform_id = str(item.get("platform_id", ""))
                    break
    except Exception:  # noqa: BLE001 - 平台识别失败不影响授权主流程
        platform_id = ""
    if platform_id != "workbuddy_cn":
        print(
            f"警告：账号平台是 {platform_id!r}，当前只读适配器仅实现 workbuddy_cn。",
            file=sys.stderr,
        )
    return platform_id


def _submit_session(
    client: httpx.Client,
    account_id: str,
    cookies: list[dict],
    storage: dict[str, str],
    expires_hint: str | None,
) -> dict:
    payload = {
        "session": {"cookies": cookies, "local_storage": storage},
        "source": "BROWSER_HELPER",
        "expires_hint": expires_hint,
    }
    response = client.post(
        f"/api/v1/accounts/{account_id}/authorization/session", json=payload
    )
    if response.status_code != 202:
        detail = ""
        try:
            detail = str(response.json().get("code", ""))
        except Exception:
            detail = ""
        raise RuntimeError(f"提交会话失败（HTTP {response.status_code} {detail}）".strip())
    return response.json()


def _profile_dir(account_id: str | None) -> Path:
    safe = "".join(ch for ch in (account_id or "dry-run") if ch.isalnum() or ch in "-_")
    directory = Path(tempfile.gettempdir()) / "hub-auth-helper" / (safe or "default")
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _run_browser(args, *, dry_run: bool) -> dict[str, Any] | None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(
            "缺少 Playwright。安装：cd backend && python -m pip install -r requirements-dev.txt\n"
            "（Playwright 仅授权助手使用，后端运行时不需要。）",
            file=sys.stderr,
        )
        raise SystemExit(2)

    profile = Path(args.user_data_dir) if args.user_data_dir else _profile_dir(args.account_id)
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            channel="msedge",
            headless=False,
            args=["--no-first-run", "--no-default-browser-check"],
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            cdp = context.new_cdp_session(page)
            cdp.send("Browser.getVersion")
            if dry_run:
                print(f"CDP ready: Edge 已启动（独立配置目录：{profile}），未导航、未抓取。")
                return None
            print(f"Edge 已启动，请在窗口中完成 WorkBuddy 登录：{TARGET_URL}", file=sys.stderr)
            page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=60_000)
            deadline = time.monotonic() + args.timeout
            last_note = 0.0
            next_probe = 0.0
            while time.monotonic() < deadline:
                storage = _capture_storage(page)
                cookies = _copilot_cookies(context)
                if _looks_logged_in(page.url, storage, cookies):
                    if time.monotonic() >= next_probe:
                        next_probe = time.monotonic() + 6.0
                        statuses = _probe_in_page(page, storage)
                        authenticated = any(
                            isinstance(s, int) and s > 0 and s != 401 and s < 500 for s in statuses
                        )
                        if authenticated:
                            print(
                                f"检测到有效登录态：cookies={len(cookies)} "
                                f"localStorage={len(storage)}（已通过只读探测，值不显示）",
                                file=sys.stderr,
                            )
                            return {"cookies": cookies, "local_storage": storage}
                        print(
                            "已捕获登录态但只读探测未通过（HTTP "
                            + ",".join(str(s) for s in statuses)
                            + "），继续等待…",
                            file=sys.stderr,
                        )
                now = time.monotonic()
                if now - last_note >= 15:
                    print("等待登录完成…", file=sys.stderr)
                    last_note = now
                page.wait_for_timeout(1500)
            raise TimeoutError(f"等待登录超时（{args.timeout}s）")
        finally:
            context.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="WorkBuddy CN 浏览器登录 → 加密会话 → 只读探测（本地助手）"
    )
    parser.add_argument("--base", default=os.environ.get("HUB_BASE", HUB_BASE_DEFAULT))
    parser.add_argument("--account-id", default=None)
    parser.add_argument("--username", default=os.environ.get("HUB_ADMIN_USER", "admin"))
    parser.add_argument(
        "--password", default=os.environ.get("HUB_ADMIN_PASSWORD"), help="或用 HUB_ADMIN_PASSWORD"
    )
    parser.add_argument("--timeout", type=int, default=300, help="等待人工登录的秒数")
    parser.add_argument("--expires-hint", default=None, help="ISO8601 过期提示（可空）")
    parser.add_argument("--user-data-dir", default=None, help="独立的 Edge 配置目录")
    parser.add_argument(
        "--dry-run", action="store_true", help="只启动 Edge 并确认 CDP 就绪，不登录、不抓取"
    )
    args = parser.parse_args(argv)
    args.base = args.base.rstrip("/")
    if args.timeout < 30:
        parser.error("--timeout 至少 30 秒")

    if args.dry_run:
        _run_browser(args, dry_run=True)
        return 0

    if not args.account_id:
        parser.error("非 --dry-run 模式必须提供 --account-id")
    if not args.password:
        parser.error("未提供管理员密码：用 --password 或环境变量 HUB_ADMIN_PASSWORD")

    try:
        client = _hub_login(args.base, args.username, args.password)
    except (httpx.HTTPError, RuntimeError) as exc:
        print(f"Hub 登录失败：{exc}", file=sys.stderr)
        return 2
    try:
        try:
            _check_account(client, args.account_id)
        except (httpx.HTTPError, RuntimeError) as exc:
            print(f"账号检查失败：{exc}", file=sys.stderr)
            return 2
        try:
            captured = _run_browser(args, dry_run=False)
        except TimeoutError as exc:
            print(f"未完成抓取：{exc}", file=sys.stderr)
            return 3
        assert captured is not None
        try:
            result = _submit_session(
                client,
                args.account_id,
                captured["cookies"],
                captured["local_storage"],
                args.expires_hint,
            )
        except (httpx.HTTPError, RuntimeError) as exc:
            print(f"提交失败：{exc}", file=sys.stderr)
            return 2
        job_id = result.get("validate_job_id")
        print(f"已提交（已加密入库）。只读探测任务：{job_id}")
        print("查看状态：GET /api/v1/accounts/{account_id}/authorization/status")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
