import logging
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.router import router as api_v1_router
from app.core.config import get_settings
from app.core.logging import request_id_ctx, setup_logging, user_id_ctx
from app.core.security import decode_access_token

logger = logging.getLogger("servicedelivery-api")


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging("servicedelivery-api", "servicedelivery-api.jsonl")

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )

    @app.middleware("http")
    async def observability_middleware(request: Request, call_next):
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        req_token = request_id_ctx.set(req_id)

        uid: str | None = None
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            try:
                payload = decode_access_token(auth_header[7:].strip())
                uid = str(payload.get("sub")) if payload.get("sub") else None
            except Exception:
                uid = None
        usr_token = user_id_ctx.set(uid)

        start = time.perf_counter()
        try:
            response = await call_next(request)
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.info(
                "%s %s -> %s",
                request.method,
                request.url.path,
                response.status_code,
                extra={
                    "context": {
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": response.status_code,
                        "duration_ms": duration_ms,
                        "client_ip": request.client.host if request.client else None,
                    }
                },
            )
            response.headers["X-Request-ID"] = req_id
            return response
        except Exception:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.exception(
                "Unhandled exception on %s %s",
                request.method,
                request.url.path,
                extra={
                    "context": {
                        "method": request.method,
                        "path": request.url.path,
                        "duration_ms": duration_ms,
                    }
                },
            )
            return JSONResponse(
                status_code=500,
                content={"detail": "Error interno del servidor", "request_id": req_id},
                headers={"X-Request-ID": req_id},
            )
        finally:
            request_id_ctx.reset(req_token)
            user_id_ctx.reset(usr_token)

    app.include_router(api_v1_router, prefix=settings.api_v1_prefix)

    frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if frontend_dist.is_dir():
        app.mount("/", StaticFiles(directory=str(frontend_dist), html=True), name="frontend")

    return app


app = create_app()
