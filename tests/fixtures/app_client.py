"""Fixtures para cliente HTTP com app isolado de banco real."""

from __future__ import annotations

from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.main import app as _app
from app.routers import pages as pages_router
from app.routers.admin.dependencias import create_session


@pytest_asyncio.fixture
async def integration_engine(tmp_path) -> AsyncGenerator:
    """Engine SQLite por teste para integração (isolamento total)."""
    db_path = tmp_path / "integration_test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", echo=False, future=True)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    try:
        yield engine
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()


@pytest_asyncio.fixture
async def integration_session_factory(integration_engine):
    """Session factory para testes de integração."""
    return async_sessionmaker(
        bind=integration_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autocommit=False,
        autoflush=False,
    )


@pytest_asyncio.fixture
async def integration_db_session(integration_session_factory) -> AsyncGenerator[AsyncSession, None]:
    """Sessão direta de banco para semear/verificar dados nos testes."""
    async with integration_session_factory() as session:
        yield session
        await session.rollback()


@pytest_asyncio.fixture
async def test_app(integration_session_factory):
    """FastAPI app com dependency override de banco para testes."""

    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with integration_session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()

    _app.dependency_overrides[get_db] = _override_get_db
    pages_router._contact_attempts.clear()

    try:
        yield _app
    finally:
        _app.dependency_overrides.clear()
        pages_router._contact_attempts.clear()


@pytest_asyncio.fixture
async def app_client(test_app) -> AsyncGenerator[AsyncClient, None]:
    """Cliente HTTP assíncrono contra app de testes."""
    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
        yield client


@pytest.fixture
def admin_cookie() -> dict[str, str]:
    """Cookie de sessão admin válida para endpoints protegidos."""
    return {"admin_token": create_session()}
