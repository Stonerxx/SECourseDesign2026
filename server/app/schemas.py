"""请求 DTO（camelCase 别名，与 docs/api/openapi.yaml 契约一致；ADR-0002）。"""
from pydantic import BaseModel, ConfigDict, Field


def to_camel(s: str) -> str:
    parts = s.split("_")
    return parts[0] + "".join(p.capitalize() for p in parts[1:])


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# M1 账号与权限
class LoginRequest(CamelModel):
    account: str
    password: str


class UserCreateRequest(CamelModel):
    account: str
    display_name: str
    phone: str
    password: str | None = None
    roles: list[str] = []


class UserRolesRequest(CamelModel):
    roles: list[str]


class UserStatusRequest(CamelModel):
    status: str  # ACTIVE/DISABLED


# M2 入库与库位
class ParcelRegisterRequest(CamelModel):
    waybill_no: str
    company: str | None = None
    recipient_id: str | None = None
    recipient_phone: str
    size_type: str = Field(pattern="^(SMALL|LARGE)$")


class ShelveRequest(CamelModel):
    location_id: str


class MoveRequest(CamelModel):
    location_id: str
    reason: str | None = None


# M4 出库与代取
class CheckoutRequest(CamelModel):
    parcel_id: str
    credential_type: str = Field(pattern="^(PERSONAL|AUTHORIZATION)$")
    credential: str
    device_id: str | None = None


class AuthorizationCreateRequest(CamelModel):
    proxy_id: str | None = None
    valid_hours: int = Field(ge=1, le=168, default=24)


class OfflineBatchRecord(CamelModel):
    parcel_id: str
    client_record_id: str
    occurred_at: str | None = None


class OfflineBatchRequest(CamelModel):
    device_id: str
    records: list[OfflineBatchRecord]


# M5 异常与申诉
class AppealCreateRequest(CamelModel):
    parcel_id: str
    type: str
    description: str
    attachments: list[str] = []


class AppealConclusionRequest(CamelModel):
    conclusion: str
    measures: str | None = None


class AppealCloseRequest(CamelModel):
    conclusion: str | None = None


class AppealRejectRequest(CamelModel):
    conclusion: str


class ExceptionCreateRequest(CamelModel):
    parcel_id: str
    appeal_ticket_id: str | None = None
    exception_type: str = Field(pattern="^(WRONG_PICKUP|MISSED_SCAN|DAMAGED|LOST)$")
    related_credential: str | None = None
    measures: str | None = None
    result: str | None = None


# M6 滞留与看板
class OverdueRemindRequest(CamelModel):
    parcel_ids: list[str]


class ReturnRequest(CamelModel):
    reason: str
    carrier: str
    handover_no: str


class ShiftRequest(CamelModel):
    work_date: str
    time_slot: str
    staff_id: str
    post: str


# M7 配置
class ConfigValueRequest(CamelModel):
    value: str
