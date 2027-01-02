"""FastAPI 应用装配、异常处理和后台任务。"""
import asyncio
import contextlib
import logging
import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, security
from .audit import BizError
from .db import Base, check_data_key, make_engine, make_session_factory
from .modules.m1_account import router as m1_router
from .modules.m2_intake import router as m2_router
from .modules.m3_notify import router as m3_router
from .modules.m4_outbound import router as m4_router
from .modules.m5_appeal import router as m5_router
from .modules.m6_ops import router as m6_router
from .modules.m7_config import router as m7_router
from .web import err, new_trace_id

STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
logger = logging.getLogger(__name__)


class SafeAccessLog(logging.Filter):
    """Uvicorn 访问日志只保留路径，过滤检索参数中的手机号和取件码。"""
    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5:
            client, method, target, version, status = record.args
            record.args = (client, method, target.partition("?")[0], version, status)
        return True


logging.getLogger("uvicorn.access").addFilter(SafeAccessLog())


async def _worker(app: FastAPI):
    """每 5 秒检查通知及看板快照，滞留判定和提醒每分钟执行。"""
    from .modules.m3_notify.service import dispatch_pending
    from .modules.m6_ops.service import (
        auto_remind_overdue,
        ensure_overdue,
        refresh_snapshot,
    )
    tick = 0
    while True:
        try:
            with app.state.session_factory() as db:
                dispatch_pending(db)
            tick += 1
            if tick % 12 == 0:      # 每 60 秒
                with app.state.session_factory() as db:
                    ensure_overdue(db)
                    auto_remind_overdue(db)
            with app.state.session_factory() as db:
                refresh_snapshot(db)
        except Exception:
            logger.exception("background worker iteration failed")
        await asyncio.sleep(5)


def create_app(engine=None, enable_worker: bool | None = None) -> FastAPI:
    app = FastAPI(title="校园快递驿站包裹管理系统 API", version="0.1.0", docs_url="/api/docs")

    engine = engine or make_engine(config.DB_URL)
    session_factory = make_session_factory(engine)
    app.state.session_factory = session_factory
    app.state.decode_token = security.decode_token

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        Base.metadata.create_all(engine)
        check_data_key(engine)
        worker_on = config.WORKER_ENABLED if enable_worker is None else enable_worker
        task = asyncio.create_task(_worker(app)) if worker_on else None
        yield
        if task:
            task.cancel()

    app.router.lifespan_context = lifespan

    # 统一响应与异常（接口文档 1.3）
    @app.middleware("http")
    async def trace_middleware(request: Request, call_next):
        tid = new_trace_id()
        # 仅允许本机开发使用 HTTP。生产 TLS 可在受信反向代理终止。
        local = request.client and request.client.host in ("127.0.0.1", "::1")
        if request.url.scheme != "https" and (config.PRODUCTION or not local):
            return JSONResponse(status_code=403, content=err("HTTPS_REQUIRED", "请使用 HTTPS 访问"))
        response = await call_next(request)
        response.headers["X-Trace-Id"] = tid
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.exception_handler(BizError)
    async def biz_error_handler(request: Request, exc: BizError):
        return JSONResponse(status_code=exc.http_status, content=err(exc.code, exc.message))

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException):
        return JSONResponse(status_code=exc.status_code, content=err(exc.detail, str(exc.detail)))

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content=err("VALIDATION_ERROR", "请求参数不合法，请检查必填项和格式"))

    # 路由注册（契约路径见 docs/api/openapi.yaml）
    api_prefix = "/api/v1"
    app.include_router(m1_router.router, prefix=api_prefix)
    app.include_router(m1_router.users_router, prefix=api_prefix)
    # 注意注册顺序：/parcels/lookup 必须先于 /parcels/{parcel_id}（Starlette 按注册顺序匹配）
    app.include_router(m3_router.router, prefix=api_prefix)
    app.include_router(m2_router.router, prefix=api_prefix)
    app.include_router(m4_router.router, prefix=api_prefix)
    app.include_router(m5_router.router, prefix=api_prefix)
    app.include_router(m6_router.router, prefix=api_prefix)
    app.include_router(m7_router.router, prefix=api_prefix)

    if os.path.isdir(STATIC_DIR):
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(os.path.join(STATIC_DIR, "index.html"))

    return app


app = create_app()
