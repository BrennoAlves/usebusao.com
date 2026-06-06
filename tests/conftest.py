"""Pytest configuration and fixtures for UseBusao tests."""

import asyncio
import os
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Garante ambiente previsível para toda suíte.
os.environ.setdefault("SCHEDULER_ENABLED", "false")
os.environ.setdefault("IP_HASH_SALT", "tests-only-salt")

# Carrega fixtures de integração com app isolado.
pytest_plugins = ("tests.fixtures.app_client",)

from app.database import Base

# Use in-memory SQLite for tests
TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture(scope="session")
def event_loop():
    """Create an event loop for the test session."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(autouse=True)
def _clear_ttl_caches():
    """Limpa os caches TTL globais entre testes.

    Os caches (cache_1h/cache_5m) são globais no processo e persistem entre
    testes. Como cada teste usa um banco em memória próprio, um resultado
    cacheado por um teste contaminaria o seguinte. Em produção (banco único)
    o comportamento de cache compartilhado é o desejado.
    """
    from app.utils.cache import cache_1h, cache_5m

    cache_1h._cache.clear()
    cache_5m._cache.clear()
    yield
    cache_1h._cache.clear()
    cache_5m._cache.clear()


@pytest_asyncio.fixture
async def db_engine():
    """Create a test database engine."""
    engine = create_async_engine(
        TEST_DATABASE_URL,
        echo=False,
        future=True,
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine) -> AsyncGenerator[AsyncSession, None]:
    """Create a test database session."""
    async_session = async_sessionmaker(
        bind=db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autocommit=False,
        autoflush=False,
    )

    async with async_session() as session:
        yield session
        await session.rollback()
