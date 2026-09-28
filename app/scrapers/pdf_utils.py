"""Leitura dos quadros de horário em PDF das viações.

Este módulo concentra TODO o caminho de um PDF de horários: baixar, extrair as
palavras com coordenadas, achar as colunas, montar os horários e ler nome,
origem, destino e observações. Del Rei, DKN e Presidente entram por aqui e só
trazem o que é próprio de cada empresa (como interpretar o cabeçalho do PDF e
qual é o rótulo padrão do lado direito).

Conceitos-chave:
- Cada PDF tem lado esquerdo (origem) e direito (destino)
- Cada lado tem até 3 colunas: seg_sex, sabado, domingo
- Headers compostos ("SEGUNDA À SEXTA-FEIRA") devem ser tratados como 1 header
- A divisão esquerda/direita é calculada por 3 estratégias em ordem de prioridade

Ponto de entrada de quem faz scraping:
- ``scrape_rotas_com_pdf(scraper)`` — varre as rotas da empresa, um PDF por rota
- ``horarios_do_pdf(rota, ...)`` — baixa o PDF de uma rota e devolve os horários
- ``parse_quadro(pdf_bytes, rota, ...)`` — o mesmo, a partir dos bytes do PDF
"""

import asyncio
import hashlib
import re
import tempfile
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable, Sequence

import httpx

from ..config import get_settings
from ..custom_types import HorarioScrapedData, RotaScrapedData, ScrapeResult
from ..utils.timeutils import utcnow
from .constants import (
    FOOTER_MARKERS,
    NOTE_IGNORE_WORDS,
    OBSERVATION_BLACKLIST,
    PDF_NOTE_X_MAX_DISTANCE,
    PDF_NOTE_Y_TOLERANCE,
    PDF_WORD_X_TOLERANCE,
    SCHEDULE_TERMS,
    SKIP_LINE_TERMS,
)
from .errors import ScraperError

# Um horário no quadro é sempre HH:MM — serve de âncora para colunas e notas.
_RE_HORA = re.compile(r"^\d{2}:\d{2}$")

# Dias da semana cobertos por cada tipo de coluna (0 = segunda, 6 = domingo).
# Cabeçalho fora desses três (ex.: "SEGUNDA E SEXTA") vira o tipo "dias_04",
# com os dígitos dos dias — ver `_tipo_dos_dias`.
_DIAS_POR_TIPO: dict[str, tuple[int, ...]] = {
    "seg_sex": (0, 1, 2, 3, 4),
    "sabado": (5,),
    "domingo": (6,),
}

# Palavra de cabeçalho → dia da semana. Consultada já sem pontuação e sem o
# sufixo "-FEIRA" ("SEXTA-FEIRA," → "SEXTA").
_DIA_DA_PALAVRA: dict[str, int] = {
    "SEGUNDA": 0,
    "SEG": 0,
    "TERÇA": 1,
    "TERCA": 1,
    "TER": 1,
    "QUARTA": 2,
    "QUA": 2,
    "QUINTA": 3,
    "QUI": 3,
    "SEXTA": 4,
    "SEX": 4,
    "SÁBADO": 5,
    "SABADO": 5,
    "SÁBADOS": 5,
    "SABADOS": 5,
    "SAB": 5,
    "SÁB": 5,
    "DOMINGO": 6,
    "DOMINGOS": 6,
    "DOM": 6,
}
# "SEGUNDA À SEXTA" é intervalo; "SEGUNDA E SEXTA" e "SEGUNDA, QUARTA" são lista.
_CONECTORES_INTERVALO = {"À", "A", "ATÉ", "ATE", "AO"}
_CONECTORES_LISTA = {"E", ","}
# Completam o cabeçalho sem acrescentar dia ("DOMINGO E FERIADO").
_COMPLEMENTOS_DE_DIA = {"FEIRA", "FEIRAS", "FERIADO", "FERIADOS"}
# Palavras de cabeçalho coladas (um espaço) ficam a poucos pontos uma da outra;
# entre um cabeçalho de coluna e o seguinte há dezenas.
_VAO_ENTRE_CABECALHOS = 40
# Cabeçalho que quebrou em duas linhas ("SEGUNDA À" / "SEXTA-FEIRA") tem a
# segunda linha logo abaixo; mais longe que isso já é outro quadro.
_DISTANCIA_LINHAS_DE_CABECALHO = 25

# Horário cercado de texto corrido é frase de legenda ("O HORARIO DE 13:35 SAI
# DO TERMINAL..."), não saída do quadro: numa linha com um horário só, a partir
# de tantas palavras de texto já é prosa — desde que uma delas esteja colada à
# esquerda do horário ("DE 13:35"). Linha de quadro tem horário + nota à
# direita, por mais comprida que a nota seja.
_PALAVRAS_DE_PROSA = 6
_COLADA_A_ESQUERDA = 8
# Distância vertical máxima para duas palavras contarem como a mesma linha de prosa.
_MESMA_LINHA_DE_PROSA = 3

# Vão mais estreito que isso entre palavras do quadro é o espaço entre um
# horário e a nota dele, não a calha entre duas colunas.
_VAO_MINIMO_ENTRE_COLUNAS = 6

# Tolerância em pixels para considerar que duas palavras estão na mesma linha.
_TOLERANCIA_LINHA = 8

# Pausa entre downloads de PDF, para não martelar o site da viação.
_PAUSA_ENTRE_PDFS = 2

# Rótulos que sozinhos não são observação, só título de bloco.
_ROTULOS_DE_LEGENDA = {
    "LEGENDA",
    "LEGENDAS",
    "OBS",
    "NOTA",
    "OBSERVAÇÃO",
    "OBSERVACAO",
    "ATENÇÃO",
    "ATENCAO",
}


def e_comunicado(texto: str) -> bool:
    """Diz se o texto é um comunicado/aviso da viação, e não uma rota de verdade."""
    texto_lower = texto.lower()
    return any(termo in texto_lower for termo in SKIP_LINE_TERMS)


def _tipo_dos_dias(dias: set[int]) -> str:
    """Nome do tipo de coluna para um conjunto de dias."""
    for tipo, dias_do_tipo in _DIAS_POR_TIPO.items():
        if dias == set(dias_do_tipo):
            return tipo
    return "dias_" + "".join(str(d) for d in sorted(dias))


