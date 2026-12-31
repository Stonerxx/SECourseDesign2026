"""M5 异常与申诉：工单创建/流转/审批、异常台账（《详细设计》3.5；EV-06 工单状态机）。"""
import csv
import io
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ... import models, security
from ...audit import BizError, audit
from ...deps import get_roles
from ...serializers import exception_to_dict, ticket_to_dict
from ..m3_notify.service import emit


def _get_ticket(db: Session, ticket_id: str) -> models.AppealTicket:
    t = db.execute(select(models.AppealTicket).where(models.AppealTicket.ticket_id == ticket_id)).scalar_one_or_none()
    if t is None:
        raise BizError("TICKET_NOT_FOUND", "工单不存在", 404)
    return t


def create(db: Session, user: models.SysUser, parcel_id: str, type_: str,
           description: str, attachments: list[str]) -> dict:
    p = db.execute(select(models.Parcel).where(models.Parcel.parcel_id == parcel_id)).scalar_one_or_none()
    if p is None:
        raise BizError("PARCEL_NOT_FOUND", "包裹不存在", 404)
    if p.recipient_id != user.user_id:
        raise BizError("OWNERSHIP_MISMATCH", "只能为本人包裹发起申诉", 403)
    # BR-14：处理中的包裹不重复创建
    dup = db.execute(
        select(models.AppealTicket).where(
            models.AppealTicket.parcel_id == parcel_id,
            models.AppealTicket.status.in_(["PENDING", "PROCESSING", "TO_CONFIRM"]))
    ).scalar_one_or_none()
    if dup is not None:
        raise BizError("APPEAL_EXISTS", f"该包裹已有处理中的工单 {dup.ticket_no}", 409)
    t = models.AppealTicket(ticket_no=security.random_ticket_no(), parcel_id=parcel_id,
                            recipient_id=user.user_id, type=type_, description=description,
                            attachments=json.dumps(attachments, ensure_ascii=False) if attachments else None,
                            status="PENDING")
    db.add(t)
    db.commit()
    roles = get_roles(db, user.user_id)
    audit(db, user.user_id, ",".join(roles), "提交申诉", "SUCCESS", object_type="appeal_ticket", object_id=t.ticket_id)
    return ticket_to_dict(t)


def list_tickets(db: Session, viewer: models.SysUser, page: int, size: int) -> dict:
    roles = get_roles(db, viewer.user_id)
    cond = True if ({"staff", "manager"} & set(roles)) else (models.AppealTicket.recipient_id == viewer.user_id)
    total = db.execute(select(func.count()).select_from(models.AppealTicket).where(cond)).scalar()
    rows = db.execute(
        select(models.AppealTicket).where(cond).order_by(models.AppealTicket.created_at.desc())
        .offset((page - 1) * size).limit(size)
    ).scalars().all()
    return {"total": total, "items": [ticket_to_dict(t) for t in rows], "page": page, "size": size}


def get_ticket(db: Session, viewer: models.SysUser, ticket_id: str) -> dict:
    t = _get_ticket(db, ticket_id)
    roles = get_roles(db, viewer.user_id)
    if t.recipient_id != viewer.user_id and not ({"staff", "manager"} & set(roles)):
        raise BizError("OWNERSHIP_MISMATCH", "无权查看该工单", 403)
    return ticket_to_dict(t)


def _notify_recipient(db: Session, t: models.AppealTicket, template_code: str, params: dict):
    parcel = db.get(models.Parcel, t.parcel_id)
    emit(db, parcel, template_code, params, recipient_id=t.recipient_id)


def accept(db: Session, staff: models.SysUser, ticket_id: str) -> dict:
    t = _get_ticket(db, ticket_id)
    if t.status != "PENDING":
        raise BizError("STATUS_CONFLICT", f"工单状态为 {t.status}，不可受理", 409)
    t.status = "PROCESSING"
    t.assignee_id = staff.user_id
    t.accepted_at = datetime.utcnow()
    _notify_recipient(db, t, "appeal_accepted", {"ticketNo": t.ticket_no, "staff": staff.display_name})
    db.commit()
    audit(db, staff.user_id, None, "工单受理", "SUCCESS", object_type="appeal_ticket", object_id=ticket_id)
    return ticket_to_dict(t)


