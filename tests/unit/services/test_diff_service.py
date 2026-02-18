"""Testes unitários do DiffService."""
from __future__ import annotations

from datetime import time

import pytest
from sqlalchemy import select, func

from app.models import Horario, MudancaHorario
from app.services.diff import DiffService
from tests.factories import make_empresa, make_horario, make_rota


@pytest.mark.asyncio
async def test_compare_and_update_horarios_detecta_adicao(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Diff A", slug="empresa-diff-a")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="501", nome="Linha A")
    await make_horario(db_session, rota_id=rota.id, dia_semana=0, hora=time(6, 0), observacao="Saída Centro")

    diff = DiffService(db_session)
    stats = await diff.compare_and_update_horarios(
        rota.id,
        [
            {"dia_semana": 0, "hora": "06:00", "observacao": "Saída Centro"},
            {"dia_semana": 0, "hora": "06:30", "observacao": "Saída Centro"},
        ],
    )
    await db_session.commit()

    assert stats["adicoes"] == 1
    assert stats["remocoes"] == 0
    assert stats["alteracoes"] == 0

    mudancas = (
        await db_session.execute(select(MudancaHorario).where(MudancaHorario.rota_id == rota.id))
    ).scalars().all()
    assert any(m.tipo == MudancaHorario.TIPO_ADICAO for m in mudancas)


@pytest.mark.asyncio
async def test_compare_and_update_horarios_detecta_remocao(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Diff B", slug="empresa-diff-b")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="502", nome="Linha B")
    await make_horario(db_session, rota_id=rota.id, dia_semana=0, hora=time(6, 0), observacao="Saída Centro")
    await make_horario(db_session, rota_id=rota.id, dia_semana=0, hora=time(7, 0), observacao="Saída Centro")

    diff = DiffService(db_session)
    stats = await diff.compare_and_update_horarios(
        rota.id,
        [{"dia_semana": 0, "hora": "06:00", "observacao": "Saída Centro"}],
    )
    await db_session.commit()

    assert stats["adicoes"] == 0
    assert stats["remocoes"] == 1
    assert stats["alteracoes"] == 0

    horarios_count = (
        await db_session.execute(select(func.count(Horario.id)).where(Horario.rota_id == rota.id))
    ).scalar_one()
    assert horarios_count == 1


@pytest.mark.asyncio
async def test_compare_and_update_horarios_detecta_alteracao_em_obs_ou_nota(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Diff C", slug="empresa-diff-c")
    rota = await make_rota(db_session, empresa_id=empresa.id, numero="503", nome="Linha C")
    await make_horario(
        db_session,
        rota_id=rota.id,
        dia_semana=0,
        hora=time(8, 0),
        observacao="Saída Centro",
        nota="PR",
    )

    diff = DiffService(db_session)
    stats = await diff.compare_and_update_horarios(
        rota.id,
        [{"dia_semana": 0, "hora": "08:00", "observacao": "Saída Bairro", "nota": "VF"}],
    )
    await db_session.commit()

    assert stats["adicoes"] == 0
    assert stats["remocoes"] == 0
    assert stats["alteracoes"] == 1

    mudanca = (
        await db_session.execute(
            select(MudancaHorario).where(
                MudancaHorario.rota_id == rota.id,
                MudancaHorario.tipo == MudancaHorario.TIPO_ALTERACAO,
            )
        )
    ).scalar_one()
    assert "Observação alterada" in (mudanca.detalhes or "")
    assert "Nota alterada" in (mudanca.detalhes or "")
