"""M3 查询与通知：包裹查询、发件箱、发送/重试、人流（《详细设计》3.3、4.5；ADR-0005/0008）。"""
import json
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ... import models, security
from ...audit import BizError, audit
from ...config import DEFAULT_CONFIGS
from ...deps import get_roles
from ...serializers import location_to_dict, notification_to_dict, parcel_to_dict
from ...models import to_iso
from ..m7_config.service import get_config_value, read_positive_int

# ---------------------------------------------------------------- 通知适配器（ADR-0008）

class MockSmsAdapter:
    """模拟短信渠道：演示用，直接回执送达；生产接入真实网关时替换本类（接口不变）。"""
    name = "sms-mock"

    def send(self, notification: models.Notification) -> str:
        return "DELIVERED"


class InAppAdapter:
    """站内通知：发件即送达。"""
    name = "inapp"

    def send(self, notification: models.Notification) -> str:
        return "DELIVERED"


ADAPTERS = {"inapp": InAppAdapter(), "sms-mock": MockSmsAdapter()}


def emit(db: Session, parcel: models.Parcel | None, template_code: str, params: dict,
         recipient_id: str | None = None, channel: str = "inapp") -> models.Notification:
    """在发件箱中写入一条待发送通知，由调用方与业务状态一起提交。"""
    n = models.Notification(
        parcel_id=parcel.parcel_id if parcel else None,
        recipient_id=recipient_id or (parcel.recipient_id if parcel else None),
        channel=channel, template_code=template_code,
        template_params=json.dumps(params, ensure_ascii=False),
        status="PENDING",
    )
    db.add(n)
    return n


def dispatch_pending(db: Session) -> dict:
    """工作进程：扫描待发送/可重试通知，适配器发送并回写送达状态（《详细设计》4.5）。"""
    retry_max = int(get_config_value(db, "notification.retry_max", DEFAULT_CONFIGS["notification.retry_max"]))
    rows = db.execute(
        select(models.Notification).where(
            models.Notification.status.in_(["PENDING", "RETRIED"]),
            models.Notification.retry_count < retry_max,
        )
    ).scalars().all()
    sent, failed = 0, 0
    for n in rows:
        adapter = ADAPTERS.get(n.channel)
        try:
            result = adapter.send(n)
            n.status = result            # DELIVERED
            n.delivered_at = datetime.utcnow()
            n.send_at = n.send_at or datetime.utcnow()
            sent += 1
        except Exception as exc:
            n.retry_count += 1
            n.send_at = datetime.utcnow()
            if n.retry_count >= retry_max:
                n.status = "UNDELIVERED"
                n.fail_reason = f"通知渠道发送失败（{type(exc).__name__}）"
            else:
                n.status = "RETRIED"
            failed += 1
        db.commit()
    return {"sent": sent, "failed": failed}


# ---------------------------------------------------------------- 查询（M3）

def my_parcels(db: Session, user: models.SysUser, page: int, size: int) -> dict:
    cond = models.Parcel.recipient_id == user.user_id
    total = db.execute(select(func.count()).select_from(models.Parcel).where(cond)).scalar()
    rows = db.execute(
        select(models.Parcel).where(cond).order_by(models.Parcel.inbound_at.desc())
        .offset((page - 1) * size).limit(size)
    ).scalars().all()
    items = [parcel_to_dict(p, db.get(models.Location, p.current_location_id) if p.current_location_id else None,
                            viewer_id=user.user_id, show_full_code=True) for p in rows]
    return {"total": total, "items": items, "page": page, "size": size}


