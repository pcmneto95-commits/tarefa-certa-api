import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tarefa_certa_api.api.v1.dependencies import get_ai_service
from tarefa_certa_api.core.config import Settings
from tarefa_certa_api.main import app
from tarefa_certa_api.models.trilha import Trilha
from tarefa_certa_api.services.ai_service import AiService
from tests.unit.test_ai_service import GIF, JPEG, PNG, FakeTransport

Register = Callable[..., Awaitable[dict[str, str]]]

GEMINI_JSON = (
    '{"focus_items":["Redes","Linux"],"skip_items":["Historia"],'
    '"relevance_score":82,"summary":"ok","extracted_text":"Ementa lida da imagem"}'
)


@pytest.fixture
def gemini(client: AsyncClient, test_settings: Settings) -> FakeTransport:
    """Gemini falso (sem rede). Depende de `client`, que limpa os overrides."""
    transport = FakeTransport(response=GEMINI_JSON)
    app.dependency_overrides[get_ai_service] = lambda: AiService(
        settings=test_settings, transport=transport
    )
    return transport


async def _two_users(register: Register) -> tuple[dict[str, str], dict[str, str]]:
    a = await register(email="a@exemplo.com")
    b = await register(email="b@exemplo.com")
    return a, b


def _payload(**over: Any) -> dict[str, Any]:
    return {
        "title": "Trilha SOC",
        "objective": "Ser analista de SOC",
        "syllabus": "Redes\nLinux",
    } | over


async def test_criar_sem_focus_skip_aciona_gemini(
    client: AsyncClient, register_and_login: Register, gemini: FakeTransport
) -> None:
    headers = await register_and_login()

    resp = await client.post("/api/v1/trilhas", json=_payload(), headers=headers)

    assert resp.status_code == 201
    body = resp.json()
    assert body["ai_source"] == "gemini"
    assert body["focus_items"] == ["Redes", "Linux"]
    assert body["relevance_score"] == 82
    assert body["version"] == 1
    assert len(gemini.calls) == 1


async def test_criar_sem_chave_usa_fallback_local_sem_erro(
    client: AsyncClient, register_and_login: Register
) -> None:
    headers = await register_and_login()

    resp = await client.post(
        "/api/v1/trilhas",
        json=_payload(syllabus="Redes TCP/IP\nLinux básico\nCulinária"),
        headers=headers,
    )

    assert resp.status_code == 201
    assert resp.json()["ai_source"] == "fallback"
    assert 0 <= resp.json()["relevance_score"] <= 100


async def test_criar_com_itens_informados_e_manual_e_nao_chama_ia(
    client: AsyncClient, register_and_login: Register, gemini: FakeTransport
) -> None:
    headers = await register_and_login()

    resp = await client.post(
        "/api/v1/trilhas",
        json=_payload(focus_items=["Meu foco"], skip_items=[], relevance_score=77),
        headers=headers,
    )

    assert resp.status_code == 201
    assert resp.json()["ai_source"] == "manual"
    assert resp.json()["relevance_score"] == 77
    assert gemini.calls == []


async def test_validacao_do_payload(
    client: AsyncClient, register_and_login: Register
) -> None:
    headers = await register_and_login()

    for bad in (
        _payload(relevance_score=101),
        _payload(relevance_score=-1),
        _payload(title=""),
        _payload(focus_items=[""]),
        {"title": "x"},
    ):
        resp = await client.post("/api/v1/trilhas", json=bad, headers=headers)
        assert resp.status_code == 422


async def test_idempotencia_replay_nao_chama_ia_nem_duplica(
    client: AsyncClient,
    register_and_login: Register,
    gemini: FakeTransport,
    db_session: AsyncSession,
) -> None:
    headers = {**await register_and_login(), "Idempotency-Key": "trilha-1"}

    first = await client.post("/api/v1/trilhas", json=_payload(), headers=headers)
    replay = await client.post("/api/v1/trilhas", json=_payload(), headers=headers)
    conflict = await client.post(
        "/api/v1/trilhas", json=_payload(title="Outro título"), headers=headers
    )

    assert first.status_code == 201
    assert "X-Idempotent-Replayed" not in first.headers
    assert replay.status_code == 201
    assert replay.headers["X-Idempotent-Replayed"] == "true"
    assert replay.json() == first.json()
    assert conflict.status_code == 422
    assert len(gemini.calls) == 1
    total = await db_session.scalar(select(func.count()).select_from(Trilha))
    assert total == 1


