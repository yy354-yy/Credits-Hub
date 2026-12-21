"""账号归属（owner_user_id）的认领规则。

多用户模式下 Hub 里有两类账号：

* **共享账号**（``owner_user_id IS NULL``）：管理员在「账号管理」里登录的，所有用户都能借用；
* **私有账号**：普通用户自己登录的，只有本人（和管理员）能看到、能花额度。

认领只发生在「账号自己登录成功」的那一刻，且只认领还无主的账号 —— 绝不抢占别人的账号。
"""
from __future__ import annotations

from typing import Any

from ..db.connection import Database


def claim_account(db: Database, account_id: str | None, user_id: int | None) -> bool:
    """把无主账号划给 ``user_id``；返回是否真的写入了。"""
    if not account_id or not user_id:
        return False
    with db.write() as conn:
        cur = conn.execute(
            "UPDATE accounts SET owner_user_id=? WHERE id=? AND owner_user_id IS NULL",
            (int(user_id), account_id),
        )
        return cur.rowcount > 0


def claim_from_session(db: Database, payload: dict[str, Any] | None, user_id: int | None) -> bool:
    """登录会话轮询到 AUTHORIZED 时调用：把新建的账号划给发起登录的用户。"""
    if not payload or payload.get("state") != "AUTHORIZED":
        return False
    account = payload.get("account") or {}
    return claim_account(db, account.get("id"), user_id)


def owner_filter(user_id: int | None, is_admin: bool) -> int | None:
    """列表过滤用：管理员看全部返回 None，普通用户只看自己。"""
    return None if is_admin else user_id


__all__ = ["claim_account", "claim_from_session", "owner_filter"]
