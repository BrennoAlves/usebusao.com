"""Gera conteúdo textual único por rota (SEO), determinístico a partir dos dados.

O Google vinha marcando as páginas de rota como "rastreada, mas não indexada"
(conteúdo raso: só a grade de horários). Este módulo produz um texto único e um
FAQ por rota, derivados exclusivamente dos horários reais já calculados — sem IA,
sem chamadas externas, atualizando sozinho quando os horários mudam.

A variação de frases é semeada no ``rota.id`` para que duas rotas não gerem texto
idêntico (boilerplate também é penalizado). Os FATOS vêm sempre dos dados; só a
costura entre eles varia.
"""

from __future__ import annotations

from .quadro_horarios import PERIODOS, nome_curto_sentido, rotulo_dias

# Conectores que ficam minúsculos no meio de um nome próprio (title case pt-BR).
_MINUSCULAS = {"de", "da", "do", "das", "dos", "del", "e", "di", "du"}


def _cap(palavra: str) -> str:
    """Primeira letra maiúscula, resto como está."""
    return palavra[:1].upper() + palavra[1:] if palavra else palavra


def _titulo(texto: str | None) -> str:
    """Title case pt-BR: nomes vêm em CAIXA ALTA do scraping; deixa legíveis na prosa.

    'SÃO JOÃO DEL REI' -> 'São João del Rei' e 'TREVO/CIDADE' -> 'Trevo/Cidade'.
    Cada segmento separado por '/' começa maiúsculo; conectores (de/da/del...) ficam
    minúsculos só no meio de um nome.
    """
    if not texto:
        return texto or ""
    palavras = texto.strip().split()
    out = []
    for i, w in enumerate(palavras):
        wl = w.lower()
        if "/" in wl:
            # 'GIAROLA/COLINAS' -> 'Giarola/Colinas' (cada lado é um nome próprio)
            out.append("/".join(_cap(seg) for seg in wl.split("/")))
        elif i > 0 and wl in _MINUSCULAS:
            out.append(wl)
        else:
            out.append(_cap(wl))
    return " ".join(out)


def _min(hora: str) -> int:
    """Converte 'HH:MM' em minutos desde a meia-noite."""
    return int(hora[:2]) * 60 + int(hora[3:5])


def _stats_periodo(entradas: list[dict]) -> dict | None:
    """Extrai primeiro/último/contagem/intervalo médio de uma lista de horários.

    ``entradas`` é a lista já ordenada de ``{"hora": "HH:MM", ...}`` do
    ``horarios_tabela``. Retorna ``None`` se não houver horários.
    """
    horas = [e["hora"] for e in entradas if e.get("hora")]
    if not horas:
        return None
    minutos = sorted(_min(h) for h in horas)
    intervalo = None
    if len(minutos) >= 3:
        difs = [b - a for a, b in zip(minutos, minutos[1:], strict=False) if b > a]
        if difs:
            intervalo = round(sum(difs) / len(difs))
    return {
        "primeiro": _fmt(minutos[0]),
        "ultimo": _fmt(minutos[-1]),
        "total": len(horas),
        "intervalo": intervalo,
    }


def _fmt(m: int) -> str:
    """Formata minutos-desde-meia-noite de volta em 'HH:MM'."""
    return f"{m // 60:02d}:{m % 60:02d}"


def _combinar_periodo(dir1: list[dict], dir2: list[dict]) -> dict | None:
    """Junta os dois sentidos de um mesmo período para stats agregadas do dia.

    Só entram as saídas que rodam o período inteiro: a de dia útil marcada com
    ``dias`` (só seg e sex, só ter) não é "o primeiro ônibus de segunda a
    sexta" — ela tem frase própria (``_frase_parciais``).
    """
    return _stats_periodo([e for e in (dir1 or []) + (dir2 or []) if not e.get("dias")])


def _parciais(dir1: list[dict], dir2: list[dict]) -> list[dict]:
    """As saídas de dia útil que não rodam os cinco dias, dos dois sentidos."""
    return [e for e in (dir1 or []) + (dir2 or []) if e.get("dias") and e.get("hora")]


def _frase_parciais(parciais: list[dict]) -> str:
    """Frase das saídas parciais: ``Algumas saídas não rodam ...: 05:30 só ter, 09:30 só seg e sex.``"""
    itens = sorted({(e["hora"], rotulo_dias(e["dias"])) for e in parciais})
    lista = ", ".join(f"{hora} só {dias}" for hora, dias in itens)
    if len(itens) == 1:
        return f"Uma das saídas não roda todos os dias úteis: {lista}."
    return f"Algumas saídas não rodam todos os dias úteis: {lista}."