async def test_isolamento_por_owner_id(
    client: AsyncClient, register_and_login: Register
) -> None:
    a, b = await _two_users(register_and_login)
    created = await client.post("/api/v1/trilhas", json=_payload(), headers=a)
    trilha_id = created.json()["id"]

    assert (
        await client.get(f"/api/v1/trilhas/{trilha_id}", headers=b)
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/trilhas/{trilha_id}", json={"version": 1, "title": "x"}, headers=b
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/trilhas/{trilha_id}", headers=b)
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/trilhas/{trilha_id}/restore", json={"version": 1}, headers=b
        )
    ).status_code == 404
    assert (await client.get("/api/v1/trilhas", headers=b)).json()["total"] == 0
    # O dono segue intacto.
    assert (
        await client.get(f"/api/v1/trilhas/{trilha_id}", headers=a)
    ).status_code == 200


async def test_listagem_paginada_e_sem_autenticacao(
    client: AsyncClient, register_and_login: Register
) -> None:
    headers = await register_and_login()
    for i in range(3):
        await client.post(
            "/api/v1/trilhas", json=_payload(title=f"T{i}"), headers=headers
        )

    page = await client.get("/api/v1/trilhas?page=1&size=2", headers=headers)

    assert page.json()["total"] == 3
    assert page.json()["pages"] == 2
    assert len(page.json()["items"]) == 2
    assert (await client.get("/api/v1/trilhas")).status_code == 401


async def test_optimistic_locking_e_ai_source_vira_manual_ao_editar_conteudo(
    client: AsyncClient, register_and_login: Register, gemini: FakeTransport
) -> None:
    del gemini
    headers = await register_and_login()
    created = (
        await client.post("/api/v1/trilhas", json=_payload(), headers=headers)
    ).json()
    url = f"/api/v1/trilhas/{created['id']}"

    title_only = await client.patch(
        url, json={"version": 1, "title": "Novo"}, headers=headers
    )
    assert title_only.status_code == 200
    assert title_only.json()["version"] == 2
    assert title_only.json()["ai_source"] == "gemini"

    edited = await client.patch(
        url, json={"version": 2, "focus_items": ["Só isto"]}, headers=headers
    )
    assert edited.status_code == 200
    assert edited.json()["ai_source"] == "manual"

    stale = await client.patch(
        url, json={"version": 1, "title": "Velho"}, headers=headers
    )
    assert stale.status_code == 409
    assert (
        await client.patch(url, json={"version": 3}, headers=headers)
    ).status_code == 400
    null_title = await client.patch(
        url, json={"version": 3, "title": None}, headers=headers
    )
    assert null_title.status_code == 400


async def test_soft_delete_e_restore_com_version(
    client: AsyncClient, register_and_login: Register
) -> None:
    headers = await register_and_login()
    created = (
        await client.post("/api/v1/trilhas", json=_payload(), headers=headers)
    ).json()
    url = f"/api/v1/trilhas/{created['id']}"

    delete_resp = await client.delete(url, headers=headers)
    assert delete_resp.status_code == 204
    assert delete_resp.content == b""
    assert "application/json" not in delete_resp.headers.get("content-type", "")
    assert (await client.get(url, headers=headers)).status_code == 404
    assert (await client.get("/api/v1/trilhas", headers=headers)).json()["total"] == 0
    assert (await client.delete(url, headers=headers)).status_code == 404

    wrong = await client.post(f"{url}/restore", json={"version": 1}, headers=headers)
    assert wrong.status_code == 409

    restored = await client.post(f"{url}/restore", json={"version": 2}, headers=headers)
    assert restored.status_code == 200
    assert restored.json()["deleted_at"] is None
    assert restored.json()["version"] == 3

    again = await client.post(f"{url}/restore", json={"version": 3}, headers=headers)
    assert again.status_code == 409


