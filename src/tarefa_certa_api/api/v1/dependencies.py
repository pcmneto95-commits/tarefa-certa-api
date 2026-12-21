from typing import Annotated

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.core.config import Settings, get_settings
from tarefa_certa_api.core.database import get_db_session
from tarefa_certa_api.core.exceptions import BadRequestError, UnauthorizedError
from tarefa_certa_api.core.security import decode_token
from tarefa_certa_api.models.user import User
from tarefa_certa_api.services.ai_service import AiService, build_transport
from tarefa_certa_api.services.auth_service import AuthService

bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not credentials.credentials
    ):
        raise UnauthorizedError("Token de autenticação ausente ou inválido.")

    token_data = decode_token(
        credentials.credentials,
        expected_type="access",
        settings=settings,
    )
    service = AuthService(session=session, settings=settings)
    user = await service.get_active_user(token_data.sub)
    # Usado como chave do rate limit por usuário (ver core.rate_limit).
    request.state.user_id = user.id
    return user


def get_idempotency_key(
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> str | None:
    if idempotency_key is None:
        return None
    stripped = idempotency_key.strip()
    if not stripped or len(stripped) > 255:
        raise BadRequestError(
            "O cabeçalho Idempotency-Key deve conter entre 1 e 255 caracteres."
        )
    return stripped


def get_request_id(request: Request) -> str:
    """ID de correlação definido pelo middleware (já validado e com até 64 chars)."""
    return str(getattr(request.state, "request_id", "unknown"))


def get_ai_service(
    settings: Annotated[Settings, Depends(get_settings)],
) -> AiService:
    """Sem `GEMINI_API_KEY` não há transporte: o serviço usa só o fallback local."""
    if settings.gemini_api_key is None:
        return AiService(settings=settings, transport=None)
    transport = build_transport(
        settings.gemini_api_key, settings.gemini_timeout_seconds
    )
    return AiService(settings=settings, transport=transport)
