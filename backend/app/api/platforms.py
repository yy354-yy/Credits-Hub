"""Platform listing."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..db import repositories as repo
from .deps import AuthContext, get_db, require_session
from .serialize import platform_out

router = APIRouter(prefix="/platforms", tags=["platforms"])


@router.get("")
def list_platforms(
    request: Request,
    category: str | None = None,
    forwardable: bool | None = None,
    _auth: AuthContext = Depends(require_session),
):
    if category is not None and category != "forwardable":
        from ..core.errors import validation_error

        raise validation_error("category 只支持 forwardable")
    db = get_db(request)
    with db.read() as conn:
        rows = repo.list_platforms(conn)
        counts = repo.platform_account_counts(conn, owner_user_id=_auth.account_owner_id)
    items = [platform_out(row, counts.get(row["id"], 0)) for row in rows]
    if category == "forwardable" or forwardable is True:
        items = [item for item in items if item["forwardable"]]
    elif forwardable is False:
        items = [item for item in items if not item["forwardable"]]
    return {"items": items}