def dias_do_tipo(tipo: str) -> tuple[int, ...]:
    """Dias da semana de um tipo de coluna (``"seg_sex"``, ``"dias_04"``...)."""
    if tipo in _DIAS_POR_TIPO:
        return _DIAS_POR_TIPO[tipo]
    if tipo.startswith("dias_"):
        return tuple(int(d) for d in tipo.removeprefix("dias_"))
    return (6,)


def _palavra_de_cabecalho(texto: str) -> str:
    """``"SEXTA-FEIRA,"`` → ``"SEXTA"``: sem pontuação nas pontas nem sufixo -FEIRA."""
    t = texto.upper().strip(".;:()")
    t = t.rstrip(",")
    for sufixo in ("-FEIRAS", "-FEIRA"):
        t = t.removesuffix(sufixo)
    return t


def _e_virgula_solta(texto: str) -> bool:
    """Diz se a palavra é uma vírgula solta; ``_palavra_de_cabecalho`` a reduziria a ``""``."""
    return texto.strip() == ","


def _e_palavra_de_cabecalho(texto: str) -> bool:
    if _e_virgula_solta(texto):
        return True
    t = _palavra_de_cabecalho(texto)
    return (
        t in _DIA_DA_PALAVRA
        or t in _CONECTORES_INTERVALO
        or t in _CONECTORES_LISTA
        or t in _COMPLEMENTOS_DE_DIA
    )


def _frases_de_cabecalho(linha: list[dict], pendentes: Sequence[dict] = ()) -> list[dict]:
    """Lê as frases de dia de uma linha de cabeçalho.

    Entende intervalo ("SEGUNDA À SEXTA-FEIRA"), lista ("SEGUNDA E SEXTA",
    "SEGUNDA, QUARTA E SEXTA-FEIRA") e complemento ("DOMINGO E FERIADO").
    Dois dias seguidos sem conector entre eles, ou um vão grande, são
    cabeçalhos de colunas diferentes.

    Cada frase é um dict com ``x0``/``x1`` (quanto ela ocupa), ``dias``,
    ``ultimo`` (o último dia lido), ``conector`` (``"intervalo"`` ou
    ``"lista"`` se ela terminou esperando mais um dia), ``palavras``,
    ``por_extenso`` e ``continua``.

    ``pendentes`` são as frases da linha de cabeçalho de cima que terminaram
    num conector ("SEGUNDA À" / "SEXTA-FEIRA"): o primeiro dia desta linha que
    cai embaixo de uma delas continua a frase em vez de abrir outra. A
    pendente não é alterada — a continuação é uma cópia, com ``continua``
    apontando para ela.
    """
    frases: list[dict] = []
    atual: dict | None = None
    livres = list(pendentes)

    def fechar():
        nonlocal atual
        if atual and atual["dias"]:
            frases.append(atual)
        atual = None

    def abrir(w: dict) -> dict:
        x0, x1 = w["x0"], w.get("x1", w["x0"])
        for p in livres:
            if x0 <= p["x1"] and x1 >= p["x0"]:
                livres.remove(p)
                return {**p, "dias": set(p["dias"]), "continua": p}
        return {
            "x0": x0,
            "x1": x1,
            "dias": set(),
            "ultimo": None,
            "conector": None,
            "palavras": 0,
            "por_extenso": False,
            "continua": None,
        }

    fim_anterior = None
    for w in linha:
        texto = w["text"]
        vao = w["x0"] - fim_anterior if fim_anterior is not None and "x1" in w else 0
        fim_anterior = w.get("x1")
        # Só palavra em maiúsculas no PDF: legenda em caixa baixa ("opera de
        # segunda a sábado") não é cabeçalho.
        if texto != texto.upper():
            fechar()
            continue
        if vao > _VAO_ENTRE_CABECALHOS:
            fechar()

        t = _palavra_de_cabecalho(texto)
        if atual is not None and _e_virgula_solta(texto):
            atual["conector"] = "lista"
        elif t in _DIA_DA_PALAVRA:
            dia = _DIA_DA_PALAVRA[t]
            if atual is None or atual["conector"] is None:
                fechar()
                atual = abrir(w)
            atual["por_extenso"] |= "-FEIRA" in texto.upper()
            if atual["conector"] == "intervalo" and atual["ultimo"] is not None:
                atual["dias"].update(range(atual["ultimo"], dia + 1))
            else:
                atual["dias"].add(dia)
            atual["ultimo"] = dia
            atual["conector"] = "lista" if texto.rstrip().endswith(",") else None
        elif atual is not None and t in _CONECTORES_INTERVALO and atual["ultimo"] is not None:
            atual["conector"] = "intervalo"
        elif atual is not None and t in _CONECTORES_LISTA:
            atual["conector"] = "lista"
        elif atual is not None and t in _COMPLEMENTOS_DE_DIA:
            atual["conector"] = None
        else:
            fechar()
            continue
        atual["palavras"] += 1
        atual["x1"] = max(atual["x1"], w.get("x1", w["x0"]))
    fechar()
    return frases


def _dias_da_frase(frase: dict) -> set[int]:
    """Os dias que a frase nomeia, já com a frase completa.

    "SEG" ou "SEGUNDA" sozinho é a abreviação da coluna de dias úteis, como
    sempre foi lido; "SEGUNDA-FEIRA" por extenso e sozinho é só a segunda.
    Por isso a regra só vale depois de juntar as linhas: "SEGUNDA," no fim de
    uma linha não é a abreviação, é o começo de uma lista.
    """
    dias = frase["dias"]
    if dias == {0} and frase["palavras"] == 1 and not frase["por_extenso"]:
        return set(_DIAS_POR_TIPO["seg_sex"])
    return dias


