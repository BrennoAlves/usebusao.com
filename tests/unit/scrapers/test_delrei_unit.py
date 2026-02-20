import pytest
from unittest.mock import MagicMock
from app.scrapers.delrei import DelReiScraper
from app.scrapers.constants import HEADER_SEG_SEX, HEADER_SABADO, HEADER_DOMINGO
from app.scrapers.pdf_utils import construir_definicoes_colunas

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

        colunas, divisao_x = scraper._detectar_colunas(palavras, centro_x)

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

        colunas, divisao_x = scraper._detectar_colunas(palavras, centro_x)

        # Expect 4 columns (Dom is missing in this test case to verify partial detection)
        assert len(colunas) == 4

        esq = [c for c in colunas if c['lado'] == 'esquerdo']
        dir_cols = [c for c in colunas if c['lado'] == 'direito']

        assert len(esq) == 2
        assert len(dir_cols) == 2

        assert esq[0]['tipo'] == 'seg_sex'
        assert dir_cols[0]['tipo'] == 'seg_sex'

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

        colunas, _ = scraper._detectar_colunas(palavras, centro_x)

        assert len(colunas) == 1
        assert colunas[0]['tipo'] == 'seg_sex'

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
            scraper._pdf_hashes[str(rota_data["numero"])] = "hash-pdf-101"
            return [{"dia_semana": 0, "hora": "08:00"}]

        async def _fake_sleep(_seconds):
            return None

        monkeypatch.setattr(scraper, "fetch_page", _fake_fetch_page)
        monkeypatch.setattr(scraper, "parse_rotas", _fake_parse_rotas)
        monkeypatch.setattr(scraper, "parse_horarios", _fake_parse_horarios)
        monkeypatch.setattr("app.scrapers.delrei.asyncio.sleep", _fake_sleep)

        result = await scraper.scrape_all()

        assert result["hashes"]["101"] == "hash-pdf-101"
        assert "101" in result["horarios"]


    def test_detectar_colunas_compound_header_segunda_a_sexta(self, scraper):
        """Test that 'SEGUNDA À SEXTA-FEIRA' is treated as a single seg_sex header."""
        centro_x = 300.0
        palavras = [
            {'text': 'SEGUNDA', 'x0': 50, 'top': 50},
            {'text': 'À', 'x0': 110, 'top': 50},
            {'text': 'SEXTA-FEIRA', 'x0': 130, 'top': 50},
            {'text': 'SÁBADO', 'x0': 200, 'top': 50},
        ]

        colunas, _ = scraper._detectar_colunas(palavras, centro_x)

        assert len(colunas) == 2
        tipos = [c['tipo'] for c in colunas]
        assert tipos.count('seg_sex') == 1, "SEGUNDA À SEXTA-FEIRA should produce one seg_sex, not two"
        assert 'sabado' in tipos

    def test_detectar_colunas_compound_header_domingo_e_feriado(self, scraper):
        """Test that 'DOMINGO E FERIADO' is treated as a single domingo header."""
        centro_x = 300.0
        palavras = [
            {'text': 'SEG', 'x0': 50, 'top': 50},
            {'text': 'SÁBADO', 'x0': 150, 'top': 50},
            {'text': 'DOMINGO', 'x0': 230, 'top': 50},
            {'text': 'E', 'x0': 270, 'top': 50},
            {'text': 'FERIADO', 'x0': 280, 'top': 50},
        ]

        colunas, _ = scraper._detectar_colunas(palavras, centro_x)

        assert len(colunas) == 3
        tipos = [c['tipo'] for c in colunas]
        assert tipos.count('domingo') == 1, "DOMINGO E FERIADO should produce one domingo, not treat FERIADO separately"

    def test_detectar_colunas_header_pair_division(self, scraper):
        """Test that header pairs are used for left/right division (highest priority)."""
        centro_x = 300.0
        palavras = [
            # Two SAÍDA labels on the same line
            {'text': 'SAÍDA', 'x0': 30, 'top': 30},
            {'text': 'SAÍDA', 'x0': 330, 'top': 30},
            # Headers with pairs: SEG@50,350 and SAB@150,450
            {'text': 'SEG', 'x0': 50, 'top': 50},
            {'text': 'SAB', 'x0': 150, 'top': 50},
            {'text': 'SEG', 'x0': 350, 'top': 50},
            {'text': 'SAB', 'x0': 450, 'top': 50},
        ]

        colunas, divisao_x = scraper._detectar_colunas(palavras, centro_x)

        # Header pairs: constraint_lo=max(50,150)=150, constraint_hi=min(350,450)=350
        # Division = midpoint = 250.0 (header pairs take priority over SAÍDA)
        assert divisao_x == 250.0

        esq = [c for c in colunas if c['lado'] == 'esquerdo']
        dir_cols = [c for c in colunas if c['lado'] == 'direito']
        assert len(esq) == 2
        assert len(dir_cols) == 2

    def test_detectar_colunas_saida_fallback(self, scraper):
        """Test that SAÍDA labels are used when no header pairs exist."""
        centro_x = 300.0
        palavras = [
            # Two SAÍDA labels on the same line
            {'text': 'SAÍDA', 'x0': 30, 'top': 30},
            {'text': 'SAÍDA', 'x0': 330, 'top': 30},
            # Only one SEG header (no pairs)
            {'text': 'SEG', 'x0': 50, 'top': 50},
            {'text': 'SAB', 'x0': 150, 'top': 50},
        ]

        colunas, divisao_x = scraper._detectar_colunas(palavras, centro_x)

        # No header pairs → SAÍDA midpoint: (30+330)/2 = 180
        assert divisao_x == 180.0


