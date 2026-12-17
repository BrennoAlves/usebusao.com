"""Type definitions for usebusao.com."""

from typing import NotRequired, TypedDict


class RotaScrapedData(TypedDict):
    """Data structure for a scraped route."""

    numero: str
    nome: str
    origem: NotRequired[str | None]
    destino: NotRequired[str | None]
    tipo: NotRequired[str | None]
    url: NotRequired[str | None]
    descricao: NotRequired[str | None]
    observacoes: NotRequired[str | None]


class HorarioScrapedData(TypedDict):
    """Data structure for a scraped schedule."""

    dia_semana: int
    hora: str
    observacao: NotRequired[str | None]
    nota: NotRequired[str | None]


class ScrapeResult(TypedDict):
    """Result from a scraping operation."""

    rotas: list[RotaScrapedData]
    horarios: dict[str, list[HorarioScrapedData]]
    hashes: dict[str, str]
    errors: list[str]
    # Número de toda linha que a fonte publica hoje, com ou sem horário lido.
    # Ausente quando a página de listagem falhou — aí nada pode ser inferido.
    listadas: NotRequired[list[str]]
    started_at: NotRequired[str]
    finished_at: NotRequired[str]


class DiffStats(TypedDict):
    """Statistics from a diff operation."""

    adicoes: int
    remocoes: int
    alteracoes: int


class ScrapingDetail(TypedDict):
    """Detail of a single company scraping result."""

    empresa_id: int
    empresa_slug: str
    success: bool
    rotas_updated: NotRequired[int]
    horarios_updated: NotRequired[int]
    error: NotRequired[str]


class ScrapingResults(TypedDict):
    """Overall scraping results."""

    success: int
    errors: int
    details: list[ScrapingDetail]
