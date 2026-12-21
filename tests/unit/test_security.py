from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, cast
from uuid import uuid4

import jwt
import pytest

from tarefa_certa_api.core.config import Settings
from tarefa_certa_api.core.exceptions import UnauthorizedError
from tarefa_certa_api.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)


class _JwtEncoder(Protocol):
    def encode(
        self,
        payload: dict[str, Any],
        key: str,
        algorithm: str | None = ...,
    ) -> str: ...


def test_hash_e_verificacao_de_senha_argon2() -> None:
    raw = "SenhaSuperSegura!2026"
    hashed = hash_password(raw)

    assert hashed != raw
    assert hashed.startswith("$argon2")
    assert verify_password(raw, hashed) is True
    assert verify_password("SenhaErrada", hashed) is False


def test_create_e_decode_access_e_refresh_tokens(test_settings: Settings) -> None:
    user_id = uuid4()
    access = create_access_token(user_id, test_settings)
    refresh = create_refresh_token(user_id, test_settings)

    access_payload = decode_token(
        access, expected_type="access", settings=test_settings
    )
    refresh_payload = decode_token(
        refresh, expected_type="refresh", settings=test_settings
    )

    assert access_payload.sub == user_id
    assert access_payload.token_type == "access"
    assert refresh_payload.sub == user_id
    assert refresh_payload.token_type == "refresh"
    assert access_payload.jti != refresh_payload.jti


def test_decode_token_rejeita_tipo_trocado(test_settings: Settings) -> None:
    user_id = uuid4()
    access = create_access_token(user_id, test_settings)

    with pytest.raises(UnauthorizedError, match="Tipo de token inválido"):
        decode_token(access, expected_type="refresh", settings=test_settings)


def test_decode_token_rejeita_token_expirado(test_settings: Settings) -> None:
    now = datetime.now(UTC)
    expired_payload = {
        "sub": str(uuid4()),
        "type": "access",
        "jti": str(uuid4()),
        "iat": int((now - timedelta(minutes=30)).timestamp()),
        "exp": int((now - timedelta(minutes=10)).timestamp()),
    }
    token = cast(_JwtEncoder, jwt).encode(
        expired_payload, test_settings.secret_key, algorithm=test_settings.algorithm
    )

    with pytest.raises(UnauthorizedError, match="expirado"):
        decode_token(token, expected_type="access", settings=test_settings)


def test_decode_token_rejeita_assinatura_invalida(test_settings: Settings) -> None:
    token = create_access_token(uuid4(), test_settings)
    other_settings = test_settings.model_copy(
        update={"secret_key": "outra-chave-completamente-diferente-32b"}
    )

    with pytest.raises(UnauthorizedError, match="inválido"):
        decode_token(token, expected_type="access", settings=other_settings)