def extrair_posicoes_headers(palavras: list[dict]) -> dict[str, list[float]]:
    """Acha os cabeçalhos de dia do quadro: ``{tipo: [x0, ...]}``.

    Cada cabeçalho vira o tipo dos dias que ele nomeia — "SEGUNDA À SEXTA-FEIRA"
    é ``seg_sex``, "SEGUNDA E SEXTA" é ``dias_04``. Só conta linha que é de
    cabeçalho: aviso no topo do PDF com "(QUARTA-FEIRA)" no meio da frase não
    abre coluna.

    Cabeçalho que terminou num conector ("SEGUNDA À") continua na próxima
    linha de cabeçalho, no dia que estiver embaixo dele ("SEXTA-FEIRA") —
    é como o PDF quebra um cabeçalho comprido numa coluna estreita.
    """
    cabecalhos: dict[str, list[float]] = {
        "seg_sex": [],
        "sabado": [],
        "domingo": [],
    }

    def registrar(frase: dict) -> None:
        cabecalhos.setdefault(_tipo_dos_dias(_dias_da_frase(frase)), []).append(frase["x0"])

    pendentes: list[dict] = []
    topo_pendentes = 0.0
    # Tolerância apertada: com a padrão, linhas próximas encadeiam e o
    # cabeçalho pode vir grudado na primeira fileira de horários.
    for linha in _agrupar_por_linha(palavras, tolerancia=3):
        topo = linha[0]["top"]
        if pendentes and topo - topo_pendentes > _DISTANCIA_LINHAS_DE_CABECALHO:
            for p in pendentes:
                registrar(p)
            pendentes = []

        frases = _frases_de_cabecalho(linha, pendentes)
        if not frases:
            continue
        de_cabecalho = sum(1 for w in linha if _e_palavra_de_cabecalho(w["text"]))
        if de_cabecalho < len(linha) * 0.6:
            continue

        continuadas = {id(f["continua"]) for f in frases if f["continua"] is not None}
        for p in pendentes:
            if id(p) not in continuadas:
                registrar(p)
        pendentes = [f for f in frases if f["conector"] is not None]
        topo_pendentes = topo
        for f in frases:
            if f["conector"] is None:
                registrar(f)

    for p in pendentes:
        registrar(p)
    return {tipo: sorted(xs) for tipo, xs in cabecalhos.items()}


def _e_saida(w: dict) -> bool:
    return w["text"].upper() in ("SAÍDA", "SAIDA")


def _linha_dos_rotulos(palavras: list[dict]) -> list[dict] | None:
    """A linha com os rótulos "SAÍDA ..." dos dois lados, ou None se não houver."""
    for s in sorted((w for w in palavras if _e_saida(w)), key=lambda w: (w["top"], w["x0"])):
        mesma = [w for w in palavras if abs(w["top"] - s["top"]) <= 3]
        if sum(1 for w in mesma if _e_saida(w)) >= 2:
            return sorted(mesma, key=lambda w: w["x0"])
    return None


def _centro(w: dict) -> float:
    return (w["x0"] + w.get("x1", w["x0"])) / 2


def _divisao_pelas_faixas(linha_rotulos: list[dict], retangulos: list[dict]) -> float | None:
    """Vão entre as faixas desenhadas atrás dos rótulos "SAÍDA ..." de cada lado.

    É o que o leitor vê: cada lado do quadro é uma faixa cinza com o rótulo,
    e a fronteira é o espaço entre as duas. Retângulo que cobre os dois
    rótulos é moldura, não faixa, e fica de fora.
    """
    saidas = [w for w in linha_rotulos if _e_saida(w)]
    esq, dir_ = saidas[0], saidas[-1]
    top = min(w["top"] for w in saidas)
    bottom = max(w.get("bottom", w["top"]) for w in saidas)

    def contem(r, w):
        return r["x0"] <= _centro(w) <= r["x1"]

    na_linha = [r for r in retangulos if r["top"] <= top + 2 and r["bottom"] >= bottom - 2]
    faixa_esq = [r for r in na_linha if contem(r, esq) and not contem(r, dir_)]
    faixa_dir = [r for r in na_linha if contem(r, dir_) and not contem(r, esq)]
    if not faixa_esq or not faixa_dir:
        return None
    fim_esq = max(r["x1"] for r in faixa_esq)
    inicio_dir = min(r["x0"] for r in faixa_dir)
    if fim_esq > inicio_dir + 1:
        return None
    return (fim_esq + inicio_dir) / 2


def _ajustar_ao_vao(
    estimativa: float, palavras: list[dict], abaixo_de: float, horas: list[dict]
) -> float:
    """Leva a estimativa para o vão livre mais próximo entre as colunas do quadro.

    O quadro vai da linha dos rótulos até o último horário. Um X no meio de
    uma coluna de horários mandaria metade dela para o lado errado; num vão,
    qualquer ponto separa as mesmas palavras. Vão de poucos pontos é o espaço
    entre um horário e a nota dele e não conta — parar ali separava a nota do
    horário.

    ``horas`` são os horários do quadro (``_horas_do_quadro``).
    """
    horas = [w for w in horas if w["top"] > abaixo_de]
    if not horas:
        return estimativa
    fundo = max(w["top"] for w in horas)
    ocupado = sorted(
        (w["x0"], w["x1"]) for w in palavras if "x1" in w and abaixo_de < w["top"] <= fundo + 2
    )
    fundidos: list[list[float]] = []
    for x0, x1 in ocupado:
        if fundidos and x0 <= fundidos[-1][1]:
            fundidos[-1][1] = max(fundidos[-1][1], x1)
        else:
            fundidos.append([x0, x1])
    vaos = [
        (a[1], b[0])
        for a, b in zip(fundidos, fundidos[1:], strict=False)
        if b[0] - a[1] >= _VAO_MINIMO_ENTRE_COLUNAS
    ]
    if not vaos:
        return estimativa
    for ini, fim in vaos:
        if ini <= estimativa <= fim:
            return (ini + fim) / 2
    ini, fim = min(vaos, key=lambda v: min(abs(v[0] - estimativa), abs(v[1] - estimativa)))
    return (ini + fim) / 2


def _divisao_pelos_rotulos(
    linha_rotulos: list[dict], palavras: list[dict], horas: list[dict]
) -> float:
    """Meio caminho entre o centro de cada rótulo, ajustado ao vão do quadro.

    Rótulo de lado costuma vir centralizado na sua metade, então a média dos
    centros cai perto da fronteira — perto, não em cima: com rótulos de
    tamanhos diferentes ela pode cair dentro da primeira coluna do lado
    direito, daí o ajuste ao vão.
    """
    saidas = [w for w in linha_rotulos if _e_saida(w)]
    inicio_dir = saidas[-1]["x0"]
    esq = [w for w in linha_rotulos if w["x0"] < inicio_dir]
    dir_ = [w for w in linha_rotulos if w["x0"] >= inicio_dir]
    centro_esq = (esq[0]["x0"] + esq[-1].get("x1", esq[-1]["x0"])) / 2
    centro_dir = (dir_[0]["x0"] + dir_[-1].get("x1", dir_[-1]["x0"])) / 2
    abaixo_de = max(w.get("bottom", w["top"]) for w in linha_rotulos)
    return _ajustar_ao_vao((centro_esq + centro_dir) / 2, palavras, abaixo_de, horas)


