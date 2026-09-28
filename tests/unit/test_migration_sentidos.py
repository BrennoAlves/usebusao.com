"""Preenchimento de ``mudancas_horarios.sentidos`` nos registros antigos.

Os registros gravados antes da coluna têm o sentido só no texto de
``detalhes``, no formato de ``diff._descrever_quando``. A migration tira de lá.
"""

import importlib.util
import json
from pathlib import Path

import pytest

_VERSOES = Path(__file__).resolve().parents[2] / "alembic" / "versions"


def _migration():
    (arquivo,) = _VERSOES.glob("*_add_sentidos_to_mudancas_horarios.py")
    spec = importlib.util.spec_from_file_location("migration_sentidos", arquivo)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.mark.parametrize(
    ("detalhes", "sentidos"),
    [
        (
            "Horário removido: 06:00 (Sábado — Saída de COLINAS DEL REI)",
            ["Saída de COLINAS DEL REI"],
        ),
        (
            "Horário alterado: 06:10 → 06:20 (Domingo — Saída de A, Saída de B)",
            ["Saída de A", "Saída de B"],
        ),
        ("Novo horário: 08:00 (Seg a Sex)", None),
        ("Mudança antiga sem formato", None),
        (None, None),
    ],
)
def test_sentidos_saem_do_detalhe(detalhes, sentidos):
    resultado = _migration()._sentidos_do_detalhe(detalhes)
    assert (json.loads(resultado) if resultado else None) == sentidos
