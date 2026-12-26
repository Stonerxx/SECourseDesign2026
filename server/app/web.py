"""统一响应结构与请求追踪号。"""
import contextvars
import uuid

_trace_id: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="-")


def set_trace_id(value: str):
    _trace_id.set(value)


def get_trace_id() -> str:
    return _trace_id.get()


def new_trace_id() -> str:
    value = uuid.uuid4().hex[:16]
    set_trace_id(value)
    return value


def ok(data=None, message: str = "success") -> dict:
    return {"success": True, "code": "OK", "message": message, "data": data, "traceId": get_trace_id()}


def err(code: str, message: str, http_status: int = 400) -> dict:
    return {"success": False, "code": code, "message": message, "data": None, "traceId": get_trace_id()}
