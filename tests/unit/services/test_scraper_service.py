"""Testes unitários do orquestrador de scraping.

Todos os colaboradores (scraper, processamento de observações, data de hoje)
entram por argumento em `scrape_empresas` — nenhum monkeypatch é necessário.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import select

from app.models import Horario, LogExecucao, MudancaHorario, Rota
from app.models.rota import gerar_slug_rota
from app.scrapers.errors import ScraperError
from app.services.scraper_service import (
    _find_or_create_rota,
    _log_execution,
    _looks_raw,
    scrape_empresas,
)
from tests.factories import (
    FakeScraper,
    fake_processar_observacoes,
    make_empresa,
    make_horario,
    make_mudanca_horario,
    make_rota,
)

HOJE = date(2026, 1, 1)


def _scraper_fixo(scraper):
    """Colaborador `obter_scraper` que devolve sempre o mesmo scraper."""
    return lambda _empresa: scraper


def test_looks_raw_detecta_texto_bruto():
    assert _looks_raw("TELS.: 32 0000-0000")
    assert _looks_raw("SITE: usebusao.com")
    assert _looks_raw("Linha normal sem ruído") is False


@pytest.mark.asyncio
async def test_find_or_create_rota_cria_e_atualiza(db_session):
    empresa = await make_empresa(db_session, nome="Empresa SS", slug="empresa-ss")

    rota = await _find_or_create_rota(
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

    rota2 = await _find_or_create_rota(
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

    rota_a = await _find_or_create_rota(
        db_session,
        empresa_a.id,
        {
            "numero": "900",
            "nome": "Linha Comum",
            "origem": "Centro",
            "destino": "Bairro",
        },
    )
    rota_b = await _find_or_create_rota(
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

    start_time = datetime.utcnow() - timedelta(seconds=3)

    await _log_execution(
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


@pytest.mark.asyncio
async def test_sem_scraper_configurado_registra_erro(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Y", slug="empresa-y")

    resultados = await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=lambda _empresa: None,
        processar_observacoes=fake_processar_observacoes(),
        hoje=HOJE,
    )

    assert resultados["errors"] == 1
    assert resultados["details"][0]["error"] == "No scraper configured for this company"

    log = (
        await db_session.execute(select(LogExecucao).where(LogExecucao.empresa_id == empresa.id))
    ).scalar_one()
    assert log.status == "error"


@pytest.mark.asyncio
async def test_fluxo_feliz_grava_hash_horarios_e_observacao(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Z", slug="empresa-z")

    scraper = FakeScraper(
        {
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
    )

    resultados = await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=_scraper_fixo(scraper),
        processar_observacoes=fake_processar_observacoes("Observações tratadas"),
        hoje=HOJE,
    )

    detalhe = resultados["details"][0]
    assert resultados["success"] == 1
    assert detalhe["rotas_updated"] >= 1
    assert detalhe["horarios_updated"] == 1

    rota = (
        await db_session.execute(
            select(Rota).where(Rota.empresa_id == empresa.id, Rota.numero == "500")
        )
    ).scalar_one()
    assert rota.content_hash == "hash-500"
    assert rota.observacoes == "Observações tratadas"

    # o diff real rodou: o horário foi persistido
    horarios = (
        (await db_session.execute(select(Horario).where(Horario.rota_id == rota.id)))
        .scalars()
        .all()
    )
    assert [h.hora.strftime("%H:%M") for h in horarios] == ["06:00"]


@pytest.mark.asyncio
async def test_hash_igual_reprocessa_observacao_bruta(db_session):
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

    scraper = FakeScraper(
        {
            "rotas": [{"numero": "600", "nome": "Raw/Raw", "observacoes": "SITE: exemplo.com"}],
            "horarios": {"600": []},
            "hashes": {"600": "hash-600"},
        }
    )

    resultados = await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=_scraper_fixo(scraper),
        processar_observacoes=fake_processar_observacoes("Obs limpa"),
        hoje=HOJE,
    )

    assert resultados["success"] == 1
    refreshed = (await db_session.execute(select(Rota).where(Rota.id == rota.id))).scalar_one()
    assert refreshed.observacoes == "Obs limpa"


@pytest.mark.asyncio
async def test_falha_ao_processar_observacao_preserva_texto_bruto(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Gem", slug="empresa-gem")

    scraper = FakeScraper(
        {
            "rotas": [{"numero": "510", "nome": "A/B", "observacoes": "TELS.: 32 1111-1111"}],
            "horarios": {"510": [{"dia_semana": 0, "hora": "07:00"}]},
            "hashes": {},
        }
    )

    resultados = await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=_scraper_fixo(scraper),
        processar_observacoes=fake_processar_observacoes(erro=RuntimeError("Gemini fora do ar")),
        hoje=HOJE,
    )

    assert resultados["success"] == 1
    rota = (
        await db_session.execute(select(Rota).where(Rota.empresa_id == empresa.id))
    ).scalar_one()
    assert rota.observacoes is None  # nada foi gravado, mas o scraping seguiu


@pytest.mark.asyncio
async def test_protecao_queda_suspeita_nao_substitui_horarios(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Queda", slug="empresa-queda")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="700", nome="A/B")
    for hora in (6, 7, 8, 9):
        await make_horario(
            db_session, rota_id=rota.id, dia_semana=0, hora=datetime(2024, 1, 1, hora, 0).time()
        )

    scraper = FakeScraper(
        {
            "rotas": [{"numero": "700", "nome": "A/B"}],
            "horarios": {"700": [{"dia_semana": 0, "hora": "06:00"}]},
            "hashes": {"700": "hash-new"},
        }
    )

    resultados = await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=_scraper_fixo(scraper),
        processar_observacoes=fake_processar_observacoes(),
        hoje=HOJE,
    )

    assert resultados["success"] == 1
    assert resultados["details"][0]["horarios_updated"] == 0

    horarios = (
        (await db_session.execute(select(Horario).where(Horario.rota_id == rota.id)))
        .scalars()
        .all()
    )
    assert len(horarios) == 4


@pytest.mark.asyncio
async def test_skip_routes_respeita_a_data_de_hoje(db_session):
    """A rota 130 tem override manual até 22/03/2026 em SKIP_ROUTES."""
    empresa = await make_empresa(db_session, nome="Empresa Skip", slug="empresa-skip")
    payload = {
        "rotas": [{"numero": "130", "nome": "Skip/Skip"}],
        "horarios": {"130": [{"dia_semana": 0, "hora": "05:30"}]},
        "hashes": {},
    }

    async def _rodar(hoje: date):
        return await scrape_empresas(
            db_session,
            [empresa],
            obter_scraper=_scraper_fixo(FakeScraper(payload)),
            processar_observacoes=fake_processar_observacoes(),
            hoje=hoje,
        )

    await _rodar(date(2026, 3, 1))
    assert (
        await db_session.execute(select(Rota).where(Rota.empresa_id == empresa.id))
    ).scalar_one_or_none() is None

    await _rodar(date(2026, 3, 23))
    rota = (
        await db_session.execute(select(Rota).where(Rota.empresa_id == empresa.id))
    ).scalar_one()
    assert rota.numero == "130"


@pytest.mark.asyncio
async def test_erro_do_scraper_vira_log_de_execucao(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Falha", slug="empresa-falha")

    resultados = await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=_scraper_fixo(FakeScraper({}, erro=ScraperError("PDF fora do ar"))),
        processar_observacoes=fake_processar_observacoes(),
        hoje=HOJE,
    )

    assert resultados["errors"] == 1
    assert resultados["details"][0]["error"] == "PDF fora do ar"

    log = (
        await db_session.execute(select(LogExecucao).where(LogExecucao.empresa_id == empresa.id))
    ).scalar_one()
    assert log.status == "error"
    assert log.detalhes == "PDF fora do ar"


@pytest.mark.asyncio
async def test_caminho_manual_preserva_historico_de_mudancas(db_session):
    """Rodar uma empresa isolada (o que os scripts manuais fazem) não apaga histórico.

    Regressão do antigo `update_manager`, único caminho dos scripts manuais: ele
    fazia DELETE + insert dos horários sem passar pelo diff, então cada execução
    manual reescrevia os horários sem registrar `MudancaHorario` — e o histórico
    que o diff mantém ficava sem continuidade. Agora script, scheduler e gatilho
    do admin usam a mesma `scrape_empresas`.
    """
    empresa = await make_empresa(db_session, nome="Empresa Hist", slug="empresa-hist")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="900", nome="Hist/Hist")
    await make_horario(db_session, rota_id=rota.id, dia_semana=0, hora=time(6, 0))
    antiga = await make_mudanca_horario(
        db_session, rota_id=rota.id, detalhes="Mudança de execução anterior"
    )

    scraper = FakeScraper(
        {
            "rotas": [{"numero": "900", "nome": "Hist/Hist"}],
            "horarios": {"900": [{"dia_semana": 0, "hora": "06:30"}]},
            "hashes": {},
        }
    )

    resultados = await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=_scraper_fixo(scraper),
        processar_observacoes=fake_processar_observacoes(),
        hoje=HOJE,
    )
    assert resultados["success"] == 1

    mudancas = (
        (await db_session.execute(select(MudancaHorario).where(MudancaHorario.rota_id == rota.id)))
        .scalars()
        .all()
    )
    # o registro anterior continua lá e a alteração desta execução foi somada a ele
    assert antiga.id in {m.id for m in mudancas}
    assert len(mudancas) == 2

    horarios = (
        (await db_session.execute(select(Horario).where(Horario.rota_id == rota.id)))
        .scalars()
        .all()
    )
    assert [h.hora.strftime("%H:%M") for h in horarios] == ["06:30"]


@pytest.mark.asyncio
async def test_agrega_sucessos_e_erros_por_empresa(db_session):
    empresa_ok = await make_empresa(db_session, nome="Empresa OK", slug="empresa-ok")
    empresa_err = await make_empresa(db_session, nome="Empresa ER", slug="empresa-er")

    ok = FakeScraper(
        {
            "rotas": [{"numero": "800", "nome": "OK/OK"}],
            "horarios": {"800": [{"dia_semana": 0, "hora": "08:00"}]},
            "hashes": {},
        }
    )
    erro = FakeScraper({}, erro=ScraperError("falha simulada"))

    resultados = await scrape_empresas(
        db_session,
        [empresa_ok, empresa_err],
        obter_scraper=lambda empresa: ok if empresa.id == empresa_ok.id else erro,
        processar_observacoes=fake_processar_observacoes(),
        hoje=HOJE,
    )

    assert resultados["success"] == 1
    assert resultados["errors"] == 1
    assert len(resultados["details"]) == 2


# ── Rota que some da fonte ──
#
# Regressão: a 3704 da Presidente saiu do site da viação (PDF em 404) e seguiu
# publicada com a grade velha, porque rota que não vem no scraping nunca era
# tocada.


async def _ativas(db, empresa_id):
    rotas = (await db.execute(select(Rota).where(Rota.empresa_id == empresa_id))).scalars()
    return sorted(r.numero for r in rotas if r.ativa)


def _payload_listando(*numeros):
    return {
        "rotas": [{"numero": n, "nome": f"Linha {n}"} for n in numeros],
        "horarios": {n: [{"dia_semana": 0, "hora": "06:00"}] for n in numeros},
        "hashes": {},
        "listadas": list(numeros),
    }


@pytest.mark.asyncio
async def test_rota_que_sumiu_da_listagem_e_desativada(db_session):
    from app.models import ProblemaRota

    empresa = await make_empresa(db_session, nome="Empresa Some", slug="empresa-some")
    for numero in ("1", "2", "3"):
        await make_rota(db_session, empresa_id=empresa.id, numero=numero, nome=f"Linha {numero}")

    await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=_scraper_fixo(FakeScraper(_payload_listando("1", "2"))),
        processar_observacoes=fake_processar_observacoes(),
        hoje=HOJE,
    )

    assert await _ativas(db_session, empresa.id) == ["1", "2"]
    problema = (await db_session.execute(select(ProblemaRota))).scalar_one()
    assert "não aparece mais" in problema.texto


@pytest.mark.asyncio
@pytest.mark.parametrize(("ativas", "listadas"), [(5, 1), (23, 13)])
async def test_listagem_parcial_nao_desativa_em_massa(db_session, ativas, listadas):
    """Sumiço de muitas linhas de uma vez é página quebrada, não extinção.

    A trava antiga só olhava se a listagem trouxe metade das ativas: 13 de 23
    passava e desativava 10 linhas numa execução só.
    """
    empresa = await make_empresa(
        db_session, nome=f"Empresa Parcial {ativas}", slug=f"empresa-parcial-{ativas}"
    )
    numeros = [str(n) for n in range(1, ativas + 1)]
    for numero in numeros:
        await make_rota(db_session, empresa_id=empresa.id, numero=numero, nome=f"Linha {numero}")

    await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=_scraper_fixo(FakeScraper(_payload_listando(*numeros[:listadas]))),
        processar_observacoes=fake_processar_observacoes(),
        hoje=HOJE,
    )

    assert await _ativas(db_session, empresa.id) == sorted(numeros)


@pytest.mark.asyncio
async def test_rota_que_volta_com_o_mesmo_pdf_e_reativada(db_session):
    """Regressão: a rota sumia num dia e voltava no outro com o mesmo PDF.

    O atalho "hash igual, nada mudou" rodava antes da reativação e a linha
    ficava fora do ar para sempre, mesmo de volta ao site.
    """
    empresa = await make_empresa(db_session, nome="Empresa Volta", slug="empresa-volta")
    for numero in ("1", "2", "3"):
        await make_rota(db_session, empresa_id=empresa.id, numero=numero, nome=f"Linha {numero}")

    def execucao(*numeros):
        payload = _payload_listando(*numeros)
        payload["hashes"] = {n: f"hash-{n}" for n in numeros}
        return scrape_empresas(
            db_session,
            [empresa],
            obter_scraper=_scraper_fixo(FakeScraper(payload)),
            processar_observacoes=fake_processar_observacoes(),
            hoje=HOJE,
        )

    await execucao("1", "2", "3")
    await execucao("1", "2")
    assert await _ativas(db_session, empresa.id) == ["1", "2"]

    await execucao("1", "2", "3")
    assert await _ativas(db_session, empresa.id) == ["1", "2", "3"]


@pytest.mark.asyncio
async def test_rota_desativada_a_mao_mantem_o_hash(db_session):
    """Só o sumiço da listagem zera o hash; desativação manual fica como está."""
    empresa = await make_empresa(db_session, nome="Empresa Manual", slug="empresa-manual")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="1", nome="Linha 1")
    rota.ativa = False
    rota.content_hash = "hash-1"
    await db_session.commit()

    payload = _payload_listando("1")
    payload["hashes"] = {"1": "hash-1"}
    await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=_scraper_fixo(FakeScraper(payload)),
        processar_observacoes=fake_processar_observacoes(),
        hoje=HOJE,
    )

    await db_session.refresh(rota)
    assert (rota.ativa, rota.content_hash) == (False, "hash-1")


@pytest.mark.asyncio
async def test_sem_listagem_nada_e_desativado(db_session):
    """Scraper que não informa a listagem (ou falhou nela) não desativa nada."""
    empresa = await make_empresa(db_session, nome="Empresa Sem Lista", slug="empresa-sem-lista")
    for numero in ("1", "2"):
        await make_rota(db_session, empresa_id=empresa.id, numero=numero, nome=f"Linha {numero}")
    payload = _payload_listando("1")
    del payload["listadas"]

    await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=_scraper_fixo(FakeScraper(payload)),
        processar_observacoes=fake_processar_observacoes(),
        hoje=HOJE,
    )

    assert await _ativas(db_session, empresa.id) == ["1", "2"]


@pytest.mark.asyncio
async def test_sumico_em_massa_avisa_o_admin_sem_desativar(db_session):
    """Regressão: a trava só logava. Linhas extintas de verdade ficavam no ar para sempre.

    Sem desativar (pode ser página quebrada), cada linha sumida ganha um aviso
    no painel. Um só por linha, mesmo com a trava disparando execução após
    execução.
    """
    from app.models import ProblemaRota

    empresa = await make_empresa(db_session, nome="Empresa Massa", slug="empresa-massa")
    for numero in ("1", "2", "3", "4", "5"):
        await make_rota(db_session, empresa_id=empresa.id, numero=numero, nome=f"Linha {numero}")

    for _ in range(2):
        await scrape_empresas(
            db_session,
            [empresa],
            obter_scraper=_scraper_fixo(FakeScraper(_payload_listando("1", "2"))),
            processar_observacoes=fake_processar_observacoes(),
            hoje=HOJE,
        )

    assert await _ativas(db_session, empresa.id) == ["1", "2", "3", "4", "5"]
    problemas = (await db_session.execute(select(ProblemaRota))).scalars().all()
    rotas = {r.id: r.numero for r in (await db_session.execute(select(Rota))).scalars()}
    assert sorted(rotas[p.rota_id] for p in problemas) == ["3", "4", "5"]
    assert all("nada foi desativado" in p.texto for p in problemas)


@pytest.mark.asyncio
async def test_gemini_fora_nao_troca_observacao_limpa_por_texto_bruto(db_session):
    """Regressão: com o modelo do Gemini desativado, o fallback devolvia o texto cru
    do PDF e ele substituía a observação limpa — 28 rotas no ar com a legenda crua.

    A observação limpa fica, e o hash não é gravado: a próxima execução tenta de
    novo e, com o Gemini de volta, atualiza.
    """
    empresa = await make_empresa(db_session, nome="Empresa Gemini", slug="empresa-gemini")
    limpa = "Circula pela Estação nos dias úteis."
    rota = await make_rota(
        db_session, empresa_id=empresa.id, numero="1", nome="Linha 1", observacoes=limpa
    )
    payload = _payload_listando("1")
    payload["rotas"][0]["observacoes"] = "OBS: CIRCULA PELA ESTACAO | TELS.: (32) 0000-0000"
    payload["hashes"] = {"1": "hash-1"}

    async def gemini_fora(texto):
        return texto  # o fallback do GeminiService: devolve o texto cru

    await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=_scraper_fixo(FakeScraper(payload)),
        processar_observacoes=gemini_fora,
        hoje=HOJE,
    )
    await db_session.refresh(rota)
    assert (rota.observacoes, rota.content_hash) == (limpa, None)

    await scrape_empresas(
        db_session,
        [empresa],
        obter_scraper=_scraper_fixo(FakeScraper(payload)),
        processar_observacoes=fake_processar_observacoes("Circula pela Estação."),
        hoje=HOJE,
    )
    await db_session.refresh(rota)
    assert (rota.observacoes, rota.content_hash) == ("Circula pela Estação.", "hash-1")