async def test_listagem_include_deleted_e_isolamento_por_dono(
    client: AsyncClient, register_and_login: Register
) -> None:
    a = await register_and_login(email="a@exemplo.com")
    b = await register_and_login(email="b@exemplo.com")
    ativa = (await client.post("/api/v1/trilhas", json=_payload(), headers=a)).json()
    apagada = (await client.post("/api/v1/trilhas", json=_payload(), headers=a)).json()
    do_b = (await client.post("/api/v1/trilhas", json=_payload(), headers=b)).json()
    await client.delete(f"/api/v1/trilhas/{apagada['id']}", headers=a)
    await client.delete(f"/api/v1/trilhas/{do_b['id']}", headers=b)

    padrao = (await client.get("/api/v1/trilhas", headers=a)).json()
    explicito_false = (
        await client.get("/api/v1/trilhas?include_deleted=false", headers=a)
    ).json()
    com_lixeira = (
        await client.get("/api/v1/trilhas?include_deleted=true", headers=a)
    ).json()
    lixeira_b = (
        await client.get("/api/v1/trilhas?include_deleted=true", headers=b)
    ).json()

    assert [t["id"] for t in padrao["items"]] == [ativa["id"]]
    assert padrao == explicito_false
    by_id = {t["id"]: t for t in com_lixeira["items"]}
    assert set(by_id) == {ativa["id"], apagada["id"]}
    assert by_id[ativa["id"]]["deleted_at"] is None
    assert by_id[apagada["id"]]["deleted_at"] is not None
    # IDOR: include_deleted=true nunca mostra trilhas de outro usuário.
    assert [t["id"] for t in lixeira_b["items"]] == [do_b["id"]]
    assert (
        await client.get(f"/api/v1/trilhas/{apagada['id']}", headers=a)
    ).status_code == 404


# ----------------------------------------------------------------- analyze-image


