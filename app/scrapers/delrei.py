"""
Scraper for Viação Del Rei.
Website: https://viacaodelrei.com.br/linhas/

Structure:
- Lines are displayed in Elementor flip boxes
- Each flip box has a title like "LINHA: XXX"
- Clicking the flip box opens a PDF with the schedule
- PDFs are at: https://viacaodelrei.com.br/linha/XXX.pdf

PDF Structure:
- Left side: Saída da Cidade (departure from city)
- Right side: Saída do Trevo (departure from junction)
- Each side has 3 columns: Seg a Sex, Sábado, Dom e Fer
"""
import re
import tempfile
from typing import Any
from ..custom_types import ScrapeResult, RotaScrapedData, HorarioScrapedData
from urllib.parse import urljoin

import asyncio

import httpx

from ..config import get_settings
from .playwright_base import PlaywrightBaseScraper, PlaywrightScraperError
from .constants import (
    PDF_COLUMN_X_TOLERANCE,
    PDF_LINE_Y_TOLERANCE,
    PDF_WORD_X_TOLERANCE,
    HEADER_SEG_SEX,
    HEADER_SABADO,
    HEADER_DOMINGO,
    LABEL_SAIDA,
    SKIP_LINE_TERMS,
    OBSERVATION_BLACKLIST,
    FOOTER_MARKERS,
    PDF_NOTE_X_MAX_DISTANCE,
    PDF_NOTE_Y_TOLERANCE,
    NOTE_IGNORE_WORDS,
)


