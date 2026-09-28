import logging
from collections.abc import Sequence

import pytest

from app.custom_types import RotaScrapedData
from app.scrapers.pdf_utils import (
    calcular_divisao_x,
    classificar_coluna,
    construir_definicoes_colunas,
    detectar_colunas,
    dias_do_tipo,
    extrair_observacoes,
    extrair_posicoes_headers,
    parse_quadro,
)


def pdf_com_texto(
    itens: Sequence[tuple[float, float, str]],
    largura=612,
    altura=792,
    faixas: Sequence[tuple[float, float, float, float]] = (),
) -> bytes:
    """Monta um PDF de uma página com cada texto na coordenada (x, y) informada.

    Escrito à mão de propósito: os testes de `parse_quadro` precisam das palavras
    que o pdfplumber realmente devolve (x0/x1/top vindos do layout), não de dicts
    montados na medida. `y` é a linha de base contada a partir do rodapé.
    `faixas` são retângulos cinza ``(x, y, largura, altura)`` desenhados atrás do
    texto — como as faixas dos rótulos "SAÍDA ..." nos PDFs das viações.
    """

    def escapa(t: str) -> str:
        return t.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")

    fluxo = (
        "".join(f"0.8 g {x} {y} {w} {h} re f 0 g\n" for x, y, w, h in faixas)
        + "BT /F1 10 Tf\n"
        + "".join(f"1 0 0 1 {x} {y} Tm ({escapa(t)}) Tj\n" for x, y, t in itens)
        + "ET"
    ).encode("latin-1")

    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {largura} {altura}]"
            " /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ).encode("latin-1"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(fluxo)).encode() + b" >>\nstream\n" + fluxo + b"\nendstream",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objetos, start=1):
        offsets.append(len(pdf))
        pdf += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"

    inicio_xref = len(pdf)
    pdf += f"xref\n0 {len(objetos) + 1}\n".encode()
    pdf += b"0000000000 65535 f \n"
    for deslocamento in offsets:
        pdf += f"{deslocamento:010d} 00000 n \n".encode()
    pdf += (
        f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{inicio_xref}\n%%EOF\n"
    ).encode()
    return bytes(pdf)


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

    def test_sexta_feira_sozinha_e_so_sexta(self):
        """'SEXTA-FEIRA' sozinho é a coluna de sexta, não a de seg a sex."""
        cab = extrair_posicoes_headers([{"text": "SEXTA-FEIRA", "x0": 50, "top": 50}])
        assert cab["seg_sex"] == []
        assert cab["dias_4"] == [50]

    def test_seg_abreviado_sozinho_continua_seg_sex(self):
        """'SEG' sozinho é a abreviação da coluna de dias úteis."""
        cab = extrair_posicoes_headers([{"text": "SEG", "x0": 50, "top": 50}])
        assert cab["seg_sex"] == [50]

    @pytest.mark.parametrize(
        ("textos", "tipo"),
        [
            (["SEGUNDA", "E", "SEXTA"], "dias_04"),
            (["SEGUNDA,", "QUARTA", "E", "SEXTA-FEIRA"], "dias_024"),
            (["TERÇA-FEIRA"], "dias_1"),
            (["SEGUNDA", "A", "SÁBADO"], "dias_012345"),
        ],
    )
    def test_cabecalho_com_dias_avulsos(self, textos, tipo):
        """Regressão: 'SEGUNDA E SEXTA' era lido como seg a sex, e 'TERÇA-FEIRA' sumia.

        Saídas de segunda e sexta apareciam no site de terça a quinta.
        """
        palavras = [
            {"text": t, "x0": 50 + i * 60, "x1": 50 + i * 60 + 50, "top": 50}
            for i, t in enumerate(textos)
        ]
        cab = extrair_posicoes_headers(palavras)
        assert cab.get(tipo) == [50]
        assert dias_do_tipo(tipo) == tuple(int(d) for d in tipo.removeprefix("dias_"))

    @staticmethod
    def _linha(textos, top, x0=50, passo=60):
        return [
            {"text": t, "x0": x0 + i * passo, "x1": x0 + i * passo + 50, "top": top}
            for i, t in enumerate(textos)
        ]

    def test_virgula_solta_e_conector_de_lista(self):
        """Regressão: "," isolado fechava o cabeçalho e "SEGUNDA" sozinho virava seg a sex."""
        cab = extrair_posicoes_headers(
            self._linha(["SEGUNDA", ",", "QUARTA", "E", "SEXTA-FEIRA"], 50)
        )
        assert cab.get("dias_024") == [50]
        assert cab["seg_sex"] == []

    def test_virgula_solta_conta_como_palavra_de_cabecalho(self):
        """Com 4 dias separados por vírgula solta, os dias sozinhos não chegam a 60%."""
        textos = ["SEGUNDA", ",", "TERÇA", ",", "QUINTA", ",", "SEXTA"]
        cab = extrair_posicoes_headers(self._linha(textos, 50, passo=30))
        assert cab.get("dias_0134") == [50]

    def test_cabecalho_quebrado_em_duas_linhas(self):
        """Regressão: "SEGUNDA À" / "SEXTA-FEIRA" virava uma coluna de segunda e outra de sexta."""
        palavras = [
            {"text": "SEGUNDA", "x0": 50, "x1": 100, "top": 50},
            {"text": "À", "x0": 104, "x1": 110, "top": 50},
            {"text": "SÁBADO", "x0": 200, "x1": 240, "top": 50},
            {"text": "DOMINGO", "x0": 300, "x1": 345, "top": 50},
            {"text": "SEXTA-FEIRA", "x0": 55, "x1": 115, "top": 62},
        ]
        cab = extrair_posicoes_headers(palavras)
        assert cab["seg_sex"] == [50]
        assert cab["sabado"] == [200]
        assert cab["domingo"] == [300]
        assert "dias_0" not in cab and "dias_4" not in cab

    def test_abreviacao_so_vale_depois_da_juncao(self):
        """Com vírgula no fim, a linha de cima continua embaixo: não é a abreviação de seg a sex."""
        palavras = [
            {"text": "SEGUNDA,", "x0": 50, "x1": 105, "top": 50},
            {"text": "QUARTA", "x0": 45, "x1": 85, "top": 62},
            {"text": "E", "x0": 88, "x1": 93, "top": 62},
            {"text": "SEXTA", "x0": 96, "x1": 126, "top": 62},
        ]
        cab = extrair_posicoes_headers(palavras)
        assert cab.get("dias_024") == [50]
        assert cab["seg_sex"] == []

    def test_conector_pendente_nao_junta_com_coluna_de_outra_posicao(self):
        """Só continua na linha de baixo o que está embaixo do cabeçalho pendente."""
        palavras = [
            {"text": "SEGUNDA", "x0": 50, "x1": 100, "top": 50},
            {"text": "E", "x0": 104, "x1": 110, "top": 50},
            {"text": "SEXTA-FEIRA", "x0": 300, "x1": 360, "top": 62},
        ]
        cab = extrair_posicoes_headers(palavras)
        assert cab.get("dias_0") == [50]
        assert cab.get("dias_4") == [300]

    def test_aviso_com_dia_da_semana_nao_abre_coluna(self):
        """Frase de aviso com '(QUARTA-FEIRA)' no meio não é cabeçalho."""
        texto = "A PARTIR DO DIA 18/03/2026 (QUARTA-FEIRA) PASSARA A VIGORAR O NOVO QUADRO"
        palavras = [
            {"text": t, "x0": 10 + i * 40, "x1": 10 + i * 40 + 35, "top": 20}
            for i, t in enumerate(texto.split())
        ]
        assert not any(extrair_posicoes_headers(palavras).values())

    def test_lowercase_legend_text_ignored(self):
        """Texto em minúsculas como 'segunda' em legenda não é detectado como header."""
        palavras = [
            {"text": "SEG", "x0": 50, "top": 50},  # header real (maiúsculas)
            {"text": "segunda", "x0": 200, "top": 50},  # texto de legenda (minúsculas)
        ]
        cab = extrair_posicoes_headers(palavras)
        assert len(cab["seg_sex"]) == 1  # apenas o header real


