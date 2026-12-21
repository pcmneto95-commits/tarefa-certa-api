from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol, cast
from uuid import UUID, uuid4

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from tarefa_certa_api.core.config import Settings
from tarefa_certa_api.core.exceptions import UnauthorizedError

TokenType = Literal["access", "refresh"]

_password_hasher = PasswordHash((Argon2Hasher(),))


class _JwtBackend(Protocol):
    def encode(
        self,
        payload: dict[str, Any],
        key: str,
        algorithm: str | None = ...,
    ) -> str: ...

    def decode(
        self,
        jwt: str,
        key: str,
        algorithms: Sequence[str] | None = ...,
        options: dict[str, Any] | None = ...,
    ) -> dict[str, Any]: ...


_jwt_backend = cast(_JwtBackend, jwt)


@dataclass(frozen=True)
class TokenPayload:
    sub: UUID
    token_type: TokenType
    jti: str
    iat: datetime
    exp: datetime


@dataclass(frozen=True)
class IssuedToken:
    token: str
    jti: str
    expires_at: datetime


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return _password_hasher.verify(plain_password, hashed_password)


def _create_token(
    *,
    subject: UUID | str,
    token_type: TokenType,
    expires_delta: timedelta,
    settings: Settings,
) -> IssuedToken:
    now = datetime.now(UTC)
    expire = now + expires_delta
    jti = str(uuid4())
    payload: dict[str, Any] = {
        "sub": str(subject),
        "type": token_type,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    token = _jwt_backend.encode(
        payload,
        settings.secret_key,
        algorithm=settings.algorithm,
    )
    return IssuedToken(token=token, jti=jti, expires_at=expire)


def create_access_token(subject: UUID | str, settings: Settings) -> str:
    return _create_token(
        subject=subject,
        token_type="access",  # noqa: S106
        expires_delta=timedelta(minutes=settings.access_token_expire_minutes),
        settings=settings,
    ).token


def issue_refresh_token(subject: UUID | str, settings: Settings) -> IssuedToken:
    """Emite um refresh token e devolve também `jti` e expiração para persistência."""
    return _create_token(
        subject=subject,
        token_type="refresh",  # noqa: S106
        expires_delta=timedelta(days=settings.refresh_token_expire_days),
        settings=settings,
    )


def create_refresh_token(subject: UUID | str, settings: Settings) -> str:
    return issue_refresh_token(subject, settings).token


def decode_token(
    token: str,
    expected_type: TokenType,
    settings: Settings,
) -> TokenPayload:
    try:
        raw_payload = _jwt_backend.decode(
            token,
            settings.secret_key,
            algorithms=[settings.algorithm],
            options={"require": ["sub", "type", "jti", "iat", "exp"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Token expirado.") from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError("Token inválido.") from exc

    token_type = raw_payload.get("type")
    if token_type != expected_type:
        raise UnauthorizedError("Tipo de token inválido para esta operação.")

    try:
        sub_uuid = UUID(str(raw_payload["sub"]))
        jti = str(raw_payload["jti"])
        iat = datetime.fromtimestamp(int(raw_payload["iat"]), tz=UTC)
        exp = datetime.fromtimestamp(int(raw_payload["exp"]), tz=UTC)
    except (KeyError, TypeError, ValueError) as exc:
        raise UnauthorizedError("Estrutura do token inválida.") from exc

    return TokenPayload(
        sub=sub_uuid,
        token_type=expected_type,
        jti=jti,
        iat=iat,
        exp=exp,
    )
