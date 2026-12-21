"""Read-only diagnostic for the CodeBuddy CLI login state (M10-B).

Prints, without ever printing the token itself:
* resolved auth-file path and whether it exists;
* token length, masked uid (last 4 only), domain, expiry;
* optionally (``--account-id``) the result of POST /authorization/cli and the
  non-secret fields of GET /authorization/status.

The token is never written to disk, printed or put in the HTTP response.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path

import httpx

try:  # Windows consoles may default to GBK; never fail on a diagnostic print.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

FILE_NAME = "Tencent-Cloud.coding-copilot.info"


def default_path() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "CodeBuddyExtension" / "Data" / "Public" / "auth" / FILE_NAME


def resolve_path(override: str | None) -> Path:
    if override:
        return Path(override)
    env = os.environ.get("HUB_CLI_AUTH_PATH", "").strip()
    if env:
        return Path(env)
    return default_path()


def mask_uid(uid: str | None) -> str | None:
    if not uid:
        return None
    return "***" + uid[-4:] if len(uid) > 4 else "***"


def jwt_exp(token: str) -> int | None:
    parts = token.split(".")
    if len(parts) != 3:
        return None
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
        exp = data.get("exp")
        return int(exp) if isinstance(exp, int) else None
    except Exception:
        return None


def inspect(path: Path) -> dict:
    info = {"path": str(path), "exists": path.is_file()}
    if not info["exists"]:
        return info
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        info["error"] = f"JSON 解析失败：{type(exc).__name__}"
        return info
    auth = data.get("auth") if isinstance(data, dict) else None
    account = data.get("account") if isinstance(data, dict) else None
    if not isinstance(auth, dict) or not isinstance(account, dict):
        info["error"] = "缺少 auth/account 段"
        return info
    token = auth.get("accessToken") or auth.get("access_token") or ""
    uid = account.get("uid") or account.get("userId")
    if not isinstance(token, str) or not token:
        info["error"] = "缺少 auth.accessToken"
        return info
    if len(token.split(".")) != 3:
        info["error"] = "accessToken 不是 JWT 形状"
        return info
    info.update(
        {
            "token_length": len(token),
            "jwt": True,
            "uid": mask_uid(str(uid) if uid else None),
            "nickname": account.get("nickname"),
            "domain": auth.get("domain"),
            "expires_at": jwt_exp(token),
        }
    )
    return info


def hub_call(base: str, account_id: str, username: str, password: str) -> int:
    client = httpx.Client(base_url=base.rstrip("/"), timeout=30.0, follow_redirects=False)
    try:
        login = client.post(
            "/api/v1/auth/login", json={"username": username, "password": password}
        )
        if login.status_code != 200:
            print(f"Hub 登录失败：HTTP {login.status_code}")
            return 2
        client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        response = client.post(f"/api/v1/accounts/{account_id}/authorization/cli")
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if response.status_code == 202:
            print(f"POST /authorization/cli -> 202 validate_job_id={payload.get('validate_job_id')}")
        else:
            print(
                f"POST /authorization/cli -> {response.status_code} "
                f"code={payload.get('code')} message={payload.get('message')}"
            )
        status = client.get(f"/api/v1/accounts/{account_id}/authorization/status")
        if status.status_code == 200:
            body = status.json()
            safe = {
                "auth_status": body.get("auth_status"),
                "mode": body.get("mode"),
                "external_account": body.get("external_account"),
                "expires_at": body.get("expires_at"),
                "last_probe_result": body.get("last_probe_result"),
            }
            print("GET /authorization/status -> " + json.dumps(safe, ensure_ascii=False))
        else:
            print(f"GET /authorization/status -> HTTP {status.status_code}")
        return 0 if response.status_code == 202 else 1
    finally:
        client.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CodeBuddy CLI 登录态只读诊断（不打印 token）")
    parser.add_argument("--path", default=None, help="覆盖 HUB_CLI_AUTH_PATH")
    parser.add_argument("--base", default=os.environ.get("HUB_BASE", "http://127.0.0.1:8080"))
    parser.add_argument("--account-id", default=None)
    parser.add_argument("--username", default=os.environ.get("HUB_ADMIN_USER", "admin"))
    parser.add_argument("--password", default=os.environ.get("HUB_ADMIN_PASSWORD"))
    args = parser.parse_args(argv)

    info = inspect(resolve_path(args.path))
    print(json.dumps(info, ensure_ascii=True, indent=2))
    if not info.get("exists") or info.get("error"):
        return 1
    if not args.account_id:
        print("（只做本地检查；加 --account-id 可调用 Hub 的 authorization/cli）")
        return 0
    if not args.password:
        print("未提供管理员密码：用 --password 或 HUB_ADMIN_PASSWORD", file=sys.stderr)
        return 2
    return hub_call(args.base, args.account_id, args.username, args.password)


if __name__ == "__main__":
    raise SystemExit(main())
