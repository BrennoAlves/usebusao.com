"""Tests for the types module."""
from app.custom_types import (
    RotaScrapedData,
    HorarioScrapedData,
    ScrapeResult,
    DiffStats,
    ScrapingDetail,
    ScrapingResults,
)


class TestTypedDicts:
    """Tests to verify TypedDict structures work correctly."""

    def test_rota_scraped_data(self):
        """Test RotaScrapedData structure."""
        rota: RotaScrapedData = {
            "numero": "100",
            "nome": "TREVO/CIDADE",
            "origem": "TREVO",
            "destino": "CIDADE",
        }
        assert rota["numero"] == "100"
        assert rota["nome"] == "TREVO/CIDADE"

    def test_rota_scraped_data_minimal(self):
        """Test RotaScrapedData with only required fields."""
        rota: RotaScrapedData = {
            "numero": "100",
            "nome": "Test Route",
        }
        assert rota["numero"] == "100"

    def test_horario_scraped_data(self):
        """Test HorarioScrapedData structure."""
        horario: HorarioScrapedData = {
            "dia_semana": 0,
            "hora": "08:30",
            "observacao": "Via Centro",
        }
        assert horario["dia_semana"] == 0
        assert horario["hora"] == "08:30"

    def test_scrape_result(self):
        """Test ScrapeResult structure."""
        result: ScrapeResult = {
            "rotas": [{"numero": "100", "nome": "Test"}],
            "horarios": {"100": [{"dia_semana": 0, "hora": "08:00"}]},
            "errors": [],
        }
        assert len(result["rotas"]) == 1
        assert "100" in result["horarios"]

    def test_diff_stats(self):
        """Test DiffStats structure."""
        stats: DiffStats = {
            "adicoes": 5,
            "remocoes": 2,
            "alteracoes": 1,
        }
        assert stats["adicoes"] == 5
        assert stats["remocoes"] == 2
        assert stats["alteracoes"] == 1

    def test_scraping_detail(self):
        """Test ScrapingDetail structure."""
        detail: ScrapingDetail = {
            "empresa_id": 1,
            "empresa_slug": "test-empresa",
            "success": True,
            "rotas_updated": 10,
            "horarios_updated": 50,
        }
        assert detail["success"] is True
        assert detail["rotas_updated"] == 10

    def test_scraping_results(self):
        """Test ScrapingResults structure."""
        results: ScrapingResults = {
            "success": 1,
            "errors": 0,
            "details": [
                {
                    "empresa_id": 1,
                    "empresa_slug": "test",
                    "success": True,
                }
            ],
        }
        assert results["success"] == 1
        assert len(results["details"]) == 1
