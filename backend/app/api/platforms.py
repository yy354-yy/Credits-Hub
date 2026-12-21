"""Platform listing."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..db import repositories as repo
from .deps import AuthContext, get_db, require_session
from .serialize import platform_out

router = APIRouter(prefix="/platforms", tags=["platforms"])


@router.get("")
def list_platforms(request: Request, _auth: AuthContext = Depends(require_session)):
    db = get_db(request)
    with db.read() as conn:
        rows = repo.list_platforms(conn)
        counts = repo.platform_account_counts(conn, owner_user_id=_auth.account_owner_id)
    return {"items": [platform_out(row, counts.get(row["id"], 0)) for row in rows]}
