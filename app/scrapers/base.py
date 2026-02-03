import asyncio
import hashlib
import random
from abc import ABC, abstractmethod
from datetime import datetime

import httpx
from bs4 import BeautifulSoup

from ..config import get_settings, get_context_logger
from ..constants import DIAS_SEMANA_MAP
from ..models import Rota, Horario
from ..custom_types import HorarioScrapedData, RotaScrapedData, ScrapeResult

settings = get_settings()


class ScraperError(Exception):
    """Base exception for scraper errors."""
    pass


class ScraperTimeoutError(ScraperError):
    """Raised when scraping times out."""
    pass


class ScraperParseError(ScraperError):
    """Raised when parsing fails."""
    pass


class BaseScraper(ABC):
    """
    Base class for all bus company scrapers.

    Implements common functionality like:
    - HTTP fetching with retry and backoff
    - Timeout handling
    - Data validation
    - Logging
    """

    def __init__(self, empresa_id: int, empresa_slug: str, base_url: str):
        self.empresa_id = empresa_id
        self.empresa_slug = empresa_slug
        self.base_url = base_url
        self.timeout = settings.scraper_timeout
        self.max_retries = settings.scraper_retry_attempts
        self.logger = get_context_logger(
            empresa_id=empresa_id,
            operation="scraping"
        )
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
        """
        Fetch a page with retry and exponential backoff.

        Args:
            url: URL to fetch

        Returns:
            HTML content as string

        Raises:
            ScraperTimeoutError: If all retries fail due to timeout
            ScraperError: For other HTTP errors
        """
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
        """Compute SHA256 hash of content bytes."""
        return hashlib.sha256(content).hexdigest()

    def parse_html(self, html: str) -> BeautifulSoup:
        """Parse HTML content into BeautifulSoup object."""
        return BeautifulSoup(html, "lxml")

    @abstractmethod
    async def parse_rotas(self, html: str) -> list[RotaScrapedData]:
        """
        Parse routes from HTML content.

        Args:
            html: HTML content from the routes page

        Returns:
            List of route dictionaries with keys:
            - numero: str
            - nome: str
            - origem: str | None
            - destino: str | None
            - tipo: str | None
            - url: str | None (for fetching schedule details)
        """
        pass

    @abstractmethod
    async def parse_horarios(self, html: str, rota_data: RotaScrapedData) -> list[HorarioScrapedData]:
        """
        Parse schedules from HTML content.

        Args:
            html: HTML content from the schedule page
            rota_data: Route data dictionary

        Returns:
            List of schedule dictionaries with keys:
            - dia_semana: int (0-6, Monday-Sunday)
            - hora: str (HH:MM format)
            - observacao: str | None
        """
        pass

    async def scrape_all(self) -> ScrapeResult:
        """
        Scrape all routes and schedules.

        Returns:
            Dictionary with:
            - rotas: list of route data
            - horarios: dict mapping route identifiers to schedule lists
            - errors: list of error messages
        """
        result: ScrapeResult = {
            "rotas": [],
            "horarios": {},
            "hashes": {},
            "errors": [],
            "started_at": datetime.utcnow().isoformat(),
        }

        try:
            # Fetch main page
            html = await self.fetch_page(self.base_url)
            rotas = await self.parse_rotas(html)
            result["rotas"] = rotas

            self.logger.info(f"Found {len(rotas)} routes")

            # Fetch schedules for each route
            for rota in rotas:
                url = rota.get("url")
                if url:
                    try:
                        horarios_html = await self.fetch_page(url)
                        horarios = await self.parse_horarios(horarios_html, rota)
                        result["horarios"][rota["numero"]] = horarios
                        self.logger.info(f"Route {rota['numero']}: {len(horarios)} schedules")

                        # Small delay between requests
                        await asyncio.sleep(0.5)

                    except ScraperError as e:
                        error_msg = f"Error scraping route {rota['numero']}: {e}"
                        self.logger.error(error_msg)
                        result["errors"].append(error_msg)

        except ScraperError as e:
            error_msg = f"Error scraping main page: {e}"
            self.logger.error(error_msg)
            result["errors"].append(error_msg)

        result["finished_at"] = datetime.utcnow().isoformat()
        return result

    def validate_rota(self, rota: RotaScrapedData) -> bool:
        """Validate route data before persisting."""
        required = ["numero", "nome"]
        return all(rota.get(field) for field in required)

    def validate_horario(self, horario: HorarioScrapedData) -> bool:
        """Validate schedule data before persisting."""
        if "dia_semana" not in horario or "hora" not in horario:
            return False

        dia = horario["dia_semana"]
        if not isinstance(dia, int) or dia < 0 or dia > 6:
            return False

        hora = horario["hora"]
        if not isinstance(hora, str):
            return False

        # Validate time format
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


class ExampleScraper(BaseScraper):
    """
    Example scraper implementation.
    This should be customized based on the actual website structure.
    """

    async def parse_rotas(self, html: str) -> list[RotaScrapedData]:
        """Parse routes from the company's website."""
        soup = self.parse_html(html)
        rotas = []

        # Example: Find route links in a table or list
        # This needs to be customized based on the actual HTML structure
        route_elements = soup.select(".route-item, tr.route, .linha")

        for elem in route_elements:
            numero = elem.select_one(".route-number, .numero")
            nome = elem.select_one(".route-name, .nome")
            link = elem.select_one("a[href]")

            if numero and nome:
                rota: RotaScrapedData = {
                    "numero": numero.get_text(strip=True),
                    "nome": nome.get_text(strip=True),
                    "origem": None,
                    "destino": None,
                    "tipo": None,
                    "url": link["href"] if link else None,
                }

                if self.validate_rota(rota):
                    rotas.append(rota)

        return rotas

    async def parse_horarios(self, html: str, rota_data: RotaScrapedData) -> list[HorarioScrapedData]:
        """Parse schedules from a route page."""
        soup = self.parse_html(html)
        horarios = []

        # Example: Find schedule tables
        # This needs to be customized based on the actual HTML structure
        schedule_tables = soup.select(".schedule-table, table.horarios")

        for table in schedule_tables:
            # Detect which day this table is for
            header = table.find_previous(["h2", "h3", "th"])
            dia_semana = None

            if header:
                header_text = header.get_text(strip=True).lower()
                for dia_nome, dia_num in DIAS_SEMANA_MAP.items():
                    if dia_nome in header_text:
                        dia_semana = dia_num
                        break

            # Parse times
            time_cells = table.select("td.time, .horario")
            for cell in time_cells:
                hora = cell.get_text(strip=True)

                # Clean up time format
                hora = hora.replace("h", ":").replace("H", ":")
                if ":" not in hora and len(hora) == 4:
                    hora = f"{hora[:2]}:{hora[2:]}"

                horario: HorarioScrapedData = {
                    "dia_semana": dia_semana if dia_semana is not None else 0,
                    "hora": hora,
                    "observacao": None,
                }

                if self.validate_horario(horario):
                    horarios.append(horario)

        return horarios
