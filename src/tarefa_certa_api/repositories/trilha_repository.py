from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.models.trilha import AiSource, Trilha


class TrilhaRepository:
    """Toda consulta é restrita ao `owner_id`; soft delete filtrado por padrão."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(
        self,
        trilha_id: UUID,
        owner_id: UUID,
        *,
        include_deleted: bool = False,
    ) -> Trilha | None:
        stmt = select(Trilha).where(Trilha.id == trilha_id, Trilha.owner_id == owner_id)
        if not include_deleted:
            stmt = stmt.where(Trilha.deleted_at.is_(None))
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_owner(
        self,
        owner_id: UUID,
        *,
        include_deleted: bool = False,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[Trilha], int]:
        # owner_id é sempre obrigatório, inclusive com include_deleted=True.
        filters = [Trilha.owner_id == owner_id]
        if not include_deleted:
            filters.append(Trilha.deleted_at.is_(None))
        total_result = await self.session.execute(
            select(func.count()).select_from(Trilha).where(*filters)
        )
        total = int(total_result.scalar_one())

        items_result = await self.session.execute(
            select(Trilha)
            .where(*filters)
            .order_by(Trilha.created_at.desc(), Trilha.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        return list(items_result.scalars().all()), total

    async def create(
        self,
        *,
        owner_id: UUID,
        title: str,
        objective: str,
        syllabus: str,
        focus_items: list[str],
        skip_items: list[str],
        relevance_score: int,
        ai_source: AiSource,
    ) -> Trilha:
        trilha = Trilha(
            owner_id=owner_id,
            title=title,
            objective=objective,
            syllabus=syllabus,
            focus_items=focus_items,
            skip_items=skip_items,
            relevance_score=relevance_score,
            ai_source=ai_source,
        )
        self.session.add(trilha)
        await self.session.flush()
        await self.session.refresh(trilha)
        return trilha

    async def update_with_version(
        self,
        *,
        trilha_id: UUID,
        owner_id: UUID,
        expected_version: int,
        values: dict[str, Any],
    ) -> Trilha | None:
        stmt = (
            update(Trilha)
            .where(
                Trilha.id == trilha_id,
                Trilha.owner_id == owner_id,
                Trilha.deleted_at.is_(None),
                Trilha.version == expected_version,
            )
            .values(
                **values,
                version=expected_version + 1,
                updated_at=datetime.now(UTC),
            )
        )
        result = cast(CursorResult[Any], await self.session.execute(stmt))
        if result.rowcount == 0:
            return None
        await self.session.flush()
        return await self._reload(trilha_id, owner_id)

    async def soft_delete(
        self, *, trilha_id: UUID, owner_id: UUID, deleted_at: datetime
    ) -> bool:
        stmt = (
            update(Trilha)
            .where(
                Trilha.id == trilha_id,
                Trilha.owner_id == owner_id,
                Trilha.deleted_at.is_(None),
            )
            .values(
                deleted_at=deleted_at,
                updated_at=deleted_at,
                version=Trilha.version + 1,
            )
        )
        result = cast(CursorResult[Any], await self.session.execute(stmt))
        await self.session.flush()
        return result.rowcount > 0

    async def restore_with_version(
        self,
        *,
        trilha_id: UUID,
        owner_id: UUID,
        expected_version: int,
        now: datetime,
    ) -> Trilha | None:
        stmt = (
            update(Trilha)
            .where(
                Trilha.id == trilha_id,
                Trilha.owner_id == owner_id,
                Trilha.deleted_at.is_not(None),
                Trilha.version == expected_version,
            )
            .values(deleted_at=None, updated_at=now, version=expected_version + 1)
        )
        result = cast(CursorResult[Any], await self.session.execute(stmt))
        if result.rowcount == 0:
            return None
        await self.session.flush()
        return await self._reload(trilha_id, owner_id)

    async def _reload(self, trilha_id: UUID, owner_id: UUID) -> Trilha | None:
        stmt = (
            select(Trilha)
            .where(Trilha.id == trilha_id, Trilha.owner_id == owner_id)
            .execution_options(populate_existing=True)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
