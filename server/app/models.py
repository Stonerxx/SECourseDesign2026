"""ORM 模型 —— 17 张表，字段与《数据库设计》v0.1 第 3/4 章一一对应。

枚举取值采用英文编码，与 `docs/api/openapi.yaml` 一致：
- 包裹状态：IN_TRANSIT/ARRIVED/SHELVED/PICKED_UP/OVERDUE/RETURNED（对应 在途/到件/已上架/已取件/滞留/退回，EV-03）
- 通知状态：PENDING/SENT/DELIVERED/UNDELIVERED/RETRIED（EV-04）
- 授权状态：VALID/USED/REVOKED/EXPIRED（EV-05）
- 工单状态：PENDING/PROCESSING/TO_CONFIRM/CLOSED/REJECTED（EV-06）
"""
import uuid
from datetime import datetime, date, timedelta

from sqlalchemy import (String, Integer, Boolean, DateTime, Date, Text, ForeignKey,
                        UniqueConstraint, Index, select)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    return datetime.utcnow()


def to_iso(dt) -> str:
    if dt is None:
        return None
    if isinstance(dt, (datetime, date)):
        return dt.isoformat() + ("Z" if isinstance(dt, datetime) else "")
    return str(dt)


# ---------------------------------------------------------------- 身份与权限

class SysUser(Base):
    __tablename__ = "sys_user"
    user_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    account: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(64))
    phone_enc: Mapped[str] = mapped_column(String(255))          # 手机号密文（NFR-SEC-01）
    password_hash: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE")  # ACTIVE/DISABLED
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class SysRole(Base):
    __tablename__ = "sys_role"
    role_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    role_code: Mapped[str] = mapped_column(String(32), unique=True)  # student/proxy/staff/manager
    role_name: Mapped[str] = mapped_column(String(64))
    permissions: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class SysUserRole(Base):
    __tablename__ = "sys_user_role"
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("sys_user.user_id"), primary_key=True)
    role_id: Mapped[str] = mapped_column(String(32), ForeignKey("sys_role.role_id"), primary_key=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- 包裹与位置

IN_STOCK_STATUSES = ("ARRIVED", "SHELVED", "OVERDUE")


class Parcel(Base):
    __tablename__ = "parcel"
    parcel_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    waybill_no: Mapped[str] = mapped_column(String(64))
    company: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recipient_id: Mapped[str] = mapped_column(String(32), ForeignKey("sys_user.user_id"))
    recipient_phone_enc: Mapped[str] = mapped_column(String(255))
    size_type: Mapped[str] = mapped_column(String(16))            # SMALL/LARGE
    status: Mapped[str] = mapped_column(String(16), default="ARRIVED")
    pickup_code: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True)
    current_location_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("location.location_id"), nullable=True)
    storage_deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    inbound_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    shelved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    return_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    return_carrier: Mapped[str | None] = mapped_column(String(64), nullable=True)
    return_handover_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        Index("uq_parcel_waybill_instock", "waybill_no", unique=True,
              sqlite_where=status.in_(IN_STOCK_STATUSES)),   # 在库范围运单唯一（DB 设计 5.1）
    )


class Location(Base):
    __tablename__ = "location"
    location_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    location_code: Mapped[str] = mapped_column(String(32), unique=True)
    zone: Mapped[str] = mapped_column(String(16))
    shelf: Mapped[str] = mapped_column(String(16))
    layer: Mapped[str] = mapped_column(String(16))
    segment: Mapped[str | None] = mapped_column(String(16), nullable=True)  # 层内分区/号段指引（US-04）
    location_type: Mapped[str] = mapped_column(String(16))    # SHELF/BULKY/HOLD
    capacity: Mapped[int] = mapped_column(Integer, default=20)
    occupancy: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE")  # ACTIVE/DISABLED/MAINTENANCE
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class LocationChange(Base):
    __tablename__ = "location_change"
    change_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    parcel_id: Mapped[str] = mapped_column(String(32), ForeignKey("parcel.parcel_id"))
    from_location_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("location.location_id"), nullable=True)
    to_location_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("location.location_id"), nullable=True)
    change_type: Mapped[str] = mapped_column(String(16))      # SHELVE/MOVE/RETURN/OTHER
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    operator_id: Mapped[str] = mapped_column(String(32), ForeignKey("sys_user.user_id"))
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- 授权与出库

