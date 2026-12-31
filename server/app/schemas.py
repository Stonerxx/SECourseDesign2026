"""请求 DTO（camelCase 别名，与 docs/api/openapi.yaml 契约一致；ADR-0002）。"""
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .security import redact_text


def to_camel(s: str) -> str:
    parts = s.split("_")
    return parts[0] + "".join(p.capitalize() for p in parts[1:])


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    @field_validator("description", "conclusion", "measures", "result", "reason", "type",
                     "company", "carrier", "post", "time_slot", check_fields=False)
    @classmethod
    def redact_notes(cls, value):
        return redact_text(value) if value else value


# M1 账号与权限
class LoginRequest(CamelModel):
    account: str
    password: str


class UserCreateRequest(CamelModel):
    account: str
    display_name: str
    phone: str = Field(pattern=r"^1[3-9]\d{9}$")
    initial_password: str | None = None
    roles: list[str]


class UserRolesRequest(CamelModel):
    roles: list[str]


class UserStatusRequest(CamelModel):
    status: str  # ACTIVE/DISABLED
    reason: str | None = None


# M2 入库与库位
class ParcelRegisterRequest(CamelModel):
    waybill_no: str = Field(min_length=1, max_length=64, pattern=r"\S")
    company: str | None = None
    courier_code: str | None = Field(default=None, max_length=64)  # 快递公司自有码（US-13，如顺丰四位码）
    recipient_id: str | None = None
    recipient_phone: str = Field(pattern=r"^1[3-9]\d{9}$")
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
    valid_hours: int = Field(ge=1, le=168)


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
    reason: str


class ExceptionCreateRequest(CamelModel):
    parcel_id: str
    appeal_ticket_id: str | None = None
    exception_type: str = Field(pattern="^(WRONG_PICKUP|MISSED_SCAN|DAMAGED|LOST)$")
    related_credential: str | None = None
    measures: str | None = None
    result: str | None = None


class ExceptionUpdateRequest(CamelModel):
    measures: str | None = None
    result: str | None = None


# M6 滞留与看板
class QueueObservation(CamelModel):
    queue_count: int = Field(strict=True, ge=0, le=1000000)


class OverdueRemindRequest(CamelModel):
    parcel_ids: list[str]


class ReturnRequest(CamelModel):
    reason: str
    carrier: str
    handover_no: str


class ShiftRequest(CamelModel):
    work_date: str
    time_slot: str
    staff_id: str = Field(min_length=1)
    post: str


# M7 配置
class ConfigValueRequest(CamelModel):
    config_value: str
    value_type: str
    description: str | None = None
