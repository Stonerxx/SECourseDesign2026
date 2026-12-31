"""M6 滞留与看板 —— HTTP 层（契约：OpenAPI 3.6 节）。"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ... import schemas
from ...deps import ROLE_MANAGER, ROLE_STAFF, get_db, require_role
from ...web import ok
from . import service

router = APIRouter(tags=["Ops"])


@router.get("/overdue")
def overdue(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
            _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.overdue_list(db, page, size))


@router.post("/overdue/remind")
def remind(body: schemas.OverdueRemindRequest, _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)),
           db: Session = Depends(get_db)):
    return ok(service.remind(db, _, body.parcel_ids))


@router.post("/parcels/{parcel_id}/return")
def return_parcel(parcel_id: str, body: schemas.ReturnRequest,
                  _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.return_parcel(db, _, parcel_id, body.reason, body.carrier, body.handover_no),
              "退回已登记（终态，不可核销）")


@router.get("/dashboard/metrics")
def metrics(_=Depends(require_role(ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.dashboard_metrics(db))


@router.post("/dashboard/queue", status_code=201)
def observe_queue(body: schemas.QueueObservation, manager=Depends(require_role(ROLE_MANAGER)),
                  db: Session = Depends(get_db)):
    return ok(service.record_queue(db, manager, body.queue_count))


@router.get("/dashboard/staff")
def staff_stats(_=Depends(require_role(ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.staff_stats(db))


@router.post("/shifts", status_code=201)
def create_shift(body: schemas.ShiftRequest, _=Depends(require_role(ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.create_shift(db, _, body.work_date, body.time_slot, body.staff_id, body.post))


@router.get("/shifts")
def list_shifts(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
                _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.list_shifts(db, page, size))


@router.post("/shifts/{shift_id}/publish")
def publish_shift(shift_id: str, _=Depends(require_role(ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.publish_shift(db, _, shift_id), "排班已发布")
