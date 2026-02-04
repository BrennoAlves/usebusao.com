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

from ..config import get_settings
from .playwright_base import PlaywrightBaseScraper, PlaywrightScraperError
from .constants import (
    OBSERVATION_BLACKLIST,
    FOOTER_MARKERS,
    PDF_NOTE_X_MAX_DISTANCE,
    PDF_NOTE_Y_TOLERANCE,
    NOTE_IGNORE_WORDS,
)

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
                        # Pass empty string for html since we're parsing PDF via httpx in parse_horarios
                        # Note: parse_horarios calls _parse_pdf_horarios which does the download
                        horarios = await self.parse_horarios("", rota)
                        result["horarios"][rota["numero"]] = horarios

                        # Update route name if extracted from PDF
                        if rota.get("nome") and rota["nome"] != f"Linha {rota['numero']}":
                            self.logger.info(f"Route {rota['numero']} name: {rota['nome']}")
                        
                        # Delay between PDF downloads to avoid rate limiting
                        await asyncio.sleep(2)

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

    async def _parse_pdf_horarios(self, pdf_url: str, rota_data: RotaScrapedData) -> list[HorarioScrapedData]:
        """Download and parse a PDF schedule using pdfplumber."""
        # COPY OF LOGIC FROM DELREI SCRAPER
        # I am duplicating it here to ensure DKN works independently.
        # If the user wants a shared utility, we can refactor later.
        import pdfplumber

        self.logger.info(f"Downloading PDF: {pdf_url}")

        # Download with proper headers and retry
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

        horarios: list[HorarioScrapedData] = []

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
                    palavras_pagina = pagina.extract_words(x_tolerance=1)
                    for p in palavras_pagina:
                        p['top'] += page_y_offset
                        p['bottom'] += page_y_offset
                    todas_palavras.extend(palavras_pagina)
                    page_y_offset += pagina.height

                self.logger.info(f"Route {rota_data['numero']}: {len(pdf.pages)} page(s), {len(todas_palavras)} words")

                # Detect columns (Reuse logic)
                colunas, divisao_x = self._detectar_colunas(todas_palavras, centro_x)

                if not colunas:
                    self.logger.warning(f"Route {rota_data['numero']}: Could not detect column headers")
                    return []

                # Extract info
                pdf_info = self._extract_info_from_pdf(todas_palavras, rota_data["numero"])

                if pdf_info["nome"]:
                    rota_data["nome"] = pdf_info["nome"]
                if pdf_info["origem"]:
                    rota_data["origem"] = pdf_info["origem"]
                if pdf_info["destino"]:
                    rota_data["destino"] = pdf_info["destino"]
                if pdf_info["descricao"]:
                    rota_data["descricao"] = pdf_info["descricao"]
                if pdf_info["observacoes"]:
                    rota_data["observacoes"] = pdf_info["observacoes"]

                # Extract times
                dias_uteis = [0, 1, 2, 3, 4]
                sabado = [5]
                domingo_feriado = [6]

                for p in todas_palavras:
                    texto = p['text']
                    x_pos = p['x0']

                    if re.match(r'^\d{2}:\d{2}$', texto):
                        hora = texto
                        coluna = self._classificar_coluna(x_pos, colunas, divisao_x)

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

                        # Check for annotation adjacent to this time
                        nota = self._encontrar_nota_adjacente(p, todas_palavras)

                        for dia in dias:
                            horario: HorarioScrapedData = {
                                "dia_semana": dia,
                                "hora": hora,
                                "observacao": obs,
                            }
                            if nota:
                                horario["nota"] = nota
                            if horario not in horarios:
                                horarios.append(horario)

        horarios.sort(key=lambda h: (h["dia_semana"], h["hora"]))
        return horarios

    # --- Helper methods copied from DelReiScraper ---

    def _encontrar_nota_adjacente(self, palavra_hora: dict, todas_palavras: list) -> str | None:
        """
        Find annotation text adjacent to a time word in the PDF.

        Looks for non-time, non-header words to the right of the time word
        on the same Y line.
        """
        hora_x1 = palavra_hora['x1']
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
            if p['text'].upper() in NOTE_IGNORE_WORDS:
                continue
            candidatos.append(p)

        if not candidatos:
            return None

        candidatos.sort(key=lambda p: p['x0'])
        nota = " ".join(c['text'] for c in candidatos).strip()
        return nota if nota else None

    def _calcular_divisao_x(self, cabecalhos: dict, centro_x: float) -> float:
        """Calculate the x-coordinate that divides left/right sides using header gaps."""
        todas_posicoes = []
        for positions in cabecalhos.values():
            todas_posicoes.extend(positions)

        if len(todas_posicoes) < 2:
            return centro_x

        todas_posicoes.sort()

        max_gap = 0
        split_point = centro_x
        for i in range(len(todas_posicoes) - 1):
            gap = todas_posicoes[i + 1] - todas_posicoes[i]
            if gap > max_gap:
                max_gap = gap
                split_point = (todas_posicoes[i] + todas_posicoes[i + 1]) / 2

        return split_point

    def _detectar_colunas(self, palavras: list, centro_x: float) -> tuple[list[dict], float]:
        """Detect column boundaries dynamically from PDF headers.
        Returns (columns, divisao_x)."""
        cabecalhos: dict[str, list[float]] = {
            'seg_sex': [],
            'sabado': [],
            'domingo': [],
        }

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
            return [], centro_x

        divisao_x = self._calcular_divisao_x(cabecalhos, centro_x)
        colunas = []

        seg_esq = [x for x in cabecalhos['seg_sex'] if x < divisao_x]
        sab_esq = [x for x in cabecalhos['sabado'] if x < divisao_x]
        dom_esq = [x for x in cabecalhos['domingo'] if x < divisao_x]

        seg_dir = [x for x in cabecalhos['seg_sex'] if x >= divisao_x]
        sab_dir = [x for x in cabecalhos['sabado'] if x >= divisao_x]
        dom_dir = [x for x in cabecalhos['domingo'] if x >= divisao_x]

        if seg_esq or sab_esq or dom_esq:
            posicoes_esq = sorted([
                ('seg_sex', min(seg_esq) if seg_esq else None),
                ('sabado', min(sab_esq) if sab_esq else None),
                ('domingo', min(dom_esq) if dom_esq else None),
            ], key=lambda x: x[1] if x[1] is not None else 9999)

            for i, (tipo, x) in enumerate(posicoes_esq):
                if x is None: continue
                if i + 1 < len(posicoes_esq) and posicoes_esq[i + 1][1] is not None:
                    x_max = posicoes_esq[i + 1][1]
                else:
                    x_max = divisao_x

                colunas.append({
                    'lado': 'esquerdo',
                    'tipo': tipo,
                    'x_min': 0 if i == 0 else posicoes_esq[i - 1][1] or 0,
                    'x_max': x_max,
                    'x_centro': x,
                })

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
                    'x_min': divisao_x if i == 0 else posicoes_dir[i - 1][1] or divisao_x,
                    'x_max': x_max,
                    'x_centro': x,
                })

        return colunas, divisao_x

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
        
        # Extract observations using region-based approach
        schedule_terms = [
            'SEG A SEX', 'SEGUNDA', 'SÁBADO', 'SABADO', 'DOMINGO',
            'SAÍDA DA', 'SAIDA DA', 'SAÍDA DO', 'SAIDA DO', 'FERIADO'
        ]

        # Find the last line containing a time
        last_time_idx = -1
        for i, linha in enumerate(linhas):
            if re.search(r'\d{2}:\d{2}', linha):
                last_time_idx = i

        # Keyword-triggered observations BEFORE schedule times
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

        # Region-based: all lines AFTER last time until footer markers
        observacoes = list(keyword_obs)

        if last_time_idx >= 0:
            for i in range(last_time_idx + 1, len(linhas)):
                linha_clean = linhas[i].strip()
                if not linha_clean or len(linha_clean) < 3:
                    continue

                linha_upper = linha_clean.upper()

                if any(marker in linha_upper for marker in FOOTER_MARKERS):
                    break

                if any(phrase in linha_upper for phrase in OBSERVATION_BLACKLIST):
                    continue

                if re.match(r'^[\d:\s]+$', linha_clean):
                    continue

                if any(term in linha_upper for term in schedule_terms):
                    continue

                conteudo = linha_clean.lstrip(' :.;-').strip()
                if len(conteudo) > 3:
                    observacoes.append(conteudo)

        if observacoes:
            info["observacoes"] = " | ".join(observacoes)

        return info

