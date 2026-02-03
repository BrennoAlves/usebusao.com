"""
Scraper for DKN Transporte.
Website: https://dkntransporte.com.br/horarios

Structure:
- SPA using React/Vite/Supabase
- Schedules are in PDF files linked from cards
"""
import re
import tempfile
from typing import Any
from ..custom_types import ScrapeResult, RotaScrapedData, HorarioScrapedData
from urllib.parse import urljoin

import httpx
import asyncio

from .playwright_base import PlaywrightBaseScraper, PlaywrightScraperError
from .constants import (
    PDF_NOTE_Y_TOLERANCE,
    PDF_NOTE_X_MAX_DISTANCE,
    NOTE_IGNORE_WORDS,
    OBSERVATION_BLACKLIST,
    FOOTER_MARKERS,
)
# Reuse utility logic from delrei if possible, otherwise duplicate/refactor.
# Since we can't easily import private methods, I will copy the PDF logic for now 
# and potentially refactor into a shared utility later if the user approves.
# For now, copying is safer to avoid breaking delrei.py.

class DKNScraper(PlaywrightBaseScraper):
    """
    Scraper for DKN Transporte bus company.
    """

    def get_wait_selector(self) -> str:
        """Wait for cards to load. Looking for elements that look like cards."""
        # Based on browser analysis, there are cards. I'll search for common text or structure.
        # "Ver Horários" is a button text usually.
        return "text=Ver Horários"

    async def parse_rotas(self, html: str) -> list[RotaScrapedData]:
        """
        Parse routes from DKN's lines page.
        
        Since it's a SPA, 'html' might be the initial HTML. 
        We rely on Playwright mostly, but if we need to parse the DOM dump:
        """
        soup = self.parse_html(html)
        rotas: list[RotaScrapedData] = []

        # The HTML passed here is what Playwright saw after waiting.
        # Structure is likely div cards.
        # I'll look for links ending in .pdf directly if they are rendered anchors,
        # or buttons that navigate. 
        # Browser agent said "Ver Horários" buttons are links to PDF files.
        
        # Let's look for all anchors first
        links = soup.find_all('a', href=True)
        
        for link in links:
            href = link['href']
            text = link.get_text(strip=True)
            
            # Check if it's a PDF link or a "Ver Horários" link
            if isinstance(href, str) and (href.endswith('.pdf') or "storage.googleapis.com" in href or "supabase.co" in href):
                # Need to find the associated line name/number from the card container
                # This is tricky with just soup if the hierarchy is complex.
                # Let's try to find the container card.
                
                card = link.find_parent('div', class_=lambda x: x and 'card' in x.lower() if x else True) 
                # If no 'card' class, try going up a few levels
                if not card and link.parent:
                    card = link.parent.parent
                
                if not card:
                    continue
                    
                card_text = card.get_text(" ", strip=True)
                
                # Extract Line Number
                # Pattern: "LINHA 106"
                match = re.search(r'LINHA\s*(\d+)', card_text, re.IGNORECASE)
                if not match:
                    continue
                    
                numero = match.group(1)
                
                # Extract Name (Origin/Dest)
                # Usually text other than LINHA XXX and Ver Horários
                # For now, use the full text and clean it up or let the PDF parser refine it
                nome_bruto = card_text.replace(text, "").replace(f"LINHA {numero}", "").strip()
                
                rota: RotaScrapedData = {
                    "numero": numero,
                    "nome": f"Linha {numero} - {nome_bruto[:50]}", # Placeholder
                    "origem": None,
                    "destino": None,
                    "tipo": None, # Removed hardcoded 'municipal'
                    "url": href,
                }
                
                # Avoid duplicates
                if not any(r["numero"] == numero for r in rotas):
                    rotas.append(rota)
                    
        # If soup parsing fails (e.g. shadow DOM or weird structure), 
        # we might need to rely on the browser execution to return data.
        # But PlaywrightBaseScraper structure passes HTML to this method.
        # Assuming the standard page.content() works.
        
        return rotas

    async def parse_horarios(self, html: str, rota_data: RotaScrapedData) -> list[HorarioScrapedData]:
        """
        Parse schedules from a PDF file.
        """
        pdf_url = rota_data.get("url")
        if not pdf_url:
            return []

        try:
            return await self._parse_pdf_horarios(pdf_url, rota_data)
        except Exception as e:
            self.logger.error(f"Error parsing PDF {pdf_url}: {e}")
            return []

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
            rotas = await self.parse_rotas(html)
            result["rotas"] = rotas

            self.logger.info(f"Found {len(rotas)} routes")

            # Fetch schedules from PDFs
            for rota in rotas:
                pdf_url = rota.get("url")
                if pdf_url:
                    try:
                        # Download PDF and compute hash
                        pdf_bytes = await self._download_pdf(pdf_url)
                        content_hash = self.compute_hash(pdf_bytes)

                        # Parse horarios from downloaded bytes
                        horarios = await self._parse_pdf_horarios_from_bytes(pdf_bytes, rota)
                        result["horarios"][rota["numero"]] = horarios
                        result["hashes"][rota["numero"]] = content_hash

                        if rota.get("nome") and rota["nome"] != f"Linha {rota['numero']}":
                            self.logger.info(f"Route {rota['numero']} name: {rota['nome']}")

                        # Small delay
                        await asyncio.sleep(0.5)

                    except Exception as e:
                        error_msg = f"Error scraping PDF for route {rota['numero']}: {e}"
                        self.logger.error(error_msg)
                        result["errors"].append(error_msg)

        except PlaywrightScraperError as e:
            error_msg = f"Error scraping main page: {e}"
            self.logger.error(error_msg)
            result["errors"].append(error_msg)
        except Exception as e:
            error_msg = f"Unexpected error: {e}"
            self.logger.error(error_msg)
            result["errors"].append(error_msg)

        result["finished_at"] = datetime.utcnow().isoformat()
        return result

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
        """Parse a PDF schedule from bytes using pdfplumber."""
        import pdfplumber

        horarios: list[HorarioScrapedData] = []

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
            tmp.write(pdf_bytes)
            tmp.flush()

            with pdfplumber.open(tmp.name) as pdf:
                if not pdf.pages:
                    return []

                pagina = pdf.pages[0]
                largura_pagina = pagina.width
                centro_x = largura_pagina / 2

                # Use stricter x_tolerance to avoid merging close words (e.g. SAINDODOUNIPTAN)
                palavras = pagina.extract_words(x_tolerance=1)

                # Detect columns (Reuse logic)
                colunas = self._detectar_colunas(palavras, centro_x)

                if not colunas:
                    self.logger.warning(f"Route {rota_data['numero']}: Could not detect column headers")
                    return []

                # Extract info
                pdf_info = self._extract_info_from_pdf(palavras, rota_data["numero"])
                
                if pdf_info["nome"]:
                    rota_data["nome"] = pdf_info["nome"]
                if pdf_info["origem"]:
                    rota_data["origem"] = pdf_info["origem"]
                if pdf_info["destino"]:
                    rota_data["destino"] = pdf_info["destino"]
                if pdf_info["descricao"]:
                    rota_data["descricao"] = pdf_info["descricao"]
                if pdf_info["observacoes"]:
                    rota_data["observacoes"] = await self._processar_observacoes_gemini(
                        pdf_info["observacoes"], rota_data["numero"]
                    )

                # Extract times
                dias_uteis = [0, 1, 2, 3, 4]
                sabado = [5]
                domingo_feriado = [6]

                # Two-pass: build index for note detection
                notas_index = self._build_notas_index(palavras)

                for p in palavras:
                    texto = p['text']
                    x_pos = p['x0']

                    if re.match(r'^\d{2}:\d{2}$', texto):
                        hora = texto
                        coluna = self._classificar_coluna(x_pos, colunas, centro_x)

                        if coluna is None:
                            continue

                        if coluna['lado'] == 'esquerdo':
                            obs = coluna.get('obs', 'Saída da Cidade')
                        else:
                            obs = coluna.get('obs', 'Saída do Bairro')

                        if coluna['tipo'] == 'seg_sex':
                            dias = dias_uteis
                        elif coluna['tipo'] == 'sabado':
                            dias = sabado
                        else:
                            dias = domingo_feriado

                        nota = self._find_nota_for_time(p, notas_index)

                        for dia in dias:
                            horario: HorarioScrapedData = {
                                "dia_semana": dia,
                                "hora": hora,
                                "observacao": obs,
                                "nota": nota,
                            }
                            if horario not in horarios:
                                horarios.append(horario)

        horarios.sort(key=lambda h: (h["dia_semana"], h["hora"]))
        return horarios

    # --- Helper methods copied from DelReiScraper ---
    
    def _detectar_colunas(self, palavras: list, centro_x: float) -> list[dict]:
        """
        Detect column boundaries dynamically from PDF headers.
        """
        cabecalhos: dict[str, list[float]] = {
            'seg_sex': [], 
            'sabado': [],   
            'domingo': [],  
        }

        # Also detect side labels
        obs_esquerdo = None
        obs_direito = None

        for p in palavras:
            texto = p['text'].upper()
            x = p['x0']

            if texto in ['SEGUNDA', 'SEG', 'SEGUNDA,']:
                cabecalhos['seg_sex'].append(x)
            elif texto in ['SÁBADO', 'SABADO', 'SAB', 'SÁBADOS']:
                cabecalhos['sabado'].append(x)
            elif texto in ['DOMINGO', 'DOM', 'DOMINGOS']:
                cabecalhos['domingo'].append(x)
            elif texto in ['SEXTA-FEIRA', 'SEXTA-FEIRAS'] and x not in cabecalhos['seg_sex']:
                # Heuristic: check if SEGUNDA is nearby
                palavras_proximas = [
                    pw for pw in palavras
                    if abs(pw['x0'] - x) < 100 and abs(pw['top'] - p['top']) < 15
                ]
                tem_segunda = any(
                    pw['text'].upper() in ['SEGUNDA', 'SEGUNDA,', 'SEG']
                    for pw in palavras_proximas
                )
                if not tem_segunda:
                    cabecalhos['seg_sex'].append(x)

        if not cabecalhos['seg_sex'] and not cabecalhos['sabado'] and not cabecalhos['domingo']:
            return []

        colunas = []
        
        # Check if we have paired headers (indicating two sides)
        has_pairs = (
            len(cabecalhos['seg_sex']) >= 2 or
            len(cabecalhos['sabado']) >= 2 or
            len(cabecalhos['domingo']) >= 2
        )

        if has_pairs:
            seg_sorted = sorted(cabecalhos['seg_sex'])
            sab_sorted = sorted(cabecalhos['sabado'])
            dom_sorted = sorted(cabecalhos['domingo'])

            seg_esq = [seg_sorted[0]] if seg_sorted else []
            seg_dir = [seg_sorted[1]] if len(seg_sorted) > 1 else []

            sab_esq = [sab_sorted[0]] if sab_sorted else []
            sab_dir = [sab_sorted[1]] if len(sab_sorted) > 1 else []

            dom_esq = [dom_sorted[0]] if dom_sorted else []
            dom_dir = [dom_sorted[1]] if len(dom_sorted) > 1 else []
        else:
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
                
                # Assume next header is the max, or center_x if last
                if i + 1 < len(posicoes_esq) and posicoes_esq[i + 1][1] is not None:
                    x_max = posicoes_esq[i + 1][1]
                else:
                    x_max = centro_x

                colunas.append({
                    'lado': 'esquerdo',
                    'tipo': tipo,
                    'x_min': 0 if i == 0 else posicoes_esq[i - 1][1] or 0,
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
                    x_max = 9999 # Far right

                colunas.append({
                    'lado': 'direito',
                    'tipo': tipo,
                    'x_min': centro_x if i == 0 else posicoes_dir[i - 1][1] or centro_x,
                    'x_max': x_max,
                    'x_centro': x,
                })
        
        return colunas

    def _classificar_coluna(self, x_pos: float, colunas: list[dict], centro_x: float) -> dict | None:
        if not colunas: return None
        lado = 'esquerdo' if x_pos < centro_x else 'direito'
        colunas_lado = [c for c in colunas if c['lado'] == lado]
        if not colunas_lado: return None
        
        melhor = None
        menor_dist = float('inf')

        for col in colunas_lado:
            dist = abs(x_pos - col['x_centro'])
            if dist < menor_dist:
                menor_dist = dist
                melhor = col

        return melhor

    def _build_notas_index(self, palavras: list) -> dict[int, list[dict]]:
        """Build an index of candidate note words grouped by Y-position bucket."""
        ignore_upper = {w.upper() for w in NOTE_IGNORE_WORDS}
        index: dict[int, list[dict]] = {}

        for p in palavras:
            texto = p['text']
            if re.match(r'^\d{2}:\d{2}$', texto):
                continue
            if re.match(r'^\d+$', texto):
                continue
            if len(texto) <= 1:
                continue
            if texto.upper() in ignore_upper:
                continue

            y_bucket = int(round(p['top']))
            if y_bucket not in index:
                index[y_bucket] = []
            index[y_bucket].append(p)

        return index

    def _find_nota_for_time(self, time_word: dict, notas_index: dict[int, list[dict]]) -> str | None:
        """Find an inline note annotation next to a time word."""
        time_y = time_word['top']
        time_x_end = time_word['x1']

        candidates = []
        y_center = int(round(time_y))
        for y_offset in range(-PDF_NOTE_Y_TOLERANCE, PDF_NOTE_Y_TOLERANCE + 1):
            bucket = y_center + y_offset
            if bucket in notas_index:
                for w in notas_index[bucket]:
                    if w['x0'] <= time_x_end:
                        continue
                    if w['x0'] - time_x_end > PDF_NOTE_X_MAX_DISTANCE:
                        continue
                    if abs(w['top'] - time_y) > PDF_NOTE_Y_TOLERANCE:
                        continue
                    candidates.append(w)

        if not candidates:
            return None

        candidates.sort(key=lambda w: w['x0'])
        nota = " ".join(c['text'] for c in candidates).strip()
        return nota if nota else None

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

    def _extract_info_from_pdf(self, palavras: list, numero: str) -> dict:
        info: dict[str, str | None] = {
            "nome": None,
            "origem": None,
            "destino": None,
            "descricao": None,
            "observacoes": None,
        }
        
        # Sort words by vertical position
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
            
        nome_linha = None
        
        # Look for LINHA XXX pattern
        for linha in linhas:
            linha_clean = re.sub(r'\s+', ' ', linha).strip()
            match = re.match(r'LINHA\s*(\d+)\s*[-–:]\s*(.+)', linha_clean, re.IGNORECASE)
            if match and match.group(1) == numero:
                nome_linha = match.group(2).strip()
                break
        
        if nome_linha:
             # Basic cleanup
            info["nome"] = re.sub(r'^\d+\s*[-–]\s*', '', nome_linha)
            
            # Try to split origin/desc
            nome = info["nome"]
            if nome and '/' in nome:
                parts = nome.split('/', 1)
                info["origem"] = parts[0].strip()
                info["destino"] = parts[1].strip()
            elif nome and ' - ' in nome:
                parts = nome.split(' - ', 1)
                info["origem"] = parts[0].strip()
                info["destino"] = parts[1].strip()
        
        # Extract observations: capture full legends region
        last_time_idx = -1
        for i, linha in enumerate(linhas):
            if re.search(r'\d{2}:\d{2}', linha):
                last_time_idx = i

        if last_time_idx >= 0:
            legend_lines = []
            for i in range(last_time_idx + 1, len(linhas)):
                linha_clean = linhas[i].strip()
                if not linha_clean or len(linha_clean) < 5:
                    continue
                linha_upper = linha_clean.upper()
                if any(marker in linha_upper for marker in FOOTER_MARKERS):
                    break
                if any(phrase in linha_upper for phrase in OBSERVATION_BLACKLIST):
                    continue
                legend_lines.append(linha_clean)

            if legend_lines:
                info["observacoes"] = "\n".join(legend_lines)

        return info

