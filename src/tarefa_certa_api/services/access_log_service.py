import math
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.models.access_log import AccessAction
from tarefa_certa_api.repositories.access_log_repository import AccessLogRepository
from tarefa_certa_api.schemas.access_log import AccessLogResponse
from tarefa_certa_api.schemas.common import PaginatedResponse


class AccessLogService:
    def __init__(self, session: AsyncSession) -> None:
        self.repo = AccessLogRepository(session)

    async def list_logs(
        self,
        owner_id: UUID,
        *,
        action: AccessAction | None = None,
        page: int = 1,
        size: int = 20,
    ) -> PaginatedResponse[AccessLogResponse]:
        items, total = await self.repo.list_by_owner(
            owner_id, action=action, page=page, size=size
        )
        return PaginatedResponse[AccessLogResponse](
            items=[AccessLogResponse.model_validate(item) for item in items],
            total=total,
            page=page,
            size=size,
            pages=math.ceil(total / size) if total > 0 else 0,
        )