def lookup(db: Session, user: models.SysUser, query: str) -> dict:
    """非驿站取件码自助换查（US-13，FR-09）：按运单号或快递公司自有码查本人包裹。

    - 只返回本人包裹（越权/未命中一律 404，不泄露他人信息），失败留痕（ADR-0007）；
    - 命中未上架（ARRIVED）时返回包裹并附"尚未上架"提示，已退回包裹返回退回信息。
    """
    q = (query or "").strip()
    if not q:
        raise BizError("LOOKUP_QUERY_REQUIRED", "请输入运单号或快递公司码", 400)
    p = db.execute(
        select(models.Parcel)
        .where(models.Parcel.recipient_id == user.user_id,
               or_(models.Parcel.waybill_no == q, models.Parcel.courier_code == q))
        .order_by(models.Parcel.inbound_at.desc())
    ).scalars().first()
    if p is None:
        audit(db, user.user_id, None, "换查", "FAILED", object_type="parcel",
              detail=f"未命中 q={q}")
        raise BizError("LOOKUP_NOT_FOUND",
                       "未找到您的包裹：包裹尚未上架或已退回。建议稍后再试，或携带快递公司通知前往前台咨询",
                       404)
    loc = db.get(models.Location, p.current_location_id) if p.current_location_id else None
    data = parcel_to_dict(p, loc, viewer_id=user.user_id, show_full_code=True)
    data["hint"] = "包裹尚未上架，请稍后再查" if p.status == "ARRIVED" else None
    return data


def timeline(db: Session, parcel: models.Parcel, viewer: models.SysUser) -> dict:
    """包裹全流程时间线（US-18）：合并入库/上架/移位/出库/通知/申诉六类记录。"""
    roles = get_roles(db, viewer.user_id)
    if not ({"staff", "manager"} & set(roles)) and parcel.recipient_id != viewer.user_id:
        raise BizError("OWNERSHIP_MISMATCH", "仅收件人本人或驿站工作人员可查看包裹时间线", 403)
    items = [{"type": "INBOUND", "title": "包裹入库", "occurredAt": to_iso(parcel.inbound_at),
              "operatorName": "系统", "detail": f"运单 {parcel.waybill_no}"}]
    if parcel.shelved_at:
        items.append({"type": "SHELVE", "title": "上架", "occurredAt": to_iso(parcel.shelved_at),
                      "operatorName": None,
                      "detail": f"取件码 {security.mask_pickup_code(parcel.pickup_code) if parcel.pickup_code else '-'}"})
    for c in db.execute(select(models.LocationChange).where(models.LocationChange.parcel_id == parcel.parcel_id)
                        .order_by(models.LocationChange.changed_at)).scalars().all():
        frm = db.get(models.Location, c.from_location_id) if c.from_location_id else None
        to = db.get(models.Location, c.to_location_id) if c.to_location_id else None
        op = db.get(models.SysUser, c.operator_id)
        items.append({"type": "LOCATION", "title": {"SHELVE": "上架", "MOVE": "移位", "RETURN": "退回登记"}.get(c.change_type, c.change_type),
                      "occurredAt": to_iso(c.changed_at),
                      "operatorName": op.display_name if op else None,
                      "detail": f"{(frm.location_code if frm else '-')} → {(to.location_code if to else '-')}" + (f"（{c.reason}）" if c.reason else "")})
    for o in db.execute(select(models.OutboundRecord).where(models.OutboundRecord.parcel_id == parcel.parcel_id)).scalars().all():
        op = db.get(models.SysUser, o.operator_id)
        items.append({"type": "OUTBOUND", "title": "出库核销", "occurredAt": to_iso(o.occurred_at),
                      "operatorName": op.display_name if op else None,
                      "detail": f"凭证类型 {o.credential_type}"})
    for n in db.execute(select(models.Notification).where(models.Notification.parcel_id == parcel.parcel_id)).scalars().all():
        items.append({"type": "NOTIFY", "title": f"通知（{n.template_code}）", "occurredAt": to_iso(n.created_at),
                      "operatorName": "系统", "detail": n.status})
    for t in db.execute(select(models.AppealTicket).where(models.AppealTicket.parcel_id == parcel.parcel_id)).scalars().all():
        items.append({"type": "APPEAL", "title": f"申诉工单 {t.ticket_no}", "occurredAt": to_iso(t.created_at),
                      "operatorName": None, "detail": t.status})
    if parcel.returned_at:
        items.append({"type": "RETURN", "title": "退回", "occurredAt": to_iso(parcel.returned_at),
                      "operatorName": None,
                      "detail": f"{parcel.return_reason or ''} 承运方 {parcel.return_carrier or '-'}"})
    items.sort(key=lambda x: x["occurredAt"] or "")
    return {"parcelId": parcel.parcel_id, "items": items}


