"""M6 滞留与看板：滞留清单/批量催取/退回、看板聚合快照、员工统计与排班（《详细设计》3.6；ADR-0009）。"""
import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ... import models
from ...audit import BizError, audit
from ...config import DEFAULT_CONFIGS
from ...deps import get_roles
from ...serializers import (location_to_dict, overdue_action_to_dict, parcel_to_dict,
                            shift_to_dict)
from ...models import IN_STOCK_STATUSES, to_iso
from ..m3_notify.service import emit
from ..m7_config.service import get_config_value


# ---------------------------------------------------------------- 滞留（US-11/19、BR-16）

def ensure_overdue(db: Session) -> int:
    """语义操作：保管期已到的已上架包裹迁入滞留态（EV-03）。"""
    now = datetime.utcnow()
    rows = db.execute(
        select(models.Parcel).where(models.Parcel.status == "SHELVED",
                                    models.Parcel.storage_deadline < now)
    ).scalars().all()
    for p in rows:
        p.status = "OVERDUE"
    db.commit()
    return len(rows)


def overdue_list(db: Session, page: int, size: int) -> dict:
    ensure_overdue(db)
    near_h = int(get_config_value(db, "storage.near_threshold_hours", DEFAULT_CONFIGS["storage.near_threshold_hours"]))
    now = datetime.utcnow()
    cond = (models.Parcel.status == "OVERDUE") | (
        (models.Parcel.status == "SHELVED") & (models.Parcel.storage_deadline < now + timedelta(hours=near_h)))
    total = db.execute(select(func.count()).select_from(models.Parcel).where(cond)).scalar()
    rows = db.execute(
        select(models.Parcel).where(cond).order_by(models.Parcel.storage_deadline.asc())
        .offset((page - 1) * size).limit(size)
    ).scalars().all()
    items = []
    for p in rows:
        days = max(0, (now - p.storage_deadline).days) if p.storage_deadline else 0
        d = parcel_to_dict(p, db.get(models.Location, p.current_location_id) if p.current_location_id else None,
                           show_full_code=True)
        d["overdueDays"] = days
        items.append(d)
    return {"total": total, "items": items, "page": page, "size": size}


REMINDER_TEMPLATE_CODES = ("overdue_remind", "overdue_near")


def _has_recent_reminder(db: Session, parcel_id: str, since: datetime) -> bool:
    return db.execute(
        select(models.Notification.notification_id)
        .where(models.Notification.parcel_id == parcel_id,
               models.Notification.template_code.in_(REMINDER_TEMPLATE_CODES),
               models.Notification.created_at > since)
        .limit(1)
    ).first() is not None


def auto_remind_overdue(db: Session, now: datetime | None = None) -> dict:
    """给即将到期的在库包裹发一次临期提醒，24 小时内不重复。"""
    now = now or datetime.utcnow()
    near_h = int(get_config_value(db, "storage.near_threshold_hours", DEFAULT_CONFIGS["storage.near_threshold_hours"]))
    interval_h = int(get_config_value(db, "overdue.remind_interval_hours", DEFAULT_CONFIGS["overdue.remind_interval_hours"]))
    since = now - timedelta(hours=interval_h)
    deadline = now + timedelta(hours=near_h)
    rows = db.execute(
        select(models.Parcel).where(models.Parcel.status == "SHELVED",
                                    models.Parcel.storage_deadline.is_not(None),
                                    models.Parcel.storage_deadline > now,
                                    models.Parcel.storage_deadline <= deadline)
    ).scalars().all()
    sent = skipped = 0
    for p in rows:
        if _has_recent_reminder(db, p.parcel_id, since):
            skipped += 1
            continue
        emit(db, p, "overdue_near", {"deadline": to_iso(p.storage_deadline)}, recipient_id=p.recipient_id)
        db.commit()
        sent += 1
    if sent:
        audit(db, None, None, "自动临期提醒", "SUCCESS", detail=f"发送 {sent} 条")
    return {"sent": sent, "skipped": skipped, "checked": len(rows)}