PERIODO_LABEL = {
    "uteis": "dias úteis (segunda a sexta)",
    "sabado": "sábados",
    "domingo": "domingos e feriados",
}
PERIODO_CURTO = {"uteis": "dias úteis", "sabado": "sábados", "domingo": "domingos e feriados"}
# Lead-in com a preposição natural para começar a frase do período.
PERIODO_LEAD = {
    "uteis": "Nos dias úteis (segunda a sexta)",
    "sabado": "Aos sábados",
    "domingo": "Aos domingos e feriados",
}


def _pick(opcoes: list[str], seed: int) -> str:
    """Escolhe uma frase de forma estável a partir do seed (rota.id)."""
    return opcoes[seed % len(opcoes)]


def gerar_conteudo_rota(rota, horarios_tabela: dict) -> dict:
    """Monta o conteúdo textual da página de uma rota.

    Retorna ``{"paragrafos": [str, ...], "faq": [{"pergunta", "resposta"}, ...]}``.
    Se a rota não tiver horários, retorna listas vazias (a página cai no texto
    padrão sem quebrar).
    """
    seed = rota.id or 0
    # empresa.nome já vem bem formatado no banco (ex.: "Viação Del Rei", "DKN") —
    # não aplicar title case aqui para não quebrar a marca.
    empresa_nome = rota.empresa.nome if getattr(rota, "empresa", None) else "a viação"
    numero = rota.numero
    nome = _titulo(rota.nome)
    origem = _titulo(rota.origem) if rota.origem else None
    destino = _titulo(rota.destino) if rota.destino else None

    dir1 = horarios_tabela.get("dir1", {})
    dir2 = horarios_tabela.get("dir2", {})

    # Stats por período (agregando os dois sentidos — é o que interessa ao leitor).
    por_periodo = {}
    for p in PERIODOS:
        st = _combinar_periodo(dir1.get(p, []), dir2.get(p, []))
        if st:
            por_periodo[p] = st

    parciais = _parciais(dir1.get("uteis", []), dir2.get("uteis", []))

    if not por_periodo and not parciais:
        return {"paragrafos": [], "faq": []}

    dias_operando = [p for p in PERIODOS if p in por_periodo or (p == "uteis" and parciais)]
    total_geral = sum(st["total"] for st in por_periodo.values()) + len(parciais)

    paragrafos: list[str] = []
    faq: list[dict] = []

    # --- Parágrafo 1: apresentação ---
    if origem and destino:
        trajeto = f"liga {origem} a {destino}"
    else:
        trajeto = "atende a região"
    aberturas = [
        f"A linha {numero} ({nome}) é operada pela {empresa_nome} e {trajeto}.",
        f"Operada pela {empresa_nome}, a linha {numero} ({nome}) {trajeto}.",
        f"Quem opera a linha de ônibus {numero} ({nome}) é a {empresa_nome}, que {trajeto}.",
    ]
    p1 = _pick(aberturas, seed)
    dias_txt = _lista_humana([PERIODO_CURTO[p] for p in dias_operando])
    p1 += f" Ela circula em {dias_txt}, com {total_geral} partidas cadastradas no total."
    paragrafos.append(p1)

    # --- Parágrafo 2: detalhe por período (primeiro/último/intervalo) ---
    frases_periodo = []
    for p in dias_operando:
        st = por_periodo.get(p)
        if st and st["total"] == 1:
            frases_periodo.append(f"{PERIODO_LEAD[p]}, há um único horário, às {st['primeiro']}.")
        elif st:
            frase = (
                f"{PERIODO_LEAD[p]}, o primeiro ônibus sai às {st['primeiro']} "
                f"e o último às {st['ultimo']}, somando {st['total']} horários"
            )
            if st["intervalo"]:
                frase += (
                    f", com intervalo médio de cerca de {st['intervalo']} minutos entre as saídas"
                )
            frases_periodo.append(frase + ".")
        if p == "uteis" and parciais:
            frases_periodo.append(_frase_parciais(parciais))
    if frases_periodo:
        paragrafos.append(" ".join(frases_periodo))

    # --- Parágrafo 3: sentidos, quando houver dois ---
    nome_d1 = _titulo(nome_curto_sentido(dir1.get("nome")))
    nome_d2 = _titulo(nome_curto_sentido(dir2.get("nome")))
    tem_d1 = any(dir1.get(p) for p in PERIODOS)
    tem_d2 = any(dir2.get(p) for p in PERIODOS)
    if tem_d1 and tem_d2 and nome_d1 and nome_d2:
        variantes = [
            f"A linha opera nos dois sentidos: saída {nome_d1} e saída {nome_d2}. "
            f"Confira a grade completa de cada sentido acima, separada por dia da semana.",
            f"Há horários nos dois sentidos, {nome_d1} e {nome_d2}, "
            f"organizados por dia da semana na tabela acima.",
        ]
        paragrafos.append(_pick(variantes, seed + 1))

    # --- FAQ (alimenta também o JSON-LD FAQPage) ---
    # Primeiro/último só de um período com saída que roda o período inteiro;
    # sem nenhum, as duas perguntas ficam de fora.
    ref = next((p for p in PERIODOS if p in por_periodo), None)
    if ref is not None:
        st_ref = por_periodo[ref]
        faq.append(
            {
                "pergunta": f"Qual o primeiro horário da linha {numero} em {PERIODO_CURTO[ref]}?",
                "resposta": f"O primeiro ônibus da linha {numero} ({nome}) sai às "
                f"{st_ref['primeiro']} em {PERIODO_CURTO[ref]}.",
            }
        )
        faq.append(
            {
                "pergunta": f"Qual o último horário da linha {numero} em {PERIODO_CURTO[ref]}?",
                "resposta": f"O último ônibus da linha {numero} sai às {st_ref['ultimo']} "
                f"em {PERIODO_CURTO[ref]}.",
            }
        )
    faq.append(
        {
            "pergunta": f"A linha {numero} funciona aos domingos e feriados?",
            "resposta": (
                f"Sim, a linha {numero} tem {por_periodo['domingo']['total']} horários "
                f"aos domingos e feriados."
                if "domingo" in por_periodo
                else f"Não há horários cadastrados para a linha {numero} aos domingos e feriados."
            ),
        }
    )
    faq.append(
        {
            "pergunta": f"Qual empresa opera a linha {numero}?",
            "resposta": f"A linha {numero} ({nome}) é operada pela {empresa_nome}.",
        }
    )

    return {"paragrafos": paragrafos, "faq": faq}


