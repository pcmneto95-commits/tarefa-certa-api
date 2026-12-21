import hashlib
import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.core.config import Settings
from tarefa_certa_api.core.exceptions import (
    BadRequestError,
    ConflictError,
    IdempotencyConflictError,
    InvalidStatusTransitionError,
    NotFoundError,
    OptimisticLockError,
)
from tarefa_certa_api.models.access_log import AccessAction
from tarefa_certa_api.models.task import TaskPriority, TaskStatus
from tarefa_certa_api.repositories.access_log_repository import AccessLogRepository
from tarefa_certa_api.repositories.idempotency_repository import (
    IdempotencyRepository,
)
from tarefa_certa_api.repositories.task_repository import TaskRepository
from tarefa_certa_api.schemas.common import PaginatedResponse
from tarefa_certa_api.schemas.task import (
    TaskCreate,
    TaskResponse,
    TaskStatusPatch,
    TaskUpdate,
)

ALLOWED_STATUS_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.PENDENTE: {TaskStatus.EM_ANDAMENTO, TaskStatus.CONCLUIDA},
    TaskStatus.EM_ANDAMENTO: {TaskStatus.PENDENTE, TaskStatus.CONCLUIDA},
    TaskStatus.CONCLUIDA: {TaskStatus.EM_ANDAMENTO},
}


@dataclass(frozen=True)
class TaskCreationResult:
    task: TaskResponse
    status_code: int
    replayed: bool = False


