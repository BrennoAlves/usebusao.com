"""Testes unitários do ScraperService."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from app.models import Horario, LogExecucao, Rota
from app.models.rota import gerar_slug_rota
from app.services.scraper_service import ScraperService, _looks_raw
from tests.factories import make_empresa, make_horario, make_rota


def test_looks_raw_detecta_texto_bruto():
    assert _looks_raw("TELS.: 32 0000-0000")
    assert _looks_raw("SITE: usebusao.com")
    assert _looks_raw("Linha normal sem ruído") is False


@pytest.mark.asyncio
async def test_scrape_empresa_retorna_erro_quando_empresa_nao_existe(monkeypatch):
    service = ScraperService()

    class _FakeResult:
        def scalar_one_or_none(self):
            return None

    class _FakeSession:
        async def execute(self, _query):
            return _FakeResult()

    class _SessionCtx:
        async def __aenter__(self):
            return _FakeSession()

        async def __aexit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr("app.services.scraper_service.AsyncSessionLocal", lambda: _SessionCtx())
    result = await service.scrape_empresa(999999)
    assert result["success"] is False
    assert result["error"] == "Empresa not found"


@pytest.mark.asyncio
async def test_find_or_create_rota_cria_e_atualiza(db_session):
    empresa = await make_empresa(db_session, nome="Empresa SS", slug="empresa-ss")
    service = ScraperService()

    rota = await service._find_or_create_rota(
        db_session,
        empresa.id,
        {
            "numero": "410",
            "nome": "Linha Inicial",
            "origem": "Centro",
            "destino": "Bairro",
            "tipo": "urbano",
            "descricao": "Desc inicial",
        },
    )
    await db_session.commit()

    assert rota.id is not None
    assert rota.nome == "Linha Inicial"

    rota2 = await service._find_or_create_rota(
        db_session,
        empresa.id,
        {
            "numero": "410",
            "nome": "Linha Atualizada",
            "origem": "Centro Novo",
            "destino": "Bairro Novo",
            "tipo": "urbano",
            "descricao": "Desc nova",
        },
    )
    await db_session.commit()

    assert rota2.id == rota.id
    persisted = (await db_session.execute(select(Rota).where(Rota.id == rota.id))).scalar_one()
    assert persisted.nome == "Linha Atualizada"
    assert persisted.origem == "Centro Novo"


@pytest.mark.asyncio
async def test_find_or_create_rota_aplica_sufixo_empresa_em_colisao(db_session):
    empresa_a = await make_empresa(db_session, nome="Empresa A", slug="empresa-a")
    empresa_b = await make_empresa(db_session, nome="Empresa B", slug="empresa-b")
    service = ScraperService()

    rota_a = await service._find_or_create_rota(
        db_session,
        empresa_a.id,
        {
            "numero": "900",
            "nome": "Linha Comum",
            "origem": "Centro",
            "destino": "Bairro",
        },
    )
    rota_b = await service._find_or_create_rota(
        db_session,
        empresa_b.id,
        {
            "numero": "900",
            "nome": "Linha Comum",
            "origem": "Centro",
            "destino": "Bairro",
        },
    )
    await db_session.commit()

    base_slug = gerar_slug_rota("900", "Linha Comum")
    assert rota_a.slug == base_slug
    assert rota_b.slug == f"{base_slug}-empresa-b"


@pytest.mark.asyncio
async def test_log_execution_persiste_log(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Log", slug="empresa-log")
    service = ScraperService()
    start_time = datetime.utcnow() - timedelta(seconds=3)

    await service._log_execution(
        db_session,
        empresa_id=empresa.id,
        status="success",
        detalhes="Teste logging",
        start_time=start_time,
        rotas=2,
        horarios=4,
    )

    log = (
        await db_session.execute(select(LogExecucao).where(LogExecucao.empresa_id == empresa.id))
    ).scalar_one()
    assert log.status == "success"
    assert log.operacao == "scraping"
    assert log.rotas_atualizadas == 2
    assert log.horarios_atualizados == 4
    assert log.duracao_segundos is not None


class _FakeScraper:
    def __init__(self, payload: dict[str, Any]):
        self._payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def scrape_all(self):
        return self._payload

    def validate_rota(self, rota_data: dict[str, Any]) -> bool:
        return bool(rota_data.get("numero") and rota_data.get("nome"))

    def validate_horario(self, horario_data: dict[str, Any]) -> bool:
        return bool(horario_data.get("hora"))


@pytest.mark.asyncio
async def test_get_scraper_retorna_none_quando_slug_sem_scraper(monkeypatch, db_session):
    empresa = await make_empresa(db_session, nome="Empresa X", slug="sem-scraper")
    service = ScraperService()

    monkeypatch.setattr("app.services.scraper_service.get_scraper_for_empresa", lambda **_: None)
    scraper = await service._get_scraper(empresa)
    assert scraper is None


@pytest.mark.asyncio
async def test_scrape_empresa_sem_scraper_configurado(db_session, monkeypatch):
    empresa = await make_empresa(db_session, nome="Empresa Y", slug="empresa-y")
    service = ScraperService()

    async def _no_scraper(_empresa):
        return None

    monkeypatch.setattr(service, "_get_scraper", _no_scraper)

    result = await service._scrape_empresa(db_session, empresa)
    assert result["success"] is False
    assert result["error"] == "No scraper configured for this company"

    log = (
        await db_session.execute(select(LogExecucao).where(LogExecucao.empresa_id == empresa.id))
    ).scalar_one()
    assert log.status == "error"


@pytest.mark.asyncio
async def test_scrape_empresa_fluxo_feliz_com_hash_e_gemini(db_session, monkeypatch):
    empresa = await make_empresa(db_session, nome="Empresa Z", slug="empresa-z")
    service = ScraperService()
    payload = {
        "rotas": [
            {
                "numero": "500",
                "nome": "Centro/Vila",
                "origem": "Centro",
                "destino": "Vila",
                "observacoes": "TELS.: 32 9999-9999",
            }
        ],
        "horarios": {"500": [{"dia_semana": 0, "hora": "06:00"}]},
        "hashes": {"500": "hash-500"},
    }
    fake_scraper = _FakeScraper(payload)

    async def _fake_get_scraper(_empresa):
        return fake_scraper

    monkeypatch.setattr(service, "_get_scraper", _fake_get_scraper)

    class _FakeDiffService:
        def __init__(self, db):
            self.db = db

        async def compare_and_update_horarios(self, rota_id, horarios):
            return {"adicoes": 1, "remocoes": 0, "alteracoes": 0}

    class _FakeGeminiService:
        async def processar_observacoes(self, obs):
            return "Observações tratadas"

    monkeypatch.setattr("app.services.scraper_service.DiffService", _FakeDiffService)
    monkeypatch.setattr("app.services.scraper_service.GeminiService", _FakeGeminiService)

    result = await service._scrape_empresa(db_session, empresa)
    assert result["success"] is True
    assert result["rotas_updated"] >= 1
    assert result["horarios_updated"] == 1

    rota = (
        await db_session.execute(
            select(Rota).where(Rota.empresa_id == empresa.id, Rota.numero == "500")
        )
    ).scalar_one()
    assert rota.content_hash == "hash-500"
    assert rota.observacoes == "Observações tratadas"


@pytest.mark.asyncio
async def test_scrape_empresa_hash_igual_reprocessa_observacao(db_session, monkeypatch):
    empresa = await make_empresa(db_session, nome="Empresa Raw", slug="empresa-raw")
    rota = await make_rota(
        db_session,
        empresa_id=empresa.id,
        numero="600",
        nome="Raw/Raw",
        observacoes="SITE: exemplo.com",
    )
    rota.content_hash = "hash-600"
    await db_session.commit()

    service = ScraperService()
    payload = {
        "rotas": [{"numero": "600", "nome": "Raw/Raw", "observacoes": "SITE: exemplo.com"}],
        "horarios": {"600": []},
        "hashes": {"600": "hash-600"},
    }

    async def _fake_get_scraper(_empresa):
        return _FakeScraper(payload)

    monkeypatch.setattr(service, "_get_scraper", _fake_get_scraper)

    class _FakeGeminiService:
        async def processar_observacoes(self, obs):
            return "Obs limpa"

    monkeypatch.setattr("app.services.scraper_service.GeminiService", _FakeGeminiService)

    result = await service._scrape_empresa(db_session, empresa)
    assert result["success"] is True

    refreshed = (await db_session.execute(select(Rota).where(Rota.id == rota.id))).scalar_one()
    assert refreshed.observacoes == "Obs limpa"


@pytest.mark.asyncio
async def test_scrape_empresa_protecao_queda_suspeita_nao_substitui_horarios(
    db_session, monkeypatch
):
    empresa = await make_empresa(db_session, nome="Empresa Queda", slug="empresa-queda")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="700", nome="A/B")
    for hora in (6, 7, 8, 9):
        await make_horario(
            db_session, rota_id=rota.id, dia_semana=0, hora=datetime(2024, 1, 1, hora, 0).time()
        )

    service = ScraperService()
    payload = {
        "rotas": [{"numero": "700", "nome": "A/B"}],
        "horarios": {"700": [{"dia_semana": 0, "hora": "06:00"}]},
        "hashes": {"700": "hash-new"},
    }

    async def _fake_get_scraper(_empresa):
        return _FakeScraper(payload)

    monkeypatch.setattr(service, "_get_scraper", _fake_get_scraper)

    class _FakeDiffService:
        called = False

        def __init__(self, db):
            self.db = db

        async def compare_and_update_horarios(self, rota_id, horarios):
            _FakeDiffService.called = True
            return {"adicoes": 1, "remocoes": 0, "alteracoes": 0}

    monkeypatch.setattr("app.services.scraper_service.DiffService", _FakeDiffService)

    result = await service._scrape_empresa(db_session, empresa)
    assert result["success"] is True
    assert result["horarios_updated"] == 0
    assert _FakeDiffService.called is False

    horarios_count = (
        (await db_session.execute(select(Horario).where(Horario.rota_id == rota.id)))
        .scalars()
        .all()
    )
    assert len(horarios_count) == 4


@pytest.mark.asyncio
async def test_scrape_all_empresas_agrega_sucessos_e_erros(db_session, monkeypatch):
    empresa_ok = await make_empresa(db_session, nome="Empresa OK", slug="empresa-ok")
    _empresa_err = await make_empresa(db_session, nome="Empresa ER", slug="empresa-er")
    service = ScraperService()

    class _SessionCtx:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr("app.services.scraper_service.AsyncSessionLocal", lambda: _SessionCtx())

    async def _fake_scrape_empresa(db, empresa):
        if empresa.id == empresa_ok.id:
            return {
                "empresa_id": empresa.id,
                "empresa_slug": empresa.slug,
                "success": True,
                "rotas_updated": 1,
                "horarios_updated": 2,
            }
        raise RuntimeError("falha simulada")

    monkeypatch.setattr(service, "_scrape_empresa", _fake_scrape_empresa)

    result = await service.scrape_all_empresas()
    assert result["success"] == 1
    assert result["errors"] == 1
    assert len(result["details"]) == 2
