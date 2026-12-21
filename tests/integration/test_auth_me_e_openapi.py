from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from httpx import AsyncClient

from tarefa_certa_api.core.config import Settings

Register = Callable[..., Awaitable[dict[str, str]]]

PUBLIC_FIELDS = {"id", "name", "email", "is_active", "created_at", "updated_at"}


async def test_me_retorna_somente_o_perfil_publico(
    client: AsyncClient, register_and_login: Register
) -> None:
    headers = await register_and_login(name="Maria", email="maria@exemplo.com")

    resp = await client.get("/api/v1/auth/me", headers=headers)

    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == PUBLIC_FIELDS
    assert body["email"] == "maria@exemplo.com"
    assert body["name"] == "Maria"
    assert "password" not in resp.text
    assert "token" not in resp.text


async def test_me_retorna_o_usuario_do_token_e_nao_de_outro(
    client: AsyncClient, register_and_login: Register
) -> None:
    a = await register_and_login(email="a@exemplo.com")
    b = await register_and_login(email="b@exemplo.com")

    assert (await client.get("/api/v1/auth/me", headers=a)).json()["email"] == (
        "a@exemplo.com"
    )
    assert (await client.get("/api/v1/auth/me", headers=b)).json()["email"] == (
        "b@exemplo.com"
    )


async def test_me_exige_bearer_valido(
    client: AsyncClient, register_and_login: Register, test_settings: Settings
) -> None:
    headers = await register_and_login()
    user_id = (await client.get("/api/v1/auth/me", headers=headers)).json()["id"]
    now = datetime.now(UTC)

    def token(**overrides: Any) -> dict[str, str]:
        claims: dict[str, Any] = {
            "sub": user_id,
            "type": "access",
            "jti": "teste-jti",
            "iat": now,
            "exp": now + timedelta(minutes=5),
        }
        claims.update(overrides)
        encoded = jwt.encode(
            claims, test_settings.secret_key, algorithm=test_settings.algorithm
        )
        return {"Authorization": f"Bearer {encoded}"}

    cases = {
        "ausente": {},
        "lixo": {"Authorization": "Bearer nao-e-um-jwt"},
        "esquema_errado": {"Authorization": "Basic abc"},
        "expirado": token(exp=now - timedelta(minutes=1)),
        "assinatura_errada": {
            "Authorization": "Bearer "
            + jwt.encode(
                {
                    "sub": user_id,
                    "type": "access",
                    "jti": "x",
                    "iat": now,
                    "exp": now + timedelta(minutes=5),
                },
                "outra-chave-" * 4,
                "HS256",
            )
        },
    }
    for name, hdrs in cases.items():
        resp = await client.get("/api/v1/auth/me", headers=hdrs)
        assert resp.status_code == 401, name
        assert resp.headers["content-type"].startswith("application/problem+json")


async def test_me_rejeita_refresh_token(client: AsyncClient) -> None:
    await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Rita",
            "email": "rita@exemplo.com",
            "password": "SenhaForte123!",
        },
    )
    tokens = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "rita@exemplo.com", "password": "SenhaForte123!"},
        )
    ).json()

    resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['refresh_token']}"},
    )

    assert resp.status_code == 401


async def test_me_aparece_na_tag_autenticacao_e_descricao_da_api(
    client: AsyncClient,
) -> None:
    spec = (await client.get("/openapi.json")).json()

    assert spec["paths"]["/api/v1/auth/me"]["get"]["tags"] == ["Autenticação"]
    assert spec["info"]["description"] == (
        "API REST de Tarefas, Trilhas de Estudo com IA (Gemini com fallback) e "
        "Auditoria, com autenticação JWT (rotação de refresh token), "
        "idempotência, Optimistic Locking e soft delete com restauração."
    )
    task_restore = spec["paths"]["/api/v1/tasks/{task_id}/restore"]["post"]
    assert "versão" in task_restore["summary"]
    assert "requestBody" in task_restore
