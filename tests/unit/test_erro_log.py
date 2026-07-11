"""Testes do registro de erros da aplicação (log + alerta cc)."""

from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base
from app.models import ErroApp


@pytest_asyncio.fixture
async def erro_log_env(tmp_path, monkeypatch):
    """Aponta registrar_erro para um banco isolado e captura chamadas à cc."""
    import app.utils.erro_log as erro_log

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'erros.db'}", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(erro_log, "AsyncSessionLocal", factory)

    chamadas_cc: list[str] = []

    async def _fake_notificar(mensagem, projeto="usebusao", imagem_url=None):
        chamadas_cc.append(mensagem)

    # registrar_erro importa notificar_cc de app.utils.notificacoes em tempo de chamada.
    monkeypatch.setattr("app.utils.notificacoes.notificar_cc", _fake_notificar)

    try:
        yield erro_log, factory, chamadas_cc
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_registrar_erro_agrega_e_alerta_cc_uma_vez(erro_log_env):
    """Repetições agregam no painel; a cc é alertada só na 1ª ocorrência do grupo."""
    erro_log, factory, chamadas_cc = erro_log_env

    await erro_log.registrar_erro("turnstile", "API fora do ar", detalhes="timeout")
    await erro_log.registrar_erro("turnstile", "API fora do ar", detalhes="timeout 2")
    await erro_log.registrar_erro("turnstile", "API fora do ar")

    async with factory() as s:
        grupos = (await s.execute(select(func.count(ErroApp.id)))).scalar_one()
        erro = (await s.execute(select(ErroApp))).scalar_one()

    assert grupos == 1  # tudo agregado num grupo
    assert erro.ocorrencias == 3
    # cc alertada exatamente uma vez (só quando o grupo nasceu).
    assert len(chamadas_cc) == 1
    assert "turnstile" in chamadas_cc[0]


@pytest.mark.asyncio
async def test_registrar_erro_nao_alerta_cc_sobre_a_propria_cc(erro_log_env):
    """Erro de contexto 'notificar_cc' não dispara cc (evita loop com o gateway fora)."""
    erro_log, factory, chamadas_cc = erro_log_env

    await erro_log.registrar_erro("notificar_cc", "Gateway fora", detalhes="connect error")

    async with factory() as s:
        total = (await s.execute(select(func.count(ErroApp.id)))).scalar_one()
    assert total == 1
    assert chamadas_cc == []
