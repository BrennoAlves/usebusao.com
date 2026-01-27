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


class DelReiScraper(PlaywrightBaseScraper):
    """
    Scraper for Viação Del Rei bus company.

    The website uses WordPress with Elementor.
    - Routes are displayed in flip boxes
    - Schedules are in PDF files with positional columns
    """

    # Terms that indicate announcements (not actual routes)
    ANNOUNCEMENT_TERMS = [
        'comunicado', 'aviso', 'alteração', 'alteracao',
        'informativo', 'atenção', 'atencao', 'importante',
        'nota', 'observação', 'observacao'
    ]

    def _is_announcement(self, text: str) -> bool:
        """Check if text looks like an announcement rather than a route."""
        text_lower = text.lower()
        return any(term in text_lower for term in self.ANNOUNCEMENT_TERMS)

    def get_wait_selector(self) -> str:
        """Wait for flip boxes to load."""
        return ".wpr-flip-box-title, .elementor-widget-wpr-flip-box"

    def get_horarios_wait_selector(self) -> str:
        """Not used - schedules are in PDFs."""
        return None

    async def parse_rotas(self, html: str) -> list[dict[str, Any]]:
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
                pdf_url = urljoin(self.base_url, link_elem["href"])

            # If no link in back, construct the PDF URL
            if not pdf_url:
                pdf_url = f"https://viacaodelrei.com.br/linha/{numero}.pdf"

            rota = {
                "numero": numero,
                "nome": f"Linha {numero}",  # Will be updated from PDF if possible
                "origem": None,
                "destino": None,
                "tipo": None, # Removed hardcoded 'intermunicipal'
                "url": pdf_url,
            }

            # Avoid duplicates
            if not any(r["numero"] == numero for r in rotas):
                if self.validate_rota(rota):
                    rotas.append(rota)
                    self.logger.info(f"Found route: {numero} -> {pdf_url}")

        # Sort by line number
        rotas.sort(key=lambda r: int(r["numero"]))

        self.logger.info(f"Total routes found: {len(rotas)}")
        return rotas

    async def parse_horarios(self, html: str, rota_data: dict) -> list[dict[str, Any]]:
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

    async def _parse_pdf_horarios(self, pdf_url: str, rota_data: dict) -> list[dict[str, Any]]:
        """Download and parse a PDF schedule using pdfplumber with dynamic column detection."""
        import pdfplumber

        self.logger.info(f"Downloading PDF: {pdf_url}")

        # Download the PDF
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(pdf_url)
            response.raise_for_status()
            pdf_bytes = response.content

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
                palavras = pagina.extract_words(x_tolerance=1)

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
                    rota_data["observacoes"] = pdf_info["observacoes"]

                self.logger.info(f"Route {rota_data['numero']}: {pdf_info}")

                # Map columns to day ranges
                # 0=Mon, 1=Tue, 2=Wed, 3=Thu, 4=Fri, 5=Sat, 6=Sun
                dias_uteis = [0, 1, 2, 3, 4]
                sabado = [5]
                domingo_feriado = [6]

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
                            obs = coluna.get('obs', 'Saída da Cidade')
                        else:
                            obs = coluna.get('obs', 'Saída do Trevo')

                        if coluna['tipo'] == 'seg_sex':
                            dias = dias_uteis
                        elif coluna['tipo'] == 'sabado':
                            dias = sabado
                        else:  # domingo_feriado
                            dias = domingo_feriado

                        # Add schedule for each day in the range
                        for dia in dias:
                            horario = {
                                "dia_semana": dia,
                                "hora": hora,
                                "observacao": obs,
                            }
                            if self.validate_horario(horario):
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
        # Find header keywords and their positions
        cabecalhos: dict[str, list[float]] = {
            'seg_sex': [],  # SEGUNDA, SEG, dias úteis, etc.
            'sabado': [],   # SÁBADO, SAB, etc.
            'domingo': [],  # DOMINGO, DOM, FERIADO, etc.
        }

        # Also detect side labels (SAÍDA DA CIDADE, SAÍDA DO TREVO, etc.)
        obs_esquerdo = None
        obs_direito = None

        for p in palavras:
            texto = p['text'].upper()
            x = p['x0']

            # Detect day type headers - expanded patterns
            # Note: SEGUNDA can appear in "SEGUNDA À SEXTA", "SEGUNDA, QUARTA E SEXTA", etc.
            if texto in ['SEGUNDA', 'SEG', 'SEGUNDA,']:
                cabecalhos['seg_sex'].append(x)
            elif texto in ['SÁBADO', 'SABADO', 'SAB', 'SÁBADOS']:
                cabecalhos['sabado'].append(x)
            elif texto in ['DOMINGO', 'DOM', 'DOMINGOS']:
                cabecalhos['domingo'].append(x)
            # Note: FERIADO is usually paired with DOMINGO ("DOMINGO E FERIADO")
            # so we don't add it separately to avoid duplicate columns
            # Also check for compound words like "SEXTA-FEIRA" which indicates weekdays column
            elif texto in ['SEXTA-FEIRA', 'SEXTA-FEIRAS'] and x not in cabecalhos['seg_sex']:
                # If we see SEXTA-FEIRA without SEGUNDA before it, it's the weekdays column
                # Look backwards to see if SEGUNDA is nearby
                palavras_proximas = [
                    pw for pw in palavras
                    if abs(pw['x0'] - x) < 100 and abs(pw['top'] - p['top']) < 15
                ]
                tem_segunda = any(
                    pw['text'].upper() in ['SEGUNDA', 'SEGUNDA,', 'SEG']
                    for pw in palavras_proximas
                )
                if not tem_segunda:
                    # This might be a standalone weekday indicator
                    cabecalhos['seg_sex'].append(x)

            # Detect side labels
            if texto == 'SAÍDA' or texto == 'SAIDA':
                # Look at surrounding words to determine which side
                pass  # Will handle below

        # If we couldn't find headers, return empty
        if not cabecalhos['seg_sex'] and not cabecalhos['sabado'] and not cabecalhos['domingo']:
            return []

        # Sort and separate by side
        # Strategy: if we have pairs of headers (2x SEGUNDA, 2x SÁBADO, etc.),
        # the first of each pair is left side, second is right side
        # This handles cases where headers are near the center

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
            # Get sorted positions
            posicoes_esq = sorted([
                ('seg_sex', min(seg_esq) if seg_esq else None),
                ('sabado', min(sab_esq) if sab_esq else None),
                ('domingo', min(dom_esq) if dom_esq else None),
            ], key=lambda x: x[1] if x[1] is not None else 9999)

            # Calculate boundaries
            for i, (tipo, x) in enumerate(posicoes_esq):
                if x is None:
                    continue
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
                if x is None:
                    continue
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

    # Terms that indicate announcement/informational lines (not route names)
    SKIP_LINE_TERMS = [
        'prezados', 'prezado', 'usuários', 'usuarios', 'informamos',
        'a partir do dia', 'passará a vigorar', 'passara a vigorar',
        'novo quadro', 'confira as alterações', 'confira as alteracoes',
        'alterações abaixo', 'alteracoes abaixo', 'atenção', 'atencao',
        'comunicado', 'aviso', 'importante', 'informativo',
        'última versão', 'ultima versao', 'versão', 'versao',
        'clique no link', 'clique aqui', 'acesse', 'descontinuada',
        'será descontinuada', 'sera descontinuada',
    ]

    def _is_skip_line(self, text: str) -> bool:
        """Check if a line should be skipped (announcements, greetings, etc.)."""
        text_lower = text.lower()
        return any(term in text_lower for term in self.SKIP_LINE_TERMS)

    def _extract_info_from_pdf(self, palavras: list, numero: str) -> dict:
        """
        Extract route information from PDF words.

        Returns dict with:
        - nome: Full route name (e.g., "São João del-Rei - Tiradentes")
        - origem: Starting point
        - destino: Ending point
        - descricao: Route description/itinerary
        """
        info = {
            "nome": None,
            "origem": None,
            "destino": None,
            "destino": None,
            "descricao": None,
            "observacoes": None,
        }

        # Sort words by vertical position (top) to get lines in order
        palavras_sorted = sorted(palavras, key=lambda w: (w['top'], w['x0']))

        # Group words into lines (words with similar 'top' position)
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

        # Find the route name line (usually contains "LINHA XXX" or the route endpoints)
        nome_linha = None
        descricao_parts = []
        encontrou_horarios = False

        # Terms that indicate we've reached the schedule section
        schedule_terms = [
            'SEG A SEX', 'SEGUNDA', 'SÁBADO', 'SABADO', 'DOMINGO',
            'SAÍDA DA', 'SAIDA DA', 'SAÍDA DO', 'SAIDA DO',
            'LEGENDA', 'FERIADO'
        ]

        # First pass: look specifically for "LINHA XXX" pattern (most reliable)
        for linha in linhas:
            linha_clean = re.sub(r'\s+', ' ', linha).strip()
            match = re.match(r'LINHA\s*(\d+)\s*[-–:]\s*(.+)', linha_clean, re.IGNORECASE)
            if match and match.group(1) == numero:
                nome_linha = match.group(2).strip()
                break

        # Second pass: collect additional info and fallbacks
        for i, linha in enumerate(linhas):
            linha_upper = linha.upper()
            linha_clean = re.sub(r'\s+', ' ', linha).strip()

            # Skip empty lines
            if not linha_clean:
                continue

            # Skip announcement/informational lines
            if self._is_skip_line(linha_clean):
                continue

            # Stop if we hit schedule headers
            if any(term in linha_upper for term in schedule_terms):
                encontrou_horarios = True
                break  # Stop processing entirely

            # Skip time patterns
            if re.match(r'^[\d:\s]+$', linha_clean):
                encontrou_horarios = True
                break

            # Skip if this is the LINHA XXX line we already processed
            if re.match(r'LINHA\s*\d+', linha_clean, re.IGNORECASE):
                continue

            # If we haven't found schedules yet and this looks like a route name or description
            if not encontrou_horarios and len(linha_clean) > 3:
                # Check for VIA pattern first (itinerary info)
                if 'VIA ' in linha_upper:
                    descricao_parts.append(linha_clean)
                # Check if this line contains origin-destination pattern (X - Y or X/Y)
                # Only use as fallback if we didn't find LINHA XXX pattern
                elif not nome_linha and ('/' in linha_clean or ' - ' in linha_clean or ' – ' in linha_clean):
                    # Make sure it's not an announcement
                    if not self._is_skip_line(linha_clean):
                        nome_linha = linha_clean

        # Process the route name to extract origin and destination
        if nome_linha:
            # Clean up common patterns and artifacts
            nome_limpo = nome_linha.strip()

            # Remove common artifacts
            nome_limpo = re.sub(r'\s*LEGENDA:?\s*$', '', nome_limpo, flags=re.IGNORECASE)
            nome_limpo = re.sub(r'\s*\(ATENDIMENTO.*\)$', '', nome_limpo, flags=re.IGNORECASE)
            nome_limpo = nome_limpo.strip()

            # Remove line number prefix if present (e.g., "108 - NAME" -> "NAME")
            nome_limpo = re.sub(r'^\d+\s*[-–]\s*', '', nome_limpo)

            # Check for "ORIGEM/DESTINO - VIA ..." pattern
            match_via = re.match(r'^(.+?)\s*[-–]\s*(VIA\s+.+)$', nome_limpo, re.IGNORECASE)
            if match_via:
                # The first part is origin/destination, second is itinerary
                origem_destino = match_via.group(1).strip()
                itinerario = match_via.group(2).strip()

                # Add itinerary to description
                if itinerario:
                    descricao_parts.insert(0, itinerario)

                nome_limpo = origem_destino

            info["nome"] = nome_limpo

            # Now try to split origin/destination by "/" or " - " or " X "
            # Priority: "/" for ORIGEM/DESTINO pattern
            if '/' in nome_limpo:
                parts = nome_limpo.split('/', 1)
                if len(parts) == 2:
                    info["origem"] = parts[0].strip()
                    info["destino"] = parts[1].strip()
            else:
                # Try other separators
                for sep in [' - ', ' – ', ' X ', ' x ']:
                    if sep in nome_limpo:
                        parts = nome_limpo.split(sep, 1)
                        if len(parts) == 2:
                            info["origem"] = parts[0].strip()
                            info["destino"] = parts[1].strip()
                            break

        # Build description from collected parts
        if descricao_parts:
            info["descricao"] = " | ".join(descricao_parts[:3])  # Limit to 3 parts

        # Look for observation patterns
        observacoes = []
        for linha in linhas:
             linha_clean = linha.strip()
             if not linha_clean or len(linha_clean) < 5: # Ignore very short lines
                 continue

             # Check for OBS/NOTA pattern
             match_obs = re.search(r'^\s*(OBS|OBSERVA[ÇC][ÃA]O|NOTA|LEGENDA|ATEN[ÇC][ÃA]O)[:\.]?\s*(.+)', linha_clean, re.IGNORECASE)
             if match_obs:
                 conteudo = match_obs.group(2).strip()
                 
                 # Advanced cleanup
                 # Remove leading "S:", "R:", etc
                 conteudo = re.sub(r'^[SR][:\.]\s*', '', conteudo, flags=re.IGNORECASE)
                 conteudo = re.sub(r'^(ERVA\w*|VA\w*)[:\.]?\s*', '', conteudo, flags=re.IGNORECASE)
                 
                 # Strip leading punctuation/spaces
                 conteudo = conteudo.lstrip(' :.;-')
                 conteudo = conteudo.strip()
                 
                 # Blacklist phrases (Boilerplate text)
                 blacklist = [
                     "PARA SABER QUAIS OUTRAS LINHAS",
                     "ACESSE O LINK",
                     "CONSULTE OS HORÁRIOS",
                     "LEGENDA:" # If it's just the header without content, it will be short, but if it has content check
                 ]
                 
                 if any(phrase in conteudo.upper() for phrase in blacklist):
                     continue

                 # Filter out short/garbage content
                 if len(conteudo) > 4:
                    observacoes.append(conteudo)
        
        if observacoes:
            info["observacoes"] = " | ".join(observacoes)

        return info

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

        except PlaywrightScraperError as e:
            error_msg = f"Error scraping main page: {e}"
            self.logger.error(error_msg)
            result["errors"].append(error_msg)

        result["finished_at"] = datetime.utcnow().isoformat()
        return result