class TestClassificarColuna:
    """Tests for _classificar_coluna - the column classification method.

    This tests the fix for the critical bug where right-side weekday
    schedules were misclassified as Saturday due to closest-center matching.
    """

    @pytest.fixture
    def scraper(self):
        return DelReiScraper(empresa_id=1, empresa_slug="test", base_url="http://test")

    @pytest.fixture
    def colunas_duplo_lado(self):
        """Simulates a real PDF layout with both sides and 3 columns each.

        Layout (midpoint boundaries):
          Left side (0-300):  seg_sex@30, sabado@140, domingo@220
            seg_sex: [0, 85)  sabado: [85, 180)  domingo: [180, 300)
          Right side (300+):  seg_sex@320, sabado@440, domingo@530
            seg_sex: [300, 380)  sabado: [380, 485)  domingo: [485, 9999)
        """
        divisao_x = 300.0
        return [
            # Left side (midpoint boundaries)
            {'lado': 'esquerdo', 'tipo': 'seg_sex', 'x_min': 0, 'x_max': 85, 'x_centro': 30},
            {'lado': 'esquerdo', 'tipo': 'sabado', 'x_min': 85, 'x_max': 180, 'x_centro': 140},
            {'lado': 'esquerdo', 'tipo': 'domingo', 'x_min': 180, 'x_max': 300, 'x_centro': 220},
            # Right side (midpoint boundaries)
            {'lado': 'direito', 'tipo': 'seg_sex', 'x_min': 300, 'x_max': 380, 'x_centro': 320},
            {'lado': 'direito', 'tipo': 'sabado', 'x_min': 380, 'x_max': 485, 'x_centro': 440},
            {'lado': 'direito', 'tipo': 'domingo', 'x_min': 485, 'x_max': 9999, 'x_centro': 530},
        ], divisao_x

    def test_right_side_first_weekday_subcolumn(self, scraper, colunas_duplo_lado):
        """Time in first weekday sub-column on right side → seg_sex."""
        colunas, divisao_x = colunas_duplo_lado
        result = scraper._classificar_coluna(330, colunas, divisao_x)
        assert result is not None
        assert result['tipo'] == 'seg_sex'
        assert result['lado'] == 'direito'

    def test_right_side_second_weekday_subcolumn_bug_case(self, scraper, colunas_duplo_lado):
        """Time in SECOND weekday sub-column, closer to Saturday header → must still be seg_sex.

        This is the exact bug case: x=370 is closer to sabado center (440)
        than seg_sex center (320), but falls within seg_sex boundary [300, 380).
        """
        colunas, divisao_x = colunas_duplo_lado
        result = scraper._classificar_coluna(370, colunas, divisao_x)
        assert result is not None
        assert result['tipo'] == 'seg_sex', (
            f"Expected seg_sex but got {result['tipo']}. "
            f"This is the critical bug: second weekday sub-column must not be classified as Saturday."
        )

    def test_right_side_saturday(self, scraper, colunas_duplo_lado):
        """Time at Saturday header position → sabado."""
        colunas, divisao_x = colunas_duplo_lado
        result = scraper._classificar_coluna(450, colunas, divisao_x)
        assert result is not None
        assert result['tipo'] == 'sabado'

    def test_right_side_sunday(self, scraper, colunas_duplo_lado):
        """Time at Sunday position → domingo."""
        colunas, divisao_x = colunas_duplo_lado
        result = scraper._classificar_coluna(540, colunas, divisao_x)
        assert result is not None
        assert result['tipo'] == 'domingo'

    def test_left_side_weekday(self, scraper, colunas_duplo_lado):
        """Time on left side weekday column."""
        colunas, divisao_x = colunas_duplo_lado
        result = scraper._classificar_coluna(50, colunas, divisao_x)
        assert result is not None
        assert result['tipo'] == 'seg_sex'
        assert result['lado'] == 'esquerdo'

    def test_left_side_saturday(self, scraper, colunas_duplo_lado):
        """Time on left side Saturday column."""
        colunas, divisao_x = colunas_duplo_lado
        result = scraper._classificar_coluna(160, colunas, divisao_x)
        assert result is not None
        assert result['tipo'] == 'sabado'
        assert result['lado'] == 'esquerdo'

    def test_empty_columns_returns_none(self, scraper):
        """No columns defined → returns None."""
        result = scraper._classificar_coluna(100, [], 300)
        assert result is None

    def test_no_columns_for_side_returns_none(self, scraper):
        """No columns for the detected side → returns None."""
        colunas = [
            {'lado': 'esquerdo', 'tipo': 'seg_sex', 'x_min': 0, 'x_max': 200, 'x_centro': 50},
        ]
        # x_pos=400 > centro_x=300 → 'direito', but no right columns exist
        result = scraper._classificar_coluna(400, colunas, 300)
        assert result is None

    def test_boundary_edge_exact_x_min(self, scraper, colunas_duplo_lado):
        """Time exactly at x_min of sabado column → sabado (inclusive lower bound)."""
        colunas, divisao_x = colunas_duplo_lado
        result = scraper._classificar_coluna(380, colunas, divisao_x)
        assert result is not None
        assert result['tipo'] == 'sabado'

    def test_boundary_edge_just_before_x_max(self, scraper, colunas_duplo_lado):
        """Time just before x_max of seg_sex → still seg_sex (exclusive upper bound)."""
        colunas, divisao_x = colunas_duplo_lado
        result = scraper._classificar_coluna(379.9, colunas, divisao_x)
        assert result is not None
        assert result['tipo'] == 'seg_sex'


