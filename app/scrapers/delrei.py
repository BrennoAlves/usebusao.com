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

import asyncio
import re
import tempfile
from urllib.parse import urljoin

import httpx

from ..config import get_settings
from ..custom_types import HorarioScrapedData, RotaScrapedData, ScrapeResult
from .constants import (
    FOOTER_MARKERS,
    HEADER_DOMINGO,
    HEADER_SABADO,
    HEADER_SEG_SEX,
    LABEL_SAIDA,
    OBSERVATION_BLACKLIST,
    PDF_WORD_X_TOLERANCE,
    SKIP_LINE_TERMS,
)
from .pdf_utils import (
    classificar_coluna,
    detectar_colunas,
    validar_horarios,
)
from .playwright_base import PlaywrightBaseScraper, PlaywrightScraperError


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
            match = re.search(r"LINHA[:\s]*(\d+)", title_text, re.IGNORECASE)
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
                "tipo": None,  # Removed hardcoded 'intermunicipal'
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

    async def parse_horarios(
        self, html: str, rota_data: RotaScrapedData
    ) -> list[HorarioScrapedData]:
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
            settings = get_settings()
            return await asyncio.wait_for(
                self._parse_pdf_horarios(pdf_url, rota_data), timeout=settings.pdf_parse_timeout
            )
        except TimeoutError:
            self.logger.warning(
                f"PDF parsing timeout ({settings.pdf_parse_timeout}s) for route {rota_data.get('numero')}: {pdf_url}"
            )
            return []
        except Exception as e:
            self.logger.error(f"Error parsing PDF {pdf_url}: {e}")
            return []

    async def _parse_pdf_horarios(
        self, pdf_url: str, rota_data: RotaScrapedData
    ) -> list[HorarioScrapedData]:
        """Download and parse a PDF schedule using word coordinates with improved header detection."""
        import pdfplumber

        self.logger.info(f"Downloading PDF: {pdf_url}")

        settings = get_settings()
        headers = {
            "User-Agent": settings.scraper_user_agent,
            "Accept": "application/pdf,*/*",
            "Accept-Language": "pt-BR,pt;q=0.9",
        }
        pdf_bytes = None
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(
                    timeout=30, headers=headers, follow_redirects=True
                ) as client:
                    response = await client.get(pdf_url)
                    response.raise_for_status()
                    # Detectar redirects transparentes
                    final_url = str(response.url)
                    if final_url != pdf_url:
                        self.logger.warning(f"PDF redirect detectado: {pdf_url} -> {final_url}")
                    pdf_bytes = response.content
                    break
            except (httpx.TimeoutException, httpx.HTTPStatusError, httpx.ConnectError) as e:
                if attempt < 2:
                    delay = 2**attempt + 1
                    self.logger.warning(
                        f"PDF download attempt {attempt + 1} failed for {pdf_url}: {e}, retrying in {delay}s"
                    )
                    await asyncio.sleep(delay)
                else:
                    raise

        # Save hash of the raw PDF bytes so pipeline can skip unchanged routes.
        rota_numero = str(rota_data.get("numero", "")).strip()
        if rota_numero and pdf_bytes:
            if not hasattr(self, "_pdf_hashes"):
                self._pdf_hashes = {}
            self._pdf_hashes[rota_numero] = self.compute_hash(pdf_bytes)

        horarios: list[HorarioScrapedData] = []

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
            tmp.write(pdf_bytes)
            tmp.flush()

            with pdfplumber.open(tmp.name) as pdf:
                if not pdf.pages:
                    return []

                centro_x = pdf.pages[0].width / 2

                # Collect words from ALL pages
                todas_palavras: list[dict] = []
                page_y_offset = 0
                for pagina in pdf.pages:
                    palavras_pagina = pagina.extract_words(x_tolerance=PDF_WORD_X_TOLERANCE)
                    for p in palavras_pagina:
                        p["top"] += page_y_offset
                        p["bottom"] += page_y_offset
                    todas_palavras.extend(palavras_pagina)
                    page_y_offset += pagina.height

                self.logger.info(
                    f"Route {rota_data['numero']}: {len(pdf.pages)} page(s), {len(todas_palavras)} words"
                )

                # Detect columns with compound header handling
                colunas, divisao_x = self._detectar_colunas(todas_palavras, centro_x)

                if not colunas:
                    self.logger.warning(
                        f"Route {rota_data['numero']}: Could not detect column headers (may be announcement PDF)"
                    )
                    return []

                # Extract route info
                pdf_info = self._extract_info_from_pdf(todas_palavras, rota_data["numero"])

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

                # Build observation labels
                obs_esquerdo = (
                    f"Saída de {rota_data['origem']}"
                    if rota_data.get("origem")
                    else "Saída da Cidade"
                )
                obs_direito = (
                    f"Saída de {rota_data['destino']}"
                    if rota_data.get("destino")
                    else "Saída do Trevo"
                )

                dias_uteis = [0, 1, 2, 3, 4]
                sabado = [5]
                domingo_feriado = [6]

                # Calculate max Y of schedule times to exclude legend region
                schedule_ys = [
                    p["top"] for p in todas_palavras if re.match(r"^\d{2}:\d{2}$", p["text"])
                ]
                max_schedule_y = max(schedule_ys) if schedule_ys else float("inf")

                for p in todas_palavras:
                    if not re.match(r"^\d{2}:\d{2}$", p["text"]):
                        continue

                    hora = p["text"]
                    coluna = self._classificar_coluna(p["x0"], colunas, divisao_x)
                    if coluna is None:
                        continue

                    obs = obs_esquerdo if coluna["lado"] == "esquerdo" else obs_direito

                    if coluna["tipo"] == "seg_sex":
                        dias = dias_uteis
                    elif coluna["tipo"] == "sabado":
                        dias = sabado
                    else:
                        dias = domingo_feriado

                    nota = self._encontrar_nota_adjacente(
                        p, todas_palavras, divisao_x, coluna["lado"], max_schedule_y
                    )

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

        horarios.sort(key=lambda h: (h["dia_semana"], h["hora"]))
        self.logger.info(f"Route {rota_data.get('numero')}: Extracted {len(horarios)} schedules")
        self._validar_horarios(horarios, rota_data)
        return horarios

    def _encontrar_nota_adjacente(
        self,
        palavra_hora: dict,
        todas_palavras: list,
        divisao_x: float | None = None,
        lado: str | None = None,
        max_schedule_y: float | None = None,
    ) -> str | None:
        """Find annotation text adjacent to a time word in the PDF.

        Args:
            palavra_hora: The time word dict with x0, x1, top coordinates
            todas_palavras: All words extracted from the PDF page
            divisao_x: X coordinate dividing left/right sides of the PDF
            lado: Which side this time belongs to ('esquerdo' or 'direito')
            max_schedule_y: Maximum Y coordinate of schedule times (legend starts below)
        """
        hora_x1 = palavra_hora["x1"]
        hora_top = palavra_hora["top"]
        ignore_words = set(
            kw.upper()
            for kw in HEADER_SEG_SEX
            + HEADER_SABADO
            + HEADER_DOMINGO
            + LABEL_SAIDA
            + [
                "DA",
                "DO",
                "DE",
                "E",
                "A",
                "À",
                "CIDADE",
                "TREVO",
                "BAIRRO",
                "FERIADO",
                "FERIADOS",
                "LINHA",
                "HORÁRIO",
                "HORARIO",
                "QUADRO",
                "OBS",
                "OBS.",
                "TEL",
                "TELS",
                "SITE",
                "EMAIL",
                "WWW",
                "LEGENDAS:",
                "LEGENDA:",
                "LEGENDA",
                "LEGENDAS",
            ]
        )

        # Find the X position of the nearest time to the right (same line, same side)
        # to use as a boundary - notes past this point belong to that other time
        next_time_x = float("inf")
        for p in todas_palavras:
            if p is palavra_hora:
                continue
            if abs(p["top"] - hora_top) > 5:
                continue
            if not re.match(r"^\d{2}:\d{2}$", p["text"]):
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
            if abs(p["top"] - hora_top) > 5:
                continue
            # Reject candidates below the schedule area (legend region)
            if max_schedule_y and p["top"] > max_schedule_y + 10:
                continue
            gap = p["x0"] - hora_x1
            if gap < 0 or gap > 80:
                continue
            # Stop before the next time entry on the same line
            if p["x0"] >= next_time_x:
                continue
            # Reject candidates from the other side of the PDF
            if divisao_x and lado == "esquerdo" and p["x0"] > divisao_x:
                continue
            if divisao_x and lado == "direito" and p["x1"] < divisao_x:
                continue
            if re.match(r"^\d{2}:\d{2}$", p["text"]):
                continue
            if p["text"].upper() in ignore_words:
                continue
            candidatos.append(p)

        if not candidatos:
            return None
        candidatos.sort(key=lambda p: p["x0"])
        nota = " ".join(c["text"] for c in candidatos).strip()
        return nota if nota else None

    def _detectar_colunas(self, palavras: list, centro_x: float) -> tuple[list[dict], float]:
        """Detect column boundaries. Delegates to shared pdf_utils."""
        return detectar_colunas(palavras, centro_x)

    def _classificar_coluna(
        self, x_pos: float, colunas: list[dict], divisao_x: float
    ) -> dict | None:
        """Classify a position to the correct column. Delegates to shared pdf_utils."""
        return classificar_coluna(x_pos, colunas, divisao_x)

    def _validar_horarios(
        self, horarios: list[HorarioScrapedData], rota_data: RotaScrapedData
    ) -> None:
        """Validate scraped schedule data. Delegates to shared pdf_utils."""
        validar_horarios(horarios, rota_data, self.logger)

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
        """Group words into lines of text based on Y position.

        Groups words that are within 8 pixels vertically, then sorts
        each group by X position to ensure correct left-to-right order.
        """
        if not palavras:
            return []

        # Sort primarily by Y position
        palavras_sorted = sorted(palavras, key=lambda w: w["top"])

        linhas = []
        grupo_atual: list[dict] = []
        grupo_top = None

        for p in palavras_sorted:
            if grupo_top is None or abs(p["top"] - grupo_top) < 8:
                grupo_atual.append(p)
                if grupo_top is None:
                    grupo_top = p["top"]
            else:
                if grupo_atual:
                    # Sort words in line by X position (left to right)
                    grupo_atual.sort(key=lambda w: w["x0"])
                    linhas.append(" ".join(w["text"] for w in grupo_atual))
                grupo_atual = [p]
                grupo_top = p["top"]

        if grupo_atual:
            grupo_atual.sort(key=lambda w: w["x0"])
            linhas.append(" ".join(w["text"] for w in grupo_atual))

        return linhas

    def _extrair_dados_rota(self, linhas: list[str], numero: str) -> dict[str, str | None]:
        """Identify route name, origin, destination and description."""
        dados: dict[str, str | None] = {
            "nome": None,
            "origem": None,
            "destino": None,
            "descricao": None,
        }
        nome_linha = None
        descricao_parts = []
        encontrou_horarios = False

        schedule_terms = [
            "SEG A SEX",
            "SEGUNDA",
            "SÁBADO",
            "SABADO",
            "DOMINGO",
            "SAÍDA DA",
            "SAIDA DA",
            "SAÍDA DO",
            "SAIDA DO",
            "LEGENDA",
            "FERIADO",
        ]

        # First pass: look specifically for "LINHA XXX" pattern
        for linha in linhas:
            linha_clean = re.sub(r"\s+", " ", linha).strip()
            match = re.match(r"LINHA\s*(\d+)\s*[-–:]\s*(.+)", linha_clean, re.IGNORECASE)
            if match and match.group(1) == numero:
                nome_linha = match.group(2).strip()
                break

        # Second pass loop
        for linha in linhas:
            linha_upper = linha.upper()
            linha_clean = re.sub(r"\s+", " ", linha).strip()

            if not linha_clean or self._is_skip_line(linha_clean):
                continue

            if any(term in linha_upper for term in schedule_terms):
                encontrou_horarios = True
                break

            if re.match(r"^[\d:\s]+$", linha_clean):
                encontrou_horarios = True
                break

            if re.match(r"LINHA\s*\d+", linha_clean, re.IGNORECASE):
                continue

            # Route description/itinerary candidates
            if not encontrou_horarios and len(linha_clean) > 3:
                if "VIA " in linha_upper:
                    descricao_parts.append(linha_clean)
                elif not nome_linha and (
                    "/" in linha_clean or " - " in linha_clean or " – " in linha_clean
                ):
                    if not self._is_skip_line(linha_clean):
                        nome_linha = linha_clean

        # Process found name
        if nome_linha:
            # Clean up common patterns and artifacts
            nome_limpo = nome_linha.strip()
            nome_limpo = re.sub(r"\s*LEGENDA:?\s*$", "", nome_limpo, flags=re.IGNORECASE)
            nome_limpo = re.sub(r"\s*\(ATENDIMENTO.*\)$", "", nome_limpo, flags=re.IGNORECASE)
            nome_limpo = nome_limpo.strip()
            nome_limpo = re.sub(r"^\d+\s*[-–]\s*", "", nome_limpo)

            # Check for "ORIGEM/DESTINO - VIA ..." pattern
            match_via = re.match(r"^(.+?)\s*[-–]\s*(VIA\s+.+)$", nome_limpo, re.IGNORECASE)
            if match_via:
                origem_destino = match_via.group(1).strip()
                itinerario = match_via.group(2).strip()
                if itinerario:
                    descricao_parts.insert(0, itinerario)
                nome_limpo = origem_destino

            dados["nome"] = nome_limpo

            # Split logic
            if "/" in nome_limpo:
                parts = nome_limpo.split("/", 1)
                if len(parts) == 2:
                    dados["origem"] = parts[0].strip()
                    dados["destino"] = parts[1].strip()
            else:
                for sep in [" - ", " – ", " X ", " x "]:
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

        Handles multi-line legends by joining lines that end with hyphen.
        """
        schedule_terms = [
            "SEG A SEX",
            "SEGUNDA",
            "SÁBADO",
            "SABADO",
            "DOMINGO",
            "SAÍDA DA",
            "SAIDA DA",
            "SAÍDA DO",
            "SAIDA DO",
            "FERIADO",
        ]

        # Keywords that are just labels (skip if standalone)
        keyword_labels = {
            "LEGENDA",
            "LEGENDAS",
            "OBS",
            "NOTA",
            "OBSERVAÇÃO",
            "OBSERVACAO",
            "ATENÇÃO",
            "ATENCAO",
        }

        # Phase 1: Find the last line containing a time (HH:MM)
        last_time_idx = -1
        for i, linha in enumerate(linhas):
            if re.search(r"\d{2}:\d{2}", linha):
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
                if re.match(r"^[\d:\s]+$", linha_clean):
                    continue

                # Skip schedule header terms (shouldn't appear after times, but safety)
                if any(term in linha_upper for term in schedule_terms):
                    continue

                conteudo = linha_clean.lstrip(" :.;-").strip()

                # Skip standalone keyword labels like "LEGENDA:" or "OBS:"
                conteudo_check = re.sub(r"[:\.\s]+$", "", conteudo).upper()
                if conteudo_check in keyword_labels:
                    continue

                if len(conteudo) > 3:
                    observacoes.append(conteudo)

        # Join hyphenated continuations: "VICE-" + "VERSO" -> "VICE-VERSO"
        joined = []
        for obs in observacoes:
            if joined and joined[-1].endswith("-"):
                # Previous line ended with hyphen, join without separator
                joined[-1] = joined[-1] + obs
            else:
                joined.append(obs)

        return " | ".join(joined) if joined else None

    def _extract_nome_from_words(self, palavras: list, numero: str) -> str | None:
        """Try to extract route name from PDF words (legacy method)."""
        info = self._extract_info_from_pdf(palavras, numero)
        return info.get("nome")

    async def scrape_all(self) -> ScrapeResult:
        """
        Override scrape_all to handle PDF-based schedules.
        """
        from datetime import datetime

        # Runtime map with SHA256 per route PDF collected in this run.
        self._pdf_hashes = {}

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
                        # Pass empty string for html since we're parsing PDF
                        horarios = await self.parse_horarios("", rota)

                        # Only include route if we found schedules
                        if horarios:
                            result["rotas"].append(rota)
                            result["horarios"][rota["numero"]] = horarios
                            route_hash = self._pdf_hashes.get(str(rota["numero"]))
                            if route_hash:
                                result["hashes"][rota["numero"]] = route_hash

                                # Detectar PDFs duplicados (mesmo conteúdo para rotas diferentes)
                                for other_num, other_hash in self._pdf_hashes.items():
                                    if other_hash == route_hash and other_num != str(
                                        rota["numero"]
                                    ):
                                        self.logger.warning(
                                            f"PDF DUPLICADO: rota {rota['numero']} tem conteúdo "
                                            f"idêntico à rota {other_num} (hash: {route_hash[:16]}...)"
                                        )
                                        break

                            # Update route name if extracted from PDF
                            if rota.get("nome") and rota["nome"] != f"Linha {rota['numero']}":
                                self.logger.info(f"Route {rota['numero']} name: {rota['nome']}")
                        else:
                            self.logger.warning(
                                f"Skipping route {rota['numero']} (0 schedules found - likely announcement or error)"
                            )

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