class PickupAuthorization(Base):
    __tablename__ = "pickup_authorization"
    authorization_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    parcel_id: Mapped[str] = mapped_column(String(32), ForeignKey("parcel.parcel_id"))
    recipient_id: Mapped[str] = mapped_column(String(32), ForeignKey("sys_user.user_id"))
    proxy_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("sys_user.user_id"), nullable=True)
    code_digest: Mapped[str] = mapped_column(String(128))     # 动态码摘要，不存明文（NFR-SEC-04）
    valid_from: Mapped[datetime] = mapped_column(DateTime)
    valid_to: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(16), default="VALID")
    issued_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class OutboundRecord(Base):
    __tablename__ = "outbound_record"
    outbound_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    parcel_id: Mapped[str] = mapped_column(String(32), ForeignKey("parcel.parcel_id"), unique=True)
    authorization_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("pickup_authorization.authorization_id"), nullable=True)
    credential_type: Mapped[str] = mapped_column(String(16))   # PERSONAL/AUTHORIZATION
    credential_id: Mapped[str] = mapped_column(String(64))     # 凭证标识（不存明文动态码）
    operator_id: Mapped[str] = mapped_column(String(32), ForeignKey("sys_user.user_id"))
    device_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    source: Mapped[str] = mapped_column(String(16), default="ONLINE")  # ONLINE/OFFLINE
    client_record_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- 通知与模板

class Notification(Base):
    __tablename__ = "notification"
    notification_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    parcel_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("parcel.parcel_id"), nullable=True)
    recipient_id: Mapped[str] = mapped_column(String(32), ForeignKey("sys_user.user_id"))
    channel: Mapped[str] = mapped_column(String(32))           # inapp/sms-mock
    template_code: Mapped[str] = mapped_column(String(64))
    template_params: Mapped[str | None] = mapped_column(Text, nullable=True)  # 脱敏后的参数（JSON）
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    send_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    fail_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class NotificationTemplate(Base):
    __tablename__ = "notification_template"
    template_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    template_code: Mapped[str] = mapped_column(String(64), unique=True)
    channel: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(128))
    content: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


# ---------------------------------------------------------------- 异常、申诉与滞留

class AppealTicket(Base):
    __tablename__ = "appeal_ticket"
    ticket_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    ticket_no: Mapped[str] = mapped_column(String(32), unique=True)
    parcel_id: Mapped[str] = mapped_column(String(32), ForeignKey("parcel.parcel_id"))
    recipient_id: Mapped[str] = mapped_column(String(32), ForeignKey("sys_user.user_id"))
    type: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(Text)
    attachments: Mapped[str | None] = mapped_column(Text, nullable=True)  # 证据文件引用（JSON）
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    assignee_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("sys_user.user_id"), nullable=True)
    conclusion: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ExceptionRecord(Base):
    __tablename__ = "exception_record"
    exception_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    parcel_id: Mapped[str] = mapped_column(String(32), ForeignKey("parcel.parcel_id"))
    appeal_ticket_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("appeal_ticket.ticket_id"), nullable=True)
    exception_type: Mapped[str] = mapped_column(String(32))    # WRONG_PICKUP/MISSED_SCAN/DAMAGED/LOST
    related_credential: Mapped[str | None] = mapped_column(String(64), nullable=True)
    measures: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    operator_id: Mapped[str] = mapped_column(String(32), ForeignKey("sys_user.user_id"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class OverdueAction(Base):
    __tablename__ = "overdue_action"
    action_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    parcel_id: Mapped[str] = mapped_column(String(32), ForeignKey("parcel.parcel_id"))
    overdue_days: Mapped[int] = mapped_column(Integer, default=0)
    action_type: Mapped[str] = mapped_column(String(16))       # REMIND/MOVE/RETURN
    channel: Mapped[str | None] = mapped_column(String(32), nullable=True)
    operator_id: Mapped[str] = mapped_column(String(32), ForeignKey("sys_user.user_id"))
    result: Mapped[str | None] = mapped_column(String(255), nullable=True)
    batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- 排班、看板、配置与审计

class ShiftSchedule(Base):
    __tablename__ = "shift_schedule"
    shift_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    work_date: Mapped[date] = mapped_column(Date)
    time_slot: Mapped[str] = mapped_column(String(32))
    staff_id: Mapped[str] = mapped_column(String(32), ForeignKey("sys_user.user_id"))
    post: Mapped[str] = mapped_column(String(32))
    publish_status: Mapped[str] = mapped_column(String(16), default="DRAFT")  # DRAFT/PUBLISHED
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class StationLoadSnapshot(Base):
    __tablename__ = "station_load_snapshot"
    snapshot_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    snapshot_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    on_site_count: Mapped[int] = mapped_column(Integer, default=0)
    queue_estimate: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(32), default="auto")
    # 详细设计补充：看板聚合指标（ADR-0009 快照承载，只读统计）
    in_stock_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    today_inbound_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    today_outbound_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overdue_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exception_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SystemConfig(Base):
    __tablename__ = "system_config"
    config_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    config_key: Mapped[str] = mapped_column(String(64), unique=True)
    config_value: Mapped[str] = mapped_column(Text)
    value_type: Mapped[str] = mapped_column(String(16), default="string")
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"
    log_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    actor_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    actor_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(32))
    object_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    object_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result: Mapped[str] = mapped_column(String(16), default="SUCCESS")  # SUCCESS/FAILURE
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    device: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
