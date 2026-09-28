"""Testes do quadro de horários: grade da rota e cálculo das próximas saídas.

Estas 230 linhas de domínio moravam dentro de routers e não tinham teste nenhum.
Cada caso aqui é um comportamento que a página da rota ou o card de favoritos
depende: dois sentidos, sentido único, nome genérico, dedupe, virada de dia.
"""

from datetime import datetime, time
from types import SimpleNamespace

from app.services.quadro_horarios import (
    agrupar_por_periodo,
    expandir_por_periodo,
    montar_quadro,
    montar_quadro_evento,
    nome_curto_sentido,
    periodo_do_dia,
    proximas_saidas,
    sentidos_da_rota,
)

IDA = "Saída de SÃO JOÃO DEL REI"
VOLTA = "Saída de TIRADENTES"


def _h(dia, hora, obs=None, nota=None):
    """Um horário duck-typed — o service não conhece o ORM."""
    return SimpleNamespace(dia_semana=dia, hora=time.fromisoformat(hora), observacao=obs, nota=nota)


def _uteis(hora, obs=None, nota=None):
    """Um horário de dias úteis é gravado 5 vezes no banco (seg a sex)."""
    return [_h(d, hora, obs, nota) for d in range(5)]


def _rota(origem="SÃO JOÃO DEL REI", destino="TIRADENTES"):
    return SimpleNamespace(id=1, origem=origem, destino=destino)


# --- montar_quadro ---------------------------------------------------------


def test_dois_sentidos_separam_as_colunas():
    quadro = montar_quadro(_rota(), _uteis("06:00", IDA) + _uteis("07:30", VOLTA))

    assert quadro["dir1"]["nome"] == IDA
    assert quadro["dir2"]["nome"] == VOLTA
    assert quadro["dir1"]["uteis"] == [{"hora": "06:00", "nota": None}]
    assert quadro["dir2"]["uteis"] == [{"hora": "07:30", "nota": None}]


def test_sentido_unico_cai_todo_em_dir1():
    quadro = montar_quadro(_rota(), _uteis("06:00", IDA) + _uteis("09:00", IDA))

    assert [e["hora"] for e in quadro["dir1"]["uteis"]] == ["06:00", "09:00"]
    assert quadro["dir2"]["uteis"] == []
    # Sem segundo sentido nos dados, dir2 ainda ganha o nome do destino.
    assert quadro["dir2"]["nome"] == "Saída TIRADENTES"


def test_observacao_desconhecida_nao_some():
    """Sentido que não casa com nenhum dos dois vai para dir1 em vez de sumir."""
    quadro = montar_quadro(_rota(), _uteis("05:15", "Saída do Bairro X"))

    assert [e["hora"] for e in quadro["dir1"]["uteis"]] == ["05:15"]


def test_nomes_genericos_viram_origem_e_destino():
    """'Saída da Cidade' não diz nada ao leitor; vira o nome real da ponta."""
    quadro = montar_quadro(
        _rota(), _uteis("06:00", "Saída da Cidade") + _uteis("07:00", "Saída do Trevo")
    )

    assert quadro["dir1"]["nome"] == "Saída SÃO JOÃO DEL REI"
    assert quadro["dir2"]["nome"] == "Saída TIRADENTES"
    # Os valores crus continuam disponíveis para casar com os horários.
    assert quadro["direcoes"] == ["Saída da Cidade", "Saída do Trevo"]


def test_rota_sem_origem_e_destino_mantem_o_nome_do_scraper():
    quadro = montar_quadro(_rota(origem=None, destino=None), _uteis("06:00", "Saída da Cidade"))

    assert quadro["dir1"]["nome"] == "Saída da Cidade"


def test_rota_sem_horarios_devolve_grade_vazia():
    quadro = montar_quadro(_rota(), [])

    assert quadro["dir1"]["uteis"] == [] and quadro["dir2"]["domingo"] == []
    assert quadro["dir1"]["nome"] == "Saída SÃO JOÃO DEL REI"


def test_dedupe_colapsa_os_cinco_registros_de_dias_uteis():
    quadro = montar_quadro(_rota(), _uteis("06:00", IDA))

    assert quadro["dir1"]["uteis"] == [{"hora": "06:00", "nota": None}]


def test_dedupe_preserva_mesma_hora_com_notas_diferentes():
    horarios = _uteis("06:00", IDA, nota="EXC") + _uteis("06:00", IDA, nota="ESC")
    quadro = montar_quadro(_rota(), horarios)

    assert sorted(e["nota"] for e in quadro["dir1"]["uteis"]) == ["ESC", "EXC"]


