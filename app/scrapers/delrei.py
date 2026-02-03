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

import httpx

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
    PDF_NOTE_Y_TOLERANCE,
    PDF_NOTE_X_MAX_DISTANCE,
    NOTE_IGNORE_WORDS,
    FOOTER_MARKERS,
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

    async def _download_pdf(self, pdf_url: str) -> bytes:
        """Download a PDF and return raw bytes."""
        self.logger.info(f"Downloading PDF: {pdf_url}")
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(pdf_url)
            response.raise_for_status()
            return response.content

    async def _parse_pdf_horarios(self, pdf_url: str, rota_data: RotaScrapedData) -> list[HorarioScrapedData]:
        """Download and parse a PDF schedule (legacy wrapper)."""
        pdf_bytes = await self._download_pdf(pdf_url)
        return await self._parse_pdf_horarios_from_bytes(pdf_bytes, rota_data)

    async def _parse_pdf_horarios_from_bytes(self, pdf_bytes: bytes, rota_data: RotaScrapedData) -> list[HorarioScrapedData]:
        """Parse a PDF schedule from bytes using pdfplumber with dynamic column detection."""
        import pdfplumber

        horarios = []

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
            tmp.write(pdf_bytes)
            tmp.flush()

            with pdfplumber.open(tmp.name) as pdf:
                if not pdf.pages:
                    return []

                pagina = pdf.pages[0]
                largura_pagina = pagina.width
                centro_x = largura_pagina / 2

                # Use stricter x_tolerance to avoid merging close words
                palavras = pagina.extract_words(x_tolerance=PDF_WORD_X_TOLERANCE)

                # First, detect column boundaries to check if this is a valid schedule PDF
                colunas = self._detectar_colunas(palavras, centro_x)

                if not colunas:
                    self.logger.warning(f"Route {rota_data['numero']}: Could not detect column headers (may be announcement PDF)")
                    # Don't update route info for invalid PDFs
                    return []

                # Extract route info from PDF (only if we have valid columns)
                pdf_info = self._extract_info_from_pdf(palavras, rota_data["numero"])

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
                    # Process observations through Gemini if available
                    rota_data["observacoes"] = await self._processar_observacoes_gemini(
                        pdf_info["observacoes"], rota_data["numero"]
                    )

                self.logger.info(f"Route {rota_data['numero']}: {pdf_info}")

                # Map columns to day ranges
                # 0=Mon, 1=Tue, 2=Wed, 3=Thu, 4=Fri, 5=Sat, 6=Sun
                dias_uteis = [0, 1, 2, 3, 4]
                sabado = [5]
                domingo_feriado = [6]

                # Two-pass: build index of non-time words for note detection
                notas_index = self._build_notas_index(palavras)

                for p in palavras:
                    texto = p['text']
                    x_pos = p['x0']

                    # Check if it's a time (HH:MM)
                    if re.match(r'^\d{2}:\d{2}$', texto):
                        hora = texto

                        # Determine which column this time belongs to
                        coluna = self._classificar_coluna(x_pos, colunas, centro_x)

                        if coluna is None:
                            continue

                        # Map column to days and observation
                        if coluna['lado'] == 'esquerdo':
                            default_obs = 'Saída da Cidade'
                            if rota_data.get('origem'):
                                default_obs = f"Saída de {rota_data['origem']}"
                            obs = coluna.get('obs', default_obs)
                        else:
                            default_obs = 'Saída do Trevo'
                            if rota_data.get('destino'):
                                default_obs = f"Saída de {rota_data['destino']}"
                            obs = coluna.get('obs', default_obs)

                        if coluna['tipo'] == 'seg_sex':
                            dias = dias_uteis
                        elif coluna['tipo'] == 'sabado':
                            dias = sabado
                        else:  # domingo_feriado
                            dias = domingo_feriado

                        # Find inline note for this time
                        nota = self._find_nota_for_time(p, notas_index)

                        # Add schedule for each day in the range
                        for dia in dias:
                            horario: HorarioScrapedData = {
                                "dia_semana": dia,
                                "hora": hora,
                                "observacao": obs,
                                "nota": nota,
                            }
                            if self.validate_horario(dict(horario)):
                                if horario not in horarios:
                                    horarios.append(horario)

        # Sort by day and time
        horarios.sort(key=lambda h: (h["dia_semana"], h["hora"]))

        self.logger.info(f"Route {rota_data.get('numero')}: Extracted {len(horarios)} schedules")
        return horarios

    def _detectar_colunas(self, palavras: list, centro_x: float) -> list[dict]:
        """
        Detect column boundaries dynamically from PDF headers.

        Returns a list of column definitions with:
        - lado: 'esquerdo' or 'direito'
        - tipo: 'seg_sex', 'sabado', or 'domingo_feriado'
        - x_min: left boundary
        - x_max: right boundary
        - obs: observation text (Saída da Cidade, etc.)
        """
        cabecalhos = self._extrair_posicoes_headers(palavras)

        # If we couldn't find headers, return empty
        if not cabecalhos['seg_sex'] and not cabecalhos['sabado'] and not cabecalhos['domingo']:
            return []

        return self._construir_definicoes_colunas(cabecalhos, centro_x)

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

    def _construir_definicoes_colunas(self, cabecalhos: dict, centro_x: float) -> list[dict]:
        """Build column definitions from header positions."""
        colunas = []

        # Check if we have paired headers (indicating two sides)
        has_pairs = (
            len(cabecalhos['seg_sex']) >= 2 or
            len(cabecalhos['sabado']) >= 2 or
            len(cabecalhos['domingo']) >= 2
        )

        if has_pairs:
            # Sort all positions for each type
            seg_sorted = sorted(cabecalhos['seg_sex'])
            sab_sorted = sorted(cabecalhos['sabado'])
            dom_sorted = sorted(cabecalhos['domingo'])

            # Take first occurrence as left, second as right
            seg_esq = [seg_sorted[0]] if seg_sorted else []
            seg_dir = [seg_sorted[1]] if len(seg_sorted) > 1 else []

            sab_esq = [sab_sorted[0]] if sab_sorted else []
            sab_dir = [sab_sorted[1]] if len(sab_sorted) > 1 else []

            dom_esq = [dom_sorted[0]] if dom_sorted else []
            dom_dir = [dom_sorted[1]] if len(dom_sorted) > 1 else []
        else:
            # Single set of headers - use center-based splitting
            seg_esq = [x for x in cabecalhos['seg_sex'] if x < centro_x]
            sab_esq = [x for x in cabecalhos['sabado'] if x < centro_x]
            dom_esq = [x for x in cabecalhos['domingo'] if x < centro_x]

            seg_dir = [x for x in cabecalhos['seg_sex'] if x >= centro_x]
            sab_dir = [x for x in cabecalhos['sabado'] if x >= centro_x]
            dom_dir = [x for x in cabecalhos['domingo'] if x >= centro_x]

        # Build column definitions for left side
        if seg_esq or sab_esq or dom_esq:
            posicoes_esq = sorted([
                ('seg_sex', min(seg_esq) if seg_esq else None),
                ('sabado', min(sab_esq) if sab_esq else None),
                ('domingo', min(dom_esq) if dom_esq else None),
            ], key=lambda x: x[1] if x[1] is not None else 9999)

            for i, (tipo, x) in enumerate(posicoes_esq):
                if x is None: continue
                # Next position is the boundary
                if i + 1 < len(posicoes_esq) and posicoes_esq[i + 1][1] is not None:
                    x_max = posicoes_esq[i + 1][1]
                else:
                    x_max = centro_x

                colunas.append({
                    'lado': 'esquerdo',
                    'tipo': tipo,
                    'x_min': 0 if i == 0 else posicoes_esq[i - 1][1] if posicoes_esq[i - 1][1] else 0,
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
                if i + 1 < len(posicoes_dir) and posicoes_dir[i + 1][1] is not None:
                    x_max = posicoes_dir[i + 1][1]
                else:
                    x_max = 9999

                colunas.append({
                    'lado': 'direito',
                    'tipo': tipo,
                    'x_min': centro_x if i == 0 else posicoes_dir[i - 1][1] if posicoes_dir[i - 1][1] else centro_x,
                    'x_max': x_max,
                    'x_centro': x,
                })

        return colunas

    def _classificar_coluna(self, x_pos: float, colunas: list[dict], centro_x: float) -> dict | None:
        """
        Classify a position to the closest column.

        Returns the column definition that best matches the x position.
        """
        if not colunas:
            return None

        # First determine which side
        lado = 'esquerdo' if x_pos < centro_x else 'direito'

        # Filter columns for this side
        colunas_lado = [c for c in colunas if c['lado'] == lado]

        if not colunas_lado:
            return None

        # Find the column whose center is closest to x_pos
        melhor = None
        menor_dist = float('inf')

        for col in colunas_lado:
            dist = abs(x_pos - col['x_centro'])
            if dist < menor_dist:
                menor_dist = dist
                melhor = col

        return melhor

    def _build_notas_index(self, palavras: list) -> dict[int, list[dict]]:
        """
        Build an index of candidate note words grouped by Y-position bucket.

        Returns a dict mapping Y-bucket (int) to list of word dicts.
        Only includes words that are NOT times, NOT headers, and NOT pure numbers.
        """
        ignore_upper = {w.upper() for w in NOTE_IGNORE_WORDS}
        index: dict[int, list[dict]] = {}

        for p in palavras:
            texto = p['text']
            # Skip times (HH:MM), pure numbers, and single chars
            if re.match(r'^\d{2}:\d{2}$', texto):
                continue
            if re.match(r'^\d+$', texto):
                continue
            if len(texto) <= 1:
                continue
            if texto.upper() in ignore_upper:
                continue

            # Bucket by Y position (rounded to nearest integer)
            y_bucket = int(round(p['top']))
            if y_bucket not in index:
                index[y_bucket] = []
            index[y_bucket].append(p)

        return index

    def _find_nota_for_time(self, time_word: dict, notas_index: dict[int, list[dict]]) -> str | None:
        """
        Find an inline note annotation next to a time word.

        Looks for non-time text to the right of the time, on the same Y line.
        """
        time_y = time_word['top']
        time_x_end = time_word['x1']  # Right edge of the time text

        candidates = []

        # Check nearby Y buckets within tolerance
        y_center = int(round(time_y))
        for y_offset in range(-PDF_NOTE_Y_TOLERANCE, PDF_NOTE_Y_TOLERANCE + 1):
            bucket = y_center + y_offset
            if bucket in notas_index:
                for w in notas_index[bucket]:
                    # Must be to the right of the time
                    if w['x0'] <= time_x_end:
                        continue
                    # Must be within max horizontal distance
                    if w['x0'] - time_x_end > PDF_NOTE_X_MAX_DISTANCE:
                        continue
                    # Must be on same Y line (double-check with float precision)
                    if abs(w['top'] - time_y) > PDF_NOTE_Y_TOLERANCE:
                        continue
                    candidates.append(w)

        if not candidates:
            return None

        # Sort by X position (leftmost first) and join
        candidates.sort(key=lambda w: w['x0'])
        nota_parts = [c['text'] for c in candidates]
        nota = " ".join(nota_parts).strip()

        return nota if nota else None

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

        # Extract raw observations (will be processed by Gemini later)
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
        """
        Extract the legends/observations region from PDF text lines.

        Strategy:
        1. Find where schedule times end (last line containing HH:MM)
        2. Capture all lines after that, up to footer markers (TEL/SITE/WWW/email)
        3. Filter out blacklisted and very short lines
        """
        # Find the last line that contains a time pattern
        last_time_idx = -1
        for i, linha in enumerate(linhas):
            if re.search(r'\d{2}:\d{2}', linha):
                last_time_idx = i

        if last_time_idx < 0:
            return None

        # Collect lines from after the last time to the footer
        legend_lines = []
        for i in range(last_time_idx + 1, len(linhas)):
            linha_clean = linhas[i].strip()
            if not linha_clean or len(linha_clean) < 5:
                continue

            # Stop at footer markers
            linha_upper = linha_clean.upper()
            if any(marker in linha_upper for marker in FOOTER_MARKERS):
                break

            # Skip blacklisted content
            if any(phrase in linha_upper for phrase in OBSERVATION_BLACKLIST):
                continue

            legend_lines.append(linha_clean)

        return "\n".join(legend_lines) if legend_lines else None

    async def _processar_observacoes_gemini(self, texto_bruto: str, numero_rota: str) -> str | None:
        """Process raw observations through Gemini, with fallback to raw text."""
        try:
            from ..services.gemini_service import GeminiService
            gemini = GeminiService()
            result = await gemini.processar_observacoes(texto_bruto)
            if result:
                self.logger.info(f"Route {numero_rota}: Observations processed by Gemini")
                return result
        except Exception as e:
            self.logger.warning(f"Route {numero_rota}: Gemini processing failed ({e}), using raw text")
        return texto_bruto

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
            "hashes": {},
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
                        # Download PDF and compute hash
                        pdf_bytes = await self._download_pdf(pdf_url)
                        content_hash = self.compute_hash(pdf_bytes)

                        # Parse horarios from downloaded bytes
                        horarios = await self._parse_pdf_horarios_from_bytes(pdf_bytes, rota)

                        # Only include route if we found schedules
                        if horarios:
                            result["rotas"].append(rota)
                            result["horarios"][rota["numero"]] = horarios
                            result["hashes"][rota["numero"]] = content_hash

                            if rota.get("nome") and rota["nome"] != f"Linha {rota['numero']}":
                                self.logger.info(f"Route {rota['numero']} name: {rota['nome']}")
                        else:
                            self.logger.warning(f"Skipping route {rota['numero']} (0 schedules found - likely announcement or error)")

                    except Exception as e:
                        error_msg = f"Error scraping PDF for route {rota['numero']}: {e}"
                        self.logger.error(error_msg)
                        result["errors"].append(error_msg)

        except PlaywrightScraperError as e:
            error_msg = f"Error scraping main page: {e}"
            self.logger.error(error_msg)
            result["errors"].append(error_msg)

        result["finished_at"] = datetime.utcnow().isoformat()
        return result
