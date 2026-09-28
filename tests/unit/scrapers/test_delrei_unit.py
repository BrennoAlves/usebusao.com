"""Testes do que é específico da Del Rei.

A leitura do PDF em si (colunas, notas, observações) é testada em
`test_pdf_utils.py`, inclusive ponta a ponta a partir de bytes de PDF.
"""

import pytest

from app.scrapers.delrei import DelReiScraper, extrair_info_do_pdf


class TestExtrairInfoDoPdf:
    def test_nome_origem_destino_do_titulo(self):
        """Título 'LINHA X - ORIGEM / DESTINO' vira nome, origem e destino."""
        palavras = [
            {"text": "LINHA", "x0": 10, "top": 10},
            {"text": "100", "x0": 50, "top": 10},
            {"text": "-", "x0": 70, "top": 10},
            {"text": "CENTRO", "x0": 90, "top": 10},
            {"text": "/", "x0": 130, "top": 10},
            {"text": "BAIRRO", "x0": 150, "top": 10},
            {"text": "08:00", "x0": 10, "top": 80},
            {"text": "FERIADOS NORMAL", "x0": 10, "top": 100},
        ]

        info = extrair_info_do_pdf(palavras, "100")

        assert info["nome"] == "CENTRO / BAIRRO"
        assert info["origem"] == "CENTRO"
        assert info["destino"] == "BAIRRO"

    def test_titulo_com_contrabarra(self):
        """Regressão (linha 137): 'BIQUINHA\\IF-SUDESTE' ficava sem origem e destino.

        Sem as pontas, os dois sentidos saíam como "Saída da Cidade" e
        "Saída do Trevo", que não dizem nada a quem pega o ônibus.
        """
        palavras = [
            {"text": "LINHA", "x0": 10, "top": 10},
            {"text": "137", "x0": 50, "top": 10},
            {"text": "-", "x0": 70, "top": 10},
            {"text": "BIQUINHA\\IF-SUDESTE", "x0": 90, "top": 10},
            {"text": "08:00", "x0": 10, "top": 80},
        ]

        info = extrair_info_do_pdf(palavras, "137")

        assert info["origem"] == "BIQUINHA"
        assert info["destino"] == "IF-SUDESTE"

    def test_itinerario_via_vira_descricao(self):
        """'ORIGEM / DESTINO - VIA X' guarda o itinerário na descrição."""
        palavras = [
            {"text": "LINHA", "x0": 10, "top": 10},
            {"text": "100", "x0": 50, "top": 10},
            {"text": "-", "x0": 70, "top": 10},
            {"text": "CENTRO", "x0": 90, "top": 10},
            {"text": "/", "x0": 130, "top": 10},
            {"text": "BAIRRO", "x0": 150, "top": 10},
            {"text": "-", "x0": 200, "top": 10},
            {"text": "VIA", "x0": 220, "top": 10},
            {"text": "PONTE", "x0": 250, "top": 10},
            {"text": "08:00", "x0": 10, "top": 80},
        ]

        info = extrair_info_do_pdf(palavras, "100")

        assert info["nome"] == "CENTRO / BAIRRO"
        assert info["descricao"] == "VIA PONTE"

    def test_nome_que_e_comunicado_e_descartado(self):
        """PDF de aviso não pode virar nome de rota."""
        palavras = [
            {"text": "LINHA", "x0": 10, "top": 10},
            {"text": "100", "x0": 50, "top": 10},
            {"text": "-", "x0": 70, "top": 10},
            {"text": "PREZADOS", "x0": 90, "top": 10},
            {"text": "USUARIOS", "x0": 150, "top": 10},
        ]

        assert extrair_info_do_pdf(palavras, "100")["nome"] is None


class TestScrapeAll:
    @pytest.fixture
    def scraper(self):
        """Cria instância do scraper sem dependências reais de Playwright ou BD."""
        return DelReiScraper(empresa_id=1, empresa_slug="test", base_url="http://test")

    @pytest.mark.asyncio
    async def test_scrape_all_inclui_hash_pdf_por_rota(self, scraper, monkeypatch):
        async def _fake_fetch_page(_url, _wait_selector=None):
            return "<html></html>"

        async def _fake_parse_rotas(_html):
            return [
                {
                    "numero": "101",
                    "nome": "Linha 101",
                    "url": "https://example.com/101.pdf",
                }
            ]

        async def _fake_parse_horarios(_html, rota_data):
            scraper.pdf_hashes[str(rota_data["numero"])] = "hash-pdf-101"
            return [{"dia_semana": 0, "hora": "08:00"}]

        async def _fake_sleep(_seconds):
            return None

        monkeypatch.setattr(scraper, "fetch_page", _fake_fetch_page)
        monkeypatch.setattr(scraper, "parse_rotas", _fake_parse_rotas)
        monkeypatch.setattr(scraper, "parse_horarios", _fake_parse_horarios)
        monkeypatch.setattr("app.scrapers.pdf_utils.asyncio.sleep", _fake_sleep)

        result = await scraper.scrape_all()

        assert result["hashes"]["101"] == "hash-pdf-101"
        assert "101" in result["horarios"]

    @pytest.mark.asyncio
    async def test_rota_sem_horarios_fica_de_fora(self, scraper, monkeypatch):
        """PDF que não rendeu horário não entra no resultado — publicaria quadro vazio."""

        async def _fake_fetch_page(_url, _wait_selector=None):
            return "<html></html>"

        async def _fake_parse_rotas(_html):
            return [
                {"numero": "101", "nome": "Linha 101", "url": "https://example.com/101.pdf"},
                {"numero": "102", "nome": "Linha 102", "url": "https://example.com/102.pdf"},
            ]

        async def _fake_parse_horarios(_html, rota_data):
            if rota_data["numero"] == "102":
                return []
            return [{"dia_semana": 0, "hora": "08:00"}]

        async def _fake_sleep(_seconds):
            return None

        monkeypatch.setattr(scraper, "fetch_page", _fake_fetch_page)
        monkeypatch.setattr(scraper, "parse_rotas", _fake_parse_rotas)
        monkeypatch.setattr(scraper, "parse_horarios", _fake_parse_horarios)
        monkeypatch.setattr("app.scrapers.pdf_utils.asyncio.sleep", _fake_sleep)

        result = await scraper.scrape_all()

        assert [r["numero"] for r in result["rotas"]] == ["101"]
        assert "102" not in result["horarios"]