def calcular_divisao_x(
    cabecalhos: dict,
    palavras: list,
    centro_x: float,
    retangulos: list | None = None,
    horas: list[dict] | None = None,
) -> float:
    """Acha o X que separa a coluna da esquerda da coluna da direita.

    Ordem das estratégias:
    1. Faixas desenhadas atrás dos rótulos "SAÍDA ..." (o vão entre elas)
    2. Centro dos rótulos "SAÍDA ...", ajustado ao vão livre do quadro
    3. Par de cabeçalhos: se o mesmo tipo aparece duas vezes, a divisão está entre eles
    4. Maior vão entre cabeçalhos perto do centro da página

    Os rótulos vêm antes dos cabeçalhos porque o par de cabeçalhos mede pela
    borda esquerda de cada um e sai deslocado para a esquerda — em PDFs reais,
    de 30 a 125pt. Tudo que fica entre o valor errado e o certo (a coluna de
    domingo, as notas dela) caía do outro lado.

    ``horas`` são os horários do quadro já filtrados (``_horas_do_quadro``);
    ``parse_quadro`` passa os que já calculou, e quem chama sem eles (testes,
    scripts) tem o cálculo feito aqui.
    """
    linha_rotulos = _linha_dos_rotulos(palavras)
    if linha_rotulos:
        pelas_faixas = _divisao_pelas_faixas(linha_rotulos, retangulos or [])
        if pelas_faixas is not None:
            return pelas_faixas
        if horas is None:
            horas = _horas_do_quadro(palavras)
        return _divisao_pelos_rotulos(linha_rotulos, palavras, horas)

    # Estratégia 3: Pares de headers iguais (ex: 2x "seg_sex" = um de cada lado)
    # Se "seg_sex" aparece nas posições x=50 e x=350, a divisão fica entre elas.
    # Quando múltiplos tipos têm pares, usa a interseção das faixas.
    pair_ranges = []
    for _tipo, posicoes in cabecalhos.items():
        if len(posicoes) == 2:
            lo, hi = sorted(posicoes)
            pair_ranges.append((lo, hi))

    if pair_ranges:
        constraint_lo = max(lo for lo, _ in pair_ranges)
        constraint_hi = min(hi for _, hi in pair_ranges)
        if constraint_lo < constraint_hi:
            return (constraint_lo + constraint_hi) / 2

    # Estratégia 4 (fallback): Maior gap entre headers próximo ao centro da página
    # Coleta todas as posições X de headers e encontra o maior espaço vazio
    todas_posicoes = []
    for positions in cabecalhos.values():
        todas_posicoes.extend(positions)

    if len(todas_posicoes) < 2:
        return centro_x

    todas_posicoes.sort()

    gaps = []
    for i in range(len(todas_posicoes) - 1):
        gap_size = todas_posicoes[i + 1] - todas_posicoes[i]
        midpoint = (todas_posicoes[i] + todas_posicoes[i + 1]) / 2
        gaps.append((gap_size, midpoint))

    if not gaps:
        return centro_x

    # Filtra gaps candidatos: pelo menos 70% do maior gap encontrado
    # Entre os candidatos, escolhe o mais próximo do centro da página
    max_gap = max(g[0] for g in gaps)
    threshold = max_gap * 0.7
    candidates = [(g, m) for g, m in gaps if g >= threshold]

    best_split = centro_x
    best_dist = float("inf")
    for _, midpoint in candidates:
        dist = abs(midpoint - centro_x)
        if dist < best_dist:
            best_dist = dist
            best_split = midpoint

    return best_split


def construir_definicoes_colunas(cabecalhos: dict, divisao_x: float) -> list[dict]:
    """Constrói definições de colunas a partir das posições dos headers.

    Usa ponto médio entre headers adjacentes como fronteira de cada coluna.
    Cada coluna tem: lado (esquerdo/direito), tipo (seg_sex/sabado/domingo),
    x_min, x_max e x_centro.
    """
    colunas: list[dict] = []

    for lado, filtro in [
        ("esquerdo", lambda x: x < divisao_x),
        ("direito", lambda x: x >= divisao_x),
    ]:
        headers_lado: list[tuple[str, float]] = []
        for tipo, posicoes in cabecalhos.items():
            filtered = [x for x in posicoes if filtro(x)]
            if filtered:
                headers_lado.append((tipo, min(filtered)))

        if not headers_lado:
            continue

        headers_lado.sort(key=lambda x: x[1])
        lado_min = 0.0 if lado == "esquerdo" else divisao_x
        lado_max = divisao_x if lado == "esquerdo" else 9999.0

        for i, (tipo, x) in enumerate(headers_lado):
            if i == 0:
                x_min = lado_min
            else:
                x_min = (headers_lado[i - 1][1] + x) / 2

            if i == len(headers_lado) - 1:
                x_max = lado_max
            else:
                x_max = (x + headers_lado[i + 1][1]) / 2

            colunas.append(
                {
                    "lado": lado,
                    "tipo": tipo,
                    "x_min": x_min,
                    "x_max": x_max,
                    "x_centro": x,
                }
            )

    return colunas


def detectar_colunas(
    palavras: list,
    centro_x: float,
    retangulos: list | None = None,
    horas: list[dict] | None = None,
) -> tuple[list[dict], float]:
    """Detecta as fronteiras das colunas, tratando cabeçalho composto.

    Lê "SEGUNDA À SEXTA-FEIRA" e "DOMINGO E FERIADO" como um cabeçalho só, e usa
    as faixas e os rótulos "SAÍDA" para dividir esquerda/direita.
    """
    cabecalhos = extrair_posicoes_headers(palavras)

    if not any(cabecalhos.values()):
        return [], centro_x

    divisao_x = calcular_divisao_x(cabecalhos, palavras, centro_x, retangulos, horas)
    colunas = construir_definicoes_colunas(cabecalhos, divisao_x)

    # Espelha colunas para o lado oposto se um lado ficou sem colunas
    # (ex: todos os headers estão à esquerda → copia tipos para a direita)
    lados = {c["lado"] for c in colunas}
    if len(lados) == 1 and divisao_x != centro_x:
        lado_existente = lados.pop()
        lado_novo = "direito" if lado_existente == "esquerdo" else "esquerdo"
        novo_min = divisao_x if lado_novo == "direito" else 0.0
        novo_max = 9999.0 if lado_novo == "direito" else divisao_x
        for col in list(colunas):
            colunas.append(
                {
                    "lado": lado_novo,
                    "tipo": col["tipo"],
                    "x_min": novo_min,
                    "x_max": novo_max,
                    "x_centro": (novo_min + novo_max) / 2,
                }
            )

    return colunas, divisao_x


