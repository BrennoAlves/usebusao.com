"""Scraper da DKN Transporte (https://dkntransporte.com.br/horarios).

Site é uma SPA em React/Vite/Supabase. Horários estão em PDFs
linkados a partir de cards de rota.

A leitura do PDF em si mora em `pdf_utils`; aqui fica só o que é da DKN:
achar os cards de rota na SPA e interpretar o cabeçalho dos PDFs dela.
"""

import asyncio
import re

from app.utils.timeutils import utcnow

from ..custom_types import HorarioScrapedData, RotaScrapedData, ScrapeResult
from .pdf_utils import (
    agrupar_palavras_em_linhas,
    extrair_observacoes,
    horarios_do_pdf,
)
from .playwright_base import PlaywrightBaseScraper, PlaywrightScraperError


class DKNScraper(PlaywrightBaseScraper):
    """Scraper da DKN Transporte — SPA React com PDFs de horários."""

    def get_wait_selector(self) -> str:
        """Aguarda os cards de rota carregarem."""
        return "text=Ver Horários"

    async def parse_rotas(self, html: str) -> list[RotaScrapedData]:
        """Extrai rotas da SPA da DKN após renderização pelo Playwright."""
        soup = self.parse_html(html)
        rotas: list[RotaScrapedData] = []
        # Browser agent said "Ver Horários" buttons are links to PDF files.

        # Let's look for all anchors first
        links = soup.find_all("a", href=True)

        for link in links:
            href = link["href"]
            text = link.get_text(strip=True)

            # Check if it's a PDF link or a "Ver Horários" link
            if isinstance(href, str) and (
                href.endswith(".pdf") or "storage.googleapis.com" in href or "supabase.co" in href
            ):
                # Need to find the associated line name/number from the card container
                # This is tricky with just soup if the hierarchy is complex.
                # Let's try to find the container card.

                card = link.find_parent(
                    "div", class_=lambda x: x and "card" in x.lower() if x else True
                )
                # If no 'card' class, try going up a few levels
                if not card and link.parent:
                    card = link.parent.parent

                if not card:
                    continue

                card_text = card.get_text(" ", strip=True)

                # Extract Line Number
                # Pattern: "LINHA 106"
                match = re.search(r"LINHA\s*(\d+)", card_text, re.IGNORECASE)
                if not match:
                    continue

                numero = match.group(1)

                # Extract Name (Origin/Dest)
                # Usually text other than LINHA XXX and Ver Horários
                # For now, use the full text and clean it up or let the PDF parser refine it
                nome_bruto = card_text.replace(text, "").replace(f"LINHA {numero}", "").strip()

                rota: RotaScrapedData = {
                    "numero": numero,
                    "nome": f"Linha {numero} - {nome_bruto[:50]}",  # Placeholder
                    "origem": None,
                    "destino": None,
                    "tipo": None,  # Removed hardcoded 'municipal'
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

    async def parse_horarios(
        self, html: str, rota_data: RotaScrapedData
    ) -> list[HorarioScrapedData]:
        """Interpreta horários de uma rota a partir do PDF vinculado."""
        return await horarios_do_pdf(
            rota_data,
            extrair_info=extrair_info_do_pdf,
            saida_destino_padrao="Saída do Bairro",
            hashes=self.pdf_hashes,
            logger=self.logger,
        )

    async def scrape_all(self) -> ScrapeResult:
        """Sobrescreve scrape_all para lidar com horários em PDF em vez de HTML.

        Diferente da Del Rei, mantém no resultado até as rotas que ficaram sem
        horário — quem rejeita (e registra o erro no admin) é o scraper_service.
        """
        self.pdf_hashes.clear()

        result: ScrapeResult = {
            "rotas": [],
            "horarios": {},
            "hashes": {},
            "errors": [],
            "started_at": utcnow().isoformat(),
        }

        try:
            # Fetch main page to get route list
            html = await self.fetch_page(self.base_url, self.get_wait_selector())
            rotas = await self.parse_rotas(html)
            result["rotas"] = rotas
            result["listadas"] = [str(r["numero"]) for r in rotas]

            self.logger.info(f"Found {len(rotas)} routes")

            # Fetch schedules from PDFs
            for rota in rotas:
                pdf_url = rota.get("url")
                if pdf_url:
                    try:
                        # Pass empty string for html since we're parsing PDF via httpx
                        horarios = await self.parse_horarios("", rota)
                        result["horarios"][rota["numero"]] = horarios
                        route_hash = self.pdf_hashes.get(str(rota["numero"]))
                        if route_hash:
                            result["hashes"][rota["numero"]] = route_hash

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

        result["finished_at"] = utcnow().isoformat()
        return result


def extrair_info_do_pdf(palavras: list[dict], numero: str) -> dict:
    """Extrai nome, origem, destino e observações do PDF da DKN.

    O título dos PDFs da DKN é sempre "LINHA XXX - ORIGEM / DESTINO".
    """
    linhas = agrupar_palavras_em_linhas(palavras)

    info: dict[str, str | None] = {
        "nome": None,
        "origem": None,
        "destino": None,
        "descricao": None,
        "observacoes": extrair_observacoes(linhas),
    }

    nome_linha = None
    for linha in linhas:
        linha_clean = re.sub(r"\s+", " ", linha).strip()
        match = re.match(r"LINHA\s*(\d+)\s*[-–:]\s*(.+)", linha_clean, re.IGNORECASE)
        if match and match.group(1) == numero:
            nome_linha = match.group(2).strip()
            break

    if nome_linha:
        nome = re.sub(r"^\d+\s*[-–]\s*", "", nome_linha)
        info["nome"] = nome

        for sep in ("/", " - "):
            if sep in nome:
                origem, destino = nome.split(sep, 1)
                info["origem"] = origem.strip()
                info["destino"] = destino.strip()
                break

    return info
