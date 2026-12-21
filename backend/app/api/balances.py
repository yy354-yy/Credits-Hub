"""Balance endpoints (CONTRACT 5.6)."""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query, Request

from ..core.clock import now, parse_date
from ..core.errors import not_found, validation_error
from ..db import repositories as repo
from ..services import balances
from .deps import AuthContext, get_db, require_session

router = APIRouter(tags=["balances"])


@router.get("/balances")
def list_balances(
    request: Request,
    account_id: str | None = None,
    _auth: AuthContext = Depends(require_session),
):
    db = get_db(request)
    with db.read() as conn:
        if account_id:
            account = repo.get_account(conn, account_id)
            if account is None or account["archived_at"] is not None or (
                not _auth.is_admin and account["owner_user_id"] != _auth.account_owner_id
            ):
                raise not_found("账号不存在")
        return {"items": balances.list_views(conn, account_id, owner_user_id=_auth.account_owner_id)}


@router.get("/balances/history")
def balance_history(
    request: Request,
    account_id: str,
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = None,
    _auth: AuthContext = Depends(require_session),
):
    today = now().date()
    from_date = from_ or (today - timedelta(days=30)).isoformat()
    to_date = to or today.isoformat()
    try:
        parse_date(from_date)
        parse_date(to_date)
    except ValueError:
        raise validation_error("from/to 必须为 YYYY-MM-DD")
    if from_date > to_date:
        raise validation_error("from 不得晚于 to")
    db = get_db(request)
    with db.read() as conn:
        account = repo.get_account(conn, account_id)
        if account is None or account["archived_at"] is not None or (
            not _auth.is_admin and account["owner_user_id"] != _auth.account_owner_id
        ):
            raise not_found("账号不存在")
        return balances.history(conn, account=account, from_date=from_date, to_date=to_date)
