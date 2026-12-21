from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient

Register = Callable[..., Awaitable[dict[str, str]]]


async def _logs(
    client: AsyncClient, headers: dict[str, str], query: str = ""
) -> dict[str, Any]:
    resp = await client.get(f"/api/v1/logs{query}", headers=headers)
    assert resp.status_code == 200
    body: dict[str, Any] = resp.json()
    return body


async def test_task_e_trilha_created_sao_registrados(
    client: AsyncClient, register_and_login: Register
) -> None:
    headers = await register_and_login()
    await client.post(
        "/api/v1/tasks",
        json={"title": "T"},
        headers={**headers, "X-Request-ID": "req-task-1"},
    )
    await client.post(
        "/api/v1/trilhas",
        json={"title": "Tr", "objective": "Python", "syllabus": "a\nb\nc"},
        headers={**headers, "X-Request-ID": "req-trilha-1"},
    )

    body = await _logs(client, headers)
    by_action = {item["action"]: item for item in body["items"]}

    assert by_action["task_created"]["request_id"] == "req-task-1"
    assert by_action["trilha_created"]["request_id"] == "req-trilha-1"
    assert "login" in by_action


async def test_replay_idempotente_nao_gera_novo_registro(
    client: AsyncClient, register_and_login: Register
) -> None:
    headers = await register_and_login()
    task = {**headers, "Idempotency-Key": "k-task"}
    trilha = {**headers, "Idempotency-Key": "k-trilha"}
    body_trilha = {"title": "Tr", "objective": "Python", "syllabus": "a\nb\nc"}

    for _ in range(2):
        await client.post("/api/v1/tasks", json={"title": "T"}, headers=task)
        await client.post("/api/v1/trilhas", json=body_trilha, headers=trilha)

    assert (await _logs(client, headers, "?action=task_created"))["total"] == 1
    assert (await _logs(client, headers, "?action=trilha_created"))["total"] == 1


async def test_logs_isolados_por_owner_ordenados_e_so_com_campos_permitidos(
    client: AsyncClient, register_and_login: Register
) -> None:
    a = await register_and_login(email="a@exemplo.com")
    b = await register_and_login(email="b@exemplo.com")
    await client.post("/api/v1/tasks", json={"title": "T"}, headers=a)

    logs_a = await _logs(client, a)
    logs_b = await _logs(client, b)

    assert logs_a["total"] == 2  # login + task_created
    assert logs_b["total"] == 1  # só o login de B
    assert [i["action"] for i in logs_a["items"]] == ["task_created", "login"]
    for item in logs_a["items"] + logs_b["items"]:
        assert set(item) == {"id", "action", "request_id", "created_at"}
    ids_a = {i["id"] for i in logs_a["items"]}
    assert ids_a.isdisjoint({i["id"] for i in logs_b["items"]})


async def test_logs_paginacao_filtro_e_validacao(
    client: AsyncClient, register_and_login: Register
) -> None:
    headers = await register_and_login()
    for i in range(3):
        await client.post("/api/v1/tasks", json={"title": f"T{i}"}, headers=headers)

    page = await _logs(client, headers, "?action=task_created&page=1&size=2")

    assert page["total"] == 3
    assert page["pages"] == 2
    assert len(page["items"]) == 2
    assert (
        await client.get("/api/v1/logs?action=hack", headers=headers)
    ).status_code == 422
    assert (
        await client.get("/api/v1/logs?size=1000", headers=headers)
    ).status_code == 422
    assert (await client.get("/api/v1/logs")).status_code == 401
