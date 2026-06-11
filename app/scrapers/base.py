"""
Classe base abstrata para todos os scrapers de empresas de ônibus.

Implementa funcionalidades comuns: fetch HTTP com retry e backoff,
tratamento de timeout, parsing HTML, validação de rotas e horários.
"""

import asyncio
import hashlib
import random
from abc import ABC, abstractmethod

import httpx
from bs4 import BeautifulSoup

from app.utils.timeutils import utcnow

from ..config import get_context_logger, get_settings
from ..custom_types import HorarioScrapedData, RotaScrapedData, ScrapeResult

settings = get_settings()


class ScraperError(Exception):
    """Erro genérico de scraping."""

    pass


class ScraperTimeoutError(ScraperError):
    """Timeout ao acessar o site da empresa."""

    pass


class ScraperParseError(ScraperError):
    """Falha ao interpretar o conteúdo retornado."""

    pass


class BaseScraper(ABC):
    """Base abstrata para todos os scrapers de empresas de ônibus.

    Implementa fetch HTTP com retry e backoff, validação de dados e logging.
    """

    def __init__(self, empresa_id: int, empresa_slug: str, base_url: str):
        self.empresa_id = empresa_id
        self.empresa_slug = empresa_slug
        self.base_url = base_url
        self.timeout = settings.scraper_timeout
        self.max_retries = settings.scraper_retry_attempts
        self.logger = get_context_logger(empresa_id=empresa_id, operation="scraping")
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self):
        self._client = httpx.AsyncClient(
            timeout=self.timeout,
            headers={
                "User-Agent": settings.scraper_user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
            },
            follow_redirects=True,
        )
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._client:
            await self._client.aclose()

    async def fetch_page(self, url: str) -> str:
        """Faz requisição HTTP com retry e backoff exponencial."""
        if not self._client:
            raise ScraperError("Scraper not initialized. Use 'async with' context.")

        backoff_times = [1, 5, 15]  # seconds

        for attempt in range(self.max_retries):
            try:
                self.logger.info(f"Fetching URL (attempt {attempt + 1}): {url}")
                response = await self._client.get(url)
                response.raise_for_status()
                return response.text

            except httpx.TimeoutException as e:
                self.logger.warning(f"Timeout on attempt {attempt + 1}: {e}")
                if attempt < self.max_retries - 1:
                    wait_time = backoff_times[attempt] + random.uniform(0, 1)
                    self.logger.info(f"Waiting {wait_time:.1f}s before retry...")
                    await asyncio.sleep(wait_time)
                else:
                    raise ScraperTimeoutError(f"All {self.max_retries} attempts timed out")

            except httpx.HTTPStatusError as e:
                self.logger.error(f"HTTP error: {e.response.status_code}")
                raise ScraperError(f"HTTP error: {e.response.status_code}")

            except httpx.RequestError as e:
                self.logger.error(f"Request error: {e}")
                if attempt < self.max_retries - 1:
                    wait_time = backoff_times[attempt]
                    await asyncio.sleep(wait_time)
                else:
                    raise ScraperError(f"Request failed after {self.max_retries} attempts: {e}")

        raise ScraperError("Unexpected error in fetch_page")

    @staticmethod
    def compute_hash(content: bytes) -> str:
        """Hash SHA-256 do conteúdo para detecção de mudanças."""
        return hashlib.sha256(content).hexdigest()

    def parse_html(self, html: str) -> BeautifulSoup:
        """Converte HTML em objeto BeautifulSoup."""
        return BeautifulSoup(html, "lxml")

    @abstractmethod
    async def parse_rotas(self, html: str) -> list[RotaScrapedData]:
        """Extrai lista de rotas do HTML da página principal da empresa."""
        pass

    @abstractmethod
    async def parse_horarios(
        self, html: str, rota_data: RotaScrapedData
    ) -> list[HorarioScrapedData]:
        """Extrai horários de uma rota a partir do HTML da página de detalhes."""
        pass

    async def scrape_all(self) -> ScrapeResult:
        """Executa scraping completo: rotas e horários de todas as linhas."""
        result: ScrapeResult = {
            "rotas": [],
            "horarios": {},
            "hashes": {},
            "errors": [],
            "started_at": utcnow().isoformat(),
        }

        try:
            html = await self.fetch_page(self.base_url)
            rotas = await self.parse_rotas(html)
            result["rotas"] = rotas

            self.logger.info(f"Found {len(rotas)} routes")

            for rota in rotas:
                url = rota.get("url")
                if url:
                    try:
                        horarios_html = await self.fetch_page(url)
                        horarios = await self.parse_horarios(horarios_html, rota)
                        result["horarios"][rota["numero"]] = horarios
                        self.logger.info(f"Route {rota['numero']}: {len(horarios)} schedules")

                        # pequena pausa entre requests para não sobrecarregar o servidor
                        await asyncio.sleep(0.5)

                    except ScraperError as e:
                        error_msg = f"Error scraping route {rota['numero']}: {e}"
                        self.logger.error(error_msg)
                        result["errors"].append(error_msg)

        except ScraperError as e:
            error_msg = f"Error scraping main page: {e}"
            self.logger.error(error_msg)
            result["errors"].append(error_msg)

        result["finished_at"] = utcnow().isoformat()
        return result

    def validate_rota(self, rota: RotaScrapedData) -> bool:
        """Valida que a rota tem os campos mínimos para ser salva."""
        required = ["numero", "nome"]
        return all(rota.get(field) for field in required)

    def validate_horario(self, horario: HorarioScrapedData) -> bool:
        """Valida que o horário tem dia e hora em formato correto."""
        if "dia_semana" not in horario or "hora" not in horario:
            return False

        dia = horario["dia_semana"]
        if not isinstance(dia, int) or dia < 0 or dia > 6:
            return False

        hora = horario["hora"]
        if not isinstance(hora, str):
            return False

        try:
            parts = hora.split(":")
            if len(parts) != 2:
                return False
            hour, minute = int(parts[0]), int(parts[1])
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                return False
        except (ValueError, IndexError):
            return False

        return True