def classificar_coluna(x_pos: float, colunas: list[dict], divisao_x: float) -> dict | None:
    """Classifica uma posição X na coluna correta usando fronteiras (não centro mais próximo).

    Primeiro determina o lado (esquerdo/direito) pela divisao_x,
    depois encontra a coluna cujo intervalo [x_min, x_max) contém a posição.
    Fallback: coluna mais próxima pelo centro (para posições fora das fronteiras).
    """
    if not colunas:
        return None

    lado = "esquerdo" if x_pos < divisao_x else "direito"
    colunas_lado = [c for c in colunas if c["lado"] == lado]
    if not colunas_lado:
        return None

    for col in colunas_lado:
        if col["x_min"] <= x_pos < col["x_max"]:
            return col

    return min(colunas_lado, key=lambda c: abs(x_pos - c["x_centro"]))


def agrupar_palavras_em_linhas(palavras: list[dict]) -> list[str]:
    """Agrupa palavras do PDF em linhas de texto, da esquerda para a direita."""
    return [" ".join(w["text"] for w in linha) for linha in _agrupar_por_linha(palavras)]


def extrair_observacoes(linhas: list[str]) -> str | None:
    """Extrai observações da legenda do PDF (antes e depois dos horários)."""
    # Fase 1: acha a última linha que contém um horário
    last_time_idx = -1
    for i, linha in enumerate(linhas):
        if re.search(r"\d{2}:\d{2}", linha):
            last_time_idx = i

    # Fase 2: observações disparadas por palavra-chave ANTES dos horários
    keyword_obs = []
    dentro_legenda = False

    for i, linha in enumerate(linhas):
        if i > last_time_idx and last_time_idx >= 0:
            break

        linha_clean = linha.strip()
        if not linha_clean or len(linha_clean) < 3:
            continue
        linha_upper = linha_clean.upper()

        if dentro_legenda:
            if any(term in linha_upper for term in SCHEDULE_TERMS):
                dentro_legenda = False
                continue
            if re.match(r"^[\d:\s]+$", linha_clean):
                dentro_legenda = False
                continue
            conteudo = linha_clean.lstrip(" :.;-").strip()
            if any(phrase in conteudo.upper() for phrase in OBSERVATION_BLACKLIST):
                continue
            if len(conteudo) > 3:
                keyword_obs.append(conteudo)
            continue

        match_obs = re.search(
            r"^\s*(OBS|OBSERVA[ÇC][ÃA]O|NOTA|LEGENDAS?|ATEN[ÇC][ÃA]O)[:\.]?\s*(.*)",
            linha_clean,
            re.IGNORECASE,
        )
        if match_obs:
            dentro_legenda = True
            conteudo = match_obs.group(2).strip()
            conteudo = re.sub(r"^[SR][:\.]\s*", "", conteudo, flags=re.IGNORECASE)
            conteudo = re.sub(r"^(ERVA\w*|VA\w*)[:\.]?\s*", "", conteudo, flags=re.IGNORECASE)
            conteudo = conteudo.lstrip(" :.;-").strip()
            if conteudo and len(conteudo) > 3:
                if not any(phrase in conteudo.upper() for phrase in OBSERVATION_BLACKLIST):
                    keyword_obs.append(conteudo)

    # Fase 3: por região — tudo DEPOIS do último horário até o rodapé
    observacoes = list(keyword_obs)

    if last_time_idx >= 0:
        for i in range(last_time_idx + 1, len(linhas)):
            linha_clean = linhas[i].strip()
            if not linha_clean or len(linha_clean) < 3:
                continue

            linha_upper = linha_clean.upper()

            # Para no rodapé (telefone, e-mail, site)
            if any(marker in linha_upper for marker in FOOTER_MARKERS):
                break

            if any(phrase in linha_upper for phrase in OBSERVATION_BLACKLIST):
                continue

            # Ignora linhas que são só horário
            if re.match(r"^[\d:\s]+$", linha_clean):
                continue

            # Ignora headers de quadro (não deveriam aparecer aqui, mas por segurança)
            if any(term in linha_upper for term in SCHEDULE_TERMS):
                continue

            conteudo = linha_clean.lstrip(" :.;-").strip()

            # Ignora rótulos soltos como "LEGENDA:" ou "OBS:"
            if re.sub(r"[:\.\s]+$", "", conteudo).upper() in _ROTULOS_DE_LEGENDA:
                continue

            if len(conteudo) > 3:
                observacoes.append(conteudo)

    # Junta continuações hifenizadas: "VICE-" + "VERSO" -> "VICE-VERSO"
    joined: list[str] = []
    for obs in observacoes:
        if joined and joined[-1].endswith("-"):
            joined[-1] = joined[-1] + obs
        else:
            joined.append(obs)

    return " | ".join(joined) if joined else None


