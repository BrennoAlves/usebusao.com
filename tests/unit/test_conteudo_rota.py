"""Testes do gerador de conteúdo textual das rotas (SEO)."""

from types import SimpleNamespace

from app.services.conteudo_rota import _titulo, gerar_conteudo_rota


def _rota(
    id=1,
    numero="101",
    nome="SÃO JOÃO DEL REI / TIRADENTES",
    origem="SÃO JOÃO DEL REI",
    destino="TIRADENTES",
    empresa="Viação Del Rei",
):
    return SimpleNamespace(
        id=id,
        numero=numero,
        nome=nome,
        origem=origem,
        destino=destino,
        empresa=SimpleNamespace(nome=empresa),
    )


_TABELA = {
    "dir1": {
        "nome": "Saída São João del Rei",
        "uteis": [{"hora": "06:00"}, {"hora": "07:00"}, {"hora": "08:00"}],
        "sabado": [{"hora": "07:00"}],
        "domingo": [],
    },
    "dir2": {
        "nome": "Saída Tiradentes",
        "uteis": [{"hora": "06:30"}, {"hora": "07:30"}],
        "sabado": [],
        "domingo": [],
    },
}


def test_gera_texto_com_horarios_reais():
    out = gerar_conteudo_rota(_rota(), _TABELA)
    texto = " ".join(out["paragrafos"])
    assert "101" in texto
    assert "06:00" in texto  # primeiro horário real aparece
    assert "18:15" not in texto  # não inventa horários
    assert out["faq"], "deve gerar FAQ"
    assert any("primeiro horário" in f["pergunta"] for f in out["faq"])


def test_title_case_pt_br():
    # Caixa alta do scraping vira prosa legível; conectores minúsculos preservados.
    assert _titulo("SÃO JOÃO DEL REI") == "São João del Rei"
    assert _titulo("CONCEIÇÃO DA BARRA DE MINAS") == "Conceição da Barra de Minas"
    # Segmentos separados por "/" começam maiúsculos dos dois lados.
    assert _titulo("TREVO/CIDADE") == "Trevo/Cidade"
    assert _titulo("GIAROLA/COLINAS DEL REI") == "Giarola/Colinas del Rei"
    out = gerar_conteudo_rota(_rota(), _TABELA)
    assert "SÃO JOÃO" not in out["paragrafos"][0]  # nada de caixa alta na prosa


def test_rota_sem_horarios_nao_quebra():
    assert gerar_conteudo_rota(_rota(), {"dir1": {}, "dir2": {}}) == {"paragrafos": [], "faq": []}


def test_deterministico_e_varia_por_id():
    # Mesmo id → mesmo texto (estável para cache/crawler).
    r = _rota(id=7)
    assert gerar_conteudo_rota(r, _TABELA) == gerar_conteudo_rota(r, _TABELA)
    # Ids diferentes podem escolher aberturas diferentes (evita boilerplate idêntico).
    aberturas = {
        gerar_conteudo_rota(_rota(id=i), _TABELA)["paragrafos"][0].split(".")[0] for i in range(3)
    }
    assert len(aberturas) >= 2
