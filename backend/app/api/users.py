"""User management. Admins manage everybody; a normal user can read/update self."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from ..core.errors import ApiError
from ..core.security import hash_password
from ..db import repositories as repo
from ..services import users as users_service
from .deps import (
    AuthContext,
    get_db,
    require_admin,
    require_admin_csrf,
    require_csrf,
    require_session,
)

router = APIRouter(prefix="/users", tags=["users"])


class UserCreateBody(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=512)
    role: str = Field(default="user", pattern="^(admin|user)$")


class UserPatchBody(BaseModel):
    password: str | None = Field(default=None, min_length=8, max_length=512)
    role: str | None = Field(default=None, pattern="^(admin|user)$")
    enabled: bool | None = None


class PasswordBody(BaseModel):
    old_password: str = Field(min_length=1, max_length=512)
    new_password: str = Field(min_length=8, max_length=512)


def _public(user: dict) -> dict:
    return {k: user[k] for k in ("id", "username", "role", "enabled", "created_at", "updated_at")
            if k in user}


@router.get("")
def list_users(request: Request, auth: AuthContext = Depends(require_session)):
    db = get_db(request)
    if auth.is_admin:
        return {"users": [_public(u) for u in users_service.list_users(db)]}
    me = users_service.get_user(db, int(auth.user_id or 0))
    return {"users": [_public(me)] if me else []}


@router.post("", status_code=201)
def create_user(request: Request, body: UserCreateBody,
                _auth: AuthContext = Depends(require_admin_csrf)):
    db = get_db(request)
    user_id = users_service.create_user(db, body.username, body.password, body.role)
    return {"id": user_id}


@router.patch("/{user_id}")
def patch_user(request: Request, user_id: int, body: UserPatchBody,
               auth: AuthContext = Depends(require_csrf)):
    if not auth.is_admin and user_id != auth.user_id:
        raise ApiError("FORBIDDEN", "只能修改自己", 403)
    if not auth.is_admin and (body.role is not None or body.enabled is not None):
        raise ApiError("FORBIDDEN", "角色和启用状态只有管理员可以改", 403)
    db = get_db(request)
    users_service.update_user(db, user_id, password=body.password, role=body.role,
                              enabled=body.enabled)
    return {"ok": True}


@router.delete("/{user_id}", status_code=204)
def delete_user(request: Request, user_id: int, auth: AuthContext = Depends(require_admin_csrf)):
    db = get_db(request)
    if user_id == auth.user_id:
        raise ApiError("CONFLICT", "不能删除当前登录的账号", 409)
    users_service.delete_user(db, user_id)
    return None


@router.post("/me/password")
def change_password(request: Request, body: PasswordBody,
                    auth: AuthContext = Depends(require_csrf)):
    db = get_db(request)
    user = users_service.authenticate(db, auth.username, body.old_password)
    if user is None:
        raise ApiError("AUTH_REQUIRED", "原密码不正确", 401)
    users_service.update_user(db, int(user["id"]), password=body.new_password)
    with db.write() as conn:
        repo.audit(conn, "user.password", None, "self service password change", actor=auth.username)
    return {"ok": True}


__all__ = ["router", "hash_password"]
