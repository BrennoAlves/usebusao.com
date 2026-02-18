"""Testes unitários do RouteUpdateService."""
from __future__ import annotations

from datetime import time

import pytest
from sqlalchemy import select, func

from app.models import Horario, Rota, SyncLog
from app.services.update_manager import RouteUpdateService
from tests.factories import make_empresa, make_horario, make_rota


@pytest.mark.asyncio
async def test_update_route_rejeita_sem_numero(db_session):
    empresa = await make_empresa(db_session, nome="Empresa UM", slug="empresa-um")
    service = RouteUpdateService(db_session, empresa)

    ok = await service.update_route({"nome": "Sem número"}, [{"dia_semana": 0, "hora": "08:00"}])
    await db_session.commit()

    assert ok is False
    logs = (await db_session.execute(select(SyncLog))).scalars().all()
    assert any("sem número" in log.message.lower() for log in logs)


@pytest.mark.asyncio
async def test_update_route_rejeita_sem_horarios(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Dois", slug="empresa-dois")
    service = RouteUpdateService(db_session, empresa)

    ok = await service.update_route({"numero": "200", "nome": "Linha Vazia"}, [])
    await db_session.commit()

    assert ok is False
    total_rotas = (await db_session.execute(select(func.count(Rota.id)))).scalar_one()
    assert total_rotas == 0


@pytest.mark.asyncio
async def test_update_route_cria_rota_e_horarios(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Três", slug="empresa-tres")
    service = RouteUpdateService(db_session, empresa)

    ok = await service.update_route(
        {"numero": "201", "nome": "Linha Nova", "origem": "Centro", "destino": "Bairro"},
        [
            {"dia_semana": 0, "hora": "06:00", "observacao": "Saída Centro"},
            {"dia_semana": 1, "hora": "06:30", "observacao": "Saída Centro"},
        ],
    )
    await db_session.commit()

    assert ok is True

    rota = (
        await db_session.execute(
            select(Rota).where(Rota.empresa_id == empresa.id, Rota.numero == "201")
        )
    ).scalar_one()
    horarios_count = (
        await db_session.execute(select(func.count(Horario.id)).where(Horario.rota_id == rota.id))
    ).scalar_one()
    assert horarios_count == 2


@pytest.mark.asyncio
async def test_update_route_rejeita_queda_brusca_de_horarios(db_session):
    empresa = await make_empresa(db_session, nome="Empresa Quatro", slug="empresa-quatro")
    rota = await make_rota(
        db_session,
        empresa_id=empresa.id,
        numero="300",
        nome="Linha Antiga",
        origem="Centro",
        destino="Terminal",
    )
    # Base de 4 horários existentes
    for hora in (time(6, 0), time(7, 0), time(8, 0), time(9, 0)):
        await make_horario(db_session, rota_id=rota.id, dia_semana=0, hora=hora)

    service = RouteUpdateService(db_session, empresa)
    ok = await service.update_route(
        {"numero": "300", "nome": "Linha Antiga Atualizada"},
        [{"dia_semana": 0, "hora": "06:00"}],  # 1 de 4 (< 50%)
    )
    await db_session.commit()

    assert ok is False
    horarios_count = (
        await db_session.execute(select(func.count(Horario.id)).where(Horario.rota_id == rota.id))
    ).scalar_one()
    assert horarios_count == 4
