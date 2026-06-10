import pytest

from app.scrapers.dkn import DKNScraper


class TestDKNScraperUnit:
    @pytest.fixture
    def scraper(self):
        return DKNScraper(empresa_id=2, empresa_slug="dkn-transporte", base_url="http://test")

    def test_detectar_colunas_uses_shared_logic(self, scraper):
        """Scraper DKN usa detecção de headers compostos ('SEGUNDA À SEXTA-FEIRA')."""
        centro_x = 300.0
        palavras = [
            {"text": "SEGUNDA", "x0": 50, "top": 50},
            {"text": "À", "x0": 110, "top": 50},
            {"text": "SEXTA-FEIRA", "x0": 130, "top": 50},
            {"text": "SÁBADO", "x0": 200, "top": 50},
        ]
        colunas, _ = scraper._detectar_colunas(palavras, centro_x)
        tipos = [c["tipo"] for c in colunas]
        assert tipos.count("seg_sex") == 1, "Compound header should produce one seg_sex"
        assert "sabado" in tipos

    def test_classificar_coluna_boundary_based(self, scraper):
        """Scraper DKN classifica por limites de intervalo, não por centro mais próximo."""
        divisao_x = 300.0
        colunas = [
            {"lado": "direito", "tipo": "seg_sex", "x_min": 300, "x_max": 380, "x_centro": 320},
            {"lado": "direito", "tipo": "sabado", "x_min": 380, "x_max": 485, "x_centro": 440},
        ]
        # x=370 within seg_sex [300,380), should NOT be classified as sabado
        result = scraper._classificar_coluna(370, colunas, divisao_x)
        assert result is not None
        assert result["tipo"] == "seg_sex"

    def test_extract_info_from_pdf_origem_destino(self, scraper):
        """Scraper DKN extrai origem/destino do nome da rota no PDF."""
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
        info = scraper._extract_info_from_pdf(palavras, "118")
        assert info["origem"] is not None
        assert info["destino"] is not None

    def test_detectar_colunas_header_pair_division(self, scraper):
        """Pares de headers têm prioridade para divisão esquerda/direita."""
        centro_x = 300.0
        palavras = [
            {"text": "SEG", "x0": 50, "top": 50},
            {"text": "SAB", "x0": 150, "top": 50},
            {"text": "SEG", "x0": 350, "top": 50},
            {"text": "SAB", "x0": 450, "top": 50},
        ]
        colunas, divisao_x = scraper._detectar_colunas(palavras, centro_x)
        # Header pairs: SEG(50,350), SAB(150,450)
        # constraint_lo=max(50,150)=150, constraint_hi=min(350,450)=350
        assert divisao_x == 250.0
        esq = [c for c in colunas if c["lado"] == "esquerdo"]
        dir_cols = [c for c in colunas if c["lado"] == "direito"]
        assert len(esq) == 2
        assert len(dir_cols) == 2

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
            scraper._pdf_hashes[str(rota_data["numero"])] = "hash-pdf-201"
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