def parse_quadro(
    pdf_bytes: bytes,
    rota_data: RotaScrapedData,
    *,
    extrair_info: Callable[[list[dict], str], dict],
    saida_destino_padrao: str,
    logger,
) -> list[HorarioScrapedData]:
    """Interpreta um quadro de horários em PDF e devolve os horários da rota.

    `extrair_info` é a parte específica de cada viação: recebe as palavras do
    PDF e o número da rota e devolve nome/origem/destino/descrição/observações.
    O que vier preenchido é gravado em `rota_data` (mutação no lugar, é assim
    que o resultado do scraping é montado). `saida_destino_padrao` é o rótulo
    do lado direito quando o PDF não diz o destino ("Saída do Trevo" etc).
    """
    palavras, centro_x, retangulos = _palavras_do_pdf(pdf_bytes)
    if not palavras:
        return []

    numero = rota_data.get("numero", "")
    horas = _horas_do_quadro(palavras)
    colunas, divisao_x = detectar_colunas(palavras, centro_x, retangulos, horas)
    if not colunas:
        logger.warning(f"Rota {numero}: cabeçalhos de coluna não encontrados (PDF de comunicado?)")
        return []

    info = extrair_info(palavras, numero)
    if info.get("nome"):
        rota_data["nome"] = info["nome"]
    if info.get("origem"):
        rota_data["origem"] = info["origem"]
    if info.get("destino"):
        rota_data["destino"] = info["destino"]
    if info.get("descricao"):
        rota_data["descricao"] = info["descricao"]
    if info.get("observacoes"):
        rota_data["observacoes"] = info["observacoes"]

    origem = rota_data.get("origem")
    destino = rota_data.get("destino")
    horarios = _extrair_horarios(
        palavras,
        colunas,
        divisao_x,
        horas=horas,
        saida_esquerda=_rotulo_unico(palavras, colunas, horas)
        or (f"Saída de {origem}" if origem else "Saída da Cidade"),
        saida_direita=f"Saída de {destino}" if destino else saida_destino_padrao,
    )

    logger.debug(f"Rota {numero}: {len(horarios)} horários extraídos")
    _avisar_anomalias(horarios, rota_data, logger)
    return horarios


async def horarios_do_pdf(
    rota_data: RotaScrapedData,
    *,
    extrair_info: Callable[[list[dict], str], dict],
    saida_destino_padrao: str,
    hashes: dict[str, str],
    logger,
) -> list[HorarioScrapedData]:
    """Baixa o PDF da rota e devolve seus horários; falha vira log e lista vazia.

    Guarda em `hashes` o SHA-256 do PDF baixado, para o pipeline pular rotas
    que não mudaram.
    """
    pdf_url = rota_data.get("url")
    if not pdf_url:
        logger.warning(f"Rota {rota_data.get('numero')} sem URL de PDF")
        return []

    timeout = get_settings().pdf_parse_timeout
    try:
        return await asyncio.wait_for(
            _baixar_e_parsear(
                pdf_url,
                rota_data,
                extrair_info=extrair_info,
                saida_destino_padrao=saida_destino_padrao,
                hashes=hashes,
                logger=logger,
            ),
            timeout=timeout,
        )
    except TimeoutError:
        logger.warning(
            f"Timeout de {timeout}s lendo o PDF da rota {rota_data.get('numero')}: {pdf_url}"
        )
        return []
    except Exception as e:
        logger.error(f"Erro lendo o PDF {pdf_url}: {e}")
        return []


async def scrape_rotas_com_pdf(scraper) -> ScrapeResult:
    """Varre as rotas da empresa baixando um PDF de horários por rota.

    Espera um scraper com `base_url`, `logger`, `pdf_hashes`, `get_wait_selector()`,
    `parse_rotas(html)` e `parse_horarios(html, rota)`. Rota cujo PDF não rendeu
    horário nenhum fica de fora do resultado — é comunicado ou layout novo, e
    publicar zero horário apagaria o quadro bom que já está no ar.
    """
    scraper.pdf_hashes.clear()
    result: ScrapeResult = {
        "rotas": [],
        "horarios": {},
        "hashes": {},
        "errors": [],
        "started_at": utcnow().isoformat(),
    }

    try:
        html = await scraper.fetch_page(scraper.base_url, scraper.get_wait_selector())
        rotas = await scraper.parse_rotas(html)
        result["listadas"] = [str(r["numero"]) for r in rotas]
        scraper.logger.info(f"{len(rotas)} rota(s) candidata(s) encontrada(s)")

        for rota in rotas:
            pdf_url = rota.get("url")
            if not pdf_url or not pdf_url.endswith(".pdf"):
                continue

            try:
                horarios = await scraper.parse_horarios("", rota)
                if horarios:
                    result["rotas"].append(rota)
                    result["horarios"][rota["numero"]] = horarios
                    rota_hash = scraper.pdf_hashes.get(str(rota["numero"]))
                    if rota_hash:
                        result["hashes"][rota["numero"]] = rota_hash
                        _avisar_pdf_duplicado(
                            str(rota["numero"]), rota_hash, scraper.pdf_hashes, scraper.logger
                        )
                else:
                    scraper.logger.warning(
                        f"Rota {rota['numero']} ignorada (0 horários — comunicado ou erro)"
                    )
            except Exception as e:
                erro = f"Erro lendo o PDF da rota {rota['numero']}: {e}"
                scraper.logger.error(erro)
                result["errors"].append(erro)

            await asyncio.sleep(_PAUSA_ENTRE_PDFS)

    except ScraperError as e:
        erro = f"Erro carregando a página principal: {e}"
        scraper.logger.error(erro)
        result["errors"].append(erro)

    result["finished_at"] = utcnow().isoformat()
    return result


async def _baixar_e_parsear(
    pdf_url: str,
    rota_data: RotaScrapedData,
    *,
    extrair_info: Callable[[list[dict], str], dict],
    saida_destino_padrao: str,
    hashes: dict[str, str],
    logger,
) -> list[HorarioScrapedData]:
    """Baixa o PDF, guarda o hash e interpreta o quadro."""
    logger.debug(f"Baixando PDF: {pdf_url}")
    pdf_bytes = await _baixar_pdf(pdf_url, logger)

    numero = str(rota_data.get("numero", "")).strip()
    if numero:
        hashes[numero] = hashlib.sha256(pdf_bytes).hexdigest()

    return parse_quadro(
        pdf_bytes,
        rota_data,
        extrair_info=extrair_info,
        saida_destino_padrao=saida_destino_padrao,
        logger=logger,
    )


async def _baixar_pdf(pdf_url: str, logger) -> bytes:
    """Baixa o PDF com 3 tentativas e backoff; levanta o erro da última."""
    settings = get_settings()
    headers = {
        "User-Agent": settings.scraper_user_agent,
        "Accept": "application/pdf,*/*",
        "Accept-Language": "pt-BR,pt;q=0.9",
    }

    for tentativa in range(3):
        try:
            async with httpx.AsyncClient(
                timeout=30, headers=headers, follow_redirects=True
            ) as client:
                resposta = await client.get(pdf_url)
                resposta.raise_for_status()
                if str(resposta.url) != pdf_url:
                    logger.warning(f"PDF redirect detectado: {pdf_url} -> {resposta.url}")
                return resposta.content
        except (httpx.TimeoutException, httpx.HTTPStatusError, httpx.ConnectError) as e:
            if tentativa == 2:
                raise
            espera = 2**tentativa + 1
            logger.warning(
                f"Download do PDF falhou (tentativa {tentativa + 1}) em {pdf_url}: {e}, "
                f"nova tentativa em {espera}s"
            )
            await asyncio.sleep(espera)

    raise ScraperError(f"Falha ao baixar {pdf_url}")  # inalcançável


