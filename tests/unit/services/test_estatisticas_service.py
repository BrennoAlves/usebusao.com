from datetime import datetime

import pytest

from app.services.estatisticas import EstatisticasService
from tests.factories import make_acesso, make_empresa, make_rota


@pytest.mark.asyncio
async def test_get_estatisticas_gerais_respeita_inicio_do_dia_sp(db_session, monkeypatch):
    """
    acessos_hoje deve considerar início do dia em São Paulo (UTC-3),
    não meia-noite UTC.
    """
    fixed_now_sp = datetime(2026, 2, 17, 10, 0, tzinfo=EstatisticasService.TZ_SAO_PAULO)
    monkeypatch.setattr(
        EstatisticasService,
        "_now_sp",
        classmethod(lambda cls: fixed_now_sp),
    )

    # 02:59 UTC -> 23:59 do dia anterior em SP (não conta em hoje)
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 2, 59), ip_hash="ip-a")
    # 03:01 UTC -> 00:01 do dia corrente em SP (conta em hoje)
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 3, 1), ip_hash="ip-b")

    service = EstatisticasService(db_session)
    stats = await service.get_estatisticas_gerais()

    assert stats["total_acessos"] == 2
    assert stats["acessos_hoje"] == 1
    assert stats["visitantes_unicos_hoje"] == 1


def test_normalizar_origem_valida():
    assert EstatisticasService.normalizar_origem("Cartaz Centro") == "cartaz_centro"
    assert EstatisticasService.normalizar_origem("QR-CARNAVAL_2026") == "qr-carnaval_2026"


def test_normalizar_origem_bloqueia_payload_url_e_metadata():
    assert (
        EstatisticasService.normalizar_origem(
            "http://169.254.169.254/latest/meta-data/iam/security-credentials"
        )
        is None
    )
    assert EstatisticasService.normalizar_origem("https://example.com/?source=abc") is None
    assert EstatisticasService.normalizar_origem("../etc/passwd") is None


def test_normalizar_origem_limita_tamanho():
    origem = "a" * 80
    normalizada = EstatisticasService.normalizar_origem(origem)
    assert normalizada is not None
    assert len(normalizada) == 50


def test_should_ignore_user_agent_mantem_webviews_reais():
    assert EstatisticasService.should_ignore_user_agent("WhatsApp/2.23.20.0") is False
    assert EstatisticasService.should_ignore_user_agent("TelegramBot (like TwitterBot)") is True
    assert (
        EstatisticasService.should_ignore_user_agent("Mozilla/5.0 (Linux; Android 11; wv)") is False
    )


def test_should_ignore_user_agent_bloqueia_crawlers():
    assert (
        EstatisticasService.should_ignore_user_agent(
            "Googlebot/2.1 (+http://www.google.com/bot.html)"
        )
        is True
    )
    assert EstatisticasService.should_ignore_user_agent("facebookexternalhit/1.1") is True


def test_calcular_frequencia_por_dias_em_periodo():
    # Histograma {n_dias_distintos: visitantes}: a=3, b=1, c=2, d=2 dias.
    histograma = {3: 1, 1: 1, 2: 2}
    stats = EstatisticasService._calcular_frequencia_por_dias(
        histograma=histograma,
        patamares=(2, 7, 14, 30),
        periodo_dias=30,
    )

    assert stats["visitantes_base"] == 4
    assert stats["periodo_dias"] == 30
    assert stats["d2"]["visitantes"] == 3
    assert stats["d2"]["taxa"] == 75.0

    assert stats["d7"]["visitantes"] == 0
    assert stats["d7"]["taxa"] == 0.0

    assert stats["d14"]["visitantes"] == 0
    assert stats["d14"]["taxa"] == 0.0

    assert stats["d30"]["visitantes"] == 0
    assert stats["d30"]["taxa"] == 0.0


def test_calcular_frequencia_por_dias_sem_visitantes():
    stats = EstatisticasService._calcular_frequencia_por_dias(
        histograma={},
        patamares=(2, 7),
        periodo_dias=30,
    )

    assert stats["visitantes_base"] == 0
    assert stats["d2"]["visitantes"] == 0
    assert stats["d2"]["taxa"] == 0.0
    assert stats["d7"]["visitantes"] == 0
    assert stats["d7"]["taxa"] == 0.0


