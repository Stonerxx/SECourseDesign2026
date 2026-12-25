"""M3 查询与通知 —— HTTP 层（契约：OpenAPI 3.3 节）。"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ...deps import ROLE_MANAGER, ROLE_STAFF, get_current_user, get_db, require_role
from ...web import ok
from . import service

router = APIRouter(tags=["Notifications"])


@router.get("/my/parcels")
def my_parcels(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
               user=Depends(require_role("student")), db: Session = Depends(get_db)):
    return ok(service.my_parcels(db, user, page, size))


@router.get("/parcels/lookup")
def lookup(waybill_no: str = Query(..., alias="waybillNo"),
           user=Depends(require_role("student")), db: Session = Depends(get_db)):
    return ok(service.lookup(db, user, waybill_no))


@router.get("/parcels/{parcel_id}/timeline")
def timeline(parcel_id: str, user=Depends(require_role("student", ROLE_STAFF, ROLE_MANAGER)),
             db: Session = Depends(get_db)):
    from ..m2_intake.service import _get_parcel
    return ok(service.timeline(db, _get_parcel(db, parcel_id), user))


@router.get("/station/load")
def station_load(user=Depends(get_current_user), db: Session = Depends(get_db)):
    return ok(service.station_load(db))


@router.get("/notifications")
def my_notifications(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
                     user=Depends(get_current_user), db: Session = Depends(get_db)):
    return ok(service.my_notifications(db, user, page, size))


@router.post("/notifications/{notification_id}/retry")
def retry(notification_id: str, _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)),
          db: Session = Depends(get_db)):
    return ok(service.retry_notification(db, _, notification_id))
