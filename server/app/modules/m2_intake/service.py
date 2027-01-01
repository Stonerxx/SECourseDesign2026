"""M2 入库与库位：入库登记、查重、取件码、库位推荐、上架、移位（《详细设计》3.2、4.1、4.2）。"""
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select, true
from sqlalchemy.orm import Session

from ... import models, security
from ...audit import BizError, audit
from ...config import DEFAULT_CONFIGS
from ...deps import get_roles
from ...serializers import location_hint, location_to_dict, parcel_to_dict
from ...models import IN_STOCK_STATUSES, to_iso
from ..m1_account.service import initial_password_hash
from ..m3_notify.service import emit
from ..m7_config.service import get_config_value


def _get_location(db: Session, location_id: str) -> models.Location:
    loc = db.execute(select(models.Location).where(models.Location.location_id == location_id)).scalar_one_or_none()
    if loc is None:
        raise BizError("LOCATION_NOT_FOUND", "库位不存在", 404)
    return loc


def _get_parcel(db: Session, parcel_id: str) -> models.Parcel:
    p = db.execute(select(models.Parcel).where(models.Parcel.parcel_id == parcel_id)).scalar_one_or_none()
    if p is None:
        raise BizError("PARCEL_NOT_FOUND", "包裹不存在", 404)
    return p


def _find_or_create_recipient(db: Session, phone: str) -> models.SysUser:
    """按已登记的手机号匹配收件人，
    没有则随首次入库自动开通（初始口令由部署环境提供）。"""
    matches = db.scalars(select(models.SysUser).where(models.SysUser.phone_enc == security.enc_phone(phone))
                         .limit(2)).all()
    if len(matches) > 1:
        raise BizError("RECIPIENT_AMBIGUOUS", "手机号关联多个账号，请核实收件人", 409)
    u = matches[0] if matches else None
    if u is None:
        if db.scalar(select(models.SysUser.user_id).where(models.SysUser.account == phone)):
            raise BizError("RECIPIENT_MISMATCH", "手机号与已有账号不符，请核实收件人", 409)
        u = models.SysUser(account=phone, display_name=security.mask_phone(phone), phone_enc=security.enc_phone(phone),
                           password_hash=initial_password_hash())
        db.add(u)
        db.flush()
        role = db.execute(select(models.SysRole).where(models.SysRole.role_code == "student")).scalar_one()
        db.add(models.SysUserRole(user_id=u.user_id, role_id=role.role_id))
    return u


def duplicate_check(db: Session, waybill_no: str) -> dict:
    p = db.execute(
        select(models.Parcel).where(models.Parcel.waybill_no == waybill_no,
                                    models.Parcel.status.in_(IN_STOCK_STATUSES))
    ).scalar_one_or_none()
    loc_code = None
    if p and p.current_location_id:
        loc = db.get(models.Location, p.current_location_id)
        loc_code = loc.location_code if loc else None
    return {"waybillNo": waybill_no, "inStock": p is not None,
            "parcelId": p.parcel_id if p else None, "locationCode": loc_code}


def register(db: Session, operator: models.SysUser, waybill_no: str, company: str | None,
             recipient_phone: str, size_type: str, recipient_id: str | None,
             courier_code: str | None = None) -> dict:
    dup = duplicate_check(db, waybill_no)
    if dup["inStock"]:
        raise BizError("DUPLICATE_WAYBILL", f"运单 {waybill_no} 已在库（状态/库位见查重接口）", 409)
    if recipient_id:
        recipient = db.get(models.SysUser, recipient_id)
        if recipient is None:
            raise BizError("RECIPIENT_NOT_FOUND", "收件人账号不存在", 404)
        if recipient.phone_enc != security.enc_phone(recipient_phone):
            raise BizError("RECIPIENT_MISMATCH", "收件人账号与手机号不符", 409)
    else:
        recipient = _find_or_create_recipient(db, recipient_phone)
    p = models.Parcel(waybill_no=waybill_no, company=company, courier_code=courier_code,
                      recipient_id=recipient.user_id,
                      recipient_phone_enc=security.enc_phone(recipient_phone), size_type=size_type,
                      status="ARRIVED", inbound_at=datetime.utcnow())
    db.add(p)
    db.commit()
    audit(db, operator.user_id, None, "入库", "SUCCESS", object_type="parcel", object_id=p.parcel_id,
          detail=f"包裹类型 {size_type}")
    loc = db.get(models.Location, p.current_location_id) if p.current_location_id else None
    return parcel_to_dict(p, loc, show_full_code=True)


def _location_type(size_type: str) -> str:
    return "BULKY" if size_type == "LARGE" else "SHELF"


def _check_location_type(parcel: models.Parcel, loc: models.Location):
    if loc.location_type != _location_type(parcel.size_type):
        raise BizError("LOCATION_TYPE_MISMATCH", "库位类型不符，大件请选择地面暂存位，小件请选择货架层位", 409)


def recommend_locations(db: Session, size_type: str) -> list[dict]:
    """库位推荐（《详细设计》4.2）：同类型、可用、占用少的优先，返回前 3 个。"""
    want = _location_type(size_type)
    rows = db.execute(
        select(models.Location)
        .where(models.Location.location_type == want,
               models.Location.status == "ACTIVE",
               models.Location.occupancy < models.Location.capacity)
        .order_by(models.Location.occupancy.asc(), models.Location.location_code.asc())
        .limit(3)
    ).scalars().all()
    return [location_to_dict(l) for l in rows]


