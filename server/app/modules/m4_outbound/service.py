"""M4 出库与代取：核销（归属校验/幂等/剩余件数）、代取授权（《详细设计》3.4、4.3、4.4）。"""
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ... import models, security
from ...audit import BizError, audit
from ...deps import get_roles
from ...serializers import authorization_to_dict, location_hint
from ...models import IN_STOCK_STATUSES, to_iso
from ..m3_notify.service import emit
from ..m7_config.service import get_config_value


def _get_parcel(db: Session, parcel_id: str) -> models.Parcel:
    p = db.execute(select(models.Parcel).where(models.Parcel.parcel_id == parcel_id)).scalar_one_or_none()
    if p is None:
        raise BizError("PARCEL_NOT_FOUND", "包裹不存在", 404)
    return p


def _remaining_count(db: Session, recipient_id: str) -> int:
    return db.execute(
        select(func.count()).select_from(models.Parcel)
        .where(models.Parcel.recipient_id == recipient_id, models.Parcel.status.in_(IN_STOCK_STATUSES))
    ).scalar()


def _replay(db, existing, user, parcel_id, credential_type, credential):
    """首次查询和并发冲突的重试必须校验相同的操作人、包裹和凭证。"""
    if (existing.operator_id != user.user_id or existing.parcel_id != parcel_id
            or existing.credential_type != credential_type):
        raise BizError("IDEMPOTENCY_CONFLICT", "该幂等键已用于其他请求", 409)
    p0 = db.get(models.Parcel, existing.parcel_id)
    if credential_type == "PERSONAL":
        if p0 is None or not p0.pickup_code or credential != p0.pickup_code:
            raise BizError("CREDENTIAL_MISMATCH", "包裹与凭证不符", 403)
    else:
        auth = db.execute(
            select(models.PickupAuthorization)
            .where(models.PickupAuthorization.code_digest == security.digest_auth_code(credential))
        ).scalar_one_or_none()
        if auth is None or auth.authorization_id != existing.authorization_id:
            raise BizError("CREDENTIAL_MISMATCH", "授权码与首次请求不一致", 403)
    data = {"outboundId": existing.outbound_id, "parcelId": existing.parcel_id,
            "status": p0.status if p0 else "PICKED_UP",
            "remainingCount": _remaining_count(db, p0.recipient_id) if p0 and credential_type == "PERSONAL" else None,
            "message": "重复提交，返回首次结果"}
    return data, True


