import pytest
from unittest.mock import MagicMock
from app.scrapers.delrei import DelReiScraper
from app.scrapers.constants import HEADER_SEG_SEX, HEADER_SABADO, HEADER_DOMINGO

class TestDelReiScraperUnit:
    @pytest.fixture
    def scraper(self):
        """Creates a scraper instance with mocked dependencies."""
        # We don't need real playwright or DB for these unit tests
        scraper = DelReiScraper(empresa_id=1, empresa_slug="test", base_url="http://test")
        return scraper

    def test_detectar_colunas_simple(self, scraper):
        """Test detection of simple 3-column layout (Left side only)."""
        # Mock words from PDF (x positions are roughly: Weekday=50, Sat=150, Sun=250)
        # Center X is 300
        centro_x = 300.0
        
        palavras = [
            {'text': 'SEGUNDA', 'x0': 50, 'top': 50},
            {'text': 'SÁBADO', 'x0': 150, 'top': 50},
            {'text': 'DOMINGO', 'x0': 250, 'top': 50},
        ]
        
        colunas = scraper._detectar_colunas(palavras, centro_x)
        
        assert len(colunas) == 3
        # Sorted by X position
        assert colunas[0]['tipo'] == 'seg_sex'
        assert colunas[1]['tipo'] == 'sabado'
        assert colunas[2]['tipo'] == 'domingo'
        
        assert colunas[0]['lado'] == 'esquerdo'
        
    def test_detectar_colunas_double_sided(self, scraper):
        """Test detection of layout with both sides (Left and Right)."""
        # Weekday Left=50, Right=350. Center=300.
        centro_x = 300.0
        
        palavras = [
            # Left Headers
            {'text': 'SEG', 'x0': 50, 'top': 50},
            {'text': 'SAB', 'x0': 150, 'top': 50},
            # Right Headers
            {'text': 'SEG', 'x0': 350, 'top': 50},
            {'text': 'SAB', 'x0': 450, 'top': 50},
        ]
        
        colunas = scraper._detectar_colunas(palavras, centro_x)
        
        # Expect 4 columns (Dom is missing in this test case to verify partial detection)
        assert len(colunas) == 4
        
        esq = [c for c in colunas if c['lado'] == 'esquerdo']
        dir = [c for c in colunas if c['lado'] == 'direito']
        
        assert len(esq) == 2
        assert len(dir) == 2
        
        assert esq[0]['tipo'] == 'seg_sex'
        assert dir[0]['tipo'] == 'seg_sex'
        assert dir[0]['x_min'] == centro_x # Right side starts at center

    def test_extract_info_from_pdf_basic(self, scraper):
        """Test extraction of basic route info."""
        palavras = [
            {'text': 'LINHA', 'x0': 10, 'top': 10},
            {'text': '100', 'x0': 50, 'top': 10},
            {'text': '-', 'x0': 70, 'top': 10},
            {'text': 'CENTRO', 'x0': 90, 'top': 10},
            {'text': '/', 'x0': 130, 'top': 10},
            {'text': 'BAIRRO', 'x0': 150, 'top': 10},
            {'text': '08:00', 'x0': 10, 'top': 80},
            {'text': 'FERIADOS NORMAL', 'x0': 10, 'top': 100},
        ]

        info = scraper._extract_info_from_pdf(palavras, "100")

        assert info['nome'] == 'CENTRO / BAIRRO'
        assert info['origem'] == 'CENTRO'
        assert info['destino'] == 'BAIRRO'
        assert 'FERIADOS NORMAL' in info['observacoes']

    def test_extrair_observacoes_blacklist(self, scraper):
        """Test that blacklisted terms are ignored in observations."""
        lines = [
            "08:00 09:00 10:00",  # Time line (marks end of schedule area)
            "HORARIO SUJEITO A ALTERACAO", # Should keep
            "PARA SABER QUAIS OUTRAS LINHAS ATENDEM", # Should ignore (blacklist)
            "LEGENDA IMPORTANTE SOBRE A ROTA", # Should keep
        ]

        obs = scraper._extrair_observacoes(lines)

        assert "HORARIO SUJEITO A ALTERACAO" in obs
        assert "PARA SABER QUAIS OUTRAS LINHAS" not in obs

    def test_detectar_colunas_sexta_feira(self, scraper):
        """Test handling of 'SEXTA-FEIRA' as weekday header."""
        centro_x = 300.0
        palavras = [
            {'text': 'SEXTA-FEIRA', 'x0': 50, 'top': 50}, # Should be treated as seg_sex
        ]
        
        colunas = scraper._detectar_colunas(palavras, centro_x)
        
        assert len(colunas) == 1
        assert colunas[0]['tipo'] == 'seg_sex'
