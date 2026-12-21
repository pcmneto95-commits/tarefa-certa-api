from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.core.exceptions import PROBLEM_MEDIA_TYPE
from tarefa_certa_api.models.idempotency import IdempotencyRecord


async def test_acesso_sem_autenticacao_retorna_401(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/tasks")
    assert resp.status_code == 401
    assert resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)


async def test_crud_completo_soft_delete_e_restore(
    client: AsyncClient,
    register_and_login: Callable[[str, str, str], Awaitable[dict[str, str]]],
) -> None:
    headers = await register_and_login("Alice", "alice@exemplo.com", "SenhaForte123!")

    # Create
    create_resp = await client.post(
        "/api/v1/tasks",
        headers=headers,
        json={
            "title": "Implementar API",
            "description": "Criar endpoints REST",
            "priority": "alta",
        },
    )
    assert create_resp.status_code == 201
    task = create_resp.json()
    task_id = task["id"]
    assert task["version"] == 1
    assert task["status"] == "pendente"
    assert task["priority"] == "alta"
    assert task["deleted_at"] is None

    # Get by ID
    get_resp = await client.get(f"/api/v1/tasks/{task_id}", headers=headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["title"] == "Implementar API"

    # Update com versão correta -> incrementa version
    patch_resp = await client.patch(
        f"/api/v1/tasks/{task_id}",
        headers=headers,
        json={
            "version": 1,
            "title": "Implementar API v1",
            "status": "em_andamento",
        },
    )
    assert patch_resp.status_code == 200
    updated = patch_resp.json()
    assert updated["version"] == 2
    assert updated["title"] == "Implementar API v1"
    assert updated["status"] == "em_andamento"

    # Patch status -> concluida (version 2 -> 3)
    status_resp = await client.patch(
        f"/api/v1/tasks/{task_id}/status",
        headers=headers,
        json={"version": 2, "status": "concluida"},
    )
    assert status_resp.status_code == 200
    assert status_resp.json()["version"] == 3
    assert status_resp.json()["status"] == "concluida"

    # Transição inválida: concluida -> pendente
    invalid_status = await client.patch(
        f"/api/v1/tasks/{task_id}/status",
        headers=headers,
        json={"version": 3, "status": "pendente"},
    )
    assert invalid_status.status_code == 422
    assert invalid_status.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)

    # Soft delete
    del_resp = await client.delete(f"/api/v1/tasks/{task_id}", headers=headers)
    assert del_resp.status_code == 204

    # Não aparece mais em GET /{id} nem na listagem
    get_deleted = await client.get(f"/api/v1/tasks/{task_id}", headers=headers)
    assert get_deleted.status_code == 404

    list_after_delete = await client.get("/api/v1/tasks", headers=headers)
    assert list_after_delete.status_code == 200
    assert list_after_delete.json()["total"] == 0

    # Restore
    restore_resp = await client.post(
        f"/api/v1/tasks/{task_id}/restore",
        headers=headers,
        json={"version": 4},  # 3 + o delete
    )
    assert restore_resp.status_code == 200
    restored = restore_resp.json()
    assert restored["deleted_at"] is None
    assert restored["version"] == 5

    # Restaurar tarefa já ativa -> 409 Conflict
    restore_again = await client.post(
        f"/api/v1/tasks/{task_id}/restore", headers=headers, json={"version": 5}
    )
    assert restore_again.status_code == 409


