"""M2 入库与库位 —— HTTP 层（契约：OpenAPI 3.2 节）。"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ... import schemas
from ...deps import ROLE_STAFF, ROLE_MANAGER, get_db, require_role
from ...web import ok
from . import service

router = APIRouter(tags=["Parcels"])


@router.get("/locations/recommendations")
def recommend(size_type: str = Query(..., alias="sizeType", pattern="^(SMALL|LARGE)$"),
              _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.recommend_locations(db, size_type))


@router.post("/parcels", status_code=201)
def register(body: schemas.ParcelRegisterRequest,
             _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    data = service.register(db, _, body.waybill_no, body.company, body.recipient_phone,
                            body.size_type, body.recipient_id, body.courier_code)
    return ok(data, "入库登记成功")


@router.get("/parcels/duplicate-check")
def duplicate_check(waybill_no: str = Query(..., alias="waybillNo"),
                    _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.duplicate_check(db, waybill_no))


@router.get("/parcels")
def search(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
           status: str | None = Query(None), keyword: str | None = Query(None),
           _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.search_parcels(db, page, size, status, keyword))


@router.get("/parcels/{parcel_id}")
def get_parcel(parcel_id: str, user=Depends(require_role("student", ROLE_STAFF, ROLE_MANAGER)),
               db: Session = Depends(get_db)):
    return ok(service.get_parcel(db, parcel_id, user))


@router.post("/parcels/{parcel_id}/shelve")
def shelve(parcel_id: str, body: schemas.ShelveRequest,
           _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.shelve(db, _, parcel_id, body.location_id), "上架成功")


@router.post("/parcels/{parcel_id}/move")
def move(parcel_id: str, body: schemas.MoveRequest,
         _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.move(db, _, parcel_id, body.location_id, body.reason), "移位成功")


@router.post("/parcels/{parcel_id}/pickup-code/reprint")
def reprint(parcel_id: str, _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.reprint_code(db, _, parcel_id))
