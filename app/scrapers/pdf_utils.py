"""
Shared PDF schedule parsing utilities.

Contains column detection, classification, and validation functions
used by both DelRei and DKN scrapers for parsing PDF schedules.
"""
import re
from collections import defaultdict


def extrair_posicoes_headers(palavras: list[dict]) -> dict[str, list[float]]:
    """Find header keywords with compound header handling.

    Groups words into lines and processes each header line to avoid
    double-counting compound headers like "SEGUNDA À SEXTA-FEIRA".
    """
    cabecalhos: dict[str, list[float]] = {
        'seg_sex': [],
        'sabado': [],
        'domingo': [],
    }

    # Group words into lines by Y position
    palavras_sorted = sorted(palavras, key=lambda w: (w['top'], w['x0']))
    linhas: list[list[dict]] = []
    linha_atual: list[dict] = []
    ultimo_top = None

    for p in palavras_sorted:
        if ultimo_top is None or abs(p['top'] - ultimo_top) < 8:
            linha_atual.append(p)
        else:
            if linha_atual:
                linhas.append(linha_atual)
            linha_atual = [p]
        ultimo_top = p['top']
    if linha_atual:
        linhas.append(linha_atual)

    for linha_words in linhas:
        textos_upper = [w['text'].upper() for w in linha_words]

        # Only process lines that look like schedule headers
        has_day_keyword = any(
            t in textos_upper
            for t in ['SEGUNDA', 'SEGUNDA,', 'SEG', 'SÁBADO', 'SABADO', 'SAB',
                      'SEXTA-FEIRA', 'SEXTA-FEIRAS']
        )
        if not has_day_keyword:
            continue

        # Process words, consuming compound headers
        # Only match words that are uppercase in the original PDF (skip legend text)
        consumed: set[int] = set()
        for i, w in enumerate(linha_words):
            if i in consumed:
                continue
            if w['text'] != w['text'].upper():
                continue
            t = w['text'].upper()

            if t in ['SEGUNDA', 'SEGUNDA,', 'SEG']:
                cabecalhos['seg_sex'].append(w['x0'])
                consumed.add(i)
                # Consume "À SEXTA-FEIRA" etc.
                for j in range(i + 1, min(i + 5, len(linha_words))):
                    tj = linha_words[j]['text'].upper()
                    if tj in ['À', 'A', 'SEXTA-FEIRA', 'SEXTA-FEIRAS',
                              'SEX', 'SEXTA', 'FEIRA', 'FEIRAS']:
                        consumed.add(j)
                    else:
                        break
            elif t in ['SÁBADO', 'SABADO', 'SAB', 'SÁBADOS']:
                cabecalhos['sabado'].append(w['x0'])
                consumed.add(i)
            elif t in ['DOMINGO', 'DOMINGOS', 'DOM']:
                cabecalhos['domingo'].append(w['x0'])
                consumed.add(i)
                # Consume "E FERIADO"
                for j in range(i + 1, min(i + 3, len(linha_words))):
                    tj = linha_words[j]['text'].upper()
                    if tj in ['E', 'FERIADO', 'FERIADOS']:
                        consumed.add(j)
                    else:
                        break
            elif t in ['SEXTA-FEIRA', 'SEXTA-FEIRAS']:
                # Standalone SEXTA-FEIRA (no SEGUNDA nearby)
                cabecalhos['seg_sex'].append(w['x0'])
                consumed.add(i)

    return cabecalhos


def calcular_divisao_x(cabecalhos: dict, palavras: list, centro_x: float) -> float:
    """Calculate left/right division using header pairs, SAÍDA labels, or header gaps.

    Strategy priority:
    1. Header pairs: when same header type appears twice, split must be between them
    2. SAÍDA labels: midpoint of two SAÍDA words on the same line
    3. Header gap analysis: largest gap near page center
    """
    # Strategy 1: Header pairs constraint
    pair_ranges = []
    for tipo, posicoes in cabecalhos.items():
        if len(posicoes) == 2:
            lo, hi = sorted(posicoes)
            pair_ranges.append((lo, hi))

    if pair_ranges:
        constraint_lo = max(lo for lo, _ in pair_ranges)
        constraint_hi = min(hi for _, hi in pair_ranges)
        if constraint_lo < constraint_hi:
            return (constraint_lo + constraint_hi) / 2

    # Strategy 2: SAÍDA labels
    palavras_sorted = sorted(palavras, key=lambda w: (w['top'], w['x0']))
    linhas: list[list[dict]] = []
    linha_atual: list[dict] = []
    ultimo_top = None
    for p in palavras_sorted:
        if ultimo_top is None or abs(p['top'] - ultimo_top) < 8:
            linha_atual.append(p)
        else:
            if linha_atual:
                linhas.append(linha_atual)
            linha_atual = [p]
        ultimo_top = p['top']
    if linha_atual:
        linhas.append(linha_atual)

    for linha_words in linhas:
        saida_positions = [
            w['x0'] for w in linha_words
            if w['text'].upper() in ['SAÍDA', 'SAIDA']
        ]
        if len(saida_positions) >= 2:
            return (saida_positions[0] + saida_positions[1]) / 2

    # Strategy 3: Header gap analysis (fallback)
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

    max_gap = max(g[0] for g in gaps)
    threshold = max_gap * 0.7
    candidates = [(g, m) for g, m in gaps if g >= threshold]

    best_split = centro_x
    best_dist = float('inf')
    for _, midpoint in candidates:
        dist = abs(midpoint - centro_x)
        if dist < best_dist:
            best_dist = dist
            best_split = midpoint

    return best_split


