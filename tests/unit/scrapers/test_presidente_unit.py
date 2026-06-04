"""
Testes unitários para o PresidenteScraper.

Testa o parse_rotas (parsing de HTML com Elementor Toggle) e o
_extract_info_from_pdf (extração de nomes/labels dos PDFs da Presidente).
O parsing de PDF em si é herdado do DelReiScraper e já tem testes.
"""

from unittest.mock import MagicMock

import pytest

from app.scrapers.presidente import PresidenteScraper


class TestPresidenteScraperUnit:
    """Testes unitários para PresidenteScraper."""

    @pytest.fixture
    def scraper(self):
        """Cria uma instância do scraper com dependências mockadas."""
        s = PresidenteScraper.__new__(PresidenteScraper)
        s.empresa_id = 99
        s.empresa_slug = "viacao-presidente"
        s.base_url = "https://presidentesjdr.com.br/"
        s.logger = MagicMock()
        return s

    def test_get_wait_selector(self, scraper):
        """Deve retornar seletor para Elementor Toggle."""
        assert scraper.get_wait_selector() == ".elementor-toggle-item"

    @pytest.mark.asyncio
    async def test_parse_rotas_com_toggles(self, scraper):
        """Deve extrair rotas de toggles do Elementor corretamente."""
        html = """
        <div class="elementor-toggle">
            <div class="elementor-toggle-item">
                <div class="elementor-tab-title elementor-toggle-title" id="tab-1">
                    3071. CONCEIÇÃO DA BARRA DE MINAS / SÃO JOÃO DEL REI
                </div>
                <div class="elementor-tab-content" id="content-1">
                    <a href="https://presidentesjdr.com.br/linhas/3071.pdf">Visualizar Linha</a>
                </div>
            </div>
            <div class="elementor-toggle-item">
                <div class="elementor-tab-title elementor-toggle-title" id="tab-2">
                    3134. CORONEL XAVIER CHAVES - SÃO JOÃO DEL REI
                </div>
                <div class="elementor-tab-content" id="content-2">
                    <a href="https://presidentesjdr.com.br/linhas/3134.pdf">Visualizar Linha</a>
                </div>
            </div>
        </div>
        """
        rotas = await scraper.parse_rotas(html)

        assert len(rotas) == 2
        assert rotas[0]["numero"] == "3071"
        assert rotas[0]["url"] == "https://presidentesjdr.com.br/linhas/3071.pdf"
        assert rotas[1]["numero"] == "3134"
        assert rotas[1]["url"] == "https://presidentesjdr.com.br/linhas/3134.pdf"

    @pytest.mark.asyncio
    async def test_parse_rotas_numero_com_sufixo(self, scraper):
        """Deve extrair números de rota com sufixo (ex: 3825.A)."""
        html = """
        <div class="elementor-toggle">
            <div class="elementor-toggle-item">
                <div class="elementor-tab-title elementor-toggle-title">
                    3825.A. SÃO JOÃO DEL REI - RESENDE COSTA - VIA BR383
                </div>
                <div class="elementor-tab-content">
                    <a href="https://presidentesjdr.com.br/linhas/3825.A.pdf">Visualizar Linha</a>
                </div>
            </div>
        </div>
        """
        rotas = await scraper.parse_rotas(html)

        assert len(rotas) == 1
        assert rotas[0]["numero"] == "3825.A"
        assert rotas[0]["url"] == "https://presidentesjdr.com.br/linhas/3825.A.pdf"

    @pytest.mark.asyncio
    async def test_parse_rotas_3825_e_3825A_coexistem(self, scraper):
        """Deve extrair 3825 e 3825.A como rotas distintas com URLs diferentes."""
        html = """
        <div class="elementor-toggle">
            <div class="elementor-toggle-item">
                <div class="elementor-tab-title elementor-toggle-title">
                    3825. SÃO JOÃO DEL REI - RESENDE COSTA - VIA CEL. XAVIER CHAVES
                </div>
                <div class="elementor-tab-content">
                    <a href="https://presidentesjdr.com.br/linhas/3825.pdf">Visualizar Linha</a>
                </div>
            </div>
            <div class="elementor-toggle-item">
                <div class="elementor-tab-title elementor-toggle-title">
                    3825.A. SÃO JOÃO DEL REI - RESENDE COSTA - VIA BR383
                </div>
                <div class="elementor-tab-content">
                    <a href="https://presidentesjdr.com.br/linhas/3825.A.pdf">Visualizar Linha</a>
                </div>
            </div>
        </div>
        """
        rotas = await scraper.parse_rotas(html)

        assert len(rotas) == 2
        numeros = [r["numero"] for r in rotas]
        assert "3825" in numeros
        assert "3825.A" in numeros

        rota_3825 = next(r for r in rotas if r["numero"] == "3825")
        rota_3825a = next(r for r in rotas if r["numero"] == "3825.A")
        assert rota_3825["url"] == "https://presidentesjdr.com.br/linhas/3825.pdf"
        assert rota_3825a["url"] == "https://presidentesjdr.com.br/linhas/3825.A.pdf"
        assert rota_3825["url"] != rota_3825a["url"]

    @pytest.mark.asyncio
    async def test_parse_rotas_ignora_link_delrei(self, scraper):
        """Deve ignorar links que apontam para viacaodelrei.com.br."""
        html = """
        <div class="elementor-toggle">
            <div class="elementor-toggle-item">
                <div class="elementor-tab-title elementor-toggle-title">
                    3071. CONCEIÇÃO DA BARRA DE MINAS / SÃO JOÃO DEL REI
                </div>
                <div class="elementor-tab-content">
                    <a href="https://viacaodelrei.com.br/linha/3071.pdf">Visualizar Linha</a>
                </div>
            </div>
        </div>
        """
        rotas = await scraper.parse_rotas(html)

        # Deve encontrar a rota mas com URL construída para presidente (fallback)
        assert len(rotas) == 1
        assert rotas[0]["numero"] == "3071"
        assert "presidentesjdr" in rotas[0]["url"]
        assert "viacaodelrei" not in rotas[0]["url"]

    @pytest.mark.asyncio
    async def test_parse_rotas_ignora_anuncios(self, scraper):
        """Deve ignorar toggle items que são anúncios/comunicados."""
        html = """
        <div class="elementor-toggle">
            <div class="elementor-toggle-item">
                <div class="elementor-tab-title elementor-toggle-title">
                    Prezados usuários, informamos que a partir do dia 01/01 os horários serão alterados
                </div>
                <div class="elementor-tab-content">
                    <p>Detalhes do comunicado...</p>
                </div>
            </div>
            <div class="elementor-toggle-item">
                <div class="elementor-tab-title elementor-toggle-title">
                    3071. CONCEIÇÃO DA BARRA DE MINAS / SÃO JOÃO DEL REI
                </div>
                <div class="elementor-tab-content">
                    <a href="https://presidentesjdr.com.br/linhas/3071.pdf">Visualizar Linha</a>
                </div>
            </div>
        </div>
        """
        rotas = await scraper.parse_rotas(html)

        assert len(rotas) == 1
        assert rotas[0]["numero"] == "3071"

    @pytest.mark.asyncio
    async def test_parse_rotas_html_vazio(self, scraper):
        """Deve retornar lista vazia para HTML sem toggles."""
        html = "<div>Sem conteúdo relevante</div>"
        rotas = await scraper.parse_rotas(html)
        assert len(rotas) == 0

    @pytest.mark.asyncio
    async def test_parse_rotas_sem_duplicatas(self, scraper):
        """Não deve incluir rotas duplicadas."""
        html = """
        <div class="elementor-toggle">
            <div class="elementor-toggle-item">
                <div class="elementor-tab-title elementor-toggle-title">
                    3071. CONCEIÇÃO DA BARRA DE MINAS / SÃO JOÃO DEL REI
                </div>
                <div class="elementor-tab-content">
                    <a href="https://presidentesjdr.com.br/linhas/3071.pdf">Visualizar</a>
                </div>
            </div>
            <div class="elementor-toggle-item">
                <div class="elementor-tab-title elementor-toggle-title">
                    3071. CONCEIÇÃO DA BARRA DE MINAS / SÃO JOÃO DEL REI
                </div>
                <div class="elementor-tab-content">
                    <a href="https://presidentesjdr.com.br/linhas/3071.pdf">Visualizar</a>
                </div>
            </div>
        </div>
        """
        rotas = await scraper.parse_rotas(html)
        assert len(rotas) == 1

    @pytest.mark.asyncio
    async def test_parse_rotas_fallback_url(self, scraper):
        """Deve construir URL padrão quando não há link no conteúdo."""
        html = """
        <div class="elementor-toggle">
            <div class="elementor-toggle-item">
                <div class="elementor-tab-title elementor-toggle-title">
                    3704. SÃO JOÃO DEL REI - CÉSAR DE PINA
                </div>
                <div class="elementor-tab-content">
                    <p>Sem link para PDF</p>
                </div>
            </div>
        </div>
        """
        rotas = await scraper.parse_rotas(html)

        assert len(rotas) == 1
        assert rotas[0]["url"] == "https://presidentesjdr.com.br/linhas/3704.pdf"