def compute_request_hash(payload: TaskCreate) -> str:
    canonical = json.dumps(
        payload.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class TaskService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.task_repo = TaskRepository(session)
        self.idempotency_repo = IdempotencyRepository(session)
        self.access_log_repo = AccessLogRepository(session)

    async def create_task(
        self,
        owner_id: UUID,
        payload: TaskCreate,
        *,
        request_id: str,
        idempotency_key: str | None = None,
    ) -> TaskCreationResult:
        if idempotency_key is None:
            task = await self.task_repo.create(
                owner_id=owner_id,
                title=payload.title.strip(),
                description=payload.description,
                status=payload.status,
                priority=payload.priority,
                due_date=payload.due_date,
            )
            await self._log_task_created(owner_id, request_id)
            await self.session.commit()
            return TaskCreationResult(
                task=TaskResponse.model_validate(task),
                status_code=status.HTTP_201_CREATED,
                replayed=False,
            )

        request_hash = compute_request_hash(payload)
        now = datetime.now(UTC)

        existing = await self.idempotency_repo.get_by_owner_and_key(
            owner_id, idempotency_key
        )
        if existing is not None:
            if existing.expires_at > now:
                if existing.request_hash == request_hash:
                    return TaskCreationResult(
                        task=TaskResponse.model_validate(existing.response_body),
                        status_code=existing.response_status,
                        replayed=True,
                    )
                raise IdempotencyConflictError(
                    "A chave de idempotência já foi utilizada com um payload diferente."
                )
            await self.idempotency_repo.delete(existing)

        task = await self.task_repo.create(
            owner_id=owner_id,
            title=payload.title.strip(),
            description=payload.description,
            status=payload.status,
            priority=payload.priority,
            due_date=payload.due_date,
        )
        task_response = TaskResponse.model_validate(task)
        await self._log_task_created(owner_id, request_id)
        expires_at = now + timedelta(hours=self.settings.idempotency_ttl_hours)

        await self.idempotency_repo.create(
            key=idempotency_key,
            owner_id=owner_id,
            request_hash=request_hash,
            response_status=status.HTTP_201_CREATED,
            response_body=task_response.model_dump(mode="json"),
            created_at=now,
            expires_at=expires_at,
        )

        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            concurrent = await self.idempotency_repo.get_by_owner_and_key(
                owner_id, idempotency_key
            )
            if concurrent is not None and concurrent.expires_at > datetime.now(UTC):
                if concurrent.request_hash == request_hash:
                    return TaskCreationResult(
                        task=TaskResponse.model_validate(concurrent.response_body),
                        status_code=concurrent.response_status,
                        replayed=True,
                    )
                raise IdempotencyConflictError(
                    "A chave de idempotência já foi utilizada com um payload diferente."
                ) from exc
            raise

        return TaskCreationResult(
            task=task_response,
            status_code=status.HTTP_201_CREATED,
            replayed=False,
        )

    async def _log_task_created(self, owner_id: UUID, request_id: str) -> None:
        await self.access_log_repo.add(
            owner_id=owner_id,
            request_id=request_id,
            action=AccessAction.TASK_CREATED,
        )

    async def list_tasks(
        self,
        owner_id: UUID,
        *,
        task_status: TaskStatus | None = None,
        priority: TaskPriority | None = None,
        search: str | None = None,
        include_deleted: bool = False,
        page: int = 1,
        size: int = 20,
    ) -> PaginatedResponse[TaskResponse]:
        items, total = await self.task_repo.list_by_owner(
            owner_id,
            status=task_status,
            priority=priority,
            search=search,
            include_deleted=include_deleted,
            page=page,
            size=size,
        )
        pages = math.ceil(total / size) if total > 0 else 0
        return PaginatedResponse[TaskResponse](
            items=[TaskResponse.model_validate(item) for item in items],
            total=total,
            page=page,
            size=size,
            pages=pages,
        )

    async def get_task(self, owner_id: UUID, task_id: UUID) -> TaskResponse:
        task = await self.task_repo.get_by_id(task_id, owner_id)
        if task is None:
            raise NotFoundError("Tarefa não encontrada.")
        return TaskResponse.model_validate(task)

    async def update_task(
        self,
        owner_id: UUID,
        task_id: UUID,
        payload: TaskUpdate,
    ) -> TaskResponse:
        existing = await self.task_repo.get_by_id(task_id, owner_id)
        if existing is None:
            raise NotFoundError("Tarefa não encontrada.")

        if existing.version != payload.version:
            raise OptimisticLockError(
                f"Conflito de versão: esperado {existing.version}, "
                f"recebido {payload.version}."
            )

        fields_to_update = payload.model_fields_set - {"version"}
        if not fields_to_update:
            raise BadRequestError("Nenhum campo informado para atualização.")

        values: dict[str, Any] = {}
        for field_name in fields_to_update:
            field_value = getattr(payload, field_name)
            if field_name in {"title", "status", "priority"} and field_value is None:
                raise BadRequestError(f"O campo '{field_name}' não pode ser nulo.")
            if field_name == "title" and isinstance(field_value, str):
                field_value = field_value.strip()
            if field_name == "status" and isinstance(field_value, TaskStatus):
                self._validate_status_transition(existing.status, field_value)
            values[field_name] = field_value

        updated = await self.task_repo.update_with_version(
            task_id=task_id,
            owner_id=owner_id,
            expected_version=payload.version,
            values=values,
        )
        if updated is None:
            raise OptimisticLockError(
                "A tarefa foi modificada concorrentemente por outra requisição."
            )

        await self.session.commit()
        return TaskResponse.model_validate(updated)

    async def patch_status(
        self,
        owner_id: UUID,
        task_id: UUID,
        payload: TaskStatusPatch,
    ) -> TaskResponse:
        existing = await self.task_repo.get_by_id(task_id, owner_id)
        if existing is None:
            raise NotFoundError("Tarefa não encontrada.")

        if existing.version != payload.version:
            raise OptimisticLockError(
                f"Conflito de versão: esperado {existing.version}, "
                f"recebido {payload.version}."
            )

        self._validate_status_transition(existing.status, payload.status)

        updated = await self.task_repo.update_with_version(
            task_id=task_id,
            owner_id=owner_id,
            expected_version=payload.version,
            values={"status": payload.status},
        )
        if updated is None:
            raise OptimisticLockError(
                "A tarefa foi modificada concorrentemente por outra requisição."
            )

        await self.session.commit()
        return TaskResponse.model_validate(updated)

    async def delete_task(self, owner_id: UUID, task_id: UUID) -> None:
        deleted = await self.task_repo.soft_delete(
            task_id=task_id,
            owner_id=owner_id,
            deleted_at=datetime.now(UTC),
        )
        if not deleted:
            raise NotFoundError("Tarefa não encontrada.")
        await self.session.commit()

    async def restore_task(
        self, owner_id: UUID, task_id: UUID, *, version: int
    ) -> TaskResponse:
        task = await self.task_repo.get_by_id(task_id, owner_id, include_deleted=True)
        if task is None:
            raise NotFoundError("Tarefa não encontrada.")
        if task.deleted_at is None:
            raise ConflictError("A tarefa já está ativa e não pode ser restaurada.")
        if task.version != version:
            raise OptimisticLockError(
                f"Conflito de versão: esperado {task.version}, recebido {version}."
            )

        restored = await self.task_repo.restore_with_version(
            task_id=task_id,
            owner_id=owner_id,
            expected_version=version,
            now=datetime.now(UTC),
        )
        if restored is None:
            raise OptimisticLockError(
                "A tarefa foi modificada concorrentemente por outra requisição."
            )
        await self.session.commit()
        return TaskResponse.model_validate(restored)

    @staticmethod
    def _validate_status_transition(
        current: TaskStatus,
        target: TaskStatus,
    ) -> None:
        if current == target:
            return
        allowed = ALLOWED_STATUS_TRANSITIONS.get(current, set())
        if target not in allowed:
            raise InvalidStatusTransitionError(
                f"Transição de status inválida: '{current.value}' -> '{target.value}'."
            )
