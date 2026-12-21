from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.core.config import Settings
from tarefa_certa_api.core.exceptions import (
    BadRequestError,
    InvalidStatusTransitionError,
    OptimisticLockError,
)
from tarefa_certa_api.models.task import TaskPriority, TaskStatus
from tarefa_certa_api.repositories.user_repository import UserRepository
from tarefa_certa_api.schemas.task import TaskCreate, TaskStatusPatch, TaskUpdate
from tarefa_certa_api.services.task_service import TaskService, compute_request_hash


def test_compute_request_hash_eh_deterministico() -> None:
    payload_a = TaskCreate(
        title="Revisar PR",
        description="Verificar cobertura",
        status=TaskStatus.PENDENTE,
        priority=TaskPriority.ALTA,
    )
    payload_b = TaskCreate(
        title="Revisar PR",
        description="Verificar cobertura",
        status=TaskStatus.PENDENTE,
        priority=TaskPriority.ALTA,
    )
    payload_c = TaskCreate(
        title="Revisar PR",
        description="Outro texto",
        status=TaskStatus.PENDENTE,
        priority=TaskPriority.ALTA,
    )

    assert compute_request_hash(payload_a) == compute_request_hash(payload_b)
    assert compute_request_hash(payload_a) != compute_request_hash(payload_c)


async def test_task_service_transicao_status_e_concorrencia(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    user_repo = UserRepository(db_session)
    user = await user_repo.create(
        name="Ana",
        email=f"ana-{uuid4()}@exemplo.com",
        hashed_password="hash",
    )
    await db_session.commit()

    service = TaskService(session=db_session, settings=test_settings)
    created = await service.create_task(
        user.id,
        TaskCreate(title="Configurar CI", status=TaskStatus.PENDENTE),
        request_id="req-unit",
    )

    # Transição válida: pendente -> concluida
    updated = await service.patch_status(
        user.id,
        created.task.id,
        TaskStatusPatch(version=1, status=TaskStatus.CONCLUIDA),
    )
    assert updated.version == 2
    assert updated.status == TaskStatus.CONCLUIDA

    # Transição inválida: concluida -> pendente
    with pytest.raises(InvalidStatusTransitionError):
        await service.patch_status(
            user.id,
            created.task.id,
            TaskStatusPatch(version=2, status=TaskStatus.PENDENTE),
        )

    # Versão desatualizada -> OptimisticLockError
    with pytest.raises(OptimisticLockError):
        await service.update_task(
            user.id,
            created.task.id,
            TaskUpdate(version=1, title="Novo título"),
        )

    # Update vazio -> BadRequestError
    with pytest.raises(BadRequestError):
        await service.update_task(
            user.id,
            created.task.id,
            TaskUpdate(version=2),
        )
