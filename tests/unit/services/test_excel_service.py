"""Exportação/importação XLSX do editor de horários.

Regressão: a planilha não tinha onde guardar os dias de uma saída de dia útil
parcial ("só seg e sex"). Exportar e importar de volta transformava a saída
em diária, e a prévia da importação nem contava isso como mudança.
"""

import io

import pytest
from openpyxl import Workbook, load_workbook

from app.services.excel_service import compute_diff, export_to_xlsx, import_from_xlsx


def _grupos(uteis=(), sabado=(), domingo=()):
    return {"uteis": list(uteis), "sabado": list(sabado), "domingo": list(domingo)}


def _saida(hora, observacao="Saída de A", nota="", dias=None):
    item = {"hora": hora, "observacao": observacao, "nota": nota}
    if dias is not None:
        item["dias"] = dias
    return item


def _planilha(linhas_uteis, cabecalho=("Hora", "Observacao", "Nota", "Dias")):
    wb = Workbook()
    ws = wb.active
    ws.title = "Dias Uteis"
    ws.append(list(cabecalho))
    for linha in linhas_uteis:
        ws.append(list(linha))
    saida = io.BytesIO()
    wb.save(saida)
    return saida.getvalue()


def test_exportacao_tem_a_coluna_dias():
    xlsx = export_to_xlsx(_grupos(uteis=[_saida("06:00"), _saida("09:30", dias=[0, 4])]))
    ws = load_workbook(io.BytesIO(xlsx))["Dias Uteis"]

    assert [c.value for c in ws[1]] == ["Hora", "Observacao", "Nota", "Dias"]
    assert ws.cell(row=2, column=4).value in (None, "")
    assert ws.cell(row=3, column=4).value == "seg, sex"


def test_ida_e_volta_preserva_os_dias():
    grupos = _grupos(
        uteis=[_saida("06:00"), _saida("09:30", dias=[0, 4]), _saida("05:30", dias=[1])],
        sabado=[_saida("08:00")],
    )
    assert import_from_xlsx(export_to_xlsx(grupos)) == grupos


@pytest.mark.parametrize(
    ("texto", "dias"),
    [
        ("seg, sex", [0, 4]),
        ("seg e sex", [0, 4]),
        ("Terça", [1]),
        ("segunda, quarta e sexta-feira", [0, 2, 4]),
        ("seg, ter, qua, qui, sex", None),
        ("", None),
        (None, None),
    ],
)
def test_importa_a_coluna_dias(texto, dias):
    (item,) = import_from_xlsx(_planilha([("09:30", "Saída de A", "", texto)]))["uteis"]
    assert item.get("dias") == dias


def test_planilha_antiga_sem_a_coluna_dias_continua_valendo():
    (item,) = import_from_xlsx(
        _planilha([("09:30", "Saída de A", "")], ("Hora", "Observacao", "Nota"))
    )["uteis"]
    assert "dias" not in item


@pytest.mark.parametrize("texto", ["sab", "domingo", "toda hora"])
def test_dia_invalido_na_coluna_dias_e_recusado(texto):
    with pytest.raises(ValueError, match="Dias"):
        import_from_xlsx(_planilha([("09:30", "Saída de A", "", texto)]))


def test_diff_da_previa_conta_mudanca_de_dias():
    atual = _grupos(uteis=[_saida("09:30", dias=[0, 4])])
    proposto = _grupos(uteis=[_saida("09:30")])
    assert compute_diff(atual, proposto) == {"adicoes": 0, "remocoes": 0, "alteracoes": 1}


def test_diff_da_previa_separa_os_sentidos_da_mesma_hora():
    atual = _grupos(uteis=[_saida("09:30", "Saída de A"), _saida("09:30", "Saída de B")])
    proposto = _grupos(uteis=[_saida("09:30", "Saída de A")])
    assert compute_diff(atual, proposto) == {"adicoes": 0, "remocoes": 1, "alteracoes": 0}


def test_diff_da_previa_sem_mudanca():
    grupos = _grupos(uteis=[_saida("09:30", dias=[0, 4]), _saida("10:00")])
    assert compute_diff(grupos, grupos) == {"adicoes": 0, "remocoes": 0, "alteracoes": 0}