def shelve(db: Session, operator: models.SysUser, parcel_id: str, location_id: str) -> dict:
    p = _get_parcel(db, parcel_id)
    if p.status != "ARRIVED":
        raise BizError("STATUS_CONFLICT", f"包裹状态为 {p.status}，不可上架", 409)
    loc = _get_location(db, location_id)
    _check_location_type(p, loc)
    if loc.status != "ACTIVE":
        raise BizError("LOCATION_UNAVAILABLE", f"库位 {loc.location_code} 不可用", 409)
    if loc.occupancy >= loc.capacity:
        raise BizError("LOCATION_FULL", f"库位 {loc.location_code} 已满", 409)
    now = datetime.utcnow()
    period_h = int(get_config_value(db, "storage.period_hours", DEFAULT_CONFIGS["storage.period_hours"]))
    # 取件码：库位码 + 4 位随机数字，全局唯一（《详细设计》4.1）
    code = None
    for _ in range(10):
        candidate = security.generate_pickup_code(loc.location_code)
        if not db.execute(select(models.Parcel).where(models.Parcel.pickup_code == candidate)).scalar_one_or_none():
            code = candidate
            break
    if code is None:
        raise BizError("CODE_GEN_FAILED", "取件码生成冲突，请重试", 500)
    p.status = "SHELVED"
    p.pickup_code = code
    p.current_location_id = loc.location_id
    p.shelved_at = now
    p.storage_deadline = now + timedelta(hours=period_h)
    loc.occupancy += 1
    db.add(models.LocationChange(parcel_id=p.parcel_id, to_location_id=loc.location_id,
                                 change_type="SHELVE", operator_id=operator.user_id, changed_at=now))
    # BR-03 上架后才通知；通知记录与上架状态同事务提交，实际发送由工作进程负责
    emit(db, p, "parcel_shelved",
         {"pickupCode": code, "location": location_hint(loc), "deadline": to_iso(p.storage_deadline)},
         recipient_id=p.recipient_id)
    db.commit()
    audit(db, operator.user_id, None, "上架", "SUCCESS", object_type="parcel", object_id=p.parcel_id,
          detail=f"库位 {loc.location_code}")
    return parcel_to_dict(p, loc, show_full_code=True)


def move(db: Session, operator: models.SysUser, parcel_id: str, location_id: str, reason: str | None) -> dict:
    p = _get_parcel(db, parcel_id)
    if p.status not in ("SHELVED", "OVERDUE"):
        raise BizError("STATUS_CONFLICT", f"包裹状态为 {p.status}，不可移位", 409)
    new_loc = _get_location(db, location_id)
    if new_loc.location_type != "HOLD":
        _check_location_type(p, new_loc)
    if new_loc.status != "ACTIVE" or new_loc.occupancy >= new_loc.capacity:
        raise BizError("LOCATION_UNAVAILABLE", f"库位 {new_loc.location_code} 不可用或已满", 409)
    old_loc = db.get(models.Location, p.current_location_id) if p.current_location_id else None
    p.current_location_id = new_loc.location_id
    if old_loc and old_loc.occupancy > 0:
        old_loc.occupancy -= 1
    new_loc.occupancy += 1
    db.add(models.LocationChange(parcel_id=p.parcel_id, from_location_id=old_loc.location_id if old_loc else None,
                                 to_location_id=new_loc.location_id, change_type="MOVE",
                                 reason=reason, operator_id=operator.user_id, changed_at=datetime.utcnow()))
    db.commit()
    audit(db, operator.user_id, None, "移位", "SUCCESS", object_type="parcel", object_id=p.parcel_id,
          detail=f"{old_loc.location_code if old_loc else '-'} → {new_loc.location_code}")
    return parcel_to_dict(p, new_loc, show_full_code=False)


def search_parcels(db: Session, page: int, size: int, status: str | None, keyword: str | None) -> dict:
    cond = true()
    if status:
        cond = cond & (models.Parcel.status == status)
    if keyword:
        cond = cond & (or_(models.Parcel.waybill_no.contains(keyword),
                           models.Parcel.pickup_code == keyword))
    total = db.execute(select(func.count()).select_from(models.Parcel).where(cond)).scalar()
    rows = db.execute(
        select(models.Parcel).where(cond).order_by(models.Parcel.inbound_at.desc())
        .offset((page - 1) * size).limit(size)
    ).scalars().all()
    items = [parcel_to_dict(p, db.get(models.Location, p.current_location_id) if p.current_location_id else None,
                            show_full_code=False) for p in rows]
    return {"total": total, "items": items, "page": page, "size": size}


def get_parcel(db: Session, parcel_id: str, viewer: models.SysUser) -> dict:
    p = _get_parcel(db, parcel_id)
    roles = get_roles(db, viewer.user_id)
    is_staff = bool({"staff", "manager"} & set(roles))
    if not is_staff and p.recipient_id != viewer.user_id:
        raise BizError("OWNERSHIP_MISMATCH", "仅收件人本人或驿站工作人员可查看包裹详情", 403)
    loc = db.get(models.Location, p.current_location_id) if p.current_location_id else None
    return parcel_to_dict(p, loc, viewer_id=viewer.user_id, show_full_code=p.recipient_id == viewer.user_id)


def reprint_code(db: Session, operator: models.SysUser, parcel_id: str) -> dict:
    p = _get_parcel(db, parcel_id)
    if p.status not in ("SHELVED", "OVERDUE") or not p.pickup_code:
        raise BizError("NOT_SHELVED", "包裹未上架，无取件码可补打", 409)
    audit(db, operator.user_id, None, "补打取件码", "SUCCESS", object_type="parcel", object_id=p.parcel_id)
    return {"parcelId": p.parcel_id, "pickupCode": p.pickup_code}