def construir_definicoes_colunas(cabecalhos: dict, divisao_x: float) -> list[dict]:
    """Build column definitions from header positions using midpoint boundaries."""
    colunas: list[dict] = []

    for lado, filtro in [('esquerdo', lambda x: x < divisao_x),
                          ('direito', lambda x: x >= divisao_x)]:
        headers_lado: list[tuple[str, float]] = []
        for tipo, posicoes in cabecalhos.items():
            filtered = [x for x in posicoes if filtro(x)]
            if filtered:
                headers_lado.append((tipo, min(filtered)))

        if not headers_lado:
            continue

        headers_lado.sort(key=lambda x: x[1])
        lado_min = 0.0 if lado == 'esquerdo' else divisao_x
        lado_max = divisao_x if lado == 'esquerdo' else 9999.0

        for i, (tipo, x) in enumerate(headers_lado):
            if i == 0:
                x_min = lado_min
            else:
                x_min = (headers_lado[i - 1][1] + x) / 2

            if i == len(headers_lado) - 1:
                x_max = lado_max
            else:
                x_max = (x + headers_lado[i + 1][1]) / 2

            colunas.append({
                'lado': lado,
                'tipo': tipo,
                'x_min': x_min,
                'x_max': x_max,
                'x_centro': x,
            })

    return colunas


def detectar_colunas(palavras: list, centro_x: float) -> tuple[list[dict], float]:
    """Detect column boundaries with compound header handling.

    Treats "SEGUNDA À SEXTA-FEIRA" as a single header and
    "DOMINGO E FERIADO" as a single header. Uses SAÍDA labels
    for more reliable left/right division.
    """
    cabecalhos = extrair_posicoes_headers(palavras)

    if not cabecalhos['seg_sex'] and not cabecalhos['sabado'] and not cabecalhos['domingo']:
        return [], centro_x

    divisao_x = calcular_divisao_x(cabecalhos, palavras, centro_x)
    colunas = construir_definicoes_colunas(cabecalhos, divisao_x)

    # Mirror columns to the opposite side if one side has none
    lados = {c['lado'] for c in colunas}
    if len(lados) == 1 and divisao_x != centro_x:
        lado_existente = lados.pop()
        lado_novo = 'direito' if lado_existente == 'esquerdo' else 'esquerdo'
        novo_min = divisao_x if lado_novo == 'direito' else 0.0
        novo_max = 9999.0 if lado_novo == 'direito' else divisao_x
        for col in list(colunas):
            colunas.append({
                'lado': lado_novo,
                'tipo': col['tipo'],
                'x_min': novo_min,
                'x_max': novo_max,
                'x_centro': (novo_min + novo_max) / 2,
            })

    return colunas, divisao_x


def classificar_coluna(x_pos: float, colunas: list[dict], divisao_x: float) -> dict | None:
    """Classify a position to the correct column using boundary ranges."""
    if not colunas:
        return None

    lado = 'esquerdo' if x_pos < divisao_x else 'direito'
    colunas_lado = [c for c in colunas if c['lado'] == lado]
    if not colunas_lado:
        return None

    for col in colunas_lado:
        if col['x_min'] <= x_pos < col['x_max']:
            return col

    return min(colunas_lado, key=lambda c: abs(x_pos - c['x_centro']))


def validar_horarios(horarios: list, rota_data: dict, logger) -> None:
    """Validate scraped schedule data for anomalies. Logs warnings only."""
    numero = rota_data.get('numero', '?')

    by_obs: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for h in horarios:
        obs = h.get('observacao', 'unknown')
        if h['dia_semana'] < 5:
            by_obs[obs]['seg_sex'] += 1
        elif h['dia_semana'] == 5:
            by_obs[obs]['sabado'] += 1
        else:
            by_obs[obs]['domingo'] += 1

    for obs, counts in by_obs.items():
        seg = counts.get('seg_sex', 0)
        sab = counts.get('sabado', 0)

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