async def test_analyze_image_devolve_rascunho_sem_persistir(
    client: AsyncClient,
    register_and_login: Register,
    gemini: FakeTransport,
    db_session: AsyncSession,
) -> None:
    headers = await register_and_login()

    resp = await client.post(
        "/api/v1/trilhas/analyze-image",
        data={"objective": "Ser analista de SOC"},
        files={"image": ("print.png", PNG, "image/png")},
        headers=headers,
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["ai_source"] == "gemini"
    assert body["extracted_text"] == "Ementa lida da imagem"
    sent = gemini.calls[0]["image"]
    assert sent.mime_type == "image/png"
    assert sent.data == PNG
    assert await db_session.scalar(select(func.count()).select_from(Trilha)) == 0


async def test_analyze_image_usa_tipo_real_e_ignora_content_type_declarado(
    client: AsyncClient, register_and_login: Register, gemini: FakeTransport
) -> None:
    headers = await register_and_login()

    ok = await client.post(
        "/api/v1/trilhas/analyze-image",
        data={"objective": "x"},
        files={"image": ("falso.png", JPEG, "image/png")},
        headers=headers,
    )
    assert ok.status_code == 200
    assert gemini.calls[0]["image"].mime_type == "image/jpeg"

    for name, content in (
        ("a.png", GIF),
        ("b.png", b"isto e texto"),
        ("c.jpg", b"%PDF-1.7"),
    ):
        bad = await client.post(
            "/api/v1/trilhas/analyze-image",
            data={"objective": "x"},
            files={"image": (name, content, "image/png")},
            headers=headers,
        )
        assert bad.status_code == 415
        assert bad.headers["content-type"].startswith("application/problem+json")


async def test_analyze_image_rejeita_imagem_maior_que_o_limite(
    client: AsyncClient, register_and_login: Register, test_settings: Settings
) -> None:
    headers = await register_and_login()
    too_big = PNG + b"\x00" * test_settings.ai_max_image_bytes

    resp = await client.post(
        "/api/v1/trilhas/analyze-image",
        data={"objective": "x"},
        files={"image": ("big.png", too_big, "image/png")},
        headers=headers,
    )

    assert resp.status_code == 413


async def test_analyze_image_corta_corpo_enorme_antes_do_parser(
    client: AsyncClient, register_and_login: Register, test_settings: Settings
) -> None:
    headers = await register_and_login()
    chunk = b"x" * (1024 * 1024)
    chunks = (test_settings.ai_max_image_bytes // len(chunk)) + 3
    head = (
        b'--zz\r\nContent-Disposition: form-data; name="objective"\r\n\r\nx\r\n'
        b'--zz\r\nContent-Disposition: form-data; name="image"; filename="a.png"\r\n'
        b"Content-Type: image/png\r\n\r\n"
    )

    async def stream() -> AsyncIterator[bytes]:
        yield head
        for _ in range(chunks):
            yield chunk
        yield b"\r\n--zz--\r\n"

    declared = await client.post(
        "/api/v1/trilhas/analyze-image",
        content=b"x" * (test_settings.ai_max_image_bytes + 512 * 1024),
        headers={**headers, "Content-Type": "multipart/form-data; boundary=zz"},
    )
    streamed = await client.post(
        "/api/v1/trilhas/analyze-image",
        content=stream(),
        headers={**headers, "Content-Type": "multipart/form-data; boundary=zz"},
    )

    assert declared.status_code == 413
    assert streamed.status_code == 413
    assert streamed.headers["content-type"].startswith("application/problem+json")


async def test_analyze_image_nao_grava_arquivo_temporario_em_disco(
    client: AsyncClient,
    register_and_login: Register,
    gemini: FakeTransport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del gemini
    headers = await register_and_login()

    def _no_disk(self: Any, *args: Any, **kwargs: Any) -> None:
        raise AssertionError("arquivo temporário em disco")

    monkeypatch.setattr(tempfile.SpooledTemporaryFile, "rollover", _no_disk)
    image = PNG + b"\x00" * (4 * 1024 * 1024)

    resp = await client.post(
        "/api/v1/trilhas/analyze-image",
        data={"objective": "x"},
        files={"image": ("grande.png", image, "image/png")},
        headers=headers,
    )

    assert resp.status_code == 200


async def test_analyze_image_exige_imagem_ou_texto_e_aceita_so_texto(
    client: AsyncClient, register_and_login: Register
) -> None:
    headers = await register_and_login()

    empty = await client.post(
        "/api/v1/trilhas/analyze-image", data={"objective": "Python"}, headers=headers
    )
    text_only = await client.post(
        "/api/v1/trilhas/analyze-image",
        data={"objective": "Python", "syllabus": "Variáveis\nFunções\nClasses"},
        headers=headers,
    )
    anonymous = await client.post(
        "/api/v1/trilhas/analyze-image", data={"objective": "Python"}
    )

    assert empty.status_code == 400
    assert text_only.status_code == 200
    assert text_only.json()["ai_source"] == "fallback"
    assert anonymous.status_code == 401


async def test_rate_limit_de_ia_e_por_usuario_e_compartilhado_entre_rotas(
    client: AsyncClient, register_and_login: Register
) -> None:
    a, b = await _two_users(register_and_login)
    form = {"objective": "Python", "syllabus": "Variáveis\nFunções\nClasses"}

    statuses = [
        (
            await client.post("/api/v1/trilhas/analyze-image", data=form, headers=a)
        ).status_code
        for _ in range(6)
    ]
    statuses += [
        (await client.post("/api/v1/trilhas", json=_payload(), headers=a)).status_code
        for _ in range(6)
    ]

    assert statuses[:10] == [200] * 6 + [201] * 4
    assert statuses[10:] == [429, 429]
    # Outro usuário não é afetado.
    other = await client.post("/api/v1/trilhas/analyze-image", data=form, headers=b)
    assert other.status_code == 200


async def test_openapi_deixa_imagem_opcional_e_mantem_o_schema_do_form(
    client: AsyncClient,
) -> None:
    spec = (await client.get("/openapi.json")).json()
    op = spec["paths"]["/api/v1/trilhas/analyze-image"]["post"]
    form = spec["components"]["schemas"][
        "Body_analyze_image_api_v1_trilhas_analyze_image_post"
    ]

    assert "opcional" in op["summary"]
    assert "opcional" in op["description"]
    assert "gemini" in op["description"]
    assert "fallback" in op["description"]
    assert "image" not in form.get("required", [])
    assert "objective" in form["required"]
