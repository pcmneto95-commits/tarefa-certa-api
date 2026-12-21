from typing import Any

import structlog
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException as StarletteHTTPException

PROBLEM_MEDIA_TYPE = "application/problem+json"
logger = structlog.get_logger(__name__)


class AppError(Exception):
    """Exceção base de domínio mapeada para RFC 7807."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_type: str = "urn:tarefa-certa:error:internal"
    title: str = "Erro interno do servidor"

    def __init__(
        self,
        detail: str,
        *,
        status_code: int | None = None,
        error_type: str | None = None,
        title: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        if status_code is not None:
            self.status_code = status_code
        if error_type is not None:
            self.error_type = error_type
        if title is not None:
            self.title = title
        self.headers = headers


class BadRequestError(AppError):
    status_code = status.HTTP_400_BAD_REQUEST
    error_type = "urn:tarefa-certa:error:bad-request"
    title = "Requisição inválida"


class UnauthorizedError(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    error_type = "urn:tarefa-certa:error:unauthorized"
    title = "Não autenticado"

    def __init__(self, detail: str = "Credenciais inválidas ou ausentes.") -> None:
        super().__init__(detail, headers={"WWW-Authenticate": "Bearer"})


class ForbiddenError(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    error_type = "urn:tarefa-certa:error:forbidden"
    title = "Acesso negado"


class NotFoundError(AppError):
    status_code = status.HTTP_404_NOT_FOUND
    error_type = "urn:tarefa-certa:error:not-found"
    title = "Recurso não encontrado"


class ConflictError(AppError):
    status_code = status.HTTP_409_CONFLICT
    error_type = "urn:tarefa-certa:error:conflict"
    title = "Conflito de estado"


class OptimisticLockError(ConflictError):
    error_type = "urn:tarefa-certa:error:optimistic-lock"
    title = "Conflito de concorrência otimista"


class IdempotencyConflictError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_type = "urn:tarefa-certa:error:idempotency-conflict"
    title = "Conflito de payload na chave de idempotência"


class InvalidStatusTransitionError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_type = "urn:tarefa-certa:error:invalid-status-transition"
    title = "Transição de status inválida"


class PayloadTooLargeError(AppError):
    status_code = status.HTTP_413_CONTENT_TOO_LARGE
    error_type = "urn:tarefa-certa:error:payload-too-large"
    title = "Conteúdo grande demais"


class UnsupportedMediaTypeError(AppError):
    status_code = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
    error_type = "urn:tarefa-certa:error:unsupported-media-type"
    title = "Tipo de arquivo não suportado"


class ServiceUnavailableError(AppError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    error_type = "urn:tarefa-certa:error:service-unavailable"
    title = "Serviço indisponível"


def _get_request_id(request: Request) -> str | None:
    request_id = getattr(request.state, "request_id", None)
    return str(request_id) if request_id is not None else None


def build_problem_response(
    request: Request,
    *,
    status_code: int,
    error_type: str,
    title: str,
    detail: str,
    headers: dict[str, str] | None = None,
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": error_type,
        "title": title,
        "status": status_code,
        "detail": detail,
        "instance": str(request.url.path),
        "request_id": _get_request_id(request),
    }
    if extra:
        body.update(extra)
    return JSONResponse(
        status_code=status_code,
        content=body,
        media_type=PROBLEM_MEDIA_TYPE,
        headers=headers,
    )


async def _app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, AppError):
        return await _unhandled_exception_handler(request, exc)
    return build_problem_response(
        request,
        status_code=exc.status_code,
        error_type=exc.error_type,
        title=exc.title,
        detail=exc.detail,
        headers=exc.headers,
    )


async def _http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):
        return await _unhandled_exception_handler(request, exc)
    detail = exc.detail or "Erro na requisição HTTP."
    return build_problem_response(
        request,
        status_code=exc.status_code,
        error_type=f"urn:tarefa-certa:error:http-{exc.status_code}",
        title="Erro HTTP",
        detail=detail,
        headers=dict(exc.headers) if exc.headers else None,
    )


async def _validation_exception_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        return await _unhandled_exception_handler(request, exc)
    errors = [
        {
            "loc": list(err.get("loc", ())),
            "msg": str(err.get("msg", "")),
            "type": str(err.get("type", "")),
        }
        for err in exc.errors()
    ]
    return build_problem_response(
        request,
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        error_type="urn:tarefa-certa:error:validation",
        title="Erro de validação",
        detail="Os dados enviados na requisição falharam na validação.",
        extra={"errors": errors},
    )


async def _rate_limit_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RateLimitExceeded):
        return await _unhandled_exception_handler(request, exc)
    return build_problem_response(
        request,
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        error_type="urn:tarefa-certa:error:rate-limit",
        title="Limite de requisições excedido",
        detail=f"Muitas tentativas em sequência. Limite aplicado: {exc.detail}.",
        headers={"Retry-After": "60"},
    )


async def _unhandled_exception_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    logger.exception(
        "unhandled_exception",
        path=str(request.url.path),
        method=request.method,
        exc_info=exc,
    )
    return build_problem_response(
        request,
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        error_type="urn:tarefa-certa:error:internal",
        title="Erro interno do servidor",
        detail="Ocorreu um erro inesperado ao processar a requisição.",
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(RequestValidationError, _validation_exception_handler)
    app.add_exception_handler(RateLimitExceeded, _rate_limit_handler)
    app.add_exception_handler(Exception, _unhandled_exception_handler)
