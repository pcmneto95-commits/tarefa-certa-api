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
    NotFoundError,
    OptimisticLockError,
)
from tarefa_certa_api.models.access_log import AccessAction
from tarefa_certa_api.models.trilha import AiSource
from tarefa_certa_api.repositories.access_log_repository import AccessLogRepository
from tarefa_certa_api.repositories.idempotency_repository import (
    IdempotencyRepository,
)
from tarefa_certa_api.repositories.trilha_repository import TrilhaRepository
from tarefa_certa_api.schemas.common import PaginatedResponse
from tarefa_certa_api.schemas.trilha import (
    TrilhaCreate,
    TrilhaResponse,
    TrilhaUpdate,
)
from tarefa_certa_api.services.ai_service import AiService

NEUTRAL_RELEVANCE = 50
_NON_NULLABLE_FIELDS = frozenset(
    {"title", "objective", "syllabus", "focus_items", "skip_items", "relevance_score"}
)
_CONTENT_FIELDS = frozenset({"focus_items", "skip_items", "relevance_score"})


@dataclass(frozen=True)
class TrilhaCreationResult:
    trilha: TrilhaResponse
    status_code: int
    replayed: bool = False


@dataclass(frozen=True)
class _ResolvedContent:
    focus_items: list[str]
    skip_items: list[str]
    relevance_score: int
    ai_source: AiSource


