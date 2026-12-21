from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

NOW = datetime.now(UTC).isoformat(sep=" ")


async def _user(session: AsyncSession) -> str:
    user_id = uuid4().hex
    await session.execute(
        text(
            "INSERT INTO users (id, name, email, hashed_password, is_active, "
            "created_at, updated_at) VALUES (:id, 'U', :email, 'x', 1, :now, :now)"
        ),
        {"id": user_id, "email": f"{user_id}@x.com", "now": NOW},
    )
    return user_id


async def _insert_task(session: AsyncSession, owner: str, **over: object) -> None:
    values: dict[str, object] = {
        "id": uuid4().hex,
        "owner": owner,
        "status": "pendente",
        "priority": "media",
        "version": 1,
        "now": NOW,
    } | over
    await session.execute(
        text(
            "INSERT INTO tasks (id, owner_id, title, status, priority, version, "
            "created_at, updated_at) VALUES (:id, :owner, 't', :status, :priority, "
            ":version, :now, :now)"
        ),
        values,
    )


@pytest.mark.parametrize(
    "override",
    [{"status": "inexistente"}, {"priority": "urgente"}, {"version": 0}],
)
async def test_tasks_rejeita_valores_invalidos_no_banco(
    db_session: AsyncSession, override: dict[str, object]
) -> None:
    owner = await _user(db_session)

    with pytest.raises(IntegrityError):
        await _insert_task(db_session, owner, **override)


async def test_tasks_aceita_valores_validos(db_session: AsyncSession) -> None:
    owner = await _user(db_session)
    await _insert_task(db_session, owner)


async def _insert_trilha(session: AsyncSession, owner: str, **over: object) -> None:
    values: dict[str, object] = {
        "id": uuid4().hex,
        "owner": owner,
        "score": 50,
        "src": "manual",
        "version": 1,
        "now": NOW,
    } | over
    await session.execute(
        text(
            "INSERT INTO trilhas (id, owner_id, title, objective, syllabus, "
            "focus_items, skip_items, relevance_score, ai_source, version, "
            "created_at, updated_at) VALUES (:id, :owner, 't', 'o', '', '[]', '[]', "
            ":score, :src, :version, :now, :now)"
        ),
        values,
    )


@pytest.mark.parametrize(
    "override",
    [{"score": -1}, {"score": 101}, {"src": "chatgpt"}, {"version": 0}],
)
async def test_trilhas_rejeita_valores_invalidos_no_banco(
    db_session: AsyncSession, override: dict[str, object]
) -> None:
    owner = await _user(db_session)

    with pytest.raises(IntegrityError):
        await _insert_trilha(db_session, owner, **override)


@pytest.mark.parametrize("score", [0, 100])
async def test_trilhas_aceita_limites_do_score(
    db_session: AsyncSession, score: int
) -> None:
    owner = await _user(db_session)
    await _insert_trilha(db_session, owner, score=score)


async def test_access_logs_rejeita_acao_desconhecida(
    db_session: AsyncSession,
) -> None:
    owner = await _user(db_session)

    with pytest.raises(IntegrityError):
        await db_session.execute(
            text(
                "INSERT INTO access_logs (id, owner_id, request_id, action, created_at)"
                " VALUES (:id, :owner, 'r', 'hack', :now)"
            ),
            {"id": uuid4().hex, "owner": owner, "now": NOW},
        )


async def test_refresh_tokens_exige_expiracao_posterior_e_jti_unico(
    db_session: AsyncSession,
) -> None:
    owner = await _user(db_session)
    created = datetime.now(UTC)

    async def insert(jti: str, expires: datetime) -> None:
        await db_session.execute(
            text(
                "INSERT INTO refresh_tokens (id, owner_id, jti, expires_at, created_at)"
                " VALUES (:id, :owner, :jti, :exp, :created)"
            ),
            {
                "id": uuid4().hex,
                "owner": owner,
                "jti": jti,
                "exp": expires.isoformat(sep=" "),
                "created": created.isoformat(sep=" "),
            },
        )

    with pytest.raises(IntegrityError):
        await insert("j-1", created - timedelta(seconds=1))
    await db_session.rollback()

    owner = await _user(db_session)
    await insert("j-2", created + timedelta(days=1))
    with pytest.raises(IntegrityError):
        await insert("j-2", created + timedelta(days=1))
