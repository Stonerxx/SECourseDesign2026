"""M4 出库与代取 —— HTTP 层（契约：OpenAPI 3.4 节）。"""
from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ... import config, schemas
from ...deps import ROLE_MANAGER, ROLE_STAFF, get_current_user, get_db, require_role
from ...web import get_trace_id, ok
from . import service

router = APIRouter(tags=["Outbound"])


@router.post("/outbound/checkout")
def checkout(body: schemas.CheckoutRequest,
             idempotency_key: str = Query(..., alias="Idempotency-Key"),
             user=Depends(get_current_user), db: Session = Depends(get_db)):
    data, replayed = service.checkout(db, user, body.parcel_id, body.credential_type,
                                      body.credential, idempotency_key, body.device_id)
    envelope = ok(data, data["message"])
    headers = {"Idempotent-Replayed": "true"} if replayed else {}
    return JSONResponse(status_code=200, content=envelope, headers=headers)


@router.get("/my/remaining-count")
def remaining(user=Depends(require_role("student")), db: Session = Depends(get_db)):
    return ok(service.remaining(db, user))


@router.post("/parcels/{parcel_id}/authorizations", status_code=201)
def authorize(parcel_id: str, body: schemas.AuthorizationCreateRequest,
              user=Depends(require_role("student")), db: Session = Depends(get_db)):
    data = service.authorize(db, user, parcel_id, body.proxy_id, body.valid_hours)
    return ok(data, "授权已生成，动态码仅展示一次，请立即转发代取人")


@router.get("/authorizations/{authorization_id}")
def get_authorization(authorization_id: str, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return ok(service.get_authorization(db, authorization_id, user))


@router.post("/authorizations/{authorization_id}/revoke")
def revoke(authorization_id: str, user=Depends(require_role("student", ROLE_STAFF, ROLE_MANAGER)),
           db: Session = Depends(get_db)):
    return ok(service.revoke(db, user, authorization_id), "授权已撤销")


@router.get("/authorizations/{authorization_id}/pickup-info")
def pickup_info(authorization_id: str, user=Depends(require_role("student", ROLE_STAFF, ROLE_MANAGER)),
                db: Session = Depends(get_db)):
    return ok(service.pickup_info(db, authorization_id, user))


@router.post("/kiosk/offline-batches")
def offline_sync(body: schemas.OfflineBatchRequest,
                 x_device_key: str = Header(..., alias="X-Device-Key"),
                 _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    if x_device_key != config.KIOSK_DEVICE_KEY:
        from ...audit import BizError
        raise BizError("DEVICE_UNAUTHORIZED", "设备凭据无效", 403)
    return ok(service.offline_sync(db, body.device_id, body.records))
