"""
Scrapers module for bus company websites.
"""

from .base import BaseScraper, ScraperError, ScraperParseError, ScraperTimeoutError
from .delrei import DelReiScraper
from .dkn import DKNScraper
from .edilson import EdilsonScraper
from .playwright_base import (
    PlaywrightBaseScraper,
    PlaywrightScraperError,
    PlaywrightScraperTimeoutError,
)
from .presidente import PresidenteScraper

__all__ = [
    "BaseScraper",
    "ScraperError",
    "ScraperTimeoutError",
    "ScraperParseError",
    "PlaywrightBaseScraper",
    "PlaywrightScraperError",
    "PlaywrightScraperTimeoutError",
    "DelReiScraper",
    "DKNScraper",
    "EdilsonScraper",
    "PresidenteScraper",
]

# Registry of scrapers by empresa slug
SCRAPER_REGISTRY = {
    "viacao-del-rei": DelReiScraper,
    "del-rei": DelReiScraper,
    "delrei": DelReiScraper,
    "dkn": DKNScraper,
    "dkn-transporte": DKNScraper,
    "viacao-edilson": EdilsonScraper,
    "edilson": EdilsonScraper,
    "viacao-presidente": PresidenteScraper,
    "presidente": PresidenteScraper,
}


def get_scraper_for_empresa(empresa_slug: str, empresa_id: int, base_url: str):
    """
    Get the appropriate scraper instance for a company.

    Args:
        empresa_slug: The company's URL slug
        empresa_id: The company's database ID
        base_url: The company's website URL

    Returns:
        Scraper instance or None if no scraper is configured
    """
    scraper_class = SCRAPER_REGISTRY.get(empresa_slug.lower())
    if scraper_class:
        return scraper_class(empresa_id, empresa_slug, base_url)
    return None