def _lista_humana(itens: list[str]) -> str:
    """['a','b','c'] -> 'a, b e c'."""
    itens = [i for i in itens if i]
    if not itens:
        return ""
    if len(itens) == 1:
        return itens[0]
    return ", ".join(itens[:-1]) + " e " + itens[-1]


if __name__ == "__main__":
    # Self-check mínimo (ponytail: uma checagem executável para a lógica não-trivial).
    class _Emp:
        nome = "Viação Del Rei"

    class _Rota:
        id = 42
        numero = "101"
        nome = "São João del Rei x Tiradentes"
        origem = "São João del Rei"
        destino = "Tiradentes"
        empresa = _Emp()

    tabela = {
        "dir1": {
            "nome": "Saída São João del Rei",
            "uteis": [{"hora": "06:00"}, {"hora": "07:00"}, {"hora": "08:00"}],
            "sabado": [{"hora": "07:00"}],
            "domingo": [],
        },
        "dir2": {
            "nome": "Saída Tiradentes",
            "uteis": [{"hora": "06:30"}, {"hora": "07:30"}],
            "sabado": [],
            "domingo": [],
        },
    }
    out = gerar_conteudo_rota(_Rota(), tabela)
    assert out["paragrafos"], "deveria gerar parágrafos"
    assert "101" in out["paragrafos"][0]
    assert "06:00" in " ".join(out["paragrafos"]), "primeiro horário real no texto"
    assert any("primeiro horário" in f["pergunta"] for f in out["faq"])
    # Rota sem horários → conteúdo vazio, sem quebrar.
    vazia = gerar_conteudo_rota(_Rota(), {"dir1": {}, "dir2": {}})
    assert vazia == {"paragrafos": [], "faq": []}
    # Determinismo: mesmo id → mesmo texto.
    assert gerar_conteudo_rota(_Rota(), tabela) == out
    # Sem travessão em texto voltado ao usuário (o "tell" de IA que o dono não quer).
    # Varre as 3 aberturas e as 2 variantes de sentido, não só a escolhida por este id.
    for i in range(3):
        _r = _Rota()
        _r.id = i
        _o = gerar_conteudo_rota(_r, tabela)
        _texto = " ".join(_o["paragrafos"]) + " ".join(
            f["pergunta"] + f["resposta"] for f in _o["faq"]
        )
        assert "—" not in _texto and "–" not in _texto, f"travessão no texto (id={i})"
    # Saída que só roda alguns dias úteis fica fora do primeiro/último e ganha frase própria;
    # sem nenhuma saída de semana cheia a rota continua com conteúdo.
    _parcial = {"dir1": {"nome": "Saída A", "uteis": [{"hora": "05:30", "dias": [1]}]}}
    _op = gerar_conteudo_rota(_Rota(), _parcial)
    _tp = " ".join(_op["paragrafos"])
    assert "Uma das saídas não roda todos os dias úteis: 05:30 só ter." in _tp, _tp
    assert not any("primeiro horário" in f["pergunta"] for f in _op["faq"])
    assert "—" not in _tp and "–" not in _tp
    print("conteudo_rota: OK")
    for p in out["paragrafos"]:
        print("-", p)
