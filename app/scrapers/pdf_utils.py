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
from collections import defaultdict
from collections.abc import Callable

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
_DIAS_POR_TIPO: dict[str, tuple[int, ...]] = {
    "seg_sex": (0, 1, 2, 3, 4),
    "sabado": (5,),
    "domingo": (6,),
}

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


def extrair_posicoes_headers(palavras: list[dict]) -> dict[str, list[float]]:
    """Acha as palavras-chave de cabeçalho, tratando cabeçalho composto.

    Agrupa as palavras em linhas e processa cabeçalho por linha para não contar
    duas vezes um composto como "SEGUNDA À SEXTA-FEIRA".
    """
    cabecalhos: dict[str, list[float]] = {
        "seg_sex": [],
        "sabado": [],
        "domingo": [],
    }

    for linha_words in _agrupar_por_linha(palavras):
        textos_upper = [w["text"].upper() for w in linha_words]

        # Only process lines that look like schedule headers
        has_day_keyword = any(
            t in textos_upper
            for t in [
                "SEGUNDA",
                "SEGUNDA,",
                "SEG",
                "SÁBADO",
                "SABADO",
                "SAB",
                "SEXTA-FEIRA",
                "SEXTA-FEIRAS",
            ]
        )
        if not has_day_keyword:
            continue

        # Process words, consuming compound headers
        # Only match words that are uppercase in the original PDF (skip legend text)
        consumed: set[int] = set()
        for i, w in enumerate(linha_words):
            if i in consumed:
                continue
            if w["text"] != w["text"].upper():
                continue
            t = w["text"].upper()

            if t in ["SEGUNDA", "SEGUNDA,", "SEG"]:
                cabecalhos["seg_sex"].append(w["x0"])
                consumed.add(i)
                # Consume "À SEXTA-FEIRA" etc.
                for j in range(i + 1, min(i + 5, len(linha_words))):
                    tj = linha_words[j]["text"].upper()
                    if tj in [
                        "À",
                        "A",
                        "SEXTA-FEIRA",
                        "SEXTA-FEIRAS",
                        "SEX",
                        "SEXTA",
                        "FEIRA",
                        "FEIRAS",
                    ]:
                        consumed.add(j)
                    else:
                        break
            elif t in ["SÁBADO", "SABADO", "SAB", "SÁBADOS"]:
                cabecalhos["sabado"].append(w["x0"])
                consumed.add(i)
            elif t in ["DOMINGO", "DOMINGOS", "DOM"]:
                cabecalhos["domingo"].append(w["x0"])
                consumed.add(i)
                # Consume "E FERIADO"
                for j in range(i + 1, min(i + 3, len(linha_words))):
                    tj = linha_words[j]["text"].upper()
                    if tj in ["E", "FERIADO", "FERIADOS"]:
                        consumed.add(j)
                    else:
                        break
            elif t in ["SEXTA-FEIRA", "SEXTA-FEIRAS"]:
                # Standalone SEXTA-FEIRA (no SEGUNDA nearby)
                cabecalhos["seg_sex"].append(w["x0"])
                consumed.add(i)

    return cabecalhos


def calcular_divisao_x(cabecalhos: dict, palavras: list, centro_x: float) -> float:
    """Acha o X que separa a coluna da esquerda da coluna da direita.

    Ordem das estratégias:
    1. Par de cabeçalhos: se o mesmo tipo aparece duas vezes, a divisão está entre eles
    2. Rótulos SAÍDA: ponto médio entre dois "SAÍDA" da mesma linha
    3. Maior vão entre cabeçalhos perto do centro da página
    """
    # Estratégia 1: Pares de headers iguais (ex: 2x "seg_sex" = um de cada lado)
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

    # Estratégia 2: Rótulos "SAÍDA" (aparecem 2x no PDF, um de cada lado)
    for linha_words in _agrupar_por_linha(palavras):
        saida_positions = [w["x0"] for w in linha_words if w["text"].upper() in ["SAÍDA", "SAIDA"]]
        if len(saida_positions) >= 2:
            return (saida_positions[0] + saida_positions[1]) / 2

    # Estratégia 3 (fallback): Maior gap entre headers próximo ao centro da página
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


