from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from tarefa_certa_api.core.config import Settings, get_settings
from tarefa_certa_api.core.database import Base, get_db_session
from tarefa_certa_api.core.rate_limit import limiter
from tarefa_certa_api.main import app


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        app_name="TarefaCerta API Test",
        app_env="teste",
        debug=False,
        database_url="sqlite+aiosqlite:///:memory:",
        secret_key="test-secret-key-com-tamanho-seguro-32bytes",
        algorithm="HS256",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        idempotency_ttl_hours=24,
        cors_origins=["http://localhost:3000"],
        rate_limit_login="5/minute",
        gemini_api_key=None,
    )


@pytest.fixture
async def db_session_factory() -> AsyncGenerator[
    async_sessionmaker[AsyncSession], None
]:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    try:
        yield session_factory
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()


@pytest.fixture
async def db_session(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession, None]:
    async with db_session_factory() as session:
        yield session


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    limiter.reset()


@pytest.fixture
async def client(
    db_session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db_session() -> AsyncGenerator[AsyncSession, None]:
        async with db_session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    def override_get_settings() -> Settings:
        return test_settings

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_settings] = override_get_settings

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.fixture
def register_and_login(
    client: AsyncClient,
) -> Callable[[str, str, str], Awaitable[dict[str, str]]]:
    async def _helper(
        name: str = "Usuário Teste",
        email: str = "usuario@exemplo.com",
        password: str = "SenhaForte123!",
    ) -> dict[str, str]:
        reg_resp = await client.post(
            "/api/v1/auth/register",
            json={"name": name, "email": email, "password": password},
        )
        assert reg_resp.status_code == 201
        login_resp = await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
        )
        assert login_resp.status_code == 200
        tokens: dict[str, Any] = login_resp.json()
        return {"Authorization": f"Bearer {tokens['access_token']}"}

    return _helper
