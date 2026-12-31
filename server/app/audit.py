"""业务错误与审计工具（ADR-0007：只追加、与业务事务解耦但补偿记录）。"""
import logging

from . import models, security

logger = logging.getLogger(__name__)


class BizError(Exception):
    """业务异常：语义化 HTTP 状态码 + 业务错误码（接口文档 1.3）。"""

    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def audit(session, actor_id, actor_role, action, result="SUCCESS",
          object_type=None, object_id=None, detail=None, ip=None, trace_id=None):
    """写审计（只追加）。审计写入失败不回滚业务（ADR-0007），由调用方决定是否告警。"""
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
