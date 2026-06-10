import pytest

from app.scrapers.pdf_utils import (
    calcular_divisao_x,
    classificar_coluna,
    construir_definicoes_colunas,
    detectar_colunas,
    extrair_posicoes_headers,
)


class TestExtrairPosicoesHeaders:
    def test_compound_header_segunda_a_sexta(self):
        """'SEGUNDA À SEXTA-FEIRA' gera uma única entrada seg_sex."""
        palavras = [
            {"text": "SEGUNDA", "x0": 50, "top": 50},
            {"text": "À", "x0": 110, "top": 50},
            {"text": "SEXTA-FEIRA", "x0": 130, "top": 50},
            {"text": "SÁBADO", "x0": 200, "top": 50},
        ]
        cab = extrair_posicoes_headers(palavras)
        assert len(cab["seg_sex"]) == 1
        assert len(cab["sabado"]) == 1

    def test_compound_header_domingo_e_feriado(self):
        """'DOMINGO E FERIADO' gera uma única entrada domingo."""
        palavras = [
            {"text": "SEG", "x0": 50, "top": 50},
            {"text": "DOMINGO", "x0": 230, "top": 50},
            {"text": "E", "x0": 270, "top": 50},
            {"text": "FERIADO", "x0": 280, "top": 50},
        ]
        cab = extrair_posicoes_headers(palavras)
        assert len(cab["domingo"]) == 1

    def test_standalone_sexta_feira(self):
        """'SEXTA-FEIRA' isolado sem SEGUNDA é tratado como seg_sex."""
        palavras = [
            {"text": "SEXTA-FEIRA", "x0": 50, "top": 50},
        ]
        cab = extrair_posicoes_headers(palavras)
        assert len(cab["seg_sex"]) == 1

    def test_lowercase_legend_text_ignored(self):
        """Texto em minúsculas como 'segunda' em legenda não é detectado como header."""
        palavras = [
            {"text": "SEG", "x0": 50, "top": 50},  # header real (maiúsculas)
            {"text": "segunda", "x0": 200, "top": 50},  # texto de legenda (minúsculas)
        ]
        cab = extrair_posicoes_headers(palavras)
        assert len(cab["seg_sex"]) == 1  # apenas o header real


class TestCalcularDivisaoX:
    def test_header_pairs_highest_priority(self):
        """Pares de headers têm prioridade máxima sobre rótulos SAÍDA."""
        cabecalhos = {
            "seg_sex": [50, 350],
            "sabado": [150, 450],
            "domingo": [],
        }
        palavras = [
            {"text": "SAÍDA", "x0": 30, "top": 30},
            {"text": "SAÍDA", "x0": 330, "top": 30},
            {"text": "SEG", "x0": 50, "top": 50},
            {"text": "SAB", "x0": 150, "top": 50},
            {"text": "SEG", "x0": 350, "top": 50},
            {"text": "SAB", "x0": 450, "top": 50},
        ]
        # constraint_lo=max(50,150)=150, constraint_hi=min(350,450)=350
        result = calcular_divisao_x(cabecalhos, palavras, 300.0)
        assert result == 250.0

    def test_saida_fallback_when_no_pairs(self):
        """Rótulos SAÍDA usados quando não há pares de headers."""
        cabecalhos = {
            "seg_sex": [50],
            "sabado": [150],
            "domingo": [],
        }
        palavras = [
            {"text": "SAÍDA", "x0": 30, "top": 30},
            {"text": "SAÍDA", "x0": 330, "top": 30},
            {"text": "SEG", "x0": 50, "top": 50},
            {"text": "SAB", "x0": 150, "top": 50},
        ]
        result = calcular_divisao_x(cabecalhos, palavras, 300.0)
        assert result == 180.0  # (30+330)/2

    def test_gap_analysis_fallback(self):
        """Análise de gap usada quando não há pares nem rótulos SAÍDA."""
        cabecalhos = {
            "seg_sex": [50, 350],
            "sabado": [],
            "domingo": [],
        }
        palavras = [
            {"text": "SEG", "x0": 50, "top": 50},
            {"text": "SEG", "x0": 350, "top": 50},
        ]
        result = calcular_divisao_x(cabecalhos, palavras, 300.0)
        # Pairs: constraint_lo=50, constraint_hi=350 → (50+350)/2=200
        assert result == 200.0