class TestCalcularDivisaoX:
    def test_rotulos_saida_vem_antes_dos_pares(self):
        """Rótulos SAÍDA valem mais que pares de cabeçalho.

        O par de cabeçalhos mede pela borda esquerda de cada um e, nos PDFs
        reais, saía de 30 a 125pt à esquerda da fronteira de verdade.
        """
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
        # meio caminho entre os dois rótulos: (30+330)/2
        result = calcular_divisao_x(cabecalhos, palavras, 300.0)
        assert result == 180.0

    def test_pares_de_cabecalho_sem_rotulos(self):
        """Sem rótulos SAÍDA, a divisão sai dos pares de cabeçalho."""
        cabecalhos = {"seg_sex": [50, 350], "sabado": [150, 450], "domingo": []}
        palavras = [
            {"text": "SEG", "x0": 50, "top": 50},
            {"text": "SAB", "x0": 150, "top": 50},
            {"text": "SEG", "x0": 350, "top": 50},
            {"text": "SAB", "x0": 450, "top": 50},
        ]
        # constraint_lo=max(50,150)=150, constraint_hi=min(350,450)=350
        assert calcular_divisao_x(cabecalhos, palavras, 300.0) == 250.0

    def test_rotulos_de_tamanhos_diferentes_ajustam_ao_vao(self):
        """A média dos rótulos cai na 1ª coluna da direita: vai para o vão livre.

        Rótulo curto à esquerda e longo à direita puxam a média para dentro da
        primeira coluna de horários do lado direito, que iria inteira para o
        lado errado.
        """

        def w(texto, x0, x1, top):
            return {"text": texto, "x0": x0, "x1": x1, "top": top, "bottom": top + 8}

        palavras = [
            w("SAÍDA", 10, 40, 30),
            w("DO", 42, 52, 30),
            w("A", 54, 60, 30),
            w("SAÍDA", 300, 330, 30),
            w("DO", 332, 342, 30),
            w("ALTO", 344, 370, 30),
            w("DAS", 372, 392, 30),
            w("ÁGUAS", 394, 430, 30),
            w("GRANDES", 432, 560, 30),
            w("05:25", 50, 75, 60),
            w("06:00", 50, 75, 72),
            w("05:25", 225, 250, 60),
            w("06:00", 225, 250, 72),
        ]
        # sem ajuste: (35 + 430) / 2 = 232.5, no meio da coluna em 225-250
        resultado = calcular_divisao_x({"seg_sex": [50, 225]}, palavras, 300.0)
        assert 75 < resultado < 225

    def test_vao_entre_horario_e_nota_nao_e_calha(self):
        """Regressão: a estimativa caía nos 3pt entre "08:25" e a nota "DKN".

        O ajuste ao vão parava ali e separava a nota do horário dela.
        """

        def w(texto, x0, x1, top):
            return {"text": texto, "x0": x0, "x1": x1, "top": top, "bottom": top + 8}

        palavras = [
            w("SAÍDA", 10, 40, 30),
            w("DO", 42, 52, 30),
            w("A", 54, 60, 30),
            w("SAÍDA", 300, 330, 30),
            w("DO", 332, 342, 30),
            w("ALTO", 344, 370, 30),
            w("DAS", 372, 392, 30),
            w("ÁGUAS", 394, 430, 30),
            w("GRANDES", 432, 560, 30),
            w("06:00", 50, 75, 60),
            w("08:25", 200, 231, 60),
            w("DKN", 234, 255, 60),
            w("06:10", 300, 325, 60),
            w("07:00", 300, 325, 72),
        ]
        # média dos rótulos: (35 + 430) / 2 = 232.5, entre o 08:25 e o DKN
        resultado = calcular_divisao_x({"seg_sex": [50, 300]}, palavras, 300.0)
        assert 255 < resultado < 300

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

    def test_boundaries_contiguous_esquerdo(self):
        """Limites do lado esquerdo também devem ser contíguos."""
        cabecalhos = {
            "seg_sex": [50, 350],
            "sabado": [150, 450],
            "domingo": [230, 540],
        }
        colunas = construir_definicoes_colunas(cabecalhos, 300.0)
        esq = sorted([c for c in colunas if c["lado"] == "esquerdo"], key=lambda c: c["x_min"])
        assert len(esq) == 3
        for i in range(1, len(esq)):
            assert esq[i]["x_min"] == esq[i - 1]["x_max"]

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
        assert result["tipo"] == "seg_sex", (
            "bug crítico: a segunda sub-coluna de dia útil não pode virar sábado"
        )

    def test_exact_boundary(self, colunas_duplo_lado):
        """x=380 exatamente no x_min de sabado → sabado."""
        colunas, divisao_x = colunas_duplo_lado
        result = classificar_coluna(380, colunas, divisao_x)
        assert result is not None
        assert result["tipo"] == "sabado"

    def test_just_before_boundary(self, colunas_duplo_lado):
        """x logo antes do x_max de seg_sex → ainda seg_sex (limite superior exclusivo)."""
        colunas, divisao_x = colunas_duplo_lado
        result = classificar_coluna(379.9, colunas, divisao_x)
        assert result is not None
        assert result["tipo"] == "seg_sex"

    @pytest.mark.parametrize(
        ("x_pos", "lado", "tipo"),
        [
            (50, "esquerdo", "seg_sex"),
            (160, "esquerdo", "sabado"),
            (450, "direito", "sabado"),
            (540, "direito", "domingo"),
        ],
    )
    def test_cada_coluna_do_layout(self, colunas_duplo_lado, x_pos, lado, tipo):
        """Cada posição cai no lado e no tipo de coluna esperados."""
        colunas, divisao_x = colunas_duplo_lado
        result = classificar_coluna(x_pos, colunas, divisao_x)
        assert result is not None
        assert (result["lado"], result["tipo"]) == (lado, tipo)

    def test_empty_columns(self):
        assert classificar_coluna(100, [], 300) is None

    def test_no_columns_for_side(self):
        colunas = [
            {"lado": "esquerdo", "tipo": "seg_sex", "x_min": 0, "x_max": 200, "x_centro": 50},
        ]
        result = classificar_coluna(400, colunas, 300)
        assert result is None