def test_sabado_e_domingo_vao_para_os_proprios_baldes():
    horarios = _uteis("06:00", IDA) + [_h(5, "08:00", IDA), _h(6, "10:00", IDA)]
    quadro = montar_quadro(_rota(), horarios)

    assert [e["hora"] for e in quadro["dir1"]["uteis"]] == ["06:00"]
    assert [e["hora"] for e in quadro["dir1"]["sabado"]] == ["08:00"]
    assert [e["hora"] for e in quadro["dir1"]["domingo"]] == ["10:00"]


def test_horarios_saem_ordenados_por_hora():
    horarios = _uteis("22:00", IDA) + _uteis("06:00", IDA) + _uteis("13:45", IDA)
    quadro = montar_quadro(_rota(), horarios)

    assert [e["hora"] for e in quadro["dir1"]["uteis"]] == ["06:00", "13:45", "22:00"]


def test_quadro_e_deterministico_entre_execucoes():
    """A ordem dos sentidos vinha de um set; não pode variar entre processos."""
    horarios = _uteis("06:00", "Saída A") + _uteis("07:00", "Saída B")
    rota = _rota(origem="ZZZ", destino="WWW")  # não casa com nenhum sentido

    assert montar_quadro(rota, horarios) == montar_quadro(rota, list(reversed(horarios)))


# --- montar_quadro_evento --------------------------------------------------


def test_quadro_de_evento_achata_tudo_numa_lista():
    """Evento grava todo horário com dia_semana=0 — a tela mostra lista única."""
    horarios = [_h(0, "07:00", IDA), _h(0, "09:00", IDA), _h(0, "08:00", VOLTA)]
    quadro = montar_quadro_evento(_rota(), horarios)

    assert [e["hora"] for e in quadro["dir1"]["todos"]] == ["07:00", "09:00"]
    assert [e["hora"] for e in quadro["dir2"]["todos"]] == ["08:00"]


def test_quadro_de_evento_nao_diz_que_so_roda_na_segunda():
    """Regressão: o dia_semana=0 de todo evento virava "só seg" em cada saída."""
    horarios = [_h(0, "07:00", IDA), _h(0, "08:00", VOLTA)]
    quadro = montar_quadro_evento(_rota(), horarios)

    for direcao in ("dir1", "dir2"):
        for entrada in quadro[direcao]["todos"]:
            assert "dias" not in entrada and "dias_rotulo" not in entrada, entrada


# --- agrupar / expandir ----------------------------------------------------


def test_periodo_do_dia_cobre_a_semana():
    assert [periodo_do_dia(d) for d in range(7)] == [
        "uteis",
        "uteis",
        "uteis",
        "uteis",
        "uteis",
        "sabado",
        "domingo",
    ]


def test_ida_e_volta_do_balde_preserva_a_grade():
    grupos = agrupar_por_periodo(
        _uteis("06:00", IDA) + [_h(5, "08:00", IDA)],
        lambda h: {"hora": h.hora.strftime("%H:%M"), "observacao": h.observacao, "nota": h.nota},
    )
    expandido = expandir_por_periodo(grupos)

    assert len(expandido) == 6  # 5 dias úteis + 1 sábado
    assert {e["dia_semana"] for e in expandido} == {0, 1, 2, 3, 4, 5}
    assert (
        agrupar_por_periodo(
            [SimpleNamespace(**e) for e in expandido],
            lambda h: {"hora": h.hora, "observacao": h.observacao, "nota": h.nota},
        )
        == grupos
    )


# --- sentidos --------------------------------------------------------------


def test_sentidos_da_rota_e_a_grafia_canonica():
    assert sentidos_da_rota(_rota()) == [IDA.replace("de ", ""), VOLTA.replace("de ", "")]
    assert sentidos_da_rota(_rota(origem=None, destino=None)) == ["Direção 1", "Direção 2"]


def test_nome_curto_tira_todas_as_grafias_de_saida():
    assert nome_curto_sentido("Saída de Tiradentes") == "Tiradentes"
    assert nome_curto_sentido("SAÍDA DE Tiradentes") == "Tiradentes"
    assert nome_curto_sentido("Saída Tiradentes") == "Tiradentes"
    assert nome_curto_sentido(None) == ""


# --- proximas_saidas -------------------------------------------------------

QUARTA = 2  # datetime(2026, 7, 22) é uma quarta-feira


def _quarta(hora):
    return datetime.combine(datetime(2026, 7, 22).date(), time.fromisoformat(hora))


def test_proxima_saida_de_hoje_com_anterior_e_seguintes():
    horarios = [_h(QUARTA, h, IDA) for h in ("06:00", "07:00", "08:00", "09:00")]

    saida = proximas_saidas(horarios, _quarta("06:30"))[0]

    assert saida["hora"] == "07:00"
    assert saida["minutos_restantes"] == 30
    assert saida["anterior"] == "06:00" and saida["anterior_minutos"] == 30
    assert saida["depois"] == ["08:00", "09:00"]  # no máximo as 2 seguintes
    assert saida["dia_label"] is None


