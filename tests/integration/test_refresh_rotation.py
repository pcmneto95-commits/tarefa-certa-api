from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.models.access_log import AccessAction, AccessLog
from tarefa_certa_api.models.refresh_token import RefreshToken

EMAIL = "rot@exemplo.com"
PASSWORD = "SenhaForte123!"


async def _login(client: AsyncClient) -> dict[str, Any]:
    await client.post(
        "/api/v1/auth/register",
        json={"name": "Rot Teste", "email": EMAIL, "password": PASSWORD},
    )
    resp = await client.post(
        "/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}
    )
    assert resp.status_code == 200
    tokens: dict[str, Any] = resp.json()
    return tokens


async def _actions(session: AsyncSession) -> list[str]:
    result = await session.execute(select(AccessLog).order_by(AccessLog.created_at))
    return [entry.action.value for entry in result.scalars().all()]


async def test_login_persiste_jti_do_refresh_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _login(client)

    records = (await db_session.execute(select(RefreshToken))).scalars().all()
    assert len(records) == 1
    assert records[0].revoked_at is None
    assert records[0].expires_at > records[0].created_at


async def test_refresh_rotaciona_e_revoga_o_token_anterior(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    first = await _login(client)

    resp = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]}
    )
    assert resp.status_code == 200
    second = resp.json()
    assert second["refresh_token"] != first["refresh_token"]

    records = (await db_session.execute(select(RefreshToken))).scalars().all()
    assert len(records) == 2
    assert sum(1 for r in records if r.revoked_at is not None) == 1


async def test_reuso_de_refresh_revogado_derruba_todas_as_sessoes(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    first = await _login(client)
    rotated = (
        await client.post(
            "/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]}
        )
    ).json()

    replay = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]}
    )
    assert replay.status_code == 401

    # O token novo (legítimo) também foi revogado pela detecção de reuso.
    after = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": rotated["refresh_token"]}
    )
    assert after.status_code == 401

    active = await db_session.scalar(
        select(func.count())
        .select_from(RefreshToken)
        .where(RefreshToken.revoked_at.is_(None))
    )
    assert active == 0
    assert AccessAction.REFRESH_REUSE_DETECTED.value in await _actions(db_session)


async def test_refresh_com_token_sem_registro_e_recusado(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    tokens = await _login(client)
    await db_session.execute(RefreshToken.__table__.delete())  # type: ignore[attr-defined]
    await db_session.commit()

    resp = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert resp.status_code == 401


async def test_logout_revoga_refresh_e_e_idempotente(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    tokens = await _login(client)

    first = await client.post(
        "/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]}
    )
    second = await client.post(
        "/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]}
    )
    assert first.status_code == 204
    assert first.content == b""
    assert "application/json" not in first.headers.get("content-type", "")
    assert second.status_code == 204
    assert second.content == b""
    assert "application/json" not in second.headers.get("content-type", "")

    refresh = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert refresh.status_code == 401
    assert (await _actions(db_session)).count("logout") == 1


async def test_logout_rejeita_access_token_e_lixo(client: AsyncClient) -> None:
    tokens = await _login(client)

    with_access = await client.post(
        "/api/v1/auth/logout", json={"refresh_token": tokens["access_token"]}
    )
    garbage = await client.post(
        "/api/v1/auth/logout", json={"refresh_token": "nao-e-um-jwt"}
    )
    assert with_access.status_code == 401
    assert garbage.status_code == 401


async def test_login_refresh_logout_geram_access_logs_sem_dados_sensiveis(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    tokens = await _login(client)
    rotated = (
        await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": tokens["refresh_token"]},
            headers={"X-Request-ID": "req-abc.123"},
        )
    ).json()
    await client.post(
        "/api/v1/auth/logout", json={"refresh_token": rotated["refresh_token"]}
    )

    assert await _actions(db_session) == ["login", "refresh", "logout"]

    entries = (await db_session.execute(select(AccessLog))).scalars().all()
    assert "req-abc.123" in {e.request_id for e in entries}
    dump = " ".join(
        str(getattr(e, col.name))
        for e in entries
        for col in AccessLog.__table__.columns
    )
    for secret in (
        tokens["access_token"],
        tokens["refresh_token"],
        rotated["refresh_token"],
        PASSWORD,
        EMAIL,
    ):
        assert secret not in dump


async def test_request_id_invalido_e_substituido(client: AsyncClient) -> None:
    resp = await client.get("/health/live", headers={"X-Request-ID": "x" * 500})

    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"] != "x" * 500
    assert len(resp.headers["X-Request-ID"]) <= 64


async def test_refresh_tem_rate_limit(
    client: AsyncClient,
    register_and_login: Callable[..., Awaitable[dict[str, str]]],
) -> None:
    del register_and_login
    statuses = [
        (
            await client.post("/api/v1/auth/refresh", json={"refresh_token": "x.y.z"})
        ).status_code
        for _ in range(35)
    ]
    assert 429 in statuses