def _exception_type_for_appeal(appeal_type: str) -> str:
    if appeal_type in ("WRONG_PICKUP", "MISSED_SCAN", "DAMAGED", "LOST"):
        return appeal_type
    if "破损" in appeal_type:
        return "DAMAGED"
    if "漏扫" in appeal_type:
        return "MISSED_SCAN"
    if "错拿" in appeal_type or "错取" in appeal_type:
        return "WRONG_PICKUP"
    return "LOST"


def conclude(db: Session, staff: models.SysUser, ticket_id: str, conclusion: str, measures: str | None) -> dict:
    t = _get_ticket(db, ticket_id)
    if t.status != "PROCESSING":
        raise BizError("STATUS_CONFLICT", f"工单状态为 {t.status}，不可写结论", 409)
    t.conclusion = conclusion
    t.status = "TO_CONFIRM"
    if measures:
        db.add(models.ExceptionRecord(parcel_id=t.parcel_id, appeal_ticket_id=t.ticket_id,
                                      exception_type=_exception_type_for_appeal(t.type),
                                      measures=measures, result=conclusion,
                                      operator_id=staff.user_id, occurred_at=datetime.utcnow()))
    _notify_recipient(db, t, "appeal_concluded", {"ticketNo": t.ticket_no, "conclusion": conclusion})
    db.commit()
    audit(db, staff.user_id, None, "工单结论", "SUCCESS", object_type="appeal_ticket", object_id=ticket_id,
          detail="处理措施已登记")
    return ticket_to_dict(t)


def close(db: Session, staff: models.SysUser, ticket_id: str, conclusion: str | None) -> dict:
    t = _get_ticket(db, ticket_id)
    if t.status not in ("PROCESSING", "TO_CONFIRM"):
        raise BizError("STATUS_CONFLICT", f"工单状态为 {t.status}，不可关闭", 409)
    if conclusion:
        t.conclusion = conclusion
    if not t.conclusion:                    # BR-15：关闭必须有结论与处理人
        raise BizError("CONCLUSION_REQUIRED", "关闭工单必须填写结论", 400)
    t.status = "CLOSED"
    t.assignee_id = t.assignee_id or staff.user_id
    t.closed_at = datetime.utcnow()
    _notify_recipient(db, t, "appeal_closed", {"ticketNo": t.ticket_no, "conclusion": t.conclusion})
    db.commit()
    audit(db, staff.user_id, None, "工单关闭", "SUCCESS", object_type="appeal_ticket", object_id=ticket_id)
    return ticket_to_dict(t)


def reject(db: Session, staff: models.SysUser, ticket_id: str, conclusion: str) -> dict:
    t = _get_ticket(db, ticket_id)
    if t.status not in ("PENDING", "PROCESSING", "TO_CONFIRM"):
        raise BizError("STATUS_CONFLICT", f"工单状态为 {t.status}，不可驳回", 409)
    t.status = "REJECTED"
    t.conclusion = conclusion
    t.assignee_id = t.assignee_id or staff.user_id
    t.closed_at = datetime.utcnow()
    _notify_recipient(db, t, "appeal_rejected", {"ticketNo": t.ticket_no, "conclusion": conclusion})
    db.commit()
    audit(db, staff.user_id, None, "工单驳回", "SUCCESS", object_type="appeal_ticket", object_id=ticket_id)
    return ticket_to_dict(t)


def create_exception(db: Session, staff: models.SysUser, parcel_id: str, appeal_ticket_id: str | None,
                     exception_type: str, related_credential: str | None, measures: str | None,
                     result: str | None) -> dict:
    p = db.execute(select(models.Parcel).where(models.Parcel.parcel_id == parcel_id)).scalar_one_or_none()
    if p is None:
        raise BizError("PARCEL_NOT_FOUND", "包裹不存在", 404)
    e = models.ExceptionRecord(parcel_id=parcel_id, appeal_ticket_id=appeal_ticket_id,
                               exception_type=exception_type, related_credential=related_credential,
                               measures=measures, result=result, operator_id=staff.user_id,
                               occurred_at=datetime.utcnow())
    db.add(e)
    db.commit()
    audit(db, staff.user_id, None, "异常登记", "SUCCESS", object_type="exception_record", object_id=e.exception_id,
          detail=exception_type)
    return exception_to_dict(e)


