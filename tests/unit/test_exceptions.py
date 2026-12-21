from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from tarefa_certa_api.core.exceptions import (
    PROBLEM_MEDIA_TYPE,
    OptimisticLockError,
    register_exception_handlers,
)


async def test_rfc7807_para_erro_de_dominio_e_erro_nao_tratado() -> None:
    mini_app = FastAPI()
    register_exception_handlers(mini_app)

    @mini_app.get("/conflict")
    async def trigger_conflict() -> None:
        raise OptimisticLockError("Versão divergente.")

    @mini_app.get("/boom")
    async def trigger_boom() -> None:
        raise RuntimeError("falha interna sensível")

    transport = ASGITransport(app=mini_app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp_conflict = await client.get("/conflict")
        assert resp_conflict.status_code == 409
        assert resp_conflict.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
        body_conflict = resp_conflict.json()
        assert body_conflict["type"] == "urn:tarefa-certa:error:optimistic-lock"
        assert body_conflict["status"] == 409
        assert body_conflict["detail"] == "Versão divergente."
        assert body_conflict["instance"] == "/conflict"
        assert "request_id" in body_conflict

        resp_boom = await client.get("/boom")
        assert resp_boom.status_code == 500
        assert resp_boom.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
        body_boom = resp_boom.json()
        assert body_boom["status"] == 500
        assert "falha interna sensível" not in body_boom["detail"]
