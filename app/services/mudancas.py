"""Traduz ``MudancaHorario`` para a linguagem de quem pega o ônibus.

O scraping diário grava toda mudança de horário desde o primeiro dia, e até
aqui esse histórico só existia no painel admin: o passageiro descobria que o
horário mudou perdendo o ônibus. Este módulo é a ponte — pega o registro cru
do diff e devolve uma frase que faz sentido no ponto.

Função pura: recebe os registros já carregados, não toca o banco.
"""

from __future__ import annotations

from ..constants import MudancaTipo
from .quadro_horarios import PERIODOS, periodo_do_dia

# Como cada balde de dia é dito numa frase.
_QUANDO = {
    "uteis": "de segunda a sexta",
    "sabado": "aos sábados",
    "domingo": "aos domingos e feriados",
}


def _quando(dia_semana: int | None) -> str:
    if dia_semana is None:
        return ""
    return " " + _QUANDO.get(periodo_do_dia(dia_semana), "")


def descrever(mudanca) -> str | None:
    """Uma frase para a mudança, ou ``None`` quando não há o que dizer.

    Registro sem hora nenhuma não vira frase — melhor omitir do que mostrar
    "o horário mudou" sem dizer qual, que só gera insegurança.
    """
    tipo = mudanca.tipo
    nova, antiga = mudanca.hora_nova, mudanca.hora_anterior
    quando = _quando(mudanca.dia_semana)

    if tipo == MudancaTipo.ALTERACAO_HORARIO and antiga and nova:
        return f"A saída das {antiga} passou a sair às {nova}{quando}."
    if tipo == MudancaTipo.ADICAO and nova:
        return f"Nova saída às {nova}{quando}."
    if tipo == MudancaTipo.REMOCAO and (antiga or nova):
        return f"A saída das {antiga or nova} deixou de existir{quando}."
    return None


def resumir(mudancas, limite: int = 5) -> list[dict]:
    """Lista pronta para o template: data + frase, da mais recente para a mais antiga.

    Mudanças sem frase possível são descartadas, então o resultado pode vir
    menor que ``limite`` — ou vazio, e aí a página não mostra a seção.
    """
    saida: list[dict] = []
    for m in sorted(mudancas, key=lambda x: x.data, reverse=True):
        frase = descrever(m)
        if not frase:
            continue
        saida.append({"data": m.data, "texto": frase})
        if len(saida) >= limite:
            break
    return saida


if __name__ == "__main__":
    # Self-check mínimo (ponytail: uma checagem executável para lógica não-trivial).
    from datetime import datetime as _dt
    from types import SimpleNamespace as _NS

    def _m(tipo, ant=None, nova=None, dia=0, dia_do_mes=1):
        return _NS(
            tipo=tipo,
            hora_anterior=ant,
            hora_nova=nova,
            dia_semana=dia,
            data=_dt(2026, 7, dia_do_mes),
        )

    assert (
        descrever(_m(MudancaTipo.ALTERACAO_HORARIO, "06:10", "06:25"))
        == "A saída das 06:10 passou a sair às 06:25 de segunda a sexta."
    )
    assert (
        descrever(_m(MudancaTipo.ADICAO, nova="22:00", dia=5)) == "Nova saída às 22:00 aos sábados."
    )
    assert (
        descrever(_m(MudancaTipo.REMOCAO, ant="05:00", dia=6))
        == "A saída das 05:00 deixou de existir aos domingos e feriados."
    )
    # Sem hora não vira frase — não mostramos "mudou" sem dizer o quê.
    assert descrever(_m(MudancaTipo.ALTERACAO_HORARIO)) is None

    # Ordena da mais recente para a mais antiga e descarta as vazias.
    lote = [
        _m(MudancaTipo.ADICAO, nova="07:00", dia_do_mes=1),
        _m(MudancaTipo.ALTERACAO_HORARIO, dia_do_mes=9),  # sem hora: some
        _m(MudancaTipo.ADICAO, nova="08:00", dia_do_mes=5),
    ]
    r = resumir(lote)
    assert len(r) == 2, r
    assert r[0]["data"].day == 5 and r[1]["data"].day == 1
    assert resumir([]) == []
    assert (
        len(resumir([_m(MudancaTipo.ADICAO, nova=f"0{i}:00") for i in range(1, 9)], limite=3)) == 3
    )

    assert set(PERIODOS) == set(_QUANDO), "todo balde de dia precisa de uma frase"
    print("mudancas: OK")
