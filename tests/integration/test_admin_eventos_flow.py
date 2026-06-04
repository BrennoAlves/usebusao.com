"""Fluxos de CRUD de eventos especiais no admin."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.models import EventoRota, HorarioEspecial
from tests.factories import make_empresa, make_evento, make_horario_especial, make_rota


@pytest.mark.integration
@pytest.mark.e2e_admin
@pytest.mark.asyncio
async def test_admin_eventos_crud_basico(app_client, admin_cookie):
    """Deve criar, editar e excluir evento via API admin autenticada."""
    data_inicio = date.today()
    data_fim = data_inicio + timedelta(days=3)

    created = await app_client.post(
        "/adoado/api/eventos",
        cookies=admin_cookie,
        json={
            "nome": "Evento API",
            "tema": "carnaval",
            "data_inicio": data_inicio.isoformat(),
            "data_fim": data_fim.isoformat(),
            "descricao": "Teste",
            "ativo": True,
        },
    )
    assert created.status_code == 200
    evento_id = created.json()["id"]

    edited = await app_client.put(
        f"/adoado/api/eventos/{evento_id}",
        cookies=admin_cookie,
        json={"nome": "Evento API Editado", "descricao": "Descrição nova"},
    )
    assert edited.status_code == 200
    assert edited.json()["ok"] is True

    deleted = await app_client.delete(
        f"/adoado/api/eventos/{evento_id}",
        cookies=admin_cookie,
    )
    assert deleted.status_code == 200
    assert deleted.json()["ok"] is True


@pytest.mark.integration
@pytest.mark.e2e_admin
@pytest.mark.asyncio
async def test_admin_evento_rota_e_horarios_fluxo_completo(
    app_client,
    admin_cookie,
    integration_db_session,
):
    """
    Fluxo completo:
    criar evento (factory), associar rota, salvar horários, consultar e remover rota.
    """
    empresa = await make_empresa(
        integration_db_session, nome="Empresa Evento", slug="empresa-evento"
    )
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="201",
        nome="Linha Evento",
        origem="Centro",
        destino="Bairro",
    )
    evento = await make_evento(
        integration_db_session,
        nome="Carnaval Integração",
        tema="carnaval",
        data_inicio=date.today(),
        data_fim=date.today() + timedelta(days=1),
        ativo=True,
    )

    associate = await app_client.post(
        f"/adoado/api/eventos/{evento.id}/rotas",
        cookies=admin_cookie,
        json={"rota_id": rota.id},
    )
    assert associate.status_code == 200
    assert associate.json()["ok"] is True

    save = await app_client.post(
        f"/adoado/api/eventos/{evento.id}/rotas/{rota.id}/horarios",
        cookies=admin_cookie,
        json={
            "todos": [
                {"hora": "06:40", "observacao": "Saída Centro", "nota": "PR"},
                {"hora": "07:10", "observacao": "Saída Bairro", "nota": ""},
            ]
        },
    )
    assert save.status_code == 200
    assert save.json()["ok"] is True
    assert save.json()["horarios_count"] == 2

    fetch = await app_client.get(
        f"/adoado/api/eventos/{evento.id}/rotas/{rota.id}/horarios",
        cookies=admin_cookie,
    )
    assert fetch.status_code == 200
    horarios = fetch.json()["todos"]
    assert len(horarios) == 2
    assert any(item["hora"] == "06:40" for item in horarios)

    remove = await app_client.delete(
        f"/adoado/api/eventos/{evento.id}/rotas/{rota.id}",
        cookies=admin_cookie,
    )
    assert remove.status_code == 200
    assert remove.json()["ok"] is True

    assoc_count = (
        await integration_db_session.execute(
            select(func.count(EventoRota.id)).where(
                EventoRota.evento_id == evento.id,
                EventoRota.rota_id == rota.id,
            )
        )
    ).scalar_one()
    horarios_count = (
        await integration_db_session.execute(
            select(func.count(HorarioEspecial.id)).where(
                HorarioEspecial.evento_id == evento.id,
                HorarioEspecial.rota_id == rota.id,
            )
        )
    ).scalar_one()
    assert assoc_count == 0
    assert horarios_count == 0


@pytest.mark.integration
@pytest.mark.e2e_admin
@pytest.mark.asyncio
async def test_admin_evento_horarios_rejeita_direcao_invalida(
    app_client,
    admin_cookie,
    integration_db_session,
):
    """API deve rejeitar direção que não seja uma das direções reais da rota."""
    empresa = await make_empresa(
        integration_db_session, nome="Empresa Direção", slug="empresa-direcao"
    )
    rota = await make_rota(
        integration_db_session,
        empresa_id=empresa.id,
        numero="202",
        nome="Linha Direção",
        origem="Origem Real",
        destino="Destino Real",
    )
    evento = await make_evento(
        integration_db_session,
        nome="Evento Direção",
        tema="default",
        data_inicio=date.today(),
        data_fim=date.today() + timedelta(days=1),
        ativo=True,
    )
    await app_client.post(
        f"/adoado/api/eventos/{evento.id}/rotas",
        cookies=admin_cookie,
        json={"rota_id": rota.id},
    )

    invalid = await app_client.post(
        f"/adoado/api/eventos/{evento.id}/rotas/{rota.id}/horarios",
        cookies=admin_cookie,
        json={"todos": [{"hora": "08:00", "observacao": "Saída Inventada", "nota": ""}]},
    )
    assert invalid.status_code == 400
    assert "Direção inválida" in invalid.json()["detail"]


@pytest.mark.integration
@pytest.mark.e2e_admin
@pytest.mark.asyncio
async def test_admin_paginas_evento_renderizam(app_client, admin_cookie, integration_db_session):
    """Páginas de eventos devem renderizar autenticadas sem erro."""
    empresa = await make_empresa(
        integration_db_session, nome="Empresa Páginas", slug="empresa-paginas"
    )
    rota = await make_rota(
        integration_db_session, empresa_id=empresa.id, numero="203", nome="Linha Páginas"
    )
    evento = await make_evento(
        integration_db_session,
        nome="Evento Páginas",
        tema="natal",
        data_inicio=date.today(),
        data_fim=date.today() + timedelta(days=2),
    )
    await make_horario_especial(
        integration_db_session,
        evento_id=evento.id,
        rota_id=rota.id,
        observacao=f"Saída {rota.origem or 'Centro'}",
    )

    pages = [
        "/adoado/eventos",
        "/adoado/eventos/novo",
        f"/adoado/eventos/{evento.id}",
        f"/adoado/eventos/{evento.id}/editar",
    ]
    for path in pages:
        response = await app_client.get(path, cookies=admin_cookie)
        assert response.status_code == 200, f"Falhou em {path}"
