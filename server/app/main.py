"""应用装配：路由注册、统一响应、异常处理、后台工作进程（《详细设计》2.1）。"""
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
from .db import Base, make_engine, make_session_factory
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


async def _worker(app: FastAPI):
    """通知扫描重试（每 5s）+ 滞留判定、临期提醒与看板快照（每 60s）。"""
    from .modules.m3_notify.service import dispatch_pending
    from .modules.m6_ops.service import auto_remind_overdue, ensure_overdue, refresh_snapshot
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
                    refresh_snapshot(db, force=True)
        except Exception:
            logger.exception("background worker iteration failed")
        await asyncio.sleep(5)


def create_app(engine=None, enable_worker: bool | None = None) -> FastAPI:
    if not os.environ.get("CPSMS_JWT_SECRET") and not os.environ.get("PYTEST_CURRENT_TEST"):
        logger.warning("CPSMS_JWT_SECRET 未设置，正在使用开发默认值；生产环境必须注入强随机密钥")
    app = FastAPI(title="校园快递驿站包裹管理系统 API", version="0.1.0", docs_url="/api/docs")

    engine = engine or make_engine(config.DB_URL)
    session_factory = make_session_factory(engine)
    app.state.session_factory = session_factory
    app.state.decode_token = security.decode_token

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        Base.metadata.create_all(engine)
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
        response = await call_next(request)
        response.headers["X-Trace-Id"] = tid
        return response

    @app.exception_handler(BizError)
    async def biz_error_handler(request: Request, exc: BizError):
        return JSONResponse(status_code=exc.http_status, content=err(exc.code, exc.message))

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException):
        return JSONResponse(status_code=exc.status_code, content=err(exc.detail, str(exc.detail)))

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content=err("VALIDATION_ERROR", "请求参数不合法：" + str(exc.errors())[:200]))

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