def checkout(db: Session, user: models.SysUser, parcel_id: str, credential_type: str,
             credential: str, idempotency_key: str, device_id: str | None) -> tuple[dict, bool]:
    """幂等核销（《详细设计》4.3）：重复提交返回首次结果；并发仅一次成功（唯一约束兜底）。"""
    # 1. 幂等键命中 → 返回首次结果
    existing = db.execute(
        select(models.OutboundRecord).where(models.OutboundRecord.idempotency_key == idempotency_key)
    ).scalar_one_or_none()
    if existing is not None:
        return _replay(db, existing, user, parcel_id, credential_type, credential)

    parcel = _get_parcel(db, parcel_id)
    roles = get_roles(db, user.user_id)
    is_staff = bool({"staff", "manager"} & set(roles))

    # 先校验凭证/授权归属（防错取、防重放），再校验包裹状态（状态冲突才报 409）
    authorization = None
    if credential_type == "PERSONAL":
        # UC-12 归属校验：凭证必须与包裹的收件人匹配（本人或员工代操作）
        if not parcel.pickup_code or credential != parcel.pickup_code:
            raise BizError("CREDENTIAL_MISMATCH", "包裹与凭证不符", 403)
        if not is_staff and parcel.recipient_id != user.user_id:
            raise BizError("OWNERSHIP_MISMATCH", "包裹与凭证不符，仅收件人本人可取", 403)
        credential_id = f"pickup:{parcel.parcel_id}"
    elif credential_type == "AUTHORIZATION":
        authorization = db.execute(
            select(models.PickupAuthorization)
            .where(models.PickupAuthorization.code_digest == security.digest_auth_code(credential))
        ).scalar_one_or_none()
        if authorization is None:
            raise BizError("AUTHORIZATION_NOT_FOUND", "授权码无效", 403)
        if authorization.parcel_id != parcel.parcel_id:
            raise BizError("AUTHORIZATION_MISMATCH", "包裹与凭证不符，授权码不属于此包裹", 403)
        now = datetime.utcnow()
        if authorization.status != "VALID":
            msg = {"USED": "码已使用", "REVOKED": "授权已撤销", "EXPIRED": "码已过期"}.get(authorization.status, "授权无效")
            raise BizError("AUTHORIZATION_INVALID", msg, 403)
        if authorization.valid_from > now:
            raise BizError("AUTHORIZATION_INVALID", "授权尚未生效", 403)
        if authorization.valid_to <= now:
            authorization.status = "EXPIRED"
            db.commit()
            raise BizError("AUTHORIZATION_EXPIRED", "码已过期", 403)
        if authorization.proxy_id and not is_staff and authorization.proxy_id != user.user_id:
            raise BizError("AUTHORIZATION_MISMATCH", "包裹与凭证不符，非指定代取人", 403)
        credential_id = f"auth:{authorization.authorization_id}"
    else:
        raise BizError("BAD_CREDENTIAL", "未知凭证类型", 400)

    if parcel.status not in ("SHELVED", "OVERDUE"):
        raise BizError("STATUS_CONFLICT", f"包裹状态为 {parcel.status}，不可核销", 409)

    # 2. 核销事务：状态迁移 + 出库记录 + 授权置已使用 + 幂等键唯一索引兜底
    now = datetime.utcnow()
    try:
        outbound = models.OutboundRecord(
            parcel_id=parcel.parcel_id,
            authorization_id=authorization.authorization_id if authorization else None,
            credential_type=credential_type, credential_id=credential_id,
            operator_id=user.user_id, occurred_at=now,
            idempotency_key=idempotency_key,
        )
        db.add(outbound)
        parcel.status = "PICKED_UP"
        if authorization:
            authorization.status = "USED"
            authorization.used_at = now
        if parcel.current_location_id:
            loc = db.get(models.Location, parcel.current_location_id)
            if loc and loc.occupancy > 0:
                loc.occupancy -= 1
        if authorization:
            proxy = db.get(models.SysUser, authorization.proxy_id) if authorization.proxy_id else None
            emit(db, parcel, "picked_by_proxy",
                 {"proxy": proxy.display_name if proxy else user.display_name, "time": to_iso(now)},
                 recipient_id=parcel.recipient_id)
        db.commit()
    except IntegrityError:
        db.rollback()
        # 并发同幂等键唯一约束冲突：对方已提交成功，返回首次结果
        dup = db.execute(
            select(models.OutboundRecord).where(models.OutboundRecord.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if dup is not None:
            return _replay(db, dup, user, parcel_id, credential_type, credential)
        raise BizError("CHECKOUT_CONFLICT", "核销冲突，请重试", 409)
    except Exception:
        db.rollback()
        raise

    audit(db, user.user_id, ",".join(roles), "核销", "SUCCESS", object_type="parcel", object_id=parcel.parcel_id,
          detail=f"凭证类型 {credential_type}")
    if authorization:
        remaining, message = None, "代取成功"
    else:
        remaining = _remaining_count(db, parcel.recipient_id)
        message = "全部出库完成" if remaining == 0 else f"出库成功，还剩 {remaining} 件未取"
    data = {"outboundId": outbound.outbound_id, "parcelId": parcel_id, "status": "PICKED_UP",
            "remainingCount": remaining, "message": message}
    return data, False


# ---------------------------------------------------------------- 代取授权（US-05/06/14/15、NFR-03）

def authorize(db: Session, user: models.SysUser, parcel_id: str, proxy_id: str | None, valid_hours: int) -> dict:
    parcel = _get_parcel(db, parcel_id)
    if parcel.recipient_id != user.user_id:
        raise BizError("OWNERSHIP_MISMATCH", "只能为本人包裹发起代取授权", 403)
    if parcel.status not in ("SHELVED", "OVERDUE"):
        raise BizError("STATUS_CONFLICT", "包裹不在可代取状态", 409)
    proxy = None
    if proxy_id:
        # 代取人可填：用户 ID / 学号账号 / 手机号（与前端表单口径一致）
        proxy = db.get(models.SysUser, proxy_id)
        if proxy is None:
            proxy = db.execute(
                select(models.SysUser).where(
                    (models.SysUser.account == proxy_id)
                    | (models.SysUser.phone_enc == security.enc_phone(proxy_id))
                )
            ).scalar_one_or_none()
        if proxy is None:
            raise BizError("PROXY_NOT_FOUND", "代取人账号不存在", 404)
    # BR-06：同一包裹同一时刻至多一条有效授权
    dup = db.execute(
        select(models.PickupAuthorization)
        .where(models.PickupAuthorization.parcel_id == parcel_id,
               models.PickupAuthorization.status == "VALID")
    ).scalar_one_or_none()
    if dup is not None:
        raise BizError("AUTHORIZATION_EXISTS", "该包裹已有有效授权，请先撤销再发起", 409)
    now = datetime.utcnow()
    code = security.generate_auth_code()
    auth = models.PickupAuthorization(
        parcel_id=parcel_id, recipient_id=user.user_id,
        proxy_id=proxy.user_id if proxy else None,
        code_digest=security.digest_auth_code(code),
        valid_from=now, valid_to=now + timedelta(hours=valid_hours),
        status="VALID", issued_at=now,
    )
    db.add(auth)
    db.commit()
    roles = get_roles(db, user.user_id)
    audit(db, user.user_id, ",".join(roles), "授权", "SUCCESS", object_type="pickup_authorization",
          object_id=auth.authorization_id, detail=f"包裹 {parcel_id}，有效期 {valid_hours}h")
    data = authorization_to_dict(auth)
    data["code"] = code          # 明文动态码只展示一次（《详细设计》4.4）
    return data


def revoke(db: Session, user: models.SysUser, authorization_id: str) -> dict:
    auth = db.execute(select(models.PickupAuthorization)
                      .where(models.PickupAuthorization.authorization_id == authorization_id)).scalar_one_or_none()
    if auth is None:
        raise BizError("AUTHORIZATION_NOT_FOUND", "授权不存在", 404)
    roles = get_roles(db, user.user_id)
    if auth.recipient_id != user.user_id and not ({"staff", "manager"} & set(roles)):
        raise BizError("OWNERSHIP_MISMATCH", "仅授权人可撤销", 403)
    if auth.status != "VALID":
        raise BizError("AUTHORIZATION_INVALID", "已使用或已撤销的授权不可再撤销", 409)
    auth.status = "REVOKED"
    auth.revoked_at = datetime.utcnow()
    db.commit()
    audit(db, user.user_id, ",".join(roles), "撤销授权", "SUCCESS", object_type="pickup_authorization",
          object_id=authorization_id)
    return authorization_to_dict(auth)


def get_authorization(db: Session, authorization_id: str, viewer: models.SysUser) -> dict:
    auth = db.execute(select(models.PickupAuthorization)
                      .where(models.PickupAuthorization.authorization_id == authorization_id)).scalar_one_or_none()
    if auth is None:
        raise BizError("AUTHORIZATION_NOT_FOUND", "授权不存在", 404)
    roles = get_roles(db, viewer.user_id)
    # 代取人只能使用 pickup-info，授权详情还包含收件人标识等管理字段。
    if auth.recipient_id != viewer.user_id and not ({"staff", "manager"} & set(roles)):
        raise BizError("OWNERSHIP_MISMATCH", "无权查看该授权", 403)
    return authorization_to_dict(auth)


def pickup_info(db: Session, authorization_id: str, viewer: models.SysUser) -> dict:
    """代取最小信息展示（US-15）：过期/撤销不显示任何包裹信息。"""
    auth = db.execute(select(models.PickupAuthorization)
                      .where(models.PickupAuthorization.authorization_id == authorization_id)).scalar_one_or_none()
    if auth is None:
        raise BizError("AUTHORIZATION_NOT_FOUND", "授权不存在", 404)
    roles = get_roles(db, viewer.user_id)
    if auth.recipient_id != viewer.user_id and auth.proxy_id != viewer.user_id and not ({"staff", "manager"} & set(roles)):
        raise BizError("OWNERSHIP_MISMATCH", "无权查看该授权", 403)
    now = datetime.utcnow()
    if auth.status == "VALID" and auth.valid_to <= now:
        auth.status = "EXPIRED"
        db.commit()
    if auth.status != "VALID" or auth.valid_from > now:
        raise BizError("AUTHORIZATION_INVALID", "授权未生效或已失效，无法查看包裹信息", 403)
    parcel = db.get(models.Parcel, auth.parcel_id)
    if parcel is None or parcel.status not in ("SHELVED", "OVERDUE"):
        raise BizError("AUTHORIZATION_INVALID", "授权已失效，无法查看包裹信息", 403)
    loc = db.get(models.Location, parcel.current_location_id) if parcel.current_location_id else None
    return {
        "authorizationId": auth.authorization_id,
        "parcelId": parcel.parcel_id,
        "parcelNo": parcel.waybill_no[-4:] if len(parcel.waybill_no) > 4 else "****",
        "locationCode": loc.location_code if loc else None,
        "locationHint": location_hint(loc) if loc else None,
        "verifyCode": security.mask_pickup_code(parcel.pickup_code) if parcel.pickup_code else None,
        "validTo": to_iso(auth.valid_to),
        "status": auth.status,
    }


def remaining(db: Session, user: models.SysUser) -> dict:
    count = _remaining_count(db, user.user_id)
    return {"recipientId": user.user_id, "remainingCount": count,
            "message": "全部出库完成" if count == 0 else f"还剩 {count} 件未取"}