class TestPresidenteExtractInfo:
    """Testes para _extract_info_from_pdf e métodos auxiliares."""

    @pytest.fixture
    def scraper(self):
        """Cria uma instância do scraper."""
        s = PresidenteScraper.__new__(PresidenteScraper)
        s.empresa_id = 99
        s.empresa_slug = "viacao-presidente"
        s.base_url = "https://presidentesjdr.com.br/"
        s.logger = MagicMock()
        return s

    def test_extrair_saida_labels_duas_cidades_mesma_linha(self, scraper):
        """Deve extrair 2 cidades de uma linha com dois SAÍDA DE."""
        linhas = [
            "SAÍDA DE SÃO JOÃO DEL REI SAÍDA DE CONCEIÇÃO DA BARRA DE MINAS",
            "SEGUNDA À SEXTA SÁBADO DOMINGO",
        ]
        saidas = scraper._extrair_saida_labels(linhas)
        assert len(saidas) == 2
        assert saidas[0] == "SÃO JOÃO DEL REI"
        assert saidas[1] == "CONCEIÇÃO DA BARRA DE MINAS"

    def test_extrair_saida_labels_linhas_separadas(self, scraper):
        """Deve extrair cidades de linhas separadas."""
        linhas = [
            "SAÍDA DE SÃO JOÃO DEL REI",
            "SEGUNDA À SEXTA",
            "SAÍDA DE TIRADENTES",
        ]
        saidas = scraper._extrair_saida_labels(linhas)
        assert len(saidas) == 2
        assert saidas[0] == "SÃO JOÃO DEL REI"
        assert saidas[1] == "TIRADENTES"

    def test_extrair_saida_labels_ignora_genericos(self, scraper):
        """Deve ignorar labels genéricos como 'CIDADE' e 'TREVO'."""
        linhas = [
            "SAÍDA DA CIDADE",
            "SAÍDA DO TREVO",
        ]
        saidas = scraper._extrair_saida_labels(linhas)
        assert len(saidas) == 0

    def test_extrair_saida_labels_limpa_headers(self, scraper):
        """Deve limpar termos de calendário grudados ao nome da cidade."""
        linhas = [
            "SAÍDA DE SÃO JOÃO DEL REI SEGUNDA À SEXTA SÁBADO",
        ]
        saidas = scraper._extrair_saida_labels(linhas)
        assert len(saidas) == 1
        assert saidas[0] == "SÃO JOÃO DEL REI"

    def test_extrair_nome_do_titulo_formato_quadro(self, scraper):
        """Deve extrair nome de título com formato QUADRO DE HORÁRIO."""
        linhas = [
            "QUADRO DE HORÁRIO DA LINHA 3134 - SÃO JOÃO DEL REI \\ CORONEL XAVIER CHAVES",
            "SAÍDA DE CORONEL XAVIER CHAVES",
        ]
        nome = scraper._extrair_nome_do_titulo(linhas, "3134")
        assert nome == "SÃO JOÃO DEL REI \\ CORONEL XAVIER CHAVES"

    def test_extrair_nome_do_titulo_formato_linha(self, scraper):
        """Deve extrair nome de título com formato simples LINHA XXXX."""
        linhas = [
            "LINHA 3517 - SÃO JOÃO DEL REI \\ TIRADENTES",
            "SAÍDA DE SÃO JOÃO DEL REI",
        ]
        nome = scraper._extrair_nome_do_titulo(linhas, "3517")
        assert nome == "SÃO JOÃO DEL REI \\ TIRADENTES"

    def test_extrair_nome_do_titulo_multi_linha(self, scraper):
        """Deve juntar título que quebrou em múltiplas linhas."""
        linhas = [
            "QUADRO DE HORÁRIO DA LINHA 3071 - SÃO JOÃO DEL",
            "REI \\ CONCEIÇÃO DA BARRA DE MINAS",
            "SAÍDA DE SÃO JOÃO DEL REI",
        ]
        nome = scraper._extrair_nome_do_titulo(linhas, "3071")
        assert nome == "SÃO JOÃO DEL REI \\ CONCEIÇÃO DA BARRA DE MINAS"

    def test_extract_info_completo(self, scraper):
        """Deve extrair info completa: usa SAÍDA DE como fonte primária."""
        # Simula palavras do PDF como dicts com 'text' e 'top'
        # O método primeiro agrupa em linhas, então vamos simular
        palavras = [
            {"text": "QUADRO", "top": 10, "x0": 50},
            {"text": "DE", "top": 10, "x0": 100},
            {"text": "HORÁRIO", "top": 10, "x0": 130},
            {"text": "DA", "top": 10, "x0": 190},
            {"text": "LINHA", "top": 10, "x0": 220},
            {"text": "3134", "top": 10, "x0": 260},
            {"text": "-", "top": 10, "x0": 290},
            {"text": "SÃO", "top": 10, "x0": 310},
            {"text": "JOÃO", "top": 10, "x0": 340},
            {"text": "DEL", "top": 10, "x0": 380},
            {"text": "REI", "top": 10, "x0": 410},
            {"text": "\\", "top": 10, "x0": 440},
            {"text": "CORONEL", "top": 10, "x0": 470},
            {"text": "XAVIER", "top": 10, "x0": 530},
            {"text": "CHAVES", "top": 10, "x0": 590},
            # Headers SAÍDA
            {"text": "SAÍDA", "top": 50, "x0": 30},
            {"text": "DE", "top": 50, "x0": 70},
            {"text": "CORONEL", "top": 50, "x0": 95},
            {"text": "XAVIER", "top": 50, "x0": 155},
            {"text": "CHAVES", "top": 50, "x0": 215},
            {"text": "SAÍDA", "top": 50, "x0": 400},
            {"text": "DE", "top": 50, "x0": 440},
            {"text": "SÃO", "top": 50, "x0": 465},
            {"text": "JOÃO", "top": 50, "x0": 495},
            {"text": "DEL", "top": 50, "x0": 535},
            {"text": "REI", "top": 50, "x0": 565},
        ]
        info = scraper._extract_info_from_pdf(palavras, "3134")

        # Deve usar SAÍDA DE como fonte primária
        assert info["origem"] == "CORONEL XAVIER CHAVES"
        assert info["destino"] == "SÃO JOÃO DEL REI"
        assert info["nome"] == "CORONEL XAVIER CHAVES / SÃO JOÃO DEL REI"

    def test_extract_info_sem_saida_usa_titulo(self, scraper):
        """Se não encontrar SAÍDA DE, deve usar o título como fallback."""
        palavras = [
            {"text": "LINHA", "top": 10, "x0": 50},
            {"text": "3517", "top": 10, "x0": 100},
            {"text": "-", "top": 10, "x0": 140},
            {"text": "SÃO", "top": 10, "x0": 160},
            {"text": "JOÃO", "top": 10, "x0": 190},
            {"text": "DEL", "top": 10, "x0": 220},
            {"text": "REI", "top": 10, "x0": 250},
            {"text": "\\", "top": 10, "x0": 280},
            {"text": "TIRADENTES", "top": 10, "x0": 310},
            # Sem SAÍDA headers
            {"text": "SEGUNDA", "top": 50, "x0": 50},
        ]
        info = scraper._extract_info_from_pdf(palavras, "3517")

        assert info["origem"] == "SÃO JOÃO DEL REI"
        assert info["destino"] == "TIRADENTES"
        assert info["nome"] == "SÃO JOÃO DEL REI \\ TIRADENTES"


class TestPresidenteScraperRegistry:
    """Testa o registro do scraper no registry."""

    def test_registry_viacao_presidente(self):
        """Deve retornar PresidenteScraper para slug 'viacao-presidente'."""
        from app.scrapers import get_scraper_for_empresa

        scraper = get_scraper_for_empresa("viacao-presidente", 99, "https://presidentesjdr.com.br/")
        assert isinstance(scraper, PresidenteScraper)

    def test_registry_presidente(self):
        """Deve retornar PresidenteScraper para slug 'presidente'."""
        from app.scrapers import get_scraper_for_empresa

        scraper = get_scraper_for_empresa("presidente", 99, "https://presidentesjdr.com.br/")
        assert isinstance(scraper, PresidenteScraper)
