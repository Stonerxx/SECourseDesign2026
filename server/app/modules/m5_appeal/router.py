"""M5 异常与申诉 —— HTTP 层（契约：OpenAPI 3.5 节）。"""
from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from ... import schemas
from ...deps import ROLE_MANAGER, ROLE_STAFF, get_db, require_role
from ...web import ok
from . import service

router = APIRouter(tags=["Appeals"])


@router.post("/appeals", status_code=201)
def create(body: schemas.AppealCreateRequest, user=Depends(require_role("student")),
           db: Session = Depends(get_db)):
    return ok(service.create(db, user, body.parcel_id, body.type, body.description, body.attachments),
              "申诉已提交")


@router.get("/appeals")
def list_appeals(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
                 user=Depends(require_role("student", ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.list_tickets(db, user, page, size))


@router.get("/appeals/{ticket_id}")
def get_appeal(ticket_id: str, user=Depends(require_role("student", ROLE_STAFF, ROLE_MANAGER)),
               db: Session = Depends(get_db)):
    return ok(service.get_ticket(db, user, ticket_id))


@router.post("/appeals/{ticket_id}/accept")
def accept(ticket_id: str, _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.accept(db, _, ticket_id), "已受理")


@router.post("/appeals/{ticket_id}/conclusion")
def conclude(ticket_id: str, body: schemas.AppealConclusionRequest,
             _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.conclude(db, _, ticket_id, body.conclusion, body.measures), "结论已记录")


@router.post("/appeals/{ticket_id}/close")
def close(ticket_id: str, body: schemas.AppealCloseRequest,
          _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.close(db, _, ticket_id, body.conclusion), "工单已关闭")


@router.post("/appeals/{ticket_id}/reject")
def reject(ticket_id: str, body: schemas.AppealRejectRequest,
           _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.reject(db, _, ticket_id, body.reason), "工单已驳回")


@router.post("/exceptions", status_code=201)
def create_exception(body: schemas.ExceptionCreateRequest,
                     _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.create_exception(db, _, body.parcel_id, body.appeal_ticket_id, body.exception_type,
                                       body.related_credential, body.measures, body.result), "异常已登记")


@router.get("/exceptions")
def list_exceptions(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
                    exception_type: str | None = Query(None, alias="exceptionType"),
                    parcel_id: str | None = Query(None, alias="parcelId"),
                    from_: str | None = Query(None, alias="from"),
                    to: str | None = Query(None),
                    _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.list_exceptions(db, page, size, exception_type, parcel_id, from_, to))


@router.get("/exceptions/export")
def export_exceptions(exception_type: str | None = Query(None, alias="exceptionType"),
                      parcel_id: str | None = Query(None, alias="parcelId"),
                      from_: str | None = Query(None, alias="from"), to: str | None = Query(None),
                      _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    content = service.export_exceptions(db, _, exception_type, parcel_id, from_, to)
    return Response(content=content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="exceptions.csv"'})


@router.patch("/exceptions/{exception_id}")
def update_exception(exception_id: str, body: schemas.ExceptionUpdateRequest,
                     _=Depends(require_role(ROLE_STAFF, ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.update_exception(db, _, exception_id, body.measures, body.result), "异常处理结果已更新")