async def test_optimistic_locking_retorna_409_em_conflito_de_versao(
    client: AsyncClient,
    register_and_login: Callable[[str, str, str], Awaitable[dict[str, str]]],
) -> None:
    headers = await register_and_login("Bruno", "bruno@exemplo.com", "SenhaForte123!")
    created = (
        await client.post(
            "/api/v1/tasks",
            headers=headers,
            json={"title": "Tarefa Concorrente"},
        )
    ).json()
    task_id = created["id"]

    # Requisição 1 atualiza version 1 -> 2
    ok_resp = await client.patch(
        f"/api/v1/tasks/{task_id}",
        headers=headers,
        json={"version": 1, "title": "Atualizada primeiro"},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["version"] == 2

    # Requisição 2 tenta atualizar com versão obsoleta 1 -> 409 Conflict
    conflict_resp = await client.patch(
        f"/api/v1/tasks/{task_id}",
        headers=headers,
        json={"version": 1, "title": "Atualizada tarde"},
    )
    assert conflict_resp.status_code == 409
    assert conflict_resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    body = conflict_resp.json()
    assert body["type"] == "urn:tarefa-certa:error:optimistic-lock"
    assert body["request_id"] is not None


async def test_isolamento_entre_usuarios(
    client: AsyncClient,
    register_and_login: Callable[[str, str, str], Awaitable[dict[str, str]]],
) -> None:
    headers_a = await register_and_login("User A", "a@exemplo.com", "SenhaForte123!")
    headers_b = await register_and_login("User B", "b@exemplo.com", "SenhaForte123!")

    task_a = (
        await client.post(
            "/api/v1/tasks",
            headers=headers_a,
            json={"title": "Segredo de A"},
        )
    ).json()
    task_a_id = task_a["id"]

    # Usuário B não vê na listagem nem acessa/edita/deleta/restaura
    list_b = await client.get("/api/v1/tasks", headers=headers_b)
    assert list_b.status_code == 200
    assert list_b.json()["total"] == 0

    assert (
        await client.get(f"/api/v1/tasks/{task_a_id}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/tasks/{task_a_id}",
            headers=headers_b,
            json={"version": 1, "title": "Invasão"},
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/tasks/{task_a_id}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/tasks/{task_a_id}/restore",
            headers=headers_b,
            json={"version": 1},
        )
    ).status_code == 404


async def test_paginacao_e_filtros(
    client: AsyncClient,
    register_and_login: Callable[[str, str, str], Awaitable[dict[str, str]]],
) -> None:
    headers = await register_and_login("Clara", "clara@exemplo.com", "SenhaForte123!")

    tasks_seed = [
        {
            "title": "Comprar café",
            "description": "Grãos especiais",
            "status": "pendente",
            "priority": "baixa",
        },
        {
            "title": "Revisar arquitetura",
            "description": "Documentar diagrama de banco",
            "status": "em_andamento",
            "priority": "alta",
        },
        {
            "title": "Configurar Docker",
            "description": "Multi-stage com uv",
            "status": "em_andamento",
            "priority": "alta",
        },
        {
            "title": "Escrever testes",
            "description": "Cobertura de idempotência",
            "status": "concluida",
            "priority": "media",
        },
    ]
    for item in tasks_seed:
        resp = await client.post("/api/v1/tasks", headers=headers, json=item)
        assert resp.status_code == 201

    # Paginação
    page1 = (await client.get("/api/v1/tasks?page=1&size=2", headers=headers)).json()
    assert page1["total"] == 4
    assert page1["pages"] == 2
    assert page1["page"] == 1
    assert page1["size"] == 2
    assert len(page1["items"]) == 2

    # Filtro por status + priority
    filtered = (
        await client.get(
            "/api/v1/tasks?status=em_andamento&priority=alta", headers=headers
        )
    ).json()
    assert filtered["total"] == 2
    assert {item["title"] for item in filtered["items"]} == {
        "Revisar arquitetura",
        "Configurar Docker",
    }

    # Busca textual no title ou description
    searched = (
        await client.get("/api/v1/tasks?search=diagrama", headers=headers)
    ).json()
    assert searched["total"] == 1
    assert searched["items"][0]["title"] == "Revisar arquitetura"


async def test_idempotencia_sucesso_replay_conflito_e_ttl_expirado(
    client: AsyncClient,
    db_session: AsyncSession,
    register_and_login: Callable[[str, str, str], Awaitable[dict[str, str]]],
) -> None:
    headers_a = await register_and_login(
        "Idem A", "idema@exemplo.com", "SenhaForte123!"
    )
    headers_b = await register_and_login(
        "Idem B", "idemb@exemplo.com", "SenhaForte123!"
    )

    payload = {
        "title": "Processar pagamento",
        "description": "Pedido #1001",
        "priority": "alta",
    }
    idem_headers = {**headers_a, "Idempotency-Key": "order-1001"}

    # 1. Primeira requisição cria a tarefa normalmente
    first = await client.post("/api/v1/tasks", headers=idem_headers, json=payload)
    assert first.status_code == 201
    assert "X-Idempotent-Replayed" not in first.headers
    first_task = first.json()

    # 2. Replay com mesma chave e mesmo payload -> retorna resposta armazenada + header
    replay = await client.post("/api/v1/tasks", headers=idem_headers, json=payload)
    assert replay.status_code == 201
    assert replay.headers.get("X-Idempotent-Replayed") == "true"
    assert replay.json()["id"] == first_task["id"]

    # Garante que não criou duplicata
    listed = (await client.get("/api/v1/tasks", headers=headers_a)).json()
    assert listed["total"] == 1

    # 3. Mesma chave com payload diferente -> 422 RFC 7807
    conflict = await client.post(
        "/api/v1/tasks",
        headers=idem_headers,
        json={**payload, "title": "Payload alterado"},
    )
    assert conflict.status_code == 422
    assert conflict.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert conflict.json()["type"] == "urn:tarefa-certa:error:idempotency-conflict"

    # Ainda existe apenas 1 tarefa
    listed_after_conflict = (
        await client.get("/api/v1/tasks", headers=headers_a)
    ).json()
    assert listed_after_conflict["total"] == 1

    # 4. Outro usuário usando a mesma Idempotency-Key não colide
    other_user = await client.post(
        "/api/v1/tasks",
        headers={**headers_b, "Idempotency-Key": "order-1001"},
        json=payload,
    )
    assert other_user.status_code == 201
    assert "X-Idempotent-Replayed" not in other_user.headers
    assert other_user.json()["id"] != first_task["id"]

    # 5. Chave expirada (expires_at <= now) permite nova criação
    stmt = select(IdempotencyRecord).where(
        IdempotencyRecord.key == "order-1001",
    )
    records = list((await db_session.execute(stmt)).scalars().all())
    for rec in records:
        rec.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.commit()

    after_ttl = await client.post("/api/v1/tasks", headers=idem_headers, json=payload)
    assert after_ttl.status_code == 201
    assert "X-Idempotent-Replayed" not in after_ttl.headers
    assert after_ttl.json()["id"] != first_task["id"]

    listed_final = (await client.get("/api/v1/tasks", headers=headers_a)).json()
    assert listed_final["total"] == 2

    # 6. Cabeçalho Idempotency-Key em branco -> 400
    blank_key = await client.post(
        "/api/v1/tasks",
        headers={**headers_a, "Idempotency-Key": "   "},
        json=payload,
    )
    assert blank_key.status_code == 400


async def test_restore_exige_version_e_retorna_409_em_conflito(
    client: AsyncClient,
    register_and_login: Callable[[str, str, str], Awaitable[dict[str, str]]],
) -> None:
    headers = await register_and_login("Dora", "dora@exemplo.com", "SenhaForte123!")
    task = (
        await client.post("/api/v1/tasks", headers=headers, json={"title": "Lixeira"})
    ).json()
    url = f"/api/v1/tasks/{task['id']}/restore"
    await client.delete(f"/api/v1/tasks/{task['id']}", headers=headers)  # v1 -> v2

    sem_corpo = await client.post(url, headers=headers)
    versao_invalida = await client.post(url, headers=headers, json={"version": 0})
    versao_velha = await client.post(url, headers=headers, json={"version": 1})

    assert sem_corpo.status_code == 422
    assert versao_invalida.status_code == 422
    assert versao_velha.status_code == 409
    assert versao_velha.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert versao_velha.json()["type"] == "urn:tarefa-certa:error:optimistic-lock"
    # O conflito não restaura nada.
    assert (
        await client.get(f"/api/v1/tasks/{task['id']}", headers=headers)
    ).status_code == 404

    ok = await client.post(url, headers=headers, json={"version": 2})
    assert ok.status_code == 200
    assert ok.json()["version"] == 3
    assert ok.json()["deleted_at"] is None


async def test_listagem_include_deleted_e_isolamento_por_dono(
    client: AsyncClient,
    register_and_login: Callable[[str, str, str], Awaitable[dict[str, str]]],
) -> None:
    a = await register_and_login("Ana", "ana@exemplo.com", "SenhaForte123!")
    b = await register_and_login("Beto", "beto@exemplo.com", "SenhaForte123!")
    ativa = (
        await client.post("/api/v1/tasks", headers=a, json={"title": "Ativa"})
    ).json()
    apagada = (
        await client.post("/api/v1/tasks", headers=a, json={"title": "Apagada"})
    ).json()
    outra = (
        await client.post("/api/v1/tasks", headers=b, json={"title": "Do Beto"})
    ).json()
    await client.delete(f"/api/v1/tasks/{apagada['id']}", headers=a)
    await client.delete(f"/api/v1/tasks/{outra['id']}", headers=b)

    padrao = (await client.get("/api/v1/tasks", headers=a)).json()
    explicito_false = (
        await client.get("/api/v1/tasks?include_deleted=false", headers=a)
    ).json()
    com_lixeira = (
        await client.get("/api/v1/tasks?include_deleted=true", headers=a)
    ).json()
    lixeira_b = (
        await client.get("/api/v1/tasks?include_deleted=true", headers=b)
    ).json()

    assert [t["id"] for t in padrao["items"]] == [ativa["id"]]
    assert padrao == explicito_false
    assert {t["id"] for t in com_lixeira["items"]} == {ativa["id"], apagada["id"]}
    by_id = {t["id"]: t for t in com_lixeira["items"]}
    assert by_id[ativa["id"]]["deleted_at"] is None
    assert by_id[apagada["id"]]["deleted_at"] is not None
    # IDOR: mesmo com include_deleted=true, cada usuário só vê os seus.
    assert [t["id"] for t in lixeira_b["items"]] == [outra["id"]]
    assert outra["id"] not in by_id
    # GET por ID continua 404 para removidos.
    assert (
        await client.get(f"/api/v1/tasks/{apagada['id']}", headers=a)
    ).status_code == 404
