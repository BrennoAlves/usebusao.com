from datetime import datetime

import pytest

import app.services.estatisticas as estatisticas_mod
from app.services.estatisticas import (
    TZ_SAO_PAULO,
    _calcular_frequencia_por_dias,
    get_acessos_por_dia,
    get_estatisticas_404,
    get_estatisticas_gerais,
    get_reincidencia_visitantes,
    get_rotas_populares,
    normalizar_origem,
    registrar_evento_404,
    should_ignore_user_agent,
)
from tests.factories import make_acesso, make_empresa, make_rota


def _fix_now_sp(monkeypatch, dt_sp):
    """Fixa _now_sp para tornar as janelas de tempo determinísticas nos testes."""
    monkeypatch.setattr(estatisticas_mod, "_now_sp", lambda: dt_sp)


@pytest.mark.asyncio
async def test_get_estatisticas_gerais_respeita_inicio_do_dia_sp(db_session, monkeypatch):
    """
    acessos_hoje deve considerar início do dia em São Paulo (UTC-3),
    não meia-noite UTC.
    """
    fixed_now_sp = datetime(2026, 2, 17, 10, 0, tzinfo=TZ_SAO_PAULO)
    _fix_now_sp(monkeypatch, fixed_now_sp)

    # 02:59 UTC -> 23:59 do dia anterior em SP (não conta em hoje)
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 2, 59), ip_hash="ip-a")
    # 03:01 UTC -> 00:01 do dia corrente em SP (conta em hoje)
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 3, 1), ip_hash="ip-b")

    stats = await get_estatisticas_gerais(db_session)

    assert stats["total_acessos"] == 2
    assert stats["acessos_hoje"] == 1
    assert stats["visitantes_unicos_hoje"] == 1


def test_normalizar_origem_valida():
    assert normalizar_origem("Cartaz Centro") == "cartaz_centro"
    assert normalizar_origem("QR-CARNAVAL_2026") == "qr-carnaval_2026"


def test_normalizar_origem_bloqueia_payload_url_e_metadata():
    assert (
        normalizar_origem("http://169.254.169.254/latest/meta-data/iam/security-credentials")
        is None
    )
    assert normalizar_origem("https://example.com/?source=abc") is None
    assert normalizar_origem("../etc/passwd") is None


def test_normalizar_origem_limita_tamanho():
    origem = "a" * 80
    normalizada = normalizar_origem(origem)
    assert normalizada is not None
    assert len(normalizada) == 50


def test_should_ignore_user_agent_mantem_webviews_reais():
    assert should_ignore_user_agent("WhatsApp/2.23.20.0") is False
    assert should_ignore_user_agent("TelegramBot (like TwitterBot)") is True
    assert should_ignore_user_agent("Mozilla/5.0 (Linux; Android 11; wv)") is False


def test_should_ignore_user_agent_bloqueia_crawlers():
    assert should_ignore_user_agent("Googlebot/2.1 (+http://www.google.com/bot.html)") is True
    assert should_ignore_user_agent("facebookexternalhit/1.1") is True


def test_calcular_frequencia_por_dias_em_periodo():
    # Histograma {n_dias_distintos: visitantes}: a=3, b=1, c=2, d=2 dias.
    histograma = {3: 1, 1: 1, 2: 2}
    stats = _calcular_frequencia_por_dias(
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
    stats = _calcular_frequencia_por_dias(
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

    populares = await get_rotas_populares(db_session, limit=3, days=30)

    assert populares
    assert populares[0]["slug"] == rota.slug


@pytest.mark.asyncio
async def test_registrar_evento_404_aceita_view_e_final_valido(db_session):
    view = await registrar_evento_404(
        db_session, tipo="view", ip="1.2.3.4", user_agent="Mozilla/5.0"
    )
    final = await registrar_evento_404(
        db_session, tipo="jogo_final", final_id="final_bom", ip="1.2.3.4", user_agent="Mozilla/5.0"
    )

    assert view is not None
    assert view.tipo == "view"
    assert view.final_id is None  # final_id é ignorado fora de jogo_final
    assert final is not None
    assert final.final_id == "final_bom"
    assert final.ip_hash is not None  # IP foi hasheado


@pytest.mark.asyncio
async def test_registrar_evento_404_ignora_bot(db_session):
    evento = await registrar_evento_404(
        db_session, tipo="view", ip="1.2.3.4", user_agent="Googlebot/2.1"
    )
    assert evento is None


@pytest.mark.asyncio
async def test_registrar_evento_404_descarta_tipo_e_final_invalidos(db_session):
    assert await registrar_evento_404(db_session, tipo="hackzor") is None
    assert (
        await registrar_evento_404(db_session, tipo="jogo_final", final_id="final_inflado") is None
    )
    assert await registrar_evento_404(db_session, tipo="jogo_final", final_id=None) is None


@pytest.mark.asyncio
async def test_get_estatisticas_404_agrega_taxas_e_distribuicao(db_session):
    # 4 views, 2 inícios, 1 final -> 50% engajamento, 50% conclusão
    for _ in range(4):
        await registrar_evento_404(db_session, tipo="view", user_agent="Mozilla/5.0")
    for _ in range(2):
        await registrar_evento_404(db_session, tipo="jogo_inicio", user_agent="Mozilla/5.0")
    await registrar_evento_404(
        db_session, tipo="jogo_final", final_id="final_limbo", user_agent="Mozilla/5.0"
    )

    stats = await get_estatisticas_404(db_session, days=30)

    assert stats["views"] == 4
    assert stats["jogo_inicios"] == 2
    assert stats["jogo_finais"] == 1
    assert stats["taxa_engajamento"] == 50.0
    assert stats["taxa_conclusao"] == 50.0
    # Distribuição cobre os 8 finais, com o alcançado no topo.
    assert len(stats["distribuicao_finais"]) == 8
    assert stats["distribuicao_finais"][0]["final_id"] == "final_limbo"
    assert stats["distribuicao_finais"][0]["total"] == 1


@pytest.mark.asyncio
async def test_get_acessos_por_dia_agrupa_por_dia_sp(db_session, monkeypatch):
    """O agrupamento em SQL deve usar o dia de São Paulo (UTC-3), não o de UTC."""
    _fix_now_sp(monkeypatch, datetime(2026, 2, 17, 10, 0, tzinfo=TZ_SAO_PAULO))

    # 02:59 UTC -> 23:59 SP do dia 16
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 2, 59), ip_hash="a")
    # 03:01 e 05:00 UTC -> dia 17 SP
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 3, 1), ip_hash="b")
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 5, 0), ip_hash="c")

    por_data = {d["data"]: d["acessos"] for d in await get_acessos_por_dia(db_session, days=7)}

    assert por_data.get("2026-02-16") == 1
    assert por_data.get("2026-02-17") == 2


