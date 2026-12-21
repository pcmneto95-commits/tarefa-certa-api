from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.core.config import Settings
from tarefa_certa_api.core.exceptions import (
    ConflictError,
    ForbiddenError,
    UnauthorizedError,
)
from tarefa_certa_api.core.security import (
    create_access_token,
    decode_token,
    hash_password,
    issue_refresh_token,
    verify_password,
)
from tarefa_certa_api.models.access_log import AccessAction
from tarefa_certa_api.models.user import User
from tarefa_certa_api.repositories.access_log_repository import AccessLogRepository
from tarefa_certa_api.repositories.refresh_token_repository import (
    RefreshTokenRepository,
)
from tarefa_certa_api.repositories.user_repository import UserRepository
from tarefa_certa_api.schemas.auth import (
    LogoutRequest,
    RefreshTokenRequest,
    TokenPair,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.user_repo = UserRepository(session)
        self.refresh_repo = RefreshTokenRepository(session)
        self.access_log_repo = AccessLogRepository(session)

    async def register(self, payload: UserRegisterRequest) -> UserResponse:
        existing = await self.user_repo.get_by_email(payload.email)
        if existing is not None:
            raise ConflictError("Já existe um usuário cadastrado com este e-mail.")

        hashed = hash_password(payload.password)
        user = await self.user_repo.create(
            name=payload.name,
            email=payload.email,
            hashed_password=hashed,
        )
        await self.session.commit()
        return UserResponse.model_validate(user)

    async def login(self, payload: UserLoginRequest, *, request_id: str) -> TokenPair:
        user = await self.user_repo.get_by_email(payload.email)
        if user is None or not verify_password(payload.password, user.hashed_password):
            raise UnauthorizedError("E-mail ou senha inválidos.")

        if not user.is_active:
            raise ForbiddenError("Conta de usuário desativada.")

        pair = await self._issue_token_pair(user.id)
        await self.access_log_repo.add(
            owner_id=user.id, request_id=request_id, action=AccessAction.LOGIN
        )
        await self.session.commit()
        return pair

    async def refresh(
        self, payload: RefreshTokenRequest, *, request_id: str
    ) -> TokenPair:
        token_data = decode_token(
            payload.refresh_token,
            expected_type="refresh",
            settings=self.settings,
        )
        record = await self.refresh_repo.get_by_jti(token_data.jti)
        # Sem registro: token anterior à rotação ou fabricado. Nunca aceito.
        if record is None or record.owner_id != token_data.sub:
            raise UnauthorizedError("Refresh token inválido ou revogado.")

        now = datetime.now(UTC)
        if record.revoked_at is not None:
            # Reuso de token já rotacionado: trata como possível roubo e encerra
            # todas as sessões. Precisa de commit antes do raise, senão o
            # rollback do get_db_session desfaz a revogação.
            await self.refresh_repo.revoke_all_active_for_owner(
                record.owner_id, now=now
            )
            await self.access_log_repo.add(
                owner_id=record.owner_id,
                request_id=request_id,
                action=AccessAction.REFRESH_REUSE_DETECTED,
            )
            await self.session.commit()
            raise UnauthorizedError("Refresh token inválido ou revogado.")

        user = await self.user_repo.get_by_id(record.owner_id)
        if user is None:
            raise UnauthorizedError("Usuário associado ao token não encontrado.")
        if not user.is_active:
            raise ForbiddenError("Conta de usuário desativada.")

        # Revogação atômica: de duas requisições concorrentes com o mesmo token,
        # só uma rotaciona; a outra recebe 401 (sem derrubar as demais sessões).
        if not await self.refresh_repo.revoke_if_active(token_data.jti, now=now):
            await self.session.rollback()
            raise UnauthorizedError("Refresh token inválido ou revogado.")

        pair = await self._issue_token_pair(user.id)
        await self.access_log_repo.add(
            owner_id=user.id, request_id=request_id, action=AccessAction.REFRESH
        )
        await self.session.commit()
        return pair

    async def logout(self, payload: LogoutRequest, *, request_id: str) -> None:
        """Revoga o refresh token informado. Idempotente.

        Token com assinatura inválida/expirado -> 401. Token válido porém
        desconhecido ou já revogado -> sucesso silencioso, sem novo registro.
        """
        token_data = decode_token(
            payload.refresh_token,
            expected_type="refresh",
            settings=self.settings,
        )
        record = await self.refresh_repo.get_by_jti(token_data.jti)
        if record is None or record.owner_id != token_data.sub:
            return

        revoked = await self.refresh_repo.revoke_if_active(
            token_data.jti, now=datetime.now(UTC)
        )
        if not revoked:
            return

        await self.access_log_repo.add(
            owner_id=record.owner_id,
            request_id=request_id,
            action=AccessAction.LOGOUT,
        )
        await self.session.commit()

    async def get_active_user(self, user_id: UUID) -> User:
        user = await self.user_repo.get_by_id(user_id)
        if user is None:
            raise UnauthorizedError("Usuário não encontrado.")
        if not user.is_active:
            raise ForbiddenError("Conta de usuário desativada.")
        return user

    async def _issue_token_pair(self, user_id: UUID) -> TokenPair:
        """Emite access + refresh e persiste o `jti` do refresh (sem commit)."""
        access_token = create_access_token(user_id, self.settings)
        refresh = issue_refresh_token(user_id, self.settings)
        await self.refresh_repo.create(
            owner_id=user_id,
            jti=refresh.jti,
            expires_at=refresh.expires_at,
            created_at=datetime.now(UTC),
        )
        return TokenPair(
            access_token=access_token,
            refresh_token=refresh.token,
            expires_in=self.settings.access_token_expire_minutes * 60,
        )
