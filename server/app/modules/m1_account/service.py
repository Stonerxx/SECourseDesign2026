"""M1 账号与权限：登录认证、令牌、账号维护、RBAC（《详细设计》3.1）。"""
from datetime import datetime, timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from ... import models, security
from ...audit import BizError, audit
from ...deps import get_roles
from ...serializers import role_to_dict, user_to_dict
from ...config import DEFAULT_PASSWORD, LOCK_MINUTES, LOCK_THRESHOLD


def initial_password_hash(password: str | None = None) -> str:
    if not password and not DEFAULT_PASSWORD:
        raise BizError("PASSWORD_REQUIRED", "请先为新账号设置初始口令", 400)
    return security.hash_password(password or DEFAULT_PASSWORD)


def login(db: Session, account: str, password: str, ip: str | None) -> dict:
    user = db.execute(select(models.SysUser).where(models.SysUser.account == account)).scalar_one_or_none()
    if user is None:
        audit(db, None, None, "登录", "FAILURE", detail="账号不存在", ip=ip)
        raise BizError("LOGIN_FAILED", "账号或口令错误", 401)
    now = datetime.utcnow()
    if user.locked_until and user.locked_until > now:
        audit(db, user.user_id, None, "登录", "FAILURE", detail="锁定中", ip=ip)
        raise BizError("ACCOUNT_LOCKED", f"连续失败次数过多，账号已锁定，请 {int((user.locked_until - now).total_seconds() // 60) + 1} 分钟后重试", 423)
    if user.status != "ACTIVE":
        raise BizError("ACCOUNT_DISABLED", "账号已停用", 403)
    if not security.verify_password(password, user.password_hash):
        user.failed_login_count += 1
        if user.failed_login_count >= LOCK_THRESHOLD:        # 连续失败达到阈值后锁定
            user.locked_until = now + timedelta(minutes=LOCK_MINUTES)
            user.failed_login_count = 0
        db.commit()
        audit(db, user.user_id, None, "登录", "FAILURE", detail="口令错误", ip=ip)
        raise BizError("LOGIN_FAILED", "账号或口令错误", 401)
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    db.commit()
    roles = get_roles(db, user.user_id)
    audit(db, user.user_id, ",".join(roles), "登录", "SUCCESS", ip=ip)
    return {"token": security.create_token(user.user_id, roles, user.token_version), "user": user_to_dict(user, roles)}


def create_user(db: Session, operator: models.SysUser, account: str, display_name: str,
                phone: str, password: str | None, roles: list[str]) -> dict:
    if db.execute(select(models.SysUser).where(models.SysUser.account == account)).scalar_one_or_none():
        raise BizError("ACCOUNT_EXISTS", "账号已存在", 409)
    role_rows = db.execute(select(models.SysRole).where(models.SysRole.role_code.in_(roles))).scalars().all() if roles else []
    u = models.SysUser(
        account=account, display_name=security.redact_text(display_name),
        phone_enc=security.enc_phone(phone),
        password_hash=initial_password_hash(password),
    )
    db.add(u)
    db.flush()
    for r in role_rows:
        db.add(models.SysUserRole(user_id=u.user_id, role_id=r.role_id))
    db.commit()
    audit(db, operator.user_id, None, "账号变更", "SUCCESS", object_type="sys_user", object_id=u.user_id,
          detail="创建账号")
    return user_to_dict(u, roles)


def list_users(db: Session, page: int, size: int, keyword: str | None) -> dict:
    cond = True
    if keyword:
        cond = or_(models.SysUser.account == keyword, models.SysUser.display_name.contains(keyword))
    total = db.execute(select(func.count()).select_from(models.SysUser).where(cond)).scalar()
    rows = db.execute(
        select(models.SysUser).where(cond).order_by(models.SysUser.created_at.desc())
        .offset((page - 1) * size).limit(size)
    ).scalars().all()
    items = [user_to_dict(u, get_roles(db, u.user_id)) for u in rows]
    return {"total": total, "items": items, "page": page, "size": size}


def set_roles(db: Session, operator: models.SysUser, user_id: str, roles: list[str]) -> dict:
    u = db.execute(select(models.SysUser).where(models.SysUser.user_id == user_id)).scalar_one_or_none()
    if u is None:
        raise BizError("USER_NOT_FOUND", "用户不存在", 404)
    role_rows = db.execute(select(models.SysRole).where(models.SysRole.role_code.in_(roles))).scalars().all()
    db.execute(delete(models.SysUserRole).where(models.SysUserRole.user_id == user_id))
    for r in role_rows:
        db.add(models.SysUserRole(user_id=user_id, role_id=r.role_id))
    db.commit()
    audit(db, operator.user_id, None, "账号变更", "SUCCESS", object_type="sys_user", object_id=user_id,
          detail=f"角色调整为 {roles}")
    return user_to_dict(u, roles)


def set_status(db: Session, operator: models.SysUser, user_id: str, status: str) -> dict:
    u = db.execute(select(models.SysUser).where(models.SysUser.user_id == user_id)).scalar_one_or_none()
    if u is None:
        raise BizError("USER_NOT_FOUND", "用户不存在", 404)
    u.status = status
    db.commit()
    audit(db, operator.user_id, None, "账号变更", "SUCCESS", object_type="sys_user", object_id=user_id,
          detail=f"状态置为 {status}")
    return user_to_dict(u, get_roles(db, user_id))


def list_roles(db: Session) -> list[dict]:
    return [role_to_dict(r) for r in db.execute(select(models.SysRole)).scalars().all()]