class TestExtrairObservacoes:
    def test_blacklist_ignorada(self):
        """Termos na blacklist são ignorados nas observações."""
        linhas = [
            "08:00 09:00 10:00",  # linha de horários: marca o fim do quadro
            "HORARIO SUJEITO A ALTERACAO",  # mantém
            "PARA SABER QUAIS OUTRAS LINHAS ATENDEM",  # ignora (blacklist)
            "LEGENDA IMPORTANTE SOBRE A ROTA",  # mantém
        ]
        obs = extrair_observacoes(linhas)
        assert obs is not None
        assert "HORARIO SUJEITO A ALTERACAO" in obs
        assert "PARA SABER QUAIS OUTRAS LINHAS" not in obs

    def test_rotulo_solto_ignorado(self):
        """'LEGENDA:' sozinho é rótulo de bloco, não observação."""
        linhas = ["08:00", "LEGENDA:", "EL = CIRCULA PELA ESTACAO"]
        assert extrair_observacoes(linhas) == "EL = CIRCULA PELA ESTACAO"

    def test_continuacao_hifenizada_juntada(self):
        """Linha terminada em hífen é colada na seguinte."""
        linhas = ["08:00", "CIRCULA VICE-", "VERSA"]
        assert extrair_observacoes(linhas) == "CIRCULA VICE-VERSA"


