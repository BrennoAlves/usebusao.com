"""Registro e seleção de scrapers por empresa de ônibus."""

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

# mapeamento de slug de empresa para a classe do scraper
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
    """Retorna instância do scraper configurado para o slug da empresa, ou None."""
    scraper_class = SCRAPER_REGISTRY.get(empresa_slug.lower())
    if scraper_class:
        return scraper_class(empresa_id, empresa_slug, base_url)
    return None
