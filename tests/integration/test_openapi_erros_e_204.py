from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient

from tarefa_certa_api.core.exceptions import PROBLEM_MEDIA_TYPE

Register = Callable[..., Awaitable[dict[str, str]]]


async def _paths(client: AsyncClient) -> dict[str, Any]:
    resp = await client.get("/openapi.json")
    assert resp.status_code == 200
    paths: dict[str, Any] = resp.json()["paths"]
    return paths


def _assert_problem(op: dict[str, Any], code: str) -> None:
    content = op["responses"][code]["content"]
    assert set(content) == {PROBLEM_MEDIA_TYPE}
    assert "status" in content[PROBLEM_MEDIA_TYPE]["schema"]["properties"]


async def test_openapi_documenta_401_e_409_como_problem_json(
    client: AsyncClient,
) -> None:
    paths = await _paths(client)
    restore = paths["/api/v1/tasks/{task_id}/restore"]["post"]

    _assert_problem(paths["/api/v1/auth/register"]["post"], "409")
    _assert_problem(paths["/api/v1/tasks"]["post"], "401")
    _assert_problem(restore, "401")
    _assert_problem(restore, "409")
    _assert_problem(paths["/api/v1/tasks/{task_id}"]["patch"], "409")
    _assert_problem(paths["/api/v1/auth/me"]["get"], "401")
    trilha_restore = paths["/api/v1/trilhas/{trilha_id}/restore"]["post"]
    _assert_problem(paths["/api/v1/trilhas/analyze-image"]["post"], "401")
    _assert_problem(paths["/api/v1/trilhas"]["post"], "401")
    _assert_problem(paths["/api/v1/trilhas"]["post"], "409")
    _assert_problem(paths["/api/v1/trilhas"]["get"], "401")
    _assert_problem(paths["/api/v1/trilhas/{trilha_id}"]["get"], "401")
    _assert_problem(paths["/api/v1/trilhas/{trilha_id}"]["patch"], "401")
    _assert_problem(paths["/api/v1/trilhas/{trilha_id}"]["patch"], "409")
    _assert_problem(paths["/api/v1/trilhas/{trilha_id}"]["delete"], "401")
    _assert_problem(trilha_restore, "401")
    _assert_problem(trilha_restore, "409")


async def test_delete_task_204_sem_corpo_e_sem_content_type_json(
    client: AsyncClient, register_and_login: Register
) -> None:
    headers = await register_and_login()
    created = await client.post("/api/v1/tasks", json={"title": "T"}, headers=headers)
    assert created.status_code == 201
    task = created.json()

    resp = await client.delete(f"/api/v1/tasks/{task['id']}", headers=headers)

    assert resp.status_code == 204
    assert resp.content == b""
    assert "application/json" not in resp.headers.get("content-type", "")
    assert "x-request-id" in resp.headers