class TestConstruirDefinicoesColunas:
    """Tests for construir_definicoes_colunas - boundary calculation."""

    def test_boundaries_are_contiguous_right_side(self):
        """Right-side column boundaries must be contiguous (no overlaps, no gaps)."""
        cabecalhos = {
            'seg_sex': [50, 350],   # Left=50, Right=350
            'sabado': [150, 450],   # Left=150, Right=450
            'domingo': [230, 540],  # Left=230, Right=540
        }
        centro_x = 300.0
        colunas = construir_definicoes_colunas(cabecalhos, centro_x)
        dir_cols = sorted(
            [c for c in colunas if c['lado'] == 'direito'],
            key=lambda c: c['x_min']
        )

        assert len(dir_cols) == 3

        # Each column's x_min must equal the previous column's x_max (contiguous midpoint boundaries)
        for i in range(1, len(dir_cols)):
            assert dir_cols[i]['x_min'] == dir_cols[i - 1]['x_max'], (
                f"Gap/overlap between {dir_cols[i-1]['tipo']} and {dir_cols[i]['tipo']}: "
                f"x_max={dir_cols[i-1]['x_max']}, next x_min={dir_cols[i]['x_min']}"
            )

    def test_boundaries_are_contiguous_left_side(self):
        """Left-side column boundaries must be contiguous."""
        cabecalhos = {
            'seg_sex': [50, 350],
            'sabado': [150, 450],
            'domingo': [230, 540],
        }
        centro_x = 300.0
        colunas = construir_definicoes_colunas(cabecalhos, centro_x)
        esq_cols = sorted(
            [c for c in colunas if c['lado'] == 'esquerdo'],
            key=lambda c: c['x_min']
        )

        assert len(esq_cols) == 3

        for i in range(1, len(esq_cols)):
            assert esq_cols[i]['x_min'] == esq_cols[i - 1]['x_max'], (
                f"Gap/overlap between {esq_cols[i-1]['tipo']} and {esq_cols[i]['tipo']}: "
                f"x_max={esq_cols[i-1]['x_max']}, next x_min={esq_cols[i]['x_min']}"
            )

    def test_boundaries_use_midpoints(self):
        """Boundaries between adjacent columns use midpoints between headers."""
        # Two-sided layout: left seg_sex@50, sab@150, dom@230 | right seg_sex@350, sab@450, dom@540
        cabecalhos = {
            'seg_sex': [50, 350],
            'sabado': [150, 450],
            'domingo': [230, 540],
        }
        centro_x = 300.0
        colunas = construir_definicoes_colunas(cabecalhos, centro_x)

        dir_cols = sorted(
            [c for c in colunas if c['lado'] == 'direito'],
            key=lambda c: c['x_min']
        )
        assert len(dir_cols) == 3

        # seg_sex@350 → sabado@450: boundary at midpoint (350+450)/2 = 400
        assert dir_cols[0]['tipo'] == 'seg_sex'
        assert dir_cols[0]['x_max'] == (350 + 450) / 2  # 400.0

        # sabado@450 → domingo@540: boundary at midpoint (450+540)/2 = 495
        assert dir_cols[1]['tipo'] == 'sabado'
        assert dir_cols[1]['x_min'] == dir_cols[0]['x_max']  # contiguous
        assert dir_cols[1]['x_max'] == (450 + 540) / 2  # 495.0
