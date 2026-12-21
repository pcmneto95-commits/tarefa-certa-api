from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from tarefa_certa_api.models.trilha import AiSource

TopicText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
TopicList = Annotated[list[TopicText], Field(max_length=20)]


class TrilhaCreate(BaseModel):
    """Cria uma trilha.

    Sem `focus_items` e sem `skip_items`, a análise é feita pelo serviço de IA
    (Gemini ou fallback local) a partir de `objective` + `syllabus`. Com qualquer
    um deles, o conteúdo é tratado como informado/revisado pelo usuário
    (`ai_source = manual`).
    """

    title: str = Field(min_length=1, max_length=200)
    objective: str = Field(min_length=1, max_length=1000)
    syllabus: str = Field(default="", max_length=20000)
    focus_items: TopicList | None = None
    skip_items: TopicList | None = None
    relevance_score: int | None = Field(default=None, ge=0, le=100)


class TrilhaUpdate(BaseModel):
    version: int = Field(
        ge=1,
        description="Versão atual da trilha para controle de concorrência otimista.",
    )
    title: str | None = Field(default=None, min_length=1, max_length=200)
    objective: str | None = Field(default=None, min_length=1, max_length=1000)
    syllabus: str | None = Field(default=None, max_length=20000)
    focus_items: TopicList | None = None
    skip_items: TopicList | None = None
    relevance_score: int | None = Field(default=None, ge=0, le=100)


class TrilhaRestoreRequest(BaseModel):
    version: int = Field(
        ge=1,
        description="Versão atual (a da trilha removida) para controle otimista.",
    )


class TrilhaResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    owner_id: UUID
    title: str
    objective: str
    syllabus: str
    focus_items: list[str]
    skip_items: list[str]
    relevance_score: int
    ai_source: AiSource
    version: int
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime
