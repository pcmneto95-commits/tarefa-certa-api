from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.models.idempotency import IdempotencyRecord


class IdempotencyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_owner_and_key(
        self,
        owner_id: UUID,
        key: str,
    ) -> IdempotencyRecord | None:
        stmt = select(IdempotencyRecord).where(
            IdempotencyRecord.owner_id == owner_id,
            IdempotencyRecord.key == key,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def create(
        self,
        *,
        key: str,
        owner_id: UUID,
        request_hash: str,
        response_status: int,
        response_body: dict[str, Any],
        created_at: datetime,
        expires_at: datetime,
    ) -> IdempotencyRecord:
        record = IdempotencyRecord(
            key=key,
            owner_id=owner_id,
            request_hash=request_hash,
            response_status=response_status,
            response_body=response_body,
            created_at=created_at,
            expires_at=expires_at,
        )
        self.session.add(record)
        await self.session.flush()
        return record

    async def delete(self, record: IdempotencyRecord) -> None:
        await self.session.delete(record)
        await self.session.flush()