def remind(db: Session, staff: models.SysUser, parcel_ids: list[str]) -> dict:
    """批量催取：24 小时频控（BR-16），逐条返回结果。"""
    batch_id = uuid.uuid4().hex[:12]
    interval_h = int(get_config_value(db, "overdue.remind_interval_hours", DEFAULT_CONFIGS["overdue.remind_interval_hours"]))
    now = datetime.utcnow()
    results = []
    for pid in parcel_ids:
        p = db.execute(select(models.Parcel).where(models.Parcel.parcel_id == pid)).scalar_one_or_none()
        if p is None or p.status not in IN_STOCK_STATUSES:
            results.append({"parcelId": pid, "success": False, "code": "PARCEL_NOT_FOUND",
                            "message": "包裹不存在或不在库"})
            continue
        if _has_recent_reminder(db, pid, now - timedelta(hours=interval_h)):
            results.append({"parcelId": pid, "success": False, "code": "FREQ_LIMITED",
                            "message": f"{interval_h} 小时内已催取过"})
            continue
        days = max(0, (now - p.storage_deadline).days) if p.storage_deadline else 0
        db.add(models.OverdueAction(parcel_id=pid, overdue_days=days, action_type="REMIND",
                                    channel="sms-mock", operator_id=staff.user_id,
                                    result="已发送", batch_id=batch_id))
        emit(db, p, "overdue_remind",
             {"deadline": to_iso(p.storage_deadline), "days": days}, recipient_id=p.recipient_id)
        db.commit()
        results.append({"parcelId": pid, "success": True, "code": "OK", "message": "催取通知已发送"})
    audit(db, staff.user_id, None, "批量催取", "SUCCESS", object_type="overdue_action", object_id=batch_id,
          detail=f"{len([r for r in results if r['success']])}/{len(parcel_ids)} 成功")
    return {"batchId": batch_id, "results": results}


def return_parcel(db: Session, staff: models.SysUser, parcel_id: str, reason: str,
                  carrier: str, handover_no: str) -> dict:
    """登记退回（BR-18：退回为终态，不可核销）。"""
    p = db.execute(select(models.Parcel).where(models.Parcel.parcel_id == parcel_id)).scalar_one_or_none()
    if p is None:
        raise BizError("PARCEL_NOT_FOUND", "包裹不存在", 404)
    if p.status not in IN_STOCK_STATUSES:
        raise BizError("STATUS_CONFLICT", f"包裹状态为 {p.status}，不可退回", 409)
    now = datetime.utcnow()
    old_loc = db.get(models.Location, p.current_location_id) if p.current_location_id else None
    p.status = "RETURNED"
    p.return_reason, p.return_carrier, p.return_handover_no = reason, carrier, handover_no
    p.returned_at = now
    p.current_location_id = None
    if old_loc and old_loc.occupancy > 0:
        old_loc.occupancy -= 1
    db.add(models.LocationChange(parcel_id=parcel_id, from_location_id=old_loc.location_id if old_loc else None,
                                 to_location_id=None, change_type="RETURN", reason=reason,
                                 operator_id=staff.user_id, changed_at=now))
    db.add(models.OverdueAction(parcel_id=parcel_id,
                                overdue_days=max(0, (now - p.storage_deadline).days) if p.storage_deadline else 0,
                                action_type="RETURN", operator_id=staff.user_id,
                                result=f"承运方 {carrier}，交接单 {handover_no}"))
    emit(db, p, "parcel_returned", {"reason": reason, "carrier": carrier}, recipient_id=p.recipient_id)
    db.commit()
    audit(db, staff.user_id, None, "退回", "SUCCESS", object_type="parcel", object_id=parcel_id,
          detail=f"{reason}/{carrier}")
    loc = old_loc
    return parcel_to_dict(p, loc, show_full_code=True)


# ---------------------------------------------------------------- 看板（US-21、ADR-0009）

def refresh_snapshot(db: Session, force: bool = False) -> dict:
    refresh_s = int(get_config_value(db, "dashboard.refresh_seconds", DEFAULT_CONFIGS["dashboard.refresh_seconds"]))
    now = datetime.utcnow()
    snap = db.execute(select(models.StationLoadSnapshot)
                      .order_by(models.StationLoadSnapshot.snapshot_at.desc())).scalars().first()
    if snap and not force and (now - snap.snapshot_at).total_seconds() < refresh_s:
        return _metrics_from(snap)
    today0 = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    in_stock = db.execute(select(func.count()).select_from(models.Parcel)
                          .where(models.Parcel.status.in_(IN_STOCK_STATUSES))).scalar()
    today_in = db.execute(select(func.count()).select_from(models.Parcel)
                          .where(models.Parcel.inbound_at >= today0)).scalar()
    today_out = db.execute(select(func.count()).select_from(models.OutboundRecord)
                           .where(models.OutboundRecord.occurred_at >= today0)).scalar()
    overdue = db.execute(select(func.count()).select_from(models.Parcel)
                         .where(models.Parcel.status == "OVERDUE")).scalar()
    exceptions = db.execute(select(func.count()).select_from(models.ExceptionRecord)
                            .where(models.ExceptionRecord.occurred_at >= today0)).scalar()
    s = models.StationLoadSnapshot(
        snapshot_at=now, on_site_count=in_stock, queue_estimate=in_stock,
        source="auto", in_stock_count=in_stock, today_inbound_count=today_in,
        today_outbound_count=today_out, overdue_count=overdue, exception_count=exceptions,
    )
    db.add(s)
    db.commit()
    return _metrics_from(s)


