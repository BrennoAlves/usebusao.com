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


# ── Saídas que não rodam todos os dias úteis ──
#
# Regressão: a entrada "09:30 só seg e sex" entrava no primeiro/último e na
# contagem dos dias úteis como se fosse diária, e a FAQ respondia o primeiro
# ônibus "de segunda a sexta" com uma saída que só existe na terça.


def _texto(out):
    return " ".join(out["paragrafos"]) + " ".join(f["pergunta"] + f["resposta"] for f in out["faq"])


def _faq(out, trecho):
    return [f for f in out["faq"] if trecho in f["pergunta"]]


_PARCIAL = {
    "dir1": {
        "nome": "Saída São João del Rei",
        "uteis": [
            {"hora": "05:30", "dias": [1]},
            {"hora": "06:00"},
            {"hora": "07:00"},
            {"hora": "08:00"},
            {"hora": "23:00", "dias": [0, 4]},
        ],
        "sabado": [],
        "domingo": [],
    },
    "dir2": {"nome": "Saída Tiradentes", "uteis": [], "sabado": [], "domingo": []},
}


def test_saida_parcial_fica_fora_do_primeiro_e_do_ultimo():
    out = gerar_conteudo_rota(_rota(), _PARCIAL)

    (primeiro,) = _faq(out, "primeiro horário")
    (ultimo,) = _faq(out, "último horário")
    assert "06:00" in primeiro["resposta"]
    assert "08:00" in ultimo["resposta"]
    assert "o primeiro ônibus sai às 06:00 e o último às 08:00, somando 3 horários" in _texto(out)


def test_saida_parcial_ganha_frase_propria():
    texto = _texto(gerar_conteudo_rota(_rota(), _PARCIAL))
    assert "Algumas saídas não rodam todos os dias úteis: 05:30 só ter, 23:00 só seg e sex." in (
        texto
    )
    assert "—" not in texto and "–" not in texto


def test_so_saidas_parciais_nos_dias_uteis():
    """Sem saída de semana cheia, a FAQ não inventa primeiro/último de dias úteis."""
    tabela = {
        "dir1": {"nome": "Saída A", "uteis": [{"hora": "09:30", "dias": [0, 4]}]},
        "dir2": {"nome": "Saída B", "uteis": [{"hora": "05:30", "dias": [1]}]},
    }
    out = gerar_conteudo_rota(_rota(), tabela)

    assert out["paragrafos"], "a rota não pode ficar sem conteúdo"
    assert not _faq(out, "primeiro horário") and not _faq(out, "último horário")
    assert "Algumas saídas não rodam todos os dias úteis: 05:30 só ter, 09:30 só seg e sex." in (
        _texto(out)
    )
    assert "—" not in _texto(out) and "–" not in _texto(out)


def test_so_parciais_nos_dias_uteis_usa_o_sabado_na_faq():
    tabela = {
        "dir1": {
            "nome": "Saída A",
            "uteis": [{"hora": "09:30", "dias": [0, 4]}],
            "sabado": [{"hora": "07:00"}, {"hora": "12:00"}],
        },
        "dir2": {},
    }
    out = gerar_conteudo_rota(_rota(), tabela)

    (primeiro,) = _faq(out, "primeiro horário")
    assert "sábados" in primeiro["pergunta"] and "07:00" in primeiro["resposta"]
    assert "Uma das saídas não roda todos os dias úteis: 09:30 só seg e sex." in _texto(out)
