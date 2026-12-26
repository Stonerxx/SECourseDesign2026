"""认证与角色依赖（ADR-0004：Bearer JWT + RBAC 四角色；停用即时失效）。"""
from collections.abc import Iterator

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models

bearer = HTTPBearer(auto_error=False)

ROLE_STUDENT = "student"
ROLE_STAFF = "staff"
ROLE_MANAGER = "manager"
ROLE_PROXY = "proxy"


def get_db(request: Request) -> Iterator[Session]:
    db = request.app.state.session_factory()
    try:
        yield db
    finally:
        db.close()


def get_roles(db: Session, user_id: str) -> list[str]:
    rows = db.execute(
        select(models.SysRole.role_code)
        .join(models.SysUserRole, models.SysUserRole.role_id == models.SysRole.role_id)
        .where(models.SysUserRole.user_id == user_id)
    ).scalars().all()
    return list(rows)


def _resolve_user(request: Request, db: Session, cred: HTTPAuthorizationCredentials | None) -> models.SysUser:
    if cred is None:
        raise HTTPException(status_code=401, detail="UNAUTHORIZED")
    try:
        payload = request.app.state.decode_token(cred.credentials)
    except Exception:
        raise HTTPException(status_code=401, detail="TOKEN_INVALID")
    user = db.execute(select(models.SysUser).where(models.SysUser.user_id == payload["sub"])).scalar_one_or_none()
    if user is None or user.status != "ACTIVE":      # 停用即时失效（ADR-0004）
        raise HTTPException(status_code=401, detail="ACCOUNT_DISABLED")
    if payload.get("tv") != user.token_version:      # 注销/重置口令后旧令牌失效
        raise HTTPException(status_code=401, detail="TOKEN_INVALID")
    return user


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
    cred: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> models.SysUser:
    return _resolve_user(request, db, cred)


def require_role(*allowed: str):
    def checker(
        request: Request,
        db: Session = Depends(get_db),
        cred: HTTPAuthorizationCredentials | None = Depends(bearer),
    ) -> models.SysUser:
        user = _resolve_user(request, db, cred)
        roles = get_roles(db, user.user_id)
        if not set(roles) & set(allowed):
            raise HTTPException(status_code=403, detail="FORBIDDEN")
        return user

    return checker
