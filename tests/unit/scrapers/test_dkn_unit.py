"""Testes do que é específico da DKN.

A leitura do PDF em si é testada em `test_pdf_utils.py`.
"""

import pytest

from app.scrapers.dkn import DKNScraper, extrair_info_do_pdf


class TestExtrairInfoDoPdf:
    def test_origem_destino_do_titulo(self):
        """Título 'LINHA X - ORIGEM / DESTINO' vira origem e destino."""
        palavras = [
            {"text": "LINHA", "x0": 10, "top": 10},
            {"text": "118", "x0": 50, "top": 10},
            {"text": "-", "x0": 70, "top": 10},
            {"text": "RIO", "x0": 90, "top": 10},
            {"text": "DAS", "x0": 110, "top": 10},
            {"text": "MORTES", "x0": 130, "top": 10},
            {"text": "/", "x0": 170, "top": 10},
            {"text": "RODOVIÁRIA", "x0": 190, "top": 10},
            {"text": "08:00", "x0": 10, "top": 80},
        ]
        info = extrair_info_do_pdf(palavras, "118")
        assert info["nome"] == "RIO DAS MORTES / RODOVIÁRIA"
        assert info["origem"] == "RIO DAS MORTES"
        assert info["destino"] == "RODOVIÁRIA"

    def test_titulo_de_outra_linha_ignorado(self):
        """Só o título cujo número bate com a rota vale."""
        palavras = [
            {"text": "LINHA", "x0": 10, "top": 10},
            {"text": "999", "x0": 50, "top": 10},
            {"text": "-", "x0": 70, "top": 10},
            {"text": "OUTRA", "x0": 90, "top": 10},
        ]
        assert extrair_info_do_pdf(palavras, "118")["nome"] is None


class TestScrapeAll:
    @pytest.fixture
    def scraper(self):
        return DKNScraper(empresa_id=2, empresa_slug="dkn-transporte", base_url="http://test")

    @pytest.mark.asyncio
    async def test_scrape_all_inclui_hash_pdf_por_rota(self, scraper, monkeypatch):
        async def _fake_fetch_page(_url, _wait_selector=None):
            return "<html></html>"

        async def _fake_parse_rotas(_html):
            return [
                {
                    "numero": "201",
                    "nome": "Linha 201",
                    "url": "https://example.com/201.pdf",
                }
            ]

        async def _fake_parse_horarios(_html, rota_data):
            scraper.pdf_hashes[str(rota_data["numero"])] = "hash-pdf-201"
            return [{"dia_semana": 1, "hora": "09:00"}]

        async def _fake_sleep(_seconds):
            return None

        monkeypatch.setattr(scraper, "fetch_page", _fake_fetch_page)
        monkeypatch.setattr(scraper, "parse_rotas", _fake_parse_rotas)
        monkeypatch.setattr(scraper, "parse_horarios", _fake_parse_horarios)
        monkeypatch.setattr("app.scrapers.dkn.asyncio.sleep", _fake_sleep)

        result = await scraper.scrape_all()

        assert result["hashes"]["201"] == "hash-pdf-201"
        assert "201" in result["horarios"]
