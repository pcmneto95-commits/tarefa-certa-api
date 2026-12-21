from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import CursorResult, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.models.refresh_token import RefreshToken


class RefreshTokenRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        owner_id: UUID,
        jti: str,
        expires_at: datetime,
        created_at: datetime,
    ) -> RefreshToken:
        record = RefreshToken(
            owner_id=owner_id,
            jti=jti,
            expires_at=expires_at,
            created_at=created_at,
        )
        self.session.add(record)
        await self.session.flush()
        return record

    async def get_by_jti(self, jti: str) -> RefreshToken | None:
        stmt = select(RefreshToken).where(RefreshToken.jti == jti)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def revoke_if_active(self, jti: str, *, now: datetime) -> bool:
        """Revoga atomicamente. Só um chamador concorrente consegue `True`."""
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.jti == jti, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        result = cast(CursorResult[Any], await self.session.execute(stmt))
        return result.rowcount == 1

    async def revoke_all_active_for_owner(
        self, owner_id: UUID, *, now: datetime
    ) -> int:
        stmt = (
            update(RefreshToken)
            .where(
                RefreshToken.owner_id == owner_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        result = cast(CursorResult[Any], await self.session.execute(stmt))
        return result.rowcount