def compute_request_hash(payload: TrilhaCreate) -> str:
    """Hash do payload ORIGINAL (não da saída da IA), com namespace próprio."""
    canonical = json.dumps(
        {"resource": "trilha", "payload": payload.model_dump(mode="json")},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class TrilhaService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        ai_service: AiService,
    ) -> None:
        self.session = session
        self.settings = settings
        self.ai_service = ai_service
        self.trilha_repo = TrilhaRepository(session)
        self.idempotency_repo = IdempotencyRepository(session)
        self.access_log_repo = AccessLogRepository(session)

    async def create_trilha(
        self,
        owner_id: UUID,
        payload: TrilhaCreate,
        *,
        request_id: str,
        idempotency_key: str | None = None,
    ) -> TrilhaCreationResult:
        request_hash: str | None = None
        now = datetime.now(UTC)

        if idempotency_key is not None:
            request_hash = compute_request_hash(payload)
            existing = await self.idempotency_repo.get_by_owner_and_key(
                owner_id, idempotency_key
            )
            if existing is not None:
                if existing.expires_at > now:
                    if existing.request_hash == request_hash:
                        # Replay: devolve o que foi salvo SEM chamar a IA de novo.
                        return TrilhaCreationResult(
                            trilha=TrilhaResponse.model_validate(
                                existing.response_body
                            ),
                            status_code=existing.response_status,
                            replayed=True,
                        )
                    raise IdempotencyConflictError(
                        "A chave de idempotência já foi utilizada com um payload "
                        "diferente."
                    )
                await self.idempotency_repo.delete(existing)

        # A IA roda FORA da escrita: nenhuma linha é alterada enquanto aguardamos.
        content = await self._resolve_content(payload)

        trilha = await self.trilha_repo.create(
            owner_id=owner_id,
            title=payload.title.strip(),
            objective=payload.objective.strip(),
            syllabus=payload.syllabus,
            focus_items=content.focus_items,
            skip_items=content.skip_items,
            relevance_score=content.relevance_score,
            ai_source=content.ai_source,
        )
        response = TrilhaResponse.model_validate(trilha)
        await self.access_log_repo.add(
            owner_id=owner_id,
            request_id=request_id,
            action=AccessAction.TRILHA_CREATED,
        )

        if idempotency_key is not None and request_hash is not None:
            await self.idempotency_repo.create(
                key=idempotency_key,
                owner_id=owner_id,
                request_hash=request_hash,
                response_status=status.HTTP_201_CREATED,
                response_body=response.model_dump(mode="json"),
                created_at=now,
                expires_at=now + timedelta(hours=self.settings.idempotency_ttl_hours),
            )

        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            if idempotency_key is None or request_hash is None:
                raise
            concurrent = await self.idempotency_repo.get_by_owner_and_key(
                owner_id, idempotency_key
            )
            if concurrent is not None and concurrent.expires_at > datetime.now(UTC):
                if concurrent.request_hash == request_hash:
                    return TrilhaCreationResult(
                        trilha=TrilhaResponse.model_validate(concurrent.response_body),
                        status_code=concurrent.response_status,
                        replayed=True,
                    )
                raise IdempotencyConflictError(
                    "A chave de idempotência já foi utilizada com um payload diferente."
                ) from exc
            raise

        return TrilhaCreationResult(
            trilha=response, status_code=status.HTTP_201_CREATED, replayed=False
        )

    async def list_trilhas(
        self,
        owner_id: UUID,
        *,
        include_deleted: bool = False,
        page: int = 1,
        size: int = 20,
    ) -> PaginatedResponse[TrilhaResponse]:
        items, total = await self.trilha_repo.list_by_owner(
            owner_id, include_deleted=include_deleted, page=page, size=size
        )
        return PaginatedResponse[TrilhaResponse](
            items=[TrilhaResponse.model_validate(item) for item in items],
            total=total,
            page=page,
            size=size,
            pages=math.ceil(total / size) if total > 0 else 0,
        )

    async def get_trilha(self, owner_id: UUID, trilha_id: UUID) -> TrilhaResponse:
        trilha = await self.trilha_repo.get_by_id(trilha_id, owner_id)
        if trilha is None:
            raise NotFoundError("Trilha não encontrada.")
        return TrilhaResponse.model_validate(trilha)

    async def update_trilha(
        self,
        owner_id: UUID,
        trilha_id: UUID,
        payload: TrilhaUpdate,
    ) -> TrilhaResponse:
        existing = await self.trilha_repo.get_by_id(trilha_id, owner_id)
        if existing is None:
            raise NotFoundError("Trilha não encontrada.")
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
            value = getattr(payload, field_name)
            if field_name in _NON_NULLABLE_FIELDS and value is None:
                raise BadRequestError(f"O campo '{field_name}' não pode ser nulo.")
            if field_name in {"title", "objective"} and isinstance(value, str):
                value = value.strip()
            values[field_name] = value

        # Conteúdo editado à mão deixa de ser "da IA".
        if fields_to_update & _CONTENT_FIELDS:
            values["ai_source"] = AiSource.MANUAL

        updated = await self.trilha_repo.update_with_version(
            trilha_id=trilha_id,
            owner_id=owner_id,
            expected_version=payload.version,
            values=values,
        )
        if updated is None:
            raise OptimisticLockError(
                "A trilha foi modificada concorrentemente por outra requisição."
            )
        await self.session.commit()
        return TrilhaResponse.model_validate(updated)

    async def delete_trilha(self, owner_id: UUID, trilha_id: UUID) -> None:
        deleted = await self.trilha_repo.soft_delete(
            trilha_id=trilha_id,
            owner_id=owner_id,
            deleted_at=datetime.now(UTC),
        )
        if not deleted:
            raise NotFoundError("Trilha não encontrada.")
        await self.session.commit()

    async def restore_trilha(
        self, owner_id: UUID, trilha_id: UUID, *, version: int
    ) -> TrilhaResponse:
        trilha = await self.trilha_repo.get_by_id(
            trilha_id, owner_id, include_deleted=True
        )
        if trilha is None:
            raise NotFoundError("Trilha não encontrada.")
        if trilha.deleted_at is None:
            raise ConflictError("A trilha já está ativa e não pode ser restaurada.")
        if trilha.version != version:
            raise OptimisticLockError(
                f"Conflito de versão: esperado {trilha.version}, recebido {version}."
            )

        restored = await self.trilha_repo.restore_with_version(
            trilha_id=trilha_id,
            owner_id=owner_id,
            expected_version=version,
            now=datetime.now(UTC),
        )
        if restored is None:
            raise OptimisticLockError(
                "A trilha foi modificada concorrentemente por outra requisição."
            )
        await self.session.commit()
        return TrilhaResponse.model_validate(restored)

    async def _resolve_content(self, payload: TrilhaCreate) -> _ResolvedContent:
        if payload.focus_items is None and payload.skip_items is None:
            analysis = await self.ai_service.analyze(
                objective=payload.objective, syllabus=payload.syllabus
            )
            return _ResolvedContent(
                focus_items=analysis.focus_items,
                skip_items=analysis.skip_items,
                relevance_score=(
                    payload.relevance_score
                    if payload.relevance_score is not None
                    else analysis.relevance_score
                ),
                ai_source=AiSource(analysis.ai_source),
            )
        return _ResolvedContent(
            focus_items=payload.focus_items or [],
            skip_items=payload.skip_items or [],
            relevance_score=(
                payload.relevance_score
                if payload.relevance_score is not None
                else NEUTRAL_RELEVANCE
            ),
            ai_source=AiSource.MANUAL,
        )