def update_exception(db: Session, staff: models.SysUser, exception_id: str,
                     measures: str | None, result: str | None) -> dict:
    e = db.execute(select(models.ExceptionRecord)
                   .where(models.ExceptionRecord.exception_id == exception_id)).scalar_one_or_none()
    if e is None:
        raise BizError("EXCEPTION_NOT_FOUND", "异常记录不存在", 404)
    if measures is None and result is None:
        raise BizError("EMPTY_UPDATE", "请至少填写处理措施或处理结果", 400)
    if measures is not None:
        if not measures.strip():
            raise BizError("MEASURES_REQUIRED", "处理措施不能为空", 400)
        e.measures = measures.strip()
    if result is not None:
        if not result.strip():
            raise BizError("RESULT_REQUIRED", "处理结果不能为空", 400)
        e.result = result.strip()
    db.commit()
    audit(db, staff.user_id, None, "异常处理", "SUCCESS", object_type="exception_record",
          object_id=exception_id, detail="处理结果已更新")
    return exception_to_dict(e)


def _parse_time_filter(value: str | None, end_of_day: bool = False) -> datetime | None:
    if not value:
        return None
    raw = value.strip()
    try:
        if len(raw) == 10:
            dt = datetime.fromisoformat(raw)
            return dt + timedelta(days=1, microseconds=-1) if end_of_day else dt
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt
    except ValueError:
        raise BizError("INVALID_TIME_FILTER", "时间筛选格式应为 ISO 8601", 400)


def _exception_conditions(exception_type: str | None, parcel_id: str | None,
                          from_: str | None, to: str | None) -> list:
    conditions = []
    if exception_type:
        conditions.append(models.ExceptionRecord.exception_type == exception_type)
    if parcel_id:
        conditions.append(models.ExceptionRecord.parcel_id == parcel_id)
    start = _parse_time_filter(from_)
    end = _parse_time_filter(to, end_of_day=True)
    if start and end and start > end:
        raise BizError("INVALID_TIME_RANGE", "开始时间不能晚于结束时间", 400)
    if start:
        conditions.append(models.ExceptionRecord.occurred_at >= start)
    if end:
        conditions.append(models.ExceptionRecord.occurred_at <= end)
    return conditions


def list_exceptions(db: Session, page: int, size: int, exception_type: str | None = None,
                    parcel_id: str | None = None, from_: str | None = None, to: str | None = None) -> dict:
    conditions = _exception_conditions(exception_type, parcel_id, from_, to)
    total = db.execute(select(func.count()).select_from(models.ExceptionRecord).where(*conditions)).scalar()
    rows = db.execute(
        select(models.ExceptionRecord).where(*conditions).order_by(models.ExceptionRecord.occurred_at.desc())
        .offset((page - 1) * size).limit(size)
    ).scalars().all()
    return {"total": total, "items": [exception_to_dict(e) for e in rows], "page": page, "size": size}


EXCEPTION_TYPE_CN = {"WRONG_PICKUP": "错取", "MISSED_SCAN": "漏扫", "DAMAGED": "破损", "LOST": "丢失"}


def export_exceptions(db: Session, staff: models.SysUser, exception_type: str | None = None,
                      parcel_id: str | None = None, from_: str | None = None, to: str | None = None) -> str:
    conditions = _exception_conditions(exception_type, parcel_id, from_, to)
    rows = db.execute(
        select(models.ExceptionRecord).where(*conditions).order_by(models.ExceptionRecord.occurred_at.desc())
    ).scalars().all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["异常ID", "包裹ID", "申诉工单ID", "异常类型", "涉及凭证", "处理措施", "处理结果", "经办人", "登记时间"])
    for e in rows:
        writer.writerow([
            e.exception_id, e.parcel_id, e.appeal_ticket_id or "",
            EXCEPTION_TYPE_CN.get(e.exception_type, e.exception_type),
            "***" if e.related_credential else "", security.redact_text(e.measures or ""),
            security.redact_text(e.result or ""), e.operator_id,
            e.occurred_at.isoformat(sep=" ", timespec="seconds") if e.occurred_at else "",
        ])
    audit(db, staff.user_id, None, "异常台账导出", "SUCCESS", object_type="exception_record",
          detail=f"{len(rows)} 条")
    return "\ufeff" + buf.getvalue()