# Quadro de horários no formato Del Rei/DKN: título, rótulos de saída,
# cabeçalhos de dia dos dois lados, duas linhas de horário, uma nota
# colada num horário, uma hora impossível e a legenda no rodapé.
QUADRO_DOIS_LADOS = [
    (60, 760, "LINHA 100 - CENTRO / BAIRRO"),
    (60, 735, "SAIDA DA CIDADE"),
    (360, 735, "SAIDA DO BAIRRO"),
    (60, 715, "SEG"),
    (160, 715, "SAB"),
    (240, 715, "DOM"),
    (360, 715, "SEG"),
    (460, 715, "SAB"),
    (540, 715, "DOM"),
    (60, 695, "05:30"),
    (95, 695, "EL"),
    (160, 695, "06:00"),
    (240, 695, "07:00"),
    (360, 695, "05:45"),
    (460, 695, "06:15"),
    (540, 695, "07:15"),
    (60, 675, "08:00"),
    (160, 675, "09:00"),
    (240, 675, "10:00"),
    (360, 675, "08:15"),
    (460, 675, "09:15"),
    (540, 675, "10:15"),
    (60, 655, "99:99"),
    (60, 630, "OBS: SUJEITO A ALTERACAO"),
]


class TestParseQuadro:
    """Caminho completo: bytes de PDF → palavras do pdfplumber → horários.

    É aqui que o extrator é exercitado com as coordenadas que o pdfplumber
    produz de verdade — os testes de função pura acima alimentam dicts escritos
    à mão e não pegariam um erro de leitura do PDF.
    """

    @pytest.fixture
    def horarios_del_rei(self):
        from app.scrapers.delrei import extrair_info_do_pdf

        rota: RotaScrapedData = {
            "numero": "100",
            "nome": "Linha 100",
            "url": "https://x/100.pdf",
        }
        horarios = parse_quadro(
            pdf_com_texto(QUADRO_DOIS_LADOS),
            rota,
            extrair_info=extrair_info_do_pdf,
            saida_destino_padrao="Saída do Trevo",
            logger=logging.getLogger("teste"),
        )
        return rota, horarios

    def test_dados_da_rota_saem_do_pdf(self, horarios_del_rei):
        """Nome, origem, destino e observações são gravados na rota."""
        rota, _ = horarios_del_rei
        assert rota["nome"] == "CENTRO / BAIRRO"
        assert rota["origem"] == "CENTRO"
        assert rota["destino"] == "BAIRRO"
        assert rota["observacoes"] == "OBS: SUJEITO A ALTERACAO"

    def test_colunas_viram_dias_e_lados(self, horarios_del_rei):
        """Cada coluna vira os dias certos, com o rótulo do lado certo."""
        _, horarios = horarios_del_rei

        por_dia = {}
        for h in horarios:
            por_dia.setdefault(h["dia_semana"], set()).add((h["hora"], h["observacao"]))

        assert por_dia[0] == {
            ("05:30", "Saída de CENTRO"),
            ("08:00", "Saída de CENTRO"),
            ("05:45", "Saída de BAIRRO"),
            ("08:15", "Saída de BAIRRO"),
        }
        # dias úteis repetem o mesmo quadro
        assert por_dia[0] == por_dia[4]
        assert por_dia[5] == {
            ("06:00", "Saída de CENTRO"),
            ("09:00", "Saída de CENTRO"),
            ("06:15", "Saída de BAIRRO"),
            ("09:15", "Saída de BAIRRO"),
        }
        assert por_dia[6] == {
            ("07:00", "Saída de CENTRO"),
            ("10:00", "Saída de CENTRO"),
            ("07:15", "Saída de BAIRRO"),
            ("10:15", "Saída de BAIRRO"),
        }
        assert len(horarios) == 28

    def test_nota_colada_no_horario(self, horarios_del_rei):
        """A palavra logo à direita de um horário vira nota só daquele horário."""
        _, horarios = horarios_del_rei
        com_nota = {h["hora"] for h in horarios if h.get("nota") == "EL"}
        assert com_nota == {"05:30"}

    def test_hora_impossivel_descartada(self, horarios_del_rei):
        """'99:99' tem cara de horário no PDF mas não entra no quadro."""
        _, horarios = horarios_del_rei
        assert all(h["hora"] != "99:99" for h in horarios)

    def test_legenda_nao_vira_nota(self, horarios_del_rei):
        """Texto abaixo do último horário é legenda, não nota de horário."""
        _, horarios = horarios_del_rei
        assert all("SUJEITO" not in (h.get("nota") or "") for h in horarios)

    def test_quadro_da_presidente(self):
        """Presidente tira origem/destino dos rótulos 'SAIDA DE', não do título."""
        from app.scrapers.presidente import extrair_info_do_pdf

        itens = [
            (50, 760, "QUADRO DE HORARIO DA LINHA 3134"),
            (60, 735, "SAIDA DE TIRADENTES"),
            (360, 735, "SAIDA DE SAO JOAO"),
            (60, 715, "SEG"),
            (160, 715, "SAB"),
            (240, 715, "DOM"),
            (360, 715, "SEG"),
            (460, 715, "SAB"),
            (540, 715, "DOM"),
            (60, 695, "05:30"),
            (160, 695, "06:00"),
            (240, 695, "07:00"),
            (360, 695, "05:45"),
            (460, 695, "06:15"),
            (540, 695, "07:15"),
        ]
        rota: RotaScrapedData = {
            "numero": "3134",
            "nome": "Linha 3134",
            "url": "https://x/3134.pdf",
        }
        horarios = parse_quadro(
            pdf_com_texto(itens),
            rota,
            extrair_info=extrair_info_do_pdf,
            saida_destino_padrao="Saída do Trevo",
            logger=logging.getLogger("teste"),
        )

        assert rota["origem"] == "TIRADENTES"
        assert rota["destino"] == "SAO JOAO"
        assert rota["nome"] == "TIRADENTES / SAO JOAO"
        assert {h["observacao"] for h in horarios} == {
            "Saída de TIRADENTES",
            "Saída de SAO JOAO",
        }
        assert len(horarios) == 14  # 2 lados x (5 dias úteis + sábado + domingo)

    def test_prosa_e_avaliada_uma_vez_por_horario(self, monkeypatch):
        """Regressão de desempenho: cada HH:MM varria o PDF inteiro, e duas vezes.

        O filtro de prosa rodava na divisão dos lados e de novo na extração,
        sempre contra todas as palavras. Agora é uma vez por PDF, e cada
        horário só olha as palavras da própria faixa de altura.
        """
        import app.scrapers.pdf_utils as pdf_utils
        from app.scrapers.delrei import extrair_info_do_pdf

        original = pdf_utils._horario_em_prosa
        vizinhas: list[int] = []

        def espiao(palavra_hora, palavras):
            vizinhas.append(len(palavras))
            return original(palavra_hora, palavras)

        monkeypatch.setattr(pdf_utils, "_horario_em_prosa", espiao)
        pdf = pdf_com_texto(QUADRO_DOIS_LADOS)
        palavras, _, _ = pdf_utils._palavras_do_pdf(pdf)
        horas = [p for p in palavras if pdf_utils._RE_HORA.match(p["text"])]

        rota: RotaScrapedData = {"numero": "100", "nome": "Linha 100"}
        parse_quadro(
            pdf,
            rota,
            extrair_info=extrair_info_do_pdf,
            saida_destino_padrao="Saída do Trevo",
            logger=logging.getLogger("teste"),
        )

        assert len(vizinhas) == len(horas)
        assert max(vizinhas) < len(palavras) / 2

    def test_nota_so_olha_a_linha_do_horario(self, monkeypatch):
        """Regressão de desempenho: a busca da nota varria o PDF inteiro por horário."""
        import app.scrapers.pdf_utils as pdf_utils
        from app.scrapers.delrei import extrair_info_do_pdf

        original = pdf_utils._encontrar_nota_adjacente
        vizinhas: list[int] = []

        def espiao(palavra_hora, palavras, *args):
            vizinhas.append(len(palavras))
            return original(palavra_hora, palavras, *args)

        monkeypatch.setattr(pdf_utils, "_encontrar_nota_adjacente", espiao)
        pdf = pdf_com_texto(QUADRO_DOIS_LADOS)
        palavras, _, _ = pdf_utils._palavras_do_pdf(pdf)

        rota: RotaScrapedData = {"numero": "100", "nome": "Linha 100"}
        horarios = parse_quadro(
            pdf,
            rota,
            extrair_info=extrair_info_do_pdf,
            saida_destino_padrao="Saída do Trevo",
            logger=logging.getLogger("teste"),
        )

        assert vizinhas and max(vizinhas) < len(palavras) / 2
        assert {h["hora"] for h in horarios if h.get("nota") == "EL"} == {"05:30"}

    def test_pdf_sem_cabecalho_de_dia(self):
        """PDF de comunicado (sem colunas de dia) não devolve horário nenhum."""
        itens = [(60, 760, "COMUNICADO IMPORTANTE"), (60, 735, "08:00")]
        rota: RotaScrapedData = {"numero": "999", "nome": "Linha 999"}
        horarios = parse_quadro(
            pdf_com_texto(itens),
            rota,
            extrair_info=lambda _palavras, _numero: {},
            saida_destino_padrao="Saída do Trevo",
            logger=logging.getLogger("teste"),
        )
        assert horarios == []


