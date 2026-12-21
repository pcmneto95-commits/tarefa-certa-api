"""Valida as migrações contra um PostgreSQL real.

Só roda se `TEST_DATABASE_URL` estiver definida (ex.:
postgresql+asyncpg://postgres:postgres@localhost:5432/tarefa_certa_test).
ATENÇÃO: o banco indicado é APAGADO e recriado pelo teste; use um banco descartável.
"""

import asyncio
import importlib
import os
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from tarefa_certa_api.core.database import Base

importlib.import_module("tarefa_certa_api.models")  # registra todos os modelos

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="TEST_DATABASE_URL não definida (precisa de Postgres)"
)

NEW_TABLES = {"refresh_tokens", "trilhas", "access_logs"}


def _config() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    assert TEST_DATABASE_URL is not None
    cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)
    return cfg


def _run(fn: Any) -> Any:
    async def _inner() -> Any:
        assert TEST_DATABASE_URL is not None
        engine = create_async_engine(TEST_DATABASE_URL)
        try:
            async with engine.connect() as conn:
                return await conn.run_sync(fn)
        finally:
            await engine.dispose()

    return asyncio.run(_inner())


def _reset_schema() -> None:
    async def _inner() -> None:
        assert TEST_DATABASE_URL is not None
        engine = create_async_engine(TEST_DATABASE_URL, isolation_level="AUTOCOMMIT")
        async with engine.connect() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        await engine.dispose()

    asyncio.run(_inner())


def _tables(conn: Connection) -> set[str]:
    return set(inspect(conn).get_table_names())


def _drift(conn: Connection) -> list[Any]:
    ctx = MigrationContext.configure(conn, opts={"compare_type": True})
    return list(compare_metadata(ctx, Base.metadata))


def _tasks_check_names(conn: Connection) -> set[str]:
    checks = inspect(conn).get_check_constraints("tasks")
    return {str(c["name"]) for c in checks if c["name"]}


@pytest.fixture(autouse=True)
def _clean_database() -> None:
    _reset_schema()


def test_upgrade_head_cria_tabelas_checks_e_nao_tem_drift() -> None:
    command.upgrade(_config(), "head")

    assert _run(_tables) >= NEW_TABLES
    assert {
        "ck_tasks_status",
        "ck_tasks_priority",
        "ck_tasks_version_positive",
    } <= _run(_tasks_check_names)
    assert _run(_drift) == []


def test_downgrade_remove_o_que_a_0002_criou_e_reaplica() -> None:
    cfg = _config()
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "-1")

    assert not (NEW_TABLES & _run(_tables))
    assert _run(_tasks_check_names) == set()

    command.upgrade(cfg, "head")
    assert _run(_tables) >= NEW_TABLES


def test_postgres_aplica_os_checks() -> None:
    command.upgrade(_config(), "head")

    def _insert_invalid(conn: Connection) -> None:
        conn.execute(
            text(
                "INSERT INTO users (id, name, email, hashed_password, is_active,"
                " created_at, updated_at) VALUES (gen_random_uuid(), 'u', 'a@b.c',"
                " 'x', true, now(), now())"
            )
        )
        conn.execute(
            text(
                "INSERT INTO tasks (id, owner_id, title, status, priority, version,"
                " created_at, updated_at) SELECT gen_random_uuid(), id, 't',"
                " 'invalido', 'media', 1, now(), now() FROM users"
            )
        )

    with pytest.raises(DBAPIError):
        _run(_insert_invalid)
