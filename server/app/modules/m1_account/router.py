"""M1 账号与权限 —— HTTP 层（契约：OpenAPI 3.1 节）。"""
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from ... import schemas
from ...deps import ROLE_MANAGER, ROLE_STAFF, get_current_user, get_db, get_roles, require_role
from ...serializers import user_to_dict
from ...web import ok
from . import service

router = APIRouter(prefix="/auth", tags=["Auth"])
users_router = APIRouter(tags=["Users"])


@router.post("/login")
def login(body: schemas.LoginRequest, request: Request, db: Session = Depends(get_db)):
    data = service.login(db, body.account, body.password, request.client.host if request.client else None)
    return ok(data, "登录成功")


@router.post("/logout")
def logout(user=Depends(get_current_user), db: Session = Depends(get_db)):
    from ...audit import audit
    user.token_version += 1           # 令牌版本 +1：已签发令牌立即失效
    db.commit()
    audit(db, user.user_id, ",".join(get_roles(db, user.user_id)), "注销", "SUCCESS")
    return ok(None, "已注销（令牌已失效）")


@router.get("/me")
def me(user=Depends(get_current_user), db: Session = Depends(get_db)):
    return ok(user_to_dict(user, get_roles(db, user.user_id)))


@users_router.get("/users")
def list_users(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
               keyword: str | None = Query(None),
               _=Depends(require_role(ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.list_users(db, page, size, keyword))


@users_router.post("/users", status_code=201)
def create_user(body: schemas.UserCreateRequest, _=Depends(require_role(ROLE_MANAGER)),
                db: Session = Depends(get_db)):
    u = service.create_user(db, _, body.account, body.display_name, body.phone,
                            body.initial_password, body.roles)
    return ok(u, "账号已创建")


@users_router.put("/users/{user_id}/roles")
def set_roles(user_id: str, body: schemas.UserRolesRequest, _=Depends(require_role(ROLE_MANAGER)),
              db: Session = Depends(get_db)):
    return ok(service.set_roles(db, _, user_id, body.roles))


@users_router.patch("/users/{user_id}/status")
def set_status(user_id: str, body: schemas.UserStatusRequest, _=Depends(require_role(ROLE_MANAGER)),
               db: Session = Depends(get_db)):
    return ok(service.set_status(db, _, user_id, body.status))


@users_router.get("/roles")
def list_roles(_=Depends(require_role(ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.list_roles(db))
