"""Exceções compartilhadas pelos scrapers.

Vive em módulo próprio (e não dentro de ``playwright_base``) só para que as
bases de scraper possam herdar de ``ScraperError`` sem import circular. Com um
ancestral comum, o orquestrador captura um único tipo de erro de scraping.
"""


class ScraperError(Exception):
    """Erro genérico de scraping."""
