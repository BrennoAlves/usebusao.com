"""Quadro de horários: o modelo de domínio da grade de uma rota.

Funções puras — sem banco, sem rede, sem relógio implícito. Transformam a lista
crua de horários nas visões que o site consome:

* ``montar_quadro`` — a grade da página da rota (sentido × período).
* ``montar_quadro_evento`` — a mesma grade achatada numa lista só, para eventos.
* ``proximas_saidas`` — a saída anterior e a próxima de cada sentido num instante.
* ``agrupar_por_periodo`` / ``expandir_por_periodo`` — o balde dia→período e o
  seu inverso, compartilhados pela grade pública, pelo editor admin e pelo XLSX.

Um "horário" de entrada é qualquer objeto com ``dia_semana``, ``hora`` e
``observacao`` (``Horario`` ou ``HorarioEspecial``); nada aqui toca o ORM.

A única dependência externa é ``services.feriados``, consultado por
``proximas_saidas`` para saber que em feriado vale a grade de domingo. É
determinístico a partir da data — continua não havendo relógio implícito aqui.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from datetime import time as dt_time

from .feriados import dia_efetivo

# Os três baldes de dia usados no site inteiro (grade pública, editor, XLSX).
PERIODOS = ("uteis", "sabado", "domingo")

# Dias da semana que cada balde representa. Um horário de dias úteis existe
# 5 vezes no banco (seg a sex) — daí o dedupe em ``agrupar_por_periodo``.
_DIAS_DO_PERIODO: dict[str, tuple[int, ...]] = {
    "uteis": (0, 1, 2, 3, 4),
    "sabado": (5,),
    "domingo": (6,),
}

# Rótulos curtos de dia (0=segunda), para "próxima saída sáb".
DIAS_CURTO = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")

# Nomes de sentido que os scrapers usam quando não sabem a cidade: não dizem
# nada ao leitor, então são trocados por origem/destino da rota.
_SENTIDOS_GENERICOS = ("Saída da Cidade", "Saída do Trevo", "Direção 1", "Direção 2")

# Prefixos que sobram na frente do nome de um sentido quando ele vai virar
# prosa ("Saída de Tiradentes" → "Tiradentes"). Existem 4 grafias no banco
# porque cada scraper escreve de um jeito.
_PREFIXOS_SENTIDO = ("Saída de ", "Saída da ", "Saída do ", "SAÍDA DE ", "Saida de ", "Saída ")


# ---------------------------------------------------------------------------
# Vocabulário básico: período, hora, sentido
# ---------------------------------------------------------------------------


def periodo_do_dia(dia_semana: int) -> str:
    """0-4 → ``"uteis"``, 5 → ``"sabado"``, resto → ``"domingo"`` (inclui feriado)."""
    if 0 <= dia_semana <= 4:
        return "uteis"
    return "sabado" if dia_semana == 5 else "domingo"


def formatar_hora(hora) -> str:
    """``"HH:MM"`` a partir de um ``time`` ou de uma string vinda do banco."""
    return hora.strftime("%H:%M") if hasattr(hora, "strftime") else str(hora)[:5]


def sentidos_da_rota(rota) -> list[str]:
    """Os dois sentidos canônicos de uma rota: ``"Saída <origem>"`` / ``"Saída <destino>"``.

    É a grafia que o painel de eventos grava em ``HorarioEspecial.observacao`` e
    a mesma que ``montar_quadro`` usa para substituir nomes genéricos — manter as
    duas pontas nesta função é o que evita a grade e o editor discordarem.
    """
    origem = (rota.origem or "").strip()
    destino = (rota.destino or "").strip()
    return [
        f"Saída {origem}" if origem else "Direção 1",
        f"Saída {destino}" if destino else "Direção 2",
    ]


def e_sentido_generico(nome: str | None) -> bool:
    """ "Saída da Cidade", "Direção 1"...: o scraper não sabia a cidade, e o nome não diz nada."""
    return not nome or any(g in nome for g in _SENTIDOS_GENERICOS)


def nome_curto_sentido(nome: str | None) -> str:
    """Tira o prefixo "Saída de/da/do" do nome de um sentido, para usar em frase."""
    if not nome:
        return ""
    for prefixo in _PREFIXOS_SENTIDO:
        if nome.startswith(prefixo):
            return nome[len(prefixo) :].strip()
    return nome.strip()


# ---------------------------------------------------------------------------
# Balde dia → período (e o inverso)
# ---------------------------------------------------------------------------


def rotulo_dias(dias) -> str:
    """``[0, 4]`` → ``"seg e sex"``; ``[0, 2, 4]`` → ``"seg, qua e sex"``."""
    nomes = [DIAS_CURTO[d] for d in sorted(dias)]
    if len(nomes) <= 1:
        return "".join(nomes)
    return ", ".join(nomes[:-1]) + f" e {nomes[-1]}"


def agrupar_por_periodo(horarios, entrada) -> dict[str, list[dict]]:
    """Distribui ``horarios`` nos três períodos, ordenados por hora.

    ``entrada(h)`` monta o dict de cada horário e **é também a chave de dedupe**:
    entradas idênticas colapsam numa só. É isso que faz um horário de dias úteis,
    gravado 5 vezes (seg a sex), aparecer uma vez só na tela. Quem chama escolhe
    o que entra no dict e, com isso, o que conta como "o mesmo horário".

    Saída de dia útil que não roda os cinco dias (quadro com coluna "SEGUNDA E
    SEXTA") ganha ``"dias": [0, 4]`` — sem isso ela apareceria como diária.
    """
    grupos: dict[str, list[dict]] = {p: [] for p in PERIODOS}
    vistos: dict[str, set] = {p: set() for p in PERIODOS}
    dias_uteis: dict[tuple, set[int]] = {}
    chaves_uteis: list[tuple] = []

    for h in sorted(horarios, key=lambda x: formatar_hora(x.hora)):
        periodo = periodo_do_dia(h.dia_semana)
        item = entrada(h)
        chave = tuple(item.items())
        if periodo == "uteis":
            dias_uteis.setdefault(chave, set()).add(h.dia_semana)
        if chave in vistos[periodo]:
            continue
        vistos[periodo].add(chave)
        grupos[periodo].append(item)
        if periodo == "uteis":
            chaves_uteis.append(chave)

    todos_uteis = set(_DIAS_DO_PERIODO["uteis"])
    for item, chave in zip(grupos["uteis"], chaves_uteis, strict=True):
        if dias_uteis[chave] != todos_uteis:
            item["dias"] = sorted(dias_uteis[chave])

    return grupos


def expandir_por_periodo(grupos: dict) -> list[dict]:
    """Inverso de ``agrupar_por_periodo``: um registro por dia da semana.

    Uma entrada de dias úteis vira 5 registros (seg a sex), que é como o banco
    guarda a grade — ou só os dias de ``entrada["dias"]``, quando ela tiver.
    Saída no formato ``HorarioScrapedData``, pronta para o diff.
    """
    registros = []
    for periodo, dias_do_periodo in _DIAS_DO_PERIODO.items():
        for entrada in grupos.get(periodo, []):
            dias = [d for d in entrada.get("dias") or () if d in dias_do_periodo]
            for dia in dias or dias_do_periodo:
                registros.append(
                    {
                        "dia_semana": dia,
                        "hora": entrada["hora"],
                        "observacao": entrada.get("observacao") or None,
                        "nota": entrada.get("nota") or None,
                    }
                )
    return registros


# ---------------------------------------------------------------------------
# Grade da página da rota
# ---------------------------------------------------------------------------


def _descobrir_sentidos(rota, horarios) -> tuple[list[str], str, str]:
    """Descobre os dois sentidos da rota e o nome que cada um mostra na tela.

    Retorna ``(direcoes, nome_dir1, nome_dir2)``. ``direcoes`` são os valores
    crus de ``observacao`` (usados para casar cada horário com uma coluna);
    os nomes são a versão legível, já com genéricos trocados por origem/destino.
    """
    # ordenado: a origem dos nomes é um set, e sem ordenar a escolha de qual
    # sentido vira dir1 mudaria entre reinícios do processo (hash randomizado).
    encontradas = sorted({h.observacao.strip() for h in horarios if h.observacao})

    direcoes: list[str] = []
    if rota is not None and rota.origem and rota.destino:
        nome1 = nome2 = None
        for d in encontradas:
            d_upper = d.upper()
            if rota.origem.upper() in d_upper:
                nome1 = d
            elif rota.destino.upper() in d_upper:
                nome2 = d
        if nome1 and nome2:
            direcoes = [nome1, nome2]
        elif nome1:
            outras = [d for d in encontradas if d != nome1]
            direcoes = [nome1, outras[0] if outras else ""]
        elif nome2:
            outras = [d for d in encontradas if d != nome2]
            direcoes = [outras[0] if outras else "", nome2]

    if not direcoes:
        direcoes = encontradas[:2]
    if not direcoes:
        direcoes = ["Saída da Cidade", "Saída do Trevo"]
    elif len(direcoes) == 1:
        direcoes.append("")
    direcoes = direcoes[:2]

    visual1 = direcoes[0]
    visual2 = direcoes[1] if len(direcoes) > 1 else ""

    # Nome genérico não diz nada ao leitor: troca por origem/destino da rota.
    if rota is not None and rota.origem and rota.destino:
        canonicos = sentidos_da_rota(rota)
        if e_sentido_generico(visual1):
            visual1 = canonicos[0]
        if e_sentido_generico(visual2):
            visual2 = canonicos[1]

    return direcoes, visual1, visual2


def _entrada_publica(h) -> dict:
    """Entrada da grade pública: só hora e nota (o sentido já é a coluna)."""
    return {"hora": formatar_hora(h.hora), "nota": getattr(h, "nota", None)}


def _separar_por_direcao(horarios, direcoes: list[str]) -> dict[str, list]:
    """Horário do segundo sentido vai para ``dir2``; todo o resto, para ``dir1``."""
    por_direcao: dict[str, list] = {"dir1": [], "dir2": []}
    for h in horarios:
        obs = (h.observacao or "").strip()
        alvo = "dir2" if len(direcoes) > 1 and obs == direcoes[1] else "dir1"
        por_direcao[alvo].append(h)
    return por_direcao


def montar_quadro(rota, horarios) -> dict:
    """Monta a grade da página da rota: dois sentidos × três períodos.

    Formato (consumido por ``rota.html`` e por ``conteudo_rota``)::

        {
            "direcoes": ["Saída de X", "Saída de Y"],   # valores crus de observacao
            "dir1": {"nome": "Saída X", "uteis": [...], "sabado": [...], "domingo": [...]},
            "dir2": {...},
        }

    Cada entrada é ``{"hora": "HH:MM", "nota": str | None}``. Horários cuja
    ``observacao`` não casa com nenhum dos dois sentidos caem em ``dir1`` — é o
    que garante que uma rota de sentido único apareça inteira.
    """
    direcoes, nome1, nome2 = _descobrir_sentidos(rota, horarios)
    por_direcao = _separar_por_direcao(horarios, direcoes)

    quadro = {
        "direcoes": direcoes,
        "dir1": {"nome": nome1, **agrupar_por_periodo(por_direcao["dir1"], _entrada_publica)},
        "dir2": {"nome": nome2, **agrupar_por_periodo(por_direcao["dir2"], _entrada_publica)},
    }
    for direcao in ("dir1", "dir2"):
        for entrada in quadro[direcao]["uteis"]:
            if "dias" in entrada:
                entrada["dias_rotulo"] = rotulo_dias(entrada["dias"])
    return quadro


def montar_quadro_evento(rota, horarios) -> dict:
    """Grade de um evento especial: uma lista única por sentido, sem dia da semana.

    Um evento (Carnaval, Natal) tem a mesma grade em todos os seus dias, e o
    painel grava **todo** ``HorarioEspecial`` com ``dia_semana=0``. Por isso a
    lista é montada direto, sem os baldes de período de ``montar_quadro``:
    lá, o ``dia_semana=0`` faria cada saída parecer "só seg". Registro legado
    com outro dia entra na mesma lista.
    """
    direcoes, nome1, nome2 = _descobrir_sentidos(rota, horarios)
    por_direcao = _separar_por_direcao(horarios, direcoes)

    def lista_unica(horarios_do_sentido) -> list[dict]:
        entradas: list[dict] = []
        vistos: set[tuple] = set()
        for h in sorted(horarios_do_sentido, key=lambda x: formatar_hora(x.hora)):
            entrada = _entrada_publica(h)
            chave = (entrada["hora"], entrada["nota"] or "")
            if chave not in vistos:
                vistos.add(chave)
                entradas.append(entrada)
        return entradas

    return {
        "direcoes": direcoes,
        "dir1": {"nome": nome1, "todos": lista_unica(por_direcao["dir1"])},
        "dir2": {"nome": nome2, "todos": lista_unica(por_direcao["dir2"])},
    }


# ---------------------------------------------------------------------------
# Próximas saídas
# ---------------------------------------------------------------------------


def _como_time(hora) -> dt_time:
    return dt_time.fromisoformat(hora) if isinstance(hora, str) else hora


def proximas_saidas(horarios, agora: datetime) -> list[dict]:
    """Saída anterior e próxima de cada sentido, a partir de ``agora``.

    ``agora`` é um datetime **naive no fuso da cidade** — os horários do banco
    são hora local, então quem chama converte antes (ver ``utils.timeutils``).

    Retorna até um item por sentido (no máximo 2), ordenados com os de hoje
    primeiro. Cada item tem as chaves do schema ``ProximoHorario``: ``hora``,
    ``direcao``, ``minutos_restantes``, ``anterior``, ``anterior_minutos``,
    ``depois`` (as 2 saídas seguintes) e ``dia_label`` (``None`` quando é hoje).
    Se não houver mais saídas hoje, rola até 7 dias à frente.
    """
    por_sentido: dict[str, dict[int, list[dt_time]]] = {}
    for h in horarios:
        direcao = (h.observacao or "—").strip()
        por_sentido.setdefault(direcao, {}).setdefault(h.dia_semana, []).append(_como_time(h.hora))
    for dias in por_sentido.values():
        for horas in dias.values():
            horas.sort()

    # Em feriado vale a grade de domingo — ver ``services.feriados``. O dia real
    # continua valendo para o rótulo ("sáb", "amanhã"); só a busca na grade usa
    # o dia efetivo.
    hoje = dia_efetivo(agora.date())
    # Sentidos com saída hoje vêm primeiro; se nenhum tem, mostra os que existem.
    direcoes = sorted(d for d, dias in por_sentido.items() if dias.get(hoje))[:2]
    if not direcoes:
        direcoes = sorted(por_sentido)[:2]

    saidas: list[dict] = []
    for direcao in direcoes:
        dias = por_sentido[direcao]
        horas_hoje = dias.get(hoje, [])

        anterior = proximo = None
        idx_proximo = 0
        for i, hora in enumerate(horas_hoje):
            if hora > agora.time():
                proximo, idx_proximo = hora, i
                break
            anterior = hora

        # "Acabou de sair" é útil mesmo quando a próxima só é amanhã.
        anterior_str = anterior_min = None
        if anterior:
            anterior_str = anterior.strftime("%H:%M")
            passado = datetime.combine(agora.date(), anterior)
            anterior_min = int((agora - passado).total_seconds() / 60)

        if proximo:
            partida = datetime.combine(agora.date(), proximo)
            saidas.append(
                {
                    "hora": proximo.strftime("%H:%M"),
                    "direcao": direcao,
                    "minutos_restantes": int((partida - agora).total_seconds() / 60),
                    "anterior": anterior_str,
                    "anterior_minutos": anterior_min,
                    "depois": [h.strftime("%H:%M") for h in horas_hoje[idx_proximo + 1 :][:2]],
                    "dia_label": None,
                }
            )
            continue

        # Não há mais hoje: primeiro dia seguinte com saídas neste sentido.
        for d in range(1, 8):
            data_alvo = agora.date() + timedelta(days=d)
            # A grade consultada é a do dia efetivo (feriado → domingo), mas o
            # rótulo mostra o dia real: "ter" num feriado de terça, não "dom".
            alvo = dia_efetivo(data_alvo)
            horas_alvo = dias.get(alvo)
            if not horas_alvo:
                continue
            partida = datetime.combine(agora.date(), horas_alvo[0]) + timedelta(days=d)
            saidas.append(
                {
                    "hora": horas_alvo[0].strftime("%H:%M"),
                    "direcao": direcao,
                    "minutos_restantes": int((partida - agora).total_seconds() / 60),
                    "anterior": anterior_str,
                    "anterior_minutos": anterior_min,
                    "depois": [h.strftime("%H:%M") for h in horas_alvo[1:3]],
                    "dia_label": "amanhã" if d == 1 else DIAS_CURTO[data_alvo.weekday()],
                }
            )
            break

    saidas.sort(key=lambda s: (s["dia_label"] is not None, s["minutos_restantes"]))
    return saidas


if __name__ == "__main__":
    # Self-check mínimo (ponytail: uma checagem executável para a lógica não-trivial).
    from types import SimpleNamespace as _NS

    def _h(dia, hora, obs=None, nota=None):
        return _NS(dia_semana=dia, hora=dt_time.fromisoformat(hora), observacao=obs, nota=nota)

    _rota = _NS(id=1, origem="SÃO JOÃO DEL REI", destino="TIRADENTES")
    # Um horário de dias úteis existe 5x no banco; a grade mostra uma vez só.
    _horarios = [_h(d, "06:00", "Saída de SÃO JOÃO DEL REI") for d in range(5)]
    _horarios += [_h(d, "07:30", "Saída de TIRADENTES") for d in range(5)]
    _horarios += [_h(5, "08:00", "Saída de SÃO JOÃO DEL REI")]

    _q = montar_quadro(_rota, _horarios)
    assert _q["dir1"]["uteis"] == [{"hora": "06:00", "nota": None}], _q["dir1"]["uteis"]
    assert _q["dir2"]["uteis"] == [{"hora": "07:30", "nota": None}]
    assert _q["dir1"]["sabado"] == [{"hora": "08:00", "nota": None}]
    assert _q["dir1"]["domingo"] == []

    # Nome genérico do scraper vira origem/destino da rota.
    _gen = montar_quadro(_rota, [_h(0, "06:00", "Saída da Cidade")])
    assert _gen["dir1"]["nome"] == "Saída SÃO JOÃO DEL REI", _gen["dir1"]["nome"]

    # Ida e volta do balde: 1 entrada de úteis ↔ 5 registros.
    assert len(expandir_por_periodo({"uteis": [{"hora": "06:00"}]})) == 5

    # Saída só de segunda e sexta não vira diária na grade nem na volta.
    _parcial = [_h(d, "09:30", "Saída de SÃO JOÃO DEL REI") for d in (0, 4)]
    _qp = montar_quadro(_rota, _parcial)
    assert _qp["dir1"]["uteis"] == [
        {"hora": "09:30", "nota": None, "dias": [0, 4], "dias_rotulo": "seg e sex"}
    ], _qp["dir1"]["uteis"]
    assert [r["dia_semana"] for r in expandir_por_periodo({"uteis": _qp["dir1"]["uteis"]})] == [
        0,
        4,
    ]
    assert rotulo_dias([0, 2, 4]) == "seg, qua e sex"

    # Próxima saída: 06:00 já passou às 06:30, a próxima é 07:00.
    _agora = datetime(2026, 7, 22, 6, 30)  # quarta-feira
    _p = proximas_saidas([_h(2, "06:00", "A"), _h(2, "07:00", "A")], _agora)
    assert _p[0]["hora"] == "07:00" and _p[0]["minutos_restantes"] == 30
    assert _p[0]["anterior"] == "06:00" and _p[0]["anterior_minutos"] == 30
    assert _p[0]["dia_label"] is None

    # Sem mais saídas hoje: rola para o próximo dia com grade.
    _p2 = proximas_saidas([_h(2, "06:00", "A"), _h(3, "05:00", "A")], datetime(2026, 7, 22, 23, 0))
    assert _p2[0]["hora"] == "05:00" and _p2[0]["dia_label"] == "amanhã"
    assert _p2[0]["anterior"] == "06:00", "o último de hoje continua sendo mostrado"

    # Feriado em dia útil usa a grade de domingo, não a de seg-sex.
    # 7/9/2026 (Independência) cai numa segunda-feira.
    _feriado = datetime(2026, 9, 7, 8, 0)
    assert _feriado.weekday() == 0, "premissa: 7/9/2026 é segunda"
    _pf = proximas_saidas([_h(0, "06:00", "A"), _h(6, "10:00", "A")], _feriado)
    assert _pf[0]["hora"] == "10:00", f"deveria usar a grade de domingo, veio {_pf[0]['hora']}"
    assert _pf[0]["dia_label"] is None, "ainda é hoje"

    print("quadro_horarios: OK")
