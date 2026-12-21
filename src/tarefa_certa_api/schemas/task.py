from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from tarefa_certa_api.models.task import TaskPriority, TaskStatus


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    status: TaskStatus = TaskStatus.PENDENTE
    priority: TaskPriority = TaskPriority.MEDIA
    due_date: datetime | None = None


class TaskUpdate(BaseModel):
    version: int = Field(
        ge=1,
        description="Versão atual da tarefa para controle de concorrência otimista.",
    )
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    due_date: datetime | None = None


class TaskStatusPatch(BaseModel):
    version: int = Field(
        ge=1,
        description="Versão atual da tarefa para controle de concorrência otimista.",
    )
    status: TaskStatus


class TaskRestoreRequest(BaseModel):
    version: int = Field(
        ge=1,
        description="Versão atual (a da tarefa removida) para controle otimista.",
    )


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    owner_id: UUID
    title: str
    description: str | None
    status: TaskStatus
    priority: TaskPriority
    due_date: datetime | None
    version: int
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime
