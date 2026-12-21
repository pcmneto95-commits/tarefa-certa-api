from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.core.exceptions import PROBLEM_MEDIA_TYPE
from tarefa_certa_api.models.user import User


async def test_register_login_e_refresh_fluxo_completo(client: AsyncClient) -> None:
    reg_resp = await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Paulo César",
            "email": "paulo@exemplo.com",
            "password": "SenhaForte123!",
        },
    )
    assert reg_resp.status_code == 201
    user_data = reg_resp.json()
    assert user_data["email"] == "paulo@exemplo.com"
    assert user_data["is_active"] is True
    assert "hashed_password" not in user_data

    # E-mail duplicado -> 409 Conflict RFC 7807
    dup_resp = await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Outro Paulo",
            "email": "paulo@exemplo.com",
            "password": "OutraSenha123!",
        },
    )
    assert dup_resp.status_code == 409
    assert dup_resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)

    # Login válido
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "paulo@exemplo.com", "password": "SenhaForte123!"},
    )
    assert login_resp.status_code == 200
    tokens = login_resp.json()
    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] == 900
    assert tokens["access_token"]
    assert tokens["refresh_token"]

    # Refresh token válido
    refresh_resp = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert refresh_resp.status_code == 200
    new_tokens = refresh_resp.json()
    assert new_tokens["access_token"] != tokens["access_token"]

    # Access token usado no /refresh deve falhar com 401
    bad_refresh = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["access_token"]},
    )
    assert bad_refresh.status_code == 401
    assert bad_refresh.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)


async def test_login_credenciais_invalidas_e_usuario_inativo(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Maria",
            "email": "maria@exemplo.com",
            "password": "SenhaForte123!",
        },
    )

    wrong_pw = await client.post(
        "/api/v1/auth/login",
        json={"email": "maria@exemplo.com", "password": "Errada"},
    )
    assert wrong_pw.status_code == 401

    # Desativa usuário no banco
    result = await db_session.execute(
        select(User).where(User.email == "maria@exemplo.com")
    )
    user = result.scalar_one()
    user.is_active = False
    await db_session.commit()

    inactive_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "maria@exemplo.com", "password": "SenhaForte123!"},
    )
    assert inactive_resp.status_code == 403


async def test_login_rate_limiting_retorna_429_rfc7807(client: AsyncClient) -> None:
    await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Limite",
            "email": "limite@exemplo.com",
            "password": "SenhaForte123!",
        },
    )

    for _ in range(5):
        resp = await client.post(
            "/api/v1/auth/login",
            json={"email": "limite@exemplo.com", "password": "Errada"},
        )
        assert resp.status_code == 401

    blocked = await client.post(
        "/api/v1/auth/login",
        json={"email": "limite@exemplo.com", "password": "Errada"},
    )
    assert blocked.status_code == 429
    assert blocked.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    body = blocked.json()
    assert body["type"] == "urn:tarefa-certa:error:rate-limit"
    assert body["status"] == 429
    assert body["request_id"] is not None