class TestQuadrosDaAuditoria:
    """Layouts reais que o parser lia errado — auditoria de setembro/2026.

    Cada teste reproduz, em PDF sintético, o layout de uma linha em que o
    site publicava saída inexistente, no dia errado ou no sentido errado.
    """

    @staticmethod
    def _parse(itens, faixas=()):
        from app.scrapers.delrei import extrair_info_do_pdf

        rota: RotaScrapedData = {"numero": "900", "nome": "Linha 900"}
        return parse_quadro(
            pdf_com_texto(itens, faixas=faixas),
            rota,
            extrair_info=extrair_info_do_pdf,
            saida_destino_padrao="Saída do Trevo",
            logger=logging.getLogger("teste"),
        )

    @staticmethod
    def _dias(horarios, hora, observacao):
        return sorted(
            h["dia_semana"] for h in horarios if h["hora"] == hora and h["observacao"] == observacao
        )

    def test_segunda_e_sexta_e_terca(self):
        """DKN 124: colunas 'SEGUNDA E SEXTA' e 'TERCA-FEIRA' em cada lado."""
        horarios = self._parse(
            [
                (60, 760, "LINHA 900 - SAO JOAO/CAQUENDE"),
                (60, 735, "SAIDA DA RODOVIARIA"),
                (330, 735, "SAIDA DO CAQUENDE"),
                (60, 715, "SEGUNDA E SEXTA"),
                (180, 715, "TERCA-FEIRA"),
                (330, 715, "SEGUNDA E SEXTA"),
                (450, 715, "TERCA-FEIRA"),
                (60, 695, "09:30"),
                (180, 695, "05:30"),
                (330, 695, "11:00"),
                (450, 695, "06:45"),
            ]
        )
        assert self._dias(horarios, "09:30", "Saída de SAO JOAO") == [0, 4]
        assert self._dias(horarios, "05:30", "Saída de SAO JOAO") == [1]
        assert self._dias(horarios, "11:00", "Saída de CAQUENDE") == [0, 4]
        assert self._dias(horarios, "06:45", "Saída de CAQUENDE") == [1]

    def test_horario_citado_na_legenda_nao_vira_saida(self):
        """DKN 106: 'O HORARIO DE 13:35 SAI DO TERMINAL...' virava saída de domingo."""
        horarios = self._parse(
            [
                (60, 760, "LINHA 900 - TIJUCO/BENGO"),
                (60, 735, "SAIDA DA TIJUCO"),
                (330, 735, "SAIDA DO BENGO"),
                (60, 715, "SEG"),
                (160, 715, "SAB"),
                (240, 715, "DOM"),
                (330, 715, "SEG"),
                (430, 715, "SAB"),
                (510, 715, "DOM"),
                (60, 695, "13:35"),
                (160, 695, "11:30"),
                (240, 695, "17:00"),
                (330, 695, "06:00"),
                (430, 695, "12:30"),
                (510, 695, "18:00"),
                # o 13:35 da frase cai na coluna de domingo da esquerda
                (
                    98,
                    600,
                    "LEGENDA O HORARIO DE 13:35 SAI DO TERMINAL RODOVIARIO E VAI ATE O CUNHA",
                ),
            ]
        )
        assert self._dias(horarios, "13:35", "Saída de TIJUCO") == [0, 1, 2, 3, 4]

    def test_saida_com_nota_longa_nao_e_prosa(self):
        """Regressão: horário sozinho na linha com nota comprida à direita sumia do quadro.

        Prosa é horário com texto dos dois lados ("... DE 13:35 SAI ..."); nota
        de itinerário só tem texto à direita.
        """
        horarios = self._parse(
            [
                (60, 760, "LINHA 900 - TIJUCO/BENGO"),
                (60, 735, "SAIDA DA TIJUCO"),
                (330, 735, "SAIDA DO BENGO"),
                (60, 715, "SEG"),
                (160, 715, "SAB"),
                (240, 715, "DOM"),
                (330, 715, "SEG"),
                (430, 715, "SAB"),
                (510, 715, "DOM"),
                (60, 695, "06:00"),
                (160, 695, "07:00"),
                (240, 695, "08:00"),
                (330, 695, "06:30"),
                (430, 695, "07:30"),
                (510, 695, "08:30"),
                (60, 675, "22:00"),
                (92, 675, "VIA TERMINAL RODOVIARIO E BAIRRO DAS FABRICAS"),
            ]
        )
        assert self._dias(horarios, "22:00", "Saída de TIJUCO") == [0, 1, 2, 3, 4]

    def test_faixas_definem_os_lados(self):
        """Del Rei 116: bloco da esquerda mais largo que meia página.

        O sábado da 'SAÍDA DO GIAROLA' fica à direita do meio entre os dois
        'SEG' e ia parar na 'SAÍDA DO COLINAS'.
        """
        horarios = self._parse(
            [
                (60, 760, "LINHA 900 - GIAROLA/COLINAS"),
                (150, 735, "SAIDA DO GIAROLA"),
                (400, 735, "SAIDA DO COLINAS"),
                (80, 715, "SEG"),
                (270, 715, "SAB"),
                (400, 715, "SEG"),
                (80, 695, "06:00"),
                (80, 675, "13:10"),
                (270, 695, "06:00"),
            ],
            faixas=[(40, 730, 310, 16), (355, 730, 205, 16)],
        )
        assert self._dias(horarios, "06:00", "Saída de GIAROLA") == [0, 1, 2, 3, 4, 5]
        assert all(h["observacao"] != "Saída de COLINAS" for h in horarios)

    def test_nota_do_domingo_perto_da_divisao(self):
        """Del Rei 103: a nota 'DKN' ao lado do domingo caía do lado de lá e sumia."""
        horarios = self._parse(
            [
                (60, 760, "LINHA 900 - TIJUCO/ALTO"),
                (60, 735, "SAIDA DO TIJUCO"),
                (330, 735, "SAIDA DO ALTO"),
                (30, 715, "SEG"),
                (130, 715, "SAB"),
                (215, 715, "DOM"),
                (300, 715, "SEG"),
                (400, 715, "SAB"),
                (480, 715, "DOM"),
                (30, 695, "06:10"),
                (130, 695, "06:20"),
                (215, 695, "08:25"),
                (258, 695, "DKN"),
                (300, 695, "06:10"),
                (400, 695, "06:20"),
                (480, 695, "09:25"),
            ],
            faixas=[(20, 730, 255, 16), (285, 730, 280, 16)],
        )
        (domingo,) = [h for h in horarios if h["hora"] == "08:25"]
        assert (domingo["dia_semana"], domingo["observacao"]) == (6, "Saída de TIJUCO")
        assert domingo.get("nota") == "DKN"

    def test_circular_com_um_rotulo_so(self):
        """Del Rei 132: a circular sai da Rodoviária, não da origem do título."""
        horarios = self._parse(
            [
                (60, 760, "LINHA 900 - COLINAS DEL REI/RODOVIARIA - CIRCULAR"),
                (230, 735, "SAIDA DA RODOVIARIA"),
                (230, 715, "SEGUNDA A SEXTA-FEIRA"),
                (250, 695, "06:00"),
                (250, 675, "07:05"),
            ]
        )
        assert {h["observacao"] for h in horarios} == {"Saída de RODOVIARIA"}
        assert self._dias(horarios, "06:00", "Saída de RODOVIARIA") == [0, 1, 2, 3, 4]

    def test_rotulo_unico_de_um_lado_nao_nomeia_o_outro(self):
        """Regressão: quadro de dois lados com um "SAÍDA" só dava o nome dele aos dois lados."""
        horarios = self._parse(
            [
                (60, 760, "LINHA 900 - CENTRO/BAIRRO"),
                (360, 735, "SAIDA DO BAIRRO"),
                (60, 715, "SEG"),
                (160, 715, "SAB"),
                (360, 715, "SEG"),
                (460, 715, "SAB"),
                (60, 695, "05:30"),
                (160, 695, "06:00"),
                (360, 695, "05:45"),
                (460, 695, "06:15"),
            ]
        )
        assert self._dias(horarios, "05:30", "Saída de CENTRO") == [0, 1, 2, 3, 4]
        assert self._dias(horarios, "05:45", "Saída de BAIRRO") == [0, 1, 2, 3, 4]

    def test_saida_na_legenda_nao_e_rotulo(self):
        """Regressão: "SAÍDA" numa observação abaixo do quadro virava o nome do sentido."""
        horarios = self._parse(
            [
                (60, 760, "LINHA 900 - COLINAS/RODOVIARIA"),
                (230, 715, "SEGUNDA A SEXTA-FEIRA"),
                (250, 695, "06:00"),
                (250, 675, "07:05"),
                (60, 640, "OBS: SAIDA EM FRENTE A IGREJA MATRIZ"),
            ]
        )
        assert {h["observacao"] for h in horarios} == {"Saída de COLINAS"}

    def test_cabecalho_quebrado_no_pdf(self):
        """Caminho completo do cabeçalho em duas linhas: é seg a sex, não seg + sex."""
        horarios = self._parse(
            [
                (60, 760, "LINHA 900 - TIJUCO/BENGO"),
                (60, 740, "SAIDA DA TIJUCO"),
                (330, 740, "SAIDA DO BENGO"),
                (60, 722, "SEGUNDA A"),
                (160, 722, "SABADO"),
                (330, 722, "SEGUNDA A"),
                (430, 722, "SABADO"),
                (60, 712, "SEXTA-FEIRA"),
                (330, 712, "SEXTA-FEIRA"),
                (60, 695, "09:30"),
                (160, 695, "10:00"),
                (330, 695, "11:00"),
                (430, 695, "12:00"),
            ]
        )
        assert self._dias(horarios, "09:30", "Saída de TIJUCO") == [0, 1, 2, 3, 4]
        assert self._dias(horarios, "11:00", "Saída de BENGO") == [0, 1, 2, 3, 4]
