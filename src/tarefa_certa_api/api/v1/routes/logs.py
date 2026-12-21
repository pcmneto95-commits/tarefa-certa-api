from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.api.v1.dependencies import get_current_user
from tarefa_certa_api.core.database import get_db_session
from tarefa_certa_api.models.access_log import AccessAction
from tarefa_certa_api.models.user import User
from tarefa_certa_api.schemas.access_log import AccessLogResponse
from tarefa_certa_api.schemas.common import PaginatedResponse
from tarefa_certa_api.services.access_log_service import AccessLogService

router = APIRouter(prefix="/logs", tags=["Auditoria"])


@router.get(
    "",
    summary="Lista os registros de acesso/ações do usuário (mais recentes primeiro)",
    response_model=PaginatedResponse[AccessLogResponse],
)
async def list_logs(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    action: Annotated[AccessAction | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PaginatedResponse[AccessLogResponse]:
    service = AccessLogService(session)
    return await service.list_logs(current_user.id, action=action, page=page, size=size)
