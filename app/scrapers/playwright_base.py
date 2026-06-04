"""
Base scraper using Playwright for JavaScript-rendered pages.
"""

import asyncio
import hashlib
import random
from abc import ABC, abstractmethod
from datetime import datetime

from bs4 import BeautifulSoup
from playwright.async_api import Browser, Page, async_playwright
from playwright.async_api import TimeoutError as PlaywrightTimeout

from ..config import get_context_logger, get_settings
from ..custom_types import HorarioScrapedData, RotaScrapedData, ScrapeResult

settings = get_settings()


class PlaywrightScraperError(Exception):
    """Base exception for Playwright scraper errors."""

    pass


class PlaywrightScraperTimeoutError(PlaywrightScraperError):
    """Raised when scraping times out."""

    pass


class PlaywrightBaseScraper(ABC):
    """
    Base class for scrapers that need JavaScript rendering.

    Uses Playwright to render pages before parsing with BeautifulSoup.
    """

    def __init__(self, empresa_id: int, empresa_slug: str, base_url: str):
        self.empresa_id = empresa_id
        self.empresa_slug = empresa_slug
        self.base_url = base_url
        self.timeout = settings.scraper_timeout * 1000  # Playwright uses ms
        self.max_retries = settings.scraper_retry_attempts
        self.logger = get_context_logger(empresa_id=empresa_id, operation="scraping")
        from playwright.async_api import Playwright

        self._playwright: Playwright | None = None
        self._browser: Browser | None = None

    async def __aenter__(self):
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
            ],
        )
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()

    async def fetch_page(self, url: str, wait_selector: str | None = None) -> str:
        """
        Fetch a page with Playwright, waiting for JavaScript to render.

        Args:
            url: URL to fetch
            wait_selector: CSS selector to wait for before extracting content

        Returns:
            HTML content as string after JavaScript execution

        Raises:
            PlaywrightScraperTimeoutError: If page load times out
            PlaywrightScraperError: For other errors
        """
        if not self._browser:
            raise PlaywrightScraperError("Scraper not initialized. Use 'async with' context.")

        backoff_times = [1, 5, 15]  # seconds

        for attempt in range(self.max_retries):
            page: Page | None = None
            try:
                self.logger.info(f"Fetching URL with Playwright (attempt {attempt + 1}): {url}")

                page = await self._browser.new_page()

                # Set user agent
                await page.set_extra_http_headers(
                    {
                        "User-Agent": settings.scraper_user_agent,
                        "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
                    }
                )

                # Navigate and wait for network idle
                await page.goto(url, wait_until="networkidle", timeout=self.timeout)

                # Wait for specific selector if provided (wait for attached, not visible)
                if wait_selector:
                    await page.wait_for_selector(
                        wait_selector, state="attached", timeout=self.timeout
                    )

                # Small delay to ensure dynamic content is loaded
                await asyncio.sleep(1)

                # Get the rendered HTML
                html = await page.content()

                await page.close()
                return html

            except PlaywrightTimeout as e:
                self.logger.warning(f"Timeout on attempt {attempt + 1}: {e}")
                if page:
                    await page.close()
                if attempt < self.max_retries - 1:
                    wait_time = backoff_times[attempt] + random.uniform(0, 1)
                    self.logger.info(f"Waiting {wait_time:.1f}s before retry...")
                    await asyncio.sleep(wait_time)
                else:
                    raise PlaywrightScraperTimeoutError(
                        f"All {self.max_retries} attempts timed out"
                    )

            except Exception as e:
                self.logger.error(f"Error on attempt {attempt + 1}: {e}")
                if page:
                    await page.close()
                if attempt < self.max_retries - 1:
                    wait_time = backoff_times[attempt]
                    await asyncio.sleep(wait_time)
                else:
                    raise PlaywrightScraperError(f"Failed after {self.max_retries} attempts: {e}")

        raise PlaywrightScraperError("Unexpected error in fetch_page")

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
    async def parse_horarios(
        self, html: str, rota_data: RotaScrapedData
    ) -> list[HorarioScrapedData]:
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
            html = await self.fetch_page(self.base_url, self.get_wait_selector())
            rotas = await self.parse_rotas(html)
            result["rotas"] = rotas

            self.logger.info(f"Found {len(rotas)} routes")

            # Fetch schedules for each route
            for rota in rotas:
                url = rota.get("url")
                if url:
                    try:
                        horarios_html = await self.fetch_page(
                            url, self.get_horarios_wait_selector()
                        )
                        horarios = await self.parse_horarios(horarios_html, rota)
                        result["horarios"][rota["numero"]] = horarios
                        self.logger.info(f"Route {rota['numero']}: {len(horarios)} schedules")

                        # Delay between requests to be polite
                        await asyncio.sleep(1)

                    except PlaywrightScraperError as e:
                        error_msg = f"Error scraping route {rota['numero']}: {e}"
                        self.logger.error(error_msg)
                        result["errors"].append(error_msg)

        except PlaywrightScraperError as e:
            error_msg = f"Error scraping main page: {e}"
            self.logger.error(error_msg)
            result["errors"].append(error_msg)

        result["finished_at"] = datetime.utcnow().isoformat()
        return result

    def get_wait_selector(self) -> str | None:
        """Return CSS selector to wait for on main routes page. Override in subclass."""
        return None

    def get_horarios_wait_selector(self) -> str | None:
        """Return CSS selector to wait for on schedule pages. Override in subclass."""
        return None

    def validate_rota(self, rota: dict) -> bool:
        """Validate route data before persisting."""
        required = ["numero", "nome"]
        return all(rota.get(field) for field in required)

    def validate_horario(self, horario: dict) -> bool:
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