def latest_queue(db: Session, now: datetime):
    # 仅采信最近一分钟的独立人流采样，排除旧版把在库量当排队人数的运营快照。
    snap = models.StationLoadSnapshot
    return db.scalar(select(snap).where(
        snap.in_stock_count.is_(None), snap.source != "dashboard", snap.snapshot_at <= now,
        snap.snapshot_at > now - timedelta(minutes=1), snap.queue_estimate >= 0,
    ).order_by(snap.snapshot_at.desc(), snap.created_at.desc()).limit(1))


def station_load(db: Session) -> dict:
    snap = latest_queue(db, datetime.utcnow())
    if snap is None:
        return {"snapshotAt": None, "onSiteCount": None, "queueEstimate": None,
                "source": "unavailable", "level": "暂无数据"}
    q = snap.queue_estimate
    # 与站长看板按同一阈值判定，排队人数等于上限时不预警。
    limit = read_positive_int(db, "dashboard.queue_threshold")
    normal_from = min(read_positive_int(db, "station.normal_from"), limit)
    level = "繁忙" if q > limit else ("一般" if q >= normal_from else "空闲")
    data = {"snapshotAt": to_iso(snap.snapshot_at), "onSiteCount": None if snap.source == "manual" else snap.on_site_count,
            "queueEstimate": q, "source": snap.source, "level": level}
    if level == "繁忙":
        data["hint"] = "建议错峰取件"
    return data


def _notification_payload(n: models.Notification, template: models.NotificationTemplate | None) -> dict:
    data = notification_to_dict(n)
    if template is None:
        data["templateTitle"] = n.template_code
        data["content"] = n.template_code
        return data
    content = template.content
    for key, value in data["params"].items():
        content = content.replace("{{" + key + "}}", str(value))
    data["templateTitle"] = template.title
    data["content"] = content
    return data


def my_notifications(db: Session, user: models.SysUser, page: int, size: int) -> dict:
    cond = models.Notification.recipient_id == user.user_id
    total = db.execute(select(func.count()).select_from(models.Notification).where(cond)).scalar()
    rows = db.execute(
        select(models.Notification).where(cond).order_by(models.Notification.created_at.desc())
        .offset((page - 1) * size).limit(size)
    ).scalars().all()
    codes = {n.template_code for n in rows}
    templates = {}
    if codes:
        templates = {t.template_code: t for t in db.execute(
            select(models.NotificationTemplate).where(models.NotificationTemplate.template_code.in_(codes))
        ).scalars().all()}
    return {"total": total, "items": [_notification_payload(n, templates.get(n.template_code)) for n in rows],
            "page": page, "size": size}


def retry_notification(db: Session, operator: models.SysUser, notification_id: str) -> dict:
    n = db.execute(select(models.Notification)
                   .where(models.Notification.notification_id == notification_id)).scalar_one_or_none()
    if n is None:
        raise BizError("NOTIFICATION_NOT_FOUND", "通知不存在", 404)
    if n.status not in ("UNDELIVERED", "RETRIED"):
        raise BizError("STATUS_CONFLICT", f"通知状态为 {n.status}，无需重试", 409)
    n.status = "PENDING"
    n.retry_count = 0
    n.fail_reason = None
    db.commit()
    audit(db, operator.user_id, None, "通知重试", "SUCCESS", object_type="notification", object_id=notification_id)
    dispatch_pending(db)
    db.refresh(n)
    template = db.execute(select(models.NotificationTemplate)
                          .where(models.NotificationTemplate.template_code == n.template_code)).scalar_one_or_none()
    data = _notification_payload(n, template)
    # 重试由员工触发，只返回发送状态，避免转交收件人的通知正文。
    data["params"] = {}
    data["content"] = None
    return data