@pytest.mark.asyncio
async def test_get_visitantes_por_dia_conta_ip_distinto(db_session, monkeypatch):
    """Visitantes por dia conta ip_hash distinto dentro do dia local SP."""
    from app.services.estatisticas import get_visitantes_por_dia

    _fix_now_sp(monkeypatch, datetime(2026, 2, 17, 10, 0, tzinfo=TZ_SAO_PAULO))

    # mesmo IP duas vezes no dia 17 SP -> 1 visitante
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 3, 1), ip_hash="x")
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 6, 0), ip_hash="x")
    await make_acesso(db_session, timestamp=datetime(2026, 2, 17, 7, 0), ip_hash="y")

    por_data = {
        d["data"]: d["visitantes"] for d in await get_visitantes_por_dia(db_session, days=7)
    }

    assert por_data.get("2026-02-17") == 2


@pytest.mark.asyncio
async def test_get_reincidencia_visitantes_via_histograma_sql(db_session, monkeypatch):
    """Reincidência calculada via histograma SQL conta dias SP distintos por visitante."""
    _fix_now_sp(monkeypatch, datetime(2026, 2, 17, 12, 0, tzinfo=TZ_SAO_PAULO))

    # Visitante A: 2 dias distintos (15 e 16 SP); 3ª visita no mesmo dia 16 não conta
    await make_acesso(db_session, timestamp=datetime(2026, 2, 15, 12, 0), ip_hash="A")
    await make_acesso(db_session, timestamp=datetime(2026, 2, 16, 12, 0), ip_hash="A")
    await make_acesso(db_session, timestamp=datetime(2026, 2, 16, 18, 0), ip_hash="A")
    # Visitante B: 1 dia
    await make_acesso(db_session, timestamp=datetime(2026, 2, 16, 12, 0), ip_hash="B")

    stats = await get_reincidencia_visitantes(db_session, patamares=(2, 7), periodo_dias=30)

    assert stats["visitantes_base"] == 2
    assert stats["d2"]["visitantes"] == 1  # só A tem >= 2 dias
    assert stats["d2"]["taxa"] == 50.0
    assert stats["d7"]["visitantes"] == 0


def test_should_ignore_user_agent_bloqueia_scanners_e_ferramentas():
    """Achados no banco de produção: passavam como acesso de gente."""
    assert (
        should_ignore_user_agent("Mozilla/5.0 (compatible; CensysInspect/1.1; +https://a.b)")
        is True
    )
    assert should_ignore_user_agent("python-requests/2.31.0") is True
    assert should_ignore_user_agent("curl/8.4.0") is True
    assert should_ignore_user_agent("Go-http-client/1.1") is True
    assert should_ignore_user_agent("Mozilla/5.0 HeadlessChrome/120.0.0.0") is True


def test_should_ignore_user_agent_nao_pega_navegador_de_verdade():
    """Regressão: nenhum termo novo pode casar com UA de celular real."""
    reais = [
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15",
        "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15",
    ]
    for ua in reais:
        assert should_ignore_user_agent(ua) is False, ua