class TestConstruirDefinicoesColunas:
    def test_boundaries_contiguous(self):
        """Limites de colunas devem ser contíguos (sem gaps nem sobreposições)."""
        cabecalhos = {
            "seg_sex": [50, 350],
            "sabado": [150, 450],
            "domingo": [230, 540],
        }
        colunas = construir_definicoes_colunas(cabecalhos, 300.0)
        dir_cols = sorted([c for c in colunas if c["lado"] == "direito"], key=lambda c: c["x_min"])
        assert len(dir_cols) == 3
        for i in range(1, len(dir_cols)):
            assert dir_cols[i]["x_min"] == dir_cols[i - 1]["x_max"]

    def test_midpoint_boundaries(self):
        """Limites usam ponto médio entre headers adjacentes."""
        cabecalhos = {
            "seg_sex": [350],
            "sabado": [450],
            "domingo": [540],
        }
        colunas = construir_definicoes_colunas(cabecalhos, 300.0)
        dir_cols = sorted(colunas, key=lambda c: c["x_min"])
        assert dir_cols[0]["x_max"] == (350 + 450) / 2  # 400.0
        assert dir_cols[1]["x_max"] == (450 + 540) / 2  # 495.0


class TestDetectarColunas:
    def test_simple_three_column(self):
        """Layout simples de 3 colunas em um único lado."""
        palavras = [
            {"text": "SEGUNDA", "x0": 50, "top": 50},
            {"text": "SÁBADO", "x0": 150, "top": 50},
            {"text": "DOMINGO", "x0": 250, "top": 50},
        ]
        colunas, _ = detectar_colunas(palavras, 300.0)
        assert len(colunas) == 3
        assert colunas[0]["tipo"] == "seg_sex"
        assert colunas[0]["lado"] == "esquerdo"

    def test_double_sided(self):
        """Ambos os lados (esquerdo e direito) detectados corretamente."""
        palavras = [
            {"text": "SEG", "x0": 50, "top": 50},
            {"text": "SAB", "x0": 150, "top": 50},
            {"text": "SEG", "x0": 350, "top": 50},
            {"text": "SAB", "x0": 450, "top": 50},
        ]
        colunas, _ = detectar_colunas(palavras, 300.0)
        esq = [c for c in colunas if c["lado"] == "esquerdo"]
        dir_cols = [c for c in colunas if c["lado"] == "direito"]
        assert len(esq) == 2
        assert len(dir_cols) == 2

    def test_mirroring_single_side(self):
        """Quando SAÍDA indica dois lados mas headers só em um, espelha para o outro."""
        palavras = [
            {"text": "SAÍDA", "x0": 30, "top": 30},
            {"text": "SAÍDA", "x0": 330, "top": 30},
            {"text": "SEGUNDA", "x0": 50, "top": 50},
            {"text": "SÁBADO", "x0": 150, "top": 50},
        ]
        colunas, divisao_x = detectar_colunas(palavras, 300.0)
        # SAÍDA gives divisao_x=180, headers are all <180 → left side only → mirror to right
        esq = [c for c in colunas if c["lado"] == "esquerdo"]
        dir_cols = [c for c in colunas if c["lado"] == "direito"]
        assert len(esq) == 2
        assert len(dir_cols) == 2


class TestClassificarColuna:
    @pytest.fixture
    def colunas_duplo_lado(self):
        divisao_x = 300.0
        return [
            {"lado": "esquerdo", "tipo": "seg_sex", "x_min": 0, "x_max": 85, "x_centro": 30},
            {"lado": "esquerdo", "tipo": "sabado", "x_min": 85, "x_max": 180, "x_centro": 140},
            {"lado": "esquerdo", "tipo": "domingo", "x_min": 180, "x_max": 300, "x_centro": 220},
            {"lado": "direito", "tipo": "seg_sex", "x_min": 300, "x_max": 380, "x_centro": 320},
            {"lado": "direito", "tipo": "sabado", "x_min": 380, "x_max": 485, "x_centro": 440},
            {"lado": "direito", "tipo": "domingo", "x_min": 485, "x_max": 9999, "x_centro": 530},
        ], divisao_x

    def test_boundary_based_classification(self, colunas_duplo_lado):
        """x=370 está dentro do limite seg_sex [300,380), não sabado mesmo estando mais próximo de 440."""
        colunas, divisao_x = colunas_duplo_lado
        result = classificar_coluna(370, colunas, divisao_x)
        assert result is not None
        assert result["tipo"] == "seg_sex"

    def test_exact_boundary(self, colunas_duplo_lado):
        """x=380 exatamente no x_min de sabado → sabado."""
        colunas, divisao_x = colunas_duplo_lado
        result = classificar_coluna(380, colunas, divisao_x)
        assert result is not None
        assert result["tipo"] == "sabado"

    def test_empty_columns(self):
        assert classificar_coluna(100, [], 300) is None

    def test_no_columns_for_side(self):
        colunas = [
            {"lado": "esquerdo", "tipo": "seg_sex", "x_min": 0, "x_max": 200, "x_centro": 50},
        ]
        result = classificar_coluna(400, colunas, 300)
        assert result is None
