from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.models.access_log import AccessAction, AccessLog


class AccessLogRepository:
    """Append-only: só existe inserção, de propósito."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(
        self,
        *,
        owner_id: UUID,
        request_id: str,
        action: AccessAction,
    ) -> AccessLog:
        entry = AccessLog(owner_id=owner_id, request_id=request_id, action=action)
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def list_by_owner(
        self,
        owner_id: UUID,
        *,
        action: AccessAction | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[AccessLog], int]:
        filters = [AccessLog.owner_id == owner_id]
        if action is not None:
            filters.append(AccessLog.action == action)

        total_result = await self.session.execute(
            select(func.count()).select_from(AccessLog).where(*filters)
        )
        total = int(total_result.scalar_one())

        items_result = await self.session.execute(
            select(AccessLog)
            .where(*filters)
            .order_by(AccessLog.created_at.desc(), AccessLog.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        return list(items_result.scalars().all()), total