def detectar_colunas(palavras: list, centro_x: float) -> tuple[list[dict], float]:
    """Detecta as fronteiras das colunas, tratando cabeçalho composto.

    Lê "SEGUNDA À SEXTA-FEIRA" e "DOMINGO E FERIADO" como um cabeçalho só, e usa
    os rótulos "SAÍDA" para dividir esquerda/direita com mais confiança.
    """
    cabecalhos = extrair_posicoes_headers(palavras)

    if not cabecalhos["seg_sex"] and not cabecalhos["sabado"] and not cabecalhos["domingo"]:
        return [], centro_x

    divisao_x = calcular_divisao_x(cabecalhos, palavras, centro_x)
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
    palavras, centro_x = _palavras_do_pdf(pdf_bytes)
    if not palavras:
        return []

    numero = rota_data.get("numero", "")
    colunas, divisao_x = detectar_colunas(palavras, centro_x)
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
        saida_esquerda=f"Saída de {origem}" if origem else "Saída da Cidade",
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


def _palavras_do_pdf(pdf_bytes: bytes) -> tuple[list[dict], float]:
    """Devolve as palavras de todas as páginas e o centro X da primeira.

    O `top` de cada palavra é deslocado pela altura das páginas anteriores,
    para que a coordenada cresça de forma contínua no PDF inteiro.
    """
    import pdfplumber

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
        tmp.write(pdf_bytes)
        tmp.flush()

        with pdfplumber.open(tmp.name) as pdf:
            if not pdf.pages:
                return [], 0.0

            palavras: list[dict] = []
            offset_y = 0
            for pagina in pdf.pages:
                palavras_pagina = pagina.extract_words(x_tolerance=PDF_WORD_X_TOLERANCE)
                for p in palavras_pagina:
                    p["top"] += offset_y
                    p["bottom"] += offset_y
                palavras.extend(palavras_pagina)
                offset_y += pagina.height

            return palavras, pdf.pages[0].width / 2


def _agrupar_por_linha(palavras: list[dict]) -> list[list[dict]]:
    """Agrupa palavras por posição Y; cada linha sai ordenada da esquerda para a direita.

    A linha continua enquanto a palavra seguinte estiver a menos de 8px da
    anterior — acompanha o desalinhamento leve de sobrescritos e notas.
    """
    if not palavras:
        return []

    linhas: list[list[dict]] = []
    grupo: list[dict] = []
    ultimo_top = None

    for p in sorted(palavras, key=lambda w: (w["top"], w["x0"])):
        if ultimo_top is None or abs(p["top"] - ultimo_top) < _TOLERANCIA_LINHA:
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
) -> list[HorarioScrapedData]:
    """Transforma cada HH:MM do quadro em horários por dia da semana."""
    tops = [p["top"] for p in palavras if _RE_HORA.match(p["text"])]
    # Abaixo do último horário começa a legenda — nota nenhuma vem de lá.
    max_schedule_y = max(tops) if tops else float("inf")

    horarios: list[HorarioScrapedData] = []
    for p in palavras:
        hora = p["text"]
        if not _RE_HORA.match(hora) or not _hora_valida(hora):
            continue

        coluna = classificar_coluna(p["x0"], colunas, divisao_x)
        if coluna is None:
            continue

        obs = saida_esquerda if coluna["lado"] == "esquerdo" else saida_direita
        nota = _encontrar_nota_adjacente(p, palavras, divisao_x, coluna["lado"], max_schedule_y)

        for dia in _DIAS_POR_TIPO.get(coluna["tipo"], (6,)):
            horario: HorarioScrapedData = {"dia_semana": dia, "hora": hora, "observacao": obs}
            if nota:
                horario["nota"] = nota
            if horario not in horarios:
                horarios.append(horario)

    horarios.sort(key=lambda h: (h["dia_semana"], h["hora"]))
    return horarios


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