@pytest.mark.asyncio
async def test_get_rotas_populares_retorna_slug(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Popular", slug="empresa-popular")
    rota = await make_rota(
        db_session,
        empresa_id=empresa.id,
        numero="777",
        nome="Linha Popular",
    )
    await make_acesso(db_session, rota_id=rota.id)

    service = EstatisticasService(db_session)
    populares = await service.get_rotas_populares(limit=3, days=30)

    assert populares
    assert populares[0]["slug"] == rota.slug


@pytest.mark.asyncio
async def test_registrar_evento_404_aceita_view_e_final_valido(db_session):
    service = EstatisticasService(db_session)

    view = await service.registrar_evento_404(tipo="view", ip="1.2.3.4", user_agent="Mozilla/5.0")
    final = await service.registrar_evento_404(
        tipo="jogo_final", final_id="final_bom", ip="1.2.3.4", user_agent="Mozilla/5.0"
    )

    assert view is not None
    assert view.tipo == "view"
    assert view.final_id is None  # final_id é ignorado fora de jogo_final
    assert final is not None
    assert final.final_id == "final_bom"
    assert final.ip_hash is not None  # IP foi hasheado


@pytest.mark.asyncio
async def test_registrar_evento_404_ignora_bot(db_session):
    service = EstatisticasService(db_session)
    evento = await service.registrar_evento_404(
        tipo="view", ip="1.2.3.4", user_agent="Googlebot/2.1"
    )
    assert evento is None


@pytest.mark.asyncio
async def test_registrar_evento_404_descarta_tipo_e_final_invalidos(db_session):
    service = EstatisticasService(db_session)

    # tipo fora do enum
    assert await service.registrar_evento_404(tipo="hackzor") is None
    # final_id fora da lista branca
    assert await service.registrar_evento_404(tipo="jogo_final", final_id="final_inflado") is None
    # jogo_final sem final_id também é descartado
    assert await service.registrar_evento_404(tipo="jogo_final", final_id=None) is None


@pytest.mark.asyncio
async def test_get_estatisticas_404_agrega_taxas_e_distribuicao(db_session):
    service = EstatisticasService(db_session)

    # 4 views, 2 inícios, 1 final -> 50% engajamento, 50% conclusão
    for _ in range(4):
        await service.registrar_evento_404(tipo="view", user_agent="Mozilla/5.0")
    for _ in range(2):
        await service.registrar_evento_404(tipo="jogo_inicio", user_agent="Mozilla/5.0")
    await service.registrar_evento_404(
        tipo="jogo_final", final_id="final_limbo", user_agent="Mozilla/5.0"
    )

    stats = await service.get_estatisticas_404(days=30)

    assert stats["views"] == 4
    assert stats["jogo_inicios"] == 2
    assert stats["jogo_finais"] == 1
    assert stats["taxa_engajamento"] == 50.0
    assert stats["taxa_conclusao"] == 50.0
    # Distribuição cobre os 8 finais, com o alcançado no topo.
    assert len(stats["distribuicao_finais"]) == 8
    assert stats["distribuicao_finais"][0]["final_id"] == "final_limbo"
    assert stats["distribuicao_finais"][0]["total"] == 1


def _fix_now_sp(monkeypatch, dt_sp):
    """Fixa _now_sp para tornar as janelas de tempo determinísticas nos testes."""
    monkeypatch.setattr(EstatisticasService, "_now_sp", classmethod(lambda cls: dt_sp))


@pytest.mark.asyncio
async def test_get_acessos_por_dia_agrupa_por_dia_sp(db_session, monkeypatch):
    """O agrupamento em SQL deve usar o dia de São Paulo (UTC-3), não o de UTC."""
    _fix_now_sp(monkeypatch, datetime(2026, 2, 17, 10, 0, tzinfo=EstatisticasService.TZ_SAO_PAULO))

    # 02:59 UTC -> 23:59 SP do dia 16
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 2, 59), ip_hash="a")
    # 03:01 e 05:00 UTC -> dia 17 SP
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 3, 1), ip_hash="b")
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 5, 0), ip_hash="c")

    service = EstatisticasService(db_session)
    por_data = {d["data"]: d["acessos"] for d in await service.get_acessos_por_dia(days=7)}

    assert por_data.get("2026-02-16") == 1
    assert por_data.get("2026-02-17") == 2


@pytest.mark.asyncio
async def test_get_visitantes_por_dia_conta_ip_distinto(db_session, monkeypatch):
    """Visitantes por dia conta ip_hash distinto dentro do dia local SP."""
    _fix_now_sp(monkeypatch, datetime(2026, 2, 17, 10, 0, tzinfo=EstatisticasService.TZ_SAO_PAULO))

    # mesmo IP duas vezes no dia 17 SP -> 1 visitante
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 3, 1), ip_hash="x")
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 6, 0), ip_hash="x")
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 7, 0), ip_hash="y")

    service = EstatisticasService(db_session)
    por_data = {d["data"]: d["visitantes"] for d in await service.get_visitantes_por_dia(days=7)}

    assert por_data.get("2026-02-17") == 2


@pytest.mark.asyncio
async def test_get_reincidencia_visitantes_via_histograma_sql(db_session, monkeypatch):
    """Reincidência calculada via histograma SQL conta dias SP distintos por visitante."""
    _fix_now_sp(monkeypatch, datetime(2026, 2, 17, 12, 0, tzinfo=EstatisticasService.TZ_SAO_PAULO))

    # Visitante A: 2 dias distintos (15 e 16 SP); 3ª visita no mesmo dia 16 não conta
    await make_acesso(db_session, timestamp=datetime(2026, 2, 15, 12, 0), ip_hash="A")
    await make_acesso(db_session, timestamp=datetime(2026, 2, 16, 12, 0), ip_hash="A")
    await make_acesso(db_session, timestamp=datetime(2026, 2, 16, 18, 0), ip_hash="A")
    # Visitante B: 1 dia
    await make_acesso(db_session, timestamp=datetime(2026, 2, 16, 12, 0), ip_hash="B")

    service = EstatisticasService(db_session)
    stats = await service.get_reincidencia_visitantes(patamares=(2, 7), periodo_dias=30)

    assert stats["visitantes_base"] == 2
    assert stats["d2"]["visitantes"] == 1  # só A tem >= 2 dias
    assert stats["d2"]["taxa"] == 50.0
    assert stats["d7"]["visitantes"] == 0
