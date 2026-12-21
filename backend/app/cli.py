"""Admin CLI.

    python -m app.cli gen-key [--out PATH] [--force]
    python -m app.cli init-admin [--username U] [--password-stdin] [--force]
    python -m app.cli set-password [--username U] [--password-stdin]
    python -m app.cli migrate
    python -m app.cli export-openapi [--out PATH]

Passwords are read from getpass or stdin; they are never placed in argv,
printed, or written to logs.
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from .config import Settings
from .core.errors import ConfigError
from .core.security import CredentialCipher, generate_key_file, hash_password
from .db import repositories as repo
from .db.connection import Database
from .db.migrate import migrate


def _read_password(password_stdin: bool, *, confirm: bool) -> str:
    if password_stdin:
        line = sys.stdin.readline()
        password = line.rstrip("\r\n")
        if not password:
            raise ConfigError("stdin 中未读到口令")
        # Non-interactive automation pipes exactly one line; only ask for a
        # confirmation when a human is actually typing.
        if confirm and sys.stdin.isatty():
            second = sys.stdin.readline().rstrip("\r\n")
            if second != password:
                raise ConfigError("两次输入的口令不一致")
        return password
    password = getpass.getpass("请输入管理员口令（至少 8 字符）: ")
    if confirm:
        again = getpass.getpass("请再次输入口令: ")
        if again != password:
            raise ConfigError("两次输入的口令不一致")
    return password


def _validate_password(password: str) -> None:
    if len(password) < 8:
        raise ConfigError("口令至少 8 个字符")
    if len(password) > 256:
        raise ConfigError("口令过长")


def gen_key(settings: Settings, out: Path | None = None, force: bool = False) -> Path:
    target = out or settings.key_file
    if target.exists() and not force:
        raise ConfigError(f"密钥文件已存在：{target}（如确需覆盖请加 --force，旧密文将无法解密）")
    generate_key_file(target)
    return target


def init_admin(
    settings: Settings,
    username: str,
    password: str,
    *,
    force: bool = False,
) -> None:
    if not username or len(username) > 64:
        raise ConfigError("用户名长度必须为 1–64")
    _validate_password(password)
    db = Database(settings.db_path)
    migrate(db)
    with db.write() as conn:
        if repo.admin_exists(conn):
            if not force:
                raise ConfigError("管理员已存在；如需重置口令请运行 set-password")
            password_hash = hash_password(password)
            repo.update_admin(conn, username, password_hash)
            repo.revoke_all_sessions(conn)
            # 多用户模式：同名 users 行也要跟着改，否则旧口令仍能登录。
            conn.execute(
                "UPDATE users SET password_hash=?, updated_at=unixepoch() WHERE username=?",
                (password_hash, username),
            )
            conn.execute("DELETE FROM user_sessions")
        else:
            password_hash = hash_password(password)
            repo.create_admin(conn, username, password_hash)
            conn.execute(
                "INSERT INTO users(username, password_hash, role, enabled, created_at, updated_at) "
                "VALUES(?,?, 'admin', 1, unixepoch(), unixepoch()) "
                "ON CONFLICT(username) DO UPDATE SET password_hash=excluded.password_hash, "
                "role='admin', enabled=1, updated_at=excluded.updated_at",
                (username, password_hash),
            )


def set_password(settings: Settings, password: str) -> None:
    _validate_password(password)
    db = Database(settings.db_path)
    migrate(db)
    with db.write() as conn:
        admin = repo.get_admin(conn)
        if admin is None:
            raise ConfigError("管理员尚未初始化，请先运行 init-admin")
        repo.update_admin(conn, admin["username"], hash_password(password))
        repo.revoke_all_sessions(conn)
        # 多用户模式下登录主体是 users 表里的同名行：口令与旧会话必须一起更新，
        # 否则 CLI 改完口令旧会话还能用，用户也仍然只能用旧口令登录。
        conn.execute(
            "UPDATE users SET password_hash=?, updated_at=unixepoch() WHERE username=?",
            (hash_password(password), admin["username"]),
        )
        conn.execute("DELETE FROM user_sessions")


def export_openapi(out: Path) -> Path:
    from .main import create_app

    app = create_app()
    schema = app.openapi()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="AI Credits Hub admin CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("gen-key", help="生成 Fernet 凭据密钥文件（0600）")
    gen.add_argument("--out", type=Path, default=None)
    gen.add_argument("--force", action="store_true")

    init = sub.add_parser("init-admin", help="初始化单管理员")
    init.add_argument("--username", default=None)
    init.add_argument("--password-stdin", action="store_true")
    init.add_argument("--force", action="store_true", help="已存在时重置用户名与口令")

    setp = sub.add_parser("set-password", help="修改口令并撤销全部会话")
    setp.add_argument("--password-stdin", action="store_true")

    sub.add_parser("migrate", help="运行数据库迁移")

    export = sub.add_parser("export-openapi", help="导出 backend/openapi.json")
    export.add_argument("--out", type=Path, default=Path("openapi.json"))
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    try:
        if args.command == "gen-key":
            path = gen_key(settings, args.out, force=args.force)
            print(f"已生成密钥文件：{path}")
            return 0
        if args.command == "init-admin":
            username = args.username
            if not username:
                username = input("管理员用户名: ").strip()
            password = _read_password(args.password_stdin, confirm=True)
            init_admin(settings, username, password, force=args.force)
            print("管理员初始化完成。")
            return 0
        if args.command == "set-password":
            password = _read_password(args.password_stdin, confirm=True)
            set_password(settings, password)
            print("口令已更新，全部会话已撤销。")
            return 0
        if args.command == "migrate":
            version = migrate(Database(settings.db_path))
            print(f"schema_version={version}")
            return 0
        if args.command == "export-openapi":
            path = export_openapi(args.out)
            print(f"已导出 OpenAPI：{path}")
            return 0
    except ConfigError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - CLI must print a short safe message
        print(f"失败：{type(exc).__name__}", file=sys.stderr)
        return 1
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
