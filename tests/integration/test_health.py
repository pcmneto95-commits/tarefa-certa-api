from collections.abc import AsyncGenerator

from httpx import AsyncClient

from tarefa_certa_api.core.database import get_db_session
from tarefa_certa_api.core.exceptions import PROBLEM_MEDIA_TYPE
from tarefa_certa_api.main import app


async def test_health_live_retorna_ok_e_headers_de_seguranca(
    client: AsyncClient,
) -> None:
    resp = await client.get("/health/live", headers={"X-Request-ID": "req-live-123"})

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "database": None}
    assert resp.headers["X-Request-ID"] == "req-live-123"
    assert "X-Process-Time" in resp.headers
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"


async def test_health_ready_retorna_ok_com_banco_ativo(
    client: AsyncClient,
) -> None:
    resp = await client.get("/health/ready")

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "database": "ok"}

    resp_v1 = await client.get("/api/v1/health/ready")
    assert resp_v1.status_code == 200
    assert resp_v1.json() == {"status": "ok", "database": "ok"}


async def test_health_ready_retorna_503_quando_banco_falha(
    client: AsyncClient,
) -> None:
    class BrokenSession:
        async def execute(self, *_args: object, **_kwargs: object) -> None:
            raise ConnectionError("Banco inacessível")

    async def broken_db() -> AsyncGenerator[BrokenSession, None]:
        yield BrokenSession()

    previous_override = app.dependency_overrides.get(get_db_session)
    app.dependency_overrides[get_db_session] = broken_db
    try:
        resp = await client.get("/health/ready")
    finally:
        if previous_override is not None:
            app.dependency_overrides[get_db_session] = previous_override

    assert resp.status_code == 503
    assert resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    body = resp.json()
    assert body["status"] == 503
    assert body["type"] == "urn:tarefa-certa:error:service-unavailable"
    assert body["request_id"] is not None
