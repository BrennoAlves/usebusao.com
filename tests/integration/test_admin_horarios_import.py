"""Importação de planilha no editor de horários do admin."""

from datetime import time

import pytest

from app.services.excel_service import export_to_xlsx
from tests.factories import make_empresa, make_horario, make_rota

_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.mark.integration
@pytest.mark.e2e_admin
@pytest.mark.asyncio
async def test_previa_da_importacao_bate_com_o_que_a_confirmacao_grava(
    app_client, admin_cookie, integration_db_session
):
    """Regressão: a prévia tinha um diff próprio e prometia outra coisa.

    Com a 09:30 trocando de sentido, a prévia mostrava "1 alteração" e a
    confirmação gravava 5 remoções e 5 adições.
    """
    db = integration_db_session
    empresa = await make_empresa(db, nome="Empresa Prévia", slug="empresa-previa")
    rota = await make_rota(db, empresa_id=empresa.id, numero="401", nome="Linha Prévia")
    for dia in range(5):
        await make_horario(
            db, rota_id=rota.id, dia_semana=dia, hora=time(9, 30), observacao="Saída de A"
        )
        await make_horario(
            db, rota_id=rota.id, dia_semana=dia, hora=time(10, 0), observacao="Saída de B"
        )

    planilha = export_to_xlsx(
        {
            "uteis": [
                {"hora": "09:30", "observacao": "Saída de B", "nota": ""},
                {"hora": "10:00", "observacao": "Saída de B", "nota": ""},
            ],
            "sabado": [],
            "domingo": [],
        }
    )
    previa = await app_client.post(
        f"/adoado/api/horarios/{rota.id}/import",
        files={"file": ("horarios.xlsx", planilha, _XLSX)},
        cookies=admin_cookie,
    )
    assert previa.status_code == 200, previa.text

    confirmacao = await app_client.post(
        f"/adoado/api/horarios/{rota.id}/import/confirm",
        json=previa.json()["proposed"],
        cookies=admin_cookie,
    )
    assert confirmacao.status_code == 200, confirmacao.text
    assert previa.json()["diff"] == confirmacao.json()["stats"]
    assert confirmacao.json()["stats"] == {"adicoes": 5, "remocoes": 5, "alteracoes": 0}
