"""Testes do calendário de feriados.

O bug que originou este módulo: numa terça-feira feriado o site abria a aba
Seg–Sex e calculava o "próximo sai às" pela grade de dia útil, mandando a
pessoa esperar um ônibus que não ia passar. Cada caso aqui trava uma parte
dessa correção.
"""

from datetime import date, datetime, time
from types import SimpleNamespace

import pytest

from app.services.feriados import (
    dia_efetivo,
    domingo_de_pascoa,
    eh_feriado,
    nome_feriado,
)
from app.services.quadro_horarios import proximas_saidas

# --- Páscoa e derivados ----------------------------------------------------


@pytest.mark.parametrize(
    ("ano", "esperado"),
    [
        (2024, date(2024, 3, 31)),
        (2025, date(2025, 4, 20)),
        (2026, date(2026, 4, 5)),
        (2027, date(2027, 3, 28)),
    ],
)
def test_domingo_de_pascoa(ano, esperado):
    assert domingo_de_pascoa(ano) == esperado


def test_moveis_derivam_da_pascoa():
    # Páscoa de 2026 é 5 de abril.
    assert nome_feriado(date(2026, 4, 3)) == "Sexta-feira Santa"
    assert nome_feriado(date(2026, 2, 17)) == "Carnaval"
    assert nome_feriado(date(2026, 2, 16)) == "Segunda de Carnaval"
    assert nome_feriado(date(2026, 6, 4)) == "Corpus Christi"


# --- Fixos -----------------------------------------------------------------


def test_feriado_nacional_fixo():
    assert eh_feriado(date(2026, 9, 7))
    assert nome_feriado(date(2026, 12, 25)) == "Natal"
    # Consciência Negra é nacional desde a Lei 14.759/2023.
    assert eh_feriado(date(2026, 11, 20))


def test_dia_comum_nao_e_feriado():
    assert not eh_feriado(date(2026, 9, 8))
    assert nome_feriado(date(2026, 9, 8)) is None


# --- dia_efetivo: a tradução que conserta a grade --------------------------


def test_dia_efetivo_vira_domingo_em_feriado():
    sete_set = date(2026, 9, 7)
    assert sete_set.weekday() == 0, "premissa: 7/9/2026 é segunda-feira"
    assert dia_efetivo(sete_set) == 6


def test_dia_efetivo_preserva_dia_comum():
    assert dia_efetivo(date(2026, 9, 8)) == 1  # terça


def test_dia_efetivo_em_domingo_continua_domingo():
    domingo = date(2026, 9, 6)
    assert domingo.weekday() == 6
    assert dia_efetivo(domingo) == 6


# --- Integração com proximas_saidas ---------------------------------------


def _h(dia, hora, obs="Saída A"):
    return SimpleNamespace(dia_semana=dia, hora=time.fromisoformat(hora), observacao=obs, nota=None)


def test_proximas_saidas_usa_grade_de_domingo_em_feriado():
    """O caso que quebrava: feriado em dia útil mostrava horário de dia útil."""
    horarios = [_h(0, "06:00"), _h(6, "10:00")]
    # 7/9/2026 é segunda-feira E feriado (Independência).
    agora = datetime(2026, 9, 7, 8, 0)

    saida = proximas_saidas(horarios, agora)[0]

    assert saida["hora"] == "10:00", "deveria pegar a grade de domingo, não a de seg-sex"
    assert saida["dia_label"] is None, "ainda é hoje"


def test_proximas_saidas_dia_util_normal_nao_muda():
    """Regressão: dia comum continua usando a grade de dia útil."""
    horarios = [_h(0, "06:00"), _h(6, "10:00")]
    agora = datetime(2026, 9, 14, 5, 0)  # segunda comum

    saida = proximas_saidas(horarios, agora)[0]

    assert saida["hora"] == "06:00"


def test_rolagem_para_frente_respeita_feriado():
    """Só há grade de domingo; a véspera do feriado deve apontar para ele.

    6/9/2026 é domingo e 7/9 é segunda-feira feriado. Sem tratar feriado, a
    rolagem procuraria a grade de segunda (que não existe) e pularia o dia.
    """
    horarios = [_h(6, "10:00")]
    agora = datetime(2026, 9, 6, 23, 0)  # domingo, depois da última saída

    saida = proximas_saidas(horarios, agora)[0]

    assert saida["hora"] == "10:00"
    assert saida["dia_label"] == "amanhã", "o feriado de segunda tem grade de domingo"


def test_rotulo_do_dia_usa_o_dia_real_nao_o_efetivo():
    """Feriado numa quinta não pode ser rotulado 'dom'.

    12/11/2026 é quinta; 15/11 (Proclamação) cai num domingo, então uso
    20/11/2026 (Consciência Negra), que cai numa sexta-feira.
    """
    vinte_nov = date(2026, 11, 20)
    assert vinte_nov.weekday() == 4, "premissa: 20/11/2026 é sexta-feira"

    horarios = [_h(6, "09:00")]
    agora = datetime(2026, 11, 18, 12, 0)  # quarta-feira

    saida = proximas_saidas(horarios, agora)[0]

    # A próxima grade de domingo disponível é o próprio feriado de sexta.
    assert saida["hora"] == "09:00"
    assert saida["dia_label"] == "sex", f"rótulo deve ser o dia real, veio {saida['dia_label']}"


# --- Municipais configurados (Decreto SJDR 12.311/2025) --------------------


@pytest.mark.parametrize("ano", [2026, 2027, 2030, 2031])
def test_municipais_de_sjdr_valem_em_qualquer_ano(ano):
    """Configurados como MM-DD: não exigem reconfiguração anual."""
    assert nome_feriado(date(ano, 6, 14)) == "Dia de Nhá Chica"
    assert nome_feriado(date(ano, 8, 15)) == "Assunção de Nossa Senhora"
    assert nome_feriado(date(ano, 12, 8)) == "Aniversário da cidade"


def test_calendario_de_2026_bate_com_o_decreto():
    """Todas as datas que o decreto lista como feriado têm que ser feriado."""
    do_decreto = [
        (1, 1),
        (4, 3),
        (4, 21),
        (5, 1),  # nacionais
        (6, 4),
        (6, 14),
        (8, 15),
        (12, 8),  # municipais
        (9, 7),
        (10, 12),
        (11, 2),
        (11, 15),
        (11, 20),
        (12, 25),
    ]
    for mes, dia in do_decreto:
        assert eh_feriado(date(2026, mes, dia)), f"{dia:02d}/{mes:02d} deveria ser feriado"


def test_configuracao_torta_nao_derruba_o_site(monkeypatch):
    """Entrada inválida no .env é ignorada, não levanta."""
    from app.services import feriados as mod

    class _S:
        feriados_extra = ["99-99", "lixo", "2026-13-45", "", "06-14=Nhá Chica"]

    monkeypatch.setattr(mod, "get_settings", lambda: _S())
    mod._extras.cache_clear()
    try:
        assert nome_feriado(date(2026, 6, 14)) == "Nhá Chica"
        assert nome_feriado(date(2026, 6, 15)) is None
    finally:
        mod._extras.cache_clear()
