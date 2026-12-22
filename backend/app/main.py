"""FastAPI application factory."""
from __future__ import annotations

import logging
import threading
import time

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api import accounts as accounts_api
from .api import announcements as announcements_api
from .api import auth as auth_api
from .api import balances as balances_api
from .api import checkin_config as checkin_config_api
from .api import gateway as gateway_api
from .api import gateway_keys as gateway_keys_api
from .api import health as health_api
from .api import jobs as jobs_api
from .api import notifications as notifications_api
from .api import platforms as platforms_api
from .api import settings as settings_api
from .api import summary as summary_api
from .api import users as users_api
from .api import zhima as zhima_api
from .api.deps import LoginRateLimiter
from .config import Settings
from .core.errors import ApiError
from .core.ids import new_trace_id
from .core.redaction import safe_log_fields
from .lifespan import lifespan

logger = logging.getLogger("hub.http")
_HEALTH_PATHS = {"/health/live", "/health/ready"}


class _ImmutableStaticFiles(StaticFiles):
    """StaticFiles that marks fingerprinted /assets responses as immutable."""

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def _index_response(static_dir):
    index = static_dir / "index.html"
    if index.is_file():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    raise StarletteHTTPException(status_code=404, detail="Not Found")

_STATUS_CODES = {
    400: "VALIDATION_ERROR",
    401: "AUTH_REQUIRED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    429: "RATE_LIMITED",
}


def _problem(request: Request, *, status: int, code: str, message: str, headers=None):
    trace_id = getattr(request.state, "trace_id", None) or new_trace_id()
    response = JSONResponse(
        status_code=status,
        media_type="application/problem+json",
        content={"code": code, "message": message, "trace_id": trace_id},
    )
    if headers:
        for key, value in headers.items():
            response.headers[key] = value
    return response


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    app = FastAPI(
        title="AI Credits Hub",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.bootstrap_lock = threading.Lock()
    app.state.login_limiter = LoginRateLimiter(settings.login_limit, settings.login_window_seconds)
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.middleware("http")
    async def trace_middleware(request: Request, call_next):
        trace_id = new_trace_id()
        request.state.trace_id = trace_id
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        duration_ms = int((time.perf_counter() - started) * 1000)
        log = logger.debug if request.url.path in _HEALTH_PATHS else logger.info
        log(
            "request %s",
            safe_log_fields(
                {
                    "trace_id": trace_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": duration_ms,
                }
            ),
        )
        return response

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError):
        return _problem(request, status=exc.status, code=exc.code, message=exc.message, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        return _problem(
            request, status=422, code="VALIDATION_ERROR", message="请求参数不合法"
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException):
        code = _STATUS_CODES.get(exc.status_code, "ERROR")
        message = exc.detail if isinstance(exc.detail, str) else "请求失败"
        return _problem(request, status=exc.status_code, code=code, message=message)

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception):
        logger.exception(
            "unhandled error %s",
            safe_log_fields(
                {
                    "trace_id": getattr(request.state, "trace_id", ""),
                    "method": request.method,
                    "path": request.url.path,
                }
            ),
        )
        return _problem(
            request, status=500, code="INTERNAL_ERROR", message="服务内部错误"
        )

    v1 = APIRouter(prefix="/api/v1")
    v1.include_router(auth_api.router)
    v1.include_router(users_api.router)
    v1.include_router(platforms_api.router)
    v1.include_router(accounts_api.router)
    v1.include_router(accounts_api.authorization_router)
    v1.include_router(jobs_api.router)
    v1.include_router(balances_api.router)
    v1.include_router(summary_api.router)
    v1.include_router(settings_api.router)
    v1.include_router(notifications_api.router)
    v1.include_router(announcements_api.router)
    v1.include_router(gateway_keys_api.router)
    v1.include_router(checkin_config_api.router)
    v1.include_router(zhima_api.router)
    app.include_router(v1)
    app.include_router(health_api.router)
    # The forwarding surface lives at the application root (/v1/...), before the
    # SPA catch-all below so a GET /v1/models is not answered with index.html.
    app.include_router(gateway_api.router)

    _mount_spa(app, settings)
    return app


def _mount_spa(app: FastAPI, settings: Settings) -> None:
    static_dir = settings.static_dir
    if not static_dir.is_dir():
        # No frontend build present: API keeps working, no error is raised.
        return
    assets = static_dir / "assets"
    if assets.is_dir():
        app.mount(
            "/assets",
            _ImmutableStaticFiles(directory=str(assets)),
            name="assets",
        )

    @app.get("/", include_in_schema=False)
    def spa_root():
        return _index_response(static_dir)

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path.startswith("api/") or full_path.startswith("health/"):
            raise StarletteHTTPException(status_code=404, detail="Not Found")
        candidate = (static_dir / full_path).resolve()
        try:
            candidate.relative_to(static_dir.resolve())
        except ValueError:
            raise StarletteHTTPException(status_code=404, detail="Not Found")
        if candidate.is_file():
            return FileResponse(candidate)
        return _index_response(static_dir)


app = create_app()
