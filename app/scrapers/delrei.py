"""Scraper da Viação Del Rei (https://viacaodelrei.com.br/linhas/).

Site usa WordPress com Elementor. Rotas aparecem em flip boxes; horários
estão em PDFs com colunas posicionais (esquerdo=saída cidade,
direito=saída trevo; 3 colunas cada: Seg a Sex, Sábado, Dom e Fer).

A leitura do PDF em si mora em `pdf_utils`; aqui fica só o que é da Del Rei:
achar as rotas no HTML e interpretar o cabeçalho dos PDFs dela.
"""

import re
from urllib.parse import urljoin

from ..custom_types import HorarioScrapedData, RotaScrapedData, ScrapeResult
from .constants import SCHEDULE_TERMS
from .pdf_utils import (
    agrupar_palavras_em_linhas,
    e_comunicado,
    extrair_observacoes,
    horarios_do_pdf,
    scrape_rotas_com_pdf,
)
from .playwright_base import PlaywrightBaseScraper


class DelReiScraper(PlaywrightBaseScraper):
    """Scraper da Viação Del Rei — rotas em flip boxes, horários em PDFs."""

    def get_wait_selector(self) -> str:
        """Aguarda os flip boxes do Elementor carregarem."""
        return ".wpr-flip-box-title, .elementor-widget-wpr-flip-box"

    async def parse_rotas(self, html: str) -> list[RotaScrapedData]:
        """Extrai rotas da página de linhas da Del Rei (flip boxes do Elementor)."""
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
            if e_comunicado(title_text):
                self.logger.debug(f"Skipping announcement: {title_text}")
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
                    self.logger.debug(f"Found route: {numero} -> {pdf_url}")

        # Sort by line number
        rotas.sort(key=lambda r: int(r["numero"]))

        self.logger.info(f"Total routes found: {len(rotas)}")
        return rotas

    async def parse_horarios(
        self, html: str, rota_data: RotaScrapedData
    ) -> list[HorarioScrapedData]:
        """Interpreta horários de uma rota a partir do PDF vinculado."""
        return await horarios_do_pdf(
            rota_data,
            extrair_info=extrair_info_do_pdf,
            saida_destino_padrao="Saída do Trevo",
            hashes=self.pdf_hashes,
            logger=self.logger,
        )

    async def scrape_all(self) -> ScrapeResult:
        """Percorre as rotas do site baixando um PDF de horários por rota."""
        return await scrape_rotas_com_pdf(self)


def extrair_info_do_pdf(palavras: list[dict], numero: str) -> dict:
    """Extrai nome, origem, destino, descrição e observações do PDF da Del Rei."""
    linhas = agrupar_palavras_em_linhas(palavras)

    info: dict[str, str | None] = {"observacoes": extrair_observacoes(linhas)}
    info.update(_dados_da_rota(linhas, numero))

    # Nome que na verdade é texto de comunicado não serve como nome de rota.
    if info["nome"] and e_comunicado(info["nome"]):
        info["nome"] = None

    return info


def _dados_da_rota(linhas: list[str], numero: str) -> dict[str, str | None]:
    """Identifica nome, origem, destino e descrição da rota a partir das linhas do PDF."""
    dados: dict[str, str | None] = {
        "nome": None,
        "origem": None,
        "destino": None,
        "descricao": None,
    }
    nome_linha = None
    descricao_parts = []
    encontrou_horarios = False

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

        if not linha_clean or e_comunicado(linha_clean):
            continue

        if "LEGENDA" in linha_upper or any(term in linha_upper for term in SCHEDULE_TERMS):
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
                if not e_comunicado(linha_clean):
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

        # Split logic — a viação às vezes digita contrabarra ("BIQUINHA\IF-SUDESTE")
        barra = "/" if "/" in nome_limpo else "\\" if "\\" in nome_limpo else None
        if barra:
            parts = nome_limpo.split(barra, 1)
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
