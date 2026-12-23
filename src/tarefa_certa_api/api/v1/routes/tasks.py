from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.api.v1.dependencies import (
    get_current_user,
    get_idempotency_key,
    get_request_id,
)
from tarefa_certa_api.core.config import Settings, get_settings
from tarefa_certa_api.core.database import get_db_session
from tarefa_certa_api.core.openapi import RESPONSE_401, RESPONSE_409
from tarefa_certa_api.models.task import TaskPriority, TaskStatus
from tarefa_certa_api.models.user import User
from tarefa_certa_api.schemas.common import PaginatedResponse
from tarefa_certa_api.schemas.task import (
    TaskCreate,
    TaskResponse,
    TaskRestoreRequest,
    TaskStatusPatch,
    TaskUpdate,
)
from tarefa_certa_api.services.task_service import TaskService

router = APIRouter(prefix="/tasks", tags=["Tarefas"], responses=RESPONSE_401)


@router.post(
    "",
    summary="Cria uma nova tarefa com suporte a idempotência via Idempotency-Key",
    status_code=status.HTTP_201_CREATED,
    response_model=TaskResponse,
)
async def create_task(
    payload: TaskCreate,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    request_id: Annotated[str, Depends(get_request_id)],
    idempotency_key: Annotated[str | None, Depends(get_idempotency_key)] = None,
) -> TaskResponse:
    service = TaskService(session=session, settings=settings)
    result = await service.create_task(
        owner_id=current_user.id,
        payload=payload,
        request_id=request_id,
        idempotency_key=idempotency_key,
    )
    response.status_code = result.status_code
    if result.replayed:
        response.headers["X-Idempotent-Replayed"] = "true"
    return result.task


@router.get(
    "",
    summary="Lista tarefas do usuário autenticado com paginação e filtros",
    description=(
        "Por padrão oculta tarefas removidas. Use `include_deleted=true` para "
        "incluir a lixeira; o filtro por dono continua obrigatório."
    ),
    response_model=PaginatedResponse[TaskResponse],
)
async def list_tasks(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    task_status: Annotated[TaskStatus | None, Query(alias="status")] = None,
    priority: Annotated[TaskPriority | None, Query()] = None,
    search: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    include_deleted: Annotated[
        bool,
        Query(description="Inclui tarefas na lixeira (soft delete). Só as suas."),
    ] = False,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PaginatedResponse[TaskResponse]:
    service = TaskService(session=session, settings=settings)
    return await service.list_tasks(
        owner_id=current_user.id,
        task_status=task_status,
        priority=priority,
        search=search,
        include_deleted=include_deleted,
        page=page,
        size=size,
    )


@router.get(
    "/{task_id}",
    summary="Obtém detalhes de uma tarefa pelo ID",
    response_model=TaskResponse,
)
async def get_task(
    task_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TaskResponse:
    service = TaskService(session=session, settings=settings)
    return await service.get_task(owner_id=current_user.id, task_id=task_id)


@router.patch(
    "/{task_id}",
    summary="Atualiza parcialmente uma tarefa com Optimistic Locking",
    response_model=TaskResponse,
    responses=RESPONSE_409,
)
async def update_task(
    task_id: UUID,
    payload: TaskUpdate,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TaskResponse:
    service = TaskService(session=session, settings=settings)
    return await service.update_task(
        owner_id=current_user.id,
        task_id=task_id,
        payload=payload,
    )


@router.patch(
    "/{task_id}/status",
    summary="Atualiza apenas o status de uma tarefa validando transição e versão",
    response_model=TaskResponse,
    responses=RESPONSE_409,
)
async def patch_task_status(
    task_id: UUID,
    payload: TaskStatusPatch,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TaskResponse:
    service = TaskService(session=session, settings=settings)
    return await service.patch_status(
        owner_id=current_user.id,
        task_id=task_id,
        payload=payload,
    )


@router.delete(
    "/{task_id}",
    summary="Realiza soft delete de uma tarefa",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_task(
    task_id: UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    service = TaskService(session=session, settings=settings)
    await service.delete_task(owner_id=current_user.id, task_id=task_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{task_id}/restore",
    summary="Restaura uma tarefa removida (exige a versão atual)",
    description=(
        "Restaura uma tarefa removida via soft delete. O corpo deve trazer a "
        "`version` atual da tarefa removida (Optimistic Locking, igual a "
        "`PATCH`): versão divergente retorna **409** "
        "(`urn:tarefa-certa:error:optimistic-lock`); tarefa já ativa retorna "
        "**409**; tarefa de outro usuário retorna **404**."
    ),
    response_model=TaskResponse,
    responses=RESPONSE_409,
)
async def restore_task(
    task_id: UUID,
    payload: TaskRestoreRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TaskResponse:
    service = TaskService(session=session, settings=settings)
    return await service.restore_task(
        owner_id=current_user.id, task_id=task_id, version=payload.version
    )
