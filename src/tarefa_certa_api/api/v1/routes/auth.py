from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.api.v1.dependencies import get_current_user, get_request_id
from tarefa_certa_api.core.config import Settings, get_settings
from tarefa_certa_api.core.database import get_db_session
from tarefa_certa_api.core.openapi import RESPONSE_401, RESPONSE_409
from tarefa_certa_api.core.rate_limit import limit_route
from tarefa_certa_api.models.user import User
from tarefa_certa_api.schemas.auth import (
    LogoutRequest,
    RefreshTokenRequest,
    TokenPair,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)
from tarefa_certa_api.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["Autenticação"])


def _login_rate_limit(*_args: object) -> str:
    return get_settings().rate_limit_login


def _refresh_rate_limit(*_args: object) -> str:
    return get_settings().rate_limit_refresh


@router.post(
    "/register",
    summary="Registra um novo usuário",
    status_code=status.HTTP_201_CREATED,
    response_model=UserResponse,
    responses=RESPONSE_409,
)
async def register(
    payload: UserRegisterRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> UserResponse:
    service = AuthService(session=session, settings=settings)
    return await service.register(payload)


@router.post(
    "/login",
    summary="Autentica usuário e retorna par de tokens JWT",
    response_model=TokenPair,
    responses=RESPONSE_401,
)
@limit_route(_login_rate_limit)
async def login(
    request: Request,
    response: Response,
    payload: UserLoginRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    request_id: Annotated[str, Depends(get_request_id)],
) -> TokenPair:
    del request, response
    service = AuthService(session=session, settings=settings)
    return await service.login(payload, request_id=request_id)


@router.post(
    "/refresh",
    summary="Rotaciona o refresh token: revoga o atual e devolve um novo par",
    response_model=TokenPair,
    responses=RESPONSE_401,
)
@limit_route(_refresh_rate_limit)
async def refresh_tokens(
    request: Request,
    response: Response,
    payload: RefreshTokenRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    request_id: Annotated[str, Depends(get_request_id)],
) -> TokenPair:
    del request, response
    service = AuthService(session=session, settings=settings)
    return await service.refresh(payload, request_id=request_id)


@router.post(
    "/logout",
    summary="Encerra a sessão revogando o refresh token informado",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses=RESPONSE_401,
)
@limit_route(_refresh_rate_limit)
async def logout(
    request: Request,
    response: Response,
    payload: LogoutRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    request_id: Annotated[str, Depends(get_request_id)],
) -> None:
    del request, response
    service = AuthService(session=session, settings=settings)
    await service.logout(payload, request_id=request_id)


@router.get(
    "/me",
    summary="Retorna o perfil do usuário autenticado",
    description=(
        "Exige um access token Bearer válido. Devolve apenas os campos públicos "
        "do usuário (nunca hash de senha nem tokens)."
    ),
    response_model=UserResponse,
    responses=RESPONSE_401,
)
async def read_me(
    current_user: Annotated[User, Depends(get_current_user)],
) -> UserResponse:
    return UserResponse.model_validate(current_user)