class DelReiScraper(PlaywrightBaseScraper):
    """
    Scraper for Viação Del Rei bus company.

    The website uses WordPress with Elementor.
    - Routes are displayed in flip boxes
    - Schedules are in PDF files with positional columns
    """

    # Terms that indicate announcements (not actual routes) - Moved to constants.py

    def _is_announcement(self, text: str) -> bool:
        """Check if text looks like an announcement rather than a route."""
        text_lower = text.lower()
        return any(term in text_lower for term in SKIP_LINE_TERMS)

    def get_wait_selector(self) -> str:
        """Wait for flip boxes to load."""
        return ".wpr-flip-box-title, .elementor-widget-wpr-flip-box"

    def get_horarios_wait_selector(self) -> str | None:
        """Not used - schedules are in PDFs."""
        return None

    async def parse_rotas(self, html: str) -> list[RotaScrapedData]:
        """
        Parse routes from Del Rei's lines page.

        Routes are in Elementor flip boxes with structure:
        - Front: <h3 class="wpr-flip-box-title">LINHA: XXX</h3>
        - Back: <a class="wpr-flip-box-link" href=".../linha/XXX.pdf">
        """
        soup = self.parse_html(html)
        rotas: list[RotaScrapedData] = []

        # Find all flip box widgets
        flip_boxes = soup.select(".elementor-widget-wpr-flip-box")

        for box in flip_boxes:
            # Get the title from the front of the flip box
            title_elem = box.select_one(".wpr-flip-box-front .wpr-flip-box-title")
            if not title_elem:
                continue

            title_text = title_elem.get_text(strip=True)

            # Skip announcements
            if self._is_announcement(title_text):
                self.logger.info(f"Skipping announcement: {title_text}")
                continue

            # Extract line number from title like "LINHA: 100" or "LINHA: 101"
            match = re.search(r'LINHA[:\s]*(\d+)', title_text, re.IGNORECASE)
            if not match:
                continue

            numero = match.group(1)

            # Get the PDF link from the back of the flip box
            link_elem = box.select_one(".wpr-flip-box-back a.wpr-flip-box-link")
            pdf_url = None
            if link_elem and link_elem.get("href"):
                pdf_url = urljoin(self.base_url, str(link_elem["href"]))

            # If no link in back, construct the PDF URL
            if not pdf_url:
                pdf_url = f"https://viacaodelrei.com.br/linha/{numero}.pdf"

            rota: RotaScrapedData = {
                "numero": numero,
                "nome": f"Linha {numero}",  # Will be updated from PDF if possible
                "origem": None,
                "destino": None,
                "tipo": None, # Removed hardcoded 'intermunicipal'
                "url": pdf_url,
            }

            # Avoid duplicates
            if not any(r["numero"] == numero for r in rotas):
                if self.validate_rota(dict(rota)):
                    rotas.append(rota)
                    self.logger.info(f"Found route: {numero} -> {pdf_url}")

        # Sort by line number
        rotas.sort(key=lambda r: int(r["numero"]))

        self.logger.info(f"Total routes found: {len(rotas)}")
        return rotas

    async def parse_horarios(self, html: str, rota_data: RotaScrapedData) -> list[HorarioScrapedData]:
        """
        Parse schedules from a PDF file.

        This method is called with html=None for PDF routes.
        Instead, we download and parse the PDF.
        """
        pdf_url = rota_data.get("url")
        if not pdf_url or not pdf_url.endswith(".pdf"):
            self.logger.warning(f"No PDF URL for route {rota_data.get('numero')}")
            return []

        try:
            return await self._parse_pdf_horarios(pdf_url, rota_data)
        except Exception as e:
            self.logger.error(f"Error parsing PDF {pdf_url}: {e}")
            return []

    async def _parse_pdf_horarios(self, pdf_url: str, rota_data: RotaScrapedData) -> list[HorarioScrapedData]:
        """Download and parse a PDF schedule using pdfplumber with dynamic column detection."""
        import pdfplumber

        self.logger.info(f"Downloading PDF: {pdf_url}")

        # Download the PDF with proper headers and retry
        settings = get_settings()
        headers = {
            "User-Agent": settings.scraper_user_agent,
            "Accept": "application/pdf,*/*",
            "Accept-Language": "pt-BR,pt;q=0.9",
        }
        pdf_bytes = None
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=30, headers=headers) as client:
                    response = await client.get(pdf_url)
                    response.raise_for_status()
                    pdf_bytes = response.content
                    break
            except (httpx.TimeoutException, httpx.HTTPStatusError, httpx.ConnectError) as e:
                if attempt < 2:
                    delay = 2 ** attempt + 1
                    self.logger.warning(f"PDF download attempt {attempt + 1} failed for {pdf_url}: {e}, retrying in {delay}s")
                    await asyncio.sleep(delay)
                else:
                    raise

        horarios = []

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
            tmp.write(pdf_bytes)
            tmp.flush()

            with pdfplumber.open(tmp.name) as pdf:
                if not pdf.pages:
                    return []

                # Use first page for layout reference
                largura_pagina = pdf.pages[0].width
                centro_x = largura_pagina / 2

                # Collect words from ALL pages with Y offset to keep
                # coordinates monotonically increasing across pages
                todas_palavras = []
                page_y_offset = 0
                for pagina in pdf.pages:
                    palavras_pagina = pagina.extract_words(x_tolerance=PDF_WORD_X_TOLERANCE)
                    for p in palavras_pagina:
                        p['top'] += page_y_offset
                        p['bottom'] += page_y_offset
                    todas_palavras.extend(palavras_pagina)
                    page_y_offset += pagina.height

                self.logger.info(f"Route {rota_data['numero']}: {len(pdf.pages)} page(s), {len(todas_palavras)} words")

                # First, detect column boundaries to check if this is a valid schedule PDF
                colunas, divisao_x = self._detectar_colunas(todas_palavras, centro_x)

                if not colunas:
                    self.logger.warning(f"Route {rota_data['numero']}: Could not detect column headers (may be announcement PDF)")
                    # Don't update route info for invalid PDFs
                    return []

                # Extract route info from PDF (only if we have valid columns)
                pdf_info = self._extract_info_from_pdf(todas_palavras, rota_data["numero"])

                # Only update route data if we got valid info
                if pdf_info["nome"] and not self._is_skip_line(pdf_info["nome"]):
                    rota_data["nome"] = pdf_info["nome"]
                if pdf_info["origem"]:
                    rota_data["origem"] = pdf_info["origem"]
                if pdf_info["destino"]:
                    rota_data["destino"] = pdf_info["destino"]
                if pdf_info["descricao"]:
                    rota_data["descricao"] = pdf_info["descricao"]
                if pdf_info["observacoes"]:
                    rota_data["observacoes"] = pdf_info["observacoes"]

                self.logger.info(f"Route {rota_data['numero']}: {pdf_info}")

                # Map columns to day ranges
                # 0=Mon, 1=Tue, 2=Wed, 3=Thu, 4=Fri, 5=Sat, 6=Sun
                dias_uteis = [0, 1, 2, 3, 4]
                sabado = [5]
                domingo_feriado = [6]

                for p in todas_palavras:
                    texto = p['text']
                    x_pos = p['x0']

                    # Check if it's a time (HH:MM)
                    if re.match(r'^\d{2}:\d{2}$', texto):
                        hora = texto

                        # Determine which column this time belongs to
                        coluna = self._classificar_coluna(x_pos, colunas, divisao_x)

                        if coluna is None:
                            continue

                        # Map column to days and observation
                        if coluna['lado'] == 'esquerdo':
                            default_obs = 'Saída da Cidade'
                            # Try to be more specific if possible
                            if rota_data.get('origem'):
                                default_obs = f"Saída de {rota_data['origem']}"

                            obs = coluna.get('obs', default_obs)
                        else:
                            default_obs = 'Saída do Trevo'
                            # Try to be more specific if possible
                            if rota_data.get('destino'):
                                default_obs = f"Saída de {rota_data['destino']}"

                            obs = coluna.get('obs', default_obs)

                        if coluna['tipo'] == 'seg_sex':
                            dias = dias_uteis
                        elif coluna['tipo'] == 'sabado':
                            dias = sabado
                        else:  # domingo_feriado
                            dias = domingo_feriado

                        # Check for annotation adjacent to this time
                        nota = self._encontrar_nota_adjacente(p, todas_palavras)

                        # Add schedule for each day in the range
                        for dia in dias:
                            horario: HorarioScrapedData = {
                                "dia_semana": dia,
                                "hora": hora,
                                "observacao": obs,
                            }
                            if nota:
                                horario["nota"] = nota
                            if self.validate_horario(dict(horario)):
                                if horario not in horarios:
                                    horarios.append(horario)

        # Sort by day and time
        horarios.sort(key=lambda h: (h["dia_semana"], h["hora"]))

        self.logger.info(f"Route {rota_data.get('numero')}: Extracted {len(horarios)} schedules")
        self._validar_horarios(horarios, rota_data)
        return horarios

    def _encontrar_nota_adjacente(self, palavra_hora: dict, todas_palavras: list) -> str | None:
        """
        Find annotation text adjacent to a time word in the PDF.

        Looks for non-time, non-header words to the right of the time word
        on the same Y line. Returns the concatenated annotation text, or None.
        """
        hora_x1 = palavra_hora['x1']  # right edge of time word
        hora_top = palavra_hora['top']

        candidatos = []
        for p in todas_palavras:
            if p is palavra_hora:
                continue
            if abs(p['top'] - hora_top) > PDF_NOTE_Y_TOLERANCE:
                continue
            gap = p['x0'] - hora_x1
            if gap < 0 or gap > PDF_NOTE_X_MAX_DISTANCE:
                continue
            if re.match(r'^\d{2}:\d{2}$', p['text']):
                continue
            # Skip known header/label words
            if p['text'].upper() in NOTE_IGNORE_WORDS:
                continue
            candidatos.append(p)

        if not candidatos:
            return None

        candidatos.sort(key=lambda p: p['x0'])
        nota = " ".join(c['text'] for c in candidatos).strip()
        return nota if nota else None

    def _validar_horarios(self, horarios: list[HorarioScrapedData], rota_data: RotaScrapedData) -> None:
        """Validate scraped schedule data for anomalies. Logs warnings only."""
        from collections import defaultdict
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
                self.logger.warning(
                    f"Route {numero} ANOMALY: '{obs}' has 0 weekday but {sab} Saturday "
                    f"schedules. Possible column misclassification."
                )

            if sab > seg > 0 and sab > seg * 1.5:
                self.logger.warning(
                    f"Route {numero} ANOMALY: '{obs}' has {seg} weekday but {sab} Saturday "
                    f"schedules. Saturday count is suspiciously high."
                )

    def _detectar_colunas(self, palavras: list, centro_x: float) -> tuple[list[dict], float]:
        """
        Detect column boundaries dynamically from PDF headers.

        Returns a tuple of (columns, divisao_x) where:
        - columns: list of column definitions with lado, tipo, x_min, x_max, x_centro
        - divisao_x: the x coordinate used to split left/right sides
        """
        cabecalhos = self._extrair_posicoes_headers(palavras)

        # If we couldn't find headers, return empty
        if not cabecalhos['seg_sex'] and not cabecalhos['sabado'] and not cabecalhos['domingo']:
            return [], centro_x

        colunas = self._construir_definicoes_colunas(cabecalhos, centro_x)
        divisao_x = self._calcular_divisao_x(cabecalhos, centro_x)
        return colunas, divisao_x

    def _extrair_posicoes_headers(self, palavras: list) -> dict[str, list[float]]:
        """Find header keywords and their positions."""
        cabecalhos: dict[str, list[float]] = {
            'seg_sex': [],
            'sabado': [],
            'domingo': [],
        }

        for p in palavras:
            texto = p['text'].upper()
            x = p['x0']

            # Detect day type headers
            if texto in HEADER_SEG_SEX:
                cabecalhos['seg_sex'].append(x)
            elif texto in HEADER_SABADO:
                cabecalhos['sabado'].append(x)
            elif texto in HEADER_DOMINGO:
                cabecalhos['domingo'].append(x)
            # Check for "SEXTA-FEIRA" without "SEGUNDA" nearby
            elif texto in ['SEXTA-FEIRA', 'SEXTA-FEIRAS'] and x not in cabecalhos['seg_sex']:
                palavras_proximas = [
                    pw for pw in palavras
                    if abs(pw['x0'] - x) < PDF_COLUMN_X_TOLERANCE and abs(pw['top'] - p['top']) < PDF_LINE_Y_TOLERANCE
                ]
                tem_segunda = any(
                    pw['text'].upper() in HEADER_SEG_SEX
                    for pw in palavras_proximas
                )
                if not tem_segunda:
                    cabecalhos['seg_sex'].append(x)

        return cabecalhos

    def _calcular_divisao_x(self, cabecalhos: dict, centro_x: float) -> float:
        """Calculate the x-coordinate that divides left/right sides.

        Finds gaps between sorted header positions and prefers the gap
        closest to the page center. This prevents intra-side gaps (e.g.,
        between SEGUNDA and SÁBADO on the same side) from being chosen
        over the actual left-right split.

        Falls back to page center if not enough headers.
        """
        todas_posicoes = []
        for positions in cabecalhos.values():
            todas_posicoes.extend(positions)

        if len(todas_posicoes) < 2:
            return centro_x

        todas_posicoes.sort()

        # Collect all gaps with their midpoints
        gaps = []
        for i in range(len(todas_posicoes) - 1):
            gap_size = todas_posicoes[i + 1] - todas_posicoes[i]
            midpoint = (todas_posicoes[i] + todas_posicoes[i + 1]) / 2
            gaps.append((gap_size, midpoint))

        if not gaps:
            return centro_x

        # Find the largest gap
        max_gap = max(g[0] for g in gaps)

        # Among gaps at least 70% as large as the max, prefer the one
        # closest to the page center. This selects the true left-right
        # split even when intra-side gaps are slightly larger.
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

    def _construir_definicoes_colunas(self, cabecalhos: dict, centro_x: float) -> list[dict]:
        """Build column definitions from header positions."""
        colunas = []

        # Calculate the split point between left/right sides using header positions.
        # Page center is unreliable because schedule columns can be offset.
        # Strategy: collect all header x positions, sort them, find the largest gap.
        divisao_x = self._calcular_divisao_x(cabecalhos, centro_x)

        seg_esq = [x for x in cabecalhos['seg_sex'] if x < divisao_x]
        sab_esq = [x for x in cabecalhos['sabado'] if x < divisao_x]
        dom_esq = [x for x in cabecalhos['domingo'] if x < divisao_x]

        seg_dir = [x for x in cabecalhos['seg_sex'] if x >= divisao_x]
        sab_dir = [x for x in cabecalhos['sabado'] if x >= divisao_x]
        dom_dir = [x for x in cabecalhos['domingo'] if x >= divisao_x]

        # Build column definitions for left side
        if seg_esq or sab_esq or dom_esq:
            posicoes_esq = sorted([
                ('seg_sex', min(seg_esq) if seg_esq else None),
                ('sabado', min(sab_esq) if sab_esq else None),
                ('domingo', min(dom_esq) if dom_esq else None),
            ], key=lambda x: x[1] if x[1] is not None else 9999)

            for i, (tipo, x) in enumerate(posicoes_esq):
                if x is None: continue
                # x_max: midpoint to next header (or side boundary)
                if i + 1 < len(posicoes_esq) and posicoes_esq[i + 1][1] is not None:
                    x_max = (x + posicoes_esq[i + 1][1]) / 2
                else:
                    x_max = divisao_x

                # x_min: midpoint from previous header (or 0 for first)
                if i == 0:
                    x_min = 0
                elif posicoes_esq[i - 1][1] is not None:
                    x_min = (posicoes_esq[i - 1][1] + x) / 2
                else:
                    x_min = 0

                colunas.append({
                    'lado': 'esquerdo',
                    'tipo': tipo,
                    'x_min': x_min,
                    'x_max': x_max,
                    'x_centro': x,
                })

        # Build column definitions for right side
        if seg_dir or sab_dir or dom_dir:
            posicoes_dir = sorted([
                ('seg_sex', min(seg_dir) if seg_dir else None),
                ('sabado', min(sab_dir) if sab_dir else None),
                ('domingo', min(dom_dir) if dom_dir else None),
            ], key=lambda x: x[1] if x[1] is not None else 9999)

            for i, (tipo, x) in enumerate(posicoes_dir):
                if x is None: continue
                # x_max: midpoint to next header (or page boundary)
                if i + 1 < len(posicoes_dir) and posicoes_dir[i + 1][1] is not None:
                    x_max = (x + posicoes_dir[i + 1][1]) / 2
                else:
                    x_max = 9999

                # x_min: midpoint from previous header (or divisao_x for first)
                if i == 0:
                    x_min = divisao_x
                elif posicoes_dir[i - 1][1] is not None:
                    x_min = (posicoes_dir[i - 1][1] + x) / 2
                else:
                    x_min = divisao_x

                colunas.append({
                    'lado': 'direito',
                    'tipo': tipo,
                    'x_min': x_min,
                    'x_max': x_max,
                    'x_centro': x,
                })

        return colunas

    def _classificar_coluna(self, x_pos: float, colunas: list[dict], centro_x: float) -> dict | None:
        """
        Classify a position to the correct column using boundary ranges.

        Uses x_min/x_max boundaries first. Falls back to closest-center
        only if no boundary range contains the position.
        """
        if not colunas:
            return None

        # First determine which side
        lado = 'esquerdo' if x_pos < centro_x else 'direito'

        # Filter columns for this side
        colunas_lado = [c for c in colunas if c['lado'] == lado]

        if not colunas_lado:
            return None

        # Primary: find column whose [x_min, x_max) range contains x_pos
        for col in colunas_lado:
            if col['x_min'] <= x_pos < col['x_max']:
                return col

        # Fallback: closest center (handles edge cases where position
        # falls outside all defined boundaries)
        melhor = None
        menor_dist = float('inf')

        for col in colunas_lado:
            dist = abs(x_pos - col['x_centro'])
            if dist < menor_dist:
                menor_dist = dist
                melhor = col

        return melhor

    # Terms that indicate announcement/informational lines - Moved to constants.py

    def _is_skip_line(self, text: str) -> bool:
        """Check if a line should be skipped (announcements, greetings, etc.)."""
        text_lower = text.lower()
        return any(term in text_lower for term in SKIP_LINE_TERMS)

    def _extract_info_from_pdf(self, palavras: list, numero: str) -> dict:
        """
        Extract route information from PDF words.

        Returns dict with:
        - nome: Full route name (e.g., "São João del-Rei - Tiradentes")
        - origem: Starting point
        - destino: Ending point
        - descricao: Route description/itinerary
        """
        info: dict[str, str | None] = {
            "nome": None,
            "origem": None,
            "destino": None,
            "descricao": None,
            "observacoes": None,
        }

        linhas = self._agrupar_palavras_em_linhas(palavras)

        # Extract basic route data (name, origin, destination)
        rota_dados = self._extrair_dados_rota(linhas, numero)
        info.update(rota_dados)

        # Extract observations
        observacoes = self._extrair_observacoes(linhas)
        if observacoes:
             info["observacoes"] = observacoes

        return info

    def _agrupar_palavras_em_linhas(self, palavras: list) -> list[str]:
        """Sort worlds and group them into lines of text."""
        palavras_sorted = sorted(palavras, key=lambda w: (w['top'], w['x0']))
        linhas = []
        linha_atual = []
        ultimo_top = None

        for p in palavras_sorted:
            if ultimo_top is None or abs(p['top'] - ultimo_top) < 8:
                linha_atual.append(p['text'])
            else:
                if linha_atual:
                    linhas.append(" ".join(linha_atual))
                linha_atual = [p['text']]
            ultimo_top = p['top']

        if linha_atual:
            linhas.append(" ".join(linha_atual))
        return linhas

    def _extrair_dados_rota(self, linhas: list[str], numero: str) -> dict[str, str | None]:
        """Identify route name, origin, destination and description."""
        dados: dict[str, str | None] = {
            "nome": None,
            "origem": None,
            "destino": None,
            "descricao": None
        }
        nome_linha = None
        descricao_parts = []
        encontrou_horarios = False

        schedule_terms = [
            'SEG A SEX', 'SEGUNDA', 'SÁBADO', 'SABADO', 'DOMINGO',
            'SAÍDA DA', 'SAIDA DA', 'SAÍDA DO', 'SAIDA DO',
            'LEGENDA', 'FERIADO'
        ]

        # First pass: look specifically for "LINHA XXX" pattern
        for linha in linhas:
            linha_clean = re.sub(r'\s+', ' ', linha).strip()
            match = re.match(r'LINHA\s*(\d+)\s*[-–:]\s*(.+)', linha_clean, re.IGNORECASE)
            if match and match.group(1) == numero:
                nome_linha = match.group(2).strip()
                break

        # Second pass loop
        for linha in linhas:
            linha_upper = linha.upper()
            linha_clean = re.sub(r'\s+', ' ', linha).strip()

            if not linha_clean or self._is_skip_line(linha_clean):
                continue

            if any(term in linha_upper for term in schedule_terms):
                encontrou_horarios = True
                break

            if re.match(r'^[\d:\s]+$', linha_clean):
                encontrou_horarios = True
                break

            if re.match(r'LINHA\s*\d+', linha_clean, re.IGNORECASE):
                continue

            # Route description/itinerary candidates
            if not encontrou_horarios and len(linha_clean) > 3:
                if 'VIA ' in linha_upper:
                    descricao_parts.append(linha_clean)
                elif not nome_linha and ('/' in linha_clean or ' - ' in linha_clean or ' – ' in linha_clean):
                    if not self._is_skip_line(linha_clean):
                        nome_linha = linha_clean

        # Process found name
        if nome_linha:
            # Clean up common patterns and artifacts
            nome_limpo = nome_linha.strip()
            nome_limpo = re.sub(r'\s*LEGENDA:?\s*$', '', nome_limpo, flags=re.IGNORECASE)
            nome_limpo = re.sub(r'\s*\(ATENDIMENTO.*\)$', '', nome_limpo, flags=re.IGNORECASE)
            nome_limpo = nome_limpo.strip()
            nome_limpo = re.sub(r'^\d+\s*[-–]\s*', '', nome_limpo)

            # Check for "ORIGEM/DESTINO - VIA ..." pattern
            match_via = re.match(r'^(.+?)\s*[-–]\s*(VIA\s+.+)$', nome_limpo, re.IGNORECASE)
            if match_via:
                origem_destino = match_via.group(1).strip()
                itinerario = match_via.group(2).strip()
                if itinerario:
                     descricao_parts.insert(0, itinerario)
                nome_limpo = origem_destino

            dados["nome"] = nome_limpo

            # Split logic
            if '/' in nome_limpo:
                parts = nome_limpo.split('/', 1)
                if len(parts) == 2:
                    dados["origem"] = parts[0].strip()
                    dados["destino"] = parts[1].strip()
            else:
                for sep in [' - ', ' – ', ' X ', ' x ']:
                    if sep in nome_limpo:
                        parts = nome_limpo.split(sep, 1)
                        if len(parts) == 2:
                            dados["origem"] = parts[0].strip()
                            dados["destino"] = parts[1].strip()
                            break

        if descricao_parts:
            dados["descricao"] = " | ".join(descricao_parts[:3])

        return dados

    def _extrair_observacoes(self, linhas: list[str]) -> str | None:
        """Extract observations from the legend region of the PDF.

        Uses a two-phase approach:
        1. Keyword-triggered legends BEFORE schedule times (OBS, LEGENDA, etc.)
        2. Region-based: ALL lines AFTER the last schedule time until footer markers
        """
        schedule_terms = [
            'SEG A SEX', 'SEGUNDA', 'SÁBADO', 'SABADO', 'DOMINGO',
            'SAÍDA DA', 'SAIDA DA', 'SAÍDA DO', 'SAIDA DO', 'FERIADO'
        ]

        # Phase 1: Find the last line containing a time (HH:MM)
        last_time_idx = -1
        for i, linha in enumerate(linhas):
            if re.search(r'\d{2}:\d{2}', linha):
                last_time_idx = i

        # Phase 2: Keyword-triggered observations BEFORE schedule times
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
                if any(term in linha_upper for term in schedule_terms):
                    dentro_legenda = False
                    continue
                if re.match(r'^[\d:\s]+$', linha_clean):
                    dentro_legenda = False
                    continue
                conteudo = linha_clean.lstrip(' :.;-').strip()
                if any(phrase in conteudo.upper() for phrase in OBSERVATION_BLACKLIST):
                    continue
                if len(conteudo) > 3:
                    keyword_obs.append(conteudo)
                continue

            match_obs = re.search(
                r'^\s*(OBS|OBSERVA[ÇC][ÃA]O|NOTA|LEGENDAS?|ATEN[ÇC][ÃA]O)[:\.]?\s*(.*)',
                linha_clean, re.IGNORECASE
            )
            if match_obs:
                dentro_legenda = True
                conteudo = match_obs.group(2).strip()
                conteudo = re.sub(r'^[SR][:\.]\s*', '', conteudo, flags=re.IGNORECASE)
                conteudo = re.sub(r'^(ERVA\w*|VA\w*)[:\.]?\s*', '', conteudo, flags=re.IGNORECASE)
                conteudo = conteudo.lstrip(' :.;-').strip()
                if conteudo and len(conteudo) > 3:
                    if not any(phrase in conteudo.upper() for phrase in OBSERVATION_BLACKLIST):
                        keyword_obs.append(conteudo)

        # Phase 3: Region-based — all lines AFTER last time until footer markers
        observacoes = list(keyword_obs)

        if last_time_idx >= 0:
            for i in range(last_time_idx + 1, len(linhas)):
                linha_clean = linhas[i].strip()
                if not linha_clean or len(linha_clean) < 3:
                    continue

                linha_upper = linha_clean.upper()

                # Stop at footer markers (phone, email, website)
                if any(marker in linha_upper for marker in FOOTER_MARKERS):
                    break

                if any(phrase in linha_upper for phrase in OBSERVATION_BLACKLIST):
                    continue

                # Skip pure time lines
                if re.match(r'^[\d:\s]+$', linha_clean):
                    continue

                # Skip schedule header terms (shouldn't appear after times, but safety)
                if any(term in linha_upper for term in schedule_terms):
                    continue

                conteudo = linha_clean.lstrip(' :.;-').strip()
                if len(conteudo) > 3:
                    observacoes.append(conteudo)

        return " | ".join(observacoes) if observacoes else None

    def _extract_nome_from_words(self, palavras: list, numero: str) -> str | None:
        """Try to extract route name from PDF words (legacy method)."""
        info = self._extract_info_from_pdf(palavras, numero)
        return info.get("nome")

    async def scrape_all(self) -> ScrapeResult:
        """
        Override scrape_all to handle PDF-based schedules.
        """
        from datetime import datetime

        result: ScrapeResult = {
            "rotas": [],
            "horarios": {},
            "errors": [],
            "started_at": datetime.utcnow().isoformat(),
        }

        try:
            # Fetch main page to get route list
            html = await self.fetch_page(self.base_url, self.get_wait_selector())
            rotas_raw = await self.parse_rotas(html)
            
            self.logger.info(f"Found {len(rotas_raw)} potential routes/flipboxes")

            # Fetch schedules from PDFs
            for rota in rotas_raw:
                pdf_url = rota.get("url")
                if pdf_url and pdf_url.endswith(".pdf"):
                    try:
                        # Pass empty string for html since we're parsing PDF
                        horarios = await self.parse_horarios("", rota)
                        
                        # Only include route if we found schedules
                        if horarios:
                            result["rotas"].append(rota)
                            result["horarios"][rota["numero"]] = horarios

                            # Update route name if extracted from PDF
                            if rota.get("nome") and rota["nome"] != f"Linha {rota['numero']}":
                                self.logger.info(f"Route {rota['numero']} name: {rota['nome']}")
                        else:
                            self.logger.warning(f"Skipping route {rota['numero']} (0 schedules found - likely announcement or error)")

                    except Exception as e:
                        error_msg = f"Error scraping PDF for route {rota['numero']}: {e}"
                        self.logger.error(error_msg)
                        result["errors"].append(error_msg)

                    # Delay between PDF downloads to avoid rate limiting
                    await asyncio.sleep(2)

        except PlaywrightScraperError as e:
            error_msg = f"Error scraping main page: {e}"
            self.logger.error(error_msg)
            result["errors"].append(error_msg)

        result["finished_at"] = datetime.utcnow().isoformat()
        return result
