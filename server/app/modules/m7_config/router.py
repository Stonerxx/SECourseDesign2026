"""M7 配置与审计 —— HTTP 层（契约：OpenAPI 3.7 节）。"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ... import schemas
from ...deps import ROLE_MANAGER, get_db, require_role
from ...web import ok
from . import service

router = APIRouter(tags=["Config"])


@router.get("/config")
def list_configs(_=Depends(require_role(ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.list_configs(db))


@router.put("/config/{config_key}")
def put_config(config_key: str, body: schemas.ConfigValueRequest,
               _=Depends(require_role(ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.put_config(db, _, config_key, body.config_value, body.value_type, body.description))


@router.get("/audit-logs")
def query_audit(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
                action: str | None = Query(None),
                actor_id: str | None = Query(None, alias="actorId"),
                object_id: str | None = Query(None, alias="objectId"),
                from_: str | None = Query(None, alias="from"),
                to: str | None = Query(None),
                _=Depends(require_role(ROLE_MANAGER)), db: Session = Depends(get_db)):
    return ok(service.query_audit(db, page, size, action, object_id, actor_id, from_, to))
