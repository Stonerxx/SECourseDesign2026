"""实体 → camelCase 响应字典（契约字段与 docs/api/openapi.yaml 一致）。"""
import json

from . import models, security
from .models import to_iso


def user_to_dict(u: models.SysUser, roles: list[str] | None = None) -> dict:
    return {
        "userId": u.user_id,
        "account": security.redact_text(u.account),
        "displayName": security.redact_text(u.display_name),
        "phoneMasked": security.mask_phone(security.dec_phone(u.phone_enc)),
        "status": u.status,
        "roles": roles if roles is not None else [],
        "lockedUntil": to_iso(u.locked_until),
        "lastLoginAt": to_iso(u.last_login_at),
    }


def role_to_dict(r: models.SysRole) -> dict:
    return {"roleId": r.role_id, "roleCode": r.role_code, "roleName": r.role_name, "status": r.status}


def location_to_dict(loc: models.Location) -> dict:
    return {
        "locationId": loc.location_id,
        "locationCode": loc.location_code,
        "locationHint": location_hint(loc),
        "zone": loc.zone,
        "shelf": loc.shelf,
        "layer": loc.layer,
        "segment": loc.segment,
        "locationType": loc.location_type,
        "capacity": loc.capacity,
        "occupancy": loc.occupancy,
        "status": loc.status,
    }


def location_hint(loc: models.Location) -> str:
    """取件指引：大件给暂存区指引（US-03），小件给层内号段指引（US-04）。"""
    if loc.location_type == "BULKY":
        code = loc.location_code.removeprefix("大件区-")
        if code.isdigit():
            code = f"地面-{code}"
        return f"大件区·{code}"
    if loc.location_type != "SHELF":
        return loc.location_code
    hint = f"{loc.zone}区-{loc.shelf}架-{loc.layer}层"
    # 分区以现场标识为准。移位后取件码前缀可能仍是原库位。
    segment = (loc.segment or "").strip()
    if segment:
        return f"{hint} · 分区标识：{segment}"
    return f"{hint} · 该层按四位号段排序，请按取件码末四位查找"


def parcel_to_dict(p: models.Parcel, loc: models.Location | None, viewer_id: str | None = None,
                   show_full_code: bool = False) -> dict:
    code = p.pickup_code
    if code and not show_full_code:
        code = security.mask_pickup_code(code)
    return {
        "parcelId": p.parcel_id,
        "waybillNo": p.waybill_no,
        "company": p.company,
        "recipientId": p.recipient_id,
        "recipientPhoneMasked": security.mask_phone(security.dec_phone(p.recipient_phone_enc)),
        "sizeType": p.size_type,
        "status": p.status,
        "pickupCode": code if p.status in ("SHELVED", "OVERDUE") else None,  # BR-03：未上架不展示
        "currentLocationId": p.current_location_id,
        "locationCode": loc.location_code if loc else None,
        "locationHint": location_hint(loc) if loc and p.status in ("SHELVED", "OVERDUE") else None,
        "storageDeadline": to_iso(p.storage_deadline),
        "inboundAt": to_iso(p.inbound_at),
        "shelvedAt": to_iso(p.shelved_at),
        "returnReason": p.return_reason,
        "returnCarrier": p.return_carrier,
        "returnHandoverNo": p.return_handover_no,
        "returnedAt": to_iso(p.returned_at),
    }


def notification_to_dict(n: models.Notification) -> dict:
    return {
        "notificationId": n.notification_id,
        "parcelId": n.parcel_id,
        "recipientId": n.recipient_id,
        "channel": n.channel,
        "templateCode": n.template_code,
        "status": n.status,
        "sendAt": to_iso(n.send_at),
        "deliveredAt": to_iso(n.delivered_at),
        "retryCount": n.retry_count,
        "failReason": n.fail_reason,
        "params": json.loads(n.template_params) if n.template_params else {},
    }


def authorization_to_dict(a: models.PickupAuthorization, with_code: bool = False) -> dict:
    d = {
        "authorizationId": a.authorization_id,
        "parcelId": a.parcel_id,
        "recipientId": a.recipient_id,
        "proxyId": a.proxy_id,
        "status": a.status,
        "validFrom": to_iso(a.valid_from),
        "validTo": to_iso(a.valid_to),
        "issuedAt": to_iso(a.issued_at),
        "usedAt": to_iso(a.used_at),
        "revokedAt": to_iso(a.revoked_at),
    }
    if with_code:
        d["code"] = None  # 明文动态码只在签发响应返回一次（契约要求，由 router 注入）
    return d


def ticket_to_dict(t: models.AppealTicket) -> dict:
    return {
        "ticketId": t.ticket_id,
        "ticketNo": t.ticket_no,
        "parcelId": t.parcel_id,
        "recipientId": t.recipient_id,
        "type": t.type,
        "description": t.description,
        "attachments": json.loads(t.attachments) if t.attachments else [],
        "status": t.status,
        "assigneeId": t.assignee_id,
        "conclusion": t.conclusion,
        "createdAt": to_iso(t.created_at),
        "acceptedAt": to_iso(t.accepted_at),
        "closedAt": to_iso(t.closed_at),
    }


def exception_to_dict(e: models.ExceptionRecord) -> dict:
    return {
        "exceptionId": e.exception_id,
        "parcelId": e.parcel_id,
        "appealTicketId": e.appeal_ticket_id,
        "exceptionType": e.exception_type,
        "relatedCredential": "***" if e.related_credential else None,
        "measures": e.measures,
        "result": e.result,
        "operatorId": e.operator_id,
        "occurredAt": to_iso(e.occurred_at),
    }


def overdue_action_to_dict(a: models.OverdueAction) -> dict:
    return {
        "actionId": a.action_id,
        "parcelId": a.parcel_id,
        "overdueDays": a.overdue_days,
        "actionType": a.action_type,
        "channel": a.channel,
        "operatorId": a.operator_id,
        "result": a.result,
        "batchId": a.batch_id,
        "createdAt": to_iso(a.created_at),
    }


def shift_to_dict(s: models.ShiftSchedule) -> dict:
    return {
        "shiftId": s.shift_id,
        "workDate": s.work_date.isoformat() if s.work_date else None,
        "timeSlot": s.time_slot,
        "staffId": s.staff_id,
        "post": s.post,
        "publishStatus": s.publish_status,
    }


def config_to_dict(c: models.SystemConfig) -> dict:
    return {
        "configKey": c.config_key,
        "configValue": c.config_value,
        "valueType": c.value_type,
        "description": c.description,
        "updatedBy": c.updated_by,
        "version": c.version,
        "updatedAt": to_iso(c.updated_at),
    }


def audit_to_dict(a: models.AuditLog) -> dict:
    return {
        "logId": a.log_id,
        "actorId": a.actor_id,
        "actorRole": a.actor_role,
        "action": a.action,
        "objectType": a.object_type,
        "objectId": a.object_id,
        "result": a.result,
        "ip": a.ip,
        "occurredAt": to_iso(a.occurred_at),
        "detail": a.detail,
        "traceId": a.trace_id,
    }
