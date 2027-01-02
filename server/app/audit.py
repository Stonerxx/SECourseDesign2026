"""业务异常与审计日志写入。"""
import logging

from . import models, security

logger = logging.getLogger(__name__)


class BizError(Exception):
    """带 HTTP 状态码和错误码的业务异常。"""

    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def audit(session, actor_id, actor_role, action, result="SUCCESS",
          object_type=None, object_id=None, detail=None, ip=None, trace_id=None):
    """写一条审计记录；写入失败时记录日志，但不向业务层抛出。"""
    try:
        session.add(models.AuditLog(
            actor_id=actor_id, actor_role=actor_role, action=action,
            object_type=object_type, object_id=object_id, result=result,
            ip=ip, detail=security.redact_text(detail) if detail else None, trace_id=trace_id,
        ))
        session.commit()
    except Exception:
        logger.exception("audit write failed for action=%s actor=%s", action, actor_id)
        session.rollback()