def test_um_item_por_sentido_no_maximo_dois():
    """Rota com 3 sentidos mostra 2: os dois primeiros em ordem alfabética."""
    horarios = [_h(QUARTA, "07:00", IDA), _h(QUARTA, "08:00", VOLTA), _h(QUARTA, "09:00", "Outro")]

    saidas = proximas_saidas(horarios, _quarta("06:00"))

    assert len(saidas) == 2
    assert {s["direcao"] for s in saidas} == {"Outro", IDA}


def test_sentido_sem_saida_hoje_perde_a_vaga_para_quem_tem():
    """Só sobram sentidos que circulam hoje — enquanto houver algum que circule."""
    horarios = [_h(QUARTA, "23:30", IDA), _h(QUARTA + 1, "05:00", VOLTA)]

    saidas = proximas_saidas(horarios, _quarta("22:00"))

    assert [s["direcao"] for s in saidas] == [IDA]


def test_ordena_pelos_que_saem_antes():
    horarios = [_h(QUARTA, "09:00", IDA), _h(QUARTA, "07:00", VOLTA)]

    saidas = proximas_saidas(horarios, _quarta("06:00"))

    assert [s["hora"] for s in saidas] == ["07:00", "09:00"]


def test_sem_mais_saidas_hoje_rola_para_amanha():
    horarios = [
        _h(QUARTA, "06:00", IDA),
        _h(QUARTA + 1, "05:00", IDA),
        _h(QUARTA + 1, "06:00", IDA),
    ]

    saida = proximas_saidas(horarios, _quarta("23:00"))[0]

    assert saida["hora"] == "05:00"
    assert saida["dia_label"] == "amanhã"
    assert saida["depois"] == ["06:00"]
    # O último ônibus de hoje continua sendo informado ("acabou de sair").
    assert saida["anterior"] == "06:00" and saida["anterior_minutos"] == 17 * 60


def test_linha_so_de_sabado_vista_numa_quarta():
    saida = proximas_saidas([_h(5, "08:00", IDA)], _quarta("10:00"))[0]

    assert saida["hora"] == "08:00"
    assert saida["dia_label"] == "sáb"
    assert saida["minutos_restantes"] == (3 * 24 * 60) - (2 * 60)  # sáb 08:00 - qua 10:00
    assert saida["anterior"] is None


def test_linha_so_de_domingo_vista_numa_quarta():
    saida = proximas_saidas([_h(6, "10:00", IDA)], _quarta("10:00"))[0]

    assert saida["hora"] == "10:00" and saida["dia_label"] == "dom"


def test_saida_de_hoje_vem_antes_da_de_outro_dia():
    horarios = [
        _h(QUARTA, "23:30", IDA),  # ainda sai hoje
        _h(QUARTA, "06:00", VOLTA),  # já passou
        _h(QUARTA + 1, "05:00", VOLTA),  # só amanhã
    ]

    saidas = proximas_saidas(horarios, _quarta("22:00"))

    assert [s["direcao"] for s in saidas] == [IDA, VOLTA]
    assert saidas[0]["dia_label"] is None and saidas[1]["dia_label"] == "amanhã"


def test_grade_semanal_unica_rola_para_a_proxima_semana():
    """Quarta 06:00 já passou: a próxima é a mesma quarta da semana que vem."""
    saida = proximas_saidas([_h(QUARTA, "06:00", IDA)], _quarta("07:00"))[0]

    assert saida["hora"] == "06:00"
    assert saida["dia_label"] == "qua"
    assert saida["minutos_restantes"] == (7 * 24 * 60) - 60


def test_sem_horarios_nao_ha_proxima_saida():
    assert proximas_saidas([], _quarta("10:00")) == []


def test_horario_sem_observacao_ganha_sentido_placeholder():
    saida = proximas_saidas([_h(QUARTA, "08:00")], _quarta("07:00"))[0]

    assert saida["direcao"] == "—"


def test_quadro_de_evento_so_tem_hora_e_nota():
    """A lista do evento não passa pelos baldes de período: nada de dias por entrada."""
    horarios = [_h(0, "09:00", IDA), _h(0, "07:00", IDA, "EL"), _h(5, "08:00", IDA)]
    quadro = montar_quadro_evento(_rota(), horarios)

    assert quadro["dir1"]["todos"] == [
        {"hora": "07:00", "nota": "EL"},
        {"hora": "08:00", "nota": None},
        {"hora": "09:00", "nota": None},
    ]
