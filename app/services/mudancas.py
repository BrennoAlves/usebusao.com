"""Traduz ``MudancaHorario`` para a linguagem de quem pega o ônibus.

O scraping diário grava toda mudança de horário desde o primeiro dia, e até
aqui esse histórico só existia no painel admin: o passageiro descobria que o
horário mudou perdendo o ônibus. Este módulo é a ponte — pega o registro cru
do diff e devolve uma frase que faz sentido no ponto.

Função pura: recebe os registros já carregados, não toca o banco.
"""

from __future__ import annotations

import json

from ..constants import MudancaTipo
from .corredores import titulo
from .quadro_horarios import PERIODOS, e_sentido_generico, nome_curto_sentido, periodo_do_dia

# Como cada balde de dia é dito numa frase.
_QUANDO = {
    "uteis": "de segunda a sexta",
    "sabado": "aos sábados",
    "domingo": "aos domingos e feriados",
}


# Nome de cada dia no plural, com o artigo que ele pede ("às terças", "aos sábados").
_DIA_NO_PLURAL = (
    "às segundas",
    "às terças",
    "às quartas",
    "às quintas",
    "às sextas",
    "aos sábados",
    "aos domingos e feriados",
)
_DIA_POR_EXTENSO = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")


def _quando_dias(dias: list[int]) -> str:
    """``[1, 2, 3]`` → ``" de terça a quinta"``; ``[0, 4]`` → ``" às segundas e sextas"``."""
    if set(dias) == set(range(7)):
        return " todos os dias"
    if set(dias) == {0, 1, 2, 3, 4}:
        return " " + _QUANDO["uteis"]
    if len(dias) == 1:
        return " " + _DIA_NO_PLURAL[dias[0]]
    if dias == list(range(dias[0], dias[-1] + 1)) and 6 not in dias:
        return f" de {_DIA_POR_EXTENSO[dias[0]]} a {_DIA_POR_EXTENSO[dias[-1]]}"
    partes = [_DIA_NO_PLURAL[d] for d in dias]
    return " " + ", ".join(partes[:-1]) + f" e {partes[-1]}"


def _quando(mudanca) -> str:
    dias_txt = getattr(mudanca, "dias", None)
    if dias_txt:
        return _quando_dias(sorted(int(d) for d in dias_txt.split(",")))
    dia_semana = mudanca.dia_semana
    if dia_semana is None:
        return ""
    # Registro antigo, sem `dias`: um dia só. Dia útil avulso é aquele dia,
    # não "de segunda a sexta".
    if dia_semana < 5:
        return " " + _DIA_NO_PLURAL[dia_semana]
    return " " + _QUANDO.get(periodo_do_dia(dia_semana), "")


def _de_onde(mudanca) -> str:
    """``" de Giarola"``, ``", nos dois sentidos,"`` ou ``""`` quando não se sabe.

    Sem o lado, uma hora que troca de sentido aparece como "deixou de existir"
    e "Nova saída" ao mesmo tempo. Nome genérico ("Saída da Cidade") não diz
    nada ao passageiro e fica de fora; o Edilson grava "Saída de X | Via Y", e
    só a primeira parte é o lugar.
    """
    try:
        sentidos = json.loads(getattr(mudanca, "sentidos", None) or "[]")
    except (TypeError, ValueError):
        return ""
    if len(sentidos) >= 2:
        return ", nos dois sentidos,"
    if len(sentidos) == 1 and not e_sentido_generico(sentidos[0]):
        return f" de {titulo(nome_curto_sentido(sentidos[0].split(' | ')[0]))}"
    return ""


def descrever(mudanca) -> str | None:
    """Uma frase para a mudança, ou ``None`` quando não há o que dizer.

    Registro sem hora nenhuma não vira frase — melhor omitir do que mostrar
    "o horário mudou" sem dizer qual, que só gera insegurança.
    """
    tipo = mudanca.tipo
    nova, antiga = mudanca.hora_nova, mudanca.hora_anterior
    quando = _quando(mudanca)
    de_onde = _de_onde(mudanca)

    if tipo == MudancaTipo.ALTERACAO_HORARIO and antiga and nova:
        return f"A saída das {antiga}{de_onde} passou a sair às {nova}{quando}."
    if tipo == MudancaTipo.ADICAO and nova:
        return f"Nova saída às {nova}{de_onde}{quando}."
    if tipo == MudancaTipo.REMOCAO and (antiga or nova):
        return f"A saída das {antiga or nova}{de_onde} deixou de existir{quando}."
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

    def _m(tipo, ant=None, nova=None, dia=0, dia_do_mes=1, dias=None, sentidos=None):
        return _NS(
            tipo=tipo,
            hora_anterior=ant,
            hora_nova=nova,
            dia_semana=dia,
            dias=dias,
            sentidos=sentidos,
            data=_dt(2026, 7, dia_do_mes),
        )

    assert (
        descrever(_m(MudancaTipo.ALTERACAO_HORARIO, "06:10", "06:25", dia=None, dias="0,1,2,3,4"))
        == "A saída das 06:10 passou a sair às 06:25 de segunda a sexta."
    )
    # Mudança que não pegou a semana inteira diz os dias — senão "deixou de
    # existir" parece que a saída acabou, quando ela segue na segunda e na sexta.
    assert (
        descrever(_m(MudancaTipo.REMOCAO, ant="09:30", dia=None, dias="1,2,3"))
        == "A saída das 09:30 deixou de existir de terça a quinta."
    )
    assert (
        descrever(_m(MudancaTipo.REMOCAO, ant="09:30", dia=None, dias="1,3"))
        == "A saída das 09:30 deixou de existir às terças e às quintas."
    )
    assert descrever(_m(MudancaTipo.ADICAO, nova="05:30", dia=1, dias="1")) == (
        "Nova saída às 05:30 às terças."
    )
    # Registro antigo (sem `dias`) de um dia útil só é aquele dia.
    assert (
        descrever(_m(MudancaTipo.ADICAO, nova="05:30", dia=4)) == "Nova saída às 05:30 às sextas."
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
    # Com o sentido gravado, a frase diz de onde sai; genérico fica de fora.
    assert descrever(
        _m(MudancaTipo.REMOCAO, ant="06:00", dia=5, sentidos='["Saída de COLINAS DEL REI"]')
    ) == ("A saída das 06:00 de Colinas del Rei deixou de existir aos sábados.")
    assert descrever(
        _m(MudancaTipo.ADICAO, nova="09:00", dia=5, sentidos='["Saída da Cidade"]')
    ) == ("Nova saída às 09:00 aos sábados.")
    assert "—" not in descrever(
        _m(MudancaTipo.ADICAO, nova="09:00", dia=6, sentidos='["Saída de A", "Saída de B"]')
    )
    print("mudancas: OK")
