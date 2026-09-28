"""Funções do editor de horários do admin (JS inline em ``admin/horarios.html``).

Regressão: o editor jogava fora o campo ``dias`` das saídas de dia útil
parcial ("só seg e sex"). A sugestão do Gemini voltava sem ele e, salva, a
saída passava a rodar os cinco dias; a tabela também não mostrava a restrição.

As funções são extraídas do template e rodadas no Node — sem ele, o teste é
pulado.
"""

import json
import shutil
import subprocess  # nosec B404 - roda só o node local, com script montado aqui
from itertools import combinations
from pathlib import Path

import pytest

from app.services.quadro_horarios import DIAS_CURTO, rotulo_dias

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node indisponível")

_TEMPLATE = Path(__file__).resolve().parents[2] / "app" / "templates" / "admin" / "horarios.html"
_FUNCOES = ("diasParciais", "rotuloDias", "diasHtml", "chaveSaida", "normalizeGeminiSchedule")


def _funcao(fonte: str, nome: str) -> str:
    inicio = fonte.index(f"function {nome}(")
    nivel = 0
    for i in range(fonte.index("{", inicio), len(fonte)):
        if fonte[i] == "{":
            nivel += 1
        elif fonte[i] == "}":
            nivel -= 1
            if nivel == 0:
                return fonte[inicio : i + 1]
    raise AssertionError(f"fim de {nome} não encontrado")


def _js(expressao: str):
    fonte = _TEMPLATE.read_text(encoding="utf-8")
    script = "\n".join(
        [f"const DIAS_CURTO = {json.dumps(list(DIAS_CURTO))};"]
        + [_funcao(fonte, nome) for nome in _FUNCOES]
        + [f"console.log(JSON.stringify({expressao}));"]
    )
    saida = subprocess.run(  # nosec B603 B607 - node local, sem entrada externa
        ["node", "-e", script], capture_output=True, text=True, check=True
    )
    return json.loads(saida.stdout)


def _gemini(uteis, atuais=()):
    schedule = json.dumps({"uteis": uteis, "sabado": [], "domingo": []})
    atual = json.dumps({"uteis": list(atuais), "sabado": [], "domingo": []})
    return _js(f"normalizeGeminiSchedule({schedule}, {atual})")["uteis"]


def test_sugestao_do_gemini_preserva_os_dias():
    (item,) = _gemini([{"hora": "09:30", "observacao": "A", "nota": "", "dias": [0, 4]}])
    assert item["dias"] == [0, 4]


def test_sugestao_sem_dias_herda_da_saida_atual():
    atual = {"hora": "09:30", "observacao": "A", "nota": "EL", "dias": [0, 4]}
    sugestao = [
        {"hora": "09:30", "observacao": "A", "nota": "EL"},
        {"hora": "09:30", "observacao": "B", "nota": "EL"},
    ]
    herdou, outro_sentido = _gemini(sugestao, [atual])
    assert herdou["dias"] == [0, 4]
    assert "dias" not in outro_sentido


def test_sugestao_com_os_cinco_dias_vira_diaria():
    (item,) = _gemini([{"hora": "09:30", "observacao": "A", "nota": "", "dias": [0, 1, 2, 3, 4]}])
    assert "dias" not in item


def test_rotulo_dos_dias_igual_ao_do_site():
    for n in (1, 2, 3, 4):
        for dias in combinations(range(5), n):
            assert _js(f"rotuloDias({list(dias)})") == rotulo_dias(dias)


def test_tabela_mostra_a_restricao_de_dias():
    assert "só seg e sex" in _js('diasHtml({hora: "09:30", dias: [0, 4]})')
    assert _js('diasHtml({hora: "09:30"})') == ""
    fonte = _TEMPLATE.read_text(encoding="utf-8")
    assert "diasHtml(item)" in _funcao(fonte, "renderEditableTable")