def _palavras_do_pdf(pdf_bytes: bytes) -> tuple[list[dict], float, list[dict]]:
    """Devolve as palavras e os retângulos de todas as páginas e o centro X da primeira.

    O `top` de cada palavra e retângulo é deslocado pela altura das páginas
    anteriores, para que a coordenada cresça de forma contínua no PDF inteiro.
    Os retângulos são as faixas de fundo desenhadas no quadro — é por elas que
    se acha a fronteira entre os dois lados (ver `calcular_divisao_x`).
    """
    import pdfplumber

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
        tmp.write(pdf_bytes)
        tmp.flush()

        with pdfplumber.open(tmp.name) as pdf:
            if not pdf.pages:
                return [], 0.0, []

            palavras: list[dict] = []
            retangulos: list[dict] = []
            offset_y = 0
            for pagina in pdf.pages:
                palavras_pagina = pagina.extract_words(x_tolerance=PDF_WORD_X_TOLERANCE)
                for p in palavras_pagina:
                    p["top"] += offset_y
                    p["bottom"] += offset_y
                palavras.extend(palavras_pagina)
                for r in pagina.rects:
                    retangulos.append(
                        {
                            "x0": r["x0"],
                            "x1": r["x1"],
                            "top": r["top"] + offset_y,
                            "bottom": r["bottom"] + offset_y,
                        }
                    )
                offset_y += pagina.height

            return palavras, pdf.pages[0].width / 2, retangulos


def _agrupar_por_linha(
    palavras: list[dict], tolerancia: float = _TOLERANCIA_LINHA
) -> list[list[dict]]:
    """Agrupa palavras por posição Y; cada linha sai ordenada da esquerda para a direita.

    A linha continua enquanto a palavra seguinte estiver a menos de
    `tolerancia` (8px por padrão) da anterior — acompanha o desalinhamento
    leve de sobrescritos e notas.
    """
    if not palavras:
        return []

    linhas: list[list[dict]] = []
    grupo: list[dict] = []
    ultimo_top = None

    for p in sorted(palavras, key=lambda w: (w["top"], w["x0"])):
        if ultimo_top is None or abs(p["top"] - ultimo_top) < tolerancia:
            grupo.append(p)
        else:
            linhas.append(sorted(grupo, key=lambda w: w["x0"]))
            grupo = [p]
        ultimo_top = p["top"]

    if grupo:
        linhas.append(sorted(grupo, key=lambda w: w["x0"]))

    return linhas


def _extrair_horarios(
    palavras: list[dict],
    colunas: list[dict],
    divisao_x: float,
    *,
    saida_esquerda: str,
    saida_direita: str,
    horas: list[dict],
) -> list[HorarioScrapedData]:
    """Transforma cada HH:MM do quadro em horários por dia da semana.

    ``horas`` são os horários do quadro já filtrados (``_horas_do_quadro``).
    """
    na_faixa = _faixas_de_altura(palavras)
    # Abaixo do último horário começa a legenda — nota nenhuma vem de lá.
    max_schedule_y = max(p["top"] for p in horas) if horas else float("inf")

    horarios: list[HorarioScrapedData] = []
    for p in horas:
        hora = p["text"]
        if not _hora_valida(hora):
            continue

        coluna = classificar_coluna(p["x0"], colunas, divisao_x)
        if coluna is None:
            continue

        obs = saida_esquerda if coluna["lado"] == "esquerdo" else saida_direita
        nota = _encontrar_nota_adjacente(
            p,
            na_faixa(p["top"], PDF_NOTE_Y_TOLERANCE),
            divisao_x,
            coluna["lado"],
            max_schedule_y,
        )

        for dia in dias_do_tipo(coluna["tipo"]):
            horario: HorarioScrapedData = {"dia_semana": dia, "hora": hora, "observacao": obs}
            if nota:
                horario["nota"] = nota
            if horario not in horarios:
                horarios.append(horario)

    horarios.sort(key=lambda h: (h["dia_semana"], h["hora"]))
    return horarios


def _rotulo_unico(palavras: list[dict], colunas: list[dict], horas: list[dict]) -> str | None:
    """``"Saída de RODOVIÁRIA"`` quando o quadro tem um lado só, com rótulo próprio.

    Linha circular sai de um ponto só, e esse ponto pode não ser a origem do
    título ("COLINAS DEL REI/RODOVIÁRIA - CIRCULAR" sai da Rodoviária). Com um
    único "SAÍDA ..." no PDF inteiro, vale o que ele diz — mas só se o quadro
    tem mesmo um lado só (colunas de um lado, sem espelhamento) e o rótulo
    está acima dos horários. Em quadro de dois lados, o "SAÍDA" que sobrou é
    de um deles e daria o nome dele ao outro; abaixo do quadro, é legenda.
    """
    if len({c["lado"] for c in colunas}) != 1 or not horas:
        return None
    saidas = [w for w in palavras if _e_saida(w)]
    if len(saidas) != 1:
        return None
    saida = saidas[0]
    if saida["top"] >= min(w["top"] for w in horas):
        return None
    resto = sorted(
        (w for w in palavras if abs(w["top"] - saida["top"]) <= 3 and w["x0"] > saida["x0"]),
        key=lambda w: w["x0"],
    )
    nome: list[str] = []
    fim = saida.get("x1", saida["x0"])
    for w in resto:
        if w["x0"] - fim > _VAO_ENTRE_CABECALHOS:
            break
        nome.append(w["text"])
        fim = w.get("x1", w["x0"])
    if nome and nome[0].upper() in ("DA", "DO", "DE"):
        nome = nome[1:]
    return f"Saída de {' '.join(nome)}" if nome else None