def _metrics_from(snap: models.StationLoadSnapshot) -> dict:
    total = (snap.in_stock_count or 0)
    overdue = (snap.overdue_count or 0)
    return {
        "snapshotAt": to_iso(snap.snapshot_at),
        "inStockCount": snap.in_stock_count,
        "todayInboundCount": snap.today_inbound_count,
        "todayOutboundCount": snap.today_outbound_count,
        "overdueCount": snap.overdue_count,
        "overdueRate": round(overdue / total, 4) if total else 0.0,
        "exceptionCount": snap.exception_count,
        "onSiteCount": snap.on_site_count,
        "queueEstimate": snap.queue_estimate,
        "peakWarning": total >= 100,       # 高峰预警阈值（演示口径，见配置说明）
        "source": snap.source,
    }


def dashboard_metrics(db: Session) -> dict:
    ensure_overdue(db)
    return refresh_snapshot(db)


def staff_stats(db: Session) -> dict:
    """员工操作统计（US-22）：审计日志按人聚合当日/当周处理量。"""
    now = datetime.utcnow()
    week0 = now - timedelta(days=now.weekday())
    today0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    staffs = db.execute(
        select(models.SysUser).join(models.SysUserRole, models.SysUserRole.user_id == models.SysUser.user_id)
        .join(models.SysRole, models.SysRole.role_id == models.SysUserRole.role_id)
        .where(models.SysRole.role_code.in_(["staff", "manager"]))
    ).scalars().all()
    items = []
    for s in staffs:
        def cnt(action, since):
            return db.execute(
                select(func.count()).select_from(models.AuditLog)
                .where(models.AuditLog.actor_id == s.user_id, models.AuditLog.action == action,
                       models.AuditLog.occurred_at >= since, models.AuditLog.result == "SUCCESS")
            ).scalar()
        items.append({
            "staffId": s.user_id, "displayName": s.display_name,
            "today": {"inbound": cnt("入库", today0), "outbound": cnt("核销", today0),
                      "exception": cnt("异常登记", today0)},
            "week": {"inbound": cnt("入库", week0), "outbound": cnt("核销", week0),
                     "exception": cnt("异常登记", week0)},
        })
    return {"items": items}


# ---------------------------------------------------------------- 排班（US-22）

def create_shift(db: Session, manager: models.SysUser, work_date: str, time_slot: str,
                 staff_id: str, post: str) -> dict:
    if not staff_id:
        raise BizError("STAFF_REQUIRED", "排班必须指定员工", 400)
    staff = db.execute(select(models.SysUser).join(models.SysUserRole, models.SysUserRole.user_id == models.SysUser.user_id)
                       .join(models.SysRole, models.SysRole.role_id == models.SysUserRole.role_id)
                       .where(models.SysUser.user_id == staff_id,
                              models.SysRole.role_code.in_(["staff", "manager"]))).scalar_one_or_none()
    if staff is None:
        raise BizError("STAFF_NOT_FOUND", "员工不存在", 404)
    s = models.ShiftSchedule(work_date=date.fromisoformat(work_date), time_slot=time_slot,
                             staff_id=staff_id, post=post, publish_status="DRAFT",
                             created_by=manager.user_id)
    db.add(s)
    db.commit()
    return shift_to_dict(s)


def list_shifts(db: Session, page: int, size: int) -> dict:
    total = db.execute(select(func.count()).select_from(models.ShiftSchedule)).scalar()
    rows = db.execute(
        select(models.ShiftSchedule).order_by(models.ShiftSchedule.work_date.desc())
        .offset((page - 1) * size).limit(size)
    ).scalars().all()
    return {"total": total, "items": [shift_to_dict(s) for s in rows], "page": page, "size": size}


def publish_shift(db: Session, manager: models.SysUser, shift_id: str) -> dict:
    s = db.execute(select(models.ShiftSchedule).where(models.ShiftSchedule.shift_id == shift_id)).scalar_one_or_none()
    if s is None:
        raise BizError("SHIFT_NOT_FOUND", "排班不存在", 404)
    s.publish_status = "PUBLISHED"
    db.commit()
    audit(db, manager.user_id, None, "排班发布", "SUCCESS", object_type="shift_schedule", object_id=shift_id)
    return shift_to_dict(s)
