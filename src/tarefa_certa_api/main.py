import re
from collections.abc import Awaitable, Callable
from time import perf_counter
from uuid import uuid4

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.formparsers import MultiPartParser

from tarefa_certa_api.api.v1.router import api_v1_router
from tarefa_certa_api.api.v1.routes import health
from tarefa_certa_api.core.body_limit import BodySizeLimitMiddleware
from tarefa_certa_api.core.config import get_settings
from tarefa_certa_api.core.exceptions import register_exception_handlers
from tarefa_certa_api.core.logging import configure_logging, get_logger
from tarefa_certa_api.core.rate_limit import limiter

logger = get_logger(__name__)

_REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,64}")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(log_level="DEBUG" if settings.debug else "INFO")

    application = FastAPI(
        title=settings.app_name,
        description=(
            "API REST de Tarefas, Trilhas de Estudo com IA (Gemini com fallback) "
            "e Auditoria, com autenticação JWT (rotação de refresh token), "
            "idempotência, Optimistic Locking e soft delete com restauração."
        ),
        version="0.1.0",
        debug=settings.debug,
    )

    # Upload do print: corpo limitado antes do parser e `spool_max_size` acima do
    # limite, para o Starlette manter o arquivo em memória (sem arquivo temporário).
    upload_body_limit = settings.ai_max_image_bytes + 256 * 1024
    MultiPartParser.spool_max_size = upload_body_limit + 1
    application.state.limiter = limiter
    # Mais interno de propósito: a resposta 413 sai com CORS e X-Request-ID.
    application.add_middleware(
        BodySizeLimitMiddleware,
        path_suffix="/trilhas/analyze-image",
        max_bytes=upload_body_limit,
    )
    register_exception_handlers(application)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "X-Request-ID",
            "X-Process-Time",
            "X-Idempotent-Replayed",
        ],
    )

    @application.middleware("http")
    async def request_context_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        incoming_request_id = request.headers.get("X-Request-ID", "")
        # Só aceita IDs simples (vão para logs, banco e header de resposta).
        request_id = (
            incoming_request_id
            if _REQUEST_ID_PATTERN.fullmatch(incoming_request_id)
            else str(uuid4())
        )
        request.state.request_id = request_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)

        start = perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
        finally:
            duration_ms = round((perf_counter() - start) * 1000, 2)
            logger.info(
                "http_request",
                request_id=request_id,
                method=request.method,
                route=request.url.path,
                status_code=status_code,
                latency_ms=duration_ms,
            )
            structlog.contextvars.clear_contextvars()

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time"] = f"{duration_ms:.2f}ms"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    application.include_router(health.router)
    application.include_router(api_v1_router)
    return application


app = create_app()