def _horas_do_quadro(palavras: list[dict]) -> list[dict]:
    """Os HH:MM do PDF que são saída do quadro, e não horário citado em prosa.

    Calculado uma vez por PDF e reaproveitado na divisão dos lados e na
    extração. Cada horário só é comparado com as palavras da própria faixa de
    altura, achadas por busca binária — antes cada um varria o PDF inteiro.
    """
    na_faixa = _faixas_de_altura(palavras)
    return [
        w
        for w in palavras
        if _RE_HORA.match(w["text"])
        and not _horario_em_prosa(w, na_faixa(w["top"], _MESMA_LINHA_DE_PROSA))
    ]


def _faixas_de_altura(palavras: list[dict]) -> Callable[[float, float], list[dict]]:
    """Ordena as palavras por altura uma vez e devolve a busca por faixa.

    ``na_faixa(top, tolerancia)`` dá as palavras com ``top`` a até
    ``tolerancia`` pontos — a linha de um horário — por busca binária, em vez
    de varrer o PDF inteiro para cada horário.
    """
    por_altura = sorted(palavras, key=lambda w: w["top"])
    tops = [w["top"] for w in por_altura]

    def na_faixa(top: float, tolerancia: float) -> list[dict]:
        return por_altura[
            bisect_left(tops, top - tolerancia) : bisect_right(tops, top + tolerancia)
        ]

    return na_faixa


def _horario_em_prosa(palavra_hora: dict, palavras: list[dict]) -> bool:
    """Diz se o HH:MM está no meio de uma frase (legenda, aviso), e não no quadro.

    Uma legenda como "O HORARIO DE 13:35 SAI DO TERMINAL..." cai na faixa X de
    alguma coluna e, sem este filtro, vira uma saída que não existe. Prosa é o
    horário sozinho numa linha comprida *e* com uma palavra colada à esquerda
    ("DE 13:35"): saída do quadro com nota de itinerário longa só tem texto à
    direita, e não pode sumir.
    """
    mesma_linha = [
        p for p in palavras if abs(p["top"] - palavra_hora["top"]) <= _MESMA_LINHA_DE_PROSA
    ]
    horas = sum(1 for p in mesma_linha if _RE_HORA.match(p["text"]))
    if horas != 1 or len(mesma_linha) - horas < _PALAVRAS_DE_PROSA:
        return False
    x0 = palavra_hora["x0"]
    return any(
        "x1" in p and not _RE_HORA.match(p["text"]) and x0 - _COLADA_A_ESQUERDA <= p["x1"] <= x0 + 1
        for p in mesma_linha
    )


def _hora_valida(hora: str) -> bool:
    """Confere que HH:MM é uma hora real — PDF errado já trouxe '25:70'."""
    h, m = hora.split(":")
    return int(h) <= 23 and int(m) <= 59


def _encontrar_nota_adjacente(
    palavra_hora: dict,
    todas_palavras: list[dict],
    divisao_x: float | None,
    lado: str | None,
    max_schedule_y: float | None,
) -> str | None:
    """Encontra nota adjacente a um horário no PDF (à direita, mesma linha)."""
    hora_x1 = palavra_hora["x1"]
    hora_top = palavra_hora["top"]

    # Próximo horário à direita na mesma linha: nota depois dele é dele, não desta
    next_time_x = float("inf")
    for p in todas_palavras:
        if p is palavra_hora:
            continue
        if abs(p["top"] - hora_top) > PDF_NOTE_Y_TOLERANCE:
            continue
        if not _RE_HORA.match(p["text"]):
            continue
        if p["x0"] <= hora_x1:
            continue
        if divisao_x and lado == "esquerdo" and p["x0"] > divisao_x:
            continue
        if p["x0"] < next_time_x:
            next_time_x = p["x0"]

    candidatos = []
    for p in todas_palavras:
        if p is palavra_hora:
            continue
        if abs(p["top"] - hora_top) > PDF_NOTE_Y_TOLERANCE:
            continue
        # Descarta candidatos abaixo do quadro (região da legenda)
        if max_schedule_y and p["top"] > max_schedule_y + 10:
            continue
        gap = p["x0"] - hora_x1
        if gap < 0 or gap > PDF_NOTE_X_MAX_DISTANCE:
            continue
        if p["x0"] >= next_time_x:
            continue
        # Descarta candidatos do outro lado do PDF
        if divisao_x and lado == "esquerdo" and p["x0"] > divisao_x:
            continue
        if divisao_x and lado == "direito" and p["x1"] < divisao_x:
            continue
        if _RE_HORA.match(p["text"]):
            continue
        if p["text"].upper() in NOTE_IGNORE_WORDS:
            continue
        candidatos.append(p)

    if not candidatos:
        return None

    candidatos.sort(key=lambda p: p["x0"])
    nota = " ".join(c["text"] for c in candidatos).strip()
    return nota if nota else None


def _avisar_anomalias(
    horarios: list[HorarioScrapedData], rota_data: RotaScrapedData, logger
) -> None:
    """Loga suspeitas de coluna trocada. Só avisa, não descarta nada."""
    numero = rota_data.get("numero", "?")

    by_obs: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for h in horarios:
        obs = h.get("observacao") or "unknown"
        if h["dia_semana"] < 5:
            by_obs[obs]["seg_sex"] += 1
        elif h["dia_semana"] == 5:
            by_obs[obs]["sabado"] += 1
        else:
            by_obs[obs]["domingo"] += 1

    for obs, counts in by_obs.items():
        seg = counts.get("seg_sex", 0)
        sab = counts.get("sabado", 0)

        if seg == 0 and sab > 0:
            logger.warning(
                f"Route {numero} ANOMALY: '{obs}' has 0 weekday but {sab} Saturday "
                f"schedules. Possible column misclassification."
            )

        if sab > seg > 0 and sab > seg * 1.5:
            logger.warning(
                f"Route {numero} ANOMALY: '{obs}' has {seg} weekday but {sab} Saturday "
                f"schedules. Saturday count is suspiciously high."
            )


def _avisar_pdf_duplicado(numero: str, rota_hash: str, hashes: dict[str, str], logger) -> None:
    """Avisa quando duas rotas apontam para PDFs de conteúdo idêntico."""
    for outro_numero, outro_hash in hashes.items():
        if outro_hash == rota_hash and outro_numero != numero:
            logger.warning(
                f"PDF DUPLICADO: rota {numero} tem conteúdo idêntico à rota "
                f"{outro_numero} (hash: {rota_hash[:16]}...)"
            )
            break
